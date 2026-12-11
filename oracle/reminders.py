"""Reminders (Oracle 2.6): a sentence Oracle shows the person again at a time they chose.

A model sets one with its ``set_reminder`` tool (``oracle.tools.own``) when the person asks to
be reminded of something. When the time comes, Oracle writes the reminder into the chat it was
set in, shows it in every open window and as a Windows notification (``oracle.app``). A reminder
that came due while Oracle was closed is shown as soon as Oracle runs again, and says so.

This module is the list on disk and the reading of a time:

* ``ReminderStore`` keeps ``reminders.json``: the reminders that wait, and for a week the ones
  that were shown (so the person can look them up in Settings → Tools).
* ``parse_when`` turns what a model writes ("2026-12-24 09:00", "tomorrow 8am", "in 20 minutes")
  into a moment, in the PC's own time zone. It never guesses: a text it can't read is refused
  with a sentence that says which forms work.

Times are kept as seconds since 1970 (UTC), so a change of the PC's time zone or of summer
time moves no reminder.

Dependency rule: this module imports only the standard library, ``oracle.config`` and
``oracle.schema``.
"""

from __future__ import annotations

import contextlib
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from oracle.config import read_json, write_json_atomic
from oracle.schema import UserError

log = logging.getLogger(__name__)

__all__ = [
    "LATE_SECONDS", "MAX_MESSAGE_CHARS", "MAX_WAITING", "ReminderStore", "WhenError", "parse_when", "when_text",
]

MAX_WAITING = 100  # reminders that may wait at the same time
MAX_MESSAGE_CHARS = 300
MAX_AHEAD_DAYS = 366 * 2
KEEP_SHOWN_SECONDS = 7 * 86_400.0  # how long a reminder that was shown stays in the list
KEEP_SHOWN = 50
LATE_SECONDS = 300.0  # shown this much after its time: it says that it is late

MSG_FULL = f"There are already {MAX_WAITING} reminders waiting. The user can delete some in Settings → Tools."
MSG_NO_MESSAGE = "A reminder needs a message: what to remind the user about."
MSG_WHEN_FORMS = ('The time could not be read. "when" is read as YYYY-MM-DD HH:MM in the user\'s local time (24-hour '
                  'clock), for example 2026-12-24 09:00; "in_minutes" is a number of minutes from now.')
MSG_PAST = "That time has already passed. It is now {now}. A reminder needs a time in the future."
MSG_TOO_FAR = "That is more than two years away. Oracle keeps reminders for up to two years."
MSG_TWO_TIMES = '"when" and "in_minutes" say different times ({when} and {minutes}). One of them is enough.'

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")


class WhenError(Exception):
    """A time that can't be used; ``message`` is the sentence for the model."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def clock_text(moment: datetime) -> str:
    """"9:05 PM": the 12-hour clock, in English, whatever the PC's language is."""
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


def when_text(moment: datetime, now: datetime | None = None) -> str:
    """"today at 9:05 PM", "tomorrow at 8:00 AM" or "Thursday, 24 December 2026 at 9:00 AM"."""
    day = f"{_DAYS[moment.weekday()]}, {moment.day} {_MONTHS[moment.month - 1]} {moment.year}"
    if now is not None:
        delta = (moment.date() - now.date()).days
        if delta == 0:
            day = "today"
        elif delta == 1:
            day = "tomorrow"
    return f"{day} at {clock_text(moment)}"


_ISO_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ t,]+(?:at\s+)?(.+))?$")
_CLOCK_RE = re.compile(r"^(\d{1,2})(?:[:.h](\d{2}))?(?::\d{2}(?:\.\d+)?)?\s*(am|pm|a\.m\.|p\.m\.)?$")
_IN_RE = re.compile(r"^in\s+(\d{1,5}|an?|half an)\s*(minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|w)$")
_DAY_RE = re.compile(r"^(today|tonight|tomorrow)(?:[ ,]+(?:at\s+)?(.+))?$")
_UNIT_SECONDS = {"m": 60, "h": 3600, "d": 86_400, "w": 7 * 86_400}
DEFAULT_HOUR = 9  # a date without a time means nine in the morning


def _clock(text: str) -> tuple[int, int] | None:
    """(hour, minute) of "9", "9:30", "21:05", "9pm", "9:30 p.m.", "noon", "midnight"."""
    text = text.strip().lower()
    if text == "noon":
        return 12, 0
    if text == "midnight":
        return 0, 0
    match = _CLOCK_RE.match(text)
    if match is None:
        return None
    hour, minute, half = int(match.group(1)), int(match.group(2) or 0), (match.group(3) or "").replace(".", "")
    if minute > 59:
        return None
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    elif hour > 23:
        return None
    return hour, minute


