"""Places on the map: turning words into a place, a point into a place, and finding out where
this PC is.

* ``Geo.geocode(text)``: a city, a postal code, an address or a landmark becomes a ``Place``.
  Cities are asked of Open-Meteo's geocoder first (it also tells the time zone); addresses,
  landmarks and whatever it doesn't know go to OpenStreetMap's search (Nominatim), then to
  Photon. "Paris, Texas" and "Austin TX" are understood, and a place of the same name near the
  user wins over a far one of similar size.
  A postal code of digits ("60601") gets its town from Open-Meteo and its own point from
  OpenStreetMap, or from Zippopotam where OpenStreetMap's is missing or lies in another town.
  A state, a province or a nation of the United Kingdom named by itself ("Florida") is no
  place with a weather or a clock: its largest city answers for it, and the place says so
  (``Place.instead_of``). A country named by itself ("Japan") is answered by its capital in
  the same way; ``whole(place)`` tells the two apart.
* ``Geo.reverse(lat, lon)``: the town at a point.
* ``Geo.locate_ip()``: roughly where this PC is, from the address it has on the internet. Five
  services are tried in turn; each is sent nothing but the request itself.
* ``Geo.timezone_of(place)``: the place's time zone, when the geocoder did not say it.
* ``Locator``: where the user is, as the settings say (found automatically, set by hand, or
  not at all), kept between starts, never looked up while a reply waits.

What leaves the PC: the words of the place (to a geocoder; a postal code to up to three of
them), or a point rounded to about a kilometre (to the reverse geocoder and the weather
services). Nothing else, and none of it is written to the log.

Dependency rule: this module imports the standard library and ``oracle.live.net``.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from oracle.live.net import Fetcher, LiveError

__all__ = [
    "Geo", "Locator", "Place", "clean_place", "compass", "haversine_km", "is_here", "parse_coords", "whole",
    "with_article", "zone",
]

log = logging.getLogger(__name__)

MAX_PLACE_CHARS = 120  # of the words sent to a geocoder
GEOCODE_TTL = 24 * 3600.0  # a place does not move
IP_TTL = 15 * 60.0
NEAR_KM = 300.0  # "near the user", for places of the same name
NEAR_FACTOR = 20  # a near place wins over a far one of the same name up to this many times its size
BIG_TOWN = 100_000  # people: a town this big can be meant by its name in another language
NAMESAKE_TOWN = 20_000  # people: a town of a state's name this big can be meant instead of the state
CODE_TOWN_KM = 5.0  # a postal code's own point this close to the centre of a town is in that town
SMALL_TOWN = 10_000  # people: a smaller place far from the user can share its name with a landmark
SAME_SPOT_KM = 30.0  # two services that put a name this close together mean the same place
NEXT_DOOR_KM = 5.0  # this close to a place, a thing is in its time zone
# How well known OpenStreetMap's search says a thing is, from 0 to 1 (seen on a real PC: the White
# House 0.70, the Eiffel Tower 0.62, Wrigley Field 0.56, Golden Gate Bridge 0.54; a village 0.31
# to 0.46; a bookshop 0.16; a street 0.05; a restaurant 0.00).
FAMOUS = 0.5  # this well known: it outshines a small town of the same name far away
NOTABLE = 0.3  # this well known: a real place or sight, not a shop that happens to have the name
SECOND_OPINION_SECONDS = 6.0  # how long a second opinion may take (the first answer is in hand)

OPEN_METEO_GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
NOMINATIM_SEARCH = "https://nominatim.openstreetmap.org/search"
NOMINATIM_REVERSE = "https://nominatim.openstreetmap.org/reverse"
PHOTON_SEARCH = "https://photon.komoot.io/api/"
PHOTON_REVERSE = "https://photon.komoot.io/reverse"
BIGDATACLOUD_REVERSE = "https://api.bigdatacloud.net/data/reverse-geocode-client"
ZIPPOPOTAM = "https://api.zippopotam.us/{country}/{code}"
NWS_POINTS = "https://api.weather.gov/points/{lat},{lon}"

_US = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky",
    "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota",
    "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "PR": "Puerto Rico",
}
_CANADA = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador", "NS": "Nova Scotia", "NT": "Northwest Territories", "NU": "Nunavut",
    "ON": "Ontario", "PE": "Prince Edward Island", "QC": "Quebec", "SK": "Saskatchewan", "YT": "Yukon",
}
_AUSTRALIA = {
    "NSW": "New South Wales", "VIC": "Victoria", "QLD": "Queensland", "WA": "Western Australia",
    "SA": "South Australia", "TAS": "Tasmania", "ACT": "Australian Capital Territory", "NT": "Northern Territory",
}
# The largest city of every state, province and nation that people name as if it were a town.
# (A state has no weather and no clock of its own, and the middle of it is a field or a
# mountain: Hawaii's is the top of Mauna Loa.)
_LARGEST = {
    "US": {
        "Alabama": "Huntsville", "Alaska": "Anchorage", "Arizona": "Phoenix", "Arkansas": "Little Rock",
        "California": "Los Angeles", "Colorado": "Denver", "Connecticut": "Bridgeport", "Delaware": "Wilmington",
        "Florida": "Jacksonville", "Georgia": "Atlanta", "Hawaii": "Honolulu", "Idaho": "Boise",
        "Illinois": "Chicago", "Indiana": "Indianapolis", "Iowa": "Des Moines", "Kansas": "Wichita",
        "Kentucky": "Louisville", "Louisiana": "New Orleans", "Maine": "Portland", "Maryland": "Baltimore",
        "Massachusetts": "Boston", "Michigan": "Detroit", "Minnesota": "Minneapolis", "Mississippi": "Jackson",
        "Missouri": "Kansas City", "Montana": "Billings", "Nebraska": "Omaha", "Nevada": "Las Vegas",
        "New Hampshire": "Manchester", "New Jersey": "Newark", "New Mexico": "Albuquerque", "New York": "New York",
        "North Carolina": "Charlotte", "North Dakota": "Fargo", "Ohio": "Columbus", "Oklahoma": "Oklahoma City",
        "Oregon": "Portland", "Pennsylvania": "Philadelphia", "Rhode Island": "Providence",
        "South Carolina": "Charleston", "South Dakota": "Sioux Falls", "Tennessee": "Nashville", "Texas": "Houston",
        "Utah": "Salt Lake City", "Vermont": "Burlington", "Virginia": "Virginia Beach", "Washington": "Seattle",
        "West Virginia": "Charleston", "Wisconsin": "Milwaukee", "Wyoming": "Cheyenne",
    },
    "CA": {
        "Alberta": "Calgary", "British Columbia": "Vancouver", "Manitoba": "Winnipeg", "New Brunswick": "Moncton",
        "Newfoundland and Labrador": "St. John's", "Nova Scotia": "Halifax", "Northwest Territories": "Yellowknife",
        "Nunavut": "Iqaluit", "Ontario": "Toronto", "Prince Edward Island": "Charlottetown", "Quebec": "Montreal",
        "Saskatchewan": "Saskatoon", "Yukon": "Whitehorse",
    },
    "AU": {
        "New South Wales": "Sydney", "Victoria": "Melbourne", "Queensland": "Brisbane",
        "Western Australia": "Perth", "South Australia": "Adelaide", "Tasmania": "Hobart",
        "Australian Capital Territory": "Canberra", "Northern Territory": "Darwin",
    },
    "GB": {"England": "London", "Scotland": "Glasgow", "Wales": "Cardiff", "Northern Ireland": "Belfast"},
}
_STATE_ALIASES = {"newfoundland": "Newfoundland and Labrador", "nsw": "New South Wales",
                  "pei": "Prince Edward Island", "yukon territory": "Yukon"}
_STATE_COUNTRIES = {"US": "united states", "CA": "canada", "AU": "australia", "GB": "united kingdom"}
# States whose name people mean a town by: New York the city, Quebec the city. (Washington is
# the capital for everybody but the people who live in the state.)
_TOWN_FIRST = frozenset({"new york", "quebec"})
_STATE_SAID = re.compile(r"(?:the\s+)?(?:state|province|commonwealth|territory)\s+of\s+(.+)|(.+?)\s+(?:state|province)",
                         re.IGNORECASE)
# How people write a country when the geocoder's own name for it is another one.
_COUNTRY_ALIASES = {
    "us": "US", "usa": "US", "u s": "US", "u s a": "US", "united states of america": "US", "america": "US",
    "the united states": "US", "the us": "US", "the usa": "US", "the states": "US",
    "uk": "GB", "u k": "GB", "great britain": "GB", "britain": "GB", "the uk": "GB", "the united kingdom": "GB",
    "uae": "AE", "the uae": "AE", "emirates": "AE", "korea": "KR", "south korea": "KR", "north korea": "KP",
    "russia": "RU", "czech republic": "CZ", "holland": "NL", "the netherlands": "NL", "ivory coast": "CI",
    "turkey": "TR", "vietnam": "VN", "taiwan": "TW", "macau": "MO", "the philippines": "PH", "the bahamas": "BS",
    "burma": "MM", "laos": "LA", "syria": "SY", "iran": "IR", "tanzania": "TZ", "bolivia": "BO", "venezuela": "VE",
    "moldova": "MD", "brunei": "BN", "cape verde": "CV", "swaziland": "SZ", "east timor": "TL", "palestine": "PS",
}
# The capital of every country, and of the territories people name like one. It answers for a
# country named by itself as the largest city does for a state: the middle of a country is a
# desert, a mountain or the sea. (Left out on purpose: the places whose capital is in dispute,
# and the lands without a town. They are answered at their middle, and the answer says so.)
# The names are the ones GeoNames gives the towns, since Open-Meteo answers from its data
# ("Nay Pyi Taw", "Ulan Bator"); the table was compared with GeoNames' own in December 2026.
_CAPITALS = {
    "AD": "Andorra la Vella", "AE": "Abu Dhabi", "AF": "Kabul", "AG": "Saint John's", "AI": "The Valley",
    "AL": "Tirana", "AM": "Yerevan", "AO": "Luanda", "AR": "Buenos Aires", "AS": "Pago Pago", "AT": "Vienna",
    "AU": "Canberra", "AW": "Oranjestad", "AX": "Mariehamn", "AZ": "Baku", "BA": "Sarajevo", "BB": "Bridgetown",
    "BD": "Dhaka", "BE": "Brussels", "BF": "Ouagadougou", "BG": "Sofia", "BH": "Manama", "BI": "Gitega",
    "BJ": "Porto-Novo", "BL": "Gustavia", "BM": "Hamilton", "BN": "Bandar Seri Begawan", "BO": "Sucre",
    "BR": "Brasilia", "BS": "Nassau", "BT": "Thimphu", "BW": "Gaborone", "BY": "Minsk", "BZ": "Belmopan",
    "CA": "Ottawa", "CD": "Kinshasa", "CF": "Bangui", "CG": "Brazzaville", "CH": "Bern", "CI": "Yamoussoukro",
    "CK": "Avarua", "CL": "Santiago", "CM": "Yaounde", "CN": "Beijing", "CO": "Bogota", "CR": "San Jose",
    "CU": "Havana", "CV": "Praia", "CW": "Willemstad", "CY": "Nicosia", "CZ": "Prague", "DE": "Berlin",
    "DJ": "Djibouti", "DK": "Copenhagen", "DM": "Roseau", "DO": "Santo Domingo", "DZ": "Algiers", "EC": "Quito",
    "EE": "Tallinn", "EG": "Cairo", "ER": "Asmara", "ES": "Madrid", "ET": "Addis Ababa", "FI": "Helsinki",
    "FJ": "Suva", "FK": "Stanley", "FM": "Palikir", "FO": "Torshavn", "FR": "Paris", "GA": "Libreville",
    "GB": "London", "GD": "Saint George's", "GE": "Tbilisi", "GF": "Cayenne", "GG": "Saint Peter Port",
    "GH": "Accra", "GI": "Gibraltar", "GL": "Nuuk", "GM": "Banjul", "GN": "Conakry", "GP": "Basse-Terre",
    "GQ": "Ciudad de la Paz", "GR": "Athens", "GT": "Guatemala City", "GU": "Hagatna", "GW": "Bissau",
    "GY": "Georgetown", "HK": "Hong Kong", "HN": "Tegucigalpa", "HR": "Zagreb", "HT": "Port-au-Prince",
    "HU": "Budapest",
    "ID": "Jakarta", "IE": "Dublin", "IM": "Douglas", "IN": "New Delhi", "IQ": "Baghdad", "IR": "Tehran",
    "IS": "Reykjavik", "IT": "Rome", "JE": "Saint Helier", "JM": "Kingston", "JO": "Amman", "JP": "Tokyo",
    "KE": "Nairobi", "KG": "Bishkek", "KH": "Phnom Penh", "KI": "Tarawa", "KM": "Moroni", "KN": "Basseterre",
    "KP": "Pyongyang", "KR": "Seoul", "KW": "Kuwait City", "KY": "George Town", "KZ": "Astana", "LA": "Vientiane",
    "LB": "Beirut", "LC": "Castries", "LI": "Vaduz", "LK": "Colombo", "LR": "Monrovia", "LS": "Maseru",
    "LT": "Vilnius", "LU": "Luxembourg", "LV": "Riga", "LY": "Tripoli", "MA": "Rabat", "MC": "Monaco",
    "MD": "Chisinau", "ME": "Podgorica", "MF": "Marigot", "MG": "Antananarivo", "MH": "Majuro", "MK": "Skopje",
    "ML": "Bamako", "MM": "Nay Pyi Taw", "MN": "Ulan Bator", "MO": "Macau", "MP": "Saipan", "MQ": "Fort-de-France",
    "MR": "Nouakchott", "MT": "Valletta", "MU": "Port Louis", "MV": "Male", "MW": "Lilongwe", "MX": "Mexico City",
    "MY": "Kuala Lumpur", "MZ": "Maputo", "NA": "Windhoek", "NC": "Noumea", "NE": "Niamey", "NF": "Kingston",
    "NG": "Abuja", "NI": "Managua", "NL": "Amsterdam", "NO": "Oslo", "NP": "Kathmandu", "NR": "Yaren",
    "NU": "Alofi", "NZ": "Wellington", "OM": "Muscat", "PA": "Panama City", "PE": "Lima", "PF": "Papeete",
    "PG": "Port Moresby", "PH": "Manila", "PK": "Islamabad", "PL": "Warsaw", "PM": "Saint-Pierre",
    "PN": "Adamstown", "PR": "San Juan", "PT": "Lisbon", "PW": "Ngerulmud", "PY": "Asuncion", "QA": "Doha",
    "RE": "Saint-Denis", "RO": "Bucharest", "RS": "Belgrade", "RU": "Moscow", "RW": "Kigali", "SA": "Riyadh",
    "SB": "Honiara", "SC": "Victoria", "SD": "Khartoum", "SE": "Stockholm", "SG": "Singapore", "SH": "Jamestown",
    "SI": "Ljubljana", "SJ": "Longyearbyen", "SK": "Bratislava", "SL": "Freetown", "SM": "San Marino",
    "SN": "Dakar", "SO": "Mogadishu", "SR": "Paramaribo", "SS": "Juba", "ST": "Sao Tome", "SV": "San Salvador",
    "SX": "Philipsburg", "SY": "Damascus", "SZ": "Mbabane", "TC": "Cockburn Town", "TD": "N'Djamena",
    "TG": "Lome", "TH": "Bangkok", "TJ": "Dushanbe", "TL": "Dili", "TM": "Ashgabat", "TN": "Tunis",
    "TO": "Nuku'alofa", "TR": "Ankara", "TT": "Port of Spain", "TV": "Funafuti", "TW": "Taipei", "TZ": "Dodoma",
    "UA": "Kyiv", "UG": "Kampala", "US": "Washington", "UY": "Montevideo", "UZ": "Tashkent", "VA": "Vatican City",
    "VC": "Kingstown", "VE": "Caracas", "VG": "Road Town", "VI": "Charlotte Amalie", "VN": "Hanoi",
    "VU": "Port Vila", "WF": "Mata-Utu", "WS": "Apia", "XK": "Pristina", "YE": "Sanaa", "YT": "Mamoudzou",
    "ZA": "Pretoria", "ZM": "Lusaka", "ZW": "Harare",
}
# The countries whose clocks do not all show the same time, by the time zone tables (the ones
# with towns; Kazakhstan's clocks have agreed since 2024).
SEVERAL_CLOCKS = frozenset({"AU", "BR", "CA", "CD", "CL", "CN", "EC", "ES", "FM", "GL", "ID", "KI", "MN", "MX",
                            "NZ", "PF", "PG", "PT", "RU", "UA", "US"})
# The countries and territories that are one city: nothing needs saying when the city answers.
_CITY_STATES = frozenset({"GI", "HK", "MC", "MO", "SG", "VA"})
# GeoNames' kinds of country ("PCLH" is one that is no more: the Soviet Union).
_COUNTRY_KINDS = frozenset({"PCL", "PCLD", "PCLF", "PCLI", "PCLIX", "PCLS"})
# Names that are said with "the" in a sentence: "the United States", "the Northern Territory".
_ARTICLE = re.compile(r"\b(?:Islands|Isle|Republic|Kingdom|States|Emirates|Territory|Territories|Netherlands|"
                      r"Philippines|Bahamas|Maldives|Seychelles|Comoros|Gambia)\b")
# Words for "where the user is": a tool that is given one of them uses the user's own place.
_HERE = frozenset({
    "here", "near me", "nearby", "near here", "around me", "around here", "me", "my location", "my place",
    "my area", "my city", "my town", "my current location", "current location", "current", "local", "locally",
    "user", "the user", "user location", "users location", "user s location", "the user s location",
    "the users location", "where i am", "where i live", "home", "my home", "this location", "this area", "this city",
    "default", "auto", "none", "null", "unknown", "n a",
})
_INVISIBLE = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e007f]")
_COORDS = re.compile(r"\s*\(?\s*([+-]?\d{1,3}(?:\.\d+)?)\s*°?\s*([NSns])?\s*[,;/ ]\s*([+-]?\d{1,3}(?:\.\d+)?)\s*°?"
                     r"\s*([EWew])?\s*\)?\s*")
# A postal code of digits only ("60601", "60601-1234", "2000", "110001"): which country it is in
# can't be told from the code, so the user's country decides.
_DIGIT_CODE = re.compile(r"(\d{4,6})(?:-\d{4})?")
_METRO = re.compile(r"\s+metropolitan\s+area$", re.IGNORECASE)
_HOUSE = re.compile(r"\d+[a-z]?\s+\S|\S\s+\d+[a-z]?$|\d+\s*(?:st|nd|rd|th)\b", re.IGNORECASE)
# A street by its last word ("Baker Street", "5th Ave", "Hauptstraße") or its first ("Rue de Rivoli").
_STREET_END = re.compile(r"(?:\s(?:st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|ln|lane|hwy|highway|way|"
                         r"court|ct|pkwy|parkway|terrace|strasse|straße|platz|gasse|weg)|stra(?:ss|ß)e)\.?$",
                         re.IGNORECASE)
_STREET_START = re.compile(r"(?:rue|via|calle|avenida|rua|piazza|plaza|place|avenue|boulevard)\s+\S", re.IGNORECASE)


# ---------------------------------------------------------------------------
# A place
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """A point on the map with the names that go with it (outside text: not yet safe for a prompt)."""

    name: str  # the town, or the landmark or address that was asked for
    lat: float
    lon: float
    locality: str = ""  # the town a landmark or address is in ("" when ``name`` is the town)
    region: str = ""  # state, province
    country: str = ""
    country_code: str = ""  # two letters, upper case; "" when not known
    timezone: str = ""  # IANA name; "" when the geocoder did not say
    kind: str = "city"  # "city" | "postcode" | "address" | "poi" | "area" | "country" | "coords" | "ip"
    postcode: str = ""
    detail: str = ""  # the street address of a landmark or address
    source: str = ""  # the id of the service that found it
    instead_of: str = ""  # the state or country that was asked for, when this is its largest city or capital

    def label(self) -> str:
        """"Chicago, Illinois, United States": the names from small to large, none twice."""
        parts: list[str] = []
        for part in (self.name, self.locality, self.region, self.country or self.country_code):
            part = " ".join(str(part or "").split())
            if part and part.casefold() not in (p.casefold() for p in parts):
                parts.append(part)
        return ", ".join(parts) or f"{self.lat:.2f}, {self.lon:.2f}"

    def town(self) -> str:
        """The town's name: the locality of a landmark or address, else the name."""
        return self.locality or self.name

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: object) -> Place | None:
        """A place that was saved with ``as_dict`` (None when it can't be read)."""
        if not isinstance(raw, dict):
            return None
        lat, lon = _number(raw.get("lat")), _number(raw.get("lon"))
        if lat is None or lon is None or not _on_earth(lat, lon):
            return None
        texts = {key: _one_line(raw.get(key), 120) for key in (
            "name", "locality", "region", "country", "timezone", "postcode", "detail", "source", "instead_of")}
        return cls(lat=lat, lon=lon, country_code=_code(raw.get("country_code")),
                   kind=_one_line(raw.get("kind"), 20) or "city", **texts)


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    return None


