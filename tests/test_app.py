"""Tests for oracle/app.py: the App wired to tools/mockllama.py running in this process (through a
stand-in for the supervisor), or with no llama.cpp at all."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import hashlib
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web

from oracle import app as app_mod
from oracle import chats as chats_mod
from oracle import cluster as cluster_mod
from oracle import engine as engine_mod
from oracle import llamasrv
from oracle import models as models_mod
from oracle import persona as persona_mod
from oracle import websearch
from oracle.app import (
    APP_UPDATE_QUIET_SECONDS,
    ENGINE_BUSY_RETRY_SECONDS,
    ENGINE_RELEASES_LOOKED_AT,
    ENGINE_UPDATE_EVERY,
    MSG_DOWNLOAD_INTERRUPTED,
    MSG_DOWNLOAD_UNFINISHED,
    App,
    _brief,
    _clean_model_settings,
)
from oracle.config import MAX_IDLE_UNLOAD_MINUTES, ConfigStore, Paths
from oracle.llamasrv import RouterClient
from oracle.models import LocalModel
from oracle.schema import NotFound, UserError
from oracle.tools.prompt import NO_RUN_WHY_NOTE
from tests.test_llamasrv import KEY, MOCK_PATH, free_port, mockllama

CACHE = mockllama.CACHE_MODEL_ID
DOWNLOAD = "org/x-GGUF:Q4_K_M"


class FakeSupervisor:
    """What App reads from llamasrv.Supervisor, for a mock router served in this process."""

    waiting = False

    def __init__(self, url: str):
        self.client = RouterClient(url, KEY)
        self.state = "running"
        self.message = ""
        self.base_url = url
        self.api_key = KEY

    async def stop(self) -> None:
        self.state = "stopped"


def local(mid: str, path: str, mmproj: str = "") -> LocalModel:
    return LocalModel(id=mid, name=mid.title(), path=path, shards=[], mmproj=mmproj, size_bytes=1 << 30,
                      quant="Q4_K_M", params="7B", arch="llama", context_max=32768, moe=False, mtime=1.0)


async def wait_for(cond: Any, timeout: float = 8.0, what: str = "condition") -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        v = cond()
        if v:
            return v
        await asyncio.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture
async def make_app(tmp_path: Path):
    made: list[SimpleNamespace] = []

    async def make(*, router: bool = False, server: str | None = str(MOCK_PATH), backend: str = "cpu",
                   local_models: list[LocalModel] | None = None, **router_kw: Any) -> SimpleNamespace:
        app = App(Paths.at(tmp_path / f"home{len(made)}"), headless=True, port=free_port(),
                  server_path_override=server)
        app.loop = asyncio.get_running_loop()
        app.config.update(lambda c: c["engine"].update(backend=backend))
        app._local = list(local_models or [])
        app._refresh_engine_status()  # as start() does
        ns = SimpleNamespace(app=app, router=None, runner=None)
        made.append(ns)
        if router:
            await asyncio.to_thread(app._write_presets)
            router_kw.setdefault("speed", 25.0)
            router_kw.setdefault("fail_load", set())
            router_kw.setdefault("fail_download", set())
            mock = mockllama.create_app(str(app.paths.preset), KEY, 1, **router_kw)
            ns.runner = web.AppRunner(mock, access_log=None)
            await ns.runner.setup()
            site = web.TCPSite(ns.runner, "127.0.0.1", 0)
            await site.start()
            app.supervisor = FakeSupervisor(f"http://127.0.0.1:{ns.runner.addresses[0][1]}")
            ns.router = mock[mockllama.ROUTER_KEY]
            await app._refresh_router_models()
        return ns

    yield make
    for ns in made:
        app = ns.app
        for t in list(app._tasks):
            t.cancel()
        if app._emit_handle is not None:
            app._emit_handle.cancel()
        if isinstance(app.supervisor, FakeSupervisor):
            await app.supervisor.client.close()
        for remote in app._remotes.values():
            await remote.client.close()
        if ns.runner is not None:
            await ns.runner.cleanup()


def read_presets(app: App) -> dict[str, dict[str, str]]:
    return mockllama.parse_ini(app.paths.preset.read_text(encoding="utf-8"))


async def no_restart(app: App, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    calls: list[bool] = []

    async def restart(load_last: bool, *, patient: bool = True) -> None:
        calls.append(load_last)

    async def rescan(force_reload: bool) -> None:
        return None

    monkeypatch.setattr(app, "_restart_server", restart)
    monkeypatch.setattr(app, "_rescan", rescan)
    return calls


# ---------------------------------------------------------------------------
# Preset file: downloaded models, Auto context, paths llama.cpp can't read
# ---------------------------------------------------------------------------


def fake_download(cache: Path, model_id: str) -> Path:
    """The file llama.cpp's Hugging Face cache holds for a downloaded "user/repo:QUANT"."""
    repo, _, quant = model_id.partition(":")
    user, _, name = repo.partition("/")
    f = cache / f"models--{user}--{name}" / "snapshots" / "abc" / f"{name}-{quant}.gguf"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"GGUF")
    return f


