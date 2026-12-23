"""Stand-ins for the internet the live information services live on (tests only).

``FakeNet`` is what ``oracle.live.net.Fetcher`` takes as ``fetch``: canned answers by address,
and a record of every request (so a test can say exactly what left the PC). The builders below
make answers in the shape each real service sends, with made-up content: Chicago and Paris,
never a real person's place.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from html import escape as html_escape
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qsl, quote, urlsplit
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import aiohttp

from oracle import netguard
from oracle.live.geo import Place
from oracle.live.net import Fetcher, LiveError
from oracle.tools import ToolResult
from oracle.tools.live import LiveKit

CHICAGO = (41.8781, -87.6298)
PARIS = (48.8566, 2.3522)


class LiveClock:
    """A clock that only moves when somebody sleeps or the test says so."""

    def __init__(self, t: float = 1000.0) -> None:
        self.t = t
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += seconds


class FakeNet:
    """The internet, for ``Fetcher(fetch=...)``.

    ``on(start, answer, **query)``: a request whose address starts with ``start`` (and whose
    query has these values) gets ``answer``: a dict or list (sent as JSON), bytes, a text,
    ``(status, body)``, an exception to raise, or a callable ``(request) -> one of those``. The
    route added last is tried first. An address nobody answers gets 404.

    ``requests`` keeps what was asked: ``{"url", "host", "path", "query", "method", "data",
    "headers", "timeout", "max_bytes"}``."""

    def __init__(self) -> None:
        self.routes: list[tuple[str, dict[str, str], Any]] = []
        self.requests: list[dict[str, Any]] = []

    def on(self, start: str, answer: Any, **query: Any) -> FakeNet:
        self.routes.insert(0, (start, {key: str(value) for key, value in query.items()}, answer))
        return self

    async def __call__(self, url: str, *, method: str = "GET", data: Any = None, headers: Any = None,
                       timeout: float = 0.0, max_bytes: int = 0) -> netguard.Fetched:
        parts = urlsplit(url)
        request = {"url": url, "host": parts.hostname or "", "path": parts.path,
                   "query": dict(parse_qsl(parts.query, keep_blank_values=True)), "method": method,
                   "data": data if isinstance(data, bytes) else dict(data or {}), "headers": dict(headers or {}), "timeout": timeout,
                   "max_bytes": max_bytes}
        self.requests.append(request)
        for start, query, answer in self.routes:
            if not url.startswith(start) or any(request["query"].get(k) != v for k, v in query.items()):
                continue
            if callable(answer):
                answer = answer(request)
            if isinstance(answer, BaseException):
                raise answer
            status, body = answer if isinstance(answer, tuple) else (200, answer)
            content_type = "application/json"
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode("utf-8")
            elif isinstance(body, str):
                body, content_type = body.encode("utf-8"), "text/plain"
            return netguard.Fetched(url, status, content_type, "utf-8", body, False)
        return netguard.Fetched(url, 404, "text/plain", None, b"Not found", False)

    def to(self, host: str) -> list[dict[str, Any]]:
        """The requests that went to this host (or to a host that ends with it)."""
        return [r for r in self.requests if r["host"] == host or r["host"].endswith("." + host)]

    def hosts(self) -> list[str]:
        return [r["host"] for r in self.requests]


def fetcher(net: FakeNet | Callable[..., Any], clock: LiveClock | None = None) -> Fetcher:
    """A ``Fetcher`` on a made-up network and a clock that waits for nobody."""
    clock = clock or LiveClock()
    return Fetcher(fetch=net, clock=clock, sleep=clock.sleep)


# ---------------------------------------------------------------------------
# Answers in the shape of the real services
# ---------------------------------------------------------------------------


def om_row(name: str, lat: float, lon: float, *, country_code: str = "US", country: str = "United States",
           admin1: str = "", timezone: str = "America/Chicago", population: int = 0,
           postcodes: tuple[str, ...] = (), **more: Any) -> dict[str, Any]:
    """One row of Open-Meteo's geocoder (``{"results": [row, ...]}``)."""
    row: dict[str, Any] = {"id": sum(map(ord, name)), "name": name, "latitude": lat, "longitude": lon,
                           "elevation": 180.0, "feature_code": "PPL", "country_code": country_code,
                           "timezone": timezone, "country": country}
    if admin1:
        row["admin1"] = admin1
    if population:
        row["population"] = population
    if postcodes:
        row["postcodes"] = list(postcodes)
    row.update(more)
    return row


OM_CHICAGO = om_row("Chicago", *CHICAGO, admin1="Illinois", population=2_720_546, postcodes=("60601", "60602"))
OM_PARIS = om_row("Paris", *PARIS, country_code="FR", country="France", admin1="Île-de-France",
                  timezone="Europe/Paris", population=2_138_551)
OM_PARIS_TEXAS = om_row("Paris", 33.6609, -95.5555, admin1="Texas", population=24_839)


def nominatim_row(name: str, lat: float, lon: float, *, category: str = "place", sort: str = "city",
                  address: dict[str, str] | None = None, **more: Any) -> dict[str, Any]:
    """One row of Nominatim's search (``format=jsonv2`` with ``addressdetails=1``)."""
    address = address if address is not None else {"city": name, "state": "Illinois", "country": "United States",
                                                   "country_code": "us"}
    row: dict[str, Any] = {"place_id": 1234, "licence": "Data © OpenStreetMap contributors, ODbL 1.0.",
                           "osm_type": "node", "osm_id": 5678, "lat": f"{lat:.7f}", "lon": f"{lon:.7f}",
                           "category": category, "type": sort, "place_rank": 16, "importance": 0.5,
                           "addresstype": sort, "name": name,
                           "display_name": ", ".join([name, *[v for k, v in address.items() if k != "country_code"]]),
                           "address": address}
    row.update(more)
    return row


def osm_postcode(code: str, lat: float, lon: float, **around: str) -> dict[str, Any]:
    """A postal code as Nominatim's search answers ``postalcode=``. ``around``: the parts of its
    address (``city``, ``suburb``, ``village``, ``county``, ``state``, ``country``, ``country_code``)."""
    address = {"postcode": code, **{"city": "Chicago", "county": "Cook County", "state": "Illinois",
                                    "ISO3166-2-lvl4": "US-IL", "country": "United States", "country_code": "us"}}
    if around:
        address = {"postcode": code, "state": "Illinois", "ISO3166-2-lvl4": "US-IL", "country": "United States",
                   "country_code": "us", **around}
    return nominatim_row(code, lat, lon, sort="postcode", addresstype="postcode", address=address, place_rank=21)


