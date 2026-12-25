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
    wiki_page,
    wikipedia,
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
    # Nor in another way of writing it. (What has no letters at all is compared as it stands.)
    assert Place(name="Hagåtña", lat=13.47, lon=144.75, region="Hagatna", country="Guam").label() == "Hagåtña, Guam"
    assert Place(name="St. Gallen", lat=47.42, lon=9.37, region="Saint Gallen", country="Switzerland").label() \
        == "St. Gallen, Switzerland"
    assert Place(name="!", lat=1.0, lon=1.0, region="?", country="!").label() == "!, ?"


@pytest.mark.parametrize(("one", "other"), [
    ("St. Petersburg", "Saint Petersburg"), ("St Petersburg", "SAINT PETERSBURG"), ("Sankt Moritz", "St. Moritz"),
    ("Mt. Vernon", "Mount Vernon"), ("Ft. Worth", "Fort Worth"), ("Port St. Lucie", "Port Saint Lucie"),
])
def test_a_word_written_short_or_in_full_is_the_same_name(one: str, other: str) -> None:
    assert geo._norm(one) == geo._norm(other)
    assert geo._plain(one) != geo._plain(other)  # (word for word they differ)


def test_only_whole_words_are_written_short() -> None:
    assert geo._norm("Saintes, Mountain View & Fortaleza") == "saintes mountain view fortaleza"
    assert (geo._norm(None), geo._norm(5), geo._plain(None)) == ("", "", "")


@pytest.mark.parametrize(("typed", "asked"), [
    ("Mt. Vernon", "Mount Vernon"), ("mt vernon", "Mount vernon"), ("MT.VERNON", "Mount VERNON"),
    ("Ft. Worth", "Fort Worth"), ("Ft  Lauderdale", "Fort Lauderdale"), ("ft. worth, TX", "Fort worth, TX"),
    # Not where it is no short word in front of a name.
    ("Mtunzini", "Mtunzini"), ("Mt", "Mt"), ("Billings MT", "Billings MT"), ("MT 59101", "MT 59101"),
    ("Mount Vernon", "Mount Vernon"), ("St. Louis", "St. Louis"), ("Mt.", "Mt."),
])
def test_mount_and_fort_are_written_out(typed: str, asked: str) -> None:
    assert geo._in_full(typed) == asked


async def test_a_town_is_found_by_the_short_way_to_write_it() -> None:
    """Open-Meteo knows no "Mt Vernon" and no "Ft. Worth"."""
    rows = [om_row("Mount Vernon", 38.3173, -88.9031, admin1="Illinois", population=15_087),
            om_row("Mount Vernon", 40.9126, -73.8371, admin1="New York", population=68_628)]
    worth = om_row("Fort Worth", 32.7254, -97.3208, admin1="Texas", population=741_206)
    web = cities({"Mount Vernon": rows, "Fort Worth": [worth]})
    finder = Geo(fetcher(web))
    assert (await finder.geocode("Mt Vernon", near=CHICAGO_PLACE)).region == "Illinois"
    assert (await finder.geocode("Ft. Worth")).region == (await finder.geocode("ft Worth, TX")).region == "Texas"
    assert names(web) == ["Mount Vernon", "Fort Worth", "Fort Worth, TX"]
    # So are the other towns of the name, when no way leads to the first.
    here = Place(name="Here", lat=38.0, lon=-89.0)
    far = Place(name="Mount Vernon", lat=40.9126, lon=-73.8371)
    assert [place.region for place in await finder.namesakes("Mt. Vernon", far, here)] == ["Illinois"]


ST_FLORIDA = om_row("St. Petersburg", 27.7709, -82.6793, admin1="Florida", timezone="America/New_York",
                    population=257_083, id=1)
ST_RUSSIA = om_row("St Petersburg", 59.9386, 30.3141, country_code="RU", country="Russia", admin1="St.-Petersburg",
                   timezone="Europe/Moscow", population=5_351_935, feature_code="PPLA", id=2)


@pytest.mark.parametrize(("typed", "asked", "first"), [
    ("St. Petersburg", ["St. Petersburg", "St Petersburg"], [ST_FLORIDA, ST_RUSSIA]),
    ("St Petersburg", ["St Petersburg", "St. Petersburg"], [ST_RUSSIA, ST_FLORIDA]),
    ("Saint Petersburg", ["Saint Petersburg", "St. Petersburg"], [ST_RUSSIA, ST_FLORIDA]),
])
async def test_a_saint_is_asked_for_both_ways(typed: str, asked: list[str], first: list[dict]) -> None:
    """Open-Meteo finds the one in Florida only by "St. Petersburg" and the one in Russia only
    without the dot. What was typed comes first, and a town that both find is in the list once."""
    known = {"St. Petersburg": [ST_FLORIDA], "St Petersburg": [ST_RUSSIA], "Saint Petersburg": [ST_RUSSIA]}
    web = cities(known)
    assert await Geo(fetcher(web))._rows_named(typed) == first and names(web) == asked
    web = cities({name: [ST_RUSSIA, ST_FLORIDA] for name in known})
    assert await Geo(fetcher(web))._rows_named(typed) == [ST_RUSSIA, ST_FLORIDA]
    # The second way cannot be asked: the first answer has to do. Without the first there is none.
    for silence in (offline, (500, "Oops"), (429, "")):
        web = cities(known).on(geo.OPEN_METEO_GEOCODE, silence, name=asked[1])
        assert await Geo(fetcher(web))._rows_named(typed) == first[:1]
        web = cities(known).on(geo.OPEN_METEO_GEOCODE, silence, name=asked[0])
        with pytest.raises(LiveError):
            await Geo(fetcher(web))._rows_named(typed)


async def test_a_saint_is_looked_for_both_ways_wherever_a_name_is() -> None:
    web = cities({"St. Petersburg": [ST_FLORIDA], "St Petersburg": [ST_RUSSIA], "Saint Petersburg": [ST_RUSSIA]})
    finder = Geo(fetcher(web))
    # A state behind the name, without a comma.
    assert (await finder.geocode("St Petersburg Florida", near=CHICAGO_PLACE)).region == "Florida"
    # The other towns of the name, when no way leads to the first.
    russia = await finder.geocode("Saint Petersburg, Russia")
    assert [place.region for place in await finder.namesakes("Saint Petersburg", russia, CHICAGO_PLACE)] == ["Florida"]


async def test_other_names_are_asked_for_once() -> None:
    for name in ("Stanford", "Saintes", "St", "Port St. Lucie", "St. 5"):
        web = cities({name: [om_row(name, 40.0, -90.0)]})
        assert len(await Geo(fetcher(web))._rows_named(name)) == 1 and names(web) == [name]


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
    (";Paris;", "Paris"), ("Paris \ud83d", "Paris"),  # (half an emoji)
    # Quotation marks around the words are not part of the name; an apostrophe that belongs to it is.
    ('"Central Park, New York"', "Central Park, New York"), ("“Big Ben, London”.", "Big Ben, London"),
    ("'Yosemite'", "Yosemite"), ("‘60601’", "60601"), ("`Paris`", "Paris"), ("«Paris»", "Paris"),
    ('"Paris', "Paris"), ('" Paris, "', "Paris"), ('""', ""), ("'s-Hertogenbosch", "'s-Hertogenbosch"),
    ("O'Hare", "O'Hare"), ("Hawai'i", "Hawai'i"), ("'", "'"), ("Rock 'n' Roll Hall of Fame", "Rock 'n' Roll Hall of Fame"),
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
    assert request["query"] == {"name": "Chicago", "count": "30", "language": "en", "format": "json"}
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
                        ("London, Great Britain", "GB"), ("London, Canada", "CA"), ("London, ON Canada", "CA"),
                        ("London Ontario Canada", "CA"), ("London, England, UK", "GB"), ("London England UK", "GB")):
        place = await Geo(fetcher(cities({"London": [london, ontario]}))).geocode(words)
        assert place.country_code == code, words


async def test_a_postal_code_between_the_state_and_the_country() -> None:
    texas = om_row("Austin", 30.2672, -97.7431, admin1="Texas", population=961_855, postcodes=("78701", "78719"))
    for words in ("Austin, TX 78719", "Austin, TX 78719 USA", "Austin, TX 78719, USA"):
        web = cities({"Austin": [texas]})
        assert (await Geo(fetcher(web)).geocode(words)).region == "Texas"
        assert names(web) == [words, "Austin"] and set(web.hosts()) == {"geocoding-api.open-meteo.com"}


@pytest.mark.parametrize("words", ["Paris, Japan", "Paris, TX Japan", "Paris, Japan USA", "Paris, North Texas"])
async def test_words_that_fit_no_row_are_not_bent_to_fit(words: str) -> None:
    """"Paris, Japan" is not Paris, France: the words go on to the next geocoder instead."""
    web = cities({"Paris": [OM_PARIS, OM_PARIS_TEXAS]})
    web.on(geo.NOMINATIM_SEARCH, []).on(geo.PHOTON_SEARCH, {"features": []})
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(web)).geocode(words)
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
    """The map answers "Garfield Conservatory" with a bus stop called Garfield first and the
    conservatory second. The row whose own name has all the words is the one that was asked for."""
    stop = nominatim_row("Garfield", 41.8866, -87.7172, category="highway", sort="bus_stop", importance=0.31,
                         address={"city": "Chicago", "state": "Illinois", "country_code": "us"})
    glass = nominatim_row("Garfield Park Conservatory", 41.8864, -87.7171, category="leisure", sort="garden",
                          importance=0.45, address={"city": "Chicago", "state": "Illinois", "country_code": "us"})
    lesser = nominatim_row("Garfield Conservatory Office", 41.8850, -87.7165, category="office", sort="association",
                           importance=0.2, address={"city": "Chicago", "state": "Illinois", "country_code": "us"})
    web = cities().on(geo.NOMINATIM_SEARCH, [stop, lesser, glass])
    place = await Geo(fetcher(web)).geocode("Garfield Conservatory")
    assert (place.name, place.lat) == ("Garfield Park Conservatory", 41.8864)
    # The first row stays first when it has the words itself, and when no row has them all.
    assert geo._named_first([glass, stop], "Garfield Conservatory, Chicago") == [glass, stop]
    assert geo._named_first([stop, lesser], "Garfield Library") == [stop, lesser]
    assert geo._named_first([], "Garfield") == [] and geo._named_first([stop], " , ") == [stop]


# -- what a name by itself means -------------------------------------------------
#
# The figures in these rows are what the real services said on a real PC in December 2026: how
# many people Open-Meteo counts in a place, how well known OpenStreetMap says a thing is (its
# "importance"), and what Wikipedia says an article is about. The answers are made up around them.

HAMLET = om_row("Central Park", 46.9734, -123.6924, admin1="Washington", timezone="America/Los_Angeles",
                population=2_685)
PARK = nominatim_row("Central Park", 40.7827, -73.9654, category="leisure", sort="park", importance=0.612, address={
    "leisure": "Central Park", "suburb": "Manhattan", "city": "New York", "state": "New York",
    "country": "United States", "country_code": "us"})
PARK_ZOO = nominatim_row("Central Park Zoo", 40.7678, -73.9718, category="tourism", sort="zoo", importance=0.47,
                         address={"city": "New York", "state": "New York", "country_code": "us"})
LOCAL_PARK = nominatim_row("Central Park", 41.9990, -87.7190, category="leisure", sort="park", importance=0.08,
                           address={"village": "Lincolnwood", "state": "Illinois", "country_code": "us"})
PARK_ARTICLE = wiki_page("Central Park", 40.7822, -73.9653, about="Public park in Manhattan, New York", country="US")
MANHATTAN = nominatim_row("Manhattan", 40.7896, -73.9599, category="boundary", sort="administrative",
                          addresstype="suburb", address={"suburb": "Manhattan", "city": "New York",
                                                         "state": "New York", "country": "United States",
                                                         "country_code": "us"})
NEW_YORK_PARK = Place(name="Central Park", lat=40.7822, lon=-73.9653, locality="New York", region="New York",
                      country="United States", country_code="US", kind="poi", source="wikipedia")
LOUVRES = om_row("Louvres", 49.0446, 2.5048, country_code="FR", country="France", admin1="Île-de-France",
                 timezone="Europe/Paris", population=9_323)
MUSEUM = nominatim_row("Louvre Museum", 48.8611, 2.3364, category="tourism", sort="museum", importance=0.701, address={
    "tourism": "Louvre Museum", "road": "Rue de Rivoli", "city": "Paris", "state": "Île-de-France",
    "country": "France", "country_code": "fr"})
TENNESSEE = om_row("White House", 36.4703, -86.6514, admin1="Tennessee", population=11_226)
MANSION_ROW = om_row("White House", 38.8974, -77.0365, admin1="District of Columbia", timezone="America/New_York",
                     feature_code="PRK")
MANSION_ARTICLE = wiki_page("White House", 38.8978, -77.0364, about="Residence and workplace of the US president",
                            country="US")
MANSION = nominatim_row("White House", 38.8977, -77.0365, category="office", sort="government", importance=0.696,
                        namedetails={"name": "White House", "short_name": "WH", "alt_name": "Executive Residence"},
                        address={"office": "White House", "road": "Pennsylvania Avenue Northwest",
                                 "city": "Washington", "state": "District of Columbia", "country": "United States",
                                 "country_code": "us"})
TENNESSEE_ON_THE_MAP = nominatim_row("White House", 36.4680, -86.6540, category="boundary", sort="administrative",
                                     addresstype="city", importance=0.40, address={
                                         "city": "White House", "state": "Tennessee", "country": "United States",
                                         "country_code": "us"})
SEVERAL_THINGS = wikipedia(wiki_page("Hyde Park", several=True), wiki_page("Grant Park", several=True),
                           wiki_page("Union Station", several=True))
LONDON_PLACE = Place(name="London", lat=51.5074, lon=-0.1278, region="England", country="United Kingdom",
                     country_code="GB", timezone="Europe/London", source="open-meteo")


def maps_asked(web: FakeNet) -> list[tuple[str, bool]]:
    """What OpenStreetMap's search was asked for, in order: (the words, with a hint of where the
    user is)."""
    return [(r["query"]["q"], "viewbox" in r["query"]) for r in web.to("nominatim.openstreetmap.org")
            if r["path"] == "/search" and "q" in r["query"]]


def articles_asked(web: FakeNet) -> list[str]:
    """The titles Wikipedia was asked about, a request each."""
    return [r["query"]["titles"] for r in web.to("en.wikipedia.org")]


async def test_a_famous_sight_outshines_a_small_town_of_its_name_far_away() -> None:
    """What a real PC showed: "Central Park" was a hamlet of 2,700 people in Washington State.
    Open-Meteo knows towns. Wikipedia knows what a name stands for, and where that is."""
    web = cities({"Central Park": [HAMLET, {**HAMLET, "admin1": "Georgia", "population": 0}]})
    web.on(geo.WIKIPEDIA_API, wikipedia(PARK_ARTICLE)).on(geo.NOMINATIM_REVERSE, MANHATTAN)
    place = await Geo(fetcher(web)).geocode("Central Park", near=CHICAGO_PLACE)
    assert place == NEW_YORK_PARK
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org", "nominatim.openstreetmap.org"]
    # Wikipedia is told the name and nothing else: not where the user is.
    assert web.requests[1]["query"] == {
        "action": "query", "format": "json", "formatversion": "2", "redirects": "1", "titles": "Central Park",
        "prop": "coordinates|pageprops|description", "ppprop": "disambiguation", "coprimary": "primary",
        "coprop": "type|dim|country|region|globe"}
    # The map is only asked what town is at the park's own point.
    assert web.requests[2]["path"] == "/reverse" and web.requests[2]["query"]["lat"] == "40.78"


@pytest.mark.parametrize(("words", "asked"), [
    ("central park", "central park|Central Park"), ("CENTRAL PARK", "CENTRAL PARK|Central Park"),
    ("Central park", "Central park|Central Park"),
])
async def test_wikipedia_is_asked_for_the_words_as_typed_and_as_a_title_is_written(words: str, asked: str) -> None:
    web = cities({words: [HAMLET]}).on(geo.NOMINATIM_REVERSE, MANHATTAN)
    web.on(geo.WIKIPEDIA_API, wikipedia(PARK_ARTICLE, leads={"Central park": "Central Park"}))
    assert await Geo(fetcher(web)).geocode(words) == NEW_YORK_PARK
    assert articles_asked(web) == [asked]


@pytest.mark.parametrize(("words", "the", "titles"), [
    ("Central Park", False, ["Central Park"]),
    ("great wall of china", False, ["great wall of china", "Great Wall of China"]),
    ("Isle Of Wight", False, ["Isle Of Wight", "Isle of Wight"]),
    ("nyc", False, ["nyc", "Nyc", "NYC"]), ("LA", False, ["LA"]), ("East LA", False, ["East LA"]),
    ("arc de triomphe", False, ["arc de triomphe", "Arc de Triomphe"]),
    ("  big   ben ", False, ["big ben", "Big Ben"]),
    ("pentagon", True, ["pentagon", "Pentagon", "The Pentagon"]),
    ("Navy Pier", True, ["Navy Pier", "The Navy Pier"]),
    ("the hamptons", True, ["the hamptons", "The Hamptons"]),
    ("Statue of Liberty", True, ["Statue of Liberty"]),  # ("The" only before a name of one or two words)
    ("Central Park|Paris", False, []), ("[[Paris]]", False, []), ("x" * 201, False, []), ("", False, []),
])
def test_the_ways_a_name_is_written_as_a_title(words: str, the: bool, titles: list[str]) -> None:
    assert geo._titles(words, the=the) == titles


FALLS = om_row("Niagara Falls", 43.1001, -79.0663, country_code="CA", country="Canada", admin1="Ontario",
               timezone="America/Toronto", population=99_818)
BIG_SUR = om_row("Big Sur", 36.2704, -121.8075, admin1="California", timezone="America/Los_Angeles", population=1_000)
ISLAND = om_row("Long Island", 40.8168, -73.0662, admin1="New York", timezone="America/New_York", feature_code="ISL")


@pytest.mark.parametrize(("row", "article"), [
    (FALLS, wiki_page("Niagara Falls", 43.0799, -79.0747, about="Waterfalls between the United States and Canada")),
    (BIG_SUR, wiki_page("Big Sur", 36.2992, -121.8734, about="Coastal region of California, United States", sort="")),
    # (An island 190 km long: Wikipedia's point is 20 km from Open-Meteo's, and it says how large the thing is.)
    (ISLAND, wiki_page("Long Island", 40.8, -73.3, about="Populous island in southeastern New York State", sort="",
                       dim=2_147_483_647)),
])
async def test_the_pick_stands_when_the_article_is_about_that_very_place(row: dict, article: dict) -> None:
    web = cities({row["name"]: [row]}).on(geo.WIKIPEDIA_API, wikipedia(article))
    place = await Geo(fetcher(web)).geocode(row["name"])
    assert (place.name, place.timezone, place.source) == (row["name"], row["timezone"], "open-meteo")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org"]


async def test_a_town_of_some_size_gives_way_when_the_map_agrees_with_wikipedia() -> None:
    """"White House" is a town of 11,000 in Tennessee. Wikipedia says the name stands for a
    house in Washington, and the map says that house is far better known than the town. Open-Meteo
    has a row of its own for the house (tenth in its list), which knows the time zone."""
    web = cities({"White House": [TENNESSEE, MANSION_ROW]}).on(geo.WIKIPEDIA_API, wikipedia(MANSION_ARTICLE))
    web.on(geo.NOMINATIM_SEARCH, [MANSION, TENNESSEE_ON_THE_MAP])
    place = await Geo(fetcher(web)).geocode("White House", near=CHICAGO_PLACE)
    assert (place.name, place.region, place.timezone, place.source) == (
        "White House", "District of Columbia", "America/New_York", "open-meteo")
    # The map is asked without a hint of where the user is (with one, it lists what is around
    # them first, however little known), for ten rows with all the names each thing goes by.
    assert maps_asked(web) == [("White House", False)]
    asked = web.to("nominatim.openstreetmap.org")[0]
    assert (asked["query"]["limit"], asked["query"]["namedetails"], asked["timeout"]) == ("10", "1", 6.0)


@pytest.mark.parametrize("answer", [
    [TENNESSEE_ON_THE_MAP],  # the map knows the town and nothing else of the name
    [{**MANSION, "importance": 0.448}, TENNESSEE_ON_THE_MAP],  # a house of the name that is not famous
    [{**MANSION, "importance": 0.52}, {**TENNESSEE_ON_THE_MAP, "importance": 0.47}],  # not clearly better known
    [{**MANSION, "name": "White House Visitor Center", "namedetails": {}}, TENNESSEE_ON_THE_MAP],  # called that and more
    [{**MANSION, "lat": "north"}], [], {"error": "Unable to geocode"}, (500, "Oops"), (429, "Slow down"), offline,
])
async def test_a_town_of_some_size_stands_unless_the_map_agrees(answer: Any) -> None:
    web = cities({"White House": [TENNESSEE, MANSION_ROW]}).on(geo.WIKIPEDIA_API, wikipedia(MANSION_ARTICLE))
    web.on(geo.NOMINATIM_SEARCH, answer)
    place = await Geo(fetcher(web)).geocode("White House")
    assert (place.region, place.timezone, place.source) == ("Tennessee", "America/Chicago", "open-meteo")
    assert maps_asked(web) == [("White House", False)]


async def test_a_region_the_world_knows_outshines_a_part_of_a_town() -> None:
    """"Tuscany" is a part of Calgary with 19,700 people at Open-Meteo, which has no row for the
    region of Italy. The map's own entry for the region answers: no village is asked for."""
    calgary = om_row("Tuscany", 51.1244, -114.2448, country_code="CA", country="Canada", admin1="Alberta",
                     timezone="America/Edmonton", population=19_700, feature_code="PPLX")
    region = nominatim_row("Tuscany", 43.4587, 11.1389, category="boundary", sort="administrative",
                           addresstype="state", importance=0.764, namedetails={"name": "Toscana", "name:en": "Tuscany"},
                           address={"state": "Tuscany", "country": "Italy", "country_code": "it"})
    web = cities({"Tuscany": [calgary]}).on(geo.NOMINATIM_SEARCH, [region])
    web.on(geo.WIKIPEDIA_API, wikipedia(wiki_page("Tuscany", 43.45, 11.2, about="Region of Italy", sort="",
                                                  country="IT")))
    place = await Geo(fetcher(web)).geocode("Tuscany")
    assert place == Place(name="Tuscany", lat=43.4587, lon=11.1389, region="Tuscany", country="Italy",
                          country_code="IT", kind="area", source="nominatim")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org", "nominatim.openstreetmap.org"]


async def test_when_the_map_and_wikipedia_name_different_things_the_map_is_followed() -> None:
    """(The town gives way because the map knows something far better known. Which thing that
    is, the map says too.)"""
    moscow = {**MANSION, "lat": "55.7550000", "lon": "37.5730000", "address": {
        "city": "Moscow", "country": "Russia", "country_code": "ru"}}
    web = cities({"White House": [TENNESSEE]}).on(geo.WIKIPEDIA_API, wikipedia(MANSION_ARTICLE))
    web.on(geo.NOMINATIM_SEARCH, [moscow, TENNESSEE_ON_THE_MAP])
    place = await Geo(fetcher(web)).geocode("White House")
    assert (place.name, place.locality, place.country_code, place.source) == ("White House", "Moscow", "RU", "nominatim")


