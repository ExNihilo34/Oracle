"""Money (``oracle.live.money``): exchange rates, coins and market prices, and the country the
computer is set to (``oracle.live.region``). The internet is ``tests.fakes_live.FakeNet``.
"""

from __future__ import annotations

import pytest

from oracle.live import money, region
from oracle.live.money import Money, Quote, Rate, currency_code, symbol_for
from oracle.live.net import LiveError
from tests.fakes_live import (
    COINBASE_BTC,
    COINBASE_STATS,
    ER_API_USD,
    FRANKFURTER_USD,
    YAHOO_UNKNOWN,
    FakeNet,
    LiveClock,
    fetcher,
    offline,
    yahoo_chart,
    yahoo_search,
)

CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"
ER_API = "https://open.er-api.com/v6/latest/"
TICKER = "https://api.exchange.coinbase.com/products/"


def paths(web: FakeNet) -> list[str]:
    return [r["path"] for r in web.requests]


# ---------------------------------------------------------------------------
# Words to codes and symbols
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("words", "code"), [
    ("dollars", "USD"), ("$", "USD"), ("usd", "USD"), ("USD", "USD"), ("US dollars", "USD"), ("€", "EUR"),
    ("Euros", "EUR"), ("yen", "JPY"), ("pounds sterling", "GBP"), ("£", "GBP"), ("  Canadian   dollars ", "CAD"),
    ("A$", "AUD"), ("pesos", "MXN"), ("rupees", "INR"), ("bitcoin", "BTC"), ("ether", "ETH"), ("xau", "XAU"),
    ("shib", "SHIB"), ("", ""), ("us dollars and cents", ""), ("12", ""), ("money", "MONEY"),
])
def test_how_people_name_a_currency_becomes_its_code(words: str, code: str) -> None:
    assert currency_code(words) == code


def test_only_words_name_a_currency() -> None:
    assert [currency_code(odd) for odd in (None, 5, ["USD"], {"code": "USD"})] == [""] * 4


@pytest.mark.parametrize(("words", "symbol"), [
    ("AAPL", "AAPL"), ("aapl", "AAPL"), ("Apple", "AAPL"), ("apple stock", "AAPL"), ("Apple Inc.", "AAPL"),
    ("Tesla share price", "TSLA"), ("tesla stock price today", "TSLA"), ("S&P 500", "^GSPC"), ("the dow", "^DJI"),
    ("Nasdaq", "^IXIC"), ("gold", "GC=F"), ("oil price", "CL=F"), ("bitcoin", "BTC-USD"), ("brk.b", "BRK-B"),
    ("$TSLA", "TSLA"), ("^GSPC", "^GSPC"), ("BTC-USD", "BTC-USD"), ("EURUSD=X", "EURUSD=X"), ("NOW", "NOW"),
    ("Shell", "SHELL"),  # (a short word may be a symbol: the service says when it is not)
    ("Rivian", ""), ("Rivian Automotive", ""), ("", ""), ("what is the price of milk", ""), ("a b", ""),
])
def test_a_well_known_name_or_a_symbol_is_a_symbol(words: str, symbol: str) -> None:
    assert symbol_for(words) == symbol


def test_only_words_name_a_symbol() -> None:
    assert [symbol_for(odd) for odd in (None, 5, ["AAPL"])] == [""] * 3


# ---------------------------------------------------------------------------
# Exchange rates
# ---------------------------------------------------------------------------


async def test_two_ordinary_currencies_are_asked_of_the_central_banks_rates() -> None:
    web = FakeNet().on(money.FRANKFURTER, FRANKFURTER_USD)
    rate = await Money(fetcher(web)).rate("usd", "Eur")
    assert rate == Rate("USD", "EUR", 0.93423, when="2026-12-18", service="frankfurter", live=False)
    (request,) = web.requests
    assert request["host"] == "api.frankfurter.dev" and request["query"] == {"base": "USD", "symbols": "EUR"}


async def test_the_same_currency_twice_needs_nobody() -> None:
    web = FakeNet()
    assert await Money(fetcher(web)).rate("USD", "usd") == Rate("USD", "USD", 1.0)
    assert web.requests == []


