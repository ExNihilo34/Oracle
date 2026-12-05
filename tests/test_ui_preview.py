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
                 "MSG_PC_ONLY_FOLDERS", "MSG_REMOTE_RESOLVE"):
        assert getattr(preview, name) == getattr(server_mod, name), name


async def test_a_tailscale_conflict_looks_and_settles_like_the_real_one(pc, monkeypatch):
    """The settings card is built from RemoteStatus.conflict: the preview hands out the same fields,
    in the real words, and settles it the way oracle.remote does."""
    from oracle import remote
    from oracle.schema import RemoteConflict

    monkeypatch.setattr(preview, "RESOLVE_SECONDS", 0.0)
    for kind in preview.REMOTE_CONFLICTS:
        st = await (await pc.post(f"/__preview/remote-conflict?kind={kind}")).json()
        assert (st["mode"], st["state"], st["url"]) == ("tailscale", "error", ""), kind
        c = st["conflict"]
        assert set(c) == set(RemoteConflict.__annotations__), kind
        assert st["message"] == f"{c['summary']} {remote.MSG_CONFLICT_NEXT}" and c["target"], kind
        assert (await (await pc.get("/api/status")).json())["remote"] == st
    assert (await pc.post("/__preview/remote-conflict?kind=nonsense")).status == 400

    # "Replace" names what the page showed; anything else leaves things as they are.
    st = await (await pc.post("/__preview/remote-conflict?kind=leftover")).json()
    target = st["conflict"]["target"]
    r = await pc.post("/api/remote", json={"mode": "tailscale", "resolve": "replace", "target": "http://127.0.0.1:1"})
    assert (await r.json())["conflict"]["target"] == target
    r = await pc.post("/api/remote", json={"mode": "tailscale", "resolve": "replace", "target": target})
    assert await r.json() == {"mode": "tailscale", "state": "on", "url": preview.TS_ADDRESS, "message": preview.MSG_TS_ON}
    # "Keep both": Oracle's address gets a port, and pairing codes carry it.
    await pc.post("/__preview/remote-conflict?kind=running")
    r = await pc.post("/api/remote", json={"mode": "tailscale", "resolve": "keep-both"})
    assert (await r.json())["url"] == f"{preview.TS_ADDRESS}:8443"
    code = await (await pc.post("/api/devices/pair-code", json={})).json()
    assert code["serverUrl"] == f"{preview.TS_ADDRESS}:8443" and code["url"].startswith(f"{preview.TS_ADDRESS}:8443/#pair=")
    # No port left, a window's share, a refusal, a change behind the page's back.
    await pc.post("/__preview/remote-conflict?kind=full")
    r = await pc.post("/api/remote", json={"mode": "tailscale", "resolve": "keep-both"})
    assert (await r.json())["state"] == "error"
    st = await (await pc.post("/__preview/remote-conflict?kind=window")).json()
    assert st["conflict"]["canReplace"] is False and st["conflict"]["command"] == ""
    r = await pc.post("/api/remote", json={"mode": "tailscale", "resolve": "replace", "target": st["conflict"]["target"]})
    assert (await r.json())["state"] == "error"
    st = await (await pc.post("/__preview/remote-conflict?kind=refuse")).json()
    r = await pc.post("/api/remote", json={"mode": "tailscale", "resolve": "replace", "target": st["conflict"]["target"]})
    assert r.status == 400 and "refused" in (await r.json())["error"]
    assert (await (await pc.get("/api/remote")).json())["conflict"]["target"] == st["conflict"]["target"]
    st = await (await pc.post("/__preview/remote-conflict?kind=changed")).json()
    r = await pc.post("/api/remote", json={"mode": "tailscale", "resolve": "replace", "target": st["conflict"]["target"]})
    assert (await r.json())["conflict"]["target"] == "http://127.0.0.1:9999"
    for bad in ({"mode": "tailscale", "resolve": "replace"}, {"mode": "off", "resolve": "keep-both"},
                {"mode": "tailscale", "resolve": "keep-both", "target": "x"}, {"mode": "tailscale", "target": "x"}):
        r = await pc.post("/api/remote", json=bad)
        assert r.status == 400 and (await r.json())["error"] == preview.MSG_REMOTE_RESOLVE, bad


async def test_a_paired_device_cannot_settle_a_tailscale_conflict(device):
    await device.post("/__preview/remote-conflict?kind=leftover")
    for body in ({"mode": "tailscale", "resolve": "keep-both"},
                 {"mode": "tailscale", "resolve": "replace", "target": "http://127.0.0.1:8765"},
                 {"mode": "tailscale", "resolve": "nonsense"}):
        r = await device.post("/api/remote", json=body)
        assert r.status == 403 and (await r.json())["error"] == preview.MSG_PC_ONLY_REMOTE
    assert (await (await device.get("/api/remote")).json())["state"] == "error"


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


async def test_pages_get_the_gateways_security_headers(pc):
    """What the real Content-Security-Policy would block must be blocked in the preview too, or the
    browser smoke test passes for a page that breaks behind the real gateway."""
    from oracle.gateway import auth

    for path in ("/", "/assets/app.js", "/api/status", "/sw.js"):
        r = await pc.get(path)
        assert r.status == 200, path
        assert r.headers["Content-Security-Policy"] == auth.CSP, path
        assert r.headers["Cross-Origin-Opener-Policy"] == "same-origin", path
        for name, value in auth.SECURITY_HEADERS.items():
            assert r.headers[name] == value, (path, name)