def parse_when(when: Any, in_minutes: Any, now: datetime) -> datetime:
    """The moment a reminder is for, as a local time without a zone, from what the model sent.

    ``in_minutes`` is a whole number of minutes from now. ``when`` is ``2026-12-24 09:00``
    (also with ``T``, with seconds, or with am/pm), a date alone (nine in the morning), a time
    alone (today, or tomorrow when it has passed), ``today``/``tonight``/``tomorrow`` with a
    time, or ``in 20 minutes`` / ``in 2 hours`` / ``in 3 days``. A model may send both: an
    ``in_minutes`` below 1 beside a readable ``when`` is ignored (some models fill every field),
    and two that name different times are refused, because nobody can tell which one was meant.
    ``now`` is the PC's local time. Raises WhenError with the sentence for the model:
    unreadable, in the past, or more than two years ahead."""
    minutes = _whole(in_minutes)
    read = _read(" ".join(when.strip().lower().split()), now) if isinstance(when, str) and when.strip() else None
    if read is not None:
        read = read.replace(tzinfo=None)
    if minutes is not None and minutes < 1 and read is None:
        raise WhenError("in_minutes must be 1 or more.")
    counted: datetime | None = None
    if minutes is not None and minutes >= 1:
        if minutes > MAX_AHEAD_DAYS * 1440:
            raise WhenError(MSG_TOO_FAR)
        counted = _after(now, 60 * minutes)
    if counted is not None and read is not None and abs((counted - read).total_seconds()) > 120:
        raise WhenError(MSG_TWO_TIMES.format(when=read.strftime("%Y-%m-%d %H:%M"),
                                             minutes=counted.strftime("%Y-%m-%d %H:%M")))
    moment = counted if counted is not None else read
    if moment is None:
        raise WhenError(MSG_WHEN_FORMS)
    try:  # (on the real clock, as above; a year the PC's clock can't count is too far anyway)
        ahead = moment.timestamp() - now.timestamp()
    except (OverflowError, OSError, ValueError):
        ahead = (moment - now).total_seconds()
    if ahead <= -30:
        raise WhenError(MSG_PAST.format(now=now.strftime("%Y-%m-%d %H:%M")))
    if ahead > MAX_AHEAD_DAYS * 86_400:
        raise WhenError(MSG_TOO_FAR)
    return moment


def _after(now: datetime, seconds: float) -> datetime:
    """The local time this many seconds after ``now``, counted on the real clock. (Adding to
    the wall-clock time would be an hour off across a change to or from summer time: in the
    hour that is repeated, "in 20 minutes" would even land in the past.)"""
    try:
        return datetime.fromtimestamp(now.timestamp() + seconds).replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        raise WhenError(MSG_TOO_FAR) from None


def _whole(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and re.fullmatch(r"\s*\d{1,7}\s*", value):
        return int(value)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value if isinstance(value, int) else None


def _read(text: str, now: datetime) -> datetime | None:
    match = _IN_RE.match(text)
    if match is not None:
        amount, unit = match.group(1), match.group(2)
        seconds = _UNIT_SECONDS[unit[0]]
        count = 0.5 if amount == "half an" else 1 if amount in ("a", "an") else int(amount)
        if seconds >= 86_400:  # days and weeks keep the time of day
            try:
                return now + timedelta(seconds=seconds * count)
            except OverflowError:
                raise WhenError(MSG_TOO_FAR) from None
        return _after(now, seconds * count)
    match = _DAY_RE.match(text)
    if match is not None:
        word, rest = match.group(1), match.group(2)
        clock = _clock(rest) if rest else ((20, 0) if word == "tonight" else (DEFAULT_HOUR, 0))
        if clock is None:
            return None
        hour, minute = clock
        if word == "tonight" and rest and hour < 12 and not re.search(r"am|a\.m\.", rest):
            hour += 12  # "tonight at 9" is nine in the evening
        day = now.date() + timedelta(days=1 if word == "tomorrow" else 0)
        return datetime(day.year, day.month, day.day, hour, minute)
    match = _ISO_RE.match(text)
    if match is not None:
        clock = _clock(match.group(4)) if match.group(4) else (DEFAULT_HOUR, 0)
        if clock is not None:
            try:
                return datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)), clock[0], clock[1])
            except ValueError:
                return None
        try:  # (a full ISO time with a zone, as some models write it: turned into the PC's own time)
            parsed = datetime.fromisoformat(text.upper())
        except ValueError:
            return None
        return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo is not None else parsed
    clock = _clock(text.removeprefix("at ").strip())
    if clock is not None:
        moment = now.replace(hour=clock[0], minute=clock[1], second=0, microsecond=0)
        return moment if moment > now else moment + timedelta(days=1)
    return None


