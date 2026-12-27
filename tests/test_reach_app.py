"""Oracle 3.3, working on the person's other machines, with two real Oracles (oracle.app.App) in
this process: the Mac mini keeps the chats; the Gaming PC lets it use a folder. The sealed
machine link between the two is tested in tests/test_reach.py and tests/test_cluster.py, and
stands in here as a link that already has the PC's last status."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest

from oracle import __version__
from oracle import app as app_mod
from oracle import cluster as cluster_mod
from oracle import reach as reach_mod
from oracle.gateway.server import Gateway
from oracle.schema import NotFound, UserError
from oracle.tools.folders import make_folder_tools
from tests.fakes_tools import tool_context
from tests.test_app import make_app  # noqa: F401 (the fixture)
from tests.test_workfolders import tmp_path  # noqa: F401 (folders outside system folders)

WEB = Path(app_mod.__file__).with_name("web")
MAC_ID = "c0ffee0123456789abcdef0123456789"
PC_ID = "badc0de0123456789abcdef012345678"


def take_status(mac: app_mod.App, pc: app_mod.App, user: cluster_mod.User) -> cluster_mod.HelperLink:
    """The Mac mini's link to the PC after a status answer: what the PC offers now."""
    link = mac.cluster.links.get(PC_ID)
    if link is None:
        helper = cluster_mod.Helper(id=PC_ID, name="Gaming PC", address="127.0.0.1", port=1, secret=b"t" * 32)
        mac.cluster.store.helpers[PC_ID] = helper
        link = cluster_mod.HelperLink(mac.cluster, helper)
        link.online, link.info = True, {"name": "Gaming PC"}
        mac.cluster.links[PC_ID] = link
    offer = pc._reach_gate.offer(user)
    link.reach_port = offer["port"] if offer else 0  # (the relay of the machine link is left out)
    link.reach_token = offer["token"] if offer else ""
    link.reach = {"folders": offer["folders"], "screen": offer["screen"]} if offer else {}
    mac.cluster.reach_changed()
    return link


@pytest.fixture
async def pair(make_app, tmp_path: Path):  # noqa: F811
    mac = (await make_app(server=None)).app
    pc = (await make_app(server=None)).app
    await pc._reach_gate.start()
    mac.cluster.store.id, pc.cluster.store.id = MAC_ID, PC_ID
    user = cluster_mod.User(id=MAC_ID, name="Mac mini", secret=b"s" * 32)
    pc.cluster.store.users[user.id] = user
    notes = tmp_path / "pc-home" / "Notes"
    notes.mkdir(parents=True)
    (notes / "todo.txt").write_bytes(b"milk\nbread\n")
    yield SimpleNamespace(mac=mac, pc=pc, user=user, notes=notes)
    await mac.reach.close()
    await pc._reach_gate.stop()


async def test_nothing_is_shared_until_the_machine_itself_switches_it_on(pair) -> None:
    mac, pc = pair.mac, pair.pc
    assert pc.config.get()["settings"]["shareFolders"] is False and pc.config.get()["settings"]["shareScreen"] is False
    await pc.add_work_folder(str(pair.notes), "edit")
    assert pc._reach_gate.offer(pair.user) is None
    link = take_status(mac, pc, pair.user)
    assert not link.reaches() and await mac.work_folders() == []
    status = mac.status()
    assert "reach" in status["features"]
    assert "“Run programs and commands” is off on " in status["reach"].pop("noCommands")
    assert status["reach"] == {"machines": [{"id": PC_ID, "name": "Gaming PC", "online": True, "shares": False,
                                             "folders": 0, "screen": False, "screenWhy": "", "commands": False,
                                             "commandsAway": False}],
                               "screens": {}, "running": {}}
    view = await pc.reach_view()
    assert view["shareFolders"] is False and [f["name"] for f in view["folders"]] == ["Notes"]
    assert view["users"] == ["Mac mini"] and view["usedBy"] == []


