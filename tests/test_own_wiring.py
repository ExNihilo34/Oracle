"""Oracle 2.6: how Oracle's own tools and the date and time reach a reply.

Which replies get the tools and at what cost (oracle.toolkit), the stamps on the user's
messages (oracle.chats.build_history), the words for both (oracle.tools.prompt), and the
question that is asked every time (oracle.workfolders.Asks)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest

from oracle import chats
from oracle import toolkit as toolkit_mod
from oracle import workfolders as wf
from oracle.chats import build_history
from oracle.config import default_settings
from oracle.llamasrv import ModelCaps
from oracle.tools import RunPlan, own
from oracle.tools import prompt as texts
from tests.fakes_tools import FakeTool
from tests.test_toolkit import MODEL, TODAY, FakeRouter, _chat, make_toolkit, names

pytestmark = pytest.mark.oracle26

OWN = ["search_chats", "remember", "recall", "run_python", "set_reminder", "list_reminders", "cancel_reminder"]


def _kit(n_ctx: int = 32_768, *, tools: bool = True, settings: dict | None = None, own_names: Any = OWN, **more):
    kit = make_toolkit(ModelCaps(tools=tools, n_ctx=n_ctx), router=FakeRouter(), settings=settings, **more)
    if own_names is not None:
        kit.own = lambda chat: [FakeTool(name) for name in own_names]
    return kit


# ---------------------------------------------------------------------------
# Which replies get Oracle's own tools
# ---------------------------------------------------------------------------


async def test_an_ordinary_chat_gets_oracles_own_tools_and_stays_an_ordinary_reply() -> None:
    plan = await _kit(131_072).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert names(plan) == OWN and plan.own_only and plan.error == "" and plan.notices == []
    # The whole context, less a small share for what the tools return.
    assert (plan.budget_ctx, plan.reserve, plan.tool_tokens) == (131_072, 4_096, toolkit_mod.OWN_TOOL_TOKENS)
    assert plan.history_tokens > 115_000
    # As much time and text as a reply without tools, and the model's own sampling.
    assert plan.max_seconds == toolkit_mod.OWN_MAX_SECONDS and plan.step_max_tokens == toolkit_mod.OWN_STEP_MAX_TOKENS
    assert plan.step_extra == {} and plan.force_tool == ""
    assert {name: plan.per_tool[name] for name in OWN} == own.PER_TOOL
    assert plan.system_text == texts.tools_section(today=TODAY, web=False, screen=False, own=OWN)
    assert plan.verify is not None and plan.refresh is not None


async def test_a_small_context_gives_the_tools_a_fifth_at_most_and_a_tiny_one_none() -> None:
    # (without the personality of Oracle 2.8, which takes some of the room of the history)
    small = await _kit(12_000, settings={"personalityOn": False}).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert small.own_only and small.tool_tokens == 2_400 and small.history_tokens > 5_000
    small = await _kit(12_000).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert small.own_only and small.tool_tokens == 2_400 and small.history_tokens > 4_500
    tiny = await _kit(8_192).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert tiny.tools == [] and not tiny.own_only and tiny.system_text == "" and tiny.tool_tokens == 0
    assert toolkit_mod.OWN_MIN_CTX == 12_000


@pytest.mark.parametrize("chat_more", [{"kind": "project"}, {"kind": "thread"}])
async def test_project_chats_and_threads_keep_their_own_tools_only(chat_more: dict) -> None:
    chat = {**_chat(web=False), **chat_more}
    plan = await _kit().plan(chat, from_pc=True, model_id=MODEL)
    assert not any(name in OWN for name in names(plan)) and not plan.own_only


async def test_a_model_that_cannot_call_tools_and_a_council_seat_get_none() -> None:
    cannot = await _kit(tools=False).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert cannot.tools == [] and cannot.notices == []  # (nothing was switched on: nothing to say)
    seat = await _kit().plan(_chat(web=False), from_pc=True, model_id=MODEL, seat=True)
    assert seat.tools == [] and not seat.own_only


async def test_beside_web_search_the_own_tools_come_along_and_the_reply_is_a_tool_reply() -> None:
    plan = await _kit().plan(_chat(web=True), from_pc=True, model_id=MODEL)
    assert names(plan) == ["web_search", "read_page", *OWN] and not plan.own_only
    assert plan.step_extra == {"presence_penalty": 0} and plan.max_seconds != toolkit_mod.OWN_MAX_SECONDS
    assert plan.system_text == texts.tools_section(today=TODAY, web=True, screen=False, own=OWN)
    assert plan.per_tool["run_python"] == own.PER_TOOL["run_python"]


async def test_no_own_tools_means_a_plan_as_before_26() -> None:
    for kit in (_kit(own_names=None), _kit(own_names=[])):
        plain = await kit.plan(_chat(web=False), from_pc=True, model_id=MODEL)
        assert plain.tools == [] and plain.system_text == "" and not plain.own_only
        web = await kit.plan(_chat(web=True), from_pc=True, model_id=MODEL)
        assert names(web) == ["web_search", "read_page"]
        assert "search_chats" not in web.per_tool


async def test_a_failure_while_preparing_the_own_tools_leaves_an_ordinary_reply() -> None:
    kit = _kit()

    def broken(chat: dict) -> list:
        raise RuntimeError("no")

    kit.own = broken
    plan = await kit.plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert plan.tools == [] and plan.error == ""


async def test_the_memory_head_says_to_call_remember_only_when_the_tool_is_there() -> None:
    class Notes:
        def block(self, scope: str, budget: int, query: str = "") -> str:
            return "## About you\n- Likes tea." if scope == "app" else ""

    settings = {"memory": True}
    no_store = await _kit(settings=settings).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert toolkit_mod.MEMORY_HEAD_TOOL not in no_store.house_text  # (no memory store: no head at all)
    for own_names, head in ((OWN, toolkit_mod.MEMORY_HEAD_TOOL), (["search_chats"], toolkit_mod.MEMORY_HEAD)):
        kit = _kit(settings=settings, own_names=own_names)
        kit.memory = Notes()
        plan = await kit.plan(_chat(web=False), from_pc=True, model_id=MODEL)
        assert head in plan.house_text and "- Likes tea." in plan.house_text
    assert "call remember" in toolkit_mod.MEMORY_HEAD_TOOL and "call remember" not in toolkit_mod.MEMORY_HEAD


# ---------------------------------------------------------------------------
# The date and time
# ---------------------------------------------------------------------------


async def test_the_setting_tell_time_puts_the_clock_note_and_the_stamps_into_the_plan() -> None:
    assert default_settings()["tellTime"] is True
    on = await _kit(settings={"tellTime": True}, own_names=None).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert on.stamps and on.now == datetime(2026, 12, 5, 12, 0) and texts.CLOCK_NOTE in on.house_text
    off = await _kit(settings={"tellTime": False}, own_names=None).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert not off.stamps and off.now is None and texts.CLOCK_NOTE not in off.house_text
    # A model with no tools at all is told too: that is the point of the setting.
    plain = await _kit(tools=False, settings={"tellTime": True}).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert plain.tools == [] and plain.stamps and texts.CLOCK_NOTE in plain.house_text


async def test_a_toolkit_uses_the_pcs_clock_unless_it_was_given_another() -> None:
    fixed = datetime(2026, 12, 10, 21, 23)
    kit = toolkit_mod.Toolkit(
        settings=lambda: {"tellTime": True}, caps=lambda mid: ModelCaps(tools=False, n_ctx=8_192),
        fetch_caps=None, router=lambda: None, search=None, pages=None, now=lambda: fixed)
    plan = await kit.plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert plan.now == fixed


def test_the_words_for_a_time() -> None:
    evening = datetime(2026, 12, 10, 21, 5)
    assert texts.clock_text(evening) == "9:05 PM"
    assert texts.clock_text(datetime(2026, 12, 10, 0, 7)) == "12:07 AM"
    assert texts.clock_text(datetime(2026, 12, 10, 12, 0)) == "12:00 PM"
    assert texts.stamp_text(evening) == "[Thursday, 10 December 2026, 9:05 PM]"
    assert texts.now_line(evening) == "[It is now Thursday, 10 December 2026, 9:05 PM.]"
    assert "square brackets" in texts.CLOCK_NOTE and texts.CLOCK_NOTE.startswith("# Date and time\n")


def _iso(moment: datetime) -> str:
    """A local time as a chat keeps it (UTC, with Z)."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _m(role: str, content: str, at: datetime | None = None, **more) -> dict:
    return {"id": f"m{abs(hash((role, content))) % 9999}", "role": role, "content": content,
            **({"createdAt": _iso(at)} if at else {}), **more}


