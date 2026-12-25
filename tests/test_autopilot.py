"""Auto (Oracle 3.7): what may go ahead without the person, and what never does."""

from __future__ import annotations

import importlib
import types

import pytest

from oracle import autopilot as ap
from oracle import workfolders as wf


def pilot(mode: str = "auto") -> ap.Autopilot:
    return ap.Autopilot(mode=lambda: mode)


def edit(path: str = "Notes/plan.md", before: str = "one\ntwo\n", after: str = "one\n2\n", *, tool: str = "edit_file",
         **more) -> ap.Verdict:
    return pilot().folder(run_id="r", tool=tool, question=f"Change {path}?", paths=[path],
                          diff=wf.unified_diff(before, after, path), **more)


def move(src: str, dst: str, question: str = "") -> ap.Verdict:
    return pilot().folder(run_id="r", tool="move_file", question=question or f"Move {src} to {dst}?", paths=[src, dst])


def test_an_ordinary_change_is_allowed():
    assert edit().allow
    assert edit(tool="write_file").allow
    assert edit(earlier=("list_folder", "open_file", "edit_file")).allow
    assert move("Notes/a.txt", "Notes/Old/a.txt").allow


@pytest.mark.parametrize("path, why", [
    ("Notes/.git/config", ap.WHY_HIDDEN), ("Notes/.env", ap.WHY_HIDDEN), ("Notes/AGENTS.md", ap.WHY_HIDDEN),
    ("Notes/Claude.local.md", ap.WHY_HIDDEN), ("Menu/Startup/a.txt", ap.WHY_HIDDEN), ("Notes/a.txt:b", ap.WHY_HIDDEN),
    ("Library/LaunchAgents/a.txt", ap.WHY_HIDDEN),
    ("Notes/run.BAT", ap.WHY_RUNNABLE), ("Notes/run.ps1.", ap.WHY_RUNNABLE), ("Notes/run.ps1 ", ap.WHY_RUNNABLE),
    ("Notes/run.ps1.txt", ap.WHY_RUNNABLE), ("Notes/tool.py", ap.WHY_RUNNABLE), ("Notes/x.plist", ap.WHY_RUNNABLE),
    ("Trading/settings.json", ap.WHY_MONEY), ("Agents run/live.json", ap.WHY_MONEY), ("Bot/max_order_usd.txt", ap.WHY_MONEY),
    ("plan.md", ap.WHY_PATHS), ("", ap.WHY_PATHS), ("Notes/../x.md", ap.WHY_PATHS),
])
def test_these_places_are_always_asked_about(path, why):
    assert edit(path) == ap.Verdict(False, why)


def test_the_new_name_of_a_move_counts_too():
    assert move("Notes/a.txt", "Notes/a.bat").why == ap.WHY_RUNNABLE
    assert move("Notes/a.txt", "Other/a.txt").why == ap.WHY_ACROSS
    assert move("Notes/Old", "Notes/New", "Move the folder Notes/Old to Notes/New?").why == ap.WHY_FOLDER


def test_deleting_and_unknown_tools_are_asked_about():
    assert pilot().folder(run_id="r", tool="delete_file", question="Delete Notes/a.txt?", paths=["Notes/a.txt"]).why \
        == ap.WHY_DELETE
    assert edit(tool="send_file").why == ap.WHY_UNKNOWN


def test_changes_to_money_lines_are_asked_about():
    for line in ("live = true", "paper_mode: false", "max_daily_loss: 500", "LIVE_TRADING=1", "budget 20", "dry-run off"):
        assert edit(after=f"one\n{line}\n").why == ap.WHY_MONEY, line
    assert edit(after="one\ndelivery on time\n").allow


def test_a_change_that_cannot_be_read_whole_is_asked_about():
    assert edit(before="", after="\n".join(str(i) for i in range(1000))).why == ap.WHY_LONG
    assert edit(after="one\n" + "x" * 900).why == ap.WHY_LONG
    assert pilot().folder(run_id="r", tool="edit_file", question="Change Notes/a?", paths=["Notes/a"]).why == ap.WHY_LONG


def test_removing_most_of_a_file_is_asked_about():
    assert edit(before="\n".join(f"line {i}" for i in range(40)), after="gone\n").why == ap.WHY_REMOVES


def test_text_from_outside_makes_auto_ask():
    for name in ("web_search", "read_page", "read_email", "read_project_file", "a_tool_of_next_year"):
        assert edit(earlier=("open_file", name)).why == ap.WHY_OUTSIDE