async def test_an_article_under_another_name_leads_to_open_meteos_row_for_it() -> None:
    """"Yosemite" is a hamlet in Kentucky at Open-Meteo. Wikipedia leads on to "Yosemite National
    Park", and Open-Meteo has that under its full name."""
    hamlet = om_row("Yosemite", 37.3470, -84.8244, admin1="Kentucky", timezone="America/New_York")
    park = om_row("Yosemite National Park", 37.8483, -119.5571, admin1="California",
                  timezone="America/Los_Angeles", feature_code="PRK")
    namesake = om_row("Yosemite National Park", -33.7, 150.3, country_code="AU", timezone="Australia/Sydney")
    article = wiki_page("Yosemite National Park", 37.85, -119.5167, sort="", dim=100_000, country="US",
                        about="National park in California, United States")
    web = cities({"Yosemite": [hamlet], "Yosemite National Park": [namesake, park]})
    web.on(geo.WIKIPEDIA_API, wikipedia(article, leads={"Yosemite": "Yosemite National Park"}))
    place = await Geo(fetcher(web)).geocode("Yosemite")
    assert (place.name, place.region, place.timezone, place.source) == (
        "Yosemite National Park", "California", "America/Los_Angeles", "open-meteo")
    assert names(web) == ["Yosemite", "Yosemite National Park"]
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org", "geocoding-api.open-meteo.com"]
    # When Open-Meteo cannot be asked for that name, the article's own point is the place: a park
    # 100 km across, in no one town.
    web = cities({"Yosemite": [hamlet]}).on(geo.OPEN_METEO_GEOCODE, (500, "Oops"), name="Yosemite National Park")
    web.on(geo.WIKIPEDIA_API, wikipedia(article, leads={"Yosemite": "Yosemite National Park"}))
    web.on(geo.NOMINATIM_REVERSE, nominatim_row("Mariposa County", 37.85, -119.52, sort="county", address={
        "county": "Mariposa County", "state": "California", "country": "United States", "country_code": "us"}))
    place = await Geo(fetcher(web)).geocode("Yosemite")
    assert (place.label(), place.kind, place.source) == (
        "Yosemite National Park, California, United States", "area", "wikipedia")


async def test_an_article_without_a_point_can_still_say_which_row_is_meant() -> None:
    """"Kilimanjaro" is a hamlet in Mexico at Open-Meteo, and "Mount Kilimanjaro" the row before
    it. Wikipedia's article has no point, but it is called Mount Kilimanjaro."""
    mountain = om_row("Mount Kilimanjaro", -3.0758, 37.3533, country_code="TZ", country="Tanzania",
                      admin1="Kilimanjaro", timezone="Africa/Dar_es_Salaam", feature_code="MT")
    hamlet = om_row("Kilimanjaro", 22.9561, -97.8975, country_code="MX", country="Mexico", admin1="Tamaulipas",
                    timezone="America/Monterrey")
    web = cities({"Kilimanjaro": [mountain, hamlet]})
    web.on(geo.WIKIPEDIA_API, wikipedia(wiki_page("Mount Kilimanjaro", about="Mountain in Tanzania, highest in Africa"),
                                        leads={"Kilimanjaro": "Mount Kilimanjaro"}))
    place = await Geo(fetcher(web)).geocode("Kilimanjaro")
    assert (place.name, place.country_code, place.timezone) == ("Mount Kilimanjaro", "TZ", "Africa/Dar_es_Salaam")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org"]


async def test_an_article_without_a_point_under_a_name_open_meteo_has_no_row_for_leaves_it_to_the_map() -> None:
    """"Disney World" is an amusement park in Florida at Open-Meteo (no town, so in doubt).
    Wikipedia leads on to "Walt Disney World", an article without a point. The map has the resort
    under that name (0.577), a kilometre from Open-Meteo's point: the pick is the thing itself."""
    park = om_row("Disney World", 28.3722, -81.5494, admin1="Florida", timezone="America/New_York",
                  feature_code="AMUS")
    resort = nominatim_row("Walt Disney World", 28.3824, -81.5617, category="leisure", sort="resort",
                           importance=0.577, namedetails={"name": "Walt Disney World", "alt_name": "Disney World"},
                           address={"county": "Orange County", "state": "Florida", "country": "United States",
                                    "country_code": "us"})
    web = cities({"Disney World": [park]}).on(geo.NOMINATIM_SEARCH, [resort])
    web.on(geo.WIKIPEDIA_API, wikipedia(wiki_page("Walt Disney World", about="Entertainment resort in Florida"),
                                        leads={"Disney World": "Walt Disney World"}))
    place = await Geo(fetcher(web)).geocode("Disney World", near=CHICAGO_PLACE)
    assert (place.name, place.region, place.timezone, place.source) == (
        "Disney World", "Florida", "America/New_York", "open-meteo")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org", "nominatim.openstreetmap.org"]
    assert maps_asked(web) == [("Disney World", False)]


async def test_a_thing_without_a_row_at_open_meteo_is_put_where_the_article_says() -> None:
    """An island, a desert and a valley: each is an area with no one town, named as far as its
    size allows (an island in its state, a desert in no country at all)."""
    islet = om_row("Ahuiroto", 3.8683, 154.9533, country_code="FM", country="Micronesia", timezone="Pacific/Pohnpei")
    honolulu = nominatim_row("Wahiawā", 21.5028, -158.0236, sort="town", address={
        "town": "Wahiawā", "county": "Honolulu County", "state": "Hawaii", "country": "United States",
        "country_code": "us"})
    web = cities({"Oahu": [islet]}).on(geo.NOMINATIM_REVERSE, honolulu)
    web.on(geo.WIKIPEDIA_API, wikipedia(wiki_page("Oʻahu", 21.5, -158.0, about="Third largest island in Hawaii",
                                                  sort="isle", dim=50_000, country="US"), leads={"Oahu": "Oʻahu"}))
    assert await Geo(fetcher(web)).geocode("Oahu") == Place(
        name="Oʻahu", lat=21.5, lon=-158.0, region="Hawaii", country="United States", country_code="US", kind="area",
        source="wikipedia")
    assert names(web) == ["Oahu"]  # (the article's name is the same word with an ʻokina: not asked twice)
    # A desert 3,000 km across lies in no one country.
    saharanpur = om_row("Sahāranpur", 29.9679, 77.5452, country_code="IN", country="India", population=484_873)
    village = om_row("Sahāra", 26.3, 74.9, country_code="IN", country="India", admin1="Rajasthan")
    oasis = nominatim_row("Bilma", 23.0, 13.0, sort="town", address={
        "town": "Bilma", "state": "Agadez Region", "country": "Niger", "country_code": "ne"})
    web = cities({"Sahara": [saharanpur, village]}).on(geo.NOMINATIM_REVERSE, oasis)
    web.on(geo.WIKIPEDIA_API, wikipedia(wiki_page("Sahara", 23.0, 13.0, about="Desert on the African continent",
                                                  dim=3_000_000)))
    place = await Geo(fetcher(web)).geocode("Sahara")
    assert place == Place(name="Sahara", lat=23.0, lon=13.0, kind="area", source="wikipedia")
    assert place.label() == "Sahara"
    # When nobody can say what is at the point, the article's own country code is all there is.
    web = cities({"Oahu": [islet]}).on(geo.WIKIPEDIA_API, wikipedia(
        wiki_page("Oʻahu", 21.5, -158.0, sort="isle", dim=50_000, country="US"), leads={"Oahu": "Oʻahu"}))
    place = await Geo(fetcher(web)).geocode("Oahu")
    assert (place.label(), place.kind, place.source) == ("Oʻahu, US", "area", "wikipedia")


@pytest.mark.parametrize(("sort", "dim", "kind", "label"), [
    ("city", 10_000, "city", "The Hamptons, New York, United States"),  # as Wikipedia has it: towns are in no town
    ("adm2nd", 1_000, "area", "The Hamptons, New York, United States"),  # nor is a county or a district
    ("landmark", 1_000, "poi", "The Hamptons, Southampton, New York, United States"),  # a sight is
    ("landmark", 40_000, "area", "The Hamptons, New York, United States"),  # unless it is 40 km across
])
async def test_what_the_article_says_a_thing_is_decides_whether_it_is_put_in_a_town(sort: str, dim: int, kind: str,
                                                                                   label: str) -> None:
    """"The Hamptons" is a part of Edmonton with 9,400 people at Open-Meteo, and at Wikipedia a
    group of seaside towns on Long Island."""
    edmonton = om_row("The Hamptons", 53.4880, -113.6757, country_code="CA", country="Canada", admin1="Alberta",
                      timezone="America/Edmonton", population=9_405, feature_code="PPLX")
    southampton = nominatim_row("Southampton", 40.8843, -72.3895, sort="town", address={
        "town": "Southampton", "county": "Suffolk County", "state": "New York", "country": "United States",
        "country_code": "us"})
    article = wiki_page("The Hamptons", 40.8849, -72.5011, about="Seaside group of towns, villages and hamlets",
                        sort=sort, dim=dim, country="US")
    web = cities({"The Hamptons": [edmonton]}).on(geo.WIKIPEDIA_API, wikipedia(article))
    web.on(geo.NOMINATIM_REVERSE, southampton)
    place = await Geo(fetcher(web)).geocode("The Hamptons")
    assert (place.kind, place.label(), place.source) == (kind, label, "wikipedia")


CANYON = wiki_page("Grand Canyon", 36.3, -112.75, about="Steep-sided canyon in Arizona, US", dim=30_000, country="US",
                   region="AZ")
ON_THE_RIM = om_row("Grand Canyon", 36.0544, -112.1393, admin1="Arizona", timezone="America/Phoenix", population=1_460)


async def test_a_town_of_its_name_at_a_wide_sight_is_where_people_go() -> None:
    """The point of the Grand Canyon is in the wilderness, 60 km from the village of that name on
    its rim. Whoever asks for the way or the weather there means the village (seen on a real PC:
    the way ended on a dirt road)."""
    caverns = {**ON_THE_RIM, "latitude": 36.1, "population": 1_000}
    web = cities({"Grand Canyon": [caverns, ON_THE_RIM]}).on(geo.WIKIPEDIA_API, wikipedia(CANYON))
    place = await Geo(fetcher(web)).geocode("Grand Canyon", near=CHICAGO_PLACE)
    assert (place.label(), place.kind, place.timezone) == ("Grand Canyon, Arizona, United States", "city", "America/Phoenix")
    assert place.lat == 36.0544  # (the larger one of the two)


@pytest.mark.parametrize(("row", "dim", "kind"), [
    ({**ON_THE_RIM, "population": geo.VILLAGE - 1}, 30_000, "area"),  # a few houses
    ({**ON_THE_RIM, "name": "Grand Canyon Village"}, 30_000, "area"),  # another name
    ({**ON_THE_RIM, "feature_code": "PRK"}, 30_000, "area"),  # no town
    (ON_THE_RIM, 24_000, "area"),  # 61 km away: more than two and a half times as far as it is wide
    ({**ON_THE_RIM, "latitude": 35.4}, 60_000, "area"),  # more than a hundred kilometres away
    ({**ON_THE_RIM, "latitude": 36.3, "longitude": -112.4}, 19_000, "poi"),  # a thing small enough to have one middle
])
async def test_other_towns_are_not_the_sight(row: dict, dim: int, kind: str) -> None:
    spot = {**CANYON, "coordinates": [{**CANYON["coordinates"][0], "dim": str(dim)}]}
    web = cities({"Grand Canyon": [row]}).on(geo.WIKIPEDIA_API, wikipedia(spot))
    web.on(geo.NOMINATIM_REVERSE, nominatim_row("Coconino County", 36.3, -112.75, sort="county", address={
        "county": "Coconino County", "state": "Arizona", "country": "United States", "country_code": "us"}))
    place = await Geo(fetcher(web)).geocode("Grand Canyon", near=CHICAGO_PLACE)
    assert (place.lat, place.lon, place.kind, place.source) == (36.3, -112.75, kind, "wikipedia")


@pytest.mark.parametrize(("region", "country", "label"), [
    ("NY", "US", "Statue of Liberty, New York, United States"),
    ("NJ", "US", "Statue of Liberty, Jersey City, New Jersey, United States"),  # (the two agree: the town stays)
    ("", "US", "Statue of Liberty, Jersey City, New Jersey, United States"),
    ("XX", "US", "Statue of Liberty, Jersey City, New Jersey, United States"),  # (letters of no state)
    ("NY", "FR", "Statue of Liberty, Jersey City, New Jersey, United States"),  # (nor of the United States)
])
async def test_a_sight_is_in_the_state_that_its_article_says(region: str, country: str, label: str) -> None:
    """The Statue of Liberty is New York's. The water around its island is New Jersey's, and so the
    map puts its point in Jersey City (seen on a real PC)."""
    statue = wiki_page("Statue of Liberty", 40.6892, -74.0444, about="Colossal sculpture in New York Harbor", dim=500,
                       country=country, region=region)
    replica = om_row("Statue of Liberty Replica", 41.42, -97.367, admin1="Nebraska", feature_code="PRK")
    harbor = nominatim_row("Jersey City", 40.7178, -74.0431, address={
        "city": "Jersey City", "state": "New Jersey", "country": "United States", "country_code": "us"})
    web = cities({"Statue of Liberty": [replica]}).on(geo.WIKIPEDIA_API, wikipedia(statue))
    web.on(geo.NOMINATIM_REVERSE, harbor)
    assert (await Geo(fetcher(web)).geocode("Statue of Liberty", near=CHICAGO_PLACE)).label() == label


async def test_a_region_of_the_same_name_as_the_state_around_its_point_is_not_put_in_a_village() -> None:
    article = wiki_page("Provence", 43.5, 5.5, about="Historical province in southeastern France", sort="",
                        country="FR")
    hamlet = om_row("Provence", 46.8908, 6.7264, country_code="CH", country="Switzerland", timezone="Europe/Zurich")
    village = nominatim_row("Rognes", 43.66, 5.35, sort="village", address={
        "village": "Rognes", "state": "Provence", "country": "France", "country_code": "fr"})
    web = cities({"Provence": [hamlet]}).on(geo.WIKIPEDIA_API, wikipedia(article)).on(geo.NOMINATIM_REVERSE, village)
    place = await Geo(fetcher(web)).geocode("Provence")
    assert (place.label(), place.kind, place.locality) == ("Provence, France", "area", "")


async def test_a_country_that_open_meteo_has_under_another_name_goes_to_its_capital() -> None:
    """Wikipedia's article says it is a country, and of which code: the capital answers."""
    article = wiki_page("Japan", 36.0, 138.0, about="Island country in East Asia", sort="country", dim=1_000_000,
                        country="JP")
    web = cities({"Tokyo": [OM_TOKYO]}).on(geo.WIKIPEDIA_API, wikipedia(article, leads={"Nippon": "Japan"}))
    place = await Geo(fetcher(web)).geocode("Nippon")
    assert place == replace(TOKYO, instead_of="Japan")
    assert names(web) == ["Nippon", "Japan", "Tokyo"]
    # Open-Meteo's own row for the country, found under the article's name, is the country too.
    web = cities({"Tokyo": [OM_TOKYO], "Japan": [OM_JAPAN]})
    web.on(geo.WIKIPEDIA_API, wikipedia(article, leads={"Nippon": "Japan"}))
    assert await Geo(fetcher(web)).geocode("Nippon") == replace(TOKYO, instead_of="Japan")
    # An article that does not say what it is: the map's name for the country at its point does.
    plain = wiki_page("Japan", 36.0, 138.0, about="Island country in East Asia", sort="", dim=1_000_000)
    web = cities({"Tokyo": [OM_TOKYO]}).on(geo.WIKIPEDIA_API, wikipedia(plain, leads={"Nippon": "Japan"}))
    web.on(geo.NOMINATIM_REVERSE, nominatim_row("Nagano", 36.0, 138.0, address={
        "city": "Nagano", "state": "Nagano Prefecture", "country": "Japan", "country_code": "jp"}))
    assert await Geo(fetcher(web)).geocode("Nippon") == replace(TOKYO, instead_of="Japan")


@pytest.mark.parametrize("about", [
    "American multinational retail corporation", "German family-owned discount supermarket chains",
    "American fast food restaurant chain", "Japanese automaker", "Swedish furniture retailer",
    "International non-profit organization", "British bank and financial services company",
    "Iron Age kingdom in the Levant", "Synonym for Jerusalem or Israel", "Fictional city in a comic book series",
])
def test_an_article_about_a_business_or_an_idea_has_no_point_on_the_map(about: str) -> None:
    """(A business has a head office and a kingdom of old a place where it was: neither is what
    a name means to somebody who asks for the weather there.)"""
    page = wiki_page("Example", 41.0, -90.0, about=about)
    assert geo._article_of(page) == geo._Article(title="Example")


@pytest.mark.parametrize("about", [
    "Island chain in the Pacific Ocean", "Chain of lakes in northern Illinois", "Mountain chain in Europe",
    "Public park in Manhattan, New York", "Headquarters of the United States Department of Defense",
    "District on the left bank of the Seine", "Barrier islands off the coast of North Carolina", "",
])
def test_an_article_about_a_place_keeps_its_point(about: str) -> None:
    article = geo._article_of(wiki_page("Example", 41.0, -90.0, about=about, dim=40_000, country="us", region="il"))
    assert article == geo._Article(title="Example", lat=41.0, lon=-90.0, km=40.0, span=40.0, country="US", region="IL",
                                   sort="landmark")


def test_articles_are_read_with_care() -> None:
    """Several things of a name, another world, a point that is none, and answers in no shape
    at all: none of them is a place, and none of them breaks the lookup."""
    read = geo._read_articles
    assert read(wikipedia(wiki_page("Hyde Park", several=True))({"query": {"titles": "Hyde Park"}}), ["Hyde Park"]) \
        == geo._Article(title="Hyde Park", several=True)
    crater = wiki_page("Tycho", -43.3, -11.4, about="Lunar impact crater", globe="moon")
    assert read({"query": {"pages": [crater]}}, ["Tycho"]) == geo._Article(title="Tycho")
    # The first title with a point wins over one that is several things; a missing page is no article.
    answer = wikipedia(wiki_page("Rio", several=True), wiki_page("RIO", 1.0, 2.0))({"query": {"titles": "Rio|RIO|Riio"}})
    assert read(answer, ["Rio", "RIO", "Riio"]).title == "RIO"
    assert read(answer, ["Riio"]) is None and read(answer, ["Rio"]).several
    # The size of a thing: 30 km at least, and at most 1,000 however large it says it is.
    assert geo._article_of(wiki_page("A", 1.0, 2.0, dim=200)).km == 30.0
    assert geo._article_of(wiki_page("A", 1.0, 2.0, dim=2_147_483_647)).km == 1000.0
    for odd in (None, [], "text", {}, {"query": None}, {"query": {"pages": "none"}}, {"query": {"pages": [None, 5]}},
                {"query": {"pages": [{"title": 5}]}}, {"query": {"pages": [{"title": "A", "invalid": True}]}},
                {"query": {"pages": [{"title": "A", "ns": 14, "coordinates": [{"lat": 1, "lon": 2}]}]}},
                {"query": {"normalized": "no", "redirects": [None, {"from": 1}], "pages": []}}):
        assert read(odd, ["A"]) is None
    for spot in (None, "here", [], [None], [{"lat": "north", "lon": 2}], [{"lat": 100, "lon": 2}], [{"lat": 0, "lon": 0}]):
        assert read({"query": {"pages": [{"title": "A", "coordinates": spot}]}}, ["A"]) == geo._Article(title="A")
    assert read({"query": {"pages": [{"title": "A", "coordinates": [{"lat": 1, "lon": 2, "dim": "wide"}]}]}}, ["A"]) \
        == geo._Article(title="A", lat=1.0, lon=2.0)
    assert geo._article_of({"title": " \n"}) is None


async def test_an_article_without_a_point_is_no_place() -> None:
    web = FakeNet()
    assert await Geo(fetcher(web))._article_place(geo._Article(title="Pentagon"), "Pentagon", [], None) is None
    assert await Geo(fetcher(web))._article_place(geo._Article(title="Pentagon"), "Pentagon", [], CHICAGO_PLACE) \
        == CHICAGO_PLACE
    assert web.requests == []


@pytest.mark.parametrize("words", ["Gate #5", "Pier [39]", "Rock <b>", "é" * 110])  # (a title has 200 bytes at most)
async def test_words_that_could_be_no_title_are_not_sent_to_wikipedia(words: str) -> None:
    web = cities().on(geo.NOMINATIM_SEARCH, []).on(geo.PHOTON_SEARCH, {"features": []})
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(web)).geocode(words)
    assert caught.value.kind == "notfound" and "en.wikipedia.org" not in web.hosts()


@pytest.mark.parametrize("answer", [
    (500, "Oops"), (429, "Slow down"), offline, "<html>Sorry</html>", [], {"error": {"code": "ratelimited"}},
    wikipedia(), wikipedia(wiki_page("Central Park", several=True)),
])
async def test_when_wikipedia_cannot_say_the_map_decides_by_itself(answer: Any) -> None:
    """The map, asked without a hint of where the user is, says how well known each thing of the
    name is: New York's park, not the first row and not a park of no renown."""
    web = cities({"Central Park": [HAMLET]}).on(geo.WIKIPEDIA_API, answer)
    web.on(geo.NOMINATIM_SEARCH, [PARK_ZOO, {**PARK, "importance": 0.452, "lat": "56.1090000"}, PARK])
    place = await Geo(fetcher(web)).geocode("Central Park")
    assert (place.name, place.locality, place.region, place.kind, place.source) == (
        "Central Park", "New York", "New York", "poi", "nominatim")
    assert maps_asked(web) == [("Central Park", False)]


@pytest.mark.parametrize("answer", [
    [nominatim_row("Central Park", 46.9741, -123.6902, sort="hamlet", importance=0.62)],  # the hamlet itself
    [{**PARK, "importance": 0.452}],  # a namesake elsewhere that is not famous
    [PARK_ZOO, {**PARK, "name": "Grand Central Park"}],  # famous, but not called that
    [{**PARK, "lat": "not a number"}], [], {"error": "Unable to geocode"}, (500, "Oops"), (429, "Slow down"), offline,
])
async def test_a_small_town_stands_when_nobody_knows_anything_more_famous_of_its_name(answer: Any) -> None:
    web = cities({"Central Park": [HAMLET]}).on(geo.NOMINATIM_SEARCH, answer)
    place = await Geo(fetcher(web)).geocode("Central Park")
    assert (place.region, place.timezone, place.source) == ("Washington", "America/Los_Angeles", "open-meteo")
    assert articles_asked(web) == ["Central Park"] and maps_asked(web) == [("Central Park", False)]