def zippopotam(code: str, lat: float, lon: float, *, place: str = "Chicago", state: str = "Illinois",
               country: str = "United States", abbreviation: str = "US") -> dict[str, Any]:
    """Zippopotam's answer for one postal code (``https://api.zippopotam.us/us/60601``)."""
    return {"post code": code, "country": country, "country abbreviation": abbreviation,
            "places": [{"place name": place, "longitude": f"{lon:.4f}", "state": state, "state abbreviation": "",
                        "latitude": f"{lat:.4f}"}]}


def photon_feature(name: str, lat: float, lon: float, *, sort: str = "city", **props: Any) -> dict[str, Any]:
    """One feature of Photon's answer (``{"features": [feature, ...]}``)."""
    properties = {"osm_type": "N", "osm_id": 99, "osm_key": "place", "osm_value": sort, "type": sort,
                  "countrycode": "US", "country": "United States", "state": "Illinois", **props}
    if name:
        properties["name"] = name
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": properties}


def wiki_page(title: str, lat: float | None = None, lon: float | None = None, *, about: str = "",
              sort: str = "landmark", dim: int = 1000, country: str = "", region: str = "", globe: str = "earth",
              several: bool = False) -> dict[str, Any]:
    """One article as Wikipedia's API tells of it (``action=query`` with ``formatversion=2``):
    its point when it has one (``sort``: what kind of thing; ``dim``: how many metres across;
    ``region``: the letters of its state), the line that says what it is about, and ``several``
    for a page that lists the things a name stands for."""
    page: dict[str, Any] = {"pageid": sum(map(ord, title)), "ns": 0, "title": title}
    if lat is not None and lon is not None:
        spot: dict[str, Any] = {"lat": lat, "lon": lon, "primary": True, "dim": str(dim), "globe": globe}
        if sort:
            spot["type"] = sort
        if country:
            spot["country"] = country
        if region:
            spot["region"] = region
        page["coordinates"] = [spot]
    if several:
        page["pageprops"] = {"disambiguation": ""}
        about = about or "Topics referred to by the same term"
    if about:
        page.update(description=about, descriptionsource="local")
    return page


def wikipedia(*pages: dict[str, Any], leads: dict[str, str] | None = None) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """An answer for ``FakeNet.on``: what Wikipedia says about the titles a request asks for.
    These articles, and a missing page for any other title. As the real one does, it writes a
    title's first letter large ("central park" is "Central park" to it) and follows ``leads``:
    titles that lead on to another article ("LA" to "Los Angeles")."""
    known = {page["title"]: page for page in pages}

    def answer(request: dict[str, Any]) -> dict[str, Any]:
        normalized, redirects, found = [], [], {}
        for asked in request["query"].get("titles", "").split("|"):
            name = asked[:1].upper() + asked[1:]
            if name != asked:
                normalized.append({"fromencoded": False, "from": asked, "to": name})
            title = (leads or {}).get(name, name)
            if title != name:
                redirects.append({"from": name, "to": title})
            found[title] = known.get(title, {"ns": 0, "title": title, "missing": True})
        query: dict[str, Any] = {"pages": list(found.values())}
        if normalized:
            query["normalized"] = normalized
        if redirects:
            query["redirects"] = redirects
        return {"batchcomplete": True, "query": query}

    return answer


# What the five services that tell where an internet address is send (203.0.113.7 is an address
# reserved for examples).
IP_ANSWERS: dict[str, dict[str, Any]] = {
    "ipwho.is": {"ip": "203.0.113.7", "success": True, "type": "IPv4", "continent": "North America",
                 "country": "United States", "country_code": "US", "region": "Illinois", "region_code": "IL",
                 "city": "Chicago", "latitude": 41.8781136, "longitude": -87.6297982, "postal": "60601",
                 "connection": {"asn": 64500, "org": "Example Net", "isp": "Example Net"},
                 "timezone": {"id": "America/Chicago", "abbr": "CST", "is_dst": False, "offset": -21600, "utc": "-06:00"}},
    "get.geojs.io": {"ip": "203.0.113.7", "city": "Chicago", "region": "Illinois", "country": "United States",
                     "country_code": "US", "country_code3": "USA", "continent_code": "NA", "latitude": "41.8781",
                     "longitude": "-87.6298", "timezone": "America/Chicago", "organization_name": "Example Net"},
    "api.ipapi.is": {"ip": "203.0.113.7", "is_vpn": False,
                     "location": {"country": "United States", "country_code": "US", "state": "Illinois",
                                  "city": "Chicago", "latitude": 41.8781, "longitude": -87.6298, "zip": "60601",
                                  "timezone": "America/Chicago"}},
    "ifconfig.co": {"ip": "203.0.113.7", "country": "United States", "country_iso": "US", "region_name": "Illinois",
                    "region_code": "IL", "zip_code": "60601", "city": "Chicago", "latitude": 41.8781,
                    "longitude": -87.6298, "time_zone": "America/Chicago", "asn": "AS64500"},
    "ipinfo.io": {"ip": "203.0.113.7", "city": "Chicago", "region": "Illinois", "country": "US",
                  "loc": "41.8781,-87.6298", "org": "AS64500 Example Net", "postal": "60601",
                  "timezone": "America/Chicago"},
}
IP_ADDRESSES = {"ipwho.is": "https://ipwho.is/", "get.geojs.io": "https://get.geojs.io/v1/ip/geo.json",
                "api.ipapi.is": "https://api.ipapi.is/", "ifconfig.co": "https://ifconfig.co/json",
                "ipinfo.io": "https://ipinfo.io/json"}


def offline(_request: Any = None) -> Any:
    """An answer for ``FakeNet.on``: nothing can be reached (the PC is not connected)."""
    raise aiohttp.ConnectionTimeoutError()


# ---------------------------------------------------------------------------
# The weather
# ---------------------------------------------------------------------------

_SKY = (3, 71, 73, 2, 0, 61, 95, 45, 1, 80)  # WMO codes, a day each


