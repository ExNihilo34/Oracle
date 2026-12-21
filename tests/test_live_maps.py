"""Places nearby and routes (``oracle.live.maps``): what the words mean, what is asked of whom,
and how the answers are put together. The internet is ``tests.fakes_live.FakeNet``.
"""

from __future__ import annotations

from typing import Any

import pytest

from oracle.live import maps
from oracle.live.geo import Place
from oracle.live.maps import Maps, Nearby, Route, Spot, Step, kind_of
from oracle.live.net import LiveError
from tests.fakes_live import FakeNet, fetcher, offline, osm_poi, osrm_route, osrm_step, photon_poi

HERE = Place(name="Chicago", lat=41.8781, lon=-87.6298, country_code="US")
WRIGLEY = Place(name="Wrigley Field", lat=41.94841, lon=-87.65533, kind="poi")

# Four cafes straight north of the centre: about 0.1, 0.6, 5.8 and 19 km away.
NEAR = dict(name="Example Coffee", lat=41.8790, lon=-87.6300, ref=1)
WALK = dict(name="Bean There", lat=41.8830, lon=-87.6300, ref=2)
RIDE = dict(name="Far Roasters", lat=41.9300, lon=-87.6300, ref=3)
EDGE = dict(name="Edge Cafe", lat=42.0500, lon=-87.6300, ref=4)


def box_km(request: dict[str, Any]) -> float:
    """Half the height of the box a request to Nominatim asked for, in kilometres."""
    _left, top, _right, bottom = (float(n) for n in request["query"]["viewbox"].split(","))
    return round((top - bottom) / 2 * 111.0, 1)


def boxes(web: FakeNet) -> list[tuple[str, float]]:
    """(the words, the size of the box) of every request to Nominatim, in order."""
    return [(r["query"]["q"], box_km(r)) for r in web.to("nominatim.openstreetmap.org")]


def by_box(answers: dict[float, list[dict]]) -> Any:
    """An answer of Nominatim's that depends on how large a box was asked for."""
    return lambda request: answers.get(box_km(request), [])


# ---------------------------------------------------------------------------
# What the words mean
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("what", "kind", "tag"), [
    ("coffee", "cafe", "amenity:cafe"), ("Café", "cafe", "amenity:cafe"), ("coffee shops", "cafe", "amenity:cafe"),
    ("best coffee shops near me", "cafe", "amenity:cafe"), ("a good restaurant nearby", "restaurant",
                                                           "amenity:restaurant"),
    ("places to eat", "restaurant", "amenity:restaurant"), ("somewhere to eat", "restaurant", "amenity:restaurant"),
    ("gas", "fuel", "amenity:fuel"), ("nearest gas station", "fuel", "amenity:fuel"),
    ("pharmacies", "pharmacy", "amenity:pharmacy"), ("ATMs", "atm", "amenity:atm"),
    ("churches", "church", "amenity:place_of_worship"), ("grocery stores", "supermarket", "shop:supermarket"),
    ("EV charging", "charging station", "amenity:charging_station"), ("gym", "gym", "leisure:fitness_centre"),
    ("things to do", "attraction", "tourism:attraction"), ("public toilet", "toilets", "amenity:toilets"),
])
def test_a_kind_of_place_is_searched_by_its_kind(what: str, kind: str, tag: str) -> None:
    assert kind_of(what) == [(kind, kind, tag)]


@pytest.mark.parametrize(("what", "words"), [
    ("Starbucks", "starbucks"), ("pizza", "pizza"), ("Whole Foods", "whole foods"), ("Trader Joe's", "trader joe s"),
    ("the best tacos near me", "tacos"), ("Costco gas", "costco gas"), ("Central Park", "central park"),
    ("Bank of Example", "bank of example"),
])
def test_a_name_is_searched_by_its_words(what: str, words: str) -> None:
    assert kind_of(what) == [(words, "", "")]


