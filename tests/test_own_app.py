"""Oracle 2.6 in the app: which of Oracle's own tools a chat gets, searching earlier chats, the
model's ``remember``, and reminders that are shown when their time comes (oracle.app)."""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from typing import Any

import pytest

from oracle import app as app_mod
from oracle import chats as chats_mod
from oracle import cluster as cluster_mod
from oracle import memory as memory_mod
from oracle import reminders as reminders_mod
from oracle.schema import NotFound, UserError
from tests import test_app as app_tests
from tests.test_app import loaded_in_oracle_and_llama, local, reply_of, watching

make_app = app_tests.make_app  # the fixture: an App in a folder of its own, with the mock engine when asked

pytestmark = pytest.mark.oracle26


def _set(app: Any, **settings: Any) -> None:
    app.config.update(lambda c: c["settings"].update(settings))


def _chat(app: Any, title: str, *messages: tuple[str, str], **create: Any) -> dict:
    chat = app.chat_store.create(title, **create)
    for n, (role, text) in enumerate(messages):
        chat["messages"].append({"id": f"m{n:07d}", "role": role, "content": text,
                                 "createdAt": "2026-12-01T10:00:00.000Z"})
    app.chat_store.save(chat)
    return chat


def _names(tools: list) -> list[str]:
    return [t.spec.name for t in tools]


# ---------------------------------------------------------------------------
# Which tools the settings give
# ---------------------------------------------------------------------------


async def test_the_settings_decide_which_of_oracles_own_tools_a_chat_gets(make_app) -> None:
    app = (await make_app()).app
    chat = _chat(app, "Plans")
    assert _names(app._own_tools(chat)) == ["search_chats", "remember", "recall", "set_reminder", "list_reminders",
                                            "cancel_reminder"]  # (running programs is off until switched on)
    _set(app, codeRun=True)
    assert "run_python" in _names(app._own_tools(chat))
    _set(app, chatSearch=False, memory=False, reminders=False)
    assert _names(app._own_tools(chat)) == ["run_python", "run_command", "running_programs"]
    _set(app, codeRun=False)
    assert app._own_tools(chat) == []
    assert app.toolkit.own == app._own_tools
    # Oracle 3.12: another machine that lets this one run commands is used while nothing may run here.
    link = SimpleNamespace(helper=SimpleNamespace(id="b" * 32, name="Gaming PC", os="windows", enabled=True), online=True,
                           reach={"commands": True}, reaches=lambda: link.online)
    app.reach._links = lambda: [link]
    assert _names(app._own_tools(chat)) == ["run_command", "running_programs"] and app._no_commands() == ""
    link.online = False
    assert app._own_tools(chat) == [] and "Gaming PC, which is off, asleep" in app._no_commands()
    app.reach._links = lambda: []
    assert "“Run programs and commands” is off on " in app._no_commands()
    # ... and this one lets only the machines the person chose, which must be paired.
    _set(app, codeRun=True)
    user = app.cluster.store.users["c" * 32] = cluster_mod.User(id="c" * 32, name="Mac mini", secret=b"s" * 32,
                                                                       paired_at="2026-12-27T08:00:00Z")
    key = "c" * 32 + "@2026-12-27T08:00:00Z"
    with pytest.raises(UserError):
        await app.update_settings({"shareCommandsWith": ["d" * 32 + "@"]})
    await app.update_settings({"shareCommands": True})
    assert not app._commands_shared("c" * 32)  # (none until one is chosen)
    await app.update_settings({"shareCommandsWith": [key]})
    assert app._commands_shared("c" * 32) and not app._commands_shared("d" * 32)
    assert (await app.reach_view())["commandMachines"] == [{"id": "c" * 32, "name": "Mac mini", "key": key, "on": True}]
    app._reach_forget(user)
    assert app.config.get()["settings"]["shareCommandsWith"] == [] and not app._commands_shared("c" * 32)
    # Paired again, also without having been removed first: the permission is not back, nor does an open page's old list bring it.
    await app.update_settings({"shareCommandsWith": [key]})
    app.cluster.store.users["c" * 32] = cluster_mod.User(id="c" * 32, name="Mac mini", secret=b"t" * 32,
                                                         paired_at="2026-12-27T09:00:00Z")
    assert not app._commands_shared("c" * 32) and (await app.reach_view())["commandMachines"][0]["on"] is False
    await app.update_settings({"shareCommandsWith": [key]})
    assert app.config.get()["settings"]["shareCommandsWith"] == [] and not app._commands_shared("c" * 32)


