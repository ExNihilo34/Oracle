"""Oracle 3.3: working on the person's other machines (oracle.reach, the "reach" service of
oracle.cluster, the routing in oracle.tools.folders, the chat answers of oracle.screen).

Two machines throughout: the Mac mini keeps the chats and runs the replies; the Gaming PC is
the one that is worked on. The PC's side is a real ``ReachGate`` over real files (and a fake
screen); the Mac mini's side a real ``Reach``. The sealed link between the two is real in the
tests at the end and a stand-in (``Link``) elsewhere. See docs/dev/REACH.md."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import aiohttp
import pytest

from oracle import cluster as c
from oracle import reach as reach_mod
from oracle import risks
from oracle import screen as screen_mod
from oracle import workfolders as wf
from oracle.autopilot import Autopilot
from oracle.schema import UserError
from oracle.screenuse import Place, ScreenUse
from oracle.tools import ToolResult
from oracle.tools.folders import MSG_TWO_COMPUTERS, FolderKit, make_folder_tools
from tests.fakes_screen import FakeClock, FakeScreen, controller
from tests.fakes_tools import tool_context
from tests.test_cluster import Machine, pair
from tests.test_workfolders import ENV, tmp_path  # noqa: F401 (tmp_path: folders outside system folders)

MAC_ID = "c0ffee0123456789abcdef0123456789"
PC_ID = "badc0de0123456789abcdef012345678"
LOOK = {"action": "screenshot"}
CLICK = {"action": "click", "x": 500, "y": 500}


class PatientClock(FakeClock):
    """A clock for questions that are answered from the other machine: a sleep still moves the
    clock on at once, but lets a moment of real time pass, so the answer can arrive."""

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += max(0.0, float(seconds))
        await asyncio.sleep(0.002)


class Link:
    """What ``Reach`` needs of a ``cluster.HelperLink``: the Gaming PC as the Mac mini sees it."""

    def __init__(self, gate: reach_mod.ReachGate, user: Any, *, name: str = "Gaming PC", machine: str = PC_ID) -> None:
        self.helper = SimpleNamespace(id=machine, name=name, enabled=True)
        self.online = True
        self.poked = 0
        self.gate, self.user = gate, user
        self.reach_port, self.reach_token, self.reach = 0, "", {}
        self.poll()

    def poll(self) -> None:
        """As the status question every five seconds: what the PC offers now."""
        offer = self.gate.offer(self.user)
        self.reach_port = offer["port"] if offer else 0
        self.reach_token = offer["token"] if offer else ""
        self.reach = {"folders": offer["folders"], "screen": offer["screen"]} if offer else {}

    def reaches(self) -> bool:
        return self.online and bool(self.reach_token) and bool(self.reach_port)

    def poke(self) -> None:
        self.poked += 1


class Two:
    """The Gaming PC (its folders, its history, its gate) and the Mac mini (its ``Reach``)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.notes = root / "home" / "Notes"
        (self.notes / "2026").mkdir(parents=True)
        (self.notes / "todo.txt").write_bytes(b"milk\nbread\neggs\n")
        (self.notes / "2026" / "plan.md").write_text("# Plan\nVisit the coast in June.\n", encoding="utf-8")
        (root / "pc-data").mkdir()
        self.settings = {"shareFolders": True, "shareScreen": False}
        self.pc_store = wf.FolderStore(root / "pc-data" / "folders.json", protected=[str(root / "pc-data")],
                                       home=str(root / "home"), environ=ENV)
        self.folder = self.pc_store.add(str(self.notes), "edit")
        self.pc_history = wf.History(root / "pc-data" / "history")
        self.pc_asks = wf.Asks()
        self.pc_changes: list[int] = []
        self.gate = reach_mod.ReachGate(
            folders_on=lambda: self.settings["shareFolders"], folder_list=self.pc_store.list,
            folder_kit=self.pc_kit, asks=self.pc_asks, undo=self.pc_undo,
            screen_on=lambda: self.settings["shareScreen"], on_change=lambda: self.pc_changes.append(1),
            name=lambda: "Gaming PC")
        self.user = c.User(id=MAC_ID, name="Mac mini", secret=b"s" * 32)
        self.mac_asks = wf.Asks()
        self.links: list[Link] = []
        self.reach = reach_mod.Reach(links=lambda: self.links, asks=self.mac_asks,
                                     changes_path=root / "mac-data" / "remote-changes.json",
                                     shots_dir=root / "mac-data" / "screens")
        (root / "mac-data").mkdir()

    def pc_kit(self, folders: list[dict]) -> FolderKit:
        return FolderKit(folders=folders, history=self.pc_history, asks=self.pc_asks, ask_mode="changes",
                         temp_dir=self.root / "pc-data" / "tmp")

    async def pc_undo(self, change: str) -> dict:
        return await asyncio.to_thread(self.pc_history.undo, change, [f["path"] for f in self.pc_store.list()])

    async def start(self) -> Link:
        await self.gate.start()
        link = Link(self.gate, self.user)
        self.links.append(link)
        return link

    def mac_kit(self, own: Optional[list[dict]] = None) -> FolderKit:
        """The Mac mini's kit for a reply with every folder the PC offers (and ``own``)."""
        own = own or []
        elsewhere = self.reach.folders([f["name"] for f in own])
        kit = FolderKit(folders=own + elsewhere, history=wf.History(self.root / "mac-data" / "history"),
                        asks=self.mac_asks, ask_mode="changes", temp_dir=self.root / "mac-data" / "tmp")
        kit.remote = self.reach.runner(elsewhere)
        return kit

    def tools(self, own: Optional[list[dict]] = None) -> dict[str, Any]:
        return {t.spec.name: t for t in make_folder_tools(self.mac_kit(own))}

    def answering(self, answer: Optional[str], **kw: Any):
        """A ToolContext on the Mac mini whose questions the person answers at once in the chat
        (``None``: nobody answers)."""
        def update(**fields: Any) -> None:
            ctx.steps.append(fields)
            if answer and fields.get("status") == "waiting" and fields.get("askId"):
                asyncio.get_running_loop().call_soon(self.mac_asks.answer, ctx.chat_id, "s1", answer, fields["askId"])

        ctx = tool_context(update_step=lambda **f: update(**f), **kw)
        ctx.steps = []  # type: ignore[attr-defined]
        ctx.step_id = "s1"
        return ctx


