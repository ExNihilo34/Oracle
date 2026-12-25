"""Sports: scores, schedules and standings, from ESPN's public scoreboard service.

* ``league_for(words)``: "NFL", "premier league" or "college hoops" as one of ``LEAGUES``.
* ``Sports.scores(league, day)``: the league's games now (ESPN's current day or week) or on a
  day, each with its score and state.
* ``Sports.team(words, league)``: a team by its name, nickname or city ("Bears", "Chicago
  Bears", "Man United"): its record, where it stands, its last game and its next ones. Without
  a league, the big leagues are searched, the ones in season first.
* ``Sports.standings(league)``: the table.

Sports without two sides (racing, golf, fights) come back as an event with its leaders, as far
as the service's answer could be read.

Times are returned as the service gives them (UTC); the tool shows them in the user's time.

Dependency rule: this module imports the standard library, ``oracle.live.net`` and
``oracle.live.geo`` (for comparing names).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from oracle.live.geo import _norm
from oracle.live.net import Fetcher, LiveError

__all__ = [
    "LEAGUES", "Board", "Game", "League", "Row", "Side", "Sports", "Table", "TeamReport", "league_for", "moment",
]

SITE = "https://site.api.espn.com/apis/site/v2/sports/{sport}/{slug}"
STANDINGS = "https://site.api.espn.com/apis/v2/sports/{sport}/{slug}/standings"
PAGE = "https://www.espn.com"

SCORES_TTL = 30.0  # a game in progress changes by the minute
TEAMS_TTL = 24 * 3600.0
SCHEDULE_TTL = 5 * 60.0
TABLE_TTL = 15 * 60.0
MAX_GAMES = 40
MAX_UPCOMING = 3
MAX_LINES = 10  # leaders of an event without two sides
MAX_ROWS = 40  # of a table
_TEAM_PAGE = re.compile(r"https://www\.espn\.com/[a-z0-9\-]{2,40}/team/_/[a-z]{2,6}/[A-Za-z0-9]{1,12}(?:/[a-z0-9.\-]{1,80})?")
BIG_ANSWER = 8_000_000  # the list of every college team is long

_ALL_YEAR = tuple(range(1, 13))


def _months(first: int, last: int) -> tuple[int, ...]:
    """The months from ``first`` to ``last``, around the turn of the year when need be."""
    return tuple(range(first, last + 1)) if first <= last else tuple(range(first, 13)) + tuple(range(1, last + 1))


@dataclass(frozen=True)
class League:
    """One competition ESPN keeps scores of."""

    key: str  # "nfl": what the model names it by
    sport: str  # ESPN's word for the sport: "football"
    slug: str  # ESPN's word for the league: "nfl"
    name: str  # as the person reads it: "NFL"
    words: tuple[str, ...] = ()  # other ways people say it
    months: tuple[int, ...] = _ALL_YEAR  # the months it is played
    sides: bool = True  # two teams play each other (not a race, a tournament, a fight card)
    page: str = ""  # its part of espn.com: "nfl", "soccer"; "" = no page to point at
    board: tuple[tuple[str, str], ...] = ()  # what the scoreboard request needs besides the day
    listing: tuple[tuple[str, str], ...] = ()  # what the request for the list of teams needs
    draws: bool = False  # a game can end level (records read wins-draws-losses)

    @property
    def soccer(self) -> bool:
        return self.sport == "soccer"

    def in_season(self, month: int) -> bool:
        return month in self.months


def _soccer(key: str, slug: str, name: str, *words: str, months: tuple[int, ...] = _months(8, 5)) -> League:
    return League(key, "soccer", slug, name, words, months, page="soccer", draws=True)


LEAGUES: tuple[League, ...] = (
    League("nfl", "football", "nfl", "NFL", ("national football league", "american football", "pro football"),
           _months(9, 2), page="nfl"),
    League("nba", "basketball", "nba", "NBA", ("national basketball association", "pro basketball", "basketball"),
           _months(10, 6), page="nba"),
    League("mlb", "baseball", "mlb", "MLB", ("major league baseball", "baseball"), _months(3, 11), page="mlb"),
    League("nhl", "hockey", "nhl", "NHL", ("national hockey league", "hockey", "ice hockey"), _months(10, 6),
           page="nhl"),
    _soccer("premier league", "eng.1", "Premier League", "epl", "english premier league", "the premier league",
            "pl", "english football", "prem"),
    League("college football", "football", "college-football", "college football",
           ("ncaaf", "cfb", "ncaa football", "ncaa fb", "fbs"), _months(8, 1), page="college-football",
           board=(("groups", "80"), ("limit", "200")), listing=(("groups", "80"), ("limit", "400"))),
    League("college basketball", "basketball", "mens-college-basketball", "men's college basketball",
           ("ncaam", "ncaab", "cbb", "ncaa basketball", "mens college basketball", "men s college basketball",
            "college hoops", "march madness", "ncaa tournament"), _months(11, 4), page="mens-college-basketball",
           board=(("groups", "50"), ("limit", "300")), listing=(("groups", "50"), ("limit", "500"))),
    League("mls", "soccer", "usa.1", "MLS", ("major league soccer",), _months(2, 12), page="soccer", draws=True),
    _soccer("la liga", "esp.1", "La Liga", "laliga", "spanish league", "spanish la liga", "primera division"),
    _soccer("bundesliga", "ger.1", "Bundesliga", "german bundesliga", "german league"),
    _soccer("serie a", "ita.1", "Serie A", "italian serie a", "italian league"),
    _soccer("ligue 1", "fra.1", "Ligue 1", "french ligue 1", "french league"),
    League("wnba", "basketball", "wnba", "WNBA", ("women s national basketball association",), _months(5, 10),
           page="wnba"),
    _soccer("champions league", "uefa.champions", "UEFA Champions League", "ucl", "uefa champions league",
            "the champions league", months=_months(9, 6)),
    _soccer("europa league", "uefa.europa", "UEFA Europa League", "uel", "uefa europa league",
            months=_months(9, 5)),
    _soccer("liga mx", "mex.1", "Liga MX", "mexican league", "ligamx", months=_ALL_YEAR),
    League("nwsl", "soccer", "usa.nwsl", "NWSL", ("national women s soccer league",), _months(3, 11), page="soccer",
           draws=True),
    League("women's college basketball", "basketball", "womens-college-basketball", "women's college basketball",
           ("ncaaw", "wcbb", "womens college basketball", "women s college basketball", "ncaa women s basketball"),
           _months(11, 4), page="womens-college-basketball", board=(("groups", "50"), ("limit", "300")),
           listing=(("groups", "50"), ("limit", "500"))),
    _soccer("championship", "eng.2", "EFL Championship", "efl championship", "english championship"),
    _soccer("fa cup", "eng.fa", "FA Cup", "the fa cup", months=_months(11, 5)),
    _soccer("eredivisie", "ned.1", "Eredivisie", "dutch league"),
    _soccer("primeira liga", "por.1", "Primeira Liga", "portuguese league", "liga portugal"),
    _soccer("scottish premiership", "sco.1", "Scottish Premiership", "spfl", "scottish league"),
    _soccer("brasileirao", "bra.1", "Brasileirão", "brazilian league", "brasileirão", "serie a brazil",
            months=_months(4, 12)),
    _soccer("world cup", "fifa.world", "FIFA World Cup", "fifa world cup", "the world cup", months=(6, 7)),
    _soccer("women's world cup", "fifa.wwc", "FIFA Women's World Cup", "womens world cup", "women s world cup",
            months=(7, 8)),
    _soccer("euros", "uefa.euro", "UEFA European Championship", "euro", "the euros", "european championship",
            months=(6, 7)),
    _soccer("copa america", "conmebol.america", "Copa América", "copa américa", months=(6, 7)),
    League("cfl", "football", "cfl", "CFL", ("canadian football league", "canadian football"), _months(6, 11),
           page="cfl"),
    League("ufl", "football", "ufl", "UFL", ("united football league",), _months(3, 6), page="ufl"),
    League("f1", "racing", "f1", "Formula 1", ("formula 1", "formula one", "formula1", "grand prix"),
           _months(3, 12), sides=False, page="f1"),
    League("nascar", "racing", "nascar-premier", "NASCAR Cup Series", ("nascar cup", "nascar cup series"),
           _months(2, 11), sides=False, page="racing/nascar"),
    League("indycar", "racing", "irl", "IndyCar", ("indy car", "indy"), _months(3, 9), sides=False,
           page="racing/indycar"),
    League("ufc", "mma", "ufc", "UFC", ("mma", "ultimate fighting"), sides=False, page="mma"),
    League("pga", "golf", "pga", "PGA Tour", ("pga tour", "golf"), sides=False, page="golf"),
    League("lpga", "golf", "lpga", "LPGA Tour", ("lpga tour", "women s golf"), sides=False, page="golf"),
    League("atp", "tennis", "atp", "ATP tennis", ("tennis", "mens tennis", "men s tennis"), sides=False,
           page="tennis"),
    League("wta", "tennis", "wta", "WTA tennis", ("womens tennis", "women s tennis"), sides=False, page="tennis"),
)
_BY_WORDS: dict[str, League] = {}
for _league in LEAGUES:
    for _word in (_league.key, _league.slug, _league.name, *_league.words):
        _BY_WORDS.setdefault(_norm(_word), _league)

# Where a team named without its league is looked for, in this order (the ones in season
# first). The college lists are long, so they are asked last, and only when nothing was found.
_SEARCH = ("nfl", "nba", "mlb", "nhl", "premier league", "mls", "la liga", "bundesliga", "serie a", "ligue 1", "wnba",
           "liga mx", "nwsl")
_SEARCH_LATE = ("college football", "college basketball")

# How fans say a team -> the words its name is found by.
_TEAM_ALIASES = {
    "man utd": "manchester united", "man united": "manchester united", "man u": "manchester united",
    "manu": "manchester united", "united": "manchester united", "man city": "manchester city",
    "city": "manchester city", "barca": "barcelona", "barça": "barcelona", "real": "real madrid",
    "atleti": "atletico madrid", "bayern": "bayern munich", "juve": "juventus", "inter": "internazionale",
    "inter milan": "internazionale", "psg": "paris saint germain", "gunners": "arsenal",
    "niners": "49ers", "pats": "patriots", "bucs": "buccaneers", "jags": "jaguars", "g men": "giants",
    "habs": "canadiens", "leafs": "maple leafs", "caps": "capitals", "pens": "penguins", "nucks": "canucks",
    "sixers": "76ers", "cavs": "cavaliers", "mavs": "mavericks", "dubs": "warriors", "blazers": "trail blazers",
    "t wolves": "timberwolves", "yanks": "yankees", "dbacks": "diamondbacks", "d backs": "diamondbacks",
    "cards": "cardinals", "jays": "blue jays", "bosox": "red sox", "chisox": "white sox", "nats": "nationals",
    "pads": "padres", "halos": "angels",
}
_FILLER = re.compile(r"\b(?:the|fc|cf|afc|sc|team|game|games|score|scores|result|results|schedule|tonight|today|"
                     r"last|next|latest|match|matches|standings?|tables?|rankings?|ladder|record|yesterday|tomorrow|"
                     r"fixtures?|now)\b")


# Words around a league's name that are no part of it.
_LEAGUE_NOISE = (r"the|scores?|results?|games?|standings?|tables?|rankings?|ladder|schedule|fixtures?|match|matches|"
                 r"today|tonight|tomorrow|yesterday|last night|live|latest|current|season|this|week|weekend")


def league_for(words: object) -> League | None:
    """The league these words name ("NFL", "the Premier League", "college hoops"), or None.
    "football" is the NFL and "soccer" the Premier League: the leagues most people mean."""
    text = _norm(words) if isinstance(words, str) else ""
    if not text:
        return None
    if text in _BY_WORDS:
        return _BY_WORDS[text]
    if text in ("football", "american football scores"):
        return _BY_WORDS["nfl"]
    if text in ("soccer", "football soccer"):
        return _BY_WORDS["premier league"]
    # "the Premier League table" is the Premier League; "NBA league scores" is the NBA.
    for more in ("", "|league"):
        trimmed = " ".join(re.sub(rf"\b(?:{_LEAGUE_NOISE}{more})\b", " ", text).split())
        if trimmed in _BY_WORDS:
            return _BY_WORDS[trimmed]
    return None


def moment(text: object) -> datetime | None:
    """ESPN's "2026-12-20T18:00Z" as a moment in UTC; None for anything else."""
    if not isinstance(text, str):
        return None
    found = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d))?(?:\.\d+)?Z", text.strip())
    if found is None:
        return None
    try:
        return datetime(*(int(part or 0) for part in found.groups()), tzinfo=timezone.utc)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# What comes back
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Side:
    """One of the two teams of a game (outside text: not yet safe for a prompt)."""

    name: str  # "Chicago Bears"
    abbr: str = ""
    score: str = ""  # "34"; "" before the game
    home: bool | None = None
    winner: bool | None = None
    record: str = ""  # "11-3"; in soccer wins-draws-losses


