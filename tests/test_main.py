from __future__ import annotations

import argparse
import asyncio
import concurrent.futures
import json
import logging
import threading
import time
import types
from datetime import datetime, timezone

import pytest

from oracle import main as m
from oracle import winsys
from oracle.config import ENV_HOME, Paths
from oracle.gateway import Gateway
from oracle.schema import UserError
from tests.fakes import FakeBackend


def test_parse_args_defaults_and_flags():
    a = m.parse_args([])
    assert not a.headless and not a.autostart and a.port == 0
    a = m.parse_args(["--autostart", "--headless", "--no-window", "--port", "9100", "--home", "x"])
    assert a.autostart and a.headless and a.no_window and a.port == 9100 and a.home == "x"
    with pytest.raises(SystemExit):
        m.parse_args(["--port", "70000"])


def test_instance_name_default_vs_custom_home(tmp_path, monkeypatch):
    assert m._instance_name(Paths.at(tmp_path)) == "OracleLocalAI"
    name_a = m._instance_name(Paths.at(tmp_path / "a"), custom_home=True)
    name_b = m._instance_name(Paths.at(tmp_path / "b"), custom_home=True)
    assert name_a.startswith("OracleLocalAI-") and name_a != name_b
    # --home pointing at the standard folder is the normal install: the installer must find it.
    assert m._instance_name(Paths.standard(), custom_home=True) == "OracleLocalAI"


def test_oracle_database_home_is_not_used_as_data_folder(tmp_path, monkeypatch):
    """Oracle Database / Instant Client set ORACLE_HOME to their own program folder."""
    from oracle import config

    db_home = tmp_path / "dbhome_1"
    (db_home / "bin").mkdir(parents=True)
    (db_home / "network" / "admin").mkdir(parents=True)
    monkeypatch.delenv(ENV_HOME, raising=False)
    monkeypatch.setenv(config.LEGACY_ENV_HOME, str(db_home))
    assert config.custom_home() == ""
    assert Paths.default().data_dir == Paths.standard().data_dir
    # A data folder made by an older Oracle through ORACLE_HOME still works...
    ours = tmp_path / "ours"
    (ours / "chats").mkdir(parents=True)
    (ours / "config.json").write_text(json.dumps({"settings": {}}), encoding="utf-8")
    (ours / "OracleLocalAI.lock").write_text("1", encoding="utf-8")
    monkeypatch.setenv(config.LEGACY_ENV_HOME, str(ours))
    assert config.custom_home() == str(ours)
    # ...but a foreign config.json is not Oracle's.
    (ours / "config.json").write_text("[1, 2]", encoding="utf-8")
    assert config.custom_home() == ""
    # The new variable always wins.
    monkeypatch.setenv(ENV_HOME, str(db_home))
    assert config.custom_home() == str(db_home)


def test_local_url_reads_config_without_store(tmp_path):
    p = Paths.at(tmp_path)
    assert m._local_url(p) == ("http://127.0.0.1:8484/", True)
    p.config.write_text(json.dumps({"port": 9001, "settings": {"openAs": "browser"}}), encoding="utf-8")
    assert m._local_url(p) == ("http://127.0.0.1:9001/", False)
    assert m._local_url(p, 9002)[0] == "http://127.0.0.1:9002/"


def test_first_launch_setup_waits_while_the_config_cant_be_read(tmp_path, monkeypatch):
    """Right after Windows starts, a virus scanner or OneDrive may hold config.json: "Start with
    Windows" must not be registered from the stand-in defaults (on) when the user turned it off."""
    from pathlib import Path

    from oracle.config import ConfigStore

    p = Paths.at(tmp_path)
    p.ensure()
    p.config.write_text(json.dumps({"settings": {"startAtLogin": False}}), encoding="utf-8")
    before = p.config.read_bytes()
    locked = [True]
    real = Path.read_text

    def read_text(self, *a, **kw):
        if self == p.config and locked[0]:
            raise PermissionError(13, "The process cannot access the file")
        return real(self, *a, **kw)

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(ConfigStore, "READ_RETRY_SECONDS", 0.0)
    registered: list[bool] = []
    monkeypatch.setattr(winsys, "is_frozen", lambda: True)
    monkeypatch.setattr(winsys, "app_command", lambda autostart=False: "Oracle.exe --autostart")
    monkeypatch.setattr(winsys, "set_start_at_login", lambda enabled, command: registered.append(enabled))
    monkeypatch.setattr(m.sys, "platform", "win32")
    m._first_launch_setup(p)
    assert registered == [] and p.config.read_bytes() == before  # left for the next start
    locked[0] = False
    m._first_launch_setup(p)
    assert registered == [False]
    assert json.loads(p.config.read_bytes())["installedVersion"] == m.__version__


