"""oracle.live.net: one request to a live service, with manners.

No test here leaves this PC: the network is ``fakes_live.FakeNet`` or a small server on this PC.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import aiohttp
import pytest

from oracle import netguard
from oracle.live import net
from oracle.live.net import SERVICES, Answer, Fetcher, LiveError
from oracle.websearch import HONEST_UA
from tests.fakes_live import FakeNet, LiveClock, fetcher
from tests.fakes_tools import LocalSite, closed_port

URL = "https://api.open-meteo.com/v1/forecast"


def test_every_service_has_a_name_and_manners() -> None:
    assert set(SERVICES) >= {"open-meteo", "nws", "nominatim", "photon", "osrm", "ipwho", "frankfurter", "coinbase",
                             "yahoo", "espn", "bing-news", "google-news"}
    for ident, service in SERVICES.items():
        assert service.id == ident and service.name and service.pace > 0 and service.hourly > 0 and service.rest > 0
    assert SERVICES["nominatim"].pace >= 1.0  # OpenStreetMap asks for no more than one request a second


def test_every_service_in_the_table_is_one_oracle_really_asks() -> None:
    """The table is what the documentation's list of services is checked against: no entry
    without a module that uses it."""
    folder = Path(net.__file__).parent
    code = "".join(path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.py")) if path.name != "net.py")
    assert [ident for ident in SERVICES if f'"{ident}"' not in code] == []


async def test_a_request_carries_the_honest_name_and_nothing_else() -> None:
    web = FakeNet().on(URL, {"ok": True})
    live = fetcher(web)
    answer = await live.get("open-meteo", URL, params={"latitude": 41.88, "longitude": -87.63, "skip": None, "empty": ""})
    assert answer.status == 200 and answer.json() == {"ok": True}
    (request,) = web.requests
    assert request["query"] == {"latitude": "41.88", "longitude": "-87.63"}  # no empty parameters
    assert request["headers"] == {"User-Agent": HONEST_UA, "Accept": "application/json"}
    assert (request["method"], request["data"]) == ("GET", {})
    assert live.last("open-meteo") == "ok" and live.last("nws") == ""


async def test_half_a_character_in_the_words_asked_is_no_reason_to_break() -> None:
    web = FakeNet().on(URL, {"ok": True})
    answer = await fetcher(web).get("open-meteo", URL, params={"q": "caf\u00e9 \ud83d"})
    assert answer.json() == {"ok": True}
    assert web.requests[0]["query"] == {"q": "caf\u00e9 ?"}


async def test_parameters_join_an_address_that_already_has_some() -> None:
    web = FakeNet().on(URL, {})
    await fetcher(web).get("open-meteo", URL + "?a=1", params={"b": "two words"}, accept="text/plain",
                           headers={"X-Extra": "1"})
    (request,) = web.requests
    assert request["url"] == URL + "?a=1&b=two+words"
    assert request["headers"] == {"User-Agent": HONEST_UA, "Accept": "text/plain", "X-Extra": "1"}


@pytest.mark.parametrize(("answer", "kind"), [
    ((403, "Forbidden"), "blocked"), ((429, "Slow down"), "blocked"), ((404, "Nothing"), "notfound"),
    ((500, "Oops"), "failed"), ((302, ""), "failed"),
    (asyncio.TimeoutError(), "failed"), (OSError("boom"), "failed"), (ValueError("odd"), "failed"),
    (aiohttp.ClientPayloadError("cut"), "failed"),
    (netguard.PrivateAddress("a sign-in page"), "offline"), (netguard.BlockedAddress("elsewhere"), "failed"),
])
async def test_what_a_failed_request_means(answer: Any, kind: str) -> None:
    web = FakeNet().on(URL, answer)
    live = fetcher(web)
    with pytest.raises(LiveError) as caught:
        await live.get("open-meteo", URL)
    assert (caught.value.kind, caught.value.service) == (kind, "open-meteo")
    assert live.last("open-meteo") == kind


def test_an_error_of_an_unknown_kind_counts_as_failed() -> None:
    error = LiveError("strange", "nws", "detail")
    assert (error.kind, error.service, error.detail, str(error)) == ("failed", "nws", "detail", "nws: strange (detail)")
    assert str(LiveError("offline")) == "live: offline"


async def test_other_statuses_can_count_as_an_answer() -> None:
    web = FakeNet().on(URL, (404, {"reason": "no such place"}))
    answer = await fetcher(web).get("open-meteo", URL, ok=(200, 404))
    assert answer.status == 404 and answer.json() == {"reason": "no such place"}


async def test_an_answer_that_is_not_json() -> None:
    web = FakeNet().on(URL, "<html>a sign-in page</html>")
    live = fetcher(web)
    with pytest.raises(LiveError) as caught:
        await live.get_json("open-meteo", URL)
    assert (caught.value.kind, caught.value.service, caught.value.detail) == ("failed", "open-meteo", "not JSON")
    assert live.last("open-meteo") == "failed"
    assert Answer(200, b"plain").text() == "plain"


async def test_an_answer_that_was_cut_is_no_answer() -> None:
    async def cut(url: str, **_kwargs: Any) -> netguard.Fetched:
        return netguard.Fetched(url, 200, "application/json", "utf-8", b'{"half": ', True)

    with pytest.raises(LiveError) as caught:
        await Fetcher(fetch=cut).get("open-meteo", URL)
    assert (caught.value.kind, caught.value.detail) == ("failed", "too long")


async def test_a_service_that_refused_is_left_alone_for_a_while() -> None:
    clock = LiveClock()
    web = FakeNet().on(URL, (429, "Too many requests"))
    live = fetcher(web, clock)
    with pytest.raises(LiveError):
        await live.get("open-meteo", URL)
    assert live.resting("open-meteo") and not live.resting("nws")
    with pytest.raises(LiveError) as caught:
        await live.get("open-meteo", URL, params={"another": "question"})
    assert (caught.value.kind, caught.value.detail) == ("blocked", "resting")
    assert len(web.requests) == 1  # not asked again

    clock.t += SERVICES["open-meteo"].rest - 1
    assert live.resting("open-meteo")
    clock.t += 1
    assert not live.resting("open-meteo")
    web.on(URL, {"ok": True})
    assert (await live.get("open-meteo", URL)).status == 200


async def test_two_requests_to_one_service_keep_their_distance() -> None:
    clock = LiveClock()
    web = FakeNet().on("https://nominatim.openstreetmap.org/", []).on(URL, {})
    live = fetcher(web, clock)
    await live.get("nominatim", "https://nominatim.openstreetmap.org/search", params={"q": "a"})
    await live.get("nominatim", "https://nominatim.openstreetmap.org/search", params={"q": "b"})
    pace = pytest.approx(SERVICES["nominatim"].pace)
    assert clock.slept == [pace]
    clock.t += 5
    await live.get("nominatim", "https://nominatim.openstreetmap.org/search", params={"q": "c"})
    assert clock.slept == [pace]  # enough time had passed
    await live.get("open-meteo", URL)
    assert len(clock.slept) == 1  # another service has a pace of its own


async def test_requests_at_the_same_time_go_one_after_the_other() -> None:
    clock = LiveClock()
    web = FakeNet().on("https://nominatim.openstreetmap.org/", [])
    live = fetcher(web, clock)
    await asyncio.gather(*(live.get("nominatim", "https://nominatim.openstreetmap.org/search", params={"q": str(i)})
                           for i in range(3)))
    assert clock.slept == [pytest.approx(SERVICES["nominatim"].pace)] * 2 and len(web.requests) == 3


async def test_a_request_that_waited_its_turn_is_not_sent_to_a_service_that_just_refused() -> None:
    clock = LiveClock()
    web = FakeNet().on(URL, (429, ""))
    live = fetcher(web, clock)
    results = await asyncio.gather(*(live.get("open-meteo", URL, params={"q": str(i)}) for i in range(3)),
                                   return_exceptions=True)
    assert [(r.kind, r.detail) for r in results] == [("blocked", "status 429"), ("blocked", "resting"),
                                                     ("blocked", "resting")]
    assert len(web.requests) == 1


async def test_the_hourly_limit_is_oracles_own() -> None:
    clock = LiveClock()
    web = FakeNet().on("https://ipwho.is/", {"ok": True})
    live = fetcher(web, clock)
    limit = SERVICES["ipwho"].hourly
    for _ in range(limit):
        await live.get("ipwho", "https://ipwho.is/")
    with pytest.raises(LiveError) as caught:
        await live.get("ipwho", "https://ipwho.is/")
    assert caught.value.kind == "limit" and len(web.requests) == limit
    assert not live.resting("ipwho")  # the service itself refused nothing
    clock.t += 3600
    assert (await live.get("ipwho", "https://ipwho.is/")).status == 200


async def test_an_answer_is_remembered_for_as_long_as_the_caller_says() -> None:
    clock = LiveClock()
    count = {"n": 0}

    def answer(_request: dict) -> dict:
        count["n"] += 1
        return {"n": count["n"]}

    web = FakeNet().on(URL, answer)
    live = fetcher(web, clock)
    first = await live.get_json("open-meteo", URL, params={"q": "a"}, ttl=60)
    assert first == {"n": 1}
    clock.t += 59
    assert await live.get_json("open-meteo", URL, params={"q": "a"}, ttl=60) == {"n": 1}
    assert await live.get_json("open-meteo", URL, params={"q": "b"}, ttl=60) == {"n": 2}  # another question
    assert await live.get_json("open-meteo", URL, params={"q": "a"}) == {"n": 3}  # ttl 0: always asked
    clock.t += 61
    assert await live.get_json("open-meteo", URL, params={"q": "b"}, ttl=60) == {"n": 4}
    live.forget()
    assert await live.get_json("open-meteo", URL, params={"q": "b"}, ttl=60) == {"n": 5}


async def test_a_remembered_answer_is_given_even_while_the_service_rests() -> None:
    web = FakeNet().on(URL, {"ok": True})
    live = fetcher(web)
    await live.get("open-meteo", URL, ttl=600)
    web.on(URL, (429, ""), other="1")
    with pytest.raises(LiveError):
        await live.get("open-meteo", URL, params={"other": 1})
    assert live.resting("open-meteo")
    assert (await live.get("open-meteo", URL, ttl=600)).json() == {"ok": True}


async def test_a_failure_is_not_remembered() -> None:
    web = FakeNet().on(URL, (500, ""))
    live = fetcher(web)
    with pytest.raises(LiveError):
        await live.get("open-meteo", URL, ttl=600)
    web.on(URL, {"ok": True})
    assert (await live.get("open-meteo", URL, ttl=600)).json() == {"ok": True}


async def test_the_memory_has_an_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(net, "CACHE_ENTRIES", 3)
    web = FakeNet().on(URL, lambda request: {"q": request["query"]["q"]})
    live = fetcher(web)
    for q in "abcd":
        await live.get("open-meteo", URL, params={"q": q}, ttl=600)
    await live.get("open-meteo", URL, params={"q": "d"}, ttl=600)
    assert len(web.requests) == 4  # d was remembered
    await live.get("open-meteo", URL, params={"q": "a"}, ttl=600)
    assert len(web.requests) == 5  # a, the oldest, had to go

    monkeypatch.setattr(net, "CACHE_BYTES", 80)
    big = FakeNet().on(URL, "x" * 50)
    live = fetcher(big)
    await live.get("open-meteo", URL, ttl=600)  # more than an eighth of the room: not worth keeping
    await live.get("open-meteo", URL, ttl=600)
    assert len(big.requests) == 2


async def test_nothing_about_a_request_is_logged_but_the_service(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    web = FakeNet().on(URL, (429, "zebra-secret"))
    with pytest.raises(LiveError):
        await fetcher(web).get("open-meteo", URL, params={"q": "zebra-secret", "latitude": "41.8837"})
    assert "open-meteo" in caplog.text
    assert "zebra" not in caplog.text and "41.88" not in caplog.text and URL not in caplog.text


# ---------------------------------------------------------------------------
# The switch for test machines, and the real session
# ---------------------------------------------------------------------------


async def test_with_the_switch_no_service_is_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    """``ORACLE_NO_LIVE_INFO`` keeps the real network unasked: every request ends as "offline"
    at once. Oracle's own tests run with it (tests/conftest.py)."""
    import os

    assert os.environ.get(net.DISABLE_ENV)  # set for every test
    made: list[Any] = []
    live = Fetcher(session_factory=lambda: made.append(1))  # type: ignore[arg-type,return-value]
    with pytest.raises(LiveError) as caught:
        await live.get("open-meteo", URL)
    assert (caught.value.kind, caught.value.detail) == ("offline", "switched off")
    assert made == [] and live.last("open-meteo") == "offline"
    await live.close()

    monkeypatch.setenv(net.DISABLE_ENV, "  ")  # blank: not set
    assert Fetcher()._off is False
    monkeypatch.delenv(net.DISABLE_ENV)
    assert Fetcher()._off is False
    monkeypatch.setenv(net.DISABLE_ENV, "1")
    assert Fetcher()._off is True
    assert Fetcher(fetch=FakeNet())._off is False  # a made-up network is always asked


