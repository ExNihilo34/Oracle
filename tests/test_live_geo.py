"""Places: words to a place, a point to a place, where this PC is, and the user's location
(``oracle.live.geo``). The internet here is ``tests.fakes_live.FakeNet``: nothing leaves the
machine, and every request the code would have made is on record.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from oracle.live import geo
from oracle.live.geo import Geo, Locator, Place, clean_place, compass, haversine_km, is_here, parse_coords, zone
from oracle.live.net import LiveError
from tests.fakes_live import (
    CHICAGO,
    IP_ADDRESSES,
    IP_ANSWERS,
    OM_CHICAGO,
    OM_PARIS,
    OM_PARIS_TEXAS,
    PARIS,
    FakeNet,
    LiveClock,
    fetcher,
    nominatim_row,
    offline,
    om_row,
    osm_postcode,
    photon_feature,
    zippopotam,
)

CHICAGO_PLACE = Place(name="Chicago", lat=41.8781, lon=-87.6298, region="Illinois", country="United States",
                      country_code="US", timezone="America/Chicago", source="open-meteo")
NOBODY_HOME: dict[str, Any] = {"generationtime_ms": 0.4}  # Open-Meteo's answer when it knows no such name

WRIGLEY = nominatim_row("Wrigley Field", 41.9484, -87.6553, category="leisure", sort="stadium", address={
    "leisure": "Wrigley Field", "house_number": "1060", "road": "West Addison Street", "suburb": "Lake View",
    "city": "Chicago", "county": "Cook County", "state": "Illinois", "postcode": "60613",
    "country": "United States", "country_code": "us"})
TOWER = nominatim_row("Eiffel Tower", 48.8583, 2.2945, category="tourism", sort="attraction", address={
    "tourism": "Eiffel Tower", "road": "Avenue Gustave Eiffel", "city": "Paris", "state": "Île-de-France",
    "postcode": "75007", "country": "France", "country_code": "fr"})
CITY_AT_POINT = nominatim_row("Chicago", 41.8756, -87.6244, category="boundary", sort="administrative",
                              addresstype="city", address={"city": "Chicago", "county": "Cook County",
                                                           "state": "Illinois", "country": "United States",
                                                           "country_code": "us"})
HOUSE = photon_feature("", 41.9484, -87.6553, sort="house", osm_key="building", osm_value="yes", housenumber="1060",
                       street="West Addison Street", city="Chicago", postcode="60613")


def cities(known: dict[str, list[dict]] | None = None) -> FakeNet:
    """An internet where Open-Meteo's geocoder knows these names and no others, and nobody else
    is there."""
    web = FakeNet().on(geo.OPEN_METEO_GEOCODE, NOBODY_HOME)
    for name, rows in (known or {}).items():
        web.on(geo.OPEN_METEO_GEOCODE, {"results": rows}, name=name)
    return web


def names(web: FakeNet) -> list[str]:
    """The names Open-Meteo's geocoder was asked for, in order."""
    return [r["query"]["name"] for r in web.to("geocoding-api.open-meteo.com")]


# ---------------------------------------------------------------------------
# A place
# ---------------------------------------------------------------------------


def test_a_label_goes_from_small_to_large_and_says_nothing_twice() -> None:
    assert CHICAGO_PLACE.label() == "Chicago, Illinois, United States"
    assert Place(name="Luxembourg", lat=49.61, lon=6.13, region="Luxembourg", country="Luxembourg").label() \
        == "Luxembourg"
    assert Place(name="Chicago", lat=41.88, lon=-87.63, region="Illinois", country_code="US").label() \
        == "Chicago, Illinois, US"
    tower = Place(name="Eiffel Tower", lat=48.8583, lon=2.2945, locality="Paris", region="Île-de-France",
                  country="France", kind="poi")
    assert tower.label() == "Eiffel Tower, Paris, Île-de-France, France"
    assert (tower.town(), CHICAGO_PLACE.town()) == ("Paris", "Chicago")
    assert Place(name="", lat=41.88, lon=-87.63, kind="coords").label() == "41.88, -87.63"


def test_a_saved_place_comes_back_as_it_was() -> None:
    place = Place(name="Wrigley Field", lat=41.9484, lon=-87.6553, locality="Chicago", region="Illinois",
                  country="United States", country_code="US", timezone="America/Chicago", kind="poi",
                  postcode="60613", detail="1060 West Addison Street", source="nominatim")
    assert Place.from_dict(place.as_dict()) == place
    assert Place.from_dict({"lat": "41.88", "lon": "-87.63", "name": "Chicago"}) \
        == Place(name="Chicago", lat=41.88, lon=-87.63)


@pytest.mark.parametrize("raw", [
    None, [], "Chicago", {}, {"lat": 41.88}, {"lat": 91, "lon": 0}, {"lat": 41.88, "lon": 181},
    {"lat": 0, "lon": 0}, {"lat": True, "lon": 2}, {"lat": "north", "lon": 1}, {"lat": float("nan"), "lon": 1},
    {"lat": float("inf"), "lon": 1},
])
def test_a_saved_place_that_cannot_be_read_is_no_place(raw: object) -> None:
    assert Place.from_dict(raw) is None


def test_a_saved_place_is_read_with_care() -> None:
    """The file can be edited by anyone with the PC: its texts become one line of a sane length."""
    place = Place.from_dict({"lat": 41.88, "lon": -87.63, "name": "Chi\ncago\x00 " + "x" * 300, "region": 5,
                             "country_code": "usa", "kind": "", "timezone": "America/\u202eChicago"})
    assert place is not None
    assert place.name.startswith("Chi cago x") and len(place.name) == 120 and "\n" not in place.name
    assert (place.region, place.country_code, place.kind) == ("", "", "city")
    assert "\u202e" not in place.timezone
    assert Place.from_dict({"lat": 41.88, "lon": -87.63, "country_code": "us"}).country_code == "US"


# ---------------------------------------------------------------------------
# The small helpers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("given", "sent"), [
    ("  Chicago,\n Illinois. ", "Chicago, Illinois"), (["Chicago", "Paris"], "Chicago"), ([], ""), (60601, "60601"),
    (None, ""), (True, ""), ({"city": "Chicago"}, ""), ("Chicago\x00Illinois", "Chicago Illinois"),
    (";Paris;", "Paris"),
])
def test_the_words_of_a_place_are_made_one_clean_line(given: object, sent: str) -> None:
    assert clean_place(given) == sent


def test_the_words_of_a_place_are_never_long() -> None:
    assert len(clean_place("Chicago " * 100)) <= geo.MAX_PLACE_CHARS


@pytest.mark.parametrize("words", [
    "", "  ", None, "here", "Here.", "near me", "Near Me", "nearby", "my location", "My current location",
    "current location", "user's location", "the user's location", "home", "where I am", "N/A", "unknown", "auto",
])
def test_words_for_where_the_user_is_name_no_place(words: object) -> None:
    assert is_here(words)


@pytest.mark.parametrize("words", ["Chicago", "60601", "Home Depot", "Hereford", "Nome", "Paris, France", "me too"])
def test_real_places_are_not_taken_for_here(words: str) -> None:
    assert not is_here(words)


@pytest.mark.parametrize(("text", "point"), [
    ("41.88, -87.63", (41.88, -87.63)), ("41.88,-87.63", (41.88, -87.63)), ("(41.88; -87.63)", (41.88, -87.63)),
    ("41.88 N 87.63 W", (41.88, -87.63)), ("33.87° S, 151.21° E", (-33.87, 151.21)), ("41 N 87 W", (41.0, -87.0)),
    ("+48.8566 2.3522", (48.8566, 2.3522)), ("41.0/-87", (41.0, -87.0)),
    ("12 34", None),  # a house number and something else, not a point
    ("60601", None), ("Chicago", None), ("", None), ("91.5, 10.0", None), ("41.88, 190.5", None),
    ("0.0, 0.0", None), ("41.88", None), ("41.88, -87.63, 12", None), ("1060 W Addison St", None),
])
def test_a_point_is_read_from_two_numbers(text: str, point: tuple[float, float] | None) -> None:
    assert parse_coords(text) == point


def test_distances_and_directions() -> None:
    assert haversine_km(*CHICAGO, *CHICAGO) == 0.0
    assert 6600 < haversine_km(*CHICAGO, *PARIS) < 6700
    assert haversine_km(*CHICAGO, *PARIS) == pytest.approx(haversine_km(*PARIS, *CHICAGO))
    assert geo.bearing(41.0, -87.0, 42.0, -87.0) == pytest.approx(0.0, abs=1e-6)
    assert geo.bearing(0.0, 0.0, 0.0, 1.0) == pytest.approx(90.0)
    assert geo.bearing(41.0, -87.0, 40.0, -87.0) == pytest.approx(180.0)
    assert compass(geo.bearing(*CHICAGO, *PARIS)) == "NE"  # the short way to Europe starts north-east


@pytest.mark.parametrize(("degrees", "letters"), [
    (0, "N"), (22, "N"), (23, "NE"), (90, "E"), (135, "SE"), (180, "S"), (225, "SW"), (270, "W"), (315, "NW"),
    (359, "N"), (-45, "NW"), (720, "N"),
])
def test_degrees_become_a_point_of_the_compass(degrees: float, letters: str) -> None:
    assert compass(degrees) == letters


def test_only_real_time_zones_are_taken() -> None:
    assert zone("America/Chicago") == ZoneInfo("America/Chicago")
    for odd in ("", None, 5, "Mars/Olympus", "../../etc/passwd", "America/Chicago\n", "A" * 65, "America/ Chicago"):
        assert zone(odd) is None


@pytest.mark.parametrize(("text", "address"), [
    ("1060 W Addison St, Chicago", True), ("10 Downing Street, London", True), ("Baker Street", True),
    ("5th Ave", True), ("Hauptstraße", True), ("Rue de Rivoli", True), ("Place de la Concorde, Paris", True),
    ("Area 51", True), ("New York 10001", True),
    ("Chicago", False), ("Paris, Texas", False), ("St. Louis", False), ("60601", False), ("60601-1234", False),
    ("Broadway", False), ("Eiffel Tower", False), ("", False), (", Chicago", False),
])
def test_an_address_is_told_from_a_town(text: str, address: bool) -> None:
    assert geo.looks_like_address(text) is address


# ---------------------------------------------------------------------------
# Words to a place
# ---------------------------------------------------------------------------


async def test_a_city_is_asked_of_open_meteo_and_comes_back_whole() -> None:
    web = cities({"Chicago": [OM_CHICAGO]})
    place = await Geo(fetcher(web)).geocode("  Chicago. ")
    assert place == CHICAGO_PLACE
    (request,) = web.requests  # one question, to one service
    assert request["host"] == "geocoding-api.open-meteo.com"
    assert request["query"] == {"name": "Chicago", "count": "10", "language": "en", "format": "json"}
    assert request["method"] == "GET" and request["data"] == {}


async def test_the_first_row_is_the_one_unless_the_name_says_otherwise() -> None:
    """Open-Meteo lists the largest place first; a row whose name is exactly what was asked
    wins over one that merely starts like it."""
    rows = [om_row("São Paulo", -23.5475, -46.6361, country_code="BR", country="Brazil", admin1="São Paulo",
                   timezone="America/Sao_Paulo", population=10_021_295),
            om_row("Sao Paulo de Olivença", -3.4500, -68.9500, country_code="BR", country="Brazil")]
    place = await Geo(fetcher(cities({"Sao Paulo": list(reversed(rows))}))).geocode("Sao Paulo")
    assert (place.name, place.timezone) == ("São Paulo", "America/Sao_Paulo")
    loose = await Geo(fetcher(cities({"Sao Paul": rows}))).geocode("Sao Paul")  # no exact name: the first row
    assert loose.name == "São Paulo"


@pytest.mark.parametrize(("words", "asked", "found"), [
    ("Paris, Texas", ["Paris, Texas", "Paris"], ("Paris", "Texas", "US")),
    ("Paris Texas", ["Paris Texas", "Paris"], ("Paris", "Texas", "US")),
    ("Paris, TX", ["Paris, TX", "Paris"], ("Paris", "Texas", "US")),
    ("Paris France", ["Paris France", "Paris"], ("Paris", "Île-de-France", "FR")),
    ("Paris, Île-de-France", ["Paris, Île-de-France", "Paris"], ("Paris", "Île-de-France", "FR")),
    ("Paris, US", ["Paris, US", "Paris"], ("Paris", "Texas", "US")),
    ("Paris, the United States", ["Paris, the United States", "Paris"], ("Paris", "Texas", "US")),
])
async def test_a_state_or_country_after_the_name_picks_the_right_one(
        words: str, asked: list[str], found: tuple[str, str, str]) -> None:
    web = cities({"Paris": [OM_PARIS, OM_PARIS_TEXAS]})
    place = await Geo(fetcher(web)).geocode(words)
    assert (place.name, place.region, place.country_code) == found
    assert names(web) == asked and set(web.hosts()) == {"geocoding-api.open-meteo.com"}


async def test_short_forms_of_countries_and_provinces_are_understood() -> None:
    london = om_row("London", 51.5085, -0.1257, country_code="GB", country="United Kingdom", admin1="England",
                    timezone="Europe/London", population=8_961_989)
    ontario = om_row("London", 42.9834, -81.2330, country_code="CA", country="Canada", admin1="Ontario",
                     timezone="America/Toronto", population=346_765)
    for words, code in (("London, UK", "GB"), ("London, ON", "CA"), ("London Ontario", "CA"),
                        ("London, Great Britain", "GB"), ("London, Canada", "CA")):
        place = await Geo(fetcher(cities({"London": [london, ontario]}))).geocode(words)
        assert place.country_code == code, words


async def test_words_that_fit_no_row_are_not_bent_to_fit() -> None:
    """"Paris, Japan" is not Paris, France: the words go on to the next geocoder instead."""
    web = cities({"Paris": [OM_PARIS, OM_PARIS_TEXAS]})
    web.on(geo.NOMINATIM_SEARCH, []).on(geo.PHOTON_SEARCH, {"features": []})
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(web)).geocode("Paris, Japan")
    assert caught.value.kind == "notfound"
    assert web.hosts() == ["geocoding-api.open-meteo.com"] * 2 + ["nominatim.openstreetmap.org", "photon.komoot.io"]


