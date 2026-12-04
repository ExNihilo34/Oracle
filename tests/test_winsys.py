"""Tests for oracle.winsys. Windows paths run against fake winreg/ctypes objects;
the non-Windows fallbacks run for real."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from oracle import procutil, winsys
from oracle.config import ENV_HOME
from oracle.schema import UserError

ROOT = Path(__file__).resolve().parents[1]
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeKey:
    def __init__(self, reg: FakeWinreg, hive: int, path: str, access: int):
        self.reg, self.hive, self.path, self.access = reg, hive, path, access

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.reg.closed += 1
        return False


class FakeWinreg:
    HKEY_CURRENT_USER = 0x80000001
    HKEY_LOCAL_MACHINE = 0x80000002
    KEY_QUERY_VALUE = 0x0001
    KEY_SET_VALUE = 0x0002
    KEY_READ = 0x20019
    REG_SZ = 1
    REG_EXPAND_SZ = 2
    REG_BINARY = 3
    REG_DWORD = 4

    def __init__(self) -> None:
        self.keys: set[tuple[int, str]] = set()
        self.values: dict[tuple[int, str, str], tuple[object, int]] = {}
        self.calls: list[tuple] = []
        self.closed = 0
        self.fail_writes: OSError | None = None

    def _k(self, hive: int, path: str) -> tuple[int, str]:
        return hive, path.lower()

    def put(self, hive: int, path: str, name: str, value: object, kind: int) -> None:
        self.keys.add(self._k(hive, path))
        self.values[(*self._k(hive, path), name)] = (value, kind)

    def CreateKeyEx(self, hive, path, reserved=0, access=0x20006):
        self.calls.append(("CreateKeyEx", hive, path, reserved, access))
        if self.fail_writes:
            raise self.fail_writes
        self.keys.add(self._k(hive, path))
        return FakeKey(self, hive, path, access)

    def OpenKey(self, hive, path, reserved=0, access=0x20019):
        self.calls.append(("OpenKey", hive, path, reserved, access))
        if self._k(hive, path) not in self.keys:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        return FakeKey(self, hive, path, access)

    def SetValueEx(self, key, name, reserved, kind, value):
        assert key.access & self.KEY_SET_VALUE, "key not opened for writing"
        self.calls.append(("SetValueEx", key.hive, key.path, name, reserved, kind, value))
        self.values[(*self._k(key.hive, key.path), name)] = (value, kind)

    def QueryValueEx(self, key, name):
        assert key.access & self.KEY_QUERY_VALUE, "key not opened for reading"
        try:
            return self.values[(*self._k(key.hive, key.path), name)]
        except KeyError:
            raise FileNotFoundError(2, "The system cannot find the file specified") from None

    def DeleteValue(self, key, name):
        assert key.access & self.KEY_SET_VALUE, "key not opened for writing"
        self.calls.append(("DeleteValue", key.hive, key.path, name))
        if self.fail_writes:
            raise self.fail_writes
        try:
            del self.values[(*self._k(key.hive, key.path), name)]
        except KeyError:
            raise FileNotFoundError(2, "The system cannot find the file specified") from None


class FakeKernel32:
    def __init__(self, handle: int = 0x1234, last_error: int = 0) -> None:
        self.handle = handle
        self.last_error = last_error
        self.created: list[tuple] = []
        self.closed: list[int] = []

    def CreateMutexW(self, attrs, initial_owner, name):
        self.created.append((attrs, initial_owner, name))
        return self.handle

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


class FakeUser32:
    def __init__(self, fail: bool = False) -> None:
        self.boxes: list[tuple] = []
        self.fail = fail

    def MessageBoxW(self, hwnd, text, caption, flags):
        if self.fail:
            raise OSError("no desktop")
        self.boxes.append((hwnd, text, caption, flags))
        return 1


@pytest.fixture
def fake_reg(monkeypatch) -> FakeWinreg:
    reg = FakeWinreg()
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "winreg", reg)
    return reg


@pytest.fixture
def not_windows(monkeypatch):
    monkeypatch.setattr(winsys, "IS_WINDOWS", False)
    monkeypatch.setattr(winsys, "winreg", None)


@pytest.fixture
def fresh_instances(monkeypatch):
    held: dict = {}
    monkeypatch.setattr(winsys, "_INSTANCE", held)
    yield held
    for value in held.values():
        if isinstance(value, int) and not winsys.IS_WINDOWS and sys.platform != "win32":
            try:
                os.close(value)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Start at login
# ---------------------------------------------------------------------------

CMD = r'"C:\Users\Alex\AppData\Local\Programs\Oracle\Oracle.exe" --autostart'


def test_enable_writes_the_run_value(fake_reg):
    winsys.set_start_at_login(True, CMD)
    assert ("CreateKeyEx", FakeWinreg.HKEY_CURRENT_USER, RUN_KEY, 0, FakeWinreg.KEY_SET_VALUE) in fake_reg.calls
    assert ("SetValueEx", FakeWinreg.HKEY_CURRENT_USER, RUN_KEY, "Oracle", 0, FakeWinreg.REG_SZ, CMD) in fake_reg.calls
    assert fake_reg.values[(FakeWinreg.HKEY_CURRENT_USER, RUN_KEY.lower(), "Oracle")] == (CMD, FakeWinreg.REG_SZ)
    assert winsys.start_at_login_enabled() is True
    assert fake_reg.closed >= 2  # keys are closed again


def test_disable_deletes_the_run_value(fake_reg):
    winsys.set_start_at_login(True, CMD)
    winsys.set_start_at_login(False, "")
    assert ("DeleteValue", FakeWinreg.HKEY_CURRENT_USER, RUN_KEY, "Oracle") in fake_reg.calls
    assert winsys.start_at_login_enabled() is False
    winsys.set_start_at_login(False, "")  # already off: no error


def test_disable_when_key_missing_is_fine(fake_reg):
    winsys.set_start_at_login(False, "")
    assert winsys.start_at_login_enabled() is False


def test_task_manager_disabled_switch_is_respected_and_cleared(fake_reg):
    hk = FakeWinreg.HKEY_CURRENT_USER
    fake_reg.put(hk, RUN_KEY, "Oracle", CMD, FakeWinreg.REG_SZ)
    fake_reg.put(hk, APPROVED_KEY, "Oracle", b"\x03" + b"\x00" * 11, FakeWinreg.REG_BINARY)
    assert winsys.start_at_login_enabled() is False
    winsys.set_start_at_login(True, CMD)
    assert ("DeleteValue", hk, APPROVED_KEY, "Oracle") in fake_reg.calls
    assert winsys.start_at_login_enabled() is True


def test_task_manager_enabled_switch_is_left_alone(fake_reg):
    hk = FakeWinreg.HKEY_CURRENT_USER
    fake_reg.put(hk, APPROVED_KEY, "Oracle", b"\x02" + b"\x00" * 11, FakeWinreg.REG_BINARY)
    winsys.set_start_at_login(True, CMD)
    assert not any(c[0] == "DeleteValue" for c in fake_reg.calls)
    assert winsys.start_at_login_enabled() is True


@pytest.mark.parametrize("value,kind", [(1, FakeWinreg.REG_DWORD), ("", FakeWinreg.REG_SZ),
                                        ("   ", FakeWinreg.REG_SZ), (b"x", FakeWinreg.REG_BINARY)])
def test_odd_run_values_count_as_off(fake_reg, value, kind):
    fake_reg.put(FakeWinreg.HKEY_CURRENT_USER, RUN_KEY, "Oracle", value, kind)
    assert winsys.start_at_login_enabled() is False


def test_registry_errors_become_plain_english(fake_reg):
    fake_reg.fail_writes = PermissionError(5, "Access is denied")
    with pytest.raises(UserError) as ei:
        winsys.set_start_at_login(True, CMD)
    assert "start with Windows" in ei.value.message
    fake_reg.fail_writes = None
    fake_reg.put(FakeWinreg.HKEY_CURRENT_USER, RUN_KEY, "Oracle", CMD, FakeWinreg.REG_SZ)
    fake_reg.fail_writes = PermissionError(5, "Access is denied")
    with pytest.raises(UserError):
        winsys.set_start_at_login(False, "")


@pytest.mark.parametrize("bad", ["", "   ", "a\nb", "a\rb", "a\x00b", None, 42])
def test_bad_commands_are_rejected_before_touching_the_registry(fake_reg, bad):
    with pytest.raises(ValueError):
        winsys.set_start_at_login(True, bad)
    assert not fake_reg.calls


PORTABLE = r'"C:\Users\Alex\Downloads\Oracle-v1.0.0-portable\Oracle.exe" --autostart'


def test_refresh_repoints_a_run_value_left_by_another_copy(fake_reg):
    # The portable zip ran once (and registered itself), then the same version was installed:
    # the Run value must follow the installed Oracle.exe, or Oracle won't start once the
    # Downloads folder is deleted while the setting still shows as on.
    hk = FakeWinreg.HKEY_CURRENT_USER
    fake_reg.put(hk, RUN_KEY, "Oracle", PORTABLE, FakeWinreg.REG_SZ)
    assert winsys.refresh_start_at_login(CMD) is True
    assert fake_reg.values[(hk, RUN_KEY.lower(), "Oracle")] == (CMD, FakeWinreg.REG_SZ)
    fake_reg.calls.clear()
    assert winsys.refresh_start_at_login(CMD.upper().replace('"', "")) is True  # same program: no write
    assert not any(c[0] == "SetValueEx" for c in fake_reg.calls)


def test_refresh_leaves_start_at_login_off(fake_reg):
    hk = FakeWinreg.HKEY_CURRENT_USER
    assert winsys.refresh_start_at_login(CMD) is False  # not registered
    fake_reg.put(hk, RUN_KEY, "Oracle", PORTABLE, FakeWinreg.REG_SZ)
    fake_reg.put(hk, APPROVED_KEY, "Oracle", b"\x03" + b"\x00" * 11, FakeWinreg.REG_BINARY)
    assert winsys.refresh_start_at_login(CMD) is False  # switched off in Task Manager: respected
    assert fake_reg.values[(hk, RUN_KEY.lower(), "Oracle")] == (PORTABLE, FakeWinreg.REG_SZ)
    assert not any(c[0] in ("SetValueEx", "DeleteValue") for c in fake_reg.calls)


def test_refresh_survives_registry_errors(fake_reg):
    fake_reg.put(FakeWinreg.HKEY_CURRENT_USER, RUN_KEY, "Oracle", PORTABLE, FakeWinreg.REG_SZ)
    fake_reg.fail_writes = PermissionError(5, "Access is denied")
    assert winsys.refresh_start_at_login(CMD) is True


def test_refresh_elsewhere_and_bad_commands(not_windows):
    assert winsys.refresh_start_at_login(CMD) is False
    with pytest.raises(ValueError):
        winsys.refresh_start_at_login("")


@pytest.mark.parametrize("a,b,same", [
    (CMD, CMD, True),
    (CMD, CMD.lower(), True),
    (CMD, r"C:\Users\Alex\AppData\Local\Programs\Oracle\Oracle.exe   --autostart", True),
    (CMD, r'"C:\Users\Alex\AppData\Local\Programs\Oracle\.\Oracle.exe" --autostart', True),
    (CMD, PORTABLE, False),
    (CMD, r'"C:\Users\Alex\AppData\Local\Programs\Oracle\Oracle.exe"', False),
    (CMD, '""', False),
])
def test_same_command(a, b, same):
    assert winsys.same_command(a, b) is same


def test_start_at_login_is_a_noop_elsewhere(not_windows):
    winsys.set_start_at_login(True, CMD)
    winsys.set_start_at_login(False, "")
    assert winsys.start_at_login_enabled() is False


# ---------------------------------------------------------------------------
# app_command / is_frozen
# ---------------------------------------------------------------------------


def test_app_command_frozen(monkeypatch):
    exe = r"C:\Users\Alex\AppData\Local\Programs\Oracle\Oracle.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", exe)
    assert winsys.is_frozen() is True
    assert winsys.app_command() == f'"{exe}" --autostart'
    assert winsys.app_command(autostart=False) == f'"{exe}"'


def test_app_command_from_source_prefers_pythonw(monkeypatch, tmp_path):
    monkeypatch.delattr(sys, "frozen", raising=False)
    python = tmp_path / "Scripts" / "python.exe"
    python.parent.mkdir()
    python.write_text("")
    monkeypatch.setattr(sys, "executable", str(python))
    assert winsys.is_frozen() is False
    assert winsys.app_command() == f'"{python}" -m oracle --autostart'
    (python.parent / "pythonw.exe").write_text("")
    assert winsys.app_command() == f'"{python.parent / "pythonw.exe"}" -m oracle --autostart'
    assert winsys.app_command(False) == f'"{python.parent / "pythonw.exe"}" -m oracle'


def test_quote_handles_awkward_paths():
    assert winsys._quote(r"C:\Program Files\Oracle\Oracle.exe") == r'"C:\Program Files\Oracle\Oracle.exe"'
    assert winsys._quote("C:\\odd dir\\") == subprocess.list2cmdline(["C:\\odd dir\\"])
    assert winsys._quote('a"b') == subprocess.list2cmdline(['a"b'])


# ---------------------------------------------------------------------------
# open_ui
# ---------------------------------------------------------------------------


class FakePopen:
    launched: list[tuple] = []
    fail: OSError | None = None

    def __init__(self, args, **kwargs):
        if FakePopen.fail:
            raise FakePopen.fail
        FakePopen.launched.append((args, kwargs))

    def poll(self):
        return None


@pytest.fixture
def browser(monkeypatch):
    opened: list[tuple] = []
    monkeypatch.setattr(winsys.webbrowser, "open", lambda url, new=0: opened.append((url, new)) or True)
    FakePopen.launched = []
    FakePopen.fail = None
    monkeypatch.setattr(winsys.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(winsys, "_CHILDREN", [])
    return opened


URL = "http://127.0.0.1:8484/"


def test_open_ui_uses_an_edge_app_window(monkeypatch, browser):
    edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "find_edge", lambda: edge)
    winsys.open_ui(URL + "#/settings")
    assert not browser
    (args, kwargs), = FakePopen.launched
    assert args == [edge, f"--app={URL}#/settings", "--new-window"]
    assert not any(a.startswith("--user-data-dir") for a in args)  # default profile
    assert kwargs["creationflags"] & procutil.CREATE_NO_WINDOW
    assert "startupinfo" not in kwargs  # SW_HIDE would hide Edge's window
    assert kwargs["stdin"] == subprocess.DEVNULL


def test_open_ui_falls_back_to_the_browser(monkeypatch, browser):
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "find_edge", lambda: None)
    winsys.open_ui(URL)
    assert browser == [(URL, 2)]


def test_open_ui_falls_back_when_edge_fails_to_start(monkeypatch, browser):
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "find_edge", lambda: r"C:\Edge\msedge.exe")
    FakePopen.fail = PermissionError(5, "Access is denied")
    winsys.open_ui(URL)
    assert browser == [(URL, 2)]


def test_open_ui_as_browser_never_starts_edge(monkeypatch, browser):
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "find_edge", lambda: pytest.fail("must not look for Edge"))
    winsys.open_ui(URL, as_app=False)
    assert browser == [(URL, 2)] and not FakePopen.launched


def test_open_ui_elsewhere_uses_the_default_browser(not_windows, browser):
    winsys.open_ui("https://pc.tail1234.ts.net/")
    assert browser == [("https://pc.tail1234.ts.net/", 2)] and not FakePopen.launched


def test_open_ui_survives_browser_errors(not_windows, monkeypatch):
    def boom(url, new=0):
        raise RuntimeError("no browser")

    monkeypatch.setattr(winsys.webbrowser, "open", boom)
    winsys.open_ui(URL)  # logged, not raised


@pytest.mark.parametrize("bad", ["", "file:///C:/Windows/win.ini", "javascript:alert(1)", "http://",
                                 "http://a b/", "--app=http://x", "http://x/\n--flag", "ftp://x/", None, 5,
                                 "http://" + "a" * 5000])
def test_open_ui_rejects_non_http_urls(browser, bad):
    with pytest.raises(ValueError):
        winsys.open_ui(bad)
    assert not browser and not FakePopen.launched


def test_edge_candidates_order():
    env = {"ProgramFiles(x86)": r"C:\Program Files (x86)", "ProgramFiles": r"C:\Program Files",
           "LOCALAPPDATA": r"C:\Users\Alex\AppData\Local"}
    assert winsys._edge_candidates(env) == [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Users\Alex\AppData\Local\Microsoft\Edge\Application\msedge.exe",
    ]
    assert winsys._edge_candidates({}) == []
    same = {"ProgramFiles(x86)": r"C:\PF", "ProgramFiles": r"c:\pf"}
    assert len(winsys._edge_candidates(same)) == 1


def test_find_edge_checks_folders_then_app_paths(monkeypatch, tmp_path, fake_reg):
    local = tmp_path / "local"
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "pf86"))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    # The candidate paths are Windows-style; map them onto tmp_path for this Linux run.
    monkeypatch.setattr(winsys, "_edge_candidates",
                        lambda env: [str(Path(env[v]) / "msedge.exe") for v in ("ProgramFiles(x86)", "ProgramFiles",
                                                                                "LOCALAPPDATA")])
    assert winsys.find_edge() is None
    reg_edge = tmp_path / "registered" / "msedge.exe"
    reg_edge.parent.mkdir()
    reg_edge.write_text("")
    fake_reg.put(FakeWinreg.HKEY_LOCAL_MACHINE, winsys.APP_PATHS_KEY, "", f'"{reg_edge}"', FakeWinreg.REG_SZ)
    assert winsys.find_edge() == str(reg_edge)
    local.mkdir()
    (local / "msedge.exe").write_text("")
    assert winsys.find_edge() == str(local / "msedge.exe")


def test_find_edge_elsewhere_is_none(not_windows):
    assert winsys.find_edge() is None


# ---------------------------------------------------------------------------
# single_instance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["", "a/b", "Local\\x", "..\\x", "a b", "x" * 201, None])
def test_single_instance_rejects_bad_names(fresh_instances, bad):
    with pytest.raises(ValueError):
        winsys.single_instance(bad)


def test_single_instance_windows_first(monkeypatch, fresh_instances):
    k32 = FakeKernel32(handle=0x1234, last_error=0)
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "_kernel32", k32)
    monkeypatch.setattr(winsys, "_get_last_error", lambda: k32.last_error)
    assert winsys.single_instance() is True
    assert k32.created == [(None, False, "Local\\OracleLocalAI")]
    assert fresh_instances["OracleLocalAI"] == 0x1234 and not k32.closed
    assert winsys.single_instance() is True  # already ours: no second mutex
    assert len(k32.created) == 1


def test_single_instance_windows_second(monkeypatch, fresh_instances):
    k32 = FakeKernel32(handle=0x99, last_error=winsys.ERROR_ALREADY_EXISTS)
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "_kernel32", k32)
    monkeypatch.setattr(winsys, "_get_last_error", lambda: k32.last_error)
    assert winsys.single_instance("OracleLocalAI-0123456789") is False
    assert k32.created[0][2] == "Local\\OracleLocalAI-0123456789"
    assert k32.closed == [0x99] and not fresh_instances


def test_single_instance_windows_failure_lets_oracle_start(monkeypatch, fresh_instances):
    k32 = FakeKernel32(handle=0, last_error=5)
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "_kernel32", k32)
    monkeypatch.setattr(winsys, "_get_last_error", lambda: k32.last_error)
    assert winsys.single_instance() is True
    assert not fresh_instances


def _probe(home: Path, name: str) -> str:
    code = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(ROOT)!r})
        from oracle import winsys
        print(winsys.single_instance({name!r}))
    """)
    env = dict(os.environ, **{ENV_HOME: str(home)})
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