def _on_earth(lat: float, lon: float) -> bool:
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 and not (lat == 0.0 and lon == 0.0)


def _one_line(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(_INVISIBLE.sub(" ", value).split())[:limit].rstrip()


def _norm(text: object) -> str:
    """For comparing names: lower case, no accents, no punctuation, single spaces."""
    if not isinstance(text, str):
        return ""
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^\w]+", " ", plain.casefold()).split())


def clean_place(text: object) -> str:
    """The words of a place as they are sent to a geocoder: one line, at most 120 characters."""
    if isinstance(text, (list, tuple)):
        text = text[0] if text else ""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        text = str(text)
    out = _one_line(text, MAX_PLACE_CHARS).strip(" ,;.")
    return out


def is_here(text: object) -> bool:
    """True when the words name no place but "where the user is" ("here", "near me", "")."""
    return _norm(clean_place(text)) in _HERE or not clean_place(text)


def parse_coords(text: str) -> tuple[float, float] | None:
    """(lat, lon) for "41.88, -87.63" or "41.88 N 87.63 W"; None for anything else."""
    found = _COORDS.fullmatch(text or "")
    if found is None:
        return None
    lat, lon = float(found.group(1)), float(found.group(3))
    if found.group(2) and found.group(2).upper() == "S":
        lat = -abs(lat)
    if found.group(4) and found.group(4).upper() == "W":
        lon = -abs(lon)
    if "." not in found.group(1) and "." not in found.group(3) and not (found.group(2) or found.group(4)):
        return None  # two whole numbers: a house number and a postal code, not a point
    return (lat, lon) if _on_earth(lat, lon) else None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """The distance between two points along the earth's surface, in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(a)))


_COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def compass(degrees: float) -> str:
    """"NW" for 315: where a wind comes from, or which way a place lies."""
    return _COMPASS[int((degrees % 360) / 45 + 0.5) % 8]


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """The direction from the first point to the second, in degrees from north."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    d = math.radians(lon2 - lon1)
    y = math.sin(d) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(d)
    return math.degrees(math.atan2(y, x)) % 360


