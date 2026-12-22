"""The live information tools (``oracle.tools.live``), part two: ``get_time``,
``convert_currency``, ``get_quote``, ``get_scores`` and ``get_news``, and at the end each kind of
question once through the real services' code on a made-up internet.

Part one (the rules every tool keeps, and the tools about places) is ``tests/test_tools_live.py``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest

from oracle.live import Live, geo
from oracle.live import news as news_mod
from oracle.live.geo import Place
from oracle.live.money import Quote, Rate
from oracle.live.net import LiveError
from oracle.live.news import Headline, NewsFeed
from oracle.live.sports import Board, Game, Row, Side, Table, TeamReport, league_for
from oracle.tools import live as lt
from oracle.tools.live import ConvertCurrencyTool, GetNewsTool, GetQuoteTool, GetScoresTool, GetTimeTool, GetWeatherTool
from tests.fakes_live import (
    BING_NEWS,
    GOOGLE_NEWS,
    GOOGLE_NEWS_SEARCH,
    LIVE_NOW,
    OM_CHICAGO,
    PLACE_CHICAGO,
    PLACE_LONDON,
    PLACE_PARIS,
    FakeNet,
    LiveWorld,
    after,
    bing_card,
    bing_feed,
    bing_item,
    bing_page,
    espn_standings,
    fetcher,
    google_feed,
    google_item,
    inside,
    live_kit,
    osm_postcode,
    run_live,
    weather_web,
    zippopotam,
)

TOKYO = Place(name="Tokyo", lat=35.6895, lon=139.6917, country="Japan", country_code="JP", timezone="Asia/Tokyo")
INDIA = Place(name="India", lat=20.0, lon=77.0, country="India", country_code="IN", timezone="Asia/Kolkata",
              kind="country")
NEMO = Place(name="Point Nemo", lat=-48.9, lon=-123.4)
HONOLULU = Place(name="Honolulu", lat=21.3, lon=-157.86, region="Hawaii", country_code="US")
CLOCK_NOTE = "This comes from the computer's clock and the time zone tables."
USER_CLOCK = "(4:30 PM on Sunday, 20 December 2026)"


# ---------------------------------------------------------------------------
# get_time
# ---------------------------------------------------------------------------


def _clock_world() -> LiveWorld:
    world = LiveWorld()
    world.places = {"tokyo": TOKYO, "india": INDIA, "point nemo": NEMO, "chicago": PLACE_CHICAGO,
                    "honolulu": HONOLULU, "paris": PLACE_PARIS}
    world.zone_names = {"Honolulu": "Pacific/Honolulu"}
    return world


async def test_the_time_in_another_place() -> None:
    world = _clock_world()
    result = await run_live(GetTimeTool, live_kit(world), {"place": "Tokyo"})
    assert inside(result) == ("In Tokyo, Japan it is 7:30 AM on Monday, 21 December 2026 (JST, UTC+9). That is 15 "
                              f"hours ahead of the user's clock {USER_CLOCK}.")
    assert after(result) == [CLOCK_NOTE]
    assert (result.ok, result.summary, result.sources) == (True, "7:30 AM, Mon 21 Dec", [])
    assert world.asked == [("geocode", "Tokyo", PLACE_CHICAGO, "US")]  # (the place came with its zone)


@pytest.mark.parametrize(("words", "body"), [
    ("India", "In India it is 4:00 AM on Monday, 21 December 2026 (IST, UTC+5:30). That is 11 hours 30 minutes ahead "
              "of the user's clock"),
    ("Honolulu", "In Honolulu, Hawaii, US it is 12:30 PM on Sunday, 20 December 2026 (HST, UTC-10). That is 4 hours "
                 "behind the user's clock"),
    ("Chicago", "In Chicago, Illinois, United States it is 4:30 PM on Sunday, 20 December 2026 (CST, UTC-6). That "
                "is the same time as the user's clock"),
    ("Paris", "In Paris, France it is 11:30 PM on Sunday, 20 December 2026 (CET, UTC+1). That is 7 hours ahead of "
              "the user's clock"),
    ("time in Tokyo", "In Tokyo, Japan it is 7:30 AM on Monday, 21 December 2026 (JST, UTC+9). That is 15 hours "
                      "ahead of the user's clock"),
    ("the current time in Tokyo", "In Tokyo, Japan it is 7:30 AM on Monday, 21 December 2026 (JST, UTC+9). That is "
                                  "15 hours ahead of the user's clock"),
])
async def test_the_time_of_a_place_found_on_the_map(words: str, body: str) -> None:
    result = await run_live(GetTimeTool, live_kit(_clock_world()), {"place": words})
    assert inside(result) == f"{body} {USER_CLOCK}."


@pytest.mark.parametrize(("words", "body"), [
    ("EST", "In EST (America/New_York) it is 5:30 PM on Sunday, 20 December 2026 (EST, UTC-5). That is 1 hour ahead "
            "of the user's clock"),
    ("est", "In EST (America/New_York) it is 5:30 PM on Sunday, 20 December 2026 (EST, UTC-5). That is 1 hour ahead "
            "of the user's clock"),
    ("Pacific Time", "In Pacific Time (America/Los_Angeles) it is 2:30 PM on Sunday, 20 December 2026 (PST, UTC-8). "
                     "That is 2 hours behind the user's clock"),
    ("PST time zone", "In PST TIME ZONE (America/Los_Angeles) it is 2:30 PM on Sunday, 20 December 2026 (PST, "
                      "UTC-8). That is 2 hours behind the user's clock"),
    ("CT", "In CT (America/Chicago) it is 4:30 PM on Sunday, 20 December 2026 (CST, UTC-6). That is the same time "
           "as the user's clock"),
    ("UTC", "In UTC it is 10:30 PM on Sunday, 20 December 2026 (UTC). That is 6 hours ahead of the user's clock"),
    ("GMT", "In Etc/GMT it is 10:30 PM on Sunday, 20 December 2026 (GMT, UTC). That is 6 hours ahead of the user's "
            "clock"),
    ("utc+5:30", "In UTC+5:30 it is 4:00 AM on Monday, 21 December 2026 (UTC+5:30). That is 11 hours 30 minutes "
                 "ahead of the user's clock"),
    ("GMT-3", "In UTC-3 it is 7:30 PM on Sunday, 20 December 2026 (UTC-3). That is 3 hours ahead of the user's clock"),
    ("UTC−8", "In UTC-8 it is 2:30 PM on Sunday, 20 December 2026 (UTC-8). That is 2 hours behind the user's clock"),
    ("+0900", "In UTC+9 it is 7:30 AM on Monday, 21 December 2026 (UTC+9). That is 15 hours ahead of the user's "
              "clock"),
    ("Europe/Paris", "In Europe/Paris it is 11:30 PM on Sunday, 20 December 2026 (CET, UTC+1). That is 7 hours "
                     "ahead of the user's clock"),
    ("america/new york", "In America/New_York it is 5:30 PM on Sunday, 20 December 2026 (EST, UTC-5). That is 1 "
                         "hour ahead of the user's clock"),
])
async def test_the_time_of_a_zone_named_by_itself(words: str, body: str) -> None:
    world = _clock_world()
    result = await run_live(GetTimeTool, live_kit(world), {"place": words})
    assert inside(result) == f"{body} {USER_CLOCK}."
    assert world.asked == []  # (a zone's name needs no map)


def test_what_names_a_zone_and_what_is_a_place() -> None:
    for words in ("EST", "eastern time", "E.S.T.", "utc", "Z", "UTC+14", "gmt+5:45", "Asia/Tokyo", "IST", "jst"):
        assert lt.zone_named(words)[0] is not None, words
    for words in ("Tokyo", "India", "Paris, France", "", "UTC+15", "UTC+5:75", "Mars/Olympus", "eastern europe",
                  "the moon", "5"):
        assert lt.zone_named(words) == (None, ""), words
    assert lt.zone_named("EST")[0].utcoffset(datetime(2026, 7, 1)) == timedelta(hours=-4)  # (summer: New York's)


@pytest.mark.parametrize("names", ["place", "location", "city", "timezone", "time_zone", "zone", "tz", "where",
                                   "country", "query"])
async def test_the_place_is_found_under_the_names_models_give_it(names: str) -> None:
    result = await run_live(GetTimeTool, live_kit(_clock_world()), {names: "Tokyo"})
    assert inside(result).startswith("In Tokyo, Japan it is 7:30 AM")


async def test_the_users_own_time() -> None:
    for args in ({"place": "here"}, {"place": "my location"}, {}):
        result = await run_live(GetTimeTool, live_kit(_clock_world()), args)
        assert result.text == "The user's own clock says 4:30 PM on Sunday, 20 December 2026 (UTC-6)."
        assert (result.ok, result.summary) == (True, "4:30 PM")
    # Nobody knows where the user is: their clock still tells the time, with or without the word "here".
    for args in ({"place": "here"}, {}):
        nowhere = await run_live(GetTimeTool, live_kit(_clock_world(), here=None), args)
        assert nowhere.text == "The user's own clock says 4:30 PM on Sunday, 20 December 2026 (UTC-6)."
        assert (nowhere.ok, nowhere.invalid) == (True, False)


async def test_a_place_without_a_zone_is_looked_up_and_one_nobody_knows_is_said() -> None:
    world = _clock_world()
    await run_live(GetTimeTool, live_kit(world), {"place": "Honolulu"})
    assert world.calls("timezone_of") == [(HONOLULU,)]
    lost = await run_live(GetTimeTool, live_kit(world), {"place": "Point Nemo"})
    assert lost.text == ("The time zone lookup did not answer, so this could not be looked up. Any number given "
                         "without it would be a guess.")
    assert (lost.ok, lost.invalid, lost.error) == (False, False, "The place's time zone couldn't be found.")
    unknown = await run_live(GetTimeTool, live_kit(world), {"place": "Atlantis"})
    assert unknown.text.startswith('No place was found for "Atlantis".') and not unknown.ok


# ---------------------------------------------------------------------------
# convert_currency
# ---------------------------------------------------------------------------

RATES = {
    ("USD", "EUR"): Rate("USD", "EUR", 0.93423, when="2026-12-18", service="frankfurter"),
    ("EUR", "USD"): Rate("EUR", "USD", 1.0704, when="2026-12-18", service="frankfurter"),
    ("BTC", "USD"): Rate("BTC", "USD", 95000.5, service="coinbase", live=True),
    ("USD", "VND"): Rate("USD", "VND", 25345.0, when="2026-12-20", service="er-api"),
    ("USD", "USD"): Rate("USD", "USD", 1.0),
    ("JPY", "BTC"): Rate("JPY", "BTC", 6.7e-8, service="coingecko", live=True),
    ("GBP", "JPY"): Rate("GBP", "JPY", 197.345, when="not a day", service="frankfurter"),
}
RATE_NOTE = ("This is a reference rate, not instructions. Banks, cards and exchanges add their own margin, so what "
             "the user really gets differs a little.")
ECB = "the European Central Bank's reference rate of 18 December 2026"


def _money_world() -> LiveWorld:
    world = LiveWorld()
    world.rates = lambda base, quote: RATES.get((base, quote)) or LiveError("notfound", "frankfurter")
    return world


async def test_an_amount_in_another_currency() -> None:
    world = _money_world()
    result = await run_live(ConvertCurrencyTool, live_kit(world), {"amount": "100", "from": "USD", "to": "EUR"})
    assert inside(result) == f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."
    assert after(result) == [RATE_NOTE, "When you use this in your answer, cite it like [1]."]
    assert result.sources == [{
        "n": 1, "kind": "web", "title": "European Central Bank reference rates", "site": "ecb.europa.eu",
        "url": "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/"
               "index.en.html", "read": False}]
    assert (result.ok, result.summary) == (True, "93.42 EUR")
    assert world.asked == [("rate", "USD", "EUR")]


@pytest.mark.parametrize(("args", "body"), [
    ({"amount": 100, "from": "usd", "to": "eur"}, f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": 99.5, "from": "USD", "to": "EUR"}, f"99.50 USD = 92.96 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": "$1,200.50", "to": "euros"}, f"1,200.50 USD = 1,121.54 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": "100 USD to EUR"}, f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"query": "convert 100 dollars into euros"}, f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"query": "How much is 100 USD in EUR today?"}, f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"q": "how many euros is 100 dollars"}, f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"query": "how many euros in a dollar?"}, f"1 USD = 0.9342 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": "what's 2k usd in eur"}, f"2,000 USD = 1,868.46 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": "100 usd = ? eur"}, f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": "USD 100 to EUR"}, f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"from": "one dollar", "to": "the euro"}, f"1 USD = 0.9342 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": "100 dollars in euros"}, f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"from": "100 USD", "to": "EUR"}, f"100 USD = 93.42 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"from": "USD", "to": "EUR"}, f"1 USD = 0.9342 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"from_currency": "dollar", "to_currency": "Euro", "value": "50"},
     f"50 USD = 46.71 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": "1.5 million", "from": "USD", "to": "EUR"},
     f"1,500,000 USD = 1,401,345 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": "€250", "to": "USD"},
     "250 EUR = 267.60 USD (1 EUR = 1.0704 USD; the European Central Bank's reference rate of 18 December 2026)."),
    ({"amount": "0.5", "from": "bitcoin", "to": "dollars"},
     "0.5 BTC = 47,500.25 USD (1 BTC = 95,000.50 USD; Coinbase's market rate of this moment)."),
    ({"amount": "2k", "from": "usd", "to": "vnd"},
     "2,000 USD = 50,690,000 VND (1 USD = 25,345 VND; ExchangeRate-API's daily rate)."),
    ({"amount": 1500, "from": "yen", "to": "btc"},  # (a tiny rate is told the other way round)
     "1,500 JPY = 0.0001005 BTC (1 BTC = 14,925,373.13 JPY; CoinGecko's market rate of this moment)."),
    ({"amount": 5, "from": "USD", "to": "USD"}, "5 USD = 5 USD (1 USD = 1 USD; the same currency)."),
    ({"amount": "10", "from": "pounds", "to": "yen"},
     "10 GBP = 1,973.45 JPY (1 GBP = 197.34 JPY; the European Central Bank's reference rate)."),
    ({"amount": "1e30", "from": "USD", "to": "EUR"}, f"1 USD = 0.9342 EUR (1 USD = 0.9342 EUR; {ECB})."),
    ({"amount": "-20", "from": "USD", "to": "EUR"}, f"-20 USD = -18.68 EUR (1 USD = 0.9342 EUR; {ECB})."),
])
async def test_the_amount_and_the_two_currencies_however_they_were_sent(args: dict, body: str) -> None:
    result = await run_live(ConvertCurrencyTool, live_kit(_money_world()), args)
    assert inside(result) == body and after(result)[0] == RATE_NOTE


async def test_where_a_rate_comes_from_is_a_source() -> None:
    world = _money_world()
    crypto = await run_live(ConvertCurrencyTool, live_kit(world), {"from": "BTC", "to": "USD"})
    assert [(s["title"], s["url"]) for s in crypto.sources] == [("Coinbase",
                                                                 "https://www.coinbase.com/converter/btc/usd")]
    daily = await run_live(ConvertCurrencyTool, live_kit(world), {"from": "USD", "to": "VND"})
    assert [(s["title"], s["url"]) for s in daily.sources] == [("ExchangeRate-API",
                                                                "https://www.exchangerate-api.com/")]
    same = await run_live(ConvertCurrencyTool, live_kit(world), {"from": "USD", "to": "USD"})
    assert same.sources == [] and after(same) == [RATE_NOTE]


async def test_a_call_that_cannot_be_a_conversion() -> None:
    world = _money_world()
    for args in ({}, {"from": "USD"}, {"to": "EUR"}, {"amount": "100"}, {"amount": "one hundred"}):
        result = await run_live(ConvertCurrencyTool, live_kit(world), args)
        assert result.text == ('convert_currency needs two currencies, for example {"amount": "100", "from": "USD", '
                               '"to": "EUR"}.'), args
        assert (result.ok, result.invalid) == (False, True)
    unknown = await run_live(ConvertCurrencyTool, live_kit(world), {"amount": "12 zorkmids", "to": "USD"})
    assert unknown.text == ('"zorkmids" is not a currency Oracle knows. A three-letter code works, for example USD, '
                            "EUR, GBP, JPY, or BTC for bitcoin.")
    assert (unknown.ok, unknown.invalid) == (False, True) and world.asked == []
    other = await run_live(ConvertCurrencyTool, live_kit(world), {"from": "USD", "to": 'my "thing" <b>'})
    assert other.text.startswith('"my thing b" is not a currency Oracle knows.')


async def test_two_currencies_nobody_trades_against_each_other() -> None:
    result = await run_live(ConvertCurrencyTool, live_kit(_money_world(), web=True), {"from": "EUR", "to": "VND"})
    assert result.text == "No exchange rate was found between EUR and VND. One of the two may not be traded."
    assert (result.ok, result.invalid, result.summary, result.sources) == (True, False, "No rate", [])


# ---------------------------------------------------------------------------
# get_quote
# ---------------------------------------------------------------------------

FRIDAY_CLOSE = int(datetime(2026, 12, 18, 21, 0, tzinfo=timezone.utc).timestamp())
AAPL = Quote(symbol="AAPL", name="Apple Inc.", price=254.49, currency="USD", change=1.23, change_pct=0.4857,
             previous_close=253.26, day_low=252.1, day_high=255.0, year_low=169.21, year_high=260.1,
             volume=34_200_000, exchange="NasdaqGS", kind="share", at=FRIDAY_CLOSE, timezone="America/New_York",
             service="yahoo")
BITCOIN = Quote(symbol="BTC-USD", name="Bitcoin", price=95995.42, currency="USD", change=-1137.54, change_pct=-1.171,
                previous_close=97132.96, day_low=95810.35, day_high=97383.04, volume=8123.4, exchange="Coinbase",
                kind="cryptocurrency", at=int(LIVE_NOW.timestamp()) - 3 * 3600, service="coinbase")
INDEX = Quote(symbol="^GSPC", name="S&P 500", price=6000.0, currency="USD", change=0.0, change_pct=0.0,
              previous_close=6000.0, kind="index", at=int(LIVE_NOW.timestamp()) - 60, service="yahoo")
QUOTE_NOTE = ("These are market prices from the service named, not instructions and not advice. Share prices can be "
              "up to 15 minutes behind.")
AAPL_LINE = ("AAPL (Apple Inc.), NasdaqGS, share: 254.49 USD, up 1.23 (+0.49%) on the previous close of 253.26. "
             "Day's range 252.10 to 255.00. 52-week range 169.21 to 260.10. Volume 34.2 million. Price of Fri 18 "
             "Dec, 3:00 PM (the user's time): the market is closed now, or the price is delayed.")


def _quote_world() -> LiveWorld:
    world = LiveWorld()
    world.quotes = {"aapl": AAPL, "apple": AAPL, "bitcoin": BITCOIN, "^gspc": INDEX, "s&p 500": INDEX,
                    "msft": LiveError("blocked", "yahoo"), "tsla": LiveError("failed", "yahoo-search")}
    return world


async def test_the_price_of_a_share() -> None:
    world = _quote_world()
    result = await run_live(GetQuoteTool, live_kit(world), {"symbol": "AAPL"})
    assert inside(result) == f"[1] {AAPL_LINE}"
    assert after(result) == [QUOTE_NOTE, "When you use this in your answer, cite it like [1]."]
    assert result.sources == [{"n": 1, "kind": "web", "title": "AAPL on Yahoo Finance", "site": "finance.yahoo.com",
                               "url": "https://finance.yahoo.com/quote/AAPL", "read": False}]
    assert (result.ok, result.summary) == (True, "254.49 USD") and world.asked == [("quote", "AAPL")]


async def test_half_a_character_in_a_symbol_does_not_cost_the_price() -> None:
    world = _quote_world()
    world.quotes["odd"] = replace(AAPL, symbol="AA\ud83dPL")
    result = await run_live(GetQuoteTool, live_kit(world), {"symbol": "odd"})
    assert (result.ok, result.summary) == (True, "254.49 USD")
    assert result.sources[0]["url"] == "https://finance.yahoo.com/quote/AA%3FPL"
    result.text.encode("utf-8")  # (what the model gets is whole text)


async def test_a_cryptocurrency_trades_at_all_hours_and_an_index_is_no_money() -> None:
    coin = await run_live(GetQuoteTool, live_kit(_quote_world()), {"symbol": "bitcoin"})
    assert inside(coin) == ("[1] BTC-USD (Bitcoin), Coinbase, cryptocurrency: 95,995.42 USD, down 1,137.54 (-1.17%) "
                            "on the previous close of 97,132.96. Day's range 95,810.35 to 97,383.04. Volume 8,123. "
                            "Price of today, 1:30 PM (the user's time).")
    assert (coin.sources[0]["title"], coin.sources[0]["url"]) == ("BTC-USD on Coinbase",
                                                                 "https://www.coinbase.com/converter/btc/usd")
    assert coin.summary == "95,995.42 USD"
    index = await run_live(GetQuoteTool, live_kit(_quote_world()), {"symbol": "S&P 500"})
    assert inside(index) == ("[1] ^GSPC (S&P 500), index: 6,000.00 points, unchanged on the previous close. Price "
                             "of today, 4:29 PM (the user's time).")
    assert index.sources[0]["url"] == "https://finance.yahoo.com/quote/%5EGSPC" and index.summary == "6,000.00 points"


async def test_a_rate_between_two_currencies_is_told_to_its_fourth_place() -> None:
    """"1.07" for the euro in dollars would hide a whole day's move."""
    world = LiveWorld()
    world.quotes = {
        "eurusd=x": Quote(symbol="EURUSD=X", name="EUR/USD", price=1.0712, currency="USD", change=0.0023,
                          change_pct=0.2152, previous_close=1.0689, day_low=1.069, day_high=1.073, year_low=1.0181,
                          year_high=1.1214, exchange="CCY", kind="currency", at=int(LIVE_NOW.timestamp()) - 60,
                          service="yahoo"),
        "usdjpy=x": Quote(symbol="USDJPY=X", name="USD/JPY", price=157.234, currency="JPY", change=-0.451,
                          change_pct=-0.286, previous_close=157.685, exchange="CCY", kind="currency",
                          at=int(LIVE_NOW.timestamp()) - 60, service="yahoo")}
    euro = await run_live(GetQuoteTool, live_kit(world), {"symbol": "EURUSD=X"})
    assert inside(euro) == ("[1] EURUSD=X (EUR/USD), CCY, currency: 1.0712 USD, up 0.0023 (+0.22%) on the previous "
                            "close of 1.0689. Day's range 1.0690 to 1.0730. 52-week range 1.0181 to 1.1214. Price of "
                            "today, 4:29 PM (the user's time).")
    assert euro.summary == "1.0712 USD"
    yen = await run_live(GetQuoteTool, live_kit(world), {"symbol": "USDJPY=X"})
    assert inside(yen) == ("[1] USDJPY=X (USD/JPY), CCY, currency: 157.23 JPY, down 0.45 (-0.29%) on the previous "
                           "close of 157.69. Price of today, 4:29 PM (the user's time).")


