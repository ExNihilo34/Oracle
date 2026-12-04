"""Windows integration: start at login, opening the chat window, single instance,
message boxes, the taskbar colour.

Everything imports cleanly on Linux/macOS and has a fallback there (no start at
login, the default browser, a lock file, stderr, a dark taskbar), so the test
suite runs anywhere. Windows APIs are reached through ``winreg`` and ``ctypes`` only.

The functions here are synchronous and quick, except ``open_ui`` (may wait a
moment for the browser) and ``show_error`` / ``show_info`` (wait until the box
is closed): call those from a thread of their own, not from the event loop.
"""

from __future__ import annotations

import logging
import ntpath
import os
import re
import subprocess
import sys
import webbrowser
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from oracle import APP_NAME, procutil
from oracle.schema import UserError

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Task Manager's "Startup apps" switch: a REG_BINARY whose first byte is odd when disabled.
STARTUP_APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
APP_PATHS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
# Settings → Personalization → Colors: "Choose your default Windows mode" (taskbar, Start).
PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
LIGHT_TASKBAR_VALUE = "SystemUsesLightTheme"  # REG_DWORD: 1 light, 0 (or missing) dark
RUN_VALUE = APP_NAME  # "Oracle"
RUN_COMMAND_MAX = 260  # Windows ignores longer Run entries

ERROR_ALREADY_EXISTS = 183
MB_OK = 0x00000000
MB_ICONERROR = 0x00000010
MB_ICONINFORMATION = 0x00000040
MB_SETFOREGROUND = 0x00010000
MB_TOPMOST = 0x00040000

_INSTANCE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,200}$")

if IS_WINDOWS:  # pragma: no cover - exercised on the Windows CI runner
    import ctypes
    import winreg
    from ctypes import wintypes

    _kernel32: Any = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32: Any = ctypes.WinDLL("user32", use_last_error=True)

    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateMutexW.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    _user32.MessageBoxW.restype = ctypes.c_int

    def _set_last_error(value: int) -> None:
        ctypes.set_last_error(value)

    def _get_last_error() -> int:
        return ctypes.get_last_error()
else:
    winreg: Any = None
    _kernel32: Any = None
    _user32: Any = None

    def _set_last_error(value: int) -> None:
        pass

    def _get_last_error() -> int:
        return 0


# Keeps the single-instance mutex handle (Windows) or lock file descriptor alive
# for the life of the process: releasing it would let a second Oracle start.
_INSTANCE: dict[str, Any] = {}
_CHILDREN: list[subprocess.Popen] = []  # Edge launchers, kept so they aren't reported as leaked


# ---------------------------------------------------------------------------
# Start at login
# ---------------------------------------------------------------------------


def _check_command(command: Any) -> str:
    if not isinstance(command, str) or not command.strip():
        raise ValueError("start-at-login command must be a non-empty string")
    if any(c in command for c in "\x00\r\n"):
        raise ValueError("start-at-login command must be a single line")
    if len(command) > RUN_COMMAND_MAX:
        log.warning("start-at-login command is %d characters; Windows may ignore it", len(command))
    return command


def set_start_at_login(enabled: bool, command: str) -> None:
    """Turn "start Oracle when I sign in to Windows" on or off.

    On: writes ``command`` (see app_command()) to the REG_SZ value ``Oracle`` of
    ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` and clears a
    "disabled" mark Task Manager's Startup page may have left. Off: deletes the
    value. No-op on other systems. Raises UserError if the registry refuses.
    """
    if enabled:
        command = _check_command(command)
    if not IS_WINDOWS:
        log.debug("start at login is only supported on Windows (asked: %s)", enabled)
        return
    try:
        if enabled:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, command)
            if _startup_disabled_by_user():
                _clear_startup_approved()
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass  # already off
    except OSError as e:
        log.warning("could not change start at login: %s", e)
        raise UserError("Oracle couldn't change the \"start with Windows\" setting. "
                        "Try again, or use Task Manager → Startup apps.", 500) from e


def start_at_login_enabled() -> bool:
    """True if Oracle is registered to start at login (and not switched off in
    Task Manager's Startup page). Always False on other systems."""
    if not IS_WINDOWS:
        return False
    return _run_value() is not None and not _startup_disabled_by_user()


def refresh_start_at_login(command: str) -> bool:
    """Keep "start with Windows" pointing at this copy of Oracle.

    If Oracle is registered to start at login but the Run value starts another
    program than ``command`` (e.g. a portable copy in Downloads that ran once
    before Oracle was installed, or a folder that was moved or deleted), the value
    is rewritten to ``command``. Nothing changes when start at login is off or
    switched off in Task Manager. Returns start_at_login_enabled(). Call it at
    start-up in the packaged app. False elsewhere."""
    command = _check_command(command)
    if not IS_WINDOWS:
        return False
    value = _run_value()
    if value is None or _startup_disabled_by_user():
        return False
    if not same_command(value, command):
        log.info("start with Windows pointed at another program (%s); now %s", value, command)
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, command)
        except OSError as e:
            log.warning("could not update start at login: %s", e)
    return True


