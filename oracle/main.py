"""Oracle's entry point (``python -m oracle`` or ``Oracle.exe``).

Threads: the tray icon (pystray) owns the main thread, as GUI toolkits expect;
the asyncio event loop with the gateway, llama-server supervisor and chats
runs in a background thread. ``--headless`` skips the tray and runs the loop
in the main thread (servers, tests, CI).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import logging
import logging.handlers
import os
import signal
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from oracle import APP_NAME, __version__
from oracle.config import ENV_HOME, ConfigStore, Paths, read_json
from oracle.config import custom_home as env_custom_home

log = logging.getLogger("oracle")

# Settings pages the tray can open directly (hash routes of the web app).
ROUTE_PAIR = "#/settings/iphone"
ROUTE_SETTINGS = "#/settings/general"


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


def _first_launch_setup(paths: Paths) -> None:
    """After install or update: register "start with Windows" if the setting is on."""
    from oracle import winsys

    store = ConfigStore(paths.config)
    cfg = store.get()
    if cfg.get("installedVersion") == __version__:
        return
    if winsys.is_frozen() and sys.platform == "win32":
        try:
            enabled = bool(cfg["settings"].get("startAtLogin", True))
            winsys.set_start_at_login(enabled, winsys.app_command(autostart=True))
        except Exception:  # noqa: BLE001
            log.exception("could not register start with Windows")
    store.update(lambda c: c.__setitem__("installedVersion", __version__))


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

    # -- thread entry -----------------------------------------------------

    def start_thread(self) -> None:
        self.thread = threading.Thread(target=self._thread_main, name="oracle-loop", daemon=True)
        self.thread.start()

    def _thread_main(self) -> None:
        try:
            asyncio.run(self.main())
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
        from oracle.app import App

        self.app = App(self.paths, headless=self.args.headless, port=self.args.port or None,
                       server_path_override=self.args.server_path or None, tray=self.tray)
        self.ring.attach(self.app.app_log)
        try:
            await self.app.start()
        except OSError as exc:
            port = self.app.config.get()["port"]
            raise StartupError(
                f"Oracle couldn't start because port {port} is already in use by another program.\n\n"
                f"Close that program, or start Oracle with a different port (--port).") from exc
        self.ready.set()
        if self._should_open_window():
            await asyncio.to_thread(self.open_ui, "")
        try:
            await self.app.quit_event.wait()
        finally:
            log.info("Oracle is shutting down")
            await self.app.stop()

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
        if self.app is not None:
            self.app.quit()
        elif self.tray is not None:
            self.tray.stop()


class StartupError(Exception):
    """A plain-English reason Oracle could not start."""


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
            app.call_soon(getattr(app, name), *a)

    callbacks = tray_mod.TrayCallbacks(
        on_open=lambda: threading.Thread(target=r().open_ui, args=("",), daemon=True).start(),
        on_pair=lambda: threading.Thread(target=r().open_ui, args=(ROUTE_PAIR,), daemon=True).start(),
        on_classic=lambda: threading.Thread(target=r().open_classic, daemon=True).start(),
        on_settings=lambda: threading.Thread(target=r().open_ui, args=(ROUTE_SETTINGS,), daemon=True).start(),
        on_unload=lambda: call("unload_model"),
        on_quit=lambda: r().quit(),
        on_select_model=lambda mid: call("select_model", mid),
        on_toggle_start_at_login=lambda enabled: call("update_settings", {"startAtLogin": bool(enabled)}),
    )
    icon = Path(__file__).with_name("web") / "icons" / "tray.png"
    try:
        return tray_mod.Tray(icon, callbacks)
    except Exception:  # noqa: BLE001
        log.warning("tray icon unavailable", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    if args.home:
        os.environ[ENV_HOME] = str(Path(args.home).expanduser().resolve())
    if args.server_path:
        args.server_path = str(Path(args.server_path).expanduser().resolve())
    paths = Paths.default()
    try:
        paths.ensure()
    except OSError as exc:
        _fatal(f"Oracle can't create its data folder:\n{paths.data_dir}\n\n{exc}")
        return 1
    ring = setup_logging(paths, args.verbose)
    log.info("%s %s starting (data folder: %s)", APP_NAME, __version__, paths.data_dir)

    from oracle import winsys

    if not winsys.single_instance(_instance_name(paths, custom_home=bool(args.home or env_custom_home()))):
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
    runner.start_thread()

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
        runner.quit()
        if runner.thread is not None:
            runner.thread.join(20)

    if isinstance(runner.error, StartupError):
        _fatal(str(runner.error))
        return 1
    if runner.error is not None:
        _fatal("Oracle stopped because of an unexpected error. Details are in the log:\n"
               f"{paths.logs_dir / 'oracle.log'}")
        return 1
    return 0


async def _headless(runner: Runner) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, runner.quit)
        except (NotImplementedError, RuntimeError, ValueError):
            pass  # Windows: Ctrl+C cancels main(), whose finally still stops the app
    await runner.main()


def _fatal(message: str) -> None:
    log.error("%s", message)
    try:
        from oracle import winsys

        winsys.show_error(APP_NAME, message)
    except Exception:  # noqa: BLE001
        print(message, file=sys.stderr)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
