"""Headlines (``oracle.live.news``): which feed is asked for what, how a feed is read, and
what happens when one of the two does not answer. The internet is ``tests.fakes_live.FakeNet``.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import pytest

from oracle.live import news as news_mod
from oracle.live.net import LiveError
from oracle.live.news import Headline, News, NewsFeed, edition_for, read_feed, section_for
from tests.fakes_live import (
    BING_NEWS,
    GOOGLE_NEWS,
    GOOGLE_NEWS_SEARCH,
    GOOGLE_NEWS_SECTION,
    FakeNet,
    LiveClock,
    bing_card,
    bing_feed,
    bing_home_card,
    bing_home_page,
    bing_item,
    bing_page,
    fetcher,
    google_feed,
    google_item,
    offline,
)

NOW = datetime(2026, 12, 20, 22, 0, tzinfo=timezone.utc)
ROUTER = bing_item("Router mode arrives in llama.cpp’s server", "https://news.example.com/2026/router-mode?ref=feed",
                   text="One server can now hold several models & load each on request.")
EXPLAINER = bing_item("What a model router does", "https://magazine.example.org/features/model-router",
                      source="Example   Magazine", text="<b>Explainer:</b> one address, many models.",
                      when="Thu, 03 Dec 2026 17:05:00 GMT")
TOP = google_item("City council passes the budget", source="Example Times", site="https://times.example.com",
                  ident="CBMiTOP1")
SECOND = google_item("Storm closes the coast road", source="Coast Herald", site="https://herald.example.org",
                     ident="CBMiTOP2", when="Sun, 20 Dec 2026 09:00:00 GMT")
# Two more of Bing's, for a search that found enough (four or more) to need nobody else.
MORE = (bing_item("Router mode, benchmarked", "https://news.example.com/2026/router-benchmarks"),
        bing_item("A week with one server", "https://news.example.com/2026/one-server"))


def bing(web: FakeNet) -> list[dict[str, Any]]:
    return web.to("bing.com")


def google(web: FakeNet) -> list[dict[str, Any]]:
    return web.to("news.google.com")


# ---------------------------------------------------------------------------
# Reading a feed
# ---------------------------------------------------------------------------


def test_bings_feed_gives_each_articles_own_address_and_a_line_of_it() -> None:
    got = read_feed(bing_feed(ROUTER, EXPLAINER), "bing-news")
    assert got == [
        Headline(title="Router mode arrives in llama.cpp’s server",
                 url="https://news.example.com/2026/router-mode?ref=feed", source="Example News",
                 when="2026-12-20T12:27:00+00:00",
                 snippet="One server can now hold several models & load each on request."),
        Headline(title="What a model router does", url="https://magazine.example.org/features/model-router",
                 source="Example Magazine", when="2026-12-03T17:05:00+00:00",
                 snippet="Explainer: one address, many models."),
    ]
    assert all(headline.direct for headline in got)


def test_what_cannot_be_a_headline_is_left_out() -> None:
    got = read_feed(bing_feed(
        bing_item("An item that leads nowhere", ""),
        bing_item("", "https://news.example.com/no-title"),
        bing_item("   ", "https://news.example.com/blank-title"),
        ROUTER,
        # The same headline again, from a site that copied it (other capitals and marks are no other story).
        bing_item("Router mode arrives in llama.cpp's SERVER!", "https://copy.example.net/same-story"),
        bing_item("Router mode arrives in llama.cpp’s server", "https://copy.example.net/again"),
        bing_item("Bing about itself", "https://www.bing.com/news/search?q=x"),
        bing_item("Router mode, a week later", "https://news.example.com/2026/a-week-later"),
    ), "bing-news")
    assert [h.url for h in got] == ["https://news.example.com/2026/router-mode?ref=feed",
                                    "https://news.example.com/2026/a-week-later"]


@pytest.mark.parametrize(("written", "read"), [
    ("Sun, 20 Dec 2026 12:27:00 GMT", "2026-12-20T12:27:00+00:00"),
    ("Sun, 20 Dec 2026 07:27:00 -0500", "2026-12-20T12:27:00+00:00"),
    ("20 Dec 2026 12:27:00", "2026-12-20T12:27:00+00:00"),  # no zone: taken as UTC
    ("  Sun, 20 Dec 2026 12:27:00 GMT  ", "2026-12-20T12:27:00+00:00"),
    ("not a date", ""), ("", ""), ("Sun, 20 Dec 1970 12:27:00 GMT", ""), ("Sun, 20 Dec 2126 12:27:00 GMT", ""),
    ("2026-12-20T12:27:00Z", ""),
])
def test_an_articles_date_is_read_as_a_moment_or_not_at_all(written: str, read: str) -> None:
    got = read_feed(bing_feed(bing_item("Story", "https://news.example.com/s", when=written)), "bing-news")
    assert [h.when for h in got] == [read]


def test_every_text_of_a_headline_is_one_line_of_a_sensible_length() -> None:
    got = read_feed(bing_feed(bing_item("A\n title  over\tlines " + "t" * 400, "https://news.example.com/s",
                                        source="A  publisher " + "p" * 100,
                                        text="<p>Line one</p>\n<a href='x'>line two</a> " + "w " * 400)), "bing-news")
    (headline,) = got
    assert headline.title.startswith("A title over lines ttt") and len(headline.title) == 240
    assert headline.source.startswith("A publisher ppp") and len(headline.source) == 60
    assert headline.snippet.startswith("Line one line two w w") and len(headline.snippet) <= 300
    assert "\n" not in headline.title + headline.source + headline.snippet and "<" not in headline.snippet


def test_googles_feed_gives_the_title_without_the_publisher_and_its_own_forwarding_address() -> None:
    got = read_feed(google_feed(TOP, SECOND), "google-news")
    assert got == [
        Headline(title="City council passes the budget", url="https://news.google.com/rss/articles/CBMiTOP1?oc=5",
                 source="Example Times", when="2026-12-20T12:27:00+00:00", snippet="", direct=False),
        Headline(title="Storm closes the coast road", url="https://news.google.com/rss/articles/CBMiTOP2?oc=5",
                 source="Coast Herald", when="2026-12-20T09:00:00+00:00", snippet="", direct=False),
    ]


def test_googles_publisher_is_found_wherever_the_feed_put_it() -> None:
    in_title_only = ("<item><title>Bridge reopens - after a year - Example Times</title>"
                     "<link>https://news.google.com/rss/articles/CBMiA?oc=5</link></item>")
    in_address_only = ('<item><title>Markets close higher</title><link>https://news.google.com/rss/articles/CBMiB'
                       '</link><source url="https://www.ledger.example.com/markets"></source></item>')
    own_address = google_item("A story on its own site", link="https://times.example.com/story", ident="CBMiC")
    other_tail = google_item("Result - Home 2, Away 1", source="Example Times", ident="CBMiD").replace(
        "Result - Home 2, Away 1 - Example Times", "Result - Home 2, Away 1")
    got = read_feed(google_feed(in_title_only, in_address_only, own_address, other_tail), "google-news")
    assert [(h.title, h.source, h.direct) for h in got] == [
        ("Bridge reopens - after a year", "Example Times", False),
        ("Markets close higher", "www.ledger.example.com", False),
        ("A story on its own site", "Example News", True),
        ("Result - Home 2, Away 1", "Example Times", False),  # (the title's own dash is no publisher)
    ]


@pytest.mark.parametrize("body", [b"<html><body>Before you continue</body></html>", b"", b"{}",
                                  b'<?xml version="1.0"?><!DOCTYPE rss><rss><channel/></rss>'])
@pytest.mark.parametrize("service", ["bing-news", "google-news"])
def test_an_answer_that_is_no_feed_is_a_failure_of_that_service(body: bytes, service: str) -> None:
    with pytest.raises(LiveError) as caught:
        read_feed(body, service)
    assert (caught.value.kind, caught.value.service) == ("failed", service)


def test_a_feed_without_articles_is_an_empty_list() -> None:
    assert read_feed(bing_feed(), "bing-news") == [] and read_feed(google_feed(), "google-news") == []


MARKETS = bing_card("Markets close higher & calmer", "https://news.example.com/2026/markets?ref=page",
                    source="Example   News", age="38m")
PORT = bing_card("The port reopens after the storm", "https://herald.example.org/port", source="Coast Herald")
SECTION_PAGE = bing_page(MARKETS, PORT, bing_card("An undated story", "https://blog.example.io/undated", age=""))


def test_the_page_bing_news_sends_in_place_of_its_feed_is_read_like_the_feed() -> None:
    """Each article with its own address and its publisher; its age becomes a moment (counted
    back from now); the page has no line of the article's text."""
    assert read_feed(SECTION_PAGE, "bing-news", NOW) == [
        Headline("Markets close higher & calmer", "https://news.example.com/2026/markets?ref=page", "Example News",
                 "2026-12-20T21:22:00+00:00", ""),
        Headline("The port reopens after the storm", "https://herald.example.org/port", "Coast Herald",
                 "2026-12-20T07:00:00+00:00", ""),
        Headline("An undated story", "https://blog.example.io/undated", "Example News", "", ""),
    ]


