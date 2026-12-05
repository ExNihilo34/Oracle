"""The Oracle HTTP gateway: every route of docs/API.md, the web app's static
files, Server-Sent Events, and the ``Gateway`` that binds the listeners.

Security model (docs/ARCHITECTURE.md): the gateway listens on 127.0.0.1 (plus
extra hosts in "Home Wi-Fi only" mode). Requests from this PC are trusted
("local trust") unless Settings → "Require pairing on this PC too" is on; every other
device pairs once and then sends its token as a cookie or Bearer header. See
``oracle.gateway.auth`` for the rules.

Some actions decide what runs on the PC and who can reach it. Only the PC
itself (``AuthResult.from_pc``) may do them, never a paired device: making
pairing codes, managing other devices, remote access, installing llama.cpp and
the settings in ``PC_ONLY_SETTINGS`` (plus adding model folders). API keys
(devices of kind "api") may only use ``/v1``.
"""

from __future__ import annotations

import asyncio
import copy
import ipaddress
import json
import logging
import math
import os
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from collections.abc import AsyncIterator, Callable
from urllib.parse import urlsplit

import segno
from aiohttp import web

from oracle.gateway import proxy
from oracle.gateway.auth import (
    AUTH_RESULT, DEVICE_KINDS, GENERIC_ERROR, MSG_API_ONLY, MSG_CSRF, MSG_DEVICES_UNREADABLE, MSG_NEED_JSON,
    MSG_PAIRING_REQUIRED, Auth, AuthResult, add_security_headers, error_middleware, for_log, is_json_request,
    json_response, read_json_object, utc_iso,
)
from oracle.schema import BACKENDS, MSG_SETTINGS_STALE, Backend, PairCode, UserError

log = logging.getLogger(__name__)

SSE_PING_SECONDS = 20.0
MAX_JSON_BODY = 1024 * 1024
MAX_SEND_BODY = 66 * 1024 * 1024  # up to 8 images of ≤ 8 MB as data URLs, plus text
MAX_PAIR_BODY = 4 * 1024
SHUTDOWN_TIMEOUT = 5.0
LOOPBACK = "127.0.0.1"

MAX_ID_LENGTH = 512
MAX_TITLE = 500
MAX_PROMPT = 200_000
MAX_CONTENT = 2_000_000
MAX_IMAGES = 8

ROUTE_WEB = "public:web"

_CHAT_ID_RE = re.compile(r"^[a-f0-9]{8,32}$")
_DEVICE_ID_RE = re.compile(r"^[a-f0-9]{8,64}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


@dataclass
class GatewayState:
    backend: Backend
    auth: Auth
    web_dir: Path
    version: str
    port: int

    def local_url(self) -> str:
        return f"http://{LOOPBACK}:{self.port}/"


STATE_KEY = web.AppKey("oracle_gateway", GatewayState)

# Settings a paired device may not change (only the PC itself may): what runs
# on the PC, and who can reach it. Value: how to name it in the error message.
PC_ONLY_SETTINGS = {
    "enginePath": "The llama.cpp program path",
    "engineBackend": "The llama.cpp version",
    "remoteMode": "Remote access",
    "requireLoginOnPC": "“Require pairing on this PC”",
    "startAtLogin": "“Start with Windows”",
}
MSG_PC_ONLY_CODES = ("For your security, pairing codes can only be made on the PC itself: "
                     "open Oracle there, then Settings → Connect iPhone.")
MSG_PC_ONLY_DEVICES = ("For your security, other devices can only be renamed or removed on the PC itself. "
                       "You can sign out this device here.")
MSG_PC_ONLY_REMOTE = "For your security, remote access can only be changed on the PC itself."
MSG_REMOTE_RESOLVE = ("“resolve” must be “replace” (with the “target” the status shows) or “keep-both” "
                      "(without a target), and “mode” must be “tailscale”.")
REMOTE_TARGET_MAX = 300  # characters of a "replace" target (the status never shows more than 200)
MSG_PC_ONLY_ENGINE = "For your security, llama.cpp can only be installed or updated on the PC itself."
MSG_PC_ONLY_FOLDERS = ("For your security, model folders can only be added on the PC itself. "
                       "You can remove folders here.")
MSG_FOLDERS_TYPE = "Model folders must be a list of folder paths."
MSG_PC_ONLY_FILES = ("For your security, the folders of the PC can only be looked through on the PC itself. "
                     "Open Oracle there to choose a folder with your models.")
MSG_FOLDER_PATH_TYPE = "“path” must be the full path of a folder (or empty for the list of drives)."
FOLDER_PATH_MAX = 1024  # characters of a folder path a page may send (oracle.models.MAX_PATH_TEXT)
# More than the backend keeps (oracle.app keeps 50), so every revision it still knows and
# this gateway handed out is known here too.
SETTINGS_REVISIONS_KEPT = 64

# What an API key (device kind "api") may use besides /v1/* and the public routes.
API_KEY_ROUTES = frozenset({("GET", "/api/models"), ("HEAD", "/api/models"), ("POST", "/api/logout")})


def get_auth(app: web.Application) -> Auth:
    """The Auth object of an app made by ``create_app``."""
    return app[STATE_KEY].auth


def require_login_from(backend: Backend) -> Callable[[], bool]:
    """Reads Settings.requireLoginOnPC from the backend on every call."""

    def require_login() -> bool:
        return bool(backend.settings().get("requireLoginOnPC", False))

    return require_login


# ---------------------------------------------------------------------------
# Pairing codes (QR)
# ---------------------------------------------------------------------------


def best_url(urls: object) -> Optional[str]:
    """First usable http(s) URL from ``Backend.remote_urls()``, without a
    trailing slash, query or fragment."""
    if not isinstance(urls, (list, tuple)):
        return None
    for u in urls:
        if not isinstance(u, str) or len(u) > 2000 or _CONTROL_RE.search(u):
            continue
        try:
            parts = urlsplit(u.strip())
            parts.port  # noqa: B018 - validates the port
        except ValueError:
            continue
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            continue
        if parts.username is not None or parts.password is not None:
            continue
        return f"{parts.scheme.lower()}://{parts.netloc}{parts.path.rstrip('/')}"
    return None


def make_pair_code(auth: Auth, urls: object, local_url: str, *, api_only: bool = False,
                   minted_by: Optional[str] = None) -> PairCode:
    """A new pairing code with its QR code. The QR encodes
    ``<best URL>/#pair=ABCD-EFGH`` (the local URL when there is no remote one).
    ``api_only``: the code makes an API key for another app (``/v1`` only)."""
    code, expires = auth.new_pair_code(api_only=api_only, minted_by=minted_by)
    base = best_url(urls) or local_url.rstrip("/")
    url = f"{base}/#pair={code}"
    qr = segno.make_qr(url, error="m").png_data_uri(scale=8, border=2)
    return {"code": code, "expiresAt": utc_iso(expires), "url": url, "qr": qr, "serverUrl": base}


# ---------------------------------------------------------------------------
# Static web app
# ---------------------------------------------------------------------------

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".map": "application/json",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".wasm": "application/wasm",
}
_NO_CACHE_FILES = {"index.html", "sw.js", "manifest.webmanifest"}
_CACHEABLE_DIRS = ("assets", "icons")
_BAD_SEGMENT_RE = re.compile(r'[\\:*?"<>|\x00-\x1f\x7f]')
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
                 *(f"{dev}{n}" for dev in ("COM", "LPT") for n in "0123456789\u00b9\u00b2\u00b3")}


