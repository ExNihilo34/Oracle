"""The Mac side of winsys: LaunchAgent, app window, quit file, power, appearance, dialogs."""

from __future__ import annotations

import plistlib
import subprocess
import sys
import time

import pytest

from oracle import macsys, winsys


def _done(stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], returncode, stdout, "")


def test_every_other_test_runs_as_if_not_on_a_mac(request):
    """On a Mac, a test about Windows or the plain fallback must not reach real Mac dialogs or
    LaunchAgents: conftest's autouse fixture switches winsys.IS_MAC off (a test about the Mac
    switches it on again itself)."""
    assert "_not_a_mac_unless_asked" in request.fixturenames
    assert winsys.IS_MAC is False


def test_launch_agent_round_trip(tmp_path):
    cmd = "'/Applications/Oracle.app/Contents/MacOS/Oracle' --autostart"
    macsys.set_start_at_login(True, cmd, home=tmp_path)
    path = macsys.agent_path(tmp_path)
    data = plistlib.loads(path.read_bytes())
    assert data["Label"] == macsys.LABEL
    assert data["ProgramArguments"] == ["/Applications/Oracle.app/Contents/MacOS/Oracle", "--autostart"]
    assert data["RunAtLoad"] is True
    assert macsys.same_command(macsys.agent_command(tmp_path), cmd)
    macsys.set_start_at_login(False, cmd, home=tmp_path)
    assert not path.exists()
    assert macsys.agent_command(tmp_path) is None
    macsys.set_start_at_login(False, cmd, home=tmp_path)  # already off: fine


def test_launch_agent_disabled_or_broken_counts_as_off(tmp_path):
    path = macsys.agent_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a plist")
    assert macsys.agent_command(tmp_path) is None
    path.write_bytes(plistlib.dumps({"Label": macsys.LABEL, "ProgramArguments": ["/x"], "Disabled": True}))
    assert macsys.agent_command(tmp_path) is None


def test_same_command():
    assert macsys.same_command("/a/b --autostart", "'/a/./b' --autostart")
    assert not macsys.same_command("/a/b --autostart", "/a/c --autostart")
    assert not macsys.same_command("/a/b", "/a/b --autostart")
    assert not macsys.same_command("", "/a/b")
    assert not macsys.same_command("'unclosed", "/a/b")


@pytest.mark.skipif(sys.platform == "win32", reason="Mac paths")
def test_app_bundle():
    assert macsys.app_bundle("/Applications/Oracle.app/Contents/MacOS/Oracle") == "/Applications/Oracle.app"
    assert macsys.app_bundle("/usr/bin/python3") is None


def test_app_command_on_a_mac(monkeypatch):
    monkeypatch.setattr(winsys, "IS_MAC", True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/Applications/Oracle.app/Contents/MacOS/Oracle")
    assert winsys.app_command() == "/Applications/Oracle.app/Contents/MacOS/Oracle --autostart"
    monkeypatch.delattr(sys, "frozen")
    monkeypatch.setattr(sys, "executable", "/Users/me/my env/bin/python3")
    assert winsys.app_command(False) == "'/Users/me/my env/bin/python3' -m oracle"


def test_find_app_browser(tmp_path):
    assert macsys.find_app_browser([tmp_path]) is None
    edge = tmp_path / "Microsoft Edge.app/Contents/MacOS/Microsoft Edge"
    edge.parent.mkdir(parents=True)
    edge.write_text("")
    edge.chmod(0o755)
    assert macsys.find_app_browser([tmp_path]) == str(edge)
    chrome = tmp_path / "Google Chrome.app/Contents/MacOS/Google Chrome"
    chrome.parent.mkdir(parents=True)
    chrome.write_text("")
    chrome.chmod(0o755)
    assert macsys.find_app_browser([tmp_path]) == str(chrome)  # Chrome first


def test_quit_file_is_watched_and_removed(tmp_path):
    lock = tmp_path / "OracleLocalAI.lock"
    q = macsys.quit_file(lock)
    q.touch()  # a stale request from before start doesn't count
    called = []
    t = macsys.watch_quit_file(q, lambda: called.append(1), poll=0.02)
    time.sleep(0.1)
    assert not called
    q.touch()
    t.join(2)
    assert called == [1] and not q.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="flock is for Linux and macOS")
