"""The address in a browser's address bar, and what is under the pointer in Explorer or on the taskbar, read
through Windows UI Automation (Oracle 3.12).

A web page chooses its title but not its address, so screen control looks at the address before it acts
in a browser (``risks.address``). Read only, with ctypes and the raw COM interfaces (no package needed).
The pages themselves (elements of the type Document) are never entered: it stays quick on a long page,
and a page can't show a false address bar.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
from collections import deque
from typing import Any

log = logging.getLogger(__name__)

MAX_ELEMENTS = 1_500
MAX_SECONDS = 1.5
MAX_DEPTH = 400
# UI Automation's own numbers (UIAutomationClient.h): properties, control types, slots in the interfaces.
_P_TYPE, _P_AUTOMATION_ID, _P_CLASS, _P_VALUE = 30003, 30011, 30012, 30045
_P_NAME = 30005
_BUTTON, _LIST_ITEM, _MENU_ITEM, _DATA_ITEM = 50000, 50007, 50011, 50029
_ELEMENT_FROM_POINT, _FOCUSED, _PARENT = 7, 8, 3
_PUT_CONNECTION_TIMEOUT, _GET_TIMEOUT, _PUT_TIMEOUT = 61, 62, 63  # IUIAutomation2, which goes on after IUIAutomation's 58
_EDIT, _COMBO, _TOOLBAR, _DOCUMENT = 50004, 50003, 50021, 50030
_RELEASE = 2
_ELEMENT_FROM_HANDLE, _RAW_VIEW_WALKER = 6, 16
_FIRST_CHILD, _NEXT_SIBLING = 4, 6
_GET_PROPERTY = 10
_BAR_CLASS, _BAR_ID = "OmniboxViewViews", "urlbar-input"  # Chrome, Edge, Brave ...; Firefox
_PAGE_CLASS, _ROOT_ID = "Chrome_RenderWidgetHostHWND", "RootWebArea"


class _GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_uint8 * 8)]


class _VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_uint16), ("r1", ctypes.c_uint16), ("r2", ctypes.c_uint16), ("r3", ctypes.c_uint16),
                ("value", ctypes.c_uint64), ("more", ctypes.c_uint64)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class _PARAMS(ctypes.Structure):
    _fields_ = [("args", ctypes.c_void_p), ("named", ctypes.c_void_p), ("count", ctypes.c_uint32), ("named_count", ctypes.c_uint32)]


_CLSID = _GUID(0xFF48DBA4, 0x60EF, 0x4201, (ctypes.c_uint8 * 8)(0xAA, 0x87, 0x54, 0x10, 0x3E, 0xEF, 0x59, 0x4E))
_IID = _GUID(0x30CBE57D, 0xD9D0, 0x452A, (ctypes.c_uint8 * 8)(0xAB, 0x13, 0x7A, 0xC5, 0xAC, 0x48, 0x25, 0xEE))

_CLSID_8 = _GUID(0xE22AD333, 0xB25F, 0x460C, (ctypes.c_uint8 * 8)(0x83, 0xD0, 0x05, 0x81, 0x10, 0x73, 0x95, 0xC9))
_IID_2 = _GUID(0x34723AFF, 0x0C9D, 0x49D0, (ctypes.c_uint8 * 8)(0x98, 0x96, 0x7A, 0xB5, 0x2D, 0xF8, 0xCD, 0x8A))
_SHELL_WINDOWS = _GUID(0x9BA05972, 0xF6A8, 0x11CF, (ctypes.c_uint8 * 8)(0xA4, 0x42, 0x00, 0xA0, 0xC9, 0x0A, 0x8F, 0x39))
_IDISPATCH = _GUID(0x00020400, 0, 0, (ctypes.c_uint8 * 8)(0xC0, 0, 0, 0, 0, 0, 0, 0x46))


class _Element:
    """What ``find_address`` needs of an element."""

    def __init__(self, uia: _Automation, pointer: Any) -> None:
        self._uia, self._p = uia, pointer

    def __del__(self) -> None:
        self._uia.call(self._p, _RELEASE, ctypes.c_uint32)

    def prop(self, which: int) -> Any:
        out = _VARIANT()
        if self._uia.call(self._p, _GET_PROPERTY, ctypes.c_int32, (ctypes.c_int32, which),
                          (ctypes.c_void_p, ctypes.addressof(out))) != 0:
            return None
        try:
            if out.vt == 8:  # VT_BSTR
                return ctypes.wstring_at(out.value) if out.value else ""
            return ctypes.c_int32(out.value & 0xFFFFFFFF).value if out.vt == 3 else None  # VT_I4
        finally:
            self._uia.variant_clear(ctypes.byref(out))

    def children(self) -> Any:
        child = self._uia.step(self._p, _FIRST_CHILD)
        while child is not None:
            yield child
            child = self._uia.step(child._p, _NEXT_SIBLING)


class _Automation:
    def __init__(self) -> None:
        ole = ctypes.WinDLL("ole32")  # type: ignore[attr-defined]
        self.variant_clear = ctypes.WinDLL("oleaut32").VariantClear  # type: ignore[attr-defined]
        ole.CoInitializeEx(None, 0)  # (already there in another way: fine too)
        try:  # Every reply has a worker thread of its own: what is made here must outlive the first one.
            ole.CoIncrementMTAUsage(ctypes.byref(ctypes.c_void_p()))
        except AttributeError:  # (before Windows 8)
            log.debug("COM can't be kept for the next thread")
        self._create = ole.CoCreateInstance
        self._create.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
        self._create.restype = ctypes.c_int32
        self.patient = True
        try:  # (Windows 8 and later: a program that hangs is waited for one second, not half a minute)
            self._p = made = self._new(_CLSID_8, _IID_2, 1)
            for slot in (_PUT_CONNECTION_TIMEOUT, _PUT_TIMEOUT):
                self.call(made, slot, ctypes.c_int32, (ctypes.c_uint32, 1_000))
            self.patient = False
        except OSError:
            self._p = made = self._new(_CLSID, _IID, 1)
        self._walker = ctypes.c_void_p()
        if self.call(made, _RAW_VIEW_WALKER, ctypes.c_int32, (ctypes.c_void_p, ctypes.addressof(self._walker))) != 0:
            raise OSError("UI Automation has no walker")

    def _new(self, what: _GUID, how: _GUID, where: int) -> Any:
        made = ctypes.c_void_p()
        if self._create(ctypes.byref(what), None, where, ctypes.byref(how), ctypes.byref(made)) != 0 or not made:
            raise OSError("Windows didn't make that object")
        return made

    def make(self, what: _GUID, how: _GUID, where: int) -> _Object:
        return _Object(self, self._new(what, how, where))

    def at(self, x: int, y: int) -> _Element | None:
        out = ctypes.c_void_p()
        failed = self.call(self._p, _ELEMENT_FROM_POINT, ctypes.c_int32, (_POINT, _POINT(x, y)),
                           (ctypes.c_void_p, ctypes.addressof(out)))
        return _Element(self, out) if not failed and out else None

    def focused(self) -> _Element | None:
        out = ctypes.c_void_p()
        failed = self.call(self._p, _FOCUSED, ctypes.c_int32, (ctypes.c_void_p, ctypes.addressof(out)))
        return _Element(self, out) if not failed and out else None

    @staticmethod
    def call(pointer: Any, slot: int, restype: Any, *args: tuple[Any, Any]) -> Any:
        """Method number ``slot`` of a COM object."""
        table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        kind = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *(t for t, _ in args))  # type: ignore[attr-defined]
        return kind(table[slot])(pointer, *(value for _, value in args))

    def step(self, pointer: Any, way: int) -> _Element | None:
        out = ctypes.c_void_p()
        failed = self.call(self._walker, way, ctypes.c_int32, (ctypes.c_void_p, pointer),
                           (ctypes.c_void_p, ctypes.addressof(out)))
        return _Element(self, out) if not failed and out else None

    def window(self, hwnd: int) -> _Element | None:
        out = ctypes.c_void_p()
        failed = self.call(self._p, _ELEMENT_FROM_HANDLE, ctypes.c_int32, (ctypes.c_void_p, hwnd),
                           (ctypes.c_void_p, ctypes.addressof(out)))
        return _Element(self, out) if not failed and out else None


def find_thing(element: Any, kinds: frozenset[int], parent: Any) -> tuple[int, str] | None:
    """(control type, name) of the entry this element belongs to: itself or one of the five around it."""
    for _ in range(6):
        if element is None:
            return None
        kind = element.prop(_P_TYPE)
        if kind in kinds:
            name = element.prop(_P_NAME)
            return (kind, name) if isinstance(name, str) and name.strip() else None
        element = parent(element)
    return None


class _Object:
    """An automation object (IDispatch), by the names of what it has."""

    def __init__(self, uia: _Automation, pointer: Any) -> None:
        self._uia, self._p = uia, pointer

    def __del__(self) -> None:
        self._uia.call(self._p, _RELEASE, ctypes.c_uint32)

    def get(self, name: str, *numbers: int) -> Any:
        """A property, or a method with whole numbers; None when that fails."""
        none, word, which = _GUID(), ctypes.c_wchar_p(name), ctypes.c_int32()
        if self._uia.call(self._p, 5, ctypes.c_int32, (ctypes.c_void_p, ctypes.addressof(none)),  # GetIDsOfNames
                          (ctypes.c_void_p, ctypes.addressof(word)), (ctypes.c_uint32, 1), (ctypes.c_uint32, 0),
                          (ctypes.c_void_p, ctypes.addressof(which))) != 0:
            return None
        args = (_VARIANT * max(1, len(numbers)))(*[_VARIANT(vt=3, value=n) for n in reversed(numbers)])
        params, out = _PARAMS(ctypes.addressof(args), None, len(numbers), 0), _VARIANT()
        if self._uia.call(self._p, 6, ctypes.c_int32, (ctypes.c_int32, which.value), (ctypes.c_void_p, ctypes.addressof(none)),  # Invoke
                          (ctypes.c_uint32, 0), (ctypes.c_uint16, 3), (ctypes.c_void_p, ctypes.addressof(params)),
                          (ctypes.c_void_p, ctypes.addressof(out)), (ctypes.c_void_p, None), (ctypes.c_void_p, None)) != 0:
            return None
        if out.vt == 9:  # VT_DISPATCH: it is kept, so it isn't cleared
            return _Object(self._uia, ctypes.c_void_p(out.value)) if out.value else None
        try:
            if out.vt == 8:
                return ctypes.wstring_at(out.value) if out.value else ""
            return ctypes.c_int64(out.value).value if out.vt == 20 else ctypes.c_int32(out.value & 0xFFFFFFFF).value if out.vt == 3 else None
        finally:
            self._uia.variant_clear(ctypes.byref(out))


def files_called(name: str, folders: Any) -> tuple[str, ...]:
    """Every file or folder in ``folders`` that Explorer may show under this name (it hides endings). None at
    all when one of the folders can't be read."""
    wanted, found = name.casefold(), []
    try:
        for folder in folders:
            with os.scandir(folder) as entries:
                found += [e.path for e in entries if wanted in (e.name.casefold(), os.path.splitext(e.name)[0].casefold())]
    except OSError:
        return ()
    return tuple(sorted(found))