def test_only_bing_news_is_read_from_a_page_and_what_is_no_headline_is_left_out_of_it_too() -> None:
    with pytest.raises(LiveError) as caught:
        read_feed(SECTION_PAGE, "google-news", NOW)
    assert (caught.value.kind, caught.value.service) == ("failed", "google-news")
    page = bing_page(MARKETS, bing_card("MARKETS close higher & calmer!", "https://copy.example.net/markets"),
                     bing_card("Back to Bing", "https://www.bing.com/news/search?q=more"),
                     bing_card("A script", "javascript:alert(1)"), bing_card("  ", "https://news.example.com/blank"))
    # (The second card has the first one's headline, capitals and punctuation set aside.)
    assert [h.url for h in read_feed(page, "bing-news", NOW)] == ["https://news.example.com/2026/markets?ref=page"]


FRONT_PAGE = bing_home_page(
    bing_home_card("City council passes the budget", "https://times.example.com/budget?ref=front",
                   source="Example   Times", age="31m"),
    bing_home_card("Storm closes the coast road", "https://herald.example.org/coast-road", source="Coast Herald",
                   age="6h"),
    listed=(bing_home_card("The port reopens after the storm", "https://herald.example.org/port",
                           source="Coast Herald", age="1d", text="Ships were let in <b>again</b>   on Sunday."),))