@pytest.fixture
async def two(tmp_path: Path):  # noqa: F811
    t = Two(tmp_path)
    yield t
    await t.reach.close()
    await t.gate.stop()


# ---------------------------------------------------------------------------
# Names and shapes
# ---------------------------------------------------------------------------


def test_a_folder_on_another_machine_has_that_machines_id_in_its_own() -> None:
    fid = reach_mod.remote_folder_id(PC_ID, "0123456789ab")
    assert fid == f"{PC_ID}.0123456789ab" and reach_mod.split_folder_id(fid) == (PC_ID, "0123456789ab")
    for bad in ("0123456789ab", f"{PC_ID}.", f"{PC_ID}.0123456789AB", f"{PC_ID}.0123456789ab/..", None, 7):
        assert reach_mod.split_folder_id(bad) == ("", "")


def test_only_what_has_the_expected_shape_is_taken_from_the_other_machine() -> None:
    assert not reach_mod.result_in({"ok": True}).ok and not reach_mod.result_in("x").ok
    got = reach_mod.result_in({
        "text": "Done.", "ok": True, "acted": 1, "summary": "s" * 500, "end_run": 7,
        "images": ["data:image/jpeg;base64,AAAA", "http://example.org/x.jpg", "data:image/png;base64,AAAA", 3],
        "step": {"change": "../../etc", "detail": "d" * 500, "shot": "abc/1", "title": "Mine", "typed": 4, "diff": True}})
    assert got.ok and got.text == "Done." and not got.acted and len(got.summary) == 200 and got.end_run == ""
    assert got.images == ["data:image/jpeg;base64,AAAA"]
    assert got.step == {"detail": "d" * 200, "shot": "abc/1", "typed": 4}
    assert reach_mod.result_in({"text": "x", "ok": True, "step": {"change": "0123456789ab"}}).step == {"change": "0123456789ab"}
    assert reach_mod.step_in({"status": "done", "ask": "Change it?", "askId": "zz", "askKind": "other", "title": "x"}) \
        == {"ask": "Change it?"}
    assert reach_mod.step_in({"status": "waiting", "askId": "ab12", "askKind": "pause"}) \
        == {"status": "waiting", "askId": "ab12", "askKind": "pause"}
    assert reach_mod.step_in(None) == {}


def test_what_a_machine_offers_is_sealed_and_cleaned() -> None:
    secret = b"k" * 32
    real = "0123456789abcdef" * 3  # (as long as reach.py makes them: of five letters, the wrong key gives five
    #                                 other letters once in 140 times, and that looks like a token)
    nonce, key = c.seal_router_key(secret, real, c.REACH_KEY_INFO)
    raw = {"on": True, "keyNonce": nonce, "key": key, "screen": {"on": True, "why": "the  screen\nis locked"},
           "folders": [{"id": "0123456789ab", "name": "Notes\u202e", "access": "edit"}, {"id": "../x", "name": "Bad"},
                       {"id": "abcdefabcdef", "name": "", "access": "edit"}, "x",
                       {"id": "abcdefabcdef", "name": "Photos", "access": "anything"}]}
    token, offer = c.read_reach(secret, raw)
    assert token == real
    assert [(f["id"], f["access"]) for f in offer["folders"]] == [("0123456789ab", "edit"), ("abcdefabcdef", "read")]
    assert "\u202e" not in offer["folders"][0]["name"]
    assert offer["screen"] == {"on": True, "why": "the screen is locked"}
    assert c.read_reach(secret, {**raw, "on": False}) == ("", {})
    assert c.read_reach(b"x" * 32, raw) == ("", {})  # (another machine's secret opens nothing)
    hn, hk = c.seal_router_key(secret, real, c.HOME_KEY_INFO)
    assert c.read_reach(secret, {**raw, "keyNonce": hn, "key": hk}) == ("", {})  # (nor does a chats token)
    assert c.read_reach(secret, None) == ("", {})


# ---------------------------------------------------------------------------
# Folders
# ---------------------------------------------------------------------------


