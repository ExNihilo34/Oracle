"""Places on the map: turning words into a place, a point into a place, and finding out where
this PC is.

* ``Geo.geocode(text)``: a city, a postal code, an address or a landmark becomes a ``Place``.
  Cities are asked of Open-Meteo's geocoder first (it also tells the time zone); addresses,
  landmarks and whatever it doesn't know go to OpenStreetMap's search (Nominatim), then to
  Photon. "Paris, Texas" and "Austin TX" are understood, and a place of the same name near the
  user wins over a far one of similar size.
  A name by itself that is no big town and nothing in the user's own area ("Central Park",
  "Yosemite", "Oahu") gets a second opinion: Wikipedia says what the name stands for and where
  that is, OpenStreetMap how well known each thing of the name is (see ``Geo._meant``). A few
  short names nobody settles ("LA", "DC", "Vegas") are in a table of their own. Three letters
  are asked about as an abbreviation: "LAX" is the airport, not the city that has the letters
  among its names (``Geo._by_letters``). Where several large towns have one name, or a town in
  the user's own country has the name of a larger one abroad ("Santa Fe", "Valencia"), Wikipedia
  is asked which one the name stands for, and the place names the others (``Place.others``).
  An airport goes by the names people use for it ("O'Hare", "Chicago airport", "the airport"):
  ``oracle.live.airports`` says which one is meant, and its code finds its point (``Geo._airport``).
  A postal code of digits ("60601") gets its town from Open-Meteo and its own point from
  OpenStreetMap, or from Zippopotam where OpenStreetMap's is missing or lies in another town.
  The user's own country is asked first (Puerto Rico and the other territories of the United
  States count as the United States); a code it does not have is looked for everywhere, and
  the place then says that it was found abroad (``Place.not_in``).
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
them; a name by itself also to Wikipedia, which gets nothing else), or a point rounded to
about a kilometre (to the reverse geocoder and the weather services). With the words, the two
map services get a rough idea of where the user is, so that what is near comes first:
OpenStreetMap's search a box 300 km wide whose middle is the user's place rounded to some
10 km, Photon the place rounded to about a kilometre. Nothing else, and none of it is written
to the log.

Dependency rule: this module imports the standard library, ``oracle.live.net``,
``oracle.live.airports`` and ``oracle.live.words``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from oracle.live import airports
from oracle.live.net import Fetcher, LiveError
from oracle.live.words import norm as _norm
from oracle.live.words import plain as _plain
from oracle.live.words import without_codes

__all__ = [
    "Geo", "Locator", "Place", "SPOTS", "clean_place", "compass", "haversine_km", "is_here", "parse_coords", "whole",
    "with_article", "zone",
]

log = logging.getLogger(__name__)

MAX_PLACE_CHARS = 120  # of the words sent to a geocoder
GEOCODE_TTL = 24 * 3600.0  # a place does not move
IP_TTL = 15 * 60.0
NEAR_KM = 300.0  # "near the user", for places of the same name
NEAR_FACTOR = 20  # one in the user's own area wins over a far one of the same name up to this many times its size
OWN_STATE = 2.0  # a town in the user's own state draws them like one this many times its size (``_pull``)
OWN_COUNTRY = 2.0  # and so does one in their own country, beside a town abroad
OUTDRAWS = 7.0  # a near town is meant instead of a far larger one when it draws them this many times as strongly
BEYOND_DOUBT = 36_000  # people: a smaller town than this has to draw them more strongly still to be meant unasked
WORTH_A_WORD = 1 / 3  # a near town that draws them this strongly beside the one that is meant is named with it
OWN_AREA = 4.0  # a town in the user's own area is meant before one further off that draws them less than this many times
ABOUT_AS_LARGE = 0.85  # a town at home with this share of a famous one's people is meant before it
NAMESAKES = 30  # how many places of a name Open-Meteo is asked for
BIG_TOWN = 100_000  # people: a town this big can be meant by its name in another language
NAMESAKE_TOWN = 20_000  # people: a town of a state's name this big can be meant instead of the state
TINY_BESIDE = 100  # that many times smaller than the one abroad, a town in a state is hardly meant by two letters
SIZEABLE_TOWN = 50_000  # people: a town this big can be meant beside a larger one of the same name and country
METROPOLIS = 1_000_000  # people: a capital this big is what its name means, in every country
RIVAL_SHARE = 0.4  # a big town with this share of another one's people can be meant by their name just as well
HOME_FACTOR = 7  # where nothing else says which town is meant, one at home wins over one abroad this many times its size
MUCH_NEARER = 2.0  # and one of several at home that has this many times the people per kilometre of the way
AIRPORT_KM = 80.0  # an airport this close to a city can be the city's
CODE_TOWN_KM = 5.0  # a postal code's own point this close to the centre of a town is in that town
CODE_AGREE_KM = 100.0  # two services that put a postal code this close together mean the same code
SMALL_TOWN = 10_000  # people: a smaller place far from the user can share its name with a landmark
VILLAGE = 1_000  # people: a place this small can still be where somebody wants to go
SAME_SPOT_KM = 30.0  # two services that put a name this close together mean the same place
NEXT_DOOR_KM = 5.0  # this close to a place, a thing is in its time zone
FIELD_KM = 10.0  # what a service has under an airport's code this close to where it is listed is that airport
OWN_FIELD_KM = 60.0  # an airfield of a town's name this close to the town is the town's
LONG_WAY_KM = 500.0  # where no airport is within reach, the nearest one this far away has to do
WORTH_NAMING = 0.1  # another airport that draws people this strongly beside the one that is meant is named with it
# How well known OpenStreetMap's search says a thing is, from 0 to 1 (seen on a real PC: the White
# House 0.70, the Eiffel Tower 0.62, Wrigley Field 0.56, Golden Gate Bridge 0.54; a village 0.31
# to 0.46; a bookshop 0.16; a street 0.05; a restaurant 0.00).
# Asked without a hint of where the user is (seen on a real PC): Harvard University 0.83,
# Hollywood 0.74, Central Park 0.61, Yosemite National Park 0.59, the Taj Mahal 0.58; a city of
# 150,000 people 0.58, a town of 37,000 0.50, small towns 0.40 to 0.47, hamlets around 0.3.
FAMOUS = 0.5  # this well known: it can be what a name means instead of a town of that name
ALIAS_FAMOUS = 0.6  # this well known: it can be meant by a short or other name of it ("LA", "Rio")
CLEARLY = 0.1  # better known than a town of the name by this much: it outshines the town
LOCAL_SIGHT = 0.4  # this well known and near the user: what people there mean by the name
NOTABLE = 0.3  # this well known: a real place or sight, not a shop that happens to have the name
SECOND_OPINION_SECONDS = 6.0  # how long a second opinion may take (the first answer is in hand)
HOME_KM = 50.0  # the user's own area: a place of the name this close is the one they mean
WIDE_KM = 20.0  # a thing this many kilometres across is an area, not a spot in a town
TOWN_AT_IT = 2.5  # a town of such a thing's own name is where people go to see it, up to this many times its width away
TOWN_AT_IT_KM = 100.0  # and no further than this
MAX_REACH_KM = 1000.0  # however large an article says a thing is, it reaches no further than this

# The kinds of places that are a spot of their own, and not the middle of a town or a state.
SPOTS = frozenset({"address", "poi", "airport"})

OPEN_METEO_GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
NOMINATIM_SEARCH = "https://nominatim.openstreetmap.org/search"
NOMINATIM_REVERSE = "https://nominatim.openstreetmap.org/reverse"
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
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
    "nz": "NZ", "png": "PG", "ksa": "SA", "rsa": "ZA", "prc": "CN", "drc": "CD", "dr congo": "CD", "the drc": "CD",
    "russia": "RU", "czech republic": "CZ", "holland": "NL", "the netherlands": "NL", "netherlands": "NL",
    "ivory coast": "CI", "bahamas": "BS", "the gambia": "GM", "gambia": "GM",
    "turkey": "TR", "vietnam": "VN", "taiwan": "TW", "macau": "MO", "the philippines": "PH", "the bahamas": "BS",
    "burma": "MM", "laos": "LA", "syria": "SY", "iran": "IR", "tanzania": "TZ", "bolivia": "BO", "venezuela": "VE",
    "moldova": "MD", "brunei": "BN", "cape verde": "CV", "swaziland": "SZ", "east timor": "TL", "palestine": "PS",
    "us virgin islands": "VI", "usvi": "VI", "virgin islands": "VI", "bvi": "VG",
}
# Short names and nicknames of towns that no service settles (seen on a real PC: "LA" was a
# village in Cambodia, "Vegas" one in Peru, "Rio" Riobamba in Ecuador, "Indy" a village in
# Norway, and Wikipedia calls "DC", "SF" and "Rio" several things). Each stands for words the
# geocoder does resolve. A town that really has the name near the user still wins (Nola in Italy).
_NICKNAMES = {
    "dc": "Washington, DC", "d c": "Washington, DC", "la": "Los Angeles, California",
    "l a": "Los Angeles, California", "city of angels": "Los Angeles, California",
    "sf": "San Francisco, California", "s f": "San Francisco, California", "san fran": "San Francisco, California",
    "vegas": "Las Vegas, Nevada", "sin city": "Las Vegas, Nevada", "nola": "New Orleans, Louisiana",
    "big easy": "New Orleans, Louisiana", "the big easy": "New Orleans, Louisiana",
    "indy": "Indianapolis, Indiana", "big apple": "New York City", "the big apple": "New York City",
    "windy city": "Chicago, Illinois", "the windy city": "Chicago, Illinois", "chi town": "Chicago, Illinois",
    "motor city": "Detroit, Michigan", "beantown": "Boston, Massachusetts", "music city": "Nashville, Tennessee",
    "mile high city": "Denver, Colorado", "kl": "Kuala Lumpur, Malaysia", "hk": "Hong Kong",
    "rio": "Rio de Janeiro, Brazil", "cabo": "Cabo San Lucas, Mexico", "bombay": "Mumbai, India",
    "saigon": "Ho Chi Minh City, Vietnam",
    # Letters that people say for the city itself, though they are the code of its airport too.
    # (Any other three letters are asked about: see ``Geo._by_letters``.)
    "nyc": "New York City", "atl": "Atlanta, Georgia", "slc": "Salt Lake City, Utah",
    "okc": "Oklahoma City, Oklahoma", "stl": "St. Louis, Missouri", "abq": "Albuquerque, New Mexico",
    "phx": "Phoenix, Arizona", "mke": "Milwaukee, Wisconsin", "jax": "Jacksonville, Florida",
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
# The lands Open-Meteo gives two letters for and no name: those of its answers on a real PC, and
# the few of their kind that were not among them. With the names the place reads "Oranjestad,
# Aruba", not "Oranjestad, AW", and "Hamilton, Bermuda" is found among the towns called Hamilton.
_UNNAMED = {
    "AI": "Anguilla", "AQ": "Antarctica", "AS": "American Samoa", "AW": "Aruba", "AX": "Åland Islands",
    "BL": "Saint Barthélemy", "BM": "Bermuda", "BQ": "Caribbean Netherlands", "CC": "Cocos Islands",
    "CK": "Cook Islands", "CW": "Curaçao", "CX": "Christmas Island", "EH": "Western Sahara",
    "FK": "Falkland Islands", "FM": "Micronesia", "FO": "Faroe Islands", "GF": "French Guiana", "GG": "Guernsey",
    "GI": "Gibraltar", "GL": "Greenland", "GP": "Guadeloupe", "GS": "South Georgia", "GU": "Guam",
    "HK": "Hong Kong", "HM": "Heard Island", "IM": "Isle of Man", "IO": "British Indian Ocean Territory",
    "JE": "Jersey", "KY": "Cayman Islands", "MF": "Saint Martin", "MH": "Marshall Islands", "MO": "Macao",
    "MP": "Northern Mariana Islands", "MQ": "Martinique", "MS": "Montserrat", "NC": "New Caledonia",
    "NF": "Norfolk Island", "NU": "Niue", "PF": "French Polynesia", "PM": "Saint Pierre and Miquelon",
    "PN": "Pitcairn Islands", "PR": "Puerto Rico", "PS": "Palestine", "PW": "Palau", "RE": "Réunion",
    "SH": "Saint Helena", "SJ": "Svalbard and Jan Mayen", "SX": "Sint Maarten", "TC": "Turks and Caicos Islands",
    "TF": "French Southern Territories", "TK": "Tokelau", "UM": "U.S. Minor Outlying Islands",
    "VG": "British Virgin Islands", "VI": "U.S. Virgin Islands", "WF": "Wallis and Futuna", "YT": "Mayotte",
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
_DOUBLED = re.compile(r"([^\W\d])\1")
_MOUNT_OR_FORT = re.compile(r"(mt|ft)(?:\.\s*|\s+)(?=[^\W\d])", re.IGNORECASE)
_SAINT = re.compile(r"(?:st(\.?)|saint)\s+(?=[^\W\d])", re.IGNORECASE)
_INVISIBLE = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e007f"
                        "\ud800-\udfff]")  # (the last: halves of characters)
_COORDS = re.compile(r"\s*\(?\s*([+-]?\d{1,3}(?:\.\d+)?)\s*°?\s*([NSns])?\s*[,;/ ]\s*([+-]?\d{1,3}(?:\.\d+)?)\s*°?"
                     r"\s*([EWew])?\s*\)?\s*")
# A postal code of digits only ("60601", "60601-1234", "2000", "110001"): which country it is in
# can't be told from the code, so the user's country decides.
_DIGIT_CODE = re.compile(r"(\d{4,6})(?:-\d{4})?")
_QUOTED = re.compile("'(.+)'|‘(.+)’|`(.+)`|«(.+)»|‹(.+)›")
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
    kind: str = "city"  # "city" | "postcode" | "address" | "poi" | "airport" | "area" | "country" | "coords" | "ip"
    postcode: str = ""
    detail: str = ""  # the street address of a landmark or address; of an airport the terminal that was named
    source: str = ""  # the id of the service that found it
    instead_of: str = ""  # the state or country that was asked for, when this is its largest city or capital
    not_in: str = ""  # the user's country (two letters), when a postal code is no code there and was found abroad
    others: tuple[str, ...] = ()  # other places the name can mean as well, by their full names

    def label(self) -> str:
        """"Chicago, Illinois, United States": the names from small to large, none twice."""
        parts: list[str] = []
        for part in (self.name, self.locality, self.region, self.country or self.country_code):
            part = " ".join(str(part or "").split())
            if part and (_norm(part) or part) not in (_norm(p) or p for p in parts):
                parts.append(part)
        return ", ".join(parts) or f"{self.lat:.2f}, {self.lon:.2f}"

    def town(self) -> str:
        """The town's name: the locality of a landmark or address, else the name."""
        return self.locality or self.name

    def as_dict(self) -> dict[str, Any]:
        """The place as it is saved (without what belongs to one answer: ``not_in``, ``others``)."""
        saved = asdict(self)
        del saved["not_in"], saved["others"]
        return saved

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
    try:
        if isinstance(value, (int, float)) and math.isfinite(value):
            return float(value)
    except OverflowError:  # (a whole number of hundreds of digits)
        pass
    return None


