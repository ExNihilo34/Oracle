"""Tests for oracle/app.py: the App wired to tools/mockllama.py running in this process (through a
stand-in for the supervisor), or with no llama.cpp at all."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web

from oracle import engine as engine_mod
from oracle import llamasrv
from oracle import models as models_mod
from oracle.app import (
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
from tests.test_llamasrv import KEY, MOCK_PATH, free_port, mockllama

CACHE = mockllama.CACHE_MODEL_ID
DOWNLOAD = "org/x-GGUF:Q4_K_M"


class FakeSupervisor:
    """What App reads from llamasrv.Supervisor, for a mock router served in this process."""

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
        if ns.runner is not None:
            await ns.runner.cleanup()


def read_presets(app: App) -> dict[str, dict[str, str]]:
    return mockllama.parse_ini(app.paths.preset.read_text(encoding="utf-8"))


async def no_restart(app: App, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    calls: list[bool] = []

    async def restart(load_last: bool) -> None:
        calls.append(load_last)

    async def rescan(force_reload: bool) -> None:
        return None

    monkeypatch.setattr(app, "_restart_server", restart)
    monkeypatch.setattr(app, "_rescan", rescan)
    return calls


# ---------------------------------------------------------------------------
# Preset file: downloaded models, Auto context, paths llama.cpp can't read
# ---------------------------------------------------------------------------


async def test_downloaded_model_gets_a_section_only_for_load_options(make_app) -> None:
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

    async def restart(load_last: bool) -> None:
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
