"""Oracle 3.0: one set of chats on every machine (oracle.sync, oracle.gateway.linked and
oracle.gateway.homegate, the "home" service of oracle.cluster). See docs/dev/SYNC.md."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Optional

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from oracle import cluster as c
from oracle import memory as memory_mod
from oracle import projects as projects_mod
from oracle import reminders as reminders_mod
from oracle import sync as sync_mod
from oracle.chats import ChatStore
from oracle.gateway import create_app, get_auth
from oracle.gateway import linked as linked_mod
from oracle.gateway import server as server_mod
from oracle.gateway.homegate import GATE_HOST, HomeGate, allowed
from oracle.schema import UserError
from tests.fakes import FakeBackend
from tests.test_cluster import TAG, Machine, fake_llama_server, http_get, pair, wait_for


# ---------------------------------------------------------------------------
# The chat list changes, and chats from another machine
# ---------------------------------------------------------------------------


def test_the_chat_list_version_changes_with_what_the_list_shows(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats")
    heard: list[int] = []
    store.on_change = lambda: heard.append(store.version)
    v0 = store.version
    chat = store.create("Trip")
    assert store.version > v0 and heard
    v1 = store.version
    store.update(chat["id"], starred=True)
    assert store.version > v1
    v2 = store.version
    store.update(chat["id"], starred=True)  # (nothing changed)
    assert store.version == v2
    store._set_generating(chat["id"], True)
    assert store.version > v2
    v3 = store.version
    store.delete(chat["id"])
    assert store.version > v3


def test_a_chat_from_another_machine_is_kept_once_under_its_own_id(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats")
    raw = {"id": "aaaabbbbccccdddd", "title": "From the PC", "projectId": "0123456789abcdef",
           "queue": [{"id": "q1", "content": "later"}], "secret": "kept out",
           "messages": [{"id": "m1", "role": "user", "content": "Hello", "createdAt": "2026-12-20T10:00:00Z"},
                        {"id": "m2", "role": "assistant", "content": "Hi", "pending": True,
                         "createdAt": "2026-12-20T10:00:01Z"}]}
    chat, new = store.import_chat(raw, origin="machine1:aaaabbbbccccdddd")
    assert new and chat["id"] == raw["id"] and chat["title"] == "From the PC"
    assert "projectId" not in chat and "queue" not in chat and "secret" not in chat
    assert not chat["messages"][1].get("pending") and chat["messages"][1].get("error")  # (interrupted there)
    again, new2 = store.import_chat(raw, origin="machine1:aaaabbbbccccdddd")
    assert not new2 and again["id"] == chat["id"]
    assert len(store.list()) == 1
    # It survives a restart, and so does knowing where it came from.
    store2 = ChatStore(tmp_path / "chats")
    assert store2.import_chat(raw, origin="machine1:aaaabbbbccccdddd")[0]["id"] == chat["id"]
    # An id that is taken here, was deleted here or isn't one: a new id, and nothing here is replaced.
    other, new3 = store.import_chat({**raw, "title": "Other"}, origin="machine2:aaaabbbbccccdddd")
    assert new3 and other["id"] != raw["id"] and store.get(raw["id"])["title"] == "From the PC"
    store.delete(other["id"])
    for bad in (other["id"], "../../aaaabbbbcccc", "", None, 5):
        made, _ = store.import_chat({**raw, "id": bad}, origin=f"machine3:{len(store.list()):08x}")
        assert made["id"] != bad and len(made["id"]) == 16
    with pytest.raises(UserError):
        store.import_chat(raw, origin="no colon")
    with pytest.raises(UserError):
        store.import_chat("not a chat", origin="machine1:eeeeffff00001111")


def test_a_thread_at_work_over_there_arrives_stopped(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats")
    raw = {"title": "Research", "kind": "thread", "messages": [],
           "thread": {"title": "Research", "task": "Find things", "state": "working", "checklist": []}}
    chat, _ = store.import_chat(raw, origin="m:aaaabbbbccccdddd", project_id="0123456789abcdef")
    assert chat["projectId"] == "0123456789abcdef"
    if chat.get("thread"):
        assert chat["thread"]["state"] == "stopped"


# ---------------------------------------------------------------------------
# What is passed on, and how the status is put together
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "path", "expected"), [
    ("GET", "/api/chats", True), ("POST", "/api/chats/abc/send", True), ("GET", "/api/projects/x/files/y/text", True),
    ("GET", "/api/memory", True), ("GET", "/api/models", True), ("POST", "/api/models/select", True),
    ("GET", "/api/artifacts/a/versions/1/view", True), ("GET", "/api/reminders", True),
    ("POST", "/api/models/download", False), ("POST", "/api/models/rescan", False), ("GET", "/api/settings", False),
    ("GET", "/api/status", False), ("GET", "/api/events", False), ("GET", "/api/machines", False),
    ("POST", "/api/devices/pair-code", False), ("GET", "/api/chatsx", False), ("POST", "/api/dictation", False),
])
def test_what_the_home_answers(method: str, path: str, expected: bool) -> None:
    assert linked_mod.shared(method, path) is expected


@pytest.mark.parametrize(("path", "ok"), [
    ("/api/chats", True), ("/api/settings", True), ("/api/pair", False), ("/api/logout", False),
    ("/api/devices", False), ("/api/devices/pair-code", False), ("/v1/chat/completions", False), ("/", False),
    ("/api/chats/../devices", False),
])
def test_what_passes_the_gate(path: str, ok: bool) -> None:
    assert allowed("GET", path) is ok


def test_the_home_status_replaces_only_what_is_about_the_chats() -> None:
    local = {"app": {"version": "3.0.0"}, "engine": {"state": "ready"}, "model": {"id": "small"},
             "threads": {"version": 1}, "features": ["tools", "screen", "projects", "voice", "monitor"],
             "firstRun": True, "chats": {"version": 3}, "appUpdate": {"state": "idle"}}
    home = {"app": {"version": "3.0.0", "os": "darwin"}, "model": {"id": "big"}, "threads": {"version": 9},
            "features": ["tools", "screen", "projects", "folders", "talk"], "chats": {"version": 70},
            "appUpdate": {"state": "downloading"}}
    out = sync_mod.merge_status(local, home, {"state": "linked"})
    assert out["model"] == {"id": "big"} and out["threads"] == {"version": 9} and out["chats"] == {"version": 70}
    # What the chats can do is the home's; voice typing and the monitor are this machine's; screen
    # control isn't offered (it would act on the home).
    assert out["features"] == ["tools", "projects", "folders", "voice", "monitor"]
    assert out["app"] == local["app"] and out["engine"] == local["engine"] and out["appUpdate"] == local["appUpdate"]
    assert out["firstRun"] is False and out["sync"] == {"state": "linked", "chain": []}
    alone = sync_mod.merge_status(local, None, {"state": "offline"})
    assert alone["model"] == {"id": "small"} and alone["sync"]["state"] == "offline" and alone["firstRun"] is True


# ---------------------------------------------------------------------------
# Two gateways: this machine's, passing requests on to the home's through its gate
# ---------------------------------------------------------------------------


def web_dir(root: Path) -> Path:
    d = root / "web"
    (d / "assets").mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text("<!doctype html><title>Oracle</title>", encoding="utf-8")
    return d


class Pair:
    """The home's gateway with its gate, and this machine's gateway showing the home's chats."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.home = FakeBackend()
        self.here = FakeBackend()
        self.home_app = create_app(self.home, port=0, devices_path=tmp_path / "home" / "devices.json",
                                   web_dir=web_dir(tmp_path / "home"), version="3.0.0")
        self.home_server = TestServer(self.home_app, host="127.0.0.1")
        self.sharing = True
        self.gate = HomeGate(lambda: self.home_server.port or 0, sharing=lambda: self.sharing)
        self.token = ""
        self.device = ""
        self.link: Optional[sync_mod.HomeLink] = None
        self.client: Optional[TestClient] = None

    async def start(self) -> TestClient:
        await self.home_server.start_server()
        await self.gate.start()
        self.token, dev = await get_auth(self.home_app).devices.add("Gaming PC (Oracle)", "app", "linked machine")
        self.device = dev["id"]
        self.link = sync_mod.HomeLink(id="mac", name="Mac mini", url=f"http://127.0.0.1:{self.gate.port}",
                                      token=self.token)
        self.here.home_link = lambda: self.link  # type: ignore[attr-defined]
        here_app = create_app(self.here, port=8484, devices_path=self.tmp / "here" / "devices.json",
                              web_dir=web_dir(self.tmp / "here"), version="3.0.0")
        self.client = TestClient(TestServer(here_app, host="127.0.0.1"), cookie_jar=aiohttp.DummyCookieJar())
        await self.client.start_server()
        return self.client

    def local(self, **extra: str) -> dict[str, str]:
        assert self.client is not None
        return {"Origin": f"http://127.0.0.1:{self.client.port}", **extra}

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()
        await self.gate.stop()
        await self.home_server.close()
        await self.home.shutdown()
        await self.here.shutdown()