class _Ring:
    def __init__(self):
        self.lines: list[str] = []

    def write(self, line: str) -> None:
        self.lines.append(line)


def test_ring_handler_buffers_until_attached():
    h = m._RingHandler()
    h.setFormatter(logging.Formatter("%(message)s"))
    logger = logging.getLogger("oracle.test.ring")
    logger.addHandler(h)
    logger.setLevel(logging.INFO)
    try:
        logger.info("early")
        ring = _Ring()
        h.attach(ring)
        logger.info("late")
    finally:
        logger.removeHandler(h)
    assert ring.lines == ["early", "late"]


def test_setup_logging_writes_file(tmp_path):
    p = Paths.at(tmp_path)
    p.ensure()
    root = logging.getLogger()
    old = list(root.handlers), root.level
    try:
        m.setup_logging(p, verbose=False)
        logging.getLogger("oracle.test").info("hello file")
        for h in root.handlers:
            h.flush()
        assert "hello file" in (p.logs_dir / "oracle.log").read_text(encoding="utf-8")
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
            h.close()
        for h in old[0]:
            root.addHandler(h)
        root.setLevel(old[1])


# ---------------------------------------------------------------------------
# Tray "Connect iPhone…"
# ---------------------------------------------------------------------------

def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def test_pair_code_message_uses_the_real_expiry():
    now = 1_800_000_000.0
    text = m.pair_code_message({"code": "ABCD-EFGH", "expiresAt": _iso(now + 600)}, now)
    assert text == ("Enter this code in the Oracle app on your iPhone, or on the sign-in page:\n\n"
                    "ABCD-EFGH\n\nThe code works for 10 minutes.")
    assert m.pair_code_message({"code": "X", "expiresAt": _iso(now + 290)}, now).endswith("works for 5 minutes.")
    assert m.pair_code_message({"code": "X", "expiresAt": _iso(now + 20)}, now).endswith("works for 1 minute.")
    assert m.pair_code_message({"code": "X", "expiresAt": _iso(now - 20)}, now).endswith("works for 1 minute.")
    for odd in ("", "soon", None, 5, "2026-12-04T05:49:24"):  # no time zone: can't tell
        assert m.pair_code_message({"code": "X", "expiresAt": odd}, now).endswith("works for a few minutes.")


def test_pair_code_message_with_server_address():
    now = 1_800_000_000.0
    text = m.pair_code_message({"code": "ABCD-EFGH", "expiresAt": _iso(now + 600)}, now,
                               server_url="https://pc.tail1234.ts.net")
    assert "ABCD-EFGH\n\nServer address for the iPhone app:\nhttps://pc.tail1234.ts.net\n\n" in text


