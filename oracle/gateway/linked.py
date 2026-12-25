"""The requests this Oracle passes on to its home's (Oracle 3.0, docs/dev/SYNC.md).

While this machine shows the chats of another one (``oracle.sync.HomeSync.link``), the gateway
answers the requests about chats, projects, artifacts, memory, lessons, reminders, work folders
and the models that answer them with what the home's Oracle answers (``forward``). Everything
about this machine itself (settings, llama.cpp, downloads, updates, machines, voice, screen
control, devices) is still answered here.

The request has passed this gateway's own checks first (pairing, CSRF, screen-control lock), so a
device paired with this machine reaches the home's chats through it, and nothing else does.
Over there it counts as a paired device: the one the home made for this machine.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import re
from typing import Any, Optional

import aiohttp
from aiohttp import web
from yarl import URL

from oracle.gateway.auth import for_log, read_body
from oracle.gateway.proxy import LARGE_BODY, UPSTREAM_TIMEOUT, _has_dot_segments
from oracle.schema import UserError

log = logging.getLogger(__name__)

HOPS_HEADER = "X-Oracle-Hops"  # how many Oracles a request has passed on the way (a chain of homes)
MAX_HOPS = 3
MAX_BODY = 66 * 1024 * 1024

# Paths whose requests the home answers (all methods), by their beginning.
_SHARED_PREFIXES = ("/api/chats", "/api/projects", "/api/artifacts", "/api/lessons", "/api/memory",
                    "/api/reminders", "/api/workfolders", "/api/jobs", "/api/approvals", "/api/programs")
# Of the models: the list and what changes the model that answers (the home's). Finding,
# downloading and rescanning models stay here: they are this machine's files (the home sees this
# machine's models through the machine link when this machine lends itself to it).
_SHARED_MODEL_ROUTES = frozenset({
    ("GET", "/api/models"), ("DELETE", "/api/models"), ("POST", "/api/models/select"),
    ("POST", "/api/models/unload"), ("POST", "/api/models/reload"), ("POST", "/api/models/settings"),
    ("POST", "/api/models/context"),
})
_REQUEST_HEADERS = frozenset({
    "accept", "accept-language", "content-type", "cache-control", "if-none-match", "if-modified-since",
    "range", "if-range", "last-event-id",
})
_DROPPED_RESPONSE_HEADERS = frozenset({
    "connection", "keep-alive", "transfer-encoding", "content-length", "set-cookie", "server", "date",
})
# Headers of the home's answer that this gateway's own defaults must not replace (an artifact's
# preview and a project file come with the strictest policy there; see server._on_prepare).
KEPT_HEADERS = ("Content-Security-Policy", "X-Frame-Options", "Cross-Origin-Opener-Policy", "Cache-Control")
# Set on a forwarded request: the home's values of KEPT_HEADERS.
FORWARDED: Any = web.RequestKey("oracle_forwarded", dict) if hasattr(web, "RequestKey") else "oracle_forwarded"
_HOPS_RE = re.compile(r"^[0-9]{1,2}$")

MSG_LOOP = ("Your machines pass this request around in a circle: each one is set to show another one's chats. "
            "On the machine that should keep the chats, set “Show the chats of” to “This machine”.")


def shared(method: str, path: str) -> bool:
    """Whether the home answers this request (while this machine shows its chats)."""
    if (method, path) in _SHARED_MODEL_ROUTES:
        return True
    return any(path == p or path.startswith(p + "/") for p in _SHARED_PREFIXES)


def where_models_run(models: Any, link: Any) -> Any:
    """The home's model list (``GET /api/models``) as this machine sees it (Oracle 3.1.1): each
    model gets ``where``, the machine it runs on as seen from here (``{"id": key, "name"}``), or
    None for this machine's own. Over there the home's models are its own and this machine's are
    another machine's; without this the home's were shown as "This PC" here, and this machine's
    under its own name."""
    if not isinstance(models, list):
        return models
    from oracle.engines import machine_key  # (here: oracle.engines imports much of Oracle)

    home = {"id": machine_key(getattr(link, "id", "")), "name": getattr(link, "name", "") or "Another machine"}
    me = machine_key(getattr(link, "me", "") or "")
    for m in models:
        if not isinstance(m, dict):
            continue
        mc = m.get("machine") if m.get("source") == "machine" and isinstance(m.get("machine"), dict) else None
        if mc is None:
            m["where"] = dict(home)
        elif me and mc.get("id") == me:
            m["where"] = None
        else:
            m["where"] = mc
    return models


def hops(request: web.BaseRequest) -> int:
    value = request.headers.get(HOPS_HEADER, "")
    return int(value) if _HOPS_RE.match(value) else 0


class Forwarder:
    """Passes requests on to the home (one connection pool, opened when first needed)."""

    def __init__(self) -> None:
        self._session: Optional[aiohttp.ClientSession] = None

    def _client(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            # trust_env=False: never through a system proxy (the relay is on 127.0.0.1).
            self._session = aiohttp.ClientSession(timeout=UPSTREAM_TIMEOUT, auto_decompress=False, trust_env=False,
                                                  connector=aiohttp.TCPConnector(limit=64))
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    async def forward(self, request: web.Request, link: Any, *, on_down: Any = None) -> web.StreamResponse:
        """The home's answer to ``request``, streamed (a reply being written, live events)."""
        n = hops(request)
        if n >= MAX_HOPS:
            raise UserError(MSG_LOOP, 508)
        raw = request.rel_url.raw_path
        if not raw.startswith("/api/") or _has_dot_segments(raw) or "\\" in raw:
            raise UserError("That address isn't allowed.", 400)
        qs = request.rel_url.raw_query_string
        url = URL(link.url.rstrip("/") + raw + (f"?{qs}" if qs else ""), encoded=True)
        headers = {k: v for k, v in request.headers.items() if k.lower() in _REQUEST_HEADERS}
        headers.update(link.headers())
        headers[HOPS_HEADER] = str(n + 1)
        headers["Accept-Encoding"] = "identity"
        body = await read_body(request, MAX_BODY)
        try:
            data: Any = io.BytesIO(body) if len(body) > LARGE_BODY else (body or None)
            upstream = await self._client().request(request.method, url, headers=headers, data=data,
                                                    allow_redirects=False)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            log.info("the home didn't answer %s %s: %s", request.method, for_log(request.path), exc)
            if on_down is not None:
                on_down()
            raise UserError(f"{link.name} can't be reached right now. Try again in a moment.", 503) from exc
        if request.method == "GET" and raw == "/api/models" and upstream.status == 200:
            return await self._models(upstream, link)
        complete = False
        try:
            resp = web.StreamResponse(status=upstream.status, reason=upstream.reason or None)
            for k, v in upstream.headers.items():
                if k.lower() not in _DROPPED_RESPONSE_HEADERS:
                    resp.headers.add(k, v)
            request[FORWARDED] = {k: upstream.headers[k] for k in KEPT_HEADERS if k in upstream.headers}
            try:
                await resp.prepare(request)  # (the other side may be gone by now, too)
                async for chunk in upstream.content.iter_any():
                    await resp.write(chunk)
                await resp.write_eof()
                complete = True
            except ConnectionError:
                log.debug("the client went away during %s %s", request.method, for_log(request.path))
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                log.info("the home's answer broke off for %s %s: %s", request.method, for_log(request.path), exc)
                resp.force_close()
            return resp
        finally:
            if complete:
                upstream.release()
            else:
                upstream.close()

    async def _models(self, upstream: aiohttp.ClientResponse, link: Any) -> web.Response:
        """The home's model list, each model marked with where it runs as seen from here."""
        try:
            raw = await upstream.read()
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise UserError(f"{link.name} can't be reached right now. Try again in a moment.", 503) from exc
        finally:
            upstream.release()
        try:
            data = json.loads(raw.decode("utf-8")) if upstream.headers.get("Content-Encoding", "identity") == "identity" else None
        except (UnicodeDecodeError, ValueError):
            data = None
        if data is None:  # (not what Oracle answers: passed on as it is)
            return web.Response(body=raw, status=upstream.status,
                                content_type=upstream.content_type or "application/json")
        if isinstance(data, dict) and isinstance(data.get("models"), list):
            where_models_run(data["models"], link)
        else:
            where_models_run(data, link)
        return web.json_response(data, headers={"Cache-Control": "no-store"})
