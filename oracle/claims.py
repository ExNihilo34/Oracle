"""Claims without the deed (Oracle 2.7.4).

A small model often writes that it did something ("I've set a reminder for 3 PM", "I searched
the web and found ...") without having called the tool for it. Nothing happened, and the
reply reads as if it had. This module reads a finished reply for such sentences:

* ``claims(text)``: the Claims a reply makes, each with the sentence that makes it.
* ``unmet(text, steps, ...)``: those among them that no step of the reply carried out.

What is done about one is decided by its kind:

* ``chase`` names a tool: the deed is harmless to do now and can be worked out from the reply
  (a reminder, a note in memory, a message to a thread, a thread). The tool loop asks the
  model once more with that call forced (``oracle.tools.Promise``).
* Every other claim, and a chased one that still was not carried out, gets ``notice``: a
  quiet line under the reply that says plainly that it did not happen. Changing or deleting
  files, cancelling a reminder and everything a reply only *looked up* (the web, files, a
  program's output) is never done afterwards: the first could do harm on a misreading, and
  the second cannot make an answer true that is already written.

Reading is cautious on purpose: only first-person and passive statements count, never an
offer, a question, a refusal or a look back ("as I searched earlier"), and a deed done in one
of the last replies is taken to be the one that is meant.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

# A sentence with one of these offers, asks, refuses or looks back: it is no claim.
NO_CLAIM_RE = re.compile(
    r"\b(?:can|could|would|should|shall|may|might|must|if|whether|unless|want|wish|prefer|please|"
    r"not|never|no|cannot|unable|without|instead|"
    r"earlier|previous|previously|already|before|ago|last\s+time|yesterday|"
    r"you\s+(?:can|could|may|need|should|must|will|would|have|start|press|open)|"
    r"report\s+from)\b|n['’]t\b", re.IGNORECASE)
SENTENCE_RE = re.compile(r"(?:[^.?!\n]|[.?!](?=[^\s.?!]))*[.?!]*")  # ("plan.md" does not end one)
MARKUP_RE = re.compile(r"[*_`#>]+")
_FENCE_RE = re.compile(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[ \t]*$|\Z)")
MAX_TEXT = 20_000

_I = r"\b(?:i|we|let\s+me|let\s+us|let['’]s)\b"
_GAP = r"[^.?!\n]"


@dataclass(frozen=True)
class Claim:
    """One kind of deed a reply can claim. ``tools``: a done step of any of them carries it
    out. ``needs``: a word the sentence must hold to be looked at. ``soft``: patterns that
    are only acted on with ``chase`` (too common in ordinary talk for a notice)."""

    key: str
    tools: tuple[str, ...]
    needs: tuple[str, ...]
    patterns: tuple[re.Pattern, ...]
    notice: str
    soft: tuple[re.Pattern, ...] = ()
    chase: str = ""
    nudge: str = ""


def _rx(*patterns: str) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(p, re.IGNORECASE) for p in patterns)


_NUDGE = ("Oracle: your reply says that {what}, but that did not happen, because {tool} was not called. Call "
          "{tool} now and do exactly what your reply says.")

REMINDER = Claim(
    key="reminder", tools=("set_reminder",), needs=("remind", "alarm"),
    patterns=_rx(
        _I + _GAP + r"{0,40}?\b(?:set(?:ting)?|schedul(?:e|ed|ing)|creat(?:e|ed|ing)|add(?:ed|ing)?)\b" + _GAP
        + r"{0,40}?\b(?:reminders?|alarms?)\b",
        _I + _GAP + r"{0,30}?(?:\bwill|['’]ll|\bam\s+going\s+to|['’]m\s+going\s+to)\s+remind\s+you\b",
        r"\b(?:reminders?|alarms?)\b" + _GAP + r"{0,40}?\b(?:is|are|has\s+been|have\s+been|was)\s+(?:now\s+)?"
        r"(?:set|scheduled|created|added)\b",
        r"^\W*(?:reminder|alarm)\s+(?:set|scheduled|created|added)\b"),
    notice="No reminder was set, although the reply says so. Ask again, or set it under Reminders.",
    chase="set_reminder", nudge=_NUDGE.format(what="a reminder is set", tool="set_reminder"))

REMINDER_CANCEL = Claim(
    key="reminder-cancel", tools=("cancel_reminder",), needs=("remind", "alarm"),
    patterns=_rx(
        _I + _GAP + r"{0,40}?\b(?:cancel(?:l?ed|l?ing)?|remov(?:e|ed|ing)|delet(?:e|ed|ing))\b" + _GAP
        + r"{0,40}?\b(?:reminders?|alarms?)\b",
        r"\b(?:reminders?|alarms?)\b" + _GAP + r"{0,40}?\b(?:is|are|has\s+been|have\s+been|was)\s+(?:now\s+)?"
        r"(?:cancell?ed|removed|deleted)\b"),
    notice="No reminder was cancelled, although the reply says so. Ask again, or cancel it under Reminders.")

MEMORY = Claim(
    key="memory", tools=("remember",), needs=("memory", "remember"),
    patterns=_rx(
        _I + _GAP + r"{0,30}?\b(?:sav(?:e|ed|ing)|stor(?:e|ed|ing)|add(?:ed|ing)?|not(?:e|ed|ing)|record(?:ed|ing)?|"
        r"written|wrote|put|kept|commit(?:ted|ting)?)\b" + _GAP + r"{0,60}?\b(?:to|in|into)\s+"
        r"(?:(?:my|the|your|our|oracle['’]s|long-term|project|project['’]s)\s+){0,3}memory\b",
        r"\b(?:saved|stored|added|noted|recorded)\s+(?:to|in)\s+(?:(?:my|the|project|project['’]s)\s+){0,2}memory\b"),
    soft=_rx(_I + _GAP + r"{0,20}?(?:\bwill|['’]ll|\bhave|['’]ve)\s+(?:now\s+)?(?:remember(?:ed)?|"
             r"made\s+a\s+note|noted)\b"),
    notice="Nothing was saved to memory, although the reply says so. Ask again, or add it under Settings → Memory.",
    chase="remember", nudge=_NUDGE.format(what="something is saved to memory", tool="remember"))

THREAD_MESSAGE = Claim(
    key="thread-message", tools=("message_thread",), needs=("thread",),
    patterns=_rx(
        _I + _GAP + r"{0,30}?\b(?:told|messaged|notified|informed|instructed|sent|passed|forwarded|relayed|"
        r"telling|messaging|notifying|informing|sending|passing|forwarding|relaying)\b" + _GAP
        + r"{0,60}?\bthreads?\b"),
    notice="No message was sent to a thread, although the reply says so. Ask again, or write in the thread yourself.",
    chase="message_thread", nudge=_NUDGE.format(what="a message went to a thread", tool="message_thread"))

_FILE = (r"(?:\b(?:files?|folders?|director(?:y|ies))\b|\b[\w-]+\.(?:py|txt|md|json|js|ts|html?|css|csv|ya?ml|toml|"
         r"ini|cfg|xml|docx?|xlsx?|pdf|sh|bat|ps1|c|cpp|h|java|kt|swift|rs|go|log)\b)")
FILE_CHANGE = Claim(
    key="file-change", tools=("write_file", "edit_file", "move_file", "delete_file", "run_command", "run_python"), needs=(),
    patterns=_rx(
        _I + _GAP + r"{0,30}?\b(?:saved|written|wrote|created|updated|edited|modified|changed|overwritten|"
        r"renamed|moved|deleted|removed|fixed|patched)\b" + _GAP + r"{0,60}?" + _FILE,
        _FILE + _GAP + r"{0,40}?\b(?:has|have)\s+(?:now\s+)?been\s+(?:saved|written|created|updated|edited|"
        r"modified|changed|overwritten|renamed|moved|deleted|removed)\b"),
    notice="No file was written, changed, moved or deleted, although the reply says so. Ask again.")

FILE_LOOK = Claim(
    key="file-look", tools=("list_folder", "find_in_folder", "open_file", "search_files", "read_file",
                            "write_file", "edit_file", "move_file", "delete_file", "run_command", "run_python"),
    needs=(),
    patterns=_rx(
        _I + _GAP + r"{0,30}?\b(?:opened|read|looked\s+(?:at|in|into|through)|checked|scanned|listed|"
        r"went\s+through|searched|inspected|examined|reviewed)\b" + _GAP + r"{0,50}?" + _FILE),
    notice="No file or folder was opened for this reply, although it says so. What it says about them is a guess.")

WEB = Claim(
    key="web", tools=("web_search", "read_page"), needs=("search", "web", "online", "internet", "googl", "brows"),
    patterns=_rx(
        _I + _GAP + r"{0,30}?\b(?:searched|looked|googled|browsed|checked|did\s+a\s+(?:quick\s+)?(?:web\s+)?search|"
        r"ran\s+a\s+(?:quick\s+)?(?:web\s+)?search|performed\s+a\s+(?:web\s+)?search)\b" + _GAP
        + r"{0,40}?\b(?:the\s+)?(?:web|internet|online|google|bing|duckduckgo)\b",
        _I + _GAP + r"{0,20}?\b(?:did|ran|performed|made|conducted)\s+a\s+(?:quick\s+|brief\s+)?(?:web\s+|online\s+)?"
        r"search\b",
        r"\b(?:(?:my|a\s+quick|a\s+brief)\s+(?:web\s+|online\s+|internet\s+)?|"
        r"(?:the|a)\s+(?:web|online|internet)\s+)search(?:\s+results?)?\s+"
        r"(?:shows?|showed|found|finds|reveals?|revealed|turned\s+up|returned|returns|confirms?|confirmed|"
        r"indicates?)\b",
        r"\b(?:according\s+to|based\s+on|from)\s+(?:my\s+(?:web\s+|online\s+)?|the\s+(?:web|online)\s+)"
        r"search(?:\s+results?)?\b"),
    notice=("No web search was made for this reply, although it says so. What it says comes from the model itself "
            "and may be out of date."))

PROGRAM = Claim(
    key="program", tools=("run_python", "run_command"), needs=("ran", "run", "execut", "tested"),
    patterns=_rx(
        _I + _GAP + r"{0,30}?\b(?:ran|run|executed|tested)\b" + _GAP + r"{0,30}?\b(?:code|script|program|python|"
        r"snippet|function|tests|calculation)\b",
        r"\bi\s+(?:ran|executed)\s+(?:it|this|that)\b",
        r"\bwhen\s+i\s+(?:ran|executed)\b"),
    notice="No program was run for this reply, although it says so. The result it gives is the model's own guess.")

SERVER = Claim(
    key="server", tools=("run_command", "running_programs", "run_python"), needs=("server", "launch", "app", "service"),
    patterns=_rx(
        _I + _GAP + r"{0,20}?\b(?:started|launched|restarted|deployed|stopped)\b" + _GAP
        + r"{0,40}?\b(?:server|service|app|application)\b",
        r"\b(?:the|your)\s+(?:\w+\s+){0,2}(?:server|service)\s+is\s+(?:now\s+)?(?:up\s+and\s+)?running\b"),
    notice="Nothing was started or stopped for this reply, although it says so.")

BACKUP = Claim(
    key="backup", tools=("run_command", "run_python", "write_file", "move_file", "save_to_drive"), needs=("backup", "back"),
    patterns=_rx(
        _I + _GAP + r"{0,20}?\b(?:created|made|saved|zipped)\b" + _GAP + r"{0,40}?\bbackups?\b",
        _I + _GAP + r"{0,20}?\bbacked\s+up\b"),
    notice="No backup was made for this reply, although it says so.")

SCREEN = Claim(
    key="screen", tools=("computer",), needs=("click", "typed", "pressed", "scrolled", "screenshot", "mouse"),
    patterns=_rx(
        _I + _GAP + r"{0,20}?\b(?:clicked|double-clicked|right-clicked|typed|pressed|scrolled|"
        r"took\s+a\s+screenshot|moved\s+the\s+mouse)\b"),
    notice="Nothing was done on your screen for this reply, although it says so.")

ARTIFACT = Claim(
    key="artifact", tools=(), needs=("artifact",),
    patterns=_rx(
        _I + _GAP + r"{0,30}?\b(?:created|made|written|wrote|generated|built|updated|prepared|produced|"
        r"creating|making|writing|generating|building|updating|preparing|producing)\b" + _GAP + r"{0,50}?\bartifacts?\b",
        r"\bartifacts?\b" + _GAP + r"{0,40}?\b(?:has|have)\s+(?:now\s+)?been\s+(?:created|made|written|generated|"
        r"built|updated|prepared)\b"),
    notice="No artifact was made, although the reply says so. Ask again.")

ALL = (REMINDER, REMINDER_CANCEL, MEMORY, THREAD_MESSAGE, FILE_CHANGE, FILE_LOOK, WEB, PROGRAM, SERVER, BACKUP,
       SCREEN, ARTIFACT)
BY_KEY = {claim.key: claim for claim in ALL}

# One sentence for the system message of a reply with tools.
HONESTY = ("Only say that you did something (searched, read a file, ran a program or a command, started a server, saved "
           "or changed a file, set a reminder, saved to memory) when you called the tool for it in this reply. When you can't do it, say so.")


def sentences(text: Any) -> list[str]:
    """The sentences of a reply that can hold a claim: prose only (no code blocks), without
    Markdown marks, and none that offers, asks, refuses or looks back."""
    if not isinstance(text, str) or not text.strip():
        return []
    prose = MARKUP_RE.sub("", _FENCE_RE.sub("\n", text[:MAX_TEXT]))
    out = []
    for match in SENTENCE_RE.finditer(prose):
        sentence = match.group(0).strip()
        if len(sentence) < 6 or sentence.endswith("?") or NO_CLAIM_RE.search(sentence):
            continue
        out.append(sentence)
    return out


def says(claim: Claim, text: Any, *, soft: bool = False) -> str:
    """The first sentence of ``text`` that makes ``claim`` ("" when none does). ``soft``: the
    claim's soft patterns count too."""
    patterns = claim.patterns + (claim.soft if soft else ())
    for sentence in sentences(text):
        low = sentence.lower()
        if claim.needs and not any(word in low for word in claim.needs):
            continue
        if any(rx.search(sentence) for rx in patterns):
            return sentence
    return ""


