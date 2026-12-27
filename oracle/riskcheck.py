"""Looking at a program or a command before it runs, however long it is (Oracle 3.11.1).

``oracle.risks.program`` reads a program with many patterns. For some long texts that takes minutes,
and Python can do nothing else meanwhile: Oracle would stand still. So a longer program is looked at
in a process of its own, this very program in its ``--check-program`` mode, which is stopped when its
time is up.

What can't be answered in time, or at all, counts as ``"hidden"``: the person is asked, in every mode.
A program is never let through because it was too long to look at.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

from oracle import procutil, risks, starts

log = logging.getLogger(__name__)

__all__ = ["CHECK_SECONDS", "FLAG", "SHORT_CHARS", "SHORT_LINES", "command", "main", "program", "sweep"]

FLAG = "--check-program"  # keep in step with oracle.main.CHECK_FLAG
SHORT_CHARS = 4_000  # up to here a program is looked at in Oracle itself: that takes no time
SHORT_LINES = 150
CHECK_SECONDS = 30.0  # then the look is stopped, and the person is asked
STARTS_SECONDS = 15.0  # of them for the files a long program leads to (``starts.SECONDS`` for a short one)
CHECK_MEMORY = 1024 * 1024 * 1024  # bytes (Windows)
UNSEEN = "hidden"
_KINDS = {"program": risks.program, "command": risks.command}
PLACE = "oracle-check-"  # how the folder of one look begins, in the computer's temporary folder
LEFT_SECONDS = 600.0  # older than this, no look is still using it


async def program(code: str, folder: str = "", *, listed: Sequence[str] = (), timeout: float = CHECK_SECONDS,
                  command: Sequence[str] | None = None) -> str:
    """``risks.program(code, folder, listed=listed)`` without holding Oracle up. ``command`` replaces
    the program and its first arguments (tests). Cancelling the call ends the process."""
    return await _look("program", code, folder, listed, timeout, command)


async def command(text: str, folder: str = "", *, listed: Sequence[str] = (), timeout: float = CHECK_SECONDS) -> str:
    """The same for ``risks.command``: a command can carry the text of a whole file."""
    return await _look("command", text, folder, listed, timeout, None)


async def _look(kind: str, code: str, folder: str, listed: Sequence[str], timeout: float, command: Sequence[str] | None) -> str:
    if len(code) <= SHORT_CHARS and code.count("\n") < SHORT_LINES:
        return await asyncio.to_thread(_KINDS[kind], code, folder, listed=listed)
    try:
        place = Path(await asyncio.to_thread(tempfile.mkdtemp, "", PLACE))
    except OSError:
        return UNSEEN
    try:
        return await _in_child(place, kind, code, folder, listed, timeout, command)
    except (OSError, ValueError):
        log.warning("Couldn't look at a long %s", kind, exc_info=True)
        return UNSEEN
    finally:
        await asyncio.shield(asyncio.to_thread(shutil.rmtree, place, True))


def sweep(root: Path | None = None) -> int:
    """Remove the folders of looks that ended when Oracle was killed (the program's text is in them).
    Only this user's own, and none a look may still be using. The number removed. Blocking."""
    root = Path(tempfile.gettempdir()) if root is None else root
    removed = 0
    try:
        entries = [e for e in os.scandir(root) if e.name.startswith(PLACE)]
    except OSError:
        return 0
    for entry in entries:
        with contextlib.suppress(OSError):
            info = entry.stat(follow_symlinks=False)
            mine = not hasattr(os, "getuid") or info.st_uid == os.getuid()
            if entry.is_dir(follow_symlinks=False) and mine and time.time() - info.st_mtime > LEFT_SECONDS:
                shutil.rmtree(entry.path)
                removed += 1
    return removed


async def _in_child(place: Path, kind: str, code: str, folder: str, listed: Sequence[str], timeout: float,
                    command: Sequence[str] | None) -> str:
    question, result = place / "question.json", place / "result.json"
    asked = json.dumps({"kind": kind, "code": code, "folder": folder, "listed": list(listed)})
    await asyncio.to_thread(question.write_text, asked, encoding="utf-8")
    proc = await asyncio.create_subprocess_exec(
        *(command if command is not None else _child_command()), str(question), str(result),
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        env=_child_env(), **procutil.hidden_kwargs())
    job = procutil.Job(kill_on_close=True, memory_limit=CHECK_MEMORY)
    try:
        try:
            job.assign(proc.pid)
        except Exception:  # noqa: BLE001 - it still runs; the time limit still holds
            log.warning("Couldn't put the program that looks at programs into its job object", exc_info=True)
        try:
            ended = await asyncio.wait_for(procutil.wait_exit(proc), timeout)
        except asyncio.TimeoutError:
            return UNSEEN
        return await asyncio.to_thread(_read_result, result) if ended == 0 else UNSEEN
    finally:
        if proc.returncode is None:  # too slow, or the call was cancelled
            with contextlib.suppress(Exception):
                job.terminate()
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
            with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError, OSError):
                await asyncio.wait_for(procutil.wait_exit(proc), 5)
        job.close()


def _read_result(path: Path) -> str:
    """The risk the child found. Anything but a word ``risks`` knows, or "", counts as unseen."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return UNSEEN
    risk = raw.get("risk") if isinstance(raw, dict) else None
    return risk if isinstance(risk, str) and (risk == "" or risk in risks.WHY) else UNSEEN


def _child_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, FLAG]
    return [sys.executable, "-m", "oracle", FLAG]


def _child_env() -> dict[str, str] | None:
    """From source, the child must find the ``oracle`` package wherever Oracle was started."""
    if getattr(sys, "frozen", False):
        return None
    root = str(Path(__file__).resolve().parent.parent)
    return {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (root, os.environ.get("PYTHONPATH"))))}


def main(argv: Sequence[str]) -> int:
    """The one-shot mode ``--check-program <question.json> <result.json>``. It runs nothing of the
    program. Exit code 0 when the result was written, 2 for a wrong command line, 1 for anything else."""
    try:
        args = list(argv)
        if args[:1] == [FLAG]:
            args = args[1:]
        if len(args) != 2:
            return 2
        if hasattr(signal, "SIGALRM"):  # (when Oracle was killed, nobody else ends this. Python's own
            signal.signal(signal.SIGALRM, signal.SIG_DFL)  # handlers can't run in the middle of a long search.)
            signal.alarm(int(CHECK_SECONDS) + 5)
        asked = json.loads(Path(args[0]).read_text(encoding="utf-8"))
        starts.SECONDS = STARTS_SECONDS
        risk = _KINDS[asked.get("kind", "program")](asked["code"], asked["folder"], listed=tuple(asked["listed"]))
        Path(args[1]).write_text(json.dumps({"risk": risk}), encoding="utf-8")
        return 0
    except BaseException:  # noqa: BLE001 - also MemoryError and a stop from outside: just end
        return 1