@pytest.fixture
async def two(tmp_path: Path):
    p = Pair(tmp_path)
    yield p
    await p.close()


async def test_this_machine_shows_and_changes_the_homes_chats(two: Pair) -> None:
    client = await two.start()
    mine = await two.here.create_chat("Only on this machine")
    theirs = await two.home.create_chat("On the Mac mini")
    r = await client.get("/api/chats", headers=two.local())
    assert r.status == 200, await r.text()
    ids = {x["id"] for x in await r.json()}
    assert theirs["id"] in ids and mine["id"] not in ids
    # A new chat made here is made on the home.
    r = await client.post("/api/chats", json={"title": "Made on the PC"}, headers=two.local())
    assert r.status in (200, 201), await r.text()
    made = await r.json()
    assert made["id"] in two.home._chats and made["id"] not in two.here._chats
    # The home counts it as the paired device it made for this machine, never as itself.
    created = [kw for name, kw in two.home.call_kwargs if name == "create_chat"]
    assert created and created[-1]["from_pc"] is False and created[-1]["by"] == two.device
    # Settings and status stay this machine's own.
    before = len(two.home.calls)
    r = await client.get("/api/settings", headers=two.local())
    assert r.status == 200
    r = await client.get("/api/status", headers=two.local())
    assert r.status == 200
    assert len(two.home.calls) == before


