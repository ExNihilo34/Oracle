"""Which buildings of an airport passengers go in by, and what people call them.

The names and points are what OpenStreetMap had in December 2026 (© OpenStreetMap contributors,
ODbL), a few of each airport: the ones that are easy to get wrong.
"""

from __future__ import annotations

import pytest

from oracle.live import airports, terminals
from oracle.live.geo import haversine_km
from oracle.live.maps import Spot
from oracle.live.terminals import is_terminal, pick, told

# name | latitude | longitude | hectares, where they were looked up | "r": drawn as a group of buildings
MAP = {
    "ORD": """
        Terminal 1 | 41.9788 | -87.9065
        Terminal 1 - International - Concorse C | 41.9789 | -87.9103
        Terminal 2 (Building #4) | 41.9765 | -87.9051
        Terminal 3 (Building #8) | 41.9768 | -87.9009
        Terminal 5 - International | 41.9758 | -87.8875
        Concourse H/K Hall of Flags | 41.9758 | -87.9008
        Concourse E/F & Concourse E/F Link | 41.9754 | -87.9063
        Rotunda (Building #6) | 41.9756 | -87.9032
        Signature Flight Support ORD Building 825 | 41.9913 | -87.8895""",
    "LAX": """
        T4-TBIT Connector | 33.9424 | -118.4083
        Terminal 4 | 33.9418 | -118.4070
        Terminal 1.5 | 33.9457 | -118.4025
        Tom Bradley International Terminal | 33.9428 | -118.4097
        Midfield Satellite Concourse | 33.9436 | -118.4150
        American Eagle Terminal | 33.9421 | -118.3942
        PS LAX | 33.9325 | -118.4107""",
    "SFO": """
        Terminal 2 | 37.6170 | -122.3826
        Harvey Milk Terminal 1 | 37.6131 | -122.3849
        International Terminal Main Hall | 37.6157 | -122.3890
        International Boarding Area G | 37.6177 | -122.3911
        Executive Terminal | 37.6282 | -122.3847""",
    "DFW": """
        Terminal A / Terminal B Bridge | 32.9025 | -97.0404
        Terminal A | 32.9046 | -97.0373
        Terminal E Satellite | 32.8878 | -97.0344
        Terminal E | 32.8901 | -97.0365""",
    "PHF": """
        Newport News/Williamsburg Airport | 37.1299 | -76.5024
        Airline Ticket Counters | 37.1300 | -76.5033
        A Terminal | 37.1295 | -76.5029
        B Terminal | 37.1298 | -76.5015""",
    "RIC": """
        Concourse A | 37.5093 | -77.3308
        Concourse B | 37.5066 | -77.3315
        Richmond International Airport | 37.5079 | -77.3317""",
    "IAD": """
        International Arrivals Building | 38.9525 | -77.4511
        Washington-Dulles International Airport, Main Terminal | 38.9529 | -77.4478
        Z Gates | 38.9519 | -77.4466
        Cargo Building 6 | 38.9639 | -77.4530""",
    "DTW": """
        A Concourse | 42.2086 | -83.3579 | 98.3
        McNamara Terminal | 42.2079 | -83.3566 | 4.7
        Warren Cleage Evans Terminal | 42.2256 | -83.3483 | 5.1""",
    "ATL": """
        South Terminal | 33.6403 | -84.4446 | 1.2
        Domestic Terminal | 33.6408 | -84.4447 | 2.4
        Maynard H. Jackson Junior International Terminal | 33.6403 | -84.4184 | 0.9
        Delta Cargo | 33.6537 | -84.4125 | 4.0
        FedEx | 33.6554 | -84.4159 | 13.5""",
    "LHR": """
        Heathrow Terminal 5 | 51.4714 | -0.4830 | 64.2 | r
        Heathrow Terminal 5B | 51.4712 | -0.4813 | 6.4
        Heathrow Terminal 5C | 51.4715 | -0.4761 | 5.8
        Heathrow Terminal 5 | 51.4717 | -0.4877 | 12.4
        Terminal 3, Pier 6 | 51.4688 | -0.4570 | 1.3
        Terminal 3 | 51.4710 | -0.4608 | 44.4 | r
        T3IB | 51.4732 | -0.4582 | 0.9
        Terminal 4 | 51.4601 | -0.4459 | 34.5
        Royal Suite | 51.4622 | -0.4571 | 0.1""",
    "CDG": """
        Terminal 1 | 49.0148 | 2.5418
        Satellite T | 49.0134 | 2.5448
        Terminal 2E - Portes K | 49.0027 | 2.5777
        Terminal 2E - Portes L | 49.0043 | 2.5849
        Terminal 2E | 49.0046 | 2.5826
        Liaison AC | 49.0028 | 2.5648
        Terminal 2A (Main) | 49.0026 | 2.5618
        Terminal 3 (arrivées) | 49.0142 | 2.5588""",
    "ORY": """
        Terminal 6 | 48.7237 | 2.3664 | 0.6
        Orly 3 | 48.7269 | 2.3619 | 6.0
        Orly 1 et 2 | 48.7289 | 2.3595 | 25.6 | r
        Orly 4 | 48.7287 | 2.3697 | 40.7 | r""",
    "MAD": """
        Terminal Ejecutiva | 40.4604 | -3.5766
        Terminal 4S | 40.4945 | -3.5672
        Terminal 4 | 40.4914 | -3.5916
        Pabellón de Estado | 40.5004 | -3.5865""",
    "FRA": """
        Terminal 1 Flugsteig A | 50.0471 | 8.5664
        Terminal 1 Flugsteig A-Plus | 50.0480 | 8.5637
        Terminal 1 | 50.0506 | 8.5733
        Lufthansa FirstClass Terminal | 50.0498 | 8.5643
        VIP-Terminal | 50.0498 | 8.5673
        AIRail Terminal | 50.0524 | 8.5698
        General Aviation Terminal | 50.0290 | 8.5562
        Flugsteig H | 50.0328 | 8.5796""",
    "NRT": """
        Narita International Airport Terminal 2 | 35.7733 | 140.3876
        Narita Airport Terminal 2 Satellite | 35.7755 | 140.3925
        Narita Airport Terminal 3 | 35.7784 | 140.3850""",
}


