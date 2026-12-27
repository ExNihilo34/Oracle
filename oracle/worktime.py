"""How long the person asked Oracle to work (Oracle 3.12): "work on it for two hours", "keep going
until 6 PM", "work on this overnight".

``asked(text, now)`` reads it from the newest message. It only answers for a sentence that tells
Oracle to work that long: "write a timer that runs for two hours", "I worked on it for two hours" and
"can it run for two hours?" say nothing about Oracle's own work. When in doubt it is None: the reply
is then an ordinary one, which also goes on by itself as long as its steps get somewhere.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

__all__ = ["MAX_SECONDS", "MIN_SECONDS", "WorkTime", "asked", "clock_text", "span_text"]

MIN_SECONDS = 5 * 60.0  # less than this is no long job
MAX_SECONDS = 24 * 3600.0  # the most one reply is asked to work
MAX_TEXT = 6_000  # characters of a message that are read, at its beginning and at its end
OVERNIGHT = 7  # "overnight" ends at this hour


@dataclass(frozen=True)
class WorkTime:
    """``seconds``: how long. ``until``: the person named a time of day, so waiting for an answer
    counts too; else only the time Oracle really works counts."""

    seconds: float
    until: bool = False


_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
            "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
            "forty-five": 45, "fifty": 50, "sixty": 60, "ninety": 90}
_NUMBER = r"(?:\d+(?:[.,]\d+)?|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")"
_UNIT = r"(?:hours?|hrs?|h|minutes?|mins?)"
# What tells Oracle to work, at the beginning of a clause (or after "please", "and", "then", ...).
_ORDER = (r"(?:^|[.!?;:,\n]\s*|\b(?:please|and|then|now|just|to|should|oracle|so|also|must)\s+|\b(?:can|could|will|would)\s+you\s+"
          r"(?:please\s+)?)(?:please\s+)?(?:continuously\s+|autonomously\s+)?"
          r"(?:work|keep\s+(?:on\s+)?(?:going|working|at\s+it|improving|building|coding|testing|refining|developing|running)|"
          r"continue|go\s+on|carry\s+on|spend|take|run\s+(?:continuously|autonomously|unattended|by\s+yourself|on\s+your\s+own))\b")
_BETWEEN = r"(?P<between>[^.!?;\n]{0,160}?)"
_FOR = re.compile(
    _ORDER + _BETWEEN + r"(?:\bfor\s+|\bthe\s+next\s+|(?<=spend)\s+|(?<=take)\s+)(?:(?:at\s+least|about|around|up\s+to|another|the\s+next|"
    r"a\s+(?:full|whole|good|total\s+of)|roughly|a\s+maximum\s+of)\s+)*"
    r"(?:(?P<half>half\s+an\s+hour)|(?P<couple>a\s+couple\s+(?:of\s+)?hours)|"
    rf"(?P<n>{_NUMBER})(?P<andhalf>\s+and\s+a\s+half)?(?:\s*-\s*|\s*)(?P<unit>{_UNIT})\b"
    rf"(?:\s*(?:and\s+)?(?:(?P<plushalf>a\s+half)|(?P<m>{_NUMBER})\s*(?P<unit2>minutes?|mins?|m)\b))?)", re.IGNORECASE)
_UNTIL = re.compile(
    _ORDER + _BETWEEN + r"\b(?:until|till|til)\s+(?:about\s+|around\s+)?"
    r"(?:(?P<word>noon|midnight|(?:tomorrow\s+)?morning)|(?P<h>\d{1,2})(?::(?P<min>\d{2}))?\s*(?P<ap>[ap]\.?m\b\.?)?(?![\d:%]))",
    re.IGNORECASE)
_NIGHT = re.compile(_ORDER + _BETWEEN + r"\b(?:overnight|(?:all|through(?:out)?\s+the|the\s+whole)\s+night)\b", re.IGNORECASE)
# Between the order and the time: the time then belongs to the thing that is made, not to the work.
_ELSEWHERE = re.compile(
    r"\b(?:that|which|who|when|if|after|before|because|runs?|running|lasts?|lasting|waits?|waiting|sleeps?|timer|timeout|alarm|"
    r"remind\w*|expires?|plays?|stays?|keeps?|holds?|video|movie|trip|flight|recipe|cook\w*|bake|worked|taken|not|don.?t|never)\b",
    re.IGNORECASE)
_NOT_BEFORE = re.compile(r"\b(?:don.?t|do\s+not|never|not|can.?t|cannot|i|we|they|he|she|it|used|have|has|had|need|needs|going|want|"
                         r"wants|able|supposed)\s*$", re.IGNORECASE)
_QUOTED = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`|^[ \t]*>.*$|[“\"][^”\"\n]{0,400}[”\"]", re.DOTALL | re.MULTILINE)


def _number(text: str) -> float:
    word = text.lower()
    return float(_NUMBERS[word]) if word in _NUMBERS else float(word.replace(",", "."))


def _meant(match: re.Match[str], text: str) -> bool:
    if _ELSEWHERE.search(match.group("between")):
        return False
    # "I have to work for two hours", "it should run ...": somebody else's work.
    lead = text[max(0, match.start() - 40):match.start()]
    clause = re.split(r"[.!?;:\n]", lead)[-1]
    order = match.group(0).lstrip(" .!?;:,\n").lower()
    if order.startswith(("to ", "should ", "must ")):
        wants = re.search(r"\b(?:want|like|need|ask(?:ed)?|allow|expect|tell(?:ing)?)\s+(?:you|oracle)\s*$", clause, re.IGNORECASE)
        return bool(wants) if order.startswith("to ") else bool(re.search(r"\b(?:you|oracle)\s*$", clause, re.IGNORECASE))
    return not _NOT_BEFORE.search(clause)


def _seconds_until(match: re.Match[str], now: datetime) -> float:
    word = (match.group("word") or "").lower()
    half = (match.group("ap") or "").lower().replace(".", "")
    if word:
        hour, minute = {"noon": (12, 0), "midnight": (0, 0)}.get(word, (OVERNIGHT, 0))
        times = [(hour, minute)]
    else:
        hour, minute = int(match.group("h")), int(match.group("min") or 0)
        if hour > (12 if half else 23) or minute > 59 or (half and hour < 1):
            return 0.0
        if half:
            times = [(hour % 12 + (12 if half == "pm" else 0), minute)]
        elif hour > 12 or hour == 0:
            times = [(hour, minute)]
        else:  # ("until 6": the next time a clock shows it)
            times = [(hour % 12, minute), (hour % 12 + 12, minute)]
    found = []
    for hour, minute in times:
        at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        found.append((at if at > now else at + timedelta(days=1)) - now)
    return min(found).total_seconds()


def asked(text: object, now: datetime | None = None) -> WorkTime | None:
    """How long the newest message asks Oracle to work, or None."""
    if not isinstance(text, str) or not text.strip():
        return None
    if len(text) > 2 * MAX_TEXT:
        text = f"{text[:MAX_TEXT]}\n{text[-MAX_TEXT:]}"
    text = _QUOTED.sub(" ", text)
    now = now or datetime.now()
    for match in _FOR.finditer(text):
        if not _meant(match, text):
            continue
        if match.group("half"):
            seconds = 1800.0
        elif match.group("couple"):
            seconds = 7200.0
        else:
            hours = match.group("unit").lower().startswith("h")
            amount = _number(match.group("n")) + (0.5 if match.group("andhalf") or match.group("plushalf") else 0.0)
            seconds = amount * (3600.0 if hours else 60.0)
            if match.group("m") and hours:
                seconds += _number(match.group("m")) * 60.0
        if seconds >= MIN_SECONDS:
            return WorkTime(min(seconds, MAX_SECONDS))
    for match in _UNTIL.finditer(text):
        if _meant(match, text):
            seconds = _seconds_until(match, now)
            if seconds >= MIN_SECONDS:
                return WorkTime(min(seconds, MAX_SECONDS), until=True)
    for match in _NIGHT.finditer(text):
        if _meant(match, text):
            at = now.replace(hour=OVERNIGHT, minute=0, second=0, microsecond=0)
            seconds = ((at if at > now else at + timedelta(days=1)) - now).total_seconds()
            if seconds >= MIN_SECONDS:
                return WorkTime(min(seconds, MAX_SECONDS), until=True)
    return None


def span_text(seconds: float) -> str:
    """"2 hours", "1 hour 30 minutes", "45 minutes"."""
    minutes = max(1, int(seconds / 60 + 0.5))
    hours, rest = divmod(minutes, 60)
    parts = [f"{hours} hour{'' if hours == 1 else 's'}"] if hours else []
    if rest or not hours:
        parts.append(f"{rest} minute{'' if rest == 1 else 's'}")
    return " ".join(parts)


def clock_text(at: datetime) -> str:
    """"9:14 PM"."""
    return f"{at.hour % 12 or 12}:{at.minute:02d} {'PM' if at.hour >= 12 else 'AM'}"