def safe_segments(path: str) -> Optional[list[str]]:
    """Split a decoded URL path into safe file-name segments, or None for
    anything that could escape the web folder or confuse Windows: ``..``,
    ``.``, hidden files, backslashes, drive letters / streams (``:``),
    reserved device names, trailing dots or spaces, control characters."""
    if len(path) > 1024:
        return None
    segs = [s for s in path.split("/") if s]
    for s in segs:
        if s.startswith(".") or s.endswith((".", " ")) or _BAD_SEGMENT_RE.search(s):
            return None
        if s.split(".")[0].strip().upper() in _WIN_RESERVED:
            return None
    return segs


def _find_file(root: Path, segs: list[str]) -> Optional[Path]:
    """The real path of web_dir/segs if it is a file inside web_dir (symlinks
    resolved), else None. Blocking: call in a thread."""
    try:
        real = Path(os.path.realpath(root.joinpath(*segs)))
    except (OSError, ValueError):
        return None
    if not real.is_relative_to(root):
        return None
    try:
        return real if real.is_file() else None
    except OSError:
        return None


async def _serve_static(request: web.Request) -> web.StreamResponse:
    state = request.app[STATE_KEY]
    segs = safe_segments(request.path)
    if segs is None:
        raise UserError("Not found.", 404)
    if not segs:
        segs = ["index.html"]
    found = await asyncio.to_thread(_find_file, state.web_dir, segs)
    if found is None:
        if segs[0] in _CACHEABLE_DIRS:
            raise UserError("Not found.", 404)
        # Single-page app: unknown paths show the app, which routes itself.
        segs = ["index.html"]
        found = await asyncio.to_thread(_find_file, state.web_dir, segs)
        if found is None:
            raise UserError("Oracle's web app files are missing. Reinstall Oracle to fix this.", 500)
    if segs[-1] in _NO_CACHE_FILES and len(segs) == 1:
        cache = "no-cache"
    elif segs[0] in _CACHEABLE_DIRS:
        cache = "public, max-age=3600"
    else:
        cache = "no-cache"
    ctype = _CONTENT_TYPES.get(found.suffix.lower(), "application/octet-stream")
    return web.FileResponse(found, headers={"Content-Type": ctype, "Cache-Control": cache})


# ---------------------------------------------------------------------------
# Middleware and response hooks
# ---------------------------------------------------------------------------


def _api_key_allowed(request: web.Request, route_name: str) -> bool:
    return (route_name.startswith("public:") or request.path.startswith("/v1/")
            or (request.method, request.path) in API_KEY_ROUTES)


def _require_pc(r: AuthResult, message: str) -> None:
    """403 unless the request comes from the PC itself."""
    if not r.from_pc:
        raise UserError(message, 403)


def _remote_resolve(body: dict[str, Any], mode: object) -> tuple[str, str]:
    """(how, target) of a ``POST /api/remote`` that settles a Tailscale conflict:
    ``{"mode":"tailscale","resolve":"replace","target":"<what is shared there now>"}`` or
    ``{"mode":"tailscale","resolve":"keep-both"}``. Anything else is a 400."""
    how = body.get("resolve")
    target = body.get("target")
    ok = mode == "tailscale" and isinstance(how, str) and how in ("replace", "keep-both")
    if ok and how == "replace":
        ok = (isinstance(target, str) and 0 < len(target) <= REMOTE_TARGET_MAX and target == target.strip()
              and not _CONTROL_RE.search(target))
    elif ok:
        ok = "target" not in body
    if not ok:
        raise UserError(MSG_REMOTE_RESOLVE, 400)
    return how, target if isinstance(target, str) else ""  # type: ignore[return-value]