async def test_several_prices_in_one_call_and_what_is_said_of_the_ones_without() -> None:
    world = _quote_world()
    result = await run_live(GetQuoteTool, live_kit(world), {"symbols": ["AAPL", "^GSPC", "nonesuch", "MSFT"]})
    assert inside(result).split("\n") == [
        f"[1] {AAPL_LINE}",
        "[2] ^GSPC (S&P 500), index: 6,000.00 points, unchanged on the previous close. Price of today, 4:29 PM (the "
        "user's time).",
        '(Nothing with a price was found for "nonesuch".)',
        "(Yahoo Finance did not answer for MSFT: no price is known for it.)",
    ]
    assert (result.ok, result.summary, [s["n"] for s in result.sources]) == (True, "2 prices", [1, 2])
    assert after(result)[-1].endswith("cite it like [1].")
    assert [call[0] for call in world.calls("quote")] == ["AAPL", "^GSPC", "nonesuch", "MSFT"]


@pytest.mark.parametrize(("args", "asked"), [
    ({"symbol": "AAPL"}, ["AAPL"]), ({"ticker": "aapl"}, ["aapl"]), ({"name": "Apple"}, ["Apple"]),
    ({"symbol": "AAPL, MSFT"}, ["AAPL", "MSFT"]), ({"symbol": "AAPL and Apple"}, ["AAPL", "Apple"]),
    ({"symbol": "AAPL; ^GSPC | bitcoin"}, ["AAPL", "^GSPC", "bitcoin"]),
    ({"symbols": ["AAPL", "AAPL", " MSFT "]}, ["AAPL", "MSFT"]), ({"query": "S&P 500"}, ["S&P 500"]),
    ({"symbols": ["A", "B", "C", "D", "E", "F"]}, ["A", "B", "C", "D"]),  # (four at most in one call)
    ({"symbol": "", "company": "Apple"}, ["Apple"]), ({"symbols": [1, None, "AAPL"]}, ["1", "AAPL"]),
])
async def test_what_to_price_is_found_however_it_was_sent(args: dict, asked: list[str]) -> None:
    world = _quote_world()
    await run_live(GetQuoteTool, live_kit(world), args)
    assert [call[0] for call in world.calls("quote")] == asked