@dataclass(frozen=True)
class Game:
    """One game, match, race or tournament."""

    name: str  # "Chicago Bears at Buffalo Bills"
    start: str  # "2026-12-20T01:20Z" (UTC); "" when the service gave none
    state: str  # "pre" (not begun) | "in" (being played) | "post" (over)
    detail: str = ""  # "Final", "Halftime", "3:41 - 2nd Quarter", "Postponed"; "" for a game simply not begun
    sides: tuple[Side, ...] = ()  # the away side first; empty for an event without two sides
    venue: str = ""  # "Highmark Stadium, Orchard Park, NY"
    tv: str = ""  # "CBS"
    note: str = ""  # "Week 15", "NFC Wild Card Playoffs", "Lakers lead series 2-1"
    lines: tuple[str, ...] = ()  # the leaders of an event without two sides: "1. Lando Norris"
    time_known: bool = True  # False: the day is set, the hour is not


@dataclass
class Board:
    league: League
    games: list[Game] = field(default_factory=list)
    day: str = ""  # "2026-12-20": the day the games are of, when the service says it
    week: str = ""  # "Week 15", "the postseason"
    more: int = 0  # games left out
    next_day: str = ""  # the next day with games, when there are none on this one
    url: str = ""  # a page a person can open


@dataclass
class TeamReport:
    league: League
    team: str  # "Chicago Bears"
    abbr: str = ""
    record: str = ""  # "11-3"
    standing: str = ""  # "1st in NFC North"
    last: Game | None = None
    live: Game | None = None
    upcoming: list[Game] = field(default_factory=list)
    others: list[str] = field(default_factory=list)  # other teams the words fit: "New York Giants (MLB)"
    url: str = ""