async def test_the_other_machines_folders_are_listed_under_a_name_of_their_own(two: Two) -> None:
    link = await two.start()
    assert two.reach.machines() == [{"id": PC_ID, "name": "Gaming PC", "online": True, "shares": True, "folders": 1,
                                     "screen": False, "screenWhy": "", "commands": False, "commandsAway": False}]
    (listed,) = two.reach.folders()
    assert listed == {"id": f"{PC_ID}.{two.folder['id']}", "name": "Notes on Gaming PC", "access": "edit",
                      "remote": PC_ID, "machine": "Gaming PC", "there": "Notes", "path": ""}
    # A name this machine already uses is never given twice: the model writes paths with it.
    assert [f["name"] for f in two.reach.folders(["notes on gaming pc"])] == ["Notes on Gaming PC 2"]
    assert two.reach.clean_ids([listed["id"], two.folder["id"], 5, "x"]) == [listed["id"]]
    assert two.reach.in_use({"folders": [listed["id"]]}) == [listed]
    assert two.reach.in_use({"folders": [two.folder["id"]]}) == []
    # Switched off on the PC: nothing is offered any more, and the folder is not in a reply.
    two.settings["shareFolders"] = False
    link.poll()
    assert two.reach.folders() == [] and two.reach.in_use({"folders": [listed["id"]]}) == []
    assert two.reach.machines()[0]["shares"] is False
    link.online = False
    assert two.reach.machines()[0]["online"] is False


async def test_reading_and_finding_in_a_folder_on_another_machine(two: Two) -> None:
    await two.start()
    tools = two.tools()
    listed = await tools["list_folder"].run({"path": "Notes on Gaming PC"}, tool_context())
    assert listed.ok and "todo.txt" in listed.text and "2026" in listed.text
    opened = await tools["open_file"].run({"path": "Notes on Gaming PC/todo.txt"}, tool_context())
    assert opened.ok and "milk" in opened.text and "bread" in opened.text
    found = await tools["find_in_folder"].run({"query": "coast", "path": "Notes on Gaming PC"}, tool_context())
    assert found.ok and "plan.md" in found.text
    missing = await tools["open_file"].run({"path": "Notes on Gaming PC/nope.txt"}, tool_context())
    assert not missing.ok
    # A path that leaves the folder is refused by the PC itself.
    outside = await tools["open_file"].run({"path": "Notes on Gaming PC/../../pc-data/folders.json"}, tool_context())
    assert not outside.ok and "folders.json" not in outside.text.replace("pc-data/folders.json", "")


async def test_auto_answers_where_the_chat_is_and_the_other_machine_never_by_itself(two: Two) -> None:
    await two.start()
    two.reach.auto = Autopilot(mode=lambda: "auto")
    edit = {"path": "Notes on Gaming PC/todo.txt", "old_text": "milk", "new_text": "oat milk"}
    ctx = two.answering(None, user_texts=["Put oat milk on the list"])
    result = await two.tools()["edit_file"].run(edit, ctx)
    assert result.ok, result.text
    assert (two.notes / "todo.txt").read_bytes() == b"oat milk\nbread\neggs\n"
    assert not [s for s in ctx.steps if s.get("status") == "waiting"]
    allowed = [s for s in ctx.steps if s.get("auto") is True]
    assert len(allowed) == 1 and "oat milk" in allowed[0]["diff"]
    assert await two.reach.undo(result.step["change"])

    ctx = two.answering("deny", user_texts=["Put oat milk on the list"])
    assert not (await two.tools()["delete_file"].run({"path": "Notes on Gaming PC/2026"}, ctx)).ok
    assert [s.get("autoWhy") for s in ctx.steps if s.get("status") == "waiting"] == [risks.WHY["delete"]]
    assert (two.notes / "2026").is_dir()

    two.reach.auto = Autopilot(mode=lambda: "ask")
    ctx = two.answering("deny")
    assert not (await two.tools()["edit_file"].run(edit, ctx)).ok
    assert "autoWhy" not in [s for s in ctx.steps if s.get("status") == "waiting"][0]


async def test_a_machine_that_does_not_say_what_is_risky_has_its_question_read_here(two: Two) -> None:
    """(An Oracle before 3.8: its questions carry no ``risk``.)"""
    two.reach.auto = Autopilot(mode=lambda: "auto", always_ask=lambda: "ledger")

    def risk(tool: str, ask: str, said: str = "", *, screen: bool = False, **fields) -> str:
        return two.reach._risk(said, {"ask": ask, **fields}, tool, {}, screen=screen)

    assert risk("edit_file", "Change Notes/a.txt?") == "" and risk("edit_file", "Something else?") == "unknown"
    assert risk("delete_file", "Delete the folder Notes/2026 and the 3 files in it?") in ("delete", "unknown")
    assert risk("run_command", "Run this command?", code="git status") == ""
    assert risk("run_command", "Run this command?", code="python main.py") == "hidden"  # (what that starts can't be seen from here)
    assert risk("run_command", "Run this command?", code="rm -rf x") == "delete"
    assert risk("run_command", "Run this command?", "none", code="rm -rf x") == ""  # (that machine knows best)
    assert risk("run_command", "Run this command?", "none", code="python Ledger/a.py") == "listed"
    assert risk("", "Chrome · My Bank\nClick here?", screen=True) == "money"
    assert risk("", "Notepad\nClick here?", screen=True) == "unknown" and risk("", "Click?", "none", screen=True) == ""
    assert reach_mod.step_in({"risk": "delete"}) == {"risk": "delete"} and reach_mod.step_in({"risk": "No!"}) == {}


