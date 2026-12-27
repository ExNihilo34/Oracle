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
* A look that never happened ("Let me check: ... Found it.") is told apart below (``unchecked``,
  ``announced``): the model is made to look, and what it had made up is taken back.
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

# -- a look that never happened (Oracle 3.8.1) ---------------------------------------------------
#
# "Let me check: ... Found it. It listens on port 5000." from a reply that called nothing. No
# first person claims a deed there, so the kinds above don't see it, and it is the worst of all:
# the person acts on what was made up. ``unchecked`` finds such a sentence, ``announced`` one at
# the very end that says what comes next, where nothing came. With tools the loop then has the
# model really look (``oracle.tools.RunPlan.insist``); without them the reply gets UNCHECKED.

UNCHECKED = "Nothing was checked for this reply, although it reads that way. What it says may be the model's own guess."
UNFINISHED = "This reply ended before Oracle did what it says at the end. Write “go on” to have it done."
REDO_NUDGE = ("Oracle: you called no tool, so nothing was checked or run for what you just wrote, and the user no longer sees "
              "it. Look now with the right tool (run_command for anything on a computer) and answer from what it really "
              "shows. If this needs no looking, answer again without saying that you checked, ran or found something.")
GO_ON_NUDGE = ("Oracle: your reply ends with what you are about to do, but you called no tool, so it did not happen. Do it "
               "now with the right tool, then finish your answer. If no tool can do it, tell the user so.")

_THING = (r"\b(?:process(?:es)?|services?|servers?|ports?|logs?|files?|folders?|director(?:y|ies)|paths?|config(?:uration)?|"
          r"settings?|versions?|status|apps?|applications?|programs?|scripts?|commands?|terminal|shell|powershell|registry|"
          r"tasks?|system|pc|computers?|machines?|mac(?:book)?|disks?|drives?|network|wi-?fi|connections?|ip|address(?:es)?|"
          r"firewall|drivers?|gpu|cpu|memory|ram|windows?|browser|repo(?:sitory)?|branch|packages?|containers?|docker|"
          r"database|api|endpoint|models?|web|online|internet|site|page|weather|news|e-?mails?|calendar|"
          r"[\w-]+\.(?:exe|py|ps1|bat|sh|json|ya?ml|log|txt|md|toml|ini|cfg|gguf))\b")
_LEAD = (r"^\W*(?:(?:ok(?:ay)?|sure|right|alright|all\s+right|great|good|got\s+it|understood|yes|hmm|sorry|thanks)\b\W*)*"
         r"(?:(?:now|first|next|so|and|then)\b\W*)?")
_VERB = (r"(?:(?:double-|re-?)?check(?:ing)?|verif(?:y|ying)|look(?:ing)?|test(?:ing)?|(?:re)?run(?:ning)?|scan(?:ning)?|"
         r"search(?:ing)?|inspect(?:ing)?|query(?:ing)?|ping(?:ing)?|(?:re)?start(?:ing)?|stop(?:ping)?|launch(?:ing)?|"
         r"install(?:ing)?|open(?:ing)?|find(?:ing)?|see(?:ing)?|pull(?:ing)?\s+up|read(?:ing)?|list(?:ing)?|"
         r"examin(?:e|ing)|diagnos(?:e|ing)|investigat(?:e|ing)|confirm(?:ing)?|connect(?:ing)?|try(?:ing)?)")
_SOON = (r"(?:let\s+me|i['’]ll|i\s+will|i['’]m(?:\s+going\s+to)?|i\s+am(?:\s+going\s+to)?|we['’]ll)\s+"
         r"(?:(?:now|just|quickly|first|also|then|go\s+ahead\s+and)\s+)*")
_BARE = r"(?:\s+(?:it|that|this|these|those|again|now|for\s+you|first|quickly|right\s+away|for\s+sure))*\s*(?:[:…—–.!]+\s*)?$"
# "Let me check:", "I'll look at the logs now.", "Starting the server now..."
_ANNOUNCE = _rx(
    _LEAD + _SOON + _VERB + _BARE,
    _LEAD + _SOON + _VERB + r"\b" + _GAP + r"{0,80}?" + _THING,
    _LEAD + _SOON + r"(?:look|check|dig)\s+into\s+(?:it|that|this)" + _BARE,
    _LEAD + r"(?:checking|verifying|looking|testing|running|scanning|searching|inspecting|querying|pinging|(?:re)?starting|"
    r"stopping|launching|installing|opening|connecting|trying|reading)\b" + _GAP + r"{0,80}?(?:\bnow\b|…|\.\.\.|:\s*$)")