def test_every_user_message_says_when_it_was_sent() -> None:
    first, second = datetime(2026, 12, 9, 8, 15), datetime(2026, 12, 10, 21, 23)
    chat = {"systemPrompt": "Be brief.", "messages": [
        _m("user", "Good morning", first), _m("assistant", "Morning!", first), _m("user", "And now?", second)]}
    out = build_history(chat, stamps=True, now=second + timedelta(seconds=5))
    assert out == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "[Wednesday, 9 December 2026, 8:15 AM]\nGood morning"},
        {"role": "assistant", "content": "Morning!"},
        {"role": "user", "content": "[Thursday, 10 December 2026, 9:23 PM]\nAnd now?"},
    ]
    assert build_history(chat) == [  # (without the setting: as before 2.6)
        {"role": "system", "content": "Be brief."}, {"role": "user", "content": "Good morning"},
        {"role": "assistant", "content": "Morning!"}, {"role": "user", "content": "And now?"}]


def test_a_message_answered_much_later_is_also_told_the_time_now() -> None:
    sent = datetime(2026, 12, 9, 8, 15)
    chat = {"messages": [_m("user", "Earlier", sent - timedelta(days=1)), _m("assistant", "Yes."),
                         _m("user", "What time is it?", sent)]}
    late = build_history(chat, stamps=True, now=sent + timedelta(hours=26))
    assert late[-1]["content"] == ("[Wednesday, 9 December 2026, 8:15 AM]\n"
                                   "[It is now Thursday, 10 December 2026, 10:15 AM.]\nWhat time is it?")
    assert late[0]["content"] == "[Tuesday, 8 December 2026, 8:15 AM]\nEarlier"  # (only the newest one)
    soon = build_history(chat, stamps=True, now=sent + timedelta(seconds=chats.STAMP_LATE_SECONDS))
    assert soon[-1]["content"] == "[Wednesday, 9 December 2026, 8:15 AM]\nWhat time is it?"
    none = build_history(chat, stamps=True)  # (no time now: only the times the chat knows)
    assert none[-1]["content"] == "[Wednesday, 9 December 2026, 8:15 AM]\nWhat time is it?"