async def test_a_place_of_the_same_name_near_the_user_wins() -> None:
    missouri = om_row("Springfield", 37.2153, -93.2982, admin1="Missouri", population=169_176)
    illinois = om_row("Springfield", 39.8017, -89.6437, admin1="Illinois", population=114_394)
    mass = om_row("Springfield", 42.1015, -72.5898, admin1="Massachusetts", timezone="America/New_York",
                  population=155_929)
    rows = {"Springfield": [missouri, mass, illinois]}
    far = await Geo(fetcher(cities(rows))).geocode("Springfield")
    near = await Geo(fetcher(cities(rows))).geocode("Springfield", near=CHICAGO_PLACE)
    assert (far.region, near.region) == ("Missouri", "Illinois")
    named = await Geo(fetcher(cities(rows))).geocode("Springfield, MA", near=CHICAGO_PLACE)
    assert named.region == "Massachusetts"  # what the words say beats what is near


async def test_a_small_town_nearby_does_not_beat_a_far_city_many_times_its_size() -> None:
    dallas = Place(name="Dallas", lat=32.7767, lon=-96.7970, region="Texas", country_code="US")
    place = await Geo(fetcher(cities({"Paris": [OM_PARIS, OM_PARIS_TEXAS]}))).geocode("Paris", near=dallas)
    assert place.country_code == "FR"


async def test_a_big_town_is_found_by_its_name_in_another_language() -> None:
    """Asked for "München", Open-Meteo puts Munich first and two villages that are spelled
    München after it. The name fits the villages to the letter; the city is what was meant."""
    munich = om_row("Munich", 48.1374, 11.5755, country_code="DE", country="Germany", admin1="Bavaria",
                    timezone="Europe/Berlin", population=1_260_391)
    hamlet = om_row("München", 49.5633, 11.5747, country_code="DE", country="Germany", admin1="Bavaria",
                    timezone="Europe/Berlin", population=180)
    place = await Geo(fetcher(cities({"München": [munich, hamlet, {**hamlet, "population": 0}]}))).geocode("München")
    assert (place.name, place.lat) == ("Munich", 48.1374)
    # A first row that is no big town, or no bigger than its namesakes, is just another name.
    small = {**munich, "population": 60_000}
    assert (await Geo(fetcher(cities({"München": [small, hamlet]}))).geocode("München")).name == "München"
    rival = {**hamlet, "population": 400_000}
    assert (await Geo(fetcher(cities({"München": [munich, rival]}))).geocode("München")).name == "München"
    # And a name that fits the first row to the letter needs no such rule.
    assert (await Geo(fetcher(cities({"Munich": [munich, hamlet]}))).geocode("Munich")).name == "Munich"


async def test_the_row_that_has_every_word_of_the_name_comes_first() -> None:
    """The map answers "O'Hare Airport" with a radio beacon called O'Hare first and the airport
    second. The row whose own name has all the words is the one that was asked for."""
    beacon = nominatim_row("O'Hare", 41.9875, -87.9048, category="aeroway", sort="navigationaid", importance=0.31,
                           address={"city": "Chicago", "state": "Illinois", "country_code": "us"})
    airport = nominatim_row("Chicago O'Hare International Airport", 41.9786, -87.9048, category="aeroway",
                            sort="aerodrome", importance=0.55,
                            address={"city": "Chicago", "state": "Illinois", "country_code": "us"})
    lesser = nominatim_row("O'Hare Airport Transit System", 41.98, -87.89, category="railway", sort="station",
                           importance=0.2, address={"city": "Chicago", "state": "Illinois", "country_code": "us"})
    web = cities().on(geo.NOMINATIM_SEARCH, [beacon, lesser, airport])
    place = await Geo(fetcher(web)).geocode("O'Hare Airport")
    assert (place.name, place.lat) == ("Chicago O'Hare International Airport", 41.9786)
    # The first row stays first when it has the words itself, and when no row has them all.
    assert geo._named_first([airport, beacon], "O'Hare Airport, Chicago") == [airport, beacon]
    assert geo._named_first([beacon, lesser], "O'Hare Cargo") == [beacon, lesser]
    assert geo._named_first([], "O'Hare") == [] and geo._named_first([beacon], " , ") == [beacon]


# -- a second opinion ------------------------------------------------------------

HAMLET = om_row("Central Park", 46.9734, -123.6924, admin1="Washington", timezone="America/Los_Angeles",
                population=2_685)
PARK = nominatim_row("Central Park", 40.7827, -73.9654, category="leisure", sort="park", importance=0.62, address={
    "leisure": "Central Park", "suburb": "Manhattan", "city": "New York", "state": "New York",
    "country": "United States", "country_code": "us"})
PARK_ZOO = nominatim_row("Central Park Zoo", 40.7678, -73.9718, category="tourism", sort="zoo", importance=0.47,
                         address={"city": "New York", "state": "New York", "country_code": "us"})
LOCAL_PARK = nominatim_row("Central Park", 41.7005, -87.7790, category="leisure", sort="park", importance=0.0001,
                           address={"town": "Oak Lawn", "state": "Illinois", "country_code": "us"})
LOUVRES = om_row("Louvres", 49.0446, 2.5048, country_code="FR", country="France", admin1="Île-de-France",
                 timezone="Europe/Paris", population=9_323)
MUSEUM = nominatim_row("Louvre Museum", 48.8611, 2.3364, category="tourism", sort="museum", importance=0.61, address={
    "tourism": "Louvre Museum", "road": "Rue de Rivoli", "city": "Paris", "state": "Île-de-France",
    "country": "France", "country_code": "fr"})
OLYMPIA = Place(name="Olympia", lat=47.0379, lon=-122.9007, region="Washington", country_code="US")


def maps_asked(web: FakeNet) -> list[str]:
    """What OpenStreetMap's search was asked for, in order."""
    return [r["query"]["q"] for r in web.to("nominatim.openstreetmap.org")]


async def test_a_famous_sight_outshines_a_small_town_of_its_name_far_away() -> None:
    """What a real PC showed: "Central Park" was a hamlet of 2,700 people in Washington State.
    Open-Meteo knows towns; the map also knows the park, and says how well known each thing is."""
    web = cities({"Central Park": [HAMLET, {**HAMLET, "admin1": "Georgia", "population": 0}]})
    web.on(geo.NOMINATIM_SEARCH, [LOCAL_PARK, PARK_ZOO, PARK])
    place = await Geo(fetcher(web)).geocode("Central Park", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.region, place.kind, place.source) == (
        "Central Park", "New York", "New York", "poi", "nominatim")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "nominatim.openstreetmap.org"]
    assert maps_asked(web) == ["Central Park"] and "viewbox" in web.requests[1]["query"]
    # (The best known of the things called that: not the first row, a park of no renown near the user.)


@pytest.mark.parametrize("answer", [
    [nominatim_row("Central Park", 46.9741, -123.6902, sort="hamlet", importance=0.62)],  # the hamlet itself
    [{**PARK, "importance": 0.45}],  # a namesake elsewhere that is not famous
    [PARK_ZOO, {**PARK, "name": "Grand Central Park"}],  # famous, but not called just that
    [{**PARK, "lat": "not a number"}], [], {"error": "Unable to geocode"}, (500, "Oops"), (429, "Slow down"), offline,
])
async def test_a_small_town_stands_when_the_map_has_nothing_more_famous_of_its_name(answer: Any) -> None:
    web = cities({"Central Park": [HAMLET]}).on(geo.NOMINATIM_SEARCH, answer)
    place = await Geo(fetcher(web)).geocode("Central Park")
    assert (place.region, place.timezone, place.source) == ("Washington", "America/Los_Angeles", "open-meteo")
    assert maps_asked(web) == ["Central Park"]


async def test_a_sight_named_with_more_words_counts_when_it_begins_with_the_words() -> None:
    hamlet = om_row("Yosemite", 37.3470, -84.8244, admin1="Kentucky", timezone="America/New_York")
    park = nominatim_row("Yosemite National Park", 37.8651, -119.5383, category="boundary", sort="national_park",
                         importance=0.66, address={"state": "California", "country_code": "us"})
    web = cities({"Yosemite": [hamlet]}).on(geo.NOMINATIM_SEARCH, [park])
    assert (await Geo(fetcher(web)).geocode("Yosemite")).name == "Yosemite National Park"


@pytest.mark.parametrize(("words", "rows", "near"), [
    ("Central Park", [HAMLET], OLYMPIA),  # small, but near the user
    ("Central Park", [{**HAMLET, "population": 10_000}], None),  # a town of ten thousand
    ("Central Park, Washington", [HAMLET], None),  # the words say which one
    ("Central Park WA", [HAMLET], None),
    ("JFK", [om_row("John F. Kennedy International Airport", 40.6398, -73.7787, admin1="New York")], None),
    ("Sankt Moritz", [om_row("St. Moritz", 46.4979, 9.8384, country_code="CH", population=5_067)], None),
    ("Vegas", [om_row("Las Vegas", 36.1750, -115.1372, admin1="Nevada", population=641_903)], None),
])
async def test_a_pick_that_is_not_in_doubt_asks_nobody_else(words: str, rows: list[dict], near: Place | None) -> None:
    """A small town near the user, a town of some size, a name that comes with its region, and
    a place found under quite another name (its short name, its name in another language)."""
    web = cities({words: rows, "Central Park": rows}).on(geo.NOMINATIM_SEARCH, [PARK])
    place = await Geo(fetcher(web)).geocode(words, near=near)
    assert place.source == "open-meteo" and place.name == rows[0]["name"]
    assert set(web.hosts()) == {"geocoding-api.open-meteo.com"}


async def test_a_town_whose_name_only_begins_like_the_words_gives_way_to_the_sight_they_name() -> None:
    """What a real PC showed: a walk from the Eiffel Tower to the "Louvre" went 19 miles to the
    town of Louvres. Nothing is called Louvre at Open-Meteo; the map knows the museum."""
    eiffel = Place(name="Eiffel Tower", lat=48.8583, lon=2.2945, locality="Paris", country_code="FR", kind="poi")
    web = cities({"Louvre": [LOUVRES, om_row("Louvrechy", 49.7335, 2.3953, country_code="FR", population=152)]})
    web.on(geo.NOMINATIM_SEARCH, [MUSEUM])
    place = await Geo(fetcher(web)).geocode("Louvre", near=eiffel)
    assert (place.name, place.locality, place.kind, place.timezone) == ("Louvre Museum", "Paris", "poi", "")
    assert geo.haversine_km(place.lat, place.lon, eiffel.lat, eiffel.lon) < 4  # (not 25 km away in Louvres)


async def test_the_same_spot_under_its_own_name_keeps_the_time_zone() -> None:
    """"Navy Pier" finds a park called Navy Pier Park at Open-Meteo. The map has the pier itself,
    a few steps away: the pier it is, and the time zone Open-Meteo told stays."""
    park = om_row("Navy Pier Park", 41.8920, -87.6131, admin1="Illinois", feature_code="PRK")
    pier = nominatim_row("Navy Pier", 41.8917, -87.6043, category="tourism", sort="attraction", importance=0.5,
                         address={"tourism": "Navy Pier", "city": "Chicago", "state": "Illinois", "country_code": "us"})
    web = cities({"Navy Pier": [park]}).on(geo.NOMINATIM_SEARCH, [pier])
    place = await Geo(fetcher(web)).geocode("Navy Pier", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.timezone, place.source) == (
        "Navy Pier", "Chicago", "America/Chicago", "nominatim")


@pytest.mark.parametrize("answer", [
    [nominatim_row("Zermat", -34.6037, -58.3816, category="amenity", sort="restaurant", importance=0.0001)],  # a shop
    [nominatim_row("Hotel Zermatt", 46.02, 7.75, category="tourism", sort="hotel", importance=0.4)],  # not the words
    [], (500, "Oops"), offline,
])
async def test_a_town_found_by_a_misspelt_name_stands_when_the_map_has_no_sight_of_that_name(answer: Any) -> None:
    town = om_row("Zermatt", 46.0201, 7.7491, country_code="CH", country="Switzerland", timezone="Europe/Zurich",
                  population=5_802)
    web = cities({"Zermat": [town]}).on(geo.NOMINATIM_SEARCH, answer)
    place = await Geo(fetcher(web)).geocode("Zermat")
    assert (place.name, place.source) == ("Zermatt", "open-meteo") and maps_asked(web) == ["Zermat"]


async def test_a_second_opinion_is_given_six_seconds_and_remembered_for_the_day() -> None:
    web = cities({"Central Park": [HAMLET]}).on(geo.NOMINATIM_SEARCH, [PARK])
    finder = Geo(fetcher(web))
    first = await finder.geocode("Central Park")
    assert first == await finder.geocode("Central Park") and len(web.requests) == 2
    assert web.requests[1]["timeout"] == 6.0


@pytest.mark.parametrize(("row", "words", "near", "doubt"), [
    (HAMLET, "Central Park", None, "small"), (HAMLET, "central  PARK", CHICAGO_PLACE, "small"),
    (HAMLET, "Central Park", OLYMPIA, ""), ({**HAMLET, "population": 10_000}, "Central Park", None, ""),
    ({**HAMLET, "population": 0}, "Central Park", None, "small"),
    (LOUVRES, "Louvre", None, "other"), (LOUVRES, "Louvre", Place(name="Paris", lat=48.85, lon=2.35), "other"),
    ({**LOUVRES, "population": 100_000}, "Louvre", None, ""),
    (om_row("Navy Pier Park", 41.892, -87.6131), "Navy Pier", CHICAGO_PLACE, "other"),
    (om_row("Las Vegas", 36.175, -115.1372, population=9_000), "Vegas", None, "other"),
    (om_row("Munich", 48.1374, 11.5755, population=9_000), "München", None, ""),
    (om_row("John F. Kennedy International Airport", 40.6398, -73.7787), "JFK", None, ""),
    (om_row("", 1.0, 1.0), "Somewhere", None, ""), (HAMLET, " , ", None, ""),
])
def test_when_open_meteos_pick_is_in_doubt(row: dict, words: str, near: Place | None, doubt: str) -> None:
    assert geo._doubt(row, words, near) == doubt


# -- postal codes ---------------------------------------------------------------

UPTOWN = (41.9742, -87.6625)  # the code 60640, 11 km north of the centre of Chicago
ZIPPOPOTAM = "https://api.zippopotam.us/"
POSTCODE_QUERY = {"format": "jsonv2", "addressdetails": "1", "limit": "5", "accept-language": "en"}