def _on_earth(lat: float, lon: float) -> bool:
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 and not (lat == 0.0 and lon == 0.0)


def _one_line(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(_INVISIBLE.sub(" ", value).split())[:limit].rstrip()


def _in_full(name: str) -> str:
    """The name with "Mount" and "Fort" in front written out: the services know "Mount Vernon" and
    "Fort Worth", and not "Mt Vernon" or "Ft. Worth"."""
    found = _MOUNT_OR_FORT.match(name)
    if found is None:
        return name
    return ("Mount " if found.group(1).lower() == "mt" else "Fort ") + name[found.end():]


def _is_called(row: dict, name: str) -> bool:
    """Is this the name (as ``_norm`` writes it) of one of Open-Meteo's rows? It tells some towns
    from others in brackets: "Halle (Saale)" is called Halle."""
    full = row.get("name")
    return isinstance(full, str) and name in (_norm(full), _norm(re.sub(r"\([^()]*\)\s*$", "", full)))


def clean_place(text: object) -> str:
    """The words of a place as they are sent to a geocoder: one line, at most 120 characters."""
    if isinstance(text, (list, tuple)):
        text = text[0] if text else ""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        text = str(text)
    out = _one_line(text, MAX_PLACE_CHARS).strip(" ,;.")
    # Quotation marks around the words (a model's, or copied with them) are not part of a name.
    # One apostrophe at one end can be ("'s-Hertogenbosch"): only a pair of those is taken off.
    out = out.strip('"“”„').strip(" ,;.")
    pair = _QUOTED.fullmatch(out)
    if pair is not None:
        out = next(inner for inner in pair.groups() if inner is not None).strip(" ,;.")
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


def _street_alone(text: str) -> bool:
    """A street by its name and nothing else ("Wall Street", "Abbey Road"): no house, no town."""
    return looks_like_address(text) and "," not in text and not any(ch.isdigit() for ch in text)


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
        query = _in_full(query)
        said = airports.read(query)
        if said is not None:
            place = await self._airport(said, near, country)
            if place is not None:
                return replace(place, detail=said.terminal) if said.terminal else place
        code, query = airports.coded(query)
        if _DIGIT_CODE.fullmatch(query):
            steps = [self._by_code]  # (Photon carries no postal codes: a number would find a house)
        elif _street_alone(query):  # ("Wall Street": the famous one, or the one around the corner)
            steps = [self._by_fame, self._by_nominatim, self._by_photon]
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
        # ("United Airlines, O'Hare International Airport (ORD)" is nothing on the map.)
        place = await self._airport_place(airports.listed()[code]) if code else None
        if place is not None:
            return place
        if answered or not errors:
            raise LiveError("notfound")
        raise _worst(errors)

    async def namesakes(self, text: object, place: Place, near: Place) -> list[Place]:
        """Other towns that these words name, for when no way leads to ``place``, which is what
        they stand for: nobody drives from Dallas to the Paris of France, and the one in Texas is
        150 km away. They are nearer to ``near`` than ``place`` is, the one with the most people
        for its distance first, two at the most. [] when the words say more than a name, and
        when nobody answers."""
        query = clean_place(text)
        if not query or is_here(query) or _split_qualifiers(query)[1] or parse_coords(query) is not None:
            return []
        query = _in_full(query)
        try:
            rows = await self._rows_named(query)  # (asked before for ``place``, so it is at hand)
        except LiveError:
            return []
        far = haversine_km(near.lat, near.lon, place.lat, place.lon)
        towns = [row for row in rows if _is_called(row, _norm(query)) and _people(row) >= VILLAGE and
                 str(row.get("feature_code") or "").startswith("PPL") and _row_km(row, near.lat, near.lon) < far and
                 _row_km(row, place.lat, place.lon) > HOME_KM]
        towns.sort(key=lambda row: -_pull(row, near))
        return [town for town in map(_open_meteo_place, towns) if town is not None][:2]

    # -- airports --------------------------------------------------------------

    async def _airport(self, said: airports.Said, near: Place | None, country: str) -> Place | None:
        """The airport that some words mean (``airports.read``): one by its name, the one of a town
        or near a place, or the user's own. The list says which one, since no service can: to
        Open-Meteo "Austin airport" is an airstrip in Nevada, and "Chicago airport" nothing at
        all. None when the words fit nothing (they are then looked up like any others)."""
        if said.code:
            airport = airports.listed()[said.code]
            if said.local and (near is None or airport.km(near.lat, near.lon) > airports.TOWN_KM):
                return None
            place = await self._airport_place(airport, said.rest, like=near)
            state = _says_a_state(said.rest)
            if place is None and said.town and (state or not said.thing):
                # "Logan airport, Logan, UT" is not Boston's.
                place = await self._airport(replace(said, code=""), near, country)
                if place is None and not state:  # ("Athens International Airport, Athens, Attiki")
                    place = await self._airport_place(airport, like=near)
            return place
        place = near
        if said.town:
            # (An airport's postal code need not be one of its town's: it only counts when nothing else is said.)
            rest = ", ".join(map(" ".join, without_codes(said.rest)))
            try:
                place = await self.geocode(", ".join(filter(None, (said.town, rest or said.rest))), near=near, country=country)
            except LiveError:
                place = None
            if said.rest and (place is None or (rest and not _fits(place, rest))):
                return None  # ("Chicago airport hotel")
            if place is not None and place.kind == "airport":
                return place  # ("Rickenbacker" is one itself)
            if place is not None and place.kind == "poi" and said.thing:
                # "Hilton Chicago O'Hare Airport" is a hotel, and "Disneyland airport" the one that
                # people use for it.
                thing: Place | None = place
                if "airport" not in _norm(place.name).split():
                    thing = await self._on_map(f"{said.town} airport", place, near, "poi")
                if thing is None and airports.at_one(said.town, place.lat, place.lon):
                    thing = place  # ("Hyatt Regency O'Hare airport")
                if thing is not None:
                    return thing if not said.terminal else None  # (the one at Terminal 5 is another hotel)
        elif near is None:
            raise LiveError("notfound")  # ("the airport", and nobody knows where the user is)
        fields = airports.around(place.lat, place.lon) if place is not None else []
        names = {_norm(name) for name in (said.town, *((place.name, place.locality) if place is not None else ()))}
        own = [pair for pair in fields if pair[0].serves(names)]
        if said.town and not said.close:
            if place is not None and whole(place) == "country":  # ("Germany airport": its largest, wherever it is)
                those = [airport for airport in airports.listed().values() if airport.country == place.country_code]
                own = [(airport, 0.0) for airport in sorted(those, key=lambda airport: -airport.size)] or own
            # (Not where the state was said: "Columbus airport, IN" is not the one in Ohio.)
            called = _called_so(said.town, near) if not said.rest else []
            if not own:
                # One that is not in the list ("Muskegon airport", "Rickenbacker airport").
                found = await self._on_map(f"{said.town} airport", place, near, "airport")
                if found is not None:
                    return replace(found, others=tuple(airport.title for airport, _ in fields[:1]))
                own = called
            elif called and place is not None and place.instead_of and \
                    not _at_home({"country_code": place.country_code}, _home(near, country)):
                # From New York "Ontario" is the province, and "Ontario airport" the one in California.
                own = called
        if not own and not fields and place is not None:
            fields = airports.around(place.lat, place.lon, LONG_WAY_KM)
            fields = sorted(fields, key=lambda pair: pair[1])[:1]
        if not own and not fields:
            return None
        meant, others = _which_airport(fields, own, nearest=said.nearest, asked=bool(said.town))
        found = await self._airport_place(meant, like=place)
        return replace(found, others=tuple(airport.title for airport in others)) if found is not None else None

    async def _airport_place(self, airport: airports.Airport, rest: str = "", *,
                             like: Place | None = None) -> Place | None:
        """An airport of the list as a place: its point, state and time zone from Open-Meteo, which
        has most of them by their code, else from the map; the point in the list when neither
        has it (``like``: a place whose country's name will do then). ``rest``: words behind its
        name that have to fit it ("Dulles, Virginia"); None when they don't ("Heathrow, Florida"
        is a town)."""
        try:
            rows = await self._open_meteo_rows(airport.code, "")
        except LiveError:
            rows = []
        here = [row for row in rows if _is_airport(row) and _row_km(row, airport.lat, airport.lon) <= FIELD_KM]
        place = _open_meteo_place(here[0]) if here else None
        if place is None:
            try:
                found = await self._nominatim_rows(airport.code, None, timeout=SECOND_OPINION_SECONDS)
            except LiveError:
                found = []
            here = [row for row in found if _airport_code(row) == airport.code.lower() and
                    _distance_of(row, airport.lat, airport.lon) <= FIELD_KM]
            place = nominatim_place(here[0]) if here else None
        if place is None:
            land = like.country if like is not None and like.country_code == airport.country else ""
            place = Place(name="", lat=airport.lat, lon=airport.lon, country=land, country_code=airport.country)
        if rest and not _fits(place, rest, airport.towns):
            return None
        # (Vienna's stands in Lower Austria: a state is only told where it is part of a town's name.)
        region = place.region if place.country_code in _STATE_COUNTRIES else ""
        return Place(name=airport.title, lat=place.lat, lon=place.lon, locality=airport.towns[0], region=region,
                     country=place.country, country_code=place.country_code, timezone=place.timezone, kind="airport",
                     source=place.source)

    async def _on_map(self, words: str, place: Place | None, near: Place | None, kind: str) -> Place | None:
        """The best-known thing of a kind on the map whose name has all these words, close to a
        place where there is one."""
        try:
            rows = await self._nominatim_rows(words, place or near, timeout=SECOND_OPINION_SECONDS)
        except LiveError:
            return None
        # (An airport's name need not say so: "Muskegon County Field".)
        wanted = set(_norm(words.removesuffix(" airport") if kind == "airport" else words).split())
        found = [(_known(row), one) for row in rows if (one := nominatim_place(row)) is not None and one.kind == kind and
                 any(wanted <= set(name.split()) for name in _all_names(row)) and
                 (place is None or _distance_of(row, place.lat, place.lon) <= OWN_FIELD_KM)]
        return max(found, key=lambda pair: pair[0])[1] if found else None

    # -- postal codes ----------------------------------------------------------

    async def _by_code(self, query: str, near: Place | None, country: str) -> Place | None:
        """A postal code of digits. Which country it is in can't be told from the code: the
        user's country is asked first, and every country when theirs has no such code."""
        found = _DIGIT_CODE.fullmatch(query)
        code = found.group(1) if found is not None else query
        home = country.upper() if re.fullmatch(r"[A-Za-z]{2}", country or "") else ""
        if home in _US_TERRITORIES:  # (Puerto Rico's codes are codes of the United States, and so the other way)
            home = "US"
        errors: list[LiveError] = []
        place = await self._code_in(code, home, errors)
        if place is None and home and not errors:
            place = await self._code_in(code, "", errors)
            if place is not None and place.country_code not in ("", home, *(_US_TERRITORIES if home == "US" else ())):
                place = replace(place, not_in=home)  # (the answer says so: see ``Place.not_in``)
        if place is None and errors:
            raise _worst(errors)  # (somebody did not answer: that is not "no such place")
        return place

    async def _code_in(self, code: str, country: str, errors: list[LiveError]) -> Place | None:
        """The code in one country ("": in whichever a service thinks of first). The town and
        its time zone come from Open-Meteo, which knows the codes of some countries but puts
        each at the centre of its town (14 km off in the north of Chicago). The code's own
        point comes from OpenStreetMap; where that is missing or lies in another town (it has
        a few such), from Zippopotam. Without either, the centre of the town it is.

        The codes of Puerto Rico and the other territories of the United States are codes of
        the United States to the people who use them and to the map. Open-Meteo and Zippopotam
        file them under the territory ("us/00601" is not there, "pr/00601" is)."""
        towns: list[tuple[Place, float]] = []  # the towns Open-Meteo lists for the code, and how far each reaches
        listed = False  # Open-Meteo answered: it knows the code or it does not
        territory = _territory(code) if country == "US" else ""
        try:
            for row in await self._open_meteo_rows(code, territory or country):
                listed_here = _open_meteo_place(row, kind="postcode", postcode=code) \
                    if _has_code(row, code) else None
                if listed_here is not None:
                    towns.append((listed_here, _town_reach(row)))
            listed = True
        except LiveError as exc:
            errors.append(exc)
        town = towns[0][0] if towns else None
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
                # The two have to mean the same code. The map works a code's point out from
                # whatever carries the code, and one stray entry moves it a long way; the list
                # of codes knows the town. Far from that town, the map's point is not the code's.
                if waiting is not None and haversine_km(waiting.lat, waiting.lon, spot.lat, spot.lon) > CODE_AGREE_KM:
                    return spot
                return waiting or spot
            # Open-Meteo can list one code under several towns, the largest first (96910 is ten
            # villages of Guam there, and Hagåtña the sixth): the one this service names for the
            # code is the code's town.
            meant, reach = next(((listed_here, km) for listed_here, km in towns if _norm(listed_here.name) in names),
                                towns[0])
            far = haversine_km(meant.lat, meant.lon, spot.lat, spot.lon)
            # A point under the town's own name counts as far out as a town of that size
            # reaches (GeoNames puts 00501 of Holtsville, New York, 36 km east of Holtsville).
            if far <= CODE_TOWN_KM or (_norm(meant.name) in names and far <= reach):
                return replace(meant, lat=spot.lat, lon=spot.lon, source=spot.source)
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
                     if key not in _NOT_TOWN_KEYS and not str(key).startswith("ISO")} - {""}
            if not names and not place.region:
                # The map works a code's point out from whatever carries the code. A point it can
                # put in no town, county or state is nowhere (96950 of Saipan: in the open sea).
                continue
            return place, names
        return None, set()

    async def _code_by_zippopotam(self, code: str, country: str) -> tuple[Place | None, set[str]]:
        """The same from Zippopotam (GeoNames' list of postal codes), which needs the country,
        and for a code of a territory of the United States the territory."""
        if not country:
            return None, set()
        if country.upper() == "US":
            country = _territory(code) or country
        obj = await self._net.get_json("zippopotam", ZIPPOPOTAM.format(country=country.lower(), code=code),
                                       ttl=GEOCODE_TTL, max_bytes=200_000)
        rows = obj.get("places") if isinstance(obj, dict) else None
        rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
        names = {_norm(row.get("place name")) for row in rows} - {""}
        whole_name = _one_line(obj.get("country"), 80) if isinstance(obj, dict) else ""
        letters = (_code(obj.get("country abbreviation")) if isinstance(obj, dict) else "") or country.upper()
        for row in rows:
            lat, lon = _number(row.get("latitude")), _number(row.get("longitude"))
            name = _one_line(row.get("place name"), 80)
            if lat is None or lon is None or not _on_earth(lat, lon) or not name:
                continue
            state = _one_line(row.get("state"), 80)
            if _norm(state) in (letters.lower(), _norm(whole_name)):
                state = ""  # (a territory has no states: the list says "Pr" for Puerto Rico's)
            return Place(name=name, lat=lat, lon=lon, region=state, country=whole_name, country_code=letters,
                         kind="postcode", postcode=code, source="zippopotam"), names
        return None, set()

    async def _by_open_meteo(self, query: str, near: Place | None, country: str) -> Place | None:
        head, qualifiers = _split_qualifiers(query)
        rows, home = await self._rows_named(query), _home(near, country)
        named = _state_named(query, near)
        if named is not None and named[0].country == "CA" != home:
            # (To everybody but the Canadians "Ontario, CA" is the town in California.)
            for name, rest in _peelings(query):
                there = [row for row in await self._rows_named(name) if _code(row.get("country_code")) == "US"]
                town = _pick_row(there, name, rest, near, strict=True)
                if town is not None:
                    return _open_meteo_place(town)
        if named is not None:
            state, sure = named
            if sure or not _namesake_meant(rows, state, near, country):
                city = await self._largest_city(state)
                if city is not None:
                    return city
        known_as = "" if qualifiers else _NICKNAMES.get(_norm(query), "")
        if known_as and _town_near(rows, head, near) is None:
            name, rest = _split_qualifiers(known_as)
            try:
                town = _pick_row(await self._open_meteo_rows(name, ""), name, rest, None, strict=bool(rest))
            except LiveError:
                town = None  # (then the name is looked up like any other)
            if town is not None and _open_meteo_place(town) is not None:
                return _open_meteo_place(town)
        picked = _pick_row(rows, head, qualifiers, near, strict=False, home=home)
        # A country named by itself, in the geocoder's words ("Japan") or in other ones ("USA",
        # "Holland"): its capital answers, unless a town of that name is near the user (Holland
        # in Michigan). For the country's own name it has to be in their own area (Lebanon in
        # Pennsylvania): from New York "Lebanon" is the country, and so is "Jamaica", which is a
        # part of the city as well.
        first = picked if near is None else _pick_row(rows, head, qualifiers, None, strict=False)
        other_name = _COUNTRY_ALIASES.get(_norm(query), "")
        if other_name or (first is not None and _is_country_row(first)):
            town = _town_near(rows, head, near, NEAR_KM if other_name else HOME_KM)
            picked = first
            if town is not None:
                picked = town
            else:
                capital = await self._capital(other_name) if other_name else None
                if capital is not None:
                    return capital
                if picked is not None and _is_country_row(picked):
                    return _open_meteo_place(picked, kind="country")  # (``geocode`` asks for its capital)
        if picked is None:
            # "Austin TX", "Paris France", or a comma form the geocoder did not take: ask for
            # the name alone and keep the rows the rest of the words fit.
            for name, rest in _peelings(query):
                peeled = _pick_row(await self._rows_named(name), name, rest, near, strict=True, home=home)
                if peeled is not None:
                    return _open_meteo_place(peeled)
        if qualifiers:  # (the words say which one: nobody else is asked)
            return _open_meteo_place(picked) if picked is not None else None
        return await self._meant(query, rows, _own_side(picked, rows, home), near, country)

    async def _by_fame(self, query: str, near: Place | None, country: str) -> Place | None:
        """A street named by itself, without a house or a town: Open-Meteo knows no streets, so
        the witnesses of ``_meant`` say whether a famous one is meant."""
        return await self._meant(query, [], None, near, country)

    async def _meant(self, query: str, rows: list[dict], picked: dict | None, near: Place | None,
                     country: str) -> Place | None:
        """What a name by itself means, given Open-Meteo's rows for it and the one of them that
        was picked (None: it has no row for the name). Open-Meteo knows towns and lists them by
        its own lights: "Central Park" is a hamlet in Washington State there, "Oahu" an islet in
        Micronesia, "White House" a town in Tennessee. So unless the pick is beyond doubt
        (``_standing``), two witnesses are heard:

        * Wikipedia says what the name stands for. One article with a point on the map: the pick
          stands when it is that very thing, and gives way when it is a small place or nothing
          of that name. A town of some size gives way only if the map agrees.
        * OpenStreetMap's search, asked without a hint of where the user is, says how well known
          each thing of the name is; asked with the hint, what there is of that name around the
          user. It is heard when Wikipedia has no single spot for the name ("Hyde Park" is many
          things), and to judge between a town and an article.

        A witness that cannot be asked is no objection: the pick stands. None when there is
        nothing to return (the caller goes on to the next geocoder).

        A town of some size in the user's own country, or one near them, is still worth a word
        when the name stands for something far away abroad (``Place.others``): "Naples" is in
        Italy and in Florida, "Troy" a ruined city in Turkey and a town in Michigan."""
        place = await self._weighed(query, rows, picked, near, country)
        home = _home(near, country)
        if place is None or picked is None or place.others or _at_home({"country_code": place.country_code}, home) or (
                near is not None and haversine_km(near.lat, near.lon, place.lat, place.lon) <= NEAR_KM):
            return place
        said = _norm(query)
        own = [row for row in (picked, *_rivals(picked, rows, said, home, near)) if _is_called(row, said) and (
            _close_by(row, picked, near) or (_at_home(row, home) and _people(row) >= NAMESAKE_TOWN))]
        own.sort(key=_is_part)  # (a part of a city goes last)
        return _with_others(place, own[:1])

    async def _weighed(self, query: str, rows: list[dict], picked: dict | None, near: Place | None,
                       country: str) -> Place | None:
        """``_meant`` without the word about a town at home."""
        place = _open_meteo_place(picked) if picked is not None else None
        standing = _standing(picked, rows, query, near) if picked is not None and place is not None else "none"
        if standing == "sure" and picked is not None:
            return await self._between(query, rows, picked, near, country)
        if standing == "code" and place is not None:
            return await self._by_letters(query, rows, place)
        said = _norm(query)
        exact = standing in ("town", "weak")
        home = _home(near, country)
        rivals = _rivals(picked, rows, said, home, near) if exact and picked is not None else []
        article = await self._article(query, the=not exact)
        listed = picked
        # (The name stands for none of the towns: one at home can be meant before the pick.)
        if exact and picked is not None and _about(article, rows, picked) is None:
            own = _at_home_first(picked, rivals, rows, said, home, near, heard=article is not None)
            there = _open_meteo_place(own) if own is not picked else None
            if there is not None:
                place, rivals, picked = there, [picked, *(row for row in rivals if row is not own)], own
        names = {said}
        if article is not None and not article.several:
            names.add(_norm(article.title))
        names.discard("")
        if article is not None and article.lat is not None and article.lon is not None:
            if place is not None and (exact or _norm(place.name) in names) and \
                    haversine_km(place.lat, place.lon, article.lat, article.lon) <= article.km:
                # (The article is about the pick itself, or about what it is the town of.)
                return (_stands_for(picked, [picked, *rivals], home, near) if picked is not None else None) or place
            if standing != "town" or place is None:
                return await self._article_place(article, query, rows, place)
            # The article is about another town of the name (Dover in England), and the pick is
            # not even in the user's own country (Dover in Delaware, for somebody in England).
            there = _about(article, rows)
            if there is not None and picked is not None and not _at_home(picked, home):
                return _stands_for(there, [picked, *rivals], home, near) or place
            # A town of some size has the name and the article is about something somewhere
            # else: the map decides. Only a part of a city has no more to say for itself than
            # its size: it stands when it is the best-known thing of the name on the map, and
            # gives way when the map says nothing ("Tuscany" is a part of Calgary, 19,700 people,
            # and "Alhambra" one of Phoenix, 128,000).
            place = _with_others(place, _worth_naming(rivals, picked, home, near) if picked is not None else [])
            part = _is_part(picked or {})
            try:
                found = await self._nominatim_rows(query, None, timeout=SECOND_OPINION_SECONDS)
            except LiveError:
                return await self._article_place(article, query, rows, place) if part else place
            famous, mine = _famous(found, names, place, exact=True, confirm=True, loose=False, town=True,
                                   larger=_larger_namesakes(rows, picked))
            spot = nominatim_place(famous) if famous is not None else None
            if spot is None:
                return await self._article_place(article, query, rows, place) if part and not mine else place
            if haversine_km(spot.lat, spot.lon, article.lat, article.lon) <= article.km:
                return await self._article_place(article, query, rows, place, known=spot)
            return spot
        # Wikipedia has no one spot for the name. Under the name it leads on to, Open-Meteo may
        # have the thing itself ("Kilimanjaro" is a hamlet in Mexico and "Mount Kilimanjaro").
        if article is not None and not article.several and _norm(article.title) != said:
            for row in rows:
                if _is_called(row, _norm(article.title)) and _row_place(row) is not None:
                    return _row_place(row)
        try:
            found = await self._nominatim_rows(query, None, timeout=SECOND_OPINION_SECONDS)
        except LiveError:
            return place
        if place is not None and picked is not None:
            # (A town that stands is named with those about as large and as well known, with a larger
            # one at home, and with one near the user. One at home that is as well known goes before
            # one abroad.)
            level = _as_well_known(rivals, found, said, picked)
            ours = [] if not home or _at_home(picked, home) else [row for row in level if _at_home(row, home)]
            if ours and (own := _open_meteo_place(ours[0])) is not None:
                place, level, picked = own, [picked, *level], ours[0]
            close = [row for row in rivals if _close_by(row, picked, near)]
            first = [listed] if listed is not None and _at_home(picked, home) and not _at_home(listed, home) else []
            larger = [row for row in rivals if _at_home(row, home) and _people(row) >= _people(picked)]
            place = _with_others(place, [row for row in (*first, *close, *level, *larger) if row is not picked])
        famous, mine = _famous(found, names, place, exact=exact, confirm=exact or standing == "other",
                               loose=standing not in ("town", "other"), town=standing == "town",
                               larger=_larger_namesakes(rows, picked))
        if mine:
            return place  # (the best-known thing of the name is the pick itself)
        spot = nominatim_place(famous) if famous is not None else None
        if standing == "other":
            return _beside(spot, place) if spot is not None else place
        around: list[dict] = []
        if near is not None and (spot is None or haversine_km(near.lat, near.lon, spot.lat, spot.lon) > NEAR_KM):
            try:
                around = await self._nominatim_rows(query, near, timeout=SECOND_OPINION_SECONDS)
            except LiveError:
                around = []
            if standing == "town" and picked is not None and \
                    _at_home({"country_code": spot.country_code} if spot is not None else picked, home):
                around = _not_outshone(around, _fame(picked, found, said), rows, said)
            local = nominatim_place(_local(around, said, near, strict=standing == "town"))
            if local is not None:
                if place is not None and exact and \
                        haversine_km(place.lat, place.lon, local.lat, local.lon) <= SAME_SPOT_KM:
                    return place
                return _beside(local, place)
        if spot is not None:
            town = _listed_town(spot, rows, said) if picked is not None else None
            there = _open_meteo_place(town) if town is not None else None
            if picked is None or town is None or there is None:
                return _beside(spot, place)
            # (Another town of the name after all. Open-Meteo's own entry knows its time zone, and
            # one at home that was picked before it is worth a word: Banff in Scotland, from London.)
            return _with_others(there, _worth_naming([picked], town, home, near) if _at_home(picked, home) else [])
        if exact or standing == "none":
            return place
        # Open-Meteo's pick only has a name like the words. The map may have the thing itself
        # at that very spot, however little known (Navy Pier, beside Navy Pier Park).
        for row in (*around, *found):
            here = nominatim_place(row) if _is_called(row, said) else None
            if here is not None and place is not None and \
                    haversine_km(place.lat, place.lon, here.lat, here.lon) <= NEXT_DOOR_KM:
                return _beside(here, place)
        # Nothing has the name itself, and nothing famous or local carries it: the best-known
        # real place or sight with the words in its name, at home rather than abroad.
        other = nominatim_place(_notable([*around, *found], said, country or (near.country_code if near else "")))
        return _beside(other, place) if other is not None else place

    async def _between(self, query: str, rows: list[dict], picked: dict, near: Place | None,
                       country: str) -> Place | None:
        """Open-Meteo's pick is a town that nobody doubts by itself. Is it the one that is meant,
        though? Open-Meteo lists the larger one first ("Valencia" in Venezuela before the one in
        Spain, "Santa Fe" in Argentina before the one in New Mexico), and people mean the
        better-known one, or the one at home. So where other towns can be meant just as well
        (``_rivals``), Wikipedia says which one the name stands for by itself. When it stands
        for none of them there ("Salem may refer to"), one in the user's own country goes before
        one abroad, as a rule (``_at_home_first``); and where one abroad would be meant for its
        size, the map says whether another is better known (``_best_known``; also when nobody can
        ask Wikipedia). The others are named with the place (``Place.others``): the words alone
        can't tell which one a person has in mind.

        A pick that lies near the user was chosen for that, and only a larger town of the name
        is worth a word (the Portland of Maine, asked for from Boston). Nobody is asked, unless
        the pick is a small town or no stronger a draw than a sizeable one abroad
        (``_doubtful``): "Oxford" is a town in North Carolina, 60 km from Raleigh, and all the
        same it is England's that is meant there."""
        place = _open_meteo_place(picked)
        said, home = _norm(query), _home(near, country)
        rivals = _rivals(picked, rows, said, home, near)
        # (A town abroad can be the largest and not the one that people have heard of: "Queenstown"
        # in South Africa has ten times the people of the one in New Zealand.)
        town = str(picked.get("feature_code") or "").startswith("PPL") and not _great_capital(picked)
        unheard = town and bool(home) and not _at_home(picked, home) and any(
            _comparable(row, picked) for row in _namesakes(picked, rows, said))
        if place is None or not (rivals or unheard):
            return place
        towns = [picked, *rivals]
        if near is not None and _row_km(picked, near.lat, near.lon) <= NEAR_KM:
            known = _about(await self._article(query), rows) if _doubtful(picked, rivals, near) else None
            famous = _open_meteo_place(known) if known is not None and known is not picked else None
            if famous is not None:
                return _with_others(famous, [picked])
            return _with_others(place, [row for row in rivals if _people(row) >= max(SIZEABLE_TOWN, _people(picked))
                                        or _close_by(row, picked, near)])
        article = await self._article(query)
        known = _about(article, rows, picked)
        if known is not None and article is not None:
            # (The words lead to an article under another title: "Odessa" to "Odesa", "St. Petersburg"
            # to "Saint Petersburg". A big town at home that is called just that is meant before it.)
            just = [] if _at_home(known, home) or _plain(article.title) == _plain(query) else [
                row for row in towns if _at_home(row, home) and _people(row) >= BIG_TOWN and _is_called(row, said)]
            own = _open_meteo_place(max(just, key=_people)) if just else None
            if own is not None:
                return _with_others(own, [known])
            return _stands_for(known, towns, home, near) or place
        meant, level = _at_home_first(picked, rivals, rows, said, home, near, heard=article is not None), []
        if not _at_home(meant, home):
            meant, level = await self._best_known(query, rows, meant, rivals, home)
        found = _open_meteo_place(meant)
        if found is None:
            return place
        own = [row for row in rivals if _at_home(row, home) or _close_by(row, meant, near)]
        return _with_others(found, _worth_naming([picked, *own, *level, *rivals], meant, home, near))

    async def _best_known(self, query: str, rows: list[dict], picked: dict, rivals: list[dict],
                          home: str) -> tuple[dict, list[dict]]:
        """(the best-known town of a name that stands for none in particular, the others that are
        about as well known, best first), given one abroad that is meant by its size. The map
        says how well known each of them is. One at home goes first when it is about as well
        known: for somebody who has only told their country, New Zealand, "Queenstown" is the
        one there (10,000 people), though the one in South Africa has ten times as many. Any
        other has to be clearly better known than the pick. When the map cannot be asked, or
        knows none of them, the pick stands."""
        said = _norm(query)
        towns = [*rivals, *(row for row in _namesakes(picked, rows, said) if not any(row is one for one in rivals))]
        try:
            found = await self._nominatim_rows(query, None, timeout=SECOND_OPINION_SECONDS)
        except LiveError:
            return picked, []
        level, own = _as_well_known(towns, found, said, picked), _fame(picked, found, said)
        # (Of several at home the one that draws them most: that is the order they come in.)
        at_home = next((row for row in level if _at_home(row, home) and
                        _fame(row, found, said) >= own - CLEARLY / 2), None)
        level.sort(key=lambda row: -_fame(row, found, said))
        if at_home is not None:
            return at_home, level
        return level[0] if level and _fame(level[0], found, said) >= own + CLEARLY else picked, level

    async def _by_letters(self, query: str, rows: list[dict], place: Place) -> Place | None:
        """What three letters stand for, given Open-Meteo's pick, which only has them among its
        other names ("LAX" finds Los Angeles, "Goa" Genoa) or is a small town that is spelled
        like a code typed in capitals ("ORD" finds Ord in Nebraska). They are the code of an
        airport, the initials of a university ("MIT"), or a place that Open-Meteo knows by
        another name. Wikipedia is asked first, then the map for the best-known thing that has
        the letters as a name or as its airport code (where the pick is a town of that name,
        anything but an airport has to be clearly better known than the town). When neither
        knows, the airport next to the picked city that Open-Meteo lists for the same letters
        is meant, and else the pick."""
        said = _norm(query)
        article = await self._article(query, letters=True)
        if article is not None and article.lat is not None and article.lon is not None:
            return await self._article_place(article, query, rows, place)
        try:
            found = await self._nominatim_rows(query, None, timeout=SECOND_OPINION_SECONDS)
        except LiveError:
            found = []
        best = _lettered(found, said)
        spot = nominatim_place(best) if best is not None else None
        fields = [row for row in rows if _is_airport(row)]
        if best is not None and spot is not None:
            if _airport_code(best) == said:  # (Open-Meteo's own entry knows the time zone)
                here = [row for row in fields if _row_km(row, spot.lat, spot.lon) <= FIELD_KM]
                return (_open_meteo_place(here[0]) if here else None) or _beside(spot, place)
            if haversine_km(place.lat, place.lon, spot.lat, spot.lon) <= SAME_SPOT_KM or (
                    _norm(place.name) == said and
                    _famous(found, {said}, place, exact=True, confirm=True, loose=False)[0] is not best):
                return place
            return _beside(spot, place)
        if _norm(place.name) != said:
            for row in fields:
                if _row_km(row, place.lat, place.lon) <= AIRPORT_KM:
                    return _open_meteo_place(row) or place
        return place

    async def _article(self, query: str, *, the: bool = False, letters: bool = False) -> _Article | None:
        """What Wikipedia has under these words (None: nothing, or it cannot be asked). The
        words are asked as they were typed and as a title is written ("central park" is no
        article, "Central Park" is), in one request. ``the``: and with "The" in front, for a
        name that nothing in Open-Meteo's list has ("Pentagon" is a shape, "The Pentagon" the
        building). ``letters``: an abbreviation, asked in capitals and as a name ("LAX", "Goa")."""
        titles = _spellings(query) if letters else _titles(query, the=the)
        if not titles:
            return None
        try:
            obj = await self._net.get_json("wikipedia", WIKIPEDIA_API, ttl=GEOCODE_TTL, max_bytes=300_000,
                                           timeout=SECOND_OPINION_SECONDS, params={
                "action": "query", "format": "json", "formatversion": 2, "redirects": 1, "titles": "|".join(titles),
                "prop": "coordinates|pageprops|description", "ppprop": "disambiguation", "coprimary": "primary",
                "coprop": "type|dim|country|region|globe"})
        except LiveError:
            return None
        return _read_articles(obj, titles)

    async def _article_place(self, article: _Article, query: str, rows: list[dict], place: Place | None, *,
                             known: Place | None = None) -> Place | None:
        """The place a Wikipedia article is about. Open-Meteo's own row for it is taken where it
        has one, under the words or under the article's title ("LA" leads to Los Angeles): it
        knows the time zone. Else the article's point, with the names the map gives it there
        (``known``: the map's own entry for the thing, when it is in hand)."""
        if article.lat is None or article.lon is None:
            return place
        lat, lon = article.lat, article.lon
        said, title = _norm(query), _norm(article.title)

        def here(row: dict) -> bool:
            at = (_number(row.get("latitude")), _number(row.get("longitude")))
            return at[0] is not None and at[1] is not None and haversine_km(lat, lon, at[0], at[1]) <= article.km

        for wanted in (title, said):
            for row in rows:
                if _is_called(row, wanted) and here(row) and _row_place(row) is not None:
                    return _row_place(row)
        if title != said:
            try:
                more = [row for row in await self._open_meteo_rows(article.title, "") if here(row)]
            except LiveError:
                more = []
            row = _pick_row(more, article.title, [], None, strict=True)
            if row is not None and _row_place(row) is not None:
                return _row_place(row)
        if article.span >= WIDE_KM:
            # The middle of the Grand Canyon is in the wilderness, and a town of that name on its rim.
            reach = min(TOWN_AT_IT_KM, TOWN_AT_IT * article.span)
            towns = [row for row in rows if _is_called(row, title) and _people(row) >= VILLAGE and
                     str(row.get("feature_code") or "").startswith("PPL") and _row_km(row, lat, lon) <= reach]
            if towns:
                return _open_meteo_place(max(towns, key=_people))
        if known is not None:
            return _beside(known, place)
        around = await self.reverse(lat, lon, fallback=True)
        code = around.country_code or article.country
        if code and (article.sort == "country" or title == _norm(around.country)):
            # A country that Open-Meteo has under another name ("Netherlands" is "The Netherlands"
            # there, and a hamlet in Missouri): ``geocode`` asks for its capital.
            return Place(name=_one_line(article.title, 100), lat=lat, lon=lon, country=_one_line(article.title, 100),
                         country_code=code, kind="country", source="wikipedia")
        town = around.name
        state = _US.get(article.region, "") if article.country == "US" == around.country_code else ""
        if state and _norm(state) != _norm(around.region):
            # The Statue of Liberty is New York's, though the water around it is New Jersey's.
            around, town = replace(around, region=state), ""
        # A thing many kilometres across is in no one town, and one that is the region or the
        # country around its point ("Tuscany") is not in a village of it. Nor is a state, a
        # county or a district, or a town itself ("The Hamptons"), whatever size the article gives.
        whole_of = title in (_norm(around.region), _norm(around.country))
        wide = article.span >= WIDE_KM or whole_of or article.sort in _ARTICLE_AREAS
        a_town = article.sort == "city" and not wide
        if wide or a_town or not town or _norm(town) in title:
            town = ""
        found = Place(name=_one_line(article.title, 100), lat=lat, lon=lon, locality=town,
                      region="" if article.span >= 300.0 or whole_of else around.region,
                      country="" if article.span >= 1500.0 else around.country,
                      country_code="" if article.span >= 1500.0 else around.country_code or article.country,
                      kind="area" if wide else "city" if a_town else "airport" if article.sort == "airport" else "poi",
                      source="wikipedia")
        return _beside(found, place)

    async def _largest_city(self, state: _State) -> Place | None:
        """The largest city of a state, as the place that answers for the state."""
        rows = await self._open_meteo_rows(state.city, state.country)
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
            rows = await self._open_meteo_rows(capital, code)
        except LiveError:
            return None
        rows = [row for row in rows if _code(row.get("country_code")) == code]
        seats = [row for row in rows if _is_capital(row)]
        picked = seats[0] if seats else _pick_row(rows, capital, [], None, strict=True)
        place = _open_meteo_place(picked) if picked is not None else None
        if place is None:
            return None
        whole_name = name or place.country
        # (Singapore, Monaco, Luxembourg: the city is the country or has its name. Nothing needs saying.)
        same = not whole_name or code in _CITY_STATES or _norm(place.name) == _norm(whole_name)
        return place if same else replace(place, instead_of=whole_name)

    async def _open_meteo_rows(self, name: str, country: str, *, count: int = NAMESAKES) -> list[dict]:
        params: dict[str, Any] = {"name": name, "count": count, "language": "en", "format": "json"}
        if re.fullmatch(r"[A-Za-z]{2}", country or ""):
            params["countryCode"] = country.upper()
        obj = await self._net.get_json("open-meteo", OPEN_METEO_GEOCODE, params=params, ttl=GEOCODE_TTL)
        rows = obj.get("results") if isinstance(obj, dict) else None
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    async def _rows_named(self, name: str) -> list[dict]:
        """Open-Meteo's rows for a name as it was typed. For one that begins with "St." also those
        for the other way to write it: it finds the one in Florida by "St. Petersburg", the one in
        Russia by "St Petersburg", and neither by the other's."""
        rows = await self._open_meteo_rows(name, "")
        found = _SAINT.match(name)
        if found is not None:
            other = ("St " if found.group(1) else "St. ") + name[found.end():]
            with contextlib.suppress(LiveError):  # (then the first answer has to do)
                rows = rows + [row for row in await self._open_meteo_rows(other, "") if row not in rows]
        return rows

    async def _nominatim_rows(self, query: str, near: Place | None, *, timeout: float = 0.0,
                              address: bool = False) -> list[dict]:
        """OpenStreetMap's rows for these words. ``near``: a hint of where the user is, which
        puts whatever matches around them first, however little known (so the famous thing far
        away is asked for without it). A name gets ten rows, each with all the names the thing
        goes by; ``address``: five rows will do, and their other names tell nothing."""
        params: dict[str, Any] = {"q": query, "format": "jsonv2", "addressdetails": 1, "limit": 5 if address else 10,
                                  "accept-language": "en"}
        if not address:
            params["namedetails"] = 1
        if near is not None:  # (a hint, not a fence: results outside the box still come)
            # The box is 300 km wide, and its middle is the user's place only to a tenth of a
            # degree (some 10 km): the map service needs no more to know what "nearby" is.
            params["viewbox"] = _box(round(near.lat, 1), round(near.lon, 1), 150.0)
        more = {"timeout": timeout} if timeout > 0 else {}
        obj = await self._net.get_json("nominatim", NOMINATIM_SEARCH, params=params, ttl=GEOCODE_TTL, **more)
        return [row for row in obj if isinstance(row, dict)] if isinstance(obj, list) else []

    async def _by_nominatim(self, query: str, near: Place | None, country: str) -> Place | None:
        address = looks_like_address(query)
        rows = await self._nominatim_rows(query, near, address=address and not _street_alone(query))
        for row in rows if address else _named_first(rows, query):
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


