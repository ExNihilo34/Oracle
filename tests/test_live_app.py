"""Oracle 3.4 in the app: the settings for live information, the tools a chat gets, where the
user is (found, kept between starts, shown in Settings), and one reply that looks the weather up
through the real services' code on an internet that is made up (oracle.app)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from oracle import app as app_mod
from oracle.config import Paths, ToolState
from oracle.live import Live, geo
from oracle.schema import UserError
from oracle.tools import prompt as texts
from oracle.tools.live import TOOL_NAMES
from tests import test_app as app_tests
from tests.fakes_live import (
    IP_ADDRESSES, IP_ANSWERS, OM_CHICAGO, OM_PARIS, PLACE_CHICAGO, FakeNet, fetcher, offline, weather_web,
)
from tests.test_app import loaded_in_oracle_and_llama, local, reply_of, wait_for, watching

make_app = app_tests.make_app  # the fixture: an App in a folder of its own, with the mock engine when asked

pytestmark = pytest.mark.oracle34

CHICAGO = "Chicago, Illinois, United States"
PARIS = "Paris, Île-de-France, France"
STATUS_KEYS = {"enabled", "mode", "place", "message", "ok", "at", "looking", "unitsNow"}


def _set(app: Any, **settings: Any) -> None:
    app.config.update(lambda c: c["settings"].update(settings))


def _online(app: Any, web: FakeNet, *, clock: str | None = "America/Chicago") -> FakeNet:
    """Give the app's live services an internet that is made up, and set the computer's clock
    to the zone ``clock`` (None: no clock to compare with)."""
    app.live = Live(fetcher(web))
    app.locator._geo = app.live.geo
    app.locator._local_offset = (lambda: datetime.now(ZoneInfo(clock)).utcoffset()) if clock else (lambda: None)
    return web


def ip_web() -> FakeNet:
    """An internet where the first service that is asked says the connection is in Chicago."""
    return FakeNet().on(IP_ADDRESSES["ipwho.is"], IP_ANSWERS["ipwho.is"])


def place_web() -> FakeNet:
    return (ip_web().on(geo.OPEN_METEO_GEOCODE, {"results": [OM_PARIS]}, name="Paris")
            .on(geo.OPEN_METEO_GEOCODE, {"results": [OM_CHICAGO]}, name="60601"))


@pytest.fixture
async def live_app(make_app):
    """An App whose location lookups are over before the test ends."""
    made: list[Any] = []

    async def make(**kw: Any) -> Any:
        ns = await make_app(**kw)
        made.append(ns.app)
        return ns

    yield make
    for app in made:
        await app.locator.close()
        await app.live.close()


# ---------------------------------------------------------------------------
# The settings
# ---------------------------------------------------------------------------


async def test_live_information_is_on_from_the_start_and_part_of_what_oracle_can_do(live_app) -> None:
    app = (await live_app()).app
    settings = app.settings()
    assert (settings["liveInfo"], settings["location"], settings["locationPlace"], settings["units"]) == \
        (True, "auto", "", "auto")
    assert "live" in app.status()["features"]
    assert app.toolkit.live == app._live_tools and app.toolkit.where == app._where
    # Nothing was asked on the internet to get this far: a look only starts when it is needed.
    assert app.locator._task is None and app.toolstate.location() == {}


async def test_the_live_settings_take_only_what_they_can_be(live_app) -> None:
    app = (await live_app()).app
    for bad in ({"liveInfo": "yes"}, {"liveInfo": 1}, {"liveInfo": None}):
        with pytest.raises(UserError):
            await app.update_settings(bad)
    with pytest.raises(UserError) as wrong:
        await app.update_settings({"location": "gps"})
    assert str(wrong.value) == "Your location must be one of: auto, manual, off."
    with pytest.raises(UserError) as wrong:
        await app.update_settings({"units": "imperial"})
    assert str(wrong.value) == "Units must be one of: auto, us, metric."
    for bad in ("x" * 121, "Paris\x00", "Paris\x1b[31m", 5, None, ["Paris"]):
        with pytest.raises(UserError) as wrong:
            await app.update_settings({"locationPlace": bad})
        assert str(wrong.value) == "Your place must be a city, an address or a postal code of at most 120 characters."
    assert app.settings()["locationPlace"] == "" and app.settings()["location"] == "auto"

    changed = await app.update_settings({"liveInfo": False, "location": "manual", "units": "metric",
                                         "locationPlace": "  10 Rue de Rivoli,\n  Paris \t France "})
    assert (changed["liveInfo"], changed["location"], changed["units"]) == (False, "manual", "metric")
    assert changed["locationPlace"] == "10 Rue de Rivoli, Paris France"
    assert (await app.update_settings({"locationPlace": "x" * 120}))["locationPlace"] == "x" * 120
    assert (await app.update_settings({"locationPlace": ""}))["locationPlace"] == ""


async def test_a_settings_file_written_by_hand_is_brought_into_shape(tmp_path) -> None:
    from oracle.config import normalize

    settings = normalize({"settings": {"liveInfo": "on", "location": "gps", "locationPlace": "x" * 500,
                                       "units": "kelvin"}})["settings"]
    assert (settings["liveInfo"], settings["location"], settings["locationPlace"], settings["units"]) == \
        (True, "auto", "", "auto")
    kept = normalize({"settings": {"liveInfo": False, "location": "manual", "locationPlace": " Paris,  France ",
                                   "units": "us"}})["settings"]
    assert (kept["liveInfo"], kept["location"], kept["locationPlace"], kept["units"]) == \
        (False, "manual", "Paris, France", "us")


# ---------------------------------------------------------------------------
# The tools a chat gets
# ---------------------------------------------------------------------------


async def test_a_chat_gets_the_eight_tools_on_the_apps_own_services(live_app) -> None:
    app = (await live_app()).app
    _online(app, FakeNet())
    chat = app.chat_store.create("Plans")
    tools = app._live_tools(chat, web=True, from_pc=True)
    assert [t.spec.name for t in tools] == list(TOOL_NAMES)
    kit = tools[0].kit
    assert all(t.kit is kit for t in tools) and kit.live is app.live
    assert (kit.web, kit.here_exact, kit.units, kit.zone) == (True, False, "auto", None)
    assert kit.here == app.locator.current and kit.find_here == app.locator.settle
    assert kit.region == app._region() and (kit.region == "" or (len(kit.region) == 2 and kit.region.isupper()))
    now = kit.now()
    assert now.tzinfo is not None and abs((datetime.now().astimezone() - now).total_seconds()) < 5
    _set(app, location="manual", locationPlace="Paris", units="metric")
    other = app._live_tools(chat, web=False, from_pc=False)[0].kit
    assert other is not kit and (other.web, other.here_exact, other.units) == (False, True, "metric")


async def test_the_computers_country_is_read_once_and_a_failure_means_none(live_app, monkeypatch) -> None:
    app = (await live_app()).app
    calls: list[int] = []

    def region() -> str:
        calls.append(1)
        return "FR"

    monkeypatch.setattr(app_mod.live_mod, "pc_region", region)
    assert app._region() == "FR" and app._region() == "FR" and calls == [1]
    other = (await live_app()).app

    def broken() -> str:
        raise OSError("no registry here")

    monkeypatch.setattr(app_mod.live_mod, "pc_region", broken)
    assert other._region() == "" and other._region() == ""


async def test_asking_for_the_tools_starts_the_look_for_the_users_place(live_app) -> None:
    app = (await live_app()).app
    web = _online(app, ip_web())
    assert app._where() == ("", False)  # (not known yet: the look has only just started)
    assert await app.locator.settle() == app.locator.current() and app.locator.current() is not None
    assert app._where() == (CHICAGO, False)
    assert web.hosts() == ["ipwho.is"]
    # What is known is fresh: neither the next reply nor the Settings page asks again.
    app._live_tools(app.chat_store.create("Plans"), web=False, from_pc=True)
    await app.live_status()
    await asyncio.sleep(0)
    assert web.hosts() == ["ipwho.is"]


# ---------------------------------------------------------------------------
# Where the user is: found, shown, kept
# ---------------------------------------------------------------------------


async def test_the_status_says_where_oracle_thinks_the_user_is(live_app) -> None:
    app = (await live_app()).app
    _online(app, ip_web())
    first = await app.live_status()
    assert set(first) == STATUS_KEYS
    assert (first["enabled"], first["mode"], first["place"], first["ok"], first["at"]) == (True, "auto", "", False, "")
    assert first["message"] == "Oracle hasn't looked yet." and first["looking"] is True
    await app.locator.settle()
    found = await app.live_status()
    assert (found["place"], found["ok"], found["looking"]) == (CHICAGO, True, False)
    assert found["message"] == "Found from this computer's internet connection. It is approximate."
    assert found["unitsNow"] == "°F and miles"
    assert datetime.fromisoformat(found["at"]).tzinfo is not None
    assert abs((datetime.now().astimezone() - datetime.fromisoformat(found["at"])).total_seconds()) < 60


async def test_another_device_is_told_about_the_place_in_its_own_words(live_app) -> None:
    """A paired phone's page: the same place, units and time; "this computer" becomes "the
    computer running Oracle", and a typed place is not "set by you" for whoever reads it there."""
    app = (await live_app()).app
    _online(app, place_web())
    await app.locator.settle()
    here, away = await app.live_status(), await app.live_status(from_pc=False)
    assert here["message"] == "Found from this computer's internet connection. It is approximate."
    assert away == {**here, "message": "Found from the internet connection of the computer running Oracle. "
                                       "It is approximate."}
    _set(app, location="manual", locationPlace="Paris")
    here = await app.live_locate()
    assert here["message"] == "Set by you."  # ("Check again" is for the computer itself: its words)
    away = await app.live_status(from_pc=False)
    assert away == {**here, "message": "Set on the computer running Oracle."}


