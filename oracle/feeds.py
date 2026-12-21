"""Reading an RSS feed: the items of a feed made for news readers, as plain values.

Two parts of Oracle read such feeds: the headlines of ``oracle.live.news`` and the last resort
of the web search (``oracle.websearch.BingNews``). Both get the same careful reading here:

* a document that declares a DOCTYPE or an entity is not read at all (a feed has neither; the
  tricks that make a parser fetch files or grow without end need one), and neither is one in
  an encoding that could hide such a declaration from that check (UTF-16, UTF-32),
* nothing but the text of an item's direct children is taken, and
* an address counts only when it is an ordinary one on the web.

What comes out is outside text: whoever puts it into a prompt defangs and wraps it.

Dependency rule: this module imports the standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

__all__ = ["MAX_FEED_BYTES", "FeedItem", "bing_target", "read_rss", "web_address"]

MAX_FEED_BYTES = 2_000_000
MAX_ITEMS = 200
MAX_ADDRESS = 2000


@dataclass(frozen=True)
class FeedItem:
    """One ``<item>`` of a feed, as it was written (nothing shortened, nothing cleaned)."""

    title: str = ""
    link: str = ""
    description: str = ""
    published: str = ""  # the text of <pubDate>
    source: str = ""  # the text of <source>: who published it
    source_url: str = ""  # the url attribute of <source>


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