async def test_a_sight_named_with_more_words_counts_when_nothing_is_called_just_that() -> None:
    hamlet = om_row("Yosemite", 37.3470, -84.8244, admin1="Kentucky", timezone="America/New_York")
    suburb = nominatim_row("Yosemite", -33.701, 150.316, sort="neighbourhood", importance=0.314, address={
        "city": "Sydney", "state": "New South Wales", "country": "Australia", "country_code": "au"})
    park = nominatim_row("Yosemite National Park", 37.8651, -119.5383, category="leisure", sort="nature_reserve",
                         importance=0.586, address={"state": "California", "country_code": "us"})
    web = cities({"Yosemite": [hamlet]}).on(geo.NOMINATIM_SEARCH, [suburb, park])
    assert (await Geo(fetcher(web)).geocode("Yosemite")).name == "Yosemite National Park"
    # Not so for a town of some size that is called just that: only a thing of its own name outshines it.
    web = cities({"Yosemite": [{**hamlet, "population": 12_000}]}).on(geo.NOMINATIM_SEARCH, [suburb, park])
    assert (await Geo(fetcher(web)).geocode("Yosemite")).region == "Kentucky"


# -- names with several meanings: what is around the user ----------------------------

HYDE_PARKS = [
    nominatim_row("Hyde Park", 51.5074, -0.1657, category="leisure", sort="park", importance=0.587, address={
        "leisure": "Hyde Park", "city": "City of Westminster", "state": "England", "country": "United Kingdom",
        "country_code": "gb"}),
    nominatim_row("Hyde Park", 41.7943, -87.5907, category="boundary", sort="administrative", addresstype="suburb",
                  importance=0.435, address={"suburb": "Hyde Park", "city": "Chicago", "state": "Illinois",
                                             "country": "United States", "country_code": "us"}),
    nominatim_row("Hyde Park", -33.8731, 151.2113, category="leisure", sort="park", importance=0.428, address={
        "city": "Sydney", "state": "New South Wales", "country": "Australia", "country_code": "au"}),
]
VERMONT = om_row("Hyde Park", 44.5939, -72.6165, admin1="Vermont", timezone="America/New_York", population=492,
                 feature_code="PPLA2")


def hinted(around: list[dict], far: list[dict]) -> Any:
    """An answer for ``FakeNet.on``: the map's rows with a hint of where the user is, and without."""
    return lambda request: around if "viewbox" in request["query"] else far


async def test_a_name_with_several_meanings_is_the_one_around_the_user() -> None:
    """"Hyde Park" is a county seat of 492 people in Vermont at Open-Meteo, and several things at
    Wikipedia. London's is the best known; a user in Chicago means the part of Chicago."""
    web = cities({"Hyde Park": [VERMONT]}).on(geo.WIKIPEDIA_API, SEVERAL_THINGS)
    web.on(geo.NOMINATIM_SEARCH, hinted(HYDE_PARKS[1:2], HYDE_PARKS))
    place = await Geo(fetcher(web)).geocode("Hyde Park", near=CHICAGO_PLACE)
    assert (place.name, place.region, place.kind, place.source) == ("Hyde Park", "Illinois", "area", "nominatim")
    assert maps_asked(web) == [("Hyde Park", False), ("Hyde Park", True)]
    # Somebody in London gets London's without a second question, and so does somebody nowhere.
    for near in (LONDON_PLACE, None):
        web = cities({"Hyde Park": [VERMONT]}).on(geo.WIKIPEDIA_API, SEVERAL_THINGS)
        web.on(geo.NOMINATIM_SEARCH, hinted([HYDE_PARKS[0]], HYDE_PARKS))
        place = await Geo(fetcher(web)).geocode("Hyde Park", near=near)
        assert (place.name, place.locality, place.country_code) == ("Hyde Park", "City of Westminster", "GB")
        assert maps_asked(web) == [("Hyde Park", False)]
    # When the map cannot say what is around the user, the best known is all there is.
    web = cities({"Hyde Park": [VERMONT]}).on(geo.WIKIPEDIA_API, SEVERAL_THINGS)
    web.on(geo.NOMINATIM_SEARCH, hinted((500, "Oops"), HYDE_PARKS))
    place = await Geo(fetcher(web)).geocode("Hyde Park", near=CHICAGO_PLACE)
    assert (place.locality, place.country_code) == ("City of Westminster", "GB")
    assert maps_asked(web) == [("Hyde Park", False), ("Hyde Park", True)]


async def test_what_is_around_the_user_may_carry_the_name_with_more_words() -> None:
    """"Union Station" for somebody in Chicago: nothing of the name is famous, the map's local
    rows called just that are a post office and a museum, and Chicago Union Station is fifth."""
    ohio = om_row("Union Station", 40.0212, -82.5127, admin1="Ohio", timezone="America/New_York")
    elsewhere = [nominatim_row("Union Station", 43.6453, -79.3806, category="building", sort="train_station",
                               importance=0.475, address={"city": "Toronto", "country_code": "ca"}),
                 nominatim_row("Union Station", 34.0562, -118.2365, category="building", sort="train_station",
                               importance=0.474, address={"city": "Los Angeles", "country_code": "us"})]
    around = [nominatim_row("Union Station", 43.04, -87.931, category="amenity", sort="post_office", importance=0.0001,
                            address={"city": "Milwaukee", "state": "Wisconsin", "country_code": "us"}),
              nominatim_row("Union Station", 41.52, -90.578, category="information", sort="office", importance=0.304,
                            address={"city": "Davenport", "state": "Iowa", "country_code": "us"}),
              nominatim_row("Chicago Union Station", 41.8787, -87.6394, category="building", sort="train_station",
                            importance=0.497, address={"building": "Chicago Union Station", "city": "Chicago",
                                                       "state": "Illinois", "country": "United States",
                                                       "country_code": "us"})]
    web = cities({"Union Station": [ohio]}).on(geo.WIKIPEDIA_API, SEVERAL_THINGS)
    web.on(geo.NOMINATIM_SEARCH, hinted([elsewhere[0], *around], elsewhere))  # (the hint is no fence: Toronto's too)
    place = await Geo(fetcher(web)).geocode("Union Station", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.source) == ("Chicago Union Station", "Chicago", "nominatim")
    # Without a place for the user, Open-Meteo's own row is all there is.
    web = cities({"Union Station": [ohio]}).on(geo.WIKIPEDIA_API, SEVERAL_THINGS)
    web.on(geo.NOMINATIM_SEARCH, hinted(around, elsewhere))
    assert (await Geo(fetcher(web)).geocode("Union Station")).region == "Ohio"


async def test_of_two_things_near_the_user_that_are_as_well_known_the_nearer_one_is_meant() -> None:
    """"Grant Park" from the Chicago Loop: a village of 1,300 people 70 km south (0.461) and the
    park a kilometre away (0.458)."""
    village = om_row("Grant Park", 41.2411, -87.6462, admin1="Illinois", population=1_289)
    rows = [nominatim_row("Grant Park", 41.2450, -87.6430, category="boundary", sort="administrative",
                          addresstype="village", importance=0.461, address={
                              "village": "Grant Park", "state": "Illinois", "country_code": "us"}),
            nominatim_row("Grant Park", 41.8826, -87.6190, category="leisure", sort="park", importance=0.458, address={
                "leisure": "Grant Park", "city": "Chicago", "state": "Illinois", "country": "United States",
                "country_code": "us"})]
    web = cities({"Grant Park": [village]}).on(geo.WIKIPEDIA_API, SEVERAL_THINGS).on(geo.NOMINATIM_SEARCH, rows)
    place = await Geo(fetcher(web)).geocode("Grant Park", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.kind) == ("Grant Park", "Chicago", "poi")
    # The village's own people (it is the best known thing of the name where they are) keep the village.
    home = Place(name="Kankakee", lat=41.12, lon=-87.86, region="Illinois", country_code="US")
    web = cities({"Grant Park": [village]}).on(geo.WIKIPEDIA_API, SEVERAL_THINGS).on(geo.NOMINATIM_SEARCH, rows)
    place = await Geo(fetcher(web)).geocode("Grant Park", near=home)
    assert (place.source, place.timezone) == ("open-meteo", "America/Chicago") and web.hosts() == [
        "geocoding-api.open-meteo.com"]
    # Were there no park, the village would be the thing of the name around Chicago: Open-Meteo's
    # own place for it stands, which knows the time zone.
    web = cities({"Grant Park": [village]}).on(geo.WIKIPEDIA_API, SEVERAL_THINGS).on(geo.NOMINATIM_SEARCH, rows[:1])
    place = await Geo(fetcher(web)).geocode("Grant Park", near=CHICAGO_PLACE)
    assert (place.source, place.timezone, place.lat) == ("open-meteo", "America/Chicago", 41.2411)
    assert maps_asked(web) == [("Grant Park", False), ("Grant Park", True)]


async def test_a_town_in_the_users_own_area_is_meant_whatever_else_has_the_name() -> None:
    """"Harvard" is a town of 9,000 people in Illinois. Somebody 20 km away means it, and nobody
    else is asked. From Chicago, 100 km away, it is the university."""
    campus = wiki_page("Harvard University", 42.3744, -71.1169, sort="edu", country="US",
                       about="Private university in Cambridge, Massachusetts, US")
    cambridge = nominatim_row("Cambridge", 42.3751, -71.1056, address={
        "city": "Cambridge", "state": "Massachusetts", "country": "United States", "country_code": "us"})
    web = cities({"Harvard": [HARVARD]})
    web.on(geo.WIKIPEDIA_API, wikipedia(campus, leads={"Harvard": "Harvard University"}))
    web.on(geo.NOMINATIM_REVERSE, cambridge)
    place = await Geo(fetcher(web)).geocode("Harvard", near=WOODSTOCK)
    assert (place.name, place.region) == ("Harvard", "Illinois") and web.hosts() == ["geocoding-api.open-meteo.com"]
    place = await Geo(fetcher(web)).geocode("Harvard", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.region, place.source) == (
        "Harvard University", "Cambridge", "Massachusetts", "wikipedia")


# -- short names and nicknames ----------------------------------------------------

LOS_ANGELES = om_row("Los Angeles", 34.0522, -118.2437, admin1="California", timezone="America/Los_Angeles",
                     population=3_898_747)
VILLAGE_LA = om_row("La", 11.73, 104.4867, country_code="KH", country="Cambodia", timezone="Asia/Phnom_Penh")


@pytest.mark.parametrize(("words", "village", "asked", "town"), [
    ("LA", VILLAGE_LA, "Los Angeles", LOS_ANGELES),
    ("l.a.", VILLAGE_LA, "Los Angeles", LOS_ANGELES),
    ("Vegas", om_row("Vegas", -11.4167, -75.9044, country_code="PE", country="Peru", population=89), "Las Vegas",
     om_row("Las Vegas", 36.1750, -115.1372, admin1="Nevada", timezone="America/Los_Angeles", population=641_903)),
    ("Rio", om_row("Riobamba", -1.6710, -78.6471, country_code="EC", country="Ecuador", population=264_048),
     "Rio de Janeiro", om_row("Rio de Janeiro", -22.9064, -43.1822, country_code="BR", country="Brazil",
                              admin1="Rio de Janeiro", timezone="America/Sao_Paulo", population=6_747_815)),
])
async def test_a_short_name_or_nickname_of_a_city_is_the_city(words: str, village: dict, asked: str,
                                                              town: dict) -> None:
    """What a real PC showed: "LA" was a village in Cambodia, "Vegas" one in Peru and "Rio"
    Riobamba in Ecuador. One more question to Open-Meteo, for the city with its state or country
    (a namesake elsewhere that it lists first is not the one), and nobody else is asked."""
    namesake = {**town, "admin1": "Elsewhere", "country_code": "CL", "country": "Chile", "population": 125_430}
    web = cities({words: [village], asked: [namesake, town]})
    place = await Geo(fetcher(web)).geocode(words, near=CHICAGO_PLACE)
    assert (place.name, place.region, place.timezone) == (town["name"], town["admin1"], town["timezone"])
    assert names(web) == [words.rstrip("."), asked] and set(web.hosts()) == {"geocoding-api.open-meteo.com"}


async def test_a_nickname_made_of_other_words_is_the_city_too() -> None:
    """Open-Meteo has nothing called "the big apple". It answers "New York City" with the one row
    it calls "New York"."""
    city = om_row("New York", 40.7143, -74.006, admin1="New York", timezone="America/New_York", population=8_804_190)
    for words in ("the big apple", "Big Apple"):
        web = cities({"New York City": [city]})
        place = await Geo(fetcher(web)).geocode(words, near=CHICAGO_PLACE)
        assert (place.name, place.region, place.timezone) == ("New York", "New York", "America/New_York")
        assert names(web) == [words, "New York City"] and set(web.hosts()) == {"geocoding-api.open-meteo.com"}


async def test_dc_is_washington() -> None:
    """Open-Meteo calls the city "Washington D.C." and lists it before the towns called Washington."""
    capital = om_row("Washington D.C.", 38.8951, -77.0364, admin1="District of Columbia",
                     timezone="America/New_York", population=689_545, feature_code="PPLC")
    towns = [om_row("Washington", 40.1740, -80.2462, admin1="Pennsylvania", population=13_497, feature_code="PPLA2"),
             om_row("Washington", 37.1305, -113.5083, admin1="Utah", population=24_299)]
    web = cities({"Washington": [capital, *towns]})
    for words in ("DC", "D.C.", "dc"):
        place = await Geo(fetcher(web)).geocode(words)
        assert (place.name, place.region) == ("Washington D.C.", "District of Columbia")


async def test_a_town_that_really_has_the_short_name_near_the_user_is_meant() -> None:
    """Nola is a town of 34,000 people near Naples."""
    nola = om_row("Nola", 40.9261, 14.5281, country_code="IT", country="Italy", admin1="Campania",
                  timezone="Europe/Rome", population=34_349)
    naples = Place(name="Naples", lat=40.8518, lon=14.2681, country_code="IT")
    web = cities({"Nola": [nola]})
    assert (await Geo(fetcher(web)).geocode("Nola", near=naples)).country_code == "IT"
    assert names(web) == ["Nola"]
    # (Words that say which one are no nickname at all.)
    web = cities({"LA, Cambodia": [VILLAGE_LA], "Los Angeles": [LOS_ANGELES]})
    assert (await Geo(fetcher(web)).geocode("LA, Cambodia")).country_code == "KH"


@pytest.mark.parametrize("answer", [NOBODY_HOME, (500, "Oops"), {"results": [{"name": "Los Angeles"}]}])
async def test_a_nickname_open_meteo_cannot_resolve_is_looked_up_like_any_other_name(answer: Any) -> None:
    """The map knows Los Angeles by its short name too (and Laos by its country code, and
    Louisiana as "La.")."""
    laos = nominatim_row("Laos", 20.0171, 103.3782, category="boundary", sort="administrative", addresstype="country",
                         importance=0.739, address={"country": "Laos", "country_code": "la"})
    city = nominatim_row("Los Angeles", 34.0537, -118.2428, category="boundary", sort="administrative",
                         addresstype="city", importance=0.841, namedetails={
                             "name": "Los Angeles", "short_name": "LA", "loc_name": "the City of Angels"},
                         address={"city": "Los Angeles", "state": "California", "country": "United States",
                                  "country_code": "us"})
    ladakh = nominatim_row("Ladakh", 33.9456, 77.6568, category="boundary", sort="administrative", addresstype="state",
                           importance=0.60, namedetails={"name": "Ladakh", "short_name": "LA"},
                           address={"state": "Ladakh", "country": "India", "country_code": "in"})
    web = cities({"LA": [VILLAGE_LA]}).on(geo.OPEN_METEO_GEOCODE, answer, name="Los Angeles")
    web.on(geo.WIKIPEDIA_API, wikipedia(wiki_page("LA", several=True))).on(geo.NOMINATIM_SEARCH, [laos, city, ladakh])
    place = await Geo(fetcher(web)).geocode("LA")
    assert (place.name, place.region, place.kind, place.source) == ("Los Angeles", "California", "area", "nominatim")


def test_a_code_of_the_map_is_no_name() -> None:
    """"DC" is the reference of Bogotá's capital district (0.707) before it is Washington's (0.566)."""
    bogota = nominatim_row("Bogotá", 4.6534, -74.0836, importance=0.707, namedetails={"name": "Bogotá", "ref": "DC"})
    assert geo._carries(bogota, {"dc"}) == ""
    # Its own name in any language is a name; a short, other, local or old one is an alias.
    mallorca = nominatim_row("Majorca", 39.6, 3.0, namedetails={"name": "Mallorca", "name:en": "Majorca"})
    assert geo._carries(mallorca, {"mallorca"}) == "name" and geo._carries(mallorca, {"majorca"}) == "name"
    rio = nominatim_row("Rio de Janeiro", -22.9, -43.2, namedetails={"loc_name": "Rio", "old_name": "A;B"})
    assert (geo._carries(rio, {"rio"}), geo._carries(rio, {"b"}), geo._carries(rio, {"janeiro"})) == ("alias", "alias", "")
    assert geo._carries(nominatim_row("Yosemite National Park", 37.8, -119.5), {"yosemite"}) == "more"
    assert geo._carries({"name": "Rio", "namedetails": "none"}, {"rio"}) == "name"
    assert geo._carries({"name": 5, "namedetails": {5: "Rio", "alt_name": 5}}, {"rio"}) == ""


def test_the_name_of_a_thing_in_some_other_language_is_told_from_its_own() -> None:
    """Augsburg is "Augusta" in Italian, and Laas, a village in France, "Las" in Occitan."""
    augsburg = nominatim_row("Augsburg", 48.3668, 10.8987, namedetails={
        "name": "Augsburg", "name:it": "Augusta", "name:en": "Augsburg", "old_name": "Augusta Vindelicorum"})
    assert geo._carries(augsburg, {"augusta"}) == "foreign" and geo._carries(augsburg, {"augsburg"}) == "name"
    # What it is called in English is its name for us, and where two languages are spoken, so are both names.
    cologne = nominatim_row("Köln", 50.94, 6.96, namedetails={"name": "Köln", "name:en": "Cologne", "name:it": "Colonia"})
    assert (geo._carries(cologne, {"cologne"}), geo._carries(cologne, {"colonia"})) == ("name", "foreign")
    bolzano = nominatim_row("Bolzano", 46.50, 11.35, namedetails={
        "name": "Bolzano - Bozen", "name:it": "Bolzano", "name:de": "Bozen", "name:la": "Bauzanum"})
    assert [geo._carries(bolzano, {name}) for name in ("bolzano", "bozen", "bauzanum")] == ["name", "name", "foreign"]
    # A short or other name says more than one in another language, and both more than a name with more words.
    both = nominatim_row("Las Example", 42.0, 1.0, namedetails={"name:oc": "Las", "short_name": "Las"})
    assert geo._carries(both, {"las"}) == "alias"
    assert geo._carries({**both, "namedetails": {"name:oc": "Las"}}, {"las"}) == "foreign"
    assert geo._carries({**both, "namedetails": {}}, {"las"}) == "more"


# -- which row of Open-Meteo's leads ---------------------------------------------------

@pytest.mark.parametrize(("rows", "leads"), [
    # A part of a city, an island or a territory with more people than the town listed first.
    ([om_row("Hollywood", 26.0112, -80.1495, admin1="Florida", population=149_728),
      om_row("Hollywood", 34.0983, -118.3267, admin1="California", population=167_664, feature_code="PPLX")], 1),
    ([om_row("Bāli", 22.6490, 88.3411, country_code="IN", population=296_973),
      om_row("Bali", -8.3333, 115.0, country_code="ID", population=4_225_384, feature_code="ISL")], 1),
    ([om_row("Jersey", 33.7165, -83.7991, admin1="Georgia", population=143),
      om_row("Jersey", 49.2167, -2.1167, country_code="JE", population=100_000, feature_code="ISL")], 1),
    ([om_row("Bermuda", 43.0747, 76.9538, country_code="KZ", feature_code="MT"),
      om_row("Bermuda", 32.3202, -64.7742, country_code="BM", population=64_555, feature_code="PCLD")], 1),
    # A town with more people than the one listed first does not: that order is Open-Meteo's own.
    ([om_row("Stanford", 37.5312, -84.6619, admin1="Kentucky", population=3_675, feature_code="PPLA2"),
      om_row("Stanford", 37.4241, -122.1661, admin1="California", population=13_809)], 0),
    # Nor a smaller part of a city, a region, or a country of the same code as the city listed first.
    ([om_row("Hollywood", 26.0112, -80.1495, admin1="Florida", population=149_728),
      om_row("Hollywood", 34.0983, -118.3267, admin1="California", population=90_000, feature_code="PPLX")], 0),
    ([om_row("Example", 1.0, 1.0, population=5_000),
      om_row("Example", 2.0, 2.0, population=900_000, feature_code="ADM1")], 0),
    ([om_row("Hong Kong", 22.2783, 114.1747, country_code="HK", population=7_396_076, feature_code="PPLC"),
      om_row("Hong Kong", 22.25, 114.1667, country_code="HK", population=7_498_900, feature_code="PCLS"),
      om_row("Hong Kong", 22.2594, 114.1919, country_code="HK", population=1_195_529, feature_code="ISL")], 0),
    # And a country listed first stays first (Cuba the island has more people than Cuba the state).
    ([om_row("Cuba", 22.0, -79.5, country_code="CU", population=10_937_203, feature_code="PCLI"),
      om_row("Cuba", 21.9340, -78.7537, country_code="CU", population=11_167_325, feature_code="ISL")], 0),
])
def test_the_row_of_a_name_that_leads(rows: list[dict], leads: int) -> None:
    assert geo._largest_first(rows)[0] is rows[leads]
    assert geo._pick_row(rows, rows[1]["name"], [], None, strict=False) is rows[leads]
    assert sorted(map(id, geo._largest_first(rows))) == sorted(map(id, rows))  # (nothing is lost)


async def test_an_island_listed_after_a_town_of_its_name_is_found_without_asking_anybody_else() -> None:
    town = om_row("Bāli", 22.6490, 88.3411, country_code="IN", country="India", admin1="West Bengal",
                  timezone="Asia/Kolkata", population=296_973)
    island = om_row("Bali", -8.3333, 115.0, country_code="ID", country="Indonesia", admin1="Bali",
                    timezone="Asia/Makassar", population=4_225_384, feature_code="ISL")
    web = cities({"Bali": [town, island]})
    place = await Geo(fetcher(web)).geocode("Bali", near=CHICAGO_PLACE)
    assert (place.country, place.timezone, place.others) == ("Indonesia", "Asia/Makassar", ())
    assert web.hosts() == ["geocoding-api.open-meteo.com"]


async def test_a_territory_listed_after_a_mountain_of_its_name_goes_to_its_capital() -> None:
    mountain = om_row("Bermuda", 43.0747, 76.9538, country_code="KZ", country="Kazakhstan", feature_code="MT")
    land = om_row("Bermuda", 32.3202, -64.7742, country_code="BM", country="Bermuda", timezone="Atlantic/Bermuda",
                  population=64_555, feature_code="PCLD")
    hamilton = om_row("Hamilton", 32.2949, -64.7830, country_code="BM", country="Bermuda",
                      timezone="Atlantic/Bermuda", population=902, feature_code="PPLC")
    web = cities({"Bermuda": [mountain, land], "Hamilton": [hamilton]})
    place = await Geo(fetcher(web)).geocode("Bermuda")
    assert (place.name, place.instead_of, place.timezone) == ("Hamilton", "Bermuda", "Atlantic/Bermuda")
    assert web.hosts() == ["geocoding-api.open-meteo.com"] * 2