def chicago_codes(*codes: str) -> FakeNet:
    """An internet where Open-Meteo knows these codes as Chicago's, and nobody else is there."""
    town = om_row("Chicago", *CHICAGO, admin1="Illinois", population=2_720_546, postcodes=codes)
    return cities({code: [town] for code in codes})


async def test_a_postal_code_gets_its_town_from_open_meteo_and_its_own_point_from_the_map() -> None:
    """Open-Meteo knows which town a code belongs to, and its time zone, but puts every code at
    the centre of the town: "coffee near 60640" was looked for 11 km from 60640."""
    web = chicago_codes("60640").on(geo.NOMINATIM_SEARCH, [osm_postcode("60640", *UPTOWN, suburb="Uptown",
                                                                        city="Chicago", county="Cook County")])
    place = await Geo(fetcher(web)).geocode("60640", country="us")
    assert place == Place(name="Chicago", lat=41.9742, lon=-87.6625, region="Illinois", country="United States",
                          country_code="US", timezone="America/Chicago", kind="postcode", postcode="60640",
                          source="nominatim")
    town, point = web.requests
    assert town["query"] == {"name": "60640", "count": "10", "language": "en", "format": "json", "countryCode": "US"}
    assert point["host"] == "nominatim.openstreetmap.org"
    assert point["query"] == {"postalcode": "60640", "countrycodes": "us", **POSTCODE_QUERY}
    longer = await Geo(fetcher(web)).geocode("60640-1234", country="US")
    assert (longer.name, longer.postcode, longer.lat) == ("Chicago", "60640", 41.9742)


async def test_a_point_in_another_town_is_not_believed() -> None:
    """OpenStreetMap has 60601, in the middle of Chicago, in the village of Riverside 14 km to
    the west. A point that is neither in the code's town nor near its centre is passed over,
    and Zippopotam is asked."""
    web = chicago_codes("60601")
    web.on(geo.NOMINATIM_SEARCH, [osm_postcode("60601", 41.8364, -87.8139, village="Riverside",
                                               municipality="Riverside Township", county="Cook County")])
    web.on(ZIPPOPOTAM, zippopotam("60601", 41.8858, -87.6181))
    place = await Geo(fetcher(web)).geocode("60601", country="US")
    assert (place.name, place.lat, place.lon, place.source) == ("Chicago", 41.8858, -87.6181, "zippopotam")
    assert (place.timezone, place.region, place.postcode) == ("America/Chicago", "Illinois", "60601")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "nominatim.openstreetmap.org", "api.zippopotam.us"]
    assert web.requests[2]["url"] == "https://api.zippopotam.us/us/60601"
    # When that one has it elsewhere too, the centre of the town is what is left.
    web = chicago_codes("60601")
    web.on(geo.NOMINATIM_SEARCH, [osm_postcode("60601", 41.8364, -87.8139, village="Riverside")])
    web.on(ZIPPOPOTAM, zippopotam("60601", 40.1164, -88.2434, place="Champaign"))
    place = await Geo(fetcher(web)).geocode("60601", country="US")
    assert (place.name, place.lat, place.lon, place.source) == ("Chicago", *CHICAGO, "open-meteo")


async def test_a_point_under_another_name_near_the_centre_of_the_town_is_believed() -> None:
    """The two maps do not always call a town the same ("Saint Louis", "St. Louis"; a suburb
    for the town): a point a walk from the town's centre is in that town."""
    web = chicago_codes("60602").on(geo.NOMINATIM_SEARCH, [osm_postcode("60602", 41.8830, -87.6290, suburb="Loop",
                                                                        county="Cook County")])
    place = await Geo(fetcher(web)).geocode("60602", country="US")
    assert (place.name, place.lat, place.lon, place.source) == ("Chicago", 41.8830, -87.6290, "nominatim")
    assert "api.zippopotam.us" not in web.hosts()


@pytest.mark.parametrize("others", ["nobody", "down"])
async def test_a_postal_code_without_a_point_of_its_own_is_the_centre_of_its_town(others: str) -> None:
    web = chicago_codes("60601", "60602")
    if others == "down":  # (the town is known: that the others failed is no failure of the lookup)
        web.on(geo.NOMINATIM_SEARCH, (503, "")).on(ZIPPOPOTAM, offline)
    place = await Geo(fetcher(web)).geocode("60601", country="us")
    assert place == Place(name="Chicago", lat=41.8781, lon=-87.6298, region="Illinois", country="United States",
                          country_code="US", timezone="America/Chicago", kind="postcode", postcode="60601",
                          source="open-meteo")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "nominatim.openstreetmap.org", "api.zippopotam.us"]


async def test_a_row_for_another_code_is_not_the_code() -> None:
    web = cities({"60613": [om_row("Sixty", 10.0, 10.0, postcodes=("60614",)), OM_CHICAGO]})
    web.on(geo.NOMINATIM_SEARCH, [osm_postcode("60614", 41.9227, -87.6533), {"lat": "x"},
                                  nominatim_row("60613", 41.0, -87.0, category="highway", sort="residential")])
    with pytest.raises(LiveError) as caught:  # (Open-Meteo's rows are for other codes, the map's are too)
        await Geo(fetcher(web)).geocode("60613", country="US")
    assert caught.value.kind == "notfound"


async def test_a_postal_code_open_meteo_does_not_know_goes_to_the_map() -> None:
    """Open-Meteo knows no codes at all in Germany, Australia, Mexico, India or Italy."""
    web = cities().on(geo.NOMINATIM_SEARCH, [osm_postcode("10115", 52.5323, 13.3846, suburb="Mitte", city="Berlin",
                                                          state="Berlin", country="Germany", country_code="de")])
    place = await Geo(fetcher(web)).geocode("10115", country="DE")
    assert place == Place(name="Berlin", lat=52.5323, lon=13.3846, region="Berlin", country="Germany",
                          country_code="DE", kind="postcode", postcode="10115", source="nominatim")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "nominatim.openstreetmap.org"]
    assert web.requests[1]["query"] == {"postalcode": "10115", "countrycodes": "de", **POSTCODE_QUERY}


async def test_a_postal_code_only_zippopotam_knows() -> None:
    web = cities().on(geo.NOMINATIM_SEARCH, [])
    web.on(ZIPPOPOTAM + "us/73301", zippopotam("73301", 30.3264, -97.7713, place="Austin", state="Texas"))
    place = await Geo(fetcher(web)).geocode("73301", country="US")
    assert place == Place(name="Austin", lat=30.3264, lon=-97.7713, region="Texas", country="United States",
                          country_code="US", kind="postcode", postcode="73301", source="zippopotam")
    # An answer without a usable place is no answer.
    for answer in ({}, {"places": "Austin"}, {"places": [{"place name": "Austin", "latitude": "north"}]},
                   {"places": [{"place name": "", "latitude": "30.3", "longitude": "-97.7"}, "Austin"]}, [1, 2]):
        odd = cities().on(geo.NOMINATIM_SEARCH, []).on(ZIPPOPOTAM, answer)
        with pytest.raises(LiveError) as caught:
            await Geo(fetcher(odd)).geocode("73301", country="US")
        assert caught.value.kind == "notfound"


async def test_a_code_the_users_country_does_not_have_is_looked_for_everywhere() -> None:
    """Which country a code of digits is in can't be told from the code. The user's own country
    comes first; a code it does not have is somebody else's."""
    sydney = om_row("Sydney", -33.8678, 151.2073, country_code="AU", country="Australia",
                    admin1="New South Wales", timezone="Australia/Sydney", population=4_627_345, postcodes=("2000",))
    web = cities().on(geo.OPEN_METEO_GEOCODE, lambda request: {"results": [sydney]}
                      if "countryCode" not in request["query"] else NOBODY_HOME)
    web.on(geo.NOMINATIM_SEARCH, lambda request: [osm_postcode(
        "2000", -33.8698, 151.2083, city="Sydney", state="New South Wales", country="Australia", country_code="au")]
        if request["query"].get("countrycodes") == "au" else [])
    place = await Geo(fetcher(web)).geocode("2000", country="US")
    assert (place.name, place.country_code, place.lat, place.timezone) == ("Sydney", "AU", -33.8698,
                                                                           "Australia/Sydney")
    assert [(r["host"].split(".")[0], r["query"].get("countryCode") or r["query"].get("countrycodes") or
             r["path"].strip("/")) for r in web.requests] == [
        ("geocoding-api", "US"), ("nominatim", "us"), ("api", "us/2000"), ("geocoding-api", "v1/search"),
        ("nominatim", "au")]


async def test_a_postal_code_without_a_country_is_asked_as_it_is() -> None:
    web = cities().on(geo.NOMINATIM_SEARCH, [osm_postcode("10115", 52.5323, 13.3846, suburb="Mitte", city="Berlin",
                                                          state="Berlin", country="Germany", country_code="de")])
    place = await Geo(fetcher(web)).geocode("10115")
    assert (place.name, place.lat, place.source) == ("Berlin", 52.5323, "nominatim")
    assert "countryCode" not in web.requests[0]["query"] and "countrycodes" not in web.requests[1]["query"]
    assert "api.zippopotam.us" not in web.hosts()  # (it needs a country)
    # Nobody knows the code: no such place. Photon has no postal codes and is not asked.
    nowhere = cities().on(geo.NOMINATIM_SEARCH, []).on(geo.PHOTON_SEARCH, {"features": [HOUSE]})
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(nowhere)).geocode("60613")
    assert caught.value.kind == "notfound" and "photon.komoot.io" not in nowhere.hosts()


BOGUS = osm_postcode("99999", 39.9011, -81.8487, county="Muskingum County", state="Ohio")


@pytest.mark.parametrize("country", ["US", "", "DE"])
async def test_an_american_code_only_the_map_knows_needs_a_second_witness(country: str) -> None:
    """What a real PC showed: the map holds a code 99999 somewhere in Ohio. Open-Meteo lists the
    codes of the United States and has no such code, and neither has Zippopotam: no such place."""
    web = cities().on(geo.NOMINATIM_SEARCH, lambda request: [BOGUS] if request["query"].get(
        "countrycodes", "us") == "us" else []).on(ZIPPOPOTAM, (404, "{}"))
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(web)).geocode("99999", country=country)
    assert caught.value.kind == "notfound"
    assert "us/99999" in [r["path"].strip("/") for r in web.to("api.zippopotam.us")]


async def test_a_code_the_second_witness_knows_too_is_the_maps_point() -> None:
    web = cities().on(geo.NOMINATIM_SEARCH, [osm_postcode("60613", 41.9543, -87.6575)])
    web.on(ZIPPOPOTAM + "us/60613", zippopotam("60613", 41.9530, -87.6600))
    place = await Geo(fetcher(web)).geocode("60613")  # (asked without a country: the map says which)
    assert (place.name, place.lat, place.source) == ("Chicago", 41.9543, "nominatim")
    assert [r["path"] for r in web.to("api.zippopotam.us")] == ["/us/60613"]


@pytest.mark.parametrize("silence", [(500, "Oops"), (429, "Slow down"), offline, {"places": []}])
async def test_a_second_witness_that_cannot_be_heard_is_no_objection(silence: Any) -> None:
    web = cities().on(geo.NOMINATIM_SEARCH, [osm_postcode("60613", 41.9543, -87.6575)]).on(ZIPPOPOTAM, silence)
    place = await Geo(fetcher(web)).geocode("60613", country="US")
    assert (place.lat, place.source) == (41.9543, "nominatim")


async def test_no_witness_is_called_when_open_meteo_itself_could_not_say() -> None:
    web = FakeNet().on(geo.OPEN_METEO_GEOCODE, (500, "Oops"))
    web.on(geo.NOMINATIM_SEARCH, [osm_postcode("60613", 41.9543, -87.6575)])
    place = await Geo(fetcher(web)).geocode("60613", country="US")
    assert place.lat == 41.9543 and "api.zippopotam.us" not in web.hosts()


async def test_a_point_under_the_towns_name_is_believed_as_far_out_as_the_town_reaches() -> None:
    """What a real PC showed: Zippopotam puts 00501 of Holtsville, New York, 36 km east of
    Holtsville, a place of 20,000 people. A town that size does not reach that far."""
    holtsville = om_row("Holtsville", 40.8154, -73.0451, admin1="New York", timezone="America/New_York",
                        population=19_714, postcodes=("00501",))
    far_east = zippopotam("00501", 40.9223, -72.6371, place="Holtsville", state="New York")
    web = cities({"00501": [holtsville]}).on(geo.NOMINATIM_SEARCH, []).on(ZIPPOPOTAM + "us/00501", far_east)
    place = await Geo(fetcher(web)).geocode("00501", country="US")
    assert (place.name, place.lat, place.lon, place.source) == ("Holtsville", 40.8154, -73.0451, "open-meteo")
    # A city of two million does (as Chicago's 60640 lies 14 km north of its centre).
    city = cities({"00501": [{**holtsville, "population": 2_000_000}]})
    city.on(geo.NOMINATIM_SEARCH, []).on(ZIPPOPOTAM + "us/00501", far_east)
    place = await Geo(fetcher(city)).geocode("00501", country="US")
    assert (place.lat, place.lon, place.source) == (40.9223, -72.6371, "zippopotam")


@pytest.mark.parametrize(("people", "km"), [(None, 10.0), (0, 10.0), (800, 10.0), (1_000, 10.0), (20_000, 23.0),
                                            (100_000, 30.0), (1_000_000, 40.0), (8_000_000, 49.0)])
def test_how_far_a_town_reaches_goes_by_its_people(people: int | None, km: float) -> None:
    assert round(geo._town_reach({"population": people}), 1) == km


async def test_a_service_that_does_not_answer_is_not_a_code_that_does_not_exist() -> None:
    web = cities().on(geo.NOMINATIM_SEARCH, (503, ""))
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(web)).geocode("10115", country="DE")
    assert (caught.value.kind, caught.value.service) == ("failed", "nominatim")
    # (And the code is not looked for in other countries: Germany's own answer is still owed.)
    assert web.hosts() == ["geocoding-api.open-meteo.com", "nominatim.openstreetmap.org", "api.zippopotam.us"]
    gone = FakeNet().on("https://", offline)
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(gone)).geocode("10115", country="DE")
    assert caught.value.kind == "offline"


# -- a state named as if it were a town ---------------------------------------------