@web.middleware
async def _auth_middleware(request: web.Request, handler: Callable) -> web.StreamResponse:
    auth = request.app[STATE_KEY].auth
    auth.check_host(request)  # DNS rebinding: refused everywhere, the web app included
    result = auth.authenticate(request)
    request[AUTH_RESULT] = result
    name = request.match_info.route.name or ""
    if name == ROUTE_WEB:
        return await handler(request)  # the web app itself is public
    if result.ok:
        auth.check_csrf(request, result, require_json=True,
                        allow_no_origin=request.path.startswith("/v1/"))
        if result.api_only and not _api_key_allowed(request, name):
            raise UserError(MSG_API_ONLY, 403)
        auth.touch(result, request)
    elif not name.startswith("public:"):
        raise UserError(MSG_PAIRING_REQUIRED, 401)
    elif auth.origin_matches(request) is False:
        raise UserError(MSG_CSRF, 403)
    return await handler(request)


async def _on_prepare(request: web.Request, response: web.StreamResponse) -> None:
    add_security_headers(response, csp=True)
    path = request.path
    if path.startswith(("/api/", "/v1/")) or path in ("/api", "/v1"):
        response.headers.setdefault("Cache-Control", "no-store")


async def _on_cleanup(app: web.Application) -> None:
    await app[STATE_KEY].auth.close()


# ---------------------------------------------------------------------------
# Server-Sent Events
# ---------------------------------------------------------------------------

SSE_HEADERS = {"Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-cache",
               "X-Accel-Buffering": "no"}


# Kept out of SSE lines: some clients (Foundation's AsyncLineSequence in the 1.0.0 iPhone app)
# end a line at these characters, and json.dumps(ensure_ascii=False) writes them raw.
_LINE_BREAKS = {0x85: "\\u0085", 0x2028: "\\u2028", 0x2029: "\\u2029"}


