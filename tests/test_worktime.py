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


@pytest.mark.parametrize("text, minutes", [
    ("Work on this for at most 10 minutes.", 10),
    ("Work on it, at most 10 minutes", 10),
    ("Fix the tests for no more than 30 minutes", 30),
    ("Improve the game. Stop after 15 minutes.", 15),
    ("Fix the tests, then stop after 15 minutes", 15),
    ("work for up to 2 hours", 120),
    ("spend up to an hour on it", 60),
    ("Can you work on this for 2 hours max?", 120),
    ("Don't take more than 10 minutes", 10),
    ("Clean this up, but don't spend longer than half an hour", 30),
    ("Make a snake game. At most 10 minutes, please.", 10),
    ("Make a snake game. At most 10 minutes please.", 10),
    ("Make a snake game. You have 20 minutes.", 20),
    ("Time limit: 45 minutes. Build a website.", 45),
    ("take no longer than two minutes", 2),
    ("Keep going for a maximum of 90 minutes", 90),
    ("Improve the game and stop at 9 pm", 120),
    ("Improve my game, 10 minutes max", 10),
    ("Build a snake game in under 10 minutes", 10),
    ("Build a snake game within 10 minutes", 10),
    ("Work up to 30 minutes on it", 30),
    ("Please improve this. You have 1 hour max.", 60),
    ("Spend less than 30 minutes on this", 30),
    ("Limit yourself to 15 minutes", 15),
    ("Improve this. Quit after 10 minutes", 10),
    ("Improve this. Finish by 9 pm", 120),
    ("Not longer than 30 minutes please: fix the tests", 30),
    ("You've got 20 minutes to improve this", 20),
    ("You\u2019ve got 20 minutes to improve this", 20),
    ("Work on it for 10 minutes or less", 10),
    ("Work on it until 9 pm at the latest", 120),
    ("Work for 3 hours. Actually, at most 1 hour.", 60),
])
def test_a_limit_is_not_a_time_to_fill(text: str, minutes: int) -> None:
    found = worktime.asked(text, NOW)
    assert found is not None and found.limit and found.seconds == minutes * 60
    assert found.until is ("9 pm" in text)


@pytest.mark.parametrize("text", [
    "Write a timer, beep and stop after 15 minutes", "Work on a script that takes at most 10 minutes",
    "Work on a talk of at most 10 minutes", "Make a video of at most 10 minutes", "Make a server that doesn't run longer than 2 hours",
    "Write a program with a loop, then stop after 10 minutes", "I don't work more than 2 hours", "Work on at most 10 files",
    "It took at most 10 minutes", "Stop at 3 items", "Write a script that answers within 10 minutes", "Make the build finish within 10 minutes",
    "Make a video, 10 minutes max", "Do you have 10 minutes?", "I will finish by 9 pm", "Write a story about a day. It should finish by 9 pm", "\"Stop after 15 minutes\" is the title. What do you think?",
])
def test_a_limit_of_something_else_is_none_for_oracle(text: str) -> None:
    assert worktime.asked(text, NOW) is None


def test_a_time_to_fill_is_no_limit() -> None:
    assert worktime.asked("work for at least 2 hours", NOW) == worktime.WorkTime(7_200.0)


def test_the_words_for_it() -> None:
    assert [worktime.span_text(s) for s in (60, 2700, 3600, 5400, 7200)] == \
        ["1 minute", "45 minutes", "1 hour", "1 hour 30 minutes", "2 hours"]
    assert worktime.clock_text(NOW) == "7:00 PM" and worktime.clock_text(NOW.replace(hour=0, minute=5)) == "12:05 AM"