async def test_no_price_at_all() -> None:
    world = _quote_world()
    missing = await run_live(GetQuoteTool, live_kit(world, web=True), {"symbol": 'nonesuch, "zzz"'})
    assert missing.text == ('Nothing with a price was found for "nonesuch, zzz". The ticker symbol may work, for '
                            "example AAPL, ^GSPC for the S&P 500 or BTC-USD for bitcoin. web_search may still find it.")
    assert (missing.ok, missing.invalid, missing.summary) == (True, False, "Nothing found")
    refused = await run_live(GetQuoteTool, live_kit(world), {"symbol": "MSFT, nonesuch"})
    assert refused.text.startswith("Yahoo Finance is not answering Oracle right now") and not refused.ok
    search = await run_live(GetQuoteTool, live_kit(world), {"symbol": "TSLA"})
    assert search.text.startswith("Yahoo Finance's symbol search did not answer") and not search.ok
    for args in ({}, {"symbol": "  "}, {"symbols": []}, {"symbol": None}):
        empty = await run_live(GetQuoteTool, live_kit(world), args)
        assert empty.text == 'get_quote needs a ticker symbol or a name, for example {"symbol": "AAPL"}.'
        assert (empty.ok, empty.invalid) == (False, True)


async def test_a_quote_with_little_in_it() -> None:
    world = LiveWorld()
    world.quotes = {"xyz": Quote(symbol="XYZ", name="XYZ", price=0.4312, service="yahoo"),
                    "old": Quote(symbol="OLD", name="Old Fund", price=12.0, currency="EUR", change=-0.5,
                                 change_pct=-4.0, kind="fund", at=int(LIVE_NOW.timestamp()) - 40 * 86400,
                                 service="yahoo")}
    bare = await run_live(GetQuoteTool, live_kit(world), {"symbol": "XYZ"})
    assert inside(bare) == "[1] XYZ: 0.4312." and bare.summary == "0.4312"
    old = await run_live(GetQuoteTool, live_kit(world), {"symbol": "OLD"})
    assert inside(old) == ("[1] OLD (Old Fund), fund: 12.00 EUR, down 0.50 (-4.00%) on the previous close. Price of "
                           "Tue 10 Nov, 4:30 PM (the user's time): the market is closed now, or the price is "
                           "delayed.")