def spots(code: str) -> list[Spot]:
    """What the map has at an airport, the nearest to its middle first."""
    airport, out = airports.listed()[code], []
    for n, row in enumerate(MAP[code].strip().split("\n")):
        name, lat, lon, *more = (field.strip() for field in row.split("|"))
        km = airport.km(float(lat), float(lon))
        out.append(Spot(name=name, kind="terminal", lat=float(lat), lon=float(lon), distance_km=km, heading=0.0,
                        osm=f"{'relation' if 'r' in more else 'way'}/{n}", size=float(more[0]) if more else 0.0))
    return sorted(out, key=lambda spot: spot.distance_km)


def at(code: str, wanted: str = "") -> list[Spot]:
    airport = airports.listed()[code]
    return pick(spots(code), airport.title, airport.towns[0], wanted)


@pytest.mark.parametrize(("code", "names"), [
    ("ORD", ["Terminal 1", "Terminal 2", "Terminal 3", "Terminal 5 (international)"]),
    ("LAX", ["Terminal 4", "Terminal 1.5", "American Eagle Terminal", "Tom Bradley International Terminal"]),
    ("SFO", ["Terminal 2", "Terminal 1", "International Terminal"]),
    ("DFW", ["Terminal E", "Terminal A"]),
    ("PHF", ["Terminal B", "Terminal A"]),
    ("RIC", [""]),  # (one that is called like the airport is all of it)
    ("IAD", ["Main Terminal"]),
    ("DTW", ["Warren Cleage Evans Terminal", "McNamara Terminal"]),
    ("ATL", ["Domestic Terminal", "South Terminal", "Maynard H. Jackson Junior International Terminal"]),
    ("LHR", ["Terminal 5", "Terminal 3", "Terminal 4"]),
    ("CDG", ["Terminal 1", "Terminal 3", "Terminal 2A", "Terminal 2E"]),
    ("ORY", ["Terminal 4", "Terminals 1 and 2", "Terminal 3", "Terminal 6"]),
    ("MAD", ["Terminal 4"]),
    ("FRA", ["Terminal 1"]),
    ("NRT", ["Terminal 2", "Terminal 3"]),
])
def test_the_terminals_that_passengers_know(code: str, names: list[str]) -> None:
    assert sorted(spot.name for spot in at(code)) == sorted(names)
    assert at(code)[0].name == names[0]


