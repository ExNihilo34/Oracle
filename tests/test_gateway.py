"""Tests for oracle.gateway: auth, pairing, CSRF, API routes, SSE, static files,
the /v1 and classic proxies, and the Gateway listeners."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import io
import ipaddress
import json
import logging
import os
import re
import socket
import struct
import sys

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
from multidict import CIMultiDict

from oracle.gateway import Auth, Gateway, create_app, create_classic_app, get_auth
from oracle.gateway import auth as auth_mod
from oracle.gateway import proxy as proxy_mod
from oracle.gateway import server as server_mod
from oracle.gateway.auth import (
    CODE_ALPHABET, COOKIE_NAME, DeviceStore, PairingCodes, RateLimiter, normalize_code, normalize_origin,
)
from oracle.schema import Busy, NotFound, UserError
from tests.fakes import (
    CURRENT_MODEL, ECHO_CLIENT_GONE, ECHO_GATE, ECHO_REQUESTS, FAKE_REPLY, FakeBackend, create_echo_app,
)

TS_HOST = "pc.tail1234.ts.net"
TS_ORIGIN = f"https://{TS_HOST}"
CODE_RE = re.compile(r"^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$")
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
INTERNAL_KEY = "internal-key-123"


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def web_dir(tmp_path):
    d = tmp_path / "web"
    (d / "assets").mkdir(parents=True)
    (d / "icons").mkdir()
    (d / "index.html").write_text("<!doctype html><title>Oracle</title>INDEX-PAGE", encoding="utf-8")
    (d / "sw.js").write_text("self.addEventListener('fetch', () => {});", encoding="utf-8")
    (d / "manifest.webmanifest").write_text('{"name":"Oracle"}', encoding="utf-8")
    (d / "assets" / "app.js").write_text("export const x = 1;", encoding="utf-8")
    (d / "assets" / "app.css").write_text("body{}", encoding="utf-8")
    (d / "icons" / "icon-192.png").write_bytes(PNG_1PX)
    (d / ".env").write_text("DOTFILE-SECRET", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP-SECRET", encoding="utf-8")
    return d


@pytest.fixture
async def backend():
    b = FakeBackend()
    yield b
    await b.shutdown()


@pytest.fixture
def devices_path(tmp_path):
    return tmp_path / "data" / "devices.json"


@pytest.fixture
async def make_client(backend, web_dir, devices_path, clock):
    clients: list[TestClient] = []

    async def make(app=None) -> TestClient:
        if app is None:
            app = create_app(backend, port=8484, devices_path=devices_path, web_dir=web_dir, version="1.0.0",
                             clock=clock)
        c = TestClient(TestServer(app), cookie_jar=aiohttp.DummyCookieJar())
        await c.start_server()
        clients.append(c)
        return c

    yield make
    for c in clients:
        await c.close()


@pytest.fixture
async def client(make_client):
    return await make_client()


@pytest.fixture
async def echo(backend):
    server = TestServer(create_echo_app())
    await server.start_server()
    backend.upstream_value = (f"http://127.0.0.1:{server.port}", INTERNAL_KEY)
    yield server
    server.app[ECHO_GATE].set()
    await server.close()


def origin(c: TestClient) -> str:
    return f"http://127.0.0.1:{c.port}"


def local(c: TestClient, **extra: str) -> dict[str, str]:
    """Headers for a same-origin request from the PC's own browser."""
    return {"Origin": origin(c), **extra}


def remote(ip: str = "100.101.102.103", **extra: str) -> dict[str, str]:
    """Headers as tailscale serve forwards them from another device."""
    return {"Host": TS_HOST, "X-Forwarded-For": ip, "X-Forwarded-Host": TS_HOST, "X-Forwarded-Proto": "https",
            "Tailscale-User-Login": "owner@example.com", **extra}


def bearer(token: str, **extra: str) -> dict[str, str]:
    return remote(Authorization=f"Bearer {token}", **extra)


def cookie(token: str, **extra: str) -> dict[str, str]:
    return remote(Cookie=f"{COOKIE_NAME}={token}", **extra)


async def new_code(c: TestClient) -> str:
    r = await c.post("/api/devices/pair-code", json={}, headers=local(c))
    assert r.status == 200, await r.text()
    return (await r.json())["code"]


async def pair(c: TestClient, code: str, *, ip: str = "100.101.102.103", kind: str = "app",
               name: str = "Alex's iPhone", headers: dict | None = None) -> aiohttp.ClientResponse:
    return await c.post("/api/pair", json={"code": code, "name": name, "kind": kind},
                        headers=headers if headers is not None else remote(ip))


async def paired(c: TestClient, **kw) -> tuple[str, dict]:
    r = await pair(c, await new_code(c), **kw)
    assert r.status == 200, await r.text()
    body = await r.json()
    return body["token"], body["device"]


def token_cookie(resp: aiohttp.ClientResponse) -> str:
    for value in resp.headers.getall("Set-Cookie", []):
        if value.startswith(f"{COOKIE_NAME}="):
            return value
    raise AssertionError("no oracle_token cookie set")


def cookie_attrs(value: str) -> dict[str, str]:
    out = {}
    for part in value.split(";")[1:]:
        k, _, v = part.strip().partition("=")
        out[k.lower()] = v
    return out


class SSE:
    """Reads Server-Sent Event blocks from an aiohttp client response."""

    def __init__(self, resp: aiohttp.ClientResponse):
        self.resp = resp
        self.buf = b""

    async def block(self, timeout: float = 3.0) -> str | None:
        async def read() -> str | None:
            while b"\n\n" not in self.buf:
                chunk = await self.resp.content.readany()
                if not chunk:
                    return None
                self.buf += chunk
            blk, self.buf = self.buf.split(b"\n\n", 1)
            return blk.decode("utf-8")

        return await asyncio.wait_for(read(), timeout)

    async def event(self, timeout: float = 3.0) -> str | None:
        while True:
            blk = await self.block(timeout)
            if blk is None or not blk.startswith(":"):
                return blk

    @staticmethod
    def data(blk: str) -> dict:
        lines = [ln[len("data: "):] for ln in blk.split("\n") if ln.startswith("data: ")]
        return json.loads("\n".join(lines))