class _LoopThread:
    """An event loop running in its own thread, like Oracle's."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name="test-loop", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)
        self.loop.close()


class _FakeApp:
    """What Runner.pair uses of oracle.app.App, with a real Gateway."""

    def __init__(self, loop, gateway, settings, remote=None):
        self.loop = loop
        self.gateway = gateway
        self._settings = settings
        self.remote = remote or {"mode": "off", "state": "off", "url": ""}
        self.config = types.SimpleNamespace(get=lambda: {"settings": dict(self._settings), "port": 8484})
        self.status_threads: list[str] = []

    def status(self):
        self.status_threads.append(threading.current_thread().name)
        return {"remote": dict(self.remote)}


@pytest.fixture
def pair_env(tmp_path, monkeypatch):
    lt = _LoopThread()
    backend = FakeBackend(settings={"requireLoginOnPC": True})
    gw = Gateway(backend, port=8484, classic_port=8485, devices_path=tmp_path / "devices.json",
                 web_dir=tmp_path, version="1.0.0")
    made_on: list[str] = []
    real_new = gw.new_pair_code

    def new_pair_code(urls):
        made_on.append(threading.current_thread().name)
        return real_new(urls)

    monkeypatch.setattr(gw, "new_pair_code", new_pair_code)
    app = _FakeApp(lt.loop, gw, {"requireLoginOnPC": True, "openAs": "app"})
    runner = m.Runner(argparse.Namespace(), Paths.at(tmp_path), m._RingHandler())
    runner.app = app
    shown: list[tuple] = []
    monkeypatch.setattr(winsys, "show_info", lambda title, text: shown.append(("info", title, text)))
    monkeypatch.setattr(winsys, "show_error", lambda title, text: shown.append(("error", title, text)))
    monkeypatch.setattr(winsys, "open_ui", lambda url, as_app=True: shown.append(("open", url, as_app)))
    env = types.SimpleNamespace(runner=runner, app=app, gateway=gw, shown=shown, made_on=made_on, loop=lt)
    yield env
    lt.close()


def test_pair_opens_the_settings_page_normally(pair_env):
    pair_env.app._settings["requireLoginOnPC"] = False
    pair_env.runner.pair()
    assert pair_env.shown == [("open", "http://127.0.0.1:8484/#/settings/iphone", True)]
    assert pair_env.made_on == []


def test_pair_with_login_required_shows_a_code_made_on_the_loop(pair_env, caplog):
    caplog.set_level(logging.DEBUG)
    started = time.time()
    pair_env.runner.pair()
    (kind, title, text), = pair_env.shown
    assert kind == "info" and title == "Connect a device"
    assert pair_env.made_on == ["test-loop"] and pair_env.app.status_threads == ["test-loop"]
    code = text.split("\n")[2]
    assert text.startswith("Enter this code in the Oracle app on your iPhone, or on the sign-in page:\n\n")
    assert text.endswith("\n\nThe code works for 10 minutes.") and "Server address" not in text
    assert time.time() - started < 5
    # It is a real, live code of this gateway...
    assert pair_env.gateway.auth.codes.redeem(code)
    # ...and it never goes to the log, which paired devices can read.
    assert code not in caplog.text and "made a pairing code from the tray" in caplog.text


def test_pair_code_names_the_remote_address_when_remote_access_is_on(pair_env):
    pair_env.app.remote = {"mode": "tailscale", "state": "on", "url": "https://pc.tail1234.ts.net"}
    pair_env.runner.pair()
    (_, _, text), = pair_env.shown
    assert "Server address for the iPhone app:\nhttps://pc.tail1234.ts.net\n" in text
    pair_env.shown.clear()
    # Not when it's off, or the address isn't one an iPhone could use.
    for remote in ({"mode": "tailscale", "state": "starting", "url": "https://pc.tail1234.ts.net"},
                   {"mode": "lan", "state": "on", "url": "ftp://nope"}):
        pair_env.app.remote = remote
        pair_env.runner.pair()
        (_, _, text), = pair_env.shown
        assert "Server address" not in text and "127.0.0.1" not in text
        pair_env.shown.clear()


def test_pair_shows_plain_errors(pair_env, monkeypatch):
    def refuse(urls):
        raise UserError("Oracle couldn't open its list of paired devices. Restart Oracle and try again.", 503)

    monkeypatch.setattr(pair_env.gateway, "new_pair_code", refuse)
    pair_env.runner.pair()
    assert pair_env.shown == [("error", "Oracle",
                               "Oracle couldn't open its list of paired devices. Restart Oracle and try again.")]
    pair_env.shown.clear()

    monkeypatch.setattr(pair_env.gateway, "new_pair_code", lambda urls: 1 / 0)
    pair_env.runner.pair()
    assert pair_env.shown == [("error", "Oracle", m.MSG_PAIR_FAILED)]


def _run_coroutine_threadsafe_before_3_12(coro, loop):
    """Like Python 3.10/3.11: cancelling the returned future doesn't stop a coroutine that
    hasn't started yet."""
    cf: concurrent.futures.Future = concurrent.futures.Future()

    async def run():
        try:
            result = await coro
        except BaseException as exc:  # noqa: BLE001
            if not cf.done():
                cf.set_exception(exc)
        else:
            if not cf.done():
                cf.set_result(result)

    loop.call_soon_threadsafe(lambda: loop.create_task(run()))
    return cf