def test_a_question_is_read_only_when_it_names_its_paths() -> None:
    move = {"path": "Notes/a.txt", "to": "Notes/b.txt"}
    assert reach_mod.paths_asked("move_file", "Move Notes/a.txt to Notes/b.txt?", move) == ["Notes/a.txt", "Notes/b.txt"]
    assert reach_mod.paths_asked("move_file", "Move Notes/a.txt to Notes/b.txt/a.txt?", move) == []
    assert reach_mod.paths_asked("edit_file", "Change Notes/a.txt?", {}) == ["Notes/a.txt"]
    assert reach_mod.paths_asked("edit_file", "Delete Notes/a.txt?", {}) == []


async def test_a_change_is_asked_in_the_chat_made_on_the_other_machine_and_can_be_undone(two: Two) -> None:
    await two.start()
    ctx = two.answering("allow")
    result = await two.tools()["edit_file"].run(
        {"path": "Notes on Gaming PC/todo.txt", "old_text": "milk", "new_text": "oat milk"}, ctx)
    assert result.ok, result.text
    assert (two.notes / "todo.txt").read_bytes() == b"oat milk\nbread\neggs\n"
    waiting = [s for s in ctx.steps if s.get("status") == "waiting"]
    assert len(waiting) == 1 and waiting[0]["askId"] and "oat milk" in waiting[0].get("diff", "")
    assert ctx.steps[-1] == {"status": "running"}
    change = result.step["change"]
    assert two.reach.change_machine(change) == (PC_ID, ctx.chat_id)
    assert json.loads((two.root / "mac-data" / "remote-changes.json").read_text())[change]["machine"] == PC_ID
    # Undo: the PC puts its own file back, from its own history.
    info = await two.reach.undo(change)
    assert info is not None and info["undone"] and info["chatId"] == ctx.chat_id
    assert (two.notes / "todo.txt").read_bytes() == b"milk\nbread\neggs\n"
    assert await two.reach.undo("ffffffffffff") is None  # (a change made on this machine: not this one's to undo)
    with pytest.raises(UserError):
        await two.reach.undo(change)  # (already undone over there)


async def test_a_change_the_person_says_no_to_is_not_made(two: Two) -> None:
    await two.start()
    ctx = two.answering("deny")
    result = await two.tools()["write_file"].run({"path": "Notes on Gaming PC/todo.txt", "content": "Idea\n"}, ctx)
    assert not result.ok and result.refused and (two.notes / "todo.txt").read_bytes() == b"milk\nbread\neggs\n"
    assert "change" not in result.step and [s for s in ctx.steps if s.get("status") == "waiting"]


async def test_allow_all_in_this_reply_holds_on_both_machines(two: Two) -> None:
    await two.start()
    tools = two.tools()
    first = two.answering("allow-all")
    edit = {"path": "Notes on Gaming PC/todo.txt", "old_text": "milk", "new_text": "oat milk"}
    assert (await tools["edit_file"].run(edit, first)).ok
    assert [s for s in first.steps if s.get("status") == "waiting"]
    second = two.answering(None)  # (nobody answers: nothing may be asked)
    result = await tools["write_file"].run({"path": "Notes on Gaming PC/2026/plan.md", "content": "B\n"}, second)
    assert result.ok and (two.notes / "2026" / "plan.md").read_text() == "B\n"
    assert not [s for s in second.steps if s.get("status") == "waiting"]
    # Another reply asks again.
    other = two.answering("deny", run_id="ba9876543210")
    assert (await tools["delete_file"].run({"path": "Notes on Gaming PC/todo.txt"}, other)).refused
    assert (two.notes / "todo.txt").exists()


async def test_a_folder_shared_for_reading_cannot_be_changed_from_the_other_machine(two: Two) -> None:
    two.pc_store.update(two.folder["id"], access="read")
    await two.start()
    kit = two.mac_kit()
    assert [f["access"] for f in kit.folders] == ["read"]
    tools = {t.spec.name: t for t in make_folder_tools(kit)}
    assert "write_file" not in tools and (await tools["open_file"].run({"path": "Notes on Gaming PC/todo.txt"},
                                                                         tool_context())).ok
    # Even a machine that asks anyway is told no by the PC.
    result = await kit.remote(PC_ID, "write_file", {"path": "Notes on Gaming PC/x.md", "content": "x"},
                              two.answering("allow"))
    assert not result.ok and "reading only" in result.text and not (two.notes / "x.md").exists()


