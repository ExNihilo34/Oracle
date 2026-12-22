"""The person's Google account (Oracle 3.6): signing in, keeping the key to it, and the requests
to Gmail, Google Calendar and Google Drive.

**Whose program is it?** Google lets a program into an account only as a registered "OAuth
client". Oracle ships none: its source is public, so a shipped secret would be everybody's. The
person makes one of their own in Google's console (docs/GOOGLE.md; free, "Personal" kind, which
only their own account can use) and gives Oracle the file Google hands them.

**Signing in** (``sign_in``) is Google's flow for desktop programs: Oracle listens on a free port
of 127.0.0.1, opens Google's page in the browser of this computer, and Google sends the browser
back to that port with a one-time code. The code is worth something only together with a secret
Oracle made up for this one try (PKCE), and an answer without the right ``state`` is ignored. The
password is typed on Google's page; Oracle never sees it.

**What is kept** is ``google.json`` in Oracle's data folder: the client, the refresh token, the
address of the account, and the Google Maps key when there is one. On Windows each secret is
encrypted for this Windows user (DPAPI); elsewhere the file can only be read by its owner. No
secret is ever in ``status()``, in the log, in a chat or in what a model reads.

**Requests** (``call``) go to Google only (``HOSTS``), through ``netguard`` and without following
a redirect, so the token can't travel anywhere else. Failures are ``GoogleError`` with one plain
sentence.

Dependency rule: this module imports the standard library, aiohttp, ``oracle.config`` (writing a
file), ``oracle.netguard``, ``oracle.schema`` (UserError) and ``oracle.websearch`` (Oracle's
honest User-Agent).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import html
import json
import logging
import os
import secrets
import subprocess
import sys
import time
import webbrowser
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import aiohttp

from oracle import netguard
from oracle.config import read_json, write_json_atomic
from oracle.schema import UserError
from oracle.websearch import HONEST_UA

__all__ = ["PRODUCTS", "SCOPES", "GoogleAccount", "GoogleError", "open_page"]

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
HOSTS = frozenset({"gmail.googleapis.com", "www.googleapis.com", "oauth2.googleapis.com"})
PRODUCTS = ("mail", "calendar", "drive")
SCOPES: dict[str, tuple[str, ...]] = {
    # Read, write drafts, send, archive and label. (Not in it: deleting mail for good.)
    "mail": ("https://www.googleapis.com/auth/gmail.modify",),
    "calendar": ("https://www.googleapis.com/auth/calendar.events",
                 "https://www.googleapis.com/auth/calendar.calendarlist.readonly"),
    # Read every file; change only files Oracle made itself.
    "drive": ("https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/drive.file"),
}
SIGN_IN_SECONDS = 600.0  # how long Oracle waits for the person at Google's page
TIMEOUT = 30.0
MAX_JSON = 20_000_000
MAX_CLIENT_CHARS = 20_000
MAX_KEY_CHARS = 200

MSG_NOT_CLIENT = ("That isn't the file Google gives you for a desktop app. In Google's console, make an OAuth client of "
                  "the type “Desktop app” and download its JSON file.")
MSG_NO_CLIENT = "Add the file from Google's console first."
MSG_BAD_KEY = "That doesn't look like a Google Maps key. It is one word of letters and digits, usually starting with AIza."
MSG_NO_PORT = "Oracle couldn't open a port on this computer for Google's answer. Try again."
MSG_SIGNED_OUT = "Oracle isn't signed in to Google. The user can sign in at Settings → Google, on the computer running Oracle."
MSG_EXPIRED = ("Google has ended Oracle's sign-in. The user can sign in again at Settings → Google, on the computer "
               "running Oracle.")
MSG_OFFLINE = "Google could not be reached: the computer doesn't seem to be connected to the internet."
MSG_SLOW = "Google took too long to answer."
MSG_NOT_ALLOWED = ("Google refused this. When signing in, every box on Google's page has to be ticked for Oracle to use "
                   "Gmail, Calendar and Drive. The user can sign in again at Settings → Google.")
MSG_API_OFF = ("The {name} is not switched on in the user's Google project yet. They can switch it on in Google's "
               "console (docs/GOOGLE.md, step 2), wait a minute and ask again.")
MSG_GONE = "Google doesn't have that any more, or the id is wrong."
MSG_BUSY = "Google is asking Oracle to slow down. In a minute it will work again."
MSG_REFUSED = "Google refused this request{why}."
MSG_FAILED = "Google didn't answer as expected."
_API_NAMES = {"gmail.googleapis.com": "Gmail API", "calendar": "Google Calendar API", "drive": "Google Drive API"}

_DONE_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Oracle</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>body{{background:#0b0f0d;color:#e6ece8;
font:16px/1.5 system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0}}main{{max-width:28rem;
padding:2rem;text-align:center}}h1{{font-size:1.25rem;font-weight:600}}p{{color:#a3b0a8}}</style>
<main><h1>{title}</h1><p>{text}</p></main></html>"""