def zone(name: object) -> ZoneInfo | None:
    """The time zone of that IANA name, or None (an unknown name, no time zone data)."""
    if not isinstance(name, str) or not name or len(name) > 64 or not re.fullmatch(r"[A-Za-z0-9_+\-/]+", name):
        return None
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - ZoneInfoNotFoundError, ValueError, OSError on odd names
        return None


def looks_like_address(text: str) -> bool:
    """A street address or the like ("1060 W Addison St, Chicago"), not the name of a town."""
    first = text.split(",")[0].strip()
    if _DIGIT_CODE.fullmatch(text.strip()) or not first:
        return False
    return bool(_STREET_END.search(first) or _STREET_START.match(first) or _HOUSE.search(first))


def _region_matches(qualifier: str, row_country: str, row_regions: list[str]) -> bool:
    """"TX" or "Texas" against a row's country and region names."""
    code = qualifier.strip().upper().replace(".", "")
    for table, country in ((_US, "US"), (_CANADA, "CA"), (_AUSTRALIA, "AU")):
        name = table.get(code)
        if name and row_country == country and _norm(name) in row_regions:
            return True
    return code == "DC" and row_country == "US" and any("columbia" in r or r == "washington d c"
                                                        for r in row_regions)


# ---------------------------------------------------------------------------
# The geocoders
# ---------------------------------------------------------------------------