def test_bing_news_home_page_is_read_like_the_feed_with_a_line_of_the_article_where_it_has_one() -> None:
    assert read_feed(FRONT_PAGE, "bing-news", NOW) == [
        Headline("City council passes the budget", "https://times.example.com/budget?ref=front", "Example Times",
                 "2026-12-20T21:29:00+00:00", ""),
        Headline("Storm closes the coast road", "https://herald.example.org/coast-road", "Coast Herald",
                 "2026-12-20T16:00:00+00:00", ""),
        Headline("The port reopens after the storm", "https://herald.example.org/port", "Coast Herald",
                 "2026-12-19T22:00:00+00:00", "Ships were let in again on Sunday."),
    ]
    with pytest.raises(LiveError):
        read_feed(FRONT_PAGE, "google-news", NOW)


def test_what_is_no_headline_is_left_out_of_the_home_page_too() -> None:
    page = bing_home_page(
        bing_home_card("City council passes the budget", "https://times.example.com/budget"),
        bing_home_card("CITY COUNCIL passes the budget!", "https://copy.example.net/budget"),
        bing_home_card("Back to Bing", "https://www.bing.com/news/search?q=more"),
        bing_home_card("A page of Bing's own", "/news/topicview?q=budget"),
        bing_home_card("A script", "javascript:alert(1)"), bing_home_card("  ", "https://news.example.com/blank"))
    assert [h.url for h in read_feed(page, "bing-news", NOW)] == ["https://times.example.com/budget"]


