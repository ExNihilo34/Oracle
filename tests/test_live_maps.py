"""Places nearby and routes (``oracle.live.maps``): what the words mean, what is asked of whom,
and how the answers are put together. The internet is ``tests.fakes_live.FakeNet``; the rows are
in the shape the two map services really send.
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any

import pytest

from oracle.live import maps
from oracle.live.geo import Place
from oracle.live.maps import Maps, Nearby, Plan, Route, Spot, Step, plan_of
from oracle.live.net import LiveError
from oracle.live.transit import PLAN_URL
from tests.fakes_live import (
    FakeNet,
    direct_way,
    fetcher,
    offline,
    osm_poi,
    osrm_route,
    osrm_step,
    photon_poi,
    polyline,
)

HERE = Place(name="Chicago", lat=41.8781, lon=-87.6298, country_code="US")
WRIGLEY = Place(name="Wrigley Field", lat=41.94841, lon=-87.65533, kind="poi")
POINT = "41.878,-87.630"  # HERE as it is sent: to about a hundred metres
REACH = 8.28  # kilometres OpenStreetMap's own search looks around a point at Chicago's latitude
EATERIES = ("amenity:restaurant", "amenity:fast_food")

# Four cafes straight north of the centre: about 0.1, 0.6, 5.8 and 19 km away.
NEAR = dict(name="Example Coffee", lat=41.8790, lon=-87.6300, ref=1)
WALK = dict(name="Bean There", lat=41.8830, lon=-87.6300, ref=2)
RIDE = dict(name="Far Roasters", lat=41.9300, lon=-87.6300, ref=3)
EDGE = dict(name="Edge Cafe", lat=42.0500, lon=-87.6300, ref=4)


def north(km: float) -> float:
    """The latitude this many kilometres north of the centre."""
    return 41.878 + km / 111.2


def box_km(request: dict[str, Any]) -> float:
    """Half the height of the box a request asked for (Nominatim's ``viewbox`` or Photon's
    ``bbox``), in kilometres."""
    query = request["query"]
    if "viewbox" in query:
        _left, top, _right, bottom = (float(n) for n in query["viewbox"].split(","))
    else:
        _left, bottom, _right, top = (float(n) for n in query["bbox"].split(","))
    return round((top - bottom) / 2 * 111.0, 1)


def asked_osm(web: FakeNet) -> list[str]:
    """What OpenStreetMap's own search was asked, in order."""
    return [r["query"]["q"] for r in web.to("nominatim.openstreetmap.org")]


def asked_names(web: FakeNet) -> list[tuple[str, float]]:
    """(the words, the size of the box) of every search by name that went to Photon, in order."""
    return [(r["query"]["q"], box_km(r)) for r in web.to("photon.komoot.io") if r["path"] == "/api/"]


def asked_around(web: FakeNet) -> list[str]:
    """The kinds Photon was asked for around the point, in order."""
    return [r["query"]["osm_tag"] for r in web.to("photon.komoot.io") if r["path"] == "/reverse"]


def world(*, osm: Any = (), around: Any = None, named: Any = None) -> FakeNet:
    """A network where OpenStreetMap's own search answers ``osm`` (rows, or a callable of the
    request), Photon's search around a point ``around`` and its search by name ``named`` (features)."""
    web = FakeNet()
    web.on(maps.NOMINATIM_SEARCH, list(osm) if isinstance(osm, (list, tuple)) else osm)
    web.on(maps.PHOTON_REVERSE, {"features": list(around or [])} if not callable(around) else around)
    web.on(maps.PHOTON_SEARCH, {"features": list(named or [])} if not callable(named) else named)
    return web


def by_query(answers: dict[str, list[dict]]) -> Any:
    """An answer of Nominatim's that depends on the words it was asked."""
    return lambda request: answers.get(request["query"]["q"], [])


def features(answers: dict[str, list[dict]], key: str = "q") -> Any:
    """An answer of Photon's that depends on the words (or, with ``key``, the kind) it was asked."""
    return lambda request: {"features": answers.get(request["query"].get(key, ""), [])}


# ---------------------------------------------------------------------------
# What the words mean
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("what", "kind", "tags"), [
    ("coffee", "cafe", ("amenity:cafe",)), ("Café", "cafe", ("amenity:cafe",)),
    ("coffee shops", "cafe", ("amenity:cafe",)), ("best coffee shops near me", "cafe", ("amenity:cafe",)),
    ("a good restaurant nearby", "restaurant", ("amenity:restaurant",)),
    ("places to eat", "place to eat", EATERIES), ("somewhere to eat", "place to eat", EATERIES),
    ("food", "place to eat", EATERIES), ("cheap eats", "place to eat", EATERIES),
    ("gas", "gas station", ("amenity:fuel",)), ("nearest gas station", "gas station", ("amenity:fuel",)),
    ("pharmacies", "pharmacy", ("amenity:pharmacy",)), ("ATMs", "ATM", ("amenity:atm",)),
    ("grocery stores", "supermarket", ("shop:supermarket",)),
    ("EV charging", "charging station", ("amenity:charging_station",)), ("gym", "gym", ("leisure:fitness_centre",)),
    ("things to do", "attraction", ("tourism:attraction",)), ("public toilet", "toilets", ("amenity:toilets",)),
    ("bars", "bar", ("amenity:bar", "amenity:pub")), ("a pub", "pub", ("amenity:pub", "amenity:bar")),
    ("bookstore", "bookstore", ("shop:books",)), ("beaches", "beach", ("natural:beach",)),
    ("restaurants open now", "restaurant", ("amenity:restaurant",)),
])
def test_a_kind_of_place_is_searched_by_its_kind(what: str, kind: str, tags: tuple[str, ...]) -> None:
    plan = plan_of(what)
    assert plan == Plan(words=kind, kind=kind, tags=tags, avoid=plan.avoid)
    assert bool(plan.avoid) == ("coffee" in what.lower())  # (asked for coffee: not the tea houses)


@pytest.mark.parametrize(("what", "kind", "tags", "wish", "serves"), [
    ("pizza", "place to eat", EATERIES, "pizza", {"pizza"}),
    ("the best tacos near me", "place to eat", EATERIES, "tacos", {"tacos", "mexican"}),
    ("sushi restaurant", "restaurant", EATERIES, "sushi", {"sushi"}),
    ("Italian restaurants", "restaurant", EATERIES, "italian", {"italian"}),
    ("kid friendly italian restaurant", "restaurant", EATERIES, "italian", {"italian"}),
    ("thai food", "place to eat", EATERIES, "thai", {"thai"}),
    ("late night pizza", "place to eat", EATERIES, "pizza", {"pizza"}),
    ("deep dish pizza", "place to eat", EATERIES, "deep dish pizza", {"pizza"}),
    ("sushi bar", "place to eat", EATERIES, "sushi", {"sushi"}),  # (a bar that is about a dish)
    ("vegan cafe", "cafe", ("amenity:cafe", "amenity:restaurant"), "vegan", {"diet vegan", "vegan"}),
    ("vegan bakery", "bakery", ("shop:bakery",), "vegan", {"diet vegan"}),
    ("gluten free bakery", "bakery", ("shop:bakery",), "gluten free", {"diet gluten free"}),
    ("halal food", "place to eat", EATERIES, "halal", {"diet halal"}),
    ("bubble tea", "place to eat", ("amenity:cafe", "amenity:fast_food"), "bubble tea", {"bubble tea"}),
    ("breakfast", "place to eat", ("amenity:restaurant", "amenity:cafe"), "breakfast", {"breakfast", "brunch"}),
    ("churches", "place of worship", ("amenity:place_of_worship",), "churches", {"religion christian"}),
    ("mosque", "place of worship", ("amenity:place_of_worship",), "mosque", {"religion muslim"}),
])
def test_a_dish_or_a_diet_is_a_wish_among_the_places_that_serve_it(what: str, kind: str, tags: tuple[str, ...],
                                                                   wish: str, serves: set[str]) -> None:
    plan = plan_of(what)
    assert (plan.kind, plan.tags, plan.wish, plan.words) == (kind, tags, wish, wish)
    assert serves <= plan.serves and (wish in plan.names or wish.rstrip("es") in plan.names)
    assert (plan.phrase, plan.always, plan.fallback) == ("", False, "")  # (no search for a name)


def test_a_kind_narrowed_down_by_other_words_is_looked_for_by_them_and_by_the_whole_name() -> None:
    assert plan_of("Shell gas station") == Plan(
        words="shell", kind="gas station", tags=("amenity:fuel",), wish="shell", serves=frozenset({"shell"}),
        names=("shell",), phrase="Shell gas station")
    assert plan_of("pharmacy CVS") == Plan(
        words="cvs", kind="pharmacy", tags=("amenity:pharmacy",), wish="cvs", serves=frozenset({"cvs"}),
        names=("cvs",), phrase="pharmacy CVS")
    rock = plan_of("the Hard Rock Cafe")
    assert (rock.kind, rock.wish, rock.phrase) == ("cafe", "hard rock", "Hard Rock Cafe")
    museum = plan_of("Museum of Science and Industry")
    assert (museum.kind, museum.wish, museum.phrase) == ("museum", "of science and industry",
                                                         "Museum of Science and Industry")


def test_words_no_map_can_search_by_leave_the_kind_and_day_and_night_is_remembered() -> None:
    assert plan_of("kid friendly restaurants") == Plan(words="restaurant", kind="restaurant",
                                                       tags=("amenity:restaurant",))
    for what in ("24 hour pharmacy", "24/7 pharmacy", "24h pharmacies", "all night pharmacy"):
        assert plan_of(what) == Plan(words="pharmacy", kind="pharmacy", tags=("amenity:pharmacy",), always=True), what
    assert not plan_of("late night pharmacy").always


@pytest.mark.parametrize(("what", "words", "phrase"), [
    ("Starbucks", "starbucks", "Starbucks"), ("Whole Foods", "whole foods", "Whole Foods"),
    ("Trader Joe's", "trader joe s", "Trader Joe's"), ("the nearest Trader Joe's near me!", "trader joe s",
                                                       "Trader Joe's"),
    ("Costco gas", "costco gas", "Costco gas"), ("Burger King", "burger king", "Burger King"),
    ("Pizza Hut", "pizza hut", "Pizza Hut"), ("Dunkin Donuts", "dunkin donuts", "Dunkin Donuts"),
    ("Bank of Example", "bank of example", "Bank of Example"), ("A&W", "a w", "A&W"),
    ("Food Lion", "food lion", "Food Lion"), ("[amenity=cafe] Example", "amenity cafe example",
                                              "amenity=cafe Example"),
])
def test_a_name_is_searched_as_it_was_written(what: str, words: str, phrase: str) -> None:
    assert plan_of(what) == Plan(words=words, phrase=phrase)


@pytest.mark.parametrize(("what", "kind", "tags"), [
    ("rooftop bar", "bar", ("amenity:bar", "amenity:pub")), ("Central Park", "park", ("leisure:park",)),
    ("Chase Bank", "bank", ("amenity:bank",)), ("Union Station", "train station", ("railway:station",)),
    ("elementary school", "school", ("amenity:school",)),
])
def test_a_name_that_ends_in_a_kinds_word_remembers_the_kind_for_when_nothing_has_the_name(
        what: str, kind: str, tags: tuple[str, ...]) -> None:
    plan = plan_of(what)
    assert (plan.kind, plan.wish, plan.phrase, plan.fallback, plan.tags) == ("", "", what, kind, tags)


@pytest.mark.parametrize("what", ["", "   ", "?!", "\n"])
def test_no_words_no_search(what: str) -> None:
    assert plan_of(what) is None


# ---------------------------------------------------------------------------
# A kind of place
# ---------------------------------------------------------------------------