def test_a_town_whose_name_only_begins_with_the_letters_does_not_lead() -> None:
    """"Rio" finds Riobamba first and "Sahara" Sahāranpur: one longer word, not the name in
    another language. "Washington" still finds Washington D.C., and "München" Munich."""
    riobamba = om_row("Riobamba", -1.6710, -78.6471, country_code="EC", population=264_048)
    rio = om_row("Rio", 43.4480, -89.2398, admin1="Wisconsin", population=1_044)
    assert geo._pick_row([riobamba, rio], "Rio", [], None, strict=False) is rio
    saharanpur = om_row("Sahāranpur", 29.9679, 77.5452, country_code="IN", population=484_873)
    sahara = om_row("Sahāra", 26.3, 74.9, country_code="IN")
    assert geo._pick_row([saharanpur, sahara], "Sahara", [], None, strict=False) is sahara
    capital = om_row("Washington D.C.", 38.8951, -77.0364, population=689_545, feature_code="PPLC")
    town = om_row("Washington", 40.1740, -80.2462, admin1="Pennsylvania", population=13_497)
    assert geo._pick_row([capital, town], "Washington", [], None, strict=False) is capital
    munich = om_row("Munich", 48.1374, 11.5755, country_code="DE", population=1_260_391)
    village = om_row("München", 48.6, 13.1, country_code="DE", population=120)
    assert geo._pick_row([munich, village], "München", [], None, strict=False) is munich


# -- how far Open-Meteo's pick can be trusted ------------------------------------------

HARVARD = om_row("Harvard", 42.4222, -88.6137, admin1="Illinois", population=9_194)  # 100 km from the Chicago Loop
WOODSTOCK = Place(name="Woodstock", lat=42.3147, lon=-88.4487, region="Illinois", country_code="US")  # 18 km from it


@pytest.mark.parametrize(("row", "words", "near", "standing"), [
    (HAMLET, "Central Park", None, "weak"), (HAMLET, "central  PARK", CHICAGO_PLACE, "weak"),
    ({**HAMLET, "population": 0}, "Central Park", None, "weak"),
    ({**HAMLET, "population": 50_000, "feature_code": "PRK"}, "Central Park", None, "weak"),  # no town at all
    (HARVARD, "Harvard", WOODSTOCK, "sure"),  # in the user's own area
    (HARVARD, "Harvard", CHICAGO_PLACE, "weak"),  # in their part of the country, and small
    ({**HARVARD, "population": 20_000}, "Harvard", CHICAGO_PLACE, "sure"),  # a town of some size near them
    ({**HAMLET, "population": 10_000}, "Central Park", None, "town"),
    ({**HAMLET, "population": 99_999}, "Central Park", None, "town"),
    ({**HAMLET, "population": 100_000}, "Central Park", None, "sure"),
    ({**HAMLET, "population": 902, "feature_code": "PPLC"}, "Central Park", None, "sure"),  # a capital
    ({**HAMLET, "population": 127_764, "feature_code": "PPLX"}, "Central Park", None, "town"),  # a part of a city
    ({**HARVARD, "population": 127_764, "feature_code": "PPLX"}, "Harvard", CHICAGO_PLACE, "sure"),  # (near them)
    (LOUVRES, "Louvre", None, "alike"), (LOUVRES, "Louvre", Place(name="Paris", lat=48.85, lon=2.35), "alike"),
    ({**LOUVRES, "population": 100_000}, "Louvre", None, "sure"),
    (om_row("Navy Pier Park", 41.892, -87.6131), "Navy Pier", CHICAGO_PLACE, "alike"),
    (om_row("Mount Kilimanjaro", -3.07, 37.35), "Kilimanjaro", None, "alike"),  # (has the word, and more)
    (om_row("Las Vegas", 36.175, -115.1372, population=9_000), "Vegas", None, "alike"),
    (om_row("Inndyr", 67.0338, 14.0274, population=649), "Indy", None, "other"),
    (om_row("St. Moritz", 46.4979, 9.8384, population=5_067), "San Murezzan", None, "other"),
    (om_row("St. Moritz", 46.4979, 9.8384, population=5_067), "Sankt Moritz", None, "weak"),  # (written in full)
    (om_row("St. Moritz", 46.4979, 9.8384, population=15_067), "Saint Moritz", None, "town"),
    (om_row("Munich", 48.1374, 11.5755, population=1_260_391), "München", None, "sure"),
    # Three letters: what they stand for has to be asked, unless they are simply the name of a town.
    (om_row("John F. Kennedy International Airport", 40.6398, -73.7787, feature_code="AIRP"), "JFK", None, "code"),
    (om_row("Los Angeles", 34.0522, -118.2437, population=3_820_914), "lax", None, "code"),
    (om_row("Laxou", 48.6836, 6.1490, population=16_323), "Lax", None, "code"),
    (om_row("Ulm", 48.3984, 9.9916, population=120_451), "ULM", None, "sure"),
    (om_row("Ord", 41.6034, -98.9262, population=2_112), "Ord", None, "weak"),
    (om_row("Ord", 41.6034, -98.9262, population=2_112), "ORD", None, "code"),  # (typed like a code)
    (om_row("Ord", 41.6034, -98.9262, population=2_112), "ORD", Place(name="Grand Island", lat=40.92, lon=-98.34),
     "code"),
    (om_row("Ord", 41.6034, -98.9262, population=2_112), "ORD", Place(name="Burwell", lat=41.78, lon=-99.13),
     "sure"),  # (the town next door)
    (om_row("", 1.0, 1.0), "Somewhere", None, "sure"), (HAMLET, " , ", None, "sure"),
])
def test_how_far_open_meteos_pick_is_trusted(row: dict, words: str, near: Place | None, standing: str) -> None:
    assert geo._standing(row, [row], words, near) == standing


def test_a_small_town_that_was_picked_because_it_is_near_is_trusted() -> None:
    """Two places of a name, a town of 30,000 far away and one of 9,000 a hundred kilometres
    from the user: the small one was picked over the other because it is near, and that was
    weighed already."""
    far = om_row("Harvard", 33.0, -84.0, admin1="Georgia", population=30_000)
    assert geo._pick_row([far, HARVARD], "Harvard", [], CHICAGO_PLACE, strict=False) is HARVARD
    assert geo._standing(HARVARD, [far, HARVARD], "Harvard", CHICAGO_PLACE) == "sure"
    assert geo._standing(HARVARD, [{**far, "population": 19_000}, HARVARD], "Harvard", CHICAGO_PLACE) == "weak"


@pytest.mark.parametrize(("words", "rows", "near"), [
    ("Harvard", [HARVARD], WOODSTOCK),  # small, but where the user lives
    ("Central Park", [{**HAMLET, "population": 100_000}], None),  # a big town
    ("Central Park, Washington", [HAMLET], None),  # the words say which one
    ("Central Park WA", [HAMLET], None),
    # (Another town of the name that nobody means by the name alone, and a small one at home.)
    ("Central Park", [{**HAMLET, "population": 100_000}, {**HAMLET, "latitude": 40.0, "population": 39_999}], None),
    ("Paris", [{**OM_PARIS, "feature_code": "PPLC"}, OM_PARIS_TEXAS], CHICAGO_PLACE),
    ("München", [om_row("Munich", 48.1374, 11.5755, country_code="DE", population=1_260_391)], None),
    ("Monaco", [om_row("Monaco", 43.7333, 7.4167, country_code="MC", population=32_965, feature_code="PPLC")], None),
])
async def test_a_pick_that_is_beyond_doubt_asks_nobody_else(words: str, rows: list[dict], near: Place | None) -> None:
    # (Open-Meteo takes no "Town ST": it is asked again for the name alone, and "WA" picks the row.)
    known = {"Central Park": rows} if words == "Central Park WA" else {words: rows}
    web = cities(known).on(geo.NOMINATIM_SEARCH, [PARK])
    web.on(geo.WIKIPEDIA_API, wikipedia(PARK_ARTICLE))
    place = await Geo(fetcher(web)).geocode(words, near=near)
    assert place.source == "open-meteo" and place.name == rows[0]["name"]
    assert set(web.hosts()) == {"geocoding-api.open-meteo.com"}


# -- three letters --------------------------------------------------------------------

LAX_ROWS = [om_row("Los Angeles", 34.0522, -118.2437, admin1="California", timezone="America/Los_Angeles",
                   population=3_820_914, feature_code="PPLA2"),
            om_row("Lax", 46.3883, 8.1167, country_code="CH", country="Switzerland", timezone="Europe/Zurich",
                   population=315),
            om_row("Los Angeles International Airport", 33.9425, -118.4090, admin1="California",
                   timezone="America/Los_Angeles", feature_code="AIRP")]
LAX_ARTICLE = wiki_page("Los Angeles International Airport", 33.9425, -118.4081, sort="airport",
                        about="Airport in Los Angeles, California, U.S.", country="US")
LAX_ON_THE_MAP = nominatim_row(
    "Los Angeles International Airport", 33.9422, -118.4212, category="aeroway", sort="aerodrome", importance=0.553,
    namedetails={"name": "Los Angeles International Airport", "iata": "LAX", "icao": "KLAX"},
    address={"aeroway": "Los Angeles International Airport", "city": "Los Angeles", "state": "California",
             "country": "United States", "country_code": "us"})


@pytest.mark.parametrize(("wiki", "found", "hosts"), [
    # Wikipedia's article is about the airport.
    (wikipedia(LAX_ARTICLE, leads={"LAX": "Los Angeles International Airport"}), (500, "Oops"),
     ["geocoding-api.open-meteo.com", "en.wikipedia.org"]),
    # It has only a list of what the letters stand for, or cannot be asked: the map knows the airport by its code.
    (wikipedia(wiki_page("LAX", several=True), wiki_page("Lax", several=True)), [LAX_ON_THE_MAP],
     ["geocoding-api.open-meteo.com", "en.wikipedia.org", "nominatim.openstreetmap.org"]),
    (offline, [nominatim_row("Lax", 46.3883, 8.1167, importance=0.42), LAX_ON_THE_MAP],
     ["geocoding-api.open-meteo.com", "en.wikipedia.org", "nominatim.openstreetmap.org"]),
    # Nobody else knows or can be asked: the airport is in Open-Meteo's own list, next to the city it put first.
    *((offline, answer, ["geocoding-api.open-meteo.com", "en.wikipedia.org", "nominatim.openstreetmap.org"])
      for answer in ([], [{"name": 5}], {"error": "Unable to geocode"}, (500, "Oops"), offline)),
])
async def test_the_code_of_an_airport_is_the_airport_and_not_its_city(wiki: Any, found: Any, hosts: list[str]) -> None:
    """What a real PC showed: a drive to Santa Monica from "LAX" began in downtown Los Angeles.
    Open-Meteo has the letters among the names of the city, which it lists first."""
    for words in ("LAX", "lax"):
        web = cities({words: LAX_ROWS}).on(geo.WIKIPEDIA_API, wiki).on(geo.NOMINATIM_SEARCH, found)
        place = await Geo(fetcher(web)).geocode(words, near=CHICAGO_PLACE, country="US")
        assert (place.name, place.timezone, place.source) == (
            "Los Angeles International Airport", "America/Los_Angeles", "open-meteo")
        assert web.hosts() == hosts and articles_asked(web) == ["LAX|Lax"]
        assert maps_asked(web) == ([(words, False)] if len(hosts) == 3 else [])


async def test_an_airport_open_meteo_does_not_list_is_the_maps_own() -> None:
    web = cities({"LAX": LAX_ROWS[:2]}).on(geo.NOMINATIM_SEARCH, [LAX_ON_THE_MAP])
    place = await Geo(fetcher(web)).geocode("LAX")
    assert (place.name, place.locality, place.kind, place.source) == (
        "Los Angeles International Airport", "Los Angeles", "airport", "nominatim")
    # Its own list has airports of other cities too ("SLC" begins the long codes of ten in Bolivia):
    # one far from the city it put first is no better answer than the city, nor than the map's.
    elsewhere = om_row("Example Airport", -17.421, -66.177, country_code="BO", feature_code="AIRP")
    web = cities({"LAX": [*LAX_ROWS[:2], elsewhere]}).on(geo.NOMINATIM_SEARCH, [LAX_ON_THE_MAP])
    assert (await Geo(fetcher(web)).geocode("LAX")).source == "nominatim"
    web = cities({"LAX": [*LAX_ROWS[:2], elsewhere]}).on(geo.NOMINATIM_SEARCH, [])
    assert (await Geo(fetcher(web)).geocode("LAX")).name == "Los Angeles"


async def test_three_letters_can_be_a_university_or_a_land() -> None:
    """"MIT" is the code of an airfield in California at Open-Meteo, and its first row for "Goa" is
    Genoa, the port in Italy."""
    airfield = om_row("Example Field", 35.5063, -119.1896, admin1="California", feature_code="AIRP")
    article = wiki_page("Massachusetts Institute of Technology", 42.3598, -71.0921, sort="edu", country="US",
                        about="Private university in Cambridge, Massachusetts, US")
    cambridge = nominatim_row("Cambridge", 42.3656, -71.1040, address={
        "city": "Cambridge", "state": "Massachusetts", "country": "United States", "country_code": "us"})
    web = cities({"MIT": [airfield]}).on(geo.NOMINATIM_REVERSE, cambridge)
    web.on(geo.WIKIPEDIA_API, wikipedia(article, leads={"MIT": "Massachusetts Institute of Technology"}))
    place = await Geo(fetcher(web)).geocode("MIT", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.kind) == ("Massachusetts Institute of Technology", "Cambridge", "poi")

    genoa = om_row("Genoa", 44.4048, 8.9444, country_code="IT", country="Italy", admin1="Liguria",
                   timezone="Europe/Rome", population=580_223)
    state = wiki_page("Goa", 15.4989, 73.8278, about="State in western India", sort="adm1st", dim=100_000, country="IN")
    around = nominatim_row("Panaji", 15.4989, 73.8278, address={
        "city": "Panaji", "state": "Goa", "country": "India", "country_code": "in"})
    web = cities({"Goa": [genoa]}).on(geo.WIKIPEDIA_API, wikipedia(state)).on(geo.NOMINATIM_REVERSE, around)
    place = await Geo(fetcher(web)).geocode("Goa")
    assert (place.name, place.country, place.kind) == ("Goa", "India", "area")
    # In Italy, too: Genoa is at home there, but nobody calls it that.
    assert (await Geo(fetcher(web)).geocode("Goa", country="IT")).others == ()
    assert set(articles_asked(web)) == {"Goa|GOA"}  # (written like a name: that spelling goes first)


async def test_three_letters_that_are_another_name_of_the_city_are_the_city() -> None:
    """"Rom" is Rome in German: the best-known thing the map has under it is the city Open-Meteo
    picked."""
    rome = om_row("Rome", 41.8919, 12.5113, country_code="IT", country="Italy", admin1="Lazio",
                  timezone="Europe/Rome", population=2_318_895, feature_code="PPLC")
    on_the_map = nominatim_row("Rome", 41.8933, 12.4829, importance=0.879, namedetails={
        "name": "Roma", "name:en": "Rome", "name:de": "Rom"}, address={"city": "Rome", "country_code": "it"})
    river = nominatim_row("Rom", 57.0, 10.0, category="waterway", sort="river", importance=0.41)
    web = cities({"Rom": [rome]}).on(geo.NOMINATIM_SEARCH, [river, on_the_map])
    web.on(geo.WIKIPEDIA_API, wikipedia(wiki_page("Rom", several=True)))
    place = await Geo(fetcher(web)).geocode("Rom")
    assert (place.name, place.timezone, place.source) == ("Rome", "Europe/Rome", "open-meteo")
    # Wikipedia's article is about the city itself: the map is not asked.
    web = cities({"Rom": [rome]}).on(geo.WIKIPEDIA_API, wikipedia(
        wiki_page("Rome", 41.8931, 12.4828, about="Capital of Italy", sort="city"), leads={"Rom": "Rome"}))
    assert (await Geo(fetcher(web)).geocode("Rom")).source == "open-meteo"
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org"]


async def test_a_small_town_spelled_like_a_code_gives_way_only_when_the_letters_are_typed_like_one() -> None:
    """"ORD" is the code of Chicago's airport, and Ord a town of 2,100 people in Nebraska."""
    ord_ = om_row("Ord", 41.6034, -98.9262, admin1="Nebraska", population=2_112, feature_code="PPLA2")
    ohare = nominatim_row("O'Hare International Airport", 41.9774, -87.9045, category="aeroway", sort="aerodrome",
                          importance=0.565, namedetails={"iata": "ORD"}, address={
                              "city": "Chicago", "state": "Illinois", "country_code": "us"})
    town = nominatim_row("Ord", 41.6036, -98.9262, sort="town", importance=0.43, address={
        "town": "Ord", "state": "Nebraska", "country_code": "us"})
    articles = wikipedia(wiki_page("ORD", several=True), wiki_page("Ord", several=True))

    async def found(words: str, rows: list[dict]) -> Place:
        web = cities({words: [ord_]}).on(geo.WIKIPEDIA_API, articles).on(geo.NOMINATIM_SEARCH, rows)
        return await Geo(fetcher(web)).geocode(words)

    assert (await found("ORD", [town, ohare])).name == "O'Hare International Airport"
    assert (await found("Ord", [town, ohare])).region == "Nebraska"
    # Typed in capitals, it is still the town when no airport has the code: another town of the
    # name has to be clearly better known.
    namesake = {**town, "lat": "52.1000000", "lon": "0.5000000", "address": {"town": "Ord", "country_code": "gb"}}
    assert (await found("ORD", [{**namesake, "importance": 0.52}, town])).region == "Nebraska"
    assert (await found("ORD", [{**namesake, "importance": 0.56}, town])).country_code == "GB"
    assert (await found("ORD", [])).region == "Nebraska"


async def test_a_town_spelled_like_a_code_stands_beside_its_own_airfield() -> None:
    """Ely is a town in Nevada, and Open-Meteo lists its airfield too: nobody else knows the letters."""
    town = om_row("Ely", 39.2474, -114.8886, admin1="Nevada", population=3_924, feature_code="PPLA2")
    airfield = om_row("Ely Airport", 39.2997, -114.8419, admin1="Nevada", feature_code="AIRP")
    for answer in ([], offline):
        web = cities({"ELY": [town, airfield]}).on(geo.NOMINATIM_SEARCH, answer)
        assert (await Geo(fetcher(web)).geocode("ELY")).name == "Ely"


@pytest.mark.parametrize(("details", "importance", "counts"), [
    ({"iata": "XYZ"}, 0.4, True), ({"iata": "XYZ"}, 0.39, False), ({"iata": "xyz "}, 0.4, True),
    ({"short_name": "XYZ"}, 0.4, True), ({"alt_name": "Example;XYZ"}, 0.4, True), ({"name": "xyz"}, 0.4, True),
    ({"name:de": "XYZ"}, 0.4, True), ({"icao": "XYZ"}, 0.9, False), ({"iata": "XYZA"}, 0.9, False),
    ({"iata": 5}, 0.9, False), ({}, 0.9, False), ("XYZ", 0.9, False), (None, 0.9, False),
])
def test_what_the_map_can_have_under_three_letters(details: Any, importance: float, counts: bool) -> None:
    thing = nominatim_row("Example Field", 41.0, -90.0, importance=importance, namedetails=details)
    assert geo._lettered([thing], "xyz") == (thing if counts else None)


def test_the_best_known_thing_with_the_letters_is_meant() -> None:
    airfield = nominatim_row("Example Field", 41.0, -90.0, importance=0.45, namedetails={"iata": "XYZ"})
    school = nominatim_row("Example Yard Zone", 42.0, -91.0, importance=0.56, namedetails={"short_name": "XYZ"})
    nowhere = {**school, "importance": 0.9, "lat": "north"}
    assert geo._lettered([airfield, nowhere, school], "xyz") is school
    assert geo._lettered([school, airfield], "xyz") is school and geo._lettered([nowhere], "xyz") is None
    # An airport is what its code means unless something else is clearly better known.
    school["importance"] = 0.54
    assert geo._lettered([airfield, school], "xyz") is airfield and geo._lettered([school, airfield], "xyz") is airfield
    airfield["namedetails"] = {"iata": "XYY", "short_name": "XYZ"}
    assert geo._lettered([airfield, school], "xyz") is school


@pytest.mark.parametrize(("words", "asked", "state"), [
    ("NYC", "New York City", "New York"), ("ATL", "Atlanta", "Georgia"), ("slc", "Salt Lake City", "Utah"),
    ("OKC", "Oklahoma City", "Oklahoma"), ("Stl", "St. Louis", "Missouri"), ("abq", "Albuquerque", "New Mexico"),
    ("PHX", "Phoenix", "Arizona"), ("mke", "Milwaukee", "Wisconsin"), ("JAX", "Jacksonville", "Florida"),
])
async def test_letters_that_people_say_for_the_city_are_the_city(words: str, asked: str, state: str) -> None:
    town = om_row(asked, 33.749, -84.388, admin1=state, population=510_823)
    airport = om_row(f"{asked} International Airport", 33.641, -84.423, feature_code="AIRP")
    web = cities({words: [airport], asked: [town]})
    place = await Geo(fetcher(web)).geocode(words)
    assert (place.name, place.region) == (asked, state)
    assert set(web.hosts()) == {"geocoding-api.open-meteo.com"}


@pytest.mark.parametrize(("words", "asked"), [
    ("LAX", ["LAX", "Lax"]), ("lax", ["LAX", "Lax"]), ("Lax", ["Lax", "LAX"]), ("l a x", ["LAX", "Lax"]),
    ("L|X", []), ("", []),
])
def test_the_ways_three_letters_are_written(words: str, asked: list[str]) -> None:
    assert geo._spellings(words) == asked


# -- several large towns of one name ---------------------------------------------------

NEW_YORK_PLACE = Place(name="New York", lat=40.7143, lon=-74.006, region="New York", country="United States",
                       country_code="US", timezone="America/New_York", source="open-meteo")
SANTA_FE = [om_row("Santa Fe", -31.6107, -60.6973, country_code="AR", country="Argentina", admin1="Santa Fe",
                   timezone="America/Argentina/Cordoba", population=489_505, feature_code="PPLA"),
            om_row("Santa Fe", 35.6870, -105.9378, admin1="New Mexico", timezone="America/Denver", population=87_505,
                   feature_code="PPLA")]
VALENCIAS = [om_row("Valencia", 10.1620, -68.0077, country_code="VE", country="Venezuela", admin1="Carabobo",
                    timezone="America/Caracas", population=1_619_470, feature_code="PPLA"),
             om_row("Valencia", 39.4739, -0.3797, country_code="ES", country="Spain", admin1="Valencia",
                    timezone="Europe/Madrid", population=792_492, feature_code="PPLA"),
             om_row("Valencia", 34.4437, -118.6095, admin1="California", timezone="America/Los_Angeles",
                    population=60_000, feature_code="PPLX")]