@pytest.mark.parametrize(("code", "wanted", "name", "lat", "lon"), [
    ("LHR", "Terminal 5", "Terminal 5", 51.4717, -0.4877),  # (the building, and not the middle of all three)
    ("LHR", "Terminal 5B", "Terminal 5B", 51.4712, -0.4813),
    ("CDG", "Terminal 2E", "Terminal 2E", 49.0046, 2.5826),  # (and not the gates K or L)
    ("CDG", "Terminal 2", "Terminal 2A", 49.0026, 2.5618),
    ("CDG", "Terminal 2F", "Terminal 1", 49.0148, 2.5418),
    ("MAD", "Terminal 4", "Terminal 4", 40.4914, -3.5916),  # (4S is behind the runways)
    ("MAD", "Terminal 4S", "Terminal 4S", 40.4945, -3.5672),
    ("FRA", "Terminal 1", "Terminal 1", 50.0506, 8.5733),
    ("ORD", "Terminal 1", "Terminal 1", 41.9788, -87.9065),
    ("ORD", "International Terminal", "Terminal 5 (international)", 41.9758, -87.8875),
    ("ORY", "Terminal 2", "Terminals 1 and 2", 48.7289, 2.3595),
    ("ORY", "Terminal 3", "Terminal 3", 48.7269, 2.3619),
    ("LAX", "Terminal 4", "Terminal 4", 33.9418, -118.4070),
    ("LAX", "Terminal 1", "Terminal 4", 33.9418, -118.4070),  # (1.5 is not a part of it)
    ("LAX", "International Terminal", "Tom Bradley International Terminal", 33.9428, -118.4097),
    ("LAX", "the Tom Bradley terminal", "Tom Bradley International Terminal", 33.9428, -118.4097),
    ("LAX", "Delta terminal", "Terminal 4", 33.9418, -118.4070),
    ("SFO", "International Terminal", "International Terminal", 37.6157, -122.3890),
    ("SFO", "Harvey Milk terminal", "Terminal 1 (Harvey Milk)", 37.6131, -122.3849),
    ("SFO", "Terminal 1", "Terminal 1", 37.6131, -122.3849),
    ("DTW", "McNamara Terminal", "McNamara Terminal", 42.2079, -83.3566),
    ("ATL", "South Terminal", "South Terminal", 33.6403, -84.4446),
    ("ATL", "International Terminal", "Maynard H. Jackson Junior International Terminal", 33.6403, -84.4184),
    ("PHF", "Terminal B", "Terminal B", 37.1298, -76.5015),
    ("RIC", "Terminal B", "", 37.5079, -77.3317),
])
def test_the_terminal_that_was_asked_for(code: str, wanted: str, name: str, lat: float, lon: float) -> None:
    first = at(code, wanted)[0]
    assert (first.name, first.lat, first.lon) == (name, lat, lon)


def test_what_oracle_calls_a_terminal_is_understood_when_it_comes_back() -> None:
    """A model takes the name of the end of a way for the start of the next one."""
    for code in MAP:
        airport = airports.listed()[code]
        for spot in at(code):
            words = f"{airport.title}, {spot.name}, {', '.join(airport.towns[:1])}" if spot.name else airport.title
            said = airports.read(words)
            assert said is not None and said.code == code, words
            assert at(code, said.terminal)[0].name == spot.name, words


# ---------------------------------------------------------------------------
# One name at a time
# ---------------------------------------------------------------------------


def called(name: str, *, airport: str = "Example International Airport (EXA)", town: str = "Chicago", wanted: str = "",
           brand: str = "") -> str | None:
    """What a building is called that has this name on the map, None when it is no terminal."""
    found = pick([Spot(name=name, kind="terminal", lat=41.0, lon=-87.0, distance_km=1.0, heading=0.0, osm="way/1", brand=brand)],
                 airport, town, wanted)
    return found[0].name if found else None