async def test_the_homes_models_are_shown_as_the_homes_and_this_machines_as_its_own(two: Pair) -> None:
    # Oracle 3.1.1: over there the Mac mini's models are its own and this machine's another
    # machine's; here it is the other way round.
    me = "badc0de0123456789abcdef012345678"
    two.home._models = [
        {"id": "gemma", "name": "Gemma", "source": "folder"},
        {"id": "qwen@badc0de01234", "name": "Qwen · Gaming PC", "source": "machine",
         "machine": {"id": "badc0de01234", "name": "Gaming PC"}},
        {"id": "phi@0123456789ab", "name": "Phi · MacBook Air", "source": "machine",
         "machine": {"id": "0123456789ab", "name": "MacBook Air"}},
    ]
    client = await two.start()
    assert two.link is not None
    two.link = sync_mod.HomeLink(id=two.link.id + "0" * 29, name="Mac mini", url=two.link.url,
                                 token=two.link.token, me=me)
    r = await client.get("/api/models", headers=two.local())
    assert r.status == 200, await r.text()
    where = {m["id"]: m["where"] for m in (await r.json())["models"]}
    assert where == {"gemma": {"id": "mac000000000", "name": "Mac mini"}, "qwen@badc0de01234": None,
                     "phi@0123456789ab": {"id": "0123456789ab", "name": "MacBook Air"}}


async def test_while_the_home_cant_be_shown_this_machine_shows_its_own(two: Pair) -> None:
    client = await two.start()
    mine = await two.here.create_chat("Only on this machine")
    two.link = None
    r = await client.get("/api/chats", headers=two.local())
    assert {x["id"] for x in await r.json()} == {mine["id"]}


async def test_a_home_that_stops_answering_says_so_and_is_looked_at_again(two: Pair) -> None:
    client = await two.start()
    downs: list[int] = []
    two.here.home_down = lambda: downs.append(1)  # type: ignore[attr-defined]
    await two.gate.stop()
    r = await client.get("/api/chats", headers=two.local())
    assert r.status == 503 and "Mac mini can't be reached" in (await r.json())["error"]
    assert downs == [1]


async def test_readers_that_left_dont_fill_the_gate(two: Pair, monkeypatch) -> None:
    """Another machine that gave up on the live status is noticed, also while that status keeps coming
    without a change: otherwise its connections stay until no request passes the gate any more."""
    monkeypatch.setattr(server_mod, "SSE_PING_SECONDS", 0.2)
    await two.start()
    assert two.link is not None

    async def again() -> None:
        while True:
            for sub in list(two.home.subscriptions):
                sub.push(two.home.status())
            await asyncio.sleep(0.02)

    noise = asyncio.ensure_future(again())
    try:
        async with aiohttp.ClientSession() as session:
            for _ in range(5):
                resp = await session.get(f"{two.link.url}/api/events", headers=two.link.headers())
                assert resp.status == 200 and await resp.content.readline()
                resp.close()
        for _ in range(100):
            if not two.home.subscriptions:
                break
            await asyncio.sleep(0.05)
        assert not two.home.subscriptions
    finally:
        noise.cancel()


async def test_requests_that_go_round_in_a_circle_end(two: Pair) -> None:
    client = await two.start()
    r = await client.get("/api/chats", headers=two.local(**{linked_mod.HOPS_HEADER: "3"}))
    assert r.status == 508


async def test_the_gate_never_makes_a_request_this_machines_own(two: Pair) -> None:
    await two.start()
    port = two.gate.port
    async with aiohttp.ClientSession() as s:
        # Without the token: a stranger.
        async with s.get(f"http://127.0.0.1:{port}/api/chats") as r:
            assert r.status == 401
        auth = {"Authorization": f"Bearer {two.token}"}
        async with s.get(f"http://127.0.0.1:{port}/api/chats", headers=auth) as r:
            assert r.status == 200
        # Things only the machine itself may do are refused, however the request looks.
        async with s.put(f"http://127.0.0.1:{port}/api/settings", json={"remoteMode": "tailscale"},
                         headers={**auth, "Host": f"127.0.0.1:{two.home_server.port}"}) as r:
            assert r.status == 403
        async with s.get(f"http://127.0.0.1:{port}/api/devices", headers=auth) as r:
            assert r.status == 403
        async with s.post(f"http://127.0.0.1:{port}/api/logout", headers=auth) as r:
            assert r.status == 403
        # Sharing switched off: nothing passes.
        two.sharing = False
        async with s.get(f"http://127.0.0.1:{port}/api/chats", headers=auth) as r:
            assert r.status == 403
    assert GATE_HOST.endswith(".invalid")