class Geo:
    """Words to places and back (see the module's text). ``fetcher`` is the PC's one
    ``net.Fetcher``."""

    def __init__(self, fetcher: Fetcher) -> None:
        self._net = fetcher
        self._zones: dict[tuple[float, float], str] = {}

    # -- words to a place ------------------------------------------------------

    async def geocode(self, text: object, *, near: Place | None = None, country: str = "") -> Place:
        """The place these words name. ``near``: where the user is (a place of the same name
        close by is preferred); ``country``: the user's country, for a bare postal code.
        Raises ``LiveError``: "notfound" when the geocoders answered and know no such place."""
        query = clean_place(text)
        if not query:
            raise LiveError("notfound")
        coords = parse_coords(query)
        if coords is not None:
            return await self.reverse(*coords, fallback=True)
        if _DIGIT_CODE.fullmatch(query):
            steps = [self._by_code]  # (Photon carries no postal codes: a number would find a house)
        elif looks_like_address(query):
            steps = [self._by_nominatim, self._by_photon]
        else:
            steps = [self._by_open_meteo, self._by_nominatim, self._by_photon]
        errors: list[LiveError] = []
        answered = False
        for step in steps:
            try:
                place = await step(query, near, country)
            except LiveError as exc:
                if exc.kind == "notfound":
                    answered = True
                else:
                    errors.append(exc)
                continue
            if place is not None:
                if place.kind == "country":  # ("Japan": its capital answers for it)
                    return await self._capital(place.country_code, place.name) or place
                return place
            answered = True
        if answered or not errors:
            raise LiveError("notfound")
        raise _worst(errors)

    async def _by_code(self, query: str, near: Place | None, country: str) -> Place | None:
        """A postal code of digits. Which country it is in can't be told from the code: the
        user's country is asked first, and every country when theirs has no such code."""
        found = _DIGIT_CODE.fullmatch(query)
        code = found.group(1) if found is not None else query
        home = country.upper() if re.fullmatch(r"[A-Za-z]{2}", country or "") else ""
        errors: list[LiveError] = []
        place = await self._code_in(code, home, errors)
        if place is None and home and not errors:
            place = await self._code_in(code, "", errors)
        if place is None and errors:
            raise _worst(errors)  # (somebody did not answer: that is not "no such place")
        return place

    async def _code_in(self, code: str, country: str, errors: list[LiveError]) -> Place | None:
        """The code in one country ("": in whichever a service thinks of first). The town and
        its time zone come from Open-Meteo, which knows the codes of some countries but puts
        each at the centre of its town (14 km off in the north of Chicago). The code's own
        point comes from OpenStreetMap; where that is missing or lies in another town (it has
        a few such), from Zippopotam. Without either, the centre of the town it is."""
        town: Place | None = None
        reach = CODE_TOWN_KM
        listed = False  # Open-Meteo answered: it knows the code or it does not
        try:
            rows = [r for r in await self._open_meteo_rows(code, country) if code in (r.get("postcodes") or ())]
            town = _open_meteo_place(rows[0], kind="postcode", postcode=code) if rows else None
            reach = _town_reach(rows[0]) if rows else reach
            listed = True
        except LiveError as exc:
            errors.append(exc)
        where = country or (town.country_code if town is not None else "")
        waiting: Place | None = None  # the map's point for a code that needs a second witness
        for find in (self._code_by_nominatim, self._code_by_zippopotam):
            try:
                spot, names = await find(code, where)
            except LiveError as exc:
                if exc.kind == "notfound":
                    waiting = None  # (the second witness has no such code either)
                elif town is None and waiting is None:  # (with a town known, its centre will do)
                    errors.append(exc)
                continue
            if spot is None:
                continue
            if town is None:
                # Open-Meteo lists the codes of the United States. One it does not know and the
                # map has needs somebody else to know it too: the map holds a few codes that
                # do not exist (99999, somewhere in Ohio).
                if listed and waiting is None and spot.source == "nominatim" and spot.country_code == "US":
                    waiting, where = spot, "US"
                    continue
                return waiting or spot
            far = haversine_km(town.lat, town.lon, spot.lat, spot.lon)
            # A point under the town's own name counts as far out as a town of that size
            # reaches (GeoNames puts 00501 of Holtsville, New York, 36 km east of Holtsville).
            if far <= CODE_TOWN_KM or (_norm(town.name) in names and far <= reach):
                return replace(town, lat=spot.lat, lon=spot.lon, source=spot.source)
        return town or waiting

    async def _code_by_nominatim(self, code: str, country: str) -> tuple[Place | None, set[str]]:
        """(the code's own point, the names of the towns and districts around it)."""
        params: dict[str, Any] = {"postalcode": code, "format": "jsonv2", "addressdetails": 1, "limit": 5,
                                  "accept-language": "en"}
        if country:
            params["countrycodes"] = country.lower()
        obj = await self._net.get_json("nominatim", NOMINATIM_SEARCH, params=params, ttl=GEOCODE_TTL)
        for row in obj if isinstance(obj, list) else ():
            place = nominatim_place(row)
            if place is None or place.kind != "postcode" or place.postcode.replace(" ", "") != code:
                continue
            address = row.get("address") if isinstance(row.get("address"), dict) else {}
            names = {_norm(value) for key, value in address.items()
                     if key not in _NOT_TOWN_KEYS and not str(key).startswith("ISO")}
            return place, names - {""}
        return None, set()

    async def _code_by_zippopotam(self, code: str, country: str) -> tuple[Place | None, set[str]]:
        """The same from Zippopotam (GeoNames' list of postal codes), which needs the country."""
        if not country:
            return None, set()
        obj = await self._net.get_json("zippopotam", ZIPPOPOTAM.format(country=country.lower(), code=code),
                                       ttl=GEOCODE_TTL, max_bytes=200_000)
        rows = obj.get("places") if isinstance(obj, dict) else None
        rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
        names = {_norm(row.get("place name")) for row in rows} - {""}
        for row in rows:
            lat, lon = _number(row.get("latitude")), _number(row.get("longitude"))
            name = _one_line(row.get("place name"), 80)
            if lat is None or lon is None or not _on_earth(lat, lon) or not name:
                continue
            return Place(name=name, lat=lat, lon=lon, region=_one_line(row.get("state"), 80),
                         country=_one_line(obj.get("country"), 80),
                         country_code=_code(obj.get("country abbreviation")) or country.upper(),
                         kind="postcode", postcode=code, source="zippopotam"), names
        return None, set()

    async def _by_open_meteo(self, query: str, near: Place | None, country: str) -> Place | None:
        head, qualifiers = _split_qualifiers(query)
        rows = await self._open_meteo_rows(query, "")
        named = _state_named(query, near)
        if named is not None:
            state, sure = named
            if sure or not _namesake_meant(rows, state, near, country):
                city = await self._largest_city(state)
                if city is not None:
                    return city
        picked = _pick_row(rows, head, qualifiers, near, strict=False)
        # A country named by itself, in the geocoder's words ("Japan") or in other ones ("USA",
        # "Holland"): its capital answers, unless a town of that name is near the user (Holland
        # in Michigan, Lebanon in Pennsylvania).
        other_name = _COUNTRY_ALIASES.get(_norm(query), "")
        if other_name or (picked is not None and _is_country_row(picked)):
            town = _town_near(rows, head, near)
            if town is not None:
                picked = town
            else:
                capital = await self._capital(other_name) if other_name else None
                if capital is not None:
                    return capital
                if picked is not None and _is_country_row(picked):
                    return _open_meteo_place(picked, kind="country")  # (``geocode`` asks for its capital)
        doubt = ""
        if picked is None:
            # "Austin TX", "Paris France", or a comma form the geocoder did not take: ask for
            # the name alone and keep the rows the rest of the words fit.
            for name, rest in _peelings(query):
                rows = await self._open_meteo_rows(name, "")
                picked = _pick_row(rows, name, rest, near, strict=True)
                if picked is not None:
                    break
        elif not qualifiers:
            doubt = _doubt(picked, head, near)
        place = _open_meteo_place(picked) if picked is not None else None
        if place is not None and doubt:
            place = await self._second_opinion(query, place, near, doubt)
        return place

    async def _second_opinion(self, query: str, place: Place, near: Place | None, doubt: str) -> Place:
        """What OpenStreetMap's search makes of a bare name for which Open-Meteo's answer is in
        doubt (see ``_doubt``). Open-Meteo knows towns; OpenStreetMap also knows what is no
        town: "Central Park" is a park in New York before it is a hamlet in Washington State,
        and "Louvre" a museum, not the town of Louvres. Open-Meteo's own answer stands when
        OpenStreetMap has nothing of that name that is better known, or cannot be asked."""
        try:
            rows = await self._nominatim_rows(query, near, timeout=SECOND_OPINION_SECONDS)
        except LiveError:
            return place
        said = _norm(query)
        words = set(said.split())

        def known(row: dict) -> float:
            return _number(row.get("importance")) or 0.0

        if doubt == "small":
            # Of the things called just that (or that and more: "Yosemite National Park"), the
            # best known one: when it is famous and somewhere else, it is what the words mean.
            named = [row for row in rows if _norm(row.get("name")) == said
                     or _norm(row.get("name")).startswith(said + " ")]
            for row in sorted(named, key=known, reverse=True):
                other = nominatim_place(row)
                if other is None:
                    continue
                same = haversine_km(place.lat, place.lon, other.lat, other.lon) <= SAME_SPOT_KM
                return other if known(row) >= FAMOUS and not same else place
            return place
        # No town has the name itself: the first thing with the words in its name that is a real
        # place or sight is what they mean.
        for row in rows:
            if not words <= set(_norm(row.get("name")).split()):
                continue
            other = nominatim_place(row) if known(row) >= NOTABLE else None
            if other is None:
                continue
            beside = haversine_km(place.lat, place.lon, other.lat, other.lon) <= NEXT_DOOR_KM
            return replace(other, timezone=place.timezone) if beside else other
        return place

    async def _largest_city(self, state: _State) -> Place | None:
        """The largest city of a state, as the place that answers for the state."""
        rows = await self._open_meteo_rows(state.city, state.country, count=20)
        rows = [row for row in rows if _row_fits(row, state.name)]
        picked = _pick_row(rows, state.city, [], None, strict=False)
        place = _open_meteo_place(picked) if picked is not None else None
        return replace(place, instead_of=state.name) if place is not None else None

    async def _capital(self, code: str, name: str = "") -> Place | None:
        """The capital of the country with this code, as the place that answers for the country
        (None when the table has none for it, or Open-Meteo cannot be asked or does not find
        it). ``name``: what the country is called; Open-Meteo's own name for it when not given."""
        capital = _CAPITALS.get(code)
        if not capital:
            return None
        try:
            rows = await self._open_meteo_rows(capital, code, count=20)
        except LiveError:
            return None
        rows = [row for row in rows if _code(row.get("country_code")) == code]
        seats = [row for row in rows if str(row.get("feature_code") or "") == "PPLC"]  # (GeoNames: a capital)
        picked = seats[0] if seats else _pick_row(rows, capital, [], None, strict=True)
        place = _open_meteo_place(picked) if picked is not None else None
        if place is None:
            return None
        whole_name = name or place.country
        # (Singapore, Monaco, Luxembourg: the city is the country or has its name. Nothing needs saying.)
        same = not whole_name or code in _CITY_STATES or _norm(place.name) == _norm(whole_name)
        return place if same else replace(place, instead_of=whole_name)

    async def _open_meteo_rows(self, name: str, country: str, *, count: int = 10) -> list[dict]:
        params: dict[str, Any] = {"name": name, "count": count, "language": "en", "format": "json"}
        if re.fullmatch(r"[A-Za-z]{2}", country or ""):
            params["countryCode"] = country.upper()
        obj = await self._net.get_json("open-meteo", OPEN_METEO_GEOCODE, params=params, ttl=GEOCODE_TTL)
        rows = obj.get("results") if isinstance(obj, dict) else None
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    async def _nominatim_rows(self, query: str, near: Place | None, *, timeout: float = 0.0) -> list[dict]:
        params: dict[str, Any] = {"q": query, "format": "jsonv2", "addressdetails": 1, "limit": 5,
                                  "accept-language": "en"}
        if near is not None:  # (a hint, not a fence: results outside the box still come)
            params["viewbox"] = _box(near.lat, near.lon, 150.0)
        more = {"timeout": timeout} if timeout > 0 else {}
        obj = await self._net.get_json("nominatim", NOMINATIM_SEARCH, params=params, ttl=GEOCODE_TTL, **more)
        return [row for row in obj if isinstance(row, dict)] if isinstance(obj, list) else []

    async def _by_nominatim(self, query: str, near: Place | None, country: str) -> Place | None:
        rows = await self._nominatim_rows(query, near)
        for row in rows if looks_like_address(query) else _named_first(rows, query):
            place = nominatim_place(row)
            if place is not None:
                return place
        return None

    async def _by_photon(self, query: str, near: Place | None, country: str) -> Place | None:
        params: dict[str, Any] = {"q": query, "limit": 5, "lang": "en"}
        if near is not None:
            params.update(lat=round(near.lat, 2), lon=round(near.lon, 2))
        obj = await self._net.get_json("photon", PHOTON_SEARCH, params=params, ttl=GEOCODE_TTL)
        features = obj.get("features") if isinstance(obj, dict) else None
        for feature in features if isinstance(features, list) else ():
            place = photon_place(feature)
            if place is not None:
                return place
        return None

    # -- a point to a place ----------------------------------------------------

    async def reverse(self, lat: float, lon: float, *, fallback: bool = False) -> Place:
        """The town at a point (the point is sent rounded to about a kilometre). With
        ``fallback`` a point nobody could name comes back as a place without names; without
        it, raises ``LiveError``."""
        lat, lon = round(lat, 2), round(lon, 2)
        errors: list[LiveError] = []
        for step in (self._reverse_nominatim, self._reverse_photon, self._reverse_bigdatacloud):
            try:
                place = await step(lat, lon)
            except LiveError as exc:
                errors.append(exc)
                continue
            if place is not None:
                return place
        if fallback:
            return Place(name="", lat=lat, lon=lon, kind="coords")
        raise _worst(errors) if errors else LiveError("notfound")

    async def _reverse_nominatim(self, lat: float, lon: float) -> Place | None:
        obj = await self._net.get_json("nominatim", NOMINATIM_REVERSE, ttl=GEOCODE_TTL, params={
            "lat": lat, "lon": lon, "format": "jsonv2", "zoom": 12, "addressdetails": 1, "accept-language": "en"})
        place = nominatim_place(obj) if isinstance(obj, dict) and "error" not in obj else None
        if place is None:
            return None
        # The town the point is in, not the district ("Paris", not "4th Arrondissement").
        address = obj.get("address") if isinstance(obj.get("address"), dict) else {}
        town = next((_one_line(address.get(key), 80) for key in ("city", "town", "village", "municipality", "hamlet")
                     if _one_line(address.get(key), 80)), "")
        return replace(place, name=town or place.name, locality="", lat=lat, lon=lon, kind="coords", detail="")

    async def _reverse_photon(self, lat: float, lon: float) -> Place | None:
        obj = await self._net.get_json("photon", PHOTON_REVERSE, ttl=GEOCODE_TTL,
                                       params={"lat": lat, "lon": lon, "lang": "en"})
        features = obj.get("features") if isinstance(obj, dict) else None
        for feature in features if isinstance(features, list) else ():
            props = feature.get("properties") if isinstance(feature, dict) else None
            if isinstance(props, dict) and _one_line(props.get("city") or props.get("county"), 80):
                return Place(name=_one_line(props.get("city") or props.get("county"), 80), lat=lat, lon=lon,
                             region=_one_line(props.get("state"), 80), country=_one_line(props.get("country"), 80),
                             country_code=_code(props.get("countrycode")), kind="coords", source="photon")
        return None

    async def _reverse_bigdatacloud(self, lat: float, lon: float) -> Place | None:
        obj = await self._net.get_json("bigdatacloud", BIGDATACLOUD_REVERSE, ttl=GEOCODE_TTL,
                                       params={"latitude": lat, "longitude": lon, "localityLanguage": "en"})
        if not isinstance(obj, dict):
            return None
        name = _one_line(obj.get("city") or obj.get("locality"), 80)
        if not name:
            return None
        return Place(name=name, lat=lat, lon=lon, region=_one_line(obj.get("principalSubdivision"), 80),
                     country=_one_line(obj.get("countryName"), 80), country_code=_code(obj.get("countryCode")),
                     kind="coords", source="bigdatacloud")

    # -- where this PC is --------------------------------------------------------

    async def locate_ip(self) -> Place:
        """Roughly where this PC is, from its address on the internet (the town of the
        internet provider's nearest point: often right, sometimes a neighbouring town, and
        wrong behind a VPN). Raises ``LiveError`` when no service answered."""
        errors: list[LiveError] = []
        for service_id, url, read in _IP_SERVICES:
            try:
                obj = await self._net.get_json(service_id, url, ttl=IP_TTL, timeout=8.0, max_bytes=200_000)
            except LiveError as exc:
                errors.append(exc)
                continue
            try:
                place = read(obj) if isinstance(obj, dict) else None
            except (TypeError, ValueError, AttributeError):
                place = None
            if place is not None:
                return replace(place, lat=round(place.lat, 2), lon=round(place.lon, 2), kind="ip", source=service_id)
            errors.append(LiveError("failed", service_id, "an answer without a place"))
        raise _worst(errors)

    # -- time zones --------------------------------------------------------------

    async def timezone_of(self, place: Place) -> str:
        """The place's time zone (IANA name), asking a weather service when the geocoder did
        not say it. "" when nobody could tell."""
        if zone(place.timezone) is not None:
            return place.timezone
        key = (round(place.lat, 1), round(place.lon, 1))
        if key in self._zones:
            return self._zones[key]
        name = ""
        try:
            obj = await self._net.get_json("open-meteo", OPEN_METEO_FORECAST, ttl=GEOCODE_TTL, params={
                "latitude": round(place.lat, 2), "longitude": round(place.lon, 2), "current": "temperature_2m",
                "timezone": "auto", "forecast_days": 1})
            name = obj.get("timezone") if isinstance(obj, dict) and isinstance(obj.get("timezone"), str) else ""
        except LiveError:
            name = ""
        if zone(name) is None and place.country_code in ("US", ""):
            try:
                obj = await self._net.get_json(
                    "nws", NWS_POINTS.format(lat=round(place.lat, 2), lon=round(place.lon, 2)), ttl=GEOCODE_TTL,
                    accept="application/geo+json")
                props = obj.get("properties") if isinstance(obj, dict) else None
                name = props.get("timeZone") if isinstance(props, dict) and isinstance(props.get("timeZone"), str) \
                    else ""
            except LiveError:
                name = ""
        if zone(name) is None:
            return ""
        self._zones[key] = name
        return name


