"""Airports: the list of them, which one some words name (``oracle.live.airports``), and the
place that comes of it (``Geo._airport``). The internet here is ``tests.fakes_live.FakeNet``;
the points of the airports in its answers are a little off the ones in the list, so that a test
can tell where a place got its point from.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from oracle.live import airports, geo
from oracle.live.airports import Said
from oracle.live.geo import Geo, Place, haversine_km
from oracle.live.net import LiveError
from oracle.live.words import norm
from tests.fakes_live import (
    OM_CHICAGO,
    OM_PARIS,
    FakeNet,
    fetcher,
    nominatim_row,
    offline,
    om_row,
    wiki_page,
    wikipedia,
)

LOOP = Place(name="Chicago", lat=41.8781, lon=-87.6298, region="Illinois", country="United States", country_code="US",
             timezone="America/Chicago", source="open-meteo")
DALLAS = Place(name="Dallas", lat=32.7831, lon=-96.8067, region="Texas", country="United States", country_code="US")
NEW_YORK = Place(name="New York", lat=40.7143, lon=-74.006, region="New York", country="United States",
                 country_code="US")
LONDON = Place(name="London", lat=51.5085, lon=-0.1257, region="England", country="United Kingdom", country_code="GB")


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------


def test_every_airport_in_the_list_is_written_whole() -> None:
    lines = [line for part in airports._LIST.values() for line in part.split("\n") if line.strip()]
    fields = airports.listed()
    assert len(fields) == len(lines) >= 700  # (none is there twice, and none was skipped)
    assert all(len(country) == 2 and country.isupper() for country in airports._LIST)
    for code, airport in fields.items():
        assert len(code) == 3 and code.isalpha() and code.isupper() and code == airport.code
        assert -90 < airport.lat < 90 and -180 <= airport.lon <= 180 and (airport.lat, airport.lon) != (0, 0)
        assert 0 < airport.size < 150
        towns = [norm(town) for town in airport.towns]
        assert towns and all(towns) and len(set(towns)) == len(towns), code
        assert airport.name == airport.name.strip() and not airport.name.endswith("Airport"), code


def test_no_two_airports_stand_on_one_field() -> None:
    """(A code that was typed for another one would put two of them on the same spot.)"""
    fields = list(airports.listed().values())
    close = [(one.code, two.code) for i, one in enumerate(fields) for two in fields[i + 1:]
             if abs(one.lat - two.lat) < 0.2 and one.km(two.lat, two.lon) < 10]
    assert not close


@pytest.mark.parametrize(("code", "lat", "lon"), [
    ("ORD", 41.9786, -87.9048), ("JFK", 40.6398, -73.7787), ("LAX", 33.9425, -118.4081), ("LHR", 51.4706, -0.4619),
    ("CDG", 49.0097, 2.5478), ("HND", 35.5523, 139.7797), ("SYD", -33.9461, 151.1772), ("GRU", -23.4356, -46.4731),
    ("JNB", -26.1392, 28.246), ("DXB", 25.2528, 55.3644),
])
def test_the_points_are_where_the_airports_are(code: str, lat: float, lon: float) -> None:
    assert airports.listed()[code].km(lat, lon) < 2


def test_other_names_are_names_of_airports_in_the_list_and_of_one_each() -> None:
    """Every other name, said with "airport", is the one it stands under, or a town that it is
    the airport of ("Ezeiza airport")."""
    said: dict[str, str] = {}
    for code, names in airports._ALSO.items():
        assert code in airports.listed()
        for name in names.split("|"):
            bare = name.rstrip("*~")
            assert said.setdefault(norm(bare), code) == code, bare
            found = airports.read(f"{bare} airport")
            assert found == Said(code) or airports.listed()[code].serves({norm(found.town)}), bare


def test_an_airport_is_known_by_the_name_an_answer_gives_it() -> None:
    """What a tool wrote can be asked about again: "O'Hare International Airport (ORD)", with its
    town, state and country, and with a terminal."""
    for code, airport in airports.listed().items():
        assert airport.title.endswith(f"Airport ({code})") or airports._SAYS_IT.search(airport.name)
        assert airports.read(airport.title) == Said(code), airport.title
        place = Place(name=airport.title, lat=airport.lat, lon=airport.lon, locality=airport.towns[0],
                      region="Some State", country="Some Country")
        assert airports.read(place.label()) == Said(code), place.label()
    assert airports.read("O'Hare International Airport (ORD), Terminal 5, Chicago, Illinois, United States") \
        == Said("ORD", terminal="Terminal 5")


def test_the_title_says_airport_once() -> None:
    fields = airports.listed()
    assert fields["ORD"].title == "O'Hare International Airport (ORD)"
    assert fields["DAL"].title == "Dallas Love Field (DAL)"
    assert fields["PWM"].title == "Portland International Jetport (PWM)"


# ---------------------------------------------------------------------------
# Which airport some words name
# ---------------------------------------------------------------------------

OWN, NEAREST = Said(), Said(nearest=True)


def of(town: str, rest: str = "", **more: Any) -> Said:
    return Said(town=town, rest=rest, **more)


def closest(town: str, rest: str = "") -> Said:
    return Said(town=town, rest=rest, nearest=True, close=True)


@pytest.mark.parametrize(("words", "said"), [
    # By its name, however much of it is said, and by its code when somebody says "airport".
    ("O'Hare", Said("ORD")), ("O’Hare", Said("ORD")), ("ohare", Said("ORD")), ("o'hare airport", Said("ORD")),
    ("O'Hare Int'l Airport", Said("ORD")), ("Chicago O'Hare International Airport", Said("ORD")),
    ("O'Hare International Airport, 10000 W Balmoral Ave, Chicago, IL 60666", Said("ORD")),
    ("ord airport", Said("ORD")), ("airport ORD", Said("ORD")), ("Chicago ORD", Said("ORD")),
    ("Chicago (ORD)", Said("ORD")), ("(ORD)", Said("ORD")), ("ORD - Chicago O'Hare International Airport", Said("ORD")),
    ("Chicago, O'Hare", Said("ORD")), ("O'Hare, Chicago", Said("ORD")), ("Chicago airport O'Hare", Said("ORD")),
    ("jfk airport new york", Said("JFK")), ("NYC JFK", Said("JFK")), ("JFK, New York", Said("JFK")),
    ("JFK airport, Queens, NY 11430", Said("JFK")), ("Kennedy airport", Said("JFK")),
    ("John F. Kennedy International Airport", Said("JFK")), ("La Guardia airport", Said("LGA")),
    ("Newark Liberty", Said("EWR")), ("London Heathrow", Said("LHR")), ("Heathrow London", Said("LHR")),
    ("Paris CDG", Said("CDG")), ("Roissy", Said("CDG")), ("Aéroport de Paris-Charles de Gaulle", Said("CDG")),
    ("Aéroport d'Orly", Said("ORY")), ("Paris (Orly)", Said("ORY")), ("Dallas Love Field", Said("DAL")),
    ("Love Field airport", Said("DAL")), ("Albuquerque Sunport", Said("ABQ")), ("San Francisco International", Said("SFO")),
    ("Austin–Bergstrom International Airport", Said("AUS")), ("Dulles", Said("IAD")), ("Washington National Airport", Said("DCA")),
    ("Logan airport Boston", Said("BOS")), ("Billings Logan International Airport", Said("BIL")),
    ("Hartsfield–Jackson Atlanta International Airport", Said("ATL")), ("Dallas/Fort Worth International Airport", Said("DFW")),
    ("Singapore Changi Airport (SIN)", Said("SIN")), ("Amsterdam airport Schiphol", Said("AMS")),
    ("luchthaven Schiphol", Said("AMS")), ("Flughafen Köln/Bonn", Said("CGN")), ("aeroporto Malpensa", Said("MXP")),
    ("Aeropuerto Internacional Benito Juárez", Said("MEX")), ("Kansas City International Airport", Said("MCI")),
    ("Salt Lake City International Airport", Said("SLC")), ("London City Airport", Said("LCY")),
    ("Portland International Airport (PDX)", Said("PDX")), ("Portland (PWM)", Said("PWM")),
    ("Portland International Jetport", Said("PWM")), ("Las Vegas airport (LAS)", Said("LAS")), ("McCarran", Said("LAS")),
    ("Ontario International Airport", Said("ONT")), ("Southwest Florida International", Said("RSW")),
    ("East Midlands airport", Said("EMA")), ("Leonardo da Vinci, Rome", Said("FCO")), ("Harry Reid", Said("LAS")),
    ("Shanghai Pudong International Airport", Said("PVG")), ("Rotterdam The Hague Airport", Said("RTM")),
    ("Eagle County Regional airport", Said("EGE")), ("JFK International", Said("JFK")),
    ("Chicago, O'Hare airport", Said("ORD")), ("Kennedy Airport (NYC)", Said("JFK")), ("Logan Boston", Said("BOS")),
    ("Kennedy airport New York", Said("JFK")), ("New York Kennedy airport", Said("JFK")),
    # With words behind it that have to fit the place.
    ("Heathrow, Florida", Said("LHR", rest="Florida")), ("Dulles, Virginia", Said("IAD", rest="Virginia")),
    ("London Heathrow Airport, UK", Said("LHR", rest="UK")), ("Logan, Utah", Said("BOS", rest="Utah")),
    # A name that only the people around there use by itself.
    ("Midway", Said("MDW", local=True)), ("Logan", Said("BOS", local=True)), ("Hobby", Said("HOU", local=True)),
    ("Midway, Chicago", Said("MDW")), ("Midway airport", Said("MDW")),
    # The one of a town.
    ("Chicago airport", of("Chicago")), ("Chicago's airport", of("Chicago")), ("airport in Chicago", of("Chicago")),
    ("the Chicago airport", of("Chicago")), ("airport, Chicago", of("Chicago")), ("Chicago, airport", of("Chicago")),
    ("Chicago international airport", of("Chicago")), ("main airport in London", of("London")),
    ("London's main airport", of("London")), ("London International Airport", of("London")),
    ("Chicago airport near me", of("Chicago")), ("Denver airport", of("Denver")), ("Austin airport", of("Austin")),
    ("Portland International Airport", of("Portland")), ("Portland, Maine airport", of("Portland", "Maine")),
    ("Portland airport, Maine", of("Portland", "Maine")), ("airport in Portland, Maine", of("Portland", "Maine")),
    ("New York City airport", of("New York City")), ("Mexico City airport", of("Mexico City")),
    ("Flughafen München", of("München")), ("Flughafen Wien", of("Wien")), ("aeropuerto de Barcelona", of("Barcelona")),
    ("aeroporto di Venezia", of("Venezia")), ("aéroport de Nice", of("Nice")), ("GOA airport", of("GOA")),
    ("St. John's airport", of("St. John's")), ("Orange County airport", of("Orange County")),
    ("Newark airport", of("Newark")), ("Muskegon airport", of("Muskegon")), ("Ontario airport", of("Ontario")),
    ("airport for Disney World", of("Disney World")), ("Chicago airports", of("Chicago")),
    ("airports in London", of("London")), ("busiest airport in Texas", of("Texas")),
    ("largest airport in Germany", of("Germany")), ("the biggest airport in Chicago", of("Chicago")),
    ("Big Bear airport", of("Big Bear")), ("Chicago airport hotel", of("Chicago", "hotel")),
    ("airport, Marfa", of("Marfa")), ("London airport (ONT)", of("London")),
    ("The Hague airport", of("The Hague")), ("airport in the Hague", of("the Hague")), ("The Dalles airport", of("The Dalles")),
    # One near a place.
    ("nearest airport to Boulder, Colorado", closest("Boulder", "Colorado")),
    ("closest international airport to Aspen", closest("Aspen")), ("airport nearest to Boulder", closest("Boulder")),
    ("nearest airport to the Grand Canyon", closest("Grand Canyon")), ("Tokyo's nearest airport", closest("Tokyo")),
    ("airport near Yellowstone", of("Yellowstone", close=True)),
    # The user's own.
    ("the airport", OWN), ("Airport", OWN), ("my airport", OWN), ("airport near me", OWN), ("airports near me", OWN),
    ("local airport", OWN), ("a small local airport", OWN), ("the main airport", OWN), ("international airport", OWN),
    ("the municipal airport", OWN),
    ("nearest airport", NEAREST), ("closest airport to me", NEAREST), ("airport nearest to me", NEAREST),
    ("the closest airport to my house", NEAREST), ("the nearest international airport", NEAREST),
])
def test_which_airport_some_words_name(words: str, said: Said) -> None:
    assert airports.read(words) == said


@pytest.mark.parametrize("words", [
    "Airport Road", "Airport Rd, Chicago", "airport parking", "airport hotel", "Airport City", "O'Hare Hilton",
    "Heathrow Express", "Chicago", "Paris", "Central Park", "Portland", "Ontario", "Las Vegas", "Newark", "London City",
    "East Midlands", "Shanghai Pudong", "Southwest Florida", "Marriott International", "Union Station", "", "   ", ",",
    "()", "Boeing Field", "Wright field", "99 airport", "airport in 99", "hotel, LaGuardia", "Paris, LaGuardia airport",
    # Three letters by themselves can stand for much else, and the ones in brackets for a province.
    "LAX", "JFK", "SAN Diego", "SFO, California", "London (ONT)", "Vancouver (CAN)",
])
def test_words_about_something_else_name_no_airport(words: str) -> None:
    assert airports.read(words) is None


@pytest.mark.parametrize(("words", "said"), [
    ("JFK Terminal 4", Said("JFK", terminal="Terminal 4")), ("Terminal 4, JFK airport", Said("JFK", terminal="Terminal 4")),
    ("T4 JFK", Said("JFK", terminal="Terminal 4")), ("LAX T4", Said("LAX", terminal="Terminal 4")),
    ("Kennedy Terminal 4", Said("JFK", terminal="Terminal 4")), ("Heathrow T5", Said("LHR", terminal="Terminal 5")),
    ("O'Hare Terminal 5, Chicago", Said("ORD", terminal="Terminal 5")),
    ("Logan Terminal B", Said("BOS", terminal="Terminal B")), ("terminal b at Logan", Said("BOS", terminal="Terminal B")),
    ("Terminal B at Boston Logan", Said("BOS", terminal="Terminal B")), ("CDG Terminal 2E", Said("CDG", terminal="Terminal 2E")),
    ("Terminal 2 E, CDG", Said("CDG", terminal="Terminal 2E")), ("Gatwick South Terminal", Said("LGW", terminal="South Terminal")),
    ("Gatwick airport north terminal", Said("LGW", terminal="North Terminal")),
    ("Chicago airport terminal 5", of("Chicago", terminal="Terminal 5")),
    ("Terminal B of Newark airport", of("Newark", terminal="Terminal B")),
    ("Terminal 2 of the airport", Said(terminal="Terminal 2")),
    # A concourse is behind the door of the terminal, and these say no more than that somebody travels.
    ("ATL Concourse B", Said("ATL")), ("JFK departures", Said("JFK")), ("Heathrow arrivals", Said("LHR")),
    ("Dulles main terminal", Said("IAD")), ("Midway terminal", Said("MDW")), ("O'Hare international terminal", Said("ORD")),
    ("Kennedy airport Terminal 4 departures (JFK)", Said("JFK", terminal="Terminal 4")),
    ("Denver airport terminal", of("Denver")), ("the airport terminal", OWN), ("airport departures", OWN),
])
def test_the_terminal_that_was_named_with_an_airport(words: str, said: Said) -> None:
    assert airports.read(words) == said


@pytest.mark.parametrize("words", [
    "Terminal 5", "Terminal 5, New York", "Terminal 1 in Chicago", "Terminal", "arrivals", "Departures", "T5",
    "Model T4", "South Terminal", "Grand Central Terminal", "Port Authority Bus Terminal", "bus terminal",
    "Port Everglades Terminal 4", "Cruise Terminal 3 Miami", "Miami cruise terminal", "Oakland ferry terminal",
    "Kennedy ferry terminal", "Douglas terminal", "Long Beach terminal", "Newark terminal",
])
def test_a_terminal_for_ships_buses_or_trains_is_no_airport(words: str) -> None:
    assert airports.read(words) is None


def test_words_that_no_airport_has_are_not_taken_apart_for_long(monkeypatch: pytest.MonkeyPatch) -> None:
    """A model can repeat itself without end, and every terminal and code that is taken off the
    words is one more way to read the rest."""
    assert airports.read("the nearest " * 16 + "airport") == NEAREST  # (199 characters)
    assert airports.read("the nearest " * 17 + "airport") is None
    times, read = [], airports.read
    monkeypatch.setattr(airports, "read", lambda words, **more: times.append(words) or read(words, **more))
    airports.read("CDG Heathrow big (JFK) Heathrow T4 [LHR] (JFK) Heathrow terminal 1 arrivals terminal 1 T4 arrivals")
    assert 1 < len(times) <= 100  # (1,500 without a limit)


# ---------------------------------------------------------------------------
# The airports around a point
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("lat", "lon", "first"), [
    (41.8781, -87.6298, ["ORD", "MDW"]),  # Chicago: Midway is nearer
    (32.7831, -96.8067, ["DFW", "DAL"]),
    (48.8566, 2.3522, ["CDG", "ORY"]),
    (40.7143, -74.006, ["JFK", "EWR", "LGA"]),
    (43.0389, -87.9065, ["MKE", "ORD"]),  # Milwaukee has its own
    (40.015, -105.2705, ["DEN"]),  # Boulder has none
])
def test_the_airport_that_most_people_use_comes_first(lat: float, lon: float, first: list[str]) -> None:
    around = airports.around(lat, lon)
    assert [airport.code for airport, _ in around[:len(first)]] == first
    assert all(km <= airports.REACH_KM and km == pytest.approx(haversine_km(lat, lon, airport.lat, airport.lon), abs=0.5)
               for airport, km in around)


def test_where_no_airport_is_within_reach_a_wider_look_finds_one() -> None:
    marfa = (30.3094, -104.0206)
    assert airports.around(*marfa) == []
    assert {"MAF", "ELP"} <= {airport.code for airport, _ in airports.around(*marfa, 300)}
    assert airports.around(-40.0, -130.0, geo.LONG_WAY_KM) == []  # (the South Pacific)


def test_how_strongly_an_airport_draws_people() -> None:
    fields = airports.listed()
    large, small = replace(fields["ORD"], size=80.0), replace(fields["MDW"], size=20.0)
    assert airports.drawn(large, 60) == airports.drawn(small, 30)  # (a quarter of the passengers, at half the way)
    assert airports.drawn(small, 5) == airports.drawn(small, airports.FLOOR_KM)  # (nobody minds which one is nearer)
    assert airports.drawn(large, 25) > airports.drawn(small, 14)


# ---------------------------------------------------------------------------
# The place that comes of it
# ---------------------------------------------------------------------------

STATES = {"ORD": "Illinois", "MDW": "Illinois", "JFK": "New York", "EWR": "New Jersey", "LGA": "New York",
          "AUS": "Texas", "DFW": "Texas", "DAL": "Texas", "PWM": "Maine", "PDX": "Oregon", "IAD": "Virginia",
          "ONT": "California", "BTV": "Vermont", "MAF": "Texas", "DEN": "Colorado", "LAX": "California",
          "SBA": "California", "LHR": "England", "FRA": "Hesse", "VIE": "Lower Austria", "BOS": "Massachusetts",
          "MHT": "New Hampshire", "MSP": "Minnesota", "YYZ": "Ontario"}
OFF = 0.004  # how far the points in the answers are off the ones in the list (about 450 m)


def listed_there(code: str, **more: Any) -> dict[str, Any]:
    """Open-Meteo's row for an airport, which it has under the code."""
    airport = airports.listed()[code]
    land = {"US": "United States", "GB": "United Kingdom", "DE": "Germany", "AT": "Austria", "FR": "France",
            "JP": "Japan", "CA": "Canada", "CL": "Chile", "MX": "Mexico", "GR": "Greece"}
    return {**om_row(f"{airport.name} Airport", airport.lat + OFF, airport.lon, admin1=STATES.get(code, ""),
                     country_code=airport.country, country=land[airport.country], feature_code="AIRP"), **more}