def test_what_the_person_said_counts_more_than_the_mode():
    for text in ("Please don't change anything yet", "Look at it without editing the file", "ask me before you write",
                 "This is read-only", "never touch the notes", "Don’t run programs"):
        assert edit(said=[text, "go on"]).why == ap.WHY_LIMIT, text
        assert pilot().program(run_id="r", code="print(1)", said=[text]).why == ap.WHY_LIMIT
    assert edit(said=["Tidy up my notes, please", "Run it when you are ready"]).allow
    assert edit(said=["Summarize:\n" + "a " * 3000 + "do not delete the logs" + " b" * 3000]).allow


def test_after_twenty_the_person_is_asked_until_they_answer():
    auto = pilot()

    def one(run: str) -> ap.Verdict:
        return auto.program(run_id=run, code="print(1)")

    assert all(one("a").allow for _ in range(ap.MAX_PER_REPLY))
    assert one("a").why == ap.WHY_MANY
    assert one("b").allow
    auto.answered("a")
    assert one("a").allow


def test_only_the_word_auto_switches_it_on():
    assert pilot("auto").on and not pilot("ask").on and not pilot("").on


@pytest.mark.parametrize("code", [
    "print(17 * 23)",
    "import math\nprint(math.sqrt(2))",
    "from datetime import date, timedelta\nprint(date.today() + timedelta(days=30))",
    "import statistics as s\nxs = [1, 2, 3]\nprint(s.mean(xs), sorted(xs)[-1])",
    "from collections import Counter\nfor w, n in Counter('a b a'.split()).most_common():\n    print(f'{w}: {n}')",
    "import json, re\nd = json.loads('{\"a\": 1}')\nprint(re.sub('a', 'b', str(d)), d.copy())",
    "class P:\n    def __init__(self, x):\n        self.x = x\nprint(P(1).x)",
    "try:\n    print(1 / 0)\nexcept ZeroDivisionError as e:\n    print(e)",
    "total = 0\nfor _ in range(3):\n    total += 1\nprint(total)",
    "from datetime import datetime\nprint(datetime(2026, 1, 1).time())",
])
def test_calculations_run(code):
    assert pilot().program(run_id="r", code=code).allow


@pytest.mark.parametrize("code", [
    "import os", "import os.path", "from os import remove", "import json, sys", "from json import codecs",
    "from math import *", "from . import x", "import subprocess as math", "open('a', 'w')", "input()",
    "eval('1')", "exec('1')", "compile('1', '', 'eval')", "getattr(1, 'x')", "print(globals())", "vars()", "type('X', (), {})",
    "license()", "help()", "breakpoint()", "__import__('os')", "__builtins__",
    "o = open\no('a')", "print(().__class__.__base__.__subclasses__())", "import random\nrandom._os.remove('a')",
    "import statistics\nstatistics.sys.exit()", "import json\njson.codecs.open('a', 'w')", "import re\nre.enum.sys",
    "import re\nre.functools", "import calendar\ncalendar.locale", "import collections\ncollections.abc.sys",
    "g = (i for i in [1])\nprint(g.gi_frame.f_builtins)",
    "try:\n    x\nexcept Exception as e:\n    e.__traceback__.tb_frame",
    "match 1:\n    case object(__class__=c):\n        print(c)",
    "print('{0.__class__}'.format(1))", "def __getattr__(n):\n    pass", "x = ｏｐｅｎ('a')", "print(１", "x.__dict__",
    "import string\nstring.Formatter()", "from decimal import *", "async def f():\n    await __import__('x')",
    "print(1)\n" * 200, "x = '" + "a" * 7000 + "'",
])
def test_anything_else_is_asked_about(code):
    assert not pilot().program(run_id="r", code=code).allow


def test_no_allowed_module_leads_to_one_that_is_not():
    """Every module object that plain attribute names reach from the allowed modules."""
    harmless = {"json.decoder", "json.encoder", "json.scanner", "time", "collections.abc", "_collections_abc"}
    todo = [importlib.import_module(name) for name in sorted(ap.MODULES)]
    seen = set()
    while todo:
        module = todo.pop()
        if module.__name__ in seen:
            continue
        seen.add(module.__name__)
        assert module.__name__ in ap.MODULES | harmless, module.__name__
        for name, value in vars(module).items():
            if isinstance(value, types.ModuleType) and ap._plain_name(name):
                todo.append(value)