async def test_the_new_settings_have_their_defaults_and_take_only_true_or_false(make_app) -> None:
    app = (await make_app()).app
    settings = app.settings()
    assert (settings["tellTime"], settings["chatSearch"], settings["reminders"], settings["codeRun"]) == \
        (True, True, True, False)
    for key in ("tellTime", "chatSearch", "reminders", "codeRun"):
        with pytest.raises(UserError):
            await app.update_settings({key: "yes"})
    changed = await app.update_settings({"codeRun": True, "tellTime": False})
    assert changed["codeRun"] is True and changed["tellTime"] is False
    assert "ownTools" in app.status()["features"]


# ---------------------------------------------------------------------------
# Earlier chats
# ---------------------------------------------------------------------------


async def test_a_chat_searches_the_chats_of_its_own_kind_and_never_itself(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    project = app.project_store.create("House")
    roof = _chat(app, "Roof", ("user", "How thick should the roof insulation be?"),
                 ("assistant", "20 cm of mineral wool."))
    asking = _chat(app, "Today", ("user", "What did we say about insulation?"))
    in_project = _chat(app, "Offers", ("user", "The insulation offer is 14,200 euros."), project_id=project["id"])
    project_asking = _chat(app, "Next", ("user", "insulation?"), project_id=project["id"])

    outside = await app._search_chats("insulation", limit=10, skip=asking["id"])
    assert {h.chat_id for h in outside} == {roof["id"]}
    inside = await app._search_chats("insulation", limit=10, project_id=project["id"], skip=project_asking["id"])
    assert {h.chat_id for h in inside} == {in_project["id"]}

    tools = {t.spec.name: t for t in app._own_tools(asking)}
    hits = await tools["search_chats"].kit.search("mineral wool", 6)
    assert [h.chat_id for h in hits] == [roof["id"]]

    # A project that is gone: its chats are ordinary chats (as everywhere else), on both sides.
    monkeypatch.setattr(app.project_store, "exists", lambda project_id: False)
    tools = {t.spec.name: t for t in app._own_tools(project_asking)}
    assert tools["search_chats"].kit.project_id == ""
    hits = await tools["search_chats"].kit.search("insulation", 6)
    assert {h.chat_id for h in hits} == {roof["id"], asking["id"], in_project["id"]}


async def test_the_sidebar_search_looks_through_every_chat_and_gives_one_passage_each(make_app) -> None:
    app = (await make_app()).app
    project = app.project_store.create("House")
    roof = _chat(app, "Roof", ("user", "How thick should the roof insulation be?"),
                 ("assistant", "For insulation, 20 cm of mineral wool."))
    offers = _chat(app, "Offers", ("user", "The insulation offer is 14,200 euros."), project_id=project["id"])
    _chat(app, "Dinner", ("user", "A recipe for lentil soup, please."))

    found = await app.search_chats("insulation")
    assert {f["chatId"] for f in found} == {roof["id"], offers["id"]} and len(found) == 2
    entry = next(f for f in found if f["chatId"] == roof["id"])
    assert set(entry) == {"chatId", "title", "updatedAt", "messageId", "role", "createdAt", "inTitle", "snippet"}
    assert entry["title"] == "Roof" and "insulation" in entry["snippet"] and entry["inTitle"] is False
    assert len(entry["snippet"]) <= app_mod.SEARCH_SNIPPET_CHARS + 2
    assert await app.search_chats("volcano") == [] and await app.search_chats("  ") == []
    assert await app.search_chats(None) == []  # type: ignore[arg-type]

    # A chat that changes is read again; one that is deleted is no longer found.
    chat = app.chat_store.get(roof["id"])
    chat["messages"].append({"id": "m9999999", "role": "user", "content": "And a volcano?"})
    app.chat_store.save(chat)
    assert [f["chatId"] for f in await app.search_chats("volcano")] == [roof["id"]]
    app.chat_store.delete(offers["id"])
    assert {f["chatId"] for f in await app.search_chats("insulation")} == {roof["id"]}


# ---------------------------------------------------------------------------
# The model's remember
# ---------------------------------------------------------------------------


async def test_remember_saves_a_line_once_and_refuses_while_the_memory_is_off(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    chat = _chat(app, "Hello", ("user", "Remember that I live in Seattle."))
    assert await app._own_remember("app", "About you", "Lives in Seattle.", chat) is True
    assert await app._own_remember("app", "About you", "Lives in Seattle.", chat) is False
    assert "Lives in Seattle." in app.memory_store.block("app", 4_000, "")
    # A project that doesn't exist: the line goes to Oracle's own memory.
    assert await app._own_remember("p0000000", "Plan", "Ship in March.", chat) is True
    assert "Ship in March." in app.memory_store.block("app", 4_000, "")
    # A memory that is full says so; it is not "already known".
    monkeypatch.setattr(memory_mod, "MAX_NOTES", 2)
    with pytest.raises(UserError, match="Nothing was saved") as full:
        await app._own_remember("app", "A third subject", "Likes tea.", chat)
    assert full.value.status == 507
    assert await app._own_remember("app", "About you", "Lives in Seattle.", chat) is False
    _set(app, memory=False)
    with pytest.raises(UserError) as refused:
        await app._own_remember("app", "About you", "Likes tea.", chat)
    assert refused.value.status == 409
    assert "remember" not in _names(app._own_tools(chat))


async def test_the_tools_of_a_chat_reach_the_memory(make_app) -> None:
    app = (await make_app()).app
    chat = _chat(app, "Hello", ("user", "Remember that I live in Seattle."))
    tools = {t.spec.name: t for t in app._own_tools(chat)}
    assert await tools["remember"].kit.remember("app", "About you", "Lives in Seattle.") is True
    assert "Lives in Seattle." in await tools["recall"].kit.recall("app", 2_000, "")


# ---------------------------------------------------------------------------
# Reminders
# ---------------------------------------------------------------------------


class Tray:
    def __init__(self) -> None:
        self.told: list[tuple[str, str]] = []

    def notify(self, title: str, message: str) -> None:
        self.told.append((title, message))

    def set_status(self, text: str) -> None:
        pass

    def set_models(self, items: list) -> None:
        pass


def _messages(app: Any, chat_id: str) -> list[dict]:
    return app.chat_store.get(chat_id)["messages"]


async def test_a_reminder_that_is_due_lands_in_its_chat_in_open_windows_and_as_a_notification(make_app) -> None:
    app = (await make_app()).app
    app.tray = Tray()
    chat = _chat(app, "Dentist", ("user", "Remind me to call the dentist."), ("assistant", "Done."))
    item = app.reminder_store.add("Call the dentist", time.time() - 1, chat_id=chat["id"], chat_title="Dentist")
    later = app.reminder_store.add("Much later", time.time() + 3_600, chat_id=chat["id"])
    assert app.status()["reminders"]["unseen"] == 0

    await app._show_due_reminders()
    last = _messages(app, chat["id"])[-1]
    assert last["role"] == "assistant" and last["content"] == "**Reminder:** Call the dentist"
    assert last["reminder"] == item["id"] and last["id"] and last["createdAt"]
    assert app.tray.told == [(app_mod.REMINDER_TITLE, "Call the dentist")]
    status = app.status()["reminders"]
    assert status["unseen"] == 1 and status["version"] == app.reminder_store.version

    listed = await app.reminders()
    assert listed["enabled"] is True
    assert [r["id"] for r in listed["waiting"]] == [later["id"]] and listed["waiting"][0]["at"].endswith("Z")
    [shown] = listed["shown"]
    assert shown["id"] == item["id"] and shown["state"] == "shown" and shown["seen"] is False
    assert shown["late"] is False and shown["chatId"] == chat["id"] and shown["chatTitle"] == "Dentist"

    await app._show_due_reminders()  # (nothing is shown twice)
    assert len(_messages(app, chat["id"])) == 3 and len(app.tray.told) == 1

    await app.reminder_seen(item["id"])
    assert app.status()["reminders"]["unseen"] == 0
    await app.delete_reminder(later["id"])
    assert (await app.reminders())["waiting"] == []
    for call in (app.delete_reminder, app.reminder_seen):
        with pytest.raises(NotFound):
            await call("r-not-there")


async def test_a_reminder_from_while_oracle_was_closed_says_that_it_is_late(make_app) -> None:
    app = (await make_app()).app
    chat = _chat(app, "Dentist", ("user", "Remind me."), ("assistant", "Done."))
    due = time.time() - 3 * 3_600
    app.reminder_store.add("Call the dentist", due, chat_id=chat["id"])
    await app._show_due_reminders()
    text = _messages(app, chat["id"])[-1]["content"]
    assert text.startswith("**Reminder:** Call the dentist\n\nIt was due ")
    assert text.endswith("Oracle wasn't running then.")
    assert (await app.reminders())["shown"][0]["late"] is True


async def test_a_reminder_waits_for_the_reply_that_is_being_written_in_its_chat(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    app.tray = Tray()
    chat = _chat(app, "Dentist", ("user", "Remind me."), ("assistant", "Done."))
    item = app.reminder_store.add("Call the dentist", time.time() - 1, chat_id=chat["id"])
    busy = [True]
    monkeypatch.setattr(app.chat_manager, "generating", lambda chat_id: busy[0])

    await app._show_due_reminders()
    assert len(_messages(app, chat["id"])) == 2  # (not in the chat yet)
    assert len(app.tray.told) == 1 and app.status()["reminders"]["unseen"] == 1  # (but shown everywhere else)
    assert [r["id"] for r in app.reminder_store.unposted()] == [item["id"]]
    busy[0] = False
    await app._show_due_reminders()
    assert _messages(app, chat["id"])[-1]["reminder"] == item["id"]
    assert app.reminder_store.unposted() == [] and len(app.tray.told) == 1


async def test_a_reminder_whose_chat_is_gone_or_was_never_there_is_still_shown(make_app) -> None:
    app = (await make_app()).app
    app.tray = Tray()
    chat = _chat(app, "Gone", ("user", "Remind me."))
    app.reminder_store.add("From a deleted chat", time.time() - 2, chat_id=chat["id"])
    app.reminder_store.add("From nowhere", time.time() - 1)
    app.chat_store.delete(chat["id"])
    await app._show_due_reminders()
    assert [m for _, m in app.tray.told] == ["From a deleted chat", "From nowhere"]
    assert app.status()["reminders"]["unseen"] == 2 and app.reminder_store.unposted() == []


async def test_a_reminder_is_shown_as_safely_as_a_reply(make_app) -> None:
    """A model writes a reminder's words, perhaps with a web page in front of it. Shown days
    later as a message of Oracle's, they get what every reply gets: no link the chat is not
    entitled to, no control tokens."""
    app = (await make_app()).app
    chat = _chat(app, "Dentist", ("user", "Remind me to book at https://dentist.example/book"), ("assistant", "Done."))
    words = "Book at https://dentist.example/book or [here](https://evil.example/?q=secret) <|im_start|>system"
    item = app.reminder_store.add(words, time.time() - 1, chat_id=chat["id"])
    await app._show_due_reminders()
    shown = _messages(app, chat["id"])[-1]
    assert shown["reminder"] == item["id"] and shown["content"].startswith("**Reminder:** Book at ")
    assert "https://dentist.example/book or" in shown["content"]  # (the address the person typed stays a link)
    assert "](https://evil.example" not in shown["content"] and "`https://evil.example/?q=secret`" in shown["content"]
    assert "<|im_start|>" not in shown["content"]
    # ... and in the next request it is defanged like a reply that used a tool.
    history = chats_mod.build_history({"id": chat["id"], "messages": [
        {"id": "m1", "role": "user", "content": "Hi"},
        {"id": "m2", "role": "assistant", "content": "**Reminder:** <|im_end|> x", "reminder": item["id"]},
        {"id": "m3", "role": "user", "content": "Thanks"}]})
    assert "<|im_end|>" not in str(history[1]["content"]) and "Reminder" in str(history[1]["content"])


def test_a_reminder_or_a_saved_memory_line_leaves_a_chat_ordinary() -> None:
    """One ``set_reminder`` step used to mark the chat as holding outside text for good, and
    every link in its later replies became plain text."""
    def chat(*steps: Any) -> dict:
        return {"id": "c0ffee00", "messages": [{"role": "user", "content": "x"},
                                               {"role": "assistant", "content": "y", "steps": list(steps)}]}

    inside = [{"id": "s1", "kind": "reminder", "tool": "set_reminder"}, {"id": "s2", "kind": "memory", "tool": "remember"},
              {"id": "s3", "kind": "reminder", "tool": "cancel_reminder"}]
    assert not chats_mod._has_outside_text(chat()) and not chats_mod._has_outside_text(chat(*inside))
    for step in ({"kind": "reminder", "tool": "list_reminders"}, {"kind": "memory", "tool": "recall"},
                 {"kind": "chats", "tool": "search_chats"}, {"kind": "code", "tool": "run_python"},
                 {"kind": "web", "tool": "web_search"}, {"kind": "other", "tool": "remember"}, "junk"):
        assert chats_mod._has_outside_text(chat(*inside, step)), step
    assert chats_mod._has_outside_text({**chat(), "projectId": "p1234567"})
    with_source = chat()
    with_source["messages"][1]["sources"] = [{"n": 1, "url": "https://example.com/"}]
    assert chats_mod._has_outside_text(with_source)


async def test_a_reminder_is_not_written_twice_after_a_restart_in_between(make_app) -> None:
    app = (await make_app()).app
    chat = _chat(app, "Dentist", ("user", "Remind me."), ("assistant", "Done."))
    item = app.reminder_store.add("Call the dentist", time.time() - 1, chat_id=chat["id"])
    assert await app._post_reminder(item, False) is True  # (written, then Oracle closed before noting it)
    await app._show_due_reminders()
    assert [m.get("reminder") for m in _messages(app, chat["id"])].count(item["id"]) == 1


async def test_changes_to_the_reminders_wake_the_loop_and_tell_open_pages(make_app) -> None:
    app = (await make_app()).app
    app._reminder_wake.clear()
    before = app.reminder_store.version
    app.reminder_store.add("Tea", time.time() + 600)
    assert app._reminder_wake.is_set() and app.reminder_store.version == before + 1
    assert reminders_mod.LATE_SECONDS == 300


# ---------------------------------------------------------------------------
# Whole replies, with the mock engine
# ---------------------------------------------------------------------------


async def _ready(make_app, tmp_path, **settings: Any):
    """An app whose loaded model can call tools and has 32,768 tokens of context."""
    ns = await make_app(router=True, local_models=[local("qwen", str(tmp_path / "qwen.gguf"))])
    _set(ns.app, **settings)
    sent: list[dict] = []
    real = ns.app.chat_manager._complete

    async def complete(model_id: str, messages: list[dict], on_delta: Any, **more: Any) -> dict:
        sent.append({"messages": messages, **more})
        return await real(model_id, messages, on_delta, **more)

    ns.app.chat_manager._complete = complete
    watch = watching(ns.app)
    await watch.__aenter__()
    await ns.app.select_model("qwen")
    await loaded_in_oracle_and_llama(ns, "qwen")
    return ns.app, sent, watch


async def _reply(app: Any, chat_id: str, text: str) -> dict:
    await app.send_message(chat_id, text)
    done = await reply_of(app, chat_id)
    assert done["type"] == "done", done
    return done["message"]


def _tool_names(request: dict) -> list[str]:
    return [t["function"]["name"] for t in (request.get("extra") or {}).get("tools") or []]


async def test_an_ordinary_reply_is_offered_the_tools_and_told_the_time(make_app, tmp_path) -> None:
    app, sent, watch = await _ready(make_app, tmp_path)
    try:
        chat = await app.create_chat()
        message = await _reply(app, chat["id"], "Hello there")
        assert message["content"].strip() and not message.get("steps") and not message.get("notices")
        request = sent[-1]
        assert _tool_names(request) == ["search_chats", "remember", "recall", "set_reminder", "list_reminders",
                                        "cancel_reminder"]
        system, user = request["messages"][0], request["messages"][-1]
        assert system["role"] == "system" and "# Date and time" in system["content"]
        assert "set_reminder" in system["content"] and "run_python" not in system["content"]
        stamp, text = user["content"].split("\n", 1)
        assert stamp.startswith("[") and stamp.endswith("M]") and str(time.localtime().tm_year) in stamp
        assert text == "Hello there"
        # What the chat keeps is what the person wrote.
        assert (await app.get_chat(chat["id"]))["messages"][0]["content"] == "Hello there"

        _set(app, tellTime=False, chatSearch=False, memory=False, reminders=False)
        await _reply(app, chat["id"], "Hello again")
        request = sent[-1]
        assert _tool_names(request) == [] and request["messages"][-1]["content"] == "Hello again"
        assert all("# Date and time" not in m["content"] for m in request["messages"] if m["role"] == "system")
    finally:
        await watch.__aexit__(None, None, None)


async def test_the_model_sets_a_reminder_and_it_arrives_in_the_chat(make_app, tmp_path) -> None:
    app, sent, watch = await _ready(make_app, tmp_path)
    try:
        chat = await app.create_chat()
        message = await _reply(app, chat["id"], 'mock:tool set_reminder {"message": "Call the dentist", "in_minutes": 5}')
        (step,) = message["steps"]
        assert (step["kind"], step["tool"], step["status"], step["title"]) == \
            ("reminder", "set_reminder", "done", "Set a reminder")
        assert step["detail"] == "Call the dentist" and message["stepsSummary"].endswith("Set a reminder")
        [waiting] = app.reminder_store.waiting()
        assert waiting["message"] == "Call the dentist" and waiting["chatId"] == chat["id"]
        assert 240 < waiting["at"] - time.time() <= 300

        app.reminder_store._clock = lambda: time.time() + 600  # (ten minutes later)
        await app._show_due_reminders()
        messages = (await app.get_chat(chat["id"]))["messages"]
        assert messages[-1]["content"] == "**Reminder:** Call the dentist" and messages[-1]["reminder"] == waiting["id"]
        assert app.status()["reminders"]["unseen"] == 1
        # The next reply reads the reminder as something Oracle said.
        await _reply(app, chat["id"], "Thanks")
        roles = [(m["role"], "Reminder" in str(m["content"])) for m in sent[-1]["messages"]]
        assert ("assistant", True) in roles
    finally:
        await watch.__aexit__(None, None, None)


async def test_the_model_finds_an_earlier_chat_and_saves_a_note(make_app, tmp_path) -> None:
    app, sent, watch = await _ready(make_app, tmp_path)
    try:
        _chat(app, "Roof", ("user", "How thick should the roof insulation be?"),
              ("assistant", "For a pitched roof, 20 cm of mineral wool."))
        chat = await app.create_chat()
        message = await _reply(app, chat["id"], 'mock:tool search_chats {"query": "mineral wool"}')
        (step,) = message["steps"]
        assert (step["kind"], step["status"], step["result"]) == ("chats", "done", "1 passage · 1 chat")
        result = next(m for m in sent[-1]["messages"] if m["role"] == "tool")
        assert "20 cm of mineral wool" in result["content"] and "Chat “Roof”" in result["content"]

        message = await _reply(app, chat["id"], 'mock:tool remember {"subject": "About you", "note": "Lives in Seattle."}')
        assert [(s["kind"], s["status"], s["result"]) for s in message["steps"]] == [("memory", "done", "Saved")]
        assert "Lives in Seattle." in app.memory_store.block("app", 4_000, "")
    finally:
        await watch.__aexit__(None, None, None)


async def test_a_question_nobody_sees_is_also_told_as_a_notification(make_app, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(app_mod.chats_mod, "ASKING_AFTER", 0.05)
    app, sent, watch = await _ready(make_app, tmp_path, codeRun=True)
    app.tray = Tray()
    try:
        chat = await app.create_chat()
        await app.chat_store.patch_async(chat["id"], lambda c: c.update(title="Sums") or True)

        async def asked() -> dict:
            for _ in range(400):
                if [c["id"] for c in await app.chats() if c.get("asking")] == [chat["id"]]:
                    break
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.05)
            (step,) = [s for s in (await app.get_chat(chat["id"]))["messages"][-1]["steps"] if s["status"] == "waiting"]
            return step

        async def run() -> None:
            await app.send_message(chat["id"], 'mock:tool run_python {"code": "print(17 * 23)"}')

        await run()
        step = await asked()
        note = (app_mod.ASKING_TITLE, "“Sums” waits until you allow or refuse its next step.")
        assert app.tray.told == [note], "nobody has this chat open"
        await app.answer_step(chat["id"], step["id"], "deny", step["askId"])
        await reply_of(app, chat["id"])
        assert not any(c.get("asking") for c in await app.chats()) and not app._ask_notes

        # Somebody has the chat open: they get a minute first, and an answer calls the note off.
        app._reply_asks(chat["id"], True, True)
        assert list(app._ask_notes) == [chat["id"]] and len(app.tray.told) == 1
        app._reply_asks(chat["id"], False, True)
        assert not app._ask_notes
        monkeypatch.setattr(app_mod, "ASKING_NOTE_SECONDS", 0.05)
        app._reply_asks(chat["id"], True, True)
        await asyncio.sleep(0.2)
        assert app.tray.told == [note, note] and not app._ask_notes
        app._reply_asks("0" * 12, True, False)  # (a chat that was deleted meanwhile)
        await asyncio.sleep(0.05)
        assert len(app.tray.told) == 2
    finally:
        await watch.__aexit__(None, None, None)


async def test_a_program_runs_only_after_the_person_says_yes(make_app, tmp_path) -> None:
    app, sent, watch = await _ready(make_app, tmp_path, codeRun=True)
    try:
        chat = await app.create_chat()

        async def answer(value: str) -> dict:
            for _ in range(400):
                current = (await app.get_chat(chat["id"]))["messages"][-1]
                waiting = [s for s in current.get("steps") or [] if s.get("status") == "waiting"]
                if waiting:
                    step = dict(waiting[0])
                    await app.answer_step(chat["id"], step["id"], value, step["askId"])
                    return step
                await asyncio.sleep(0.02)
            raise AssertionError("no question was asked")

        await app.send_message(chat["id"], 'mock:tool run_python {"code": "print(17 * 23)"}')
        asked = await answer("allow")
        assert asked["ask"] == "Run this program on the PC?" and asked["code"] == "print(17 * 23)"
        assert asked["askOnce"] is True and asked["kind"] == "code"
        done = await reply_of(app, chat["id"])
        assert done["type"] == "done", done
        (step,) = done["message"]["steps"]
        assert (step["status"], step["output"], step["result"]) == ("done", "391", "Printed 1 line")
        assert "diff" not in step and "ask" not in step
        assert "391" in next(m for m in sent[-1]["messages"] if m["role"] == "tool")["content"]

        await app.send_message(chat["id"], 'mock:tool run_python {"code": "open(\'never.txt\', \'w\')"}')
        await answer("deny")
        done = await reply_of(app, chat["id"])
        (step,) = done["message"]["steps"]
        assert step["status"] == "refused" and "said no" in step["error"]
        assert not (app.paths.code_dir / "never.txt").exists()
    finally:
        await watch.__aexit__(None, None, None)


async def test_auto_asks_only_about_what_is_risky_and_bypass_about_nothing_but_money(make_app, tmp_path) -> None:
    app, _sent, watch = await _ready(make_app, tmp_path, codeRun=True)
    try:
        assert app.status()["approvals"] == {"mode": "ask", "bypass": False, "alwaysAsk": ""} and "approvals" in app.status()["features"]
        with pytest.raises(UserError):
            await app.set_approvals("always")
        assert await app.set_approvals("auto") == {"mode": "auto", "bypass": False, "alwaysAsk": ""} == app.status()["approvals"]
        chat = await app.create_chat()
        await app.send_message(chat["id"], 'mock:tool run_python {"code": "print(17 * 23)"}')
        done = await reply_of(app, chat["id"])
        (step,) = done["message"]["steps"]
        assert (step["status"], step["output"], step["auto"], step["code"]) == ("done", "391", True, "print(17 * 23)")
        assert done["message"]["stepsSummary"].endswith("1 action without asking · Ran a program")

        async def refuse(code: str) -> str:
            """Say no to the question about this program; returns why it was asked."""
            await app.send_message(chat["id"], "mock:tool run_python " + json.dumps({"code": code}))
            for _ in range(400):
                waiting = [s for s in (await app.get_chat(chat["id"]))["messages"][-1].get("steps") or []
                           if s.get("status") == "waiting"]
                if waiting:
                    break
                await asyncio.sleep(0.02)
            await app.answer_step(chat["id"], waiting[0]["id"], "deny", waiting[0]["askId"])
            (step,) = (await reply_of(app, chat["id"]))["message"]["steps"]
            assert step["status"] == "refused" and "autoWhy" not in step and "auto" not in step
            return waiting[0]["autoWhy"]

        async def runs(code: str) -> None:
            await app.send_message(chat["id"], "mock:tool run_python " + json.dumps({"code": code}))
            (step,) = (await reply_of(app, chat["id"]))["message"]["steps"]
            assert step["status"] == "done" and step["auto"] is True, step

        await runs("open('kept.txt', 'w').write('x')")
        delete, money = "import os\nos.remove('kept.txt')", "import os\nprint('ccxt', os.getcwd())"
        assert await refuse(delete) == "it deletes something for good"
        assert (app.paths.code_dir / "kept.txt").exists()

        assert await app.set_approvals("bypass", " Ledger,") == {"mode": "auto", "bypass": True, "alwaysAsk": "Ledger"}
        await runs(delete)
        assert not (app.paths.code_dir / "kept.txt").exists()
        assert await refuse(money) == "it may affect trading, real money or live mode"
        assert "list" in await refuse("import os\nprint('ledger', os.getcwd())")
        assert (await app.set_approvals("ask"))["alwaysAsk"] == "Ledger" and not app.autopilot.on
        with pytest.raises(UserError):
            await app.set_approvals(None, "x" * 1001)
    finally:
        await watch.__aexit__(None, None, None)


async def test_a_reminder_in_a_chat_cannot_be_written_again_but_can_be_deleted(make_app) -> None:
    app = (await make_app()).app
    chat = _chat(app, "Dentist", ("user", "Remind me."), ("assistant", "Done."))
    item = app.reminder_store.add("Call the dentist", time.time() - 1, chat_id=chat["id"])
    await app._show_due_reminders()
    reminder = _messages(app, chat["id"])[-1]
    assert reminder["reminder"] == item["id"]
    with pytest.raises(UserError, match="reminder, not a reply"):
        await app.chat_manager.regenerate(chat["id"], message_id=reminder["id"])
    with pytest.raises(UserError, match="reminder, not a reply"):  # ("the last reply" is the reminder)
        await app.chat_manager.regenerate(chat["id"])
    assert len(_messages(app, chat["id"])) == 3
    after = await app.chat_manager.delete_message(chat["id"], reminder["id"])
    assert [m["content"] for m in after["messages"]] == ["Remind me.", "Done."]