def on_the_map(code: str, name: str, lat: float, lon: float, *, state: str = "", importance: float = 0.4,
               sort: str = "aerodrome", **names: str) -> dict[str, Any]:
    """An airfield as OpenStreetMap's search has it."""
    details = {"name": name, **({"iata": code} if code else {}), **names}
    return nominatim_row(name, lat, lon, category="aeroway", sort=sort, importance=importance, namedetails=details,
                         address={"aeroway": name, "state": state, "country": "United States", "country_code": "us"})


def world(*codes: str, towns: dict[str, list[dict]] | None = None, osm: Any = (), wiki: Any = None) -> FakeNet:
    """An internet where Open-Meteo knows these airports by their codes and these towns by their
    names; ``osm``: what OpenStreetMap's search answers; ``wiki``: the articles (none: no answer)."""
    web = FakeNet().on(geo.OPEN_METEO_GEOCODE, {"generationtime_ms": 0.4})
    for name, rows in {**{code: [listed_there(code)] for code in codes}, **(towns or {})}.items():
        web.on(geo.OPEN_METEO_GEOCODE, {"results": rows}, name=name)
    web.on(geo.NOMINATIM_SEARCH, list(osm) if isinstance(osm, (list, tuple)) else osm)
    return web.on(geo.WIKIPEDIA_API, wiki if wiki is not None else offline)