def test_lock_held(tmp_path):
    import fcntl
    import os

    lock = tmp_path / "x.lock"
    assert macsys.lock_held(lock) is False  # no file
    fd = os.open(lock, os.O_RDWR | os.O_CREAT)
    assert macsys.lock_held(lock) is False
    # flock locks belong to the open file description: a second description sees the first one's lock.
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        assert macsys.lock_held(lock) is True
    finally:
        os.close(fd)
    assert macsys.lock_held(lock) is False


@pytest.mark.parametrize(("text", "expected"), [
    ("Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t85%; discharging", True),
    ("Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t100%; charged", False),
    ("Now drawing from 'AC Power'\n", False),
    ("", False),
])
def test_on_battery(text, expected):
    assert macsys.on_battery(run=lambda *a, **k: _done(text)) is expected


def test_menu_bar_colour():
    assert macsys.menu_bar_is_light(run=lambda *a, **k: _done("Dark\n")) is False
    assert macsys.menu_bar_is_light(run=lambda *a, **k: _done("", 1)) is True  # key missing: Light


def test_question_passes_text_as_arguments(monkeypatch):
    seen = {}

    def fake_run(args, timeout=10.0):
        seen["args"] = args
        return _done("Yes\n")

    monkeypatch.setattr(macsys, "_run", fake_run)
    evil = '" & do shell script "rm -rf ~" & "'
    assert macsys.ask_yes_no("Oracle", evil, 30) is True
    args = seen["args"]
    assert args[0] == "osascript"
    assert args[-3:] == ["Oracle", evil, "30"]
    script = " ".join(args[1:-3])
    assert evil not in script


def test_question_no_and_timeout(monkeypatch):
    monkeypatch.setattr(macsys, "_run", lambda args, timeout=10.0: _done("timeout\n"))
    assert macsys.ask_yes_no("t", "m", 5) is False
    monkeypatch.setattr(macsys, "_run", lambda args, timeout=10.0: _done("", 1))  # "No" is the cancel button
    assert macsys.ask_yes_no("t", "m", 5) is False


def test_winsys_uses_the_mac_question(monkeypatch):
    monkeypatch.setattr(winsys, "IS_MAC", True)
    monkeypatch.setattr(macsys, "ask_yes_no", lambda t, m, s: (t, m) == ("AB", "CD"))
    assert winsys.ask_yes_no("A\x00B", "C\x00D") is True


def test_keep_awake_on_a_mac(monkeypatch):
    calls = []

    class FakeCaffeinate:
        def start(self):
            calls.append("start")
            return True

        def stop(self):
            calls.append("stop")

    monkeypatch.setattr(winsys, "IS_MAC", True)
    monkeypatch.setattr(macsys, "Caffeinate", FakeCaffeinate)
    k = winsys.KeepAwake()
    assert k.set(True) is True and k.active
    assert k.set(True) is True
    assert k.set(False) is False
    k.close()
    assert calls == ["start", "stop"]


def test_start_at_login_through_winsys(monkeypatch, tmp_path):
    monkeypatch.setattr(winsys, "IS_MAC", True)
    monkeypatch.setattr(macsys.Path, "home", classmethod(lambda cls: tmp_path))
    assert winsys.start_at_login_enabled() is False
    winsys.set_start_at_login(True, "/old/Oracle --autostart")
    assert winsys.start_at_login_enabled() is True
    assert winsys.refresh_start_at_login("/new/Oracle --autostart") is True
    assert macsys.agent_command(tmp_path) == "/new/Oracle --autostart"
    winsys.set_start_at_login(False, "/new/Oracle --autostart")
    assert winsys.start_at_login_enabled() is False