NAPLES = [om_row("Naples", 40.8522, 14.2681, country_code="IT", country="Italy", admin1="Campania",
                 timezone="Europe/Rome", population=909_048, feature_code="PPLA"),
          om_row("Naples", 26.1423, -81.7960, admin1="Florida", timezone="America/New_York", population=21_512,
                 feature_code="PPLA2")]
HARARE = om_row("Harare", -17.8277, 31.0534, country_code="ZW", country="Zimbabwe", admin1="Harare",
                timezone="Africa/Harare", population=1_542_813, feature_code="PPLC")
SALISBURY = [HARARE,
             om_row("Salisbury", 38.3607, -75.5994, admin1="Maryland", timezone="America/New_York", population=32_899),
             om_row("Salisbury", 51.0693, -1.7957, country_code="GB", country="United Kingdom", admin1="England",
                    timezone="Europe/London", population=44_748),
             om_row("Salisbury", 42.8418, -70.8606, admin1="Massachusetts", population=8_283)]
SEVERAL_TOWNS = wikipedia(*(wiki_page(name, several=True) for name in (
    "Santa Fe", "Valencia", "Naples", "Salisbury", "Arlington", "Springfield", "Bloomington", "Hollywood", "Dover")))


async def met(name: str, rows: list[dict], wiki: Any, near: Place | None, country: str = "") -> tuple[Place, FakeNet]:
    """What a name leads to, and who was asked for it."""
    web = cities({name: rows}).on(geo.WIKIPEDIA_API, wiki)
    return await Geo(fetcher(web)).geocode(name, near=near, country=country), web


async def test_the_town_at_home_is_meant_when_the_name_stands_for_none_by_itself() -> None:
    """Open-Meteo lists the larger town first: "Santa Fe" is the one in Argentina."""
    for near, country in ((CHICAGO_PLACE, ""), (None, "US")):
        place, web = await met("Santa Fe", SANTA_FE, SEVERAL_TOWNS, near, country)
        assert (place.region, place.timezone) == ("New Mexico", "America/Denver")
        assert place.others == ("Santa Fe, Argentina",)
        assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org"]
    # In Argentina, and where nobody knows the user's country, it is the large one, and nobody is asked.
    for country in ("AR", ""):
        place, web = await met("Santa Fe", SANTA_FE, SEVERAL_TOWNS, None, country)
        assert (place.country, place.others) == ("Argentina", ())
        assert web.hosts() == ["geocoding-api.open-meteo.com"]
    # Without Wikipedia, too: it is not known then whether the name stands for the one abroad.
    place, _web = await met("Santa Fe", SANTA_FE, offline, None, "US")
    assert (place.country, place.others) == ("Argentina", ("Santa Fe, New Mexico, United States",))
    # And one more than seven times as large as the one at home stays ahead of it.
    larger = [{**SANTA_FE[0], "population": 7 * 87_505 + 1}, SANTA_FE[1]]
    place, _web = await met("Santa Fe", larger, SEVERAL_TOWNS, None, "US")
    assert (place.country, place.others) == ("Argentina", ("Santa Fe, New Mexico, United States",))


async def test_wikipedia_says_which_of_the_large_towns_a_name_stands_for() -> None:
    """"Valencia" is the one in Spain for the world, and Open-Meteo lists the larger one in
    Venezuela first."""
    spain = wikipedia(wiki_page("Valencia", 39.47, -0.3764, about="City in Spain", sort="city", dim=30_000, country="ES"))
    place, web = await met("Valencia", VALENCIAS, spain, None)
    assert (place.country, place.timezone, place.others) == ("Spain", "Europe/Madrid", ())
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org"]
    # A town of the name in the user's own country is still worth a word.
    place, _web = await met("Valencia", VALENCIAS, spain, CHICAGO_PLACE)
    assert (place.country, place.others) == ("Spain", ("Valencia, California, United States",))
    # When the name stands for none of them, the largest stands and the others are named, the one at home first.
    place, _web = await met("Valencia", VALENCIAS, SEVERAL_TOWNS, CHICAGO_PLACE)
    assert (place.country, place.others) == ("Venezuela", ("Valencia, California, United States", "Valencia, Spain"))
    place, _web = await met("Valencia", VALENCIAS, SEVERAL_TOWNS, None)
    assert (place.country, place.others) == ("Venezuela", ("Valencia, Spain",))


async def test_a_large_town_abroad_that_a_name_stands_for_is_named_with_the_one_at_home() -> None:
    italy = wikipedia(wiki_page("Naples", 40.8358, 14.2486, about="City in Campania, Italy", sort="city", country="IT"))
    place, _web = await met("Naples", NAPLES, italy, CHICAGO_PLACE)
    assert (place.country, place.others) == ("Italy", ("Naples, Florida, United States",))
    place, web = await met("Naples", NAPLES, italy, None, "DE")
    assert (place.country, place.others) == ("Italy", ()) and web.hosts() == ["geocoding-api.open-meteo.com"]


async def test_a_town_that_was_only_called_that_once_gives_way_to_the_ones_that_are() -> None:
    """"Salisbury" finds Harare, which had that name until 1982."""
    england = wikipedia(wiki_page("Salisbury", 51.0690, -1.7953, about="City in Wiltshire, England", sort="city",
                                  country="GB"))
    for near, country, others in ((None, "", ()), (LONDON_PLACE, "", ()),
                                  (CHICAGO_PLACE, "US", ("Salisbury, Maryland, United States",))):
        place, _web = await met("Salisbury", SALISBURY, england, near, country)
        assert (place.name, place.country, place.others) == ("Salisbury", "United Kingdom", others)
    # Nobody else says so: the one at home has the name, and the capital had it.
    for wiki in (SEVERAL_TOWNS, offline):
        place, _web = await met("Salisbury", SALISBURY, wiki, None, "US")
        assert (place.region, place.others) == ("Maryland", ("Harare, Zimbabwe", "Salisbury, England, United Kingdom"))
    place, _web = await met("Salisbury", SALISBURY, SEVERAL_TOWNS, None)
    assert place.name == "Harare" and len(place.others) == 2


async def test_a_capital_is_not_doubted_for_a_small_town_at_home() -> None:
    """Nobody in Texas means the Paris of Texas by "Paris"; London in Ontario is worth a word in
    Canada."""
    london = om_row("London", 51.5085, -0.1257, country_code="GB", country="United Kingdom", admin1="England",
                    timezone="Europe/London", population=8_961_989, feature_code="PPLC")
    ontario = om_row("London", 42.9834, -81.2330, country_code="CA", country="Canada", admin1="Ontario",
                     timezone="America/Toronto", population=422_324)
    kentucky = om_row("London", 37.1290, -84.0833, admin1="Kentucky", population=99_999)
    article = wikipedia(wiki_page("London", 51.5072, -0.1275, about="Capital of the United Kingdom", sort="city"))
    place, web = await met("London", [london, ontario, kentucky], article, CHICAGO_PLACE)
    assert (place.country, place.others) == ("United Kingdom", ()) and web.hosts() == ["geocoding-api.open-meteo.com"]
    for wiki in (article, SEVERAL_TOWNS, offline):
        place, _web = await met("London", [london, ontario, kentucky], wiki, None, "CA")
        assert (place.country, place.others) == ("United Kingdom", ("London, Ontario, Canada",))


async def test_a_town_near_the_user_is_named_with_the_larger_one_far_away() -> None:
    """Portland is the one in Maine for somebody in Boston."""
    oregon = om_row("Portland", 45.5235, -122.6762, admin1="Oregon", timezone="America/Los_Angeles",
                    population=652_503)
    maine = om_row("Portland", 43.6574, -70.2589, admin1="Maine", timezone="America/New_York", population=68_408)
    boston = Place(name="Boston", lat=42.3584, lon=-71.0598, region="Massachusetts", country_code="US")
    place, web = await met("Portland", [oregon, maine], SEVERAL_TOWNS, boston)
    assert (place.region, place.others) == ("Maine", ("Portland, Oregon, United States",))
    assert web.hosts() == ["geocoding-api.open-meteo.com"]
    # One across the border is near, too: nobody in Detroit has to hear of the Windsor in Connecticut.
    windsor = om_row("Windsor", 42.3001, -83.0165, country_code="CA", country="Canada", admin1="Ontario",
                     timezone="America/Toronto", population=229_660)
    connecticut = om_row("Windsor", 41.8526, -72.6437, admin1="Connecticut", population=29_044)
    detroit = Place(name="Detroit", lat=42.3314, lon=-83.0458, region="Michigan", country_code="US")
    place, web = await met("Windsor", [windsor, connecticut], SEVERAL_TOWNS, detroit)
    assert (place.region, place.others) == ("Ontario", ()) and web.hosts() == ["geocoding-api.open-meteo.com"]
    # From elsewhere the other one is not large enough to be meant beside Oregon's.
    place, web = await met("Portland", [oregon, maine], SEVERAL_TOWNS, CHICAGO_PLACE)
    assert (place.region, place.others) == ("Oregon", ()) and web.hosts() == ["geocoding-api.open-meteo.com"]


async def test_of_several_towns_at_home_the_much_nearer_one_is_meant() -> None:
    arlingtons = [om_row("Arlington", 32.7357, -97.1081, admin1="Texas", population=394_266),
                  om_row("Arlington", 38.8810, -77.1043, admin1="Virginia", timezone="America/New_York",
                         population=238_643)]
    for near, state, other in ((NEW_YORK_PLACE, "Virginia", "Texas"), (None, "Texas", "Virginia"),
                               (Place(name="Denver", lat=39.7392, lon=-104.9847, country_code="US"), "Texas",
                                "Virginia")):
        place, _web = await met("Arlington", arlingtons, SEVERAL_TOWNS, near, "US")
        assert (place.region, place.others) == (state, (f"Arlington, {other}, United States",))
    # (Without Wikipedia the order of the list stands: it may be that the name means the first.)
    place, _web = await met("Arlington", arlingtons, offline, NEW_YORK_PLACE)
    assert place.region == "Texas"


async def test_a_town_near_the_user_is_not_named_with_one_that_is_no_large_town() -> None:
    near = om_row("Example", 41.5, -88.1, admin1="Illinois", population=30_000)
    for people, others in ((49_999, ()), (50_000, ("Example, Iowa, United States",)), (29_000, ())):
        rows = [om_row("Example", 41.6, -93.6, admin1="Iowa", population=people), near]
        place, web = await met("Example", rows, SEVERAL_TOWNS, CHICAGO_PLACE)
        assert (place.region, place.others) == ("Illinois", others)
        assert web.hosts() == ["geocoding-api.open-meteo.com"]


async def test_the_article_is_about_the_town_that_is_nearest_to_its_point() -> None:
    first = om_row("Example", 44.0, -90.0, admin1="Wisconsin", population=200_000)
    second = om_row("Example", 40.0, -90.0, admin1="Illinois", population=150_000)
    beside = om_row("Example", 40.25, -90.0, admin1="Iowa", population=120_000)  # (28 km north of the second)
    article = wikipedia(wiki_page("Example", 40.01, -90.0, about="City in Illinois, United States", sort="city",
                                  dim=30_000))
    for rows in ([first, beside, second], [first, second, beside], [second, first, beside]):
        place, _web = await met("Example", rows, article, None, "US")
        assert place.region == "Illinois"


async def test_the_seat_of_a_county_goes_before_a_larger_suburb_unless_one_is_much_nearer() -> None:
    """Open-Meteo has Guangzhou under "Canton", which it was called once, then the towns in the
    United States by its own lights: Ohio's before the larger one in Michigan."""
    guangzhou = om_row("Guangzhou", 23.1167, 113.25, country_code="CN", country="China", admin1="Guangdong",
                       timezone="Asia/Shanghai", population=16_096_724, feature_code="PPLA")
    ohio = om_row("Canton", 40.7989, -81.3784, admin1="Ohio", population=71_885, feature_code="PPLA2")
    michigan = om_row("Canton", 42.3086, -83.4822, admin1="Michigan", population=98_659)
    georgia = om_row("Canton", 34.2368, -84.4908, admin1="Georgia", population=33_000, feature_code="PPLA2")
    atlanta = Place(name="Atlanta", lat=33.749, lon=-84.388, region="Georgia", country_code="US")
    several = wikipedia(wiki_page("Canton", several=True))
    for rows in ([guangzhou, ohio, michigan, georgia], [guangzhou, georgia, ohio, michigan]):
        for near, state in ((None, "Ohio"), (NEW_YORK_PLACE, "Ohio"), (atlanta, "Georgia")):
            for wiki in (several, offline):  # (Guangzhou has another name: nobody has to say so)
                place, _web = await met("Canton", rows, wiki, near, "US")
                assert (place.region, len(place.others)) == (state, 3)


async def test_a_small_town_at_home_is_meant_when_it_draws_them_more_than_the_large_one_abroad() -> None:
    abroad = om_row("Example", 40.0, 15.0, country_code="IT", country="Italy", population=700_000)
    large = om_row("Example", 34.0, -118.0, admin1="California", population=200_000)
    small = om_row("Example", 45.5, -89.0, admin1="Wisconsin", population=25_000)  # (400 km from Chicago)
    several = wikipedia(wiki_page("Example", several=True))
    # A big town at home is thought of first, everywhere in the country.
    place, _web = await met("Example", [abroad, large, small], several, CHICAGO_PLACE)
    assert (place.region, place.others) == ("California", ("Example, Italy", "Example, Wisconsin, United States"))
    # A small one has to be near for its size: 25,000 people at 400 km are more than 700,000 at 8,000 km.
    place, _web = await met("Example", [abroad, small], several, CHICAGO_PLACE)
    assert (place.region, place.others) == ("Wisconsin", ("Example, Italy",))
    farther = {**small, "longitude": -105.0, "admin1": "Montana"}  # (1,500 km)
    place, _web = await met("Example", [abroad, farther], several, CHICAGO_PLACE)
    assert (place.country, place.others) == ("Italy", ("Example, Montana, United States",))
    # A smaller one than that is not worth a word beside a city, either.
    place, _web = await met("Example", [abroad, {**small, "population": 19_999}], several, CHICAGO_PLACE)
    assert (place.country, place.others) == ("Italy", ())


async def test_a_name_that_stands_for_a_town_at_home_needs_no_word_about_the_others() -> None:
    rows = [om_row("Rochester", 43.1548, -77.6156, admin1="New York", timezone="America/New_York",
                   population=211_328),
            om_row("Rochester", 44.0216, -92.4699, admin1="Minnesota", population=121_395)]
    article = wikipedia(wiki_page("Rochester, New York", 43.155, -77.616, about="City in New York, United States",
                                  sort="city"), leads={"Rochester": "Rochester, New York"})
    dallas = Place(name="Dallas", lat=32.7831, lon=-96.8067, region="Texas", country_code="US")
    place, _web = await met("Rochester", rows, article, dallas)
    assert (place.region, place.others) == ("New York", ())
    place, _web = await met("Rochester", rows, wikipedia(wiki_page("Rochester", several=True)), None, "US")
    assert (place.region, place.others) == ("New York", ("Rochester, Minnesota, United States",))


async def test_only_the_first_town_at_home_is_named_with_the_one_the_name_stands_for() -> None:
    rows = [om_row("Birmingham", 52.4814, -1.8998, country_code="GB", country="United Kingdom", admin1="England",
                   timezone="Europe/London", population=1_144_919, feature_code="PPLA2"),
            om_row("Birmingham", 33.5207, -86.8025, admin1="Alabama", population=200_733, feature_code="PPLA2"),
            om_row("Birmingham", 42.5467, -83.2113, admin1="Michigan", population=21_813)]
    article = wikipedia(wiki_page("Birmingham", 52.48, -1.9025, about="City in the West Midlands, England",
                                  sort="city", country="GB"))
    place, _web = await met("Birmingham", rows, article, None, "US")
    assert (place.region, place.others) == ("England", ("Birmingham, Alabama, United States",))


@pytest.mark.parametrize(("people", "km", "nearer"), [
    # Beside a town of 300,000 people 1,000 km away (300 for each kilometre of the way).
    (60_000, 100, True), (59_900, 100, False), (300_000, 499, True), (300_000, 510, False),
    (30_000, 50, True), (30_000, 5, True), (29_900, 5, False),  # (a town next door is no nearer than 50 km)
])
def test_which_town_is_much_nearer_for_its_size(people: int, km: float, nearer: bool) -> None:
    degree = haversine_km(0, 0, 1, 0)
    first = om_row("Example", 1_000 / degree, 0.0, population=300_000)
    other = om_row("Example", -km / degree, 0.0, population=people)
    user = Place(name="Here", lat=0.0, lon=0.0)
    assert geo._nearer([first, other], user) is (other if nearer else first)
    assert geo._nearer([first, other], None) is first


def test_what_is_at_home() -> None:
    assert geo._at_home({"country_code": "US"}, "US") and geo._at_home({"country_code": "pr"}, "US")
    assert not geo._at_home({"country_code": "US"}, "PR") and not geo._at_home({"country_code": "CA"}, "US")
    # Nobody knows the user's country, or the row's: nothing is at home.
    for row in ({"country_code": "US"}, {"country_code": ""}, {}, {"country_code": 5}):
        assert not geo._at_home(row, "")
    assert not geo._at_home({}, "US")


async def test_springfield_is_named_with_the_others_that_are_about_as_large() -> None:
    rows = [om_row("Springfield", 37.2153, -93.2982, admin1="Missouri", population=169_176),
            om_row("Springfield", 42.1015, -72.5898, admin1="Massachusetts", population=155_929),
            om_row("Springfield", 39.8017, -89.6437, admin1="Illinois", population=114_394),
            om_row("Springfield", 44.0462, -123.0220, admin1="Oregon", population=61_851),
            om_row("Springfield", 39.9242, -83.8088, admin1="Ohio", population=58_662)]
    place, _web = await met("Springfield", rows, SEVERAL_TOWNS, None, "US")
    assert (place.region, place.others) == ("Missouri", (
        "Springfield, Massachusetts, United States", "Springfield, Illinois, United States"))
    place, web = await met("Springfield", rows, SEVERAL_TOWNS, CHICAGO_PLACE)  # (three hours down the road)
    assert (place.region, place.others) == ("Illinois", (
        "Springfield, Missouri, United States", "Springfield, Massachusetts, United States"))
    assert web.hosts() == ["geocoding-api.open-meteo.com"]


@pytest.mark.parametrize(("name", "said", "another"), [
    ("Harare", "salisbury", True), ("Santa Fe", "santa fe", False), ("Newcastle upon Tyne", "newcastle", False),
    ("Washington D.C.", "washington", False), ("Frankfurt am Main", "frankfurt", False),
    ("Santiago de Compostela", "santiago", False), ("Jersey City", "jersey", True), ("Richmond Hill", "richmond", True),
    ("Kansas City", "kansas", True), (None, "salisbury", True),
    # (Open-Meteo tells some towns from others in brackets.)
    ("Frankfurt (Oder)", "frankfurt", False), ("Halle (Saale)", "halle", False), ("Halle (Saale)", "saale", True),
    # An "s" more or less is the name in another language.
    ("Lyon", "lyons", False), ("Marseille", "marseilles", False), ("Lyons", "lyon", False), ("Lyo", "lyons", True),
    ("Lyon", "lyo", True), ("", "s", False),
    # So is a letter written twice or once.
    ("Odesa", "odessa", False), ("Hannover", "hanover", False), ("Odesa", "odes", True), ("Bali", "baali", False),
    # And a word written short or in full.
    ("St Petersburg", "st petersburg", False), ("Saint Petersburg", "st petersburg", False),
])
def test_the_fuller_form_of_a_name_is_told_from_another_name(name: Any, said: str, another: bool) -> None:
    assert geo._goes_by_another_name({"name": name}, said) is another


def namesake(people: int, *, name: str = "Example", land: str = "US", sort: str = "PPL", north: float = 5.0) -> dict:
    """Another town of the name, ``north`` degrees from the one that was picked."""
    return om_row(name, 40.0 + north, -90.0, country_code=land, population=people, feature_code=sort)


@pytest.mark.parametrize(("picked", "other", "home", "rival"), [
    # In one country: 40 people for every 100, and 50,000 of them.
    ((200_000, "US", "PPL"), namesake(80_000), "US", True), ((200_000, "US", "PPL"), namesake(79_999), "US", False),
    ((110_000, "US", "PPL"), namesake(50_000), "US", True), ((110_000, "US", "PPL"), namesake(49_999), "US", False),
    # In another country: a big town.
    ((200_000, "US", "PPL"), namesake(100_000, land="GB"), "US", True),
    ((200_000, "US", "PPL"), namesake(99_999, land="GB"), "US", False),
    # At home, while the pick is abroad: any town, and beside a great capital a big one.
    ((900_000, "IT", "PPL"), namesake(1_000), "US", True), ((900_000, "IT", "PPL"), namesake(999), "US", False),
    ((900_000, "IT", "PPL"), namesake(20_000, land="PR"), "US", True),  # (Puerto Rico is at home)
    ((900_000, "IT", "PPL"), namesake(20_000), "", False), ((900_000, "IT", "PPL"), namesake(20_000), "GB", False),
    ((999_999, "IE", "PPLC"), namesake(20_000), "US", True),
    ((1_000_000, "IE", "PPLC"), namesake(99_999), "US", False),
    ((1_000_000, "IE", "PPLC"), namesake(100_000), "US", True),
    # Beside a capital nobody else counts.
    ((300_000, "IE", "PPLC"), namesake(290_000, land="GB"), "US", False),
    # Small towns among themselves; and what is meant by the name of a hamlet is another question.
    ((38_000, "US", "PPL"), namesake(15_200), "US", True), ((38_000, "US", "PPL"), namesake(15_199), "US", False),
    ((20_000, "US", "PPL"), namesake(10_000), "US", True), ((20_000, "US", "PPL"), namesake(9_999), "US", False),
    ((9_999, "US", "PPL"), namesake(9_999), "US", False), ((9_999, "IT", "PPL"), namesake(9_999), "FR", False),
    ((9_999, "IT", "PPL"), namesake(1_000), "US", True), ((9_999, "IT", "PPL"), namesake(999), "US", False),
    # The same town twice, a thing that is no town, and other names.
    ((200_000, "US", "PPL"), namesake(190_000, north=0.4), "US", False),
    ((200_000, "US", "PPL"), namesake(190_000, sort="ADM2"), "US", False),
    ((200_000, "US", "PPL"), namesake(190_000, name="Example City"), "US", False),
    ((200_000, "US", "PPL"), namesake(190_000, name="Example upon Water"), "US", True),
    ((90_000, "US", "PPL"), namesake(80_000, name="Example upon Water"), "US", False),
    ((200_000, "US", "PPL"), {**namesake(190_000), "latitude": "north"}, "US", False),
])
def test_which_towns_can_be_meant_beside_another_one(picked: tuple[int, str, str], other: dict, home: str,
                                                     rival: bool) -> None:
    people, land, sort = picked
    row = om_row("Example", 40.0, -90.0, country_code=land, population=people, feature_code=sort)
    assert geo._rivals(row, [row, other], "example", home) == ([other] if rival else [])


