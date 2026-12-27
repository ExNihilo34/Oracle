"""Chats: history files on the PC plus background reply generation.

``ChatStore`` keeps one JSON file per chat (``chats/<id>.json``, written
atomically) and an in-memory list of chat summaries. When it loads, any reply
that was still being written when Oracle stopped (crash, power cut) is marked
``error: "Interrupted"``.

``ChatManager`` writes replies in asyncio Tasks that are *not* tied to an HTTP
request, so a reply keeps being written on the PC even if the phone that asked
for it disconnects. Any number of ``stream()`` subscribers can attach, detach
and re-attach at any time: each gets a ``snapshot`` of the reply so far, then
``delta`` events, then ``done`` or ``error``, and always ends up with the true
message. A subscriber that can't keep up never slows the reply down: its
backlog is dropped and replaced by a fresh snapshot.

A reply can use tools (web search, project files, the screen). What a reply
gets is decided by a ``ToolProvider`` (``oracle.toolkit``), the steps are run by
``oracle.tools.loop.run_loop``, and this module keeps what the user sees of
them on the one assistant message: ``steps``, ``sources``, ``notices`` and
``stepsSummary``. There is still exactly one assistant message per reply and
one ``done`` or ``error`` event; a ``step`` event is sent whenever a step
starts or changes.

Threading: use both classes from the event-loop thread only. Saves made while a
reply is being written run in worker threads; a per-chat sequence number makes
sure an older snapshot of a chat never overwrites a newer one on disk.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import copy
import hashlib
import itertools
import json
import math
import logging
import re
import sys
import threading
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from oracle import artifacts as artifacts_mod
from oracle import claims
from oracle.autopilot import sets_limit
from oracle import council as council_mod
from oracle.config import write_bytes_atomic
from oracle.engines import is_remote
from oracle.llamasrv import ModelBroken, ModelLost
from oracle.schema import (
    ARTIFACT_KINDS,
    CHAT_KINDS,
    EFFORTS,
    FEEDBACK_REASONS,
    MAX_CHECK_TEXT,
    MAX_FEEDBACK_NOTE,
    MAX_CHECKLIST,
    MAX_NOTICE_CHARS,
    MAX_NOTICES,
    MAX_QUEUE,
    MAX_SOURCE_QUOTE,
    MAX_SOURCE_TITLE,
    MAX_SOURCES,
    MAX_STEP_DETAIL,
    MAX_STEPS,
    MAX_STEPS_SUMMARY,
    MAX_THREAD_OPTION,
    MAX_THREAD_OPTIONS,
    MAX_THREAD_QUESTION,
    MAX_THREAD_RESULT,
    MAX_THREAD_TASK,
    MAX_VERSIONS,
    MSG_EFFORT,
    MSG_PROJECT_GONE,
    Busy,
    Chat,
    ChatSummary,
    Message,
    NotFound,
    QueuedMessage,
    StreamEvent,
    THREAD_STATES,
    ThreadInfo,
    UserError,
)
from oracle.tools import RunPlan, Source, Step, ToolContext, ToolProvider, defang
from oracle.tools import prompt as texts
from oracle.tools.loop import run_loop

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunables (module-level so tests can monkeypatch them)
# ---------------------------------------------------------------------------

SAVE_INTERVAL = 2.0  # seconds between saves of a reply that is being written
SUBSCRIBER_QUEUE_SIZE = 256  # events buffered per stream before it gets a fresh snapshot instead
MAX_HISTORY_CHARS = 400_000  # oldest turns are left out of the request beyond this much text
MAX_IMAGES = 8
MAX_IMAGE_BYTES = 8 * 1024 * 1024  # per data: URL
MAX_CONTENT = 2_000_000
MAX_TITLE = 500
MAX_SYSTEM_PROMPT = 200_000
TITLE_CHARS = 60
PREVIEW_CHARS = 120
ASKING_AFTER = 3.0  # seconds a question waits before the chat lists show it (most are answered at once)
QUEUE_RETRY_SECONDS = 1.0  # how often waiting messages check whether screen control has ended
STALE_TEMP_SECONDS = 600  # leftover temp files from interrupted saves older than this are removed

# Plain-English texts shown to the user
STOPPED = "Stopped"
INTERRUPTED = "Interrupted"
CHAT_NOT_FOUND = "That chat doesn't exist any more. It may have been deleted."
CHAT_DELETED = "This chat was deleted."
MESSAGE_NOT_FOUND = "That message isn't in this chat any more. It may have been changed on another device."
NOT_EDITABLE = ("Messages in a project chat or a thread stay as they were: they are the record of what "
                "Oracle did there, so they can't be edited or deleted.")
EMPTY_REPLY = "The model didn't write anything. Try again, or pick another model."
# Small thinking models can think in circles until the context is full, then stop without an answer.
THOUGHT_TOO_LONG = ("The model used all its room for thinking and never got to an answer. Try again, or turn "
                    "off Thinking for this model in Settings → Models.")
# The same, for a model whose thinking can be chosen in the message box (Chat.effort): by the level
# the reply was written with. The reply's "retryEffort" names the level its Retry button offers.
_ROOM = "The model used all its room for thinking and never got to an answer."
THOUGHT_TOO_LONG_AUTO = f"{_ROOM} Try again with Thinking set to Low or Medium."
THOUGHT_TOO_LONG_LEVEL = f"{_ROOM} Try again with less thinking, or start a new chat."
THOUGHT_TOO_LONG_LOW = f"{_ROOM} Try again with Thinking turned off, or start a new chat."
THOUGHT_TOO_LONG_OFF = f"{_ROOM} Try again, or pick another model."
NO_ANSWER_AFTER_THINKING = "The model finished thinking but didn't write an answer. Try again, or pick another model."
NO_MODEL = "No model is selected yet. Pick one with the model button next to Send."
NOTHING_TO_ANSWER = "There's no message to answer yet. Send a message first."
NOT_A_REPLY = "This is a reminder, not a reply, so there is nothing to write again."
QUEUE_FULL = f"You can line up to {MAX_QUEUE} messages. Wait for one to go out, or remove one."
QUEUED_GONE = "That message isn't waiting any more. It may have been sent or removed already."
QUEUE_DROPPED = ("The {n} waiting messages were removed because they couldn't be answered either. "
                 "Fix the problem above, then send them again.")
QUEUE_DROPPED_ONE = ("The waiting message was removed because it couldn't be answered either. "
                     "Fix the problem above, then send it again.")
TIMEOUT_ERROR = "The model took too long to answer. Try again in a moment."
CONNECTION_ERROR = "Oracle lost the connection to llama.cpp while writing this reply. Try again in a moment."
GENERIC_ERROR = "Something went wrong while writing this reply. Details are in Oracle's log."
CLOSING = "Oracle is shutting down, so it can't write a reply right now."
MODEL_CHANGED = "The model was changed while this reply was being written. Send your message again."
# Oracle 3.8.1: the model went away while it wrote (a restart, a lost connection). Oracle waits for it and
# goes on by itself, at most this often in one reply and for this long each time.
MODEL_AWAY = "The model went away while this reply was being written. Oracle is waiting for it and goes on by itself."
MODEL_CAME_BACK = ("The model went away while this reply was being written (a restart or a lost connection). Oracle "
                   "waited for it and went on by itself.")
MODEL_LOADED_AGAIN = ("The model stopped with an error while this reply was being written, most likely because the "
                      "memory ran out. Oracle loaded it again and went on by itself.")
MAX_LOSSES = 3
AWAY_SECONDS = 300.0
# In a long job (Oracle 3.12, RunPlan.total_seconds) it is waited for longer, and a loss this long after the last
# one is a new story.
LONG_AWAY_SECONDS = 1_800.0
LOSS_FORGOTTEN_SECONDS = 600.0
STEPS_DROPPED = f"This reply took more than {MAX_STEPS} steps. Only the newest are kept here."
AWAY_POLL = (1.0, 5.0)  # seconds between two looks: the first, and the most
CALL_UNREADABLE = ("The model tried to use a tool but wrote the request in a way Oracle couldn't read. "
                   "Try again.")
# Oracle 2.7.1: the reply's time ran out while the model was still thinking (a slow model).
TIME_UP_NO_ANSWER = "{model} ran out of time: it was still thinking when the time for one reply was over."
TIME_UP_RETRY_LEVEL = " Try again with Thinking set to {level}, or pick a smaller, faster model."
TIME_UP_RETRY = " Try again, or pick a smaller, faster model."
# A model this slow almost always doesn't fit in the graphics card (said once per model and run).
SLOW_TOKENS_PER_SECOND = 6.0
SLOW_MIN_TOKENS = 32  # a reply that wrote fewer tokens says little about the speed
SLOW_MODEL = ("{model} wrote only {speed} tokens a second. That usually means it doesn't fit in your graphics "
              "card's memory, so part of it runs on the much slower processor. A smaller model, or a smaller "
              "Context size, will be much faster.")
# ... on another machine: it may have no graphics card (a Mac), or do something else at the same time.
SLOW_ELSEWHERE = ("{model} wrote only {speed} tokens a second. That machine may have been busy with something else, or "
                  "the model doesn't fit in its own memory. If it stays this slow, a smaller model, or a smaller Context "
                  "size, will be much faster.")
# ... here, with memory borrowed from the person's other machines (oracle.split).
SLOW_BORROWED = ("{model} wrote only {speed} tokens a second. It borrows memory from {machines}, so every word also "
                 "travels between the machines. A model that fits on this machine alone will be much faster.")
CONTEXT_FULL_IN_STEP = ("The chat reached the model's context size before the answer was finished. Start a new "
                        "chat, or raise the context size: Settings → Models → {model} → Context size.")

MAX_COUNTS = 4  # exact token counts asked of llama.cpp while one request is being sized (fit_history)
MAX_VIA = 64  # characters of Message.via, Chat.systemPromptBy and Chat.tools.webBy
MAX_STEP_TEXT = 300  # characters of the other texts of a stored step
MAX_SOURCE_URL = 2048

Completer = Callable[..., Awaitable[dict]]
"""``(model_id, openai_messages, on_delta, *, extra=None) -> result`` like
``RouterClient.chat_stream``: ``on_delta(content, reasoning)`` gets new text only; the result is
``{"content", "reasoning", "finishReason", "stats", "toolCalls"}``. ``extra`` holds request
fields for this one request (``tools``, ``tool_choice``, ``max_tokens``, ...), which win over
the model's own settings. It is passed **only when it is not empty**, so a completer that takes
three arguments serves every reply without tools."""

_ID_RE = re.compile(r"[a-f0-9]{8,32}")
_ROLES = ("user", "assistant", "system")
_CHAT_KEYS = ("id", "title", "systemPrompt", "createdAt", "updatedAt", "starred", "messages", "generating",
              "projectId", "tools", "systemPromptBy", "effort", "queue", "kind", "thread", "council", "temporary")
_MESSAGE_KEYS = ("id", "role", "content", "images", "reasoning", "modelId", "modelName", "createdAt",
                 "stats", "pending", "error", "truncated", "via", "steps", "sources", "notices", "stepsSummary",
                 "effort", "retryEffort", "artifacts", "spoken", "alts", "alt", "reaction", "retryNote", "council")
# Kept on the stored message only: the other versions of a place in the chat (``alts``: one entry
# per version, each the whole rest of the chat from that message on, with None for the one shown
# (index ``alt``)), and what a retried reply is told about the one before (``retryNote``).
_STORED_ONLY = ("alts", "alt", "retryNote")
MAX_VERSION_DEPTH = 12  # versions inside versions inside versions...
_EDIT_KEYS = ("title", "systemPrompt", "starred", "projectId", "tools", "systemPromptBy", "effort", "kind",
              "thread", "council")
_STORED_EFFORTS = tuple(e for e in EFFORTS if e != "auto")  # "auto" is never stored: absent means it
_DATA_URL_RE = re.compile(r"data:image/(png|jpeg|jpg|webp|gif);base64,", re.IGNORECASE)
_TITLE_MARKUP_RE = re.compile(r"^(?:#{1,6}\s+|>\s*)+")
_SURROGATE_RE = re.compile("[\ud800-\udfff]")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _speed_in(stats: Any) -> float | None:
    """The tokens a second of a reply's stats, when it wrote enough to tell (else None)."""
    if not isinstance(stats, dict):
        return None
    rate, tokens = stats.get("tokensPerSecond"), stats.get("completionTokens")
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(rate) or rate <= 0:
        return None
    if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < SLOW_MIN_TOKENS:
        return None
    return float(rate)