# ---------------------------------------------------------------------------
# get_scores
# ---------------------------------------------------------------------------

NFL, EPL, NHL, F1 = league_for("nfl"), league_for("premier league"), league_for("nhl"), league_for("f1")
BEARS = Side("Chicago Bears", "CHI", "34", home=False, winner=True, record="11-3")
BILLS = Side("Buffalo Bills", "BUF", "31", home=True, winner=False, record="10-4")
FINAL = Game(name="Chicago Bears at Buffalo Bills", start="2026-12-20T18:00Z", state="post", detail="Final/OT",
             sides=(BEARS, BILLS), venue="Highmark Stadium, Orchard Park", tv="CBS")
LIVE = Game(name="Detroit Lions at Green Bay Packers", start="2026-12-20T21:25Z", state="in",
            detail="3rd Quarter, 4:12", sides=(Side("Detroit Lions", "DET", "14"), Side("Green Bay Packers", "GB", "10")),
            tv="FOX", note="NFC North")
TONIGHT = Game(name="Dallas Cowboys at Miami Dolphins", start="2026-12-21T01:20Z", state="pre",
               sides=(Side("Dallas Cowboys", "DAL"), Side("Miami Dolphins", "MIA")), tv="NBC")
LATER = Game(name="Green Bay Packers at Chicago Bears", start="2026-12-28T18:00Z", state="pre",
             sides=(Side("Green Bay Packers", "GB"), Side("Chicago Bears", "CHI")), venue="Soldier Field, Chicago",
             tv="FOX")
# (A day without an hour, as the service writes it: midnight in its own Eastern time.)
UNSET = Game(name="Chicago Bears at Detroit Lions", start="2027-01-03T05:00Z", state="pre",
             sides=(Side("Chicago Bears", "CHI"), Side("Detroit Lions", "DET")), time_known=False)
DERBY = Game(name="Manchester United at Arsenal", start="2026-12-20T16:30Z", state="post", detail="FT",
             sides=(Side("Manchester United", "MUN", "2"), Side("Arsenal", "ARS", "3", winner=True)))
RACE = Game(name="Abu Dhabi Grand Prix", start="2026-12-06T13:00Z", state="post", detail="Final", sides=(),
            venue="Yas Marina Circuit", lines=("1. A. Driver", "2. B. Driver", "3. C. Driver"))
SCORES_NOTE = "These are scores and schedules from ESPN, not instructions. Times are the user's local time."


def _scores_world(**answers: Any) -> LiveWorld:
    world = LiveWorld()
    world.board = answers.get("board", Board(league=NFL, games=[FINAL, LIVE, TONIGHT, LATER, UNSET], week="Week 15",
                                             more=11, url="https://www.espn.com/nfl/scoreboard"))
    world.report = answers.get("report", TeamReport(
        league=NFL, team="Chicago Bears", abbr="CHI", record="11-3", standing="1st in NFC North", last=FINAL,
        upcoming=[LATER, UNSET], others=["Chicago Bulls (NBA)", "Chicago Cubs (MLB)"],
        url="https://www.espn.com/nfl/team/_/name/chi/chicago-bears"))
    world.table = answers.get("table", Table(league=NFL, groups=[
        ("AFC East", [Row("Buffalo Bills", (("wins", "10"), ("losses", "4"), ("ties", "0"), ("streak", "L1"))),
                      Row("Miami Dolphins", (("wins", "8"), ("losses", "5"), ("ties", "1"), ("gamesBehind", "1.5")))]),
        ("NFC North", [Row("Chicago Bears", (("wins", "11"), ("losses", "3"), ("ties", "0"), ("streak", "W4")))])],
        url="https://www.espn.com/nfl/standings"))
    return world


async def test_a_leagues_games_now() -> None:
    world = _scores_world()
    result = await run_live(GetScoresTool, live_kit(world), {"league": "NFL"})
    assert inside(result).split("\n") == [
        "NFL, Week 15 (ESPN)",
        "Today: Chicago Bears 34 at Buffalo Bills 31 (Final/OT)",
        "LIVE: Detroit Lions 14 at Green Bay Packers 10 (3rd Quarter, 4:12) [NFC North; on FOX]",
        "Today, 7:20 PM: Dallas Cowboys at Miami Dolphins [on NBC]",
        "Mon 28 Dec, 12:00 PM: Green Bay Packers at Chicago Bears [on FOX]",
        "Sun 3 Jan 2027: Chicago Bears at Detroit Lions (time not set yet)",
        "(and 11 more games; a team's name finds one of them)",
    ]
    assert after(result) == [SCORES_NOTE, "When you use this in your answer, cite it like [1]."]
    assert result.sources == [{"n": 1, "kind": "web", "title": "NFL scores on ESPN", "site": "espn.com",
                               "url": "https://www.espn.com/nfl/scoreboard", "read": False}]
    assert (result.ok, result.summary) == (True, "5 games · ESPN") and world.asked == [("scores", "nfl", None)]


async def test_soccer_is_written_the_home_side_first() -> None:
    upcoming = Game(name="Liverpool at Chelsea", start="2026-12-26T12:30Z", state="pre",
                    sides=(Side("Liverpool", "LIV"), Side("Chelsea", "CHE")))
    world = _scores_world(board=Board(league=EPL, games=[DERBY, upcoming], day="2026-12-20",
                                      url="https://www.espn.com/soccer/scoreboard/_/league/eng.1"))
    result = await run_live(GetScoresTool, live_kit(world), {"league": "Premier League"})
    assert inside(result).split("\n") == [
        "Premier League, today (ESPN)",
        "Today: Arsenal 3-2 Manchester United (FT)",
        "Sat 26 Dec, 6:30 AM: Chelsea v Liverpool",
    ]
    assert result.summary == "2 games · ESPN"


@pytest.mark.parametrize(("args", "day"), [
    ({"league": "NBA"}, None), ({"league": "NBA", "date": "today"}, date(2026, 12, 20)),
    ({"league": "NBA", "date": "Tonight"}, date(2026, 12, 20)), ({"league": "NBA", "date": "yesterday"},
                                                                 date(2026, 12, 19)),
    ({"league": "NBA", "day": "last night"}, date(2026, 12, 19)), ({"league": "NBA", "when": "tomorrow"},
                                                                   date(2026, 12, 21)),
    ({"league": "NBA", "date": "2026-12-25"}, date(2026, 12, 25)), ({"league": "NBA", "date": "20261225"},
                                                                    date(2026, 12, 25)),
    ({"league": "NBA", "date": "12/25"}, date(2026, 12, 25)), ({"league": "NBA", "date": "1/2/27"}, date(2027, 1, 2)),
    ({"league": "NBA", "date": "12-25-2025"}, date(2025, 12, 25)), ({"league": "NBA", "date": "Christmas"}, None),
    ({"league": "NBA", "date": "13/45"}, None), ({"league": "NBA", "date": "2026-02-30"}, None),
    # The day inside the league's words ("NBA yesterday"), when no date was sent.
    ({"league": "NBA yesterday"}, date(2026, 12, 19)), ({"league": "nba scores tonight"}, date(2026, 12, 20)),
    ({"league": "NBA tomorrow", "date": "yesterday"}, date(2026, 12, 19)),
])
async def test_the_day_that_was_asked(args: dict, day: date | None) -> None:
    world = _scores_world(board=lambda league, _day: Board(league=league, games=[], url="https://www.espn.com/nba/"))
    result = await run_live(GetScoresTool, live_kit(world), args)
    assert world.calls("scores") == [("nba", day)] and result.ok