def _page(host: Any) -> str | None:
    """The address of the page in this element (a Document says it as its value; a line for each when there are
    several), None when one of them doesn't."""
    hosts = [host] if host.prop(_P_TYPE) == _DOCUMENT else [c for c in host.children() if c.prop(_P_TYPE) == _DOCUMENT] or [host]
    values = [h.prop(_P_VALUE) for h in hosts]
    return "\n".join(v.strip() for v in values) if all(isinstance(v, str) and v.strip() for v in values) else None


def find_address(window: Any, clock: Any = time.monotonic) -> str | None:
    """What this browser window shows: a line for each page in it and for the address bar. None when that
    can't be told for sure: no page, one without an address, or a window with too much in it."""
    until, pages, bars = clock() + MAX_SECONDS, set(), set()
    todo: deque[tuple[Any, bool]] = deque([(window, False)])
    for _ in range(MAX_ELEMENTS):
        if not todo:
            break
        if clock() > until:
            return None
        element, in_toolbar = todo.popleft()
        kind = element.prop(_P_TYPE)
        cls = element.prop(_P_CLASS)
        if kind == _DOCUMENT or cls == _PAGE_CLASS:
            page = _page(element)
            if page is None:
                # (Edge and Chrome keep empty frames of their own, a "WebView" or "HubWebView", beside the page.)
                if kind == _DOCUMENT and cls and cls != _PAGE_CLASS and element.prop(_P_AUTOMATION_ID) != _ROOT_ID:
                    todo.extend((child, in_toolbar) for child in element.children())
                    continue
                return None
            pages.update(page.split("\n"))
            continue
        if kind in (_EDIT, _COMBO) and (in_toolbar or cls == _BAR_CLASS or element.prop(_P_AUTOMATION_ID) == _BAR_ID):
            value = element.prop(_P_VALUE)  # (it may be a field to search the page: it can only make it stricter)
            if isinstance(value, str) and value.strip():
                bars.add(value.strip())
        todo.extend((child, in_toolbar or kind == _TOOLBAR) for child in element.children())
    return "\n".join(sorted(pages | bars)) if pages and not todo else None