async def test_the_real_session_talks_to_a_server_and_keeps_the_address_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(net.DISABLE_ENV)
    async with LocalSite({"/v1/forecast": (200, "application/json", b'{"ok": true}'),
                          "/gone": (404, "text/plain", b""),
                          "/away": (302, "text/plain", b"", {"Location": "http://127.0.0.1:1/x"})}) as site:
        sessions: list[aiohttp.ClientSession] = []

        def factory() -> aiohttp.ClientSession:
            sessions.append(site.session("api.example"))
            return sessions[-1]

        live = Fetcher(session_factory=factory)
        answer = await live.get("open-meteo", "http://api.example/v1/forecast", params={"latitude": "41.88"})
        assert answer.json() == {"ok": True} and answer.content_type == "application/json"
        (request,) = site.requests
        assert request["query"] == {"latitude": "41.88"}
        assert request["headers"]["User-Agent"] == HONEST_UA and "Cookie" not in request["headers"]
        with pytest.raises(LiveError) as caught:
            await live.get("open-meteo", "http://api.example/gone")
        assert caught.value.kind == "notfound"
        with pytest.raises(LiveError) as caught:  # a redirect to this PC is never followed
            await live.get("open-meteo", "http://api.example/away")
        assert caught.value.kind in ("offline", "failed")
        with pytest.raises(LiveError) as caught:  # an address on this PC is never asked
            await live.get("open-meteo", "http://127.0.0.1/v1/forecast")
        assert caught.value.kind == "offline"
        with pytest.raises(LiveError) as caught:  # nor is any port but the web's own two
            await live.get("open-meteo", f"http://127.0.0.1:{site.port}/v1/forecast")
        assert caught.value.kind == "failed"
        assert len(sessions) == 1 and len(site.requests) == 3
        await live.close()
        assert sessions[0].closed
        await live.close()  # twice is fine


async def test_nothing_listening_is_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(net.DISABLE_ENV)
    async with LocalSite() as site:
        session = site.session("api.example", extra={"down.example": [("127.0.0.1", closed_port())]})
        live = Fetcher(session_factory=lambda: session)
        with pytest.raises(LiveError) as caught:
            await live.get("open-meteo", "http://down.example/v1/forecast")
        assert caught.value.kind == "offline"
