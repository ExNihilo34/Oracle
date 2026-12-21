"""Money: exchange rates, cryptocurrency and market prices.

* ``Money.rate(base, quote)``: what one unit of a currency is worth in another. Two ordinary
  currencies are asked of Frankfurter (the European Central Bank's daily reference rates), then
  of ExchangeRate-API (more currencies, also daily). When either side is a cryptocurrency the
  answer comes from Coinbase (its public rates, then the last trade on its exchange), then from
  CoinGecko.
* ``Money.quote(symbol)``: the price of a share, a fund, an index, a future or a cryptocurrency
  by its ticker symbol ("AAPL", "^GSPC", "BTC-USD") or a well-known name ("Apple", "S&P 500",
  "gold"), from Yahoo Finance's chart service, with the day's change and range. A name Oracle
  doesn't know is looked up with Yahoo's symbol search.
* ``currency_code(words)``: "dollars", "€", "yen" or "bitcoin" as a code.

These are reference prices, good for "roughly what is it now": bank rates are the previous
working day's, share prices can be fifteen minutes behind, and none of it is an offer to trade.
The tool says where each number comes from and how old it is.

Dependency rule: this module imports the standard library and ``oracle.live.net``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote as url_quote

from oracle.live.net import Fetcher, LiveError

__all__ = ["CRYPTO", "Money", "Quote", "Rate", "currency_code", "symbol_for"]

RATE_TTL = 30 * 60.0  # bank reference rates change once a working day
CRYPTO_TTL = 60.0
QUOTE_TTL = 60.0
SEARCH_TTL = 24 * 3600.0

FRANKFURTER = "https://api.frankfurter.dev/v1/latest"
ER_API = "https://open.er-api.com/v6/latest/{base}"
COINBASE_RATES = "https://api.coinbase.com/v2/exchange-rates"
COINBASE_TICKER = "https://api.exchange.coinbase.com/products/{base}-{quote}/ticker"
COINBASE_STATS = "https://api.exchange.coinbase.com/products/{base}-{quote}/stats"
COINGECKO_PRICE = "https://api.coingecko.com/api/v3/simple/price"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
YAHOO_SEARCH = "https://query2.finance.yahoo.com/v1/finance/search"

# Cryptocurrencies by code -> CoinGecko's name for them.
CRYPTO = {
    "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana", "DOGE": "dogecoin", "ADA": "cardano", "XRP": "ripple",
    "LTC": "litecoin", "BNB": "binancecoin", "USDT": "tether", "USDC": "usd-coin", "DOT": "polkadot",
    "AVAX": "avalanche-2", "LINK": "chainlink", "SHIB": "shiba-inu", "TRX": "tron", "BCH": "bitcoin-cash",
    "XLM": "stellar", "XMR": "monero", "UNI": "uniswap", "ATOM": "cosmos", "TON": "the-open-network",
    "SUI": "sui", "NEAR": "near", "APT": "aptos", "PEPE": "pepe", "HBAR": "hedera-hashgraph",
}
# How people name a currency -> its code. (Codes themselves need no entry.)
_NAMES: dict[str, str] = {}
for _code, _words in (
    ("USD", "dollar|dollars|us dollar|us dollars|usd|american dollar|american dollars|buck|bucks|$|us$|u.s. dollar|"
            "u.s. dollars|united states dollar|united states dollars"),
    ("EUR", "euro|euros|€|eur"),
    ("GBP", "pound|pounds|british pound|british pounds|pound sterling|pounds sterling|sterling|£|quid|uk pound|"
            "uk pounds|gbp"),
    ("JPY", "yen|japanese yen|¥|jpy"),
    ("CNY", "yuan|chinese yuan|renminbi|rmb|cny|cn¥"),
    ("INR", "rupee|rupees|indian rupee|indian rupees|₹|inr"),
    ("CAD", "canadian dollar|canadian dollars|cad|c$|ca$|loonie|loonies"),
    ("AUD", "australian dollar|australian dollars|aud|a$|au$|aussie dollar|aussie dollars"),
    ("NZD", "new zealand dollar|new zealand dollars|nzd|nz$|kiwi dollar|kiwi dollars"),
    ("CHF", "swiss franc|swiss francs|franc|francs|chf"),
    ("MXN", "mexican peso|mexican pesos|peso|pesos|mxn|mx$"),
    ("BRL", "real|reais|brazilian real|brazilian reais|brl|r$"),
    ("KRW", "won|korean won|south korean won|₩|krw"),
    ("SEK", "swedish krona|swedish kronor|krona|kronor|sek"),
    ("NOK", "norwegian krone|norwegian kroner|nok"),
    ("DKK", "danish krone|danish kroner|dkk"),
    ("PLN", "zloty|zlotys|polish zloty|złoty|pln"),
    ("CZK", "czech koruna|koruna|korunas|czk"),
    ("HUF", "forint|forints|hungarian forint|huf"),
    ("TRY", "lira|turkish lira|₺|try"),
    ("ILS", "shekel|shekels|israeli shekel|new shekel|₪|ils"),
    ("ZAR", "rand|south african rand|zar"),
    ("SGD", "singapore dollar|singapore dollars|sgd|s$"),
    ("HKD", "hong kong dollar|hong kong dollars|hkd|hk$"),
    ("THB", "baht|thai baht|฿|thb"),
    ("PHP", "philippine peso|philippine pesos|php|₱"),
    ("IDR", "rupiah|indonesian rupiah|idr"),
    ("MYR", "ringgit|malaysian ringgit|myr"),
    ("VND", "dong|vietnamese dong|₫|vnd"),
    ("AED", "dirham|dirhams|uae dirham|emirati dirham|aed"),
    ("SAR", "riyal|saudi riyal|sar"),
    ("EGP", "egyptian pound|egyptian pounds|egp"),
    ("NGN", "naira|nigerian naira|₦|ngn"),
    ("RUB", "ruble|rubles|rouble|roubles|russian ruble|₽|rub"),
    ("UAH", "hryvnia|ukrainian hryvnia|₴|uah"),
    ("ARS", "argentine peso|argentine pesos|ars"),
    ("CLP", "chilean peso|chilean pesos|clp"),
    ("COP", "colombian peso|colombian pesos|cop"),
    ("TWD", "taiwan dollar|taiwan dollars|new taiwan dollar|twd|nt$"),
    ("PKR", "pakistani rupee|pakistani rupees|pkr"),
    ("BTC", "bitcoin|bitcoins|btc|xbt|₿"),
    ("ETH", "ethereum|ether|eth"),
    ("SOL", "solana|sol"),
    ("DOGE", "dogecoin|doge"),
    ("ADA", "cardano|ada"),
    ("XRP", "ripple|xrp"),
    ("LTC", "litecoin|ltc"),
    ("USDT", "tether|usdt"),
    ("USDC", "usd coin|usdc"),
):
    for _word in _words.split("|"):
        _NAMES[_word] = _code

# Well-known names -> ticker symbols (Yahoo Finance's), so the common asks need no symbol search.
_SYMBOLS: dict[str, str] = {}
for _symbol, _words in (
    ("AAPL", "apple"), ("MSFT", "microsoft"), ("GOOGL", "google|alphabet"), ("AMZN", "amazon"),
    ("NVDA", "nvidia"), ("TSLA", "tesla"), ("META", "meta|facebook|meta platforms"), ("NFLX", "netflix"),
    ("AMD", "amd|advanced micro devices"), ("INTC", "intel"), ("BRK-B", "berkshire|berkshire hathaway"),
    ("JPM", "jpmorgan|jp morgan|jpmorgan chase"), ("V", "visa"), ("MA", "mastercard"), ("WMT", "walmart"),
    ("DIS", "disney|walt disney"), ("BA", "boeing"), ("KO", "coca cola|coke|coca-cola"), ("PEP", "pepsi|pepsico"),
    ("NKE", "nike"), ("SBUX", "starbucks"), ("MCD", "mcdonalds|mcdonald's"), ("COST", "costco"),
    ("PLTR", "palantir"), ("UBER", "uber"), ("ABNB", "airbnb"), ("ORCL", "oracle|oracle corporation"),
    ("IBM", "ibm"), ("CRM", "salesforce"), ("ADBE", "adobe"), ("PYPL", "paypal"), ("SPOT", "spotify"),
    ("SHOP", "shopify"), ("GME", "gamestop"), ("F", "ford"), ("GM", "general motors"), ("XOM", "exxon|exxonmobil"),
    ("CVX", "chevron"), ("PFE", "pfizer"), ("MRNA", "moderna"), ("JNJ", "johnson & johnson|johnson and johnson"),
    ("TM", "toyota"), ("SONY", "sony"), ("TSM", "tsmc|taiwan semiconductor"), ("BABA", "alibaba"),
    ("AVGO", "broadcom"), ("QCOM", "qualcomm"), ("CSCO", "cisco"), ("T", "at&t"), ("VZ", "verizon"),
    ("HD", "home depot"), ("TGT", "target"), ("LLY", "eli lilly|lilly"), ("UNH", "unitedhealth"),
    ("BAC", "bank of america"), ("GS", "goldman sachs"), ("COIN", "coinbase"), ("SNAP", "snap|snapchat"),
    ("RDDT", "reddit"), ("ARM", "arm|arm holdings"), ("SPY", "spy"), ("QQQ", "qqq"), ("VOO", "voo"), ("VTI", "vti"),
    ("^GSPC", "s&p 500|s&p|sp500|s and p 500|s&p500|sp 500|the s&p|the s&p 500|standard and poor's 500"),
    ("^DJI", "dow|dow jones|the dow|dow jones industrial average|djia"),
    ("^IXIC", "nasdaq|nasdaq composite|the nasdaq"), ("^NDX", "nasdaq 100|nasdaq-100"),
    ("^RUT", "russell 2000"), ("^VIX", "vix|volatility index"), ("^FTSE", "ftse|ftse 100"), ("^GDAXI", "dax"),
    ("^N225", "nikkei|nikkei 225"), ("^HSI", "hang seng"), ("^STOXX50E", "euro stoxx 50"),
    ("^TNX", "10 year treasury|10-year treasury|10 year yield|ten year yield|10-year yield"),
    ("GC=F", "gold|gold price"), ("SI=F", "silver|silver price"), ("CL=F", "oil|crude|crude oil|wti|oil price"),
    ("BZ=F", "brent|brent crude"), ("NG=F", "natural gas"), ("HG=F", "copper"),
    ("BTC-USD", "bitcoin|btc"), ("ETH-USD", "ethereum|ether|eth"), ("SOL-USD", "solana|sol"),
    ("DOGE-USD", "dogecoin|doge"), ("XRP-USD", "xrp|ripple"), ("ADA-USD", "cardano|ada"),
    ("DX-Y.NYB", "dollar index|dxy"),
):
    for _word in _words.split("|"):
        _SYMBOLS[_word] = _symbol

_SYMBOL = re.compile(r"[\^]?[A-Za-z0-9][A-Za-z0-9.\-=]{0,14}")
# Words after a company's name that are no part of it.
_TAIL = re.compile(r"(?:\s+(?:stock|stocks|share|shares|price|quote|ticker|inc\.?|corp\.?|today|now))+$")
_KINDS = {"EQUITY": "share", "ETF": "fund", "MUTUALFUND": "fund", "INDEX": "index", "CRYPTOCURRENCY": "cryptocurrency",
          "FUTURE": "future", "CURRENCY": "currency"}


def currency_code(text: object) -> str:
    """"USD" for "dollars", "$" or "usd"; a three-letter code as it is; "" for anything else."""
    if not isinstance(text, str):
        return ""
    words = " ".join(text.strip().lower().split())
    if words in _NAMES:
        return _NAMES[words]
    code = words.upper()
    if re.fullmatch(r"[A-Z]{3,5}", code):
        return code
    return ""


def symbol_for(text: object) -> str:
    """The ticker symbol for a well-known name ("apple", "S&P 500", "gold"), or what was given
    when it already looks like a symbol ("AAPL", "brk.b", "^GSPC"); "" when it is a name Oracle
    doesn't know."""
    if not isinstance(text, str):
        return ""
    words = " ".join(text.strip().split())
    low = _TAIL.sub("", words.lower()).strip()  # "apple stock price" and "Apple Inc." are "apple"
    if low in _SYMBOLS:
        return _SYMBOLS[low]
    if words.startswith("$") and _SYMBOL.fullmatch(words[1:]):
        words = words[1:]
    if _SYMBOL.fullmatch(words) and (words.isupper() or len(words) <= 5 or any(ch in words for ch in "^=.-")):
        return words.upper().replace(".", "-") if re.fullmatch(r"[A-Za-z]{1,5}\.[A-Za-z]", words) else words.upper()
    return ""