def test_the_towns_at_home_come_first_and_then_the_largest() -> None:
    row = om_row("Example", 40.0, -90.0, country_code="VE", population=900_000)
    first, second = namesake(30_000), namesake(400_000, north=10.0)
    abroad, larger = namesake(500_000, land="ES", north=15.0), namesake(800_000, land="MX", north=-15.0)
    assert geo._rivals(row, [row, abroad, first, larger, second], "example", "US") == [first, second, larger, abroad]
    # A pick without a point has no rivals (nobody could say how far away they are).
    assert geo._rivals({**row, "latitude": None}, [row, second], "example", "US") == []


async def test_a_town_of_some_size_is_named_with_the_ones_that_are_as_well_known() -> None:
    """Bloomington in Minnesota is the largest, and the two others are university towns."""
    rows = [om_row("Bloomington", 44.8408, -93.2983, admin1="Minnesota", population=89_987),
            om_row("Bloomington", 39.1653, -86.5264, admin1="Indiana", population=79_168),
            om_row("Bloomington", 40.4842, -88.9937, admin1="Illinois", population=78_680),
            om_row("Bloomington", 34.0703, -117.3959, admin1="California", population=23_851)]
    on_the_map = [nominatim_row("Bloomington", row["latitude"], row["longitude"], importance=known)
                  for row, known in zip(rows, (0.531, 0.561, 0.430, 0.436), strict=True)]
    web = cities({"Bloomington": rows}).on(geo.WIKIPEDIA_API, SEVERAL_TOWNS).on(geo.NOMINATIM_SEARCH, on_the_map)
    place = await Geo(fetcher(web)).geocode("Bloomington", country="US")
    assert (place.region, place.others) == ("Minnesota", ("Bloomington, Indiana, United States",))  # (0.430 is less)
    # The map lists none of them: nobody says how well known they are.
    web = cities({"Bloomington": rows}).on(geo.WIKIPEDIA_API, SEVERAL_TOWNS).on(geo.NOMINATIM_SEARCH, [])
    place = await Geo(fetcher(web)).geocode("Bloomington", country="US")
    assert (place.region, place.others) == ("Minnesota", ())


async def test_a_part_of_a_city_gives_way_to_the_sight_its_name_comes_from() -> None:
    """What a real PC showed: "Alhambra" was a part of Phoenix with 128,000 people. Open-Meteo's
    list has no palace in Granada; Wikipedia knows where it is."""
    phoenix = om_row("Alhambra", 33.4984, -112.1343, admin1="Arizona", timezone="America/Phoenix", population=127_764,
                     feature_code="PPLX")
    california = om_row("Alhambra", 34.0953, -118.1270, admin1="California", timezone="America/Los_Angeles",
                        population=85_551)
    article = wiki_page("Alhambra", 37.1770, -3.5900, about="Palace and fortress in Granada, Spain", country="ES")
    granada = nominatim_row("Granada", 37.1735, -3.5995, address={
        "city": "Granada", "state": "Andalusia", "country": "Spain", "country_code": "es"})
    palace = nominatim_row("Alhambra", 37.1761, -3.5881, category="historic", sort="castle", importance=0.607, address={
        "historic": "Alhambra", "city": "Granada", "state": "Andalusia", "country": "Spain", "country_code": "es"})
    town = nominatim_row("Alhambra", 34.0930, -118.1273, importance=0.525, address={
        "city": "Alhambra", "state": "California", "country": "United States", "country_code": "us"})
    part = nominatim_row("Alhambra", 33.4984, -112.1343, sort="suburb", importance=0.35, address={
        "suburb": "Alhambra", "city": "Phoenix", "state": "Arizona", "country_code": "us"})

    async def found(answer: Any) -> Place:
        web = cities({"Alhambra": [california, phoenix]}).on(geo.WIKIPEDIA_API, wikipedia(article))
        web.on(geo.NOMINATIM_SEARCH, answer).on(geo.NOMINATIM_REVERSE, granada)
        return await Geo(fetcher(web)).geocode("Alhambra", near=CHICAGO_PLACE)

    for answer in ([palace, town, part], [part], [], (500, "Oops"), offline):
        place = await found(answer)
        assert (place.name, place.locality, place.country_code) == ("Alhambra", "Granada", "ES"), answer
    # The map may know another thing of the name far better than the part of the city, or the part best of all.
    assert (await found([town, {**palace, "importance": 0.4}, part])).region == "California"
    assert (await found([{**part, "importance": 0.7}, palace])).region == "Arizona"


async def test_a_part_of_a_city_that_everybody_knows_is_what_its_name_means() -> None:
    """Hollywood in Florida is a town that Open-Meteo lists first; the part of Los Angeles has more
    people and is far better known."""
    florida = om_row("Hollywood", 26.0112, -80.1495, admin1="Florida", timezone="America/New_York", population=149_728)
    district = om_row("Hollywood", 34.0983, -118.3267, admin1="California", timezone="America/Los_Angeles",
                      population=167_664, feature_code="PPLX")
    on_the_map = [nominatim_row("Hollywood", 34.0980, -118.3295, sort="suburb", importance=0.737),
                  nominatim_row("Hollywood", 26.0112, -80.1495, importance=0.553)]
    for answer in (on_the_map, (500, "Oops"), offline):
        web = cities({"Hollywood": [florida, district]}).on(geo.WIKIPEDIA_API, SEVERAL_TOWNS)
        web.on(geo.NOMINATIM_SEARCH, answer)
        place = await Geo(fetcher(web)).geocode("Hollywood", near=CHICAGO_PLACE)
        assert (place.region, place.timezone, place.others) == ("California", "America/Los_Angeles", ())


async def test_a_town_abroad_gives_way_to_the_one_the_article_is_about() -> None:
    """Dover in Delaware has more people than the port in England, which the name stands for."""
    delaware = om_row("Dover", 39.1582, -75.5244, admin1="Delaware", timezone="America/New_York", population=39_403,
                      feature_code="PPLA")
    england = om_row("Dover", 51.1260, 1.3121, country_code="GB", country="United Kingdom", admin1="England",
                     timezone="Europe/London", population=31_022)
    article = wikipedia(wiki_page("Dover", 51.1295, 1.3089, about="Town and port in Kent, England", sort="city",
                                  country="GB"))
    on_the_map = [nominatim_row("Dover", 51.1251, 1.3134, sort="town", importance=0.553),
                  nominatim_row("Dover", 39.1582, -75.5244, importance=0.528)]
    for near, country in ((LONDON_PLACE, "GB"), (None, "DE"), (None, "")):
        web = cities({"Dover": [delaware, england]}).on(geo.WIKIPEDIA_API, article)
        place = await Geo(fetcher(web)).geocode("Dover", near=near, country=country)
        assert (place.region, place.timezone) == ("England", "Europe/London") and maps_asked(web) == []
    # In the United States the one at home stands (the other is not clearly better known), and says so.
    web = cities({"Dover": [delaware, england]}).on(geo.WIKIPEDIA_API, article).on(geo.NOMINATIM_SEARCH, on_the_map)
    place = await Geo(fetcher(web)).geocode("Dover", near=CHICAGO_PLACE)
    assert (place.region, place.others) == ("Delaware", ("Dover, England, United Kingdom",))
    # If the port were the larger town too, half of that lead would be enough.
    larger = {**england, "population": 39_404}
    for known, state in ((0.577, "Delaware"), (0.579, "England")):
        better = [{**on_the_map[0], "importance": known}, on_the_map[1]]
        for port, meant in ((larger, state), (england, "Delaware")):
            web = cities({"Dover": [delaware, port]}).on(geo.WIKIPEDIA_API, article).on(geo.NOMINATIM_SEARCH, better)
            place = await Geo(fetcher(web)).geocode("Dover", near=CHICAGO_PLACE)
            assert place.region == meant, (known, port["population"])


async def test_a_town_at_home_that_gives_way_to_something_abroad_is_named() -> None:
    """"Troy" is the ruined city in Turkey, and a town of 87,000 people in Michigan."""
    michigan = om_row("Troy", 42.6056, -83.1499, admin1="Michigan", population=87_294)
    new_york = om_row("Troy", 42.7284, -73.6918, admin1="New York", population=51_401, feature_code="PPLA2")
    ruins = nominatim_row("Troy", 39.9575, 26.2389, category="historic", sort="archaeological_site", importance=0.66,
                          namedetails={"name": "Truva", "name:en": "Troy"},
                          address={"historic": "Troy", "state": "Çanakkale", "country": "Turkey", "country_code": "tr"})
    town = nominatim_row("Troy", 42.6056, -83.1499, sort="city", importance=0.52, address={
        "city": "Troy", "state": "Michigan", "country_code": "us"})
    article = wikipedia(wiki_page("Troy", 39.9573, 26.2389, about="Ancient city in Turkey", country="TR"))
    several = wikipedia(wiki_page("Troy", several=True))
    around = nominatim_row("Tevfikiye", 39.96, 26.24, address={
        "village": "Tevfikiye", "state": "Çanakkale", "country": "Turkey", "country_code": "tr"})

    async def found(rows: list[dict], wiki: Any, near: Place | None, country: str = "") -> Place:
        web = cities({"Troy": rows}).on(geo.WIKIPEDIA_API, wiki).on(geo.NOMINATIM_SEARCH, [ruins, town])
        return await Geo(fetcher(web.on(geo.NOMINATIM_REVERSE, around))).geocode("Troy", near=near, country=country)

    for wiki in (article, several):
        place = await found([michigan, new_york], wiki, CHICAGO_PLACE)
        assert (place.name, place.country_code, place.others) == ("Troy", "TR", ("Troy, Michigan, United States",))
        # Nobody in Germany has to be told, and where the user is at home may not be known.
        for country in ("DE", ""):
            assert (await found([michigan, new_york], wiki, None, country)).others == ()
        # Nor is a small town worth a word, or a part of a city before a town of its own.
        assert (await found([{**michigan, "population": 19_999}], wiki, CHICAGO_PLACE)).others == ()
        part = {**michigan, "feature_code": "PPLX"}
        assert (await found([part, new_york], wiki, CHICAGO_PLACE)).others == ("Troy, New York, United States",)
        assert (await found([part], wiki, CHICAGO_PLACE)).others == ("Troy, Michigan, United States",)


async def test_a_famous_thing_where_open_meteo_has_a_larger_town_needs_no_margin() -> None:
    """What a real PC showed: "Petra" was a village of 2,700 people on Mallorca (0.466 on the map).
    The ruins in Jordan are not better known by a clear margin (0.555), but Open-Meteo has a
    larger town of the name right there."""
    mallorca = om_row("Petra", 39.6136, 3.1125, country_code="ES", country="Spain", admin1="Balearic Islands",
                      timezone="Europe/Madrid", population=2_707, feature_code="PPLA3")
    jordan = om_row("Petra", 30.3209, 35.4790, country_code="JO", country="Jordan", admin1="Ma'an",
                    timezone="Asia/Amman", population=14_000, feature_code="PPLA2")
    ruins = nominatim_row("Petra", 30.3498, 35.3765, category="historic", sort="archaeological_site", importance=0.555,
                          namedetails={"name": "البترا", "name:en": "Petra"},
                          address={"historic": "Petra", "state": "Aqaba", "country": "Jordan", "country_code": "jo"})
    village = nominatim_row("Petra", 39.6135, 3.1128, category="boundary", sort="administrative", addresstype="village",
                            importance=0.466, address={"village": "Petra", "country_code": "es"})
    no_point = wikipedia(wiki_page("Petra", about="Ancient rock-cut historical city in Jordan"))

    async def found(rows: list[dict], answer: list[dict]) -> Place:
        web = cities({"Petra": rows}).on(geo.WIKIPEDIA_API, no_point).on(geo.NOMINATIM_SEARCH, answer)
        return await Geo(fetcher(web)).geocode("Petra", near=CHICAGO_PLACE)

    assert (await found([mallorca, jordan], [ruins, village])).country == "Jordan"
    # One witness is not enough for so narrow a lead; nor two for a thing that is no better known.
    assert (await found([mallorca], [ruins, village])).country == "Spain"
    assert (await found([mallorca, {**jordan, "population": 2_707}], [ruins, village])).country == "Spain"
    assert (await found([mallorca, jordan], [{**ruins, "importance": 0.501}, {**village, "importance": 0.501}])) \
        .country == "Spain"
    # With a clear lead one witness will do.
    assert (await found([mallorca], [{**ruins, "importance": 0.57}, village])).country == "Jordan"


def test_where_a_larger_town_has_the_name() -> None:
    pick = om_row("Example", 40.0, -90.0, population=10_000)
    rows = [om_row("Example", 41.0, 10.0, population=10_001), om_row("Example", 42.0, 10.0, population=10_000),
            om_row("Example City", 43.0, 10.0, population=900_000),
            {**om_row("Example", 44.0, 10.0, population=900_000), "latitude": None}, pick]
    assert geo._larger_namesakes(rows, pick) == ((41.0, 10.0),)
    assert geo._larger_namesakes(rows, None) == ()


def test_a_place_names_at_most_three_others_and_none_twice() -> None:
    place = geo._open_meteo_place(om_row("Example", 40.0, -90.0, admin1="Illinois", population=10_000))
    rows = [om_row("Example", 41.0, -90.0, admin1=state) for state in (
        "Illinois", "Iowa", "Iowa", "Ohio", "Texas", "Utah")]
    named = geo._with_others(place, [{"name": "Nowhere"}, *rows])
    assert named.others == ("Example, Iowa, United States", "Example, Ohio, United States",
                            "Example, Texas, United States")
    assert replace(named, others=()) == place
    # What an answer says about the other places is not kept with a saved place.
    assert "others" not in named.as_dict() and Place.from_dict(named.as_dict()) == place


# -- the other towns of a name, for when no road leads to the one it stands for ------------

OM_PARIS = om_row("Paris", 48.85341, 2.3488, country_code="FR", country="France", admin1="Île-de-France",
                  timezone="Europe/Paris", population=2_138_551, feature_code="PPLC")
OM_PARIS_TX = om_row("Paris", 33.66094, -95.55551, admin1="Texas", population=24_171, feature_code="PPLA2")
OM_PARIS_TN = om_row("Paris", 36.302, -88.32671, admin1="Tennessee", population=10_156, feature_code="PPLA2")
OM_PARIS_KY = om_row("Paris", 38.2098, -84.25299, admin1="Kentucky", timezone="America/New_York", population=9_791,
                     feature_code="PPLA2")
PARIS_PLACE = Place(name="Paris", lat=48.85341, lon=2.3488, region="Île-de-France", country="France",
                    country_code="FR", timezone="Europe/Paris", kind="city", source="open-meteo")
DALLAS = Place(name="Dallas", lat=32.78306, lon=-96.80667, region="Texas", country="United States",
               country_code="US", timezone="America/Chicago")


async def test_the_other_towns_of_a_name_are_the_ones_a_road_may_lead_to() -> None:
    """From Dallas no road leads to the Paris of France. The one in Texas is 150 km away."""
    web = cities({"Paris": [OM_PARIS, OM_PARIS_KY, OM_PARIS_TN, OM_PARIS_TX]})
    geocoder = Geo(fetcher(web))
    found = await geocoder.namesakes("Paris", PARIS_PLACE, DALLAS)
    assert [(town.name, town.region, town.country_code) for town in found] == [
        ("Paris", "Texas", "US"), ("Paris", "Tennessee", "US")]  # (two, the most people for the distance first)
    assert found[0].lat == 33.66094 and found[0].source == "open-meteo"
    # From Lexington in Kentucky it is another one.
    lexington = replace(DALLAS, name="Lexington", lat=37.98869, lon=-84.47772, region="Kentucky")
    assert (await geocoder.namesakes("  Paris ", PARIS_PLACE, lexington))[0].region == "Kentucky"
    # The name was looked up for the first place already: nobody is asked again.
    assert names(web) == ["Paris"]


@pytest.mark.parametrize(("row", "why"), [
    ({**OM_PARIS_TX, "name": "Paris Crossing"}, "another name"), ({**OM_PARIS_TX, "name": None}, "no name"),
    ({**OM_PARIS_TX, "population": 999}, "hardly anybody lives there"), ({**OM_PARIS_TX, "population": None}, "nobody"),
    ({**OM_PARIS_TX, "feature_code": "ADM2"}, "a county"), ({**OM_PARIS_TX, "feature_code": "AIRP"}, "an airport"),
    ({**OM_PARIS_TX, "feature_code": None}, "it does not say what it is"),
    ({**OM_PARIS_TX, "latitude": 48.9, "longitude": 2.0}, "the same town once more"),
    ({**OM_PARIS_TX, "latitude": -33.0, "longitude": 151.0}, "farther away than the first"),
    ({**OM_PARIS_TX, "latitude": None}, "no point"), ({**OM_PARIS_TX, "longitude": "west"}, "no point either"),
])
async def test_what_is_not_another_town_of_the_name(row: dict, why: str) -> None:
    geocoder = Geo(fetcher(cities({"Paris": [OM_PARIS, row]})))
    assert await geocoder.namesakes("Paris", PARIS_PLACE, DALLAS) == [], why


async def test_a_small_town_is_another_town_of_the_name_too() -> None:
    geocoder = Geo(fetcher(cities({"Paris": [OM_PARIS, {**OM_PARIS_TX, "population": 1_000}]})))
    assert [town.region for town in await geocoder.namesakes("Paris", PARIS_PLACE, DALLAS)] == ["Texas"]


@pytest.mark.parametrize("words", ["", "  ", None, "here", "near me", "Paris, France", "Paris, Texas", "48.85, 2.35",
                                   "48.85 2.35"])
async def test_words_that_say_which_town_they_mean_have_no_others(words: Any) -> None:
    web = cities({"Paris": [OM_PARIS, OM_PARIS_TX]})
    assert await Geo(fetcher(web)).namesakes(words, PARIS_PLACE, DALLAS) == []
    assert web.requests == []


@pytest.mark.parametrize("answer", [offline, (500, "Oops"), (429, ""), {"results": "none"}, {}])
async def test_without_the_list_of_towns_there_are_no_others(answer: Any) -> None:
    web = FakeNet().on(geo.OPEN_METEO_GEOCODE, answer)
    assert await Geo(fetcher(web)).namesakes("Paris", PARIS_PLACE, DALLAS) == []


# -- names that only look like the pick's ----------------------------------------------

async def test_a_town_whose_name_only_begins_like_the_words_gives_way_to_the_sight_they_name() -> None:
    """What a real PC showed: a walk from the Eiffel Tower to the "Louvre" went 19 miles to the
    town of Louvres. Nothing is called Louvre at Open-Meteo; Wikipedia knows the museum."""
    eiffel = Place(name="Eiffel Tower", lat=48.8583, lon=2.2945, locality="Paris", country_code="FR", kind="poi")
    paris = nominatim_row("Paris", 48.8589, 2.3200, address={
        "city": "Paris", "state": "Île-de-France", "country": "France", "country_code": "fr"})
    web = cities({"Louvre": [LOUVRES, om_row("Louvrechy", 49.7335, 2.3953, country_code="FR", population=152)]})
    web.on(geo.WIKIPEDIA_API, wikipedia(wiki_page("Louvre", 48.8611, 2.3358, about="Art museum in Paris, France",
                                                  country="FR"))).on(geo.NOMINATIM_REVERSE, paris)
    place = await Geo(fetcher(web)).geocode("Louvre", near=eiffel)
    assert (place.name, place.locality, place.kind, place.source) == ("Louvre", "Paris", "poi", "wikipedia")
    assert geo.haversine_km(place.lat, place.lon, eiffel.lat, eiffel.lon) < 4  # (not 25 km away in Louvres)
    assert articles_asked(web) == ["Louvre|The Louvre"]
    # Without Wikipedia, the map's museum: it is called that and more, and is famous.
    web = cities({"Louvre": [LOUVRES]}).on(geo.NOMINATIM_SEARCH, [MUSEUM])
    place = await Geo(fetcher(web)).geocode("Louvre", near=eiffel)
    assert (place.name, place.locality, place.kind, place.timezone) == ("Louvre Museum", "Paris", "poi", "")


async def test_the_same_spot_under_its_own_name_keeps_the_time_zone() -> None:
    """"Navy Pier" finds a park called Navy Pier Park at Open-Meteo. The map has the pier itself,
    a few steps away (and thinks nothing of it: 0.0). The pier it is, and the time zone
    Open-Meteo told stays."""
    park = om_row("Navy Pier Park", 41.8920, -87.6131, admin1="Illinois", feature_code="PRK")
    pier = nominatim_row("Navy Pier", 41.8917, -87.6043, category="tourism", sort="attraction", importance=0.0001,
                         address={"tourism": "Navy Pier", "city": "Chicago", "state": "Illinois", "country_code": "us"})
    web = cities({"Navy Pier": [park]}).on(geo.NOMINATIM_SEARCH, [pier])
    place = await Geo(fetcher(web)).geocode("Navy Pier", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.timezone, place.source) == (
        "Navy Pier", "Chicago", "America/Chicago", "nominatim")
    # So it is when Wikipedia has the pier: its point is next door to the park.
    article = wiki_page("Navy Pier", 41.8917, -87.5997, about="Pier in Chicago, Illinois", country="US")
    web = cities({"Navy Pier": [park]}).on(geo.WIKIPEDIA_API, wikipedia(article)).on(geo.NOMINATIM_REVERSE, CITY_AT_POINT)
    place = await Geo(fetcher(web)).geocode("Navy Pier", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.timezone, place.source) == (
        "Navy Pier", "Chicago", "America/Chicago", "wikipedia")


@pytest.mark.parametrize("answer", [
    [nominatim_row("Zermat", -34.6037, -58.3816, category="shop", sort="cosmetics", importance=0.0001)],  # a shop
    [nominatim_row("Hotel Zermatt", 46.02, 7.75, category="tourism", sort="hotel", importance=0.4)],  # not the words
    [], (500, "Oops"), offline,
])
async def test_a_town_found_by_a_misspelt_name_stands_when_nothing_has_that_name(answer: Any) -> None:
    town = om_row("Zermatt", 46.0201, 7.7491, country_code="CH", country="Switzerland", timezone="Europe/Zurich",
                  population=6_629)
    web = cities({"Zermat": [town]}).on(geo.NOMINATIM_SEARCH, answer).on(geo.WIKIPEDIA_API, wikipedia())
    place = await Geo(fetcher(web)).geocode("Zermat")
    assert (place.name, place.source) == ("Zermatt", "open-meteo") and maps_asked(web) == [("Zermat", False)]


async def test_a_pick_of_quite_another_name_gives_way_to_a_famous_thing_of_the_name() -> None:
    """"Oahu" finds an islet in Micronesia called Ahuiroto at Open-Meteo. With Wikipedia away, the
    map's island of that name (0.58) is the one, wherever the user is."""
    islet = om_row("Ahuiroto", 3.8683, 154.9533, country_code="FM", country="Micronesia", timezone="Pacific/Pohnpei",
                   feature_code="ISLET")
    island = nominatim_row("Oʻahu", 21.4834, -158.0365, sort="island", importance=0.580,
                           namedetails={"name": "Oʻahu", "alt_name:en": "Oahu"},
                           address={"county": "Honolulu County", "state": "Hawaii", "country": "United States",
                                    "country_code": "us"})
    river = nominatim_row("Oahu", -17.7478, -149.5406, category="waterway", sort="river", importance=0.147,
                          address={"state": "French Polynesia", "country": "France", "country_code": "fr"})
    web = cities({"Oahu": [islet]}).on(geo.WIKIPEDIA_API, (500, "Oops")).on(geo.NOMINATIM_SEARCH, [river, island])
    place = await Geo(fetcher(web)).geocode("Oahu", near=CHICAGO_PLACE)
    assert (place.name, place.region, place.source) == ("Oʻahu", "Hawaii", "nominatim")
    assert maps_asked(web) == [("Oahu", False)]  # (nothing around the user is called like an islet far away)