def test_a_kind_inside_a_longer_phrase_is_tried_three_ways() -> None:
    assert kind_of("sushi restaurant") == [("sushi restaurant", "", ""), ("sushi", "restaurant", "amenity:restaurant"),
                                           ("restaurant", "restaurant", "amenity:restaurant")]
    assert kind_of("Shell gas station") == [("shell gas station", "", ""), ("shell", "fuel", "amenity:fuel"),
                                            ("fuel", "fuel", "amenity:fuel")]
    assert kind_of("pharmacy CVS") == [("pharmacy cvs", "", ""), ("cvs", "pharmacy", "amenity:pharmacy"),
                                       ("pharmacy", "pharmacy", "amenity:pharmacy")]
    # Words that narrow a kind down but are in no name: the phrase, then the kind alone.
    assert kind_of("24 hour pharmacy") == [("24 hour pharmacy", "", ""), ("pharmacy", "pharmacy", "amenity:pharmacy")]
    assert kind_of("kid friendly restaurants") == [("kid friendly restaurants", "", ""),
                                                   ("restaurant", "restaurant", "amenity:restaurant")]


@pytest.mark.parametrize("what", ["", "   ", "?!", "\n"])
def test_no_words_no_search(what: str) -> None:
    assert kind_of(what) == []


# ---------------------------------------------------------------------------
# Places nearby
# ---------------------------------------------------------------------------


async def test_two_services_are_asked_and_the_nearest_come_first() -> None:
    web = FakeNet()
    web.on(maps.NOMINATIM_SEARCH, by_box({
        2.5: [osm_poi(**WALK, opening_hours="Mo-Fr 07:00-19:00; Sa 08:00-18:00", phone="+1-312-555-0100",
                      website="https://beanthere.example.org", cuisine="coffee_shop;bakery"), osm_poi(**NEAR)],
        8.0: [osm_poi(**NEAR), osm_poi(**RIDE, osm_type="way", opening_hours="24/7", road="North Example Street",
                                       number="2200")]}))
    web.on(maps.PHOTON_SEARCH, {"features": [photon_poi(**NEAR, street="West Example Street", housenumber="12"),
                                             photon_poi(**RIDE, osm_type="W"), photon_poi(**WALK),
                                             photon_poi(**EDGE)]})
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    assert isinstance(found, Nearby)
    assert (found.radius_km, found.words, found.kind, found.loose) == (8.0, "cafe", "cafe", False)
    assert [s.name for s in found.spots] == ["Example Coffee", "Bean There", "Far Roasters"]  # (19 km is too far)
    near, walk, ride = found.spots
    # Of two entries for one place, the one that knows more stays.
    assert near == Spot(name="Example Coffee", kind="cafe", lat=41.879, lon=-87.63,
                        distance_km=pytest.approx(0.111, abs=0.002), heading=pytest.approx(0.0, abs=0.01),
                        address="12 West Example Street", town="Chicago", osm="node/1")
    assert (walk.hours, walk.phone, walk.website, walk.cuisine) == (
        "Mo-Fr 07:00-19:00; Sa 08:00-18:00", "+1-312-555-0100", "https://beanthere.example.org",
        "coffee shop, bakery")
    assert (ride.hours, ride.address, ride.osm) == ("24/7", "2200 North Example Street", "way/3")
    assert 5.7 < ride.distance_km < 5.9
    assert boxes(web) == [("cafe", 2.5), ("cafe", 8.0)]  # too few in the first box: once more, wider


