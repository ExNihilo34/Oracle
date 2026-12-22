"""Public transport: buses, trains, trams and ferries between two points, with their times
(Oracle 3.6).

The answers come from Transitous (https://transitous.org), a free service run by volunteers
that puts the timetables of transit agencies all over the world together, with live delays where
an agency publishes them. It needs no key. Its rules: open-source, non-commercial programs that
say who they are and ask sparingly (see ``net.SERVICES``).

``Transit.plan`` gives up to ``MAX_TRIPS`` ways, the earliest arrival first (for a trip that has
to arrive by a time: the latest departure first). Each is a list of ``Ride``: a stretch on foot,
or one on a vehicle with its line, direction, stops, times, delay and warnings.

What leaves the PC: the two points and the time.

Dependency rule: this module imports the standard library, ``oracle.live.net`` and
``oracle.live.geo``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from oracle.live import geo
from oracle.live.geo import Place, _number
from oracle.live.net import Fetcher, LiveError

__all__ = ["Ride", "Transit", "Trip", "parse_time"]

PLAN_URL = "https://api.transitous.org/api/v5/plan"
PLAN_TTL = 60.0  # delays change by the minute
PLAN_TIMEOUT = 25.0  # a trip across a country takes the service a while
MAX_TRIPS = 4
WALK_SECONDS = 25 * 60  # the longest walk to the first stop and from the last one
WINDOW_SECONDS = 60 * 60
MAX_ALERTS = 2  # warnings kept per ride

# What some railways give in place of a line: the number of one run ("HX010000"), which is on no sign.
_RUN_NUMBER = re.compile(r"[A-Z]{0,3}\d{5,}")

# The service's word for a vehicle -> ours.
_VEHICLES = {
    "BUS": "bus", "COACH": "coach", "TRAM": "tram", "SUBWAY": "subway", "METRO": "metro", "SUBURBAN": "commuter train",
    "FERRY": "ferry", "AIRPLANE": "flight", "RAIL": "train", "HIGHSPEED_RAIL": "high-speed train",
    "LONG_DISTANCE": "train", "NIGHT_RAIL": "night train", "REGIONAL_FAST_RAIL": "train", "REGIONAL_RAIL": "train",
    "CABLE_CAR": "cable car", "FUNICULAR": "funicular", "AERIAL_LIFT": "aerial lift", "AREAL_LIFT": "aerial lift",
    "ODM": "on-demand ride", "FLEX": "on-demand ride", "RIDE_SHARING": "shared ride",
}


@dataclass(frozen=True)
class Ride:
    """One stretch of a trip (names are outside text: not yet safe for a prompt)."""

    vehicle: str  # "walk", "bus", "tram", "train" ...
    start: datetime
    end: datetime
    origin: str  # the stop's name ("" at the two ends of the trip)
    destination: str
    line: str = ""  # "49", "1 Line"
    headsign: str = ""  # where the vehicle is going
    agency: str = ""
    stops: int = 0  # how many stops later to get off
    metres: float = 0.0  # of a walk
    platform: str = ""
    late: int | None = None  # minutes behind the timetable at the start; None: no live data
    alerts: tuple[str, ...] = ()


@dataclass
class Trip:
    start: datetime
    end: datetime
    rides: list[Ride] = field(default_factory=list)
    fare: str = ""  # of the whole trip, when the service knows it
    zone: str = ""  # the time zone where it starts (IANA name), when the service says it
    service: str = "transitous"

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()

    @property
    def vehicles(self) -> list[Ride]:
        return [ride for ride in self.rides if ride.vehicle != "walk"]


def _one_line(value: Any, limit: int = 200) -> str:
    return geo._one_line(value, limit)


def parse_time(value: Any) -> datetime | None:
    """An ISO 8601 time with its zone; None when it is not one, or in no year a timetable is made for."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if not 2000 <= moment.year < 2100:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


def rows(value: Any) -> list[dict]:
    """The records in what should be a list of them ([] when it is no list)."""
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _metres(value: Any) -> float:
    """A length on the ground (0.0 when it can't be one)."""
    metres = _number(value) or 0.0
    return metres if 0.0 < metres < 4.1e7 else 0.0


def _stop(value: Any) -> str:
    name = _one_line(value.get("name")) if isinstance(value, dict) else ""
    return "" if name in ("START", "END") else name


def _alerts(leg: dict) -> tuple[str, ...]:
    out: list[str] = []
    for alert in rows(leg.get("alerts")):
        text = _one_line(alert.get("headerText"))
        if text and text not in out:
            out.append(text)
    return tuple(out[:MAX_ALERTS])


