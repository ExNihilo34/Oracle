"""Oracle 3.7: commands in the computer's terminal (oracle.commands), the tools for them
(oracle.tools.shell), and running them on another of the person's machines (oracle.reach)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shlex
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest

from oracle import claims, coderun
from oracle import commands as cm
from oracle import reach as reach_mod
from oracle import procutil, risks
from oracle import workfolders as wf
from oracle.autopilot import Autopilot
from oracle.tools import prompt as texts
from oracle.tools import shell
from oracle.tools.shell import RunCommandTool, RunningProgramsTool, ShellKit, make_shell_tools
from tests.fakes_tools import tool_context
from tests.test_reach import Two
from tests.test_workfolders import tmp_path  # noqa: F401 (tmp_path: folders outside system folders)

WINDOWS = sys.platform == "win32"


def py(code: str) -> str:
    """A command that runs a line of Python in the shell of this computer."""
    quoted = code.replace("'", "''")  # (in PowerShell a quote inside a quoted text is written twice)
    return f"& '{sys.executable}' -c '{quoted}'" if WINDOWS else f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


def same(a: Any, b: Any) -> bool:
    return os.path.samefile(a, b)


@pytest.fixture
async def commands(tmp_path: Path):  # noqa: F811
    c = cm.Commands(tmp_path / "code", first_look=1.0)
    yield c
    await c.close()


# -- running ------------------------------------------------------------------------------------


async def test_a_command_gives_what_it_printed_and_its_exit_code(commands, tmp_path) -> None:  # noqa: F811
    got = await commands.run(py("import os; print(os.getcwd()); print(7*6)"))
    assert got.ok and got.code == 0 and got.output.endswith("42")
    assert same(got.output.splitlines()[0], tmp_path / "code")
    bad = await commands.run(py("import sys; print(1); sys.exit(3)"))
    assert not bad.ok and bad.code == 3 and bad.output == "1"
    assert (await commands.run("echo hi", str(tmp_path / "nowhere"))).failed == cm.MSG_NO_FOLDER


async def test_a_command_that_takes_too_long_is_stopped_with_all_it_started(tmp_path) -> None:  # noqa: F811
    c = cm.Commands(tmp_path / "code", seconds=8.0)
    mark = tmp_path / "late.txt"
    child = f"import time; time.sleep(12); open({str(mark)!r}, chr(119)).close()"
    command = py(child) + (" & sleep 60" if not WINDOWS else "")
    got = await c.run("echo begin\n" + command)
    assert got.timed_out and got.code is None and "begin" in got.output
    await asyncio.sleep(5)
    assert not mark.exists()


async def test_stopping_the_reply_stops_its_command(tmp_path) -> None:  # noqa: F811
    c = cm.Commands(tmp_path / "code")
    task = asyncio.ensure_future(c.run(py("import time; time.sleep(60)")))
    await asyncio.sleep(1.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 12)


async def test_a_program_keeps_running_until_it_is_stopped(commands) -> None:
    p = await commands.start(py("import time; print(123, flush=True); time.sleep(90)"), chat_id="c0ffee00")
    assert isinstance(p, cm.Program) and p.running and p.view()["running"] is True
    for _ in range(100):
        if p.output.text():
            break
        await asyncio.sleep(0.1)
    assert p.output.text() == "123"
    assert commands.get(p.id) is p and commands.get(p.id, owner="other") is None
    await commands.stop(p.id)
    assert not p.running and p.stopped and commands.programs() == [p]
    assert await commands.stop("p99") is None


async def test_a_program_that_fails_at_once_is_told_as_ended(commands) -> None:
    commands._first_look = 20.0
    p = await commands.start(py("import sys; print(9); sys.exit(4)"))
    assert not p.running and p.code == 4 and not p.stopped and p.output.text() == "9"


async def test_only_so_many_programs_run_and_closing_ends_them(tmp_path, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(cm, "MAX_RUNNING", 2)
    c = cm.Commands(tmp_path / "code", first_look=0.05)
    started = [await c.start(py("import time; time.sleep(90)")) for _ in range(3)]
    assert started[2] == cm.MSG_TOO_MANY
    await c.close()
    assert not any(p.running for p in started[:2])


def test_letters_survive_whatever_set_a_windows_program_writes_in() -> None:
    old, new = "Émile ü.txt".encode("cp1252"), "Émile ü.txt".encode()
    for data in (old, new, new + b"\r\n" + old):
        for step in (1, 3, 100):  # (however the pieces are cut)
            reads = cm.decoder("win32")
            text = "".join(reads.decode(data[i:i + step]) for i in range(0, len(data), step)) + reads.decode(b"", True)
            assert text == "\r\n".join(["Émile ü.txt"] * (1 + (b"\r" in data)))
    assert cm.decoder("darwin").decode(old, True) == "\ufffdmile \ufffd.txt"  # (no such second set there)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows programs")
async def test_a_file_name_that_an_older_windows_program_prints_is_whole(commands, tmp_path) -> None:  # noqa: F811
    (tmp_path / "caf\u00e9.txt").write_text("x", encoding="utf-8")
    done = await commands.run("attrib caf*.txt; Get-ChildItem -Name caf*.txt", str(tmp_path))
    assert done.output.count("caf\u00e9.txt") == 2


def test_long_output_keeps_its_beginning_and_end_and_loses_colour_codes() -> None:
    out = cm.Output(head=10, tail=10)
    out.add("0123456789" + "x" * 100)
    out.add("abcdefghij")
    assert out.text().startswith("0123456789") and out.text().endswith("abcdefghij") and "100 characters" in out.text()
    plain = cm.Output()
    plain.add("\x1b[32mgreen\x1b[0m\r\nnext\x07")
    assert plain.text() == "green\nnext"


def test_a_command_gets_none_of_oracles_own_settings(monkeypatch) -> None:
    monkeypatch.setenv("ORACLE_GITHUB_TOKEN", "x")
    monkeypatch.setenv("PYTHONPATH", "/nowhere")
    monkeypatch.setenv("MY_OWN", "kept")
    env = cm.child_env()
    assert "ORACLE_GITHUB_TOKEN" not in env and "PYTHONPATH" not in env and env["MY_OWN"] == "kept"


def test_the_shell_gets_exactly_the_command() -> None:
    command = "Write-Output 'a \"b\"'"
    args = cm.shell_args(command, "win32")
    assert args[0].endswith("powershell.exe") and args[-1].split("\n")[1] == command and "-ExecutionPolicy" not in args
    assert cm.shell_args("ls ~", "darwin") == ["/bin/zsh", "-l", "-c", "ls ~"]


# -- the tools ----------------------------------------------------------------------------------


class Person:
    """A ToolContext whose questions are answered at once."""

    def __init__(self, asks: wf.Asks, answer: str) -> None:
        self.asked: list[dict[str, Any]] = []

        def update(**fields: Any) -> None:
            if fields.get("status") == "waiting":
                self.asked.append(fields)
                asyncio.get_running_loop().call_soon(asks.answer, self.ctx.chat_id, "s1", answer, fields["askId"])

        self.ctx = tool_context(update_step=lambda **f: update(**f))
        self.ctx.step_id = "s1"


def kit_of(commands: cm.Commands, **more: Any) -> ShellKit:
    return ShellKit(**{"name": "my-pc", "commands": commands, "asks": wf.Asks(), "shell": "bash", **more})


async def test_every_command_is_shown_and_asked_about(commands) -> None:
    kit = kit_of(commands, auto=Autopilot(lambda: "ask"))
    me = Person(kit.asks, "allow-all")
    for _ in range(2):  # ("Allow all" holds for this one only)
        got = await RunCommandTool(kit).run({"command": py("print(17*23)")}, me.ctx)
        assert got.ok and "391" in got.text and got.step["output"] == "391"
    assert len(me.asked) == 2
    ask = me.asked[0]
    assert ask["ask"] == f"Run this command on my-pc, in {commands.folder}?" and ask["code"] == py("print(17*23)")
    assert ask["askOnce"] is True and "autoWhy" not in ask


async def test_auto_asks_about_a_risky_command_and_bypass_about_money(commands) -> None:
    mode = ["auto"]
    kit = kit_of(commands, auto=Autopilot(lambda: mode[0], lambda: "Ledger"))
    run, look = make_shell_tools(kit)
    me = Person(kit.asks, "deny")
    steps: list[dict[str, Any]] = []
    me.ctx.update_step = (lambda before: lambda **f: (steps.append(f), before(**f))[1])(me.ctx.update_step)
    got = await run.run({"command": py("print(17*23)")}, me.ctx)
    assert got.ok and me.asked == [] and steps[-1]["auto"] is True and "391" in got.text
    started = await run.run({"command": py("import time; time.sleep(90)"), "keep_running": True}, me.ctx)
    assert started.ok and (await look.run({"id": "p1", "stop": True}, me.ctx)).ok and me.asked == []
    assert (await run.run({"command": "rm -rf build"}, me.ctx)).refused
    assert (await run.run({"command": "echo a > x.txt", "folder": str(commands.folder)}, me.ctx)).ok
    assert [a["autoWhy"] for a in me.asked] == [risks.WHY["delete"]]
    mode[0] = "bypass"
    assert (await run.run({"command": "rm x.txt"}, me.ctx)).ok and len(me.asked) == 1
    for command in ("echo x > LIVE_TRADING", "python Ledger.py --go"):
        assert (await run.run({"command": command}, me.ctx)).refused
    assert [a["autoWhy"] for a in me.asked[1:]] == [risks.WHY["money"], risks.WHY["listed"]]


async def test_a_no_runs_nothing(commands) -> None:
    kit = kit_of(commands)
    me = Person(kit.asks, "deny")
    got = await RunCommandTool(kit).run({"command": py("open(chr(120), chr(119))")}, me.ctx)
    assert got.refused and not got.ok and got.error == shell.STEP_DENIED
    assert not commands.folder.exists()


async def test_switched_off_while_the_question_waited_runs_nothing(commands) -> None:
    allowed = [True, False]
    kit = kit_of(commands, allowed=lambda: allowed.pop(0))
    got = await RunCommandTool(kit).run({"command": "echo no"}, Person(kit.asks, "allow").ctx)
    assert not got.ok and got.text == shell.MSG_OFF and not commands.folder.exists()


async def test_what_the_person_could_not_read_in_full_is_never_asked(commands) -> None:
    kit = kit_of(commands)
    me = Person(kit.asks, "allow")
    for command in ("", "echo a\u202eb", "x" * (cm.MAX_COMMAND_CHARS + 1)):
        assert (await RunCommandTool(kit).run({"command": command}, me.ctx)).invalid
    for folder in ("/a/../b", "relative/x", "\\\\server\\share", "/" + "x" * 200):
        assert (await RunCommandTool(kit).run({"command": "echo", "folder": folder}, me.ctx)).invalid, folder
    assert me.asked == []


def test_what_each_system_can_start() -> None:
    for platform in ("darwin", "linux"):
        assert cm.fits("x" * cm.MAX_COMMAND_CHARS, platform) and not cm.fits("x" * (cm.MAX_COMMAND_CHARS + 1), platform)
        assert not cm.fits("\u4e2d" * 50_000, platform)  # (characters of three bytes)
    assert cm.fits("x" * cm.WINDOWS_ROOM, "win32") and not cm.fits("x" * cm.MAX_WINDOWS_LINE, "win32")
    assert not cm.fits('"' * cm.WINDOWS_ROOM, "win32")  # (each is written as two)


async def test_a_whole_file_is_written_with_one_command(commands) -> None:
    lines = [f"line {i}: 'a' \"b\" $HOME" for i in range(700)]
    text = "\n".join(lines)
    assert 6_000 < len(text) < cm.WINDOWS_ROOM and len(lines) > 150
    command = f"@'\n{text}\n'@ | Set-Content -Encoding utf8 story.txt" if sys.platform == "win32" else f"cat > story.txt <<'EOF'\n{text}\nEOF"
    kit = kit_of(commands, auto=Autopilot(lambda: "auto"))
    me = Person(kit.asks, "deny")
    got = await RunCommandTool(kit).run({"command": command}, me.ctx)
    assert got.ok and me.asked == [] and got.step["code"] == command
    assert (commands.folder / "story.txt").read_text(encoding="utf-8-sig").split("\n")[:700] == lines


async def test_a_risk_at_the_end_of_a_long_command_is_found(commands) -> None:
    kit = kit_of(commands, auto=Autopilot(lambda: "auto", lambda: "Ledger"))
    me = Person(kit.asks, "deny")
    text = "\n".join(f"line {i} of the story" for i in range(2_000))
    for end in ("rm -rf build", "python Ledger.py --go", "echo x > LIVE_TRADING"):
        assert (await RunCommandTool(kit).run({"command": f"cat > a.txt <<'EOF'\n{text}\nEOF\n{end}"}, me.ctx)).refused
    assert [a["autoWhy"] for a in me.asked] == [risks.WHY[r] for r in ("delete", "listed", "money")]
    assert me.asked[0]["code"].endswith("rm -rf build") and not commands.folder.exists()


async def test_a_command_that_is_too_long_is_told_how_to_go_on(commands) -> None:
    got = await RunCommandTool(kit_of(commands)).run({"command": "x" * (cm.MAX_COMMAND_CHARS + 1)}, Person(wf.Asks(), "allow").ctx)
    assert got.invalid and "in parts" in got.text and got.error == shell.STEP_TOO_LONG
    about = lambda name: RunCommandTool(kit_of(commands, shell=name)).spec.parameters["properties"]["command"]["description"]  # noqa: E731
    assert "100,000 characters" in about("zsh") and "25,000 characters" in about("PowerShell")


async def test_a_shared_folder_is_known_by_its_name(commands, tmp_path) -> None:  # noqa: F811
    (tmp_path / "Notes" / "2026").mkdir(parents=True)
    kit = kit_of(commands, folders=lambda: [{"name": "Notes", "path": str(tmp_path / "Notes"), "access": "edit"},
                                            {"name": "Old", "path": str(tmp_path), "access": "read"}])
    me = Person(kit.asks, "allow")
    got = await RunCommandTool(kit).run({"command": py("import os; print(os.getcwd())"), "folder": "notes/2026"}, me.ctx)
    assert got.step["output"].endswith("2026") and me.asked[0]["ask"].endswith("2026?")
    assert "reading only" in (await RunCommandTool(kit).run({"command": "echo", "folder": "Old"}, me.ctx)).text


async def test_a_server_is_started_looked_at_and_stopped(commands) -> None:
    kit = kit_of(commands)
    run, look = make_shell_tools(kit)
    me = Person(kit.asks, "allow")
    started = await run.run({"command": py("import time; print(5, flush=True); time.sleep(90)"), "keep_running": True}, me.ctx)
    assert started.ok and started.summary == "Running (p1)" and "does not prove" in started.text
    listed = await look.run({}, me.ctx)
    assert listed.summary == "1 running" and "p1:" in listed.text and len(me.asked) == 1
    no = Person(kit.asks, "deny")
    assert (await look.run({"id": "p1", "stop": True}, no.ctx)).refused and commands.get("p1").running
    stopped = await look.run({"id": "p1", "stop": True}, me.ctx)
    assert stopped.ok and "stopped" in stopped.text and me.asked[-1]["ask"].startswith("Stop this program on my-pc, in ")
    assert (await look.run({"id": "p7"}, me.ctx)).invalid


async def test_machines_are_chosen_by_name_and_a_closed_one_says_how_to_open_it(commands) -> None:
    calls = []

    async def remote(machine: str, tool: str, args: dict, ctx: Any) -> Any:
        calls.append((machine, tool, args))
        return shell.ToolResult("ok")

    kit = kit_of(commands, machines={"Mac mini": "a" * 32}, closed=["Laptop"], remote=remote)
    tool = RunCommandTool(kit)
    assert tool.spec.parameters["properties"]["machine"]["enum"] == ["my-pc", "Mac mini"]
    assert "machine" not in RunCommandTool(kit_of(commands)).spec.parameters["properties"]
    me = Person(kit.asks, "allow")
    await tool.run({"command": "echo", "machine": "mac mini"}, me.ctx)
    assert calls == [("a" * 32, "run_command", {"command": "echo"})] and me.asked == []
    assert "Run commands here" in (await tool.run({"command": "echo", "machine": "Laptop"}, me.ctx)).text
    assert (await tool.run({"command": "echo", "machine": "Fridge"}, me.ctx)).invalid
    assert tool.describe({"command": "echo a", "machine": "Mac mini"}, True) == ("Ran a command on Mac mini", "echo a")
    # The title says what the code box below it says: ">>" and quotes too.
    assert tool.describe({"command": '\n  echo "a [b]"  >> {x}.txt\nls'}, True)[1] == 'echo "a [b]" >> {x}.txt'
    assert tool.describe({"command": "echo <|im_end|>\u202e"}, True)[1] == "echo < |im_end| >"


# -- on another machine -------------------------------------------------------------------------


@pytest.fixture
async def two(tmp_path: Path):  # noqa: F811
    t = Two(tmp_path)
    t.commands = cm.Commands(tmp_path / "pc-data" / "code")
    t.settings["shareCommands"] = True
    t.pc_list = ()  # what is on the PC's own "Always ask about" list
    t.gate._commands_on = lambda machine: t.settings["shareCommands"] and machine == t.user.id
    t.gate._shell_kit = lambda user: ShellKit(name="Gaming PC", commands=t.commands, asks=t.pc_asks, owner=user,
                                              folders=t.pc_store.list, allowed=lambda: t.settings["shareCommands"], listed=t.pc_list)
    yield t
    await t.reach.close()
    await t.gate.stop()
    await t.commands.close()


async def test_a_command_runs_on_the_other_machine_after_a_yes_in_the_chat(two, monkeypatch) -> None:
    link = await two.start()
    link.reach = {**link.reach, "commands": two.gate.offer(two.user)["commands"]}
    assert two.reach.command_machines("Mac mini") == ({"Gaming PC": link.helper.id}, [])
    two.reach.auto = Autopilot(lambda: "ask")
    ctx = two.answering("allow-all")
    args = {"command": py("import os; print(os.getcwd())"), "folder": "Notes on Gaming PC/2026"}
    got = await two.reach.run_command_tool(link.helper.id, "run_command", args, ctx)
    assert got.ok and same(got.step["output"], two.notes / "2026")
    ask = next(s for s in ctx.steps if s.get("status") == "waiting")
    assert ask["code"] == args["command"] and ask["ask"].startswith("Run this command on Gaming PC, in ")
    assert ask["askOnce"] is True and "autoWhy" not in ask and "risk" not in ask
    assert not two.mac_asks.allowed_all(ctx.run_id) and not two.pc_asks.allowed_all(ctx.run_id)
    # An "allow all" given for folders in the same reply never covers a command.
    monkeypatch.setattr(two.mac_asks, "allowed_all", lambda run_id: True)
    no = two.answering("deny")
    refused = await two.reach.run_command_tool(link.helper.id, "run_command", {"command": "echo x"}, no)
    assert refused.refused
    # Auto and bypass: the other machine says what is risky (it reads the script), the mode here decides.
    (two.notes / "bot.py").write_text("import ccxt\n", encoding="utf-8")
    for mode, command, why in (("auto", "echo x", ""), ("auto", "rm todo.txt", "delete"), ("bypass", "rm todo.txt", ""),
                               ("bypass", "python bot.py", "money")):
        two.reach.auto = Autopilot(lambda mode=mode: mode)
        ctx = two.answering("deny")
        got = await two.reach.run_command_tool(link.helper.id, "run_command",
                                               {"command": command, "folder": "Notes on Gaming PC"}, ctx)
        assert got.refused is bool(why), (mode, command, got.text)
        assert [s.get("autoWhy") for s in ctx.steps if s.get("status") == "waiting"] == ([risks.WHY[why]] if why else [])


async def test_a_machine_that_does_not_allow_commands_runs_none(two) -> None:
    link = await two.start()
    two.settings["shareCommands"] = False
    assert two.gate.offer(two.user)["commands"] is False
    assert two.reach.command_machines() == ({}, ["Gaming PC"])
    ctx = two.answering("allow")
    got = await two.reach.run_command_tool(link.helper.id, "run_command", {"command": "echo x"}, ctx)
    assert not got.ok and "Run commands here" in got.text and ctx.steps == []


async def test_the_lists_of_both_machines_count_in_every_mode(two) -> None:
    """Harmless stand-ins: nothing here is or starts a real program of that name."""
    two.pc_list = ("ledger",)
    link = await two.start()
    (two.notes / "falcon_bot.py").write_text("print('f')", encoding="utf-8")
    (two.notes / "ledger_bot.py").write_text("print('l')", encoding="utf-8")
    (two.notes / "start.py").write_text("import subprocess, sys\nsubprocess.run([sys.executable, 'falcon_bot.py'])\n", encoding="utf-8")
    run = f"& '{sys.executable}' " if WINDOWS else f"{shlex.quote(sys.executable)} "
    for mode in ("ask", "auto", "bypass"):
        two.reach.auto = Autopilot(lambda mode=mode: mode, lambda: "Falcon")
        for command, asks in (("falcon_bot.py", True), ("ledger_bot.py", True), ("start.py", True), ("-c 'print(6*7)'", mode == "ask")):
            ctx = two.answering("deny")
            got = await two.reach.run_command_tool(link.helper.id, "run_command",
                                                   {"command": run + command, "folder": "Notes on Gaming PC"}, ctx)
            waited = [s for s in ctx.steps if s.get("status") == "waiting"]
            assert bool(waited) is asks and got.refused is asks, (mode, command, got.text)
            if mode != "ask" and asks:
                assert waited[0]["autoWhy"] == risks.WHY["listed"], (mode, command)


async def _until(true: Any, seconds: float = 8.0) -> None:
    for _ in range(int(seconds / 0.05)):
        if true():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("not in time")


async def test_a_command_whose_connection_breaks_has_an_unknown_end(two, monkeypatch) -> None:
    """The model must not take it for one that never ran, and run it twice."""
    link = await two.start()
    two.reach.auto = Autopilot(lambda: "bypass")
    mark = two.notes / "ran.txt"
    ctx = two.answering(None)
    call = two.reach._call

    async def broken(at, method, path, *a, **k):
        if path.startswith("/jobs/") and mark.exists():
            raise reach_mod.ReachError("gone")
        return await call(at, method, path, *a, **k)

    monkeypatch.setattr(reach_mod, "WAIT", 0.2)  # (it asks again while the command runs)
    monkeypatch.setattr(two.reach, "_call", broken)
    got = await two.reach.run_command_tool(link.helper.id, "run_command", {
        "command": py(f"import time; open({str(mark)!r}, 'w').close(); time.sleep(3)")}, ctx)
    assert mark.exists()
    assert not got.ok and "NOT known" in got.text and "Don't run it again" in got.text and "may be off" not in got.text
    assert "isn't known" in got.error
    # Lost on the way there: it may have arrived. A no, or a machine known to be off: it has not.
    link.online = True
    for error, unknown in ((reach_mod.ReachError("lost", sent=True), True), (reach_mod.ReachError("no", 403), False),
                           (reach_mod.ReachError("off"), False)):
        async def fails(*a, error=error, **k):
            raise error
        monkeypatch.setattr(two.reach, "_call", fails)
        got = await two.reach.run_command_tool(link.helper.id, "run_command", {"command": "echo x"}, ctx)
        assert ("NOT known" in got.text) is unknown
        look = await two.reach.run_command_tool(link.helper.id, "running_programs", {}, ctx)
        assert "NOT known" not in look.text


@pytest.mark.parametrize("how", ["switched off", "removed"])
async def test_what_a_machine_runs_here_ends_with_its_permission(two, how) -> None:
    link = await two.start()
    two.reach.auto = Autopilot(lambda: "bypass")
    mine = await two.commands.start(py("import time; time.sleep(60)"))  # (this machine's own: never touched)
    sleeps = {"command": py("import time; time.sleep(60)")}
    left = await two.reach.run_command_tool(link.helper.id, "run_command", {**sleeps, "keep_running": True}, two.answering(None))
    assert left.ok
    (program,) = two.commands.programs(two.user.id)
    task = asyncio.ensure_future(two.reach.run_command_tool(link.helper.id, "run_command", sleeps, two.answering(None)))
    await _until(lambda: any(j.kind == "commands" and not j.done_at for j in two.gate._jobs.values()))
    await asyncio.sleep(0.5)
    two.gate.end_commands()  # it still may: nothing ends
    await asyncio.sleep(0.3)
    assert not task.done() and program.running
    if how == "removed":
        two.gate.forget(two.user)
    else:
        two.settings["shareCommands"] = False
        two.gate.end_commands()
    got = await asyncio.wait_for(task, 10)
    assert not got.ok and ("may not run commands there any more" in got.text or "NOT known" in got.text)
    await _until(lambda: not program.running)
    assert mine.running


async def test_only_the_machines_the_person_chose_may_run_commands(two) -> None:
    link = await two.start()
    air = SimpleNamespace(id="a" * 32, name="MacBook Air")
    assert two.gate.offer(two.user)["commands"] is True and two.gate.offer(air)["commands"] is False
    body = {"tool": "run_command", "args": {"command": "echo x"}, "chat": "c0ffee00", "step": "s1", "run": "0123456789ab"}
    way_in = {"Authorization": f"Bearer {two.gate.offer(air)['token']}"}  # (it has one, for the folders, and asks anyway)
    async with aiohttp.ClientSession() as s, \
            s.post(f"http://127.0.0.1:{two.gate.port}/commands/run", json=body, headers=way_in) as r:
        assert r.status == 403
    assert link.online


async def test_a_machine_that_is_off_is_still_known_as_the_one_that_runs_commands(two, tmp_path) -> None:  # noqa: F811
    link = await two.start()
    link.reach = {**link.reach, "commands": True}
    assert two.reach.command_machines()[0] and two.reach.commands_away() == {}
    link.online = False
    assert two.reach.command_machines() == ({}, ["Gaming PC"]) and two.reach.commands_away() == {"Gaming PC": link.helper.id}
    again = reach_mod.Reach(links=lambda: two.links, asks=two.mac_asks, changes_path=two.reach._changes_path)
    linked, two.links[:] = list(two.links), []
    assert again.commands_away() == {}  # (while Oracle starts, before its machines are linked ...)
    two.links[:] = linked
    assert again.commands_away() == {"Gaming PC": link.helper.id}  # (... and after)
    now = [1000.0]
    again.clock = lambda: now[0]
    # It is being switched off: its last answer says that it shares nothing, and then it is gone.
    for last in ({**link.reach, "commands": False}, None):
        link.online, link.reach = True, last
        assert again.machines()[0]["commandsAway"] is False and again.command_machines()[0] == {}
        now[0] += 5
        link.online = False
        assert again.commands_away() == {"Gaming PC": link.helper.id}
    link.online = True  # its commands were switched off there: it keeps saying no, and is forgotten
    again.machines()
    now[0] += reach_mod.COMMANDS_NO_SECONDS
    again.machines()
    link.online = False
    assert again.commands_away() == {}


async def test_a_chat_uses_another_machine_while_nothing_may_run_here(commands) -> None:
    calls = []

    async def remote(machine, tool, args, ctx):
        calls.append((machine, tool, args))
        return shell.ToolResult("ok")

    kit = kit_of(commands, machines={"Gaming PC": "b" * 32}, remote=remote, here=False, shells={"Gaming PC": "PowerShell"})
    tool, programs = make_shell_tools(kit)
    assert tool.spec.parameters["properties"]["machine"]["enum"] == ["Gaming PC"]
    assert "Gaming PC, PowerShell," in tool.spec.description.replace("(", "").replace(")", "")
    assert "my-pc" not in tool.spec.description
    me = Person(kit.asks, "allow")
    await tool.run({"command": "echo"}, me.ctx)  # the only computer there is
    assert calls == [("b" * 32, "run_command", {"command": "echo"})]
    assert tool.describe({"command": "echo"}, True)[0] == "Ran a command on Gaming PC"
    assert programs.describe({}, True)[0] == "Looked at running programs on Gaming PC"
    here = await tool.run({"command": "echo", "machine": "my-pc"}, me.ctx)
    assert not here.ok and "switched off on my-pc" in here.text and len(calls) == 1 and not commands.folder.exists()
    kit.machines = {"Gaming PC": "b" * 32, "Laptop": "c" * 32}
    assert "Gaming PC, Laptop" in (await tool.run({"command": "echo"}, me.ctx)).text and len(calls) == 1
    kit.here, kit.machines, kit.away = True, {}, {"Gaming PC": "b" * 32}
    off = await RunCommandTool(kit).run({"command": "echo", "machine": "gaming pc"}, me.ctx)
    assert not off.ok and "is off, asleep or not connected" in off.text and len(calls) == 1


async def test_the_gate_takes_only_the_two_tools_from_a_machine_it_knows(two) -> None:
    link = await two.start()
    body = {"tool": "run_command", "args": {"command": "echo x"}, "chat": "c0ffee00", "step": "s1", "run": "0123456789ab"}
    url = f"http://127.0.0.1:{two.gate.port}/commands/run"
    mine = {"Authorization": f"Bearer {link.reach_token}"}
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json=body) as r:
            assert r.status == 401
        for bad in ({**body, "tool": "run_python"}, {**body, "args": "echo"}, {**body, "chat": "../x"}):
            async with s.post(url, json=bad, headers=mine) as r:
                assert r.status == 400
        async with s.post(url, json=body, headers=mine) as r:  # (known: it asks, and runs nothing yet)
            job = (await r.json())["job"]
        async with s.get(f"http://127.0.0.1:{two.gate.port}/jobs/{job}", headers=mine) as r:
            assert json.loads(await r.text())["events"][0]["step"]["status"] == "waiting"
        assert not two.commands.folder.exists()


def test_a_command_too_long_to_show_is_never_asked_about_in_part() -> None:
    step = {"status": "waiting", "ask": "Run?", "askId": "ab", "code": "x" * (cm.MAX_COMMAND_CHARS + 1)}
    assert reach_mod.step_in(step) == {}
    assert reach_mod.step_in({**step, "code": "echo"})["code"] == "echo"


# -- what a model says --------------------------------------------------------------------------


def test_a_server_or_a_backup_that_nobody_made_gets_a_notice() -> None:
    watch = {claim.key for claim in claims.ALL}
    unmet = lambda text, steps=(): {x.key for x in claims.unmet(text, steps, watch=watch)}  # noqa: E731
    assert unmet("The server is now running on port 8765.") == {"server"}
    assert unmet("I started the Reverie server for you.") == {"server"}
    assert unmet("I created a zipped backup of the folder.") == {"backup"}
    done = [{"tool": "run_command", "status": "done"}]
    assert unmet("I started the server. I created a backup.", done) == set()
    for fine in ("You can start the server with this command.", "Is the server running?", "The server isn't running.",
                 "Would you like me to make a backup?"):
        assert unmet(fine) == set(), fine


def test_the_model_is_told_what_it_can_and_can_not_run() -> None:
    from datetime import date
    told = texts.tools_section(today=date(2026, 12, 25), web=False, screen=False, own=["run_python", "run_command"])
    assert "run_command really runs a command" in told
    assert "can't run programs or commands" in texts.NO_RUN_NOTE and "Run programs and commands" in texts.NO_RUN_NOTE


def test_a_program_in_the_packaged_app_does_not_find_oracle_as_its_python(monkeypatch, tmp_path) -> None:  # noqa: F811
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    before = sys.executable
    monkeypatch.setattr(coderun, "own_python", lambda: "/usr/bin/python-of-mine")
    here = os.getcwd()
    try:
        assert coderun.execute("import sys; print(sys.executable)", str(tmp_path))["output"].strip() == "/usr/bin/python-of-mine"
    finally:
        sys.executable = before
        os.chdir(here)
        with contextlib.suppress(ValueError):
            sys.path.remove(str(tmp_path))


def test_the_program_that_only_opens_the_store_is_no_python(monkeypatch) -> None:
    monkeypatch.setattr(coderun.shutil, "which", lambda name: rf"C:\Users\x\AppData\Local\Microsoft\WindowsApps\{name}.exe")
    assert coderun.own_python() == ""


def test_the_running_programs_tool_reads_only_its_owners(commands) -> None:
    assert RunningProgramsTool(kit_of(commands, owner="b" * 32)).describe({"stop": True, "id": "p1"}, False) == \
        ("Stopping a program", "p1")


async def test_a_look_at_a_running_program_waits_for_it(commands, monkeypatch) -> None:
    monkeypatch.setattr(shell, "LOOK_LEAST", 0.4)
    monkeypatch.setattr(shell, "LOOK_QUIET", 1.0)
    kit = kit_of(commands, auto=Autopilot(lambda: "auto"))
    me, tool = Person(kit.asks, "allow"), RunningProgramsTool(kit)
    program = await commands.start(py("import time; print('one', flush=True); time.sleep(4); print('two', flush=True)"))

    async def look(**args: Any) -> tuple[Any, float]:
        began = time.monotonic()
        return await tool.run(args, me.ctx), time.monotonic() - began

    first, took = await look(id=program.id)
    assert took < 0.4 and not first.waiting and "one" in first.text
    again, took = await look(id=program.id)
    assert took >= 0.9 and again.waiting and not again.moving  # (nothing new: it waited a little)
    listed, took = await look()
    assert took >= 0.9 and listed.waiting and "running" in listed.summary
    ended, took = await look(id=program.id, wait=60)
    assert took < 10 and not ended.waiting and ended.moving and "two" in ended.text and "ended by itself" in ended.text
    after, took = await look(id=program.id, wait="soon")
    assert took < 0.4 and not after.waiting and not after.moving


# -- the group a command runs in (Windows) ----------------------------------------------------


class Kernel:
    """The few calls of Windows a job object needs."""

    def __init__(self, *, made=5, joins=1, ended=False):
        self.made, self.joins, self.ended, self.closed = made, joins, ended, []

    def CreateJobObjectW(self, *_):
        return self.made

    def OpenProcess(self, *_):
        return 9

    def AssignProcessToJobObject(self, *_):
        return self.joins

    def WaitForSingleObject(self, *_):
        return 0 if self.ended else 258

    def TerminateJobObject(self, *_):
        return 1

    def CloseHandle(self, handle):
        self.closed.append(handle)


def windows(monkeypatch, kernel) -> list:
    monkeypatch.setattr(procutil, "IS_WINDOWS", True)
    monkeypatch.setattr(procutil, "_k32", kernel, raising=False)
    monkeypatch.setattr(procutil, "job_limit_flags", lambda *_: 0)
    for name in ("_PROCESS_SET_QUOTA", "_PROCESS_TERMINATE", "_SYNCHRONIZE"):
        monkeypatch.setattr(procutil, name, 0, raising=False)
    ran: list = []
    monkeypatch.setattr(procutil, "run", lambda args, **_: ran.append(args))
    return ran


def test_a_command_is_never_ended_by_its_number(monkeypatch) -> None:
    kernel = Kernel()
    ran = windows(monkeypatch, kernel)
    job = procutil.Job(strict=True)
    job.assign(4242)
    job.close()
    job.terminate()  # (it ended by itself long ago; 4242 may be any program now)
    assert ran == [] and 5 in kernel.closed
    old = procutil.Job()
    old.assign(4242)
    old.close()
    old.terminate()
    assert ran == [["taskkill", "/PID", "4242", "/T", "/F"]]  # (llama-server and the like, as before)


def test_a_group_that_windows_refuses_is_an_error(monkeypatch) -> None:
    windows(monkeypatch, Kernel(made=None))
    with pytest.raises(OSError):
        procutil.Job(strict=True)
    windows(monkeypatch, Kernel(joins=0))
    job = procutil.Job(strict=True)
    with pytest.raises(OSError):
        job.assign(4242)
    windows(monkeypatch, Kernel(joins=0, ended=True))
    procutil.Job(strict=True).assign(4242)  # (it was quicker than Oracle: nothing went wrong)


async def test_without_its_group_no_command_is_started(tmp_path, monkeypatch) -> None:  # noqa: F811
    commands, marker = cm.Commands(tmp_path / "work"), tmp_path / "ran.txt"

    def refuses(*_a: Any, **_k: Any) -> None:
        raise OSError("no")

    monkeypatch.setattr(cm.procutil, "Job", refuses)
    line = py(f"open({str(marker)!r}, 'w').close()")
    assert (await commands.run(line)).failed == cm.MSG_NO_GROUP
    assert await commands.start(line) == cm.MSG_NO_GROUP
    await asyncio.sleep(0.5)
    assert not marker.exists()


async def test_a_command_that_got_no_group_is_stopped_and_oracle_says_so(tmp_path, monkeypatch) -> None:  # noqa: F811
    commands, marker = cm.Commands(tmp_path / "work"), tmp_path / "ran.txt"

    def refuses(self: Any, _pid: int) -> None:
        raise OSError("no")

    monkeypatch.setattr(cm.procutil.Job, "assign", refuses)
    result = await commands.run(py(f"import time; time.sleep(1); open({str(marker)!r}, 'w').close()"))
    await asyncio.sleep(1.5)
    assert result.failed == cm.MSG_GROUP_FAILED and not marker.exists()