async def test_what_leaves_the_pc_for_a_search_nearby() -> None:
    web = FakeNet().on(maps.NOMINATIM_SEARCH, []).on(maps.PHOTON_SEARCH, {"features": []})
    exact = Place(name="Home", lat=41.878113, lon=-87.629799)
    found = await Maps(fetcher(web)).nearby("Coffee shops near me!", exact)
    assert found == Nearby([], 30.0, words="cafe", kind="cafe")
    first = web.to("nominatim.openstreetmap.org")[0]["query"]
    assert {k: v for k, v in first.items() if k != "viewbox"} == {
        "q": "cafe", "format": "jsonv2", "addressdetails": "1", "extratags": "1", "limit": "30", "bounded": "1",
        "layer": "poi,railway,natural,manmade", "accept-language": "en"}
    (photon,) = web.to("photon.komoot.io")
    assert photon["query"] == {"q": "cafe", "lat": "41.878", "lon": "-87.63", "limit": "30", "lang": "en",
                               "osm_tag": "amenity:cafe"}
    assert boxes(web) == [("cafe", 2.5), ("cafe", 8.0), ("cafe", 30.0)]
    # The point is sent to about a hundred metres; the user's own words are not sent at all.
    assert all("41.878113" not in r["url"] and "near" not in r["url"] for r in web.requests)


async def test_enough_in_the_first_box_is_enough() -> None:
    web = FakeNet().on(maps.NOMINATIM_SEARCH, [osm_poi(**NEAR), osm_poi(**WALK),
                                               osm_poi("Third Cup", 41.8800, -87.6300, ref=5)])
    web.on(maps.PHOTON_SEARCH, {"features": [photon_poi(**RIDE)]})
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    assert found.radius_km == 2.5 and len(found.spots) == 3 and boxes(web) == [("cafe", 2.5)]


@pytest.mark.parametrize(("limit", "came"), [(0, 1), (1, 1), (5, 5), (99, 12)])
async def test_at_most_a_dozen_places_come_back(limit: int, came: int) -> None:
    rows = [osm_poi(f"Cafe {i}", 41.8785 + i * 0.0005, -87.6300, ref=100 + i) for i in range(20)]
    web = FakeNet().on(maps.NOMINATIM_SEARCH, rows).on(maps.PHOTON_SEARCH, {"features": []})
    found = await Maps(fetcher(web)).nearby("coffee", HERE, limit=limit)
    assert [s.name for s in found.spots] == [f"Cafe {i}" for i in range(came)]


async def test_a_name_is_searched_without_a_kind() -> None:
    web = FakeNet().on(maps.NOMINATIM_SEARCH, [osm_poi("Starbucks", 41.8790, -87.6300, ref=7)])
    web.on(maps.PHOTON_SEARCH, {"features": [photon_poi("Starbucks", 41.8795, -87.6300, ref=8),
                                             photon_poi("Starbucks", 41.8799, -87.6300, ref=9)]})
    found = await Maps(fetcher(web)).nearby("Starbucks", HERE)
    assert (found.words, found.kind, len(found.spots)) == ("starbucks", "", 3)
    assert "osm_tag" not in web.to("photon.komoot.io")[0]["query"]


async def test_places_of_the_kind_come_before_places_merely_named_like_it() -> None:
    web = FakeNet().on(maps.NOMINATIM_SEARCH, [
        osm_poi("The Pharmacy Museum", 41.8785, -87.6300, sort="museum", category="tourism", ref=11),
        osm_poi("Example Pharmacy", 41.8830, -87.6300, sort="pharmacy", ref=12),
        osm_poi("Corner Drugs", 41.8860, -87.6300, sort="pharmacy", ref=13)])
    web.on(maps.PHOTON_SEARCH, {"features": []})
    found = await Maps(fetcher(web)).nearby("pharmacy", HERE)
    assert [s.name for s in found.spots] == ["Example Pharmacy", "Corner Drugs", "The Pharmacy Museum"]
    gym = FakeNet().on(maps.NOMINATIM_SEARCH, [
        osm_poi("Gym Street Diner", 41.8785, -87.6300, sort="restaurant", ref=14),
        osm_poi("Example Fitness", 41.8830, -87.6300, sort="fitness_centre", category="leisure", ref=15)])
    gym.on(maps.PHOTON_SEARCH, {"features": []})
    assert [s.kind for s in (await Maps(fetcher(gym)).nearby("gym", HERE)).spots] == ["fitness centre", "restaurant"]