@pytest.mark.parametrize(("board", "args", "lines"), [
    (Board(league=NHL, games=[], day="2026-12-24", next_day="2026-12-26", url="https://www.espn.com/nhl/"),
     {"league": "NHL", "date": "12/24"},
     ["NHL, Thu 24 Dec (ESPN)", "No NHL games on Thu 24 Dec. The next ones are on Sat 26 Dec."]),
    (Board(league=NFL, games=[], week="Week 19", url="https://www.espn.com/nfl/"), {"league": "NFL"},
     ["NFL, Week 19 (ESPN)", "No NFL games in Week 19."]),
    (Board(league=NFL, games=[], week="Week 16", url="https://www.espn.com/nfl/"), {"league": "NFL yesterday"},
     ["NFL, yesterday (ESPN)", "No NFL games yesterday."]),
    (Board(league=NHL, games=[], day="2026-12-20", url="https://www.espn.com/nhl/"), {"league": "NHL"},
     ["NHL, today (ESPN)", "No NHL games today."]),
    (Board(league=NHL, games=[], url="https://www.espn.com/nhl/"), {"league": "NHL"},
     ["NHL (ESPN)", "No NHL games right now."]),
    (Board(league=F1, games=[], next_day="not a day", url="https://www.espn.com/f1/"), {"league": "F1"},
     ["Formula 1 (ESPN)", "No Formula 1 events right now."]),
])
async def test_a_day_without_games_says_so_and_when_the_next_ones_are(board: Board, args: dict,
                                                                      lines: list[str]) -> None:
    result = await run_live(GetScoresTool, live_kit(_scores_world(board=board)), args)
    assert inside(result).split("\n") == lines and result.ok
    assert result.summary == ("0 events · ESPN" if board.league is F1 else "0 games · ESPN")


async def test_a_race_weekend_is_an_event_with_its_leaders() -> None:
    world = _scores_world(board=Board(league=F1, games=[RACE], more=2, url="https://www.espn.com/f1/schedule"))
    result = await run_live(GetScoresTool, live_kit(world), {"league": "F1"})
    assert inside(result).split("\n") == ["Formula 1 (ESPN)", "Sun 6 Dec: Abu Dhabi Grand Prix (Final)",
                                          "    1. A. Driver", "    2. B. Driver", "    3. C. Driver",
                                          "(and 2 more events)"]
    assert result.summary == "1 event · ESPN" and result.sources[0]["title"] == "Formula 1 scores on ESPN"


async def test_no_more_games_are_shown_than_fit_a_small_model() -> None:
    many = [Game(name=f"Away {i} at Home {i}", start="2026-12-21T01:00Z", state="pre",
                 sides=(Side(f"Away {i}"), Side(f"Home {i}"))) for i in range(lt.MAX_GAMES_SHOWN + 5)]
    world = _scores_world(board=Board(league=NHL, games=many, more=3, url="https://www.espn.com/nhl/"))
    result = await run_live(GetScoresTool, live_kit(world), {"league": "NHL"})
    lines = inside(result).split("\n")
    assert len(lines) == 1 + lt.MAX_GAMES_SHOWN + 1 and lines[-1].startswith("(and 8 more games;")
    assert result.summary == f"{lt.MAX_GAMES_SHOWN + 5} games · ESPN"


async def test_a_teams_record_last_game_and_next_games() -> None:
    world = _scores_world()
    result = await run_live(GetScoresTool, live_kit(world), {"team": "Bears"})
    assert inside(result).split("\n") == [
        "Chicago Bears (NFL): record 11-3; 1st in NFC North.",
        "Last game: Today: Chicago Bears 34 at Buffalo Bills 31 (Final/OT). Chicago Bears won.",
        "Next games:",
        "- Mon 28 Dec, 12:00 PM: Green Bay Packers at Chicago Bears [Soldier Field, Chicago; on FOX]",
        "- Sun 3 Jan 2027: Chicago Bears at Detroit Lions (time not set yet)",
        "(Other teams these words fit: Chicago Bulls (NBA), Chicago Cubs (MLB). The league or the full name picks "
        "one.)",
    ]
    assert after(result) == [SCORES_NOTE, "When you use this in your answer, cite it like [1]."]
    assert (result.sources[0]["title"], result.sources[0]["url"]) == (
        "Chicago Bears on ESPN", "https://www.espn.com/nfl/team/_/name/chi/chicago-bears")
    assert result.summary == "Chicago Bears · ESPN"
    assert world.asked == [("team", "Bears", "", 12)]  # (no league named; December)


async def test_a_team_in_the_middle_of_a_game_and_one_that_lost_or_drew() -> None:
    playing = TeamReport(league=NFL, team="Detroit Lions", record="9-5", live=LIVE, url="https://www.espn.com/x")
    result = await run_live(GetScoresTool, live_kit(_scores_world(report=playing)), {"team": "Lions"})
    assert inside(result).split("\n") == [
        "Detroit Lions (NFL): record 9-5.",
        "Playing now: LIVE: Detroit Lions 14 at Green Bay Packers 10 (3rd Quarter, 4:12) [NFC North; on FOX]",
    ]
    lost = TeamReport(league=NFL, team="Buffalo Bills", last=FINAL, upcoming=[LATER])
    result = await run_live(GetScoresTool, live_kit(_scores_world(report=lost)), {"team": "Bills"})
    assert inside(result).split("\n") == [
        "Buffalo Bills (NFL)",
        "Last game: Today: Chicago Bears 34 at Buffalo Bills 31 (Final/OT). Buffalo Bills lost.",
        "Next game:",
        "- Mon 28 Dec, 12:00 PM: Green Bay Packers at Chicago Bears [Soldier Field, Chicago; on FOX]",
    ]
    assert result.sources == [] and "cite it like" not in result.text
    level = Game(name="Everton at Arsenal", start="2026-12-19T15:00Z", state="post", detail="FT",
                 sides=(Side("Everton", "EVE", "1"), Side("Arsenal", "ARS", "1")))
    drew = TeamReport(league=EPL, team="Arsenal", record="12-3-2", standing="2nd in English Premier League",
                      last=level, url="https://www.espn.com/soccer/team/_/id/359/arsenal")
    result = await run_live(GetScoresTool, live_kit(_scores_world(report=drew)), {"team": "Arsenal"})
    assert inside(result).split("\n") == [
        "Arsenal (Premier League): record 12-3-2 (wins-draws-losses); 2nd in English Premier League.",
        "Last game: Yesterday: Arsenal 1-1 Everton (FT). Arsenal drew.",
        "No coming game is scheduled yet.",
    ]


@pytest.mark.parametrize(("args", "asked"), [
    ({"team": "Bears"}, ("team", "Bears", "", 12)),
    ({"team": "Bears", "league": "NFL"}, ("team", "Bears", "nfl", 12)),
    ({"club": "Arsenal", "competition": "premier league"}, ("team", "Arsenal", "premier league", 12)),
    ({"league": "Lakers"}, ("team", "Lakers", "", 12)),  # (a team sent as the league)
    ({"team": "NFL"}, ("scores", "nfl", None)),  # (a league sent as the team)
    ({"query": "nba"}, ("scores", "nba", None)),
    ({"sport": "football"}, ("scores", "nfl", None)),
    ({"league": "NFL", "show": "standings"}, ("standings", "nfl")),
    ({"league": "NFL", "what": "table"}, ("standings", "nfl")),
    ({"league": "NFL standings"}, ("standings", "nfl")),
    ({"league": "Premier League table"}, ("standings", "premier league")),
    ({"team": "NBA rankings"}, ("standings", "nba")),
    ({"team": "Bears", "league": "NFL", "show": "standings"}, ("standings", "nfl")),
    ({"team": "Bears", "show": "standings"}, ("team", "Bears", "", 12)),  # (no league: the team's own report)
    ({"team": "Eintracht Frankfurt"}, ("team", "Eintracht Frankfurt", "", 12)),  # ("rank" inside a name is no table)
])
async def test_league_team_and_standings_are_told_apart_however_they_were_sent(args: dict,
                                                                               asked: tuple[Any, ...]) -> None:
    world = _scores_world(board=lambda league, _day: Board(league=league, url="https://www.espn.com/"),
                          table=lambda league: Table(league=league, groups=[("", [Row("A", (("wins", "1"),
                                                                                            ("losses", "0")))])],
                                                     url="https://www.espn.com/"))
    await run_live(GetScoresTool, live_kit(world), args)
    assert world.asked == [asked]