@dataclass(frozen=True)
class Row:
    team: str
    stats: tuple[tuple[str, str], ...] = ()  # (ESPN's name of the number, how it is shown): ("wins", "11")

    def stat(self, name: str) -> str:
        return next((shown for key, shown in self.stats if key == name), "")


@dataclass
class Table:
    league: League
    groups: list[tuple[str, list[Row]]] = field(default_factory=list)  # (the group's name, its rows in order)
    # What put each group's rows in order, group by group: "rank" (the place in the table), "seed"
    # (the place for the playoffs) or "" (as the service sent them).
    orders: list[str] = field(default_factory=list)
    url: str = ""

    @property
    def order(self) -> str:
        """What put the rows of every group in order ("" when the groups differ or stayed as sent)."""
        return self.orders[0] if self.orders and len(set(self.orders)) == 1 else ""

    def order_of(self, group: int) -> str:
        """What put the rows of this group (counted from 0) in order."""
        return self.orders[group] if 0 <= group < len(self.orders) else ""


@dataclass(frozen=True)
class _Team:
    id: str
    name: str  # display name
    abbr: str
    league: League
    forms: tuple[tuple[str, int], ...]  # (a way to say it, how sure a match on it is)


# ---------------------------------------------------------------------------
# Reading what the service sent (pure functions)
# ---------------------------------------------------------------------------


