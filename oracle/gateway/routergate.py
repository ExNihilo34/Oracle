"""This machine's llama-server as the machines it lends itself to see it (Oracle 2.9).

A paired machine uses the models here through a sealed tunnel (``oracle.cluster``, service
"router"). The tunnel ends at this gate, on 127.0.0.1, not at llama-server itself: the gate lets
through only what ``oracle.engines.MultiClient`` asks of a machine's models (list them, load and
unload one, read its properties, count tokens, chat) and refuses the rest with 403. So a paired
machine can't download or delete models here, read llama.cpp's slots or metrics, or follow its
event stream. As on ``/v1`` from another device, the pictures in a chat must come as the file
itself (``data:`` addresses): llama-server would fetch a link on its own, from this machine's home
network.

The caller must send llama-server's key (the tunnel gives it to paired machines only, sealed with
their pairing secret), so another program on this machine gains nothing from the gate either.
"""

from __future__ import annotations

import asyncio
import hmac
import io
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Optional

import aiohttp
from aiohttp import web

from oracle.gateway.auth import error_middleware, for_log, json_error, read_body
from oracle.gateway.proxy import (
    LARGE_BODY, MAX_PROXY_BODY, MSG_UPSTREAM_DOWN, MSG_UPSTREAM_UNREACHABLE, UPSTREAM_TIMEOUT, _loads_checked,
    response_headers, upstream_headers, upstream_url,
)
from oracle.schema import UserError

log = logging.getLogger(__name__)

# (method, path) a paired machine may send: what MultiClient sends to another machine.
ALLOWED = frozenset({
    ("GET", "/health"),
    ("GET", "/models"),
    ("POST", "/models/load"),
    ("POST", "/models/unload"),
    ("GET", "/props"),
    ("POST", "/tokenize"),
    ("POST", "/v1/chat/completions"),
    ("POST", "/v1/chat/completions/input_tokens"),
})
# Of those, the ones whose body may name pictures or other media (the media rule applies).
_CHECKED = frozenset({"/v1/chat/completions", "/v1/chat/completions/input_tokens", "/tokenize"})

MSG_NOT_ALLOWED = "Your other machines can use the models here, but not change them."


class RouterGate:
    """The gate: ``start()`` listens on 127.0.0.1 (``port``), ``upstream()`` says where
    llama-server is now ((base URL, key), or None while it isn't running)."""

    def __init__(self, upstream: Callable[[], Optional[tuple[str, str]]],
                 check_load: Optional[Callable[[str], Awaitable[Optional[str]]]] = None) -> None:
        self._upstream = upstream
        # Run before a model loads for another machine: brings presets.ini up to date and says
        # why this machine won't load it (too big for it), or None.
        self._check_load = check_load
        self._runner: Optional[web.AppRunner] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self.port = 0
        # Chats from the other machines being answered now: this machine doesn't switch, unload or
        # restart its llama.cpp under them (App._model_busy, "machine").
        self.in_flight = 0

    async def start(self) -> None:
        if self._runner is not None:
            return
        app = web.Application(middlewares=[error_middleware], client_max_size=MAX_PROXY_BODY)
        app.router.add_route("*", "/{tail:.*}", self._handle)
        runner = web.AppRunner(app, access_log=None, handle_signals=False)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        if not runner.addresses:
            await runner.cleanup()
            raise OSError("the gate for the other machines didn't get a port")
        self.port = int(runner.addresses[0][1])
        self._runner = runner

    async def stop(self) -> None:
        runner, self._runner = self._runner, None
        self.port = 0
        if runner is not None:
            await runner.cleanup()
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    def _client(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            # trust_env=False: never send loopback traffic through a system proxy.
            self._session = aiohttp.ClientSession(timeout=UPSTREAM_TIMEOUT, auto_decompress=False, trust_env=False,
                                                  connector=aiohttp.TCPConnector(limit=32))
        return self._session

    async def _handle(self, request: web.Request) -> web.StreamResponse:
        path = request.rel_url.path
        if (request.method, path) not in ALLOWED:
            log.info("refused %s %s from another machine", request.method, for_log(path))
            return json_error(403, MSG_NOT_ALLOWED)
        target = self._upstream()
        if not target:
            raise UserError(MSG_UPSTREAM_DOWN, 503)
        base_url, key = target
        if path != "/health" and not hmac.compare_digest(
                request.headers.get("Authorization", "").encode(), f"Bearer {key}".encode()):
            return json_error(401, "Invalid API key")
        url = upstream_url(base_url, request)
        body = await read_body(request, MAX_PROXY_BODY)
        if body.strip() and path in _CHECKED:
            # (Only data: addresses: llama-server would fetch a link from this machine's network.)
            if len(body) > LARGE_BODY:
                await asyncio.to_thread(_loads_checked, body, False)
            else:
                _loads_checked(body, False)
        if path == "/models/load" and self._check_load is not None:
            refusal = await self._check_load(_model_of(body))
            if refusal:
                log.info("refused to load a model too big for this machine for another machine")
                return json_error(409, refusal)
        chat = path == "/v1/chat/completions"
        if chat:
            self.in_flight += 1
        try:
            return await self._forward(request, url, key, body)
        finally:
            if chat:
                self.in_flight -= 1

    async def _forward(self, request: web.Request, url: Any, key: str, body: bytes) -> web.StreamResponse:
        path = request.rel_url.path
        try:
            data: Any = io.BytesIO(body) if len(body) > LARGE_BODY else (body or None)
            upstream = await self._client().request(request.method, url, headers=upstream_headers(request, key),
                                                    data=data, allow_redirects=False)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            log.warning("llama-server unreachable for another machine's %s %s: %s", request.method, for_log(path), exc)
            raise UserError(MSG_UPSTREAM_UNREACHABLE, 502) from exc
        complete = False
        try:
            resp = web.StreamResponse(status=upstream.status, reason=upstream.reason or None)
            for k, v in response_headers(upstream):
                resp.headers.add(k, v)
            try:
                await resp.prepare(request)  # (the other side may be gone by now, too)
                async for chunk in upstream.content.iter_any():
                    await resp.write(chunk)
                await resp.write_eof()
                complete = True
            except ConnectionError:
                log.debug("another machine went away during %s %s", request.method, for_log(path))
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                log.warning("llama-server stream broke for another machine's %s %s: %s",
                            request.method, for_log(path), exc)
                resp.force_close()
            return resp
        finally:
            if complete:
                upstream.release()
            else:
                upstream.close()  # (dropping the connection tells llama-server to stop generating)


def _model_of(body: bytes) -> str:
    """The "model" of a /models/load request ("" when it has none)."""
    try:
        obj = json.loads(body or b"{}")
    except ValueError:
        return ""
    model = obj.get("model") if isinstance(obj, dict) else None
    return model if isinstance(model, str) else ""