async def test_a_currency_the_central_bank_does_not_list_is_asked_of_the_second_service() -> None:
    web = FakeNet().on(money.FRANKFURTER, (404, {"message": "not found"})).on(ER_API, ER_API_USD)
    rate = await Money(fetcher(web)).rate("USD", "VND")
    assert rate == Rate("USD", "VND", 25410.5, when="Fri, 18 Dec 2026 00:02:31 +0000", service="er-api")
    assert paths(web) == ["/v1/latest", "/v6/latest/USD"]

    down = FakeNet().on(money.FRANKFURTER, (429, "")).on(ER_API, ER_API_USD)
    assert (await Money(fetcher(down)).rate("USD", "EUR")).rate == 0.9342


async def test_a_currency_nobody_knows() -> None:
    web = FakeNet().on(money.FRANKFURTER, (404, {"message": "not found"}))
    web.on(ER_API, (404, {"result": "error", "error-type": "unsupported-code"}))
    with pytest.raises(LiveError) as caught:
        await Money(fetcher(web)).rate("USD", "ZZZ")
    assert caught.value.kind == "notfound"
    # A service that knows the base but not the other side says the same.
    web = FakeNet().on(money.FRANKFURTER, {"amount": 1.0, "base": "USD", "date": "2026-12-18", "rates": {}})
    web.on(ER_API, ER_API_USD)
    with pytest.raises(LiveError) as caught:
        await Money(fetcher(web)).rate("USD", "ZZZ")
    assert caught.value.kind == "notfound"


@pytest.mark.parametrize(("first", "second", "kind", "service"), [
    ((429, ""), (500, ""), "blocked", "frankfurter"),  # the first thing that went wrong is told
    ((404, {"message": "not found"}), (429, ""), "blocked", "er-api"),  # not "unknown": one of them never said
    (offline, offline, "offline", "frankfurter"),
])
async def test_rates_that_cannot_be_had(first: object, second: object, kind: str, service: str) -> None:
    web = FakeNet().on(money.FRANKFURTER, first).on(ER_API, second)
    with pytest.raises(LiveError) as caught:
        await Money(fetcher(web)).rate("USD", "EUR")
    assert (caught.value.kind, caught.value.service) == (kind, service)


async def test_rates_in_an_unexpected_shape_are_no_rate() -> None:
    for answer in ([], {"rates": "many"}, {"rates": {"EUR": "cheap"}}, {"rates": {"EUR": 0}}, {"rates": {"EUR": -1}}):
        web = FakeNet().on(money.FRANKFURTER, answer).on(ER_API, {"result": "success", "rates": None})
        with pytest.raises(LiveError) as caught:
            await Money(fetcher(web)).rate("USD", "EUR")
        assert caught.value.kind == "notfound"


async def test_a_coin_is_priced_by_an_exchange_this_minute() -> None:
    web = FakeNet().on(money.COINBASE_RATES, COINBASE_BTC)
    cash = Money(fetcher(web))
    assert await cash.rate("BTC", "USD") == Rate("BTC", "USD", 95000.5, service="coinbase", live=True)
    assert (await cash.rate("btc", "eth")).rate == 27.4
    assert [r["query"] for r in web.requests] == [{"currency": "BTC"}]  # one answer holds every currency
    assert web.to("frankfurter.dev") == []

    other = FakeNet().on(money.COINBASE_RATES, {"data": {"currency": "USD", "rates": {"BTC": "0.0000105"}}})
    assert (await Money(fetcher(other)).rate("USD", "BTC")).rate == pytest.approx(0.0000105)
    assert other.requests[0]["query"] == {"currency": "USD"}