def test_lsof_listeners_and_owner(monkeypatch):
    from oracle import llamasrv, procutil

    text = "p4242\ng4242\nf7\np4300\ng4242\nf9\n"
    assert llamasrv.parse_lsof_listeners(text) == [(4242, 4242), (4300, 4242)]
    assert llamasrv.parse_lsof_listeners("") == []
    monkeypatch.setattr(procutil, "run", lambda *a, **k: _done(text))
    assert llamasrv._mac_listener_owner(9000, 4242) == llamasrv.LISTENER_OURS
    assert llamasrv._mac_listener_owner(9000, 1) == llamasrv.LISTENER_OTHER
    monkeypatch.setattr(procutil, "run", lambda *a, **k: _done("", 1))
    assert llamasrv._mac_listener_owner(9000, 4242) == llamasrv.LISTENER_NONE


def test_vm_stat_free_memory():
    from oracle import hardware

    text = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
            "Pages free:                               100.\n"
            "Pages active:                             999.\n"
            "Pages inactive:                            50.\n"
            "Pages speculative:                         10.\n"
            "Pages purgeable:                            5.\n")
    assert hardware.parse_vm_stat(text) == 165 * 16384
    assert hardware.parse_vm_stat("") == 0


def test_system_certificates_only_on_a_mac(monkeypatch):
    import truststore

    from oracle import main

    calls = []
    monkeypatch.setattr(truststore, "inject_into_ssl", lambda: calls.append(1))
    assert main.use_system_certificates("linux") is False
    assert main.use_system_certificates("win32") is False
    assert main.use_system_certificates("darwin") is True
    assert calls == [1]


def test_mac_lan_addresses_from_ifconfig():
    from oracle import remote

    text = ("lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384\n\tinet 127.0.0.1 netmask 0xff000000\n"
            "en0: flags=8863<UP,BROADCAST> mtu 1500\n\tinet6 fe80::1%en0 prefixlen 64\n"
            "\tinet 192.168.1.20 netmask 0xffffff00 broadcast 192.168.1.255\n"
            "utun4: flags=8051<UP> mtu 1280\n\tinet 100.101.102.103 --> 100.101.102.103 netmask 0xffffffff\n")
    assert remote.parse_ifconfig_ipv4s(text) == ["127.0.0.1", "192.168.1.20", "100.101.102.103"]
    assert remote.order_lan_addresses(None, remote.parse_ifconfig_ipv4s(text)) == ["192.168.1.20"]


def test_apple_gpu_memory_follows_wired_limit():
    from oracle import hardware

    gib = 1024 ** 3
    ram = 64 * gib
    assert hardware.apple_gpu_bytes(ram, "") == 48 * gib  # macOS default: 3/4
    assert hardware.apple_gpu_bytes(ram, "0") == 48 * gib  # 0 = the default
    assert hardware.apple_gpu_bytes(ram, "57344\n") == 56 * gib  # sudo sysctl iogpu.wired_limit_mb=57344
    assert hardware.apple_gpu_bytes(ram, 999999) == ram  # never more than the memory
    assert hardware.apple_gpu_bytes(ram, "junk") == 48 * gib


def test_mac_system_info_reads_wired_limit(monkeypatch):
    from types import SimpleNamespace

    from oracle import hardware, procutil

    gib = 1024 ** 3
    answers = {"hw.memsize": str(64 * gib), "iogpu.wired_limit_mb": "57344",
               "machdep.cpu.brand_string": "Apple M5 Pro", "hw.physicalcpu": "18"}

    def run(args, timeout=None):
        if args[0] == "sysctl":
            v = answers.get(args[-1])
            return SimpleNamespace(returncode=0 if v else 1, stdout=v or "", stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="")

    monkeypatch.setattr(procutil, "run", run)
    monkeypatch.setattr(hardware.platform, "machine", lambda: "arm64")
    info = hardware._system_info_macos()
    assert info["gpus"][0]["vramBytes"] == 56 * gib
    del answers["iogpu.wired_limit_mb"]
    assert hardware._system_info_macos()["gpus"][0]["vramBytes"] == 48 * gib
