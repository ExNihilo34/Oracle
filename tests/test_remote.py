"""Tests for oracle.remote.

The tailscale CLI is faked by a small Python script (written to tmp_path) whose
behaviour is driven by environment variables; it keeps the serve config in a
JSON file so enable/disable/status interact like the real thing, and logs every
invocation so tests can check exactly which commands ran (never `funnel`).
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import time
import types
from pathlib import Path

import pytest

from oracle import remote
from oracle.remote import (
    RemoteManager,
    ServeConflict,
    ServeInfo,
    Tailscale,
    TSStatus,
    explain_cli_error,
    find_login_url,
    is_lan_ipv4,
    is_local_target,
    order_lan_addresses,
    parse_json_output,
    parse_serve_status,
    parse_status,
)
from oracle.schema import UserError

PORT = 8484
DNS = "oracle-pc.tail1234.ts.net"
TS_URL = f"https://{DNS}"
CONSENT_URL = "https://login.tailscale.com/f/serve?node=nX7abc123CNTRL"
LOCAL = f"http://127.0.0.1:{PORT}"

FAKE_TS = r'''
import json, os, sys, time

args = sys.argv[1:]
env = os.environ.get
if env("FAKE_TS_LOG"):
    with open(env("FAKE_TS_LOG"), "a", encoding="utf-8") as f:
        f.write(json.dumps(args) + "\n")
if env("FAKE_TS_PIDFILE"):
    with open(env("FAKE_TS_PIDFILE"), "a", encoding="utf-8") as f:
        f.write(f"{os.getpid()} {' '.join(args)}\n")

state = env("FAKE_TS_STATE", "running")
https = env("FAKE_TS_HTTPS", "1") == "1"
dns = env("FAKE_TS_DNS", "oracle-pc.tail1234.ts.net.")
serve_file = env("FAKE_TS_SERVE_FILE")
slow = float(env("FAKE_TS_SLOW", "0"))
if slow:
    time.sleep(slow)


def load():
    if serve_file and os.path.exists(serve_file):
        with open(serve_file, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save(cfg):
    with open(serve_file, "w", encoding="utf-8") as f:
        json.dump(cfg, f)


def apply_serve(target):
    host = dns.rstrip(".") + ":443"
    cfg = load()
    cfg.setdefault("TCP", {})["443"] = {"HTTPS": True}
    cfg.setdefault("Web", {}).setdefault(host, {"Handlers": {}})["Handlers"]["/"] = {"Proxy": target}
    cfg.pop("AllowFunnel", None)
    save(cfg)


if args == ["status", "--json"]:
    if state == "down":
        sys.stderr.write("failed to connect to local tailscaled; it doesn't appear to be running\n")
        sys.exit(1)
    if state == "hang":
        time.sleep(60)
    if state == "garbage":
        print("this is not json")
        sys.exit(0)
    backend = {"running": "Running", "needslogin": "NeedsLogin", "needslogin-nourl": "NeedsLogin",
               "stopped": "Stopped", "starting": "Starting", "machineauth": "NeedsMachineAuth"}[state]
    up = backend == "Running"
    data = {
        "Version": "1.90.1-t1234",
        "BackendState": backend,
        "AuthURL": "https://login.tailscale.com/a/1a2b3c4d" if state == "needslogin" else "",
        "TailscaleIPs": ["100.101.102.103", "fd7a:115c:a1e0::1"] if up else None,
        "Self": {"DNSName": dns if up else "", "HostName": "oracle-pc",
                 "TailscaleIPs": ["fd7a:115c:a1e0::1", "100.101.102.103"] if up else None, "Online": up},
        "Health": [],
        "MagicDNSSuffix": "tail1234.ts.net",
        "CurrentTailnet": {"Name": "jake@example.com", "MagicDNSSuffix": "tail1234.ts.net",
                           "MagicDNSEnabled": True} if up else None,
        "CertDomains": [dns.rstrip(".")] if https and up else None,
        "Peer": {},
        "User": {},
    }
    if env("FAKE_TS_WARN"):
        print('Warning: client version "1.90.1" != tailscaled server version "1.88.0"')
    print(json.dumps(data, indent=2))
    sys.exit(0)

if args == ["serve", "status", "--json"]:
    if env("FAKE_TS_SERVE_STATUS_FAIL"):
        sys.stderr.write("Access denied: serve config read denied\n")
        sys.exit(1)
    raw = env("FAKE_TS_SERVE_STATUS")
    if raw is not None:
        print(raw)
    else:
        print(json.dumps(load(), indent=2))
    sys.exit(0)

if args[:1] == ["funnel"]:
    sys.stderr.write("funnel must never be called\n")
    sys.exit(99)

if args[:1] == ["serve"]:
    if args[-1] == "off":
        if env("FAKE_TS_OFF_FAIL"):
            sys.stderr.write("Access denied: serve config denied\n")
            sys.exit(1)
        cfg = load()
        for host, conf in list(cfg.get("Web", {}).items()):
            if host.endswith(":443"):
                conf.get("Handlers", {}).pop("/", None)
                if not conf.get("Handlers"):
                    del cfg["Web"][host]
        if not any(h.endswith(":443") for h in cfg.get("Web", {})):
            cfg.get("TCP", {}).pop("443", None)
        save(cfg)
        sys.exit(0)
    target = args[-1]
    mode = env("FAKE_TS_SERVE", "ok")
    if mode in ("consent", "consent-stderr"):
        out = sys.stderr if mode == "consent-stderr" else sys.stdout
        out.write("Serve is not enabled on your tailnet.\nTo enable, visit:\n\n"
                  "         https://login.tailscale.com/f/serve?node=nX7abc123CNTRL\n\n")
        out.flush()
        approve = env("FAKE_TS_APPROVE_AFTER")
        if approve:
            time.sleep(float(approve))
            apply_serve(target)
            print("Success.")
            sys.exit(0)
        time.sleep(120)
        sys.exit(1)
    if mode == "consent-split":  # the URL arrives in two writes
        sys.stdout.write("Serve is not enabled on your tailnet.\nTo enable, visit:\n\n  https://login.tailscale.com/f/se")
        sys.stdout.flush()
        time.sleep(0.6)
        sys.stdout.write("rve?node=nX7abc123CNTRL\n")
        sys.stdout.flush()
        time.sleep(120)
        sys.exit(1)
    if mode == "consent-noeol":  # URL as the very last bytes, then exit
        sys.stdout.write("To enable, visit: https://login.tailscale.com/f/serve?node=nEOF")
        sys.exit(1)
    if mode == "consent-exit":
        print("Serve is not enabled on your tailnet.\nTo enable, visit:\n\n"
              "         https://login.tailscale.com/f/serve?node=nEXIT1.\n")
        sys.exit(1)
    if mode == "hang":
        time.sleep(120)
        sys.exit(1)
    if mode == "fail":
        sys.stderr.write("error: something went wrong: 500 Internal Server Error\n")
        sys.exit(1)
    if mode == "old":
        sys.stderr.write("flag provided but not defined: -yes\n")
        sys.exit(2)
    apply_serve(target)
    name = dns.rstrip(".")
    print(f"Available within your tailnet:\n\nhttps://{name}/\n|-- proxy {target}\n\n"
          "Serve started and will continue running in the background.\n"
          "To disable the proxy, run: tailscale serve --https=443 off")
    sys.exit(0)

sys.stderr.write("unknown command\n")
sys.exit(2)
'''

ENV_KEYS = ("FAKE_TS_STATE", "FAKE_TS_HTTPS", "FAKE_TS_DNS", "FAKE_TS_SERVE", "FAKE_TS_SLOW",
            "FAKE_TS_WARN", "FAKE_TS_SERVE_STATUS", "FAKE_TS_SERVE_STATUS_FAIL", "FAKE_TS_OFF_FAIL",
            "FAKE_TS_APPROVE_AFTER")


class ScriptTailscale(Tailscale):
    """Runs the fake CLI through the current Python (works on Windows CI too)."""

    def _command(self, exe, args):
        return [sys.executable, exe, *args]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(remote, "_clock", c)
    return c


@pytest.fixture
async def fake(tmp_path, monkeypatch):
    script = tmp_path / "fake_tailscale.py"
    script.write_text(FAKE_TS, encoding="utf-8")
    log = tmp_path / "calls.log"
    pids = tmp_path / "pids.txt"
    serve_file = tmp_path / "serve.json"
    for k in ENV_KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("FAKE_TS_LOG", str(log))
    monkeypatch.setenv("FAKE_TS_PIDFILE", str(pids))
    monkeypatch.setenv("FAKE_TS_SERVE_FILE", str(serve_file))
    monkeypatch.setattr(remote, "SERVE_TIMEOUT", 6.0)
    monkeypatch.setattr(remote, "CONSENT_GRACE", 0.3)
    ts = ScriptTailscale(str(script))

    def calls() -> list[list[str]]:
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    def serve_cfg() -> dict:
        return json.loads(serve_file.read_text()) if serve_file.exists() else {}

    def set_serve(cfg: dict) -> None:
        serve_file.write_text(json.dumps(cfg))

    def pid_of(fragment: str) -> int:
        for line in reversed(pids.read_text().splitlines()):
            pid, _, cmd = line.partition(" ")
            if fragment in cmd:
                return int(pid)
        raise AssertionError(f"no process ran {fragment!r}")

    f = types.SimpleNamespace(ts=ts, script=script, calls=calls, serve_cfg=serve_cfg, set_serve=set_serve,
                              pid_of=pid_of, env=monkeypatch.setenv)
    yield f
    await ts.cancel_pending()
    assert not any(c[:1] == ["funnel"] for c in calls()), "tailscale funnel must never be called"


def serve_cmds(calls) -> list[list[str]]:
    return [c for c in calls if c[:1] == ["serve"] and c[1:2] != ["status"]]


def ours_config(target: str = LOCAL, funnel: bool = False) -> dict:
    cfg = {"TCP": {"443": {"HTTPS": True}}, "Web": {f"{DNS}:443": {"Handlers": {"/": {"Proxy": target}}}}}
    if funnel:
        cfg["AllowFunnel"] = {f"{DNS}:443": True}
    return cfg


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


async def wait_until(cond, timeout: float = 8.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not reached in time")


# ---------------------------------------------------------------------------
# Parsing (pure)
# ---------------------------------------------------------------------------

STATUS_RUNNING = {
    "BackendState": "Running",
    "AuthURL": "",
    "TailscaleIPs": ["fd7a:115c:a1e0::1", "100.101.102.103"],
    "Self": {"DNSName": "Oracle-PC.tail1234.ts.net.", "HostName": "Oracle-PC",
             "TailscaleIPs": ["fd7a:115c:a1e0::1", "100.101.102.103"], "Online": True},
    "CurrentTailnet": {"Name": "jake@example.com", "MagicDNSSuffix": "tail1234.ts.net", "MagicDNSEnabled": True},
    "CertDomains": ["oracle-pc.tail1234.ts.net"],
}


def test_parse_status_running():
    st = parse_status(STATUS_RUNNING)
    assert st == TSStatus(installed=True, running=True, logged_in=True, backend_state="Running",
                          dns_name="oracle-pc.tail1234.ts.net", ipv4="100.101.102.103", https_available=True,
                          auth_url="", tailnet="jake@example.com")


def test_parse_status_needs_login_and_bad_values():
    st = parse_status({"BackendState": "NeedsLogin", "AuthURL": "https://login.tailscale.com/a/xyz",
                       "Self": {"DNSName": ""}, "CertDomains": None, "CurrentTailnet": None,
                       "MagicDNSSuffix": "tail9.ts.net."})
    assert (st.running, st.logged_in, st.auth_url, st.https_available) == (False, False,
                                                                           "https://login.tailscale.com/a/xyz", False)
    assert st.tailnet == "tail9.ts.net"
    assert parse_status({"BackendState": "NeedsLogin", "AuthURL": "javascript:alert(1)"}).auth_url == ""
    assert parse_status({"BackendState": "NeedsLogin", "AuthURL": "https://x y"}).auth_url == ""
    for junk in (None, [], "Running", 5):
        assert parse_status(junk) == TSStatus(installed=True)
    odd = parse_status({"BackendState": 7, "Self": ["x"], "CertDomains": "yes", "TailscaleIPs": "1.2.3.4",
                        "CurrentTailnet": "x"})
    assert (odd.backend_state, odd.dns_name, odd.https_available, odd.ipv4, odd.tailnet) == ("", "", False, "", "")
    assert parse_status({"BackendState": "Running", "CertDomains": ["", "  "]}).https_available is False
    assert parse_status({"BackendState": "Stopped"}).logged_in is True


@pytest.mark.parametrize("name", ["evil.com/../x", "a b.ts.net", "-bad.ts.net", "nodot", "x" * 300 + ".ts.net",
                                  "pc.ts.net\nX-Header: 1", "https://pc.ts.net"])
def test_parse_status_rejects_strange_dns_names(name):
    assert parse_status({"BackendState": "Running", "Self": {"DNSName": name}}).dns_name == ""


def test_parse_serve_status_variants():
    assert parse_serve_status(None) == ServeInfo()
    assert parse_serve_status({}) == ServeInfo()
    ours = parse_serve_status(ours_config())
    assert ours == ServeInfo(proxy=LOCAL) and ours.conflict(PORT) == ""
    other = parse_serve_status(ours_config("http://127.0.0.1:3000"))
    assert other.proxy == "http://127.0.0.1:3000"
    assert "http://127.0.0.1:3000" in other.conflict(PORT) and "won't replace" in other.conflict(PORT)
    assert parse_serve_status(ours_config(funnel=True)).funnel is True
    tcp = parse_serve_status({"TCP": {"443": {"TCPForward": "127.0.0.1:22"}}})
    assert "TCP forward" in tcp.conflict(PORT)
    folder = parse_serve_status({"Web": {f"{DNS}:443": {"Handlers": {"/": {"Path": "C:\\share"}}}}})
    assert folder.proxy is None and "folder" in folder.conflict(PORT)
    text = parse_serve_status({"Web": {f"{DNS}:443": {"Handlers": {"/": {"Text": "hi"}}}}})
    assert "text" in text.conflict(PORT)
    other_path = parse_serve_status({"Web": {f"{DNS}:443": {"Handlers": {"/grafana": {"Proxy": "http://127.0.0.1:3000"}}}}})
    assert other_path == ServeInfo()  # Oracle can take "/" next to it
    other_port = parse_serve_status({"TCP": {"8443": {"HTTPS": True}},
                                     "Web": {f"{DNS}:8443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}})
    assert other_port == ServeInfo()
    junk = parse_serve_status({"TCP": "x", "Web": {"a:443": "x", 5: {}, f"{DNS}:443": {"Handlers": []}},
                               "AllowFunnel": ["x"]})
    assert junk == ServeInfo()


@pytest.mark.parametrize("target,ok", [
    ("http://127.0.0.1:8484", True), ("http://localhost:8484/", True), ("127.0.0.1:8484", True),
    ("8484", True), ("http://[::1]:8484", True), ("https://127.0.0.1:8484", False),
    ("http://127.0.0.1:8485", False), ("http://10.0.0.1:8484", False), ("http://127.0.0.1:8484/sub", False),
    ("http://127.0.0.1:99999", False), ("http://127.0.0.1:8484?x=1", False), ("", False), (None, False),
    ("unix:/tmp/sock", False), ("http://127.0.0.1", False),
])
def test_is_local_target(target, ok):
    assert is_local_target(target, PORT) is ok


def test_find_login_url():
    text = f"Serve is not enabled on your tailnet.\nTo enable, visit:\n\n         {CONSENT_URL}\n"
    assert find_login_url(text) == CONSENT_URL
    assert find_login_url(f"visit {CONSENT_URL}.") == CONSENT_URL
    assert find_login_url(f"(see {CONSENT_URL})") == CONSENT_URL
    assert find_login_url("To authenticate, visit:\n\thttps://login.tailscale.com/a/abc123\n") == \
        "https://login.tailscale.com/a/abc123"
    assert find_login_url("https://login.tailscale.com.evil.example/f/serve") == ""
    assert find_login_url("http://login.tailscale.com/f/serve") == ""
    assert find_login_url("nothing here") == ""
    assert find_login_url("https://login.tailscale.com/" + "a" * 3000) == ""
    assert find_login_url("") == ""


def test_parse_json_output():
    assert parse_json_output('{"a": 1}') == {"a": 1}
    assert parse_json_output('Warning: version mismatch\n{"a": {"b": 2}}\n') == {"a": {"b": 2}}
    assert parse_json_output("Warning {not json} more\n{\"ok\": true}") == {"ok": True}
    assert parse_json_output("not json at all") is None
    assert parse_json_output("") is None
    assert parse_json_output("null") is None


@pytest.mark.parametrize("output,expect", [
    ("Tailscale already in use by DESKTOP\\bob, pid 1234", "another Windows account"),
    ("failed to connect to local tailscaled; it doesn't appear to be running", "isn't running"),
    ("Access denied: serve config denied", "access denied"),
    ("flag provided but not defined: -yes", "too old"),
    ("backend state: NeedsLogin", "not signed in"),
    ("Tailscale is stopped.", "switched off"),
    ("error: something odd\nsecond line", "something odd"),
    ("", "Make sure Tailscale is running"),
])
def test_explain_cli_error(output, expect):
    assert expect in explain_cli_error(output, "turn on access")


def test_explain_cli_error_cuts_long_lines():
    msg = explain_cli_error("x" * 1000, "do it")
    assert len(msg) < 260 and msg.endswith("…")


# ---------------------------------------------------------------------------
# Finding the CLI
# ---------------------------------------------------------------------------


def test_candidate_paths_per_platform():
    env = {"ProgramW6432": r"C:\Program Files", "ProgramFiles": r"C:\Program Files (x86)",
           "ProgramFiles(x86)": r"C:\Program Files (x86)"}
    assert remote._candidate_paths("win32", env) == [
        r"C:\Program Files\Tailscale\tailscale.exe", r"C:\Program Files (x86)\Tailscale\tailscale.exe"]
    assert remote._candidate_paths("win32", {}) == [r"C:\Program Files\Tailscale\tailscale.exe"]
    assert remote._candidate_paths("darwin", {})[0] == "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    assert "/usr/bin/tailscale" in remote._candidate_paths("linux", {})


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable bits")
def test_find_tailscale_on_path(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "tailscale"
    exe.write_text("#!/bin/sh\n")
    monkeypatch.setattr(remote, "_candidate_paths", lambda platform, env: [])
    monkeypatch.setenv("PATH", os.pathsep.join(["relative/dir", "", str(bindir)]))
    assert remote.find_tailscale() is None  # not executable yet
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    assert remote.find_tailscale() == str(exe)


def test_find_tailscale_ignores_relative_path_entries(tmp_path, monkeypatch):
    name = "tailscale.exe" if sys.platform == "win32" else "tailscale"
    planted = tmp_path / name
    planted.write_text("")
    planted.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", "sub"]))
    monkeypatch.setattr(remote, "_candidate_paths", lambda platform, env: [])
    assert remote.find_tailscale() is None


def test_find_tailscale_known_location(tmp_path, monkeypatch):
    known = tmp_path / "Tailscale" / ("tailscale.exe" if sys.platform == "win32" else "tailscale")
    known.parent.mkdir()
    known.write_text("")
    known.chmod(0o755)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(remote, "_candidate_paths", lambda platform, env: [str(tmp_path / "nope"), str(known)])
    assert remote.find_tailscale() == str(known)


# ---------------------------------------------------------------------------
# Home network addresses
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ip,ok", [
    ("192.168.1.20", True), ("10.0.0.5", True), ("172.16.0.1", True), ("172.31.255.254", True),
    ("172.32.0.1", False), ("172.15.0.1", False), ("100.101.102.103", False), ("100.64.0.1", False),
    ("127.0.0.1", False), ("169.254.10.10", False), ("8.8.8.8", False), ("::1", False),
    ("fd7a:115c:a1e0::1", False), ("garbage", False), ("", False), (None, False), (" 10.1.2.3 ", True),
])
def test_is_lan_ipv4(ip, ok):
    assert is_lan_ipv4(ip) is ok


def test_order_lan_addresses():
    others = ["127.0.0.1", "100.101.102.103", "172.20.1.1", "10.0.0.5", "169.254.1.2", "8.8.8.8",
              "192.168.1.20", "192.168.0.7", "garbage", "::1", "192.168.1.20", "172.32.0.1", None]
    assert order_lan_addresses(None, others) == ["192.168.0.7", "192.168.1.20", "10.0.0.5", "172.20.1.1"]
    # The default-route address comes first, wherever it is.
    assert order_lan_addresses("10.0.0.5", others)[0] == "10.0.0.5"
    assert order_lan_addresses("10.0.0.5", others).count("10.0.0.5") == 1
    assert order_lan_addresses("100.101.102.103", ["100.101.102.103"]) == []
    assert order_lan_addresses(None, []) == []


def test_lan_addresses_uses_the_interface_list(monkeypatch):
    monkeypatch.setattr(remote, "_raw_ipv4s",
                        lambda: ("172.20.0.9", ["127.0.1.1", "100.64.1.1", "192.168.1.20", "172.20.0.9"]))
    assert remote.lan_addresses() == ["172.20.0.9", "192.168.1.20"]
    monkeypatch.setattr(remote, "_raw_ipv4s", lambda: (None, ["127.0.0.1"]))
    assert remote.lan_addresses() == []


def test_lan_addresses_real_smoke():
    addrs = remote.lan_addresses()
    assert isinstance(addrs, list) and all(is_lan_ipv4(a) for a in addrs)


# ---------------------------------------------------------------------------
# Tailscale CLI wrapper (fake CLI)
# ---------------------------------------------------------------------------


async def test_status_not_installed(tmp_path, monkeypatch):
    assert await Tailscale(str(tmp_path / "missing" / "tailscale")).status() == TSStatus()
    monkeypatch.setattr(remote, "find_tailscale", lambda: None)
    ts = Tailscale()
    assert await ts.status() == TSStatus()
    assert await ts.serve_target() is None
    with pytest.raises(UserError) as ei:
        await ts.enable_serve(PORT)
    assert "install Tailscale" in ei.value.message
    await ts.disable_serve()  # nothing to do


async def test_status_finds_tailscale_installed_later(monkeypatch, fake):
    found: list[str | None] = [None]
    monkeypatch.setattr(remote, "find_tailscale", lambda: found[0])

    class Late(ScriptTailscale):
        pass

    ts = Late()
    assert (await ts.status()).installed is False
    found[0] = str(fake.script)
    st = await ts.status()
    assert st.installed and st.running and st.dns_name == DNS


async def test_status_states(fake):
    st = await fake.ts.status()
    assert (st.installed, st.running, st.logged_in, st.backend_state) == (True, True, True, "Running")
    assert (st.dns_name, st.ipv4, st.https_available, st.tailnet) == (DNS, "100.101.102.103", True, "jake@example.com")
    fake.env("FAKE_TS_STATE", "needslogin")
    st = await fake.ts.status()
    assert (st.running, st.logged_in, st.auth_url) == (False, False, "https://login.tailscale.com/a/1a2b3c4d")
    fake.env("FAKE_TS_STATE", "down")
    st = await fake.ts.status()
    assert st.installed and st.backend_state == "" and "isn't running" in st.error
    fake.env("FAKE_TS_STATE", "garbage")
    st = await fake.ts.status()
    assert st.installed and st.backend_state == ""
    fake.env("FAKE_TS_STATE", "running")
    fake.env("FAKE_TS_WARN", "1")
    assert (await fake.ts.status()).running is True
    fake.env("FAKE_TS_HTTPS", "0")
    assert (await fake.ts.status()).https_available is False


async def test_status_timeout_kills_the_cli(fake, monkeypatch):
    monkeypatch.setattr(remote, "STATUS_TIMEOUT", 0.8)
    fake.env("FAKE_TS_STATE", "hang")
    started = time.monotonic()
    st = await fake.ts.status()
    assert time.monotonic() - started < 5
    assert st.installed and st.backend_state == "" and "didn't respond" in st.error
    if sys.platform != "win32":
        assert not pid_alive(fake.pid_of("status --json"))


@pytest.mark.skipif(sys.platform == "win32", reason="runs the script directly via its #! line")
async def test_real_command_line_with_shebang(fake):
    exe = fake.script.with_name("tailscale")
    exe.write_text(f"#!{sys.executable}\n" + FAKE_TS, encoding="utf-8")
    exe.chmod(0o755)
    ts = Tailscale(str(exe))
    assert (await ts.status()).dns_name == DNS
    assert await ts.enable_serve(PORT) == (TS_URL, "")
    assert await ts.serve_target() == LOCAL


async def test_enable_serve_success(fake):
    assert await fake.ts.serve_target() is None
    assert await fake.ts.enable_serve(PORT) == (TS_URL, "")
    assert serve_cmds(fake.calls()) == [["serve", "--bg", "--yes", "--https=443", LOCAL]]
    assert await fake.ts.serve_target() == LOCAL
    # Already ours: nothing is changed.
    assert await fake.ts.enable_serve(PORT) == (TS_URL, "")
    assert len(serve_cmds(fake.calls())) == 1


async def test_enable_serve_never_overwrites_another_target(fake):
    fake.set_serve(ours_config("http://127.0.0.1:3000"))
    with pytest.raises(ServeConflict) as ei:
        await fake.ts.enable_serve(PORT)
    assert ei.value.status == 409 and "http://127.0.0.1:3000" in ei.value.message
    assert serve_cmds(fake.calls()) == []
    assert fake.serve_cfg() == ours_config("http://127.0.0.1:3000")


async def test_enable_serve_makes_a_funnelled_share_private_again(fake):
    fake.set_serve(ours_config(funnel=True))
    assert await fake.ts.enable_serve(PORT) == (TS_URL, "")
    assert len(serve_cmds(fake.calls())) == 1
    assert "AllowFunnel" not in fake.serve_cfg()


async def test_enable_serve_consent_url_while_cli_blocks(fake):
    fake.env("FAKE_TS_SERVE", "consent")
    started = time.monotonic()
    assert await fake.ts.enable_serve(PORT) == ("", CONSENT_URL)
    assert time.monotonic() - started < remote.SERVE_TIMEOUT - 1  # did not wait for the full timeout
    pending = fake.ts._pending
    assert pending is not None and not pending.done()
    await fake.ts.cancel_pending()
    assert pending.done() and fake.ts._pending is None
    if sys.platform != "win32":
        assert not pid_alive(fake.pid_of("serve --bg"))
    assert await fake.ts.serve_target() is None


async def test_blocked_consent_cli_is_killed_at_the_deadline(fake, monkeypatch):
    monkeypatch.setattr(remote, "SERVE_TIMEOUT", 1.5)
    fake.env("FAKE_TS_SERVE", "consent")
    assert await fake.ts.enable_serve(PORT) == ("", CONSENT_URL)
    pending = fake.ts._pending
    await asyncio.wait_for(asyncio.shield(pending), 6)
    if sys.platform != "win32":
        assert not pid_alive(fake.pid_of("serve --bg"))


async def test_consent_url_on_stderr_and_cli_that_exits(fake):
    fake.env("FAKE_TS_SERVE", "consent-stderr")
    assert await fake.ts.enable_serve(PORT) == ("", CONSENT_URL)
    await fake.ts.cancel_pending()
    fake.env("FAKE_TS_SERVE", "consent-exit")
    assert await fake.ts.enable_serve(PORT) == ("", "https://login.tailscale.com/f/serve?node=nEXIT1")
    assert fake.ts._pending is None


async def test_consent_url_split_across_reads_is_not_truncated(fake):
    fake.env("FAKE_TS_SERVE", "consent-split")
    assert await fake.ts.enable_serve(PORT) == ("", CONSENT_URL)
    fake.env("FAKE_TS_SERVE", "consent-noeol")
    assert await fake.ts.enable_serve(PORT) == ("", "https://login.tailscale.com/f/serve?node=nEOF")


async def test_consent_given_while_cli_waits_finishes_the_setup(fake):
    fake.env("FAKE_TS_SERVE", "consent")
    fake.env("FAKE_TS_APPROVE_AFTER", "0.8")
    assert await fake.ts.enable_serve(PORT) == ("", CONSENT_URL)
    await asyncio.wait_for(asyncio.shield(fake.ts._pending), 6)
    assert await fake.ts.serve_target() == LOCAL


async def test_enable_serve_timeout_without_output(fake, monkeypatch):
    monkeypatch.setattr(remote, "SERVE_TIMEOUT", 1.0)
    fake.env("FAKE_TS_SERVE", "hang")
    started = time.monotonic()
    with pytest.raises(UserError) as ei:
        await fake.ts.enable_serve(PORT)
    assert time.monotonic() - started < 5
    assert ei.value.message == remote.MSG_SERVE_TIMEOUT
    assert fake.ts._pending is None
    if sys.platform != "win32":
        assert not pid_alive(fake.pid_of("serve --bg"))


@pytest.mark.parametrize("mode,expect", [("fail", "500 Internal Server Error"), ("old", "too old")])
async def test_enable_serve_failures(fake, mode, expect):
    fake.env("FAKE_TS_SERVE", mode)
    with pytest.raises(UserError) as ei:
        await fake.ts.enable_serve(PORT)
    assert expect in ei.value.message
    assert not isinstance(ei.value, ServeConflict)


async def test_enable_serve_validates_the_port(fake):
    for bad in (0, 70000, -1, True, "8484", None):
        with pytest.raises(ValueError):
            await fake.ts.enable_serve(bad)
    assert fake.calls() == []


async def test_serve_status_read_errors(fake):
    fake.env("FAKE_TS_SERVE_STATUS_FAIL", "1")
    with pytest.raises(UserError) as ei:
        await fake.ts.serve_target()
    assert "access denied" in ei.value.message
    fake.env("FAKE_TS_SERVE_STATUS_FAIL", "")
    fake.env("FAKE_TS_SERVE_STATUS", "No serve config")
    assert await fake.ts.serve_target() is None
    fake.env("FAKE_TS_SERVE_STATUS", "null")
    assert await fake.ts.serve_target() is None
    fake.env("FAKE_TS_SERVE_STATUS", "<<<garbage>>>")
    with pytest.raises(UserError):
        await fake.ts.serve_target()


async def test_disable_serve(fake):
    await fake.ts.enable_serve(PORT)
    await fake.ts.disable_serve()
    assert ["serve", "--https=443", "off"] in fake.calls()
    assert await fake.ts.serve_target() is None
    await fake.ts.disable_serve()  # nothing left: still fine
    fake.env("FAKE_TS_OFF_FAIL", "1")
    with pytest.raises(UserError):
        await fake.ts.disable_serve()


# ---------------------------------------------------------------------------
# RemoteManager (fake CLI)
# ---------------------------------------------------------------------------


async def test_manager_starts_off(fake):
    m = RemoteManager(fake.ts, PORT)
    st = await m.status()
    assert (st["mode"], st["state"]) == ("off", "off")
    assert await m.urls() == [LOCAL]
    assert m.bind_addrs() == []
    assert fake.calls() == []


async def test_manager_rejects_bad_input(fake):
    with pytest.raises(ValueError):
        RemoteManager(fake.ts, 0)
    m = RemoteManager(fake.ts, PORT)
    for bad in ("funnel", "", "TAILSCALE", None):
        with pytest.raises(UserError):
            await m.apply(bad)
    assert m.mode == "off" and fake.calls() == []


async def test_tailscale_on(fake, clock):
    m = RemoteManager(fake.ts, PORT)
    st = await m.apply("tailscale")
    assert st == {"mode": "tailscale", "state": "on", "url": TS_URL, "actionUrl": "",
                  "message": remote.MSG_TS_ON.format(url=TS_URL)}
    assert await m.urls() == [TS_URL, LOCAL]
    assert m.bind_addrs() == []
    assert serve_cmds(fake.calls()) == [["serve", "--bg", "--yes", "--https=443", LOCAL]]


async def test_tailscale_not_installed(tmp_path, clock):
    m = RemoteManager(Tailscale(str(tmp_path / "missing.exe")), PORT)
    st = await m.apply("tailscale")
    assert st["state"] == "needs-install"
    assert st["actionUrl"] in (remote.DOWNLOAD_URL_WINDOWS, remote.DOWNLOAD_URL)
    assert "install Tailscale" in st["message"]
    assert await m.urls() == [LOCAL]


@pytest.mark.parametrize("state,expect_state,expect_action,expect_text", [
    ("needslogin", "needs-login", "https://login.tailscale.com/a/1a2b3c4d", "sign in"),
    ("needslogin-nourl", "needs-login", "", "Open Tailscale and sign in"),
    ("machineauth", "needs-login", remote.ADMIN_MACHINES_URL, "approved"),
    ("stopped", "needs-login", "", "Connect"),
    ("starting", "starting", "", "starting"),
    ("down", "error", "", "isn't running"),
])
async def test_tailscale_not_ready_states(fake, clock, state, expect_state, expect_action, expect_text):
    fake.env("FAKE_TS_STATE", state)
    m = RemoteManager(fake.ts, PORT)
    st = await m.apply("tailscale")
    assert st["state"] == expect_state
    assert st["actionUrl"] == expect_action
    assert expect_text in st["message"]
    assert serve_cmds(fake.calls()) == []
    assert await m.urls() == [LOCAL]


async def test_needs_https_then_consent_then_on(fake, clock):
    fake.env("FAKE_TS_SERVE", "consent")
    m = RemoteManager(fake.ts, PORT)
    st = await m.apply("tailscale")
    assert (st["state"], st["actionUrl"], st["url"]) == ("needs-https", CONSENT_URL, "")
    assert st["message"] == remote.MSG_CONSENT
    assert await m.urls() == [LOCAL]

    # Within the cache window nothing is re-run.
    n = len(fake.calls())
    assert (await m.status())["state"] == "needs-https"
    assert len(fake.calls()) == n

    # Cache expired, but the consent CLI is still waiting: don't start another one.
    clock.advance(remote.CACHE_SECONDS + 1)
    assert (await m.status())["state"] == "needs-https"
    assert len(serve_cmds(fake.calls())) == 1

    # The user approved in the browser; next attempt succeeds.
    await fake.ts.cancel_pending()
    fake.env("FAKE_TS_SERVE", "ok")
    clock.advance(remote.ENABLE_RETRY_SECONDS)
    st = await m.status()
    assert (st["state"], st["url"]) == ("on", TS_URL)
    assert len(serve_cmds(fake.calls())) == 2
    assert await m.urls() == [TS_URL, LOCAL]


async def test_approval_while_cli_waits_is_picked_up(fake, clock):
    fake.env("FAKE_TS_SERVE", "consent")
    fake.env("FAKE_TS_APPROVE_AFTER", "0.8")
    m = RemoteManager(fake.ts, PORT)
    assert (await m.apply("tailscale"))["state"] == "needs-https"
    await asyncio.wait_for(asyncio.shield(fake.ts._pending), 6)
    clock.advance(remote.CACHE_SECONDS + 1)  # within the retry gap: only checks, finds it ours
    st = await m.status()
    assert (st["state"], st["url"]) == ("on", TS_URL)
    assert len(serve_cmds(fake.calls())) == 1


async def test_https_not_enabled_and_serve_fails(fake, clock):
    fake.env("FAKE_TS_HTTPS", "0")
    fake.env("FAKE_TS_SERVE", "fail")
    st = await RemoteManager(fake.ts, PORT).apply("tailscale")
    assert (st["state"], st["actionUrl"]) == ("needs-https", remote.ADMIN_DNS_URL)
    fake.env("FAKE_TS_HTTPS", "1")
    st = await RemoteManager(fake.ts, PORT).apply("tailscale")
    assert st["state"] == "error" and "500 Internal Server Error" in st["message"]


async def test_ours_but_https_turned_off(fake, clock):
    fake.set_serve(ours_config())
    fake.env("FAKE_TS_HTTPS", "0")
    st = await RemoteManager(fake.ts, PORT).apply("tailscale")
    assert (st["state"], st["actionUrl"]) == ("needs-https", remote.ADMIN_DNS_URL)
    assert serve_cmds(fake.calls()) == []


async def test_conflict_is_reported_not_overwritten(fake, clock):
    fake.set_serve(ours_config("http://127.0.0.1:3000"))
    m = RemoteManager(fake.ts, PORT)
    st = await m.apply("tailscale")
    assert st["state"] == "error" and "http://127.0.0.1:3000" in st["message"]
    assert serve_cmds(fake.calls()) == []
    st = await m.apply("off")  # turning off leaves it alone too
    assert st["state"] == "off"
    assert serve_cmds(fake.calls()) == []
    assert fake.serve_cfg() == ours_config("http://127.0.0.1:3000")


async def test_old_share_from_before_a_port_change_is_still_ours(fake, clock, tmp_path):
    state = tmp_path / "remote.json"
    old = RemoteManager(fake.ts, PORT, state_path=state)
    assert (await old.apply("tailscale"))["state"] == "on"
    assert json.loads(state.read_text()) == {"servedPort": PORT}

    # Oracle restarted with --port 9000; the share for 8484 (serve --bg) is still there.
    m = RemoteManager(fake.ts, 9000, state_path=state)
    st = await m.apply("off")
    assert st == {"mode": "off", "state": "off", "url": "", "actionUrl": "", "message": remote.MSG_OFF}
    assert parse_serve_status(fake.serve_cfg()).proxy is None  # removed, not left on the tailnet
    assert json.loads(state.read_text()) == {"servedPort": None}

    # Without that memory a share for 8484 belongs to someone else again: left alone.
    fake.set_serve(ours_config())
    st = await RemoteManager(fake.ts, 9000, state_path=state).apply("tailscale")
    assert st["state"] == "error" and LOCAL in st["message"]
    assert fake.serve_cfg() == ours_config()


async def test_old_share_is_replaced_when_tailscale_is_turned_on(fake, clock, tmp_path):
    state = tmp_path / "remote.json"
    state.write_text(json.dumps({"servedPort": PORT}))
    fake.set_serve(ours_config())
    m = RemoteManager(fake.ts, 9000, state_path=state)
    st = await m.apply("tailscale")
    assert (st["state"], st["url"]) == ("on", TS_URL)
    assert serve_cmds(fake.calls()) == [["serve", "--https=443", "off"],
                                        ["serve", "--bg", "--yes", "--https=443", "http://127.0.0.1:9000"]]
    assert parse_serve_status(fake.serve_cfg()).proxy == "http://127.0.0.1:9000"
    assert json.loads(state.read_text()) == {"servedPort": 9000}
    assert await m.urls() == [TS_URL, "http://127.0.0.1:9000"]


def test_served_port_state_file_problems(tmp_path):
    for content in ("not json", "[1]", '{"servedPort": "8484"}', '{"servedPort": 70000}'):
        (tmp_path / "remote.json").write_text(content)
        assert RemoteManager(StubTailscale(), 9000, state_path=tmp_path / "remote.json")._old_ports() == ()
    assert ServeInfo(proxy=LOCAL).conflict(9000, (PORT,)) == ""
    assert "already sharing" in ServeInfo(proxy=LOCAL).conflict(9000)


async def test_status_is_cached_for_ten_seconds(fake, clock):
    m = RemoteManager(fake.ts, PORT)
    await m.apply("tailscale")
    n = len(fake.calls())
    for _ in range(3):
        assert (await m.status())["state"] == "on"
        clock.advance(3)
    assert len(fake.calls()) == n
    clock.advance(2)  # 11 s after the check
    assert (await m.status())["state"] == "on"
    assert len(fake.calls()) > n
    assert len(serve_cmds(fake.calls())) == 1  # still ours: not re-run


async def test_serve_removed_behind_our_back_is_restored(fake, clock):
    m = RemoteManager(fake.ts, PORT)
    await m.apply("tailscale")
    fake.set_serve({})
    clock.advance(remote.CACHE_SECONDS + 1)
    st = await m.status()  # too soon after the last attempt to run `serve` again
    assert st["state"] == "starting"
    clock.advance(remote.ENABLE_RETRY_SECONDS)
    assert (await m.status())["state"] == "on"
    assert len(serve_cmds(fake.calls())) == 2


async def test_off_removes_only_our_serve(fake, clock):
    m = RemoteManager(fake.ts, PORT)
    await m.apply("tailscale")
    st = await m.apply("off")
    assert st == {"mode": "off", "state": "off", "url": "", "actionUrl": "", "message": remote.MSG_OFF}
    assert ["serve", "--https=443", "off"] in fake.calls()
    assert parse_serve_status(fake.serve_cfg()).proxy is None
    assert await m.urls() == [LOCAL] and m.bind_addrs() == []
    n = len(fake.calls())
    clock.advance(60)
    assert (await m.status())["state"] == "off"
    assert len(fake.calls()) == n  # nothing left to clean up: no more CLI calls


async def test_off_stops_a_waiting_consent_cli(fake, clock):
    fake.env("FAKE_TS_SERVE", "consent")
    m = RemoteManager(fake.ts, PORT)
    await m.apply("tailscale")
    pending = fake.ts._pending
    assert pending is not None and not pending.done()
    await m.apply("off")
    assert pending.done()
    if sys.platform != "win32":
        assert not pid_alive(fake.pid_of("serve --bg"))


async def test_close_stops_a_waiting_consent_cli(fake, clock):
    fake.env("FAKE_TS_SERVE", "consent")
    m = RemoteManager(fake.ts, PORT)
    await m.apply("tailscale")
    pending = fake.ts._pending
    await m.close()
    assert pending.done() and m.mode == "tailscale"
    if sys.platform != "win32":
        assert not pid_alive(fake.pid_of("serve --bg"))


async def test_off_cleanup_failure_is_reported_and_retried(fake, clock):
    fake.set_serve(ours_config())
    fake.env("FAKE_TS_OFF_FAIL", "1")
    m = RemoteManager(fake.ts, PORT)
    st = await m.apply("off")
    assert st["state"] == "error" and "couldn't switch off" in st["message"]
    fake.env("FAKE_TS_OFF_FAIL", "")
    clock.advance(remote.CACHE_SECONDS + 1)
    assert (await m.status())["state"] == "off"
    assert parse_serve_status(fake.serve_cfg()).proxy is None


async def test_off_with_tailscale_down_retries_quietly(fake, clock):
    fake.set_serve(ours_config())
    fake.env("FAKE_TS_STATE", "down")
    m = RemoteManager(fake.ts, PORT)
    assert (await m.apply("off"))["state"] == "off"
    fake.env("FAKE_TS_STATE", "running")
    clock.advance(remote.CACHE_SECONDS + 1)
    assert (await m.status())["state"] == "off"
    assert parse_serve_status(fake.serve_cfg()).proxy is None


async def test_off_without_tailscale_installed(tmp_path, clock):
    m = RemoteManager(Tailscale(str(tmp_path / "missing")), PORT)
    assert (await m.apply("off"))["state"] == "off"


async def test_lan_mode(fake, clock, monkeypatch):
    addrs = ["192.168.1.20", "10.0.0.5"]
    monkeypatch.setattr(remote, "lan_addresses", lambda: list(addrs))
    m = RemoteManager(fake.ts, PORT)
    await m.apply("tailscale")
    st = await m.apply("lan")
    assert (st["mode"], st["state"], st["url"]) == ("lan", "on", "http://192.168.1.20:8484")
    assert "http://192.168.1.20:8484" in st["message"]
    assert m.bind_addrs() == ["0.0.0.0"]
    assert await m.urls() == ["http://192.168.1.20:8484", "http://10.0.0.5:8484", LOCAL]
    assert parse_serve_status(fake.serve_cfg()).proxy is None  # Tailscale sharing switched off

    addrs[:] = []
    clock.advance(remote.CACHE_SECONDS + 1)
    st = await m.status()
    assert (st["state"], st["url"]) == ("error", "")
    assert m.bind_addrs() == ["0.0.0.0"]  # keep listening: the network may come back
    assert await m.urls() == [LOCAL]
    addrs[:] = ["192.168.50.2"]
    clock.advance(remote.CACHE_SECONDS + 1)
    assert (await m.status())["url"] == "http://192.168.50.2:8484"

    st = await m.apply("off")
    assert m.bind_addrs() == [] and st["state"] == "off" and await m.urls() == [LOCAL]


# ---------------------------------------------------------------------------
# RemoteManager (stub Tailscale): concurrency and odd failures
# ---------------------------------------------------------------------------


class StubTailscale:
    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.gate.set()
        self.raise_in_status: BaseException | None = None
        self.serve: str | None = None
        self.status_calls = 0

    async def status(self) -> TSStatus:
        self.status_calls += 1
        await self.gate.wait()
        if self.raise_in_status:
            raise self.raise_in_status
        return parse_status(STATUS_RUNNING)

    async def serve_info(self) -> ServeInfo:
        return ServeInfo(proxy=self.serve)

    async def enable_serve(self, port: int) -> tuple[str, str]:
        self.serve = f"http://127.0.0.1:{port}"
        return TS_URL, ""

    async def disable_serve(self) -> None:
        self.serve = None

    async def cancel_pending(self) -> None:
        pass


async def test_status_during_apply_reports_starting(clock):
    stub = StubTailscale()
    stub.gate.clear()
    m = RemoteManager(stub, PORT)  # type: ignore[arg-type]
    task = asyncio.ensure_future(m.apply("tailscale"))
    await asyncio.sleep(0.05)
    st = await asyncio.wait_for(m.status(), 1)  # must not wait for apply()
    assert (st["mode"], st["state"]) == ("tailscale", "starting")
    assert m.bind_addrs() == []
    stub.gate.set()
    assert (await task)["state"] == "on"


async def test_concurrent_status_calls_check_once(clock):
    stub = StubTailscale()
    m = RemoteManager(stub, PORT)  # type: ignore[arg-type]
    await m.apply("tailscale")
    clock.advance(remote.CACHE_SECONDS + 1)
    before = stub.status_calls
    results = await asyncio.gather(*(m.status() for _ in range(10)))
    assert all(r["state"] == "on" for r in results)
    assert stub.status_calls == before + 1


async def test_unexpected_errors_become_a_plain_error_state(clock):
    stub = StubTailscale()
    stub.raise_in_status = RuntimeError("boom")
    st = await RemoteManager(stub, PORT).apply("tailscale")  # type: ignore[arg-type]
    assert (st["state"], st["message"]) == ("error", remote.MSG_CHECK_FAILED)
    stub.raise_in_status = UserError("Plain words.")
    st = await RemoteManager(stub, PORT).apply("tailscale")  # type: ignore[arg-type]
    assert (st["state"], st["message"]) == ("error", "Plain words.")


async def test_cancelled_apply_releases_the_lock(clock):
    stub = StubTailscale()
    stub.gate.clear()
    m = RemoteManager(stub, PORT)  # type: ignore[arg-type]
    task = asyncio.ensure_future(m.apply("tailscale"))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    stub.gate.set()
    assert (await asyncio.wait_for(m.apply("tailscale"), 2))["state"] == "on"


def test_bind_addrs_follow_the_mode():
    m = RemoteManager(Tailscale("/nonexistent"), PORT)
    assert m.bind_addrs() == []
    m._mode = "lan"
    assert m.bind_addrs() == ["0.0.0.0"]
    m._mode = "tailscale"
    assert m.bind_addrs() == []


def test_module_never_mentions_funnel_commands():
    src = Path(remote.__file__).read_text(encoding="utf-8")
    assert '"funnel"' not in src and "'funnel'" not in src