async def raw_request(port: int, target: str, *, method: str = "GET", headers: dict | None = None) -> tuple[int, bytes]:
    """Send a request line exactly as given (clients would normalize ../ away)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    lines = [f"{method} {target} HTTP/1.1", f"Host: 127.0.0.1:{port}", "Connection: close"]
    lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
    writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
    await writer.drain()
    data = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    status = int(data.split(b" ", 2)[1]) if data else 0
    return status, data


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ---------------------------------------------------------------------------
# Local trust
# ---------------------------------------------------------------------------


async def test_local_browser_is_trusted(client):
    r = await client.get("/api/auth")
    assert await r.json() == {"authenticated": True, "local": True, "device": None, "pairingRequired": False}
    r = await client.get("/api/status")
    assert r.status == 200
    assert (await r.json())["model"]["id"] == CURRENT_MODEL


@pytest.mark.parametrize("header,value", [
    ("X-Forwarded-For", "100.64.0.7"),
    ("X-Forwarded-Host", "127.0.0.1"),
    ("X-Forwarded-Proto", "https"),
    ("Forwarded", "for=100.64.0.7;proto=https"),
    ("Tailscale-User-Login", "someone@example.com"),
    ("X-Real-IP", "100.64.0.7"),
])
async def test_proxy_headers_disable_local_trust(client, header, value):
    r = await client.get("/api/status", headers={header: value})
    assert r.status == 401
    assert await r.json() == {"error": "pairing required"}
    r = await client.get("/api/auth", headers={header: value})
    body = await r.json()
    assert body["authenticated"] is False and body["local"] is False and body["pairingRequired"] is True


@pytest.mark.parametrize("host,status", [
    (TS_HOST, 401),
    (f"{TS_HOST}:443", 401),
    ("localhost.evil.com", 401),
    ("127.0.0.1", 401),
    ("localhost", 401),
    ("127.0.0.1:{other}", 401),
    # Our own port under another name: a web page that pointed its domain at
    # 127.0.0.1 (DNS rebinding). Refused on every route, not just "pair first".
    ("localhost.evil.com:{port}", 403),
    ("evil.com:{port}", 403),
    ("127.0.0.1.nip.io:{port}", 403),
    ("192.168.1.20:{port}", 403),
])
async def test_untrusted_host_headers(client, host, status):
    host = host.format(port=client.port, other=client.port + 1)
    r = await client.get("/api/status", headers={"Host": host})
    assert r.status == status


@pytest.mark.parametrize("host", ["localhost:{port}", "LOCALHOST:{port}", "[::1]:{port}", "127.0.0.1:{port}"])
async def test_trusted_host_headers(client, host):
    r = await client.get("/api/status", headers={"Host": host.format(port=client.port)})
    assert r.status == 200


class _Transport:
    def __init__(self, peer, sock):
        self._info = {"peername": peer, "sockname": sock}

    def get_extra_info(self, name, default=None):
        return self._info.get(name, default)

    def is_closing(self):
        return False


def mocked(remote_ip, host, *, port=8484, extra=None, headers=None):
    h = CIMultiDict()
    if host is not None:
        h.add("Host", host)
    for k, v in (extra or {}).items():
        h.add(k, v)
    for k, v in headers or []:
        h.add(k, v)
    peer = (remote_ip, 50000, 0, 0) if remote_ip and ":" in remote_ip else (remote_ip, 50000)
    return make_mocked_request("GET", "/api/status", headers=h, transport=_Transport(peer, ("127.0.0.1", port)))


@pytest.mark.parametrize("remote_ip,host,expected", [
    ("127.0.0.1", "127.0.0.1:8484", True),
    ("127.0.0.1", "localhost:8484", True),
    ("::1", "[::1]:8484", True),
    ("::1", "localhost:8484", True),
    ("::ffff:127.0.0.1", "127.0.0.1:8484", True),
    ("127.0.0.1", "127.0.0.1:8485", False),
    ("127.0.0.1", "[::1]", False),
    ("127.0.0.1", None, False),
    ("127.0.0.1", "localhost.evil.com:8484", False),
    ("127.0.0.1", "localhost:8484.evil.com", False),
    ("127.0.0.1", TS_HOST, False),
    ("192.168.1.5", "127.0.0.1:8484", False),
    ("100.64.0.9", "localhost:8484", False),
    ("::ffff:192.168.1.5", "127.0.0.1:8484", False),
    ("fe80::1%eth0", "[::1]:8484", False),
    ("not-an-ip", "127.0.0.1:8484", False),
])
def test_is_local_request(remote_ip, host, expected, monkeypatch):
    assert Auth.looks_local(mocked(remote_ip, host)) is expected
    # The full check also asks who opened the connection (here: always Oracle's own user).
    monkeypatch.setattr(auth_mod, "_same_user_peer", lambda *ends: True)
    assert Auth.is_local_request(mocked(remote_ip, host)) is expected


def test_is_local_request_rejects_duplicate_host_and_proxy_headers():
    assert Auth.looks_local(mocked("127.0.0.1", None, headers=[("Host", "127.0.0.1:8484"),
                                                               ("Host", "evil.com")])) is False
    for name in auth_mod.PROXY_HEADERS:
        assert Auth.looks_local(mocked("127.0.0.1", "127.0.0.1:8484", extra={name: "x"})) is False


def test_client_ip_trusts_forwarded_for_only_from_tailscale_serve():
    ts = {"X-Forwarded-Host": TS_HOST, "X-Forwarded-Proto": "https"}
    assert Auth.client_ip(mocked("127.0.0.1", TS_HOST, extra={"X-Forwarded-For": "6.6.6.6, 100.64.0.9", **ts})) \
        == "100.64.0.9"
    assert Auth.client_ip(mocked("192.168.1.5", "x", extra={"X-Forwarded-For": "6.6.6.6", **ts})) == "192.168.1.5"
    assert Auth.client_ip(mocked("127.0.0.1", "x", extra={"X-Forwarded-For": "garbage", **ts})) == "127.0.0.1"
    assert Auth.client_ip(mocked("::ffff:10.0.0.2", "x")) == "10.0.0.2"
    # tailscale serve always adds X-Forwarded-Host and -Proto. Without them the
    # address is just a claim (any local program could rotate it to dodge the
    # per-address pairing limit), so the real peer address counts.
    assert Auth.client_ip(mocked("127.0.0.1", TS_HOST, extra={"X-Forwarded-For": "100.64.0.9"})) == "127.0.0.1"
    assert Auth.client_ip(mocked("127.0.0.1", TS_HOST, extra={"X-Forwarded-For": "100.64.0.9",
                                                              "X-Forwarded-Host": TS_HOST})) == "127.0.0.1"


async def test_require_login_on_pc_disables_local_trust(client, backend):
    backend._settings["requireLoginOnPC"] = True
    r = await client.get("/api/status")
    assert r.status == 401
    r = await client.get("/api/auth")
    assert await r.json() == {"authenticated": False, "local": True, "device": None, "pairingRequired": True}
    # The PC's browser can still pair (code shown by the tray, for example) and then works by cookie.
    code, _ = get_auth(client.server.app).new_pair_code()
    r = await client.post("/api/pair", json={"code": code, "name": "PC", "kind": "browser"}, headers=local(client))
    assert r.status == 200
    tok = (await r.json())["token"]
    r = await client.get("/api/status", headers={"Cookie": f"{COOKIE_NAME}={tok}"})
    assert r.status == 200


async def test_unreadable_setting_fails_closed(client, backend):
    backend.failures["settings"] = RuntimeError("config broken")
    r = await client.get("/api/status")
    assert r.status == 401


async def test_other_os_users_on_this_pc_are_not_trusted(client, backend, monkeypatch):
    """Loopback is shared by every account and service on Windows. A program of
    another user must not count as "this PC": it could pick the program Oracle
    runs (enginePath), read every chat or make pairing codes for itself."""
    seen = []

    def other_user(*ends):
        seen.append(ends)
        return False

    monkeypatch.setattr(auth_mod, "_same_user_peer", other_user)
    r = await client.get("/api/auth")
    assert await r.json() == {"authenticated": False, "local": False, "device": None, "pairingRequired": True}
    assert (await client.get("/api/chats")).status == 401
    assert (await client.get("/api/logs")).status == 401
    r = await client.put("/api/settings", json={"engineBackend": "custom", "enginePath": "C:/Users/Public/x.exe"},
                         headers=local(client))
    assert r.status == 401
    assert (await client.post("/api/devices/pair-code", json={}, headers=local(client))).status == 401
    assert not backend.called("update_settings")
    # The lookup was about this very connection: the client's end and our port.
    client_ip, _client_port, server_ip, server_port = seen[0]
    assert str(client_ip) == "127.0.0.1" and str(server_ip) == "127.0.0.1" and server_port == client.port


async def test_owner_check_runs_once_per_connection(client, monkeypatch):
    calls = []
    monkeypatch.setattr(auth_mod, "_same_user_peer", lambda *ends: calls.append(ends) or True)
    for _ in range(5):
        assert (await client.get("/api/status")).status == 200
    assert 1 <= len(calls) <= 2  # keep-alive requests reuse the verdict of their connection


async def test_system_that_cannot_tell_falls_back_to_loopback(client, monkeypatch):
    monkeypatch.setattr(auth_mod, "_same_user_peer", lambda *ends: None)
    assert (await client.get("/api/status")).status == 200


@contextlib.contextmanager
def as_another_user(monkeypatch):
    """Inside the block, every connection looks as if another account on this PC opened it."""
    with monkeypatch.context() as m:
        m.setattr(auth_mod, "_same_user_peer", lambda *ends: False)
        auth_mod._owner_cache.clear()  # the verdict is remembered per connection
        try:
            yield
        finally:
            auth_mod._owner_cache.clear()


DEVICE_KEYS = {"id", "name", "kind", "createdAt", "lastSeen", "lastIp", "current"}
PRIVATE_PATHS = ("/api/chats", "/api/settings", "/api/devices", "/api/logs", "/api/status")


def stored_devices(devices_path) -> dict[str, dict]:
    return {d["id"]: d for d in json.loads(devices_path.read_text(encoding="utf-8"))["devices"]}


async def test_token_of_a_browser_on_this_pc_only_works_from_this_pc(client, backend, devices_path, monkeypatch,
                                                                     caplog):
    """Browsers send a cookie for 127.0.0.1 to every port. With "Require pairing on
    this PC" on, a web server that another account runs on this PC can therefore
    read the cookie of the PC's own browser. That token must be worthless to it:
    as a Bearer token or a cookie, from that account or from any other device."""
    backend._settings["requireLoginOnPC"] = True
    auth = get_auth(client.server.app)
    code, _ = auth.new_pair_code()  # shown by the tray
    r = await client.post("/api/pair", json={"code": code, "name": "PC", "kind": "browser"}, headers=local(client))
    assert r.status == 200
    body = await r.json()
    tok, dev = body["token"], body["device"]
    assert set(dev) == DEVICE_KEYS  # what the API shows of a device is unchanged
    assert token_cookie(r).split(";")[0] == f"{COOKIE_NAME}={tok}"
    pc_cookie, pc_bearer = {"Cookie": f"{COOKIE_NAME}={tok}"}, {"Authorization": f"Bearer {tok}"}

    # The PC's own browser (and the owner's own programs) are signed in.
    for h in (pc_cookie, pc_bearer):
        for path in PRIVATE_PATHS:
            assert (await client.get(path, headers=h)).status == 200, (h, path)

    # The same token from another device, through tailscale serve: no sign-in at all.
    auth_mod._owner_log_times.clear()
    with caplog.at_level(logging.WARNING, logger="oracle.gateway.auth"):
        for h in (bearer(tok), cookie(tok)):
            for path in PRIVATE_PATHS:
                assert (await client.get(path, headers=h)).status == 401, (h, path)
    assert caplog.text.count("Oracle refused it") == 1  # said once, not once per request
    assert tok not in caplog.text
    r = await client.get("/api/auth", headers=bearer(tok))
    assert await r.json() == {"authenticated": False, "local": False, "device": None, "pairingRequired": True}
    r = await client.post("/api/logout", headers=bearer(tok))
    assert r.status == 401 and dev["id"] in auth.devices  # nor can it sign the browser out
    # Anything that went through a proxy isn't this PC.
    for name in ("X-Forwarded-For", "Via", "Tailscale-User-Login"):
        assert (await client.get("/api/chats", headers={**pc_bearer, name: "x"})).status == 401, name
    assert (await client.get("/api/chats", headers={**pc_cookie, "Host": TS_HOST})).status == 401

    # Another account on this PC (where the token would have been collected): the same.
    with as_another_user(monkeypatch):
        for h in (pc_cookie, pc_bearer):
            for path in PRIVATE_PATHS:
                assert (await client.get(path, headers=h)).status == 401, (h, path)
        r = await client.get("/api/auth", headers=pc_bearer)
        assert await r.json() == {"authenticated": False, "local": False, "device": None, "pairingRequired": True}
        assert not auth.still_valid(auth_mod.AuthResult("bearer", dev["id"], False))

    # The owner's browser was never affected, and the rule survives a restart.
    assert (await client.get("/api/chats", headers=pc_cookie)).status == 200
    assert stored_devices(devices_path)[dev["id"]]["localOnly"] is True
    again = Auth(devices_path)
    assert again.devices.find_by_token(tok) == dev["id"] and again.devices.local_only(dev["id"])


async def test_tokens_of_other_devices_and_accounts_work_as_before(client, devices_path, monkeypatch):
    auth = get_auth(client.server.app)
    # A phone's browser, the iPhone app and an API key, paired through tailscale serve.
    tokens = {kind: await paired(client, kind=kind) for kind in ("browser", "app", "api")}
    for kind, (tok, dev) in tokens.items():
        assert not auth.devices.local_only(dev["id"]), kind
        assert (await client.get("/api/models", headers=bearer(tok))).status == 200, kind
        assert (await client.get("/api/models", headers=cookie(tok, Origin=TS_ORIGIN))).status == 200, kind
        assert (await client.get("/api/models", headers={"Authorization": f"Bearer {tok}"})).status == 200, kind
        assert not auth.devices.local_only(dev["id"]), kind  # using it never ties it to the PC
    # A program on this PC that pairs as an app or makes an API key keeps a token it can use anywhere.
    for kind in ("app", "api"):
        code, _ = auth.new_pair_code(api_only=kind == "api")
        r = await client.post("/api/pair", json={"code": code, "kind": kind}, headers=local(client))
        tok = (await r.json())["token"]
        assert (await client.get("/api/models", headers=bearer(tok))).status == 200, kind
    # Another account on this PC that the owner gave a code: its browser isn't "this PC",
    # so its token isn't tied to it (it could never use it otherwise).
    code, _ = auth.new_pair_code()
    with as_another_user(monkeypatch):
        r = await client.post("/api/pair", json={"code": code, "name": "Sam", "kind": "browser"},
                              headers=local(client))
        assert r.status == 200
        tok = (await r.json())["token"]
        sam = {"Cookie": f"{COOKIE_NAME}={tok}"}
        assert (await client.get("/api/chats", headers=sam)).status == 200
        assert (await client.get("/api/chats", headers=sam)).status == 200
    assert all("localOnly" not in d for d in stored_devices(devices_path).values())


async def test_browser_paired_on_this_pc_before_the_rule_is_tied_to_it_on_next_use(client, backend, devices_path,
                                                                                   monkeypatch):
    """Oracle 1.0.0 paired the PC's browser without ``localOnly``. Its cookie can
    only arrive from the PC out of a browser on the PC, so the first time it does,
    the token is tied to the PC; a copy someone collected stops working."""
    monkeypatch.setattr(server_mod, "SSE_PING_SECONDS", 0.05)
    backend._settings["requireLoginOnPC"] = True
    auth = get_auth(client.server.app)
    tok, dev = await auth.devices.add("PC", "browser", "127.0.0.1")  # as 1.0.0 stored it
    assert "localOnly" not in stored_devices(devices_path)[dev["id"]]
    pc_cookie, pc_bearer = {"Cookie": f"{COOKIE_NAME}={tok}"}, {"Authorization": f"Bearer {tok}"}
    # A Bearer token says nothing about where it is kept: nothing changes.
    assert (await client.get("/api/chats", headers=pc_bearer)).status == 200
    assert (await client.get("/api/chats", headers=bearer(tok))).status == 200
    events = await client.get("/api/events", headers=bearer(tok))  # a collected copy, in use
    sse = SSE(events)
    assert (await sse.block()).startswith("event: status")
    # The browser on the PC comes back.
    assert (await client.get("/api/chats", headers=pc_cookie)).status == 200
    assert auth.devices.local_only(dev["id"])
    for h in (bearer(tok), cookie(tok)):
        assert (await client.get("/api/chats", headers=h)).status == 401
    for _ in range(50):  # and its open stream ends
        if await sse.block() is None:
            break
    else:
        raise AssertionError("stream did not end")
    for h in (pc_cookie, pc_bearer):
        assert (await client.get("/api/chats", headers=h)).status == 200
    await auth.devices.flush()
    assert stored_devices(devices_path)[dev["id"]]["localOnly"] is True


def test_device_store_reads_local_only_strictly(tmp_path, clock):
    path = tmp_path / "devices.json"
    entries = [{"id": f"{i:016x}", "name": "PC", "kind": "browser", "tokenHash": f"{i:064x}", **extra}
               for i, extra in enumerate([{"localOnly": True}, {}, {"localOnly": "yes"}, {"localOnly": 1}])]
    path.write_text(json.dumps({"version": 1, "devices": entries}), encoding="utf-8")
    store = DeviceStore(path, clock=clock)
    assert [store.local_only(e["id"]) for e in entries] == [True, False, False, False]
    assert not store.local_only("f" * 16) and not store.local_only(None)
    assert all(set(d) == DEVICE_KEYS for d in store.list())


def _connected_pair():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    cli = socket.create_connection(srv.getsockname())
    conn, _ = srv.accept()
    return srv, cli, conn


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc/net/tcp")
def test_linux_owner_check_reads_the_socket_owner(monkeypatch):
    srv, cli, conn = _connected_pair()
    try:
        c_ip, c_port = cli.getsockname()
        s_ip, s_port = srv.getsockname()
        ends = (ipaddress.ip_address(c_ip), c_port, ipaddress.ip_address(s_ip), s_port)
        assert auth_mod._same_user_peer(*ends) is True
        assert auth_mod._same_user_peer(ends[0], c_port, ends[2], s_port + 1 if s_port < 65535 else 1) is False
        uid = os.geteuid()
        monkeypatch.setattr(os, "geteuid", lambda: uid + 1)  # as if Oracle ran as someone else
        assert auth_mod._same_user_peer(*ends) is False
    finally:
        for s in (conn, cli, srv):
            s.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows API")
def test_windows_owner_check_finds_our_own_connection():
    srv, cli, conn = _connected_pair()
    try:
        c_ip, c_port = cli.getsockname()
        s_ip, s_port = srv.getsockname()
        ends = (ipaddress.ip_address(c_ip), c_port, ipaddress.ip_address(s_ip), s_port)
        assert auth_mod._same_user_peer(*ends) is True
        assert auth_mod._same_user_peer(ends[0], c_port, ends[2], s_port + 1 if s_port < 65535 else 1) is False
        assert auth_mod._Win().own_sid  # the token query itself works
    finally:
        for s in (conn, cli, srv):
            s.close()


def _win_port(port: int) -> int:
    """A port as GetExtendedTcpTable stores it: network byte order in a little-endian DWORD."""
    return int.from_bytes(port.to_bytes(2, "big") + b"\0\0", "little")


def test_tcp_table_parser_matches_the_documented_layout():
    lo = b"\x7f\x00\x00\x01"
    addr = int.from_bytes(lo, "little")  # in_addr kept in network byte order
    # MIB_TCPTABLE_OWNER_PID: dwNumEntries, then rows of 6 DWORDs
    # (dwState, dwLocalAddr, dwLocalPort, dwRemoteAddr, dwRemotePort, dwOwningPid).
    rows = [(2, addr, _win_port(8484), addr, _win_port(50123), 111),   # Oracle's end
            (5, addr, _win_port(50123), addr, _win_port(8484), 222)]   # the client's end
    raw = struct.pack("<I", len(rows)) + b"".join(struct.pack("<6I", *r) for r in rows)
    assert auth_mod._ROW4.size == 24 and auth_mod._ROW6.size == 56
    find = auth_mod.find_pid_in_tcp_table
    assert find(raw, False, lo, 50123, lo, 8484) == 222
    assert find(raw, False, lo, 8484, lo, 50123) == 111
    assert find(raw, False, lo, 50124, lo, 8484) is None
    assert find(raw[:-10], False, lo, 50123, lo, 8484) is None  # a short buffer is never over-read
    assert find(b"", False, lo, 50123, lo, 8484) is None
    # MIB_TCP6TABLE_OWNER_PID rows: ucLocalAddr[16], dwLocalScopeId, dwLocalPort, ucRemoteAddr[16],
    # dwRemoteScopeId, dwRemotePort, dwState, dwOwningPid.
    v6 = ipaddress.IPv6Address("::1").packed
    row6 = v6 + struct.pack("<II", 0, _win_port(50123)) + v6 + struct.pack("<IIII", 0, _win_port(8484), 5, 333)
    raw6 = struct.pack("<I", 1) + row6
    assert find(raw6, True, v6, 50123, v6, 8484) == 333
    assert find(raw6, True, v6, 8484, v6, 50123) is None


# ---------------------------------------------------------------------------
# Pairing
# ---------------------------------------------------------------------------


def test_code_format_and_entropy(clock):
    assert len(set(CODE_ALPHABET)) == 32 and auth_mod.CODE_LENGTH == 8  # 8 x 5 bits = 40 bits
    codes = PairingCodes(clock, max_active=1000)
    seen = set()
    for _ in range(200):
        code, expires = codes.new()
        assert CODE_RE.match(code)
        assert expires == clock() + 600
        seen.add(code)
    assert len(seen) == 200


@pytest.mark.parametrize("text", ["abcd-efgh", "ABCDEFGH", " abcd efgh ", "AbCd\u2013eFgH", "ab cd-ef gh"])
def test_normalize_code_variants(text):
    assert normalize_code(text) == "ABCDEFGH"


@pytest.mark.parametrize("text", ["", "ABCD-EFG", "ABCD-EFGHJ", "ABCD-EFG1", "ABCD-EFGO", None, 12345678,
                                  ["ABCDEFGH"], "A" * 100])
def test_normalize_code_rejects(text):
    assert normalize_code(text) == ""


def test_pairing_codes_bounded_and_expire(clock):
    codes = PairingCodes(clock)
    made = [codes.new()[0] for _ in range(20)]
    assert len(codes) == auth_mod.MAX_ACTIVE_CODES
    assert codes.redeem(made[-1]) and not codes.redeem(made[0])
    clock.advance(601)
    assert len(codes) == 0
    assert not codes.redeem(made[-1])


async def test_pair_happy_path_case_and_dash_insensitive(client, devices_path):
    code = await new_code(client)
    r = await pair(client, code.lower().replace("-", " "))
    assert r.status == 200
    assert r.headers["Cache-Control"] == "no-store"
    body = await r.json()
    token, device = body["token"], body["device"]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)  # 32 random bytes
    assert device["kind"] == "app" and device["name"] == "Alex's iPhone" and device["current"] is True
    assert device["lastIp"] == "100.101.102.103"
    # Only the SHA-256 of the token is stored.
    text = devices_path.read_text(encoding="utf-8")
    assert token not in text
    stored = json.loads(text)["devices"]
    assert stored[0]["tokenHash"] == hashlib.sha256(token.encode()).hexdigest()
    # The token is never shown again.
    r = await client.get("/api/devices")
    listing = await r.text()
    assert token not in listing and "tokenHash" not in listing
    r = await client.get("/api/auth", headers=bearer(token))
    auth = await r.json()
    assert auth["authenticated"] and not auth["local"] and auth["device"]["id"] == device["id"]
    assert "tokenHash" not in auth["device"]


async def test_pair_code_expires(client, clock):
    code = await new_code(client)
    clock.advance(599)
    assert (await pair(client, code)).status == 200
    code = await new_code(client)
    clock.advance(601)
    r = await pair(client, code)
    assert r.status == 400
    assert "didn't work" in (await r.json())["error"]


async def test_pair_code_redeemable_three_times(client):
    code = await new_code(client)
    for _ in range(3):
        assert (await pair(client, code)).status == 200
    assert (await pair(client, code)).status == 400


async def test_pair_rate_limit_per_ip(client, clock):
    for _ in range(10):
        assert (await pair(client, "ZZZZ-ZZZZ", ip="100.64.0.66")).status == 400
    good = await new_code(client)
    r = await pair(client, good, ip="100.64.0.66")
    assert r.status == 429
    assert int(r.headers["Retry-After"]) > 0
    assert "Too many" in (await r.json())["error"]
    # Another device is not affected, and the limit ends after the window.
    assert (await pair(client, good, ip="100.64.0.77")).status == 200
    clock.advance(601)
    assert (await pair(client, await new_code(client), ip="100.64.0.66")).status == 200


async def test_pair_rate_limit_global(client):
    """Many wrong codes from many addresses cancel the open codes (so guessing
    can't go on against them) but never lock pairing: a new code works."""
    auth = get_auth(client.server.app)
    old = await new_code(client)
    for i in range(auth_mod.FAIL_LIMIT_TOTAL):
        with pytest.raises(UserError) as info:
            await auth.pair("ZZZZ-ZZZZ", "x", "app", f"100.64.{i // 9}.{i % 9}")
        assert info.value.status == 400  # never 429 for an address with few failures
    assert (await pair(client, old, ip="100.70.0.1")).status == 400  # cancelled
    r = await pair(client, await new_code(client), ip="100.70.0.2")
    assert r.status == 200
    # ...and it keeps working: the count starts again.
    for i in range(20):
        await pair(client, "ZZZZ-ZZZZ", ip=f"100.71.{i}.1")
    assert (await pair(client, await new_code(client), ip="100.70.0.3")).status == 200


async def test_pair_malformed_codes_count_as_failures(client):
    for bad in (None, 5, "", "x" * 60, ["A"]):
        r = await client.post("/api/pair", json={"code": bad, "kind": "app"}, headers=remote("100.64.0.88"))
        assert r.status == 400
    assert get_auth(client.server.app).ip_failures.retry_after("100.64.0.88") == 0  # 5 < 10
    assert len(get_auth(client.server.app).ip_failures) == 1


async def test_pair_uses_constant_time_compare(client, monkeypatch):
    calls = []
    real = auth_mod.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(auth_mod, "compare_digest", spy)
    code = await new_code(client)
    await new_code(client)
    assert (await pair(client, code)).status == 200
    raw = code.replace("-", "").encode()
    assert (raw, raw) in calls
    assert sum(1 for a, b in calls if b == raw) >= 2  # compared against every live code


@pytest.mark.parametrize("body,status", [
    ({"code": "ABCD-EFGH", "kind": "admin"}, 400),
    ({"code": "ABCD-EFGH", "kind": None}, 400),
])
async def test_pair_rejects_bad_kind(client, body, status):
    r = await client.post("/api/pair", json=body, headers=remote())
    assert r.status == status


async def test_pair_requires_json_and_same_origin(client):
    code = await new_code(client)
    r = await client.post("/api/pair", data=json.dumps({"code": code}), headers=remote(**{"Content-Type": "text/plain"}))
    assert r.status == 415
    r = await client.post("/api/pair", data=f"code={code}",
                          headers=remote(**{"Content-Type": "application/x-www-form-urlencoded"}))
    assert r.status == 415
    r = await client.post("/api/pair", json={"code": code}, headers=remote(Origin="https://evil.example"))
    assert r.status == 403
    r = await client.post("/api/pair", data="x" * 5000, headers=remote(**{"Content-Type": "application/json"}))
    assert r.status == 413
    r = await client.post("/api/pair", json={"code": code, "name": "x"}, headers=remote(Origin=TS_ORIGIN))
    assert r.status == 200


async def test_pair_cleans_device_name(client):
    _, dev = await paired(client, name="  Alex's\x07   iPhone\u202e " + "x" * 200)
    assert dev["name"].startswith("Alex's iPhone")
    assert len(dev["name"]) <= 64 and "\x07" not in dev["name"] and "\u202e" not in dev["name"]
    _, dev = await paired(client, name=None, kind="browser")
    assert dev["name"] == "Browser"


async def test_pair_device_limit(client, monkeypatch):
    monkeypatch.setattr(auth_mod, "MAX_DEVICES", 1)
    await paired(client)
    r = await pair(client, await new_code(client))
    assert r.status == 409


async def test_cookie_flags_https(client):
    r = await pair(client, await new_code(client), kind="browser")
    c = token_cookie(r)
    attrs = cookie_attrs(c)
    assert "httponly" in attrs and "secure" in attrs
    assert attrs["samesite"].lower() == "strict"
    assert attrs["path"] == "/"
    assert int(attrs["max-age"]) >= 365 * 24 * 3600
    assert c.split(";")[0] == f"{COOKIE_NAME}={(await r.json())['token']}"


@pytest.mark.parametrize("kind", ["app", "api"])
async def test_only_a_browser_is_handed_the_cookie(client, kind):
    """The native app and API keys send the token themselves (Authorization: Bearer). A cookie
    they never asked for would stay behind in the app's cookie store after it signs out."""
    made = await client.post("/api/devices/pair-code", json={"kind": kind}, headers=local(client))
    r = await pair(client, (await made.json())["code"], kind=kind)
    assert r.status == 200 and (await r.json())["device"]["kind"] == kind
    assert not [v for v in r.headers.getall("Set-Cookie", []) if v.startswith(f"{COOKIE_NAME}=")]


async def test_cookie_not_secure_on_plain_http(client, backend):
    code, _ = get_auth(client.server.app).new_pair_code()
    r = await client.post("/api/pair", json={"code": code, "kind": "browser"}, headers=local(client))
    attrs = cookie_attrs(token_cookie(r))
    assert "secure" not in attrs and "httponly" in attrs and attrs["samesite"].lower() == "strict"


# ---------------------------------------------------------------------------
# Tokens, devices, logout
# ---------------------------------------------------------------------------


async def test_bearer_and_cookie_auth(client):
    token, _ = await paired(client)
    assert (await client.get("/api/status", headers=bearer(token))).status == 200
    assert (await client.get("/api/status", headers=remote(Authorization=f"bearer {token}"))).status == 200
    assert (await client.get("/api/status", headers=cookie(token))).status == 200
    for bad in ("Bearer wrong", "Bearer ", "Basic " + token, token, "Bearer " + "a" * 600):
        assert (await client.get("/api/status", headers=remote(Authorization=bad))).status == 401
    assert (await client.get("/api/status", headers=cookie("nope"))).status == 401
    assert (await client.get("/api/status", headers=remote())).status == 401


async def test_revoked_device_gets_401(client):
    token, dev = await paired(client)
    r = await client.delete(f"/api/devices?id={dev['id']}", headers=local(client, **{"Content-Type": "application/json"}))
    assert r.status == 200
    assert (await client.get("/api/status", headers=bearer(token))).status == 401
    assert (await client.get("/api/status", headers=cookie(token))).status == 401
    r = await client.delete(f"/api/devices?id={dev['id']}", headers=local(client, **{"Content-Type": "application/json"}))
    assert r.status == 404
    r = await client.delete("/api/devices?id=../../x", headers=local(client, **{"Content-Type": "application/json"}))
    assert r.status == 404


async def test_logout_revokes_and_clears_cookie(client):
    token, _ = await paired(client)
    r = await client.post("/api/logout", headers=bearer(token))
    assert r.status == 200
    attrs = cookie_attrs(token_cookie(r))
    assert token_cookie(r).split(";")[0] in (f"{COOKIE_NAME}=", f'{COOKIE_NAME}=""') and attrs["max-age"] == "0"
    assert (await client.get("/api/status", headers=bearer(token))).status == 401
    # Logging out by cookie is a state change: it needs our Origin.
    token, _ = await paired(client)
    assert (await client.post("/api/logout", json={}, headers=cookie(token))).status == 403
    assert (await client.post("/api/logout", json={}, headers=cookie(token, Origin=TS_ORIGIN))).status == 200
    assert (await client.get("/api/status", headers=cookie(token))).status == 401


async def test_devices_list_rename_and_current(client):
    token, dev = await paired(client, name="Phone")
    r = await client.get("/api/devices", headers=bearer(token))
    listing = await r.json()
    assert [d["current"] for d in listing] == [True]
    assert set(listing[0]) == {"id", "name", "kind", "createdAt", "lastSeen", "lastIp", "current"}
    r = await client.patch(f"/api/devices?id={dev['id']}", json={"name": "  Work\tPhone \x00"}, headers=bearer(token))
    assert r.status == 200
    renamed = await r.json()
    assert renamed["name"] == "Work Phone" and renamed["current"] is True
    r = await client.patch(f"/api/devices?id={dev['id']}", json={"name": "  "}, headers=bearer(token))
    assert r.status == 400
    r = await client.patch(f"/api/devices?id={dev['id']}", json={"name": 5}, headers=bearer(token))
    assert r.status == 400
    r = await client.patch("/api/devices?id=0123456789abcdef", json={"name": "x"}, headers=local(client))
    assert r.status == 404
    r = await client.patch("/api/devices?id=0123456789abcdef", json={"name": "x"}, headers=bearer(token))
    assert r.status == 403  # other devices are managed on the PC
    # Revoking yourself clears your cookie.
    r = await client.delete(f"/api/devices?id={dev['id']}", headers=bearer(token))
    assert r.status == 200 and cookie_attrs(token_cookie(r))["max-age"] == "0"


async def test_pair_code_endpoint_builds_qr_url(client, backend):
    backend.remote_urls_value = [f"{TS_ORIGIN}/", "http://127.0.0.1:8484"]
    r = await client.post("/api/devices/pair-code", json={}, headers=local(client))
    body = await r.json()
    assert r.headers["Cache-Control"] == "no-store"
    assert CODE_RE.match(body["code"])
    assert body["url"] == f"{TS_ORIGIN}/#pair={body['code']}"
    assert body["serverUrl"] == TS_ORIGIN
    assert body["expiresAt"].endswith("Z")
    assert body["qr"].startswith("data:image/png;base64,")
    assert base64.b64decode(body["qr"].split(",", 1)[1])[:8] == b"\x89PNG\r\n\x1a\n"
    assert backend.called("remote_urls")


@pytest.mark.parametrize("urls", [[], ["javascript:alert(1)", "ftp://x", 5, "https://user:pw@host", "https://"],
                                  RuntimeError("tailscale broke")])
async def test_pair_code_falls_back_to_local_url(client, backend, urls):
    if isinstance(urls, Exception):
        backend.failures["remote_urls"] = urls
    else:
        backend.remote_urls_value = urls
    r = await client.post("/api/devices/pair-code", json={}, headers=local(client))
    body = await r.json()
    assert body["serverUrl"] == "http://127.0.0.1:8484"
    assert body["url"] == f"http://127.0.0.1:8484/#pair={body['code']}"


async def test_pair_code_requires_auth(client):
    r = await client.post("/api/devices/pair-code", json={}, headers=remote(Origin=TS_ORIGIN))
    assert r.status == 401


# ---------------------------------------------------------------------------
# What only the PC itself may do; API keys
# ---------------------------------------------------------------------------


async def test_paired_devices_cannot_change_what_runs_on_the_pc(client, backend):
    token, _ = await paired(client)
    s = backend.settings()
    for key, value in (("enginePath", "C:/Users/Public/x.exe"), ("engineBackend", "custom"), ("remoteMode", "lan"),
                       ("requireLoginOnPC", True), ("startAtLogin", False)):
        r = await client.put("/api/settings", json={**s, key: value}, headers=bearer(token))
        assert r.status == 403, key
        assert "PC itself" in (await r.json())["error"]
    assert not backend.called("update_settings")
    # The web app sends the whole object back: unchanged values and harmless settings are fine.
    r = await client.put("/api/settings", json={**s, "userName": "Neo", "sendWithEnter": False}, headers=bearer(token))
    assert r.status == 200 and (await r.json())["userName"] == "Neo"
    # The PC itself may change everything.
    r = await client.put("/api/settings", json={"remoteMode": "lan", "startAtLogin": False}, headers=local(client))
    assert r.status == 200 and (await r.json())["remoteMode"] == "lan"


async def test_paired_devices_cannot_add_model_folders(client, backend):
    """A folder is something the PC opens: a network path like \\\\host\\share
    makes Windows sign in to that host with the user's credentials."""
    backend._settings["modelFolders"] = ["C:/Models", "D:/AI"]
    token, _ = await paired(client)
    for folders in (["C:/Models", "D:/AI", "\\\\203.0.113.7\\m"], ["\\\\evil.example@SSL\\share"],
                    ["C:/Models", "//203.0.113.7/m"], ["C:/Models", "E:/Other"]):
        r = await client.put("/api/settings", json={"modelFolders": folders}, headers=bearer(token))
        assert r.status == 403, folders
        assert "can only be added on the PC itself" in (await r.json())["error"]
    r = await client.put("/api/settings", json={"modelFolders": "C:/x"}, headers=bearer(token))
    assert r.status == 400
    assert not backend.called("update_settings")
    # Sending the list back unchanged, or removing a folder, is fine.
    r = await client.put("/api/settings", json={"modelFolders": [" D:/AI ", "C:/Models", ""]}, headers=bearer(token))
    assert r.status == 200
    r = await client.put("/api/settings", json={"modelFolders": ["C:/Models"]}, headers=bearer(token))
    assert r.status == 200 and (await r.json())["modelFolders"] == ["C:/Models"]
    # At the PC, any folder can be added (a NAS share is a normal place for models).
    r = await client.put("/api/settings", json={"modelFolders": ["C:/Models", "\\\\nas\\models"]},
                         headers=local(client))
    assert r.status == 200


async def test_stale_page_on_a_paired_device_may_send_back_the_pc_only_values_it_loaded(client, backend):
    """The page sends the whole Settings object back with the revision it loaded, and only
    the fields it changed are applied. PC-only values changed on the PC since then are
    not this device changing them."""
    backend._settings["modelFolders"] = ["C:/Models", "D:/AI"]
    token, _ = await paired(client)
    r = await client.get("/api/settings", headers=bearer(token))
    page = await r.json()
    assert isinstance(page["revision"], int)
    # Meanwhile, at the PC: remote access, the llama.cpp program, start with Windows, folders.
    r = await client.put("/api/settings", json={
        "remoteMode": "lan", "engineBackend": "custom", "enginePath": "C:/llama/llama-server.exe",
        "startAtLogin": False, "modelFolders": ["C:/Models", "E:/New"]}, headers=local(client))
    assert r.status == 200 and (await r.json())["revision"] != page["revision"]
    # The phone's page, still showing the old values, changes only the name.
    r = await client.put("/api/settings", json={**page, "userName": "Neo"}, headers=bearer(token))
    assert r.status == 200, await r.text()
    saved = await r.json()
    assert saved["userName"] == "Neo"
    # Nothing the PC chose was undone, and no folder came back.
    assert (saved["remoteMode"], saved["engineBackend"], saved["enginePath"], saved["startAtLogin"]) == (
        "lan", "custom", "C:/llama/llama-server.exe", False)
    assert saved["modelFolders"] == ["C:/Models", "E:/New"]
    # The revision from that answer works too (it is the current one).
    r = await client.put("/api/settings", json={**saved, "sendWithEnter": False}, headers=bearer(token))
    assert r.status == 200 and (await r.json())["sendWithEnter"] is False


async def test_stale_page_on_a_paired_device_still_cannot_change_pc_only_settings(client, backend):
    backend._settings["modelFolders"] = ["C:/Models", "D:/AI"]
    token, _ = await paired(client)
    page = await (await client.get("/api/settings", headers=bearer(token))).json()
    r = await client.put("/api/settings", json={"userName": "Alex", "modelFolders": ["C:/Models"]},
                         headers=local(client))
    assert r.status == 200
    for key, value in (("enginePath", "C:/Users/Public/x.exe"), ("engineBackend", "custom"), ("remoteMode", "lan"),
                       ("requireLoginOnPC", True), ("startAtLogin", False)):
        r = await client.put("/api/settings", json={**page, key: value}, headers=bearer(token))
        assert r.status == 403, key
        assert "can only be changed on the PC itself" in (await r.json())["error"]
    # Adding a folder is refused; listing again one that was removed on the PC meanwhile
    # asks for a reload (the page didn't add it, but it would come back).
    r = await client.put("/api/settings", json={**page, "modelFolders": ["C:/Models", "D:/AI", "\\\\nas\\m"]},
                         headers=bearer(token))
    assert r.status == 403 and "can only be added on the PC itself" in (await r.json())["error"]
    r = await client.put("/api/settings", json={**page, "modelFolders": ["D:/AI"]}, headers=bearer(token))
    assert r.status == 409 and "Reload the page" in (await r.json())["error"]
    assert not backend.called("update_settings")[1:]  # only the PC's change went through
    assert backend.settings()["modelFolders"] == ["C:/Models"] and backend.settings()["userName"] == "Alex"
    # Choosing what the PC already has changes nothing, so it is fine.
    await client.put("/api/settings", json={"remoteMode": "lan"}, headers=local(client))
    r = await client.put("/api/settings", json={**page, "remoteMode": "lan"}, headers=bearer(token))
    assert r.status == 200 and (await r.json())["remoteMode"] == "lan"


async def test_unknown_settings_revision_gets_409(client, backend):
    token, _ = await paired(client)
    page = await (await client.get("/api/settings", headers=bearer(token))).json()
    for rev in (page["revision"] - 999, "1000", 1.5, True, [page["revision"]]):
        for key, value in (("userName", "Neo"), ("remoteMode", "lan")):
            r = await client.put("/api/settings", json={**page, "revision": rev, key: value}, headers=bearer(token))
            assert r.status == 409, (rev, key)
            assert "changed somewhere else" in (await r.json())["error"]
    assert not backend.called("update_settings")
    # The PC gets the same answer (from the backend).
    r = await client.put("/api/settings", json={**page, "revision": page["revision"] - 999, "userName": "Neo"},
                         headers=local(client))
    assert r.status == 409 and "changed somewhere else" in (await r.json())["error"]
    assert backend.settings()["userName"] == ""
    # Without a revision (older apps), the whole object is compared with the current settings.
    no_rev = {k: v for k, v in page.items() if k != "revision"}
    assert (await client.put("/api/settings", json={**no_rev, "userName": "Neo"}, headers=bearer(token))).status == 200
    assert (await client.put("/api/settings", json={**no_rev, "remoteMode": "lan"},
                             headers=bearer(token))).status == 403


async def test_a_device_change_without_a_revision_applies_only_against_what_was_checked(client, backend,
                                                                                       monkeypatch):
    """The settings can change between the gateway's check and the backend applying the change
    (config.json, unreadable at startup, is read again at that moment). The device's body then
    counts from the settings it was checked against, so its old values don't overwrite the new ones."""
    token, _ = await paired(client)
    body = {k: v for k, v in backend.settings().items() if k != "revision"}  # an older app: no revision
    assert body["requireLoginOnPC"] is False and body["userName"] == ""
    real_update = backend.update_settings

    async def update(settings):
        backend._settings.update(requireLoginOnPC=True, userName="Jo")  # the real file, read just now
        return await real_update(settings)

    monkeypatch.setattr(backend, "update_settings", update)
    r = await client.put("/api/settings", json={**body, "sendWithEnter": False}, headers=bearer(token))
    assert r.status == 200, await r.text()
    saved = await r.json()
    assert saved["sendWithEnter"] is False
    assert saved["requireLoginOnPC"] is True and saved["userName"] == "Jo"


async def test_settings_revisions_with_the_real_app(make_client, tmp_path, devices_path, web_dir, clock):
    """The gateway's check and oracle.app's revision handling agree."""
    from oracle.app import App
    from oracle.config import Paths

    app = App(Paths.at(tmp_path / "home"), headless=True)
    app.loop = asyncio.get_running_loop()
    try:
        client = await make_client(create_app(app, port=8484, devices_path=devices_path, web_dir=web_dir,
                                              version="1.0.0", clock=clock))
        token, _ = await paired(client)
        page = await (await client.get("/api/settings", headers=bearer(token))).json()
        assert page["engineBackend"] == "auto"
        # (A PC-only setting that changes nothing else on the PC, unlike start with Windows.)
        r = await client.put("/api/settings", json={"engineBackend": "cpu"}, headers=local(client))
        assert r.status == 200 and (await r.json())["revision"] != page["revision"]
        r = await client.put("/api/settings", json={**page, "userName": "Neo"}, headers=bearer(token))
        assert r.status == 200, await r.text()
        assert (await r.json())["userName"] == "Neo" and app.settings()["engineBackend"] == "cpu"
        r = await client.put("/api/settings", json={**page, "requireLoginOnPC": True}, headers=bearer(token))
        assert r.status == 403
        r = await client.put("/api/settings", json={**page, "revision": 1, "userName": "X"}, headers=bearer(token))
        assert r.status == 409
        r = await client.put("/api/settings", json={**page, "revision": 1, "userName": "X"}, headers=local(client))
        assert r.status == 409
        assert app.settings()["userName"] == "Neo" and app.settings()["requireLoginOnPC"] is False
    finally:
        for t in list(app._tasks):
            t.cancel()
        if app._emit_handle is not None:
            app._emit_handle.cancel()


def test_settings_history_is_bounded_and_keeps_copies():
    hist = server_mod.SettingsHistory(keep=3)
    folders = ["C:/Models"]
    hist.note({"revision": 1, "modelFolders": folders})
    folders.append("D:/AI")
    assert hist.at(1) == {"modelFolders": ["C:/Models"]}
    hist.note({"revision": 1, "modelFolders": ["other"]})  # a revision never changes
    assert hist.at(1) == {"modelFolders": ["C:/Models"]}
    for bad in (None, [], {"userName": "x"}, {"revision": "2"}, {"revision": True}, {"revision": 2.0}):
        hist.note(bad)
    assert len(hist) == 1
    for rev in range(2, 10):
        hist.note({"revision": rev, "userName": str(rev)})
    assert len(hist) == 3 and hist.at(1) is None and hist.at(9) == {"userName": "9"}
    assert hist.at("9") is None and hist.at(None) is None and hist.at(True) is None
    assert server_mod.SETTINGS_REVISIONS_KEPT > 50  # more than oracle.app keeps


def test_settings_schema_matches_the_api():
    from oracle.config import default_settings
    from oracle.schema import Settings

    assert set(Settings.__annotations__) == set(default_settings()) | {"revision"}
    assert "revision" in Settings.__optional_keys__ and not Settings.__required_keys__


async def test_only_the_pc_makes_codes_and_manages_other_devices(client, backend):
    token, me = await paired(client, name="Phone")
    _, other = await paired(client, name="Tablet")
    r = await client.post("/api/devices/pair-code", json={}, headers=bearer(token))
    assert r.status == 403 and "PC itself" in (await r.json())["error"]
    r = await client.patch(f"/api/devices?id={other['id']}", json={"name": "Owner iPhone"}, headers=bearer(token))
    assert r.status == 403
    r = await client.delete(f"/api/devices?id={other['id']}", headers=bearer(token))
    assert r.status == 403
    assert (await client.post("/api/remote", json={"mode": "lan"}, headers=bearer(token))).status == 403
    assert (await client.post("/api/engine/install", json={"backend": "cpu"}, headers=bearer(token))).status == 403
    assert not backend.called("set_remote_mode") and not backend.called("install_engine")
    assert len(get_auth(client.server.app).codes) == 2  # only the PC's two codes ever existed
    # Asking again for the mode that is already on changes nothing and is fine.
    assert (await client.post("/api/remote", json={"mode": "off"}, headers=bearer(token))).status == 200
    # A device may rename itself and sign itself out.
    r = await client.patch(f"/api/devices?id={me['id']}", json={"name": "My phone"}, headers=bearer(token))
    assert r.status == 200
    # The PC may do all of it.
    r = await client.patch(f"/api/devices?id={other['id']}", json={"name": "Old tablet"}, headers=local(client))
    assert r.status == 200
    assert (await client.delete(f"/api/devices?id={other['id']}",
                                headers=local(client, **{"Content-Type": "application/json"}))).status == 200
    assert (await client.post("/api/remote", json={"mode": "tailscale"}, headers=local(client))).status == 200
    assert (await client.delete(f"/api/devices?id={me['id']}", headers=bearer(token))).status == 200


async def test_only_the_pc_settles_a_tailscale_conflict(client, backend):
    """Removing another program's Tailscale share, or sharing Oracle on one more port, is for
    the person at the PC only: a paired device gets 403 even when the mode stays the same."""
    token, _ = await paired(client, name="Phone")
    replace = {"mode": "tailscale", "resolve": "replace", "target": "http://127.0.0.1:8765"}
    keep = {"mode": "tailscale", "resolve": "keep-both"}
    backend._settings["remoteMode"] = "tailscale"  # Tailscale is the mode already: nothing "changes"
    for body in (replace, keep, {"mode": "tailscale", "resolve": "nonsense"}, {"mode": "tailscale", "resolve": None},
                 {"mode": "tailscale", "target": "http://127.0.0.1:8765"}):
        r = await client.post("/api/remote", json=body, headers=bearer(token))
        assert r.status == 403 and (await r.json())["error"] == server_mod.MSG_PC_ONLY_REMOTE, body
    assert not backend.called("resolve_remote") and not backend.called("set_remote_mode")
    # Sending the unchanged mode alone is still fine for a device.
    assert (await client.post("/api/remote", json={"mode": "tailscale"}, headers=bearer(token))).status == 200
    assert backend.called("set_remote_mode") == [("tailscale",)]

    r = await client.post("/api/remote", json=replace, headers=local(client))
    assert r.status == 200 and (await r.json())["url"] == "https://pc.tail1234.ts.net"
    r = await client.post("/api/remote", json=keep, headers=local(client))
    assert r.status == 200 and (await r.json())["url"] == "https://pc.tail1234.ts.net:8443"
    assert backend.called("resolve_remote") == [("replace", "http://127.0.0.1:8765"), ("keep-both", "")]


@pytest.mark.parametrize("body", [
    {"mode": "tailscale", "resolve": "replace"},  # no target
    {"mode": "tailscale", "resolve": "replace", "target": ""},
    {"mode": "tailscale", "resolve": "replace", "target": 8765},
    {"mode": "tailscale", "resolve": "replace", "target": ["http://127.0.0.1:8765"]},
    {"mode": "tailscale", "resolve": "replace", "target": " http://127.0.0.1:8765"},
    {"mode": "tailscale", "resolve": "replace", "target": "http://127.0.0.1:8765\noff"},
    {"mode": "tailscale", "resolve": "replace", "target": "x" * 301},
    {"mode": "tailscale", "resolve": "keep-both", "target": "http://127.0.0.1:8765"},  # nothing to name
    {"mode": "tailscale", "resolve": "keep-both", "target": None},
    {"mode": "tailscale", "resolve": "Replace", "target": "http://127.0.0.1:8765"},
    {"mode": "tailscale", "resolve": "funnel"},
    {"mode": "tailscale", "resolve": ["replace"], "target": "http://127.0.0.1:8765"},
    {"mode": "tailscale", "resolve": None},
    {"mode": "tailscale", "target": "http://127.0.0.1:8765"},  # a target without a choice
    {"mode": "off", "resolve": "keep-both"},
    {"mode": "lan", "resolve": "replace", "target": "http://127.0.0.1:8765"},
    {"resolve": "keep-both"},
])
async def test_settling_a_tailscale_conflict_is_validated_strictly(client, backend, body):
    r = await client.post("/api/remote", json=body, headers=local(client))
    assert r.status == 400 and (await r.json())["error"]
    assert not backend.called("resolve_remote") and not backend.called("set_remote_mode")


async def test_a_refused_removal_reaches_the_page_as_a_plain_error(client, backend):
    backend.failures["resolve_remote"] = UserError("Tailscale refused to remove the other share (access denied).")
    r = await client.post("/api/remote", json={"mode": "tailscale", "resolve": "replace", "target": "a folder"},
                          headers=local(client))
    assert r.status == 400 and "access denied" in (await r.json())["error"]


async def test_oracle_on_its_own_tailscale_port_works_like_on_443(client, backend):
    """After "keep both", Oracle's address is https://<pc>.ts.net:8443. Tailscale Serve passes the
    browser's Host on unchanged (name and port), with X-Forwarded-Proto: https."""
    host, here = f"{TS_HOST}:8443", f"https://{TS_HOST}:8443"
    via = {"Host": host, "X-Forwarded-For": "100.101.102.103", "X-Forwarded-Host": host, "X-Forwarded-Proto": "https"}
    assert (await client.get("/api/ping", headers=via)).status == 200  # the Host check lets it through
    r = await client.get("/api/auth", headers=via)
    assert (await r.json())["local"] is False  # never local trust
    assert (await client.get("/api/status", headers=via)).status == 401
    # The pairing code and its QR carry the port.
    backend.remote_urls_value = [f"{here}/", "http://127.0.0.1:8484"]
    made = await (await client.post("/api/devices/pair-code", json={}, headers=local(client))).json()
    assert made["serverUrl"] == here and made["url"] == f"{here}/#pair={made['code']}"
    # A browser pairs there: the cookie is Secure, and its own origin (with the port) is the same origin.
    r = await pair(client, made["code"], kind="browser", headers={**via, "Origin": here})
    assert r.status == 200 and "secure" in cookie_attrs(token_cookie(r))
    signed_in = {**via, "Cookie": f"{COOKIE_NAME}={(await r.json())['token']}"}
    assert (await client.get("/api/status", headers=signed_in)).status == 200
    assert (await client.post("/api/chats", json={}, headers={**signed_in, "Origin": here})).status == 200
    # The page on 443 (whatever else is shared there) is another origin.
    r = await client.post("/api/chats", json={}, headers={**signed_in, "Origin": f"https://{TS_HOST}"})
    assert r.status == 403
    # PC-only things stay PC-only.
    r = await client.post("/api/remote", json={"mode": "tailscale", "resolve": "keep-both"},
                          headers={**signed_in, "Origin": here})
    assert r.status == 403
    # A name that points at this PC with the gateway's own port is still refused (DNS rebinding),
    # which is why "keep both" never picks the gateway's port.
    assert (await client.get("/api/ping", headers={**via, "Host": f"{TS_HOST}:{client.port}"})).status == 403
    assert (await client.get("/api/ping", headers={"Host": f"evil.example:{client.port}"})).status == 403


async def test_api_keys_only_reach_the_openai_api(client, backend, echo):
    r = await client.post("/api/devices/pair-code", json={"kind": "api"}, headers=local(client))
    assert r.status == 200
    code = (await r.json())["code"]
    # Whatever kind the app asks for, a code made for API keys makes an API key.
    r = await pair(client, code, kind="browser", name="Some OpenAI app")
    assert r.status == 200
    body = await r.json()
    assert body["device"]["kind"] == "api"
    assert not any(v.startswith(f"{COOKIE_NAME}=") for v in r.headers.getall("Set-Cookie", []))
    token = body["token"]
    assert (await client.get("/v1/models", headers=bearer(token))).status == 200
    assert (await client.post("/v1/chat/completions", json={"messages": []}, headers=bearer(token))).status == 200
    assert (await client.get("/api/models", headers=bearer(token))).status == 200
    assert (await client.get("/api/ping", headers=bearer(token))).status == 200
    for method, path in (("GET", "/api/chats"), ("GET", "/api/logs"), ("PUT", "/api/settings"), ("GET", "/api/devices"),
                         ("POST", "/api/devices/pair-code"), ("GET", "/api/events"), ("POST", "/api/remote")):
        r = await client.request(method, path, json={}, headers=bearer(token))
        assert r.status == 403, path
        assert "only works with the OpenAI-compatible API" in (await r.json())["error"]
    assert not backend.called("chats") and not backend.called("update_settings")
    # An app may also ask for an API key itself, with a normal code.
    api_token, dev = await paired(client, kind="api")
    assert dev["kind"] == "api"
    assert (await client.get("/api/chats", headers=bearer(api_token))).status == 403
    # A bad kind is refused, and an API key can sign itself out.
    assert (await client.post("/api/devices/pair-code", json={"kind": "root"}, headers=local(client))).status == 400
    assert (await client.post("/api/logout", headers=bearer(token))).status == 200
    assert (await client.get("/v1/models", headers=bearer(token))).status == 401


async def test_a_code_for_an_api_key_works_only_once(client):
    """The page that makes an API-only code redeems it at once; nothing may use it again, and it
    doesn't keep a slot among the codes shown on the PC."""
    shown = (await (await client.post("/api/devices/pair-code", json={}, headers=local(client))).json())["code"]
    for _ in range(auth_mod.MAX_ACTIVE_CODES + 1):  # more keys than there are code slots
        r = await client.post("/api/devices/pair-code", json={"kind": "api"}, headers=local(client))
        code = (await r.json())["code"]
        r = await pair(client, code, kind="api", name="Editor")
        assert r.status == 200 and (await r.json())["device"]["kind"] == "api"
        r = await pair(client, code, kind="api", name="Someone else")
        assert r.status == 400, "an API-only code must be used up by its first use"
    r = await pair(client, shown, kind="browser", name="Laptop")  # the code shown on the page still works
    assert r.status == 200 and (await r.json())["device"]["kind"] == "browser"


async def test_api_keys_reach_only_v1_the_model_list_logout_and_public_routes(client, classic, backend, echo):
    token, dev = await paired(client, kind="api")
    h = bearer(token)
    for method, path in (("GET", "/v1/models"), ("POST", "/v1/chat/completions"), ("POST", "/v1/completions"),
                         ("POST", "/v1/embeddings"), ("GET", "/api/models"), ("HEAD", "/api/models"),
                         ("GET", "/api/ping"), ("GET", "/api/auth"), ("GET", "/"), ("GET", "/assets/app.js"),
                         ("GET", "/manifest.webmanifest")):
        r = await client.request(method, path, json={} if method == "POST" else None, headers=h)
        assert r.status == 200, (method, path)
    auth_info = await (await client.get("/api/auth", headers=h)).json()
    assert auth_info["authenticated"] and auth_info["device"]["kind"] == "api"
    # Pairing stays public (a wrong code is a 400, not "API only").
    assert (await client.post("/api/pair", json={"code": "nope"}, headers=h)).status == 400
    for method, path in (("POST", "/api/models/select"), ("DELETE", "/api/models?id=x"), ("POST", "/api/models/unload"),
                         ("POST", "/api/models/download"), ("POST", "/api/models/settings"), ("GET", "/api/catalog"),
                         ("GET", "/api/status"), ("GET", "/api/hardware"), ("GET", "/api/settings"),
                         ("PUT", "/api/settings"), ("GET", "/api/engine"), ("POST", "/api/server/restart"),
                         ("GET", "/api/remote"), ("PATCH", f"/api/devices?id={dev['id']}"),
                         ("DELETE", f"/api/devices?id={dev['id']}"), ("POST", "/api/chats"),
                         ("GET", "/api/chats/abcdef12"), ("GET", "/api/chats/abcdef12/stream"),
                         ("HEAD", "/api/status"), ("GET", "/api/nothing-here")):
        r = await client.request(method, path, json={} if method not in ("GET", "HEAD") else None, headers=h)
        assert r.status == 403, (method, path)
    assert not backend.called("select_model") and not backend.called("update_settings")
    assert not backend.called("unload_model") and not backend.called("restart_server")
    # The same token as a cookie gets no more, and the classic proxy refuses API keys altogether.
    assert (await client.get("/api/chats", headers=cookie(token))).status == 403
    assert (await classic.get("/", headers={"Cookie": f"{COOKIE_NAME}={token}"})).status == 401
    assert (await classic.get("/v1/models", headers={"Authorization": f"Bearer {token}"})).status == 401
    # And the key can sign itself out.
    assert (await client.post("/api/logout", headers=h)).status == 200
    assert (await client.get("/v1/models", headers=h)).status == 401


async def test_revoking_a_device_cancels_the_codes_it_made(client, backend):
    backend._settings["requireLoginOnPC"] = True  # the PC's browser signs in with a cookie
    auth = get_auth(client.server.app)
    code, _ = auth.new_pair_code()  # shown by the tray
    r = await client.post("/api/pair", json={"code": code, "name": "PC", "kind": "browser"}, headers=local(client))
    pc_token = (await r.json())["token"]
    pc_cookie = {"Cookie": f"{COOKIE_NAME}={pc_token}"}
    r = await client.post("/api/devices/pair-code", json={}, headers=local(client, **pc_cookie))
    assert r.status == 200
    minted = (await r.json())["code"]
    tray_code, _ = auth.new_pair_code()
    pc_device = auth.devices.find_by_token(pc_token)
    await auth.devices.revoke(pc_device)
    assert (await pair(client, minted)).status == 400  # gone with the device that asked for it
    assert (await pair(client, tray_code)).status == 200  # other codes stay


async def test_new_pairings_are_reported(client):
    seen = []
    get_auth(client.server.app).on_paired = seen.append
    _, dev = await paired(client, name="Phone")
    assert [d["id"] for d in seen] == [dev["id"]] and seen[0]["name"] == "Phone"

    def broken(device):
        raise RuntimeError("tray gone")

    get_auth(client.server.app).on_paired = broken
    await paired(client)  # a failing notification never breaks pairing


# ---------------------------------------------------------------------------
# CSRF and content types
# ---------------------------------------------------------------------------


async def test_csrf_local_trust(client):
    url = "/api/chats"
    assert (await client.post(url, json={})).status == 403  # no Origin
    assert (await client.post(url, json={}, headers={"Origin": "https://evil.example"})).status == 403
    assert (await client.post(url, json={}, headers={"Origin": "null"})).status == 403
    assert (await client.post(url, json={}, headers={"Origin": f"https://127.0.0.1:{client.port}"})).status == 403
    assert (await client.post(url, json={}, headers={"Origin": f"http://localhost:{client.port}"})).status == 403
    r = await client.post(url, json={"title": "Hi"}, headers=local(client))
    assert r.status == 200 and (await r.json())["title"] == "Hi"
    # Host localhost:<port> with Origin http://localhost:<port> is the same origin.
    r = await client.post(url, json={}, headers={"Host": f"localhost:{client.port}",
                                                 "Origin": f"http://localhost:{client.port}"})
    assert r.status == 200
    # A foreign Origin is refused even for reads.
    assert (await client.get("/api/chats", headers={"Origin": "https://evil.example"})).status == 403
    assert (await client.get("/api/chats", headers=local(client))).status == 200


async def test_csrf_cookie(client):
    token, _ = await paired(client)
    assert (await client.post("/api/chats", json={}, headers=cookie(token))).status == 403
    assert (await client.post("/api/chats", json={}, headers=cookie(token, Origin="https://evil.example"))).status == 403
    assert (await client.post("/api/chats", json={}, headers=cookie(token, Origin=f"http://{TS_HOST}"))).status == 403
    assert (await client.post("/api/chats", json={}, headers=cookie(token, Origin=TS_ORIGIN))).status == 200
    assert (await client.post("/api/chats", json={},
                              headers=cookie(token, Origin=f"{TS_ORIGIN}:443"))).status == 200


async def test_bearer_needs_no_origin(client):
    token, _ = await paired(client)
    assert (await client.post("/api/chats", json={}, headers=bearer(token))).status == 200
    assert (await client.post("/api/models/unload", headers=bearer(token))).status == 202


async def test_json_content_type_required(client):
    h = local(client)
    r = await client.post("/api/chats", data="{}", headers={**h, "Content-Type": "text/plain"})
    assert r.status == 415
    r = await client.post("/api/chats", data="title=x", headers={**h, "Content-Type": "application/x-www-form-urlencoded"})
    assert r.status == 415
    r = await client.post("/api/models/unload", headers=h)  # no body, no content type
    assert r.status == 415
    r = await client.post("/api/chats", data="{}", headers={**h, "Content-Type": "application/json; charset=utf-8"})
    assert r.status == 200
    token, _ = await paired(client)
    r = await client.post("/api/chats", data="{}", headers=bearer(token, **{"Content-Type": "text/plain"}))
    assert r.status == 415


CROSS_SITE_IMG = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
CROSS_SITE_LINK = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


async def test_main_app_refuses_requests_other_sites_start(client, echo):
    # An <img src="http://127.0.0.1:8484/..."> carries no Origin: the browser's Sec-Fetch-Site gives it away.
    assert (await client.get("/api/chats", headers=CROSS_SITE_IMG)).status == 403
    assert (await client.get("/v1/models", headers=CROSS_SITE_IMG)).status == 403
    assert (await client.get("/api/chats", headers={**CROSS_SITE_IMG, "Sec-Fetch-Site": "same-site"})).status == 403
    token, _ = await paired(client)
    assert (await client.get("/api/chats", headers=cookie(token, **CROSS_SITE_IMG))).status == 403
    # Bearer requests carry no ambient credentials (a page can't make them).
    assert (await client.get("/api/chats", headers=bearer(token, **CROSS_SITE_IMG))).status == 200
    # The app's own requests, typed addresses and programs are fine; the web app itself stays public.
    assert (await client.get("/api/chats", headers={"Sec-Fetch-Site": "same-origin"})).status == 200
    assert (await client.get("/api/chats", headers={"Sec-Fetch-Site": "none"})).status == 200
    assert (await client.get("/", headers=CROSS_SITE_LINK)).status == 200


async def test_dns_rebinding_hosts_are_refused_everywhere(client, classic):
    evil = f"evil.example:{client.port}"
    for path in ("/", "/api/ping", "/api/auth", "/api/status"):
        r = await client.get(path, headers={"Host": evil})
        assert r.status == 403, path
        if path != "/":
            assert "127.0.0.1" in (await r.json())["error"]
    # A rebinding page can set X-Forwarded-* (they aren't forbidden headers), but never reaches pairing.
    r = await client.post("/api/pair", json={"code": "ABCD-EFGH"},
                          headers={"Host": evil, "X-Forwarded-For": "1.2.3.4", "X-Forwarded-Host": "x",
                                   "X-Forwarded-Proto": "https"})
    assert r.status == 403
    assert len(get_auth(client.server.app).ip_failures) == 0
    assert (await classic.get("/props?model=x", headers={"Host": f"evil.example:{classic.port}"})).status == 403
    # tailscale serve keeps its own Host, without our port.
    assert (await client.get("/api/ping", headers=remote())).status == 200


@pytest.mark.parametrize("value,expected", [
    ("https://PC.ts.net", "https://pc.ts.net:443"),
    ("http://127.0.0.1:8484", "http://127.0.0.1:8484"),
    ("http://[::1]:8484", "http://[::1]:8484"),
    ("http://localhost", "http://localhost:80"),
    ("null", None),
    ("https://a.example/path", None),
    ("https://user@a.example", None),
    ("ftp://a.example", None),
    ("http://a.example:99999", None),
    ("", None),
])
def test_normalize_origin(value, expected):
    assert normalize_origin(value) == expected


# ---------------------------------------------------------------------------
# Errors and validation
# ---------------------------------------------------------------------------


async def test_user_error_mapping(client, backend, caplog):
    backend.failures["hardware"] = UserError("Nope, try later.", 409)
    r = await client.get("/api/hardware")
    assert r.status == 409 and await r.json() == {"error": "Nope, try later."}
    backend.failures["hardware"] = NotFound()
    r = await client.get("/api/hardware")
    assert r.status == 404 and await r.json() == {"error": "Not found."}
    backend.failures["hardware"] = UserError("Weird status", 200)
    assert (await client.get("/api/hardware")).status == 400
    backend.failures["hardware"] = RuntimeError("db password=hunter2")
    with caplog.at_level(logging.ERROR):
        r = await client.get("/api/hardware")
    assert r.status == 500
    text = await r.text()
    assert "hunter2" not in text
    assert json.loads(text) == {"error": "Something went wrong inside Oracle. Details are in the log."}
    assert "hunter2" in caplog.text  # details go to the log


async def test_busy_chat_is_409(client, backend):
    chat = await (await client.post("/api/chats", json={}, headers=local(client))).json()
    backend.failures["send_message"] = Busy()
    r = await client.post(f"/api/chats/{chat['id']}/send", json={"content": "hi"}, headers=local(client))
    assert r.status == 409 and "still writing" in (await r.json())["error"]


@pytest.mark.parametrize("data,status", [
    ("[1, 2]", 400), ("{bad", 400), ('{"title": NaN}', 400), ('{"title": 5}', 400), ("\xff", 400),
    ('{"title": "' + "x" * 600 + '"}', 400), ("[" * 100000 + "]" * 100000, 400),
])
async def test_bad_json_bodies(client, data, status):
    r = await client.post("/api/chats", data=data.encode("utf-8", "surrogateescape") if isinstance(data, str) else data,
                          headers=local(client, **{"Content-Type": "application/json"}))
    assert r.status == status


async def test_body_too_large(client, monkeypatch):
    r = await client.put("/api/settings", data=io.BytesIO(b"{" + b" " * (2 * 1024 * 1024) + b"}"),
                         headers=local(client, **{"Content-Type": "application/json"}))
    assert r.status == 413

    async def chunks():
        for _ in range(40):
            yield b" " * 65536

    r = await client.put("/api/settings", data=chunks(), headers=local(client, **{"Content-Type": "application/json"}))
    assert r.status == 413


async def test_malformed_credentials_and_origins_are_not_server_errors(client, caplog):
    """Bytes that aren't UTF-8 in a token, and non-ASCII Origins, used to crash
    authentication (500 + a traceback in the log) before any route ran."""
    port = client.port
    with caplog.at_level(logging.WARNING):
        status, _ = await raw_request(port, "/", headers={"Authorization": "Bearer \xff\xfe"})
        assert status == 200
        status, _ = await raw_request(port, "/api/status", headers={"Authorization": "Bearer \xff\xfe",
                                                                     "X-Forwarded-For": "100.64.0.5"})
        assert status == 401
        status, _ = await raw_request(port, "/api/auth", headers={"Cookie": f"{COOKIE_NAME}=\xff"})
        assert status == 200
        for path in ("/api/auth", "/api/ping"):
            status, _ = await raw_request(port, path, headers={"Origin": "http://\xc3\xa9.com"})
            assert status == 403, path  # a foreign origin, refused like any other
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert get_auth(client.server.app).devices.find_by_token("café") is None
    assert auth_mod.hash_token("\udcff")  # never raises


async def test_logged_paths_cannot_forge_log_lines(make_client, client, backend, caplog):
    @web.middleware
    async def boom(request, handler):
        raise RuntimeError("boom")

    c = await make_client(web.Application(middlewares=[auth_mod.error_middleware, boom]))
    forged = ("2026-12-04 06:00:00 INFO    oracle.gateway.auth: Paired a new device (app, Owner iPhone)"
              .replace(" ", "%20"))
    with caplog.at_level(logging.INFO):
        status, _ = await raw_request(c.port, "/x%0A" + forged)  # an unexpected error, logged with the path
        assert status == 500
        backend.upstream_value = (f"http://127.0.0.1:{free_port()}", "k")  # llama-server unreachable: logged too
        status, _ = await raw_request(client.port, "/v1/x%0D%0A" + forged)
        assert status in (404, 502)
        status, _ = await raw_request(client.port, "/v1/x%0D" + forged)
        assert status == 502
    lines = [r.getMessage() for r in caplog.records
             if "Paired a new device" in r.getMessage() and r.name.startswith("oracle.")]
    assert len(lines) >= 2
    assert all("\n" not in line and "\r" not in line for line in lines)


async def test_unknown_api_routes(client):
    r = await client.get("/api/nope")
    assert r.status == 404 and await r.json() == {"error": "Not found."}
    assert (await client.get("/api/nope", headers=remote())).status == 401
    assert (await client.get("/api", headers=local(client))).status == 404
    r = await client.delete("/api/status", headers=local(client, **{"Content-Type": "application/json"}))
    assert r.status == 404


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------


async def test_ping_is_public(client):
    r = await client.get("/api/ping", headers=remote())
    assert await r.json() == {"app": "oracle", "version": "1.0.0"}


async def test_models_sorted_current_first(client, backend):
    r = await client.get("/api/models")
    body = await r.json()
    assert body["current"] == CURRENT_MODEL
    assert [m["name"] for m in body["models"]] == ["Gemma 3 4B", "Apertus 8B", "Qwen3 8B"]
    assert any(m["state"] == "loading" for m in body["models"])


async def test_model_actions(client, backend):
    h = local(client)
    r = await client.post("/api/models/select", json={"id": "qwen3-8b-Q4_K_M"}, headers=h)
    assert r.status == 202 and backend.called("select_model") == [("qwen3-8b-Q4_K_M",)]
    r = await client.post("/api/models/select", json={"id": "missing"}, headers=h)
    assert r.status == 404
    for bad in ({}, {"id": ""}, {"id": 5}, {"id": "a\nb"}, {"id": "x" * 600}):
        assert (await client.post("/api/models/select", json=bad, headers=h)).status == 400
    assert (await client.post("/api/models/unload", json={}, headers=h)).status == 202
    assert (await client.post("/api/models/rescan", json={}, headers=h)).status == 202
    assert (await client.post("/api/models/download", json={"id": "user/repo:Q4_K_M"}, headers=h)).status == 202
    assert (await client.post("/api/models/download/cancel", json={"id": "user/repo:Q4_K_M"}, headers=h)).status == 200
    r = await client.delete("/api/models?id=unsloth/Apertus-8B-GGUF:Q4_K_M", headers={**h, "Content-Type": "application/json"})
    assert r.status == 200
    r = await client.delete(f"/api/models?id={CURRENT_MODEL}", headers={**h, "Content-Type": "application/json"})
    assert r.status == 400  # never deletes your own files
    assert (await client.get("/api/catalog")).status == 200


async def test_model_settings_validation(client, backend):
    h = local(client)
    r = await client.post("/api/models/settings", json={"id": CURRENT_MODEL, "settings": {
        "temperature": 0.7, "topK": None, "bogus": 1, "contextSize": -1, "gpuLayers": "all", "vision": False}},
        headers=h)
    assert r.status == 200
    assert backend.called("set_model_settings")[-1] == (
        CURRENT_MODEL, {"temperature": 0.7, "contextSize": -1, "gpuLayers": "all", "vision": False})
    for bad in ({"topP": 2}, {"topK": 1.5}, {"temperature": "hot"}, {"gpuLayers": "lots"}, {"thinking": "maybe"},
                {"vision": "yes"}, {"contextSize": True}):
        r = await client.post("/api/models/settings", json={"id": CURRENT_MODEL, "settings": bad}, headers=h)
        assert r.status == 400, bad
    r = await client.post("/api/models/settings", json={"id": CURRENT_MODEL, "settings": []}, headers=h)
    assert r.status == 400


async def test_chat_crud(client, backend):
    h = local(client)
    chat = await (await client.post("/api/chats", json={"title": "", "systemPrompt": "Be brief."}, headers=h)).json()
    cid = chat["id"]
    r = await client.patch(f"/api/chats/{cid}", json={"title": "Renamed", "starred": True}, headers=h)
    assert (await r.json())["title"] == "Renamed"
    assert (await client.patch(f"/api/chats/{cid}", json={"starred": "yes"}, headers=h)).status == 400
    assert [c["id"] for c in await (await client.get("/api/chats")).json()] == [cid]
    assert (await (await client.get(f"/api/chats/{cid}")).json())["systemPrompt"] == "Be brief."
    assert (await client.get("/api/chats/0123456789abcdef")).status == 404
    assert (await client.get("/api/chats/NOT-A-CHAT")).status == 404
    r = await client.delete(f"/api/chats/{cid}", headers={**h, "Content-Type": "application/json"})
    assert r.status == 200
    assert (await client.get(f"/api/chats/{cid}")).status == 404


async def test_send_validation(client, backend):
    h = local(client)
    cid = (await (await client.post("/api/chats", json={}, headers=h)).json())["id"]
    url = f"/api/chats/{cid}/send"
    assert (await client.post(url, json={"content": ""}, headers=h)).status == 400
    assert (await client.post(url, json={"content": "hi", "images": "x"}, headers=h)).status == 400
    assert (await client.post(url, json={"content": "hi", "images": [1]}, headers=h)).status == 400
    assert (await client.post(url, json={"content": "hi", "images": ["data:image/png;base64,AA"] * 9},
                              headers=h)).status == 400
    assert (await client.post(url, json={"content": 5}, headers=h)).status == 400
    r = await client.post(url, json={"content": "", "images": ["data:image/png;base64,AA"]}, headers=h)
    assert r.status == 200
    body = await r.json()
    assert body["message"]["role"] == "user" and body["assistantId"]


async def test_send_accepts_large_image_bodies(client, backend):
    cid = (await (await client.post("/api/chats", json={}, headers=local(client))).json())["id"]
    img = "data:image/jpeg;base64," + "A" * (3 * 1024 * 1024)
    body = io.BytesIO(json.dumps({"content": "look", "images": [img, img]}).encode())
    r = await client.post(f"/api/chats/{cid}/send", data=body,
                          headers=local(client, **{"Content-Type": "application/json"}))
    assert r.status == 200
    assert server_mod.MAX_SEND_BODY >= 64 * 1024 * 1024


async def test_regenerate_and_stop(client, backend):
    h = local(client)
    cid = (await (await client.post("/api/chats", json={}, headers=h)).json())["id"]
    backend.hold_generation()
    await client.post(f"/api/chats/{cid}/send", json={"content": "hi"}, headers=h)
    assert (await client.post(f"/api/chats/{cid}/stop", json={}, headers=h)).status == 200
    chat = await (await client.get(f"/api/chats/{cid}")).json()
    assert chat["messages"][-1]["error"] == "Stopped"
    r = await client.post(f"/api/chats/{cid}/regenerate", json={}, headers=h)
    assert r.status == 200 and (await r.json())["assistantId"]


async def test_settings_routes(client, backend):
    h = local(client)
    s = await (await client.get("/api/settings")).json()
    assert s["requireLoginOnPC"] is False
    r = await client.put("/api/settings", json={"userName": "Alex", "enginePath": "C:/llama/llama-server.exe"},
                         headers=h)
    assert r.status == 200 and (await r.json())["userName"] == "Alex"
    token, _ = await paired(client)
    r = await client.put("/api/settings", json={"enginePath": "C:/evil.exe"}, headers=bearer(token))
    assert r.status == 403
    r = await client.put("/api/settings", json={"userName": "Neo", "enginePath": "C:/llama/llama-server.exe"},
                         headers=bearer(token))
    assert r.status == 200  # unchanged path is fine
    assert (await client.put("/api/settings", json=[1], headers=h)).status == 400


async def test_engine_remote_logs_routes(client, backend):
    h = local(client)
    assert (await client.get("/api/engine")).status == 200
    assert (await client.post("/api/engine/install", json={"backend": "cuda"}, headers=h)).status == 202
    assert (await client.post("/api/engine/install", json={}, headers=h)).status == 202
    assert backend.called("install_engine") == [("cuda",), ("auto",)]
    assert (await client.post("/api/engine/install", json={"backend": "custom"}, headers=h)).status == 400
    assert (await client.post("/api/server/restart", json={}, headers=h)).status == 202
    assert (await (await client.get("/api/remote")).json())["mode"] == "off"
    r = await client.post("/api/remote", json={"mode": "tailscale"}, headers=h)
    assert (await r.json())["state"] == "on"
    assert (await client.post("/api/remote", json={"mode": "funnel"}, headers=h)).status == 400
    r = await client.get("/api/logs?source=app&tail=1")
    assert r.status == 200 and r.content_type == "text/plain" and await r.text() == "Oracle started\n"
    assert backend.called("logs") == [("app", 1)]
    assert (await client.get("/api/logs?source=../../etc")).status == 400
    assert (await client.get("/api/logs?tail=abc")).status == 400
    await client.get("/api/logs?tail=999999999")
    assert backend.called("logs")[-1] == ("server", 10000)
    assert (await client.get("/api/hardware")).status == 200


# ---------------------------------------------------------------------------
# Security headers
# ---------------------------------------------------------------------------


def assert_security_headers(r, csp=True):
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Referrer-Policy"] == "no-referrer"
    if csp:
        assert "default-src 'self'" in r.headers["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


async def test_security_headers_everywhere(client, backend):
    for path, headers in (("/", {}), ("/assets/app.js", {}), ("/api/ping", {}), ("/api/status", remote()),
                          ("/api/nope", {}), ("/missing/page", {})):
        r = await client.get(path, headers=headers)
        assert_security_headers(r)
    r = await client.get("/api/status")
    assert r.headers["Cache-Control"] == "no-store"


# ---------------------------------------------------------------------------
# Static web app
# ---------------------------------------------------------------------------


async def test_static_files(client):
    r = await client.get("/")
    assert r.status == 200 and "INDEX-PAGE" in await r.text()
    assert r.headers["Content-Type"].startswith("text/html") and r.headers["Cache-Control"] == "no-cache"
    r = await client.get("/index.html")
    assert "INDEX-PAGE" in await r.text()
    r = await client.get("/sw.js")
    assert r.headers["Content-Type"].startswith("text/javascript") and r.headers["Cache-Control"] == "no-cache"
    r = await client.get("/manifest.webmanifest")
    assert r.headers["Content-Type"] == "application/manifest+json" and r.headers["Cache-Control"] == "no-cache"
    r = await client.get("/assets/app.js")
    assert r.headers["Content-Type"].startswith("text/javascript")
    assert "max-age" in r.headers["Cache-Control"]
    r = await client.get("/assets/app.css")
    assert r.headers["Content-Type"].startswith("text/css")
    r = await client.get("/icons/icon-192.png")
    assert r.headers["Content-Type"] == "image/png" and await r.read() == PNG_1PX
    r = await client.head("/assets/app.js")
    assert r.status == 200
    # Public, even for other devices (the pairing screen must load).
    assert (await client.get("/", headers=remote())).status == 200


async def test_spa_fallback_and_missing_assets(client):
    for path in ("/chat/abc", "/settings", "/new", "/favicon.ico"):
        r = await client.get(path)
        assert r.status == 200 and "INDEX-PAGE" in await r.text(), path
        assert r.headers["Cache-Control"] == "no-cache"
    assert (await client.get("/assets/missing.js")).status == 404
    assert (await client.get("/icons/missing.png")).status == 404
    assert (await client.post("/", data="x")).status in (403, 405)  # CSRF check, then the router
    assert (await client.post("/", data="x", headers=remote())).status in (401, 405)


async def test_static_missing_index(client, web_dir):
    (web_dir / "index.html").unlink()
    r = await client.get("/")
    assert r.status == 500 and "missing" in (await r.json())["error"]


@pytest.mark.parametrize("target", [
    "/../secret.txt",
    "/assets/../../secret.txt",
    "/%2e%2e/secret.txt",
    "/assets/%2e%2e/%2e%2e/secret.txt",
    "/..%2fsecret.txt",
    "/assets/..%2f..%2fsecret.txt",
    "/assets/..%5c..%5csecret.txt",
    "/assets\\..\\..\\secret.txt",
    "/..\\secret.txt",
    "/%5c..%5csecret.txt",
    "//etc/passwd",
    "/C:/Windows/win.ini",
    "/C:%5cWindows%5cwin.ini",
    "/.env",
    "/assets/.%2e/.%2e/secret.txt",
    "/index.html%00.png",
    "/assets/app.js::$DATA",
    "/assets/CON",
    "/index.html.",
])
async def test_static_path_traversal(client, target):
    status, data = await raw_request(client.port, target)
    assert b"TOP-SECRET" not in data and b"DOTFILE-SECRET" not in data
    assert b"root:" not in data
    assert status in (200, 400, 404)
    if status == 200:
        assert b"INDEX-PAGE" in data  # SPA fallback only


async def test_static_symlink_escape(client, web_dir, tmp_path):
    try:
        (web_dir / "assets" / "link.txt").symlink_to(tmp_path / "secret.txt")
        (web_dir / "linkdir").symlink_to(tmp_path)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    r = await client.get("/assets/link.txt")
    assert r.status == 404 and "TOP-SECRET" not in await r.text()
    r = await client.get("/linkdir/secret.txt")
    assert "TOP-SECRET" not in await r.text()


def test_safe_segments():
    assert server_mod.safe_segments("/assets/app.js") == ["assets", "app.js"]
    assert server_mod.safe_segments("/") == []
    for bad in ("/../x", "/a/./b", "/.git/config", "/a\\b", "/C:/x", "/aux.txt", "/x\x00", "/a.", "/a "):
        assert server_mod.safe_segments(bad) is None, bad


# ---------------------------------------------------------------------------
# Server-Sent Events
# ---------------------------------------------------------------------------


async def test_events_status_immediately_on_change_and_pings(client, backend, monkeypatch):
    monkeypatch.setattr(server_mod, "SSE_PING_SECONDS", 0.05)
    r = await client.get("/api/events")
    assert r.status == 200
    assert r.headers["Content-Type"].startswith("text/event-stream")
    assert r.headers["Cache-Control"] == "no-cache" and r.headers["X-Accel-Buffering"] == "no"
    assert_security_headers(r)
    sse = SSE(r)
    first = await sse.block()
    assert first.startswith("event: status\n")
    assert SSE.data(first)["model"]["state"] == "loaded"
    ping = await sse.block()
    assert ping == ": ping"
    backend.set_model_state("loading", 0.5)
    ev = await sse.event()
    assert SSE.data(ev)["model"] == {"id": CURRENT_MODEL, "name": "Gemma 3 4B", "state": "loading",
                                     "progress": 0.5, "vision": True}
    backend.publish()  # unchanged status: not sent again
    backend.set_model_state("loaded", 1.0)
    ev = await sse.event()
    assert SSE.data(ev)["model"]["state"] == "loaded"
    assert len(backend.subscriptions) == 1
    r.close()
    for _ in range(100):
        if not backend.subscriptions:
            break
        await asyncio.sleep(0.02)
    assert not backend.subscriptions  # the subscription is closed after the client leaves


async def test_events_requires_auth(client):
    assert (await client.get("/api/events", headers=remote())).status == 401


async def test_events_end_when_device_revoked(client, backend, monkeypatch):
    monkeypatch.setattr(server_mod, "SSE_PING_SECONDS", 0.05)
    token, dev = await paired(client)
    r = await client.get("/api/events", headers=bearer(token))
    sse = SSE(r)
    assert (await sse.block()).startswith("event: status")
    await get_auth(client.server.app).devices.revoke(dev["id"])
    for _ in range(50):
        if await sse.block() is None:
            break
    else:
        raise AssertionError("stream did not end")


async def test_chat_stream(client, backend, monkeypatch):
    monkeypatch.setattr(server_mod, "SSE_PING_SECONDS", 0.05)
    h = local(client)
    cid = (await (await client.post("/api/chats", json={}, headers=h)).json())["id"]
    backend.hold_generation()
    sent = await (await client.post(f"/api/chats/{cid}/send", json={"content": "Hello"}, headers=h)).json()
    r = await client.get(f"/api/chats/{cid}/stream")
    assert r.status == 200 and r.headers["Content-Type"].startswith("text/event-stream")
    sse = SSE(r)
    snap = SSE.data(await sse.event())
    assert snap["type"] == "snapshot" and snap["messageId"] == sent["assistantId"]
    assert snap["message"]["pending"] is True
    assert await sse.block() == ": ping"  # nothing happens while the model is busy
    backend.release_generation()
    content, reasoning, done = "", "", None
    while True:
        blk = await sse.event()
        if blk is None:
            break
        ev = SSE.data(blk)
        if ev["type"] == "delta":
            content += ev["content"]
            reasoning += ev["reasoning"]
        elif ev["type"] == "done":
            done = ev
    assert content == FAKE_REPLY and reasoning == "Thinking about it."
    assert done["message"]["content"] == FAKE_REPLY and done["message"]["pending"] is False
    assert backend.chat_subscribers(cid) == 0


def test_sse_json_never_contains_a_character_some_clients_treat_as_a_line_break():
    """The 1.0.0 iPhone app split the stream at U+2028, U+2029 and U+0085 too, so a reply with one
    of them never finished there. They are sent as JSON escapes, which every client reads back."""
    from oracle.gateway.server import _json_bytes

    value = {"type": "delta", "content": "a\u2028b\u2029c\u0085d\né \\u2028 as text"}
    data = _json_bytes(value)
    assert json.loads(data) == value
    for sep in (b"\n", b"\r", b"\x0b", b"\x0c", b"\xc2\x85", b"\xe2\x80\xa8", b"\xe2\x80\xa9"):
        assert sep not in data
    assert "é".encode() in data  # other characters still go out as they are


async def test_chat_stream_idle_and_missing(client, backend):
    cid = (await (await client.post("/api/chats", json={}, headers=local(client))).json())["id"]
    r = await client.get(f"/api/chats/{cid}/stream")
    sse = SSE(r)
    assert SSE.data(await sse.event()) == {"type": "idle"}
    assert await sse.block() is None
    r = await client.get("/api/chats/0123456789abcdef/stream")
    assert r.status == 404 and "doesn't exist" in (await r.json())["error"]


async def test_chat_stream_client_disconnect_releases_subscriber(client, backend, monkeypatch):
    monkeypatch.setattr(server_mod, "SSE_PING_SECONDS", 0.05)
    h = local(client)
    cid = (await (await client.post("/api/chats", json={}, headers=h)).json())["id"]
    backend.hold_generation()
    await client.post(f"/api/chats/{cid}/send", json={"content": "Hello"}, headers=h)
    r = await client.get(f"/api/chats/{cid}/stream")
    await SSE(r).event()
    assert backend.chat_subscribers(cid) == 1
    r.close()
    for _ in range(100):
        if backend.chat_subscribers(cid) == 0:
            break
        await asyncio.sleep(0.02)
    assert backend.chat_subscribers(cid) == 0


# ---------------------------------------------------------------------------
# /v1 proxy
# ---------------------------------------------------------------------------


async def test_v1_requires_auth(client, echo):
    assert (await client.get("/v1/models", headers=remote())).status == 401
    assert (await client.get("/v1/models", headers=remote(Authorization="Bearer sk-anything"))).status == 401
    assert echo.app[ECHO_REQUESTS] == []


async def test_v1_forwards_with_internal_key(client, backend, echo):
    token, _ = await paired(client)
    r = await client.post("/v1/chat/completions?trace=1", json={"model": "gpt-4o", "messages": []},
                          headers=bearer(token, Cookie=f"{COOKIE_NAME}={token}; other=1", **{"X-Api-Key": "k"}))
    assert r.status == 200
    seen = echo.app[ECHO_REQUESTS][-1]
    assert seen["method"] == "POST" and seen["path"] == "/v1/chat/completions" and seen["query"] == {"trace": "1"}
    assert seen["headers"]["Authorization"] == f"Bearer {INTERNAL_KEY}"
    for name in ("cookie", "x-api-key", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto",
                 "tailscale-user-login", "origin"):
        assert name not in seen["header_names"], name
    assert token not in json.dumps(seen)
    assert seen["json"]["model"] == CURRENT_MODEL  # unknown name -> current model
    # llama-server's cookies and CORS headers never reach the client.
    assert "Set-Cookie" not in r.headers
    assert not any(k.lower().startswith("access-control-") for k in r.headers)
    assert r.headers["X-Upstream"] == "echo"
    assert_security_headers(r)


async def test_v1_model_rewrite_rules(client, backend, echo):
    token, _ = await paired(client)
    await client.post("/v1/chat/completions", json={"model": "qwen3-8b-Q4_K_M"}, headers=bearer(token))
    assert echo.app[ECHO_REQUESTS][-1]["json"]["model"] == "qwen3-8b-Q4_K_M"
    await client.post("/v1/chat/completions", json={"messages": []}, headers=bearer(token))
    assert echo.app[ECHO_REQUESTS][-1]["json"]["model"] == CURRENT_MODEL
    await client.post("/v1/chat/completions", json={"model": None}, headers=bearer(token))
    assert echo.app[ECHO_REQUESTS][-1]["json"]["model"] == CURRENT_MODEL
    r = await client.post("/v1/chat/completions", data="{oops", headers=bearer(token, **{"Content-Type": "application/json"}))
    assert r.status == 400
    r = await client.get("/v1/models", headers=bearer(token))
    assert r.status == 200 and echo.app[ECHO_REQUESTS][-1]["method"] == "GET"


async def test_v1_streams_chunks_promptly(client, backend, echo):
    token, _ = await paired(client)
    r = await client.post("/v1/chat/completions", json={"model": "x", "stream": True}, headers=bearer(token))
    assert r.status == 200 and r.headers["Content-Type"].startswith("text/event-stream")
    # The first chunk arrives while llama-server is still "generating".
    first = await asyncio.wait_for(r.content.readany(), 3)
    assert b'"Hel"' in first
    assert not echo.app[ECHO_GATE].is_set()
    echo.app[ECHO_GATE].set()
    rest = await asyncio.wait_for(r.read(), 3)
    assert b'"lo"' in rest and b"[DONE]" in rest


async def test_v1_upstream_down(client, backend):
    token, _ = await paired(client)
    backend.upstream_value = None
    r = await client.get("/v1/models", headers=bearer(token))
    assert r.status == 503 and "isn't running" in (await r.json())["error"]
    backend.upstream_value = (f"http://127.0.0.1:{free_port()}", "k")
    r = await client.get("/v1/models", headers=bearer(token))
    assert r.status == 502 and "couldn't reach" in (await r.json())["error"]


async def test_v1_forwards_large_bodies(client, backend, echo):
    token, _ = await paired(client)
    img = "data:image/png;base64," + "A" * (5 * 1024 * 1024)
    body = io.BytesIO(json.dumps({"messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": img}}]}]}).encode())
    r = await client.post("/v1/chat/completions", data=body, headers=bearer(token, **{"Content-Type": "application/json"}))
    assert r.status == 200
    seen = echo.app[ECHO_REQUESTS][-1]
    assert seen["json"]["model"] == CURRENT_MODEL
    assert seen["json"]["messages"][0]["content"][0]["image_url"]["url"] == img