def _ride(leg: Any) -> Ride | None:
    if not isinstance(leg, dict):
        return None
    start, end = parse_time(leg.get("startTime")), parse_time(leg.get("endTime"))
    if start is None or end is None:
        return None
    mode = str(leg.get("mode") or "")
    origin, destination = _stop(leg.get("from")), _stop(leg.get("to"))
    if mode == "WALK":
        return Ride("walk", start, end, origin, destination, metres=_metres(leg.get("distance")))
    planned = parse_time(leg.get("scheduledStartTime"))
    late = round((start - planned).total_seconds() / 60) if leg.get("realTime") is True and planned else None
    between = leg.get("intermediateStops")
    came_from = leg.get("from") if isinstance(leg.get("from"), dict) else {}
    line = next((name for name in (_one_line(leg.get(key)) for key in (
        "displayName", "routeShortName", "routeLongName", "tripShortName"))
        if name and not _RUN_NUMBER.fullmatch(name)), "")
    return Ride(_VEHICLES.get(mode, "ride"), start, end, origin, destination, line=line,
                headsign=_one_line(leg.get("headsign")), agency=_one_line(leg.get("agencyName")),
                stops=(len(between) + 1) if isinstance(between, list) else 0,
                platform=_one_line(came_from.get("track")), late=late, alerts=_alerts(leg))


def _trip(raw: Any) -> Trip | None:
    if not isinstance(raw, dict):
        return None
    legs = raw.get("legs") if isinstance(raw.get("legs"), list) else []
    if any(isinstance(leg, dict) and leg.get("cancelled") is True for leg in legs):
        return None
    rides = [_ride(leg) for leg in legs]
    if not rides or any(ride is None for ride in rides):
        return None
    good = [ride for ride in rides if ride is not None]
    start = parse_time(raw.get("startTime")) or good[0].start
    end = parse_time(raw.get("endTime")) or good[-1].end
    # (A change on the same platform comes as a walk of no length: nothing to tell.)
    kept = [ride for ride in good if ride.vehicle != "walk" or ride.metres >= 30]
    if not any(ride.vehicle != "walk" for ride in kept):
        return None
    zone = next((str(place["tz"]) for leg in legs for place in (leg.get("from"), leg.get("to"))
                 if isinstance(place, dict) and isinstance(place.get("tz"), str) and place["tz"]), "")
    return Trip(start, end, kept, zone=zone)


def best_first(trips: list[Trip], arrive: bool) -> list[Trip]:
    """The trips in the order a person wants them, each once."""
    seen: set[tuple] = set()
    out = []
    for trip in sorted(trips, key=lambda t: (-t.start.timestamp(), t.seconds) if arrive
                       else (t.end.timestamp(), t.seconds)):
        key = tuple((ride.line, ride.start) for ride in trip.vehicles)
        if key not in seen:
            seen.add(key)
            out.append(trip)
    return out[:MAX_TRIPS]


class Transit:
    """Asks Transitous (see the module's text)."""

    def __init__(self, net: Fetcher) -> None:
        self.net = net

    async def plan(self, origin: Place, destination: Place, when: datetime | None = None, *,
                   arrive: bool = False) -> list[Trip]:
        """The ways by public transport that leave at ``when`` (None: now), or with ``arrive``
        get there by then. [] when the service answered and knows none. Raises ``LiveError``."""
        params: dict[str, Any] = {
            "fromPlace": f"{origin.lat:.5f},{origin.lon:.5f}", "toPlace": f"{destination.lat:.5f},{destination.lon:.5f}",
            "arriveBy": "true" if arrive else "false", "numItineraries": MAX_TRIPS, "searchWindow": WINDOW_SECONDS,
            "maxPreTransitTime": WALK_SECONDS, "maxPostTransitTime": WALK_SECONDS, "detailedTransfers": "false",
        }
        if when is not None:
            params["time"] = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        found = await self.net.get_json("transitous", PLAN_URL, params=params, ttl=PLAN_TTL, timeout=PLAN_TIMEOUT)
        raw = found.get("itineraries") if isinstance(found, dict) else None
        if not isinstance(raw, list):
            raise LiveError("failed", "transitous", "no itineraries")
        trips = [trip for trip in map(_trip, raw) if trip is not None]
        if when is not None:  # (a few minutes of grace: the search window may start a little early)
            grace = timedelta(minutes=2)
            trips = [t for t in trips if (t.end <= when + grace if arrive else t.start >= when - grace)]
        return best_first(trips, arrive)
