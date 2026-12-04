"""Reverse proxies to the llama-server router.

* ``/v1/*`` on the main gateway: the OpenAI-compatible API for paired devices
  and third-party apps. The client's credentials are dropped, Oracle's internal
  key is injected, the JSON ``"model"`` of POST bodies is mapped to a real model
  (``Backend.resolve_model_for_api``) and responses are streamed chunk by chunk.
* The "classic" app (``create_classic_app``): llama.cpp's own Llama Chat UI on a
  loopback-only port. Everything is proxied (``/``, assets, ``/v1/*``,
  ``/models/*``) with the key injected; it needs local trust or a valid cookie,
  and refuses requests other web sites start (``Sec-Fetch-Site``): a plain
  ``<img src=".../props?model=X">`` would otherwise load model X.

While a response streams, the client's authentication is checked again on every
chunk and every few seconds: a device that is removed (or a PC browser after
"Require pairing on this PC too" is turned on) loses the rest of the stream, and the
upstream connection is dropped so llama-server stops generating.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
from typing import Any, Optional
from collections.abc import Callable
from urllib.parse import unquote

import aiohttp
from aiohttp import web
from yarl import URL

from oracle.gateway.auth import (
    AUTH_RESULT, MSG_BAD_JSON, MSG_PAIRING_REQUIRED, Auth, AuthResult, add_security_headers, error_middleware,
    for_log, is_json_request, json_error, read_body,
)
from oracle.schema import Backend, UserError

log = logging.getLogger(__name__)

MAX_PROXY_BODY = 64 * 1024 * 1024  # vision requests carry base64 images
LARGE_BODY = 1024 * 1024
AUTH_RECHECK_SECONDS = 2.0  # how often a quiet stream re-checks that its client may still read it
CLASSIC_UI_PATHS = frozenset({"/", "/index.html"})  # links from other sites may open these

MSG_UPSTREAM_DOWN = ("llama.cpp isn't running right now. Oracle starts it automatically; wait a moment, "
                     "or open Oracle on your PC to see what's wrong.")
MSG_UPSTREAM_UNREACHABLE = "Oracle couldn't reach llama.cpp. It may be restarting; try again in a moment."
MSG_BAD_PATH = "That address isn't allowed."

# Only these client headers reach llama-server (allowlist: Authorization,
# Cookie, X-Api-Key, Origin, forwarding and Tailscale identity headers never do).
FORWARD_REQUEST_HEADERS = frozenset({
    "accept", "accept-language", "content-type", "user-agent", "cache-control", "pragma",
    "if-none-match", "if-modified-since", "if-match", "if-unmodified-since", "range", "if-range",
    "last-event-id",
})
# Never copied from llama-server's responses (hop-by-hop, our own framing,
# cookies, and CORS headers: llama-server echoes any Origin by default).
DROP_RESPONSE_HEADERS = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te",
    "trailer", "transfer-encoding", "upgrade", "content-length", "set-cookie", "set-cookie2", "server",
    "date", "alt-svc", "strict-transport-security", "timing-allow-origin",
})

UPSTREAM_TIMEOUT = aiohttp.ClientTimeout(total=None, connect=10, sock_connect=10, sock_read=None)


class UpstreamClient:
    """Owns the aiohttp client session used to talk to llama-server."""

    def __init__(self) -> None:
        self._session: Optional[aiohttp.ClientSession] = None

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            # trust_env=False: never send loopback traffic through a system proxy.
            self._session = aiohttp.ClientSession(
                timeout=UPSTREAM_TIMEOUT, auto_decompress=False, trust_env=False,
                connector=aiohttp.TCPConnector(limit=64))
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None


UPSTREAM_KEY = web.AppKey("oracle_upstream", UpstreamClient)
STREAMS_KEY = web.AppKey("oracle_streams", set)
AUTH_KEY = web.AppKey("oracle_classic_auth", Auth)  # the Auth of an app (main or classic)


async def _upstream_ctx(app: web.Application):
    client = UpstreamClient()
    app[UPSTREAM_KEY] = client
    yield
    await client.close()


async def cancel_streams(app: web.Application) -> None:
    """on_shutdown: end long-lived responses (SSE, proxied streams) so the
    server can stop promptly."""
    tasks = [t for t in app[STREAMS_KEY] if not t.done()]
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.wait(tasks, timeout=5)


def track_stream(request: web.Request) -> Callable[[], None]:
    """Register the current handler task as a long-lived stream; returns the
    function that unregisters it."""
    streams: set = request.app[STREAMS_KEY]
    task = asyncio.current_task()
    if task is None:
        return lambda: None
    streams.add(task)
    return lambda: streams.discard(task)


def _has_dot_segments(path: str) -> bool:
    for candidate in (path, unquote(path), unquote(unquote(path))):
        if "\\" in candidate or "\x00" in candidate:
            return True
        if any(seg in (".", "..") for seg in candidate.split("/")):
            return True
    return False


def upstream_url(base_url: str, request: web.BaseRequest) -> URL:
    """llama-server URL for this request: same raw path and query string.
    Paths with ``.``/``..`` segments (also percent-encoded) or backslashes are refused."""
    raw_path = request.rel_url.raw_path
    if not raw_path.startswith("/") or _has_dot_segments(raw_path):
        raise UserError(MSG_BAD_PATH, 400)
    qs = request.rel_url.raw_query_string
    return URL(base_url.rstrip("/") + raw_path + (f"?{qs}" if qs else ""), encoded=True)


def upstream_headers(request: web.BaseRequest, api_key: str) -> dict[str, str]:
    headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD_REQUEST_HEADERS}
    headers["Authorization"] = f"Bearer {api_key}"
    headers["Accept-Encoding"] = "identity"
    return headers


def response_headers(upstream: aiohttp.ClientResponse) -> list[tuple[str, str]]:
    out = []
    for k, v in upstream.headers.items():
        lk = k.lower()
        if lk in DROP_RESPONSE_HEADERS or lk.startswith("access-control-"):
            continue
        out.append((k, v))
    return out


def _loads(body: bytes) -> Any:
    try:
        return json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise UserError(MSG_BAD_JSON, 400) from exc


def _dumps(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


async def rewrite_model(backend: Backend, body: bytes) -> bytes:
    """Replace the JSON body's "model" with the router model id the backend
    picks (unknown or missing names -> the current model). Large bodies are
    parsed in a worker thread; the backend is only called on the event loop."""
    big = len(body) > LARGE_BODY
    obj = await asyncio.to_thread(_loads, body) if big else _loads(body)
    if not isinstance(obj, dict):
        return body
    requested = obj.get("model")
    resolved = backend.resolve_model_for_api(requested if isinstance(requested, str) else "")
    if not isinstance(resolved, str) or not resolved or resolved == requested:
        return body
    obj["model"] = resolved
    return await asyncio.to_thread(_dumps, obj) if big else _dumps(obj)


def _auth_check(request: web.Request) -> Callable[[], bool]:
    """A check of whether this client may still read the response, for the
    request's AuthResult (stored by the app's auth middleware). Always yes when
    there is none."""
    auth: Optional[Auth] = request.app.get(AUTH_KEY)
    result: Optional[AuthResult] = request.get(AUTH_RESULT)
    if auth is None or result is None:
        return lambda: True
    return lambda: auth.still_valid(result)


async def _next_chunk(it: Any) -> bytes:
    return await it.__anext__()


async def _copy_body(upstream: aiohttp.ClientResponse, resp: web.StreamResponse,
                     still_allowed: Callable[[], bool]) -> bool:
    """Copy the upstream body to ``resp``. Re-checks ``still_allowed`` before each
    chunk and at least every AUTH_RECHECK_SECONDS while nothing arrives. Returns
    False when the client lost its access (the rest is not sent)."""
    it = upstream.content.iter_any().__aiter__()
    pending: Optional[asyncio.Future] = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(_next_chunk(it))
            done, _ = await asyncio.wait({pending}, timeout=AUTH_RECHECK_SECONDS)
            if not still_allowed():
                return False
            if not done:
                continue
            task, pending = pending, None
            try:
                chunk = task.result()
            except StopAsyncIteration:
                return True
            await resp.write(chunk)
    finally:
        if pending is not None:
            pending.cancel()
            await asyncio.wait({pending}, timeout=5)


async def forward(request: web.Request, backend: Backend, *, rewrite: bool) -> web.StreamResponse:
    """Forward ``request`` to llama-server and stream the answer back."""
    target = backend.upstream()
    if not target:
        raise UserError(MSG_UPSTREAM_DOWN, 503)
    base_url, api_key = target
    url = upstream_url(base_url, request)
    body = await read_body(request, MAX_PROXY_BODY)
    if rewrite and request.method == "POST" and body.strip() and is_json_request(request):
        body = await rewrite_model(backend, body)
    still_allowed = _auth_check(request)
    session = request.app[UPSTREAM_KEY].session()
    untrack = track_stream(request)
    try:
        try:
            # Large bodies (images) go out in chunks so the event loop isn't blocked.
            data: Any = io.BytesIO(body) if len(body) > LARGE_BODY else (body or None)
            upstream = await session.request(request.method, url, headers=upstream_headers(request, api_key),
                                             data=data, allow_redirects=False)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            log.warning("llama-server unreachable for %s %s: %s", request.method, for_log(request.path), exc)
            raise UserError(MSG_UPSTREAM_UNREACHABLE, 502) from exc
        complete = False
        try:
            resp = web.StreamResponse(status=upstream.status, reason=upstream.reason or None)
            for k, v in response_headers(upstream):
                resp.headers.add(k, v)
            await resp.prepare(request)
            try:
                if await _copy_body(upstream, resp, still_allowed):
                    await resp.write_eof()
                    complete = True
                else:
                    log.info("Stopped sending %s %s: the device was removed or signed out",
                             request.method, for_log(request.path))
                    resp.force_close()
            except ConnectionError:
                log.debug("Client went away during %s %s", request.method, for_log(request.path))
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                log.warning("llama-server stream broke for %s %s: %s", request.method, for_log(request.path), exc)
                resp.force_close()
            return resp
        finally:
            if complete:
                upstream.release()
            else:
                # Dropping the connection tells llama-server to stop generating.
                upstream.close()
    finally:
        untrack()


def v1_handler(backend: Backend) -> Callable[[web.Request], Any]:
    """Handler for ``/v1/*`` on the main gateway (auth is done by its middleware)."""

    async def handle(request: web.Request) -> web.StreamResponse:
        return await forward(request, backend, rewrite=True)

    return handle


def setup_upstream(app: web.Application) -> None:
    """Give an app an upstream client session and stream tracking."""
    app[STREAMS_KEY] = set()
    app.cleanup_ctx.append(_upstream_ctx)
    app.on_shutdown.append(cancel_streams)


# ---------------------------------------------------------------------------
# Classic Llama Chat UI
# ---------------------------------------------------------------------------

@web.middleware
async def _classic_auth(request: web.Request, handler: Callable) -> web.StreamResponse:
    auth = request.app[AUTH_KEY]
    auth.check_host(request)  # DNS rebinding
    result = auth.authenticate(request)
    if result.kind not in ("local", "cookie") or result.api_only:
        raise UserError(MSG_PAIRING_REQUIRED, 401)
    request[AUTH_RESULT] = result  # forward() re-checks it while streaming
    # Same-origin rule for anything that changes state, and nothing other sites
    # start except a link to the UI (router GETs such as /props?model=X load
    # models). llama.cpp's UI decides its own content types, so JSON isn't
    # required here.
    auth.check_csrf(request, result, require_json=False, ui_paths=CLASSIC_UI_PATHS)
    auth.touch(result, request)
    return await handler(request)


async def _classic_headers(request: web.Request, response: web.StreamResponse) -> None:
    # No CSP here: llama.cpp's UI brings its own needs (and its own headers).
    add_security_headers(response, csp=False)


def create_classic_app(backend: Backend, *, auth: Auth) -> web.Application:
    """The loopback-only proxy for llama.cpp's own UI (port 8485 by default).
    Bind it to 127.0.0.1 only."""
    app = web.Application(middlewares=[error_middleware, _classic_auth], client_max_size=MAX_PROXY_BODY)
    app[AUTH_KEY] = auth
    setup_upstream(app)
    app.on_response_prepare.append(_classic_headers)

    async def handle(request: web.Request) -> web.StreamResponse:
        return await forward(request, backend, rewrite=False)

    app.router.add_route("*", "/{tail:.*}", handle)
    return app


__all__ = [
    "MAX_PROXY_BODY", "UpstreamClient", "create_classic_app", "forward", "json_error", "rewrite_model",
    "setup_upstream", "track_stream", "upstream_url", "v1_handler",
]