async def test_the_page_follows_the_gateways_policy():
    """No inline scripts or handlers in the page: the policy the preview now sends forbids them."""
    html = (preview.WEB_DIR / "index.html").read_text(encoding="utf-8")
    import re

    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), "inline <script> in index.html"
    assert not re.search(r"\son[a-z]+\s*=", html), "inline event handler in index.html"


async def _downloads(client: TestClient) -> dict[str, Any]:
    return {d["id"]: d for d in (await (await client.get("/api/status")).json())["downloads"]}


async def _wait_for(fn, what: str, seconds: float = 8.0) -> Any:
    import asyncio
    import time

    end = time.monotonic() + seconds
    while True:
        got = await fn()
        if got:
            return got
        assert time.monotonic() < end, f"timed out waiting for {what}"
        await asyncio.sleep(0.05)


async def test_a_download_that_stops_is_kept_with_its_reason_until_continued_or_deleted(pc):
    rid = "someone/broken-model-GGUF:Q4_K_M"
    assert (await pc.post("/api/models/download", json={"id": rid})).status == 202

    async def failed():
        d = (await _downloads(pc)).get(rid)
        return d if d and d["state"] == "failed" else None

    d = await _wait_for(failed, "the download to stop")
    assert d["error"] == preview.MSG_DOWNLOAD_STOPPED and 0 < d["done"] < d["total"]
    stopped_at = d["done"]
    # It stays listed (the page offers "Continue download" and "Delete partial files").
    assert (await failed())["done"] == stopped_at

    # Continue: from where it stopped, and this time to the end.
    assert (await pc.post("/api/models/download", json={"id": rid})).status == 202
    d = (await _downloads(pc))[rid]
    assert d["state"] == "downloading" and d["done"] >= stopped_at and "error" not in d

    async def arrived():
        models = (await (await pc.get("/api/models")).json())["models"]
        return any(m["name"] == "broken model" for m in models)

    await _wait_for(arrived, "the model to arrive")


async def test_deleting_a_stopped_download_forgets_it(pc):
    rid = "unsloth/Phi-5-mini-GGUF:Q4_K_M"
    assert (await pc.post("/api/models/download", json={"id": rid})).status == 202
    r = await pc.post("/__preview/fail-downloads")
    assert (await r.json())["failed"] == [rid]
    assert (await _downloads(pc))[rid]["state"] == "failed"
    assert (await pc.post("/api/models/download/cancel", json={"id": rid})).status == 200
    assert rid not in await _downloads(pc)


async def test_after_a_restart_the_old_settings_revision_is_unknown(pc):
    page = await (await pc.get("/api/settings")).json()
    assert (await pc.post("/__preview/restart")).status == 200
    r = await pc.put("/api/settings", json={**page, "digitalRain": False})
    assert r.status == 409 and (await r.json())["error"] == MSG_SETTINGS_STALE
    # What the page does next: load the settings again and make the change to those.
    fresh = await (await pc.get("/api/settings")).json()
    assert fresh["revision"] != page["revision"]
    r = await pc.put("/api/settings", json={**fresh, "digitalRain": False})
    assert r.status == 200 and (await r.json())["digitalRain"] is False


async def test_the_engine_answer_says_where_the_classic_page_is(pc):
    info = await (await pc.get("/api/engine")).json()
    assert info["classicUrl"] == preview.CLASSIC_URL and info["vcRuntimeOk"] is True


async def test_llama_cpp_that_could_not_start_runs_after_a_restart_once_the_cause_is_fixed():
    """What first-run setup's "Try again" does when llama.cpp is installed but didn't start."""
    fake = preview.Fake(first_run=False, unauth=False)
    fake.vc_runtime_ok, fake.server_error = False, preview.MSG_VC_MISSING  # as after engine-problem?kind=vc
    client = TestClient(TestServer(preview.create_app(fake)))
    await client.start_server()
    try:
        async def server() -> dict:
            return (await (await client.get("/api/status")).json())["server"]

        async def settled() -> bool:
            return (await server())["state"] != "starting"

        assert await server() == {"state": "error", "message": preview.MSG_VC_MISSING}
        # Nothing was put right: it starts, and stops with the same problem.
        assert (await client.post("/api/server/restart", json={})).status == 202
        assert (await server())["state"] == "starting"
        await _wait_for(settled, "the start to end")
        assert await server() == {"state": "error", "message": preview.MSG_VC_MISSING}
        # The owner installed the runtime.
        assert (await client.post("/__preview/engine-problem?kind=fixed")).status == 200
        assert (await server())["state"] == "error"  # (it is not started again by itself)
        assert (await client.post("/api/server/restart", json={})).status == 202
        await _wait_for(settled, "the start to end")
        assert await server() == {"state": "running"}
        assert (await (await client.get("/api/engine")).json())["vcRuntimeOk"] is True
    finally:
        await client.close()


async def test_test_helpers_refuse_what_they_do_not_know(pc):
    assert (await pc.post("/__preview/delay?what=everything&seconds=1")).status == 400
    assert (await pc.post("/__preview/engine-problem?kind=gremlins")).status == 400
    assert (await pc.post("/__preview/delay?what=send&seconds=0")).status == 200