# The territories of the United States that have its postal codes, and which of its five-digit
# codes are theirs. (The codes between Guam's and the Northern Marianas' belong to countries of
# their own, Palau and Micronesia.)
_US_TERRITORIES = frozenset({"AS", "GU", "MP", "PR", "VI"})
_TERRITORY_CODES = ((600, 799, "PR"), (800, 899, "VI"), (900, 999, "PR"), (96799, 96799, "AS"),
                    (96910, 96932, "GU"), (96950, 96952, "MP"))


def _territory(code: str) -> str:
    """The territory of the United States a postal code belongs to ("PR"), or "" for any other
    code."""
    if len(code) != 5 or not (code.isascii() and code.isdigit()):
        return ""
    return next((letters for first, last, letters in _TERRITORY_CODES if first <= int(code) <= last), "")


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
    """Is it a town (or a country) of the state's name that the user more likely means? One in
    the user's own area is ("Wyoming" is a suburb in Grand Rapids, and the state in Chicago).
    For a state abroad a town near the user will do, and a country of that name ("Georgia"
    outside the United States). So will a town elsewhere in the user's own country ("Florida" in
    Uruguay), as long as nobody knows how far away it is: from New York "Ontario" is the
    province, and not the town in California. ("Victoria" is a town's name all the same: it is a
    capital in Canada.)"""
    key = _norm(state.name)
    home = (country or "").upper()
    abroad = home != state.country
    rows = [row for row in rows if _is_called(row, key)]
    capital = any(str(row.get("feature_code") or "") in ("PPLA", "PPLC") and _people(row) >= BIG_TOWN for row in rows)
    for row in rows:
        sort = str(row.get("feature_code") or "")
        if sort.startswith("PCL"):  # (a country)
            if abroad:
                return True
            continue
        if sort.startswith("ADM") or _people(row) < NAMESAKE_TOWN:
            continue
        if near is not None and _row_km(row, near.lat, near.lon) <= (NEAR_KM if abroad else HOME_KM):
            return True
        if abroad and home and _code(row.get("country_code")) == home and (near is None or capital):
            return True
    return False


