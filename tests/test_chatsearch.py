"""Searching the text of earlier chats (Oracle 2.6): oracle.chatsearch."""

from __future__ import annotations

from oracle import chatsearch
from oracle.chatsearch import ChatTexts, search, snippet


def _chat(chat_id: str, title: str, *messages: tuple[str, str], updated: str = "2026-12-01T10:00:00.000Z") -> dict:
    return {"id": chat_id, "title": title, "updatedAt": updated, "preview": messages[0][1][:40] if messages else "",
            "messages": [{"id": f"m{n}", "role": role, "content": text, "createdAt": f"2026-12-01T10:0{n}:00.000Z"}
                         for n, (role, text) in enumerate(messages)]}


class Shelf:
    """Chats by id, counting how often each one is read."""

    def __init__(self, *chats: dict) -> None:
        self.chats = {c["id"]: c for c in chats}
        self.reads: list[str] = []

    def load(self, chat_id: str) -> dict:
        self.reads.append(chat_id)
        return self.chats[chat_id]

    def summaries(self) -> list[dict]:
        return [{k: c[k] for k in ("id", "title", "updatedAt", "preview")} for c in self.chats.values()]


ROOF = _chat("aaaa0001", "Roof insulation", ("user", "How thick should the roof insulation be?"),
             ("assistant", "For a pitched roof, 20 cm of mineral wool is a good target."))
TRIP = _chat("aaaa0002", "Holiday", ("user", "Plan a weekend in Lisbon with good food."),
             ("assistant", "Day one: Alfama and a fado dinner. Day two: Belém and the pastry shop."))
BUDGET = _chat("aaaa0003", "Budget for the roof", ("user", "Add up these three offers."),
               ("assistant", "The three offers add up to 14,200 euros."))


def test_a_message_matches_when_it_has_every_word_whatever_the_case_or_order() -> None:
    shelf = Shelf(ROOF, TRIP)
    hits = search(ChatTexts(shelf.load), shelf.summaries(), "WOOL mineral")
    assert [(h.chat_id, h.message_id, h.role) for h in hits] == [("aaaa0001", "m1", "assistant")]
    assert hits[0].title == "Roof insulation" and hits[0].matched == 2 and not hits[0].in_title


def test_when_no_message_has_every_word_half_of_them_are_enough() -> None:
    shelf = Shelf(ROOF, TRIP)
    hits = search(ChatTexts(shelf.load), shelf.summaries(), "fado dinner tickets restaurants")
    assert {h.chat_id for h in hits} == {"aaaa0002"}
    assert search(ChatTexts(shelf.load), shelf.summaries(), "volcano submarine") == []


def test_a_chat_found_by_its_title_alone_is_listed_once_with_its_preview() -> None:
    shelf = Shelf(BUDGET)
    hits = search(ChatTexts(shelf.load), shelf.summaries(), "budget roof")
    assert len(hits) == 1 and hits[0].in_title and hits[0].message_id == ""
    assert hits[0].text == BUDGET["preview"]


def test_one_chat_gives_at_most_per_chat_hits_and_the_limit_holds() -> None:
    chatty = _chat("aaaa0004", "Many", *[("user", f"roof question number {n}") for n in range(6)])
    shelf = Shelf(chatty, ROOF)
    texts = ChatTexts(shelf.load)
    assert len([h for h in search(texts, shelf.summaries(), "roof") if h.chat_id == "aaaa0004"]) == chatsearch.PER_CHAT
    assert len(search(texts, shelf.summaries(), "roof", limit=2)) == 2
    assert len([h for h in search(texts, shelf.summaries(), "roof", per_chat=1) if h.chat_id == "aaaa0004"]) == 1


def test_only_the_chats_that_are_listed_are_searched() -> None:
    shelf = Shelf(ROOF, TRIP)
    only_trip = [s for s in shelf.summaries() if s["id"] == "aaaa0002"]
    assert search(ChatTexts(shelf.load), only_trip, "roof") == []
    assert shelf.reads == ["aaaa0002"]


def test_a_chat_is_read_once_until_it_changes() -> None:
    shelf = Shelf(ROOF)
    texts = ChatTexts(shelf.load)
    search(texts, shelf.summaries(), "roof")
    search(texts, shelf.summaries(), "wool")
    assert shelf.reads == ["aaaa0001"]
    shelf.chats["aaaa0001"] = {**ROOF, "updatedAt": "2026-12-02T08:00:00.000Z",
                               "messages": [*ROOF["messages"], {"id": "m9", "role": "user", "content": "And the attic?"}]}
    assert [h.message_id for h in search(texts, shelf.summaries(), "attic")] == ["m9"]
    assert shelf.reads == ["aaaa0001", "aaaa0001"]


def test_a_chat_that_cant_be_read_and_messages_without_text_are_skipped() -> None:
    def load(chat_id: str) -> dict:
        if chat_id == "aaaa0009":
            raise OSError("gone")
        return {"title": "Odd", "messages": [{"id": "m1", "role": "assistant", "content": "", "pending": True},
                                             {"id": "m2", "role": "system", "content": "roof"}, "junk",
                                             {"id": "m3", "role": "user", "content": "The roof leaks."}]}

    summaries = [{"id": "aaaa0009", "title": "", "updatedAt": "1"}, {"id": "aaaa0008", "title": "Odd", "updatedAt": "1"},
                 {"id": 7}, {}]
    assert [h.message_id for h in search(ChatTexts(load), summaries, "roof")] == ["m3"]


def test_no_words_no_hits() -> None:
    shelf = Shelf(ROOF)
    assert search(ChatTexts(shelf.load), shelf.summaries(), "  ") == []
    assert search(ChatTexts(shelf.load), shelf.summaries(), None) == []
    assert search(ChatTexts(shelf.load), shelf.summaries(), "roof", limit=0) == []


def test_the_cache_keeps_only_so_many_chats() -> None:
    chats = [_chat(f"bbbb000{n}", f"Chat {n}", ("user", f"topic{n} words")) for n in range(4)]
    shelf = Shelf(*chats)
    texts = ChatTexts(shelf.load, keep=2)
    search(texts, shelf.summaries(), "words")
    shelf.reads.clear()
    search(texts, shelf.summaries()[:1], "words")  # (the oldest one was pushed out: read again)
    assert shelf.reads == ["bbbb0000"]


def test_snippet_shows_the_place_of_the_first_word_found_on_one_line() -> None:
    text = "Intro. " + "filler " * 80 + "The roof\nneeds 20 cm of wool. " + "tail " * 80
    piece = snippet(text, "wool roof", 120)
    assert piece.startswith("…") and piece.endswith("…")
    assert "roof needs 20 cm" in piece and "\n" not in piece and len(piece) <= 125
    assert snippet("Short text.", "anything", 120) == "Short text."
    assert snippet("", "x") == ""
