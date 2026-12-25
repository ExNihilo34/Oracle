"""One shared chat on Windows, Mac and iPhone, with real services from this repository.

A Mac mini (its Oracle, a mock model and the gate for the chats) and a PC that shows the Mac
mini's chats. The Windows app's own client talks to the PC's service; a paired phone and the Mac's
page talk to the Mac mini's. Nothing leaves this computer. Run from the repository root:

    dotnet build -c Release desktop/Oracle-v4.7.1/windows/tests/CoreTests.csproj
    python -m pytest -p tests.conftest -q desktop/Oracle-v4.7.1/windows/tests/test_together.py
"""

import asyncio
import contextlib
import json
import os
import sys
import time
from pathlib import Path

import aiohttp
import pytest

from oracle import cluster as cluster_mod
from tests import test_own_app as fixture
from tests import test_sync_app as sync

make_app = fixture.make_app
pytestmark = pytest.mark.oracle26
CLIENT = Path(os.environ.get("ORACLE_CORE_TESTS") or Path(__file__).parent / "bin" / "Release" / "net10.0" / "CoreTests.dll")
PHONE = {"Host": "mac-mini.example.ts.net", "X-Forwarded-For": "100.101.102.103",
         "X-Forwarded-Host": "mac-mini.example.ts.net", "X-Forwarded-Proto": "https",
         "Tailscale-User-Login": "owner@example.com"}


class Windows:
    """The Windows app's client, one command at a time."""

    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self.process = process

    async def ask(self, *command: str) -> dict:
        self.process.stdin.write(json.dumps(command).encode() + b"\n")
        await self.process.stdin.drain()
        line = await asyncio.wait_for(self.process.stdout.readline(), 40)
        assert line, (await self.process.stderr.read()).decode()
        return json.loads(line)

    async def __call__(self, *command: str):
        answer = await self.ask(*command)
        assert "ok" in answer, (command, answer)
        return answer["ok"]


class Device:
    """A paired phone, or the page on the Mac itself."""

    def __init__(self, http: aiohttp.ClientSession, url: str, headers: dict) -> None:
        self.http, self.url, self.headers = http, url, headers

    async def __call__(self, method: str, path: str, body=None):
        async with self.http.request(method, self.url + path, json=body, headers=self.headers) as r:
            assert r.status < 300, (path, r.status, await r.text())
            return await r.json()