def _is_country_row(row: dict) -> bool:
    return str(row.get("feature_code") or "") in _COUNTRY_KINDS


def _town_near(rows: list[dict], name: str, near: Place | None, within: float = NEAR_KM) -> dict | None:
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
        if not _is_called(row, wanted) or not sort.startswith("PPL") or sort == "PPLX" or size < NAMESAKE_TOWN \
                or lat is None or lon is None or haversine_km(near.lat, near.lon, lat, lon) > within:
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


def _has_code(row: dict, code: str) -> bool:
    """Is this one of the postal codes Open-Meteo lists for the row?"""
    codes = row.get("postcodes")
    return isinstance(codes, list) and code in codes


def _row_fits(row: dict, qualifier: str) -> bool:
    """Do these words ("Texas", "TX", "France", "the UK", "TX 75460 USA") narrow the search down to
    this row?"""
    country = _code(row.get("country_code"))
    regions = [_norm(row.get(key)) for key in ("admin1", "admin2", "admin3", "admin4") if row.get(key)]
    names = {"", *regions, _norm(row.get("country") or _UNNAMED.get(country, "")), country.lower()}

    def fits(words: str) -> bool:
        wanted = _norm(words)
        return wanted in names or wanted.removeprefix("the ") in names or _COUNTRY_ALIASES.get(wanted) == country or \
            _region_matches(words, country, regions) or _has_code(row, wanted)

    return _each(qualifier.split(), fits)