def om_forecast(*, days: int = 5, start: str = "2026-12-20", tz: str = "America/Chicago", offset: int = -21600,
                **current: Any) -> dict[str, Any]:
    """Open-Meteo's forecast answer as Oracle asks for it (metric, ``timezone=auto``, 24 hours):
    a cold, cloudy afternoon with snow on the way. ``current`` overrides values of "now"."""
    first = date.fromisoformat(start)
    dates = [(first + timedelta(days=d)).isoformat() for d in range(max(2, days))]
    begin = datetime.fromisoformat(f"{start}T16:00")
    hours = [(begin + timedelta(hours=h)).isoformat(timespec="minutes") for h in range(24)]
    return {
        "latitude": 41.88, "longitude": -87.63, "generationtime_ms": 0.3, "utc_offset_seconds": offset,
        "timezone": tz, "timezone_abbreviation": "GMT-6", "elevation": 180.0,
        "current_units": {"time": "iso8601", "interval": "seconds", "temperature_2m": "°C",
                          "apparent_temperature": "°C", "relative_humidity_2m": "%", "is_day": "",
                          "precipitation": "mm", "weather_code": "wmo code", "wind_speed_10m": "km/h",
                          "wind_direction_10m": "°", "wind_gusts_10m": "km/h"},
        "current": {"time": f"{start}T16:30", "interval": 900, "temperature_2m": -2.4, "apparent_temperature": -8.1,
                    "relative_humidity_2m": 71, "is_day": 0, "precipitation": 0.0, "weather_code": 3,
                    "wind_speed_10m": 18.4, "wind_direction_10m": 290, "wind_gusts_10m": 35.6, **current},
        "hourly_units": {"time": "iso8601", "temperature_2m": "°C", "precipitation_probability": "%",
                         "precipitation": "mm", "weather_code": "wmo code"},
        "hourly": {"time": hours, "temperature_2m": [round(-2.0 - h * 0.25, 2) for h in range(24)],
                   "precipitation_probability": [h * 3 for h in range(24)],
                   "precipitation": [0.0] * 12 + [0.4] * 12, "weather_code": [3] * 12 + [71] * 12},
        "daily_units": {"time": "iso8601", "weather_code": "wmo code", "temperature_2m_max": "°C",
                        "temperature_2m_min": "°C", "precipitation_sum": "mm", "precipitation_probability_max": "%",
                        "snowfall_sum": "cm", "wind_speed_10m_max": "km/h", "wind_gusts_10m_max": "km/h",
                        "sunrise": "iso8601", "sunset": "iso8601", "uv_index_max": ""},
        "daily": {"time": dates, "weather_code": [_SKY[d % 10] for d in range(len(dates))],
                  "temperature_2m_max": [1.0 + d for d in range(len(dates))],
                  "temperature_2m_min": [-6.0 + d for d in range(len(dates))],
                  "precipitation_sum": [(0.0, 2.4, 6.1)[d % 3] for d in range(len(dates))],
                  "precipitation_probability_max": [(10, 60, 85)[d % 3] for d in range(len(dates))],
                  "snowfall_sum": [(0.0, 1.7, 4.3)[d % 3] for d in range(len(dates))],
                  "wind_speed_10m_max": [24.0 + d for d in range(len(dates))],
                  "wind_gusts_10m_max": [48.0 + d for d in range(len(dates))],
                  "sunrise": [f"{d}T07:14" for d in dates], "sunset": [f"{d}T16:22" for d in dates],
                  "uv_index_max": [1.2] * len(dates)},
    }


OM_AIR = {"latitude": 41.9, "longitude": -87.6, "utc_offset_seconds": -21600, "timezone": "America/Chicago",
          "current_units": {"time": "iso8601", "interval": "seconds", "us_aqi": "USAQI", "european_aqi": "EAQI",
                            "pm2_5": "μg/m³"},
          "current": {"time": "2026-12-20T16:00", "interval": 3600, "us_aqi": 42, "european_aqi": 18, "pm2_5": 7.3}}

NWS_POINT = {"properties": {"gridId": "LOT", "gridX": 76, "gridY": 73,
                            "forecast": "https://api.weather.gov/gridpoints/LOT/76,73/forecast",
                            "forecastHourly": "https://api.weather.gov/gridpoints/LOT/76,73/forecast/hourly",
                            "timeZone": "America/Chicago"}}


def nws_period(name: str, start: str, daytime: bool, temperature: int, words: str, *, pop: int | None = None,
               wind: str = "10 mph", direction: str = "W", **more: Any) -> dict[str, Any]:
    """One period of a National Weather Service forecast (Fahrenheit and miles, as it sends them)."""
    return {"number": 1, "name": name, "startTime": start, "isDaytime": daytime, "temperature": temperature,
            "temperatureUnit": "F", "probabilityOfPrecipitation": {"unitCode": "wmoUnit:percent", "value": pop},
            "windSpeed": wind, "windDirection": direction, "shortForecast": words, "detailedForecast": words + ".",
            **more}


NWS_FORECAST = {"properties": {"units": "us", "periods": [
    nws_period("Tonight", "2026-12-20T18:00:00-06:00", False, 24, "Mostly Cloudy", pop=20, wind="10 to 15 mph"),
    nws_period("Monday", "2026-12-21T06:00:00-06:00", True, 33, "Chance Snow", pop=40, wind="5 to 10 mph"),
    nws_period("Monday Night", "2026-12-21T18:00:00-06:00", False, 21, "Partly Cloudy"),
    nws_period("Tuesday", "2026-12-22T06:00:00-06:00", True, 30, "Sunny", pop=0, wind="5 mph"),
]}}
NWS_HOURLY = {"properties": {"periods": [
    nws_period("", f"2026-12-{20 + (16 + h) // 24:02d}T{(16 + h) % 24:02d}:00:00-06:00", (16 + h) % 24 in range(7, 17),
               27 - h // 4, "Mostly Cloudy" if h < 12 else "Chance Snow", pop=h * 2, wind="15 mph", direction="WNW",
               relativeHumidity={"unitCode": "wmoUnit:percent", "value": 71})
    for h in range(30)]}}


def nws_alert(event: str, severity: str = "Moderate", **props: Any) -> dict[str, Any]:
    """One feature of the National Weather Service's ``alerts/active`` answer."""
    return {"type": "Feature", "properties": {
        "status": "Actual", "messageType": "Alert", "event": event, "severity": severity,
        "headline": f"{event} issued December 20 at 3:12PM CST until December 21 at 6:00AM CST by NWS Chicago IL",
        "areaDesc": "Cook; DuPage", "ends": "2026-12-21T06:00:00-06:00", "expires": "2026-12-20T23:15:00-06:00",
        "description": f"* WHAT...Snow expected. Total accumulations of 2 to 4 inches.\n\n* WHERE...Cook and DuPage "
                       f"Counties.\n\n* WHEN...Until 6 AM CST Monday.\n\n* IMPACTS...Plan on slippery roads ({event}).",
        **props}}