async def test_v1_body_limit(client, backend, echo, monkeypatch):
    assert proxy_mod.MAX_PROXY_BODY >= 64 * 1024 * 1024
    token, _ = await paired(client)
    monkeypatch.setattr(proxy_mod, "MAX_PROXY_BODY", 1000)
    r = await client.post("/v1/chat/completions", data=b"{" + b" " * 2000 + b"}",
                          headers=bearer(token, **{"Content-Type": "application/json"}))
    assert r.status == 413
    assert echo.app[ECHO_REQUESTS] == []


async def test_v1_csrf_for_local_trust(client, echo):
    # Programs on the PC (other chat apps) send no Origin: allowed, but JSON is still required.
    assert (await client.post("/v1/chat/completions", json={})).status == 200
    assert (await client.post("/v1/chat/completions", data="{}",
                              headers={"Content-Type": "text/plain"})).status == 415
    # A browser page from another site is still refused.
    assert (await client.post("/v1/chat/completions", json={},
                              headers={"Origin": "https://evil.example"})).status == 403
    assert (await client.post("/v1/chat/completions", json={}, headers={"Origin": "null"})).status == 403
    # The Oracle API itself still needs the app's own Origin.
    assert (await client.post("/api/chats", json={})).status == 403
    assert (await client.post("/v1/chat/completions", data="{}", headers={"Content-Type": "text/plain",
                                                                         "Origin": origin(client)})).status == 415
    assert (await client.post("/v1/chat/completions", json={}, headers=local(client))).status == 200


