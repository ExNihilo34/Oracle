"""Sports (``oracle.live.sports``): which league the words mean, what is asked of the scoreboard
service, and how its answers are read. The internet is ``tests.fakes_live.FakeNet``.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import pytest

from oracle.live import sports
from oracle.live.net import LiveError
from oracle.live.sports import LEAGUES, Game, Row, Side, Sports, league_for, moment
from tests.fakes_live import (
    BEARS,
    BILLS,
    ESPN,
    LIONS,
    PACKERS,
    FakeNet,
    LiveClock,
    espn_board,
    espn_event,
    espn_standings,
    espn_team,
    espn_teams,
    fetcher,
    offline,
)

NFL = league_for("nfl")
NBA = league_for("nba")
BULLS = espn_team(4, "Chicago", "Bulls", "CHI")
CUBS = espn_team(16, "Chicago", "Cubs", "CHC")
GIANTS_NFL = espn_team(19, "New York", "Giants", "NYG")
GIANTS_MLB = espn_team(26, "San Francisco", "Giants", "SF")
UNITED = espn_team(360, "Manchester", "United", "MAN", shortDisplayName="Man United", nickname="Man United")

FINAL = espn_event(401, BEARS, BILLS, "2026-12-21T01:20Z", "post", score=("34", "31"), records=("11-3", "10-4"),
                   tv="NBC")
LIVE = espn_event(402, LIONS, PACKERS, "2026-12-20T21:25Z", "in", score=("14", "10"), tv="FOX/FOX Deportes")
LATER = espn_event(403, PACKERS, BEARS, "2026-12-28T18:00Z")


def league_web(teams: dict[str, list[dict[str, Any]]]) -> FakeNet:
    """An internet where ESPN knows these teams ("football/nfl": [...]) and no others."""
    web = FakeNet().on(ESPN, espn_teams())
    for path, listed in teams.items():
        web.on(f"{ESPN}{path}/teams", espn_teams(*listed))
    return web


def lists(web: FakeNet) -> list[str]:
    """The leagues whose list of teams was asked for, in order."""
    return [r["path"].split("/sports/")[1].removesuffix("/teams") for r in web.requests if r["path"].endswith("/teams")]


# ---------------------------------------------------------------------------
# Words to a league, text to a moment
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("words", "key"), [
    ("NFL", "nfl"), ("nfl", "nfl"), ("football", "nfl"), ("the Premier League", "premier league"), ("EPL", "premier league"),
    ("soccer", "premier league"), ("Premier League table", "premier league"), ("NBA scores", "nba"),
    ("NBA league standings", "nba"), ("college hoops", "college basketball"), ("March Madness", "college basketball"),
    ("NCAAF", "college football"), ("Champions League results tonight", "champions league"),
    ("La Liga fixtures this weekend", "la liga"), ("Brasileirão", "brasileirao"), ("Formula One", "f1"),
    ("golf", "pga"), ("tennis", "atp"), ("women's college basketball", "women's college basketball"),
    ("eng.1", "premier league"), ("mens-college-basketball", "college basketball"),
])
def test_how_people_name_a_league(words: str, key: str) -> None:
    assert league_for(words).key == key


@pytest.mark.parametrize("words", ["", "  ", "quidditch", "the league", "Chicago Bears", None, 5, ["nfl"]])
def test_words_that_name_no_league(words: object) -> None:
    assert league_for(words) is None


def test_the_table_of_leagues_is_sound() -> None:
    assert len({league.key for league in LEAGUES}) == len(LEAGUES)
    for league in LEAGUES:
        assert league.key == league.key.lower() and league.sport and league.slug and league.name
        assert league.months and all(1 <= month <= 12 for month in league.months)
        assert league_for(league.key) is league and league_for(league.name) is not None
    assert NFL.in_season(12) and NFL.in_season(1) and not NFL.in_season(7)
    assert league_for("premier league").draws and league_for("premier league").soccer and not NFL.draws
    assert not league_for("f1").sides and not league_for("ufc").sides


@pytest.mark.parametrize(("text", "when"), [
    ("2026-12-20T18:00Z", datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)),
    ("2026-12-20T18:00:30Z", datetime(2026, 12, 20, 18, 0, 30, tzinfo=timezone.utc)),
    (" 2026-12-20T18:00:30.000Z ", datetime(2026, 12, 20, 18, 0, 30, tzinfo=timezone.utc)),
    ("2026-12-20T18:00", None), ("2026-12-20", None), ("2026-13-40T18:00Z", None), ("soon", None), ("", None),
    (None, None), (1797627601, None),
])
def test_the_services_times_are_read_as_utc(text: object, when: datetime | None) -> None:
    assert moment(text) == when


# ---------------------------------------------------------------------------
# Scores
# ---------------------------------------------------------------------------


async def test_the_scoreboard_of_a_league() -> None:
    web = FakeNet().on(f"{ESPN}football/nfl/scoreboard", espn_board([LATER, FINAL, LIVE]))
    board = await Sports(fetcher(web)).scores(NFL)
    assert (board.league, board.week, board.day, board.more, board.next_day) == (NFL, "Week 15", "", 0, "")
    assert board.url == "https://www.espn.com/nfl/scoreboard"
    # The game being played comes first; the others in the order they begin.
    assert [g.name for g in board.games] == ["Detroit Lions at Green Bay Packers", "Chicago Bears at Buffalo Bills",
                                             "Green Bay Packers at Chicago Bears"]
    live, final, later = board.games
    assert final == Game(
        name="Chicago Bears at Buffalo Bills", start="2026-12-21T01:20Z", state="post", detail="Final",
        sides=(Side(name="Chicago Bears", abbr="CHI", score="34", home=False, winner=True, record="11-3"),
               Side(name="Buffalo Bills", abbr="BUF", score="31", home=True, winner=False, record="10-4")),
        venue="Buffalo Stadium, Buffalo, NY", tv="NBC", note="Week 15")
    assert (live.state, live.detail, live.tv) == ("in", "3:41 - 2nd Quarter", "FOX, FOX Deportes")
    assert [(s.abbr, s.score, s.winner) for s in live.sides] == [("DET", "14", None), ("GB", "10", None)]
    assert (later.state, later.detail) == ("pre", "")  # its hour is told in the user's time, not in these words
    assert [s.score for s in later.sides] == ["", ""]
    (request,) = web.requests
    assert request["path"] == "/apis/site/v2/sports/football/nfl/scoreboard" and request["query"] == {}


@pytest.mark.parametrize(("part", "week", "said"), [
    (2, 15, "Week 15"),
    (1, 2, "preseason Week 2"),
    # The weeks are counted anew after the regular season: the bowl games and the playoffs begin
    # with a "Week 1" that would read as the first week of September.
    (3, 1, "the postseason"),
    (3, 4, "the postseason"),
    (14308, 7, "Week 7"),  # (a number that names no part: the week as it is)
])
def test_a_football_week_says_which_part_of_the_season_it_is(part: int, week: int, said: str) -> None:
    assert sports.read_board(espn_board([FINAL], week=week, part=part), NFL).week == said
    assert sports.read_board(espn_board([FINAL], week=week, part=part), league_for("college football")).week == said
    # Only football counts its season in weeks.
    assert sports.read_board(espn_board([FINAL], week=week, part=part), NBA).week == ""


def test_a_week_without_a_season_around_it_is_still_a_week() -> None:
    for season in (None, "junk", [], {}, {"type": "3"}, {"type": True}):
        answer = {**espn_board([FINAL], week=3), "season": season}
        assert sports.read_board(answer, NFL).week == "Week 3"
    for week in (None, "junk", {}, {"number": "3"}, {"number": True}, {"number": 3.5}):
        assert sports.read_board({**espn_board([FINAL], part=3), "week": week}, NFL).week == ""


async def test_a_day_and_what_a_league_needs_besides() -> None:
    web = FakeNet().on(ESPN, espn_board([], week=None, day="2026-12-19"))
    board = await Sports(fetcher(web)).scores(NBA, day=date(2026, 12, 20))
    assert (board.day, board.week, board.games, board.url) == ("2026-12-20", "", [],
                                                               "https://www.espn.com/nba/scoreboard")
    assert web.requests[-1]["query"] == {"dates": "20261220"}
    await Sports(fetcher(web)).scores(league_for("college football"), day=date(2026, 12, 20))
    assert web.requests[-1]["path"].endswith("/football/college-football/scoreboard")
    assert web.requests[-1]["query"] == {"groups": "80", "limit": "200", "dates": "20261220"}
    soccer = FakeNet().on(ESPN, espn_board([FINAL]))
    board = await Sports(fetcher(soccer)).scores(league_for("premier league"))
    assert board.week == "" and soccer.requests[0]["path"].endswith("/soccer/eng.1/scoreboard")
    assert board.url == "https://www.espn.com/soccer/scoreboard"


async def test_a_day_without_games_names_the_next_one_with_games() -> None:
    calendar = ("2026-12-18T08:00Z", "2026-12-20T08:00Z", "2026-12-23T08:00Z", "2026-12-25T08:00Z", "later", 5)
    web = FakeNet().on(ESPN, espn_board([], week=None, day="2026-12-21", calendar=calendar))
    assert (await Sports(fetcher(web)).scores(NBA)).next_day == "2026-12-23"
    # An answer that does not say its own day: the day that was asked for counts.
    web = FakeNet().on(ESPN, espn_board([], week=None, calendar=calendar))
    assert (await Sports(fetcher(web)).scores(NBA, day=date(2026, 12, 24))).next_day == "2026-12-25"
    assert (await Sports(fetcher(web, LiveClock(t=5_000.0))).scores(NBA)).next_day == ""
    played = FakeNet().on(ESPN, espn_board([FINAL], calendar=calendar, day="2026-12-21"))
    assert (await Sports(fetcher(played)).scores(NBA)).next_day == ""


async def test_a_long_scoreboard_is_cut_and_says_by_how_much() -> None:
    events = [espn_event(500 + i, BEARS, BILLS, f"2026-12-20T{i % 24:02d}:00Z") for i in range(sports.MAX_GAMES + 5)]
    web = FakeNet().on(ESPN, espn_board(events))
    board = await Sports(fetcher(web)).scores(NFL)
    assert (len(board.games), board.more) == (sports.MAX_GAMES, 5)


async def test_a_scoreboard_that_cannot_be_read_or_had() -> None:
    for answer in ({}, [], {"events": "many"}, {"error": "x"}):
        with pytest.raises(LiveError) as caught:
            await Sports(fetcher(FakeNet().on(ESPN, answer))).scores(NFL)
        assert (caught.value.kind, caught.value.service) == ("failed", "espn")
    with pytest.raises(LiveError) as caught:
        await Sports(fetcher(FakeNet().on(ESPN, offline))).scores(NFL)
    assert caught.value.kind == "offline"
    odd = espn_board(["junk", {"id": "1"}, {"name": "A game without anything else"}])
    board = await Sports(fetcher(FakeNet().on(ESPN, odd))).scores(NFL)
    assert board.games == [Game(name="A game without anything else", start="", state="pre")]


async def test_scores_are_half_a_minute_fresh() -> None:
    web = FakeNet().on(ESPN, espn_board([LIVE]))
    clock = LiveClock()
    scores = Sports(fetcher(web, clock))
    await scores.scores(NFL)
    await scores.scores(NFL)
    assert len(web.requests) == 1
    clock.t += sports.SCORES_TTL + 1
    await scores.scores(NFL)
    assert len(web.requests) == 2


def test_the_parts_of_a_game_are_read_with_care() -> None:
    postponed = espn_event(410, BEARS, BILLS, "2026-12-21T01:20Z", note="NFC Wild Card Playoffs")
    for where in (postponed["status"], postponed["competitions"][0]["status"]):
        where["type"].update(name="STATUS_POSTPONED", description="Postponed")
    postponed["competitions"][0]["series"] = {"summary": "Bears lead series 2-1"}
    postponed["timeValid"] = False
    game = sports.read_game(postponed, NFL)
    assert (game.state, game.detail, game.time_known) == ("pre", "Postponed", False)
    assert game.note == "NFC Wild Card Playoffs; Bears lead series 2-1"

    objects = espn_event(411, BEARS, BILLS, "2026-12-21T01:20Z", "post",
                         score=({"value": 34.0, "displayValue": "34"}, 31.0))
    objects["competitions"][0]["competitors"][0]["record"] = [{"displayValue": "10-4-1"}]
    objects["competitions"][0]["venue"] = {"fullName": "Wembley  Stadium", "address": {"city": "London",
                                                                                      "country": "England"}}
    objects["competitions"][0]["broadcasts"] = [{"market": {"type": "National"}, "media": {"shortName": "ESPN"}},
                                                {"market": {"type": "Home"}, "media": {"shortName": "Local"}}]
    del objects["date"]  # (the game's own time counts when the event has none)
    game = sports.read_game(objects, NFL)
    assert [(s.score, s.record) for s in game.sides] == [("34", ""), ("31", "10-4-1")]
    assert (game.venue, game.tv, game.start) == ("Wembley Stadium, London, England", "ESPN", "2026-12-21T01:20Z")
    for nameless in (None, {}, {"competitions": []}, "event"):
        assert sports.read_game(nameless, NFL) is None


@pytest.mark.parametrize(("score", "said"), [
    ("34", "34"), (34, "34"), (34.0, "34"), (6.5, "6.5"), (0, "0"), (0.0, "0"), ({"displayValue": "2 (4)"}, "2 (4)"),
    (float("nan"), ""), (float("inf"), ""), (10 ** 400, ""), (-(10 ** 400), ""), (True, ""), (None, ""), ([34], ""),
    ({"value": 34.0}, ""),
])
def test_a_score_is_a_number_people_can_read_or_nothing(score: object, said: str) -> None:
    assert sports._score(score) == said


# ---------------------------------------------------------------------------
# Events without two sides
# ---------------------------------------------------------------------------


def part(name: str, state: str, *drivers: tuple[int, str]) -> dict[str, Any]:
    return {"type": {"abbreviation": name}, "status": {"type": {"state": state}},
            "competitors": [{"order": order, "athlete": {"displayName": driver}} for order, driver in drivers]}


def test_a_race_weekend_tells_the_leaders_of_its_last_part() -> None:
    weekend = {"id": "600", "date": "2026-12-06T13:00Z", "name": "Example Grand Prix",
               "status": {"type": {"name": "STATUS_SCHEDULED", "state": "pre"}},
               "competitions": [part("FP1", "post", (1, "Driver Nine")),
                                part("Qual", "post", (2, "Driver Two"), (1, "Driver One"), (3, "Driver Three")),
                                part("Race", "pre")]}
    game = sports.read_game(weekend, league_for("f1"))
    assert game == Game(name="Example Grand Prix", start="2026-12-06T13:00Z", state="pre", note="Qual",
                        lines=("1. Driver One", "2. Driver Two", "3. Driver Three"))
    many = {**weekend, "competitions": [part("Race", "post", *[(i, f"Driver {i}") for i in range(1, 21)])]}
    assert len(sports.read_game(many, league_for("f1")).lines) == sports.MAX_LINES
    nothing_yet = {**weekend, "competitions": [part("FP1", "pre"), part("Race", "pre")]}
    assert sports.read_game(nothing_yet, league_for("f1")).lines == ()


def test_two_names_are_a_match_and_many_parts_a_card() -> None:
    def bout(first: str, second: str, winner: int = 0) -> dict[str, Any]:
        return {"status": {"type": {"state": "post" if winner else "pre"}}, "competitors": [
            {"order": 1, "athlete": {"displayName": first}, "winner": winner == 1},
            {"order": 2, "athlete": {"fullName": second}, "winner": winner == 2}]}

    match = {"name": "Example Open Final", "date": "2026-12-06T13:00Z", "competitions": [bout("Player A", "Player B", 2)],
             "status": {"type": {"state": "post", "detail": "Final"}}}
    assert sports.read_game(match, league_for("atp")).lines == ("Player B beat Player A",)
    undecided = {**match, "competitions": [{**bout("Player A", "Player B"), "status": {"type": {"state": "in"}}}]}
    assert sports.read_game(undecided, league_for("atp")).lines == ("Player A vs Player B",)
    card = {"name": "Example Fight Night", "date": "2026-12-06T23:00Z",
            "competitions": [bout(f"Fighter {i}A", f"Fighter {i}B", 1 if i < 3 else 0) for i in range(12)]}
    lines = sports.read_game(card, league_for("ufc")).lines
    assert len(lines) == sports.MAX_LINES
    assert lines[:4] == ("Fighter 0A beat Fighter 0B", "Fighter 1A beat Fighter 1B", "Fighter 2A beat Fighter 2B",
                         "Fighter 3A vs Fighter 3B")


# ---------------------------------------------------------------------------
# Finding a team
# ---------------------------------------------------------------------------

IN_DECEMBER = ["football/nfl", "basketball/nba", "hockey/nhl", "soccer/eng.1", "soccer/usa.1", "soccer/esp.1",
               "soccer/ger.1", "soccer/ita.1", "soccer/fra.1", "soccer/mex.1"]


async def test_a_full_name_asks_one_league() -> None:
    web = league_web({"football/nfl": [BEARS, BILLS, PACKERS, LIONS], "basketball/nba": [BULLS]})
    found = await Sports(fetcher(web)).find_team("Chicago Bears", month=12)
    assert [(t.name, t.abbr, t.id, t.league.key) for t in found] == [("Chicago Bears", "CHI", "3", "nfl")]
    assert lists(web) == ["football/nfl"] and web.requests[0]["query"] == {"limit": "200"}


async def test_a_nickname_asks_the_leagues_in_season_first() -> None:
    web = league_web({"football/nfl": [BEARS, BILLS], "basketball/nba": [BULLS], "baseball/mlb": [CUBS]})
    scores = Sports(fetcher(web))
    assert [t.name for t in await scores.find_team("Bears", month=12)] == ["Chicago Bears"]
    assert lists(web) == IN_DECEMBER  # baseball rests in December: not asked, the Bears were found
    assert [t.name for t in await scores.find_team("Cubs", month=12)] == ["Chicago Cubs"]
    assert "baseball/mlb" in lists(web)  # nobody in season is called that: the leagues that rest are asked


async def test_a_city_fits_several_teams_and_the_league_in_season_wins() -> None:
    web = league_web({"football/nfl": [BEARS, BILLS], "basketball/nba": [BULLS], "baseball/mlb": [CUBS]})
    winter = await Sports(fetcher(web)).find_team("Chicago", month=12)
    assert [t.name for t in winter] == ["Chicago Bears", "Chicago Bulls"]
    summer = await Sports(fetcher(web)).find_team("Chicago", month=7)
    assert [t.name for t in summer] == ["Chicago Cubs"]  # (football and basketball rest in July)
    anytime = await Sports(fetcher(web)).find_team("Chicago")
    assert [t.name for t in anytime] == ["Chicago Bears", "Chicago Bulls", "Chicago Cubs"]


async def test_a_league_that_is_named_is_the_only_one_asked() -> None:
    web = league_web({"football/nfl": [GIANTS_NFL, BEARS], "baseball/mlb": [GIANTS_MLB]})
    scores = Sports(fetcher(web))
    assert [t.name for t in await scores.find_team("Giants", league=league_for("mlb"), month=12)] == [
        "San Francisco Giants"]
    assert lists(web) == ["baseball/mlb"]
    assert await scores.find_team("Giants", league=league_for("nba"), month=12) == []
    assert await scores.find_team("Verstappen", league=league_for("f1")) == []  # (a race has no teams of two)
    both = await scores.find_team("Giants")
    assert [(t.name, t.league.key) for t in both] == [("New York Giants", "nfl"), ("San Francisco Giants", "mlb")]


@pytest.mark.parametrize(("words", "team"), [
    ("the Bears game", "Chicago Bears"), ("Bears score tonight", "Chicago Bears"), ("CHI", "Chicago Bears"),
    ("gb", "Green Bay Packers"), ("Green Bay", "Green Bay Packers"), ("green-bay-packers", "Green Bay Packers"),
    ("Packers", "Green Bay Packers"), ("Man Utd", "Manchester United"), ("man united", "Manchester United"),
    ("Manchester United FC", "Manchester United"), ("bay packers", "Green Bay Packers"),
    ("Packers Green", "Green Bay Packers"),
    # A saint is written short or in full.
    ("the PSG game", "Paris Saint-Germain"), ("Paris St. Germain", "Paris Saint-Germain"),
    ("Saint Louis Blues", "St. Louis Blues"), ("St Louis", "St. Louis Blues"), ("Saints", "New Orleans Saints"),
])
async def test_how_fans_say_a_team(words: str, team: str) -> None:
    saints, blues = espn_team(18, "New Orleans", "Saints", "NO"), espn_team(19, "St. Louis", "Blues", "STL")
    germain = espn_team(160, "Paris", "Saint-Germain", "PSG")
    web = league_web({"football/nfl": [BEARS, BILLS, PACKERS, LIONS, saints], "soccer/eng.1": [UNITED],
                      "hockey/nhl": [blues], "soccer/fra.1": [germain]})
    found = await Sports(fetcher(web)).find_team(words, month=12)
    assert found and found[0].name == team


async def test_words_no_team_is_called() -> None:
    web = league_web({"football/nfl": [BEARS, BILLS, PACKERS, LIONS]})
    scores = Sports(fetcher(web))
    for words in ("Quidditch Harpies", "", "   ", "the game tonight", "B", "ars"):
        assert await scores.find_team(words, month=12) == [], words


async def test_a_list_of_teams_is_asked_once_a_day() -> None:
    web = league_web({"football/nfl": [BEARS, BILLS]})
    clock = LiveClock()
    scores = Sports(fetcher(web, clock), clock=clock)
    for _ in range(3):
        await scores.find_team("Chicago Bears", month=12)
    assert lists(web) == ["football/nfl"]
    clock.t += sports.TEAMS_TTL + 1
    await scores.find_team("Chicago Bears", month=12)
    assert lists(web) == ["football/nfl", "football/nfl"]


async def test_teams_in_an_unexpected_shape_are_left_out() -> None:
    odd = espn_teams(BEARS, {**BILLS, "isActive": False}, {**PACKERS, "id": "nine"}, {**LIONS, "displayName": ""})
    odd["sports"][0]["leagues"][0]["teams"] += [None, {"team": "Bears"}, {}]
    assert [t.name for t in sports.read_teams(odd, NFL)] == ["Chicago Bears"]
    for nothing in (None, [], {}, {"sports": []}, {"sports": [{"leagues": []}]}, {"sports": [{"leagues": [{}]}]}):
        assert sports.read_teams(nothing, NFL) == []


async def test_a_service_that_is_gone_is_not_asked_league_after_league() -> None:
    web = FakeNet().on(ESPN, (429, ""))
    with pytest.raises(LiveError) as caught:
        await Sports(fetcher(web)).find_team("Bears", month=12)
    assert caught.value.kind == "blocked" and len(web.requests) == 1
    with pytest.raises(LiveError) as caught:
        await Sports(fetcher(FakeNet().on(ESPN, offline))).team("Bears", month=12)
    assert caught.value.kind == "offline"
    # One league's list failing is stepped over.
    web = league_web({"basketball/nba": [BULLS]}).on(f"{ESPN}football/nfl/teams", (500, ""))
    assert [t.name for t in await Sports(fetcher(web)).find_team("Bulls", month=12)] == ["Chicago Bulls"]


# ---------------------------------------------------------------------------
# A team's report
# ---------------------------------------------------------------------------

SCHEDULE = {
    "team": {"id": "3", "abbreviation": "CHI", "displayName": "Chicago Bears", "recordSummary": "11-3",
             "standingSummary": "1st in NFC North",
             "clubhouse": "https://www.espn.com/nfl/team/_/name/chi/chicago-bears"},
    "events": [
        espn_event(301, BEARS, PACKERS, "2026-12-07T18:00Z", "post",
                   score=({"value": 24.0, "displayValue": "24"}, {"value": 17.0, "displayValue": "17"})),
        espn_event(302, LIONS, BEARS, "2026-12-14T18:00Z", "post",
                   score=({"value": 20.0, "displayValue": "20"}, {"value": 27.0, "displayValue": "27"})),
        espn_event(303, BEARS, BILLS, "2026-12-21T01:20Z"),
        espn_event(304, PACKERS, BEARS, "2026-12-28T18:00Z"),
        espn_event(305, BEARS, LIONS, "2027-01-03T18:00Z"),
        espn_event(306, BILLS, BEARS, "2027-01-10T18:00Z"),
    ],
}
OWN = {"team": {**BEARS, "record": {"items": [{"type": "home", "summary": "6-1"}, {"type": "total", "summary": "11-3"}]},
                "standingSummary": "1st in NFC North", "nextEvent": [espn_event(303, BEARS, BILLS, "2026-12-21T01:20Z")]}}


def bears_web() -> FakeNet:
    web = league_web({"football/nfl": [BEARS, BILLS, PACKERS, LIONS], "basketball/nba": [BULLS]})
    web.on(f"{ESPN}football/nfl/teams/3", OWN).on(f"{ESPN}football/nfl/teams/3/schedule", SCHEDULE)
    return web


async def test_a_team_with_its_record_its_last_game_and_its_next_ones() -> None:
    web = bears_web()
    report = await Sports(fetcher(web)).team("Chicago Bears", month=12)
    assert (report.league, report.team, report.abbr, report.record, report.standing) == (
        NFL, "Chicago Bears", "CHI", "11-3", "1st in NFC North")
    assert report.url == "https://www.espn.com/nfl/team/_/name/chi/chicago-bears" and report.others == []
    assert report.last.name == "Detroit Lions at Chicago Bears" and report.live is None
    assert [(s.abbr, s.score) for s in report.last.sides] == [("DET", "20"), ("CHI", "27")]
    assert [g.start for g in report.upcoming] == ["2026-12-21T01:20Z", "2026-12-28T18:00Z", "2027-01-03T18:00Z"]
    assert [r["path"].split("/nfl/")[1] for r in web.requests] == ["teams", "teams/3/schedule", "teams/3"]


async def test_a_team_that_is_playing_right_now() -> None:
    web = bears_web()
    playing = {**SCHEDULE, "events": [*SCHEDULE["events"][:2],
                                      espn_event(303, BEARS, BILLS, "2026-12-21T01:20Z", "in", score=("7", "3"))]}
    web.on(f"{ESPN}football/nfl/teams/3/schedule", playing)
    report = await Sports(fetcher(web)).team("Bears", league=NFL)
    assert report.live.name == "Chicago Bears at Buffalo Bills" and report.live.detail == "3:41 - 2nd Quarter"
    assert report.upcoming == []  # (the same game from the other answer is not told twice)


async def test_other_teams_the_words_fit_are_named() -> None:
    web = bears_web()
    report = await Sports(fetcher(web)).team("Chicago", month=12)
    assert report.team == "Chicago Bears" and report.others == ["Chicago Bulls (NBA)"]


async def test_a_team_report_from_one_answer_alone() -> None:
    web = bears_web().on(f"{ESPN}football/nfl/teams/3/schedule", (500, ""))
    report = await Sports(fetcher(web)).team("Chicago Bears", month=12)
    assert (report.record, report.standing, report.last) == ("11-3", "1st in NFC North", None)
    assert [g.start for g in report.upcoming] == ["2026-12-21T01:20Z"]
    assert report.url == "https://www.espn.com/nfl/scoreboard"

    web = bears_web().on(f"{ESPN}football/nfl/teams/3", (500, "")).on(f"{ESPN}football/nfl/teams/3/schedule", SCHEDULE)
    report = await Sports(fetcher(web)).team("Chicago Bears", month=12)
    assert report.record == "11-3" and len(report.upcoming) == 3

    web = bears_web().on(f"{ESPN}football/nfl/teams/3", (500, ""))
    with pytest.raises(LiveError) as caught:
        await Sports(fetcher(web.on(f"{ESPN}football/nfl/teams/3/schedule", (404, "")))).team("Chicago Bears")
    assert caught.value.kind == "notfound"
    with pytest.raises(LiveError) as caught:
        await Sports(fetcher(bears_web())).team("Quidditch Harpies", month=12)
    assert caught.value.kind == "notfound"


async def test_only_the_teams_own_page_is_pointed_at() -> None:
    for page in ("https://evil.example.org/nfl/team/_/name/chi/chicago-bears", "javascript:alert(1)", 5,
                 "https://www.espn.com/nfl/team/_/name/chi/chicago-bears?next=https://evil.example.org"):
        web = bears_web().on(f"{ESPN}football/nfl/teams/3/schedule", {**SCHEDULE, "team": {**SCHEDULE["team"],
                                                                                           "clubhouse": page}})
        assert (await Sports(fetcher(web)).team("Chicago Bears")).url == "https://www.espn.com/nfl/scoreboard"


# ---------------------------------------------------------------------------
# Standings
# ---------------------------------------------------------------------------


async def test_the_table_of_a_league() -> None:
    answer = espn_standings({"AFC East": [("Buffalo Bills", {"wins": "10", "losses": "4", "winPercent": ".714"})],
                             "NFC North": [("Chicago Bears", {"wins": "11", "losses": "3"}),
                                           ("Detroit Lions", {"wins": "9", "losses": "5"})]})
    web = FakeNet().on("https://site.api.espn.com/apis/v2/sports/football/nfl/standings", answer)
    table = await Sports(fetcher(web)).standings(NFL)
    assert table.league is NFL and table.url == "https://www.espn.com/nfl/standings"
    assert table.groups == [
        ("AFC East", [Row("Buffalo Bills", (("wins", "10"), ("losses", "4"), ("winPercent", ".714")))]),
        ("NFC North", [Row("Chicago Bears", (("wins", "11"), ("losses", "3"))),
                       Row("Detroit Lions", (("wins", "9"), ("losses", "5")))])]
    assert (table.groups[1][1][0].stat("wins"), table.groups[1][1][0].stat("ties")) == ("11", "")
    assert web.requests[0]["path"] == "/apis/v2/sports/football/nfl/standings"


def test_a_table_inside_a_table_and_a_table_without_rows() -> None:
    division = espn_standings({"NFC North": [("Chicago Bears", {"wins": "11"})]})["children"][0]
    nested = {"name": "NFL", "children": [{"name": "NFC", "children": [division, "junk"]}, None]}
    assert [name for name, _rows in sports.read_table(nested, NFL).groups] == ["NFC North"]
    whole = {"name": "Premier League", "standings": {"entries": [
        {"team": {"displayName": "Example United"}, "stats": [{"type": "points", "displayValue": "40"}, {}, None,
                                                               {"name": "rank"}]},
        {"athlete": {"displayName": "Driver One"}, "stats": "none"}, {"team": {}}, "junk"]}}
    (group,) = sports.read_table(whole, league_for("premier league")).groups
    assert group == ("Premier League", [Row("Example United", (("points", "40"),)), Row("Driver One")])
    long = espn_standings({"All": [(f"Team {i}", {"wins": str(i)}) for i in range(sports.MAX_ROWS + 9)]})
    assert len(sports.read_table(long, NFL).groups[0][1]) == sports.MAX_ROWS
    for nothing in (None, [], {}, {"children": []}, {"standings": {"entries": []}}):
        assert sports.read_table(nothing, NFL) is None


def test_a_group_is_put_in_the_order_its_rows_say() -> None:
    # A soccer conference comes in no order at all; every row says its place in the table.
    mls = espn_standings({"Eastern Conference": [("Team C", {"rank": "3", "points": "40"}),
                                                  ("Team A", {"rank": "1", "points": "55"}),
                                                  ("Team B", {"rank": "2", "points": "50"})],
                          "Western Conference": [("Team E", {"rank": "2"}), ("Team D", {"rank": "1"})]}, name="MLS")
    table = sports.read_table(mls, league_for("mls"))
    assert [[row.team for row in rows] for _name, rows in table.groups] == [["Team A", "Team B", "Team C"],
                                                                            ["Team D", "Team E"]]
    assert (table.orders, table.order, table.order_of(1), table.order_of(2)) == (["rank", "rank"], "rank", "rank", "")
    # An NFL conference comes division by division; every row says its seed for the playoffs,
    # where the leaders of the divisions come before teams with better records.
    afc = espn_standings({"American Football Conference": [
        ("East First", {"playoffSeed": "1", "wins": "12", "losses": "2"}),
        ("East Second", {"playoffSeed": "5", "wins": "11", "losses": "3"}),
        ("East Third", {"playoffSeed": "12", "wins": "4", "losses": "10"}),
        ("North First", {"playoffSeed": "4", "wins": "8", "losses": "6"}),
        ("North Second", {"playoffSeed": "6", "wins": "8", "losses": "6"}),
        ("South First", {"playoffSeed": "2", "wins": "10", "losses": "4"}),
        ("West First", {"playoffSeed": "3", "wins": "9", "losses": "5"}),
        ("West Second", {"playoffSeed": "10", "wins": "6", "losses": "8"})]})
    table = sports.read_table(afc, NFL)
    assert [row.team for row in table.groups[0][1]] == ["East First", "South First", "West First", "North First",
                                                        "East Second", "North Second", "West Second", "East Third"]
    assert (table.orders, table.order) == (["seed"], "seed")
    # The place in the table goes before the seed where a row says both.
    both = espn_standings({"All": [("Second", {"rank": "2", "playoffSeed": "1"}),
                                   ("First", {"rank": "1", "playoffSeed": "2"})]})
    assert ([row.team for row in sports.read_table(both, NFL).groups[0][1]], sports.read_table(both, NFL).order) \
        == (["First", "Second"], "rank")


@pytest.mark.parametrize("places", [
    ("2", "2", "1"),  # one place said twice
    ("1", "", "2"),  # a row that does not say its place
    ("1", "0", "2"),  # before the season every team is "0"
    ("1", "2nd", "3"),
    ("1", "-", "2"),
    ("0", "0", "0"),
])
def test_a_group_whose_rows_do_not_say_where_they_stand_stays_as_it_came(places: tuple[str, ...]) -> None:
    for field_name in ("rank", "playoffSeed"):
        answer = espn_standings({"All": [(f"Team {i}", {"wins": "1", field_name: place} if place else {"wins": "1"})
                                         for i, place in enumerate(places)]})
        table = sports.read_table(answer, NFL)
        assert [row.team for row in table.groups[0][1]] == ["Team 0", "Team 1", "Team 2"]
        assert (table.orders, table.order) == ([""], "")


def test_groups_put_in_order_in_different_ways_are_told_apart() -> None:
    answer = espn_standings({"Seeded": [("B", {"playoffSeed": "2"}), ("A", {"playoffSeed": "1"})],
                             "As sent": [("Y", {"wins": "1"}), ("X", {"wins": "9"})],
                             "Ranked": [("N", {"rank": "2"}), ("M", {"rank": "1"})]})
    table = sports.read_table(answer, NFL)
    assert [[row.team for row in rows] for _name, rows in table.groups] == [["A", "B"], ["Y", "X"], ["M", "N"]]
    # No one word is true of the whole table, so it has none; each group keeps its own.
    assert (table.orders, table.order) == (["seed", "", "rank"], "")
    assert [table.order_of(at) for at in (-1, 0, 1, 2, 3)] == ["", "seed", "", "rank", ""]
    # A table made by hand says nothing about its order.
    assert sports.Table(league=NFL, groups=[("", [Row("A")])]).order == ""


async def test_a_league_without_a_table() -> None:
    web = FakeNet().on("https://site.api.espn.com/apis/v2/", {"name": "UFC", "children": []})
    with pytest.raises(LiveError) as caught:
        await Sports(fetcher(web)).standings(league_for("ufc"))
    assert (caught.value.kind, caught.value.service) == ("notfound", "espn")