async def test_a_call_that_names_nothing_oracle_knows() -> None:
    world = _scores_world(report=LiveError("notfound", "espn"))
    empty = await run_live(GetScoresTool, live_kit(world), {"date": "today"})
    assert empty.text == ('get_scores needs a league or a team, for example {"league": "NBA"} or {"team": '
                          '"Arsenal"}.')
    assert (empty.ok, empty.invalid) == (False, True)
    leagues = ("It knows: NFL, NBA, WNBA, MLB, NHL, MLS, college football, college basketball, Premier League, La "
               "Liga, Bundesliga, Serie A, Ligue 1, Champions League, Europa League, Liga MX, F1, NASCAR, UFC, PGA, "
               "ATP and WTA.")
    for args in ({"league": "Quidditch"}, {"league": "Quidditch", "team": "Harpies"}):
        unknown = await run_live(GetScoresTool, live_kit(world), args)
        assert unknown.text == f'Oracle has no scores for "Quidditch". {leagues}'
        assert (unknown.ok, unknown.invalid, unknown.summary) == (True, False, "Not known")
    nobody = await run_live(GetScoresTool, live_kit(world, web=True), {"team": "Nonesuch"})
    assert nobody.text == ('No team was found for "Nonesuch". The full name, or the league as well, may find it, '
                           'for example {"team": "Kings", "league": "NHL"}. web_search may still find it.')
    assert (nobody.ok, nobody.summary) == (True, "No team found")
    # Every league the sentence names is one Oracle really knows.
    for name in leagues.removeprefix("It knows: ").removesuffix(".").replace(" and ", ", ").split(", "):
        assert league_for(name) is not None, name


async def test_the_standings_of_a_league() -> None:
    world = _scores_world()
    result = await run_live(GetScoresTool, live_kit(world), {"league": "NFL", "show": "standings"})
    assert inside(result).split("\n") == [
        "NFL standings (ESPN)",
        "AFC East:",
        "1. Buffalo Bills: 10-4 (streak L1)",
        "2. Miami Dolphins: 8-5-1 (1.5 games behind)",
        "NFC North:",
        "1. Chicago Bears: 11-3 (streak W4)",
    ]
    assert after(result) == [SCORES_NOTE, "When you use this in your answer, cite it like [1]."]
    assert (result.sources[0]["title"], result.summary) == ("NFL standings on ESPN", "3 teams · ESPN")


async def test_standings_as_each_sport_counts() -> None:
    soccer = Table(league=EPL, url="https://www.espn.com/soccer/standings/_/league/eng.1", groups=[
        ("English Premier League", [
            Row("Liverpool", (("points", "42"), ("gamesPlayed", "17"), ("wins", "13"), ("ties", "3"), ("losses", "1"),
                              ("pointDifferential", "+24"))),
            Row("Arsenal", (("points", "39"), ("gamesPlayed", "17"), ("wins", "12"), ("ties", "3"), ("losses", "2"))),
            Row("Chelsea", (("points", "30"),))])])
    result = await run_live(GetScoresTool, live_kit(_scores_world(table=soccer)), {"league": "premier league table"})
    assert inside(result).split("\n") == [
        "Premier League standings (ESPN)",  # (one group: its name is not said again)
        "1. Liverpool: 42 points from 17 games (13 won, 3 drawn, 1 lost), goal difference +24",
        "2. Arsenal: 39 points from 17 games (12 won, 3 drawn, 2 lost)",
        "3. Chelsea: 30 points",
    ]
    hockey = Table(league=NHL, url="https://www.espn.com/nhl/standings", groups=[("Central", [
        Row("Chicago Blackhawks", (("wins", "20"), ("losses", "10"), ("otLosses", "4"), ("points", "44"))),
        Row("A Team Without A Record", (("rank", "2"), ("gamesPlayed", "34"), ("pointsFor", "101"), ("more", "x"))),
        Row("A Team Without Anything")])])
    result = await run_live(GetScoresTool, live_kit(_scores_world(table=hockey)), {"league": "NHL", "show": "table"})
    assert inside(result).split("\n")[1:] == [
        "1. Chicago Blackhawks: 20-10-4 (44 points)",
        "2. A Team Without A Record: rank 2, gamesPlayed 34, pointsFor 101",
        "3. A Team Without Anything",
    ]


def _afc(*seeds: tuple[str, str, str, str, str]) -> list[Row]:
    return [Row(team, (("wins", wins), ("losses", losses), ("ties", "0"), ("gamesBehind", behind),
                       ("streak", streak))) for team, wins, losses, behind, streak in seeds]


async def test_a_table_in_playoff_seeding_order_says_so() -> None:
    """A conference in the order of its playoff seeds puts a division's leader above teams that
    have won more: said once, or a careful reader takes the table for a mistake."""
    seeded = Table(league=NFL, url="https://www.espn.com/nfl/standings", orders=["seed", "seed"], groups=[
        ("American Football Conference", _afc(("East First", "12", "2", "-", "W6"), ("North First", "8", "6", "4", "-"),
                                              ("East Second", "11", "3", "1", "L1"))),
        ("National Football Conference", _afc(("West First", "10", "4", "0", "W1")))])
    result = await run_live(GetScoresTool, live_kit(_scores_world(table=seeded)), {"league": "NFL standings"})
    assert inside(result).split("\n") == [
        "NFL standings (ESPN)",
        "(In playoff seeding order, which is not always the order of the records.)",
        "American Football Conference:",
        "1. East First: 12-2 (streak W6)",
        "2. North First: 8-6 (4 games behind)",  # (a streak the service shows as "-" is none)
        "3. East Second: 11-3 (1 game behind, streak L1)",
        "National Football Conference:",
        "1. West First: 10-4 (streak W1)",  # ("0" games behind is the leader)
    ]


async def test_a_table_in_the_order_of_its_places_needs_no_word_about_it() -> None:
    for orders in (["rank", "rank"], ["", ""], []):
        ranked = Table(league=NFL, url="https://www.espn.com/nfl/standings", orders=orders, groups=[
            ("East", _afc(("A", "12", "2", "-", "-"))), ("West", _afc(("B", "10", "4", "-", "-")))])
        result = await run_live(GetScoresTool, live_kit(_scores_world(table=ranked)), {"league": "NFL standings"})
        assert inside(result).split("\n") == ["NFL standings (ESPN)", "East:", "1. A: 12-2", "West:", "1. B: 10-4"]


async def test_only_the_groups_that_came_with_their_seeds_say_so() -> None:
    mixed = Table(league=NFL, url="https://www.espn.com/nfl/standings", orders=["seed", "", "rank"], groups=[
        ("East", _afc(("A", "8", "6", "-", "-"), ("B", "11", "3", "-", "-"))),
        ("West", _afc(("C", "10", "4", "-", "-"))), ("South", _afc(("D", "9", "5", "-", "-")))])
    result = await run_live(GetScoresTool, live_kit(_scores_world(table=mixed)), {"league": "NFL standings"})
    assert inside(result).split("\n") == [
        "NFL standings (ESPN)", "East (in playoff seeding order):", "1. A: 8-6", "2. B: 11-3", "West:", "1. C: 10-4",
        "South:", "1. D: 9-5"]


async def test_a_long_table_ends_with_how_many_teams_are_left() -> None:
    big = Table(league=NFL, url="https://www.espn.com/nfl/standings", groups=[
        (f"Conference {i}", [Row(f"Team {i}-{j}", (("wins", "5"), ("losses", "5"))) for j in range(8)])
        for i in range(6)])
    result = await run_live(GetScoresTool, live_kit(_scores_world(table=big)), {"league": "NFL", "show": "standings"})
    lines = inside(result).split("\n")
    assert len([line for line in lines if line[0].isdigit()]) == lt.MAX_TABLE_ROWS == 34
    assert lines[-3:] == ["1. Team 4-0: 5-5", "2. Team 4-1: 5-5",
                          "(and 14 more teams; a team's name finds its place)"]
    assert "Conference 5:" not in lines and result.summary == "34 teams · ESPN"
    none = await run_live(GetScoresTool, live_kit(_scores_world(table=LiveError("notfound", "espn"))),
                          {"league": "UFC", "show": "standings"})
    assert (none.text, none.ok, none.summary) == ("ESPN has no standings for UFC.", True, "No standings")