async def test_a_coin_has_two_more_places_to_be_priced() -> None:
    web = FakeNet().on(money.COINBASE_RATES, (400, {"errors": [{"id": "invalid_request"}]}))
    web.on(TICKER, {"trade_id": 1, "price": "95010.25", "size": "0.01", "time": "2026-12-20T22:30:01.123Z"})
    rate = await Money(fetcher(web)).rate("BTC", "USD")
    assert rate == Rate("BTC", "USD", 95010.25, when="2026-12-20T22:30:01.123Z", service="coinbase", live=True)
    assert paths(web)[-1] == "/products/BTC-USD/ticker"
    flipped = await Money(fetcher(web)).rate("USD", "BTC")  # the exchange lists the coin against the money
    assert flipped.rate == pytest.approx(1 / 95010.25) and paths(web)[-1] == "/products/BTC-USD/ticker"

    web = FakeNet().on("https://api.coinbase.com/", (429, "")).on(money.COINGECKO_PRICE, {"bitcoin": {"eur": 88700.0}})
    rate = await Money(fetcher(web)).rate("BTC", "EUR")
    assert rate == Rate("BTC", "EUR", 88700.0, service="coingecko", live=True)
    assert web.requests[-1]["query"] == {"ids": "bitcoin", "vs_currencies": "eur"}
    assert (await Money(fetcher(web)).rate("EUR", "BTC")).rate == pytest.approx(1 / 88700.0)


async def test_a_coin_nobody_prices() -> None:
    web = FakeNet().on(money.COINBASE_RATES, {"data": {"currency": "BTC", "rates": {}}})
    web.on(TICKER, (404, {"message": "NotFound"})).on(money.COINGECKO_PRICE, {})
    with pytest.raises(LiveError) as caught:
        await Money(fetcher(web)).rate("BTC", "ZZZ")
    assert caught.value.kind == "notfound"
    with pytest.raises(LiveError) as caught:
        await Money(fetcher(FakeNet().on("https://", offline))).rate("BTC", "USD")
    assert caught.value.kind == "offline"


async def test_rates_are_remembered_as_long_as_they_stay_true() -> None:
    web = FakeNet().on(money.FRANKFURTER, FRANKFURTER_USD).on(money.COINBASE_RATES, COINBASE_BTC)
    clock = LiveClock()
    cash = Money(fetcher(web, clock))
    for _ in range(2):
        await cash.rate("USD", "EUR")
        await cash.rate("BTC", "USD")
    assert len(web.requests) == 2
    clock.t += money.CRYPTO_TTL + 1  # a coin's price is a minute old at most; a bank rate lasts the half hour
    await cash.rate("USD", "EUR")
    await cash.rate("BTC", "USD")
    assert paths(web) == ["/v1/latest", "/v2/exchange-rates", "/v2/exchange-rates"]


# ---------------------------------------------------------------------------
# Market prices
# ---------------------------------------------------------------------------


async def test_a_symbol_gets_its_price_with_the_days_change() -> None:
    web = FakeNet().on(CHART + "AAPL", yahoo_chart())
    quote = await Money(fetcher(web)).quote("AAPL")
    assert quote == Quote(symbol="AAPL", name="Apple Inc.", price=254.49, currency="USD",
                          change=pytest.approx(4.70), change_pct=pytest.approx(1.8816, abs=0.0001),
                          previous_close=249.79, day_low=249.8, day_high=255.0, year_low=164.08, year_high=260.1,
                          volume=47495267.0, exchange="NasdaqGS", kind="share", at=1797627601,
                          timezone="America/New_York", service="yahoo")
    (request,) = web.requests
    assert request["query"] == {"interval": "1d", "range": "5d"} and request["path"] == "/v8/finance/chart/AAPL"


@pytest.mark.parametrize(("words", "path"), [
    ("Apple", "/v8/finance/chart/AAPL"), ("apple stock price", "/v8/finance/chart/AAPL"),
    ("the S&P 500", "/v8/finance/chart/^GSPC"), ("gold", "/v8/finance/chart/GC=F"),
    ("brk.b", "/v8/finance/chart/BRK-B"), ("  $aapl ", "/v8/finance/chart/AAPL"),
])
async def test_a_well_known_name_needs_no_search(words: str, path: str) -> None:
    web = FakeNet().on(CHART, yahoo_chart())
    await Money(fetcher(web)).quote(words)
    assert paths(web) == [path]