async def test_a_phrase_is_tried_as_a_name_then_within_its_kind_then_as_the_kind() -> None:
    def nominatim(request: dict[str, Any]) -> list[dict]:
        return [osm_poi("Example Sushi", 41.8830, -87.6300, sort="restaurant", ref=21, cuisine="sushi")] \
            if request["query"]["q"] == "sushi" else []

    web = FakeNet().on(maps.NOMINATIM_SEARCH, nominatim).on(maps.PHOTON_SEARCH, {"features": []})
    found = await Maps(fetcher(web)).nearby("sushi restaurant", HERE)
    assert (found.words, found.kind, found.loose) == ("sushi", "restaurant", False)
    assert [s.name for s in found.spots] == ["Example Sushi"]
    assert boxes(web) == [("sushi restaurant", 30.0), ("sushi", 30.0)]  # each reading once, in the widest box
    assert [(r["query"]["q"], r["query"].get("osm_tag")) for r in web.to("photon.komoot.io")] == [
        ("sushi restaurant", None), ("sushi", "amenity:restaurant")]


async def test_when_the_words_find_nothing_the_kind_alone_is_shown_and_said_to_be_loose() -> None:
    def nominatim(request: dict[str, Any]) -> list[dict]:
        return [osm_poi("Example Diner", 41.8790, -87.6300, sort="restaurant", ref=31)] \
            if request["query"]["q"] == "restaurant" else []

    web = FakeNet().on(maps.NOMINATIM_SEARCH, nominatim).on(maps.PHOTON_SEARCH, {"features": []})
    found = await Maps(fetcher(web)).nearby("Ethiopian restaurant", HERE)
    assert (found.words, found.kind, found.loose) == ("restaurant", "restaurant", True)
    assert [q for q, _km in boxes(web)][:3] == ["ethiopian restaurant", "ethiopian", "restaurant"]

    nothing = FakeNet().on(maps.NOMINATIM_SEARCH, []).on(maps.PHOTON_SEARCH, {"features": []})
    found = await Maps(fetcher(nothing)).nearby("Ethiopian restaurant", HERE)
    assert found.spots == [] and found.loose and found.radius_km == 30.0


async def test_one_service_alone_is_enough() -> None:
    features = {"features": [photon_poi(**NEAR), photon_poi(**RIDE), photon_poi(**EDGE)]}
    web = FakeNet().on(maps.NOMINATIM_SEARCH, (429, "")).on(maps.PHOTON_SEARCH, features)
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    # Photon has no box: what it found within the widest one counts.
    assert [s.name for s in found.spots] == ["Example Coffee", "Far Roasters", "Edge Cafe"]
    assert found.radius_km == 30.0 and len(web.to("nominatim.openstreetmap.org")) == 1

    web = FakeNet().on(maps.NOMINATIM_SEARCH, [osm_poi(**NEAR)]).on(maps.PHOTON_SEARCH, offline)
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    assert [s.name for s in found.spots] == ["Example Coffee"] and found.radius_km == 30.0


async def test_a_search_that_stops_answering_while_widening_keeps_what_it_has() -> None:
    answers = iter([[osm_poi(**NEAR)], (429, "")])
    web = FakeNet().on(maps.NOMINATIM_SEARCH, lambda _request: next(answers))
    web.on(maps.PHOTON_SEARCH, {"features": [photon_poi(**RIDE)]})
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    assert [s.name for s in found.spots] == ["Example Coffee", "Far Roasters"] and found.radius_km == 30.0


async def test_when_neither_service_answers_the_search_fails() -> None:
    web = FakeNet().on(maps.NOMINATIM_SEARCH, (429, "")).on(maps.PHOTON_SEARCH, offline)
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(web)).nearby("coffee", HERE)
    assert (caught.value.kind, caught.value.service) == ("blocked", "nominatim")
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(FakeNet())).nearby("  ", HERE)
    assert caught.value.kind == "notfound"