def weather_web(*, days: int = 5, alerts: list[dict] | None = None) -> FakeNet:
    """An internet where the weather services answer for Chicago."""
    return (FakeNet().on("https://api.open-meteo.com/v1/forecast", om_forecast(days=days))
            .on("https://air-quality-api.open-meteo.com/v1/air-quality", OM_AIR)
            .on("https://api.weather.gov/alerts/active", {"type": "FeatureCollection", "features": alerts or []})
            .on("https://api.weather.gov/points/", NWS_POINT)
            .on("https://api.weather.gov/gridpoints/LOT/76,73/forecast", NWS_FORECAST)
            .on("https://api.weather.gov/gridpoints/LOT/76,73/forecast/hourly", NWS_HOURLY))


# ---------------------------------------------------------------------------
# Places nearby and routes
# ---------------------------------------------------------------------------


def osm_poi(name: str, lat: float, lon: float, *, sort: str = "cafe", category: str = "amenity", ref: int = 1001,
            osm_type: str = "node", road: str = "", number: str = "", address: dict[str, str] | None = None,
            **extratags: str) -> dict[str, Any]:
    """A row of Nominatim's search for places (``extratags=1``): a cafe in Chicago unless told otherwise.
    ``extratags`` take ``opening_hours``, ``phone``, ``website``, ``cuisine``, ``brand`` (``contact_phone`` for
    ``contact:phone``; a tag with a colon goes in as ``**{"diet:vegan": "yes"}``). ``address`` adds to or
    replaces the parts of the address."""
    parts = {"amenity": name, "city": "Chicago", "state": "Illinois", "postcode": "60601",
             "country": "United States", "country_code": "us"}
    if road:
        parts["road"] = road
    if number:
        parts["house_number"] = number
    parts.update(address or {})
    return {"place_id": ref, "osm_type": osm_type, "osm_id": ref, "lat": f"{lat:.7f}", "lon": f"{lon:.7f}",
            "category": category, "type": sort, "place_rank": 30, "importance": 0.0001, "addresstype": category,
            "name": name, "display_name": f"{name}, Chicago, Illinois, United States", "address": parts,
            "extratags": {key.replace("contact_", "contact:"): value for key, value in extratags.items()}}


def photon_poi(name: str, lat: float, lon: float, *, value: str = "cafe", key: str = "amenity", ref: int = 1001,
               osm_type: str = "N", **props: Any) -> dict[str, Any]:
    """A feature of Photon's search for places."""
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"osm_type": osm_type, "osm_id": ref, "osm_key": key, "osm_value": value, "type": "house",
                           "name": name, "city": "Chicago", "state": "Illinois", "country": "United States",
                           "countrycode": "US", **props}}


def osrm_step(sort: str, modifier: str = "", name: str = "", metres: float = 100.0, **more: Any) -> dict[str, Any]:
    """One step of an OSRM route (``steps=true``). ``more`` takes ``ref``, ``destinations`` and the
    maneuver's ``exit`` and ``bearing_after``."""
    maneuver: dict[str, Any] = {"type": sort, "location": [-87.63, 41.88], "bearing_before": 0, "bearing_after": 0}
    if modifier:
        maneuver["modifier"] = modifier
    for key in ("exit", "bearing_after"):
        if key in more:
            maneuver[key] = more.pop(key)
    return {"distance": metres, "duration": metres / 10.0, "name": name, "mode": "driving", "weight": 1.0,
            "maneuver": maneuver, "intersections": [], **more}


def osrm_route(steps: list[dict[str, Any]], *, metres: float = 9_100.0, seconds: float = 840.0,
               summary: str = "North Clark Street, West Addison Street") -> dict[str, Any]:
    """An OSRM answer with one route of one leg."""
    return {"code": "Ok", "routes": [{"distance": metres, "duration": seconds, "weight_name": "routability",
                                      "weight": seconds, "legs": [{"summary": summary, "distance": metres,
                                                                   "duration": seconds, "weight": seconds,
                                                                   "steps": steps}]}],
            "waypoints": [{"name": "North Clark Street", "location": [-87.63, 41.88], "distance": 2.0, "hint": "x"},
                          {"name": "West Addison Street", "location": [-87.66, 41.95], "distance": 4.0, "hint": "y"}]}


def polyline(points: list[tuple[float, float]], precision: int = 6) -> dict[str, Any]:
    """A line as Transitous writes it (Google's "encoded polyline")."""
    letters: list[str] = []
    last = [0, 0]
    for point in points:
        for axis, part in enumerate(point):
            value = round(part * 10**precision)
            step, last[axis] = value - last[axis], value
            step = ~(step << 1) if step < 0 else step << 1
            while step >= 32:
                letters.append(chr((32 | (step & 31)) + 63))
                step >>= 5
            letters.append(chr(step + 63))
    return {"points": "".join(letters), "precision": precision, "length": len(points)}


def direct_way(pieces: list[tuple[str, float, float]], *, mode: str = "WALK", seconds: float = 0,
               start: tuple[float, float] = CHICAGO) -> dict[str, Any]:
    """Transitous's answer for a way without a timetable (``directModes``). ``pieces``: the name of
    the street ("" for a path), its metres and the direction it leads in, in degrees."""
    steps, (lat, lon) = [], start
    for name, metres, way in pieces:
        north, east = metres * math.cos(math.radians(way)), metres * math.sin(math.radians(way))
        end = (lat + north / 111_195, lon + east / (111_195 * math.cos(math.radians(lat))))
        steps.append({"relativeDirection": "CONTINUE", "distance": metres, "fromLevel": 0.0, "toLevel": 0.0,
                      "osmWay": 1, "polyline": polyline([(lat, lon), end]), "streetName": name, "exit": "",
                      "stayOn": False, "area": False, "toll": False, "elevationUp": 0, "elevationDown": 0})
        lat, lon = end
    far = float(sum(metres for _name, metres, _way in pieces))
    took = round(seconds or far / 1.2)
    leg = {"mode": mode, "from": {"name": "START"}, "to": {"name": "END"}, "duration": took, "distance": far,
           "legGeometry": polyline([start, (lat, lon)]), "steps": steps}
    return {"requestParameters": {}, "debugOutput": {}, "from": {"name": "START"}, "to": {"name": "END"},
            "direct": [{"duration": took, "transfers": 0, "legs": [leg]}], "itineraries": [], "previousPageCursor": "",
            "nextPageCursor": ""}


# ---------------------------------------------------------------------------
# Money
# ---------------------------------------------------------------------------

FRANKFURTER_USD = {"amount": 1.0, "base": "USD", "date": "2026-12-18", "rates": {"EUR": 0.93423}}
ER_API_USD = {"result": "success", "provider": "https://www.exchangerate-api.com",
              "time_last_update_unix": 1797724951, "time_last_update_utc": "Fri, 18 Dec 2026 00:02:31 +0000",
              "base_code": "USD", "rates": {"USD": 1, "EUR": 0.9342, "VND": 25410.5}}