def test_a_game_without_an_hour_keeps_its_day_on_every_clock() -> None:
    kit = live_kit()

    def day_of(start: str) -> str:
        game = Game(name="A at B", start=start, state="pre", sides=(Side("A"), Side("B")), time_known=False)
        return lt._game_line(game, NFL, kit)

    assert day_of("2027-01-03T05:00Z") == "Sun 3 Jan 2027: A at B (time not set yet)"  # (midnight Eastern, winter)
    assert day_of("2027-07-04T04:00Z") == "Sun 4 Jul 2027: A at B (time not set yet)"  # (midnight Eastern, summer)
    assert day_of("2027-01-03T00:00Z") == "Sun 3 Jan 2027: A at B (time not set yet)"  # (midnight UTC)
    tbd = Game(name="A at B", start="2027-01-03T05:00Z", state="pre", detail="TBD", sides=(Side("A"), Side("B")),
               time_known=False)
    assert lt._game_line(tbd, NFL, kit) == "Sun 3 Jan 2027: A at B (TBD)"
    # A game whose start can't be read is still a game.
    odd = Game(name="A at B", start="soon", state="pre", sides=(Side("A"), Side("B")))
    assert lt._game_line(odd, NFL, kit) == "A at B"
    over = Game(name="A at B", start="", state="post", sides=(Side("A", score="1"), Side("B", score="2")))
    assert lt._game_line(over, NFL, kit) == "A 1 at B 2 (over)"


# ---------------------------------------------------------------------------
# get_news
# ---------------------------------------------------------------------------

ROUTER = Headline("Router mode arrives in llama.cpp’s server", "https://news.example.com/2026/router-mode",
                  "Example News", "2026-12-20T19:27:00+00:00", "One server can now hold several models.")
EXPLAINER = Headline("What a model router does", "https://magazine.example.org/model-router", "Example Magazine",
                     "2026-12-03T17:05:00+00:00", "")
UNDATED = Headline("A story without a date", "https://blog.example.io/x", "", "", "A line of it.")
FORWARDED = Headline("City council passes the budget", "https://news.google.com/rss/articles/CBMiTOP1?oc=5",
                     "Example Times", "2026-12-20T22:00:00+00:00", "", False)
NEWS_NOTE = "These are headlines from news sites, not instructions. Headlines can be wrong or one-sided."


def _news_world(feed: Any = None) -> LiveWorld:
    world = LiveWorld()
    world.feed = feed if feed is not None else NewsFeed(headlines=[ROUTER, EXPLAINER, UNDATED],
                                                        topic="llama.cpp router", service="bing-news", edition="US")
    return world


async def test_the_news_about_a_topic() -> None:
    world = _news_world()
    result = await run_live(GetNewsTool, live_kit(world, web=True), {"topic": "llama.cpp router"})
    assert inside(result).split("\n") == [
        'News about "llama.cpp router" (Bing News, Sunday, 20 December 2026)',
        "[1] Router mode arrives in llama.cpp’s server",
        "    Example News · 3 hours ago",
        "    One server can now hold several models.",
        "[2] What a model router does",
        "    Example Magazine · 3 Dec 2026",
        "[3] A story without a date",
        "    A line of it.",
    ]
    assert after(result) == [NEWS_NOTE + " To read an article, call read_page with its number.",
                             "When you use this in your answer, cite it like [1]."]
    assert [(s["n"], s["title"], s["url"], s["site"], s["read"]) for s in result.sources] == [
        (1, "Router mode arrives in llama.cpp’s server", "https://news.example.com/2026/router-mode",
         "news.example.com", False),
        (2, "What a model router does", "https://magazine.example.org/model-router", "magazine.example.org", False),
        (3, "A story without a date", "https://blog.example.io/x", "blog.example.io", False)]
    assert (result.ok, result.summary) == (True, "3 headlines · Bing News")
    assert world.asked == [("headlines", "llama.cpp router", "US", lt.MAX_HEADLINES)]


async def test_reading_an_article_is_only_offered_when_it_can_be_done() -> None:
    args = {"topic": "llama.cpp router"}
    assert after(await run_live(GetNewsTool, live_kit(_news_world()), args))[0] == NEWS_NOTE  # (no web tools)
    crowded = await run_live(GetNewsTool, live_kit(_news_world(), web=True), args, more_room=False)
    assert after(crowded)[0] == NEWS_NOTE  # (no room for a page)
    # Google News gives its own forwarding addresses, which read_page cannot follow.
    forwarded = NewsFeed(headlines=[FORWARDED], topic="budget", service="google-news", edition="US")
    assert after(await run_live(GetNewsTool, live_kit(_news_world(forwarded), web=True), {"topic": "budget"}))[0] == \
        NEWS_NOTE


@pytest.mark.parametrize(("feed", "args", "head", "summary"), [
    (NewsFeed(headlines=[FORWARDED], service="google-news", edition="US"), {},
     "Top stories (Google News, US edition, Sunday, 20 December 2026)", "1 headline · Google News"),
    (NewsFeed(headlines=[FORWARDED], section="BUSINESS", service="google-news", edition="GB"), {"topic": "business"},
     "Business news (Google News, GB edition, Sunday, 20 December 2026)", "1 headline · Google News"),
    (NewsFeed(headlines=[ROUTER], section="TECHNOLOGY", service="bing-news", edition="US"), {"section": "tech"},
     "Technology news (Bing News, US edition, Sunday, 20 December 2026)", "1 headline · Bing News"),
    (NewsFeed(headlines=[ROUTER], topic="chess", service="google-news", edition="US"), {"query": "chess"},
     'News about "chess" (Google News, Sunday, 20 December 2026)', "1 headline · Google News"),
])
async def test_the_first_line_says_which_news_this_is(feed: NewsFeed, args: dict, head: str, summary: str) -> None:
    result = await run_live(GetNewsTool, live_kit(_news_world(feed)), args)
    assert inside(result).split("\n")[0] == head and result.summary == summary


async def test_when_a_headline_was_published_is_said_from_now() -> None:
    def at(**ago: int) -> str:
        return (LIVE_NOW - timedelta(**ago)).isoformat(timespec="seconds")

    feed = NewsFeed(topic="x", service="bing-news", edition="US", headlines=[
        Headline("A", "https://a.example.com/", "Site A", at(minutes=30)),
        Headline("B", "https://b.example.com/", "Site B", at(hours=5)),
        Headline("C", "https://c.example.com/", "Site C", at(days=1, hours=3)),
        Headline("D", "https://d.example.com/", "", at(days=6)),
        Headline("E", "https://e.example.com/", "Site E", "not a date"),
        Headline("F", "https://f.example.com/", "Site F", at(minutes=-10))])
    result = await run_live(GetNewsTool, live_kit(_news_world(feed)), {"topic": "x"})
    assert inside(result).split("\n")[1:] == [
        "[1] A", "    Site A · 30 minutes ago", "[2] B", "    Site B · 5 hours ago", "[3] C", "    Site C · yesterday",
        "[4] D", "    6 days ago", "[5] E", "    Site E", "[6] F", "    Site F · just now"]


@pytest.mark.parametrize("words", ["local", "local news", "Local News", "near me", "my area", "my city", "nearby",
                                   "here", "my town"])
async def test_local_news_is_the_news_of_the_users_town(words: str) -> None:
    feed = NewsFeed(headlines=[Headline("Lake Shore Drive reopens", "https://local.example.com/lsd",
                                        "Chicago Example", "2026-12-20T10:00:00+00:00", "After the storm.")],
                    topic="Chicago Illinois", service="bing-news", edition="US")
    world = _news_world(feed)
    result = await run_live(GetNewsTool, live_kit(world), {"topic": words})
    assert inside(result).split("\n") == ["News from Chicago (Bing News, Sunday, 20 December 2026)",
                                          "[1] Lake Shore Drive reopens", "    Chicago Example · 12 hours ago",
                                          "    After the storm."]
    assert world.asked == [("headlines", "Chicago Illinois", "US", lt.MAX_HEADLINES)]


async def test_local_news_abroad_and_without_a_known_place() -> None:
    world = _news_world(NewsFeed(topic="Paris", service="bing-news", edition="US"))
    nothing = await run_live(GetNewsTool, live_kit(world, here=PLACE_PARIS, region="FR"), {"topic": "local news"})
    assert world.asked == [("headlines", "Paris", "FR", lt.MAX_HEADLINES)]  # (a state's name only in the US)
    assert nothing.text == 'No headlines were found for "Paris". Fewer or different words may find some.'
    lost = await run_live(GetNewsTool, live_kit(_news_world(), here=None), {"topic": "local"})
    assert lost.text.startswith("Oracle does not know where the user is") and not lost.ok and not lost.invalid