async def test_a_fault_in_reading_is_not_swallowed() -> None:
    def broken(_request: dict[str, Any]) -> Any:
        raise KeyError("a bug")

    web = FakeNet().on(maps.NOMINATIM_SEARCH, broken).on(maps.PHOTON_SEARCH, {"features": []})
    with pytest.raises(KeyError):
        await Maps(fetcher(web)).nearby("coffee", HERE)


def test_rows_that_are_no_place_to_go_are_left_out() -> None:
    centre = (41.878, -87.630)
    assert maps.nominatim_spot(osm_poi("North Example Street", 41.88, -87.63, category="highway",
                                       sort="residential"), *centre) is None
    assert maps.nominatim_spot(osm_poi("Chicago", 41.88, -87.63, category="boundary", sort="administrative"),
                               *centre) is None
    assert maps.nominatim_spot(osm_poi("", 41.88, -87.63), *centre) is None
    for odd in (None, "row", {}, {"name": "Nowhere", "lat": "x", "lon": "1"},
                {"name": "Null Island", "lat": "0", "lon": "0", "category": "amenity"}):
        assert maps.nominatim_spot(odd, *centre) is None
    street = photon_poi("North Example Street", 41.88, -87.63, key="highway", value="residential")
    town = photon_poi("Oak Park", 41.88, -87.78, key="place", value="town")
    district = {**photon_poi("The Loop", 41.88, -87.63, key="tourism", value="attraction")}
    district["properties"]["type"] = "district"
    for odd in (street, town, district, photon_poi("", 41.88, -87.63), None, {}, {"geometry": {"coordinates": [1]}}):
        assert maps.photon_spot(odd, *centre) is None


def test_a_row_is_read_with_care() -> None:
    row = osm_poi("Example\nCafe\u202e " + "x" * 200, 41.8790, -87.6300, ref=41, road="West Example Street",
                  number="12", contact_phone="+1 312 555 0100", website="https://cafe.example.org/" + "w" * 400,
                  opening_hours="Mo-Su 06:00-22:00 " + "h" * 400, cuisine="coffee_shop;" + "c" * 200)
    spot = maps.nominatim_spot(row, 41.878, -87.630)
    assert "\n" not in spot.name and "\u202e" not in spot.name and len(spot.name) == 100
    assert (spot.address, spot.phone) == ("12 West Example Street", "+1 312 555 0100")
    assert (len(spot.website), len(spot.hours), len(spot.cuisine)) == (200, 160, 60)
    assert maps.nominatim_spot({**row, "osm_id": "41"}, 41.878, -87.630).osm == ""  # (not a number: no page)
    assert maps.nominatim_spot({**row, "osm_type": "x"}, 41.878, -87.630).osm == ""


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

DRIVE = [
    osrm_step("depart", name="North Clark Street", metres=400.0, bearing_after=2),
    osrm_step("turn", "left", "West Example Street", 800.0),
    osrm_step("new name", "straight", "West Example Avenue", 300.0),
    osrm_step("continue", "straight", "", 50.0),  # (no words: part of the way before)
    osrm_step("on ramp", "slight right", "", 250.0, ref="I 90"),
    osrm_step("merge", "slight left", "Kennedy Expressway", 5_000.0, ref="I 90"),
    osrm_step("off ramp", "slight right", "", 300.0, destinations="Addison Street"),
    osrm_step("fork", "slight left", "West Addison Street", 100.0),
    osrm_step("roundabout", "right", "North Example Circle", 60.0, exit=2),
    osrm_step("exit roundabout", "right", "North Example Circle", 40.0),
    osrm_step("end of road", "right", "North Sheffield Avenue", 500.0),
    osrm_step("turn", "uturn", "North Sheffield Avenue", 20.0),
    osrm_step("turn", "sharp left", "West Waveland Avenue", 200.0),
    osrm_step("arrive", "right", "West Waveland Avenue", 0.0),
]