@pytest.mark.parametrize(("units", "place", "said"), [
    ("auto", "Paris", "°C and kilometers"), ("us", "Paris", "°F and miles"), ("metric", "60601", "°C and kilometers"),
    ("auto", "60601", "°F and miles")])
async def test_the_status_says_which_units_are_in_use(live_app, units: str, place: str, said: str) -> None:
    app = (await live_app()).app
    _online(app, place_web())
    _set(app, location="manual", locationPlace=place, units=units)
    status = await app.live_locate()
    assert status["ok"] is True and status["unitsNow"] == said and status["message"] == "Set by you."
    assert status["place"] == (PARIS if place == "Paris" else CHICAGO)


async def test_without_a_place_the_units_go_by_the_country_the_computer_is_set_to(live_app, monkeypatch) -> None:
    app = (await live_app()).app
    _online(app, FakeNet())
    _set(app, location="off")
    for country, said in (("GB", "°C and miles"), ("DE", "°C and kilometers"), ("US", "°F and miles"),
                          ("", "°F and miles")):
        app._pc_region = country
        status = await app.live_status()
        assert status["unitsNow"] == said, country
        assert (status["mode"], status["place"], status["ok"]) == ("off", "", False)
        assert status["message"] == "Oracle doesn't use a location."


async def test_check_now_looks_again_and_tells_every_open_page(live_app) -> None:
    app = (await live_app()).app
    web = _online(app, ip_web())
    told: list[int] = []
    assert app.locator._on_change == app._emit  # (a new status goes to every open page)
    app.locator._on_change = lambda: told.append(1)
    status = await app.live_locate()
    assert (status["place"], status["ok"], status["looking"]) == (CHICAGO, True, False) and told == [1]
    assert web.hosts() == ["ipwho.is"]
    again = await app.live_locate()  # ("Check now" asks even when what is known is fresh)
    assert again["place"] == CHICAGO and len(web.to("ipwho.is")) == 2
    assert told == [1], "nothing changed, so nothing is announced"


