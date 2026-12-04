"""tools/e2e_real.py's gateway checks (steps 5-7) against the real gateway on real loopback
sockets, with FakeBackend and tools/mockllama.py behind /v1. The checks use blocking urllib like
the real run, so the servers run on an event loop in a thread of their own. Local trust is real
here too (the same-user check reads /proc/net/tcp on Linux)."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from oracle.gateway import create_app
from tests.fakes import FakeBackend
from tests.test_llamasrv import KEY, free_port, mockllama


def _load_e2e() -> Any:
    """tools/e2e_real.py (not a package), shared with tests/test_packaging.py when it loaded it."""
    name = "oracle_e2e_real"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "tools" / "e2e_real.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


e2e = _load_e2e()


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    """(port, backend) of a gateway running in a background thread."""
    monkeypatch.setenv("MOCKLLAMA_SPEED", "50")
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    state: dict[str, Any] = {}

    async def start() -> None:
        mock_port, port = free_port(), free_port()
        runners = [web.AppRunner(mockllama.create_app(None, KEY, 4))]
        await runners[0].setup()
        await web.TCPSite(runners[0], "127.0.0.1", mock_port).start()
        backend = FakeBackend(upstream=(f"http://127.0.0.1:{mock_port}", KEY))
        backend.resolve_model_for_api = lambda requested: mockllama.CACHE_MODEL_ID  # type: ignore[method-assign]
        web_dir = tmp_path / "web"
        web_dir.mkdir()
        (web_dir / "index.html").write_text("<!doctype html><title>Oracle</title>", encoding="utf-8")
        runners.append(web.AppRunner(create_app(backend, port=port, devices_path=tmp_path / "devices.json",
                                                web_dir=web_dir, version="1.0.0")))
        await runners[1].setup()
        await web.TCPSite(runners[1], "127.0.0.1", port).start()
        state.update(port=port, backend=backend, runners=runners)

    def run() -> None:
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(start())
        finally:
            ready.set()
        loop.run_forever()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert ready.wait(10) and "port" in state
    yield state["port"], state["backend"]

    async def stop() -> None:
        for runner in reversed(state["runners"]):
            await runner.cleanup()
        await state["backend"].shutdown()

    asyncio.run_coroutine_threadsafe(stop(), loop).result(10)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(5)
    loop.close()


def test_programs_on_this_pc_use_v1_without_origin_or_key(gateway):
    port, _ = gateway
    e2e.check_openai(e2e.Client(port, origin=False), max_tokens=4)


def test_browser_style_requests_work(gateway):
    port, _ = gateway
    c = e2e.Client(port)
    assert c.ok("GET", "/api/status")
    assert e2e.chat_once(c, "hello")["reply"]


def test_remote_looking_requests_and_foreign_hosts_are_refused(gateway):
    port, _ = gateway
    c = e2e.Client(port)
    e2e.check_remote_refused(c, port)
    code, _ = c.req("GET", "/api/status", headers={"Host": f"evil.example:{port}"})
    assert code == 403  # DNS rebinding protection (older gateways answered 401)


def test_api_key_works_for_v1_only_and_stops_when_signed_out(gateway):
    port, _ = gateway
    c = e2e.Client(port)
    device = e2e.check_api_key(c, port, max_tokens=4)
    assert device["kind"] == "api" and device["name"] == "e2e API key"
    assert all(d["id"] != device["id"] for d in c.ok("GET", "/api/devices"))


def test_expect_names_what_was_allowed():
    with pytest.raises(e2e.Fail, match="got 403 instead of 401$"):
        e2e._expect(403, (401,), "a forwarded (remote) request")
    e2e._expect(403, (401, 403), "a request with a foreign Host header")