def test_a_message_without_a_time_of_its_own_gets_the_time_now_when_it_is_the_newest() -> None:
    now = datetime(2026, 12, 10, 21, 23)
    chat = {"messages": [_m("user", "Old, from another app"), _m("assistant", "Yes."), _m("user", "Newest")]}
    out = build_history(chat, stamps=True, now=now)
    assert out[0]["content"] == "Old, from another app"
    assert out[-1]["content"] == "[It is now Thursday, 10 December 2026, 9:23 PM.]\nNewest"


def test_a_message_that_is_only_a_picture_still_says_when() -> None:
    sent = datetime(2026, 12, 10, 21, 23)
    png = "data:image/png;base64,iVBORw0KGgo="
    out = build_history({"messages": [_m("user", "", sent, images=[png])]}, stamps=True, now=sent)
    parts = out[-1]["content"]
    assert isinstance(parts, list)
    assert [p for p in parts if p.get("type") == "text"][0]["text"] == "[Thursday, 10 December 2026, 9:23 PM]"


def test_local_time_reads_what_a_chat_keeps_and_nothing_else() -> None:
    moment = datetime(2026, 12, 10, 21, 23)
    assert chats.local_time(_iso(moment)) == moment
    assert chats.local_time("2026-12-10T21:23:00+00:00") == chats.local_time("2026-12-10T21:23:00Z")
    for bad in (None, "", 17, "yesterday", "2026-13-40T00:00:00Z"):
        assert chats.local_time(bad) is None