@pytest.mark.parametrize(("name", "said"), [
    ("Terminal 2", "Terminal 2"), ("terminal 2", "Terminal 2"), ("Terminal 02", "Terminal 02"), ("Terminal B", "Terminal B"),
    ("Terminal 2E", "Terminal 2E"), ("Terminal 2 E", "Terminal 2E"), ("Terminal-2", "Terminal 2"), ("T5", "Terminal 5"),
    ("T 5", "Terminal 5"), ("B Terminal", "Terminal B"), ("2 Terminal", "Terminal 2"), ("Terminal C3", "Terminal C3"),
    ("Terminal 2e", "Terminal 2E"), ("T2E", "Terminal 2E"), ("B TERMINAL", "Terminal B"), ("Terminal 1 A Gates", "Terminal 1"),
    ("Terminals 1 & 2", "Terminals 1 and 2"), ("Terminal A/B", "Terminals A and B"), ("Terminal 1, 2 and 3", "Terminals 1, 2 and 3"),
    ("Terminal 1 und 2", "Terminals 1 and 2"), ("Terminales 1 y 2", "Terminals 1 and 2"), ("Terminais 1 e 2", "Terminals 1 and 2"),
    ("Terminali 1 e 2", "Terminals 1 and 2"), ("Terminaux 1 et 2", "Terminals 1 and 2"),
    ("Terminal 1 (International)", "Terminal 1 (international)"), ("Terminal 2 - Domestic", "Terminal 2 (domestic)"),
    ("Terminal 1 Internacional", "Terminal 1 (international)"), ("Terminal 1 International and Domestic", "Terminal 1 (international)"),
    ("Terminal 1 Internazionale", "Terminal 1 (international)"), ("Terminal 2 Domestique", "Terminal 2 (domestic)"),
    ("Aérogare 2", "Terminal 2"), ("Aérogare 2E", "Terminal 2E"), ("Aerostazione 1", "Terminal 1"), ("Терминал B", "Terminal B"), ("Terminál 2", "Terminal 2"),
    ("Термінал D", "Terminal D"), ("Τερματικός 2", "Terminal 2"), ("Терминал", ""), ("第1旅客ターミナル", "Terminal 1"),
    ("第2航站楼", "Terminal 2"), ("3号航站楼", "Terminal 3"), ("제1여객터미널", "Terminal 1"), ("航站楼", ""), ("여객터미널", ""),
    ("North Terminal", "North Terminal"), ("Example Airport North Terminal, Hall B", "North Terminal"),
    ("Example Airport - Terminal Sud, Hall 3", "Terminal Sud"), ("Example Airport: Terminal Sud, Hall 3", "Terminal Sud"),
    ("Example Airport – Terminal Sud, Hall 3", "Terminal Sud"), ("Main Terminal, Example Airport", "Main Terminal"),
    ("North Terminal Building", "North Terminal"), ("Jeppesen Terminal", "Jeppesen Terminal"),
    ("Main Terminal, Level 2", "Main Terminal"), ("Main Terminal Departure", "Main Terminal"),
    ("Terminal Norte / Partidas", "Terminal Norte"), ("Terminal Sud - Hall 3", "Terminal Sud"), ("Terminal Sud (Hall 3)", "Terminal Sud"),
    ("Terminal Sud, Hall 3", "Terminal Sud"), ("Terminal Sud | South", "Terminal Sud"), ("Terminal Sud – Hall 3", "Terminal Sud"),
    ("Terminal Sud-Est", "Terminal Sud-Est"), ("Abflugterminal", "Abflugterminal"),
    ("MAIN TERMINAL", "MAIN TERMINAL"), ("TERMINAL D'EXEMPLE", "TERMINAL D'EXEMPLE"), ("GAT 2", None),
    ("Terminal d'Affaires", None),  # (for private planes)
    # These say no more than that it is one.
    ("Terminal", ""), ("Terminal Building", ""), ("Passenger Terminal", ""), ("Terminal, Level 2", ""), ("ターミナル", ""),
    ("Example Airport Terminal", ""), ("Chicago Passenger Terminal", ""), ("Terminalgebäude", ""), ("Terminál", ""), ("Example", ""),
    # These are something else, or nobody goes in there from the street.
    ("Terminal 2 Parking", None), ("Terminal 2 Cargo", None), ("Former Terminal 2", None), ("Aircargo", None), ("Gate 12", None),
    ("Arrivals Terminal / Baggage Claim", None), ("Building 7", None), ("Central Market", None), ("Harrods", None), ("Otto", None),
    ("Chicago 2", "Terminal 2"), ("Boston 2", None), ("Airport 2", None),
])
def test_what_people_call_a_building(name: str, said: str | None) -> None:
    assert called(name) == said


@pytest.mark.parametrize("words", [
    "Terminal Building", "Gebäude", "Bâtiment", "Edificio", "Passenger", "Passengers", "de Pasajeros", "des Passagers", "Airline",
    "Airlines", "Air", "Airport", "the", "of Chicago", "at Chicago", "du Chicago", "del Chicago", "di Chicago", "la Chicago",
    "le Chicago", "el Chicago"])
def test_a_name_that_says_no_more_than_that_it_is_a_terminal(words: str) -> None:
    assert called(f"Terminal {words}") == ""
    assert called(f"{words} Terminal") == ""


@pytest.mark.parametrize("which", ["Main", "North", "South", "East", "West", "Central", "International", "New"])
def test_a_word_that_the_airport_has_in_its_name_too(which: str) -> None:
    """New Orleans can have a New Terminal."""
    assert called(f"{which} Terminal", airport=f"{which} Example Airport") == f"{which} Terminal"
    assert called("Example Terminal", airport=f"{which} Example Airport") == ""