def asked(web: FakeNet) -> list[str]:
    """The names that Open-Meteo and OpenStreetMap were asked for, in order."""
    return [r["query"].get("name") or f"map: {r['query'].get('q')}" for r in web.requests
            if r["host"] in ("geocoding-api.open-meteo.com", "nominatim.openstreetmap.org")]


def code_of(place: Place) -> str:
    said = airports.read(place.name)
    return said.code if said is not None else place.name


async def test_an_airport_by_its_name_has_its_point_state_and_time_zone() -> None:
    web = world("ORD")
    place = await Geo(fetcher(web)).geocode("O'Hare", near=LOOP, country="US")
    assert place == Place(name="O'Hare International Airport (ORD)", lat=41.979 + OFF, lon=-87.905, locality="Chicago",
                          region="Illinois", country="United States", country_code="US", timezone="America/Chicago",
                          kind="airport", source="open-meteo")
    assert place.label() == "O'Hare International Airport (ORD), Chicago, Illinois, United States"
    assert (place.town(), place.kind in geo.SPOTS) == ("Chicago", True)
    assert asked(web) == ["ORD"] and web.hosts() == ["geocoding-api.open-meteo.com"]  # (nobody else is needed)


async def test_an_airport_open_meteo_has_not_by_its_code_is_found_on_the_map() -> None:
    """Boston's and Las Vegas' are two of those (seen in December 2026)."""
    logan = on_the_map("BOS", "Logan International Airport", 42.3657, -71.0104, state="Massachusetts")
    hotel = on_the_map("", "BOS Hotel", 42.36, -71.05, sort="hotel")
    far = on_the_map("BOS", "Boswell Field", 35.0, -90.0)  # (the code of nothing there, whatever the map says)
    web = world(osm=[hotel, far, logan])
    place = await Geo(fetcher(web)).geocode("Logan airport", near=DALLAS, country="US")
    assert (place.name, place.lat, place.region, place.source) \
        == ("Logan International Airport (BOS)", 42.3657, "Massachusetts", "nominatim")
    assert asked(web) == ["BOS", "map: BOS"]


