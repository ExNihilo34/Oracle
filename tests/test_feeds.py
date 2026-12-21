"""Reading an RSS feed (``oracle.feeds``): what is taken from a feed, and what is never read; and
the page Bing News sends in place of its feed."""

from __future__ import annotations

import pytest

from oracle.feeds import MAX_FEED_BYTES, MAX_ITEMS, FeedItem, bing_target, read_bing_page, read_rss, web_address
from tests.fakes_live import bing_card, bing_page


def feed(items: str, *, head: str = '<?xml version="1.0" encoding="utf-8"?>') -> bytes:
    return (f'{head}<rss version="2.0" xmlns:News="https://www.bing.com/news"><channel><title>Feed</title>'
            f"<link>https://feeds.example.org/</link>{items}</channel></rss>").encode()


# ---------------------------------------------------------------------------
# read_rss
# ---------------------------------------------------------------------------


def test_the_items_come_in_the_feeds_order_as_they_were_written() -> None:
    got = read_rss(feed(
        "<item><title>First  story</title><link> https://news.example.com/1 </link>"
        "<description>A line &amp; more.</description><pubDate>Sun, 20 Dec 2026 12:27:00 GMT</pubDate>"
        '<source url="https://news.example.com">Example News</source></item>'
        "<item><title>Second story</title><link>https://magazine.example.org/2</link></item>"))
    assert got == [
        FeedItem(title="First  story", link="https://news.example.com/1", description="A line & more.",
                 published="Sun, 20 Dec 2026 12:27:00 GMT", source="Example News",
                 source_url="https://news.example.com"),
        FeedItem(title="Second story", link="https://magazine.example.org/2"),
    ]


def test_a_child_counts_by_its_own_name_whatever_its_namespace() -> None:
    got = read_rss(feed("<item><title>Story</title><link>https://news.example.com/1</link>"
                        "<News:Source>Example News</News:Source><News:Image>http://img.example.com/x</News:Image>"
                        "</item>"))
    assert got == [FeedItem(title="Story", link="https://news.example.com/1", source="Example News")]


def test_of_two_children_with_one_name_the_first_counts() -> None:
    got = read_rss(feed("<item><title>The real title</title><title>A second title</title>"
                        "<link>https://news.example.com/1</link><link>https://elsewhere.example.com/</link></item>"))
    assert (got[0].title, got[0].link) == ("The real title", "https://news.example.com/1")


def test_only_the_text_of_an_items_own_children_is_taken() -> None:
    got = read_rss(feed("<item><title>Story <b>with markup</b> inside</title>"
                        "<description><![CDATA[<p>Kept as <i>written</i></p>]]></description>"
                        "<link>https://news.example.com/1</link>"
                        "<enclosure><title>Not the item's title</title></enclosure></item>"))
    assert got == [FeedItem(title="Story ", link="https://news.example.com/1",
                            description="<p>Kept as <i>written</i></p>")]


def test_an_item_with_nothing_in_it_is_an_empty_item() -> None:
    assert read_rss(feed("<item></item><item><title/></item>")) == [FeedItem(), FeedItem()]
    assert read_rss(feed("")) == []


def test_a_feed_longer_than_the_limit_of_items_is_read_up_to_it() -> None:
    items = "".join(f"<item><title>Story {i}</title></item>" for i in range(MAX_ITEMS + 25))
    got = read_rss(feed(items))
    assert len(got) == MAX_ITEMS and got[-1].title == f"Story {MAX_ITEMS - 1}"


@pytest.mark.parametrize("body", [
    feed("<item><title>x</title></item>", head='<?xml version="1.0"?><!DOCTYPE rss SYSTEM "http://example.org/x.dtd">'),
    feed("<item><title>x</title></item>", head='<?xml version="1.0"?><!doctype rss>'),
    # A document that would grow without end, were its entities read.
    b'<?xml version="1.0"?>' + b" " * 5000 + b'<!DOCTYPE rss [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
    b"<rss><channel><item><title>&b;</title></item></channel></rss>",
    # One that would read a file of this computer.
    b'<?xml version="1.0"?>' + b" " * 5000 + b'<!DOCTYPE rss [<!ENTITY f SYSTEM "file:///etc/hostname">]>'
    b"<rss><channel><item><title>&f;</title></item></channel></rss>",
    feed("<item><title>x</title></item>").decode().encode("utf-16"),
    feed("<item><title>x</title></item>").decode().encode("utf-32"),
    b"<rss><channel><item><title>a\x00b</title></item></channel></rss>",
    b"<html><body>Sign in to continue</body></html>",
    b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>x</title></entry></feed>',
    b"<rss><channel><item><title>never closed",
    b"",
    b"not XML at all",
])
def test_what_is_no_feed_is_not_read(body: bytes) -> None:
    with pytest.raises(ValueError, match="not a feed"):
        read_rss(body)