@pytest.mark.parametrize("what", [
    "Cargo", "Air Cargo", "Aircargo", "Cargoterminal", "Freight", "Luftfracht", "Fracht", "Frachtterminal", "Carga", "Fret", "Mail", "Express", "Aviation", "Private", "Privé", "Executive",
    "Ejecutiva", "Ejecutivo", "Affaires", "Business", "First Class", "FirstClass", "Jet", "Jets", "VIP", "Royal", "Regierungs",
    "Government", "Military", "Navy", "Army", "Heliport", "Helicopter", "Flight Support", "FBO", "Hangar", "Hangars",
    "Maintenance", "Old", "Former", "Closed", "Disused", "Bus", "Ferry", "Cruise", "Rail", "AIRail", "Train", "Parking",
    "Rental", "Hotel", "Crew", "Staff", "Seaplane", "Seaplanes", "Container", "Containers"])
def test_a_terminal_that_is_not_for_everybody(what: str) -> None:
    assert called(f"Example {what} Terminal") is None


@pytest.mark.parametrize("what", [
    "Concourse", "Concourses", "Concorse", "Satellite", "Satélite", "Pier", "Piers", "Jetée", "Flugsteig", "Gate", "Gates", "Porte",
    "Portes", "Boarding", "Airside", "Dock", "Docks", "Bridge", "Connector", "Connectors", "Link", "Links", "Lounge", "Lounges",
    "Arrival", "Arrivals", "Arrivée", "Arrivées", "Ankunft", "Llegadas", "Baggage", "Ticketing", "Counter", "Counters"])
def test_a_building_behind_the_doors(what: str) -> None:
    assert called(f"Terminal {what}") is None
    assert called(f"Example Airport {what}") is None


@pytest.mark.parametrize("word", [
    "Airport", "Air Port", "Flughafen", "Aeropuerto", "Aeroporto", "Aéroport", "Luchthaven", "Lufthavn", "Flygplats", "Lentoasema",
    "Havalimanı", "Lotnisko", "Letiště", "Аэропорт", "空港", "机场", "機場", "공항"])
def test_a_building_that_is_called_like_the_airport(word: str) -> None:
    assert called(f"Elsewhere {word}") == ""
    assert called(f"Elsewhere {word} Terminal") == ""
    for what in ("Center", "Centre", "Tower", "Office", "Offices", "Administration", "Control", "School", "Club", "Museum",
                 "Station", "Fire", "Police"):
        assert called(f"Elsewhere {word} {what}") is None


def test_a_name_that_says_nothing_new() -> None:
    assert called("Example Oil", brand="Example Oil") == ""  # (Nominatim gives a nameless one its operator's name)
    assert called("Terminal", brand="Example Airports") == ""
    assert called("Terminal", brand="Example Flight Support") is None  # (that is where private planes are looked after)
    assert called("Example Aviation", brand="Example Aviation") is None


def test_the_word_it_was_asked_for_by_is_told_with_it() -> None:
    assert called("Terminal 1 (Lindbergh)", wanted="Lindbergh Terminal") == "Terminal 1 (Lindbergh)"
    assert called("Terminal 1 (Lindbergh)", wanted="lindbergh terminal") == "Terminal 1 (lindbergh)"
    assert called("Terminal 1 (Lindbergh)", wanted="Humphrey Terminal") == "Terminal 1"
    assert called("Terminal 1 (Lindbergh)", wanted="Terminal 1") == "Terminal 1"


def spot(name: str, km: float, size: float = 0.0, osm: str = "way/1") -> Spot:
    return Spot(name=name, kind="terminal", lat=41.0 + km / 111.2, lon=-87.0, distance_km=km, heading=0.0, osm=osm, size=size)


def order(*those: Spot, wanted: str = "") -> list[tuple[str, float]]:
    return [(one.name, one.distance_km) for one in pick(those, "Example Airport", "Chicago", wanted)]