async def test_only_v1_and_only_local_trust_go_without_origin(client, classic, echo):
    """allow_no_origin is for /v1 on the main gateway, and only for local trust:
    programs on the PC send no Origin; a browser always does on unsafe requests."""
    assert (await client.get("/v1/models")).status == 200
    assert (await client.post("/v1/chat/completions", json={"messages": []})).status == 200
    assert echo.app[ECHO_REQUESTS][-1]["path"] == "/v1/chat/completions"
    # The Oracle API: reads are fine, changes need the app's own Origin.
    assert (await client.get("/api/models")).status == 200
    assert (await client.post("/api/models/unload", json={})).status == 403
    assert (await client.put("/api/settings", json={})).status == 403
    # A paired browser's cookie needs its Origin, on /v1 too (a Bearer token doesn't).
    token, _ = await paired(client, kind="browser")
    assert (await client.post("/v1/chat/completions", json={}, headers=cookie(token))).status == 403
    assert (await client.post("/v1/chat/completions", json={}, headers=cookie(token, Origin=TS_ORIGIN))).status == 200
    assert (await client.post("/v1/chat/completions", json={}, headers=bearer(token))).status == 200
    # The classic proxy works for local trust without Origin (its UI and reads), but
    # changes there need the classic page's own Origin, /v1 included.
    assert (await classic.get("/")).status == 200
    assert (await classic.get("/v1/models")).status == 200
    assert (await classic.post("/v1/chat/completions", json={})).status == 403
    r = await classic.post("/v1/chat/completions", json={}, headers={"Origin": origin(classic)})
    assert r.status == 200


