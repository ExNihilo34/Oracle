"""Places nearby and routes, from OpenStreetMap.

* ``Maps.nearby(what, centre)``: cafes, pharmacies, pizza, a shop by its name... around a point.
  ``plan_of`` reads what was asked for as one of three things, and each is looked for in the way
  that finds the nearest ones:

  - A kind of place ("coffee", "pharmacy"). OpenStreetMap's own search (Nominatim) is asked for
    the places of that kind nearest to the point: it knows opening hours, phone numbers, web
    sites and cuisines, and looks about 11 km far. Photon is asked for the same kind in order
    of distance, up to 50 km, without those details. Put together, the nearest come first.
  - A kind narrowed down by a word ("sushi restaurant", "pizza", "vegan cafe", "Shell gas
    station", "24 hour pharmacy"). No service here can search by cuisine or brand, so the
    nearest places of the kind are asked for and the ones picked whose cuisine, diet tags, name,
    brand or opening hours say so; Photon adds places that have the word in their name. There
    can be more than what is found this way, and the result says that it was picked.
  - A name ("Starbucks", "Trader Joe's"): both services are asked for the name around the
    point.
* ``Maps.route(origin, destination, mode)``: the way by car, by bike or on foot, with its
  length, the time it takes without traffic and the turns (the routers of OpenStreetMap
  Germany; for a car also OSRM's own). A stretch on a ferry or a car train is a step of its
  own. Turns along ways without a name (on foot in a city, nearly every sidewalk) are folded
  into one step that says how far they lead. Of a long way the start, the end, every crossing
  and the longest stretches are kept, and what lies between them is counted. When none of the
  routers answers, the way on foot or by bike comes from Transitous.
* ``Maps.on_land(route, origin, destination)``: a way that takes a ferry, weighed against the
  one that takes none. The router for walkers takes a boat as lightly as a street: it sends
  people along a river on a river taxi that needs longer than the walk.

OpenStreetMap is made by volunteers: it has no ratings or reviews, opening hours can be
missing or old, and a new shop may not be there yet. The tool says so.

What leaves the PC for a search nearby: the point, rounded to about a hundred metres, and
either the kind's tag ("amenity=cafe") or the words that were asked for. For a route: its two
ends.

Dependency rule: this module imports the standard library, ``oracle.live.net``,
``oracle.live.geo`` and (for Transitous) ``oracle.live.transit``.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import re
from collections.abc import Awaitable
from dataclasses import dataclass, field, replace
from typing import Any

from oracle.live.geo import Place, _box, _norm, _number, _on_earth, _one_line, bearing, compass, haversine_km
from oracle.live.net import Fetcher, LiveError
from oracle.live.transit import PLAN_URL, rows

__all__ = ["MODES", "Maps", "Nearby", "Plan", "Route", "Spot", "Step", "is_terminal", "one_of", "plan_of"]

NOMINATIM_SEARCH = "https://nominatim.openstreetmap.org/search"
PHOTON_SEARCH = "https://photon.komoot.io/api/"
PHOTON_REVERSE = "https://photon.komoot.io/reverse"
ROUTERS = {  # mode -> (service id, address) in the order they are tried
    "drive": (("osrm", "https://routing.openstreetmap.de/routed-car/route/v1/driving/"),
              ("osrm-demo", "https://router.project-osrm.org/route/v1/driving/")),
    "bike": (("osrm", "https://routing.openstreetmap.de/routed-bike/route/v1/driving/"),),
    "walk": (("osrm", "https://routing.openstreetmap.de/routed-foot/route/v1/driving/"),),
}
MODES = tuple(ROUTERS)
TERMINAL = "aeroway:terminal"  # OpenStreetMap's tag for the building of an airport where passengers go in
TERMINAL_KM = 6.0  # a terminal this close to the middle of an airfield is that airport's
# Transitous knows the way without a timetable too, and it takes no boat for one that has none.
# (By car it is not asked: it takes too little time for city streets, and half a minute to find
# out that there is no way.)
DIRECT = {"bike": "BIKE", "walk": "WALK"}  # mode -> its word for it
DIRECT_URL = f"{PLAN_URL}?transitModes="  # (no kind of vehicle at all: it needn't look at timetables)
DIRECT_SECONDS = 6 * 60 * 60  # the longest such way that is asked for (it looks for none longer than that)
DIRECT_TIMEOUT = 12.0
PLACES_TTL = 30 * 60.0
ROUTE_TTL = 30 * 60.0
WIDE_KM = 50.0  # how far around the point places are looked for
FAR_KM = 150.0  # how far Photon looks once more when there is nothing of a kind within WIDE_KM
NAME_KM = 6.0  # half the side of the first box a name is looked for in
NOMINATIM_DEGREES = 0.1  # how far around a point OpenStreetMap's own search looks (its own rule)
ROWS = 50  # places asked of a service at once (the most either gives)
PHOTON_NAMES = 40  # names asked of Photon at once
ENOUGH = 3  # fewer places found than this: look further away
SAME_SPOT_KM = 0.06  # two entries of one name this close together are one place
MAX_SPOTS = 12
MAX_WHAT_CHARS = 80
MAX_STEPS = 16  # turns of a route that are told
MAX_LINES = 20  # lines of a long route: the turns that are told and the lines that stand for the others
EDGE_STEPS = 3  # of a long route: this many turns at its start and at its end are always told
SHORT_PATHS_M = 40.0  # turns without a street name that together are shorter than this are a crossing
CROSSINGS = ("ferry", "train")  # OSRM's ``mode`` of a step that is not driven
WORLD_M, LONGEST_S = 4.1e7, 1e7  # no way is longer than the one around the earth, or takes four months
# A way that takes no ferry is told instead of the one that does when it takes this much longer at
# the most (a boat has to be waited for and paid, and the router knows neither) ...
LONGER_SECONDS = 20 * 60.0
# ... and on foot or by bike, which is what was asked for, up to this much and this many times as long.
FAR_LONGER_SECONDS, TIMES_LONGER = 60 * 60.0, 2.5
# The router moves each end to the nearest road it can use, however far away that is: asked for the
# way from Dallas to Paris it begins on the coast of Portugal, and says nothing about it but the
# distance. An end that was moved further than this is not one the way leads to ...
OFF_ROAD_M = 50_000.0
# ... nor is one of a short way when most of the way there is missing (the two ends together were
# moved further than this, and further than half the distance between the places).
MOVED_M = 2_000.0
# Reading the turns off the lines of a direct way (metres and degrees)
STREET_M = 25.0  # a street that is followed for less than this is only crossed
REACH_M = 30.0  # the direction in which a street is taken or left is that of this much of it
CORNER_M = 8.0  # the same for the corners of a path
SLIGHT, SHARP, CORNER = 60.0, 135.0, 45.0
STRAIGHT = 30.0


@dataclass(frozen=True)
class _Kind:
    name: str  # as the person reads it: "gas station"
    tags: tuple[str, ...]  # OpenStreetMap's tags for it: ("amenity:fuel",)


# What people ask for -> the kind of place on the map.
_KINDS: dict[str, _Kind] = {}
for _words, _name, _tags in (
    ("coffee|coffee shop|cafe|coffeehouse|coffee house|espresso", "cafe", "amenity:cafe"),
    ("restaurant|dinner|dining|sit down restaurant", "restaurant", "amenity:restaurant"),
    ("food|eat|place to eat|somewhere to eat|eatery|lunch|meal|bite", "place to eat",
     "amenity:restaurant|amenity:fast_food"),
    ("fast food|takeout|take out|takeaway|drive through|drive thru", "fast food", "amenity:fast_food"),
    ("bar|cocktail bar|drinks|tavern", "bar", "amenity:bar|amenity:pub"),
    ("pub|brewery|taproom|brewpub", "pub", "amenity:pub|amenity:bar"),
    ("nightclub|night club", "nightclub", "amenity:nightclub"),
    ("ice cream|gelato|frozen yogurt", "ice cream shop", "amenity:ice_cream"),
    ("gas|gas station|petrol|petrol station|fuel|filling station|gasoline", "gas station", "amenity:fuel"),
    ("ev charger|ev charging|charging station|charger|car charger|electric car charging|ev charging station",
     "charging station", "amenity:charging_station"),
    ("grocery|grocery store|groceries|supermarket|food store", "supermarket", "shop:supermarket"),
    ("convenience store|corner store|corner shop|bodega", "convenience store", "shop:convenience"),
    ("pharmacy|drugstore|drug store|chemist", "pharmacy", "amenity:pharmacy"),
    ("hospital|emergency room|er|a e|emergency", "hospital", "amenity:hospital"),
    ("clinic|urgent care|walk in clinic", "clinic", "amenity:clinic"),
    ("doctor|doctors|physician|gp", "doctor's office", "amenity:doctors"),
    ("dentist|dental", "dentist", "amenity:dentist"),
    ("vet|veterinarian|veterinary|animal hospital", "veterinarian", "amenity:veterinary"),
    ("atm|cash machine|cashpoint", "ATM", "amenity:atm"),
    ("bank", "bank", "amenity:bank"),
    ("hotel|hotels|place to stay|lodging", "hotel", "tourism:hotel"),
    ("motel", "motel", "tourism:motel"),
    ("hostel", "hostel", "tourism:hostel"),
    ("parking|parking lot|car park|parking garage", "parking", "amenity:parking"),
    ("park|parks|green space", "park", "leisure:park"),
    ("playground", "playground", "leisure:playground"),
    ("dog park", "dog park", "leisure:dog_park"),
    ("gym|fitness|fitness center|fitness centre|health club", "gym", "leisure:fitness_centre"),
    ("library", "library", "amenity:library"),
    ("post office|mail", "post office", "amenity:post_office"),
    ("police|police station", "police station", "amenity:police"),
    ("fire station", "fire station", "amenity:fire_station"),
    ("cinema|movie theater|movie theatre|movies", "cinema", "amenity:cinema"),
    ("theatre|theater|playhouse", "theater", "amenity:theatre"),
    ("museum|museums|gallery", "museum", "tourism:museum"),
    ("attraction|attractions|things to do|sights|sightseeing|tourist attraction|landmark|landmarks", "attraction",
     "tourism:attraction"),
    ("zoo", "zoo", "tourism:zoo"),
    ("aquarium", "aquarium", "tourism:aquarium"),
    ("viewpoint|lookout|scenic view", "viewpoint", "tourism:viewpoint"),
    ("campground|campsite|camp site|camping", "campground", "tourism:camp_site"),
    ("beach|beaches", "beach", "natural:beach"),
    ("bakery|bakeries", "bakery", "shop:bakery"),
    ("butcher", "butcher", "shop:butcher"),
    ("hardware store|hardware|home improvement|diy store", "hardware store", "shop:hardware"),
    ("bookstore|book store|bookshop|books", "bookstore", "shop:books"),
    ("mall|shopping mall|shopping center|shopping centre", "mall", "shop:mall"),
    ("department store", "department store", "shop:department_store"),
    ("clothing store|clothes shop|clothes|clothing", "clothing store", "shop:clothes"),
    ("shoe store|shoe shop|shoes", "shoe store", "shop:shoes"),
    ("electronics store|electronics", "electronics store", "shop:electronics"),
    ("furniture store|furniture", "furniture store", "shop:furniture"),
    ("toy store|toy shop|toys", "toy store", "shop:toys"),
    ("thrift store|thrift shop|second hand|charity shop", "thrift store", "shop:second_hand|shop:charity"),
    ("bike shop|bicycle shop|bike store", "bike shop", "shop:bicycle"),
    ("phone store|phone shop|cell phone store|mobile phone shop", "phone store", "shop:mobile_phone"),
    ("optician|optometrist|eye doctor|glasses", "optician", "shop:optician"),
    ("laundromat|laundry|launderette", "laundromat", "shop:laundry"),
    ("dry cleaner|dry cleaners|dry cleaning", "dry cleaner", "shop:dry_cleaning"),
    ("car wash", "car wash", "amenity:car_wash"),
    ("mechanic|car repair|auto repair|garage|auto shop", "car repair shop", "shop:car_repair"),
    ("car rental|rental car|rent a car", "car rental", "amenity:car_rental"),
    ("hairdresser|barber|barbershop|hair salon|salon|haircut", "hairdresser", "shop:hairdresser"),
    ("nail salon|beauty salon|nails|manicure", "beauty salon", "shop:beauty"),
    ("train station|railway station|rail station|station|subway station|metro station", "train station",
     "railway:station"),
    ("bus station|bus terminal", "bus station", "amenity:bus_station"),
    ("bus stop", "bus stop", "highway:bus_stop"),
    ("ferry terminal|ferry", "ferry terminal", "amenity:ferry_terminal"),
    ("taxi stand|taxi|cab", "taxi stand", "amenity:taxi"),
    ("airport", "airport", "aeroway:aerodrome"),
    ("toilet|toilets|restroom|restrooms|bathroom|public toilet|washroom", "toilets", "amenity:toilets"),
    ("drinking water|water fountain|drinking fountain", "drinking water", "amenity:drinking_water"),
    ("school", "school", "amenity:school"),
    ("university|college", "university", "amenity:university"),
    ("kindergarten|daycare|day care|preschool|childcare", "kindergarten", "amenity:kindergarten"),
    ("place of worship", "place of worship", "amenity:place_of_worship"),
    ("courthouse", "courthouse", "amenity:courthouse"),
    ("town hall|city hall", "town hall", "amenity:townhall"),
    ("community center|community centre", "community center", "amenity:community_centre"),
    ("market|farmers market", "market", "amenity:marketplace"),
    ("liquor store|wine shop|off licence|bottle shop", "liquor store", "shop:alcohol"),
    ("pet store|pet shop|pet supplies", "pet store", "shop:pet"),
    ("florist|flowers|flower shop", "florist", "shop:florist"),
    ("swimming pool|pool", "swimming pool", "leisure:swimming_pool"),
    ("stadium", "stadium", "leisure:stadium"),
    ("golf course|golf", "golf course", "leisure:golf_course"),
    ("bowling alley|bowling", "bowling alley", "leisure:bowling_alley"),
):
    for _word in _words.split("|"):
        _KINDS[_word] = _Kind(_name, tuple(_tags.split("|")))


@dataclass(frozen=True)
class _Dish:
    """Something a place serves or is, which the map tells by a tag and not by the kind."""

    names: tuple[str, ...]  # the words people ask by; a place's name may hold them too
    serves: frozenset[str]  # what OpenStreetMap's tags call it (see ``Spot.serves``)
    tags: tuple[str, ...]  # the kinds of place it is found at
    kind: str  # what those are called: "place to eat"


_EATERIES = ("amenity:restaurant", "amenity:fast_food")
# Kinds where a dish is eaten: asked for with a dish ("sushi bar"), the dish decides where to look.
_EATING = frozenset({"amenity:restaurant", "amenity:fast_food", "amenity:bar", "amenity:pub"})
_WORSHIP = ("amenity:place_of_worship",)
# What people ask for to eat -> what the map's cuisine tag calls it ("diet x": its diet tags).
_DISHES: dict[str, _Dish] = {}
for _words, _values, _tags in (
    ("pizza|pizzeria|deep dish pizza|deep dish", "pizza", ""),
    ("sushi", "sushi", ""),
    ("ramen", "ramen", ""),
    ("noodle|noodles", "noodle|noodles|ramen|udon|soba|pho", ""),
    ("pho", "pho|vietnamese", ""),
    ("taco|taqueria", "tacos|taco|mexican|tex mex", ""),
    ("burrito", "burrito|mexican|tex mex", ""),
    ("mexican|mexican food", "mexican|tex mex|tacos|burrito", ""),
    ("tex mex", "tex mex|mexican", ""),
    ("burger|hamburger|cheeseburger", "burger", ""),
    ("hot dog", "hot dog", ""),
    ("sandwich|sub|hoagie|deli", "sandwich|deli", "amenity:fast_food|amenity:restaurant"),
    ("bagel", "bagel", "amenity:fast_food|amenity:cafe"),
    ("donut|doughnut", "donut|doughnut", "amenity:fast_food|amenity:cafe"),
    ("bubble tea|boba|boba tea|milk tea", "bubble tea", "amenity:cafe|amenity:fast_food"),
    ("tea|tea house|teahouse|tea room", "tea|teahouse|bubble tea", "amenity:cafe"),
    ("juice|juice bar|smoothie", "juice|smoothie", "amenity:cafe|amenity:fast_food"),
    ("chicken|fried chicken|wings|chicken wings|hot chicken", "chicken|wings|fried chicken", ""),
    ("bbq|barbecue|barbeque", "barbecue|bbq", ""),
    ("steak|steakhouse|steak house", "steak house|steak", ""),
    ("seafood|fish", "seafood|fish", ""),
    ("fish and chips", "fish and chips", ""),
    ("chinese|chinese food", "chinese|cantonese|sichuan|dim sum", ""),
    ("dim sum", "dim sum|cantonese", ""),
    ("dumpling", "dumpling|dumplings|dim sum", ""),
    ("japanese|japanese food", "japanese|sushi|ramen|udon|soba", ""),
    ("korean|korean bbq|korean food", "korean", ""),
    ("thai|thai food", "thai", ""),
    ("vietnamese|banh mi|vietnamese food", "vietnamese|pho|banh mi", ""),
    ("indian|curry|indian food", "indian|curry", ""),
    ("italian|pasta|italian food", "italian|pasta", ""),
    ("french|french food", "french", ""),
    ("greek|gyro|greek food", "greek|gyros|gyro", ""),
    ("spanish|tapas", "spanish|tapas", ""),
    ("mediterranean", "mediterranean|greek|lebanese|turkish|middle eastern", ""),
    ("middle eastern", "middle eastern|lebanese|arab|persian|turkish|falafel|shawarma|kebab", ""),
    ("kebab|kebap|doner|shawarma", "kebab|doner|shawarma", ""),
    ("falafel", "falafel", ""),
    ("american|diner", "american|diner", ""),
    ("cajun|creole", "cajun|creole", ""),
    ("asian|asian food", "asian|pan asian|chinese|japanese|thai|vietnamese|korean", ""),
    ("breakfast|brunch", "breakfast|brunch|pancake|diner", "amenity:restaurant|amenity:cafe"),
    ("pancake|waffle", "pancake|waffle|breakfast|crepe", "amenity:restaurant|amenity:cafe"),
    ("salad", "salad", ""),
    ("poke", "poke|hawaiian", ""),
    ("vegan|vegan food", "vegan|diet vegan", ""),
    ("vegetarian|vegetarian food", "vegetarian|vegan|diet vegetarian|diet vegan", ""),
    ("halal|halal food", "diet halal", ""),
    ("kosher|kosher food", "diet kosher|kosher", ""),
    ("gluten free", "diet gluten free", ""),
):
    _dish = _Dish(tuple(_words.split("|")), frozenset(_values.split("|")),
                  tuple(_tags.split("|")) if _tags else _EATERIES, "place to eat")
    for _word in _dish.names:
        _DISHES[_word] = _dish
for _words, _values in (("church", "religion christian"), ("mosque|masjid", "religion muslim"),
                        ("synagogue", "religion jewish"),
                        ("temple", "religion buddhist|religion hindu|religion sikh|religion jain|religion shinto"),
                        ("gurdwara", "religion sikh")):
    _dish = _Dish(tuple(_words.split("|")), frozenset(_values.split("|")), _WORSHIP, "place of worship")
    for _word in _dish.names:
        _DISHES[_word] = _dish

# What a cafe serves when it is not a coffee place ("coffee" leaves those out when there are others).
_NOT_COFFEE = frozenset({"bubble tea", "tea", "teahouse", "juice", "smoothie", "ice cream", "frozen yogurt",
                         "dessert"})
_COFFEE_NAME = re.compile(r"\b(?:coffee|coffeehouse|espresso|roasters?|roastery|kaffee|caffe)\b")
_NOT_COFFEE_NAME = re.compile(r"\b(?:tea|teas|teahouse|boba|bubble|juice|smoothies?|gelato|yogurt|dessert)\b")

# Words that say nothing about what is looked for.
_FILLER = re.compile(r"\b(?:the|a|an|some|any|good|best|great|nice|top|cheap|nearest|closest|nearby|near|around|"
                     r"me|here|my|location|open|now|currently|right|local|places?|spots?|shops?|stores?|"
                     r"within|walking|distance|close|by|to|in|area|town|city|for|find|looking)\b")
# Words for a kind that are too common inside names to be read as the kind ("Whole Foods").
_VAGUE = frozenset({"food", "eat", "drink", "station", "book", "film", "mail", "pool", "park", "bank", "bar",
                    "garage", "college", "school", "hardware", "fitness", "dining", "lunch", "dinner",
                    "flower", "laundry", "salon", "fuel", "ga", "market", "golf", "shoe", "toy", "clothe",
                    "clothing", "furniture", "electronic", "glasse", "ferry", "cab", "taxi", "nail", "meal", "bite",
                    "bowling", "beache", "beach", "movie", "sight"})
# Those of them that are a kind's own noun: at the end of a phrase nothing is named by ("rooftop bar"),
# the kind itself is what was meant.
_KIND_NOUNS = frozenset({"station", "pool", "park", "bank", "bar", "garage", "college", "school", "salon", "market",
                         "beach", "beache"})
# Words that narrow a kind down in a way no name or tag tells ("kid friendly restaurant").
_QUALIFIERS = frozenset({"24", "24h", "24hr", "hour", "hours", "hr", "late", "night", "all", "day", "overnight",
                         "cheap", "free", "public", "big", "small", "new", "kid", "kids", "friendly", "family", "dog",
                         "outdoor", "indoor", "drive", "thru", "through", "emergency", "urgent", "fast", "quick",
                         "quiet", "fancy", "authentic", "fresh", "delivery", "gourmet", "homemade", "traditional",
                         "real", "delicious", "tasty", "famous", "popular", "healthy", "spicy", "romantic", "casual",
                         "upscale", "affordable", "inexpensive", "rated", "highly"})
# Kinds of map objects that are never a place somebody goes to (when a name is searched for).
_NOT_SPOTS = frozenset({"highway", "boundary", "place", "landuse", "waterway", "natural"})


def _plurals(words: str) -> tuple[str, ...]:
    """The words and what they would be in the singular ("pharmacies", "coffee shops", "tacos")."""
    return (words, words[:-1] if words.endswith("s") else "", words[:-3] + "y" if words.endswith("ies") else "",
            words[:-2] if words.endswith("es") else "")


def _kind(words: str) -> _Kind | None:
    """The kind these words name exactly, also in the plural."""
    return next((_KINDS[form] for form in _plurals(words) if form and form in _KINDS), None)


def _dish(words: str) -> _Dish | None:
    """The dish (or diet, or faith) these words name exactly, also in the plural."""
    return next((_DISHES[form] for form in _plurals(words) if form and form in _DISHES), None)


@dataclass(frozen=True)
class Plan:
    """What a search nearby is to look for (see ``plan_of``)."""

    words: str  # what is looked for, in a word or two: "cafe", "sushi", "Trader Joe's"
    kind: str = ""  # the kind's name as a person reads it ("" = a place by its name)
    tags: tuple[str, ...] = ()  # the kind's OpenStreetMap tags: ("amenity:restaurant", "amenity:fast_food")
    wish: str = ""  # the words that narrow the kind down: "sushi", "shell" ("" = every place of the kind)
    serves: frozenset[str] = frozenset()  # what a place's tags must say to fulfil the wish
    names: tuple[str, ...] = ()  # words in a place's name or brand that fulfil the wish as well
    phrase: str = ""  # the words to look for among names, as they were written ("" = no search by name)
    always: bool = False  # one that is open day and night was asked for
    avoid: frozenset[str] = frozenset()  # places that serve only this are left out when there are others
    fallback: str = ""  # a name that ends in a kind's word ("rooftop bar"): the kind ``tags`` are of, to
    #                     show when nothing has the name


def _raw(what: str) -> str:
    """What was asked for as it was written, without the words that say nothing ("the nearest
    Trader Joe's near me" -> "Trader Joe's")."""
    what = what.replace("[", " ").replace("]", " ")  # (brackets mean a kind to OpenStreetMap's search)
    kept = [word for word in what.split() if not _FILLER.fullmatch(_norm(word))]
    return " ".join(kept).strip(" ?!.,;:") or " ".join(what.split())


def _dish_plan(wish: str, dish: _Dish, kind: _Kind | None) -> Plan:
    if kind is None or set(kind.tags) <= _EATING:  # "sushi", "sushi restaurant", "sushi bar"
        tags = dish.tags
        name = kind.name if kind is not None and kind.tags[0] in dish.tags else dish.kind
    elif kind.tags == ("amenity:cafe",):  # "vegan cafe": cafes first, then where the dish is found
        tags, name = (kind.tags[0], *(tag for tag in dish.tags if tag != kind.tags[0]))[:2], kind.name
    else:  # "vegan bakery", "halal butcher": the kind that was asked for
        tags, name = kind.tags, kind.name
    if wish.endswith(" food") and wish[:-5] in dish.names:  # ("thai food": names say "Thai")
        wish = wish[:-5]
    names = dish.names if wish in dish.names else (*dish.names, wish)
    return Plan(words=wish, kind=name, tags=tags, wish=wish, serves=dish.serves, names=names)


def _name_query(plan: Plan) -> str:
    """The words to look for among names for a wish: the wish, or for a longer way of saying a
    dish its plain word ("deep dish pizza": "pizza")."""
    longer = " " in plan.wish and plan.wish in plan.names[1:]
    return plan.names[0] if longer else plan.wish


def _all_day(words: list[str]) -> bool:
    """"24 hour", "24/7", "all night"."""
    return bool({"24", "24h", "24hr", "overnight"} & set(words)) or {"all", "night"} <= set(words)


def plan_of(what: str) -> Plan | None:
    """How to look for what the model asked for (None: there is nothing to look for).

    * "best coffee shops near me" is the kind "cafe".
    * "pizza", "sushi restaurant", "thai food" or "vegan cafe" is a dish (or a diet) at the kinds
      of place that serve it.
    * "Shell gas station" or "Hard Rock Cafe" has a kind's words inside a longer phrase: the
      rest ("shell", "hard rock") is looked for among places of that kind, and the whole phrase
      among names as well.
    * "24 hour pharmacy" or "kid friendly restaurants" is a kind with words no map can search
      by: the kind (the first one among those that say they are open day and night).
    * "Starbucks", "Whole Foods" or "Burger King" is a name. So is "rooftop bar", which ends in a
      word that is a kind but is common in names too: when nothing has the name, the kind is
      shown."""
    words = _norm(what)
    trimmed = " ".join(_FILLER.sub(" ", words).split())
    for phrase in (words, trimmed):
        known = _kind(phrase) if phrase else None
        if known is not None:
            coffee = bool(_COFFEE_NAME.search(phrase))
            return Plan(words=known.name, kind=known.name, tags=known.tags,
                        avoid=_NOT_COFFEE if coffee else frozenset())
    phrase = trimmed or words
    if not phrase:
        return None
    dish = _dish(phrase)
    if dish is not None:
        return _dish_plan(phrase, dish, None)
    parts = phrase.split()
    maybe: _Kind | None = None
    for size in range(min(3, len(parts) - 1), 0, -1):  # a kind inside a longer phrase, the longest first
        for start in (len(parts) - size, 0):  # (at its end, or at its beginning)
            inside = " ".join(parts[start:start + size])
            rest = parts[:start] + parts[start + size:]
            core = " ".join(word for word in rest if not word.isdigit() and word not in _QUALIFIERS)
            for wish in (" ".join(rest), core):  # ("gluten free bakery": the rest as it stands comes first)
                dish = _dish(wish) if wish else None
                if dish is not None:
                    break
            known = _kind(inside)
            if known is not None:
                if core and dish is None and inside.rstrip("s") in _VAGUE:  # ("Whole Foods", "Central Park")
                    if maybe is None and start and inside.rstrip("s") in _KIND_NOUNS:
                        maybe = known
                    continue
                if not core:
                    return Plan(words=known.name, kind=known.name, tags=known.tags, always=_all_day(rest))
                if dish is not None:
                    return _dish_plan(wish, dish, known)
                return Plan(words=core, kind=known.name, tags=known.tags, wish=core, serves=frozenset({core}),
                            names=(core,), phrase=_raw(what))
            dish = _dish(inside)
            if dish is not None and not core:  # ("late night pizza"; "Burger King" stays a name)
                return _dish_plan(inside, dish, None)
    name = _raw(what)
    return Plan(words=_norm(name) or phrase, phrase=name, tags=maybe.tags if maybe is not None else (),
                fallback=maybe.name if maybe is not None else "")


# Names that stand on many doors: somebody on the way to "Costco" means the nearest one. (Where the
# map has none around, the name is looked up like any other: Target is a hamlet in Kentucky too. The
# ones that are better known as something else are left out: "Subway", "Gap", "Burlington".)
_CHAINS = frozenset("".join(_name.split()) for _name in """
costco|walmart|target|sams club|home depot|lowes|best buy|ikea|kroger|safeway|albertsons|publix|whole foods|
whole foods market|trader joes|aldi|lidl|wegmans|h e b|meijer|food lion|giant eagle|stop and shop|shoprite|winn dixie|
harris teeter|sprouts|sprouts farmers market|jewel osco|marianos|ralphs|vons|fred meyer|qfc|winco|winco foods|
grocery outlet|hy vee|piggly wiggly|smart and final|bjs|bjs wholesale|cvs|walgreens|rite aid|duane reade|dollar general|
dollar tree|family dollar|five below|big lots|marshalls|tj maxx|t j maxx|ross dress for less|kohls|macys|nordstrom|
nordstrom rack|jcpenney|dillards|bloomingdales|old navy|banana republic|uniqlo|h and m|h m|zara|foot locker|apple store|
barnes and noble|barnes noble|gamestop|petco|petsmart|michaels|hobby lobby|staples|office depot|fedex|fedex office|ups|
ups store|usps|autozone|o reilly auto parts|advance auto parts|napa auto parts|jiffy lube|pep boys|discount tire|
tractor supply|ace hardware|harbor freight|menards|rei|dicks sporting goods|bass pro shops|cabelas|sephora|ulta|
ulta beauty|bath and body works|lululemon|shell|chevron|exxon|mobil|bp|arco|texaco|sunoco|speedway|7 eleven|seven eleven|
circle k|wawa|sheetz|quiktrip|racetrac|caseys|loves|buc ees|conoco|phillips 66|valero|citgo|petro canada|
tesla supercharger|supercharger|electrify america|evgo|chargepoint|starbucks|dunkin|dunkin donuts|mcdonalds|burger king|
wendys|taco bell|kfc|popeyes|chick fil a|chipotle|panera|panera bread|five guys|in n out|in n out burger|shake shack|
arbys|jack in the box|carls jr|hardees|dairy queen|culvers|white castle|whataburger|raising canes|wingstop|panda express|
dominos|dominos pizza|pizza hut|papa johns|little caesars|jimmy johns|jersey mikes|qdoba|el pollo loco|del taco|
olive garden|red lobster|outback steakhouse|texas roadhouse|longhorn steakhouse|applebees|chilis|tgi fridays|
buffalo wild wings|cracker barrel|ihop|dennys|waffle house|cheesecake factory|pf changs|benihana|peets|peets coffee|
tim hortons|dutch bros|caribou coffee|krispy kreme|baskin robbins|cold stone|cold stone creamery|jamba juice|sweetgreen|
nandos|pret|pret a manger|costa coffee|greggs|wagamama|wetherspoons|chase|chase bank|bank of america|wells fargo|
citibank|us bank|pnc|pnc bank|td bank|capital one|truist|fifth third bank|hsbc|barclays|lloyds bank|natwest|santander|
hilton garden inn|hampton inn|holiday inn|holiday inn express|marriott|courtyard by marriott|fairfield inn|
residence inn|best western|comfort inn|days inn|motel 6|super 8|hyatt|hyatt place|sheraton|doubletree|embassy suites|
ibis|novotel|premier inn|travelodge|planet fitness|la fitness|anytime fitness|golds gym|24 hour fitness|orangetheory|
ymca|hertz|avis|sixt|u haul|public storage|amc|amc theatres|cinemark|great clips|supercuts|dmv|
tesco|sainsburys|asda|morrisons|waitrose|marks and spencer|m and s|m s|superdrug|primark|b and q|b q|halfords|currys|
john lewis|wh smith|waterstones|canadian tire|loblaws|sobeys|shoppers drug mart|real canadian superstore|lcbo|
carrefour|auchan|leclerc|e leclerc|intermarche|monoprix|franprix|fnac|decathlon|leroy merlin|castorama|rewe|edeka|
kaufland|netto|rossmann|media markt|mediamarkt|hornbach|albert heijn|hema|kruidvat|mercadona|el corte ingles|esselunga|
migros|biedronka|zabka|rema 1000|familymart|family mart|don quijote|muji|daiso|woolworths|coles|bunnings|kmart|
officeworks|dan murphys|jb hi fi|hungry jacks|pak n save
""".replace("\n", "").split("|"))
_BRANCH = re.compile(r"\s+(?:stores?|shops?|supercenter|superstore|supermarket|warehouse|wholesale|branch|location|"
                     r"restaurant|hotel)$", re.IGNORECASE)
_ARTICLE = re.compile(r"(?:the|an?|any|some)\s+", re.IGNORECASE)
_NEAREST = re.compile(r"(?:nearest|closest|nearby)\s+", re.IGNORECASE)
_CLOSE_BY = re.compile(r"[\s,]+(?:near\s?by|close\s?by|(?:(?:near(?:est)?|clos(?:e|est)|around)\s+(?:to\s+)?|to\s+)"
                       r"(?:me|us|here|where\s+i\s+am|my\s+(?:location|place|position|area|house|home)))$", re.IGNORECASE)
_NEAR = re.compile(r"\s*,\s*|\s+(?:near|around|by|in|at|(?:clos(?:e|est)|nearest|next)\s+to)\s+", re.IGNORECASE)
_TO = re.compile(r"\s+to\s+", re.IGNORECASE)


def one_of(words: str) -> tuple[str, str] | None:
    """(what is looked for, near what) when these words ask for one of many, and not for a place by
    a name of its own: "the nearest gas station" is ("gas station", ""), "an ATM near Union
    Station" ("ATM", "Union Station"), "Costco, Naperville" ("Costco", "Naperville"). None for
    a name: "Union Station", "Temple", "the Field Museum"."""
    text = " ".join(words.split()).strip(" .,;:!?")
    if _squeezed(text) in _CHAINS:  # ("Courtyard by Marriott")
        return text, ""
    what = _CLOSE_BY.sub("", text)
    close = what != text
    bare = what
    article = _ARTICLE.match(what)
    what = what[article.end():] if article is not None else what
    nearest = _NEAREST.match(what)
    what = what[nearest.end():] if nearest is not None else what
    cut = _NEAR.search(what) or (_TO.search(what) if nearest is not None else None)
    near = what[cut.end():].strip() if cut is not None else ""
    what = what[:cut.start()].strip() if cut is not None else what
    if plan_of(what) is None or (cut is not None and not near):
        return None
    if close or nearest is not None or _is_chain(what) or _is_kind(what, article=what != bare and article is not None):
        return what, near
    return None


def _squeezed(name: str) -> str:
    """A name without anything between its letters: "wendys" for "Wendy's" and "Wendys"."""
    return "".join(_norm(name).split())


def _is_chain(name: str) -> bool:
    """Is this a name that stands on many doors ("Costco", "Walmart Supercenter", "Shell gas station")?"""
    if _squeezed(name) in _CHAINS or _squeezed(_BRANCH.sub("", name)) in _CHAINS:
        return True
    plan = plan_of(name)
    return plan is not None and bool(plan.kind) and _squeezed(plan.wish) in _CHAINS


def _is_kind(what: str, *, article: bool) -> bool:
    """Do these words mean any place of a kind ("gas station", "a bar"), and not one that is called
    so (Bar in Montenegro, Temple in Texas, Park City)?"""
    plan = plan_of(what)
    if plan is None or not plan.kind or plan.phrase:
        return False
    words = _norm(what).split()
    while _kind(" ".join(words)) is None and len(words) > 1 and (words[0] in _QUALIFIERS or words[0].isdigit()):
        words.pop(0)  # ("24 hour pharmacy")
    if _kind(" ".join(words)) is not None:
        return article or len(words) > 1 or words[0].rstrip("s") not in _VAGUE
    # ("My gym" is one that nobody here knows.)
    return (article or len(words) > 1) and not {"city", "town", "area", "my", "our"} & set(words)


# ---------------------------------------------------------------------------
# What comes back
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Spot:
    """One place on the map (outside text: not yet safe for a prompt)."""

    name: str
    kind: str  # "cafe", "fast food": OpenStreetMap's word for what it is
    lat: float
    lon: float
    distance_km: float
    heading: float  # which way it lies from the centre, in degrees from north
    address: str = ""  # "325 North Morgan Street"
    town: str = ""
    hours: str = ""  # opening hours as OpenStreetMap writes them: "Mo-Fr 07:00-19:00; Sa 08:00-18:00"
    phone: str = ""
    website: str = ""
    cuisine: str = ""
    osm: str = ""  # "node/123": its page is https://www.openstreetmap.org/node/123
    diet: str = ""  # the diets it says it caters for: "vegan, vegetarian"
    tag: str = ""  # OpenStreetMap's own tag for what it is: "amenity:fast_food"
    brand: str = ""  # its brand or who runs it, when the map says
    serves: frozenset[str] = frozenset()  # what its tags say: cuisines, "diet vegan", "religion christian"


@dataclass
class Nearby:
    """What a search around a point found."""

    spots: list[Spot]  # the nearest first; empty: the services answered and know nothing like it there
    radius_km: float  # how far around the point was looked
    words: str = ""  # what was looked for
    kind: str = ""  # the kind they are ("" = found by the words in their names)
    loose: bool = False  # the words that were asked for found nothing; these are all of the kind
    picked: str = ""  # "wish": picked by a word among the places of the kind; "always": by being open
    #                   day and night. Either way there can be more.
    more: bool = False  # there are more than these (the nearest were kept)
    exact: int = 0  # found by a name: this many at the front are called just that; the ones that only
    #                 have the words in their name follow them (each group the nearest first)
    sample: bool = False  # not known to be the nearest: some of what there is within the radius
    far: bool = False  # there is none within WIDE_KM: these are the nearest ones further out


@dataclass(frozen=True)
class Step:
    """One line of the way. Most are turns; three other kinds stand for more than a turn."""

    text: str  # "Turn left onto North Clark Street"; the name of a ferry line; "" for "paths" and "gap"
    metres: float
    # "": a turn. "ferry", "train": a crossing on a ferry or a car train. "paths": a stretch along
    # ways the map has no name for (on foot and by bike). "gap": turns of a long route that are
    # not told.
    kind: str = ""
    turns: int = 0  # how many turns a "paths" or "gap" line stands for
    seconds: float = 0.0  # how long a crossing takes


@dataclass
class Route:
    mode: str  # "drive" | "bike" | "walk"
    metres: float
    seconds: float
    via: str = ""  # the main roads
    steps: list[Step] = field(default_factory=list)
    more_steps: int = 0  # turns that are not told (the "gap" lines together)
    service: str = ""
    crossing_metres: float = 0.0  # of the way: on ferries and car trains
    crossing_seconds: float = 0.0
    unnamed_metres: float = 0.0  # of the way: along ways without a name (the "paths" lines together)
    start_off: float = 0.0  # how far (metres) from the start the way begins: at the nearest road there
    end_off: float = 0.0  # and how far from the destination it ends
    # From ``Maps.on_land``: the way without a ferry when this one takes one, or the way with a
    # ferry when this one takes none. None: there is no other, or it was not looked for.
    other: Route | None = None

    @property
    def crossings(self) -> list[Step]:
        """The ferries and car trains of the way, in order."""
        return [step for step in self.steps if step.kind in CROSSINGS]


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------


def _reach_km(lat: float) -> float:
    """How far OpenStreetMap's own search looks around a point, on its short side (east-west)."""
    return NOMINATIM_DEGREES * 111.2 * max(0.2, math.cos(math.radians(lat)))


def _bbox(lat: float, lon: float, km: float) -> str:
    """A box of ``km`` kilometres around a point as Photon's ``bbox`` (left,bottom,right,top)."""
    left, top, right, bottom = _box(lat, lon, km).split(",")
    return f"{left},{bottom},{right},{top}"


def _bracket(tag: str) -> str:
    """"amenity:cafe" as OpenStreetMap's search takes a kind inside a query: "[amenity=cafe]"."""
    return "[" + tag.replace(":", "=", 1) + "]"


class Maps:
    """Places nearby and routes (see the module's text)."""

    def __init__(self, fetcher: Fetcher) -> None:
        self._net = fetcher

    async def nearby(self, what: str, centre: Place, *, limit: int = 8) -> Nearby:
        """What is around the point. Raises ``LiveError`` when no service answered ("notfound":
        there was nothing to search for)."""
        limit = max(1, min(int(limit), MAX_SPOTS))
        plan = plan_of(_one_line(what, MAX_WHAT_CHARS))
        if plan is None:
            raise LiveError("notfound")
        lat, lon = round(centre.lat, 3), round(centre.lon, 3)
        if not plan.kind:
            found = await self._by_name(plan, lat, lon)
        elif plan.wish or plan.always:
            found = await self._by_wish(plan, lat, lon)
        else:
            found = await self._by_kind(plan, lat, lon)
        found.more = len(found.spots) > limit
        found.spots = found.spots[:limit]
        return found

    @staticmethod
    async def _all(*calls: Awaitable[list[Spot]]) -> list[list[Spot] | LiveError]:
        """What every call ended with, in their order: its spots, or the error of its service."""
        out: list[list[Spot] | LiveError] = []
        for found in await asyncio.gather(*calls, return_exceptions=True):
            if isinstance(found, BaseException) and not isinstance(found, LiveError):
                raise found
            out.append(found)
        return out

    def _near(self, tag: str, lat: float, lon: float, kind: str) -> Awaitable[list[Spot]]:
        """OpenStreetMap's own search for the places of a kind nearest to the point."""
        return self._nominatim(f"{_bracket(tag)} {lat:.3f},{lon:.3f}", lat, lon, kind=kind)

    async def _by_kind(self, plan: Plan, lat: float, lon: float) -> Nearby:
        """Every place of a kind, the nearest first."""
        count = len(plan.tags)
        answers = await self._all(*(self._near(tag, lat, lon, plan.kind) for tag in plan.tags),
                                  *(self._photon_around(tag, lat, lon, plan.kind) for tag in plan.tags))
        errors = [found for found in answers if isinstance(found, LiveError)]
        if len(errors) == len(answers):
            raise errors[0]
        spots = _together([found for found in answers if not isinstance(found, LiveError)])
        wide = not any(isinstance(found, LiveError) for found in answers[count:])  # Photon looked 50 km far
        radius, sample = (WIDE_KM if wide else _reach_km(lat)), False
        if not wide and not spots:
            # Only OpenStreetMap's own search answered and it has nothing close by. Asked for a
            # wide box it gives some of what is inside, in no order.
            boxed = await self._all(*(self._nominatim(_bracket(tag), lat, lon, kind=plan.kind, box_km=WIDE_KM)
                                      for tag in plan.tags))
            if not all(isinstance(found, LiveError) for found in boxed):
                spots = _together([found for found in boxed if not isinstance(found, LiveError)])
                radius, sample = WIDE_KM, bool(spots)
        far = False
        if wide and not spots:
            # Nothing of the kind within 50 km (from the middle of Yellowstone the nearest
            # pharmacy is 100 km away): Photon is asked once more, to look three times as far.
            further = await self._all(*(self._photon_around(tag, lat, lon, plan.kind, FAR_KM) for tag in plan.tags))
            answered = [found for found in further if not isinstance(found, LiveError)]
            if answered:
                spots = _together(answered)
                radius, far = FAR_KM, bool(spots)
        if plan.avoid:
            liked = [spot for spot in spots if not _only_serves(spot, plan.avoid)]
            if len(liked) >= ENOUGH:
                spots = liked
        return Nearby(spots, radius, words=plan.words, kind=plan.kind, sample=sample, far=far)

    async def _by_wish(self, plan: Plan, lat: float, lon: float) -> Nearby:
        """The places of a kind that a word picks out, the nearest first; when it picks none, the
        places of the kind, said to be loose."""
        count = len(plan.tags)
        calls = [self._near(tag, lat, lon, plan.kind) for tag in plan.tags]
        if plan.wish:
            calls.append(self._photon_named(_name_query(plan), lat, lon, NAME_KM))
        if plan.phrase:
            calls.append(self._nominatim(f"{plan.phrase} {lat:.3f},{lon:.3f}", lat, lon, pois=True))
            calls.append(self._photon_named(plan.phrase, lat, lon, NAME_KM))
        answers = await self._all(*calls)
        errors = [found for found in answers if isinstance(found, LiveError)]
        if len(errors) == len(answers):
            raise errors[0]
        of_kind = _together([found for found in answers[:count] if not isinstance(found, LiveError)])
        picked = [spot for spot in of_kind if _fulfils(plan, spot)]
        named = answers[count] if plan.wish and not isinstance(answers[count], LiveError) else []
        picked += [spot for spot in named if _fits_kind(plan, spot) and _says(plan, spot)]
        for found in answers[count + 1:]:  # the whole phrase among names: what the services matched
            picked += [] if isinstance(found, LiveError) else found
        radius = _reach_km(lat)
        if plan.wish and len(_together([picked])) < ENOUGH:
            (wider,) = await self._all(self._photon_named(_name_query(plan), lat, lon, WIDE_KM))
            if not isinstance(wider, LiveError):
                picked += [spot for spot in wider if _fits_kind(plan, spot) and _says(plan, spot)]
                radius = WIDE_KM
        if picked:
            return Nearby(_together([picked]), radius, words=plan.wish or plan.words, kind=plan.kind,
                          picked="wish" if plan.wish else "always")
        if of_kind:
            return Nearby(of_kind, _reach_km(lat), words=plan.words, kind=plan.kind, loose=True)
        try:  # nothing of the kind close by either: look as far as for a kind alone
            found = await self._by_kind(replace(plan, wish="", always=False, phrase=""), lat, lon)
        except LiveError:
            return Nearby([], radius, words=plan.words, kind=plan.kind, loose=True)
        found.loose = True
        return found

    async def _by_name(self, plan: Plan, lat: float, lon: float) -> Nearby:
        """The places of a name, the nearest first."""
        near, boxed = await self._all(
            self._nominatim(f"{plan.phrase} {lat:.3f},{lon:.3f}", lat, lon, pois=True),
            self._photon_named(plan.phrase, lat, lon, NAME_KM))
        if isinstance(near, LiveError) and isinstance(boxed, LiveError):
            raise near
        lists = [found for found in (near, boxed) if not isinstance(found, LiveError)]
        radius = max(_reach_km(lat), NAME_KM) if not isinstance(near, LiveError) else NAME_KM
        if len(_together(lists)) < ENOUGH and not isinstance(boxed, LiveError):
            (wider,) = await self._all(self._photon_named(plan.phrase, lat, lon, WIDE_KM))
            if not isinstance(wider, LiveError):
                lists.append(wider)
                radius = WIDE_KM
        spots = _together(lists)
        if not spots and plan.fallback:  # ("rooftop bar": nothing has the name, so the bars)
            try:
                found = await self._by_kind(replace(plan, kind=plan.fallback, phrase=""), lat, lon)
            except LiveError:
                return Nearby([], radius, words=plan.words)
            found.loose = True
            return found
        # Around Times Square a dozen hotels have "Central Park" in their names and stand nearer
        # than the park. What is called just that comes before what only has the words.
        wanted = _norm(plan.phrase)
        exact = [spot for spot in spots if _norm(spot.name) == wanted]
        if exact:
            spots = exact + [spot for spot in spots if _norm(spot.name) != wanted]
        return Nearby(spots, radius, words=plan.words, exact=len(exact))

    async def terminals(self, airport: Place) -> list[Spot]:
        """The passenger terminals of an airport, the one that is meant first: the one that was
        named with it (``Place.detail``), else the nearest to its point that is not only for
        flights abroad. One that the map has no name for is called ""; [] when the map has none
        or could not be asked. (The point of an airport is the middle of its airfield, and the
        nearest road to that can be one behind the runways.)"""
        answers = await self._all(self._near(TERMINAL, airport.lat, airport.lon, "terminal"),
                                  self._photon_around(TERMINAL, airport.lat, airport.lon, "terminal", TERMINAL_KM))
        named: dict[str, Spot] = {}
        nameless = []
        for spot in _together([found for found in answers if not isinstance(found, LiveError)]):
            if spot.distance_km > TERMINAL_KM:
                continue
            if spot.name in (_nameless("terminal"), spot.brand):
                nameless.append(replace(spot, name=""))
            elif _for_passengers(spot.name):  # (a building can be drawn in pieces of one name)
                named.setdefault(_norm(spot.name), spot)
        return sorted(named.values(), key=lambda spot: (not is_terminal(spot.name, airport.detail),
                                                        "international" in _norm(spot.name))) or nameless[:1]

    async def _nominatim(self, query: str, lat: float, lon: float, *, kind: str = "", box_km: float = 0.0,
                         pois: bool = False) -> list[Spot]:
        """OpenStreetMap's own search. A query that ends in a point is answered with what is
        nearest to it; ``kind``: the rows are of this kind (see ``nominatim_spot``); ``pois``:
        only places, no streets or towns."""
        params: dict[str, Any] = {"q": query, "format": "jsonv2", "addressdetails": 1, "extratags": 1,
                                  "limit": ROWS, "accept-language": "en"}
        if box_km:
            params.update(viewbox=_box(lat, lon, box_km), bounded=1)
        if pois:
            params["layer"] = "poi,railway,natural,manmade"
        obj = await self._net.get_json("nominatim", NOMINATIM_SEARCH, ttl=PLACES_TTL, params=params)
        out = []
        for row in obj if isinstance(obj, list) else ():
            spot = nominatim_spot(row, lat, lon, kind=kind)
            if spot is not None:
                out.append(spot)
        return out

    async def _photon_around(self, tag: str, lat: float, lon: float, kind: str, km: float = WIDE_KM) -> list[Spot]:
        """Photon's places of a kind within ``km`` of the point, which it gives in order of distance."""
        obj = await self._net.get_json("photon", PHOTON_REVERSE, ttl=PLACES_TTL, params={
            "lat": lat, "lon": lon, "radius": int(km), "limit": ROWS, "osm_tag": tag, "lang": "en"})
        return _photon_spots(obj, lat, lon, kind=kind)

    async def _photon_named(self, words: str, lat: float, lon: float, km: float) -> list[Spot]:
        """Photon's places with these words in their name, inside a box around the point."""
        obj = await self._net.get_json("photon", PHOTON_SEARCH, ttl=PLACES_TTL, params={
            "q": words, "lat": lat, "lon": lon, "limit": PHOTON_NAMES, "lang": "en", "bbox": _bbox(lat, lon, km)})
        return _photon_spots(obj, lat, lon)

    async def route(self, origin: Place, destination: Place, mode: str = "drive") -> Route:
        """The way from one place to the other. Raises ``LiveError``: "notfound" when there is no
        way (an ocean in between, a point far from any road). A way that ends short of the
        destination, at the nearest road, says so in ``Route.end_off``."""
        mode = mode if mode in ROUTERS else "drive"
        points = f"{origin.lon:.5f},{origin.lat:.5f};{destination.lon:.5f},{destination.lat:.5f}"
        last: LiveError | None = None
        for service_id, base in ROUTERS[mode]:
            try:
                obj = await self._net.get_json(service_id, base + points, ttl=ROUTE_TTL, ok=(200, 400), timeout=20.0,
                                               params={"overview": "false", "steps": "true"})
            except LiveError as exc:
                last = exc
                continue
            route = read_route(obj, mode)
            if route is not None and not _joins(route, origin, destination):
                last = LiveError("notfound", service_id)
                break
            if route is not None:
                route.service = service_id
                return route
            code = obj.get("code") if isinstance(obj, dict) else None
            last = LiveError("notfound" if code in ("NoRoute", "NoSegment") else "failed", service_id)
            if last.kind == "notfound":
                break
        last = last or LiveError("failed")
        if mode in DIRECT and last.kind not in ("notfound", "offline"):
            with contextlib.suppress(LiveError):  # (then it is the router's own trouble that is told)
                way = await self._direct(origin, destination, mode)
                if way is not None:
                    return way
        raise last

    async def on_land(self, route: Route, origin: Place, destination: Place) -> Route:
        """The way to tell when ``route`` takes a ferry or a car train, with the other way in
        ``Route.other``. On foot and by bike the way that takes none is told unless it is far
        longer; by car only when it takes hardly longer. ``route`` itself when it takes no
        ferry, when there is no way without one, and when nobody can be asked."""
        if not route.crossings:
            return route
        try:
            dry = await (self._direct(origin, destination, route.mode) if route.mode in DIRECT
                         else self._beside(route, origin, destination))
        except LiveError:
            return route
        if dry is None:
            return route
        longer = dry.seconds - route.seconds
        if longer <= LONGER_SECONDS or (route.mode in DIRECT and longer <= FAR_LONGER_SECONDS
                                        and dry.seconds <= TIMES_LONGER * route.seconds):
            return replace(dry, other=route)
        return replace(route, other=dry)

    async def _direct(self, origin: Place, destination: Place, mode: str) -> Route | None:
        """The way on foot or by bike from Transitous (None: it has none)."""
        obj = await self._net.get_json("transitous", DIRECT_URL, ttl=ROUTE_TTL, timeout=DIRECT_TIMEOUT, params={
            "fromPlace": f"{origin.lat:.5f},{origin.lon:.5f}", "toPlace": f"{destination.lat:.5f},{destination.lon:.5f}",
            "directModes": DIRECT[mode], "maxDirectTime": DIRECT_SECONDS, "numItineraries": 1})
        return read_direct(obj, mode)

    async def _beside(self, route: Route, origin: Place, destination: Place) -> Route | None:
        """The quickest of the router's other ways that takes no ferry (None: it gives none; it only
        gives ways that are nearly as quick as the first)."""
        base = dict(ROUTERS[route.mode])[route.service]
        points = f"{origin.lon:.5f},{origin.lat:.5f};{destination.lon:.5f},{destination.lat:.5f}"
        obj = await self._net.get_json(route.service, base + points, ttl=ROUTE_TTL, ok=(200, 400), timeout=DIRECT_TIMEOUT,
                                       params={"overview": "false", "steps": "true", "alternatives": "3"})
        dry = [other for other in read_routes(obj, route.mode) if not other.crossings]
        if not dry:
            return None
        best = min(dry, key=lambda other: other.seconds)
        best.service = route.service
        return best


def _photon_spots(obj: object, lat: float, lon: float, *, kind: str = "") -> list[Spot]:
    features = obj.get("features") if isinstance(obj, dict) else None
    out = []
    for feature in features if isinstance(features, list) else ():
        spot = photon_spot(feature, lat, lon, kind=kind)
        if spot is not None:
            out.append(spot)
    return out


def _known(spot: Spot) -> int:
    """How much an entry tells about its place."""
    return sum(1 for value in (spot.hours, spot.phone, spot.website, spot.address, spot.cuisine, spot.diet) if value)


def _together(lists: list[list[Spot]]) -> list[Spot]:
    """What several searches found as one list, the nearest first. A place that came twice (from
    both services, or drawn twice on the map) stays once, as the entry that tells more."""
    out: list[Spot] = []
    seen: set[str] = set()
    for spot in sorted((spot for spots in lists for spot in spots), key=lambda s: (-_known(s), s.distance_km)):
        if spot.osm and spot.osm in seen:
            continue
        name = _norm(spot.name)
        if any(_norm(other.name) == name and haversine_km(other.lat, other.lon, spot.lat, spot.lon) <= SAME_SPOT_KM
               for other in out):
            continue
        seen.add(spot.osm)
        out.append(spot)
    return sorted(out, key=lambda s: s.distance_km)


# A name that says "terminal", in the languages the map may have it in, and what else can be written
# on one: the ones for goods and private planes, and the parts that have gates but no way in from the street.
_TERMINAL_NAME = re.compile(r"terminal|\bt\s?\d[a-z]?\b|terminál|a[ée]rogare|aerostazione|терм[иі]нал|τερματικ|ターミナル|"
                            r"航站|터미널", re.IGNORECASE)
_NO_WAY_IN = re.compile(r"\b(?:air)?(?:cargo|freight|fracht|carga|fret|mail|express|aviation|private|executive|jet|vip|royal|"
                        r"military|heliport|helicopters?|flight support|fbo|concourses?|satellite|piers?|gates?|airside|"
                        r"docks?|hangars?|maintenance|old|former|closed|bus|ferry|cruise|rail|train|parking|rental)\b",
                        re.IGNORECASE)


def _for_passengers(name: str) -> bool:
    """Is this what a terminal is called that passengers go in by?"""
    return _TERMINAL_NAME.search(name) is not None and _NO_WAY_IN.search(name) is None


def is_terminal(name: str, wanted: str) -> bool:
    """Is this the name of the terminal that was asked for ("Terminal 2", "North Terminal")? The
    ones that are parts of it are as well ("Terminal 2E")."""
    words = _norm(wanted).split()
    if len(words) != 2:
        return False
    if words[1] == "terminal":
        return f" {' '.join(words)} " in f" {_norm(name)} "
    mark = r" ?".join(re.findall(r"\d+|[^\W\d]", words[1]))
    end = r"(?!\d)" if words[1].isdigit() else r"(?!\w)"
    return re.search(rf"\b(?:terminal|aerogare|t) ?{mark}{end}", _norm(name)) is not None


def _says(plan: Plan, spot: Spot) -> bool:
    """The place's name or brand holds the words that were wished for (also in the plural)."""
    words = f" {_norm(spot.name)} {_norm(spot.brand)} "
    return any(re.search(rf" {re.escape(name)}(?:e?s)? ", words) for name in plan.names)


def _fulfils(plan: Plan, spot: Spot) -> bool:
    """Is this place of the kind what was wished for?"""
    if plan.wish:
        return bool(plan.serves & spot.serves) or _says(plan, spot)
    return plan.always and spot.hours.replace(" ", "").startswith("24/7")


def _fits_kind(plan: Plan, spot: Spot) -> bool:
    """A place Photon found by a word in its name: is it of the kind that was asked for? (A dish
    is also served at a pub or a cafe that has it in its name.)"""
    if spot.tag in plan.tags:
        return True
    return set(plan.tags) <= _EATING | {"amenity:cafe"} and spot.tag in _EATING | {"amenity:cafe", "amenity:food_court"}


def _only_serves(spot: Spot, what: frozenset[str]) -> bool:
    """A place that, by its tags or else by its name, serves nothing but this (a tea house, when
    coffee was asked for)."""
    cuisines = {value for value in spot.serves if not value.startswith(("diet ", "religion "))}
    if cuisines:
        return cuisines <= what
    name = _norm(spot.name)
    return bool(_NOT_COFFEE_NAME.search(name)) and not _COFFEE_NAME.search(name)


def _osm_ref(sort: object, number: object) -> str:
    names = {"n": "node", "w": "way", "r": "relation"}
    name = names.get(str(sort or "")[:1].lower())
    if name is None or isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        return ""
    return f"{name}/{number}"


def _words(value: object) -> str:
    return _one_line(str(value).replace("_", " ").replace(";", ", "), 60) if isinstance(value, str) else ""


def _nameless(kind: str) -> str:
    """What a place without a name is called: its kind ("Toilets", "ATM")."""
    return kind[:1].upper() + kind[1:]


def _plain(value: object) -> str:
    """A value of an OpenStreetMap tag in plain words: "fish_and_chips" is "fish and chips"."""
    return _norm(value.replace("_", " "))[:40] if isinstance(value, str) else ""


def _serves(extra: dict) -> tuple[frozenset[str], str]:
    """(what a place's tags say it serves or is, the diets it caters for in words)."""
    said = {_plain(value) for value in str(extra.get("cuisine") or "").split(";")[:12]}
    diets = []
    for key, value in list(extra.items())[:60]:
        if isinstance(key, str) and key.startswith("diet:") and value in ("yes", "only"):
            diet = _plain(key[5:])[:30]
            if diet:
                said.add(f"diet {diet}")
                diets.append(diet + (" only" if value == "only" else ""))
    if _plain(extra.get("religion")):
        said.add(f"religion {_plain(extra['religion'])}")
    return frozenset(value for value in said if value), ", ".join(sorted(diets)[:6])


def nominatim_spot(row: object, lat: float, lon: float, *, kind: str = "") -> Spot | None:
    """A row of Nominatim's answer as a spot. ``kind``: the rows were asked for by this kind, so a
    row without a name is one too (it is called by its brand, or by the kind); without it, None
    for a street, a boundary, a row without a name."""
    if not isinstance(row, dict):
        return None
    y, x = _number(row.get("lat")), _number(row.get("lon"))
    category = _one_line(row.get("category"), 40)
    address = row.get("address") if isinstance(row.get("address"), dict) else {}
    extra = row.get("extratags") if isinstance(row.get("extratags"), dict) else {}
    brand = _one_line(extra.get("brand") or extra.get("operator"), 60)
    name = _one_line(row.get("name"), 100) or (brand or _nameless(kind) if kind else "")
    if y is None or x is None or not _on_earth(y, x) or not name or (not kind and category in _NOT_SPOTS):
        return None
    road = _one_line(address.get("road"), 80)
    if road:
        street = " ".join(part for part in (_one_line(address.get("house_number"), 20), road) if part)
    else:  # (no street: a bare house number says nothing, the part of town does)
        street = next((_one_line(address.get(key), 80) for key in ("neighbourhood", "quarter")
                       if _one_line(address.get(key), 80)), "")
    town = next((_one_line(address.get(key), 60) for key in ("city", "town", "village", "hamlet", "suburb")
                 if _one_line(address.get(key), 60)), "")
    serves, diet = _serves(extra)
    return Spot(
        name=name, kind=_words(row.get("type")), lat=y, lon=x, distance_km=haversine_km(lat, lon, y, x),
        heading=bearing(lat, lon, y, x), address=street, town=town,
        hours=_one_line(extra.get("opening_hours"), 160),
        phone=_one_line(extra.get("phone") or extra.get("contact:phone"), 40),
        website=_one_line(extra.get("website") or extra.get("contact:website"), 200),
        cuisine=_words(extra.get("cuisine")), osm=_osm_ref(row.get("osm_type"), row.get("osm_id")), diet=diet,
        tag=f"{category}:{_one_line(row.get('type'), 40)}", brand=brand, serves=serves)


def photon_spot(feature: object, lat: float, lon: float, *, kind: str = "") -> Spot | None:
    """A feature of Photon's answer as a spot. ``kind``: as for ``nominatim_spot``; without it,
    None for a street, a town, a feature without a name."""
    if not isinstance(feature, dict):
        return None
    props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
    geometry = feature.get("geometry") if isinstance(feature.get("geometry"), dict) else {}
    coords = geometry.get("coordinates")
    if not isinstance(coords, list) or len(coords) < 2:
        return None
    x, y = _number(coords[0]), _number(coords[1])
    name = _one_line(props.get("name"), 100) or (_nameless(kind) if kind else "")
    if y is None or x is None or not _on_earth(y, x) or not name:
        return None
    key = _one_line(props.get("osm_key"), 40)
    if not kind and (key in _NOT_SPOTS or props.get("type") not in ("house", "other", None)):
        return None
    street = " ".join(part for part in (_one_line(props.get("housenumber"), 20),
                                        _one_line(props.get("street"), 80)) if part)
    return Spot(name=name, kind=_words(props.get("osm_value")), lat=y, lon=x,
                distance_km=haversine_km(lat, lon, y, x), heading=bearing(lat, lon, y, x), address=street,
                town=_one_line(props.get("city"), 60), osm=_osm_ref(props.get("osm_type"), props.get("osm_id")),
                tag=f"{key}:{_one_line(props.get('osm_value'), 40)}")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

_TURNS = {"left": "left", "right": "right", "slight left": "slightly left", "slight right": "slightly right",
          "sharp left": "sharp left", "sharp right": "sharp right", "uturn": "around", "straight": "straight"}
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")


def _road(step: dict) -> str:
    name, ref = _one_line(step.get("name"), 80), _one_line(step.get("ref"), 30)
    return f"{name} ({ref})" if name and ref and ref not in name else (name or ref)


def _instruction(step: dict) -> str:
    """One step of an OSRM route in words ("" for a step that needs none)."""
    maneuver = step.get("maneuver") if isinstance(step.get("maneuver"), dict) else {}
    sort, modifier = maneuver.get("type"), maneuver.get("modifier")
    turn = _TURNS.get(modifier, "") if isinstance(modifier, str) else ""
    road = _road(step)
    onto = f" onto {road}" if road else ""
    if sort == "depart":
        way = _number(maneuver.get("bearing_after"))
        return f"Head {compass(way)}" + (f" on {road}" if road else "") if way is not None else f"Start{onto}"
    if sort == "arrive":
        return ""
    if sort in ("roundabout", "rotary", "roundabout turn", "exit roundabout", "exit rotary"):
        if sort.startswith("exit"):
            return ""
        exit_number = maneuver.get("exit")
        which = f"the {_ORDINALS[exit_number - 1]} exit" if isinstance(exit_number, int) and \
            1 <= exit_number <= len(_ORDINALS) else "the exit"
        return f"At the roundabout, take {which}{onto}"
    if sort == "merge":
        return f"Merge{onto}"
    if sort == "on ramp":
        return f"Take the ramp{onto}"
    if sort == "off ramp":
        toward = _one_line(step.get("destinations"), 80)
        side = f" on the {turn.replace('slightly ', '')}" if turn in ("left", "right", "slightly left",
                                                                      "slightly right") else ""
        return f"Take the exit{side}" + (f" toward {toward}" if toward else onto)
    if sort == "fork":
        side = turn.replace("slightly ", "").replace("sharp ", "")
        return f"Keep {side} at the fork{onto}" if side in ("left", "right") else f"Continue at the fork{onto}"
    if sort == "end of road":
        if turn in ("", "straight", "around"):
            return f"At the end of the road, continue{onto}"
        return f"At the end of the road, turn {turn}{onto}"
    if sort in ("new name", "continue", "notification"):
        if turn in ("", "straight"):
            return f"Continue{onto}" if road else ""
        return f"Turn {turn}{onto}" if turn != "around" else "Make a U-turn"
    if sort == "turn":
        if turn == "around":
            return f"Make a U-turn{onto}"
        return f"Go straight{onto}" if turn in ("", "straight") else f"Turn {turn}{onto}"
    return ""


def _folded(told: list[Step], nameless: list[bool]) -> list[Step]:
    """The steps with every run of turns onto ways without a name as one "paths" line. On foot
    the router follows sidewalks and park paths, which the map draws but seldom names: thirty
    lines of "Turn right", "Turn left" say less than the one line that stands for them. A run
    too short to be more than the crossing of a street is part of the way before it."""
    out: list[Step] = []
    at = 0
    while at < len(told):
        end = at
        while end < len(told) and nameless[end]:
            end += 1
        if end - at < 2:
            out.append(told[at])
            at += 1
            continue
        metres = sum(step.metres for step in told[at:end])
        if metres < SHORT_PATHS_M and out:
            out[-1] = replace(out[-1], metres=out[-1].metres + metres)
        else:
            out.append(Step("", metres, kind="paths", turns=end - at))
        at = end
    return out


def _with_gaps(steps: list[Step], keep: set[int]) -> list[Step]:
    """The steps at ``keep``, with a "gap" line wherever others were left out."""
    out: list[Step] = []
    skipped: list[Step] = []

    def close() -> None:
        if len(skipped) == 1:  # (one turn takes no more room than the line that would stand for it)
            out.append(skipped[0])
        elif skipped:
            out.append(Step("", sum(step.metres for step in skipped), kind="gap",
                            turns=sum(max(1, step.turns) for step in skipped)))
        skipped.clear()

    for at, step in enumerate(steps):
        if at in keep:
            close()
            out.append(step)
        else:
            skipped.append(step)
    close()
    return out


def _chosen(steps: list[Step]) -> list[Step]:
    """The lines of a long route that are told: its first and last turns, every crossing, and
    of the rest the longest stretches (they are the roads the way is made of), with a "gap"
    line wherever turns were left out. The lines that stand for turns take room as well, so
    fewer stretches are told when there would be more than ``MAX_LINES`` lines."""
    if len(steps) <= MAX_STEPS:
        return steps
    fixed = set(range(EDGE_STEPS)) | set(range(len(steps) - EDGE_STEPS, len(steps)))
    fixed |= {at for at, step in enumerate(steps) if step.kind in CROSSINGS}
    rest = sorted((at for at in range(len(steps)) if at not in fixed), key=lambda at: -steps[at].metres)
    out = steps
    for more in range(max(0, MAX_STEPS - len(fixed)), -1, -1):
        out = _with_gaps(steps, fixed | set(rest[:more]))
        if len(out) <= MAX_LINES:
            break
    return out


def _part(value: object, most: float) -> float:
    """How long a part of a way is, in metres or in seconds: 0 for nonsense."""
    number = _number(value)
    return number if number is not None and 0 < number <= most else 0.0


def read_route(obj: object, mode: str) -> Route | None:
    """The way in an OSRM route answer (``steps=true``). None when it holds no route."""
    routes = obj.get("routes") if isinstance(obj, dict) and obj.get("code") == "Ok" else None
    route = _osrm_route(routes[0], mode) if isinstance(routes, list) and routes else None
    return _with_ends(route, obj) if route is not None else None


def read_routes(obj: object, mode: str) -> list[Route]:
    """Every way in an OSRM route answer that was asked for other ways as well."""
    routes = obj.get("routes") if isinstance(obj, dict) and obj.get("code") == "Ok" else None
    found = (_osrm_route(row, mode) for row in (routes[:8] if isinstance(routes, list) else ()))
    return [_with_ends(route, obj) for route in found if route is not None]


def _with_ends(route: Route, obj: object) -> Route:
    """The way with how far each of its ends is from the place it stands for: the answer tells it
    beside the way, with the points it moved the two places to ("waypoints")."""
    points = obj.get("waypoints") if isinstance(obj, dict) else None
    if isinstance(points, list) and len(points) >= 2:
        first, last = (point.get("distance") if isinstance(point, dict) else None for point in (points[0], points[-1]))
        route.start_off, route.end_off = _part(first, WORLD_M), _part(last, WORLD_M)
    return route


def _joins(route: Route, origin: Place, destination: Place) -> bool:
    """Does the way lead from the one place to the other, or nearly so? (See ``OFF_ROAD_M``.)"""
    moved = route.start_off + route.end_off
    apart = haversine_km(origin.lat, origin.lon, destination.lat, destination.lon) * 1000
    return max(route.start_off, route.end_off) <= OFF_ROAD_M and (moved <= MOVED_M or moved <= apart / 2)


def _osrm_route(first: object, mode: str) -> Route | None:
    if not isinstance(first, dict):
        return None
    metres, seconds = _number(first.get("distance")), _number(first.get("duration"))
    if metres is None or seconds is None or not 0 <= metres <= WORLD_M or not 0 <= seconds <= LONGEST_S:
        return None
    route = Route(mode=mode, metres=metres, seconds=seconds)
    told: list[Step] = []
    nameless: list[bool] = []  # beside ``told``: a turn onto a way without a name
    roads: list[str] = []
    carry = 0.0  # metres driven without a word right after a crossing: they are the next turn's, not the boat's
    for leg in first.get("legs") if isinstance(first.get("legs"), list) else ():
        if not isinstance(leg, dict):
            continue
        for road in _one_line(leg.get("summary"), 120).split(", "):
            if road and road not in roads:  # (a road the way leaves and comes back to is named twice)
                roads.append(road)
        for step in leg.get("steps") if isinstance(leg.get("steps"), list) else ():
            if not isinstance(step, dict):
                continue
            length = _part(step.get("distance"), WORLD_M)
            how = step.get("mode")
            if how in CROSSINGS:
                # Part of the way is not driven at all: the car goes on a ferry (or on a train
                # through a tunnel), which has a timetable and a fare the router knows nothing of.
                line, took = _road(step), _part(step.get("duration"), LONGEST_S)
                if told and told[-1].kind == how and told[-1].text == line:
                    told[-1] = replace(told[-1], metres=told[-1].metres + length, seconds=told[-1].seconds + took)
                else:
                    told.append(Step(line, length, kind=how, seconds=took))
                    nameless.append(False)
                continue
            words = _instruction(step)
            if not words:
                if told and told[-1].kind in CROSSINGS:
                    carry += length
                elif told:  # (a step without words is part of the way of the one before)
                    told[-1] = replace(told[-1], metres=told[-1].metres + length)
                continue
            maneuver = step.get("maneuver") if isinstance(step.get("maneuver"), dict) else {}
            bare = maneuver.get("type") != "depart" and not _road(step) and not _one_line(step.get("destinations"), 80)
            if told and not bare and not told[-1].kind and told[-1].text == words:
                told[-1] = replace(told[-1], metres=told[-1].metres + length)  # (one road, said twice)
            else:  # (two turns without a name are two turns, even when both go left)
                told.append(Step(words, length + carry))
                nameless.append(bare)
                carry = 0.0
    crossings = [step for step in told if step.kind in CROSSINGS]
    route.crossing_metres = sum(step.metres for step in crossings)
    route.crossing_seconds = sum(step.seconds for step in crossings)
    route.via = ", ".join(road for road in roads if road not in {step.text for step in crossings})[:160]
    if mode != "drive":  # (by car a turn without a name is a ramp or a driveway, and is told)
        told = _folded(told, nameless)
        route.unnamed_metres = sum(step.metres for step in told if step.kind == "paths")
    route.steps = _chosen(told)
    route.more_steps = sum(step.turns for step in route.steps if step.kind == "gap")
    return route


# ---------------------------------------------------------------------------
# A direct way of Transitous
# ---------------------------------------------------------------------------
# It comes in the pieces the map is drawn in (two hundred for a walk of four kilometres), each with
# the street's name, its length and its line, and without a word about turns. So the pieces of one
# street are put together, and the turns are read off the lines.

_Line = list[tuple[float, float]]


@dataclass
class _Stretch:
    """What is followed under one name, or along ways without any."""

    name: str
    metres: float
    line: _Line
    corners: int = 0  # turns on the way along it


def _line_of(shape: object) -> _Line:
    """The points of a piece: Google's "encoded polyline", as far as it can be read."""
    letters = shape.get("points") if isinstance(shape, dict) else None
    precision = shape.get("precision") if isinstance(shape, dict) else None
    if not isinstance(letters, str) or precision not in (5, 6, 7):
        return []
    line: _Line = []
    spot, axis, value, shift = [0, 0], 0, 0, 0
    for letter in letters:
        bits = ord(letter) - 63
        if not 0 <= bits < 64 or shift > 40:
            break
        value |= (bits & 31) << shift
        shift += 5
        if bits >= 32:  # (more of the same number follows)
            continue
        spot[axis] += ~(value >> 1) if value & 1 else value >> 1
        value = shift = 0
        axis = 1 - axis
        if axis == 0:
            lat, lon = spot[0] / 10**precision, spot[1] / 10**precision
            if not _on_earth(lat, lon):
                break
            line.append((lat, lon))
    return line


def _leaves(line: _Line, reach: float, *, back: bool = False) -> float | None:
    """The direction in which a line starts, or in which it leads ``back`` from its end, taken
    over ``reach`` metres (None: it is a dot)."""
    if len(line) < 2:
        return None
    start, end = (line[-1], line[0]) if back else (line[0], line[-1])
    spots = reversed(line) if back else iter(line)
    far = next((spot for spot in spots if haversine_km(*start, *spot) * 1000 >= reach), end)
    return bearing(*start, *far) if haversine_km(*start, *far) * 1000 >= 1.0 else None


def _turned(before: _Line, after: _Line, reach: float) -> float | None:
    """How far the way turns between two lines: -90 is a left turn, 90 a right one."""
    back, on = _leaves(before, reach, back=True), _leaves(after, reach)
    return None if back is None or on is None else (on - back) % 360 - 180  # (``back`` looks the other way)


def _onto(before: _Stretch, street: _Stretch) -> str:
    """"Turn left onto West Example Street", as the lines of the two show it."""
    turned = _turned(before.line, street.line, REACH_M)
    if turned is None or abs(turned) < STRAIGHT:
        return f"Continue onto {street.name}"
    side = "left" if turned < 0 else "right"
    how = "slightly " if abs(turned) < SLIGHT else "sharp " if abs(turned) > SHARP else ""
    return f"Turn {how}{side} onto {street.name}"


def _stretches(steps: list[dict]) -> list[_Stretch]:
    """The pieces of a direct way, put together by the street they follow. A few metres of another
    street, or of none, are the crossing of a side street: the street goes on."""
    parts: list[_Stretch] = []
    for step in steps:
        name = re.sub(r"\s*;\s*", " / ", _one_line(step.get("streetName"), 80))
        if not any(letter.isalpha() for letter in name):
            name = ""  # ("5;7": the numbers of two platforms)
        metres, line = _part(step.get("distance"), WORLD_M), _line_of(step.get("polyline"))
        last = parts[-1] if parts else None
        if last is None or last.name != name:
            parts.append(_Stretch(name, metres, line))
            continue
        turned = _turned(last.line, line, CORNER_M)
        last.corners += turned is not None and abs(turned) >= CORNER
        last.metres += metres
        last.line += line
    joined: list[_Stretch] = []
    for part in parts:
        if part.name and part.metres < STREET_M:
            part.name = ""
        if joined and not part.name and not joined[-1].name:
            joined[-1].metres += part.metres
            joined[-1].line += part.line
            joined[-1].corners += part.corners + 1
        else:
            joined.append(part)
    out: list[_Stretch] = []
    for part in joined:
        if out and not part.name and part.metres < SHORT_PATHS_M:
            out[-1].metres += part.metres  # (its line is not the street's)
        elif out and part.name == out[-1].name:
            out[-1].metres += part.metres
            out[-1].line += part.line
        else:
            out.append(part)
    if len(out) > 1 and not out[0].name and out[0].metres < 2 * SHORT_PATHS_M:
        out[1].metres += out.pop(0).metres  # (from the door to the first street)
    return out


def read_direct(obj: object, mode: str) -> Route | None:
    """The way without a timetable in an answer of Transitous (``directModes``); None when it has none."""
    way = next(iter(rows(obj.get("direct")) if isinstance(obj, dict) else ()), {})
    legs = rows(way.get("legs"))
    seconds, metres = _part(way.get("duration"), LONGEST_S), sum(_part(leg.get("distance"), WORLD_M) for leg in legs)
    if not seconds or not metres or all(leg.get("mode") != DIRECT.get(mode) for leg in legs):
        return None
    streets = _stretches([step for leg in legs for step in rows(leg.get("steps"))])
    told: list[Step] = []
    named: dict[str, float] = {}
    for at, street in enumerate(streets):
        if at == 0:
            way_out = _leaves(street.line, REACH_M)
            words = f"Head {compass(way_out)}" if way_out is not None else "Start"
            told.append(Step(f"{words} on {street.name}", street.metres) if street.name else Step(words, 0.0))
        elif street.name:
            told.append(Step(_onto(streets[at - 1], street), street.metres))
        if street.name:
            named[street.name] = named.get(street.name, 0.0) + street.metres
        else:
            told.append(Step("", street.metres, kind="paths", turns=max(1, street.corners)))
    main = sorted(named, key=lambda name: -named[name])[:3]
    route = Route(mode=mode, metres=metres, seconds=seconds, service="transitous", steps=_chosen(told),
                  via=", ".join(name for name in named if name in main and named[name] >= metres / 10)[:160],
                  unnamed_metres=sum(step.metres for step in told if step.kind == "paths"))
    route.more_steps = sum(step.turns for step in route.steps if step.kind == "gap")
    return route