def pages_around(element: Any, parent: Any) -> set[str] | None:
    """The addresses of the pages this element lies in: a frame of another site, too. None: that can't be told
    (no element, too deep, or the innermost page doesn't tell its address)."""
    out: set[str] = set()
    if element is None:
        return None
    for _ in range(MAX_DEPTH):
        if element is None:
            return out
        if element.prop(_P_TYPE) == _DOCUMENT:
            value = element.prop(_P_VALUE)
            if isinstance(value, str) and value.strip():
                out.add(value.strip())
            elif not out:
                return None
        element = parent(element)
    return None


_automation: _Automation | None = None
_silent: set[int] = set()  # windows that told nothing the last time: they aren't waited for again


def _ready() -> _Automation:
    global _automation
    if _automation is None:
        _automation = _Automation()
    return _automation


def thing_name(x: int, y: int, *, files: bool = False) -> tuple[bool, str] | None:
    """(is it a menu's entry, its name) of what is at this point, None when it can't be read. ``files``: a file
    in a list, else a button or an entry of a menu."""
    if sys.platform != "win32":
        return None
    try:
        uia = _ready()
        kinds = frozenset({_LIST_ITEM, _DATA_ITEM}) if files else frozenset({_BUTTON, _MENU_ITEM})
        found = find_thing(uia.at(x, y), kinds, lambda e: uia.step(e._p, _PARENT))
        return (found[0] == _MENU_ITEM, found[1]) if found else None
    except Exception:  # noqa: BLE001 - it can't be told: the person is asked
        log.debug("Reading what is under the pointer failed", exc_info=True)
        return None