def test_a_body_that_is_too_long_or_no_bytes_is_not_read() -> None:
    with pytest.raises(ValueError, match="too long"):
        read_rss(b"<rss>" + b" " * MAX_FEED_BYTES + b"</rss>")
    with pytest.raises(ValueError, match="too long"):
        read_rss("<rss></rss>")  # type: ignore[arg-type]
    assert read_rss(bytearray(feed("<item><title>x</title></item>"))) == [FeedItem(title="x")]


# ---------------------------------------------------------------------------
# web_address
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("url", ["https://news.example.com/2026/story?ref=feed#top", "http://example.org",
                                 "HTTPS://News.Example.COM/x"])
def test_an_ordinary_address_on_the_web_counts(url: str) -> None:
    assert web_address(url) == url
    assert web_address(f"  {url}\n") == url


@pytest.mark.parametrize("url", [
    "", "   ", "news.example.com/story", "/relative/story", "ftp://files.example.com/x", "javascript:alert(1)",
    "mailto:alex@example.org", "file:///etc/hostname", "data:text/html,<p>x</p>", "https://", "https:///story",
    "http://localhost/admin", "http://intranet/x", "http://[::1", "https://example.org/" + "x" * 2000,
    None, 7, b"https://example.org/", ["https://example.org/"],
])
def test_anything_else_is_no_address(url: object) -> None:
    assert web_address(url) == ""


# ---------------------------------------------------------------------------
# bing_target
# ---------------------------------------------------------------------------


def test_the_articles_own_address_comes_out_of_bings_click_address() -> None:
    click = ("http://www.bing.com/news/apiclick.aspx?ref=FexRss&aid=&tid=0123456789abcdef"
             "&url=https%3a%2f%2fnews.example.com%2f2026%2frouter-mode%3fref%3dfeed%26page%3d2&c=1234567890&mkt=en-us")
    assert bing_target(click) == "https://news.example.com/2026/router-mode?ref=feed&page=2"
    assert bing_target("  " + click.replace("www.bing.com", "WWW.Bing.com") + " ") == \
        "https://news.example.com/2026/router-mode?ref=feed&page=2"
    assert bing_target("https://bing.com/news/apiclick.aspx?url=http%3A%2F%2Fmagazine.example.org%2Fa") == \
        "http://magazine.example.org/a"


def test_a_link_that_already_is_the_articles_stays() -> None:
    assert bing_target("https://blog.example.io/switching-models?url=https%3a%2f%2fother.example.com") == \
        "https://blog.example.io/switching-models?url=https%3a%2f%2fother.example.com"
    # A name that only ends like Bing's is somebody else's site.
    assert bing_target("https://notbing.com/story") == "https://notbing.com/story"


@pytest.mark.parametrize("link", [
    "http://www.bing.com/news/apiclick.aspx?ref=FexRss&aid=&tid=0123456789abcdef",  # no article inside
    "http://www.bing.com/news/apiclick.aspx?url=",
    "http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fwww.bing.com%2fnews%2fsearch%3fq%3dx",  # Bing itself
    "http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fcn.bing.com%2f",
    "http://www.bing.com/news/apiclick.aspx?url=javascript%3aalert(1)",
    "http://www.bing.com/news/apiclick.aspx?url=%2fnews%2frelative",
    "http://www.bing.com/news/apiclick.aspx?url=http%3a%2f%2flocalhost%2fadmin",
    "/news/apiclick.aspx?ref=FexRss",  # no host at all
    "ftp://files.example.com/story", "http://[::1", "", None, 7,
])
def test_a_link_that_holds_no_article_gives_nothing(link: object) -> None:
    assert bing_target(link) == ""


# ---------------------------------------------------------------------------
# read_bing_page
# ---------------------------------------------------------------------------