# ---------------------------------------------------------------------------
# Which part of the news the words ask for
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("words", "section"), [
    ("", "TOP"), ("  ", "TOP"), ("news", "TOP"), ("Top Stories", "TOP"), ("headlines", "TOP"),
    ("Today's news", "TOP"), ("what's happening?", "TOP"), ("breaking news", "TOP"), ("latest", "TOP"),
    ("null", "TOP"), (None, "TOP"), (7, "TOP"),
    ("business", "BUSINESS"), ("Business News", "BUSINESS"), ("the economy", ""), ("economy", "BUSINESS"),
    ("tech", "TECHNOLOGY"), ("technology", "TECHNOLOGY"), ("world", "WORLD"), ("international news", "WORLD"),
    ("US news", "NATION"), ("sports", "SPORTS"), ("sport", "SPORTS"), ("science", "SCIENCE"),
    ("health", "HEALTH"), ("entertainment", "ENTERTAINMENT"),
    ("space telescope", ""), ("business news in Chicago", ""), ("technology layoffs", ""), ("Tesla", ""),
])
def test_words_name_the_top_stories_a_section_or_a_topic(words: object, section: str) -> None:
    assert section_for(words) == section


def test_a_country_gets_its_own_english_edition_or_the_american_one() -> None:
    assert edition_for("US") == ("en-US", "US") and edition_for("gb") == ("en-GB", "GB")
    assert edition_for("IN") == ("en-IN", "IN") and edition_for("AU") == ("en-AU", "AU")
    for other in ("FR", "DE", "JP", "", "XX", None, 44):
        assert edition_for(other) == ("en-US", "US")
    for language, country in news_mod.EDITIONS.values():
        assert language == f"en-{country}"
    assert set(news_mod.SECTIONS.values()) | {"TOP"} == set(news_mod._SECTION_WORDS)


# ---------------------------------------------------------------------------
# News about a topic
# ---------------------------------------------------------------------------


async def test_a_topic_is_searched_on_bing_news() -> None:
    web = FakeNet().on(BING_NEWS, bing_feed(ROUTER, *MORE, EXPLAINER))
    got = await News(fetcher(web)).headlines("  llama.cpp   router ", now=NOW)
    assert got == NewsFeed(headlines=read_feed(bing_feed(ROUTER, *MORE, EXPLAINER), "bing-news"),
                           topic="llama.cpp router", section="", service="bing-news", edition="US")
    (request,) = web.requests  # (four headlines are enough: nobody else is asked)
    assert (request["host"], request["path"], request["method"]) == ("www.bing.com", "/news/search", "GET")
    assert request["query"] == {"q": "llama.cpp router", "format": "rss", "setlang": "en-US", "cc": "US",
                                "mkt": "en-US"}
    assert "rss+xml" in request["headers"]["Accept"] and request["max_bytes"] == news_mod.MAX_FEED_BYTES


async def test_the_users_country_picks_the_edition() -> None:
    web = FakeNet().on(BING_NEWS, bing_feed()).on(GOOGLE_NEWS, google_feed(TOP))
    news = News(fetcher(web))
    got = await news.headlines("rail strike", country="gb", now=NOW)
    assert (got.edition, got.service, got.topic) == ("GB", "google-news", "rail strike")
    assert bing(web)[0]["query"] == {"q": "rail strike", "format": "rss", "setlang": "en-GB", "cc": "GB",
                                     "mkt": "en-GB"}
    assert google(web)[0]["path"] == "/rss/search"
    assert google(web)[0]["query"] == {"q": "rail strike", "hl": "en-GB", "gl": "GB", "ceid": "GB:en"}
    assert (await news.headlines("rail strike", country="FR", now=NOW)).edition == "US"


async def test_a_search_puts_what_is_new_first_and_keeps_the_services_order_otherwise() -> None:
    def item(name: str, when: str) -> str:
        return bing_item(name, f"https://news.example.com/{name.lower().replace(' ', '-')}", when=when)

    web = FakeNet().on(BING_NEWS, bing_feed(
        item("Last month A", "Mon, 30 Nov 2026 08:00:00 GMT"), item("Old", "Tue, 01 Sep 2026 08:00:00 GMT"),
        item("Fresh A", "Sat, 19 Dec 2026 08:00:00 GMT"), item("No date", "not a date"),
        item("Last month B", "Tue, 15 Dec 2026 08:00:00 GMT"), item("Fresh B", "Sun, 20 Dec 2026 21:00:00 GMT"),
        item("Tomorrow's date", "Mon, 21 Dec 2026 08:00:00 GMT")))
    got = await News(fetcher(web)).headlines("anything", now=NOW)
    assert [h.title for h in got.headlines] == ["Fresh A", "Fresh B", "Tomorrow's date", "Last month A",
                                                "Last month B", "Old", "No date"]