async def test_a_change_of_the_location_settings_is_looked_up_at_once(live_app) -> None:
    app = (await live_app()).app
    web = _online(app, place_web())
    await app.update_settings({"location": "manual", "locationPlace": "Paris"})
    await wait_for(lambda: app.locator.current() is not None, what="the place that was typed")
    assert app._where() == (PARIS, True)
    assert [r["query"]["name"] for r in web.to("geocoding-api.open-meteo.com")] == ["Paris"]
    status = await app.live_status()
    assert (status["mode"], status["place"], status["message"]) == ("manual", PARIS, "Set by you.")
    # Back to automatic: the place that was typed is no longer used, and the connection is asked.
    await app.update_settings({"location": "auto"})
    await wait_for(lambda: app._where() == (CHICAGO, False), what="the place of the connection")
    # Off: no place, and nothing more is asked.
    asked = len(web.requests)
    await app.update_settings({"location": "off"})
    assert app._where() == ("", False) and (await app.live_status())["message"] == "Oracle doesn't use a location."
    await app.update_settings({"liveInfo": False, "location": "auto"})
    assert app._where() == ("", False) and (await app.live_status())["enabled"] is False
    await asyncio.sleep(0.05)
    assert len(web.requests) == asked
    # A setting that has nothing to do with the place starts no look.
    await app.update_settings({"liveInfo": True, "location": "off", "units": "metric"})
    await asyncio.sleep(0.05)
    assert len(web.requests) == asked


