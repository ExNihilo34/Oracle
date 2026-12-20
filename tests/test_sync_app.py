"""Oracle 3.0, one set of chats on every machine, with two real Oracles (oracle.app.App) in this
process: the Mac mini (the home) and the PC, each with its gateway. The PC reaches the Mac
mini's Oracle through the Mac mini's gate for the chats; the sealed machine link between the two
is tested in tests/test_sync.py and tests/test_cluster.py, and stands in here as a fake."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest

from oracle import __version__
from oracle import app as app_mod
from oracle import cluster as cluster_mod
from oracle.gateway.server import Gateway
from tests.test_app import make_app, wait_for  # noqa: F401 (make_app: the fixture)

WEB = Path(app_mod.__file__).with_name("web")
MAC_ID = "c0ffee0123456789abcdef0123456789"
PC_ID = "badc0de0123456789abcdef012345678"


async def with_gateway(app: app_mod.App) -> app_mod.App:
    app.gateway = Gateway(app, port=0, classic_port=0, devices_path=app.paths.devices, web_dir=WEB,
                          version=__version__)
    await app.gateway.start()
    return app


@pytest.fixture
async def pair(make_app):  # noqa: F811
    mac = await with_gateway((await make_app(server=None)).app)
    pc = await with_gateway((await make_app(server=None)).app)
    await mac._home_gate.start()
    mac.cluster.store.id, pc.cluster.store.id = MAC_ID, PC_ID  # (as machines.json gives them)
    user = cluster_mod.User(id=PC_ID, name="Gaming PC", secret=b"s" * 32)
    mac.cluster.store.users[user.id] = user
    mac.cluster.user_chats[user.id] = True  # (the PC's status questions say it shows the Mac mini's chats)
    yield SimpleNamespace(mac=mac, pc=pc, user=user)
    for app in (pc, mac):
        await app.sync.close()
        await app._home_gate.stop()
        await app.gateway.stop()


def show_the_mac_minis_chats(pc: app_mod.App, port: int, token: str) -> cluster_mod.HelperLink:
    """The PC paired with the Mac mini, whose last status said it shares its chats (the relay of
    the machine link is left out: the PC reaches the Mac mini's gate straight away)."""
    helper = cluster_mod.Helper(id=MAC_ID, name="Mac mini", address="127.0.0.1", port=1, secret=b"t" * 32)
    pc.cluster.store.helpers[MAC_ID] = helper
    link = cluster_mod.HelperLink(pc.cluster, helper)
    link.online, link.info = True, {"name": "Mac mini"}
    link.home_port, link.home_token = port, token
    pc.cluster.links[MAC_ID] = link
    pc.config.update(lambda c: c["settings"].update(chatsHome=MAC_ID))
    pc.sync.start()
    return link


async def test_the_pc_shows_the_mac_minis_chats_and_its_own_move_there(pair) -> None:
    mac, pc = pair.mac, pair.pc
    # The Mac mini shares its chats with the PC: the PC's Oracle is a paired device there.
    port, token = await mac._home_for_machine(pair.user)
    assert port == mac._home_gate.port and mac.is_machine_device(pair.user.home_device)
    assert await mac._home_for_machine(pair.user) == (port, token)  # (the same device, not another)
    assert mac._sharing_with() == ["Gaming PC"]
    theirs = await mac.create_chat("On the Mac mini")
    mine = await pc.create_chat("Made on the PC")
    reply = "Here it is.\n\nArtifact: Packing list\n```markdown\n# Packing list\n- Tent\n```\n"

    def write(chat):
        chat["messages"] += [
            {"id": "m1", "role": "user", "content": "Make me a packing list", "createdAt": "2026-12-20T10:00:00Z"},
            {"id": "m2", "role": "assistant", "content": reply, "createdAt": "2026-12-20T10:00:05Z",
             "artifacts": [{"id": "0" * 16, "version": 1, "at": 0}]}]
        return True

    await pc.chat_store.patch_async(mine["id"], write)
    pc.reminder_store.add("Buy a tent", 2_000_000_000.0, chat_id=mine["id"], chat_title="Made on the PC")

    show_the_mac_minis_chats(pc, port, token)
    await wait_for(lambda: pc.sync.link() is not None, what="the PC showing the Mac mini's chats")
    status = pc.status()
    assert status["sync"]["state"] == "linked" and status["sync"]["name"] == "Mac mini"
    assert status["chats"] == mac.status()["chats"]

    url = pc.gateway.local_url().rstrip("/")
    async with aiohttp.ClientSession() as s:
        # The PC's own page lists the Mac mini's chats, and a chat made there is made on the Mac mini.
        async with s.get(f"{url}/api/chats") as r:
            assert r.status == 200, await r.text()
            ids = {c["id"] for c in await r.json()}
        assert theirs["id"] in ids and mine["id"] not in ids
        async with s.post(f"{url}/api/chats", json={"title": "Typed on the PC"}, headers={"Origin": url}) as r:
            assert r.status == 200, await r.text()
            made = await r.json()
        assert any(c["id"] == made["id"] for c in mac.chat_store.list())
        assert not any(c["id"] == made["id"] for c in pc.chat_store.list())
        # What is about the PC itself stays the PC's.
        async with s.get(f"{url}/api/settings") as r:
            assert (await r.json())["chatsHome"] == MAC_ID

    # The chat made on the PC before moves to the Mac mini, with its artifact and its reminder.
    await wait_for(lambda: not pc.chat_store.list(), timeout=10, what="the PC's own chat to move")
    moved = next(c for c in mac.chat_store.list() if c["title"] == "Made on the PC")
    chat = mac.chat_store.get(moved["id"])
    assert [m["content"] for m in chat["messages"]] == ["Make me a packing list", reply]
    refs = chat["messages"][1].get("artifacts")
    assert refs and mac.artifact_store.get(refs[0]["id"])["title"] == "Packing list"
    assert [(r["message"], r["chatId"]) for r in mac.reminder_store.waiting()] == [("Buy a tent", moved["id"])]
    assert pc.reminder_store.waiting() == []
    copies = pc.paths.data_dir / "sync" / "moved" / "chats"
    assert (copies / f"{mine['id']}.json").exists()

    # Removing the PC's device on the Mac mini stops the sharing.
    old_device = pair.user.home_device
    await mac.gateway.auth.devices.revoke(old_device)
    assert await mac._home_for_machine(pair.user) is None and mac._sharing_with() == []

    # Switching “Share this machine's chats” off and on again shares them again, with a new device.
    await mac.update_settings({"shareChats": False})
    assert await mac._home_for_machine(pair.user) is None
    await mac.update_settings({"shareChats": True})
    again = await mac._home_for_machine(pair.user)
    assert again is not None and pair.user.home_device and pair.user.home_device != old_device
    assert mac._sharing_with() == ["Gaming PC"]
    # A machine that only uses the Mac mini (its memory or models) isn't listed as showing its chats.
    mac.cluster.user_chats[pair.user.id] = False
    assert mac._sharing_with() == []


async def test_a_mac_mini_that_doesnt_share_gives_no_device(pair) -> None:
    mac = pair.mac
    mac.config.update(lambda c: c["settings"].update(shareChats=False))
    assert await mac._home_for_machine(pair.user) is None
    assert not pair.user.home_token and len(mac.gateway.auth.devices) == 0


async def test_the_pc_shows_its_own_chats_while_the_mac_mini_cant_be_reached(pair) -> None:
    pc = pair.pc
    mine = await pc.create_chat("Made on the PC")
    link = show_the_mac_minis_chats(pc, 9, "tok")  # (nothing listens on port 9)
    await wait_for(lambda: pc.sync.view()["state"] == "offline", what="the PC to say so")
    assert pc.sync.link() is None and pc.home_link() is None
    assert [c["id"] for c in pc.chat_store.list()] == [mine["id"]]
    assert pc.status()["sync"]["text"].startswith("Mac mini can't be reached")
    link.online = False
    assert pc.status()["sync"]["state"] == "offline"


async def test_the_home_must_be_a_paired_machine(pair) -> None:
    pc = pair.pc
    with pytest.raises(app_mod.UserError):
        await pc.update_settings({"chatsHome": MAC_ID})
