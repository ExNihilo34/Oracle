"""Public transport and Google Maps (Oracle 3.6): ``oracle.live.transit``, ``oracle.live.gmaps``
and what ``get_directions`` and ``find_places`` make of them. The internet is
``tests.fakes_live.FakeNet``; the answers have the shape of the real services, with made-up lines."""

from __future__ import annotations

import copy
import json
import random
from datetime import datetime, timedelta
from typing import Any

import pytest

from oracle.live import gmaps, transit
from oracle.live.geo import Place
from oracle.live.maps import Nearby, Spot
from oracle.live.net import LiveError
from oracle.tools.live import FindPlacesTool, GetDirectionsTool, trip_time
from tests.fakes_live import (
    LIVE_NOW,
    LIVE_ZONE,
    PLACE_CHICAGO,
    PLACE_WRIGLEY,
    FakeNet,
    LiveWorld,
    after,
    fetcher,
    inside,
    live_kit,
    offline,
    run_live,
)

NOW = LIVE_NOW.astimezone(LIVE_ZONE)  # 4:30 PM


def at(minutes: int) -> str:
    return (LIVE_NOW + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def leg(mode: str, start: int, end: int, a: str = "START", b: str = "END", **more: Any) -> dict:
    return {"mode": mode, "startTime": at(start), "endTime": at(end), "from": {"name": a, "tz": "America/Chicago"},
            "to": {"name": b}, **more}


def journey(shift: int = 0, *, line: str = "22", **more: Any) -> dict:
    """Five minutes on foot, a bus of 20 minutes, three on foot."""
    return {"startTime": at(shift + 5), "endTime": at(shift + 33), "legs": [
        leg("WALK", shift + 5, shift + 10, b="Clark & Lake", distance=400.0),
        leg("BUS", shift + 10, shift + 30, "Clark & Lake", "Clark & Addison", routeShortName=line, headsign="Howard",
            agencyName="Example Transit", intermediateStops=[{}] * 11, scheduledStartTime=at(shift + 7), realTime=True,
            alerts=[{"headerText": "Snow route\nin effect"}]),
        leg("WALK", shift + 30, shift + 33, "Clark & Addison", distance=200.0)], **more}


async def test_a_plan_is_asked_and_read() -> None:
    web = FakeNet().on(transit.PLAN_URL, {"itineraries": [journey(20), journey()]})
    trips = await transit.Transit(fetcher(web)).plan(PLACE_CHICAGO, PLACE_WRIGLEY)
    asked = web.requests[0]
    assert asked["query"]["fromPlace"] == "41.87810,-87.62980" and asked["query"]["arriveBy"] == "false"
    assert "time" not in asked["query"]
    assert [t.start for t in trips] == [LIVE_NOW + timedelta(minutes=m) for m in (5, 25)]  # (earliest arrival first)
    walk, bus, last = trips[0].rides
    assert (walk.vehicle, walk.metres, walk.destination, last.destination) == ("walk", 400.0, "Clark & Lake", "")
    assert (bus.vehicle, bus.line, bus.headsign, bus.stops, bus.late) == ("bus", "22", "Howard", 12, 3)
    assert bus.alerts == ("Snow route in effect",) and trips[0].zone == "America/Chicago"


async def test_a_plan_for_a_time_keeps_to_it_and_puts_the_latest_departure_first() -> None:
    web = FakeNet().on(transit.PLAN_URL, {"itineraries": [journey(), journey(20), journey(60), journey(20)]})
    by = LIVE_NOW + timedelta(minutes=60)
    trips = await transit.Transit(fetcher(web)).plan(PLACE_CHICAGO, PLACE_WRIGLEY, by, arrive=True)
    assert web.requests[0]["query"]["time"] == at(60) and web.requests[0]["query"]["arriveBy"] == "true"
    assert [t.start for t in trips] == [LIVE_NOW + timedelta(minutes=m) for m in (25, 5)]


@pytest.mark.parametrize("raw", [
    {"legs": [leg("WALK", 0, 9, distance=900.0)]},  # nothing but a walk
    {"legs": [leg("BUS", 0, 9, cancelled=True)]}, {"legs": [{"mode": "BUS"}]}, {"legs": "x"}, "x", {}])
async def test_what_is_no_trip_is_left_out(raw: Any) -> None:
    web = FakeNet().on(transit.PLAN_URL, {"itineraries": [raw]})
    assert await transit.Transit(fetcher(web)).plan(PLACE_CHICAGO, PLACE_WRIGLEY) == []


async def test_an_answer_that_is_none_is_a_failure() -> None:
    for answer in ({"error": "x"}, []):
        with pytest.raises(LiveError):
            await transit.Transit(fetcher(FakeNet().on(transit.PLAN_URL, answer))).plan(PLACE_CHICAGO, PLACE_WRIGLEY)


async def test_a_run_number_is_no_line() -> None:
    names = {"displayName": "HX010000", "routeShortName": "", "routeLongName": "Heathrow Express", "tripShortName": "HX010000"}
    raw = {"legs": [leg("REGIONAL_RAIL", 0, 15, "Paddington", "Terminal 2", agencyName="Heathrow Express", **names),
                    leg("HIGHSPEED_RAIL", 20, 90, "Paris", "Lyon", displayName="TGV INOUI 6603"),
                    leg("RAIL", 95, 99, "A", "B", displayName="XR113600")]}
    trip = transit._trip(raw)
    assert trip is not None and [ride.line for ride in trip.rides] == ["Heathrow Express", "TGV INOUI 6603", ""]
    text = inside(await run_live(GetDirectionsTool, live_kit(_world(trip)), {"to": "Wrigley Field", "mode": "train"}))
    assert "train Heathrow Express from Paddington" in text  # (the line's name once, not the agency's too)


@pytest.mark.parametrize(("words", "expected"), [
    ("17:30", (20, 17, 30)), ("5:30 pm", (20, 17, 30)), ("9 am", (21, 9, 0)), ("at 16:00", (20, 16, 0)),
    ("tomorrow 9:00", (21, 9, 0)), ("tomorrow at 9am", (21, 9, 0)), ("today 9:00", (20, 9, 0)),
    ("2026-12-24 09:00", (24, 9, 0)), ("2026-12-24T09:00", (24, 9, 0)), ("12:15 am", (21, 0, 15))])
def test_trip_time(words: str, expected: tuple[int, int, int]) -> None:
    assert trip_time(words, NOW) == datetime(2026, 12, *expected, tzinfo=LIVE_ZONE)


def test_trip_time_says_when_it_is_now_and_when_it_is_nothing() -> None:
    assert trip_time("now", NOW) is None and trip_time("", NOW) is None
    for words in ("soonish", "25:00", "13 pm", "17", "tomorrow", "2026-12-24"):
        with pytest.raises(ValueError):
            trip_time(words, NOW)


def _world(*trips: transit.Trip) -> LiveWorld:
    world = LiveWorld()
    world.places["wrigley field"] = PLACE_WRIGLEY
    world.trips = list(trips)
    return world


def _trip() -> transit.Trip:
    found = transit._trip(journey())
    assert found is not None
    return found


@pytest.mark.parametrize("mode", ["transit", "bus", "train", "Subway", "public transport"])
async def test_directions_by_public_transport(mode: str) -> None:
    world = _world(_trip())
    result = await run_live(GetDirectionsTool, live_kit(world, exact=True), {"to": "Wrigley Field", "mode": mode})
    lines = inside(result).split("\n")
    assert lines[0].startswith("By public transport from Chicago") and lines[0].endswith("leaving now (Transitous)")
    assert lines[1] == "Option 1: leave 4:35 PM, arrive 5:03 PM, 28 min, no changes"
    assert "Walk" in lines[2] and "bus 22" in lines[3] and "Howard" in lines[3] and "12 stops" in lines[3]
    assert world.calls("transit") == [(PLACE_CHICAGO, PLACE_WRIGLEY, None, False)] and not world.calls("route")
    assert result.summary.startswith("22 · ")
    assert [s["site"] for s in result.sources] == ["google.com", "transitous.org"]
    assert "travelmode=transit" in result.sources[0]["url"]
    assert after(result)


async def test_directions_for_a_time_and_a_time_that_is_none() -> None:
    world = _world(_trip())
    await run_live(GetDirectionsTool, live_kit(world), {"to": "Wrigley Field", "mode": "transit", "arrive_by": "18:00"})
    when, arrive = world.calls("transit")[0][2:]
    assert (when, arrive) == (datetime(2026, 12, 20, 18, tzinfo=LIVE_ZONE), True)
    bad = await run_live(GetDirectionsTool, live_kit(world), {"to": "Wrigley Field", "mode": "bus", "depart_at": "soonish"})
    assert bad.invalid and "17:30" in bad.text
    none = await run_live(GetDirectionsTool, live_kit(_world()), {"to": "Wrigley Field", "mode": "bus"})
    assert none.ok and none.summary == "No connection found"


async def test_a_trip_names_the_other_places_that_a_name_can_mean() -> None:
    """Both with trips and without any: that there is no connection to Naples in Italy tells
    somebody who meant the one in Florida nothing."""
    naples = Place(name="Naples", lat=40.8522, lon=14.2681, region="Campania", country="Italy", country_code="IT",
                   timezone="Europe/Rome", others=("Naples, Florida, United States",))
    several = ("(The name can mean more than one place. {} Naples, Campania, Italy; if Naples, Florida, United States was "
               "meant, its full name will find it.)")
    world = _world(_trip())
    world.places["naples"] = naples
    there = await run_live(GetDirectionsTool, live_kit(world, exact=True), {"to": "Naples", "mode": "transit"})
    assert inside(there).split("\n")[1] == several.format("The trip goes to")
    back = await run_live(GetDirectionsTool, live_kit(world, exact=True), {"from": "Naples", "to": "home", "mode": "bus"})
    assert inside(back).split("\n")[1] == several.format("The trip starts in")
    world.trips = []
    none = await run_live(GetDirectionsTool, live_kit(world, exact=True), {"to": "Naples", "mode": "transit"})
    assert none.summary == "No connection found" and none.text.startswith("No connection by public transport was found")
    assert none.text.endswith("may give a way. " + several.format("The search was for a way to"))
    plain = await run_live(GetDirectionsTool, live_kit(world, exact=True), {"to": "Wrigley Field", "mode": "transit"})
    assert plain.text.endswith("may give a way.")


async def test_a_trip_goes_to_the_terminal_of_an_airport() -> None:
    """The stop is there, and not in the middle of the airfield."""
    halls = [Spot(name=f"Terminal {n}", kind="terminal", lat=lat, lon=lon, distance_km=0.3, heading=0.0)
             for n, lat, lon in ((2, 41.9773, -87.9045), (5, 41.971, -87.89))]
    world = _world(_trip())
    world.places["o'hare"] = Place(name="O'Hare International Airport (ORD)", lat=41.9796, lon=-87.9045, locality="Chicago",
                                   region="Illinois", country="United States", country_code="US", kind="airport")
    world.halls = halls
    told = "Terminal 2. On the map the airport also has Terminal 5; the airline says which terminal a flight uses.)"
    there = await run_live(GetDirectionsTool, live_kit(world, exact=True), {"to": "O'Hare", "mode": "transit"})
    assert inside(there).split("\n")[1] == f"(The trip goes to {told}"
    back = await run_live(GetDirectionsTool, live_kit(world, exact=True), {"from": "O'Hare", "to": "here", "mode": "transit"})
    assert inside(back).split("\n")[1] == f"(The trip starts at {told}"
    (_, end, *_), (start, *_) = world.calls("transit")
    assert (end.lat, end.lon) == (start.lat, start.lon) == (halls[0].lat, halls[0].lon)


# ---------------------------------------------------------------------------
# Google Maps
# ---------------------------------------------------------------------------

KEY = "AIzaTestTestTestTestTest"


def google(web: FakeNet, *, key: str = KEY, kept: dict | None = None) -> tuple[gmaps.GoogleMaps, dict]:
    box = {"kept": kept or {}}
    usage = gmaps.Usage(lambda: box["kept"], lambda new: box.update(kept=new), now=lambda: LIVE_NOW)
    return gmaps.GoogleMaps(fetcher(web), lambda: key, usage), box


CAFE = {"displayName": {"text": "Example Roasters"}, "formattedAddress": "1 Example St, Chicago",
        "location": {"latitude": 41.88, "longitude": -87.63}, "rating": 4.6, "userRatingCount": 1234,
        "priceLevel": "PRICE_LEVEL_MODERATE", "businessStatus": "OPERATIONAL",
        "currentOpeningHours": {"openNow": True, "weekdayDescriptions": [
            f"{d}: 7:00 AM – {n}:00 PM" for n, d in enumerate(("Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                                                               "Saturday", "Sunday"), 1)]},
        "googleMapsUri": "https://maps.google.com/?cid=1", "primaryTypeDisplayName": {"text": "Coffee shop"}}


async def test_the_key_goes_in_a_header_and_every_request_is_counted() -> None:
    web = FakeNet().on(gmaps.PLACES_URL, {"places": [CAFE, {"displayName": {}}, "x"]})
    maps, box = google(web)
    spots = await maps.places("coffee", PLACE_CHICAGO, country="US", now=NOW)
    asked = web.requests[0]
    assert asked["headers"]["X-Goog-Api-Key"] == KEY and KEY not in asked["url"]
    assert json.loads(asked["data"])["textQuery"] == "coffee"
    assert [(s.name, s.rating, s.ratings, s.price, s.open_now, s.today) for s in spots] == [
        ("Example Roasters", 4.6, 1234, "$$", True, "7:00 AM – 7:00 PM")]  # (it is a Sunday)
    assert box["kept"] == {"month": "2026-12", "places": 1, "routes": 0}


async def test_a_month_that_is_used_up_asks_nothing_and_a_new_one_starts_again() -> None:
    web = FakeNet().on(gmaps.PLACES_URL, {"places": []})
    maps, _box = google(web, kept={"month": "2026-12", "places": gmaps.LIMITS["places"], "routes": 0})
    assert not maps.ready("places") and maps.ready("routes")
    with pytest.raises(LiveError):
        await maps.places("coffee", PLACE_CHICAGO)
    assert not web.requests
    assert google(web, kept={"month": "2026-11", "places": 900})[0].ready("places")
    assert not google(web, key="")[0].ready("places")


async def test_a_request_that_fails_counts_too() -> None:
    maps, box = google(FakeNet().on(gmaps.ROUTES_URL, offline))
    with pytest.raises(LiveError):
        await maps.drive(PLACE_CHICAGO, PLACE_WRIGLEY)
    assert box["kept"]["routes"] == 1


def _google_route() -> dict:
    walk = {"travelMode": "WALK", "staticDuration": "150s", "distanceMeters": 200}
    ride = {"travelMode": "TRANSIT", "transitDetails": {
        "stopDetails": {"departureStop": {"name": "Lake"}, "arrivalStop": {"name": "Addison"}, "departureTime": at(10),
                        "arrivalTime": at(28)},
        "headsign": "Howard", "stopCount": 8, "transitLine": {
            "nameShort": "Red", "agencies": [{"name": "Example Transit"}], "vehicle": {"type": "SUBWAY"}}}}
    return {"localizedValues": {"transitFare": {"text": "$2.50"}}, "legs": [{"steps": [walk, walk, ride, walk]}]}


async def test_googles_transit_has_walks_fitted_around_the_rides() -> None:
    maps, _box = google(FakeNet().on(gmaps.ROUTES_URL, {"routes": [_google_route()]}))
    (trip,) = await maps.transit(PLACE_CHICAGO, PLACE_WRIGLEY, now=LIVE_NOW)
    first, ride, last = trip.rides
    assert (first.metres, first.start, first.end) == (400.0, LIVE_NOW + timedelta(minutes=5), LIVE_NOW + timedelta(minutes=10))
    assert (ride.vehicle, ride.line, ride.stops) == ("subway", "Red", 8) and trip.fare == "$2.50"
    assert last.start == LIVE_NOW + timedelta(minutes=28)


async def test_the_tools_ask_google_first_and_go_on_without_it() -> None:
    world = _world(_trip())
    kit = live_kit(world, exact=True)
    kit.google = google(FakeNet().on(gmaps.ROUTES_URL, {"routes": [_google_route()]}))[0]
    args = {"to": "Wrigley Field", "mode": "transit"}
    result = await run_live(GetDirectionsTool, kit, args)
    assert "(Google Maps)" in inside(result) and "$2.50" in inside(result) and not world.calls("transit")
    kit.google = google(FakeNet().on(gmaps.ROUTES_URL, offline))[0]
    assert "(Transitous)" in inside(await run_live(GetDirectionsTool, kit, args))

    kit.google = google(FakeNet().on(gmaps.PLACES_URL, {"places": [CAFE]}))[0]
    found = await run_live(FindPlacesTool, kit, {"what": "coffee"})
    assert "4.6" in inside(found) and "Example Roasters" in inside(found) and not world.calls("nearby")


async def test_bytes_are_sent_as_they_are() -> None:
    web = FakeNet().on("https://routes.googleapis.com/", {})
    maps, _box = google(web)
    assert await maps.drive(PLACE_CHICAGO, PLACE_WRIGLEY) is None
    assert isinstance(web.requests[0]["data"], bytes)
    assert web.requests[0]["headers"]["Content-Type"] == "application/json"


# ---------------------------------------------------------------------------
# Damaged answers
# ---------------------------------------------------------------------------

_ODD: list[Any] = [None, "", 0, -1, True, [], {}, "x", "\ud83d", "9" * 400, 10**400, 1e308, float("nan"), [None], {"a": 1},
                   "\x00", "0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z", "2026-12-20T22:30:00", "9" * 400 + "s", "-5s"]


def _paths(value: Any, path: tuple = ()) -> Any:
    yield path
    for key, part in (value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()):
        yield from _paths(part, (*path, key))


def _damaged(value: Any, chance: random.Random) -> Any:
    value = copy.deepcopy(value)
    for _ in range(chance.choice([1, 1, 2, 4])):
        path = chance.choice(list(_paths(value))[1:])
        place = value
        for key in path[:-1]:
            place = place[key]
        place[path[-1]] = copy.deepcopy(chance.choice(_ODD))
    return value


async def test_a_damaged_answer_trips_nothing_up() -> None:
    chance = random.Random(36)
    for _ in range(400):
        world = _world(_trip())
        world.spots = Nearby(spots=[], radius_km=30.0)
        kit = live_kit(world, exact=True)
        kit.live.transit = transit.Transit(fetcher(FakeNet().on(
            transit.PLAN_URL, _damaged({"itineraries": [journey(), journey(20)]}, chance))))
        results = [await run_live(GetDirectionsTool, kit, {"to": "Wrigley Field", "mode": "transit"})]
        kit.google = google(FakeNet().on(gmaps.ROUTES_URL, _damaged({"routes": [_google_route()]}, chance))
                            .on(gmaps.PLACES_URL, _damaged({"places": [CAFE, CAFE]}, chance)))[0]
        results.append(await run_live(GetDirectionsTool, kit, {"to": "Wrigley Field", "mode": "transit"}))
        results.append(await run_live(FindPlacesTool, kit, {"what": "coffee"}))
        for result in results:
            (result.text + result.summary + json.dumps(result.sources, ensure_ascii=False)).encode()
