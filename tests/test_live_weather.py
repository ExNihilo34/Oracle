"""The weather (``oracle.live.weather``): what is asked of whom, how an answer is read, and
what happens when a service does not answer. The internet is ``tests.fakes_live.FakeNet``.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from oracle.live import weather as wx
from oracle.live.geo import Place
from oracle.live.net import LiveError
from oracle.live.weather import Air, Day, Hour, Now, WeatherService, aqi_word, c_to_f, code_text, kmh_to_mph, mm_to_in
from tests.fakes_live import (
    NWS_FORECAST,
    NWS_POINT,
    OM_AIR,
    FakeNet,
    LiveClock,
    fetcher,
    nws_alert,
    offline,
    om_forecast,
    weather_web,
)

CHICAGO = Place(name="Chicago", lat=41.8781, lon=-87.6298, region="Illinois", country="United States",
                country_code="US", timezone="America/Chicago")
PARIS = Place(name="Paris", lat=48.8566, lon=2.3522, country="France", country_code="FR", timezone="Europe/Paris")


def asked(web: FakeNet, part: str) -> list[dict[str, Any]]:
    """The requests whose address holds this text."""
    return [r for r in web.requests if part in r["url"]]


# ---------------------------------------------------------------------------
# The ordinary case: Open-Meteo answers
# ---------------------------------------------------------------------------


async def test_one_forecast_holds_now_the_hours_and_the_days() -> None:
    web = weather_web()
    got = await WeatherService(fetcher(web)).weather(CHICAGO)
    assert got.place is CHICAGO and (got.timezone, got.utc_offset, got.source) == ("America/Chicago", -21600,
                                                                                   "open-meteo")
    assert got.source_url == "https://open-meteo.com/en/docs?latitude=41.88&longitude=-87.63"
    assert got.now == Now(time="2026-12-20T16:30", temp_c=-2.4, feels_c=-8.1, humidity=71.0, wind_kmh=18.4,
                          gust_kmh=35.6, wind_from=290.0, precip_mm=0.0, text="Overcast", is_day=False)
    assert len(got.hours) == 24
    assert got.hours[0] == Hour(time="2026-12-20T16:00", temp_c=-2.0, pop=0.0, precip_mm=0.0, text="Overcast")
    assert got.hours[-1] == Hour(time="2026-12-21T15:00", temp_c=-7.75, pop=69.0, precip_mm=0.4, text="Light snow")
    assert [d.date for d in got.days] == ["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]
    assert got.days[1] == Day(date="2026-12-21", text="Light snow", hi_c=2.0, lo_c=-5.0, pop=60.0, precip_mm=2.4,
                              snow_cm=1.7, wind_kmh=25.0, gust_kmh=49.0, sunrise="2026-12-21T07:14",
                              sunset="2026-12-21T16:22", uv=1.2)
    assert got.air == Air(us_aqi=42.0, eu_aqi=18.0, pm25=7.3) and got.alerts == []


async def test_what_is_asked_and_of_whom() -> None:
    web = weather_web()
    await WeatherService(fetcher(web)).weather(CHICAGO, days=3)
    assert sorted(web.hosts()) == ["air-quality-api.open-meteo.com", "api.open-meteo.com", "api.weather.gov"]
    (forecast,) = web.to("api.open-meteo.com")
    query = forecast["query"]
    assert (query["latitude"], query["longitude"]) == ("41.88", "-87.63")  # about a kilometre, not the exact point
    assert (query["timezone"], query["forecast_days"], query["forecast_hours"]) == ("auto", "3", "24")
    assert set(query) == {"latitude", "longitude", "current", "hourly", "daily", "timezone", "forecast_days",
                          "forecast_hours"}  # no units asked: the answer is metric
    for part, names in (("current", ("temperature_2m", "apparent_temperature", "wind_gusts_10m", "weather_code")),
                        ("hourly", ("temperature_2m", "precipitation_probability")),
                        ("daily", ("temperature_2m_max", "snowfall_sum", "sunrise", "uv_index_max"))):
        assert all(name in query[part].split(",") for name in names)
    (air,) = web.to("air-quality-api.open-meteo.com")
    assert air["query"] == {"latitude": "41.88", "longitude": "-87.63", "current": "us_aqi,european_aqi,pm2_5",
                            "timezone": "auto"}
    (alerts,) = web.to("api.weather.gov")
    assert alerts["path"] == "/alerts/active" and alerts["query"] == {"point": "41.88,-87.63"}
    assert alerts["headers"]["Accept"] == "application/geo+json"
    assert all("41.8781" not in r["url"] for r in web.requests)


@pytest.mark.parametrize(("days", "sent", "came"), [(0, "2", 1), (1, "2", 1), (7, "7", 7), (99, "10", 10)])
async def test_one_to_ten_days_can_be_had(days: int, sent: str, came: int) -> None:
    web = weather_web(days=10)
    got = await WeatherService(fetcher(web)).weather(CHICAGO, days=days)
    assert web.to("api.open-meteo.com")[0]["query"]["forecast_days"] == sent and len(got.days) == came


async def test_a_forecast_is_good_for_ten_minutes() -> None:
    web = weather_web()
    clock = LiveClock()
    service = WeatherService(fetcher(web, clock))
    await service.weather(CHICAGO)
    clock.t += wx.ALERT_TTL - 1
    await service.weather(CHICAGO)
    assert len(web.requests) == 3
    clock.t += 2  # warnings are asked again sooner than the forecast
    await service.weather(CHICAGO)
    assert len(asked(web, "/v1/forecast")) == 1 and len(asked(web, "/alerts/active")) == 2
    clock.t += wx.FORECAST_TTL
    await service.weather(CHICAGO)
    assert len(asked(web, "/v1/forecast")) == 2 and len(asked(web, "/alerts/active")) == 3
    assert len(asked(web, "air-quality")) == 1  # the air is good for half an hour


async def test_warnings_are_only_asked_for_american_places() -> None:
    for place, american in ((PARIS, False), (CHICAGO, True),
                            (Place(name="San Juan", lat=18.47, lon=-66.11, country_code="PR"), True),
                            (Place(name="Toronto", lat=43.65, lon=-79.38, country_code="CA"), False),
                            (Place(name="", lat=41.88, lon=-87.63, kind="coords"), True),  # (country not known)
                            (Place(name="", lat=48.86, lon=2.35, kind="coords"), False)):
        web = weather_web()
        await WeatherService(fetcher(web)).weather(place)
        assert bool(web.to("api.weather.gov")) is american, place


async def test_the_air_and_the_warnings_never_fail_the_forecast(caplog: pytest.LogCaptureFixture) -> None:
    web = weather_web()
    web.on("https://air-quality-api.open-meteo.com/", (500, "")).on("https://api.weather.gov/", (503, ""))
    got = await WeatherService(fetcher(web)).weather(CHICAGO)
    assert got.now is not None and got.air is None and got.alerts == []

    for answer in ({"current": {"us_aqi": None, "european_aqi": None, "pm2_5": 4.0}}, {"current": "clean"}, []):
        web = weather_web().on("https://air-quality-api.open-meteo.com/", answer)
        assert (await WeatherService(fetcher(web)).weather(CHICAGO)).air is None

    def broken(_request: dict) -> Any:
        raise KeyError("Chicago")

    caplog.set_level(logging.DEBUG)
    web = weather_web().on("https://air-quality-api.open-meteo.com/", broken)
    got = await WeatherService(fetcher(web)).weather(CHICAGO)
    assert got.days and got.air is None
    assert "KeyError" in caplog.text and "Chicago" not in caplog.text and "41.8" not in caplog.text


# ---------------------------------------------------------------------------
# Warnings
# ---------------------------------------------------------------------------


async def test_warnings_come_most_severe_first_without_tests_and_cancellations() -> None:
    features = [
        nws_alert("Winter Weather Advisory", "Moderate"),
        nws_alert("Blizzard Warning", "Extreme", ends=None),
        nws_alert("Test Message", "Severe", status="Test"),
        nws_alert("Flood Watch", "Severe", messageType="Cancel"),
        nws_alert("Winter Weather Advisory", "Minor"),  # (the same warning for the next county)
        nws_alert("", "Severe"),
        nws_alert("Wind Advisory", "Unknown"),
        nws_alert("Dense Fog Advisory", "Minor", description="Visibility a quarter mile or less  in dense fog.",
                  ends="soon", expires=None),
        nws_alert("Special Weather Statement", "Minor"),
        "junk", {"properties": None},
    ]
    got = await WeatherService(fetcher(weather_web(alerts=features))).weather(CHICAGO)
    assert [(a.event, a.severity) for a in got.alerts] == [
        ("Blizzard Warning", "Extreme"), ("Winter Weather Advisory", "Moderate"), ("Dense Fog Advisory", "Minor"),
        ("Special Weather Statement", "Minor")]  # at most four; the one without a known severity came last
    blizzard, advisory, fog, _statement = got.alerts
    assert blizzard.ends == "2026-12-20T23:15:00-06:00"  # no end of its own: when the message runs out
    assert advisory.ends == "2026-12-21T06:00:00-06:00" and advisory.area == "Cook; DuPage"
    assert advisory.what == "Snow expected. Total accumulations of 2 to 4 inches."
    assert advisory.headline.startswith("Winter Weather Advisory issued December 20")
    assert (fog.what, fog.ends) == ("Visibility a quarter mile or less in dense fog.", "")


def test_warnings_in_an_unexpected_shape_are_none() -> None:
    for odd in (None, [], {"features": "many"}, {"features": [None, 5]}, {"title": "no features"}):
        assert wx.read_nws_alerts(odd) == []
    # A severity that is no word costs its rank, not the warning, nor the ones beside it.
    for odd in (["Severe"], {"level": "Severe"}, 3, None):
        ranks = wx.read_nws_alerts({"features": [nws_alert("Wind Advisory", odd), nws_alert("Flood Watch", "Minor")]})
        assert [(a.event, a.severity) for a in ranks] == [("Flood Watch", "Minor"), ("Wind Advisory", "")], odd
    long = wx.read_nws_alerts({"features": [nws_alert("Heat Advisory " + "e" * 200, headline="h" * 999,
                                                      areaDesc="a" * 999, description="d" * 999)]})
    (alert,) = long
    assert (len(alert.event), len(alert.headline), len(alert.area), len(alert.what)) == (80, 240, 160, 280)


# ---------------------------------------------------------------------------
# When Open-Meteo does not answer
# ---------------------------------------------------------------------------


async def test_an_american_place_gets_the_national_weather_services_forecast_instead() -> None:
    web = weather_web(alerts=[nws_alert("Winter Weather Advisory")]).on("https://api.open-meteo.com/", (429, ""))
    got = await WeatherService(fetcher(web)).weather(Place(name="Chicago", lat=41.8781, lon=-87.6298,
                                                           country_code="US"), days=5)
    assert (got.source, got.timezone, got.utc_offset) == ("nws", "America/Chicago", -21600)
    assert got.source_url == "https://forecast.weather.gov/MapClick.php?lat=41.88&lon=-87.63"
    assert [r["path"] for r in web.to("api.weather.gov") if "alerts" not in r["path"]] == [
        "/points/41.88,-87.63", "/gridpoints/LOT/76,73/forecast", "/gridpoints/LOT/76,73/forecast/hourly"]
    tonight, monday, tuesday = got.days
    assert tonight == Day(date="2026-12-20", text="Mostly Cloudy", lo_c=pytest.approx(-4.44, abs=0.01), pop=20.0)
    assert monday == Day(date="2026-12-21", text="Chance Snow", hi_c=pytest.approx(0.56, abs=0.01),
                         lo_c=pytest.approx(-6.11, abs=0.01), pop=40.0, wind_kmh=pytest.approx(16.09, abs=0.01),
                         night_text="Partly Cloudy")
    assert (tuesday.text, tuesday.lo_c, tuesday.pop, tuesday.night_text) == ("Sunny", None, 0.0, "")
    assert len(got.hours) == 24 and got.hours[0] == Hour(time="2026-12-20T16:00", temp_c=pytest.approx(-2.78, abs=0.01),
                                                          pop=0.0, text="Mostly Cloudy")
    assert got.now == Now(time="2026-12-20T16:00", temp_c=pytest.approx(-2.78, abs=0.01), humidity=71.0,
                          wind_kmh=pytest.approx(24.14, abs=0.01), wind_from=292.5, text="Mostly Cloudy", is_day=True,
                          observed=False)  # the forecast for this hour, not a reading
    assert [a.event for a in got.alerts] == ["Winter Weather Advisory"]
    assert got.air is None and len(web.to("air-quality-api.open-meteo.com")) == 0  # (it refused: not asked again)


async def test_elsewhere_the_refusal_is_the_answer() -> None:
    web = weather_web().on("https://api.open-meteo.com/", (429, ""))
    with pytest.raises(LiveError) as caught:
        await WeatherService(fetcher(web)).weather(PARIS)
    assert (caught.value.kind, caught.value.service) == ("blocked", "open-meteo")
    assert web.to("api.weather.gov") == []


async def test_not_connected_is_said_at_once() -> None:
    web = FakeNet().on("https://", offline)
    with pytest.raises(LiveError) as caught:
        await WeatherService(fetcher(web)).weather(CHICAGO)
    assert caught.value.kind == "offline" and asked(web, "/points/") == []


async def test_when_the_second_service_fails_too_the_first_failure_is_told() -> None:
    web = weather_web().on("https://api.open-meteo.com/", (500, "")).on("https://api.weather.gov/points/", (404, ""))
    with pytest.raises(LiveError) as caught:
        await WeatherService(fetcher(web)).weather(CHICAGO)
    assert (caught.value.kind, caught.value.service) == ("failed", "open-meteo")


@pytest.mark.parametrize("point", [
    {"properties": {**NWS_POINT["properties"], "forecast": "https://forecast.example.org/gridpoints/LOT/76,73/forecast"}},
    {"properties": {**NWS_POINT["properties"], "forecastHourly": "http://127.0.0.1/admin"}},
    {"properties": {**NWS_POINT["properties"], "forecast": None}}, {"properties": "none"}, [],
])
async def test_only_the_weather_services_own_forecast_addresses_are_opened(point: object) -> None:
    """The second address comes out of the first answer: it is opened only when it is the
    service's own forecast address."""
    web = weather_web().on("https://api.open-meteo.com/", (500, "")).on("https://api.weather.gov/points/", point)
    web.on("https://forecast.example.org/", NWS_FORECAST).on("http://127.0.0.1/", NWS_FORECAST)
    with pytest.raises(LiveError):
        await WeatherService(fetcher(web)).weather(CHICAGO)
    assert {r["host"] for r in web.requests} <= {"api.open-meteo.com", "air-quality-api.open-meteo.com",
                                                 "api.weather.gov"}
    assert asked(web, "/gridpoints/") == []


