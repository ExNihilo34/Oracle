"""Oracle's entry point (``python -m oracle`` or ``Oracle.exe``).

Threads: the tray icon (pystray) owns the main thread, as GUI toolkits expect;
the asyncio event loop with the gateway, llama-server supervisor and chats
runs in a background thread. ``--headless`` skips the tray and runs the loop
in the main thread (servers, tests, CI).
"""

from __future__ import annotations

import argparse
import asyncio
import concurrent.futures
import contextlib
import errno
import hashlib
import logging
import logging.handlers
import os
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from oracle import APP_NAME, __version__
from oracle.config import ENV_HOME, ConfigStore, Paths, read_json
from oracle.config import custom_home as env_custom_home

log = logging.getLogger("oracle")

# Settings pages the tray can open directly (hash routes of the web app).
ROUTE_PAIR = "#/settings/iphone"
ROUTE_SETTINGS = "#/settings/general"

# "Connect iPhone…" with "Require pairing on this PC" on: the code is shown in a message box.
PAIR_TITLE = "Connect a device"
PAIR_CODE_TIMEOUT = 15.0  # seconds to wait for the event loop to make the code
MSG_PAIR_FAILED = ("Oracle couldn't make a pairing code just now. Try again in a moment. "
                   "If it keeps happening, restart Oracle.")

# Why Oracle couldn't start (message boxes; the owner may never have heard of a "port").
MSG_OTHER_ORACLE = ("Oracle is already running on this PC, most likely in another Windows account "
                    "that is still signed in. Only one account can run Oracle at a time.\n\n"
                    "In that account, right-click the Oracle icon next to the clock and choose "
                    "Quit Oracle (or sign that account out). Then start Oracle again.")
MSG_PORT_BUSY = ("Oracle couldn't start because another program on this PC is already using "
                 "the connection Oracle needs (port {port}).\n\n"
                 "Close that program and start Oracle again. If you don't know which program "
                 "it is, restart the PC.\n\nDetails are in the log:\n{log}")
MSG_PORT_REFUSED = ("Oracle couldn't start because Windows didn't let it use the connection it "
                    "needs (port {port}).\n\n"
                    "Restart the PC, then start Oracle again. If it still doesn't start, details "
                    "are in the log:\n{log}")
MSG_START_FAILED = ("Oracle couldn't start.\n\n{reason}\n\n"
                    "Restart the PC and try again. If it still doesn't start, details are in "
                    "the log:\n{log}")
MSG_CRASHED = "Oracle stopped because of an unexpected error. Details are in the log:\n{log}"
# After an update the app window from before reloads itself once Oracle answers again (it retries
# every second while an update installs): wait this long for it before opening another one.
WINDOW_RETURN_SECONDS = 20.0
PROBE_TIMEOUT = 2.0  # seconds to wait for whatever holds Oracle's port to say what it is

# The PC is kept awake while a reply is being written or another machine uses it and, unless
# the "keepAwake" setting is off or the PC runs on battery, while remote access is on or it lends
# itself to the user's other machines (see winsys.KeepAwake).
KEEP_AWAKE_CHECK_SECONDS = 5.0
TASKBAR_CHECK_SECONDS = 3.0  # how soon a window opened by something else gets Oracle's icon
KEEP_AWAKE_REASON = "Oracle is answering, or can be reached from your other devices"


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="oracle", description=f"{APP_NAME}: your private AI, powered by llama.cpp.")
    p.add_argument("--autostart", action="store_true",
                   help="started by Windows at sign-in (opens the chat window only if that setting is on)")
    p.add_argument("--headless", action="store_true", help="no tray icon and no window (Ctrl+C to quit)")
    p.add_argument("--no-window", action="store_true", help="do not open the chat window at start")
    p.add_argument("--port", type=int, default=0, help="web app / API port (default 8484)")
    p.add_argument("--home", default="", help=f"data folder (default: per-user app data; env {ENV_HOME})")
    p.add_argument("--server-path", default="", help="use this llama-server program instead of the managed one")
    p.add_argument("--verbose", action="store_true", help="debug logging")
    p.add_argument("--quit", action="store_true",
                   help="ask the running Oracle to quit, wait until it has, and exit (Windows; used by Setup)")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = p.parse_args(argv)
    if args.port and not (1 <= args.port <= 65535):
        p.error("--port must be between 1 and 65535")
    return args


# ---------------------------------------------------------------------------
# logging
# ---------------------------------------------------------------------------


