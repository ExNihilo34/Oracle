"""Reminders (Oracle 2.6): reading a time, and the list on disk (oracle.reminders)."""

from __future__ import annotations

import json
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
    ("2030-01-01 09:00", "30", datetime(2026, 12, 10, 21, 53)),  # (in_minutes wins)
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
])
def test_a_time_that_cant_be_used_is_refused_in_words_the_model_can_act_on(when, minutes, words) -> None:
    with pytest.raises(WhenError) as caught:
        parse_when(when, minutes, NOW)
    assert words in caught.value.message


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
    assert store.mark_shown(item["id"], posted=True) is None and store.waiting()[0]["state"] == "waiting"