SEATTLE = Place(name="Seattle", lat=47.6062, lon=-122.3321, region="Washington", country="United States",
                country_code="US", timezone="America/Los_Angeles", source="open-meteo")
COLUMBUS = Place(name="Columbus", lat=39.9612, lon=-82.9988, region="Ohio", country_code="US")
OM_JACKSONVILLE = om_row("Jacksonville", 30.3322, -81.6557, admin1="Florida", timezone="America/New_York",
                         population=949_611)
OM_FLORIDA_UY = om_row("Florida", -34.0956, -56.2142, country_code="UY", country="Uruguay", admin1="Florida",
                       timezone="America/Montevideo", population=32_234)
OM_GEORGIA = om_row("Georgia", 41.9998, 43.4999, country_code="GE", country="Georgia", timezone="Asia/Tbilisi",
                    population=3_731_000, feature_code="PCLI")
OM_ATLANTA = om_row("Atlanta", 33.749, -84.388, admin1="Georgia", timezone="America/New_York", population=498_715)


async def test_a_state_named_by_itself_is_answered_by_its_largest_city() -> None:
    """Open-Meteo knows no states: "Florida" came back as a town in Uruguay, and the map's
    middle of Florida is a field. A state has no weather and no clock of its own, so its
    largest city answers, and the place says that it does."""
    web = cities({"Florida": [OM_FLORIDA_UY, om_row("Florida", 22.5, -78.2, country_code="CU", population=50_000)],
                  "Jacksonville": [om_row("Jacksonville", 34.75, -77.43, admin1="North Carolina", population=70_000),
                                   OM_JACKSONVILLE]})
    place = await Geo(fetcher(web)).geocode("Florida", country="US")
    assert place == Place(name="Jacksonville", lat=30.3322, lon=-81.6557, region="Florida", country="United States",
                          country_code="US", timezone="America/New_York", source="open-meteo", instead_of="Florida")
    assert Place.from_dict(place.as_dict()) == place  # (a location set to "Florida" keeps saying so)
    assert names(web) == ["Florida", "Jacksonville"]
    assert web.requests[1]["query"] == {"name": "Jacksonville", "count": "20", "language": "en", "format": "json",
                                        "countryCode": "US"}
    # In Uruguay "Florida" is the town of that name.
    assert (await Geo(fetcher(web)).geocode("Florida", country="UY")).country_code == "UY"
    # Said as a state, or with its country, it is the state for everybody.
    for words in ("Florida, USA", "State of Florida", "florida state", "Florida United States"):
        assert (await Geo(fetcher(web)).geocode(words, country="UY")).instead_of == "Florida", words


async def test_a_state_whose_largest_city_is_not_found_is_looked_up_like_any_name() -> None:
    web = cities({"Florida": [OM_FLORIDA_UY], "Jacksonville": [om_row("Jacksonville", 34.75, -77.43,
                                                                         admin1="North Carolina")]})
    place = await Geo(fetcher(web)).geocode("Florida", country="US")
    assert (place.name, place.country_code, place.instead_of) == ("Florida", "UY", "")


async def test_a_city_open_meteo_calls_a_metropolitan_area_goes_by_its_own_name() -> None:
    """What a real PC showed: Montana's largest city came back as "Billings Metropolitan Area"."""
    metro = om_row("Billings Metropolitan Area", 45.7833, -108.5007, admin1="Montana", timezone="America/Denver",
                   population=117_116, feature_code="PPLA2")
    village = om_row("Billings", 37.0676, -93.5521, admin1="Missouri", population=1_083)
    web = cities({"Montana": [], "Billings": [metro, village]})
    state = await Geo(fetcher(web)).geocode("Montana")
    assert (state.name, state.region, state.instead_of) == ("Billings", "Montana", "Montana")
    town = await Geo(fetcher(web)).geocode("Billings")
    assert (town.name, town.region, town.label()) == ("Billings", "Montana", "Billings, Montana, United States")
    assert set(web.hosts()) == {"geocoding-api.open-meteo.com"}  # (a big town: nobody else is asked)
    # What is no town keeps its name, and so does a town called nothing but that.
    area = om_row("Tokyo Metropolitan Area", 35.6895, 139.6917, country_code="JP", feature_code="ADM1")
    assert geo._open_meteo_place(area).name == "Tokyo Metropolitan Area"  # type: ignore[union-attr]
    assert geo._open_meteo_place(om_row(" Metropolitan Area", 1.0, 1.0)).name == "Metropolitan Area"  # type: ignore[union-attr]


async def test_georgia_is_a_state_at_home_and_a_country_abroad() -> None:
    web = cities({"Georgia": [OM_GEORGIA], "Atlanta": [OM_ATLANTA]})
    at_home = await Geo(fetcher(web)).geocode("Georgia", country="US")
    assert (at_home.name, at_home.instead_of) == ("Atlanta", "Georgia")
    for country in ("DE", ""):
        abroad = await Geo(fetcher(web)).geocode("Georgia", country=country)
        assert (abroad.name, abroad.country_code, abroad.instead_of) == ("Georgia", "GE", "")


async def test_washington_is_the_state_for_the_people_who_live_in_it() -> None:
    capital = om_row("Washington D.C.", 38.8951, -77.0364, admin1="District of Columbia", population=689_545,
                     timezone="America/New_York", feature_code="PPLC")
    web = cities({"Washington": [capital, om_row("Washington", 40.17, -80.25, admin1="Pennsylvania",
                                                 population=13_500)],
                  "Seattle": [om_row("Seattle", 47.6062, -122.3321, admin1="Washington",
                                     timezone="America/Los_Angeles", population=737_015)]})
    here = await Geo(fetcher(web)).geocode("Washington", near=SEATTLE, country="US")
    assert (here.name, here.region, here.instead_of) == ("Seattle", "Washington", "Washington")
    for near in (COLUMBUS, None):
        there = await Geo(fetcher(web)).geocode("Washington", near=near, country="US")
        assert (there.name, there.instead_of) == ("Washington D.C.", "")
    said = await Geo(fetcher(web)).geocode("Washington State", near=COLUMBUS, country="US")
    assert (said.name, said.instead_of) == ("Seattle", "Washington")


@pytest.mark.parametrize(("words", "state", "sure"), [
    ("Florida", "Florida", False), ("florida", "Florida", False), ("FLORIDA ", "Florida", False),
    ("Florida, USA", "Florida", True), ("Florida, United States", "Florida", True), ("Florida US", "Florida", True),
    ("Georgia United States", "Georgia", True), ("State of Georgia", "Georgia", True),
    ("the state of Georgia", "Georgia", True), ("Georgia state", "Georgia", True),
    ("New York State", "New York", True), ("Province of Quebec", "Quebec", True),
    ("Quebec province, Canada", "Quebec", True), ("Washington State", "Washington", True),
    ("Ontario", "Ontario", False), ("Ontario, Canada", "Ontario", True), ("Québec, Canada", None, False),
    ("Victoria", "Victoria", False), ("Victoria, Australia", "Victoria", True),
    ("New South Wales", "New South Wales", False), ("NSW", "New South Wales", False),
    ("Newfoundland", "Newfoundland and Labrador", False), ("Yukon Territory", "Yukon", False),
    ("England", "England", False), ("Northern Ireland, UK", "Northern Ireland", True),
    ("Wales, United Kingdom", "Wales", True), ("West Virginia", "West Virginia", False),
    # The names people mean a town by, and names that are no state's.
    ("New York", None, False), ("New York, USA", None, False), ("Quebec", None, False),
    ("Washington", None, False), ("Washington, USA", None, False), ("Washington, DC", None, False),
    ("Florida, Uruguay", None, False), ("Georgia, Vermont", None, False), ("Victoria, BC", None, False),
    ("Victoria BC", None, False), ("Paris", None, False), ("Kansas City", None, False), ("Ireland", None, False),
    ("Perth Western Australia", None, False), ("Virginia Beach", None, False), ("", None, False),
    ("state", None, False), ("State of Mind", None, False),
])
def test_which_words_name_a_state(words: str, state: str | None, sure: bool) -> None:
    named = geo._state_named(words, None)
    assert (named[0].name, named[1]) == (state, sure) if state is not None else named is None


def test_every_state_has_a_largest_city() -> None:
    assert {country: len(table) for country, table in geo._LARGEST.items()} == {"US": 50, "CA": 13, "AU": 8, "GB": 4}
    assert len(geo._STATES) == 75 + len(geo._STATE_ALIASES)  # (no name twice)
    for state in geo._STATES.values():
        assert state.city and state.city != state.name or state.name == "New York", state
        assert geo._state_named(f"State of {state.name}", None) == (state, True)
    assert geo._STATES["washington"].city == "Seattle" and geo._STATES["west virginia"].city == "Charleston"


@pytest.mark.parametrize(("state", "rows", "near", "country", "meant"), [
    # A country of that name, for a user outside the state's country.
    ("georgia", [OM_GEORGIA], None, "DE", True), ("georgia", [OM_GEORGIA], None, "", True),
    ("georgia", [OM_GEORGIA], None, "US", False), ("georgia", [OM_GEORGIA], None, "us", False),
    # A town of that name in the user's own country, for a state abroad.
    ("florida", [OM_FLORIDA_UY], None, "UY", True), ("florida", [OM_FLORIDA_UY], None, "US", False),
    ("florida", [OM_FLORIDA_UY], None, "DE", False), ("florida", [OM_FLORIDA_UY], None, "", False),
    ("ontario", [om_row("Ontario", 34.06, -117.65, admin1="California", population=171_214)], None, "US", True),
    ("ontario", [om_row("Ontario", 34.06, -117.65, admin1="California", population=171_214)], None, "CA", False),
    # A town of that name near the user, wherever the state is.
    ("delaware", [om_row("Delaware", 40.2987, -83.0680, admin1="Ohio", population=41_302)], COLUMBUS, "US", True),
    ("delaware", [om_row("Delaware", 40.2987, -83.0680, admin1="Ohio", population=41_302)], SEATTLE, "US", False),
    ("delaware", [om_row("Delaware", 40.2987, -83.0680, admin1="Ohio", population=41_302)], None, "US", False),
    # A hamlet of that name is nobody's first thought, and the state's own row is the state.
    ("delaware", [om_row("Delaware", 40.2987, -83.0680, admin1="Ohio", population=4_000)], COLUMBUS, "US", False),
    ("delaware", [om_row("Delaware", 40.2987, -83.0680, admin1="Ohio")], COLUMBUS, "US", False),
    ("ohio", [om_row("Ohio", 40.25, -83.0, population=11_000_000, feature_code="ADM1")], COLUMBUS, "US", False),
    # Rows of other names say nothing, and rows that can't be read are passed over.
    ("florida", [om_row("Floridablanca", 7.06, -73.09, country_code="CO", population=252_000)], None, "CO", False),
    ("delaware", [{"name": "Delaware", "population": 50_000, "latitude": "north"}, {"name": 5}], COLUMBUS, "US",
     False),
    ("florida", [], None, "UY", False),
])
def test_when_a_town_of_the_states_name_is_meant(state: str, rows: list[dict], near: Place | None, country: str,
                                                 meant: bool) -> None:
    assert geo._namesake_meant(rows, geo._STATES[state], near, country) is meant


# -- a country named as if it were a town ---------------------------------------------

OM_JAPAN = om_row("Japan", 35.6854, 139.7531, country_code="JP", country="Japan", timezone="Asia/Tokyo",
                  population=126_529_100, feature_code="PCLI")
OM_TOKYO = om_row("Tokyo", 35.6895, 139.6917, country_code="JP", country="Japan", admin1="Tokyo",
                  timezone="Asia/Tokyo", population=8_336_599, feature_code="PPLC")
TOKYO = Place(name="Tokyo", lat=35.6895, lon=139.6917, region="Tokyo", country="Japan", country_code="JP",
              timezone="Asia/Tokyo", source="open-meteo", instead_of="Japan")
OM_WASHINGTON = om_row("Washington", 38.8951, -77.0364, admin1="Washington, D.C.", timezone="America/New_York",
                       population=689_545, feature_code="PPLC")
OM_NETHERLANDS = om_row("Netherlands", 52.25, 5.75, country_code="NL", country="Netherlands",
                        timezone="Europe/Amsterdam", population=17_231_017, feature_code="PCLI")
OM_AMSTERDAM = om_row("Amsterdam", 52.374, 4.8897, country_code="NL", country="Netherlands",
                      admin1="North Holland", timezone="Europe/Amsterdam", population=741_636, feature_code="PPLC")
OM_HOLLAND_MI = om_row("Holland", 42.7875, -86.1089, admin1="Michigan", timezone="America/Detroit",
                       population=33_327)
OM_LEBANON = om_row("Lebanon", 33.8333, 35.8333, country_code="LB", country="Lebanon", timezone="Asia/Beirut",
                    population=6_848_925, feature_code="PCLI")
OM_BEIRUT = om_row("Beirut", 33.8933, 35.5016, country_code="LB", country="Lebanon", admin1="Beyrouth",
                   timezone="Asia/Beirut", population=1_916_100, feature_code="PPLC")
OM_LEBANON_PA = om_row("Lebanon", 40.3409, -76.4113, admin1="Pennsylvania", timezone="America/New_York",
                       population=25_726)
HARRISBURG = Place(name="Harrisburg", lat=40.2737, lon=-76.8844, region="Pennsylvania", country_code="US")
OM_ISRAEL = om_row("Israel", 31.5, 34.75, country_code="IL", country="Israel", timezone="Asia/Jerusalem",
                   population=8_883_800, feature_code="PCLI")
MAP_JAPAN = nominatim_row("Japan", 36.5748, 139.2394, category="boundary", sort="administrative",
                          addresstype="country", importance=0.93, address={"country": "Japan", "country_code": "jp"})


async def test_a_country_named_by_itself_is_answered_by_its_capital() -> None:
    """A country has no weather and no clock of its own either, and its middle is a mountain, a
    desert or the sea. Its capital answers, and the place says for what."""
    web = cities({"Japan": [OM_JAPAN, om_row("Japan", 38.2, -91.3, admin1="Missouri")],
                  "Tokyo": [om_row("Tokyo", 35.6895, 139.6917, country_code="JP", country="Japan",
                                   feature_code="ADM1"), OM_TOKYO]})
    place = await Geo(fetcher(web)).geocode("Japan", near=CHICAGO_PLACE, country="US")
    assert place == TOKYO and geo.whole(place) == "country"
    assert Place.from_dict(place.as_dict()) == place  # (a location set to "Japan" keeps saying so)
    assert names(web) == ["Japan", "Tokyo"]
    assert web.requests[1]["query"] == {"name": "Tokyo", "count": "20", "language": "en", "format": "json",
                                        "countryCode": "JP"}
    assert set(web.hosts()) == {"geocoding-api.open-meteo.com"}
    # A town in it is that town, as ever.
    web = cities({"Tokyo": [OM_TOKYO]})
    assert (await Geo(fetcher(web)).geocode("Tokyo")).instead_of == ""