def _clean_message(text: Any) -> str:
    text = " ".join(str(text).split()) if isinstance(text, (str, int, float)) and not isinstance(text, bool) else ""
    return text[:MAX_MESSAGE_CHARS].rstrip()


def _new_id() -> str:
    return secrets.token_hex(6)


def _clean(raw: Any) -> dict | None:
    """One stored reminder with only the fields Oracle knows, or None when it can't be used."""
    if not isinstance(raw, dict):
        return None
    rid, message, at = raw.get("id"), _clean_message(raw.get("message")), raw.get("at")
    if not isinstance(rid, str) or not re.fullmatch(r"[0-9a-f]{12}", rid) or not message:
        return None
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 < at < 4e10:
        return None
    out: dict[str, Any] = {"id": rid, "message": message, "at": float(at),
                           "chatId": raw["chatId"] if isinstance(raw.get("chatId"), str) else "",
                           "chatTitle": _clean_message(raw.get("chatTitle"))[:120],
                           "createdAt": float(raw["createdAt"]) if _number(raw.get("createdAt")) else 0.0,
                           "state": "shown" if raw.get("state") == "shown" else "waiting"}
    if out["state"] == "shown":
        out["shownAt"] = float(raw["shownAt"]) if _number(raw.get("shownAt")) else float(at)
        out["posted"] = raw.get("posted") is True
        out["seen"] = raw.get("seen") is True
    return out


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class ReminderStore:
    """The reminders on disk (see the module's text). Safe to call from any thread.

    ``changed()`` is called after every change (from the thread that made it). Reading never
    waits for the disk: the list has a lock of its own, held only while the list is looked at
    or changed, and one change at a time writes the file. Every method that changes something
    writes the file, so call those from a worker thread, not from the event loop."""

    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time,
                 changed: Callable[[], None] | None = None) -> None:
        self._path = Path(path)
        self._clock = clock
        self._changed = changed
        self._lock = threading.RLock()  # the list (short)
        self._writing = threading.Lock()  # one change at a time (held while the file is written)
        self._items: list[dict] = []
        self.version = 1
        self._load()

    # -- the file --------------------------------------------------------------------------

    def _load(self) -> None:
        raw = read_json(self._path, None)
        items = raw.get("reminders") if isinstance(raw, dict) else None
        seen: set[str] = set()
        for entry in items if isinstance(items, list) else ():
            clean = _clean(entry)
            if clean is not None and clean["id"] not in seen:
                seen.add(clean["id"])
                self._items.append(clean)

    def _save(self) -> None:
        """Write the list as it is now (the caller holds ``_writing``, not ``_lock``)."""
        with self._lock:
            self.version += 1
            snapshot = [dict(r) for r in self._items]
        try:
            write_json_atomic(self._path, {"version": 1, "reminders": snapshot})
        except OSError as exc:
            log.warning("Saving the reminders failed: %s", exc.strerror or type(exc).__name__)
            raise UserError("Oracle couldn't save the reminder (is the disk full?).", 507) from exc

    def _tell(self) -> None:
        if self._changed is not None:
            try:
                self._changed()
            except Exception:  # noqa: BLE001 - the change itself is saved
                log.debug("telling about a changed reminder failed", exc_info=True)

    # -- reading ---------------------------------------------------------------------------

    def waiting(self) -> list[dict]:
        """The reminders that wait, the next one first (copies)."""
        with self._lock:
            return sorted((dict(r) for r in self._items if r["state"] == "waiting"), key=lambda r: (r["at"], r["id"]))

    def shown(self) -> list[dict]:
        """The reminders that were shown in the last week, the newest first (copies)."""
        with self._lock:
            return sorted((dict(r) for r in self._items if r["state"] == "shown"),
                          key=lambda r: (r.get("shownAt", 0.0), r["id"]), reverse=True)

    def unseen(self) -> list[dict]:
        """Shown reminders nobody has closed yet, the oldest first."""
        return [r for r in reversed(self.shown()) if not r.get("seen")]

    def unposted(self) -> list[dict]:
        """Shown reminders that are not in their chat yet (a reply was being written there)."""
        return [r for r in reversed(self.shown()) if not r.get("posted") and r.get("chatId")]

    def get(self, reminder_id: str) -> dict | None:
        with self._lock:
            return next((dict(r) for r in self._items if r["id"] == reminder_id), None)

    def next_at(self) -> float | None:
        """When the next waiting reminder is due (None: nothing waits)."""
        with self._lock:
            times = [r["at"] for r in self._items if r["state"] == "waiting"]
        return min(times) if times else None

    def due(self) -> list[dict]:
        """The waiting reminders whose time has come, the oldest first (copies)."""
        now = self._clock()
        return [r for r in self.waiting() if r["at"] <= now]

    # -- changing --------------------------------------------------------------------------

    def add(self, message: Any, at: float, *, chat_id: str = "", chat_title: str = "") -> dict:
        """A new reminder for the moment ``at`` (seconds since 1970). Raises UserError when the
        message is empty or too many reminders wait."""
        text = _clean_message(message)
        if not text:
            raise UserError(MSG_NO_MESSAGE)
        with self._writing:
            with self._lock:
                if sum(1 for r in self._items if r["state"] == "waiting") >= MAX_WAITING:
                    raise UserError(MSG_FULL, 409)
                item = {"id": _new_id(), "message": text, "at": float(at),
                        "chatId": chat_id if isinstance(chat_id, str) else "",
                        "chatTitle": _clean_message(chat_title)[:120], "createdAt": self._clock(), "state": "waiting"}
                self._items.append(item)
                out = dict(item)
            try:
                self._save()
            except UserError:
                with self._lock:
                    self._items.remove(item)
                raise
        self._tell()
        return out

    def cancel(self, reminder_id: str) -> dict | None:
        """Take a reminder off the list (one that waits, or one that was shown). Returns it, or
        None when there is none with this id."""
        with self._writing:
            with self._lock:
                item = next((r for r in self._items if r["id"] == reminder_id), None)
                if item is None:
                    return None
                self._items.remove(item)
                out = dict(item)
            try:
                self._save()
            except UserError:
                with self._lock:
                    self._items.append(item)
                raise
        self._tell()
        return out

    def mark_shown(self, reminder_id: str, *, posted: bool) -> dict | None:
        """The reminder's time came and it was shown. ``posted``: it is in its chat. None only
        when the reminder is gone (deleted this moment)."""
        return self._edit(reminder_id, lambda r: r.update(state="shown", shownAt=self._clock(), posted=bool(posted),
                                                          seen=bool(r.get("seen"))))

    def mark_posted(self, reminder_id: str) -> dict | None:
        return self._edit(reminder_id, lambda r: r.update(posted=True) if r["state"] == "shown" else None)

    def mark_seen(self, reminder_id: str) -> dict | None:
        """The person closed the reminder (in any window)."""
        return self._edit(reminder_id, lambda r: r.update(seen=True) if r["state"] == "shown" else None)

    def _edit(self, reminder_id: str, change: Callable[[dict], Any]) -> dict | None:
        """Change one reminder's marks. When the file can't be written (a full disk) the change
        still holds while Oracle runs and is written with the next change: a reminder is then
        shown once now, and once more after a restart, which is better than a reminder that is
        tried again several times a second."""
        with self._writing:
            with self._lock:
                item = next((r for r in self._items if r["id"] == reminder_id), None)
                if item is None:
                    return None
                before = dict(item)
                change(item)
                out = dict(item)
                if item == before:
                    return out
            with contextlib.suppress(UserError):
                self._save()
        self._tell()
        return out

    def tidy(self) -> int:
        """Drop shown reminders older than a week (and all but the newest KEEP_SHOWN). Returns how
        many went."""
        now = self._clock()
        with self._writing:
            with self._lock:
                shown = sorted((r for r in self._items if r["state"] == "shown"),
                               key=lambda r: r.get("shownAt", 0.0), reverse=True)
                drop = [r for i, r in enumerate(shown)
                        if i >= KEEP_SHOWN or now - r.get("shownAt", 0.0) > KEEP_SHOWN_SECONDS]
                if not drop:
                    return 0
                gone = {r["id"] for r in drop}
                old = self._items
                self._items = [r for r in old if r["id"] not in gone]
            try:
                self._save()
            except UserError:
                with self._lock:
                    self._items = old
                return 0
        self._tell()
        return len(drop)