async def test_a_file_is_not_moved_between_two_computers(two: Two) -> None:
    await two.start()
    here = two.root / "home" / "Mine"
    here.mkdir()
    (here / "letter.txt").write_text("Dear Alex\nabout the coast\n", encoding="utf-8")
    own = [{"id": "aaaaaaaaaaaa", "name": "Mine", "path": str(here), "access": "edit"}]
    tools = two.tools(own)
    for src, dst in (("Mine/letter.txt", "Notes on Gaming PC/letter.txt"), ("Notes on Gaming PC/todo.txt", "Mine/todo.txt")):
        result = await tools["move_file"].run({"path": src, "to": dst}, two.answering("allow"))
        assert not result.ok and result.text == MSG_TWO_COMPUTERS
    assert (here / "letter.txt").exists() and (two.notes / "todo.txt").exists()
    # Within the other machine it is that machine's move.
    moved = await tools["move_file"].run({"path": "Notes on Gaming PC/todo.txt", "to": "Notes on Gaming PC/2026/todo.txt"},
                                         two.answering("allow"))
    assert moved.ok and (two.notes / "2026" / "todo.txt").exists()
    # A search without a place looks on both computers.
    found = await tools["find_in_folder"].run({"query": "coast"}, tool_context())
    assert found.ok and "letter.txt" in found.text and "plan.md" in found.text
    # A path in this machine's own folder never leaves it.
    assert (await tools["open_file"].run({"path": "Mine/letter.txt"}, tool_context())).ok


async def test_a_machine_that_is_away_gives_the_model_a_plain_sentence(two: Two) -> None:
    link = await two.start()
    tools = two.tools()
    await two.gate.stop()
    result = await tools["list_folder"].run({"path": "Notes on Gaming PC"}, tool_context())
    assert not result.ok and "couldn't reach Gaming PC" in result.text and result.error == "Gaming PC didn't answer."
    assert link.poked == 1  # (the link asks for that machine's status again at once)
    link.online = False
    result = await tools["list_folder"].run({"path": "Notes on Gaming PC"}, tool_context())
    assert not result.ok and "couldn't reach Gaming PC" in result.text


async def test_the_gate_knows_only_the_machines_it_made_a_token_for(two: Two) -> None:
    link = await two.start()
    url = f"http://127.0.0.1:{two.gate.port}"
    body = {"tool": "list_folder", "args": {"path": "Notes"}, "folders": [{"id": two.folder["id"], "name": "Notes"}],
            "chat": "c0ffee00", "step": "s1", "run": "0123456789ab"}
    other = c.User(id="a" * 32, name="MacBook Air", secret=b"o" * 32)
    other_token = two.gate.offer(other)["token"]
    assert other_token != link.reach_token and two.gate.offer(other)["token"] == other_token
    async with aiohttp.ClientSession() as s:
        for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": link.reach_token}):
            async with s.post(f"{url}/folders/run", json=body, headers=headers) as r:
                assert r.status == 401, headers
        mine = {"Authorization": f"Bearer {link.reach_token}"}
        async with s.post(f"{url}/folders/run", json=body, headers=mine) as r:
            assert r.status == 200
            job = (await r.json())["job"]
        # Another paired machine can't follow, answer or stop this one's work.
        theirs = {"Authorization": f"Bearer {other_token}"}
        for method, path in (("GET", f"/jobs/{job}"), ("POST", f"/jobs/{job}/cancel"), ("POST", f"/jobs/{job}/answer")):
            async with s.request(method, url + path, json={"askId": "ab", "answer": "allow"}, headers=theirs) as r:
                assert r.status == 404, path
        async with s.get(f"{url}/jobs/{job}", headers=mine) as r:
            events = (await r.json())["events"]
        assert "done" in events[-1] and events[-1]["done"]["ok"] is True
        # What can't be used is refused before anything runs.
        for bad in ({**body, "tool": "run_python"}, {**body, "chat": "../x"}, {**body, "run": "x"}, {**body, "args": []},
                    {**body, "folders": []}, {**body, "folders": [{"id": "ffffffffffff", "name": "Notes"}]}):
            async with s.post(f"{url}/folders/run", json=bad, headers=mine) as r:
                assert r.status in (400, 404), bad
        async with s.post(f"{url}/folders/run", data=b"not json", headers=mine) as r:
            assert r.status == 400
        # The machine was removed on the PC: its token is worth nothing.
        two.gate.forget(two.user)
        async with s.post(f"{url}/folders/run", json=body, headers=mine) as r:
            assert r.status == 401
        # Folder sharing switched off: nothing runs, nothing is undone.
        two.settings["shareFolders"] = False
        async with s.post(f"{url}/folders/run", json=body, headers=theirs) as r:
            assert r.status == 403 and "doesn't let its other machines use its folders" in (await r.json())["error"]
        async with s.post(f"{url}/changes/0123456789ab/undo", json={}, headers=theirs) as r:
            assert r.status == 403
    assert two.gate.offer(other) is None  # (nothing is switched on: nothing is offered)


async def test_a_reply_that_is_stopped_stops_the_work_on_the_other_machine(two: Two) -> None:
    await two.start()
    ctx = two.answering(None)
    task = asyncio.ensure_future(two.tools()["delete_file"].run({"path": "Notes on Gaming PC/todo.txt"}, ctx))
    for _ in range(400):  # (the PC asks first; the question reaches the Mac mini's chat a moment later)
        if two.pc_asks.waiting(ctx.chat_id) and two.mac_asks.waiting(ctx.chat_id):
            break
        await asyncio.sleep(0.01)
    assert two.pc_asks.waiting(ctx.chat_id) == ["s1"] and two.mac_asks.waiting(ctx.chat_id) == ["s1"]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(400):
        if not two.pc_asks.waiting(ctx.chat_id):
            break
        await asyncio.sleep(0.01)
    assert two.pc_asks.waiting(ctx.chat_id) == [] and two.mac_asks.waiting(ctx.chat_id) == []
    assert (two.notes / "todo.txt").exists()