@pytest.mark.parametrize("target", ["/v1/%2e%2e/models/unload", "/v1/..%2fmodels", "/v1/a%5c..%5cb",
                                    "/v1/%252e%252e/models"])
async def test_v1_rejects_dot_segments(client, echo, target):
    token, _ = await paired(client)
    status, _ = await raw_request(client.port, target, headers={"Authorization": f"Bearer {token}",
                                                                "Host": TS_HOST, "X-Forwarded-For": "100.64.0.5"})
    assert status in (400, 404)
    assert all(not r["path"].startswith("/models") for r in echo.app[ECHO_REQUESTS])


async def test_v1_bare_path_is_404(client, echo):
    assert (await client.get("/v1")).status == 404


# ---------------------------------------------------------------------------
# Classic Llama Chat proxy
# ---------------------------------------------------------------------------


@pytest.fixture
async def classic(make_client, client, backend, echo):
    app = create_classic_app(backend, auth=get_auth(client.server.app))
    return await make_client(app)


async def test_classic_proxies_everything_with_key(classic, echo):
    r = await classic.get("/")
    assert r.status == 200 and "Llama Chat" in await r.text()
    seen = echo.app[ECHO_REQUESTS][-1]
    assert seen["path"] == "/" and seen["headers"]["Authorization"] == f"Bearer {INTERNAL_KEY}"
    r = await classic.get("/v1/models", headers={"Authorization": "Bearer client-key"})
    assert echo.app[ECHO_REQUESTS][-1]["headers"]["Authorization"] == f"Bearer {INTERNAL_KEY}"
    r = await classic.get("/models?reload=1")
    assert echo.app[ECHO_REQUESTS][-1]["query"] == {"reload": "1"}
    assert_security_headers(r, csp=False)
    assert "Content-Security-Policy" not in r.headers
    assert "Set-Cookie" not in r.headers and "Access-Control-Allow-Origin" not in r.headers