def now_iso() -> str:
    """The current time as ISO 8601 UTC with milliseconds and a ``Z``."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def valid_id(value: Any) -> bool:
    """True if ``value`` is a safe chat id (``^[a-f0-9]{8,32}$``): never a path."""
    return isinstance(value, str) and _ID_RE.fullmatch(value) is not None


def new_chat_id() -> str:
    """A fresh random chat id (16 hex characters)."""
    return uuid.uuid4().hex[:16]


def new_message_id() -> str:
    """A fresh random message id (12 hex characters)."""
    return uuid.uuid4().hex[:12]


def _require_id(chat_id: Any) -> str:
    if not valid_id(chat_id):
        raise NotFound(CHAT_NOT_FOUND)
    return chat_id


def _message_index(chat: Chat, message_id: Any, role: Optional[str] = None) -> int:
    """Where the message is in the chat (NotFound when it isn't there, or isn't of ``role``)."""
    if isinstance(message_id, str) and message_id:
        for i, m in enumerate(chat["messages"]):
            if m.get("id") == message_id:
                if role is not None and m.get("role") != role:
                    break
                return i
    raise NotFound(MESSAGE_NOT_FOUND)


def _require_editable(chat: Chat) -> None:
    if chat.get("kind") in CHAT_KINDS:
        raise UserError(NOT_EDITABLE, 409)


def _later(stamp: str) -> str:
    """A time one millisecond after ``stamp`` (a change other devices should notice that
    shouldn't move the chat up the list)."""
    try:
        t = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return now_iso()
    from datetime import timedelta

    return (t + timedelta(milliseconds=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _clean_text(text: str) -> str:
    """Replace lone surrogates (which can't be saved as UTF-8) with U+FFFD."""
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return _SURROGATE_RE.sub("�", text)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _reason(exc: OSError) -> str:
    return exc.strerror or exc.__class__.__name__


def _disk_error(action: str, exc: OSError) -> UserError:
    return UserError(f"Oracle couldn't {action} ({_reason(exc)}). Check that the disk isn't full, "
                     "then try again.", 500)


def make_title(text: str, limit: int = TITLE_CHARS) -> str:
    """A chat title from a message: its first line of real text, at most
    ``limit`` characters, cut at a word boundary (with "…") when longer.
    Markdown heading/quote markers and code fences are skipped. "" if no text."""
    line = ""
    for raw in (text or "").splitlines():
        candidate = raw.strip()
        if not candidate or candidate.startswith(("```", "~~~")):
            continue
        candidate = _one_line(_TITLE_MARKUP_RE.sub("", candidate))
        if candidate:
            line = candidate
            break
    if len(line) <= limit:
        return line
    space = line.rfind(" ", 0, limit)  # index ≤ limit - 1, so there is room for "…"
    head = line[:space] if space >= limit // 3 else line[:limit - 1]
    head = head.rstrip(" ,.;:!?-–—")
    return (head or line[:limit - 1]) + "…"


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------


def _sniff_image(head: bytes) -> str:
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return ""


def validate_images(images: Any) -> list[str]:
    """Check pictures attached to a message and return them as canonical
    ``data:image/<type>;base64,...`` URLs.

    At most ``MAX_IMAGES``; each must be a base64 data URL of a PNG, JPEG or GIF
    picture of at most ``MAX_IMAGE_BYTES``. The real type is read from the
    picture itself (an iPhone HEIC photo labelled as JPEG is refused). WebP is
    refused with its own message: llama.cpp can only read it with ffmpeg
    installed, which a normal PC doesn't have (Oracle's own apps convert such
    pictures before sending them). Decodes every picture to validate it, so
    call it in a worker thread for big inputs. Raises UserError with a
    plain-English reason."""
    if images is None:
        return []
    if not isinstance(images, (list, tuple)):
        raise UserError("Pictures must be sent as a list.")
    if len(images) > MAX_IMAGES:
        raise UserError(f"You can attach up to {MAX_IMAGES} images to one message.")
    out: list[str] = []
    for n, url in enumerate(images, 1):
        label = "The image" if len(images) == 1 else f"Image {n}"
        if not isinstance(url, str):
            raise UserError(f"{label} couldn't be read. Try attaching it again.")
        if len(url) > MAX_IMAGE_BYTES:
            mb = MAX_IMAGE_BYTES // (1024 * 1024)
            raise UserError(f"{label} is too large (the limit is {mb} MB). Try a smaller picture.")
        m = _DATA_URL_RE.match(url)
        if not m:
            raise UserError(f"{label} isn't a PNG, JPEG or GIF picture. "
                            "Try a different picture or a screenshot.")
        payload = url[m.end():]
        try:
            head = base64.b64decode(payload[:16], validate=True)
            base64.b64decode(payload, validate=True)
        except ValueError:  # binascii.Error, or non-ASCII text
            raise UserError(f"{label} couldn't be read. Try attaching it again.") from None
        kind = _sniff_image(head)
        if kind == "webp":
            raise UserError(f"{label} is a WebP picture, which the model can't read. "
                            "Save it as PNG or JPEG and attach it again.")
        if not kind:
            raise UserError(f"{label} isn't a PNG, JPEG or GIF picture. "
                            "Try a different picture or a screenshot.")
        prefix = f"data:image/{kind};base64,"
        out.append(url if url.startswith(prefix) else prefix + payload)
    return out


# ---------------------------------------------------------------------------
# Chat records
# ---------------------------------------------------------------------------


def _cut(value: Any, limit: int) -> Optional[str]:
    return value[:limit] if isinstance(value, str) else None


def _count(value: Any) -> Optional[int]:
    """``value`` as a count (a whole number that is not negative), or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value < 0:
        return None
    return int(value) if value < 2 ** 53 else None


def _clean_steps(raw: Any) -> Optional[list[Step]]:
    """A tidy copy of Message.steps (None: not a list). A step without an id or with a second
    use of an id is left out, texts are cut, numbers that are none are dropped; keys this
    version does not know are kept."""
    if not isinstance(raw, list):
        return None
    out: list[Step] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        sid = item.get("id")
        if not isinstance(sid, str) or not 0 < len(sid) <= 16 or sid in seen:
            continue
        if len(out) >= MAX_STEPS:
            break
        seen.add(sid)
        step: dict[str, Any] = {"id": sid}
        for key, value in item.items():
            if key == "id":
                continue
            if key in ("kind", "tool", "status", "title", "detail", "result", "error", "ask"):
                text = _cut(value, MAX_STEP_DETAIL if key == "detail" else MAX_STEP_TEXT)
                if text is not None:
                    step[key] = text
            elif key in ("ms", "at", "typed"):
                number = _count(value)
                if number is not None:
                    step[key] = number
            else:
                step[key] = copy.deepcopy(value)
        out.append(step)  # type: ignore[arg-type]
    return out


def _clean_sources(raw: Any) -> Optional[list[Source]]:
    """A tidy copy of Message.sources (None: not a list). A source needs a number of its own
    (1 or more) that no earlier source of the message has."""
    if not isinstance(raw, list):
        return None
    out: list[Source] = []
    seen: set[int] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        n = _count(item.get("n"))
        if n is None or n < 1 or n > 9999 or n in seen:
            continue
        if len(out) >= MAX_SOURCES:
            break
        seen.add(n)
        source: dict[str, Any] = {"n": n}
        for key, value in item.items():
            if key == "n":
                continue
            if key in ("kind", "title", "url", "site", "fileId", "where", "quote"):
                limit = {"title": MAX_SOURCE_TITLE, "quote": MAX_SOURCE_QUOTE, "url": MAX_SOURCE_URL}.get(key, 300)
                text = _cut(value, limit)
                if text is not None:
                    source[key] = text
            elif key in ("read", "cited", "found"):
                if value is True:
                    source[key] = True
                elif value is False and key == "read":
                    source[key] = False
            else:
                source[key] = copy.deepcopy(value)
        out.append(source)  # type: ignore[arg-type]
    return out


def _clean_notices(raw: Any) -> Optional[list[str]]:
    if not isinstance(raw, list):
        return None
    out: list[str] = []
    for item in raw:
        if isinstance(item, str) and item.strip() and item[:MAX_NOTICE_CHARS] not in out:
            out.append(item[:MAX_NOTICE_CHARS])
    return out[:MAX_NOTICES]


def _clean_artifact_refs(raw: Any) -> Optional[list[dict]]:
    """Message.artifacts as it is stored; entries of the wrong shape are dropped."""
    if not isinstance(raw, list):
        return None
    out: list[dict] = []
    for item in raw[:artifacts_mod.MAX_PER_MESSAGE]:
        if not isinstance(item, dict) or not valid_id(item.get("id")):
            continue
        version = item.get("version")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            continue
        kind = item.get("kind") if item.get("kind") in ARTIFACT_KINDS else "code"
        at = item.get("at")
        out.append({"at": at if isinstance(at, int) and not isinstance(at, bool) and 0 <= at < 1000 else len(out),
                    "id": item["id"], "version": version,
                    "title": _cut(item.get("title"), artifacts_mod.MAX_TITLE) or "",
                    "kind": kind, "language": _cut(item.get("language"), artifacts_mod.MAX_LANGUAGE) or ""})
    return out


_STEP_STATES = ("todo", "doing", "done")


def clean_checklist(raw: Any) -> list[dict]:
    """A thread's checklist as it is stored: at most MAX_CHECKLIST steps with a text; at most
    one step is "doing" (the first that says so)."""
    out: list[dict] = []
    doing = False
    if not isinstance(raw, list):
        return out
    for item in raw:
        if len(out) >= MAX_CHECKLIST:
            break
        if isinstance(item, str):
            item = {"text": item}
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            continue
        text = _one_line(item["text"])[:MAX_CHECK_TEXT].strip()
        if not text:
            continue
        state = item.get("state") if item.get("state") in _STEP_STATES else "todo"
        if state == "doing":
            state = "todo" if doing else "doing"
            doing = True
        out.append({"text": text, "state": state})
    return out


def clean_thread(raw: Any) -> Optional[ThreadInfo]:
    """Chat.thread as it is stored, or None when it is unusable."""
    if not isinstance(raw, dict) or raw.get("state") not in THREAD_STATES:
        return None
    info: dict[str, Any] = {"state": raw["state"]}
    for key, limit in (("task", MAX_THREAD_TASK), ("result", MAX_THREAD_RESULT), ("question", MAX_THREAD_QUESTION),
                       ("note", MAX_NOTICE_CHARS), ("startedBy", MAX_VIA), ("createdAt", 40), ("startedAt", 40),
                       ("finishedAt", 40)):
        if isinstance(raw.get(key), str) and raw[key]:
            info[key] = raw[key][:limit]
    if valid_id(raw.get("parentId")):
        info["parentId"] = raw["parentId"]
    checklist = clean_checklist(raw.get("checklist"))
    if checklist:
        info["checklist"] = checklist
    options = [_one_line(o)[:MAX_THREAD_OPTION] for o in raw.get("options") or () if isinstance(o, str) and o.strip()] \
        if isinstance(raw.get("options"), list) else []
    if options and info.get("question"):
        info["options"] = options[:MAX_THREAD_OPTIONS]
    turns = raw.get("turns")
    if isinstance(turns, int) and not isinstance(turns, bool) and turns > 0:
        info["turns"] = min(turns, 10_000)
    if raw.get("reported") is True:
        info["reported"] = True
    return info  # type: ignore[return-value]


def _clean_tools(raw: Any) -> Optional[dict]:
    """A tidy copy of Chat.tools (None: not an object). ``screen`` is never kept: screen
    control lives in memory only, so nothing on disk can switch it on."""
    if not isinstance(raw, dict):
        return None
    tools: dict[str, Any] = {"web": raw.get("web") is True}
    by = _cut(raw.get("webBy"), MAX_VIA)
    if by:
        tools["webBy"] = by
    for key, value in raw.items():
        if key not in ("web", "webBy") and not (isinstance(key, str) and key.startswith("screen")):
            tools[key] = copy.deepcopy(value)
    return tools


def check_effort(value: Any) -> str:
    """A thinking level from a client: one of EFFORTS, else UserError (400)."""
    if not isinstance(value, str) or value not in EFFORTS:
        raise UserError(MSG_EFFORT)
    return value


def chat_effort(chat: Chat) -> str:
    """The chat's thinking level ("auto" when it has none)."""
    value = chat.get("effort")
    return value if value in _STORED_EFFORTS else "auto"


def _set_effort(record: dict, effort: str) -> None:
    if effort in _STORED_EFFORTS:
        record["effort"] = effort
    else:
        record.pop("effort", None)


def _merge_fields(base: dict, fields: dict) -> dict:
    """Request fields ``fields`` over ``base``; ``chat_template_kwargs`` are merged, not replaced."""
    out = {**base, **fields}
    a, b = base.get("chat_template_kwargs"), fields.get("chat_template_kwargs")
    if isinstance(a, dict) and isinstance(b, dict):
        out["chat_template_kwargs"] = {**a, **b}
    return out


def _clean_message(raw: Any, _depth: int = 0) -> Optional[Message]:
    """A tidy copy of a stored message, or None if it is unusable. A ``steps``, ``sources``,
    ``notices``, ``stepsSummary`` or ``via`` value of the wrong shape is dropped; the message
    itself stays. Its other versions (``alts``) are cleaned the same way."""
    if not isinstance(raw, dict) or raw.get("role") not in _ROLES:
        return None
    mid = raw.get("id")
    msg: dict[str, Any] = {
        "id": mid if isinstance(mid, str) and 0 < len(mid) <= 64 else new_message_id(),
        "role": raw["role"],
        "content": raw["content"] if isinstance(raw.get("content"), str) else "",
    }
    images = raw.get("images")
    if isinstance(images, list):
        kept = [i for i in images if isinstance(i, str)]
        if kept:
            msg["images"] = kept
    for key in ("reasoning", "modelId", "modelName", "createdAt"):
        if isinstance(raw.get(key), str):
            msg[key] = raw[key]
    if isinstance(raw.get("stats"), dict):
        msg["stats"] = copy.deepcopy(raw["stats"])
    if raw.get("pending") is True:
        msg["pending"] = True
    if isinstance(raw.get("error"), str) and raw["error"]:
        msg["error"] = raw["error"]
    if raw.get("truncated") is True:
        msg["truncated"] = True
    if isinstance(raw.get("via"), str) and raw["via"]:
        msg["via"] = raw["via"][:MAX_VIA]
    for key, clean in (("steps", _clean_steps), ("sources", _clean_sources), ("notices", _clean_notices)):
        items = clean(raw[key]) if key in raw else None
        if items:
            msg[key] = items
    if isinstance(raw.get("stepsSummary"), str) and raw["stepsSummary"]:
        msg["stepsSummary"] = raw["stepsSummary"][:MAX_STEPS_SUMMARY]
    for key in ("effort", "retryEffort"):
        if raw.get(key) in _STORED_EFFORTS:
            msg[key] = raw[key]
    if raw.get("spoken") is True and raw["role"] == "user":
        msg["spoken"] = True
    if raw["role"] == "assistant":
        reaction = clean_reaction(raw.get("reaction"))
        if reaction is not None:
            msg["reaction"] = reaction
        if isinstance(raw.get("retryNote"), str) and raw["retryNote"].strip():
            msg["retryNote"] = raw["retryNote"][:MAX_FEEDBACK_NOTE + 300]
    versions = _clean_versions(raw.get("alts"), raw.get("alt"), _depth)
    if versions is not None:
        msg["alts"], msg["alt"] = versions
    refs = _clean_artifact_refs(raw.get("artifacts"))
    if refs:
        msg["artifacts"] = refs
    record = council_mod.clean_record(raw.get("council")) if raw.get("role") == "assistant" else None
    if record is not None:
        msg["council"] = record  # type: ignore[typeddict-unknown-key]
    for key, value in raw.items():  # keep fields from newer versions
        if key not in _MESSAGE_KEYS:
            msg[key] = copy.deepcopy(value)
    return msg  # type: ignore[return-value]


def clean_reaction(raw: Any) -> Optional[dict]:
    """A stored or sent Reaction, or None when it isn't one."""
    if not isinstance(raw, dict) or raw.get("value") not in ("up", "down"):
        return None
    out: dict[str, Any] = {"value": raw["value"]}
    if raw["value"] == "down" and isinstance(raw.get("reasons"), list):
        reasons = [r for r in FEEDBACK_REASONS if r in raw["reasons"]]
        if reasons:
            out["reasons"] = reasons
    note = raw.get("note")
    if isinstance(note, str) and note.strip():
        out["note"] = " ".join(note.split())[:MAX_FEEDBACK_NOTE]
    if isinstance(raw.get("at"), str) and raw["at"]:
        out["at"] = raw["at"][:40]
    return out


def _clean_versions(alts: Any, alt: Any, depth: int) -> Optional[tuple[list, int]]:
    """(alts, alt) as stored: two or more versions, exactly one of them None (the one shown)."""
    if (depth >= MAX_VERSION_DEPTH or not isinstance(alts, list) or isinstance(alt, bool)
            or not isinstance(alt, int) or not 0 <= alt < len(alts) or alts[alt] is not None):
        return None
    out: list = []
    shown = -1
    for k, tail in enumerate(alts):
        if k == alt:
            shown = len(out)
            out.append(None)
            continue
        if not isinstance(tail, list):
            continue
        kept = [m for m in (_clean_message(x, depth + 1) for x in tail) if m is not None]
        if kept:
            out.append(kept)
    if len(out) < 2:
        return None
    while len(out) > MAX_VERSIONS:  # (the oldest go first)
        drop = 0 if shown != 0 else 1
        del out[drop]
        if drop < shown:
            shown -= 1
    return out, shown


def has_versions(message: Any) -> bool:
    """The message is where the chat has other versions (it stores ``alts``)."""
    return (isinstance(message, dict) and isinstance(message.get("alts"), list) and len(message["alts"]) >= 2
            and isinstance(message.get("alt"), int) and not isinstance(message.get("alt"), bool)
            and 0 <= message["alt"] < len(message["alts"]))


def light_message(message: Any) -> Any:
    """A Message as clients get it: ``versionCount`` and ``version`` in place of the stored
    versions (which can be large), and nothing that is only for Oracle itself."""
    if not isinstance(message, dict) or not any(k in message for k in _STORED_ONLY):
        return message
    out = {k: v for k, v in message.items() if k not in _STORED_ONLY}
    if has_versions(message):
        out["versionCount"] = len(message["alts"])
        out["version"] = message["alt"]
    return out


def light_chat(chat: Any) -> Any:
    """A Chat as clients get it (``light_message`` for every message)."""
    if not isinstance(chat, dict) or not isinstance(chat.get("messages"), list):
        return chat
    return {**chat, "messages": [light_message(m) for m in chat["messages"]]}


def light_event(event: Any) -> Any:
    if isinstance(event, dict) and isinstance(event.get("message"), dict):
        return {**event, "message": light_message(event["message"])}
    return event


def _versions_here(msgs: list, i: int) -> list:
    """Every version at ``msgs[i]`` as the whole rest of the chat from there, the one shown
    included in its place. The messages themselves are not changed (the first one is copied
    without its versions)."""
    head = msgs[i]
    tail = [{k: v for k, v in head.items() if k not in ("alts", "alt")}, *msgs[i + 1:]]
    if not has_versions(head):
        return [tail]
    out = list(head["alts"])
    out[head["alt"]] = tail
    return out


def _with_versions(head: dict, versions: list) -> dict:
    """``head`` carrying ``versions`` (one of them None: ``head``'s own place), oldest first and
    at most MAX_VERSIONS of them. A copy; one version alone is no versions."""
    out = {k: v for k, v in head.items() if k not in ("alts", "alt")}
    versions = list(versions)
    shown = versions.index(None)
    while len(versions) > MAX_VERSIONS:
        drop = 0 if shown != 0 else 1
        del versions[drop]
        if drop < shown:
            shown -= 1
    if len(versions) >= 2:
        out["alts"], out["alt"] = versions, shown
    return out


def _show_version(msgs: list, i: int, versions: list, k: int) -> None:
    """``msgs[i:]`` becomes version ``k`` of ``versions`` (whole tails); the rest are kept on its
    first message."""
    tail = versions[k]
    rest = list(versions)
    rest[k] = None
    msgs[i:] = [_with_versions(tail[0], rest), *tail[1:]]


def reaction_text(reaction: Any) -> str:
    """A Reaction in words: "a thumbs down (Too long): “keep it short”"."""
    r = clean_reaction(reaction)
    if r is None:
        return ""
    text = "a thumbs up" if r["value"] == "up" else "a thumbs down"
    if r.get("reasons"):
        text += f" ({', '.join(r['reasons'])})"
    if r.get("note"):
        text += f": “{r['note']}”"
    return text


def _clean_queue(raw: Any) -> list[QueuedMessage]:
    """The stored waiting messages of a chat; entries of the wrong shape are dropped."""
    out: list[QueuedMessage] = []
    if not isinstance(raw, list):
        return out
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict) or len(out) >= MAX_QUEUE:
            continue
        qid, content = item.get("id"), item.get("content")
        if not valid_id(qid) or qid in seen or not isinstance(content, str):
            continue
        raw_images = item.get("images")
        images = [i for i in raw_images if isinstance(i, str)] if isinstance(raw_images, list) else []
        if not content.strip() and not images:
            continue
        clean: QueuedMessage = {"id": qid, "content": content}
        if images:
            clean["images"] = images
        if isinstance(item.get("via"), str) and item["via"]:
            clean["via"] = item["via"][:MAX_VIA]
        clean["createdAt"] = item["createdAt"] if isinstance(item.get("createdAt"), str) else now_iso()
        if item.get("effort") in EFFORTS:
            clean["effort"] = item["effort"]
        if item.get("council") in council_mod.STYLES:
            clean["council"] = item["council"]  # type: ignore[typeddict-unknown-key]
        seen.add(qid)
        out.append(clean)
    return out


def _waiting_words(chat: Chat) -> list[str]:
    """What the person wrote while the reply was being written. It is sent when the reply ends, but a limit
    in it ("stop changing files, ask me first") holds from the next step on (Oracle 3.12)."""
    return [q["content"] for q in chat.get("queue") or [] if isinstance(q.get("content"), str)
            and not str(q.get("via") or "").startswith("oracle")]


def chat_queue(chat: Chat) -> list[QueuedMessage]:
    """A copy of the chat's waiting messages (oldest first)."""
    return copy.deepcopy(list(chat.get("queue") or []))


def _clean_chat(raw: Any, chat_id: str) -> Chat:
    """A tidy deep copy of a stored chat (without the transient "generating")."""
    if not isinstance(raw, dict):
        raise ValueError("a chat file must hold a JSON object")
    created = raw.get("createdAt") if isinstance(raw.get("createdAt"), str) and raw.get("createdAt") else now_iso()
    msgs = raw.get("messages") if isinstance(raw.get("messages"), list) else []
    chat: dict[str, Any] = {
        "id": chat_id,
        "title": raw["title"] if isinstance(raw.get("title"), str) else "",
        "systemPrompt": raw["systemPrompt"] if isinstance(raw.get("systemPrompt"), str) else "",
        "createdAt": created,
        "updatedAt": raw["updatedAt"] if isinstance(raw.get("updatedAt"), str) and raw.get("updatedAt") else created,
        "starred": raw.get("starred") is True,
        "messages": [m for m in (_clean_message(x) for x in msgs) if m is not None],
    }
    if valid_id(raw.get("projectId")):
        chat["projectId"] = raw["projectId"]
    tools = _clean_tools(raw.get("tools"))
    if tools is not None:
        chat["tools"] = tools
    if isinstance(raw.get("systemPromptBy"), str) and raw["systemPromptBy"]:
        chat["systemPromptBy"] = raw["systemPromptBy"][:MAX_VIA]
    if raw.get("effort") in _STORED_EFFORTS:
        chat["effort"] = raw["effort"]
    if raw.get("council") in council_mod.STORED_STYLES:
        chat["council"] = raw["council"]
    queue = _clean_queue(raw.get("queue"))
    if queue:
        chat["queue"] = queue
    if raw.get("kind") in CHAT_KINDS and chat.get("projectId"):
        chat["kind"] = raw["kind"]
        thread = clean_thread(raw.get("thread")) if raw["kind"] == "thread" else None
        if thread is not None:
            chat["thread"] = thread
        elif raw["kind"] == "thread":
            del chat["kind"]  # a thread without its record is an ordinary chat of the project
    if raw.get("temporary") is True:
        chat["temporary"] = True
    for key, value in raw.items():
        if key not in _CHAT_KEYS:
            chat[key] = copy.deepcopy(value)
    return chat  # type: ignore[return-value]


# Tools of Oracle's own (Oracle 2.6) whose results are a sentence of Oracle's and nothing else.
# A reply that used only these had no outside text in its context.
_NO_OUTSIDE_TEXT = {"memory": ("remember",), "reminder": ("set_reminder", "cancel_reminder")}


def _brings_outside_text(step: Any) -> bool:
    return not (isinstance(step, dict) and step.get("tool") in _NO_OUTSIDE_TEXT.get(step.get("kind"), ()))


def _has_outside_text(chat: Chat) -> bool:
    """True when a reply in this chat may have had outside text in its context: the chat is in
    a project, or one of its replies has sources or used a tool that brings text in (a web
    page, a file, the screen, an earlier chat, what a program printed). Setting a reminder or
    saving a memory line brings none: an ordinary chat stays ordinary after it, and the links
    its later replies write stay links (see ``_seal_reply``)."""
    if chat.get("projectId"):
        return True
    for msg in chat.get("messages") or ():
        if not isinstance(msg, dict):
            continue
        steps = msg.get("steps")
        if msg.get("sources") or (steps and (not isinstance(steps, list) or any(map(_brings_outside_text, steps)))):
            return True
    return False


def shown_later(chat: Chat, text: str) -> str:
    """Words a model wrote earlier that Oracle shows later as a message of its own (a reminder),
    made as safe as a reply is: no control tokens, no tool-call markup, and no link the chat is
    not entitled to (``_seal_reply``). The model may have written them with a web page in front
    of it; without this, a page could plant a link that turns up, clickable, days later."""
    return texts.guard_links(texts.strip_call_markup(defang(text)), _allowed_addresses(chat))


def _allowed_addresses(chat: Chat) -> set[str]:
    """What a reply in this chat may link to: the addresses of all web sources of the chat and
    every address in a message the user typed."""
    allowed: set[str] = set()
    for msg in chat.get("messages") or ():
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "user" and isinstance(msg.get("content"), str):
            allowed.update(texts.find_addresses(msg["content"]))
        for source in msg.get("sources") or ():
            if isinstance(source, dict) and isinstance(source.get("url"), str):
                allowed.add(source["url"])
    return allowed


def _seal_reply(chat: Chat, msg: Message, outside: bool) -> None:
    """What a reply needs before it is final, whether it ended well, with an error or in a
    crash. In this order:

    * ``outside`` (the reply had tools, or outside text in its context): tool-call markup the
      model wrote as plain text is taken out, and every link the reply was not entitled to
      becomes plain text (``oracle.tools.prompt.guard_links``).
    * ``cited`` is set on each source whose ``[n]`` stands in the text outside code.
    * ``stepsSummary`` is written for a reply that has steps, and an answer whose web searches
      all failed gets the notice that says so (``oracle.tools.prompt.step_notices``).
    * Steps that were still running or waiting become ``stopped``."""
    content = msg.get("content") if isinstance(msg.get("content"), str) else ""
    if outside and content:
        content = texts.strip_call_markup(content)
        content = texts.guard_links(content, _allowed_addresses(chat))
        msg["content"] = content
    sources = msg.get("sources")
    if isinstance(sources, list) and sources:
        cited = texts.cited_numbers(content)
        for source in sources:
            if isinstance(source, dict):
                if source.get("n") in cited:
                    source["cited"] = True
                else:
                    source.pop("cited", None)
    steps = msg.get("steps")
    if isinstance(steps, list) and steps:
        stats = msg.get("stats") if isinstance(msg.get("stats"), dict) else {}
        summary = texts.steps_summary(steps, stats.get("thinkingMs") or 0)
        if summary:
            msg["stepsSummary"] = summary
        if content.strip() and not msg.get("error"):  # (an answer that had to do without its search)
            notices = msg.get("notices") if isinstance(msg.get("notices"), list) else []
            for text in texts.step_notices(steps):
                if text not in notices and len(notices) < MAX_NOTICES:
                    notices.append(text)
            if notices:
                msg["notices"] = notices
        for step in steps:
            if isinstance(step, dict) and step.get("status") in ("running", "waiting"):
                step["status"] = "stopped"
                step.pop("ask", None)
                step.pop("askId", None)
                step.pop("autoWhy", None)


def _recover_pending(chat: Chat) -> bool:
    """Mark replies left half-written by a crash as interrupted, and finish what the reply
    would have got at its end (see _seal_reply). True if any changed."""
    changed = False
    for msg in chat["messages"]:
        if msg.get("pending"):
            msg.pop("pending", None)
            if not msg.get("error"):
                msg["error"] = INTERRUPTED
            _seal_reply(chat, msg, _has_outside_text(chat))
            changed = True
    return changed


def _summary(chat: Chat) -> ChatSummary:
    preview = ""
    for msg in reversed(chat["messages"]):
        text = msg.get("content") or ""
        if text.strip():
            preview = _one_line(text)[:PREVIEW_CHARS]
            break
    summary: ChatSummary = {"id": chat["id"], "title": chat["title"], "updatedAt": chat["updatedAt"],
                            "preview": preview, "generating": False, "messages": len(chat["messages"]),
                            "starred": bool(chat.get("starred"))}
    if chat.get("projectId"):
        summary["projectId"] = chat["projectId"]
    if chat.get("kind") in CHAT_KINDS:
        summary["kind"] = chat["kind"]
        thread = chat.get("thread")
        if chat["kind"] == "thread" and isinstance(thread, dict):
            # (the list needs what a thread's row shows, not the whole task)
            summary["thread"] = {k: copy.deepcopy(v) for k, v in thread.items() if k != "task"}  # type: ignore[typeddict-item]
    return summary


def _list_sig(summary: Any) -> tuple:
    """What of a chat's summary the chat list shows, apart from the preview of a reply being
    written (which changes with every word)."""
    thread = summary.get("thread") if isinstance(summary.get("thread"), dict) else {}
    return (summary.get("title"), summary.get("messages"), summary.get("starred"), summary.get("projectId"),
            summary.get("kind"), json.dumps(thread, sort_keys=True, default=str))


def _encode(record: Chat) -> bytes:
    try:
        return json.dumps(record, ensure_ascii=False, indent=1).encode("utf-8")
    except UnicodeEncodeError:  # lone surrogates: escape them instead of failing the save
        return json.dumps(record, ensure_ascii=True, indent=1).encode("ascii")


def _unlink(path: Path) -> None:
    for attempt in range(5):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:  # Windows: an antivirus scanner may hold the file for a moment
            if sys.platform != "win32" or attempt == 4:
                raise
            time.sleep(0.03 * (attempt + 1))


# ---------------------------------------------------------------------------
# History sent to the model
# ---------------------------------------------------------------------------


def _said_aloud(chat: Chat, upto: int) -> bool:
    """The person's message that the reply at ``upto`` answers was said aloud in a voice
    conversation (Oracle 2.2)."""
    messages = (chat.get("messages") or [])[:upto]
    newest = next((m for m in reversed(messages) if isinstance(m, dict) and not m.get("pending")
                   and m.get("role") == "user"), None)
    return newest is not None and newest.get("spoken") is True


def _picture_note(count: int) -> str:
    return "[picture]" if count == 1 else f"[{count} pictures]"


# Added to the system message when the newest user message was said aloud (a voice conversation):
# the reply will be read out by Oracle's voice, so it should sound like talking, not a document.
SPOKEN_GUIDE = (
    "The person is talking with you by voice, and your reply will be read aloud. Answer the way "
    "you would speak: warm, natural sentences, usually two to four of them, and say more only "
    "when they ask for detail. Don't use headings, lists, tables, links or emoji. If the answer "
    "truly needs code, say what it does in a sentence first: code is shown in the chat but not read "
    "aloud.")


# Added to the system message of a reply written again after the person gave the one before a
# thumbs down (Retry): what they said about it.
RETRY_GUIDE = ("You are answering the newest message again. The person gave your earlier answer to it "
               "{feedback}. Write a better answer that fixes that.")


def _system_text(chat: Chat, system_extra: str = "", persona: str = "") -> str:
    """The one system message of a request: Oracle's personality (``oracle.persona``), the
    chat's own system prompt, then ``system_extra``."""
    system = chat.get("systemPrompt") if isinstance(chat.get("systemPrompt"), str) else ""
    parts = (persona, system, system_extra)
    return "\n\n".join(p for p in parts if isinstance(p, str) and p.strip())


def _old_artifacts_shortened(messages: Sequence[Any]) -> dict[int, str]:
    """``{id(message): text}`` for the earlier replies that hold an artifact a later reply wrote
    again: in the request, the old version is one line that says so (``oracle.artifacts``), so a
    document that is improved five times is not read five times."""
    out: dict[int, str] = {}
    newer: set[str] = set()
    for msg in reversed(messages):
        if not isinstance(msg, dict) or msg.get("pending") or msg.get("role") != "assistant":
            continue
        text = msg.get("content")
        if not isinstance(text, str) or "rtifact" not in text and "RTIFACT" not in text:
            continue
        found = [f for f in artifacts_mod.parse(text) if f.closed]
        if not found:
            continue
        if newer:
            short = artifacts_mod.shorten_old(text, newer)
            if short != text:
                out[id(msg)] = short
        newer.update(artifacts_mod.title_key(f.title) for f in found)
    return out


STAMP_LATE_SECONDS = 120  # a message answered later than this is also told the time now


def local_time(stamp: Any) -> Optional[datetime]:
    """An ISO time of a chat (``createdAt``) in the PC's local time, naive. None: not a time."""
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        return moment.astimezone().replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        return None


def _stamp(msg: Message, now: Optional[datetime]) -> str:
    """The line that says when a user message was sent ("" when the chat does not know), and
    for the newest one (``now`` given) the time now when that is much later, or when the
    message has no time of its own."""
    sent = local_time(msg.get("createdAt"))
    if sent is None:
        return texts.now_line(now) if now is not None else ""
    line = texts.stamp_text(sent)
    if now is not None and abs((now - sent).total_seconds()) > STAMP_LATE_SECONDS:
        line = f"{line}\n{texts.now_line(now)}"
    return line


EARLIER_CALLS = 6  # at most this many calls of an earlier reply are sent again, its last ones
EARLIER_CALLS_CHARS = 3_000  # ... and this much text of theirs
EARLIER_CODE_CHARS = 700
EARLIER_OUTPUT_CHARS = 500
WORK_NOTES_CHARS = 6_000  # ... and of the notes a long reply took (Oracle 3.12)
_EARLIER_CODE = {"run_command": "command", "run_python": "code"}  # (a search is told by the sources line)


def _short(text: str, limit: int) -> str:
    """``text`` in at most about ``limit`` characters: its beginning and its end."""
    text = text.strip()
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    return f"{text[:head].rstrip()}\n[... {len(text) - limit:,} characters left out ...]\n{text[-(limit - head):].lstrip()}"


def _earlier_calls(msg: Message, tools: Collection[str], tags: Collection[str]) -> list[dict]:
    """The commands and programs an earlier reply really ran, as the request's own
    call and result messages, shortened. Always the same for the same reply, so the model's
    cache of an earlier turn stays good. Only calls of tools the new reply has too."""
    steps = msg.get("steps")
    if not isinstance(steps, list) or not tools:
        return []
    found: list[list[dict]] = []
    room = EARLIER_CALLS_CHARS
    for step in reversed(steps):
        name = step.get("tool") if isinstance(step, dict) else None
        if name not in _EARLIER_CODE or name not in tools or step.get("status") not in ("done", "error", "refused"):
            continue
        given = step.get("code")
        if not isinstance(given, str) or not given.strip():
            continue
        args = json.dumps({_EARLIER_CODE[name]: defang(_short(given, EARLIER_CODE_CHARS), tags)}, ensure_ascii=False)
        told = [str(step[k]) for k in ("error", "problem", "result") if isinstance(step.get(k), str) and step[k].strip()]
        text = ". ".join(dict.fromkeys(t.strip().rstrip(".") for t in told)) or \
            {"done": "It ended well", "refused": "The user said no"}.get(str(step.get("status")), "It did not work")
        output = step.get("output")
        if isinstance(output, str) and output.strip():
            text = f"{text}. What it printed:\n{_short(output, EARLIER_OUTPUT_CHARS)}"
        elif step.get("status") == "done":
            text = f"{text}. It printed nothing."
        text = f"{defang(text, tags)}\n(Shortened, from an earlier reply. Things may have changed since: look again when it matters.)"
        room -= len(args) + len(text)
        if room < 0 and found:
            break
        # (nine letters and digits: some templates take no other id)
        call_id = hashlib.sha256(f"{msg.get('id')}/{step.get('id')}".encode()).hexdigest()[:9]
        found.append([
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}]},
            {"role": "tool", "tool_call_id": call_id, "name": name, "content": text}])
        if len(found) >= EARLIER_CALLS or room < 0:
            break
    return [message for pair in reversed(found) for message in pair]