def _worst(errors: list[LiveError]) -> LiveError:
    """The one error that says most about several failed tries: offline only when nobody could
    be reached, else the first failure that is not Oracle's own limit."""
    if errors and all(e.kind == "offline" for e in errors):
        return errors[0]
    for kind in ("blocked", "failed", "limit", "offline"):
        for error in errors:
            if error.kind == kind:
                return LiveError("failed" if kind == "offline" else kind, error.service, error.detail)
    return LiveError("failed")


def _code(value: object) -> str:
    code = _one_line(value, 3).upper()
    return code if re.fullmatch(r"[A-Z]{2}", code) else ""


def _town_reach(row: dict) -> float:
    """How many kilometres from its centre a town of this many people can still have a postal
    code of its own: 10 for a village, 23 for 20,000 people, 30 for 100,000, 40 for a million,
    49 for eight million (Chicago's 60640 is 14 km from the centre of Chicago)."""
    people = _number(row.get("population")) or 0.0
    return 10.0 + 10.0 * math.log10(max(1.0, people / 1000.0))


def _box(lat: float, lon: float, km: float) -> str:
    """A box of ``km`` kilometres around a point, as Nominatim's ``viewbox`` (left,top,right,bottom)."""
    dlat = km / 111.0
    dlon = km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    left, right = max(-180.0, lon - dlon), min(180.0, lon + dlon)
    top, bottom = min(90.0, lat + dlat), max(-90.0, lat - dlat)
    return f"{left:.4f},{top:.4f},{right:.4f},{bottom:.4f}"


def _named_first(rows: list[dict], query: str) -> list[dict]:
    """Nominatim's rows with the one the words name in front. Its first row is usually that one,
    but not always: "O'Hare Airport" comes back with a beacon in the neighbourhood called O'Hare
    first and the airport second. When the first row's own name lacks a word that was asked for
    and a later row's name has them all, the best known of those goes first."""
    words = set(_norm(query.split(",")[0]).split())

    def named(row: dict) -> bool:
        return words <= set(_norm(row.get("name")).split())

    if not rows or not words or named(rows[0]):
        return rows
    fitting = [row for row in rows if named(row)]
    if not fitting:
        return rows
    best = max(fitting, key=lambda row: _number(row.get("importance")) or 0.0)
    return [best, *(row for row in rows if row is not best)]


# Parts of an OpenStreetMap address that are no town or district (for a postal code's surroundings).
_NOT_TOWN_KEYS = frozenset({"postcode", "country", "country_code", "state", "province", "region", "state_district",
                            "house_number", "road"})


@dataclass(frozen=True)
class _State:
    name: str  # "Florida"
    country: str  # "US"
    city: str  # "Jacksonville": its largest city