async def test_a_place_nobody_knows_and_a_computer_that_is_not_connected_say_so(live_app) -> None:
    app = (await live_app()).app
    _online(app, FakeNet().on(geo.OPEN_METEO_GEOCODE, {"results": []}).on(geo.NOMINATIM_SEARCH, [])
            .on(geo.PHOTON_SEARCH, {"features": []}))
    _set(app, location="manual", locationPlace="Zzyzzyva Qwrt")
    status = await app.live_locate()
    assert (status["ok"], status["place"]) == (False, "")
    assert status["message"] == "Oracle couldn't find that place. Try a city and country, or a postal code."
    _set(app, locationPlace="")
    assert (await app.live_locate())["message"] == "Type a city, an address or a postal code."

    away = (await live_app()).app
    net = FakeNet()
    for address in IP_ADDRESSES.values():
        net.on(address, offline)
    _online(away, net)
    status = await away.live_locate()
    assert (status["ok"], status["place"]) == (False, "")
    assert status["message"] == ("Oracle couldn't look: this computer doesn't seem to be connected to the "
                                 "internet.")
    assert away._where() == ("", False)


async def test_a_connection_that_points_to_another_time_zone_is_not_used(live_app) -> None:
    """A VPN: the connection says Chicago, the computer's clock says Paris."""
    app = (await live_app()).app
    _online(app, ip_web(), clock="Europe/Paris")
    app._pc_region = "FR"
    status = await app.live_locate()
    assert (status["ok"], status["place"]) == (False, "") and app._where() == ("", False)
    assert status["message"] == ("This computer's internet connection points to Chicago, Illinois, United States, "
                                 "but its clock is set to another time zone, so Oracle isn't using that (a VPN does "
                                 "this). You can type your place instead.")
    # (The units then go by the country the computer is set to, not by the place that isn't used.)
    assert status["unitsNow"] == "°C and kilometers"


async def test_the_place_is_kept_between_starts_and_never_written_to_the_log(live_app, tmp_path, caplog) -> None:
    app = (await live_app()).app
    _online(app, place_web())
    with caplog.at_level(logging.DEBUG):
        _set(app, location="manual", locationPlace="60601")
        await app.live_locate()
        assert app._where() == (CHICAGO, True)
        await app.live_status()
        app._live_tools(app.chat_store.create("Plans"), web=False, from_pc=True)
    for secret in ("60601", "Chicago", "Illinois", "41.8", "87.6"):
        assert secret not in caplog.text, secret
    kept = ToolState(app.paths.toolstate_file).location()
    assert kept["mode"] == "manual" and kept["query"] == "60601" and kept["place"]["name"] == "Chicago"

    # The next start reads it back and asks nobody.
    again = app_mod.App(Paths.at(app.paths.data_dir), headless=True, port=app_tests.free_port())
    try:
        web = _online(again, FakeNet())
        assert again._where() == (CHICAGO, True)
        status = await again.live_status()
        assert (status["place"], status["ok"], status["looking"]) == (CHICAGO, True, False)
        assert web.requests == []
    finally:
        await again.locator.close()
        await again.live.close()


