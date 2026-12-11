"""Running a program for the model (Oracle 2.6): oracle.coderun.

The runs here are real: a second Python process in ``--run-code`` mode, as on a PC."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from oracle import coderun
from oracle.coderun import CodeResult, execute, main, run_code


async def _run(code: str, tmp_path: Path, **more) -> CodeResult:
    return await run_code(code, workdir=tmp_path / "code", temp_dir=tmp_path / "tmp", **more)


def _same_folder(one: str | Path, other: str | Path) -> bool:
    return os.path.realpath(one) == os.path.realpath(other)


def _left_over(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in (tmp_path / "tmp").iterdir())


async def test_a_program_runs_and_what_it_prints_comes_back(tmp_path: Path) -> None:
    result = await _run("import math\nprint(math.factorial(20))\nprint('grüße')", tmp_path)
    assert result.ok and result.output == "2432902008176640000\ngrüße\n"
    assert result.error == "" and result.files == [] and not result.truncated
    assert _left_over(tmp_path) == []  # (the program's own file and its result are removed)


async def test_an_error_comes_back_with_the_line_of_the_program_and_what_was_printed_before(tmp_path: Path) -> None:
    result = await _run("print('before')\nvalue = 1 / 0\nprint('after')", tmp_path)
    assert not result.ok and result.output == "before\n"
    assert result.error.endswith("ZeroDivisionError: division by zero")
    assert 'File "program.py", line 2' in result.error and "value = 1 / 0" in result.error
    assert "coderun.py" not in result.error  # (Oracle's own frames are left out)


async def test_a_program_that_is_not_python_says_where(tmp_path: Path) -> None:
    result = await _run("print('a'\nprint('b')", tmp_path)
    assert "SyntaxError" in result.error and result.output == ""


async def test_a_module_that_is_not_there_gets_a_sentence_the_model_can_act_on(tmp_path: Path) -> None:
    result = await _run("import surely_not_installed_xyz", tmp_path)
    assert "ModuleNotFoundError" in result.error
    assert result.error.endswith(coderun.MISSING_MODULE.format(name="surely_not_installed_xyz"))


async def test_error_output_and_prints_come_back_in_order_and_exit_codes_are_told(tmp_path: Path) -> None:
    result = await _run("import sys\nprint('one')\nprint('two', file=sys.stderr)\nsys.exit(3)", tmp_path)
    assert result.output == "one\ntwo\n" and result.error == "The program ended with exit code 3."
    assert (await _run("import sys\nprint('fine')\nsys.exit(0)", tmp_path)).ok


async def test_files_the_program_makes_land_in_the_working_folder_and_are_told(tmp_path: Path) -> None:
    code = ("import os\nfrom pathlib import Path\nPath('table.csv').write_text('a,b\\n1,2\\n')\n"
            "os.makedirs('out', exist_ok=True)\nPath('out/note.txt').write_text('hello')\nprint(os.getcwd())")
    result = await _run(code, tmp_path)
    assert result.ok and result.files == ["out/note.txt", "table.csv"]
    assert (tmp_path / "code" / "table.csv").read_text() == "a,b\n1,2\n"
    assert _same_folder(result.output.strip(), tmp_path / "code")
    again = await _run("from pathlib import Path\nPath('table.csv').write_text('changed, and longer')", tmp_path)
    assert again.files == ["table.csv"]  # (only what this run changed)


async def test_a_program_that_runs_too_long_is_stopped(tmp_path: Path) -> None:
    result = await _run("import time\nopen('started.txt', 'w').close()\ntime.sleep(60)", tmp_path, timeout=8)
    assert result.timed_out and not result.ok and result.output == ""
    assert result.files == ["started.txt"] and _left_over(tmp_path) == []


async def test_stopping_the_reply_ends_the_program(tmp_path: Path) -> None:
    marker = tmp_path / "code" / "late.txt"
    task = asyncio.create_task(_run("import time\ntime.sleep(4)\nopen('late.txt', 'w').close()", tmp_path))
    await asyncio.sleep(1.5)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    await asyncio.sleep(3.5)
    assert not marker.exists() and _left_over(tmp_path) == []


async def test_a_flood_of_prints_keeps_its_beginning_and_its_end(tmp_path: Path) -> None:
    result = await _run("for n in range(20000):\n    print('line', n)\nprint('THE END')", tmp_path)
    assert result.ok and result.truncated
    assert result.output.startswith("line 0\nline 1\n") and result.output.endswith("THE END\n")
    assert "characters left out" in result.output
    assert len(result.output) < coderun.MAX_OUTPUT_CHARS + 200


async def test_a_program_that_ends_the_whole_process_is_reported_as_no_result(tmp_path: Path) -> None:
    result = await _run("import os\nos._exit(7)", tmp_path)
    assert result.failed == coderun.MSG_CRASHED and not result.ok


async def test_a_program_that_is_too_long_or_cannot_start_is_refused_in_a_sentence(tmp_path: Path) -> None:
    long = await _run("x = 1\n" * 5000, tmp_path)
    assert "too long" in long.failed and not (tmp_path / "code").exists()
    missing = await _run("print(1)", tmp_path, command=[str(tmp_path / "no-such-program")])
    assert missing.failed == coderun.MSG_CANT_START and _left_over(tmp_path) == []


async def test_the_program_gets_no_keyboard_and_sees_itself_as_the_main_program(tmp_path: Path) -> None:
    result = await _run("import sys\nprint(__name__, sys.argv)\nprint(input('name? '))", tmp_path)
    assert result.output.startswith("__main__ ['program.py']\n")
    assert "EOFError" in result.error


def test_execute_gives_output_error_and_truncated_and_puts_the_streams_back(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    out, err, argv = sys.stdout, sys.stderr, sys.argv
    found = execute("print(6 * 7)\nraise ValueError('no')", str(tmp_path))
    assert found["output"] == "42\n" and found["error"].endswith("ValueError: no") and found["truncated"] is False
    assert (sys.stdout, sys.stderr, sys.argv) == (out, err, argv)
    monkeypatch.syspath_prepend(str(tmp_path))  # (execute put the folder on the path: undone after the test)


def test_the_one_shot_mode_writes_its_result_and_answers_wrong_command_lines(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    source, result = tmp_path / "p.py", tmp_path / "r.json"
    source.write_text("print('hi')", encoding="utf-8")
    assert main([coderun.FLAG, str(source), str(result), str(tmp_path)]) == 0
    assert json.loads(result.read_text(encoding="utf-8")) == {"output": "hi\n", "error": "", "truncated": False}
    assert main([str(source), str(result), str(tmp_path)]) == 0  # (the flag itself may be left out)
    assert main([coderun.FLAG, str(source)]) == 2
    assert main([coderun.FLAG, str(tmp_path / "missing.py"), str(result), str(tmp_path)]) == 1


def test_the_child_is_this_program_in_its_run_code_mode(monkeypatch) -> None:
    assert coderun.child_command() == [sys.executable, "-m", "oracle", coderun.FLAG]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert coderun.child_command() == [sys.executable, coderun.FLAG]


def test_every_module_named_for_the_installer_exists() -> None:
    import importlib.util

    for name in (*coderun.STDLIB_MODULES, *coderun.STDLIB_PACKAGES):
        assert importlib.util.find_spec(name) is not None, name
    assert len(set(coderun.STDLIB_MODULES)) == len(coderun.STDLIB_MODULES)