def _run_value() -> Optional[str]:
    """The command in the Run value "Oracle" (environment variables expanded), or None."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_QUERY_VALUE) as key:
            value, kind = winreg.QueryValueEx(key, RUN_VALUE)
    except OSError:
        return None
    if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) or not isinstance(value, str) or not value.strip():
        return None
    return ntpath.expandvars(value) if kind == winreg.REG_EXPAND_SZ else value


def _split_command(command: str) -> tuple[str, str]:
    """(program, arguments) of a Windows command line."""
    c = command.strip()
    if c.startswith('"'):
        end = c.find('"', 1)
        return (c[1:end], c[end + 1:]) if end > 0 else (c[1:], "")
    prog, _, rest = c.partition(" ")
    return prog, rest


def same_command(a: str, b: str) -> bool:
    """Whether two Run-key command lines start the same program with the same
    arguments: case-insensitive, ignoring quotes, extra spaces and ``.``/``..``
    in the path (extra; not in MODULES.md)."""
    (pa, aa), (pb, ab) = _split_command(a), _split_command(b)
    if not pa.strip() or not pb.strip():
        return False

    def norm_path(p: str) -> str:
        return ntpath.normcase(ntpath.normpath(p.strip()))

    return norm_path(pa) == norm_path(pb) and aa.lower().split() == ab.lower().split()


def _startup_disabled_by_user() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVED_KEY, 0, winreg.KEY_QUERY_VALUE) as key:
            value, kind = winreg.QueryValueEx(key, RUN_VALUE)
    except OSError:
        return False
    return kind == winreg.REG_BINARY and isinstance(value, (bytes, bytearray)) and len(value) > 0 \
        and bool(value[0] & 1)


def _clear_startup_approved() -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_VALUE)
    except OSError as e:
        log.info("could not clear the Task Manager startup switch: %s", e)


# ---------------------------------------------------------------------------
# Command line used at login
# ---------------------------------------------------------------------------


def is_frozen() -> bool:
    """True when running from the packaged Oracle.exe (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def _quote(path: str) -> str:
    """Quote a program path for a Windows command line."""
    if '"' not in path and not path.endswith("\\"):
        return f'"{path}"'
    return subprocess.list2cmdline([path])


def app_command(autostart: bool = True) -> str:
    """The command line that starts Oracle, for the Run key.

    Packaged: ``"C:\\...\\Oracle.exe" --autostart``. From source: pythonw.exe
    next to the interpreter if it exists (no console window), else the
    interpreter itself: ``"...\\pythonw.exe" -m oracle --autostart``. The
    source form needs the ``oracle`` package importable (pip install -e .).
    """
    exe = sys.executable or ("python.exe" if IS_WINDOWS else "python3")
    if is_frozen():
        parts = [_quote(exe)]
    else:
        pythonw = Path(exe).with_name("pythonw.exe")
        if pythonw.is_file():
            exe = str(pythonw)
        parts = [_quote(exe), "-m", "oracle"]
    if autostart:
        parts.append("--autostart")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Opening the chat window
# ---------------------------------------------------------------------------


def _check_url(url: Any) -> str:
    if not isinstance(url, str) or not url or len(url) > 4096:
        raise ValueError("url must be a non-empty string")
    if any(ord(c) < 0x21 or ord(c) == 0x7F for c in url):
        raise ValueError("url must not contain spaces or control characters")
    try:
        u = urlsplit(url)
    except ValueError as e:
        raise ValueError(f"invalid url: {e}") from None
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ValueError("url must be an http(s) address")
    return url


def _edge_candidates(env: Mapping[str, str]) -> list[str]:
    """msedge.exe locations: Program Files (x86), Program Files, then the per-user install."""
    out: list[str] = []
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = (env.get(var) or "").strip().strip('"')
        if base:
            p = ntpath.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
            if p.lower() not in (o.lower() for o in out):
                out.append(p)
    return out


def _edge_from_app_paths() -> Optional[str]:
    """msedge.exe from the "App Paths" registration (HKCU, then HKLM)."""
    if not IS_WINDOWS:
        return None
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, APP_PATHS_KEY, 0, winreg.KEY_QUERY_VALUE) as key:
                value, _ = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        if isinstance(value, str) and value.strip():
            path = os.path.expandvars(value.strip().strip('"'))
            if os.path.isfile(path):
                return path
    return None


def find_edge() -> Optional[str]:
    """Path of Microsoft Edge (msedge.exe), or None. Windows only."""
    if not IS_WINDOWS:
        return None
    for p in _edge_candidates(os.environ):
        if os.path.isfile(p):
            return p
    return _edge_from_app_paths()