class GoogleError(Exception):
    """A request to Google that did not work. ``str()`` is a plain sentence; ``outage``: the
    internet or Google was at fault, not what was asked."""

    def __init__(self, message: str, *, status: int = 0, outage: bool = False) -> None:
        super().__init__(message)
        self.status, self.outage = status, outage


def open_page(url: str) -> None:
    """Google's page in the browser of this computer. (``winsys.open_ui`` would write an address it
    can't open into the log, which other devices can read; this one is for the owner alone.)"""
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        else:
            webbrowser.open(url, new=2)
    except Exception as exc:  # noqa: BLE001 - the page in Settings has the address too
        log.warning("No web browser could be opened for the Google sign-in (%s).", type(exc).__name__)


# ---------------------------------------------------------------------------
# Keeping secrets
# ---------------------------------------------------------------------------


def _dpapi(data: bytes, protect: bool) -> bytes:
    """Windows' own encryption for the signed-in user. OSError when it fails."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    held = ctypes.create_string_buffer(data, len(data))
    given, made = Blob(len(data), ctypes.cast(held, ctypes.POINTER(ctypes.c_char))), Blob()
    if not fn(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(made)):  # 1: never show a window
        raise OSError(f"DPAPI failed ({ctypes.get_last_error()})")  # type: ignore[attr-defined]
    try:
        return ctypes.string_at(made.data, made.size)
    finally:
        kernel32.LocalFree(made.data)


def seal(text: str, windows: bool = sys.platform == "win32") -> str:
    """A secret as it is written to the file."""
    if not windows:
        return "plain:" + text
    return "dpapi:" + base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode("ascii")


def unseal(kept: Any, windows: bool = sys.platform == "win32") -> str:
    """The secret again; "" when it can't be read (another Windows user's file, a damaged one)."""
    if not isinstance(kept, str):
        return ""
    kind, _, value = kept.partition(":")
    if kind == "plain":
        return value
    if kind == "dpapi" and windows:
        try:
            return _dpapi(base64.b64decode(value), False).decode("utf-8")
        except (OSError, ValueError):
            log.warning("A secret of the Google sign-in can't be read on this computer.")
    return ""


def _client_of(text: Any) -> tuple[str, str]:
    """(id, secret) from the JSON file Google hands out for a desktop client. UserError."""
    if not isinstance(text, str) or len(text) > MAX_CLIENT_CHARS:
        raise UserError(MSG_NOT_CLIENT, 400)
    try:
        inner = json.loads(text)["installed"]
        client_id, secret = inner["client_id"], inner["client_secret"]
    except (ValueError, KeyError, TypeError):
        raise UserError(MSG_NOT_CLIENT, 400) from None
    if not (isinstance(client_id, str) and client_id.endswith(".apps.googleusercontent.com")
            and isinstance(secret, str) and secret.strip()):
        raise UserError(MSG_NOT_CLIENT, 400)
    return client_id.strip(), secret.strip()


def _email_of(id_token: Any) -> str:
    """The account's address from the token Google sent over TLS ("" when it has none)."""
    try:
        part = id_token.split(".")[1]
        found = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("email")
    except (AttributeError, IndexError, ValueError):
        return ""
    return found[:200] if isinstance(found, str) else ""


# ---------------------------------------------------------------------------
# The account
# ---------------------------------------------------------------------------