async def test_a_town_under_an_airports_code_is_not_the_airport() -> None:
    """"MEX" is a name of Mexico City as well, whose centre is 6 km from the airport."""
    town = om_row("Mexico City", 19.4285, -99.1277, country_code="MX", country="Mexico", admin1="Mexico City",
                  timezone="America/Mexico_City", population=12_294_193, feature_code="PPLC")
    web = world().on(geo.OPEN_METEO_GEOCODE, {"results": [town, listed_there("MEX")]}, name="MEX")
    place = await Geo(fetcher(web)).geocode("Mexico City airport (MEX)", near=LOOP, country="US")
    assert (code_of(place), place.lat) == ("MEX", airports.listed()["MEX"].lat + OFF)


@pytest.mark.parametrize("answer", [(), offline])
async def test_where_nobody_has_it_the_point_in_the_list_is_used(answer: Any) -> None:
    web = world(osm=answer)
    # Under the code there can be something else altogether: an airstrip on another continent.
    strip = om_row("Lasa Airstrip", -17.4, -66.2, country_code="BO", country="Bolivia", feature_code="AIRP")
    web.on(geo.OPEN_METEO_GEOCODE, {"results": [strip]}, name="LAS")
    place = await Geo(fetcher(web)).geocode("Las Vegas airport (LAS)", near=DALLAS, country="US")
    listed = airports.listed()["LAS"]
    assert (place.name, place.lat, place.lon) == (listed.title, listed.lat, listed.lon)
    # Its country's name is known when it is the user's own; its state and its time zone nobody said.
    assert place.label() == "Harry Reid International Airport (LAS), Las Vegas, United States"
    assert (place.country_code, place.region, place.timezone) == ("US", "", "")
    abroad = await Geo(fetcher(web)).geocode("Las Vegas airport (LAS)", near=LONDON, country="GB")
    assert abroad.label() == "Harry Reid International Airport (LAS), Las Vegas, US"
    town = om_row("Las Vegas", 36.175, -115.1372, admin1="Nevada", timezone="America/Los_Angeles", population=641_903)
    web.on(geo.OPEN_METEO_GEOCODE, {"results": [town]}, name="Las Vegas")
    known = await Geo(fetcher(web)).geocode("Las Vegas airport", near=LONDON, country="GB")
    assert known.label() == "Harry Reid International Airport (LAS), Las Vegas, United States"  # (as its town says)