async def test_the_twelve_hour_forecast_alone_is_enough() -> None:
    web = weather_web().on("https://api.open-meteo.com/", (500, ""))
    web.on("https://api.weather.gov/gridpoints/LOT/76,73/forecast/hourly", (503, ""))
    got = await WeatherService(fetcher(web)).weather(CHICAGO)
    assert got.source == "nws" and len(got.days) == 3 and got.now is None and got.hours == []
    web.on("https://api.weather.gov/gridpoints/LOT/76,73/forecast", {"properties": {"periods": []}})
    with pytest.raises(LiveError) as caught:
        await WeatherService(fetcher(web, LiveClock(t=99_999.0))).weather(CHICAGO)
    assert caught.value.service == "open-meteo"


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def test_an_answer_in_other_units_is_brought_to_metric() -> None:
    """Oracle asks for metric. An answer that names other units is converted, not believed."""
    obj = om_forecast(temperature_2m=40.6, apparent_temperature=35.1, wind_speed_10m=4.3, wind_gusts_10m=8.9,
                      precipitation=0.1)
    obj["current_units"].update({"temperature_2m": "°F", "apparent_temperature": "°F", "wind_speed_10m": "mp/h",
                                 "wind_gusts_10m": "mp/h", "precipitation": "inch"})
    obj["hourly_units"].update({"temperature_2m": "°F", "precipitation": "inch"})
    obj["daily_units"].update({"temperature_2m_max": "°F", "temperature_2m_min": "°F", "precipitation_sum": "inch",
                               "snowfall_sum": "inch", "wind_speed_10m_max": "kn", "wind_gusts_10m_max": "m/s"})
    obj["hourly"]["temperature_2m"][0] = 32.0
    obj["daily"].update({"temperature_2m_max": [50.0, 41.0], "temperature_2m_min": [14.0, 32.0],
                         "precipitation_sum": [1.0, 0.0], "snowfall_sum": [1.0, 0.0],
                         "wind_speed_10m_max": [10.0, 0.0], "wind_gusts_10m_max": [10.0, 0.0]})
    got = wx.read_open_meteo(obj, CHICAGO, 2)
    assert got.now.temp_c == pytest.approx(4.78, abs=0.01) and got.now.feels_c == pytest.approx(1.72, abs=0.01)
    assert got.now.wind_kmh == pytest.approx(6.92, abs=0.01) and got.now.gust_kmh == pytest.approx(14.32, abs=0.01)
    assert got.now.precip_mm == pytest.approx(2.54) and got.now.humidity == 71.0
    assert got.hours[0].temp_c == 0.0 and got.hours[-1].precip_mm == pytest.approx(10.16)
    first = got.days[0]
    assert (first.hi_c, first.lo_c) == (pytest.approx(10.0), pytest.approx(-10.0))
    assert (first.precip_mm, first.snow_cm) == (pytest.approx(25.4), pytest.approx(2.54))
    assert (first.wind_kmh, first.gust_kmh) == (pytest.approx(18.52), pytest.approx(36.0))