def open_folders(hwnd: int) -> tuple[str, ...]:
    """The folders an Explorer window shows, one for each of its tabs. () when one can't be read."""
    if sys.platform != "win32":
        return ()
    try:
        shell = _ready().make(_SHELL_WINDOWS, _IDISPATCH, 4)
        folders = []
        for i in range(shell.get("Count") or 0):
            window = shell.get("Item", i)
            if window is None or window.get("HWND") != hwnd:
                continue
            path: Any = window
            for name in ("Document", "Folder", "Self", "Path"):
                path = path.get(name) if isinstance(path, _Object) else None
            if not isinstance(path, str) or not os.path.isdir(path):
                return ()
            folders.append(path)
        return tuple(folders)
    except Exception:  # noqa: BLE001 - it can't be told: the person is asked
        log.debug("Reading Explorer's folder failed", exc_info=True)
        return ()


def browser_address(hwnd: int, point: tuple[int, int] | None = None) -> str | None:
    """What ``find_address`` says of a browser window, with the frame at ``point`` (or where the keys go), None
    when it can't be read. For one thread (the screen worker)."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        uia = _ready()
        for last in (hwnd in _silent, True):
            window = uia.window(hwnd)
            inner = pages_around(uia.at(*point) if point else uia.focused(), lambda e: uia.step(e._p, _PARENT))
            found = find_address(window) if window is not None else None
            if found is not None and inner is not None:
                _silent.discard(hwnd)
                return "\n".join(sorted({*found.split("\n"), *inner}))
            if last:
                break
            time.sleep(0.4)  # (a browser starts to tell about its pages when it is asked for the first time)
        _silent.add(hwnd)
        return None
    except Exception:  # noqa: BLE001 - it can't be told: the person is asked
        log.debug("Reading a browser's address failed", exc_info=True)
        return None
