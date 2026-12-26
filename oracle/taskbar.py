"""Oracle's own icon in the Windows taskbar (Oracle 3.10).

The chat window is an app window of Microsoft Edge (``winsys.open_ui``), so Windows took it for
Edge: pinned to the taskbar it became an Edge icon. Windows lets every window say who it is
(System.AppUserModel.*): an ID, by which windows and pins belong together, and the program, icon
and name a pin made from it gets. Edge sets its own when it opens the window; ``claim`` puts
Oracle's in their place, and ``mark_shortcut`` gives the same ID to the shortcuts that start
Oracle, so that the window sits on the pin instead of next to it.

Only windows of Edge whose own command opens this Oracle's address are touched, and only
shortcuts that start this Oracle.exe. Everything returns quietly on other systems. Blocking
(COM): call from a thread.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import sys
import time
import uuid
from typing import Any, NamedTuple, Optional

from oracle import APP_NAME

log = logging.getLogger(__name__)

APP_ID = "ExNihilo34.Oracle"
WINDOW_CLASS = "Chrome_WidgetWin_1"
_FAMILY = uuid.UUID("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3")  # System.AppUserModel.*
_LINK = uuid.UUID("b9b4b3fc-2b51-4a42-b5d8-324146afcf25")  # System.Link.TargetParsingPath
LINK_TARGET = 2
SHCNE_UPDATEITEM, SHCNF_PATHW = 0x2000, 0x0005
RELAUNCH_COMMAND, RELAUNCH_ICON, RELAUNCH_NAME, ID = 2, 3, 4, 5
_IID_PROPERTY_STORE = uuid.UUID("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")
VT_LPWSTR = 31
GPS_DEFAULT, GPS_READWRITE = 0, 2
COINIT_APARTMENTTHREADED = 2


class _Guid(ctypes.Structure):
    _fields_ = [("data", ctypes.c_byte * 16)]


class _Key(ctypes.Structure):
    _fields_ = [("family", _Guid), ("pid", ctypes.c_uint32)]


class _Value(ctypes.Structure):  # PROPVARIANT
    _fields_ = [("vt", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3), ("text", ctypes.c_wchar_p),
                ("more", ctypes.c_void_p)]


def _guid(value: uuid.UUID) -> _Guid:
    return _Guid.from_buffer_copy(value.bytes_le)


class _Store:  # pragma: no cover - Windows only
    """An IPropertyStore."""

    def __init__(self, pointer: ctypes.c_void_p):
        self._p = pointer
        self._table = ctypes.cast(ctypes.cast(pointer, ctypes.POINTER(ctypes.c_void_p))[0],
                                  ctypes.POINTER(ctypes.c_void_p))

    def _call(self, index: int, *args: Any) -> int:
        kinds = [type(a) if isinstance(a, ctypes.c_void_p) else ctypes.c_void_p for a in args]
        method = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *kinds)(self._table[index])
        return method(self._p, *args)

    def get(self, pid: int, family: uuid.UUID = _FAMILY) -> str:
        key, value = _Key(_guid(family), pid), _Value()  # (both must live through the call)
        if self._call(5, ctypes.addressof(key), ctypes.addressof(value)) < 0:
            return ""
        text = value.text if value.vt == VT_LPWSTR else ""
        ctypes.windll.ole32.PropVariantClear(ctypes.byref(value))
        return text or ""

    def set(self, pid: int, text: str) -> None:
        key, value = _Key(_guid(_FAMILY), pid), _Value(vt=VT_LPWSTR, text=text)
        code = self._call(6, ctypes.addressof(key), ctypes.addressof(value))
        if code < 0:
            raise OSError(f"SetValue({pid}) failed: {code & 0xFFFFFFFF:#x}")

    def commit(self) -> None:
        code = self._call(7)
        if code < 0:
            raise OSError(f"Commit failed: {code & 0xFFFFFFFF:#x}")

    def close(self) -> None:
        self._call(2)


def _window_store(hwnd: int) -> Optional[_Store]:  # pragma: no cover - Windows only
    out, iid = ctypes.c_void_p(), _guid(_IID_PROPERTY_STORE)
    code = ctypes.windll.shell32.SHGetPropertyStoreForWindow(ctypes.c_void_p(hwnd), ctypes.byref(iid), ctypes.byref(out))
    return _Store(out) if code >= 0 and out.value else None


def _file_store(path: str, write: bool) -> Optional[_Store]:  # pragma: no cover - Windows only
    out, iid = ctypes.c_void_p(), _guid(_IID_PROPERTY_STORE)
    code = ctypes.windll.shell32.SHGetPropertyStoreFromParsingName(
        ctypes.c_wchar_p(path), None, GPS_READWRITE if write else GPS_DEFAULT, ctypes.byref(iid), ctypes.byref(out))
    return _Store(out) if code >= 0 and out.value else None


def _edge_windows() -> list[int]:  # pragma: no cover - Windows only
    user = ctypes.windll.user32
    found: list[int] = []
    kind = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def each(hwnd: Any, _more: Any) -> int:
        name = ctypes.create_unicode_buffer(64)
        user.GetClassNameW(ctypes.c_void_p(hwnd), name, 64)
        if name.value == WINDOW_CLASS and user.IsWindowVisible(ctypes.c_void_p(hwnd)):
            found.append(hwnd)
        return 1

    user.EnumWindows(kind(each), None)
    return found


# What Edge calls the window of an address it was given with --app: "MSEdge.127.0.0.1_/", with the
# profile after it when it isn't the first one. The port isn't in it, so the title counts too.
_EDGE_ID_RE = re.compile(r"^MSEdge(?:\.[\w ]+)?\.(?:127\.0\.0\.1|localhost)_")
_TITLE_RE = re.compile(rf"(?:^|[–-] ){re.escape(APP_NAME)}$")  # as app.js writes it; a browser tab's ends in "Edge"


class Program(NamedTuple):
    """What a pin starts, and the file with its icon."""

    command: str
    exe: str


def installed() -> Optional[Program]:
    """This Oracle, when it is the built Windows app; None from source, where nothing is claimed."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    exe = os.path.abspath(sys.executable)
    return Program(f'"{exe}"', exe)