async def test_no_more_headlines_than_asked_and_never_more_than_twelve() -> None:
    items = [bing_item(f"Story {i}", f"https://news.example.com/{i}") for i in range(30)]
    news = News(fetcher(FakeNet().on(BING_NEWS, bing_feed(*items))))
    assert [h.title for h in (await news.headlines("x", limit=3, now=NOW)).headlines] == ["Story 0", "Story 1",
                                                                                         "Story 2"]
    assert len((await news.headlines("x", now=NOW)).headlines) == 8
    assert len((await news.headlines("x", limit=99, now=NOW)).headlines) == news_mod.MAX_HEADLINES == 12
    assert len((await news.headlines("x", limit=0, now=NOW)).headlines) == 1


async def test_a_long_topic_is_cut() -> None:
    web = FakeNet().on(BING_NEWS, bing_feed(ROUTER))
    got = await News(fetcher(web)).headlines("word " * 100, now=NOW)
    assert len(got.topic) <= news_mod.MAX_TOPIC_CHARS and web.requests[0]["query"]["q"] == got.topic
    assert got.topic.startswith("word word") and not got.topic.endswith(" ")


async def test_when_bing_news_finds_nothing_google_news_is_searched() -> None:
    web = FakeNet().on(BING_NEWS, bing_feed()).on(GOOGLE_NEWS_SEARCH, google_feed(TOP, SECOND))
    got = await News(fetcher(web)).headlines("city budget", now=NOW)
    assert (got.service, got.topic, [h.title for h in got.headlines]) == (
        "google-news", "city budget", ["City council passes the budget", "Storm closes the coast road"])
    assert [r["host"] for r in web.requests] == ["www.bing.com", "news.google.com"]
    assert google(web)[0]["query"] == {"q": "city budget", "hl": "en-US", "gl": "US", "ceid": "US:en"}


async def test_a_topic_bing_news_has_little_about_is_topped_up_from_google_news() -> None:
    same = google_item("Router mode arrives in llama.cpp's SERVER", source="Example Times",
                       site="https://times.example.com", ident="CBMiSAME")
    web = FakeNet().on(BING_NEWS, bing_feed(ROUTER, EXPLAINER)).on(GOOGLE_NEWS_SEARCH, google_feed(TOP, same, SECOND))
    got = await News(fetcher(web)).headlines("llama.cpp router", now=NOW)
    # Bing's own come first (they have a line of text each), then what only Google has; a
    # headline both have stays once. After that the fresh ones go before last month's.
    assert [(h.title, h.direct) for h in got.headlines] == [
        ("Router mode arrives in llama.cpp’s server", True),
        ("City council passes the budget", False), ("Storm closes the coast road", False),
        ("What a model router does", True)]
    assert (got.service, got.also, got.topic) == ("bing-news", "google-news", "llama.cpp router")
    assert [r["host"] for r in web.requests] == ["www.bing.com", "news.google.com"]
    assert google(web)[0]["query"] == {"q": "llama.cpp router", "hl": "en-US", "gl": "US", "ceid": "US:en"}


@pytest.mark.parametrize("second", [(429, "Slow down"), (500, "Oops"), offline, None])
async def test_the_few_headlines_bing_news_has_stand_when_google_news_adds_nothing(second: Any) -> None:
    web = FakeNet().on(BING_NEWS, bing_feed(ROUTER, EXPLAINER))
    # (None: Google News answers, with nothing but a headline Bing has too.)
    web.on(GOOGLE_NEWS_SEARCH, second if second is not None else google_feed(
        google_item("What a model router does", source="Example Magazine", site="https://magazine.example.org")))
    got = await News(fetcher(web)).headlines("llama.cpp router", now=NOW)
    assert ([h.title for h in got.headlines], got.service, got.also) == (
        ["Router mode arrives in llama.cpp’s server", "What a model router does"], "bing-news", "")