# ---------------------------------------------------------------------------
# What comes back
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Rate:
    base: str  # "USD"
    quote: str  # "EUR"
    rate: float  # one unit of base in units of quote
    when: str = ""  # the day ("2026-12-18") or moment the rate is of, as the service says it; "" when it doesn't
    service: str = ""  # the id of the service that gave it
    live: bool = False  # True: a market price of this minute; False: a daily reference rate


@dataclass(frozen=True)
class Quote:
    symbol: str
    name: str = ""
    price: float = 0.0
    currency: str = ""
    change: float | None = None  # against the previous close
    change_pct: float | None = None
    previous_close: float | None = None
    day_low: float | None = None
    day_high: float | None = None
    year_low: float | None = None
    year_high: float | None = None
    volume: float | None = None
    exchange: str = ""
    kind: str = ""  # "share" | "fund" | "index" | "cryptocurrency" | "future" | "currency" | ""
    at: int = 0  # seconds since 1970 of the price
    timezone: str = ""  # the exchange's time zone (IANA name)
    service: str = ""


def _num(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    if isinstance(value, (int, float)) and value == value and abs(value) < 1e15:
        return float(value)
    return None


def _text(value: object, limit: int = 80) -> str:
    return " ".join(value.split())[:limit].rstrip() if isinstance(value, str) else ""


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------


class Money:
    """Rates and prices (see the module's text)."""

    def __init__(self, fetcher: Fetcher) -> None:
        self._net = fetcher

    # -- exchange rates ----------------------------------------------------------

    async def rate(self, base: str, quote: str) -> Rate:
        """One ``base`` in ``quote`` (codes, as ``currency_code`` gives them). Raises
        ``LiveError``: "notfound" when a service answered and doesn't know one of the two."""
        base, quote = base.upper(), quote.upper()
        if base == quote:
            return Rate(base, quote, 1.0)
        steps = (self._coinbase_rates, self._coinbase_ticker, self._coingecko) if base in CRYPTO or quote in CRYPTO \
            else (self._frankfurter, self._er_api)
        errors: list[LiveError] = []
        for step in steps:
            try:
                found = await step(base, quote)
            except LiveError as exc:
                errors.append(exc)
                continue
            if found is not None and found.rate > 0:
                return found
            errors.append(LiveError("notfound"))
        unknown = [e for e in errors if e.kind == "notfound"]
        if unknown and len(unknown) == len(errors):
            raise unknown[0]
        for error in errors:
            if error.kind != "notfound":
                raise error
        raise LiveError("failed")

    async def _frankfurter(self, base: str, quote: str) -> Rate | None:
        obj = await self._net.get_json("frankfurter", FRANKFURTER, ttl=RATE_TTL, ok=(200, 404, 422),
                                       params={"base": base, "symbols": quote})
        rates = obj.get("rates") if isinstance(obj, dict) else None
        rate = _num(rates.get(quote)) if isinstance(rates, dict) else None
        if rate is None:
            return None  # (a currency the European Central Bank doesn't list)
        return Rate(base, quote, rate, when=_text(obj.get("date"), 10), service="frankfurter")

    async def _er_api(self, base: str, quote: str) -> Rate | None:
        obj = await self._net.get_json("er-api", ER_API.format(base=url_quote(base, safe="")), ttl=RATE_TTL,
                                       ok=(200, 404))
        if not isinstance(obj, dict) or obj.get("result") != "success":
            return None
        rates = obj.get("rates")
        rate = _num(rates.get(quote)) if isinstance(rates, dict) else None
        if rate is None:
            return None
        when = _text(obj.get("time_last_update_utc"), 40)
        return Rate(base, quote, rate, when=when, service="er-api")

    async def _coinbase_rates(self, base: str, quote: str) -> Rate | None:
        obj = await self._net.get_json("coinbase", COINBASE_RATES, ttl=CRYPTO_TTL, ok=(200, 400, 404),
                                       params={"currency": base})
        data = obj.get("data") if isinstance(obj, dict) else None
        rates = data.get("rates") if isinstance(data, dict) else None
        rate = _num(rates.get(quote)) if isinstance(rates, dict) else None
        return Rate(base, quote, rate, service="coinbase", live=True) if rate is not None else None

    async def _coinbase_ticker(self, base: str, quote: str) -> Rate | None:
        flipped = base not in CRYPTO  # (the exchange lists a coin against money, not the other way round)
        coin, money = (quote, base) if flipped else (base, quote)
        obj = await self._net.get_json(
            "coinbase", COINBASE_TICKER.format(base=url_quote(coin, safe=""), quote=url_quote(money, safe="")),
            ttl=CRYPTO_TTL, ok=(200, 400, 404))
        price = _num(obj.get("price")) if isinstance(obj, dict) else None
        if price is None or price <= 0:
            return None
        return Rate(base, quote, 1.0 / price if flipped else price, when=_text(obj.get("time"), 40),
                    service="coinbase", live=True)

    async def _coingecko(self, base: str, quote: str) -> Rate | None:
        flipped = base not in CRYPTO
        coin, money = (quote, base) if flipped else (base, quote)
        coin_id = CRYPTO.get(coin)
        if coin_id is None:
            return None
        versus = money.lower()
        obj = await self._net.get_json("coingecko", COINGECKO_PRICE, ttl=CRYPTO_TTL,
                                       params={"ids": coin_id, "vs_currencies": versus})
        entry = obj.get(coin_id) if isinstance(obj, dict) else None
        price = _num(entry.get(versus)) if isinstance(entry, dict) else None
        if price is None or price <= 0:
            return None
        return Rate(base, quote, 1.0 / price if flipped else price, service="coingecko", live=True)

    # -- market prices -------------------------------------------------------------

    async def quote(self, text: str) -> Quote:
        """The price of what these words name: a ticker symbol or a name. Raises ``LiveError``:
        "notfound" when nothing has that symbol or name."""
        words = " ".join(str(text or "").split())[:60]
        if not words:
            raise LiveError("notfound")
        symbol = symbol_for(words)
        if symbol:
            try:
                return await self._yahoo(symbol)
            except LiveError as exc:
                if exc.kind != "notfound":
                    crypto = await self._crypto_quote(symbol)
                    if crypto is not None:
                        return crypto
                    raise
        # Not a symbol, or a symbol nothing has ("Shell" is SHEL): look the words up as a name.
        found = await self._search(words)
        if not found or found == symbol:
            raise LiveError("notfound", "yahoo")
        return await self._yahoo(found)

    async def _yahoo(self, symbol: str) -> Quote:
        obj = await self._net.get_json("yahoo", YAHOO_CHART.format(symbol=url_quote(symbol, safe="^=-.")),
                                       ttl=QUOTE_TTL, ok=(200, 404), params={"interval": "1d", "range": "5d"})
        found = read_yahoo_chart(obj)
        if found is None:
            raise LiveError("notfound", "yahoo")
        return found

    async def _search(self, words: str) -> str:
        obj = await self._net.get_json("yahoo-search", YAHOO_SEARCH, ttl=SEARCH_TTL, params={
            "q": words, "quotesCount": 6, "newsCount": 0, "listsCount": 0, "enableFuzzyQuery": "false"})
        quotes = obj.get("quotes") if isinstance(obj, dict) else None
        for entry in quotes if isinstance(quotes, list) else ():
            if isinstance(entry, dict) and entry.get("quoteType") in _KINDS and isinstance(entry.get("symbol"), str) \
                    and re.fullmatch(r"[\^A-Za-z0-9.\-=]{1,20}", entry["symbol"]):
                return entry["symbol"]
        return ""

    async def _crypto_quote(self, symbol: str) -> Quote | None:
        """A coin's price from Coinbase's exchange when Yahoo doesn't answer ("BTC-USD")."""
        coin, _, money = symbol.partition("-")
        if coin not in CRYPTO or not re.fullmatch(r"[A-Z]{3,4}", money or ""):
            return None
        try:
            obj = await self._net.get_json(
                "coinbase", COINBASE_STATS.format(base=coin, quote=money), ttl=CRYPTO_TTL, ok=(200, 400, 404))
        except LiveError:
            return None
        last, opened = (_num(obj.get(key)) if isinstance(obj, dict) else None for key in ("last", "open"))
        if last is None or last <= 0:
            return None
        change = last - opened if opened else None
        return Quote(symbol=symbol, name=CRYPTO[coin].replace("-", " ").title(), price=last, currency=money,
                     change=change, change_pct=change / opened * 100 if change is not None and opened else None,
                     previous_close=opened, day_low=_num(obj.get("low")), day_high=_num(obj.get("high")),
                     volume=_num(obj.get("volume")), exchange="Coinbase", kind="cryptocurrency", service="coinbase")


def read_yahoo_chart(obj: object) -> Quote | None:
    """Yahoo Finance's chart answer (``interval=1d&range=5d``). None when it holds no price (an
    unknown symbol)."""
    chart = obj.get("chart") if isinstance(obj, dict) else None
    results = chart.get("result") if isinstance(chart, dict) else None
    first = results[0] if isinstance(results, list) and results and isinstance(results[0], dict) else None
    meta: Any = first.get("meta") if first is not None else None
    if not isinstance(meta, dict):
        return None
    price = _num(meta.get("regularMarketPrice"))
    symbol = _text(meta.get("symbol"), 20)
    if price is None or not symbol:
        return None
    previous = None
    percent = _num(meta.get("regularMarketChangePercent"))
    if percent is not None and percent > -100:
        previous = price / (1 + percent / 100)
    else:
        closes: list[float] = []
        indicators = first.get("indicators") if isinstance(first.get("indicators"), dict) else {}
        quotes = indicators.get("quote")
        if isinstance(quotes, list) and quotes and isinstance(quotes[0], dict) and isinstance(
                quotes[0].get("close"), list):
            closes = [c for c in (_num(v) for v in quotes[0]["close"]) if c is not None]
        if len(closes) >= 2:
            previous = closes[-2]
        elif _num(meta.get("previousClose")) is not None:
            previous = _num(meta.get("previousClose"))
        percent = (price - previous) / previous * 100 if previous else None
    at = _num(meta.get("regularMarketTime"))
    return Quote(
        symbol=symbol, name=_text(meta.get("longName") or meta.get("shortName"), 80), price=price,
        currency=_text(meta.get("currency"), 8), change=price - previous if previous else None, change_pct=percent,
        previous_close=previous, day_low=_num(meta.get("regularMarketDayLow")),
        day_high=_num(meta.get("regularMarketDayHigh")), year_low=_num(meta.get("fiftyTwoWeekLow")),
        year_high=_num(meta.get("fiftyTwoWeekHigh")), volume=_num(meta.get("regularMarketVolume")),
        exchange=_text(meta.get("fullExchangeName") or meta.get("exchangeName"), 40),
        kind=_KINDS.get(meta.get("instrumentType"), "") if isinstance(meta.get("instrumentType"), str) else "",
        at=int(at) if at is not None and at > 0 else 0, timezone=_text(meta.get("exchangeTimezoneName"), 64),
        service="yahoo")