def is_oracles(app_id: str, title: str) -> bool:
    """Is a window with this ID (Edge's, or Oracle's from before) and title Oracle's chat window?"""
    return app_id == APP_ID or bool(_EDGE_ID_RE.match(app_id) and _TITLE_RE.search(title.replace("\u200b", "")))


class _Com:  # pragma: no cover - Windows only
    def __enter__(self) -> None:
        self._mine = ctypes.windll.ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED) >= 0

    def __exit__(self, *_exc: Any) -> None:
        if self._mine:
            ctypes.windll.ole32.CoUninitialize()


def _title(hwnd: int) -> str:  # pragma: no cover - Windows only
    text = ctypes.create_unicode_buffer(512)
    ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(hwnd), text, 512)
    return text.value


def claim(program: Optional[Program] = None) -> int:
    """Give Oracle's open chat windows Oracle's identity. How many needed it."""
    program = program or installed()
    if program is None or sys.platform != "win32":
        return 0
    done = 0
    with _Com():
        for hwnd in _edge_windows():
            store = _window_store(hwnd)
            if store is None:
                continue
            try:
                app_id = store.get(ID)
                if not is_oracles(app_id, _title(hwnd)) or (app_id == APP_ID and store.get(RELAUNCH_COMMAND) == program.command):
                    continue
                # (The ID last: Windows reads the others when it changes.)
                store.set(RELAUNCH_COMMAND, program.command)
                store.set(RELAUNCH_NAME, APP_NAME)
                store.set(RELAUNCH_ICON, f"{program.exe},0")
                store.set(ID, APP_ID)
                store.commit()
                done += 1
            except OSError as e:
                log.debug("a window kept Edge's identity: %s", e)
            finally:
                store.close()
    return done


def claim_new(seconds: float = 20.0, program: Optional[Program] = None) -> None:
    """Right after a window was opened: claim it as soon as it is there."""
    end = time.monotonic() + seconds
    while (program or installed()) is not None and time.monotonic() < end:
        if claim(program):
            return
        time.sleep(0.2)


def shortcuts() -> list[str]:
    """Where shortcuts that start Oracle may be: the Start menu, the desktop, the taskbar's pins."""
    roaming = os.environ.get("APPDATA", "")
    if not roaming:
        return []
    pins = os.path.join(roaming, "Microsoft", "Internet Explorer", "Quick Launch", "User Pinned", "TaskBar")
    found = [os.path.join(roaming, "Microsoft", "Windows", "Start Menu", "Programs", f"{APP_NAME}.lnk")]
    if os.environ.get("USERPROFILE"):
        found.append(os.path.join(os.environ["USERPROFILE"], "Desktop", f"{APP_NAME}.lnk"))
    try:
        found += sorted(os.path.join(pins, n) for n in os.listdir(pins) if re.fullmatch(rf"{APP_NAME}( \(\d+\))?\.lnk", n))
    except OSError:
        pass
    return [p for p in found if os.path.isfile(p)]


def mark_shortcuts(program: Optional[Program] = None, paths: Optional[list[str]] = None) -> int:
    """Give the shortcuts that start this Oracle its ID, so that the window belongs to its pin."""
    program = program or installed()
    if program is None or sys.platform != "win32":
        return 0
    done = 0
    with _Com():
        for path in shortcuts() if paths is None else paths:
            try:
                store = _file_store(path, write=False)
                if store is None:
                    continue
                try:
                    wanted = store.get(ID) != APP_ID and _same(store.get(LINK_TARGET, _LINK), program.exe)
                finally:
                    store.close()
                store = _file_store(path, write=True) if wanted else None
                if store is None:
                    continue
                try:
                    store.set(ID, APP_ID)
                    store.commit()
                finally:
                    store.close()
                ctypes.windll.shell32.SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW, ctypes.c_wchar_p(path), None)
                done += 1
            except OSError as e:
                log.debug("a shortcut kept its identity: %s", e)
    return done


def _same(a: str, b: str) -> bool:
    return bool(a) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