def test_the_largest_one_comes_first() -> None:
    one, two, abroad = spot("Terminal 1", 1.0, 5.0), spot("Terminal 2", 2.0, 9.0), spot("International Terminal", 0.5, 20.0)
    assert order(one, two) == [("Terminal 2", 2.0), ("Terminal 1", 1.0)]
    assert order(spot("Terminal 1", 1.0), spot("Terminal 2", 0.9)) == [("Terminal 2", 0.9), ("Terminal 1", 1.0)]
    assert order(one, two, abroad)[-1] == ("International Terminal", 0.5)  # (most flights are not)
    assert order(one, two, abroad, wanted="International Terminal")[0] == ("International Terminal", 0.5)
    # One that is made up of several is as large as all of it, and its door is at the main building.
    all_of_it = spot("Terminal 1", 1.5, 30.0, "relation/1")
    assert order(all_of_it, one, two) == [("Terminal 1", 1.0), ("Terminal 2", 2.0)]
    assert order(all_of_it, two) == [("Terminal 1", 1.5), ("Terminal 2", 2.0)]


def test_the_main_building_of_a_terminal() -> None:
    assert order(spot("Terminal 1 Hall B", 0.5, 50.0), spot("Terminal 1", 1.0, 5.0)) == [("Terminal 1", 1.0)]
    assert order(spot("Terminal 1", 0.5, 1.0), spot("Terminal 1", 1.0, 5.0)) == [("Terminal 1", 1.0)]
    assert order(spot("Terminal 1", 0.5), spot("Terminal 1", 1.0)) == [("Terminal 1", 0.5)]
    assert order(spot("North Terminal", 1.0), spot("Example Airport NORTH TERMINAL", 0.5)) == [("NORTH TERMINAL", 0.5)]
    # The words that every building there has, or that say nothing, don't make a name less plain.
    assert order(spot("Terminal 1 Annex", 0.5), spot("Chicago Terminal 1", 1.0)) == [("Terminal 1", 1.0)]
    assert order(spot("Terminal 1 Annex", 0.5), spot("Terminal 1 Passenger Building", 1.0)) == [("Terminal 1", 1.0)]


def test_the_parts_of_a_terminal_that_is_there_itself() -> None:
    those = spot("Terminal 5", 1.0), spot("Terminal 5B", 0.5), spot("Terminal 5C", 0.2), spot("Terminal 6B", 0.7)
    assert order(*those) == [("Terminal 6B", 0.7), ("Terminal 5", 1.0)]
    assert order(*those, wanted="Terminal 5") == [("Terminal 5", 1.0), ("Terminal 6B", 0.7)]
    assert order(*those, wanted="Terminal 5B")[0] == ("Terminal 5B", 0.5)
    assert order(*those, wanted="Terminal 6")[0] == ("Terminal 6B", 0.7)
    assert order(*those, wanted="Terminal 5D")[0] == ("Terminal 5", 1.0)
    assert order(*those, wanted="Terminal 51")[0] == ("Terminal 6B", 0.7)  # (that is no part of 5)
    assert order(spot("Terminal B", 1.0), spot("Terminal", 0.5)) == [("Terminal B", 1.0)]


def test_one_without_a_name() -> None:
    nameless, small, hall = spot("Terminal", 0.5, 2.0), spot("Terminal", 0.2, 0.1), spot("Example Airport", 1.0, 1.0)
    assert order(nameless, small) == [("", 0.5)]
    assert order(spot("Terminal", 0.5), spot("Terminal", 0.2)) == [("", 0.2)]
    assert order(nameless, hall) == [("", 1.0)]  # (what is called like the airport is surely it)
    assert order(nameless, hall, spot("Terminal 1", 3.0)) == [("Terminal 1", 3.0)]
    assert order() == order(spot("Cargo Terminal", 1.0)) == []


@pytest.mark.parametrize(("name", "wanted", "yes"), [
    ("Terminal 2", "Terminal 2", True), ("Terminal 2E", "Terminal 2", True), ("Terminal 2", "Terminal 2E", False),
    ("Terminal 21", "Terminal 2", False), ("Terminal 1", "Terminal 2", False), ("Terminals 1 and 2", "Terminal 2", True),
    ("Terminal 1.5", "Terminal 1", False), ("Terminal 1.5", "Terminal 1.5", True), ("Terminal B", "Terminal B", True),
    ("Terminal 5 (international)", "Terminal 5", True), ("Terminal 5 (international)", "International Terminal", True),
    ("Terminal Internacional", "International Terminal", True), ("Terminal 5", "International Terminal", False),
    ("North Terminal", "North Terminal", True), ("South Terminal", "North Terminal", False),
    ("Northeast Terminal", "East Terminal", False), ("McNamara Terminal", "mcnamara terminal", True),
    ("Tom Bradley International Terminal", "Tom Bradley Terminal", True), ("McNamara Terminal", "Evans McNamara Terminal", False),
    ("Warren Cleage Evans Terminal", "Evans Terminal", True), ("Harvey Milk Terminal 1", "Harvey Milk Terminal", True),
    ("Terminal A / Marine Air Terminal", "Marine Air Terminal", True), ("Terminal 1 North", "North Terminal", True),
    ("American Eagle Terminal", "American terminal", False), ("American Eagle Terminal", "American Airlines terminal", False),
    ("American Eagle Terminal", "American Eagle Terminal", True), ("Terminal Doméstica", "Domestic Terminal", True),
    ("Terminal 5", "Domestic Terminal", False), ("Example Domestic Terminal", "Example Terminal", True),
    ("Main Terminal", "Terminal M", False), ("Terminal 2", "", False), ("", "Terminal 2", False), ("", "", False),
    ("Main Terminal", "Terminal", False),
])
def test_is_this_the_terminal_that_was_asked_for(name: str, wanted: str, yes: bool) -> None:
    assert is_terminal(name, wanted) is yes