_STATES = {_norm(name): _State(name, country, city) for country, table in _LARGEST.items()
           for name, city in table.items()}
_STATES.update({alias: _STATES[_norm(name)] for alias, name in _STATE_ALIASES.items()})


def _is_country(words: str, country: str) -> bool:
    said = _norm(words)
    return said in (country.lower(), _STATE_COUNTRIES.get(country, "")) or _COUNTRY_ALIASES.get(said) == country


def _state_named(query: str, near: Place | None) -> tuple[_State, bool] | None:
    """(the state, province or nation these words name by itself, whether they leave no doubt
    about it) or None. "Washington State" and "Georgia, USA" leave none; "Georgia" may be the
    country, and "Ontario" a town in California. None too for the names people mean a town by:
    "New York", "Quebec", and "Washington" for everybody outside that state."""
    for name, rest in (_split_qualifiers(query), *_peelings(query)):
        said = _STATE_SAID.fullmatch(name.strip())
        state = _STATES.get(_norm((said.group(1) or said.group(2)) if said is not None else name))
        if state is None or not all(_is_country(word, state.country) for word in rest):
            continue
        if said is None:
            key = _norm(state.name)
            lives_there = near is not None and near.country_code == state.country and _norm(near.region) == key
            if key in _TOWN_FIRST or (key == "washington" and not lives_there):
                return None
        return state, said is not None or bool(rest)
    return None


def _namesake_meant(rows: list[dict], state: _State, near: Place | None, country: str) -> bool:
    """Is it a town (or a country) of the state's name that the user more likely means? One
    near the user is; and for a state abroad, so is a country of that name ("Georgia" outside
    the United States) and a town in the user's own country ("Florida" in Uruguay)."""
    key = _norm(state.name)
    home = (country or "").upper()
    abroad = home != state.country
    for row in rows:
        if _norm(row.get("name")) != key:
            continue
        sort = str(row.get("feature_code") or "")
        if sort.startswith("PCL"):  # (a country)
            if abroad:
                return True
            continue
        if sort.startswith("ADM") or (_number(row.get("population")) or 0.0) < NAMESAKE_TOWN:
            continue
        if abroad and home and _code(row.get("country_code")) == home:
            return True
        lat, lon = _number(row.get("latitude")), _number(row.get("longitude"))
        if near is not None and lat is not None and lon is not None and \
                haversine_km(near.lat, near.lon, lat, lon) <= NEAR_KM:
            return True
    return False


def _is_country_row(row: dict) -> bool:
    return str(row.get("feature_code") or "") in _COUNTRY_KINDS


def _town_near(rows: list[dict], name: str, near: Place | None) -> dict | None:
    """The largest town of exactly this name near the user, of a size that people who live
    around it mean by the name (None when there is none, or nobody knows where the user is)."""
    if near is None:
        return None
    wanted = _norm(name)
    best: dict | None = None
    for row in rows:
        sort = str(row.get("feature_code") or "")
        size = _number(row.get("population")) or 0.0
        lat, lon = _number(row.get("latitude")), _number(row.get("longitude"))
        if _norm(row.get("name")) != wanted or not sort.startswith("PPL") or size < NAMESAKE_TOWN \
                or lat is None or lon is None or haversine_km(near.lat, near.lon, lat, lon) > NEAR_KM:
            continue
        if best is None or size > (_number(best.get("population")) or 0.0):
            best = row
    return best


def whole(place: Place) -> str:
    """What was asked for when a place answers for something larger than a town: "region" (a
    state, whose largest city this is), "country" (whose capital this is; the country itself,
    at a point in its middle, when ``place.kind`` is "country"), or "" for any other place."""
    if place.kind == "country":
        return "country"
    if not place.instead_of:
        return ""
    state = _STATES.get(_norm(place.instead_of))
    return "region" if state is not None and state.country == place.country_code else "country"


def with_article(name: str) -> str:
    """A state's or country's name as a sentence begins with it: "The United States", "Japan"."""
    name = " ".join(name.split())
    if not name or name.lower().startswith("the ") or _ARTICLE.search(name) is None:
        return name
    return f"The {name}"


def _split_qualifiers(query: str) -> tuple[str, list[str]]:
    """("Paris", ["Texas"]) for "Paris, Texas"."""
    parts = [p.strip() for p in query.split(",") if p.strip()]
    return (parts[0], parts[1:]) if parts else (query, [])


def _peelings(query: str) -> list[tuple[str, list[str]]]:
    """Ways to read the words as a name and what narrows it down: "Paris, Texas" as ("Paris",
    ["Texas"]); "San Jose Costa Rica" as ("San Jose Costa", ["Rica"]), ("San Jose", ["Costa
    Rica"]). At most four, the longest name first."""
    head, qualifiers = _split_qualifiers(query)
    out: list[tuple[str, list[str]]] = []
    if qualifiers:
        out.append((head, qualifiers))
    words = head.split()
    for cut in range(1, min(3, len(words) - 1) + 1):
        out.append((" ".join(words[:-cut]), [" ".join(words[-cut:]), *qualifiers]))
    return out[:4]


def _row_fits(row: dict, qualifier: str) -> bool:
    """Does this word ("Texas", "TX", "France", "UK") narrow the search down to this row?"""
    wanted = _norm(qualifier)
    if not wanted:
        return True
    country = _code(row.get("country_code"))
    regions = [_norm(row.get(key)) for key in ("admin1", "admin2", "admin3", "admin4") if row.get(key)]
    names = regions + [_norm(row.get("country")), country.lower()]
    if wanted in names or _COUNTRY_ALIASES.get(wanted) == country:
        return True
    return _region_matches(qualifier, country, regions) or wanted in (row.get("postcodes") or ())


def _pick_row(rows: list[dict], head: str, qualifiers: list[str], near: Place | None, *,
              strict: bool) -> dict | None:
    """The row of Open-Meteo's answer that the words most likely mean. ``strict``: the rows were
    found by the name alone, so every qualifier must fit one."""
    rows = [r for r in rows if _number(r.get("latitude")) is not None and _number(r.get("longitude")) is not None
            and isinstance(r.get("name"), str) and r["name"].strip()]
    if not rows:
        return None
    def size(row: dict) -> float:
        return max(1.0, _number(row.get("population")) or 1.0)

    wanted = _norm(head)
    exact = [r for r in rows if _norm(r.get("name")) == wanted]
    if exact:
        # The row the service puts first can be the same name in English ("München" finds Munich,
        # then two villages spelled München): a big town stays ahead of namesakes that are tiny
        # beside it.
        lead = rows[0]
        translated = lead not in exact and size(lead) >= BIG_TOWN and \
            all(size(lead) >= NEAR_FACTOR * size(r) for r in exact)
        rows = [lead, *exact] if translated else exact
    elif strict:
        return None
    if qualifiers:
        fitting = [r for r in rows if all(_row_fits(r, q) for q in qualifiers)]
        if fitting:
            rows = fitting
        elif strict:
            return None
    top = rows[0]
    if near is not None and len(rows) > 1:
        close = [r for r in rows if haversine_km(near.lat, near.lon, float(r["latitude"]), float(r["longitude"]))
                 <= NEAR_KM and size(r) * NEAR_FACTOR >= size(top)]
        if close:
            top = min(close, key=lambda r: haversine_km(near.lat, near.lon, float(r["latitude"]),
                                                        float(r["longitude"])))
    return top


def _doubt(row: dict, head: str, near: Place | None) -> str:
    """Why Open-Meteo's pick for a bare name may not be what was meant; "" when there is no
    reason to ask anybody else.

    "other": nothing has the name itself, and the pick's name only begins like it or has more
    words ("Louvre" finds the town of Louvres, "Navy Pier" a park called Navy Pier Park). A pick
    with quite another name is the same place in another language or by its short name
    ("München" finds Munich, "JFK" the airport), and so is a big town: no doubt about those.

    "small": the pick has the name, but it is a small place far from the user, which a sight of
    the same name can outshine ("Central Park" finds a hamlet of 2,700 in Washington State)."""
    size = _number(row.get("population")) or 0.0
    name, said = _norm(row.get("name")), _norm(head)
    if not name or not said:
        return ""
    if name != said:
        alike = name.startswith(said) or set(said.split()) < set(name.split())
        return "other" if alike and size < BIG_TOWN else ""
    lat, lon = _number(row.get("latitude")), _number(row.get("longitude"))
    if size >= SMALL_TOWN or lat is None or lon is None:
        return ""
    if near is not None and haversine_km(near.lat, near.lon, lat, lon) <= NEAR_KM:
        return ""
    return "small"


def _open_meteo_place(row: dict, *, kind: str = "city", postcode: str = "") -> Place | None:
    lat, lon = _number(row.get("latitude")), _number(row.get("longitude"))
    if lat is None or lon is None or not _on_earth(lat, lon):
        return None
    tz = row.get("timezone") if zone(row.get("timezone")) is not None else ""
    name = _one_line(row.get("name"), 80)
    if str(row.get("feature_code") or "").startswith("PPL"):
        # (Open-Meteo calls the city of Billings, Montana, "Billings Metropolitan Area".)
        name = _METRO.sub("", name) or name
    return Place(name=name, lat=lat, lon=lon, region=_one_line(row.get("admin1"), 80),
                 country=_one_line(row.get("country"), 80), country_code=_code(row.get("country_code")),
                 timezone=tz, kind=kind, postcode=postcode, source="open-meteo")