def _s(value: object, limit: int = 80) -> str:
    return " ".join(value.split())[:limit].rstrip() if isinstance(value, str) else ""


def _d(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _l(value: object) -> list:
    return value if isinstance(value, list) else []


def _score(value: object) -> str:
    if isinstance(value, dict):
        value = value.get("displayValue")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value) if abs(value) < 1e9 else None  # (not NaN, not absurd)
    return _s(value, 12)


def _record(competitor: dict) -> str:
    for row in _l(competitor.get("records")):
        if isinstance(row, dict) and row.get("type") in ("total", None) and _s(row.get("summary"), 20):
            return _s(row.get("summary"), 20)
    for row in _l(competitor.get("record")):
        if isinstance(row, dict) and _s(row.get("displayValue"), 20):
            return _s(row.get("displayValue"), 20)
    return ""


def _venue(competition: dict) -> str:
    venue = _d(competition.get("venue"))
    address = _d(venue.get("address"))
    parts = [_s(venue.get("fullName"), 80), _s(address.get("city"), 40),
             _s(address.get("state"), 20) or _s(address.get("country"), 40)]
    return ", ".join(part for part in parts if part)


def _tv(competition: dict) -> str:
    """The national channels of a game, each once ("ESPN/ABC" beside "ESPN" and "ABC" is the
    two of them)."""
    names: list[str] = []

    def add(text: object) -> None:
        for name in _s(text, 40).split("/"):
            name = name.strip()
            if name and name not in names:
                names.append(name)

    add(competition.get("broadcast"))
    for row in _l(competition.get("broadcasts")):
        row = _d(row)
        market = row.get("market")
        market = _d(market).get("type") if isinstance(market, dict) else market
        if isinstance(market, str) and market.lower() != "national":
            continue
        for name in _l(row.get("names")) or [_d(row.get("media")).get("shortName")]:
            add(name)
    return ", ".join(names[:3])