async def test_with_nobody_to_ask_an_airport_is_still_found() -> None:
    web = FakeNet().on("https://", offline)
    finder = Geo(fetcher(web))
    place = await finder.geocode("the airport", near=LOOP)
    assert (code_of(place), place.lat) == ("ORD", airports.listed()["ORD"].lat)
    # Of two that have the name it is the one that draws the user more: 160 km away, or the larger one.
    boston = replace(LOOP, name="Boston", lat=42.3584, lon=-71.0598, region="Massachusetts")
    for near, code in ((boston, "PWM"), (LOOP, "PDX"), (None, "PDX")):
        assert code_of(await finder.geocode("Portland airport", near=near)) == code


async def test_a_state_is_told_only_where_it_is_part_of_a_towns_name() -> None:
    """Vienna's airport stands in Lower Austria, and nobody would say so."""
    vienna = await Geo(fetcher(world("VIE"))).geocode("Vienna airport (VIE)", near=LOOP)
    assert vienna.label() == "Vienna International Airport (VIE), Vienna, Austria"


@pytest.mark.parametrize(("words", "near", "code", "others"), [
    ("the airport", LOOP, "ORD", ["MDW"]), ("airport near me", LOOP, "ORD", ["MDW"]),
    ("nearest airport", LOOP, "MDW", ["ORD"]),  # (the nearest one was asked for: the large one is still named)
    ("the airport", DALLAS, "DFW", ["DAL"]), ("closest airport to me", DALLAS, "DAL", ["DFW"]),
    ("the airport", NEW_YORK, "JFK", ["EWR", "LGA"]),
    ("the airport", replace(LOOP, name="Evanston", lat=42.0411, lon=-87.6901), "ORD", ["MDW"]),
    # A town with one of its own: that one, and the much larger one next door is named.
    ("the airport", replace(LOOP, name="Santa Barbara", lat=34.4208, lon=-119.6982, region="California"), "SBA", ["LAX"]),
    # Out in the country the nearest one has to do, 250 km away.
    ("the airport", replace(LOOP, name="Marfa", lat=30.3094, lon=-104.0206, region="Texas"), "MAF", []),
])
async def test_the_users_own_airport(words: str, near: Place, code: str, others: list[str]) -> None:
    web = world("ORD", "MDW", "DFW", "DAL", "JFK", "SBA", "MAF")
    place = await Geo(fetcher(web)).geocode(words, near=near, country="US")
    assert (code_of(place), [airports.read(other).code for other in place.others]) == (code, others)
    assert asked(web) == [code]  # (which one it is, the list knows: only its point is asked for)


async def test_nobody_knows_the_airport_of_somebody_who_is_nowhere() -> None:
    web = world("ORD")
    for near in (None, replace(LOOP, lat=-40.0, lon=-130.0, country_code="")):
        with pytest.raises(LiveError) as failed:
            await Geo(fetcher(web)).geocode("the airport", near=near)
        assert failed.value.kind == "notfound"
        if near is None:
            assert not web.requests  # (there is nothing to ask anybody about)