def _each(words: list[str], fits: Callable[[str], bool]) -> bool:
    """Does each of these words fit, or the names that they are put together from ("New York USA")?"""
    ends = [0]  # (that many of the words do)
    for count in range(1, len(words) + 1):
        if any(fits(" ".join(words[end:count])) for end in ends):
            ends.append(count)
    return ends[-1] == len(words)


def _pick_row(rows: list[dict], head: str, qualifiers: list[str], near: Place | None, *,
              strict: bool, home: str = "") -> dict | None:
    """The row of Open-Meteo's answer that the words most likely mean. ``strict``: the rows were
    found by the name alone, so every qualifier must fit one. ``home``: the user's own country."""
    rows = [r for r in rows if _number(r.get("latitude")) is not None and _number(r.get("longitude")) is not None
            and isinstance(r.get("name"), str) and r["name"].strip()]
    if not rows:
        return None
    def size(row: dict) -> float:
        return max(1.0, _number(row.get("population")) or 1.0)

    wanted = _norm(head)
    exact = [r for r in rows if _norm(r.get("name")) == wanted or (r is rows[0] and _is_called(r, wanted))]
    if exact:
        exact = _largest_first(exact)
        # The row the service puts first can be the same name in English ("München" finds Munich,
        # then two villages spelled München): a big town stays ahead of namesakes that are tiny
        # beside it. Not so a town whose name merely begins with the letters, as one longer
        # word: "Rio" finds Riobamba first, "Sahara" Sahāranpur.
        lead = rows[0]
        name = _norm(lead.get("name"))
        longer_word = name.startswith(wanted) and not name.startswith(wanted + " ")
        translated = lead not in exact and not longer_word and size(lead) >= BIG_TOWN and \
            all(size(lead) >= NEAR_FACTOR * size(r) for r in exact)
        rows = [lead, *exact] if translated else exact
    elif strict:
        return None
    if qualifiers:
        fitting = [r for r in rows if all(_row_fits(r, q) for q in qualifiers)]
        if fitting:
            rows = _in_the_state(fitting, qualifiers, home)
        elif strict:
            return None
    return rows[0] if near is None else _drawn(rows, near)


def _in_the_state(rows: list[dict], qualifiers: list[str], home: str) -> list[dict]:
    """Of some places that fit two letters, those in the American state and not in the country with
    these letters: "Richmond, CA" is in California, though Canada has a larger one, and "Salem, IN"
    not in India. To people in that country it is their own (``home``). And to people outside the
    United States a town that is tiny beside the one abroad is not the one ("London, CA")."""
    letters = {word.upper() for word in qualifiers if word.upper() in _US} - {home}
    if letters and home == "US":  # (WA is Washington, and to nobody else than Americans before Western Australia)
        return [row for row in rows if _code(row.get("country_code")) == "US"] or rows
    there = [row for row in rows if _code(row.get("country_code")) not in letters]
    if there and max(map(_people, rows)) <= TINY_BESIDE * max(map(_people, there)):
        return there
    return rows


def _drawn(rows: list[dict], near: Place) -> dict:
    """The one of some places of a name that somebody at ``near`` means by it. The first leads,
    and gives way

    * to the town they are in themselves ("Paris", for people in Paris, Texas);
    * to one in their own area, unless the first is far larger (from Cleveland "Medina" is the
      one in Ohio, and from New York "Oakland" is not the one in New Jersey) or one further off
      draws them many times as strongly (``OWN_AREA``);
    * to one near them that draws them more strongly than every other (``_outdraws``):
      "Springfield" is the one in Illinois from Chicago. But a small town some way off does not
      hide the city that everybody knows: from Cincinnati "Columbus" is the capital of Ohio
      (913,000 people, 160 km away) and not the one in Indiana (47,000, 120 km)."""
    top = rows[0]

    def away(row: dict) -> float:
        return _row_km(row, near.lat, near.lon)

    def strongest(towns: list[dict]) -> dict | None:
        return max(towns, key=lambda row: (_pull(row, near), -away(row)), default=None)

    here = strongest([row for row in rows if _is_called(row, _norm(near.name)) and away(row) <= SAME_SPOT_KM])
    if here is not None:
        return here
    area = strongest([row for row in rows if away(row) <= HOME_KM and _comparable(row, top)])
    drawn = strongest([row for row in rows if away(row) <= _reach(row) and
                       all(_outdraws(row, other, near) for other in rows if other is not row)])
    if area is not None and (drawn is None or not _draws_more(drawn, area, near, OWN_AREA)):
        return area
    return drawn or top


def _reach(row: dict) -> float:
    """How far around it people can mean a town by its name before a larger one: 150 km for one
    of 10,000 people, 300 km for one of 40,000. A part of a city is meant in and around that
    city only: from Chicago "Corona" is in California, and not the one in New York. (Something
    where nobody lives, a park or a mountain, only ever goes before others like it.)"""
    if not _people(row):
        return NEAR_KM
    return 2 * HOME_KM + (0.0 if _is_part(row) else min(NEAR_KM - 2 * HOME_KM, _people(row) / 200))


def _is_part(row: dict) -> bool:
    return str(row.get("feature_code") or "") == "PPLX"


def _people(row: dict) -> float:
    return _number(row.get("population")) or 0.0


def _weight(row: dict) -> float:
    """How many people a town counts as where the question is whether anybody would think of it:
    the seat of a state or region is known to more than live there (Toledo in Spain, 87,000
    people, and not the larger one in Brazil; Charleston, the capital of West Virginia)."""
    return _people(row) * (2 if str(row.get("feature_code") or "") == "PPLA" else 1)


def _largest_first(exact: list[dict]) -> list[dict]:
    """Open-Meteo's rows of one name with the one that leads in front. It lists towns ahead of
    parts of cities, islands and territories of the same name, whatever their size: "Hollywood"
    is the town in Florida before the part of Los Angeles, "Bali" a town in India before the
    island, "Jersey" a hamlet in Georgia before the island, "Bermuda" a mountain in Kazakhstan
    before Bermuda. One of those with more people than the row it put first leads instead. (A
    country does not push aside a town of its own: Hong Kong stays the city. And a country it
    put first stays first: Cuba the island has more people than Cuba the state, by its count.)"""
    first = exact[0]
    if _is_country_row(first):
        return exact
    best = first
    for row in exact[1:]:
        sort = str(row.get("feature_code") or "")
        if sort in _COUNTRY_KINDS:
            if str(first.get("feature_code") or "").startswith("PPL") and \
                    _code(row.get("country_code")) == _code(first.get("country_code")):
                continue
        elif sort != "PPLX" and not sort.startswith("ISL"):
            continue
        if _people(row) > _people(best):
            best = row
    return exact if best is first else [best, *(row for row in exact if row is not best)]


def _standing(row: dict, rows: list[dict], head: str, near: Place | None) -> str:
    """How far Open-Meteo's pick for a name by itself can be trusted.

    "sure": the pick is what it seems. A big town or a capital of that name, or a place of that
    name in the user's own area, or a town of some size near them, or a small one near them
    that was picked over a town elsewhere because it is near. Also a big town found under
    another name ("München" finds Munich). (Whether another town of the name is meant all the
    same is ``Geo._between``'s question.)

    "town": a town of some size has the name ("White House" in Tennessee, 11,000 people), but
    not near the user: a sight of the same name can outshine it, if it is clearly better known.
    So has a part of a city, however large.

    "weak": the name fits, but few people live there or none, or it is no town at all
    ("Central Park" is a hamlet of 2,700 in Washington State, "Patagonia" a town of 900 in
    Arizona). It gives way to what Wikipedia says the name stands for.

    "alike": nothing has the name itself, and the pick's name only begins like it or has more
    words ("Louvre" finds the town of Louvres, "Navy Pier" a park called Navy Pier Park).

    "code": three letters, and the pick is not simply a town of that name: it has them among
    its other names ("LAX" finds Los Angeles, "Goa" finds Genoa), or it is a small place far away
    and the letters were typed like a code ("ORD", which is a town in Nebraska too).

    "other": the pick goes by quite another name. That is the same place in another language
    or by a short name ("Sankt Moritz" finds St. Moritz), or a mere likeness of letters
    ("Indy" finds Inndyr in Norway, "Oahu" an islet called Ahuiroto)."""
    people = _people(row)
    name, said = _norm(row.get("name")), _norm(head)
    sort = str(row.get("feature_code") or "")
    if not name or not said:
        return "sure"
    if not _is_called(row, said):
        if _THREE_LETTERS.fullmatch(said) is not None:
            return "code"
        if people >= BIG_TOWN:
            return "sure"
        alike = name.startswith(said) or set(said.split()) < set(name.split())
        return "alike" if alike else "other"
    # (A capital is one however small: Monaco, Valletta. A part of a city is not what its name
    # means for being large: 128,000 people live in the part of Phoenix called Alhambra.)
    if _is_capital(row) or (people >= BIG_TOWN and not _is_part(row)):
        return "sure"
    lat, lon = _number(row.get("latitude")), _number(row.get("longitude"))
    if near is not None and lat is not None and lon is not None:
        away = haversine_km(near.lat, near.lon, lat, lon)
        if away <= HOME_KM or (away <= NEAR_KM and people >= NAMESAKE_TOWN):
            return "sure"
        if away <= NEAR_KM:
            # (Picked over a town elsewhere because it is near: that was weighed, and stands.)
            far = _pick_row(rows, head, [], None, strict=False)
            if far is not None and far is not row and _people(far) >= NAMESAKE_TOWN:
                return "sure"
    if _THREE_LETTERS.fullmatch(said) is not None and head.strip().isupper():
        return "code"
    return "town" if sort.startswith("PPL") and people >= SMALL_TOWN else "weak"