# ---------------------------------------------------------------------------
# The screen
# ---------------------------------------------------------------------------


def with_screen(two: Two, tmp: Path, answers: Optional[list[Any]] = None, **kw: Any) -> tuple[FakeScreen, Any]:
    fake = FakeScreen(answers=answers or [])
    ctl = controller(fake, tmp / "pc-screen", clock=PatientClock(), **kw)
    two.gate.screen = ctl
    two.settings["shareScreen"] = True
    return fake, ctl


async def run_remote(two: Two, calls: list[dict], ctx: Any, *, max_actions: int = 15) -> tuple[list[ToolResult], list[str]]:
    notices: list[str] = []
    results: list[ToolResult] = []
    tool = two.reach.tool()
    async with two.reach.session(ctx.chat_id, PC_ID, task="Open Notepad and type hello.", stop=notices.append,
                                 max_actions=max_actions, coords="grid"):
        for args in calls:
            results.append(await tool.run(args, ctx))
    return results, notices


async def test_a_chat_is_switched_on_for_another_machines_screen_only_when_that_machine_allows_it(two: Two) -> None:
    link = await two.start()
    assert two.reach.arm_problem("f" * 32) == reach_mod.ARM_GONE and two.reach.arm_problem("x") == reach_mod.ARM_GONE
    assert two.reach.arm_problem(PC_ID) == reach_mod.ARM_NOT_SHARED.format(name="Gaming PC")
    fake, ctl = with_screen(two, two.root)
    link.poll()
    assert two.reach.arm_problem(PC_ID) == "" and two.reach.machines()[0]["screen"] is True
    two.reach.arm("c0ffee00", PC_ID)
    assert two.reach.armed("c0ffee00") == PC_ID and two.reach.armed_all() == {"c0ffee00": PC_ID}
    assert two.reach.gate({"id": "c0ffee00"}) == (PC_ID, "") and two.reach.gate({"id": "deadbeef"}) == ("", "")
    # Screen control is off on the PC itself: the chat stays switched on, the reply says why not.
    ctl.values["screenControl"] = False
    two.gate._why = ("", -1e9)
    link.poll()
    machine, notice = two.reach.gate({"id": "c0ffee00"})
    assert machine == "" and notice == ("Screen control of Gaming PC wasn't used: Gaming PC can't be used right now: "
                                        "screen control is switched off there.")
    link.online = False
    assert two.reach.arm_problem(PC_ID) == reach_mod.ARM_OFFLINE.format(name="Gaming PC")
    two.reach.disarm("c0ffee00")
    assert two.reach.armed_all() == {}


async def test_the_switch_goes_off_by_itself_after_thirty_minutes() -> None:
    now = [100.0]
    reach = reach_mod.Reach(links=lambda: [], asks=wf.Asks(), changes_path=Path("unused.json"), clock=lambda: now[0])
    reach.arm("c0ffee00", PC_ID)
    now[0] += reach_mod.REMOTE_ARM_SECONDS - 1
    assert reach.armed("c0ffee00") == PC_ID
    reach.touch("c0ffee00")  # (a run ended: thirty minutes from now)
    now[0] += reach_mod.REMOTE_ARM_SECONDS - 1
    assert reach.armed("c0ffee00") == PC_ID
    now[0] += 2
    assert reach.armed("c0ffee00") == "" and reach.armed_all() == {}


