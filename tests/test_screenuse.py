"""The screen beside the other tools of an ordinary reply (oracle.screenuse, Oracle 3.12), and what the engine
learnt for it: once for each program, zoom, drag, hover, held keys, a second screen, and black boxes only where a
hidden window can be seen. With the ``FakeScreen``; nothing touches a real screen."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from oracle import screen, screenuse
from oracle.autopilot import Autopilot
from oracle.schema import UserError
from oracle.screen import WindowInfo, masked_parts, normalize_call, visible_parts
from oracle.tools import ToolResult
from oracle.tools import prompt as texts
from oracle.tools.loop import run_loop
from oracle.toolkit import RunPlan
from tests.fakes_screen import DESKTOP, NOTEPAD, FakeScreen, controller
from tests.fakes_tools import ScriptedCompleter, call, said, tool_context
from tests.test_screen import Sink, dark, picture_of

LOOK = {"action": "screenshot"}
CLICK = {"action": "left_click", "x": 500, "y": 500}
PAINT = WindowInfo(hwnd=202, title="Untitled - Paint", exe="mspaint", cls="MSPaintApp", rect=(0, 0, 300, 900))
TERMINAL = WindowInfo(hwnd=303, title="Terminal", exe="windowsterminal", cls="T", rect=(0, 0, 1920, 1080))


def make(tmp_path: Path, answers: list[Any] | None = None, *, mode: str = "ask", always: str = "",
         chat_answers: bool = False, idle: float = 90.0) -> tuple[FakeScreen, Any, screenuse.ScreenUse, list[str]]:
    fake = FakeScreen(answers=answers or [])
    ctl = controller(fake, tmp_path)
    ctl.auto = Autopilot(lambda: mode, lambda: always)
    notices: list[str] = []
    use = screenuse.ScreenUse(
        [screenuse.Place("Desk")],
        lambda _place: ctl.session("c0ffee00", task="Do it.", stop=notices.append, mixed=True, chat_answers=chat_answers),
        idle=idle)
    return fake, ctl, use, notices


async def steps(use: screenuse.ScreenUse, *calls: dict, ctx: Any = None) -> tuple[list[ToolResult], Any]:
    ctx = ctx or tool_context()
    async with use:
        out = [await use.run(args, ctx) for args in calls]
    return out, ctx


def asked(fake: FakeScreen) -> list[str]:
    return [v.what for v in {v.question: v for v in fake.views if v.phase == "asking"}.values()]


# -- the run ---------------------------------------------------------------------------------


async def test_nothing_runs_before_the_first_call_and_everything_ends_with_the_reply(tmp_path):
    fake, ctl, use, _ = make(tmp_path, ["allow"])
    async with use:
        assert not fake.started and not ctl.locked()
        await use.run(LOOK, tool_context())
        assert fake.started and ctl.locked()
    assert fake.finished == 1 and not ctl.locked()


async def test_the_run_ends_while_the_model_does_something_else(tmp_path):
    fake, ctl, use, notices = make(tmp_path, ["allow"], idle=0.02)
    ctx = tool_context()
    async with use:
        await use.run(LOOK, ctx)
        first = await use.run(CLICK, ctx)
        await asyncio.sleep(0.1)
        assert fake.finished == 1 and not ctl.locked()
        again = await use.run(CLICK, ctx)  # (a new run looks first, and the person isn't asked about Notepad again)
        assert again.text.startswith(screen.FIRST_LOOK)
        second = await use.run(CLICK, ctx)
    assert first.acted and second.acted and len(asked(fake)) == 1 and notices == []
    shots = [r.step["shot"] for r in (first, again, second)]
    assert len(set(shots)) == 3  # (no picture of the first run was written over)
    assert "after action 2." in second.image_note


async def test_the_person_stops_the_whole_reply(tmp_path):
    fake, _, use, notices = make(tmp_path, ["allow"])
    fake.esc_after = 1
    (_, _, after), _ = await steps(use, LOOK, CLICK, CLICK)
    assert notices == ["Screen control stopped: you pressed Esc."]  # (this stops the reply: oracle.app)
    assert not after.ok and len(fake.inputs) == 1


async def test_a_run_that_breaks_is_told_to_the_model_and_the_reply_goes_on(tmp_path):
    fake, ctl, use, _ = make(tmp_path)
    ctx = tool_context()
    async with use:
        await use.run(LOOK, ctx)
        fake.heartbeat = 1e9
        broken = await use.run(CLICK, ctx)
        assert not broken.end_run and "Screen control of Desk has ended in this reply" in broken.text
        assert not ctl.locked()
        later = await use.run(LOOK, ctx)
        assert not later.ok and "stop key" in later.text and fake.finished == 1


async def test_a_screen_that_cannot_start_is_told_to_the_model(tmp_path):
    fake, ctl, use, _ = make(tmp_path)
    fake.start_error = "No desktop."
    (failed,), _ = await steps(use, LOOK)
    assert not failed.ok and not failed.end_run and "The screen of Desk can't be used now" in failed.text
    assert not ctl.locked()


class Elsewhere:
    """A run on another machine, as ``reach.RemoteScreenSession`` behaves."""

    def __init__(self, log: list, place: screenuse.Place) -> None:
        self.log, self.place, self.actions, self.pictures = log, place, 0, 0

    async def __aenter__(self):
        if self.place.name == "Gone":
            raise UserError("Screen control was skipped: Gone didn't answer.")
        self.log.append(("open", self.place.name, self.actions, self.pictures))

    async def __aexit__(self, *exc):
        self.log.append(("close", self.place.name))

    async def step(self, args, ctx, *, image_role):
        assert "machine" not in args
        self.actions, self.pictures = self.actions + 1, self.pictures + 1
        return ToolResult("Done.", acted=True)


async def test_several_computers(tmp_path):
    log: list = []
    use = screenuse.ScreenUse([screenuse.Place("Desk"), screenuse.Place("Studio", "m2"), screenuse.Place("Gone", "m3")],
                              lambda place: Elsewhere(log, place))
    assert use.spec.parameters["properties"]["machine"]["enum"] == ["Desk", "Studio", "Gone"]
    out, _ = await steps(use, LOOK, {**LOOK, "machine": "studio"}, CLICK, {**CLICK, "machine": "Desk"},
                         {**LOOK, "machine": "Gone"}, {**LOOK, "machine": "Moon"})
    assert log == [("open", "Desk", 0, 0), ("close", "Desk"), ("open", "Studio", 0, 1), ("close", "Studio"),
                   ("open", "Desk", 1, 3), ("close", "Desk")]  # (without a name: where it was last)
    assert [r.ok for r in out] == [True, True, True, True, False, False]
    assert "Gone didn't answer" in out[4].text and out[5].invalid
    assert use.describe({**CLICK, "machine": "Studio"}, True)[0].endswith(" on Studio")


async def test_beside_other_tools_in_the_loop(tmp_path):
    """The loop: an ordinary reply with the tool, more actions than a screen run had, one click repeated."""
    fake, _, use, _ = make(tmp_path, ["allow"])
    script = [said(calls=[call("computer", args, f"call_{n}")]) for n, args in enumerate([LOOK] + [CLICK] * 20)]
    completer = ScriptedCompleter([*script, said("I clicked twenty times.")])
    plan = RunPlan(tools=[use], n_ctx=32_768, budget_ctx=32_768, reserve=4_096, tool_tokens=6_000, max_rounds=24,
                   shares=100, compact=True, keep_images=3, image_role=use.image_role, session=use,
                   call_content=screen.CALL_CONTENT, total_seconds=3_600.0)

    async def nothing() -> bool:
        return False

    async with plan.session:
        result = await run_loop(
            complete=completer, model_id="vision-model", history=[{"role": "user", "content": "Click twenty times."}],
            plan=plan, sink=Sink(), before_step=nothing,
            make_context=lambda budget_chars, more_room: tool_context(budget_chars=budget_chars, more_room=more_room))
    assert result["content"] == "I clicked twenty times."
    assert [name for name, _ in fake.inputs] == ["click"] * 20 and len(asked(fake)) == 1
    for request in completer.requests:
        pictures = sum(1 for m in request["messages"] if isinstance(m.get("content"), list)
                       for part in m["content"] if part.get("type") == "image_url")
        assert pictures <= 3  # (the older screenshots are taken out)


# -- once for each program --------------------------------------------------------------------


async def test_each_program_is_asked_about_once(tmp_path):
    fake, ctl, use, _ = make(tmp_path, ["allow", "allow"])
    fake.windows_list = [NOTEPAD, PAINT, DESKTOP]
    at_paint = {"action": "left_click", "x": 100, "y": 500}
    out, _ = await steps(use, LOOK, CLICK, CLICK, {"action": "type", "text": "hello"}, at_paint, at_paint)
    assert [r.acted for r in out] == [False, True, True, True, True, True]
    assert asked(fake) == ["Let Oracle use Notepad in this chat?", "Let Oracle use Paint in this chat?"]
    assert ctl.app_allowed("c0ffee00", "notepad") and not ctl.app_allowed("another1", "notepad")
    ctl.switched_off()
    assert not ctl.app_allowed("c0ffee00", "notepad")


async def test_a_no_holds_for_the_program_and_is_not_asked_again(tmp_path):
    fake, _, use, _ = make(tmp_path, ["skip", "allow"])
    out, _ = await steps(use, LOOK, CLICK, CLICK)
    assert out[1].refused and out[2].refused and not fake.inputs and len(asked(fake)) == 1


@pytest.mark.parametrize("mode", ["ask", "auto", "bypass"])
@pytest.mark.parametrize("title, always", [("Robinhood - Notepad", ""), ("Budget - Notepad", "budget")])
async def test_money_and_the_persons_own_list_are_asked_about_every_time(tmp_path, mode, title, always):
    fake, ctl, use, _ = make(tmp_path, ["skip", "skip"], mode=mode, always=always)
    ctl.allow_app("c0ffee00", "notepad")
    fake.windows_list[0] = fake.fg = NOTEPAD._replace(title=title)
    out, _ = await steps(use, LOOK, CLICK, CLICK)
    assert out[1].refused and out[2].refused and not fake.inputs and len(asked(fake)) == 2


async def test_deleting_is_asked_about_even_in_an_allowed_program(tmp_path):
    fake, ctl, use, _ = make(tmp_path, ["skip"])
    ctl.allow_app("c0ffee00", "notepad")
    out, _ = await steps(use, LOOK, {"action": "key", "text": "shift+delete"}, CLICK)
    assert out[1].refused and out[2].acted and len(asked(fake)) == 1


async def test_bypass_and_auto_ask_nothing_about_ordinary_programs(tmp_path):
    for mode in ("auto", "bypass"):
        fake, _, use, _ = make(tmp_path / mode, mode=mode)
        out, _ = await steps(use, LOOK, CLICK, {"action": "type", "text": "hello"})
        assert out[2].acted and asked(fake) == []


async def test_a_question_can_be_answered_in_the_chat_from_elsewhere(tmp_path):
    fake, ctl, use, _ = make(tmp_path, chat_answers=True)
    ctx = tool_context(from_pc=True)

    async def person() -> None:
        while not any(s.get("askId") for s in ctx.steps):  # noqa: ASYNC110 - (the fake clock)
            await asyncio.sleep(0)
        ask_id = next(s["askId"] for s in ctx.steps if s.get("askId"))
        assert ctl.acting()
        assert not ctl.answer("another1", ask_id, "allow") and not ctl.answer("c0ffee00", "nope", "allow")
        assert ctl.answer("c0ffee00", ask_id, "allow")

    (out, _), _ = await asyncio.wait_for(asyncio.gather(steps(use, LOOK, CLICK, ctx=ctx), person()), 10)
    assert out[1].acted and not ctl.acting()


async def test_at_the_pc_a_question_is_only_answered_on_the_bar(tmp_path):
    fake, ctl, use, _ = make(tmp_path, ["allow"])
    _, ctx = await steps(use, LOOK, CLICK)
    assert not any(s.get("askId") for s in ctx.steps)


# -- the new actions --------------------------------------------------------------------------


@pytest.mark.parametrize("args, sent", [
    ({"action": "mouse_move", "x": 500, "y": 500}, ("hover", (960, 540))),
    ({"action": "triple_click", "x": 500, "y": 500}, ("click", (960, 540, "left", 3))),
    ({"action": "middle_click", "x": 500, "y": 500}, ("click", (960, 540, "middle", 1))),
    ({**CLICK, "text": "ctrl"}, ("click", (960, 540, "left", 1, (0x11,)))),
    ({"action": "scroll", "x": 500, "y": 500, "direction": "right"}, ("scroll", (960, 540, 3, "sideways"))),
    ({"action": "hold_key", "text": "down", "amount": 2}, ("hold", ((0x28,), 2.0))),
    ({"action": "drag", "x": 500, "y": 500, "x2": 600, "y2": 600}, ("drag", (960, 540, 1152, 648))),
])
async def test_new_actions_reach_the_screen(tmp_path, args, sent):
    fake, _, use, _ = make(tmp_path, mode="bypass")
    (_, done), _ = await steps(use, LOOK, args)
    assert done.acted, done.text
    assert fake.inputs == [sent]


async def test_a_key_several_times_and_several_lines(tmp_path):
    fake, _, use, _ = make(tmp_path, mode="bypass")
    out, _ = await steps(use, LOOK, {"action": "key", "text": "down", "amount": 4},
                         {"action": "type", "text": "one\ntwo"})
    assert out[1].acted and out[2].acted
    assert [a for n, a in fake.inputs if n == "press"][:4] == [((0x28,),)] * 4
    assert fake.typed.replace("\n", "") == "onetwo" and ("press", ((0x0D,),)) in fake.inputs


async def test_a_drag_counts_where_it_ends(tmp_path):
    fake, _, use, _ = make(tmp_path, mode="bypass")
    keepass = WindowInfo(hwnd=9, title="Database", exe="keepass", cls="K", rect=(0, 0, 200, 900))
    fake.windows_list = [NOTEPAD, keepass, DESKTOP]
    (_, done), _ = await steps(use, LOOK, {"action": "drag", "x": 500, "y": 500, "x2": 50, "y2": 500})
    assert done.refused and "KeePass" in done.text and fake.inputs == []
    fake, _, use, _ = make(tmp_path / "2", ["allow"])
    fake.windows_list = [NOTEPAD, PAINT, DESKTOP]
    (_, done), _ = await steps(use, LOOK, {"action": "drag", "x": 500, "y": 500, "x2": 50, "y2": 500})
    assert done.acted and asked(fake) == ["Let Oracle use Notepad and Paint in this chat?"]


async def test_zoom_shows_a_part_and_does_nothing(tmp_path):
    fake, _, use, _ = make(tmp_path)
    out, _ = await steps(use, LOOK, {"action": "zoom", "x": 500, "y": 500})
    assert out[1].ok and not out[1].acted and out[1].images and out[1].text.startswith(screen.ZOOMED)
    assert fake.inputs == [] and asked(fake) == []
    assert normalize_call({"action": "zoom"}) == screen.MSG_ZOOM_NEEDS


async def test_zoom_keeps_hidden_windows_hidden(tmp_path):
    fake, _, use, _ = make(tmp_path)
    fake.windows_list = [TERMINAL, DESKTOP]
    out, _ = await steps(use, LOOK, {"action": "zoom", "x": 500, "y": 500})
    assert screen.black_share(picture_of(out[1])) > 0.95


async def test_a_click_that_does_nothing_is_told_and_the_run_goes_on(tmp_path):
    fake, _, use, notices = make(tmp_path, mode="bypass")
    fake.changes = False
    out, _ = await steps(use, LOOK, *[CLICK] * 6)
    told = [r for r in out if "the screen did not change" in r.text]
    assert told and not any(r.end_run for r in out) and notices == []


# -- a second screen, and what is hidden ---------------------------------------------------------


async def test_the_second_screen(tmp_path):
    fake, _, use, _ = make(tmp_path, mode="bypass")
    fake.more_screens = [(-1080, 0, 0, 1920)]
    beside = WindowInfo(hwnd=7, title="Notes", exe="notepad", cls="Notepad", rect=(-1080, 0, 0, 1920))
    fake.windows_list = [NOTEPAD, beside, DESKTOP]
    out, _ = await steps(use, LOOK, {**LOOK, "screen": 2}, CLICK, {**LOOK, "screen": 3})
    assert "This is screen 1 of 2." in out[0].text and "This is screen 2 of 2." in out[1].text
    assert picture_of(out[1]).height > picture_of(out[1]).width
    assert out[2].acted and fake.inputs[0][1][:2] == (-540, 960)
    assert not out[3].ok and "There is no screen 3" in out[3].text


def test_visible_parts():
    assert visible_parts((0, 0, 10, 10), []) == [(0, 0, 10, 10)]
    assert visible_parts((0, 0, 10, 10), [(0, 0, 10, 10)]) == []
    rest = visible_parts((0, 0, 10, 10), [(2, 2, 8, 8)])
    assert sum((c - a) * (d - b) for a, b, c, d in rest) == 64
    assert visible_parts((0, 0, 10, 10), [(20, 20, 30, 30)]) == [(0, 0, 10, 10)]


def test_a_hidden_window_is_black_only_where_it_can_be_seen():
    whole = (0, 0, 1920, 1080)
    covering = NOTEPAD._replace(rect=whole)
    assert masked_parts([covering, TERMINAL, DESKTOP], (), whole) == []
    ((win, parts),) = masked_parts([TERMINAL, covering], (), whole)
    assert win is TERMINAL and parts == [whole]
    # A window that can be seen through covers nothing.
    assert masked_parts([covering._replace(solid=False), TERMINAL], (), whole)[0][1] == [whole]


async def test_a_terminal_behind_the_app_does_not_black_out_the_picture(tmp_path):
    """Oracle up to 3.11 painted the whole rectangle of a hidden window, also where another one is on top."""
    fake, _, use, _ = make(tmp_path)
    fake.windows_list = [NOTEPAD, TERMINAL, DESKTOP]
    (look,), _ = await steps(use, LOOK)
    picture = picture_of(look)
    w, h = picture.size
    assert not dark(picture, w // 2, h // 2)  # Notepad, in front
    assert dark(picture, 20, 20)  # the terminal beside it


# -- what the model is told -----------------------------------------------------------------------


def test_the_house_note_has_the_reason():
    assert "but not in this reply: it is off." in texts.NO_SCREEN_NOTE.format(why="it is off")


async def test_the_question_for_a_program_shows_a_command(tmp_path):
    """What would be typed has to be seen, and it needs F8 held; other readers see how long it is."""
    text = "powershell -c calc"
    fake, _, use, _ = make(tmp_path, ["skip"])
    _, ctx = await steps(use, LOOK, {"action": "type", "text": text})
    view = next(v for v in fake.views if v.phase == "asking")
    assert view.risky and text in view.what and "Notepad" in view.what
    [step] = [s for s in ctx.steps if s.get("status") == "waiting"]
    assert text not in step["public"]["ask"] and "18 characters" in step["public"]["ask"]
