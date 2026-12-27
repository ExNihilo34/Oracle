"""Running a command in the computer's terminal for a model (Oracle 3.7).

``run_python`` (``oracle.coderun``) is for sums and data. This module is for work on the computer
itself: making a zipped backup, starting a build, looking at what is installed, starting a small
server. A command runs in the shell the computer comes with: PowerShell on Windows, zsh on a Mac.
The person sees the whole command, on which computer and in which folder it runs. Whether they are
asked first depends on the mode they chose (``oracle.tools.shell``, ``oracle.autopilot``).

``Commands`` runs them, in two ways:

* ``run``: a command that ends by itself. What it printed and its exit code come back. It is
  stopped, with everything it started, when its time is up or the reply is stopped.
* ``start``: a program that keeps running, such as a server. It stays on the list (``programs``)
  with the last of what it printed until it ends, is stopped (``stop``), or Oracle closes.

Nothing is ever left behind: on Windows each command is in a job that ends with Oracle, elsewhere
it has a process group of its own, which is ended.

An honest limit, as with programs: this is not a sandbox. A command can do whatever the person who
runs Oracle can do. That is why every one is shown, and why the risky ones are asked about.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import logging
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from oracle import procutil

log = logging.getLogger(__name__)

__all__ = ["Commands", "CommandResult", "Program", "shell_name"]

MAX_COMMAND_CHARS = 100_000  # a whole file can be written with one command (6,000 and 150 lines up to Oracle 3.12.0)
# What the systems take: Windows a command line of 32,767 characters with every quote written as two, Linux 131,072
# bytes for one argument, macOS more than that.
MAX_WINDOWS_LINE = 32_000
MAX_UNIX_BYTES = 120_000
WINDOWS_ROOM = 25_000  # what a model is told for PowerShell, which leaves room for the quotes
COMMAND_SECONDS = 600.0  # then a command that should end by itself is stopped
HEAD_CHARS, TAIL_CHARS = 12_000, 12_000  # what is kept of the output of a command
MAX_RUNNING = 8  # programs that keep running
KEEP_ENDED = 12  # ended ones that stay on the list
FIRST_LOOK = 2.5  # a started program is watched this long, so one that fails at once is told at once
GRACE = 3.0  # between asking a program to end and ending it
CUT = "\n[… {n:,} characters left out …]\n"

MSG_CANT_START = "The command couldn't be started on this computer."
MSG_NO_GROUP = ("The command wasn't run: Windows didn't set up the group that Oracle needs to end a command and "
                "everything it starts. Trying again, or restarting the computer, may help.")
MSG_GROUP_FAILED = ("Oracle stopped the command right after its start: Windows didn't put it into the group that Oracle "
                    "needs to end it and everything it starts. Check whether it did something before you run it again.")
MSG_NO_FOLDER = "That folder doesn't exist on this computer."
MSG_TOO_MANY = f"{MAX_RUNNING} programs are running already. One has to be stopped first."

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def shell_name(platform: str = sys.platform) -> str:
    """The shell as the model and the person know it."""
    return "PowerShell" if platform == "win32" else "zsh" if platform == "darwin" else "bash"


def shell_args(command: str, platform: str = sys.platform) -> list[str]:
    """How ``command`` is started. On Windows one line in front makes what it prints readable
    (UTF-8), and one behind passes a program's own exit code on; neither changes what it does."""
    if platform == "win32":
        shell = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                             "powershell.exe")
        text = ("try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false } catch {}; "
                "$ProgressPreference = 'SilentlyContinue'\n" + command + "\nif ($LASTEXITCODE) { exit $LASTEXITCODE }")
        return [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", text]
    if platform == "darwin":
        return ["/bin/zsh", "-l", "-c", command]  # (-l: finds what the person installed, e.g. with Homebrew)
    return ["/bin/bash", "-c", command]


def fits(command: str, platform: str = sys.platform) -> bool:
    """Is it short enough for this computer to start it?"""
    if len(command) > MAX_COMMAND_CHARS:
        return False
    if platform == "win32":
        return len(subprocess.list2cmdline(shell_args(command, platform))) <= MAX_WINDOWS_LINE
    return len(command.encode("utf-8", "replace")) <= MAX_UNIX_BYTES


def _in_the_older_set(error: UnicodeError) -> tuple[str, int]:
    if not isinstance(error, UnicodeDecodeError):
        raise error
    return error.object[error.start:error.end].decode("mbcs" if sys.platform == "win32" else "cp1252", "replace"), error.end


codecs.register_error("oracle-older-set", _in_the_older_set)


def decoder(platform: str = sys.platform) -> codecs.IncrementalDecoder:
    """Reads what a command prints, piece by piece: UTF-8, and on Windows what isn't UTF-8 in the PC's
    older character set. ``hostname``, ``attrib``, ``tree`` and ``certutil`` write that whatever the console
    is set to, and a file name with a letter lost can't be found again."""
    return codecs.getincrementaldecoder("utf-8")("oracle-older-set" if platform == "win32" else "replace")


def child_env() -> dict[str, str]:
    """The environment without what is Oracle's own: its settings and tokens, and what a packaged
    program tells its own parts."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("ORACLE_", "_PYI_", "_MEIPASS")) and k.upper() not in ("PYTHONHOME", "PYTHONPATH")}
    if getattr(sys, "frozen", False):
        for name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            before = env.pop(name + "_ORIG", None)
            env.pop(name, None)
            if before:
                env[name] = before
    env["PYTHONUNBUFFERED"] = "1"  # (a Python server's lines are seen as they come)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


class Output:
    """What a command printed: the first and the last characters, the rest is counted and dropped,
    so a program that prints for days doesn't fill the memory."""

    def __init__(self, head: int = HEAD_CHARS, tail: int = TAIL_CHARS) -> None:
        self._room, self._tail_room = head, tail
        self._head, self._tail, self.dropped = "", "", 0
        self.total = 0  # characters printed so far

    def add(self, text: str) -> None:
        self.total += len(text)
        take = text[:self._room - len(self._head)]
        self._head += take
        joined = self._tail + text[len(take):]
        if len(joined) > self._tail_room:
            self.dropped += len(joined) - self._tail_room
            joined = joined[-self._tail_room:]
        self._tail = joined

    def text(self) -> str:
        raw = self._head + (CUT.format(n=self.dropped) if self.dropped else "") + self._tail
        return _CONTROL.sub("", _ANSI.sub("", raw).replace("\r\n", "\n").replace("\r", "\n")).strip("\n")


@dataclass
class CommandResult:
    """How a command ended."""

    output: str = ""
    code: int | None = None  # its exit code
    timed_out: bool = False
    failed: str = ""  # it couldn't be started: the sentence that says why

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out and not self.failed


@dataclass
class Program:
    """A program that keeps running."""

    id: str
    command: str
    folder: str
    owner: str = ""  # the paired machine it was started for ("" = this one)
    chat_id: str = ""
    started: float = field(default_factory=time.time)
    ended: float = 0.0
    code: int | None = None
    stopped: bool = False  # ended because somebody asked for it
    output: Output = field(default_factory=Output)
    seen: int = -1  # ``output.total`` when a model last looked (-1: it hasn't)

    @property
    def running(self) -> bool:
        return not self.ended

    def view(self) -> dict[str, Any]:
        """For the apps (GET /api/programs)."""
        return {"id": self.id, "command": self.command, "folder": self.folder, "chatId": self.chat_id,
                "running": self.running, "started": self.started, "ended": self.ended or None, "code": self.code,
                "stopped": self.stopped}


class _Child:
    """One started command with everything it starts."""

    def __init__(self, proc: asyncio.subprocess.Process, job: procutil.Job | None, output: Output) -> None:
        self.proc, self.job = proc, job
        self.reader = asyncio.ensure_future(self._read(output))

    async def _read(self, output: Output) -> None:
        reads = decoder()
        stream = self.proc.stdout
        while stream is not None:
            data = await stream.read(65_536)
            if not data:
                break
            output.add(reads.decode(data))
        output.add(reads.decode(b"", True))  # (the beginning of a letter that never came)

    async def wait(self) -> int | None:
        await procutil.wait_exit(self.proc)
        return self.proc.returncode

    async def finish(self) -> None:
        """The command itself has ended (or must): end what it left behind and read the rest."""
        self._signal(hard=True)
        with contextlib.suppress(asyncio.TimeoutError, OSError):
            await asyncio.wait_for(procutil.wait_exit(self.proc), 5)
        done, _ = await asyncio.wait({self.reader}, timeout=2)
        if not done:
            self.reader.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self.reader
        if self.job is not None:
            self.job.close()
            self.job = None

    async def end(self) -> None:
        """Stop it: ask first where that is possible, so a server can close its files."""
        if self.proc.returncode is None and self._signal(hard=False):
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(procutil.wait_exit(self.proc), GRACE)
        await self.finish()

    def _signal(self, *, hard: bool) -> bool:
        if procutil.IS_WINDOWS:
            if not hard:
                return False  # (a hidden program can't be asked reliably)
            if self.job is not None:
                with contextlib.suppress(Exception):
                    self.job.terminate()
            with contextlib.suppress(ProcessLookupError, OSError):
                if self.proc.returncode is None:
                    self.proc.kill()
            return True
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self.proc.pid, signal.SIGKILL if hard else signal.SIGTERM)  # (its own group: start_new_session)
            return True
        return False