def _json_bytes(value: Any) -> bytes:
    """``value`` as one line of JSON for an event stream."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).translate(_LINE_BREAKS).encode("utf-8")


async def _next(it: AsyncIterator[Any]) -> Any:
    return await it.__anext__()


async def _pump(request: web.Request, resp: web.StreamResponse, items: Any,
                encode: Callable[[Any], bytes], on_error: Optional[Callable[[str], bytes]] = None) -> None:
    """Copy ``items`` to an SSE response. Sends a ``: ping`` comment whenever
    nothing happened for SSE_PING_SECONDS, ends when the source ends, the
    client goes away or the client's device is revoked. Only asks the source
    for the next item after the previous one was written (backpressure)."""
    auth = request.app[STATE_KEY].auth
    result: AuthResult = request[AUTH_RESULT]
    it = items.__aiter__()
    pending: Optional[asyncio.Task] = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(_next(it))
            done, _ = await asyncio.wait({pending}, timeout=SSE_PING_SECONDS)
            if not auth.still_valid(result):
                break
            if not done:
                await resp.write(b": ping\n\n")
                continue
            task, pending = pending, None
            if task.cancelled():
                break
            try:
                data = encode(task.result())
            except StopAsyncIteration:
                break
            except UserError as exc:
                if on_error is not None:
                    await resp.write(on_error(exc.message))
                break
            except Exception:
                log.exception("Event stream failed for %s", for_log(request.path))
                if on_error is not None:
                    await resp.write(on_error(GENERIC_ERROR))
                break
            if data:
                await resp.write(data)
    except ConnectionError:
        pass  # the client went away
    finally:
        if pending is not None:
            pending.cancel()
            await asyncio.wait({pending}, timeout=5)
        aclose = getattr(it, "aclose", None)
        if aclose is not None:
            try:
                await aclose()
            except Exception:  # pragma: no cover - defensive
                log.debug("Closing an event source failed", exc_info=True)


async def _sse_response(request: web.Request) -> web.StreamResponse:
    resp = web.StreamResponse(status=200, headers=SSE_HEADERS)
    await resp.prepare(request)
    return resp


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def _opt_str(body: dict[str, Any], key: str, max_len: int) -> Optional[str]:
    value = body.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise UserError(f"“{key}” must be text.", 400)
    if len(value) > max_len:
        raise UserError(f"“{key}” is too long.", 400)
    return value


def _check_id(value: object, what: str = "model") -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_ID_LENGTH or _CONTROL_RE.search(value):
        raise UserError(f"Choose a {what} first.", 400)
    return value.strip()


def _chat_id(request: web.Request) -> str:
    chat_id = request.match_info.get("id", "")
    if not _CHAT_ID_RE.match(chat_id):
        raise UserError("That chat doesn't exist (it may have been deleted).", 404)
    return chat_id


def _device_id(request: web.Request) -> str:
    dev_id = request.query.get("id", "")
    if not _DEVICE_ID_RE.match(dev_id):
        raise UserError("That device isn't paired any more.", 404)
    return dev_id


def _int_query(request: web.Request, key: str, default: int, lo: int, hi: int) -> int:
    raw = request.query.get(key)
    if raw is None or raw == "":
        return default
    if not re.fullmatch(r"\d{1,9}", raw):
        raise UserError(f"“{key}” must be a whole number.", 400)
    return max(lo, min(hi, int(raw)))


def _number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _folder_set(folders: object) -> set[str]:
    return {f.strip() for f in folders if isinstance(f, str)} if isinstance(folders, list) else set()


def _check_folders_not_added(new: object, current: object, loaded: object = None) -> None:
    """For paired devices: model folders may be removed but not added. A folder
    is something the PC opens and reads, and a network path (``\\\\host\\share``)
    would make Windows sign in to that host with the user's credentials. The
    check is purely by text: nothing is opened before it passes.

    ``loaded``: the folders as the device's page loaded them, when that was an
    older revision. Folders it still lists that were removed on the PC since
    then are not something it added: it gets "reload the page" (409)."""
    if not isinstance(new, list) or not all(isinstance(f, str) for f in new):
        raise UserError(MSG_FOLDERS_TYPE, 400)
    added = {f.strip() for f in new if f.strip()} - _folder_set(current)
    if not added:
        return
    if loaded is not None and added <= _folder_set(loaded):
        raise UserError(MSG_SETTINGS_STALE, 409)
    raise UserError(MSG_PC_ONLY_FOLDERS, 403)


class SettingsHistory:
    """The settings as they were at each recent revision this gateway handed out
    (GET and PUT /api/settings are the only ways a page gets them). A page sends
    its revision back with the whole Settings object, and the backend applies
    only the fields that differ from the settings at that revision; the checks
    for paired devices need those same settings."""

    def __init__(self, keep: int = SETTINGS_REVISIONS_KEPT):
        self._keep = keep
        self._snaps: OrderedDict[int, dict[str, Any]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._snaps)

    def note(self, settings: object) -> None:
        """Remember settings that are about to be handed out (with their "revision")."""
        if not isinstance(settings, dict):
            return
        rev = settings.get("revision")
        if not isinstance(rev, int) or isinstance(rev, bool) or rev in self._snaps:
            return
        self._snaps[rev] = {k: copy.deepcopy(v) for k, v in settings.items() if k != "revision"}
        while len(self._snaps) > self._keep:
            self._snaps.popitem(last=False)

    def at(self, revision: object) -> Optional[dict[str, Any]]:
        """The settings at that revision, or None if it is unknown (or not a revision)."""
        if not isinstance(revision, int) or isinstance(revision, bool):
            return None
        return self._snaps.get(revision)


_SETTING_RULES: dict[str, tuple[Callable[[Any], bool], str]] = {
    "contextSize": (lambda v: isinstance(v, int) and not isinstance(v, bool) and -1 <= v <= 10_000_000,
                    "a whole number (0 = Auto, -1 = maximum)"),
    "gpuLayers": (lambda v: isinstance(v, str) and re.fullmatch(r"|auto|all|\d{1,5}", v) is not None,
                  "Auto, All or a number"),
    "thinking": (lambda v: v in ("", "auto", "on", "off"), "Auto, On or Off"),
    "temperature": (lambda v: _number(v) and 0 <= v <= 10, "a number from 0 to 10"),
    "topP": (lambda v: _number(v) and 0 <= v <= 1, "a number from 0 to 1"),
    "topK": (lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100_000,
             "a whole number from 0 to 100000"),
    "minP": (lambda v: _number(v) and 0 <= v <= 1, "a number from 0 to 1"),
    "presencePenalty": (lambda v: _number(v) and -10 <= v <= 10, "a number from -10 to 10"),
    "vision": (lambda v: isinstance(v, bool), "on or off"),
    "systemPrompt": (lambda v: isinstance(v, str) and len(v) <= MAX_PROMPT, "text"),
}


def clean_model_settings(value: object) -> dict[str, Any]:
    """Validate ModelSettings: known keys with the right types only; unknown
    keys and nulls (= "use the default") are dropped."""
    if not isinstance(value, dict):
        raise UserError("The model settings couldn't be read.", 400)
    out: dict[str, Any] = {}
    for key, v in value.items():
        rule = _SETTING_RULES.get(key)
        if rule is None or v is None:
            continue
        ok, what = rule
        if not ok(v):
            raise UserError(f"The setting “{key}” must be {what}.", 400)
        out[key] = v
    return out


# ---------------------------------------------------------------------------
# API handlers
# ---------------------------------------------------------------------------


def _ok(status: int = 200) -> web.Response:
    return json_response({"ok": True}, status=status)


class _Api:
    def __init__(self, state: GatewayState):
        self.state = state
        self.backend = state.backend
        self.auth = state.auth
        self.settings_history = SettingsHistory()

    # -- public ------------------------------------------------------------

    async def ping(self, request: web.Request) -> web.Response:
        return json_response({"app": "oracle", "version": self.state.version})

    async def auth_info(self, request: web.Request) -> web.Response:
        r: AuthResult = request[AUTH_RESULT]
        device = self.auth.devices.public(r.device_id, r.device_id) if r.device_id else None
        return json_response({"authenticated": r.ok, "local": r.from_pc, "device": device,
                              "pairingRequired": not r.ok})

    async def pair(self, request: web.Request) -> web.Response:
        if not is_json_request(request):
            raise UserError(MSG_NEED_JSON, 415)
        body = await read_json_object(request, MAX_PAIR_BODY)
        kind = body.get("kind", "browser")
        if kind not in DEVICE_KINDS:
            raise UserError("“kind” must be browser, app or api.", 400)
        # A browser on this PC gets a token that only works from this PC: its cookie
        # for 127.0.0.1 is sent to every local port, whoever listens there.
        token, device = await self.auth.pair(body.get("code"), body.get("name"), kind,
                                             self.auth.client_ip(request),
                                             from_pc=request[AUTH_RESULT].from_pc)
        resp = json_response({"token": token, "device": device}, headers={"Cache-Control": "no-store"})
        if device.get("kind") == "browser":  # the native app and API keys send the token themselves
            self.auth.set_token_cookie(resp, request, token)
        return resp

    # -- session -----------------------------------------------------------

    async def logout(self, request: web.Request) -> web.Response:
        r: AuthResult = request[AUTH_RESULT]
        if r.device_id:
            await self.auth.devices.revoke(r.device_id)
        resp = _ok()
        self.auth.clear_token_cookie(resp, request)
        return resp

    async def devices(self, request: web.Request) -> web.Response:
        r: AuthResult = request[AUTH_RESULT]
        if self.auth.devices.read_only:  # the list stays empty until Oracle restarts: say why
            raise UserError(MSG_DEVICES_UNREADABLE, 503)
        return json_response(self.auth.devices.list(r.device_id))

    async def rename_device(self, request: web.Request) -> web.Response:
        r: AuthResult = request[AUTH_RESULT]
        dev_id = _device_id(request)
        if dev_id != r.device_id:
            _require_pc(r, MSG_PC_ONLY_DEVICES)
        body = await read_json_object(request, MAX_JSON_BODY)
        name = _opt_str(body, "name", 1000)
        if name is None or not name.strip():
            raise UserError("Type a name for the device.", 400)
        device = await self.auth.devices.rename(dev_id, name)
        device["current"] = dev_id == r.device_id
        return json_response(device)

    async def delete_device(self, request: web.Request) -> web.Response:
        r: AuthResult = request[AUTH_RESULT]
        dev_id = _device_id(request)
        if dev_id != r.device_id:
            _require_pc(r, MSG_PC_ONLY_DEVICES)
        if not await self.auth.devices.revoke(dev_id):
            raise UserError("That device isn't paired any more.", 404)
        resp = _ok()
        if dev_id == r.device_id:
            self.auth.clear_token_cookie(resp, request)
        return resp

    async def pair_code(self, request: web.Request) -> web.Response:
        r: AuthResult = request[AUTH_RESULT]
        # A paired device making codes could keep pairing new devices for itself,
        # and they would stay after it is removed.
        _require_pc(r, MSG_PC_ONLY_CODES)
        body = await read_json_object(request, MAX_JSON_BODY)
        kind = body.get("kind", "browser")
        if kind not in DEVICE_KINDS:
            raise UserError("“kind” must be browser, app or api.", 400)
        try:
            urls = await self.backend.remote_urls()
        except Exception:
            log.warning("Could not get remote URLs for a pairing code", exc_info=True)
            urls = []
        code = make_pair_code(self.auth, urls, self.state.local_url(), api_only=kind == "api",
                              minted_by=r.device_id)
        return json_response(code, headers={"Cache-Control": "no-store"})

    # -- status and events -------------------------------------------------

    async def status(self, request: web.Request) -> web.Response:
        return json_response(self.backend.status())

    async def events(self, request: web.Request) -> web.StreamResponse:
        last = [b""]

        def encode(status: Any) -> bytes:
            data = b"event: status\ndata: " + _json_bytes(status) + b"\n\n"
            if data == last[0]:
                return b""  # nothing changed
            last[0] = data
            return data

        sub = self.backend.subscribe()  # before the first snapshot, so no change is missed
        untrack = proxy.track_stream(request)
        try:
            first = encode(self.backend.status())
            resp = await _sse_response(request)
            try:
                await resp.write(first)
            except ConnectionError:
                return resp
            await _pump(request, resp, sub, encode)
            return resp
        finally:
            untrack()
            try:
                sub.close()
            except Exception:  # pragma: no cover - defensive
                log.debug("Closing a status subscription failed", exc_info=True)

    async def hardware(self, request: web.Request) -> web.Response:
        return json_response(await self.backend.hardware())

    async def logs(self, request: web.Request) -> web.Response:
        source = request.query.get("source", "server")
        if source not in ("server", "app"):
            raise UserError("“source” must be server or app.", 400)
        tail = _int_query(request, "tail", 500, 1, 10_000)
        text = await asyncio.to_thread(self.backend.logs, source, tail)
        return web.Response(text=text if isinstance(text, str) else "", content_type="text/plain",
                            charset="utf-8")

    # -- models ------------------------------------------------------------

    async def models(self, request: web.Request) -> web.Response:
        models = [m for m in await self.backend.models() if isinstance(m, dict)]
        current = next((m.get("id") for m in models if m.get("current")), None)
        if not current:
            current = (self.backend.status().get("model") or {}).get("id") or ""
        models.sort(key=lambda m: (m.get("id") != current, str(m.get("name") or m.get("id") or "").casefold()))
        return json_response({"current": current, "models": models})

    async def select_model(self, request: web.Request) -> web.Response:
        body = await read_json_object(request, MAX_JSON_BODY)
        await self.backend.select_model(_check_id(body.get("id")))
        return _ok(202)

    async def unload_model(self, request: web.Request) -> web.Response:
        await self.backend.unload_model()
        return _ok(202)

    async def model_settings(self, request: web.Request) -> web.Response:
        body = await read_json_object(request, MAX_JSON_BODY)
        model_id = _check_id(body.get("id"))
        settings = clean_model_settings(body.get("settings"))
        return json_response(await self.backend.set_model_settings(model_id, settings))  # type: ignore[arg-type]

    async def rescan(self, request: web.Request) -> web.Response:
        await self.backend.rescan_models()
        return _ok(202)

    # The three routes below read the PC's file system (folder and file names, nothing else):
    # they are for the PC itself only, like everything a paired device must not learn or change.
    async def find_models(self, request: web.Request) -> web.Response:
        _require_pc(request[AUTH_RESULT], MSG_PC_ONLY_FILES)
        return json_response(await self.backend.find_models())

    async def cancel_find_models(self, request: web.Request) -> web.Response:
        _require_pc(request[AUTH_RESULT], MSG_PC_ONLY_FILES)
        await self.backend.cancel_find_models()
        return _ok()

    async def list_folder(self, request: web.Request) -> web.Response:
        _require_pc(request[AUTH_RESULT], MSG_PC_ONLY_FILES)
        body = await read_json_object(request, MAX_JSON_BODY)
        path = body.get("path", "")
        if not isinstance(path, str) or len(path) > FOLDER_PATH_MAX or _CONTROL_RE.search(path):
            raise UserError(MSG_FOLDER_PATH_TYPE, 400)
        return json_response(await self.backend.list_folder(path))

    async def catalog(self, request: web.Request) -> web.Response:
        return json_response(await self.backend.catalog())

    async def download(self, request: web.Request) -> web.Response:
        body = await read_json_object(request, MAX_JSON_BODY)
        await self.backend.download_model(_check_id(body.get("id"), "model to download"))
        return _ok(202)

    async def cancel_download(self, request: web.Request) -> web.Response:
        body = await read_json_object(request, MAX_JSON_BODY)
        await self.backend.cancel_download(_check_id(body.get("id"), "download"))
        return _ok()

    async def delete_model(self, request: web.Request) -> web.Response:
        await self.backend.delete_model(_check_id(request.query.get("id"), "model to delete"))
        return _ok()

    # -- chats -------------------------------------------------------------

    async def chats(self, request: web.Request) -> web.Response:
        return json_response(await self.backend.chats())

    async def create_chat(self, request: web.Request) -> web.Response:
        body = await read_json_object(request, MAX_JSON_BODY)
        title = _opt_str(body, "title", MAX_TITLE) or ""
        prompt = _opt_str(body, "systemPrompt", MAX_PROMPT) or ""
        return json_response(await self.backend.create_chat(title, prompt))

    async def get_chat(self, request: web.Request) -> web.Response:
        return json_response(await self.backend.get_chat(_chat_id(request)))

    async def update_chat(self, request: web.Request) -> web.Response:
        chat_id = _chat_id(request)
        body = await read_json_object(request, MAX_JSON_BODY)
        title = _opt_str(body, "title", MAX_TITLE)
        prompt = _opt_str(body, "systemPrompt", MAX_PROMPT)
        starred = body.get("starred")
        if starred is not None and not isinstance(starred, bool):
            raise UserError("“starred” must be true or false.", 400)
        return json_response(await self.backend.update_chat(chat_id, title=title, system_prompt=prompt,
                                                            starred=starred))

    async def delete_chat(self, request: web.Request) -> web.Response:
        await self.backend.delete_chat(_chat_id(request))
        return _ok()

    async def send(self, request: web.Request) -> web.Response:
        chat_id = _chat_id(request)
        body = await read_json_object(request, MAX_SEND_BODY)
        content = _opt_str(body, "content", MAX_CONTENT) or ""
        images = body.get("images")
        if images is not None:
            if not isinstance(images, list) or not all(isinstance(i, str) for i in images):
                raise UserError("“images” must be a list of pictures.", 400)
            if len(images) > MAX_IMAGES:
                raise UserError(f"You can attach up to {MAX_IMAGES} images to one message.", 400)
        if not content.strip() and not images:
            raise UserError("Type a message or attach an image first.", 400)
        message, assistant_id = await self.backend.send_message(chat_id, content, images or None)
        return json_response({"message": message, "assistantId": assistant_id})

    async def regenerate(self, request: web.Request) -> web.Response:
        return json_response({"assistantId": await self.backend.regenerate(_chat_id(request))})

    async def stop(self, request: web.Request) -> web.Response:
        await self.backend.stop_generation(_chat_id(request))
        return _ok()

    async def chat_stream(self, request: web.Request) -> web.StreamResponse:
        chat_id = _chat_id(request)
        await self.backend.get_chat(chat_id)  # a proper 404 before the stream starts

        def encode(event: Any) -> bytes:
            return b"data: " + _json_bytes(event) + b"\n\n"

        def on_error(message: str) -> bytes:
            return encode({"type": "error", "error": message})

        untrack = proxy.track_stream(request)
        try:
            resp = await _sse_response(request)
            await _pump(request, resp, self.backend.stream_chat(chat_id), encode, on_error)
            return resp
        finally:
            untrack()

    # -- settings, engine, remote -----------------------------------------

    async def get_settings(self, request: web.Request) -> web.Response:
        settings = self.backend.settings()
        self.settings_history.note(settings)
        return json_response(settings)

    async def put_settings(self, request: web.Request) -> web.Response:
        r: AuthResult = request[AUTH_RESULT]
        body = await read_json_object(request, MAX_JSON_BODY)
        if not r.from_pc:
            body = self._check_device_settings(body)
        saved = await self.backend.update_settings(body)  # type: ignore[arg-type]
        self.settings_history.note(saved)
        return json_response(saved)

    def _check_device_settings(self, body: dict[str, Any]) -> dict[str, Any]:
        """What a paired device may not change (``PC_ONLY_SETTINGS``, adding model folders).
        Returns the body to hand to the backend.

        Pages send the whole Settings object back with the "revision" they loaded,
        and the backend applies only the fields that differ from the settings at
        that revision (all of them without a revision, or with the current one).
        So a value the page loaded and sent back unchanged is never refused, even
        when it was changed on the PC since. A PC-only field the page did change
        is refused unless it equals the current value (then nothing changes).

        A body without a revision is checked against the current settings and
        gets their revision. The settings can still change before the backend
        applies it (config.json, unreadable at startup, can be read again at any
        moment); the backend then applies only the fields that differ from what
        was checked here."""
        current: dict[str, Any] = dict(self.backend.settings())
        self.settings_history.note(current)
        rev = body.get("revision")
        if rev is None and current.get("revision") is not None:
            body = {**body, "revision": current["revision"]}
        loaded = current if rev is None or rev == current.get("revision") else self.settings_history.at(rev)
        if loaded is None:  # a revision this gateway never handed out, or long gone: the backend refuses it too
            raise UserError(MSG_SETTINGS_STALE, 409)

        def sent_changed(key: str) -> bool:
            return key in body and (key not in loaded or body[key] != loaded[key])

        for key, label in PC_ONLY_SETTINGS.items():
            if sent_changed(key) and body[key] != current.get(key):
                raise UserError(f"{label} can only be changed on the PC itself.", 403)
        if sent_changed("modelFolders"):
            _check_folders_not_added(body["modelFolders"], current.get("modelFolders"),
                                     None if loaded is current else loaded.get("modelFolders"))
        return body

    async def engine(self, request: web.Request) -> web.Response:
        return json_response(await self.backend.engine())

    async def install_engine(self, request: web.Request) -> web.Response:
        _require_pc(request[AUTH_RESULT], MSG_PC_ONLY_ENGINE)
        body = await read_json_object(request, MAX_JSON_BODY)
        choice = body.get("backend", "auto")
        if choice not in ("auto", *BACKENDS):
            raise UserError("Choose Recommended, CUDA, Vulkan, CPU, HIP or SYCL.", 400)
        await self.backend.install_engine(choice)
        return _ok(202)

    async def restart_server(self, request: web.Request) -> web.Response:
        await self.backend.restart_server()
        return _ok(202)

    async def remote(self, request: web.Request) -> web.Response:
        return json_response(await self.backend.remote_status())

    async def set_remote(self, request: web.Request) -> web.Response:
        body = await read_json_object(request, MAX_JSON_BODY)
        mode = body.get("mode")
        if mode not in ("off", "tailscale", "lan"):
            raise UserError("Choose Off, Tailscale or Home Wi-Fi only.", 400)
        if "resolve" in body or "target" in body:
            # Removing another program's Tailscale share, or sharing Oracle on one more port:
            # only for the person at the PC, also when the mode itself stays as it is.
            _require_pc(request[AUTH_RESULT], MSG_PC_ONLY_REMOTE)
            how, target = _remote_resolve(body, mode)
            return json_response(await self.backend.resolve_remote(how, target))
        if mode != self.backend.settings().get("remoteMode"):
            _require_pc(request[AUTH_RESULT], MSG_PC_ONLY_REMOTE)
        return json_response(await self.backend.set_remote_mode(mode))

    async def not_found(self, request: web.Request) -> web.Response:
        raise UserError("Not found.", 404)


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------


def create_app(backend: Backend, *, port: int, devices_path: Path, web_dir: Path, version: str,
               auth: Optional[Auth] = None, clock: Callable[[], float] = time.time) -> web.Application:
    """The main gateway app: API, ``/v1`` proxy and the web app.

    ``auth`` lets the main and classic apps share one Auth (the Gateway does
    this); by default a new one is made from ``devices_path`` and ``clock``."""
    if auth is None:
        auth = Auth(Path(devices_path), require_login=require_login_from(backend), clock=clock)
    state = GatewayState(backend=backend, auth=auth, web_dir=Path(os.path.realpath(web_dir)),
                         version=version, port=int(port))
    app = web.Application(middlewares=[error_middleware, _auth_middleware], client_max_size=MAX_SEND_BODY)
    app[STATE_KEY] = state
    app[proxy.AUTH_KEY] = auth  # lets the /v1 proxy end streams of revoked devices
    proxy.setup_upstream(app)
    app.on_response_prepare.append(_on_prepare)
    app.on_cleanup.append(_on_cleanup)

    api = _Api(state)
    r = app.router
    r.add_get("/api/ping", api.ping, name="public:ping")
    r.add_get("/api/auth", api.auth_info, name="public:auth")
    r.add_post("/api/pair", api.pair, name="public:pair")

    r.add_post("/api/logout", api.logout)
    r.add_get("/api/devices", api.devices)
    r.add_patch("/api/devices", api.rename_device)
    r.add_delete("/api/devices", api.delete_device)
    r.add_post("/api/devices/pair-code", api.pair_code)

    r.add_get("/api/status", api.status)
    r.add_get("/api/events", api.events, allow_head=False)
    r.add_get("/api/hardware", api.hardware)
    r.add_get("/api/logs", api.logs)

    r.add_get("/api/models", api.models)
    r.add_delete("/api/models", api.delete_model)
    r.add_post("/api/models/select", api.select_model)
    r.add_post("/api/models/unload", api.unload_model)
    r.add_post("/api/models/settings", api.model_settings)
    r.add_post("/api/models/rescan", api.rescan)
    r.add_post("/api/models/find", api.find_models)
    r.add_post("/api/models/find/cancel", api.cancel_find_models)
    r.add_post("/api/folders/list", api.list_folder)
    r.add_post("/api/models/download", api.download)
    r.add_post("/api/models/download/cancel", api.cancel_download)
    r.add_get("/api/catalog", api.catalog)

    r.add_get("/api/chats", api.chats)
    r.add_post("/api/chats", api.create_chat)
    r.add_get("/api/chats/{id}", api.get_chat)
    r.add_patch("/api/chats/{id}", api.update_chat)
    r.add_delete("/api/chats/{id}", api.delete_chat)
    r.add_post("/api/chats/{id}/send", api.send)
    r.add_post("/api/chats/{id}/regenerate", api.regenerate)
    r.add_post("/api/chats/{id}/stop", api.stop)
    r.add_get("/api/chats/{id}/stream", api.chat_stream, allow_head=False)

    r.add_get("/api/settings", api.get_settings)
    r.add_put("/api/settings", api.put_settings)
    r.add_get("/api/engine", api.engine)
    r.add_post("/api/engine/install", api.install_engine)
    r.add_post("/api/server/restart", api.restart_server)
    r.add_get("/api/remote", api.remote)
    r.add_post("/api/remote", api.set_remote)

    r.add_route("*", "/api", api.not_found)
    r.add_route("*", "/api/{tail:.*}", api.not_found)
    r.add_route("*", "/v1", api.not_found)
    r.add_route("*", "/v1/{tail:.*}", proxy.v1_handler(backend))
    r.add_get("/{tail:.*}", _serve_static, name=ROUTE_WEB)
    return app


# ---------------------------------------------------------------------------
# Gateway (listeners)
# ---------------------------------------------------------------------------


def _normalize_host(host: object) -> str:
    if not isinstance(host, str):
        raise ValueError(f"not an IP address: {host!r}")
    try:
        return str(ipaddress.ip_address(host.strip().strip("[]")))
    except ValueError:
        raise ValueError(f"not an IP address: {host!r}") from None


class Gateway:
    """Runs the main app on 127.0.0.1:``port`` (plus optional extra hosts) and
    the classic Llama Chat proxy on 127.0.0.1:``classic_port``."""

    def __init__(self, backend: Backend, *, port: int, classic_port: int, devices_path: Path, web_dir: Path,
                 version: str):
        self.backend = backend
        self.port = int(port)
        self.classic_port = int(classic_port)
        self.devices_path = Path(devices_path)
        self.web_dir = Path(web_dir)
        self.version = version
        self.auth = Auth(self.devices_path, require_login=require_login_from(backend))
        self.app: Optional[web.Application] = None
        self.classic_app: Optional[web.Application] = None
        self.classic_running = False
        self._runner: Optional[web.AppRunner] = None
        self._classic_runner: Optional[web.AppRunner] = None
        self._loopback_site: Optional[web.TCPSite] = None
        self._extra_sites: dict[str, web.TCPSite] = {}
        self._extra_hosts: list[str] = []
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        """Bind 127.0.0.1:port (raises OSError if it is taken) and the classic
        UI on 127.0.0.1:classic_port (if that port is taken, a warning is
        logged and only the classic UI is unavailable)."""
        async with self._lock:
            if self._runner is not None:
                return
            app = create_app(self.backend, port=self.port, devices_path=self.devices_path, web_dir=self.web_dir,
                             version=self.version, auth=self.auth)
            runner = web.AppRunner(app, handle_signals=False, shutdown_timeout=SHUTDOWN_TIMEOUT)
            await runner.setup()
            site = web.TCPSite(runner, LOOPBACK, self.port)
            try:
                await site.start()
            except OSError:
                await runner.cleanup()
                raise
            if self.port == 0:
                self.port = int(runner.addresses[0][1])
                app[STATE_KEY].port = self.port
            self.app, self._runner, self._loopback_site = app, runner, site
            await self._start_classic()
            if self._extra_hosts:
                try:
                    await self._apply_extra_hosts()
                except OSError as exc:
                    log.warning("The Home Wi-Fi listener is unavailable: %s", exc)
            log.info("Oracle gateway listening on %s", self.local_url())

    async def _start_classic(self) -> None:
        classic = proxy.create_classic_app(self.backend, auth=self.auth)
        runner = web.AppRunner(classic, handle_signals=False, shutdown_timeout=SHUTDOWN_TIMEOUT)
        await runner.setup()
        try:
            await web.TCPSite(runner, LOOPBACK, self.classic_port).start()
        except OSError as exc:
            log.warning("Classic Llama Chat is unavailable: port %s is in use (%s)", self.classic_port, exc)
            await runner.cleanup()
            return
        if self.classic_port == 0:
            self.classic_port = int(runner.addresses[0][1])
        self.classic_app, self._classic_runner, self.classic_running = classic, runner, True

    async def set_extra_hosts(self, hosts: list[str]) -> None:
        """Extra listen addresses for the main app (e.g. ``["0.0.0.0"]`` in
        "Home Wi-Fi only" mode; ``[]`` to stop). Idempotent; may be called before
        start(). Raises ValueError for non-IP hosts and OSError if a host
        can't be bound (the loopback listener keeps working)."""
        wanted: list[str] = []
        for h in hosts:
            n = _normalize_host(h)
            if n != LOOPBACK and n not in wanted:
                wanted.append(n)
        async with self._lock:
            self._extra_hosts = wanted
            if self._runner is not None:
                await self._apply_extra_hosts()

    async def _bind(self, host: str) -> web.TCPSite:
        assert self._runner is not None
        site = web.TCPSite(self._runner, host, self.port)
        await site.start()
        return site

    async def _restore_loopback(self) -> None:
        if self._loopback_site is not None:
            return
        for attempt in range(10):
            try:
                self._loopback_site = await self._bind(LOOPBACK)
                return
            except OSError:
                if attempt == 9:
                    raise
                await asyncio.sleep(0.2)

    async def _apply_extra_hosts(self) -> None:
        wanted = set(self._extra_hosts)
        for host in list(self._extra_sites):
            if host not in wanted:
                await self._extra_sites.pop(host).stop()
                if host == "0.0.0.0":
                    await self._restore_loopback()
        for host in self._extra_hosts:
            if host in self._extra_sites:
                continue
            try:
                self._extra_sites[host] = await self._bind(host)
                continue
            except OSError as exc:
                error: OSError = exc
            if host == "0.0.0.0" and self._loopback_site is not None:
                # Some systems (Linux) won't let a wildcard listener share the
                # port with our loopback one; the wildcard one serves both.
                await self._loopback_site.stop()
                self._loopback_site = None
                try:
                    self._extra_sites[host] = await self._bind(host)
                    continue
                except OSError as exc:
                    error = exc
                    await self._restore_loopback()
            log.warning("Could not listen on %s:%s: %s", host, self.port, error)
            raise error

    async def stop(self) -> None:
        """Stop all listeners and save pending device changes. Idempotent."""
        async with self._lock:
            for runner in (self._classic_runner, self._runner):
                if runner is not None:
                    try:
                        await runner.cleanup()
                    except Exception:  # pragma: no cover - defensive
                        log.exception("Error while stopping the gateway")
            self._runner = self._classic_runner = None
            self._loopback_site = None
            self._extra_sites.clear()
            self.classic_running = False
            await self.auth.close()

    def local_url(self) -> str:
        """``http://127.0.0.1:<port>/``."""
        return f"http://{LOOPBACK}:{self.port}/"

    def classic_url(self) -> str:
        """``http://127.0.0.1:<classic_port>/`` (llama.cpp's own UI)."""
        return f"http://{LOOPBACK}:{self.classic_port}/"

    def new_pair_code(self, urls: list[str]) -> PairCode:
        """A new pairing code (for the tray / PC UI). ``urls`` = remote URLs,
        best first (``Backend.remote_urls()``)."""
        return make_pair_code(self.auth, urls, self.local_url())