COINBASE_BTC = {"data": {"currency": "BTC", "rates": {"USD": "95000.5", "EUR": "88752.1", "ETH": "27.4"}}}
COINBASE_STATS = {"open": "97132.96", "high": "97383.04", "low": "95810.35", "last": "95995.42",
                  "volume": "6173.81392762", "volume_30day": "588497.19794241"}
YAHOO_UNKNOWN = (404, {"chart": {"result": None, "error": {"code": "Not Found",
                                                           "description": "No data found, symbol may be delisted"}}})


def yahoo_chart(symbol: str = "AAPL", price: float = 254.49,
                closes: tuple[float | None, ...] = (248.13, 253.48, 248.05, 249.79, 254.49),
                **meta: Any) -> dict[str, Any]:
    """Yahoo Finance's chart answer (``interval=1d&range=5d``) with made-up prices."""
    return {"chart": {"result": [{
        "meta": {"currency": "USD", "symbol": symbol, "exchangeName": "NMS", "fullExchangeName": "NasdaqGS",
                 "instrumentType": "EQUITY", "firstTradeDate": 345479400, "regularMarketTime": 1797627601,
                 "hasPrePostMarketData": True, "gmtoffset": -18000, "timezone": "EST",
                 "exchangeTimezoneName": "America/New_York", "regularMarketPrice": price, "fiftyTwoWeekHigh": 260.1,
                 "fiftyTwoWeekLow": 164.08, "regularMarketDayHigh": 255.0, "regularMarketDayLow": 249.8,
                 "regularMarketVolume": 47495267, "longName": "Apple Inc.", "shortName": "Apple Inc.",
                 "chartPreviousClose": 247.77, "priceHint": 2, "dataGranularity": "1d", "range": "5d", **meta},
        "timestamp": [1797258600 + 86400 * i for i in range(len(closes))],
        "indicators": {"quote": [{"close": list(closes), "open": list(closes), "high": list(closes),
                                  "low": list(closes), "volume": [1] * len(closes)}],
                       "adjclose": [{"adjclose": list(closes)}]}}], "error": None}}


def yahoo_search(*found: tuple[str, str]) -> dict[str, Any]:
    """Yahoo Finance's symbol search answer: (symbol, kind) pairs, the best match first."""
    return {"explains": [], "count": len(found), "news": [], "lists": [],
            "quotes": [{"exchange": "NMS", "shortname": f"{symbol} Corp", "quoteType": kind, "symbol": symbol,
                        "index": "quotes", "score": 100.0 - i, "isYahooFinance": True}
                       for i, (symbol, kind) in enumerate(found)]}


# ---------------------------------------------------------------------------
# Sports
# ---------------------------------------------------------------------------

ESPN = "https://site.api.espn.com/apis/site/v2/sports/"
_STATES = {
    "pre": {"id": "1", "name": "STATUS_SCHEDULED", "state": "pre", "completed": False, "description": "Scheduled",
            "detail": "Sun, December 20th at 8:20 PM EST", "shortDetail": "12/20 - 8:20 PM EST"},
    "in": {"id": "2", "name": "STATUS_IN_PROGRESS", "state": "in", "completed": False, "description": "In Progress",
           "detail": "3:41 - 2nd Quarter", "shortDetail": "3:41 - 2nd"},
    "post": {"id": "3", "name": "STATUS_FINAL", "state": "post", "completed": True, "description": "Final",
             "detail": "Final", "shortDetail": "Final"},
}


def espn_team(ident: int, location: str, name: str, abbr: str, **more: Any) -> dict[str, Any]:
    """A team as ESPN describes it (in a list of teams, and inside a game)."""
    return {"id": str(ident), "uid": f"s:20~l:28~t:{ident}", "slug": f"{location}-{name}".lower().replace(" ", "-"),
            "abbreviation": abbr, "displayName": f"{location} {name}", "shortDisplayName": name, "name": name,
            "nickname": name, "location": location, "isActive": True, **more}


BEARS = espn_team(3, "Chicago", "Bears", "CHI")
BILLS = espn_team(2, "Buffalo", "Bills", "BUF")
PACKERS = espn_team(9, "Green Bay", "Packers", "GB")
LIONS = espn_team(8, "Detroit", "Lions", "DET")


def espn_event(ident: int, away: dict[str, Any], home: dict[str, Any], start: str, state: str = "pre", *,
               score: tuple[Any, Any] = ("", ""), records: tuple[str, str] = ("", ""), detail: str = "",
               tv: str = "", note: str = "", **more: Any) -> dict[str, Any]:
    """One game of ESPN's scoreboard or of a team's schedule (``score`` and ``records`` are the
    away side's, then the home side's). ``more`` changes the event itself."""
    status = dict(_STATES[state])
    if detail:
        status.update(detail=detail, shortDetail=detail)
    sides = []
    for team, where, points, record, won in ((home, "home", score[1], records[1], None),
                                             (away, "away", score[0], records[0], None)):
        side: dict[str, Any] = {"id": team["id"], "uid": team["uid"], "type": "team", "homeAway": where,
                                "team": {key: team[key] for key in ("id", "location", "name", "abbreviation",
                                                                    "displayName", "shortDisplayName")},
                                "score": points}
        if state == "post" and all(str(n).isdigit() for n in score):
            won = int(points) == max(int(n) for n in score) and score[0] != score[1]
            side["winner"] = won
        if record:
            side["records"] = [{"name": "overall", "abbreviation": "Game", "type": "total", "summary": record},
                               {"name": "Home", "type": "home", "summary": "9-9"}]
        sides.append(side)
    competition: dict[str, Any] = {
        "id": str(ident), "date": start, "timeValid": True, "neutralSite": False,
        "venue": {"id": "1", "fullName": f"{home['location']} Stadium",
                  "address": {"city": home["location"], "state": "NY", "country": "USA"}},
        "competitors": sides, "notes": [{"type": "event", "headline": note}] if note else [],
        "status": {"clock": 0.0, "displayClock": "0:00", "period": 0, "type": status}}
    if tv:
        competition["broadcast"] = tv
        competition["broadcasts"] = [{"market": "national", "names": tv.split("/")},
                                     {"market": "home", "names": ["Local 9"]}]
    return {"id": str(ident), "uid": f"s:20~l:28~e:{ident}", "date": start,
            "name": f"{away['displayName']} at {home['displayName']}",
            "shortName": f"{away['abbreviation']} @ {home['abbreviation']}", "week": {"number": 15, "text": "Week 15"},
            "competitions": [competition], "status": {"clock": 0.0, "displayClock": "0:00", "period": 0,
                                                      "type": status}, **more}


