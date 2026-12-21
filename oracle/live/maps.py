"""Places nearby and routes, from OpenStreetMap.

* ``Maps.nearby(what, centre)``: cafes, pharmacies, a shop by name... around a point. Two
  services are asked at once and their answers put together: OpenStreetMap's own search
  (Nominatim, inside a box around the point that grows when little is found; it knows opening
  hours, phone numbers and web sites) and Photon (the same data, searched by closeness). The
  nearest come first.
* ``Maps.route(origin, destination, mode)``: the way by car, by bike or on foot, with its
  length, the time it takes without traffic and the turns (the routers of OpenStreetMap
  Germany; for a car also OSRM's own).

OpenStreetMap is made by volunteers: it has no ratings or reviews, opening hours can be
missing or old, and a new shop may not be there yet. The tool says so.

Dependency rule: this module imports the standard library, ``oracle.live.net`` and
``oracle.live.geo``.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any

from oracle.live.geo import Place, _box, _norm, _number, _on_earth, _one_line, bearing, compass, haversine_km
from oracle.live.net import Fetcher, LiveError

__all__ = ["MODES", "Maps", "Nearby", "Route", "Spot", "Step", "kind_of"]

NOMINATIM_SEARCH = "https://nominatim.openstreetmap.org/search"
PHOTON_SEARCH = "https://photon.komoot.io/api/"
ROUTERS = {  # mode -> (service id, address) in the order they are tried
    "drive": (("osrm", "https://routing.openstreetmap.de/routed-car/route/v1/driving/"),
              ("osrm-demo", "https://router.project-osrm.org/route/v1/driving/")),
    "bike": (("osrm", "https://routing.openstreetmap.de/routed-bike/route/v1/driving/"),),
    "walk": (("osrm", "https://routing.openstreetmap.de/routed-foot/route/v1/driving/"),),
}
MODES = tuple(ROUTERS)
PLACES_TTL = 30 * 60.0
ROUTE_TTL = 30 * 60.0
RADII_KM = (2.5, 8.0, 30.0)  # the box around the point, widened while little is found
MAX_SPOTS = 12
MAX_WHAT_CHARS = 80
MAX_STEPS = 16  # turns of a route that are told

# What people ask for -> (the words OpenStreetMap's search knows the kind by, Photon's tag).
_KINDS: dict[str, tuple[str, str]] = {}
for _words, _phrase, _tag in (
    ("coffee|coffee shop|cafe|café|coffeehouse|coffee house|espresso", "cafe", "amenity:cafe"),
    ("restaurant|food|dinner|lunch|brunch|breakfast|place to eat|somewhere to eat|eat|eatery|dining",
     "restaurant", "amenity:restaurant"),
    ("fast food|takeout|take out|takeaway|drive through|drive thru", "fast food", "amenity:fast_food"),
    ("bar|cocktail bar|drinks", "bar", "amenity:bar"),
    ("pub|brewery|taproom", "pub", "amenity:pub"),
    ("ice cream|gelato", "ice cream", "amenity:ice_cream"),
    ("gas|gas station|petrol|petrol station|fuel|filling station|gasoline", "fuel", "amenity:fuel"),
    ("ev charger|ev charging|charging station|charger|car charger|electric car charging", "charging station",
     "amenity:charging_station"),
    ("grocery|grocery store|groceries|supermarket|food store", "supermarket", "shop:supermarket"),
    ("convenience store|corner store|corner shop|bodega", "convenience store", "shop:convenience"),
    ("pharmacy|drugstore|drug store|chemist", "pharmacy", "amenity:pharmacy"),
    ("hospital|emergency room|er|a e|emergency", "hospital", "amenity:hospital"),
    ("clinic|urgent care|walk in clinic", "clinic", "amenity:clinic"),
    ("doctor|doctors|physician|gp", "doctors", "amenity:doctors"),
    ("dentist|dental", "dentist", "amenity:dentist"),
    ("vet|veterinarian|veterinary|animal hospital", "veterinary", "amenity:veterinary"),
    ("atm|cash machine|cashpoint", "atm", "amenity:atm"),
    ("bank", "bank", "amenity:bank"),
    ("hotel|hotels|place to stay|lodging", "hotel", "tourism:hotel"),
    ("parking|parking lot|car park|parking garage", "parking", "amenity:parking"),
    ("park|parks|green space", "park", "leisure:park"),
    ("playground", "playground", "leisure:playground"),
    ("gym|fitness|fitness center|fitness centre|health club", "gym", "leisure:fitness_centre"),
    ("library", "library", "amenity:library"),
    ("post office|mail", "post office", "amenity:post_office"),
    ("police|police station", "police", "amenity:police"),
    ("cinema|movie theater|movie theatre|movies", "cinema", "amenity:cinema"),
    ("theatre|theater|playhouse", "theater", "amenity:theatre"),
    ("museum|museums|gallery", "museum", "tourism:museum"),
    ("attraction|attractions|things to do|sights|sightseeing|tourist attraction|landmark|landmarks", "attraction",
     "tourism:attraction"),
    ("bakery|bakeries", "bakery", "shop:bakery"),
    ("hardware store|hardware|home improvement|diy store", "hardware store", "shop:hardware"),
    ("bookstore|book store|bookshop|books", "bookshop", "shop:books"),
    ("mall|shopping mall|shopping center|shopping centre", "mall", "shop:mall"),
    ("laundromat|laundry|launderette", "laundry", "shop:laundry"),
    ("car wash", "car wash", "amenity:car_wash"),
    ("mechanic|car repair|auto repair|garage|auto shop", "car repair", "shop:car_repair"),
    ("hairdresser|barber|barbershop|hair salon|salon|haircut", "hairdresser", "shop:hairdresser"),
    ("train station|railway station|rail station|station", "railway station", "railway:station"),
    ("bus station|bus terminal", "bus station", "amenity:bus_station"),
    ("airport", "airport", "aeroway:aerodrome"),
    ("toilet|toilets|restroom|restrooms|bathroom|public toilet|washroom", "toilets", "amenity:toilets"),
    ("school", "school", "amenity:school"),
    ("university|college", "university", "amenity:university"),
    ("church", "church", "amenity:place_of_worship"),
    ("liquor store|wine shop|off licence|bottle shop", "alcohol shop", "shop:alcohol"),
    ("pet store|pet shop|pet supplies", "pet shop", "shop:pet"),
    ("florist|flowers|flower shop", "florist", "shop:florist"),
    ("swimming pool|pool", "swimming pool", "leisure:swimming_pool"),
):
    for _word in _words.split("|"):
        _KINDS[_word] = (_phrase, _tag)

# Words that say nothing about what is looked for.
_FILLER = re.compile(r"\b(?:the|a|an|some|any|good|best|great|nice|top|cheap|nearest|closest|nearby|near|around|"
                     r"me|here|my|location|open|now|currently|right|local|places?|spots?|shops?|stores?|"
                     r"within|walking|distance|close|by|to|in|area|town|city|for|find|looking)\b")
# Words for a kind that are too common inside names to be read as the kind ("Whole Foods").
_VAGUE = frozenset({"food", "eat", "drink", "station", "book", "film", "mail", "pool", "park", "bank", "bar",
                    "garage", "college", "school", "church", "hardware", "fitness", "dining", "lunch", "dinner",
                    "breakfast", "brunch", "flower", "laundry", "salon", "fuel", "ga"})
# Words that narrow a kind down in a way a name search can't ("24 hour pharmacy").
_QUALIFIERS = frozenset({"24", "24h", "hour", "hours", "late", "night", "all", "day", "cheap", "free", "public",
                         "big", "small", "new", "kid", "kids", "friendly", "family", "dog", "outdoor", "indoor",
                         "drive", "thru", "through", "emergency", "urgent", "fast", "quick", "quiet", "fancy"})
# Kinds of map objects that are never a place somebody goes to.
_NOT_SPOTS = frozenset({"highway", "boundary", "place", "landuse", "waterway", "natural"})


def _kind(words: str) -> tuple[str, str] | None:
    """The kind these words name exactly, also in the plural ("pharmacies", "coffee shops")."""
    for form in (words, words[:-1] if words.endswith("s") else "", words[:-3] + "y" if words.endswith("ies") else "",
                 words[:-2] if words.endswith("es") else ""):
        if form and form in _KINDS:
            return _KINDS[form]
    return None


def kind_of(what: str) -> list[tuple[str, str, str]]:
    """The searches to try for what the model asked for, in order, each as (the words to search
    for, the kind's name or "", Photon's tag or ""):

    * "best coffee shops near me" is the kind "cafe": one search, by kind.
    * "Starbucks" or "pizza" is a name: one search, by its words.
    * "sushi restaurant", "Shell gas station" or "24 hour pharmacy" has a kind's words inside a
      longer phrase: first the whole phrase by its words, then what is left without the kind's
      words ("sushi", "Shell") among places of that kind, and last the kind alone.

    [] when there is nothing to search for."""
    words = _norm(what)
    known = _kind(words)
    trimmed = words
    if known is None:
        trimmed = " ".join(_FILLER.sub(" ", words).split())
        known = _kind(trimmed)
    if known is not None:
        return [(known[0], known[0], known[1])]
    if not (trimmed or words):
        return []
    parts = trimmed.split()
    for size in range(min(3, len(parts) - 1), 0, -1):  # a kind inside a longer phrase, the longest first
        for start in (len(parts) - size, 0):  # (at its end, or at its beginning)
            inside = " ".join(parts[start:start + size])
            inner = _kind(inside) if inside.rstrip("s") not in _VAGUE else None
            if inner is not None:
                rest = [w for w in parts[:start] + parts[start + size:]]
                tries = [(trimmed, "", "")]
                if any(not w.isdigit() and w not in _QUALIFIERS for w in rest):
                    tries.append((" ".join(rest), inner[0], inner[1]))
                return [*tries, (inner[0], inner[0], inner[1])]
    return [(trimmed or words, "", "")]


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


@dataclass
class Nearby:
    """What a search around a point found."""

    spots: list[Spot]  # the nearest first; empty: the services answered and know nothing like it there
    radius_km: float  # how far around the point was searched
    words: str = ""  # the words that found them
    kind: str = ""  # the kind they were searched by ("" = by the words in their names)
    loose: bool = False  # the words that were asked for found nothing; these are all of the kind


@dataclass(frozen=True)
class Step:
    text: str  # "Turn left onto North Clark Street"
    metres: float


@dataclass
class Route:
    mode: str  # "drive" | "bike" | "walk"
    metres: float
    seconds: float
    via: str = ""  # the main roads
    steps: list[Step] = field(default_factory=list)
    more_steps: int = 0  # turns that were left out of ``steps``
    service: str = ""


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------


class Maps:
    """Places nearby and routes (see the module's text)."""

    def __init__(self, fetcher: Fetcher) -> None:
        self._net = fetcher

    async def nearby(self, what: str, centre: Place, *, limit: int = 8) -> Nearby:
        """What is around the point. Raises ``LiveError`` when neither service answered
        ("notfound": there was nothing to search for)."""
        limit = max(1, min(int(limit), MAX_SPOTS))
        tries = kind_of(_one_line(what, MAX_WHAT_CHARS))
        if not tries:
            raise LiveError("notfound")
        found = Nearby([], RADII_KM[-1])
        for i, (query, kind, tag) in enumerate(tries):
            last = i == len(tries) - 1
            # A phrase that is only one of several readings is searched once, in the widest box.
            radii = RADII_KM if len(tries) == 1 or last else RADII_KM[-1:]
            spots, radius = await self._search(query, kind, tag, centre, limit, radii)
            found = Nearby(spots, radius, words=query, kind=kind, loose=last and len(tries) > 1)
            if spots:
                break
        return found

    async def _search(self, query: str, kind: str, tag: str, centre: Place, limit: int,
                      radii: tuple[float, ...]) -> tuple[list[Spot], float]:
        lat, lon = round(centre.lat, 3), round(centre.lon, 3)
        spots: dict[str, Spot] = {}
        errors: list[LiveError] = []
        answered = False
        radius = radii[0]
        first = await asyncio.gather(self._nominatim(query, lat, lon, radius), self._photon(query, tag, lat, lon),
                                     return_exceptions=True)
        for found in first:
            if isinstance(found, LiveError):
                errors.append(found)
            elif isinstance(found, BaseException):
                raise found
            else:
                answered = True
                _merge(spots, found)
        for wider in radii[1:]:
            if sum(1 for s in spots.values() if s.distance_km <= radius) >= min(limit, 3):
                break
            if any(e.service == "nominatim" for e in errors):
                radius = radii[-1]  # (only Photon answered: it has no box, so take what is near enough)
                break
            radius = wider
            try:
                _merge(spots, await self._nominatim(query, lat, lon, radius))
            except LiveError as exc:
                errors.append(exc)
                radius = radii[-1]
                break
        if not answered:
            raise errors[0] if errors else LiveError("failed")
        near = sorted((s for s in spots.values() if s.distance_km <= radius), key=lambda s: s.distance_km)
        if kind:  # a kind was asked for: what the search found by a word in its name only comes after
            wanted = (_norm(kind), _norm(tag.split(":")[-1].replace("_", " ")))
            near.sort(key=lambda s: (0 if _norm(s.kind) in wanted else 1, s.distance_km))
        return near[:limit], radius

    async def _nominatim(self, query: str, lat: float, lon: float, radius_km: float) -> list[Spot]:
        obj = await self._net.get_json("nominatim", NOMINATIM_SEARCH, ttl=PLACES_TTL, params={
            "q": query, "format": "jsonv2", "addressdetails": 1, "extratags": 1, "limit": 30,
            "viewbox": _box(lat, lon, radius_km), "bounded": 1, "layer": "poi,railway,natural,manmade",
            "accept-language": "en"})
        out = []
        for row in obj if isinstance(obj, list) else ():
            spot = nominatim_spot(row, lat, lon)
            if spot is not None:
                out.append(spot)
        return out

    async def _photon(self, query: str, tag: str, lat: float, lon: float) -> list[Spot]:
        params: dict[str, Any] = {"q": query, "lat": lat, "lon": lon, "limit": 30, "lang": "en"}
        if tag:
            params["osm_tag"] = tag
        obj = await self._net.get_json("photon", PHOTON_SEARCH, ttl=PLACES_TTL, params=params)
        features = obj.get("features") if isinstance(obj, dict) else None
        out = []
        for feature in features if isinstance(features, list) else ():
            spot = photon_spot(feature, lat, lon)
            if spot is not None:
                out.append(spot)
        return out

    async def route(self, origin: Place, destination: Place, mode: str = "drive") -> Route:
        """The way from one place to the other. Raises ``LiveError``: "notfound" when there is no
        way (an ocean in between, a point far from any road)."""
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
            if route is not None:
                route.service = service_id
                return route
            code = obj.get("code") if isinstance(obj, dict) else None
            last = LiveError("notfound" if code in ("NoRoute", "NoSegment") else "failed", service_id)
            if last.kind == "notfound":
                break
        raise last or LiveError("failed")


def _merge(spots: dict[str, Spot], found: list[Spot]) -> None:
    """Add what a service found; the entry that knows more (opening hours, a phone number) stays."""
    for spot in found:
        key = spot.osm or f"{_norm(spot.name)}@{spot.lat:.4f},{spot.lon:.4f}"
        old = spots.get(key)
        if old is None or (not old.hours and spot.hours) or (not old.address and spot.address and not old.hours):
            spots[key] = spot


def _osm_ref(sort: object, number: object) -> str:
    names = {"n": "node", "w": "way", "r": "relation"}
    name = names.get(str(sort or "")[:1].lower())
    if name is None or isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        return ""
    return f"{name}/{number}"


def _words(value: object) -> str:
    return _one_line(str(value).replace("_", " ").replace(";", ", "), 60) if isinstance(value, str) else ""


def nominatim_spot(row: object, lat: float, lon: float) -> Spot | None:
    """A row of Nominatim's answer as a spot (None for a street, a boundary, a row without a name)."""
    if not isinstance(row, dict):
        return None
    y, x = _number(row.get("lat")), _number(row.get("lon"))
    category = _one_line(row.get("category"), 40)
    name = _one_line(row.get("name"), 100)
    if y is None or x is None or not _on_earth(y, x) or not name or category in _NOT_SPOTS:
        return None
    address = row.get("address") if isinstance(row.get("address"), dict) else {}
    extra = row.get("extratags") if isinstance(row.get("extratags"), dict) else {}
    street = " ".join(part for part in (_one_line(address.get("house_number"), 20),
                                        _one_line(address.get("road"), 80)) if part)
    town = next((_one_line(address.get(key), 60) for key in ("city", "town", "village", "hamlet", "suburb")
                 if _one_line(address.get(key), 60)), "")
    return Spot(
        name=name, kind=_words(row.get("type")), lat=y, lon=x, distance_km=haversine_km(lat, lon, y, x),
        heading=bearing(lat, lon, y, x), address=street, town=town,
        hours=_one_line(extra.get("opening_hours"), 160),
        phone=_one_line(extra.get("phone") or extra.get("contact:phone"), 40),
        website=_one_line(extra.get("website") or extra.get("contact:website"), 200),
        cuisine=_words(extra.get("cuisine")), osm=_osm_ref(row.get("osm_type"), row.get("osm_id")))


def photon_spot(feature: object, lat: float, lon: float) -> Spot | None:
    """A feature of Photon's answer as a spot (None for a street, a town, a feature without a name)."""
    if not isinstance(feature, dict):
        return None
    props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
    geometry = feature.get("geometry") if isinstance(feature.get("geometry"), dict) else {}
    coords = geometry.get("coordinates")
    if not isinstance(coords, list) or len(coords) < 2:
        return None
    x, y = _number(coords[0]), _number(coords[1])
    name = _one_line(props.get("name"), 100)
    if y is None or x is None or not _on_earth(y, x) or not name:
        return None
    if _one_line(props.get("osm_key"), 40) in _NOT_SPOTS or props.get("type") not in ("house", "other", None):
        return None
    street = " ".join(part for part in (_one_line(props.get("housenumber"), 20),
                                        _one_line(props.get("street"), 80)) if part)
    return Spot(name=name, kind=_words(props.get("osm_value")), lat=y, lon=x,
                distance_km=haversine_km(lat, lon, y, x), heading=bearing(lat, lon, y, x), address=street,
                town=_one_line(props.get("city"), 60), osm=_osm_ref(props.get("osm_type"), props.get("osm_id")))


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


def read_route(obj: object, mode: str) -> Route | None:
    """An OSRM route answer (``steps=true``). None when it holds no route."""
    if not isinstance(obj, dict) or obj.get("code") != "Ok":
        return None
    routes = obj.get("routes")
    first = routes[0] if isinstance(routes, list) and routes and isinstance(routes[0], dict) else None
    if first is None:
        return None
    metres, seconds = _number(first.get("distance")), _number(first.get("duration"))
    if metres is None or seconds is None or metres < 0 or seconds < 0:
        return None
    route = Route(mode=mode, metres=metres, seconds=seconds)
    told: list[Step] = []
    roads: list[str] = []
    for leg in first.get("legs") if isinstance(first.get("legs"), list) else ():
        if not isinstance(leg, dict):
            continue
        summary = _one_line(leg.get("summary"), 120)
        if summary:
            roads.append(summary)
        for step in leg.get("steps") if isinstance(leg.get("steps"), list) else ():
            if not isinstance(step, dict):
                continue
            text = _instruction(step)
            length = _number(step.get("distance")) or 0.0
            if not text:
                if told:  # (a step without words is part of the way of the one before)
                    told[-1] = Step(told[-1].text, told[-1].metres + length)
                continue
            if told and told[-1].text == text:
                told[-1] = Step(text, told[-1].metres + length)
            else:
                told.append(Step(text, length))
    route.via = ", ".join(roads)[:160]
    if len(told) > MAX_STEPS:
        half = MAX_STEPS // 2
        route.more_steps = len(told) - 2 * half
        told = told[:half] + told[-half:]
    route.steps = told
    return route
