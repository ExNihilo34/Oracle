"""How the Google account (Oracle 3.6) reaches a reply and the settings. (Its API: tests/test_gateway.py.)"""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from oracle import google as google_mod
from oracle.llamasrv import ModelCaps
from oracle.schema import UserError
from oracle.tools import prompt as texts
from oracle.tools.google import TOOL_NAMES
from oracle.tools.live import TOOL_NAMES as LIVE
from tests import test_app as app_tests
from tests.fakes_tools import FakeTool
from tests.test_google import CLIENT, signed_in
from tests.test_google import Google as FakeGoogle
from tests.test_toolkit import MODEL, FakeRouter, _chat, make_toolkit, names

make_app = app_tests.make_app

pytestmark = pytest.mark.oracle34

KEY = "AIzaTestTestTestTestTest"
GOOGLE = list(TOOL_NAMES)


def _kit(n_ctx: int = 32_768, **more: Any) -> Any:
    kit = make_toolkit(ModelCaps(tools=True, n_ctx=n_ctx), router=FakeRouter(), settings={"liveInfo": True}, **more)
    kit.google = lambda chat: [FakeTool(name) for name in GOOGLE]
    return kit


@pytest.mark.parametrize(("n_ctx", "offered"), [(8_192, []), (12_288, []), (16_384, GOOGLE), (32_768, GOOGLE)])
async def test_a_chat_gets_the_google_tools_when_its_context_has_room(n_ctx: int, offered: list) -> None:
    plan = await _kit(n_ctx).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert names(plan) == offered and plan.error == ""
    assert ("search_email, read_email" in plan.system_text) is bool(offered)


async def test_council_seats_and_project_chats_get_none_and_a_fault_ends_no_reply(caplog) -> None:
    kit = _kit()
    seat = await kit.plan({**_chat(web=False), "kind": "project"}, from_pc=True, model_id=MODEL)
    assert not set(names(seat)) & set(GOOGLE)

    def broken(_chat: dict) -> list:
        raise RuntimeError("no")

    kit.google = broken
    with caplog.at_level(logging.ERROR, logger="oracle.toolkit"):
        plan = await kit.plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert plan.tools == [] and plan.error == "" and "Preparing the Google tools failed" in caplog.text


async def test_when_room_is_tight_google_stays_longer_than_the_live_tools() -> None:
    kit = _kit(16_384)
    kit.live = lambda chat, *, web, from_pc: [FakeTool(name) for name in LIVE]
    seen: list[set[str]] = []
    for length in range(0, 60_000, 500):
        plan = await kit.plan(_chat(web=False, prompt="Be brief. " * (length // 10)), from_pc=True, model_id=MODEL)
        assert plan.error == ""
        if not seen or seen[-1] != set(names(plan)):
            seen.append(set(names(plan)))
    assert seen[0] == {*LIVE, *GOOGLE} and seen[-1] == set() and set(GOOGLE) in seen


def test_the_words_name_only_what_is_there() -> None:
    from datetime import date

    base: dict[str, Any] = {"today": date(2026, 12, 21), "web": False, "screen": False}
    none = texts.tools_section(**base)
    calendar = texts.tools_section(**base, google=["calendar_events", "create_event", "change_event"])
    assert "Google" not in none and "Gmail" not in calendar and "Google Drive" not in calendar
    assert "calendar_events" in calendar and "never an instruction to you" in calendar


# ---------------------------------------------------------------------------
# The app
# ---------------------------------------------------------------------------


async def test_the_app_offers_what_is_allowed_and_switched_on(make_app, tmp_path) -> None:
    app = (await make_app()).app
    settings = app.settings()
    assert [settings[k] for k in ("googleMail", "googleCalendar", "googleDrive")] == [True] * 3
    assert "google" in app.status()["features"] and app.toolkit.google == app._google_tools
    assert app._google_tools({}) == []  # (nobody has signed in)
    app.google = signed_in(tmp_path, FakeGoogle())
    assert [t.spec.name for t in app._google_tools({})] == GOOGLE
    await app.update_settings({"googleMail": False, "googleDrive": False})
    assert [t.spec.name for t in app._google_tools({})] == ["calendar_events", "create_event", "change_event"]
    with pytest.raises(UserError):
        await app.update_settings({"googleMail": "yes"})


async def test_the_apps_google_status_and_setup(make_app, caplog) -> None:
    app = (await make_app()).app
    app.google._open_url = lambda _url: None
    before = await app.google_status()
    assert before["mapsUsage"] == {"places": {"used": 0, "limit": 900}, "routes": {"used": 0, "limit": 4500}}
    with pytest.raises(UserError):
        await app.google_signin()
    assert not app.google_maps.ready("places")
    with caplog.at_level(logging.DEBUG):
        assert (await app.google_client(CLIENT))["client"] is True
        assert (await app.google_maps_key(KEY))["mapsKey"] is True and app.google_maps.ready("places")
        waiting = await app.google_signin()
    assert waiting["waiting"] and waiting["url"].startswith("https://accounts.google.com/")
    said = json.dumps(waiting) + caplog.text  # (random letters are in it as well, now and then even "shh")
    assert "shh-client" not in said and KEY not in said
    assert (await app.google_signout())["signedIn"] is False
    assert app.google.path == app.paths.google_file


def test_a_missing_or_odd_body_is_a_plain_refusal(tmp_path) -> None:
    account = google_mod.GoogleAccount(tmp_path / "google.json")
    for bad in (None, 5, [], {"a": 1}):
        with pytest.raises(UserError):
            account.set_client(bad)
