"""Oracle's own icon in the Windows taskbar (Oracle 3.10): oracle.taskbar."""

from __future__ import annotations

import ctypes
import sys

import pytest

from oracle import taskbar


def test_only_oracles_own_window_of_edge_is_claimed():
    for app_id in ("MSEdge.127.0.0.1_/", "MSEdge.127.0.0.1_/.UserData.Default", "MSEdge.localhost_/"):
        assert taskbar.is_oracles(app_id, "Oracle") and taskbar.is_oracles(app_id, "A chat – Oracle")
        assert not taskbar.is_oracles(app_id, "Jupyter")  # another program's page on this PC
        assert not taskbar.is_oracles(app_id, "Oracle and more")
    for app_id in ("", "MSEdge", "MSEdge.example.com_/", "Chrome._crx_abc", "MSEdge.127.0.0.1.evil.com_/"):
        assert not taskbar.is_oracles(app_id, "Oracle")
    assert taskbar.is_oracles(taskbar.APP_ID, "127.0.0.1_/")  # claimed before


def test_nothing_happens_from_source():
    assert taskbar.installed() is None
    assert taskbar.claim() == 0 and taskbar.mark_shortcuts() == 0
    taskbar.claim_new()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_a_window_gets_oracles_identity(monkeypatch):
    user = ctypes.windll.user32
    user.CreateWindowExW.restype = ctypes.c_void_p
    hwnd = user.CreateWindowExW(0, "Static", "A chat – Oracle", 0, 0, 0, 10, 10, None, None, None, None)
    monkeypatch.setattr(taskbar, "_edge_windows", lambda: [hwnd])
    program = taskbar.Program(r'"C:\Oracle\Oracle.exe"', r"C:\Oracle\Oracle.exe")
    try:
        assert taskbar.claim(program) == 0  # nothing says that it is Edge's window of this address
        with taskbar._Com():
            store = taskbar._window_store(hwnd)
            store.set(taskbar.ID, "MSEdge.127.0.0.1_/")
            store.commit()
            store.close()
        assert taskbar.claim(program) == 1 and taskbar.claim(program) == 0
        with taskbar._Com():
            store = taskbar._window_store(hwnd)
            assert [store.get(k) for k in (taskbar.ID, taskbar.RELAUNCH_COMMAND, taskbar.RELAUNCH_NAME, taskbar.RELAUNCH_ICON)] == [
                taskbar.APP_ID, program.command, "Oracle", r"C:\Oracle\Oracle.exe,0"]
            store.close()
    finally:
        user.DestroyWindow(ctypes.c_void_p(hwnd))
