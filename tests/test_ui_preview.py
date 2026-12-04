"""tools/ui_preview.py (the fake API the web smoke test runs against) answers the new flows the
way the real gateway does: settings revisions, PC-only settings for paired devices, and API-only
pairing codes that work once."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from oracle.gateway import server as server_mod
from oracle.schema import MSG_SETTINGS_STALE


def _load() -> Any:
    name = "oracle_ui_preview"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "tools" / "ui_preview.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


preview = _load()


async def _client(**kw: Any) -> TestClient:
    fake = preview.Fake(first_run=False, unauth=False, **kw)
    client = TestClient(TestServer(preview.create_app(fake)))
    await client.start_server()
    return client


@pytest.fixture
async def pc():
    client = await _client()
    yield client
    await client.close()


@pytest.fixture
async def device():
    """A paired device (the preview's --remote), already paired with the fixed code."""
    client = await _client(remote=True)
    r = await client.post("/api/pair", json={"code": preview.PAIR_FIXED, "name": "iPhone", "kind": "browser"})
    assert r.status == 200
    yield client
    await client.close()


def test_the_preview_uses_the_gateways_words():
    assert preview.MSG_SETTINGS_STALE == MSG_SETTINGS_STALE
    assert preview.PC_ONLY_SETTINGS == server_mod.PC_ONLY_SETTINGS
    for name in ("MSG_PC_ONLY_CODES", "MSG_PC_ONLY_DEVICES", "MSG_PC_ONLY_REMOTE", "MSG_PC_ONLY_ENGINE",
                 "MSG_PC_ONLY_FOLDERS"):
        assert getattr(preview, name) == getattr(server_mod, name), name


async def test_settings_from_an_older_page_keep_changes_made_since(pc):
    page = await (await pc.get("/api/settings")).json()
    assert isinstance(page["revision"], int)
    # Changed somewhere else meanwhile (another tab, the tray icon).
    r = await pc.put("/api/settings", json={"userName": "Sam"})
    newer = await r.json()
    assert newer["userName"] == "Sam" and newer["revision"] != page["revision"]
    # The old page sends its whole object back with one change: only that change is applied.
    r = await pc.put("/api/settings", json={**page, "digitalRain": False})
    assert r.status == 200
    saved = await r.json()
    assert saved["userName"] == "Sam" and saved["digitalRain"] is False
    # A revision it never handed out is refused.
    r = await pc.put("/api/settings", json={**page, "revision": 10**9})
    assert r.status == 409 and (await r.json())["error"] == MSG_SETTINGS_STALE


async def test_a_paired_device_may_send_pc_only_settings_back_unchanged(device):
    page = await (await device.get("/api/settings")).json()
    r = await device.put("/api/settings", json={**page, "sendWithEnter": False})
    assert r.status == 200
    r = await device.put("/api/settings", json={**page, "startAtLogin": not page["startAtLogin"]})
    assert r.status == 403 and "Start with Windows" in (await r.json())["error"]
    r = await device.put("/api/settings", json={**page, "modelFolders": [*page["modelFolders"], "D:\\Other"]})
    assert r.status == 403 and (await r.json())["error"] == preview.MSG_PC_ONLY_FOLDERS
    r = await device.put("/api/settings", json={**page, "modelFolders": page["modelFolders"][1:]})
    assert r.status == 200  # removing a folder is fine


async def test_a_code_for_an_api_key_works_once_and_sets_no_cookie(pc):
    code = (await (await pc.post("/api/devices/pair-code", json={"kind": "api"})).json())["code"]
    r = await pc.post("/api/pair", json={"code": code, "name": "Editor", "kind": "browser"})
    assert r.status == 200
    body = await r.json()
    assert body["device"]["kind"] == "api" and body["token"]
    assert "oracle_token" not in r.cookies
    r = await pc.post("/api/pair", json={"code": code, "name": "Someone else", "kind": "api"})
    assert r.status == 400