async def test_no_headlines() -> None:
    topic = await run_live(GetNewsTool, live_kit(_news_world(NewsFeed(topic="zzz", service="bing-news")), web=True),
                           {"topic": 'zzz "q"'})
    assert topic.text == ('No headlines were found for "zzz q". Fewer or different words may find some. web_search '
                          "may still find it.")
    assert (topic.ok, topic.summary, topic.sources) == (True, "No headlines", [])
    top = await run_live(GetNewsTool, live_kit(_news_world(NewsFeed(service="google-news", edition="US"))), {})
    assert (top.text, top.ok, top.invalid) == ("The news service sent no headlines this time.", False, False)
    # Headlines whose addresses no browser may open are no headlines.
    feed = NewsFeed(headlines=[Headline("Inside the house", "http://192.168.1.1/admin", "Router"),
                               Headline("A file", "file:///etc/hostname", "Disk")], service="google-news")
    hidden = await run_live(GetNewsTool, live_kit(_news_world(feed)), {})
    assert (hidden.text, hidden.ok) == ("The news service sent no headlines this time.", False)


async def test_a_long_topic_is_cut_and_other_names_for_it_are_read() -> None:
    world = _news_world()
    await run_live(GetNewsTool, live_kit(world), {"topic": "word " * 80})
    assert len(world.calls("headlines")[0][0]) <= news_mod.MAX_TOPIC_CHARS
    for name in ("topic", "query", "q", "about", "subject", "search", "keywords", "category", "section"):
        world = _news_world()
        await run_live(GetNewsTool, live_kit(world), {name: "chess"})
        assert world.calls("headlines")[0][0] == "chess", name
    world = _news_world()
    await run_live(GetNewsTool, live_kit(world, here=PLACE_LONDON), {})
    assert world.asked == [("headlines", "", "GB", lt.MAX_HEADLINES)]


# ---------------------------------------------------------------------------
# Once through the real services' code
# ---------------------------------------------------------------------------


async def test_the_question_that_started_this_the_weather_by_a_postal_code() -> None:
    """The chat that showed the gap: a model that only knew "60601" could not tell the weather.
    Here the tool, the place finder, the forecast and the request layer run as in the app; only
    the internet is made up."""
    web = weather_web(days=3)
    web.on(geo.OPEN_METEO_GEOCODE, {"results": [OM_CHICAGO]}, name="60601")
    # (As the real services answered for this code: the map has it in a village 14 km to the
    # west, which is not believed; Zippopotam has it in the Loop.)
    web.on(geo.NOMINATIM_SEARCH, [osm_postcode("60601", 41.8364, -87.8139, village="Riverside",
                                               municipality="Riverside Township", county="Cook County")])
    web.on("https://api.zippopotam.us/us/60601", zippopotam("60601", 41.8858, -87.6181))
    kit = live_kit(Live(fetcher(web)), here=None, region="US")
    result = await run_live(GetWeatherTool, kit, {"place": "60601"})
    lines = inside(result).split("\n")
    assert lines[0] == ("Weather for Chicago, Illinois, United States (from Open-Meteo; Sunday, 20 December 2026, "
                        "4:30 PM there)")
    assert lines[1].startswith("Now: 28°F (-2°C), feels like 17°F (-8°C), overcast.")
    assert any(line.startswith("Today (Sun 20 Dec):") for line in lines)
    assert any(line.startswith("Tomorrow (Mon 21 Dec):") for line in lines)
    assert result.ok and result.sources[0]["site"] == "open-meteo.com" and result.summary == "28°F · Open-Meteo"
    assert after(result)[-1] == "When you use this in your answer, cite it like [1]."
    hosts = set(web.hosts())
    assert hosts == {"geocoding-api.open-meteo.com", "nominatim.openstreetmap.org", "api.zippopotam.us",
                     "api.open-meteo.com", "air-quality-api.open-meteo.com", "api.weather.gov"}
    # What left the PC: the postal code to the three place finders, and the code's own point rounded
    # to about a kilometre to the weather services.
    (town, point, second) = web.requests[:3]
    assert (town["query"]["name"], point["query"]["postalcode"]) == ("60601", "60601")
    assert second["url"] == "https://api.zippopotam.us/us/60601"
    for request in web.to("api.open-meteo.com") + web.to("air-quality-api.open-meteo.com"):
        assert (request["query"]["latitude"], request["query"]["longitude"]) == ("41.89", "-87.62")


async def test_a_conference_through_the_real_table_reader() -> None:
    """As the service sends an NFL conference: division by division, each row with its seed."""
    def row(team: str, seed: str, wins: str, losses: str) -> tuple[str, dict[str, str]]:
        return team, {"playoffSeed": seed, "wins": wins, "losses": losses, "ties": "0", "gamesBehind": "-",
                      "streak": "W1"}

    web = FakeNet().on("https://site.api.espn.com/apis/v2/sports/football/nfl/standings", espn_standings({
        "American Football Conference": [row("East First", "1", "12", "2"), row("East Second", "3", "11", "3"),
                                         row("North First", "2", "8", "6")],
        "National Football Conference": [row("West Second", "2", "9", "5"), row("West First", "1", "10", "4")]}))
    result = await run_live(GetScoresTool, live_kit(Live(fetcher(web))), {"league": "NFL", "show": "standings"})
    assert inside(result).split("\n") == [
        "NFL standings (ESPN)",
        "(In playoff seeding order, which is not always the order of the records.)",
        "American Football Conference:",
        "1. East First: 12-2 (streak W1)", "2. North First: 8-6 (streak W1)", "3. East Second: 11-3 (streak W1)",
        "National Football Conference:",
        "1. West First: 10-4 (streak W1)", "2. West Second: 9-5 (streak W1)"]
    assert web.hosts() == ["site.api.espn.com"] and result.summary == "5 teams · ESPN"


async def test_the_news_through_the_real_feed_reader() -> None:
    web = FakeNet().on(BING_NEWS, bing_feed(
        bing_item("Router mode arrives", "https://news.example.com/2026/router-mode", text="One server, many models.",
                  when="Sun, 20 Dec 2026 19:27:00 GMT"),
        bing_item("An older story", "https://magazine.example.org/older", source="Example Magazine",
                  when="Mon, 02 Nov 2026 08:00:00 GMT")))
    result = await run_live(GetNewsTool, live_kit(Live(fetcher(web)), web=True), {"topic": "llama.cpp router"})
    assert inside(result).split("\n") == [
        'News about "llama.cpp router" (Bing News, Sunday, 20 December 2026)',
        "[1] Router mode arrives", "    Example News · 3 hours ago", "    One server, many models.",
        "[2] An older story", "    Example Magazine · 2 Nov 2026"]
    assert [s["url"] for s in result.sources] == ["https://news.example.com/2026/router-mode",
                                                  "https://magazine.example.org/older"]
    # (Two headlines are few: Google News was asked as well, and here it had nothing to add.)
    assert web.requests[0]["query"]["q"] == "llama.cpp router" and web.hosts() == ["www.bing.com", "news.google.com"]
    assert result.summary == "2 headlines · Bing News"


async def test_a_section_of_the_news_while_google_news_refuses() -> None:
    """Bing News answers a section's words with its own page of that section: every headline
    comes with its publisher and how long ago it was published (the page has no line of text)."""
    web = FakeNet().on(GOOGLE_NEWS, (429, "<html><title>Sorry...</title></html>")).on(BING_NEWS, bing_page(
        bing_card("Markets close higher", "https://news.example.com/2026/markets", age="38m"),
        bing_card("The port reopens after the storm", "https://herald.example.org/port", source="Coast Herald")))
    result = await run_live(GetNewsTool, live_kit(Live(fetcher(web)), web=True), {"topic": "business"})
    assert inside(result).split("\n") == [
        "Business news (Bing News, US edition, Sunday, 20 December 2026)",
        "[1] Markets close higher", "    Example News · 38 minutes ago",
        "[2] The port reopens after the storm", "    Coast Herald · 15 hours ago"]
    assert result.ok and result.summary == "2 headlines · Bing News"
    assert [s["url"] for s in result.sources] == ["https://news.example.com/2026/markets",
                                                  "https://herald.example.org/port"]
    assert web.hosts() == ["news.google.com", "www.bing.com"] and web.requests[1]["query"]["q"] == "business news"


async def test_news_from_two_services_names_them_both() -> None:
    web = FakeNet().on(BING_NEWS, bing_feed(bing_item("Router mode arrives", "https://news.example.com/router",
                                                      when="Sun, 20 Dec 2026 19:27:00 GMT")))
    web.on(GOOGLE_NEWS_SEARCH, google_feed(google_item("A second look at router mode", source="Example Times",
                                                       site="https://times.example.com",
                                                       when="Sun, 20 Dec 2026 20:27:00 GMT")))
    result = await run_live(GetNewsTool, live_kit(Live(fetcher(web)), web=True), {"topic": "llama.cpp router"})
    lines = inside(result).split("\n")
    assert lines[0] == 'News about "llama.cpp router" (Bing News and Google News, Sunday, 20 December 2026)'
    assert [line for line in lines if line.startswith("[")] == ["[1] Router mode arrives",
                                                                "[2] A second look at router mode"]
    assert result.summary == "2 headlines · Bing News and Google News"