async def test_a_kind_is_asked_of_both_services_and_the_nearest_come_first() -> None:
    web = world(
        osm=[osm_poi(**WALK, opening_hours="Mo-Fr 07:00-19:00; Sa 08:00-18:00", phone="+1-312-555-0100",
                     website="https://beanthere.example.org", cuisine="coffee_shop;bakery"), osm_poi(**NEAR),
             osm_poi(**RIDE, osm_type="way", opening_hours="24/7", road="North Example Street", number="2200")],
        around=[photon_poi(**NEAR, street="West Example Street", housenumber="12"), photon_poi(**WALK),
                photon_poi(**RIDE, osm_type="W"), photon_poi(**EDGE)])
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    assert isinstance(found, Nearby)
    assert (found.radius_km, found.words, found.kind) == (50.0, "cafe", "cafe")
    assert (found.loose, found.picked, found.more, found.sample) == (False, "", False, False)
    assert [s.name for s in found.spots] == ["Example Coffee", "Bean There", "Far Roasters", "Edge Cafe"]
    near, walk, ride, edge = found.spots
    # Of two entries for one place, the one that tells more stays.
    assert near == Spot(name="Example Coffee", kind="cafe", lat=41.879, lon=-87.63,
                        distance_km=pytest.approx(0.111, abs=0.002), heading=pytest.approx(0.0, abs=0.01),
                        address="12 West Example Street", town="Chicago", osm="node/1", tag="amenity:cafe")
    assert (walk.hours, walk.phone, walk.website, walk.cuisine) == (
        "Mo-Fr 07:00-19:00; Sa 08:00-18:00", "+1-312-555-0100", "https://beanthere.example.org",
        "coffee shop, bakery")
    assert walk.serves == {"coffee shop", "bakery"} and walk.tag == "amenity:cafe"
    assert (ride.hours, ride.address, ride.osm) == ("24/7", "2200 North Example Street", "way/3")
    assert 5.7 < ride.distance_km < 5.9 and 19.0 < edge.distance_km < 19.3
    assert asked_osm(web) == [f"[amenity=cafe] {POINT}"] and asked_around(web) == ["amenity:cafe"]


async def test_what_leaves_the_pc_for_a_kind_of_place() -> None:
    web = world()
    exact = Place(name="Home", lat=41.878113, lon=-87.629799)
    found = await Maps(fetcher(web)).nearby("Coffee shops near me!", exact)
    assert found == Nearby([], 150.0, words="cafe", kind="cafe")
    (osm,) = web.to("nominatim.openstreetmap.org")
    assert osm["query"] == {"q": f"[amenity=cafe] {POINT}", "format": "jsonv2", "addressdetails": "1",
                            "extratags": "1", "limit": "50", "accept-language": "en"}
    photon, further = web.to("photon.komoot.io")
    assert photon["path"] == "/reverse"
    assert photon["query"] == {"lat": "41.878", "lon": "-87.63", "radius": "50", "limit": "50",
                               "osm_tag": "amenity:cafe", "lang": "en"}
    # (With nothing within 50 km Photon is asked once more, for three times as far.)
    assert further["path"] == "/reverse" and further["query"] == {**photon["query"], "radius": "150"}
    # The point is sent to about a hundred metres; the user's own words are not sent at all.
    assert all("41.878113" not in r["url"] and "near" not in r["url"] and "Coffee" not in r["url"]
               for r in web.requests)


@pytest.mark.parametrize(("limit", "came", "more"), [(0, 1, True), (1, 1, True), (5, 5, True), (20, 12, True),
                                                     (99, 12, True)])
async def test_at_most_a_dozen_places_come_back_and_it_is_said_that_there_are_more(limit: int, came: int,
                                                                                    more: bool) -> None:
    rows = [osm_poi(f"Cafe {i}", 41.8785 + i * 0.0005, -87.6300, ref=100 + i) for i in range(20)]
    found = await Maps(fetcher(world(osm=rows))).nearby("coffee", HERE, limit=limit)
    assert [s.name for s in found.spots] == [f"Cafe {i}" for i in range(came)] and found.more is more
    few = await Maps(fetcher(world(osm=rows[:3]))).nearby("coffee", HERE, limit=max(limit, 3))
    assert len(few.spots) == 3 and not few.more


async def test_a_kind_that_goes_by_two_tags_is_asked_for_by_both() -> None:
    web = world(osm=by_query({f"[amenity=bar] {POINT}": [osm_poi("Example Bar", north(0.5), -87.63, sort="bar", ref=1)],
                              f"[amenity=pub] {POINT}": [osm_poi("Example Pub", north(0.2), -87.63, sort="pub", ref=2)]}),
                around=features({"amenity:pub": [photon_poi("Far Pub", north(9), -87.63, value="pub", ref=3)]},
                                "osm_tag"))
    found = await Maps(fetcher(web)).nearby("bars", HERE)
    assert [(s.name, s.kind) for s in found.spots] == [("Example Pub", "pub"), ("Example Bar", "bar"),
                                                      ("Far Pub", "pub")]
    assert asked_osm(web) == [f"[amenity=bar] {POINT}", f"[amenity=pub] {POINT}"]
    assert asked_around(web) == ["amenity:bar", "amenity:pub"]


async def test_a_place_without_a_name_is_called_by_its_brand_or_by_its_kind() -> None:
    web = world(osm=[osm_poi("", north(0.1), -87.63, sort="toilets", ref=1, road="North Example Street"),
                     osm_poi("", north(0.2), -87.63, sort="toilets", ref=2, operator="Example Park District"),
                     osm_poi("Field House Restrooms", north(0.3), -87.63, sort="toilets", ref=3)],
                around=[photon_poi("", north(0.4), -87.63, value="toilets", ref=4)])
    found = await Maps(fetcher(web)).nearby("public toilets", HERE)
    assert [(s.name, s.kind, s.address) for s in found.spots] == [
        ("Toilets", "toilets", "North Example Street"), ("Example Park District", "toilets", ""),
        ("Field House Restrooms", "toilets", ""), ("Toilets", "toilets", "")]
    cash = world(osm=[osm_poi("", north(0.1), -87.63, sort="atm", ref=5, brand="Example Bank")])
    assert [s.name for s in (await Maps(fetcher(cash)).nearby("ATM", HERE)).spots] == ["Example Bank"]
    cash = world(around=[photon_poi("", north(0.1), -87.63, value="atm", ref=6)])
    assert [s.name for s in (await Maps(fetcher(cash)).nearby("ATM", HERE)).spots] == ["ATM"]


async def test_coffee_leaves_the_tea_houses_out_when_there_are_other_cafes() -> None:
    rows = [osm_poi("Example Coffee", north(0.1), -87.63, ref=1, cuisine="coffee_shop"),
            osm_poi("Example Boba", north(0.2), -87.63, ref=2, cuisine="bubble_tea"),
            osm_poi("Bean There", north(0.3), -87.63, ref=3),
            osm_poi("Juice and Tea Corner", north(0.4), -87.63, ref=4, cuisine="juice;tea"),
            osm_poi("Third Cup", north(0.5), -87.63, ref=5, cuisine="coffee_shop;bubble_tea")]
    photon = [photon_poi("Example Tea House", north(0.6), -87.63, ref=6),
              photon_poi("Coffee & Tea Exchange", north(0.7), -87.63, ref=7)]
    web = world(osm=rows, around=photon)
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    assert [s.name for s in found.spots] == ["Example Coffee", "Bean There", "Third Cup", "Coffee & Tea Exchange"]
    # "cafe" is every cafe, and so is "coffee" where there is hardly any coffee.
    everything = await Maps(fetcher(world(osm=rows, around=photon))).nearby("cafes", HERE)
    assert len(everything.spots) == 7
    mostly_tea = await Maps(fetcher(world(osm=rows[:3]))).nearby("coffee", HERE)
    assert [s.name for s in mostly_tea.spots] == ["Example Coffee", "Example Boba", "Bean There"]


async def test_one_place_that_came_twice_stays_once() -> None:
    web = world(osm=[osm_poi("Example Coffee", 41.8790, -87.6300, ref=1, opening_hours="24/7"),
                     # The same cafe drawn a second time, as a building, 20 metres away.
                     osm_poi("Example Coffee", 41.8791, -87.6302, ref=11, osm_type="way"),
                     # Another branch of the chain, 500 metres on.
                     osm_poi("Example Coffee", 41.8835, -87.6300, ref=12)],
                around=[photon_poi("Example Coffee", 41.8790, -87.6300, ref=1)])
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    assert [(s.osm, s.hours) for s in found.spots] == [("node/1", "24/7"), ("node/12", "")]


async def test_one_service_alone_is_enough_and_it_is_said_how_far_it_looked() -> None:
    # Photon alone gives the nearest as far as 50 km.
    web = world(osm=lambda _request: (429, ""), around=[photon_poi(**NEAR), photon_poi(**RIDE), photon_poi(**EDGE)])
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    assert [s.name for s in found.spots] == ["Example Coffee", "Far Roasters", "Edge Cafe"]
    assert (found.radius_km, found.sample) == (50.0, False) and len(web.to("nominatim.openstreetmap.org")) == 1
    # OpenStreetMap's own search alone looks about 8 km to the sides.
    web = world(osm=[osm_poi(**NEAR)], around=offline)
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    assert [s.name for s in found.spots] == ["Example Coffee"]
    assert found.radius_km == pytest.approx(REACH, abs=0.01) and not found.sample
    assert asked_osm(web) == [f"[amenity=cafe] {POINT}"]


async def test_alone_and_with_nothing_close_by_openstreetmaps_search_is_asked_for_a_wide_box() -> None:
    def osm(request: dict[str, Any]) -> list[dict]:
        return [osm_poi(**EDGE), osm_poi(**RIDE)] if "viewbox" in request["query"] else []

    web = world(osm=osm, around=offline)
    found = await Maps(fetcher(web)).nearby("coffee", HERE)
    # What it gives for a box is some of what is inside: said to be a sample.
    assert [s.name for s in found.spots] == ["Far Roasters", "Edge Cafe"]
    assert (found.radius_km, found.sample) == (50.0, True)
    near, boxed = web.to("nominatim.openstreetmap.org")
    assert near["query"]["q"] == f"[amenity=cafe] {POINT}" and "viewbox" not in near["query"]
    assert boxed["query"]["q"] == "[amenity=cafe]" and boxed["query"]["bounded"] == "1" and box_km(boxed) == 50.0
    nothing = await Maps(fetcher(world(around=offline))).nearby("coffee", HERE)
    assert nothing == Nearby([], 50.0, words="cafe", kind="cafe")


def around_by_radius(near: list[dict], far: Any) -> Any:
    """Photon's answer around a point: ``near`` for 50 km, ``far`` for a wider look."""
    def answer(request: dict[str, Any]) -> Any:
        if request["query"]["radius"] == "50":
            return {"features": near}
        return far(request) if callable(far) else far if isinstance(far, tuple) else {"features": far}
    return answer


async def test_when_nothing_of_the_kind_is_within_fifty_kilometres_photon_looks_three_times_as_far() -> None:
    """What a real PC showed: from the middle of Yellowstone the nearest pharmacy is 100 km away,
    and Oracle said there was none within 31 miles and left it at that."""
    away = [photon_poi("Example Pharmacy", north(101), -87.63, value="pharmacy", ref=81),
            photon_poi("Second Pharmacy", north(120), -87.63, value="pharmacy", ref=82)]
    web = world(around=around_by_radius([], away))
    found = await Maps(fetcher(web)).nearby("pharmacy", HERE)
    assert [s.name for s in found.spots] == ["Example Pharmacy", "Second Pharmacy"]
    assert (found.radius_km, found.far, found.sample, found.loose) == (150.0, True, False, False)
    assert 100.5 < found.spots[0].distance_km < 101.5
    assert [r["query"]["radius"] for r in web.to("photon.komoot.io")] == ["50", "150"]
    # With something within 50 km nobody looks further.
    close = world(around=around_by_radius([photon_poi("Near Pharmacy", north(40), -87.63, value="pharmacy")], away))
    found = await Maps(fetcher(close)).nearby("pharmacy", HERE)
    assert ([s.name for s in found.spots], found.radius_km, found.far) == (["Near Pharmacy"], 50.0, False)
    assert [r["query"]["radius"] for r in close.to("photon.komoot.io")] == ["50"]


@pytest.mark.parametrize(("far", "radius"), [([], 150.0), ((500, "Oops"), 50.0), (offline, 50.0)])
async def test_a_wider_look_that_finds_nothing_or_fails_says_how_far_was_really_looked(far: Any, radius: float) -> None:
    web = world(around=around_by_radius([], far))
    found = await Maps(fetcher(web)).nearby("pharmacy", HERE)
    assert found == Nearby([], radius, words="pharmacy", kind="pharmacy")