async def test_only_the_other_machines_oracle_may_send_a_chat_to_keep(two: Pair) -> None:
    await two.start()
    kept: list[tuple] = []

    async def import_chat(raw: Any, *, origin: Any, project_id: str = "", reminders: Any = ()) -> tuple[dict, bool]:
        kept.append((raw, origin, project_id))
        return {"id": "1234567890abcdef", "title": raw.get("title", ""), "messages": []}, True

    two.home.import_chat = import_chat  # type: ignore[attr-defined]
    two.home.is_machine_device = lambda d: d == two.device  # type: ignore[attr-defined]
    body = {"chat": {"title": "Offline chat", "messages": []}, "origin": "pc:aaaabbbbccccdddd"}
    async with aiohttp.ClientSession() as s:
        async with s.post(f"http://127.0.0.1:{two.gate.port}/api/chats/import", json=body,
                          headers={"Authorization": f"Bearer {two.token}"}) as r:
            assert r.status == 201, await r.text()
        other_token, _ = await get_auth(two.home_app).devices.add("Alex's iPhone", "app", "100.1.1.1")
        async with s.post(f"http://127.0.0.1:{two.gate.port}/api/chats/import", json=body,
                          headers={"Authorization": f"Bearer {other_token}"}) as r:
            assert r.status == 403
    assert len(kept) == 1 and kept[0][1] == "pc:aaaabbbbccccdddd"


async def test_only_the_other_machines_oracle_may_say_a_projects_id(two: Pair) -> None:
    await two.start()
    two.home.is_machine_device = lambda d: d == two.device  # type: ignore[attr-defined]
    phone, _ = await get_auth(two.home_app).devices.add("Alex's iPhone", "app", "100.1.1.1")
    made = []
    async with aiohttp.ClientSession() as s:
        for token, pid in ((two.token, "aaaabbbbccccdddd"), (phone, "1111222233334444")):
            async with s.post(f"http://127.0.0.1:{two.gate.port}/api/projects", json={"id": pid, "name": "Garden"},
                              headers={"Authorization": f"Bearer {token}"}) as r:
                assert r.status == 201, await r.text()
                made.append((await r.json())["id"])
    assert made[0] == "aaaabbbbccccdddd" and made[1] != "1111222233334444"


def test_a_project_keeps_its_id_only_when_it_is_free(tmp_path: Path) -> None:
    store = projects_mod.ProjectStore(tmp_path / "projects")
    first = store.create("Garden", project_id="aaaabbbbccccdddd")
    second = store.create("Other", project_id="aaaabbbbccccdddd")
    assert first["id"] == "aaaabbbbccccdddd" and second["id"] != first["id"]
    assert store.get(first["id"])["name"] == "Garden"
    for bad in ("../../aaaabbbbcc", "AAAABBBBCCCCDDDD", "abc"):
        assert store.create("Bad", project_id=bad)["id"] != bad


# ---------------------------------------------------------------------------
# The machine link: the home's token, sealed, and the "home" service of the tunnel
# ---------------------------------------------------------------------------


@pytest.fixture
async def machine(tmp_path: Path):
    made: list[Machine] = []

    async def make(name: str, **kw: Any) -> Machine:
        m = Machine(tmp_path, name, **kw)
        await m.cluster.start()
        made.append(m)
        return m

    yield make
    for m in made:
        await m.cluster.stop()