@pytest.mark.parametrize("refusal", [(403, "Forbidden"), (429, "Slow down"), (500, "Oops"),
                                     b"<html>Sign in</html>", offline])
async def test_when_bing_news_does_not_answer_google_news_is_searched(refusal: Any) -> None:
    web = FakeNet().on(BING_NEWS, refusal).on(GOOGLE_NEWS_SEARCH, google_feed(TOP))
    got = await News(fetcher(web)).headlines("city budget", now=NOW)
    assert (got.service, len(got.headlines)) == ("google-news", 1)


async def test_when_neither_answers_the_failure_that_says_most_is_reported() -> None:
    # Both refuse: the second one's refusal.
    web = FakeNet().on(BING_NEWS, (500, "Oops")).on(GOOGLE_NEWS_SEARCH, (429, "Slow down"))
    with pytest.raises(LiveError) as caught:
        await News(fetcher(web)).headlines("city budget", now=NOW)
    assert (caught.value.kind, caught.value.service) == ("blocked", "google-news")
    # Bing refused, Google could not be reached: the PC is online, so the refusal is the news.
    web = FakeNet().on(BING_NEWS, (403, "Forbidden")).on(GOOGLE_NEWS_SEARCH, offline)
    with pytest.raises(LiveError) as caught:
        await News(fetcher(web)).headlines("city budget", now=NOW)
    assert (caught.value.kind, caught.value.service) == ("blocked", "bing-news")
    # Neither could be reached: offline.
    web = FakeNet().on(BING_NEWS, offline).on(GOOGLE_NEWS_SEARCH, offline)
    with pytest.raises(LiveError) as caught:
        await News(fetcher(web)).headlines("city budget", now=NOW)
    assert caught.value.kind == "offline"


async def test_when_bing_news_has_nothing_and_google_news_fails_the_answer_is_nothing_found() -> None:
    for failure in ((429, "Slow down"), offline, b"<html>Before you continue</html>"):
        web = FakeNet().on(BING_NEWS, bing_feed()).on(GOOGLE_NEWS_SEARCH, failure)
        got = await News(fetcher(web)).headlines("a word nobody wrote about", now=NOW)
        assert got == NewsFeed(headlines=[], topic="a word nobody wrote about", service="bing-news", edition="US")


async def test_both_have_nothing() -> None:
    web = FakeNet().on(BING_NEWS, bing_feed()).on(GOOGLE_NEWS_SEARCH, google_feed())
    got = await News(fetcher(web)).headlines("a word nobody wrote about", now=NOW)
    assert got == NewsFeed(headlines=[], topic="a word nobody wrote about", service="google-news", edition="US")


# ---------------------------------------------------------------------------
# The top stories and the sections
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("words", ["", "news", "top stories", "Headlines"])
async def test_the_top_stories_come_from_google_news_in_its_own_order(words: str) -> None:
    older_first = google_feed(google_item("The lead story", ident="CBMi1", when="Fri, 18 Dec 2026 08:00:00 GMT"),
                              google_item("A newer, smaller story", ident="CBMi2"))
    web = FakeNet().on(BING_NEWS, bing_feed(ROUTER)).on(GOOGLE_NEWS, older_first)
    got = await News(fetcher(web)).headlines(words, now=NOW)
    assert (got.service, got.topic, got.section, got.edition) == ("google-news", "", "", "US")
    assert [h.title for h in got.headlines] == ["The lead story", "A newer, smaller story"]
    (request,) = web.requests
    assert (request["host"], request["path"]) == ("news.google.com", "/rss")
    assert request["query"] == {"hl": "en-US", "gl": "US", "ceid": "US:en"}


async def test_a_section_has_its_own_feed() -> None:
    web = FakeNet().on(GOOGLE_NEWS, google_feed(TOP)).on(GOOGLE_NEWS_SECTION, google_feed(SECOND))
    news = News(fetcher(web))
    got = await news.headlines("Business news", country="CA", now=NOW)
    assert (got.section, got.topic, got.service, got.edition) == ("BUSINESS", "", "google-news", "CA")
    assert [h.title for h in got.headlines] == ["Storm closes the coast road"]
    assert web.requests[0]["path"] == "/rss/headlines/section/topic/BUSINESS"
    assert web.requests[0]["query"] == {"hl": "en-CA", "gl": "CA", "ceid": "CA:en"}
    assert (await news.headlines("tech", now=NOW)).section == "TECHNOLOGY"
    assert web.requests[-1]["path"] == "/rss/headlines/section/topic/TECHNOLOGY"