async def test_fit_history_takes_the_stamps_from_the_plan() -> None:
    sent = datetime(2026, 12, 10, 21, 23)
    chat = {"id": "c0ffee01", "messages": [_m("user", "Hello", sent), _m("assistant", "", pending=True)]}
    plan = RunPlan(stamps=True, now=sent + timedelta(seconds=3))
    messages = await chats.fit_history(chat, None, plan)
    assert messages[-1] == {"role": "user", "content": "[Thursday, 10 December 2026, 9:23 PM]\nHello"}
    assert (await chats.fit_history(chat, None, RunPlan()))[-1] == {"role": "user", "content": "Hello"}


# ---------------------------------------------------------------------------
# The words the model reads
# ---------------------------------------------------------------------------


def test_the_tools_section_has_one_line_for_each_group_that_is_offered() -> None:
    day = date(2026, 12, 5)
    base = texts.tools_section(today=day, web=False, screen=False)
    everything = texts.tools_section(today=day, web=False, screen=False, own=OWN)
    assert everything.startswith(base)
    added = everything[len(base):].strip().split("\n")
    assert len(added) == 4 and all(line.startswith("- ") for line in added)
    assert [line.split()[1] for line in added] == ["search_chats", "When", "run_python", "When"]
    only_code = texts.tools_section(today=day, web=False, screen=False, own=["run_python"])
    assert "run_python runs a short Python program" in only_code and "search_chats" not in only_code
    assert "set_reminder" not in texts.tools_section(today=day, web=False, screen=False, own=["list_reminders"])
    # A screen run has its own section: none of this.
    assert "run_python" not in texts.tools_section(today=day, web=False, screen=True, own=OWN)


def test_every_own_tool_has_an_example_the_model_is_shown_after_a_bad_call() -> None:
    for name in own.TOOL_NAMES:
        assert name in texts._EXAMPLES, name


def test_a_cap_on_the_tools_share_gives_the_rest_to_the_history() -> None:
    free = texts.budgets(131_072, fixed=2_000, user=100, tools_on=True, plain=True)
    capped = texts.budgets(131_072, fixed=2_000, user=100, tools_on=True, plain=True, tool_cap=6_000)
    assert capped.tool_tokens == 6_000 and capped.tools_fit
    assert capped.history_tokens == free.history_tokens + free.tool_tokens - 6_000
    too_small = texts.budgets(131_072, fixed=2_000, user=100, tools_on=True, plain=True, tool_cap=1_000)
    assert not too_small.tools_fit and too_small.tool_tokens == 0


# ---------------------------------------------------------------------------
# A question that is asked every time
# ---------------------------------------------------------------------------


async def _answer_when_asked(asks: wf.Asks, step: str, value: str) -> None:
    for _ in range(200):
        if step in asks.waiting("c1"):
            assert asks.answer("c1", step, value)
            return
        await asyncio.sleep(0.005)
    raise AssertionError("no question")


async def test_a_once_question_is_not_answered_by_an_earlier_allow_all_and_leaves_none_behind() -> None:
    asks = wf.Asks()
    first = asyncio.create_task(asks.ask("c1", "s1", "run1"))
    await _answer_when_asked(asks, "s1", "allow-all")
    assert await first == "allow" and asks.allowed_all("run1")
    assert await asks.ask("c1", "s2", "run1") == "allow"  # (a folder change: covered)
    once = asyncio.create_task(asks.ask("c1", "s3", "run1", once=True))
    await _answer_when_asked(asks, "s3", "deny")
    assert await once == "deny"

    fresh = wf.Asks()
    once = asyncio.create_task(fresh.ask("c1", "s1", "run2", once=True))
    await _answer_when_asked(fresh, "s1", "allow-all")
    assert await once == "allow" and not fresh.allowed_all("run2")