async def test_a_kind_of_two_tags_is_looked_for_further_out_by_both() -> None:
    web = world(around=around_by_radius([], [photon_poi("Example Diner", north(90), -87.63, value="restaurant")]))
    found = await Maps(fetcher(web)).nearby("somewhere to eat", HERE)
    assert found.far and [s.name for s in found.spots] == ["Example Diner"]
    assert [(r["query"]["osm_tag"], r["query"]["radius"]) for r in web.to("photon.komoot.io")] == [
        ("amenity:restaurant", "50"), ("amenity:fast_food", "50"), ("amenity:restaurant", "150"),
        ("amenity:fast_food", "150")]


async def test_when_neither_service_answers_the_search_fails() -> None:
    web = world(osm=lambda _request: (429, ""), around=offline, named=offline)
    for what in ("coffee", "pizza", "Starbucks", "24 hour pharmacy"):
        with pytest.raises(LiveError) as caught:
            await Maps(fetcher(web)).nearby(what, HERE)
        assert (caught.value.kind, caught.value.service) == ("blocked", "nominatim"), what
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(FakeNet())).nearby("  ", HERE)
    assert caught.value.kind == "notfound"


async def test_a_fault_in_reading_is_not_swallowed() -> None:
    def broken(_request: dict[str, Any]) -> Any:
        raise KeyError("a bug")

    for what in ("coffee", "pizza", "Starbucks"):
        with pytest.raises(KeyError):
            await Maps(fetcher(world(osm=broken))).nearby(what, HERE)


# ---------------------------------------------------------------------------
# A kind narrowed down by a word
# ---------------------------------------------------------------------------

DINERS = [
    osm_poi("Example Tavern", north(0.10), -87.63, sort="restaurant", ref=21, cuisine="american"),
    osm_poi("Luigi's", north(0.30), -87.63, sort="restaurant", ref=22, cuisine="italian;pizza",
            opening_hours="Mo-Su 11:00-22:00"),
    osm_poi("Corner Pizzeria", north(0.60), -87.63, sort="restaurant", ref=23),  # (no cuisine tag: its name says it)
    osm_poi("Green Bowl", north(0.80), -87.63, sort="restaurant", ref=24, cuisine="salad", **{"diet:vegan": "only"}),
    osm_poi("Example Thai", north(0.90), -87.63, sort="restaurant", ref=25, cuisine="thai",
            **{"diet:vegan": "yes", "diet:vegetarian": "yes", "diet:halal": "no"}),
]
TAKE_OUTS = [
    osm_poi("Burger Stop", north(0.20), -87.63, sort="fast_food", ref=31, cuisine="burger"),
    osm_poi("Slice Stop", north(0.40), -87.63, sort="fast_food", ref=32, cuisine="pizza"),
]
EATING = by_query({f"[amenity=restaurant] {POINT}": DINERS, f"[amenity=fast_food] {POINT}": TAKE_OUTS})


async def test_a_dish_is_picked_by_cuisine_and_by_name_among_the_nearest_places_to_eat() -> None:
    named = [photon_poi("Pizza Palace", north(0.50), -87.63, value="restaurant", ref=41),
             photon_poi("Corner Pizzeria", north(0.60), -87.63, value="restaurant", ref=23),
             photon_poi("Example Pizza and Grill", north(1.50), -87.63, value="pub", ref=42),
             photon_poi("Pizza Street Books", north(0.05), -87.63, key="shop", value="books", ref=43),
             photon_poi("Piazza Example", north(0.07), -87.63, value="restaurant", ref=44)]  # (only sounds alike)
    web = world(osm=EATING, named=named)
    found = await Maps(fetcher(web)).nearby("pizza", HERE)
    assert [s.name for s in found.spots] == ["Luigi's", "Slice Stop", "Pizza Palace", "Corner Pizzeria",
                                             "Example Pizza and Grill"]
    assert (found.picked, found.kind, found.words, found.loose) == ("wish", "place to eat", "pizza", False)
    assert found.spots[0].hours == "Mo-Su 11:00-22:00" and found.spots[0].cuisine == "italian, pizza"
    assert asked_osm(web) == [f"[amenity=restaurant] {POINT}", f"[amenity=fast_food] {POINT}"]
    assert asked_names(web) == [("pizza", 6.0)] and asked_around(web) == []
    (photon,) = web.to("photon.komoot.io")
    assert {k: v for k, v in photon["query"].items() if k != "bbox"} == {
        "q": "pizza", "lat": "41.878", "lon": "-87.63", "limit": "40", "lang": "en"}


async def test_a_diet_is_picked_by_the_diet_tags_and_the_line_can_say_so() -> None:
    web = world(osm=EATING)
    found = await Maps(fetcher(web)).nearby("vegan restaurant", HERE)
    assert [(s.name, s.diet) for s in found.spots] == [("Green Bowl", "vegan only"),
                                                       ("Example Thai", "vegan, vegetarian")]
    assert found.spots[1].serves == {"thai", "diet vegan", "diet vegetarian"}
    assert (found.picked, found.kind) == ("wish", "restaurant")
    halal = await Maps(fetcher(world(osm=EATING))).nearby("halal food", HERE)
    assert halal.loose and len(halal.spots) == 7  # (a diet tag that says "no" is no match)


async def test_a_wish_that_finds_few_places_is_looked_for_further_away_by_name() -> None:
    def named(request: dict[str, Any]) -> dict:
        far = [photon_poi("Example Sushi House", north(30), -87.63, value="restaurant", ref=51)]
        return {"features": far if box_km(request) == 50.0 else []}

    web = world(osm=by_query({f"[amenity=restaurant] {POINT}": [
        *DINERS, osm_poi("Sushi Example", north(1.2), -87.63, sort="restaurant", ref=26, cuisine="japanese;sushi")]}),
        named=named)
    found = await Maps(fetcher(web)).nearby("sushi restaurant", HERE)
    assert [s.name for s in found.spots] == ["Sushi Example", "Example Sushi House"]
    assert (found.picked, found.radius_km) == ("wish", 50.0)
    assert asked_names(web) == [("sushi", 6.0), ("sushi", 50.0)]
    # Three or more close by are enough: nobody is asked about the wider box.
    web = world(osm=EATING, named=[photon_poi("Pizza Palace", north(0.5), -87.63, value="restaurant", ref=41)])
    assert len((await Maps(fetcher(web)).nearby("pizza", HERE)).spots) == 4 and asked_names(web) == [("pizza", 6.0)]


async def test_a_longer_way_of_saying_a_dish_is_looked_for_among_names_by_its_plain_word() -> None:
    web = world(osm=EATING)
    found = await Maps(fetcher(web)).nearby("deep dish pizza", HERE)
    assert [s.name for s in found.spots] == ["Luigi's", "Slice Stop", "Corner Pizzeria"]
    assert asked_names(web) == [("pizza", 6.0)]


async def test_a_brand_is_picked_among_the_places_of_its_kind_and_the_whole_name_is_asked_for_too() -> None:
    fuel = [osm_poi("Shell", north(0.4), -87.63, sort="fuel", ref=61, opening_hours="24/7"),
            osm_poi("Example Fuel", north(0.2), -87.63, sort="fuel", ref=62, brand="Shell"),
            osm_poi("Example Oil", north(0.1), -87.63, sort="fuel", ref=63, brand="Example Oil")]
    by_name = [osm_poi("Shell Gas Station Museum", north(3), -87.63, sort="museum", category="tourism", ref=64)]
    named = features({"shell": [photon_poi("Shell", north(7), -87.63, value="fuel", ref=65),
                                photon_poi("Shell Collectors Club", north(1), -87.63, key="club", value="hobby",
                                           ref=66)],
                      "Shell gas station": [photon_poi("Shell Gas Station", north(5), -87.63, value="fuel", ref=67)]})
    web = world(osm=by_query({f"[amenity=fuel] {POINT}": fuel, f"Shell gas station {POINT}": by_name}), named=named)
    found = await Maps(fetcher(web)).nearby("Shell gas station", HERE)
    assert [s.name for s in found.spots] == ["Example Fuel", "Shell", "Shell Gas Station Museum",
                                             "Shell Gas Station", "Shell"]
    assert (found.picked, found.kind, found.words) == ("wish", "gas station", "shell")
    assert asked_osm(web) == [f"[amenity=fuel] {POINT}", f"Shell gas station {POINT}"]
    assert web.to("nominatim.openstreetmap.org")[1]["query"]["layer"] == "poi,railway,natural,manmade"
    assert asked_names(web) == [("shell", 6.0), ("Shell gas station", 6.0)]


async def test_when_the_wish_finds_nothing_the_kind_is_shown_and_said_to_be_loose() -> None:
    web = world(osm=EATING)
    found = await Maps(fetcher(web)).nearby("Ethiopian restaurant", HERE)
    assert (found.words, found.kind, found.loose, found.picked) == ("ethiopian", "restaurant", True, "")
    assert [s.name for s in found.spots] == [row["name"] for row in DINERS]
    assert found.radius_km == pytest.approx(REACH, abs=0.01)
    assert asked_osm(web) == [f"[amenity=restaurant] {POINT}", f"Ethiopian restaurant {POINT}"]
    assert asked_names(web) == [("ethiopian", 6.0), ("Ethiopian restaurant", 6.0), ("ethiopian", 50.0)]

    # Nothing of the kind close by either: the kind is looked for as far as 50 km.
    far = world(around=[photon_poi("Example Diner", north(40), -87.63, value="restaurant", ref=71)])
    found = await Maps(fetcher(far)).nearby("Ethiopian restaurant", HERE)
    assert ([s.name for s in found.spots], found.loose, found.radius_km) == (["Example Diner"], True, 50.0)
    nothing = await Maps(fetcher(world())).nearby("Ethiopian restaurant", HERE)
    assert nothing.spots == [] and nothing.loose and nothing.radius_km == 150.0


async def test_open_day_and_night_is_picked_by_the_opening_hours() -> None:
    rows = [osm_poi("Example Pharmacy", north(0.1), -87.63, sort="pharmacy", ref=81,
                    opening_hours="Mo-Fr 09:00-18:00"),
            osm_poi("Corner Drugs", north(0.2), -87.63, sort="pharmacy", ref=82),
            osm_poi("Night Pharmacy", north(2.0), -87.63, sort="pharmacy", ref=83, opening_hours="24/7")]
    web = world(osm=rows)
    found = await Maps(fetcher(web)).nearby("24 hour pharmacy", HERE)
    assert ([s.name for s in found.spots], found.picked, found.kind) == (["Night Pharmacy"], "always", "pharmacy")
    assert asked_osm(web) == [f"[amenity=pharmacy] {POINT}"] and web.to("photon.komoot.io") == []
    none = await Maps(fetcher(world(osm=rows[:2]))).nearby("24 hour pharmacy", HERE)
    assert ([s.name for s in none.spots], none.picked, none.loose) == (["Example Pharmacy", "Corner Drugs"], "",
                                                                      True)


async def test_a_wish_is_still_answered_when_one_of_the_services_is_down() -> None:
    # Without OpenStreetMap's own search there are no cuisine tags: what has the word in its name.
    web = world(osm=lambda _request: (429, ""),
                named=[photon_poi("Pizza Palace", north(0.5), -87.63, value="restaurant", ref=41)])
    found = await Maps(fetcher(web)).nearby("pizza", HERE)
    assert ([s.name for s in found.spots], found.picked) == (["Pizza Palace"], "wish")
    # Without Photon: what the tags and names of the nearest say.
    web = world(osm=EATING, named=offline)
    found = await Maps(fetcher(web)).nearby("pizza", HERE)
    assert [s.name for s in found.spots] == ["Luigi's", "Slice Stop", "Corner Pizzeria"]


# ---------------------------------------------------------------------------
# A name
# ---------------------------------------------------------------------------


