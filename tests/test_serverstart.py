"""How the always-on Mac starts (oracle.serverstart) and the separate search (Oracle 3.10)."""

from __future__ import annotations

import json

import pytest
from test_app import make_app  # noqa: F401 - a fixture

from oracle import serverstart, websearch
from oracle.schema import UserError

HOST = "someone@192.168.1.9"


def answer(awake=True, login=True, window=False) -> bytes:
    return json.dumps({"keepAwake": awake, "startAtLogin": login, "openChatOnStartup": window}).encode()


def test_only_a_private_address_of_an_ordinary_user():
    for good in (HOST, "a.b-c@10.0.0.1", "_x@172.31.0.2"):
        assert serverstart.valid_host(good)
    for bad in ("", "192.168.1.9", "root@192.168.1.9", "a@8.8.8.8", "a@172.32.0.1", "a@192.168.001.9", "-oProxyCommand=x@10.0.0.1",
                "a@10.0.0.1 -v", "a@host.local", "a@10.0.0.1\n", "a@127.0.0.1"):
        assert not serverstart.valid_host(bad), bad


def test_the_command_is_fixed():
    args = serverstart.command(HOST, "server", {"SystemRoot": r"C:\Windows"})
    assert args[-2] == HOST and args[-1] == serverstart.HELPER + "server"
    assert "BatchMode=yes" in args and "StrictHostKeyChecking=yes" in args
    for verb in ("reboot", "status; ls", ""):
        with pytest.raises(ValueError):
            serverstart.command(HOST, verb)


def test_only_the_three_switches_are_an_answer():
    assert serverstart.parse(answer())["mode"] == "server"
    assert serverstart.parse(answer(window=True))["mode"] == "interactive"
    assert serverstart.parse(answer(awake=False))["mode"] == "custom"
    for bad in (b"", b"[]", b"{}", b'{"keepAwake":1,"startAtLogin":true,"openChatOnStartup":true}', b" " * 600):
        with pytest.raises(ValueError):
            serverstart.parse(bad)


async def test_a_change_counts_only_when_the_mac_says_so():
    sent = []

    async def run(args):
        sent.append(args[-1].split()[-1])
        return answer()

    assert (await serverstart.ask("server", run=run, host=HOST))["mode"] == "server"
    with pytest.raises(UserError):
        await serverstart.ask("interactive", run=run, host=HOST)
    assert sent == ["server", "interactive"]

    async def silent(_args):
        raise TimeoutError

    with pytest.raises(UserError) as err:
        await serverstart.ask("status", run=silent, host=HOST)
    assert err.value.message == serverstart.MSG_FAILED and "192.168" not in err.value.message
    with pytest.raises(UserError):
        await serverstart.ask("status", host="")


async def test_the_separate_search_uses_no_chat_and_respects_the_switch(make_app, monkeypatch):  # noqa: F811
    app = (await make_app()).app
    asked = []

    async def search(query, **_kw):
        asked.append(query)
        return websearch.SearchOutcome([websearch.Hit(" A  page ", "https://example.com/a", "Words"),
                                        websearch.Hit("Inside", "http://127.0.0.1:8484/", "")], "startpage", "Startpage", False)

    monkeypatch.setattr(app.toolkit.search, "search", search)
    await app.update_settings({"webSearch": False})
    with pytest.raises(UserError):
        await app.web_search("tides")
    await app.update_settings({"webSearch": True})
    got = await app.web_search("tides")
    assert asked == ["tides"] and got["provider"] == "Startpage" and got["limited"] is False
    assert got["results"] == [{"title": "A page", "url": "https://example.com/a", "site": "example.com", "snippet": "Words"}]
    assert await app.chats() == []
