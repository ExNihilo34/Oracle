"""This Oracle's chats and projects as the user's other machines see them (Oracle 3.0).

A paired machine's Oracle can show the chats, projects, artifacts and memory of this one instead
of its own (Settings → Machines on that machine, docs/dev/SYNC.md). Its requests come through a
sealed tunnel (``oracle.cluster``, service "home") and end at this gate on 127.0.0.1, which passes
them on to this Oracle's own gateway as requests of a paired device: never as this machine's own.

* The gate adds ``X-Forwarded-For`` (a request through a proxy is never "this PC" to the
  gateway, whatever else it says) and replaces ``Host``, so local trust can't be had through it.
* The caller must send the token of a paired device: the one this machine made for that machine
  (sealed in the signed status answer, so only that machine can read it). Without one, the
  gateway answers 401 like it does to any stranger.
* Only ``/api/`` passes, without pairing, signing out or managing devices; the gateway's own
  rules for paired devices apply to everything else (no pairing codes, no remote-access changes,
  no screen control set-up...).
* Answers are streamed as they come, so a reply being written and the live events arrive on the
  other machine as fast as on a phone.
"""

from __future__ import annotations

import asyncio
import io
import logging
from collections.abc import Callable
from typing import Any, Optional

import aiohttp
from aiohttp import web
from yarl import URL

from oracle.gateway.auth import error_middleware, for_log, json_error, read_body
from oracle.gateway.proxy import LARGE_BODY, UPSTREAM_TIMEOUT, _has_dot_segments
from oracle.schema import UserError

log = logging.getLogger(__name__)

MAX_BODY = 66 * 1024 * 1024  # (the gateway's own limit for a message with pictures)
# The host name the gateway sees for requests through the gate: not a local one, and without
# the gateway's port, so neither local trust nor the DNS-rebinding refusal applies.
GATE_HOST = "linked-oracle.invalid"
# Never through the gate: pairing, signing out (that would forget the device) and the devices.
REFUSED = ("/api/pair", "/api/logout", "/api/devices", "/api/auth")
REQUEST_HEADERS = frozenset({
    "accept", "accept-language", "content-type", "cache-control", "if-none-match", "if-modified-since",
    "range", "if-range", "last-event-id", "authorization", "x-oracle-hops",
})
RESPONSE_HEADERS_DROPPED = frozenset({
    "connection", "keep-alive", "transfer-encoding", "content-length", "set-cookie", "server", "date",
})

MSG_NOT_ALLOWED = "Your other machines can use the chats here, but not that."
MSG_NOT_SHARED = "This machine doesn't share its chats any more."
MSG_DOWN = "Oracle on this machine didn't answer. Try again in a moment."


def allowed(method: str, path: str) -> bool:
    """Whether a request of another machine's may pass the gate."""
    if not path.startswith("/api/") or _has_dot_segments(path) or "\\" in path:
        return False
    return not any(path == p or path.startswith(p + "/") for p in REFUSED)


class HomeGate:
    """The gate: ``start()`` listens on 127.0.0.1 (``port``); ``gateway()`` says on which port of
    127.0.0.1 this Oracle's own gateway is (0 while it isn't up)."""

    def __init__(self, gateway: Callable[[], int], sharing: Callable[[], bool] = lambda: True) -> None:
        self._gateway = gateway
        self._sharing = sharing  # Settings → Machines → "Share this machine's chats" is on
        self._runner: Optional[web.AppRunner] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self.port = 0

    async def start(self) -> None:
        if self._runner is not None:
            return
        app = web.Application(middlewares=[error_middleware], client_max_size=MAX_BODY)
        app.router.add_route("*", "/{tail:.*}", self._handle)
        runner = web.AppRunner(app, access_log=None, handle_signals=False)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        if not runner.addresses:
            await runner.cleanup()
            raise OSError("the gate for the chats didn't get a port")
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
            self._session = aiohttp.ClientSession(timeout=UPSTREAM_TIMEOUT, auto_decompress=False, trust_env=False,
                                                  connector=aiohttp.TCPConnector(limit=64))
        return self._session

    async def _handle(self, request: web.Request) -> web.StreamResponse:
        path = request.rel_url.path
        if not allowed(request.method, path):
            log.info("refused %s %s from another machine's Oracle", request.method, for_log(path))
            return json_error(403, MSG_NOT_ALLOWED)
        if not self._sharing():
            return json_error(403, MSG_NOT_SHARED)
        port = self._gateway()
        if not port:
            raise UserError(MSG_DOWN, 503)
        raw = request.rel_url.raw_path
        qs = request.rel_url.raw_query_string
        url = URL(f"http://127.0.0.1:{port}{raw}" + (f"?{qs}" if qs else ""), encoded=True)
        headers = {k: v for k, v in request.headers.items() if k.lower() in REQUEST_HEADERS}
        headers["Host"] = GATE_HOST
        headers["X-Forwarded-For"] = "linked-oracle"
        headers["Accept-Encoding"] = "identity"
        body = await read_body(request, MAX_BODY)
        try:
            data: Any = io.BytesIO(body) if len(body) > LARGE_BODY else (body or None)
            upstream = await self._client().request(request.method, url, headers=headers, data=data,
                                                    allow_redirects=False)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            log.warning("Oracle unreachable for another machine's %s %s: %s", request.method, for_log(path), exc)
            raise UserError(MSG_DOWN, 502) from exc
        complete = False
        try:
            resp = web.StreamResponse(status=upstream.status, reason=upstream.reason or None)
            for k, v in upstream.headers.items():
                if k.lower() not in RESPONSE_HEADERS_DROPPED:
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
                log.warning("stream broke for another machine's %s %s: %s", request.method, for_log(path), exc)
                resp.force_close()
            return resp
        finally:
            if complete:
                upstream.release()
            else:
                upstream.close()