OM_AUSTIN = om_row("Austin", 30.2672, -97.7431, admin1="Texas", population=931_830)
OM_PORTLANDS = [om_row("Portland", 45.5234, -122.6762, admin1="Oregon", population=652_503, id=1),
                om_row("Portland", 43.6615, -70.2553, admin1="Maine", population=66_881, id=2)]
OM_DENVER = om_row("Denver", 39.7392, -104.9847, admin1="Colorado", population=715_522, feature_code="PPLA")
OM_TOKYO = om_row("Tokyo", 35.6895, 139.6917, country_code="JP", country="Japan", timezone="Asia/Tokyo",
                  population=9_733_276, feature_code="PPLC")
OM_BOULDER = om_row("Boulder", 40.015, -105.2705, admin1="Colorado", population=103_166)
OM_LONDON = om_row("London", 51.5085, -0.1257, country_code="GB", country="United Kingdom", admin1="England",
                   timezone="Europe/London", population=8_961_989, feature_code="PPLC")
OM_MANCHESTERS = [om_row("Manchester", 53.4809, -2.2374, country_code="GB", country="United Kingdom",
                         admin1="England", timezone="Europe/London", population=395_515, feature_code="PPLA2", id=1),
                  om_row("Manchester", 42.9956, -71.4548, admin1="New Hampshire", population=110_229, id=2)]
OM_TORONTO = om_row("Toronto", 43.7064, -79.3986, country_code="CA", country="Canada", admin1="Ontario",
                    timezone="America/Toronto", population=2_600_000, feature_code="PPLA")
OM_ONTARIO = om_row("Ontario", 34.0633, -117.6509, admin1="California", population=175_265)
OM_SANTIAGO = om_row("Santiago", -33.4569, -70.6483, country_code="CL", country="Chile",
                     admin1="Santiago Metropolitan", timezone="America/Santiago", population=4_837_295,
                     feature_code="PPLC")


@pytest.mark.parametrize(("words", "near", "code", "others"), [
    ("Chicago airport", DALLAS, "ORD", ["MDW"]), ("airport in Chicago", LOOP, "ORD", ["MDW"]),
    ("Austin airport", LOOP, "AUS", []),  # (to Open-Meteo that is an airstrip in Nevada)
    ("Portland, Maine airport", LOOP, "PWM", []), ("Portland airport, Maine", LOOP, "PWM", []),
    ("Portland airport", LOOP, "PDX", []), ("Portland airport", replace(LOOP, lat=42.36, lon=-71.06), "PWM", []),
    ("nearest airport to Boulder", LOOP, "DEN", []), ("airport near Boulder", LOOP, "DEN", []),
    ("Tokyo airport", LOOP, "HND", ["NRT"]),  # (60 km out, and Tokyo's all the same)
    ("London airport", LOOP, "LHR", ["LGW", "STN"]),  # (Luton, City and Southend draw far fewer people)
    ("Santiago airport", LOOP, "SCL", []),
    # Boston's is larger and 70 km away, but nobody asked for that one.
    ("Manchester airport", replace(LOOP, name="Boston", lat=42.3584, lon=-71.0598), "MHT", []),
])
async def test_the_airport_of_a_town(words: str, near: Place, code: str, others: list[str]) -> None:
    web = world("ORD", "AUS", "PDX", "PWM", "DEN", "HND", "LHR", "SCL", "MHT", wiki=wikipedia(), towns={
        "Tokyo": [OM_TOKYO], "Chicago": [OM_CHICAGO], "Austin": [OM_AUSTIN], "Portland": OM_PORTLANDS,
        "Portland, Maine": OM_PORTLANDS, "Boulder": [OM_BOULDER], "Denver": [OM_DENVER], "London": [OM_LONDON],
        "Santiago": [OM_SANTIAGO], "Manchester": OM_MANCHESTERS})
    # (An airfield in Boulder: one near Boulder was asked for, and that has to be one to fly from.)
    web.on(geo.NOMINATIM_SEARCH, [on_the_map("BDU", "Boulder Municipal Airport", 40.0394, -105.2258,
                                             state="Colorado", importance=0.3)], q="Boulder airport")
    place = await Geo(fetcher(web)).geocode(words, near=near, country="US")
    assert (code_of(place), [airports.read(other).code for other in place.others]) == (code, others)


async def test_the_words_behind_an_airports_name_have_to_fit_it() -> None:
    town = om_row("Heathrow", 28.7667, -81.3718, admin1="Florida", timezone="America/New_York", population=5_896)
    web = world("LHR", "IAD", towns={"Heathrow, Florida": [town], "Heathrow": [town]}, wiki=wikipedia())
    finder = Geo(fetcher(web))
    assert code_of(await finder.geocode("Heathrow", near=LOOP)) == "LHR"
    assert code_of(await finder.geocode("Heathrow, UK", near=LOOP)) == "LHR"
    florida = await finder.geocode("Heathrow, Florida", near=LOOP)
    assert (florida.name, florida.region, florida.kind) == ("Heathrow", "Florida", "city")
    assert code_of(await finder.geocode("Dulles, Virginia", near=LOOP)) == "IAD"


async def test_a_name_that_only_people_around_there_use() -> None:
    """"Midway" is the airport in Chicago, and from anywhere else a name like any other."""
    midway = om_row("Midway", 31.9168, -102.2288, admin1="Texas", population=3_000)
    web = world("MDW", towns={"Midway": [midway]}, wiki=wikipedia())
    assert code_of(await Geo(fetcher(web)).geocode("Midway", near=LOOP, country="US")) == "MDW"
    st_louis = replace(LOOP, name="St. Louis", lat=38.6273, lon=-90.1979, region="Missouri")
    for near in (DALLAS, st_louis):
        assert (await Geo(fetcher(web)).geocode("Midway", near=near, country="US")).kind == "city"
    assert (await Geo(fetcher(web)).geocode("Midway")).kind == "city"
    assert code_of(await Geo(fetcher(web)).geocode("Midway airport", near=DALLAS, country="US")) == "MDW"