@pytest.mark.skipif(sys.platform == "win32", reason="lock-file fallback is for Linux/macOS")
def test_single_instance_lock_file_for_real(monkeypatch, tmp_path, fresh_instances):
    monkeypatch.setattr(winsys, "IS_WINDOWS", False)
    home = tmp_path / "home"
    monkeypatch.setenv(ENV_HOME, str(home))
    assert winsys.single_instance("OracleTest") is True
    lock = home / "OracleTest.lock"
    assert lock.exists() and lock.read_text().strip() == str(os.getpid())
    assert winsys.single_instance("OracleTest") is True  # same process, already held
    assert _probe(home, "OracleTest") == "False"  # a second Oracle
    assert _probe(home, "OtherName") == "True"
    os.close(fresh_instances.pop("OracleTest"))  # we exit...
    assert _probe(home, "OracleTest") == "True"  # ...and the next one may start


@pytest.mark.skipif(sys.platform == "win32", reason="lock-file fallback is for Linux/macOS")
def test_single_instance_lock_problems_fail_open(monkeypatch, tmp_path, fresh_instances):
    monkeypatch.setattr(winsys, "IS_WINDOWS", False)
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    monkeypatch.setenv(ENV_HOME, str(blocker))  # data dir can't be created
    assert winsys.single_instance("OracleTest") is True


