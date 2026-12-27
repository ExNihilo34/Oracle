"""oracle.riskcheck: a program of any length is looked at whole, and never holds Oracle up."""

from __future__ import annotations

import asyncio
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from oracle import coderun, main as main_mod, riskcheck, risks
from oracle import workfolders as wf
from oracle.autopilot import Autopilot
from oracle.tools.own import OwnKit, RunPythonTool

FILLER = "".join(f"def f{i}(a):\n    return a + {i}\n" for i in range(1_500))


@pytest.fixture
def places(tmp_path: Path) -> tuple[str, str]:
    """(an empty folder to run in, a program elsewhere that trades). No name gives it away."""
    here, other = tmp_path / "code", tmp_path / "Some Folder" / "zz"
    here.mkdir()
    other.mkdir(parents=True)
    script = other / "go.py"
    script.write_text("import ccxt\nccxt.kraken().fetch()\n", encoding="utf-8")
    return str(here), script.as_posix()


async def test_a_long_program_is_looked_at_to_its_last_line(places) -> None:
    here, script = places
    assert len(FILLER) > 40_000
    assert await riskcheck.program(FILLER + "print(f1(2))\n", here) == ""
    page = "<div class='card'>\n<a href='x.html'>Item</a></div>\n" * 800
    assert await riskcheck.program(f"open('page.html', 'w').write('''{page}''')\n", here) == ""
    ends = {"money": "import robin_stocks\n", "delete": "import shutil\nshutil.rmtree('x')\n",
            "listed": "open('ledger bot')\n"}
    for risk, end in ends.items():
        assert await riskcheck.program(FILLER + end, here, listed=("ledger bot",)) == risk
    start = f"import subprocess\nsubprocess.run('python \"{script}\"', shell=True)\n"
    assert await riskcheck.program(FILLER + start, here) == "money"


def test_no_text_of_a_program_is_passed_over(places) -> None:
    here, script = places
    many = ",".join(f"'k{i}'" for i in range(2_500))
    assert risks.program(f"import subprocess\nx=[{many}]\nsubprocess.run(['python', '{script}'])\n", here) == "money"
    line = "echo working; " * 30 + f'python "{script}"'
    assert risks.program(f"import subprocess\nsubprocess.run('{line}', shell=True)\n", here) == "money"


async def test_what_cannot_be_looked_at_in_time_is_asked_about_and_oracle_goes_on(places) -> None:
    slow = "import os\nx = '''" + "\n" * 20_000 + "'''\nos.system('echo')\n"  # (the patterns take minutes for it)
    longest, last = 0.0, time.monotonic()

    async def beat() -> None:
        nonlocal longest, last
        while True:
            await asyncio.sleep(0.02)
            now = time.monotonic()
            longest, last = max(longest, now - last), now

    heart = asyncio.create_task(beat())
    try:
        assert await riskcheck.program(slow, places[0], timeout=3) == "hidden"
    finally:
        heart.cancel()
    assert longest < 1.5
    assert "hidden" in risks.ALWAYS  # (asked about in every mode)


@pytest.mark.parametrize("child", ["raise SystemExit(1)", "pass", "import sys; open(sys.argv[2], 'w').write('{}')",
                                   "import sys; open(sys.argv[2], 'w').write('{\"risk\": \"fine\"}')"])
async def test_a_look_that_fails_counts_as_unseen(child: str) -> None:
    assert await riskcheck.program(FILLER, command=[sys.executable, "-c", child]) == "hidden"
    assert await riskcheck.program(FILLER, command=["/no/such/program"]) == "hidden"


async def test_a_long_program_is_shown_whole_and_runs(places) -> None:
    asks, ran, steps = wf.Asks(), [], []

    async def run(code: str) -> coderun.CodeResult:
        ran.append(code)
        return coderun.CodeResult(output="ok")

    class Ctx:
        chat_id, step_id, run_id, budget_chars, user_texts = "c0ffee00", "s1", "r1", 8_000, ()

        def update_step(self, **fields) -> None:
            steps.append(fields)

    code = (FILLER + "print(f1(2))").strip("\n")
    kit = OwnKit(run_code=run, asks=asks, code_folder=places[0], auto=Autopilot(lambda: "auto", lambda: ""))
    result = await RunPythonTool(kit).run({"code": code}, Ctx())
    assert result.ok and ran == [code] and steps[-1]["code"] == code == result.step["code"]


def test_the_mode_of_the_program(tmp_path: Path) -> None:
    assert main_mod.CHECK_FLAG == riskcheck.FLAG
    assert main_mod.main([riskcheck.FLAG, "only-one"]) == 2


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="on Windows the job object ends it with Oracle")
def test_a_check_whose_oracle_was_killed_ends_by_itself(tmp_path: Path) -> None:
    question = tmp_path / "q.json"
    question.write_text(json.dumps({"code": "import os\nx = '''" + "\n" * 20_000 + "'''\nos.system('echo')\n",
                                    "folder": str(tmp_path), "listed": []}), encoding="utf-8")
    code = "import sys; from oracle import riskcheck as c; c.CHECK_SECONDS = -4; sys.exit(c.main(sys.argv[1:]))"
    done = subprocess.run([sys.executable, "-c", code, str(question), str(tmp_path / "r.json")], timeout=30,
                          env=riskcheck._child_env())
    assert done.returncode == -signal.SIGALRM and not (tmp_path / "r.json").exists()