@pytest.mark.parametrize(("words", "capital", "row", "whole"), [
    ("USA", "Washington", OM_WASHINGTON, "United States"), ("the US", "Washington", OM_WASHINGTON, "United States"),
    ("America", "Washington", OM_WASHINGTON, "United States"),
    ("u.s.a.", "Washington", OM_WASHINGTON, "United States"),
    ("Holland", "Amsterdam", OM_AMSTERDAM, "Netherlands"),
    ("The Netherlands", "Amsterdam", OM_AMSTERDAM, "Netherlands"),
])
async def test_a_country_by_another_of_its_names_is_its_capital_too(words: str, capital: str, row: dict,
                                                                    whole: str) -> None:
    """Open-Meteo knows a town called Usa in Japan before it knows "USA", and no country called
    Holland. The names people use for a country are in Oracle's own short list."""
    asked = clean_place(words)  # (as it is sent: "u.s.a")
    web = cities({asked: [om_row("Usa", 33.5319, 131.3496, country_code="JP", country="Japan", population=59_008)],
                  capital: [row]})
    place = await Geo(fetcher(web)).geocode(words, near=CHICAGO_PLACE, country="US")
    assert (place.name, place.instead_of, geo.whole(place)) == (capital, whole, "country")
    assert names(web) == [asked, capital]


async def test_a_town_of_the_countrys_name_near_the_user_is_that_town() -> None:
    """Holland is a town in Michigan for the people around it, and Lebanon one in Pennsylvania."""
    web = cities({"Holland": [OM_HOLLAND_MI, om_row("Holland", 43.6, -70.9, admin1="Maine", population=3_000)],
                  "Amsterdam": [OM_AMSTERDAM],
                  "Lebanon": [OM_LEBANON, OM_LEBANON_PA, om_row("Lebanon", 36.2, -86.3, admin1="Tennessee",
                                                                population=38_431)],
                  "Beirut": [OM_BEIRUT]})
    near = await Geo(fetcher(web)).geocode("Holland", near=CHICAGO_PLACE)  # (150 km across the lake)
    assert (near.name, near.region, near.instead_of) == ("Holland", "Michigan", "")
    for user in (SEATTLE, None):
        far = await Geo(fetcher(web)).geocode("Holland", near=user)
        assert (far.name, far.instead_of) == ("Amsterdam", "Netherlands")
    town = await Geo(fetcher(web)).geocode("Lebanon", near=HARRISBURG)
    assert (town.name, town.region, town.instead_of) == ("Lebanon", "Pennsylvania", "")
    for user in (SEATTLE, None):
        country = await Geo(fetcher(web)).geocode("Lebanon", near=user)
        assert (country.name, country.instead_of) == ("Beirut", "Lebanon")
    # A village of the name does not stand in for the country, however near it is.
    web = cities({"Lebanon": [OM_LEBANON, {**OM_LEBANON_PA, "population": 4_000}], "Beirut": [OM_BEIRUT]})
    assert (await Geo(fetcher(web)).geocode("Lebanon", near=HARRISBURG)).name == "Beirut"


@pytest.mark.parametrize(("rows", "near", "found"), [
    ([OM_LEBANON_PA], HARRISBURG, True), ([OM_LEBANON, OM_LEBANON_PA], HARRISBURG, True),
    ([OM_LEBANON_PA], SEATTLE, False), ([OM_LEBANON_PA], None, False), ([OM_LEBANON], HARRISBURG, False),
    ([{**OM_LEBANON_PA, "population": 19_999}], HARRISBURG, False),
    ([{**OM_LEBANON_PA, "name": "Lebanon Township"}], HARRISBURG, False),
    ([{**OM_LEBANON_PA, "feature_code": "ADM2"}], HARRISBURG, False),
    ([{**OM_LEBANON_PA, "latitude": "north"}, {"name": 5}], HARRISBURG, False), ([], HARRISBURG, False),
])
def test_which_town_near_the_user_has_the_name(rows: list[dict], near: Place | None, found: bool) -> None:
    assert (geo._town_near(rows, "Lebanon", near) is not None) is found
    # Of two, the larger one.
    larger = {**OM_LEBANON_PA, "population": 50_000, "admin1": "Elsewhere"}
    assert geo._town_near([OM_LEBANON_PA, larger], "lebanon", HARRISBURG) is larger


async def test_a_city_that_is_its_country_needs_no_note() -> None:
    country = om_row("Singapore", 1.3667, 103.8, country_code="SG", country="Singapore", timezone="Asia/Singapore",
                     population=5_638_700, feature_code="PCLI")
    city = om_row("Singapore", 1.2897, 103.8501, country_code="SG", country="Singapore", timezone="Asia/Singapore",
                  population=3_547_809, feature_code="PPLC")
    web = FakeNet().on(geo.OPEN_METEO_GEOCODE, {"results": [country, city]})
    place = await Geo(fetcher(web)).geocode("Singapore")
    assert (place.lat, place.kind, place.instead_of, geo.whole(place)) == (1.2897, "city", "", "")
    assert [r["query"].get("countryCode", "") for r in web.requests] == ["", "SG"]
    # Macau is called Macao as a territory: one city all the same. Luxembourg is larger than its
    # capital, which has its name.
    macao = om_row("Macao", 22.1667, 113.55, country_code="MO", country="Macao", feature_code="PCLS")
    macau = om_row("Macau", 22.2006, 113.5461, country_code="MO", country="Macao", feature_code="PPLC")
    web = cities({"Macao": [macao], "Macau": [macau]})
    for words in ("Macao", "Macau"):  # (the second is one of Oracle's other names for a country)
        place = await Geo(fetcher(web)).geocode(words)
        assert (place.name, place.instead_of) == ("Macau", ""), words
    duchy = om_row("Luxembourg", 49.75, 6.1667, country_code="LU", country="Luxembourg", feature_code="PCLI")
    town = om_row("Luxembourg", 49.6117, 6.13, country_code="LU", country="Luxembourg", feature_code="PPLC")
    web = FakeNet().on(geo.OPEN_METEO_GEOCODE, {"results": [duchy, town]})
    place = await Geo(fetcher(web)).geocode("Luxembourg")
    assert (place.lat, place.instead_of) == (49.6117, "")
    assert not geo._CITY_STATES - set(geo._CAPITALS)


async def test_a_territory_is_answered_by_its_capital_under_its_own_name() -> None:
    """What a real PC showed: Open-Meteo's row for Puerto Rico names no country."""
    island = om_row("Puerto Rico", 18.2483, -66.4999, country_code="PR", timezone="America/Puerto_Rico",
                    population=3_184_835, feature_code="PCLD")
    del island["country"]
    capital = om_row("San Juan", 18.4663, -66.1057, country_code="PR", country="Puerto Rico", admin1="San Juan",
                     timezone="America/Puerto_Rico", population=418_140, feature_code="PPLC")
    web = cities({"Puerto Rico": [island, om_row("Puerto Rico", 1.9, -75.15, country_code="CO", country="Colombia",
                                                  population=33_765)],
                  "San Juan": [capital]})
    place = await Geo(fetcher(web)).geocode("Puerto Rico", country="US")
    assert (place.name, place.instead_of, place.label()) == ("San Juan", "Puerto Rico", "San Juan, Puerto Rico")


@pytest.mark.parametrize("answer", [
    {"results": []}, NOBODY_HOME, (500, "Oops"), (429, "Slow down"), offline,
    {"results": [om_row("Tokyo", 35.6895, 139.6917, country_code="US", feature_code="PPLC")]},  # another country's
    {"results": [om_row("Tokyo Heights", 35.7, 139.7, country_code="JP", country="Japan")]},  # not that name
    {"results": [{**OM_TOKYO, "latitude": "north"}]},
])
async def test_a_country_whose_capital_is_not_found_is_itself_and_says_so(answer: object) -> None:
    web = cities({"Japan": [OM_JAPAN]}).on(geo.OPEN_METEO_GEOCODE, answer, name="Tokyo")
    place = await Geo(fetcher(web)).geocode("Japan")
    assert place == Place(name="Japan", lat=35.6854, lon=139.7531, country="Japan", country_code="JP",
                          timezone="Asia/Tokyo", kind="country", source="open-meteo")
    assert geo.whole(place) == "country" and place.label() == "Japan"
    assert Place.from_dict(place.as_dict()) == place
    assert names(web) == ["Japan", "Tokyo"]  # (nobody else is asked: the country was found)


async def test_a_capital_open_meteo_does_not_mark_as_one_is_found_by_its_name() -> None:
    bolivia = om_row("Bolivia", -17.0, -65.0, country_code="BO", country="Bolivia", timezone="America/La_Paz",
                     population=11_353_142, feature_code="PCLI")
    sucre = om_row("Sucre", -19.0333, -65.2627, country_code="BO", country="Bolivia", admin1="Chuquisaca",
                   timezone="America/La_Paz", population=224_838, feature_code="PPLA")
    web = cities({"Bolivia": [bolivia], "Sucre": [om_row("Sucre Alto", -17.5, -66.1, country_code="BO"), sucre]})
    place = await Geo(fetcher(web)).geocode("Bolivia")
    assert (place.name, place.instead_of) == ("Sucre", "Bolivia")


async def test_a_country_without_a_capital_in_the_table_is_answered_at_its_middle() -> None:
    """Where the capital is in dispute, Oracle names none."""
    web = cities({"Israel": [OM_ISRAEL]})
    place = await Geo(fetcher(web)).geocode("Israel")
    assert (place.name, place.kind, place.instead_of, geo.whole(place)) == ("Israel", "country", "", "country")
    assert names(web) == ["Israel"]


async def test_another_name_for_a_country_without_a_capital_in_the_table_is_the_country_too() -> None:
    land = om_row("Palestine", 31.9216, 35.2033, country_code="PS", country="Palestine", timezone="Asia/Hebron",
                  population=4_569_087, feature_code="PCLI")
    web = cities({"Palestine": [land, om_row("Palestine", 31.7621, -95.6308, admin1="Texas", population=18_136)]})
    place = await Geo(fetcher(web)).geocode("Palestine", near=CHICAGO_PLACE)
    assert (place.name, place.kind, place.country_code, geo.whole(place)) == ("Palestine", "country", "PS", "country")
    assert names(web) == ["Palestine"]
    # Another name whose capital Open-Meteo does not find is looked up as the words stand.
    web = cities({"USA": [om_row("Usa", 33.5319, 131.3496, country_code="JP", country="Japan", population=59_008)]})
    place = await Geo(fetcher(web)).geocode("USA", near=CHICAGO_PLACE)
    assert (place.name, place.country_code, place.kind, place.instead_of) == ("Usa", "JP", "city", "")
    assert names(web) == ["USA", "Washington"]


async def test_a_country_that_is_no_more_is_left_as_it_is() -> None:
    union = om_row("Soviet Union", 60.0, 98.0, country_code="RU", country="Russia", timezone="Asia/Krasnoyarsk",
                   feature_code="PCLH")
    web = cities({"Soviet Union": [union]})
    place = await Geo(fetcher(web)).geocode("Soviet Union")
    assert (place.name, place.kind, place.instead_of) == ("Soviet Union", "city", "")
    assert names(web) == ["Soviet Union"]


async def test_a_country_the_map_finds_goes_to_its_capital_as_well() -> None:
    """When Open-Meteo knows no such name, the map's country is still a country."""
    web = cities({"Tokyo": [OM_TOKYO]}).on(geo.NOMINATIM_SEARCH, [MAP_JAPAN])
    place = await Geo(fetcher(web)).geocode("Nippon")
    assert place == replace(TOKYO, instead_of="Japan")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "nominatim.openstreetmap.org",
                           "geocoding-api.open-meteo.com"]
    # With Open-Meteo away, the country itself answers, at the map's middle of it.
    away = FakeNet().on(geo.OPEN_METEO_GEOCODE, (500, "Oops")).on(geo.NOMINATIM_SEARCH, [MAP_JAPAN])
    place = await Geo(fetcher(away)).geocode("Japan")
    assert place == Place(name="Japan", lat=36.5748, lon=139.2394, country="Japan", country_code="JP",
                          kind="country", source="nominatim")
    # Photon's country is one too.
    last = FakeNet().on(geo.OPEN_METEO_GEOCODE, (500, "Oops")).on(geo.NOMINATIM_SEARCH, (500, "Oops"))
    last.on(geo.PHOTON_SEARCH, {"features": [photon_feature("Japan", 36.5748, 139.2394, sort="country",
                                                            countrycode="JP", country="Japan", state=None)]})
    place = await Geo(fetcher(last)).geocode("Japan")
    assert (place.name, place.kind, place.locality, place.detail, place.source) == ("Japan", "country", "", "",
                                                                                   "photon")


@pytest.mark.parametrize(("place", "sort"), [
    (TOKYO, "country"), (replace(TOKYO, instead_of=""), ""), (replace(TOKYO, kind="country", instead_of=""), "country"),
    (Place(name="Jacksonville", lat=30.33, lon=-81.66, country_code="US", instead_of="Florida"), "region"),
    (Place(name="Atlanta", lat=33.75, lon=-84.39, country_code="US", instead_of="Georgia"), "region"),
    (Place(name="Tbilisi", lat=41.69, lon=44.83, country_code="GE", instead_of="Georgia"), "country"),
    (Place(name="London", lat=51.5, lon=-0.12, country_code="GB", instead_of="England"), "region"),
    (Place(name="London", lat=51.5, lon=-0.12, country_code="GB", instead_of="United Kingdom"), "country"),
    (CHICAGO_PLACE, ""),
])
def test_what_a_place_stands_for(place: Place, sort: str) -> None:
    assert geo.whole(place) == sort