def _call_chars(message: dict) -> int:
    return len(message.get("content") or "") + sum(len(c["function"]["arguments"]) for c in message.get("tool_calls") or ())


def _untrue_note(msg: Message, asked: str) -> str:
    """What the model is told, with the person's next message, about its reply ``msg`` when that
    said it did or checked something and did not: the line the person saw under it."""
    lines = [n for n in msg.get("notices") or () if isinstance(n, str) and n in claims.NOTICES]
    if not lines and not claims.any_steps(msg) and claims.unchecked(msg.get("content"), asked):
        lines = [claims.UNCHECKED]  # (a reply from before Oracle looked for this)
    return f"(Oracle's note on your reply above: {' '.join(lines)})" if lines else ""


def _work_notes(msg: Message, tags: Collection[str]) -> str:
    """The newest notes a long reply took on its work (Oracle 3.12), told with the person's next message:
    the steps themselves are not sent again, so "go on" would have nothing to go by."""
    steps = msg.get("steps") if isinstance(msg.get("steps"), list) else []
    notes = next((s["note"] for s in reversed(steps) if isinstance(s, dict) and s.get("tool") == texts.NOTE_TOOL
                  and isinstance(s.get("note"), str) and s["note"].strip()), "")
    return texts.EARLIER_NOTES.format(notes=defang(_short(notes, WORK_NOTES_CHARS), tags)) if notes else ""


def build_history(chat: Chat, upto: Optional[int] = None, max_chars: Optional[int] = None, *,
                  old_pictures: bool = True, system_extra: str = "", user_prefix: str = "",
                  tags: Collection[str] = (), can_read_pages: bool = False,
                  stamps: bool = False, now: Optional[datetime] = None, persona: str = "",
                  tools: Collection[str] = ()) -> list[dict]:
    """The OpenAI ``messages`` for a reply to ``chat["messages"][:upto]``.

    * ``persona`` (Oracle 2.8): the personality, at the very top of the system message.

    * ``stamps`` (Oracle 2.6, the setting ``tellTime``): every user message begins with a line
      that says when it was sent, in the PC's local time (``oracle.tools.prompt.stamp_text``;
      the house text explains it). That line never changes, so the model's cache of an earlier
      turn stays good. The newest message gets a second line with the time ``now`` (local,
      naive) when it is answered more than ``STAMP_LATE_SECONDS`` after it was sent. That
      second line is in this one request only: the next turn sends the message without it
      (so that turn, and only that one, is read again by the model).

    * The chat's system prompt first (none if it is empty). ``system_extra`` (the project
      block and the tools section) is appended to it after a blank line, or is the system
      message when the chat has no prompt: there is never a second system message.
    * ``user_prefix`` (passages from project files) is put in front of the text of the newest
      user message, in the request only.
    * An earlier reply that has ``sources`` or ``steps`` may echo text from a page or a file
      (and so may a reminder, which a model wrote in an earlier reply),
      so it goes through ``defang`` (``tags``: the control tags of the answering model's own
      template). One with web sources gets one more last line that lists them and says that
      the page text is gone (``oracle.tools.prompt.sources_line``; ``can_read_pages``: the
      reply being written has the ``read_page`` tool).
    * ``tools`` (Oracle 3.8.1): the names of the tools the reply being written has. The commands
      and programs of an earlier reply stand before its text as the calls they were,
      with a short form of what came back (``_earlier_calls``). A model that sees only "Let me
      check: ... Found it." learns to write that instead of looking; and it can't tell what was
      really tried. Nothing else that tools returned is sent again. A reply that says it
      checked something and did not is followed by the note that nothing was (``_untrue_note``).
    * An artifact in an earlier reply that a later reply wrote again (the same title) is
      replaced by one line that says so; the newest version of every artifact stays whole.
    * Pending replies and assistant messages without text (e.g. failed or
      stopped before writing anything) are left out; a reply stopped part-way
      keeps its partial text.
    * Pictures become ``[{"type": "text"}, {"type": "image_url"}]`` parts.
      With ``old_pictures=False`` (the answering model can't read pictures)
      only the newest user message keeps its pictures; in every earlier
      message a short note ("[picture]") stands in their place, so a chat that
      once had a picture in it still works with a text-only model.
    * Consecutive messages of the same role are merged (chat templates of many
      models require user/assistant turns to alternate).
    * When the text exceeds ``max_chars`` (default ``MAX_HISTORY_CHARS``), the
      oldest turns are left out; the system prompt and the last user message
      are always kept. The whole system message counts inside ``max_chars``.
    """
    limit = MAX_HISTORY_CHARS if max_chars is None else max_chars
    messages = chat.get("messages") or []
    answering = messages[upto] if upto is not None and 0 <= upto < len(messages) else None
    if upto is not None:
        messages = messages[:upto]
    newest_user = next((m for m in reversed(messages) if isinstance(m, dict) and not m.get("pending")
                        and m.get("role") == "user"), None)
    shorter = _old_artifacts_shortened(messages)
    turns: list[tuple[str, list[str], list[str], list[dict]]] = []
    asked = ""  # the person's message before the reply that is looked at
    feedback = ""  # the person's thumbs up or down on the reply before: told with their next message
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("pending"):
            continue
        role = msg.get("role")
        text = msg.get("content") if isinstance(msg.get("content"), str) else ""
        text = shorter.get(id(msg), text)
        has_text = bool(text.strip())
        images: list[str] = []
        if role == "user" and feedback and (has_text or msg.get("images")):
            text = f"{feedback}\n\n{text}" if has_text else feedback
            has_text, feedback = True, ""
        calls: list[dict] = []
        if role == "user":
            asked = msg["content"] if isinstance(msg.get("content"), str) else ""
            images = [u for u in (msg.get("images") or []) if isinstance(u, str)]
            if not has_text and not images:
                continue
            if images and not old_pictures and msg is not newest_user:
                note = _picture_note(len(images))
                text = f"{text}\n\n{note}" if has_text else note
                has_text, images = True, []
            if msg is newest_user and isinstance(user_prefix, str) and user_prefix.strip():
                text = f"{user_prefix}\n\n{text}" if has_text else user_prefix
                has_text = True
            if stamps:
                stamp = _stamp(msg, now if msg is newest_user else None)
                if stamp:
                    text = f"{stamp}\n{text}" if has_text else stamp
                    has_text = True
        elif role == "assistant":
            said = reaction_text(msg.get("reaction"))
            feedback = f"(About your reply above, I gave {said}.)" if said else ""
            notes = _work_notes(msg, tags)
            if notes:
                feedback = f"{notes}\n{feedback}" if feedback else notes
            note = _untrue_note(msg, asked)
            if note:
                feedback = f"{note}\n{feedback}" if feedback else note
            calls = _earlier_calls(msg, tools, tags)
            if not has_text and not calls:
                continue
            if msg.get("sources") or msg.get("steps") or msg.get("reminder"):
                text = defang(text, tags)
                line = texts.sources_line(msg.get("sources") or [], can_read=can_read_pages) \
                    if isinstance(msg.get("sources"), list) else ""
                if line:
                    text = f"{text.rstrip()}\n\n{line}"
        else:
            continue
        if turns and turns[-1][0] == role:
            if has_text:
                turns[-1][1].append(text)
            turns[-1][2].extend(images)
            turns[-1][3].extend(calls)
        else:
            turns.append((role, [text] if has_text else [], images, calls))
    while turns and turns[0][0] != "user":
        turns.pop(0)

    system = _system_text(chat, system_extra, persona)
    if newest_user is not None and newest_user.get("spoken") is True:
        system = f"{system}\n\n{SPOKEN_GUIDE}" if system else SPOKEN_GUIDE
    retry_note = answering.get("retryNote") if isinstance(answering, dict) else None
    if isinstance(retry_note, str) and retry_note.strip():
        note = RETRY_GUIDE.format(feedback=retry_note.strip())
        system = f"{system}\n\n{note}" if system else note
    sizes = [sum(len(t) for t in parts) + sum(_call_chars(c) for c in calls) for _, parts, _, calls in turns]
    total = len(system) + sum(sizes)
    users = [i for i, t in enumerate(turns) if t[0] == "user"]
    last_user = users[-1] if users else len(turns)
    start = 0
    while total > limit and start < last_user:
        end = start + 1
        while end < len(turns) and turns[end][0] != "user":
            end += 1
        total -= sum(sizes[start:end])
        start = end
    turns = turns[start:]

    out: list[dict] = []
    if system:
        out.append({"role": "system", "content": system})
    for role, pieces, images, calls in turns:
        text = "\n\n".join(pieces)
        out.extend(calls)
        if calls and not text:
            continue  # (stopped before it had an answer: what it did still happened)
        if role == "user" and images:
            parts: list[dict] = [{"type": "text", "text": text}] if text else []
            parts.extend({"type": "image_url", "image_url": {"url": u}} for u in images)
            out.append({"role": "user", "content": parts})
        else:
            out.append({"role": role, "content": text})
    return out


def _without_old_pictures(history: list[dict]) -> Optional[list[dict]]:
    """``history`` with the pictures of every message but the last one replaced by the
    "[picture]" note, or None when there are none."""
    out = list(history)
    changed = False
    for i, message in enumerate(history[:-1]):
        parts = message.get("content")
        if message.get("role") != "user" or not isinstance(parts, list):
            continue
        pictures = sum(1 for p in parts if isinstance(p, dict) and p.get("type") == "image_url")
        if not pictures:
            continue
        text = "\n\n".join(p["text"] for p in parts if isinstance(p, dict) and p.get("type") == "text"
                           and isinstance(p.get("text"), str) and p["text"])
        note = _picture_note(pictures)
        out[i] = {"role": "user", "content": f"{text}\n\n{note}" if text else note}
        changed = True
    return out if changed else None


def _without_oldest_turns(history: list[dict], tokens: float) -> Optional[list[dict]]:
    """``history`` without its oldest turn (a user message and what follows it up to the next
    user message), and without further turns until about ``tokens`` estimated tokens are gone.
    The system message and the newest user message always stay. None: nothing left to drop."""
    start = 1 if history and history[0].get("role") == "system" else 0
    users = [i for i in range(start, len(history)) if history[i].get("role") == "user"]
    if len(users) < 2:
        return None
    cut, gone = start, 0
    for nxt in users[1:]:
        gone += texts.est_messages_tokens(history[cut:nxt])
        cut = nxt
        if gone >= tokens:
            break
    return history[:start] + history[cut:]


async def fit_history(chat: Chat, upto: Optional[int], plan: RunPlan, *, old_pictures: bool = True,
                      tags: Collection[str] = ()) -> list[dict]:
    """The request for one reply, sized for the model's context (see ``build_history`` for what
    is in it; ``plan.system_text``, ``plan.house_text`` and ``plan.user_prefix`` are put in).

    ``plan.history_tokens`` None (the context size is not known): the oldest turns are left out
    beyond ``MAX_HISTORY_CHARS``, nothing else. Otherwise:

    1. The history is built with room for ``plan.history_tokens`` of earlier conversation, at
       three characters a token.
    2. The request is counted by llama.cpp itself (``plan.count``: its own template, pictures
       included) and may be ``plan.budget_ctx - plan.reserve - plan.tool_tokens`` tokens.
    3. While it is larger: first the pictures of earlier messages become the "[picture]" note,
       then the oldest turns are dropped (as many as the overshoot needs), and it is counted
       again. After ``MAX_COUNTS`` counts the rest is trimmed by proportion, without asking.
    4. Without a count (an older llama.cpp, or no ``plan.count``): the same with an estimate,
       every picture at ``oracle.tools.prompt.PICTURE_TOKENS``.

    The newest user message is never dropped: when it alone is too long, llama.cpp's own
    "context full" answer is what the user gets."""
    specs = [tool.spec for tool in plan.tools]
    extra = "\n\n".join(part for part in (plan.system_text, plan.house_text) if isinstance(part, str) and part.strip())
    build = {"old_pictures": old_pictures, "system_extra": extra, "user_prefix": plan.user_prefix,
             "tags": tags, "can_read_pages": any(spec.name == "read_page" for spec in specs),
             "tools": frozenset(spec.name for spec in specs),
             "stamps": plan.stamps is True, "now": plan.now if isinstance(plan.now, datetime) else None,
             "persona": plan.persona if isinstance(plan.persona, str) else ""}
    if plan.history_tokens is None:
        return build_history(chat, upto, **build)  # type: ignore[arg-type]
    plain = build_history(chat, upto, 0, **build)  # type: ignore[arg-type]  # (only what is always kept)
    fixed = sum(len(p) if isinstance(p, str) else sum(len(x.get("text", "")) for x in p if isinstance(x, dict))
                for p in (m.get("content") for m in plain))
    history = build_history(chat, upto, max(0, plan.history_tokens) * 3 + fixed,
                            **build)  # type: ignore[arg-type]
    limit = plan.budget_ctx - plan.reserve - plan.tool_tokens
    tools = [spec.openai() for spec in specs]
    counts = 0
    scale = 1.0  # real tokens per estimated token, from the last count

    async def measure(messages: list[dict]) -> int:
        nonlocal counts, scale
        estimate = texts.est_messages_tokens(messages) + texts.est_tools_tokens(specs)
        if plan.count is None or counts >= MAX_COUNTS:
            return int(estimate * scale + 0.999)
        counts += 1
        body: dict[str, Any] = {"messages": messages}
        if tools:
            body["tools"] = tools
        try:
            exact = await plan.count(body)
        except Exception as exc:  # noqa: BLE001 - the estimate stands in
            log.debug("Counting a request failed: %s", exc.__class__.__name__)
            exact = None
        if isinstance(exact, bool) or not isinstance(exact, int) or exact <= 0:
            counts = MAX_COUNTS  # this llama.cpp can't count: don't ask again for this reply
            return estimate
        scale = exact / estimate if estimate else 1.0
        return exact

    total = await measure(history)
    if total > limit:
        shorter = _without_old_pictures(history)
        if shorter is not None:
            history = shorter
            total = await measure(history)
    while total > limit:
        over = (total - limit) / (scale or 1.0)
        shorter = _without_oldest_turns(history, over if counts < MAX_COUNTS or plan.count is None else over * 1.1)
        if shorter is None:
            break
        history = shorter
        total = await measure(history)
    return history


# ---------------------------------------------------------------------------
# ChatStore
# ---------------------------------------------------------------------------


class _Live:
    """A chat held in memory while a reply is being written (or while its
    latest state hasn't reached the disk yet)."""

    __slots__ = ("chat", "refs")

    def __init__(self, chat: Chat):
        self.chat = chat
        self.refs = 0


