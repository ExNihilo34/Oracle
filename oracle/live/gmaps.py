"""Google Maps with the owner's own key (Oracle 3.6): places with ratings and today's opening
hours, public transport, and driving times with the traffic of the moment.

Nothing here is asked until the owner entered a key (Settings → Google). Google asks for a
billing account with a key and charges for use beyond a free amount each month, so ``Usage``
counts every request, keeps the count on disk, and stops at limits below Google's free amounts
(``LIMITS``). Then, or when Google does not answer, the tools go on with the free services.

* ``GoogleMaps.places(what, centre)``: Places API (New), Text Search.
* ``GoogleMaps.transit(...)`` and ``GoogleMaps.drive(...)``: Routes API, Compute Routes.

The key goes out in a header, only to ``*.googleapis.com``, and is never in an address or a log.

Dependency rule: this module imports the standard library, ``oracle.live.net``,
``oracle.live.geo`` and ``oracle.live.transit``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from oracle.live.geo import Place, _number, bearing, haversine_km
from oracle.live.net import Fetcher, LiveError
from oracle.live.transit import Ride, Trip, _one_line, best_first, parse_time

__all__ = ["LIMITS", "GoogleMaps", "GoogleSpot", "Usage"]

SERVICE = "google-maps"
PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
# Requests a month. Google's free amounts (December 2026): 1,000 Text Searches that ask for
# ratings and hours, 5,000 Compute Routes with traffic. Below them, for what else uses the key.
LIMITS = {"places": 900, "routes": 4_500}
MAX_SPOTS = 8
PLACES_RADIUS_M = 20_000.0
_PLACES_MASK = ",".join("places." + name for name in (
    "displayName", "formattedAddress", "location", "rating", "userRatingCount", "priceLevel", "businessStatus",
    "currentOpeningHours.openNow", "currentOpeningHours.weekdayDescriptions", "nationalPhoneNumber", "websiteUri",
    "googleMapsUri", "primaryTypeDisplayName"))
_TRANSIT_MASK = ("routes.duration,routes.localizedValues.transitFare,routes.legs.steps.travelMode,"
                 "routes.legs.steps.staticDuration,routes.legs.steps.distanceMeters,routes.legs.steps.transitDetails")
_DRIVE_MASK = "routes.duration,routes.staticDuration,routes.distanceMeters,routes.description"
_VEHICLES = {
    "BUS": "bus", "INTERCITY_BUS": "coach", "TROLLEYBUS": "trolleybus", "SHARE_TAXI": "shared taxi", "TRAM": "tram",
    "LIGHT_RAIL": "tram", "SUBWAY": "subway", "METRO_RAIL": "metro", "MONORAIL": "monorail", "FERRY": "ferry",
    "CABLE_CAR": "cable car", "GONDOLA_LIFT": "gondola", "FUNICULAR": "funicular", "HIGH_SPEED_TRAIN": "high-speed train",
    "COMMUTER_TRAIN": "commuter train",
}
_PRICES = {"PRICE_LEVEL_INEXPENSIVE": "$", "PRICE_LEVEL_MODERATE": "$$", "PRICE_LEVEL_EXPENSIVE": "$$$",
           "PRICE_LEVEL_VERY_EXPENSIVE": "$$$$"}
_GOOGLE_ZONE = "America/Los_Angeles"  # Google's month begins at midnight there


class Usage:
    """How many requests went out this month, by kind. ``load()`` and ``save(dict)`` keep it."""

    def __init__(self, load: Callable[[], dict], save: Callable[[dict], None],
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._load, self._save, self._now = load, save, now

    def _month(self) -> str:
        return self._now().astimezone(ZoneInfo(_GOOGLE_ZONE)).strftime("%Y-%m")

    def counts(self) -> dict[str, int]:
        kept = self._load()
        same = isinstance(kept, dict) and kept.get("month") == self._month()
        return {kind: kept[kind] if same and isinstance(kept.get(kind), int) else 0 for kind in LIMITS}

    def left(self, kind: str) -> bool:
        return self.counts()[kind] < LIMITS[kind]

    def add(self, kind: str) -> None:
        counts = self.counts()
        counts[kind] += 1
        self._save({"month": self._month(), **counts})


@dataclass(frozen=True)
class GoogleSpot:
    """One place as Google Maps describes it (outside text: not yet safe for a prompt)."""

    name: str
    lat: float
    lon: float
    distance_km: float
    heading: float
    kind: str = ""
    address: str = ""
    rating: float = 0.0  # 0: none
    ratings: int = 0
    price: str = ""
    open_now: bool | None = None
    today: str = ""  # "7:00 AM – 9:00 PM"
    phone: str = ""
    website: str = ""
    page: str = ""
    closed: str = ""  # "closed for good" | "closed for now"


@dataclass(frozen=True)
class Drive:
    metres: float
    seconds: float  # with the traffic of the moment
    usual: float  # without traffic
    via: str = ""


def _seconds(value: Any) -> float:
    """"1234s" -> 1234.0 (0 when it is not a duration)."""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)s", value) if isinstance(value, str) else None
    return float(match.group(1)) if match else 0.0


def _said(value: Any, *path: str) -> str:
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return _one_line(value)


def _waypoint(place: Place) -> dict:
    return {"location": {"latLng": {"latitude": round(place.lat, 5), "longitude": round(place.lon, 5)}}}


class GoogleMaps:
    """Asks Google Maps. ``key()`` gives the owner's key ("" when there is none)."""

    def __init__(self, net: Fetcher, key: Callable[[], str], usage: Usage) -> None:
        self.net, self._key, self.usage = net, key, usage

    def ready(self, kind: str) -> bool:
        """There is a key, this month's limit is not reached, and Google is not refusing."""
        return bool(self._key()) and self.usage.left(kind) and not self.net.resting(SERVICE)

    async def _ask(self, kind: str, url: str, body: dict, mask: str) -> dict:
        key = self._key()
        if not key:
            raise LiveError("blocked", SERVICE, "no key")
        if not self.usage.left(kind):
            raise LiveError("limit", SERVICE)
        self.usage.add(kind)  # (counted before it is sent: one that fails half-way may count at Google too)
        got = await self.net.get_json(
            SERVICE, url, method="POST", data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Goog-Api-Key": key, "X-Goog-FieldMask": mask})
        if not isinstance(got, dict):
            raise LiveError("failed", SERVICE)
        return got

    async def places(self, what: str, centre: Place, *, country: str = "", now: datetime | None = None
                     ) -> list[GoogleSpot]:
        """Places for these words around the point, in Google's order (best match first)."""
        body: dict[str, Any] = {
            "textQuery": what, "pageSize": MAX_SPOTS,
            "locationBias": {"circle": {"center": {"latitude": round(centre.lat, 4), "longitude": round(centre.lon, 4)},
                                        "radius": PLACES_RADIUS_M}}}
        if len(country) == 2:
            body["regionCode"] = country.lower()
        got = await self._ask("places", PLACES_URL, body, _PLACES_MASK)
        weekday = (now or datetime.now()).weekday()
        spots = []
        for row in got.get("places") or ():
            spot = self._spot(row, centre, weekday) if isinstance(row, dict) else None
            if spot is not None:
                spots.append(spot)
        return spots[:MAX_SPOTS]

    @staticmethod
    def _spot(row: dict, centre: Place, weekday: int) -> GoogleSpot | None:
        name = _said(row, "displayName", "text")
        point = row.get("location") if isinstance(row.get("location"), dict) else {}
        lat, lon = _number(point.get("latitude")), _number(point.get("longitude"))
        if not name or lat is None or lon is None:
            return None
        hours = row.get("currentOpeningHours") if isinstance(row.get("currentOpeningHours"), dict) else {}
        days = hours.get("weekdayDescriptions") if isinstance(hours.get("weekdayDescriptions"), list) else []
        today = _one_line(days[weekday]).partition(": ")[2] if len(days) == 7 else ""  # (Monday first, as weekday())
        count = _number(row.get("userRatingCount")) or 0
        status = row.get("businessStatus")
        return GoogleSpot(
            name=name, lat=lat, lon=lon, distance_km=haversine_km(centre.lat, centre.lon, lat, lon),
            heading=bearing(centre.lat, centre.lon, lat, lon), kind=_said(row, "primaryTypeDisplayName", "text"),
            address=_said(row, "formattedAddress"), rating=_number(row.get("rating")) or 0.0, ratings=int(count),
            price=_PRICES.get(str(row.get("priceLevel")), ""),
            open_now=hours.get("openNow") if isinstance(hours.get("openNow"), bool) else None, today=today,
            phone=_said(row, "nationalPhoneNumber"), website=_said(row, "websiteUri"),
            page=_said(row, "googleMapsUri"),
            closed={"CLOSED_PERMANENTLY": "closed for good", "CLOSED_TEMPORARILY": "closed for now"}.get(
                str(status), ""))

    async def drive(self, origin: Place, destination: Place) -> Drive | None:
        """The drive right now, with traffic (None: there is no way)."""
        got = await self._ask("routes", ROUTES_URL, {
            "origin": _waypoint(origin), "destination": _waypoint(destination), "travelMode": "DRIVE",
            "routingPreference": "TRAFFIC_AWARE"}, _DRIVE_MASK)
        route = next((r for r in got.get("routes") or () if isinstance(r, dict)), None)
        if route is None or not _seconds(route.get("duration")):
            return None
        return Drive(metres=_number(route.get("distanceMeters")) or 0.0, seconds=_seconds(route.get("duration")),
                     usual=_seconds(route.get("staticDuration")), via=_said(route, "description"))

    async def transit(self, origin: Place, destination: Place, when: datetime | None = None, *,
                      arrive: bool = False, now: datetime | None = None) -> list[Trip]:
        """The ways by public transport ([]: Google knows none)."""
        body: dict[str, Any] = {"origin": _waypoint(origin), "destination": _waypoint(destination),
                                "travelMode": "TRANSIT", "computeAlternativeRoutes": True}
        if when is not None:
            body["arrivalTime" if arrive else "departureTime"] = \
                when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        got = await self._ask("routes", ROUTES_URL, body, _TRANSIT_MASK)
        base = when if when is not None and not arrive else (now or datetime.now(timezone.utc))
        trips = [self._trip(r, base) for r in got.get("routes") or () if isinstance(r, dict)]
        return best_first([t for t in trips if t is not None], arrive)

    @staticmethod
    def _trip(route: dict, base: datetime) -> Trip | None:
        """Google gives times only for the vehicles: the walks are fitted around them."""
        parts: list[Ride | tuple[float, float]] = []  # a ride, or (seconds, metres) on foot
        for leg in route.get("legs") or ():
            for step in (leg.get("steps") or ()) if isinstance(leg, dict) else ():
                if not isinstance(step, dict):
                    continue
                details = step.get("transitDetails")
                if not isinstance(details, dict):
                    walk = (_seconds(step.get("staticDuration")), _number(step.get("distanceMeters")) or 0.0)
                    if parts and isinstance(parts[-1], tuple):
                        parts[-1] = (parts[-1][0] + walk[0], parts[-1][1] + walk[1])
                    else:
                        parts.append(walk)
                    continue
                stops = details.get("stopDetails") if isinstance(details.get("stopDetails"), dict) else {}
                start, end = parse_time(stops.get("departureTime")), parse_time(stops.get("arrivalTime"))
                if start is None or end is None:
                    return None
                line = details.get("transitLine") if isinstance(details.get("transitLine"), dict) else {}
                agency = next((a for a in line.get("agencies") or () if isinstance(a, dict)), {})
                kind = str((line.get("vehicle") or {}).get("type") or "") if isinstance(line.get("vehicle"), dict) else ""
                parts.append(Ride(
                    _VEHICLES.get(kind, "train" if "RAIL" in kind or "TRAIN" in kind else "ride"), start, end,
                    _said(stops, "departureStop", "name"), _said(stops, "arrivalStop", "name"),
                    line=_said(line, "nameShort") or _said(line, "name"), headsign=_said(details, "headsign"),
                    agency=_said(agency, "name"), stops=int(_number(details.get("stopCount")) or 0)))
        rides = [p for p in parts if isinstance(p, Ride)]
        if not rides:
            return None
        out: list[Ride] = []
        zone = next((said for leg in route.get("legs") or () if isinstance(leg, dict)
                     for step in leg.get("steps") or () if isinstance(step, dict)
                     for said in [_said(step, "transitDetails", "localizedValues", "departureTime", "timeZone")]
                     if said), "")
        for i, part in enumerate(parts):
            if isinstance(part, Ride):
                out.append(part)
                continue
            seconds, metres = part
            if metres < 30:
                continue
            took = timedelta(seconds=seconds)
            before = next((p for p in reversed(parts[:i]) if isinstance(p, Ride)), None)
            after = next((p for p in parts[i + 1:] if isinstance(p, Ride)), None)
            start = before.end if before is not None else (after.start - took if after is not None else base)
            out.append(Ride("walk", start, start + took, before.destination if before else "",
                            after.origin if after else "", metres=metres))
        fare = _said(route, "localizedValues", "transitFare", "text")
        return Trip(out[0].start, out[-1].end, out, fare=fare, service=SERVICE, zone=zone)
