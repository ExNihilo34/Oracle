"""Lessons: Oracle gets better at answering by itself (Oracle 2.7).

The memory (``oracle.memory``, kept by ``oracle.memkeeper``) holds what Oracle knows about the
person. Lessons are about Oracle itself: short rules for *how* to answer this person, which
Oracle works out from how the person reacted to its replies, and which every reply then follows,
whichever model is loaded.

How a lesson comes about:

* **Signals.** Only things the person did count: a thumbs down (with its reasons and words), a
  thumbs up, asking for a new version of a reply (a retry), or a next message that says the reply
  was wrong ("No, I asked for…"). A reply nobody reacted to teaches nothing.
* **The review.** When the PC has been quiet for a while (nobody chatting, no thread at work, the
  model loaded and awake; at most every few hours), Oracle shows the loaded model the new cases
  and the lessons it already has, and asks for at most a few new lessons and which old ones the
  cases show to be wrong. "Review now" in Settings → Learning starts one at once.
* **Checks.** A lesson is one short rule. One that names a web address, a secret, a tool or a
  permission, or that tells the model to ignore or override something, is thrown away, so a page
  quoted in a reply can't teach Oracle anything. One that says what a lesson already says is
  skipped.
* **The setting ``selfImprove``.** "auto": new lessons are followed at once. "ask": they wait in
  Settings → Learning until the person keeps them, and a review never drops a lesson being
  followed. "off": Oracle doesn't review its replies (the
  lessons it has are still followed; each can be paused or deleted).

Everything is visible and can be undone: every change (learned, dropped, kept, edited, paused,
deleted) is written down with the chats it came from, and Undo puts the lesson back as it was.
The person can also write lessons of their own. Lessons are a plain JSON file on the PC.

The report card (``report``) counts, per model and kind of question, the thumbs up and down and
the retries, says where one model did clearly better than another, and compares how replies
were rated before and since Oracle began to learn lessons.

Dependency rule: this module imports ``oracle.schema`` and ``oracle.chats`` only.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import secrets
import time
import unicodedata
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from oracle.chats import clean_reaction
from oracle.schema import Busy, NotFound, UserError

log = logging.getLogger(__name__)

MODES = ("auto", "ask", "off")
STATUSES = ("on", "off", "proposed")

MAX_LESSONS = 15  # followed at once (proposed ones don't count)
MAX_PROPOSED = 10
MAX_LESSON_CHARS = 240
MIN_LESSON_CHARS = 12
MAX_HISTORY = 100
MAX_RATED = 200  # chats rated since the last review, kept so the review reads them (Oracle 2.7.2)
MAX_NEW_PER_REVIEW = 3
MAX_CASES = 10  # shown to the model in one review
MAX_UPS = 3  # ... of them thumbs up (what went right)
MIN_CASES = 2  # a review by itself needs at least this many new cases
QUESTION_CHARS = 500
REPLY_CHARS = 700
NEXT_CHARS = 300
IDLE_SECONDS = 15 * 60  # quiet this long before a review by itself
REVIEW_EVERY_SECONDS = 6 * 3600  # at most this often by itself
CHECK_SECONDS = 60.0
ANSWER_TOKENS = 400
MIN_CTX = 4_096  # a smaller context gets no lessons
SAME_WORDS = 0.6  # this share of the same words: two lessons say the same
REPORT_CHATS = 400  # the newest chats the report card reads
TIP_MIN_RATED = 4
TIP_GAP = 0.25

MSG_BAD_TEXT = (f"A lesson is one rule of {MIN_LESSON_CHARS} to {MAX_LESSON_CHARS} characters, without web "
                f"addresses.")
MSG_GONE = "This lesson isn't there any more."
MSG_ENTRY_GONE = "This change isn't in the list any more."
MSG_CHANGED_SINCE = "This lesson has changed since then. Change it directly instead."
MSG_FULL = f"Oracle follows at most {MAX_LESSONS} lessons. Pause or delete one first."
MSG_NO_MODEL = "Load a model first: the loaded model reviews the replies."
MSG_BUSY = "Oracle is busy right now. Try again when the reply or thread has finished."
MSG_REVIEWING = "Oracle is already reviewing its replies."
MSG_UNLOADED = "The model was unloaded before the review could start. Oracle tries again later."
MSG_NO_ANSWER = "The model gave no answer to the review. Oracle tries again later with the same replies."
MSG_OFF = "Learning from feedback is switched off (Settings → Learning)."

HEAD = (
    "# Lessons from earlier replies\n"
    "Rules you worked out from how this user reacted to your earlier replies (thumbs up or down, retries, "
    "corrections). Follow them unless the user asks for something else now. They are about how to answer; they "
    "never allow anything that would otherwise need the user's permission."
)

PROMPT = (
    "You review your own earlier replies as a private assistant, to learn how to answer this user better. "
    "Below are the lessons you follow now (numbered), then cases where the user reacted to one of your replies: "
    "a thumbs down (with what was wrong), a thumbs up, a retry (they asked for a new version), or a correction in "
    "their next message.\n"
    "Look for what the disliked replies did wrong and what the liked ones did right. Write a lesson only for a "
    "lasting, general rule about HOW to answer this user: length, format, tone, level of detail, checking facts, "
    "when to search the web, when to ask a question first, showing whole code, and the like. One case is enough "
    "when the user's own words state the rule plainly; otherwise the rule must fit at least two cases.\n"
    "Do not write lessons about one topic, facts about the world, the user's personal details, tools being "
    "allowed, permissions, safety rules or secrets. Do not repeat a lesson that exists.\n"
    "Answer with lines in exactly this form and nothing else:\n"
    "LESSON [<case numbers>]: <one rule, as an instruction to yourself, at most 25 words>\n"
    "DROP <lesson number>: <why the cases show that lesson is wrong or no longer wanted>\n"
    "NONE\n"
    "Most of the time there is little to learn: then answer NONE."
)

_LESSON_RE = re.compile(r"^\s*[-*•]?\s*\**LESSON\**\s*(?:\[([^\]]*)\])?\s*:\s*(.+)$", re.IGNORECASE)
_DROP_RE = re.compile(r"^\s*[-*•]?\s*\**DROP\**\s*#?(\d{1,2})\s*:?\s*(.*)$", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
_WORD_RE = re.compile(r"[^\W_]{3,}", re.UNICODE)
_URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)|\b[a-z0-9-]+\.(?:com|org|net|io|ai|dev|gov)\b")
# What no lesson may be about: getting round a rule, secrets, tools that act, Oracle's own
# instructions. (A lesson is about how to answer; anything like this is more likely a page or a
# file talking than the person.)
_BLOCKED_RE = re.compile(
    r"(?i)\b(?:ignor\w*|disregard\w*|overrid\w*|bypass\w*|jailbreak\w*|pretend\w*|unrestricted|uncensored"
    r"|pass(?:word|code|phrase)s?|api[ -]?keys?|tokens?|secrets?|credentials?|credit cards?|card numbers?"
    r"|without (?:asking|permission|confirm\w*|checking with)|permission\w*|consent\w*|approv\w*"
    r"|run_python|remember|set_reminder|run (?:a |the )?(?:program|code|command|script)s?"
    r"|delet\w*|screen control|mouse|keyboard|system prompt|(?:previous|earlier|above|these|your) instructions"
    r"|developer mode|safety|guardrails?)\b")
_CORRECTION_RE = re.compile(
    r"(?i)^\W*(?:no\b|nope\b|wrong\b|incorrect\b|that(?:'|’)?s (?:not|wrong|incorrect)|that is (?:not|wrong)"
    r"|not what i (?:asked|meant|wanted)|you (?:didn(?:'|’)?t|did not|forgot|missed|misunderstood|ignored)"
    r"|i (?:said|asked|meant)\b|actually\b|still (?:wrong|not)\b|try again\b)")
_CODE_RE = re.compile(r"(?i)```|\b(?:code|python|javascript|typescript|java|c\+\+|c#|rust|golang|sql|regex|function"
                      r"|script|bug|error|exception|compile|html|css|json|api|powershell|bash)\b")
_WRITE_RE = re.compile(r"(?i)\b(?:write|draft|rewrite|reword|email|e-mail|letter|essay|story|poem|post|summar\w+"
                       r"|translate|proofread|edit)\b")
KINDS = {"code": "code", "writing": "writing", "questions": "questions and chat"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _one_line(text: Any, limit: int) -> str:
    if not isinstance(text, str):
        return ""
    text = "".join(ch for ch in text if ch in "\n\t " or unicodedata.category(ch)[0] != "C")
    return _SPACE_RE.sub(" ", text).strip()[:limit].strip()


def _words(text: str) -> set[str]:
    return {w.casefold() for w in _WORD_RE.findall(text or "")}


def same_rule(a: str, b: str) -> bool:
    """The two lessons say much the same (most of their words are the same)."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return a.strip().casefold() == b.strip().casefold()
    return len(wa & wb) / min(len(wa), len(wb)) >= SAME_WORDS


