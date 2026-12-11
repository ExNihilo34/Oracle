"""Reminders (Oracle 2.6): reading a time, and the list on disk (oracle.reminders)."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import pytest

from oracle import reminders
from oracle.reminders import ReminderStore, WhenError, parse_when, when_text
from oracle.schema import UserError

NOW = datetime(2026, 12, 10, 21, 23)  # a Thursday evening


@pytest.mark.parametrize(("when", "minutes", "want"), [
    ("2026-12-24 09:00", None, datetime(2026, 12, 24, 9, 0)),
    ("2026-12-24T09:00:00", None, datetime(2026, 12, 24, 9, 0)),
    ("2026-12-24 9:30 pm", None, datetime(2026, 12, 24, 21, 30)),
    ("2026-12-24", None, datetime(2026, 12, 24, 9, 0)),
    ("23:00", None, datetime(2026, 12, 10, 23, 0)),
    ("9pm", None, datetime(2026, 12, 11, 21, 0)),  # (nine this evening has passed: tomorrow)
    ("at 10pm", None, datetime(2026, 12, 10, 22, 0)),
    ("noon", None, datetime(2026, 12, 11, 12, 0)),
    ("Tomorrow 8am", None, datetime(2026, 12, 11, 8, 0)),
    ("tomorrow", None, datetime(2026, 12, 11, 9, 0)),
    ("tonight at 11", None, datetime(2026, 12, 10, 23, 0)),
    ("today at 22:00", None, datetime(2026, 12, 10, 22, 0)),
    ("in 20 minutes", None, datetime(2026, 12, 10, 21, 43)),
    ("in an hour", None, datetime(2026, 12, 10, 22, 23)),
    ("in half an hour", None, datetime(2026, 12, 10, 21, 53)),
    ("in 2 days", None, datetime(2026, 12, 12, 21, 23)),
    ("", 45, datetime(2026, 12, 10, 22, 8)),
    ("2026-12-10 21:53", "30", datetime(2026, 12, 10, 21, 53)),  # (both given and they agree)
    ("2026-12-24 09:00", 0, datetime(2026, 12, 24, 9, 0)),  # (a model that fills every field: 0 is no answer)
    (None, 90.0, datetime(2026, 12, 10, 22, 53)),
])
def test_times_a_model_writes_are_read(when, minutes, want) -> None:
    assert parse_when(when, minutes, NOW) == want


@pytest.mark.parametrize(("when", "minutes", "words"), [
    ("yesterday", None, "YYYY-MM-DD HH:MM"),
    ("soon", None, "YYYY-MM-DD HH:MM"),
    ("", None, "YYYY-MM-DD HH:MM"),
    (None, True, "YYYY-MM-DD HH:MM"),
    ("2026-13-40 09:00", None, "YYYY-MM-DD HH:MM"),
    ("2026-12-24 25:00", None, "YYYY-MM-DD HH:MM"),
    ("2026-12-01 09:00", None, "already passed. It is now 2026-12-10 21:23"),
    ("2030-01-01 09:00", None, "more than two years"),
    ("", 0, "1 or more"),
    ("soon", -5, "1 or more"),
    ("2030-01-01 09:00", "30", "say different times (2030-01-01 09:00 and 2026-12-10 21:53)"),
    (None, 10**13, "more than two years"),
    (None, 2 * 366 * 1440 + 1, "more than two years"),
    ("in 99999 weeks", None, "more than two years"),
])
def test_a_time_that_cant_be_used_is_refused_in_words_the_model_can_act_on(when, minutes, words) -> None:
    with pytest.raises(WhenError) as caught:
        parse_when(when, minutes, NOW)
    assert words in caught.value.message


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="the time zone can't be set for one test on Windows")
def test_minutes_are_counted_on_the_real_clock_across_a_clock_change(monkeypatch) -> None:
    """In the hour that is repeated when summer time ends, wall-clock arithmetic put "in 20
    minutes" 40 minutes into the past (the reminder fired at once)."""
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    try:
        first_pass = datetime(2026, 10, 25, 2, 50)  # 02:50 summer time; at 03:00 the clock goes back to 02:00
        assert parse_when(None, 20, first_pass) == datetime(2026, 10, 25, 2, 10)
        assert parse_when(None, 20, first_pass).fold == 1  # (the second 02:10: twenty real minutes later)
        assert parse_when("in 20 minutes", None, first_pass).timestamp() - first_pass.timestamp() == 1200
        before = datetime(2026, 10, 25, 1, 50)
        assert parse_when(None, 80, before).timestamp() - before.timestamp() == 80 * 60
        spring = datetime(2026, 3, 29, 1, 50)  # at 02:00 the clock jumps to 03:00
        assert parse_when(None, 20, spring) == datetime(2026, 3, 29, 3, 10)
        assert parse_when("in 2 days", None, datetime(2026, 10, 24, 9, 0)) == datetime(2026, 10, 26, 9, 0)
    finally:
        monkeypatch.undo()
        time.tzset()