OM_MUSKEGON = om_row("Muskegon", 43.2342, -86.2484, admin1="Michigan", timezone="America/Detroit", population=38_309)
MUSKEGON_FIELD = on_the_map("MKG", "Muskegon County Airport", 43.1695, -86.2382, state="Michigan", importance=0.25)


async def test_an_airport_that_is_not_in_the_list_is_looked_for_on_the_map() -> None:
    strip = on_the_map("", "Muskegon Airport Strip", 43.2, -86.3, importance=0.05)
    street = on_the_map("", "Muskegon Airport Road", 43.17, -86.23, sort="service", importance=0.5)
    elsewhere = on_the_map("", "Muskegon Airport", 35.0, -96.0, importance=0.6)
    web = world(towns={"Muskegon": [OM_MUSKEGON]}, osm=[street, elsewhere, strip, MUSKEGON_FIELD], wiki=wikipedia())
    place = await Geo(fetcher(web)).geocode("Muskegon airport", near=LOOP, country="US")
    assert (place.name, place.kind, place.source) == ("Muskegon County Airport", "airport", "nominatim")
    assert [airports.read(other).code for other in place.others] == ["GRR"]  # (the one airliners fly to)
    assert asked(web)[-1] == "map: Muskegon airport"
    # A strip that the map finds because it is in Muskegon County is not the airport of Muskegon.
    web = world("GRR", towns={"Muskegon": [OM_MUSKEGON]}, osm=[on_the_map("", "Jablonski Airport", 43.3, -86.1)],
                wiki=wikipedia())
    assert code_of(await Geo(fetcher(web)).geocode("Muskegon airport", near=LOOP, country="US")) == "GRR"


async def test_an_airport_goes_by_every_name_the_map_has_for_it() -> None:
    town = om_row("Grand Island", 40.925, -98.342, admin1="Nebraska", population=51_267)
    field = on_the_map("GRI", "Central Nebraska Regional Airport", 40.9675, -98.3096, state="Nebraska",
                       alt_name="Grand Island Airport")
    web = world(towns={"Grand Island": [town]}, osm=[field], wiki=wikipedia())
    place = await Geo(fetcher(web)).geocode("Grand Island airport", near=LOOP, country="US")
    assert (place.name, place.lat) == ("Central Nebraska Regional Airport", 40.9675)


async def test_a_towns_own_airfield_goes_before_a_large_airport_of_the_name_elsewhere() -> None:
    """From Atlanta "Athens" is the town in Georgia, and "Athens airport" is not the one of Greece."""
    towns = [om_row("Athens", 37.9838, 23.7278, country_code="GR", country="Greece", admin1="Attica",
                    timezone="Europe/Athens", population=664_046, feature_code="PPLC", id=1),
             om_row("Athens", 33.9609, -83.3779, admin1="Georgia", population=122_604, id=2)]
    field = on_the_map("AHN", "Athens Ben Epps Airport", 33.9486, -83.3264, state="Georgia")
    web = world("ATH", towns={"Athens": towns}, osm=[field], wiki=wikipedia())
    atlanta = replace(LOOP, name="Atlanta", lat=33.749, lon=-84.388, region="Georgia")
    place = await Geo(fetcher(web)).geocode("Athens airport", near=atlanta, country="US")
    assert (place.name, place.others) == ("Athens Ben Epps Airport", ("Hartsfield-Jackson Atlanta International Airport (ATL)",))
    assert code_of(await Geo(fetcher(web)).geocode("Athens airport", near=LONDON, country="GB")) == "ATH"


@pytest.mark.parametrize("answer", [(), offline])
async def test_without_one_on_the_map_the_towns_airport_is_the_one_people_there_use(answer: Any) -> None:
    web = world("GRR", towns={"Muskegon": [OM_MUSKEGON]}, osm=answer, wiki=wikipedia())
    web.on(geo.OPEN_METEO_GEOCODE, {"results": [listed_there("GRR")]}, name="GRR")
    place = await Geo(fetcher(web)).geocode("Muskegon airport", near=LOOP, country="US")
    assert code_of(place) == "GRR"


async def test_an_airport_with_a_name_of_its_own_that_the_map_has() -> None:
    field = on_the_map("LCK", "Rickenbacker International Airport", 39.8138, -82.9278, state="Ohio", importance=0.35)
    web = world(osm=[field], wiki=wikipedia())
    place = await Geo(fetcher(web)).geocode("Rickenbacker airport", near=LOOP, country="US")
    assert (place.name, place.kind, place.lat) == ("Rickenbacker International Airport", "airport", 39.8138)
    assert "map: Rickenbacker airport" not in asked(web)  # (it was found by its name already)


async def test_an_area_that_people_have_a_name_for_has_an_airport_too() -> None:
    twins = wiki_page("Minneapolis–Saint Paul", 44.95, -93.2, sort="city", about="Metropolitan area in Minnesota",
                      country="US")
    web = world("MSP", wiki=wikipedia(twins, leads={"Twin Cities": "Minneapolis–Saint Paul"}))
    assert code_of(await Geo(fetcher(web)).geocode("Twin Cities airport", near=LOOP, country="US")) == "MSP"
    assert "map: Twin Cities airport" not in asked(web)  # (the list has it by that name)


async def test_the_airport_of_a_name_goes_before_the_town_when_the_town_has_none() -> None:
    """The largest Burlington is in North Carolina and has no airline flights; "Burlington
    airport" is the one in Vermont."""
    towns = [om_row("Burlington", 36.0957, -79.4378, admin1="North Carolina", population=52_472, id=1),
             om_row("Burlington", 44.4759, -73.2121, admin1="Vermont", population=42_452, id=2)]
    web = world("BTV", towns={"Burlington": towns}, wiki=wikipedia())
    assert code_of(await Geo(fetcher(web)).geocode("Burlington airport", near=NEW_YORK, country="US")) == "BTV"