async def test_closing_the_app_ends_a_look_that_is_under_way(live_app) -> None:
    app = (await live_app()).app
    gate = asyncio.Event()

    async def slow(url: str, **kw: Any) -> Any:
        await gate.wait()
        raise AssertionError("never answered")

    app.live = Live(fetcher(slow))
    app.locator._geo = app.live.geo
    app._where()
    task = app.locator._task
    assert task is not None and not task.done()
    await app.locator.close()
    assert task.cancelled() or task.done()
    assert app._where() == ("", False)


# ---------------------------------------------------------------------------
# A reply
# ---------------------------------------------------------------------------


async def _ready(live_app, tmp_path, web: FakeNet, **settings: Any):
    """An app whose loaded model can call tools and has 32,768 tokens of context."""
    ns = await live_app(router=True, local_models=[local("qwen", str(tmp_path / "qwen.gguf"))])
    _set(ns.app, **settings)
    _online(ns.app, web)
    sent: list[dict] = []
    real = ns.app.chat_manager._complete

    async def complete(model_id: str, messages: list[dict], on_delta: Any, **more: Any) -> dict:
        sent.append({"messages": messages, **more})
        return await real(model_id, messages, on_delta, **more)

    ns.app.chat_manager._complete = complete
    watch = watching(ns.app)
    await watch.__aenter__()
    await ns.app.select_model("qwen")
    await loaded_in_oracle_and_llama(ns, "qwen")
    return ns.app, sent, watch


async def _reply(app: Any, chat_id: str, text: str) -> dict:
    await app.send_message(chat_id, text)
    done = await reply_of(app, chat_id)
    assert done["type"] == "done", done
    return done["message"]


def _tool_names(request: dict) -> list[str]:
    return [t["function"]["name"] for t in (request.get("extra") or {}).get("tools") or []]


async def test_an_ordinary_reply_is_offered_the_live_tools_and_told_where_the_user_is(live_app, tmp_path) -> None:
    app, sent, watch = await _ready(live_app, tmp_path, ip_web())
    try:
        await app.live_locate()
        chat = await app.create_chat()
        message = await _reply(app, chat["id"], "Hello there")
        assert message["content"].strip() and not message.get("steps") and not message.get("notices")
        request = sent[-1]
        assert _tool_names(request) == list(TOOL_NAMES)
        system = request["messages"][0]
        assert system["role"] == "system"
        assert texts.location_note(CHICAGO, exact=False) in system["content"]
        assert "You can look up live information with get_weather, find_places" in system["content"]
        # What the chat keeps is what the person wrote, and nothing about the place.
        kept = (await app.get_chat(chat["id"]))["messages"]
        assert kept[0]["content"] == "Hello there" and "Chicago" not in str(kept)

        _set(app, liveInfo=False)
        await _reply(app, chat["id"], "Hello again")
        request = sent[-1]
        assert _tool_names(request) == []
        assert all("Chicago" not in str(m.get("content")) and "live information" not in str(m.get("content"))
                   for m in request["messages"] if m["role"] == "system")
    finally:
        await watch.__aexit__(None, None, None)


async def test_the_question_that_started_this_is_answered_with_the_weather(live_app, tmp_path) -> None:
    """A person who only gave a postal code gets the weather of that place: the model's call goes
    through the tool, the place finder and the forecast as in the running app."""
    web = weather_web(days=3)
    web.on(geo.OPEN_METEO_GEOCODE, {"results": [OM_CHICAGO]}, name="60601")
    app, sent, watch = await _ready(live_app, tmp_path, web, location="off")
    try:
        chat = await app.create_chat()
        message = await _reply(app, chat["id"], 'mock:tool get_weather {"place": "60601"}')
        (step,) = message["steps"]
        assert (step["kind"], step["tool"], step["status"], step["title"]) == \
            ("weather", "get_weather", "done", "Checked the weather")
        assert step["detail"] == "60601" and step["result"].endswith("· Open-Meteo")
        assert message["stepsSummary"].endswith("Checked the weather") and not message.get("notices")
        (source,) = message["sources"]
        assert source["site"] == "open-meteo.com" and source["n"] == 1
        result = next(m for m in sent[-1]["messages"] if m["role"] == "tool")
        assert "Weather for Chicago, Illinois, United States (from Open-Meteo;" in result["content"]
        assert result["content"].startswith("<<live data ") and "cite it like [1]" in result["content"]
        assert "api.open-meteo.com" in web.hosts() and "geocoding-api.open-meteo.com" in web.hosts()
        # No place of the user's own was looked up for this: the setting says off.
        assert not any(host in web.hosts() for host in ("ipwho.is", "get.geojs.io", "ipinfo.io"))
    finally:
        await watch.__aexit__(None, None, None)