async def test_downloaded_model_gets_a_section_only_for_load_options(make_app, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LLAMA_CACHE", str(tmp_path / "hub"))
    fake_download(tmp_path / "hub", DOWNLOAD)
    app = (await make_app(backend="cuda")).app
    app.config.update(lambda c: c["models"].__setitem__(
        DOWNLOAD, {"temperature": 0.2, "topK": 20, "contextSize": 0, "systemPrompt": "Be nice"}))
    app._write_presets()
    # Sampling settings go with each request: no section, so llama.cpp keeps calling it a download.
    assert DOWNLOAD not in read_presets(app)
    app.config.update(lambda c: c["models"].__setitem__(
        DOWNLOAD, {"contextSize": 8192, "gpuLayers": "all", "thinking": "off", "temperature": 0.2}))
    app._write_presets()
    assert read_presets(app)[DOWNLOAD] == {"c": "8192", "n-gpu-layers": "all", "reasoning": "off"}


async def test_no_section_for_a_downloaded_model_whose_files_are_gone(make_app, tmp_path, monkeypatch) -> None:
    # The files were moved or deleted by hand: a section would keep llama.cpp listing the model,
    # and loading it would quietly download it all again (Oracle 3.1.1).
    monkeypatch.setenv("LLAMA_CACHE", str(tmp_path / "hub"))
    (tmp_path / "hub").mkdir()
    app = (await make_app(backend="cuda")).app
    app.config.update(lambda c: c["models"].__setitem__(DOWNLOAD, {"contextSize": 8192}))
    app._write_presets()
    assert DOWNLOAD not in read_presets(app)
    # ...but one on its way gets its settings, and so does one that is back.
    app._downloads[DOWNLOAD] = {"id": DOWNLOAD, "state": "downloading"}
    app._write_presets()
    assert read_presets(app)[DOWNLOAD]["c"] == "8192"
    app._downloads.clear()
    fake_download(tmp_path / "hub", DOWNLOAD)
    app._write_presets()
    assert read_presets(app)[DOWNLOAD]["c"] == "8192"


@pytest.mark.parametrize("backend", ["cuda", "cpu"])
async def test_auto_context_reaches_downloaded_models(make_app, backend: str) -> None:
    app = (await make_app(backend=backend)).app
    app._write_presets()
    glob = read_presets(app)["*"]
    if backend == "cuda":
        assert glob == {"fit-ctx": str(llamasrv.AUTO_CTX_GPU_MAX)}
    else:
        assert glob == {"c": str(models_mod.auto_context(0, app._hw))}


async def test_one_unreadable_path_does_not_break_the_model_list(make_app) -> None:
    good = local("good", "/m/good.gguf")
    bad = local("bad", "/m/bad\x7f.gguf")
    odd_proj = local("proj", "/m/p.gguf", mmproj="/m/mm\udce9.gguf")
    app = (await make_app(local_models=[good, bad, odd_proj])).app
    app._write_presets()
    ini = read_presets(app)
    assert ini["good"]["model"] == "/m/good.gguf"
    assert ini["proj"]["model"] == "/m/p.gguf" and "mmproj" not in ini["proj"]
    assert "bad" not in ini
    assert not bad.usable and "Rename the file or folder" in bad.problem
    assert {m["id"]: m for m in await app.models()}["bad"]["usable"] is False


async def test_brackets_in_folder_names_are_fine(make_app) -> None:
    m = local("qwen", "C:\\Models\\[GGUF] Qwen3\\qwen3-[Q4_K_M].gguf")
    app = (await make_app(local_models=[m])).app
    app._write_presets()
    assert read_presets(app)["qwen"]["model"] == m.path and m.usable


# ---------------------------------------------------------------------------
# Settings of a downloaded model
# ---------------------------------------------------------------------------


async def test_sampling_settings_keep_a_download_loaded_and_deletable(make_app) -> None:
    ns = await make_app(router=True)
    app, router = ns.app, ns.router
    await app.select_model(CACHE)
    await wait_for(lambda: router.models[CACHE].status == "loaded", what="load")
    model = await app.set_model_settings(CACHE, {"temperature": 0.3, "topK": 12})
    assert model["settings"] == {"temperature": 0.3, "topK": 12} and model["source"] == "cache"
    assert router.models[CACHE].status == "loaded" and router.stats["unloads"] == 0
    assert router.models[CACHE].source == "cache"
    assert app._request_options(CACHE) == {"temperature": 0.3, "top_k": 12}
    assert app.status()["firstRun"] is False
    await app.delete_model(CACHE)
    assert CACHE not in router.models
    assert CACHE not in app.config.get()["models"] and app.config.get()["lastModelId"] == ""


async def test_catalog_defaults_are_sent_with_each_chat_request(make_app) -> None:
    app = (await make_app()).app
    entry = next(e for e in models_mod.CATALOG if e.get("defaults"))
    d = entry["defaults"]
    opts = app._request_options(entry["id"])
    assert opts["temperature"] == d["temperature"] and opts["top_k"] == d["topK"]
    app.config.update(lambda c: c["models"].__setitem__(entry["id"], {"temperature": 0.1}))
    assert app._request_options(entry["id"])["temperature"] == 0.1  # the user's own setting wins
    assert app._request_options("my-local-model") == {}
    seen: dict[str, Any] = {}

    async def chat_stream(model: str, messages: list, *, options: dict, on_delta: Any) -> dict:
        seen.update(options)
        return {"content": "ok"}

    app.supervisor = SimpleNamespace(client=SimpleNamespace(chat_stream=chat_stream))  # type: ignore[assignment]
    await app._complete(entry["id"], [{"role": "user", "content": "hi"}], lambda c, r: None)
    assert seen["temperature"] == 0.1 and seen["top_k"] == d["topK"]
    app.supervisor = None


async def test_a_big_download_borrows_memory_before_anybody_listed_the_models(make_app, tmp_path, monkeypatch) -> None:
    """Right after a start Oracle knew no sizes of downloads outside the catalog, and planned a model too
    big for this machine as if it ran here alone (seen on a Mac mini, 2026-12-25)."""
    from oracle.split import GiB, Lender

    mid = "someone/Huge-95B-GGUF:Q4_K_M"
    monkeypatch.setenv("LLAMA_CACHE", str(tmp_path / "hub"))
    fake_download(tmp_path / "hub", mid)
    monkeypatch.setattr(models_mod, "hf_cache_size", lambda m, cache_dir=None: 58 * GiB if m == mid else 0)
    app = (await make_app(backend="cpu")).app
    app._hw = {"ramBytes": 64 * GiB, "gpus": [{"name": "Apple M5 Pro GPU", "vendor": "apple",
                                               "vramBytes": 56 * GiB, "integrated": True}]}
    air = Lender(id="air", name="MacBook Air", endpoint="127.0.0.1:1", gpu_endpoint="127.0.0.1:1", gpu_bytes=18 * GiB)
    monkeypatch.setattr(app.cluster, "lenders", lambda: [air])
    monkeypatch.setattr(app.cluster, "lent_bytes", lambda: air.gpu_bytes)
    app.config.update(lambda c: c.update(downloaded=[mid]))
    app._sizes.clear()
    app._write_presets()
    assert app._pooled == {mid}


async def test_downloaded_model_size_comes_from_the_cache_or_the_catalog(make_app, monkeypatch) -> None:
    ns = await make_app(router=True)
    app = ns.app
    monkeypatch.setattr(models_mod, "hf_cache_size", lambda mid, cache_dir=None: 4321)
    listed = {m["id"]: m for m in await app.models()}
    assert listed[CACHE]["sizeBytes"] == 4321
    entry = next(e for e in models_mod.CATALOG if e.get("sizeBytes"))
    monkeypatch.setattr(models_mod, "hf_cache_size", lambda mid, cache_dir=None: 0)
    assert await app._download_size(entry["id"]) == entry["sizeBytes"]


def test_gpu_layers_setting_must_fit_llama_cpp() -> None:
    assert _clean_model_settings({"gpuLayers": "40"})["gpuLayers"] == "40"
    assert _clean_model_settings({"gpuLayers": 40})["gpuLayers"] == "40"
    assert _clean_model_settings({"gpuLayers": "ALL"})["gpuLayers"] == "all"
    for bad in ("99999", "99999999999", "٣", "-1", True, 2.5):
        with pytest.raises(UserError, match="GPU layers"):
            _clean_model_settings({"gpuLayers": bad})


# ---------------------------------------------------------------------------
# A chat waiting for its model
# ---------------------------------------------------------------------------


async def test_waiting_message_stops_when_the_model_is_unloaded(make_app) -> None:
    ns = await make_app(router=True, speed=1.0)
    app = ns.app
    app.config.update(lambda c: c.__setitem__("lastModelId", CACHE))
    waiting = asyncio.ensure_future(app._ensure_loaded())
    await wait_for(lambda: ns.router.models[CACHE].status == "loading", what="loading")
    await app.unload_model()
    with pytest.raises(UserError, match="unloaded before it finished loading"):
        await asyncio.wait_for(waiting, 6)


async def test_waiting_message_follows_a_switch_to_another_model(make_app, tmp_path: Path) -> None:
    ns = await make_app(router=True, speed=1.0, local_models=[local("alpha", str(tmp_path / "alpha.gguf"))])
    app = ns.app
    app.config.update(lambda c: c.__setitem__("lastModelId", "alpha"))
    waiting = asyncio.ensure_future(app._ensure_loaded())
    await wait_for(lambda: ns.router.models["alpha"].status == "loading", what="alpha loading")
    await app.select_model(CACHE)
    await asyncio.wait_for(waiting, 8)
    assert ns.router.models[CACHE].status == "loaded"


async def test_model_in_use_is_loaded_again_after_llama_cpp_recovers(make_app) -> None:
    ns = await make_app(router=True)
    app = ns.app
    await app.select_model(CACHE)
    await wait_for(lambda: ns.router.models[CACHE].status == "loaded", what="load")
    await app._refresh_router_models()
    ns.router.unload_now(ns.router.models[CACHE])  # what a crash and restart leave behind
    app._on_server_state("restarting", llamasrv.MSG_CRASHED)
    app._on_server_state("running", "")
    await wait_for(lambda: ns.router.models[CACHE].status == "loaded", what="reload after recovery")


async def test_unloading_a_model_that_is_still_loading_is_not_a_failure(make_app) -> None:
    ns = await make_app(router=True, speed=1.0)
    app = ns.app
    await app.select_model(CACHE)
    await wait_for(lambda: ns.router.models[CACHE].status == "loading", what="loading")
    await app.unload_model()
    await wait_for(lambda: ns.router.models[CACHE].status == "unloaded", what="unloaded")
    assert ns.router.models[CACHE].failed  # llama.cpp reports the kill like a crash
    await app._refresh_router_models()
    ev = llamasrv.parse_router_event({"model": CACHE, "event": "status_change",
                                      "data": {"status": "unloaded", "exit_code": 99}})
    assert ev is not None
    await app._on_router_event(ev)
    assert app.status()["model"]["state"] == "unloaded" and "message" not in app.status()["model"]
    assert {m["id"]: m for m in await app.models()}[CACHE]["state"] == "unloaded"


async def test_status_messages_leave_out_raw_log_lines(make_app) -> None:
    app = (await make_app()).app
    msg = ("llama.cpp stopped while starting (exit code 1). It may need more memory."
           "\n\nLast lines of its log:\nggml_cuda_init: secret detail")
    app._on_server_state("error", msg)
    shown = app.status()["server"]["message"]
    assert "secret detail" not in shown and shown.startswith("llama.cpp stopped while starting")
    assert "Settings → Logs" in shown
    assert _brief("plain message") == "plain message" and _brief("") == ""
    app.supervisor = SimpleNamespace(state="error", message=msg, client=None)  # type: ignore[assignment]
    app.config.update(lambda c: c.__setitem__("lastModelId", CACHE))
    with pytest.raises(UserError) as ei:
        await app._ensure_loaded()
    assert "secret detail" not in ei.value.message
    app.supervisor = None


# ---------------------------------------------------------------------------
# First run, engine, starting llama.cpp
# ---------------------------------------------------------------------------


async def test_first_run_does_not_depend_on_llama_cpp_running(make_app) -> None:
    app = (await make_app()).app
    assert app.status()["firstRun"] is True
    app.config.update(lambda c: c.__setitem__("downloaded", [DOWNLOAD]))
    assert app.status()["firstRun"] is False  # llama.cpp isn't even running
    app._server_status = {"state": "error", "message": "x"}
    app._engine_status = {"state": "installing", "progress": 0.5}  # e.g. an update
    assert app.status()["firstRun"] is False


async def test_failed_update_keeps_the_installed_llama_cpp(make_app) -> None:
    app = (await make_app()).app
    app._install_failed("Installing llama.cpp failed. Check your internet connection and try again.")
    st = app.status()["engine"]
    assert st["state"] == "ready" and "keeps working" in st["message"]
    bare = (await make_app(server=None)).app
    bare._install_failed("Installing llama.cpp failed.")
    assert bare.status()["engine"]["state"] == "error"


async def test_missing_custom_engine_falls_back_to_the_installed_build(make_app, tmp_path: Path) -> None:
    app = (await make_app(server=None)).app
    built = tmp_path / "engine" / "llama-server"
    built.parent.mkdir()
    built.write_text("")

    def setup(c: dict) -> None:
        c["engine"].update(serverPath=str(built), tag="b9000", backend="cpu")
        c["settings"].update(engineBackend="custom", enginePath=str(tmp_path / "gone" / "llama-server"))

    app.config.update(setup)
    assert app._server_path() == str(built)
    app._refresh_engine_status()
    st = app.status()["engine"]
    assert st["state"] == "ready" and "isn't there any more" in st["message"]


NOTE = ("Oracle installed llama.cpp's Vulkan build because the CUDA 13.x build couldn't use your graphics card "
        "on this PC. Updating your graphics driver and then reinstalling llama.cpp in Settings may let Oracle use it.")


async def test_install_note_is_shown_until_a_normal_install(make_app, monkeypatch, tmp_path: Path) -> None:
    app = (await make_app(server=None)).app
    restarts = await no_restart(app, monkeypatch)
    app._hw = {"os": "linux", "cpu": "Test CPU", "ramBytes": 16 << 30, "gpus": []}
    results: list[engine_mod.Installed] = []

    def build(tag: str, backend: str, note: str = "") -> engine_mod.Installed:
        exe = tmp_path / "engine" / f"{tag}-{backend}" / "llama-server"
        exe.parent.mkdir(parents=True)
        exe.write_text("")
        return engine_mod.Installed(tag, backend, exe.parent, exe, note)

    async def latest() -> engine_mod.Release:
        return engine_mod.Release(results[0].tag, "", [])

    async def install(rel: engine_mod.Release, backend: str, hw: dict, progress: Any) -> engine_mod.Installed:
        return results.pop(0)

    monkeypatch.setattr(app.installer, "latest", latest)
    monkeypatch.setattr(app.installer, "install", install)
    monkeypatch.setattr(app.installer, "prune", lambda keep: None)

    results.append(build("b9000", "vulkan", NOTE))  # the CUDA build couldn't use the graphics card
    await app._install("auto")
    st = app.status()["engine"]
    assert st["state"] == "ready" and st["backend"] == "vulkan" and st["message"] == NOTE
    assert restarts == [True]
    app._engine_status = {}
    app._refresh_engine_status()  # e.g. the next time Oracle starts
    assert app.status()["engine"]["message"] == NOTE

    # Not about a llama-server chosen by hand.
    own = tmp_path / "mine" / "llama-server"
    own.parent.mkdir()
    own.write_text("")
    app.config.update(lambda c: c["settings"].update(engineBackend="custom", enginePath=str(own)))
    app._refresh_engine_status()
    st = app.status()["engine"]
    assert st["path"] == str(own) and "message" not in st
    app.config.update(lambda c: c["settings"].update(engineBackend="auto", enginePath=""))

    results.append(build("b9001", "cuda"))  # e.g. after a driver update
    await app._install("auto")
    st = app.status()["engine"]
    assert st["state"] == "ready" and st["backend"] == "cuda" and "message" not in st
    assert app.config.get()["engine"]["note"] == ""


async def test_a_note_about_a_build_that_is_gone_is_dropped(make_app, tmp_path: Path) -> None:
    app = (await make_app(server=None)).app
    exe = app.paths.engine_dir / "b9000-cpu" / engine_mod.server_binary_name()
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    app.config.update(lambda c: c["engine"].update(serverPath=str(tmp_path / "gone" / engine_mod.server_binary_name()),
                                                   tag="b8000", backend="vulkan", note=NOTE))
    app._refresh_engine_status()  # falls back to the build still installed
    st = app.status()["engine"]
    assert st["state"] == "ready" and st["path"] == str(exe) and "message" not in st
    assert app.config.get()["engine"]["note"] == ""


class FakeTray:
    def __init__(self) -> None:
        self.start_at_login: list[bool] = []

    def set_start_at_login(self, on: bool) -> None:
        self.start_at_login.append(on)

    def set_status(self, text: str) -> None:
        pass

    def set_models(self, items: list) -> None:
        pass


async def test_start_with_windows_is_read_for_the_command_oracle_registers(make_app, monkeypatch) -> None:
    from oracle import winsys  # (imported before sys.platform says Windows below)

    app = (await make_app()).app
    app.tray = FakeTray()
    command = '"C:\\Program Files\\Oracle\\Oracle.exe" --autostart'
    asked: list[str] = []
    registered = {"on": False}

    def refresh(cmd: str) -> bool:
        asked.append(cmd)
        return registered["on"]

    monkeypatch.setattr(winsys, "is_frozen", lambda: True)
    monkeypatch.setattr(winsys, "app_command", lambda autostart=True: command if autostart else command[:-12])
    monkeypatch.setattr(winsys, "refresh_start_at_login", refresh)
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", "win32")
        app._sync_start_at_login()  # switched off in Task Manager (or not registered)
        assert asked == [command]
        assert app.settings()["startAtLogin"] is False and app.tray.start_at_login == [False]
        registered["on"] = True
        app._sync_start_at_login()
        assert asked == [command, command]
        assert app.settings()["startAtLogin"] is True and app.tray.start_at_login == [False, True]
        # Run from source, Oracle leaves the registry and the setting alone.
        monkeypatch.setattr(winsys, "is_frozen", lambda: False)
        registered["on"] = False
        app._sync_start_at_login()
        assert asked == [command, command] and app.settings()["startAtLogin"] is True


async def test_picking_a_model_while_llama_cpp_starts_does_not_start_it_twice(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    restarts = await no_restart(app, monkeypatch)
    app.config.update(lambda c: c.__setitem__("downloaded", [DOWNLOAD]))
    app._booting = True  # Oracle just started and is about to start llama.cpp
    await app.select_model(DOWNLOAD)  # known from earlier sessions although llama.cpp isn't running
    await asyncio.sleep(0)
    assert restarts == [] and app._pending_load and app.config.get()["lastModelId"] == DOWNLOAD
    app._booting = False
    await app.select_model(DOWNLOAD)
    await asyncio.sleep(0)
    assert restarts == [True]
    with pytest.raises(NotFound):
        await app.select_model("org/never-GGUF:Q4_K_M")


async def test_cached_scan_is_rechecked_before_llama_cpp_first_starts(make_app, monkeypatch,
                                                                      tmp_path: Path) -> None:
    here = tmp_path / "here.gguf"
    here.write_bytes(b"GGUF")
    app = (await make_app(local_models=[local("here", str(here)), local("gone", str(tmp_path / "gone.gguf"))])).app
    seen: list[dict[str, bool]] = []

    async def restart(load_last: bool, *, patient: bool = True) -> None:
        app._write_presets()
        seen.append({m.id: m.usable for m in app._local})

    monkeypatch.setattr(app, "_restart_server", restart)
    app._booting = True
    await app._boot_server()
    assert seen == [{"here": True, "gone": False}] and not app._booting
    assert set(read_presets(app)) - {"*", "default"} == {"here"}


async def test_rescans_run_one_at_a_time(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    active, peak = [0], [0]

    async def scan(folders: list[str], skip: list[str]) -> list[LocalModel]:
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        await asyncio.sleep(0.05)
        active[0] -= 1
        return []

    monkeypatch.setattr(models_mod, "scan", scan)
    await asyncio.gather(*(app._rescan(force_reload=False) for _ in range(3)))
    assert peak[0] == 1


async def test_model_list_is_polled_while_the_event_stream_is_down(make_app, monkeypatch) -> None:
    ns = await make_app(router=True, speed=1.0)
    app = ns.app

    async def no_events(on_open: Any = None):
        raise UserError("llama.cpp isn't answering.", 503)
        yield  # pragma: no cover

    monkeypatch.setattr(app.supervisor.client, "events", no_events)
    watch = asyncio.ensure_future(app._router_watch())
    try:
        ns.router.start_load(ns.router.models[CACHE])  # changes Oracle hears nothing about
        await wait_for(lambda: app._router_models[CACHE].status in ("loading", "loaded"), timeout=6,
                       what="the poller to notice")
    finally:
        watch.cancel()


# ---------------------------------------------------------------------------
# Downloads
# ---------------------------------------------------------------------------


async def test_the_gateway_gets_no_key_while_llama_cpp_is_not_known_to_listen(make_app) -> None:
    """/v1 and the classic page build their own requests from upstream(): they must be held back
    exactly when Oracle's own requests are (RouterClient.suspended), whatever the state says."""
    ns = await make_app(router=True)
    app, sup = ns.app, ns.app.supervisor
    assert app.upstream() == (sup.base_url, KEY)
    sup.client.suspended = True  # llama-server has just exited; the state still says "running"
    assert sup.state == "running" and app.upstream() is None
    sup.client.suspended = False
    assert app.upstream() == (sup.base_url, KEY)
    sup.state = "restarting"
    assert app.upstream() is None


async def test_downloads_stop_when_llama_cpp_restarts(make_app) -> None:
    app = (await make_app()).app
    app._downloads[DOWNLOAD] = {"id": DOWNLOAD, "name": "X", "done": 5, "total": 10, "state": "downloading"}
    app._on_server_state("restarting", llamasrv.MSG_CRASHED)
    [d] = app.status()["downloads"]
    assert d["state"] == "failed" and d["error"] == MSG_DOWNLOAD_INTERRUPTED


async def test_unfinished_download_from_before_is_offered(make_app, tmp_path: Path) -> None:
    half = "org/half-GGUF:Q4_K_M"
    cache_dir = tmp_path / "hf"
    cache_dir.mkdir()
    (cache_dir / mockllama.CACHE_FILE).write_text(json.dumps({"incomplete": [half]}), encoding="utf-8")
    ns = await make_app(router=True, cache_dir=str(cache_dir))
    app = ns.app
    [d] = app.status()["downloads"]
    assert d["id"] == half and d["state"] == "failed" and d["error"] == MSG_DOWNLOAD_UNFINISHED
    assert half not in {m["id"] for m in await app.models()}
    await app.cancel_download(half)  # drops the partial files
    assert half not in ns.router.models


async def test_failed_download_with_partial_files_stays_offered(make_app, monkeypatch) -> None:
    ns = await make_app(router=True, fail_download={DOWNLOAD})
    app = ns.app
    real_sleep = asyncio.sleep
    monkeypatch.setattr(app, "_forget_download_later", lambda mid: real_sleep(0))  # checked below
    await app.download_model(DOWNLOAD)
    await wait_for(lambda: ns.router.models[DOWNLOAD].status == "incomplete", what="the download to fail")
    ev = llamasrv.parse_router_event({"model": DOWNLOAD, "event": "download_failed"})
    assert ev is not None
    await app._on_router_event(ev)
    await app._refresh_router_models()
    assert app._downloads[DOWNLOAD]["state"] == "failed" and app._downloads[DOWNLOAD]["error"]
    monkeypatch.undo()

    async def no_wait(_seconds: float) -> None:
        await real_sleep(0)

    monkeypatch.setattr("oracle.app.asyncio.sleep", no_wait)
    await App._forget_download_later(app, DOWNLOAD)
    assert DOWNLOAD in app._downloads  # partial files are still there: keep offering continue/cancel


async def test_download_double_click_starts_one_download(make_app) -> None:
    ns = await make_app(router=True, speed=1.0)
    await ns.app.download_model(DOWNLOAD)
    await ns.app.download_model(DOWNLOAD)
    assert ns.router.stats["downloads"] == 1


async def _follow(app: App) -> list[str]:
    """Follow the mock router as Oracle does; collects, for every status that calls DOWNLOAD done,
    the state of its model in the list at that moment ("" = not listed)."""
    seen: list[str] = []

    class Page:
        def push(self, st: dict[str, Any]) -> None:
            if any(d["id"] == DOWNLOAD and d["state"] == "done" for d in st["downloads"]):
                rm = app._router_models.get(DOWNLOAD)
                seen.append(rm.status if rm else "")

    app._subs.add(Page())
    app._spawn(app._router_watch())
    await wait_for(lambda: app._sse_connected, what="the event stream")
    return seen


async def test_a_download_is_done_only_once_its_model_is_listed(make_app, monkeypatch) -> None:
    # llama.cpp reads its download folder again before it answers, which can take a while. First-run
    # setup looked for the new model as soon as the download was "done" and found nothing.
    app = (await make_app(router=True)).app
    seen = await _follow(app)
    real = app.supervisor.client.models

    async def slow(reload: bool = False) -> Any:
        await asyncio.sleep(0.4)
        return await real(reload=reload)

    monkeypatch.setattr(app.supervisor.client, "models", slow)
    await app.download_model(DOWNLOAD)
    await wait_for(lambda: seen, what="the download to finish")
    assert set(seen) == {"unloaded"}
    assert DOWNLOAD in {m["id"] for m in await app.models()}


async def test_a_finished_download_survives_a_list_that_cannot_be_read(make_app, monkeypatch) -> None:
    ns = await make_app(router=True)
    app = ns.app
    seen = await _follow(app)
    real = app.supervisor.client.models
    failed: list[bool] = []

    async def flaky(reload: bool = False) -> Any:
        if ns.router.models[DOWNLOAD].status == "unloaded" and not failed:
            failed.append(True)
            raise UserError("llama.cpp didn't answer.", 503)
        return await real(reload=reload)

    await app.download_model(DOWNLOAD)
    monkeypatch.setattr(app.supervisor.client, "models", flaky)
    await wait_for(lambda: seen, what="the next poll to settle the download")
    assert failed and set(seen) == {"unloaded"}


async def test_refused_download_does_not_stay_on_screen(make_app, monkeypatch) -> None:
    ns = await make_app(router=True)
    app = ns.app
    forgot: list[str] = []

    async def forget(mid: str) -> None:
        forgot.append(mid)

    async def refuse(model_id: str) -> None:
        raise UserError("llama.cpp couldn't download it: the repository doesn't exist.", 502)

    monkeypatch.setattr(app, "_forget_download_later", forget)
    monkeypatch.setattr(app.supervisor.client, "download", refuse)
    with pytest.raises(UserError):
        await app.download_model(DOWNLOAD)
    await asyncio.sleep(0)
    assert app._downloads[DOWNLOAD]["state"] == "failed" and forgot == [DOWNLOAD]


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


async def test_a_stale_settings_page_only_applies_what_it_changed(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    await no_restart(app, monkeypatch)
    page = app.settings()  # what the settings page loaded
    assert isinstance(page["revision"], int)
    await app.update_settings({"digitalRain": False})  # the tray icon or another device, meanwhile
    saved = await app.update_settings({**page, "sendWithEnter": False})  # the whole (old) object
    assert saved["digitalRain"] is False and saved["sendWithEnter"] is False
    assert saved["revision"] != page["revision"]
    again = await app.update_settings({**saved, "digitalRain": True})  # an up-to-date page
    assert again["digitalRain"] is True and again["sendWithEnter"] is False


async def test_keep_awake_is_a_setting_that_is_on_until_switched_off(make_app, monkeypatch) -> None:
    from oracle import main as main_mod

    app = (await make_app()).app
    await no_restart(app, monkeypatch)
    assert app.settings()["keepAwake"] is True
    with pytest.raises(UserError, match=r"^Keep this PC awake must be on or off"):
        await app.update_settings({"keepAwake": "no"})
    # What main.py's keep-awake check reads from the real app: remote access on, nothing being written.
    app.config.update(lambda c: c["settings"].__setitem__("remoteMode", "tailscale"))
    monkeypatch.setattr(app, "status", lambda: {"remote": {"mode": "tailscale", "state": "on"}})
    assert app.chat_manager.busy() is False
    assert main_mod.wants_awake(app) is True
    assert main_mod.wants_awake(app, on_battery=True) is False
    saved = await app.update_settings({"keepAwake": False})
    assert saved["keepAwake"] is False and main_mod.wants_awake(app) is False
    monkeypatch.setattr(app.chat_manager, "busy", lambda: True)  # a reply is being written
    assert main_mod.wants_awake(app, on_battery=True) is True


async def test_quit_is_safe_after_oracle_has_stopped(make_app) -> None:
    app = (await make_app()).app
    real, closed = app.loop, asyncio.new_event_loop()
    closed.close()
    app.loop = closed  # as after main()'s loop has ended, when the tray's Quit arrives late
    try:
        app.quit()  # used to raise "Event loop is closed"
        assert not app.quit_event.is_set()
    finally:
        app.loop = real
    app.quit()
    await asyncio.wait_for(app.quit_event.wait(), 2)


async def test_settings_from_an_unknown_revision_are_refused(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    await no_restart(app, monkeypatch)
    with pytest.raises(UserError) as ei:
        await app.update_settings({**app.settings(), "revision": 12345, "digitalRain": False})
    assert ei.value.status == 409 and "Reload the page" in ei.value.message
    assert app.settings()["digitalRain"] is True


MY_SETTINGS = {"userName": "Jo", "requireLoginOnPC": True, "startAtLogin": False, "remoteMode": "tailscale"}
WEB_DIR = Path(__file__).resolve().parents[1] / "oracle" / "web"


def locked_config(monkeypatch: pytest.MonkeyPatch, path: Path, settings: dict) -> list[bool]:
    """config.json holds ``settings`` but can't be read (a virus scanner or OneDrive has it open,
    as often happens right after Windows starts) until the returned flag is cleared."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"settings": settings}), encoding="utf-8")
    locked = [True]
    real = Path.read_text

    def read_text(self: Path, *a: Any, **kw: Any) -> str:
        if self == path and locked[0]:
            raise PermissionError(13, "The process cannot access the file")
        return real(self, *a, **kw)

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(ConfigStore, "READ_RETRY_SECONDS", 0.0)
    return locked


async def started_with_locked_config(make_app, monkeypatch, tmp_path: Path) -> tuple[App, Path, list[bool], list]:
    config = tmp_path / "home0" / "config.json"  # the folder make_app() uses first
    locked = locked_config(monkeypatch, config, MY_SETTINGS)
    app = (await make_app()).app
    assert app.config.unreadable
    await no_restart(app, monkeypatch)
    applied: list = []

    async def apply_remote(mode: str, **kw: Any) -> None:
        applied.append(mode)

    monkeypatch.setattr(app, "_apply_remote", apply_remote)
    monkeypatch.setattr(app, "_apply_start_at_login", lambda enabled: applied.append(("startAtLogin", enabled)))
    return app, config, locked, applied


def on_disk(config: Path) -> dict:
    return json.loads(config.read_bytes())["settings"]


async def test_settings_locked_at_startup_are_not_saved_over(make_app, monkeypatch, tmp_path: Path) -> None:
    app, config, locked, applied = await started_with_locked_config(make_app, monkeypatch, tmp_path)
    page = app.settings()  # the settings page loads while the file still can't be read
    assert page["userName"] == "" and page["requireLoginOnPC"] is False  # the stand-in defaults
    before = config.read_bytes()
    with pytest.raises(UserError) as ei:
        await app.update_settings({**page, "digitalRain": False})
    assert ei.value.status == 503 and "Try again in a moment" in ei.value.message
    assert config.read_bytes() == before
    locked[0] = False  # the other program lets go of the file
    # The page sends back the whole (default) object it loaded, changing one switch: only that
    # switch is applied, on top of the user's own settings.
    saved = await app.update_settings({**page, "digitalRain": False})
    assert saved["digitalRain"] is False and saved["revision"] != page["revision"]
    assert {k: saved[k] for k in MY_SETTINGS} == MY_SETTINGS
    assert {k: on_disk(config)[k] for k in MY_SETTINGS} == MY_SETTINGS and on_disk(config)["digitalRain"] is False
    assert applied == []  # nothing the user chose was switched off


async def test_settings_show_the_file_as_soon_as_it_can_be_read(make_app, monkeypatch, tmp_path: Path) -> None:
    app, config, locked, _ = await started_with_locked_config(make_app, monkeypatch, tmp_path)
    page = app.settings()
    locked[0] = False
    now = app.settings()
    assert {k: now[k] for k in MY_SETTINGS} == MY_SETTINGS and now["revision"] != page["revision"]
    # The page that loaded the defaults is still answered (only what it changed is applied).
    saved = await app.update_settings({**page, "userName": "Sam"})
    assert saved["userName"] == "Sam" and saved["requireLoginOnPC"] is True and saved["remoteMode"] == "tailscale"


async def test_a_paired_device_cant_switch_off_pc_only_settings_after_a_locked_start(
        make_app, monkeypatch, tmp_path: Path) -> None:
    """The gateway checks a paired device against the real settings, not the stand-in defaults,
    and nothing it didn't change is written over the file."""
    from aiohttp.test_utils import TestClient, TestServer

    from oracle.gateway import create_app
    from tests.test_gateway import bearer

    app, config, locked, applied = await started_with_locked_config(make_app, monkeypatch, tmp_path)
    devices = tmp_path / "devices.json"
    devices.write_text(json.dumps({"version": 1, "devices": [
        {"id": "0123456789abcdef", "name": "Phone", "kind": "app", "tokenHash": hashlib.sha256(b"tok").hexdigest()},
    ]}), encoding="utf-8")
    gateway = create_app(app, port=8484, devices_path=devices, web_dir=WEB_DIR, version="1.0.0")
    async with TestClient(TestServer(gateway)) as c:
        page = await (await c.get("/api/settings", headers=bearer("tok"))).json()
        assert page["requireLoginOnPC"] is False  # the stand-in defaults
        r = await c.put("/api/settings", json={**page, "userName": "Phone"}, headers=bearer("tok"))
        assert r.status == 503
        locked[0] = False
        # The phone's page sends back the whole object it loaded, changing only the name.
        r = await c.put("/api/settings", json={**page, "userName": "Phone"}, headers=bearer("tok"))
        assert r.status == 200, await r.text()
        assert {k: on_disk(config)[k] for k in MY_SETTINGS} == {**MY_SETTINGS, "userName": "Phone"}
        # Without a revision every field counts, and is checked against the real settings.
        no_rev = {k: v for k, v in page.items() if k != "revision"}
        r = await c.put("/api/settings", json=no_rev, headers=bearer("tok"))
        assert r.status == 403 and "can only be changed on the PC itself" in (await r.json())["error"]
    assert {k: on_disk(config)[k] for k in ("requireLoginOnPC", "startAtLogin", "remoteMode")} == {
        "requireLoginOnPC": True, "startAtLogin": False, "remoteMode": "tailscale"}
    assert applied == []


@pytest.mark.parametrize("patch, words", [
    ({"openAs": "window"}, "Open chats in must be one of"),
    ({"remoteMode": "internet"}, "Remote access must be one of"),
    ({"startAtLogin": "yes"}, "on or off"),
    ({"idleUnloadMinutes": -5}, "Unload after idle"),
    ({"idleUnloadMinutes": MAX_IDLE_UNLOAD_MINUTES + 1}, "Unload after idle"),
    ({"idleUnloadMinutes": True}, "Unload after idle"),
    ({"idleUnloadMinutes": 2.5}, "Unload after idle"),
    ({"userName": 42}, "name must be text"),
    ({"enginePath": ["x"]}, "path must be text"),
    ({"modelFolders": "C:\\Models"}, "list of folder paths"),
])
async def test_invalid_settings_are_refused_not_replaced(make_app, monkeypatch, patch: dict, words: str) -> None:
    app = (await make_app()).app
    await no_restart(app, monkeypatch)
    before = {k: v for k, v in app.settings().items() if k != "revision"}
    with pytest.raises(UserError, match=words) as ei:
        await app.update_settings(patch)
    assert ei.value.status == 400
    assert {k: v for k, v in app.settings().items() if k != "revision"} == before


async def test_pasted_paths_lose_their_quotes(make_app, monkeypatch, tmp_path: Path) -> None:
    app = (await make_app()).app
    restarts = await no_restart(app, monkeypatch)
    exe = tmp_path / "llama b9000" / "llama-server.exe"
    exe.parent.mkdir()
    exe.write_text("")
    saved = await app.update_settings({"modelFolders": ['"C:\\Models"', "  'D:\\AI'  ", '""'],
                                       "enginePath": f'"{exe}"', "engineBackend": "custom",
                                       "idleUnloadMinutes": 30})
    assert saved["modelFolders"] == ["C:\\Models", "D:\\AI"]
    assert saved["enginePath"] == str(exe) and saved["idleUnloadMinutes"] == 30
    await asyncio.sleep(0)
    assert restarts == [True]


async def test_variables_are_filled_in_only_in_folders_being_added(make_app, monkeypatch, tmp_path: Path) -> None:
    app = (await make_app()).app
    await no_restart(app, monkeypatch)
    monkeypatch.setenv("ORACLE_TEST_SOMEWHERE", str(tmp_path / "x"))
    app.config.update(lambda c: c["settings"].__setitem__("modelFolders", ["$ORACLE_TEST_SOMEWHERE/old"]))
    saved = await app.update_settings({"modelFolders": ["$ORACLE_TEST_SOMEWHERE/old", '"${ORACLE_TEST_SOMEWHERE}/new"',
                                                        str(tmp_path / "x") + "/new"]})
    # The folder already stored stays as it is (the scan doesn't expand it either); the new one is
    # filled in once, and the same folder typed twice is listed once.
    assert saved["modelFolders"] == ["$ORACLE_TEST_SOMEWHERE/old", str(tmp_path / "x") + "/new"]


# ---------------------------------------------------------------------------
# Remote access
# ---------------------------------------------------------------------------


class FakeRemote:
    def __init__(self, mode: str, status: dict):
        self.mode = mode
        self.current = dict(status)
        self.fail_apply = False

    async def status(self) -> dict:
        return dict(self.current)

    async def apply(self, mode: str) -> dict:
        if self.fail_apply:
            raise RuntimeError("Traceback (most recent call last): secret internals")
        self.mode = mode
        return dict(self.current)

    async def urls(self) -> list[str]:
        return ["http://127.0.0.1:8484"]

    def bind_addrs(self) -> list[str]:
        return ["0.0.0.0"] if self.mode == "lan" else []

    async def close(self) -> None:
        return None


async def test_remote_access_remembers_its_share_in_the_data_folder(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "remote.json").write_text(json.dumps({"servedPort": 9123}))  # shared before a port change
    app = App(Paths.at(home), headless=True, port=free_port())
    assert app.remote._state_path == app.paths.remote_state == app.paths.data_dir / "remote.json"
    assert app.remote._served_port == 9123
    assert app.remote._is_ours("http://127.0.0.1:9123")  # so turning it off removes that old share


async def test_remote_access_is_rechecked_and_pushed(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    remote = FakeRemote("tailscale", {"mode": "tailscale", "state": "on", "url": "https://pc.ts.net"})
    app.remote = remote  # type: ignore[assignment]
    await app._apply_remote("tailscale")
    monkeypatch.setattr(app, "REMOTE_CHECK_SECONDS", 0.02)
    monkeypatch.setattr(app, "REMOTE_ON_CHECK_SECONDS", 0.02)
    sub = app.subscribe()
    watch = asyncio.ensure_future(app._remote_watch_loop())
    try:
        remote.current = {"mode": "tailscale", "state": "needs-login", "message": "Sign in to Tailscale."}
        await wait_for(lambda: app.status()["remote"]["state"] == "needs-login", what="recheck")

        async def pushed() -> dict:
            async for st in sub:
                if st["remote"]["state"] == "needs-login":
                    return st
            raise AssertionError("no status")

        await asyncio.wait_for(pushed(), 3)
        assert (await app.remote_status())["state"] == "needs-login"
    finally:
        watch.cancel()
        sub.close()


async def test_remote_errors_are_plain_english(make_app) -> None:
    app = (await make_app()).app
    remote = FakeRemote("off", {"mode": "lan", "state": "on"})
    app.remote = remote  # type: ignore[assignment]
    remote.fail_apply = True
    st = await app._apply_remote("tailscale")
    assert st["state"] == "error" and "secret" not in st["message"] and "Settings → Logs" in st["message"]

    async def cannot_listen(hosts: list[str]) -> None:
        raise OSError(98, "[Errno 98] error while attempting to bind on address ('0.0.0.0', 8484)")

    remote.fail_apply = False
    app.gateway = SimpleNamespace(set_extra_hosts=cannot_listen, local_url=lambda: "http://127.0.0.1:8484/")
    st = await app._apply_remote("lan")
    assert st["state"] == "error" and "Errno" not in st["message"] and "home network" in st["message"]
    # A later check (remote access itself is fine) doesn't hide that Oracle isn't listening.
    assert (await app.remote_status())["state"] == "error"
    app.gateway = None


async def test_settling_a_tailscale_conflict_goes_through_the_app(make_app) -> None:
    """resolve_remote: Tailscale becomes the saved mode, the choice reaches the remote manager, the
    status (with the conflict, then without) is pushed, and a refusal is raised in plain words."""
    app = (await make_app()).app
    conflict = {"mode": "tailscale", "state": "error", "message": "Something else is shared.",
                "conflict": {"target": "http://127.0.0.1:8765", "listening": False, "program": ""}}
    remote = FakeRemote("off", conflict)
    asked: list[tuple[str, str]] = []

    async def resolve(how: str, target: str = "") -> dict:
        asked.append((how, target))
        if remote.fail_apply:
            raise UserError("Tailscale refused to remove the other share (access denied).")
        remote.mode = "tailscale"
        remote.current = {"mode": "tailscale", "state": "on",
                          "url": "https://pc.ts.net" + (":8443" if how == "keep-both" else "")}
        return dict(remote.current)

    remote.resolve = resolve  # type: ignore[attr-defined]
    app.remote = remote  # type: ignore[assignment]
    await app._apply_remote("tailscale")
    assert app.status()["remote"]["conflict"]["target"] == "http://127.0.0.1:8765"  # every page sees it

    for bad in ("", "off", "funnel", None):
        with pytest.raises(UserError):
            await app.resolve_remote(bad, "x")  # type: ignore[arg-type]
    assert asked == [] and app.settings()["remoteMode"] == "off"

    remote.fail_apply = True
    with pytest.raises(UserError) as ei:
        await app.resolve_remote("replace", "http://127.0.0.1:8765")
    assert "access denied" in ei.value.message
    assert app.status()["remote"]["conflict"]["target"] == "http://127.0.0.1:8765"  # the choice is still open
    assert app._remote_applying == 0

    remote.fail_apply = False
    st = await app.resolve_remote("keep-both")
    assert (st["state"], st["url"]) == ("on", "https://pc.ts.net:8443") and "conflict" not in st
    assert app.status()["remote"] == st and app.settings()["remoteMode"] == "tailscale"
    assert asked == [("replace", "http://127.0.0.1:8765"), ("keep-both", "")]
    assert json.loads(app.paths.config.read_bytes())["settings"]["remoteMode"] == "tailscale"


# ---------------------------------------------------------------------------
# Quitting
# ---------------------------------------------------------------------------


async def test_stop_leaves_no_background_work_running(make_app) -> None:
    app = (await make_app()).app
    ended: list[str] = []

    async def forever(name: str) -> None:
        try:
            await asyncio.sleep(3600)
        finally:
            ended.append(name)
            if name == "a":
                app._spawn(forever("late"))  # started while Oracle quits: never runs

    a = app._spawn(forever("a"))
    events = app._events_task = asyncio.ensure_future(forever("events"))
    await asyncio.sleep(0)
    app._emit()
    assert app._emit_handle is not None
    await app.stop()
    assert a.done() and events.done() and app._tasks == [] and app._events_task is None
    assert sorted(ended) == ["a", "events"]
    assert app._emit_handle is None
    after = app._spawn(forever("after"))
    await asyncio.sleep(0)
    assert after.cancelled() and "after" not in ended
    await app._restart_server(load_last=True)  # e.g. a request that was still being answered
    assert app.supervisor is None  # llama.cpp isn't started again


async def test_stop_also_stops_a_llama_cpp_started_meanwhile(make_app) -> None:
    app = (await make_app()).app

    class Sup:
        def __init__(self) -> None:
            self.stops = 0

        async def stop(self) -> None:
            self.stops += 1

    first, second = Sup(), Sup()
    app.supervisor = first  # type: ignore[assignment]

    async def gateway_stop() -> None:
        app.supervisor = second  # type: ignore[assignment]  # a request restarted llama.cpp meanwhile

    app.gateway = SimpleNamespace(stop=gateway_stop)
    await app.stop()
    assert first.stops == 1 and second.stops == 1
    app.supervisor = None
    app.gateway = None


# ---------------------------------------------------------------------------
# Switching models: one runs at a time, and the old one takes a while to go
# ---------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def watching(app: App):
    """Follow llama.cpp's event stream and poll its model list, as the running app does."""
    task = asyncio.ensure_future(app._router_watch())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@contextlib.asynccontextmanager
async def polling(app: App, every: float = 0.1):
    """Read llama.cpp's model list again and again, as the running app does while the event
    stream is down (there every two seconds)."""
    async def poll() -> None:
        while True:
            await asyncio.sleep(every)
            await app._refresh_router_models()

    task = asyncio.ensure_future(poll())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def three_models(tmp_path: Path) -> list[LocalModel]:
    return [local(name, str(tmp_path / f"{name}.gguf")) for name in ("alpha", "beta", "gamma")]


async def loaded_in_oracle_and_llama(ns: SimpleNamespace, mid: str, timeout: float = 10.0) -> None:
    def ready() -> bool:
        m = ns.app.status()["model"]
        return ns.router.models[mid].status == "loaded" and m.get("id") == mid and m.get("state") == "loaded"

    await wait_for(ready, timeout, what=f"{mid} loaded")


@pytest.mark.parametrize("events", [True, False])
async def test_switching_waits_until_the_old_model_is_gone(make_app, tmp_path: Path, events: bool) -> None:
    """llama.cpp keeps a model "loaded" until its process has exited and refuses to load another
    one meanwhile ("model limit reached"): Oracle waits for the old model to go, shows the new
    one as loading all along and never as failed."""
    ns = await make_app(router=True, speed=4.0, unload_seconds=2.0, local_models=three_models(tmp_path))
    app, router = ns.app, ns.router
    async with watching(app) if events else polling(app):
        await app.select_model("alpha")
        await loaded_in_oracle_and_llama(ns, "alpha")
        seen: list[str] = []

        async def watch_status() -> None:
            while True:
                m = app.status()["model"]
                seen.append(m["state"] + ("!" if "message" in m else ""))
                await asyncio.sleep(0.01)

        sampler = asyncio.ensure_future(watch_status())
        try:
            await app.select_model("beta")
            await asyncio.sleep(0.05)
            # The old model is still in memory for llama.cpp, but no longer "loaded" for the user.
            assert router.models["alpha"].status == "loaded" and router.models["alpha"].stopping
            listed = {m["id"]: m["state"] for m in await app.models()}
            assert listed["alpha"] == "unloaded" and listed["beta"] == "loading"
            await loaded_in_oracle_and_llama(ns, "beta")
        finally:
            sampler.cancel()
        assert set(seen) <= {"loading", "loaded"}, sorted(set(seen))
        assert router.models["alpha"].status == "unloaded"
        listed = {m["id"]: m["state"] for m in await app.models()}
        assert listed == {"alpha": "unloaded", "beta": "loaded", "gamma": "unloaded", CACHE: "unloaded"}


@pytest.mark.parametrize("gap", [0.0, 0.03, 0.08, 0.3])
async def test_picking_another_model_and_straight_back_keeps_the_first_loaded(make_app, tmp_path: Path,
                                                                             gap: float) -> None:
    ns = await make_app(router=True, speed=4.0, unload_seconds=1.2, local_models=three_models(tmp_path))
    app, router = ns.app, ns.router
    async with watching(app):
        await app.select_model("alpha")
        await loaded_in_oracle_and_llama(ns, "alpha")
        await app.select_model("beta")
        await asyncio.sleep(gap)
        await app.select_model("alpha")
        await asyncio.sleep(1.5)  # far longer than unloading and loading take here
        await loaded_in_oracle_and_llama(ns, "alpha")
        assert not router.models["alpha"].stopping and router.models["beta"].status == "unloaded"
        listed = {m["id"]: m["state"] for m in await app.models()}
        assert listed["alpha"] == "loaded" and listed["beta"] == "unloaded"


@pytest.mark.parametrize("gap", [0.05, 0.15, 0.3])
async def test_the_last_of_several_quick_picks_is_the_one_loaded(make_app, tmp_path: Path, gap: float) -> None:
    ns = await make_app(router=True, speed=4.0, unload_seconds=1.2, local_models=three_models(tmp_path))
    app, router = ns.app, ns.router
    async with watching(app):
        await app.select_model("alpha")
        await loaded_in_oracle_and_llama(ns, "alpha")
        for pick in ("beta", "gamma", "beta"):
            await app.select_model(pick)
            await asyncio.sleep(gap)
        await asyncio.sleep(1.5)
        await loaded_in_oracle_and_llama(ns, "beta")
        states = {mid: m.status for mid, m in router.models.items()}
        assert states == {"alpha": "unloaded", "beta": "loaded", "gamma": "unloaded", CACHE: "unloaded"}
        listed = {m["id"]: m["state"] for m in await app.models()}  # (none of them "failed")
        assert listed == {"alpha": "unloaded", "beta": "loaded", "gamma": "unloaded", CACHE: "unloaded"}


async def test_a_model_oracle_did_not_know_was_running_is_unloaded_first(make_app, tmp_path: Path) -> None:
    """A request through the API can make llama.cpp load a model behind Oracle's back: a load
    that is refused for lack of room looks again, unloads what is running and tries again."""
    ns = await make_app(router=True, speed=2.0, local_models=three_models(tmp_path))
    app, router = ns.app, ns.router
    router.start_load(router.models["alpha"])  # still loading: llama.cpp won't push it out itself
    assert app._router_models["alpha"].status == "unloaded"  # (what Oracle last heard)
    async with polling(app):
        await app.select_model("beta")
        await loaded_in_oracle_and_llama(ns, "beta")
        assert router.models["alpha"].status == "unloaded"
        listed = {m["id"]: m["state"] for m in await app.models()}
        assert listed["alpha"] == "unloaded" and listed["beta"] == "loaded"


async def test_unload_pressed_during_a_switch_stops_the_switch(make_app, tmp_path: Path) -> None:
    ns = await make_app(router=True, speed=4.0, unload_seconds=2.0, local_models=three_models(tmp_path))
    app, router = ns.app, ns.router
    async with watching(app):
        await app.select_model("alpha")
        await loaded_in_oracle_and_llama(ns, "alpha")
        await app.select_model("beta")
        await asyncio.sleep(0.1)  # alpha is on its way out, beta waits for it
        await app.unload_model()
        await asyncio.sleep(1.5)
        assert {mid: m.status for mid, m in router.models.items()} == {
            "alpha": "unloaded", "beta": "unloaded", "gamma": "unloaded", CACHE: "unloaded"}
        m = app.status()["model"]
        assert m["id"] == "beta" and m["state"] == "unloaded" and "message" not in m


async def test_a_late_question_to_a_model_on_its_way_out_does_not_bring_it_back(make_app, monkeypatch,
                                                                                 tmp_path: Path) -> None:
    """What a model can do is asked (``/props``, autoload=false) as soon as it is loaded. On a slow
    PC that question can reach llama.cpp after the model was asked to go: llama.cpp answers it
    from the exiting process and never loads the model again (the fake llama.cpp once did, which
    made the test above fail now and then on Windows)."""
    real = mockllama.MockRouter.props

    async def late(self, request):
        await asyncio.sleep(0.15)  # handled once alpha is on its way out
        return await real(self, request)

    monkeypatch.setattr(mockllama.MockRouter, "props", late)
    await test_unload_pressed_during_a_switch_stops_the_switch(make_app, tmp_path)


async def test_unload_pressed_in_the_same_instant_as_a_pick_wins(make_app, tmp_path: Path) -> None:
    ns = await make_app(router=True, speed=4.0, local_models=three_models(tmp_path))
    app, router = ns.app, ns.router
    async with watching(app):
        await app.select_model("alpha")  # (its load has not begun yet)
        await app.unload_model()
        await asyncio.sleep(1.0)
        assert router.stats["loads"] == 0 and router.models["alpha"].status == "unloaded"
        m = app.status()["model"]
        assert m["id"] == "alpha" and m["state"] == "unloaded" and "message" not in m
        await app.select_model("alpha")  # and picking it again loads it
        await loaded_in_oracle_and_llama(ns, "alpha")


@pytest.mark.parametrize("case", ["unload", "switch"])
async def test_a_model_stopped_while_loading_is_never_shown_as_failed_later(make_app, monkeypatch, tmp_path: Path,
                                                                           case: str) -> None:
    """llama.cpp kills a model that is unloaded while it loads and reports that like a crash
    until the model is loaded again. That must not surface as "Failed" once some time has
    passed (the owner pressed Unload, or picked another model, on purpose)."""
    monkeypatch.setattr("oracle.app.ORACLE_UNLOAD_GRACE", 0.3)
    ns = await make_app(router=True, speed=1.0, local_models=three_models(tmp_path))
    app, router = ns.app, ns.router
    async with watching(app):
        await app.select_model("alpha")
        await wait_for(lambda: router.models["alpha"].status == "loading", what="alpha loading")
        if case == "unload":
            await app.unload_model()
        else:
            await app.select_model("beta")
        await wait_for(lambda: router.models["alpha"].status == "unloaded", what="alpha gone")
        assert router.models["alpha"].failed  # what llama.cpp says from now on
        for _ in range(4):  # well past the grace time, with the model list read again and again
            await asyncio.sleep(0.25)
            await app._refresh_router_models()
            listed = {m["id"]: m["state"] for m in await app.models()}
            assert listed["alpha"] == "unloaded", listed
            if case == "unload":
                m = app.status()["model"]
                assert m["state"] == "unloaded" and "message" not in m
        if case == "switch":
            await loaded_in_oracle_and_llama(ns, "beta")
        # A load that really fails afterwards is still reported.
        router.fail_load.add("alpha")
        await app.select_model("alpha")
        await wait_for(lambda: app.status()["model"].get("state") == "failed", what="the real failure")
        assert "stopped while loading" in app.status()["model"]["message"]


async def test_a_crash_while_loading_is_shown_as_failed(make_app) -> None:
    ns = await make_app(router=True)
    app = ns.app
    app.config.update(lambda c: c.__setitem__("lastModelId", CACHE))
    for data in ({"status": "loading", "progress": {"stages": ["text_model"], "current": "text_model", "value": 0.5}},
                 {"status": "unloaded", "exit_code": 1}):
        ev = llamasrv.parse_router_event({"model": CACHE, "event": "status_change", "data": data})
        assert ev is not None
        await app._on_router_event(ev)
    m = app.status()["model"]
    assert m["state"] == "failed" and "stopped while loading" in m["message"]
    assert {x["id"]: x for x in await app.models()}[CACHE]["state"] == "failed"


async def test_load_progress_never_goes_back_while_the_model_list_is_read(make_app) -> None:
    """The model list carries no load progress (only the event stream does); reading it every
    two seconds while a model loads must not take the progress bar back to 0."""
    ns = await make_app(router=True, speed=0.6)  # a 2-second load
    app, router = ns.app, ns.router
    async with watching(app):
        await app.select_model(CACHE)
        seen: list[float] = []
        deadline = time.monotonic() + 10
        while router.models[CACHE].status != "loaded" and time.monotonic() < deadline:
            m = app.status()["model"]
            if m["state"] == "loading":
                seen.append(m["progress"])
            await app._refresh_router_models()  # what the poll does
            m = app.status()["model"]
            if m["state"] == "loading":
                seen.append(m["progress"])
            await asyncio.sleep(0.02)
        assert router.models[CACHE].status == "loaded"
        assert seen == sorted(seen), seen
        assert max(seen) >= 0.5 and seen[0] == 0.0
        # A new load starts from 0 again.
        await app.unload_model()
        await wait_for(lambda: router.models[CACHE].status == "unloaded", what="unloaded")
        await app.select_model(CACHE)
        assert app.status()["model"]["progress"] == 0.0


# ---------------------------------------------------------------------------
# Pictures and a model that can't read them
# ---------------------------------------------------------------------------

PICTURE = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40).decode("ascii")


async def reply_of(app: App, chat_id: str) -> dict:
    async def last() -> dict:
        async for ev in app.stream_chat(chat_id):
            if ev["type"] in ("done", "error", "idle"):
                return ev
        raise AssertionError("the stream ended early")

    return await asyncio.wait_for(last(), 20)


async def test_a_chat_with_a_picture_goes_on_with_a_text_only_model(make_app, tmp_path: Path) -> None:
    sees = local("sees", str(tmp_path / "sees.gguf"), mmproj=str(tmp_path / "mmproj-sees.gguf"))
    reads = local("reads", str(tmp_path / "reads.gguf"))
    ns = await make_app(router=True, local_models=[sees, reads])
    app, router = ns.app, ns.router
    sent: list[list[dict]] = []
    real_complete = app.chat_manager._complete

    async def complete(model_id: str, messages: list[dict], on_delta: Any, **more: Any) -> dict:
        sent.append(messages)
        return await real_complete(model_id, messages, on_delta, **more)

    app.chat_manager._complete = complete
    async with watching(app):
        await app.select_model("sees")
        await loaded_in_oracle_and_llama(ns, "sees")
        chat = await app.create_chat()
        await app.send_message(chat["id"], "What is in this picture?", [PICTURE])
        first = await reply_of(app, chat["id"])
        assert first["type"] == "done", first
        assert sent[-1][-1]["content"][1]["type"] == "image_url"

        await app.select_model("reads")
        await loaded_in_oracle_and_llama(ns, "reads")
        assert app.status()["model"]["vision"] is False
        with pytest.raises(UserError, match="can't look at pictures"):
            await app.send_message(chat["id"], "And this one?", [PICTURE])
        # Text only: answered, with a note where the old picture was.
        await app.send_message(chat["id"], "Thanks. Now tell me a joke.")
        second = await reply_of(app, chat["id"])
        assert second["type"] == "done" and second["message"]["content"].strip(), second
        # (Oracle 2.8: the personality is the system message, oracle.persona)
        assert sent[-1][0] == {"role": "system", "content": persona_mod.text(app.config.get()["settings"]) + "\n\n" + NO_RUN_WHY_NOTE.format(why=app._no_commands())}
        assert sent[-1][1] == {"role": "user", "content": "What is in this picture?\n\n[picture]"}
        assert all(isinstance(m["content"], str) for m in sent[-1])
        await app.send_message(chat["id"], "One more, please.")
        assert (await reply_of(app, chat["id"]))["type"] == "done"
        # The picture is still in the chat, and is sent again once a model can read it.
        assert (await app.get_chat(chat["id"]))["messages"][0]["images"] == [PICTURE]

        # Answering the picture message itself with a model that can't read it says so.
        other = await app.create_chat()
        await app.select_model("sees")
        await loaded_in_oracle_and_llama(ns, "sees")
        await app.send_message(other["id"], "Describe it", [PICTURE])
        assert (await reply_of(app, other["id"]))["type"] == "done"
        await app.select_model("reads")
        await loaded_in_oracle_and_llama(ns, "reads")
        await app.regenerate(other["id"])
        again = await reply_of(app, other["id"])
        assert again["type"] == "error" and again["error"] == llamasrv.MSG_NO_VISION
        assert router.models["reads"].status == "loaded"


# ---------------------------------------------------------------------------
# Deleting a downloaded model
# ---------------------------------------------------------------------------


async def test_only_downloads_can_be_deleted(make_app, tmp_path: Path) -> None:
    ns = await make_app(router=True, local_models=[local("alpha", str(tmp_path / "alpha.gguf"))])
    with pytest.raises(UserError, match="only deletes models it downloaded"):
        await ns.app.delete_model("alpha")
    assert "alpha" in ns.router.models and ns.router.stats["unloads"] == 0


async def with_settings_on_the_download(ns: SimpleNamespace) -> dict:
    app = ns.app
    await app.select_model(CACHE)
    await wait_for(lambda: ns.router.models[CACHE].status == "loaded", what="load")
    await app.set_model_settings(CACHE, {"temperature": 0.3, "systemPrompt": "Be brief."})
    app.config.update(lambda c: c.__setitem__("downloaded", [CACHE]))
    cfg = app.config.get()
    assert cfg["lastModelId"] == CACHE and cfg["models"][CACHE]["temperature"] == 0.3
    return cfg


async def test_deleting_a_model_while_llama_cpp_restarts_keeps_its_settings(make_app, monkeypatch) -> None:
    ns = await make_app(router=True)
    app = ns.app
    before = await with_settings_on_the_download(ns)
    real_wait = app._wait_unloaded

    async def restart_meanwhile(deadline: float) -> bool:
        gone = await real_wait(deadline)
        app.supervisor.state = "restarting"  # llama.cpp crashed in the second after Delete was pressed
        client, app.supervisor.client = app.supervisor.client, None
        await client.close()
        return gone

    monkeypatch.setattr(app, "_wait_unloaded", restart_meanwhile)
    try:
        with pytest.raises(UserError) as ei:
            await app.delete_model(CACHE)
        assert ei.value.status == 503 and ei.value.message == "llama.cpp is restarting. Try again in a moment."
        after = app.config.get()
        assert after["models"] == before["models"] and after["lastModelId"] == CACHE
        assert after["downloaded"] == before["downloaded"]
        assert CACHE in ns.router.models  # the model is still there, and so is everything about it
    finally:
        app.supervisor = None  # (its client is closed already)


async def test_a_delete_llama_cpp_refuses_keeps_the_settings(make_app, monkeypatch) -> None:
    ns = await make_app(router=True)
    app = ns.app
    before = await with_settings_on_the_download(ns)

    async def refuse(model_id: str) -> None:
        raise UserError(f"llama.cpp couldn't delete {model_id}: model is in use", 502)

    monkeypatch.setattr(app.supervisor.client, "delete", refuse)
    with pytest.raises(UserError, match="model is in use"):
        await app.delete_model(CACHE)
    after = app.config.get()
    assert after["models"] == before["models"] and after["lastModelId"] == CACHE
    assert after["downloaded"] == before["downloaded"] and CACHE in ns.router.models
    monkeypatch.undo()
    await app.delete_model(CACHE)  # and once it works, everything about the model goes
    after = app.config.get()
    assert CACHE not in ns.router.models and CACHE not in after["models"]
    assert after["lastModelId"] == "" and after["downloaded"] == []


async def test_a_delete_that_went_through_after_all_is_not_undone(make_app, monkeypatch) -> None:
    ns = await make_app(router=True)
    app = ns.app
    await with_settings_on_the_download(ns)
    real_delete = app.supervisor.client.delete

    async def answer_lost(model_id: str) -> None:
        await real_delete(model_id)
        raise UserError("llama.cpp took too long to delete it. Try again in a moment.", 504)

    monkeypatch.setattr(app.supervisor.client, "delete", answer_lost)
    await app.delete_model(CACHE)
    after = app.config.get()
    assert CACHE not in after["models"] and after["lastModelId"] == "" and after["downloaded"] == []


# ---------------------------------------------------------------------------
# Things owners see that nothing else checks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("auto", [True, False])
async def test_the_last_model_is_loaded_at_startup_only_when_that_is_switched_on(make_app, monkeypatch,
                                                                                auto: bool) -> None:
    app = (await make_app()).app
    app.config.update(lambda c: c["settings"].__setitem__("autoLoadLastModel", auto))
    calls = await no_restart(app, monkeypatch)
    await app._boot_server()
    assert calls == [auto]


async def test_restart_loads_the_last_model_only_when_asked(make_app, monkeypatch, tmp_path: Path) -> None:
    ns = await make_app(router=True, local_models=[local("alpha", str(tmp_path / "alpha.gguf"))])
    app, sup = ns.app, ns.app.supervisor
    app.config.update(lambda c: c.__setitem__("lastModelId", "alpha"))

    class Sup(FakeSupervisor):
        def __init__(self, *a: Any, **kw: Any) -> None:
            self.client, self.state, self.message = sup.client, "running", ""
            self.base_url, self.api_key = sup.base_url, sup.api_key

        async def start(self) -> None:
            return None

        async def stop(self) -> None:
            return None  # (the test's router keeps running)

    monkeypatch.setattr(llamasrv, "Supervisor", Sup)
    try:
        await app._restart_server(load_last=False)
        await asyncio.sleep(0.3)
        assert ns.router.stats["loads"] == 0 and ns.router.models["alpha"].status == "unloaded"
        await app._restart_server(load_last=True)
        await wait_for(lambda: ns.router.models["alpha"].status == "loaded", what="the last model to load")
    finally:
        if app._events_task is not None:
            app._events_task.cancel()
            await asyncio.gather(app._events_task, return_exceptions=True)
        app.supervisor = sup


async def test_restart_ends_a_start_that_waits_for_a_question_on_the_macs_screen(make_app, monkeypatch) -> None:
    app = (await make_app(router=True)).app
    kept, made = app.supervisor, []

    class Sup(FakeSupervisor):
        def __init__(self, *a: Any, on_state: Any = None, **kw: Any) -> None:
            self.client, self.state, self.message = kept.client, "starting", ""
            self.base_url, self.api_key = kept.base_url, kept.api_key
            self.on_state, self.waiting, self.ended = on_state, False, asyncio.Event()
            made.append(self)

        async def start(self) -> None:
            if len(made) > 1:
                return
            self.waiting = True
            self.on_state("starting", llamasrv.MSG_START_WAITING)
            await self.ended.wait()
            raise UserError("llama.cpp was stopped before it finished starting.", 503)

        async def stop(self) -> None:
            self.waiting = False
            self.ended.set()

    monkeypatch.setattr(llamasrv, "Supervisor", Sup)
    first = asyncio.create_task(app._restart_server(load_last=False))
    try:
        await wait_for(lambda: app.status()["server"].get("waiting"), what="the status to say that it waits")
        assert app.status()["server"]["state"] == "starting" and "question" in app.status()["server"]["message"]
        await asyncio.wait_for(app._restart_server(load_last=False), 5)
        await asyncio.wait_for(first, 5)
        assert len(made) == 2 and "waiting" not in app.status()["server"]
    finally:
        if app._events_task is not None:
            app._events_task.cancel()
            await asyncio.gather(app._events_task, return_exceptions=True)
        app.supervisor = kept


async def test_download_progress_reaches_the_status(make_app) -> None:
    app = (await make_app()).app
    url = "https://huggingface.co/org/x-GGUF/resolve/main/x-Q4_K_M.gguf"
    for done in (1000, 250_000):
        ev = llamasrv.parse_router_event({"model": DOWNLOAD, "event": "download_progress", "data": {
            "progress": {url: {"done": done, "total": 1_000_000}, url + ".mmproj": {"done": 10, "total": 500}}}})
        assert ev is not None
        await app._on_router_event(ev)
    [d] = app.status()["downloads"]
    assert d["id"] == DOWNLOAD and d["state"] == "downloading" and d["name"]
    assert d["done"] == 250_010 and d["total"] == 1_000_500 and "error" not in d


@pytest.mark.parametrize("enabled", [False, True])
async def test_the_start_with_windows_switch_is_applied(make_app, monkeypatch, enabled: bool) -> None:
    from oracle import winsys

    app = (await make_app()).app
    await no_restart(app, monkeypatch)
    app.config.update(lambda c: c["settings"].__setitem__("startAtLogin", not enabled))
    applied: list[tuple[bool, str]] = []
    monkeypatch.setattr("oracle.app.sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(winsys, "app_command", lambda autostart=True: f"Oracle.exe autostart={autostart}")
    monkeypatch.setattr(winsys, "set_start_at_login", lambda on, command: applied.append((on, command)))
    tray: list[bool] = []
    app.tray = SimpleNamespace(set_start_at_login=tray.append, set_status=lambda text: None,
                               set_models=lambda items: None)
    saved = await app.update_settings({"startAtLogin": enabled})
    assert saved["startAtLogin"] is enabled
    assert applied == [(enabled, "Oracle.exe autostart=True")] and tray == [enabled]
    await app.update_settings({"startAtLogin": enabled, "digitalRain": False})  # unchanged: not applied again
    assert len(applied) == 1
    app.tray = None


async def test_the_daily_check_for_a_newer_llama_cpp(make_app, monkeypatch) -> None:
    app = (await make_app(server=None)).app
    asked: list[int] = []

    async def latest() -> SimpleNamespace:
        asked.append(1)
        return SimpleNamespace(tag="b99999")

    app.installer = SimpleNamespace(latest=latest, list_installed=lambda: [])
    monkeypatch.setattr(app, "_refresh_engine_status", lambda: None)
    app._engine_status = {"state": "ready", "version": "b12939"}

    async def one_round() -> None:
        async def stop_after_one(seconds: float) -> None:
            raise asyncio.CancelledError

        monkeypatch.setattr("oracle.app.asyncio.sleep", stop_after_one)
        try:
            with pytest.raises(asyncio.CancelledError):
                await app._update_check_loop()
        finally:
            monkeypatch.undo()
            monkeypatch.setattr(app, "_refresh_engine_status", lambda: None)

    app.config.update(lambda c: c["settings"].__setitem__("checkUpdates", False))
    await one_round()
    assert asked == [] and app.config.get()["engine"]["latest"] == ""  # switched off: nobody is asked
    app.config.update(lambda c: c["settings"].__setitem__("checkUpdates", True))
    before = time.time()
    await one_round()
    engine = app.config.get()["engine"]
    assert asked == [1] and engine["latest"] == "b99999" and engine["lastUpdateCheck"] >= before
    await one_round()
    assert asked == [1]  # checked within the last day: not again
    app.config.update(lambda c: c["engine"].__setitem__("lastUpdateCheck", time.time() - 2 * 24 * 3600))
    await one_round()
    assert asked == [1, 1]
    # The notice in the status comes from what the check stored.
    monkeypatch.undo()
    app.config.update(lambda c: c["engine"].update(tag="b12939", serverPath=str(MOCK_PATH)))
    app._engine_status = {}
    app._refresh_engine_status()
    assert app.status()["engine"].get("updateAvailable") == "b99999"


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


async def engine_updating_itself(make_app, monkeypatch, starts: list[str]) -> SimpleNamespace:
    """An app whose llama.cpp b9000 was installed 8 days ago, while the daily check knows b9100.
    GitHub has b9100 (out for 2 hours), b9090 (30 hours) and b9080 (2 days). ``starts``: how each
    start of llama.cpp ends ("running" or "error")."""
    app = (await make_app(server=None)).app
    app._hw = {"os": "linux", "cpu": "Test CPU", "ramBytes": 16 << 30, "gpus": []}
    now = time.time()

    def build(tag: str, backend: str = "cpu") -> engine_mod.Installed:
        exe = app.paths.engine_dir / f"{tag}-{backend}" / engine_mod.server_binary_name()
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text("")
        return engine_mod.Installed(tag, backend, exe.parent, exe)

    old = build("b9000")
    app.config.update(lambda c: c["engine"].update(tag="b9000", backend="cpu", serverPath=str(old.server_path),
                                                   installedAt=_iso(now - 8 * 24 * 3600), latest="b9100"))
    app._refresh_engine_status()
    ns = SimpleNamespace(app=app, now=now, old=old, asked=[], installs=[], pruned=[], removed=[], restarts=[],
                         patient=[])

    async def latest(count: int = 15) -> engine_mod.Release:
        ns.asked.append(count)
        rel = engine_mod.Release("b9100", _iso(now - 2 * 3600), [])
        rel.older = [engine_mod.Release("b9090", _iso(now - 30 * 3600), []),
                     engine_mod.Release("b9080", _iso(now - 48 * 3600), [])]
        return rel

    async def install(rel: engine_mod.Release, backend: str, hw: dict, progress: Any) -> engine_mod.Installed:
        ns.installs.append((rel.tag, backend))
        progress(1, 2, f"Downloading llama.cpp {rel.tag}…")
        return build(rel.tag)

    def prune(keep: int, protect: Any = ()) -> None:
        ns.pruned.append([str(p) for p in protect])

    def remove(tag: str, backend: str, protect: Any = ()) -> None:
        ns.removed.append((tag, backend))

    async def restart(load_last: bool, *, patient: bool = True) -> None:
        ns.restarts.append(load_last)
        ns.patient.append(patient)
        app.supervisor = SimpleNamespace(state=starts.pop(0), message="")  # type: ignore[assignment]

    monkeypatch.setattr(app.installer, "latest", latest)
    monkeypatch.setattr(app.installer, "install", install)
    monkeypatch.setattr(app.installer, "prune", prune)
    monkeypatch.setattr(app.installer, "remove", remove)
    monkeypatch.setattr(app, "_restart_server", restart)
    return ns


async def quiet_rounds(ns: SimpleNamespace, start: float) -> None:
    """Rounds of llama.cpp's automatic updates while Oracle has nothing to do, for 10 minutes."""
    app = ns.app
    await app._engine_update_round(start)
    await app._engine_update_round(start + APP_UPDATE_QUIET_SECONDS - 1)
    await app._engine_update_round(start + APP_UPDATE_QUIET_SECONDS)
    if app._install_task is not None:
        await app._install_task


async def test_llama_cpp_updates_itself_a_week_after_its_install(make_app, monkeypatch) -> None:
    ns = await engine_updating_itself(make_app, monkeypatch, ["running"])
    app = ns.app
    for key in ("engineAutoUpdate", "checkUpdates"):  # either switched off: nothing happens
        app.config.update(lambda c, key=key: c["settings"].__setitem__(key, False))
        await quiet_rounds(ns, ns.now)
        assert ns.asked == []
        app.config.update(lambda c, key=key: c["settings"].__setitem__(key, True))
    assert app.settings()["engineAutoUpdate"] is True  # on by default

    await app._engine_update_round(ns.now)  # quiet from now on...
    await app._engine_update_round(ns.now + APP_UPDATE_QUIET_SECONDS - 1)
    assert ns.asked == [] and ns.installs == []
    await app._engine_update_round(ns.now + APP_UPDATE_QUIET_SECONDS)  # ... for 10 minutes
    assert app.status()["engine"]["state"] == "installing"
    await app._install_task
    # The newest build out for a day (not the 2 hours old one), as the recommended build type. No model
    # was in use, so none is loaded; the build from before is kept (to go back to).
    assert ns.asked == [ENGINE_RELEASES_LOOKED_AT] and ns.installs == [("b9090", "auto")]
    assert ns.restarts == [False] and str(ns.old.server_path) in ns.pruned[0] and ns.removed == []
    e = app.config.get()["engine"]
    assert (e["tag"], e["latest"], e["choice"], e["autoFailed"], e["autoNextTry"]) == ("b9090", "b9100", "", "", 0.0)
    st = app.status()["engine"]
    assert st["state"] == "ready" and st["version"] == "b9090" and "message" not in st

    # Installed just now: the next automatic update is a week away.
    await quiet_rounds(ns, ns.now + 3600)
    assert ns.asked == [ENGINE_RELEASES_LOOKED_AT]
    app.config.update(lambda c: c["engine"].update(installedAt=_iso(ns.now - ENGINE_UPDATE_EVERY - 60), tag="b9080"))
    app._engine_status = {}
    app._refresh_engine_status()
    await quiet_rounds(ns, ns.now + 3600)
    assert ns.asked == [ENGINE_RELEASES_LOOKED_AT] * 2


async def test_an_automatic_llama_cpp_update_waits_for_quiet_and_keeps_the_chosen_build_type(make_app,
                                                                                                monkeypatch) -> None:
    ns = await engine_updating_itself(make_app, monkeypatch, ["running", "running"])
    app = ns.app
    busy = [True]
    monkeypatch.setattr(app, "_nothing_going_on", lambda: not busy[0])
    await quiet_rounds(ns, ns.now)
    await quiet_rounds(ns, ns.now + 3600)
    assert ns.asked == []  # a reply (or download, thread, screen run) is under way all the time

    # Chosen by hand earlier: the Vulkan build (an install by hand remembers the choice).
    await app._install("vulkan")
    assert ns.installs == [("b9100", "vulkan")] and ns.restarts == [True]
    assert app.config.get()["engine"]["choice"] == "vulkan"
    app.config.update(lambda c: c["engine"].update(tag="b9000", backend="vulkan", installedAt=_iso(ns.now - 8 * 24 * 3600),
                                                   serverPath=str(ns.old.server_path)))
    app._engine_status = {}
    app._refresh_engine_status()

    # Quiet for 10 minutes, but busy again by the time the download is done: no switch for now
    # (that would restart llama.cpp); another try in an hour.
    busy[0] = False

    async def install(rel: engine_mod.Release, backend: str, hw: dict, progress: Any) -> engine_mod.Installed:
        ns.installs.append((rel.tag, backend))
        busy[0] = True
        exe = app.paths.engine_dir / f"{rel.tag}-{backend}" / engine_mod.server_binary_name()
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text("")
        return engine_mod.Installed(rel.tag, backend, exe.parent, exe)

    monkeypatch.setattr(app.installer, "install", install)
    await quiet_rounds(ns, ns.now)
    assert ns.installs[-1] == ("b9090", "vulkan") and ns.restarts == [True]
    e = app.config.get()["engine"]
    assert e["tag"] == "b9000" and 0 < e["autoNextTry"] - time.time() <= ENGINE_BUSY_RETRY_SECONDS
    assert app.status()["engine"]["state"] == "ready"
    busy[0] = False
    await quiet_rounds(ns, ns.now + 600)
    assert len(ns.installs) == 2  # not before the hour is up
    monkeypatch.setattr(app.installer, "install", lambda *a: (_ for _ in ()).throw(AssertionError("no")))

    async def reuse(rel: engine_mod.Release, backend: str, hw: dict, progress: Any) -> engine_mod.Installed:
        ns.installs.append((rel.tag, backend))
        exe = app.paths.engine_dir / f"{rel.tag}-{backend}" / engine_mod.server_binary_name()
        return engine_mod.Installed(rel.tag, backend, exe.parent, exe)  # (already there: no download)

    monkeypatch.setattr(app.installer, "install", reuse)
    await quiet_rounds(ns, time.time() + ENGINE_BUSY_RETRY_SECONDS + 60)
    assert ns.installs[-1] == ("b9090", "vulkan") and ns.restarts == [True, False]
    assert app.config.get()["engine"]["tag"] == "b9090"


async def test_a_llama_cpp_that_does_not_start_after_an_automatic_update_makes_way_for_the_one_before(
        make_app, monkeypatch) -> None:
    starts = ["error", "running"]
    ns = await engine_updating_itself(make_app, monkeypatch, starts)
    app = ns.app
    # A model is loaded (one that runs on this machine alone): it is loaded again after the switch.
    app.config.update(lambda c: c.__setitem__("lastModelId", "m"))
    app._router_models = {"m": llamasrv.RouterModel(id="m", status="loaded")}
    await quiet_rounds(ns, ns.now)
    assert ns.installs == [("b9090", "auto")] and ns.restarts == [True, True]
    # Only the start that has another build to go back to gives up on a Mac: the other one waits there
    # for a question on the screen.
    assert ns.patient == [False, True]
    assert ns.removed == [("b9090", "cpu")]
    e = app.config.get()["engine"]
    assert (e["tag"], e["serverPath"], e["autoFailed"]) == ("b9000", str(ns.old.server_path), "b9090")
    assert ENGINE_UPDATE_EVERY - 60 < e["autoNextTry"] - time.time() <= ENGINE_UPDATE_EVERY
    app._router_models = {}
    st = app.status()["engine"]
    assert st["state"] == "ready" and st["version"] == "b9000"
    assert st["message"] == ("Oracle updated llama.cpp to b9090 by itself, but it didn't start on this computer, so "
                             "Oracle went back to b9000. It tries a newer one in a week.")

    # Not tried again the next day (although the installed build is old)...
    await quiet_rounds(ns, ns.now + 24 * 3600)
    assert ns.asked == [ENGINE_RELEASES_LOOKED_AT]
    # ... and a week later not the same build again, while it is the newest one out for a day...
    newest = app.installer.latest

    async def still_b9090(count: int = 15) -> engine_mod.Release:
        ns.asked.append(count)
        return engine_mod.Release("b9090", _iso(ns.now - 30 * 3600), [])

    monkeypatch.setattr(app.installer, "latest", still_b9090)
    await quiet_rounds(ns, time.time() + ENGINE_UPDATE_EVERY + 60)
    assert ns.asked == [ENGINE_RELEASES_LOOKED_AT] * 2 and len(ns.installs) == 1
    # ... but the next one, once it has been out for a day.
    monkeypatch.setattr(app.installer, "latest", newest)
    starts.append("running")
    await quiet_rounds(ns, time.time() + ENGINE_UPDATE_EVERY + 2 * 24 * 3600)
    assert ns.installs[-1] == ("b9100", "auto") and app.config.get()["engine"]["tag"] == "b9100"
    assert app.config.get()["engine"]["autoFailed"] == "" and app.status()["engine"].get("message") is None


async def test_llama_cpp_does_not_update_itself_when_it_was_chosen_by_hand(make_app, monkeypatch, tmp_path: Path) -> None:
    ns = await engine_updating_itself(make_app, monkeypatch, [])
    app = ns.app
    own = tmp_path / "mine" / engine_mod.server_binary_name()
    own.parent.mkdir()
    own.write_text("")
    app.config.update(lambda c: c["settings"].update(engineBackend="custom", enginePath=str(own)))
    app._engine_status = {}
    app._refresh_engine_status()
    await quiet_rounds(ns, ns.now)
    assert ns.asked == []
    app.config.update(lambda c: c["settings"].update(engineBackend="auto", enginePath=""))
    app.config.update(lambda c: c["engine"].update(latest="b9000"))  # nothing newer known
    app._engine_status = {}
    app._refresh_engine_status()
    await quiet_rounds(ns, ns.now)
    assert ns.asked == []
    # A program given on the command line (--server) isn't updated either.
    started = (await make_app()).app
    assert started._server_path_override and not started._engine_update_due(time.time())


# ---------------------------------------------------------------------------
# The toolkit: what each model can do, tools in replies, web search
# ---------------------------------------------------------------------------


async def test_what_a_model_can_do_is_asked_at_every_load(make_app, tmp_path: Path) -> None:
    mid = "qwen3.6-local"
    ns = await make_app(router=True, local_models=[local(mid, str(tmp_path / "q.gguf"))])
    app, router = ns.app, ns.router
    async with watching(app):
        await app.select_model(mid)
        await loaded_in_oracle_and_llama(ns, mid)
        model = await wait_for(lambda: "tools" in app.status()["model"] and app.status()["model"], what="the caps")
        assert (model["tools"], model["contextSize"]) == (True, 32768)
        first = app.caps.epoch
        assert first >= 1 and app.toolstate.caps(mid)["tools"] is True  # kept on disk for the model list
        assert next(m for m in await app.models() if m["id"] == mid)["tools"] is True
        assert app._control_tags(mid) and "<|im_end|>" in app._control_tags(mid)

        # Asleep: nothing is asked that would wake it, and what it can do is still known.
        before = dict(router.stats)
        m = router.models[mid]
        m.status = "sleeping"
        router.notify_status(m, "sleeping")
        await wait_for(lambda: app._router_models[mid].status == "sleeping", what="sleeping")
        app._emit()
        await asyncio.sleep(0.2)
        assert app.status()["model"]["tools"] is True and app.caps.epoch == first
        for key in ("wakes", "tokenize_calls", "count_calls"):
            assert router.stats[key] == before[key], key

        # It wakes up for a message with another context size (--fit decides at every load):
        # asked again.
        m.context_length = 16384
        chat = await app.create_chat()
        await app.send_message(chat["id"], "Hello there")
        assert (await reply_of(app, chat["id"]))["type"] == "done"
        assert router.stats["wakes"] == before["wakes"] + 1
        await wait_for(lambda: app.status()["model"].get("contextSize") == 16384, what="the new context size")
        assert app.caps.epoch > first

        # Unloaded: not known for the status any more, still known for the model list.
        await app.unload_model()
        await wait_for(lambda: "tools" not in app.status()["model"], what="the caps to be forgotten")
        assert next(m for m in await app.models() if m["id"] == mid)["tools"] is True


async def test_a_step_of_the_tool_loop_goes_over_the_sampling_settings(make_app) -> None:
    app = (await make_app()).app
    app.config.update(lambda c: c["models"].__setitem__("m", {"temperature": 0.7, "presencePenalty": 1.5}))
    seen: list[dict] = []

    async def chat_stream(model: str, messages: list, *, options: dict, on_delta: Any) -> dict:
        seen.append(dict(options))
        return {"content": "ok"}

    app.supervisor = SimpleNamespace(client=SimpleNamespace(chat_stream=chat_stream))  # type: ignore[assignment]
    await app._complete("m", [{"role": "user", "content": "hi"}], lambda c, r: None)
    await app._complete("m", [{"role": "user", "content": "hi"}], lambda c, r: None,
                        extra={"presence_penalty": 0, "max_tokens": 512, "tool_choice": "auto"})
    assert seen[0] == {"temperature": 0.7, "presence_penalty": 1.5}
    assert seen[1] == {"temperature": 0.7, "presence_penalty": 0, "max_tokens": 512, "tool_choice": "auto"}
    app.supervisor = None


async def test_new_chats_follow_the_web_search_default(make_app) -> None:
    app = (await make_app()).app
    chat = await app.create_chat("A", "", from_pc=True, by="pc")
    assert "tools" not in chat
    await app.update_settings({"webSearchDefault": True})
    # Switched on as the setting says, which only the PC can change: so the PC switched it on.
    for by in ("pc", "d3v1ce00"):
        chat = await app.create_chat("B", "", tools={}, from_pc=by == "pc", by=by)
        assert chat["tools"] == {"web": True, "webBy": "pc"}
        # An app from before 2.0 sends no "tools" (and can't show or switch web search): off.
        chat = await app.create_chat("B", "", tools=None, from_pc=by == "pc", by=by)
        assert "tools" not in chat
    # A switch that was sent wins, and records who sent it.
    chat = await app.create_chat("C", "", tools={"web": False, "screen": False}, by="d3v1ce00")
    assert chat["tools"] == {"web": False, "webBy": "d3v1ce00"}
    chat = await app.update_chat(chat["id"], tools={"web": True}, by="d3v1ce00")
    assert chat["tools"] == {"web": True, "webBy": "d3v1ce00"}
    assert (await app.get_chat(chat["id"]))["tools"] == {"web": True, "webBy": "d3v1ce00"}
    # A project that doesn't exist is refused; screen control can't be switched on yet.
    with pytest.raises(NotFound, match="That project doesn't exist any more."):
        await app.create_chat("D", "", project_id="abcdef1234567890")
    with pytest.raises(NotFound, match="That project doesn't exist any more."):
        await app.update_chat(chat["id"], project_id="abcdef1234567890")
    for call in (lambda: app.create_chat("D", "", tools={"screen": True}, from_pc=True, by="pc"),
                 lambda: app.update_chat(chat["id"], tools={"screen": True}, from_pc=True, by="pc")):
        with pytest.raises(UserError, match=r"^Turn on screen control first: Settings → Tools\.$") as off:
            await call()
        assert off.value.status == 409
    with pytest.raises(UserError, match="only be switched on at the PC itself") as device:
        await app.update_chat(chat["id"], tools={"screen": True}, by="d3v1ce00")
    assert device.value.status == 403


async def test_web_status_and_test_search(make_app) -> None:
    from tests.fakes_tools import FakeSearch

    app = (await make_app()).app
    app.toolkit.search = search = FakeSearch()
    status = await app.web_status()
    assert status == {"enabled": True, "providers": search.health()}
    assert [p["id"] for p in status["providers"]] == ["duckduckgo", "mojeek", "wikipedia"]
    tested = await app.web_test()
    assert tested == {"enabled": True, "providers": search.health(), "offline": False} and search.tested == 1
    search.is_offline = True
    await app.update_settings({"webSearch": False})
    assert await app.web_test() == {"enabled": False, "providers": search.health(), "offline": True}
    assert (await app.web_status())["enabled"] is False


async def test_the_real_search_uses_the_searxng_setting(make_app) -> None:
    app = (await make_app()).app
    assert app.testing is False and isinstance(app.toolkit.search, websearch.Search)
    await app.update_settings({"searxngUrl": "http://127.0.0.1:8888"})
    assert [p["id"] for p in app.toolkit.search.health()][0] == "searxng"


async def test_stop_closes_the_web_connections(make_app) -> None:
    from tests.fakes_tools import FakePages, FakeSearch

    app = (await make_app()).app
    app.toolkit.search, app.toolkit.pages = FakeSearch(), FakePages()
    await app.stop()
    assert app.toolkit.search.closed and app.toolkit.pages.closed


async def test_a_switch_made_from_a_device_is_named_in_the_reply(make_app) -> None:
    app = (await make_app()).app
    devices = {"d3v1ce00": {"name": "Alex's iPhone"}}
    app.gateway = SimpleNamespace(auth=SimpleNamespace(devices=SimpleNamespace(public=devices.get)))
    assert app._device_name("d3v1ce00") == "Alex's iPhone" and app._device_name("other000") == ""
    app.gateway = None
    assert app._device_name("d3v1ce00") == ""


async def test_test_mode_runs_a_forced_tool_and_canned_search(make_app, monkeypatch, tmp_path: Path) -> None:
    """ORACLE_TEST_TOOLS=1 (read when Oracle starts): the tool get_code is forced in a reply to a
    message that names it, with one round, and web search answers from canned pages."""
    monkeypatch.setenv("ORACLE_TEST_TOOLS", "1")
    mid = "qwen3.6-local"
    ns = await make_app(router=True, local_models=[local(mid, str(tmp_path / "q.gguf"))])
    app, router = ns.app, ns.router
    assert app.testing is True
    async with watching(app):
        await app.select_model(mid)
        await loaded_in_oracle_and_llama(ns, mid)
        chat = await app.create_chat()
        await app.send_message(chat["id"], "Use get_code and tell me the code.", from_pc=True, via="pc")
        done = await reply_of(app, chat["id"])
        assert done["type"] == "done", done
        final = done["message"]
        (step,) = final["steps"]
        assert (step["tool"], step["status"], step["result"]) == ("get_code", "done", "ZX-417")
        assert "ZX-417" in final["content"] and final["stats"]["steps"] == 2
        last = router.last_request
        assert last["tool_choice"] == "none" and [t["function"]["name"] for t in last["tools"]] == ["get_code"]
        assert last["presence_penalty"] == 0
        stored = (await app.get_chat(chat["id"]))["messages"]
        assert stored[-2]["via"] == "pc" and stored[-1]["steps"][0]["status"] == "done"

        # Web search in test mode: canned results, no connection leaves the PC.
        chat = await app.create_chat(tools={"web": True}, by="pc")
        await app.send_message(chat["id"], 'mock:tool web_search {"query": "router mode"}', from_pc=True, via="pc")
        done = await reply_of(app, chat["id"])
        assert done["type"] == "done", done
        assert [s["url"] for s in done["message"]["sources"]] == [
            "https://example.org/router", "https://example.com/presets", "https://example.net/sleep"]
        assert done["message"]["steps"][0]["result"] == "3 results · Test search"


# ---------------------------------------------------------------------------
# Projects: the Backend methods, project knowledge, chats in projects
# ---------------------------------------------------------------------------

ROOF_NOTES = "The roof offer is 12,400 euros. The tiles are red."


async def read_as_text(source: Path, kind: str) -> Any:
    """Stands in for the child process that reads files (tests/test_extract.py covers that)."""
    from oracle.extract import Extracted

    text = (await asyncio.to_thread(Path(source).read_bytes)).decode("utf-8")
    return Extracted(text, 0, False, "ready" if text.strip() else "empty", "")


async def with_project(app: App, files: dict[str, str] | None = None, **kw: Any) -> str:
    app.project_store._extract = read_as_text
    made = await app.create_project("House", "Offers for the roof", "Answer briefly.", **kw)
    for name, text in (files or {}).items():
        await app.add_project_file(made["id"], name, text.encode(), added_by="pc")
    await app.project_store.wait_idle()
    return made["id"]


async def test_a_project_chat_gets_its_instructions_files_and_sources(make_app, tmp_path: Path) -> None:
    mid = "qwen3.6-local"
    ns = await make_app(router=True, local_models=[local(mid, str(tmp_path / "q.gguf"))])
    app, router = ns.app, ns.router
    assert "projects" in app.status()["features"]

    # No model picked yet: what the files take, as an estimate, and nothing about a model.
    project_id = await with_project(app, {"notes.txt": ROOF_NOTES})
    opened = await app.get_project(project_id)
    assert opened["knowledge"] == {"tokens": opened["knowledge"]["tokens"], "exact": False}
    assert (opened["instructions"], opened["instructionsBy"], opened["description"]) == \
        ("Answer briefly.", "pc", "Offers for the roof")
    assert [f["name"] for f in opened["files"]] == ["notes.txt"] and opened["files"][0]["status"] == "ready"

    async with watching(app):
        await app.select_model(mid)
        await loaded_in_oracle_and_llama(ns, mid)
        await wait_for(lambda: "contextSize" in app.status()["model"], what="the caps")
        knowledge = (await app.get_project(project_id))["knowledge"]
        assert knowledge == {"mode": "full", "tokens": knowledge["tokens"], "budget": 13_107, "contextSize": 32_768,
                             "exact": True, "modelId": mid, "modelName": app._model_name(mid), "canSearch": True}
        assert router.stats["tokenize_calls"] >= 1  # counted by the loaded model itself

        chat = await app.create_chat(project_id=project_id, by="pc")
        assert chat["projectId"] == project_id
        await app.send_message(chat["id"], "What does the roof cost?", from_pc=True, via="pc")
        done = await reply_of(app, chat["id"])
        assert done["type"] == "done", done
        system = router.last_request["messages"][0]
        assert system["role"] == "system" and system["content"].startswith(persona_mod.text(app.config.get()["settings"])
                                                                           + "\n\n# Project: House\n\nAnswer briefly.")
        assert '<file name="notes.txt">\n' + ROOF_NOTES + "\n</file>" in system["content"]
        assert "tools" not in router.last_request  # (everything fits: no file tools)
        (source,) = done["message"]["sources"]
        assert (source["n"], source["kind"], source["title"], source["read"]) == (1, "file", "notes.txt", True)
        assert [p["chats"] for p in await app.projects()] == [1]

        # Asleep: the page doesn't wake the model to count a new file; the count is an estimate.
        await app.add_project_file(project_id, "more.txt", b"More words about the garden.", added_by="pc")
        await app.project_store.wait_idle()
        m = router.models[mid]
        m.status = "sleeping"
        router.notify_status(m, "sleeping")
        await wait_for(lambda: app._router_models[mid].status == "sleeping", what="sleeping")
        before = dict(router.stats)
        knowledge = (await app.get_project(project_id))["knowledge"]
        assert knowledge["exact"] is False and knowledge["contextSize"] == 32_768 and knowledge["mode"] == "full"
        assert router.stats["tokenize_calls"] == before["tokenize_calls"] and router.stats["wakes"] == before["wakes"]

        # Unloaded: the mode from the last time it was loaded, but no context size to show.
        await app.unload_model()
        await wait_for(lambda: "contextSize" not in app.status()["model"], what="unloaded")
        knowledge = (await app.get_project(project_id))["knowledge"]
        assert knowledge["mode"] == "full" and "contextSize" not in knowledge and knowledge["modelId"] == mid
    assert await app._count_tokens(mid, "anything") is None  # (asking would load it)


async def test_deleting_a_project_keeps_or_deletes_its_chats(make_app) -> None:
    app = (await make_app()).app
    project_id = await with_project(app, {"notes.txt": ROOF_NOTES})
    kept = [await app.create_chat(f"Kept {i}", project_id=project_id, by="pc") for i in range(2)]
    outside = await app.create_chat("Outside", by="pc")
    assert app.chat_store.ids_in_project(project_id) == sorted(c["id"] for c in kept)
    await app.delete_project(project_id)  # chats=keep
    for chat in kept:
        assert "projectId" not in await app.get_chat(chat["id"])
    assert app.chat_store.ids_in_project(project_id) == [] and await app.projects() == []
    assert not app.project_store.exists(project_id)
    assert not (app.paths.projects_dir / project_id).exists()
    with pytest.raises(NotFound, match="That project doesn't exist any more."):
        await app.get_project(project_id)
    with pytest.raises(NotFound, match="That project doesn't exist any more."):
        await app.delete_project(project_id)

    project_id = await with_project(app, {"notes.txt": ROOF_NOTES})
    gone = [await app.create_chat(f"Gone {i}", project_id=project_id, by="pc") for i in range(2)]
    await app.delete_project(project_id, delete_chats=True)
    for chat in gone:
        with pytest.raises(NotFound):
            await app.get_chat(chat["id"])
    assert {c["id"] for c in await app.chats()} == {outside["id"], *(c["id"] for c in kept)}


async def test_a_chat_whose_project_is_gone_is_an_ordinary_chat(make_app, tmp_path: Path) -> None:
    mid = "qwen3.6-local"
    ns = await make_app(router=True, local_models=[local(mid, str(tmp_path / "q.gguf"))])
    app, router = ns.app, ns.router
    project_id = await with_project(app, {"notes.txt": ROOF_NOTES})
    chat = await app.create_chat("In a project", project_id=project_id, by="pc")
    app.project_store.delete(project_id)  # (behind the chats' back: a damaged project.json, say)

    assert "projectId" not in await app.get_chat(chat["id"])
    assert all("projectId" not in c for c in await app.chats())
    async with watching(app):
        await app.select_model(mid)
        await loaded_in_oracle_and_llama(ns, mid)
        await app.send_message(chat["id"], "What does the roof cost?", from_pc=True, via="pc")
        done = await reply_of(app, chat["id"])
    assert done["type"] == "done" and "sources" not in done["message"]
    # (no project block: only the personality, Oracle 2.8, and that nothing can be run, 3.7)
    assert router.last_request["messages"][0] == {
        "role": "system", "content": persona_mod.text(app.config.get()["settings"]) + "\n\n" + NO_RUN_WHY_NOTE.format(why=app._no_commands())}
    assert router.last_request["messages"][1]["role"] == "user"
    # The next change of the chat clears the old id.
    assert app.chat_store.ids_in_project(project_id) == [chat["id"]]
    await app.update_chat(chat["id"], title="Renamed", by="pc", from_pc=True)
    assert app.chat_store.ids_in_project(project_id) == []
    assert (await app.get_chat(chat["id"]))["title"] == "Renamed"


async def test_moving_chats_and_who_changed_the_instructions(make_app) -> None:
    app = (await make_app()).app
    project_id = await with_project(app)
    chat = await app.create_chat("Loose", by="pc")
    moved = await app.update_chat(chat["id"], project_id=project_id, by="d3v1ce00")
    assert moved["projectId"] == project_id and [p["chats"] for p in await app.projects()] == [1]
    out = await app.update_chat(chat["id"], project_id="", by="d3v1ce00")
    assert "projectId" not in out

    changed = await app.update_project(project_id, instructions="Prices in euros.", by="d3v1ce00")
    assert (changed["instructions"], changed["instructionsBy"]) == ("Prices in euros.", "d3v1ce00")
    starred = await app.update_project(project_id, starred=True, by="pc")
    assert starred["starred"] is True and starred["instructionsBy"] == "d3v1ce00"
    renamed = await app.update_project(project_id, name="Roof", by="pc")
    assert renamed["name"] == "Roof" and (await app.projects())[0]["name"] == "Roof"

    # Files: added, read, shown as text, downloaded, removed.
    added = await app.add_project_file(project_id, "notes.txt", ROOF_NOTES.encode(), added_by="d3v1ce00")
    assert added["status"] == "processing" and added["addedBy"] == "d3v1ce00"
    await app.project_store.wait_idle()
    assert await app.project_file_text(project_id, added["id"], 4, 5) == {"text": "roof ", "offset": 4,
                                                                          "total": len(ROOF_NOTES)}
    path, name = app.project_file_path(project_id, added["id"])
    assert name == "notes.txt" and path.read_bytes() == ROOF_NOTES.encode()
    app.check_project_upload(project_id, 1000)
    with pytest.raises(UserError, match="This file is larger than 20 MB.") as refused:
        app.check_project_upload(project_id, 21 * 1024 * 1024)
    assert refused.value.status == 413
    await app.delete_project_file(project_id, added["id"], by="pc")
    assert (await app.get_project(project_id))["files"] == []
    with pytest.raises(NotFound, match="That file isn't in the project any more."):
        await app.project_file_text(project_id, added["id"])


async def test_a_write_from_a_device_switches_screen_control_off(make_app) -> None:
    app = (await make_app()).app
    devices = {"d3v1ce00": {"name": "Alex's iPhone"}}
    app.gateway = SimpleNamespace(auth=SimpleNamespace(devices=SimpleNamespace(public=devices.get)))
    project_id = await with_project(app)
    chat = await app.create_chat("Armed", project_id=project_id, by="pc")
    other = await app.create_chat("Not in it", by="pc")
    screen = app.screen
    for chat_id in (chat["id"], other["id"]):
        app._arm(chat_id)

    def on() -> set[str]:
        return {cid for cid in (chat["id"], other["id"]) if screen.armed(cid)}

    switched_off = "Switched off: this chat was changed from Alex's iPhone."

    # The PC itself, and a device that only stars the project or renames the chat: still on.
    await app.update_project(project_id, instructions="From the PC.", by="pc")
    await app.update_project(project_id, starred=True, by="d3v1ce00")
    await app.update_chat(chat["id"], title="Renamed", by="d3v1ce00")
    await app.add_project_file(project_id, "pc.txt", b"From the PC.", added_by="pc")
    assert on() == {chat["id"], other["id"]}
    assert (await app.get_chat(chat["id"]))["tools"]["screen"] is True
    assert app.status()["screen"]["armed"] == sorted([chat["id"], other["id"]])

    # A device changes the project: every chat of the project is switched off, no other.
    for write in (lambda: app.update_project(project_id, instructions="From the phone.", by="d3v1ce00"),
                  lambda: app.add_project_file(project_id, "phone.txt", b"From the phone.", added_by="d3v1ce00"),
                  lambda: app.delete_project_file(project_id, app.project_store.get(project_id)["files"][0]["id"],
                                                  by="d3v1ce00"),
                  lambda: app.update_chat(chat["id"], system_prompt="Be short.", by="d3v1ce00"),
                  lambda: app.update_chat(chat["id"], tools={"web": False}, by="d3v1ce00"),
                  lambda: app.send_message(chat["id"], "Hello", via="d3v1ce00")):
        app._arm(chat["id"])
        await write()
        assert on() == {other["id"]} and screen.why_off(chat["id"]) == switched_off
        assert (await app.get_chat(chat["id"]))["tools"].get("screenWhy") == switched_off
        assert app.status()["screen"]["armed"] == [other["id"]]
    await app.project_store.wait_idle()
    await reply_of(app, chat["id"])  # (no model: the reply ends with an error)

    # A device whose name isn't known; and the PC sending a message changes nothing.
    app._arm(chat["id"])
    await app.update_chat(chat["id"], system_prompt="Be brief.", by="")
    assert screen.why_off(chat["id"]) == "Switched off: this chat was changed from another device."
    app._arm(chat["id"])
    await app.send_message(chat["id"], "Hello", from_pc=True, via="pc")
    await reply_of(app, chat["id"])
    assert chat["id"] in on()
    # Deleting a chat switches it off too.
    await app.delete_chat(other["id"])
    assert other["id"] not in app.status()["screen"]["armed"]


# ---------------------------------------------------------------------------
# Screen control (design 1.4, 6.1): the controller wired into the app
# ---------------------------------------------------------------------------

CLICKS = 'mock:toolloop computer {"action":"left_click","x":4{n}0,"y":500}'


async def screen_app(make_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, answers: Any = (),
                     tested: bool = True, switch_on: bool = True, max_actions: int = 5) -> SimpleNamespace:
    """The app with the "sees" model (it sees pictures and uses tools) loaded, a FakeScreen for
    the desktop, "Check this PC" passed, the model's pointing test stored (``tested``), and the
    setting switched on with Yes to the native question (``switch_on``)."""
    from tests.fakes_screen import FakeClock, FakeScreen

    sees = local("sees", str(tmp_path / "sees.gguf"), mmproj=str(tmp_path / "mmproj-sees.gguf"))
    ns = await make_app(router=True, local_models=[sees])
    app = ns.app
    await no_restart(app, monkeypatch)
    clock = FakeClock()
    fake = FakeScreen(clock=clock, answers=list(answers))
    app.screen.backend, app.screen.clock, app.screen.sleep = fake, clock, clock.sleep
    asked: list[tuple[str, str]] = []

    async def ask(title: str, message: str) -> bool:
        asked.append((title, message))
        return ns.yes

    monkeypatch.setattr(app, "_ask_native", ask)
    ns.yes, ns.asked, ns.fake, ns.clock = True, asked, fake, clock
    async with watching(app):
        await app.select_model("sees")
        await loaded_in_oracle_and_llama(ns, "sees")
    assert (await app.screen_check())["ok"] is True
    if tested:
        app.toolstate.set_screen_model(app._screen_key("sees"), {"verdict": "pass", "coords": "grid", "hits": 9})
    await app.update_settings({"screenMaxActions": max_actions})
    if switch_on:
        await app.update_settings({"screenControl": True})
    fake.calls.clear()
    return ns


async def test_a_screen_run_from_the_pc_acts_and_ends_with_one_done(make_app, tmp_path: Path, monkeypatch) -> None:
    ns = await screen_app(make_app, tmp_path, monkeypatch, answers=["allow"] * 30)
    app, fake = ns.app, ns.fake
    assert app.settings()["screenControl"] is True and ns.asked[0][0] == "Oracle: screen control"
    chat = await app.create_chat("Notepad", tools={"screen": True}, from_pc=True, by="pc")
    assert chat["tools"]["screen"] is True and app.status()["screen"]["armed"] == [chat["id"]]
    events: list[dict] = []

    async def follow() -> None:
        async for ev in app.stream_chat(chat["id"]):
            events.append(ev)
            if ev["type"] in ("done", "error"):
                return

    await app.send_message(chat["id"], CLICKS, from_pc=True, via="pc")
    await asyncio.wait_for(follow(), 30)
    ends = [ev for ev in events if ev["type"] in ("done", "error")]
    assert [ev["type"] for ev in ends] == ["done"], ends
    clicks = [args for name, args in fake.inputs if name == "click"]
    assert len(clicks) == 5 and all(320 <= x < 1600 and 160 <= y < 900 for x, y, *_ in clicks), clicks
    assert fake.finished == 1 and not app.screen.locked() and app.status()["screen"]["active"] is False
    reply = ends[0]["message"]
    steps = [s for s in reply.get("steps") or [] if s.get("kind") == "screen"]
    assert len(steps) == 6 and sum(1 for s in steps if s.get("acted")) == 5 and all(s.get("shot") for s in steps)
    assert reply["notices"] == ["Screen control stopped: the limit of 5 actions was reached."]
    # The screenshots of the run are served to the PC, and "Delete screenshots now" removes them.
    run_id, _, n = steps[-1]["shot"].partition("/")
    assert app.screenshot_path(chat["id"], run_id, int(n)).is_file()
    await app.delete_screenshots()
    with pytest.raises(NotFound, match="isn't there any more"):
        app.screenshot_path(chat["id"], run_id, int(n))


async def test_a_device_can_ask_for_the_screen_and_answers_in_the_chat(make_app, tmp_path: Path, monkeypatch) -> None:
    """Oracle 3.12: no chat is switched on for it. Written from a phone, the question about the program comes to
    the phone; this computer's own page can't answer it (that could be the model's click)."""
    ns = await screen_app(make_app, tmp_path, monkeypatch, answers=[])  # (nobody at the PC)
    app, fake = ns.app, ns.fake
    chat = await app.create_chat("Notepad", by="d3v1ce00")
    steps: dict[str, dict] = {}
    asked: list[dict] = []

    async def follow() -> dict:
        async for ev in app.stream_chat(chat["id"]):
            step = ev.get("step")
            if ev["type"] == "step" and step.get("status") == "waiting" and step["id"] not in steps:
                steps[step["id"]] = step
                asked.append(step)
                assert app.locked_reason(from_pc=False) and app.answer_locked_reason(from_pc=True)
                assert app.answer_locked_reason(from_pc=False) == ""
                await app.answer_step(chat["id"], step["id"], "allow", step["askId"])
            if len(fake.inputs) >= 7:
                app.screen.stop("chat")
            if ev["type"] in ("done", "error"):
                return ev
        raise AssertionError("the stream ended")

    await app.send_message(chat["id"], CLICKS, via="d3v1ce00")
    reply = await asyncio.wait_for(follow(), 30)
    assert reply.get("error") == "Stopped", reply
    assert len(asked) == 1 and asked[0]["askKind"] == "screen" and "Let Oracle use Notepad" in asked[0]["ask"]
    assert len(fake.inputs) >= 7 and fake.finished >= 1 and not app.screen.locked()
    assert reply["message"]["notices"] == ["Screen control stopped: you pressed Stop."]


async def test_a_chat_switched_on_for_the_screen_alone_is_switched_off_by_a_device(make_app, tmp_path: Path,
                                                                                   monkeypatch) -> None:
    ns = await screen_app(make_app, tmp_path, monkeypatch, answers=["allow"] * 30)
    app = ns.app
    chat = await app.create_chat("Notepad", tools={"screen": True}, from_pc=True, by="pc")
    await app.send_message(chat["id"], "Hello", via="d3v1ce00")
    reply = await reply_of(app, chat["id"])
    assert reply["type"] == "done" and not reply["message"].get("notices"), reply
    assert ns.fake.inputs == []
    assert not app.screen.armed(chat["id"]) and app.status()["screen"]["armed"] == []
    assert (await app.get_chat(chat["id"]))["tools"].get("screenWhy", "").startswith("Switched off")
    # A device can't switch it back on (403); the PC can.
    with pytest.raises(UserError) as refused:
        await app.update_chat(chat["id"], tools={"screen": True}, by="d3v1ce00")
    assert refused.value.status == 403
    assert (await app.update_chat(chat["id"], tools={"screen": True}, from_pc=True, by="pc"))["tools"]["screen"]


async def test_screen_control_stays_off_without_a_check_or_a_yes(make_app, tmp_path: Path, monkeypatch) -> None:
    ns = await screen_app(make_app, tmp_path, monkeypatch, switch_on=False)
    app = ns.app
    ns.yes = False
    with pytest.raises(UserError, match=r"^Screen control stays off\.$") as no:
        await app.update_settings({"screenControl": True})
    assert no.value.status == 403 and app.settings()["screenControl"] is False and len(ns.asked) == 1
    app.toolstate.set_screen_check({})
    ns.yes = True
    with pytest.raises(UserError, match=r"^Check this PC first\.$") as unchecked:
        await app.update_settings({"screenControl": True})
    assert unchecked.value.status == 409 and app.settings()["screenControl"] is False and len(ns.asked) == 1
    assert (await app.screen_check())["ok"] is True
    assert (await app.update_settings({"screenControl": True}))["screenControl"] is True
    # Switching it off needs no question, stops every chat and is not asked again.
    chat = await app.create_chat("x", tools={"screen": True}, from_pc=True, by="pc")
    assert (await app.update_settings({"screenControl": False}))["screenControl"] is False
    assert not app.screen.armed(chat["id"]) and len(ns.asked) == 2


async def test_an_untested_model_never_gets_the_tool(make_app, tmp_path: Path, monkeypatch) -> None:
    ns = await screen_app(make_app, tmp_path, monkeypatch, tested=False, answers=["allow"] * 30)
    app, fake = ns.app, ns.fake
    with pytest.raises(UserError) as refused:
        await app.create_chat("x", tools={"screen": True}, from_pc=True, by="pc")
    assert refused.value.status == 409 and "Test this model" in str(refused.value)
    # Even a chat switched on behind the checks gets an ordinary reply, with no call to the screen.
    chat = await app.create_chat("x", from_pc=True, by="pc")
    app._arm(chat["id"])
    await app.send_message(chat["id"], CLICKS, from_pc=True, via="pc")
    reply = await reply_of(app, chat["id"])
    assert not any(s.get("kind") == "screen" for s in reply.get("message", {}).get("steps") or [])
    assert fake.inputs == [] and "capture" not in fake.names_called()


async def test_test_this_model_needs_a_model_that_sees_and_uses_tools(make_app, tmp_path: Path, monkeypatch) -> None:
    ns = await screen_app(make_app, tmp_path, monkeypatch, tested=False, switch_on=False)
    app = ns.app
    monkeypatch.setattr(app, "screen_testing", True)  # the pointer of the smoke test
    result = await app.screen_test()
    assert result["verdict"] == "pass" and "scores" not in result
    assert app.screen.model_passed(app._screen_key("sees"))
    app.config.update(lambda c: c.__setitem__("lastModelId", ""))
    with pytest.raises(UserError) as none:
        await app.screen_test()
    assert none.value.status == 409


@pytest.mark.parametrize("family, changed", [("qwen", False), ("qwen", True), ("gemma", False)])
async def test_screen_test_uses_live_sampling_and_a_matching_text_baseline(
        make_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, family: str, changed: bool) -> None:
    ns = await screen_app(make_app, tmp_path, monkeypatch, tested=False, switch_on=False)
    app = ns.app
    requests: list[tuple[list[dict], dict]] = []

    async def caps(mid: str) -> llamasrv.ModelCaps:
        assert mid == "sees"
        return llamasrv.ModelCaps(tools=True, family=family, n_ctx=32_768)

    async def complete(mid: str, messages: list[dict], on_delta: Any, *, extra: dict) -> dict:
        requests.append((messages, extra))
        return await app_mod._test_pointer(mid, messages, on_delta, extra=extra)

    monkeypatch.setattr(app.caps, "current", caps)
    monkeypatch.setattr(app.toolkit, "_sampling_changed", lambda mid: changed)
    monkeypatch.setattr(app, "screen_testing", False)
    monkeypatch.setattr(app, "_complete", complete)
    result = await app.screen_test()
    assert result["hits"] == result["total"] == 9 and not ns.fake.calls
    assert result["tokensPerScreenshot"] == 900 and len(requests) == 10
    for _messages, extra in requests:
        assert extra["presence_penalty"] == 0 and extra["parallel_tool_calls"] is False
        if family == "qwen" and not changed:
            assert (extra["temperature"], extra["top_p"], extra["top_k"]) == (0.6, 0.95, 20)
        else:
            assert not {"temperature", "top_p", "top_k"}.intersection(extra)
    for (messages, extra), n in zip(requests[:-1], app_mod.screen_mod.POINTING_ORDER, strict=True):
        question = messages[0]["content"][1]["text"]
        assert question.startswith(f"Click the button labelled {n}.")
        assert ("exactly one computer tool call" in question) == (family == "qwen")
        assert extra["max_tokens"] == app_mod.screen_mod.POINTING_MAX_TOKENS
        if n == 1:
            assert requests[-1][0][0]["content"] == question
    assert requests[-1][1]["max_tokens"] == 1


async def test_native_confirmations_are_asked_only_while_screen_control_is_on(make_app, tmp_path: Path,
                                                                              monkeypatch) -> None:
    ns = await screen_app(make_app, tmp_path, monkeypatch, switch_on=False)
    app = ns.app
    assert await app.confirm_native("pair-code") is True and ns.asked == []
    await app.update_settings({"screenControl": True})
    ns.asked.clear()
    ns.yes = False
    assert await app.confirm_native("pair-code") is False
    assert ns.asked[0][0] == "Oracle: please confirm" and "pairing code" in ns.asked[0][1]

    async def busy(title: str, message: str) -> bool:
        raise UserError("Another question is open.", 409)

    monkeypatch.setattr(app, "_ask_native", busy)
    assert await app.confirm_native("remote") is False


async def test_during_a_run_the_api_is_locked_but_the_four_ways_out(make_app, tmp_path: Path, monkeypatch) -> None:
    """The real app behind the gateway: while the run acts, every change gets 423 except stopping
    a reply, pairing, signing out and stopping the run; a pairing code waits for the native
    question; and Stop ends the run with its notice."""
    import aiohttp
    from aiohttp.test_utils import TestClient, TestServer

    from oracle.gateway import create_app
    from oracle.schema import MSG_LOCKED_DEVICE, MSG_LOCKED_PC
    from tests.test_gateway import bearer, local, pair, remote

    loop = asyncio.get_running_loop()
    seen: dict[str, Any] = {}
    holder: dict[str, Any] = {}

    def during(fake: Any, view: Any) -> str:
        async def probe() -> None:
            c, chat_id, token = holder["client"], holder["chat"], holder["token"]
            seen["status"] = (await (await c.get("/api/status", headers=local(c))).json())["screen"]
            seen["pc"] = await c.post("/api/chats", json={}, headers=local(c))
            seen["pc_body"] = await seen["pc"].json()
            seen["device"] = await c.post("/api/chats", json={}, headers=bearer(token))
            seen["device_body"] = await seen["device"].json()
            seen["send"] = (await c.post(f"/api/chats/{chat_id}/send", json={"content": "Hi"},
                                         headers=bearer(token))).status
            seen["settings"] = (await c.put("/api/settings", json={"userName": "Alex"}, headers=local(c))).status
            seen["code"] = (await c.post("/api/devices/pair-code", json={}, headers=local(c))).status
            seen["wrong_pair"] = (await c.post("/api/pair", json={"code": "WRONG-CODE"},
                                               headers=remote("100.99.99.99"))).status
            seen["chat_stop"] = (await c.post(f"/api/chats/{holder['other']}/stop", json={},
                                              headers=bearer(token))).status
            seen["logout"] = (await c.post("/api/logout", json={}, headers=bearer(holder["second"]))).status
            seen["stop"] = await c.post("/api/screen/stop", json={}, headers=bearer(token))

        asyncio.run_coroutine_threadsafe(probe(), loop).result(20)
        return "allow"

    ns = await screen_app(make_app, tmp_path, monkeypatch, answers=["allow", during] + ["allow"] * 30)
    app, fake = ns.app, ns.fake
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "index.html").write_text("<!doctype html><title>Oracle</title>", encoding="utf-8")
    gw = create_app(app, port=8484, devices_path=tmp_path / "devices.json", web_dir=web_dir, version="2.0.0")
    client = TestClient(TestServer(gw), cookie_jar=aiohttp.DummyCookieJar())
    await client.start_server()
    try:
        holder["client"] = client
        # Pairing while screen control is on waits for the native question.
        ns.asked.clear()
        r = await client.post("/api/devices/pair-code", json={}, headers=local(client))
        assert r.status == 200 and ns.asked and ns.asked[0][0] == "Oracle: please confirm"
        ns.yes = False
        r = await client.post("/api/devices/pair-code", json={}, headers=local(client))
        assert r.status == 403, await r.text()
        ns.yes = True
        r = await client.post("/api/devices/pair-code", json={}, headers=local(client))
        code = (await r.json())["code"]
        token = (await (await pair(client, code)).json())["token"]
        holder["token"] = token
        code = (await (await client.post("/api/devices/pair-code", json={}, headers=local(client))).json())["code"]
        holder["second"] = (await (await pair(client, code, ip="100.77.77.77", name="Tablet")).json())["token"]
        holder["other"] = (await app.create_chat("Other", by="pc"))["id"]

        r = await client.post("/api/chats", json={"tools": {"screen": True}}, headers=local(client))
        assert r.status == 200, await r.text()
        chat = await r.json()
        assert chat["tools"]["screen"] is True
        holder["chat"] = chat["id"]
        r = await client.post(f"/api/chats/{chat['id']}/send", json={"content": CLICKS}, headers=local(client))
        assert r.status == 200, await r.text()
        reply = await reply_of(app, chat["id"])
    finally:
        await client.close()
    assert seen["status"]["active"] is True and seen["status"]["chatId"] == chat["id"]
    assert seen["pc"].status == 423 and seen["pc_body"]["error"] == MSG_LOCKED_PC
    assert seen["device"].status == 423 and seen["device_body"]["error"] == MSG_LOCKED_DEVICE
    assert seen["settings"] == 423 and seen["code"] == 423 and seen["send"] == 423
    assert seen["wrong_pair"] == 400  # an ordinary wrong code, not 423
    assert seen["chat_stop"] == 200 and seen["logout"] == 200
    assert seen["stop"].status == 200
    # The run stopped after the second action, and the reply says so.
    assert reply["type"] in ("done", "error"), reply
    message = reply["message"]
    assert any(n.startswith("Screen control stopped") for n in message.get("notices") or []), message
    assert len([1 for name, _ in fake.inputs if name == "click"]) <= 2
    assert not app.screen.locked()


async def test_esc_on_the_pc_stops_the_reply_with_the_notice(make_app, tmp_path: Path, monkeypatch) -> None:
    ns = await screen_app(make_app, tmp_path, monkeypatch, answers=["allow"] * 30)
    app, fake = ns.app, ns.fake
    fake.esc_after = 2
    chat = await app.create_chat("Notepad", tools={"screen": True}, from_pc=True, by="pc")
    await app.send_message(chat["id"], CLICKS, from_pc=True, via="pc")
    reply = await reply_of(app, chat["id"])
    message = reply["message"]
    assert reply["type"] == "error" and reply["error"] == "Stopped", reply  # (what older apps show)
    stopped = [n for n in message.get("notices") or [] if n.startswith("Screen control stopped")]
    assert len(stopped) == 1 and "Esc" in stopped[0], message
    assert len(fake.inputs) == 2 and not app.screen.locked() and app.screen.armed(chat["id"])


# ---------------------------------------------------------------------------
# Nothing switches, unloads or restarts the model while a reply is using it
# ---------------------------------------------------------------------------


def answering(app: App, monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """Pretend a reply is using the model while ``flag["on"]``."""
    flag = {"on": True}
    monkeypatch.setattr(app.chat_manager, "answering", lambda: flag["on"])
    monkeypatch.setattr(app_mod, "BUSY_POLL_SECONDS", 0.02)
    return flag


async def test_a_switch_asked_for_during_a_reply_waits_until_the_reply_is_finished(make_app, tmp_path: Path,
                                                                                   monkeypatch) -> None:
    ns = await make_app(router=True, speed=4.0, unload_seconds=0.2, local_models=three_models(tmp_path))
    app, router = ns.app, ns.router
    async with watching(app):
        assert await app.select_model("alpha") == ""
        await loaded_in_oracle_and_llama(ns, "alpha")
        busy = answering(app, monkeypatch)
        notice = await app.select_model("beta")
        assert "as soon as the reply" in notice
        await asyncio.sleep(0.3)
        assert app.config.get()["lastModelId"] == "alpha"  # (the reply's next step still finds its model)
        assert router.models["alpha"].status == "loaded" and not router.models["alpha"].stopping
        assert router.models["beta"].status == "unloaded"
        # A later pick replaces the waiting one.
        assert await app.select_model("gamma") != ""
        busy["on"] = False
        await loaded_in_oracle_and_llama(ns, "gamma")
        assert router.models["alpha"].status == "unloaded"


async def test_picking_the_model_in_use_again_cancels_a_waiting_switch(make_app, tmp_path: Path,
                                                                       monkeypatch) -> None:
    ns = await make_app(router=True, speed=4.0, unload_seconds=0.2, local_models=three_models(tmp_path))
    app, router = ns.app, ns.router
    async with watching(app):
        await app.select_model("alpha")
        await loaded_in_oracle_and_llama(ns, "alpha")
        busy = answering(app, monkeypatch)
        assert await app.select_model("beta")
        assert await app.select_model("alpha") == ""  # (it is the model in use: nothing to wait for)
        busy["on"] = False
        await asyncio.sleep(0.5)
        assert router.models["alpha"].status == "loaded" and router.models["beta"].status == "unloaded"
        assert app.config.get()["lastModelId"] == "alpha"


async def test_unload_during_a_reply_waits_until_the_reply_is_finished(make_app, monkeypatch) -> None:
    ns = await make_app(router=True, unload_seconds=0.1)
    app = ns.app
    await app.select_model(CACHE)
    await wait_for(lambda: ns.router.models[CACHE].status == "loaded", what="load")
    await app._refresh_router_models()
    busy = answering(app, monkeypatch)
    assert "unload" in await app.unload_model()
    await asyncio.sleep(0.3)
    assert ns.router.models[CACHE].status == "loaded" and not ns.router.models[CACHE].stopping
    busy["on"] = False
    await wait_for(lambda: ns.router.models[CACHE].status == "unloaded", what="unloaded after the reply")


async def test_llama_cpp_restarts_for_a_setting_only_after_the_reply(make_app, monkeypatch) -> None:
    ns = await make_app(router=True)
    app = ns.app
    calls = await no_restart(app, monkeypatch)
    busy = answering(app, monkeypatch)
    await app.update_settings({"idleUnloadMinutes": 10})
    await asyncio.sleep(0.2)
    assert calls == []
    busy["on"] = False
    await wait_for(lambda: calls == [True], what="restart after the reply")


async def test_new_model_settings_reach_llama_cpp_after_the_reply(make_app, tmp_path: Path, monkeypatch) -> None:
    ns = await make_app(router=True, local_models=three_models(tmp_path))
    app = ns.app
    async with watching(app):
        await app.select_model("alpha")
        await loaded_in_oracle_and_llama(ns, "alpha")
        applied: list[str] = []
        real = app._apply_model_settings

        async def apply(mid: str) -> None:
            applied.append(mid)
            await real(mid)

        monkeypatch.setattr(app, "_apply_model_settings", apply)
        busy = answering(app, monkeypatch)
        await app.set_model_settings("alpha", {"contextSize": 4096})
        await asyncio.sleep(0.2)
        assert applied == [] and ns.router.models["alpha"].status == "loaded"
        assert read_presets(app)["alpha"].get("c") == "4096"  # (saved at once)
        busy["on"] = False
        await wait_for(lambda: applied == ["alpha"], what="settings applied after the reply")


async def test_the_context_button_changes_only_the_context(make_app, tmp_path: Path, monkeypatch) -> None:
    ns = await make_app(router=True, local_models=three_models(tmp_path))
    app = ns.app
    async with watching(app):
        await app.set_model_settings("alpha", {"temperature": 0.3})
        await app.select_model("alpha")
        await loaded_in_oracle_and_llama(ns, "alpha")
        st = app.status()["model"]
        assert st["contextSetting"] == 0 and st["contextMax"] == 32768
        res = await app.set_model_context("alpha", 16384)
        assert res["notice"] == "" and res["model"]["settings"] == {"temperature": 0.3, "contextSize": 16384}
        assert read_presets(app)["alpha"].get("c") == "16384"
        assert app.status()["model"]["contextSetting"] == 16384
        await loaded_in_oracle_and_llama(ns, "alpha")  # (loaded again with it)
        assert (await app.set_model_context("alpha", -1))["model"]["settings"]["contextSize"] == -1
        assert (await app.set_model_context("alpha", 0))["model"]["settings"] == {"temperature": 0.3}
        for bad in (512, -2, True, 1.5, 65536):  # (65536: more than the model's 32768)
            with pytest.raises(UserError):
                await app.set_model_context("alpha", bad)  # type: ignore[arg-type]
        with pytest.raises(NotFound):
            await app.set_model_context("nope", 8192)
        await loaded_in_oracle_and_llama(ns, "alpha")
        busy = answering(app, monkeypatch)
        res = await app.set_model_context("alpha", 8192)
        assert res["notice"] == app_mod.MSG_CONTEXT_AFTER_REPLY
        assert ns.router.models["alpha"].status == "loaded"
        busy["on"] = False


async def test_a_model_in_use_is_not_deleted(make_app, monkeypatch) -> None:
    ns = await make_app(router=True)
    app = ns.app
    await app.select_model(CACHE)
    await wait_for(lambda: ns.router.models[CACHE].status == "loaded", what="load")
    await app._refresh_router_models()
    answering(app, monkeypatch)
    with pytest.raises(UserError, match="still writing a reply"):
        await app.delete_model(CACHE)


async def test_model_busy_counts_screen_control_and_other_apps(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    assert app._model_busy() == ""
    monkeypatch.setattr(app_mod.gateway_proxy, "_in_flight", 1)
    assert app._model_busy() == "api"
    monkeypatch.setattr(app_mod.gateway_proxy, "_in_flight", 0)
    monkeypatch.setattr(app.screen, "locked", lambda: True)
    assert app._model_busy() == "screen"


async def test_no_update_during_a_voice_conversation(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    monkeypatch.setattr(app.voice, "used_within", lambda s: False)
    monkeypatch.setattr(app.speech, "used_within", lambda s: False)
    assert app._quiet_for_update()
    monkeypatch.setattr(app.speech, "used_within", lambda s: True)
    assert not app._quiet_for_update()
    monkeypatch.setattr(app.speech, "used_within", lambda s: False)
    monkeypatch.setattr(app.voice, "used_within", lambda s: True)
    assert not app._quiet_for_update()
    monkeypatch.setattr(app.voice, "used_within", lambda s: False)
    monkeypatch.setattr(app.chat_manager, "answering", lambda: True)
    assert not app._quiet_for_update()


# ---------------------------------------------------------------------------
# Oracle 2.9: the models on the user's other machines (oracle.engines)
# ---------------------------------------------------------------------------

MAC_ID = "3" * 32


async def with_mac(pc: SimpleNamespace, mac: SimpleNamespace, name: str = "Mac mini") -> str:
    """Let the PC's App use the Mac's llama.cpp (as a paired, lending Mac's relay would)."""
    from oracle import engines

    url = mac.app.supervisor.base_url
    key = engines.machine_key(MAC_ID)
    pc.app._remotes = {key: engines.Remote(key=key, machine_id=MAC_ID, name=name, client=RouterClient(url, KEY))}
    await pc.app._refresh_router_models()
    return key


async def test_the_most_a_downloaded_model_takes_comes_from_its_file(make_app, tmp_path, monkeypatch) -> None:
    """Up to Oracle 3.8.0 the size a request gets now counted as the most the model takes: on a Mac
    that was 8,192, so nobody could choose the 16K Oracle's tools need, and no command ran."""
    from oracle import engines
    from tests.test_gguf import model_kvs, write_gguf

    monkeypatch.setenv("LLAMA_CACHE", str(tmp_path / "hub"))
    write_gguf(fake_download(tmp_path / "hub", CACHE), model_kvs(context=131_072))
    ns = await make_app(router=True)
    app = ns.app
    ns.router.models[CACHE].context_length = 8192
    async with watching(app):
        await app.select_model(CACHE)
        await loaded_in_oracle_and_llama(ns, CACHE)
        # (both come in the background: the most from the file, today's size from the model itself)
        await wait_for(lambda: {"contextMax", "contextSize"} <= app.status()["model"].keys(), what="both context sizes")
        st = app.status()["model"]
        assert st["contextMax"] == 131_072 and st["contextSize"] == 8192
        assert next(m for m in await app.models() if m["id"] == CACHE)["contextMax"] == 131_072
        assert "Choose 16K or more with the Context button" in app._no_room(CACHE, 8192)
        with pytest.raises(UserError, match="at most 131,072 tokens"):
            await app.set_model_context(CACHE, 262_144)
        res = await app.set_model_context(CACHE, 16_384)
        assert res["model"]["settings"]["contextSize"] == 16_384 and read_presets(app)[CACHE].get("c") == "16384"

    # A file that can't be read: not known, so nothing is refused, and llama.cpp's number isn't taken for it.
    app._trained.clear()
    monkeypatch.setattr(models_mod, "hf_cache_context", lambda mid, cache_dir=None: 0)
    assert not next(m for m in await app.models() if m["id"] == CACHE)["contextMax"] and app._context_max(CACHE) == 0
    assert (await app.set_model_context(CACHE, 32_768))["model"]["settings"]["contextSize"] == 32_768
    # A model on another machine: that machine knows, this one doesn't.
    pc = await make_app(router=True)
    await with_mac(pc, ns)
    remote = engines.remote_id(CACHE, MAC_ID)
    entry = next(m for m in await pc.app.models() if m["id"] == remote)
    assert "contextMax" not in entry and pc.app._context_max(remote) == 0
    assert "Choose 16K or more for it on Mac mini (Settings → Models)." in pc.app._no_room(remote, 8192)


async def test_the_models_on_another_machine_are_listed_with_its_name(make_app) -> None:
    from oracle import engines

    pc = await make_app(router=True)
    mac = await make_app(router=True)
    key = await with_mac(pc, mac)
    remote = engines.remote_id(CACHE, MAC_ID)
    assert remote == f"{CACHE}@{key}" and engines.split_id(remote) == (CACHE, key)
    models = {m["id"]: m for m in await pc.app.models()}
    assert CACHE in models and remote in models
    m = models[remote]
    assert m["source"] == "machine" and m["machine"] == {"id": key, "name": "Mac mini"}
    assert m["name"].endswith(" · Mac mini") and m["state"] == "unloaded"
    # Nothing about it goes into this machine's presets.ini.
    await pc.app.set_model_settings(remote, {"temperature": 0.3, "contextSize": 8192, "thinking": "off",
                                             "systemPrompt": "Be brief."})
    assert pc.app.config.get()["models"][remote] == {"temperature": 0.3, "systemPrompt": "Be brief."}
    await asyncio.to_thread(pc.app._write_presets)
    assert not any("@" in section for section in read_presets(pc.app))
    with pytest.raises(UserError, match="runs on Mac mini. Change its context size there"):
        await pc.app.set_model_context(remote, 8192)
    with pytest.raises(UserError, match="is on Mac mini. Delete it there"):
        await pc.app.delete_model(remote)
    # Other apps on the /v1 API get this machine's models only.
    assert pc.app.resolve_model_for_api(remote) != remote


async def test_a_model_on_another_machine_loads_and_answers_there_while_this_one_keeps_its_own(make_app) -> None:
    from oracle import engines

    pc = await make_app(router=True)
    mac = await make_app(router=True)
    await with_mac(pc, mac)
    remote = engines.remote_id(CACHE, MAC_ID)
    await pc.app.select_model(CACHE)
    await wait_for(lambda: pc.router.models[CACHE].status == "loaded", what="the PC's model")
    await pc.app.select_model(remote)
    await wait_for(lambda: mac.router.models[CACHE].status == "loaded", what="the Mac's model")
    # Several models at once: the PC's model stays loaded, the Mac's runs on the Mac.
    assert pc.router.models[CACHE].status == "loaded"
    await pc.app._ensure_loaded()
    got = await pc.app._complete(remote, [{"role": "user", "content": "Say hi."}], lambda c, r: None)
    assert got["content"] and mac.router.last_request["model"] == CACHE
    assert pc.router.last_request is None
    await pc.app._refresh_router_models()
    assert pc.app._router_models[remote].status == "loaded"


async def test_a_machine_that_went_away_is_named_in_the_error(make_app) -> None:
    from oracle import engines

    pc = await make_app(router=True)
    mac = await make_app(router=True)
    await with_mac(pc, mac)
    remote = engines.remote_id(CACHE, MAC_ID)
    assert remote in pc.app._router_models
    pc.app._remotes = {}
    await pc.app._refresh_router_models()
    assert remote not in pc.app._router_models
    with pytest.raises(UserError, match="can't be reached right now"):
        await pc.app._complete(remote, [{"role": "user", "content": "Hi"}], lambda c, r: None)
    client = pc.app._router_client()
    assert client is not None and await client.tokenize(remote, "hi") is None


async def test_this_machine_offers_its_llama_server_to_the_machines_it_lends_itself_to(make_app) -> None:
    pc = await make_app(router=True)
    assert pc.app._own_router() is None  # (not before the gate in front of it is there)
    await pc.app._gate.start()
    try:
        assert pc.app._own_router() == (pc.app._gate.port, KEY)
        assert pc.app._gate.port != int(pc.app.supervisor.base_url.rsplit(":", 1)[1])
        # A chat from another machine being answered here: no switch, unload or restart under it.
        assert pc.app._model_busy() == ""
        pc.app._gate.in_flight = 1
        assert pc.app._model_busy() == "machine"
        pc.app._gate.in_flight = 0
        pc.app.supervisor.state = "stopped"
        assert pc.app._own_router() is None
    finally:
        await pc.app._gate.stop()


async def test_a_model_the_other_machine_uses_itself_is_left_alone(make_app, tmp_path: Path) -> None:
    """Switching to a model on the Mac and pressing Unload on the PC unload only what the PC
    loaded there: the model the Mac's own user loaded stays (it may be answering)."""
    from oracle import engines

    pc = await make_app(router=True)
    mac = await make_app(router=True, local_models=three_models(tmp_path))
    mac.router.models_max = 2
    await with_mac(pc, mac)
    await mac.app.select_model("alpha")  # (on the Mac, by its own user)
    await wait_for(lambda: mac.router.models["alpha"].status == "loaded", what="the Mac's own model")
    await pc.app._refresh_router_models()
    writes: list[int] = []
    real_write = pc.app._write_presets
    pc.app._write_presets = lambda: writes.append(1) or real_write()  # type: ignore[method-assign]
    beta = engines.remote_id("beta", MAC_ID)
    await pc.app.select_model(beta)
    await wait_for(lambda: mac.router.models["beta"].status == "loaded", what="the PC's model on the Mac")
    assert mac.router.models["alpha"].status == "loaded"
    assert beta in pc.app._remote_mine and engines.remote_id("alpha", MAC_ID) not in pc.app._remote_mine
    assert not writes, "a model on another machine rewrote this machine's presets.ini"
    # The PC switches to another model there: its own goes, the Mac user's stays.
    gamma = engines.remote_id("gamma", MAC_ID)
    await pc.app.select_model(gamma)
    await wait_for(lambda: mac.router.models["gamma"].status == "loaded", what="the PC's next model on the Mac")
    await wait_for(lambda: mac.router.models["beta"].status == "unloaded", what="the PC's first model there gone")
    assert mac.router.models["alpha"].status == "loaded"
    # Unload on the PC: the selected model goes, the Mac user's stays.
    await pc.app.unload_model()
    await wait_for(lambda: mac.router.models["gamma"].status == "unloaded", what="the selected model unloaded")
    assert mac.router.models["alpha"].status == "loaded"
    assert not pc.app._remote_mine


async def test_a_machine_that_answers_slowly_keeps_its_models_listed(make_app, monkeypatch) -> None:
    from oracle import engines

    pc = await make_app(router=True)
    mac = await make_app(router=True)
    key = await with_mac(pc, mac)
    remote = engines.remote_id(CACHE, MAC_ID)
    assert remote in pc.app._router_models

    async def slow(*_a: Any, **_k: Any) -> Any:
        await asyncio.sleep(30)

    monkeypatch.setattr(engines, "REMOTE_LIST_TIMEOUT", 0.2)
    monkeypatch.setattr(pc.app._remotes[key].client, "models", slow)
    started = time.monotonic()
    assert await pc.app._refresh_router_models()
    assert time.monotonic() - started < 5
    assert remote in pc.app._router_models and CACHE in pc.app._router_models


async def test_a_model_too_big_for_this_machine_is_refused_before_loading(make_app, monkeypatch) -> None:
    """GPT-OSS 120B (65 GB) on a 64 GB Mac mini with a 56 GB GPU limit, 2026-12-20: llama.cpp
    loaded it and stopped partway through the first answer with "Compute error"."""
    GiB = 1 << 30
    big = local("gpt-oss-120b-F16", "/m/gpt-oss-120b-F16.gguf")
    big.size_bytes, big.moe, big.name = 65_400_000_000, True, "GPT OSS 120B"
    small = local("qwen", "/m/qwen.gguf")
    ns = await make_app(local_models=[big, small])
    app = ns.app
    app._hw = {"ramBytes": 64 * GiB, "gpus": [{"name": "Apple M5 Pro GPU", "vendor": "apple",
                                               "vramBytes": 56 * GiB, "integrated": True}]}
    text = app._load_refusal(big.id)
    assert text and "too big to run on this Mac" in text and "Settings → Machines" in text
    assert app._load_refusal(small.id) is None
    assert app._load_refusal("gpt-oss-120b-F16@0123456789ab") is None  # that machine checks itself
    # Memory the other machines lend counts...
    monkeypatch.setattr(app.cluster, "endpoints", lambda: ["127.0.0.1:9"])
    monkeypatch.setattr(app.cluster, "lent_bytes", lambda: 16 * GiB)
    assert app._load_refusal(big.id) is None
    # ... and "This machine" in the model's settings tries anyway.
    monkeypatch.setattr(app.cluster, "lent_bytes", lambda: 0)
    assert app._load_refusal(big.id)
    app.config.update(lambda c: c["models"].setdefault(big.id, {}).update(placement="local"))
    assert app._load_refusal(big.id) is None


async def test_a_model_close_to_the_macs_limit_does_not_borrow(make_app) -> None:
    """Gemma 4 E4B BF16 (14.94 GiB) on a 24 GB MacBook Air (18 GiB for its GPU) borrowed from the Mac mini
    for want of 0.2 GiB of spare room, and wrote 3.2 tokens a second instead of 9.8 (2026-12-25)."""
    GiB = 1024 ** 3
    app = (await make_app()).app
    size, lent = 16_044_650_176, 48 * GiB
    app._hw = {"ramBytes": 24 * GiB, "gpus": [{"name": "Apple M4 GPU", "vendor": "apple",
                                               "vramBytes": 18 * GiB, "integrated": True}]}
    assert not app._use_pool({}, size, False, lent)
    assert app._use_pool({"placement": "pool"}, size, False, lent)  # (the person's choice counts)
    assert app._use_pool({"contextSize": 131072}, size, False, lent)  # (such a context needs the room)
    assert app._use_pool({}, 17 * GiB, False, lent)  # too close: no room for even a short context
    # A graphics card shares its memory with the screen: as before.
    app._hw = {"ramBytes": 32 * GiB, "gpus": [{"name": "RTX", "vendor": "nvidia", "vramBytes": 18 * GiB}]}
    assert app._use_pool({}, size, False, lent)


async def test_reload_model_unloads_and_loads_the_selected_model_again(make_app, monkeypatch,
                                                                       tmp_path: Path) -> None:
    """Settings → Models / the model picker: "Reload model" (Jake, 2026-12-20: after pairing the
    PC, GPT-OSS 120B kept running on the Mac mini alone until it loaded afresh)."""
    ns = await make_app(router=True, speed=4.0, local_models=three_models(tmp_path))
    app = ns.app
    loads: list[str] = []
    real_load = llamasrv.RouterClient.load

    async def spy(self: Any, model_id: str) -> bool:
        loads.append(model_id)
        return await real_load(self, model_id)

    monkeypatch.setattr(llamasrv.RouterClient, "load", spy)
    async with watching(app):
        await app.select_model("alpha")
        await loaded_in_oracle_and_llama(ns, "alpha")
        assert await app.reload_model() == ""
        await loaded_in_oracle_and_llama(ns, "alpha")
    assert loads == ["alpha", "alpha"]


async def test_reload_model_needs_a_selected_model(make_app) -> None:
    app = (await make_app()).app
    app.config.update(lambda c: c.update(lastModelId=""))
    with pytest.raises(UserError, match="No model is selected"):
        await app.reload_model()


async def test_reload_model_waits_for_the_reply_being_written(make_app, monkeypatch) -> None:
    app = (await make_app()).app
    app.config.update(lambda c: c.update(lastModelId="alpha"))
    monkeypatch.setattr(app, "_model_busy", lambda: "reply")
    assert await app.reload_model() == app_mod.MSG_RELOAD_LATER
    assert "model" in app._deferred


# ---------------------------------------------------------------------------
# The live monitor (Oracle 3.0)
# ---------------------------------------------------------------------------


async def test_the_monitor_shows_this_machine_and_the_reply_being_written(make_app) -> None:
    ns = await make_app(router=True, local_models=[local("alpha", "/m/alpha.gguf")])
    app = ns.app
    seen: list[dict] = []
    gate = asyncio.Event()

    async def chat_stream(model: str, messages: list, *, options: dict, on_delta: Any) -> dict:
        for _ in range(5):
            on_delta("x", "")
        seen.append((await app.monitor())["machines"][0])
        await gate.wait()
        return {"content": "xxxxx", "stats": {"tokensPerSecond": 31.5}}

    real = app.supervisor
    app.supervisor = SimpleNamespace(client=SimpleNamespace(chat_stream=chat_stream))  # type: ignore[assignment]
    got: list[str] = []
    task = asyncio.ensure_future(app._complete("alpha", [{"role": "user", "content": "hi"}],
                                               lambda c, r: got.append(c)))
    await wait_for(lambda: seen, what="a reading while the reply is written")
    me = seen[0]
    assert me["self"] is True and me["state"] == "ok" and got == ["x"] * 5
    live = me["live"]
    assert live["ram"]["totalBytes"] > 0 and live["v"] == 1
    [reply] = live["models"]["replies"]
    assert reply["model"] == "alpha" and reply["tokens"] == 5 and reply["phase"] == "writing"
    assert reply["machine"] == ""
    gate.set()
    await task
    app.supervisor = real
    after = (await app.monitor())["machines"][0]["live"]["models"]
    assert after["replies"] == [] and after["last"]["tokensPerSecond"] == 31.5 and after["forOthers"] == 0
    assert "monitor" in app.status()["features"]


async def test_presets_give_each_model_only_the_machines_it_needs(make_app, monkeypatch) -> None:
    from oracle import split
    from oracle.split import GiB, Lender

    MINI = 56 * GiB  # Jake's Mac mini; his PC lends its card (8 GB) and its memory
    PC = Lender(id="pc", name="Gaming PC", endpoint="127.0.0.1:1", gpu_endpoint="127.0.0.1:2",
                gpu_bytes=8 * GiB, ram_bytes=22 * GiB, ram_first=True)
    assert split.plan(60 * GiB, MINI, [PC]).rpc == "127.0.0.1:2"
    big = local("mistral-5-nano-Q8", "/m/mistral-5-nano-Q8.gguf")
    big.size_bytes, big.moe, big.name = 54 * GiB, False, "Mistral 5 Nano"
    huge = local("gpt-oss-120b-F16", "/m/gpt-oss-120b-F16.gguf")
    huge.size_bytes, huge.moe, huge.name = 61 * GiB, False, "GPT OSS 120B"
    small = local("qwen", "/m/qwen.gguf")
    ns = await make_app(local_models=[big, huge, small])
    app = ns.app
    app._hw = {"ramBytes": 64 * GiB, "gpus": [{"name": "Apple M5 Pro GPU", "vendor": "apple",
                                               "vramBytes": MINI, "integrated": True}]}
    assert models_mod.own_bytes(app._hw) == MINI
    assert models_mod.own_bytes({"ramBytes": 32 * GiB, "gpus": []}) == int(0.7 * 32 * GiB)
    monkeypatch.setattr(app.cluster, "lenders", lambda: [PC])
    monkeypatch.setattr(app.cluster, "lent_bytes", lambda: PC.gpu_bytes + PC.ram_bytes)

    def sections() -> dict[str, dict[str, str]]:
        app._write_presets()
        out: dict[str, dict[str, str]] = {}
        name = ""
        for line in app.paths.preset.read_text(encoding="utf-8").splitlines():
            if line.startswith("["):
                name = line.strip("[]")
                out[name] = {}
            elif "=" in line and name:
                key, _, value = line.partition("=")
                out[name][key.strip()] = value.strip()
        return out

    got = sections()
    assert "rpc" not in got[small.id]  # (fits here: no other machine)
    assert got[big.id]["rpc"] == "127.0.0.1:2" and "fit-target" not in got[big.id]
    assert got[huge.id]["rpc"] == "127.0.0.1:1" and got[huge.id]["fit-target"].endswith(",1024")
    assert app._pooled == {big.id, huge.id}
    listed: dict[str, Any] = {m["id"]: m for m in await app.models()}
    assert listed[big.id]["poolText"] == "Uses this machine first, then Gaming PC’s graphics memory."
    assert "poolWarning" not in listed[big.id] and "poolText" not in listed[small.id]
    # Over Wi-Fi the model says so.
    slow = Lender(**{**PC.__dict__, "slow_link": True})
    monkeypatch.setattr(app.cluster, "lenders", lambda: [slow])
    sections()
    listed = {m["id"]: m for m in await app.models()}
    assert "Gaming PC is slow" in listed[big.id]["poolWarning"] and "network cable" in listed[big.id]["poolWarning"]
    # A context set large by hand needs room nobody can count: everything, in the better order.
    monkeypatch.setattr(app.cluster, "lenders", lambda: [PC])
    app.config.update(lambda c: c["models"].setdefault(big.id, {}).update(contextSize=131072))
    got = sections()
    assert got[big.id]["rpc"] == "127.0.0.1:1" and "fit-target" not in got[big.id]
    app.config.update(lambda c: c["models"][big.id].update(contextSize=32768))
    assert sections()[big.id]["rpc"] == "127.0.0.1:2"
    # Switched off (Settings → Machines): everything that is lent, as in Oracle 3.0.
    app.config.update(lambda c: c["settings"].update(smartSplit=False))
    got = sections()
    assert got[big.id]["rpc"] == "127.0.0.1:1" and "fit-target" not in got[big.id]


# ---------------------------------------------------------------------------
# A machine that lent its memory goes away (Oracle 3.8.1)
# ---------------------------------------------------------------------------


class Lender(cluster_mod.HelperLink):
    """The link to a machine that lends its memory, without the machine."""

    def __init__(self, cluster: Any) -> None:
        super().__init__(cluster, cluster_mod.Helper(id="air", name="MacBook Air", address="192.0.2.1", port=8486, secret="x"))
        self.pokes = 0
        self.comes(0)

    def ready(self, tag: str) -> bool:
        return self.online

    def poke(self) -> None:
        self.pokes += 1

    def goes(self) -> None:
        self.online = False

    def comes(self, ahead: float = 1) -> None:
        self.online, self.last_seen = True, time.time() + ahead


@pytest.fixture
async def lent(make_app, monkeypatch) -> SimpleNamespace:
    """A model that is loaded here and uses the memory of a MacBook."""
    monkeypatch.setattr(app_mod, "LENDER_LOOK_SECONDS", 0.03)
    monkeypatch.setattr(app_mod, "LENDER_WAIT_SECONDS", (0.3, 0.6))
    ns = await make_app(router=True)
    app, lender = ns.app, Lender(ns.app.cluster)
    plan = app_mod.split_mod.Plan(rpc="127.0.0.1:1", uses=(app_mod.split_mod.Use("air", "MacBook Air", "all"),))
    monkeypatch.setattr(app, "_write_presets", lambda: False)  # (the plans stay as they are)
    app._plans = {CACHE: plan}
    app.cluster.links["air"] = lender
    monkeypatch.setattr(app.cluster, "endpoints", lambda *_a, **_k: [])
    await app.select_model(CACHE)
    await loaded(ns)
    yield SimpleNamespace(app=app, router=ns.router, lender=lender)
    app.cluster.links.pop("air", None)


async def loaded(ns: Any) -> None:
    await wait_for(lambda: ns.router.models[CACHE].status == "loaded", what="the model")
    await ns.app._refresh_router_models()
    assert ns.app._router_models[CACHE].status == "loaded"


def loads(ns: Any, monkeypatch) -> list[str]:
    """Every load that llama.cpp is asked for from now on."""
    out: list[str] = []
    client = ns.app.supervisor.client
    load = client.load

    async def counted(mid: str, *args: Any, **kw: Any) -> Any:
        out.append(mid)
        return await load(mid, *args, **kw)

    monkeypatch.setattr(client, "load", counted)
    return out


async def test_a_model_whose_lender_went_away_is_unloaded_and_says_so(lent, monkeypatch) -> None:
    asked = loads(lent, monkeypatch)
    lent.lender.goes()
    lent.app._lender_lost(lent.lender.helper)
    for _ in range(5):
        lent.app._lender_lost(lent.lender.helper)  # (one model has several tunnels: they all end)
    await wait_for(lambda: lent.router.models[CACHE].status == "unloaded", what="the unload")
    model = lent.app.status()["model"]
    assert model["state"] == "unloaded"
    assert "MacBook Air stopped lending its memory" in model["message"] and "loads again when" in model["message"]
    await asyncio.sleep(0.3)
    assert asked == [] and len(lent.app._losses[CACHE]) == 1


async def test_it_loads_again_by_itself_once_the_lender_is_back(lent, monkeypatch) -> None:
    asked = loads(lent, monkeypatch)
    lent.lender.goes()
    lent.app._lender_lost(lent.lender.helper)
    await wait_for(lambda: lent.router.models[CACHE].status == "unloaded", what="the unload")
    lent.lender.online = True  # (what was heard before the loss doesn't count as being back)
    await asyncio.sleep(0.2)
    assert asked == []
    lent.lender.comes()
    await loaded(lent)
    assert asked == [CACHE] and not lent.app.status()["model"].get("message")


async def test_it_stays_unloaded_when_the_person_unloads_it_or_takes_another(lent, monkeypatch) -> None:
    asked = loads(lent, monkeypatch)
    lent.lender.goes()
    lent.app._lender_lost(lent.lender.helper)
    await wait_for(lambda: lent.router.models[CACHE].status == "unloaded", what="the unload")
    await lent.app.unload_model()
    assert not lent.app.status()["model"].get("message")
    lent.lender.comes()
    await asyncio.sleep(0.3)
    assert asked == []


async def test_a_message_waits_a_moment_for_the_lender_and_then_loads_without_it(lent, monkeypatch) -> None:
    asked = loads(lent, monkeypatch)
    lent.lender.goes()
    lent.app._lender_lost(lent.lender.helper)
    began = time.monotonic()
    await asyncio.wait_for(lent.app._ensure_loaded(), 8)
    assert asked == [CACHE] and time.monotonic() - began >= 0.3 and lent.lender.pokes
    assert not lent.app._lost_loans


async def test_a_message_long_after_the_loss_does_not_wait_for_the_lender(lent, monkeypatch) -> None:
    monkeypatch.setattr(app_mod, "LENDER_LOOK_SECONDS", 5.0)
    lent.lender.goes()
    lent.app._lender_lost(lent.lender.helper)
    loan = lent.app._lost_loans[CACHE]
    lent.app._lost_loans[CACHE] = dataclasses.replace(loan, at=loan.at - 60)
    await asyncio.wait_for(lent.app._ensure_loaded(), 4)
    assert lent.router.models[CACHE].status == "loaded"


async def test_a_loan_that_keeps_breaking_is_not_taken_up_for_ever(lent, monkeypatch) -> None:
    asked = loads(lent, monkeypatch)
    for n in range(app_mod.LOSSES_MAX):
        lent.lender.goes()
        lent.app._lender_lost(lent.lender.helper)
        await wait_for(lambda: lent.router.models[CACHE].status == "unloaded", what="the unload")
        lent.lender.comes()
        if n < app_mod.LOSSES_MAX - 1:
            await loaded(lent)
    await asyncio.sleep(0.3)
    assert len(asked) == app_mod.LOSSES_MAX - 1
    assert "several times" in lent.app.status()["model"]["message"]


async def test_a_reply_whose_memory_went_away_can_carry_on(lent, monkeypatch) -> None:
    async def breaks(*_args: Any, **_kw: Any) -> Any:
        lent.app._lender_lost(lent.lender.helper)
        raise UserError("Compute error.")

    async def fails(*_args: Any, **_kw: Any) -> Any:
        raise UserError("Something else.")

    client = type(lent.app._router_client())
    monkeypatch.setattr(client, "chat_stream", fails)
    with pytest.raises(UserError, match="Something else") as plain:
        await lent.app._complete(CACHE, [{"role": "user", "content": "Hi"}], lambda c, r: None)
    assert not isinstance(plain.value, llamasrv.ModelLost)
    monkeypatch.setattr(client, "chat_stream", breaks)
    with pytest.raises(llamasrv.ModelLost, match="MacBook Air stopped lending"):
        await lent.app._complete(CACHE, [{"role": "user", "content": "Hi"}], lambda c, r: None)


async def test_a_loss_that_no_model_uses_changes_nothing(lent, monkeypatch) -> None:
    lent.app._lender_lost(SimpleNamespace(id="other", name="Old PC", enabled=True))
    lent.app._plans = {}
    lent.app._lender_lost(lent.lender.helper)
    await asyncio.sleep(0.1)
    assert lent.router.models[CACHE].status == "loaded" and not lent.app._lost_loans


# ---------------------------------------------------------------------------
# A model that ran out of memory answers nothing any more until it is loaded again (Oracle 3.8.1)
# ---------------------------------------------------------------------------


@pytest.fixture
async def working(make_app, monkeypatch) -> SimpleNamespace:
    """A model that is loaded and answers."""
    monkeypatch.setattr(chats_mod, "AWAY_POLL", (0.02, 0.05))
    ns = await make_app(router=True)
    await ns.app.select_model(CACHE)
    await loaded(ns)
    return ns


async def said(ns: Any, chat_id: str, text: str = "Hello there") -> dict:
    """The reply to this message, once it has ended."""
    await ns.app.send_message(chat_id, text)
    await reply_of(ns.app, chat_id)
    return (await ns.app.get_chat(chat_id))["messages"][-1]


async def test_a_reply_goes_on_after_the_model_ran_out_of_memory(working, monkeypatch) -> None:
    asked = loads(working, monkeypatch)
    model, stats = working.router.models[CACHE], working.router.stats
    model.out_of_memory = 1
    chat = await working.app.create_chat()
    reply = await said(working, chat["id"])
    assert reply["content"] and not reply.get("error"), reply
    assert reply["notices"] == [chats_mod.MODEL_LOADED_AGAIN]
    assert asked == [CACHE] and stats["compute_errors"] == 1 and model.status == "loaded" and not model.broken
    assert (await said(working, chat["id"], "And again"))["content"] and asked == [CACHE]


async def test_a_model_that_keeps_running_out_of_memory_is_not_loaded_for_ever(working, monkeypatch) -> None:
    asked = loads(working, monkeypatch)
    model, stats = working.router.models[CACHE], working.router.stats
    model.out_of_memory = 2
    chat = await working.app.create_chat()
    reply = await said(working, chat["id"])
    assert "ran out of memory" in reply["error"] and "loads again with your next message" in reply["error"]
    assert asked == [CACHE] and stats["compute_errors"] == 2
    # It isn't left behind in a state in which nothing works: the next message loads it.
    await wait_for(lambda: model.status == "unloaded", what="the unload")
    assert working.app.status()["model"]["state"] == "unloaded"
    reply = await said(working, chat["id"], "Try again")
    assert reply["content"] and not reply.get("error") and asked == [CACHE, CACHE]
    # Long afterwards it is a new event: Oracle helps itself again.
    monkeypatch.setattr(app_mod, "BROKEN_SECONDS", 0.0)
    model.out_of_memory = 1
    assert (await said(working, chat["id"], "Once more"))["notices"] == [chats_mod.MODEL_LOADED_AGAIN]


async def test_replies_that_break_together_count_once(working, monkeypatch) -> None:
    asked = loads(working, monkeypatch)
    model = working.router.models[CACHE]
    model.out_of_memory = 1
    question = [{"role": "user", "content": "Hi"}]
    ended = await asyncio.gather(*(working.app._complete(CACHE, question, lambda c, r: None) for _ in range(3)),
                                 return_exceptions=True)
    assert [type(e) for e in ended] == [llamasrv.ModelBroken] * 3
    await asyncio.wait_for(working.app._ensure_loaded(), 8)
    assert asked == [CACHE] and (await working.app._complete(CACHE, question, lambda c, r: None))["content"]


async def test_a_model_that_cannot_be_loaded_says_why(make_app, monkeypatch) -> None:
    ns = await make_app(router=True)
    app = ns.app
    ns.router.fail_load.add(CACHE)

    def writes(error: str) -> None:
        app.server_log.write(f"1.0 I srv  load: spawning server instance with name={CACHE} on port 5001\n"
                             f"[5001] 0.1 E llama_model_load: error loading model: {error}")

    async with watching(app):
        await app.select_model(CACHE)
        await wait_for(lambda: app.status()["model"].get("state") == "failed", what="the failure")
        assert "may need more memory" in app.status()["model"]["message"]  # (nothing is known: as before)
        writes("tensor 'x' data is not within the file bounds, model is corrupted or incomplete")
        assert "damaged or incomplete" in app.status()["model"]["message"]
        # The next try counts anew: what was found is forgotten when llama.cpp starts it again.
        writes("unknown model architecture: 'gemma9'")
        assert "damaged or incomplete" in app.status()["model"]["message"]
        with pytest.raises(UserError, match="couldn't be loaded. The llama.cpp on this machine .*gemma9"):
            await asyncio.wait_for(app._ensure_loaded(), 8)
        ns.router.fail_load.clear()
        await asyncio.wait_for(app._ensure_loaded(), 8)
        assert not app.status()["model"].get("message") and not app._load_reasons