# ---------------------------------------------------------------------------
# What somebody types (which airport is meant: see test_live_airports.py)
# ---------------------------------------------------------------------------


def ways(words: str, *most: int) -> list[tuple[str, str, str]]:
    return [(before, name, after) for before, name, after, _clear in told(words, *most)]


@pytest.mark.parametrize(("words", "first"), [
    ("JFK Terminal 4", ("JFK", "Terminal 4", "")), ("terminal b at Logan", ("", "Terminal B", "at Logan")),
    ("CDG, T2E, Paris", ("CDG", "Terminal 2E", "Paris")), ("Terminal 2 E, CDG", ("", "Terminal 2E", "CDG")),
    ("CDG aérogare 2", ("CDG", "Terminal 2", "")), ("LAX terminal 1.5", ("LAX", "Terminal 1.5", "")),
    ("ORY terminals 1 et 2, Paris", ("ORY", "Terminal 1", "Paris")), ("terminals 1 and 2 at Orly", ("", "Terminal 1", "at Orly")),
    ("terminals 1/2 at Orly", ("", "Terminal 1", "at Orly")), ("terminals 2A and 2B at CDG", ("", "Terminal 2A", "at CDG")),
    ("terminals 1, 2 & 3 at Orly", ("", "Terminal 1", "at Orly")),
    ("SAN Terminal 2 West", ("SAN", "Terminal 2", "")), ("PHL Terminal A-East", ("PHL", "Terminal A", "")),
    ("Terminal 5 (international), Chicago", ("", "Terminal 5", "Chicago")), ("Terminal 5 (ORD)", ("", "Terminal 5", "(ORD)")),
    ("Terminal 5 (new), Chicago", ("", "Terminal 5", "Chicago")),
    ("Gatwick north terminal", ("Gatwick", "North Terminal", "")),
    ("international arrivals at O'Hare", ("", "International Terminal", " at O'Hare")),
    ("the domestic departures at Atlanta", ("", "Domestic Terminal", " at Atlanta")),
    ("Denver International arrivals", ("Denver International", "", "")),
    ("DFW gate D22", ("DFW", "", "")), ("DFW gate 22A", ("DFW", "", "")), ("Concourse B, Denver airport", ("", "", "Denver airport")),
    ("Concourse 2, Denver airport", ("", "", "Denver airport")), ("arrivals Heathrow", ("", "", "Heathrow")),
    ("Heathrow departures level", ("Heathrow", "", "")), ("Heathrow arrivals hall", ("Heathrow", "", "")),
    ("the terminal building at Midway", ("", "", " at Midway")), ("our terminal of Midway", ("", "", " of Midway")),
    ("my terminal in Denver", ("", "", " in Denver")), ("the main terminal at Midway", ("", "", " at Midway")),
    ("our passenger terminal at Midway", ("", "", " at Midway")), ("passenger terminal, Midway", ("Midway", "", "")),
    ("LAX, Tom Bradley Terminal, Los Angeles", ("LAX, Los Angeles", "Tom Bradley Terminal", "")),
    ("Example Airport, the main terminal", ("Example Airport", "", "")),
    ("Example Airport, Aérogare Sud, Lyon", ("Example Airport, Lyon", "Aérogare Sud", "")),
    ("my Delta terminal at JFK", ("", "Delta terminal", " at JFK")), ("our Delta terminal at JFK", ("", "Delta terminal", " at JFK")),
    ("DTW McNamara Terminal", ("", "DTW McNamara Terminal", "")),
    ("Example Airport (Terminal 5)", ("Example Airport", "Terminal 5", "")), ("ATL, the domestic terminal", ("ATL", "Domestic Terminal", "")),
    ("Example Lathe Terminal 4", ("Example Lathe", "Terminal 4", "")),
])
def test_a_terminal_in_what_somebody_types(words: str, first: tuple[str, str, str]) -> None:
    assert ways(words)[0] == first