class Commands:
    """Runs commands on this computer. ``folder``: where one runs when no folder is named (made
    when it is missing). ``on_change()``: the list of programs changed."""

    def __init__(self, folder: Path, on_change: Callable[[], None] = lambda: None, *,
                 seconds: float = COMMAND_SECONDS, first_look: float = FIRST_LOOK) -> None:
        self.folder = Path(folder)
        self._on_change = on_change
        self.seconds, self._first_look = seconds, first_look
        self._programs: dict[str, Program] = {}
        self._children: dict[str, _Child] = {}
        self._watchers: dict[str, asyncio.Task] = {}
        self._starting = 0
        self._n = 0

    async def _open(self, command: str, folder: str, output: Output) -> _Child | str:
        """Start it, or say why not."""
        where = Path(folder) if folder else self.folder
        job: procutil.Job | None = None
        try:
            if not folder:
                await asyncio.to_thread(where.mkdir, parents=True, exist_ok=True)
            elif not await asyncio.to_thread(where.is_dir):
                return MSG_NO_FOLDER
            try:
                job = procutil.Job(kill_on_close=True, strict=True)
            except OSError:
                log.warning("A command wasn't started: no job object", exc_info=True)
                return MSG_NO_GROUP
            proc = await asyncio.create_subprocess_exec(
                *shell_args(command), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT, cwd=str(where), env=child_env(), **procutil.hidden_kwargs())
        except (OSError, ValueError) as exc:
            log.warning("A command couldn't be started (%s).", type(exc).__name__)
            if job is not None:
                job.close()
            return MSG_CANT_START
        try:
            job.assign(proc.pid)
        except Exception:  # noqa: BLE001 - without its job, what it starts can't be ended with it: don't run it
            log.warning("A command couldn't be put into its job object", exc_info=True)
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
            job.close()
            return MSG_GROUP_FAILED
        return _Child(proc, job, output)

    async def run(self, command: str, folder: str = "") -> CommandResult:
        """Run a command that ends by itself. Cancelling the call stops it."""
        output = Output()
        child = await self._open(command, folder, output)
        if isinstance(child, str):
            return CommandResult(failed=child)
        timed_out = False
        code: int | None = None
        try:
            code = await asyncio.wait_for(child.wait(), self.seconds)
        except asyncio.TimeoutError:
            timed_out = True
        finally:
            await asyncio.shield(child.finish())
        return CommandResult(output=output.text(), code=None if timed_out else code, timed_out=timed_out)

    async def start(self, command: str, folder: str = "", *, owner: str = "", chat_id: str = "") -> Program | str:
        """Start a program that keeps running; a sentence when that didn't work."""
        if self._starting + sum(p.running for p in self._programs.values()) >= MAX_RUNNING:
            return MSG_TOO_MANY
        self._starting += 1
        try:
            output = Output(head=2_000)
            child = await self._open(command, folder, output)
            if isinstance(child, str):
                return child
            self._n += 1
            program = Program(id=f"p{self._n}", command=command, folder=folder or str(self.folder), owner=owner,
                              chat_id=chat_id, output=output)
            self._programs[program.id] = program
            self._children[program.id] = child
            watcher = self._watchers[program.id] = asyncio.ensure_future(self._watch(program, child))
        finally:
            self._starting -= 1
        self._forget_old()
        self._on_change()
        await asyncio.wait({watcher}, timeout=self._first_look)
        return program

    async def _watch(self, program: Program, child: _Child) -> None:
        code = await child.wait()
        if program.id not in self._children:
            return  # (``stop`` is ending it)
        self._children.pop(program.id, None)
        await child.finish()
        self._ended(program, code)

    def _ended(self, program: Program, code: int | None) -> None:
        program.code, program.ended = code, time.time()
        self._watchers.pop(program.id, None)
        self._on_change()

    def _forget_old(self) -> None:
        over = [p.id for p in self._programs.values() if not p.running][:-KEEP_ENDED]
        for pid in over:
            del self._programs[pid]

    def programs(self, owner: str | None = None) -> list[Program]:
        """The programs, the newest last. ``owner``: only those started for that machine."""
        return [p for p in self._programs.values() if owner is None or p.owner == owner]

    def get(self, program_id: str, owner: str | None = None) -> Program | None:
        found = self._programs.get(program_id)
        return found if found is not None and (owner is None or found.owner == owner) else None

    async def stop(self, program_id: str) -> Program | None:
        """Stop a program and everything it started; None when there is no such program."""
        program = self._programs.get(program_id)
        child = self._children.pop(program_id, None)
        if program is None or child is None:
            return program
        program.stopped = True
        await asyncio.shield(child.end())
        self._ended(program, child.proc.returncode)
        return program

    async def close(self) -> None:
        """Oracle closes: every program ends."""
        await asyncio.gather(*(self.stop(pid) for pid in list(self._children)), return_exceptions=True)