async def test_classic_requires_local_trust_or_cookie(classic, client, backend, echo):
    assert (await classic.get("/", headers=remote())).status == 401
    assert (await classic.get("/", headers={"Host": "localhost.evil.com"})).status == 401
    token, _ = await paired(client)
    assert (await classic.get("/", headers=bearer(token))).status == 401  # Bearer isn't enough here
    assert (await classic.get("/", headers=cookie(token))).status == 200
    backend._settings["requireLoginOnPC"] = True
    assert (await classic.get("/")).status == 401
    assert (await classic.get("/", headers={"Cookie": f"{COOKIE_NAME}={token}"})).status == 200


async def test_classic_csrf(classic, echo):
    assert (await classic.post("/models/load", json={"model": "x"})).status == 403
    assert (await classic.post("/models/load", json={"model": "x"},
                               headers={"Origin": "https://evil.example"})).status == 403
    r = await classic.post("/models/load", json={"model": "x"}, headers={"Origin": origin(classic)})
    assert r.status == 200
    seen = echo.app[ECHO_REQUESTS][-1]
    assert seen["method"] == "POST" and seen["path"] == "/models/load" and seen["json"] == {"model": "x"}


async def test_classic_upstream_down(classic, backend):
    backend.upstream_value = None
    r = await classic.get("/")
    assert r.status == 503