async def test_a_name_is_asked_of_both_services_around_the_point() -> None:
    web = world(osm=[osm_poi("Starbucks", north(0.4), -87.63, ref=7, opening_hours="Mo-Su 06:00-20:00")],
                named=[photon_poi("Starbucks", north(0.2), -87.63, ref=8),
                       photon_poi("Starbucks", north(3.0), -87.63, ref=9),
                       photon_poi("Starbucks Street", north(0.1), -87.63, key="highway", value="residential", ref=10)])
    found = await Maps(fetcher(web)).nearby("the nearest Starbucks", HERE)
    assert (found.words, found.kind, found.loose, found.picked) == ("starbucks", "", False, "")
    assert [s.osm for s in found.spots] == ["node/8", "node/7", "node/9"]
    assert found.radius_km == pytest.approx(REACH, abs=0.01)
    (osm,) = web.to("nominatim.openstreetmap.org")
    assert osm["query"] == {"q": f"Starbucks {POINT}", "format": "jsonv2", "addressdetails": "1", "extratags": "1",
                            "limit": "50", "accept-language": "en", "layer": "poi,railway,natural,manmade"}
    assert asked_names(web) == [("Starbucks", 6.0)] and asked_around(web) == []


async def test_a_name_few_places_have_is_looked_for_as_far_as_fifty_kilometres() -> None:
    def named(request: dict[str, Any]) -> dict:
        wide = [photon_poi("Trader Joe's", north(22), -87.63, key="shop", value="supermarket", ref=92)]
        return {"features": wide if box_km(request) == 50.0 else []}

    web = world(osm=[osm_poi("Trader Joe's", north(2.8), -87.63, sort="supermarket", category="shop", ref=91)],
                named=named)
    found = await Maps(fetcher(web)).nearby("Trader Joe's", HERE)
    assert ([s.osm for s in found.spots], found.radius_km) == (["node/91", "node/92"], 50.0)
    assert asked_osm(web) == [f"Trader Joe's {POINT}"]
    assert asked_names(web) == [("Trader Joe's", 6.0), ("Trader Joe's", 50.0)]
    nothing = await Maps(fetcher(world())).nearby("Eiffel Tower", HERE)
    assert nothing == Nearby([], 50.0, words="eiffel tower")


async def test_a_place_called_just_that_comes_before_nearer_ones_that_only_have_the_words() -> None:
    """Around Times Square a dozen hotels have "Central Park" in their names and stand nearer
    than the park: among the eight nearest, the park itself was missing."""
    hotels = [osm_poi(f"Hotel {i} Central Park", north(0.1 * i), -87.63, sort="hotel", category="tourism", ref=20 + i)
              for i in range(1, 11)]
    park = osm_poi("Central Park", north(1.5), -87.63, sort="park", category="leisure", ref=5)
    web = world(osm=[*hotels, park],
                named=[photon_poi("central park", north(4.0), -87.63, key="leisure", value="playground", ref=6),
                       photon_poi("Central Park Cafe", north(0.05), -87.63, ref=40)])
    found = await Maps(fetcher(web)).nearby("Central Park", HERE)
    assert [s.name for s in found.spots] == [
        "Central Park", "central park", "Central Park Cafe", "Hotel 1 Central Park", "Hotel 2 Central Park",
        "Hotel 3 Central Park", "Hotel 4 Central Park", "Hotel 5 Central Park"]
    assert (found.exact, found.more) == (2, True)
    # Where every place has the name itself, or none has, the nearest first is all there is to it.
    assert (await Maps(fetcher(world(osm=hotels))).nearby("Central Park", HERE)).exact == 0
    assert (await Maps(fetcher(world(osm=[park]))).nearby("the Central Park", HERE)).exact == 1


async def test_a_name_is_still_found_when_one_of_the_services_is_down() -> None:
    web = world(osm=lambda _request: (429, ""), named=[photon_poi("Starbucks", north(0.2), -87.63, ref=8)])
    found = await Maps(fetcher(web)).nearby("Starbucks", HERE)
    assert ([s.osm for s in found.spots], found.radius_km) == (["node/8"], 50.0)
    web = world(osm=[osm_poi("Starbucks", north(0.4), -87.63, ref=7)], named=offline)
    found = await Maps(fetcher(web)).nearby("Starbucks", HERE)
    assert [s.osm for s in found.spots] == ["node/7"] and found.radius_km == pytest.approx(REACH, abs=0.01)
    assert asked_names(web) == [("Starbucks", 6.0)]  # (down: not asked again for the wide box)


async def test_a_name_that_ends_in_a_kinds_word_and_that_nothing_has_shows_the_kind() -> None:
    web = world(osm=by_query({f"[amenity=bar] {POINT}": [osm_poi("Example Bar", north(0.5), -87.63, sort="bar",
                                                                 ref=1)]}))
    found = await Maps(fetcher(web)).nearby("rooftop bar", HERE)
    assert ([s.name for s in found.spots], found.kind, found.loose, found.words) == (
        ["Example Bar"], "bar", True, "rooftop bar")
    assert asked_osm(web) == [f"rooftop bar {POINT}", f"[amenity=bar] {POINT}", f"[amenity=pub] {POINT}"]
    # A place of that name wins over the kind.
    web = world(osm=by_query({f"rooftop bar {POINT}": [osm_poi("The Rooftop Bar", north(2), -87.63, sort="bar",
                                                               ref=2)]}))
    found = await Maps(fetcher(web)).nearby("rooftop bar", HERE)
    assert ([s.name for s in found.spots], found.kind, found.loose) == (["The Rooftop Bar"], "", False)


# ---------------------------------------------------------------------------
# Reading a row
# ---------------------------------------------------------------------------


def test_rows_that_are_no_place_to_go_are_left_out_of_a_search_by_name() -> None:
    centre = (41.878, -87.630)
    street = osm_poi("North Example Street", 41.88, -87.63, category="highway", sort="residential")
    assert maps.nominatim_spot(street, *centre) is None
    assert maps.nominatim_spot(osm_poi("Chicago", 41.88, -87.63, category="boundary", sort="administrative"),
                               *centre) is None
    assert maps.nominatim_spot(osm_poi("", 41.88, -87.63), *centre) is None
    for odd in (None, "row", {}, {"name": "Nowhere", "lat": "x", "lon": "1"},
                {"name": "Null Island", "lat": "0", "lon": "0", "category": "amenity"}):
        assert maps.nominatim_spot(odd, *centre) is None
        assert maps.nominatim_spot(odd, *centre, kind="cafe") is None
    road = photon_poi("North Example Street", 41.88, -87.63, key="highway", value="residential")
    town = photon_poi("Oak Park", 41.88, -87.78, key="place", value="town")
    district = {**photon_poi("The Loop", 41.88, -87.63, key="tourism", value="attraction")}
    district["properties"]["type"] = "district"
    for odd in (road, town, district, photon_poi("", 41.88, -87.63), None, {}, {"geometry": {"coordinates": [1]}}):
        assert maps.photon_spot(odd, *centre) is None
    # Asked for by kind, a row is of that kind whatever else it is: a bus stop is a place to go.
    stop = osm_poi("Example & Main", 41.88, -87.63, category="highway", sort="bus_stop")
    assert maps.nominatim_spot(stop, *centre, kind="bus stop").tag == "highway:bus_stop"
    beach = photon_poi("Example Beach", 41.88, -87.63, key="natural", value="beach")
    assert maps.photon_spot(beach, *centre, kind="beach").name == "Example Beach"


def test_a_row_is_read_with_care() -> None:
    row = osm_poi("Example\nCafe\u202e " + "x" * 200, 41.8790, -87.6300, ref=41, road="West Example Street",
                  number="12", contact_phone="+1 312 555 0100", website="https://cafe.example.org/" + "w" * 400,
                  opening_hours="Mo-Su 06:00-22:00 " + "h" * 400, cuisine="coffee_shop;" + "c" * 200,
                  brand="B" * 200, religion="r" * 200, **{"diet:" + "d" * 200: "yes", "diet:vegan": "maybe"})
    spot = maps.nominatim_spot(row, 41.878, -87.630)
    assert "\n" not in spot.name and "\u202e" not in spot.name and len(spot.name) == 100
    assert (spot.address, spot.phone) == ("12 West Example Street", "+1 312 555 0100")
    assert (len(spot.website), len(spot.hours), len(spot.cuisine), len(spot.brand)) == (200, 160, 60, 60)
    assert spot.diet == "d" * 30 and "diet vegan" not in spot.serves and "coffee shop" in spot.serves
    assert all(len(value) <= 220 for value in spot.serves)
    assert maps.nominatim_spot({**row, "osm_id": "41"}, 41.878, -87.630).osm == ""  # (not a number: no page)
    assert maps.nominatim_spot({**row, "osm_type": "x"}, 41.878, -87.630).osm == ""
    assert maps.nominatim_spot({**row, "extratags": "none", "address": None}, 41.878, -87.630).cuisine == ""


def test_an_address_without_a_street_names_the_part_of_town_and_never_a_bare_number() -> None:
    row = osm_poi("Example Hall", 41.8790, -87.6300, number="1",
                  address={"quarter": "Example Quarter", "city": "Example City"})
    spot = maps.nominatim_spot(row, 41.878, -87.630)
    assert (spot.address, spot.town) == ("Example Quarter", "Example City")
    row["address"] = {"house_number": "1", "neighbourhood": "North Side", "quarter": "Example Quarter"}
    assert maps.nominatim_spot(row, 41.878, -87.630).address == "North Side"
    row["address"] = {"house_number": "1"}
    assert maps.nominatim_spot(row, 41.878, -87.630).address == ""


# ---------------------------------------------------------------------------
# One of many
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("words", "what", "near"), [
    # The nearest one of a kind, in so many words.
    ("the nearest gas station", "gas station", ""), ("closest gas station to me", "gas station", ""),
    ("gas station near me", "gas station", ""), ("bank near me", "bank", ""), ("gas station nearby", "gas station", ""),
    ("nearest vet", "vet", ""), ("nearest Portillo's", "Portillo's", ""), ("the nearest park", "park", ""),
    ("gas station near my hotel, please", "gas station", "my hotel, please"),
    # A kind by itself, or with "a" or "the" before a word that could be a name as well.
    ("gas station", "gas station", ""), ("Gas Station.", "Gas Station", ""), ("a gas station", "gas station", ""),
    ("hospital", "hospital", ""), ("the hospital", "hospital", ""), ("the bank", "bank", ""), ("a bar", "bar", ""),
    ("an ATM", "ATM", ""), ("the station", "station", ""), ("train station", "train station", ""), ("the zoo", "zoo", ""),
    ("the beach", "beach", ""), ("city hall", "city hall", ""), ("post office", "post office", ""),
    ("24 hour pharmacy", "24 hour pharmacy", ""), ("a sushi place", "sushi place", ""), ("coffee shop", "coffee shop", ""),
    ("vegan restaurant", "vegan restaurant", ""), ("urgent care", "urgent care", ""), ("the ER", "ER", ""),
    ("a pizza", "pizza", ""), ("24/7 bar", "24/7 bar", ""),
    ("emergency room", "emergency room", ""), ("ev charging station", "ev charging station", ""),
    # A name that stands on many doors.
    ("Costco", "Costco", ""), ("costco", "costco", ""), ("Trader Joes", "Trader Joes", ""),
    ("the closest Starbucks", "Starbucks", ""), ("The Home Depot", "Home Depot", ""), ("7-Eleven", "7-Eleven", ""),
    ("H-E-B", "H-E-B", ""), ("H&M", "H&M", ""), ("Lowe's", "Lowe's", ""), ("the UPS Store", "UPS Store", ""),
    ("Walmart Supercenter", "Walmart Supercenter", ""), ("Target store", "Target store", ""),
    ("Shell gas station", "Shell gas station", ""), ("nearest Costco gas station", "Costco gas station", ""),
    ("Courtyard by Marriott", "Courtyard by Marriott", ""), ("Tesco", "Tesco", ""),
    ("the Apple Store", "Apple Store", ""),
    # Near a place that was named with it.
    ("gas station near O'Hare", "gas station", "O'Hare"), ("nearest pharmacy to Union Station", "pharmacy", "Union Station"),
    ("a coffee shop near Wrigley Field", "coffee shop", "Wrigley Field"), ("hotel in Paris", "hotel", "Paris"),
    ("Costco, Naperville, IL", "Costco", "Naperville, IL"), ("an ATM close to the Eiffel Tower", "ATM", "the Eiffel Tower"),
    ("Starbucks, 500 W Madison St, Chicago", "Starbucks", "500 W Madison St, Chicago"),
])
def test_words_that_ask_for_one_of_many(words: str, what: str, near: str) -> None:
    assert maps.one_of(words) == (what, near)