# ---------------------------------------------------------------------------
# Oracle 2.7.4: a reply is held to its word (oracle.claims)
# ---------------------------------------------------------------------------


async def test_an_ordinary_reply_is_held_to_what_it_says_it_did() -> None:
    from oracle import claims

    plan = await _kit().plan(_chat(web=False), from_pc=True, model_id=MODEL)
    # What can be done afterwards is asked for; "I'll remember that" counts for the call only.
    assert [p.tool for p in plan.promises] == ["set_reminder", "remember"]
    reminder, memory = plan.promises
    assert reminder.said("I've set a reminder for 3 PM.") and not reminder.said("I can set a reminder.")
    assert memory.said("I'll remember that.") and "set_reminder" in reminder.nudge
    # Everything else is pointed out under the reply.
    text = "I searched the web. I ran the code and it prints 42. I've set a reminder for 3 PM. I'll remember that."
    assert plan.check(text, []) == [claims.REMINDER.notice, claims.WEB.notice, claims.PROGRAM.notice]
    done = [{"tool": name, "status": "done"} for name in ("web_search", "run_python", "set_reminder")]
    assert plan.check(text, done) == [] and plan.check("Paris is the capital of France.", []) == []
    # Files are only spoken of as the PC's when a folder is connected to the chat.
    assert plan.check("I saved notes.txt and opened the folder.", []) == []

    # A model that can't use tools: nothing can be asked for, and the reply is still checked.
    plan = await _kit(tools=False).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert plan.tools == [] and plan.promises == []
    assert plan.check("I've set a reminder for 3 PM.", []) == [claims.REMINDER.notice]

    # A deed of the last replies is the one a reply means: nothing is asked for twice.
    chat = _chat(web=False)
    chat["messages"][:0] = [{"id": "m0", "role": "user", "content": "Remind me at 3."},
                            {"id": "m00", "role": "assistant", "content": "Done.",
                             "steps": [{"id": "s1", "tool": "set_reminder", "status": "done"}]}]
    plan = await _kit().plan(chat, from_pc=True, model_id=MODEL)
    assert [p.tool for p in plan.promises] == ["remember"]
    assert plan.check("As said, I've set a reminder for 3 PM.", []) == []

    # A council seat's request is not a reply.
    seat = await _kit().plan(_chat(web=False), from_pc=True, model_id=MODEL, seat=True)
    assert seat.promises == [] and seat.check is None


async def test_artifacts_and_folders_are_watched_when_they_are_on() -> None:
    from oracle import claims

    plan = await _kit(settings={"artifacts": True}).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert plan.check("I've created an artifact with the plan.", []) == [claims.ARTIFACT.notice]
    made = "I've created an artifact with the plan.\n\nArtifact: Plan\n```markdown\n# Plan\n```"
    assert plan.check(made, []) == []
    plan = await _kit().plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert plan.check("I've created an artifact with the plan.", []) == []

    kit = _kit()
    kit.folders = lambda chat: type("Kit", (), {"folders": [{"name": "Notes", "access": "edit"}]})()
    monkey = toolkit_mod.make_folder_tools
    toolkit_mod.make_folder_tools = lambda kit: [FakeTool("write_file", kind="folder"), FakeTool("open_file", kind="folder")]
    try:
        plan = await kit.plan(_chat(web=False), from_pc=True, model_id=MODEL)
    finally:
        toolkit_mod.make_folder_tools = monkey
    assert plan.check("I saved notes.txt. I also opened the folder.", []) == [claims.FILE_CHANGE.notice,
                                                                             claims.FILE_LOOK.notice]
    assert plan.check("I saved notes.txt.", [{"tool": "write_file", "status": "done"}]) == []
    assert all(p.tool != "write_file" for p in plan.promises)  # a file is never changed afterwards