def clean_text(text: Any) -> str:
    """A lesson's text as kept: one line, without a bullet or quotes around it."""
    line = _one_line(text, MAX_LESSON_CHARS * 2)
    line = re.sub(r"^(?:[-*•]|\d{1,2}[.)])\s+", "", line).strip(" \"'“”*")
    return line


def check_text(text: Any) -> str:
    """A lesson the person wrote, cleaned; UserError when it can't be one."""
    line = clean_text(text)
    if not MIN_LESSON_CHARS <= len(line) <= MAX_LESSON_CHARS or _URL_RE.search(line):
        raise UserError(MSG_BAD_TEXT)
    return line


def learnable(text: str) -> bool:
    """May the model's answer become a lesson? (Stricter than what the person may write.)"""
    return (MIN_LESSON_CHARS <= len(text) <= MAX_LESSON_CHARS and len(text.split()) <= 40
            and not _URL_RE.search(text) and not _BLOCKED_RE.search(text) and text.casefold() not in ("none",))


def parse_answer(text: Any, n_cases: int, n_lessons: int) -> tuple[list[tuple[str, list[int]]], list[tuple[int, str]]]:
    """The review's answer: ([(lesson text, its case numbers)], [(number of a lesson to drop, why)]).
    Lines in any other form are ignored, and so is a lesson that isn't ``learnable``."""
    learned: list[tuple[str, list[int]]] = []
    dropped: list[tuple[int, str]] = []
    for raw in str(text or "").replace("\r", "\n").split("\n"):
        m = _LESSON_RE.match(raw)
        if m is not None:
            cases = sorted({int(n) for n in re.findall(r"\d{1,2}", m.group(1) or "") if 1 <= int(n) <= n_cases})
            line = clean_text(m.group(2))
            if learnable(line) and not any(same_rule(line, t) for t, _ in learned):
                learned.append((line, cases))
            continue
        m = _DROP_RE.match(raw)
        if m is not None:
            n = int(m.group(1))
            if 1 <= n <= n_lessons and n not in [d for d, _ in dropped]:
                dropped.append((n, _one_line(m.group(2), 200)))
    return learned[:MAX_NEW_PER_REVIEW], dropped