class ChatStore:
    """Chats on disk: ``<dir>/<id>.json``, one file per chat.

    Public methods are synchronous and meant for the event-loop thread. The
    list of chats is kept in memory; a chat itself is read from its file when
    asked for (or served from memory while a reply is being written into it).
    """

    def __init__(self, dir: Path):
        self.dir = Path(dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._summaries: dict[str, ChatSummary] = {}
        self._live: dict[str, _Live] = {}
        self._generating: set[str] = set()
        self._asking: set[str] = set()  # ... of these, the ones that wait for the person's answer
        self._deleted: set[str] = set()
        # Oracle 3.10: temporary chats. They live in memory only (``create(temporary=True)``):
        # no file, not in the chat list, and gone when they are deleted or Oracle closes.
        self._temporary: set[str] = set()
        self._seq = itertools.count(1)
        self._latest: dict[str, int] = {}  # newest snapshot taken, per chat
        self._written: dict[str, int] = {}  # newest snapshot on disk, per chat (updated by worker threads)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._delete_hooks: list[Callable[[str], None]] = []
        # Oracle 3.0: a number that changes whenever the chat list does (a chat added, removed,
        # renamed, starred, moved, given a message, or a reply started or ended), so every
        # device showing the list can ask for it again at once (Status.chats). ``on_change`` is
        # called after each such change.
        self.version = 0
        self.on_change: Optional[Callable[[], None]] = None
        # Chats that came from another machine (Oracle 3.0, ``import_chat``): where from -> id.
        self._imported: dict[str, str] = {}
        self._load_all()

    # -- public API ----------------------------------------------------------

    def list(self) -> list[ChatSummary]:
        """Summaries of all chats, most recently active first."""
        out: list[ChatSummary] = []
        for s in self._summaries.values():
            if s["id"] in self._temporary:
                continue
            item = dict(s)
            item["generating"] = s["id"] in self._generating
            if s["id"] in self._asking:
                item["asking"] = True
            out.append(item)  # type: ignore[arg-type]
        out.sort(key=lambda s: (s.get("updatedAt", ""), s.get("id", "")), reverse=True)
        return out

    def get(self, chat_id: str) -> Chat:
        """A copy of the chat, including a reply in progress (``pending: True``).
        Raises NotFound."""
        _require_id(chat_id)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        live = self._live.get(chat_id)
        chat = copy.deepcopy(live.chat) if live is not None else self._read(chat_id)
        chat["generating"] = chat_id in self._generating
        return chat

    async def get_async(self, chat_id: str) -> Chat:
        """Like get(), but a chat that isn't in memory is read and parsed in a worker thread, so
        a big chat (pictures are stored inline) doesn't stall the event loop."""
        _require_id(chat_id)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        live = self._live.get(chat_id)
        if live is not None:
            chat = copy.deepcopy(live.chat)
        else:
            chat = await self._read_async(chat_id)
            live = self._live.get(chat_id)  # a send may have started while we were reading
            if live is not None:
                chat = copy.deepcopy(live.chat)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        chat["generating"] = chat_id in self._generating
        return chat

    def create(self, title: str = "", system_prompt: str = "", *, project_id: str = "",
               tools: Optional[dict] = None, by: str = "", kind: str = "",
               thread: Optional[dict] = None, council: str = "", temporary: bool = False) -> Chat:
        """Create and save a new empty chat. ``project_id``: the project it belongs to ("" for
        none). ``tools``: its switches (``{"web": bool}``; only web search is stored). ``by``
        says who creates it ("pc" or a device id) and is recorded as ``systemPromptBy`` when
        there is a system prompt and as ``tools.webBy`` when there is a web switch. ``council``:
        the chat's council style (Oracle 2.3; "" or "off": none). ``temporary``: the chat is
        never written to the disk or listed (see ``keep``)."""
        title = self._check_title(title)
        council = council_mod.check_style(council) if council else "off"
        system_prompt = self._check_prompt(system_prompt)
        _, _, _, project_id, web, by = self._check_edit(None, None, None, project_id or "", tools, by)
        while True:
            chat_id = new_chat_id()
            if chat_id not in self._summaries and chat_id not in self._deleted and not self._path(chat_id).exists():
                break
        now = now_iso()
        chat: Chat = {"id": chat_id, "title": title, "systemPrompt": system_prompt, "createdAt": now,
                      "updatedAt": now, "starred": False, "messages": []}
        if project_id:
            chat["projectId"] = project_id
        if web is not None:
            chat["tools"] = {"web": web, "webBy": by} if by else {"web": web}
        if system_prompt and by:
            chat["systemPromptBy"] = by
        council_mod.set_style(chat, council)  # type: ignore[arg-type]
        if kind in CHAT_KINDS and project_id:  # (Oracle's own chats of a project: oracle.threads)
            info = clean_thread(thread) if kind == "thread" else None
            if kind != "thread" or info is not None:
                chat["kind"] = kind
            if info is not None:
                chat["thread"] = info
        if temporary:
            chat["temporary"] = True
            self._temporary.add(chat_id)
            live = self._live[chat_id] = _Live(chat)
            live.refs = 1  # (nothing on the disk could bring it back: it stays in memory)
        try:
            self.save(chat)
        except OSError as exc:
            self._summaries.pop(chat_id, None)
            raise _disk_error("save the new chat", exc) from exc
        result = copy.deepcopy(chat)
        result["generating"] = False
        return result

    def is_temporary(self, chat_id: str) -> bool:
        return chat_id in self._temporary

    def stale_temporary(self, older_than: float) -> list[str]:
        """The temporary chats nobody wrote in for ``older_than`` seconds (no reply is being
        written in them): a page that was closed can't delete its own."""
        limit = time.time() - older_than
        out = []
        for chat_id in self._temporary:
            if chat_id in self._generating:
                continue
            try:
                at = datetime.fromisoformat(self._summaries[chat_id]["updatedAt"].replace("Z", "+00:00")).timestamp()
            except (KeyError, ValueError):
                continue
            if at < limit:
                out.append(chat_id)
        return out

    async def keep(self, chat_id: str) -> Chat:
        """A temporary chat becomes an ordinary one: it is saved and listed from now on.
        Nothing changes for a chat that is one already. Raises NotFound, or UserError when it
        can't be written (it then stays temporary)."""
        chat = await self._attach_async(chat_id)
        try:
            if chat_id in self._temporary:
                self._temporary.discard(chat_id)
                chat.pop("temporary", None)  # type: ignore[misc]
                self._written.pop(chat_id, None)
                try:
                    await self._save_checked_async(chat)
                except OSError as exc:
                    self._temporary.add(chat_id)
                    chat["temporary"] = True
                    raise _disk_error("save this chat", exc) from exc
                self._detach(chat_id)  # (the hold that kept it in memory)
                self._bump()
            result = copy.deepcopy(chat)
            result["generating"] = chat_id in self._generating
            return result
        finally:
            self._detach(chat_id)

    async def branch(self, chat_id: str, message_id: str) -> Chat:
        """Oracle 3.10: a new chat that starts with this one's messages up to and including
        ``message_id``, a reply (the versions that are shown). This one stays as it is. The new chat
        keeps the project, system prompt, web switch, thinking level and council style; folders
        and screen control are switched on by the person, so they aren't copied. A branch of a
        temporary chat is temporary too. Raises NotFound / UserError."""
        source = await self.get_async(chat_id)
        at = _message_index(source, message_id, "assistant")
        messages = []
        for msg in source["messages"][:at + 1]:
            if msg.get("pending"):
                raise UserError("Oracle is still writing this reply. Wait until it is finished.", 409)
            new = {k: v for k, v in msg.items() if k not in _STORED_ONLY}
            new["id"] = new_message_id()
            if isinstance(new.get("steps"), list):  # (undoing a change or opening a screenshot belongs to the first chat)
                new["steps"] = [{k: v for k, v in s.items() if k not in ("change", "undone", "shot")}
                                for s in new["steps"] if isinstance(s, dict)]
            messages.append(new)
        temporary = source.get("temporary") is True
        title = source.get("title") or ""
        chat = self.create((title[:MAX_TITLE - 10] + " (branch)") if title else "", source.get("systemPrompt") or "",
                           project_id=source.get("projectId") or "", tools=source.get("tools"), temporary=temporary)
        new_id = chat["id"]

        def fill(target: Chat) -> bool:
            target["messages"] = messages  # type: ignore[typeddict-item]
            for key in ("systemPromptBy", "tools", "effort", "council"):
                if key in source:
                    target[key] = copy.deepcopy(source[key])  # type: ignore[literal-required]
                else:
                    target.pop(key, None)  # type: ignore[misc]
            target["updatedAt"] = now_iso()
            return True

        try:
            return await self.patch_async(new_id, fill)
        except UserError:
            self.delete(new_id)
            raise

    def import_chat(self, raw: Any, *, origin: str, project_id: str = "") -> tuple[Chat, bool]:
        """Oracle 3.0: keep a chat another machine made while it couldn't reach this one (or had
        before it showed this one's chats), under its own id, or a new one when that is taken here
        (programs and open pages that know it still find it). ``origin`` says where it came from
        ("<machine id>:<chat id>"): the same chat sent twice (an answer lost on the way) is kept
        once. ``project_id``: the project it belongs to here ("" for none; its own projectId,
        that machine's, is never kept). Returns (the chat, whether it is new). Raises UserError
        for anything that isn't a chat."""
        if not isinstance(origin, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}:[a-f0-9]{8,32}", origin):
            raise UserError("A chat from another machine must say where it came from.")
        known = self._imported.get(origin)
        if known is not None and known not in self._deleted and self._exists(known):
            return self.get(known), False
        if not isinstance(raw, dict) or not isinstance(raw.get("messages"), list):
            raise UserError("That isn't a chat.")
        if project_id and not valid_id(project_id):
            raise UserError("That project id isn't valid.")
        theirs = raw.get("id")
        chat_id = theirs if isinstance(theirs, str) and re.fullmatch(r"[a-f0-9]{16}", theirs) else new_chat_id()
        while chat_id in self._summaries or chat_id in self._deleted or self._path(chat_id).exists():
            chat_id = new_chat_id()
        clean = {k: copy.deepcopy(v) for k, v in raw.items() if k in _CHAT_KEYS and k not in ("id", "generating")}
        clean.pop("projectId", None)
        clean.pop("temporary", None)
        clean.pop("queue", None)  # (messages waiting to be sent there: not sent here by surprise)
        if project_id:
            clean["projectId"] = project_id
        else:
            clean.pop("kind", None)
            clean.pop("thread", None)
        try:
            chat = _clean_chat(clean, chat_id)
        except (ValueError, TypeError, KeyError) as exc:
            raise UserError("That isn't a chat Oracle can read.") from exc
        _recover_pending(chat)
        thread = chat.get("thread")
        if isinstance(thread, dict) and thread.get("state") in ("working", "queued"):
            thread["state"] = "stopped"  # (it was at work over there: it goes on only when asked)
        chat["importedFrom"] = origin
        try:
            self.save(chat)
        except OSError as exc:
            self._summaries.pop(chat_id, None)
            raise _disk_error("save the chat from your other machine", exc) from exc
        self._imported[origin] = chat_id
        result = copy.deepcopy(chat)
        result["generating"] = False
        return result, True

    def update(self, chat_id: str, title: Optional[str] = None, system_prompt: Optional[str] = None,
               starred: Optional[bool] = None, *, project_id: Optional[str] = None,
               tools: Optional[dict] = None, by: str = "", effort: Optional[str] = None,
               council: Optional[str] = None) -> Chat:
        """Change the title, system prompt, star, project and/or switches; ``None`` leaves a
        field as it is (``project_id=""`` takes the chat out of its project; ``tools`` is
        ``{"web": bool}``). ``by`` says who makes the change ("pc" or a device id): a system
        prompt that really changes records it as ``systemPromptBy``, a web switch that really
        changes as ``tools.webBy``. ``effort``: the chat's thinking level (one of EFFORTS;
        "auto" removes it). ``council``: the chat's council style (one of council.STYLES; "off"
        removes it). Doesn't change ``updatedAt`` (that tracks conversation
        activity, which orders the chat list). Works while a reply is being
        written. Raises NotFound / UserError."""
        _require_id(chat_id)
        edit = self._check_edit(title, system_prompt, starred, project_id, tools, by)
        effort = check_effort(effort) if effort is not None else None
        council = council_mod.check_style(council) if council is not None else None
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        live = self._live.get(chat_id)
        chat = live.chat if live is not None else self._read(chat_id)
        before = self._edit(chat, *edit, effort=effort, council=council)
        if before is not None:
            try:
                self.save(chat)
            except OSError as exc:
                self._restore(chat, before)
                self._refresh_summary(chat)
                raise _disk_error("save this chat", exc) from exc
        result = copy.deepcopy(chat) if live is not None else chat  # a chat read from disk is already ours
        result["generating"] = chat_id in self._generating
        return result

    async def update_async(self, chat_id: str, title: Optional[str] = None, system_prompt: Optional[str] = None,
                           starred: Optional[bool] = None, *, project_id: Optional[str] = None,
                           tools: Optional[dict] = None, by: str = "", effort: Optional[str] = None,
                           council: Optional[str] = None) -> Chat:
        """Like update(), but reading and writing the chat's file happen in a worker thread.
        The chat is held in memory meanwhile, so a send or reply sees the same object."""
        _require_id(chat_id)
        edit = self._check_edit(title, system_prompt, starred, project_id, tools, by)
        effort = check_effort(effort) if effort is not None else None
        council = council_mod.check_style(council) if council is not None else None
        chat = await self._attach_async(chat_id)
        try:
            before = self._edit(chat, *edit, effort=effort, council=council)
            if before is not None:
                try:
                    await self._save_checked_async(chat)
                except OSError as exc:
                    self._restore(chat, before)
                    self._refresh_summary(chat)
                    raise _disk_error("save this chat", exc) from exc
            result = copy.deepcopy(chat)
            result["generating"] = chat_id in self._generating
            return result
        finally:
            self._detach(chat_id)

    async def patch_async(self, chat_id: str, change: Callable[[Chat], bool]) -> Chat:
        """Change a chat in place and save it: ``change(chat)`` edits the chat (the one a reply
        being written sees too) and returns False when it changed nothing. It must not touch a
        reply that is being written. Returns a copy of the chat. This is how Oracle's own parts
        (threads, reports) write to a chat; what a person may change goes through update().
        Raises NotFound, or UserError when the disk is full (the change is then undone)."""
        _require_id(chat_id)
        chat = await self._attach_async(chat_id)
        try:
            before = copy.deepcopy({k: v for k, v in chat.items() if k != "messages"})
            count = len(chat["messages"])
            if change(chat):
                try:
                    await self._save_checked_async(chat)
                except OSError as exc:
                    del chat["messages"][count:]
                    for key in [k for k in chat if k != "messages"]:
                        del chat[key]  # type: ignore[misc]
                    chat.update(before)  # type: ignore[typeddict-item]
                    self._refresh_summary(chat)
                    raise _disk_error("save this chat", exc) from exc
            result = copy.deepcopy(chat)
            result["generating"] = chat_id in self._generating
            return result
        finally:
            self._detach(chat_id)

    def ids_in_project(self, project_id: str) -> list[str]:
        """The ids of the chats that belong to this project (from the chat list in memory)."""
        if not valid_id(project_id):
            return []
        return sorted(cid for cid, summary in self._summaries.items() if summary.get("projectId") == project_id)

    def set_project(self, chat_ids: Iterable[str], project_id: str) -> list[str]:
        """Put these chats into a project, or take them out of theirs (``project_id=""``).
        Chats that are gone are skipped. Returns the ids of the chats that are now set as
        asked. Raises NotFound for a ``project_id`` that can't be one. Reads and writes chat
        files: see set_project_async for many chats."""
        self._check_edit(None, None, None, project_id, None, "")
        done: list[str] = []
        for chat_id in list(chat_ids):
            try:
                self.update(chat_id, project_id=project_id)
            except NotFound:
                continue
            done.append(chat_id)
        return done

    async def set_project_async(self, chat_ids: Iterable[str], project_id: str) -> list[str]:
        """set_project() with the file access in worker threads."""
        self._check_edit(None, None, None, project_id, None, "")
        done: list[str] = []
        for chat_id in list(chat_ids):
            try:
                await self.update_async(chat_id, project_id=project_id)
            except NotFound:
                continue
            done.append(chat_id)
        return done

    def delete(self, chat_id: str) -> None:
        """Delete the chat's file. A reply still being written into it is
        stopped (see ChatManager). Raises NotFound."""
        _require_id(chat_id)
        path = self._path(chat_id)
        if chat_id in self._deleted or not (chat_id in self._summaries or chat_id in self._live or path.exists()):
            raise NotFound(CHAT_NOT_FOUND)
        with self._io_lock(chat_id):
            self._deleted.add(chat_id)  # from now on no save of this chat reaches the disk
            try:
                _unlink(path)
            except OSError as exc:
                self._deleted.discard(chat_id)
                raise UserError(f"Oracle couldn't delete this chat ({_reason(exc)}). Try again in a moment.",
                                500) from exc
        self._summaries.pop(chat_id, None)
        if chat_id in self._temporary:
            self._temporary.discard(chat_id)
            self._detach(chat_id)  # (the hold that kept it in memory)
        self._maybe_drop(chat_id)
        for origin in [k for k, v in self._imported.items() if v == chat_id]:
            del self._imported[origin]
        self._bump()
        for hook in list(self._delete_hooks):
            try:
                hook(chat_id)
            except Exception:  # noqa: BLE001 - a hook must not break deleting
                log.exception("A chat delete hook failed")

    def save(self, chat: Chat) -> None:
        """Write ``chat`` to ``<dir>/<id>.json`` atomically (blocking) and update
        the chat list. A chat deleted meanwhile is not re-created. Raises Busy
        if a reply is being written into that chat and ``chat`` is a different
        copy (it would overwrite the reply); OSError if the disk write fails."""
        chat_id = _require_id(chat.get("id") if isinstance(chat, dict) else None)
        live = self._live.get(chat_id)
        if live is not None and live.chat is not chat:
            raise Busy()
        previous = self._latest.get(chat_id, 0)
        snap = self._prepare(chat)
        if snap is None:
            return
        try:
            self._write(chat_id, *snap)
        except BaseException:
            # The caller learns about the failure (and usually undoes its change),
            # so this snapshot doesn't count as "newer than the disk".
            if self._latest.get(chat_id) == snap[0]:
                self._latest[chat_id] = previous
            raise
        self._maybe_drop(chat_id)

    # -- internal API for ChatManager ---------------------------------------

    async def _save_async(self, chat: Chat) -> None:
        """Like save(), but the JSON encoding and the disk write run in a
        worker thread. The snapshot is taken now, on the caller's thread."""
        chat_id = _require_id(chat.get("id"))
        snap = self._prepare(chat)
        if snap is None:
            return
        await asyncio.to_thread(self._write, chat_id, *snap)
        self._maybe_drop(chat_id)

    async def _save_checked_async(self, chat: Chat) -> None:
        """save() with the encoding and the disk write in a worker thread (same rules: Busy for
        a stale copy of a chat being written into; OSError if the write fails)."""
        chat_id = _require_id(chat.get("id") if isinstance(chat, dict) else None)
        live = self._live.get(chat_id)
        if live is not None and live.chat is not chat:
            raise Busy()
        previous = self._latest.get(chat_id, 0)
        snap = self._prepare(chat)
        if snap is None:
            return
        try:
            await asyncio.to_thread(self._write, chat_id, *snap)
        except BaseException:
            if self._latest.get(chat_id) == snap[0]:
                self._latest[chat_id] = previous
            raise
        self._maybe_drop(chat_id)

    async def _attach_async(self, chat_id: str) -> Chat:
        """Like _attach(), but a chat that isn't in memory is read in a worker thread."""
        _require_id(chat_id)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        if chat_id not in self._live:
            chat = await self._read_async(chat_id)
            if chat_id in self._deleted:
                raise NotFound(CHAT_NOT_FOUND)
            if chat_id not in self._live:  # nobody attached it while we were reading
                self._live[chat_id] = _Live(chat)
        live = self._live[chat_id]
        live.refs += 1
        return live.chat

    def _attach(self, chat_id: str) -> Chat:
        """The chat's in-memory object, kept in memory until _detach()."""
        _require_id(chat_id)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        live = self._live.get(chat_id)
        if live is None:
            live = self._live[chat_id] = _Live(self._read(chat_id))
        live.refs += 1
        return live.chat

    def _detach(self, chat_id: str) -> None:
        live = self._live.get(chat_id)
        if live is not None:
            live.refs = max(0, live.refs - 1)
        self._maybe_drop(chat_id)

    def _set_generating(self, chat_id: str, on: bool) -> None:
        if on:
            self._generating.add(chat_id)
        else:
            self._generating.discard(chat_id)
            self._asking.discard(chat_id)
        self._bump()

    def _set_asking(self, chat_id: str, on: bool) -> None:
        """The reply being written in this chat waits for the person's answer, or no longer."""
        if on == (chat_id in self._asking) or (on and chat_id not in self._generating):
            return
        (self._asking.add if on else self._asking.discard)(chat_id)
        self._bump()

    def _bump(self) -> None:
        """The chat list changed (see ``version``)."""
        self.version += 1
        hook = self.on_change
        if hook is not None:
            try:
                hook()
            except Exception:  # noqa: BLE001 - telling the devices must never break a save
                log.exception("A chat list change hook failed")

    def _is_deleted(self, chat_id: str) -> bool:
        return chat_id in self._deleted

    def _exists(self, chat_id: str) -> bool:
        return valid_id(chat_id) and chat_id not in self._deleted and (
            chat_id in self._summaries or chat_id in self._live or self._path(chat_id).exists())

    def _add_delete_hook(self, hook: Callable[[str], None]) -> None:
        self._delete_hooks.append(hook)

    def _refresh_summary(self, chat: Chat) -> None:
        """Re-derive a chat's summary (after rolling back a change that failed to save)."""
        if chat["id"] not in self._deleted:
            self._summaries[chat["id"]] = _summary(chat)

    # -- internals -----------------------------------------------------------

    def _path(self, chat_id: str) -> Path:
        return self.dir / f"{_require_id(chat_id)}.json"

    def _io_lock(self, chat_id: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._locks.get(chat_id)
            if lock is None:
                lock = self._locks[chat_id] = threading.Lock()
            return lock

    @staticmethod
    def _check_title(title: Any) -> str:
        if not isinstance(title, str):
            raise UserError("The chat title must be text.")
        title = _clean_text(_one_line(title))
        if len(title) > MAX_TITLE:
            raise UserError(f"The chat title is too long (the limit is {MAX_TITLE} characters).")
        return title

    @classmethod
    def _check_edit(cls, title: Any, system_prompt: Any, starred: Any, project_id: Any, tools: Any,
                    by: Any) -> tuple[Optional[str], Optional[str], Optional[bool], Optional[str], Optional[bool], str]:
        """Check the fields of a create or an update (None: not given). Returns them tidy:
        (title, system prompt, starred, project id, web switch, by)."""
        if title is not None:
            title = cls._check_title(title)
        if system_prompt is not None:
            system_prompt = cls._check_prompt(system_prompt)
        if starred is not None and not isinstance(starred, bool):
            raise UserError("“starred” must be true or false.")
        if project_id is not None and project_id != "" and not valid_id(project_id):
            raise NotFound(MSG_PROJECT_GONE)
        web: Optional[bool] = None
        if tools is not None:
            if not isinstance(tools, dict):
                raise UserError("“tools” must be an object.")
            if tools.get("web") is not None:
                if not isinstance(tools["web"], bool):
                    raise UserError("“tools.web” must be true or false.")
                web = tools["web"]
        return title, system_prompt, starred, project_id, web, (by[:MAX_VIA] if isinstance(by, str) else "")

    @staticmethod
    def _edit(chat: Chat, title: Optional[str], system_prompt: Optional[str], starred: Optional[bool],
              project_id: Optional[str], web: Optional[bool], by: str, *,
              effort: Optional[str] = None, council: Optional[str] = None) -> Optional[dict]:
        """Apply checked changes to ``chat``. Returns what it held before (for _restore) when
        something changed, else None."""
        before = {key: copy.deepcopy(chat[key]) for key in _EDIT_KEYS if key in chat}  # type: ignore[literal-required]
        if title is not None:
            chat["title"] = title
        if system_prompt is not None and system_prompt != chat.get("systemPrompt"):
            chat["systemPrompt"] = system_prompt
            if by:
                chat["systemPromptBy"] = by
            else:  # changed, and nobody says by whom: "not known"
                chat.pop("systemPromptBy", None)  # type: ignore[misc]
        if starred is not None:
            chat["starred"] = starred
        if project_id is not None:
            if project_id != (chat.get("projectId") or ""):
                # A project's own chat or thread that leaves its project is an ordinary chat.
                chat.pop("kind", None)  # type: ignore[misc]
                chat.pop("thread", None)  # type: ignore[misc]
            if project_id:
                chat["projectId"] = project_id
            else:
                chat.pop("projectId", None)  # type: ignore[misc]
        if web is not None:
            switches = chat.get("tools") if isinstance(chat.get("tools"), dict) else None
            if (switches is not None and switches.get("web") is True) != web:
                switches = dict(switches or {})
                switches["web"] = web
                if by:
                    switches["webBy"] = by
                else:
                    switches.pop("webBy", None)
                chat["tools"] = switches  # type: ignore[typeddict-item]
        if effort is not None:
            _set_effort(chat, effort)  # type: ignore[arg-type]
        if council is not None:
            council_mod.set_style(chat, council)  # type: ignore[arg-type]
        after = {key: chat[key] for key in _EDIT_KEYS if key in chat}  # type: ignore[literal-required]
        return before if after != before else None

    @staticmethod
    def _restore(chat: Chat, before: dict) -> None:
        for key in _EDIT_KEYS:
            if key in before:
                chat[key] = before[key]  # type: ignore[literal-required]
            else:
                chat.pop(key, None)  # type: ignore[misc]

    @staticmethod
    def _check_prompt(prompt: Any) -> str:
        if not isinstance(prompt, str):
            raise UserError("The system prompt must be text.")
        if len(prompt) > MAX_SYSTEM_PROMPT:
            raise UserError(f"The system prompt is too long (the limit is {MAX_SYSTEM_PROMPT:,} characters).")
        return _clean_text(prompt)

    def load_file(self, chat_id: str) -> Chat:
        """The chat as its file has it, for reading only (any thread; a reply being written
        is not in it yet). Raises NotFound/UserError."""
        _require_id(chat_id)
        return self._load_file(chat_id)

    def _load_file(self, chat_id: str) -> Chat:
        """Read and parse a chat file (any thread; changes no state). Raises NotFound/UserError."""
        path = self._path(chat_id)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise NotFound(CHAT_NOT_FOUND) from None
        except OSError as exc:
            raise UserError(f"Oracle couldn't open this chat ({_reason(exc)}). Try again in a moment.", 500) from exc
        try:
            return _clean_chat(json.loads(text), chat_id)
        except ValueError:
            log.warning("Chat file %s is damaged", path)
            raise UserError("This chat's file on the PC is damaged, so it can't be opened.", 500) from None

    def _read(self, chat_id: str) -> Chat:
        try:
            chat = self._load_file(chat_id)
        except NotFound:
            self._summaries.pop(chat_id, None)
            raise
        self._summaries[chat_id] = _summary(chat)
        return chat

    async def _read_async(self, chat_id: str) -> Chat:
        """_read() with the file access and JSON parsing in a worker thread."""
        try:
            chat = await asyncio.to_thread(self._load_file, chat_id)
        except NotFound:
            if chat_id not in self._live:
                self._summaries.pop(chat_id, None)
            raise
        if chat_id not in self._deleted and chat_id not in self._live:
            self._summaries[chat_id] = _summary(chat)
        return chat

    def _prepare(self, chat: Chat) -> Optional[tuple[int, Chat]]:
        """Snapshot a chat for writing: (sequence number, clean copy), and
        refresh its summary. None if the chat was deleted."""
        chat_id = chat["id"]
        if chat_id in self._deleted:
            log.debug("Not saving chat %s: it was deleted", chat_id)
            return None
        record = _clean_chat(chat, chat_id)
        seq = next(self._seq)
        self._latest[chat_id] = seq
        before = self._summaries.get(chat_id)
        after = _summary(record)
        self._summaries[chat_id] = after
        if before is None or _list_sig(before) != _list_sig(after):
            self._bump()
        return seq, record

    def _write(self, chat_id: str, seq: int, record: Chat) -> None:
        """Write a snapshot unless a newer one is already on disk (any thread)."""
        data = _encode(record)
        with self._io_lock(chat_id):
            if chat_id in self._deleted or seq <= self._written.get(chat_id, 0):
                return
            if chat_id in self._temporary:
                self._written[chat_id] = seq
                return
            write_bytes_atomic(self._path(chat_id), data)
            self._written[chat_id] = seq

    def _maybe_drop(self, chat_id: str) -> None:
        """Forget the in-memory copy once nobody uses it and the disk is current."""
        live = self._live.get(chat_id)
        if live is None or live.refs > 0:
            return
        if chat_id in self._deleted or self._written.get(chat_id, 0) >= self._latest.get(chat_id, 0):
            del self._live[chat_id]

    def _load_all(self) -> None:
        """Build the chat list and recover replies interrupted by a crash."""
        try:
            entries = sorted(self.dir.iterdir())
        except OSError as exc:
            log.error("Can't read the chats folder %s: %s", self.dir, exc)
            return
        now = time.time()
        for path in entries:
            name = path.name
            if name.startswith(".") and ".json.tmp-" in name:
                try:  # a save interrupted by a crash; the real file is intact
                    if now - path.stat().st_mtime > STALE_TEMP_SECONDS:
                        path.unlink()
                except OSError:
                    pass
                continue
            if path.suffix != ".json" or not valid_id(path.stem):
                continue
            try:
                chat = _clean_chat(json.loads(path.read_text(encoding="utf-8")), path.stem)
            except (OSError, ValueError) as exc:
                log.warning("Skipping chat file %s: %s", path, exc)
                continue
            if _recover_pending(chat):
                log.info("Marked an interrupted reply in chat %s", path.stem)
                try:
                    snap = self._prepare(chat)
                    if snap is not None:
                        self._write(path.stem, *snap)
                except OSError as exc:
                    log.warning("Couldn't save recovered chat %s: %s", path, exc)
            self._summaries[path.stem] = _summary(chat)
            origin = chat.get("importedFrom")
            if isinstance(origin, str) and origin:
                self._imported[origin] = path.stem


# ---------------------------------------------------------------------------
# ChatManager
# ---------------------------------------------------------------------------


def _droppable(steps: Sequence[Mapping[str, Any]]) -> int:
    """The step that goes when there are too many: the oldest that is finished. Of the older half, one that
    changed a file (it can be undone) or went ahead without asking stays longer than one that only looked."""
    over = [i for i, old in enumerate(steps) if old.get("status") not in ("running", "waiting")
            and old.get("tool") != texts.TIME_TOOL]
    plain = next((i for i in over if i < len(steps) // 2 and not steps[i].get("change") and not steps[i].get("auto")), None)
    return plain if plain is not None else over[0] if over else 0


_RESYNC: Any = object()  # queue marker: "your deltas were dropped, send a fresh snapshot"


class _Subscriber:
    """One stream() reader: a bounded queue. If it fills up, the backlog is
    dropped and replaced by a single resync marker, and further deltas are
    skipped until the reader takes the marker (and gets a fresh snapshot)."""

    __slots__ = ("queue", "resync")

    def __init__(self, size: int):
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=max(1, int(size)))
        self.resync = False

    def _clear(self) -> None:
        while True:
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                return

    def push(self, event: StreamEvent) -> None:
        if self.resync:
            return
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            self._clear()
            self.queue.put_nowait(_RESYNC)
            self.resync = True

    def push_final(self, event: StreamEvent) -> None:
        # done/error carry the whole message, so they can replace any backlog
        if self.resync or self.queue.full():
            self._clear()
            self.resync = False
        self.queue.put_nowait(event)


class _Generation:
    """A reply being written into one chat. It is also the ``StepSink`` of the tool loop:
    ``on_delta``, ``step`` and ``notice`` write to the one message and tell the readers."""

    def __init__(self, chat: Chat, message: Message, *, from_pc: bool = False, force: str = "",
                 effort: str = "auto", council: str = "off"):
        self.chat_id: str = chat["id"]
        self.chat = chat
        self.message = message
        self.from_pc = from_pc  # the reply was asked for at the PC itself
        self.force = force  # "" or the tool the first step must call
        self.effort = effort  # the thinking level of this reply (EFFORTS)
        self.council = council  # the council style of this reply (oracle.council.STYLES)
        self.delib: Optional[council_mod.Deliberation] = None  # the council's work, once it has begun
        self.fixed_model = ""  # the model the council chose for the final answer (held until the reply ends)
        self.active_model = ""  # the model writing the reply, once it is loaded (models_in_use)
        self._council_pushed = 0.0
        self._council_timer: Optional[asyncio.TimerHandle] = None
        self.on_asking: Optional[Callable[[bool], None]] = None  # see _follow_question
        self._asking = False
        self._asking_timer: Optional[asyncio.TimerHandle] = None
        self._council_text: dict[str, list] = {}  # turn id -> [at, text not yet sent] (see council_text)
        self.choices: Optional[list[str]] = None  # the levels the model offers; None: no thinking control
        self.no_model = False  # the reply failed because no model could be loaded (waiting messages go)
        self.run_id = uuid.uuid4().hex[:12]  # new for every reply (names its screenshots)
        self.outside = False  # the reply has tools, or outside text in its context (see _seal_reply)
        self._last_n = 0  # the highest source number handed out in this reply
        self.subscribers: set[_Subscriber] = set()
        self.task: Optional[asyncio.Task] = None
        self.saver: Optional[asyncio.Task] = None
        self.stop_reason = ""  # "" | "stopped" | "shutdown" | "deleted"
        self.started = False  # the reply task has begun to run (only then can it be cancelled, see end())
        self.finishing = False
        self.answering = False  # the model is ready and this reply is using it (see ChatManager.answering)
        self.dirty = False
        self.t_start = time.monotonic()
        self.t_created = self.t_start  # (t_start is set again when the text begins)
        self.routed_from = ""  # Oracle 3.5: the chat's own model, when a free machine's wrote the reply
        self.t_reasoning: Optional[float] = None
        self.t_content: Optional[float] = None

    def end(self, reason: str) -> None:
        """Ask the reply to end now (``reason``: "stopped", "shutdown" or "deleted"; the first
        one given wins). It always ends through ChatManager._finish, which saves the reply and
        frees the chat.

        A task that is cancelled before it ran its first step never enters its coroutine, so a
        reply that hasn't begun yet is not cancelled: it sees the reason as soon as it starts."""
        self.stop_reason = self.stop_reason or reason
        if self.task is not None and self.started:
            self.task.cancel()

    def on_delta(self, content: Any, reasoning: Any) -> None:
        """Completer callback: add new text and tell every subscriber. Never
        raises and never waits, so a slow reader can't slow the reply down."""
        if self.finishing:
            return
        c = content if isinstance(content, str) else ""
        r = reasoning if isinstance(reasoning, str) else ""
        if not c and not r:
            return
        now = time.monotonic()
        msg = self.message
        if r:
            msg["reasoning"] = msg.get("reasoning", "") + r
            if self.t_reasoning is None:
                self.t_reasoning = now
        if c:
            msg["content"] = msg.get("content", "") + c
            if self.t_content is None:
                self.t_content = now
        self.dirty = True
        event: StreamEvent = {"type": "delta", "messageId": msg["id"], "content": c, "reasoning": r}
        for sub in list(self.subscribers):
            sub.push(event)

    def step(self, step: Step, sources: Sequence[Source] = ()) -> None:
        """Insert a step, or replace the one with the same id, and tell every subscriber
        (a ``step`` event). ``sources`` are new sources of the reply, or changed ones (same
        ``n``). A new step is given ``at``: where in the thinking text it began."""
        if self.finishing or not isinstance(step, dict) or not isinstance(step.get("id"), str):
            return
        msg = self.message
        steps = msg.setdefault("steps", [])
        item: Step = copy.deepcopy(dict(step))  # type: ignore[assignment]
        for i, old in enumerate(steps):
            if old.get("id") == item["id"]:
                item["at"] = old.get("at", 0)
                steps[i] = item
                break
        else:
            while len(steps) >= MAX_STEPS:
                # The newest steps are kept: one that isn't shown could ask the person something and wait for ever.
                oldest = _droppable(steps)
                del steps[oldest]
                self.notice(STEPS_DROPPED)
            item["at"] = len(msg.get("reasoning") or "")
            steps.append(item)
        changed = self.add_sources(sources)
        self.dirty = True
        for sub in list(self.subscribers):
            event: StreamEvent = {"type": "step", "messageId": msg["id"], "step": copy.deepcopy(item)}
            if changed:
                event["sources"] = copy.deepcopy(changed)
            sub.push(event)
        self._follow_question()

    def _follow_question(self) -> None:
        """A question to the person never runs out, so a reply could wait unseen for ever: once
        one has waited ASKING_AFTER seconds, ``on_asking(True)`` tells it, and
        ``on_asking(False)`` when it was answered."""
        waits = any(s.get("status") == "waiting" and s.get("ask") for s in self.message.get("steps") or ())
        if not waits:
            self.stop_asking_timer()
            if self._asking:
                self._asking = False
                self._tell_asking()
        elif not self._asking and self._asking_timer is None:
            try:
                self._asking_timer = asyncio.get_running_loop().call_later(ASKING_AFTER, self._still_asking)
            except RuntimeError:  # (no loop: nobody to tell)
                pass

    def _still_asking(self) -> None:
        self._asking_timer = None
        if not self.finishing:
            self._asking = True
            self._tell_asking()

    def _tell_asking(self) -> None:
        if self.on_asking is not None:
            try:
                self.on_asking(self._asking)
            except Exception:  # noqa: BLE001 - telling the devices must never end a reply
                log.exception("on_asking failed for chat %s", self.chat_id)

    def stop_asking_timer(self) -> None:
        if self._asking_timer is not None:
            self._asking_timer.cancel()
            self._asking_timer = None

    def add_sources(self, sources: Iterable[Source]) -> list[Source]:
        """Add sources to the reply; one whose number the reply already has replaces the old
        entry. Returns copies of those that were added or replaced."""
        changed: list[Source] = []
        if self.finishing:
            return changed
        have = self.message.get("sources") or []
        for source in sources or ():
            n = source.get("n") if isinstance(source, dict) else None
            if isinstance(n, bool) or not isinstance(n, int) or n < 1:
                continue
            item: Source = copy.deepcopy(dict(source))  # type: ignore[assignment]
            at = next((i for i, old in enumerate(have) if old.get("n") == n), None)
            if at is not None:
                have[at] = item
            elif len(have) < MAX_SOURCES:
                have.append(item)
            else:
                continue
            self._last_n = max(self._last_n, n)
            changed.append(copy.deepcopy(item))
        if changed:
            self.message["sources"] = have
            self.dirty = True
        return changed

    def next_n(self) -> int:
        """The next free source number of this reply (numbers start at 1 in every reply)."""
        self._last_n += 1
        return self._last_n

    def council_changed(self) -> None:
        """The council's record changed (``oracle.council.Sink``): it is the reply's ``council``
        field, saved with it, and a ``council`` event gives the readers the whole record (with
        the text of every turn, so text not yet sent in a ``councilText`` event is in it)."""
        if self.finishing or self.delib is None:
            return
        self.message["council"] = self.delib.record  # type: ignore[typeddict-unknown-key]
        self.dirty = True
        self._council_text.clear()
        event: StreamEvent = {"type": "council", "messageId": self.message["id"],  # type: ignore[typeddict-item]
                              "council": copy.deepcopy(self.delib.record)}  # type: ignore[typeddict-unknown-key]
        for sub in list(self.subscribers):
            sub.push(event)

    def council_text(self, turn_id: str, at: int, add: str) -> None:
        """A seat wrote more of a turn (``oracle.council.Sink``). ``councilText`` events carry
        it to the readers, at most every UPDATE_SECONDS: ``add`` follows the first ``at``
        characters of the turn's text (a reader whose text is shorter waits for the next
        ``council`` event)."""
        if self.finishing or self.delib is None or not add:
            return
        self.dirty = True
        pending = self._council_text.get(turn_id)
        if pending is None:
            self._council_text[turn_id] = [at, add]
        else:
            pending[1] += add
        if self._council_timer is None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            wait = max(0.0, council_mod.UPDATE_SECONDS - (time.monotonic() - self._council_pushed))
            self._council_timer = loop.call_later(wait, self._push_council_text)

    def _push_council_text(self) -> None:
        self._council_timer = None
        if self.finishing or self.delib is None or not self._council_text:
            self._council_text.clear()
            return
        self._council_pushed = time.monotonic()
        for turn_id, (at, add) in self._council_text.items():
            event: StreamEvent = {"type": "councilText", "messageId": self.message["id"],  # type: ignore[typeddict-item]
                                  "turnId": turn_id, "at": at, "add": add}  # type: ignore[typeddict-unknown-key]
            for sub in list(self.subscribers):
                sub.push(event)
        self._council_text.clear()

    def stop_council_timer(self) -> None:
        if self._council_timer is not None:
            self._council_timer.cancel()
            self._council_timer = None

    def notice(self, text: str, instead: str = "") -> None:
        """Add a quiet line that is shown under the reply (at most MAX_NOTICES, each once).
        ``instead``: a line that goes away for it (with an empty ``text``: just goes away)."""
        if self.finishing or not isinstance(text, str):
            return
        if instead and instead in self.message.get("notices", ()):
            self.message["notices"].remove(instead)
            self.dirty = True
            if not self.message["notices"]:
                del self.message["notices"]
        if not text.strip():
            return
        text = _one_line(text)[:MAX_NOTICE_CHARS]
        notices = self.message.setdefault("notices", [])
        if text not in notices and len(notices) < MAX_NOTICES:
            notices.append(text)
            self.dirty = True

    def take_back(self, chars: int, thinking: int = 0) -> None:
        """The last ``chars`` characters of the answer are gone (they were made up, see
        ``oracle.tools.Insist``, or are written again after the model went away), and the last
        ``thinking`` characters of the thinking. The readers get the reply as it is now."""
        cuts = [(key, cut) for key, cut in (("content", chars), ("reasoning", thinking))
                if cut > 0 and self.message.get(key)]
        if self.finishing or not cuts:
            return
        for key, cut in cuts:
            self.message[key] = self.message[key][:-cut]  # type: ignore[literal-required]
        self.dirty = True
        self.show()

    def show(self) -> None:
        """Send the readers the reply as it is now: a snapshot replaces what they show."""
        for sub in list(self.subscribers):
            sub.push(_snapshot(self.message, self.chat))


def _snapshot(message: Message, chat: Optional[Chat] = None) -> StreamEvent:
    event: StreamEvent = {"type": "snapshot", "messageId": message["id"],
                          "message": light_message(copy.deepcopy(message))}
    if chat is not None and chat.get("queue"):
        event["queue"] = chat_queue(chat)  # (absent: nothing waits)
    return event


# The waiting message that is being sent right now (chat id, message id), set by the code that
# hands it over (_send_next, queue_send_now) for the send() it awaits, which may go through the
# app: send() then takes it out of the queue in the same save that adds it to the chat, so a
# message is never lost between the two, and only that send() may start while it is handed over.
_HANDING: contextvars.ContextVar[Optional[tuple[str, str]]] = contextvars.ContextVar("oracle_handing", default=None)


class ChatManager:
    """Sends messages and writes replies in the background.

    Each reply is written by its own asyncio Task, independent of whoever asked
    for it; ``stream()`` lets any number of readers follow it. Call
    ``shutdown()`` before the event loop ends so partial replies are saved.
    """

    def __init__(self, store: ChatStore, complete: Completer,
                 current_model: Callable[[], tuple[str, str]],
                 ensure_loaded: Callable[[], Awaitable[None]], *,
                 sees_pictures: Optional[Callable[[str], bool]] = None,
                 tools: Optional[ToolProvider] = None,
                 control_tags: Optional[Callable[[str], Collection[str]]] = None,
                 load_epoch: Optional[Callable[[], int]] = None,
                 effort: Optional[Callable[[str, str], Awaitable[Optional[tuple[dict, list[str]]]]]] = None,
                 sender: Optional[Callable[[str, QueuedMessage], Awaitable[tuple[Message, str]]]] = None,
                 blocked: Optional[Callable[[], bool]] = None,
                 sealer: Optional[Callable[[Chat, Message], Awaitable[None]]] = None,
                 on_start: Optional[Callable[[str], None]] = None,
                 on_done: Optional[Callable[[str, Message, str], None]] = None,
                 on_asking: Optional[Callable[[str, bool, bool], None]] = None,
                 on_feedback: Optional[Callable[[str, str], None]] = None,
                 council: Optional[council_mod.Desk] = None,
                 route: Optional[Callable[[str, bool], Awaitable[Optional[tuple[str, str, str]]]]] = None,
                 bring_up: Optional[Callable[[str], Awaitable[None]]] = None,
                 unloads: Optional[Callable[[], int]] = None,
                 borrows: Optional[Callable[[str], str]] = None,
                 on_limit: Optional[Callable[[str], None]] = None):
        """``sees_pictures(model_id)``: whether that model can read pictures (None: every model
        can). A model that can't is sent the pictures of the newest message only (so the user
        hears that it can't read them); pictures from earlier in the chat are left out.

        ``tools``: decides for every reply which tools and which extra prompt text it gets
        (None: none, replies are written exactly as without this parameter).
        ``control_tags(model_id)``: the control tags of that model's chat template
        (``ModelCaps.control_tags``), used to make earlier replies that quote outside text
        harmless before they are sent again. ``load_epoch()``: a number that changes every
        time the current model becomes "loaded" (also when it wakes up), so a reply with
        several steps notices that its model was loaded again in between (its context size may
        have changed). Without it, only a reload the reply had to wait for is noticed.

        ``effort(model_id, level)``: how a reply at that thinking level is asked for: ``(request
        fields, the levels the model offers)``, or None when the model has no thinking control
        (it can't think, or that isn't known). The fields go with every request of the reply,
        the steps of a tool run included. None: nothing is sent for any level.

        The queue (messages typed while a reply is being written, see queue_add()):
        ``sender(chat_id, item)`` sends a waiting message the way the app sends one (its checks
        included) and returns what send() returns; None: send(). ``blocked()``: True while
        waiting messages must not go out by themselves (screen control is running, so every
        send would be refused); they then go out as soon as it is False again.

        What other parts hang on a reply (Oracle 2.1): ``sealer(chat, message)`` is awaited when
        a reply has ended, before it is saved, and may add to the message (the artifacts in its
        text are kept there); ``on_start(chat_id)`` is called when a reply starts and
        ``on_done(chat_id, message, error)`` after its last event went out (``message`` is a
        copy; ``error`` is "" for a reply that ended well). Neither may raise or take long.

        ``council`` (Oracle 2.3, ``oracle.council.Desk``): writes the reply of a chat whose council
        style isn't "off" with the seats of the council first (None: every reply is ordinary).
        Its hooks load the models the seats and the final answer need; the final answer of such a
        reply keeps its model loaded until it ends (``Hooks.hold``).

        ``route(model_id, pictures)`` (Oracle 3.5, oracle.dispatch): asked once an ordinary reply's
        model is loaded; returns ``(model id, model name, notice)`` when another machine should
        write the reply because the chat's model's machine is busy, or None to keep the chat's
        model. ``pictures``: the newest message has pictures (the other model must read them).

        ``bring_up(model_id)`` (Oracle 3.8.1): make sure that model is loaded, wherever it is (for a
        reply another machine writes). ``unloads()``: a number that changes whenever the person
        unloads the model themselves: then a reply doesn't load it again to go on.

        ``borrows(model_id)``: the names of the other machines whose memory that model uses ("": none).
        ``on_limit(run_id)``: a message that waits for this reply's end sets a limit ("ask me first")."""
        self._bring_up = bring_up
        self._unloads = unloads
        self._borrows = borrows
        self._store = store
        self._route = route
        self._complete = complete
        self._current_model = current_model
        self._ensure_loaded = ensure_loaded
        self._sees_pictures = sees_pictures
        self._tools = tools
        self._control_tags = control_tags
        self._load_epoch = load_epoch
        self._effort = effort
        self._sender = sender
        self._blocked = blocked
        self._sealer = sealer
        self._on_start = on_start
        self._on_done = on_done
        self._on_asking = on_asking  # (chat id, waits for an answer, somebody follows the reply)
        self._council = council
        self._on_limit = on_limit
        self._on_feedback = on_feedback  # (chat_id, "a thumbs down (Too long)"): the person rated a reply
        self._gens: dict[str, _Generation] = {}
        self._speeds: dict[str, float] = {}  # model id -> tokens a second of its latest reply (Oracle 2.7.1)
        self._slow_told: set[str] = set()  # models whose slowness was pointed out in this run
        self._sending_now: set[str] = set()  # chats whose "Send now" is under way (no automatic send)
        self._handing: set[str] = set()  # chats whose waiting message is being sent (see _HANDING)
        self._waiters: dict[str, asyncio.Task] = {}  # chats whose next waiting message waits for blocked()
        self._starting: set[str] = set()  # chats whose send/regenerate is saving before its reply starts
        self._start_done: dict[str, asyncio.Event] = {}  # set when that send/regenerate has returned or failed
        self._saves: set[asyncio.Task] = set()
        self._closing = False
        store._add_delete_hook(self._on_chat_deleted)

    # -- public API ----------------------------------------------------------

    async def send(self, chat_id: str, content: str, images: Optional[list[str]] = None, *,
                   from_pc: bool = False, via: str = "", force: str = "",
                   effort: Optional[str] = None, spoken: bool = False,
                   council: Optional[str] = None) -> tuple[Message, str]:
        """Add a user message and start writing the reply in the background.

        ``from_pc``: the message was sent at the PC itself. ``via`` says where from ("pc" or a
        device id) and is stored on the user message. ``force``: "" or the name of the tool
        the reply's first step must call. All three are for the tool provider. ``effort``: the
        thinking level (EFFORTS); it becomes the chat's level. None: the chat's own level.
        ``spoken``: said aloud in a voice conversation; stored on the message, and the reply is
        asked to be short and easy to listen to (``SPOKEN_GUIDE``). ``council``: the council
        style (oracle.council.STYLES); it becomes the chat's style, like ``effort``. None: the
        chat's own style.

        Returns ``(user_message, assistant_message_id)`` once both are saved.
        Raises NotFound, Busy (a reply is already being written in this chat)
        or UserError (empty message, bad pictures, disk full, shutting down)."""
        self._check_open()
        _require_id(chat_id)
        self._check_free(chat_id)
        if effort is not None:
            effort = check_effort(effort)
        if council is not None:
            council = council_mod.check_style(council)
        content, clean_images = await self._check_message(content, images)

        self._check_open()
        self._check_free(chat_id)
        # Reading a big chat from disk and saving it run in worker threads; the chat is marked
        # as starting meanwhile, so two concurrent sends can't both pass the Busy check.
        self._begin_start(chat_id)
        try:
            chat = await self._store._attach_async(chat_id)
            try:
                self._check_open()
                now = now_iso()
                user: Message = {"id": new_message_id(), "role": "user", "content": content, "createdAt": now}
                if clean_images:
                    user["images"] = clean_images
                if isinstance(via, str) and via:
                    user["via"] = via[:MAX_VIA]
                if spoken is True:
                    user["spoken"] = True
                level = chat_effort(chat) if effort is None else effort
                style = council_mod.chat_style(chat) if council is None else council
                pending = self._new_reply(now, level)
                before = (chat["title"], chat["updatedAt"], len(chat["messages"]))
                old_effort, old_style = chat.get("effort"), council_mod.chat_style(chat)
                _set_effort(chat, level)  # type: ignore[arg-type]
                council_mod.set_style(chat, style)  # type: ignore[arg-type]
                chat["messages"].extend([user, pending])
                if not chat["title"].strip():
                    first = next((m.get("content", "") for m in chat["messages"]
                                  if m.get("role") == "user" and (m.get("content") or "").strip()), "")
                    chat["title"] = make_title(first) or ("Image" if clean_images else "")
                chat["updatedAt"] = now
                handing = _HANDING.get()
                old_queue = chat.get("queue")
                if handing is not None and handing[0] == chat_id and old_queue:
                    rest = [q for q in old_queue if q.get("id") != handing[1]]
                    if rest:
                        chat["queue"] = rest
                    else:
                        chat.pop("queue", None)
                try:
                    await self._save_or_rollback_async(chat, before)
                except BaseException:
                    _set_effort(chat, old_effort or "auto")  # type: ignore[arg-type]
                    council_mod.set_style(chat, old_style)  # type: ignore[arg-type]
                    if old_queue is not None:
                        chat["queue"] = old_queue
                    raise
                await self._start_after_save(chat, pending, from_pc=from_pc, force=force, effort=level,
                                             council=style)
            except BaseException:
                self._store._detach(chat_id)
                raise
        finally:
            self._end_start(chat_id)
        return copy.deepcopy(user), pending["id"]

    def _begin_start(self, chat_id: str) -> None:
        self._starting.add(chat_id)
        self._start_done[chat_id] = asyncio.Event()

    def _end_start(self, chat_id: str) -> None:
        self._starting.discard(chat_id)
        done = self._start_done.pop(chat_id, None)
        if done is not None:
            done.set()  # wakes a stop() that waited for the reply to start

    async def regenerate(self, chat_id: str, *, from_pc: bool = False, via: str = "", force: str = "",
                         effort: Optional[str] = None, message_id: str = "", council: Optional[str] = None) -> str:
        """Write a reply again. Returns the new reply's id.

        Without ``message_id``: the last reply. With it: that reply, wherever it is (Claude's
        "Retry" on an older reply). The reply written before, and everything after it, is kept
        as another version (the arrows under the reply switch back), unless it has no text (a
        failed reply simply goes). When the person gave it a thumbs down, the new reply is told
        what they said (``RETRY_GUIDE``).
        ``from_pc``, ``force`` and ``effort`` as in send() (so "try again with less thinking" is
        one request; ``council`` too, so "try again as a debate" is one as well). ``via`` is
        accepted for symmetry and changes nothing: the user message
        keeps the ``via`` it was sent with.
        Raises NotFound, Busy or UserError (nothing to answer)."""
        self._check_open()
        _require_id(chat_id)
        if effort is not None:
            effort = check_effort(effort)
        if council is not None:
            council = council_mod.check_style(council)
        self._check_free(chat_id)
        self._begin_start(chat_id)
        try:
            chat = await self._store._attach_async(chat_id)
            try:
                self._check_open()
                msgs = chat["messages"]
                before = (chat["title"], chat["updatedAt"], len(msgs))
                cut = len(msgs)
                while cut and msgs[cut - 1].get("role") == "assistant":
                    cut -= 1
                if message_id:
                    at = _message_index(chat, message_id, role="assistant")
                    if msgs[at].get("reminder"):  # (Oracle 2.6: a reminder Oracle wrote into the chat)
                        raise UserError(NOT_A_REPLY)
                    if at < cut:  # (an older reply: the chat branches there)
                        _require_editable(chat)
                    cut = at
                elif msgs and msgs[-1].get("reminder"):  # ("the last reply" is a reminder)
                    raise UserError(NOT_A_REPLY)
                if not any(m.get("role") == "user" for m in msgs[:cut]):
                    raise UserError(NOTHING_TO_ANSWER)
                removed = msgs[cut:]
                versions: Optional[list] = None
                note = ""
                if removed:
                    if any((m.get("content") or "").strip() for m in removed):
                        versions = _versions_here(msgs, cut)
                    elif has_versions(removed[0]):  # (a failed reply goes; its earlier versions stay)
                        head = removed[0]
                        versions = [v for k, v in enumerate(head["alts"]) if k != head["alt"]]
                    first = removed[0]
                    if first.get("role") == "assistant" and (first.get("reaction") or {}).get("value") == "down":
                        note = reaction_text(first["reaction"])
                now = now_iso()
                level = chat_effort(chat) if effort is None else effort
                style = council_mod.chat_style(chat) if council is None else council
                pending = self._new_reply(now, level)
                if versions:
                    pending = _with_versions(pending, [*versions, None])  # type: ignore[assignment]
                if note:
                    pending["retryNote"] = note  # type: ignore[typeddict-unknown-key]
                msgs[cut:] = [pending]
                chat["updatedAt"] = now
                old_effort, old_style = chat.get("effort"), council_mod.chat_style(chat)
                _set_effort(chat, level)  # type: ignore[arg-type]
                council_mod.set_style(chat, style)  # type: ignore[arg-type]
                try:
                    await self._save_or_rollback_async(chat, (before[0], before[1], cut))
                except BaseException:
                    msgs[cut:] = removed
                    _set_effort(chat, old_effort or "auto")  # type: ignore[arg-type]
                    council_mod.set_style(chat, old_style)  # type: ignore[arg-type]
                    self._store._refresh_summary(chat)
                    raise
                await self._start_after_save(chat, pending, from_pc=from_pc, force=force, effort=level,
                                             council=style)
            except BaseException:
                self._store._detach(chat_id)
                raise
        finally:
            self._end_start(chat_id)
        return pending["id"]

    # -- message actions (Oracle 2.2): edit, delete, versions, reactions ---------------------
    #
    # As in Claude: editing a message of yours sends it again and Oracle answers it again; what
    # was there before (the old message, its reply and everything after) stays as another
    # version, and arrows under the message switch between versions. Retry does the same for a
    # reply. Deleting a message of yours takes Oracle's reply to it too. Oracle's own chats of a
    # project (the project chat and its threads) can't be edited or have messages deleted: they
    # are a record of what Oracle did. A thumbs up or down can be given everywhere.

    async def edit_message(self, chat_id: str, message_id: str, content: str, *, from_pc: bool = False,
                           via: str = "", force: str = "", effort: Optional[str] = None) -> tuple[Message, str]:
        """Change one of the person's messages and answer it again. Returns ``(the new message,
        the new reply's id)`` like send(). The message keeps its pictures."""
        self._check_open()
        _require_id(chat_id)
        if effort is not None:
            effort = check_effort(effort)
        self._check_free(chat_id)
        if not isinstance(content, str):
            raise UserError("The message must be text.")
        if len(content) > MAX_CONTENT:
            raise UserError(f"This message is too long (the limit is {MAX_CONTENT:,} characters). "
                            "Try sending it in parts.")
        content = _clean_text(content)
        self._begin_start(chat_id)
        try:
            chat = await self._store._attach_async(chat_id)
            try:
                self._check_open()
                _require_editable(chat)
                msgs = chat["messages"]
                i = _message_index(chat, message_id, role="user")
                old = msgs[i]
                if not content.strip() and not old.get("images"):
                    raise UserError("Type a message first.", 400)
                before = (chat["title"], chat["updatedAt"], len(msgs))
                removed = msgs[i:]
                now = now_iso()
                user: Message = {"id": new_message_id(), "role": "user", "content": content, "createdAt": now}
                if old.get("images"):
                    user["images"] = list(old["images"])
                if isinstance(via, str) and via:
                    user["via"] = via[:MAX_VIA]
                user = _with_versions(user, [*_versions_here(msgs, i), None])  # type: ignore[assignment]
                level = chat_effort(chat) if effort is None else effort
                pending = self._new_reply(now, level)
                msgs[i:] = [user, pending]
                chat["updatedAt"] = now
                old_effort = chat.get("effort")
                _set_effort(chat, level)  # type: ignore[arg-type]
                try:
                    await self._save_or_rollback_async(chat, (before[0], before[1], i))
                except BaseException:
                    msgs[i:] = removed
                    _set_effort(chat, old_effort or "auto")  # type: ignore[arg-type]
                    self._store._refresh_summary(chat)
                    raise
                await self._start_after_save(chat, pending, from_pc=from_pc, force=force, effort=level,
                                             council=council_mod.chat_style(chat))
            except BaseException:
                self._store._detach(chat_id)
                raise
        finally:
            self._end_start(chat_id)
        return light_message(copy.deepcopy(user)), pending["id"]

    async def delete_message(self, chat_id: str, message_id: str) -> Chat:
        """Delete a message: one of the person's goes with Oracle's reply to it. Where the
        message has other versions, only the one shown goes, and the version before it is shown
        again. Returns the chat (``light_chat``)."""
        def change(chat: Chat) -> bool:
            _require_editable(chat)
            msgs = chat["messages"]
            i = _message_index(chat, message_id)
            if has_versions(msgs[i]):
                head = msgs[i]
                versions = list(head["alts"])
                shown = head["alt"]
                del versions[shown]
                k = max(0, shown - 1)
                if len(versions) == 1:
                    msgs[i:] = versions[0]
                else:
                    _show_version(msgs, i, versions, k)
                return True
            end = i + 1
            if msgs[i].get("role") == "user":
                while end < len(msgs) and msgs[end].get("role") == "assistant":
                    end += 1
            del msgs[i:end]
            return True

        return await self._change_messages(chat_id, change, touch=True)

    async def show_version(self, chat_id: str, message_id: str, version: int) -> Chat:
        """Show version ``version`` (from 0) of the place in the chat where ``message_id`` is."""
        def change(chat: Chat) -> bool:
            _require_editable(chat)
            msgs = chat["messages"]
            i = _message_index(chat, message_id)
            head = msgs[i]
            if not has_versions(head) or isinstance(version, bool) or not isinstance(version, int) \
                    or not 0 <= version < len(head["alts"]):
                raise UserError("That version doesn't exist any more.", 404)
            if version == head["alt"]:
                return False
            _show_version(msgs, i, _versions_here(msgs, i), version)
            return True

        return await self._change_messages(chat_id, change, touch=False)

    async def react(self, chat_id: str, message_id: str, reaction: Optional[dict]) -> Message:
        """Give a reply a thumbs up or down (``reaction``: value "up" or "down", with reasons and a
        note), or take it back (None). Returns the reply. ``on_feedback(chat_id, text)`` is told
        about a new one."""
        _require_id(chat_id)
        clean = clean_reaction(reaction) if reaction is not None else None
        if reaction is not None and clean is None:
            raise UserError("“value” must be “up” or “down”.", 400)
        chat = await self._store._attach_async(chat_id)
        try:
            i = _message_index(chat, message_id, role="assistant")
            msg = chat["messages"][i]
            if msg.get("pending"):
                raise UserError("Wait until Oracle has finished this reply.", 409)
            old = msg.get("reaction")
            if clean is None:
                msg.pop("reaction", None)
            else:
                clean["at"] = now_iso()
                msg["reaction"] = clean  # type: ignore[typeddict-unknown-key]
            try:
                await self._store._save_checked_async(chat)
            except OSError as exc:
                if old is None:
                    msg.pop("reaction", None)
                else:
                    msg["reaction"] = old  # type: ignore[typeddict-unknown-key]
                raise _disk_error("save this chat", exc) from exc
            result = light_message(copy.deepcopy(msg))
        finally:
            self._store._detach(chat_id)
        if clean is not None and self._on_feedback is not None:
            said = reaction_text(clean)
            if clean["value"] == "down" or clean.get("note"):
                try:
                    self._on_feedback(chat_id, said)
                except Exception:  # noqa: BLE001
                    log.exception("on_feedback failed for chat %s", chat_id)
        return result

    async def _change_messages(self, chat_id: str, change: Callable[[Chat], bool], *, touch: bool) -> Chat:
        """Change the messages of a chat with no reply being written, and save. ``touch``: the
        chat moves up the list (its ``updatedAt`` changes) — for a change of what was said."""
        self._check_open()
        _require_id(chat_id)
        self._check_free(chat_id)
        self._begin_start(chat_id)
        try:
            chat = await self._store._attach_async(chat_id)
            try:
                old = list(chat["messages"])
                old_updated = chat["updatedAt"]
                if change(chat):
                    chat["updatedAt"] = now_iso() if touch else _later(old_updated)
                    try:
                        await self._store._save_checked_async(chat)
                    except OSError as exc:
                        chat["messages"][:] = old
                        chat["updatedAt"] = old_updated
                        self._store._refresh_summary(chat)
                        raise _disk_error("save this chat", exc) from exc
                result = copy.deepcopy(chat)
            finally:
                self._store._detach(chat_id)
        finally:
            self._end_start(chat_id)
        result["generating"] = False
        return light_chat(result)

    async def stop(self, chat_id: str) -> None:
        """Stop the reply being written in this chat, keeping what was written
        (``error: "Stopped"``), and wait until it is saved. Does nothing if no
        reply is being written. Raises NotFound for an unknown chat.

        A send or retry that is still saving its messages (the reply hasn't started yet) is
        waited for, and its reply is stopped as soon as it starts: a Stop pressed right after
        Send must not be lost."""
        _require_id(chat_id)
        starting = self._start_done.get(chat_id)
        if starting is not None:
            await starting.wait()
        gen = self._gens.get(chat_id)
        if gen is None:
            if not self._store._exists(chat_id):
                raise NotFound(CHAT_NOT_FOUND)
            return
        gen.end("stopped")
        if gen.task is not None:
            await asyncio.wait({gen.task})  # not `await task`: that would pass our own cancellation on

    def stream(self, chat_id: str) -> AsyncIterator[StreamEvent]:
        """Follow a chat's reply: ``snapshot`` (or ``idle`` with the last reply
        when nothing is being written), then ``delta``s, then ``done`` or
        ``error``; then the iterator ends. Safe to abandon and re-open at any
        time. Raises NotFound (when iterated) for an unknown chat."""
        return self._stream(chat_id)

    def stop_soon(self, chat_id: str, notice: str = "") -> None:
        """Stop the reply being written in this chat without waiting for it (on the event loop;
        screen control stopped on the PC). ``notice`` is added under the reply first. Nothing
        happens when no reply is being written."""
        gen = self._gens.get(chat_id)
        if gen is None or gen.finishing:
            return
        gen.notice(notice)
        gen.end("stopped")

    def generating(self, chat_id: str) -> bool:
        """True while a reply is being written in this chat."""
        return chat_id in self._gens

    def busy(self) -> bool:
        """True while a reply is being written in any chat."""
        return bool(self._gens)

    def models_in_use(self) -> set[str]:
        """The models writing replies right now (past loading); the council doesn't unload them."""
        return {g.active_model for g in self._gens.values() if g.active_model and not g.finishing}

    def answering(self) -> bool:
        """True while a reply is using the model: it is past waiting for the model to load and
        not finished yet (between two steps too, e.g. while a web search runs). Switching or
        unloading the model now would cut the reply short. (A reply still waiting for the model
        doesn't count: it waits for whichever model is picked. A reply with a council counts
        from the moment the council convenes: its seats load their own models.)"""
        return any(g.answering for g in self._gens.values())

    async def shutdown(self) -> None:
        """Stop every reply in progress, keeping and saving the partial text
        (``error: "Interrupted"``), and wait for all saves. New sends fail."""
        self._closing = True
        for waiter in list(self._waiters.values()):
            waiter.cancel()
        gens = list(self._gens.values())
        for gen in gens:
            gen.end("shutdown")
        tasks = {g.task for g in gens if g.task is not None}
        if tasks:
            await asyncio.wait(tasks)
        saves = set(self._saves)
        if saves:
            await asyncio.wait(saves)

    # -- the queue: messages typed while a reply is being written -----------------
    #
    # A chat's waiting messages are stored in the chat (``queue``), so they survive a reload and
    # every device sees them. The oldest one is sent by itself when a reply finishes well; after
    # Stop, an error, or a restart they wait for "Send now" (or the next reply that finishes
    # well). An error that would also stop the next message (no model, the model can't load)
    # removes them, with a notice under the reply. Every change is told to the readers of the
    # chat's stream as a ``queue`` event; snapshot, idle, done and error carry the queue too.

    async def queue_add(self, chat_id: str, content: str, images: Optional[list[str]] = None, *,
                        via: str = "", effort: Optional[str] = None, council: Optional[str] = None
                        ) -> tuple[list[QueuedMessage], Optional[tuple[Message, str]]]:
        """Line up a message. Returns ``(queue, None)``; or, when no reply is being written and
        nothing else waits (the reply ended just before the message arrived), the message is
        sent at once instead: ``(queue, (user_message, assistant_message_id))``.
        Raises NotFound or UserError (empty, too long, bad pictures, the queue is full, disk)."""
        self._check_open()
        _require_id(chat_id)
        content, clean_images = await self._check_message(content, images)
        if effort is not None:
            effort = check_effort(effort)
        if council is not None:
            council = council_mod.check_style(council)
        item: QueuedMessage = {"id": new_message_id(), "content": content, "createdAt": now_iso()}
        if clean_images:
            item["images"] = clean_images
        if isinstance(via, str) and via:
            item["via"] = via[:MAX_VIA]
        if effort is not None:
            item["effort"] = effort
        if council is not None:
            item["council"] = council  # type: ignore[typeddict-unknown-key]
        chat = await self._store._attach_async(chat_id)
        try:
            queue = list(chat.get("queue") or [])
            idle = not ({chat_id} & (self._gens.keys() | self._starting | self._sending_now | self._handing))
            if not (idle and not queue):
                if len(queue) >= MAX_QUEUE:
                    raise UserError(QUEUE_FULL, 409)
                await self._save_queue(chat, [*queue, item])
                return chat_queue(chat), None
        finally:
            self._store._detach(chat_id)
        try:
            sent = await self._send_item(chat_id, item)
        except Busy:  # a reply started meanwhile: then the message waits after all
            return await self.queue_add(chat_id, content, clean_images, via=via, effort=effort, council=council)
        return chat_queue(await self._store.get_async(chat_id)), sent

    async def queue_edit(self, chat_id: str, item_id: str, content: str, *,
                         via: Optional[str] = None) -> list[QueuedMessage]:
        """Change the text of a waiting message. ``via``: who changed it ("pc" or a device id);
        the message then goes out as theirs (so text written on a phone never gets the PC's
        rights, whoever typed the first version). Raises NotFound (chat or message gone: the
        message may have been sent meanwhile) or UserError."""
        _require_id(chat_id)
        chat = await self._store._attach_async(chat_id)
        try:
            queue = copy.deepcopy(list(chat.get("queue") or []))
            item = next((q for q in queue if q.get("id") == item_id), None)
            if item is None:
                raise NotFound(QUEUED_GONE)
            text, _ = await self._check_message(content, item.get("images"), check_images=False)
            item["content"] = text
            if via is not None:
                if isinstance(via, str) and via:
                    item["via"] = via[:MAX_VIA]
                else:
                    item.pop("via", None)
            await self._save_queue(chat, queue)
            return chat_queue(chat)
        finally:
            self._store._detach(chat_id)

    async def queue_remove(self, chat_id: str, item_id: str) -> list[QueuedMessage]:
        """Remove a waiting message (removing one that is gone already is not an error)."""
        _require_id(chat_id)
        chat = await self._store._attach_async(chat_id)
        try:
            queue = [q for q in chat.get("queue") or [] if q.get("id") != item_id]
            if len(queue) != len(chat.get("queue") or []):
                await self._save_queue(chat, queue)
            return chat_queue(chat)
        finally:
            self._store._detach(chat_id)

    async def queue_send_now(self, chat_id: str, item_id: str, *,
                             stop: Optional[Callable[[str], Awaitable[None]]] = None,
                             via: Optional[str] = None) -> tuple[Message, str]:
        """"Send now": stop the reply being written (keeping what was written, like Stop; ``stop``
        is the app's own Stop, which also ends a screen run), then send this waiting message at
        once. The rest of the queue goes on as usual after its reply. If the message can't be
        sent it goes back to its place and the error is raised. ``via``: who pressed it, when
        the message is to go out as sent from there (None: as sent by whoever typed it)."""
        _require_id(chat_id)
        if chat_id in self._sending_now or chat_id in self._handing:
            raise Busy()
        self._sending_now.add(chat_id)  # (the reply that is stopped must not send the next one)
        try:
            item = await self._queue_peek(chat_id, item_id)
            if chat_id in self._gens or chat_id in self._starting:
                await (stop or self.stop)(chat_id)
            out = copy.deepcopy(item)
            if via is not None:
                out["via"] = via[:MAX_VIA] if isinstance(via, str) else ""
            return await self._hand_over(chat_id, out)
        finally:
            self._sending_now.discard(chat_id)

    async def _check_message(self, content: Any, images: Any, *, check_images: bool = True
                             ) -> tuple[str, list[str]]:
        """send()'s checks of a message: its cleaned text and pictures, or UserError."""
        if not isinstance(content, str):
            raise UserError("The message must be text.")
        if len(content) > MAX_CONTENT:
            raise UserError(f"This message is too long (the limit is {MAX_CONTENT:,} characters). "
                            "Try sending it in parts.")
        content = _clean_text(content)
        if check_images:
            clean_images = await asyncio.to_thread(validate_images, images) if images else []
        else:
            clean_images = list(images or [])
        if not content.strip() and not clean_images:
            raise UserError("Type a message or attach an image first.")
        return content, clean_images

    async def _save_queue(self, chat: Chat, queue: list[QueuedMessage]) -> None:
        """Store a chat's new queue (the chat is attached) and tell its readers; on a disk error
        the old queue stays and UserError is raised."""
        old = chat.get("queue")
        before = _waiting_words(chat)
        if queue:
            chat["queue"] = queue
        else:
            chat.pop("queue", None)
        try:
            await self._store._save_checked_async(chat)
        except OSError as exc:
            if old is None:
                chat.pop("queue", None)
            else:
                chat["queue"] = old
            raise _disk_error("save this chat", exc) from exc
        self._tell_queue(chat)
        gen = self._gens.get(chat["id"])
        if gen is not None and self._on_limit is not None \
                and sets_limit(words for words in _waiting_words(chat) if words not in before):
            self._on_limit(gen.run_id)

    def _tell_queue(self, chat: Chat) -> None:
        gen = self._gens.get(chat["id"])
        if gen is None:
            return
        event: StreamEvent = {"type": "queue", "queue": chat_queue(chat)}
        for sub in list(gen.subscribers):
            sub.push(event)

    async def _queue_peek(self, chat_id: str, item_id: Optional[str] = None) -> QueuedMessage:
        """A waiting message of a chat (None: the oldest), left where it is. Raises NotFound
        when it isn't there."""
        queue = (await self._store.get_async(chat_id)).get("queue") or []
        item = queue[0] if item_id is None and queue else next((q for q in queue if q.get("id") == item_id), None)
        if item is None:
            raise NotFound(QUEUED_GONE)
        return copy.deepcopy(item)

    async def _hand_over(self, chat_id: str, item: QueuedMessage) -> tuple[Message, str]:
        """Send a waiting message: send() takes it out of the queue in the same save that adds
        it to the chat (_HANDING). Meanwhile no other send may start in this chat, and a message
        lined up meanwhile waits behind it. On any error it stays where it was."""
        self._handing.add(chat_id)
        token = _HANDING.set((chat_id, str(item.get("id") or "")))
        try:
            return await self._send_item(chat_id, item)
        finally:
            _HANDING.reset(token)
            self._handing.discard(chat_id)

    async def _send_item(self, chat_id: str, item: QueuedMessage) -> tuple[Message, str]:
        if self._sender is not None:
            return await self._sender(chat_id, copy.deepcopy(item))
        via = item.get("via") or ""
        return await self.send(chat_id, item.get("content", ""), list(item.get("images") or []),
                               from_pc=via == "pc", via=via, effort=item.get("effort"),
                               council=item.get("council"))  # type: ignore[arg-type]

    def _is_blocked(self) -> bool:
        if self._blocked is None:
            return False
        try:
            return bool(self._blocked())
        except Exception:  # noqa: BLE001 - when in doubt, wait
            log.debug("blocked() failed", exc_info=True)
            return True

    async def _send_next(self, chat_id: str) -> Optional[dict]:
        """Send the oldest waiting message of a chat whose reply just finished well. Returns
        ``{"messageId", "assistantId"}`` when it went out, else None (it stays waiting)."""
        if self._closing or chat_id in self._sending_now or self._store._is_deleted(chat_id):
            return None
        if self._is_blocked():
            self._wait_then_send(chat_id)
            return None
        if chat_id in self._handing:
            return None
        try:
            item = await self._queue_peek(chat_id)
        except NotFound:
            return None
        try:
            user, assistant_id = await self._hand_over(chat_id, item)
        except Exception as exc:  # noqa: BLE001 - it waits for "Send now"
            log.info("A waiting message in chat %s was not sent: %s", chat_id, exc)
            return None
        return {"messageId": user.get("id", ""), "assistantId": assistant_id}

    def _wait_then_send(self, chat_id: str) -> None:
        if chat_id in self._waiters or self._closing:
            return

        async def wait() -> None:
            try:
                while not self._closing and not self._store._is_deleted(chat_id):
                    await asyncio.sleep(QUEUE_RETRY_SECONDS)
                    if chat_id in self._gens or chat_id in self._starting or chat_id in self._sending_now:
                        return  # a reply runs again: its end sends the next one
                    if not self._is_blocked():
                        break
                else:
                    return
            except asyncio.CancelledError:
                return
            finally:
                self._waiters.pop(chat_id, None)
            if (await self._store.get_async(chat_id)).get("queue"):
                await self._send_next(chat_id)

        task = asyncio.get_running_loop().create_task(wait(), name=f"oracle-queue-{chat_id}")
        self._waiters[chat_id] = task

    # -- internals -------------------------------------------------------------

    def _check_open(self) -> None:
        if self._closing:
            raise UserError(CLOSING, 503)

    def _check_free(self, chat_id: str) -> None:
        if chat_id in self._gens or chat_id in self._starting:
            raise Busy()
        if chat_id in self._handing and (_HANDING.get() or ("",))[0] != chat_id:
            raise Busy()  # a waiting message is being sent: only that send may start

    def _model(self) -> tuple[str, str]:
        try:
            model_id, name = self._current_model()
        except Exception:  # noqa: BLE001 - the model name is cosmetic here
            log.debug("current_model() failed", exc_info=True)
            return "", ""
        return (model_id if isinstance(model_id, str) else "", name if isinstance(name, str) else "")

    def _can_see(self, model_id: str) -> bool:
        if self._sees_pictures is None:
            return True
        try:
            return bool(self._sees_pictures(model_id))
        except Exception:  # noqa: BLE001 - when in doubt, send the chat as it is
            log.debug("sees_pictures() failed", exc_info=True)
            return True

    def _new_reply(self, now: str, effort: str = "auto") -> Message:
        model_id, model_name = self._model()
        reply: Message = {"id": new_message_id(), "role": "assistant", "content": "", "reasoning": "",
                          "modelId": model_id, "modelName": model_name, "createdAt": now, "pending": True}
        _set_effort(reply, effort)  # type: ignore[arg-type]
        return reply

    def _save_or_rollback(self, chat: Chat, before: tuple[str, str, int]) -> None:
        """Save after adding messages; on a disk error undo the change
        (``before`` = old title, old updatedAt, old message count) and raise UserError."""
        try:
            self._store.save(chat)
        except OSError as exc:
            chat["title"], chat["updatedAt"] = before[0], before[1]
            del chat["messages"][before[2]:]
            self._store._refresh_summary(chat)
            raise _disk_error("save this chat", exc) from exc

    async def _save_or_rollback_async(self, chat: Chat, before: tuple[str, str, int]) -> None:
        """_save_or_rollback() with the disk write in a worker thread."""
        try:
            await self._store._save_checked_async(chat)
        except OSError as exc:
            chat["title"], chat["updatedAt"] = before[0], before[1]
            del chat["messages"][before[2]:]
            self._store._refresh_summary(chat)
            raise _disk_error("save this chat", exc) from exc

    async def _start_after_save(self, chat: Chat, message: Message, *, from_pc: bool = False,
                                force: str = "", effort: str = "auto", council: str = "off") -> None:
        """Start the reply, unless the chat was deleted or Oracle began shutting down while the
        new messages were being saved (then the reply is marked interrupted instead)."""
        if self._store._is_deleted(chat["id"]):
            raise NotFound(CHAT_NOT_FOUND)
        if self._closing:
            message.pop("pending", None)
            message["error"] = INTERRUPTED
            await self._save_quietly(chat)
            raise UserError(CLOSING, 503)
        self._start(chat, message, from_pc=from_pc, force=force, effort=effort, council=council)

    def _reply_asks(self, gen: _Generation, on: bool) -> None:
        self._store._set_asking(gen.chat_id, on)
        if self._on_asking is not None:
            self._on_asking(gen.chat_id, on, bool(gen.subscribers))

    def _start(self, chat: Chat, message: Message, *, from_pc: bool = False, force: str = "",
               effort: str = "auto", council: str = "off") -> None:
        gen = _Generation(chat, message, from_pc=bool(from_pc), force=force if isinstance(force, str) else "",
                          effort=effort if effort in EFFORTS else "auto",
                          council=council if council in council_mod.STYLES else "off")
        gen.on_asking = lambda on: self._reply_asks(gen, on)
        self._gens[gen.chat_id] = gen
        self._store._set_generating(gen.chat_id, True)
        if self._on_start is not None:
            try:
                self._on_start(gen.chat_id)
            except Exception:  # noqa: BLE001 - a listener never keeps a reply from starting
                log.exception("on_start failed for chat %s", gen.chat_id)
        loop = asyncio.get_running_loop()
        gen.task = loop.create_task(self._run(gen), name=f"oracle-reply-{gen.chat_id}")
        gen.saver = loop.create_task(self._autosave(gen), name=f"oracle-autosave-{gen.chat_id}")

    def _on_chat_deleted(self, chat_id: str) -> None:
        gen = self._gens.get(chat_id)
        if gen is not None and not gen.finishing and gen.task is not None:
            gen.end("deleted")

    async def _run(self, gen: _Generation) -> None:
        gen.started = True
        msg = gen.message
        result: dict = {}
        error = ""
        loading = False
        try:
            if gen.stop_reason:  # Stop, Delete or Quit arrived before the reply began
                raise asyncio.CancelledError
            loading = True
            upto = next((i for i, m in enumerate(gen.chat["messages"]) if m is msg), len(gen.chat["messages"]))
            hold = await self._deliberate(gen, upto)  # None: an ordinary reply
            async with (hold if hold is not None else contextlib.nullcontext()):
                if hold is None:
                    await self._ensure_loaded()
                    model_id, model_name = self._model()
                    if model_id and self._route is not None and not self._screen_armed(gen):
                        model_id, model_name = await self._routed(gen, model_id, model_name, upto)
                else:  # (the council's choice, loaded and held by ``hold``)
                    model_id, model_name = gen.fixed_model, gen.delib.final_name if gen.delib else ""
                if not model_id:
                    raise UserError(NO_MODEL)
                loading = False
                gen.answering = True  # (a council's reply is answering already, see _deliberate)
                gen.active_model = model_id
                msg["modelId"], msg["modelName"] = model_id, model_name  # the model that actually answers
                plan = RunPlan()
                if self._tools is not None:
                    plan = await self._tools.plan(gen.chat, from_pc=gen.from_pc, model_id=model_id, force=gen.force)
                if plan.error:
                    raise UserError(plan.error)
                fields = await self._effort_fields(gen, model_id)
                plan.speed = self._speed_of(model_id, gen.chat, upto)
                if fields:  # (the same thinking level for every request of the reply)
                    plan.step_extra = _merge_fields(dict(plan.step_extra), fields)
                if plan.own_only:
                    # Only Oracle's own tools (Oracle 2.6): an ordinary reply until one of them
                    # is used (a reply with a step counts as outside text, see _finish).
                    gen.outside = bool(plan.sources or plan.user_prefix.strip())
                else:
                    gen.outside = bool(plan.tools or plan.sources or plan.system_text.strip()
                                       or plan.user_prefix.strip())
                for text in plan.notices:
                    gen.notice(text)
                gen.add_sources(plan.sources)
                if gen.delib is not None:
                    self._hand_over_notes(gen, plan)
                history = await fit_history(gen.chat, upto, plan, old_pictures=self._can_see(model_id),
                                            tags=self._tags(model_id))
                if not history or history[-1].get("role") != "user":
                    raise UserError(NOTHING_TO_ANSWER)
                gen.t_start = time.monotonic()
                if not plan.tools:
                    raw = await self._write_plain(gen, model_id, history, plan)
                elif plan.session is not None:
                    async with plan.session:  # (a screen run: held from the first step to the last)
                        raw = await self._run_tools(gen, model_id, history, plan, upto)
                else:
                    raw = await self._run_tools(gen, model_id, history, plan, upto)
                result = raw if isinstance(raw, dict) else {}
                self._check_reply(gen, plan, result)
        except asyncio.CancelledError:
            # We are the only ones who cancel this task (stop, shutdown, delete,
            # or the loop closing); finish it properly instead of re-raising.
            error = {"stopped": STOPPED, "deleted": CHAT_DELETED}.get(gen.stop_reason, INTERRUPTED)
        except UserError as exc:
            error = exc.message or GENERIC_ERROR
            gen.no_model = loading
        except (asyncio.TimeoutError, TimeoutError):
            error = TIMEOUT_ERROR
        except ConnectionError:
            error = CONNECTION_ERROR
        except Exception:  # noqa: BLE001
            log.exception("Writing a reply in chat %s failed", gen.chat_id)
            error = GENERIC_ERROR
        await self._finish(gen, result, error)

    async def _routed(self, gen: _Generation, model_id: str, model_name: str, upto: int) -> tuple[str, str]:
        """The model that writes this reply (Oracle 3.5): the chat's own, or a free machine's
        (see ``route`` in __init__). Never fails the reply: when in doubt, the chat's model."""
        assert self._route is not None
        last = next((m for m in reversed(gen.chat["messages"][:upto]) if m.get("role") == "user"), None)
        pictures = bool(last and last.get("images"))
        try:
            routed = await self._route(model_id, pictures)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - sharing the work is a nicety, never a failure
            log.warning("Choosing a free machine for a reply failed", exc_info=True)
            return model_id, model_name
        if not routed:
            return model_id, model_name
        new_id, new_name, text = routed
        if not isinstance(new_id, str) or not new_id:
            return model_id, model_name
        gen.routed_from = model_id
        if text:
            gen.notice(text)
        return new_id, (new_name if isinstance(new_name, str) else "") or new_id

    def jobs(self) -> list[dict[str, Any]]:
        """The replies being written now (Oracle 3.5, the Monitor's "Jobs"), oldest first:
        ``{"chatId", "title", "model", "state": "waiting" | "writing", "seconds", "council",
        "routedFrom"}``. "waiting": for its model to load (or for the council to convene)."""
        now = time.monotonic()
        out: list[dict[str, Any]] = []
        for gen in sorted(self._gens.values(), key=lambda g: g.t_created):
            if gen.finishing:
                continue
            out.append({
                "chatId": gen.chat_id,
                "title": str(gen.chat.get("title") or ""),
                "model": gen.active_model,
                "state": "writing" if gen.answering else "waiting",
                "seconds": max(0, int(now - gen.t_created)),
                "council": gen.council != "off",
                "routedFrom": gen.routed_from,
            })
        return out

    # -- the council (Oracle 2.3, oracle.council) ------------------------------------------

    async def _deliberate(self, gen: _Generation, upto: int) -> Optional[Any]:
        """Let the council's seats work, when this reply has a council. Returns the hold of the
        final answer's model (an async context manager that loads it and keeps it loaded), or
        None for an ordinary reply."""
        desk = self._council
        if desk is None or gen.council not in council_mod.STORED_STYLES:
            return None
        chat_model, chat_name = self._model()
        setup = desk.setup(gen.council, gen.chat, chat_model, chat_name)
        if setup is None:  # (Council is switched off in Settings: an ordinary reply)
            return None
        if self._screen_armed(gen):
            gen.notice(council_mod.NOTICE_SCREEN)
            return None
        if _said_aloud(gen.chat, upto):  # (Oracle 2.2's voice conversations take turns quickly)
            gen.notice(council_mod.NOTICE_SPOKEN)
            return None

        async def fit(plan: RunPlan, model_id: str) -> list[dict]:
            return await fit_history(gen.chat, upto, plan, old_pictures=self._can_see(model_id),
                                     tags=self._tags(model_id))

        delib = desk.begin(setup, gen, chat=gen.chat, fit=fit, effort=gen.effort, from_pc=gen.from_pc,
                           chat_model=chat_model, chat_model_name=chat_name)
        gen.delib = delib
        # From here on the seats load and use their models: a model switch, Unload or restart
        # asked for meanwhile waits until the whole reply is finished (see answering).
        gen.answering = True
        gen.council_changed()
        started = time.monotonic()
        await delib.run()
        delib.record["ms"] = int((time.monotonic() - started) * 1000)
        if not delib.seats_helped():
            gen.notice(council_mod.NOTICE_ALONE.format(model=delib.final_name or delib.final_model))
        gen.fixed_model = delib.final_model
        return desk.hooks.hold(delib.final_model)

    @staticmethod
    def _hand_over_notes(gen: _Generation, plan: RunPlan) -> None:
        """Put the council's work into the final answer's request: the seats' notes in front of
        the person's newest message (after any project passages), and the role of the seat that
        answers (Review, Route) in the system message. A screen run gets none of it."""
        delib = gen.delib
        if delib is None or plan.max_actions is not None:
            return
        notes = delib.notes(plan.n_ctx)
        if notes:
            plan.user_prefix = "\n\n".join(p for p in (plan.user_prefix, notes) if p and p.strip())
        if delib.final_role:
            plan.house_text = "\n\n".join(p for p in (plan.house_text, delib.final_role) if p and p.strip())

    def _screen_armed(self, gen: _Generation) -> bool:
        """Screen control is switched on in this chat (then the council sits out)."""
        armed = getattr(self._tools, "screen_armed", None)
        if armed is None:
            return False
        try:
            return bool(armed(gen.chat, from_pc=gen.from_pc))
        except Exception:  # noqa: BLE001
            log.debug("screen_armed() failed", exc_info=True)
            return False

    async def _effort_fields(self, gen: _Generation, model_id: str) -> dict:
        """The request fields of the reply's thinking level (see ``effort`` in __init__); also
        notes on ``gen`` which levels the model offers."""
        if self._effort is None:
            return {}
        try:
            found = await self._effort(model_id, gen.effort)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - then the model's own setting decides
            log.warning("Working out the thinking level of a reply failed", exc_info=True)
            return {}
        if not found:
            return {}
        fields, choices = found
        gen.choices = [c for c in choices if c in EFFORTS]
        return dict(fields) if isinstance(fields, dict) else {}

    def _speed_of(self, model_id: str, chat: Chat, upto: int) -> float | None:
        """How many tokens a second ``model_id`` wrote lately: its latest reply in this run of
        Oracle, else its latest reply in this chat (None: not known)."""
        known = self._speeds.get(model_id)
        if known:
            return known
        for m in reversed(chat.get("messages", [])[:upto]):
            if m.get("role") == "assistant" and m.get("modelId") == model_id:
                speed = _speed_in(m.get("stats"))
                if speed is not None:
                    return speed
        return None

    def _note_speed(self, gen: _Generation) -> None:
        """Remember the speed of the reply's model, and point out once per model and run when it
        is so slow that the model most likely doesn't fit in the graphics card. Not for a reply that
        went to another machine because its own was busy: the person didn't choose that model, and
        it may have borrowed memory from the busy machine."""
        msg = gen.message
        model_id = msg.get("modelId") or ""
        speed = _speed_in(msg.get("stats"))
        if not model_id or speed is None:
            return
        self._speeds[model_id] = speed
        if speed >= SLOW_TOKENS_PER_SECOND or model_id in self._slow_told or gen.routed_from:
            return
        self._slow_told.add(model_id)
        notices = msg.setdefault("notices", [])
        machines = self._borrows(model_id) if self._borrows and not is_remote(model_id) else ""
        slow = SLOW_ELSEWHERE if is_remote(model_id) else SLOW_BORROWED if machines else SLOW_MODEL
        text = slow.format(machines=machines, model=msg.get("modelName") or "This model", speed=f"{speed:.1f}")[:MAX_NOTICE_CHARS]
        if text not in notices and len(notices) < MAX_NOTICES:
            notices.append(text)

    @staticmethod
    def _time_up(gen: _Generation) -> tuple[str, str]:
        """The error of a reply whose time ran out before an answer, and the level its Retry
        offers (one step less thinking; "" when there is nothing to offer)."""
        model = gen.message.get("modelName") or "The model"
        text = TIME_UP_NO_ANSWER.format(model=model)
        _, retry = ChatManager._thought_too_long(gen)
        if retry and retry != "off":
            return text + TIME_UP_RETRY_LEVEL.format(level=retry.capitalize()), retry
        if retry == "off":
            return text + TIME_UP_RETRY_LEVEL.format(level="Off"), retry
        return text + TIME_UP_RETRY, ""

    @staticmethod
    def _thought_too_long(gen: _Generation) -> tuple[str, str]:
        """The error of a reply that only thought until it ran out of room, and the level its
        Retry offers ("" when the message box has nothing to offer)."""
        choices = gen.choices
        if not choices:
            return THOUGHT_TOO_LONG, ""
        level = gen.effort
        if level == "auto":
            return THOUGHT_TOO_LONG_AUTO, "low" if "low" in choices else "off"
        if level == "off":
            return THOUGHT_TOO_LONG_OFF, ""
        lower = [c for c in ("off", "low", "medium", "high")[:("off", "low", "medium", "high").index(level)]
                 if c in choices]
        if lower == ["off"]:
            return THOUGHT_TOO_LONG_LOW, "off"
        return THOUGHT_TOO_LONG_LEVEL, lower[-1] if lower else "off"

    def _tags(self, model_id: str) -> Collection[str]:
        if self._control_tags is None:
            return ()
        try:
            tags = self._control_tags(model_id)
            return tuple(t for t in tags if isinstance(t, str)) if tags else ()
        except Exception:  # noqa: BLE001 - defang's own list still applies
            log.debug("control_tags() failed", exc_info=True)
            return ()

    @staticmethod
    def _check_reply(gen: _Generation, plan: RunPlan, result: dict) -> None:
        """Oracle 2.7.3: let the plan look at the finished reply (``RunPlan.check``): what it
        returns is shown under the reply, for example that no thread was started although
        the text says so."""
        if plan.check is None:
            return
        msg = gen.message
        text = msg.get("content") if isinstance(msg.get("content"), str) and msg.get("content") else \
            result.get("content")
        try:
            lines = plan.check(text if isinstance(text, str) else "", list(msg.get("steps") or ()))
        except Exception:  # noqa: BLE001 - a check must never keep a reply from ending
            log.exception("Checking the reply in chat %s failed", gen.chat_id)
            return
        for line in lines or ():
            gen.notice(line)

    async def _write_plain(self, gen: _Generation, model_id: str, history: list[dict], plan: RunPlan) -> dict:
        """Write a reply without tools. When the model goes away meanwhile, Oracle waits for it and
        writes the reply again from its beginning."""
        come_back = self._come_back(gen, model_id)
        msg = gen.message
        before = len(msg.get("content") or ""), len(msg.get("reasoning") or "")
        while True:
            try:
                if plan.step_extra:
                    return await self._complete(model_id, history, gen.on_delta, extra=dict(plan.step_extra))
                return await self._complete(model_id, history, gen.on_delta)
            except ModelLost as exc:
                wrote = len(msg.get("content") or "") - before[0], len(msg.get("reasoning") or "") - before[1]
                if not await come_back(exc, any(wrote)):
                    raise
                gen.take_back(*wrote)

    def _come_back(self, gen: _Generation, model_id: str, long: bool = False) -> Callable[[ModelLost, bool], Awaitable[bool]]:
        """For one reply: ``come_back(error, wrote)`` waits until the model that went away is there
        again (``oracle.tools.loop.ComeBack``). False when the reply should end with the error: it
        happened too often or took too long, or the person unloaded the model."""
        losses, since, pause, back_at = 0, 0.0, AWAY_POLL[0], 0.0
        patience = LONG_AWAY_SECONDS if long else AWAY_SECONDS
        unloads = self._unloads() if self._unloads is not None else 0

        async def come_back(lost: ModelLost, wrote: bool) -> bool:
            nonlocal losses, since, pause, back_at
            now = time.monotonic()
            if long and losses and back_at and now - back_at >= LOSS_FORGOTTEN_SECONDS:
                losses = 0
            if wrote or not losses:  # (it had answered: a new loss, not the same one still going on)
                losses, since, pause = losses + 1, now, AWAY_POLL[0]
            if losses > MAX_LOSSES:
                return False
            log.info("The model went away during a reply in chat %s; waiting for it", gen.chat_id)
            gen.notice(MODEL_AWAY)
            gen.show()
            back = False
            try:
                while time.monotonic() - since < patience:
                    await asyncio.sleep(pause)
                    pause = min(pause * 1.5, AWAY_POLL[1])
                    if self._unloads is not None and self._unloads() != unloads:
                        break
                    try:
                        await self._ready(gen, model_id)
                    except ModelLost:  # (its machine isn't back yet)
                        continue
                    back, back_at = True, time.monotonic()
                    break
            finally:
                came_back = MODEL_LOADED_AGAIN if isinstance(lost, ModelBroken) else MODEL_CAME_BACK
                gen.notice(came_back if back else "", instead=MODEL_AWAY)
            return back

        return come_back

    async def _ready(self, gen: _Generation, model_id: str) -> None:
        """Wait until the model that writes this reply is loaded. Raises UserError when it can't be
        loaded, or when another one was chosen meanwhile."""
        if gen.fixed_model and self._council is not None:
            await self._council.hooks.ensure(gen.fixed_model)  # (held by this reply: it stays)
        elif gen.routed_from and self._bring_up is not None:  # (a free machine's model, not the chat's own)
            await self._bring_up(model_id)
        else:
            await self._ensure_loaded()
            if not gen.routed_from and self._model()[0] != model_id:
                raise UserError(MODEL_CHANGED)

    async def _run_tools(self, gen: _Generation, model_id: str, history: list[dict], plan: RunPlan,
                         upto: int) -> dict:
        """Write the reply with the tools of ``plan`` (``oracle.tools.loop.run_loop``)."""
        msg = gen.message
        earlier = gen.chat["messages"][:upto]
        epoch = self._epoch()
        first = True
        come_back = self._come_back(gen, model_id, plan.total_seconds > 0)

        async def before_step() -> bool:
            """Wait for the model if it is being loaded again; True when it was. Another model
            being current now ends the reply."""
            nonlocal epoch, first
            if first:  # (the model was waited for a moment ago, before the reply began)
                first = False
                return False
            waited = False

            def mark() -> None:
                nonlocal waited
                waited = True

            handle = asyncio.get_running_loop().call_soon(mark)  # runs only if we have to wait
            try:
                try:
                    await self._ready(gen, model_id)
                except ModelLost as exc:  # (its machine went away while a tool ran)
                    if not await come_back(exc, False):
                        raise
            finally:
                handle.cancel()
            now = self._epoch()
            reloaded = now != epoch if self._load_epoch is not None else waited
            epoch = now
            return reloaded

        def make_context(budget_chars: int, more_room: bool) -> ToolContext:
            return ToolContext(
                chat_id=gen.chat_id, message_id=msg["id"], run_id=gen.run_id, from_pc=gen.from_pc,
                model_id=model_id, n_ctx=plan.n_ctx, budget_chars=budget_chars, more_room=more_room,
                user_texts=[m["content"] for m in earlier
                            if m.get("role") == "user" and isinstance(m.get("content"), str)] + _waiting_words(gen.chat),
                reply_sources=copy.deepcopy(msg.get("sources") or []),
                earlier_sources=[copy.deepcopy(m["sources"]) for m in reversed(earlier)
                                 if m.get("role") == "assistant" and m.get("sources")],
                next_n=gen.next_n, update_step=lambda **_fields: None)

        return await run_loop(complete=self._complete, model_id=model_id, history=history, plan=plan, sink=gen,
                              make_context=make_context, before_step=before_step, come_back=come_back)

    def _epoch(self) -> int:
        if self._load_epoch is None:
            return 0
        try:
            return int(self._load_epoch())
        except Exception:  # noqa: BLE001 - then a reload is noticed only when it has to be waited for
            log.debug("load_epoch() failed", exc_info=True)
            return 0

    async def _finish(self, gen: _Generation, result: dict, error: str) -> None:
        if gen.delib is not None:
            gen.delib.finish(error)  # (turns still running end as stopped, as steps too)
            gen.message["council"] = gen.delib.record  # type: ignore[typeddict-unknown-key]
        gen.stop_council_timer()
        gen.stop_asking_timer()
        gen.finishing = True
        if gen.saver is not None:
            gen.saver.cancel()
        msg = gen.message
        outside = gen.outside or _has_outside_text(gen.chat)
        if not error:
            for key in ("content", "reasoning"):
                if not msg.get(key) and isinstance(result.get(key), str):
                    msg[key] = result[key]
            msg["stats"] = self._stats(gen, result)
            if outside and msg.get("content"):
                msg["content"] = texts.strip_call_markup(msg["content"])  # (markup alone is no answer)
            if not (msg.get("content") or "").strip():
                if result.get("problem") == "time-up":
                    error, retry = self._time_up(gen)
                    if retry:
                        msg["retryEffort"] = retry
                elif result.get("problem") == "call-unreadable":
                    error = CALL_UNREADABLE
                elif result.get("problem") == "cut-in-call":
                    error = CONTEXT_FULL_IN_STEP.format(model=msg.get("modelName") or "your model")
                elif not (msg.get("reasoning") or "").strip():
                    error = EMPTY_REPLY
                elif result.get("finishReason") == "length":
                    error, retry = self._thought_too_long(gen)
                    if retry:
                        msg["retryEffort"] = retry
                else:
                    error = NO_ANSWER_AFTER_THINKING
            elif result.get("finishReason") == "length":
                # The model ran out of room (its context is full) in the middle of the answer.
                # The text is still a normal reply; clients show a quiet note under it.
                msg["truncated"] = True
        msg.pop("pending", None)
        if not msg.get("reasoning"):
            msg.pop("reasoning", None)
        if error:
            msg["error"] = error
        try:
            self._note_speed(gen)
        except Exception:  # noqa: BLE001 - a figure must never keep a reply from ending
            log.debug("Noting the speed of a reply failed", exc_info=True)
        waiting = len(gen.chat.get("queue") or [])
        if error and gen.no_model and waiting and gen.chat_id not in self._sending_now:
            # The waiting messages would fail the same way: they go, with a line saying so.
            gen.chat.pop("queue", None)
            notices = msg.setdefault("notices", [])
            if len(notices) < MAX_NOTICES:
                notices.append(QUEUE_DROPPED_ONE if waiting == 1 else QUEUE_DROPPED.format(n=waiting))
        try:
            _seal_reply(gen.chat, msg, outside)
        except Exception:  # noqa: BLE001 - the reply must end whatever its text holds
            log.exception("Finishing the text of a reply in chat %s failed", gen.chat_id)
        gen.chat["updatedAt"] = now_iso()
        if self._sealer is not None and not self._store._is_deleted(gen.chat_id):
            sealing = asyncio.get_running_loop().create_task(self._seal_quietly(gen.chat, msg))
            try:
                await asyncio.shield(sealing)  # (a late Stop must not leave half of it done)
            except asyncio.CancelledError:
                log.debug("Stopped waiting for the sealer of chat %s", gen.chat_id)
        try:
            if not self._store._is_deleted(gen.chat_id):
                save = asyncio.get_running_loop().create_task(self._save_quietly(gen.chat))
                self._saves.add(save)
                save.add_done_callback(self._saves.discard)
                try:
                    # Saved before "done" goes out, so a reader that saw "done"
                    # finds the same reply on disk. Shielded: a second cancel
                    # must not abandon the save.
                    await asyncio.shield(save)
                except asyncio.CancelledError:
                    log.debug("Stopped waiting for the final save of chat %s", gen.chat_id)
        finally:
            if self._gens.get(gen.chat_id) is gen:
                del self._gens[gen.chat_id]
                self._store._set_generating(gen.chat_id, False)
            nxt = None
            if not error and gen.chat.get("queue"):
                # The oldest waiting message goes out now, before "done", so "done" can say so.
                # Shielded: a late Stop must not leave it half sent.
                sending = asyncio.get_running_loop().create_task(self._send_next(gen.chat_id))
                try:
                    nxt = await asyncio.shield(sending)
                except asyncio.CancelledError:
                    log.debug("Stopped waiting for the next message of chat %s", gen.chat_id)
                except Exception:  # noqa: BLE001
                    log.exception("Sending the next waiting message of chat %s failed", gen.chat_id)
            event: StreamEvent = {"type": "error" if error else "done", "messageId": msg["id"],
                                  "message": light_message(copy.deepcopy(msg))}
            if gen.chat.get("queue"):
                event["queue"] = chat_queue(gen.chat)
            if error:
                event["error"] = error
            if nxt:
                event["next"] = nxt
            for sub in list(gen.subscribers):
                sub.push_final(event)
            self._store._detach(gen.chat_id)
            if self._on_done is not None:
                try:
                    self._on_done(gen.chat_id, copy.deepcopy(msg), error)
                except Exception:  # noqa: BLE001 - a listener never breaks the end of a reply
                    log.exception("on_done failed for chat %s", gen.chat_id)

    @staticmethod
    def _stats(gen: _Generation, result: dict) -> dict:
        raw = result.get("stats")
        stats = dict(raw) if isinstance(raw, dict) else {}
        end = time.monotonic()
        if "durationMs" not in stats:
            stats["durationMs"] = max(0, int(round((end - gen.t_start) * 1000)))
        if gen.t_reasoning is not None and "thinkingMs" not in stats:
            stats["thinkingMs"] = max(0, int(round(((gen.t_content or end) - gen.t_reasoning) * 1000)))
        return stats

    async def _seal_quietly(self, chat: Chat, msg: Message) -> None:
        try:
            await self._sealer(chat, msg)  # type: ignore[misc]
        except Exception:  # noqa: BLE001 - the reply ends whatever the sealer does
            log.exception("Sealing a reply in chat %s failed", chat.get("id"))

    async def _save_quietly(self, chat: Chat) -> bool:
        try:
            await self._store._save_async(chat)
            return True
        except Exception:  # noqa: BLE001 - logged; the reply stays in memory and is saved next time
            log.exception("Couldn't save chat %s", chat.get("id"))
            return False

    async def _autosave(self, gen: _Generation) -> None:
        """Save the reply in progress every SAVE_INTERVAL seconds (less often when saving takes long: a
        reply that worked for hours is a large file)."""
        took = 0.0
        while not gen.finishing:
            await asyncio.sleep(max(SAVE_INTERVAL, min(30.0, 20 * took)))
            if gen.finishing or not gen.dirty:
                continue
            gen.dirty = False
            began = time.monotonic()
            try:
                await self._store._save_async(gen.chat)
                took = time.monotonic() - began
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.warning("Couldn't save the reply in progress in chat %s", gen.chat_id, exc_info=True)
                gen.dirty = True

    async def _idle_event(self, chat_id: str) -> StreamEvent:
        chat = await self._store.get_async(chat_id)
        event: StreamEvent = {"type": "idle"}
        if chat.get("queue"):
            event["queue"] = chat_queue(chat)
        if chat["messages"] and chat["messages"][-1].get("role") == "assistant":
            last = chat["messages"][-1]
            event["messageId"] = last["id"]
            event["message"] = light_message(last)
        return event

    async def _stream(self, chat_id: str) -> AsyncIterator[StreamEvent]:
        _require_id(chat_id)
        gen = self._gens.get(chat_id)
        if gen is None:
            event = await self._idle_event(chat_id)
            gen = self._gens.get(chat_id)
            if gen is None:  # (a reply may have started while the chat was being read)
                yield event
                return
        sub = _Subscriber(SUBSCRIBER_QUEUE_SIZE)
        gen.subscribers.add(sub)  # registered and snapshotted in the same step: nothing missed or doubled
        try:
            yield _snapshot(gen.message, gen.chat)
            carry: Any = None
            while True:
                if carry is not None:
                    item, carry = carry, None
                else:
                    item = await sub.queue.get()
                if item is _RESYNC:
                    sub.resync = False
                    yield _snapshot(gen.message, gen.chat)
                    continue
                kind = item.get("type")
                if kind == "delta":
                    # Merge deltas that piled up so a slow reader catches up in one write.
                    content, reasoning = [item.get("content", "")], [item.get("reasoning", "")]
                    while not sub.queue.empty():
                        nxt = sub.queue.get_nowait()
                        if nxt is not _RESYNC and nxt.get("type") == "delta":
                            content.append(nxt.get("content", ""))
                            reasoning.append(nxt.get("reasoning", ""))
                        else:
                            carry = nxt
                            break
                    yield {"type": "delta", "messageId": item["messageId"], "content": "".join(content),
                           "reasoning": "".join(reasoning)}
                    continue
                out = dict(item)
                if "message" in out:
                    out["message"] = copy.deepcopy(out["message"])
                yield out  # type: ignore[misc]
                if kind in ("done", "error"):
                    return
        finally:
            gen.subscribers.discard(sub)
