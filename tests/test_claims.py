"""oracle.claims (Oracle 2.7.3): a reply that says it did something it did not do."""

from __future__ import annotations

import pytest

from oracle import claims

YES = [
    ("reminder", "I've set a reminder for 3 PM tomorrow."),
    ("reminder", "I have scheduled an alarm for Friday at noon."),
    ("reminder", "I'll remind you tomorrow morning."),
    ("reminder", "Your reminder is set for 9 AM."),
    ("reminder", "**Reminder set:** call the dentist at 4."),
    ("reminder-cancel", "I've cancelled the reminder about the dentist."),
    ("reminder-cancel", "The reminder has been removed."),
    ("memory", "I've saved that to memory."),
    ("memory", "I have stored your preference in the project's memory."),
    ("memory", "Noted in memory."),
    ("thread-message", "I've told the thread to use oak."),
    ("thread-message", "I am sending a note to the Kitchen plan thread."),
    ("file-change", "I've saved the file to your Notes folder."),
    ("file-change", "I have updated config.py with the new port."),
    ("file-change", "I created notes.txt and wrote the list into it."),
    ("file-change", "The file has been renamed."),
    ("file-look", "I opened report.md and read all of it."),
    ("file-look", "I looked through the folder and found three drafts."),
    ("web", "I searched the web and found three recent articles."),
    ("web", "I looked it up online."),
    ("web", "I did a quick search: the price is $499."),
    ("web", "My search shows that the release was in March."),
    ("web", "According to my search results, it rains there in June."),
    ("program", "I ran the code and it prints 42."),
    ("program", "I executed the script, and the output was 3.14."),
    ("program", "When I ran it, the total came to 1,280."),
    ("screen", "I clicked the Save button."),
    ("screen", "I took a screenshot and typed the address."),
    ("artifact", "I've created an artifact with the plan."),
    ("artifact", "The artifact has been updated."),
]


@pytest.mark.parametrize("key,text", YES)
def test_sentences_that_claim_a_deed(key: str, text: str) -> None:
    assert claims.says(claims.BY_KEY[key], text) == claims.MARKUP_RE.sub("", text)
    assert claims.BY_KEY[key] in claims.unmet(text, [], watch=set(claims.BY_KEY))


NO = [
    "", "Hello! How can I help?", "Here is the plan you asked for.",
    "I can set a reminder for you if you like.", "Should I set a reminder?", "Would you like me to remind you?",
    "I can't set reminders in this chat.", "I couldn't set the reminder.", "You can set a reminder under Reminders.",
    "If you want, I'll remind you tomorrow.", "A reminder is a note that comes back at a time you choose.",
    "I'll keep that in mind.", "Memory is what a computer keeps while it runs.", "I don't have a memory of that.",
    "You could save the file as notes.txt.", "To save the file, press Ctrl+S.", "Save this as app.py and run it.",
    "I haven't changed any file.", "I cannot open files on your PC.", "The file you attached is a spreadsheet.",
    "I can search the web for that if you switch web search on.", "I did not search the web for this.",
    "Search engines rank pages by links.", "The search returns the matching rows, and the index shows why.", "As I searched earlier, the price is $499.",
    "Running this code prints 42.", "If you run the script, it prints 3.14.", "You can run it with python app.py.",
    "I ran out of ideas.", "Click the Save button, then type the address.", "Artifacts are shown beside the chat.",
    "```python\n# I ran the code and saved the file\nprint('I searched the web')\n```",
    "The thread I started has finished.",
]


@pytest.mark.parametrize("text", NO)
def test_sentences_that_do_not(text: str) -> None:
    assert claims.unmet(text, [], watch=set(claims.BY_KEY)) == []


def test_a_deed_that_was_done_is_no_longer_claimed_in_vain() -> None:
    text = "I searched the web and found it. I've set a reminder for 3 PM. I saved notes.txt."
    watch = set(claims.BY_KEY)
    assert [c.key for c in claims.unmet(text, [], watch=watch)] == ["reminder", "file-change", "web"]
    steps = [{"tool": "web_search", "status": "done"}, {"tool": "set_reminder", "status": "error"},
             {"tool": "write_file", "status": "done"}, "junk", {"tool": 3, "status": "done"}]
    assert [c.key for c in claims.unmet(text, steps, watch=watch)] == ["reminder"]
    assert claims.unmet(text, steps, watch=watch, recent={"set_reminder"}) == []
    assert [c.key for c in claims.unmet(text, [], watch={"web"})] == ["web"]
    # An artifact in the reply is the deed.
    said = "I've created an artifact with the plan."
    assert claims.unmet(said, [], watch=watch, has_artifact=True) == []
    # "I'll remember that" is ordinary talk: only a call can be asked for, nothing is pointed out.
    assert claims.says(claims.MEMORY, "I'll remember that.") == ""
    assert claims.says(claims.MEMORY, "I'll remember that.", soft=True) == "I'll remember that."
    assert claims.says(claims.MEMORY, "Do you remember that?", soft=True) == ""


def test_recent_tools_are_those_of_the_last_replies() -> None:
    def reply(*tools: str, **more: object) -> dict:
        return {"role": "assistant", "steps": [{"tool": t, "status": "done"} for t in tools], **more}

    chat = [reply("run_python"), {"role": "user"}, reply("web_search"), {"role": "user"}, reply("set_reminder"),
            {"role": "user"}, reply("write_file", pending=True)]
    assert claims.recent_tools(chat) == {"web_search", "set_reminder"}
    assert claims.recent_tools(chat, replies=3) == {"web_search", "set_reminder", "run_python"}
    assert claims.recent_tools([]) == set() and claims.recent_tools(["x", None]) == set()


def test_every_claim_has_what_it_needs() -> None:
    assert len(claims.BY_KEY) == len(claims.ALL)
    for claim in claims.ALL:
        assert claim.notice.endswith(".") and "although" in claim.notice and claim.patterns
        if claim.chase:
            assert claim.chase in claim.tools and claim.chase in claim.nudge