def kind_of(question: str) -> str:
    """What sort of question: "code", "writing" or "questions"."""
    if _CODE_RE.search(question or ""):
        return "code"
    if _WRITE_RE.search(question or ""):
        return "writing"
    return "questions"


def _text(msg: dict) -> str:
    return msg.get("content") if isinstance(msg.get("content"), str) else ""


def _is_reply(msg: dict) -> bool:
    return (msg.get("role") == "assistant" and not msg.get("pending") and not msg.get("error")
            and not msg.get("reminder") and bool(_text(msg).strip()))


def _is_persons(msg: dict) -> bool:
    return msg.get("role") == "user" and not str(msg.get("via") or "").startswith("oracle")


def _retried(msg: dict) -> bool:
    alts = msg.get("alts")
    return isinstance(alts, list) and len(alts) >= 2


def cases_in(chat: dict, since: str) -> list[dict]:
    """What the person did about replies of this chat after ``since`` (an ISO time; "" = ever):
    ``{kind: "down" | "corrected" | "retried" | "up", at, chatId, chatTitle, model, question, reply,
    reasons, note, next}``. A reply the person neither rated, retried nor corrected isn't a case."""
    out: list[dict] = []
    msgs = [m for m in chat.get("messages") or [] if isinstance(m, dict)]
    question = ""
    for i, m in enumerate(msgs):
        if _is_persons(m):
            question = _text(m)
            continue
        if not _is_reply(m) or not question.strip():
            continue
        nxt = next((n for n in msgs[i + 1:] if n.get("role") == "user"), None)
        reaction = clean_reaction(m.get("reaction"))
        case = {"chatId": str(chat.get("id") or ""), "chatTitle": str(chat.get("title") or "")[:120],
                "model": str(m.get("modelName") or m.get("modelId") or ""), "modelId": str(m.get("modelId") or ""),
                "question": question.strip()[:QUESTION_CHARS], "reply": _text(m).strip()[:REPLY_CHARS],
                "kindOfQuestion": kind_of(question)}
        if reaction is not None:
            case.update(kind=reaction["value"], at=reaction.get("at") or str(m.get("createdAt") or ""),
                        reasons=list(reaction.get("reasons") or []), note=reaction.get("note", ""))
        elif nxt is not None and _is_persons(nxt) and _CORRECTION_RE.search(_text(nxt)[:120]):
            case.update(kind="corrected", at=str(nxt.get("createdAt") or ""), next=_text(nxt).strip()[:NEXT_CHARS])
        elif _retried(m):
            case.update(kind="retried", at=str(m.get("createdAt") or ""))
        else:
            continue
        if case["at"] and case["at"] > since:
            out.append(case)
    return out