def test_a_time_with_a_zone_becomes_the_pcs_own_time() -> None:
    moment = parse_when("2026-12-24T09:00:00Z", None, NOW)
    assert moment.tzinfo is None
    assert moment == datetime.fromisoformat("2026-12-24T09:00:00+00:00").astimezone().replace(tzinfo=None)


def test_when_text_says_today_and_tomorrow_and_otherwise_the_whole_date() -> None:
    assert when_text(datetime(2026, 12, 10, 23, 5), NOW) == "today at 11:05 PM"
    assert when_text(datetime(2026, 12, 11, 0, 0), NOW) == "tomorrow at 12:00 AM"
    assert when_text(datetime(2026, 12, 24, 9, 0), NOW) == "Thursday, 24 December 2026 at 9:00 AM"
    assert when_text(datetime(2026, 12, 24, 12, 30)) == "Thursday, 24 December 2026 at 12:30 PM"


class Clock:
    def __init__(self, at: float = 1_000_000.0) -> None:
        self.at = at

    def __call__(self) -> float:
        return self.at


def _store(tmp_path: Path, clock: Clock | None = None, **kw) -> ReminderStore:
    return ReminderStore(tmp_path / "reminders.json", clock=clock or Clock(), **kw)


def test_a_reminder_waits_comes_due_is_shown_and_then_seen(tmp_path: Path) -> None:
    clock = Clock()
    told: list[int] = []
    store = _store(tmp_path, clock, changed=lambda: told.append(1))
    first = store.add("  Call   the dentist ", clock.at + 600, chat_id="c0ffee01", chat_title="Errands")
    assert first["message"] == "Call the dentist" and first["state"] == "waiting" and len(first["id"]) == 12
    later = store.add("Bins out", clock.at + 60)
    assert [r["id"] for r in store.waiting()] == [later["id"], first["id"]]  # the next one first
    assert store.next_at() == clock.at + 60 and store.due() == [] and len(told) == 2

    clock.at += 61
    assert [r["id"] for r in store.due()] == [later["id"]]
    shown = store.mark_shown(later["id"], posted=False)
    assert shown["state"] == "shown" and shown["posted"] is False and shown["seen"] is False
    assert [r["id"] for r in store.unseen()] == [later["id"]] == [r["id"] for r in store.shown()]
    assert store.unposted() == []  # (it has no chat: nothing to post)
    assert store.due() == [] and store.next_at() == clock.at - 61 + 600

    clock.at += 600
    store.mark_shown(first["id"], posted=False)
    assert [r["id"] for r in store.unposted()] == [first["id"]]
    assert store.mark_posted(first["id"])["posted"] is True and store.unposted() == []
    assert store.mark_seen(first["id"])["seen"] is True
    assert [r["id"] for r in store.unseen()] == [later["id"]]


def test_the_list_survives_a_restart_and_junk_in_the_file_is_left_out(tmp_path: Path) -> None:
    clock = Clock()
    store = _store(tmp_path, clock)
    kept = store.add("Water the plants", clock.at + 50, chat_id="c0ffee01")
    store.mark_shown(store.add("Old one", clock.at - 5)["id"], posted=True)
    path = tmp_path / "reminders.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["reminders"] += [{"id": "zz", "message": "bad id", "at": 5}, {"id": "a" * 12, "message": "", "at": 5},
                         {"id": "b" * 12, "message": "no time"}, "junk", dict(raw["reminders"][0])]
    path.write_text(json.dumps(raw), encoding="utf-8")
    again = _store(tmp_path, clock)
    assert [r["message"] for r in again.waiting()] == ["Water the plants"]
    assert again.get(kept["id"])["chatId"] == "c0ffee01"
    assert [r["message"] for r in again.shown()] == ["Old one"]
    path.write_text("not json", encoding="utf-8")
    assert _store(tmp_path, clock).waiting() == []