# ---------------------------------------------------------------------------
# show_error
# ---------------------------------------------------------------------------


def test_show_error_uses_a_message_box_on_windows(monkeypatch):
    u32 = FakeUser32()
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "_user32", u32)
    winsys.show_error("Oracle", "Port 8484 is in use.\x00")
    (hwnd, text, caption, flags), = u32.boxes
    assert hwnd is None and text == "Port 8484 is in use." and caption == "Oracle"
    assert flags & winsys.MB_ICONERROR


def test_show_error_falls_back_to_stderr(monkeypatch, capsys):
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "_user32", FakeUser32(fail=True))
    winsys.show_error("Oracle", "Something broke")
    assert "Oracle: Something broke" in capsys.readouterr().err


def test_show_error_elsewhere_prints(not_windows, capsys):
    winsys.show_error("Oracle", "Something broke")
    assert capsys.readouterr().err == "Oracle: Something broke\n"


def test_show_error_without_stderr(not_windows, monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)  # pythonw.exe has no console
    winsys.show_error("Oracle", "nobody sees this")


def test_show_info_uses_an_information_box_on_windows(monkeypatch):
    u32 = FakeUser32()
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "_user32", u32)
    winsys.show_info("Connect a device", "Enter this code:\n\nABCD-EFGH\x00")
    (hwnd, text, caption, flags), = u32.boxes
    assert hwnd is None and text == "Enter this code:\n\nABCD-EFGH" and caption == "Connect a device"
    assert flags & 0xF0 == winsys.MB_ICONINFORMATION  # MB_ICONMASK: the "i" icon, not the error one
    assert flags & winsys.MB_TOPMOST and flags & winsys.MB_SETFOREGROUND