async def test_an_action_on_another_machines_screen_is_asked_in_the_chat(two: Two) -> None:
    link = await two.start()
    fake, ctl = with_screen(two, two.root)
    link.poll()
    ctx = two.answering("allow")
    (look, click), notices = await run_remote(two, [LOOK, CLICK], ctx)
    assert look.ok and look.images and look.images[0].startswith("data:image/jpeg;base64,")
    assert click.ok and click.acted and [name for name, _ in fake.inputs] == ["click"]
    assert notices == [] and two.gate.used_by() == [] and two.reach.active() == {}
    waiting = [s for s in ctx.steps if s.get("status") == "waiting"]
    assert len(waiting) == 1 and waiting[0]["askKind"] == "screen" and waiting[0]["askOnce"] is True
    assert waiting[0]["ask"] and waiting[0]["askId"]
    # The step says whose screen it was, and the pictures are kept where the chat is, marked as
    # another machine's (so the person's other devices may see them).
    assert look.step["remote"] == "Gaming PC" and look.step["shot"] == f"{ctx.run_id}/1"
    kept = two.root / "mac-data" / "screens" / ctx.chat_id / ctx.run_id
    assert (kept / "remote").is_file() and (kept / "001.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert (kept / "001.jpg").read_bytes() == base64.b64decode(look.images[0].split(",", 1)[1])
    # The bar on the PC's own screen said whose run it was while it ran, and the run is over there.
    assert fake.started is False or fake.halted
    assert ctl._session is None


async def test_an_ordinary_reply_is_asked_once_for_each_program_over_there(two: Two) -> None:
    """Oracle 3.12: the reply's mode and its person's own list are this machine's; what was allowed is kept over
    there, for the chat."""
    link = await two.start()
    fake, ctl = with_screen(two, two.root)
    link.poll()
    always = [""]
    two.reach.auto = Autopilot(lambda: "ask", lambda: always[0])
    ctx = two.answering("allow")
    notices: list[str] = []

    async def run(*calls: dict) -> list[ToolResult]:
        use = ScreenUse([Place("Gaming PC", PC_ID)], lambda place: two.reach.session(
            ctx.chat_id, place.machine, task="Click.", stop=notices.append, max_actions=15, coords="grid", mixed=True))
        async with use:
            return [await use.run(args, ctx) for args in calls]

    def questions() -> list[str]:
        return [s["ask"] for s in ctx.steps if s.get("status") == "waiting"]

    out = await run(LOOK, *[CLICK] * 20)
    assert [r.acted for r in out] == [False] + [True] * 20 and len(questions()) == 1  # (and no number of actions ends it)
    assert "Let Oracle use Notepad in this chat?" in questions()[0] and ctl.app_allowed(ctx.chat_id, "notepad")
    await run(LOOK, CLICK)
    assert len(questions()) == 1 and notices == [] and ctl._session is None
    always[0] = "notepad"  # (on the person's own list here: asked about every time)
    out = await run(LOOK, CLICK, CLICK)
    assert [r.acted for r in out] == [False, True, True] and len(questions()) == 3


async def test_auto_here_answers_for_the_screen_over_there(two: Two) -> None:
    link = await two.start()
    fake, _ctl = with_screen(two, two.root)
    link.poll()
    two.reach.auto = Autopilot(mode=lambda: "auto")
    ctx = two.answering(None)
    (_look, click), _ = await run_remote(two, [LOOK, CLICK], ctx)
    assert click.acted and [name for name, _ in fake.inputs] == ["click"]
    assert not [s for s in ctx.steps if s.get("status") == "waiting"] and any(s.get("auto") for s in ctx.steps)


async def test_an_action_the_person_skips_in_the_chat_is_not_carried_out(two: Two) -> None:
    link = await two.start()
    fake, _ctl = with_screen(two, two.root)
    link.poll()
    ctx = two.answering("deny")
    (_look, click), _ = await run_remote(two, [LOOK, CLICK], ctx)
    assert click.refused and click.text == screen_mod.SKIPPED and not fake.inputs


async def test_the_key_on_the_other_machines_own_bar_answers_too(two: Two) -> None:
    link = await two.start()
    fake, _ctl = with_screen(two, two.root, ["allow"])
    link.poll()
    ctx = two.answering(None)
    (_look, click), _ = await run_remote(two, [LOOK, CLICK], ctx)
    assert click.ok and [name for name, _ in fake.inputs] == ["click"]
    assert two.mac_asks.waiting(ctx.chat_id) == []  # (the question in the chat is closed with it)


async def test_one_run_at_a_time_and_a_run_the_other_machine_ends_is_over_here(two: Two) -> None:
    link = await two.start()
    fake, ctl = with_screen(two, two.root)
    link.poll()
    ctx = two.answering("allow")
    notices: list[str] = []
    async with two.reach.session(ctx.chat_id, PC_ID, task="x", stop=notices.append, max_actions=5, coords="grid") as run:
        assert two.gate.used_by() == ["Mac mini"] and two.reach.active() == {ctx.chat_id: "Gaming PC"}
        assert ctl._session is not None and ctl._session.remote == "Mac mini"
        two.gate._why = ("", -1e9)
        link.poll()
        assert link.reach["screen"]["why"] == "another of your machines is using its screen"
        # A second run (another chat) is refused by the PC while this one is on its screen.
        with pytest.raises(UserError) as refused:
            async with two.reach.session("deadbeef", PC_ID, task="y", stop=notices.append, max_actions=5, coords="grid"):
                pass
        assert "already being used" in refused.value.message
        assert (await two.reach.tool().run(LOOK, ctx)).ok
        # Sharing the screen is switched off on the PC: its run ends there, and here.
        two.settings["shareScreen"] = False
        two.gate.forget_runs()
        for _ in range(500):
            if run.ended:
                break
            await asyncio.sleep(0.01)
        assert notices == ["Screen control of Gaming PC ended: it ended on that computer."] or \
            notices == ["Screen control of Gaming PC ended: it was stopped on that computer."]
        after = await two.reach.tool().run(LOOK, ctx)
        assert not after.ok and after.end_run.startswith("Screen control of Gaming PC ended")
    assert ctl._session is None and two.gate.used_by() == []
    # With sharing off nothing starts.
    with pytest.raises(UserError) as off:
        async with two.reach.session(ctx.chat_id, PC_ID, task="x", stop=notices.append, max_actions=5, coords="grid"):
            pass
    assert "doesn't let its other machines use its screen" in off.value.message


async def test_a_run_nobody_follows_any_more_ends_on_the_other_machine(two: Two, monkeypatch: pytest.MonkeyPatch) -> None:
    link = await two.start()
    _fake, ctl = with_screen(two, two.root)
    link.poll()
    headers = {"Authorization": f"Bearer {link.reach_token}"}
    async with aiohttp.ClientSession() as s, s.post(
            f"http://127.0.0.1:{two.gate.port}/screen/open", headers=headers,
            json={"chat": "c0ffee00", "task": "x", "maxActions": 99}) as r:
        assert r.status == 200, await r.text()
        assert (await r.json())["maxActions"] == 15  # (the PC's own limit, never more)
    assert ctl._session is not None
    (run,) = two.gate._runs.values()
    run.seen -= reach_mod.HEARTBEAT + 1  # (the Mac mini went away: no request for over a minute)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(reach_mod.asyncio, "sleep", lambda seconds: real_sleep(0.01))
    await two.gate.stop()
    await two.gate.start()  # (a new watchdog, with the short sleep)
    two.gate._runs[run.id] = run
    for _ in range(300):
        if not two.gate._runs:
            break
        await real_sleep(0.01)
    assert two.gate._runs == {} and ctl._session is None


async def test_the_machines_own_run_and_another_machines_run_never_share_the_screen(two: Two) -> None:
    link = await two.start()
    _fake, ctl = with_screen(two, two.root)
    link.poll()
    ctl.arm("abcdef12")
    async with ctl.session("abcdef12", task="mine", stop=lambda n: None):
        assert ctl.remote_problem() == "its screen is already being used by Oracle"
        with pytest.raises(UserError) as busy:
            async with two.reach.session("c0ffee00", PC_ID, task="x", stop=lambda n: None, max_actions=5, coords="grid"):
                pass
        assert "already being used by Oracle" in busy.value.message
    ctl.fake_state.check = {}
    assert "has not passed there" in ctl.remote_problem()


# ---------------------------------------------------------------------------
# Through the real sealed link
# ---------------------------------------------------------------------------


@pytest.fixture
async def machine(tmp_path: Path):  # noqa: F811
    made: list[Machine] = []

    async def make(name: str, **kw: Any) -> Machine:
        m = Machine(tmp_path, name, **kw)
        await m.cluster.start()
        made.append(m)
        return m

    yield make
    for m in made:
        await m.cluster.stop()


async def test_folders_are_reached_through_the_sealed_link_and_only_while_shared(machine, two: Two) -> None:
    pc = await machine("Gaming PC", lend=True)
    mac = await machine("Mac mini")
    await two.gate.start()
    heard: list[int] = []
    mac.cluster.on_reach = lambda: heard.append(1)
    forgotten: list[str] = []
    pc.cluster.engine.reach = two.gate.offer
    pc.cluster.engine.reach_forget = lambda user: forgotten.append(user.name)
    await pair(mac, pc)
    link = next(iter(mac.cluster.links.values()))
    await link.poll()
    assert link.reaches() and link.reach_port and link.reach_port != two.gate.port and heard
    assert [f["name"] for f in link.reach["folders"]] == ["Notes"] and link.reach["screen"] == {"on": False, "why": ""}
    two.links.append(link)  # (the Mac mini's Reach now goes through the real link)
    opened = await two.tools()["open_file"].run({"path": "Notes on Gaming PC/todo.txt"}, tool_context())
    assert opened.ok and "bread" in opened.text
    ctx = two.answering("allow")
    wrote = await two.tools()["write_file"].run({"path": "Notes on Gaming PC/via-link.md", "content": "Hello\n"}, ctx)
    assert wrote.ok and (two.notes / "via-link.md").read_text() == "Hello\n"
    # The PC stops lending itself: the offer is gone with the next status, and the tunnel refuses.
    before = len(heard)
    port = link.reach_port
    pc.settings["lendMachine"] = False
    await pc.cluster.apply_settings()
    await link.poll()
    assert not link.reaches() and len(heard) > before
    assert two.reach.folders() == []
    async with aiohttp.ClientSession() as s:
        with pytest.raises((aiohttp.ClientError, asyncio.TimeoutError)):
            async with s.get(f"http://127.0.0.1:{port}/jobs/x", timeout=aiohttp.ClientTimeout(total=5)) as r:
                await r.read()
    # Removing the Mac mini on the PC forgets its token.
    await pc.cluster.remove_user(mac.id)
    assert forgotten == ["Mac mini"]


async def test_a_machine_that_only_lends_its_memory_offers_nothing_until_it_is_switched_on(machine, two: Two) -> None:
    pc = await machine("Gaming PC", lend=True)
    mac = await machine("Mac mini")
    await two.gate.start()
    two.settings["shareFolders"] = False
    pc.cluster.engine.reach = two.gate.offer
    await pair(mac, pc)
    link = next(iter(mac.cluster.links.values()))
    await link.poll()
    assert link.online and not link.reaches() and link.reach == {} and link.reach_token == ""
    # A stranger with the right address but not the secret gets no tunnel.
    helper = next(iter(mac.cluster.store.helpers.values()))
    stranger = c.Helper(id=helper.id, name="Gaming PC", address=helper.address, port=helper.port, secret=b"x" * 32)
    with pytest.raises(c.PeerError):
        await c.tunnel_open(stranger, mac.id, "b1", service="reach")
