"""Reading an RSS feed (``oracle.feeds``): what is taken from a feed, and what is never read."""

from __future__ import annotations

import pytest

from oracle.feeds import MAX_FEED_BYTES, MAX_ITEMS, FeedItem, bing_target, read_rss, web_address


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