def test_show_info_elsewhere_prints_but_never_logs(not_windows, capsys, caplog):
    caplog.set_level("DEBUG")
    winsys.show_info("Connect a device", "ABCD-EFGH")
    assert capsys.readouterr().err == "Connect a device: ABCD-EFGH\n"
    assert "ABCD-EFGH" not in caplog.text  # the log can be read by paired devices


def test_show_info_falls_back_to_stderr(monkeypatch, capsys):
    monkeypatch.setattr(winsys, "IS_WINDOWS", True)
    monkeypatch.setattr(winsys, "_user32", FakeUser32(fail=True))
    winsys.show_info("Connect a device", "ABCD-EFGH")
    assert "Connect a device: ABCD-EFGH" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Taskbar colour
# ---------------------------------------------------------------------------

PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


@pytest.mark.parametrize("value, kind, light", [
    (1, FakeWinreg.REG_DWORD, True),
    (0, FakeWinreg.REG_DWORD, False),
    (2, FakeWinreg.REG_DWORD, False),
    ("1", FakeWinreg.REG_SZ, False),
    (b"\x01\x00\x00\x00", FakeWinreg.REG_BINARY, False),
    (True, FakeWinreg.REG_DWORD, False),
])
def test_taskbar_is_light_reads_system_uses_light_theme(fake_reg, value, kind, light):
    fake_reg.put(FakeWinreg.HKEY_CURRENT_USER, PERSONALIZE, "SystemUsesLightTheme", value, kind)
    assert winsys.taskbar_is_light() is light
    assert ("OpenKey", FakeWinreg.HKEY_CURRENT_USER, PERSONALIZE, 0, FakeWinreg.KEY_QUERY_VALUE) in fake_reg.calls


def test_taskbar_is_dark_when_the_value_or_key_is_missing(fake_reg):
    assert winsys.taskbar_is_light() is False  # no key (older Windows)
    fake_reg.put(FakeWinreg.HKEY_CURRENT_USER, PERSONALIZE, "AppsUseLightTheme", 1, FakeWinreg.REG_DWORD)
    assert winsys.taskbar_is_light() is False  # light apps, dark taskbar


def test_taskbar_is_dark_on_any_registry_error(fake_reg, monkeypatch):
    fake_reg.put(FakeWinreg.HKEY_CURRENT_USER, PERSONALIZE, "SystemUsesLightTheme", 1, FakeWinreg.REG_DWORD)
    assert winsys.taskbar_is_light() is True

    def broken(*a, **k):
        raise RuntimeError("registry is having a bad day")

    monkeypatch.setattr(fake_reg, "QueryValueEx", broken)
    assert winsys.taskbar_is_light() is False
    monkeypatch.setattr(fake_reg, "OpenKey", lambda *a, **k: (_ for _ in ()).throw(PermissionError(5, "denied")))
    assert winsys.taskbar_is_light() is False


def test_taskbar_is_dark_elsewhere(not_windows):
    assert winsys.taskbar_is_light() is False