@pytest.mark.parametrize("answer", [
    [],  # the map knows nothing of the name
    [nominatim_row("St. Moritz", 46.4980, 9.8390, sort="town", importance=0.55,
                   namedetails={"name": "St. Moritz", "name:rm": "San Murezzan"})],  # the best known is the pick itself
    [nominatim_row("Hotel San Murezzan", 47.1, 11.3, category="tourism", sort="hotel", importance=0.55)],
    [nominatim_row("San Murezzan Bad", 46.49, 9.83, sort="suburb", importance=0.55)],  # (called that and more)
    (500, "Oops"), offline,
])
async def test_a_town_found_under_another_name_stands_unless_something_famous_has_the_words(answer: Any) -> None:
    """"San Murezzan" finds St. Moritz: the same town in another language."""
    town = om_row("St. Moritz", 46.4979, 9.8384, country_code="CH", country="Switzerland", timezone="Europe/Zurich",
                  population=5_067)
    web = cities({"San Murezzan": [town]}).on(geo.NOMINATIM_SEARCH, answer)
    place = await Geo(fetcher(web)).geocode("San Murezzan")
    assert (place.name, place.source) == ("St. Moritz", "open-meteo")
    assert maps_asked(web) == [("San Murezzan", False)]
    # Wikipedia leads from the words to an article about the pick itself: the map is not asked.
    article = wiki_page("St. Moritz", 46.4983, 9.8383, about="Resort town in Graubünden, Switzerland", sort="city",
                        dim=10_000, country="CH")
    web = cities({"San Murezzan": [town]}).on(geo.NOMINATIM_SEARCH, answer)
    web.on(geo.WIKIPEDIA_API, wikipedia(article, leads={"San Murezzan": "St. Moritz"}))
    place = await Geo(fetcher(web)).geocode("San Murezzan")
    assert (place.name, place.source) == ("St. Moritz", "open-meteo")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org"]
    assert articles_asked(web) == ["San Murezzan|The San Murezzan"]


async def test_a_name_nothing_has_is_the_best_known_real_place_with_the_words_in_its_name() -> None:
    """"Pentagon" is a shape at Wikipedia and a part of Athens called Pentagono at Open-Meteo. The
    map has a part of Brussels (0.371) and a station in Arlington, Virginia (0.355): at home
    rather than abroad."""
    athens = om_row("Pentagono", 37.9990, 23.7820, country_code="GR", country="Greece", timezone="Europe/Athens",
                    feature_code="PPLX")
    brussels = nominatim_row("Pentagon", 50.8460, 4.3540, sort="suburb", importance=0.371, address={
        "suburb": "Pentagon", "city": "Brussels", "country": "Belgium", "country_code": "be"})
    station = nominatim_row("Pentagon", 38.8690, -77.0540, category="railway", sort="station", importance=0.355,
                            address={"railway": "Pentagon", "county": "Arlington", "state": "Virginia",
                                     "country": "United States", "country_code": "us"})
    shape = wikipedia(wiki_page("Pentagon", about="Shape with five sides"))

    async def found(country: str, near: Place | None, articles: Any = shape) -> Place:
        web = cities({"Pentagon": [athens]}).on(geo.WIKIPEDIA_API, articles)
        web.on(geo.NOMINATIM_SEARCH, hinted([], [brussels, station]))
        web.on(geo.NOMINATIM_REVERSE, nominatim_row("Arlington", 38.87, -77.06, sort="county", address={
            "county": "Arlington", "state": "Virginia", "country": "United States", "country_code": "us"}))
        return await Geo(fetcher(web)).geocode("Pentagon", near=near, country=country)

    assert ((await found("US", CHICAGO_PLACE)).region, (await found("", CHICAGO_PLACE)).region) == ("Virginia",) * 2
    assert (await found("", None)).country_code == "BE" and (await found("gb", LONDON_PLACE)).country_code == "BE"
    # With "The" in front the name is an article of its own: the building, for everybody.
    building = wikipedia(wiki_page("Pentagon", about="Shape with five sides"), wiki_page(
        "The Pentagon", 38.8719, -77.0563, about="Headquarters of the United States Department of Defense"))
    place = await found("gb", LONDON_PLACE, building)
    assert (place.name, place.region, place.kind, place.source) == ("The Pentagon", "Virginia", "poi", "wikipedia")


# -- streets named alone -------------------------------------------------------------

WALL_STREET = nominatim_row("Wall Street", 40.7060, -74.0088, category="highway", sort="residential",
                            importance=0.609, address={"road": "Wall Street", "city": "New York", "state": "New York",
                                                       "country": "United States", "country_code": "us"})
MADISON = nominatim_row("Wall Street", 43.1320, -89.2890, category="highway", sort="residential", importance=0.053,
                        address={"road": "Wall Street", "city": "Madison", "state": "Wisconsin",
                                 "country": "United States", "country_code": "us"})
STREET_ARTICLE = wikipedia(wiki_page("Wall Street", about="Street in Manhattan, New York"),
                           wiki_page("Main Street", about="Generic name for the primary street of a town"))


async def test_a_famous_street_named_by_itself_is_that_street() -> None:
    """What a real PC showed: "Wall Street" was a street in Madison, Wisconsin, because the map
    lists what is around the user first. Open-Meteo knows no streets and is not asked."""
    web = FakeNet().on(geo.WIKIPEDIA_API, STREET_ARTICLE).on(geo.NOMINATIM_SEARCH, hinted([MADISON], [WALL_STREET]))
    place = await Geo(fetcher(web)).geocode("Wall Street", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.region, place.kind) == ("Wall Street", "New York", "New York", "address")
    assert web.hosts() == ["en.wikipedia.org", "nominatim.openstreetmap.org", "nominatim.openstreetmap.org"]
    assert maps_asked(web) == [("Wall Street", False), ("Wall Street", True)]


async def test_an_ordinary_street_named_by_itself_is_the_one_around_the_user() -> None:
    main = {**MADISON, "name": "Main Street", "importance": 0.3, "address": {**MADISON["address"],
                                                                          "road": "Main Street"}}
    far = {**WALL_STREET, "name": "Main Street", "importance": 0.38, "address": {**WALL_STREET["address"],
                                                                              "road": "Main Street"}}
    web = FakeNet().on(geo.WIKIPEDIA_API, STREET_ARTICLE).on(geo.NOMINATIM_SEARCH, hinted([main], [far]))
    place = await Geo(fetcher(web)).geocode("Main Street", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.kind) == ("Main Street", "Madison", "address")
    assert maps_asked(web) == [("Main Street", False), ("Main Street", True)]  # (the second answer is used twice)


@pytest.mark.parametrize("words", ["11 Wall Street", "Wall Street, New York", "Wall Street 11"])
async def test_an_address_with_a_house_or_a_town_goes_straight_to_the_map(words: str) -> None:
    web = FakeNet().on(geo.NOMINATIM_SEARCH, [WALL_STREET])
    place = await Geo(fetcher(web)).geocode(words, near=CHICAGO_PLACE)
    assert place.locality == "New York" and web.hosts() == ["nominatim.openstreetmap.org"]
    asked = web.requests[0]["query"]
    assert (asked["q"], asked["limit"], "namedetails" in asked, "viewbox" in asked) == (words, "5", False, True)


# -- a shop is around the corner --------------------------------------------------------

async def test_the_name_of_a_chain_of_shops_means_the_branch_around_the_user() -> None:
    """Wikipedia has an article with a point for a chain of shops: its head office. The name
    means the branch around the corner, which the map finds with the hint."""
    article = wiki_page("Example Mart", 36.3653, -94.2175, about="American multinational retail corporation")
    branch = nominatim_row("Example Mart", 41.9100, -87.6500, category="shop", sort="supermarket", importance=0.0001,
                           address={"shop": "Example Mart", "road": "North Example Street", "city": "Chicago",
                                    "state": "Illinois", "country": "United States", "country_code": "us"})
    office = {**branch, "lat": "36.3653000", "lon": "-94.2175000", "importance": 0.3}
    web = cities().on(geo.WIKIPEDIA_API, wikipedia(article)).on(geo.NOMINATIM_SEARCH, hinted([branch], [office]))
    place = await Geo(fetcher(web)).geocode("Example Mart", near=CHICAGO_PLACE)
    assert (place.name, place.locality, place.lat) == ("Example Mart", "Chicago", 41.91)
    assert maps_asked(web) == [("Example Mart", False), ("Example Mart", True)]


async def test_a_synonym_is_no_reason_to_leave_a_town() -> None:
    """"Zion" is "a synonym for Jerusalem" at Wikipedia, with a point there, and a town of 24,000
    people in Illinois. The map knows nothing better known of that name than the town."""
    town = om_row("Zion", 42.4461, -87.8328, admin1="Illinois", population=24_117)
    on_the_map = nominatim_row("Zion", 42.4500, -87.8340, category="boundary", sort="administrative",
                               addresstype="town", importance=0.448, address={"town": "Zion", "state": "Illinois",
                                                                              "country_code": "us"})
    article = wiki_page("Zion", 31.7717, 35.2292, about="Synonym for Jerusalem or Israel", sort="mountain", dim=10_000)
    web = cities({"Zion": [town]}).on(geo.WIKIPEDIA_API, wikipedia(article)).on(geo.NOMINATIM_SEARCH, [on_the_map])
    place = await Geo(fetcher(web)).geocode("Zion")
    assert (place.name, place.region, place.source) == ("Zion", "Illinois", "open-meteo")


# -- how the witnesses are asked ------------------------------------------------------

async def test_a_second_opinion_is_given_six_seconds_and_remembered_for_the_day() -> None:
    web = cities({"Central Park": [HAMLET]}).on(geo.NOMINATIM_SEARCH, [PARK])
    web.on(geo.WIKIPEDIA_API, wikipedia(wiki_page("Central Park", several=True)))
    finder = Geo(fetcher(web))
    first = await finder.geocode("Central Park")
    assert first == await finder.geocode("Central Park") and len(web.requests) == 3
    assert [r["timeout"] for r in web.requests[1:]] == [6.0, 6.0]
    assert web.requests[1]["max_bytes"] == 300_000


def test_how_well_known_a_thing_must_be() -> None:
    """The figures the rules stand on, as the map gave them: the White House (0.696) outshines
    White House in Tennessee (0.40); the town of Lincoln Park in Michigan (0.503) does not
    outshine the part of Chicago (0.421)."""
    tennessee = geo._open_meteo_place(TENNESSEE)
    assert geo._famous([MANSION, TENNESSEE_ON_THE_MAP], {"white house"}, tennessee, exact=True, confirm=True) \
        == (MANSION, False)
    michigan = nominatim_row("Lincoln Park", 42.2506, -83.1785, importance=0.503)
    chicago = nominatim_row("Lincoln Park", 41.9400, -87.6470, sort="suburb", importance=0.421)
    pick = Place(name="Lincoln Park", lat=41.9217, lon=-87.6478)
    assert geo._famous([michigan, chicago], {"lincoln park"}, pick, exact=True, confirm=True) == (None, False)
    # The best-known thing of the name is the pick itself.
    assert geo._famous([{**chicago, "importance": 0.6}, michigan], {"lincoln park"}, pick, exact=True, confirm=True) \
        == (None, True)
    # A thing that only has the name as a short one must be better known still (0.6).
    city = nominatim_row("Los Angeles", 34.05, -118.24, importance=0.55, namedetails={"short_name": "LA"})
    assert geo._famous([city], {"la"}, None, exact=False, confirm=False) == (None, False)
    assert geo._famous([{**city, "importance": 0.6}], {"la"}, None, exact=False, confirm=False)[0] is not None
    # A thing called that and more counts only when asked for, and after one called just that.
    park = nominatim_row("Yosemite National Park", 37.8, -119.5, importance=0.586)
    assert geo._famous([park], {"yosemite"}, None, exact=False, confirm=False, loose=False) == (None, False)
    assert geo._famous([park], {"yosemite"}, None, exact=False, confirm=False) == (park, False)
    assert geo._famous([], {"yosemite"}, None, exact=False, confirm=False) == (None, False)


def test_beside_a_town_only_what_is_called_that_itself_comes_up() -> None:
    """"Augusta" is Augsburg to Italians, and "Canton" was what the world called Guangzhou."""
    georgia = Place(name="Augusta", lat=33.471, lon=-81.975)
    town = nominatim_row("Augusta", 33.471, -81.975, importance=0.45, namedetails={"name": "Augusta"})
    augsburg = nominatim_row("Augsburg", 48.3668, 10.8987, importance=0.7, namedetails={"name:it": "Augusta"})
    guangzhou = nominatim_row("Guangzhou", 23.1288, 113.259, importance=0.75, namedetails={"old_name": "Augusta"})
    sicily = nominatim_row("Augusta", 37.23, 15.22, importance=0.56, namedetails={"name": "Augusta"})
    for other in (augsburg, guangzhou):
        assert geo._famous([town, other], {"augusta"}, georgia, exact=True, confirm=True, town=True) == (None, False)
        # Beside a small place, or without a pick, it does when it is well known enough (0.6).
        assert geo._famous([town, other], {"augusta"}, georgia, exact=True, confirm=True) == (other, False)
        assert geo._famous([other], {"augusta"}, None, exact=False, confirm=False) == (other, False)
        assert geo._famous([{**other, "importance": 0.59}], {"augusta"}, None, exact=False, confirm=False) == (None, False)
    assert geo._famous([town, sicily], {"augusta"}, georgia, exact=True, confirm=True, town=True) == (sicily, False)


def test_what_the_map_calls_a_town_in_another_language_says_how_well_known_it_is() -> None:
    pick = om_row("Example", 47.0, 8.0, country_code="CH", population=30_000)
    row = nominatim_row("Exemple", 47.0, 8.0, importance=0.55, namedetails={"name": "Exemple", "name:de": "Example"})
    assert geo._fame(pick, [row], "example") == 0.55
    for details in ({"name": "Exemple", "alt_name": "Example"}, {"name": "Exemple"}):  # (a short or other name does not)
        assert geo._fame(pick, [{**row, "namedetails": details}], "example") == 0.0


async def test_a_row_with_an_impossible_number_is_left_out() -> None:
    absurd = om_row("Chicago", 10 ** 400, -87.65, admin1="Illinois", population=10 ** 400)
    web = cities({"Chicago": [absurd, {**OM_CHICAGO, "elevation": -(10 ** 400)}]})
    place = await Geo(fetcher(web)).geocode("Chicago", country="US")
    assert (place.name, place.lat, place.lon) == ("Chicago", *CHICAGO)


# -- postal codes ---------------------------------------------------------------

UPTOWN = (41.9742, -87.6625)  # the code 60640, 11 km north of the centre of Chicago
ZIPPOPOTAM = "https://api.zippopotam.us/"
POSTCODE_QUERY = {"format": "jsonv2", "addressdetails": "1", "limit": "5", "accept-language": "en"}


def chicago_codes(*codes: str) -> FakeNet:
    """An internet where Open-Meteo knows these codes as Chicago's, and nobody else is there."""
    town = om_row("Chicago", *CHICAGO, admin1="Illinois", population=2_720_546, postcodes=codes)
    return cities({code: [town] for code in codes})


@pytest.mark.parametrize("codes", [60640, 6.5, "60640", {"60640": True}, None, True, [None, 60640], [["60640"]]])
async def test_postal_codes_in_an_unexpected_shape_are_no_postal_codes(codes: object) -> None:
    town = {**om_row("Chicago", *CHICAGO, admin1="Illinois", population=2_720_546), "postcodes": codes}
    places = Geo(fetcher(cities({"60640": [town], "Chicago": [town]})))
    for words in ("60640", "Chicago, 60640"):
        with pytest.raises(LiveError) as nobody:
            await places.geocode(words, country="US")
        assert nobody.value.kind == "notfound"
    assert (await places.geocode("Chicago, Illinois")).label() == "Chicago, Illinois, United States"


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
    assert town["query"] == {"name": "60640", "count": "30", "language": "en", "format": "json", "countryCode": "US"}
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
    assert place.not_in == "US"  # (and the place says that it is not a code of the user's country)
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


# -- postal codes of the territories of the United States, and codes found abroad -------

ADJUNTAS = osm_postcode("00601", 18.1691, -66.7324, city_district="Garzas", town="Adjuntas", county="Adjuntas",
                        state="Puerto Rico", **{"ISO3166-2-lvl4": "US-PR"})
ZIP_ADJUNTAS = zippopotam("00601", 18.1653, -66.7226, place="Adjuntas", state="Pr", country="Puerto Rico",
                          abbreviation="PR")
ZIP_SAIPAN = {"country": "Northern Mariana Islands", "country abbreviation": "MP", "post code": "96950", "places": [
    {"place name": "Saipan", "longitude": "145.7408", "latitude": "15.1901", "state": "Mp", "state abbreviation": "69"},
    {"place name": "Saipan", "longitude": "-145.755", "latitude": "15.182", "state": "Northern Mariana Islands ",
     "state abbreviation": "MP"}]}
SAIPAN = Place(name="Saipan", lat=15.1901, lon=145.7408, country="Northern Mariana Islands", country_code="MP",
               kind="postcode", postcode="96950", source="zippopotam")
# The map's 96950: a point in the Philippine Sea, 1,750 km west of Saipan, with no town or state to its name.
ADRIFT = nominatim_row("96950", 17.4964, 129.6153, sort="postcode", addresstype="postcode", place_rank=21,
                       address={"postcode": "96950", "country": "United States", "country_code": "us"})


def asked_where(web: FakeNet) -> list[tuple[str, str]]:
    """Who was asked about a code, and in which country: ("nominatim", "us"), ("api", "pr/00601")."""
    return [(r["host"].split(".")[0], r["query"].get("countryCode") or r["query"].get("countrycodes") or
             r["path"].strip("/")) for r in web.requests]


def unnamed(row: dict[str, Any]) -> dict[str, Any]:
    """The row as Open-Meteo sends those of Guam and American Samoa: with no "country" at all."""
    return {key: value for key, value in row.items() if key != "country"}


async def test_a_postal_code_of_puerto_rico_is_a_code_of_the_united_states() -> None:
    """What a real PC showed: 00601 was "not found". The map has it, under the United States.
    Open-Meteo lists no codes of the island, so a second witness is owed, and Zippopotam files
    the island's codes under "pr": at "us/00601" there is nothing."""
    web = cities().on(geo.NOMINATIM_SEARCH, [ADJUNTAS]).on(ZIPPOPOTAM, (404, "{}"))
    web.on(ZIPPOPOTAM + "pr/00601", ZIP_ADJUNTAS)
    place = await Geo(fetcher(web)).geocode("00601", country="US")
    assert place == Place(name="Adjuntas", lat=18.1691, lon=-66.7324, region="Puerto Rico", country="United States",
                          country_code="US", kind="postcode", postcode="00601", source="nominatim")
    assert asked_where(web) == [("geocoding-api", "PR"), ("nominatim", "us"), ("api", "pr/00601")]
    # It is the same code for somebody on the island, whose own country reads "PR", and for
    # somebody whose country Oracle does not know.
    for country in ("PR", "pr", ""):
        assert await Geo(fetcher(web)).geocode("00601", country=country) == place, country
    # The second witness is still owed: a code of the island it does not have is no code.
    nobody = cities().on(geo.NOMINATIM_SEARCH, [ADJUNTAS]).on(ZIPPOPOTAM, (404, "{}"))
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(nobody)).geocode("00601", country="US")
    assert caught.value.kind == "notfound"
    assert [r["path"] for r in nobody.to("api.zippopotam.us")] == ["/pr/00601", "/pr/00601"]


async def test_the_list_of_codes_calls_a_territory_its_own_state_and_that_is_left_out() -> None:
    """Zippopotam's "state" of a code in Puerto Rico is "Pr", and one of Saipan's is the
    territory's whole name again."""
    web = cities().on(geo.NOMINATIM_SEARCH, []).on(ZIPPOPOTAM + "pr/00601", ZIP_ADJUNTAS)
    place = await Geo(fetcher(web)).geocode("00601", country="US")
    assert place == Place(name="Adjuntas", lat=18.1653, lon=-66.7226, country="Puerto Rico", country_code="PR",
                          kind="postcode", postcode="00601", source="zippopotam")
    assert place.label() == "Adjuntas, Puerto Rico"
    second_first = {**ZIP_SAIPAN, "places": ZIP_SAIPAN["places"][::-1]}
    web = cities().on(geo.NOMINATIM_SEARCH, []).on(ZIPPOPOTAM + "mp/96950", second_first)
    place = await Geo(fetcher(web)).geocode("96950", country="US")
    assert (place.name, place.region, place.label()) == ("Saipan", "", "Saipan, Northern Mariana Islands")
    # A state that is a state stays.
    web = cities().on(geo.NOMINATIM_SEARCH, []).on(ZIPPOPOTAM + "us/73301", zippopotam(
        "73301", 30.3264, -97.7713, place="Austin", state="Texas"))
    assert (await Geo(fetcher(web)).geocode("73301", country="US")).region == "Texas"


async def test_a_point_the_map_can_put_in_no_town_or_state_is_nowhere() -> None:
    """What a real PC showed: the map's 96950 is "96950, United States", in the open sea 1,750 km
    west of Saipan. The map works a code's point out from whatever carries the code; where it
    can name no town, county or state around the point, the point is not a place."""
    web = cities().on(geo.NOMINATIM_SEARCH, [ADRIFT]).on(ZIPPOPOTAM, (404, "{}")).on(ZIPPOPOTAM + "mp/96950", ZIP_SAIPAN)
    assert await Geo(fetcher(web)).geocode("96950", country="US") == SAIPAN
    assert asked_where(web) == [("geocoding-api", "MP"), ("nominatim", "us"), ("api", "mp/96950")]
    # With the list of codes out of reach there is no answer, and it is not "no such place".
    down = cities().on(geo.NOMINATIM_SEARCH, [ADRIFT]).on(ZIPPOPOTAM, (503, ""))
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(down)).geocode("96950", country="US")
    assert (caught.value.kind, caught.value.service) == ("failed", "zippopotam")
    # A point in a state is a place, though the map names no town there.
    web = cities().on(geo.NOMINATIM_SEARCH, [osm_postcode("60613", 41.9543, -87.6575, state="Illinois")])
    web.on(ZIPPOPOTAM, {"places": []})
    assert (await Geo(fetcher(web)).geocode("60613", country="US")).source == "nominatim"