def test_an_answer_with_pieces_missing_gives_what_it_has() -> None:
    whole = om_forecast()
    only_days = {key: value for key, value in whole.items() if key not in ("current", "hourly")}
    got = wx.read_open_meteo(only_days, CHICAGO, 5)
    assert got.now is None and got.hours == [] and len(got.days) == 5
    only_now = {key: value for key, value in whole.items() if key not in ("daily", "hourly")}
    assert wx.read_open_meteo(only_now, CHICAGO, 5).days == []

    ragged = om_forecast()
    ragged["timezone"], ragged["utc_offset_seconds"] = "Mars/Olympus", 999_999
    ragged["current"]["is_day"] = "no"
    ragged["hourly"]["time"][1] = "later"
    ragged["hourly"]["temperature_2m"] = [1.5]
    ragged["daily"]["time"][0] = 20261220
    ragged["daily"]["weather_code"] = "snow"
    ragged["daily"]["temperature_2m_max"][1] = "warm"
    ragged["daily"]["sunrise"][1] = "07:14"
    got = wx.read_open_meteo(ragged, CHICAGO, 5)
    assert (got.timezone, got.utc_offset, got.now.is_day) == ("America/Chicago", None, None)  # (the place's own zone)
    assert len(got.hours) == 23 and got.hours[0].temp_c == 1.5 and got.hours[1].temp_c is None
    assert [d.date for d in got.days] == ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]
    assert (got.days[0].text, got.days[0].hi_c, got.days[0].sunrise) == ("", None, "")

    for nothing in (None, [], "rain", {}, {"current": {"time": "2026-12-20T16:30"}},
                    {"current": {"time": "now", "temperature_2m": 3}}, {"daily": {"time": ["tomorrow"]}}):
        assert wx.read_open_meteo(nothing, CHICAGO, 5) is None


