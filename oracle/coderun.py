"""Running a short Python program for the model (Oracle 2.6).

A model can only write text. With the ``run_python`` tool (``oracle.tools.own``) it can ask for
a program to be run: to calculate something exactly, to work through data, or to make a file.
The person sees the program and is asked first, unless the mode they chose goes ahead (``oracle.autopilot``).

This module is what happens after the OK:

* ``run_code`` writes the program to a file of its own and starts a second process for it: this
  very program in its ``--run-code`` mode (``main`` below), so the Python that runs the model's
  program is the one Oracle was built with, with its standard library, and nothing has to be
  installed. The process starts hidden, at low priority, in a job that ends with Oracle and
  limits its memory, with nothing to read from the keyboard, and it is killed when its time is
  up or the reply is stopped.
* The program's working folder is Oracle's ``code`` folder (``Paths.code_dir``): files it makes
  with a plain name land there, and ``run_code`` reports which files are new or changed.
* What the program prints, and the error it ended with, come back as text through a file. A
  program that is stopped because its time is up still gives what it had printed until then
  (the child writes that down just before the end).

An honest limit: this is not a sandbox. The program runs as the person who runs Oracle and can
do what any program they start can do (read and write their files, use the network). That is
why every run is shown on its step, and why the person is asked first until they choose otherwise.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import io
import json
import linecache
import logging
import os
import shutil
import sys
import tempfile
import threading
import traceback
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from oracle import procutil

log = logging.getLogger(__name__)

__all__ = ["CODE_MEMORY", "CODE_SECONDS", "FLAG", "MAX_CODE_CHARS", "MAX_OUTPUT_CHARS", "STDLIB_MODULES",
           "STDLIB_PACKAGES", "CodeResult", "child_command",
           "main", "run_code"]

FLAG = "--run-code"  # keep in step with oracle.main.CODE_FLAG
CODE_SECONDS = 120.0  # then the program is stopped
CODE_MEMORY = 2 * 1024 * 1024 * 1024  # bytes the program may use (Windows)
# How long a program may be is up to the model: what fits its context can be run, and the question shows all
# of it. This only keeps a runaway one out of the chat's file; as much as one write_file may write.
MAX_CODE_CHARS = 1_000_000
MAX_OUTPUT_CHARS = 20_000  # of what the program printed: the beginning and the end are kept
MAX_FILES_SEEN = 2_000  # entries of the working folder that are compared before and after
MAX_FILES_TOLD = 20
PROGRAM_NAME = "program.py"  # what the program is called in an error's traceback
LAST_WORDS_SECONDS = 2.0  # this long before its time is up, the child writes down what the program printed so far
CUT_LINE = "\n[… {n:,} characters left out …]\n"


@dataclass
class CodeResult:
    """How a run ended."""

    output: str = ""  # what the program printed (standard output and error output, in order)
    error: str = ""  # the error it ended with (the last lines of the traceback); "" when it ended well
    timed_out: bool = False  # it ran longer than its time and was stopped
    failed: str = ""  # Oracle couldn't run it at all: the sentence that says why
    # (``output`` of a run that timed out: what it had printed LAST_WORDS_SECONDS before the end)
    files: list[str] = field(default_factory=list)  # files in the working folder that are new or changed
    truncated: bool = False  # the output was longer than MAX_OUTPUT_CHARS

    @property
    def ok(self) -> bool:
        return not (self.error or self.timed_out or self.failed)


# ---------------------------------------------------------------------------
# The child: ``--run-code <program.py> <result.json> <working folder>``
# ---------------------------------------------------------------------------


class _Capture(io.TextIOBase):
    """What the program prints, kept in memory: the first ``head`` characters and the last
    ``tail``; what lies between is counted and dropped, so an endless loop of prints can't
    fill the memory.

    It stands in for ``sys.stdout`` and ``sys.stderr``, so it answers what programs commonly ask
    of those: ``encoding``, ``reconfigure(...)`` (accepted, changes nothing) and ``buffer`` (bytes
    written there are read as UTF-8). Programs with threads may write at the same time."""

    encoding = "utf-8"  # type: ignore[assignment]
    errors = "replace"  # type: ignore[assignment]

    def __init__(self, head: int, tail: int) -> None:
        super().__init__()
        self._head_room, self._tail_room = head, tail
        self._head: list[str] = []
        self._tail = ""
        self.dropped = 0
        self._lock = threading.Lock()
        self.buffer = _CaptureBytes(self)

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return False

    def reconfigure(self, **_options: Any) -> None:
        return None

    def write(self, text: Any) -> int:  # type: ignore[override]
        if not isinstance(text, str):
            text = str(text)
        n = len(text)
        with self._lock:
            if self._head_room > 0:
                take = text[:self._head_room]
                self._head.append(take)
                self._head_room -= len(take)
                text = text[len(take):]
            if text:
                joined = self._tail + text
                if len(joined) > self._tail_room:
                    self.dropped += len(joined) - self._tail_room
                    joined = joined[-self._tail_room:] if self._tail_room > 0 else ""
                self._tail = joined
        return n

    def flush(self) -> None:
        return None

    def text(self) -> str:
        with self._lock:
            head = "".join(self._head)
            if self.dropped:
                return head + CUT_LINE.format(n=self.dropped) + self._tail
            return head + self._tail


class _CaptureBytes(io.RawIOBase):
    """``sys.stdout.buffer`` of a ``_Capture``: bytes a program writes, read as UTF-8."""

    def __init__(self, capture: _Capture) -> None:
        super().__init__()
        self._capture = capture
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:  # type: ignore[override]
        raw = bytes(data)
        self._capture.write(self._decoder.decode(raw))
        return len(raw)


# The parts of Python's standard library a program may need that Oracle itself never imports.
# The installed Oracle.exe carries only the modules it was built with, so packaging/oracle.spec
# adds these (and every module inside the packages named in STDLIB_PACKAGES).
STDLIB_MODULES = (
    "argparse", "array", "ast", "base64", "binascii", "bisect", "bz2", "calendar", "cmath", "codecs", "colorsys",
    "configparser", "contextlib", "copy", "csv", "dataclasses", "datetime", "decimal", "difflib", "enum", "filecmp",
    "fnmatch", "fractions", "functools", "getpass", "glob", "graphlib", "gzip", "hashlib", "heapq", "hmac", "io",
    "ipaddress", "itertools", "locale", "lzma", "math", "mimetypes", "numbers", "operator", "pathlib", "pickle",
    "platform", "pprint", "queue", "random", "re", "secrets", "shlex", "shutil", "socket", "ssl", "stat",
    "statistics", "string", "struct", "subprocess", "tarfile", "tempfile", "textwrap", "threading", "time", "timeit",
    "tomllib", "typing", "unicodedata", "uuid", "wave", "zipfile", "zlib", "zoneinfo",
)
STDLIB_PACKAGES = ("collections", "concurrent", "email", "html", "http", "json", "sqlite3", "urllib", "xml")

MISSING_MODULE = ("Only Python's standard library can be imported here: no module named {name} is installed. "
                  "The program has to work without it.")


def _error_text(exc: BaseException) -> str:
    """The traceback of an error in the program, without the frames of this module. A module
    that isn't there is said in a sentence the model can act on."""
    frames = traceback.extract_tb(exc.__traceback__)
    # (from the program's first line on: what comes before it is this module, however its file
    # is called in a built Oracle.exe; an error in the program's syntax has no such line)
    first = next((i for i, f in enumerate(frames) if f.filename == PROGRAM_NAME), len(frames))
    shown = frames[first:]
    lines = ["Traceback (most recent call last):\n", *traceback.format_list(shown)] if shown else []
    lines += traceback.format_exception_only(type(exc), exc)
    text = "".join(lines).rstrip()[-4_000:]
    if isinstance(exc, ModuleNotFoundError) and exc.name:
        text += "\n" + MISSING_MODULE.format(name=exc.name)
    return text