async def test_a_route_by_car_with_its_turns_in_words() -> None:
    web = FakeNet().on("https://routing.openstreetmap.de/routed-car/", osrm_route(DRIVE))
    route = await Maps(fetcher(web)).route(HERE, WRIGLEY)
    assert isinstance(route, Route)
    assert (route.mode, route.metres, route.seconds, route.service) == ("drive", 9_100.0, 840.0, "osrm")
    assert route.via == "North Clark Street, West Addison Street" and route.more_steps == 0
    assert route.steps == [
        Step("Head N on North Clark Street", 400.0),
        Step("Turn left onto West Example Street", 800.0),
        Step("Continue onto West Example Avenue", 350.0),
        Step("Take the ramp onto I 90", 250.0),
        Step("Merge onto Kennedy Expressway (I 90)", 5_000.0),
        Step("Take the exit on the right toward Addison Street", 300.0),
        Step("Keep left at the fork onto West Addison Street", 100.0),
        Step("At the roundabout, take the second exit onto North Example Circle", 100.0),
        Step("At the end of the road, turn right onto North Sheffield Avenue", 500.0),
        Step("Make a U-turn onto North Sheffield Avenue", 20.0),
        Step("Turn sharp left onto West Waveland Avenue", 200.0),
    ]
    (request,) = web.requests
    assert request["url"].startswith("https://routing.openstreetmap.de/routed-car/route/v1/driving/"
                                     "-87.62980,41.87810;-87.65533,41.94841?")
    assert request["query"] == {"overview": "false", "steps": "true"} and request["timeout"] == 20.0


@pytest.mark.parametrize(("mode", "address"), [
    ("bike", "https://routing.openstreetmap.de/routed-bike/route/v1/driving/"),
    ("walk", "https://routing.openstreetmap.de/routed-foot/route/v1/driving/"),
    ("drive", "https://routing.openstreetmap.de/routed-car/route/v1/driving/"),
    ("teleport", "https://routing.openstreetmap.de/routed-car/route/v1/driving/"),  # (unknown: by car)
])
async def test_each_way_of_travelling_has_its_router(mode: str, address: str) -> None:
    web = FakeNet().on(address, osrm_route([osrm_step("depart", name="North Clark Street", bearing_after=180)]))
    route = await Maps(fetcher(web)).route(HERE, WRIGLEY, mode)
    assert route.mode == (mode if mode in maps.MODES else "drive") and len(web.requests) == 1
    assert route.steps == [Step("Head S on North Clark Street", 100.0)]


async def test_a_second_router_is_asked_for_a_car_when_the_first_is_down() -> None:
    web = FakeNet().on("https://routing.openstreetmap.de/", (503, ""))
    web.on("https://router.project-osrm.org/route/v1/driving/", osrm_route([]))
    route = await Maps(fetcher(web)).route(HERE, WRIGLEY)
    assert (route.service, route.steps) == ("osrm-demo", [])
    with pytest.raises(LiveError) as caught:  # on foot there is no second one
        await Maps(fetcher(FakeNet().on("https://routing.openstreetmap.de/", (503, "")))).route(HERE, WRIGLEY, "walk")
    assert caught.value.kind == "failed"
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(FakeNet().on("https://", offline))).route(HERE, WRIGLEY)
    assert caught.value.kind == "offline"


async def test_no_way_between_two_places_is_said_as_such() -> None:
    web = FakeNet().on("https://", (400, {"code": "NoRoute", "message": "Impossible route between points"}))
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(web)).route(HERE, Place(name="Paris", lat=48.8566, lon=2.3522))
    assert caught.value.kind == "notfound" and len(web.requests) == 1  # the second router would say the same

    web = FakeNet().on("https://routing.openstreetmap.de/", (400, {"code": "InvalidQuery", "message": "nonsense"}))
    web.on("https://router.project-osrm.org/", {"code": "Ok", "routes": []})
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(web)).route(HERE, WRIGLEY)
    assert caught.value.kind == "failed" and len(web.requests) == 2


