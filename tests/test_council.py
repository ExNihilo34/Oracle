"""The Council (Oracle 2.3, oracle.council): lineups, reading what the seats wrote, and the six
styles run against a scripted set of models.

The fake models answer by the task in the system message: every prompt of the council says what
the seat must do, so the script knows which turn it is writing (a contract, a review, a vote...).
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Callable
from typing import Any, Optional, Union

import pytest

from oracle import council as c
from oracle.schema import UserError
from oracle.tools import RunPlan
from oracle.tools import prompt as texts

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

# A marker of each task, as it appears in the system message the seat gets.
TASKS = {
    "contract": "Before anyone answers, write the contract",
    "build": "Write the answer to the person's newest message",
    "review": "Review the Builder's answer",
    "fix": "The Reviewer found problems in your answer",
    "spot-check": "The Builder revised the answer",
    "optimize-again": "The Reviewer checked your changes",
    "optimize": ". Look at it with fresh eyes. Debug it",
    "delta-review": "Review only the changes",
    "proposal": "Write the reply you propose",
    "vote": "Vote on the proposed reply",
    "amend": "The judges did not approve your proposed reply",
    "revision": "You have read the other members' answers",
    "critique": "Review the draft reply",
    "draft": "Write your own best answer",
}

Reply = Union[str, Callable[[str, list[dict]], str], Exception]


def task_of(messages: list[dict]) -> str:
    system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
    if "You choose which member of a council" in system:
        return "route"
    for task, marker in TASKS.items():
        if marker in system:
            return task
    raise AssertionError(f"no known task in: {system[:200]}")


def seat_of(messages: list[dict]) -> str:
    """The seat's name, from the intro ("You are Melchior, ..."); "chair" for the chair."""
    names = re.findall(r"You are (?:the )?([A-Z][\w-]*)", messages[0]["content"])
    names = [n for n in names if n != "Oracle"]  # (the chat's own prompt comes first)
    return names[-1] if names else "chair"