@pytest.mark.parametrize(("name", "said"), [
    ("Japan", "Japan"), ("United States", "The United States"), ("United Kingdom", "The United Kingdom"),
    ("Netherlands", "The Netherlands"), ("The Netherlands", "The Netherlands"), ("the Bahamas", "the Bahamas"),
    ("Philippines", "The Philippines"), ("Czech Republic", "The Czech Republic"), ("Czechia", "Czechia"),
    ("United Arab Emirates", "The United Arab Emirates"), ("Marshall Islands", "The Marshall Islands"),
    ("Isle of Man", "The Isle of Man"), ("Northern Territory", "The Northern Territory"),
    ("Northwest Territories", "The Northwest Territories"), ("Florida", "Florida"), ("New South Wales", "New South Wales"),
    ("  Puerto   Rico ", "Puerto Rico"), ("Rhode Island", "Rhode Island"), ("", ""),
])
def test_names_that_take_the_article(name: str, said: str) -> None:
    assert geo.with_article(name) == said


def test_the_table_of_capitals() -> None:
    table = geo._CAPITALS
    assert len(table) == 235 and list(table) == sorted(table)
    for code, capital in table.items():
        assert len(code) == 2 and code.isalpha() and code.isupper(), code
        assert capital == capital.strip() and capital and capital.isascii(), code  # (typed plainly: no accents)
    assert (table["JP"], table["US"], table["GB"], table["AU"], table["CA"], table["PR"]) == (
        "Tokyo", "Washington", "London", "Canberra", "Ottawa", "San Juan")
    # The towns are asked for by the name GeoNames gives them (Open-Meteo answers from its data),
    # and a capital that moved has moved here too: Equatorial Guinea's in January 2026.
    assert (table["MM"], table["MN"], table["KZ"], table["UA"], table["GQ"], table["ID"]) == (
        "Nay Pyi Taw", "Ulan Bator", "Astana", "Kyiv", "Ciudad de la Paz", "Jakarta")
    # The capitals in dispute are named by nobody here, and every other country people call by
    # another name has one.
    assert not {"IL", "PS", "EH", "AQ"} & set(table)
    assert set(geo._COUNTRY_ALIASES.values()) - set(table) == {"PS"}
    assert not (set(geo._STATE_COUNTRIES) | geo.SEVERAL_CLOCKS) - set(table)


async def test_an_address_goes_straight_to_the_map() -> None:
    web = FakeNet().on(geo.NOMINATIM_SEARCH, [WRIGLEY])
    place = await Geo(fetcher(web)).geocode("1060 W Addison St, Chicago")
    assert place == Place(name="Wrigley Field", lat=41.9484, lon=-87.6553, locality="Chicago", region="Illinois",
                          country="United States", country_code="US", kind="poi", postcode="60613",
                          detail="1060 West Addison Street", source="nominatim")
    (request,) = web.requests  # Open-Meteo knows towns, not streets: it is not asked
    assert request["query"] == {"q": "1060 W Addison St, Chicago", "format": "jsonv2", "addressdetails": "1",
                                "limit": "5", "accept-language": "en"}


async def test_where_the_user_is_only_leans_the_map_search() -> None:
    web = FakeNet().on(geo.NOMINATIM_SEARCH, (429, "")).on(geo.PHOTON_SEARCH, {"features": [HOUSE]})
    place = await Geo(fetcher(web)).geocode("1060 W Addison St", near=CHICAGO_PLACE)
    first, second = web.requests
    left, top, right, bottom = (float(n) for n in first["query"]["viewbox"].split(","))
    assert left < CHICAGO[1] < right and bottom < CHICAGO[0] < top
    assert 2.0 < top - bottom < 3.5 and "bounded" not in first["query"]  # a hint of 150 km, not a fence
    assert second["query"] == {"q": "1060 W Addison St", "limit": "5", "lang": "en", "lat": "41.88", "lon": "-87.63"}
    # The map service that refused is skipped; the other one's house is read as an address.
    assert place == Place(name="1060 West Addison Street", lat=41.9484, lon=-87.6553, locality="Chicago",
                          region="Illinois", country="United States", country_code="US", kind="address",
                          postcode="60613", source="photon")


async def test_a_landmark_is_found_on_the_map_when_open_meteo_knows_no_such_town() -> None:
    web = cities()
    web.on(geo.NOMINATIM_SEARCH, [{"lat": "north", "lon": "2.29", "name": "Nothing"}, TOWER])
    place = await Geo(fetcher(web)).geocode("Eiffel Tower")
    assert place == Place(name="Eiffel Tower", lat=48.8583, lon=2.2945, locality="Paris", region="Île-de-France",
                          country="France", country_code="FR", kind="poi", postcode="75007",
                          detail="Avenue Gustave Eiffel", source="nominatim")
    assert names(web) == ["Eiffel Tower", "Eiffel"]  # also tried as "Eiffel" in a region called "Tower"


async def test_rows_of_the_map_are_read_by_what_they_are() -> None:
    town = nominatim_row("Naperville", 41.7508, -88.1535)
    street = nominatim_row("", 41.8900, -87.6300, category="highway", sort="residential",
                           address={"road": "North Example Street", "city": "Chicago", "state": "Illinois",
                                    "country": "United States", "country_code": "us"})
    house = nominatim_row("", 41.8900, -87.6300, category="place", sort="house",
                          address={"house_number": "12", "road": "North Example Street", "town": "Oak Park",
                                   "state": "Illinois", "country": "United States", "country_code": "us"})
    assert geo.nominatim_place(town) == Place(name="Naperville", lat=41.7508, lon=-88.1535, region="Illinois",
                                              country="United States", country_code="US", source="nominatim")
    assert (geo.nominatim_place(street).kind, geo.nominatim_place(street).name) == ("address", "North Example Street")
    read = geo.nominatim_place(house)
    assert (read.name, read.locality, read.kind, read.detail) == ("12 North Example Street", "Oak Park", "address", "")
    for odd in (None, "row", {}, {"lat": "1", "lon": "x"}, {"lat": "0", "lon": "0", "name": "Null Island"},
                {"lat": "41.9", "lon": "-87.6"}):
        assert geo.nominatim_place(odd) is None
    city = geo.photon_place(photon_feature("Chicago", *CHICAGO))
    assert city == Place(name="Chicago", lat=41.8781, lon=-87.6298, region="Illinois", country="United States",
                         country_code="US", source="photon")
    cafe = geo.photon_place(photon_feature("Example Café", 41.89, -87.63, sort="house", city="Chicago",
                                           street="North Example Street", housenumber="12"))
    assert (cafe.kind, cafe.locality, cafe.detail) == ("poi", "Chicago", "12 North Example Street")
    for odd in (None, {}, {"geometry": {"coordinates": [1]}}, {"geometry": {"coordinates": ["a", "b"]}},
                photon_feature("", 41.89, -87.63, sort="house")):
        assert geo.photon_place(odd) is None


async def test_when_everybody_answers_and_nobody_knows_the_place_is_not_found() -> None:
    web = cities()
    web.on(geo.NOMINATIM_SEARCH, []).on(geo.PHOTON_SEARCH, {"features": []})
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(web)).geocode("Qwertyuiop")
    assert caught.value.kind == "notfound"
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(web)).geocode(" , ")
    assert caught.value.kind == "notfound" and len(web.requests) == 3  # no words: nobody is asked


@pytest.mark.parametrize(("open_meteo", "nominatim", "photon", "kind"), [
    (offline, offline, offline, "offline"),  # nobody could be reached
    ((429, ""), offline, offline, "blocked"),  # somebody was there and refused
    (offline, (500, ""), offline, "failed"),
    (offline, offline, {"features": []}, "notfound"),  # one answered: the place is unknown, not the internet
    ((503, ""), [], (429, ""), "notfound"),
])
async def test_what_went_wrong_is_told_by_the_failure_that_says_most(
        open_meteo: object, nominatim: object, photon: object, kind: str) -> None:
    web = FakeNet().on(geo.OPEN_METEO_GEOCODE, open_meteo).on(geo.NOMINATIM_SEARCH, nominatim)
    web.on(geo.PHOTON_SEARCH, photon)
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(web)).geocode("Chicago")
    assert caught.value.kind == kind


async def test_a_geocoder_that_is_down_is_stepped_over() -> None:
    web = FakeNet().on(geo.OPEN_METEO_GEOCODE, (429, "")).on(geo.NOMINATIM_SEARCH, offline)
    web.on(geo.PHOTON_SEARCH, {"features": ["nonsense", photon_feature("Chicago", *CHICAGO)]})
    place = await Geo(fetcher(web)).geocode("Chicago")
    assert (place.name, place.source) == ("Chicago", "photon")


async def test_a_place_is_remembered_for_the_day() -> None:
    web = cities({"Chicago": [OM_CHICAGO]})
    clock = LiveClock()
    places = Geo(fetcher(web, clock))
    await places.geocode("Chicago")
    clock.t += geo.GEOCODE_TTL - 1
    await places.geocode("Chicago")
    assert len(web.requests) == 1
    clock.t += 2
    await places.geocode("Chicago")
    assert len(web.requests) == 2


async def test_answers_in_an_unexpected_shape_are_no_place(caplog: pytest.LogCaptureFixture) -> None:
    for answer in ([], "<html>", {"results": "many"}, {"results": [None, 5, {"name": "", "latitude": 1, "longitude": 1},
                                                                 {"name": "Nowhere", "latitude": "x"}]}):
        web = FakeNet().on(geo.OPEN_METEO_GEOCODE, answer).on(geo.NOMINATIM_SEARCH, {"error": "no"})
        web.on(geo.PHOTON_SEARCH, {"features": {"a": 1}})
        with pytest.raises(LiveError):
            await Geo(fetcher(web)).geocode("Chicago")


# ---------------------------------------------------------------------------
# A point to a place
# ---------------------------------------------------------------------------


async def test_a_point_is_named_and_sent_rounded_to_about_a_kilometre() -> None:
    web = FakeNet().on(geo.NOMINATIM_REVERSE, CITY_AT_POINT)
    place = await Geo(fetcher(web)).geocode("41.8781136, -87.6297982")
    assert place == Place(name="Chicago", lat=41.88, lon=-87.63, region="Illinois", country="United States",
                          country_code="US", kind="coords", source="nominatim")
    (request,) = web.requests
    assert request["query"] == {"lat": "41.88", "lon": "-87.63", "format": "jsonv2", "zoom": "12",
                                "addressdetails": "1", "accept-language": "en"}
    assert "41.8781" not in request["url"]  # the exact point stays on the PC


async def test_a_point_is_named_by_its_town_not_by_its_district() -> None:
    """"Weather for 4th Arrondissement" says less than "Weather for Paris"."""
    district = nominatim_row("Paris 4e Arrondissement", 48.8543, 2.3615, category="boundary", sort="administrative",
                             addresstype="suburb", address={
                                 "suburb": "Paris 4e Arrondissement", "city_district": "Paris", "city": "Paris",
                                 "state": "Île-de-France", "country": "France", "country_code": "fr"})
    place = await Geo(fetcher(FakeNet().on(geo.NOMINATIM_REVERSE, district))).reverse(48.8543, 2.3615)
    assert place == Place(name="Paris", lat=48.85, lon=2.36, region="Île-de-France", country="France",
                          country_code="FR", kind="coords", source="nominatim")
    # Where the address names no town, the row's own name is the best there is.
    lake = nominatim_row("Lake Michigan", 42.5, -87.0, category="natural", sort="water",
                         address={"state": "Michigan", "country": "United States", "country_code": "us"})
    assert (await Geo(fetcher(FakeNet().on(geo.NOMINATIM_REVERSE, lake))).reverse(42.5, -87.0)).name == "Lake Michigan"


async def test_the_next_service_names_a_point_the_first_cannot() -> None:
    web = FakeNet().on(geo.NOMINATIM_REVERSE, {"error": "Unable to geocode"})
    web.on(geo.PHOTON_REVERSE, {"features": [{"properties": {"name": "A bench"}},
                                             {"properties": {"city": "Chicago", "state": "Illinois",
                                                             "country": "United States", "countrycode": "US"}}]})
    place = await Geo(fetcher(web)).reverse(*CHICAGO)
    assert place == Place(name="Chicago", lat=41.88, lon=-87.63, region="Illinois", country="United States",
                          country_code="US", kind="coords", source="photon")
    assert web.requests[1]["query"] == {"lat": "41.88", "lon": "-87.63", "lang": "en"}

    web = FakeNet().on(geo.NOMINATIM_REVERSE, (429, "")).on(geo.PHOTON_REVERSE, offline)
    web.on(geo.BIGDATACLOUD_REVERSE, {"city": "", "locality": "Chicago", "principalSubdivision": "Illinois",
                                      "countryName": "United States of America (the)", "countryCode": "US"})
    place = await Geo(fetcher(web)).reverse(*CHICAGO)
    assert (place.name, place.region, place.country_code, place.source) == ("Chicago", "Illinois", "US",
                                                                            "bigdatacloud")
    assert web.requests[2]["query"] == {"latitude": "41.88", "longitude": "-87.63", "localityLanguage": "en"}


async def test_a_point_nobody_can_name() -> None:
    web = FakeNet().on(geo.NOMINATIM_REVERSE, {"error": "Unable to geocode"}).on(geo.PHOTON_REVERSE, {"features": []})
    web.on(geo.BIGDATACLOUD_REVERSE, {"city": "", "locality": ""})
    places = Geo(fetcher(web))
    with pytest.raises(LiveError) as caught:
        await places.reverse(10.0, -40.0)
    assert caught.value.kind == "notfound"
    # Asked for as a place, the point itself is the answer (the weather there can still be told).
    ocean = await places.geocode("10.0, -40.0")
    assert ocean == Place(name="", lat=10.0, lon=-40.0, kind="coords") and ocean.label() == "10.00, -40.00"

    down = Geo(fetcher(FakeNet().on("https://", offline)))
    with pytest.raises(LiveError) as caught:
        await down.reverse(10.0, -40.0)
    assert caught.value.kind == "offline"
    assert (await down.geocode("10.0, -40.0")).kind == "coords"


# ---------------------------------------------------------------------------
# Where this PC is
# ---------------------------------------------------------------------------

IP_IDS = {"ipwho.is": "ipwho", "get.geojs.io": "geojs", "api.ipapi.is": "ipapi-is", "ifconfig.co": "ifconfig",
          "ipinfo.io": "ipinfo"}