def _note(event: dict, competition: dict) -> str:
    parts: list[str] = []
    for note in _l(competition.get("notes")):
        text = _s(_d(note).get("headline"), 100)
        if text and text not in parts:
            parts.append(text)
    series = _s(_d(competition.get("series")).get("summary"), 80)
    if series:
        parts.append(series)
    week = _s(_d(event.get("week")).get("text"), 30)
    if week and not parts:
        parts.append(week)
    return "; ".join(parts[:2])


def _status(event: dict, competition: dict) -> tuple[str, str]:
    """(state, detail) of an event."""
    status = _d(event.get("status")) or _d(competition.get("status"))
    sort = _d(status.get("type"))
    state = sort.get("state") if sort.get("state") in ("pre", "in", "post") else "pre"
    if state == "pre":
        name = _s(sort.get("name"), 40)
        # A game that is simply not begun has no words: its hour is told in the user's time,
        # not in the service's ("8:20 PM EST").
        detail = "" if name in ("STATUS_SCHEDULED", "") else _s(sort.get("description"), 40)
    else:
        detail = _s(sort.get("detail"), 60) or _s(sort.get("shortDetail"), 60) or _s(sort.get("description"), 40)
    return state, detail


def _competitor_name(competitor: dict) -> str:
    team, athlete = _d(competitor.get("team")), _d(competitor.get("athlete"))
    return (_s(team.get("displayName")) or _s(athlete.get("displayName")) or _s(team.get("name"))
            or _s(athlete.get("fullName")) or _s(_d(competitor.get("roster")).get("displayName")))


def _lines(competition: dict) -> tuple[str, ...]:
    """The leaders of a race, a tournament or a fight, in order."""
    rows = []
    for i, competitor in enumerate(_l(competition.get("competitors"))):
        competitor = _d(competitor)
        name = _competitor_name(competitor)
        if not name:
            continue
        order = competitor.get("order")
        order = order if isinstance(order, int) and not isinstance(order, bool) and order > 0 else i + 1
        rows.append((order, name, _score(competitor.get("score")), competitor.get("winner") is True))
    rows.sort(key=lambda row: row[0])
    if len(rows) == 2:  # a fight, a tennis match: two names and who won
        first, second = rows
        if first[3] != second[3]:
            winner, loser = (first, second) if first[3] else (second, first)
            return (f"{winner[1]} beat {loser[1]}",)
        return (f"{first[1]} vs {second[1]}",)
    return tuple(f"{order}. {name}" + (f" ({score})" if score else "") for order, name, score, _won in
                 rows[:MAX_LINES])


def read_game(event: object, league: League) -> Game | None:
    """One event of a scoreboard or a schedule (None when it has no name)."""
    event = _d(event)
    name = _s(event.get("name"), 120) or _s(event.get("shortName"), 60)
    if not name:
        return None
    competitions = [_d(c) for c in _l(event.get("competitions")) if isinstance(c, dict)]
    main = competitions[0] if competitions else {}
    start = event.get("date") if moment(event.get("date")) is not None else main.get("date")
    start = start.strip() if isinstance(start, str) and moment(start) is not None else ""
    state, detail = _status(event, main)
    time_known = not (event.get("timeValid") is False or main.get("timeValid") is False)
    if league.sides and len(_l(main.get("competitors"))) == 2:
        sides = []
        for competitor in _l(main.get("competitors")):
            competitor = _d(competitor)
            team = _d(competitor.get("team"))
            where = competitor.get("homeAway")
            sides.append(Side(
                name=_competitor_name(competitor) or "?", abbr=_s(team.get("abbreviation"), 8),
                score=_score(competitor.get("score")) if state != "pre" else "",
                home=where == "home" if where in ("home", "away") else None,
                winner=competitor.get("winner") if isinstance(competitor.get("winner"), bool) else None,
                record=_record(competitor)))
        sides.sort(key=lambda side: side.home is True)  # the away side first
        return Game(name=name, start=start, state=state, detail=detail, sides=tuple(sides), venue=_venue(main),
                    tv=_tv(main), note=_note(event, main), time_known=time_known)
    # A race weekend, a tournament, a fight card: the part that is on or was last finished.
    lines: tuple[str, ...] = ()
    note = ""
    done = [c for c in competitions if _d(_d(c.get("status")).get("type")).get("state") in ("in", "post")]
    shown = done[-1] if done else None
    if len(competitions) > 6:  # a fight card: every fight is its own part
        lines = tuple(line for c in competitions[:MAX_LINES] for line in _lines(c)[:1])
    elif shown is not None:
        lines = _lines(shown)
        note = _s(_d(shown.get("type")).get("text"), 40) or _s(_d(shown.get("type")).get("abbreviation"), 20)
    return Game(name=name, start=start, state=state, detail=detail, venue=_venue(main), tv=_tv(main), note=note,
                lines=lines, time_known=time_known)