async def test_a_chat_on_the_mac_mini_works_in_a_folder_of_the_pc(pair) -> None:
    mac, pc = pair.mac, pair.pc
    mine = await pc.add_work_folder(str(pair.notes), "edit")
    await pc.update_settings({"shareFolders": True})
    before = mac.status()["workFolders"]["version"]
    take_status(mac, pc, pair.user)
    assert mac.status()["workFolders"]["version"] != before  # (every page loads the folders again)
    (listed,) = await mac.work_folders()
    remote_id = reach_mod.remote_folder_id(PC_ID, mine["id"])
    assert (listed["id"], listed["name"], listed["remote"], listed["machine"]) == (remote_id, "Notes on Gaming PC",
                                                                                   PC_ID, "Gaming PC")
    assert [f["id"] for f in await pc.work_folders()] == [mine["id"]]  # (the PC's own list has only its own)

    # The folder is switched on in a chat like any other; a project keeps to this machine's own.
    chat = await mac.create_chat("Shopping", folders=[remote_id])
    assert chat["folders"] == [remote_id]
    with pytest.raises((UserError, NotFound)):
        await mac.create_chat("Bad", folders=[remote_id, "0123456789ab"])  # (a folder of this machine that is gone)
    project = await mac.create_project("Trip")
    with pytest.raises((UserError, NotFound)):
        await mac.update_project(project["id"], folders=[remote_id])
    updated = await mac.update_chat(chat["id"], folders=[])
    assert not updated.get("folders")
    chat = await mac.update_chat(chat["id"], folders=[remote_id])

    kit = mac._folder_kit(chat)
    assert kit is not None and [f["name"] for f in kit.folders] == ["Notes on Gaming PC"] and kit.here == []
    tools = {t.spec.name: t for t in make_folder_tools(kit)}
    steps: list[dict[str, Any]] = []

    def update(**fields: Any) -> None:
        steps.append(fields)
        if fields.get("status") == "waiting":  # (the person presses Allow in the chat, on any device)
            asyncio.ensure_future(mac.answer_step(chat["id"], "s1", "allow", fields["askId"]))

    ctx = tool_context(update_step=lambda **f: update(**f), chat_id=chat["id"])
    ctx.step_id = "s1"
    result = await tools["edit_file"].run({"path": "Notes on Gaming PC/todo.txt", "old_text": "milk",
                                           "new_text": "oat milk"}, ctx)
    assert result.ok, result.text
    assert (pair.notes / "todo.txt").read_bytes() == b"oat milk\nbread\n"
    assert [s for s in steps if s.get("status") == "waiting"]
    with pytest.raises(UserError):
        await mac.answer_step(chat["id"], "s1", "allow", "ab12")  # (nothing is waiting any more)

    # Undo from the chat: the Mac mini asks the PC, which puts its own file back.
    info = await mac.undo_change(result.step["change"])
    assert info["undone"] is True and (pair.notes / "todo.txt").read_bytes() == b"milk\nbread\n"

    # Switched off on the PC: the folder leaves the list, the chat keeps its switch for later,
    # and a reply simply doesn't have the folder.
    await pc.update_settings({"shareFolders": False})
    take_status(mac, pc, pair.user)
    assert await mac.work_folders() == [] and mac._folder_kit(chat) is None
    assert (await mac.chat_store.get_async(chat["id"]))["folders"] == [remote_id]


async def test_a_chat_is_switched_on_for_the_pcs_screen_only_when_the_pc_allows_it(pair) -> None:
    mac, pc = pair.mac, pair.pc
    take_status(mac, pc, pair.user)
    chat = await mac.create_chat("Screens")
    with pytest.raises(UserError) as gone:
        await mac.set_screen_machine(chat["id"], "f" * 32)
    assert gone.value.message == reach_mod.ARM_GONE
    with pytest.raises(UserError) as off:
        await mac.set_screen_machine(chat["id"], PC_ID)
    assert off.value.message == reach_mod.ARM_NOT_SHARED.format(name="Gaming PC")
    with pytest.raises(NotFound):
        await mac.set_screen_machine("0" * 16, PC_ID)
    assert mac.status()["reach"]["screens"] == {}
    # Switched on by hand (the PC's side is tested in tests/test_reach.py): the status says so,
    # switching off and deleting the chat both end it.
    mac.reach.arm(chat["id"], PC_ID)
    assert mac.status()["reach"]["screens"] == {chat["id"]: PC_ID} and mac.toolkit.screen_armed(chat, from_pc=False) is True
    assert await mac.set_screen_machine(chat["id"], "") == {"machine": ""}
    assert mac.status()["reach"]["screens"] == {}
    mac.reach.arm(chat["id"], PC_ID)
    await mac.delete_chat(chat["id"])
    assert mac.reach.armed_all() == {}


async def test_the_sharing_switches_are_the_machines_own(pair) -> None:
    pc = pair.pc
    pc.gateway = Gateway(pc, port=0, classic_port=0, devices_path=pc.paths.devices, web_dir=WEB, version=__version__)
    await pc.gateway.start()
    try:
        url = pc.gateway.local_url().rstrip("/")
        own = {"Origin": url}
        async with aiohttp.ClientSession() as s:
            async with s.get(f"{url}/api/reach", headers=own) as r:
                assert r.status == 200 and (await r.json())["shareFolders"] is False
            async with s.post(f"{url}/api/reach/folders", json={"path": str(pair.notes), "access": "read"}, headers=own) as r:
                assert r.status in (200, 201), await r.text()
                folder = await r.json()
            async with s.get(f"{url}/api/reach", headers=own) as r:
                assert [f["id"] for f in (await r.json())["folders"]] == [folder["id"]]
            async with s.patch(f"{url}/api/reach/folders/{folder['id']}", json={"access": "edit"}, headers=own) as r:
                assert r.status == 200 and (await r.json())["access"] == "edit"
            async with s.put(f"{url}/api/settings", json={"shareFolders": True}, headers=own) as r:
                assert r.status == 200 and (await r.json())["shareFolders"] is True
            assert pc._reach_gate.offer(pair.user)["folders"] == [{"id": folder["id"], "name": "Notes", "access": "edit"}]
            async with s.delete(f"{url}/api/reach/folders/{folder['id']}", json={}, headers=own) as r:
                assert r.status in (200, 204)
            assert pc._reach_gate.offer(pair.user)["folders"] == []
    finally:
        await pc.gateway.stop()
    # (What a paired device may not do here is tested with the gateway: tests/test_gateway.py.)
