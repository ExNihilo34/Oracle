"""Reading an RSS feed: the items of a feed made for news readers, as plain values.

Two parts of Oracle read such feeds: the headlines of ``oracle.live.news`` and the last resort
of the web search (``oracle.websearch.BingNews``). Both get the same careful reading here:

* a document that declares a DOCTYPE or an entity is not read at all (a feed has neither; the
  tricks that make a parser fetch files or grow without end need one), and neither is one in
  an encoding that could hide such a declaration from that check (UTF-16, UTF-32),
* nothing but the text of an item's direct children is taken, and
* an address counts only when it is an ordinary one on the web.

Bing News does not always send its feed: asked for words that name one of its own sections
("business news", "world news", "sports news"), it sends that section's page instead, whatever
the request said about a feed, and asked for "top stories" or "headlines" it sends its home
page (both seen on a real PC, December 2026). ``read_bing_page`` reads the same things out of
either page's cards: the headline, the article's address and who published it, and how old the
page says the article is.

What comes out is outside text: whoever puts it into a prompt defangs and wraps it.

Dependency rule: this module imports the standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

__all__ = ["MAX_FEED_BYTES", "FeedItem", "bing_target", "read_bing_page", "read_rss", "web_address"]

MAX_FEED_BYTES = 2_000_000
MAX_ITEMS = 200
MAX_ADDRESS = 2000
# How old Bing News' page says an article is: "38m", "15h", "2d".
_AGE = re.compile(r"(\d{1,3}) ?([mhd])")
_AGE_MINUTES = {"m": 1, "h": 60, "d": 24 * 60}
# The same inside a line of the home page's card ("\u00b7 1h", after the publisher's name).
_AGE_IN_LINE = re.compile(r"(?<![\w.,:])(\d{1,3}) ?([mhd])(?!\w)")
# The classes that mark an article's card on the two kinds of page (see ``_BingCards``).
_SECTION_CARD = "news-card"
_HOME_CARD = "news_fbwcard"


@dataclass(frozen=True)
class FeedItem:
    """One ``<item>`` of a feed, as it was written (nothing shortened, nothing cleaned)."""

    title: str = ""
    link: str = ""
    description: str = ""
    published: str = ""  # the text of <pubDate>
    source: str = ""  # the text of <source>: who published it
    source_url: str = ""  # the url attribute of <source>
    age_minutes: int = -1  # Bing News' page only (it gives an age, not a date); -1: not said


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def read_rss(body: bytes) -> list[FeedItem]:
    """The items of an RSS document, in its order (at most ``MAX_ITEMS``). Raises ``ValueError``
    when the body is too long, declares a DOCTYPE or an entity, holds a NUL byte, or is not RSS."""
    if not isinstance(body, (bytes, bytearray)) or len(body) > MAX_FEED_BYTES:
        raise ValueError("too long")
    low = bytes(body).lower()
    if b"\x00" in low or b"<!doctype" in low[:4000] or b"<!entity" in low:
        raise ValueError("not a feed")  # (a NUL byte: UTF-16 or UTF-32, where the two checks would see nothing)
    try:
        root = ElementTree.fromstring(bytes(body))
    except ElementTree.ParseError:
        raise ValueError("not a feed") from None
    if _local(root.tag) != "rss":
        raise ValueError("not a feed")
    out: list[FeedItem] = []
    for item in root.iter("item"):
        fields: dict[str, str] = {}
        source_url = ""
        for child in item:
            name = _local(child.tag)
            if name == "source" and child.get("url"):
                source_url = child.get("url") or ""
            if name not in fields:
                fields[name] = child.text or ""
        out.append(FeedItem(title=fields.get("title", ""), link=fields.get("link", "").strip(),
                            description=fields.get("description", ""), published=fields.get("pubdate", ""),
                            source=fields.get("source", ""), source_url=source_url))
        if len(out) >= MAX_ITEMS:
            break
    return out


class _BingCards(HTMLParser):
    """The news cards of Bing News' pages. Two kinds have been seen:

    * on a section's page a card is a ``<div class="news-card">`` that carries the article's
      address, its headline and its publisher as attributes; the article's age is a label on a
      ``<span>`` inside it;
    * on the home page (what "top stories" gets) a card is a link, ``<a class="news_fbwcard">``,
      to the article itself. Inside it the headline is the title of a ``<div class="news_title">``,
      the publisher the title of a ``<cite>``, the age the end of a line in a
      ``<span class="b_secondaryText">`` and, on some cards, a sentence of the article the title
      of a ``<div class="news_snpt">``.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[dict[str, str]] = []
        self._open = 0  # <div>s open inside the section card being read, the card itself included
        self._link: dict[str, str] | None = None  # the home page's card being read
        self._text = ""  # which of its fields the text now passing belongs to ("": none)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        named = {name: value or "" for name, value in attrs}
        classes = named.get("class", "").split()
        if self._link is not None and tag == "a":
            self._close_link()  # (a link can't hold a link: the card's own end was left out)
        if self._link is not None:
            self._in_link(tag, named, classes)
        elif tag == "a":
            if _HOME_CARD in classes and named.get("href") and not self._open and len(self.cards) < MAX_ITEMS:
                self._link = {"title": "", "link": named["href"], "source": "", "age": "", "description": ""}
                self._text = ""
        elif tag == "div":
            if (named.get("data-url") and named.get("data-title") and _SECTION_CARD in classes
                    and len(self.cards) < MAX_ITEMS):
                self.cards.append({"title": named["data-title"], "link": named["data-url"],
                                   "source": named.get("data-author", ""), "age": "", "description": ""})
                self._open = 1
            elif self._open:
                self._open += 1
        elif tag == "span" and self._open and not self.cards[-1]["age"]:
            label = named.get("aria-label", "").strip()
            if _AGE.fullmatch(label):
                self.cards[-1]["age"] = label

    def _in_link(self, tag: str, named: dict[str, str], classes: list[str]) -> None:
        card = self._link
        assert card is not None
        self._text = ""
        if tag == "div" and "news_title" in classes and not card["title"]:
            card["title"] = named.get("title", "").strip()
            self._text = "" if card["title"] else "title"
        elif tag == "div" and "news_snpt" in classes and not card["description"]:
            card["description"] = named.get("title", "").strip()
            self._text = "" if card["description"] else "description"
        elif tag == "cite" and not card["source"]:
            card["source"] = named.get("title", "").strip()
        elif tag == "span" and "na_footer_name" in classes and not card["source"]:
            self._text = "source"
        elif tag == "span" and "b_secondaryText" in classes and not card["age"]:
            self._text = "age"

    def handle_data(self, data: str) -> None:
        if self._link is not None and self._text and len(self._link[self._text]) < 1000:
            self._link[self._text] += data

    def _close_link(self) -> None:
        card, self._link, self._text = self._link, None, ""
        if card is None:
            return
        age = _AGE_IN_LINE.search(card["age"])
        card["age"] = f"{age.group(1)}{age.group(2)}" if age else ""
        card["title"] = " ".join(card["title"].split())
        if card["title"] and len(self.cards) < MAX_ITEMS:
            self.cards.append(card)

    def handle_endtag(self, tag: str) -> None:
        if self._link is not None:
            self._text = ""
            if tag == "a":
                self._close_link()
        elif tag == "div" and self._open:
            self._open -= 1

    def close(self) -> None:
        super().close()
        self._close_link()  # (a page cut off inside a card: what the card had is kept)


