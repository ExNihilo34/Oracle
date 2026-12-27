"""The address in a browser's address bar, read through Windows UI Automation (Oracle 3.12).

A web page chooses its title but not its address, so screen control looks at the address before it acts
in a browser (``risks.address``). Read only, with ctypes and the raw COM interfaces (no package needed).
The pages themselves (elements of the type Document) are never entered: it stays quick on a long page,
and a page can't show a false address bar.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from collections import deque
from typing import Any

log = logging.getLogger(__name__)

MAX_ELEMENTS = 700
MAX_SECONDS = 1.5
# UI Automation's own numbers (UIAutomationClient.h): properties, control types, slots in the interfaces.
_P_TYPE, _P_AUTOMATION_ID, _P_CLASS, _P_VALUE = 30003, 30011, 30012, 30045
_EDIT, _COMBO, _TOOLBAR, _DOCUMENT = 50004, 50003, 50021, 50030
_RELEASE = 2
_ELEMENT_FROM_HANDLE, _RAW_VIEW_WALKER = 6, 16
_FIRST_CHILD, _NEXT_SIBLING = 4, 6
_GET_PROPERTY = 10
_BAR_CLASS, _BAR_ID = "OmniboxViewViews", "urlbar-input"  # Chrome, Edge, Brave ...; Firefox
_PAGE_CLASS = "Chrome_RenderWidgetHostHWND"


class _GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_uint8 * 8)]


class _VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_uint16), ("r1", ctypes.c_uint16), ("r2", ctypes.c_uint16), ("r3", ctypes.c_uint16),
                ("value", ctypes.c_uint64), ("more", ctypes.c_uint64)]


_CLSID = _GUID(0xFF48DBA4, 0x60EF, 0x4201, (ctypes.c_uint8 * 8)(0xAA, 0x87, 0x54, 0x10, 0x3E, 0xEF, 0x59, 0x4E))
_IID = _GUID(0x30CBE57D, 0xD9D0, 0x452A, (ctypes.c_uint8 * 8)(0xAB, 0x13, 0x7A, 0xC5, 0xAC, 0x48, 0x25, 0xEE))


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
        made = ctypes.c_void_p()
        create = ole.CoCreateInstance
        create.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
        create.restype = ctypes.c_int32
        if create(ctypes.byref(_CLSID), None, 1, ctypes.byref(_IID), ctypes.byref(made)) != 0 or not made:
            raise OSError("UI Automation is not available")
        self._p = made
        self._walker = ctypes.c_void_p()
        if self.call(made, _RAW_VIEW_WALKER, ctypes.c_int32, (ctypes.c_void_p, ctypes.addressof(self._walker))) != 0:
            raise OSError("UI Automation has no walker")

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


def find_address(window: Any, clock: Any = time.monotonic) -> str | None:
    """What the address bar of this browser window says; None when none was found."""
    until, guess = clock() + MAX_SECONDS, None
    todo: deque[tuple[Any, bool]] = deque([(window, False)])
    for _ in range(MAX_ELEMENTS):
        if not todo or clock() > until:
            break
        element, in_toolbar = todo.popleft()
        kind = element.prop(_P_TYPE)
        if kind == _DOCUMENT:
            continue
        cls = element.prop(_P_CLASS)
        if cls == _PAGE_CLASS:
            continue
        if kind in (_EDIT, _COMBO):
            if cls == _BAR_CLASS or element.prop(_P_AUTOMATION_ID) == _BAR_ID:
                value = element.prop(_P_VALUE)
                return value if isinstance(value, str) else None
            if kind == _EDIT and in_toolbar and guess is None:
                guess = element
        todo.extend((child, in_toolbar or kind == _TOOLBAR) for child in element.children())
    value = guess.prop(_P_VALUE) if guess is not None else None
    return value if isinstance(value, str) else None


_automation: _Automation | None = None


def browser_address(hwnd: int) -> str | None:
    """The address a browser window shows ("" for an empty new tab), None when it can't be read. For one
    thread (the screen worker)."""
    global _automation
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        if _automation is None:
            _automation = _Automation()
        window = _automation.window(hwnd)
        return find_address(window) if window is not None else None
    except Exception:  # noqa: BLE001 - it can't be told: the person is asked
        log.debug("Reading a browser's address failed", exc_info=True)
        return None