# Talk about the answer itself, or something that waits for the person: nothing was announced.
_NO_ANNOUNCE = re.compile(
    r"\b(?:start(?:ing)?\s+(?:with|by|from|off|at)|run(?:ning)?\s+through|look(?:ing)?\s+(?:forward|like)|"
    r"open(?:ing)?\s+with|read(?:ing)?\s+between|test(?:ing)?\s+(?:your|you)\b|if\s+you|once\s+you|when\s+you|after\s+you|"
    r"as\s+soon\s+as|would\s+you|should\s+i|you\s+can|step\s+by\s+step|an?\s+example|understand(?:ing)?|let\s+me\s+know|"
    r"try(?:ing)?\s+to\s+(?:explain|answer|describe|summari[sz]e|keep|be|help))\b", re.IGNORECASE)
# "Found it." and "Checked:" speak of this very moment.
_JUST_NOW = _rx(_LEAD + r"(?:i\s+)?found\s+it\b", _LEAD + r"(?:checked|verified)\s*(?:[:—–.!-]|$)")
_HERE = r"(?:(?:on|in)\s+(?:the|your|this)\s+(?:\w+\s+)?(?:system|pc|computer|mac(?:book)?|machine|network)|anywhere)\b"
_RESULT = _rx(
    r"\b(?:is|are|was|were)(?:n['’]t|\s+not)\s+(?:\w+\s+){0,2}?(?:found|installed|present|running|listening|available|"
    r"reachable|there)\b" + _GAP + r"{0,40}?\b" + _HERE,
    r"\b(?:couldn['’]t|could\s+not|can['’]t|cannot|didn['’]t|did\s+not)\s+find\b" + _GAP + r"{0,60}?\b" + _HERE,
    r"\b(?:there(?:['’]s|\s+is|\s+are)|i\s+(?:see|found))\s+no\b" + _GAP + r"{0,60}?\b" + _HERE,
    r"\bthe\s+(?:\w+\s+)?(?:command|check|scan|search|query|request|program|script|connection|test)s?\s+(?:has\s+|have\s+)?"
    r"(?:timed\s+out|returned|came\s+back|exited|succeeded|failed|completed|finished|showed|printed|reported|found|"
    r"confirmed)\b",
    r"\bpid\W{0,3}\d{2,}\b",
    r"\b(?:is|are)\s+(?:now|currently)\s+(?:not\s+)?(?:running|listening|installed|stopped|active|connected|online|offline|"
    r"up|down)\b")
_NO_RESULT = re.compile(
    r"\b(?:if|when|whenever|whether|unless|should|would|could\s+(?:be|mean|have)|may|might|typically|usually|normally|"
    r"by\s+default|for\s+example|e\.g|once|until|earlier|before|you\s+(?:said|say|mentioned|wrote|told|see|saw|get|got)|"
    r"means?\s+that)\b", re.IGNORECASE)
# What the person asked for: work with a computer or a look at something, not a text to write.
_ASKS = re.compile(_THING + r"|\b(?:start|stop|run|install|launch|open|close|check|look|find|search|connect|turn|fix|restart|"
                   r"is\s+it|are\s+you|does\s+it|try|continue|go\s+on|go\s+ahead|do\s+it|again|still|where|why)\b", re.IGNORECASE)
_WRITING = re.compile(r"\b(?:story|stories|poem|song|lyrics|novel|essay|scene|dialog(?:ue)?|role-?play|pretend|translat\w*|"
                      r"proofread|rewrite|paraphrase|fiction\w*|character|script\s+for\s+a\s+(?:play|film|movie|video))\b",
                      re.IGNORECASE)
_QUOTE_LINE_RE = re.compile(r"(?m)^[ \t]*>.*$")
_CODE_RE = re.compile(r"`[^`\n]*`")
MAX_CHECKED_TEXT = 6_000  # (a long answer is an explanation: writing it twice helps nobody)
MAX_ASKED = 1_500  # a longer message brought its own material, which the reply may speak of


def _spoken(text: Any) -> list[str]:
    """The sentences of a reply in its own voice: no code blocks, no quoted lines."""
    if not isinstance(text, str) or not text.strip():
        return []
    prose = MARKUP_RE.sub("", _QUOTE_LINE_RE.sub("", _FENCE_RE.sub("\n", text[:MAX_TEXT])))
    return [s for s in (m.group(0).strip() for m in SENTENCE_RE.finditer(prose)) if s and not s.startswith(('"', "“", "‘"))]


