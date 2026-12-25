"""Requests to the live information services: one ``Fetcher`` for the whole PC, with manners.

Every request of ``oracle.live`` goes through ``Fetcher.get``. It keeps, per service:

* **Pacing**: a pause between two requests (OpenStreetMap's search asks for one a second).
* **An hourly limit** of Oracle's own, far under what each service allows.
* **A rest** after the service refused (status 403 or 429): it is left alone for a while, and
  a caller hears "blocked" at once, so a fallback can answer instead.
* **A memory** of recent answers (the caller says for how long an answer is good), so the
  same weather, rate or score is not fetched twice in a row.

What a failed request means comes out as one ``LiveError`` with a ``kind`` the tools turn into
a plain sentence: "offline" (no connection could be made), "blocked" (the service refuses for
now), "limit" (Oracle's own hourly limit), "notfound" (it answered: there is no such thing),
"failed" (anything else: too slow, a status or a body nobody expected).

Every request carries Oracle's honest User-Agent (``websearch.HONEST_UA``) and nothing else
that identifies the PC: no cookie, no account, no key (but for Google Maps, which is asked only
once the owner entered a key of their own). Requests go through
``netguard.make_session`` and ``netguard.fetch``, so none can reach this PC, the home network
or Tailscale, whatever a service answers.

Nothing about a request is written to the log but the service's name and how it ended: no
place, no coordinates, no question (logs can be read by paired devices).

On a test machine the environment variable ``ORACLE_NO_LIVE_INFO`` (set to anything) keeps
every service unasked: each request ends as if there were no connection. Oracle's own tests
run with it, so none of them depends on a service on the internet.

Dependency rule: this module imports the standard library, aiohttp, ``oracle.netguard`` and
``oracle.websearch`` (for the honest User-Agent).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple
from urllib.parse import urlencode

import aiohttp

from oracle import netguard
from oracle.websearch import HONEST_UA

__all__ = ["DISABLE_ENV", "SERVICES", "Answer", "Fetcher", "LiveError", "Service"]

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 12.0  # seconds for one request
DEFAULT_MAX_BYTES = 3_000_000  # of one answer, after decompression
CACHE_ENTRIES = 300
CACHE_BYTES = 24_000_000  # all remembered answers together
KINDS = ("offline", "blocked", "limit", "notfound", "failed")
# Set to anything to leave every live service unasked (test machines, CI): see the module's text.
DISABLE_ENV = "ORACLE_NO_LIVE_INFO"


class LiveError(Exception):
    """A live service could not answer. ``kind`` is one of ``KINDS``; ``service`` is the id of
    the service that was asked ("" when none was)."""

    def __init__(self, kind: str, service: str = "", detail: str = "") -> None:
        super().__init__(f"{service or 'live'}: {kind}" + (f" ({detail})" if detail else ""))
        self.kind = kind if kind in KINDS else "failed"
        self.service = service
        self.detail = detail


@dataclass(frozen=True)
class Service:
    """One outside service and the manners Oracle keeps with it."""

    id: str
    name: str  # as the person reads it: "Open-Meteo"
    pace: float = 0.25  # seconds between two requests
    hourly: int = 240  # requests an hour, for the whole PC
    rest: float = 15 * 60.0  # seconds it is left alone after it refused


SERVICES: dict[str, Service] = {s.id: s for s in (
    # Weather and time zones
    Service("open-meteo", "Open-Meteo", pace=0.2, hourly=400),
    Service("nws", "the US National Weather Service", pace=0.2, hourly=400),
    # Places, addresses and routes (OpenStreetMap data)
    Service("nominatim", "OpenStreetMap search", pace=1.1, hourly=150, rest=30 * 60.0),
    Service("photon", "Photon", pace=0.5, hourly=150),
    Service("zippopotam", "Zippopotam", pace=1.0, hourly=60),  # (a postal code's own point)
    Service("wikipedia", "Wikipedia", pace=0.2, hourly=240),  # (what a name stands for, and where that is)
    Service("osrm", "OpenStreetMap routing", pace=1.1, hourly=120),
    Service("osrm-demo", "OSRM", pace=1.1, hourly=60),
    # Buses, trains and ferries, and the way on foot or by bike that takes no ferry. (Its rules ask
    # a program that needs more than 720 a day to get in touch first: 25 an hour can't come to that.)
    Service("transitous", "Transitous", pace=1.0, hourly=25),
    # Google Maps, only with the owner's own key (oracle.live.gmaps; it also counts by the month)
    Service("google-maps", "Google Maps", pace=0.1, hourly=120, rest=5 * 60.0),
    # Where this PC is, from its internet address
    Service("ipwho", "ipwho.is", pace=1.0, hourly=30),
    Service("geojs", "GeoJS", pace=1.0, hourly=30),
    Service("ipapi-is", "ipapi.is", pace=1.0, hourly=30),
    Service("ifconfig", "ifconfig.co", pace=1.0, hourly=30),
    Service("ipinfo", "ipinfo.io", pace=1.0, hourly=30),
    Service("bigdatacloud", "BigDataCloud", pace=1.0, hourly=60),
    # Money
    Service("frankfurter", "Frankfurter (European Central Bank rates)", pace=0.5, hourly=120),
    Service("er-api", "ExchangeRate-API", pace=1.0, hourly=60),
    Service("coinbase", "Coinbase", pace=0.3, hourly=240),
    Service("coingecko", "CoinGecko", pace=2.5, hourly=60),
    Service("yahoo", "Yahoo Finance", pace=0.6, hourly=180, rest=30 * 60.0),
    # (Looking a name up is a service of its own: when it refuses, prices by symbol still come.)
    Service("yahoo-search", "Yahoo Finance's symbol search", pace=1.0, hourly=60, rest=30 * 60.0),
    # Sports and news
    Service("espn", "ESPN", pace=0.05, hourly=400),  # (a team named without its league asks a dozen lists)
    Service("bing-news", "Bing News", pace=1.0, hourly=90, rest=30 * 60.0),
    Service("google-news", "Google News", pace=1.0, hourly=90, rest=30 * 60.0),
)}


class Answer(NamedTuple):
    """What a service sent back."""

    status: int
    body: bytes
    content_type: str = ""

    def json(self) -> Any:
        """The body as JSON. Raises ``LiveError("failed")`` when it is not."""
        try:
            return json.loads(self.body.decode("utf-8", "replace"))
        except ValueError:
            raise LiveError("failed", detail="not JSON") from None

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


# fetch(url, method=, data=, headers=, timeout=, max_bytes=) -> netguard.Fetched (tests give one)
FetchFn = Callable[..., Awaitable[netguard.Fetched]]


def _session() -> aiohttp.ClientSession:
    return netguard.make_session(user_agent=HONEST_UA)


class Fetcher:
    """Asks the live services (see the module's text). One object for the whole PC.

    ``session_factory`` makes the session for the public internet (it must come from
    ``netguard.make_session``). The rest is for tests: ``fetch`` replaces the network
    altogether, ``clock`` is a monotonic clock and ``sleep`` goes with a fake one."""

    def __init__(self, *, session_factory: Callable[[], aiohttp.ClientSession] | None = None,
                 fetch: FetchFn | None = None, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._session_factory = session_factory or _session
        self._fetch_fn = fetch
        # (A made-up network is asked whatever the environment says: only the real one is kept out.)
        self._off = fetch is None and bool(os.environ.get(DISABLE_ENV, "").strip())
        self._clock = clock
        self._sleep = sleep
        self._session: aiohttp.ClientSession | None = None
        self._locks: dict[str, asyncio.Lock] = {}
        self._next_at: dict[str, float] = {}
        self._recent: dict[str, deque[float]] = {}
        self._resting: dict[str, float] = {}  # service id -> until (on the clock)
        self._last: dict[str, str] = {}  # service id -> "ok" or the kind of its last failure
        self._cache: OrderedDict[tuple, tuple[float, Answer]] = OrderedDict()
        self._cache_bytes = 0

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    # -- state ---------------------------------------------------------------

    def resting(self, service_id: str) -> bool:
        """The service refused lately and is left alone for now."""
        until = self._resting.get(service_id)
        if until is None:
            return False
        if self._clock() >= until:
            del self._resting[service_id]
            return False
        return True

    def last(self, service_id: str) -> str:
        """How the last request to the service ended: "ok", one of ``KINDS``, or "" (never asked)."""
        return self._last.get(service_id, "")

    def forget(self) -> None:
        """Drop every remembered answer (the person asked for a fresh look)."""
        self._cache.clear()
        self._cache_bytes = 0

    # -- the request -----------------------------------------------------------

    async def get(self, service_id: str, url: str, *, params: Mapping[str, Any] | None = None, ttl: float = 0.0,
                  accept: str = "application/json", headers: Mapping[str, str] | None = None,
                  timeout: float = DEFAULT_TIMEOUT, max_bytes: int = DEFAULT_MAX_BYTES,
                  ok: tuple[int, ...] = (200,), method: str = "GET",
                  data: Mapping[str, str] | bytes | None = None) -> Answer:
        """One request to a service. ``ttl``: for how many seconds the answer may be given again
        without asking. ``ok``: the statuses that count as an answer (their body is returned).
        Raises ``LiveError``."""
        service = SERVICES[service_id]
        if self._off:
            self._last[service_id] = "offline"
            raise LiveError("offline", service_id, "switched off")
        if params:
            pairs = [(k, str(v)) for k, v in params.items() if v is not None and v != ""]
            # ("replace": half a character, which a model can write, is no reason to break)
            url = url + ("&" if "?" in url else "?") + urlencode(pairs, errors="replace")
        key = (service_id, method, url, data if isinstance(data, bytes) else tuple(sorted((data or {}).items())))
        now = self._clock()
        if ttl > 0:
            cached = self._cache.get(key)
            if cached is not None and now < cached[0]:
                self._cache.move_to_end(key)
                return cached[1]
        if self.resting(service_id):
            raise LiveError("blocked", service_id, "resting")
        lock = self._locks.setdefault(service_id, asyncio.Lock())
        async with lock:
            if self.resting(service_id):  # (it turned Oracle away while this request waited its turn)
                raise LiveError("blocked", service_id, "resting")
            recent = self._recent.setdefault(service_id, deque())
            now = self._clock()
            while recent and now - recent[0] >= 3600.0:
                recent.popleft()
            if len(recent) >= service.hourly:
                raise LiveError("limit", service_id)
            wait = self._next_at.get(service_id, 0.0) - now
            if wait > 0:
                await self._sleep(wait)
            recent.append(self._clock())
            try:
                answer = await self._ask(service, url, method=method, data=data, accept=accept, headers=headers,
                                         timeout=timeout, max_bytes=max_bytes, ok=ok)
            except LiveError as exc:
                self._last[service_id] = exc.kind
                log.info("Live information: %s did not answer (%s).", service_id, exc.kind)
                raise
            finally:
                self._next_at[service_id] = self._clock() + service.pace
        self._last[service_id] = "ok"
        if ttl > 0:
            self._remember(key, self._clock() + ttl, answer)
        return answer

    async def get_json(self, service_id: str, url: str, **kwargs: Any) -> Any:
        """``get`` and the body as JSON. Raises ``LiveError``."""
        answer = await self.get(service_id, url, **kwargs)
        try:
            return answer.json()
        except LiveError:
            self._last[service_id] = "failed"
            raise LiveError("failed", service_id, "not JSON") from None

    async def _ask(self, service: Service, url: str, *, method: str, data: Mapping[str, str] | bytes | None, accept: str,
                   headers: Mapping[str, str] | None, timeout: float, max_bytes: int,
                   ok: tuple[int, ...]) -> Answer:
        send = {"User-Agent": HONEST_UA, "Accept": accept, **(headers or {})}
        try:
            if self._fetch_fn is not None:
                got = await self._fetch_fn(url, method=method, data=data, headers=send, timeout=timeout,
                                           max_bytes=max_bytes)
            else:
                if self._session is None or self._session.closed:
                    self._session = self._session_factory()
                got = await netguard.fetch(self._session, url, method=method, data=data, headers=send,
                                           timeout=timeout, max_bytes=max_bytes, max_redirects=3)
        except asyncio.CancelledError:
            raise
        except netguard.PrivateAddress:
            # The service's name leads to a private address: the sign-in page of a hotel
            # network, a DNS filter. As good as not connected.
            raise LiveError("offline", service.id) from None
        except netguard.BlockedAddress:
            raise LiveError("failed", service.id, "redirected away") from None
        except (aiohttp.ClientConnectorError, aiohttp.ConnectionTimeoutError):
            raise LiveError("offline", service.id) from None
        except asyncio.TimeoutError:
            raise LiveError("failed", service.id, "too slow") from None
        except (OSError, aiohttp.ClientError, ValueError) as exc:
            raise LiveError("failed", service.id, type(exc).__name__) from None
        if got.status in ok:
            if got.cut:
                raise LiveError("failed", service.id, "too long")
            return Answer(got.status, got.body, got.content_type)
        if got.status in (403, 429):
            self._resting[service.id] = self._clock() + service.rest
            log.info("Live information: %s turned Oracle away; resting for %d minutes.", service.id,
                     int(service.rest // 60))
            raise LiveError("blocked", service.id, f"status {got.status}")
        if got.status == 404:
            raise LiveError("notfound", service.id)
        raise LiveError("failed", service.id, f"status {got.status}")

    def _remember(self, key: tuple, until: float, answer: Answer) -> None:
        old = self._cache.pop(key, None)
        if old is not None:
            self._cache_bytes -= len(old[1].body)
        if len(answer.body) > CACHE_BYTES // 8:
            return  # (one very long answer is not worth the room of many)
        self._cache[key] = (until, answer)
        self._cache_bytes += len(answer.body)
        while self._cache and (len(self._cache) > CACHE_ENTRIES or self._cache_bytes > CACHE_BYTES):
            _key, (_until, dropped) = self._cache.popitem(last=False)
            self._cache_bytes -= len(dropped.body)