def _launch_edge_app(edge: str, url: str) -> None:
    # Not hidden_kwargs(): its SW_HIDE start-up flag would hide Edge's first window.
    # CREATE_NO_WINDOW only stops a console from flashing. Edge is deliberately not
    # put in the app's kill-on-close job: it may become the user's main Edge process.
    proc = subprocess.Popen(
        [edge, f"--app={url}", "--new-window"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, close_fds=True,
        creationflags=procutil.CREATE_NO_WINDOW | procutil.CREATE_NEW_PROCESS_GROUP)
    _CHILDREN[:] = [p for p in _CHILDREN if p.poll() is None]
    _CHILDREN.append(proc)


def open_ui(url: str, as_app: bool = True) -> None:
    """Open Oracle's web app.

    ``as_app`` on Windows: a chromeless Microsoft Edge app window
    (``msedge --app=<url> --new-window``, default profile). Otherwise, or if
    Edge is missing or fails to start: the default browser. Raises ValueError
    for anything but an http(s) URL. May block briefly; call from a thread.
    """
    url = _check_url(url)
    if as_app and IS_WINDOWS:
        edge = find_edge()
        if edge:
            try:
                _launch_edge_app(edge, url)
                return
            except OSError as e:
                log.warning("could not start Edge (%s); using the default browser", e)
        else:
            log.info("Microsoft Edge not found; using the default browser")
    try:
        if not webbrowser.open(url, new=2):
            log.warning("no web browser could be opened for %s", url)
    except Exception:  # noqa: BLE001 - webbrowser can raise from odd platform setups
        log.exception("could not open a web browser")


# ---------------------------------------------------------------------------
# Single instance
# ---------------------------------------------------------------------------


def single_instance(name: str = "OracleLocalAI") -> bool:
    """True if this is the first running Oracle (for ``name``), False if another
    one already runs.

    Windows: named mutex ``Local\\<name>`` (handle kept for the life of the
    process). Elsewhere: an exclusive ``flock`` on ``<data dir>/<name>.lock``.
    If the check itself fails, returns True (better two copies than none).
    """
    if not isinstance(name, str) or not _INSTANCE_NAME_RE.match(name):
        raise ValueError("instance name may only contain letters, digits, '.', '_' and '-'")
    if name in _INSTANCE:
        return True
    if IS_WINDOWS:
        return _single_instance_windows(name)
    return _single_instance_lockfile(name)


def _single_instance_windows(name: str) -> bool:
    _set_last_error(0)
    handle = _kernel32.CreateMutexW(None, False, f"Local\\{name}")
    err = _get_last_error()
    if not handle:
        log.warning("could not create the single-instance mutex (error %s); continuing", err)
        return True
    if err == ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(handle)
        return False
    _INSTANCE[name] = handle
    return True


def _single_instance_lockfile(name: str) -> bool:
    import errno
    import fcntl

    from oracle.config import Paths

    path = Paths.default().data_dir / f"{name}.lock"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as e:
        log.warning("could not create the lock file %s (%s); continuing", path, e)
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
            return False
        log.warning("could not lock %s (%s); continuing", path, e)
        return True
    try:
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode())
    except OSError:
        pass
    _INSTANCE[name] = fd
    return True


# ---------------------------------------------------------------------------
# Taskbar colour
# ---------------------------------------------------------------------------


def taskbar_is_light() -> bool:
    """True when Windows shows a light taskbar (``SystemUsesLightTheme`` = 1 under
    ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize``).
    False (dark, Windows' default) on other systems, when the value is missing,
    and on any error. Quick: a single registry read."""
    if not IS_WINDOWS:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE_KEY, 0, winreg.KEY_QUERY_VALUE) as key:
            value, kind = winreg.QueryValueEx(key, LIGHT_TASKBAR_VALUE)
        return kind == winreg.REG_DWORD and type(value) is int and value == 1
    except Exception:  # noqa: BLE001 - OSError, or anything odd from the registry: assume dark
        return False


# ---------------------------------------------------------------------------
# Message boxes
# ---------------------------------------------------------------------------


def show_error(title: str, message: str) -> None:
    """Show an error to the user: a Windows message box (waits until it is
    closed), or a line on stderr elsewhere."""
    _message_box(title, message, MB_ICONERROR)


def show_info(title: str, message: str) -> None:
    """Show a message to the user: a Windows message box with an "i" icon and an
    OK button (waits until it is closed: call it from a thread of its own), or a
    line on stderr elsewhere. Not written to the log, which paired devices can
    read."""
    _message_box(title, message, MB_ICONINFORMATION)


def _message_box(title: str, message: str, icon: int) -> None:
    title = str(title).replace("\x00", "")
    message = str(message).replace("\x00", "")
    if IS_WINDOWS:
        try:
            _user32.MessageBoxW(None, message, title, MB_OK | icon | MB_SETFOREGROUND | MB_TOPMOST)
            return
        except Exception:  # noqa: BLE001 - fall back to stderr
            log.exception("could not show a message box")
    stream = sys.stderr
    if stream is not None:
        try:
            stream.write(f"{title}: {message}\n")
            stream.flush()
        except (OSError, ValueError):
            pass
