"""Whole-app integration test: the real App, gateway, supervisor and chat engine,
with tools/mockllama.py standing in for llama-server. Talks to Oracle over HTTP
exactly like the web app does."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import sys
import time
from pathlib import Path

import aiohttp
import pytest

from oracle.config import Paths

ROOT = Path(__file__).resolve().parent.parent
MOCK = ROOT / "tools" / "mockllama.py"
MOCK_CACHE_MODEL = "ggml-org/tiny-mock-GGUF:Q4_K_M"

pytestmark = pytest.mark.skipif(not MOCK.exists(), reason="tools/mockllama.py not present")


@pytest.fixture(autouse=True)
def _strict_mock(monkeypatch):
    """The mock refuses command-line flags and preset keys llama.cpp b12939 wouldn't take, so these
    tests also check what Oracle passes to llama-server."""
    monkeypatch.setenv("MOCKLLAMA_STRICT", "1")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _wait(fn, timeout: float, what: str, interval: float = 0.1):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = await fn()
        if last:
            return last
        await asyncio.sleep(interval)
    raise AssertionError(f"timed out waiting for {what}; last={last!r}")


class Http:
    def __init__(self, session: aiohttp.ClientSession, port: int):
        self.s = session
        self.base = f"http://127.0.0.1:{port}"

    async def json(self, method: str, path: str, body=None, expect: int | None = None, headers=None):
        h = {"Origin": self.base}
        h.update(headers or {})
        if body is None and method != "GET":
            body = {}  # Oracle requires a JSON content type on every change, even without data
        async with self.s.request(method, self.base + path, json=body, headers=h) as r:
            data = await r.json(content_type=None)
            if expect is not None:
                assert r.status == expect, (path, r.status, data)
            elif r.status >= 300:
                raise AssertionError(f"{method} {path} -> {r.status}: {data}")
            return data

    async def status(self):
        return await self.json("GET", "/api/status")


@pytest.fixture
async def oracle_app(tmp_path):
    from oracle.app import App

    port = _free_port()
    app = App(Paths.at(tmp_path / "home"), headless=True, port=port, server_path_override=str(MOCK))
    await app.start()
    try:
        yield app, port
    finally:
        await asyncio.wait_for(app.stop(), 30)


async def test_full_flow_select_chat_stream_and_passthrough(oracle_app):
    app, port = oracle_app
    async with aiohttp.ClientSession() as s:
        c = Http(s, port)
        assert (await c.json("GET", "/api/ping"))["app"] == "oracle"
        auth = await c.json("GET", "/api/auth")
        assert auth["authenticated"] and auth["local"]

        await _wait(lambda: _server_running(c), 30, "the mock llama-server to run")
        models = await _wait(lambda: _models_with(c, MOCK_CACHE_MODEL), 15, "the mock cache model")
        assert any(m["id"] == MOCK_CACHE_MODEL for m in models)

        # Select -> loading -> loaded, and the choice is remembered.
        await c.json("POST", "/api/models/select", {"id": MOCK_CACHE_MODEL}, expect=202)
        st = await _wait(lambda: _model_state(c, "loaded"), 20, "the model to load")
        assert st["model"]["id"] == MOCK_CACHE_MODEL
        assert app.config.get()["lastModelId"] == MOCK_CACHE_MODEL

        # Chat: send, then follow the stream to the end.
        chat = await c.json("POST", "/api/chats", {"title": "", "systemPrompt": ""})
        sent = await c.json("POST", f"/api/chats/{chat['id']}/send", {"content": "Please think, then answer"})
        assistant_id = sent["assistantId"]
        events = []
        async with s.get(f"{c.base}/api/chats/{chat['id']}/stream", headers={"Accept": "text/event-stream"}) as r:
            assert r.status == 200
            assert r.headers["Content-Type"].startswith("text/event-stream")
            async for raw in r.content:
                line = raw.decode().strip()
                if not line.startswith("data:"):
                    continue
                ev = json.loads(line[5:])
                events.append(ev)
                if ev["type"] in ("done", "error"):
                    break
        types = [e["type"] for e in events]
        assert types[0] in ("snapshot", "idle", "delta"), types
        assert types[-1] == "done", events[-1]
        final = events[-1]["message"]
        assert final["id"] == assistant_id and final["content"].strip()
        assert final.get("reasoning"), "mock streams reasoning when the prompt contains 'think'"
        assert final.get("stats", {}).get("completionTokens", 0) > 0

        saved = await c.json("GET", f"/api/chats/{chat['id']}")
        assert [m["role"] for m in saved["messages"]][-2:] == ["user", "assistant"]
        assert not saved["messages"][-1].get("pending")
        summaries = await c.json("GET", "/api/chats")
        assert summaries[0]["id"] == chat["id"] and summaries[0]["title"]

        # OpenAI-compatible passthrough with an unknown model name -> current model.
        v1 = await c.json("GET", "/v1/models")
        assert v1["data"]
        comp = await c.json("POST", "/v1/chat/completions",
                            {"model": "gpt-whatever", "messages": [{"role": "user", "content": "hi"}]})
        assert comp["choices"][0]["message"]["content"]

        # A request that looks remote needs pairing.
        await c.json("GET", "/api/status", expect=401, headers={"X-Forwarded-For": "100.64.1.2"})

        # Unload frees the model.
        await c.json("POST", "/api/models/unload", expect=202)
        await _wait(lambda: _model_state(c, "unloaded"), 15, "the model to unload")


async def test_message_sent_while_model_loads_is_answered(oracle_app):
    """The 60-second promise: you can type before the model is ready."""
    app, port = oracle_app
    async with aiohttp.ClientSession() as s:
        c = Http(s, port)
        await _wait(lambda: _server_running(c), 30, "the mock llama-server to run")
        await _wait(lambda: _models_with(c, MOCK_CACHE_MODEL), 15, "the mock cache model")
        await c.json("POST", "/api/models/select", {"id": MOCK_CACHE_MODEL}, expect=202)
        chat = await c.json("POST", "/api/chats", {})
        await c.json("POST", f"/api/chats/{chat['id']}/send", {"content": "hello"})

        async def finished():
            ch = await c.json("GET", f"/api/chats/{chat['id']}")
            last = ch["messages"][-1]
            return last if last["role"] == "assistant" and not last.get("pending") else None

        last = await _wait(finished, 30, "the queued message to be answered", 0.2)
        assert last["content"].strip() and not last.get("error")


async def test_restart_reloads_last_model(tmp_path):
    from oracle.app import App

    home = Paths.at(tmp_path / "home")
    port = _free_port()
    app = App(home, headless=True, port=port, server_path_override=str(MOCK))
    await app.start()
    try:
        async with aiohttp.ClientSession() as s:
            c = Http(s, port)
            await _wait(lambda: _server_running(c), 30, "server")
            await _wait(lambda: _models_with(c, MOCK_CACHE_MODEL), 15, "model list")
            await c.json("POST", "/api/models/select", {"id": MOCK_CACHE_MODEL}, expect=202)
            await _wait(lambda: _model_state(c, "loaded"), 20, "load")
    finally:
        await asyncio.wait_for(app.stop(), 30)

    port2 = _free_port()
    app2 = App(home, headless=True, port=port2, server_path_override=str(MOCK))
    t0 = time.monotonic()
    await app2.start()
    try:
        async with aiohttp.ClientSession() as s:
            c = Http(s, port2)
            st = await _wait(lambda: _model_state(c, "loaded"), 30, "the last model to load by itself")
            assert st["model"]["id"] == MOCK_CACHE_MODEL
            assert time.monotonic() - t0 < 30
    finally:
        await asyncio.wait_for(app2.stop(), 30)


async def test_load_settings_on_a_download_survive_a_restart_and_delete(oracle_app):
    """A load-time setting on a downloaded model makes llama.cpp list it as a "preset" model from
    its next start on; Oracle must still show it as a download and be able to delete it."""
    app, port = oracle_app
    async with aiohttp.ClientSession() as s:
        c = Http(s, port)
        await _wait(lambda: _server_running(c), 30, "the mock llama-server to run")
        await _wait(lambda: _models_with(c, MOCK_CACHE_MODEL), 15, "the mock cache model")
        await c.json("POST", "/api/models/select", {"id": MOCK_CACHE_MODEL}, expect=202)
        await _wait(lambda: _model_state(c, "loaded"), 20, "the model to load")
        saved = await c.json("POST", "/api/models/settings",
                             {"id": MOCK_CACHE_MODEL, "settings": {"contextSize": 2048, "temperature": 0.5}})
        assert saved["settings"]["contextSize"] == 2048
        await c.json("POST", "/api/server/restart", expect=202)
        await _wait(lambda: _router_source(app, MOCK_CACHE_MODEL, "preset"), 30, "llama.cpp to restart")
        await _wait(lambda: _model_state(c, "loaded"), 20, "the model to load again")
        listed = {m["id"]: m for m in (await c.json("GET", "/api/models"))["models"]}
        assert listed[MOCK_CACHE_MODEL]["source"] == "cache"
        assert (await c.status())["firstRun"] is False

        await c.json("DELETE", f"/api/models?id={MOCK_CACHE_MODEL}")
        ids = {m["id"] for m in (await c.json("GET", "/api/models"))["models"]}
        assert MOCK_CACHE_MODEL not in ids
        assert MOCK_CACHE_MODEL not in app.config.get()["models"]


SECOND_MODEL = "acme/second-GGUF:Q4_K_M"


@pytest.fixture
def slow_unload(monkeypatch):
    """A model takes a while to leave memory, as with the real llama.cpp: until then it counts as
    the one running model and a load of another one is refused."""
    monkeypatch.setenv("MOCKLLAMA_UNLOAD_SECONDS", "1.5")


async def _first_loaded_second_downloaded(c: Http) -> None:
    await _wait(lambda: _server_running(c), 30, "the mock llama-server to run")
    await _wait(lambda: _models_with(c, MOCK_CACHE_MODEL), 15, "the mock cache model")
    await c.json("POST", "/api/models/select", {"id": MOCK_CACHE_MODEL}, expect=202)
    await _wait(lambda: _model_state(c, "loaded"), 20, "the first model to load")
    await c.json("POST", "/api/models/download", {"id": SECOND_MODEL}, expect=202)

    async def downloaded():
        listed = {m["id"]: m for m in (await c.json("GET", "/api/models"))["models"]}
        return listed.get(SECOND_MODEL, {}).get("state") == "unloaded"

    await _wait(downloaded, 30, "the second model to download")


async def test_switching_to_another_model_loads_it(slow_unload, oracle_app):
    """Pick another model while one is loaded: the old one goes, the new one loads, and nothing
    is ever shown as failed (llama.cpp refuses a load that comes before the old model is gone)."""
    app, port = oracle_app
    async with aiohttp.ClientSession() as s:
        c = Http(s, port)
        await _first_loaded_second_downloaded(c)
        await c.json("POST", "/api/models/select", {"id": SECOND_MODEL}, expect=202)
        seen = []
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            model = (await c.status())["model"]
            assert model["id"] == SECOND_MODEL
            seen.append(model["state"] + ("!" if "message" in model else ""))
            if model["state"] == "loaded":
                break
            await asyncio.sleep(0.05)
        assert seen[-1] == "loaded" and set(seen) == {"loading", "loaded"}, sorted(set(seen))
        listed = {m["id"]: m["state"] for m in (await c.json("GET", "/api/models"))["models"]}
        assert listed[MOCK_CACHE_MODEL] == "unloaded" and listed[SECOND_MODEL] == "loaded"
        assert "model limit reached" not in app.supervisor.log.tail(400), \
            "Oracle asked for the load before the old model was gone"

        # And back again, with the same result.
        await c.json("POST", "/api/models/select", {"id": MOCK_CACHE_MODEL}, expect=202)
        st = await _wait(lambda: _model_state(c, "loaded"), 30, "the first model to load again")
        assert st["model"]["id"] == MOCK_CACHE_MODEL


async def test_message_sent_right_after_a_switch_is_answered_by_the_new_model(slow_unload, oracle_app):
    app, port = oracle_app
    async with aiohttp.ClientSession() as s:
        c = Http(s, port)
        await _first_loaded_second_downloaded(c)
        await c.json("POST", "/api/models/select", {"id": SECOND_MODEL}, expect=202)
        chat = await c.json("POST", "/api/chats", {})
        await c.json("POST", f"/api/chats/{chat['id']}/send", {"content": "hello"})

        async def finished():
            ch = await c.json("GET", f"/api/chats/{chat['id']}")
            last = ch["messages"][-1]
            return last if last["role"] == "assistant" and not last.get("pending") else None

        last = await _wait(finished, 40, "the message to be answered", 0.2)
        assert last["content"].strip() and not last.get("error"), last
        assert last["modelId"] == SECOND_MODEL
        st = await c.status()
        assert st["model"]["id"] == SECOND_MODEL and st["model"]["state"] == "loaded"


async def test_nothing_is_loaded_at_startup_when_that_is_switched_off(tmp_path):
    from oracle.app import App

    home = Paths.at(tmp_path / "home")
    port = _free_port()
    app = App(home, headless=True, port=port, server_path_override=str(MOCK))
    await app.start()
    try:
        async with aiohttp.ClientSession() as s:
            c = Http(s, port)
            await _wait(lambda: _server_running(c), 30, "server")
            await _wait(lambda: _models_with(c, MOCK_CACHE_MODEL), 15, "model list")
            await c.json("POST", "/api/models/select", {"id": MOCK_CACHE_MODEL}, expect=202)
            await _wait(lambda: _model_state(c, "loaded"), 20, "load")
            settings = await c.json("GET", "/api/settings")
            assert settings["autoLoadLastModel"] is True
    finally:
        await asyncio.wait_for(app.stop(), 30)

    port2 = _free_port()
    app2 = App(home, headless=True, port=port2, server_path_override=str(MOCK))
    app2.config.update(lambda cfg: cfg["settings"].__setitem__("autoLoadLastModel", False))
    await app2.start()
    try:
        async with aiohttp.ClientSession() as s:
            c = Http(s, port2)
            await _wait(lambda: _server_running(c), 30, "server")
            await _wait(lambda: _models_with(c, MOCK_CACHE_MODEL), 15, "model list")
            await asyncio.sleep(2.0)  # (a load would have begun by now: see test_restart_reloads_last_model)
            st = await c.status()
            assert st["model"]["id"] == MOCK_CACHE_MODEL and st["model"]["state"] == "unloaded"
            assert "load: loading model" not in app2.supervisor.log.tail(400)
    finally:
        await asyncio.wait_for(app2.stop(), 30)


async def _router_source(app, mid: str, source: str):
    rm = app._router_models.get(mid)
    sup = app.supervisor
    return rm if rm is not None and rm.source == source and sup and sup.state == "running" else None


async def _server_running(c: Http):
    st = await c.status()
    return st if st["server"].get("state") == "running" else None


async def _models_with(c: Http, mid: str):
    data = await c.json("GET", "/api/models")
    return data["models"] if any(m["id"] == mid for m in data["models"]) else None


async def _model_state(c: Http, state: str):
    st = await c.status()
    return st if st["model"].get("state") == state else None



async def test_engine_says_where_the_classic_page_is(tmp_path):
    """GET /api/engine names the address of llama.cpp's own chat page (Settings → llama.cpp links
    to it), and says "" when Oracle couldn't serve it because another program has the port."""
    from oracle.app import App

    async def classic_url(home: Path, classic_port: int) -> tuple[str, int]:
        port = _free_port()
        app = App(Paths.at(home), headless=True, port=port, server_path_override=str(MOCK))
        app.config.update(lambda cfg: cfg.__setitem__("classicPort", classic_port))
        await app.start()
        try:
            async with aiohttp.ClientSession() as s:
                url = (await Http(s, port).json("GET", "/api/engine"))["classicUrl"]
                code = 0
                if url:
                    await _wait(lambda: _server_running(Http(s, port)), 30, "the mock llama-server to run")
                    async with s.get(url) as r:
                        code = r.status
                return url, code
        finally:
            await asyncio.wait_for(app.stop(), 30)

    free = _free_port()
    assert await classic_url(tmp_path / "a", free) == (f"http://127.0.0.1:{free}/", 200)

    with socket.socket() as taken:  # another program has the classic port
        taken.bind(("127.0.0.1", 0))
        taken.listen(1)
        assert await classic_url(tmp_path / "b", taken.getsockname()[1]) == ("", 0)