@contextlib.asynccontextmanager
async def everything(make_app, tmp_path, *, linked: bool = True):
    assert CLIENT.is_file(), "Build the Windows core tests in Release first."
    mac, _, watch = await fixture._ready(make_app, tmp_path, codeRun=True)
    await sync.with_gateway(mac)
    await mac._home_gate.start()
    pc = mac
    if linked:
        pc = await sync.with_gateway((await make_app(server=None)).app)
        mac.cluster.store.id, pc.cluster.store.id = sync.MAC_ID, sync.PC_ID
        user = cluster_mod.User(id=sync.PC_ID, name="Gaming PC", secret=b"s" * 32)
        mac.cluster.store.users[user.id] = user
        mac.cluster.user_chats[user.id] = True
        sync.show_the_mac_minis_chats(pc, *await mac._home_for_machine(user))
        await sync.wait_for(lambda: pc.sync.link() is not None, what="the PC showing the Mac mini's chats")
    port = int(pc.gateway.local_url().rstrip("/").rsplit(":", 1)[1])
    process = await asyncio.create_subprocess_exec(
        "dotnet", str(CLIENT), "--together", str(port), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    url = mac.gateway.local_url().rstrip("/")
    try:
        async with aiohttp.ClientSession() as http:
            page = Device(http, url, {"Origin": url})
            code = (await page("POST", "/api/devices/pair-code", {}))["code"]
            async with http.post(url + "/api/pair", json={"code": code, "name": "Phone", "kind": "app"}, headers=PHONE) as r:
                assert r.status == 200, await r.text()
                token = (await r.json())["token"]
            phone = Device(http, url, {**PHONE, "Authorization": f"Bearer {token}"})
            yield mac, pc, Windows(process), page, phone
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        for app in {id(a): a for a in (pc, mac)}.values():
            await app.sync.close()
            await app._home_gate.stop()
            await app.gateway.stop()
        await watch.__aexit__(None, None, None)


async def last_message(device: Device, chat: str) -> dict:
    return (await device("GET", f"/api/chats/{chat}"))["messages"][-1]


async def waiting_step(device: Device, chat: str) -> dict:
    for _ in range(400):
        steps = (await device("GET", f"/api/chats/{chat}"))["messages"][-1].get("steps") or []
        if steps and steps[-1]["status"] == "waiting":
            return steps[-1]
        await asyncio.sleep(0.03)
    raise AssertionError("nothing waits")


@pytest.mark.parametrize("linked", [False, True])
async def test_one_chat_on_every_device(make_app, tmp_path, linked):
    async with everything(make_app, tmp_path, linked=linked) as (mac, _pc, windows, page, phone):
        assert await windows("probe")
        chat = await windows("create")
        assert chat in {c["id"] for c in await phone("GET", "/api/chats")}
        # Written on Windows, read letter by letter there, and the same words everywhere.
        assert await windows("send", chat, "mock:long Tell me about lighthouses")
        done = await windows("sent")
        assert not done["Pending"] and done["Previews"] >= 3 and done["Status"] == ""
        for device in (page, phone):
            messages = (await device("GET", f"/api/chats/{chat}"))["messages"]
            assert [m["role"] for m in messages] == ["user", "assistant"]
            assert messages[1]["content"] == done["Text"]
        # Written on the phone, shown on Windows.
        await phone("POST", f"/api/chats/{chat}/send", {"content": "And the oldest one?"})
        await windows("wait", chat)
        read = await windows("read", chat)
        assert len(read["Texts"]) == 4 and read["Texts"][2] == "user: And the oldest one?"


@pytest.mark.parametrize("linked", [False, True])
async def test_a_question_waits_on_every_device_and_any_of_them_answers(make_app, tmp_path, linked):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.txt").write_text("winter", encoding="utf-8")
    async with everything(make_app, tmp_path, linked=linked) as (mac, _pc, windows, page, phone):
        folder = await mac.add_work_folder(str(notes), access="edit", name="Notes")
        chat = (await mac.create_chat(folders=[folder["id"]]))["id"]
        edit = "mock:tool edit_file " + json.dumps({"path": "a.txt", "old_text": "winter", "new_text": "spring"})
        # Windows sends in a chat with a shared folder; the phone sees the same question; Windows answers.
        assert await windows("send", chat, edit)
        asked = await windows("wait", chat)
        step = await waiting_step(phone, chat)
        assert asked["NeedsApproval"] and asked["Can"] and asked["Detail"] == "Notes/a.txt" == step["detail"]
        assert asked["Question"] == step["ask"] == "Change Notes/a.txt?"
        assert await windows("answer", chat, "allow")
        assert not (await windows("sent"))["Pending"]
        assert (notes / "a.txt").read_text(encoding="utf-8") == "spring"
        # Undone from Windows, then changed again. Nothing is undone twice.
        assert await windows("undo", chat) == ["Undone"] and (notes / "a.txt").read_text(encoding="utf-8") == "winter"
        assert (await last_message(phone, chat))["steps"][0]["undone"] is True
        (notes / "a.txt").write_text("spring", encoding="utf-8")
        # A deletion, asked on the phone with a short path and answered on Windows.
        await phone("POST", f"/api/chats/{chat}/send", {"content": 'mock:tool delete_file {"path": "a.txt"}'})
        asked = await windows("wait", chat)
        assert asked["Can"] and not asked["All"] and asked["Question"].startswith("Delete Notes/a.txt (")
        # Answered on the phone instead: Windows moves on by itself.
        step = await waiting_step(phone, chat)
        await phone("POST", f"/api/chats/{chat}/steps/{step['id']}/answer", {"answer": "deny", "askId": step["askId"]})
        assert not (await windows("wait", chat))["NeedsApproval"] and (notes / "a.txt").exists()
        # Auto, switched on from Windows, holds for everyone: a change needs nobody. What is on the
        # person's own list is asked about in every mode, also with Bypass.
        assert await windows("permissions", "auto") == {"Mode": "auto", "AlwaysAsk": ""}
        assert (await phone("GET", "/api/status"))["approvals"] == {"mode": "auto", "bypass": False, "alwaysAsk": ""}
        back = "mock:tool edit_file " + json.dumps({"path": "a.txt", "old_text": "spring", "new_text": "summer"})
        await phone("POST", f"/api/chats/{chat}/send", {"content": back})
        assert not (await windows("wait", chat))["NeedsApproval"]
        assert (notes / "a.txt").read_text(encoding="utf-8") == "summer" and (await windows("read", chat))["Auto"] == 1
        await phone("PUT", "/api/approvals", {"mode": "bypass", "alwaysAsk": "Broker bot, a.txt"})
        for _ in range(200):  # (the PC hears of it from the Mac mini a moment later)
            now = await windows("mode")
            if now["Approvals"] == "bypass":
                break
            await asyncio.sleep(0.05)
        assert (now["Approvals"], now["AlwaysAsk"], now["Linked"]) == ("bypass", "Broker bot, a.txt", linked)
        await page("POST", f"/api/chats/{chat}/send", {"content": 'mock:tool delete_file {"path": "a.txt"}'})
        asked = await windows("wait", chat)
        assert asked["NeedsApproval"] and "“Always ask about” list" in asked["Why"]
        await windows("stop", chat)
        assert await windows("permissions", "ask", "") == {"Mode": "ask", "AlwaysAsk": ""}
        assert (notes / "a.txt").exists()


@pytest.mark.parametrize("linked", [False, True])
async def test_a_command_is_read_and_allowed_on_windows(make_app, tmp_path, linked):
    async with everything(make_app, tmp_path, linked=linked) as (mac, _pc, windows, _page, phone):
        chat = await windows("create")
        for answer in ("deny", "allow"):
            await phone("POST", f"/api/chats/{chat}/send", {"content": 'mock:tool run_command {"command": "echo 42"}'})
            asked = await windows("wait", chat)
            assert asked["Can"] and not asked["All"] and not asked["Why"], asked
            assert asked["Question"] == f"Run this command on {mac.cluster.name()}, in {mac.commands.folder}?"
            assert await windows("answer", chat, answer)
            assert not (await windows("wait", chat))["NeedsApproval"]
            step = (await last_message(phone, chat))["steps"][0]
            assert (step["status"], step.get("output")) == (("done", "42") if answer == "allow" else ("refused", None))
        # Auto: an ordinary command just runs, one that stops programs is asked about. Bypass runs that too.
        await windows("permissions", "auto")
        await phone("POST", f"/api/chats/{chat}/send", {"content": 'mock:tool run_command {"command": "echo 42"}'})
        assert not (await windows("wait", chat))["NeedsApproval"]
        assert (await last_message(phone, chat))["steps"][0]["output"] == "42" and (await windows("read", chat))["Auto"] == 1
        stops = 'mock:tool run_command {"command": "pkill -f no-such-program-here || echo none"}'
        await phone("POST", f"/api/chats/{chat}/send", {"content": stops})
        asked = await windows("wait", chat)
        assert asked["NeedsApproval"] and asked["Why"] == "it stops a program"
        assert await windows("answer", chat, "deny")
        await windows("wait", chat)
        await windows("permissions", "bypass")
        await phone("POST", f"/api/chats/{chat}/send", {"content": 'mock:tool run_command {"command": "echo still here"}'})
        assert not (await windows("wait", chat))["NeedsApproval"]
        await windows("permissions", "ask")
        # A server stays, is listed on every device, and ends when the person stops it.
        serve = "mock:tool run_command " + json.dumps({"command": "sleep 90", "keep_running": True})
        await phone("POST", f"/api/chats/{chat}/send", {"content": serve})
        assert (await windows("wait", chat))["Question"].endswith(", and keep it running?")
        assert await windows("answer", chat, "allow")
        await windows("wait", chat)
        running = (await phone("GET", "/api/programs"))["programs"]
        assert [(p["command"], p["running"]) for p in running] == [("sleep 90", True)]
        left = (await phone("POST", f"/api/programs/{running[0]['id']}/stop", {}))["programs"]
        assert not any(p["running"] for p in left)
        await mac.commands.close()


@pytest.mark.parametrize("linked", [False, True])
async def test_the_next_message_waits_its_turn(make_app, tmp_path, linked):
    async with everything(make_app, tmp_path, linked=linked) as (mac, _pc, windows, page, phone):
        chat = await windows("create")
        ask = 'mock:tool run_python {"code": "print(17 * 23)"}'
        assert await windows("send", chat, ask)
        assert (await windows("wait", chat))["NeedsApproval"]
        # Two messages wait, one from Windows and one from the phone. Both see both.
        assert [m["Text"] for m in await windows("queue", chat, "First next")] == ["First next"]
        await phone("POST", f"/api/chats/{chat}/queue", {"content": "Second next"})
        assert [m["Text"] for m in await windows("waiting", chat)] == ["First next", "Second next"]
        assert [m["Text"] for m in await windows("take-back", chat)] == ["Second next"]
        assert await windows("answer", chat, "allow")
        done = await windows("sent")
        # This message's own reply, also when the next one has already begun.
        assert "391" in done["Text"] and not done["Status"], done
        for _ in range(200):
            read = await windows("read", chat)
            if len(read["Texts"]) == 4 and not read["Pending"]:
                break
            await asyncio.sleep(0.03)
        assert read["Texts"][2] == "user: Second next" and await windows("waiting", chat) == []
        # After Stop the message stays until someone sends it.
        assert await windows("send", chat, ask)
        assert (await windows("wait", chat))["NeedsApproval"]
        await windows("queue", chat, "Later")
        assert await windows("stop", chat)
        assert (await windows("sent"))["Status"] == "Reply stopped."
        assert "refused" in await windows.ask("send", chat, "Out of turn")
        assert [m["Text"] for m in await windows("waiting", chat)] == ["Later"]
        assert await windows("send-waiting", chat)
        await windows("wait", chat)
        assert (await windows("read", chat))["Texts"][-2] == "user: Later"


@pytest.mark.parametrize("linked", [False, True])
async def test_folders_chosen_on_windows_and_a_reply_asked_for_again(make_app, tmp_path, linked):
    notes, own = tmp_path / "notes", tmp_path / "own"
    for place in (notes, own):
        place.mkdir()
    (notes / "a.txt").write_text("winter", encoding="utf-8")
    async with everything(make_app, tmp_path, linked=linked) as (mac, pc, windows, page, phone):
        folder = (await mac.add_work_folder(str(notes), access="edit", name="Notes"))["id"]
        assert [(f["Id"], f["Edit"]) for f in await windows("folders")] == [(folder, True)]
        # Chosen before the chat exists, and in a chat that does. Every device sees the same.
        chat = await windows("create", folder)
        assert (await phone("GET", f"/api/chats/{chat}"))["folders"] == [folder]
        assert await windows("set-folders", chat) == 0
        assert not (await phone("GET", f"/api/chats/{chat}")).get("folders")
        await phone("PATCH", f"/api/chats/{chat}", {"folders": [folder]})
        assert await windows("chat-folders", chat) == [folder]
        # A folder of this PC is added on this PC, also while the chats live on the Mac mini.
        added = await windows("add-folder", str(own), "read")
        assert added in {f["id"] for f in await pc.own_folders()}
        assert linked is (added not in {f["id"] for f in await mac.own_folders()})
        assert "refused" in await windows.ask("add-folder", str(Path.home()), "read")
        # How much it thinks, the same on every device.
        assert await windows("think", chat, "high") == "high"
        assert (await phone("GET", f"/api/chats/{chat}"))["effort"] == "high"
        assert await windows("think", chat, "auto") == "auto"
        assert "effort" not in await phone("GET", f"/api/chats/{chat}")
        # Again: one new reply in the place of the old one, on every device.
        assert await windows("send", chat, "mock:long Tell me about lighthouses")
        await windows("sent")
        first = (await phone("GET", f"/api/chats/{chat}"))["messages"][-1]["id"]
        assert await windows("again", chat)
        await windows("wait", chat)
        messages = (await phone("GET", f"/api/chats/{chat}"))["messages"]
        assert len(messages) == 2 and messages[-1]["id"] != first and messages[-1]["content"]
        # The earlier one is still there, and going back to it shows on the phone too.
        back = await windows("version", chat, "0")
        assert (back["Count"], back["Was"], back["Now"]) == (2, 1, 0)
        assert (await last_message(phone, chat))["id"] == first
        assert "refused" in await windows.ask("version", chat, "2")


@pytest.mark.parametrize("linked", [False, True])
async def test_project_files_and_instructions_from_windows(make_app, tmp_path, linked):
    async with everything(make_app, tmp_path, linked=linked) as (mac, _pc, windows, page, phone):
        project = await windows("new-project", "Garden")
        note = tmp_path / "Pläne für den Garten.txt"
        note.write_text("Bed 1: tomatoes 🌱\nBed 2: beans\n", encoding="utf-8")
        added = await windows("add-file", project, str(note))
        assert added["Name"] == note.name
        for _ in range(200):
            shown = await windows("project", project)
            if shown["Files"][0]["Status"] != "processing":
                break
            await asyncio.sleep(0.05)
        file = shown["Files"][0]
        assert file["Status"] == "ready", shown
        assert "tomatoes 🌱" in (await windows("file-text", project, file["Id"]))["Text"]
        again = await windows.ask("add-file", project, str(note))
        assert "already in the project" in json.dumps(again), again
        copy = tmp_path / "copy.txt"
        await windows("save-file", project, file["Id"], str(copy))
        assert copy.read_bytes() == note.read_bytes()
        # Written on Windows, read on the phone, and the other way round.
        saved = await windows("save-project", project, "Garden 2027", "Beds", "Answer briefly.\r\nUse °C.")
        assert saved["Instructions"] == "Answer briefly.\nUse °C."
        there = await phone("GET", f"/api/projects/{project}")
        assert (there["name"], there["description"], there["instructions"]) == ("Garden 2027", "Beds", "Answer briefly.\nUse °C.")
        await phone("PATCH", f"/api/projects/{project}", {"instructions": "From the phone"})
        assert (await windows("project", project))["Instructions"] == "From the phone"
        await windows("remove-file", project, file["Id"])
        assert (await page("GET", f"/api/projects/{project}"))["files"] == []
        assert note.exists()


@pytest.mark.parametrize("linked", [False, True])
async def test_a_council_chosen_on_windows_answers_on_every_device(make_app, tmp_path, linked):
    async with everything(make_app, tmp_path, linked=linked) as (mac, _pc, windows, _page, phone):
        await phone("PUT", "/api/settings", {"council": True})
        chat = await windows("create")
        assert await windows("council", chat, "merge") == "merge"
        assert (await phone("GET", f"/api/chats/{chat}"))["council"] == "merge"
        assert await windows("send", chat, "When should I water the tomatoes?")
        done = await windows("sent")
        assert not done["Pending"] and done["Text"]
        seats = await windows("seats", chat)
        assert seats["Style"] == "merge" and not seats["Live"] and len(seats["Turns"]) >= 2, seats
        assert (await last_message(phone, chat))["council"]["phase"] == "done"
        # The machine that keeps the chats answers with its own seats, so the app offers its seats only there.
        assert bool(await windows("home")) == linked
        if not linked:
            before = (await phone("GET", "/api/settings"))["councilLineups"]
            added = await windows("sit", "merge", "", "Answer as a careful gardener.")
            after = (await phone("GET", "/api/settings"))["councilLineups"]
            assert len(added) == len(before["merge"]["seats"]) + 1
            assert after["merge"]["seats"][:-1] == before["merge"]["seats"]
            assert after["merge"]["seats"][-1]["instructions"] == "Answer as a careful gardener."
            assert {k: v for k, v in after.items() if k != "merge"} == {k: v for k, v in before.items() if k != "merge"}
        assert await windows("council", chat, "off") == "off"
        assert "council" not in await phone("GET", f"/api/chats/{chat}")


@pytest.mark.parametrize("linked", [False, True])
async def test_windows_hears_at_once_what_another_device_does(make_app, tmp_path, linked):
    """Without it a message or a question from the phone stayed unseen in the very chat that is open on Windows."""
    async with everything(make_app, tmp_path, linked=linked) as (_mac, _pc, windows, page, phone):
        chat = await windows("create")
        assert await windows("listen")
        await phone("POST", f"/api/chats/{chat}/send", {"content": "Hello from the phone"})
        assert await asyncio.wait_for(windows("heard", "chats"), 10)
        for _ in range(100):
            seen = await windows("read", chat)
            if not seen["Pending"]:
                break
            await asyncio.sleep(0.05)
        assert len(seen["Texts"]) == 2 and seen["Texts"][0] == "user: Hello from the phone", seen
        await page("PUT", "/api/approvals", {"mode": "auto"})
        assert await asyncio.wait_for(windows("heard", "permissions"), 10)
        await phone("POST", "/api/models/unload", {})
        assert await asyncio.wait_for(windows("heard", "model"), 10)


@pytest.mark.parametrize("linked", [False, True])
async def test_a_reminder_that_is_due_is_shown_and_closed_on_every_device(make_app, tmp_path, linked):
    async with everything(make_app, tmp_path, linked=linked) as (mac, _pc, windows, _page, phone):
        chat = await windows("create")
        assert await windows("listen") and await windows("due") == []
        mac.reminder_store.add("Call the dentist", time.time() - 2, chat_id=chat)
        mac.reminder_store.add("Water the beans", time.time() - 1)
        await mac._show_due_reminders()
        assert await asyncio.wait_for(windows("heard", "reminders"), 10)
        for _ in range(100):
            due = await windows("due")
            if len(due) == 2:
                break
            await asyncio.sleep(0.05)
        assert [(r["Message"], r["ChatId"], r["Late"]) for r in due] == [("Call the dentist", chat, False), ("Water the beans", "", False)]
        assert (await windows("read", chat))["Texts"] == ["assistant: **Reminder:** Call the dentist"]
        await windows("close-reminder", due[0]["Id"])
        shown = {r["message"]: r["seen"] for r in (await phone("GET", "/api/reminders"))["shown"]}
        assert shown == {"Call the dentist": True, "Water the beans": False}
        await phone("POST", f"/api/reminders/{due[1]['Id']}/seen", {})
        assert await windows("due") == []


@pytest.mark.parametrize("linked", [False, True])
async def test_the_model_is_unloaded_and_its_context_size_chosen_on_windows(make_app, tmp_path, linked):
    async with everything(make_app, tmp_path, linked=linked) as (_mac, _pc, windows, _page, phone):
        async def model(**wanted):
            for _ in range(400):
                now = (await phone("GET", "/api/status"))["model"]
                if all(now.get(k) == v for k, v in wanted.items()):
                    return now
                await asyncio.sleep(0.03)
            raise AssertionError((wanted, now))

        async def sizes_with(**wanted):
            # (A PC that shows another machine's chats hears of a change a moment later.)
            for _ in range(100):
                now = await windows("sizes")
                if all(now[k] == v for k, v in wanted.items()):
                    return now
                await asyncio.sleep(0.05)
            raise AssertionError((wanted, now))

        chat = await windows("create")
        before = await model(state="loaded")
        sizes = await windows("sizes")
        assert (sizes["State"], sizes["Setting"], sizes["Context"]) == ("loaded", 0, before["contextSize"])

        # A new size: said in the answer, seen by the phone, and the model is loaded again with it.
        assert "context size of 16K" in await windows("context", "16384")
        await model(contextSetting=16384, state="loaded")
        await sizes_with(Setting=16384, State="loaded")
        assert await windows("send", chat, "Hello again")
        assert not (await windows("sent"))["Pending"]
        assert "1,024" in (await windows.ask("context", "512"))["refused"]
        await model(contextSetting=16384)

        # Unloaded: gone for everyone, and the next message brings it back.
        assert "loads it again" in await windows("unload")
        await model(state="unloaded")
        assert (await sizes_with(State="unloaded"))["Setting"] == 16384
        assert "applies when" in await windows("context", "0")
        await model(contextSetting=0, state="unloaded")
        assert await windows("send", chat, "And once more")
        done = await windows("sent")
        assert not done["Pending"] and done["Text"]
        await model(state="loaded")

        # While a reply uses it, both wait for the end of the reply and say so.
        assert await windows("send", chat, "mock:long Tell me a story")
        assert "reply" in await windows("unload")
        assert (await phone("GET", "/api/status"))["model"]["state"] == "loaded"
        done = await windows("sent")
        assert not done["Pending"] and done["Text"]
        await model(state="unloaded")


@pytest.mark.parametrize("linked", [False, True])
async def test_a_document_a_reply_wrote_is_the_same_on_every_device(make_app, tmp_path, linked):
    async with everything(make_app, tmp_path, linked=linked) as (_mac, _pc, windows, page, phone):
        await page("PUT", "/api/settings", {"artifacts": True})
        chat = await windows("create")
        for thing in ("tent", "stove"):
            assert await windows("send", chat, f"mock:artifact {thing}")
            assert not (await windows("sent"))["Pending"]
        listed, other = await windows("made", chat)
        assert (listed["Title"], listed["Version"], listed["Kind"], listed["At"]) == ("Packing list", 2, "markdown", 0)
        assert (other["Title"], other["Version"], other["Kind"], other["At"]) == ("Page", 1, "html", 1)
        noted = (await last_message(phone, chat))["artifacts"]
        assert [(a["id"], a["version"]) for a in noted] == [(listed["Id"], 2), (other["Id"], 1)]
        # The same list everywhere, with both versions, also after one was written by hand on the page.
        assert {d["Id"] for d in await windows("documents", chat, "")} == {listed["Id"], other["Id"]}
        assert {d["Id"] for d in await windows("documents", "", "")} == {listed["Id"], other["Id"]}
        assert [v["Content"] for v in (await windows("document", listed["Id"]))["History"]] == [
            "# Packing list\n- tent", "# Packing list\n- stove"]
        await page("POST", f"/api/artifacts/{listed['Id']}/versions", {"content": "# Packing list\n- nothing"})
        assert (await windows("document", listed["Id"]))["History"][-1]["Content"] == "# Packing list\n- nothing"
        # Deleted on Windows: gone everywhere, and the reply still has its text.
        await windows("delete-document", listed["Id"])
        assert [a["id"] for a in (await phone("GET", f"/api/artifacts?chat={chat}"))["artifacts"]] == [other["Id"]]
        assert "ok" not in await windows.ask("document", listed["Id"])
        assert "- stove" in (await last_message(phone, chat))["content"]
        # The iPhone app opens and deletes them too (ios/Oracle/Views/Chat/ArtifactViews.swift).
        opened = await phone("GET", f"/api/artifacts/{other['Id']}")
        assert opened["title"] == "Page" and [v["n"] for v in opened["history"]] == [1]
        await phone("DELETE", f"/api/artifacts/{other['Id']}", {})
        assert await windows("documents", "", "") == []


async def test_a_phone_is_let_in_and_out_from_windows(make_app, tmp_path):
    async with everything(make_app, tmp_path, linked=False) as (mac, _pc, windows, page, phone):
        [first] = await windows("devices")
        assert (first["Name"], first["Kind"]) == ("Phone", "app") and first["Used"]
        assert (await windows("remote"))["Mode"] == "off"

        # A code made on Windows lets one more phone in.
        made = await windows("phone-code")
        assert made["Picture"] > 300 and made["Server"].startswith("http")
        async with phone.http.post(phone.url + "/api/pair", headers=PHONE,
                                   json={"code": made["Code"], "name": "Kitchen iPad", "kind": "app"}) as r:
            assert r.status == 200, await r.text()
            token = (await r.json())["token"]
        other = Device(phone.http, phone.url, {**PHONE, "Authorization": f"Bearer {token}"})
        assert await other("GET", "/api/chats") == []
        ipad = next(d for d in await windows("devices") if d["Name"] == "Kitchen iPad")
        await windows("rename-device", ipad["Id"], "Workshop iPad")
        assert "Workshop iPad" in {d["name"] for d in await page("GET", "/api/devices")}
        await windows("remove-device", ipad["Id"])
        assert [d["Name"] for d in await windows("devices")] == ["Phone"]
        async with phone.http.get(phone.url + "/api/chats", headers=other.headers) as r:
            assert r.status == 401  # (signed out right away)

        # A program that a model left running is seen everywhere, and Windows stops it.
        assert await windows("programs") == []
        command = f'& "{sys.executable}" -c "import time; time.sleep(60)"' if os.name == "nt" else f"{sys.executable} -c 'import time; time.sleep(60)'"
        program = await mac.commands.start(command)
        [seen] = await windows("programs")
        assert seen["Id"] == program.id and (await phone("GET", "/api/programs"))["programs"][0]["running"]
        await windows("stop-program", program.id)
        assert not program.running and await windows("programs") == []


@pytest.mark.parametrize("linked", [False, True])
async def test_what_oracle_knows_is_the_same_on_every_device(make_app, tmp_path, linked):
    async with everything(make_app, tmp_path, linked=linked) as (mac, pc, windows, _page, phone):
        assert await windows("knows") == ["Memory", "Learning", "Reminders", "Personality"]

        # Memory: written on Windows, read on the phone, and never saved over what came meanwhile.
        note = await windows("save-note", "", "The garden", "The beds face south.\r\nWater early.")
        assert (await phone("GET", f"/api/memory/notes/{note['Id']}"))["text"] == "- The beds face south.\n- Water early."
        assert [(n["Name"], n["Facts"]) for n in (await windows("memory"))["Notes"]] == [("The garden", 2)]
        await phone("PATCH", f"/api/memory/notes/{note['Id']}", {"text": "- The beds face north."})
        assert (await windows("note", note["Id"]))["Text"] == "- The beds face north."
        await windows("save-note", note["Id"], "The garden", "The beds face north.\nWater late.")
        assert "Water late" in (await phone("GET", f"/api/memory/notes/{note['Id']}"))["text"]
        again = await windows.ask("save-note", "", "The garden", "Twice.")
        assert "ok" not in again, again
        await windows("delete-note", note["Id"])
        assert (await phone("GET", "/api/memory"))["notes"] == []

        # Lessons: followed, paused, reworded, dropped, and put back.
        await windows("add-lesson", "Keep answers short unless asked for detail.")
        [lesson] = (await windows("lessons"))["Lessons"]
        assert (lesson["Status"], lesson["Mine"]) == ("on", True)
        await windows("follow-lesson", lesson["Id"], "off")
        assert (await phone("GET", "/api/lessons"))["lessons"][0]["status"] == "off"
        await windows("follow-lesson", lesson["Id"], "on")
        await windows("reword-lesson", lesson["Id"], "Keep every answer short, please.")
        assert (await phone("GET", "/api/lessons"))["lessons"][0]["text"] == "Keep every answer short, please."
        await windows("delete-lesson", lesson["Id"])
        known = await windows("lessons")
        assert known["Lessons"] == [] and known["History"][0]["Verb"] == "Deleted" and known["History"][0]["Undoable"]
        await windows("undo-lesson", known["History"][0]["Id"])
        assert len((await phone("GET", "/api/lessons"))["lessons"]) == 1

        # Reminders of the machine that keeps the chats.
        mac.reminder_store.add("Call the dentist", 4102444800, chat_title="Dentist")
        [reminder] = await windows("reminders")
        assert (reminder["Message"], reminder["Chat"], reminder["Shown"]) == ("Call the dentist", "Dentist", False)
        await windows("delete-reminder", reminder["Id"])
        assert (await phone("GET", "/api/reminders"))["waiting"] == []

        # Everything the iPhone app's own screen can change (ios/Oracle/Views/Settings/KnowledgeView.swift).
        note = await phone("POST", "/api/memory/notes", {"name": "Tools", "text": "- The spade is broken."})
        assert [n["Name"] for n in (await windows("memory"))["Notes"]] == ["Tools"]
        assert (await phone("GET", "/api/memory"))["notes"][0]["facts"] == 1
        await phone("DELETE", f"/api/memory/notes/{note['id']}", {})
        lesson = await phone("POST", "/api/lessons", {"text": "Name the plant first."})
        await phone("PATCH", f"/api/lessons/{lesson['id']}", {"status": "off"})
        assert [x["Status"] for x in (await windows("lessons"))["Lessons"] if x["Id"] == lesson["id"]] == ["off"]
        await phone("DELETE", f"/api/lessons/{lesson['id']}", {})
        mac.reminder_store.add("Water the beans", 4102444800)
        [waiting] = (await phone("GET", "/api/reminders"))["waiting"]
        assert waiting["message"] == "Water the beans" and waiting["at"].startswith("2100-01-01T00:00:00")
        await phone("DELETE", f"/api/reminders/{waiting['id']}", {})
        assert await windows("reminders") == [] and (await windows("memory"))["Notes"] == []

        # Its personality and switches are settings of the machine the app runs on. With another
        # machine's chats the app offers none of them.
        assert bool(await windows("home")) == linked
        if not linked:
            usual = await windows("personality")
            assert usual["On"] and usual["Text"] == usual["Usual"]
            await windows("save-personality", "Speak like a careful gardener.", "off")
            saved = await phone("GET", "/api/settings")
            assert (saved["personality"], saved["personalityOn"]) == ("Speak like a careful gardener.", False)
            await windows("save-personality", usual["Usual"], "on")
            saved = await phone("GET", "/api/settings")
            assert (saved["personality"], saved["personalityOn"]) == ("", True)
            await windows("set-knowledge", "memoryAuto", "off")
            await windows("set-knowledge", "selfImprove", "ask")
            saved = await phone("GET", "/api/settings")
            assert (saved["memory"], saved["memoryAuto"], saved["selfImprove"]) == (True, False, "ask")
            assert (await windows("memory"))["Auto"] is False and (await windows("lessons"))["Mode"] == "ask"


async def test_a_model_is_downloaded_and_deleted_on_windows(make_app, tmp_path):
    async with everything(make_app, tmp_path, linked=False) as (_mac, _pc, windows, page, phone):
        model = "acme/second-GGUF:Q4_K_M"
        assert await windows("home") == "" and await windows("downloads") == []
        offered = await windows("catalog")
        assert offered and [m["Id"] for m in offered] == [m["id"] for m in await page("GET", "/api/catalog")]
        before = await windows("kept")
        assert model not in {m["Id"] for m in before}

        async def until(found, what: str) -> None:
            for _ in range(300):
                if await found():
                    return
                await asyncio.sleep(0.05)
            raise AssertionError(what)

        async def here() -> bool:
            listed = {m["Id"] for m in await windows("kept")}
            return model in listed and not await windows("downloads")

        # Started on Windows, seen on the phone, and stopped again: nothing stays.
        await windows("download", model)
        assert [d["Id"] for d in await windows("downloads")] == [model]
        assert [d["id"] for d in (await phone("GET", "/api/status"))["downloads"]] == [model]
        await windows("cancel-download", model)
        assert await windows("downloads") == []

        # Downloaded, on every device, and deleted on Windows.
        await windows("download", model)
        await until(here, "the model to arrive")
        assert model in {m["id"] for m in (await phone("GET", "/api/models"))["models"]}
        await windows("delete-model", model)
        assert await windows("kept") == before
        assert model not in {m["id"] for m in (await phone("GET", "/api/models"))["models"]}
        # The service's own reason.
        assert "isn't on this PC" in (await windows.ask("delete-model", model))["refused"]
