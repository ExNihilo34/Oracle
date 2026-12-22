"""The weather: now, the next hours and days, air quality and official warnings.

``WeatherService.weather(place)`` asks Open-Meteo for the conditions now, the next 24 hours and
up to ten days (one request), and at the same time for the air quality (Open-Meteo) and, in the
United States, the warnings in force (the National Weather Service). When Open-Meteo doesn't
answer, a place in the United States gets the National Weather Service's own forecast instead;
elsewhere the answer is an error the tool turns into a plain sentence.

Everything comes back in metric units; the tool that shows it converts
(``c_to_f``, ``kmh_to_mph``, ``mm_to_in``). The point that is sent is rounded to two decimals
(about a kilometre), which is also what makes an answer reusable for ten minutes.

Dependency rule: this module imports the standard library, ``oracle.live.net`` and
``oracle.live.geo``.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from oracle.live.geo import Place, zone
from oracle.live.net import Fetcher, LiveError

__all__ = [
    "Air", "Alert", "Day", "Hour", "Now", "Weather", "WeatherService", "aqi_word", "c_to_f", "code_text", "eu_aqi_word",
    "kmh_to_mph", "mm_to_in",
]

log = logging.getLogger(__name__)

MAX_DAYS = 10
FORECAST_TTL = 10 * 60.0
AIR_TTL = 30 * 60.0
ALERT_TTL = 5 * 60.0
MAX_ALERTS = 4

OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_AIR = "https://air-quality-api.open-meteo.com/v1/air-quality"
NWS_POINTS = "https://api.weather.gov/points/{lat},{lon}"
NWS_ALERTS = "https://api.weather.gov/alerts/active"
NWS_GRID = re.compile(r"https://api\.weather\.gov/gridpoints/[A-Z]{3}/\d{1,4},\d{1,4}/forecast(?:/hourly)?")
US_CODES = frozenset({"US", "PR", "GU", "VI", "AS", "MP"})

# WMO weather codes, as Open-Meteo gives them.
_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Freezing fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 56: "Light freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Light freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains", 80: "Light rain showers",
    81: "Rain showers", 82: "Heavy rain showers", 85: "Light snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with heavy hail",
}
_WINDS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
_SEVERITY = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}


def code_text(code: object) -> str:
    """"Light rain" for the WMO weather code 61; "" for a code nobody knows."""
    return _CODES.get(code, "") if isinstance(code, int) and not isinstance(code, bool) else ""


def c_to_f(celsius: float) -> float:
    return celsius * 9 / 5 + 32


def kmh_to_mph(kmh: float) -> float:
    return kmh / 1.609344


def mm_to_in(mm: float) -> float:
    return mm / 25.4


def aqi_word(us_aqi: float) -> str:
    """The US air quality index in a word."""
    for limit, word in ((50, "good"), (100, "moderate"), (150, "unhealthy for sensitive groups"),
                        (200, "unhealthy"), (300, "very unhealthy")):
        if us_aqi <= limit:
            return word
    return "hazardous"


def eu_aqi_word(eu_aqi: float) -> str:
    """The European air quality index in a word (its own six bands; lower is better)."""
    for limit, word in ((20, "good"), (40, "fair"), (60, "moderate"), (80, "poor"), (100, "very poor")):
        if eu_aqi <= limit:
            return word
    return "extremely poor"


# ---------------------------------------------------------------------------
# What comes back
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Now:
    time: str  # local, "2026-12-20T16:30"
    temp_c: float | None = None
    feels_c: float | None = None
    humidity: float | None = None  # percent
    wind_kmh: float | None = None
    gust_kmh: float | None = None
    wind_from: float | None = None  # degrees from north
    precip_mm: float | None = None  # in the last quarter of an hour or hour
    text: str = ""  # "Partly cloudy"
    is_day: bool | None = None
    observed: bool = True  # False: the forecast for this hour, not a reading


@dataclass(frozen=True)
class Hour:
    time: str  # local, "2026-12-20T17:00"
    temp_c: float | None = None
    pop: float | None = None  # chance of precipitation, percent
    precip_mm: float | None = None
    text: str = ""


@dataclass(frozen=True)
class Day:
    date: str  # local, "2026-12-20"
    text: str = ""
    hi_c: float | None = None
    lo_c: float | None = None
    pop: float | None = None
    precip_mm: float | None = None
    snow_cm: float | None = None
    wind_kmh: float | None = None
    gust_kmh: float | None = None
    sunrise: str = ""  # local, "2026-12-20T07:14"
    sunset: str = ""
    uv: float | None = None
    night_text: str = ""  # the night's own words, when the service has them


@dataclass(frozen=True)
class Air:
    us_aqi: float | None = None
    eu_aqi: float | None = None
    pm25: float | None = None


@dataclass(frozen=True)
class Alert:
    event: str  # "Winter Weather Advisory"
    severity: str = ""  # "Extreme" | "Severe" | "Moderate" | "Minor" | ""
    headline: str = ""
    ends: str = ""  # ISO 8601 with offset; "" when it has no end
    area: str = ""
    what: str = ""  # the warning's own first lines


@dataclass
class Weather:
    place: Place
    timezone: str = ""  # IANA name
    utc_offset: int | None = None  # seconds east of UTC now
    now: Now | None = None
    hours: list[Hour] = field(default_factory=list)
    days: list[Day] = field(default_factory=list)
    air: Air | None = None
    alerts: list[Alert] = field(default_factory=list)
    source: str = ""  # the service's id: "open-meteo" | "nws"
    source_url: str = ""  # a page a person can open to see the same forecast


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value == value and abs(value) < 1e9 else None  # (not NaN, not absurd)


def _text(value: object, limit: int = 200) -> str:
    return " ".join(value.split())[:limit].rstrip() if isinstance(value, str) else ""


def _at(obj: object, key: str, i: int) -> Any:
    values = obj.get(key) if isinstance(obj, dict) else None
    return values[i] if isinstance(values, list) and 0 <= i < len(values) else None


def _local(value: object) -> str:
    """A local time as the services write it ("2026-12-20T16:30"), or ""."""
    return value[:16] if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?", value) else ""


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------


class WeatherService:
    """The weather for a place (see the module's text)."""

    def __init__(self, fetcher: Fetcher) -> None:
        self._net = fetcher

    async def weather(self, place: Place, *, days: int = 5) -> Weather:
        """Now, the next 24 hours and ``days`` days (1 to 10) for the place. Air quality and
        warnings are added when their services answer; they never fail the call. Raises
        ``LiveError`` when no forecast could be had."""
        days = max(1, min(int(days), MAX_DAYS))
        lat, lon = round(place.lat, 2), round(place.lon, 2)
        american = place.country_code in US_CODES or (not place.country_code and 17.0 <= lat <= 72.0
                                                      and -180.0 <= lon <= -64.0)
        forecast, air, alerts = await asyncio.gather(
            self._forecast(place, lat, lon, days, american), self._air(lat, lon),
            self._alerts(lat, lon) if american else _nothing(), return_exceptions=True)
        if isinstance(forecast, BaseException):
            raise forecast
        if isinstance(air, Air):
            forecast.air = air
        if isinstance(alerts, list):
            forecast.alerts = alerts
        for extra in (air, alerts):
            if isinstance(extra, asyncio.CancelledError):
                raise extra
            if isinstance(extra, BaseException) and not isinstance(extra, LiveError):
                log.warning("Live information: reading an addition to the weather failed (%s).", type(extra).__name__)
        return forecast

    async def _forecast(self, place: Place, lat: float, lon: float, days: int, american: bool) -> Weather:
        try:
            return await self._open_meteo(place, lat, lon, days)
        except LiveError as first:
            if not american or first.kind == "offline":
                raise
            try:
                return await self._nws(place, lat, lon, days)
            except LiveError:
                raise first from None

    # -- Open-Meteo --------------------------------------------------------------

    async def _open_meteo(self, place: Place, lat: float, lon: float, days: int) -> Weather:
        obj = await self._net.get_json("open-meteo", OPEN_METEO_FORECAST, ttl=FORECAST_TTL, params={
            "latitude": lat, "longitude": lon,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,is_day,precipitation,weather_code,"
                       "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
            "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
                     "precipitation_probability_max,snowfall_sum,wind_speed_10m_max,wind_gusts_10m_max,sunrise,"
                     "sunset,uv_index_max",
            "timezone": "auto", "forecast_days": max(2, days), "forecast_hours": 24})
        out = read_open_meteo(obj, place, days)
        if out is None:
            raise LiveError("failed", "open-meteo", "an answer without a forecast")
        out.source_url = f"https://open-meteo.com/en/docs?latitude={lat}&longitude={lon}"
        return out

    async def _air(self, lat: float, lon: float) -> Air | None:
        obj = await self._net.get_json("open-meteo", OPEN_METEO_AIR, ttl=AIR_TTL, params={
            "latitude": lat, "longitude": lon, "current": "us_aqi,european_aqi,pm2_5", "timezone": "auto"})
        current = obj.get("current") if isinstance(obj, dict) else None
        if not isinstance(current, dict):
            return None
        air = Air(_num(current.get("us_aqi")), _num(current.get("european_aqi")), _num(current.get("pm2_5")))
        return air if air.us_aqi is not None or air.eu_aqi is not None else None

    # -- the US National Weather Service -------------------------------------------

    async def _alerts(self, lat: float, lon: float) -> list[Alert]:
        obj = await self._net.get_json("nws", NWS_ALERTS, ttl=ALERT_TTL, accept="application/geo+json",
                                       params={"point": f"{lat},{lon}"})
        return read_nws_alerts(obj)

    async def _nws(self, place: Place, lat: float, lon: float, days: int) -> Weather:
        point = await self._net.get_json("nws", NWS_POINTS.format(lat=lat, lon=lon), ttl=24 * 3600.0,
                                         accept="application/geo+json")
        props = point.get("properties") if isinstance(point, dict) else None
        if not isinstance(props, dict):
            raise LiveError("failed", "nws", "an answer without a grid point")
        urls = [props.get("forecast"), props.get("forecastHourly")]
        if not all(isinstance(url, str) and NWS_GRID.fullmatch(url) for url in urls):
            raise LiveError("failed", "nws", "an answer without a forecast address")
        daily, hourly = await asyncio.gather(
            self._net.get_json("nws", urls[0], ttl=FORECAST_TTL, accept="application/geo+json"),
            self._net.get_json("nws", urls[1], ttl=FORECAST_TTL, accept="application/geo+json"),
            return_exceptions=True)
        if isinstance(daily, BaseException):
            raise daily
        out = read_nws(daily, hourly if isinstance(hourly, dict) else None, place, days)
        if out is None:
            raise LiveError("failed", "nws", "an answer without a forecast")
        if not out.timezone and isinstance(props.get("timeZone"), str) and zone(props["timeZone"]) is not None:
            out.timezone = props["timeZone"]
        out.source_url = f"https://forecast.weather.gov/MapClick.php?lat={lat}&lon={lon}"
        return out


async def _nothing() -> None:
    return None


# ---------------------------------------------------------------------------
# Readers (pure functions over what a service sent)
# ---------------------------------------------------------------------------


def _metric(value: object, units: object, name: str) -> float | None:
    """A number of Open-Meteo's in the unit this module keeps (°C, km/h, mm; snow in cm), whatever
    unit the answer says it is in. Oracle asks for metric; this is for an answer that isn't."""
    number = _num(value)
    unit = units.get(name) if isinstance(units, dict) else None
    if number is None or not isinstance(unit, str):
        return number
    unit = unit.strip().lower()
    if unit == "°f":
        return (number - 32) * 5 / 9
    if unit in ("mp/h", "mph"):
        return number * 1.609344
    if unit == "m/s":
        return number * 3.6
    if unit in ("kn", "knots"):
        return number * 1.852
    if unit == "inch":
        return number * (2.54 if name.startswith("snowfall") else 25.4)
    return number


def read_open_meteo(obj: object, place: Place, days: int) -> Weather | None:
    """Open-Meteo's forecast answer (``timezone=auto``; metric units, or the units it names).
    None when it holds neither the conditions now nor a day."""
    if not isinstance(obj, dict):
        return None
    tz = obj.get("timezone") if zone(obj.get("timezone")) is not None else ""
    offset = _num(obj.get("utc_offset_seconds"))
    out = Weather(place=place, timezone=tz or place.timezone, source="open-meteo",
                  utc_offset=int(offset) if offset is not None and abs(offset) <= 16 * 3600 else None)
    current = obj.get("current")
    if isinstance(current, dict) and _local(current.get("time")):
        units = obj.get("current_units")

        def now(name: str) -> float | None:
            return _metric(current.get(name), units, name)

        is_day = current.get("is_day")
        out.now = Now(time=_local(current.get("time")), temp_c=now("temperature_2m"),
                      feels_c=now("apparent_temperature"), humidity=_num(current.get("relative_humidity_2m")),
                      wind_kmh=now("wind_speed_10m"), gust_kmh=now("wind_gusts_10m"),
                      wind_from=_num(current.get("wind_direction_10m")), precip_mm=now("precipitation"),
                      text=code_text(current.get("weather_code")),
                      is_day=bool(is_day) if isinstance(is_day, (int, bool)) else None)
        if out.now.temp_c is None:
            out.now = None
    hourly = obj.get("hourly")
    times = hourly.get("time") if isinstance(hourly, dict) else None
    units = obj.get("hourly_units")
    for i, moment in enumerate(times[:48] if isinstance(times, list) else ()):
        if _local(moment):
            out.hours.append(Hour(time=_local(moment),
                                  temp_c=_metric(_at(hourly, "temperature_2m", i), units, "temperature_2m"),
                                  pop=_num(_at(hourly, "precipitation_probability", i)),
                                  precip_mm=_metric(_at(hourly, "precipitation", i), units, "precipitation"),
                                  text=code_text(_at(hourly, "weather_code", i))))
    daily = obj.get("daily")
    dates = daily.get("time") if isinstance(daily, dict) else None
    units = obj.get("daily_units")

    def of_day(name: str, i: int) -> float | None:
        return _metric(_at(daily, name, i), units, name)

    for i, day in enumerate(dates[:days] if isinstance(dates, list) else ()):
        if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
            continue
        out.days.append(Day(
            date=day, text=code_text(_at(daily, "weather_code", i)), hi_c=of_day("temperature_2m_max", i),
            lo_c=of_day("temperature_2m_min", i), pop=_num(_at(daily, "precipitation_probability_max", i)),
            precip_mm=of_day("precipitation_sum", i), snow_cm=of_day("snowfall_sum", i),
            wind_kmh=of_day("wind_speed_10m_max", i), gust_kmh=of_day("wind_gusts_10m_max", i),
            sunrise=_local(_at(daily, "sunrise", i)), sunset=_local(_at(daily, "sunset", i)),
            uv=_num(_at(daily, "uv_index_max", i))))
    return out if out.now is not None or out.days else None


def _f_to_c(value: object, unit: object) -> float | None:
    number = _num(value)
    if number is None:
        return None
    return (number - 32) * 5 / 9 if unit != "C" else number


def _mph(text: object) -> float | None:
    """The strongest wind of "5 to 10 mph", in km/h."""
    numbers = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)] if isinstance(text, str) else []
    if not numbers:
        return None
    return max(numbers) * (1.0 if isinstance(text, str) and "km" in text.lower() else 1.609344)