@pytest.mark.skipif(sys.platform == "win32", reason="the helper process inherits the output pipe the POSIX way")
async def test_the_proxy_gets_no_key_from_the_moment_llama_cpp_is_gone(tmp_path):
    """llama-server's model processes can keep its output pipe open after it dies, and the
    supervisor reads that output to the end (for up to 2 s) before it reports the crash. The port
    is free for any program all that time, so /v1 and the classic page must not be handed the
    key for it."""
    from oracle.app import App

    wrapper = tmp_path / "llama-with-helper.py"
    wrapper.write_text(
        "import runpy, subprocess, sys\n"
        "if not {'--version', '--list-devices', '--help'} & set(sys.argv):\n"
        "    subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(6)'])  # inherits stdout\n"
        f"sys.argv[0] = {str(MOCK)!r}\n"
        f"runpy.run_path({str(MOCK)!r}, run_name='__main__')\n", encoding="utf-8")
    app = App(Paths.at(tmp_path / "home"), headless=True, port=_free_port(), server_path_override=str(wrapper))
    await app.start()
    try:
        async def running():
            return app.supervisor is not None and app.supervisor.state == "running"
        await _wait(running, 30, "the mock llama-server to run")
        sup = app.supervisor
        assert app.upstream() == (sup.base_url, sup.api_key)
        os.kill(sup.pid, signal.SIGKILL)
        seen: list[tuple[str, bool, bool]] = []
        deadline = time.monotonic() + 10
        while sup.state == "running" and time.monotonic() < deadline:
            seen.append((sup.state, sup.client.suspended, app.upstream() is not None))
            await asyncio.sleep(0.005)
        assert sup.state != "running", "the crash was never noticed"
        assert [s for s in seen if s[1] and s[2]] == []  # never the key once the process is gone
        # ... and the window this test is about was really there:
        assert sum(1 for s in seen if s[1]) > 20, seen[-5:]
        assert app.upstream() is None
    finally:
        await asyncio.wait_for(app.stop(), 30)