def ip_web(*hosts: str) -> FakeNet:
    """An internet where these services tell where the PC is (all five when none is named)."""
    web = FakeNet()
    for host in hosts or tuple(IP_ANSWERS):
        web.on(IP_ADDRESSES[host], IP_ANSWERS[host])
    return web


@pytest.mark.parametrize("host", list(IP_ANSWERS))
async def test_each_service_that_tells_where_the_pc_is_is_understood(host: str) -> None:
    web = ip_web(host)
    place = await Geo(fetcher(web)).locate_ip()
    assert (place.name, place.region, place.country_code, place.timezone) == ("Chicago", "Illinois", "US",
                                                                              "America/Chicago")
    assert (place.lat, place.lon, place.kind, place.source) == (41.88, -87.63, "ip", IP_IDS[host])
    assert place.label() in ("Chicago, Illinois, United States", "Chicago, Illinois, US")
    assert web.hosts() == list(IP_ANSWERS)[:list(IP_ANSWERS).index(host) + 1]  # asked in turn, up to this one


async def test_the_services_are_sent_nothing_but_the_request_itself() -> None:
    web = ip_web()
    await Geo(fetcher(web)).locate_ip()
    (request,) = web.requests  # the first one answered: the others are not asked
    assert request["url"] == "https://ipwho.is/" and request["method"] == "GET"
    assert request["query"] == {} and request["data"] == {}
    assert set(request["headers"]) == {"User-Agent", "Accept"}
    assert (request["timeout"], request["max_bytes"]) == (8.0, 200_000)


async def test_an_answer_without_a_place_is_passed_over() -> None:
    web = ip_web("ipinfo.io")
    web.on(IP_ADDRESSES["ipwho.is"], {"ip": "203.0.113.7", "success": False, "message": "reserved range"})
    web.on(IP_ADDRESSES["get.geojs.io"], {"ip": "203.0.113.7", "country": "United States", "latitude": "nil",
                                          "longitude": "nil"})
    web.on(IP_ADDRESSES["api.ipapi.is"], ["not", "an", "object"])
    web.on(IP_ADDRESSES["ifconfig.co"], {"ip": "203.0.113.7", "city": "Chicago", "latitude": 0, "longitude": 0})
    place = await Geo(fetcher(web)).locate_ip()
    assert (place.name, place.source) == ("Chicago", "ipinfo") and len(web.requests) == 5


async def test_the_short_answer_of_one_service_is_understood_too() -> None:
    web = FakeNet().on(IP_ADDRESSES["api.ipapi.is"], {"ip": "203.0.113.7", "city": "Chicago", "region": "Illinois",
                                                      "country": "US", "lat": 41.8781, "lon": -87.6298,
                                                      "timezone": "Mars/Olympus"})
    place = await Geo(fetcher(web)).locate_ip()
    assert (place.name, place.country, place.country_code, place.timezone) == ("Chicago", "", "US", "")


async def test_nobody_telling_where_the_pc_is() -> None:
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(FakeNet())).locate_ip()  # (every service: 404)
    assert caught.value.kind == "failed"
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(FakeNet().on("https://", offline))).locate_ip()
    assert caught.value.kind == "offline"
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(FakeNet().on("https://", (429, "")))).locate_ip()
    assert caught.value.kind == "blocked"


# ---------------------------------------------------------------------------
# Time zones
# ---------------------------------------------------------------------------

NO_ZONE = Place(name="Wrigley Field", lat=41.9484, lon=-87.6553, country_code="US", kind="poi")


async def test_a_time_zone_the_geocoder_told_is_not_asked_again() -> None:
    web = FakeNet()
    assert await Geo(fetcher(web)).timezone_of(CHICAGO_PLACE) == "America/Chicago"
    assert web.requests == []


async def test_a_missing_time_zone_is_asked_of_the_weather_service_once_per_area() -> None:
    web = FakeNet().on(geo.OPEN_METEO_FORECAST, {"latitude": 41.95, "longitude": -87.66, "utc_offset_seconds": -21600,
                                                 "timezone": "America/Chicago", "current": {"temperature_2m": 3.1}})
    places = Geo(fetcher(web))
    assert await places.timezone_of(NO_ZONE) == "America/Chicago"
    (request,) = web.requests
    assert request["query"] == {"latitude": "41.95", "longitude": "-87.66", "current": "temperature_2m",
                                "timezone": "auto", "forecast_days": "1"}
    next_door = Place(name="Somewhere", lat=41.93, lon=-87.68)
    assert await places.timezone_of(next_door) == "America/Chicago" and len(web.requests) == 1


async def test_the_us_weather_service_tells_the_time_zone_when_the_first_cannot() -> None:
    web = FakeNet().on(geo.OPEN_METEO_FORECAST, (429, ""))
    web.on("https://api.weather.gov/points/41.95,-87.66", {"properties": {"timeZone": "America/Chicago"}})
    assert await Geo(fetcher(web)).timezone_of(NO_ZONE) == "America/Chicago"
    assert web.requests[1]["headers"]["Accept"] == "application/geo+json"

    abroad = Place(name="Eiffel Tower", lat=48.8583, lon=2.2945, country_code="FR", kind="poi")
    web = FakeNet().on(geo.OPEN_METEO_FORECAST, {"timezone": "Mars/Olympus"})
    assert await Geo(fetcher(web)).timezone_of(abroad) == ""
    assert web.hosts() == ["api.open-meteo.com"]  # the US service is not asked about France

    web = FakeNet().on("https://", offline)
    assert await Geo(fetcher(web)).timezone_of(NO_ZONE) == ""


# ---------------------------------------------------------------------------
# Where the user is
# ---------------------------------------------------------------------------

WALL = 1_800_000_000.0  # 2027-01-15 08:00:00 UTC
FOUND = Place(name="Chicago", lat=41.88, lon=-87.63, region="Illinois", country="United States", country_code="US",
              timezone="America/Chicago", kind="ip", postcode="60601", source="ipwho")


def chicago_offset() -> timedelta | None:
    """What a PC clock set to Chicago's time is ahead of UTC right now."""
    return datetime.now(timezone.utc).astimezone(ZoneInfo("America/Chicago")).utcoffset()


class Home:
    """A ``Locator`` on a made-up internet, with settings a test can change and clocks it moves."""

    def __init__(self, web: Any, *, state: object = None, offset: Any = chicago_offset, country: Any = None,
                 **settings: Any) -> None:
        self.settings: dict[str, Any] = {"liveInfo": True, "location": "auto", "locationPlace": "", **settings}
        self.clock = LiveClock()
        self.wall = WALL
        self.saved: list[dict] = []
        self.changes = 0
        self.locator = Locator(Geo(fetcher(web, self.clock)), settings=lambda: self.settings,
                               load=(lambda: state) if state is not None else None, save=self.saved.append,
                               on_change=self._changed, country=country, wall=lambda: self.wall,
                               local_offset=offset)

    def _changed(self) -> None:
        self.changes += 1

    def later(self, seconds: float) -> None:
        self.wall += seconds
        self.clock.t += seconds


async def test_automatic_finds_the_town_of_the_internet_connection() -> None:
    web = ip_web()
    home = Home(web)
    assert home.locator.current() is None and home.locator.stale()
    assert home.locator.status() == {"mode": "auto", "place": "", "message": geo.MSG_NOT_YET, "ok": False, "at": "",
                                     "looking": False}
    assert web.requests == []  # making a Locator asks nothing

    status = await home.locator.refresh()
    assert status == {"mode": "auto", "place": "Chicago, Illinois, United States", "message": geo.MSG_AUTO,
                      "ok": True, "at": "2027-01-15T08:00:00+00:00", "looking": False}
    assert home.locator.current() == FOUND and not home.locator.stale()
    assert home.saved == [{"mode": "auto", "query": "", "place": FOUND.as_dict(), "at": WALL, "sure": True,
                           "problem": ""}]
    assert home.changes == 1 and len(web.requests) == 1


async def test_what_is_known_is_used_until_it_is_old() -> None:
    web = ip_web()
    home = Home(web)
    await home.locator.refresh()
    home.later(geo.AUTO_FRESH - 1)
    await home.locator.refresh()
    assert len(web.requests) == 1  # still fresh: nobody is asked
    home.later(1)
    assert home.locator.stale()
    await home.locator.refresh()
    assert len(web.requests) == 2 and len(home.saved) == 2
    assert home.changes == 1  # the same town: nothing to tell anybody
    await home.locator.refresh(force=True)  # "look again" in Settings asks whatever the age
    assert len(web.requests) == 2 and len(home.saved) == 3  # (the services' own answer is a quarter of an hour fresh)


async def test_a_look_that_fails_keeps_the_place_that_was_known() -> None:
    web = ip_web()
    home = Home(web)
    await home.locator.refresh()
    home.later(geo.AUTO_FRESH)
    web.on("https://", offline)
    status = await home.locator.refresh()
    assert home.locator.current() == FOUND and (status["ok"], status["message"]) == (True, geo.MSG_AUTO)
    assert not home.locator.stale()  # not tried again at once
    home.later(geo.RETRY_AFTER)
    assert home.locator.stale()
    assert home.changes == 1 and len(home.saved) == 1


@pytest.mark.parametrize(("answer", "message"), [((500, ""), geo.MSG_AUTO_FAILED), (offline, geo.MSG_AUTO_OFFLINE)])
async def test_when_nobody_can_tell_the_message_says_so_and_it_is_tried_again_later(
        answer: object, message: str) -> None:
    web = FakeNet().on("https://", answer)
    home = Home(web)
    status = await home.locator.refresh()
    assert status == {"mode": "auto", "place": "", "message": message, "ok": False, "at": "", "looking": False}
    assert home.locator.current() is None and home.changes == 1
    assert home.saved[-1]["place"] is None and home.saved[-1]["problem"] == message
    asked = len(web.requests)
    await home.locator.refresh()
    assert len(web.requests) == asked and not home.locator.stale()
    home.later(geo.RETRY_AFTER)
    for host in IP_ANSWERS:
        web.on(IP_ADDRESSES[host], IP_ANSWERS[host])
    assert home.locator.stale()
    assert (await home.locator.refresh())["place"] == "Chicago, Illinois, United States"
    assert home.changes == 2


async def test_a_connection_that_points_elsewhere_than_the_pc_clock_is_not_used() -> None:
    """A VPN: the internet address is in Chicago, the PC's clock is nine hours ahead of UTC."""
    home = Home(ip_web(), offset=lambda: timedelta(hours=9))
    status = await home.locator.refresh()
    assert home.locator.current() is None
    assert status == {"mode": "auto", "place": "", "ok": False, "at": "2027-01-15T08:00:00+00:00", "looking": False,
                      "message": geo.MSG_AUTO_UNSURE.format(place="Chicago, Illinois, United States")}
    assert home.saved[-1]["sure"] is False and not home.locator.stale()


async def test_a_clock_that_cannot_be_compared_is_no_objection() -> None:
    def broken() -> timedelta | None:
        raise OSError("no clock")

    for offset in (lambda: None, broken):
        home = Home(ip_web(), offset=offset)
        await home.locator.refresh()
        assert home.locator.current() == FOUND
    web = FakeNet().on(IP_ADDRESSES["get.geojs.io"], {**IP_ANSWERS["get.geojs.io"], "timezone": ""})
    home = Home(web, offset=lambda: timedelta(hours=9))  # (no time zone told: nothing to compare)
    await home.locator.refresh()
    assert home.locator.current() is not None


async def test_a_place_typed_by_hand_is_looked_up_and_kept() -> None:
    web = cities({"Paris": [OM_PARIS, OM_PARIS_TEXAS]})
    home = Home(web, location="manual", locationPlace=" Paris, France ")
    status = await home.locator.refresh()
    assert status == {"mode": "manual", "place": "Paris, Île-de-France, France", "message": geo.MSG_MANUAL,
                      "ok": True, "at": "2027-01-15T08:00:00+00:00", "looking": False}
    place = home.locator.current()
    assert (place.timezone, place.kind) == ("Europe/Paris", "city")
    assert home.saved[-1]["query"] == "Paris, France"
    assert set(web.hosts()) == {"geocoding-api.open-meteo.com"}  # where the PC's connection is, is not asked
    home.later(geo.AUTO_FRESH * 100)
    assert not home.locator.stale()  # a typed place does not get old


async def test_a_typed_postal_code_is_looked_for_in_the_country_the_pc_is_set_to() -> None:
    """A code of digits can be anybody's: 75001 is in Paris and in Texas. The country the
    computer is set to is asked first, as it is for a code in a chat."""
    web = chicago_codes("60640").on(geo.NOMINATIM_SEARCH, [osm_postcode("60640", *UPTOWN)])
    home = Home(web, country=lambda: "US", location="manual", locationPlace="60640")
    status = await home.locator.refresh()
    assert (status["place"], status["message"]) == ("Chicago, Illinois, United States", geo.MSG_MANUAL)
    assert (home.locator.current().lat, home.locator.current().postcode) == (41.9742, "60640")
    assert web.requests[0]["query"]["countryCode"] == "US" and web.requests[1]["query"]["countrycodes"] == "us"

    def broken() -> str:
        raise OSError("no region")

    for country in (None, broken, lambda: "", lambda: "USA", lambda: 5):  # (not known: asked as it is)
        web = chicago_codes("60640")
        await Home(web, country=country, location="manual", locationPlace="60640").locator.refresh()
        assert "countryCode" not in web.requests[0]["query"]


async def test_a_state_typed_as_the_location_says_which_town_stands_for_it() -> None:
    web = cities({"Georgia": [OM_GEORGIA], "Atlanta": [OM_ATLANTA]})
    home = Home(web, country=lambda: "US", location="manual", locationPlace="Georgia")
    status = await home.locator.refresh()
    assert status["place"] == "Atlanta, Georgia, United States" and status["ok"] is True
    assert status["message"] == ("Set by you. Georgia is a whole region, so Oracle uses its largest city. Type a town "
                                 "for another part of it.")
    assert home.locator.status(here=False)["message"] == (
        "Set on the computer running Oracle. Georgia is a whole region, so Oracle uses its largest city.")
    again = Home(web, state=home.saved[-1], country=lambda: "US", location="manual", locationPlace="Georgia")
    assert again.locator.status() == status and again.locator.current().instead_of == "Georgia"
    # (On a computer set to another country, Georgia is the country.)
    abroad = Home(web, country=lambda: "DE", location="manual", locationPlace="Georgia")
    assert (await abroad.locator.refresh())["place"] == "Georgia"