@pytest.mark.parametrize("words", [
    # A place with a name of its own, whatever kind of place the name says it is.
    "Union Station", "Penn Station", "Central Park", "the Field Museum", "Shedd Aquarium", "Lincoln Park Zoo",
    "The Art Institute of Chicago", "Harvard University", "Boston College", "Library of Congress", "The British Museum",
    "Hospital for Special Surgery", "Westminster Abbey", "Pier 39", "Mall of America", "Bank of America Tower",
    # Towns that are called after a kind of place, or like a business.
    "Bar", "Bath", "Temple", "Temple, Texas", "Park City", "Park Ridge", "Park City, Utah", "Food City", "College Station",
    "Bar Harbor", "Long Beach", "Golf, Illinois", "Coffeyville", "Marathon", "Burlington", "Enterprise", "La Quinta",
    "Subway", "Gap", "Bank", "Station", "Beach", "Parks", "New Market", "Big Bar",
    # Something in a name that stands for something else elsewhere: "nearest pharmacy to Union Station".
    "Coffee to Go",
    # Nobody here knows which one is theirs.
    "my gym", "my hotel", "work",
    "Chicago", "the Loop", "downtown", "1060 W Addison St, Chicago", "60601", "", "   ", "near me", "- near me",
])
def test_a_name_is_no_one_of_many(words: str) -> None:
    assert maps.one_of(words) is None


def test_the_chains_are_written_the_way_they_are_compared() -> None:
    assert len(maps._CHAINS) > 300 and "" not in maps._CHAINS
    assert all(name == maps._squeezed(name) for name in maps._CHAINS)
    assert maps._squeezed("Wendy's") == maps._squeezed("WENDYS") == "wendys"


# ---------------------------------------------------------------------------
# The terminals of an airport
# ---------------------------------------------------------------------------

FIELD = Place(name="O'Hare International Airport (ORD)", lat=41.98, lon=-87.9, locality="Chicago", kind="airport")


def hall(name: str, km: float, ref: int, **more: Any) -> dict[str, Any]:
    """A terminal this far north of the airfield's middle, as OpenStreetMap's own search has it."""
    return osm_poi(name, FIELD.lat + km / 111.2, FIELD.lon, category="aeroway", sort="terminal", ref=ref, **more)


def photon_hall(name: str, km: float, ref: int) -> dict[str, Any]:
    return photon_poi(name, FIELD.lat + km / 111.2, FIELD.lon, key="aeroway", value="terminal", ref=ref)


async def halls(web: FakeNet, wanted: str = "") -> list[str]:
    return [spot.name for spot in await Maps(fetcher(web)).terminals(replace(FIELD, detail=wanted))]


async def test_the_terminals_of_an_airport_come_nearest_first() -> None:
    web = world(osm=[hall("Terminal 1", 1.3, 1), hall("Terminal 2", 0.9, 2)],
                around=[photon_hall("Terminal 5", 1.6, 5), photon_hall("Terminal 2", 0.92, 22), photon_hall("Terminal 3", 1.1, 3)])
    assert await halls(web) == ["Terminal 2", "Terminal 3", "Terminal 1", "Terminal 5"]
    (osm,), (photon,) = web.to("nominatim.openstreetmap.org"), web.to("photon.komoot.io")
    assert osm["query"]["q"] == "[aeroway=terminal] 41.980,-87.900"
    assert {key: photon["query"][key] for key in ("lat", "lon", "radius", "osm_tag")} \
        == {"lat": "41.98", "lon": "-87.9", "radius": "6", "osm_tag": "aeroway:terminal"}


@pytest.mark.parametrize(("wanted", "order"), [
    ("", ["Terminal 2", "Terminal 1", "International Terminal"]),
    ("Terminal 1", ["Terminal 1", "Terminal 2", "International Terminal"]),
    ("Terminal 9", ["Terminal 2", "Terminal 1", "International Terminal"]),  # (the map has none: the usual order)
])
async def test_the_terminal_that_was_named_comes_first_and_one_for_flights_abroad_last(wanted: str, order: list[str]) -> None:
    web = world(osm=[hall("International Terminal", 0.2, 5), hall("Terminal 2", 0.9, 2), hall("Terminal 1", 1.3, 1)])
    assert await halls(web, wanted) == order


async def test_what_is_no_way_in_for_passengers_is_left_out() -> None:
    web = world(osm=[hall("Cargo Terminal", 0.1, 11), hall("Executive Terminal", 0.2, 12), hall("Concourse B", 0.3, 13),
                     hall("Satellite Terminal", 0.4, 14), hall("Example Flight Support", 0.5, 15),
                     hall("Old Terminal", 0.6, 16), hall("Terminal 1", 0.9, 1), hall("Terminal 2", 7.0, 2)],
                around=[photon_hall("", 0.05, 17)])
    assert await halls(web) == ["Terminal 1"]  # (and the other airport's, 7 km away, is not this one's)


async def test_a_terminal_that_is_drawn_in_pieces_is_one() -> None:
    web = world(osm=[hall("Terminal 1", 1.4, 1), hall("Terminal 1", 1.1, 2), hall("Terminal 2", 1.2, 3)],
                around=[photon_hall("TERMINAL 1", 1.6, 4)])
    first, second = await Maps(fetcher(web)).terminals(FIELD)
    assert [(spot.name, spot.osm) for spot in (first, second)] == [("Terminal 1", "node/2"), ("Terminal 2", "node/3")]


async def test_a_terminal_without_a_name_will_do_when_the_map_has_no_other() -> None:
    web = world(osm=[hall("", 0.9, 1), hall("", 0.4, 2), hall("Cargo Terminal", 0.1, 3)])
    (spot,) = await Maps(fetcher(web)).terminals(FIELD)
    assert (spot.name, spot.osm) == ("", "node/2")
    assert await halls(world(osm=[hall("Cargo Terminal", 0.1, 3)])) == []


async def test_the_terminals_when_a_service_does_not_answer() -> None:
    assert await halls(world(osm=offline, around=[photon_hall("Terminal 3", 1.1, 3)])) == ["Terminal 3"]
    assert await halls(world(osm=[hall("Terminal 2", 0.9, 2)], around=offline)) == ["Terminal 2"]
    assert await halls(world(osm=offline, around=offline)) == []


@pytest.mark.parametrize("name", [
    "Terminal", "Main Terminal", "Terminal 2", "T5", "North Terminal", "McNamara Terminal", "Terminal B", "Passenger Terminal",
    "Tom Bradley International Terminal", "Aérogare 2", "Terminál 1", "Терминал D", "第1旅客ターミナル", "Heathrow Terminal 5",
])
def test_names_of_terminals_that_passengers_go_in_by(name: str) -> None:
    assert maps._for_passengers(name)


@pytest.mark.parametrize("name", [
    "Cargo Terminal", "Air Cargo Terminal 2", "Aircargo Terminal", "Terminal 2 Satellite", "Concourse B", "Jet Center",
    "Private Jet Terminal", "FBO Terminal", "Bus Terminal", "Terminal 2 Parking", "Former Terminal", "Pier C",
    "Royal Terminal", "Example Airport Hotel", "Hangar 5",
])
def test_names_of_buildings_that_they_do_not(name: str) -> None:
    assert not maps._for_passengers(name)


@pytest.mark.parametrize(("name", "wanted", "same"), [
    ("Terminal 2", "Terminal 2", True), ("Heathrow Terminal 5", "Terminal 5", True), ("T5", "Terminal 5", True),
    ("Terminal 5 (International)", "Terminal 5", True), ("Aérogare 2", "Terminal 2", True), ("Terminal B", "Terminal B", True),
    ("Boston Logan Terminal B", "Terminal B", True), ("North Terminal", "North Terminal", True),
    ("Gatwick North Terminal", "North Terminal", True), ("Terminal 2E", "Terminal 2E", True),
    ("Terminal 2 E", "Terminal 2E", True), ("Terminal 2E", "Terminal 2", True),  # (a part of it)
    ("Terminal 21", "Terminal 2", False), ("Terminal 2", "Terminal 2E", False), ("Terminal 1", "Terminal 2", False),
    ("Terminal Building", "Terminal B", False), ("South Terminal", "North Terminal", False), ("Main Terminal", "Terminal M", False),
    ("Northeast Terminal", "East Terminal", False), ("Terminal East 2", "Terminal 2", False),
    ("Terminal 2", "", False), ("", "Terminal 2", False),
])
def test_is_this_the_terminal_that_was_asked_for(name: str, wanted: str, same: bool) -> None:
    assert maps.is_terminal(name, wanted) is same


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
    with pytest.raises(LiveError) as caught:  # (nobody else knows ways by car)
        await Maps(fetcher(FakeNet().on("https://rout", (503, "")).on(PLAN_URL, direct_way(TO_THE_PARK)))).route(HERE, WRIGLEY)
    assert caught.value.kind == "failed"
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(FakeNet().on("https://", offline))).route(HERE, WRIGLEY)
    assert caught.value.kind == "offline"


def moved(start: Any, end: Any, answer: dict[str, Any] | None = None) -> dict[str, Any]:
    """The router's answer when it moved the two places this many metres, to the nearest road."""
    answer = answer or osrm_route([osrm_step("depart", name="Example Road", bearing_after=90)], metres=1_776_600.0)
    first, last = answer["waypoints"]
    return {**answer, "waypoints": [{**first, "distance": start}, {**last, "distance": end}]}


async def test_a_way_that_begins_on_another_continent_is_none() -> None:
    """Asked for the way from Dallas to Paris, the router answers "Ok" and a drive from the coast
    of Portugal, 7,900 km from Dallas. Only the points it moved the two places to tell it."""
    dallas = Place(name="Dallas", lat=32.7831, lon=-96.8067, country_code="US")
    paris = Place(name="Paris", lat=48.8534, lon=2.3488, country_code="FR")
    for start, end, there, back in ((dallas, paris, 7_922_395.1, 38.8), (paris, dallas, 38.8, 7_922_395.1)):
        web = FakeNet().on("https://routing.openstreetmap.de/routed-car/", moved(there, back))
        web.on("https://router.project-osrm.org/", osrm_route([]))
        with pytest.raises(LiveError) as caught:
            await Maps(fetcher(web)).route(start, end)
        assert (caught.value.kind, caught.value.service) == ("notfound", "osrm")
        assert web.hosts() == ["routing.openstreetmap.de"]  # (the second one has the same way of answering)
    # On foot and by bike nobody else is asked either.
    web = FakeNet().on("https://routing.openstreetmap.de/", moved(7_922_395.1, 38.8)).on(PLAN_URL, direct_way(TO_THE_PARK))
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(web)).route(dallas, paris, "walk")
    assert caught.value.kind == "notfound" and web.hosts() == ["routing.openstreetmap.de"]


@pytest.mark.parametrize(("start", "end", "leads_there"), [
    (2.0, 4.0, True), (0.0, 50_000.0, True), (50_000.0, 0.0, True), (0.0, 50_001.0, False), (50_001.0, 0.0, False),
    (30_000.0, 30_000.0, True),  # (two places in the wild, each a way off the road)
])
async def test_how_far_from_a_road_a_place_can_be(start: float, end: float, leads_there: bool) -> None:
    far = Place(name="Example Peak", lat=45.0, lon=-100.0, country_code="US")
    web = FakeNet().on("https://routing.openstreetmap.de/", moved(start, end))
    maps_ = Maps(fetcher(web))
    if not leads_there:
        with pytest.raises(LiveError, match="notfound"):
            await maps_.route(HERE, far)
        return
    route = await maps_.route(HERE, far)
    assert (route.start_off, route.end_off) == (start, end)


@pytest.mark.parametrize(("start", "end", "leads_there"), [
    # (The two places are 8.1 km apart.)
    (0.0, 2_000.0, True), (1_000.0, 1_000.0, True), (0.0, 4_000.0, True), (2_000.0, 2_000.0, True),
    (0.0, 4_100.0, False), (2_100.0, 2_000.0, False), (4_100.0, 0.0, False),
])
async def test_a_short_way_that_is_mostly_missing_is_none(start: float, end: float, leads_there: bool) -> None:
    """From an island in the bay to the pier: a hundred metres along the shore are not the way."""
    web = FakeNet().on("https://routing.openstreetmap.de/", moved(start, end))
    maps_ = Maps(fetcher(web))
    if leads_there:
        assert (await maps_.route(HERE, WRIGLEY)).end_off == end
    else:
        with pytest.raises(LiveError, match="notfound"):
            await maps_.route(HERE, WRIGLEY)