def espn_board(events: list[dict[str, Any]], *, week: int | None = 15, day: str = "",
               calendar: tuple[str, ...] = (), part: int = 2) -> dict[str, Any]:
    """ESPN's scoreboard answer. ``part`` is the part of the season as ESPN numbers it: 1 the
    preseason, 2 the regular season, 3 the postseason."""
    out: dict[str, Any] = {"leagues": [{"id": "28", "name": "National Football League", "abbreviation": "NFL",
                                        "slug": "nfl", "calendar": list(calendar)}],
                           "season": {"type": part, "year": 2026}, "events": events}
    if week is not None:
        out["week"] = {"number": week}
    if day:
        out["day"] = {"date": day}
    return out


def espn_teams(*teams: dict[str, Any]) -> dict[str, Any]:
    """ESPN's list of a league's teams."""
    return {"sports": [{"id": "20", "name": "Football", "slug": "football",
                        "leagues": [{"id": "28", "name": "National Football League", "abbreviation": "NFL",
                                     "teams": [{"team": team} for team in teams]}]}]}


def espn_standings(groups: dict[str, list[tuple[str, dict[str, str]]]], *, name: str = "National Football League") \
        -> dict[str, Any]:
    """ESPN's standings answer: the league, a child for each group, a row for each team."""
    return {"uid": "s:20~l:28", "id": "28", "name": name, "abbreviation": "NFL", "children": [
        {"name": group, "abbreviation": group[:3], "standings": {"name": "overall", "entries": [
            {"team": {"id": str(i), "displayName": team, "abbreviation": team[:3].upper()},
             "stats": [{"name": key, "displayName": key.title(), "type": key, "value": 0.0, "displayValue": shown}
                       for key, shown in stats.items()]}
            for i, (team, stats) in enumerate(rows, 1)]}}
        for group, rows in groups.items()]}


# -- news feeds --------------------------------------------------------------------

BING_NEWS = "https://www.bing.com/news/search"
GOOGLE_NEWS = "https://news.google.com/rss"
GOOGLE_NEWS_SEARCH = "https://news.google.com/rss/search"
GOOGLE_NEWS_SECTION = "https://news.google.com/rss/headlines/section/topic/"
NEWS_DAY = "Sun, 20 Dec 2026 12:27:00 GMT"


def bing_item(title: str, url: str, *, source: str = "Example News", text: str = "", when: str = NEWS_DAY) -> str:
    """One article as Bing News' feed writes it: the article's address inside Bing's click
    address, the publisher in ``<News:Source>``."""
    inside = re.sub("%[0-9A-F]{2}", lambda escaped: escaped.group().lower(), quote(url, safe=""))
    click = "http://www.bing.com/news/apiclick.aspx?ref=FexRss&aid=&tid=0123456789abcdef" \
        + (f"&url={inside}&c=1234567890&mkt=en-us" if url else "")
    return (f"<item><title>{escape(title)}</title><link>{escape(click)}</link>"
            f"<description>{escape(text)}</description><pubDate>{escape(when)}</pubDate>"
            + (f"<News:Source>{escape(source)}</News:Source>" if source else "")
            + "<News:Image>http://www.bing.com/th?id=OVFT.x&amp;pid=News</News:Image></item>")


def google_item(title: str, *, source: str = "Example News", site: str = "https://news.example.com",
                ident: str = "CBMiAAAA", when: str = NEWS_DAY, link: str = "") -> str:
    """One article as Google News' feed writes it: the publisher at the end of the title and in
    ``<source>``, and Google's own forwarding address as the link."""
    link = link or f"https://news.google.com/rss/articles/{ident}?oc=5"
    shown = f"{title} - {source}" if source else title
    listing = (f'<ol><li><a href="{link}" target="_blank">{title}</a>&nbsp;&nbsp;<font color="#6f6f6f">{source}'
               "</font></li></ol>")
    return (f"<item><title>{escape(shown)}</title><link>{escape(link)}</link>"
            f'<guid isPermaLink="false">{escape(ident)}</guid><pubDate>{escape(when)}</pubDate>'
            f"<description>{escape(listing)}</description>"
            + (f'<source url="{escape(site)}">{escape(source)}</source>' if source else "") + "</item>")


def bing_feed(*items: str, words: str = "example") -> bytes:
    return ('<?xml version="1.0" encoding="utf-8" ?><rss version="2.0" xmlns:News="https://www.bing.com/news/search'
            f'?q={escape(words)}&amp;format=rss"><channel><title>{escape(words)} - BingNews</title>'
            "<link>https://www.bing.com/news/search?format=rss</link><description>Search results</description>"
            "<image><url>http://www.bing.com/rsslogo.gif</url><title>x</title><link>https://www.bing.com/</link>"
            f"</image>{''.join(items)}</channel></rss>").encode()


def bing_card(title: str, url: str, *, source: str = "Example News", age: str = "15h") -> str:
    """One article as Bing News' own page writes it (what it sends in place of its feed for words
    that name one of its sections): a card that carries the headline, the article's address and
    the publisher as attributes, with the article's age as a label inside."""
    name, link, by = html_escape(title, quote=True), html_escape(url, quote=True), html_escape(source, quote=True)
    label = (f'<span tabindex="0" aria-label="{html_escape(age, quote=True)}"><div class="ns_sc_tm" aria-hidden="true">'
             f"{escape(age)}</div></span>") if age else ""
    return (f'<div class="news-card newsitem cardcommon nosnip"\n            url="{link}" data-priority="" '
            f'data-url="{link}" data-iid="" data-tid="0123456789abcdef" data-title="{name}" data-author="{by}"\n'
            f'            title="{name}"><div class="news-card-body card-with-cluster"><div class="image right">'
            f'<a tabindex="-1" aria-hidden="true" target="_blank" class="imagelink" href="{link}"><img tabindex="-1" '
            'role="presentation" width="128" height="128" class="rms_img" loading="lazy" src="/th?id=ONUT.x&pid=News" />'
            '<div class="citm_label row"></div></a></div><div class="caption"><div class="t_s"><div class="t_t">'
            '<div class="source set_top"><a aria-label="Search news from a publisher" '
            'href="/news/search?q=site%3anews.example.com&amp;FORM=NWBCLM"><div class="publogo" aria-hidden="true">'
            f'<img width="16" height="16" class="rms_img" src="https://www.bing.com/th?id=ODF.x&pid=news" /></div>{by}</a>'
            f'<span><span class="news-separator"></span></span>{label}</div><a target="_blank" class="title" '
            f'data-author="{by}" href="{link}">{escape(title)}</a></div></div></div></div></div>')


