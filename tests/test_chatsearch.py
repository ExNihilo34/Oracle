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


def test_a_search_keeps_every_chat_it_looked_through() -> None:
    """With a fixed number of chats, a search through more chats than that pushed out exactly
    what the next search needed first: every search read every file again."""
    chats = [_chat(f"bbbb{n:04d}", f"Chat {n}", ("user", f"topic{n} words")) for n in range(40)]
    shelf = Shelf(*chats)
    texts = ChatTexts(shelf.load, keep=2)
    assert len(search(texts, shelf.summaries(), "words", limit=100)) == 40
    assert len(shelf.reads) == 40 and len(texts) == 40
    shelf.reads.clear()
    search(texts, shelf.summaries(), "topic7")
    search(texts, shelf.summaries()[:5], "words")
    assert shelf.reads == []


def test_the_memory_for_chat_text_has_a_limit() -> None:
    chats = [_chat(f"cccc{n:04d}", f"Chat {n}", ("user", "word " * 200)) for n in range(6)]
    shelf = Shelf(*chats)
    texts = ChatTexts(shelf.load, keep_chars=3_000)  # (room for two of these chats)
    search(texts, shelf.summaries(), "word")
    assert len(texts) == 2
    shelf.reads.clear()
    search(texts, shelf.summaries()[-2:], "word")  # the two searched last are still there
    assert shelf.reads == []
    search(texts, shelf.summaries()[:1], "word")  # the oldest one was pushed out: read again
    assert shelf.reads == ["cccc0000"]


def test_a_deleted_chat_leaves_the_memory() -> None:
    shelf = Shelf(ROOF, TRIP)
    texts = ChatTexts(shelf.load)
    search(texts, shelf.summaries(), "roof")
    assert len(texts) == 2
    texts.forget("aaaa0001")
    texts.forget("aaaa0001")
    assert len(texts) == 1


def test_text_read_a_moment_before_the_file_was_written_is_not_kept() -> None:
    """A chat's summary changes just before its file is written. A search in that moment reads
    the old file: it must not keep the old text under the new summary."""
    shelf = Shelf(ROOF)
    texts = ChatTexts(shelf.load)
    newer = {**ROOF, "updatedAt": "2026-12-02T08:00:00.000Z",
             "messages": [*ROOF["messages"], {"id": "m9", "role": "user", "content": "And the attic?"}]}
    ahead = [{**{k: newer[k] for k in ("id", "title", "updatedAt", "preview")}, "messages": 3}]
    assert search(texts, ahead, "attic") == []  # (the file still has the old text)
    assert len(texts) == 0
    shelf.chats["aaaa0001"] = newer  # ... and now it is written
    assert [h.message_id for h in search(texts, ahead, "attic")] == ["m9"]
    assert len(texts) == 1
    shelf.reads.clear()
    search(texts, ahead, "roof")
    assert shelf.reads == []


def test_the_search_box_finds_a_word_from_its_first_letters_and_the_models_tool_does_not() -> None:
    shelf = Shelf(ROOF, TRIP, BUDGET)
    texts = ChatTexts(shelf.load)
    assert search(texts, shelf.summaries(), "insul") == []  # (whole words, for the model's tool)
    typed = search(texts, shelf.summaries(), "insul", as_typed=True)
    assert [h.message_id for h in typed] == ["m0"] and typed[0].chat_id == "aaaa0001"
    assert [(h.message_id, h.matched) for h in search(texts, shelf.summaries(), "wool min", as_typed=True)] == [("m1", 2)]
    # Only the last word may be unfinished: "min" in front is a whole word that no message has.
    assert [(h.message_id, h.matched) for h in search(texts, shelf.summaries(), "min wool", as_typed=True)] == [("m1", 1)]
    assert search(texts, shelf.summaries(), "insul ", as_typed=True) == []  # (a space: the word is finished)
    in_title = search(texts, [s for s in shelf.summaries() if s["id"] == "aaaa0003"], "budg", as_typed=True)
    assert len(in_title) == 1 and in_title[0].in_title
    long = "Intro. " + "filler " * 80 + "The insulation is thick. " + "tail " * 80
    assert "insulation is thick" in snippet(long, "insul", 120, as_typed=True)
    assert "insulation is thick" not in snippet(long, "insul", 120)


def test_snippet_shows_the_place_of_the_first_word_found_on_one_line() -> None:
    text = "Intro. " + "filler " * 80 + "The roof\nneeds 20 cm of wool. " + "tail " * 80
    piece = snippet(text, "wool roof", 120)
    assert piece.startswith("…") and piece.endswith("…")
    assert "roof needs 20 cm" in piece and "\n" not in piece and len(piece) <= 125
    assert snippet("Short text.", "anything", 120) == "Short text."
    assert snippet("", "x") == ""
