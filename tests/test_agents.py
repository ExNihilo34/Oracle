"""Oracle 3.13: agents (programs on the /v1 API) answered by another machine: the choice
(oracle.dispatch), the App's part, and the gateway's, with real HTTP between them."""

from __future__ import annotations

import asyncio
import contextlib
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from oracle import dispatch, engines
from oracle.gateway import proxy as proxy_mod
from oracle.schema import UserError
from tests.test_app import CACHE, MAC_ID, make_app, wait_for, with_mac  # noqa: F401 (make_app)
from tests.test_dispatch import _LiveLink, machines
from tests.test_gateway import (  # noqa: F401 (fixtures)
    backend, bearer, client, clock, devices_path, echo, free_port, make_client, paired, web_dir,
)

L, M = dispatch.Loaded, dispatch.Machine
CHAT = "/v1/chat/completions"


def pick(ms, mode="same", failed=False, **kw):
    got = dispatch.pick_for_agent("gemma", ms, mode, failed=failed, **kw)
    return got and got.model_id


def test_a_busy_machine_hands_an_agent_to_a_free_one() -> None:
    assert pick(machines()) == "gemma@mac"
    assert pick(machines(pc_busy=0)) is None and pick(machines(mac_busy=1)) is None
    assert pick(machines(), "off") is None and pick(machines(), "off", failed=True) is None
    other = machines(mac_loaded=("llama@mac",))
    assert pick(other) is None and pick(other, "any") == "qwen@air"


def test_when_llama_cpp_fails_a_busy_machine_will_do_too() -> None:
    assert pick(machines(pc_busy=0), failed=True) == "gemma@mac"
    assert pick(machines(pc_busy=0, mac_busy=2), failed=True) == "gemma@mac"
    both = machines(mac_busy=2, air_loaded=("gemma@air",))
    assert pick(both, failed=True) == "gemma@air"  # (the free one first)
    ms = machines()
    ms[1] = M(key="mac", name="Mac mini", known=False, loaded=ms[1].loaded)
    assert pick(ms, failed=True) is None


