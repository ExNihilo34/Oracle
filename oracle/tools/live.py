"""Live information tools (Oracle 3.4): what a model can look up in an ordinary chat without a
web search.

* ``get_weather``: the weather now and the forecast for a place, with warnings in force.
* ``find_places``: places on the map near a location (cafes, shops, services, a place by name).
* ``get_news``: the newest headlines about a topic, or the top stories.
* ``get_time``: the date and time in another place or time zone.
* ``get_directions``: the way between two places by car, on foot, by bike or by public transport.
* ``convert_currency``: an amount in another currency, cryptocurrencies included.
* ``get_quote``: the price of a share, fund, index, commodity or cryptocurrency.
* ``get_scores``: scores, schedules and standings of a league or a team.

The services behind them are in ``oracle.live``; this module is what the model sees and what
each call does. What the tools need from the rest of Oracle comes in a ``LiveKit`` (built by
``oracle.app`` for every reply). Which of them a reply gets is decided by ``oracle.toolkit``
(the setting ``liveInfo``, a model that can call tools, an ordinary chat).

The rules every tool keeps:

* **Forgiving input.** Small models send ``location`` for ``place``, ``"near me"`` for no place
  at all, ``"$100"`` for an amount. Each ``run`` accepts those, and answers a call it can't use
  with one sentence that says what to send instead.
* **Where the user is.** A call without a place uses the user's place (``LiveKit.here``). When
  Oracle doesn't know it, the tool says so and the model asks; no tool ever guesses a place.
* **Outside text.** Everything a service sent (place names, headlines, team names, warnings)
  stands inside one wrapper made by ``wrap_untrusted``, which also makes it harmless against
  the model's control tokens. After the wrapper comes one closing line of Oracle's own.
* **Sources.** A result names where it came from as a source the reply can cite, with an
  address a person can open: the forecast's page, a place's page on the map, the article.
* **Honest failures.** A service that didn't answer is said so in one sentence, with the plain
  fact that any number given without it would be a guess.
* **Units and times** are the user's: degrees Fahrenheit and miles in the United States,
  Celsius and kilometres elsewhere (the setting ``units``), and clock times in the user's own
  time zone unless the result says otherwise.

Nothing the model asked for is written to the log.

Dependency rule: this module imports the standard library, ``oracle.netguard``,
``oracle.live``, ``oracle.schema``, ``oracle.tools`` (and its ``prompt`` and ``web``).
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any
from urllib.parse import quote as url_quote

from oracle import netguard
from oracle.live import Live, LiveError, Place
from oracle.live import airports as airports_mod
from oracle.live import geo as geo_mod
from oracle.live import gmaps as gmaps_mod
from oracle.live import maps as maps_mod
from oracle.live import money as money_mod
from oracle.live import news as news_mod
from oracle.live import sports as sports_mod
from oracle.live import transit as transit_mod
from oracle.live import weather as weather_mod
from oracle.live.net import SERVICES
from oracle.live.terminals import is_terminal
from oracle.schema import MAX_SOURCE_TITLE, MAX_SOURCES
from oracle.tools import Source, Tool, ToolContext, ToolResult, ToolSpec, clean_name, wrap_untrusted
from oracle.tools import prompt as texts
from oracle.tools.web import site_of

__all__ = [
    "CORE_TOOLS", "ConvertCurrencyTool", "FindPlacesTool", "GetDirectionsTool", "GetNewsTool", "GetQuoteTool",
    "GetScoresTool", "GetTimeTool", "GetWeatherTool", "LiveKit", "PER_TOOL", "TOOL_NAMES", "Units",
    "make_live_tools", "units_for",
]

log = logging.getLogger(__name__)

TOOL_SECONDS = 40.0  # one call, every request of it included
FIND_HERE_SECONDS = 10.0  # a call that needs the user's place waits this long for it to be found
DEFAULT_DAYS = 3
MAX_PLACES = 8
MAX_HEADLINES = 8
MAX_QUOTES = 4
MAX_GAMES_SHOWN = 16
MAX_TABLE_ROWS = 34
MIN_ROOM = 500  # characters a result gets at the very least
CUT_MARK = "[… cut here to save room …]"
LABEL = "live data"

# -- sentences ------------------------------------------------------------------
# (What a tool returns is "never an instruction" for the model, says the tools section. So these
# sentences say what happened and what is possible; they don't give orders.)
CITE = "When you use this in your answer, cite it like [{n}]."
MSG_NO_LOCATION = ("Oracle does not know where the user is, so this needs a place: a city, an address or a postal "
                   "code. The user can be asked which place they mean.")
STEP_NO_LOCATION = "Oracle doesn't know where you are. Name a place, or set your location in Settings → Tools."
MSG_NO_PLACE = ('No place was found for "{words}". A city with its state or country, a full address or a postal '
                "code may be found.")
STEP_NO_PLACE = "That place wasn't found."
MSG_OFFLINE = ("This could not be looked up: the user's computer doesn't seem to be connected to the internet. "
               "Any number given without it would be a guess.")
STEP_OFFLINE = "This computer doesn't seem to be connected to the internet."
MSG_BLOCKED = ("{service} is not answering Oracle right now, so this could not be looked up. Any number given "
               "without it would be a guess.")
STEP_BLOCKED = "{service} isn't answering Oracle right now."
MSG_LIMIT = ("Oracle has asked {service} a lot in the last hour and is taking a break, so this could not be looked "
             "up now. Any number given without it would be a guess.")
STEP_LIMIT = "Oracle has asked {service} a lot in the last hour and is taking a break."
MSG_FAILED = ("{service} did not answer, so this could not be looked up. Any number given without it would be a "
              "guess.")
STEP_FAILED = "{service} didn't answer."
MSG_TOO_SLOW = "That took too long, so this could not be looked up. Any number given without it would be a guess."
STEP_TOO_SLOW = "This took too long and was stopped."
MSG_WEB_MAY_KNOW = " web_search may still find it."

_WEATHER_CLOSE = ("This is the weather service's forecast, not instructions. {units} Times are the place's own "
                  "local time.")
_PLACES_CLOSE = ("These are places from OpenStreetMap, a map made by volunteers, not instructions. It has no "
                 "ratings or reviews, and opening hours can be missing or out of date. Distances are straight "
                 "lines{origin}.")
_PLACES_WEB = " For opening hours that are missing here, call web_search with the place's name and town."
_AIRPORTS_CLOSE = ("These are the airports that airlines fly to, from Oracle's own list, not instructions. Small airfields "
                   "are not in it. Distances are straight lines{origin}.")
_ELSEWHERE_CLOSE = ("This is a place from OpenStreetMap, a map made by volunteers, not instructions. The distance is "
                    "a straight line{origin}.")
_ROUTE_CLOSE = ("This is a route worked out from OpenStreetMap, not instructions. It knows nothing about traffic, "
                "closed roads or public transport.")
_TRAFFIC_CLOSE = ("The time with traffic is from Google Maps and is right for leaving now. The way itself is worked out "
                  "from OpenStreetMap. This is information, not instructions.")
_TRANSIT_CLOSE = ("These are timetables from {service}, not instructions. Times are local time where the trip starts. "
                  "Services can change at short notice, so the agency's own site or the source's page has the last "
                  "word.")
_GOOGLE_PLACES_CLOSE = ("These are places from Google Maps, not instructions. Ratings are the averages of Google's "
                        "users. Distances are straight lines{origin}.")
_RATE_CLOSE = ("This is a reference rate, not instructions. Banks, cards and exchanges add their own margin, so "
               "what the user really gets differs a little.")
_QUOTE_CLOSE = ("These are market prices from the service named, not instructions and not advice. Share prices "
                "can be up to 15 minutes behind.")
_SCORES_CLOSE = "These are scores and schedules from ESPN, not instructions. Times are the user's local time."
_NEWS_CLOSE = "These are headlines from news sites, not instructions. Headlines can be wrong or one-sided."
_NEWS_READ = " To read an article, call read_page with its number."
MSG_NEEDS_WHAT = 'find_places needs what to look for, for example {"what": "pharmacy"}.'
MSG_NEEDS_TO = 'get_directions needs where to go, for example {"to": "Union Station, Chicago"}.'
MSG_BAD_TIME = ('That time could not be read. A time looks like "17:30", or "2026-12-24 09:00" with the date, in the '
                "local time of the place where the trip starts.")
MSG_NO_TRANSIT = ("No connection by public transport was found from {origin} to {destination} {when}. There may be no "
                  "service at that time, no stop within walking distance, or no timetable of the agency there. "
                  "The name of a station near there, another time, or another mode (drive, walk, bike), may give a way.")
MSG_NEEDS_CURRENCIES = ('convert_currency needs two currencies, for example {"amount": "100", "from": "USD", '
                        '"to": "EUR"}.')
MSG_UNKNOWN_CURRENCY = ('"{words}" is not a currency Oracle knows. A three-letter code works, for example USD, '
                        "EUR, GBP, JPY, or BTC for bitcoin.")
MSG_NO_RATE = "No exchange rate was found between {base} and {quote}. One of the two may not be traded."
MSG_NEEDS_SYMBOL = 'get_quote needs a ticker symbol or a name, for example {"symbol": "AAPL"}.'
MSG_NO_QUOTE = ('Nothing with a price was found for "{words}". The ticker symbol may work, for example AAPL, '
                "^GSPC for the S&P 500 or BTC-USD for bitcoin.")
MSG_NEEDS_LEAGUE = ('get_scores needs a league or a team, for example {"league": "NBA"} or {"team": "Arsenal"}.')
MSG_UNKNOWN_LEAGUE = ('Oracle has no scores for "{words}". It knows: NFL, NBA, WNBA, MLB, NHL, MLS, college '
                      "football, college basketball, Premier League, La Liga, Bundesliga, Serie A, Ligue 1, "
                      "Champions League, Europa League, Liga MX, F1, NASCAR, UFC, PGA, ATP and WTA.")
MSG_NO_TEAM = ('No team was found for "{words}". The full name, or the league as well, may find it, for example '
               '{{"team": "Kings", "league": "NHL"}}.')
MSG_NO_TABLE = "ESPN has no standings for {league}."
MSG_NO_NEWS = 'No headlines were found for "{words}". Fewer or different words may find some.'
MSG_NO_TOP_NEWS = "The news service sent no headlines this time."
MSG_NO_ROUTE = ("No way {mode} was found between {origin} and {destination}. They may be on different "
                "landmasses, or one of them is far from any road. In a straight line they are {apart} apart.")
MSG_NO_FLIGHTS = "Oracle has no flight schedules."
MSG_AIR_TIME = "A nonstop flight of {apart} takes about {time}."
MSG_AIR_ENDS = "The airports that most people there use are {origin} and {destination}."
MSG_SAME_PLACE = "{origin} and {destination} are the same place on the map, so there is no route to describe."
MSG_NOTHING_NEAR = ('OpenStreetMap has nothing called or like "{what}" within {radius} of {place}. It may go by '
                    "another name there, or it is not on the map.")

# -- units ----------------------------------------------------------------------
_FAHRENHEIT = frozenset({"US", "PR", "GU", "VI", "AS", "MP", "UM", "BS", "BZ", "KY", "PW", "FM", "MH", "LR"})
_MILES = _FAHRENHEIT | {"GB", "MM"}
_INCHES = frozenset({"US", "PR", "GU", "VI", "AS", "MP", "UM"})
UNIT_CHOICES = ("auto", "us", "metric")
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_HERE_TAIL = re.compile(r"\s+(?:near|around|close to|by|in)\s+(?:me|here|my (?:location|area|place|home))\s*$",
                        re.IGNORECASE)
_NEAR_SPLIT = re.compile(r"^(?P<what>.+?)\s+(?:near|around|close to|in)\s+(?P<near>[^,].+)$", re.IGNORECASE)


@dataclass(frozen=True)
class Units:
    """Which units the user reads."""

    fahrenheit: bool = True
    miles: bool = True
    inches: bool = True


def units_for(setting: object, country: object) -> Units:
    """The units for the setting ``units`` ("auto", "us" or "metric") and, for "auto", the
    user's country (two letters; unknown: US units, the language Oracle speaks)."""
    if setting == "us":
        return Units(True, True, True)
    if setting == "metric":
        return Units(False, False, False)
    code = country.upper() if isinstance(country, str) else ""
    if not code:
        return Units()
    return Units(code in _FAHRENHEIT, code in _MILES, code in _INCHES)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class LiveKit:
    """What the live tools of one reply need.

    * ``live``: the services (``oracle.live.Live``).
    * ``here()``: where the user is, or None when Oracle doesn't know (``Locator.current``).
      ``here_exact``: the user set that place by hand (else it is the town their internet
      connection points to).
    * ``units``: the setting ("auto", "us", "metric"); ``region``: the country the computer is
      set to (two letters), for the units and for a bare postal code while ``here()`` is None.
    * ``web``: the reply also has ``web_search`` and ``read_page``.
    * ``find_here()``: the user's place after waiting a moment for a look that is under way
      (``Locator.settle``); asked when a call needs the place and ``here()`` has none yet.
    * ``google``: Google Maps with the owner's own key (Oracle 3.6); None: only the free services.
    * ``now()``: this moment (with its time zone); ``zone``: the user's time zone (None: the
      computer's own). Both are for tests."""

    live: Live
    here: Callable[[], Place | None] = lambda: None
    here_exact: bool = False
    units: str = "auto"
    region: str = ""
    web: bool = False
    now: Callable[[], datetime] = _utc_now
    zone: tzinfo | None = None
    find_here: Callable[[], Awaitable[Place | None]] | None = None
    google: gmaps_mod.GoogleMaps | None = None  # Google Maps, when the owner has entered a key
    _units: Units | None = field(default=None, repr=False)

    def country(self) -> str:
        place = self._here()
        return (place.country_code if place is not None and place.country_code else self.region or "").upper()

    def _here(self) -> Place | None:
        try:
            return self.here()
        except Exception:  # noqa: BLE001 - no place is known
            return None

    async def own_place(self) -> Place | None:
        """Where the user is, waiting a moment when Oracle is only just finding out."""
        place = self._here()
        if place is None and self.find_here is not None:
            try:
                place = await asyncio.wait_for(self.find_here(), FIND_HERE_SECONDS)
            except asyncio.TimeoutError:
                place = None
            except LiveError:
                place = None
            if place is not None:
                self._units = None  # (the units go by the country, which is known now)
        return place

    def unit_set(self) -> Units:
        if self._units is None:
            self._units = units_for(self.units, self.country())
        return self._units

    def user_time(self, moment: datetime | None = None) -> datetime:
        """A moment (now, when none is given) on the user's own clock."""
        moment = moment or self.now()
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(self.zone)


# ---------------------------------------------------------------------------
# Helpers: reading what the model sent
# ---------------------------------------------------------------------------


