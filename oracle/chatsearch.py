"""Searching earlier chats by the words in them (Oracle 2.6).

Two readers use it: the model's ``search_chats`` tool (``oracle.tools.own``), so a reply can
look up what was said in another conversation, and the chat list's search box, which until 2.6
only looked at titles.

* ``ChatTexts`` keeps the searchable text of each chat (the words of its title and of every
  message a person or a model wrote) in memory, read from the chat's file the first time it is
  needed and again when the chat changed. Reading happens in the caller's worker thread. It
  keeps as many chats as a search looks through (so the second search reads no file), up to
  ``KEEP_CHARS`` of text; beyond that the chats searched longest ago are read again.
* ``search`` ranks messages: one that holds more of the query's words comes first, then the
  newer one. Words are matched the way project files are (``oracle.textindex.tokens``: lower
  case, no accents, plurals folded), so this is keyword search: a question that shares no word
  with the chat finds nothing.

What is never searched: thinking text, tool steps, pictures, and replies still being written.

Dependency rule: this module imports only the standard library and ``oracle.textindex``.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from oracle.textindex import tokens

__all__ = ["ChatTexts", "Hit", "MAX_QUERY_CHARS", "search", "snippet"]

MAX_QUERY_CHARS = 200  # a longer query is cut
MAX_QUERY_TERMS = 12
MAX_MESSAGE_CHARS = 20_000  # of one message: what is looked at (a pasted book is not searched to its end)
KEEP_CHATS = 600  # chats whose text stays in memory (more when one search looks through more, see room_for)
MAX_KEEP_CHATS = 50_000
KEEP_CHARS = 30_000_000  # ... and the characters of text they may have together (roughly 150 MB of memory)
PER_CHAT = 2  # hits one chat may give
SNIPPET_CHARS = 280


@dataclass(frozen=True)
class Hit:
    """One message that matches."""

    chat_id: str
    title: str
    updated_at: str  # the chat's
    message_id: str
    role: str  # "user" | "assistant"
    created_at: str  # the message's
    text: str  # the message's text (cut at MAX_MESSAGE_CHARS)
    matched: int  # how many of the query's words the message (or the chat's title) holds
    in_title: bool = False  # the title alone matched; ``text`` is then the chat's preview


@dataclass
class _Entry:
    stamp: str  # what the chat's summary said when it was read (see ``search``)
    title_terms: frozenset[str]
    messages: list[tuple[str, str, str, str, frozenset[str]]] = field(default_factory=list)
    # (message id, role, createdAt, text, terms)
    size: int = 0  # characters of text, for the limit KEEP_CHARS


def _mark(summary: Mapping[str, Any]) -> str:
    """What tells that a chat changed: every way of changing one moves at least one of these."""
    return "|".join(str(summary.get(key) or "") for key in ("updatedAt", "messages", "title", "preview"))


def _as_summary_says(chat: Mapping[str, Any], summary: Mapping[str, Any]) -> bool:
    """False when the chat's file is not yet what its summary describes. A chat's summary
    changes a moment before its file is written; text read in that moment is the old text and
    must not be kept under the new mark."""
    if str(chat.get("updatedAt") or "") != str(summary.get("updatedAt") or ""):
        return False
    if "title" in summary and str(chat.get("title") or "") != str(summary.get("title") or ""):
        return False
    count = summary.get("messages")
    return not isinstance(count, int) or len(chat.get("messages") or ()) == count


def _message_rows(chat: Mapping[str, Any]) -> list[tuple[str, str, str, str, frozenset[str]]]:
    rows = []
    for msg in chat.get("messages") or ():
        if not isinstance(msg, dict) or msg.get("pending") or msg.get("role") not in ("user", "assistant"):
            continue
        text = msg.get("content") if isinstance(msg.get("content"), str) else ""
        text = text.strip()[:MAX_MESSAGE_CHARS]
        if not text:
            continue
        rows.append((str(msg.get("id") or ""), msg["role"], str(msg.get("createdAt") or ""), text,
                     frozenset(tokens(text))))
    return rows


class ChatTexts:
    """The searchable text of chats, kept in memory (see the module's text).

    ``load(chat_id)`` returns the chat (a dict with ``title`` and ``messages``) and may be called
    from any thread; it raises when the chat is gone. ``get`` is called in a worker thread."""

    def __init__(self, load: Callable[[str], Mapping[str, Any]], keep: int = KEEP_CHATS,
                 keep_chars: int = KEEP_CHARS) -> None:
        self._load = load
        self._keep = max(1, keep)
        self._keep_chars = max(1, keep_chars)
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, _Entry] = OrderedDict()
        self._chars = 0

    def room_for(self, chats: int) -> None:
        """A search is about to look through this many chats: keep at least as many, so that the
        next search finds them all in memory. (With a fixed number, a search through more chats
        than that would push out, chat by chat, exactly what the next search needs first, and
        every search would read every file again.) ``KEEP_CHARS`` still limits the memory."""
        with self._lock:
            self._keep = max(self._keep, min(chats, MAX_KEEP_CHATS))

    def get(self, chat_id: str, summary: Mapping[str, Any]) -> _Entry | None:
        """The text of a chat as it is while its summary is ``summary`` (None: it can't be read)."""
        stamp = _mark(summary)
        with self._lock:
            entry = self._entries.get(chat_id)
            if entry is not None and entry.stamp == stamp:
                self._entries.move_to_end(chat_id)
                return entry
        try:
            chat = self._load(chat_id)
        except Exception:  # noqa: BLE001 - deleted this moment, or a damaged file: not searched
            self.forget(chat_id)
            return None
        rows = _message_rows(chat)
        entry = _Entry(stamp, frozenset(tokens(str(chat.get("title") or ""))), rows,
                       size=sum(len(row[3]) for row in rows) + 200 * len(rows) + 200)
        if not _as_summary_says(chat, summary):
            return entry  # (the file is a moment behind: used for this search, read again for the next)
        with self._lock:
            old = self._entries.pop(chat_id, None)
            self._chars += entry.size - (old.size if old is not None else 0)
            self._entries[chat_id] = entry
            while len(self._entries) > 1 and (len(self._entries) > self._keep or self._chars > self._keep_chars):
                _, gone = self._entries.popitem(last=False)
                self._chars -= gone.size
        return entry

    def forget(self, chat_id: str) -> None:
        """This chat was deleted (any thread): its text leaves the memory."""
        with self._lock:
            gone = self._entries.pop(chat_id, None)
            if gone is not None:
                self._chars -= gone.size

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


def query_terms(query: Any) -> list[str]:
    """The distinct search terms of a query, in order (at most MAX_QUERY_TERMS)."""
    text = query if isinstance(query, str) else ""
    out: list[str] = []
    for term in tokens(text[:MAX_QUERY_CHARS]):
        if term not in out:
            out.append(term)
    return out[:MAX_QUERY_TERMS]


def _typing(query: Any, terms: Sequence[str]) -> str:
    """The word a person is still typing: the query's last term, when no space follows it."""
    if not isinstance(query, str) or not terms or query[-1:].isspace():
        return ""
    raw = tokens(query[:MAX_QUERY_CHARS])
    return raw[-1] if raw and raw[-1] in terms else ""


def _matcher(terms: Sequence[str], begun: str) -> Callable[[frozenset[str]], int]:
    """How many of ``terms`` a set of words holds. ``begun``: this term also counts when a word
    only begins with it."""
    whole = frozenset(terms) - {begun} if begun else frozenset(terms)

    def count(words: frozenset[str]) -> int:
        found = len(whole & words)
        if begun and (begun in words or any(word.startswith(begun) for word in words)):
            found += 1
        return found

    return count


def search(texts: ChatTexts, summaries: Iterable[Mapping[str, Any]], query: Any, *, limit: int = 8,
           per_chat: int = PER_CHAT, as_typed: bool = False) -> list[Hit]:
    """The messages of these chats that match ``query``, best first (at most ``limit``, at most
    ``per_chat`` from one chat). ``summaries`` are chat summaries (``id``, ``title``,
    ``updatedAt``, ``preview``): only these chats are searched.

    A message matches when it holds every word of the query. When no message of any chat does,
    messages that hold at least half of the words (rounded up) match instead. A chat whose title
    holds every word, but none of whose messages match, is listed once with its preview.
    ``as_typed`` (the search box, which asks while the person types): the last word counts as
    soon as a word begins with it, so "insul" already finds "insulation".
    Run it in a worker thread: it reads chat files."""
    terms = query_terms(query)
    if not terms or limit <= 0:
        return []
    wanted = frozenset(terms)
    count = _matcher(terms, _typing(query, terms) if as_typed else "")
    full: list[Hit] = []
    partial: list[Hit] = []
    need_partial = max(1, (len(wanted) + 1) // 2)
    summaries = list(summaries)
    texts.room_for(len(summaries))
    for summary in summaries:
        chat_id = summary.get("id")
        if not isinstance(chat_id, str) or not chat_id:
            continue
        stamp = str(summary.get("updatedAt") or "")
        entry = texts.get(chat_id, summary)
        if entry is None:
            continue
        title = str(summary.get("title") or "")
        found_full = False
        for message_id, role, created, text, words in entry.messages:
            matched = count(words)
            if matched == len(wanted):
                full.append(Hit(chat_id, title, stamp, message_id, role, created, text, matched))
                found_full = True
            elif matched >= need_partial and not full:
                partial.append(Hit(chat_id, title, stamp, message_id, role, created, text, matched))
        if not found_full and count(entry.title_terms) == len(wanted):
            preview = str(summary.get("preview") or "")
            full.append(Hit(chat_id, title, stamp, "", "", stamp, preview, len(wanted), in_title=True))
    hits = full or partial
    hits.sort(key=lambda h: (h.matched, h.created_at or h.updated_at, h.chat_id), reverse=True)
    out: list[Hit] = []
    per: dict[str, int] = {}
    for hit in hits:
        if per.get(hit.chat_id, 0) >= max(1, per_chat):
            continue
        per[hit.chat_id] = per.get(hit.chat_id, 0) + 1
        out.append(hit)
        if len(out) >= limit:
            break
    return out


_SPACE_RE = re.compile(r"\s+")


def snippet(text: str, query: Any, chars: int = SNIPPET_CHARS, *, as_typed: bool = False) -> str:
    """A piece of ``text`` of about ``chars`` characters around the first place a word of the
    query stands, on one line, with "…" where text was left out. ``as_typed``: as for ``search``."""
    flat = _SPACE_RE.sub(" ", text or "").strip()
    chars = max(40, chars)
    if len(flat) <= chars:
        return flat
    terms = query_terms(query)
    at = _first_match(flat, terms, _typing(query, terms) if as_typed else "")
    start = max(0, at - chars // 3)
    if start:
        space = flat.find(" ", start)
        if 0 <= space < at:  # (begin at a word, unless that would step past the match)
            start = space + 1
    end = min(len(flat), start + chars)
    if end < len(flat):
        space = flat.rfind(" ", start, end)
        if space > start + chars // 2:
            end = space
    return ("…" if start else "") + flat[start:end].strip() + ("…" if end < len(flat) else "")


def _first_match(flat: str, terms: Sequence[str], begun: str = "") -> int:
    """Where the first word of ``flat`` that is one of ``terms`` begins (0: nowhere). ``begun``:
    a word that begins with this term counts too."""
    if not terms:
        return 0
    count = _matcher(terms, begun)
    for match in re.finditer(r"\S+", flat):
        if count(frozenset(tokens(match.group()))):
            return match.start()
    return 0