async def test_the_homes_chats_are_reached_through_the_sealed_tunnel(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    server, port, seen = await fake_llama_server()
    shared: dict[str, Optional[tuple[int, str]]] = {"value": None}
    asked: list[str] = []

    async def home(user: c.User) -> Optional[tuple[int, str]]:
        asked.append(user.name)
        return shared["value"]

    mac.cluster.engine.home = home
    try:
        await pair(pc, mac)
        link = next(iter(pc.cluster.links.values()))
        # A PC that only uses the Mac mini (doesn't show its chats) is never given a device there.
        shared["value"] = (port, "device-token-123")
        await link.poll()
        assert not asked and not link.shares_chats() and mac.cluster.user_chats == {pc.cluster.store.id: False}
        shared["value"] = None
        pc.settings["chatsHome"] = mac.cluster.store.id  # (Settings → Machines → Show the chats of)
        await link.poll()
        assert mac.cluster.user_chats == {pc.cluster.store.id: True}
        assert not link.shares_chats() and link.view(TAG)["chats"] is False and asked and set(asked) == {"Gaming PC"}
        got = await http_get(link.home_port, "/api/chats", "x")
        assert got == b"" and "doesn't share its chats" in link.home_error

        shared["value"] = (port, "device-token-123")
        await link.poll()
        assert link.shares_chats() and link.home_token == "device-token-123"
        got = await http_get(link.home_port, "/api/chats", link.home_token)
        assert got.endswith(b"GET /api/chats HTTP/1.1 | Bearer device-token-123")
        assert len(seen) == 1

        shared["value"] = None  # sharing switched off on the Mac
        await link.poll()
        assert not link.shares_chats() and link.home_token == ""
    finally:
        server.close()


async def test_the_home_token_is_sealed_apart_from_the_router_key() -> None:
    secret = b"s" * 32
    nonce, sealed = c.seal_router_key(secret, "tok-1", c.HOME_KEY_INFO)
    assert c.open_router_key(secret, nonce, sealed, c.HOME_KEY_INFO) == "tok-1"
    assert c.open_router_key(secret, nonce, sealed) != "tok-1"  # (a router key can't be read as a token)


async def test_a_stranger_cannot_reach_the_homes_chats(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")

    async def home(user: c.User) -> Optional[tuple[int, str]]:
        return (1, "t")

    mac.cluster.engine.home = home
    await pair(pc, mac)
    helper = next(iter(pc.cluster.store.helpers.values()))
    stranger = c.Helper(id=helper.id, name="Mac mini", address=helper.address, port=helper.port, secret=b"x" * 32)
    with pytest.raises(c.PeerError):
        await c.tunnel_open(stranger, pc.id, TAG, service="home")


def test_a_machine_keeps_its_chats_device_across_restarts(tmp_path: Path) -> None:
    store = c.Store(tmp_path / "machines.json")
    store.load()
    store.users["a" * 32] = c.User(id="a" * 32, name="Gaming PC", secret=b"k" * 32, home_token="tok", home_device="d1")
    store.save()
    again = c.Store(tmp_path / "machines.json")
    again.load()
    u = again.users["a" * 32]
    assert (u.home_token, u.home_device) == ("tok", "d1")


# ---------------------------------------------------------------------------
# Following the home, and moving this machine's own chats there
# ---------------------------------------------------------------------------


class FakeHelperLink:
    def __init__(self, port: int, token: str = "tok") -> None:
        self.helper = c.Helper(id="mac", name="Mac mini", address="127.0.0.1", port=1, secret=b"s" * 32)
        self.home_port = port
        self.home_token = token
        self.online = True
        self.info = {"name": "Mac mini"}
        self.pokes = 0

    def shares_chats(self) -> bool:
        return self.online and bool(self.home_token)

    def poke(self) -> None:
        self.pokes += 1


class FakeHome:
    """The home's API as far as following it and moving chats there go (kept in memory)."""

    def __init__(self) -> None:
        self.statuses: asyncio.Queue = asyncio.Queue()
        self.imported: list[dict] = []
        self.projects: dict[str, dict] = {}
        self.made_projects: list[dict] = []
        self.files: list[tuple[str, str]] = []
        self.fail_files = 0  # how many file uploads fail (500) before they work
        self.max_note = 6000
        self.memories: dict[str, dict[str, dict]] = {
            "/api/memory": {"n1": {"id": "n1", "name": "About Alex", "text": "Lives in Lisbon."}}}
        self.note_calls: list[tuple[str, str]] = []  # (method, path) of every change to a note
        self.tokens: list[str] = []
        app = web.Application(client_max_size=100 * 1024 * 1024)
        app.router.add_get("/api/events", self.events)
        app.router.add_post("/api/chats/import", self.import_chat)
        app.router.add_post("/api/projects", self.create_project)
        app.router.add_get("/api/projects/{id}", self.get_project)
        app.router.add_post("/api/projects/{id}/files", self.add_file)
        for prefix in ("/api", "/api/projects/{id}"):
            app.router.add_get(f"{prefix}/memory", self.memory)
            app.router.add_post(f"{prefix}/memory/notes", self.add_note)
            app.router.add_get(f"{prefix}/memory/notes/{{note}}", self.get_note)
            app.router.add_patch(f"{prefix}/memory/notes/{{note}}", self.patch_note)
        self.server = TestServer(app, host="127.0.0.1")

    async def events(self, request: web.Request) -> web.StreamResponse:
        self.tokens.append(request.headers.get("Authorization", ""))
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        while True:
            status = await self.statuses.get()
            if status is None:
                break
            await resp.write(b"event: status\ndata: " + json.dumps(status).encode() + b"\n\n")
        return resp

    async def import_chat(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.imported.append(body)
        return web.json_response({"id": "f" * 16}, status=201)

    async def create_project(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.made_projects.append(body)
        pid = f"{len(self.made_projects):016x}"
        self.projects[pid] = {"id": pid, "name": body["name"], "files": []}
        return web.json_response(self.projects[pid], status=201)

    async def get_project(self, request: web.Request) -> web.Response:
        project = self.projects.get(request.match_info["id"])
        if project is None:
            return web.json_response({"error": "That project is gone."}, status=404)
        return web.json_response(project)

    async def add_file(self, request: web.Request) -> web.Response:
        body = await request.json()
        if self.fail_files:
            self.fail_files -= 1
            return web.json_response({"error": "The disk is full."}, status=507)
        self.files.append((request.match_info["id"], body["name"]))
        self.projects[request.match_info["id"]]["files"].append({"id": "f1", "name": body["name"]})
        return web.json_response({"ok": True}, status=201)

    def _memory(self, request: web.Request) -> dict[str, dict]:
        path = request.path.split("/memory")[0] + "/memory"
        return self.memories.setdefault(path, {})

    async def memory(self, request: web.Request) -> web.Response:
        return web.json_response({"notes": [{"id": n["id"], "name": n["name"]} for n in self._memory(request).values()]})

    async def get_note(self, request: web.Request) -> web.Response:
        return web.json_response(self._memory(request)[request.match_info["note"]])

    async def add_note(self, request: web.Request) -> web.Response:
        body = await request.json()
        notes = self._memory(request)
        if any(n["name"].casefold() == body["name"].casefold() for n in notes.values()):
            return web.json_response({"error": "A note with that name already exists."}, status=409)
        nid = f"n{len(notes) + 1}x"
        notes[nid] = {"id": nid, "name": body["name"], "text": body["text"]}
        self.note_calls.append(("POST", request.path))
        return web.json_response(notes[nid], status=201)

    async def patch_note(self, request: web.Request) -> web.Response:
        body = await request.json()
        if len(body["text"]) > self.max_note:
            return web.json_response({"error": "That note is too long."}, status=413)
        note = self._memory(request)[request.match_info["note"]]
        note["text"] = body["text"]
        self.note_calls.append(("PATCH", request.path))
        return web.json_response(note)


@pytest.fixture
async def fake_home():
    home = FakeHome()
    await home.server.start_server()
    yield home
    await home.statuses.put(None)
    await home.server.close()


async def test_this_machine_follows_the_homes_status_and_shows_its_chats(fake_home: FakeHome) -> None:
    link = FakeHelperLink(fake_home.server.port)
    settings = {"chatsHome": "mac"}
    changes: list[int] = []
    sync = sync_mod.HomeSync(links=lambda: {"mac": link}, settings=lambda: settings,
                             changed=lambda: changes.append(1), machine_id=lambda: "pc")
    sync.start()
    try:
        assert sync.link() is None and sync.view()["state"] == "offline"
        await fake_home.statuses.put({"model": {"id": "big"}, "chats": {"version": 5}})
        await wait_for(lambda: sync.link() is not None)
        assert sync.view()["state"] == "linked" and sync.home_status["chats"] == {"version": 5}
        assert fake_home.tokens == ["Bearer tok"]
        # Switched back to this machine's own chats: at once.
        settings["chatsHome"] = ""
        await fake_home.statuses.put({"model": {"id": "big"}, "chats": {"version": 6}})
        await wait_for(lambda: sync.link() is None)
        assert sync.view() == {"state": "off"}
    finally:
        await sync.close()


def test_the_chain_of_homes_names_each_machine_once_and_finds_circles() -> None:
    # The Air shows the PC's chats, which shows the Mac mini's: the Air's chain is [pc, mac].
    mac = sync_mod.merge_status({"features": []}, None, {"state": "off"})
    pc = sync_mod.merge_status({"features": []}, mac, {"state": "linked", "home": "mac"})
    air = sync_mod.merge_status({"features": []}, pc, {"state": "linked", "home": "pc"})
    assert pc["sync"]["chain"] == ["mac"] and air["sync"]["chain"] == ["pc", "mac"]
    # A Mac mini set to show the Air's chats would find itself in the Air's chain: a circle.
    assert sync_mod._shows(air, "mac") and sync_mod._shows(air, "pc") and not sync_mod._shows(air, "phone")
    long = {"sync": {"chain": [f"m{i}" for i in range(20)]}}
    deep = sync_mod.merge_status({}, long, {"state": "linked", "home": "x"})
    assert len(deep["sync"]["chain"]) == sync_mod.MAX_CHAIN and deep["sync"]["chain"][0] == "x"


def test_a_home_with_an_older_oracle_says_so_instead_of_asking_for_a_switch_it_lacks() -> None:
    link = FakeHelperLink(1, token="")
    sync = sync_mod.HomeSync(links=lambda: {"mac": link}, settings=lambda: {"chatsHome": "mac"},
                             changed=lambda: None, machine_id=lambda: "pc")
    link.info = {"name": "Mac mini", "version": "2.9.4"}
    view = sync.view()
    assert view["state"] == "old" and "Oracle 2.9.4" in view["text"] and "Update Oracle on Mac mini" in view["text"]
    link.info = {"name": "Mac mini", "version": "3.0.0"}
    assert sync.view()["state"] == "refused"
    link.info = {"name": "Mac mini", "version": "a test build"}  # (unknown: the switch is the likely cause)
    assert sync.view()["state"] == "refused"


async def test_a_home_that_shows_this_machines_chats_is_not_followed(fake_home: FakeHome) -> None:
    link = FakeHelperLink(fake_home.server.port)
    sync = sync_mod.HomeSync(links=lambda: {"mac": link}, settings=lambda: {"chatsHome": "mac"},
                             changed=lambda: None, machine_id=lambda: "pc")
    sync.start()
    try:
        await fake_home.statuses.put({"sync": {"state": "offline", "home": "pc"}})
        await wait_for(lambda: sync.loop)
        assert sync.link() is None and sync.view()["state"] == "loop"
    finally:
        await sync.close()


async def test_this_machines_own_chats_and_projects_move_to_the_home(tmp_path: Path, fake_home: FakeHome) -> None:
    chats = ChatStore(tmp_path / "chats")
    projects = projects_mod.ProjectStore(tmp_path / "projects")
    memory = memory_mod.MemoryStore(tmp_path / "memory")
    memory.save("app", None, name="About Alex", text="Likes tea.")
    project = projects.create("Garden")
    plain = chats.create("Plain chat")
    in_project = chats.create("Roses", project_id=project["id"])
    for chat in (plain, in_project):
        chat = chats.get(chat["id"])
        chat["messages"].append({"id": "m1", "role": "user", "content": "Hello", "createdAt": "2026-12-20T10:00:00Z"})
        chats.save(chat)
    busy: set[str] = set()
    mover = sync_mod.Mover(chats=chats, projects=projects, memory=memory, busy=lambda cid: cid in busy,
                           machine_id=lambda: "pc", folder=tmp_path / "sync", machine_name=lambda: "Gaming PC")
    link = sync_mod.HomeLink(id="mac", name="Mac mini", url=f"http://127.0.0.1:{fake_home.server.port}", token="tok")
    async with aiohttp.ClientSession() as session:
        busy.add(plain["id"])
        await mover.run(link, session)
        assert [(p["name"], p["id"]) for p in fake_home.made_projects] == [("Garden", project["id"])]
        moved = {b["origin"] for b in fake_home.imported}
        assert moved == {f"pc:{in_project['id']}"}  # (the busy one waits)
        assert fake_home.imported[0]["projectId"] == "0000000000000001"
        assert [c_["id"] for c_ in chats.list()] == [plain["id"]]
        assert not projects.exists(project["id"])  # (all its chats moved)
        assert (tmp_path / "sync" / "moved" / "projects" / project["id"] / "project.json").exists()
        # The memory: what the home's note of the same name lacks is added to it, and it stays here.
        assert fake_home.memories["/api/memory"]["n1"]["text"] == "Lives in Lisbon.\nLikes tea."
        assert memory.read("app", memory.notes("app")[0]["id"])["text"] == "Likes tea."
        assert mover.left == 1

        busy.clear()
        await mover.run(link, session)
        assert {b["origin"] for b in fake_home.imported} == {f"pc:{in_project['id']}", f"pc:{plain['id']}"}
        assert chats.list() == [] and mover.left == 0 and mover.problem == ""
        assert (tmp_path / "sync" / "moved" / "chats" / f"{plain['id']}.json").exists()
        assert fake_home.note_calls == [("PATCH", "/api/memory/notes/n1")]  # (not again)
        assert len(fake_home.made_projects) == 1


async def test_memory_learned_here_later_is_added_to_the_homes(tmp_path: Path, fake_home: FakeHome) -> None:
    memory = memory_mod.MemoryStore(tmp_path / "memory")
    memory.save("app", None, name="About Alex", text="Lives in Lisbon.\nLikes tea.")
    mover = sync_mod.Mover(chats=ChatStore(tmp_path / "chats"), projects=None, memory=memory, busy=lambda cid: False,
                           machine_id=lambda: "pc", folder=tmp_path / "sync", machine_name=lambda: "Gaming PC")
    link = sync_mod.HomeLink(id="mac", name="Mac mini", url=f"http://127.0.0.1:{fake_home.server.port}", token="tok")
    async with aiohttp.ClientSession() as session:
        await mover.run(link, session)
        assert fake_home.memories["/api/memory"]["n1"]["text"] == "Lives in Lisbon.\nLikes tea."
        # Learned here while the home couldn't be reached: only that line goes there.
        memory.remember("app", "About Alex", "Has a dog called Rex.")
        memory.save("app", None, name="Work", text="Writes software.")
        await mover.run(link, session)
        notes = {n["name"]: n["text"] for n in fake_home.memories["/api/memory"].values()}
        assert notes == {"About Alex": "Lives in Lisbon.\nLikes tea.\n- Has a dog called Rex.", "Work": "Writes software."}
        # Too long to add to the home's note: a note of its own, named after this machine.
        fake_home.max_note = 10
        memory.remember("app", "About Alex", "Plays chess.")
        await mover.run(link, session)
        notes = {n["name"]: n["text"] for n in fake_home.memories["/api/memory"].values()}
        assert notes["About Alex (from Gaming PC)"].endswith("Plays chess.")
        assert mover.problem == ""


def test_merging_a_note_adds_only_the_lines_it_lacks() -> None:
    assert sync_mod.merge_lines("A.\nB.", "b.\nC.\n\nC.") == "A.\nB.\nC."
    assert sync_mod.merge_lines("", "A.") == "A."
    assert sync_mod.merge_lines("A.", "a") == "A."
    assert sync_mod.merge_lines("- Likes tea.", "Likes  tea") == "- Likes tea."  # (the same fact)


class FakeProjects:
    """One project with two files, as far as the Mover reads projects."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.here = True
        root.mkdir(parents=True, exist_ok=True)
        for fid in ("a", "b"):
            (root / fid).write_bytes(b"seeds")

    def list(self) -> list[dict]:
        return [{"id": "0123456789abcdef", "name": "Garden"}] if self.here else []

    def get(self, pid: str) -> dict:
        return {"id": pid, "name": "Garden", "description": "", "instructions": "Be brief.",
                "files": [{"id": "a", "name": "one.txt"}, {"id": "b", "name": "two.txt"}]}

    def file_path(self, pid: str, fid: str) -> tuple[Path, str]:
        return self.root / fid, {"a": "one.txt", "b": "two.txt"}[fid]

    def exists(self, pid: str) -> bool:
        return self.here

    def delete(self, pid: str) -> None:
        self.here = False


async def test_a_project_half_moved_is_finished_not_made_twice(tmp_path: Path, fake_home: FakeHome) -> None:
    projects = FakeProjects(tmp_path / "projects")
    mover = sync_mod.Mover(chats=ChatStore(tmp_path / "chats"), projects=projects, memory=None,
                           busy=lambda cid: False, machine_id=lambda: "pc", folder=tmp_path / "sync")
    link = sync_mod.HomeLink(id="mac", name="Mac mini", url=f"http://127.0.0.1:{fake_home.server.port}", token="tok")
    fake_home.fail_files = 1  # (a file fails: the disk there was full for a moment)
    async with aiohttp.ClientSession() as session:
        await mover.run(link, session)
        assert "disk is full" in mover.problem and projects.here
        await mover.run(link, session)
    assert len(fake_home.made_projects) == 1
    assert sorted(name for _pid, name in fake_home.files) == ["one.txt", "two.txt"]
    assert not projects.here and mover.problem == ""


async def test_reminders_waiting_in_a_chat_move_with_it(tmp_path: Path, fake_home: FakeHome) -> None:
    chats = ChatStore(tmp_path / "chats")
    chat = chats.create("Plans")
    store = reminders_mod.ReminderStore(tmp_path / "reminders.json")
    store.add("Call the vet", 2_000_000_000.0, chat_id=chat["id"], chat_title="Plans")
    other = store.add("Water the roses", 2_000_000_100.0, chat_id="0123456789abcdef")
    mover = sync_mod.Mover(chats=chats, projects=None, memory=None, reminders=store, busy=lambda cid: False,
                           machine_id=lambda: "pc", folder=tmp_path / "sync")
    link = sync_mod.HomeLink(id="mac", name="Mac mini", url=f"http://127.0.0.1:{fake_home.server.port}", token="tok")
    async with aiohttp.ClientSession() as session:
        await mover.run(link, session)
    assert fake_home.imported[0]["reminders"] == [{"message": "Call the vet", "at": 2_000_000_000.0}]
    assert [r["id"] for r in store.waiting()] == [other["id"]]  # (that one comes due on the home now)


async def test_a_home_that_cant_be_reached_leaves_everything_here(tmp_path: Path) -> None:
    chats = ChatStore(tmp_path / "chats")
    chats.create("Stays")
    mover = sync_mod.Mover(chats=chats, projects=None, memory=None, busy=lambda cid: False,
                           machine_id=lambda: "pc", folder=tmp_path / "sync")
    link = sync_mod.HomeLink(id="mac", name="Mac mini", url="http://127.0.0.1:9", token="tok")
    async with aiohttp.ClientSession() as session:
        await mover.run(link, session)
    assert len(chats.list()) == 1 and "can't be reached" in mover.problem