@pytest.mark.parametrize("answer", [(403, "Forbidden"), (500, "Oops"), b"<html>Before you continue</html>",
                                    google_feed()])
@pytest.mark.parametrize(("words", "asked"), [("", "top stories"), ("business", "business news"),
                                              ("world", "world news"), ("health news", "health news")])
async def test_when_google_news_has_no_stories_bing_news_is_asked_for_the_sections_words(
        answer: Any, words: str, asked: str) -> None:
    web = FakeNet().on(GOOGLE_NEWS, answer).on(BING_NEWS, bing_feed(ROUTER, EXPLAINER))
    got = await News(fetcher(web)).headlines(words, now=NOW)
    assert (got.service, got.topic, len(got.headlines)) == ("bing-news", "", 2)
    assert got.section == ("" if not words else news_mod.section_for(words))
    assert bing(web)[0]["query"]["q"] == asked
    # (Top stories keep the order they were given in, also when they came from the search.)
    assert [h.title for h in got.headlines] == ["Router mode arrives in llama.cpp’s server",
                                                "What a model router does"]


@pytest.mark.parametrize(("words", "asked", "section"), [("business", "business news", "BUSINESS"),
                                                        ("world news", "world news", "WORLD"),
                                                        ("Sports", "sports news", "SPORTS"), ("", "top stories", "")])
async def test_when_google_news_refuses_bing_news_own_page_of_the_section_answers(
        words: str, asked: str, section: str) -> None:
    """What a real PC showed: Google News turned the third question in a row away (429), and
    Bing News answered the section's words with its page of that section, not with a feed."""
    web = FakeNet().on(GOOGLE_NEWS, (429, "<html><title>Sorry...</title></html>")).on(BING_NEWS, SECTION_PAGE)
    got = await News(fetcher(web)).headlines(words, now=NOW)
    assert (got.service, got.section, got.topic, got.also) == ("bing-news", section, "", "")
    assert [h.title for h in got.headlines] == ["Markets close higher & calmer", "The port reopens after the storm",
                                                "An undated story"]  # (the page's order: these are top stories)
    assert got.headlines[0].when == "2026-12-20T21:22:00+00:00" and got.headlines[0].direct
    assert bing(web)[0]["query"] == {"q": asked, "format": "rss", "setlang": "en-US", "cc": "US", "mkt": "en-US"}


@pytest.mark.parametrize("words", ["", "headlines", "Top stories", "What's happening?"])
async def test_when_google_news_refuses_bing_news_home_page_gives_the_top_stories(words: str) -> None:
    """What a real PC showed: with Google News turning Oracle away, Bing News answered "top
    stories" with its home page, which is neither its feed nor a section's page."""
    web = FakeNet().on(GOOGLE_NEWS, (429, "<html><title>Sorry...</title></html>")).on(BING_NEWS, FRONT_PAGE)
    got = await News(fetcher(web)).headlines(words, now=NOW)
    assert (got.service, got.section, got.topic, got.also) == ("bing-news", "", "", "")
    assert [h.title for h in got.headlines] == ["City council passes the budget", "Storm closes the coast road",
                                                "The port reopens after the storm"]  # (the page's order)
    assert all(h.direct and h.when for h in got.headlines)
    assert got.headlines[2].snippet == "Ships were let in again on Sunday."
    assert bing(web)[0]["query"] == {"q": "top stories", "format": "rss", "setlang": "en-US", "cc": "US",
                                     "mkt": "en-US"}