def read_board(obj: object, league: League) -> Board | None:
    """A scoreboard answer. None when it holds no list of events at all."""
    if not isinstance(obj, dict) or not isinstance(obj.get("events"), list):
        return None
    board = Board(league=league)
    day = _s(_d(obj.get("day")).get("date"), 10)
    board.day = day if re.fullmatch(r"\d{4}-\d\d-\d\d", day) else ""
    number = _d(obj.get("week")).get("number")
    if isinstance(number, int) and not isinstance(number, bool) and league.sport == "football":
        # (The weeks are counted anew after the regular season: "Week 1" of the bowl games or of
        # the playoffs would read as the season's first week.)
        part = _d(obj.get("season")).get("type")
        part = part if isinstance(part, int) and not isinstance(part, bool) else 0
        board.week = {1: f"preseason Week {number}", 3: "the postseason"}.get(part, f"Week {number}")
    games = [game for game in (read_game(event, league) for event in obj["events"]) if game is not None]
    order = {"in": 0, "pre": 1, "post": 1}
    games.sort(key=lambda game: (order.get(game.state, 1), game.start))
    board.games, board.more = games[:MAX_GAMES], max(0, len(games) - MAX_GAMES)
    if not games:
        board.next_day = _next_day(obj, board.day)
    return board


def _next_day(obj: dict, after: str) -> str:
    """The next day with games, from the league's calendar ("" when it can't be told)."""
    leagues = _l(obj.get("leagues"))
    calendar = _l(_d(leagues[0]).get("calendar")) if leagues else []
    days = sorted(entry[:10] for entry in calendar if isinstance(entry, str) and moment(entry) is not None)
    return next((day for day in days if day > after), "") if after else ""


def read_teams(obj: object, league: League) -> list[_Team]:
    """The list of a league's teams."""
    sports = _l(_d(obj).get("sports"))
    leagues = _l(_d(sports[0]).get("leagues")) if sports else []
    out = []
    for entry in _l(_d(leagues[0]).get("teams")) if leagues else []:
        team = _d(_d(entry).get("team"))
        team_id, name = _s(str(team.get("id") or ""), 12), _s(team.get("displayName"))
        if not re.fullmatch(r"\d{1,9}", team_id) or not name or team.get("isActive") is False:
            continue
        forms: dict[str, int] = {}
        for text, sure in ((name, 100), (team.get("shortDisplayName"), 90), (team.get("name"), 90),
                           (team.get("nickname"), 85), (team.get("location"), 70),
                           (str(team.get("slug") or "").replace("-", " "), 60)):
            key = _norm(text) if isinstance(text, str) else ""
            if key and forms.get(key, 0) < sure:
                forms[key] = sure
        out.append(_Team(id=team_id, name=name, abbr=_s(team.get("abbreviation"), 8), league=league,
                         forms=tuple(forms.items())))
    return out


def _fit(team: _Team, wanted: str, raw: str) -> int:
    """How well the words fit the team: 0 (not at all) to 100 (its full name)."""
    best = 0
    words = wanted.split()
    for form, sure in team.forms:
        if form == wanted:
            best = max(best, sure)
        elif len(wanted) >= 4 and (form.startswith(wanted + " ") or form.endswith(" " + wanted)):
            best = max(best, 50)
        elif len(words) > 1 and all(word in form.split() for word in words):
            best = max(best, 45)
    if best == 0 and team.abbr and raw.upper() == team.abbr.upper() and 2 <= len(raw) <= 5:
        best = 55
    return best


def _whole(text: str) -> int | None:
    return int(text) if text.isdigit() and int(text) > 0 else None