_THREE_LETTERS = re.compile(r"[a-z]{3}")  # (of a name as ``_norm`` writes it)


def _row_km(row: dict, lat: float, lon: float) -> float:
    """How far a row of Open-Meteo's is from a point (out of all reach when it has no place)."""
    at, by = _number(row.get("latitude")), _number(row.get("longitude"))
    return haversine_km(lat, lon, at, by) if at is not None and by is not None else math.inf


def _home(near: Place | None, country: str) -> str:
    """The user's own country, two letters ("" when nobody knows it)."""
    return (country or (near.country_code if near is not None else "")).upper()


def _at_home(row: dict, home: str) -> bool:
    """Is this row in the user's own country? (The territories of the United States are at home
    there.)"""
    code = _code(row.get("country_code"))
    return bool(home) and (code == home or (home == "US" and code in _US_TERRITORIES))


# What follows a town's name in the fuller form of it: "Newcastle upon Tyne", "Frankfurt am Main",
# "Santiago de Compostela", "Washington D.C." (and not "Richmond Hill", "Jersey City").
_IN_FULL = re.compile(r" (?:upon|on|under|by|am|an|im|in|ob|de|del|di|do|da|sur|sous|d c)\b")


def _goes_by_another_name(row: dict, said: str) -> bool:
    """Does the row have quite another name than the words ("Harare" for "Salisbury"), and not
    the words themselves, the fuller form of them ("Washington D.C." for "Washington"), or one
    with an "s" more or less ("Lyon" for "Lyons") or a letter doubled ("Odesa" for "Odessa")?"""
    name = _norm(row.get("name"))
    if _is_called(row, said) or said in (name + "s", name[:-1] if name.endswith("s") else "") or \
            _DOUBLED.sub(r"\1", name) == _DOUBLED.sub(r"\1", said):
        return False
    return not (name.startswith(said) and _IN_FULL.match(name, len(said)) is not None)


def _rivals(picked: dict, rows: list[dict], said: str, home: str, near: Place | None = None) -> list[dict]:
    """The other towns that a town's name can mean just as well: those in the user's own country
    and those near them first, then the ones elsewhere; of each the ones that draw them most
    (``_pull``), or the largest when nobody knows where the user is.

    One is as large or nearly so ("Springfield" in Missouri and in Massachusetts; not the
    Portland of Maine beside Oregon's), and beside a big town no small one itself. One is at home
    and the pick is abroad ("Santa Fe" in New Mexico beside Argentina's); beside a capital of a
    million people it has to be a big town itself (nobody means the Paris of Texas by "Paris").
    One simply has the name, while the pick goes by another one ("Salisbury" finds Harare, which
    was called that once). And one is near the user (``_close_by``: London in Ontario, for
    somebody in Detroit)."""
    people, abroad = _people(picked), bool(home) and not _at_home(picked, home)
    capital = _is_capital(picked)
    great, renamed = _great_capital(picked), _goes_by_another_name(picked, said)
    lat, lon = _number(picked.get("latitude")), _number(picked.get("longitude"))
    if lat is None or lon is None:
        return []
    # (Beside a small place far away only one at home counts: what else is meant by its name is
    # another question, see ``Geo._meant``.)
    small = people < SMALL_TOWN and (near is None or haversine_km(near.lat, near.lon, lat, lon) > NEAR_KM)
    out = []
    for row in rows:
        size = _weight(row)
        if row is picked or not str(row.get("feature_code") or "").startswith("PPL") or \
                not HOME_KM < _row_km(row, lat, lon) < math.inf or (small and not (abroad and _at_home(row, home))):
            continue
        if not _is_called(row, said) and (_goes_by_another_name(row, said) or size < BIG_TOWN):
            continue  # ("Newcastle upon Tyne" counts for "Newcastle", and "Newcastle-under-Lyme" is too small)
        if abroad and _at_home(row, home):
            enough = size >= (BIG_TOWN if great else VILLAGE)
        elif people < BIG_TOWN:
            enough = size >= max(SMALL_TOWN, people * RIVAL_SHARE)
        else:
            same_land = _code(row.get("country_code")) == _code(picked.get("country_code"))
            enough = not capital and size >= max(SIZEABLE_TOWN if same_land else BIG_TOWN, people * RIVAL_SHARE)
        if enough or (renamed and _is_called(row, said) and size >= NAMESAKE_TOWN) or _close_by(row, picked, near):
            out.append(row)

    def order(row: dict) -> tuple[bool, float]:
        elsewhere = not _at_home(row, home) and not _close_by(row, picked, near)
        if near is not None:
            return elsewhere, -_pull(row, near) * (_weight(row) / _people(row) if _people(row) else 1.0)
        return elsewhere, -_weight(row) if elsewhere else 0.0

    return sorted(out, key=order)


def _worth_naming(rows: list[dict], meant: dict, home: str, near: Place | None) -> list[dict]:
    """The other towns of a name that are worth a word beside the one that is meant. A small one
    somewhere in the user's own country is not when it is tiny beside a city abroad, or much
    smaller than another one at home, unless it is near them: nobody in Chicago who asks for
    "Newcastle" has to hear of the one in Wyoming (3,400 people), and somebody in Belfast has to
    hear of the one down the coast (8,000)."""
    share = RIVAL_SHARE if _at_home(meant, home) else 1 / NEAR_FACTOR
    enough = min(NAMESAKE_TOWN, share * _people(meant))
    return [row for row in rows if row is not meant and (
        not _at_home(row, home) or _people(row) >= enough or _close_by(row, meant, near)
        or (near is not None and _row_km(row, near.lat, near.lon) <= HOME_KM))]


def _namesakes(picked: dict, rows: list[dict], said: str) -> list[dict]:
    """The other towns of some size that have the name, wherever they are (no parts of cities)."""
    lat, lon = _number(picked.get("latitude")), _number(picked.get("longitude"))
    if lat is None or lon is None:
        return []
    return [row for row in rows if _is_called(row, said) and _people(row) >= SMALL_TOWN and
            str(row.get("feature_code") or "").startswith("PPL") and not _is_part(row) and
            HOME_KM < _row_km(row, lat, lon) < math.inf]


def _at_home_first(picked: dict, rivals: list[dict], rows: list[dict], said: str, home: str, near: Place | None, *,
                   heard: bool) -> dict:
    """The town that a name means when it stands for none of them by itself ("Richmond may refer
    to"). One in the user's own country goes before one abroad: a big town in any case, unless
    the other is a great capital; a smaller one if the other is not far larger (``HOME_FACTOR``),
    or draws them less all the same (``_outdraws``). And one at home that is much nearer for its
    size goes before another one at home (``_nearer``).

    ``heard``: Wikipedia was asked and said so. When it could not be asked, a town of some size
    stays what the name means, but for one that goes by quite another name (Harare, for
    "Salisbury")."""
    abroad = bool(home) and not _at_home(picked, home)
    renamed = abroad and _goes_by_another_name(picked, said)
    if not heard and not renamed and not (abroad and _people(picked) < SMALL_TOWN):
        return picked
    def within(row: dict) -> bool:
        return near is not None and _row_km(row, near.lat, near.lon) <= _reach(row)

    own = [row for row in rivals if _at_home(row, home) and (within(row) or not _is_part(row))]
    if not abroad:
        return _nearer([picked, *(row for row in own if _people(row) >= NAMESAKE_TOWN)], near)
    enough = NAMESAKE_TOWN if renamed else _people(picked) / HOME_FACTOR
    if not _great_capital(picked):
        enough = min(BIG_TOWN, enough)
    level = [row for row in own if _people(row) >= enough]
    # (Open-Meteo lists the seat of a county before a larger suburb of the same name: Canton in
    # Ohio, Canton in Michigan. Its order stands among towns of about one size.)
    meant = next((row for row in rows if any(row is one for one in level) and
                  _people(row) >= max(map(_people, level)) / 2), picked)
    if not level and near is not None:
        # (None is large enough to be thought of from everywhere in the country.)
        level = [row for row in own if (_people(row) >= SMALL_TOWN or within(row)) and
                 all(_outdraws(row, other, near, known=_is_capital(other)) for other in (picked, *rivals)
                     if other is not row)]
    return _nearer([meant, *level], near)


def _is_capital(row: dict) -> bool:
    return str(row.get("feature_code") or "") == "PPLC"


def _great_capital(row: dict) -> bool:
    """Is this a capital of a million people, which is what its name means everywhere?"""
    return _is_capital(row) and _people(row) >= METROPOLIS


def _nearer(towns: list[dict], near: Place | None) -> dict:
    """The first of some towns, or the one that is much nearer to the user for its size: from New
    York "Arlington" is the one in Virginia (330 km, 239,000 people) and not the one in Texas
    (2,200 km, 394,000). A far smaller one has to be nearer still, and so has one beside the
    capital of a state: from Los Angeles "Albany" is in New York, and not in Oregon."""
    first = towns[0]
    if near is None:
        return first
    seat = str(first.get("feature_code") or "") == "PPLA"

    def times(row: dict) -> float:
        if _code(row.get("country_code")) != _code(first.get("country_code")):
            return 1.0
        return MUCH_NEARER if _comparable(row, first) and not seat else OUTDRAWS

    nearer = [row for row in towns[1:] if _draws_more(row, first, near, times(row))]
    return max(nearer, key=lambda row: _pull(row, near), default=first)


def _pull(row: dict, near: Place, *, land: bool = False) -> float:
    """How strongly a town draws people from ``near``: how many it has for how far away it is.
    One in their own state counts twice: from Cleveland "Warren" is the one in Ohio, though the
    one in Michigan is three times as large and only twice as far. ``land``: one in their own
    country does, wherever it is in it (that is what counts beside a town abroad)."""
    code, home = _code(row.get("country_code")), near.country_code.upper()
    state, times = _norm(row.get("admin1")), 1.0
    if state and near.region and code == home != "GB" and (
            state == _norm(near.region) or _region_matches(near.region, code, [state])):
        times *= OWN_STATE
    if land and _at_home(row, home):
        times *= OWN_COUNTRY
    return max(1.0, _people(row)) * times / max(HOME_KM, _row_km(row, near.lat, near.lon))


def _draws_more(row: dict, other: dict, near: Place, times: float = 1.0) -> bool:
    """Does a town draw somebody at ``near`` more strongly than another one, or that many times
    as strongly?"""
    land = _code(row.get("country_code")) != _code(other.get("country_code"))
    return _pull(row, near, land=land) >= times * _pull(other, near, land=land)


def _comparable(row: dict, other: dict) -> bool:
    """Is a town at least a twentieth of another one's size?"""
    return max(1.0, _people(row)) * NEAR_FACTOR >= _people(other)


def _outdraws(row: dict, other: dict, near: Place, *, known: bool = True) -> bool:
    """Does a town near the user draw them more strongly than another one of its name, so that it
    is meant instead? That is enough beside one of about its size in the same country, and for
    one at home beside a town abroad that is no capital. Beside any other it has to be much the
    stronger (``OUTDRAWS``), since everybody knows those: "Alexandria" is the one in Virginia
    from Washington, and "Rome" stays in Italy from Atlanta. (``known``: False when the name is
    known to stand for none of them, so that a town abroad has no such lead.)

    A small town is never meant instead of one far larger; nor, some way off, instead of a
    sizeable one in the same country: from Minneapolis "Buffalo" is in New York, though there is
    one 50 km away with 16,000 people."""
    abroad = _code(row.get("country_code")) != _code(other.get("country_code"))
    even, far = _comparable(row, other), _row_km(row, near.lat, near.lon) > HOME_KM
    if _people(row) < (NAMESAKE_TOWN if far else SMALL_TOWN) and (
            not even or (far and not abroad and _people(other) >= SIZEABLE_TOWN)):
        return False
    even = even and (not abroad or (_at_home(row, near.country_code.upper()) and not _is_capital(other)))
    return _draws_more(row, other, near, 1.0 if even or (abroad and not known) else OUTDRAWS)


def _doubtful(picked: dict, rivals: list[dict], near: Place) -> bool:
    """Was a town picked because it is near, though its name may well stand for a sizeable one
    abroad? Not in the user's own area, and not when it is of some size and much the stronger
    draw ("Athens", for somebody in Atlanta)."""
    times = OUTDRAWS * max(1.0, BEYOND_DOUBT / max(1.0, _people(picked)))
    return _row_km(picked, near.lat, near.lon) > HOME_KM and any(
        _people(row) >= SIZEABLE_TOWN and _code(row.get("country_code")) != _code(picked.get("country_code")) and
        not _draws_more(picked, row, near, times) for row in rivals)


