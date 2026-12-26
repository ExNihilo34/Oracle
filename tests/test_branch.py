"""Temporary chats, and going on from a reply in a new chat (Oracle 3.10)."""

from __future__ import annotations

import pytest
from test_app import make_app  # noqa: F401 - a fixture
from test_message_actions import done, said, setup, talk  # noqa: F401 - setup is a fixture

from oracle.chats import ChatStore
from oracle.schema import NotFound, UserError


def files(store: ChatStore) -> list[str]:
    return sorted(p.name for p in store.dir.rglob("*") if p.is_file())


async def test_a_temporary_chat_is_never_written_or_listed(setup):  # noqa: F811
    store, mgr, _answers, _fb = setup
    chat = store.create("", temporary=True)
    cid = chat["id"]
    assert chat["temporary"] is True
    await mgr.send(cid, "Keep this between us")
    await done(mgr, cid)
    assert said(store, cid)[0] == "Keep this between us" and len(said(store, cid)) == 2
    assert files(store) == [] and store.list() == []
    assert ChatStore(store.dir).list() == []  # (Oracle was closed)
    store.delete(cid)
    with pytest.raises(NotFound):
        store.get(cid)
    assert not store.is_temporary(cid) and cid not in store._live


async def test_a_temporary_chat_can_be_kept(setup):  # noqa: F811
    store, mgr, _answers, _fb = setup
    cid = store.create("", temporary=True)["id"]
    await mgr.send(cid, "Hi")
    await done(mgr, cid)
    kept = await store.keep(cid)
    assert "temporary" not in kept and [c["id"] for c in store.list()] == [cid]
    assert [m["content"] for m in ChatStore(store.dir).get(cid)["messages"]] == said(store, cid)
    assert (await store.keep(cid))["id"] == cid  # (once more changes nothing)
    await mgr.send(cid, "And now?")
    await done(mgr, cid)
    assert len(ChatStore(store.dir).get(cid)["messages"]) == 4


async def test_a_temporary_chat_that_cant_be_saved_stays(setup, monkeypatch):  # noqa: F811
    store, _mgr, _answers, _fb = setup
    cid = store.create("x", temporary=True)["id"]

    def full(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("oracle.chats.write_bytes_atomic", full)
    with pytest.raises(UserError):
        await store.keep(cid)
    assert store.is_temporary(cid) and store.get(cid)["temporary"] is True


async def test_old_temporary_chats_are_found(setup):  # noqa: F811
    store, _mgr, _answers, _fb = setup
    old, new = (store.create(t, temporary=True)["id"] for t in ("old", "new"))
    store._summaries[old]["updatedAt"] = "2020-01-01T00:00:00.000Z"
    assert store.stale_temporary(3600) == [old] and new != old


async def test_a_branch_goes_on_from_a_reply(setup):  # noqa: F811
    store, mgr, _answers, _fb = setup
    cid = await talk(store, mgr, "One", "Two")
    before = store.get(cid)
    first = before["messages"][1]
    branch = await store.branch(cid, first["id"])
    assert branch["id"] != cid and [m["content"] for m in branch["messages"]] == ["One", first["content"]]
    assert not {m["id"] for m in branch["messages"]} & {m["id"] for m in before["messages"]}
    assert branch["title"].endswith("(branch)") and store.get(cid) == before
    await mgr.send(branch["id"], "Another way")
    await done(mgr, branch["id"])
    assert len(said(store, branch["id"])) == 4 and len(said(store, cid)) == 4
    assert len(ChatStore(store.dir).get(branch["id"])["messages"]) == 4
    with pytest.raises(NotFound):  # (only from a reply)
        await store.branch(cid, before["messages"][0]["id"])


async def test_a_branch_leaves_out_what_belongs_to_the_first_chat(setup):  # noqa: F811
    store, mgr, _answers, _fb = setup
    cid = await talk(store, mgr, "One")
    await mgr.regenerate(cid)  # (two versions of the reply)
    await done(mgr, cid)
    mid = store.get(cid)["messages"][1]["id"]

    def more(chat):
        chat["effort"], chat["folders"] = "high", ["f1"]
        chat["messages"][1]["steps"] = [{"id": "s", "tool": "write_file", "change": "c1", "shot": 2, "summary": "Wrote a.txt"}]
        return True

    await store.patch_async(cid, more)
    branch = await store.branch(cid, mid)
    reply = branch["messages"][1]
    assert "alts" not in reply and reply["steps"] == [{"id": "s", "tool": "write_file", "summary": "Wrote a.txt"}]
    assert branch["effort"] == "high" and not branch.get("folders")


async def test_a_branch_of_a_temporary_chat_is_temporary(setup):  # noqa: F811
    store, mgr, _answers, _fb = setup
    cid = store.create("", temporary=True)["id"]
    await mgr.send(cid, "Hi")
    await done(mgr, cid)
    branch = await store.branch(cid, store.get(cid)["messages"][1]["id"])
    assert branch["temporary"] is True and files(store) == [] and len(said(store, branch["id"])) == 2


async def test_the_app_keeps_nothing_of_a_temporary_chat(make_app, monkeypatch):  # noqa: F811
    app = (await make_app()).app
    heard = []
    monkeypatch.setattr(app.keeper, "reply_done", lambda *a: heard.append(a))
    chat = await app.create_chat(temporary=True)
    app._reply_done(chat["id"], {"id": "m", "role": "assistant", "content": "x"}, "")
    assert heard == [] and await app.chats() == []
    msg = {"id": "m", "role": "assistant", "content": '<artifact identifier="a" type="text/markdown" title="A">x</artifact>'}
    await app._seal_reply(app.chat_store.get(chat["id"]), msg)
    assert "artifacts" not in msg
    assert "temporary" not in await app.keep_chat(chat["id"]) and len(await app.chats()) == 1


async def test_a_temporary_chat_whose_page_was_closed_goes_after_a_day(make_app, monkeypatch):  # noqa: F811
    app = (await make_app()).app
    chat = await app.create_chat(temporary=True)
    await app.chats()
    assert app.chat_store.get(chat["id"])
    monkeypatch.setattr("oracle.app.TEMPORARY_SECONDS", -5.0)
    assert await app.chats() == []
    with pytest.raises(NotFound):
        app.chat_store.get(chat["id"])