@pytest.mark.parametrize(("moved_by", "leads_there"), [(1_000.0, True), (1_001.0, False)])
async def test_two_places_next_to_each_other_can_both_be_off_the_road(moved_by: float, leads_there: bool) -> None:
    """From one side of a big park to the other: two kilometres are never too much."""
    close = Place(name="Next door", lat=HERE.lat + 0.004, lon=HERE.lon)
    web = FakeNet().on("https://routing.openstreetmap.de/", moved(moved_by, 1_000.0))
    if leads_there:
        assert (await Maps(fetcher(web)).route(HERE, close)).start_off == moved_by
    else:
        with pytest.raises(LiveError, match="notfound"):
            await Maps(fetcher(web)).route(HERE, close)


@pytest.mark.parametrize("points", [
    None, "x", {}, [], [{"distance": 7_922_395.1}], [None, None], [{"distance": "far"}, {"distance": None}],
    [{"distance": -9_000_000}, {"distance": float("nan")}], [{"distance": 1e12}, {"distance": float("inf")}], [{}, 7],
    {"first": {"distance": 9_000_000}, "last": {"distance": 9_000_000}}])
async def test_a_router_that_does_not_say_where_the_way_starts_is_believed(points: Any) -> None:
    web = FakeNet().on("https://routing.openstreetmap.de/", {**osrm_route([]), "waypoints": points})
    route = await Maps(fetcher(web)).route(HERE, WRIGLEY)
    assert (route.start_off, route.end_off, route.metres) == (0.0, 0.0, 9_100.0)


def test_the_other_ways_of_an_answer_have_the_same_ends() -> None:
    answer = moved(120.0, 900.0, osrm_route([], metres=5_000.0))
    answer["routes"].append({**answer["routes"][0], "distance": 7_000.0})
    assert [(way.metres, way.start_off, way.end_off) for way in maps.read_routes(answer, "drive")] == [
        (5_000.0, 120.0, 900.0), (7_000.0, 120.0, 900.0)]
    # (Points on the way are not its ends.)
    answer["waypoints"].insert(1, {"distance": 80_000.0})
    route = maps.read_route(answer, "drive")
    assert route is not None and (route.start_off, route.end_off) == (120.0, 900.0)


TO_THE_PARK = [("South Canal Street", 400.0, 0.0), ("West Example Street", 900.0, 90.0), ("", 300.0, 0.0)]


@pytest.mark.parametrize(("mode", "word"), [("walk", "WALK"), ("bike", "BIKE")])
async def test_the_way_on_foot_or_by_bike_comes_from_transitous_when_the_router_is_down(mode: str, word: str) -> None:
    web = FakeNet().on("https://routing.openstreetmap.de/", (503, ""))
    web.on(PLAN_URL, direct_way(TO_THE_PARK, mode=word, seconds=1_300))
    route = await Maps(fetcher(web)).route(HERE, WRIGLEY, mode)
    assert (route.service, route.mode, route.metres, route.seconds, route.other) == ("transitous", mode, 1_600.0, 1_300.0,
                                                                                     None)
    assert route.steps == [Step("Head N on South Canal Street", 400.0), Step("Turn right onto West Example Street", 900.0),
                           Step("", 300.0, kind="paths", turns=1)]
    (request,) = web.to("api.transitous.org")
    assert request["query"] == {"fromPlace": "41.87810,-87.62980", "toPlace": "41.94841,-87.65533", "directModes": word,
                                "transitModes": "", "maxDirectTime": "21600", "numItineraries": "1"}
    assert request["timeout"] == 12.0
    # When it has none either, it is the router's trouble that is told.
    web.on(PLAN_URL, {"direct": [], "itineraries": []})
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(web)).route(HERE, WRIGLEY, mode)
    assert (caught.value.kind, caught.value.service) == ("failed", "osrm")


@pytest.mark.parametrize(("answer", "kind"), [((400, {"code": "NoRoute"}), "notfound"), (offline, "offline")])
async def test_transitous_is_not_asked_where_it_could_not_help(answer: Any, kind: str) -> None:
    web = FakeNet().on(PLAN_URL, direct_way(TO_THE_PARK)).on("https://routing.openstreetmap.de/", answer)
    with pytest.raises(LiveError) as caught:
        await Maps(fetcher(web)).route(HERE, WRIGLEY, "walk")
    assert caught.value.kind == kind and web.to("api.transitous.org") == []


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


ARRIVE = osrm_step("arrive", metres=0.0)  # (as the router sends it: the last step has no length)


def test_a_long_route_tells_its_ends_and_its_longest_stretches() -> None:
    """The first turns out of town and the last ones into it say little about a long drive: the
    roads it is made of do. They are the longest stretches, wherever they are."""
    lengths = {4: 90_000.0, 9: 50_000.0, 10: 800.0, 11: 30_000.0, 20: 70_000.0, 30: 9_000.0}
    steps = [osrm_step("depart", name="Street 0", bearing_after=90)]
    steps += [osrm_step("turn", "left" if i % 2 else "right", f"Street {i}", lengths.get(i, 100.0 + i))
              for i in range(1, 40)]
    route = maps.read_route(osrm_route(steps + [ARRIVE], metres=260_000.0, seconds=9_000.0, summary="s" * 400),
                            "drive")
    told = [(step.text.removeprefix("Turn left onto ").removeprefix("Turn right onto "), step.kind, step.turns)
            for step in route.steps]
    assert told[:4] == [("Head E on Street 0", "", 0), ("Street 1", "", 0), ("Street 2", "", 0), ("Street 3", "", 0)]
    # (One turn left out would take a line as well: it is told instead, like "Street 3" and "Street 10".)
    assert ("Street 4", "", 0) in told and ("Street 10", "", 0) in told and ("Street 20", "", 0) in told
    assert told[-3:] == [("Street 37", "", 0), ("Street 38", "", 0), ("Street 39", "", 0)]
    turns = [step for step in route.steps if not step.kind]
    gaps = [step for step in route.steps if step.kind == "gap"]
    assert len(turns) >= maps.MAX_STEPS and all(not gap.text and gap.turns >= 2 for gap in gaps)
    assert len(route.steps) <= maps.MAX_LINES
    # Nothing is lost: every turn is told or counted, and so is every metre.
    assert len(turns) + sum(gap.turns for gap in gaps) == 40 and route.more_steps == sum(gap.turns for gap in gaps)
    assert sum(step.metres for step in route.steps) == sum(step["distance"] for step in steps)
    # The six longest stretches of the middle are all there, in the order of the way.
    middle = [name for name, kind, _turns in told if not kind and name.startswith("Street ")]
    assert [name for name in middle if name in ("Street 4", "Street 9", "Street 11", "Street 20", "Street 30")] \
        == ["Street 4", "Street 9", "Street 11", "Street 20", "Street 30"]
    assert len(route.via) == 120


def test_the_lines_that_stand_for_turns_count_as_lines() -> None:
    """Long stretches spread evenly over the way leave a gap between each two of them. The gaps
    are lines too, so fewer stretches are told: the list stays one a small model can read."""
    steps = [osrm_step("depart", name="Street 0", bearing_after=0)]
    steps += [osrm_step("turn", "left", f"Street {i}", 5_000.0 + i if i % 4 == 0 else 100.0) for i in range(1, 80)]
    route = maps.read_route(osrm_route(steps + [ARRIVE], metres=120_000.0, seconds=6_000.0), "drive")
    gaps = [step for step in route.steps if step.kind == "gap"]
    assert len(route.steps) == maps.MAX_LINES and len(gaps) >= 6
    assert sum(1 for step in route.steps if not step.kind) + route.more_steps == 80
    assert sum(step.metres for step in route.steps) == sum(step["distance"] for step in steps)
    # The longest stretches are the ones that stay.
    told = {step.text.removeprefix("Turn left onto ") for step in route.steps if not step.kind}
    assert {"Street 76", "Street 72", "Street 68"} <= told and "Street 4" not in told


def test_a_route_of_few_turns_is_told_whole() -> None:
    steps = [osrm_step("depart", name="Street 0", bearing_after=90)]
    steps += [osrm_step("turn", "left", f"Street {i}", 100.0) for i in range(1, maps.MAX_STEPS)]
    route = maps.read_route(osrm_route(steps + [osrm_step("arrive")]), "drive")
    assert len(route.steps) == maps.MAX_STEPS and route.more_steps == 0 and all(not s.kind for s in route.steps)


def test_a_road_named_twice_among_the_main_roads_is_named_once() -> None:
    route = maps.read_route(osrm_route([osrm_step("depart", name="A")],
                                       summary="Kennedy Expressway, Kennedy Expressway"), "drive")
    assert route.via == "Kennedy Expressway"
    two = osrm_route([osrm_step("depart", name="A")], summary="Road One, Road Two")
    two["routes"][0]["legs"].append({"summary": "Road Two, Road Three", "steps": [osrm_step("turn", "left", "B")]})
    assert maps.read_route(two, "drive").via == "Road One, Road Two, Road Three"


FERRY = "Portsmouth (UK) - Cherbourg-en-Cotentin (F)"


def test_a_ferry_on_the_way_is_a_line_of_its_own_wherever_it_is() -> None:
    """Between London and Paris the router puts the car on a boat for six hours. That was once
    hidden among "76 more turns", and its name stood among the main roads."""
    steps = [osrm_step("depart", name="Strand", bearing_after=45)]
    steps += [osrm_step("turn", "left", f"English Road {i}", 5_000.0 - 100 * i) for i in range(20)]
    steps += [osrm_step("notification", "straight", FERRY, 140_000.0, mode="ferry", duration=21_600.0),
              osrm_step("notification", "straight", FERRY, 128.0, mode="ferry", duration=0.0),
              osrm_step("notification", "straight", metres=356.0)]  # (off the boat: driven, and without a word)
    steps += [osrm_step("turn", "right", f"French Road {i}", 900.0 + 100 * i) for i in range(20)]
    route = maps.read_route(osrm_route(steps + [ARRIVE], metres=620_000.0, seconds=43_000.0,
                                       summary=f"{FERRY}, Autoroute de Normandie"), "drive")
    (boat,) = route.crossings
    assert boat == Step(FERRY, 140_128.0, kind="ferry", seconds=21_600.0)  # (the boat's own way, and no more)
    assert (route.crossing_metres, route.crossing_seconds) == (140_128.0, 21_600.0)
    assert route.via == "Autoroute de Normandie"  # (a ferry line is no road)
    at = route.steps.index(boat)
    assert route.steps[at - 1].kind == "gap" and route.steps[at + 1].kind == "gap"  # (it is far from both ends)
    assert sum(step.metres for step in route.steps) == sum(step["distance"] for step in steps)  # (nothing is lost)
    # The metres off the boat are the next turn's.
    short = maps.read_route(osrm_route(steps[:1] + steps[21:25] + [ARRIVE]), "drive")
    assert short.steps == [Step("Head NE on Strand", 100.0), boat, Step("Turn right onto French Road 0", 1_256.0)]
    # A way that ends on the boat has nowhere to put them: the boat's line stays the boat's.
    ends = maps.read_route(osrm_route(steps[:1] + steps[21:24] + [ARRIVE]), "drive")
    assert ends.steps == [Step("Head NE on Strand", 100.0), boat]


def test_a_car_train_and_two_ferries() -> None:
    steps = [osrm_step("depart", name="A", bearing_after=0),
             osrm_step("notification", "straight", "Channel Tunnel Shuttle", 50_000.0, mode="train", duration=2_100.0),
             osrm_step("turn", "left", "B"),
             osrm_step("notification", "straight", "", 3_000.0, mode="ferry", duration=600.0),
             osrm_step("turn", "left", "C"),
             osrm_step("notification", "straight", "Island Line", 4_000.0, mode="ferry", duration=900.0)]
    route = maps.read_route(osrm_route(steps + [ARRIVE]), "drive")
    assert [(step.kind, step.text, step.seconds) for step in route.crossings] == [
        ("train", "Channel Tunnel Shuttle", 2_100.0), ("ferry", "", 600.0), ("ferry", "Island Line", 900.0)]
    assert (route.crossing_metres, route.crossing_seconds) == (57_000.0, 3_600.0)
    assert maps.read_route(osrm_route([osrm_step("depart", name="A")]), "drive").crossings == []