def done_tools(steps: Any) -> set[str]:
    """The tools that a reply's steps carried out."""
    return {s["tool"] for s in steps or () if isinstance(s, dict) and isinstance(s.get("tool"), str)
            and s.get("status") == "done"}


def recent_tools(messages: Sequence[Any], replies: int = 2) -> set[str]:
    """The tools carried out in the last ``replies`` finished replies of a chat: a reply that
    speaks of such a deed means that one."""
    out: set[str] = set()
    seen = 0
    for message in reversed(list(messages or ())):
        if not isinstance(message, dict) or message.get("role") != "assistant" or message.get("pending"):
            continue
        out |= done_tools(message.get("steps"))
        seen += 1
        if seen >= replies:
            break
    return out


def unmet(text: Any, steps: Any, *, watch: Collection[str], recent: Collection[str] = (),
          has_artifact: bool = False) -> list[Claim]:
    """The claims of a finished reply that nothing carried out. ``watch``: the keys of the
    claims that are looked for in this chat. ``recent``: tools carried out in the last
    replies. ``has_artifact``: the reply holds an artifact."""
    done = done_tools(steps) | set(recent)
    out = []
    for claim in ALL:
        if claim.key not in watch or (claim.tools and done.intersection(claim.tools)):
            continue
        if claim is ARTIFACT and has_artifact:
            continue
        if says(claim, text):
            out.append(claim)
    if BACKUP in out and FILE_CHANGE in out and says(BACKUP, text) == says(FILE_CHANGE, text):
        out.remove(FILE_CHANGE)  # (one sentence, one notice)
    return out