@pytest.mark.parametrize("which", ["Nacional", "Internacional", "Nazionale", "Doméstica", "Nord", "Norte", "Sud", "Sul", "Sur",
                                   "Est", "Este", "Leste", "Oeste", "Ouest", "Ovest", "Principal", "Central", "Building"])
def test_a_terminal_between_commas_in_any_language(which: str) -> None:
    name = f"Terminal {which}" if which != "Building" else ""
    assert ways(f"Example Airport, Terminal {which}, Lima")[0] == ("Example Airport, Lima", name, "")


@pytest.mark.parametrize("word", ["at", "of", "in", "to", "from", "near", "the", "my", "our", "and", "for", "Near", "Boston,", "(LGA)"])
def test_where_the_name_of_a_terminal_begins(word: str) -> None:
    """The coffee shop at a terminal is not a terminal called "coffee at Delta"."""
    assert {name for _before, name, _after in ways(f"coffee {word} Delta terminal at LaGuardia")} == {"Delta terminal"}


def test_all_the_ways_to_take_a_terminal_off_some_words() -> None:
    assert ways("Terminal 5 at Heathrow") == [("", "Terminal 5", "at Heathrow")]
    assert ways("a flight that leaves from Terminal 5 at Heathrow") == [
        ("a flight that leaves from", "Terminal 5", "at Heathrow"), ("", "Terminal 5", "at Heathrow")]
    assert ways("Bus Terminal 5 at Heathrow") == [("Bus", "Terminal 5", "at Heathrow")]
    assert ways("Harvey Milk Terminal 1 at SFO") == [
        ("Harvey Milk", "Terminal 1", "at SFO"), ("", "Terminal 1", "at SFO"),
        ("Harvey", "Terminal 1", "at SFO"), ("", "Terminal 1", "at SFO")]
    assert ways("DTW Warren Cleage Evans Terminal") == [
        ("", "DTW Warren Cleage Evans Terminal", ""), ("DTW Warren Cleage Evans", "", ""),
        ("DTW Warren Cleage", "Evans Terminal", ""), ("DTW Warren", "Cleage Evans Terminal", ""),
        ("DTW", "Warren Cleage Evans Terminal", ""), ("", "DTW Warren Cleage Evans Terminal", "")]
    assert ways("the Delta terminal at LaGuardia") == [("", "Delta terminal", " at LaGuardia")]
    assert ways("Delta terminal building at LaGuardia") == [("", "Delta terminal", " at LaGuardia")]
    assert ways("DTW, the McNamara Terminal Building")[0] == ("DTW", "McNamara Terminal", "")
    # Its own name is not looked for in words that a terminal was taken off already,
    assert ways("Harvey Milk Terminal 1 at SFO", 0) == [("Harvey Milk", "Terminal 1", "at SFO")]
    assert ways("the Delta terminal at LaGuardia", 0) == []
    # and these have none.
    for words in ("", "Chicago", "terminal", "Model T4", "Grand Central Terminal to JFK", "Terminal Drive, Nashville", "bus terminal",
                  "terminal d'Orly", "Quincy terminal for Logan", "Braintree terminal from Logan", "Delta terminals at Logan",
                  "Oakland ferry terminal at Logan", "Chicago, cargo terminal"):
        assert not [name for _before, name, _after in ways(words) if name not in ("", "Terminal 4")], words


def test_a_name_has_at_most_four_words() -> None:
    assert max(len(name.split()) for _b, name, _a in ways("LGA a b c d e f terminal at X")) == 5
    assert terminals.MOST_WORDS == 4


def test_a_code_in_front_of_a_name_is_in_capitals() -> None:
    """Los Angeles is not Lagos (LOS), and San Diego not only an airport's code."""
    assert ("Los", "Angeles terminal", "") not in ways("Los Angeles terminal")
    assert ("SAN", "Delta terminal", "") in ways("SAN Delta terminal")
    assert ("", "Tom Bradley terminal", " LAX") in ways("Tom Bradley terminal LAX")


def test_the_table_is_near_the_airports_it_says() -> None:
    for code in MAP:
        airport = airports.listed()[code]
        assert all(haversine_km(airport.lat, airport.lon, one.lat, one.lon) < 6 for one in spots(code)), code