async def test_an_answer_without_a_forecast_is_a_failure() -> None:
    web = weather_web().on("https://api.open-meteo.com/", {"error": True, "reason": "nonsense"})
    with pytest.raises(LiveError) as caught:
        await WeatherService(fetcher(web)).weather(PARIS)
    assert (caught.value.kind, caught.value.detail) == ("failed", "an answer without a forecast")


def test_the_national_weather_services_periods_become_days() -> None:
    assert wx.read_nws(None, None, CHICAGO, 5) is None
    assert wx.read_nws({"properties": {"periods": [{"startTime": "tonight"}, "junk"]}}, None, CHICAGO, 5) is None
    overnight = {"properties": {"periods": [
        {"name": "Overnight", "startTime": "2026-12-21T01:00:00+01:00", "isDaytime": False, "temperature": -3,
         "temperatureUnit": "C", "shortForecast": "Clear", "windSpeed": "20 km/h"},
        {"name": "Monday", "startTime": "2026-12-21T06:00:00+01:00", "isDaytime": True, "temperature": 4,
         "temperatureUnit": "C", "shortForecast": "Sunny  and   Breezy", "windSpeed": "20 to 30 km/h",
         "probabilityOfPrecipitation": {"value": 10}},
        {"name": "Monday Night", "startTime": "2026-12-21T18:00:00+01:00", "isDaytime": False, "temperature": -5,
         "temperatureUnit": "C", "shortForecast": "Mostly Clear", "probabilityOfPrecipitation": {"value": 30}},
    ]}}
    got = wx.read_nws(overnight, {"properties": {"periods": [{"startTime": "2026-12-21T01:00:00+01:00"}]}},
                      PARIS, 1)
    assert (got.timezone, got.utc_offset, got.now) == ("Europe/Paris", 3600, None)  # (an hour without a temperature)
    assert got.days == [Day(date="2026-12-21", text="Sunny and Breezy", hi_c=4.0, lo_c=-5.0, pop=30.0, wind_kmh=30.0,
                            night_text="Mostly Clear")]


def test_small_conversions() -> None:
    assert (c_to_f(0), c_to_f(100), c_to_f(-40)) == (32, 212, -40)
    assert kmh_to_mph(1.609344) == pytest.approx(1.0) and mm_to_in(25.4) == pytest.approx(1.0)
    assert [aqi_word(n) for n in (0, 50, 51, 100, 101, 150, 151, 200, 201, 300, 301, 999)] == [
        "good", "good", "moderate", "moderate", "unhealthy for sensitive groups", "unhealthy for sensitive groups",
        "unhealthy", "unhealthy", "very unhealthy", "very unhealthy", "hazardous", "hazardous"]
    assert (code_text(0), code_text(61), code_text(99)) == ("Clear sky", "Light rain", "Thunderstorm with heavy hail")
    assert [code_text(odd) for odd in (4, -1, "61", 61.0, True, None)] == [""] * 6


def test_the_air_answer_is_in_the_shape_the_test_internet_gives() -> None:
    assert set(OM_AIR["current"]) >= {"us_aqi", "european_aqi", "pm2_5"}