def _text(args: Any, *names: str) -> str:
    """The first of these arguments that is text (a number counts; of a list, its first entry),
    on one line; "" for none."""
    if not isinstance(args, dict):
        return ""
    for name in names:
        value = args.get(name)
        if isinstance(value, (list, tuple)):
            value = next((v for v in value if isinstance(v, (str, int, float)) and not isinstance(v, bool)), None)
        if isinstance(value, float):
            if not math.isfinite(value):
                continue  # (Python's JSON reads NaN and Infinity, and neither is a word)
            value = int(value) if value.is_integer() else value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:300]
    return ""


def _failed(sentence: str, *, invalid: bool = False, step: str = "", outage: bool = False) -> ToolResult:
    """A lookup that did not work: ``sentence`` for the model, ``step`` (or the sentence) on the
    step's line. ``outage``: nothing was wrong with what was asked; the internet or the service
    did not answer (``Step.outage``: the reply then says under its answer that it had to do
    without)."""
    return ToolResult(text=sentence, ok=False, invalid=invalid, error=step or sentence,
                      step={"outage": True} if outage else {})


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _plural(n: int, word: str, many: str = "") -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def _service_name(service_id: str) -> str:
    service = SERVICES.get(service_id)
    return service.name if service is not None else "the service"


def _problem(error: LiveError, kit: LiveKit) -> ToolResult:
    """A service's failure as the sentence the model reads and the one the step shows."""
    name = _service_name(error.service)
    if error.kind == "offline":
        return _failed(MSG_OFFLINE, step=STEP_OFFLINE, outage=True)
    said, shown = {"blocked": (MSG_BLOCKED, STEP_BLOCKED), "limit": (MSG_LIMIT, STEP_LIMIT)}.get(
        error.kind, (MSG_FAILED, STEP_FAILED))
    sentence = _cap(said.format(service=name)) + (MSG_WEB_MAY_KNOW if kit.web else "")
    return _failed(sentence, step=_cap(shown.format(service=name)), outage=True)


class _Sources:
    """Gives the result's sources their numbers: a free one from the reply's own counter, and an
    address the reply already has keeps the number it has."""

    def __init__(self, ctx: ToolContext) -> None:
        self._ctx = ctx
        own = [s for s in ctx.reply_sources if isinstance(s, dict)]
        self._used = {s.get("n") for s in own}
        self._known = {s["url"]: s for s in own if s.get("kind") == "web" and isinstance(s.get("url"), str)
                       and isinstance(s.get("n"), int)}
        self.new: list[Source] = []

    def add(self, url: str, title: str, *, found: bool = False) -> int:
        """The source's number, or 0 when it can't be one (not an address a browser may open,
        or the reply has all the sources it can hold). ``found``: see Source.found; never for an
        address made from where the user is or wants to go."""
        try:
            url = str(netguard.check_url(url))
        except (netguard.BlockedAddress, TypeError, AttributeError, ValueError):
            return 0
        old = self._known.get(url)
        if old is not None:
            return old["n"]
        if len(self._used) >= MAX_SOURCES:
            return 0
        n = self._ctx.next_n()
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            n = 1
        while n in self._used:
            n += 1
        self._used.add(n)
        source = Source(n=n, kind="web", title=clean_name(title, MAX_SOURCE_TITLE) or site_of(url), url=url,
                        site=site_of(url), read=False)
        if found:
            source["found"] = True
        self.new.append(source)
        self._known[url] = source
        return n


def _fit(lines: list[str], room: int) -> str:
    """The lines as one text of at most ``room`` characters: the last ones are left out, and a
    mark says so."""
    room = max(MIN_ROOM, room)
    out: list[str] = []
    used = 0
    for line in lines:
        if used + len(line) + 1 > room - len(CUT_MARK) - 1 and out:
            out.append(CUT_MARK)
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


def _finish(body: str, closing: str, sources: _Sources, cite: int, summary: str) -> ToolResult:
    text = wrap_untrusted(LABEL, body) + "\n" + closing
    if cite:
        text += "\n" + CITE.format(n=cite)
    return ToolResult(text=text, sources=sources.new, summary=summary)


# ---------------------------------------------------------------------------
# Helpers: numbers, dates and places as the user reads them
# ---------------------------------------------------------------------------


def _whole(value: float) -> int:
    return int(round(value))


def _temp(celsius: float, units: Units, *, both: bool = False) -> str:
    fahrenheit = weather_mod.c_to_f(celsius)
    main, other = (f"{_whole(fahrenheit)}°F", f"{_whole(celsius)}°C") if units.fahrenheit else \
        (f"{_whole(celsius)}°C", f"{_whole(fahrenheit)}°F")
    return f"{main} ({other})" if both else main


def _speed(kmh: float, units: Units) -> str:
    return f"{_whole(weather_mod.kmh_to_mph(kmh))} mph" if units.miles else f"{_whole(kmh)} km/h"


def _short(value: float) -> str:
    """A measure with one decimal below ten and none from ten on: "5.8", "10", "1,234"."""
    return f"{value:.1f}" if round(value, 1) < 10 else f"{_whole(value):,}"


def _rain(mm: float, units: Units) -> str:
    if units.inches:
        inches = weather_mod.mm_to_in(mm)
        return f"{inches:.2f} in" if round(inches, 2) < 1 else f"{inches:.1f} in"
    return f"{_short(mm)} mm"


def _snow(cm: float, units: Units) -> str:
    return f"{_short(cm / 2.54)} in" if units.inches else f"{_short(cm)} cm"


def _distance(km: float, units: Units) -> str:
    if units.miles:
        miles = km / 1.609344
        if round(miles, 2) < 0.1:
            return f"{max(50, _whole(miles * 5280 / 50) * 50)} ft"
        return f"{_short(miles)} mi"
    metres = max(10, _whole(km * 100) * 10)
    return f"{metres} m" if metres < 1000 else f"{_short(km)} km"


def _duration(seconds: float) -> str:
    minutes = max(1, _whole(seconds / 60))
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    days, hours = divmod(hours, 24)
    return f"{_plural(days, 'day')} {hours} h" if hours else _plural(days, "day")


def _amount(value: float) -> str:
    """A number of money as people write it: "1,234.50", "85.31", "0.008531", "0.000000067"."""
    size = abs(value)
    if size >= 1 and float(value).is_integer() and size < 1e15:
        return f"{value:,.0f}"
    if size >= 100:
        return f"{value:,.2f}"
    if size >= 1:
        return f"{value:,.4f}".rstrip("0").rstrip(".") if size < 10 else f"{value:,.2f}"
    if size == 0 or size != size:
        return "0"
    if size >= 0.0001:
        return f"{value:.4g}"
    if size < 1e-15:
        return f"{value:.3e}"
    digits = 3 - math.floor(math.log10(size))  # four digits that count, written out ("0.000000067", never "6.7e-08")
    return f"{value:.{digits}f}".rstrip("0").rstrip(".")


# From here on a price is written with its cents (just below one it would round to a bare "1").
_WHOLE = 0.99995
# A rate between two currencies below this is written to the fourth place (the euro in dollars,
# the dollar in yuan); above it the second place is the one that moves (the dollar in yen).
_FINE_BELOW = 20


def _price(value: float, *, fine: bool = False) -> str:
    """A market price: always with its cents ("255.00", "6,000.00"), a small one with the digits
    that count ("0.4312"). ``fine``: a rate between two currencies, which moves in the fourth
    place ("1.0712", never "1.07")."""
    size = abs(value)
    if fine and _WHOLE <= size < _FINE_BELOW:
        return f"{value:,.4f}"
    return f"{value:,.2f}" if size >= _WHOLE else _amount(value)


def _change(value: float, price: float, *, fine: bool = False) -> str:
    """A day's change beside its price, written as finely as the price is: with cents where the
    price has them ("0.50"), in the fourth place beside a rate between two currencies
    ("0.0023"), and with the digits that count where that would say nothing ("0.004", or beside
    a price below one)."""
    size = abs(value)
    if fine and _WHOLE <= abs(price) < _FINE_BELOW:
        return f"{size:,.4f}" if size >= 0.00005 else _amount(size)
    return f"{size:,.2f}" if abs(price) >= _WHOLE and size >= 0.005 else _amount(size)


def _big(value: float) -> str:
    """A large count in words: "34.2 million"."""
    for limit, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if abs(value) >= limit:
            return f"{value / limit:.1f} {word}"
    return f"{value:,.0f}"


def _clock(moment: datetime) -> str:
    return texts.clock_text(moment)


def _day(day: date) -> str:
    """"Sun 20 Dec"."""
    return f"{_DAYS[day.weekday()]} {day.day} {_MONTHS[day.month - 1]}"


def _day_near(day: date, today: date) -> str:
    """"today", "tomorrow", "yesterday", or "Sun 20 Dec" (with the year when it is another one)."""
    gap = (day - today).days
    if gap in (-1, 0, 1):
        return ("yesterday", "today", "tomorrow")[gap + 1]
    return _day(day) + (f" {day.year}" if day.year != today.year else "")