class GoogleAccount:
    """The one Google account of this Oracle (see the module's text).

    ``open_url(url)`` opens the browser of this computer; ``changed()`` is told when the status
    changes. ``fetch`` replaces the network in tests (``netguard.fetch`` without its session)."""

    def __init__(self, path: os.PathLike | str, *, open_url: Callable[[str], Any] | None = None,
                 changed: Callable[[], None] = lambda: None, fetch: Callable[..., Any] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self._open_url, self._changed, self._fetch, self._clock = open_url, changed, fetch, clock
        self._session: aiohttp.ClientSession | None = None
        self._access, self._access_until = "", 0.0
        self._token_lock = asyncio.Lock()
        self._server: asyncio.AbstractServer | None = None
        self._ends: asyncio.TimerHandle | None = None
        self._problem = ""
        kept = read_json(self.path, {})
        self._kept: dict[str, Any] = kept if isinstance(kept, dict) else {}
        self._maps_key = unseal(self._kept.get("mapsKey"))
        self._refresh = unseal(self._kept.get("refreshToken"))

    # -- the file --------------------------------------------------------------

    def _save(self, **changes: Any) -> None:
        for key, value in changes.items():
            if value in (None, ""):
                self._kept.pop(key, None)
            else:
                self._kept[key] = value
        write_json_atomic(self.path, self._kept)
        if sys.platform != "win32":
            with contextlib.suppress(OSError):
                os.chmod(self.path, 0o600)

    def usage(self) -> dict:
        """What ``gmaps.Usage`` keeps here."""
        kept = self._kept.get("mapsUsage")
        return dict(kept) if isinstance(kept, dict) else {}

    def save_usage(self, usage: dict) -> None:
        try:
            self._save(mapsUsage=usage)
        except OSError:
            log.warning("The count of Google Maps requests couldn't be written.")

    # -- state -------------------------------------------------------------------

    @property
    def signed_in(self) -> bool:
        return bool(self._refresh)

    def maps_key(self) -> str:
        return self._maps_key

    def may(self, product: str) -> bool:
        """Signed in, and the person ticked the boxes for this product on Google's page."""
        granted = self._kept.get("scopes")
        return self.signed_in and isinstance(granted, list) and set(SCOPES[product]) <= set(granted)

    def status(self) -> dict[str, Any]:
        """What Settings shows. Holds no secret."""
        return {"client": bool(self._kept.get("clientId")), "signedIn": self.signed_in,
                "email": self._kept.get("email", "") if self.signed_in else "",
                "waiting": self._server is not None, "problem": self._problem,
                "allowed": {product: self.may(product) for product in PRODUCTS}, "mapsKey": bool(self._maps_key)}

    # -- setting up ----------------------------------------------------------------

    def set_client(self, text: Any) -> None:
        """The JSON file from Google's console. A different client ends the old sign-in."""
        client_id, secret = _client_of(text)
        if client_id != self._kept.get("clientId"):
            self._forget_tokens()
        self._save(clientId=client_id, clientSecret=seal(secret))
        self._problem = ""
        self._changed()

    def set_maps_key(self, key: Any) -> None:
        """The Google Maps key; "" takes it away."""
        key = key.strip() if isinstance(key, str) else None
        if key is None or len(key) > MAX_KEY_CHARS or (key and (len(key) < 20 or not key.isascii()
                                                                or not key.replace("-", "").replace("_", "").isalnum())):
            raise UserError(MSG_BAD_KEY, 400)
        self._maps_key = key
        self._save(mapsKey=seal(key) if key else "")
        self._changed()

    def _forget_tokens(self) -> None:
        self._refresh, self._access, self._access_until = "", "", 0.0
        self._save(refreshToken="", email="", scopes="")

    async def sign_out(self) -> None:
        """Forget the account here, and tell Google that the token is no longer good."""
        token = self._refresh
        self._stop_waiting()
        self._forget_tokens()
        self._problem = ""
        self._changed()
        if token:
            with contextlib.suppress(GoogleError):
                await self._send("POST", REVOKE_URL, data={"token": token})

    async def close(self) -> None:
        self._stop_waiting()
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    # -- signing in ------------------------------------------------------------------

    async def sign_in(self) -> str:
        """Open Google's page on this computer and wait for its answer in the background.
        Returns the page's address (for a browser that did not open by itself)."""
        client_id = self._kept.get("clientId")
        if not client_id:
            raise UserError(MSG_NO_CLIENT, 409)
        self._stop_waiting()
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        redirect = ""

        async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                await self._answer(reader, writer, state, verifier, redirect)
            except (OSError, asyncio.TimeoutError, ValueError):
                log.debug("a request to the sign-in port failed", exc_info=True)
            finally:
                writer.close()

        try:
            server = await asyncio.start_server(answer, "127.0.0.1", 0)
        except OSError:
            raise UserError(MSG_NO_PORT, 503) from None
        self._server = server
        redirect = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        self._ends = asyncio.get_running_loop().call_later(SIGN_IN_SECONDS, self._gave_up)
        self._problem = ""
        scope = " ".join(["openid", "email", *(s for product in PRODUCTS for s in SCOPES[product])])
        url = AUTH_URL + "?" + urlencode({
            "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": scope, "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"})
        self._changed()
        if self._open_url is not None:
            await asyncio.to_thread(self._open_url, url)
        return url

    def _stop_waiting(self) -> None:
        if self._ends is not None:
            self._ends.cancel()
        if self._server is not None:
            self._server.close()
        self._server = self._ends = None

    def _gave_up(self) -> None:
        self._stop_waiting()
        self._problem = "Nobody finished signing in on Google's page. Try again."
        self._changed()

    async def _answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, state: str, verifier: str,
                      redirect: str) -> None:
        """One request to the sign-in port: Google's answer, or something else (a favicon)."""
        line = (await asyncio.wait_for(reader.readline(), 10)).decode("latin-1").split()
        while (await asyncio.wait_for(reader.readline(), 10)).strip():
            pass  # (the headers say nothing Oracle needs)
        query = parse_qs(urlsplit(line[1]).query) if len(line) == 3 and line[0] == "GET" else {}
        got = {key: values[0] for key, values in query.items()}
        if not secrets.compare_digest(got.get("state", "").encode(), state.encode()):
            await self._page(writer, "404 Not Found", "Nothing here", "This address is only for Google's answer.")
            return
        self._stop_waiting()  # (one answer per try)
        if got.get("code"):
            try:
                await self._exchange(got["code"], verifier, redirect)
            except GoogleError as exc:
                self._problem = f"Signing in didn't work. {exc}"
        else:
            self._problem = ("You didn't allow it on Google's page, so Oracle isn't signed in."
                             if got.get("error") == "access_denied" else "Google didn't sign Oracle in. Try again.")
        self._changed()
        if self._problem:
            await self._page(writer, "200 OK", "Oracle isn't signed in", self._problem)
        else:
            await self._page(writer, "200 OK", "Oracle is signed in to Google", "You can close this tab and go back to "
                                                                              "Oracle.")

    @staticmethod
    async def _page(writer: asyncio.StreamWriter, status: str, title: str, text: str) -> None:
        body = _DONE_PAGE.format(title=html.escape(title), text=html.escape(text)).encode("utf-8")
        writer.write((f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(body)}\r\n"
                      "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                      "Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'\r\n"
                      "Connection: close\r\n\r\n").encode("ascii") + body)
        await writer.drain()

    async def _exchange(self, code: str, verifier: str, redirect: str) -> None:
        got = await self._token({"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                                 "redirect_uri": redirect})
        refresh = got.get("refresh_token")
        if not isinstance(refresh, str) or not refresh:
            raise GoogleError("Google sent no lasting permission. Try again.")
        self._refresh = refresh
        self._save(refreshToken=seal(refresh), email=_email_of(got.get("id_token")),
                   scopes=str(got.get("scope") or "").split())

    async def _token(self, form: dict[str, str]) -> dict:
        """Ask Google for tokens; keeps the access token. GoogleError."""
        status, body, _kind = await self._send("POST", TOKEN_URL, data={
            "client_id": self._kept.get("clientId", ""), "client_secret": unseal(self._kept.get("clientSecret")), **form})
        try:
            got = json.loads(body)
        except ValueError:
            got = {}
        if status != 200 or not isinstance(got, dict) or not isinstance(got.get("access_token"), str):
            error = got.get("error") if isinstance(got, dict) else ""
            if error == "invalid_grant":
                raise GoogleError(MSG_EXPIRED, status=401)
            if error in ("invalid_client", "unauthorized_client"):
                raise GoogleError("Google doesn't know this client any more. Add the file from Google's console again.",
                                  status=status)
            raise GoogleError(MSG_FAILED, status=status, outage=status >= 500)
        lasts = got.get("expires_in")
        self._access = got["access_token"]
        self._access_until = self._clock() + (lasts if isinstance(lasts, (int, float)) else 3000) - 60
        return got

    async def _bearer(self, fresh: bool = False) -> str:
        if not self.signed_in:
            raise GoogleError(MSG_SIGNED_OUT, status=401)
        stale = self._access
        async with self._token_lock:
            if self._access and self._clock() < self._access_until and not (fresh and self._access == stale):
                return self._access
            try:
                await self._token({"grant_type": "refresh_token", "refresh_token": self._refresh})
            except GoogleError as exc:
                if exc.status == 401:  # (taken back at Google, or it ran out: the page offers signing in again)
                    self._forget_tokens()
                    self._problem = "Google has ended the sign-in. Sign in again."
                    self._changed()
                raise
            return self._access

    # -- requests ----------------------------------------------------------------------

    async def _send(self, method: str, url: str, *, data: Any = None, headers: Mapping[str, str] | None = None,
                    max_bytes: int = MAX_JSON) -> tuple[int, bytes, str]:
        host = urlsplit(url).hostname or ""
        if host not in HOSTS or not url.startswith("https://"):
            raise GoogleError(MSG_FAILED)
        send = {"User-Agent": HONEST_UA, "Accept": "application/json", **(headers or {})}
        try:
            if self._fetch is not None:
                got = await self._fetch(url, method=method, data=data, headers=send, max_bytes=max_bytes)
            else:
                if self._session is None or self._session.closed:
                    self._session = netguard.make_session(user_agent=HONEST_UA)
                got = await netguard.fetch(self._session, url, method=method, data=data, headers=send,
                                           timeout=TIMEOUT, max_bytes=max_bytes, max_redirects=0)
        except asyncio.TimeoutError:
            raise GoogleError(MSG_SLOW, outage=True) from None
        except (netguard.PrivateAddress, aiohttp.ClientConnectorError):
            raise GoogleError(MSG_OFFLINE, outage=True) from None
        except (OSError, aiohttp.ClientError, ValueError):
            raise GoogleError(MSG_FAILED, outage=True) from None
        if got.cut:
            raise GoogleError("That is too large for Oracle to fetch.")
        return got.status, got.body, got.content_type

    async def call(self, method: str, url: str, *, params: Mapping[str, Any] | None = None, body: Any = None,
                   data: bytes | None = None, content_type: str = "", raw: bool = False,
                   max_bytes: int = MAX_JSON) -> Any:
        """One request in the person's name. ``body`` goes as JSON, ``data`` as it is. Returns the
        JSON of the answer ({} for an empty one), or its bytes with ``raw``. GoogleError."""
        pairs = [(key, "true" if value is True else "false" if value is False else str(value))
                 for key, many in (params or {}).items() if many is not None and many != ""
                 for value in (many if isinstance(many, (list, tuple)) else (many,))]
        if pairs:
            url += "?" + urlencode(pairs)
        headers = {}
        if body is not None:
            data, content_type = json.dumps(body).encode("utf-8"), "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        status, answer, _kind = 0, b"", ""
        for again in (False, True):
            headers["Authorization"] = "Bearer " + await self._bearer(fresh=again)
            status, answer, _kind = await self._send(method, url, data=data, headers=headers, max_bytes=max_bytes)
            if status != 401:
                break
        if not 200 <= status < 300:
            raise self._refusal(status, answer, url)
        if raw:
            return answer
        try:
            return json.loads(answer) if answer.strip() else {}
        except ValueError:
            raise GoogleError(MSG_FAILED, outage=True) from None

    @staticmethod
    def _refusal(status: int, answer: bytes, url: str) -> GoogleError:
        """Google's error as one sentence. (Its own text is outside text: only known reasons are used.)"""
        try:
            error = json.loads(answer)["error"]
            reasons = {str(e.get("reason")) for part in ("errors", "details") for e in error.get(part) or ()
                       if isinstance(e, dict)}
        except (ValueError, KeyError, TypeError, AttributeError):
            reasons = set()
        if status == 401:
            return GoogleError(MSG_EXPIRED, status=status)
        if reasons & {"accessNotConfigured", "SERVICE_DISABLED"}:
            name = next((name for part, name in _API_NAMES.items() if part in url), "Google API")
            return GoogleError(MSG_API_OFF.format(name=name), status=status)
        if status == 429 or reasons & {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}:
            return GoogleError(MSG_BUSY, status=status, outage=True)
        if reasons & {"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}:
            return GoogleError(MSG_NOT_ALLOWED, status=status)
        if status in (404, 410):
            return GoogleError(MSG_GONE, status=status)
        if status >= 500:
            return GoogleError(MSG_FAILED, status=status, outage=True)
        return GoogleError(MSG_REFUSED.format(why=" (the account may not have the right to do it)" if status == 403
                                              else " (something in it wasn't right)"), status=status)