def test_a_long_route_tells_its_beginning_and_its_end() -> None:
    steps = [osrm_step("depart", name="Street 0", bearing_after=90)]
    steps += [osrm_step("turn", "left" if i % 2 else "right", f"Street {i}", 100.0 + i) for i in range(1, 40)]
    route = maps.read_route(osrm_route(steps + [osrm_step("arrive")], metres=50_000.0, seconds=3_600.0,
                                       summary="s" * 400), "drive")
    assert len(route.steps) == maps.MAX_STEPS and route.more_steps == 40 - maps.MAX_STEPS
    assert route.steps[0].text == "Head E on Street 0" and route.steps[-1].text == "Turn left onto Street 39"
    assert route.steps[7].text == "Turn left onto Street 7" and route.steps[8].text == "Turn right onto Street 32"
    assert len(route.via) == 120


def test_steps_are_put_into_plain_words() -> None:
    def said(step: dict[str, Any]) -> str:
        return maps._instruction(step)

    assert said(osrm_step("depart", name="")) == "Head N"
    assert said({"maneuver": {"type": "depart"}, "name": "North Clark Street"}) == "Start onto North Clark Street"
    assert said(osrm_step("turn", "slight right", "West Example Street")) == "Turn slightly right onto West Example Street"
    assert said(osrm_step("turn", "straight", "West Example Street")) == "Go straight onto West Example Street"
    assert said(osrm_step("turn", "", "West Example Street")) == "Go straight onto West Example Street"
    assert said(osrm_step("turn", "left")) == "Turn left"
    assert said(osrm_step("continue", "uturn", "West Example Street")) == "Make a U-turn"
    assert said(osrm_step("continue", "left", "West Example Street")) == "Turn left onto West Example Street"
    assert said(osrm_step("new name", "straight")) == ""
    assert said(osrm_step("merge", "left", "", ref="I 90")) == "Merge onto I 90"
    assert said(osrm_step("merge", "left", "I 90 Express", ref="I 90")) == "Merge onto I 90 Express"
    assert said(osrm_step("off ramp", "left", "Exit Road")) == "Take the exit on the left onto Exit Road"
    assert said(osrm_step("off ramp", "straight")) == "Take the exit"
    assert said(osrm_step("fork", "straight", "Middle Road")) == "Continue at the fork onto Middle Road"
    assert said(osrm_step("fork", "sharp right", "Side Road")) == "Keep right at the fork onto Side Road"
    assert said(osrm_step("end of road", "", "Cross Street")) == "At the end of the road, continue onto Cross Street"
    assert said(osrm_step("rotary", "left", "Ring Road", exit=9)) == "At the roundabout, take the exit onto Ring Road"
    assert said(osrm_step("roundabout turn", "left", "Ring Road")) == "At the roundabout, take the exit onto Ring Road"
    assert said(osrm_step("exit rotary", "left", "Ring Road")) == ""
    assert said(osrm_step("arrive", "left", "West Waveland Avenue")) == ""
    assert said(osrm_step("teleport", "left", "Nowhere")) == ""
    assert said({"maneuver": "left", "name": 5}) == ""


@pytest.mark.parametrize("answer", [
    None, [], "Ok", {"code": "Ok"}, {"code": "Ok", "routes": []}, {"code": "Ok", "routes": ["fast"]},
    {"code": "Ok", "routes": [{"distance": "far", "duration": 10}]},
    {"code": "Ok", "routes": [{"distance": -5, "duration": 10}]}, {"code": "NoRoute", "routes": [{}]},
])
def test_an_answer_without_a_route_is_none(answer: object) -> None:
    assert maps.read_route(answer, "drive") is None


def test_a_route_without_steps_still_has_its_length() -> None:
    route = maps.read_route({"code": "Ok", "routes": [{"distance": 7903.9, "duration": 697.5,
                                                       "legs": [{"summary": "", "steps": []}, "junk",
                                                                {"steps": ["junk", {"maneuver": {"type": "arrive"}}]}]}]},
                            "walk")
    assert route == Route(mode="walk", metres=7903.9, seconds=697.5)