async def test_two_witnesses_have_to_mean_the_same_code() -> None:
    """The map's point for a code Open-Meteo does not list is believed when the list of codes
    has the code too. It has to have it in the same part of the world: a point of the map's
    hundreds of kilometres from the code's town is not the code's (one stray entry on the map
    moves it that far), and the town of the list of codes is the answer."""
    stray = osm_postcode("96950", 13.5139, 144.8394, village="Dededo", state="Guam",  # (210 km from Saipan)
                         **{"ISO3166-2-lvl4": "US-GU"})
    web = cities().on(geo.NOMINATIM_SEARCH, [stray]).on(ZIPPOPOTAM + "mp/96950", ZIP_SAIPAN)
    assert await Geo(fetcher(web)).geocode("96950", country="US") == SAIPAN
    near = osm_postcode("96950", 15.2123, 145.7545, village="Garapan", state="Northern Mariana Islands",
                        **{"ISO3166-2-lvl4": "US-MP"})
    web = cities().on(geo.NOMINATIM_SEARCH, [near]).on(ZIPPOPOTAM + "mp/96950", ZIP_SAIPAN)
    place = await Geo(fetcher(web)).geocode("96950", country="US")
    assert (place.name, place.lat, place.region, place.source) == ("Garapan", 15.2123, "Northern Mariana Islands",
                                                                   "nominatim")


async def test_a_territory_open_meteo_knows_only_by_two_letters_gets_its_name() -> None:
    """Open-Meteo has 96799 as Pago Pago, with the time zone, under the country "AS" and with no
    country's name. The map's point for the code is in the next village, 2 km on."""
    pago_pago = unnamed(om_row("Pago Pago", -14.27806, -170.7025, country_code="AS", admin1="Eastern District",
                               timezone="Pacific/Pago_Pago", population=11_500, postcodes=("96799",),
                               feature_code="PPLC"))
    web = cities().on(geo.OPEN_METEO_GEOCODE, lambda request: {"results": [pago_pago]}
                      if request["query"].get("countryCode") == "AS" else NOBODY_HOME)
    web.on(geo.NOMINATIM_SEARCH, [osm_postcode("96799", -14.2998, -170.6997, village="Faganeanea",
                                               municipality="Ituʻau County", county="Eastern District",
                                               state="American Samoa", **{"ISO3166-2-lvl4": "US-AS"})])
    place = await Geo(fetcher(web)).geocode("96799", country="US")
    assert place == Place(name="Pago Pago", lat=-14.2998, lon=-170.6997, region="Eastern District",
                          country="American Samoa", country_code="AS", timezone="Pacific/Pago_Pago", kind="postcode",
                          postcode="96799", source="nominatim")
    assert asked_where(web) == [("geocoding-api", "AS"), ("nominatim", "us")]
    # By its name the town is in American Samoa too, not in "AS".
    web = cities({"Pago Pago": [pago_pago]})
    assert (await Geo(fetcher(web)).geocode("Pago Pago")).label() == "Pago Pago, Eastern District, American Samoa"
    # (Two letters that are no territory's stay two letters.)
    assert geo._open_meteo_place(unnamed(om_row("Example", 1.0, 1.0, country_code="ZZ"))).label() == "Example, ZZ"  # type: ignore[union-attr]


GUAM = [unnamed(om_row(name, lat, lon, country_code="GU", admin1=district, timezone="Pacific/Guam", population=people,
                       postcodes=codes, feature_code=sort))
        for name, lat, lon, district, people, codes, sort in (
            ("Mongmong-Toto-Maite Village", 13.46857, 144.78214, "Mongmong-Toto-Maite Municipality", 6_825,
             ("96910",), "PPLA"),
            ("Agana Heights Village", 13.46559, 144.74796, "Agana Heights", 3_940, ("96910", "96919"), "PPLA"),
            ("Hagåtña", 13.47567, 144.74886, "Hagatna", 1_051, ("96910", "96932 PO BOX"), "PPLC"),
            ("Hagåtña Village", 13.47279, 144.75803, "Hagatna", 1_051, ("96910", "96932 PO BOX"), "PPL"))]


async def test_a_code_open_meteo_lists_under_several_towns_is_the_town_the_others_name() -> None:
    """What a real PC showed: Open-Meteo has 96910 under ten villages of Guam, the largest first,
    and Oracle 3.4.0 said "Mongmong-Toto-Maite Village". The map and the list of codes both say
    whose code it is: Hagåtña's, the capital, sixth of the ten."""
    def guam() -> FakeNet:
        return cities().on(geo.OPEN_METEO_GEOCODE, lambda request: {"results": GUAM}
                           if request["query"].get("countryCode") == "GU" else NOBODY_HOME)

    web = guam().on(geo.NOMINATIM_SEARCH, [osm_postcode("96910", 13.4736, 144.7522, town="Hagåtña",
                                                        county="Hagåtña Municipality", state="Guam",
                                                        **{"ISO3166-2-lvl4": "US-GU"})])
    place = await Geo(fetcher(web)).geocode("96910", country="US")
    assert place == Place(name="Hagåtña", lat=13.4736, lon=144.7522, region="Hagatna", country="Guam",
                          country_code="GU", timezone="Pacific/Guam", kind="postcode", postcode="96910",
                          source="nominatim")
    assert place.label() == "Hagåtña, Guam"  # (the region is called the same, without the accents)
    assert asked_where(web) == [("geocoding-api", "GU"), ("nominatim", "us")]
    # The list of codes writes "Hagatna" and has it 5 km from the centre: the same town.
    web = guam().on(geo.NOMINATIM_SEARCH, []).on(ZIPPOPOTAM + "gu/96910", zippopotam(
        "96910", 13.4443, 144.7863, place="Hagatna", state="Gu", country="Guam", abbreviation="GU"))
    place = await Geo(fetcher(web)).geocode("96910", country="US")
    assert (place.name, place.lat, place.lon, place.source) == ("Hagåtña", 13.4443, 144.7863, "zippopotam")
    # With nobody to say which, it is the first of them, as before.
    alone = await Geo(fetcher(guam())).geocode("96910", country="US")
    assert (alone.name, alone.lat, alone.source) == ("Mongmong-Toto-Maite Village", 13.46857, "open-meteo")
    # A town of the list that nobody names does not take a point from far away.
    web = guam().on(geo.NOMINATIM_SEARCH, [osm_postcode("96910", 13.5139, 144.8394, village="Dededo", state="Guam",
                                                        **{"ISO3166-2-lvl4": "US-GU"})])
    place = await Geo(fetcher(web)).geocode("96910", country="US")
    assert (place.name, place.lat, place.source) == ("Mongmong-Toto-Maite Village", 13.46857, "open-meteo")


@pytest.mark.parametrize(("code", "letters"), [
    ("00601", "PR"), ("00795", "PR"), ("00901", "PR"), ("00999", "PR"), ("00802", "VI"), ("00851", "VI"),
    ("96799", "AS"), ("96910", "GU"), ("96932", "GU"), ("96950", "MP"), ("96952", "MP"),
    # Not theirs: the codes of New York and Hawaii next to them, the ones of Palau, Micronesia
    # and the Marshall Islands between them, and a code of another length.
    ("00501", ""), ("00599", ""), ("01001", ""), ("96798", ""), ("96801", ""), ("96939", ""), ("96941", ""),
    ("96960", ""), ("60601", ""), ("0060", ""), ("006010", ""), ("٠٠٦٠١", ""), ("", "")])
def test_which_codes_belong_to_a_territory(code: str, letters: str) -> None:
    assert geo._territory(code) == letters


@pytest.mark.parametrize("country", ["PR", "VI", "GU", "AS", "MP", "gu"])
async def test_somebody_in_a_territory_has_the_codes_of_the_united_states(country: str) -> None:
    web = chicago_codes("60601")
    place = await Geo(fetcher(web)).geocode("60601", country=country)
    assert (place.name, place.not_in) == ("Chicago", "")
    assert web.requests[0]["query"]["countryCode"] == "US"
    assert [r["path"] for r in web.to("api.zippopotam.us")] == ["/us/60601"]


async def test_a_code_found_only_abroad_says_whose_code_it_is_not() -> None:
    """What a real PC showed: there is no code 12346 in the United States, and "the weather in
    12346" was the weather of a village in Ukraine without a word about it. The place says
    that it was found abroad (``Place.not_in``), and the tools pass that on."""
    ukraine = osm_postcode("12346", 50.3772, 28.7488, municipality="Oliivka Rural Hromada", county="Zhytomyr Raion",
                           state="Zhytomyr Oblast", country="Ukraine", country_code="ua")
    sweden = osm_postcode("123 46", 59.2369, 18.0911, city="Stockholm", state="Stockholm County", country="Sweden",
                          country_code="se")
    web = cities().on(geo.NOMINATIM_SEARCH, lambda request: [ukraine, sweden]
                      if request["query"].get("countrycodes", "ua") == "ua" else []).on(ZIPPOPOTAM, (404, "{}"))
    place = await Geo(fetcher(web)).geocode("12346", country="US")
    assert place == Place(name="Oliivka Rural Hromada", lat=50.3772, lon=28.7488, region="Zhytomyr Oblast",
                          country="Ukraine", country_code="UA", kind="postcode", postcode="12346", source="nominatim",
                          not_in="US")
    assert asked_where(web) == [("geocoding-api", "US"), ("nominatim", "us"), ("api", "us/12346"),
                                ("geocoding-api", "v1/search"), ("nominatim", "search")]
    # It belongs to that one answer: a place that is saved does not carry it.
    assert "not_in" not in place.as_dict()
    assert Place.from_dict({**place.as_dict(), "not_in": "US"}) == replace(place, not_in="")
    # At home, and for somebody whose country is not known, it is simply the code.
    for country in ("UA", ""):
        assert (await Geo(fetcher(web)).geocode("12346", country=country)).not_in == "", country
    # A territory is not abroad for an American: also not with a code that is found there only
    # when every country is asked (one that Oracle's table of their codes does not have).
    island = cities().on(geo.NOMINATIM_SEARCH, []).on(ZIPPOPOTAM + "pr/00601", ZIP_ADJUNTAS)
    assert (await Geo(fetcher(island)).geocode("00601", country="US")).not_in == ""
    dededo = unnamed(om_row("Dededo Village", 13.5139, 144.8394, country_code="GU", timezone="Pacific/Guam",
                            population=44_943, postcodes=("96933",)))
    island = cities().on(geo.OPEN_METEO_GEOCODE, lambda request: NOBODY_HOME if "countryCode" in request["query"]
                         else {"results": [dededo]})
    place = await Geo(fetcher(island)).geocode("96933", country="US")
    assert (place.label(), place.not_in) == ("Dededo Village, Guam", "")
    # An American code is abroad for a German.
    web = cities().on(geo.NOMINATIM_SEARCH, lambda request: [osm_postcode("60613", 41.9543, -87.6575)]
                      if request["query"].get("countrycodes", "us") == "us" else [])
    web.on(ZIPPOPOTAM, (404, "{}")).on(ZIPPOPOTAM + "us/60613", zippopotam("60613", 41.9530, -87.6600))
    assert (await Geo(fetcher(web)).geocode("60613", country="DE")).not_in == "DE"


# -- a state named as if it were a town ---------------------------------------------

SPOKANE = Place(name="Spokane", lat=47.6597, lon=-117.4291, region="Washington", country_code="US")
DENVER = Place(name="Denver", lat=39.7392, lon=-104.9847, region="Colorado", country_code="US")
COLUMBUS = Place(name="Columbus", lat=39.9612, lon=-82.9988, region="Ohio", country_code="US")
OM_JACKSONVILLE = om_row("Jacksonville", 30.3322, -81.6557, admin1="Florida", timezone="America/New_York",
                         population=949_611)
OM_FLORIDA_UY = om_row("Florida", -34.0956, -56.2142, country_code="UY", country="Uruguay", admin1="Florida",
                       timezone="America/Montevideo", population=32_234)
MONTEVIDEO = Place(name="Montevideo", lat=-34.9033, lon=-56.1882, region="Montevideo", country_code="UY")
HAVANA = Place(name="Havana", lat=23.1330, lon=-82.3830, region="La Habana", country_code="CU")
TORONTO_PLACE = Place(name="Toronto", lat=43.7001, lon=-79.4163, region="Ontario", country_code="CA")
OM_VICTORIA = om_row("Victoria", 48.4359, -123.3516, country_code="CA", country="Canada", admin1="British Columbia",
                     timezone="America/Vancouver", population=289_625, feature_code="PPLA")
OM_WYOMING_MI = om_row("Wyoming", 42.9134, -85.7053, admin1="Michigan", timezone="America/Detroit", population=75_667)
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
    assert web.requests[1]["query"] == {"name": "Jacksonville", "count": "30", "language": "en", "format": "json",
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
    here = await Geo(fetcher(web)).geocode("Washington", near=SPOKANE, country="US")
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
    # Not when it is known to be far from the user: from New York "Ontario" is the province. A big
    # capital is thought of all the same ("Victoria", in Canada), and a small one is not (from
    # Havana "Florida" is the state, though Cuba has a town and Uruguay a capital of that name).
    ("ontario", [om_row("Ontario", 34.06, -117.65, admin1="California", population=171_214)], NEW_YORK_PLACE, "US",
     False),
    ("victoria", [OM_VICTORIA], TORONTO_PLACE, "CA", True),
    ("victoria", [{**OM_VICTORIA, "feature_code": "PPL"}], TORONTO_PLACE, "CA", False),
    ("florida", [om_row("Florida", 21.5247, -78.2259, country_code="CU", population=53_441, feature_code="PPLA2"),
                 {**OM_FLORIDA_UY, "feature_code": "PPLA"}], HAVANA, "CU", False),
    ("florida", [OM_FLORIDA_UY], MONTEVIDEO, "UY", True),
    # A town of that name near the user, wherever the state is.
    ("delaware", [om_row("Delaware", 40.2987, -83.0680, admin1="Ohio", population=41_302)], COLUMBUS, "US", True),
    ("delaware", [om_row("Delaware", 40.2987, -83.0680, admin1="Ohio", population=41_302)], DENVER, "US", False),
    ("delaware", [om_row("Delaware", 40.2987, -83.0680, admin1="Ohio", population=41_302)], None, "US", False),
    # For one of the user's own states it has to be in their own area ("Wyoming" is a suburb there).
    ("wyoming", [OM_WYOMING_MI], replace(CHICAGO_PLACE, lat=42.9634, lon=-85.6681, region="Michigan"), "US", True),
    ("wyoming", [OM_WYOMING_MI], CHICAGO_PLACE, "US", False),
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
    assert web.requests[1]["query"] == {"name": "Tokyo", "count": "30", "language": "en", "format": "json",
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
    # The letters people write for a country.
    *((words, "Wellington", om_row("Wellington", -41.28664, 174.77557, country_code="NZ", country="New Zealand",
                                   population=381_900, feature_code="PPLC"), "New Zealand") for words in ("NZ", "nz")),
    ("PNG", "Port Moresby", om_row("Port Moresby", -9.44314, 147.17972, country_code="PG", population=283_733,
                                   country="Papua New Guinea", feature_code="PPLC"), "Papua New Guinea"),
    ("KSA", "Riyadh", om_row("Riyadh", 24.68773, 46.72185, country_code="SA", country="Saudi Arabia",
                             population=4_205_961, feature_code="PPLC"), "Saudi Arabia"),
    ("RSA", "Pretoria", om_row("Pretoria", -25.74486, 28.18783, country_code="ZA", country="South Africa",
                               population=1_619_438, feature_code="PPLC"), "South Africa"),
    ("PRC", "Beijing", om_row("Beijing", 39.9075, 116.39723, country_code="CN", country="China",
                              population=18_960_744, feature_code="PPLC"), "China"),
    *((words, "Kinshasa", om_row("Kinshasa", -4.32758, 15.31357, country_code="CD", country="DR Congo",
                                 population=16_000_000, feature_code="PPLC"), "DR Congo")
      for words in ("DRC", "the DRC", "DR Congo")),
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
    for user in (DENVER, None):
        far = await Geo(fetcher(web)).geocode("Holland", near=user)
        assert (far.name, far.instead_of) == ("Amsterdam", "Netherlands")
    town = await Geo(fetcher(web)).geocode("Lebanon", near=HARRISBURG)
    assert (town.name, town.region, town.instead_of) == ("Lebanon", "Pennsylvania", "")
    for user in (DENVER, None, replace(HARRISBURG, name="Philadelphia", lat=39.9523, lon=-75.1638)):
        country = await Geo(fetcher(web)).geocode("Lebanon", near=user)  # (from Philadelphia it is 120 km)
        assert (country.name, country.instead_of) == ("Beirut", "Lebanon")
    # A village of the name does not stand in for the country, however near it is.
    web = cities({"Lebanon": [OM_LEBANON, {**OM_LEBANON_PA, "population": 4_000}], "Beirut": [OM_BEIRUT]})
    assert (await Geo(fetcher(web)).geocode("Lebanon", near=HARRISBURG)).name == "Beirut"
    # Nor does a part of a city: Jamaica is one of New York.
    web = cities({"Jamaica": [om_row("Jamaica", 18.0, -77.0, country_code="JM", country="Jamaica", feature_code="PCLI",
                                     population=2_934_855),
                              om_row("Jamaica", 40.6915, -73.8057, admin1="New York", feature_code="PPLX",
                                     population=216_866)],
                  "Kingston": [om_row("Kingston", 17.997, -76.7936, country_code="JM", country="Jamaica",
                                      feature_code="PPLC", population=937_700)]})
    place = await Geo(fetcher(web)).geocode("Jamaica", near=NEW_YORK_PLACE)
    assert (place.name, place.instead_of) == ("Kingston", "Jamaica")


@pytest.mark.parametrize(("rows", "near", "found"), [
    ([OM_LEBANON_PA], HARRISBURG, True), ([OM_LEBANON, OM_LEBANON_PA], HARRISBURG, True),
    ([OM_LEBANON_PA], DENVER, False), ([OM_LEBANON_PA], None, False), ([OM_LEBANON], HARRISBURG, False),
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


@pytest.mark.parametrize("name, letters, label", [
    ("Oranjestad", "AW", "Oranjestad, Aruba"), ("Papeete", "PF", "Papeete, French Polynesia"),
    ("Hong Kong", "HK", "Hong Kong"), ("George Town", "KY", "George Town, Cayman Islands"),
    ("Palikir", "FM", "Palikir, Micronesia"), ("Nuuk", "GL", "Nuuk, Greenland"),
    ("Atlantis", "", "Atlantis"), ("Atlantis", "ZZ", "Atlantis, ZZ"),  # (no such land: nothing is made up)
])
async def test_a_land_open_meteo_gives_only_two_letters_for_is_called_by_its_name(name: str, letters: str,
                                                                                  label: str) -> None:
    """What a real PC showed: the rows of Aruba, Bermuda, Hong Kong and some forty lands more
    have a "country_code" and no "country"."""
    town = unnamed(om_row(name, 12.5, -70.0, country_code=letters, population=400_000, feature_code="PPLC"))
    place = await Geo(fetcher(cities({name: [town]}))).geocode(name)
    assert (place.label(), place.country_code) == (label, letters)


@pytest.mark.parametrize("words, name, letters", [
    ("Hamilton, Bermuda", "Hamilton", "BM"), ("Hamilton Bermuda", "Hamilton", "BM"),
    ("Hamilton, BM", "Hamilton", "BM"), ("George Town, the Cayman Islands", "George Town", "KY"),
    ("Charlotte Amalie, US Virgin Islands", "Charlotte Amalie", "VI"),
    ("Charlotte Amalie, U.S. Virgin Islands", "Charlotte Amalie", "VI"),
    ("Road Town, BVI", "Road Town", "VG"), ("Willemstad, Curacao", "Willemstad", "CW"),
])
async def test_a_town_is_found_by_the_name_of_a_land_that_has_none_in_the_rows(words: str, name: str,
                                                                              letters: str) -> None:
    """Open-Meteo has no row for the whole of the words, and lists the town of that name in
    Canada before the one that is meant."""
    canada = om_row(name, 43.25, -79.85, country_code="CA", country="Canada", admin1="Ontario", population=558_397)
    meant = unnamed(om_row(name, 32.29, -64.78, country_code=letters, population=902, feature_code="PPLC"))
    web = cities({name: [canada, meant]})
    place = await Geo(fetcher(web)).geocode(words)
    assert (place.name, place.country_code, place.lat) == (name, letters, 32.29)
    assert place.country == geo._UNNAMED[letters]
    assert not web.to("nominatim.openstreetmap.org")  # (nobody else had to be asked)


async def test_a_group_of_islands_is_answered_by_its_capital_under_the_names_people_use() -> None:
    capital = unnamed(om_row("Charlotte Amalie", 18.3419, -64.9307, country_code="VI", admin1="Saint Thomas Island",
                             timezone="America/St_Thomas", population=18_481, feature_code="PPLC"))
    for words in ("US Virgin Islands", "USVI", "Virgin Islands"):
        place = await Geo(fetcher(cities({"Charlotte Amalie": [capital]}))).geocode(words, country="US")
        assert (place.name, place.instead_of) == ("Charlotte Amalie", "U.S. Virgin Islands"), words
        assert geo.with_article(place.instead_of) == "The U.S. Virgin Islands"
    assert set(geo._UNNAMED) >= geo._US_TERRITORIES
    assert len(set(geo._UNNAMED.values())) == len(geo._UNNAMED)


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
    # (Wikipedia has no such article here. The map is asked once: its answer serves the question
    # of what the name means and the search that follows.)
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org", "nominatim.openstreetmap.org",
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
    # The middle of the box is not the user's place: it is the place to a tenth of a degree
    # (some 10 km). A map service that is told what is "nearby" needs no more than that.
    assert ((top + bottom) / 2, (left + right) / 2) == pytest.approx((41.9, -87.6), abs=1e-3)
    home = Place(name="1 Example Street", lat=41.94837, lon=-87.65531, kind="address")
    await Geo(fetcher(web)).geocode("2 Example Street", near=home)
    left, top, right, bottom = (float(n) for n in web.requests[2]["query"]["viewbox"].split(","))
    assert ((top + bottom) / 2, (left + right) / 2) == pytest.approx((41.9, -87.7), abs=1e-3)
    assert (web.requests[3]["query"]["lat"], web.requests[3]["query"]["lon"]) == ("41.95", "-87.66")  # (Photon: 1 km)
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
    # A row without a name, a street or a town goes by the start of its full name.
    point = {"lat": "41.9", "lon": "-87.6"}
    assert geo.nominatim_place({**point, "display_name": "Example  Pier , Lake Shore, Illinois"}).name == "Example Pier"
    for odd in (None, "row", {}, {"lat": "1", "lon": "x"}, {"lat": "0", "lon": "0", "name": "Null Island"}, point,
                {**point, "display_name": float("inf")}, {**point, "display_name": 91},
                {**point, "display_name": ["Example Pier"]}):
        assert geo.nominatim_place(odd) is None, odd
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
    # (Wikipedia was asked too, and has no article of the name.)
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org", "nominatim.openstreetmap.org",
                           "photon.komoot.io"]
    with pytest.raises(LiveError) as caught:
        await Geo(fetcher(web)).geocode(" , ")
    assert caught.value.kind == "notfound" and len(web.requests) == 4  # no words: nobody is asked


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
