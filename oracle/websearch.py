"""Web search for the model: the search services, the order they are tried in, and manners.

Order: the owner's own SearXNG (only when an address is set); then the search services made
for programs (``SERVICE_IDS``: Parallel, Exa, Tavily; the setting ``searchServices``); then the
search pages: Startpage, DuckDuckGo's light page, DuckDuckGo's no-JavaScript page, Mojeek. When
none of them answers, the last resort: Bing News' feed and Wikipedia's API together, and the
answer says that it is limited (``SearchOutcome.limited``). None needs a key or an account.

**The services made for programs** (Oracle 3.11) publish an address that any program may ask
without an account, at a rate they set. They search the whole web and send the passages of each
page that fit the question, so one search often answers it. They can also hand over the text of
a page that Oracle can't read itself (``Search.read_elsewhere``). One is asked at a time: the
next one only when the one before it did not answer. No id of the chat, the PC or the owner is
sent along.

Each service has four outcomes: results; really no results (its own "no results" marker);
blocked (it turned Oracle away, or its free searches are used up for now); failed (could not
connect, timed out, an answer nobody could read). Blocked and failed move on to the next service. A service that blocked is left alone for
30 minutes (a service made for programs: 10); a failed connection never starts such a rest, and
when every service failed to connect the answer is "this PC is offline". Oracle never tries again in disguise.

Manners: 2 seconds between two requests to one search page (half a second for the services made
for programs), 30 searches an hour for the whole PC (120 while such a service answers),
the first page of results only, and the same question within 10 minutes is answered from memory.

**User-Agent.** Every service is asked under Oracle's own name (``HONEST_UA``, which contains
``netguard.FETCH_UA_MARK``), the search pages too. Those pages are made for browsers and may
turn a program away: tried from a home connection in December 2026, Startpage answered every
time, and DuckDuckGo's two pages and Mojeek never did. Oracle does not call itself a browser
to get past that. (Until 3.1 it did, and they refused it all the same.) A page that refuses is
left alone for 30 minutes, which is why Startpage goes first; the owner's own SearXNG is the
way to a search that always answers. Nothing else identifies Oracle to the outside, and
nothing but the query (or the address of a page to read) leaves the PC.

Queries and addresses are never written to the log (logs can be read by paired devices).
Search results are outside text: whoever puts them into a prompt defangs and wraps them
(``oracle.tools.web`` does).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, NamedTuple, Protocol
from urllib.parse import parse_qs, quote, urlsplit

import aiohttp
from yarl import URL

from oracle import __version__, feeds, netguard
from oracle.pagetext import decode_html

__all__ = [
    "HONEST_UA", "LIMITED_IDS", "MSG_BLOCKED", "MSG_OFFLINE", "MSG_SEARCH_LIMIT", "MSG_SEARXNG_DOWN",
    "MSG_SEARXNG_LIMITER", "MSG_SEARXNG_NO_JSON", "MSG_UNAVAILABLE", "BingNews", "DuckDuckGo",
    "DuckDuckGoLite", "Hit", "Mojeek", "Provider", "Search", "SearchBlocked", "SearchFailed", "SearchOutcome",
    "SearchUnavailable", "SearXNG", "Startpage", "Wikipedia", "clean_query", "clock_time", "guarded_session",
    "parse_bing_news", "parse_duckduckgo", "parse_mojeek", "parse_searxng", "parse_startpage", "parse_wikipedia",
    "startpage_form", "SERVICE_IDS", "Exa", "ForeignPage", "Parallel", "Tavily", "parse_exa", "parse_exa_page",
]

log = logging.getLogger(__name__)

# The honest name: every search service and every page that is read sees this, and nothing
# else. The gateway refuses a request that carries it (netguard.FETCH_UA_MARK), so a tool
# request can never arrive as the owner.
HONEST_UA = (f"Mozilla/5.0 (compatible; {netguard.FETCH_UA_MARK}{'.'.join(__version__.split('.')[:2])}; "
             "+https://github.com/ExNihilo34/Oracle)")

MAX_QUERY = 200  # characters sent to a search service
MAX_RESULTS = 5  # per search
MAX_TITLE = 100  # characters of Hit.title
MAX_SNIPPET = 300  # characters of a snippet where a list is shown to a person
MAX_EXCERPT = 1500  # characters of Hit.snippet (the services made for programs send whole passages)
PACE_SECONDS = 2.0  # between two requests to one service
REST_SECONDS = 30 * 60.0  # a service that blocked is left alone this long
SERVICE_PACE_SECONDS = 0.5  # the same for a service made for programs ...
SERVICE_REST_SECONDS = 10 * 60.0  # ... which says no when its free searches are used up for now
HOURLY_SEARCHES = 30  # for the whole PC
HOURLY_SERVICE_SEARCHES = 120  # ... while a service made for programs can be asked
CACHE_SECONDS = 10 * 60.0
LIMITED_CACHE_SECONDS = 2 * 60.0  # an answer from the last resort is remembered only briefly
CACHE_ENTRIES = 50
PROVIDER_TIMEOUT = 10.0  # seconds for one request to a service
PAGE_TIMEOUT = 20.0  # seconds for a page that a service made for programs reads ...
ELSEWHERE_SECONDS = 30.0  # ... and for all of them together
SERVICE_BYTES = 3_000_000  # of one answer of such a service
FORM_TIMEOUT = 6.0  # seconds for the page that holds a service's search form (Startpage)
TEST_QUERY = "weather"  # "Test search" and the probe: one fixed, harmless word
# The last resort, asked together when no search page answered: headlines and an encyclopedia
# are not a web search, and an answer made of them says so (SearchOutcome.limited).
LIMITED_IDS = ("bing-news", "wikipedia")
SERVICE_IDS = ("parallel", "exa", "tavily")  # the services made for programs, in the order they are asked

MSG_OFFLINE = "This PC doesn't seem to be connected to the internet."
MSG_UNAVAILABLE = "Web search isn't available right now. Try again in a while."
MSG_BLOCKED = ("Web search isn't available right now: the search services are refusing automated searches from "
               "this PC for a while.")
MSG_SEARCH_LIMIT = "That's a lot of searches. Web search is taking a short break until {time}."
MSG_SEARXNG_NO_JSON = ('Your SearXNG doesn\'t allow JSON. Add "json" under "search: formats:" in its settings.yml '
                       "and restart it.")
MSG_SEARXNG_LIMITER = ('Your SearXNG\'s limiter is blocking Oracle. Set "server: limiter: false" for a private '
                       "instance.")
MSG_SEARXNG_DOWN = "Your SearXNG: nothing answers at that address. Is it running?"
MSG_SEARXNG_ODD = "Your SearXNG: that address doesn't answer like SearXNG. Check it in Settings → Tools."


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Hit:
    """One search result, as the service gave it (outside text: not yet safe for a prompt)."""

    title: str
    url: str
    snippet: str
    date: str = ""  # the day the page says it is from ("2026-12-05"), when the service knows it


class SearchBlocked(Exception):
    """The service refuses for now (a block page, a refusing status, a redirect elsewhere)."""


class SearchFailed(Exception):
    """Anything else: no connection, too slow, an answer nobody could read.

    ``connect``: no connection could be made at all (when that is true of every service, the
    PC is offline). ``sentence``: a plain sentence for the owner when there is something he can
    do about it (his SearXNG's settings)."""

    def __init__(self, message: str = "", *, connect: bool = False, sentence: str = "") -> None:
        super().__init__(message or sentence or "search failed")
        self.connect = connect
        self.sentence = sentence


class SearchUnavailable(Exception):
    """No service gave an answer. ``message`` is the sentence for the user and the model."""

    def __init__(self, message: str, *, offline: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.offline = offline


SEARXNG_ID = "searxng"  # the user's own search server


class SearchOutcome(NamedTuple):
    hits: list[Hit]  # at most ``count``, addresses checked; empty: the service really found nothing
    provider_id: str  # of the service that answered ("bing-news+wikipedia" when the last resort's two both did)
    provider_name: str
    wikipedia_only: bool  # only Wikipedia answered: say so
    # No search page answered: these are news headlines and Wikipedia articles (or one of the
    # two), not what a web search would find. Whoever shows them says so.
    limited: bool = False


class ForeignPage(NamedTuple):
    """The text of a page as a service made for programs read it (outside text)."""

    title: str
    text: str
    provider_name: str


class Provider(Protocol):
    id: str
    name: str

    async def search(self, query: str, *, count: int, lang: str) -> list[Hit]:
        """Results (an empty list when the service really found nothing). Raises
        ``SearchBlocked`` or ``SearchFailed``."""
        ...


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

_INVISIBLE = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e007f]")


def clean_query(text: object) -> str:
    """What is sent to a search service: one line of at most 200 characters.

    Leading words that start with ``!`` or ``\\`` are taken out: DuckDuckGo would answer those
    with a redirect to another site, which would then receive the query. A ``!`` in front of a
    later word is dropped for the same reason (the word stays)."""
    if isinstance(text, (list, tuple)):
        text = text[0] if text else ""
    if not isinstance(text, str):
        text = "" if text is None or isinstance(text, (dict, bool)) else str(text)
    words = _INVISIBLE.sub(" ", text).split()
    while words and words[0][0] in "!\\":
        words.pop(0)
    words = [w.lstrip("!") for w in words]
    return " ".join(w for w in words if w)[:MAX_QUERY].rstrip()


def _squash(text: object, limit: int) -> str:
    """Outside text on one line, without invisible characters, at most ``limit`` characters."""
    if not isinstance(text, str):
        return ""
    out = " ".join(_INVISIBLE.sub(" ", text).split())
    if len(out) > limit:
        out = out[:max(0, limit - 3)].rstrip() + "..."
    return out


def clock_time(when: datetime) -> str:
    """A time of day as the sentences say it: ``14:30``."""
    return when.strftime("%H:%M")


def guarded_session() -> aiohttp.ClientSession:
    """The session for everything on the public internet, with the honest User-Agent."""
    return netguard.make_session(user_agent=HONEST_UA)


def _plain_session() -> aiohttp.ClientSession:
    return netguard.make_plain_session(user_agent=HONEST_UA)


def _failure(exc: BaseException) -> Exception:
    """What a failed request means for the chain."""
    if isinstance(exc, netguard.PrivateAddress):
        # The service's name leads to a private address: a sign-in page of a hotel network, a
        # DNS filter. As good as not connected.
        return SearchFailed("no route to the service", connect=True)
    if isinstance(exc, netguard.BlockedAddress):
        return SearchBlocked("redirected away")  # to another site, or in circles
    if isinstance(exc, (aiohttp.ClientConnectorError, aiohttp.ConnectionTimeoutError)):
        return SearchFailed("could not connect", connect=True)
    if isinstance(exc, asyncio.TimeoutError):
        return SearchFailed("timed out")
    return SearchFailed(type(exc).__name__)


# ---------------------------------------------------------------------------
# Parsers (pure functions over what a service sent)
# ---------------------------------------------------------------------------


class _Capture(HTMLParser):
    """An HTML parser that can collect the text of one element at a time."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._tag = ""
        self._depth = 0
        self._parts: list[str] = []
        self._done: Callable[[str], None] | None = None
        self.words: list[str] = []  # a little of the page's plain text, for marker sentences
        self._seen = 0

    def capture(self, tag: str, done: Callable[[str], None]) -> None:
        """Collect the text from here to the end of this ``tag``, then call ``done`` with it."""
        if self._done is None:
            self._tag, self._depth, self._parts, self._done = tag, 1, [], done

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        """A start tag (for subclasses)."""

    def end(self, tag: str) -> None:
        """An end tag (for subclasses)."""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._done is not None and tag == self._tag:
            self._depth += 1
        self.start(tag, {k: v or "" for k, v in attrs})

    def handle_endtag(self, tag: str) -> None:
        if self._done is not None and tag == self._tag:
            self._depth -= 1
            if self._depth <= 0:
                done, self._done = self._done, None
                done(" ".join("".join(self._parts).split()))
        self.end(tag)

    def handle_data(self, data: str) -> None:
        if self.cdata_elem in ("script", "style"):
            return
        if self._done is not None:
            self._parts.append(data)
        if self._seen < 20000:
            self._seen += len(data)
            self.words.append(data)

    def text(self) -> str:
        return " ".join("".join(self.words).split())


def _parse(parser: _Capture, html: str) -> None:
    try:
        parser.feed(html[:1_000_000])
        parser.close()
    except Exception:  # noqa: BLE001 - a page must never break the search
        pass


_DDG_BLOCK_MARKS = ("anomaly-modal", "challenge-form", "bots use duckduckgo too")
_DDG_NONE_MARKS = ("no-results", "result--no-result")
_DDG_NONE_TEXT = re.compile(r"\bno\s+results(?:\s+found)?\b", re.IGNORECASE)


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _is_ddg(host: str) -> bool:
    return host == "duckduckgo.com" or host.endswith(".duckduckgo.com")


def _ddg_target(href: str) -> str:
    """The address a DuckDuckGo result link leads to: the ``uddg`` parameter of its redirect
    link (``//duckduckgo.com/l/?uddg=...``), or the link itself when it is a plain one. "" for
    an advertisement (``duckduckgo.com/y.js``), a link of DuckDuckGo's own and anything else."""
    href = href.strip()
    if href.startswith("//"):
        href = "https:" + href
    try:
        parts = urlsplit(href)
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if not parts.scheme and not host and parts.path.startswith("/l/"):
        host = "duckduckgo.com"  # a redirect link without the host
    if _is_ddg(host):
        href = parse_qs(parts.query).get("uddg", [""])[0].strip()
        if href.startswith("//"):
            href = "https:" + href
        host = _host(href)
    return href if href.startswith(("http://", "https://")) and host and not _is_ddg(host) else ""


class _DuckDuckGoPage(_Capture):
    def __init__(self) -> None:
        super().__init__()
        self.hits: list[list[str]] = []  # [title, address, snippet] found by the known classes
        self.links: list[tuple[str, str]] = []  # (address, text) of every other result link: the fallback
        self.blocked = False
        self.none = False
        self._open: list[str] | None = None  # the result whose snippet may follow

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        names = attrs.get("class", "").split()
        marks = (attrs.get("class", "") + " " + attrs.get("id", "")).lower()
        if any(mark in marks for mark in _DDG_BLOCK_MARKS):
            self.blocked = True
        if any(mark in marks for mark in _DDG_NONE_MARKS):
            self.none = True
        if "result__snippet" in names or "result-snippet" in names:
            if self._open is not None and not self._open[2]:
                hit = self._open
                self.capture(tag, lambda text: hit.__setitem__(2, text))
            return
        if tag != "a":
            return
        title = "result__a" in names or "result-link" in names
        address = _ddg_target(attrs.get("href", ""))
        if not address:
            if title:
                self._open = None  # an advertisement: the text after it belongs to no result
            return
        if title:
            entry = self._open = ["", address, ""]
            self.hits.append(entry)
            self.capture("a", lambda text: entry.__setitem__(0, text))
        else:
            self.capture("a", lambda text: self.links.append((address, text)))


def _looks_like_address(text: str, address: str) -> bool:
    """True for the link text that only repeats the address (``example.org/blog/post``)."""
    shown = text.replace(" ", "").lower()
    return not shown or shown.startswith(("http:", "https:", "www.", _host(address).removeprefix("www.")))


def parse_duckduckgo(html: str) -> list[Hit] | None:
    """The results of DuckDuckGo's no-JavaScript page or of its light page. ``None``: a block
    page, or a page that can't be read; ``[]``: the page says it found nothing.

    The known classes are tried first (``result__a`` for the title link and ``result__snippet``
    on the no-JavaScript page, ``result-link`` and ``result-snippet`` on the light one).
    When they yield nothing, the fallback needs no class names: every link that carries its
    target in a ``uddg`` parameter, without duplicates, advertisements and DuckDuckGo's own
    links. The first text of such a link that is not just the address is the title, the next
    one the snippet (which may be lost)."""
    page = _DuckDuckGoPage()
    _parse(page, html)
    if page.blocked or _DDG_BLOCK_MARKS[2] in page.text().lower():
        return None
    hits = [Hit(title, address, snippet) for title, address, snippet in page.hits]
    if not hits:
        found: dict[str, list[str]] = {}
        for address, text in page.links:
            words = found.setdefault(address, [])
            if not _looks_like_address(text, address) and text not in words:
                words.append(text)
        hits = [Hit(words[0] if words else "", address, words[1] if len(words) > 1 else "")
                for address, words in found.items()]
    if hits:
        return hits[:30]
    if page.none or _DDG_NONE_TEXT.search(page.text()):
        return []
    return None


def duckduckgo_blocked(html: str) -> bool:
    """True when the page is DuckDuckGo's "are you a robot" page."""
    low = html[:1_000_000].lower()
    return any(mark in low for mark in _DDG_BLOCK_MARKS)


_MOJEEK_NONE = re.compile(r"no pages found|no results found|did not match any|didn't match any", re.IGNORECASE)
_MOJEEK_BLOCK = re.compile(r"automated quer|unusual traffic|are you a robot|captcha", re.IGNORECASE)


class _MojeekPage(_Capture):
    def __init__(self) -> None:
        super().__init__()
        self.hits: list[list[str]] = []
        self.lists: list[bool] = []  # open <ul>s: is it a results list?
        self.h2 = 0

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        names = attrs.get("class", "").split()
        if tag == "ul":
            self.lists.append(any("results" in name for name in names))
        elif tag == "h2":
            self.h2 += 1
        elif not any(self.lists):
            return
        elif tag == "a" and self.h2 and attrs.get("href", "").startswith(("http://", "https://")):
            entry = ["", attrs["href"].strip(), ""]
            self.hits.append(entry)
            self.capture("a", lambda text: entry.__setitem__(0, text))
        elif tag == "p" and "s" in names and self.hits and not self.hits[-1][2]:
            hit = self.hits[-1]
            self.capture("p", lambda text: hit.__setitem__(2, text))

    def end(self, tag: str) -> None:
        if tag == "ul" and self.lists:
            self.lists.pop()
        elif tag == "h2" and self.h2:
            self.h2 -= 1


def parse_mojeek(html: str) -> list[Hit] | None:
    """The results of Mojeek's page (``ul.results… > li``: the link in the ``h2``, the snippet in
    ``p.s``). ``None``: a block page, or a page that can't be read; ``[]``: it found nothing."""
    page = _MojeekPage()
    _parse(page, html)
    hits = [Hit(title, url, snippet) for title, url, snippet in page.hits]
    if hits:
        return hits[:30]
    text = page.text()
    if _MOJEEK_BLOCK.search(text):
        return None
    return [] if _MOJEEK_NONE.search(text) else None


_STARTPAGE_NONE = re.compile(
    r"no results|no web results|didn.t find any|did not find any|didn.t match any|did not match any|"
    r"nothing (?:was )?found", re.IGNORECASE)


def _is_startpage(host: str) -> bool:
    return host == "startpage.com" or host.endswith(".startpage.com")


class _StartpagePage(_Capture):
    """Startpage's home page or its page of results: the hidden fields of the search form, and
    the results (``a.result-title`` with the title, then ``p.description``)."""

    def __init__(self) -> None:
        super().__init__()
        self.hits: list[list[str]] = []
        self.fields: dict[str, str] = {}  # the hidden fields of the first search form
        self.form = False  # the page has a search form
        self._in_form = False
        self._open: list[str] | None = None  # the result whose snippet may follow

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        names = attrs.get("class", "").split()
        if tag == "form":
            action = attrs.get("action", "").split("?", 1)[0].rstrip("/")
            if not self.form and action.endswith("/sp/search"):
                self.form = self._in_form = True
        elif tag == "input":
            name = attrs.get("name", "")
            if self._in_form and name and attrs.get("type", "").lower() == "hidden":
                self.fields.setdefault(name, attrs.get("value", ""))
        elif tag == "a" and "result-title" in names:
            # A link of Startpage's own in this place is not a result (the page holds one that no
            # visitor sees).
            address = attrs.get("href", "").strip()
            self._open = None
            if address.startswith(("http://", "https://")) and not _is_startpage(_host(address)):
                entry = self._open = ["", address, ""]
                self.hits.append(entry)
                self.capture("a", lambda text: entry.__setitem__(0, text))
        elif tag == "p" and "description" in names and self._open is not None and not self._open[2]:
            hit = self._open
            self.capture("p", lambda text: hit.__setitem__(2, text))

    def end(self, tag: str) -> None:
        if tag == "form":
            self._in_form = False


def _startpage(html: str) -> _StartpagePage:
    page = _StartpagePage()
    _parse(page, html)
    return page


def startpage_form(html: str) -> dict[str, str] | None:
    """The hidden fields of the search form on a Startpage page (its home page carries the token
    ``sc`` there, which a search must send along). ``None``: the page has no search form."""
    page = _startpage(html)
    return dict(page.fields) if page.form else None


def parse_startpage(html: str) -> list[Hit] | None:
    """The results of Startpage's page. ``None``: a page without results that doesn't say it
    found nothing (a block page, or a page that can't be read); ``[]``: it found nothing."""
    return _startpage_hits(_startpage(html))


def _startpage_hits(page: _StartpagePage) -> list[Hit] | None:
    hits = [Hit(title, url, snippet) for title, url, snippet in page.hits]
    if hits:
        return hits[:30]
    return [] if page.form and _STARTPAGE_NONE.search(page.text()) else None


def parse_bing_news(body: bytes) -> list[Hit]:
    """The articles in Bing News' feed, each with its own address (the feed links through Bing)
    and, in front of its line of text, who published it and on which day. For words that name
    one of its sections Bing News sends that section's page instead of the feed, and for "top
    stories" its home page; their articles are read the same way (they come without a day, and
    only some of the home page's with a line of text). Raises ``ValueError`` when the body is
    none of them."""
    try:
        items = feeds.read_rss(body)
    except ValueError:
        items = feeds.read_bing_page(body)
    hits = []
    for item in items[:50]:
        address = feeds.bing_target(item.link)
        if not address:
            continue
        try:
            day = parsedate_to_datetime(item.published.strip()).date().isoformat()
        except (TypeError, ValueError, IndexError, OverflowError):
            day = ""
        lead = ", ".join(part for part in (" ".join(item.source.split())[:60], day) if part)
        text = unescape(_TAGS.sub("", item.description))
        hits.append(Hit(item.title, address, f"{lead}: {text}" if lead and text.strip() else lead or text))
    return hits


def parse_searxng(obj: object) -> list[Hit]:
    """The results in a SearXNG JSON answer (``{"results": [{"url", "title", "content"}]}``)."""
    if not isinstance(obj, dict) or not isinstance(obj.get("results"), list):
        raise ValueError("not a SearXNG answer")
    hits = []
    for entry in obj["results"][:50]:
        if isinstance(entry, dict) and isinstance(entry.get("url"), str) and entry["url"]:
            title, content = entry.get("title"), entry.get("content")
            hits.append(Hit(title if isinstance(title, str) else "", entry["url"],
                            content if isinstance(content, str) else ""))
    return hits


_TAGS = re.compile(r"<[^>]{0,200}>")
_WIKI_LANG = re.compile(r"[a-z]{2,3}(?:-[a-z0-9]{1,12})?")


def wikipedia_lang(lang: object) -> str:
    """A language that is safe as the first label of a Wikipedia host name; ``en`` otherwise."""
    lang = lang.strip().lower().replace("_", "-") if isinstance(lang, str) else ""
    return lang if _WIKI_LANG.fullmatch(lang) else "en"


def parse_wikipedia(obj: object, lang: str) -> list[Hit]:
    """The results in a MediaWiki search answer (``{"query": {"search": [{"title", "snippet"}]}}``),
    with each page's address built from its title."""
    if not isinstance(obj, dict) or "error" in obj:
        raise ValueError("not a search answer")
    found = obj.get("query", {}).get("search") if isinstance(obj.get("query"), dict) else None
    if not isinstance(found, list):
        raise ValueError("not a search answer")
    host = f"{wikipedia_lang(lang)}.wikipedia.org"
    hits = []
    for entry in found[:50]:
        if isinstance(entry, dict) and isinstance(entry.get("title"), str) and entry["title"].strip():
            title = entry["title"].strip()
            snippet = entry.get("snippet") if isinstance(entry.get("snippet"), str) else ""
            address = f"https://{host}/wiki/" + quote(title.replace(" ", "_"), safe="/:@!$*,;()'~")
            hits.append(Hit(title, address, unescape(_TAGS.sub("", snippet))))
    return hits


# ---------------------------------------------------------------------------
# The services
# ---------------------------------------------------------------------------


class _Service:
    """What the services share: one request, one reading of the answer."""

    id = ""
    name = ""
    label = ""  # how Settings names it ("Your SearXNG"); the name when empty
    suffix = ".html"  # of a page the probe saves

    def __init__(self, session: Callable[[], aiohttp.ClientSession]) -> None:
        self._session = session

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        raise NotImplementedError

    def read(self, got: netguard.Fetched, lang: str) -> list[Hit]:
        """The hits in an answer. Raises ``SearchBlocked`` or ``SearchFailed``."""
        raise NotImplementedError

    async def search(self, query: str, *, count: int, lang: str) -> list[Hit]:
        try:
            got = await self.request(query, lang=lang)
        except asyncio.CancelledError:
            raise
        except (SearchBlocked, SearchFailed):
            raise
        except (OSError, asyncio.TimeoutError, aiohttp.ClientError, ValueError) as exc:
            raise _failure(exc) from None
        return self.read(got, lang)


class DuckDuckGo(_Service):
    id = "duckduckgo"
    name = "DuckDuckGo"

    def __init__(self, session: Callable[[], aiohttp.ClientSession],
                 url: str = "https://html.duckduckgo.com/html/") -> None:
        super().__init__(session)
        self.url = url

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        # The first page only: asking for a second one without its token gets an immediate block.
        # No Referer: Oracle did not come from a page of theirs, and does not say that it did.
        return await netguard.fetch(
            self._session(), self.url, method="POST", data={"q": query, "b": "", "kl": "wt-wt"},
            headers={"User-Agent": HONEST_UA},
            same_host_only=True, timeout=PROVIDER_TIMEOUT, max_bytes=1_000_000)

    def read(self, got: netguard.Fetched, lang: str) -> list[Hit]:
        if got.status >= 500:
            raise SearchFailed(f"status {got.status}")
        if got.status != 200:
            raise SearchBlocked(f"status {got.status}")
        html = decode_html(got.body, got.charset)
        hits = parse_duckduckgo(html)
        if hits is None:
            if duckduckgo_blocked(html):
                raise SearchBlocked("block page")
            raise SearchFailed("the page could not be read")
        return hits


class DuckDuckGoLite(DuckDuckGo):
    """DuckDuckGo's light page (made for old and small browsers). The same results as the
    no-JavaScript page, served by another address: one may answer while the other refuses."""

    id = "duckduckgo-lite"
    name = "DuckDuckGo Lite"

    def __init__(self, session: Callable[[], aiohttp.ClientSession],
                 url: str = "https://lite.duckduckgo.com/lite/") -> None:
        super().__init__(session, url)

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        return await netguard.fetch(
            self._session(), self.url, method="POST", data={"q": query, "kl": "wt-wt"},
            headers={"User-Agent": HONEST_UA},
            same_host_only=True, timeout=PROVIDER_TIMEOUT, max_bytes=1_000_000)


class Startpage(_Service):
    """Startpage's search page. A search there is a form sent from its home page: the form
    carries a token (``sc``) that the home page hands out, so each search is two requests, the
    home page and then the form. No cookie is kept between them."""

    id = "startpage"
    name = "Startpage"

    def __init__(self, session: Callable[[], aiohttp.ClientSession],
                 url: str = "https://www.startpage.com/") -> None:
        super().__init__(session)
        self.url = url  # the home page; the form goes to /sp/search on the same site

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        home = await netguard.fetch(self._session(), self.url, headers={"User-Agent": HONEST_UA},
                                    same_host_only=True, timeout=FORM_TIMEOUT, max_bytes=1_000_000)
        if home.status in (401, 403, 418, 429):
            raise SearchBlocked(f"status {home.status}")
        if home.status != 200:
            raise SearchFailed(f"status {home.status}")
        fields = startpage_form(decode_html(home.body, home.charset))
        if fields is None:  # not the home page: a page that asks to prove one is no robot
            raise SearchBlocked("no search form")
        origin = str(URL(self.url).origin())
        # The form really is sent from the home page that was just read, so saying so is true.
        return await netguard.fetch(
            self._session(), origin + "/sp/search", method="POST", data={**fields, "query": query},
            headers={"User-Agent": HONEST_UA, "Referer": origin + "/", "Origin": origin},
            same_host_only=True, timeout=PROVIDER_TIMEOUT, max_bytes=1_000_000)

    def read(self, got: netguard.Fetched, lang: str) -> list[Hit]:
        if got.status in (401, 403, 418, 429):
            raise SearchBlocked(f"status {got.status}")
        if got.status != 200:
            raise SearchFailed(f"status {got.status}")
        page = _startpage(decode_html(got.body, got.charset))
        hits = _startpage_hits(page)
        if hits is None:
            if not page.form or "/captcha" in urlsplit(got.final_url).path.lower():
                raise SearchBlocked("block page")  # every page of results has the search form on it
            raise SearchFailed("the page could not be read")
        return hits


class Mojeek(_Service):
    id = "mojeek"
    name = "Mojeek"

    def __init__(self, session: Callable[[], aiohttp.ClientSession],
                 url: str = "https://www.mojeek.com/search") -> None:
        super().__init__(session)
        self.url = url

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        return await netguard.fetch(
            self._session(), str(URL(self.url).with_query({"q": query})),
            headers={"User-Agent": HONEST_UA},
            same_host_only=True, timeout=PROVIDER_TIMEOUT, max_bytes=1_000_000)

    def read(self, got: netguard.Fetched, lang: str) -> list[Hit]:
        if got.status in (401, 403, 418, 429):
            raise SearchBlocked(f"status {got.status}")
        if got.status != 200:
            raise SearchFailed(f"status {got.status}")
        html = decode_html(got.body, got.charset)
        hits = parse_mojeek(html)
        if hits is None:
            if _MOJEEK_BLOCK.search(html[:200_000]):
                raise SearchBlocked("block page")
            raise SearchFailed("the page could not be read")
        return hits


class Wikipedia(_Service):
    id = "wikipedia"
    name = "Wikipedia"
    suffix = ".json"

    def __init__(self, session: Callable[[], aiohttp.ClientSession],
                 url: str = "https://{lang}.wikipedia.org/w/api.php") -> None:
        super().__init__(session)
        self.url = url

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        address = URL(self.url.format(lang=wikipedia_lang(lang))).with_query({
            "action": "query", "list": "search", "srsearch": query, "srlimit": str(MAX_RESULTS),
            "srprop": "snippet", "format": "json", "formatversion": "2"})
        return await netguard.fetch(
            self._session(), str(address), headers={"User-Agent": HONEST_UA, "Accept": "application/json"},
            same_host_only=True, timeout=PROVIDER_TIMEOUT, max_bytes=1_000_000)

    def read(self, got: netguard.Fetched, lang: str) -> list[Hit]:
        if got.status in (403, 429):
            raise SearchBlocked(f"status {got.status}")
        if got.status != 200:
            raise SearchFailed(f"status {got.status}")
        try:
            return parse_wikipedia(json.loads(got.body.decode("utf-8", "replace")), lang)
        except ValueError:
            raise SearchFailed("the answer could not be read") from None


class BingNews(_Service):
    """Bing News' feed for news readers: the newest articles that mention the words. Headlines
    are not a web search, so this is part of the last resort only (``LIMITED_IDS``)."""

    id = "bing-news"
    name = "Bing News"
    suffix = ".xml"

    def __init__(self, session: Callable[[], aiohttp.ClientSession],
                 url: str = "https://www.bing.com/news/search") -> None:
        super().__init__(session)
        self.url = url

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        return await netguard.fetch(
            self._session(), str(URL(self.url).with_query({"q": query, "format": "rss"})),
            headers={"User-Agent": HONEST_UA,
                     "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"},
            same_host_only=True, timeout=PROVIDER_TIMEOUT, max_bytes=feeds.MAX_FEED_BYTES)

    def read(self, got: netguard.Fetched, lang: str) -> list[Hit]:
        if got.status in (401, 403, 418, 429):
            raise SearchBlocked(f"status {got.status}")
        if got.status != 200 or got.cut:
            raise SearchFailed(f"status {got.status}")
        try:
            return parse_bing_news(got.body)
        except ValueError:
            raise SearchFailed("the answer could not be read") from None


class SearXNG(_Service):
    """The owner's own SearXNG. The one request that may go to this PC or the home network,
    which is why its address is a setting only the PC itself may change. It gets a plain
    session of its own, follows no redirect, reads JSON only and at most 1 MB; its results are
    outside text like all others."""

    id = SEARXNG_ID
    name = "SearXNG"
    label = "Your SearXNG"
    suffix = ".json"

    def __init__(self, session: Callable[[], aiohttp.ClientSession], address: Callable[[], str]) -> None:
        super().__init__(session)
        self._address = address

    def endpoint(self) -> URL:
        base = URL(self._address().strip())
        path = base.path.rstrip("/")
        return base.with_path(path if path.endswith("/search") else path + "/search")

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        try:
            address = self.endpoint()
            return await netguard.fetch_plain(
                self._session(), address, max_bytes=1_000_000, timeout=PROVIDER_TIMEOUT,
                params={"q": query, "format": "json", "pageno": "1", "safesearch": "0"},
                headers={"User-Agent": HONEST_UA, "Accept": "application/json"})
        except asyncio.CancelledError:
            raise
        except (OSError, asyncio.TimeoutError, aiohttp.ClientError, ValueError):
            raise SearchFailed("could not connect", sentence=MSG_SEARXNG_DOWN) from None

    def read(self, got: netguard.Fetched, lang: str) -> list[Hit]:
        if got.status == 403:
            raise SearchFailed("JSON is not allowed", sentence=MSG_SEARXNG_NO_JSON)
        if got.status == 429:
            raise SearchFailed("the limiter said no", sentence=MSG_SEARXNG_LIMITER)
        if got.status != 200 or got.content_type != "application/json" or got.cut:
            raise SearchFailed(f"status {got.status}", sentence=MSG_SEARXNG_ODD)
        try:
            return parse_searxng(json.loads(got.body.decode("utf-8", "replace")))
        except ValueError:
            raise SearchFailed("the answer could not be read", sentence=MSG_SEARXNG_ODD) from None


# ---------------------------------------------------------------------------
# The services made for programs
# ---------------------------------------------------------------------------

_DAY = re.compile(r"(\d{4}-\d{2}-\d{2})(?:T|\Z)")
_USED_UP = re.compile(r"rate.?limit|too many requests|quota|usage limit|credits|sign in|sign up|api key|unauthori[sz]ed",
                      re.IGNORECASE)
_EXA_FIELDS = re.compile(r"Title: (?P<title>[^\n]*)\nURL: (?P<url>[^\n]*)\n(?:Published: (?P<day>[^\n]*)\n)?"
                         r"(?:Author: [^\n]*\n)?(?:Highlights:|Text:)?(?P<text>.*)", re.DOTALL)
_EXA_NEXT = re.compile(r"\n[ \t]*---[ \t]*\n\s{0,20}(?=Title: )")
_REFUSING = (401, 402, 403, 418, 429, 432, 433)


def _day(value: object) -> str:
    """"2026-12-05" from a service's date, or ""."""
    match = _DAY.match(value.strip()) if isinstance(value, str) else None
    return match.group(1) if match else ""


def _hits_of(entries: object, text_of: Callable[[dict], str], day: str) -> list[Hit]:
    """The hits in a list of result objects. Raises ``ValueError`` when it is no such list."""
    if not isinstance(entries, list):
        raise ValueError("not a list of results")
    hits = []
    for entry in entries[:50]:
        if isinstance(entry, dict) and isinstance(entry.get("url"), str) and entry["url"]:
            title = entry.get("title")
            hits.append(Hit(title if isinstance(title, str) else "", entry["url"], text_of(entry),
                            _day(entry.get(day))))
    return hits


def _passages(entry: dict) -> str:
    parts = entry.get("excerpts")
    return " ... ".join(p for p in parts if isinstance(p, str)) if isinstance(parts, list) else ""


def parse_exa(text: str) -> list[Hit]:
    """The results in Exa's answer, which is text: a block per page (``Title:``, ``URL:``,
    ``Published:``, ``Highlights:``) with ``---`` between them. Raises ``ValueError`` when no
    block can be read."""
    hits = []
    for block in _EXA_NEXT.split(text[:1_000_000].strip()):
        match = _EXA_FIELDS.match(block)
        if match is None:
            continue
        title = match["title"].strip()
        hits.append(Hit("" if title == "N/A" else title, match["url"].strip(), match["text"].strip(),
                        _day(match["day"])))
    if not hits and not re.match(r"no (?:search )?results", text.strip(), re.IGNORECASE):
        raise ValueError("not a list of results")
    return hits


def parse_exa_page(text: str) -> tuple[str, str]:
    """(title, text) of the page in Exa's answer: ``# title``, ``URL: ...`` and further lines of
    that kind, an empty line, the text."""
    head, _, body = text.partition("\n\n")
    if "\nURL: " not in head or not body.strip():
        raise ValueError("not a page")
    return head.split("\n", 1)[0].lstrip("# ").strip(), body


class _ForPrograms(_Service):
    """A service whose makers publish an address that programs may ask without an account."""

    suffix = ".json"
    url = ""

    def __init__(self, session: Callable[[], aiohttp.ClientSession], url: str = "") -> None:
        super().__init__(session)
        self.url = url or type(self).url

    async def _post(self, body: dict[str, Any], *, url: str = "", timeout: float = PROVIDER_TIMEOUT,
                    headers: dict[str, str] | None = None) -> netguard.Fetched:
        return await netguard.fetch(
            self._session(), url or self.url, method="POST", data=json.dumps(body).encode("utf-8"),
            headers={"User-Agent": HONEST_UA, "Content-Type": "application/json",
                     "Accept": "application/json, text/event-stream", **(headers or {})},
            same_host_only=True, timeout=timeout, max_bytes=SERVICE_BYTES)

    @staticmethod
    def _json(got: netguard.Fetched) -> dict[str, Any]:
        """The JSON object of an answer. Raises ``SearchBlocked`` or ``SearchFailed``."""
        if got.status in _REFUSING:
            raise SearchBlocked(f"status {got.status}")
        if got.status != 200 or got.cut:
            raise SearchFailed(f"status {got.status}")
        text = got.body.decode("utf-8", "replace")
        if got.content_type == "text/event-stream":  # one event, with the answer in its data
            text = next((line[5:] for line in text.splitlines() if line.startswith("data:")), "")
        try:
            answer = json.loads(text)
        except (ValueError, RecursionError):
            answer = None
        if not isinstance(answer, dict):
            raise SearchFailed("the answer could not be read")
        return answer

    def read(self, got: netguard.Fetched, lang: str) -> list[Hit]:
        answer = self._json(got)
        try:
            return self.hits(answer)
        except ValueError:
            raise SearchFailed("the answer could not be read") from None

    def hits(self, answer: dict[str, Any]) -> list[Hit]:
        raise NotImplementedError

    async def _page_answer(self, address: str) -> netguard.Fetched:
        raise NotImplementedError

    def page(self, answer: dict[str, Any]) -> tuple[str, str]:
        """(title, text) of the page in an answer. Raises ``ValueError``."""
        raise NotImplementedError

    async def read_page(self, address: str) -> ForeignPage:
        try:
            got = await self._page_answer(address)
        except (OSError, asyncio.TimeoutError, aiohttp.ClientError, ValueError) as exc:
            raise _failure(exc) from None
        answer = self._json(got)
        try:
            title, text = self.page(answer)
        except ValueError:
            raise SearchFailed("the page could not be read") from None
        return ForeignPage(title, text, self.name)


class _Mcp(_ForPrograms):
    """A service that is asked with one JSON-RPC call (the Model Context Protocol). Only its
    results are read: what it says about how to use it reaches neither the model nor the owner."""

    async def _call(self, tool: str, arguments: dict[str, Any], **kwargs: Any) -> netguard.Fetched:
        return await self._post({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": tool, "arguments": arguments}}, **kwargs)

    @staticmethod
    def _json(got: netguard.Fetched) -> dict[str, Any]:
        result = _ForPrograms._json(got).get("result")
        if not isinstance(result, dict):
            raise SearchFailed("the answer could not be read")
        if result.get("isError"):
            raise SearchBlocked("used up for now") if _USED_UP.search(_Mcp.text(result)) else SearchFailed("an error")
        return result

    @staticmethod
    def text(result: dict[str, Any]) -> str:
        parts = result.get("content")
        return "\n".join(p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)) \
            if isinstance(parts, list) else ""


class Parallel(_Mcp):
    id = "parallel"
    name = "Parallel"
    url = "https://search.parallel.ai/mcp"

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        return await self._call("web_search", {"objective": query, "search_queries": [query]})

    @staticmethod
    def _results(result: dict[str, Any]) -> list[Any]:
        found = result.get("structuredContent")
        if not isinstance(found, dict):
            found = json.loads(_Mcp.text(result))
        entries = found.get("results") if isinstance(found, dict) else None
        if not isinstance(entries, list):
            raise ValueError("not a list of results")
        return entries

    def hits(self, answer: dict[str, Any]) -> list[Hit]:
        return _hits_of(self._results(answer), _passages, "publish_date")

    async def _page_answer(self, address: str) -> netguard.Fetched:
        return await self._call("web_fetch", {"urls": [address], "full_content": True}, timeout=PAGE_TIMEOUT)

    def page(self, answer: dict[str, Any]) -> tuple[str, str]:
        entry = next((e for e in self._results(answer) if isinstance(e, dict)), {})
        text = entry.get("full_content")
        text = text if isinstance(text, str) and text.strip() else _passages(entry)
        if not text.strip():
            raise ValueError("no text")
        title = entry.get("title")
        return title if isinstance(title, str) else "", text


class Exa(_Mcp):
    id = "exa"
    name = "Exa"
    url = "https://mcp.exa.ai/mcp"

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        return await self._call("web_search_exa", {"query": query, "objective": query, "numResults": 8})

    def hits(self, answer: dict[str, Any]) -> list[Hit]:
        return parse_exa(self.text(answer))

    async def _page_answer(self, address: str) -> netguard.Fetched:
        return await self._call("web_fetch_exa", {"urls": [address], "maxCharacters": 40_000}, timeout=PAGE_TIMEOUT)

    def page(self, answer: dict[str, Any]) -> tuple[str, str]:
        return parse_exa_page(self.text(answer))


class Tavily(_ForPrograms):
    id = "tavily"
    name = "Tavily"
    url = "https://api.tavily.com/search"
    _KEYLESS = {"X-Tavily-Access-Mode": "keyless"}

    async def request(self, query: str, *, lang: str) -> netguard.Fetched:
        return await self._post({"query": query, "max_results": 8}, headers=self._KEYLESS)

    def hits(self, answer: dict[str, Any]) -> list[Hit]:
        return _hits_of(answer.get("results"), lambda e: e["content"] if isinstance(e.get("content"), str) else "",
                        "published_date")

    async def _page_answer(self, address: str) -> netguard.Fetched:
        return await self._post({"urls": [address]}, url=str(URL(self.url).with_path("/extract")),
                                headers=self._KEYLESS, timeout=PAGE_TIMEOUT)

    def page(self, answer: dict[str, Any]) -> tuple[str, str]:
        entries = answer.get("results")
        entry = entries[0] if isinstance(entries, list) and entries and isinstance(entries[0], dict) else {}
        text, title = entry.get("raw_content"), entry.get("title")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("no text")
        return title if isinstance(title, str) else "", text


# ---------------------------------------------------------------------------
# The chain
# ---------------------------------------------------------------------------


@dataclass
class _Health:
    state: str = "unknown"  # "ok" | "resting" | "unknown" | "error"
    until: float = 0.0  # resting: on the clock of Search
    connect: bool = False  # error: no connection could be made
    sentence: str = ""  # error: a sentence of its own
    rested: bool = False  # it has rested before


class Search:
    """Searches the web through the chain of services. One object for the whole PC: it holds
    the pacing, the rests, the hourly limit and the memory of recent answers.

    ``session_factory`` makes the session for the public internet (``guarded_session`` by
    default; it must come from ``netguard.make_session``). ``searxng_url`` returns the setting
    ``searxngUrl`` ("" = none), ``services`` the setting ``searchServices`` (may the services made
    for programs be asked? Without it: yes). ``clock`` is a monotonic clock. The rest is for tests:
    ``providers`` replaces the services on the internet (those whose id is in ``LIMITED_IDS``
    are the last resort, whatever their place in the list), ``sleep`` and ``now`` (the time of
    day) go with a fake clock."""

    def __init__(self, *, session_factory: Callable[[], aiohttp.ClientSession] | None = None,
                 searxng_url: Callable[[], str] | None = None,
                 services: Callable[[], bool] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 plain_session_factory: Callable[[], aiohttp.ClientSession] | None = None,
                 providers: Sequence[Provider] | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 now: Callable[[], datetime] = datetime.now) -> None:
        self._session_factory = session_factory or guarded_session
        self._plain_factory = plain_session_factory or _plain_session
        self._searxng_url = searxng_url or (lambda: "")
        self._services_on = services or (lambda: True)
        self._clock = clock
        self._sleep = sleep
        self._now = now
        self._session: aiohttp.ClientSession | None = None
        self._plain: aiohttp.ClientSession | None = None
        self._searxng = SearXNG(self._get_plain, self._searxng_url)
        self._searxng_seen = ""
        # The services made for programs, then the pages made for browsers. Of those Startpage goes
        # first: it answers a program that says what it is on some days. The others refuse today;
        # they stay in the chain for the day one of them does not.
        self._providers: list[Provider] = list(providers) if providers is not None else [
            Parallel(self._get_session), Exa(self._get_session), Tavily(self._get_session),
            Startpage(self._get_session), DuckDuckGoLite(self._get_session), DuckDuckGo(self._get_session),
            Mojeek(self._get_session), BingNews(self._get_session), Wikipedia(self._get_session)]
        self._health: dict[str, _Health] = {}
        self._next_at: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._recent: deque[float] = deque()  # when the searches of the last hour were made
        self._cache: OrderedDict[tuple[str, str, int], tuple[float, SearchOutcome]] = OrderedDict()

    # -- sessions ----------------------------------------------------------

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = self._session_factory()
        return self._session

    def _get_plain(self) -> aiohttp.ClientSession:
        if self._plain is None or self._plain.closed:
            self._plain = self._plain_factory()
        return self._plain

    async def close(self) -> None:
        for session in (self._session, self._plain):
            if session is not None and not session.closed:
                await session.close()
        self._session = self._plain = None

    # -- the chain ---------------------------------------------------------

    def _chain(self) -> list[Provider]:
        address = (self._searxng_url() or "").strip()
        if address != self._searxng_seen:  # another address: what was known about the old one is void
            self._searxng_seen = address
            self._health.pop(self._searxng.id, None)
        on = self._services_on() is True
        return ([self._searxng] if address else []) + [p for p in self._providers if on or p.id not in SERVICE_IDS]

    def _order(self) -> tuple[list[Provider], list[Provider]]:
        """The services for the next search: the search pages in the order to try them, and the
        last resort."""
        chain = self._chain()
        return [p for p in chain if p.id not in LIMITED_IDS], [p for p in chain if p.id in LIMITED_IDS]

    def _state(self, provider: Provider) -> _Health:
        return self._health.setdefault(provider.id, _Health())

    def _resting(self, provider: Provider) -> bool:
        health = self._state(provider)
        if health.state == "resting" and self._clock() >= health.until:
            self._health[provider.id] = _Health(rested=True)
            return False
        return health.state == "resting"

    def _rest(self, provider: Provider) -> None:
        """``provider`` turned Oracle away: it is left alone for half an hour (a service made for
        programs for ten minutes: it only counts what is free)."""
        seconds = SERVICE_REST_SECONDS if provider.id in SERVICE_IDS else REST_SECONDS
        self._health[provider.id] = _Health("resting", until=self._clock() + seconds, rested=True)
        log.info("Web search: %s turned Oracle away; resting for %d minutes.", provider.id, int(seconds // 60))

    async def _ask(self, provider: Provider, query: str, count: int, lang: str) -> list[Hit]:
        """One paced search at one service; its health is noted. Raises SearchBlocked / SearchFailed."""
        return await self._paced(provider, lambda: provider.search(query, count=count, lang=lang))

    async def _paced(self, provider: Provider, ask: Callable[[], Awaitable[Any]]) -> Any:
        lock = self._locks.setdefault(provider.id, asyncio.Lock())
        async with lock:
            wait = self._next_at.get(provider.id, 0.0) - self._clock()
            if wait > 0:
                await self._sleep(wait)
            try:
                answer = await ask()
            except SearchBlocked:
                self._rest(provider)
                raise
            except SearchFailed as exc:
                self._health[provider.id] = _Health("error", connect=exc.connect, sentence=exc.sentence)
                log.info("Web search: %s did not answer (%s).", provider.id,
                         "no connection" if exc.connect else "failed")
                raise
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # a bug in a provider must not end the reply
                self._health[provider.id] = _Health("error")
                log.warning("Web search: %s failed unexpectedly (%s).", provider.id, type(exc).__name__)
                raise SearchFailed(type(exc).__name__) from None
            finally:
                self._next_at[provider.id] = self._clock() + (
                    SERVICE_PACE_SECONDS if provider.id in SERVICE_IDS else PACE_SECONDS)
            self._health[provider.id] = _Health("ok")
            return answer

    @staticmethod
    def _select(hits: Sequence[Hit], count: int) -> list[Hit]:
        """At most ``count`` hits with public addresses, one per site where possible."""
        good: list[tuple[str, Hit]] = []
        seen: set[str] = set()
        for hit in hits:
            if not isinstance(hit, Hit) or not isinstance(hit.url, str):
                continue
            try:
                address = netguard.check_url(hit.url.strip())
            except netguard.BlockedAddress:
                continue  # not public http or https: never shown, never opened
            url = str(address)
            if url in seen:
                continue
            seen.add(url)
            site = (address.raw_host or "").lower().removeprefix("www.")
            good.append((site, Hit(_squash(hit.title, MAX_TITLE) or site, url, _squash(hit.snippet, MAX_EXCERPT),
                                   hit.date if _DAY.fullmatch(hit.date) else "")))
        picked: list[int] = []
        sites: set[str] = set()
        for i, (site, _hit) in enumerate(good):
            if site not in sites and len(picked) < count:
                sites.add(site)
                picked.append(i)
        for i in range(len(good)):  # fewer sites than places: fill up in the service's order
            if len(picked) >= count:
                break
            if i not in picked:
                picked.append(i)
        return [good[i][1] for i in sorted(picked)]

    def _until(self, at: float) -> datetime:
        """The time of day at which the clock of this object reaches ``at`` (to the full minute)."""
        when = self._now() + timedelta(seconds=max(0.0, at - self._clock()))
        if when.second or when.microsecond:
            when = when.replace(second=0, microsecond=0) + timedelta(minutes=1)
        return when

    async def search(self, query: str, *, count: int = MAX_RESULTS, lang: str = "en") -> SearchOutcome:
        """Search the web. An outcome without hits means the service really found nothing.
        Raises ``SearchUnavailable`` (with the sentence to show) when no service answered, or
        when the PC has made its searches for this hour."""
        query = clean_query(query)
        if not query:
            return SearchOutcome([], "", "", False)
        count = max(1, min(int(count), MAX_RESULTS))
        now = self._clock()
        key = (" ".join(query.casefold().split()), lang, count)
        cached = self._cache.get(key)
        if cached is not None and now - cached[0] < (LIMITED_CACHE_SECONDS if cached[1].limited else CACHE_SECONDS):
            return cached[1]
        while self._recent and now - self._recent[0] >= 3600.0:
            self._recent.popleft()
        most = HOURLY_SERVICE_SEARCHES if any(p.id in SERVICE_IDS and not self._resting(p) for p in self._chain()) \
            else HOURLY_SEARCHES
        if len(self._recent) >= most:
            raise SearchUnavailable(MSG_SEARCH_LIMIT.format(
                time=clock_time(self._until(self._recent[len(self._recent) - most] + 3600.0))))
        self._recent.append(now)
        pages, last = self._order()
        tried: list[tuple[Provider, Exception | None]] = []  # None: resting, not asked
        outcome: SearchOutcome | None = None
        for provider in pages:
            if self._resting(provider):
                tried.append((provider, None))
                continue
            try:
                hits = await self._ask(provider, query, count, lang)
            except (SearchBlocked, SearchFailed) as exc:
                tried.append((provider, exc))
                continue
            outcome = SearchOutcome(self._select(hits, count), provider.id, provider.name, False)
            if outcome.hits or provider.id not in SERVICE_IDS:
                break  # (a service made for programs that knows nothing: the next one may)
        if outcome is None:
            outcome = await self._last_resort(last, query, count, lang, tried)
        if outcome is None:
            raise self._unavailable(tried)
        self._cache[key] = (self._clock(), outcome)
        self._cache.move_to_end(key)
        while len(self._cache) > CACHE_ENTRIES:
            self._cache.popitem(last=False)
        return outcome

    async def read_elsewhere(self, address: str) -> ForeignPage | None:
        """The text of a public page as a service made for programs reads it (it can run the
        page's JavaScript), or None. Whoever calls this makes sure that the address came from a
        search: an address the owner typed can be a private link and is never sent anywhere."""
        try:
            async with asyncio.timeout(ELSEWHERE_SECONDS):
                return await self._read_elsewhere(address)
        except TimeoutError:
            return None

    async def _read_elsewhere(self, address: str) -> ForeignPage | None:
        for provider in self._chain():
            if not isinstance(provider, _ForPrograms) or self._resting(provider):
                continue
            try:
                page: ForeignPage = await self._paced(provider, lambda p=provider: p.read_page(address))
            except (SearchBlocked, SearchFailed):
                continue
            if page.text.strip():
                return page
        return None

    async def _last_resort(self, providers: Sequence[Provider], query: str, count: int, lang: str,
                           tried: list[tuple[Provider, Exception | None]]) -> SearchOutcome | None:
        """What is left when no search page answered: the services of ``LIMITED_IDS``, asked at
        the same time, their results taken in turn. ``None``: none of them answered either
        (``tried`` then says what each one did)."""
        asking = []
        for provider in providers:
            if self._resting(provider):
                tried.append((provider, None))
            else:
                asking.append(provider)
        answers = await asyncio.gather(*(self._ask(provider, query, count, lang) for provider in asking),
                                       return_exceptions=True)
        found: list[tuple[Provider, list[Hit]]] = []
        for provider, answer in zip(asking, answers, strict=True):
            if isinstance(answer, (SearchBlocked, SearchFailed)):
                tried.append((provider, answer))
            elif isinstance(answer, BaseException):
                raise answer
            else:
                found.append((provider, self._select(answer, count)))
        if not found:
            return None
        hits: list[Hit] = []
        used: list[Provider] = []
        seen: set[str] = set()
        for row in range(count):
            for provider, theirs in found:
                if row < len(theirs) and len(hits) < count and theirs[row].url not in seen:
                    seen.add(theirs[row].url)
                    hits.append(theirs[row])
                    if provider not in used:
                        used.append(provider)
        used = used or [found[0][0]]
        return SearchOutcome(hits, "+".join(p.id for p in used), " and ".join(p.name for p in used),
                             wikipedia_only=[p.id for p in used] == [Wikipedia.id], limited=True)

    @staticmethod
    def _unavailable(tried: Sequence[tuple[Provider, Exception | None]]) -> SearchUnavailable:
        """The one sentence for "no service answered"."""
        internet = [exc for provider, exc in tried if provider.id != SearXNG.id and exc is not None]
        if internet and all(isinstance(exc, SearchFailed) and exc.connect for exc in internet):
            return SearchUnavailable(MSG_OFFLINE, offline=True)
        for provider, exc in tried:  # the owner's own service says what to change: the most useful sentence
            if provider.id == SearXNG.id and isinstance(exc, SearchFailed) and exc.sentence in (
                    MSG_SEARXNG_NO_JSON, MSG_SEARXNG_LIMITER):
                return SearchUnavailable(exc.sentence)
        for provider, exc in tried:  # a search page that refuses (or rests after refusing)
            if provider.id not in (SearXNG.id, *LIMITED_IDS) and (exc is None or isinstance(exc, SearchBlocked)):
                return SearchUnavailable(MSG_BLOCKED)
        return SearchUnavailable(MSG_UNAVAILABLE)

    # -- health, "Test search", the probe ----------------------------------

    def health(self) -> list[dict[str, Any]]:
        """One entry per service (``schema.WebProvider``), the search pages in their usual order
        and the last resort at the end:
        ``{"id", "name", "state": "ok" | "resting" | "unknown" | "error", "message", "until"}``."""
        out = []
        for provider in self._chain():
            self._resting(provider)  # (a rest that is over ends here)
            health = self._state(provider)
            label = getattr(provider, "label", "") or provider.name
            until = ""
            if health.state == "ok":
                message = f"{label}: working"
            elif health.state == "resting":
                when = self._until(health.until)
                why = "its free searches are used up for now" if provider.id in SERVICE_IDS \
                    else "it refused automated searches"
                until = when.astimezone().isoformat(timespec="seconds")
                message = f"{label}: resting until {clock_time(when)} ({why})"
            elif health.state == "error":
                message = health.sentence or (f"{label}: couldn't be reached" if health.connect
                                              else f"{label}: didn't work the last time")
            else:
                message = f"{label}: not tried again yet" if health.rested else f"{label}: not tried yet"
            out.append({"id": provider.id, "name": provider.name, "state": health.state, "message": message,
                        "until": until})
        return out

    def offline(self) -> bool:
        """True when every internet service that was last tried could not even be reached."""
        states = [self._state(p) for p in self._chain() if p.id != SearXNG.id]
        errors = [h for h in states if h.state == "error"]
        return bool(errors) and all(h.connect for h in errors) and not any(h.state == "ok" for h in states)

    async def test(self) -> list[dict[str, Any]]:
        """"Test search": one live query per service, then ``health()``. A service that is
        resting is not asked (that would only lengthen its rest). Not counted as searches."""
        async def one(provider: Provider) -> None:
            if not self._resting(provider):
                try:
                    await self._ask(provider, TEST_QUERY, 3, "en")
                except (SearchBlocked, SearchFailed):
                    pass

        await asyncio.gather(*(one(provider) for provider in self._chain()))
        return self.health()

    async def probe(self, save_dir: Path | None = None) -> list[dict[str, Any]]:
        """What each service answers to one fixed query, for the test report and for upkeep.
        One entry per service: ``{"id", "name", "status", "results", "blocked", "error",
        "saved"}`` (``status`` None when nothing came back). With ``save_dir`` the raw answers
        are saved there (they hold nothing personal: the query is fixed and no cookie is
        sent). A resting service is not asked, and one that refuses rests as after a search."""
        if save_dir is not None:
            await asyncio.to_thread(save_dir.mkdir, parents=True, exist_ok=True)
        out: list[dict[str, Any]] = []
        for provider in self._chain():
            if not isinstance(provider, _Service):
                continue
            entry: dict[str, Any] = {"id": provider.id, "name": provider.name, "status": None, "results": 0,
                                     "blocked": False, "error": "", "saved": ""}
            out.append(entry)
            if self._resting(provider):
                entry["error"] = "resting"
                continue
            lock = self._locks.setdefault(provider.id, asyncio.Lock())
            async with lock:
                wait = self._next_at.get(provider.id, 0.0) - self._clock()
                if wait > 0:
                    await self._sleep(wait)
                try:
                    got = await provider.request(TEST_QUERY, lang="en")
                except asyncio.CancelledError:
                    raise
                except SearchBlocked as exc:  # (turned away before the search itself: Startpage's home page)
                    entry["blocked"], entry["error"] = True, str(exc)
                    self._rest(provider)
                    continue
                except SearchFailed as exc:
                    entry["error"] = str(exc)
                    continue
                except (OSError, asyncio.TimeoutError, aiohttp.ClientError, ValueError) as exc:
                    failure = _failure(exc)
                    entry["blocked"] = isinstance(failure, SearchBlocked)
                    entry["error"] = str(failure)
                    if entry["blocked"]:  # (sent to another site: that counts as a refusal)
                        self._rest(provider)
                    continue
                finally:
                    self._next_at[provider.id] = self._clock() + PACE_SECONDS
            entry["status"] = got.status
            try:
                entry["results"] = len(provider.read(got, "en"))
            except SearchBlocked as exc:
                entry["blocked"], entry["error"] = True, str(exc)
                self._rest(provider)
            except SearchFailed as exc:
                entry["error"] = str(exc)
            if save_dir is not None and got.body:
                name = f"{provider.id}{provider.suffix}"
                await asyncio.to_thread((save_dir / name).write_bytes, got.body)
                entry["saved"] = name
        return out