def read_bing_page(body: bytes) -> list[FeedItem]:
    """The articles on one of Bing News' own pages, in its order (at most ``MAX_ITEMS``): what
    it sends instead of its feed when the words name one of its sections, or mean its front page
    (see the module's text). Raises ``ValueError`` when the body is too long or holds no such
    article."""
    if not isinstance(body, (bytes, bytearray)) or len(body) > MAX_FEED_BYTES:
        raise ValueError("too long")
    text = bytes(body).decode("utf-8", "replace")
    if _SECTION_CARD not in text and _HOME_CARD not in text:
        raise ValueError("not a news page")
    reader = _BingCards()
    reader.feed(text)
    reader.close()
    out: list[FeedItem] = []
    for card in reader.cards:
        age = _AGE.fullmatch(card["age"])
        out.append(FeedItem(title=card["title"], link=card["link"].strip(), source=card["source"].strip(),
                            description=card["description"],
                            age_minutes=int(age.group(1)) * _AGE_MINUTES[age.group(2)] if age else -1))
    if not out:
        raise ValueError("not a news page")
    return out


def web_address(url: object) -> str:
    """The address when it is an ordinary one on the web (http or https, a host with a dot, not
    absurdly long), else ""."""
    if not isinstance(url, str) or len(url) > MAX_ADDRESS:
        return ""
    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname or "." not in parts.hostname:
        return ""
    return url


def _is_bing(host: str) -> bool:
    host = host.lower()
    return host == "bing.com" or host.endswith(".bing.com")


def bing_target(link: object) -> str:
    """The article's own address out of the click address Bing News puts into its feed
    (``https://www.bing.com/news/apiclick.aspx?...&url=<the article>``); the link itself when it
    already is the article's; "" when it holds none."""
    if not isinstance(link, str):
        return ""
    try:
        parts = urlsplit(link.strip())
        target = parse_qs(parts.query).get("url", [""])[0]
    except ValueError:
        return ""
    if parts.hostname and not _is_bing(parts.hostname):
        return web_address(link)
    target = web_address(target)
    host = (urlsplit(target).hostname or "") if target else ""
    return target if host and not _is_bing(host) else ""