async def test_a_name_oracle_does_not_know_is_looked_up_first() -> None:
    web = FakeNet().on(CHART + "EXWD.L", yahoo_chart("EXWD.L", longName="Example Widgets plc", currency="GBp"))
    web.on(money.YAHOO_SEARCH, yahoo_search(("EXW240119C00100000", "OPTION"), ("bad symbol!", "EQUITY"),
                                            ("EXWD.L", "EQUITY"), ("EXWD", "EQUITY")))
    quote = await Money(fetcher(web)).quote("Example  Widgets")
    assert (quote.symbol, quote.name, quote.currency) == ("EXWD.L", "Example Widgets plc", "GBp")
    search, chart = web.requests
    assert search["host"] == "query2.finance.yahoo.com"
    assert search["query"] == {"q": "Example Widgets", "quotesCount": "6", "newsCount": "0", "listsCount": "0",
                               "enableFuzzyQuery": "false"}
    assert chart["path"] == "/v8/finance/chart/EXWD.L"


async def test_a_short_word_that_is_no_symbol_is_looked_up_as_a_name() -> None:
    web = FakeNet().on(CHART, YAHOO_UNKNOWN).on(CHART + "SHEL", yahoo_chart("SHEL", longName="Shell plc"))
    web.on(CHART + "SHELL", YAHOO_UNKNOWN).on(money.YAHOO_SEARCH, yahoo_search(("SHEL", "EQUITY")))
    quote = await Money(fetcher(web)).quote("Shell")
    assert quote.symbol == "SHEL" and paths(web) == ["/v8/finance/chart/SHELL", "/v1/finance/search",
                                                     "/v8/finance/chart/SHEL"]


async def test_what_nothing_is_called_is_not_found() -> None:
    web = FakeNet().on(CHART, YAHOO_UNKNOWN).on(money.YAHOO_SEARCH, yahoo_search())
    for words in ("ZZZZ", "Qwertyuiop Holdings"):
        with pytest.raises(LiveError) as caught:
            await Money(fetcher(web)).quote(words)
        assert caught.value.kind == "notfound"
    same = FakeNet().on(CHART, YAHOO_UNKNOWN).on(money.YAHOO_SEARCH, yahoo_search(("ZZZZ", "EQUITY")))
    with pytest.raises(LiveError) as caught:  # the search only knows what was just tried
        await Money(fetcher(same)).quote("zzzz")
    assert caught.value.kind == "notfound" and len(same.requests) == 2
    nothing = FakeNet()
    with pytest.raises(LiveError) as caught:
        await Money(fetcher(nothing)).quote("   ")
    assert caught.value.kind == "notfound" and nothing.requests == []


async def test_a_coin_is_priced_by_its_exchange_when_the_price_service_refuses() -> None:
    web = FakeNet().on(CHART, (429, "")).on("https://api.exchange.coinbase.com/products/BTC-USD/stats",
                                           COINBASE_STATS)
    cash = Money(fetcher(web))
    quote = await cash.quote("bitcoin")
    assert quote == Quote(symbol="BTC-USD", name="Bitcoin", price=95995.42, currency="USD",
                          change=pytest.approx(-1137.54), change_pct=pytest.approx(-1.1711, abs=0.0001),
                          previous_close=97132.96, day_low=95810.35, day_high=97383.04,
                          volume=pytest.approx(6173.81392762), exchange="Coinbase", kind="cryptocurrency",
                          service="coinbase")
    with pytest.raises(LiveError) as caught:  # a share has no second place
        await cash.quote("AAPL")
    assert caught.value.kind == "blocked"
    assert len(web.to("query1.finance.yahoo.com")) == 1  # (it refused: left alone for a while)
    assert (await cash.quote("BTC-USD")).service == "coinbase"


async def test_a_name_search_that_refuses_does_not_stop_prices_by_symbol() -> None:
    web = FakeNet().on(CHART, yahoo_chart()).on(money.YAHOO_SEARCH, (429, ""))
    cash = Money(fetcher(web))
    with pytest.raises(LiveError) as caught:
        await cash.quote("Example Widgets")
    assert (caught.value.kind, caught.value.service) == ("blocked", "yahoo-search")
    assert (await cash.quote("AAPL")).price == 254.49
    web.on(CHART + "SHELL", YAHOO_UNKNOWN)
    with pytest.raises(LiveError) as caught:  # unknown as a symbol, and the name can't be looked up now
        await cash.quote("Shell")
    assert caught.value.kind == "blocked"