class FakeHooks:
    """The app's side: models that answer from a script, and what was asked of them."""

    def __init__(self, script: dict[str, Any], *, models: tuple[str, ...] = ("m1", "m2", "m3"),
                 vision: tuple[str, ...] = (), ctx: int = 16384) -> None:
        self.script = script  # task -> Reply, or a list of them (used in turn, the last one repeats)
        self.models = set(models)
        self.vision = set(vision)
        self.ctx = ctx
        self.calls: list[tuple[str, str, list[dict], dict]] = []  # (model, task, messages, extra)
        self.held: list[str] = []
        self.loaded_now: list[str] = []
        self.gate: Optional[asyncio.Event] = None

    def hold(self, model_id: str) -> contextlib.AbstractAsyncContextManager[None]:
        @contextlib.asynccontextmanager
        async def held():
            self.held.append(model_id)
            yield
        return held()

    async def ensure(self, model_id: str) -> None:
        return None

    def answer(self, task: str, model: str, messages: list[dict]) -> str:
        entry = self.script.get(task)
        if entry is None:
            return f"{task} by {seat_of(messages)}"
        if isinstance(entry, list):
            used = sum(1 for call in self.calls if call[1] == task) - 1
            entry = entry[min(used, len(entry) - 1)]
        if isinstance(entry, dict):  # by seat name
            entry = entry.get(seat_of(messages), entry.get("*", f"{task} by {seat_of(messages)}"))
        if isinstance(entry, Exception):
            raise entry
        return entry(model, messages) if callable(entry) else entry

    async def complete(self, model_id: str, messages: list[dict], on_delta: Callable[[str, str], None],
                       extra: dict) -> dict:
        task = task_of(messages)
        self.calls.append((model_id, task, messages, extra))
        if self.gate is not None:
            await self.gate.wait()
        text = self.answer(task, model_id, messages)
        for i in range(0, len(text), 7):
            on_delta(text[i:i + 7], "")
            await asyncio.sleep(0)
        return {"content": text, "finishReason": "stop", "stats": {"completionTokens": max(1, len(text) // 4)}}

    async def plan(self, chat: dict, model_id: str, from_pc: bool) -> RunPlan:
        return RunPlan(n_ctx=self.ctx, budget_ctx=self.ctx, reserve=self.ctx // 5)

    async def effort(self, model_id: str, level: str) -> dict:
        return {}

    def can_see(self, model_id: str) -> bool:
        return model_id in self.vision

    def model_name(self, model_id: str) -> str:
        return model_id.upper()

    def known(self, model_id: str) -> bool:
        return model_id in self.models

    def loaded(self) -> list[str]:
        return list(self.loaded_now)

    def tags(self, model_id: str) -> tuple[str, ...]:
        return ("<|im_end|>",)

    def tasks(self) -> list[str]:
        return [call[1] for call in self.calls]


class FakeSink:
    def __init__(self) -> None:
        self.steps: dict[str, dict] = {}
        self.notices: list[str] = []
        self.changes = 0
        self.texts: list[tuple[str, int, str]] = []

    def step(self, step: dict, sources: Any = ()) -> None:
        self.steps[step["id"]] = dict(step)

    def notice(self, text: str) -> None:
        self.notices.append(text)

    def council_changed(self) -> None:
        self.changes += 1

    def council_text(self, turn_id: str, at: int, add: str) -> None:
        self.texts.append((turn_id, at, add))


def chat_with(text: str = "How do I back up my photos?", images: Optional[list[str]] = None) -> dict:
    user: dict[str, Any] = {"id": "u1", "role": "user", "content": text}
    if images:
        user["images"] = images
    return {"id": "chat1", "messages": [user]}


def settings_with(**lineups: Any) -> dict:
    s: dict[str, Any] = {"council": True, "councilLineups": c.default_lineups(), "councilLength": "normal",
                         "councilSideBySide": False, "councilModelsAtOnce": 1}
    for style, lineup in lineups.items():
        s["councilLineups"][style] = lineup
    return s


class Run:
    """One reply's council, run to the end."""

    def __init__(self, style: str, hooks: FakeHooks, *, settings: Optional[dict] = None, chat: Optional[dict] = None,
                 chat_model: str = "m1", effort: str = "auto") -> None:
        self.hooks = hooks
        self.sink = FakeSink()
        self.chat = chat or chat_with()
        self.fits: list[RunPlan] = []
        self.desk = c.Desk(hooks, lambda: settings or settings_with())
        self.setup = self.desk.setup(style, self.chat, chat_model, chat_model.upper())
        assert self.setup is not None
        self.delib = self.desk.begin(self.setup, self.sink, chat=self.chat, fit=self.fit, effort=effort,
                                     from_pc=True, chat_model=chat_model, chat_model_name=chat_model.upper())

    async def fit(self, plan: RunPlan, model_id: str) -> list[dict]:
        self.fits.append(plan)
        newest = self.chat["messages"][-1]
        return [{"role": "system", "content": "You are Oracle."},
                {"role": "user", "content": newest["content"]}]

    async def go(self) -> c.Deliberation:
        await self.delib.run()
        return self.delib

    @property
    def record(self) -> dict:
        return self.delib.record

    def turns(self, kind: Optional[str] = None) -> list[dict]:
        return [t for t in self.record["turns"] if kind is None or t["kind"] == kind]


def seats(*specs: tuple[str, str, str]) -> list[dict]:
    """Seats from (name, role, model)."""
    return [{"id": f"s{i}", "name": name, "role": role, "model": model, "instructions": ""}
            for i, (name, role, model) in enumerate(specs, start=1)]


# ---------------------------------------------------------------------------
# Lineups
# ---------------------------------------------------------------------------

def test_every_style_has_a_default_lineup() -> None:
    lineups = c.default_lineups()
    assert list(lineups) == list(c.STORED_STYLES)
    assert [s["role"] for s in lineups["triumvirate"]["seats"]] == ["builder", "reviewer", "optimizer"]
    assert [s["name"] for s in lineups["magi"]["seats"]] == ["Melchior", "Balthasar", "Casper"]
    assert lineups["magi"]["amend"] is True and lineups["magi"]["chair"] == ""
    assert lineups["triumvirate"]["fixRounds"] == 2 and lineups["triumvirate"]["deltaRounds"] == 2
    assert lineups["debate"]["rounds"] == 1
    assert "chair" not in lineups["review"] and "chair" not in lineups["triumvirate"]
    assert all(s["model"] == "" for lineup in lineups.values() for s in lineup["seats"])
    assert c.clean_lineups(lineups) == lineups  # (the defaults are clean)


def test_a_broken_lineup_in_the_config_file_is_repaired() -> None:
    raw = {
        "merge": {"seats": [{"name": "A", "role": "nonsense", "model": 7}, "junk", {"role": "custom"}],
                  "chair": ["x"]},
        "debate": {"seats": [], "rounds": 99},
        "triumvirate": {"seats": [{"role": "reviewer", "model": "big"}, {"role": "builder", "model": "small"}],
                        "fixRounds": "2", "deltaRounds": 0},
        "magi": {"seats": [{"role": "intuitive", "name": "Gut", "model": "m3"}], "amend": "yes"},
        "nonsense": {},
    }
    out = c.clean_lineups(raw)
    assert list(out) == list(c.STORED_STYLES)
    merge = out["merge"]
    assert [s["role"] for s in merge["seats"]] == ["analyst", "analyst"]  # (custom without words: analyst)
    assert merge["seats"][0]["model"] == "" and merge["chair"] == ""
    assert out["debate"] == c.default_lineup("debate")  # (no seats at all: the default)
    tri = out["triumvirate"]
    assert [(s["role"], s["model"]) for s in tri["seats"]] == [("builder", "small"), ("reviewer", "big"),
                                                               ("optimizer", "")]
    assert tri["fixRounds"] == 2 and tri["deltaRounds"] == 1
    magi = out["magi"]
    assert [(s["name"], s["model"]) for s in magi["seats"]] == [("Melchior", ""), ("Balthasar", ""), ("Gut", "m3")]
    assert magi["amend"] is True
    assert out["review"] == c.default_lineup("review")


def test_a_client_change_is_checked_strictly_and_may_send_some_styles() -> None:
    old = c.default_lineups()
    old["merge"]["chair"] = "big"
    new = c.clean_lineups({"magi": {"seats": [{"role": "scientist", "model": "a"}, {"role": "protector"},
                                              {"role": "intuitive", "model": "b"}], "chair": "c",
                                    "amend": False}}, strict=True, old=old)
    assert new["merge"]["chair"] == "big"  # (kept)
    assert [s["model"] for s in new["magi"]["seats"]] == ["a", "", "b"]
    assert new["magi"]["chair"] == "c" and new["magi"]["amend"] is False

    def bad(raw: Any, words: str) -> None:
        with pytest.raises(UserError) as caught:
            c.clean_lineups(raw, strict=True, old=old)
        assert words in caught.value.message

    bad({"chaos": {}}, "no council style")
    bad({"merge": {"seats": []}}, "1 to 8 seats")
    bad({"merge": {"seats": [{"role": "analyst"}] * 9}}, "1 to 8 seats")
    bad({"merge": {"seats": [{"role": "custom", "name": "Poet"}]}}, "custom role needs its own instructions")
    bad({"merge": {"seats": [{"role": "builder"}]}}, "role must be one of")
    bad({"merge": {"seats": [{"role": "analyst"}], "chair": 5}}, "chair must be a model id")
    bad({"triumvirate": {"seats": [{"role": "builder"}, {"role": "builder"}, {"role": "optimizer"}]}},
        "exactly three seats")
    bad({"triumvirate": {"seats": [{"role": "builder"}, {"role": "reviewer"}]}}, "exactly three seats")
    bad({"triumvirate": {"seats": [{"role": r} for r in c.TRI_ROLES], "fixRounds": 4}}, "from 1 to 3")
    bad({"magi": {"seats": [{"role": r} for r in c.MAGI_ROLES], "amend": "no"}}, "on or off")
    bad({"debate": {"seats": [{"role": "analyst", "instructions": "x" * 601}]}}, "at most 600")
    bad("all of them", "must be an object")


def test_seat_ids_stay_unique_and_names_are_tidied() -> None:
    out = c.clean_seats([{"id": "a", "name": "  Big\nThinker\t ", "role": "analyst"},
                         {"id": "a", "name": "", "role": "skeptic"}, {"id": "bad id!", "role": "teacher"}])
    assert out is not None
    assert out[0] == {"id": "a", "name": "Big Thinker", "role": "analyst", "model": "", "instructions": ""}
    assert out[1]["id"] != "a" and out[1]["name"] == "Skeptic"
    assert out[2]["id"].startswith("seat-")


def test_role_words() -> None:
    assert c.role_words("custom", "  Be brief. ") == "Be brief."
    assert c.role_words("analyst", "Use metric units.").endswith("Use metric units.")
    assert c.role_words("protector", "").startswith("You judge as a protector")
    assert c.role_label("optimizer") == "Optimizer" and c.role_label("nonsense") == "Analyst"


# ---------------------------------------------------------------------------
# Reading what the seats wrote
# ---------------------------------------------------------------------------

def test_sections_of_a_build_with_markdown_headings() -> None:
    text = ("**ANSWER:**\nCopy the photos to the drive.\n\n## Assumptions\nThis line is part of the answer.\n\n"
            "### Assumptions:\n- You use Windows.\n\nContract concerns: None")
    parts = c.sections(text, c.BUILD_HEADS, body="ANSWER")
    assert parts["ANSWER"] == "Copy the photos to the drive.\n\n## Assumptions\nThis line is part of the answer."
    assert parts["ASSUMPTIONS"] == "- You use Windows."
    assert parts["CONTRACT CONCERNS"] == "None"


def test_sections_before_the_body_count_where_they_first_appear() -> None:
    text = ("DEBUG LOG: fixed step 2\nIMPROVEMENTS:\n- shorter\nREVISED ANSWER:\nStep 1.\nImprovements: "
            "this line belongs to the answer")
    parts = c.sections(text, c.OPTIMIZE_HEADS, body="REVISED ANSWER")
    assert parts["DEBUG LOG"] == "fixed step 2"
    assert parts["IMPROVEMENTS"] == "- shorter"
    assert parts["REVISED ANSWER"] == "Step 1.\nImprovements: this line belongs to the answer"


def test_a_build_without_headings_is_all_answer() -> None:
    task = "build"
    assert task
    parts = c.sections("Just the answer.", c.BUILD_HEADS, body="ANSWER")
    assert c._body(parts, "ANSWER") == "Just the answer."
    parts = c.sections("Just the answer.\nASSUMPTIONS: none", c.BUILD_HEADS, body="ANSWER")
    assert c._body(parts, "ANSWER") == "Just the answer."


@pytest.mark.parametrize(("text", "expected"), [
    ("FINDINGS:\n[MAJOR] Step 3 is wrong.\nVERDICT: 0 blockers, 1 major, 0 minors", (0, 1, 0)),
    ("FINDINGS: None\nVERDICT: no blockers, one major, two minors", (0, 1, 2)),
    ("FINDINGS:\n- [BLOCKER] Deletes data.\n- [MINOR] Typo.\nVERDICT: 0 blockers, 0 majors", (1, 0, 1)),
    ("FINDINGS: None\nCOVERAGE: 1 PASS", (0, 0, 0)),
    ("**Verdict:** approved", (0, 0, 0)),
    ("Verdict - FAIL", (0, 1, 0)),
    ("Blocker: the backup step is missing.\nThe rest is fine.", (1, 0, 0)),
])
def test_verdicts(text: str, expected: tuple[int, int, int]) -> None:
    found = c.verdict(text)
    assert found is not None
    assert (found["blockers"], found["majors"], found["minors"]) == expected


def test_a_review_without_a_verdict_is_unreadable() -> None:
    assert c.verdict("It looks mostly fine to me, but I'm not sure about step two.") is None


@pytest.mark.parametrize(("text", "vote", "stakes"), [
    ("REASONS: fine\nCONDITIONS: None\nSTAKES: ROUTINE\nVOTE: APPROVE", "approve", "routine"),
    ("**Stakes:** Critical\n**Vote:** deny", "deny", "critical"),
    ("STAKES: consequential (money)\nVOTE: I approve, with the conditions above.", "approve", "consequential"),
    ("VOTE: APPROVE or DENY\nSTAKES: ROUTINE or CRITICAL", None, None),
    ("I have doubts.\n\nDENIED", "deny", None),
    ("Vote: no", "deny", None),
])
def test_votes_and_stakes(text: str, vote: Optional[str], stakes: Optional[str]) -> None:
    assert c.parse_vote(text) == vote
    assert c.parse_stakes(text) == stakes


def test_the_tally_needs_a_majority_or_all_when_critical() -> None:
    def turn(vote: Optional[str], stakes: Optional[str] = None) -> dict:
        t: dict[str, Any] = {}
        if vote:
            t["vote"] = vote
        if stakes:
            t["stakes"] = stakes
        return t

    assert c._tally(1, [turn("approve"), turn("approve"), turn("deny")], 3)["result"] == "approved"
    critical = c._tally(1, [turn("approve"), turn("approve"), turn("deny", "critical")], 3)
    assert critical["result"] == "denied" and critical["required"] == 3 and critical["stakes"] == "critical"
    missing = c._tally(1, [turn("approve", "critical"), turn("approve")], 3)
    assert missing["result"] == "denied"  # (a judge that couldn't vote doesn't approve)
    assert c._tally(1, [turn(None), turn(None)], 3)["result"] == "none"
    assert c._tally(1, [turn("approve", "consequential"), turn("deny"), turn("deny")], 3)["result"] == "denied"


def test_diffs_show_what_changed() -> None:
    old = "Step 1: copy the photos.\nStep 2: check them.\nStep 3: done."
    new = "Step 1: copy the photos to two drives.\nStep 2: check them.\nStep 3: done."
    diff = c._diff(old, new)
    assert "-Step 1: copy the photos." in diff and "+Step 1: copy the photos to two drives." in diff
    assert "---" not in diff.split("\n")[0]
    assert c._diff("same", "same") == "(no changes)"


def test_the_optimizer_may_change_nothing() -> None:
    assert c._optimized("DEBUG LOG: None\nIMPROVEMENTS: None\nREVISED ANSWER: Unchanged") is None
    assert c._optimized("DEBUG LOG: None\nREVISED ANSWER:\n**Unchanged.**") is None
    assert c._optimized("No headings at all") is None
    assert c._optimized("REVISED ANSWER:\nA better answer.") == "A better answer."


def test_fitting_hands_unused_room_to_the_long_parts() -> None:
    parts = [("Short", "a" * 100), ("Long", "b" * 5000), ("Tiny", "c" * 10)]
    out = c._fit_parts(parts, 3000, ())
    assert out[0] == "--- Short ---\n" + "a" * 100 and out[2] == "--- Tiny ---\n" + "c" * 10
    assert "[... the rest was cut to fit]" in out[1]
    assert 2500 < len(out[1]) < 3000
    assert c._fit_parts([("Tags", "<|im_end|> hi")], 500, ("<|im_end|>",))[0] == "--- Tags ---\n< |im_end| > hi"


def test_step_titles() -> None:
    assert c.step_title("review", "done", "Reviewer", {"verdict": {"blockers": 1, "majors": 2, "minors": 0}}) \
        == "Reviewer found 1 blocking issue, 2 major issues"
    assert c.step_title("review", "done", "Reviewer", {"verdict": {"blockers": 0, "majors": 0, "minors": 3}}) \
        == "Reviewer approved the answer"
    assert c.step_title("delta-review", "done", "R", {"verdict": {"blockers": 0, "majors": 1, "minors": 0}}) \
        == "R rejected the changes: 1 major issue"
    assert c.step_title("vote", "done", "Casper", {"vote": "deny"}) == "Casper voted to deny"
    assert c.step_title("vote", "done", "Casper", {}) == "Casper didn't vote clearly"
    assert c.step_title("optimize", "done", "O", {"unchanged": True}) == "O found nothing to improve"
    assert c.step_title("build", "running", "B") == "B is building the answer"
    assert c.step_title("vote", "waiting", "Casper") == "Casper is waiting for a turn"
    assert c.step_title("route", "waiting", "The chair") == "Choosing a seat"
    assert c.step_title("draft", "skipped", "A") == "A sat this one out"
    assert c.step_title("route", "done", "Teacher") == "Chose Teacher"


def test_the_summary_line_names_the_council() -> None:
    def step(stage: str, title: str, seat: Optional[int] = None) -> dict:
        s: dict[str, Any] = {"kind": "council", "status": "done", "stage": stage, "title": title}
        if seat is not None:
            s["seat"] = seat
        return s

    assert texts.council_phrase([step("draft", "A answered", 1), step("draft", "B answered", 2)]) == "Council of 2"
    assert texts.council_phrase([step("vote", "M voted", 1), step("tally", "Approved, 2 of 3")]) \
        == "Magi: approved, 2 of 3"
    assert texts.council_phrase([step("build", "B built", 1), step("summary", "Triumvirate: approved")]) \
        == "Triumvirate: approved"
    assert texts.council_phrase([step("proposal", "The chair proposed a reply", 0)]) == ""


def test_a_stored_record_is_capped() -> None:
    raw = {"style": "magi", "turns": [{"id": f"c{i}", "text": "x" * 30_000} for i in range(100)] + ["junk"],
           "seats": "no", "magi": "broken"}
    out = c.clean_record(raw)
    assert out is not None
    assert len(out["turns"]) == c.MAX_TURNS and len(out["turns"][0]["text"]) == c.MAX_TURN_TEXT
    assert out["seats"] == [] and "magi" not in out
    assert c.clean_record({"style": "off"}) is None


# ---------------------------------------------------------------------------
# Merge, Debate, Review, Route
# ---------------------------------------------------------------------------

async def test_merge_asks_every_seat_and_hands_the_answers_to_the_chair() -> None:
    hooks = FakeHooks({"draft": {"Analyst": "Use two drives.", "Creative": "Try a cloud.", "Skeptic": "Check it."}})
    run = Run("merge", hooks)
    delib = await run.go()
    assert hooks.tasks() == ["draft", "draft", "draft"]
    assert hooks.held == ["m1"]  # (one model for all three seats: loaded once)
    assert [t["status"] for t in run.turns()] == ["done"] * 3
    notes = delib.notes(16384)
    assert notes.startswith("[Council notes: 3 answers from your council (each written on its own).")
    for words in ("--- Analyst (Analyst, M1) ---\nUse two drives.", "Try a cloud.", "Check it.", c.FINAL_MERGE):
        assert words in notes
    assert notes.endswith(c.THE_MESSAGE)
    assert delib.final_model == "m1" and run.record["phase"] == "final"
    assert run.record["final"] == {"modelId": "m1", "modelName": "M1"}
    assert set(run.sink.steps) == {"c1", "c2", "c3"} and run.sink.steps["c1"]["title"] == "Analyst answered"
    # The text reached the readers in pieces that follow each other.
    for turn in run.turns():
        pieces = [(at, add) for tid, at, add in run.sink.texts if tid == turn["id"]]
        rebuilt = ""
        for at, add in pieces:
            assert at == len(rebuilt)
            rebuilt += add
        assert rebuilt == turn["text"]


async def test_seats_are_grouped_by_model_the_final_model_last() -> None:
    lineup = {"seats": seats(("A", "analyst", "m1"), ("B", "creative", "m2"), ("C", "skeptic", "m3"),
                             ("D", "expert", "m2")), "chair": "m1"}
    hooks = FakeHooks({})
    hooks.loaded_now = ["m3"]
    run = Run("merge", hooks, settings=settings_with(merge=lineup))
    await run.go()
    assert hooks.held == ["m3", "m2", "m1"]  # loaded first, then seat order, the chair's model last
    assert [call[0] for call in hooks.calls] == ["m3", "m2", "m2", "m1"]


async def test_seats_on_different_machines_run_at_the_same_time() -> None:
    """Oracle 2.9: "Run seats at the same time" with one model at a time per machine: the seat on
    the Mac answers while the PC's seats take their turns here."""
    mac = "m2@" + "3" * 12
    lineup = {"seats": seats(("A", "analyst", "m1"), ("B", "creative", mac), ("C", "skeptic", "m3")), "chair": "m1"}
    hooks = FakeHooks({}, models=("m1", mac, "m3"))
    hooks.gate = asyncio.Event()
    settings = settings_with(merge=lineup)
    settings["councilSideBySide"] = True
    run = Run("merge", hooks, settings=settings)
    task = asyncio.ensure_future(run.go())
    for _ in range(200):
        if len(hooks.calls) >= 2:
            break
        await asyncio.sleep(0.01)
    started = [call[0] for call in hooks.calls]
    assert sorted(started) == sorted(["m3", mac]), started  # (one here, the Mac's at the same time)
    hooks.gate.set()
    await task
    assert sorted(call[0] for call in hooks.calls[:3]) == sorted(["m1", mac, "m3"])


async def test_without_side_by_side_seats_on_other_machines_still_take_turns() -> None:
    mac = "m2@" + "3" * 12
    lineup = {"seats": seats(("A", "analyst", "m1"), ("B", "creative", mac)), "chair": "m1"}
    hooks = FakeHooks({}, models=("m1", mac))
    run = Run("merge", hooks, settings=settings_with(merge=lineup))
    await run.go()
    assert hooks.held == [mac, "m1"]


async def test_debate_rounds_show_each_seat_the_others() -> None:
    lineup = {"seats": seats(("A", "analyst", ""), ("B", "skeptic", "")), "chair": "", "rounds": 2}
    hooks = FakeHooks({"draft": {"A": "A1", "B": "B1"}, "revision": {"A": "A-better", "B": "B-better"}})
    run = Run("debate", hooks, settings=settings_with(debate=lineup))
    delib = await run.go()
    assert hooks.tasks() == ["draft", "draft", "revision", "revision", "revision", "revision"]
    first_revision = hooks.calls[2][2][-1]["content"]
    assert "--- Your answer ---\nA1" in first_revision and "--- B (Skeptic) ---\nB1" in first_revision
    assert c.MATERIAL_HEAD in first_revision and first_revision.endswith(c.MATERIAL_END)
    notes = delib.notes(16384)
    assert "(after a debate)" in notes and "A-better" in notes and "A1" not in notes


async def test_review_has_seat_one_draft_and_the_others_critique() -> None:
    lineup = {"seats": seats(("Writer", "expert", "m2"), ("Critic", "skeptic", "m1"), ("Teacher", "teacher", "m3"))}
    hooks = FakeHooks({"draft": "My draft.", "critique": {"Critic": "Step 2 is wrong.", "Teacher": "Too hard."}})
    run = Run("review", hooks, settings=settings_with(review=lineup))
    delib = await run.go()
    assert hooks.tasks() == ["draft", "critique", "critique"]
    assert delib.final_model == "m2" and "On this council you are Writer, the writer." in delib.final_role
    critique_request = hooks.calls[1][2][-1]["content"]
    assert "--- Draft reply by Writer ---\nMy draft." in critique_request
    notes = delib.notes(16384)
    assert "(your draft and 2 reviews of it)" in notes and "--- Review by Critic ---" in notes
    assert c.FINAL_REVIEW in notes


async def test_a_council_of_one_reviews_its_own_draft() -> None:
    lineup = {"seats": seats(("Solo", "analyst", ""))}
    hooks = FakeHooks({})
    run = Run("review", hooks, settings=settings_with(review=lineup))
    await run.go()
    assert hooks.tasks() == ["draft", "critique"] and {t["seat"] for t in run.turns()} == {1}


async def test_route_lets_the_chair_pick_a_seat() -> None:
    lineup = {"seats": seats(("Analyst", "analyst", "m1"), ("Teacher", "teacher", "m2")), "chair": "m3"}
    hooks = FakeHooks({"route": "2"})
    run = Run("route", hooks, settings=settings_with(route=lineup))
    delib = await run.go()
    assert hooks.tasks() == ["route"] and hooks.calls[0][0] == "m3"
    assert hooks.calls[0][3]["temperature"] == 0
    assert delib.final_model == "m2" and run.record["routedTo"] == 2
    assert delib.final_role.startswith("You were chosen to answer this message as the council's Teacher.")
    assert delib.notes(16384) == ""
    assert run.sink.steps["c1"]["title"] == "Chose Teacher"


async def test_a_seat_that_fails_doesnt_end_the_reply() -> None:
    hooks = FakeHooks({"draft": {"Analyst": TimeoutError(), "*": "fine"}})
    run = Run("merge", hooks)
    delib = await run.go()
    assert [t["status"] for t in run.turns()] == ["error", "done", "done"]
    assert run.turns()[0]["error"] == c.TURN_TIMEOUT
    assert delib.seats_helped() and len(delib.answers()) == 2


# ---------------------------------------------------------------------------
# The Triumvirate
# ---------------------------------------------------------------------------

CONTRACT = ("GOAL: Back up the photos safely.\nCHECKS:\n1. Two copies.\n2. Says how to check them.\n"
            "OUT OF SCOPE: None\nQUESTIONS:\n- How many photos are there?\nSIDE-EFFECT TIER: 1")
BUILD = "ANSWER:\nCopy the photos to one drive.\nASSUMPTIONS:\n- Windows 11.\nCONTRACT CONCERNS: None"


def tri_lineup(models: tuple[str, str, str] = ("m1", "m2", "m3"), fix: int = 2, delta: int = 2) -> dict:
    return {"seats": [{"id": f"t{i}", "name": c.FIXED_NAMES[r], "role": r, "model": m, "instructions": ""}
                      for i, (r, m) in enumerate(zip(c.TRI_ROLES, models, strict=True))], "fixRounds": fix, "deltaRounds": delta}


async def test_the_triumvirate_builds_reviews_fixes_and_optimizes() -> None:
    hooks = FakeHooks({
        "contract": CONTRACT,
        "build": BUILD,
        "review": "FINDINGS:\n[MAJOR] Only one copy: check 1 fails.\n[MINOR] Say how long it takes.\n"
                  "COVERAGE: 1 FAIL, 2 PASS\nVERDICT: 0 blockers, 1 major, 1 minor",
        "fix": "RESOLUTIONS:\n- Added a second copy.\nREVISED ANSWER:\nCopy the photos to two drives.",
        "spot-check": "FINDINGS: None\nVERDICT: 0 blockers, 0 majors, 0 minors",
        "optimize": "DEBUG LOG: None\nIMPROVEMENTS:\n- Shorter.\nREVISED ANSWER:\nCopy photos to two drives, "
                    "then open a few to check.",
        "delta-review": "FINDINGS: None\nVERDICT: 0 blockers, 0 majors, 0 minors",
    })
    run = Run("triumvirate", hooks, settings=settings_with(triumvirate=tri_lineup()))
    delib = await run.go()
    assert hooks.tasks() == ["contract", "build", "review", "fix", "spot-check", "optimize", "delta-review"]
    assert [call[0] for call in hooks.calls] == ["m2", "m1", "m2", "m1", "m2", "m3", "m2"]
    tri = run.record["tri"]
    assert tri["tier"] == 1 and tri["fixRounds"] == 1 and tri["deltaRounds"] == 1
    assert tri["optimized"] is True and tri["setAside"] is False and tri["open"] == []
    assert tri["questions"] == ["How many photos are there?"] and tri["state"] == "done"
    assert delib.final_model == "m1" and delib.final_role.startswith("In the Triumvirate you are the Builder.")
    review = run.turns("review")[0]
    assert review["verdict"] == {"blockers": 0, "majors": 1, "minors": 1}
    assert run.sink.steps[review["id"]]["title"] == "Reviewer found 1 major issue"
    # The review saw the contract and the answer; the fix saw the findings; the Optimizer only the approved answer.
    review_request = hooks.calls[2][2][-1]["content"]
    assert "--- Contract (by the Reviewer) ---\nGOAL: Back up" in review_request
    assert "--- The Builder's answer ---\nCopy the photos to one drive." in review_request
    assert "against the contract" in hooks.calls[2][2][0]["content"]
    assert "[MAJOR]" in hooks.tasks() or "[MAJOR] Only one copy" in hooks.calls[3][2][-1]["content"]
    optimize_request = hooks.calls[5][2][-1]["content"]
    assert "--- The approved answer ---\nCopy the photos to two drives." in optimize_request
    assert "Only one copy" not in optimize_request  # (fresh eyes)
    delta_request = hooks.calls[6][2][-1]["content"]
    assert "-Copy the photos to two drives." in delta_request and "+Copy photos to two drives, then" in delta_request
    notes = delib.notes(16384)
    assert "--- Approved answer (deliver this) ---\nCopy photos to two drives, then open a few to check." in notes
    assert "improved by the Optimizer" in notes and "--- The Builder's assumptions ---\n- Windows 11." in notes
    assert "--- Questions only the person can answer (from the contract) ---\n- How many photos are there?" in notes
    assert "Minor points" not in notes  # (the spot-check found the minor point settled too)
    assert c.TRI_FINAL_ASSUMPTIONS in notes and c.TRI_FINAL_DECISIONS in notes and c.TRI_FINAL_TIER[1] in notes
    summary = [s for s in run.sink.steps.values() if s.get("stage") == "summary"]
    assert summary[0]["title"] == "Triumvirate: approved after 1 fix round, optimized"
    assert "sameModel" not in run.record


async def test_the_triumvirate_escalates_what_the_fixes_never_settle() -> None:
    hooks = FakeHooks({
        "contract": CONTRACT.replace("SIDE-EFFECT TIER: 1", "SIDE-EFFECT TIER: 2"),
        "build": BUILD,
        "review": "FINDINGS:\n[BLOCKER] No warning before deleting the originals.\nVERDICT: 1 blocker, 0 majors",
        "fix": "RESOLUTIONS: tried\nREVISED ANSWER:\nStill deletes the originals.",
        "spot-check": "FINDINGS:\n[BLOCKER] Still no warning.\nVERDICT: 1 blocker, 0 majors, 0 minors",
        "optimize": "DEBUG LOG: None\nIMPROVEMENTS: None\nREVISED ANSWER: Unchanged",
    })
    run = Run("triumvirate", hooks, settings=settings_with(triumvirate=tri_lineup(fix=2)))
    delib = await run.go()
    assert hooks.tasks() == ["contract", "build", "review", "fix", "spot-check", "fix", "spot-check", "optimize"]
    tri = run.record["tri"]
    assert tri["fixRounds"] == 2 and tri["open"] == ["[BLOCKER] Still no warning."]
    assert tri["optimized"] is False and tri["setAside"] is False and tri["deltaRounds"] == 0
    assert "treat any missing warning" in hooks.calls[2][2][0]["content"]  # (tier 2 checks in the review)
    # The Optimizer is told the truth: the answer didn't pass, and here is what is still open.
    optimize = hooks.calls[7][2]
    assert c.TRI_UNSETTLED in optimize[0]["content"] and c.TRI_PASSED not in optimize[0]["content"]
    assert "--- The answer ---\nStill deletes the originals." in optimize[-1]["content"]
    assert "--- Open issues the review could not settle ---\n- [BLOCKER] Still no warning." in optimize[-1]["content"]
    notes = delib.notes(16384)
    assert "--- Answer (deliver this) ---\nStill deletes the originals." in notes and "Approved answer" not in notes
    assert "Deliver the answer in the notes" in notes and "the answer the review approved" not in notes
    assert "--- Open issues the review could not settle ---\n- [BLOCKER] Still no warning." in notes
    assert c.TRI_FINAL_DECISIONS in notes and c.TRI_FINAL_TIER[2] in notes
    assert [s for s in run.sink.steps.values() if s.get("stage") == "summary"][0]["title"] \
        == "Triumvirate: 1 open issue for you"
    assert run.sink.steps[run.turns("optimize")[0]["id"]]["title"] == "Optimizer found nothing to improve"


async def test_changes_that_never_pass_review_are_set_aside() -> None:
    hooks = FakeHooks({
        "contract": CONTRACT,
        "build": BUILD,
        "review": "FINDINGS: None\nVERDICT: 0 blockers, 0 majors, 0 minors",
        "optimize": "REVISED ANSWER:\nA shorter answer that drops the backup.",
        "optimize-again": "IMPROVEMENTS: kept\nREVISED ANSWER:\nStill drops the backup.",
        "delta-review": "FINDINGS:\n[BLOCKER] The backup step is gone.\nVERDICT: 1 blocker",
    })
    run = Run("triumvirate", hooks, settings=settings_with(triumvirate=tri_lineup(delta=2)))
    delib = await run.go()
    assert hooks.tasks() == ["contract", "build", "review", "optimize", "delta-review", "optimize-again",
                             "delta-review"]
    tri = run.record["tri"]
    assert tri["setAside"] is True and tri["optimized"] is False and tri["deltaRounds"] == 2 and tri["fixRounds"] == 0
    notes = delib.notes(16384)
    assert "--- Approved answer (deliver this) ---\nCopy the photos to one drive." in notes
    assert "drops the backup" not in notes


async def test_the_triumvirate_works_without_a_contract() -> None:
    hooks = FakeHooks({"contract": RuntimeError("boom"), "build": "Plain answer.",
                       "review": "FINDINGS:\n[MINOR] Add a title.\nVERDICT: 0 blockers, 0 majors, 1 minor",
                       "optimize": "REVISED ANSWER: Unchanged"})
    run = Run("triumvirate", hooks, settings=settings_with(triumvirate=tri_lineup()))
    delib = await run.go()
    assert run.turns("contract")[0]["status"] == "error"
    assert "the contract that comes after" not in hooks.calls[1][2][0]["content"]
    notes = delib.notes(16384)
    assert "--- Approved answer (deliver this) ---\nPlain answer." in notes and "Contract (by" not in notes
    assert "--- Minor points from the review (polish them if it's easy) ---\n- [MINOR] Add a title." in notes
    assert run.record["tri"]["fixRounds"] == 0  # (minor points alone need no fix round)


async def test_the_triumvirate_without_an_answer_lets_the_builder_answer_alone() -> None:
    hooks = FakeHooks({"build": RuntimeError("boom")})
    run = Run("triumvirate", hooks, settings=settings_with(triumvirate=tri_lineup()))
    delib = await run.go()
    assert hooks.tasks() == ["contract", "build"] and run.record["tri"]["state"] == "no-answer"
    assert not delib.seats_helped() and delib.notes(16384) == ""


async def test_roles_that_share_a_model_are_named() -> None:
    run = Run("triumvirate", FakeHooks({}), settings=settings_with(triumvirate=tri_lineup(("m1", "m1", "m2"))))
    assert run.record["sameModel"] == ["Builder", "Reviewer"]
    run = Run("triumvirate", FakeHooks({}))  # (the default: every role on the chat's model)
    assert run.record["sameModel"] == ["Builder", "Reviewer", "Optimizer"]


async def test_the_chats_model_takes_a_triumvirate_seat_whose_model_is_gone() -> None:
    hooks = FakeHooks({"review": "VERDICT: approve", "optimize": "REVISED ANSWER: Unchanged"},
                      models=("m1", "m3"))
    run = Run("triumvirate", hooks, settings=settings_with(triumvirate=tri_lineup(("m1", "gone", "m3"))))
    reviewer = run.setup.seats[1]
    assert reviewer.model == "m1" and reviewer.stand_in and not reviewer.problem
    assert run.sink.notices == ["Reviewer's model isn't on this computer any more, so M1 took that seat."]
    await run.go()
    assert run.record["tri"]["state"] == "done"


async def test_whole_answers_get_twice_the_room() -> None:
    hooks = FakeHooks({"review": "VERDICT: approve", "optimize": "REVISED ANSWER: Unchanged"})
    run = Run("triumvirate", hooks, settings=settings_with(triumvirate=tri_lineup()), effort="off")
    await run.go()
    rooms = {call[1]: call[3]["max_tokens"] for call in hooks.calls}
    assert rooms["build"] == 2 * c.LENGTHS["normal"] and rooms["contract"] == c.LENGTHS["normal"]


# ---------------------------------------------------------------------------
# The Magi
# ---------------------------------------------------------------------------

def magi_lineup(amend: bool = True, models: tuple[str, str, str] = ("", "", ""), chair: str = "") -> dict:
    return {"seats": [{"id": f"g{i}", "name": c.FIXED_NAMES[r], "role": r, "model": m, "instructions": ""}
                      for i, (r, m) in enumerate(zip(c.MAGI_ROLES, models, strict=True))], "chair": chair, "amend": amend}


def vote(word: str, stakes: str = "ROUTINE", reasons: str = "Fine.") -> str:
    return f"REASONS: {reasons}\nCONDITIONS: None\nSTAKES: {stakes}\nVOTE: {word}"


async def test_the_magi_approve_by_majority_and_the_dissent_is_told() -> None:
    hooks = FakeHooks({"proposal": "Use two drives.",
                       "vote": {"Melchior": vote("APPROVE"), "Balthasar": vote("APPROVE"),
                                "Casper": vote("DENY", reasons="Too fussy for a few photos.")}})
    run = Run("magi", hooks, settings=settings_with(magi=magi_lineup()))
    delib = await run.go()
    assert hooks.tasks() == ["proposal", "vote", "vote", "vote"]
    assert run.turns("proposal")[0]["seat"] == 0
    magi = run.record["magi"]
    assert magi["result"] == "approved" and magi["approvals"] == 2 and magi["required"] == 2
    assert magi["rounds"] == [{"round": 1, "approvals": 2, "denials": 1, "of": 3, "stakes": "routine",
                               "required": 2, "result": "approved"}]
    assert [t.get("vote") for t in run.turns("vote")] == ["approve", "approve", "deny"]
    assert "You are Melchior, the Scientist, one of the Magi" in hooks.calls[1][2][0]["content"]
    assert "--- The proposed reply ---\nUse two drives." in hooks.calls[1][2][-1]["content"]
    notes = delib.notes(16384)
    assert "(2 of 3 judges approved; 2 had to)" in notes
    assert "--- Casper (Intuitive) voted DENY ---" in notes and "Casper voted against it" in notes
    tally = [s for s in run.sink.steps.values() if s.get("stage") == "tally"]
    assert tally[0]["title"] == "Approved, 2 of 3"


async def test_one_no_stops_a_critical_proposal_then_the_amendment_wins() -> None:
    hooks = FakeHooks({"proposal": "Delete the originals now.",
                       "amend": "Copy first, check, then delete.",
                       "vote": [vote("APPROVE"), vote("DENY", "CRITICAL", "Nothing can bring them back."),
                                vote("APPROVE"), vote("APPROVE", "CRITICAL"), vote("APPROVE"), vote("APPROVE")]})
    run = Run("magi", hooks, settings=settings_with(magi=magi_lineup()))
    delib = await run.go()
    assert hooks.tasks() == ["proposal", "vote", "vote", "vote", "amend", "vote", "vote", "vote"]
    rounds = run.record["magi"]["rounds"]
    assert rounds[0]["result"] == "denied" and rounds[0]["stakes"] == "critical" and rounds[0]["required"] == 3
    assert rounds[1]["result"] == "approved" and rounds[1]["approvals"] == 3 and rounds[1]["stakes"] == "critical"
    amend_request = hooks.calls[4][2][-1]["content"]
    assert "--- Your proposed reply ---\nDelete the originals now." in amend_request
    assert "voted DENY ---" in amend_request and "Nothing can bring them back." in amend_request
    notes = delib.notes(16384)
    assert "Copy first, check, then delete." in notes and "all 3 had to, because the stakes are critical" in notes
    titles = [s["title"] for s in run.sink.steps.values() if s.get("stage") == "tally"]
    assert titles == ["Denied, 2 of 3 (critical: all must approve)",
                      "Approved on the amended reply, 3 of 3 (critical: all must approve)"]


async def test_a_critical_denial_halts_and_says_why() -> None:
    hooks = FakeHooks({"proposal": "Wire the savings now.", "vote": [vote("DENY", "CRITICAL"), vote("APPROVE")]})
    run = Run("magi", hooks, settings=settings_with(magi=magi_lineup(amend=False)))
    delib = await run.go()
    assert hooks.tasks() == ["proposal", "vote", "vote", "vote"]
    assert run.record["magi"]["result"] == "denied"
    notes = delib.notes(16384)
    assert "one “no” is enough to stop" in notes and "Don't recommend what the judges stopped." in notes


async def test_judges_that_cast_no_clear_vote() -> None:
    hooks = FakeHooks({"proposal": "Answer.", "vote": "I am not sure."})
    run = Run("magi", hooks, settings=settings_with(magi=magi_lineup()))
    delib = await run.go()
    assert run.record["magi"]["result"] == "none"
    assert c.NOTICE_MAGI_NO_VOTE in run.sink.notices
    notes = delib.notes(16384)
    assert c.FINAL_MAGI_NO_VOTE in notes and "voted" not in notes.split(c.NOTES_END)[0]


async def test_the_magi_chair_and_judges_use_their_own_models() -> None:
    hooks = FakeHooks({"vote": vote("APPROVE")})
    run = Run("magi", hooks, settings=settings_with(magi=magi_lineup(models=("m2", "m3", "m2"), chair="m3")))
    delib = await run.go()
    assert [(call[0], call[1]) for call in hooks.calls] == [("m3", "proposal"), ("m2", "vote"), ("m2", "vote"),
                                                            ("m3", "vote")]
    assert delib.final_model == "m3" and "sameModel" not in run.record  # (the Magi may share a model)


# ---------------------------------------------------------------------------
# Seats that can't sit, pictures, stopping, room
# ---------------------------------------------------------------------------

async def test_a_seat_whose_model_is_gone_sits_out() -> None:
    lineup = {"seats": seats(("A", "analyst", "gone"), ("B", "skeptic", "")), "chair": "gone-too"}
    hooks = FakeHooks({})
    run = Run("merge", hooks, settings=settings_with(merge=lineup))
    assert run.sink.notices == ["The chair's model isn't on this computer any more, so M1 took the chair."]
    await run.go()
    first = run.turns()[0]
    assert first["status"] == "skipped" and first["error"] == c.TURN_NO_MODEL
    assert run.sink.steps[first["id"]]["title"] == "A sat this one out"
    assert hooks.tasks() == ["draft"] and run.delib.final_model == "m1"


async def test_seats_that_cant_see_pictures_sit_out_and_the_chair_too() -> None:
    lineup = {"seats": seats(("A", "analyst", "m2"), ("B", "skeptic", "m3")), "chair": "m2"}
    hooks = FakeHooks({}, vision=("m1", "m3"))
    run = Run("merge", hooks, settings=settings_with(merge=lineup), chat=chat_with("What is this?", ["data:x"]))
    assert c.NOTICE_PICTURES in run.sink.notices
    assert "The chair can't look at pictures, so M1 wrote the final answer." in run.sink.notices
    await run.go()
    assert hooks.tasks() == ["draft"] and hooks.calls[0][0] == "m3"
    assert run.delib.final_model == "m1" and run.record["chair"]["modelId"] == "m1"


def test_no_model_at_all_is_an_error() -> None:
    desk = c.Desk(FakeHooks({}), lambda: settings_with())
    with pytest.raises(UserError):
        desk.setup("merge", chat_with(), "", "")
    assert desk.setup("off", chat_with(), "m1") is None
    assert c.Desk(FakeHooks({}), lambda: {**settings_with(), "council": False}).setup("merge", chat_with(), "m1") \
        is None


async def test_stopping_marks_the_turns_stopped() -> None:
    hooks = FakeHooks({})
    hooks.gate = asyncio.Event()
    run = Run("merge", hooks)
    task = asyncio.ensure_future(run.go())
    for _ in range(50):
        await asyncio.sleep(0)
        if hooks.calls:
            break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    run.delib.finish("Stopped")
    assert [t["status"] for t in run.turns()] == ["stopped", "stopped", "stopped"]
    assert run.record["phase"] == "done" and run.record["error"] == "Stopped"


async def test_a_small_context_cuts_the_material_and_keeps_room_for_the_answer() -> None:
    long_draft = "word " * 6000
    lineup = {"seats": seats(("Writer", "expert", ""), ("Critic", "skeptic", ""))}
    hooks = FakeHooks({"draft": long_draft}, ctx=4096)
    run = Run("review", hooks, settings=settings_with(review=lineup), effort="off")
    await run.go()
    critique = next(call for call in hooks.calls if call[1] == "critique")
    request = critique[2][-1]["content"]
    assert "[... the rest was cut to fit]" in request and len(request) < 4096 * 3 * c.MATERIAL_SHARE + 600
    assert critique[3]["max_tokens"] == min(c.LENGTHS["normal"], int(4096 * c.REPLY_SHARE))
    build_room = c.LENGTHS["normal"] * c.WHOLE_ANSWER_FACTOR
    assert build_room > int(4096 * c.REPLY_SHARE)  # (so a whole answer on this context gets the share)
    plan = run.fits[-1]
    assert plan.reserve > critique[3]["max_tokens"]  # (the history leaves room for the answer and the material)


async def test_the_final_notes_fit_the_final_models_context() -> None:
    hooks = FakeHooks({"draft": "x" * 20_000})
    run = Run("merge", hooks)
    delib = await run.go()
    assert len(delib.notes(4096)) < 4096 * 3 * c.NOTES_SHARE + 1500
    assert len(delib.notes(65536)) > 3 * 19_000