def test_bings_own_page_gives_each_article_with_its_address_its_publisher_and_its_age() -> None:
    page = bing_page(bing_card("Markets close higher & calmer", "https://news.example.com/2026/markets?a=1&b=2",
                               source="Example News & Views", age="38m"),
                     bing_card("A “quoted” headline", "https://magazine.example.org/quoted", source="Example Magazine"),
                     bing_card("No age on this one", "https://blog.example.io/undated", source="", age=""))
    assert read_bing_page(page) == [
        FeedItem(title="Markets close higher & calmer", link="https://news.example.com/2026/markets?a=1&b=2",
                 source="Example News & Views", age_minutes=38),
        FeedItem(title="A “quoted” headline", link="https://magazine.example.org/quoted", source="Example Magazine",
                 age_minutes=15 * 60),
        FeedItem(title="No age on this one", link="https://blog.example.io/undated"),
    ]
    # (A feed is not such a page, and such a page is not a feed.)
    with pytest.raises(ValueError, match="not a feed"):
        read_rss(page)
    with pytest.raises(ValueError, match="not a news page"):
        read_bing_page(feed("<item><title>x</title></item>"))


@pytest.mark.parametrize(("label", "minutes"), [
    ("5m", 5), ("38m", 38), ("1h", 60), ("15h", 900), ("2d", 2880), ("15 h", 900),
    ("", -1), ("yesterday", -1), ("15 hours ago", -1), ("h", -1), ("1234h", -1), ("3w", -1), ("-2h", -1),
])
def test_an_age_is_minutes_hours_or_days_or_not_said(label: str, minutes: int) -> None:
    (item,) = read_bing_page(bing_page(bing_card("A story", "https://news.example.com/a", age=label)))
    assert item.age_minutes == minutes


def test_a_label_after_a_card_is_not_the_age_of_that_card() -> None:
    """The cards of other kinds that follow the articles carry labels too ("3d"): an article
    without an age of its own does not take one of theirs."""
    (item,) = read_bing_page(bing_page(bing_card("A story", "https://news.example.com/a", age="")))
    assert item.age_minutes == -1


def test_only_a_card_with_an_address_and_a_headline_is_an_article() -> None:
    real = bing_card("A story", "https://news.example.com/a", age="2h")
    page = bing_page(real,
                     '<div class="news-card newsitem" data-url="" data-title="No address">x</div>',
                     '<div class="news-card newsitem" data-url="https://news.example.com/b" data-title="">x</div>',
                     '<div class="promo-card" data-url="https://ads.example.com/c" data-title="Not a news card">x</div>',
                     '<a class="news-card" data-url="https://news.example.com/d" data-title="Not a div">x</a>')
    assert [item.title for item in read_bing_page(page)] == ["A story"]


def test_bings_page_is_read_up_to_the_limit_of_articles() -> None:
    page = bing_page(*(bing_card(f"Story {n}", f"https://news.example.com/{n}") for n in range(MAX_ITEMS + 5)))
    got = read_bing_page(page)
    assert len(got) == MAX_ITEMS and got[-1].title == f"Story {MAX_ITEMS - 1}"


@pytest.mark.parametrize("body", [
    b"", b"<html><body>Sign in to continue</body></html>", b"{}", bing_page(),
    b'<div class="news-card newsitem">a card that carries nothing</div>',
])
def test_a_page_without_articles_is_not_read(body: bytes) -> None:
    with pytest.raises(ValueError, match="not a news page"):
        read_bing_page(body)


def test_a_page_that_is_too_long_or_no_bytes_is_not_read() -> None:
    with pytest.raises(ValueError, match="too long"):
        read_bing_page(bing_page(bing_card("A story", "https://news.example.com/a")) + b" " * MAX_FEED_BYTES)
    with pytest.raises(ValueError, match="too long"):
        read_bing_page("<div></div>")  # type: ignore[arg-type]
    assert len(read_bing_page(bytearray(bing_page(bing_card("A story", "https://news.example.com/a"))))) == 1


def test_a_broken_page_gives_what_could_be_read() -> None:
    """The reader never fails on bad markup: a page cut in the middle gives the articles before the cut."""
    whole = bing_page(bing_card("First", "https://news.example.com/1"), bing_card("Second", "https://news.example.com/2"))
    cut = whole[: whole.index(b"Second") + 3]
    assert [item.title for item in read_bing_page(cut)] == ["First"]