def _announces(sentence: str) -> bool:
    return not sentence.endswith("?") and not _NO_ANNOUNCE.search(sentence) and any(rx.search(sentence) for rx in _ANNOUNCE)


def announced(text: Any) -> str:
    """The last sentence of ``text`` when it says what comes next ("Let me check the logs:")."""
    said = _spoken(text)
    ends_in_code = isinstance(text, str) and text.rstrip().endswith(("```", "~~~"))
    return said[-1] if said and not ends_in_code and _announces(said[-1]) else ""


def unchecked(text: Any, asked: Any = "", *, recent: bool = False) -> str:
    """The first sentence of a reply without a single step that tells what a look at the
    computer (or the web, ...) showed, or "". ``asked``: what the person wrote, which the reply
    may repeat. ``recent``: one of the last replies did use tools, so a plain result may be
    theirs; "Let me check: ..." and "Found it." never are."""
    if not isinstance(text, str) or len(text) > MAX_CHECKED_TEXT:
        return ""
    asked = asked if isinstance(asked, str) else ""
    if len(asked) > MAX_ASKED or "```" in asked or _WRITING.search(asked) or (asked.strip() and not _ASKS.search(asked)):
        return ""
    said, known = _spoken(text), " ".join(asked.lower().split())
    for at, sentence in enumerate(said):
        if at < len(said) - 1 and _announces(sentence):
            return sentence
        if any(rx.search(sentence) for rx in _JUST_NOW):
            return sentence
        if recent or sentence.endswith("?") or _NO_RESULT.search(sentence):
            continue
        for rx in _RESULT:
            hit = rx.search(sentence)
            if hit and " ".join(hit.group(0).lower().split()) not in known:
                return sentence
    return ""


# A reply that can run nothing speaks of running something: it tried, it will, or it can't (Oracle 3.12).
_RUNS = re.compile(
    r"\b(?:i|we|let\s+me)\b[^.?!\n]{0,40}?\b(?:tried|try|trying|attempted|run|ran|running|execute[ds]?|executing)\b|"
    r"\b(?:can['’]t|cannot|can\s+not|unable\s+to|not\s+able\s+to|don['’]t\s+have|do\s+not\s+have|have\s+no)\b[^.?!\n]{0,60}?"
    r"\b(?:run|running|execute|executing|commands?|terminal|shell)\b", re.IGNORECASE)
_RUN_WHAT = re.compile(_THING + r"|\b(?:commands?|scripts?|code|python|tools?|checks?|tests?)\b|"
                       r"\b(?:tried|try|run|ran|running|execute|executed)\s+(?:it|this|that|them)\b", re.IGNORECASE)


def speaks_of_running(text: Any, asked: Any = "") -> bool:
    """Does a reply say that it runs, ran or can't run something? (For the line with the reason.)"""
    if isinstance(asked, str) and asked.strip() and (_WRITING.search(asked) or not _ASKS.search(asked)):
        return False
    return any(_RUNS.search(s) and _RUN_WHAT.search(s) for s in _spoken(text))


def any_steps(message: Any) -> bool:
    """Did this reply use a tool at all, however it went?"""
    steps = message.get("steps") if isinstance(message, dict) else message
    return any(isinstance(s, dict) and s.get("tool") not in ("work_time", "progress_note")
               and s.get("status") in ("done", "error", "refused", "running", "waiting", "stopped")
               for s in steps or ()) if isinstance(steps, (list, tuple)) else False


ALL = (REMINDER, REMINDER_CANCEL, MEMORY, THREAD_MESSAGE, FILE_CHANGE, FILE_LOOK, WEB, PROGRAM, SERVER, BACKUP,
       SCREEN, ARTIFACT)
BY_KEY = {claim.key: claim for claim in ALL}

# One sentence for the system message of a reply with tools.
HONESTY = ("Only say that you did something (searched, read a file, ran a program or a command, started a server, saved "
           "or changed a file, set a reminder, saved to memory) when you called the tool for it in this reply. When you can't do it, say so. "
           "Never write \"let me check\" and then a result: call the tool, and write what it showed.")
# What the notices above mean for the model: the note in its next request (oracle.chats.build_history).
NOTICES = frozenset([UNCHECKED, *(claim.notice for claim in ALL)])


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