def test_a_request_too_long_for_the_other_machine_stays() -> None:
    ms = machines()
    ms[1] = M(key="mac", name="Mac mini", loaded=[L("gemma@mac", "Gemma", "gemma", 9, context=8192)])
    assert pick(ms, need=8000) == "gemma@mac" and pick(ms, need=9000) is None
    text = {"messages": [{"role": "user", "content": "x" * 3000}], "max_tokens": 500}
    need, media = dispatch.request_needs(text)
    assert 1500 <= need <= 1510 and media is False
    picture = {"messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 90_000}}]}]}
    need, media = dispatch.request_needs(picture)
    assert media is True and need < 1100
    assert pick(machines(), usable=lambda m: False) is None


def test_agent_modes_are_checked() -> None:
    assert dispatch.clean_agent_modes({"pc": "any", "abcdef12": "same", "abcdef13": "off"}) == \
        {"pc": "any", "abcdef13": "off"}
    for bad in ([], {"pc": "paid"}, {"../x": "any"}, {"pc": None}, {f"{i:08x}": "any" for i in range(201)}):
        assert dispatch.clean_agent_modes(bad) is None


async def two_machines(make_app):  # noqa: F811
    pc, mac = await make_app(router=True), await make_app(router=True)
    await with_mac(pc, mac)
    for ns in (pc, mac):
        await ns.app.select_model(CACHE)
        await wait_for(lambda ns=ns: ns.router.models[CACHE].status == "loaded", what="the model")
        await ns.app._refresh_router_models()
        await wait_for(lambda ns=ns: ns.app._router_models[CACHE].status == "loaded", what="the view")
    pc.app.cluster.links[MAC_ID] = _LiveLink(mac.app)
    return pc, mac


async def test_the_app_routes_agents_and_follows_the_settings(make_app) -> None:  # noqa: F811
    pc, mac = await two_machines(make_app)
    app, body = pc.app, {"model": CACHE, "messages": [{"role": "user", "content": "Hi"}]}
    try:
        assert await app.route_agent("pc", body, failed=False) is None  # (free: it stays)
        app._gate.in_flight = 1
        route = await app.route_agent("pc", body, failed=False)
        assert route is not None and (route.model, route.machine) == (CACHE, "Mac mini")
        assert route.base_url == mac.app.supervisor.base_url
        # The Mac answers one now: a second one isn't sent there as well, until the first is done.
        assert await app.route_agent("pc", body, failed=False) is None
        assert await app.route_agent("pc", body, failed=True) is not None
        route.done(True)
        route.done(True)  # (counted once)
        assert app._agent_out == {engines.machine_key(MAC_ID): 1}
        view = await app.agents_view()
        assert [(e["why"], e["state"]) for e in view["recent"]] == [("down", "running"), ("busy", "done")]
        assert view["machines"][0]["models"][0]["same"] is True and "Hi" not in json.dumps(view)
        app._agent_out.clear()
        # Two at the same moment: one free machine takes one of them.
        got = await asyncio.gather(*(app.route_agent("pc", body, failed=False) for _ in range(2)))
        assert sum(r is not None for r in got) == 1
        app._agent_out.clear()
        await app.update_settings({"agentModes": {"pc": "off"}})
        assert await app.route_agent("pc", body, failed=True) is None
        assert await app.route_agent("abcdef12", body, failed=True) is not None
        await app.update_settings({"agentModes": {}, "agentFailover": False})
        assert app.settings()["agentModes"] == {}
        assert await app.route_agent("pc", body, failed=True) is None
        app._agent_out.clear()
        await app.update_settings({"agentShare": False, "agentFailover": True})
        assert await app.route_agent("pc", body, failed=False) is None
        with pytest.raises(UserError, match="same, any or off"):
            await app.update_settings({"agentModes": {"pc": "gpt"}})
    finally:
        app._gate.in_flight = 0
        app.cluster.links.pop(MAC_ID, None)


# -- the gateway ---------------------------------------------------------------


@contextlib.asynccontextmanager
async def machine(status=200, name="mac", cut=False):
    """Another machine's llama-server: remembers its requests, answers with ``name``."""
    seen: list = []

    async def chat(request: web.Request) -> web.StreamResponse:
        seen.append({"auth": request.headers.get("Authorization"), "json": await request.json()})
        if cut:  # (it breaks off halfway through the answer)
            resp = web.StreamResponse()
            await resp.prepare(request)
            await resp.write(b"half")
            request.transport.close()
            return resp
        return web.json_response({"by": name}, status=status)

    app = web.Application()
    app.router.add_post(CHAT, chat)
    server = TestServer(app)
    await server.start_server()
    try:
        yield str(server.make_url("")).rstrip("/"), seen
    finally:
        await server.close()


def route_to(url, done, name="Mac mini"):
    return dispatch.AgentRoute(base_url=url, api_key="mac-key", model="gemma-there", machine=name, done=done.append)


async def ask(client, token, **body):  # noqa: F811
    return await client.post(CHAT, json={"model": "x", "messages": [], **body}, headers=bearer(token))


async def test_an_agents_request_goes_to_the_machine_chosen(client, backend, echo) -> None:  # noqa: F811
    token, dev = await paired(client, kind="api")
    done: list = []
    async with machine() as (url, seen):
        backend.agent_routes = [route_to(url, done, "Büro Mac")]
        r = await ask(client, token)
        assert r.status == 200 and (await r.json())["by"] == "mac"
        assert r.headers["X-Oracle-Machine"] == "B%C3%BCro%20Mac"
    assert seen[0]["auth"] == "Bearer mac-key" and seen[0]["json"]["model"] == "gemma-there"
    assert token not in json.dumps(seen)
    await wait_for(lambda: done == [True], what="the end")
    assert backend.called("route_agent")[0][0] == dev["id"]
    await wait_for(lambda: proxy_mod.requests_in_flight() == 0, what="the count")


@pytest.mark.parametrize("status", [400, 503, None])
async def test_a_machine_that_can_t_answer_leaves_it_to_this_one(client, backend, echo, status) -> None:  # noqa: F811
    token, _ = await paired(client, kind="api")
    done: list = []
    async with machine(status=status or 200) as (url, _seen):
        backend.agent_routes = [route_to(url if status else f"http://127.0.0.1:{free_port()}", done)]
        r = await ask(client, token)
        assert r.status == 200 and "X-Oracle-Machine" not in r.headers and r.headers["X-Upstream"] == "echo"
    assert done == [False]
    await wait_for(lambda: proxy_mod.requests_in_flight() == 0, what="the count")


@pytest.mark.parametrize("down", ["stopped", "unreachable", "503"])
async def test_another_machine_answers_when_llama_cpp_here_doesn_t(client, backend, echo, down) -> None:  # noqa: F811
    token, _ = await paired(client, kind="api")
    done: list = []
    async with machine() as (url, _), machine(status=503, name="here") as (broken, here):
        backend.upstream_value = {"stopped": None, "unreachable": (f"http://127.0.0.1:{free_port()}", "k"),
                                  "503": (broken, "k")}[down]
        # (stopped: asked once, at once; else first whether this machine is busy, then after the failure)
        backend.agent_routes = [route_to(url, done)] if down == "stopped" else [None, route_to(url, done)]
        r = await ask(client, token)
        assert r.status == 200 and (await r.json())["by"] == "mac"
    assert backend.called("route_agent")[-1][2] is True
    await wait_for(lambda: done == [True], what="the end")
    assert len(here) == (down == "503")
    await wait_for(lambda: proxy_mod.requests_in_flight() == 0, what="the count")


async def test_without_another_machine_the_error_is_the_same_as_before(client, backend, echo) -> None:  # noqa: F811
    token, _ = await paired(client, kind="api")
    backend.upstream_value = None
    r = await ask(client, token)
    assert r.status == 503 and "isn't running" in (await r.json())["error"]
    async with machine(status=503, name="here") as (broken, _):
        backend.upstream_value = (broken, "k")
        r = await ask(client, token)
        assert r.status == 503 and (await r.json())["by"] == "here"
    await wait_for(lambda: proxy_mod.requests_in_flight() == 0, what="the count")


async def test_an_answer_that_breaks_off_is_not_started_again(client, backend, echo) -> None:  # noqa: F811
    token, _ = await paired(client, kind="api")
    done: list = []
    async with machine(cut=True) as (url, seen):
        backend.agent_routes = [route_to(url, done)]
        with contextlib.suppress(Exception):
            r = await ask(client, token, stream=True)
            await r.read()
        await wait_for(lambda: done == [False], what="the end")
    assert len(seen) == 1


async def test_only_chat_requests_move(client, backend, echo) -> None:  # noqa: F811
    token, _ = await paired(client, kind="api")
    for path in ("/v1/embeddings", "/v1/completions"):
        assert (await client.post(path, json={"input": "x"}, headers=bearer(token))).status == 200
    assert (await client.get("/v1/models", headers=bearer(token))).status == 200
    assert not backend.called("route_agent")
    assert (await client.get("/api/agents", headers=bearer(token))).status == 403  # (a key sees no other keys)


async def test_the_whole_way_from_a_key_to_the_other_machine(make_app, make_client, web_dir, devices_path) -> None:  # noqa: F811
    """The real App behind the real gateway: busy, then with its own llama.cpp gone."""
    from oracle.gateway.server import create_app

    pc, mac = await two_machines(make_app)
    app = pc.app
    c = await make_client(create_app(app, port=8484, devices_path=devices_path, web_dir=web_dir, version="1"))
    token, _ = await paired(c, kind="api")
    try:
        r = await c.post(CHAT, json={"messages": [{"role": "user", "content": "Hi"}]}, headers=bearer(token))
        assert r.status == 200 and "X-Oracle-Machine" not in r.headers  # (free: it answers itself)
        await r.read()
        await wait_for(lambda: app._own_busy() == 0, what="the PC free again")
        mac.router.last_request = None
        app._gate.in_flight = 1
        r = await c.post(CHAT, json={"messages": [{"role": "user", "content": "Hi"}]}, headers=bearer(token))
        assert r.status == 200 and r.headers["X-Oracle-Machine"] == "Mac%20mini"
        await r.read()
        assert mac.router.last_request["model"] == CACHE
        app._gate.in_flight = 0
        await wait_for(lambda: not app._agent_out, what="the Mac free again")
        await pc.runner.cleanup()  # (llama-server here is gone; Oracle hasn't noticed yet)
        pc.runner = None
        mac.router.last_request = None
        r = await c.post(CHAT, json={"messages": [{"role": "user", "content": "Again"}]}, headers=bearer(token))
        assert r.status == 200 and r.headers["X-Oracle-Machine"] == "Mac%20mini"
        assert mac.router.last_request["model"] == CACHE
        assert [e["why"] for e in (await app.agents_view())["recent"]] == ["down", "busy"]
    finally:
        app._gate.in_flight = 0
        app.cluster.links.pop(MAC_ID, None)