async def test_a_question_about_here_uses_the_place_oracle_found(live_app, tmp_path) -> None:
    web = weather_web(days=3)
    web.on(IP_ADDRESSES["ipwho.is"], IP_ANSWERS["ipwho.is"])
    app, sent, watch = await _ready(live_app, tmp_path, web)
    try:
        chat = await app.create_chat()
        # The very first reply: the place is only just being found, and the tool waits for it.
        message = await _reply(app, chat["id"], "mock:tool get_weather {}")
        (step,) = message["steps"]
        assert (step["status"], step["title"]) == ("done", "Checked the weather")
        result = next(m for m in sent[-1]["messages"] if m["role"] == "tool")
        assert "Weather for Chicago, Illinois, United States (from Open-Meteo;" in result["content"]
        assert "roughly" in result["content"]  # (it says that the place is only the town of the connection)
        assert app._where() == (CHICAGO, False) and len(web.to("ipwho.is")) == 1
    finally:
        await watch.__aexit__(None, None, None)


async def test_without_a_place_the_tool_says_so_and_the_reply_goes_on(live_app, tmp_path) -> None:
    app, sent, watch = await _ready(live_app, tmp_path, FakeNet(), location="off")
    try:
        chat = await app.create_chat()
        message = await _reply(app, chat["id"], "mock:tool get_weather {}")
        (step,) = message["steps"]
        assert (step["kind"], step["status"]) == ("weather", "error")
        assert step["error"] == ("Oracle doesn't know where you are. Name a place, or set your location in Settings "
                                 "→ Tools.")
        result = next(m for m in sent[-1]["messages"] if m["role"] == "tool")
        assert result["content"].startswith("Oracle does not know where the user is, so this needs a place")
        assert message["content"].strip() and not message.get("sources")
        # The step keeps the title it ran under, and the row says that the weather was not checked.
        assert step["title"] == "Checking the weather" and message["stepsSummary"] == "Couldn't check the weather"
        # Nothing on the internet failed, and the model was told to ask: no line under the answer.
        assert "outage" not in step and not message.get("notices")
    finally:
        await watch.__aexit__(None, None, None)


async def test_a_weather_service_that_does_not_answer_is_said_under_the_reply(live_app, tmp_path) -> None:
    """The model answers anyway (a small one may well make the weather up): the reply says in a
    quiet line that the lookup didn't work, so the answer can't pass for a live one."""
    web = FakeNet().on(geo.OPEN_METEO_GEOCODE, {"results": [OM_CHICAGO]}, name="60601").on("https://", (503, ""))
    app, sent, watch = await _ready(live_app, tmp_path, web, location="off")
    try:
        chat = await app.create_chat()
        message = await _reply(app, chat["id"], 'mock:tool get_weather {"place": "60601"}')
        (step,) = message["steps"]
        assert (step["kind"], step["status"], step["outage"]) == ("weather", "error", True)
        assert step["error"] == "Open-Meteo didn't answer." and "result" not in step
        result = next(m for m in sent[-1]["messages"] if m["role"] == "tool")
        assert result["content"] == ("Open-Meteo did not answer, so this could not be looked up. Any number given "
                                     "without it would be a guess.")
        assert message["content"].strip() and not message.get("sources")
        assert message["stepsSummary"] == "Couldn't check the weather"
        assert message["notices"] == ["The weather lookup didn't work this time, so this answer comes from what the "
                                      "model already knows."]
        # What is kept in the chat's file is the same, so every device shows the line later too.
        kept = (await app.get_chat(chat["id"]))["messages"][-1]
        assert kept["notices"] == message["notices"] and kept["steps"][0]["outage"] is True
    finally:
        await watch.__aexit__(None, None, None)


def test_the_place_of_the_tests_is_the_one_the_other_files_use() -> None:
    assert PLACE_CHICAGO.label() == CHICAGO