async def test_classic_refuses_requests_other_sites_start(classic, echo):
    """In router mode GET /props?model=X (also /slots, /metrics) loads model X,
    so an <img> on any web page could swap the user's model."""
    target = "/props?model=unsloth/Qwen3.6-35B-A3B-GGUF:Q4_K_M&autoload=true"
    for headers in (CROSS_SITE_IMG,
                    {**CROSS_SITE_IMG, "Sec-Fetch-Site": "same-site"},  # e.g. a page on 127.0.0.1:8484
                    {**CROSS_SITE_LINK, "Sec-Fetch-Dest": "iframe"},
                    CROSS_SITE_LINK):  # a link straight to a router URL
        r = await classic.get(target, headers=headers)
        assert r.status == 403, headers
    assert (await classic.get("/?model=x", headers=CROSS_SITE_LINK)).status == 403
    assert echo.app[ECHO_REQUESTS] == []  # nothing reached llama-server
    # A link from elsewhere to the UI, the UI's own requests, typed addresses and programs work.
    assert (await classic.get("/", headers=CROSS_SITE_LINK)).status == 200
    same_origin = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}
    assert (await classic.get(target, headers=same_origin)).status == 200
    assert (await classic.get(target, headers={"Sec-Fetch-Site": "none"})).status == 200
    assert (await classic.get(target)).status == 200


async def _stream_first_chunk(resp: aiohttp.ClientResponse) -> None:
    assert resp.status == 200, await resp.text()
    assert b'"Hel"' in await asyncio.wait_for(resp.content.readany(), 3)


async def _rest_after_cutoff(resp: aiohttp.ClientResponse, echo) -> bytes:
    """What the client still gets after losing access; then lets llama-server go on."""
    rest = b""
    with contextlib.suppress(aiohttp.ClientError):
        rest = await asyncio.wait_for(resp.content.read(), 3)
    echo.app[ECHO_GATE].set()
    # The proxy hung up on llama-server, which is how it stops generating.
    await asyncio.wait_for(echo.app[ECHO_CLIENT_GONE].wait(), 3)
    return rest


async def test_v1_stream_ends_when_the_device_is_removed(client, echo, monkeypatch):
    monkeypatch.setattr(proxy_mod, "AUTH_RECHECK_SECONDS", 0.05)
    token, dev = await paired(client)
    r = await client.post("/v1/chat/completions", json={"stream": True}, headers=bearer(token))
    await _stream_first_chunk(r)
    await get_auth(client.server.app).devices.revoke(dev["id"])
    rest = await _rest_after_cutoff(r, echo)
    assert b'"lo"' not in rest and b"[DONE]" not in rest


async def test_v1_stream_ends_when_login_becomes_required_on_the_pc(client, backend, echo, monkeypatch):
    monkeypatch.setattr(proxy_mod, "AUTH_RECHECK_SECONDS", 0.05)
    r = await client.post("/v1/chat/completions", json={"stream": True})  # a program on the PC
    await _stream_first_chunk(r)
    backend._settings["requireLoginOnPC"] = True
    rest = await _rest_after_cutoff(r, echo)
    assert b'"lo"' not in rest


async def test_classic_stream_ends_when_the_device_is_removed(classic, client, echo, monkeypatch):
    monkeypatch.setattr(proxy_mod, "AUTH_RECHECK_SECONDS", 0.05)
    token, dev = await paired(client)
    r = await classic.post("/v1/chat/completions", json={"stream": True},
                           headers={"Cookie": f"{COOKIE_NAME}={token}", "Origin": origin(classic)})
    await _stream_first_chunk(r)
    await get_auth(client.server.app).devices.revoke(dev["id"])
    rest = await _rest_after_cutoff(r, echo)
    assert b'"lo"' not in rest


async def test_v1_stream_still_completes_normally(client, echo, monkeypatch):
    monkeypatch.setattr(proxy_mod, "AUTH_RECHECK_SECONDS", 0.05)
    token, _ = await paired(client)
    r = await client.post("/v1/chat/completions", json={"stream": True}, headers=bearer(token))
    await _stream_first_chunk(r)
    await asyncio.sleep(0.2)  # several quiet re-checks while llama-server "thinks"
    echo.app[ECHO_GATE].set()
    rest = await asyncio.wait_for(r.read(), 3)
    assert b'"lo"' in rest and b"[DONE]" in rest
    assert not echo.app[ECHO_CLIENT_GONE].is_set()


# ---------------------------------------------------------------------------
# DeviceStore, rate limiter and memory bounds
# ---------------------------------------------------------------------------


async def test_device_store_persists_and_reloads(tmp_path, clock):
    path = tmp_path / "devices.json"
    store = DeviceStore(path, clock=clock)
    token, dev = await store.add("Phone", "app", "100.64.0.1")
    assert token not in path.read_text()
    again = DeviceStore(path, clock=clock)
    assert again.find_by_token(token) == dev["id"]
    assert again.find_by_token(token + "x") is None
    assert again.find_by_token(None) is None and again.find_by_token("") is None
    assert again.find_by_token("a" * 10_000) is None
    assert await again.revoke(dev["id"]) and not await again.revoke(dev["id"])
    assert DeviceStore(path, clock=clock).find_by_token(token) is None


async def test_device_store_broken_file_fails_closed(tmp_path, clock):
    path = tmp_path / "devices.json"
    path.write_text("{not json", encoding="utf-8")
    store = DeviceStore(path, clock=clock)
    assert len(store) == 0
    assert list(tmp_path.glob("devices.json.broken-*"))
    good = {"id": "0123456789abcdef", "name": "Ok", "kind": "app", "tokenHash": "a" * 64}
    path.write_text(json.dumps({"version": 1, "devices": [
        good, {"id": "../../x", "tokenHash": "b" * 64}, {"id": "abcdef0123456789", "tokenHash": "short"},
        "junk", {**good, "id": "fedcba9876543210"},  # duplicate hash ignored
    ]}), encoding="utf-8")
    store = DeviceStore(path, clock=clock)
    assert [d["id"] for d in store.list()] == ["0123456789abcdef"]


async def test_device_store_save_failure_rolls_back(tmp_path, clock, monkeypatch):
    store = DeviceStore(tmp_path / "devices.json", clock=clock)

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(auth_mod, "write_json_atomic", boom)
    with pytest.raises(UserError) as info:
        await store.add("Phone", "app", "1.2.3.4")
    assert info.value.status == 500 and len(store) == 0