def _in_order(rows: list[Row]) -> tuple[list[Row], str]:
    """A group's rows from first to last, and what put them in that order: "rank" (the place in
    the table, as soccer has it), "seed" (the place for the playoffs: division leaders come
    first) or "" (as the service sent them). The service does not always send them in order (a
    conference comes division by division, a soccer conference in no order at all), but every
    row carries its place. A group whose rows don't all say their place, or say one place
    twice, stays as it came."""
    for name, order in (("rank", "rank"), ("playoffSeed", "seed")):
        places = [_whole(row.stat(name)) for row in rows]
        if all(place is not None for place in places) and len(set(places)) == len(places):
            return [row for _place, row in sorted(zip(places, rows, strict=True), key=lambda pair: pair[0] or 0)], order
    return rows, ""


def read_table(obj: object, league: League) -> Table | None:
    """A standings answer: every group of the league with its rows from first to last."""
    table = Table(league=league)

    def walk(node: dict, depth: int) -> None:
        entries = _l(_d(node.get("standings")).get("entries"))
        if entries:
            rows = []
            for entry in entries[:MAX_ROWS]:
                entry = _d(entry)
                team = _s(_d(entry.get("team")).get("displayName")) or _s(_d(entry.get("athlete")).get("displayName"))
                if not team:
                    continue
                stats = []
                for stat in _l(entry.get("stats")):
                    stat = _d(stat)
                    key, shown = _s(stat.get("name") or stat.get("type"), 30), _s(stat.get("displayValue"), 16)
                    if key and shown:
                        stats.append((key, shown))
                rows.append(Row(team=team, stats=tuple(stats)))
            if rows:
                rows, order = _in_order(rows)
                table.groups.append((_s(node.get("name"), 60), rows))
                table.orders.append(order)
        if depth < 3:
            for child in _l(node.get("children")):
                walk(_d(child), depth + 1)

    walk(_d(obj), 0)
    return table if table.groups else None


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------