def test_the_change_is_worked_out_from_what_the_answer_holds() -> None:
    told = money.read_yahoo_chart(yahoo_chart(price=102.0, regularMarketChangePercent=2.0))
    assert (told.previous_close, told.change, told.change_pct) == (pytest.approx(100.0), pytest.approx(2.0), 2.0)
    gaps = money.read_yahoo_chart(yahoo_chart(price=110.0, closes=(None, 100.0, None, 110.0)))
    assert (gaps.previous_close, gaps.change_pct) == (100.0, pytest.approx(10.0))
    one = money.read_yahoo_chart(yahoo_chart(price=110.0, closes=(110.0,), previousClose=88.0))
    assert (one.previous_close, one.change) == (88.0, pytest.approx(22.0))
    none = money.read_yahoo_chart(yahoo_chart(price=110.0, closes=()))
    assert (none.price, none.previous_close, none.change, none.change_pct) == (110.0, None, None, None)


def test_what_a_price_is_of_is_read_with_care() -> None:
    index = money.read_yahoo_chart(yahoo_chart("^GSPC", 6000.5, instrumentType="INDEX", longName=None,
                                               shortName="S&P 500\n" + "x" * 200, currency="USD",
                                               fullExchangeName=None, exchangeName="SNP", regularMarketTime="now"))
    assert (index.kind, index.exchange, index.at) == ("index", "SNP", 0)
    assert index.name.startswith("S&P 500 x") and len(index.name) == 80
    assert money.read_yahoo_chart(yahoo_chart(instrumentType="WARRANT")).kind == ""
    assert money.read_yahoo_chart(yahoo_chart(instrumentType=7)).kind == ""
    for nothing in (None, [], {}, {"chart": None}, {"chart": {"result": None}}, {"chart": {"result": []}},
                    {"chart": {"result": ["AAPL"]}}, {"chart": {"result": [{"meta": None}]}},
                    yahoo_chart(regularMarketPrice=None), yahoo_chart(symbol=""), YAHOO_UNKNOWN[1]):
        assert money.read_yahoo_chart(nothing) is None


async def test_prices_are_a_minute_fresh() -> None:
    web = FakeNet().on(CHART, yahoo_chart())
    clock = LiveClock()
    cash = Money(fetcher(web, clock))
    await cash.quote("AAPL")
    await cash.quote("Apple")
    assert len(web.requests) == 1
    clock.t += money.QUOTE_TTL + 1
    await cash.quote("AAPL")
    assert len(web.requests) == 2


# ---------------------------------------------------------------------------
# The country the computer is set to
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "country"), [
    ("en_US", "US"), ("en-US", "US"), ("en_US.UTF-8", "US"), ("de_DE@euro", "DE"), ("sr_Latn_RS", "RS"),
    ("zh-Hans-CN", "CN"), ("fr_ca", "CA"), ("C", ""), ("POSIX", ""), ("en", ""), ("", ""), ("C.UTF-8", ""),
    ("en_001", ""),
])
def test_the_country_of_a_locale_name(name: str, country: str) -> None:
    assert region.region_of_locale(name) == country


def test_the_country_of_something_that_is_no_name() -> None:
    assert [region.region_of_locale(odd) for odd in (None, 5, ["en_US"])] == [""] * 3


def test_the_pcs_country_is_asked_once_and_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(region, "_cached", None)
    monkeypatch.setattr(region.sys, "platform", "linux")
    for variable in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("LANG", "en_GB.UTF-8")
    assert region.pc_region() == "GB"
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    assert region.pc_region() == "GB"  # (asked once)

    monkeypatch.setattr(region, "_cached", None)
    monkeypatch.setenv("LC_ALL", "de_AT.UTF-8")  # the stronger variable wins
    assert region.pc_region() == "AT"

    def broken() -> str:
        raise OSError("no such call")

    monkeypatch.setattr(region, "_cached", None)
    monkeypatch.setattr(region.sys, "platform", "win32")
    monkeypatch.setattr(region, "_windows", broken)
    assert region.pc_region() == ""

    monkeypatch.setattr(region, "_cached", None)
    monkeypatch.setattr(region, "_windows", lambda: "US")
    assert region.pc_region() == "US"
    monkeypatch.setattr(region, "_cached", None)
    monkeypatch.setattr(region.sys, "platform", "darwin")
    monkeypatch.setattr(region, "_mac", lambda: "")
    assert region.pc_region() == "AT"  # the system said nothing: the environment is asked