async def test_a_country_typed_as_the_location_says_what_stands_for_it() -> None:
    web = cities({"Japan": [OM_JAPAN], "Tokyo": [OM_TOKYO], "Israel": [OM_ISRAEL], "USA": [],
                  "Washington": [OM_WASHINGTON]})
    home = Home(web, country=lambda: "US", location="manual", locationPlace="Japan")
    status = await home.locator.refresh()
    assert status["place"] == "Tokyo, Japan" and status["ok"] is True
    assert status["message"] == ("Set by you. Japan is a whole country or region, so Oracle uses its capital. Type a "
                                 "town for another part of it.")
    assert home.locator.status(here=False)["message"] == (
        "Set on the computer running Oracle. Japan is a whole country or region, so Oracle uses its capital.")
    again = Home(web, state=home.saved[-1], country=lambda: "US", location="manual", locationPlace="Japan")
    assert again.locator.status() == status and again.locator.current() == TOKYO
    # A name that takes "the" gets it.
    states = Home(web, location="manual", locationPlace="USA")
    assert (await states.locator.refresh())["message"] == (
        "Set by you. The United States is a whole country or region, so Oracle uses its capital. Type a town for "
        "another part of it.")
    # A country Oracle names no capital for is used at its middle, and the sentence says that.
    middle = Home(web, location="manual", locationPlace="Israel")
    status = await middle.locator.refresh()
    assert (status["place"], status["ok"]) == ("Israel", True)
    assert status["message"] == ("Set by you. Israel is a whole country or region, so Oracle uses a point in the "
                                 "middle of it. Type a town for another part of it.")
    assert middle.locator.status(here=False)["message"] == (
        "Set on the computer running Oracle. Israel is a whole country or region, so Oracle uses a point in the "
        "middle of it.")


async def test_a_typed_address_gets_its_time_zone() -> None:
    web = FakeNet().on(geo.NOMINATIM_SEARCH, [WRIGLEY]).on(geo.OPEN_METEO_FORECAST, {"timezone": "America/Chicago"})
    home = Home(web, location="manual", locationPlace="1060 W Addison St, Chicago")
    await home.locator.refresh()
    place = home.locator.current()
    assert (place.name, place.timezone) == ("Wrigley Field", "America/Chicago")
    assert home.locator.status()["place"] == "Wrigley Field, Chicago, Illinois, United States"


async def test_words_nobody_knows_are_said_to_be_unknown() -> None:
    web = cities()
    web.on(geo.NOMINATIM_SEARCH, []).on(geo.PHOTON_SEARCH, {"features": []})
    home = Home(web, location="manual", locationPlace="Qwertyuiop")
    status = await home.locator.refresh()
    assert (status["ok"], status["place"], status["message"]) == (False, "", geo.MSG_MANUAL_UNKNOWN)
    assert home.locator.current() is None


async def test_a_typed_place_that_cannot_be_looked_up_now_says_which() -> None:
    home = Home(FakeNet().on("https://", offline), location="manual", locationPlace="Chicago")
    assert (await home.locator.refresh())["message"] == geo.MSG_AUTO_OFFLINE
    home = Home(FakeNet().on("https://", (500, "")), location="manual", locationPlace="1 Example Street")
    assert (await home.locator.refresh())["message"] == geo.MSG_AUTO_FAILED


async def test_nothing_typed_asks_nothing() -> None:
    web = FakeNet()
    home = Home(web, location="manual", locationPlace="  ")
    assert not home.locator.stale()
    status = await home.locator.refresh(force=True)
    assert status == {"mode": "manual", "place": "", "message": geo.MSG_MANUAL_EMPTY, "ok": False, "at": "",
                      "looking": False}
    assert web.requests == [] and home.saved == []


@pytest.mark.parametrize("settings", [{"liveInfo": False}, {"location": "off"}, {"liveInfo": "yes"}])
async def test_switched_off_there_is_no_location_and_nobody_is_asked(settings: dict) -> None:
    web = ip_web()
    known = {"mode": "auto", "query": "", "place": FOUND.as_dict(), "at": WALL - 60, "sure": True, "problem": ""}
    home = Home(web, state=known, **settings)
    assert home.locator.current() is None and not home.locator.stale()
    home.locator.kick()
    status = await home.locator.refresh(force=True)
    assert await home.locator.settle() is None
    assert status == {"mode": "off", "place": "", "message": geo.MSG_OFF, "ok": False, "at": "", "looking": False}
    assert web.requests == [] and home.saved == [] and home.changes == 0


async def test_another_device_reads_the_same_facts_in_words_that_are_right_there() -> None:
    """A paired phone's Settings page: "this computer" would be the phone there, and it has no
    box to type in. The place, the time and whether it is in use are the same."""
    home = Home(ip_web())
    assert home.locator.status(here=False) == home.locator.status()  # (nothing looked up yet: the same words)
    here = await home.locator.refresh()
    assert home.locator.status(here=False) == {
        **here, "message": "Found from the internet connection of the computer running Oracle. It is approximate."}
    assert home.locator.status() == here  # asking for the other words changes nothing

    home = Home(ip_web(), offset=lambda: timedelta(hours=9))  # a VPN
    here = await home.locator.refresh()
    assert home.locator.status(here=False) == {**here, "message": (
        "The internet connection of the computer running Oracle points to Chicago, Illinois, United States, but "
        "that computer's clock is set to another time zone, so Oracle isn't using it (a VPN does this).")}

    home = Home(cities({"Paris": [OM_PARIS]}), location="manual", locationPlace="Paris")
    assert home.locator.status(here=False)["message"] == geo.MSG_NOT_YET
    here = await home.locator.refresh()
    assert home.locator.status(here=False) == {**here, "message": "Set on the computer running Oracle."}

    home = Home(FakeNet(), location="manual", locationPlace="")
    assert home.locator.status(here=False)["message"] == "No place has been typed yet on the computer running Oracle."

    web = cities()
    web.on(geo.NOMINATIM_SEARCH, []).on(geo.PHOTON_SEARCH, {"features": []})
    home = Home(web, location="manual", locationPlace="Qwertyuiop")
    await home.locator.refresh()
    assert home.locator.status(here=False)["message"] == (
        "Oracle couldn't find the place typed on the computer running Oracle.")

    for answer, said in (((500, ""), "Oracle couldn't find out where the computer running Oracle is."),
                         (offline, "Oracle couldn't look: the computer running Oracle doesn't seem to be connected "
                                   "to the internet.")):
        home = Home(FakeNet().on("https://", answer))
        await home.locator.refresh()
        assert home.locator.status(here=False)["message"] == said
        assert home.saved[-1]["problem"] == home.locator.status()["message"]  # (kept in the computer's own words)

    home = Home(ip_web(), location="off")
    assert home.locator.status(here=False) == home.locator.status()


def test_no_sentence_for_another_device_speaks_of_this_computer_or_of_typing() -> None:
    here = [geo.MSG_OFF, geo.MSG_NOT_YET, geo.MSG_AUTO, geo.MSG_MANUAL, geo.MSG_MANUAL_EMPTY, geo.MSG_MANUAL_UNKNOWN,
            geo.MSG_AUTO_FAILED, geo.MSG_AUTO_OFFLINE]
    away = [*map(geo.said_away, here), geo.MSG_AUTO_UNSURE_AWAY]
    for sentence in away:
        low = sentence.lower()
        assert "this computer" not in low and "you can type" not in low and "try a" not in low, sentence
        assert not low.startswith("type ") and "set by you" not in low, sentence
        assert sentence.endswith(".") and "  " not in sentence, sentence
    # Every sentence that speaks of this computer, or tells the reader to type, has other words there.
    changed = [s for s in here if geo.said_away(s) != s]
    assert changed == [geo.MSG_AUTO, geo.MSG_MANUAL, geo.MSG_MANUAL_EMPTY, geo.MSG_MANUAL_UNKNOWN,
                       geo.MSG_AUTO_FAILED, geo.MSG_AUTO_OFFLINE]
    assert geo.said_away("Something else.") == "Something else."
    assert "{place}" in geo.MSG_AUTO_UNSURE_AWAY and "{place}" in geo.MSG_AUTO_UNSURE
    # What is added for a state or a country is the same everywhere; the advice to type is left out there.
    for sentence in (geo.MSG_MANUAL_WHOLE, geo.MSG_MANUAL_COUNTRY, geo.MSG_MANUAL_MIDDLE):
        assert sentence.startswith("{whole} is a whole ") and "type" not in sentence.lower(), sentence
    assert geo.MSG_MANUAL_TOWN.startswith("Type ")


async def test_settings_that_cannot_be_read_mean_no_location() -> None:
    def broken() -> dict:
        raise RuntimeError("no settings")

    locator = Locator(Geo(fetcher(ip_web())), settings=broken)
    assert locator.current() is None and locator.status()["mode"] == "off"
    odd = Locator(Geo(fetcher(ip_web())), settings=lambda: {"liveInfo": True, "location": "everywhere"})
    assert odd.status()["mode"] == "auto"  # an unknown choice is the ordinary one


async def test_what_was_found_before_the_restart_is_used_without_asking() -> None:
    web = ip_web()
    known = {"mode": "auto", "query": "", "place": FOUND.as_dict(), "at": WALL - 60, "sure": True, "problem": ""}
    home = Home(web, state=known)
    assert home.locator.current() == FOUND and not home.locator.stale()
    assert home.locator.status()["at"] == "2027-01-15T07:59:00+00:00"
    await home.locator.refresh()
    assert web.requests == []
    home.later(geo.AUTO_FRESH)
    await home.locator.refresh()
    assert len(web.requests) == 1


@pytest.mark.parametrize("state", [
    "nonsense", ["a"], {"mode": "auto"}, {"mode": "auto", "place": {"lat": "x", "lon": 1}, "at": WALL},
    {"mode": "manual", "query": "Paris", "place": FOUND.as_dict(), "at": WALL},  # (found for other settings)
    {"mode": "auto", "place": "Chicago", "at": "yesterday"},
])
async def test_a_saved_state_that_cannot_be_used_is_looked_up_afresh(state: object) -> None:
    web = ip_web()
    home = Home(web, state=state)
    assert home.locator.current() is None and home.locator.stale()
    assert home.locator.status()["message"] in (geo.MSG_NOT_YET,)
    await home.locator.refresh()
    assert home.locator.current() == FOUND


async def test_changing_the_setting_drops_what_was_found_and_looks_at_once() -> None:
    web = ip_web()
    web.on(geo.OPEN_METEO_GEOCODE, {"results": [OM_PARIS]}, name="Paris")
    home = Home(web)
    await home.locator.refresh()
    assert home.locator.current() == FOUND

    home.settings.update(location="manual", locationPlace="Paris")
    assert home.locator.current() is None and home.locator.status()["message"] == geo.MSG_NOT_YET
    assert home.locator.stale()  # a look for the old setting a moment ago is no reason to wait
    await home.locator.refresh()
    assert home.locator.current().name == "Paris"

    home.settings.update(locationPlace="Chicago")
    assert home.locator.current() is None and home.locator.stale()
    web.on(geo.OPEN_METEO_GEOCODE, {"results": [OM_CHICAGO]}, name="Chicago")
    await home.locator.refresh()
    assert home.locator.current().name == "Chicago"

    home.settings.update(location="auto")
    assert home.locator.current() is None and home.locator.stale()
    await home.locator.refresh()
    assert home.locator.current() == FOUND and home.changes == 4


async def test_saving_or_telling_that_fails_does_not_break_the_look() -> None:
    def boom(*_args: object) -> None:
        raise OSError("disk full")

    locator = Locator(Geo(fetcher(ip_web())), settings=lambda: {"liveInfo": True, "location": "auto"}, save=boom,
                      on_change=boom, wall=lambda: WALL, local_offset=chicago_offset)
    assert (await locator.refresh())["ok"] is True
    assert locator.current() == FOUND


async def test_a_reply_starts_the_look_and_does_not_wait_for_it() -> None:
    web = ip_web()
    home = Home(web)
    home.locator.kick()
    assert home.locator.current() is None and home.locator.status()["looking"] is True
    assert web.requests == []  # (the look has not had its turn yet)
    home.locator.kick()  # a second reply: still one look
    assert await home.locator.settle() == FOUND
    assert len(web.requests) == 1 and home.locator.status()["looking"] is False
    home.locator.kick()  # known and fresh: nothing to do
    assert await home.locator.settle() == FOUND and len(web.requests) == 1


async def test_a_tool_waits_a_moment_for_a_look_and_then_does_without() -> None:
    web = ip_web()
    gate = asyncio.Event()

    async def slow(url: str, **how: Any) -> Any:
        await gate.wait()
        return await web(url, **how)

    home = Home(slow)
    assert await home.locator.settle(timeout=0.01) is None  # this reply does without
    assert home.locator.status()["looking"] is True  # the look goes on
    gate.set()
    assert await home.locator.settle() == FOUND


async def test_closing_stops_a_look_that_is_under_way() -> None:
    gate = asyncio.Event()

    async def never(url: str, **how: Any) -> Any:
        await gate.wait()

    home = Home(never)
    home.locator.kick()
    await asyncio.sleep(0)
    await home.locator.close()
    assert home.locator.status()["looking"] is False and home.locator.current() is None
    await home.locator.close()  # twice is fine


def test_a_look_cannot_start_where_nothing_runs() -> None:
    home = Home(ip_web())
    home.locator.kick()  # (no event loop here: the next reply asks again)
    assert home.locator.status()["looking"] is False


async def test_places_never_reach_the_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    web = cities({"Chicago": [OM_CHICAGO]})
    web.on(geo.NOMINATIM_SEARCH, (429, "")).on(geo.PHOTON_SEARCH, offline)
    for host in IP_ANSWERS:
        web.on(IP_ADDRESSES[host], IP_ANSWERS[host])
    places = Geo(fetcher(web))
    await places.geocode("Chicago")
    with pytest.raises(LiveError):
        await places.geocode("1060 W Addison St, Chicago")
    home = Home(web)
    await home.locator.refresh()
    home.settings.update(location="manual", locationPlace="Chicago")
    await home.locator.refresh()
    text = caplog.text
    for secret in ("Chicago", "Addison", "Illinois", "60601", "41.8", "87.6", "203.0.113"):
        assert secret not in text