_TOWN_KEYS = ("city", "town", "village", "hamlet", "municipality", "suburb", "county")
_NOMINATIM_TOWNS = {"city", "town", "village", "hamlet", "municipality", "suburb", "neighbourhood", "quarter",
                    "borough", "city_district", "administrative", "county", "state", "country", "island"}


def nominatim_place(row: object) -> Place | None:
    """A row of Nominatim's search answer (``format=jsonv2`` with ``addressdetails=1``)."""
    if not isinstance(row, dict):
        return None
    lat, lon = _number(row.get("lat")), _number(row.get("lon"))
    if lat is None or lon is None or not _on_earth(lat, lon):
        return None
    address = row.get("address") if isinstance(row.get("address"), dict) else {}
    category, sort = _one_line(row.get("category"), 40), _one_line(row.get("type"), 40)
    name = _one_line(row.get("name"), 100)
    town = next((_one_line(address.get(key), 80) for key in _TOWN_KEYS if _one_line(address.get(key), 80)), "")
    whose = _one_line(row.get("addresstype"), 40)
    if sort == "postcode" or whose == "postcode":
        kind = "postcode"
    elif whose == "country" and category in ("place", "boundary"):
        kind = "country"
    elif category in ("place", "boundary") and sort in _NOMINATIM_TOWNS:
        kind = "city" if category == "place" else "area"
    elif category in ("highway", "building", "place"):
        kind = "address"
    else:
        kind = "poi"
    street = " ".join(part for part in (_one_line(address.get("house_number"), 20),
                                        _one_line(address.get("road"), 80)) if part)
    if not name:
        name = street or town or _one_line(str(row.get("display_name") or "").split(",")[0], 100)
    if kind == "postcode" and town:
        name = town
    if not name:
        return None
    return Place(name=name, lat=lat, lon=lon,
                 locality="" if kind in ("city", "area", "postcode", "country") or _norm(town) == _norm(name)
                 else town,
                 region=_one_line(address.get("state") or address.get("province") or address.get("region"), 80),
                 country=_one_line(address.get("country"), 80), country_code=_code(address.get("country_code")),
                 kind=kind, postcode=_one_line(address.get("postcode"), 16),
                 detail=street if kind in ("address", "poi") and _norm(street) != _norm(name) else "",
                 source="nominatim")


_PHOTON_TOWNS = {"city", "district", "locality", "county", "state"}


def photon_place(feature: object) -> Place | None:
    """A feature of Photon's answer."""
    if not isinstance(feature, dict):
        return None
    props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
    geometry = feature.get("geometry") if isinstance(feature.get("geometry"), dict) else {}
    coords = geometry.get("coordinates")
    if not isinstance(coords, list) or len(coords) < 2:
        return None
    lon, lat = _number(coords[0]), _number(coords[1])
    if lat is None or lon is None or not _on_earth(lat, lon):
        return None
    sort = _one_line(props.get("type"), 40)
    town = _one_line(props.get("city") or props.get("county"), 80)
    street = " ".join(part for part in (_one_line(props.get("housenumber"), 20),
                                        _one_line(props.get("street"), 80)) if part)
    name = _one_line(props.get("name"), 100) or street or town
    if not name:
        return None
    if sort == "country":
        kind = "country"
    else:
        kind = "city" if sort in _PHOTON_TOWNS else ("address" if sort in ("house", "street")
                                                     and not props.get("name") else "poi")
    return Place(name=name, lat=lat, lon=lon,
                 locality="" if kind in ("city", "country") or _norm(town) == _norm(name) else town,
                 region=_one_line(props.get("state"), 80), country=_one_line(props.get("country"), 80),
                 country_code=_code(props.get("countrycode")), kind=kind,
                 postcode=_one_line(props.get("postcode"), 16),
                 detail=street if kind not in ("city", "country") and _norm(street) != _norm(name) else "",
                 source="photon")


# -- the services that tell where an internet address is ------------------------


def _ip_place(obj: dict, *, city: str, region: str, country: str, code: str, lat: object, lon: object,
              tz: object, postcode: str = "") -> Place | None:
    latitude, longitude = _number(lat), _number(lon)
    name = _one_line(obj.get(city), 80)
    if latitude is None or longitude is None or not _on_earth(latitude, longitude) or not name:
        return None
    country_name = _one_line(obj.get(country), 80) if country else ""
    country_code = _code(obj.get(code)) if code else ""
    if not country_code and len(country_name) == 2:  # (a service that gives only the two letters)
        country_code, country_name = _code(country_name), ""
    return Place(name=name, lat=latitude, lon=longitude, region=_one_line(obj.get(region), 80),
                 country=country_name, country_code=country_code,
                 timezone=tz if isinstance(tz, str) and zone(tz) is not None else "",
                 postcode=_one_line(obj.get(postcode), 16) if postcode else "")


def _read_ipwho(obj: dict) -> Place | None:
    if obj.get("success") is False:
        return None
    tz = obj.get("timezone") if isinstance(obj.get("timezone"), dict) else {}
    return _ip_place(obj, city="city", region="region", country="country", code="country_code",
                     lat=obj.get("latitude"), lon=obj.get("longitude"), tz=tz.get("id"), postcode="postal")


def _read_geojs(obj: dict) -> Place | None:
    return _ip_place(obj, city="city", region="region", country="country", code="country_code",
                     lat=obj.get("latitude"), lon=obj.get("longitude"), tz=obj.get("timezone"))


def _read_ipapi_is(obj: dict) -> Place | None:
    inner = obj.get("location") if isinstance(obj.get("location"), dict) else None
    if inner is not None:  # (the long form of the answer)
        return _ip_place(inner, city="city", region="state", country="country", code="country_code",
                         lat=inner.get("latitude"), lon=inner.get("longitude"), tz=inner.get("timezone"),
                         postcode="zip")
    return _ip_place(obj, city="city", region="region", country="country", code="",
                     lat=obj.get("lat"), lon=obj.get("lon"), tz=obj.get("timezone"))


def _read_ifconfig(obj: dict) -> Place | None:
    return _ip_place(obj, city="city", region="region_name", country="country", code="country_iso",
                     lat=obj.get("latitude"), lon=obj.get("longitude"), tz=obj.get("time_zone"), postcode="zip_code")


def _read_ipinfo(obj: dict) -> Place | None:
    loc = obj.get("loc") if isinstance(obj.get("loc"), str) else ""
    lat, _, lon = loc.partition(",")
    return _ip_place(obj, city="city", region="region", country="", code="country", lat=lat, lon=lon,
                     tz=obj.get("timezone"), postcode="postal")


_IP_SERVICES: tuple[tuple[str, str, Callable[[dict], Place | None]], ...] = (
    ("ipwho", "https://ipwho.is/", _read_ipwho),
    ("geojs", "https://get.geojs.io/v1/ip/geo.json", _read_geojs),
    ("ipapi-is", "https://api.ipapi.is/", _read_ipapi_is),
    ("ifconfig", "https://ifconfig.co/json", _read_ifconfig),
    ("ipinfo", "https://ipinfo.io/json", _read_ipinfo),
)


# ---------------------------------------------------------------------------
# Where the user is
# ---------------------------------------------------------------------------

MODES = ("auto", "manual", "off")
AUTO_FRESH = 6 * 3600.0  # seconds an automatic place is good before it is looked up again
RETRY_AFTER = 10 * 60.0  # seconds before a failed lookup is tried again by itself

MSG_OFF = "Oracle doesn't use a location."
MSG_NOT_YET = "Oracle hasn't looked yet."
MSG_AUTO = "Found from this computer's internet connection. It is approximate."
MSG_MANUAL = "Set by you."
MSG_MANUAL_WHOLE = "{whole} is a whole region, so Oracle uses its largest city."
MSG_MANUAL_COUNTRY = "{whole} is a whole country or region, so Oracle uses its capital."
MSG_MANUAL_MIDDLE = "{whole} is a whole country or region, so Oracle uses a point in the middle of it."
MSG_MANUAL_TOWN = "Type a town for another part of it."
MSG_MANUAL_EMPTY = "Type a city, an address or a postal code."
MSG_MANUAL_UNKNOWN = "Oracle couldn't find that place. Try a city and country, or a postal code."
MSG_AUTO_FAILED = "Oracle couldn't find out where this computer is. You can type your place instead."
MSG_AUTO_OFFLINE = "Oracle couldn't look: this computer doesn't seem to be connected to the internet."
MSG_AUTO_UNSURE = ("This computer's internet connection points to {place}, but its clock is set to another time "
                   "zone, so Oracle isn't using that (a VPN does this). You can type your place instead.")
# The same sentences for a page on another device than this computer (a paired phone, say). There
# "this computer" would be the phone, and nothing can be typed or checked from it.
_AWAY = {
    MSG_AUTO: "Found from the internet connection of the computer running Oracle. It is approximate.",
    MSG_MANUAL: "Set on the computer running Oracle.",
    MSG_MANUAL_EMPTY: "No place has been typed yet on the computer running Oracle.",
    MSG_MANUAL_UNKNOWN: "Oracle couldn't find the place typed on the computer running Oracle.",
    MSG_AUTO_FAILED: "Oracle couldn't find out where the computer running Oracle is.",
    MSG_AUTO_OFFLINE: "Oracle couldn't look: the computer running Oracle doesn't seem to be connected to the "
                      "internet.",
}
MSG_AUTO_UNSURE_AWAY = ("The internet connection of the computer running Oracle points to {place}, but that "
                        "computer's clock is set to another time zone, so Oracle isn't using it (a VPN does this).")