class _RingHandler(logging.Handler):
    """Mirrors log records into the app's in-memory log (Settings → Logs)."""

    def __init__(self) -> None:
        super().__init__()
        self.ring: Any = None
        self._early: list[str] = []

    def attach(self, ring: Any) -> None:
        self.ring = ring
        for line in self._early:
            ring.write(line)
        self._early.clear()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
            if self.ring is not None:
                self.ring.write(line)
            elif len(self._early) < 500:
                self._early.append(line)
        except Exception:  # noqa: BLE001
            self.handleError(record)


def setup_logging(paths: Paths, verbose: bool) -> _RingHandler:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    for h in list(root.handlers):
        root.removeHandler(h)
    try:
        fh = logging.handlers.RotatingFileHandler(paths.logs_dir / "oracle.log", maxBytes=2_000_000,
                                                  backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass
    if sys.stderr is not None:  # None in the windowed (pythonw / frozen GUI) build
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        root.addHandler(sh)
    ring = _RingHandler()
    ring.setFormatter(fmt)
    root.addHandler(ring)
    # aiohttp's access log is noisy (every SSE ping); keep warnings only.
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    return ring


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _same_dir(a: Path, b: Path) -> bool:
    try:
        return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _instance_name(paths: Paths, custom_home: bool = False) -> str:
    """One Oracle per data folder: the normal install uses the fixed name the
    installer also checks; a custom data folder (--home or ORACLE_LOCALAI_HOME)
    that isn't the standard one gets its own."""
    if custom_home and not _same_dir(paths.data_dir, Paths.standard().data_dir):
        digest = hashlib.sha1(str(paths.data_dir.resolve()).lower().encode("utf-8")).hexdigest()[:10]
        return f"OracleLocalAI-{digest}"
    return "OracleLocalAI"


def _local_url(paths: Paths, port: int = 0) -> tuple[str, bool]:
    """(URL of a running Oracle, open-as-app) from config.json, without locking it."""
    cfg = read_json(paths.config, {}) or {}
    p = port or cfg.get("port") or 8484
    as_app = ((cfg.get("settings") or {}).get("openAs") or "app") == "app"
    return f"http://127.0.0.1:{int(p)}/", as_app


def _expiry_minutes(expires_at: Any, now: float) -> Optional[int]:
    """Whole minutes (at least 1) until an ISO 8601 time such as ``2026-12-04T05:49:24Z``,
    or None if it can't be read."""
    if not isinstance(expires_at, str) or not expires_at.strip():
        return None
    try:
        when = datetime.fromisoformat(expires_at.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        return None
    return max(1, round((when.timestamp() - now) / 60))


def pair_code_message(code: Mapping[str, Any], now: Optional[float] = None, server_url: str = "") -> str:
    """The text of the "Connect a device" box for a PairCode. ``server_url``: the address
    to type into the iPhone app, when remote access is on."""
    now = time.time() if now is None else now
    lines = ["Enter this code in the Oracle app on your iPhone, or on the sign-in page:", "",
             str(code.get("code", "")), ""]
    if server_url:
        lines += ["Server address for the iPhone app:", server_url, ""]
    minutes = _expiry_minutes(code.get("expiresAt"), now)
    if minutes is None:
        lines.append("The code works for a few minutes.")
    else:
        lines.append(f"The code works for {minutes} minute{'' if minutes == 1 else 's'}.")
    return "\n".join(lines)


def _first_launch_setup(paths: Paths) -> None:
    """After install or update: register "start with Windows" if the setting is on."""
    from oracle import winsys

    store = ConfigStore(paths.config)
    if store.unreadable:
        return  # the user's settings aren't known yet (only the stand-in defaults): next start
    cfg = store.get()
    if cfg.get("installedVersion") == __version__:
        return
    if winsys.is_frozen() and sys.platform in ("win32", "darwin"):
        try:
            enabled = bool(cfg["settings"].get("startAtLogin", True))
            winsys.set_start_at_login(enabled, winsys.app_command(autostart=True))
        except Exception:  # noqa: BLE001
            log.exception("could not register start with Windows")
    store.update(lambda c: c.__setitem__("installedVersion", __version__))


def _port_in_use(exc: OSError) -> bool:
    return exc.errno in (errno.EADDRINUSE, 10048) or getattr(exc, "winerror", None) == 10048


def _port_refused(exc: OSError) -> bool:
    """Windows wouldn't let Oracle listen (e.g. the port lies in a range it has reserved).
    A file that can't be opened carries its name; a refused port doesn't."""
    refused = exc.errno in (errno.EACCES, 10013) or getattr(exc, "winerror", None) == 10013
    return refused and not exc.filename


async def _oracle_answers(port: int) -> bool:
    """Whether the program that holds 127.0.0.1:<port> is an Oracle (its /api/ping needs no sign-in)."""
    try:
        import aiohttp

        timeout = aiohttp.ClientTimeout(total=PROBE_TIMEOUT)
        async with (aiohttp.ClientSession(timeout=timeout, trust_env=False) as session,
                    session.get(f"http://127.0.0.1:{int(port)}/api/ping") as resp):
            data = await resp.json(content_type=None)
        return isinstance(data, dict) and data.get("app") == "oracle"
    except Exception:  # noqa: BLE001 - nothing answers, or it isn't an Oracle
        return False


async def start_failure_message(exc: OSError, port: int, log_path: Path) -> str:
    """Plain words for an OSError that stopped Oracle from starting."""
    if _port_in_use(exc):
        if await _oracle_answers(port):
            return MSG_OTHER_ORACLE
        return MSG_PORT_BUSY.format(port=port, log=log_path)
    if _port_refused(exc):
        return MSG_PORT_REFUSED.format(port=port, log=log_path)
    reason = exc.strerror or str(exc) or type(exc).__name__
    if exc.filename:
        reason = f"{reason}: {exc.filename}"
    return MSG_START_FAILED.format(reason=reason, log=log_path)


def wants_awake(app: Any, on_battery: bool = False) -> bool:
    """Whether the PC should be kept from going to sleep by itself right now."""
    busy = getattr(getattr(app, "chat_manager", None), "busy", None)
    if callable(busy) and busy():
        return True  # a reply is being written: let it finish
    if _machine_at_work(app):
        return True  # one of the user's other machines is using this one: let it finish
    settings = app.config.get()["settings"]
    if on_battery or not settings.get("keepAwake", True):
        return False
    if settings.get("lendMachine") is True:
        return True  # the user's other machines may need it at any time (Settings → Machines)
    if settings.get("remoteMode", "off") == "off":
        return False
    return (app.status().get("remote") or {}).get("state") == "on"  # other devices can reach Oracle


def _machine_at_work(app: Any) -> bool:
    """A paired machine is chatting with a model here, or running part of a model here (2.9)."""
    if getattr(getattr(app, "_gate", None), "in_flight", 0):
        return True
    used_by = getattr(getattr(app, "cluster", None), "used_by", None)
    try:
        return bool(callable(used_by) and used_by())
    except Exception:  # noqa: BLE001 - never worth stopping Oracle for
        return False


def wants_display(app: Any) -> bool:
    """Whether the screen must stay on: while screen control runs (the model looks at it)."""
    screen = getattr(app, "screen", None)
    locked = getattr(screen, "locked", None)
    try:
        return bool(callable(locked) and locked())
    except Exception:  # noqa: BLE001
        return False


ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002


def _mac_display() -> Any:
    from oracle import macsys
    return macsys.Caffeinate("-d", "-i")


_MAC_DISPLAY: Any = _mac_display()


def keep_display_on(on: bool) -> bool:
    """Ask Windows to keep the display on (and the PC awake), or let it go again. The request
    belongs to the calling thread: call it from the one thread that keeps it (the event loop's).
    Does nothing on other systems."""
    if sys.platform == "darwin":
        if on:
            return _MAC_DISPLAY.start()
        _MAC_DISPLAY.stop()
        return True
    if sys.platform != "win32":
        return False
    import ctypes

    flags = ES_CONTINUOUS | (ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED if on else 0)
    try:
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        log.debug("could not change the display request", exc_info=True)
        return False


# ---------------------------------------------------------------------------
# the end of the process
# ---------------------------------------------------------------------------

# A worker thread can hang without end: on a Mac, looking into a folder waits for as long as macOS's own
# question about that folder stays on the screen, and a network drive that went away is no better.
# Such a thread can't be stopped from outside, and Python waits for all of them before it ends (asyncio
# for five minutes, the interpreter without a limit). Quit, "--quit" and the installer of an update
# would wait too, although everything is saved and llama.cpp has stopped by then.
WORKERS_SECONDS = 5.0  # what the workers get once App.stop() is through
LEAVE_SECONDS = 5.0  # ... and the process, once main() has returned
# App.stop() itself: every part of it has its own limit, and this is the one for a part that has none. An
# update of the Mac app waits two minutes for Oracle to go (selfupdate.MAC_HELPER).
QUIT_SECONDS = 100.0


async def run_to_end(runner: Runner) -> None:
    """``runner.main()`` with worker threads (``asyncio.to_thread``) that can't hold up the end."""
    loop = asyncio.get_running_loop()
    workers = concurrent.futures.ThreadPoolExecutor(thread_name_prefix="oracle-worker")
    loop.set_default_executor(workers)
    try:
        await runner.main()
    finally:
        loop.set_default_executor(concurrent.futures.ThreadPoolExecutor(1))  # (asyncio.run waits for this one)
        ended = asyncio.Event()

        def end() -> None:
            workers.shutdown()
            with contextlib.suppress(RuntimeError):  # (the loop has closed long since)
                loop.call_soon_threadsafe(ended.set)

        threading.Thread(target=end, name="oracle-workers-end", daemon=True).start()
        try:
            await asyncio.wait_for(ended.wait(), WORKERS_SECONDS)
        except asyncio.TimeoutError:
            log.warning("Oracle closes although a worker is still busy (a folder that doesn't answer?)")


def leave(code: int) -> int:
    """For the last line of the program, ``raise SystemExit(leave(main()))``: the process is gone
    LEAVE_SECONDS from now at the latest, whatever its threads are doing. Mostly it is at once."""
    def end() -> None:
        time.sleep(LEAVE_SECONDS)
        # (Python waits for a pool's threads even when they are daemons.)
        busy = [t.name for t in threading.enumerate() if t not in (threading.main_thread(), threading.current_thread())]
        log.warning("Oracle ended without waiting for: %s", ", ".join(busy) or "its last thread")
        logging.shutdown()
        os._exit(code)

    threading.Thread(target=end, name="oracle-leave", daemon=True).start()
    return code


def end_now(app: Any, why: str) -> None:
    """The way out when closing properly doesn't work: llama.cpp is ended, then the process."""
    log.warning("Oracle ends at once: %s", why)
    run = getattr(getattr(app, "supervisor", None), "_run", None)
    if run is not None:
        with contextlib.suppress(Exception):
            run.kill()
    logging.shutdown()
    os._exit(1)


# ---------------------------------------------------------------------------
# the app thread
# ---------------------------------------------------------------------------


class Runner:
    """Runs the App on an asyncio loop (in a background thread when there is a tray)."""

    def __init__(self, args: argparse.Namespace, paths: Paths, ring: _RingHandler, tray: Any = None):
        self.args = args
        self.paths = paths
        self.ring = ring
        self.tray = tray
        self.app: Any = None
        self.ready = threading.Event()
        self.error: Optional[BaseException] = None
        self.thread: Optional[threading.Thread] = None
        self.keep_awake: Any = None  # winsys.KeepAwake, while the app runs
        self._quit_asked = threading.Event()  # quit() was called (perhaps before the app existed)
        self._stopped = threading.Event()  # App.stop() is through (or the app never started)
        self._signalled = False  # a signal to end the program came
        self._pair_box = threading.Lock()  # held while a "Connect a device" box is open

    # -- thread entry -----------------------------------------------------

    def start_thread(self) -> None:
        self.thread = threading.Thread(target=self._thread_main, name="oracle-loop", daemon=True)
        self.thread.start()

    def _thread_main(self) -> None:
        try:
            asyncio.run(run_to_end(self))
        except BaseException as exc:  # noqa: BLE001
            self.error = exc
            log.exception("Oracle stopped because of an error")
        finally:
            self.ready.set()
            if self.tray is not None:
                try:
                    self.tray.stop()
                except Exception:  # noqa: BLE001
                    pass

    async def main(self) -> None:
        threading.Thread(target=self._deadline, name="oracle-deadline", daemon=True).start()
        try:
            await self._run_app()
        finally:
            self._stopped.set()
            self._quit_asked.set()  # (lets the thread above go)

    def _deadline(self) -> None:
        self._quit_asked.wait()
        if not self._stopped.wait(QUIT_SECONDS):
            end_now(self.app, f"it was still closing after {QUIT_SECONDS:.0f} seconds")

    async def _run_app(self) -> None:
        from oracle.app import App

        self.app = App(self.paths, headless=self.args.headless, port=self.args.port or None,
                       server_path_override=self.args.server_path or None, tray=self.tray)
        self.ring.attach(self.app.app_log)
        try:
            await self.app.start()
        except OSError as exc:
            port = self.app.config.get()["port"]
            raise StartupError(await start_failure_message(
                exc, port, self.paths.logs_dir / "oracle.log")) from exc
        self.ready.set()
        if self._quit_asked.is_set():  # Quit came while Oracle was still starting
            self.app.quit_event.set()
        elif self._should_open_window() and not await self._window_came_back():
            await asyncio.to_thread(self.open_ui, "")
        awake = asyncio.ensure_future(self._keep_awake_loop())
        icon = asyncio.ensure_future(self._taskbar_loop())
        try:
            await self.app.quit_event.wait()
        finally:
            log.info("Oracle is shutting down")
            self._quit_asked.set()  # (the app can end by itself, for an update)
            awake.cancel()
            icon.cancel()
            await asyncio.wait({awake, icon})
            await self.app.stop()

    async def _taskbar_loop(self) -> None:
        """Keep Oracle's own icon on its windows in the Windows taskbar (oracle/taskbar.py): also on
        one that Edge or a second start of Oracle opened."""
        from oracle import taskbar

        if taskbar.installed() is None:
            return
        try:
            await asyncio.to_thread(taskbar.mark_shortcuts)
            while True:
                await asyncio.to_thread(taskbar.claim)
                await asyncio.sleep(TASKBAR_CHECK_SECONDS)
        except Exception:  # noqa: BLE001 - only an icon
            log.warning("could not set the taskbar icon", exc_info=True)

    async def _keep_awake_loop(self) -> None:
        """Keep the PC awake while it is needed (wants_awake), checked every few seconds."""
        from oracle import winsys

        self.keep_awake = winsys.KeepAwake(KEEP_AWAKE_REASON)
        display = False
        try:
            while True:
                try:
                    self.keep_awake.set(wants_awake(self.app, winsys.on_battery()))
                    if wants_display(self.app) != display:
                        display = not display
                        keep_display_on(display)
                except Exception:  # noqa: BLE001 - never worth stopping Oracle for
                    log.debug("keep-awake check failed", exc_info=True)
                await asyncio.sleep(KEEP_AWAKE_CHECK_SECONDS if not display else 1.0)
        finally:
            if display:
                keep_display_on(False)
            self.keep_awake.close()

    async def _window_came_back(self, timeout: float = WINDOW_RETURN_SECONDS) -> bool:
        """Just updated: True once the app window from before the update is connected again (it
        reloads itself as the new version), so that no second window opens. False at once on any
        other start, and after ``timeout`` when no window comes back (it had been closed)."""
        app = self.app
        updater = getattr(app, "updater", None)
        gateway = getattr(app, "gateway", None)
        if app is None or gateway is None or not getattr(updater, "just_updated", False):
            return False
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while True:
            if gateway.app_windows() > 0:
                log.info("the app window from before the update is back; not opening another")
                return True
            if loop.time() >= end or app.quit_event.is_set():
                return False
            await asyncio.sleep(0.25)

    def _should_open_window(self) -> bool:
        if self.args.headless or self.args.no_window:
            return False
        if self.args.autostart:
            return bool(self.app.config.get()["settings"].get("openChatOnStartup", True))
        return True

    # -- actions (safe to call from any thread) ---------------------------

    def open_ui(self, route: str = "") -> None:
        from oracle import winsys

        if self.app is None or self.app.gateway is None:
            return
        cfg = self.app.config.get()
        url = self.app.gateway.local_url() + route
        try:
            winsys.open_ui(url, as_app=cfg["settings"].get("openAs", "app") == "app")
        except Exception:  # noqa: BLE001
            log.exception("could not open the chat window")
            return
        from oracle import taskbar

        if taskbar.installed() is not None:
            threading.Thread(target=taskbar.claim_new, name="oracle-taskbar", daemon=True).start()

    def pair(self) -> None:
        """The tray's "Connect iPhone…". Normally opens Settings → Connect iPhone, which
        makes the code. With "Require pairing on this PC" on, this PC's browser may not be
        signed in and can't make one, so a code is made here and shown in a message box
        (stderr elsewhere than Windows). Blocks until the box is closed: call from a
        thread of its own, never the tray's or the event loop's."""
        from oracle import winsys
        from oracle.schema import UserError

        app = self.app
        if app is None or app.gateway is None:
            return
        if not app.config.get()["settings"].get("requireLoginOnPC", False):
            self.open_ui(ROUTE_PAIR)
            return
        if not self._pair_box.acquire(blocking=False):
            log.info("a pairing code is already showing")  # its box stays on top
            return
        try:
            try:
                code, server_url = self._new_pair_code()
            except Exception as exc:  # noqa: BLE001 - also the timeout, or a loop that has closed
                log.warning("could not make a pairing code from the tray: %r", exc)
                winsys.show_error(APP_NAME, exc.message if isinstance(exc, UserError) else MSG_PAIR_FAILED)
                return
            log.info("made a pairing code from the tray icon")  # never the code: paired devices can read the log
            winsys.show_info(PAIR_TITLE, pair_code_message(code, server_url=server_url))
        finally:
            self._pair_box.release()

    def _new_pair_code(self) -> tuple[Mapping[str, Any], str]:
        """(PairCode, server address for the iPhone app or "") made on the app's event loop,
        where the gateway's state lives. Raises on failure or after PAIR_CODE_TIMEOUT."""
        app = self.app
        loop = getattr(app, "loop", None)
        if app is None or loop is None or app.gateway is None:
            raise RuntimeError("Oracle isn't running")

        abandoned = threading.Event()

        async def make() -> tuple[Mapping[str, Any], str]:
            if abandoned.is_set():  # gave up waiting (before 3.12, a cancelled call still runs)
                raise asyncio.CancelledError
            # The last known remote-access address (no Tailscale call: the box opens at once).
            remote = app.status().get("remote") or {}
            url = remote.get("url") if remote.get("state") == "on" else ""
            url = url if isinstance(url, str) else ""
            code = app.gateway.new_pair_code([url] if url else [])
            server = code.get("serverUrl") or ""
            # serverUrl falls back to 127.0.0.1, which an iPhone can't reach: leave that out.
            local = app.gateway.local_url().rstrip("/")
            return code, server if url and server and server != local else ""

        coro = make()
        try:
            fut = asyncio.run_coroutine_threadsafe(coro, loop)
        except RuntimeError:  # the loop has closed (Oracle is quitting)
            coro.close()
            raise
        try:
            return fut.result(PAIR_CODE_TIMEOUT)
        except BaseException:
            abandoned.set()
            fut.cancel()
            raise

    def open_classic(self) -> None:
        from oracle import winsys

        if self.app is None:
            return
        port = self.app.config.get()["classicPort"]
        try:
            winsys.open_ui(f"http://127.0.0.1:{port}/", as_app=False)
        except Exception:  # noqa: BLE001
            log.exception("could not open classic Llama Chat")

    def quit(self) -> None:
        """Stop Oracle. Safe from any thread, at any time: before the app exists (main()
        then stops it as soon as it has started) and after it has stopped."""
        self._quit_asked.set()
        app = self.app
        if app is not None:
            try:
                app.quit()
            except RuntimeError:
                # "Event loop is closed": the app has already stopped (or failed to start).
                log.debug("quit: the app has already stopped")
        elif self.tray is not None:
            self.tray.stop()

    def on_signal(self) -> None:
        """A signal to end the program (``kill``, Ctrl+C): quit, and at the second one end at once,
        as it does with any other program."""
        if self._signalled:
            end_now(self.app, "a second signal to end the program")
        self._signalled = True
        self.quit()


class StartupError(Exception):
    """A plain-English reason Oracle could not start."""


def stop_screen(app: Any) -> None:
    """The tray's "Stop screen control": stops the run at once, from the tray's thread."""
    screen = getattr(app, "screen", None)
    if screen is not None:
        try:
            screen.stop("tray")
        except Exception:  # noqa: BLE001
            log.exception("stopping screen control from the tray failed")


def _make_tray(runner_ref: list[Runner]) -> Any:
    """Build the tray icon; None if the tray is unavailable (e.g. no desktop)."""
    try:
        from oracle import tray as tray_mod
    except Exception:  # noqa: BLE001
        log.warning("tray icon unavailable", exc_info=True)
        return None

    def r() -> Runner:
        return runner_ref[0]

    def call(name: str, *a: Any) -> None:
        app = r().app
        if app is not None:
            try:
                app.call_soon(getattr(app, name), *a)
            except RuntimeError:  # the event loop has closed: Oracle is quitting
                log.debug("tray: %s ignored, Oracle is quitting", name)

    callbacks = tray_mod.TrayCallbacks(
        on_open=lambda: threading.Thread(target=r().open_ui, args=("",), daemon=True).start(),
        on_pair=lambda: threading.Thread(target=r().pair, name="oracle-pair", daemon=True).start(),
        on_classic=lambda: threading.Thread(target=r().open_classic, daemon=True).start(),
        on_settings=lambda: threading.Thread(target=r().open_ui, args=(ROUTE_SETTINGS,), daemon=True).start(),
        on_unload=lambda: call("unload_model"),
        on_quit=lambda: r().quit(),
        on_select_model=lambda mid: call("select_model", mid),
        on_toggle_start_at_login=lambda enabled: call("update_settings", {"startAtLogin": bool(enabled)}),
        on_stop_screen=lambda: stop_screen(r().app),
    )
    icons = Path(__file__).with_name("web") / "icons"
    try:
        from oracle import winsys

        return tray_mod.Tray(icons / "tray.png", callbacks, light_icon_path=icons / "tray-light.png",
                             light_taskbar=winsys.taskbar_is_light)
    except Exception:  # noqa: BLE001
        log.warning("tray icon unavailable", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


SPEAK_FLAG = "--speak-worker"  # the voice helper process (oracle.speech); keep in step with speech.WORKER_FLAG
EXTRACT_FLAG = "--extract"  # the one-shot mode that reads one project file (oracle.extract)
CHECK_FLAG = "--check-program"  # the one-shot mode that looks at a long program first (oracle.riskcheck); as riskcheck.FLAG
CODE_FLAG = "--run-code"  # the one-shot mode that runs a program for a model (oracle.coderun); as coderun.FLAG


def run_extract(argv: list[str]) -> int:
    """``--extract <source> <kind> <result.json>``: read one project file in this process and
    exit. Oracle starts this itself, hidden, for every file added to a project (see
    oracle.extract): no log, no single-instance check, no window, and never a message box."""
    try:
        from oracle import winsys

        winsys.quiet_error_boxes()
    except Exception:  # noqa: BLE001
        pass
    from oracle import extract

    return extract.main(argv)


def run_code(argv: list[str]) -> int:
    """``--run-code <program.py> <result.json> <working folder>``: run one program a model wrote
    and the person allowed, in this process, and exit (see oracle.coderun). Like ``--extract``:
    no log, no single-instance check, no window, and never a message box."""
    try:
        from oracle import winsys

        winsys.quiet_error_boxes()
    except Exception:  # noqa: BLE001
        pass
    from oracle import coderun

    return coderun.leave(coderun.main(argv))


def check_program(argv: list[str]) -> int:
    """``--check-program <question.json> <result.json>``: what could go wrong with a long program
    (see oracle.riskcheck). It runs nothing. Like ``--extract``: no log, no window."""
    try:
        from oracle import winsys

        winsys.quiet_error_boxes()
    except Exception:  # noqa: BLE001
        pass
    from oracle import riskcheck

    return riskcheck.main(argv)


def use_system_certificates(platform: str = sys.platform) -> bool:
    """On a Mac, check every download's certificate against the Mac's own list of trusted
    certificates (the Keychain), through ``truststore``. Python on macOS doesn't read that list
    by itself, so a packaged Oracle.app would call every site untrusted (llama.cpp, models,
    voices, web search). True when it is in use. Windows and Linux keep Python's default, which
    already reads the system's list (the web tools use truststore on Windows: netguard)."""
    if platform != "darwin":
        return False
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception:  # noqa: BLE001 - never worse than Python's default
        log.warning("could not use the Mac's certificate list", exc_info=True)
        return False
    return True


def main(argv: Optional[list[str]] = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == [EXTRACT_FLAG]:  # before argparse: the mode has arguments of its own
        return run_extract(raw)
    if raw[:1] == [CHECK_FLAG]:
        return check_program(raw)
    if raw[:1] == [CODE_FLAG]:
        return run_code(raw)
    if raw[:1] == [SPEAK_FLAG]:  # Oracle's voice runs in a child process of its own (oracle.speech)
        from oracle import speech

        return speech.run_worker(raw)
    args = parse_args(argv)
    from oracle import winsys

    winsys.quiet_error_boxes()  # before any helper program is started: they inherit it
    use_system_certificates()
    if args.home:
        os.environ[ENV_HOME] = str(Path(args.home).expanduser().resolve())
    if args.server_path:
        args.server_path = str(Path(args.server_path).expanduser().resolve())
    paths = Paths.default()
    instance = _instance_name(paths, custom_home=bool(args.home or env_custom_home()))
    if args.quit:
        return 0 if winsys.request_quit(instance) else 1
    try:
        paths.ensure()
    except OSError as exc:
        _fatal(f"Oracle can't create its data folder:\n{paths.data_dir}\n\n{exc}")
        return 1
    ring = setup_logging(paths, args.verbose)
    log.info("%s %s starting (data folder: %s)", APP_NAME, __version__, paths.data_dir)

    if not winsys.single_instance(instance):
        # Oracle is already running: bring up its window instead of starting twice.
        if not args.headless and not args.autostart:
            url, as_app = _local_url(paths, args.port)
            try:
                winsys.open_ui(url, as_app=as_app)
            except Exception:  # noqa: BLE001
                log.exception("could not open the running Oracle")
        log.info("another Oracle is already running; exiting")
        return 0

    try:
        _first_launch_setup(paths)
    except Exception:  # noqa: BLE001
        log.exception("first-launch setup failed")

    if args.headless:
        runner = Runner(args, paths, ring)
        winsys.on_quit_request(instance, runner.quit)
        try:
            asyncio.run(_headless(runner))
        except KeyboardInterrupt:
            pass
        except StartupError as exc:
            _fatal(str(exc))
            return 1
        return 0

    runner_ref: list[Runner] = []
    tray = _make_tray(runner_ref)
    runner = Runner(args, paths, ring, tray)
    runner_ref.append(runner)
    winsys.on_quit_request(instance, runner.quit)  # Oracle.exe --quit: Setup, before it replaces files
    ignore_term = quit_on_term(runner.on_signal)
    runner.start_thread()
    try:
        _wait_for_quit(runner, tray)
    finally:
        ignore_term()

    if isinstance(runner.error, StartupError):
        _fatal(str(runner.error))
        return 1
    if runner.error is not None:
        _fatal(MSG_CRASHED.format(log=paths.logs_dir / "oracle.log"))
        return 1
    return 0


def _wait_for_quit(runner: Runner, tray: Any) -> None:
    """The main thread's work while Oracle runs: the tray icon, or just waiting."""
    if tray is None:
        # No tray available: keep the process alive until the app quits.
        try:
            while runner.thread is not None and runner.thread.is_alive():
                runner.thread.join(0.5)
        except KeyboardInterrupt:
            runner.quit()
            if runner.thread is not None:
                runner.thread.join(20)
    else:
        try:
            tray.run()  # returns after tray.stop() (Quit, or the app stopped)
        except KeyboardInterrupt:
            pass
        runner.quit()  # nothing to do when the app has already stopped
        if runner.thread is not None:
            runner.thread.join(20)


def quit_on_term(quit_: Callable[[], None]) -> Callable[[], None]:
    """On a Mac (and Linux), let a plain ``kill`` close Oracle the way its Quit does. Without this
    the process ends at once and leaves llama-server behind, with the model's memory and its port.
    Windows has no such signal; its job object ends llama-server with Oracle.

    Python runs a signal's handler on the main thread, and that thread is inside the menu bar's own
    loop for as long as nobody touches the icon. The wakeup socket is written the moment the signal
    arrives, so a thread of its own can act on it. Returns a function that undoes all this."""
    if sys.platform == "win32" or threading.current_thread() is not threading.main_thread():
        return lambda: None
    receiver, sender = socket.socketpair()
    sender.setblocking(False)

    def wait() -> None:
        with receiver:
            while data := receiver.recv(64):  # one byte per signal; empty once undo() has run
                if signal.SIGTERM in data:
                    log.info("asked to quit (a signal to end the program)")
                    quit_()

    before = signal.signal(signal.SIGTERM, lambda *_: None)  # (the wakeup socket needs a handler)
    wakeup = signal.set_wakeup_fd(sender.fileno(), warn_on_full_buffer=False)
    threading.Thread(target=wait, name="oracle-term", daemon=True).start()

    def undo() -> None:
        signal.set_wakeup_fd(wakeup)
        signal.signal(signal.SIGTERM, before)
        sender.close()  # ends the thread

    return undo


async def _headless(runner: Runner) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, runner.on_signal)
        except (NotImplementedError, RuntimeError, ValueError):
            pass  # Windows: Ctrl+C cancels main(), whose finally still stops the app
    await run_to_end(runner)


def _fatal(message: str) -> None:
    log.error("%s", message)
    try:
        from oracle import winsys

        winsys.show_error(APP_NAME, message)
    except Exception:  # noqa: BLE001
        print(message, file=sys.stderr)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(leave(main()))