class Sports:
    """Scores, teams and tables (see the module's text)."""

    def __init__(self, fetcher: Fetcher, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._net = fetcher
        self._clock = clock
        self._lists: dict[str, tuple[float, list[_Team]]] = {}  # league key -> (until, its teams)

    def _base(self, league: League) -> str:
        return SITE.format(sport=league.sport, slug=league.slug)

    async def scores(self, league: League, *, day: date | None = None) -> Board:
        """The league's games now, or on ``day``. Raises ``LiveError``."""
        params: dict[str, Any] = dict(league.board)
        if day is not None:
            params["dates"] = day.strftime("%Y%m%d")
        obj = await self._net.get_json("espn", self._base(league) + "/scoreboard", params=params, ttl=SCORES_TTL,
                                       max_bytes=BIG_ANSWER)
        board = read_board(obj, league)
        if board is None:
            raise LiveError("failed", "espn", "an answer without events")
        if day is not None:
            board.day = day.isoformat()
            if not board.games and not board.next_day:  # (an answer that does not name its own day)
                board.next_day = _next_day(obj, board.day)
        board.url = f"{PAGE}/{league.page}/scoreboard" if league.page else PAGE
        return board

    async def standings(self, league: League) -> Table:
        """The league's table. Raises ``LiveError`` ("notfound": the league has none)."""
        obj = await self._net.get_json("espn", STANDINGS.format(sport=league.sport, slug=league.slug),
                                       ttl=TABLE_TTL, max_bytes=BIG_ANSWER)
        table = read_table(obj, league)
        if table is None:
            raise LiveError("notfound", "espn")
        table.url = f"{PAGE}/{league.page}/standings" if league.page else PAGE
        return table

    async def _teams(self, league: League) -> list[_Team]:
        """The league's teams. A list is asked for once a day: what is kept is the few words of
        each team, not the long answer."""
        kept = self._lists.get(league.key)
        if kept is not None and self._clock() < kept[0]:
            return kept[1]
        obj = await self._net.get_json("espn", self._base(league) + "/teams", params=dict(league.listing) or
                                       {"limit": "200"}, max_bytes=BIG_ANSWER)
        teams = read_teams(obj, league)
        if teams:
            self._lists[league.key] = (self._clock() + TEAMS_TTL, teams)
        return teams

    async def find_team(self, words: str, *, league: League | None = None, month: int = 0) -> list[_Team]:
        """The teams these words fit, the likeliest first ([] for none). ``month``: the month
        it is now (1 to 12), so that a league in season wins over one that rests."""
        raw = " ".join(str(words or "").split())[:60]
        full = _norm(raw)
        trimmed = " ".join(_FILLER.sub(" ", full).split())
        # The words as they are first ("Los Angeles FC"); then without the words that name no
        # team ("the Bears game" is "bears").
        readings = [_norm(_TEAM_ALIASES.get(reading, reading)) for reading in dict.fromkeys((full, trimmed)) if reading]
        if not readings:
            return []
        if league is not None:
            if not league.sides:
                return []
            groups = [[league]]
        else:
            # The leagues in season first, then those that rest, then the long college lists:
            # a group is only asked when the ones before it know no such team.
            groups = []
            for keys in (_SEARCH, _SEARCH_LATE):
                found = [_BY_WORDS[_norm(key)] for key in keys]
                playing = [one for one in found if not month or one.in_season(month)]
                groups += [group for group in (playing, [one for one in found if one not in playing]) if group]
        errors: list[LiveError] = []
        asked = 0
        listed: list[tuple[int, _Team]] = []
        rank = 0
        for leagues in groups:
            gone = False
            for one in leagues:
                rank += 1
                try:
                    teams = await self._teams(one)
                except LiveError as exc:
                    errors.append(exc)
                    if exc.kind in ("offline", "blocked", "limit"):
                        gone = True
                        break  # (the service is not there for any league)
                    continue
                asked += 1
                listed.extend((rank, team) for team in teams)
                if any(_fit(team, readings[0], raw) >= 100 for team in teams):
                    break  # (a full name: no other league needs asking)
            for reading in readings:
                fits = [(sure, at, team) for at, team in listed if (sure := _fit(team, reading, raw))]
                if fits:
                    # The surest first; of two as sure, the league asked earlier.
                    fits.sort(key=lambda fit: (-fit[0], fit[1]))
                    best = fits[0][0]
                    return [team for sure, _at, team in fits if sure >= best - 10][:6]
            if gone:
                break
        if not asked and errors:
            raise errors[0]
        return []

    async def team(self, words: str, *, league: League | None = None, month: int = 0) -> TeamReport:
        """A team's record, standing, last game and next games. Raises ``LiveError``:
        "notfound" when no team fits the words."""
        found = await self.find_team(words, league=league, month=month)
        if not found:
            raise LiveError("notfound", "espn")
        team = found[0]
        report = TeamReport(league=team.league, team=team.name, abbr=team.abbr,
                            others=[f"{other.name} ({other.league.name})" for other in found[1:5]])
        base = f"{self._base(team.league)}/teams/{team.id}"
        games: dict[str, Game] = {}
        failures: list[LiveError] = []
        try:
            schedule = await self._net.get_json("espn", base + "/schedule", ttl=SCHEDULE_TTL, max_bytes=BIG_ANSWER)
        except LiveError as exc:
            failures.append(exc)
            schedule = {}
        about = _d(_d(schedule).get("team"))
        page = about.get("clubhouse")
        if isinstance(page, str) and _TEAM_PAGE.fullmatch(page):
            report.url = page
        elif team.league.page:
            report.url = f"{PAGE}/{team.league.page}/scoreboard"
        report.record = _s(about.get("recordSummary"), 20)
        report.standing = _s(about.get("standingSummary"), 60)
        events = list(_l(_d(schedule).get("events")))
        try:
            own = await self._net.get_json("espn", base, ttl=SCHEDULE_TTL, max_bytes=BIG_ANSWER)
        except LiveError as exc:
            failures.append(exc)
            own = {}
        inner = _d(_d(own).get("team"))
        events.extend(_l(inner.get("nextEvent")))
        if not report.record:
            for item in _l(_d(inner.get("record")).get("items")):
                if _d(item).get("type") == "total":
                    report.record = _s(_d(item).get("summary"), 20)
        if not report.standing:
            report.standing = _s(inner.get("standingSummary"), 60)
        if len(failures) == 2:
            raise failures[0]
        for event in events:
            game = read_game(event, team.league)
            if game is not None and game.start:
                games.setdefault(_s(str(_d(event).get("id") or ""), 20) or game.start + game.name, game)
        ordered = sorted(games.values(), key=lambda game: game.start)
        over = [game for game in ordered if game.state == "post"]
        report.last = over[-1] if over else None
        report.live = next((game for game in ordered if game.state == "in"), None)
        after = report.last.start if report.last is not None else ""
        report.upcoming = [game for game in ordered if game.state == "pre" and game.start > after][:MAX_UPCOMING]
        return report