def _close_by(row: dict, picked: dict, near: Place | None) -> bool:
    """Is this a town near the user that draws them enough to be named beside the picked one? In
    their own area a village can be; further off it has to be of some size, by itself or beside
    the picked one."""
    away = math.inf if near is None else _row_km(row, near.lat, near.lon)
    if near is None or away > NEAR_KM or _people(row) < VILLAGE:
        return False
    known = away <= HOME_KM or _people(row) >= NAMESAKE_TOWN or _comparable(row, picked)
    return _draws_more(row, picked, near, WORTH_A_WORD if known else 1.0)


def _about(article: _Article | None, rows: list[dict], picked: dict | None = None) -> dict | None:
    """The town that an article is about, of Open-Meteo's rows for the name (None: none is, or it
    is about several things). A part of a city is it only when no town is; the picked row can be
    it whatever it is (Bali is an island)."""
    if article is None or article.lat is None or article.lon is None:
        return None
    there = [(_is_part(row), far, at) for at, row in enumerate(rows)
             if (row is picked or str(row.get("feature_code") or "").startswith("PPL"))
             and (far := _row_km(row, article.lat, article.lon)) <= article.km]
    return rows[min(there)[2]] if there else None


def _listed_town(spot: Place, rows: list[dict], said: str) -> dict | None:
    """Open-Meteo's row for an entry of the map's that is a town of the name (None: the entry is
    something else, or Open-Meteo does not have it)."""
    if spot.kind not in ("city", "area"):
        return None
    there = [(far, at) for at, row in enumerate(rows)
             if str(row.get("feature_code") or "").startswith("PPL") and _is_called(row, said)
             and (far := _row_km(row, spot.lat, spot.lon)) <= SAME_SPOT_KM]
    return rows[min(there)[1]] if there else None


def _stands_for(known: dict, towns: list[dict], home: str, near: Place | None) -> Place | None:
    """The place for a name that stands for one of the towns that have it. One at home that is
    about as large is meant all the same (Dover in Delaware, though the name stands for the one
    in England), and a somewhat smaller one is worth a word, like one near the user."""
    own = [row for row in towns if _at_home(row, home) and not _at_home(known, home)]
    meant = max((row for row in own if _people(row) >= ABOUT_AS_LARGE * _people(known)), key=_people, default=known)
    place = _open_meteo_place(meant)
    if place is None or meant is not known:
        return _with_others(place, [known]) if place is not None else None
    return _with_others(place, [row for row in towns if row is not known and (_close_by(row, known, near) or (
        any(row is one for one in own) and _weight(row) >= RIVAL_SHARE * _people(known)))])


def _own_side(picked: dict | None, rows: list[dict], home: str) -> dict | None:
    """The picked town, or its other half on the user's own side of the border: "Niagara Falls"
    is the one in New York for somebody in the United States, and the one in Ontario for somebody
    in Canada."""
    if picked is None or not home or _at_home(picked, home):
        return picked
    lat, lon = _number(picked.get("latitude")), _number(picked.get("longitude"))
    for row in rows:
        if _at_home(row, home) and _norm(row.get("name")) == _norm(picked.get("name")) and _people(row) >= VILLAGE and \
                str(row.get("feature_code") or "").startswith("PPL") and lat is not None and lon is not None and \
                _row_km(row, lat, lon) <= 2 * NEXT_DOOR_KM:
            return row
    return picked


def _fame(town: dict, found: list[dict], said: str) -> float:
    """How well known the map says one of Open-Meteo's towns is under a name, or under the fuller
    form of it that the town goes by ("Newcastle upon Tyne"). 0.0 when the map's rows do not have
    it under either."""
    lat, lon = _number(town.get("latitude")), _number(town.get("longitude"))
    if lat is None or lon is None:
        return 0.0
    names = {said} if _goes_by_another_name(town, said) else {said, _norm(town.get("name"))}
    return max((_known(row) for row in found if _carries(row, names) in ("name", "foreign")
                and _distance_of(row, lat, lon) <= SAME_SPOT_KM), default=0.0)


def _as_well_known(towns: list[dict], found: list[dict], said: str, picked: dict) -> list[dict]:
    """The towns that the map knows about as well as the picked one, or better: Bloomington in
    Indiana and in Illinois beside the one in Minnesota (not Hollywood in Florida beside the part
    of Los Angeles, which everybody knows)."""
    own = _fame(picked, found, said)
    return [row for row in towns if _open_meteo_place(row) is not None and
            (known := _fame(row, found, said)) > 0 and known >= own - CLEARLY]


def _distance_of(row: dict, lat: float, lon: float) -> float:
    """How far a row of the map's is from a point (out of all reach when it has no place)."""
    at, by = _number(row.get("lat")), _number(row.get("lon"))
    return haversine_km(lat, lon, at, by) if at is not None and by is not None else math.inf


def _with_others(place: Place, rows: list[dict]) -> Place:
    """The place with the names of the other ones that its name can mean, at most three."""
    names: list[str] = []
    for row in rows:
        other = _open_meteo_place(row)
        if other is not None and other.label() not in (place.label(), *names):
            names.append(other.label())
    return replace(place, others=tuple(names[:3]))


def _larger_namesakes(rows: list[dict], picked: dict | None) -> tuple[tuple[float, float], ...]:
    """Where Open-Meteo has other towns of the pick's name with more people than the pick."""
    if picked is None:
        return ()
    out = []
    for row in rows:
        lat, lon = _number(row.get("latitude")), _number(row.get("longitude"))
        if row is not picked and _norm(row.get("name")) == _norm(picked.get("name")) and lat is not None \
                and lon is not None and _people(row) > _people(picked):
            out.append((lat, lon))
    return tuple(out)


def _is_airport(row: dict) -> bool:
    """Is this row of Open-Meteo's an airport?"""
    return str(row.get("feature_code") or "") == "AIRP"


def _fits(place: Place, rest: str, towns: Iterable[str] = ()) -> bool:
    """Do the words behind a name say where this place is ("Virginia", "Chicago, IL 60666, USA")?
    What stands between two commas is enough: the others can be a street or a part of the town.
    ``towns``: the ones it belongs to, beside its own."""
    regions = [_norm(place.region)] if place.region else []
    here = {*regions, *map(_norm, towns), _norm(place.locality)}
    land = {_norm(place.country), place.country_code.lower()}

    def close(words: str) -> bool:
        return _norm(words) in here or _region_matches(words, place.country_code, regions)

    def fits(words: str) -> bool:
        return close(words) or _norm(words) in land or _COUNTRY_ALIASES.get(_norm(words)) == place.country_code

    parts = without_codes(rest)
    if any(_each(words, close) for words in parts):
        return True
    # (Massachusetts is in the USA as well, but "Logan airport, Logan, UT, USA" is not there.)
    if any(_norm(" ".join(words)) in _states_of(place.country_code) for words in parts):
        return not regions  # (nobody could say which state it is in)
    return any(_each(words, fits) for words in parts)


def _states_of(*countries: str) -> set[str]:
    """The states of some countries, by their names and by their letters."""
    letters = {"US": _US, "CA": _CANADA, "AU": _AUSTRALIA}
    return {*(name for name, state in _STATES.items() if state.country in countries),
            *(code.lower() for country in countries for code in letters.get(country, ()))}


def _says_a_state(rest: str) -> bool:
    """Do these words name a state or a country, wherever that is ("UT 84321", "utah usa")?"""
    known = {*_states_of(*_STATE_COUNTRIES), *_STATE_COUNTRIES.values(), *_COUNTRY_ALIASES}
    return any(_each(words, lambda some: _norm(some) in known) for words in without_codes(rest))


def _called_so(town: str, near: Place | None) -> list[tuple[airports.Airport, float]]:
    """The airports in the list that are those of a town (or an area) of this name, wherever it is;
    the one first that draws the user most, or the largest when nobody knows where they are."""
    those = [airport for airport in airports.listed().values() if airport.serves({_norm(town)})] if town else []
    pairs = [(airport, airport.km(near.lat, near.lon) if near is not None else 0.0) for airport in those]
    return sorted(pairs, key=lambda pair: -airports.drawn(*pair))


def _which_airport(fields: list[tuple[airports.Airport, float]], own: list[tuple[airports.Airport, float]], *,
                   nearest: bool, asked: bool) -> tuple[airports.Airport, list[airports.Airport]]:
    """(the airport that is meant, the others that are worth a word), given those around a place and
    those of the town itself, each with its distance, the one that most people there use first.
    ``asked``: somebody named the town, so that only its own ones can be meant."""
    if nearest:
        meant = min(fields, key=lambda pair: pair[1])
        rest = [pair for pair in fields if airports.drawn(*pair) > airports.drawn(*meant)]
    else:
        meant = (own or fields)[0]
        least = airports.drawn(*meant)
        rest = [pair for pair in (own or fields) if airports.drawn(*pair) >= WORTH_NAMING * least]
        if own and not asked:  # ("the airport" in Santa Barbara can be the one of Los Angeles)
            rest += [pair for pair in fields if pair not in own and airports.drawn(*pair) >= least]
    return meant[0], [airport for airport, _ in rest if airport is not meant[0]][:3]


def _all_names(row: dict) -> set[str]:
    """Every name that the map has for a thing, as ``_norm`` writes them."""
    details = row.get("namedetails") if isinstance(row.get("namedetails"), dict) else {}
    return {_norm(name) for name in (row.get("name"), *details.values())} - {""}


def _airport_code(row: dict) -> str:
    """The three letters of an airport on the map ("lax"), "" for any other thing."""
    details = row.get("namedetails") if isinstance(row.get("namedetails"), dict) else {}
    code = _norm(details.get("iata"))
    return code if _THREE_LETTERS.fullmatch(code) is not None else ""


def _lettered(rows: list[dict], said: str) -> dict | None:
    """The best-known thing on the map that has these letters as its name, in whatever language,
    as a short or other name, or as its airport code (None: nothing that anybody would know). An
    airport is what its code means unless something else is clearly better known: "LAS" is the one
    of Las Vegas and not Laas, a village in France, while "PEI" is the island in Canada."""
    fitting = [row for row in rows if (_airport_code(row) == said or _carries(row, {said}) in ("name", "alias", "foreign"))
               and _known(row) >= LOCAL_SIGHT and nominatim_place(row) is not None]
    return max(fitting, key=lambda row: _known(row) + (CLEARLY if _airport_code(row) == said else 0.0), default=None)


@dataclass(frozen=True)
class _Article:
    """What Wikipedia has under a name."""

    title: str  # of the article the name leads to ("Los Angeles" for "LA")
    lat: float | None = None  # its point; None: it is no one spot on the map (see ``_read_articles``)
    lon: float | None = None
    km: float = SAME_SPOT_KM  # this close to the point, a thing of the name is the thing itself
    span: float = 0.0  # kilometres across, as the article says (a park 1, an island 50, a desert 3,000)
    country: str = ""  # two letters, when the article says
    region: str = ""  # the state or province by the letters for it ("NY"), when the article says
    sort: str = ""  # what kind of thing, in the article's own word ("country", "city", "landmark", "isle")
    several: bool = False  # the name stands for several things (a "disambiguation" page)


# What Wikipedia calls the point of a state or province, of a county and of a district.
_ARTICLE_AREAS = frozenset({"adm1st", "adm2nd", "adm3rd"})
# Words a title is not written large in ("Great Wall of China", "Arc de Triomphe").
_SMALL_WORDS = frozenset({"a", "an", "and", "as", "at", "by", "de", "del", "der", "des", "di", "du", "for", "in",
                          "la", "le", "of", "on", "the", "to", "van", "von", "y"})
# An article about a business or a body with branches has a point too (its head office): a name
# like that means the branch around the corner, which the map knows. What gives them away is
# the line Wikipedia describes the article with ("American multinational retail corporation").
_NO_PLACE = re.compile(
    r"\b(?:compan(?:y|ies)|corporation|conglomerate|multinational|retailers?|chains?|franchis\w*|brands?|"
    r"manufacturers?|makers?|automakers?|booksellers?|sellers?|suppliers?|providers?|distributors?|wholesalers?|"
    r"airlines?|subsidiar(?:y|ies)|firms?|startups?|banking|credit unions?|financial services|insurance|insurers?|"
    r"(?:national|commercial|investment|retail|savings|private|online|multinational)\s+banks?|"
    r"organi[sz]ations?|agenc(?:y|ies)|cooperatives?|non-?profits?|charit(?:y|ies)|associations?|fraternit(?:y|ies))\b",
    re.IGNORECASE)
# Nor is a name's first meaning always a place of today: "Moab" is an Iron Age kingdom there
# (and a town in Utah), "Zion" a synonym for Jerusalem (and a town in Illinois).
_NOT_NOW = re.compile(r"\b(?:kingdoms?|empires?|dynast(?:y|ies)|caliphates?|sultanates?|khanates?|civili[sz]ations?|"
                      r"synonyms?|nicknames?|biblical|mythical|mythological|fictional|legendary)\b", re.IGNORECASE)
# ("Island chain in the Pacific" and the like are places all the same.)
_CHAIN_OF_LAND = re.compile(r"\b(?:island|mountain|volcanic|barrier|lake)\s+chains?\b|"
                            r"\bchains?\s+of\s+(?:\w+\s+)?(?:islands?|islets?|lakes?|mountains?|volcanoes|hills|"
                            r"atolls?|reefs?|cays|keys)\b", re.IGNORECASE)