@pytest.mark.parametrize("old_python", [False, True])
def test_pair_gives_up_when_the_loop_does_not_answer(pair_env, monkeypatch, old_python):
    monkeypatch.setattr(m, "PAIR_CODE_TIMEOUT", 0.2)
    if old_python:
        monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", _run_coroutine_threadsafe_before_3_12)
    gate = threading.Event()
    pair_env.loop.loop.call_soon_threadsafe(gate.wait, 5)  # the loop is stuck for a moment
    started = time.monotonic()
    pair_env.runner.pair()
    gate.set()
    assert time.monotonic() - started < 3
    assert pair_env.shown == [("error", "Oracle", m.MSG_PAIR_FAILED)]
    time.sleep(0.1)
    assert pair_env.made_on == []  # cancelled: no stray code once the loop is free


def test_pair_without_a_running_loop(pair_env, recwarn):
    pair_env.app.loop = None
    pair_env.runner.pair()
    assert pair_env.shown == [("error", "Oracle", m.MSG_PAIR_FAILED)]
    pair_env.shown.clear()
    closed = asyncio.new_event_loop()
    closed.close()
    pair_env.app.loop = closed  # Oracle is quitting
    pair_env.runner.pair()
    assert pair_env.shown == [("error", "Oracle", m.MSG_PAIR_FAILED)]
    assert not [w for w in recwarn if "never awaited" in str(w.message)]
    pair_env.shown.clear()
    pair_env.runner.app = None  # not started yet: nothing to do
    pair_env.runner.pair()
    assert pair_env.shown == []


def test_one_pairing_box_at_a_time(pair_env, monkeypatch):
    release = threading.Event()
    opened: list[str] = []

    def box(title, text):
        opened.append(text)
        release.wait(5)  # MessageBox waits until it is closed

    monkeypatch.setattr(winsys, "show_info", box)
    first = threading.Thread(target=pair_env.runner.pair)
    first.start()
    end = time.monotonic() + 5
    while not opened and time.monotonic() < end:
        time.sleep(0.01)
    pair_env.runner.pair()  # a second click while the box is open: no second code
    assert len(opened) == 1 and len(pair_env.made_on) == 1
    release.set()
    first.join(5)
    pair_env.runner.pair()  # after it was closed: a fresh code
    assert len(opened) == 2 and len(pair_env.made_on) == 2


def test_make_tray_wires_pairing_and_the_light_icon(monkeypatch):
    from oracle import tray as tray_mod

    made: dict = {}

    class FakeTray:
        def __init__(self, icon_path, callbacks, **kwargs):
            made.update(icon=icon_path, callbacks=callbacks, **kwargs)

    monkeypatch.setattr(tray_mod, "Tray", FakeTray)
    runner = types.SimpleNamespace(paired=threading.Event())
    runner.pair = runner.paired.set
    t = m._make_tray([runner])
    assert isinstance(t, FakeTray)
    assert made["icon"].name == "tray.png" and made["icon"].is_file()
    assert made["light_icon_path"].name == "tray-light.png" and made["light_icon_path"].is_file()
    assert made["light_taskbar"] is winsys.taskbar_is_light
    made["callbacks"].on_pair()  # on pystray's thread: hands off at once
    assert runner.paired.wait(5)