async def test_while_google_news_rests_the_top_stories_keep_coming_from_bing_news_home_page() -> None:
    clock = LiveClock()
    web = FakeNet().on(GOOGLE_NEWS, (429, "Sorry...")).on(BING_NEWS, FRONT_PAGE)
    news = News(fetcher(web, clock))
    assert len((await news.headlines("business", now=NOW)).headlines) == 3
    clock.t += 20 * 60  # (Google News is still resting; the answer of five minutes ago is forgotten)
    got = await news.headlines("", now=NOW)
    assert (got.service, len(got.headlines)) == ("bing-news", 3)
    assert len(google(web)) == 1 and [request["query"]["q"] for request in bing(web)] == ["business news",
                                                                                          "top stories"]


async def test_while_google_news_rests_every_section_comes_from_bing_news() -> None:
    web = FakeNet().on(GOOGLE_NEWS, (429, "Sorry...")).on(BING_NEWS, SECTION_PAGE)
    news = News(fetcher(web))
    assert (await news.headlines("business", now=NOW)).service == "bing-news"
    assert (await news.headlines("sports", now=NOW)).service == "bing-news"
    assert (await news.headlines("", now=NOW)).service == "bing-news"
    assert len(google(web)) == 1  # (after its refusal it is left alone)
    assert [request["query"]["q"] for request in bing(web)] == ["business news", "sports news", "top stories"]


async def test_a_topic_bing_news_answers_with_its_page_is_read_from_the_page() -> None:
    """A topic that Bing News takes for one of its sections ("politics") gets the page too."""
    web = FakeNet().on(BING_NEWS, bing_page(MARKETS, PORT, *(
        bing_card(f"Story {n}", f"https://news.example.com/{n}", age=f"{n}h") for n in (3, 4))))
    got = await News(fetcher(web)).headlines("politics", now=NOW)
    assert (got.service, got.topic, len(got.headlines)) == ("bing-news", "politics", 4) and google(web) == []


async def test_without_the_internet_nobody_else_is_asked_for_the_top_stories() -> None:
    web = FakeNet().on(GOOGLE_NEWS, offline).on(BING_NEWS, bing_feed(ROUTER))
    with pytest.raises(LiveError) as caught:
        await News(fetcher(web)).headlines("", now=NOW)
    assert caught.value.kind == "offline" and bing(web) == []


@pytest.mark.parametrize("second", [(403, "Forbidden"), offline, bing_feed()])
async def test_when_neither_has_top_stories_google_news_failure_is_reported(second: Any) -> None:
    web = FakeNet().on(GOOGLE_NEWS, (429, "Slow down")).on(BING_NEWS, second)
    with pytest.raises(LiveError) as caught:
        await News(fetcher(web)).headlines("", now=NOW)
    assert (caught.value.kind, caught.value.service) == ("blocked", "google-news")


async def test_two_empty_answers_are_no_top_stories_and_no_failure() -> None:
    web = FakeNet().on(GOOGLE_NEWS, google_feed()).on(BING_NEWS, bing_feed())
    got = await News(fetcher(web)).headlines("sports", now=NOW)
    assert got == NewsFeed(headlines=[], topic="", section="SPORTS", service="google-news", edition="US")


# ---------------------------------------------------------------------------
# Manners
# ---------------------------------------------------------------------------


async def test_the_same_question_is_not_asked_twice_within_five_minutes() -> None:
    clock = LiveClock()
    web = FakeNet().on(BING_NEWS, bing_feed(ROUTER, EXPLAINER, *MORE)).on(GOOGLE_NEWS, google_feed(TOP))
    news = News(fetcher(web, clock))
    for _ in range(3):
        await news.headlines("llama.cpp", now=NOW)
        await news.headlines("", now=NOW)
    assert len(web.requests) == 2
    await news.headlines("another topic", now=NOW)
    assert len(web.requests) == 3
    clock.t += news_mod.NEWS_TTL + 1
    await news.headlines("llama.cpp", now=NOW)
    await news.headlines("", now=NOW)
    assert len(web.requests) == 5


async def test_what_was_asked_is_not_written_to_the_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    web = FakeNet().on(BING_NEWS, (403, "Forbidden")).on(GOOGLE_NEWS_SEARCH, (500, "Oops"))
    with pytest.raises(LiveError):
        await News(fetcher(web)).headlines("a very private question", now=NOW)
    assert "private" not in caplog.text