def lock_file(monkeypatch, path, failures: float = float("inf")) -> list[int]:
    """Make reading ``path`` fail with PermissionError (as when a virus scanner or
    OneDrive has it open) the first ``failures`` times. Returns the read count."""
    reads = [0]
    real = type(path).read_text

    def read_text(self, *a, **k):
        if self == path:
            reads[0] += 1
            if reads[0] <= failures:
                raise PermissionError(13, "The process cannot access the file because it is being used "
                                          "by another process", str(path))
        return real(self, *a, **k)

    monkeypatch.setattr(type(path), "read_text", read_text)
    return reads


def new_store_with_sleeps(monkeypatch, path, clock) -> tuple[DeviceStore, list[float]]:
    sleeps: list[float] = []
    with monkeypatch.context() as m:
        m.setattr(auth_mod.time, "sleep", sleeps.append)
        store = DeviceStore(path, clock=clock)
    return store, sleeps


async def test_device_store_retries_a_file_that_is_briefly_locked(tmp_path, clock, monkeypatch):
    path = tmp_path / "devices.json"
    token, dev = await DeviceStore(path, clock=clock).add("Phone", "app", "100.64.0.1")
    reads = lock_file(monkeypatch, path, failures=2)
    store, sleeps = new_store_with_sleeps(monkeypatch, path, clock)
    assert reads[0] == 3 and sleeps == [0.05, 0.1]  # short, growing waits
    assert not store.read_only and store.find_by_token(token) == dev["id"]
    assert not list(tmp_path.glob("devices.json.broken-*"))
    _, other = await store.add("Tablet", "app", "100.64.0.2")  # and it saves normally
    assert {d["id"] for d in json.loads(path.read_bytes())["devices"]} == {dev["id"], other["id"]}


async def test_device_store_that_cant_read_its_file_never_writes_over_it(tmp_path, clock, monkeypatch, caplog):
    path = tmp_path / "devices.json"
    token, dev = await DeviceStore(path, clock=clock).add("Phone", "app", "100.64.0.1")
    before, mtime = path.read_bytes(), path.stat().st_mtime_ns
    reads = lock_file(monkeypatch, path)
    writes = []
    monkeypatch.setattr(auth_mod, "write_json_atomic", lambda *a: writes.append(a))
    with caplog.at_level(logging.WARNING, logger="oracle.gateway.auth"):
        store, sleeps = new_store_with_sleeps(monkeypatch, path, clock)
    assert reads[0] == DeviceStore.READ_ATTEMPTS == 5 and sleeps == [0.05, 0.1, 0.2, 0.4]
    assert store.read_only and len(store) == 0 and store.find_by_token(token) is None  # fails closed
    assert "could not be opened" in caplog.text and "left as it is" in caplog.text
    # Changes are refused with a clear message, and nothing is written.
    with pytest.raises(UserError) as info:
        await store.add("Tablet", "app", "100.64.0.2")
    assert info.value.status == 503 and info.value.message == auth_mod.MSG_DEVICES_READ_ONLY
    assert "Restart Oracle" in info.value.message
    assert len(store) == 0
    # Every device looks unknown while the list can't be read: renaming or removing one says why
    # (503), not "That device isn't paired any more" (404).
    for change in (lambda: store.revoke(dev["id"]), lambda: store.rename(dev["id"], "x")):
        with pytest.raises(UserError) as info:
            await change()
        assert info.value.status == 503 and info.value.message == auth_mod.MSG_DEVICES_READ_ONLY
    store._dirty = True
    await store.flush()
    with pytest.raises(UserError):
        await store._save()
    assert writes == []
    # The file is exactly as it was, and nothing was set aside.
    assert path.read_bytes() == before and path.stat().st_mtime_ns == mtime
    assert sorted(p.name for p in tmp_path.iterdir()) == ["devices.json"]
    # Once it can be read again (next start), every device is still paired.
    monkeypatch.undo()
    assert DeviceStore(path, clock=clock).find_by_token(token) == dev["id"]


@pytest.mark.parametrize("content", [b"{not json", b"\xff\xfe\x00garbage", b"[]", b'{"devices": {}}',
                                     b"[" * 100_000])
async def test_device_store_damaged_file_is_set_aside(tmp_path, clock, content):
    path = tmp_path / "devices.json"
    path.write_bytes(content)
    store = DeviceStore(path, clock=clock)
    assert not store.read_only and len(store) == 0
    assert [p.read_bytes() for p in tmp_path.glob("devices.json.broken-*")] == [content]
    await store.add("Phone", "app", "100.64.0.1")  # pairing works again at once
    assert len(json.loads(path.read_bytes())["devices"]) == 1


async def test_pairing_is_refused_clearly_while_the_device_list_cant_be_read(make_client, devices_path,
                                                                            monkeypatch):
    devices_path.parent.mkdir(parents=True)
    devices_path.write_text(json.dumps({"version": 1, "devices": [
        {"id": "0123456789abcdef", "name": "Phone", "kind": "app", "tokenHash": hashlib.sha256(b"tok").hexdigest()},
    ]}), encoding="utf-8")
    before = devices_path.read_bytes()
    lock_file(monkeypatch, devices_path)
    monkeypatch.setattr(DeviceStore, "READ_RETRY_SECONDS", 0.0)
    client = await make_client()
    auth = get_auth(client.server.app)
    assert auth.devices.read_only
    # The PC itself still works; the paired phone can't sign in for now.
    assert (await client.get("/api/status")).status == 200
    assert (await client.get("/api/status", headers=bearer("tok"))).status == 401
    # Making a code says why it can't work.
    r = await client.post("/api/devices/pair-code", json={}, headers=local(client))
    assert r.status == 503 and (await r.json())["error"] == auth_mod.MSG_DEVICES_READ_ONLY
    assert len(auth.codes) == 0
    # A code shown earlier isn't used up by a pairing that can't be saved.
    auth.codes._codes.append(auth_mod._Code("ABCDEFGH", auth.clock() + 600))
    r = await pair(client, "ABCD-EFGH")
    assert r.status == 503 and (await r.json())["error"] == auth_mod.MSG_DEVICES_READ_ONLY
    assert auth.codes._codes[0].uses == 0
    # The PC's list of devices says it can't be read (not an empty list), and renaming or removing
    # a device says why it can't be done (not "isn't paired any more").
    r = await client.get("/api/devices", headers=local(client))
    assert r.status == 503 and (await r.json())["error"] == auth_mod.MSG_DEVICES_UNREADABLE
    assert "Restart Oracle" in auth_mod.MSG_DEVICES_UNREADABLE
    r = await client.patch("/api/devices?id=0123456789abcdef", json={"name": "x"}, headers=local(client))
    assert r.status == 503 and (await r.json())["error"] == auth_mod.MSG_DEVICES_READ_ONLY
    r = await client.delete("/api/devices?id=0123456789abcdef", headers=local(client, **{"Content-Type": "application/json"}))
    assert r.status == 503 and (await r.json())["error"] == auth_mod.MSG_DEVICES_READ_ONLY
    assert devices_path.read_bytes() == before


async def test_last_seen_is_throttled(tmp_path, clock, monkeypatch):
    store = DeviceStore(tmp_path / "devices.json", clock=clock)
    _, dev = await store.add("Phone", "app", "100.64.0.1")
    writes = []
    real = auth_mod.write_json_atomic
    monkeypatch.setattr(auth_mod, "write_json_atomic", lambda p, v: (writes.append(v), real(p, v)))
    due = 0
    for _ in range(3000):  # 3000 requests over 50 minutes
        clock.advance(1)
        if store.touch(dev["id"], "100.64.0.1"):
            due += 1
            await store.flush()
    assert 5 <= len(writes) <= 11 and due == len(writes)
    assert len(store._touched) == 1
    assert store.public(dev["id"])["lastSeen"]
    assert not store.touch("0000000000000000", "1.1.1.1")


async def test_gateway_touch_flushes_in_background(client, clock, devices_path, monkeypatch):
    token, dev = await paired(client)
    clock.advance(auth_mod.SAVE_INTERVAL_SECONDS + 1)
    assert (await client.get("/api/status", headers=bearer(token, **{"X-Forwarded-For": "100.64.5.5"}))).status == 200
    for _ in range(50):
        stored = json.loads(devices_path.read_text())["devices"][0]
        if stored["lastIp"] == "100.64.5.5":
            break
        await asyncio.sleep(0.02)
    assert stored["lastIp"] == "100.64.5.5"


def test_rate_limiter_window_and_bounds(clock):
    rl = RateLimiter(3, 60, clock, max_keys=100)
    for _ in range(3):
        assert rl.retry_after("a") == 0
        rl.hit("a")
    assert rl.retry_after("a") == pytest.approx(60)
    clock.advance(30)
    assert rl.retry_after("a") == pytest.approx(30)
    clock.advance(31)
    assert rl.retry_after("a") == 0
    for i in range(10_000):
        rl.hit(f"ip-{i}")
    assert len(rl) <= 100
    assert all(len(dq) <= 3 for dq in rl._hits.values())
    with pytest.raises(ValueError):
        RateLimiter(0, 1, clock)


async def test_failed_pairing_memory_is_bounded(clock, tmp_path):
    auth = Auth(tmp_path / "d.json", clock=clock)
    for i in range(5000):
        with pytest.raises(UserError):
            await auth.pair("ZZZZ-ZZZZ", "x", "app", f"10.{i // 65536}.{(i // 256) % 256}.{i % 256}")
        if i % 100 == 99:
            clock.advance(601)
    assert len(auth.ip_failures) <= auth_mod.RATE_LIMIT_MAX_KEYS
    assert len(auth.all_failures) <= 1


# ---------------------------------------------------------------------------
# Gateway listeners
# ---------------------------------------------------------------------------


async def test_gateway_start_stop_and_pair_code(backend, web_dir, tmp_path, echo):
    gw = Gateway(backend, port=0, classic_port=0, devices_path=tmp_path / "devices.json", web_dir=web_dir,
                 version="1.0.0")
    await gw.start()
    try:
        assert gw.local_url() == f"http://127.0.0.1:{gw.port}/" and gw.port != 0
        async with aiohttp.ClientSession() as s:
            async with s.get(gw.local_url() + "api/ping") as r:
                assert await r.json() == {"app": "oracle", "version": "1.0.0"}
            async with s.get(gw.local_url() + "api/status") as r:
                assert r.status == 200  # local trust on the real listener
            assert gw.classic_running
            async with s.get(gw.classic_url()) as r:
                assert r.status == 200 and "Llama Chat" in await r.text()
        code = gw.new_pair_code(["https://pc.tail1234.ts.net"])
        assert code["url"] == f"https://pc.tail1234.ts.net/#pair={code['code']}"
        assert gw.new_pair_code([])["serverUrl"] == f"http://127.0.0.1:{gw.port}"
        await gw.start()  # idempotent
    finally:
        await gw.stop()
        await gw.stop()
    with pytest.raises(aiohttp.ClientConnectionError):
        async with aiohttp.ClientSession() as s, s.get(gw.local_url() + "api/ping"):
            pass


async def test_gateway_port_taken(backend, web_dir, tmp_path):
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen()
    try:
        gw = Gateway(backend, port=blocker.getsockname()[1], classic_port=0, devices_path=tmp_path / "d.json",
                     web_dir=web_dir, version="1.0.0")
        with pytest.raises(OSError):
            await gw.start()
        gw2 = Gateway(backend, port=0, classic_port=blocker.getsockname()[1], devices_path=tmp_path / "d.json",
                      web_dir=web_dir, version="1.0.0")
        await gw2.start()  # only the classic UI is unavailable
        assert not gw2.classic_running
        await gw2.stop()
    finally:
        blocker.close()


async def test_gateway_extra_hosts(backend, web_dir, tmp_path):
    gw = Gateway(backend, port=0, classic_port=0, devices_path=tmp_path / "d.json", web_dir=web_dir,
                 version="1.0.0")
    with pytest.raises(ValueError):
        await gw.set_extra_hosts(["example.com"])
    await gw.start()
    try:
        async def ping() -> int:
            async with aiohttp.ClientSession() as s, s.get(gw.local_url() + "api/ping") as r:
                return r.status

        await gw.set_extra_hosts(["0.0.0.0"])
        await gw.set_extra_hosts(["0.0.0.0", "0.0.0.0", "127.0.0.1"])  # idempotent
        assert list(gw._extra_sites) == ["0.0.0.0"]
        assert await ping() == 200
        await gw.set_extra_hosts([])
        assert gw._extra_sites == {} and gw._loopback_site is not None
        assert await ping() == 200
    finally:
        await gw.stop()


async def test_gateway_extra_hosts_before_start(backend, web_dir, tmp_path):
    gw = Gateway(backend, port=0, classic_port=0, devices_path=tmp_path / "d.json", web_dir=web_dir,
                 version="1.0.0")
    await gw.set_extra_hosts(["0.0.0.0"])
    await gw.start()
    try:
        assert "0.0.0.0" in gw._extra_sites
    finally:
        await gw.stop()


async def test_ipv6_loopback_listener_is_trusted(backend, web_dir, devices_path, clock):
    app = create_app(backend, port=8484, devices_path=devices_path, web_dir=web_dir, version="1.0.0", clock=clock)
    server = TestServer(app, host="::1")
    try:
        await server.start_server()
    except OSError:
        pytest.skip("IPv6 loopback not available")
    try:
        async with aiohttp.ClientSession() as s:
            url = f"http://[::1]:{server.port}/api/status"
            async with s.get(url) as r:
                assert r.status == 200
            async with s.get(url, headers={"Host": f"localhost:{server.port}"}) as r:
                assert r.status == 200
            async with s.get(url, headers={"X-Forwarded-For": "100.64.0.1"}) as r:
                assert r.status == 401
            async with s.get(url, headers={"Host": f"[::1]:{server.port + 1}"}) as r:
                assert r.status == 401
    finally:
        await server.close()


async def test_gateway_stops_promptly_with_open_streams(backend, web_dir, tmp_path, echo):
    gw = Gateway(backend, port=0, classic_port=0, devices_path=tmp_path / "d.json", web_dir=web_dir,
                 version="1.0.0")
    await gw.start()
    session = aiohttp.ClientSession()
    try:
        events = await session.get(gw.local_url() + "api/events")
        assert (await SSE(events).block()).startswith("event: status")
        stream = await session.post(gw.local_url() + "v1/chat/completions", json={"stream": True},
                                    headers={"Origin": gw.local_url().rstrip("/")})
        assert b"Hel" in await asyncio.wait_for(stream.content.readany(), 3)
        loop = asyncio.get_running_loop()
        started = loop.time()
        await asyncio.wait_for(gw.stop(), 10)
        assert loop.time() - started < 3
        assert not backend.subscriptions
    finally:
        await session.close()


async def test_gateway_stop_saves_last_seen(backend, web_dir, tmp_path):
    path = tmp_path / "d.json"
    gw = Gateway(backend, port=0, classic_port=0, devices_path=path, web_dir=web_dir, version="1.0.0")
    token, dev = await gw.auth.devices.add("Phone", "app", "100.64.0.1")
    await gw.start()
    try:
        async with aiohttp.ClientSession() as s, s.get(gw.local_url() + "api/status", headers=bearer(
                token, **{"Host": TS_HOST, "X-Forwarded-For": "100.64.0.42"})) as r:
            assert r.status == 200
    finally:
        await gw.stop()
    assert json.loads(path.read_text())["devices"][0]["lastIp"] == "100.64.0.42"


def test_safe_segments_windows_names():
    for bad in ("/COM¹.txt", "/assets/lpt1", "/nul.js", "/aux", "/conin$"):
        assert server_mod.safe_segments(bad) is None, bad
    assert server_mod.safe_segments("/assets/console.js") == ["assets", "console.js"]


async def test_gateway_extra_host_bind_failure_raises_oserror(backend, web_dir, tmp_path):
    gw = Gateway(backend, port=0, classic_port=0, devices_path=tmp_path / "d.json", web_dir=web_dir,
                 version="1.0.0")
    await gw.start()
    try:
        with pytest.raises(OSError):
            await gw.set_extra_hosts(["192.0.2.1"])  # TEST-NET address: not on this machine
        await gw.set_extra_hosts([])
        async with aiohttp.ClientSession() as s, s.get(gw.local_url() + "api/ping") as r:
            assert r.status == 200
    finally:
        await gw.stop()