def bing_page(*cards: str, words: str = "business news") -> bytes:
    """Bing News' page of a section, as a program gets it: it starts with a script, has no
    DOCTYPE, and after the articles come cards of other kinds that also carry a title."""
    asked = html_escape(words.replace(" ", "+"), quote=True)
    return ('<script type="text/javascript" nonce="bm9uY2U=" >"use strict";//<![CDATA[\r\n_G.BCT=new Date;\r\n'
            "//]]></script><style type=\"text/css\">html{--vgm:6px}</style>"
            f'<div class="newscontainer" data-rss="/news/search?q={asked}&amp;format=rss&amp;form=NWRFSH">'
            '<a href="/news/search?q=Business&amp;nvaug=%5bNewsVertical+Category%3d%22rt_Business%22%5d&amp;'
            'FORM=NSBABR">Business</a>'
            + "".join(f'<div class="vnext-item SingleArticle">{card}</div>' for card in cards)
            + '<div class="rns_card vnext-card" data-title="A card of another kind" data-url="">'
            '<span tabindex="0" aria-label="3d">3d</span></div>'
            '<div class="rms_iac" data-title="Not an article" data-class="rms_img"></div></div>').encode()


def bing_home_card(title: str, url: str, *, source: str = "Example News", age: str = "1h", text: str = "") -> str:
    """One article as Bing News' home page writes it (what it sends in place of its feed for
    "top stories" and "headlines"): a link to the article itself, and inside it a picture, the
    publisher with the article's age after a dot, the headline and, on some cards, a sentence of
    the article."""
    name, link, by = html_escape(title, quote=True), html_escape(url, quote=True), html_escape(source, quote=True)
    dated = f'<span class="b_secondaryText">&nbsp;&#0183;&#32;{escape(age)}</span>' if age else ""
    logo = ('<div class="rms_iac" style="height:16px;line-height:16px;width:16px;" '
            f'data-title="{by}" data-width="16" data-height="16" data-data-priority="2" data-class="pubimg rms_img" '
            'data-src="https://www.bing.com/th?id=ODF.x&amp;pid=news&amp;w=16&amp;h=16"></div>')
    cite = f'<cite title="{by}"><span class="na_footer_name">{escape(source)}</span>{dated}</cite>'
    sentence = f'<div class="news_snpt" title="{html_escape(text, quote=True)}">{escape(text)}</div>' if text else ""
    return (f'<a class="news_fbwcard wimg{"" if text else " nosnp"}" target="_blank" href="{link}" '
            'h="ID=news,5001.1"><div class="citm_img" tabindex="-1"><div class="citm_img_inner">'
            f'<img title="{name}" width="300" height="200" src="/th?id=OVFT.x&amp;pid=News"/></div></div>'
            '<div class="citm_cap"><div class="citm_t"><div class="news_footer ns_pub_area morespace">'
            f'<div class="publogo nowrap" data-priority="2">{logo}{cite if source or age else ""}</div></div>'
            f'<div class="na_t news_title" tabindex="-1" title="{name}">{escape(title)}</div></div>{sentence}'
            '<div class="news_eae_container b_hide VNextCard" data-src="/news/eae?x=1" data-iid="" '
            'data-type="VNextCard"\n        data-source="VERPBrowse"></div></div></a>')


def bing_home_page(*cards: str, listed: tuple[str, ...] = ()) -> bytes:
    """Bing News' home page, as a program gets it: the first articles two to a slide in a row of
    slides, the ``listed`` ones below, each in a wrapper that carries the headline again. The
    styles and a script around them name the section pages' cards without holding one."""
    slides = "".join('<div class="slide" data-dataurl data-rinterval data-appns="news" data-k="5258.1"  data-tag '
                     f'style tabindex data-mini role="listitem"><div class="news-hl-col">{"".join(cards[at:at + 2])}'
                     "</div></div>" for at in range(0, len(cards), 2))
    below = "".join('<div class="rns_card vnext-card"\n            url="https://news.example.com/again" '
                    'data-priority="2" data-title="The headline once more"><div class="na_card_wrp rns_card_wrp" '
                    f'data-priority="">{card}</div></div>' for card in listed)
    return ('<script type="text/javascript" nonce="bm9uY2U=" >"use strict";//<![CDATA[\r\n_G.BCT=new Date;\r\n'
            '//]]></script><style type="text/css">.news-card{margin:0}.news-card .title{color:#111}'
            ".news_fbwcard{display:block}</style>"
            '<div class="b_slidesContainer"><div class="b_viewport"><div class="b_slidebar" role="list" '
            f'aria-label="Top stories">{slides}</div></div></div>{below}'
            '<h2 class=" feed-main-title more-newsTitle b_hide">More news</h2><div class="mainfeed"></div>'
            '<div class="news_nomore b_hide"></div>'
            '<script type="text/javascript">var cards=document.querySelectorAll(".news-card");</script>'
            '<footer class="b_footer"><div><ul><li><a href="/privacy">Privacy</a></li></ul></div></footer>'
            "</body></html>").encode()


def google_feed(*items: str, title: str = "Top stories - Google News") -> bytes:
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><rss version="2.0" '
            'xmlns:media="http://search.yahoo.com/mrss/"><channel><generator>NFE/5.0</generator>'
            f"<title>{escape(title)}</title><link>https://news.google.com/?hl=en-US&amp;gl=US&amp;ceid=US:en</link>"
            "<language>en-US</language><lastBuildDate>Sun, 20 Dec 2026 22:38:45 GMT</lastBuildDate>"
            f"{''.join(items)}</channel></rss>").encode()


# ---------------------------------------------------------------------------
# Stand-ins for the services themselves (for the tests of the tools)
# ---------------------------------------------------------------------------


def _give(answer: Any, *args: Any) -> Any:
    if callable(answer):
        answer = answer(*args)
    if isinstance(answer, BaseException):
        raise answer
    return answer