ON_FOOT = [
    osrm_step("depart", metres=16.0, bearing_after=270),
    osrm_step("turn", "right", metres=69.0), osrm_step("turn", "left", metres=32.0),
    osrm_step("end of road", "left", metres=600.0),
    osrm_step("turn", "right", "Pedway", 82.0),
    osrm_step("turn", "right", metres=10.0), osrm_step("turn", "left", metres=2.0),  # (across a street)
    osrm_step("turn", "sharp right", "Riverwalk", 31.0),
    osrm_step("turn", "left", metres=400.0),  # (one turn without a name is still a turn)
    osrm_step("turn", "right", "East Example Street", 300.0),
    osrm_step("turn", "left", metres=50.0), osrm_step("fork", "slight left", metres=22.0),
    osrm_step("new name", "straight", metres=185.0),  # (no words: part of the way before)
    ARRIVE,
]


def test_on_foot_turns_onto_ways_without_a_name_are_one_line() -> None:
    """A walk through a city follows sidewalks and park paths that the map draws without a
    name: "Turn right", "Turn left" thirty times over helps nobody."""
    route = maps.read_route(osrm_route(ON_FOOT, metres=1_799.0, seconds=1_440.0, summary="Pedway, Riverwalk"), "walk")
    assert route.steps == [
        Step("Head W", 16.0),
        Step("", 701.0, kind="paths", turns=3),
        Step("Turn right onto Pedway", 94.0),  # (with the few steps across the street after it)
        Step("Turn sharp right onto Riverwalk", 31.0),
        Step("Turn left", 400.0),
        Step("Turn right onto East Example Street", 300.0),
        Step("", 257.0, kind="paths", turns=2),
    ]
    assert (route.unnamed_metres, route.more_steps, route.via) == (958.0, 0, "Pedway, Riverwalk")
    bike = maps.read_route(osrm_route(ON_FOOT), "bike")
    assert [step.kind for step in bike.steps] == ["", "paths", "", "", "", "", "paths"]
    # By car a turn without a name is a ramp or a driveway: each one is told.
    car = maps.read_route(osrm_route(ON_FOOT), "drive")
    assert all(not step.kind for step in car.steps) and len(car.steps) == 12 and car.unnamed_metres == 0.0


def test_a_walk_the_map_has_no_names_for_at_all() -> None:
    steps = [osrm_step("depart", metres=20.0, bearing_after=0)]
    steps += [osrm_step("turn", "left" if i % 2 else "right", metres=300.0) for i in range(30)]
    route = maps.read_route(osrm_route(steps + [ARRIVE], metres=9_020.0, seconds=7_200.0, summary=""), "walk")
    assert route.steps == [Step("Head N", 20.0), Step("", 9_000.0, kind="paths", turns=30)]
    assert (route.unnamed_metres, route.via) == (9_000.0, "")


def test_two_turns_the_same_way_are_two_turns() -> None:
    """A road said twice in a row is one line. Two left turns onto ways without a name are not
    one left turn."""
    steps = [osrm_step("depart", name="A", bearing_after=0), osrm_step("turn", "left"), osrm_step("turn", "left"),
             osrm_step("merge", "left", "", ref="I 90"), osrm_step("merge", "left", "", ref="I 90", metres=900.0)]
    car = maps.read_route(osrm_route(steps + [ARRIVE]), "drive")
    assert car.steps == [Step("Head N on A", 100.0), Step("Turn left", 100.0), Step("Turn left", 100.0),
                         Step("Merge onto I 90", 1_000.0)]
    walk = maps.read_route(osrm_route(steps + [ARRIVE]), "walk")
    assert walk.steps[1] == Step("", 200.0, kind="paths", turns=2)


def test_an_exit_that_names_where_it_leads_is_not_a_way_without_a_name() -> None:
    steps = [osrm_step("depart", name="Path One", bearing_after=0),
             osrm_step("off ramp", "right", destinations="Lakefront Trail"),
             osrm_step("off ramp", "left", destinations="Museum Campus"),
             osrm_step("turn", "left", "", ref="US 41")]
    route = maps.read_route(osrm_route(steps + [osrm_step("arrive")]), "bike")
    assert [step.text for step in route.steps] == [
        "Head N on Path One", "Take the exit on the right toward Lakefront Trail",
        "Take the exit on the left toward Museum Campus", "Turn left onto US 41"]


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
    {"code": "Ok", "routes": [{"distance": 5, "duration": -10}]}, {"code": "Ok", "routes": [{"distance": 5}]},
    {"code": "Ok", "routes": [{"distance": 4.2e7, "duration": 10}]},  # (more than once around the earth)
    {"code": "Ok", "routes": [{"distance": 5, "duration": 1.1e7}]},
])
def test_an_answer_without_a_route_is_none(answer: object) -> None:
    assert maps.read_route(answer, "drive") is None


def test_a_step_without_a_length_adds_none() -> None:
    """(Two lengths of a hundred digits and more add up to infinity, which no reply can write.)"""
    steps = [osrm_step("depart", name="First Street", metres=100.0)]
    for far in (-50.0, None, 1e308, 1e308, "far", float("nan")):
        steps += [{**osrm_step("continue", "straight", "First Street"), "distance": far},
                  {**osrm_step("notification", "straight", "Bay Ferry", mode="ferry"), "distance": far, "duration": far}]
    route = maps.read_route(osrm_route(steps, metres=100.0, seconds=60.0), "walk")
    assert route is not None and route.crossings and (route.crossing_metres, route.crossing_seconds) == (0.0, 0.0)
    assert sum(step.metres for step in route.steps) == 100.0


def test_a_route_without_steps_still_has_its_length() -> None:
    route = maps.read_route({"code": "Ok", "routes": [{"distance": 7903.9, "duration": 697.5,
                                                       "legs": [{"summary": "", "steps": []}, "junk",
                                                                {"steps": ["junk", {"maneuver": {"type": "arrive"}}]}]}]},
                            "walk")
    assert route == Route(mode="walk", metres=7903.9, seconds=697.5)


# -- a way without a timetable from Transitous ------------------------------------

def told(pieces: list[tuple[str, float, float]]) -> list[Step]:
    """The steps of a direct way made of these pieces: (street, metres, direction in degrees)."""
    route = maps.read_direct(direct_way(pieces), "walk")
    assert route is not None and sum(step.metres for step in route.steps) == pytest.approx(route.metres)
    return route.steps


def test_a_direct_way_is_told_street_by_street() -> None:
    """Transitous sends the way in the pieces the map is drawn in, without a word about turns."""
    route = maps.read_direct(direct_way([
        ("", 47.0, 0.0),  # (from the door to the street)
        ("South Canal Street", 60.0, 2.0), ("South Canal Street", 90.0, 358.0),
        ("West Monroe Street", 152.0, 90.0), ("", 6.0, 0.0), ("South Side Street", 12.0, 0.0), ("", 9.0, 90.0),
        ("West Monroe Street", 800.0, 91.0),
        ("East Monroe Drive", 600.0, 88.0),
        ("Lakefront Trail", 500.0, 20.0), ("Flyover", 240.0, 60.0), ("East Grand Avenue", 280.0, 200.0),
    ], mode="BIKE", seconds=968), "bike")
    assert route == Route(mode="bike", metres=2_796.0, seconds=968.0, service="transitous",
                          via="West Monroe Street, East Monroe Drive, Lakefront Trail", steps=[
                              Step("Head N on South Canal Street", 197.0),
                              Step("Turn right onto West Monroe Street", 979.0),
                              Step("Continue onto East Monroe Drive", 600.0),
                              Step("Turn left onto Lakefront Trail", 500.0),
                              Step("Turn slightly right onto Flyover", 240.0),
                              Step("Turn sharp right onto East Grand Avenue", 280.0)])


@pytest.mark.parametrize(("way", "words"), [
    (0.0, "Continue onto"), (29.0, "Continue onto"), (331.0, "Continue onto"), (31.0, "Turn slightly right onto"),
    (329.0, "Turn slightly left onto"), (61.0, "Turn right onto"), (299.0, "Turn left onto"), (134.0, "Turn right onto"),
    (226.0, "Turn left onto"), (136.0, "Turn sharp right onto"), (224.0, "Turn sharp left onto"),
])
@pytest.mark.parametrize("before", [0.0, 90.0, 200.0, 350.0])
def test_the_turns_are_read_off_the_lines(way: float, words: str, before: float) -> None:
    assert told([("First Street", 300.0, before), ("Second Street", 300.0, (before + way) % 360)])[1] == \
        Step(f"{words} Second Street", 300.0)


def test_paths_without_a_name_are_one_line_with_their_corners() -> None:
    assert told([("", 30.0, 90.0), ("", 90.0, 91.0), ("", 200.0, 0.0), ("", 200.0, 270.0), ("", 200.0, 280.0),
                 ("Riverwalk", 127.0, 270.0), ("", 60.0, 180.0), ("", 45.0, 90.0),
                 ("Riverwalk", 136.0, 90.0), ("", 400.0, 90.0)]) == [
        Step("Head E", 0.0), Step("", 720.0, kind="paths", turns=2),
        Step("Continue onto Riverwalk", 127.0), Step("", 105.0, kind="paths", turns=1),
        Step("Continue onto Riverwalk", 136.0), Step("", 400.0, kind="paths", turns=1)]


def test_paths_that_a_street_crosses_are_still_one_line() -> None:
    """The turn at the end is told from where the last path leads, and the crossing counts as one."""
    pieces = [("", 100.0, 0.0), ("Example Street", 10.0, 0.0), ("", 200.0, 90.0), ("Second Street", 300.0, 180.0)]
    assert told(pieces) == [Step("Head N", 0.0), Step("", 310.0, kind="paths", turns=2),
                            Step("Turn right onto Second Street", 300.0)]
    route = maps.read_direct(direct_way([*pieces, ("", 90.0, 0.0)]), "walk")
    assert route is not None and route.unnamed_metres == pytest.approx(400.0)


def test_a_kink_at_the_corner_is_not_the_way_a_street_leads() -> None:
    answer = direct_way([("First Street", 300.0, 0.0), ("Second Street", 300.0, 90.0)])
    lat, lon = 41.90, -87.63
    answer["direct"][0]["legs"][0]["steps"][1]["polyline"] = polyline(
        [(lat, lon), (lat + 0.00005, lon), (lat + 0.00005, lon + 0.0036)])  # (six metres straight on, then east)
    route = maps.read_direct(answer, "walk")
    assert route is not None and route.steps[1].text == "Turn right onto Second Street"


def test_a_very_long_way_is_read_in_no_time() -> None:
    """(The line of a street grows with every piece of it: looking back along it must not take
    longer for that.)"""
    answer = direct_way([("Example Trail", 25.0, 10.0)] * 12_000, mode="BIKE")
    began = time.process_time()
    route = maps.read_direct(answer, "bike")
    assert route is not None and route.steps == [Step("Head N on Example Trail", pytest.approx(300_000.0))]
    assert time.process_time() - began < 5.0  # (a quarter of a second, when it does not)


def test_what_is_only_crossed_is_not_followed() -> None:
    """A walk along Southwark Street crosses a side street every hundred metres: on the map each
    crossing is a few metres without a name, and sometimes a few of the other street."""
    assert told([("Southwark Street", 152.0, 270.0), ("", 10.0, 270.0), ("Southwark Street", 55.0, 270.0),
                 ("", 7.0, 270.0), ("Bridge Road", 2.0, 0.0), ("", 17.0, 270.0), ("Bridge Road", 3.0, 0.0),
                 ("Southwark Street", 56.0, 270.0)]) == [Step("Head W on Southwark Street", 302.0)]
    # Followed for longer, it is a street of the way (and a longer path is a path).
    assert [step.text for step in told([("Southwark Street", 152.0, 270.0), ("Bridge Road", 40.0, 0.0),
                                        ("Southwark Street", 55.0, 270.0), ("", 50.0, 270.0)])] == [
        "Head W on Southwark Street", "Turn right onto Bridge Road", "Turn left onto Southwark Street", ""]


