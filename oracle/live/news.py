"""Headlines: what the news says right now.

* ``News.headlines(topic)``: the newest articles about a topic, from Bing News' feed (it gives
  each article's own address and a line of its text); when that has few or none, Google News'
  search adds its own.
* ``News.headlines()``: the top stories of the user's country (Google News), or of a section
  ("business", "technology", "sports", "science", "health", "entertainment", "world"). When
  Google News doesn't answer (it turns a program away now and then: on a real PC the third
  question within a few seconds was refused), Bing News is asked for the section's words
  instead. Bing News answers such words with its own page of that section, and "top stories"
  with its home page, not with its feed; ``oracle.feeds.read_bing_page`` reads the articles
  out of either.

Both are feeds made for news readers: no key, no account. What comes back is outside text
(headlines are written by whoever publishes them); the tool wraps it.

Dependency rule: this module imports the standard library, ``oracle.feeds`` and
``oracle.live.net``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from oracle import feeds
from oracle.live.net import Fetcher, LiveError

__all__ = ["EDITIONS", "SECTIONS", "Headline", "News", "NewsFeed", "edition_for", "read_feed", "section_for"]

BING_NEWS = "https://www.bing.com/news/search"
GOOGLE_NEWS = "https://news.google.com/rss"
GOOGLE_SEARCH = "https://news.google.com/rss/search"
GOOGLE_SECTION = "https://news.google.com/rss/headlines/section/topic/{section}"

NEWS_TTL = 5 * 60.0
THIN_TOPIC = 4  # fewer articles than this about a topic: the second service is asked too
MAX_TOPIC_CHARS = 120
MAX_HEADLINES = 12
MAX_FEED_BYTES = feeds.MAX_FEED_BYTES

# The countries Google News has an English edition for -> (language, country). Others get the
# United States edition.
EDITIONS = {
    "US": ("en-US", "US"), "GB": ("en-GB", "GB"), "CA": ("en-CA", "CA"), "AU": ("en-AU", "AU"),
    "IN": ("en-IN", "IN"), "IE": ("en-IE", "IE"), "NZ": ("en-NZ", "NZ"), "ZA": ("en-ZA", "ZA"),
    "SG": ("en-SG", "SG"), "PH": ("en-PH", "PH"), "NG": ("en-NG", "NG"), "KE": ("en-KE", "KE"),
    "PK": ("en-PK", "PK"), "MY": ("en-MY", "MY"), "IL": ("en-IL", "IL"),
}
# What people call a part of the news -> Google News' name for the section.
SECTIONS: dict[str, str] = {}
for _section, _words in (
    ("WORLD", "world|world news|international|international news|global|global news"),
    ("NATION", "national|national news|nation|us news|u s news|domestic"),
    ("BUSINESS", "business|business news|economy|markets|finance|financial news"),
    ("TECHNOLOGY", "technology|tech|tech news|technology news"),
    ("ENTERTAINMENT", "entertainment|entertainment news|celebrity|celebrities|showbiz|movies|hollywood"),
    ("SPORTS", "sports|sport|sports news"),
    ("SCIENCE", "science|science news"),
    ("HEALTH", "health|health news|medicine"),
):
    for _word in _words.split("|"):
        SECTIONS[_word] = _section
# What Bing News is asked when Google News' feed of a section doesn't answer.
_SECTION_WORDS = {"TOP": "top stories", "WORLD": "world news", "NATION": "national news", "BUSINESS": "business news",
                  "TECHNOLOGY": "technology news", "ENTERTAINMENT": "entertainment news", "SPORTS": "sports news",
                  "SCIENCE": "science news", "HEALTH": "health news"}
# Words that ask for the top stories, not for a topic.
_TOP = frozenset({"", "top", "top stories", "top news", "news", "the news", "headlines", "top headlines",
                  "latest", "latest news", "today", "today s news", "todays news", "breaking", "breaking news",
                  "current events", "general", "all", "any", "none", "null", "what s happening",
                  "what is happening", "whats happening"})


@dataclass(frozen=True)
class Headline:
    """One article (outside text: not yet safe for a prompt)."""

    title: str
    url: str  # the article's own address, or Google News' address that leads to it
    source: str = ""  # who published it
    when: str = ""  # "2026-12-20T12:27:00+00:00"; "" when the feed gave no date
    snippet: str = ""  # a line of the article's text, when the feed has one
    direct: bool = True  # False: ``url`` is Google News' forwarding address, not the article's own


@dataclass
class NewsFeed:
    headlines: list[Headline] = field(default_factory=list)
    topic: str = ""  # the topic that was searched; "" for top stories
    section: str = ""  # "BUSINESS": the section that was asked; "" for none
    service: str = ""  # "bing-news" | "google-news"
    also: str = ""  # "google-news": a second service that added articles to a thin answer
    edition: str = ""  # "US": the country whose edition was read


def _norm(text: object) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split()) if isinstance(text, str) else ""


def edition_for(country: object) -> tuple[str, str]:
    """(language, country) of the Google News edition for a country code."""
    code = country.upper() if isinstance(country, str) else ""
    return EDITIONS.get(code, EDITIONS["US"])


def section_for(topic: object) -> str:
    """"BUSINESS" for "business news"; "TOP" for words that ask for the top stories; "" for a
    topic to search for."""
    words = _norm(topic)
    if words in _TOP:
        return "TOP"
    return SECTIONS.get(words, "")


def _one_line(value: object, limit: int) -> str:
    return " ".join(value.split())[:limit].rstrip() if isinstance(value, str) else ""


def _when(text: object) -> str:
    if not isinstance(text, str) or not text.strip():
        return ""
    try:
        moment = parsedate_to_datetime(text.strip())
    except (TypeError, ValueError, IndexError):
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if not 2000 <= moment.year <= 2100:
        return ""
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def read_feed(body: bytes, service: str, now: datetime | None = None) -> list[Headline]:
    """The articles of an RSS feed of Bing News ("bing-news") or Google News ("google-news"), or
    of the page Bing News sends in place of its feed for a section's words or for the top
    stories. ``now`` turns that page's "15h" into a moment. Raises ``LiveError("failed")`` when
    the body is none of them."""
    try:
        items = feeds.read_rss(body)
    except ValueError as exc:
        if service != "bing-news":
            raise LiveError("failed", service, str(exc)) from None
        try:
            items = feeds.read_bing_page(body)
        except ValueError:
            raise LiveError("failed", service, str(exc)) from None
    now = now or datetime.now(timezone.utc)
    out: list[Headline] = []
    seen: set[str] = set()
    for item in items:
        title = _one_line(item.title, 240)
        source = _one_line(item.source, 60)
        direct = True
        if service == "bing-news":
            url = feeds.bing_target(item.link)
            snippet = _one_line(re.sub(r"<[^>]{0,300}>", " ", item.description), 300)
        else:
            url = feeds.web_address(item.link)
            direct = bool(url) and not (urlsplit(url).hostname or "").endswith("news.google.com")
            snippet = ""  # (Google's description is a list of links, not a line of the article)
            if source and title.endswith(" - " + source):
                title = title[: -len(" - " + source)].rstrip()
            elif not source and " - " in title:
                title, _, source = title.rpartition(" - ")
                title, source = title.rstrip(), _one_line(source, 60)
            if not source and item.source_url:
                source = _one_line(urlsplit(item.source_url).hostname or "", 60)
        key = _norm(title)
        if not title or not url or key in seen:
            continue
        seen.add(key)
        when = _when(item.published)
        if not when and item.age_minutes >= 0:
            when = (now - timedelta(minutes=item.age_minutes)).astimezone(timezone.utc).isoformat(timespec="seconds")
        out.append(Headline(title=title, url=url, source=source, when=when, snippet=snippet, direct=direct))
    return out


class News:
    """Headlines (see the module's text)."""

    def __init__(self, fetcher: Fetcher) -> None:
        self._net = fetcher

    async def headlines(self, topic: str = "", *, country: str = "", limit: int = 8,
                        now: datetime | None = None) -> NewsFeed:
        """The newest articles about ``topic``, or the top stories of the country's edition when
        there is none. ``now`` is for tests. Raises ``LiveError``."""
        limit = max(1, min(int(limit), MAX_HEADLINES))
        words = _one_line(topic, MAX_TOPIC_CHARS)
        section = section_for(words)
        language, edition = edition_for(country)
        now = now or datetime.now(timezone.utc)
        if section:
            feed = await self._section(section, language, edition, now)
            feed.section = "" if section == "TOP" else section
        else:
            feed = await self._topic(words, language, edition, now)
            feed.topic = words
        feed.edition = edition
        if not section:
            feed.headlines = _fresh_first(feed.headlines, now)
        feed.headlines = feed.headlines[:limit]
        return feed

    async def _section(self, section: str, language: str, edition: str, now: datetime) -> NewsFeed:
        """The top stories, or a section's: Google News' own feed, and when it doesn't answer (or
        sends nothing), what Bing News has for the section's words (its own page of that section,
        or its home page for the top stories)."""
        first: LiveError | None = None
        try:
            feed = await self._google(GOOGLE_NEWS if section == "TOP" else GOOGLE_SECTION.format(section=section),
                                      {}, language, edition)
            if feed.headlines:
                return feed
        except LiveError as exc:
            if exc.kind == "offline":
                raise
            first = exc
        try:
            found = await self._bing(_SECTION_WORDS.get(section, "top stories"), language, edition, now)
        except LiveError:
            found = []
        if found:
            return NewsFeed(headlines=found, service="bing-news")
        if first is not None:
            raise first
        return NewsFeed(service="google-news")

    async def _bing(self, words: str, language: str, edition: str, now: datetime) -> list[Headline]:
        answer = await self._net.get("bing-news", BING_NEWS, ttl=NEWS_TTL, max_bytes=MAX_FEED_BYTES,
                                     accept="application/rss+xml, application/xml;q=0.9, */*;q=0.5",
                                     params={"q": words, "format": "rss", "setlang": language, "cc": edition,
                                             "mkt": language})
        return read_feed(answer.body, "bing-news", now)

    async def _topic(self, words: str, language: str, edition: str, now: datetime) -> NewsFeed:
        """A topic's articles: Bing News' (each with its own address and a line of its text),
        and when it has few or none, Google News' search after them."""
        first: LiveError | None = None
        found: list[Headline] = []
        try:
            found = await self._bing(words, language, edition, now)
            if len(found) >= THIN_TOPIC:
                return NewsFeed(headlines=found, service="bing-news")
        except LiveError as exc:
            first = exc
        try:
            more = await self._google(GOOGLE_SEARCH, {"q": words}, language, edition)
        except LiveError as exc:
            if first is None:
                return NewsFeed(headlines=found, service="bing-news")  # (Bing News did answer: this is all it has)
            if first.kind != "offline" and exc.kind == "offline":
                raise first from None
            raise
        if not found:
            return more
        seen = {_norm(headline.title) for headline in found}
        extra = [headline for headline in more.headlines if _norm(headline.title) not in seen]
        return NewsFeed(headlines=found + extra, service="bing-news", also="google-news" if extra else "")

    async def _google(self, url: str, params: dict[str, str], language: str, edition: str) -> NewsFeed:
        answer = await self._net.get(
            "google-news", url, ttl=NEWS_TTL, max_bytes=MAX_FEED_BYTES,
            accept="application/rss+xml, application/xml;q=0.9, */*;q=0.5",
            params={**params, "hl": language, "gl": edition, "ceid": f"{edition}:{language.split('-')[0]}"})
        return NewsFeed(headlines=read_feed(answer.body, "google-news"), service="google-news")


def _fresh_first(headlines: list[Headline], now: datetime) -> list[Headline]:
    """A search's articles as the service ranked them, but those of the last three days before
    those of the last month, and those before the rest (a search for news wants what is new)."""
    def tier(headline: Headline) -> int:
        try:
            age = now - datetime.fromisoformat(headline.when)
        except ValueError:
            return 2
        days = age.total_seconds() / 86400.0
        return 0 if days <= 3 else (1 if days <= 31 else 2)

    return sorted(headlines, key=tier)  # (stable: the service's order stays within a tier)