def said_away(message: str) -> str:
    """One of the sentences above as a page on another device than this computer reads it
    (itself when it is the same there)."""
    return _AWAY.get(message, message)


def _local_offset() -> timedelta | None:
    return datetime.now().astimezone().utcoffset()


class Locator:
    """Where the user is (see the module's text).

    ``settings()`` returns the current settings: ``liveInfo`` (off: no location at all),
    ``location`` ("auto": found from the PC's internet address; "manual": the words of
    ``locationPlace``; "off") and ``locationPlace``. ``load()`` and ``save(state)`` keep what
    was found between starts (``config.ToolState``). ``on_change()`` is called when the place
    or its message changed. ``country()`` is the country the PC is set to (two letters, "" when
    it does not say): a postal code typed by hand is looked for there first. For tests:
    ``wall`` (seconds since 1970) and ``local_offset`` (the PC clock's distance from UTC).

    * ``current()``: the place to use now, or None. Never waits for anything.
    * ``status()``: what Settings shows.
    * ``refresh(force)``: look now (``force``: even when what is known is fresh).
    * ``kick()``: start a look in the background when what is known is old; cheap, for every
      reply.
    * ``settle()``: the place after waiting a moment for a look that is under way."""

    def __init__(self, geo: Geo, *, settings: Callable[[], dict], load: Callable[[], dict] | None = None,
                 save: Callable[[dict], None] | None = None, on_change: Callable[[], None] | None = None,
                 country: Callable[[], str] | None = None, wall: Callable[[], float] = time.time,
                 local_offset: Callable[[], timedelta | None] = _local_offset) -> None:
        self._geo = geo
        self._settings = settings
        self._save = save
        self._on_change = on_change
        self._country = country
        self._wall = wall
        self._local_offset = local_offset
        raw = load() if load is not None else {}
        self._state: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
        self._task: asyncio.Task | None = None
        self._tried: tuple[str, str, float] = ("", "", 0.0)  # the settings last looked up, and when

    # -- the settings ----------------------------------------------------------

    def _wanted(self) -> tuple[str, str]:
        """(mode, the words of a place set by hand) as the settings say now."""
        try:
            settings = self._settings()
        except Exception:  # noqa: BLE001 - no settings: no location
            return "off", ""
        if settings.get("liveInfo") is not True:
            return "off", ""
        mode = settings.get("location")
        mode = mode if mode in MODES else "auto"
        return mode, clean_place(settings.get("locationPlace")) if mode == "manual" else ""

    def _known(self) -> tuple[Place | None, float]:
        """(the place that was found for the settings as they are now, when) or (None, 0)."""
        mode, query = self._wanted()
        state = self._state
        if mode == "off" or state.get("mode") != mode or (mode == "manual" and state.get("query") != query):
            return None, 0.0
        at = _number(state.get("at")) or 0.0
        return Place.from_dict(state.get("place")), at

    # -- what is known -----------------------------------------------------------

    def current(self) -> Place | None:
        place, _at = self._known()
        if place is None or self._state.get("sure") is False:
            return None
        return place

    def status(self, *, here: bool = True) -> dict[str, Any]:
        """``{"mode", "place", "message", "ok", "at", "looking"}``: ``place`` is the label of the
        place in use ("" for none), ``message`` one sentence about it, ``at`` when it was found
        (ISO 8601, "" for never). ``here``: the sentence is read on this computer itself; False
        for a page on another device, which gets it in words that are right there."""
        mode, query = self._wanted()
        place, at = self._known()
        looking = self._task is not None and not self._task.done()
        if mode == "off":
            message = MSG_OFF
        elif mode == "manual" and not query:
            message = MSG_MANUAL_EMPTY
        elif place is None:
            same = self._state.get("mode") == mode and (mode != "manual" or self._state.get("query") == query)
            message = (str(self._state.get("problem") or "") if same else "") or MSG_NOT_YET
        elif self._state.get("sure") is False:
            message = (MSG_AUTO_UNSURE if here else MSG_AUTO_UNSURE_AWAY).format(place=place.label())
        else:
            message = MSG_MANUAL if mode == "manual" else MSG_AUTO
        if not here:
            message = said_away(message)
        if mode == "manual" and place is not None and whole(place):  # ("Florida" or "Japan" was typed)
            sentence = MSG_MANUAL_MIDDLE if place.kind == "country" else \
                MSG_MANUAL_WHOLE if whole(place) == "region" else MSG_MANUAL_COUNTRY
            message += " " + sentence.format(whole=with_article(place.instead_of or place.name)) + \
                (f" {MSG_MANUAL_TOWN}" if here else "")
        used = self.current()
        when = datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds") if at > 0 else ""
        return {"mode": mode, "place": used.label() if used is not None else "", "message": message,
                "ok": used is not None, "at": when, "looking": looking}

    def stale(self) -> bool:
        """What is known should be looked up again (or was never looked up)."""
        mode, query = self._wanted()
        if mode == "off" or (mode == "manual" and not query):
            return False
        place, at = self._known()
        now = self._wall()
        # (A look that failed is not repeated at once; a look for other settings doesn't count.)
        waited = now - self._tried[2] if self._tried[:2] == (mode, query) else math.inf
        if place is None:
            return waited >= RETRY_AFTER
        if mode == "manual":
            return False
        return now - at >= AUTO_FRESH and waited >= RETRY_AFTER

    def kick(self) -> None:
        """Look in the background when it is time to. Never raises."""
        try:
            if not self.stale() or (self._task is not None and not self._task.done()):
                return
            self._task = asyncio.get_running_loop().create_task(self.refresh())
            self._task.add_done_callback(lambda task: task.cancelled() or task.exception())
        except RuntimeError:
            return  # (no event loop: the next reply asks again)

    async def settle(self, timeout: float = 8.0) -> Place | None:
        """The place to use, after waiting (at most ``timeout`` seconds) for a look that is due
        or under way. For a tool that needs the place in a reply that came before it was found."""
        self.kick()
        task = self._task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout)
            except asyncio.TimeoutError:
                pass  # (the look goes on; this reply does without)
            except Exception:  # noqa: BLE001 - the look failed: no place
                log.debug("Finding the location failed.", exc_info=True)
        return self.current()

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001 - on the way out
                pass

    # -- looking -----------------------------------------------------------------

    async def refresh(self, *, force: bool = False) -> dict[str, Any]:
        """Find the place the settings ask for and remember it. Returns ``status()``."""
        mode, query = self._wanted()
        if mode == "off" or (mode == "manual" and not query):
            return self.status()
        if not force and not self.stale():
            return self.status()
        self._tried = (mode, query, self._wall())
        before = (self.current(), self.status()["message"])
        try:
            if mode == "manual":
                place = await self._geo.geocode(query, country=self._home_country())
                if not place.timezone:
                    place = replace(place, timezone=await self._geo.timezone_of(place))
                self._remember(mode, query, place, sure=True)
            else:
                place = await self._geo.locate_ip()
                self._remember(mode, "", place, sure=self._clock_agrees(place))
        except LiveError as exc:
            if exc.kind == "notfound" and mode == "manual":
                self._remember(mode, query, None, problem=MSG_MANUAL_UNKNOWN)
            elif self._known()[0] is None:  # (an older place stays in use over a failed look)
                self._remember(mode, query, None,
                               problem=MSG_AUTO_OFFLINE if exc.kind == "offline" else MSG_AUTO_FAILED)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a lookup must never break what called it
            log.warning("Finding the location failed unexpectedly.", exc_info=True)
        if (self.current(), self.status()["message"]) != before and self._on_change is not None:
            try:
                self._on_change()
            except Exception:  # noqa: BLE001
                log.debug("on_change failed", exc_info=True)
        return self.status()

    def _home_country(self) -> str:
        try:
            country = self._country() if self._country is not None else ""
        except Exception:  # noqa: BLE001 - not known: the place is looked for everywhere
            return ""
        return country if isinstance(country, str) and re.fullmatch(r"[A-Za-z]{2}", country) else ""

    def _clock_agrees(self, place: Place) -> bool:
        """False when the PC's clock is in another time zone than the place its internet
        address points to: the address is then a VPN's or a far-away provider's, not the PC's."""
        tz = zone(place.timezone)
        try:
            local = self._local_offset()
        except Exception:  # noqa: BLE001
            local = None
        if tz is None or local is None:
            return True
        there = datetime.now(timezone.utc).astimezone(tz).utcoffset()
        return there is None or there == local

    def _remember(self, mode: str, query: str, place: Place | None, *, sure: bool = True,
                  problem: str = "") -> None:
        self._state = {"mode": mode, "query": query, "place": place.as_dict() if place is not None else None,
                       "at": self._wall() if place is not None else 0, "sure": bool(sure), "problem": problem}
        if self._save is not None:
            try:
                self._save(dict(self._state))
            except Exception:  # noqa: BLE001 - it is looked up again after the next start
                log.warning("Saving the location failed.", exc_info=True)