def test_cancelling_takes_a_reminder_off_the_list(tmp_path: Path) -> None:
    store = _store(tmp_path)
    item = store.add("Call the dentist", 2_000_000.0)
    version = store.version
    assert store.cancel(item["id"])["message"] == "Call the dentist"
    assert store.waiting() == [] and store.version > version
    assert store.cancel(item["id"]) is None and store.mark_seen(item["id"]) is None


def test_an_empty_message_and_a_full_list_are_refused(tmp_path: Path, monkeypatch) -> None:
    store = _store(tmp_path)
    with pytest.raises(UserError):
        store.add("   ", 2_000_000.0)
    monkeypatch.setattr(reminders, "MAX_WAITING", 2)
    store.add("one", 2_000_000.0)
    store.add("two", 2_000_000.0)
    with pytest.raises(UserError) as caught:
        store.add("three", 2_000_000.0)
    assert caught.value.status == 409 and len(store.waiting()) == 2
    store.cancel(store.waiting()[0]["id"])
    assert len(store.add("x" * 500, 2_000_000.0)["message"]) == reminders.MAX_MESSAGE_CHARS


def test_tidy_drops_what_was_shown_more_than_a_week_ago(tmp_path: Path) -> None:
    clock = Clock()
    store = _store(tmp_path, clock)
    old = store.add("old", clock.at - 10)
    store.mark_shown(old["id"], posted=True)
    clock.at += reminders.KEEP_SHOWN_SECONDS + 1
    fresh = store.add("fresh", clock.at - 10)
    store.mark_shown(fresh["id"], posted=True)
    waiting = store.add("waiting", clock.at + 1000)
    assert store.tidy() == 1
    assert [r["id"] for r in store.shown()] == [fresh["id"]] and [r["id"] for r in store.waiting()] == [waiting["id"]]
    assert store.tidy() == 0


def test_a_disk_that_is_full_leaves_the_list_as_it_was(tmp_path: Path, monkeypatch) -> None:
    store = _store(tmp_path)
    item = store.add("stays", 2_000_000.0)

    def full(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(reminders, "write_json_atomic", full)
    with pytest.raises(UserError) as caught:
        store.add("lost", 2_000_000.0)
    assert caught.value.status == 507
    with pytest.raises(UserError):
        store.cancel(item["id"])
    assert [r["message"] for r in store.waiting()] == ["stays"]
    # A reminder whose time came is still shown, once: the mark holds while Oracle runs (it is
    # not tried again several times a second) and is written with the next change that works.
    shown = store.mark_shown(item["id"], posted=True)
    assert shown is not None and shown["state"] == "shown" and store.waiting() == [] and store.due() == []
    assert store.mark_shown("0" * 12, posted=True) is None  # (None means: deleted)
    monkeypatch.undo()
    store.mark_seen(item["id"])
    again = reminders.ReminderStore(tmp_path / "reminders.json")
    assert [(r["message"], r["state"], r["seen"]) for r in again.shown()] == [("stays", "shown", True)]


def test_reading_the_list_never_waits_for_the_disk(tmp_path: Path, monkeypatch) -> None:
    """The app reads the list on its event loop (every status answer does); a change in a
    worker thread that is writing the file must not hold that up."""
    import threading

    store = _store(tmp_path)
    store.add("first", 2_000_000.0)
    writing, release = threading.Event(), threading.Event()
    real = reminders.write_json_atomic

    def slow(*args, **kwargs):
        writing.set()
        assert release.wait(5)
        return real(*args, **kwargs)

    monkeypatch.setattr(reminders, "write_json_atomic", slow)
    worker = threading.Thread(target=store.add, args=("second", 2_000_100.0))
    worker.start()
    try:
        assert writing.wait(5)
        reader = threading.Thread(target=lambda: (store.waiting(), store.unseen(), store.next_at(), store.due()))
        reader.start()
        reader.join(2)
        assert not reader.is_alive(), "reading waited for the file"
    finally:
        release.set()
        worker.join(5)
    assert [r["message"] for r in store.waiting()] == ["first", "second"]