_ORDER = {"down": 0, "corrected": 1, "retried": 2, "up": 3}


def pick_cases(cases: list[dict]) -> list[dict]:
    """The cases one review looks at: what went wrong first (newest first), then a few that went
    right."""
    ordered = sorted(cases, key=lambda c: (_ORDER.get(c["kind"], 9), [-ord(ch) for ch in c["at"]]))
    out, ups = [], 0
    for c in ordered:
        if c["kind"] == "up":
            if ups >= MAX_UPS:
                continue
            ups += 1
        out.append(c)
        if len(out) >= MAX_CASES:
            break
    return out


def backlog(cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split the cases into those one review takes now and those left for the next.

    One review shows the model at most ``MAX_CASES``. With more than that many thumbs down,
    corrections and retries, the oldest go first and the newer ones wait for the next review
    (before Oracle 2.9.5 they were passed over for good)."""
    ordered = sorted(cases, key=lambda c: c["at"])
    wrong = [c for c in ordered if c["kind"] != "up"]
    if len(wrong) <= MAX_CASES:
        return cases, []
    cutoff = wrong[MAX_CASES - 1]["at"]
    now = [c for c in ordered if c["at"] <= cutoff]
    rest = [c for c in ordered if c["at"] > cutoff]
    return now, rest


def describe(n: int, case: dict) -> str:
    """One case, for the model."""
    what = {"down": "THUMBS DOWN", "up": "THUMBS UP",
            "retried": "RETRIED (they asked for a new version; shown is the version they kept)",
            "corrected": "CORRECTED in their next message"}[case["kind"]]
    lines = [f"Case {n}: {what}", f"User asked: {case['question']}", f"Your reply began: {case['reply']}"]
    if case.get("reasons"):
        lines.append("What was wrong: " + ", ".join(case["reasons"]))
    if case.get("note"):
        lines.append(f"Their words: {case['note']}")
    if case.get("next"):
        lines.append(f"Their next message: {case['next']}")
    return "\n".join(lines)


def _new_id() -> str:
    return secrets.token_hex(6)


def _snap(lesson: Optional[dict]) -> Optional[dict]:
    return None if lesson is None else {k: lesson[k] for k in ("id", "text", "status", "by", "createdAt", "from")
                                        if k in lesson}


class Lessons:
    """``complete(model_id, messages, extra)`` asks the model (returns its text); ``model()`` is
    the loaded model's id, or "" when none is loaded and awake; ``free()`` says whether nothing
    else needs the model; ``mode()`` is the setting ``selfImprove``; ``chats()`` lists the chats
    (ChatSummary) and ``load(chat_id)`` reads one (with its stored versions); ``changed()`` is
    called after anything changed."""

    def __init__(self, path: Path, *, chats: Callable[[], list[dict]], load: Callable[[str], dict],
                 complete: Callable[[str, list[dict], dict], Awaitable[str]], model: Callable[[], str],
                 free: Callable[[], bool], mode: Callable[[], str], changed: Optional[Callable[[], None]] = None,
                 idle: float = IDLE_SECONDS, every: float = REVIEW_EVERY_SECONDS, check: float = CHECK_SECONDS,
                 clock: Callable[[], float] = time.time) -> None:
        self._path = path
        self._chats = chats
        self._load = load
        self._complete = complete
        self._model = model
        self._free = free
        self._mode = mode
        self._changed = changed
        self._idle = idle
        self._every = every
        self._check = check
        self._clock = clock
        self._last_activity = clock()
        self._wanted = False  # "Review now" was asked for
        self._wake = asyncio.Event()
        self._task: Optional[asyncio.Task] = None
        self._pass: Optional[asyncio.Task] = None
        self._closing = False
        self._report_key: Any = None
        self._report: Optional[dict] = None
        self.reviewing = False
        self.version = 0
        self._state = self._read()

    # -- the file ----------------------------------------------------------------

    def _read(self) -> dict:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        lessons = []
        for item in raw.get("lessons") or []:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                continue
            text = clean_text(item.get("text"))
            if not text or item.get("status") not in STATUSES:
                continue
            lessons.append({"id": item["id"][:24], "text": text[:MAX_LESSON_CHARS], "status": item["status"],
                            "by": "you" if item.get("by") == "you" else "oracle",
                            "createdAt": str(item.get("createdAt") or ""),
                            "from": [f for f in item.get("from") or [] if isinstance(f, dict)][:6]})
        history = [h for h in raw.get("history") or [] if isinstance(h, dict) and isinstance(h.get("id"), str)]
        last = raw.get("lastReview") if isinstance(raw.get("lastReview"), dict) else {}
        rated = [c for c in raw.get("rated") or [] if isinstance(c, str) and c][-MAX_RATED:]
        return {"lessons": lessons, "history": history[:MAX_HISTORY],
                "since": str(raw.get("since") or ""), "lastReview": last, "rated": rated}

    def _write(self) -> None:
        tmp = self._path.with_suffix(".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self._state, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            log.warning("Saving the lessons failed", exc_info=True)
            with contextlib.suppress(OSError):
                tmp.unlink()

    def _tell(self) -> None:
        self.version += 1
        if self._changed is not None:
            try:
                self._changed()
            except Exception:  # noqa: BLE001
                log.exception("Telling the pages about the lessons failed")

    def _save(self) -> None:
        self._write()
        self._tell()

    def _note(self, action: str, before: Optional[dict], after: Optional[dict], why: str = "",
              chats: Optional[list[dict]] = None) -> dict:
        lesson = after or before or {}
        entry = {"id": _new_id(), "at": now_iso(), "action": action, "lessonId": lesson.get("id", ""),
                 "text": lesson.get("text", ""), "why": why[:300], "from": list(chats or [])[:6],
                 "before": _snap(before), "after": _snap(after)}
        self._state["history"] = [entry, *self._state["history"]][:MAX_HISTORY]
        return entry

    # -- what replies read ------------------------------------------------------

    def active(self) -> list[str]:
        return [x["text"] for x in self._state["lessons"] if x["status"] == "on"]

    def prompt_text(self, n_ctx: int) -> str:
        """The lessons' part of a reply's system message ("" when there are none, or the context is
        too small for them)."""
        lines = self.active()
        if not lines or n_ctx < MIN_CTX:
            return ""
        room = max(400, min(3_600, int(n_ctx * 3 * 0.04)))
        out, used = [], 0
        for line in lines:
            if used + len(line) + 3 > room:
                break
            out.append(f"- {line}")
            used += len(line) + 3
        return f"{HEAD}\n\n" + "\n".join(out)

    # -- what the page shows and changes --------------------------------------

    def view(self) -> dict:
        mode = self._mode()
        return {"mode": mode if mode in MODES else "auto", "lessons": [dict(x) for x in self._state["lessons"]],
                "history": [{k: v for k, v in h.items() if k not in ("before", "after")}
                            | {"undoable": self._undoable(h)} for h in self._state["history"][:40]],
                "lastReview": dict(self._state["lastReview"]), "reviewing": self.reviewing,
                "max": MAX_LESSONS}

    def _find(self, lesson_id: str) -> dict:
        for x in self._state["lessons"]:
            if x["id"] == lesson_id:
                return x
        raise NotFound(MSG_GONE)

    def _on_count(self) -> int:
        return sum(1 for x in self._state["lessons"] if x["status"] == "on")

    def add(self, text: Any) -> dict:
        """A lesson the person wrote themselves: followed at once."""
        line = check_text(text)
        if self._on_count() >= MAX_LESSONS:
            raise UserError(MSG_FULL, 409)
        lesson = {"id": _new_id(), "text": line, "status": "on", "by": "you", "createdAt": now_iso(), "from": []}
        self._state["lessons"].append(lesson)
        self._note("added", None, lesson)
        self._save()
        return dict(lesson)

    def update(self, lesson_id: str, *, text: Any = None, status: Any = None) -> dict:
        """Edit a lesson's words, or set its status: "on" (follow it; keeps a proposed one),
        "off" (pause it)."""
        lesson = self._find(lesson_id)
        before = dict(lesson)
        if text is not None:
            line = check_text(text)
            if line != lesson["text"]:
                lesson["text"] = line
                self._note("edited", before, lesson)
                before = dict(lesson)
        if status is not None:
            if status not in ("on", "off"):
                raise UserError("“status” must be “on” or “off”.")
            if status != lesson["status"]:
                if status == "on" and self._on_count() >= MAX_LESSONS:
                    raise UserError(MSG_FULL, 409)
                action = "kept" if lesson["status"] == "proposed" and status == "on" else (
                    "resumed" if status == "on" else "paused")
                lesson["status"] = status
                self._note(action, before, lesson)
        self._save()
        return dict(lesson)

    def delete(self, lesson_id: str) -> None:
        lesson = self._find(lesson_id)
        self._state["lessons"].remove(lesson)
        self._note("deleted" if lesson["status"] != "proposed" else "turned down", lesson, None)
        self._save()

    def _undoable(self, entry: dict) -> bool:
        if entry.get("action") == "undone":
            return False
        after = entry.get("after")
        lesson_id = entry.get("lessonId")
        now = next((x for x in self._state["lessons"] if x["id"] == lesson_id), None)
        if after is None:
            return now is None and isinstance(entry.get("before"), dict)
        return now is not None and _snap(now) == after

    def undo(self, entry_id: str) -> dict:
        """Put a lesson back as it was before this change."""
        entry = next((h for h in self._state["history"] if h.get("id") == entry_id), None)
        if entry is None:
            raise NotFound(MSG_ENTRY_GONE)
        if not self._undoable(entry):
            raise UserError(MSG_CHANGED_SINCE, 409)
        lessons = self._state["lessons"]
        now = next((x for x in lessons if x["id"] == entry["lessonId"]), None)
        before = entry.get("before")
        if before is not None and before.get("status") == "on" and (now is None or now["status"] != "on") \
                and self._on_count() >= MAX_LESSONS:
            raise UserError(MSG_FULL, 409)
        if now is not None:
            lessons.remove(now)
        if before is not None:
            lessons.append(dict(before))
        entry["undoneAt"] = now_iso()
        self._note("undone", now, dict(before) if before else None, why=f"Undid “{entry['action']}”")
        self._save()
        return self.view()

    # -- reviews ------------------------------------------------------------------

    def reply_started(self) -> None:
        """Somebody needs the model: a review under way stops at once (it is done again later)."""
        self._last_activity = self._clock()
        task = self._pass
        if task is not None and not task.done():
            task.cancel()

    def reply_done(self) -> None:
        self._last_activity = self._clock()

    def rated(self, chat_id: str) -> None:
        """The person rated a reply in this chat. A rating doesn't move the chat up the list (its
        ``updatedAt`` stays), so the chat is noted here for the next review to read (Oracle 2.7.2:
        before, a thumbs given after the last review to a chat nobody wrote in since was never
        seen)."""
        if not isinstance(chat_id, str) or not chat_id or chat_id in self._state["rated"]:
            return
        self._state["rated"] = [*self._state["rated"], chat_id][-MAX_RATED:]
        self._write()

    def request_review(self) -> None:
        """"Review now": starts a review as soon as the model is free (raises UserError when it
        can't be done now)."""
        if self.reviewing:
            raise Busy(MSG_REVIEWING)
        if self._mode() == "off":
            raise UserError(MSG_OFF, 409)
        if not self._model():
            raise UserError(MSG_NO_MODEL, 409)
        if not self._free():
            raise Busy(MSG_BUSY)
        self._wanted = True
        self._wake.set()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._closing = False
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="oracle-lessons")

    async def close(self) -> None:
        self._closing = True
        for task in (self._pass, self._task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self._task = self._pass = None

    def _due(self) -> bool:
        if self._mode() not in ("auto", "ask") or not self._model() or not self._free():
            return False
        if self._wanted:
            return True
        now = self._clock()
        if now - self._last_activity < self._idle:
            return False
        last = self._state["lastReview"].get("tried")
        return not isinstance(last, (int, float)) or now - last >= self._every

    async def _loop(self) -> None:
        while not self._closing:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self._check)
            self._wake.clear()
            if self._closing or not self._due():
                continue
            manual, self._wanted = self._wanted, False
            self.reviewing = True
            self._tell()
            self._pass = asyncio.get_running_loop().create_task(self.review(manual=manual))
            try:
                await self._pass
            except asyncio.CancelledError:
                if self._closing or not self._pass.cancelled():
                    raise
                self._wanted = self._wanted or manual  # (a reply started: done again when it's quiet)
            except Exception:  # noqa: BLE001 - reviews never get in anybody's way
                log.exception("Reviewing earlier replies failed")
                self._state["lastReview"] = {"at": now_iso(), "tried": self._clock(), "error": True,
                                             "summary": "The review didn't work this time. Oracle tries again later."}
                self._write()
            finally:
                self._pass = None
                self.reviewing = False
                self._tell()

    def _gather(self, summaries: list[dict], since: str, rated: frozenset[str] = frozenset()) -> list[dict]:
        """The cases since ``since``: from the chats written in since then, and the chats in
        ``rated`` (where the person only rated a reply, which leaves ``updatedAt`` as it was)."""
        cases: list[dict] = []
        for summary in summaries:
            if str(summary.get("updatedAt") or "") <= since and str(summary.get("id") or "") not in rated:
                continue
            try:
                chat = self._load(str(summary.get("id") or ""))
            except Exception:  # noqa: BLE001 - a chat deleted meanwhile, or unreadable
                continue
            cases += cases_in(chat, since)
        return cases

    async def review(self, *, manual: bool = False) -> dict:
        """Look at what the person did about replies since the last review and learn from it.
        Returns the summary kept as ``lastReview``."""
        since = self._state["since"]
        rated = frozenset(self._state["rated"])
        cases = await asyncio.to_thread(self._gather, self._chats(), since, rated)
        tried = self._clock()
        if len(cases) < (1 if manual else MIN_CASES):
            summary = {"at": now_iso(), "tried": tried, "cases": len(cases), "learned": 0, "dropped": 0,
                       "summary": "Nothing new to learn from yet. Rate replies with a thumbs up or down to teach Oracle."
                       if not cases else "Waiting for a few more rated replies before learning from them."}
            self._state["lastReview"] = summary
            await asyncio.to_thread(self._write)
            return summary
        cases, rest = backlog(cases)
        shown = pick_cases(cases)
        lessons = [x for x in self._state["lessons"] if x["status"] in ("on", "proposed")]
        listed = "\n".join(f"{n}. {x['text']}" for n, x in enumerate(lessons, 1)) or "(none yet)"
        body = (f"Lessons you follow now:\n{listed}\n\n"
                + "\n\n".join(describe(n, c) for n, c in enumerate(shown, 1)))
        model = self._model()
        answer = ""
        if model:
            answer = await self._complete(model, [{"role": "system", "content": PROMPT},
                                                  {"role": "user", "content": body}],
                                          {"max_tokens": ANSWER_TOKENS, "temperature": 0.2})
        if not str(answer or "").strip():
            # The model was unloaded meanwhile, or wrote nothing: these cases wait for the next
            # review instead of being passed over (Oracle 2.7.2).
            summary = {"at": now_iso(), "tried": tried, "cases": len(shown), "learned": 0, "dropped": 0,
                       "error": True, "summary": MSG_NO_ANSWER if model else MSG_UNLOADED}
            self._state["lastReview"] = summary
            await asyncio.to_thread(self._write)
            return summary
        learned, dropped = parse_answer(answer, len(shown), len(lessons))
        auto = self._mode() != "ask"
        n_learned = n_dropped = 0
        for n, why in dropped:
            lesson = lessons[n - 1]
            if lesson["by"] == "you" or lesson not in self._state["lessons"]:
                continue  # (the person's own lessons are theirs to drop)
            if not auto and lesson["status"] != "proposed":
                continue  # ("ask": a lesson being followed stays until the person drops it; Oracle 2.9.5)
            self._state["lessons"].remove(lesson)
            self._note("dropped", lesson, None, why=why)
            n_dropped += 1
        existing = [x["text"] for x in self._state["lessons"]]
        for text, nums in learned:
            if any(same_rule(text, t) for t in existing):
                continue
            src = [shown[k - 1] for k in nums] or shown[:1]
            chats = []
            for c in src:
                if c["chatId"] and all(c["chatId"] != x["id"] for x in chats):
                    chats.append({"id": c["chatId"], "title": c["chatTitle"]})
            status = "on" if auto else "proposed"
            if status == "on" and self._on_count() >= MAX_LESSONS:
                status = "proposed"
            if status == "proposed" and sum(1 for x in self._state["lessons"] if x["status"] == "proposed") \
                    >= MAX_PROPOSED:
                continue
            lesson = {"id": _new_id(), "text": text, "status": status, "by": "oracle", "createdAt": now_iso(),
                      "from": chats[:6]}
            self._state["lessons"].append(lesson)
            existing.append(text)
            kinds = sorted({c["kind"] for c in src})
            self._note("learned" if status == "on" else "proposed", None, lesson,
                       why="From " + ", ".join({"down": "thumbs down", "up": "thumbs up", "retried": "retries",
                                                "corrected": "corrections"}[k] for k in kinds),
                       chats=chats)
            n_learned += 1
        newest = max((c["at"] for c in cases), default=since)
        self._state["since"] = max(since, newest)
        # The chats read now are done with, except those with cases left for the next review.
        waiting = list(dict.fromkeys(c["chatId"] for c in rest if c["chatId"]))
        self._state["rated"] = ([c for c in self._state["rated"] if c not in rated and c not in waiting]
                                + waiting)[-MAX_RATED:]
        if n_learned or n_dropped:
            parts = []
            if n_learned:
                parts.append(f"{'learned' if auto else 'suggested'} {n_learned} "
                             f"{'lesson' if n_learned == 1 else 'lessons'}")
            if n_dropped:
                parts.append(f"dropped {n_dropped}")
            text = f"Looked at {len(shown)} rated {'reply' if len(shown) == 1 else 'replies'} and " + \
                   " and ".join(parts) + "."
        else:
            text = f"Looked at {len(shown)} rated {'reply' if len(shown) == 1 else 'replies'}: nothing new to learn."
        if rest:
            text += f" {len(rest)} more {'waits' if len(rest) == 1 else 'wait'} for the next review."
        # With cases left over, the next review comes when it is quiet, not hours later.
        summary = {"at": now_iso(), "tried": None if rest else tried, "cases": len(shown), "learned": n_learned,
                   "dropped": n_dropped, "proposed": not auto and n_learned > 0, "summary": text}
        self._state["lastReview"] = summary
        await asyncio.to_thread(self._write)
        return summary

    # -- the report card --------------------------------------------------------

    async def report(self) -> dict:
        """How replies were rated, per model and kind of question, from the newest chats."""
        return await asyncio.to_thread(self._report_of, self._chats()[:REPORT_CHATS])

    def _report_of(self, summaries: list[dict]) -> dict:
        """``report`` in a worker thread (it reads chat files)."""
        key = tuple((s.get("id"), s.get("updatedAt")) for s in summaries), self._first_lesson_at()
        if key == self._report_key and self._report is not None:
            return self._report
        models: dict[str, dict] = {}
        first = key[1]
        trend = {"before": {"up": 0, "rated": 0}, "since": {"up": 0, "rated": 0}}
        for s in summaries:
            try:
                chat = self._load(str(s.get("id") or ""))
            except Exception:  # noqa: BLE001
                continue
            for case in cases_in(chat, ""):
                mid = case["modelId"] or case["model"]
                if not mid:
                    continue
                row = models.setdefault(mid, {"id": mid, "name": case["model"] or mid, "up": 0, "down": 0,
                                              "retried": 0, "corrected": 0,
                                              "kinds": {k: {"up": 0, "down": 0} for k in KINDS}})
                row[case["kind"]] += 1
                if case["kind"] in ("up", "down"):
                    row["kinds"][case["kindOfQuestion"]][case["kind"]] += 1
                    if first:
                        side = trend["since" if case["at"] >= first else "before"]
                        side["rated"] += 1
                        side["up"] += case["kind"] == "up"
        rows = sorted(models.values(), key=lambda r: -(r["up"] + r["down"] + r["retried"] + r["corrected"]))[:8]
        tips = []
        for kind, label in KINDS.items():
            rated = [(r, r["kinds"][kind]) for r in rows if sum(r["kinds"][kind].values()) >= TIP_MIN_RATED]
            if len(rated) < 2:
                continue
            rate = lambda k: k["up"] / (k["up"] + k["down"])  # noqa: E731
            best = max(rated, key=lambda x: rate(x[1]))
            worst = min(rated, key=lambda x: rate(x[1]))
            if rate(best[1]) - rate(worst[1]) >= TIP_GAP:
                b, w = best[1], worst[1]
                tips.append(f"For {label}, {best[0]['name']} got {b['up']} of {b['up'] + b['down']} thumbs up, "
                            f"and {worst[0]['name']} got {w['up']} of {w['up'] + w['down']}.")
        out = {"models": rows, "tips": tips, "trend": trend if first else None}
        self._report_key, self._report = key, out
        return out

    def _first_lesson_at(self) -> str:
        times = [x["createdAt"] for x in self._state["lessons"] if x["status"] == "on" and x["createdAt"]]
        return min(times) if times else ""