async def test_a_province_is_not_meant_by_the_airport_of_a_town_of_its_name() -> None:
    """From New York "Ontario" is the province, and "Ontario airport" the one in California."""
    web = world("ONT", "YYZ", towns={"Ontario": [OM_ONTARIO], "Toronto": [OM_TORONTO]}, wiki=wikipedia())
    finder = Geo(fetcher(web))
    assert (await finder.geocode("Ontario", near=NEW_YORK, country="US")).name == "Toronto"
    assert code_of(await finder.geocode("Ontario airport", near=NEW_YORK, country="US")) == "ONT"
    # To somebody in the province it is Toronto's.
    ottawa = Place(name="Ottawa", lat=45.4112, lon=-75.6981, region="Ontario", country="Canada", country_code="CA")
    assert code_of(await finder.geocode("Ontario airport", near=ottawa, country="CA")) == "YYZ"


@pytest.mark.parametrize("words", ["Germany airport", "largest airport in Germany", "airport in Germany"])
async def test_the_airport_of_a_country_is_its_largest(words: str) -> None:
    """And not the one of its capital, which answers for the country otherwise."""
    germany = om_row("Germany", 51.5, 10.5, country_code="DE", country="Germany", feature_code="PCLI",
                     timezone="Europe/Berlin", population=82_927_922)
    berlin = om_row("Berlin", 52.5244, 13.4105, country_code="DE", country="Germany", admin1="State of Berlin",
                    timezone="Europe/Berlin", population=3_426_354, feature_code="PPLC")
    web = world("FRA", towns={"Germany": [germany], "Berlin": [berlin]}, wiki=wikipedia())
    place = await Geo(fetcher(web)).geocode(words, near=LOOP, country="US")
    # (Three others are enough, though the list has more of some size there.)
    assert (code_of(place), [airports.read(other).code for other in place.others]) == ("FRA", ["MUC", "BER", "DUS"])


async def test_the_terminal_that_was_named_stays_with_the_airport() -> None:
    web = world("JFK", "ORD", towns={"Chicago": [OM_CHICAGO]}, wiki=wikipedia())
    finder = Geo(fetcher(web))
    place = await finder.geocode("JFK Terminal 4", near=LOOP, country="US")
    assert (code_of(place), place.detail) == ("JFK", "Terminal 4")
    assert (await finder.geocode("JFK airport", near=LOOP, country="US")).detail == ""
    assert (await finder.geocode("Chicago airport terminal 5", near=DALLAS, country="US")).detail == "Terminal 5"
    assert (await finder.geocode("Terminal 2 of the airport", near=LOOP, country="US")).detail == "Terminal 2"


async def test_what_only_begins_like_an_airport_is_looked_up_like_any_other_name() -> None:
    hotel = nominatim_row("Hilton Chicago O'Hare Airport", 41.9775, -87.9035, category="tourism", sort="hotel",
                          address={"city": "Chicago", "state": "Illinois", "country_code": "us"})
    web = world("ORD", towns={"Chicago": [OM_CHICAGO]}, osm=[hotel], wiki=wikipedia())
    assert (await Geo(fetcher(web)).geocode("Chicago airport hotel", near=LOOP, country="US")).kind == "poi"
    # A street called after an airport is a street.
    road = nominatim_row("Airport Road", 41.9, -87.8, category="highway", sort="residential",
                         address={"road": "Airport Road", "city": "Chicago", "country_code": "us"})
    web = world("ORD", osm=[road], wiki=wikipedia())
    assert (await Geo(fetcher(web)).geocode("Airport Road", near=LOOP, country="US")).name == "Airport Road"


@pytest.mark.parametrize(("rest", "fits"), [
    ("Virginia", True), ("VA", True), ("Dulles, VA 20166", True), ("Dulles, 20166 USA", True), ("United States", True), ("US", True), ("USA", True),
    ("45045 Aviation Drive, Washington", True), ("Florida", False), ("FL", False), ("England", False), ("20166", False),
    ("", False),
])
def test_do_the_words_behind_a_name_say_where_it_is(rest: str, fits: bool) -> None:
    place = Place(name="Washington Dulles International Airport (IAD)", lat=38.95, lon=-77.45, locality="Washington",
                  region="Virginia", country="United States", country_code="US")
    assert geo._fits(place, rest) is fits


# ---------------------------------------------------------------------------
# Airports in what the services answer
# ---------------------------------------------------------------------------


async def test_an_airport_is_told_from_other_places_by_whoever_answers() -> None:
    """Its kind says that the point is the middle of an airfield, and not a door to go in by."""
    field = on_the_map("ORD", "O'Hare International Airport", 41.9786, -87.9048, state="Illinois")
    field["address"].update(road="Bessie Coleman Drive")
    place = geo.nominatim_place(field)
    assert (place.kind, place.detail) == ("airport", "")
    feature = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-87.9048, 41.9786]}, "properties": {
        "osm_key": "aeroway", "osm_value": "aerodrome", "type": "house", "name": "O'Hare International Airport",
        "street": "Bessie Coleman Drive", "city": "Chicago", "countrycode": "US"}}
    place = geo.photon_place(feature)
    assert (place.kind, place.detail) == ("airport", "")
    assert geo._open_meteo_place(listed_there("ORD")).kind == "airport"
    assert geo._open_meteo_place(OM_PARIS).kind == "city"
    for sort in ("AIRB", "AIRF", "AIRH", "AIRQ"):  # (air bases, airfields, a hospital's landing place, a field given up)
        assert geo._open_meteo_place(listed_there("ORD", feature_code=sort)).kind != "airport"
    # Three letters by themselves lead to Wikipedia's article about the airport.
    article = wiki_page("O'Hare International Airport", 41.9786, -87.9048, sort="airport", about="Airport in Chicago",
                        country="US", dim=5000)
    web = world(wiki=wikipedia(article, leads={"ORD": "O'Hare International Airport"}))
    assert (await Geo(fetcher(web)).geocode("ORD", near=DALLAS, country="US")).kind == "airport"