def _wind_degrees(text: object) -> float | None:
    return _WINDS.index(text.upper()) * 22.5 if isinstance(text, str) and text.upper() in _WINDS else None


def _pop(period: dict) -> float | None:
    chance = period.get("probabilityOfPrecipitation")
    return _num(chance.get("value")) if isinstance(chance, dict) else None


def _periods(obj: object) -> list[dict]:
    props = obj.get("properties") if isinstance(obj, dict) else None
    periods = props.get("periods") if isinstance(props, dict) else None
    return [p for p in periods if isinstance(p, dict) and isinstance(p.get("startTime"), str)
            and re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d", p["startTime"])] if isinstance(periods, list) else []


def read_nws(daily: object, hourly: object, place: Place, days: int) -> Weather | None:
    """The National Weather Service's two forecasts (twelve-hour periods, and hour by hour).
    None when the first holds no period."""
    periods = _periods(daily)
    if not periods:
        return None
    out = Weather(place=place, timezone=place.timezone, source="nws")
    offset = re.search(r"([+-])(\d\d):(\d\d)$", periods[0]["startTime"])
    if offset:
        seconds = int(offset.group(2)) * 3600 + int(offset.group(3)) * 60
        out.utc_offset = -seconds if offset.group(1) == "-" else seconds
    by_date: dict[str, dict[str, Any]] = {}
    for period in periods:
        day = by_date.setdefault(period["startTime"][:10], {})
        temp = _f_to_c(period.get("temperature"), period.get("temperatureUnit"))
        words = _text(period.get("shortForecast"), 80)
        pop = _pop(period)
        if period.get("isDaytime") is True:
            day.update(hi=temp, text=words, wind=_mph(period.get("windSpeed")))
        else:
            day.update(lo=temp, night=words)
        if pop is not None:
            day["pop"] = max(pop, day.get("pop") or 0.0)
    for date in sorted(by_date)[:days]:
        day = by_date[date]
        out.days.append(Day(date=date, text=day.get("text") or day.get("night") or "", hi_c=day.get("hi"),
                            lo_c=day.get("lo"), pop=day.get("pop"), wind_kmh=day.get("wind"),
                            night_text=day.get("night", "") if day.get("text") else ""))
    hours = _periods(hourly)
    for period in hours[:24]:
        out.hours.append(Hour(time=period["startTime"][:16],
                              temp_c=_f_to_c(period.get("temperature"), period.get("temperatureUnit")),
                              pop=_pop(period), text=_text(period.get("shortForecast"), 80)))
    if hours:
        first = hours[0]
        humidity = first.get("relativeHumidity")
        out.now = Now(time=first["startTime"][:16],
                      temp_c=_f_to_c(first.get("temperature"), first.get("temperatureUnit")),
                      humidity=_num(humidity.get("value")) if isinstance(humidity, dict) else None,
                      wind_kmh=_mph(first.get("windSpeed")), wind_from=_wind_degrees(first.get("windDirection")),
                      text=_text(first.get("shortForecast"), 80),
                      is_day=first.get("isDaytime") if isinstance(first.get("isDaytime"), bool) else None,
                      observed=False)
        if out.now.temp_c is None:
            out.now = None
    return out


def read_nws_alerts(obj: object) -> list[Alert]:
    """The warnings in force at a point (``alerts/active?point=``): the most severe first, at
    most four, without tests and cancellations."""
    features = obj.get("features") if isinstance(obj, dict) else None
    found: list[tuple[int, Alert]] = []
    for feature in features if isinstance(features, list) else ():
        props = feature.get("properties") if isinstance(feature, dict) else None
        if not isinstance(props, dict) or props.get("status") != "Actual" or props.get("messageType") == "Cancel":
            continue
        event = _text(props.get("event"), 80)
        if not event:
            continue
        ends = props.get("ends") or props.get("expires")
        ends = ends if isinstance(ends, str) and _moment(ends) is not None else ""
        description = props.get("description") if isinstance(props.get("description"), str) else ""
        what = re.search(r"\*\s*WHAT\.\.\.(.+?)(?:\n\s*\n|\*\s*[A-Z ]+\.\.\.|$)", description, re.DOTALL)
        severity = _text(props.get("severity"))
        severity = severity if severity in _SEVERITY else ""
        found.append((_SEVERITY.get(severity, 4), Alert(
            event=event, severity=severity, headline=_text(props.get("headline"), 240), ends=ends,
            area=_text(props.get("areaDesc"), 160),
            what=_text(what.group(1) if what else description, 280))))
    found.sort(key=lambda pair: pair[0])
    seen: set[str] = set()
    out = []
    for _rank, alert in found:
        if alert.event not in seen:
            seen.add(alert.event)
            out.append(alert)
    return out[:MAX_ALERTS]


def _moment(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
