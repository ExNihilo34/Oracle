"""The gate in front of llama-server for the machines this one lends itself to (Oracle 2.9)."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Optional

import aiohttp
import pytest
from aiohttp import web

from oracle.gateway.routergate import ALLOWED, MSG_NOT_ALLOWED, RouterGate

KEY = "gate-test-key"


@pytest.fixture
async def upstream():
    """A stand-in llama-server that records what reached it and streams a short chat."""
    seen: list[tuple[str, str, str]] = []

    async def handle(request: web.Request) -> web.StreamResponse:
        seen.append((request.method, request.path_qs, request.headers.get("Authorization", "")))
        if request.query.get("model") == "slow":
            await asyncio.sleep(0.4)
        if request.path == "/v1/chat/completions":
            resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await resp.prepare(request)
            for word in ("Hello", " there"):
                await resp.write(f"data: {json.dumps({'choices': [{'delta': {'content': word}}]})}\n\n".encode())
            await resp.write(b"data: [DONE]\n\n")
            await resp.write_eof()
            return resp
        return web.json_response({"ok": True, "path": request.path})

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handle)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    url = f"http://127.0.0.1:{runner.addresses[0][1]}"
    yield url, seen
    await runner.cleanup()


@pytest.fixture
async def gate(upstream):
    url, seen = upstream
    target: dict[str, Optional[tuple[str, str]]] = {"now": (url, KEY)}
    g = RouterGate(lambda: target["now"])
    await g.start()
    async with aiohttp.ClientSession() as s:
        yield g, s, seen, target
    await g.stop()


async def call(s: aiohttp.ClientSession, g: RouterGate, method: str, path: str, *, key: str = KEY,
               body: Any = None) -> tuple[int, str]:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    async with s.request(method, f"http://127.0.0.1:{g.port}{path}", headers=headers, json=body) as r:
        return r.status, await r.text()


async def test_what_using_the_models_needs_gets_through(gate) -> None:
    g, s, seen, _ = gate
    assert (await call(s, g, "GET", "/models"))[0] == 200
    assert (await call(s, g, "POST", "/models/load", body={"model": "m"}))[0] == 200
    assert (await call(s, g, "POST", "/models/unload", body={"model": "m"}))[0] == 200
    assert (await call(s, g, "GET", "/props?model=m&autoload=false"))[0] == 200
    assert (await call(s, g, "POST", "/tokenize?autoload=false", body={"model": "m", "content": "hi"}))[0] == 200
    status, text = await call(s, g, "POST", "/v1/chat/completions",
                              body={"model": "m", "stream": True, "messages": [{"role": "user", "content": "Hi"}]})
    assert status == 200 and "Hello" in text and " there" in text and "[DONE]" in text
    assert g.in_flight == 0
    assert [m for m, _p, _a in seen] == ["GET", "POST", "POST", "GET", "POST", "POST"]
    assert ("GET", "/props?model=m&autoload=false", f"Bearer {KEY}") in seen
    assert {(m, p.split("?")[0]) for m, p, _a in seen} <= ALLOWED


@pytest.mark.parametrize("method,path", [
    ("DELETE", "/models?model=org/x-GGUF:Q4_K_M"),  # delete a download
    ("POST", "/models"),  # download anything
    ("GET", "/models/sse"),  # the event stream
    ("GET", "/slots"), ("GET", "/metrics"),
    ("POST", "/slots/0?action=save"),
    ("GET", "/"),  # llama.cpp's own page
    ("POST", "/completion"),
    ("PUT", "/models/load"),
])
async def test_the_rest_is_refused_before_it_reaches_llama_cpp(gate, method: str, path: str) -> None:
    g, s, seen, _ = gate
    status, text = await call(s, g, method, path, body={"model": "org/x-GGUF:Q4_K_M"})
    assert status == 403 and json.loads(text)["error"] == MSG_NOT_ALLOWED
    assert not seen


async def test_the_caller_needs_the_key(gate) -> None:
    g, s, seen, _ = gate
    assert (await call(s, g, "GET", "/models", key=""))[0] == 401
    assert (await call(s, g, "GET", "/models", key="guess"))[0] == 401
    assert (await call(s, g, "GET", "/health", key=""))[0] == 200  # (as llama-server's own /health)
    assert [p for _m, p, _a in seen] == ["/health"]


async def test_pictures_come_as_the_file_itself(gate) -> None:
    """llama-server would fetch a link itself, from this machine's home network."""
    g, s, seen, _ = gate
    for url in ("http://192.168.1.1/admin.png", "https://example.com/cat.png", "file:///etc/passwd"):
        body = {"model": "m", "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": url}}]}]}
        status, _ = await call(s, g, "POST", "/v1/chat/completions", body=body)
        assert status == 400, url
    assert not seen
    picture = "data:image/png;base64,iVBORw0KGgo="
    body = {"model": "m", "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": picture}}]}]}
    assert (await call(s, g, "POST", "/v1/chat/completions", body=body))[0] == 200


async def test_while_llama_cpp_is_down_the_gate_says_so(gate) -> None:
    g, s, seen, target = gate
    target["now"] = None
    assert (await call(s, g, "GET", "/models"))[0] == 503
    assert not seen


async def test_a_machine_that_hangs_up_before_the_answer_begins_is_no_error(gate, caplog) -> None:
    """(While a model is loaded, llama-server answers late; each question given up on by the other
    machine left a page of "Error handling request" in the log.)"""
    g, s, seen, _ = gate
    caplog.set_level(logging.WARNING)
    with pytest.raises(asyncio.TimeoutError):
        async with s.get(f"http://127.0.0.1:{g.port}/props?model=slow", headers={"Authorization": f"Bearer {KEY}"},
                         timeout=aiohttp.ClientTimeout(total=0.1)):
            pass
    await asyncio.sleep(0.6)
    assert len(seen) == 1 and not caplog.records
    assert (await call(s, g, "GET", "/props"))[0] == 200


async def test_the_gate_listens_on_this_machine_only(gate) -> None:
    g, _s, _seen, _ = gate
    assert g._runner is not None and {a[0] for a in g._runner.addresses} == {"127.0.0.1"}


async def test_a_model_too_big_for_this_machine_is_not_loaded_for_another(upstream) -> None:
    """GPT-OSS 120B on the 64 GB Mac mini (2026-12-20): llama.cpp loaded it and stopped partway
    through the answer with "Compute error". The gate asks the app first."""
    url, seen = upstream
    asked: list[str] = []

    async def check(model: str) -> Optional[str]:
        asked.append(model)
        return "GPT-OSS 120B is too big to run on this Mac." if model == "big" else None

    g = RouterGate(lambda: (url, KEY), check_load=check)
    await g.start()
    try:
        async with aiohttp.ClientSession() as s:
            status, text = await call(s, g, "POST", "/models/load", body={"model": "big"})
            assert status == 409 and "too big to run" in json.loads(text)["error"]
            assert (await call(s, g, "POST", "/models/load", body={"model": "small"}))[0] == 200
    finally:
        await g.stop()
    assert asked == ["big", "small"]
    assert [p for _m, p, _a in seen] == ["/models/load"]  # only the small one reached llama.cpp
