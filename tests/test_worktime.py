"""oracle.worktime: how long the person asked Oracle to work."""

from __future__ import annotations

from datetime import datetime

import pytest

from oracle import worktime

NOW = datetime(2026, 12, 26, 19, 0)  # 7 PM


@pytest.mark.parametrize("text, minutes", [
    ("Work on this program for two hours.", 120),
    ("please work on the server for 2 hours and test it", 120),
    ("Keep going for another 90 minutes", 90),
    ("Can you work on this for 2 hours?", 120),
    ("Build me a snake game. Work for at least 1.5 hours, then tell me what you did.", 90),
    ("Continue for one hour and 30 minutes", 90),
    ("work on it for two and a half hours", 150),
    ("Spend 2 hours improving the game", 120),
    ("work on reverie for a couple of hours", 120),
    ("I want you to work on this for 3 hrs", 180),
    ("you should work on it for half an hour", 30),
    ("run unattended for 2h", 120),
    ("Keep improving it for the next two hours", 120),
    ("work for 100 hours", 24 * 60),
    ("keep working until 9 pm", 120),
    ("Work on this until 21:30.", 150),
    ("keep going until 9", 120),
    ("keep going until midnight", 300),
    ("Work on this overnight", 12 * 60),
])
def test_a_time_to_work_is_understood(text: str, minutes: int) -> None:
    found = worktime.asked(text, NOW)
    assert found is not None and found.seconds == minutes * 60
    assert found.until is ("until" in text or "overnight" in text)


@pytest.mark.parametrize("text", [
    "", None, "hello", "Write a program that runs for two hours",
    "Make a timer and let it run for 2 hours", "I worked on it for two hours", "I have to work for two hours",
    "Remind me in 2 hours", "How long can you work?", "Does it work for two hours on battery?",
    "Don't work on this for two hours", "Keep a server running that sleeps for 2 hours",
    "Bake it for 2 hours", "Work out what 2 hours at 60 mph is", "work for 1 minute",
    "He said \"work on it for two hours\" and left", "```\nwork for two hours\n```\nWhat does this do?",
    "Work on a script that waits for 2 hours", "Continue until 99", "Continue until 50% are done",
    "Start the test. It should work for two hours.",
])
def test_other_times_are_not_taken_for_it(text: object) -> None:
    assert worktime.asked(text, NOW) is None


def test_the_words_for_it() -> None:
    assert [worktime.span_text(s) for s in (60, 2700, 3600, 5400, 7200)] == \
        ["1 minute", "45 minutes", "1 hour", "1 hour 30 minutes", "2 hours"]
    assert worktime.clock_text(NOW) == "7:00 PM" and worktime.clock_text(NOW.replace(hour=0, minute=5)) == "12:05 AM"