def _titles(query: str, *, the: bool = False) -> list[str]:
    """The ways to ask Wikipedia for these words, at most four: as typed, as a title is written
    ("great wall of china" as "Great Wall of China"), a short word in capitals ("nyc" as
    "NYC"), and with ``the`` a name of one or two words with "The" in front ("The Pentagon").
    None for words that could not be a title."""
    words = " ".join(query.split())
    if not words or re.search(r"[|#<>\[\]{}\x00-\x1f]", words) or len(words.encode("utf-8")) > 200:
        return []
    parts = words.split(" ")
    if words.isupper() and len(words) > 4:  # ("CENTRAL PARK")
        parts = [part.lower() for part in parts]

    def written(at: int, part: str) -> str:
        if at and part.lower() in _SMALL_WORDS and not (part.isupper() and len(part) > 1):
            return part.lower()
        return part[:1].upper() + part[1:]

    titled = " ".join(written(at, part) for at, part in enumerate(parts))
    out = [words]
    for other in (titled,
                  words.upper() if len(parts) == 1 and 2 <= len(words) <= 4 and words.isalpha() else "",
                  f"The {titled}" if the and len(parts) <= 2 and parts[0].lower() != "the" else ""):
        if other and other not in out:
            out.append(other)
    return out


def _spellings(query: str) -> list[str]:
    """Three letters as Wikipedia can have them: a code ("LAX") and a name ("Goa"). The way they
    were typed goes first when that is how a name is written."""
    words = "".join(query.split())
    if not words.isalpha():
        return []
    code, name = words.upper(), words.capitalize()
    return [name, code] if words == name else [code, name]


def _read_articles(obj: object, titles: list[str]) -> _Article | None:
    """Wikipedia's answer about some titles as the one article that says most: the first that
    is about one thing with a point on the map, else the first there is. An article is given no
    point when it is about several things, about something on another world, about a business
    or a body with branches (``_NO_PLACE``), or about a realm or an idea (``_NOT_NOW``)."""
    query = obj.get("query") if isinstance(obj, dict) else None
    if not isinstance(query, dict):
        return None
    steps: dict[str, dict[str, str]] = {"normalized": {}, "redirects": {}}
    for key, table in steps.items():
        for item in query.get(key) if isinstance(query.get(key), list) else ():
            if isinstance(item, dict) and isinstance(item.get("from"), str) and isinstance(item.get("to"), str):
                table[item["from"]] = item["to"]
    pages = {page["title"]: page for page in (query.get("pages") if isinstance(query.get("pages"), list) else ())
             if isinstance(page, dict) and isinstance(page.get("title"), str)}
    found: list[_Article] = []
    for asked in titles:
        name = steps["normalized"].get(asked, asked)
        page = pages.get(steps["redirects"].get(name, name))
        if page is None or page.get("missing") or page.get("invalid") or page.get("ns") not in (0, None):
            continue
        article = _article_of(page)
        if article is not None and article not in found:
            found.append(article)
    for article in found:
        if article.lat is not None and not article.several:
            return article
    return found[0] if found else None


def _article_of(page: dict) -> _Article | None:
    title = _one_line(page.get("title"), 100)
    if not title:
        return None
    props = page.get("pageprops") if isinstance(page.get("pageprops"), dict) else {}
    several = "disambiguation" in props
    about = _CHAIN_OF_LAND.sub(" ", _one_line(page.get("description"), 300))
    if several or _NO_PLACE.search(about) is not None or _NOT_NOW.search(about) is not None:
        return _Article(title=title, several=several)
    for spot in page.get("coordinates") if isinstance(page.get("coordinates"), list) else ():
        if not isinstance(spot, dict) or spot.get("globe") not in ("earth", None, ""):
            continue
        lat, lon = _number(spot.get("lat")), _number(spot.get("lon"))
        if lat is None or lon is None or not _on_earth(lat, lon):
            continue
        span = min(MAX_REACH_KM * 10, max(0.0, (_number(spot.get("dim")) or 0.0) / 1000.0))
        return _Article(title=title, lat=lat, lon=lon, km=min(MAX_REACH_KM, max(SAME_SPOT_KM, span)), span=span,
                        country=_code(spot.get("country")), region=_one_line(spot.get("region"), 6).upper(),
                        sort=_one_line(spot.get("type"), 20).lower())
    return _Article(title=title)


def _known(row: dict) -> float:
    """How well known OpenStreetMap's search says a thing is, from 0 to 1."""
    return _number(row.get("importance")) or 0.0


# The names a thing on the map goes by: its own, and its short and other ones.
# (Not its codes: "DC" is the reference of Bogotá's capital district before it is Washington's.)
_OWN_NAMES = frozenset({"name", "official_name", "int_name", "nat_name", "reg_name"})
_OTHER_NAMES = frozenset({"short_name", "alt_name", "loc_name", "old_name"})


def _carries(row: dict, names: set[str]) -> str:
    """How a row of the map's answer has one of these names: "name" (it is called just that, where
    it is or in English), "alias" (that is a short or other name of it: "LA", "Rio"), "foreign"
    (its name in some other language: Augsburg is "Augusta" in Italian, and a village in France
    "Las" in Occitan), "more" (it is called that and more: "Yosemite National Park" for
    "Yosemite"), or "" (it is not)."""
    own = _norm(row.get("name"))
    if own in names:
        return "name"
    details = row.get("namedetails") if isinstance(row.get("namedetails"), dict) else {}
    local = f" {_norm(details.get('name'))} "
    ways = set()
    for key, value in details.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        sort, _, language = key.partition(":")
        name = _norm(value)
        if sort in _OWN_NAMES and name in names:
            # (Where people speak two languages, the map writes both: "Bolzano - Bozen".)
            if language in ("", "en") or f" {name} " in local:
                return "name"
            ways.add("foreign")
        elif sort in _OTHER_NAMES and any(_norm(part) in names for part in value.split(";")):
            ways.add("alias")
    for way in ("alias", "foreign"):
        if way in ways:
            return way
    return "more" if any(own.startswith(name + " ") for name in names) else ""


def _famous(rows: list[dict], names: set[str], place: Place | None, *, exact: bool, confirm: bool,
            loose: bool = True, town: bool = False,
            larger: tuple[tuple[float, float], ...] = ()) -> tuple[dict | None, bool]:
    """(the best-known thing the map has under one of these names, when it is famous and not
    Open-Meteo's own pick; whether the pick is itself that best-known thing).

    Famous: well known enough to be what a name means (``FAMOUS``; ``ALIAS_FAMOUS`` for a thing
    that only has the name as a short or other one, or in another language). ``exact``: the pick
    has the name too, so the thing must be clearly better known than the pick's own entry on the
    map (the town of Lincoln Park in Michigan, 0.50, does not outshine the part of Chicago, 0.42;
    the White House, 0.70, does outshine White House in Tennessee, 0.40). ``town``: the pick is a
    town of some size that has the name, and only things that are called that themselves come up
    beside it: nobody means Guangzhou by "Canton" in the country of Canton, Ohio, nor Augsburg by
    "Augusta", which is what Italians call it. ``confirm``: a famous thing at
    the pick's own spot is the pick (not so when the pick only has a name like it: the pier
    beside Navy Pier Park is not the park). ``loose``: a thing called that and more counts when
    nothing is called just that. ``larger``: where Open-Meteo has larger towns of the pick's name.
    A famous thing at one of them needs only half the margin, as two witnesses speak for it
    (Petra in Jordan, 0.56 and 14,000 people, beside Petra on Mallorca, 0.47 and 2,700)."""
    carried: list[tuple[float, dict, Place, str]] = []
    for row in rows:
        how = _carries(row, names)
        spot = nominatim_place(row) if how and (loose or how != "more") else None
        if spot is not None:
            carried.append((_known(row), row, spot, how))
    own = 0.0  # how well known the pick's own entry is
    if place is not None:
        own = max((known for known, _row, spot, _how in carried
                   if haversine_km(place.lat, place.lon, spot.lat, spot.lon) <= SAME_SPOT_KM), default=0.0)
    for wanted in (("name",) if town else ("name", "alias", "foreign"), ("more",)):
        best: tuple[float, dict, Place, str] | None = None
        for item in carried:
            if item[3] in wanted and item[0] >= (ALIAS_FAMOUS if item[3] in ("alias", "foreign") else FAMOUS) \
                    and (best is None or item[0] > best[0]):
                best = item
        if best is None:
            continue
        known, row, spot, _how = best
        if confirm and place is not None and \
                haversine_km(place.lat, place.lon, spot.lat, spot.lon) <= SAME_SPOT_KM:
            return None, True
        backed = known >= own + CLEARLY / 2 and any(
            haversine_km(lat, lon, spot.lat, spot.lon) <= SAME_SPOT_KM for lat, lon in larger)
        if exact and known < own + CLEARLY and not backed:
            return None, False
        return row, False
    return None, False


def _not_outshone(around: list[dict], known: float, listed: list[dict], said: str) -> list[dict]:
    """What the map has around the user, but for the towns of the name that Open-Meteo lists
    (``listed``) and that are less well known than the one at home that is meant otherwise
    (``known``). Those were weighed when that one was picked, and were too small or too far away
    then (``_drawn``): the Bangor of Michigan, 140 km from Chicago, beside the one in Maine."""
    def town(row: dict) -> bool:
        spot = nominatim_place(row)
        return spot is not None and _listed_town(spot, listed, said) is not None

    return [row for row in around if _known(row) >= known or not town(row)]


def _local(rows: list[dict], said: str, near: Place, *, strict: bool) -> dict | None:
    """What people around the user mean by a name: the best-known thing near them that the map
    has under it, when it is known at all (``LOCAL_SIGHT``); of several about as well known,
    the nearest. A thing counts when its name has all the words ("Chicago Union Station" for
    "Union Station"); ``strict``: only when it is called just that (a town of some size already
    has the name: "Santa Fe Springs" is not "Santa Fe")."""
    words = set(said.split())
    fitting: list[tuple[float, float, dict]] = []
    for row in rows:
        name = _norm(row.get("name"))
        spot = nominatim_place(row) if (name == said if strict else bool(words) and words <= set(name.split())) \
            else None
        if spot is None or _known(row) < LOCAL_SIGHT:
            continue
        away = haversine_km(near.lat, near.lon, spot.lat, spot.lon)
        if away <= NEAR_KM:
            fitting.append((_known(row), away, row))
    just = [item for item in fitting if _norm(item[2].get("name")) == said]
    fitting = just or fitting
    if not fitting:
        return None
    top = max(known for known, _away, _row in fitting)
    return min((item for item in fitting if item[0] >= top - 0.05), key=lambda item: item[1])[2]


def _notable(rows: list[dict], said: str, country: str) -> dict | None:
    """The best-known real place or sight with all the words in its name (``NOTABLE``); of
    several about as well known, one in the user's own country ("Pentagon" is a part of
    Brussels and a station in Arlington, Virginia)."""
    words = set(said.split())
    fitting = [row for row in rows if words and words <= set(_norm(row.get("name")).split())
               and _known(row) >= NOTABLE and nominatim_place(row) is not None]
    if not fitting:
        return None
    best = max(fitting, key=_known)
    home = (country or "").lower()
    if home:
        for row in fitting:
            address = row.get("address") if isinstance(row.get("address"), dict) else {}
            if _known(row) >= _known(best) - CLEARLY and str(address.get("country_code") or "").lower() == home:
                return row
    return best


def _beside(found: Place, place: Place | None) -> Place:
    """``found``, with the time zone Open-Meteo told for its own pick when that is next door."""
    if place is None or found.timezone or not place.timezone or \
            haversine_km(place.lat, place.lon, found.lat, found.lon) > NEXT_DOOR_KM:
        return found
    return replace(found, timezone=place.timezone)


def _row_place(row: dict) -> Place | None:
    """A row of Open-Meteo's that a second opinion led to, as a place. A country's row is the
    country ("Nippon" leads to Japan): ``geocode`` asks for its capital."""
    return _open_meteo_place(row, kind="country" if _is_country_row(row) else "city")


def _open_meteo_place(row: dict, *, kind: str = "city", postcode: str = "") -> Place | None:
    lat, lon = _number(row.get("latitude")), _number(row.get("longitude"))
    if lat is None or lon is None or not _on_earth(lat, lon):
        return None
    tz = row.get("timezone") if zone(row.get("timezone")) is not None else ""
    name = _one_line(row.get("name"), 80)
    if str(row.get("feature_code") or "").startswith("PPL"):
        # (Open-Meteo calls the city of Billings, Montana, "Billings Metropolitan Area".)
        name = _METRO.sub("", name) or name
    if kind == "city" and _is_airport(row):
        kind = "airport"
    letters = _code(row.get("country_code"))
    return Place(name=name, lat=lat, lon=lon, region=_one_line(row.get("admin1"), 80),
                 country=_one_line(row.get("country"), 80) or _UNNAMED.get(letters, ""), country_code=letters,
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
        kind = "airport" if sort == "aerodrome" else "poi"
    street = " ".join(part for part in (_one_line(address.get("house_number"), 20),
                                        _one_line(address.get("road"), 80)) if part)
    if not name:
        name = street or town or _one_line(_one_line(row.get("display_name"), 400).split(",")[0], 100)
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
    elif props.get("osm_value") == "aerodrome":
        kind = "airport"
    else:
        kind = "city" if sort in _PHOTON_TOWNS else ("address" if sort in ("house", "street")
                                                     and not props.get("name") else "poi")
    return Place(name=name, lat=lat, lon=lon,
                 locality="" if kind in ("city", "country") or _norm(town) == _norm(name) else town,
                 region=_one_line(props.get("state"), 80), country=_one_line(props.get("country"), 80),
                 country_code=_code(props.get("countrycode")), kind=kind,
                 postcode=_one_line(props.get("postcode"), 16),
                 detail=street if kind not in ("city", "country", "airport") and _norm(street) != _norm(name) else "",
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