def _new_capture() -> _Capture:
    return _Capture(MAX_OUTPUT_CHARS * 2 // 3, MAX_OUTPUT_CHARS // 3)


def _so_far(capture: _Capture, error: str = "") -> dict:
    return {"output": capture.text(), "error": error, "truncated": capture.dropped > 0}


def own_python() -> str:
    """The Python installed on this computer ("" when there is none). The python.exe that Windows
    puts in WindowsApps only opens the Store, so it doesn't count."""
    for name in ("python3", "python") if sys.platform != "win32" else ("python", "py"):
        found = shutil.which(name)
        if found and "windowsapps" not in found.lower():
            return found
    return ""


def execute(code: str, workdir: str, capture: _Capture | None = None) -> dict:
    """Run ``code`` in this process, in ``workdir``, and return ``{"output", "error", "truncated"}``.
    Only ever called in the child process."""
    capture = capture if capture is not None else _new_capture()
    error = ""
    old_out, old_err, old_argv = sys.stdout, sys.stderr, sys.argv
    sys.stdout = sys.stderr = capture  # type: ignore[assignment]
    sys.argv = [PROGRAM_NAME]
    if getattr(sys, "frozen", False):
        # (Oracle 3.7: here sys.executable is Oracle itself, so a program that starts another Python
        # with it opened Oracle. Give it the computer's own Python, or nothing.)
        sys.executable = own_python()
    try:
        os.chdir(workdir)
        if workdir not in sys.path:
            sys.path.insert(0, workdir)  # (the program can import a module it wrote earlier)
        compiled = compile(code, PROGRAM_NAME, "exec")
        # (so an error's traceback can show the line of the program it happened in)
        linecache.cache[PROGRAM_NAME] = (len(code), None, code.splitlines(True), PROGRAM_NAME)
        exec(compiled, {"__name__": "__main__", "__file__": PROGRAM_NAME, "__builtins__": __builtins__})  # noqa: S102
    except SystemExit as exc:
        if exc.code not in (None, 0):
            error = f"The program ended with exit code {exc.code!r}."[:300]
    except KeyboardInterrupt:
        error = "The program was interrupted."
    except BaseException as exc:  # noqa: BLE001 - whatever the program raised is its result
        error = _error_text(exc)
    finally:
        sys.stdout, sys.stderr, sys.argv = old_out, old_err, old_argv
    return _so_far(capture, error)


class _LastWords:
    """Writes the result file. Once, when the program has ended; or, when it is still running
    shortly before its time is up, what it printed so far (marked ``"partial": true``), so the
    parent that stops it has something to show."""

    def __init__(self, result: Path, capture: _Capture) -> None:
        self._result, self._capture = result, capture
        self._lock = threading.Lock()
        self._ended = threading.Event()

    def _write(self, found: dict) -> None:
        partial = self._result.with_name(self._result.name + ".part")
        partial.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8", errors="replace")
        os.replace(partial, self._result)

    def watch(self, seconds: float) -> None:
        def wait() -> None:
            if self._ended.wait(seconds):
                return
            with self._lock, contextlib.suppress(Exception):
                if not self._ended.is_set():
                    self._write({**_so_far(self._capture), "partial": True})

        threading.Thread(target=wait, name="last-words", daemon=True).start()

    def ended(self, found: dict) -> None:
        with self._lock:
            self._ended.set()
            self._write(found)


def main(argv: Sequence[str]) -> int:
    """The one-shot mode ``--run-code <program.py> <result.json> <working folder> [<seconds>]``:
    run the program and write what ``execute`` gave as JSON. ``seconds``: how long the parent
    lets it run (see ``_LastWords``). Exit code 0 when the result was written, 2 for a wrong
    command line, 1 for anything else. Never shows a window."""
    try:
        args = list(argv)
        if args[:1] == [FLAG]:
            args = args[1:]
        if len(args) not in (3, 4):
            return 2
        source, result, workdir = Path(args[0]), Path(args[1]), args[2]
        code = source.read_text(encoding="utf-8")
        capture = _new_capture()
        words = _LastWords(result, capture)
        if len(args) == 4:
            with contextlib.suppress(ValueError, RuntimeError):
                words.watch(max(0.2, float(args[3]) - LAST_WORDS_SECONDS))
        words.ended(execute(code, workdir, capture))
        return 0
    except BaseException:  # noqa: BLE001 - also MemoryError and a stop from outside: just end
        return 1


def leave(code: int) -> int:
    """The child's last step (``oracle.main``): when the program left a thread running that
    would keep this process alive until the parent's time limit, end the process now. The
    result is written already."""
    main_thread = threading.main_thread()
    if any(t.is_alive() and not t.daemon and t is not main_thread for t in threading.enumerate()):
        os._exit(code)
    return code


def hidden_characters(code: str) -> str:
    """The first character of ``code`` that a person reading the program could not see or that
    could change how it is shown (zero-width and direction characters, control characters other
    than line break and tab, line separators), as ``U+202E``; "" when there is none. A program
    with one is not run: the person must be able to read exactly what they allow."""
    for ch in code:
        if ch in "\n\t":
            continue
        if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp", "Cs", "Co"):
            return f"U+{ord(ch):04X}"
    return ""


# ---------------------------------------------------------------------------
# The parent
# ---------------------------------------------------------------------------

MSG_CANT_START = "Oracle couldn't start the program that runs code."
MSG_CRASHED = ("The program ended without a result. It may have used too much memory, or ended the whole Python "
               "process.")
MSG_TOO_LONG = "The program is too long to run ({n:,} characters; the limit is {limit:,})."


def child_command() -> list[str]:
    """How this very program is started again in its ``--run-code`` mode."""
    if getattr(sys, "frozen", False):
        return [sys.executable, FLAG]
    return [sys.executable, "-m", "oracle", FLAG]


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    if not getattr(sys, "frozen", False):  # from source, the child must find the ``oracle`` package
        root = str(Path(__file__).resolve().parent.parent)
        env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    """Every file in ``folder`` and below (at most MAX_FILES_SEEN) with its size and time of change."""
    seen: dict[str, tuple[int, int]] = {}
    try:
        for top, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for name in sorted(files):
                path = os.path.join(top, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                seen[os.path.relpath(path, folder).replace(os.sep, "/")] = (st.st_size, st.st_mtime_ns)
                if len(seen) >= MAX_FILES_SEEN:
                    return seen
    except OSError:
        pass
    return seen


def _read_result(path: Path) -> dict | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def _remove(*paths: Path) -> None:
    for path in paths:
        for name in (path, path.with_name(path.name + ".part")):
            with contextlib.suppress(OSError):
                os.remove(name)


async def run_code(code: str, *, workdir: Path, temp_dir: Path, timeout: float = CODE_SECONDS,
                   command: Sequence[str] | None = None) -> CodeResult:
    """Run ``code`` in a process of its own (see the module's text) and return how it ended.

    ``workdir`` is the program's working folder (made when it is missing); ``temp_dir`` is where
    the program's own file and its result travel (both are removed again). ``command`` replaces
    the program and its first arguments (tests). Cancelling the call kills the program."""
    if len(code) > MAX_CODE_CHARS:
        return CodeResult(failed=MSG_TOO_LONG.format(n=len(code), limit=MAX_CODE_CHARS))
    workdir, temp_dir = Path(workdir), Path(temp_dir)
    try:
        await asyncio.to_thread(workdir.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(temp_dir.mkdir, parents=True, exist_ok=True)
        handle, name = await asyncio.to_thread(tempfile.mkstemp, ".py", "code-", str(temp_dir))
    except OSError:
        return CodeResult(failed=MSG_CANT_START)
    source = Path(name)
    result = source.with_suffix(".json")
    job: procutil.Job | None = None
    proc: asyncio.subprocess.Process | None = None
    try:
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as f:
                f.write(code)
        except OSError:
            return CodeResult(failed=MSG_CANT_START)
        before = await asyncio.to_thread(_snapshot, workdir)
        args = [*(command if command is not None else child_command()), str(source), str(result), str(workdir),
                f"{timeout:.1f}"]
        try:
            proc = await asyncio.create_subprocess_exec(
                *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL, env=_child_env(), cwd=str(workdir),
                **procutil.hidden_kwargs(low_priority=True))
        except OSError as exc:
            log.warning("Couldn't start the program that runs code (%s).", exc.strerror or type(exc).__name__)
            return CodeResult(failed=MSG_CANT_START)
        job = procutil.Job(kill_on_close=True, memory_limit=CODE_MEMORY)
        try:
            job.assign(proc.pid)
        except Exception:  # noqa: BLE001 - it still runs; the time limit still holds
            log.warning("Couldn't put the program that runs code into its job object", exc_info=True)
        timed_out = False
        try:
            await asyncio.wait_for(procutil.wait_exit(proc), timeout)
        except asyncio.TimeoutError:
            timed_out = True
            _kill(proc, job)
            with contextlib.suppress(asyncio.TimeoutError, OSError):
                await asyncio.wait_for(procutil.wait_exit(proc), 5)
        found = await asyncio.to_thread(_read_result, result)
        after = await asyncio.to_thread(_snapshot, workdir)
        files = sorted(name for name, stamp in after.items() if before.get(name) != stamp)
        partial = found is not None and found.get("partial") is True
        output = found.get("output") if found is not None and isinstance(found.get("output"), str) else ""
        truncated = found is not None and found.get("truncated") is True
        # (a whole result although the time ran out: the program had ended, and something it
        # left running kept the process alive. That is a result, not a timeout.)
        if timed_out and (found is None or partial):
            return CodeResult(timed_out=True, output=output, files=files, truncated=truncated)
        if found is None or partial:
            return CodeResult(failed=MSG_CRASHED, files=files)
        error = found.get("error") if isinstance(found.get("error"), str) else ""
        return CodeResult(output=output, error=error, files=files, truncated=truncated)
    finally:
        if proc is not None and proc.returncode is None:  # the call was cancelled
            _kill(proc, job)
            with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError, OSError):
                await asyncio.wait_for(procutil.wait_exit(proc), 5)
        if job is not None:
            job.close()
        _remove(source, result)


def _kill(proc: asyncio.subprocess.Process, job: procutil.Job | None) -> None:
    try:
        if job is not None:
            job.terminate()
    except Exception:  # noqa: BLE001
        log.debug("Ending the job of the program that runs code failed", exc_info=True)
    with contextlib.suppress(ProcessLookupError, OSError):
        proc.kill()
