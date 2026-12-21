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
the request said about a feed (seen on a real PC, December 2026). ``read_bing_page`` reads the
same three things out of that page's cards: the headline, the article's address and who
published it, and how old the page says the article is.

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
    """The news cards of Bing News' page. A card is an element that carries the article's
    address, its headline and its publisher as attributes; the article's age is a label on a
    ``<span>`` inside it."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[dict[str, str]] = []
        self._open = 0  # <div>s open inside the card being read, the card itself included

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        named = {name: value or "" for name, value in attrs}
        if tag == "div":
            if (named.get("data-url") and named.get("data-title") and "news-card" in named.get("class", "").split()
                    and len(self.cards) < MAX_ITEMS):
                self.cards.append({"title": named["data-title"], "link": named["data-url"],
                                   "source": named.get("data-author", ""), "age": ""})
                self._open = 1
            elif self._open:
                self._open += 1
        elif tag == "span" and self._open and not self.cards[-1]["age"]:
            label = named.get("aria-label", "").strip()
            if _AGE.fullmatch(label):
                self.cards[-1]["age"] = label

    def handle_endtag(self, tag: str) -> None:
        if tag == "div" and self._open:
            self._open -= 1


def read_bing_page(body: bytes) -> list[FeedItem]:
    """The articles on Bing News' own page, in its order (at most ``MAX_ITEMS``): what it sends
    instead of its feed when the words name one of its sections (see the module's text). Raises
    ``ValueError`` when the body is too long or holds no such article."""
    if not isinstance(body, (bytes, bytearray)) or len(body) > MAX_FEED_BYTES:
        raise ValueError("too long")
    text = bytes(body).decode("utf-8", "replace")
    if "news-card" not in text:
        raise ValueError("not a news page")
    reader = _BingCards()
    reader.feed(text)
    reader.close()
    out: list[FeedItem] = []
    for card in reader.cards:
        age = _AGE.fullmatch(card["age"])
        out.append(FeedItem(title=card["title"], link=card["link"].strip(), source=card["source"],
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