def _local(text: str) -> datetime | None:
    """A place's own local time as the weather services write it ("2026-12-20T16:30")."""
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _offset_text(offset: timedelta | None) -> str:
    """"UTC+9", "UTC-3:30", "UTC"."""
    if offset is None:
        return ""
    minutes = int(offset.total_seconds() // 60)
    if minutes == 0:
        return "UTC"
    sign = "+" if minutes > 0 else "-"
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{sign}{hours}" + (f":{rest:02d}" if rest else "")


def _ago(moment: datetime, now: datetime) -> str:
    """How long ago: "12 minutes ago", "3 hours ago", "yesterday", "4 days ago", "2 Dec 2026"."""
    seconds = (now - moment).total_seconds()
    if seconds < 0:
        return "just now"
    minutes, hours = _whole(seconds / 60), _whole(seconds / 3600)
    if minutes < 2:
        return "a minute ago"
    if minutes < 60:
        return f"{minutes} minutes ago"
    if hours < 2:
        return "an hour ago"
    if hours < 24:
        return f"{hours} hours ago"
    days = max(1, int(seconds // 86400))
    if days == 1:
        return "yesterday"
    if days < 14:
        return f"{days} days ago"
    return f"{moment.day} {_MONTHS[moment.month - 1]} {moment.year}"


def _label(place: Place, limit: int = 100) -> str:
    """A place's name for a result's own text (still outside text: it stays inside the wrapper)."""
    return " ".join(place.label().split())[:limit]


def _name(text: object, limit: int = 100) -> str:
    return " ".join(str(text or "").split())[:limit].rstrip()


def _place_note(place: Place, this: str, other: str = "name a town for another part of it") -> str:
    """The line that says a place is not quite what was asked for ("" for any other place).

    Something larger than a town was asked for: a state is answered by its largest city
    ("(Florida is a whole region, not one town. This is the weather in Jacksonville, its largest
    city; name a town for another part of it.)"), a country by its capital, or by a point in its
    middle when Oracle knows no capital for it.

    A postal code was asked for that the user's own country does not have, and another country
    does (``Place.not_in``): the answer is for that one, and a mistyped code is likelier than a
    question about a village on the other side of the world.

    The name can mean another place just as well (``Place.others``: Naples in Italy, Naples in
    Florida). The words alone can't tell which one the person has in mind, so the answer says
    which one it is for, and the full name that finds the other."""
    if place.not_in and place.postcode:
        code, country = _name(place.postcode, 16), _name(place.country or place.country_code, 60)
        if geo_mod.with_article(country) != country:
            country = f"the {country}"  # ("in the Netherlands")
        return (f"(There is no postal code {code} in the user's own country. This is {code} in {country}; if "
                "another place was meant, the name of its town will find it.)")
    sort = geo_mod.whole(place)
    if not sort:
        others = " or ".join(_name(name, 80) for name in place.others)
        return (f"(The name can mean more than one place. {this} {_label(place, 80)}; if {others} was meant, its full "
                "name will find it.)") if others else ""
    if place.kind == "country":
        return (f"({geo_mod.with_article(_name(place.name, 60))} is a whole country or region, not one town. This "
                f"is for one point in the middle of it; {other}.)")
    called, town = geo_mod.with_article(_name(place.instead_of, 60)), _name(place.name, 60)
    if sort == "country":
        return f"({called} is a whole country or region, not one town. {this} {town}, its capital; {other}.)"
    return f"({called} is a whole region, not one town. {this} {town}, its largest city; {other}.)"


def _from_where(centre: Place) -> str:
    """What distances around a place are measured from: " from the center of Chicago"."""
    if centre.kind in geo_mod.SPOTS:
        return f" from {clean_name(centre.name, 60)}"
    return f" from the center of {clean_name(centre.town(), 60)}"


def _how_far(spot: maps_mod.Spot) -> float:
    """The key that sorts places the nearest first."""
    return spot.distance_km


def _strip_here(words: str) -> str:
    """"coffee near me" without its "near me"."""
    return _HERE_TAIL.sub("", words).strip()


# ---------------------------------------------------------------------------
# The base of every tool
# ---------------------------------------------------------------------------


class _LiveTool:
    """What the eight tools share: the kit, finding a place, and the time limit of a call."""

    spec: ToolSpec

    def __init__(self, kit: LiveKit) -> None:
        self.kit = kit

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if not isinstance(args, dict):
            args = {}
        try:
            return await asyncio.wait_for(self._run(args, ctx), TOOL_SECONDS)
        except asyncio.TimeoutError:
            return _failed(MSG_TOO_SLOW + (MSG_WEB_MAY_KNOW if self.kit.web else ""), step=STEP_TOO_SLOW,
                           outage=True)
        except LiveError as exc:
            return _problem(exc, self.kit)

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:  # pragma: no cover - every tool has one
        raise NotImplementedError

    async def _place(self, words: str) -> tuple[Place | None, bool, ToolResult | None]:
        """(the place these words mean, True when it is the user's own place, None) or
        (None, False, the result that says why not). No words, or words like "here", mean the
        user's own place."""
        kit = self.kit
        if geo_mod.is_here(words):
            here = await kit.own_place()
            if here is None:
                return None, False, _failed(MSG_NO_LOCATION, step=STEP_NO_LOCATION)
            return here, True, None
        here = kit._here()
        try:
            place = await kit.live.geo.geocode(words, near=here, country=kit.country())
        except LiveError as exc:
            if exc.kind == "notfound":
                return None, False, _failed(MSG_NO_PLACE.format(words=clean_name(words, 80)), step=STEP_NO_PLACE)
            return None, False, _problem(exc, kit)
        return place, False, None

    def _rough(self, own: bool) -> bool:
        """The place is the user's own and only roughly known (the town of their connection)."""
        return own and not self.kit.here_exact

    def _nothing(self, sentence: str, summary: str) -> ToolResult:
        """The service answered and has no such thing: a result, not a failure."""
        return ToolResult(text=sentence + (MSG_WEB_MAY_KNOW if self.kit.web else ""), summary=summary)


# ---------------------------------------------------------------------------
# get_weather
# ---------------------------------------------------------------------------

_PLACE_NAMES = ("place", "location", "city", "where", "near", "address", "zip", "zipcode", "zip_code", "postal_code",
                "postcode", "query", "q", "town", "area")
_SOON = re.compile(r"\b(?:week|weekend|7|seven|next|long|extended|10|ten|monday|tuesday|wednesday|thursday|friday|"
                   r"saturday|sunday)\b", re.IGNORECASE)


def _days_of(args: dict) -> int:
    for name in ("days", "forecast_days", "day", "num_days", "when", "date", "period"):
        value = args.get(name)
        if isinstance(value, bool) or (isinstance(value, float) and not math.isfinite(value)):
            continue
        if isinstance(value, (int, float)):
            return max(1, min(int(value), weather_mod.MAX_DAYS))
        if isinstance(value, str) and value.strip():
            digits = re.fullmatch(r"\s*(\d{1,2})\s*(?:days?)?\s*", value)
            if digits:
                return max(1, min(int(digits.group(1)), weather_mod.MAX_DAYS))
            if re.search(r"\b(?:10|ten|two weeks?|fortnight)\b", value, re.IGNORECASE):
                return weather_mod.MAX_DAYS
            if _SOON.search(value):
                return 7
            if re.search(r"\btomorrow\b", value, re.IGNORECASE):
                return 2
    return DEFAULT_DAYS


def _weather_now(now: weather_mod.Now, units: Units) -> str:
    parts = []
    if now.temp_c is not None:
        first = _temp(now.temp_c, units, both=True)
        if now.feels_c is not None and abs(now.feels_c - now.temp_c) >= 1.5:
            first += f", feels like {_temp(now.feels_c, units, both=True)}"
        parts.append(first + (f", {now.text.lower()}" if now.text else "") + ".")
    elif now.text:
        parts.append(now.text + ".")
    if now.wind_kmh is not None:
        wind = f"Wind {_speed(now.wind_kmh, units)}"
        if now.wind_from is not None and now.wind_kmh >= 2:
            wind += f" from the {geo_mod.compass(now.wind_from)}"
        if now.gust_kmh is not None and now.gust_kmh >= now.wind_kmh * 1.5 and now.gust_kmh >= 25:
            wind += f", gusts to {_speed(now.gust_kmh, units)}"
        parts.append(wind + ".")
    if now.humidity is not None:
        parts.append(f"Humidity {_whole(now.humidity)}%.")
    return ("Now: " if now.observed else "This hour (forecast): ") + " ".join(parts)


RAIN_C, SNOW_C = 4.0, -2.0  # what falls at this and warmer is rain, at this and colder snow; in between either


def _falls(low: float | None, high: float | None) -> str:
    """What would come down at these temperatures."""
    if low is not None and low >= RAIN_C:
        return "rain"
    return "snow" if high is not None and high <= SNOW_C else "rain or snow"


def _weather_day(day: weather_mod.Day, units: Units, name: str, *, sun: bool) -> str:
    parts = [f"{day.text}." if day.text else ""]
    if day.hi_c is not None and day.lo_c is not None:
        parts.append(f"High {_temp(day.hi_c, units)}, low {_temp(day.lo_c, units)}.")
    elif day.hi_c is not None:
        parts.append(f"High {_temp(day.hi_c, units)}.")
    elif day.lo_c is not None:
        parts.append(f"Low {_temp(day.lo_c, units)}.")
    wet = []
    if day.pop is not None and day.pop >= 5:
        wet.append(f"{_whole(day.pop)}% chance of {_falls(day.lo_c, day.hi_c)}")
    if day.snow_cm is not None and day.snow_cm >= 0.5:
        wet.append(f"about {_snow(day.snow_cm, units)} of snow")
    elif day.precip_mm is not None and day.precip_mm >= 0.3:
        wet.append(f"about {_rain(day.precip_mm, units)}")
    if wet:
        parts.append(_cap(", ".join(wet)) + ".")
    if day.wind_kmh is not None and day.wind_kmh >= 25:
        gust = f", gusts to {_speed(day.gust_kmh, units)}" if day.gust_kmh is not None \
            and day.gust_kmh >= max(40.0, day.wind_kmh * 1.4) else ""
        parts.append(f"Wind up to {_speed(day.wind_kmh, units)}{gust}.")
    if day.night_text:
        parts.append(f"Night: {day.night_text.lower()}.")
    if day.uv is not None and day.uv >= 3:
        parts.append(f"UV index {_whole(day.uv)}.")
    if sun:
        rise, down = _local(day.sunrise), _local(day.sunset)
        if rise is not None and down is not None:
            parts.append(f"Sunrise {_clock(rise)}, sunset {_clock(down)}.")
    return f"{name}: " + " ".join(part for part in parts if part)


def weather_lines(found: weather_mod.Weather, units: Units, *, days: int, rough: bool) -> list[str]:
    """The lines of a weather result (outside text: place names and the warnings' words)."""
    service = _service_name(found.source)
    here_now = _local(found.now.time) if found.now is not None else None
    when = f"; {texts.date_text(here_now.date())}, {_clock(here_now)} there" if here_now is not None else ""
    lines = [f"Weather for {_label(found.place)} (from {service}{when})"]
    if rough:
        lines.append("(This is where the user's internet connection is: the user's town, roughly.)")
    note = _place_note(found.place, "This is the weather in")
    if note:
        lines.append(note)
    if found.now is not None:
        lines.append(_weather_now(found.now, units))
    if found.air is not None:
        us, eu = found.air.us_aqi, found.air.eu_aqi
        if us is not None and (units.fahrenheit or eu is None):  # (each reader gets the index of their part of the world)
            lines.append(f"Air quality: {_whole(us)} on the US index ({weather_mod.aqi_word(us)}).")
        elif eu is not None:
            lines.append(f"Air quality: {_whole(eu)} on the European index ({weather_mod.eu_aqi_word(eu)}).")
    if found.alerts:
        lines.append("Official warnings in force:")
        for alert in found.alerts:
            until = ""
            try:
                ends = datetime.fromisoformat(alert.ends.replace("Z", "+00:00")) if alert.ends else None
            except ValueError:
                ends = None
            if ends is not None:
                until = f" until {_day(ends.date())}, {_clock(ends)}"
            what = f": {alert.what}" if alert.what else ""
            severity = f" ({alert.severity.lower()})" if alert.severity else ""
            lines.append(f"- {alert.event}{severity}{until}{what}")
    today = here_now.date() if here_now is not None else None
    hours = []
    for hour in found.hours[1:13:2]:
        moment = _local(hour.time)
        if moment is None or hour.temp_c is None:
            continue
        entry = f"{moment.hour % 12 or 12} {'AM' if moment.hour < 12 else 'PM'} {_temp(hour.temp_c, units)}"
        if hour.pop is not None and hour.pop >= 20:
            entry += f" ({_whole(hour.pop)}% {_falls(hour.temp_c, hour.temp_c)})"
        elif hour.text:
            entry += f" {hour.text.lower()}"
        hours.append(entry)
    if hours:
        lines.append("Next hours: " + "; ".join(hours) + ".")
    for i, day in enumerate(found.days[:days]):
        try:
            its = date.fromisoformat(day.date)
        except ValueError:
            continue
        near = _day_near(its, today) if today is not None else _day(its)
        name = f"{_cap(near)} ({_day(its)})" if near in ("today", "tomorrow") else near
        lines.append(_weather_day(day, units, name, sun=i == 0))
    return lines


class GetWeatherTool(_LiveTool):
    """The tool ``get_weather``."""

    spec = ToolSpec(
        name="get_weather",
        description=("Get the weather now and the forecast for a place, with official warnings. Leave place out "
                     "for where the user is."),
        parameters={"type": "object", "properties": {
            "place": {"type": "string",
                      "description": ("A city, landmark, address or postal code, for example Paris, 60601 or "
                                      '"Big Ben, London".')},
            "days": {"type": "integer", "description": "Days of forecast, 1 to 10. Default 3."}},
            "required": []},
        kind="weather")

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        words = _strip_here(_text(args, *_PLACE_NAMES))
        return ("Checked the weather" if done else "Checking the weather"), \
            "" if geo_mod.is_here(words) else clean_name(words, 120)

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:
        kit = self.kit
        place, own, problem = await self._place(_strip_here(_text(args, *_PLACE_NAMES)))
        if place is None:
            return problem  # type: ignore[return-value]
        days = _days_of(args)
        found = await kit.live.weather.weather(place, days=days)
        units = kit.unit_set()
        lines = weather_lines(found, units, days=days, rough=self._rough(own))
        sources = _Sources(ctx)
        town = clean_name(place.label(), 70) or "this place"
        cite = sources.add(found.source_url, f"Weather for {town}")
        closing = _WEATHER_CLOSE.format(
            units="Temperatures are in °F with °C in brackets for now, wind in mph." if units.fahrenheit else
            ("Temperatures are in °C, wind in mph." if units.miles else "Temperatures are in °C, wind in km/h."))
        body = _fit(lines, ctx.budget_chars - len(closing) - 120)
        summary = _service_name(found.source)
        if found.now is not None and found.now.temp_c is not None:
            summary = f"{_temp(found.now.temp_c, units)} · {_cap(summary)}"
        return _finish(body, closing, sources, cite, _cap(summary))


# ---------------------------------------------------------------------------
# find_places
# ---------------------------------------------------------------------------

_WHAT_NAMES = ("what", "query", "q", "type", "kind", "category", "search", "name", "place_type", "keyword", "find",
               "business")
_NEAR_NAMES = ("near", "location", "where", "city", "around", "address", "place", "area", "zip", "postal_code")


def _what_and_near(args: dict) -> tuple[str, str]:
    """What to look for and where, also when the model put both into one argument
    ("coffee near Pike Place Market")."""
    what = _text(args, *_WHAT_NAMES)
    near = _text(args, *(name for name in _NEAR_NAMES if name != "place" or what))
    if not what:
        what = _text(args, "place")
        near = _text(args, *(name for name in _NEAR_NAMES if name != "place"))
    what = _strip_here(what)
    if geo_mod.is_here(what):  # ("near me" and nothing else: no words for a thing)
        what = ""
    if not near:
        both = _NEAR_SPLIT.match(what)
        if both is not None and not geo_mod.is_here(both.group("near")):
            what, near = both.group("what").strip(), both.group("near").strip()
    return what[:maps_mod.MAX_WHAT_CHARS], near


def _spot_line(number: str, spot: maps_mod.Spot, units: Units, *, far: bool) -> str:
    kind = f" ({spot.kind})" if spot.kind and spot.kind.lower() not in spot.name.lower() else ""
    way = f"{_distance(spot.distance_km, units)} {geo_mod.compass(spot.heading)}"
    where = ", ".join(part for part in (spot.address, spot.town if far or not spot.address else "") if part)
    line = f"{number} {spot.name}{kind}, {way}" + (f": {where}." if where else ".")
    extras = []
    if spot.cuisine:
        extras.append(f"Cuisine: {spot.cuisine}.")
    if spot.diet:
        extras.append(f"Diet options: {spot.diet}.")
    if spot.hours:
        extras.append(f"Hours: {spot.hours}.")
    if spot.phone:
        extras.append(f"Phone: {spot.phone}.")
    if spot.website:
        extras.append(f"Website: {spot.website}")
    return line + (" " + " ".join(extras) if extras else "")


def _google_line(number: str, spot: gmaps_mod.GoogleSpot, units: Units) -> str:
    kind = f" ({_name(spot.kind, 40)})" if spot.kind and spot.kind.lower() not in spot.name.lower() else ""
    line = (f"{number} {_name(spot.name, 100)}{kind}, {_distance(spot.distance_km, units)} "
            f"{geo_mod.compass(spot.heading)}" + (f": {_name(spot.address, 140)}." if spot.address else "."))
    extras = []
    if spot.closed:
        extras.append(f"It is {spot.closed}.")
    if spot.rating:
        extras.append(f"Rated {spot.rating:.1f} of 5 ({_plural(spot.ratings, 'rating')}).")
    if spot.price:
        extras.append(f"Price level: {spot.price}.")
    if spot.open_now is not None and not spot.closed:
        extras.append(("Open now" if spot.open_now else "Closed now")
                      + (f"; hours today: {_name(spot.today, 80)}." if spot.today else "."))
    if spot.phone:
        extras.append(f"Phone: {_name(spot.phone, 40)}.")
    if spot.website:
        extras.append(f"Website: {spot.website[:200]}")
    return line + (" " + " ".join(extras) if extras else "")


class FindPlacesTool(_LiveTool):
    """The tool ``find_places``."""

    spec = ToolSpec(
        name="find_places",
        description=("Find places on the map near a location: restaurants, shops, services, sights, or a place by "
                     "its name. Gives addresses, distances and opening hours where known."),
        parameters={"type": "object", "properties": {
            "what": {"type": "string",
                     "description": "What to look for, for example coffee, pharmacy, sushi restaurant, Costco."},
            "near": {"type": "string",
                     "description": ("A city, landmark, address or postal code. Leave out for where the user "
                                     "is.")}},
            "required": ["what"]},
        kind="places")

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        what, near = _what_and_near(args) if isinstance(args, dict) else ("", "")
        detail = what + (f" near {near}" if near and not geo_mod.is_here(near) else "")
        return ("Looked for places" if done else "Looking for places"), clean_name(detail, 120)

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:
        kit = self.kit
        what, near = _what_and_near(args)
        if not what:
            return _failed(MSG_NEEDS_WHAT, invalid=True)
        said = airports_mod.read(what)
        if said is not None and said.town and not near:  # ("Chicago airports")
            near = ", ".join(filter(None, (said.town, said.rest)))
        centre, own, problem = await self._place(near)
        if centre is None:
            return problem  # type: ignore[return-value]
        units = kit.unit_set()
        fields = self._airports(centre, own, units, ctx) if said is not None and not said.code else None
        if fields is not None:
            return fields
        if kit.google is not None and kit.google.ready("places"):
            try:
                spots = await kit.google.places(what, centre, country=kit.country(), now=kit.user_time())
            except LiveError:
                spots = []  # (the free services answer instead)
            if spots:
                return self._from_google(spots, what, centre, own, units, ctx)
        try:
            found = await kit.live.maps.nearby(what, centre, limit=MAX_PLACES)
        except LiveError as exc:
            if exc.kind != "notfound":
                raise
            return _failed(MSG_NEEDS_WHAT, invalid=True)
        where = _label(centre, 80)
        asked = _name(what, 60)
        origin = _from_where(centre)
        if not found.spots:
            nothing = MSG_NOTHING_NEAR.format(what=clean_name(asked, 60), radius=_distance(found.radius_km, units),
                                              place=clean_name(where, 80))
            # A name nothing nearby has may be a sight in another town, or a part of this one.
            elsewhere = None if found.kind else await self._elsewhere(what, centre)
            if elsewhere is None:
                note = _place_note(centre, "The search was around the center of")
                return self._nothing(nothing + (f" {clean_name(note, 480)}" if note else ""), "Nothing found")
            return self._far(elsewhere, centre, asked, where, origin, units, found.radius_km, ctx)
        # What is called just what was asked for comes first (``Nearby.exact``), and each group
        # the nearest first. Around Times Square a row of hotels named after Central Park stands
        # nearer than the park: by distance alone the park was the last line of eight.
        just = min(found.exact, len(found.spots))
        spots = sorted(found.spots[:just], key=_how_far) + sorted(found.spots[just:], key=_how_far)
        rough = self._rough(own)
        sources = _Sources(ctx)
        town = _name(centre.town(), 60).casefold()
        far = any(spot.town and spot.town.casefold() != town for spot in spots)  # (then every line names its town)
        rows = []
        for spot in spots:
            page = f"https://www.openstreetmap.org/{spot.osm}" if spot.osm else ""
            n = sources.add(page, spot.name) if page else 0
            rows.append(_spot_line(f"[{n}]" if n else "-", spot, units, far=far))
        count = len(rows)
        mixed = 0 < just < count  # (some are called just that and some only have the words)
        if found.sample:
            told = (f"{_plural(count, 'place')} out of those within {_distance(found.radius_km, units)}; there may "
                    "be nearer ones")
        elif found.picked:
            told = f"{_plural(count, 'place')} found, nearest first"
        elif mixed:
            told = f"{_plural(count, 'place')} found" if found.more else \
                f"{_plural(count, 'place')} within {_distance(found.radius_km, units)}"
        elif found.more:
            told = f"the {count} nearest, all within {_distance(spots[-1].distance_km, units)}" if count > 1 else \
                "the nearest one"
        else:
            told = f"{_plural(count, 'place')} within {_distance(found.radius_km, units)}, nearest first"
        head = [f'"{asked}" near {where} (OpenStreetMap; {told})']
        if found.far:
            head.append(f"(There is none within {_distance(maps_mod.WIDE_KM, units)}. These are the nearest "
                        "ones further out.)")
        if found.loose and found.kind:
            head.append(f'(Nothing matched "{asked}" itself. These are the nearest places of the kind '
                        f"{found.kind}.)")
        elif found.picked == "always":
            head.append("(These are the ones whose opening hours on the map say 24/7. Others may be open then too.)")
        elif found.picked:
            head.append("(Picked by what each place's entry on the map says: its name, cuisine, diet tags or brand. "
                        "Places the map does not describe that way are missing.)")
        elif mixed:
            front = "The first one is called just that." if just == 1 else \
                f"The first {just} are called just that, nearest first."
            head.append(f"({front} The others only have the words in their name; they are listed nearest first"
                        f"{', and there are more of them' if found.more else ''}.)")
        if rough:
            head.append(f"(Oracle knows the user's place only roughly, so distances are from the center of "
                        f"{_name(centre.town(), 60)}.)")
        note = _place_note(centre, "These are around the center of")
        if note:
            head.append(note)
        closing = _PLACES_CLOSE.format(origin=origin) + (_PLACES_WEB if self.kit.web else "")
        first = next((int(row[1:row.index("]")]) for row in rows if row.startswith("[")), 0)
        body = _fit(head + rows, ctx.budget_chars - len(closing) - 120)
        return _finish(body, closing, sources, first, f"{_plural(count, 'place')} · OpenStreetMap")

    def _from_google(self, spots: list[gmaps_mod.GoogleSpot], what: str, centre: Place, own: bool, units: Units,
                     ctx: ToolContext) -> ToolResult:
        """Google Maps' answer: its own order (the best match first), with ratings and hours."""
        origin = _from_where(centre)
        sources = _Sources(ctx)
        rows = []
        for spot in spots[:MAX_PLACES]:
            n = sources.add(spot.page, spot.name) if spot.page else 0
            rows.append(_google_line(f"[{n}]" if n else "-", spot, units))
        head = [f'"{_name(what, 60)}" near {_label(centre, 80)} (Google Maps; best match first)']
        if self._rough(own):
            head.append(f"(Oracle knows the user's place only roughly, so distances are from the center of "
                        f"{_name(centre.town(), 60)}.)")
        whole = _place_note(centre, "These are around the center of")
        if whole:
            head.append(whole)
        closing = _GOOGLE_PLACES_CLOSE.format(origin=origin)
        first = next((int(row[1:row.index("]")]) for row in rows if row.startswith("[")), 0)
        body = _fit(head + rows, ctx.budget_chars - len(closing) - 120)
        return _finish(body, closing, sources, first, f"{_plural(len(rows), 'place')} · Google Maps")

    def _airports(self, centre: Place, own: bool, units: Units, ctx: ToolContext) -> ToolResult | None:
        """The airports with airline flights around a place, from Oracle's own list: the map has every
        airstrip, and no word about which of them an airliner lands on. None when the list has
        none within a day's drive (the map may know an airfield there)."""
        fields = airports_mod.around(centre.lat, centre.lon)
        far = not fields
        if far:
            fields = airports_mod.around(centre.lat, centre.lon, geo_mod.LONG_WAY_KM)
            fields = sorted(fields, key=lambda pair: pair[1])[:3]
        if not fields:
            return None
        fields = sorted(fields[:MAX_PLACES], key=lambda pair: pair[1])
        reach = _distance(airports_mod.REACH_KM, units)
        count = _plural(len(fields), "airport")
        head = [f"Airports with airline flights near {_label(centre, 80)} (Oracle's own list; "
                f"{count if far else f'{count} within {reach}'}, nearest first)"]
        if far:
            head.append(f"(There is none within {reach}. These are the nearest ones further out.)")
        busiest = max((airport for airport, _ in fields), key=lambda airport: airport.size)
        if busiest is not fields[0][0]:
            head.append(f"(The busiest of them is {busiest.title}.)")
        if self._rough(own):
            head.append(f"(Oracle knows the user's place only roughly, so distances are from the center of "
                        f"{_name(centre.town(), 60)}.)")
        note = _place_note(centre, "These are around the center of")
        if note:
            head.append(note)
        rows = []
        for airport, km in fields:
            way = geo_mod.compass(geo_mod.bearing(centre.lat, centre.lon, airport.lat, airport.lon))
            town = airport.towns[0]
            rows.append(f"- {airport.title}, {_distance(km, units)} {way}{'' if town in airport.name else ': ' + town}.")
        closing = _AIRPORTS_CLOSE.format(origin=_from_where(centre))
        body = _fit(head + rows, ctx.budget_chars - len(closing) - 120)
        return _finish(body, closing, _Sources(ctx), 0, count)

    async def _elsewhere(self, what: str, centre: Place) -> Place | None:
        """The map's best match for a name anywhere (None: it knows none, or it is the centre
        itself)."""
        kit = self.kit
        try:
            place = await kit.live.geo.geocode(what, near=centre, country=kit.country())
        except LiveError:
            return None
        return None if geo_mod.haversine_km(centre.lat, centre.lon, place.lat, place.lon) < 0.05 else place

    def _far(self, place: Place, centre: Place, asked: str, where: str, origin: str, units: Units,
             radius_km: float, ctx: ToolContext) -> ToolResult:
        """The answer when no shop or sight nearby has the name but the map knows it as a place."""
        km = geo_mod.haversine_km(centre.lat, centre.lon, place.lat, place.lon)
        way = f"{_distance(km, units)} {geo_mod.compass(geo_mod.bearing(centre.lat, centre.lon, place.lat, place.lon))}"
        sources = _Sources(ctx)
        page = f"https://www.openstreetmap.org/?mlat={place.lat:.5f}&mlon={place.lon:.5f}&zoom=15"
        cite = sources.add(page, place.name or asked)
        detail = _name(place.detail, 100)
        lines = [f'No shop or sight called "{asked}" was found within {_distance(radius_km, units)} of {where}. '
                 "The map's best match for the name:",
                 f"[{cite}] {_label(place, 100)}, {way}" + (f": {detail}." if detail else ".")]
        note = _place_note(place, "This is")
        if note:
            lines.append(note)
        closing = _ELSEWHERE_CLOSE.format(origin=origin)
        body = _fit(lines, ctx.budget_chars - len(closing) - 120)
        return _finish(body, closing, sources, cite, f"{_distance(km, units)} away · OpenStreetMap")


# ---------------------------------------------------------------------------
# get_directions
# ---------------------------------------------------------------------------

_MODES = {
    "drive": "drive", "driving": "drive", "car": "drive", "by car": "drive", "auto": "drive", "vehicle": "drive",
    "road": "drive", "motorcycle": "drive", "taxi": "drive", "walk": "walk", "walking": "walk", "foot": "walk",
    "on foot": "walk", "by foot": "walk", "pedestrian": "walk", "hike": "walk", "run": "walk", "bike": "bike",
    "biking": "bike", "bicycle": "bike", "cycling": "bike", "cycle": "bike", "by bike": "bike",
}
_TRANSIT = frozenset({"transit", "public transit", "public transport", "public transportation", "mass transit", "bus",
                      "buses", "train", "trains", "subway", "metro", "rail", "light rail", "link light rail", "tram",
                      "streetcar", "ferry", "by bus", "by train", "underground", "tube"})
_FLIGHT = frozenset({"flight", "fly", "plane", "flying", "airplane", "by plane"})
_MODE_WORDS = {"drive": "By car", "walk": "On foot", "bike": "By bike"}
_MODE_HOW = {"drive": "by car", "walk": "on foot", "bike": "by bike"}
_MODE_ENGINES = {"drive": "fossgis_osrm_car", "walk": "fossgis_osrm_foot", "bike": "fossgis_osrm_bike"}
# The page of a way that OpenStreetMap's usual router would not give (it would show the ferry).
_LAND_ENGINES = {"drive": "fossgis_valhalla_car", "walk": "fossgis_valhalla_foot", "bike": "fossgis_valhalla_bicycle"}
LAND_SECONDS = 24.0  # a call that has taken this long already asks nobody for a way without a ferry
FERRY_SAVES = 10 * 60.0  # a ferry that saves less than this is not worth a word when the way without it is told
# A way that starts or ends further than this from the place itself says so. (A big park or an airport
# is a point in the middle of it, and the nearest road is often some hundred meters off.)
SHORT_OF_M = {"drive": 1_000.0, "walk": 400.0, "bike": 400.0}
# How long an airliner takes from gate to gate: this speed, and this much more. Nobody flies less far than this.
AIR_KMH, AIR_MORE, AIR_KM = 850.0, 45 * 60.0, 150.0


def _mode_of(args: dict) -> tuple[str, bool]:
    """(the way to travel, True when the model asked for a flight, which nobody here knows)."""
    words = _text(args, "mode", "by", "how", "transport", "travel_mode", "method", "type").lower().replace("_", " ")
    if words in _TRANSIT:
        return "transit", False
    return _MODES.get(words, "drive"), words in _FLIGHT


_CLOCK_TIME = re.compile(r"(?:at\s+)?(\d{1,2})(?:[:.h](\d{2}))?(?::\d{2})?\s*([ap])?\.?(?:m\.?)?", re.IGNORECASE)
_NOW = frozenset({"", "now", "right now", "asap", "immediately", "soon", "today"})


def trip_time(words: str, now: datetime) -> datetime | None:
    """"17:30", "5:30 pm", "tomorrow 9:00" or "2026-12-24 09:00" on the clock of ``now``, whose
    zone the answer has. A time by itself that is over today (by more than an hour) is
    tomorrow's. ``ValueError`` when it can't be read, None for "now"."""
    words = " ".join(words.lower().replace(",", " ").replace(" at ", " ").split())
    if words in _NOW:
        return None
    try:
        moment = datetime.fromisoformat(words.replace("z", "+00:00") if "t" in words and "tom" not in words else words)
        if ":" in words:
            return moment if moment.tzinfo is not None else moment.replace(tzinfo=now.tzinfo)
    except ValueError:
        pass
    day, rest, dated = now.date(), words, False
    if words.startswith(("tomorrow", "today", "tonight")):
        first, _, rest = words.partition(" ")
        day, dated = day + timedelta(days=first == "tomorrow"), True
    elif re.match(r"\d{4}-\d{2}-\d{2} ", words):
        day, rest, dated = date.fromisoformat(words[:10]), words[11:], True
    match = _CLOCK_TIME.fullmatch(rest.strip())
    if match is None or not (match.group(2) or match.group(3)):
        raise ValueError(words)
    hour, minute, half = int(match.group(1)), int(match.group(2) or 0), (match.group(3) or "").lower()
    if half:
        if not 1 <= hour <= 12:
            raise ValueError(words)
        hour = hour % 12 + (12 if half == "p" else 0)
    moment = datetime(day.year, day.month, day.day, hour, minute, tzinfo=now.tzinfo)
    return moment + timedelta(days=1) if not dated and moment < now - timedelta(hours=1) else moment


def _ride_line(ride: transit_mod.Ride, zone: tzinfo | None, units: Units) -> str:
    """One line of a trip: a walk, or "- 5:12 PM: bus 22 (CTA) toward Howard from Clark & Lake to Clark & Addison, 12
    stops, arrives 5:36 PM."."""
    if ride.vehicle == "walk":
        to = f" to {_name(ride.destination, 80)}" if ride.destination else " to the destination"
        return (f"- Walk {_distance(ride.metres / 1000, units)} ({_duration((ride.end - ride.start).total_seconds())})"
                f"{to}.")
    name = " ".join(part for part in (ride.vehicle, _name(ride.line, 60)) if part)
    line = f"- {_clock(ride.start.astimezone(zone))}: {name}"
    if ride.agency and ride.agency.casefold() != ride.line.casefold():
        line += f" ({_name(ride.agency, 60)})"
    if ride.headsign:
        line += f" toward {_name(ride.headsign, 60)}"
    line += f" from {_name(ride.origin, 80) or 'the start'}"
    if ride.platform:
        line += f", platform {_name(ride.platform, 20)},"
    line += f" to {_name(ride.destination, 80) or 'the destination'}"
    if ride.stops:
        line += f", {_plural(ride.stops, 'stop')}"
    line += f", arrives {_clock(ride.end.astimezone(zone))}."
    if ride.late is not None:
        line += (" Live: on time." if ride.late == 0 else
                 f" Live: {_plural(abs(ride.late), 'minute')} {'late' if ride.late > 0 else 'early'} (already counted).")
    for alert in ride.alerts:
        line += f" Notice: {_name(alert, 160)}."
    return line


_COMPASS_WORDS = {"N": "north", "NE": "northeast", "E": "east", "SE": "southeast", "S": "south", "SW": "southwest",
                  "W": "west", "NW": "northwest"}


def _crossing_words(crossings: list[maps_mod.Step]) -> str:
    """"a ferry", "2 ferries", "a car train", "a ferry and a car train"."""
    boats = sum(1 for step in crossings if step.kind == "ferry")
    trains = len(crossings) - boats
    parts = []
    if boats:
        parts.append("a ferry" if boats == 1 else f"{boats} ferries")
    if trains:
        parts.append("a car train" if trains == 1 else f"{trains} car trains")
    return " and ".join(parts)


def _ferry_note(route: maps_mod.Route, units: Units) -> str:
    """The line about the ferries and car trains of a way: the ones it takes, with the way that
    takes none (``Route.other``), or the ones it could take. "": there is nothing to say."""
    other = route.other
    crossings = route.crossings or (other.crossings if other is not None else [])
    if not crossings:
        return ""
    names = "; ".join(dict.fromkeys(_name(step.text, 80) for step in crossings if step.text))
    which = f"{_crossing_words(crossings)}{': ' + names if names else ''}"
    if not route.crossings:
        if other is None or route.seconds - other.seconds < FERRY_SAVES:
            return ""
        return (f"(There is also a way that takes {which}. It is {_distance(other.metres / 1000, units)} long and takes "
                f"about {_duration(other.seconds)}, plus the wait to board. Sailing times and the fare are not known.)")
    without = (f" Without {'it' if len(crossings) == 1 else 'them'} the way is {_distance(other.metres / 1000, units)} "
               f"long and takes about {_duration(other.seconds)}.") if other is not None else ""
    return (f"(This way takes {which}. That is {_distance(route.crossing_metres / 1000, units)} and about "
            f"{_duration(route.crossing_seconds)} of the totals above. Sailing times, the wait to board and the fare "
            f"are not known.{without})")


def _ends_notes(route: maps_mod.Route, origin: Place, destination: Place, units: Units) -> list[str]:
    """What to say when the way does not start or end at the place itself but at the nearest road
    or path it can use: the Statue of Liberty stands on an island, and no path leads there."""
    enough = SHORT_OF_M[route.mode]
    ways = "road" if route.mode == "drive" else "path"
    return [f"(The route {verb} {_distance(off / 1000, units)} from {_name(end.name or _label(end, 80), 80)}, at the "
            f"nearest {ways} it can use. What lies between, water or open ground, is not part of it.)"
            for verb, off, end in (("starts", route.start_off, origin), ("ends", route.end_off, destination))
            if off > enough]


def _flight_note(origin: Place, destination: Place, units: Units) -> str:
    """What to say to somebody who asked for a flight between two places: how long it takes, to the
    nearest quarter of an hour, and which airports it would be between."""
    km = geo_mod.haversine_km(origin.lat, origin.lon, destination.lat, destination.lon)
    if km < AIR_KM:
        return MSG_NO_FLIGHTS
    took = _duration(round((km / AIR_KMH * 3600 + AIR_MORE) / 900) * 900)
    said = [MSG_NO_FLIGHTS, MSG_AIR_TIME.format(apart=_distance(km, units), time=took)]
    fields = [_name(end.name, 80) if end.kind == "airport" else
              next((airport.title for airport, _ in airports_mod.around(end.lat, end.lon)), "")
              for end in (origin, destination)]
    if all(fields) and fields[0] != fields[1] and {origin.kind, destination.kind} != {"airport"}:
        said.append(MSG_AIR_ENDS.format(origin=fields[0], destination=fields[1]))
    return " ".join(said)


_BY_MARK = re.compile(r"Terminal \w+(?:\.\d)?(?: \(\w+\))?")  # "Terminal 2E", "Terminal 5 (international)"
_DIGITS = re.compile(r"\d*")
MOST_MARKS, MOST_NAMED = 15, 4  # terminals of an airport that are listed


def _listing(names: list[str]) -> str:
    """"A, B and C"."""
    return " and ".join(filter(None, (", ".join(names[:-1]), *names[-1:])))


def _about_terminal(spots: list[maps_mod.Spot], airport: Place) -> str:
    """Where at an airport a way begins or ends, to be read after "The route goes to". ``spots``:
    its terminals, the one the way leads to first (``Maps.terminals``); ``airport``: with the one
    that was asked for (``Place.detail``)."""
    if not spots:
        return ("the middle of the airport. The map does not say where the terminal is; signs lead to it from "
                "there.")
    name, *others = [_name(spot.name, 60) for spot in spots]
    there = f"{_terminals([name]) or 'the terminal'}."
    if is_terminal(name, airport.detail):
        return there
    # ("Denver International terminal" is the terminal of Denver International.)
    lost = airport.detail and not (airport.detail == "International Terminal" and " International" in airport.name)
    also = f"{_terminals(others)}; the airline says which terminal a flight uses" if others else ""
    if lost:
        return (f"{there} {_cap(_terminals([_name(airport.detail, 40)]))} was not found on the map"
                f"{', which also has ' + also if also else ''}.")
    return f"{there} On the map the airport also has {also}." if also else there


def _terminals(names: list[str]) -> str:
    """"Terminals 1, 2 and 5B as well as the North Terminal"."""
    marks = [name.removeprefix("Terminal ") for name in names if _BY_MARK.fullmatch(name)]
    marks.sort(key=lambda mark: (int(_DIGITS.match(mark).group() or 99), mark))  # type: ignore[union-attr]
    rest = [f"the {name}" if name.lower().endswith(" terminal") else name
            for name in sorted(names) if not _BY_MARK.fullmatch(name)]
    marked = f"Terminal{'s' if len(marks) > 1 else ''} {_listing(marks[:MOST_MARKS])}" if marks else ""
    return " as well as ".join(filter(None, (marked, _listing(rest[:MOST_NAMED]))))


def _step_line(step: maps_mod.Step, units: Units) -> str:
    """One line of a route (see ``maps.Step`` for the kinds)."""
    far = _distance(step.metres / 1000, units)
    if step.kind == "gap":
        return f"… ({_plural(step.turns, 'more turn')}, {far}) …"
    if step.kind == "paths":
        return f"- {far} along paths and sidewalks without a name ({_plural(step.turns, 'turn')})"
    if step.kind in maps_mod.CROSSINGS:
        what = "the ferry" if step.kind == "ferry" else "the car train"
        took = f", about {_duration(step.seconds)}" if step.seconds >= 60 else ""
        return f"- Take {what}{' ' + _name(step.text, 80) if step.text else ''} ({far}{took})"
    return f"- {step.text}" + (f" ({far})" if step.metres >= 20 else "")


class GetDirectionsTool(_LiveTool):
    """The tool ``get_directions``."""

    spec = ToolSpec(
        name="get_directions",
        description=("Get the way between two places by car, on foot or by bike, or by public transit (bus, train, "
                     "ferry) with lines, stops and departure times."),
        parameters={"type": "object", "properties": {
            "to": {"type": "string", "description": "Where to go: an address, a place's name or a city."},
            "from": {"type": "string", "description": "Where to start. Leave out for where the user is."},
            "mode": {"type": "string", "enum": ["drive", "transit", "walk", "bike"], "description": "Default drive."},
            "depart_at": {"type": "string",
                          "description": "Transit only: when to leave, HH:MM or YYYY-MM-DD HH:MM."},
            "arrive_by": {"type": "string", "description": "Transit only: when to be there, instead of depart_at."}},
            "required": ["to"]},
        kind="route")

    @staticmethod
    def _ends(args: dict) -> tuple[str, str]:
        return (_text(args, "to", "destination", "end", "dest", "to_place", "place", "target"),
                _text(args, "from", "origin", "start", "from_place", "source", "starting_point"))

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        to, start = self._ends(args) if isinstance(args, dict) else ("", "")
        detail = (f"{start} to {to}" if start and not geo_mod.is_here(start) else f"to {to}") if to else ""
        return ("Got directions" if done else "Getting directions"), clean_name(detail, 120)

    @staticmethod
    def _no_way(text: str, origin: Place, destination: Place) -> str:
        """The reply when there is no way, with what is to know about the two places it was looked
        for between (a state, or a name that several places have, may have been taken wrong)."""
        notes = (_place_note(origin, "The search was for a way from"),
                 _place_note(destination, "The search was for a way to"))
        return " ".join([text, *(clean_name(note, 480) for note in notes if note)])

    async def _to_namesake(self, start: str, to: str, origin: Place, destination: Place,
                           mode: str) -> tuple[str, Place, Place, maps_mod.Route] | None:
        """No way leads from the one place to the other. Is there one when a name is taken for
        another town that has it? ("Paris", asked for in Dallas: France is across an ocean, and
        there is a Paris in Texas.) (What to say about it, the two ends, the way), or None."""
        geo = self.kit.live.geo
        tries = [("to", destination, origin, town) for town in await geo.namesakes(to, destination, origin)]
        tries += [("from", origin, town, destination) for town in await geo.namesakes(start, origin, destination)]
        tries.sort(key=lambda each: geo_mod.haversine_km(each[2].lat, each[2].lon, each[3].lat, each[3].lon))
        for word, gone, begin, end in tries[:2]:
            try:
                route = await self.kit.live.maps.route(begin, end, mode)
            except LiveError as exc:
                if exc.kind == "notfound":
                    continue
                return None
            taken = end if word == "to" else begin
            return (f"(There is no way {_MODE_HOW[mode]} {word} {_label(gone, 80)}. This is the way {word} "
                    f"{_label(taken, 80)}, another place of that name.)", begin, end, route)
        return None

    async def _nearest(self, words: str, start: Place, doors: dict[Place, str]) -> Place | None:
        """The place to go to when the words ask for one of many ("the nearest gas station",
        "Costco", "a pharmacy near Union Station"): the nearest one to ``start``, or to the
        place they name. What there is to say about it goes into ``doors``. None when the words
        are the name of one place, or the map has nothing like it around."""
        asked = maps_mod.one_of(words) if airports_mod.read(words) is None else None
        if asked is None:
            return None
        what, near = asked
        kit = self.kit
        try:
            centre = await kit.live.geo.geocode(near, near=start, country=kit.country()) if near else start
            found = await kit.live.maps.nearby(what, centre, limit=MAX_PLACES)
        except LiveError:
            return None
        if not found.spots or found.loose or found.sample:
            return None
        spot, *more = (sorted(found.spots[:found.exact], key=_how_far)
                       + sorted(found.spots[found.exact:], key=_how_far))
        units = kit.unit_set()
        text = (f'the nearest match for "{_name(what, 60)}" on the map, in a straight line'
                f"{f' from {_label(centre, 60)}' if near else ''}: {_spot_line('', spot, units, far=True).strip()}")
        others = [f"{_name(one.name, 60)} ({_distance(one.distance_km, units)} {geo_mod.compass(one.heading)})"
                  for one in more[:2]]
        if others:
            text += f" The next nearest: {_listing(others)}."
        place = Place(name=spot.name, lat=spot.lat, lon=spot.lon, locality=spot.town, kind="poi", detail=spot.address,
                      source="nominatim")
        doors[place] = text
        return place

    async def _at_terminal(self, place: Place, doors: dict[Place, str]) -> Place:
        """An airport with the point of its terminal, where a way can end: its own is the middle of
        the airfield, and the nearest road to that can be one behind the runways. What there is
        to say about it goes into ``doors``. Any other place stays as it is."""
        if place.kind != "airport":
            return place
        spots = await self.kit.live.maps.terminals(place)
        there = replace(place, detail="")
        if spots:
            there = replace(place, lat=spots[0].lat, lon=spots[0].lon, detail=spots[0].name)
        doors[there] = _about_terminal(spots, place)
        return there

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:
        kit = self.kit
        clock = asyncio.get_running_loop().time
        began = clock()
        to, start = self._ends(args)
        home = bool(to) and geo_mod.is_here(to)  # ("from the airport to here": the way to the user)
        if not to or (home and geo_mod.is_here(start)):
            return _failed(MSG_NEEDS_TO, invalid=True)
        # The end that is the user's own place (or the start, when neither is) is found first: the
        # other one is then looked for near it.
        doors: dict[Place, str] = {}  # what there is to say about an end, after "The route goes to"
        here = kit._here()
        first, own, problem = None, False, None
        if here is not None and not home:
            first = await self._nearest(start, here, doors)
        if first is None:
            first, own, problem = await self._place("" if home else start)
        if first is None:
            return problem  # type: ignore[return-value]
        words = start if home else to
        try:
            second = await self._nearest(words, first, doors) or \
                await kit.live.geo.geocode(words, near=first, country=kit.country())
        except LiveError as exc:
            if exc.kind != "notfound":
                raise
            return _failed(MSG_NO_PLACE.format(words=clean_name(words, 80)), step=STEP_NO_PLACE)
        origin, destination = (second, first) if home else (first, second)
        mode, flight = _mode_of(args)
        a, b = _label(origin, 80), _label(destination, 80)
        if geo_mod.haversine_km(origin.lat, origin.lon, destination.lat, destination.lon) < 0.03:
            return ToolResult(text=MSG_SAME_PLACE.format(origin=clean_name(a, 80), destination=clean_name(b, 80)),
                              summary="The same place")
        origin, destination = await asyncio.gather(self._at_terminal(origin, doors), self._at_terminal(destination, doors))
        if mode == "transit":
            return await self._transit(args, origin, destination, a, b, home, first if self._rough(own) else None, doors,
                                       ctx)
        units = kit.unit_set()
        crow = geo_mod.haversine_km(origin.lat, origin.lon, destination.lat, destination.lon)
        by_air = _flight_note(origin, destination, units) if flight else ""
        elsewhere = ""
        try:
            route = await kit.live.maps.route(origin, destination, mode)
        except LiveError as exc:
            if exc.kind != "notfound":
                raise
            # (Somebody who asks for a flight means the place across the ocean.)
            found = None if flight else await self._to_namesake(start, to, origin, destination, mode)
            if found is None:
                none = MSG_NO_ROUTE.format(mode=_MODE_HOW[mode], origin=clean_name(a, 80), destination=clean_name(b, 80),
                                           apart=_distance(crow, units))
                return ToolResult(text=self._no_way(f"{none} {by_air}".strip(), origin, destination), summary="No route")
            elsewhere, origin, destination, route = found
            a, b = _label(origin, 80), _label(destination, 80)
        if route.crossings and clock() - began < LAND_SECONDS:
            route = await kit.live.maps.on_land(route, origin, destination)
        whose = "Transitous, from OpenStreetMap" if route.service == "transitous" else "OpenStreetMap routing"
        lines = [f"{_MODE_WORDS[mode]} from {a} to {b} ({whose})"]
        if flight:
            lines.append(f"({by_air} This is the way by car.)")
        if elsewhere:
            lines.append(elsewhere)
        if self._rough(own):
            lines.append(f"(Oracle knows the user's place only roughly, so the route {'ends' if home else 'starts'} "
                         f"at the center of {_name(first.town(), 60)}. "
                         f"{'An' if home else 'A start'} address makes it exact.)")
        for end, this, there in ((origin, "The route starts in", "The route starts at"),
                                 (destination, "The route goes to", "The route goes to")):
            note = _place_note(end, this)
            if note:
                lines.append(note)
            if end in doors:
                lines.append(f"({there} {doors[end]})")
        time_note = " without traffic" if mode == "drive" else ""
        lines.append(f"Distance: {_distance(route.metres / 1000, units)}. Time: about {_duration(route.seconds)}"
                     f"{time_note}.")
        traffic = None
        if mode == "drive" and not flight and kit.google is not None and kit.google.ready("routes"):
            try:
                traffic = await kit.google.drive(origin, destination)
            except LiveError:
                traffic = None  # (the time without traffic is still right)
        if traffic is not None:
            lines.append(f"With the traffic right now (Google Maps): about {_duration(traffic.seconds)}, "
                         f"{_distance(traffic.metres / 1000, units)}"
                         f"{' by ' + _name(traffic.via, 80) if traffic.via else ''}.")
        lines.extend(_ends_notes(route, origin, destination, units))
        ferries = _ferry_note(route, units)
        if ferries:
            lines.append(ferries)
        if route.unnamed_metres > 0 and route.unnamed_metres >= route.metres / 2:
            crow = geo_mod.haversine_km(origin.lat, origin.lon, destination.lat, destination.lon)
            way = geo_mod.compass(geo_mod.bearing(origin.lat, origin.lon, destination.lat, destination.lon))
            way = _COMPASS_WORDS.get(way, way)
            lines.append("(Most of this way follows paths and sidewalks that have no name on the map, so there is "
                         f"little to tell turn by turn. In a straight line the destination is "
                         f"{_distance(crow, units)} {way} of the start.)")
        if route.via:
            lines.append(f"{'Main roads' if mode == 'drive' else 'Along'}: {route.via}.")
        lines.extend(_step_line(step, units) for step in route.steps)
        if route.steps:
            short = route.end_off > SHORT_OF_M[route.mode]
            at = f", {_name(destination.detail, 60)}" if destination.kind == "airport" and destination.detail else ""
            lines.append(f"- The route ends here, {_distance(route.end_off / 1000, units)} from "
                         f"{_name(destination.name or b, 80)}." if short else
                         f"- Arrive at {_name(destination.name or b, 80)}{at}.")
        sources = _Sources(ctx)
        usual = route.service != "transitous" and (route.other is None or bool(route.crossings))
        page = (f"https://www.openstreetmap.org/directions?engine={(_MODE_ENGINES if usual else _LAND_ENGINES)[mode]}"
                f"&route={origin.lat:.4f}%2C{origin.lon:.4f}%3B{destination.lat:.4f}%2C{destination.lon:.4f}")
        cite = sources.add(page, f"Route to {clean_name(destination.name or b, 70)}")
        closing = _TRAFFIC_CLOSE if traffic is not None else _ROUTE_CLOSE
        body = _fit(lines, ctx.budget_chars - len(closing) - 120)
        summary = (f"{_distance(route.metres / 1000, units)} · "
                   f"{_duration(traffic.seconds if traffic is not None else route.seconds)}")
        return _finish(body, closing, sources, cite, summary)

    async def _transit(self, args: dict, origin: Place, destination: Place, a: str, b: str, home: bool,
                       rough: Place | None, doors: dict[Place, str], ctx: ToolContext) -> ToolResult:
        """By bus, train and ferry: Google Maps when the owner has a key for it, else Transitous."""
        kit = self.kit
        name = origin.timezone if geo_mod.zone(origin.timezone) is not None else await kit.live.geo.timezone_of(origin)
        zone = geo_mod.zone(name) or kit.user_time().tzinfo
        now = kit.user_time().astimezone(zone)
        by = _text(args, "arrive_by", "arrival_time", "arrive_at", "arrival", "arrive")
        try:
            when = trip_time(by or _text(args, "depart_at", "departure_time", "depart", "leave_at", "departure", "when",
                                         "time"), now)
        except ValueError:
            return _failed(MSG_BAD_TIME, invalid=True, step="The time couldn't be read")
        arrive = bool(by) and when is not None
        trips: list[transit_mod.Trip] = []
        if kit.google is not None and kit.google.ready("routes"):
            try:
                trips = await kit.google.transit(origin, destination, when, arrive=arrive, now=now)
            except LiveError:
                trips = []  # (the free service is asked instead)
        if not trips:
            trips = await kit.live.transit.plan(origin, destination, when, arrive=arrive)
        said = "leaving now" if when is None else (f"{'arriving by' if arrive else 'leaving at'} {_clock(when)} "
                                                   f"{_day_near(when.date(), now.date())}")
        page = ("https://www.google.com/maps/dir/?api=1&travelmode=transit&origin="
                f"{origin.lat:.5f}%2C{origin.lon:.5f}&destination={destination.lat:.5f}%2C{destination.lon:.5f}")
        if not trips:
            none = MSG_NO_TRANSIT.format(origin=clean_name(a, 80), destination=clean_name(b, 80), when=said)
            return ToolResult(text=self._no_way(none, origin, destination), summary="No connection found")
        units = kit.unit_set()
        service = "Google Maps" if trips[0].service == gmaps_mod.SERVICE else "Transitous"
        zone = geo_mod.zone(trips[0].zone) or zone
        lines = [f"By public transport from {a} to {b}, {said} ({service})"]
        if rough is not None:
            lines.append(f"(Oracle knows the user's place only roughly, so the trip {'ends' if home else 'starts'} at the "
                         f"center of {_name(rough.town(), 60)}. An address or a stop's name makes it exact.)")
        for end, this, there in ((origin, "The trip starts in", "The trip starts at"),
                                 (destination, "The trip goes to", "The trip goes to")):
            whole = _place_note(end, this)
            if whole:
                lines.append(whole)
            if end in doors:
                lines.append(f"({there} {doors[end]})")
        for number, trip in enumerate(trips, start=1):
            start, end = trip.start.astimezone(zone), trip.end.astimezone(zone)
            changes = len(trip.vehicles) - 1
            lines.append(f"Option {number}: leave {_clock(start)}"
                         f"{'' if start.date() == now.date() else ' ' + _day_near(start.date(), now.date())}, arrive "
                         f"{_clock(end)}{'' if end.date() == start.date() else ' ' + _day_near(end.date(), now.date())}, "
                         f"{_duration(trip.seconds)}, {_plural(changes, 'change') if changes else 'no changes'}"
                         f"{', fare ' + _name(trip.fare, 20) if trip.fare else ''}")
            lines.extend(_ride_line(ride, zone, units) for ride in trip.rides)
        sources = _Sources(ctx)
        cite = sources.add(page, f"Transit to {clean_name(destination.name or b, 60)} (opens in Google Maps)")
        closing = _TRANSIT_CLOSE.format(service=service)
        if service == "Transitous":
            sources.add("https://transitous.org/sources/", "Transitous: where the timetables come from")
        body = _fit(lines, ctx.budget_chars - len(closing) - 120)
        best = trips[0]
        used = " → ".join(clean_name(ride.line or ride.vehicle, 24) for ride in best.vehicles[:4])
        return _finish(body, closing, sources, cite, f"{used} · {_duration(best.seconds)}")


# ---------------------------------------------------------------------------
# get_time
# ---------------------------------------------------------------------------

# How people name a time zone -> the tz database's name for the zone they mean.
_ZONES: dict[str, str] = {}
for _zone, _words in (
    ("UTC", "utc|z|zulu|universal time|coordinated universal time"),
    ("Etc/GMT", "gmt|greenwich mean time"),
    ("America/New_York", "est|edt|et|eastern|eastern time|us eastern|new york time"),
    ("America/Chicago", "cst|cdt|ct|central|central time|us central"),
    ("America/Denver", "mst|mdt|mt|mountain|mountain time|us mountain"),
    ("America/Los_Angeles", "pst|pdt|pt|pacific|pacific time|us pacific"),
    ("America/Anchorage", "akst|akdt|alaska time"),
    ("Pacific/Honolulu", "hst|hawaii time"),
    ("Europe/London", "bst|uk time|british time|london time"),
    ("Europe/Paris", "cet|cest|central european time"),
    ("Europe/Athens", "eet|eest|eastern european time"),
    ("Europe/Lisbon", "wet|west|western european time"),
    ("Europe/Moscow", "msk|moscow time"),
    ("Asia/Kolkata", "ist|india time|indian standard time"),
    ("Asia/Tokyo", "jst|japan time"),
    ("Asia/Seoul", "kst|korea time"),
    ("Asia/Shanghai", "china time|beijing time|china standard time"),
    ("Asia/Singapore", "sgt|singapore time"),
    ("Asia/Hong_Kong", "hkt|hong kong time"),
    ("Asia/Dubai", "gst|gulf time"),
    ("Asia/Karachi", "pkt"),
    ("Australia/Sydney", "aest|aedt|australian eastern time|sydney time"),
    ("Australia/Adelaide", "acst|acdt"),
    ("Australia/Perth", "awst"),
    ("Pacific/Auckland", "nzst|nzdt|new zealand time"),
    ("America/Sao_Paulo", "brt|brasilia time"),
    ("America/Argentina/Buenos_Aires", "art|argentina time"),
    ("Africa/Johannesburg", "sast|south africa time"),
    ("Africa/Lagos", "wat"),
    ("Africa/Nairobi", "eat"),
):
    for _word in _words.split("|"):
        _ZONES[_word] = _zone
_OFFSET = re.compile(r"(?:utc|gmt)?\s*([+\-−])\s*(\d{1,2})(?::?(\d{2}))?", re.IGNORECASE)


def zone_named(words: str) -> tuple[tzinfo | None, str]:
    """(the time zone these words name by themselves, how to call it) or (None, ""): "EST",
    "UTC+5:30", "Europe/Paris". A city is not one of them; it is looked up on the map."""
    plain = " ".join(words.lower().replace(".", "").split())
    plain = re.sub(r"\s+(?:time ?zone|zone)$", "", plain)
    name = _ZONES.get(plain)
    if name is not None:
        found = geo_mod.zone(name)
        if found is not None:
            said = " ".join(words.split())
            said = said.upper() if len(plain) <= 5 else said
            return found, name if said.upper() in (name.upper(), "GMT") else f"{said} ({name})"
    offset = _OFFSET.fullmatch(plain)
    if offset is not None:
        hours, minutes = int(offset.group(2)), int(offset.group(3) or 0)
        if hours <= 14 and minutes < 60:
            delta = timedelta(hours=hours, minutes=minutes)
            delta = -delta if offset.group(1) in "-−" else delta
            return timezone(delta), _offset_text(delta)
    if "/" in words:
        for form in (words.strip(), "/".join("_".join(w.capitalize() for w in part.replace(" ", "_").split("_"))
                                              for part in words.strip().split("/"))):
            found = geo_mod.zone(form)
            if found is not None:
                return found, form
    return None, ""


def _gap_text(there: timedelta, here: timedelta) -> str:
    minutes = int((there - here).total_seconds() // 60)
    if minutes == 0:
        return "the same time as the user's clock"
    hours, rest = divmod(abs(minutes), 60)
    size = _plural(hours, "hour") if hours else ""
    if rest:
        size = (size + " " if size else "") + f"{rest} minutes"
    return f"{size} {'ahead of' if minutes > 0 else 'behind'} the user's clock"


class GetTimeTool(_LiveTool):
    """The tool ``get_time``."""

    spec = ToolSpec(
        name="get_time",
        description="Get the current date and time in another place or time zone.",
        parameters={"type": "object", "properties": {
            "place": {"type": "string",
                      "description": "A city, a country or a time zone, for example Tokyo, India or UTC."}},
            "required": ["place"]},
        kind="clock")

    _NAMES = ("place", "location", "city", "timezone", "time_zone", "zone", "tz", "where", "country", "query", "q")

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        words = _text(args, *self._NAMES)
        return ("Checked the time" if done else "Checking the time"), \
            "" if geo_mod.is_here(words) else clean_name(words, 120)

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:
        kit = self.kit
        words = _text(args, *self._NAMES)
        words = re.sub(r"^(?:(?:current|local|the)\s+)*time\s+(?:in|at|for)\s+", "", words, flags=re.IGNORECASE)
        now = kit.user_time()
        if geo_mod.is_here(words):  # (no place, or "here": the computer's own clock answers, wherever it is)
            text = (f"The user's own clock says {_clock(now)} on {texts.date_text(now.date())} "
                    f"({_offset_text(now.utcoffset())}).")
            return ToolResult(text=text, summary=_clock(now))
        zone, called = zone_named(words)
        label, note = called, ""
        if zone is None:
            place, _own, problem = await self._place(words)
            if place is None:
                return problem  # type: ignore[return-value]
            note = _place_note(place, "This is the time in", "another part of it can be in another time zone")
            if geo_mod.whole(place) == "country" and place.country_code not in geo_mod.SEVERAL_CLOCKS:
                note = ""  # (one clock for the whole country: the capital's time is the answer)
            name = place.timezone if geo_mod.zone(place.timezone) is not None else \
                await kit.live.geo.timezone_of(place)
            zone = geo_mod.zone(name)
            if zone is None:
                return _failed(_cap(MSG_FAILED.format(service="the time zone lookup")),
                               step="The place's time zone couldn't be found.")
            label = _label(place, 80)
        there = now.astimezone(zone)
        short = there.tzname() or ""
        offset = _offset_text(there.utcoffset())
        extra = ", ".join(part for part in (short if short.isalpha() and short != offset else "", offset) if part)
        gap = _gap_text(there.utcoffset() or timedelta(0), now.utcoffset() or timedelta(0))
        body = (f"In {label} it is {_clock(there)} on {texts.date_text(there.date())} ({extra}). That is {gap} "
                f"({_clock(now)} on {texts.date_text(now.date())}).")
        if note:
            body += "\n" + note
        text = wrap_untrusted(LABEL, body) + "\nThis comes from the computer's clock and the time zone tables."
        return ToolResult(text=text, summary=f"{_clock(there)}, {_day(there.date())}")


# ---------------------------------------------------------------------------
# convert_currency
# ---------------------------------------------------------------------------

_AMOUNT = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?|[-+]?\.\d+")
_PAIR = re.compile(r"^\s*(?P<front>.+?)\s+(?:to|in|into|->|=|as)\s+(?P<quote>.+?)\s*$", re.IGNORECASE)
# Words around a question about money that name no currency: "convert 100 dollars into euros",
# "how much is 100 USD in EUR today?", and the other way round, "how many euros is 100 dollars".
_MONEY_LEAD = re.compile(r"^\s*(?:please\s+)?(?:convert|exchange|change|how much (?:is|are)|what(?:'s| is| are)|"
                         r"(?:the\s+)?value of)\s+", re.IGNORECASE)
_MONEY_TAIL = re.compile(r"(?:\s+(?:worth|please|today|now|right now))*[\s?.!]*$", re.IGNORECASE)
_HOW_MANY = re.compile(r"^\s*how many\s+(?P<quote>.+?)\s+(?:is|are|for|in|per|to|equals?|makes?)\s+(?P<base>.+?)\s*$",
                       re.IGNORECASE)
_ARTICLE = re.compile(r"^(?:an?|one|the)\s+", re.IGNORECASE)
_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mil": 1e6, "million": 1e6, "bn": 1e9, "b": 1e9, "billion": 1e9}
_RATE_PAGES = {
    "frankfurter": ("https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/"
                    "index.en.html", "European Central Bank reference rates"),
    "er-api": ("https://www.exchangerate-api.com/", "ExchangeRate-API"),
    "coinbase": ("https://www.coinbase.com/converter/{base}/{quote}", "Coinbase"),
    "coingecko": ("https://www.coingecko.com/", "CoinGecko"),
}


def _number_of(text: str) -> tuple[float | None, str]:
    """(the number in the words, the words without it): "$1,200.50" is (1200.5, "$"), "2k eur" is
    (2000.0, "eur")."""
    found = _AMOUNT.search(text)
    if found is None:
        return None, text
    try:
        value = float(found.group().replace(",", ""))
    except ValueError:
        return None, text
    rest = (text[:found.start()] + " " + text[found.end():]).strip()
    scale = re.match(r"(k|thousand|mil|million|bn|billion|m|b)\b", rest, re.IGNORECASE)
    if scale is not None:
        value *= _SCALE[scale.group(1).lower()]
        rest = rest[scale.end():].strip()
    return value, rest


def _money_args(args: dict) -> tuple[float, str, str]:
    """(the amount, the words of the currency it is in, the words of the currency wanted)."""
    base = _text(args, "from", "from_currency", "base", "source", "currency", "from_code", "have")
    quote = _text(args, "to", "to_currency", "target", "quote", "into", "to_code", "want")
    amount: float | None = None
    raw = _text(args, "amount", "value", "quantity", "number", "sum", "query", "q", "text")
    if raw:
        raw = _MONEY_TAIL.sub("", _MONEY_LEAD.sub("", raw), count=1)
        many = _HOW_MANY.match(raw) if not (base or quote) else None
        if many is not None:  # "how many euros is 100 dollars": the currency wanted comes first
            quote, raw = many.group("quote"), many.group("base")
        pair = _PAIR.match(raw) if not (base and quote) else None
        if pair is not None:  # the whole question in one argument: "100 USD to EUR", "2k eur in usd"
            amount, rest = _number_of(pair.group("front"))
            base, quote = base or rest, quote or pair.group("quote")
        else:
            amount, rest = _number_of(raw)
            if rest and not base:
                base = rest
    if amount is None and base:  # "100 USD" as the currency
        inside, rest = _number_of(base)
        if inside is not None and rest:
            amount, base = inside, rest
    base, quote = (_ARTICLE.sub("", words.strip(" ?!.,")) for words in (base, quote))  # ("a dollar", "one euro")
    return (amount if amount is not None and amount == amount else 1.0), base, quote


class ConvertCurrencyTool(_LiveTool):
    """The tool ``convert_currency``."""

    spec = ToolSpec(
        name="convert_currency",
        description="Convert an amount of money to another currency at the current rate. Knows cryptocurrencies.",
        parameters={"type": "object", "properties": {
            "amount": {"type": "string", "description": "The amount, for example 100."},
            "from": {"type": "string", "description": "The currency it is in: a code or a name, like USD or euro."},
            "to": {"type": "string", "description": "The currency wanted, like JPY, pounds or bitcoin."}},
            "required": ["from", "to"]},
        kind="money")

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        amount, base, quote = _money_args(args) if isinstance(args, dict) else (1.0, "", "")
        base, quote = (money_mod.currency_code(words) or words for words in (base, quote))
        detail = f"{_amount(amount)} {base} to {quote}" if base and quote else ""
        return ("Converted currency" if done else "Converting currency"), clean_name(detail, 120)

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:
        kit = self.kit
        amount, base_words, quote_words = _money_args(args)
        if not base_words or not quote_words:
            return _failed(MSG_NEEDS_CURRENCIES, invalid=True)
        codes = []
        for words in (base_words, quote_words):
            code = money_mod.currency_code(words)
            if not code:
                return _failed(MSG_UNKNOWN_CURRENCY.format(words=clean_name(words, 40)), invalid=True)
            codes.append(code)
        base, quote = codes
        if abs(amount) > 1e15:
            amount = 1.0
        try:
            rate = await kit.live.money.rate(base, quote)
        except LiveError as exc:
            if exc.kind != "notfound":
                raise
            return ToolResult(text=MSG_NO_RATE.format(base=base, quote=quote), summary="No rate")
        result = amount * rate.rate
        if rate.service == "frankfurter":
            day = _rate_day(rate.when)
            origin = f"the European Central Bank's reference rate{' of ' + day if day else ''}"
        elif rate.live:
            origin = f"{_cap(_service_name(rate.service))}'s market rate of this moment"
        elif rate.service:
            origin = f"{_cap(_service_name(rate.service))}'s daily rate"
        else:
            origin = "the same currency"
        if 0 < rate.rate < 0.001:  # ("1 JPY = 0.000000067 BTC" says less than "1 BTC = 14,925,373 JPY")
            unit = f"1 {quote} = {_amount(1 / rate.rate)} {base}"
        else:
            unit = f"1 {base} = {_amount(rate.rate)} {quote}"
        body = f"{_amount(amount)} {base} = {_amount(result)} {quote} ({unit}; {origin})."
        sources = _Sources(ctx)
        page, title = _RATE_PAGES.get(rate.service, ("", ""))
        cite = sources.add(page.format(base=base.lower(), quote=quote.lower()), title) if page else 0
        return _finish(body, _RATE_CLOSE, sources, cite, f"{_amount(result)} {quote}")


def _rate_day(when: str) -> str:
    try:
        day = date.fromisoformat(when[:10])
    except (TypeError, ValueError):
        return ""
    return f"{day.day} {texts.date_text(day).split(' ', 2)[2]}"


# ---------------------------------------------------------------------------
# get_quote
# ---------------------------------------------------------------------------

_SYMBOL_NAMES = ("symbol", "ticker", "symbols", "tickers", "name", "query", "q", "stock", "asset", "company", "coin",
                 "index")


def _symbols_of(args: dict) -> list[str]:
    for name in _SYMBOL_NAMES:
        value = args.get(name) if isinstance(args, dict) else None
        if isinstance(value, str) and value.strip():
            parts = re.split(r"\s*[,;|]\s*|\s+and\s+", value.strip())
        elif isinstance(value, (list, tuple)):
            parts = [str(v) for v in value if isinstance(v, (str, int)) and not isinstance(v, bool)]
        else:
            continue
        found = list(dict.fromkeys(" ".join(part.split())[:60] for part in parts if part and part.strip()))
        if found:
            return found[:MAX_QUOTES]
    return []


def _quote_money(quote: money_mod.Quote) -> str:
    """ " USD" after a price; " points" after an index (it is a number, not money)."""
    if quote.kind == "index":
        return " points"
    return f" {quote.currency}" if quote.currency else ""


def _quote_line(quote: money_mod.Quote, kit: LiveKit) -> str:
    money = _quote_money(quote)
    name = f" ({quote.name})" if quote.name and quote.name.lower() != quote.symbol.lower() else ""
    kind = ", ".join(part for part in (quote.exchange, quote.kind) if part)
    fine = quote.kind == "currency"
    line = f"{quote.symbol}{name}{', ' + kind if kind else ''}: {_price(quote.price, fine=fine)}{money}"
    if quote.change is not None and quote.change_pct is not None:
        way = "up" if quote.change > 0 else ("down" if quote.change < 0 else "unchanged")
        if way == "unchanged":
            line += ", unchanged on the previous close"
        else:
            line += (f", {way} {_change(quote.change, quote.price, fine=fine)} ({quote.change_pct:+.2f}%) on the "
                     "previous close")
            if quote.previous_close is not None:
                line += f" of {_price(quote.previous_close, fine=fine)}"
    line += "."
    extras = []
    if quote.day_low is not None and quote.day_high is not None:
        extras.append(f"Day's range {_price(quote.day_low, fine=fine)} to {_price(quote.day_high, fine=fine)}.")
    if quote.year_low is not None and quote.year_high is not None:
        extras.append(f"52-week range {_price(quote.year_low, fine=fine)} to {_price(quote.year_high, fine=fine)}.")
    if quote.volume:
        extras.append(f"Volume {_big(quote.volume)}.")
    if quote.at > 0:
        now = kit.user_time()
        at = kit.user_time(datetime.fromtimestamp(quote.at, timezone.utc))
        age = (now - at).total_seconds()
        when = f"{_day_near(at.date(), now.date())}, {_clock(at)} (the user's time)"
        if age > 20 * 60 and quote.kind != "cryptocurrency":
            extras.append(f"Price of {when}: the market is closed now, or the price is delayed.")
        else:
            extras.append(f"Price of {when}.")
    return line + (" " + " ".join(extras) if extras else "")


class GetQuoteTool(_LiveTool):
    """The tool ``get_quote``."""

    spec = ToolSpec(
        name="get_quote",
        description=("Get the current price of a share, fund, index, commodity or cryptocurrency, with the day's "
                     "change."),
        parameters={"type": "object", "properties": {
            "symbol": {"type": "string",
                       "description": "A ticker symbol or a name, for example AAPL, Tesla, S&P 500, gold, bitcoin."}},
            "required": ["symbol"]},
        kind="money")

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        return ("Looked up a price" if done else "Looking up a price"), \
            clean_name(", ".join(_symbols_of(args)), 120)

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:
        kit = self.kit
        wanted = _symbols_of(args)
        if not wanted:
            return _failed(MSG_NEEDS_SYMBOL, invalid=True)
        sources = _Sources(ctx)
        lines: list[str] = []
        missing: list[str] = []
        failed: list[str] = []
        first_error: LiveError | None = None
        cite = 0
        last: money_mod.Quote | None = None
        for words in wanted:
            try:
                quote = await kit.live.money.quote(words)
            except LiveError as exc:
                if exc.kind == "notfound":
                    missing.append(words)
                else:  # (another of them may come from a service that does answer)
                    first_error = first_error or exc
                    failed.append(words)
                continue
            last = quote
            if quote.service == "coinbase":
                coin, _, money = quote.symbol.partition("-")
                page = f"https://www.coinbase.com/converter/{coin.lower()}/{(money or 'usd').lower()}"
                title = f"{quote.symbol} on Coinbase"
            else:
                page = f"https://finance.yahoo.com/quote/{url_quote(quote.symbol, safe='', errors='replace')}"
                title = f"{quote.symbol} on Yahoo Finance"
            n = sources.add(page, title)
            cite = cite or n
            lines.append((f"[{n}] " if n else "") + _quote_line(quote, kit))
        if not lines:
            if first_error is not None:
                return _problem(first_error, kit)
            return self._nothing(MSG_NO_QUOTE.format(words=clean_name(", ".join(missing), 80)), "Nothing found")
        prices = len(lines)
        for words in missing:
            lines.append(f'(Nothing with a price was found for "{_name(words, 40)}".)')
        if first_error is not None:
            lines.append(f"({_cap(_service_name(first_error.service))} did not answer for "
                         f"{', '.join(_name(words, 40) for words in failed)}: no price is known for it.)")
        body = _fit(lines, ctx.budget_chars - len(_QUOTE_CLOSE) - 120)
        summary = f"{_price(last.price, fine=last.kind == 'currency')}{_quote_money(last)}" \
            if last is not None and prices == 1 else _plural(prices, "price")
        return _finish(body, _QUOTE_CLOSE, sources, cite, summary)


# ---------------------------------------------------------------------------
# get_scores
# ---------------------------------------------------------------------------

_DATE_WORDS = {"today": 0, "tonight": 0, "now": 0, "yesterday": -1, "last night": -1, "tomorrow": 1}
_TABLE_WORDS = re.compile(r"\b(?:standings?|tables?|rankings?|ladder)\b", re.IGNORECASE)
_DAY_WORDS = re.compile(r"\b(today|tonight|yesterday|last night|tomorrow)\b", re.IGNORECASE)


def _day_of(words: str, today: date) -> date | None:
    """The day the model asked for ("yesterday", "2026-12-20", "12/20"), or None for none."""
    plain = " ".join(words.lower().split())
    if not plain:
        return None
    if plain in _DATE_WORDS:
        return today + timedelta(days=_DATE_WORDS[plain])
    found = re.fullmatch(r"(\d{4})[-/.]?(\d{2})[-/.]?(\d{2})", plain)
    try:
        if found is not None:
            return date(int(found.group(1)), int(found.group(2)), int(found.group(3)))
        found = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})(?:[-/.](\d{2,4}))?", plain)
        if found is not None:
            year = int(found.group(3)) if found.group(3) else today.year
            return date(year + 2000 if year < 100 else year, int(found.group(1)), int(found.group(2)))
    except ValueError:
        return None
    return None


def _versus(game: sports_mod.Game, league: sports_mod.League) -> str:
    """A game's two sides with the score, when there is one: "Chicago Bears 28 at Buffalo Bills
    34", or the way soccer writes it, the home side first: "Arsenal 3-2 Manchester United"."""
    if len(game.sides) != 2:
        return game.name
    away, home = game.sides
    scored = game.state != "pre" and (away.score or home.score)
    if league.soccer:
        return f"{home.name} {home.score}-{away.score} {away.name}" if scored else f"{home.name} v {away.name}"
    return f"{away.name} {away.score} at {home.name} {home.score}" if scored else f"{away.name} at {home.name}"


def _game_line(game: sports_mod.Game, league: sports_mod.League, kit: LiveKit, *, place: bool = False) -> str:
    now = kit.user_time()
    start = sports_mod.moment(game.start)
    begins = kit.user_time(start) if start is not None else None
    day = ""
    if begins is not None and start is not None:
        # A day without an hour is written as midnight in the service's own time (US Eastern; 04:00
        # or 05:00 UTC) or as midnight UTC: on the user's clock that could be the evening before.
        its = begins.date() if game.time_known else \
            (start.date() if (start.hour, start.minute) == (0, 0) else (start - timedelta(hours=4)).date())
        day = _day_near(its, now.date())
    line = _versus(game, league)
    if game.state == "in":
        out = f"LIVE: {line} ({game.detail or 'being played'})"
    elif game.state == "post":
        out = f"{_cap(day)}: {line} ({game.detail or 'over'})" if day else f"{line} ({game.detail or 'over'})"
    else:
        hour = f", {_clock(begins)}" if begins is not None and game.time_known else ""
        out = f"{_cap(day)}{hour}: {line}" if day else line
        if game.detail:
            out += f" ({game.detail})"
        elif begins is not None and not game.time_known:
            out += " (time not set yet)"
    extras = [game.note] if game.note else []
    if place and game.venue:
        extras.append(game.venue)
    if game.tv and game.state != "post":
        extras.append(f"on {game.tv}")
    out += f" [{'; '.join(extras)}]" if extras else ""
    for row in game.lines:
        out += f"\n    {row}"
    return out


def _outcome(game: sports_mod.Game, team: str) -> str:
    """ "won", "lost" or "drew", for the team, of a game that is over ("" when it can't be told)."""
    mine = next((side for side in game.sides if side.name == team), None)
    other = next((side for side in game.sides if side.name != team), None)
    if mine is None or other is None or game.state != "post":
        return ""
    if mine.winner is True:
        return "won"
    if other.winner is True:
        return "lost"
    return "drew" if mine.score and mine.score == other.score else ""


def _row_line(rank: int, row: sports_mod.Row, league: sports_mod.League) -> str:
    wins, losses, ties = row.stat("wins"), row.stat("losses"), row.stat("ties")
    points, played = row.stat("points"), row.stat("gamesPlayed")
    if league.draws and points:
        record = f"{points} points"
        if played:
            record += f" from {played} games"
        if wins and losses:
            record += f" ({wins} won, {ties or '0'} drawn, {losses} lost)"
        gap = row.stat("pointDifferential")
        return f"{rank}. {row.team}: {record}" + (f", goal difference {gap}" if gap else "")
    if wins and losses:
        third = row.stat("otLosses") if league.sport == "hockey" else (ties if ties != "0" else "")
        record = f"{wins}-{losses}" + (f"-{third}" if third else "")
        extras = []
        if points and league.sport == "hockey":
            extras.append(f"{points} points")
        behind = row.stat("gamesBehind")
        if behind and behind not in ("-", "0"):
            extras.append(f"{behind} {'game' if behind == '1' else 'games'} behind")
        streak = row.stat("streak")
        if streak and streak != "-":
            extras.append(f"streak {streak}")
        return f"{rank}. {row.team}: {record}" + (f" ({', '.join(extras)})" if extras else "")
    shown = ", ".join(f"{key} {value}" for key, value in row.stats[:3])
    return f"{rank}. {row.team}" + (f": {shown}" if shown else "")


class GetScoresTool(_LiveTool):
    """The tool ``get_scores``."""

    spec = ToolSpec(
        name="get_scores",
        description=("Get sports scores, results, schedules and standings, live while games are played. Give a "
                     "league, a team, or both."),
        parameters={"type": "object", "properties": {
            "league": {"type": "string",
                       "description": "For example NFL, NBA, MLB, NHL, Premier League, Champions League, F1."},
            "team": {"type": "string",
                     "description": "A team, for example Lakers or Arsenal: its record, last game and next games."},
            "date": {"type": "string", "description": "today, yesterday, tomorrow or a date like 2026-12-20."},
            "show": {"type": "string", "enum": ["scores", "standings"], "description": "Default scores."}},
            "required": []},
        kind="scores")

    @staticmethod
    def _wanted(args: dict) -> tuple[str, str, str, bool]:
        league = _text(args, "league", "sport", "competition", "tournament")
        team = _text(args, "team", "club", "name", "teams", "query", "q")
        day = _text(args, "date", "day", "when")
        show = _text(args, "show", "what", "type", "view", "kind").lower()
        said = f"{league} {team}"  # ("NFL standings" or "NBA yesterday" sent as the league)
        table = any(word in show for word in ("standing", "table", "rank", "ladder")) \
            or _TABLE_WORDS.search(said) is not None
        if not day:
            found = _DAY_WORDS.search(said)
            day = found.group(1) if found is not None else ""
        if not league and team and sports_mod.league_for(team) is not None:
            league, team = team, ""  # (the league was put where the team belongs)
        return league, team, day, table

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        league, team, _day_words, table = self._wanted(args) if isinstance(args, dict) else ("", "", "", False)
        detail = " ".join(part for part in (team, league) if part) + (" standings" if table else "")
        return ("Checked the scores" if done else "Checking the scores"), clean_name(detail, 120)

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:
        kit = self.kit
        league_words, team_words, day_words, table = self._wanted(args)
        if not league_words and not team_words:
            return _failed(MSG_NEEDS_LEAGUE, invalid=True)
        league = sports_mod.league_for(league_words) if league_words else None
        unknown = ""
        if league_words and league is None:
            if team_words:
                return self._nothing(MSG_UNKNOWN_LEAGUE.format(words=clean_name(league_words, 40)), "Not known")
            team_words, unknown = league_words, league_words  # ("Lakers" given as the league: a team's name)
        now = kit.user_time()
        sources = _Sources(ctx)
        if table and league is not None:
            return await self._table(league, ctx, sources)
        if team_words:
            return await self._team(team_words, league, unknown, now, ctx, sources)
        assert league is not None
        return await self._board(league, _day_of(day_words, now.date()), now, ctx, sources)

    async def _board(self, league: sports_mod.League, day: date | None, now: datetime, ctx: ToolContext,
                     sources: _Sources) -> ToolResult:
        kit = self.kit
        board = await kit.live.sports.scores(league, day=day)
        cite = sources.add(board.url, f"{league.name} scores on ESPN")
        noun = "game" if league.sides else "event"  # (a race, a tournament, a fight card)
        try:
            its = day or (date.fromisoformat(board.day) if board.day and not board.week else None)
        except ValueError:
            its = None
        when = _day_near(its, now.date()) if its is not None else board.week
        lines = [f"{league.name}, {when} (ESPN)" if when else f"{league.name} (ESPN)"]
        if not board.games:
            if its is None:
                none = f"No {league.name} {noun}s {'in ' + when if when else 'right now'}."
            else:
                none = f"No {league.name} {noun}s {when if when in ('today', 'tomorrow', 'yesterday') else 'on ' + when}."
            try:
                none += f" The next ones are on {_day(date.fromisoformat(board.next_day))}." if board.next_day else ""
            except ValueError:
                pass
            lines.append(none)
        shown = board.games[:MAX_GAMES_SHOWN]
        lines += [_game_line(game, league, kit) for game in shown]
        left = len(board.games) - len(shown) + board.more
        if left > 0:
            lines.append(f"(and {_plural(left, 'more ' + noun)}" + ("; a team's name finds one of them)" if league.sides
                                                                    else ")"))
        body = _fit(lines, ctx.budget_chars - len(_SCORES_CLOSE) - 120)
        return _finish(body, _SCORES_CLOSE, sources, cite, f"{_plural(len(board.games), noun)} · ESPN")

    async def _team(self, words: str, league: sports_mod.League | None, unknown: str, now: datetime,
                    ctx: ToolContext, sources: _Sources) -> ToolResult:
        """A team's report. ``unknown``: the words came as a league Oracle doesn't know, so when
        they are no team either, the answer names the leagues it does know."""
        kit = self.kit
        try:
            report = await kit.live.sports.team(words, league=league, month=now.month)
        except LiveError as exc:
            if exc.kind != "notfound":
                raise
            if unknown:
                return self._nothing(MSG_UNKNOWN_LEAGUE.format(words=clean_name(unknown, 40)), "Not known")
            return self._nothing(MSG_NO_TEAM.format(words=clean_name(words, 60)), "No team found")
        its = report.league
        cite = sources.add(report.url, f"{report.team} on ESPN") if report.url else 0
        head = f"{report.team} ({its.name})"
        facts = []
        if report.record:
            facts.append(f"record {report.record}" + (" (wins-draws-losses)" if its.draws else ""))
        if report.standing:
            facts.append(report.standing)
        lines = [head + (": " + "; ".join(facts) + "." if facts else "")]
        if report.live is not None:
            lines.append("Playing now: " + _game_line(report.live, its, kit, place=True))
        if report.last is not None:
            outcome = _outcome(report.last, report.team)
            lines.append("Last game: " + _game_line(report.last, its, kit)
                         + (f". {_name(report.team, 60)} {outcome}." if outcome else ""))
        if report.upcoming:
            lines.append("Next games:" if len(report.upcoming) > 1 else "Next game:")
            lines += ["- " + _game_line(game, its, kit, place=True) for game in report.upcoming]
        elif report.live is None:
            lines.append("No coming game is scheduled yet.")
        if report.others:
            lines.append("(Other teams these words fit: " + ", ".join(_name(o, 60) for o in report.others)
                         + ". The league or the full name picks one.)")
        body = _fit(lines, ctx.budget_chars - len(_SCORES_CLOSE) - 120)
        return _finish(body, _SCORES_CLOSE, sources, cite, f"{clean_name(report.team, 60)} · ESPN")

    async def _table(self, league: sports_mod.League, ctx: ToolContext, sources: _Sources) -> ToolResult:
        try:
            table = await self.kit.live.sports.standings(league)
        except LiveError as exc:
            if exc.kind != "notfound":
                raise
            return self._nothing(MSG_NO_TABLE.format(league=league.name), "No standings")
        cite = sources.add(table.url, f"{league.name} standings on ESPN")
        lines = [f"{league.name} standings (ESPN)"]
        if table.order == "seed":
            lines.append("(In playoff seeding order, which is not always the order of the records.)")
        rows = 0
        total = sum(len(group) for _name, group in table.groups)
        for at, (name, group) in enumerate(table.groups):
            if rows >= MAX_TABLE_ROWS:
                break
            if len(table.groups) > 1 and name:
                # (Only some of the groups came with their seeds: the note belongs to those alone.)
                seeded = table.order != "seed" and table.order_of(at) == "seed"
                lines.append(f"{name}{' (in playoff seeding order)' if seeded else ''}:")
            for rank, row in enumerate(group[:MAX_TABLE_ROWS - rows], 1):
                lines.append(_row_line(rank, row, league))
                rows += 1
        if total > rows:
            lines.append(f"(and {_plural(total - rows, 'more team')}; a team's name finds its place)")
        body = _fit(lines, ctx.budget_chars - len(_SCORES_CLOSE) - 120)
        return _finish(body, _SCORES_CLOSE, sources, cite, f"{_plural(rows, 'team')} · ESPN")


# ---------------------------------------------------------------------------
# get_news
# ---------------------------------------------------------------------------

_TOPIC_NAMES = ("topic", "query", "q", "about", "subject", "search", "keywords", "category", "section", "text")
_LOCAL_NEWS = frozenset({"local", "local news", "near me", "my area", "my city", "nearby", "here", "my town"})


class GetNewsTool(_LiveTool):
    """The tool ``get_news``."""

    spec = ToolSpec(
        name="get_news",
        description=("Get the newest news headlines: about a topic, or the top stories when no topic is given. Use "
                     "it for what is happening now."),
        parameters={"type": "object", "properties": {
            "topic": {"type": "string",
                      "description": "What the news is about: a person, place, company or event. Or a section: "
                                     "world, business, technology, sports, science, health."}},
            "required": []},
        kind="news")

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        topic = _text(args, *_TOPIC_NAMES)[:news_mod.MAX_TOPIC_CHARS]
        return ("Read the news" if done else "Reading the news"), clean_name(topic, 120)

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:
        kit = self.kit
        topic = _text(args, *_TOPIC_NAMES)[:news_mod.MAX_TOPIC_CHARS]
        local = ""
        if " ".join(topic.lower().split()) in _LOCAL_NEWS:
            here = await kit.own_place()
            if here is None:
                return _failed(MSG_NO_LOCATION, step=STEP_NO_LOCATION)
            local = here.town()
            topic = " ".join(part for part in (local, here.region if here.country_code == "US" else "") if part)
        now = kit.now()
        feed = await kit.live.news.headlines(topic, country=kit.country(), limit=MAX_HEADLINES, now=now)
        shown = clean_name(local or topic, 80)
        if not feed.headlines:
            if feed.topic:
                return self._nothing(MSG_NO_NEWS.format(words=shown), "No headlines")
            return _failed(MSG_NO_TOP_NEWS)
        service = _cap(_service_name(feed.service))
        if feed.also:
            service += f" and {_cap(_service_name(feed.also))}"
        today = texts.date_text(kit.user_time(now).date())
        if local:
            head = f"News from {_name(local, 60)} ({service}, {today})"
        elif feed.topic:
            head = f'News about "{_name(feed.topic, 80)}" ({service}, {today})'
        elif feed.section:
            head = f"{feed.section.capitalize()} news ({service}, {feed.edition} edition, {today})"
        else:
            head = f"Top stories ({service}, {feed.edition} edition, {today})"
        sources = _Sources(ctx)
        rows: list[str] = []
        first = 0
        readable = False
        for headline in feed.headlines:
            n = sources.add(headline.url, headline.title, found=True)
            if not n:
                continue
            first = first or n
            readable = readable or headline.direct
            try:
                age = _ago(datetime.fromisoformat(headline.when), now) if headline.when else ""
            except ValueError:
                age = ""
            by = " · ".join(part for part in (headline.source, age) if part)
            rows.append(f"[{n}] {headline.title}" + (f"\n    {by}" if by else "")
                        + (f"\n    {headline.snippet}" if headline.snippet else ""))
        if not rows:
            return _failed(MSG_NO_TOP_NEWS)
        closing = _NEWS_CLOSE + (_NEWS_READ if kit.web and readable and ctx.more_room else "")
        body = _fit([head, *rows], ctx.budget_chars - len(closing) - 120)
        return _finish(body, closing, sources, first, f"{_plural(len(rows), 'headline')} · {service}")


# ---------------------------------------------------------------------------
# The set
# ---------------------------------------------------------------------------

_ALL: tuple[type[_LiveTool], ...] = (GetWeatherTool, FindPlacesTool, GetNewsTool, GetTimeTool, GetDirectionsTool,
                                     ConvertCurrencyTool, GetQuoteTool, GetScoresTool)
TOOL_NAMES = tuple(tool.spec.name for tool in _ALL)
# The ones a model with little context still gets (the others cost their definitions' room).
CORE_TOOLS = ("get_weather", "find_places", "get_news", "get_time")
PER_TOOL = {"get_weather": 4, "find_places": 4, "get_news": 3, "get_time": 6, "get_directions": 3,
            "convert_currency": 6, "get_quote": 4, "get_scores": 4}


def make_live_tools(kit: LiveKit) -> list[Tool]:
    """The live tools, in the order the model is told about them."""
    return [tool(kit) for tool in _ALL]