class LiveWorld:
    """What ``oracle.tools.live`` sees as ``oracle.live.Live``: every service answers what the
    test put there (a value, an exception to raise, or a callable of the call's arguments) and
    ``asked`` keeps every call."""

    def __init__(self) -> None:
        self.geo = SimpleNamespace(geocode=self._geocode, timezone_of=self._timezone_of, namesakes=self._namesakes)
        self.weather = SimpleNamespace(weather=self._weather)
        self.maps = SimpleNamespace(nearby=self._nearby, route=self._route, on_land=self._on_land,
                                    terminals=self._terminals)
        self.transit = SimpleNamespace(plan=self._plan)
        self.money = SimpleNamespace(rate=self._rate, quote=self._quote)
        self.sports = SimpleNamespace(scores=self._scores, standings=self._standings, team=self._team)
        self.news = SimpleNamespace(headlines=self._headlines)
        self.places: dict[str, Any] = {}  # geocode: the words, lower case -> a Place (anything else: not found)
        self.zone_names: dict[str, str] = {}  # timezone_of: a place's name -> the zone's name
        self.same_name: dict[str, list[Any]] = {}  # namesakes: the words, lower case -> the other towns of that name
        self.forecast: Any = None
        self.spots: Any = None
        self.halls: Any = []  # terminals: those of every airport, the one a way leads to first
        self.way: Any = None
        self.land: Any = None  # on_land: the way to tell instead (None: the one with the ferry, as it is)
        self.trips: Any = []
        self.rates: Any = None
        self.quotes: dict[str, Any] = {}  # quote: the words, lower case -> a Quote (anything else: not found)
        self.board: Any = None
        self.table: Any = None
        self.report: Any = None
        self.feed: Any = None
        self.asked: list[tuple[Any, ...]] = []

    def calls(self, name: str) -> list[tuple[Any, ...]]:
        """What this method was asked, without its name."""
        return [call[1:] for call in self.asked if call[0] == name]

    async def _geocode(self, words: str, *, near: Any = None, country: str = "") -> Any:
        self.asked.append(("geocode", words, near, country))
        key = " ".join(str(words).lower().split())
        if key not in self.places:
            raise LiveError("notfound", "open-meteo")
        return _give(self.places[key])

    async def _timezone_of(self, place: Any) -> str:
        self.asked.append(("timezone_of", place))
        return _give(self.zone_names.get(place.name, ""))

    async def _namesakes(self, words: str, place: Any, near: Any) -> list[Any]:
        self.asked.append(("namesakes", words, place, near))
        return self.same_name.get(" ".join(str(words).lower().split()), [])

    async def _weather(self, place: Any, *, days: int = 5) -> Any:
        self.asked.append(("weather", place, days))
        return _give(self.forecast, place, days)

    async def _nearby(self, what: str, centre: Any, limit: int = 8) -> Any:
        self.asked.append(("nearby", what, centre, limit))
        return _give(self.spots, what, centre)

    async def _terminals(self, airport: Any) -> Any:
        self.asked.append(("terminals", airport))
        return _give(self.halls, airport)

    async def _route(self, origin: Any, destination: Any, mode: str) -> Any:
        self.asked.append(("route", origin, destination, mode))
        return _give(self.way, origin, destination, mode)

    async def _on_land(self, route: Any, origin: Any, destination: Any) -> Any:
        self.asked.append(("on_land", route, origin, destination))
        return route if self.land is None else _give(self.land, route, origin, destination)

    async def _plan(self, origin: Any, destination: Any, when: Any = None, *, arrive: bool = False) -> Any:
        self.asked.append(("transit", origin, destination, when, arrive))
        return _give(self.trips, origin, destination, when)

    async def _rate(self, base: str, quote: str) -> Any:
        self.asked.append(("rate", base, quote))
        return _give(self.rates, base, quote)

    async def _quote(self, words: str) -> Any:
        self.asked.append(("quote", words))
        key = " ".join(str(words).lower().split())
        if key not in self.quotes:
            raise LiveError("notfound", "yahoo")
        return _give(self.quotes[key])

    async def _scores(self, league: Any, day: Any = None) -> Any:
        self.asked.append(("scores", league.key, day))
        return _give(self.board, league, day)

    async def _standings(self, league: Any) -> Any:
        self.asked.append(("standings", league.key))
        return _give(self.table, league)

    async def _team(self, words: str, *, league: Any = None, month: int = 0) -> Any:
        self.asked.append(("team", words, league.key if league is not None else "", month))
        return _give(self.report, words, league)

    async def _headlines(self, topic: str = "", *, country: str = "", limit: int = 8, now: Any = None) -> Any:
        self.asked.append(("headlines", topic, country, limit))
        return _give(self.feed, topic, country)


# ---------------------------------------------------------------------------
# One reply's tools on those stand-ins
# ---------------------------------------------------------------------------

LIVE_NOW = datetime(2026, 12, 20, 22, 30, tzinfo=timezone.utc)  # 4:30 PM on a Sunday in Chicago
LIVE_ZONE = ZoneInfo("America/Chicago")
PLACE_CHICAGO = Place(name="Chicago", lat=41.8781, lon=-87.6298, region="Illinois", country="United States",
                      country_code="US", timezone="America/Chicago")
PLACE_PARIS = Place(name="Paris", lat=48.8566, lon=2.3522, country="France", country_code="FR",
                    timezone="Europe/Paris")
PLACE_LONDON = Place(name="London", lat=51.5074, lon=-0.1278, region="England", country="United Kingdom",
                     country_code="GB", timezone="Europe/London")
PLACE_WRIGLEY = Place(name="Wrigley Field", lat=41.9484, lon=-87.6553, locality="Chicago", region="Illinois",
                      country="United States", country_code="US", kind="poi", detail="1060 West Addison Street")


def live_kit(world: Any = None, *, here: Place | None = PLACE_CHICAGO, exact: bool = False, units: str = "auto",
             region: str = "US", web: bool = False, find_here: Any = None) -> LiveKit:
    """A ``LiveKit`` for a user in Chicago (or wherever ``here`` says; None: nobody knows) at
    ``LIVE_NOW``, on a ``LiveWorld``."""
    return LiveKit(live=world if world is not None else LiveWorld(), here=lambda: here, here_exact=exact,
                   units=units, region=region, web=web, now=lambda: LIVE_NOW, zone=LIVE_ZONE, find_here=find_here)


async def run_live(tool: Any, kit: LiveKit, args: Any = None, **context: Any) -> ToolResult:
    """What the tool of this class answers to these arguments."""
    from tests.fakes_tools import tool_context

    return await tool(kit).run({} if args is None else args, tool_context(**context))


def inside(result: ToolResult) -> str:
    """The outside text of a result: what stands between the wrapper's two lines."""
    lines = result.text.split("\n")
    assert re.fullmatch(r"<<live data [0-9a-f]{4}>>", lines[0]), lines[0]
    end = lines.index(lines[0].replace("<<", "<<end of "))
    return "\n".join(lines[1:end])


def after(result: ToolResult) -> list[str]:
    """Oracle's own lines after the wrapper."""
    lines = result.text.split("\n")
    return lines[lines.index(lines[0].replace("<<", "<<end of ")) + 1:]