def test_the_names_of_streets_as_the_map_writes_them() -> None:
    assert [step.text for step in told([("US 31;BL I 196", 300.0, 0.0), ("5;7", 300.0, 0.0),  # (two platforms)
                                        ("Straße des 17. Juni", 300.0, 90.0), ("13", 300.0, 90.0)])] == [
        "Head N on US 31 / BL I 196", "", "Turn right onto Straße des 17. Juni", ""]


def test_a_long_direct_way_is_summed_up_like_any_other() -> None:
    route = maps.read_direct(direct_way([(f"Street {at}", 100.0 + at, 90.0 * (at % 2)) for at in range(60)]), "walk")
    assert route is not None and len(route.steps) <= maps.MAX_LINES and route.more_steps > 30
    assert [step.text for step in route.steps[:2]] == ["Head N on Street 0", "Turn right onto Street 1"]
    assert route.via == "" and sum(step.metres for step in route.steps) == pytest.approx(route.metres)


def test_a_line_is_read_as_far_as_it_can_be() -> None:
    known = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]  # (the example in Google's own guide)
    assert maps._line_of({"points": "_p~iF~ps|U_ulLnnqC_mqNvxq`@", "precision": 5}) == known
    assert maps._line_of(polyline(known, 7)) == known
    assert maps._line_of({"points": "_p~iF~ps|U_ulLnnqC_mqNvx", "precision": 5}) == known[:2]  # (cut off)
    assert maps._line_of({"points": "_p~iF~ps|U_ulL\n", "precision": 5}) == known[:1]
    assert maps._line_of({"points": "_p~iF~ps|U" + "~" * 500, "precision": 5}) == known[:1]
    assert maps._line_of(polyline([(10.0, 10.0), (95.0, 10.0), (11.0, 11.0)])) == [(10.0, 10.0)]  # (off the globe)
    for nothing in (None, "x", {}, {"points": 5, "precision": 6}, {"points": "_p~iF~ps|U"},
                    {"points": "_p~iF~ps|U", "precision": "5"}, {"points": "", "precision": 6}):
        assert maps._line_of(nothing) == []


@pytest.mark.parametrize("line", [None, 5, {"points": "~~~~", "precision": 6}, polyline([(41.0, -87.0)]),
                                  polyline([(41.0, -87.0), (41.0, -87.0)])])
def test_a_way_whose_lines_cannot_be_read_still_has_its_streets(line: object) -> None:
    answer = direct_way([("First Street", 300.0, 0.0), ("Second Street", 200.0, 90.0), ("", 90.0, 0.0), ("", 20.0, 90.0)])
    for step in answer["direct"][0]["legs"][0]["steps"]:
        step["polyline"] = line
    route = maps.read_direct(answer, "walk")
    assert route is not None and route.steps == [
        Step("Start on First Street", 300.0), Step("Continue onto Second Street", 200.0),
        Step("", 110.0, kind="paths", turns=1)]


def test_a_piece_without_a_length_adds_none() -> None:
    answer = direct_way([("First Street", 300.0, 0.0), *[("First Street", 50.0, 0.0)] * 4, ("Second Street", 200.0, 90.0)])
    pieces = answer["direct"][0]["legs"][0]["steps"]
    for piece, far in zip(pieces[1:5], (-50.0, None, 1e308, float("nan")), strict=True):
        piece["distance"] = far
    route = maps.read_direct(answer, "walk")
    assert route is not None and route.steps == [
        Step("Head N on First Street", 300.0), Step("Turn right onto Second Street", 200.0)]


@pytest.mark.parametrize("answer", [
    None, [], "x", {}, {"direct": None}, {"direct": []}, {"direct": ["walk"]}, {"direct": [{}]},
    {"direct": [{"duration": 60, "legs": []}]}, {"direct": [{"duration": 60, "legs": "WALK"}]},
    {"direct": [{"duration": "long", "legs": [{"mode": "WALK", "distance": 100.0, "steps": []}]}]},
    {"direct": [{"duration": 0, "legs": [{"mode": "WALK", "distance": 100.0, "steps": []}]}]},
    {"direct": [{"duration": 60, "legs": [{"mode": "WALK", "distance": -100.0, "steps": []}]}]},
    {"direct": [{"duration": 60, "legs": [{"mode": "WALK", "distance": 1e300, "steps": []}]}]},
    {"direct": [{"duration": 60, "legs": [{"mode": "CAR", "distance": 100.0, "steps": []}]}]},
])
def test_an_answer_without_a_direct_way_is_none(answer: object) -> None:
    assert maps.read_direct(answer, "walk") is None


def test_a_direct_way_without_steps_still_has_its_length() -> None:
    bare = {"direct": [{"duration": 60, "legs": [{"mode": "WALK", "distance": 100.0, "steps": "none"}, "junk"]}]}
    assert maps.read_direct(bare, "walk") == Route(mode="walk", metres=100.0, seconds=60.0, service="transitous")


# -- a way that takes a ferry, and the one that takes none --------------------------

RIVER_TAXI = "Michigan Avenue - Ogilvie/Union"


def by_boat(seconds: float, *, mode: str = "walk", name: str = RIVER_TAXI) -> dict[str, Any]:
    """The router's answer for a way of 4.5 km, a part of it on a boat."""
    return osrm_route([osrm_step("depart", name="South Canal Street", bearing_after=0),
                       osrm_step("notification", "straight", name, 1_642.0, mode="ferry", duration=1_314.0),
                       osrm_step("turn", "left", "East Grand Avenue", 2_720.0), osrm_step("arrive", metres=0.0)],
                      metres=4_462.0, seconds=seconds, summary="")


async def test_a_walk_goes_on_land_when_that_takes_no_longer_than_the_boat() -> None:
    """The router for walkers takes a boat as lightly as a street. From Union Station in Chicago to
    Navy Pier it put people on a river taxi: 60 minutes, where the walk takes 54."""
    web = FakeNet().on("https://routing.openstreetmap.de/", by_boat(3_570.0))
    web.on(PLAN_URL, direct_way([("South Canal Street", 900.0, 0.0), ("East Grand Avenue", 2_992.0, 90.0)], seconds=3_251))
    service = Maps(fetcher(web))
    boat = await service.route(HERE, WRIGLEY, "walk")
    assert [step.text for step in boat.crossings] == [RIVER_TAXI] and boat.other is None
    walk = await service.on_land(boat, HERE, WRIGLEY)
    assert (walk.service, walk.metres, walk.seconds, walk.crossings) == ("transitous", 3_892.0, 3_251.0, [])
    assert walk.other == boat and [step.text for step in walk.steps] == [
        "Head N on South Canal Street", "Turn right onto East Grand Avenue"]
    (request,) = web.to("api.transitous.org")
    assert request["query"]["directModes"] == "WALK" and request["query"]["fromPlace"] == "41.87810,-87.62980"


@pytest.mark.parametrize(("mode", "boat", "land", "on_land"), [
    # Up to twenty minutes longer is no longer than waiting for the boat.
    ("walk", 600.0, 1_800, True), ("bike", 600.0, 1_800, True), ("walk", 600.0, 1_801, False),
    # Up to an hour longer, when it is not two and a half times as long: walking is what was asked for.
    ("walk", 1_500.0, 3_750, True), ("walk", 1_500.0, 3_751, False), ("bike", 3_000.0, 6_600, True),
    ("walk", 3_000.0, 6_601, False),
    # Amsterdam: five minutes across the water, three hours around it.
    ("walk", 900.0, 10_611, False),
])
async def test_which_of_the_two_ways_is_told(mode: str, boat: float, land: int, on_land: bool) -> None:
    web = FakeNet().on("https://routing.openstreetmap.de/", by_boat(boat))
    web.on(PLAN_URL, direct_way([("Example Road", 5_000.0, 0.0)], mode=mode.upper(), seconds=land))
    service = Maps(fetcher(web))
    first = await service.route(HERE, WRIGLEY, mode)
    route = await service.on_land(first, HERE, WRIGLEY)
    assert route.other is not None and bool(route.crossings) != on_land and bool(route.other.crossings) == on_land
    assert {route.seconds, route.other.seconds} == {boat, float(land)}


@pytest.mark.parametrize("answer", [{"direct": [], "itineraries": []}, (503, ""), (429, ""), "no JSON", offline])
async def test_a_way_with_a_ferry_stays_when_nobody_knows_another(answer: Any) -> None:
    web = FakeNet().on("https://routing.openstreetmap.de/", by_boat(1_500.0)).on(PLAN_URL, answer)
    service = Maps(fetcher(web))
    boat = await service.route(HERE, WRIGLEY, "walk")
    assert await service.on_land(boat, HERE, WRIGLEY) is boat and boat.other is None


async def test_a_way_without_a_ferry_asks_nobody_for_another() -> None:
    web = FakeNet().on("https://routing.openstreetmap.de/", osrm_route([osrm_step("depart", name="A")]))
    service = Maps(fetcher(web))
    for mode in ("walk", "drive"):
        route = await service.route(HERE, WRIGLEY, mode)
        assert await service.on_land(route, HERE, WRIGLEY) is route
    assert len(web.requests) == 2


def with_others(*ways: dict[str, Any]) -> dict[str, Any]:
    """The router's answer when it was asked for other ways too."""
    return {"code": "Ok", "routes": [way["routes"][0] for way in ways]}


async def test_by_car_the_same_router_is_asked_for_its_other_ways() -> None:
    around = osrm_route([osrm_step("depart", name="Shore Road")], metres=90_000.0, seconds=5_900.0)
    longer = osrm_route([osrm_step("depart", name="Hill Road")], metres=99_000.0, seconds=6_900.0)
    ferry = by_boat(4_600.0, name="Bay Ferry")
    web = FakeNet().on("https://routing.openstreetmap.de/", ferry)
    web.on("https://routing.openstreetmap.de/", with_others(ferry, by_boat(5_000.0, name="Night Ferry"), longer, around),
           alternatives="3")
    service = Maps(fetcher(web))
    boat = await service.route(HERE, WRIGLEY)
    route = await service.on_land(boat, HERE, WRIGLEY)
    # 22 minutes longer by road: the way with the ferry stays, and the quickest one without goes with it.
    assert (route.seconds, route.service) == (4_600.0, "osrm") and [step.text for step in route.crossings] == ["Bay Ferry"]
    assert route.other is not None and (route.other.seconds, route.other.service) == (5_900.0, "osrm")
    assert web.to("api.transitous.org") == [] and [r["query"].get("alternatives") for r in web.requests] == [None, "3"]
    # A quarter of an hour longer: nobody wants to wait for a boat for that.
    web.on("https://routing.openstreetmap.de/", with_others(ferry, osrm_route([osrm_step("depart", name="Shore Road")],
                                                                              seconds=5_500.0)), alternatives="3")
    route = await Maps(fetcher(web)).on_land(boat, HERE, WRIGLEY)
    assert (route.seconds, route.crossings, route.other) == (5_500.0, [], boat)


@pytest.mark.parametrize("answer", [
    (400, {"code": "InvalidOptions", "message": "x"}), (503, ""), {"code": "Ok", "routes": "none"},
    {"code": "Ok", "routes": ["fast", {}, None]},
])
async def test_by_car_the_ferry_stays_when_the_router_gives_no_other_way(answer: Any) -> None:
    web = FakeNet().on("https://routing.openstreetmap.de/", by_boat(4_600.0))
    web.on("https://routing.openstreetmap.de/", answer, alternatives="3")
    service = Maps(fetcher(web))
    boat = await service.route(HERE, WRIGLEY)
    assert await service.on_land(boat, HERE, WRIGLEY) is boat
    only = FakeNet().on("https://routing.openstreetmap.de/", by_boat(4_600.0))  # (every way takes the ferry)
    assert await Maps(fetcher(only)).on_land(boat, HERE, WRIGLEY) is boat


async def test_the_router_that_answered_is_the_one_that_is_asked_again() -> None:
    web = FakeNet().on("https://routing.openstreetmap.de/", (503, ""))
    web.on("https://router.project-osrm.org/", by_boat(4_600.0))
    web.on("https://router.project-osrm.org/", with_others(osrm_route([osrm_step("depart", name="Shore Road")],
                                                                      seconds=4_700.0)), alternatives="3")
    service = Maps(fetcher(web))
    route = await service.on_land(await service.route(HERE, WRIGLEY), HERE, WRIGLEY)
    assert (route.service, route.seconds) == ("osrm-demo", 4_700.0) and len(web.requests) == 3
