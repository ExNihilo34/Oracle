"""Oracle's core: wires every module together and implements schema.Backend.

Threading model: everything here runs on one asyncio event loop. The tray icon
(oracle.tray) runs on the main thread and calls back through ``call_soon``.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import datetime
import json
import logging
import math
import os
import platform
import re
import sys
import threading
import time
from collections import OrderedDict, deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from oracle import APP_NAME, __version__
from oracle import artifacts as artifacts_mod
from oracle import autopilot as autopilot_mod
from oracle.autopilot import Autopilot
from oracle import chats as chats_mod
from oracle import chatsearch as chatsearch_mod
from oracle import coderun as coderun_mod
from oracle import commands as commands_mod
from oracle import council as council_mod
from oracle import cluster as cluster_mod
from oracle import engines as engines_mod
from oracle import diagnose as diagnose_mod
from oracle import engine as engine_mod
from oracle import hardware as hardware_mod
from oracle import google as google_mod
from oracle import llamasrv
from oracle import lessons as lessons_mod
from oracle import live as live_mod
from oracle.live import gmaps as gmaps_mod
from oracle import memkeeper as memkeeper_mod
from oracle import memory as memory_mod
from oracle import models as models_mod
from oracle import monitor as monitor_mod
from oracle import dispatch as dispatch_mod
from oracle import persona as persona_mod
from oracle import procutil
from oracle import projects as projects_mod
from oracle import reminders as reminders_mod
from oracle import remote as remote_mod
from oracle import riskcheck
from oracle import reach as reach_mod
from oracle import screen as screen_mod
from oracle import selfupdate
from oracle import threads as threads_mod
from oracle import toolkit as toolkit_mod
from oracle import speech as speech_mod
from oracle import serverstart
from oracle import speed as speed_mod
from oracle import split as split_mod
from oracle import sync as sync_mod
from oracle import sharedfolder as shared_mod
from oracle import voice as voice_mod
from oracle import netguard, websearch
from oracle.tools import web as web_tools
from oracle import workfolders as folders_mod
from oracle import extract as extract_mod
from oracle.config import (
    CHOICES, INT_RANGES, MAX_IDLE_UNLOAD_MINUTES, MAX_LOCATION_PLACE, MAX_SEARXNG_URL, SCREEN_KEEP_DAYS, ConfigStore,
    Paths, ToolState, clean_always_ask, clean_location_place, clean_machine_ids,
    clean_searxng_url, default_settings,
)
from oracle.risks import MAX_LIST_CHARS
from oracle.schema import (
    MSG_LOCKED_DEVICE,
    MSG_LOCKED_PC,
    MSG_PROJECT_GONE,
    MSG_SETTINGS_STALE,
    CatalogEntry,
    THREAD_OPEN_STATES,
    Chat,
    ChatSummary,
    EngineInfo,
    Hardware,
    Message,
    Model,
    ModelSettings,
    NotFound,
    Project,
    ProjectFile,
    ProjectSummary,
    RemoteStatus,
    ScreenCheck,
    ScreenSearchState,
    ScreenTest,
    Settings,
    Status,
    StreamEvent,
    UserError,
    WebStatus,
    GoogleStatus,
    LiveStatus,
)
from oracle.gateway import proxy as gateway_proxy
from oracle.gateway.homegate import HomeGate
from oracle.gateway.routergate import RouterGate
from oracle.tools import clean_name
from oracle.tools.folders import FolderKit, TextCache
from oracle.tools.google import GoogleKit, Refs, make_google_tools
from oracle.tools.live import LiveKit, make_live_tools, units_for
from oracle.tools.own import OwnKit, make_own_tools
from oracle.tools.shell import ShellKit, make_shell_tools
from oracle.tools.web import PageReader

log = logging.getLogger(__name__)

# How long a chat waits for its model to finish loading before giving up.
LOAD_WAIT_SECONDS = 15 * 60
# How often a waiting chat starts loading its model again when it was unloaded meanwhile (a crash,
# llama.cpp restarting, another program asking for another model).
LOAD_KICKS = 3
UPDATE_CHECK_INTERVAL = 24 * 3600
# Oracle's own updates (oracle.selfupdate): the first look a little after start, then every few
# hours; with "Install updates automatically", a downloaded update is installed once Oracle has
# had nothing to do for APP_UPDATE_QUIET_SECONDS (no reply, thread, download or screen run).
APP_UPDATE_FIRST_CHECK = 90.0
APP_UPDATE_INTERVAL = 6 * 3600
APP_UPDATE_TICK = 60.0
APP_UPDATE_QUIET_SECONDS = 10 * 60
APP_UPDATE_RETRY_SECONDS = 30 * 60
# llama.cpp's automatic updates (the setting engineAutoUpdate, with checkUpdates): once the installed
# build is ENGINE_UPDATE_EVERY old and the daily check knows a newer one, the newest build that has
# been out for ENGINE_SETTLE_SECONDS (of the ENGINE_RELEASES_LOOKED_AT newest) is installed after
# Oracle has been quiet for APP_UPDATE_QUIET_SECONDS. One try a day at most (an hour later when
# Oracle got busy while it downloaded); a build that doesn't start is replaced by the one from
# before and isn't tried again, and the next try waits ENGINE_UPDATE_EVERY.
ENGINE_UPDATE_EVERY = 7 * 24 * 3600
ENGINE_SETTLE_SECONDS = 24 * 3600
ENGINE_UPDATE_RETRY_SECONDS = 24 * 3600
ENGINE_BUSY_RETRY_SECONDS = 3600
ENGINE_RELEASES_LOOKED_AT = 40
# An unload Oracle asked for is remembered until llama.cpp reports the model as gone, at most this
# long (after that Oracle shows whatever llama.cpp reports about the model).
ORACLE_UNLOAD_GRACE = 60.0
# How long a model switch waits for the models it asked llama.cpp to unload to be gone (llama.cpp
# gives a model's process 10 seconds to exit before it kills it), and how long a switch goes on
# in all while llama.cpp has no room for the new model yet.
UNLOAD_WAIT_SECONDS = 20.0
SWITCH_WAIT_SECONDS = 45.0
# States in which llama.cpp has a process running for a model.
_RUNNING = ("loaded", "loading", "sleeping")
# How long stop() waits for cancelled background tasks to end (each time it waits).
STOP_TASKS_SECONDS = 5.0
# Oracle 3.8.1: a machine that lent its memory to a model here is gone. How long a load waits for it to
# come back (when the model fits without it; when it doesn't), how long the model loads again by itself
# once it is back, and how often in how long (a loan that keeps breaking must not load forever).
LENDER_WAIT_SECONDS = (45.0, 180.0)
LENDER_BACK_SECONDS = 30 * 60
LENDER_LOOK_SECONDS = 3.0
LOSSES_MAX, LOSSES_SECONDS = 3, 20 * 60
# Oracle 3.8.1: a model that stopped with "Compute error" is loaded again under the reply that was
# waiting for it, at most once in this time (when the memory really is short, that would never end).
BROKEN_SECONDS = 20 * 60
# How often something that waits for the council to let go of a model looks again (it is also
# woken as soon as a model is let go).
HOLD_POLL_SECONDS = 2.0
MSG_PC_ONLY_FOLDER_EDIT = ("For your security, Oracle can only be allowed to change files on the PC itself. You can "
                           "make a folder read-only here.")
MSG_LOADS_AGAIN = "Oracle unloaded the model; it loads again with your next message."
MSG_COUNCIL_UNLOADED = "The model was unloaded before the council could use it."
MSG_COUNCIL_CANT_LOAD = ("{model} couldn't be loaded. It may need more memory than this computer has free. Try a "
                         "smaller model for this seat, or see Settings → Logs.")
MSG_COUNCIL_GONE = "{model} isn't on this computer any more. Pick another model in Settings → Council."


def _models_max(settings: dict) -> int:
    """How many models llama.cpp may keep loaded together (``--models-max``): the setting
    councilModelsAtOnce while the Council is on, else 1."""
    n = settings.get("councilModelsAtOnce")
    if settings.get("council") is False or isinstance(n, bool) or not isinstance(n, int):
        return 1
    return max(1, min(3, n))

MSG_DOWNLOAD_INTERRUPTED = ("The download stopped because llama.cpp restarted. Download it again to continue "
                            "where it stopped.")
MSG_DOWNLOAD_UNFINISHED = ("This download didn't finish. Download it again to continue where it stopped, or "
                           "cancel it to delete the partial files.")
MSG_SETTINGS_UNREADABLE = ("Oracle can't open its settings file right now (another program may be using it), "
                           "so it can't save changes. Try again in a moment.")
MSG_ENGINE_RESTARTING = "llama.cpp is restarting. Try again in a moment."
# Oracle never switches, unloads or restarts the model while it is answering (see _model_busy):
# a change asked for meanwhile waits until the answer is finished.
MSG_SWITCH_LATER = "Oracle will switch to {name} as soon as the reply it is writing is finished."
MSG_CONTEXT_AFTER_REPLY = "The new context size applies as soon as the reply Oracle is writing is finished."
MIN_CONTEXT = 1024  # the smallest context size the Context button accepts (tokens)
MSG_UNLOAD_LATER = "Oracle will unload the model as soon as the reply it is writing is finished."
MSG_RELOAD_LATER = "Oracle will reload the model as soon as the reply it is writing is finished."
MSG_MACHINE_FULL = ("{name} is using another model right now, so this one can't load there yet. Try again when "
                    "it's done, or unload that model on {name}.")
MSG_DELETE_BUSY = "Oracle is still writing a reply with this model. Delete it once the reply is finished."
BUSY_POLL_SECONDS = 0.5  # how often a change that waits for a reply looks again
VOICE_RECENT_SECONDS = 120.0  # a voice conversation counts as going on this long after its last sound
_LOG_TAIL_MARK = "\n\nLast lines of its log:"
# Reminders (Oracle 2.6): what the chat and the Windows notification say when one is due.
REMINDER_TEXT = "**Reminder:** {message}"
MSG_CODE_RUN_OFF = "Running programs was switched off in Settings meanwhile, so the program was not run."
MSG_MEMORY_NOT_SAVED = ("Nothing was saved: the memory is full, or its file could not be written. Notes can be "
                        "deleted in Settings.")
REMINDER_LATE = "It was due {when}. Oracle wasn't running then."
REMINDER_TITLE = "Oracle reminder"
ASKING_TITLE = "Oracle needs your answer"
ASKING_TEXT = "“{title}” waits until you allow or refuse its next step."
ASKING_NOTE_SECONDS = 60.0  # how long a question somebody may be looking at waits before the notification
REMINDER_POLL_SECONDS = 30.0  # the longest the reminder loop sleeps (the PC's clock may have been changed)
REMINDER_RETRY_SECONDS = 2.0  # how soon a reminder whose chat is busy is tried again
REMINDER_GIVE_UP_SECONDS = 86_400.0  # ... and for how long
MAX_CHAT_SEARCH_RESULTS = 40  # chats the sidebar's search lists
SEARCH_SNIPPET_CHARS = 160
MSG_REMINDER_GONE = "This reminder isn't in the list any more."

_SETTINGS_KEYS = set(default_settings().keys())
NO_COMMANDS_OFF = "“Run programs and commands” is off on {name}, where this chat runs. Switch it on there: Settings → Tools"
NO_COMMANDS_OTHER = (", or let {name} use another computer: on that one, Settings → Machines → “Run commands here”")
NO_COMMANDS_AWAY = ("The commands of this chat run on {name}, which is off, asleep or not connected. "
                    "They work again when it is on and Oracle is open there")


def _pairing_key(user: cluster_mod.User) -> str:
    """A machine in the setting shareCommandsWith: it holds for this pairing, not for a later one."""
    return f"{user.id}@{user.paired_at}"


_SETTING_LABELS = {
    "openAs": "Open chats in", "remoteMode": "Remote access", "engineBackend": "The llama.cpp version",
    "startAtLogin": "Open at login" if sys.platform == "darwin" else "Start with Windows",
    "openChatOnStartup": "Open chat at startup",
    "autoLoadLastModel": "Load the last model at startup", "requireLoginOnPC": "Require pairing on this PC too",
    "checkUpdates": "Check for updates", "engineAutoUpdate": "Install llama.cpp updates by itself",
    "appUpdates": "Oracle updates", "digitalRain": "Background animation", "rainStrength": "Background animation", "sendWithEnter": "Send with Enter",
    "keepAwake": "Keep this PC awake", "artifacts": "Artifacts", "memory": "Memory",
    "memoryAuto": "Updating the memory", "selfImprove": "Learning from feedback",
    "voice": "Voice typing", "voiceQuality": "Voice typing quality", "voiceLanguage": "The language you speak",
    "voiceDevice": "Where voice typing runs",
    "talk": "Voice conversations", "speakVoice": "Oracle's voice", "speakSpeed": "How fast Oracle speaks",
    "talkMode": "How you take turns", "talkInterrupt": "Interrupt by talking",
    "webSearch": "Web search", "webSearchDefault": "Web search in new chats",
    "searchServices": "Search services made for programs",
    "searxngUrl": "The address of your own search service", "screenControl": "Screen control",
    "screenMaxActions": "Actions per screen run", "screenMaxMinutes": "Minutes per screen run",
    "screenKeepDays": "How long screenshots are kept",
    "tellTime": "Telling the model the date and time", "chatSearch": "Searching earlier chats",
    "reminders": "Reminders", "codeRun": "Run programs and commands",
    "liveInfo": "Live information", "location": "Your location", "locationPlace": "Your place",
    "units": "Units",
    "googleMail": "Gmail", "googleCalendar": "Google Calendar", "googleDrive": "Google Drive",
    "council": "Council", "councilLineups": "The council's seats",
    "councilDefault": "The council style of new chats", "councilLength": "How long a seat's answer may be",
    "councilSideBySide": "Run seats at the same time", "councilModelsAtOnce": "Models loaded at once",
    "folderAsk": "What Oracle asks about before changing files",
    "approvalMode": "How actions are approved", "alwaysAsk": "What Oracle always asks about",
    "personality": "Oracle's personality", "personalityOn": "Oracle's personality",
    "lendMachine": "Let my other machines use this one", "machineName": "This machine's name",
    "chatsHome": "Show the chats of", "shareChats": "Share this machine's chats",
    "shareFolders": "Let my other machines use these folders", "shareScreen": "Let my other machines use this screen",
    "shareCommands": "Let my other machines run commands here",
    "shareCommandsWith": "Which machines may run commands here",
    "lendMemory": "Lend this computer's memory too",
    "shareWork": "Share the work", "sharedFolder": "Shared folder", "sharedFolderPath": "Where the shared folder is",
    "smartSplit": "Use my other machines sparingly",
    "agentShare": "Share agents' requests", "agentFailover": "Use another machine when llama.cpp stops",
    "agentModes": "Which models may answer an agent",
}
MSG_SCREEN_CONFIRM = "Oracle 2.0 asks before every action."
MSG_PERSONALITY = (f"Oracle's personality must be text of at most {persona_mod.MAX_CHARS:,} characters.")
MSG_SEARXNG_URL = (f"The address of your own search service must start with http:// or https:// and have no "
                   f"user name or password (at most {MAX_SEARXNG_URL} characters).")
MSG_SCREEN_KEEP_DAYS = "Screenshots can be kept for 0 days (deleted after each run), 1 day or 7 days."
MSG_LOCATION_PLACE = (f"Your place must be a city, an address or a postal code of at most {MAX_LOCATION_PLACE} "
                      "characters.")
# Why screen control was switched off for a chat (design 1.4): a device that is not the PC wrote
# to the chat or to its project. {device} is the device's name.
MSG_DISARMED_BY_DEVICE = "Switched off: this chat was changed from {device}."
ANOTHER_DEVICE = "another device"
# Screen control (design 1.4, 3.5, 3.6): the native questions and the answers around them.
SCREEN_QUESTION_TITLE = "Oracle: screen control"
SCREEN_QUESTION = ("Allow Oracle to control the mouse and keyboard of this PC?\n\n"
                   "The model will be able to click and type in your programs, only in chats where you switch it "
                   "on. Unless you chose Auto or Bypass, it asks before every action. It can make mistakes, so watch while "
                   "it works. Press Esc at any time to stop it.")
CONFIRM_TITLE = "Oracle: please confirm"
CONFIRM_QUESTIONS = {
    "pair-code": "Make a pairing code for a new device?", "api-key": "Make a new API key?",
    "remote": "Change remote access?", "requireLoginOnPC": 'Change "Require pairing on this PC"?',
    "searxngUrl": "Change the SearXNG address?",
}
CONFIRM_WHY = "You are seeing this because screen control is switched on."
MSG_SCREEN_STAYS_OFF = "Screen control stays off."
MSG_CHECK_PC_FIRST = "Check this PC first."
MSG_SHOT_GONE = "That screenshot isn't there any more."
MSG_TEST_NEEDS_MODEL = "Load a model first. Then test it."
MSG_TEST_NEEDS_VISION = "This model can't see pictures, so it can't be tested for screen control."
MSG_TEST_NEEDS_TOOLS = "This model can't use tools, so it can't be tested for screen control."
SCREEN_TICK_SECONDS = 60.0  # how often switched-on chats are checked for their 30 minutes
SCREEN_PURGE_SECONDS = 24 * 3600.0  # screenshots past their keep-days are removed once a day
_MODEL_SETTINGS_KEYS = {
    "contextSize", "gpuLayers", "thinking", "temperature", "topP", "topK", "minP",
    "presencePenalty", "vision", "systemPrompt", "placement", "speed",
}
PLACEMENTS = ("auto", "local", "pool")
MSG_WEB_SEARCH_OFF = "Web search is switched off. Settings → Tools on the PC switches it on."
TEMPORARY_SECONDS = 24 * 3600.0  # a temporary chat nobody wrote in for a day is deleted
RPC_RETRY_SECONDS = 600.0  # a llama.cpp build a lending machine couldn't get is tried again after this


async def _test_pointer(model_id: str, messages: list[dict], on_delta: Any, *, extra: Optional[dict] = None) -> dict:
    """The model of "Test this model" with ORACLE_TEST_SCREEN=fake: it points at the middle of the
    button it was asked for, so the browser smoke test can switch screen control on."""
    text = ""
    for part in (messages[-1].get("content") if messages else None) or []:
        if isinstance(part, dict) and part.get("type") == "text":
            text = str(part.get("text") or "")
    found = re.search(r"labelled (\d+)", text)
    rect = dict(screen_mod.POINTING_BUTTONS).get(int(found.group(1))) if found else None
    if rect is None:
        return {"content": "", "stats": {"promptTokens": 40}}
    w, h = screen_mod.PICTURE_SIZE
    x = (rect[0] + rect[2]) * 500 // w
    y = (rect[1] + rect[3]) * 500 // h
    call = {"id": "call_test", "name": "computer", "arguments": json.dumps({"action": "left_click", "x": x, "y": y})}
    return {"content": "", "toolCalls": [call], "stats": {"promptTokens": 940}}


class _Subscription:
    """Async iterator of Status snapshots; only the newest one is kept."""

    def __init__(self, app: App):
        self._app = app
        self._queue: asyncio.Queue[Status] = asyncio.Queue(maxsize=1)
        self._closed = False
        self.push(app.status())

    def push(self, status: Status) -> None:
        if self._closed:
            return
        if self._queue.full():
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self._queue.put_nowait(status)

    def __aiter__(self) -> AsyncIterator[Status]:
        return self._gen()

    async def _gen(self) -> AsyncIterator[Status]:
        while not self._closed:
            yield await self._queue.get()

    def close(self) -> None:
        self._closed = True
        self._app._subs.discard(self)


class _CouncilHooks:
    """What the council needs from the app (``oracle.council.Hooks``)."""

    def __init__(self, app: App) -> None:
        self.app = app

    def hold(self, model_id: str) -> contextlib.AbstractAsyncContextManager[None]:
        return self.app._hold_model(model_id)

    async def ensure(self, model_id: str) -> None:
        await self.app._bring_up(model_id)

    async def complete(self, model_id: str, messages: list[dict], on_delta: Callable[[str, str], None],
                       extra: dict) -> dict:
        return await self.app._complete(model_id, messages, on_delta, extra=extra)

    async def plan(self, chat: dict, model_id: str, from_pc: bool) -> Any:
        return await self.app.toolkit.plan(chat, from_pc=from_pc, model_id=model_id, seat=True)

    async def effort(self, model_id: str, level: str) -> dict:
        found = await self.app._effort(model_id, level)
        return dict(found[0]) if found else {}

    def can_see(self, model_id: str) -> bool:
        return self.app._model_vision(model_id)

    def model_name(self, model_id: str) -> str:
        return self.app._model_name(model_id)

    def known(self, model_id: str) -> bool:
        return any(mid == model_id for mid, _name in self.app._model_names())

    def loaded(self) -> list[str]:
        selected = self.app.config.get()["lastModelId"]
        running = [mid for mid, rm in self.app._router_models.items() if rm.status in ("loaded", "sleeping")]
        return sorted(running, key=lambda mid: mid != selected)

    def tags(self, model_id: str) -> tuple[str, ...]:
        return self.app._control_tags(model_id)


class App:
    """The running Oracle instance. Create it, ``await start()``, and
    ``await stop()`` on exit."""

    def __init__(self, paths: Optional[Paths] = None, *, headless: bool = False,
                 port: Optional[int] = None, server_path_override: Optional[str] = None,
                 tray: Any = None):
        self.paths = paths or Paths.default()
        self.paths.ensure()
        self.config = ConfigStore(self.paths.config)
        if port:
            self.config.update(lambda c: c.__setitem__("port", port))
        self.headless = headless
        self.tray = tray
        self._server_path_override = server_path_override
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.quit_event = asyncio.Event()
        self.server_log = llamasrv.RingLog(2000, str(self.paths.logs_dir / "llama-server.log"))
        self.app_log = llamasrv.RingLog(2000, None)
        self.voice_log = llamasrv.RingLog(1000, str(self.paths.logs_dir / "whisper-server.log"))

        # State shown in Status
        self._hw: Hardware = hardware_mod.load_cached(self.paths.hardware) or {}
        self._local: list[models_mod.LocalModel] = models_mod.load_scan_cache(self.paths.models_cache)
        self._router_models: dict[str, llamasrv.RouterModel] = {}
        self._engine_status: dict[str, Any] = {"state": "missing"}
        self._server_status: dict[str, Any] = {"state": "stopped"}
        self._model_status: dict[str, Any] = {}
        self._downloads: dict[str, dict[str, Any]] = {}
        self._remote_status: RemoteStatus = {"mode": "off", "state": "off"}
        self._subs: set[_Subscription] = set()
        self._emit_handle: Optional[asyncio.TimerHandle] = None
        self._model_changed = asyncio.Event()

        self.installer = engine_mod.Installer(self.paths.engine_dir, self.paths.temp_dir)
        # Oracle's own updates, from its GitHub releases (see oracle/selfupdate.py).
        # On a Mac it quits Oracle once the update helper runs (on Windows, Setup closes it).
        self.updater = selfupdate.AppUpdater(self.paths.data_dir, self.paths.logs_dir, on_change=self._emit,
                                             quit_app=self.quit)
        self._app_update_quiet_since: Optional[float] = None
        self._app_update_retry_at = 0.0
        # Changes that wait until no reply is using the model (_after_work): key -> action.
        self._deferred: OrderedDict[str, Callable[[], Any]] = OrderedDict()
        self._deferred_task: Optional[asyncio.Task] = None
        self._engine_update_quiet_since: Optional[float] = None  # llama.cpp's own automatic updates
        self.supervisor: Optional[llamasrv.Supervisor] = None
        self._supervisor_lock = asyncio.Lock()
        self._install_task: Optional[asyncio.Task] = None
        self._tasks: list[asyncio.Task] = []
        self._stopping = False  # stop() has begun
        self._events_task: Optional[asyncio.Task] = None
        self._presets_sig = ""
        self._presets_lock = threading.Lock()
        self._devices_cache: Optional[tuple[str, float, list[str]]] = None
        self._engine_present = False  # a llama-server program exists (whatever the install state)
        self._custom_engine_missing = ""  # the custom llama-server path, when it no longer exists
        self._pending_load = False  # load lastModelId as soon as llama.cpp runs
        self._booting = False  # the first start of llama.cpp hasn't begun yet
        self._reload_after_recovery = ""  # the model that was in use when llama.cpp crashed
        # How Oracle's own unloads are followed (see _ask_unload and _apply_oracle_view):
        self._oracle_unloads: dict[str, float] = {}  # model id -> when Oracle asked to unload it (until it is gone)
        self._dismissed: dict[str, float] = {}  # model id -> when a model Oracle unloaded was seen to be gone
        self._load_sent: dict[str, float] = {}  # model id -> when llama.cpp last accepted Oracle's load of it
        self._load_lock = asyncio.Lock()  # one model switch at a time (see _load)
        # Oracle 2.3: models the council is using (model id -> how many of its turns use it). No
        # switch unloads a held model, and a load that needs its room waits until it is let go.
        self._holds: dict[str, int] = {}
        self._loading_target = ""  # the model a switch is bringing up; shown as loading meanwhile
        # Oracle 3.8.1: models whose lender went away, until they are loaded again (see _lender_lost).
        self._lost_loans: dict[str, _LostLoan] = {}
        self._losses: dict[str, list[float]] = {}  # model id -> when that happened lately
        # model id -> when it last stopped with "Compute error", and whether the reply waited for it
        self._broken: dict[str, tuple[float, bool]] = {}
        self._load_reasons: dict[str, str] = {}  # model id -> why its last load failed (_load_reason)
        self._unload_gen = 0  # counts the user's "Unload" presses
        self._download_sent: dict[str, float] = {}  # model id -> when the router accepted the download
        self._sse_connected = False
        self._poll_wake = asyncio.Event()
        self._rescan_lock = asyncio.Lock()
        self._find_task: Optional[asyncio.Task] = None  # the search for models already on this PC
        self._find_cancel = threading.Event()
        self._remote_applying = 0
        self._remote_listen_error = ""  # home network mode: the gateway couldn't listen on 0.0.0.0
        self._sizes: dict[str, tuple[float, int]] = {}  # downloaded model id -> (checked at, bytes)
        self._trained: dict[str, tuple[float, int]] = {}  # ... -> (read at, the most context it takes; 0 unknown)
        # Settings revisions: GET /api/settings includes "revision"; a PUT that carries an older one
        # applies only the fields that client changed (see update_settings).
        self._settings_rev = int(time.time() * 1000)
        self._settings_snaps: OrderedDict[int, dict] = OrderedDict()
        self._settings_snaps[self._settings_rev] = copy.deepcopy(self.config.get()["settings"])

        self.chat_store = chats_mod.ChatStore(self.paths.chats_dir)
        # The toolkit of Oracle 2.0. What Oracle found out by itself (never settings):
        self.toolstate = ToolState(self.paths.toolstate_file)
        # What each loaded model can do (GET /props), and the last known value per model on disk.
        self.caps = toolkit_mod.CapsCache(self._router_client, self.toolstate, on_change=self._emit)
        self._seen_states: dict[str, str] = {}  # model id -> its status at the last _emit (see _track_models)
        self.testing = toolkit_mod.in_test_mode()  # ORACLE_TEST_TOOLS: read once, here
        if self.testing:
            search, pages = toolkit_mod.canned_web()
        else:
            search = websearch.Search(searxng_url=lambda: str(self.config.get()["settings"].get("searxngUrl") or ""),
                                      services=lambda: self.config.get()["settings"].get("searchServices") is True)
            pages = PageReader(elsewhere=search.read_elsewhere)
        # Each part is None until its package wires it in. Status.features lists what is there
        # (see _features), and until then the Backend methods of a part answer NotYet.
        # Projects: folders under projects/, files read one at a time in a child process.
        self.project_store: Any = projects_mod.ProjectStore(self.paths.projects_dir, tokenize=self._count_tokens)
        # Oracle 2.1: what replies made (artifacts) and what Oracle remembers (memory). Both are
        # plain files on the PC and belong to no model.
        self.artifact_store = artifacts_mod.ArtifactStore(self.paths.artifacts_dir)
        self.memory_store = memory_mod.MemoryStore(self.paths.memory_dir)
        self._memory_rev = 0  # Status.memory.version: changes when Oracle's own memory changes
        # Who answers the questions of the tools: the person, or the mode they chose (oracle.autopilot).
        self.autopilot = Autopilot(mode=lambda: str(self.config.get()["settings"].get("approvalMode") or "ask"),
                                   always_ask=lambda: str(self.config.get()["settings"].get("alwaysAsk") or ""))
        # Screen control: one controller for the whole PC. Its backend is Windows' own (WinScreen),
        # a drawn stand-in when ORACLE_TEST_SCREEN=fake (never in the installed program), or None
        # elsewhere: then screen control simply isn't available, but its banner and Stop are.
        backend = screen_mod.make_backend()
        self.screen_testing = isinstance(backend, screen_mod.TestScreen)
        self._diagnosing = False  # "Save a test report" is running
        # Oracle 3.10: the comparison of the speed modes (oracle.speed): what it tries right now
        # (model id, mode), in place of the model's saved mode; its task; and what the page shows.
        self._speed_trial: Optional[tuple[str, str]] = None
        self._speed_task: Optional[asyncio.Task] = None
        self._speed_state: dict[str, Any] = {"running": False}
        self.screen: Any = screen_mod.ScreenController(
            backend, settings=lambda: self.config.get()["settings"], state=self.toolstate,
            shots_dir=self.paths.screens_dir, on_change=self._emit, names=self._screen_names,
            ports=self._screen_ports, auto=self.autopilot)
        self._armed_seen: set[str] = set()  # chats switched on here (Status.screen.armed reads them)
        self._ask_notes: dict[str, asyncio.TimerHandle] = {}  # chat id -> the notification of its question
        self._owed: dict[str, str] = {}  # chat id -> the notice owed to the reply of a device's message
        self.toolkit: Any = toolkit_mod.Toolkit(  # tools in chats, web search, project knowledge
            settings=lambda: self.config.get()["settings"], caps=self.caps.get, fetch_caps=self.caps.current,
            sees_pictures=self._model_vision, router=self._router_client, search=search, pages=pages,
            projects=self.project_store,
            test_tools=toolkit_mod.make_test_tools() if self.testing else (), caps_reported=self.caps.reported,
            model_name=self._model_name, device_name=self._device_name, screen=self.screen,
            screen_key=self._screen_key, screen_stop=self._screen_stop, sampling_changed=self._sampling_changed,
            screen_owed=self._screen_owed, memory=self.memory_store)
        self.chat_manager = chats_mod.ChatManager(
            self.chat_store, self._complete, self._current_model, self._ensure_loaded,
            sees_pictures=self._model_vision, tools=self.toolkit, control_tags=self._control_tags,
            load_epoch=lambda: self.caps.epoch, effort=self._effort, sender=self._send_queued,
            blocked=lambda: bool(self.screen.active_chat()),
            sealer=self._seal_reply, on_start=self._reply_started, on_done=self._reply_done,
            on_asking=self._reply_asks,
            on_feedback=lambda chat_id, text: self.keeper.feedback(chat_id, text),
            council=council_mod.Desk(_CouncilHooks(self), lambda: self.config.get()["settings"]),
            route=self._route_reply, bring_up=self._bring_up, unloads=lambda: self._unload_gen,
            borrows=self._borrows_from, on_limit=lambda run_id: self.folder_asks.forget_all(run_id))
        # Oracle 2.1: project threads (chats of a project that work by themselves, one at a
        # time) and the keeper that updates the memory after a reply, when the PC is quiet.
        self.threads = threads_mod.ThreadRunner(
            self.chat_store, send=self._oracle_send,
            regenerate=lambda chat_id: self.chat_manager.regenerate(chat_id, via="oracle"),
            stop=self.chat_manager.stop, generating=self.chat_manager.generating, busy=self.chat_manager.busy,
            project_name=self._project_name, remember=self._project_remember,
            noted=lambda scope, subject, note, chat: self.keeper.noted(scope, subject, note, chat),
            made=lambda chat_id: self.artifact_store.list([chat_id]),
            web_default=lambda: self.config.get()["settings"].get("webSearch") is True
            and self.config.get()["settings"].get("webSearchDefault") is True,
            blocked=lambda: bool(self.screen.active_chat()) or self._diagnosing, changed=self._emit)
        self.toolkit.threads = self.threads
        self.toolkit.no_room = self._no_room
        # Oracle 2.4: folders on this PC the model may work in, the old versions of what it
        # changed there, and the questions it asks before changing a file.
        self.folder_store = folders_mod.FolderStore(self.paths.folders_file, protected=self._own_folders(),
                                                    on_change=self._emit)
        self.folder_history = folders_mod.History(self.paths.folder_history_dir)
        self.folder_asks = folders_mod.Asks()
        self._folder_texts = TextCache()
        self.toolkit.folders = self._folder_kit
        # Oracle 3.3 (oracle.reach): what replies here can use on the person's other machines (their
        # folders, their screen), and the gate through which a paired machine's replies use this
        # machine's folders and screen once that is switched on here.
        self._reach_rev = 0
        self.reach = reach_mod.Reach(
            links=lambda: list(self.cluster.links.values()), asks=self.folder_asks,
            changes_path=self.paths.data_dir / "remote-changes.json", shots_dir=self.screen.shots_dir,
            on_change=self._emit, auto=self.autopilot)
        # Oracle 3.7: commands in this computer's terminal, and the programs left running by them.
        self.commands = commands_mod.Commands(self.paths.code_dir)
        self._reach_gate = reach_mod.ReachGate(
            folders_on=lambda: self.config.get()["settings"].get("shareFolders") is True,
            folder_list=self.folder_store.list, folder_kit=self._kit_for_machine, asks=self.folder_asks,
            undo=self._undo_here, screen=self.screen,
            screen_on=lambda: self.config.get()["settings"].get("shareScreen") is True,
            on_change=self._emit, name=lambda: self.cluster.name(),
            commands_on=self._commands_shared,
            shell_kit=lambda machine: self._shell_kit(owner=machine))
        self.toolkit.reach = self.reach
        self.toolkit.no_commands = self._no_commands
        self.toolkit.machine_name = lambda: self.cluster.name()
        self.toolkit.writes_from = self._writes_from
        # Oracle 2.6: Oracle's own tools (searching earlier chats, the memory, running a program,
        # reminders), the text of chats for searching, and the reminders with what shows them.
        self.chat_texts = chatsearch_mod.ChatTexts(self.chat_store.load_file)
        self.chat_store._add_delete_hook(self.chat_texts.forget)  # (a deleted chat's text leaves the memory)
        self._chat_search_lock = asyncio.Lock()
        self.reminder_store = reminders_mod.ReminderStore(self.paths.reminders_file, changed=self._reminders_changed)
        self._reminder_wake = asyncio.Event()
        self.toolkit.own = self._own_tools
        # Oracle 3.4: live information (oracle.live): the weather, places, the news, the time,
        # routes, money, prices and scores from free services on the internet, and where the user
        # is. Nothing is asked until a reply or the Settings page needs it. In test mode the
        # chats don't get it: the tests never touch the internet.
        self.live = live_mod.Live()
        self.locator = live_mod.Locator(
            self.live.geo, settings=lambda: self.config.get()["settings"], load=self.toolstate.location,
            save=self.toolstate.set_location, on_change=self._emit, country=lambda: self._region())
        # Oracle 3.6: the owner's Google account and Google Maps key (oracle.google). Nothing is asked
        # of Google until the owner signed in or entered a key (Settings → Google).
        self.google = google_mod.GoogleAccount(self.paths.google_file, open_url=google_mod.open_page, changed=self._emit)
        self.google_maps = gmaps_mod.GoogleMaps(self.live.net, self.google.maps_key,
                                                gmaps_mod.Usage(self.google.usage, self.google.save_usage))
        self._google_refs = Refs()
        self._pc_region: Optional[str] = None  # the country this computer is set to; read when first needed
        if not self.testing:
            self.toolkit.live = self._live_tools
            self.toolkit.where = self._where
            self.toolkit.google = self._google_tools
        self.keeper = memkeeper_mod.MemoryKeeper(
            self.memory_store, self.chat_store, self.paths.memory_dir / "keeper.json",
            complete=self._keeper_complete, model=self._keeper_model,
            enabled=lambda: self.config.get()["settings"].get("memory") is True
            and self.config.get()["settings"].get("memoryAuto") is True,
            free=self._keeper_free, project_name=self._project_name, changed=self._memory_changed)
        # Oracle 2.7: lessons. When the PC is quiet, Oracle looks at how the person reacted to its
        # replies (thumbs up or down, retries, corrections) and learns short rules that every reply
        # then follows (Settings → Learning).
        self.lesson_book = lessons_mod.Lessons(
            self.paths.memory_dir / "lessons.json", chats=self.chat_store.list, load=self.chat_store.load_file,
            complete=self._keeper_complete, model=self._keeper_model, free=self._lessons_free,
            mode=lambda: str(self.config.get()["settings"].get("selfImprove") or "auto"), changed=self._emit)
        self.toolkit.lessons = self.lesson_book.prompt_text
        # Oracle 2.2: voice typing (whisper.cpp, started when someone dictates). ORACLE_TEST_WHISPER names
        # tools/mockwhisper.py for the tests (run with this Python).
        mock = os.environ.get("ORACLE_TEST_WHISPER", "").strip()
        self.voice = voice_mod.Voice(
            self.paths.voice_dir, self.paths.temp_dir, settings=lambda: self.config.get()["settings"],
            hardware=lambda: self._hw, changed=self._emit, log_sink=self.voice_log,
            server_command=[sys.executable, mock] if mock else None)
        # Oracle 2.2: Oracle's own voice for voice conversations (Kokoro through sherpa-onnx, in a
        # helper process started when Oracle first speaks). Its lines go to the voice log too.
        self.speech = speech_mod.Speech(
            self.paths.speech_dir, self.paths.temp_dir, settings=lambda: self.config.get()["settings"],
            hardware=lambda: self._hw, changed=self._emit, log_sink=self.voice_log)
        cfg = self.config.get()
        # remote.json remembers the port last shared through Tailscale, so that share is still
        # recognised as Oracle's own after the port changes (--port).
        self.remote = remote_mod.RemoteManager(remote_mod.Tailscale(), cfg["port"],
                                               state_path=self.paths.remote_state)
        # Machines (Oracle 2.9): the user's other machines lend this one their memory, or this
        # one lends its memory to them. See oracle/cluster.py.
        self._rpc_task: Optional[asyncio.Task] = None
        self._rpc_installing: Optional[dict[str, Any]] = None  # {"tag", "progress"} while getting a build
        self._rpc_failed: dict[str, tuple[float, str]] = {}  # tag -> (when, why) for builds that failed
        self._pool_sig = ""  # the --rpc values in presets.ini when it was last written
        self._pooled: set[str] = set()  # models presets.ini lets use the other machines
        self._plans: dict[str, split_mod.Plan] = {}  # ... and which of them each one uses (Oracle 3.1)
        self.cluster = cluster_mod.Cluster(
            self.paths.data_dir / "machines.json", data_dir=self.paths.data_dir, version=__version__,
            hardware=lambda: self._hw,
            engine=cluster_mod.EngineHooks(tag=self._engine_tag, backend=self._engine_backend,
                                           rpc_folder=self._rpc_folder, want_build=self._want_rpc_build,
                                           installing=lambda: dict(self._rpc_installing)
                                           if self._rpc_installing else None,
                                           problem=self._rpc_problem, router=self._own_router,
                                           home=self._home_for_machine, home_forget=self._home_forget,
                                           reach=self._reach_gate.offer, reach_forget=self._reach_forget),
            settings=lambda: self.config.get()["settings"], on_change=self._pool_changed, on_status=self._emit)
        self.cluster.on_reach = self._reach_changed
        self.cluster.on_lost = self._lender_lost
        # Oracle 3.0: the live monitor (oracle/monitor.py), measured only while someone looks.
        self.activity = monitor_mod.Activity()
        self.sampler = monitor_mod.Sampler(lambda: self._hw)
        self.cluster.live = self.live_reading
        # Oracle 2.9: the models on those machines, used from here (oracle.engines), by machine key.
        self._remotes: dict[str, engines_mod.Remote] = {}
        # Oracle 3.13, agents (programs on /v1): requests of theirs each machine is answering for this
        # one now, the lock that lets one at a time choose, and the last ones that moved.
        self._agent_out: dict[str, int] = {}
        self._agent_lock = asyncio.Lock()
        self._agent_log: deque[dict[str, Any]] = deque(maxlen=20)
        # The models this machine loaded on the others (id -> when it asked): only those does it
        # unload there. What that machine's own user loaded is theirs (it may be answering).
        self._remote_mine: dict[str, float] = {}
        # Where the machines this one lends itself to reach its llama-server (only what they need).
        self._gate = RouterGate(self.upstream, check_load=self._prepare_load_for_machine)
        # Oracle 3.0, one set of chats on every machine (oracle.sync, docs/dev/SYNC.md): the gate
        # through which the machines that show this one's chats reach its API, and the part that
        # shows another machine's chats here (and moves this one's own there).
        self._home_gate = HomeGate(lambda: self.gateway.port if self.gateway is not None else 0,
                                   sharing=lambda: self.config.get()["settings"].get("shareChats") is True)
        self._home_locks: dict[str, asyncio.Lock] = {}
        self.sync = sync_mod.HomeSync(
            links=lambda: self.cluster.links, settings=lambda: self.config.get()["settings"], changed=self._emit,
            machine_id=lambda: self.cluster.store.id,
            mover=sync_mod.Mover(chats=self.chat_store, projects=self.project_store, memory=self.memory_store,
                                 reminders=self.reminder_store, busy=self._busy_for_moving,
                                 machine_id=lambda: self.cluster.store.id, machine_name=self.cluster.name,
                                 folder=self.paths.data_dir / "sync"))
        # Oracle 3.5 (oracle.sharedfolder): one shared folder on every machine. The home keeps the
        # main copy; a machine that shows the home's chats keeps its own copy in step with it.
        self._shared_folder: Optional[shared_mod.Folder] = None
        self._shared_seen: dict[str, float] = {}  # machine (device) name -> when it last compared its copy
        self._shared_stats: tuple[float, dict[str, Any]] = (0.0, {})
        self.mirror = shared_mod.Mirror(
            folder=self._shared, link=self.sync.link, session=self.sync.session,
            state_path=self.paths.data_dir / "shared" / "state.json", machine=self.cluster.name, changed=self._emit)
        self.chat_store.on_change = self._emit
        self.project_store.on_list_change = self._emit
        self.gateway = None  # created in start()

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        from oracle.gateway import Gateway

        self.loop = asyncio.get_running_loop()
        cfg = self.config.get()
        web_dir = Path(__file__).with_name("web")
        self.gateway = Gateway(self, port=cfg["port"], classic_port=cfg["classicPort"],
                               devices_path=self.paths.devices, web_dir=web_dir, version=__version__)
        await self.gateway.start()  # first: the window can open right away
        log.info("Oracle %s listening on %s", __version__, self.gateway.local_url())
        if procutil.redirection_guard():
            log.warning("Windows' RedirectionGuard is on for Oracle (it came from the Setup that opened Oracle "
                        "again after an update): llama.cpp can't open folder links (junctions) made without "
                        "admin rights until Oracle is quit and opened again")

        self._sync_start_at_login()
        self._refresh_engine_status()
        self._spawn(self._detect_hardware())
        self._spawn(asyncio.to_thread(riskcheck.sweep))  # what a killed Oracle left in the temporary folder
        self._booting = self._engine_present
        self._spawn(self._boot_server())
        self._spawn(self._rescan_loop_once())
        # Also when "off": removes a Tailscale share a crash may have left behind.
        self._spawn(self._apply_remote(cfg["settings"]["remoteMode"], quiet=True))
        self._spawn(self._remote_watch_loop())
        self._spawn(self._update_check_loop())
        self._spawn(self._folder_history_loop())
        self._spawn(self._reminder_loop())
        try:
            self.updater.startup()  # did an update that was being installed arrive?
        except Exception:  # noqa: BLE001
            log.exception("reading the update state failed")
        if not os.environ.get(selfupdate.DISABLE_ENV):  # (also llama.cpp's automatic updates)
            self._spawn(self._app_update_loop())
            self._spawn(self._engine_update_loop())
        try:
            await self.project_store.start()  # files left waiting at the last exit are read now
        except Exception:  # noqa: BLE001 - Projects still open; reading starts with the next upload
            log.exception("starting to read project files failed")
        self._spawn(self._screen_loop())  # screenshots past their days go now and once a day
        self.threads.start()  # threads that were at work when Oracle was closed go on
        self.keeper.start()
        self.lesson_book.start()
        try:
            await self._gate.start()
        except Exception:  # noqa: BLE001 - the other machines can still lend memory to this one
            log.exception("starting the gate for the other machines failed")
        try:
            await self._home_gate.start()
        except Exception:  # noqa: BLE001 - the other machines just can't show this one's chats
            log.exception("starting the gate for the chats failed")
        try:
            await self._reach_gate.start()
        except Exception:  # noqa: BLE001 - the other machines just can't use this one's folders and screen
            log.exception("starting the gate for folders and the screen failed")
        try:
            await self.cluster.start()
        except Exception:  # noqa: BLE001 - everything else works without the other machines
            log.exception("starting the machines feature failed")
        self._spawn(self.cluster.refresh_addresses())
        self.sync.start()
        try:
            await asyncio.to_thread(self._shared_setup)
        except Exception:  # noqa: BLE001 - everything else works without the shared folder
            log.exception("setting up the shared folder failed")
        self.mirror.start()
        self._emit()

    async def stop(self) -> None:
        self._stopping = True  # from now on _spawn() starts no new work
        self._find_cancel.set()  # a search for models ends its thread at the next folder
        self.screen.stop("quit")  # first: no more input, before anything else is taken down
        await self._cancel_background(STOP_TASKS_SECONDS)
        for part in (self.threads, self.keeper, self.lesson_book):  # before the chats: nothing new is sent
            try:
                await asyncio.wait_for(part.close(), 5)
            except Exception:  # noqa: BLE001
                log.exception("stopping a background helper failed")
        try:
            await asyncio.wait_for(self.chat_manager.shutdown(), 5)
        except Exception:  # noqa: BLE001
            log.exception("saving chats on exit failed")
        try:  # a file being read is read again at the next start
            await asyncio.wait_for(self.project_store.shutdown(), 5)
        except Exception:  # noqa: BLE001
            log.exception("stopping the reading of project files failed")
        try:
            await asyncio.wait_for(self.voice.close(), 15)
        except Exception:  # noqa: BLE001
            log.exception("stopping voice typing failed")
        try:
            await asyncio.wait_for(self.speech.close(), 15)
        except Exception:  # noqa: BLE001
            log.exception("stopping Oracle's voice failed")
        try:
            await asyncio.wait_for(self.commands.close(), 12)
        except Exception:  # noqa: BLE001
            log.exception("stopping the programs a model started failed")
        stopped = await self._stop_supervisor(None)
        self.caps.forget_all()  # (ends a question to llama.cpp that may still be under way)
        if self.toolkit is not None:
            try:
                await asyncio.wait_for(self.toolkit.close(), 5)
            except Exception:  # noqa: BLE001
                log.debug("closing the web search connections failed", exc_info=True)
        for part in (self.locator, self.live, self.google):
            try:
                await asyncio.wait_for(part.close(), 5)
            except Exception:  # noqa: BLE001
                log.debug("closing the live information connections failed", exc_info=True)
        try:
            await asyncio.wait_for(self.remote.close(), 5)
        except Exception:  # noqa: BLE001
            log.debug("closing remote access helper failed", exc_info=True)
        if self.gateway:
            await self.gateway.stop()
        # Anything started meanwhile (a request that was still coming in, the tray icon) was
        # cancelled by _spawn(): wait for it too, and stop a llama.cpp a request had already
        # begun to start again.
        await self._cancel_background(STOP_TASKS_SECONDS)
        await self._stop_supervisor(stopped)
        try:
            await asyncio.wait_for(self.mirror.close(), 5)
            await asyncio.wait_for(self.sync.close(), 5)
        except Exception:  # noqa: BLE001
            log.exception("stopping the sync of chats failed")
        try:
            await asyncio.wait_for(self._home_gate.stop(), 5)
        except Exception:  # noqa: BLE001
            log.exception("stopping the gate for the chats failed")
        try:
            self.reach.stop()
            await asyncio.wait_for(self._reach_gate.stop(), 8)
            await asyncio.wait_for(self.reach.close(), 5)
        except Exception:  # noqa: BLE001
            log.exception("stopping the gate for folders and the screen failed")
        try:
            await asyncio.wait_for(self.cluster.stop(), 10)
        except Exception:  # noqa: BLE001
            log.exception("stopping the machines feature failed")
        try:
            await asyncio.wait_for(self._gate.stop(), 5)
        except Exception:  # noqa: BLE001
            log.debug("stopping the gate for the other machines failed", exc_info=True)
        if self._emit_handle is not None:
            self._emit_handle.cancel()
            self._emit_handle = None

    async def _stop_supervisor(self, already: Optional[llamasrv.Supervisor]) -> Optional[llamasrv.Supervisor]:
        """Stop llama-server unless ``already`` is the one running; returns the one stopped."""
        sup = self.supervisor
        if sup is None or sup is already:
            return already
        try:
            await asyncio.wait_for(sup.stop(), 15)
        except Exception:  # noqa: BLE001
            log.exception("stopping llama-server failed")
        return sup

    async def _cancel_background(self, timeout: float) -> None:
        """Cancel the background tasks and wait, at most ``timeout`` seconds, until they have
        ended (including tasks they start while ending)."""
        deadline = time.monotonic() + timeout
        while True:
            tasks = [t for t in (*self._tasks, self._events_task) if t is not None and not t.done()]
            self._events_task = None
            if not tasks:
                return
            for t in tasks:
                t.cancel()
            left = deadline - time.monotonic()
            pending = set(tasks)
            if left > 0:
                _done, pending = await asyncio.wait(tasks, timeout=left)
            if pending:
                log.warning("%d background task(s) didn't stop in time", len(pending))
                return

    def quit(self) -> None:
        """Ask Oracle to stop. Safe from any thread and at any time, also after it has stopped."""
        loop = self.loop
        if loop is None:
            self.quit_event.set()
            return
        if loop.is_closed():
            return  # already stopped
        try:
            loop.call_soon_threadsafe(self.quit_event.set)
        except RuntimeError:  # the loop closed in this instant
            pass

    def call_soon(self, fn: Callable[..., Any], *args: Any) -> None:
        """Run fn on the event loop from any thread (used by the tray)."""
        if self.loop is None:
            return

        def runner() -> None:
            res = fn(*args)
            if asyncio.iscoroutine(res):
                self._spawn(res)

        self.loop.call_soon_threadsafe(runner)

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.ensure_future(coro)
        self._tasks.append(task)
        task.add_done_callback(self._task_done)
        if self._stopping:
            task.cancel()  # Oracle is quitting: the task ends before it starts
        return task

    def _task_done(self, task: asyncio.Task) -> None:
        try:
            self._tasks.remove(task)
        except ValueError:
            pass
        if not task.cancelled() and task.exception() is not None:
            exc = task.exception()
            log.error("background task failed: %r", exc, exc_info=exc)

    # ------------------------------------------------------------------
    # status
    # ------------------------------------------------------------------

    def _has_models(self, cfg: dict) -> bool:
        """Lasting facts only (not whether llama.cpp is running right now): models in the folders,
        a model picked before, or models Oracle downloaded."""
        if self._local or cfg["lastModelId"] or cfg.get("downloaded"):
            return True
        return any(_is_download_id(mid) and rm.status not in ("downloading", "incomplete")
                   for mid, rm in self._router_models.items())

    def status(self) -> Status:
        cfg = self.config.get()
        engine_ready = self._engine_present or self._engine_status.get("state") == "ready"
        has_models = self._has_models(cfg)
        out: Status = {
            "app": {"name": APP_NAME, "version": __version__, "os": sys.platform},
            "engine": dict(self._engine_status),
            "server": dict(self._server_status),
            "model": self._current_model_status(cfg),
            "downloads": [dict(d) for d in self._downloads.values()],
            "remote": dict(self._remote_status),
            "hardware": {"text": hardware_mod.summary(self._hw) if self._hw else "Checking your PC…"},
            "firstRun": not (engine_ready and has_models),
            "features": self._features(),
            "screen": self._screen_status(cfg),
            "memory": {"version": self._memory_rev, "learning": self.keeper.learning},
            "lessons": {"version": self.lesson_book.version, "reviewing": self.lesson_book.reviewing},
            # (Oracle 3.3: ... or the folders the other machines offer do)
            "workFolders": {"version": self.folder_store.version + self._reach_rev},
            # Oracle 3.3: the paired machines and what each lets this one use, and the chats
            # switched on for another machine's screen ("screens") or using one now ("running").
            "reach": {"machines": self.reach.machines(), "screens": self.reach.armed_all(),
                      "running": self.reach.active(), "noCommands": self._no_commands()},
            "reminders": {"version": self.reminder_store.version, "unseen": len(self.reminder_store.unseen())},
            "approvals": self.autopilot.status(),
            "threads": self.threads.status(),
            "voice": self.voice.status(),
            "speech": self.speech.status(),
            "appUpdate": self.updater.status(cfg["settings"].get("appUpdates", "auto")),
            "machines": self.cluster.summary(),
            # Oracle 3.0: changes whenever the list of chats or projects does (every page asks again)
            "chats": {"version": self.chat_store.version + self.project_store.changes},
        }
        # Oracle 3.0: while this machine shows another one's chats, what is about the chats is
        # that machine's (oracle.sync.merge_status); Status.sync says how it is going.
        sync = self.sync.view()
        sync["sharing"] = self._sharing_with()
        link = self.sync.link()
        return sync_mod.merge_status(out, self.sync.home_status if link is not None else None, sync)  # type: ignore[return-value]

    def _features(self) -> list[str]:
        """Status.features: the parts of the toolkit this Oracle really has. Clients show
        Projects, the tools menu and the screen-control banner only for a name listed here."""
        parts = (("tools", self.toolkit), ("projects", self.project_store), ("screen", self.screen))
        return [name for name, part in parts if part is not None] + [
            "effort", "queue", "artifacts", "memory", "threads", "appUpdate", "voice", "talk", "messages", "council",
            "context", "folders", "ownTools", "lessons", "monitor", "reach", "live", "google", "approvals", "commands",
            "branch", "temporary", "speed", "separateSearch",
            "screenAnywhere"]  # (Oracle 3.12: a reply in any chat uses the screen when it is asked to)

    # -- screen control: the parts the status and the toolkit read --------------------------

    def _screen_status(self, cfg: dict) -> dict:
        """Status.screen as the PC sees it (the gateway takes typed text out for other readers),
        with ``armed``: the chats switched on for screen control right now; ``checkMessage``: the
        sentence of the last "Check this PC"; ``test``: the loaded model's "Test this model"
        sentence and seconds per step (absent when it wasn't tested)."""
        mid = cfg["lastModelId"]
        key = self._screen_key(mid) if mid else ""
        out = self.screen.state(for_pc=True, model_key=key)
        armed = sorted(cid for cid in self._armed_seen if self.screen.armed(cid))
        self._armed_seen.intersection_update(armed)
        out["armed"] = armed
        try:
            check = self.toolstate.screen_check() or {}
            result = self.screen.model_result(key) if key else None
        except Exception:  # noqa: BLE001 - only what Settings shows under its buttons
            check, result = {}, None
        out["checkMessage"] = check.get("message") if isinstance(check.get("message"), str) else ""
        if isinstance(result, dict):
            seconds = result.get("secondsPerAnswer")
            out["test"] = {"message": result.get("message") if isinstance(result.get("message"), str) else "",
                           "secondsPerStep": round(seconds) if isinstance(seconds, (int, float)) else 0}
        return out

    def _screen_key(self, mid: str) -> str:
        """The key a model's pointing test is kept under: its id and its projector file."""
        projector = next((m.mmproj for m in self._local if m.id == mid and m.mmproj), None)
        return screen_mod.model_key(mid, projector)

    def _screen_names(self) -> list[str]:
        """This PC's names on Tailscale (rule 13: never typed by screen control)."""
        url = self._remote_status.get("url") or ""
        try:
            host = urlsplit(str(url)).hostname or ""
        except ValueError:
            host = ""
        return [n for n in dict.fromkeys((host, host.split(".")[0])) if n and n not in ("127.0.0.1", "localhost")]

    def _screen_ports(self) -> list[int]:
        """Oracle's own ports (rule 8: a window showing one of them is Oracle's)."""
        cfg = self.config.get()
        ports = [cfg.get("port"), cfg.get("classicPort"), getattr(self.gateway, "port", None)]
        return sorted({p for p in ports if isinstance(p, int) and not isinstance(p, bool) and p > 0})

    def _screen_stop(self, chat_id: str, notice: str) -> None:
        """The person stopped a screen run on the PC (Esc, a corner, the bar, the tray): the
        reply stops like any stopped reply, with the run's notice."""
        self.chat_manager.stop_soon(chat_id, notice)

    def _screen_owed(self, chat_id: str) -> str:
        return self._owed.pop(chat_id, "")

    def _owe_notice(self, chat_id: str) -> None:
        """A message from another device goes to a chat switched on for screen control: its
        reply says that screen control was skipped (the chat is switched off by the write)."""
        if self.screen.armed(chat_id):
            self._owed[chat_id] = screen_mod.SKIPPED_NOTICE.format(reason=screen_mod.SKIP_NOT_PC)

    def _sampling_changed(self, mid: str) -> bool:
        own = self.config.get()["models"].get(mid, {})
        return any(key in own for key in ("temperature", "topP", "topK"))

    def _arm(self, chat_id: str) -> None:
        self.screen.arm(chat_id)
        self._armed_seen.add(chat_id)

    async def _screen_loop(self) -> None:
        """Screenshots past their keep-days go at start and once a day; a chat whose 30 minutes
        are over is shown as switched off."""
        purged = -math.inf
        while True:
            if time.monotonic() - purged >= SCREEN_PURGE_SECONDS:
                purged = time.monotonic()
                try:
                    await asyncio.to_thread(self.screen.purge)
                except Exception:  # noqa: BLE001 - tried again tomorrow
                    log.exception("removing old screenshots failed")
            before = set(self._armed_seen)
            if before and {cid for cid in before if self.screen.armed(cid)} != before:
                self._emit()
            await asyncio.sleep(SCREEN_TICK_SECONDS)

    def subscribe(self) -> _Subscription:
        sub = _Subscription(self)
        self._subs.add(sub)
        return sub

    def _emit(self) -> None:
        """Push a fresh status to subscribers (coalesced to at most every 100 ms)."""
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not None and (self.loop is None or running is self.loop):
            self._track_models()  # (every change of a model's state comes through here)
        if self.loop is None:
            return
        if self._emit_handle is not None:
            return

        def fire() -> None:
            self._emit_handle = None
            st = self.status()
            for sub in list(self._subs):
                sub.push(st)
            self._update_tray(st)

        if running is self.loop:
            self._emit_handle = self.loop.call_later(0.1, fire)
        else:
            self.loop.call_soon_threadsafe(self._emit)

    def _track_models(self) -> None:
        """Follow the models' states for the capability cache: a model that has just become
        "loaded" (also after sleeping: --fit may give it another context size) is asked again
        what it can do, and one that is no longer loaded or sleeping is forgotten."""
        now = {mid: rm.status for mid, rm in self._router_models.items()}
        seen = self._seen_states
        for mid, status in now.items():
            before = seen.get(mid)
            if status == "loaded" and before != "loaded":
                self.caps.loaded(mid)
            elif status not in ("loaded", "sleeping") and before in ("loaded", "sleeping"):
                self.caps.dropped(mid)
        for mid, before in seen.items():
            if mid not in now and before in ("loaded", "sleeping"):
                self.caps.dropped(mid)
        self._seen_states = now

    def _control_tags(self, model_id: str) -> tuple[str, ...]:
        caps = self.caps.get(model_id)
        return caps.control_tags if caps is not None else ()

    async def _count_tokens(self, model_id: str, text: str) -> Optional[int]:
        """How many tokens ``text`` is for that model (project files and instructions), through
        llama.cpp's ``/tokenize``. Only for a model whose process runs: None for any other
        (asking would load it). The callers ask only while the model is awake or a reply runs,
        because a count would wake a sleeping model (design 5.3)."""
        rm = self._router_models.get(model_id)
        client = self._router_client()
        if client is None or rm is None or rm.status not in ("loaded", "sleeping"):
            return None
        tokens = await client.tokenize(model_id, text, parse_special=False)
        return len(tokens) if tokens is not None else None

    def device_label(self, device_id: str) -> str:
        """A paired device's name for people ("another device" when not known)."""
        return self._device_name(device_id) or "another device"

    def _device_name(self, device_id: str) -> str:
        """The name a paired device was given ("" when not known)."""
        auth = getattr(self.gateway, "auth", None)
        devices = getattr(auth, "devices", None)
        if devices is None or not device_id:
            return ""
        try:
            device = devices.public(device_id)
        except Exception:  # noqa: BLE001
            return ""
        return str(device.get("name") or "") if device else ""

    def _update_tray(self, st: Status) -> None:
        if not self.tray:
            return
        try:
            m = st["model"]
            text = f"{APP_NAME}"
            if m.get("name"):
                state = {"loaded": "ready", "loading": f"loading {int(100 * m.get('progress', 0))}%"}.get(
                    m.get("state", ""), m.get("state", ""))
                text += f" · {m['name']} ({state})" if state else f" · {m['name']}"
            self.tray.set_status(text[:120])
            current = self.config.get()["lastModelId"]
            items = [(mid, name, mid == current) for mid, name in self._model_names()]
            self.tray.set_models(items)
            if hasattr(self.tray, "set_screen_active"):  # the active icon and "Stop screen control"
                self.tray.set_screen_active(bool((st.get("screen") or {}).get("active")))
        except Exception:  # noqa: BLE001
            log.exception("tray update failed")

    def _current_model(self) -> tuple[str, str]:
        mid = self.config.get()["lastModelId"]
        return mid, self._model_name(mid) if mid else ""

    def _current_model_status(self, cfg: dict) -> dict:
        mid = cfg["lastModelId"]
        if not mid:
            return {}
        out = {"id": mid, "name": self._model_name(mid)}
        rm = self._router_models.get(mid)
        state = "unloaded"
        if rm:
            state = _router_state(rm)
            if state == "loading":
                out["progress"] = round(rm.load_progress, 3)
            if rm.failed:
                reason = self._load_reason(mid)
                out["message"] = f"The model couldn't be loaded. {reason}" if reason else (
                    "The model stopped while loading. It may need more memory than your PC has free, "
                    "or the file may be damaged. Try a smaller model or see Settings → Logs.")
            loan = self._lost_loans.get(mid)
            if loan is not None and state != "loaded":
                out["message"] = loan.text(out["name"], loading=state == "loading")
        out["state"] = state
        out["vision"] = self._model_vision(mid)
        caps = self.caps.get(mid) if state in ("loaded", "sleeping") else None
        if caps is not None:
            out["tools"] = caps.tools
            if caps.n_ctx > 0:
                out["contextSize"] = caps.n_ctx
        # (the Context button in the message box: what was chosen, and the most the model takes)
        out["contextSetting"] = _context_setting(cfg["models"].get(mid, {}))
        cmax = self._context_max(mid)
        if cmax > 0:
            out["contextMax"] = cmax
        thinking = self._known_thinking(mid)
        if thinking is not None:  # (the picker in the message box; from the last load when not loaded now)
            out["thinking"] = thinking.thinking is True
            out["effort"] = llamasrv.effort_choices(thinking)
        return out

    def _known_thinking(self, model_id: str) -> Optional[llamasrv.ModelCaps]:
        """What the model said about itself while it is loaded, else the last time it was loaded;
        None when that is not known (never loaded, or no template text to tell)."""
        caps = self.caps.get(model_id)
        if caps is None:
            saved = self.toolstate.caps(model_id)
            caps = llamasrv.ModelCaps.from_dict(saved) if isinstance(saved, dict) else None
        return caps if caps is not None and caps.thinking is not None else None

    async def _effort(self, model_id: str, level: str) -> Optional[tuple[dict, list[str]]]:
        """ChatManager's ``effort``: the request fields of a reply at this thinking level and the
        levels the model offers, or None when it has no thinking control (llamasrv.effort_fields).
        Asked of the model itself when it is loaded and not known yet."""
        caps = self.caps.get(model_id)
        if caps is None:
            with contextlib.suppress(Exception):
                caps = await asyncio.wait_for(self.caps.current(model_id), 5)
        fields = llamasrv.effort_fields(level, caps)
        if fields is None:
            return None
        return fields, llamasrv.effort_choices(caps)

    # ------------------------------------------------------------------
    # hardware + engine
    # ------------------------------------------------------------------

    async def hardware(self) -> Hardware:
        if not self._hw:
            await self._detect_hardware()
        return dict(self._hw)  # type: ignore[return-value]

    async def _detect_hardware(self) -> None:
        try:
            hw = await hardware_mod.detect()
        except Exception:  # noqa: BLE001
            log.exception("hardware detection failed")
            return
        self._hw = hw
        try:
            hardware_mod.save_cache(self.paths.hardware, hw)
        except OSError:
            pass
        self._emit()
        # The CPU "Auto" context depends on the RAM size. Apply a change now unless a model is in
        # use (llama.cpp reloads a running model whose settings changed); the next model list
        # reload or restart picks it up otherwise.
        changed = await asyncio.to_thread(self._write_presets)
        sup = self.supervisor
        busy = any(rm.status in ("loading", "loaded", "sleeping") for rm in self._router_models.values())
        if changed and not busy and sup and sup.state == "running" and sup.client:
            await self._refresh_router_models(reload=True)

    def _server_path(self) -> Optional[str]:
        if self._server_path_override:
            return self._server_path_override
        cfg = self.config.get()
        s = cfg["settings"]
        self._custom_engine_missing = ""
        if s["engineBackend"] == "custom" and s.get("enginePath"):
            custom = models_mod.clean_folder(s["enginePath"])
            if os.path.isfile(custom):
                return custom
            # The program the user chose is gone: fall back to Oracle's own llama.cpp, if any.
            self._custom_engine_missing = custom
        p = cfg["engine"].get("serverPath")
        if p and os.path.isfile(p):
            return p
        installed = self.installer.list_installed()
        if installed:
            inst = installed[0]
            # (A note about the build that was there before doesn't describe this one.)
            self.config.update(lambda c: c["engine"].update(
                tag=inst.tag, backend=inst.backend, serverPath=str(inst.server_path), note=""))
            return str(inst.server_path)
        return None

    def _refresh_engine_status(self) -> None:
        path = self._server_path()
        self._engine_present = path is not None
        if self._engine_status.get("state") == "installing":
            self._emit()
            return
        cfg = self.config.get()
        if not path:
            msg = "llama.cpp (the engine that runs AI models) isn't installed yet."
            if self._custom_engine_missing:
                msg = (f"The llama-server program you chose ({self._custom_engine_missing}) isn't there any "
                       "more. Choose it again in Settings → llama.cpp, or install llama.cpp.")
            self._engine_status = {"state": "missing", "message": msg}
        else:
            st: dict[str, Any] = {"state": "ready", "path": path,
                                  "version": cfg["engine"].get("tag", ""),
                                  "backend": cfg["engine"].get("backend", "")}
            if self._server_path_override:
                st["backend"] = "custom"
            if self._custom_engine_missing:
                st["message"] = (f"The llama-server program you chose ({self._custom_engine_missing}) isn't there "
                                 "any more, so Oracle uses its own llama.cpp.")
            # Why the install used another build than planned (e.g. Vulkan because the CUDA build
            # couldn't use the graphics card): only about Oracle's own llama.cpp, not one chosen by hand.
            note = cfg["engine"].get("note")
            if note and isinstance(note, str) and "message" not in st and path == cfg["engine"].get("serverPath"):
                st["message"] = note
            latest = cfg["engine"].get("latest", "")
            if latest and st["version"] and _tag_num(latest) > _tag_num(st["version"]):
                st["updateAvailable"] = latest
            self._engine_status = st
        self._emit()

    # -- voice typing (Oracle 2.2) ------------------------------------------------------------

    async def install_voice(self) -> None:
        self.voice.install()

    async def cancel_voice_install(self) -> None:
        await self.voice.cancel_install()

    async def remove_voice(self) -> None:
        await self.voice.remove()

    async def dictation_open(self, owner: str) -> dict:
        return self.voice.open(owner)

    async def dictation_audio(self, dictation_id: str, owner: str, seq: int, pcm: bytes, *,
                              final: bool = False) -> dict:
        return await self.voice.add_audio(dictation_id, owner, seq, pcm, final=final)

    async def dictation_cancel(self, dictation_id: str, owner: str) -> None:
        self.voice.cancel(dictation_id, owner)

    # -- voice conversations (Oracle 2.2): Oracle's voice ------------------------------------

    async def install_speech(self, language: str = "") -> None:
        self.speech.install(language)

    async def cancel_speech_install(self) -> None:
        await self.speech.cancel_install()

    async def remove_speech(self) -> None:
        await self.speech.remove()

    async def speak(self, text: str, *, voice: str = "", language: str = "", speed: str = "") -> bytes:
        return await self.speech.speak(text, voice=voice, language=language, speed=speed)

    async def warm_speech(self) -> None:
        await self.speech.warm()

    async def engine(self) -> EngineInfo:
        cfg = self.config.get()
        path = self._server_path()
        devices: list[str] = []
        if path:
            cached = self._devices_cache
            if cached and cached[0] == path and time.monotonic() - cached[1] < 600:
                devices = cached[2]
            else:
                try:
                    devices = await engine_mod.list_devices(Path(path))
                except Exception:  # noqa: BLE001
                    devices = []
                self._devices_cache = (path, time.monotonic(), devices)
        return {
            "status": dict(self._engine_status),
            "latest": cfg["engine"].get("latest", ""),
            "backends": engine_mod.backends_for(self._hw) if self._hw else ["cpu"],
            "installed": [f"{i.tag}-{i.backend}" for i in self.installer.list_installed()],
            "devices": devices,
            "vcRuntimeOk": engine_mod.vc_runtime_ok(),
            "classicUrl": self.gateway.classic_url() if self.gateway and self.gateway.classic_running else "",
        }

    async def install_engine(self, backend: str = "auto") -> None:
        if self._install_task and not self._install_task.done():
            raise UserError("llama.cpp is already being installed. Please wait for it to finish.", 409)
        backend = (backend or "auto").lower()
        if backend not in ("auto", "cuda", "vulkan", "cpu", "hip", "sycl"):
            raise UserError("Unknown llama.cpp build type.")
        self._engine_status = {"state": "installing", "progress": 0.0,
                               "message": "Looking for the newest llama.cpp…"}
        self._emit()
        self._install_task = self._spawn(self._install(backend))

    async def _install(self, backend: str, rel: Optional[engine_mod.Release] = None, *, auto: bool = False) -> None:
        """Install llama.cpp ``rel`` (None: the newest) as build type ``backend``, then start it.

        ``auto``: an automatic update (_engine_update_round). The model in use is loaded again only if
        one was loaded (and doesn't use other machines, which first get the same build), a problem
        is only logged, and a build that doesn't start is replaced by the one from before."""
        before = dict(self.config.get()["engine"])
        mid = self.config.get()["lastModelId"]
        in_use = any(rm.status in ("loading", "loaded", "sleeping") for rm in self._router_models.values())
        load_again = (in_use and mid not in self._pooled) if auto else True
        try:
            if not self._hw:
                await self._detect_hardware()
            if rel is None:
                rel = await self.installer.latest()
            got = rel

            def progress(done: int, total: int, msg: str) -> None:
                self._engine_status = {"state": "installing",
                                       "progress": (done / total) if total else 0.0, "message": msg}
                self._emit()

            inst = await self.installer.install(rel, backend, self._hw, progress)
            if auto and _tag_num(inst.tag) <= _tag_num(str(before.get("tag") or "")):
                # (The chosen release had no build of this type, and the older ones aren't newer.)
                log.info("no newer llama.cpp build of this type than %s yet", before.get("tag"))
                self._engine_status = {}
                self._refresh_engine_status()
                return
            if auto and not self._nothing_going_on():
                # Oracle got busy while it downloaded: switch (which restarts llama.cpp) another time.
                # The build stays in its folder, so the next try doesn't download it again.
                log.info("llama.cpp %s is ready; Oracle switches to it when it has nothing to do", inst.tag)
                self._engine_next_try(ENGINE_BUSY_RETRY_SECONDS)
                self._engine_status = {}
                self._refresh_engine_status()
                return

            def save(c: dict) -> None:
                e = c["engine"]
                # note: why another build than planned was installed ("" clears an older one).
                e.update(tag=inst.tag, backend=inst.backend, serverPath=str(inst.server_path),
                         installedAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), note=inst.note,
                         autoFailed="", autoNextTry=0.0)
                if _tag_num(got.tag) > _tag_num(e.get("latest", "")):
                    e["latest"] = got.tag  # (an automatic update may install a build a day older than the newest)
                if not auto:
                    e["choice"] = backend
                s = c["settings"]
                if s["engineBackend"] == "custom" and not os.path.isfile(models_mod.clean_folder(s["enginePath"])):
                    s["engineBackend"] = "auto"  # the program chosen earlier is gone: use the new install

            self.config.update(save)
            self._engine_status = {}  # let refresh recompute details
            self._refresh_engine_status()
            keep = [*self._rpc_folders(), *([before["serverPath"]] if auto and before.get("serverPath") else [])]
            try:
                await asyncio.to_thread(self.installer.prune, 2, protect=keep)
            except Exception:  # noqa: BLE001
                log.warning("could not remove old llama.cpp builds", exc_info=True)
            await self._until_model_free()  # (the new llama.cpp starts once no reply is using the old one)
            await self._restart_server(load_last=load_again, patient=not auto)
            if auto and not self._stopping:
                if self._server_running():
                    log.info("llama.cpp %s was installed by itself and runs", inst.tag)
                else:
                    await self._engine_go_back(before, inst, load_last=load_again)
        except UserError as e:
            if auto:
                log.info("the automatic llama.cpp update didn't finish: %s", e.message)
                self._engine_status = {}
                self._refresh_engine_status()
            else:
                self._install_failed(e.message)
        except Exception:  # noqa: BLE001
            log.exception("llama.cpp install failed")
            if auto:
                self._engine_status = {}
                self._refresh_engine_status()
            else:
                self._install_failed("Installing llama.cpp failed. Check your internet connection and try again. "
                                     "Details are in Settings → Logs.")

    def _server_running(self) -> bool:
        sup = self.supervisor
        return sup is not None and sup.state == "running"

    async def _engine_go_back(self, before: dict[str, Any], failed: engine_mod.Installed, *, load_last: bool) -> None:
        """An automatic update installed a llama.cpp that doesn't start on this computer: use the build
        from before again, don't install this one automatically again, and wait a week to try a newer one."""
        prev = str(before.get("serverPath") or "")
        if not prev or not await asyncio.to_thread(os.path.isfile, prev):
            log.warning("llama.cpp %s didn't start after an automatic update, and the build from before is gone",
                        failed.tag)
            self.config.update(lambda c: c["engine"].update(autoFailed=failed.tag))
            self._engine_next_try(ENGINE_UPDATE_EVERY)
            return
        old = str(before.get("tag") or "")
        log.warning("llama.cpp %s didn't start after an automatic update: going back to %s", failed.tag, old)
        note = (f"Oracle updated llama.cpp to {failed.tag} by itself, but it didn't start on this computer, so "
                f"Oracle went back to {old or 'the build from before'}. It tries a newer one in a week.")
        self.config.update(lambda c: c["engine"].update(
            tag=old, backend=str(before.get("backend") or ""), serverPath=prev,
            installedAt=str(before.get("installedAt") or ""), note=note, autoFailed=failed.tag))
        self._engine_next_try(ENGINE_UPDATE_EVERY)
        self._engine_status = {}
        self._refresh_engine_status()
        await self._restart_server(load_last=load_last)
        try:
            await asyncio.to_thread(self.installer.remove, failed.tag, failed.backend,
                                    protect=[*self._rpc_folders(), prev])
        except Exception:  # noqa: BLE001
            log.warning("could not remove llama.cpp %s", failed.tag, exc_info=True)

    def _install_failed(self, message: str) -> None:
        """After a failed install or update: an older llama.cpp that is still there keeps
        working (state "ready", with the problem in ``message``); otherwise state "error"."""
        self._engine_status = {}
        self._refresh_engine_status()
        if self._engine_status.get("state") == "ready":
            self._engine_status["message"] = f"{message} The llama.cpp that was already installed keeps working."
        else:
            self._engine_status = {"state": "error", "message": message}
        self._emit()

    async def _update_check_loop(self) -> None:
        while True:
            cfg = self.config.get()
            due = time.time() - float(cfg["engine"].get("lastUpdateCheck") or 0) > UPDATE_CHECK_INTERVAL
            if cfg["settings"]["checkUpdates"] and due and self._engine_status.get("state") == "ready" \
                    and not self._server_path_override:
                try:
                    rel = await self.installer.latest()
                    tag = rel.tag
                    self.config.update(lambda c, tag=tag: c["engine"].update(latest=tag, lastUpdateCheck=time.time()))
                    self._refresh_engine_status()
                except Exception:  # noqa: BLE001
                    log.info("update check failed", exc_info=True)
            await asyncio.sleep(3600)

    async def _engine_update_loop(self) -> None:
        await asyncio.sleep(APP_UPDATE_FIRST_CHECK)
        while True:
            try:
                await self._engine_update_round()
            except Exception:  # noqa: BLE001 - one bad round must not end the updates for good
                log.exception("the llama.cpp update round failed")
            await asyncio.sleep(APP_UPDATE_TICK)

    def _engine_update_due(self, now: float) -> bool:
        """Is it time for llama.cpp to update itself (once Oracle is quiet)? See ENGINE_UPDATE_EVERY.
        Only a llama.cpp Oracle installed updates itself, not one chosen by hand."""
        cfg = self.config.get()
        s, e = cfg["settings"], cfg["engine"]
        if not (s["checkUpdates"] and s["engineAutoUpdate"]) or s["engineBackend"] == "custom":
            return False
        if self._server_path_override or self._engine_status.get("state") != "ready":
            return False
        if self._install_task is not None and not self._install_task.done():
            return False
        if not e["tag"] or not e["serverPath"] or self._server_path() != e["serverPath"]:
            return False
        if _tag_num(e["latest"]) <= _tag_num(e["tag"]):
            return False  # the daily check knows nothing newer
        if now - engine_mod.iso_seconds(e["installedAt"]) < ENGINE_UPDATE_EVERY:
            return False
        # (A next try more than a week away means the clock was changed: don't wait for it.)
        return not 0 < float(e["autoNextTry"]) - now <= ENGINE_UPDATE_EVERY

    def _engine_next_try(self, seconds: float) -> None:
        when = time.time() + seconds
        self.config.update(lambda c: c["engine"].update(autoNextTry=when))

    async def _engine_update_round(self, now: Optional[float] = None) -> None:
        """One minute of llama.cpp's automatic updates: when it is time (_engine_update_due) and
        Oracle has been quiet for APP_UPDATE_QUIET_SECONDS, install the newest build that has been
        out for ENGINE_SETTLE_SECONDS, as the build type last chosen by hand (or the recommended one)."""
        now = time.time() if now is None else now
        if not self._engine_update_due(now) or not self._quiet_for_update() or self.updater.installing:
            self._engine_update_quiet_since = None
            return
        if self._engine_update_quiet_since is None:
            self._engine_update_quiet_since = now
            return
        if now - self._engine_update_quiet_since < APP_UPDATE_QUIET_SECONDS:
            return
        self._engine_update_quiet_since = None
        self._engine_next_try(ENGINE_UPDATE_RETRY_SECONDS)
        try:
            newest = await self.installer.latest(ENGINE_RELEASES_LOOKED_AT)
        except UserError as e:
            log.info("no automatic llama.cpp update: %s", e.message)
            return
        e = self.config.get()["engine"]
        rel = engine_mod.settled_release(newest, now - ENGINE_SETTLE_SECONDS)
        if rel is None or _tag_num(rel.tag) <= _tag_num(e["tag"]) or rel.tag == e["autoFailed"]:
            return  # nothing newer has been out for a day (the next try is tomorrow)
        if (self._install_task is not None and not self._install_task.done()) or not self._quiet_for_update():
            return
        backend = e["choice"] if e["choice"] in ("cuda", "vulkan", "cpu", "hip", "sycl") else "auto"
        log.info("updating llama.cpp from %s to %s by itself (Oracle has been quiet)", e["tag"], rel.tag)
        self._engine_status = {"state": "installing", "progress": 0.0, "message": f"Updating llama.cpp to {rel.tag}…"}
        self._emit()
        self._install_task = self._spawn(self._install(backend, rel, auto=True))

    # ------------------------------------------------------------------
    # Oracle's own updates
    # ------------------------------------------------------------------

    def _model_busy(self) -> str:
        """Why the model mustn't be switched, unloaded or restarted right now ("" when it may):
        a reply is using it ("reply", also a Council run, which happens inside a reply and
        counts from the moment the council convenes), the council holds a model ("council"),
        screen control is running ("screen"), or another app's request through /v1 is being
        answered ("api"), or one of the user's other machines is using a model here ("machine",
        Oracle 2.9). llama.cpp itself never sleeps (Unload after idle) while it answers a
        request. (The council's own loads, _bring_up, never ask: they would wait for themselves.)"""
        if self.chat_manager.answering():
            return "reply"
        if self._holds:
            return "council"
        if self.screen.locked():
            return "screen"
        if gateway_proxy.requests_in_flight():
            return "api"
        if self._gate.in_flight:
            return "machine"
        return ""

    def _after_work(self, key: str, action: Callable[[], Any]) -> None:
        """Run ``action`` (a coroutine function) once the model is free (_model_busy). Actions
        wait in order; a new one with the same ``key`` replaces the waiting one (the last model
        picked wins; picking a model replaces a waiting Unload, key "model")."""
        self._deferred.pop(key, None)
        self._deferred[key] = action
        if self._deferred_task is None or self._deferred_task.done():
            self._deferred_task = asyncio.ensure_future(self._run_after_work())

    async def _until_model_free(self) -> None:
        reason = self._model_busy()
        if reason:
            log.info("waiting until the model is free (%s)", reason)
        # (Polled: a reply, screen control and a /v1 request end in three different places.)
        while self._model_busy() and not self._stopping:  # noqa: ASYNC110
            await asyncio.sleep(BUSY_POLL_SECONDS)

    async def _run_after_work(self) -> None:
        while self._deferred and not self._stopping:
            await self._until_model_free()
            if self._stopping or not self._deferred:
                return
            key = next(iter(self._deferred))
            action = self._deferred.pop(key)
            try:
                await action()
            except Exception:  # noqa: BLE001 - one failed change must not keep the others waiting
                log.exception("a change that waited for the reply failed (%s)", key)
            self._emit()

    def _app_update_mode(self) -> str:
        return self.config.get()["settings"].get("appUpdates", "auto")

    def _quiet_for_update(self) -> bool:
        """Nothing is going on that an update (which restarts Oracle) would cut short."""
        return self._nothing_going_on() and self._engine_status.get("state") != "installing"

    def _nothing_going_on(self) -> bool:
        """No reply, thread, screen run or model download is under way."""
        if self.chat_manager.busy() or not self.threads.idle() or self.screen.locked():
            return False
        if self._model_busy() or self.voice.used_within(VOICE_RECENT_SECONDS) \
                or self.speech.used_within(VOICE_RECENT_SECONDS):
            return False
        return not any(d.get("state") == "downloading" for d in self._downloads.values())

    async def _app_update_loop(self) -> None:
        await asyncio.sleep(APP_UPDATE_FIRST_CHECK)
        while True:
            try:
                await self._app_update_round()
            except Exception:  # noqa: BLE001 - one bad round must not end the updates for good
                log.exception("the update round failed")
            await asyncio.sleep(APP_UPDATE_TICK)

    async def _app_update_round(self, now: Optional[float] = None) -> None:
        """One minute of the updates loop: look for a new version when it is time, download it
        (modes "auto" and "ask"), and in mode "auto" install it once Oracle has been quiet for a
        while. A download that failed is tried again after APP_UPDATE_RETRY_SECONDS; a version
        whose install didn't finish isn't installed automatically again for a day (a click on
        Install still does)."""
        now = time.time() if now is None else now
        mode = self._app_update_mode()
        if mode == "off":
            self._app_update_quiet_since = None
            return
        if self.updater.pending:
            # Oracle started again while Setup was (perhaps) still at work: once it is known how
            # that ended, go on (a failed version then waits a day, see failed_recently).
            self.updater.startup()
            if self.updater.pending:
                return
        if now - self.updater.last_check >= APP_UPDATE_INTERVAL or now < self.updater.last_check:
            await self.updater.check()
        rel = self.updater.latest
        if rel is None or not self.updater.can_install or rel.version in self.updater.skipped:
            self._app_update_quiet_since = None
            return
        if self.updater.ready_file(rel) is None:
            if now < self._app_update_retry_at:
                return
            try:
                await self.updater.download(rel)
            except UserError:
                self._app_update_retry_at = now + APP_UPDATE_RETRY_SECONDS  # (the reason is in the status)
                return
        if mode != "auto" or self.updater.failed_recently(rel.version, now) or not self._quiet_for_update():
            self._app_update_quiet_since = None
            return
        if self._app_update_quiet_since is None:
            self._app_update_quiet_since = now
            return
        if now - self._app_update_quiet_since < APP_UPDATE_QUIET_SECONDS:
            return
        log.info("installing Oracle %s automatically (Oracle has been quiet)", rel.version)
        try:
            await self.updater.install(relaunch="tray")
        except UserError:
            self._app_update_quiet_since = None
            self._app_update_retry_at = now + APP_UPDATE_RETRY_SECONDS

    def app_update(self) -> dict[str, Any]:
        """GET /api/app-update."""
        return self.updater.info(self._app_update_mode())

    async def check_app_update(self) -> dict[str, Any]:
        """POST /api/app-update/check: look for a new version now."""
        await self.updater.check()
        return self.app_update()

    async def install_app_update(self) -> None:
        """POST /api/app-update/install: download (if needed) and install the new version now.
        Returns once Setup has started; Setup then closes Oracle and starts the new one."""
        rel = self.updater.latest
        if rel is not None and rel.version in self.updater.skipped:
            self.updater.unskip(rel.version)  # installing it by hand undoes "skip"
        self._app_update_quiet_since = None
        await self.updater.install(relaunch="window")

    async def rollback_app_update(self) -> str:
        """POST /api/app-update/rollback: go back to the version Oracle was updated from."""
        self._app_update_quiet_since = None
        return await self.updater.rollback(relaunch="window")

    def skip_app_update(self, version: str) -> dict[str, Any]:
        """POST /api/app-update/skip: don't install this version automatically."""
        self.updater.skip(version)
        return self.app_update()

    # ------------------------------------------------------------------
    # llama-server
    # ------------------------------------------------------------------

    async def _boot_server(self) -> None:
        try:
            if not self._server_path():
                return
            # The cached scan may be days old: a model file that was deleted or turned into an
            # online-only OneDrive placeholder must not reach llama.cpp (it reads every listed file).
            try:
                self._local = await asyncio.to_thread(models_mod.recheck_models, self._local)
            except Exception:  # noqa: BLE001
                log.exception("checking the cached model list failed")
            await self._restart_server(load_last=self.config.get()["settings"]["autoLoadLastModel"])
        finally:
            self._booting = False

    async def restart_server(self) -> None:
        if not self._server_path():
            raise UserError("Install llama.cpp first (Settings → llama.cpp).")
        self._spawn(self._restart_server(load_last=True))

    async def _restart_server(self, load_last: bool, *, patient: bool = True) -> None:
        """Start llama.cpp (again). ``patient=False``: give up on a Mac too when it doesn't answer in
        time (an automatic llama.cpp update, which then goes back to the build that works)."""
        mid = ""
        if self.supervisor is not None and self.supervisor.waiting:
            await self.supervisor.stop()  # a start that waits for the owner holds the lock until then
        async with self._supervisor_lock:
            self._booting = False  # (a model picked from now on is loaded by this start: _pending_load)
            if self._stopping:
                return  # Oracle is quitting: don't start llama.cpp again
            path = self._server_path()
            if not path:
                return
            if self.supervisor:
                await self.supervisor.stop()
                self.supervisor = None
            if self._events_task:
                self._events_task.cancel()
                self._events_task = None
            self._router_models = {}
            self._forget_model_requests()
            self._interrupt_downloads()
            await asyncio.to_thread(self._write_presets)
            cfg = self.config.get()
            idle = cfg["settings"]["idleUnloadMinutes"] * 60
            self.supervisor = llamasrv.Supervisor(
                path, str(self.paths.preset), str(self.paths.key), models_max=_models_max(cfg["settings"]),
                sleep_idle_seconds=idle, log=self.server_log, on_state=self._on_server_state)
            if not patient:
                self.supervisor.WAITS_FOR_OWNER = False
            try:
                await self.supervisor.start()
            except UserError as e:
                self._server_status = {"state": "error", "message": _brief(e.message)}
                self._emit()
                return
            except Exception:  # noqa: BLE001
                log.exception("llama-server failed to start")
                self._server_status = {"state": "error",
                                       "message": "llama.cpp didn't start. Details are in Settings → Logs."}
                self._emit()
                return
            self._events_task = asyncio.ensure_future(self._router_watch())
            await self._refresh_router_models()
            if load_last or self._pending_load:
                self._pending_load = False
                mid = self.config.get()["lastModelId"]
        # (Outside the lock: a model switch can take a while and must not hold up a restart.)
        if mid and mid in self._router_models:
            await self._load(mid)

    def _forget_model_requests(self) -> None:
        """llama.cpp stopped: what Oracle asked of the models of that run no longer applies."""
        self._oracle_unloads.clear()
        self._dismissed.clear()
        self._load_sent.clear()

    def _on_server_state(self, state: str, message: str) -> None:
        prev = self._server_status.get("state")
        message = _brief(message)
        self._server_status = {"state": state, "message": message} if message else {"state": state}
        if self.supervisor is not None and self.supervisor.waiting:
            self._server_status["waiting"] = True
        if state in ("stopped", "error", "restarting"):
            if state == "restarting":
                # llama.cpp crashed: load the model in use again once it is back.
                mid = self.config.get()["lastModelId"]
                rm = self._router_models.get(mid)
                if mid and ((rm is not None and rm.status in ("loading", "loaded", "sleeping")) or self._pending_load):
                    self._reload_after_recovery = mid
            for rm in self._router_models.values():
                if rm.status in ("loading", "loaded", "sleeping"):
                    rm.status = "unloaded"
            self._forget_model_requests()
            self._interrupt_downloads()
            self._model_changed.set()
        if state == "running" and prev == "restarting":
            self._spawn(self._after_recovery())
        self._emit()

    async def _after_recovery(self) -> None:
        """llama.cpp is running again after a crash: reload the model that was in use."""
        await self._refresh_router_models()
        mid = self._reload_after_recovery
        self._reload_after_recovery = ""
        if self._pending_load:
            self._pending_load = False
            mid = self.config.get()["lastModelId"]
        if mid and mid == self.config.get()["lastModelId"] and mid in self._router_models:
            await self._load(mid)

    def _interrupt_downloads(self) -> None:
        """llama.cpp stopped: its downloads stopped with it, without telling anyone."""
        changed = False
        for d in self._downloads.values():
            if d.get("state") == "downloading":
                d.update(state="failed", error=MSG_DOWNLOAD_INTERRUPTED)
                changed = True
        self._download_sent.clear()
        if changed:
            self._emit()

    def _global_preset_args(self, backend: str, has_gpu: bool) -> dict[str, str]:
        """The "Auto" context for every model without its own setting, downloaded ones included
        (llama.cpp applies [*] to them without turning them into preset models): with a GPU,
        --fit picks the context but keeps at least 16384 tokens; on the CPU a fixed size that
        suits the RAM. Without this llama.cpp would use the model's full trained context."""
        if has_gpu:
            return {"fit-ctx": str(llamasrv.AUTO_CTX_GPU_MAX)}
        return {"c": str(models_mod.auto_context(0, self._hw))}

    def _write_presets(self) -> bool:
        """Write presets.ini from the scanned models + per-model settings.
        Returns True if the file content changed."""
        with self._presets_lock:
            return self._write_presets_locked()

    def _write_presets_locked(self) -> bool:
        cfg = self.config.get()
        backend = cfg["engine"].get("backend") or "cpu"
        has_gpu = backend not in ("cpu", "")
        entries: list[llamasrv.PresetEntry] = []
        seen: set[str] = set()
        # The user's other machines (oracle.cluster): a model that doesn't fit here well uses
        # them through --rpc (or one the user put there, or kept here, by hand).
        # Oracle 3.1 (oracle.split): each such model gets the machines and the kind of memory it
        # needs, slowest first in --rpc (llama.cpp fills from the back), not everything on offer.
        lenders = self.cluster.lenders()
        rpc = bool(lenders)
        lent = self.cluster.lent_bytes()
        smart = cfg["settings"].get("smartSplit") is not False
        own = models_mod.own_bytes(self._hw)
        pooled: set[str] = set()
        plans: dict[str, split_mod.Plan] = {}

        def pool(mid: str, s: ModelSettings, size: int, moe: bool, args: dict[str, str]) -> dict[str, str]:
            if rpc and self._use_pool(s, size, moe, lent):
                pooled.add(mid)
                plans[mid] = (split_mod.plan(models_mod.needed_bytes(size), own, lenders,
                                             everything=split_mod.roomy((s or {}).get("contextSize")))
                              if smart and size else split_mod.plain(lenders))
                return {**args, **plans[mid].args()}
            return args

        def add(entry: llamasrv.PresetEntry) -> bool:
            try:
                llamasrv.check_preset_entry(entry)
            except ValueError as e:
                log.warning("leaving a model out of llama.cpp's model list: %s", e)
                return False
            entries.append(entry)
            return True

        for m in self._local:
            if not m.usable:
                continue
            s: ModelSettings = self._speed_checked(m.id, cfg["models"].get(m.id, {}))
            args = llamasrv.build_args(s, backend, m.context_max, has_gpu,
                                       models_mod.auto_context(m.context_max, self._hw))
            args = pool(m.id, s, m.size_bytes, m.moe, args)
            mmproj = m.mmproj if (m.mmproj and s.get("vision", True)) else ""
            # (llama.cpp finds the other shards of a split model itself from the first one's name.)
            if add(llamasrv.PresetEntry(id=m.id, model=m.path, mmproj=mmproj, args=args)):
                seen.add(m.id)
            elif mmproj and add(llamasrv.PresetEntry(id=m.id, model=m.path, args=args)):
                m.mmproj = ""  # only the projector's path was the problem
                seen.add(m.id)
            else:  # one bad path must not keep every other model out of the list
                m.usable = False
                m.problem = ("llama.cpp can't read this model's file path. Rename the file or folder so the path "
                             "has no ; or # and no unusual characters, then rescan.")
        downloads = [mid for mid in dict.fromkeys([*cfg["models"], *cfg.get("downloaded", []),
                                                   *self._router_models])
                     if mid not in seen and _is_download_id(mid)]
        cache = models_mod.hf_cache_dir()
        on_way = {mid for mid, d in self._downloads.items() if d.get("state") == "downloading"}
        for mid in downloads:
            if mid not in on_way and os.path.isdir(cache) and not models_mod.hf_cache_files(mid, cache):
                # Its files are gone (deleted, or moved by hand): a section would keep llama.cpp
                # listing it, and loading it would quietly download it all again.
                continue
            s = self._speed_checked(mid, cfg["models"].get(mid, {}))
            # A downloaded model gets a section only for settings that must be set when it loads.
            # Such a section makes llama.cpp list it as a "preset" model from its next start on
            # (delete_model copes with that); sampling settings are sent with each request instead.
            args = _cache_load_args(s, backend, has_gpu, models_mod.auto_context(0, self._hw))
            if rpc:
                cat = models_mod.catalog_entry(mid)
                hit = self._sizes.get(mid)
                # (Nobody has asked for the list of models yet, right after a start: its files say. Without
                # a size a model too big for this machine would be loaded here alone.)
                size = hit[1] if hit else models_mod.hf_cache_size(mid) or (int(cat.get("sizeBytes", 0)) if cat else 0)
                moe = "a3b" in mid.lower() or "moe" in mid.lower() or bool(cat and "moe" in cat.get("tags", []))
                args = pool(mid, s, size, moe, args)
            if args:
                add(llamasrv.PresetEntry(id=mid, args=args))
        global_args = self._global_preset_args(backend, has_gpu)
        sig = repr((sorted(global_args.items()), [(e.id, e.model, e.mmproj, sorted(e.args.items()))
                                                  for e in entries]))
        self._pooled = {e.id for e in entries if e.id in pooled}
        self._plans = {mid: p for mid, p in plans.items() if mid in self._pooled}
        try:
            llamasrv.write_preset(str(self.paths.preset), global_args, entries)
        except ValueError as e:
            log.error("could not write presets: %s", e)
            return False
        changed = sig != self._presets_sig
        self._presets_sig = sig
        return changed

    async def _router_watch(self) -> None:
        """Follow /models/sse; poll /models all along (often while the stream is down)."""
        poller = self._spawn(self._poll_router())  # (tracked, so stop() also waits for it)
        try:
            backoff = 1.0
            while True:
                sup = self.supervisor
                client = sup.client if sup else None
                if client is None:
                    await asyncio.sleep(1)
                    continue
                try:
                    async for ev in client.events(on_open=self._on_sse_open):
                        backoff = 1.0
                        await self._on_router_event(ev)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001
                    log.debug("router events disconnected", exc_info=True)
                finally:
                    if self._sse_connected:
                        self._sse_connected = False
                        self._poll_wake.set()
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 10)
        finally:
            poller.cancel()

    def _on_sse_open(self) -> None:
        self._sse_connected = True
        # Changes made while the stream was down only show up in the model list.
        self._spawn(self._refresh_router_models())

    async def _poll_router(self) -> None:
        while True:
            busy = any(rm.status in ("loading", "downloading") for rm in self._router_models.values()) \
                or any(d.get("state") == "downloading" for d in self._downloads.values())
            interval = 2 if busy or not self._sse_connected else 15
            self._poll_wake.clear()
            try:
                await asyncio.wait_for(self._poll_wake.wait(), interval)
            except asyncio.TimeoutError:
                pass
            await self._refresh_router_models()

    async def _refresh_router_models(self, reload: bool = False) -> bool:
        """Read llama.cpp's model list again. True if it could be read."""
        sup = self.supervisor
        client = self._router_client()
        if not sup or client is None:
            return False
        asked = time.monotonic()
        try:
            rms = await client.models(reload=reload)
        except Exception:  # noqa: BLE001
            log.debug("listing router models failed", exc_info=True)
            return False
        if sup is not self.supervisor:
            return False  # llama.cpp was restarted meanwhile: this list is the old one's
        now = time.monotonic()
        for mid, t in list(self._oracle_unloads.items()):
            if now - t > ORACLE_UNLOAD_GRACE:
                del self._oracle_unloads[mid]
        listed = {rm.id for rm in rms}
        for marks in (self._oracle_unloads, self._dismissed, self._load_sent):
            for mid in [m for m in marks if m not in listed]:
                del marks[mid]
        # A model this machine loaded on another one stops being "its" once it is gone there
        # (unloaded over there, or that machine was removed).
        by_id = {rm.id: rm for rm in rms}
        for mid, t in list(self._remote_mine.items()):
            rm = by_id.get(mid)
            key = engines_mod.split_id(mid)[1]
            if (rm is None and key not in self._remotes) or (rm is not None and rm.status not in _RUNNING and asked > t):
                del self._remote_mine[mid]
        previous = self._router_models
        for rm in rms:
            self._apply_oracle_view(rm, asked, previous.get(rm.id))
        self._router_models = {rm.id: rm for rm in rms}
        self._reconcile_downloads(asked)
        self._remember_downloads()
        if self._untold_contexts():
            self._spawn(self._read_contexts())
        self._model_changed.set()
        self._emit()
        return True

    def _apply_oracle_view(self, rm: llamasrv.RouterModel, asked: float,
                           previous: Optional[llamasrv.RouterModel]) -> None:
        """Adjust one entry of llama.cpp's model list (requested at ``asked``) for what Oracle
        itself asked of that model:

        * A model Oracle asked to unload is still "loaded" or "loading" for llama.cpp until its
          process has exited. Oracle shows it as unloaded from the moment it asked, and notes
          when llama.cpp says it is gone.
        * A model that is gone because Oracle unloaded it carries the exit code of its process
          until it is loaded again (llama.cpp kills a model that is still loading, which looks
          like a crash). That is not a failure, however much later it is looked at.
        * The model a switch is bringing up is shown as loading while the others are on their
          way out, and an answer older than its load can't take it back to unloaded.
        * The list carries no load progress (only the event stream does): a model that is still
          loading keeps the progress it had."""
        mid = rm.id
        running = rm.status in _RUNNING
        asked_to_stop = self._oracle_unloads.get(mid)
        if asked_to_stop is not None:
            if not running and asked >= asked_to_stop:
                del self._oracle_unloads[mid]
                self._dismissed[mid] = time.monotonic()
        elif running and asked > self._dismissed.get(mid, math.inf):
            del self._dismissed[mid]  # someone loaded it again: a failure from now on is a real one
        if mid in self._oracle_unloads or mid in self._dismissed:
            if running:
                rm.status = "unloaded"
            rm.load_progress = 0.0
            rm.failed, rm.exit_code = False, None
        if rm.status == "unloaded" and (mid == self._loading_target or asked < self._load_sent.get(mid, 0.0)):
            rm.status = "loading"
            rm.failed, rm.exit_code = False, None
        if rm.status == "loading" and not rm.load_progress and previous is not None \
                and previous.status == "loading":
            rm.load_progress = previous.load_progress

    def _reconcile_downloads(self, asked: float) -> None:
        """Status.downloads vs. the router's list: a download the router no longer runs (llama.cpp
        restarted, or an event was missed) is marked finished or stopped; an unfinished download
        from an earlier session is shown so it can be continued or cancelled."""
        for mid, d in self._downloads.items():
            if d.get("state") != "downloading":
                continue
            sent = self._download_sent.get(mid)
            if sent is None or sent >= asked:
                continue  # the router may not have known about it yet when it answered
            rm = self._router_models.get(mid)
            if rm is not None and rm.status == "downloading":
                continue
            if rm is not None and rm.status != "incomplete":
                d.update(state="done", done=d.get("total") or d.get("done", 0))
                d.pop("error", None)
                self._spawn(self._forget_download_later(mid))
            else:
                d.update(state="failed", error=MSG_DOWNLOAD_INTERRUPTED)
            self._download_sent.pop(mid, None)
        for mid, rm in self._router_models.items():
            if rm.status == "incomplete" and mid not in self._downloads:
                done = sum(p[0] for p in rm.download.values())
                total = sum(p[1] for p in rm.download.values())
                self._downloads[mid] = {"id": mid, "name": self._model_name(mid), "done": done, "total": total,
                                        "state": "failed", "error": MSG_DOWNLOAD_UNFINISHED}

    def _remember_downloads(self) -> None:
        """Keep config "downloaded" in step with the router's list (it lists every download)."""
        listed = {mid for mid, rm in self._router_models.items()
                  if _is_download_id(mid) and rm.status not in ("downloading", "incomplete")}
        known = self.config.get()["downloaded"]
        keep = [mid for mid in known if mid in listed]
        keep += sorted(listed - set(keep))
        if keep != known:
            self.config.update(lambda c: c.__setitem__("downloaded", keep))

    async def _on_router_event(self, ev: llamasrv.RouterEvent) -> None:
        if ev.event in ("models_reload", "model_remove", "download_finished"):
            # The list first: "done" must never be seen before the model itself is there (a page that
            # looks for the new model then would not find it). If the list can't be read now, the
            # download stays as it is and the next poll settles it (_reconcile_downloads).
            read = await self._refresh_router_models()
            if ev.event == "download_finished" and read and ev.model in self._downloads:
                d = self._downloads[ev.model]
                d.update(state="done", done=d.get("total", 0))
                d.pop("error", None)
                self._download_sent.pop(ev.model, None)
                self._spawn(self._forget_download_later(ev.model))
                self._emit()
            return
        if ev.event == "download_failed":
            d = self._downloads.setdefault(ev.model, {"id": ev.model, "name": self._model_name(ev.model)})
            stopped = bool(ev.raw.get("data", {}).get("stopped")) if isinstance(ev.raw.get("data"), dict) else False
            d.update(state="cancelled" if stopped else "failed",
                     error="" if stopped else "The download failed. Check your internet connection and try again.")
            self._download_sent.pop(ev.model, None)
            self._spawn(self._forget_download_later(ev.model))
            self._emit()
            return
        if ev.event == "download_progress":
            done = sum(p[0] for p in ev.download.values())
            total = sum(p[1] for p in ev.download.values())
            d = self._downloads.setdefault(ev.model, {"id": ev.model, "name": self._model_name(ev.model)})
            d.update(done=done, total=total, state="downloading")
            d.pop("error", None)
            self._emit()
            return
        if ev.event in ("model_status", "status_change"):
            rm = self._router_models.get(ev.model)
            if rm is None:
                await self._refresh_router_models()
                rm = self._router_models.get(ev.model)
                if rm is None:
                    return
            if ev.model in self._oracle_unloads:
                # Oracle asked llama.cpp to unload this model (see _apply_oracle_view).
                if ev.status != "unloaded":
                    return  # late news from a process that is on its way out
                del self._oracle_unloads[ev.model]
                self._dismissed[ev.model] = time.monotonic()
            elif ev.model in self._dismissed:
                if ev.status == "loaded":
                    del self._dismissed[ev.model]
                elif ev.status == "loading":
                    # A new load (through the API), or late news of the one Oracle stopped: the
                    # model list tells which.
                    self._poll_wake.set()
            if ev.status:
                rm.status = ev.status
            if ev.status == "loading":
                rm.failed = False
                if ev.progress:
                    rm.load_progress = ev.progress
            elif ev.status == "loaded":
                rm.load_progress = 1.0
                self._poll_wake.set()  # (what the model can do, e.g. read pictures, is known for sure now)
            elif ev.status == "unloaded":
                rm.load_progress = 0.0
                crashed = ev.failed or (ev.exit_code not in (None, 0))
                if crashed and ev.model not in self._dismissed:
                    rm.failed = True
                    rm.exit_code = ev.exit_code
                if ev.model == self._loading_target:
                    rm.status = "loading"  # a switch is about to load it
                    rm.failed, rm.exit_code = False, None
            self._model_changed.set()
            self._emit()

    async def _forget_download_later(self, mid: str) -> None:
        await asyncio.sleep(8)
        d = self._downloads.get(mid)
        rm = self._router_models.get(mid)
        if rm is not None and rm.status == "incomplete" and d and d.get("state") == "failed":
            return  # partial files are still there: keep offering to continue or cancel
        if d and d.get("state") != "downloading":
            self._downloads.pop(mid, None)
            self._emit()

    # ------------------------------------------------------------------
    # models
    # ------------------------------------------------------------------

    def _model_names(self) -> list[tuple[str, str]]:
        out: dict[str, str] = {}
        for m in self._local:
            if m.usable:
                out[m.id] = m.name
        for mid, rm in self._router_models.items():
            if mid not in out and rm.status not in ("downloading", "incomplete"):
                out[mid] = self._model_name(mid)
        return sorted(out.items(), key=lambda kv: kv[1].lower())

    def _model_name(self, mid: str) -> str:
        inner, key = engines_mod.split_id(mid)
        if key:  # a model on another machine: "Qwen 3.6 35B · Mac mini"
            name, quant = models_mod.friendly_from_router_id(inner)
            name = f"{name} {quant}".strip() if quant and ":" in inner else name
            return f"{name} · {self._machine_name(key) or 'another machine'}"
        for m in self._local:
            if m.id == mid:
                return m.name
        name, quant = models_mod.friendly_from_router_id(mid)
        return f"{name} {quant}".strip() if quant and ":" in mid else name

    def _model_vision(self, mid: str) -> bool:
        cfg = self.config.get()
        if cfg["models"].get(mid, {}).get("vision") is False:
            return False
        rm = self._router_models.get(mid)
        if rm and "image" in (rm.input_modalities or []):
            return True
        return any(m.id == mid and bool(m.mmproj) for m in self._local)

    async def models(self) -> list[Model]:
        cfg = self.config.get()
        current = cfg["lastModelId"]
        lent = self.cluster.lent_bytes()
        out: dict[str, Model] = {}
        for m in self._local:
            fit, fit_text = (models_mod.fit_verdict(m.size_bytes, m.moe, self._hw, lent) if self._hw
                             else ("unknown", ""))
            out[m.id] = {
                "id": m.id, "name": m.name, "quant": m.quant, "params": m.params, "arch": m.arch,
                "sizeBytes": m.size_bytes, "contextMax": m.context_max, "vision": bool(m.mmproj),
                "source": "folder", "path": m.path, "state": "unloaded", "current": m.id == current,
                "settings": cfg["models"].get(m.id, {}), "fit": fit, "fitText": fit_text,
                "usable": m.usable, "problem": m.problem,
            }
        for mid, rm in list(self._router_models.items()):
            if rm.status in ("downloading", "incomplete"):
                continue
            entry = out.get(mid)
            inner, key = engines_mod.split_id(mid)
            if entry is None and key:
                # A model on another machine (Oracle 2.9): it loads and runs there.
                name, quant = models_mod.friendly_from_router_id(inner)
                cat = models_mod.catalog_entry(inner)
                entry = {
                    "id": mid, "name": self._model_name(mid), "quant": quant,
                    "sizeBytes": int(cat.get("sizeBytes", 0)) if cat else 0, "source": "machine",
                    "path": "", "current": mid == current, "settings": cfg["models"].get(mid, {}),
                    "fit": "unknown", "fitText": "", "usable": True,
                    "machine": {"id": key, "name": self._machine_name(key)},
                }
                if cat and cat.get("params"):
                    entry["params"] = cat["params"]
                out[mid] = entry
            if entry is None:
                name, quant = models_mod.friendly_from_router_id(mid)
                size = _file_size(rm.path) or await self._download_size(mid)
                cat = models_mod.catalog_entry(mid)
                moe = "a3b" in mid.lower() or "moe" in mid.lower() or bool(cat and "moe" in cat.get("tags", []))
                fit, fit_text = (models_mod.fit_verdict(size, moe, self._hw, lent) if (self._hw and size)
                                 else ("unknown", ""))
                # Downloads are "cache" models whatever the router's source says: a preset section
                # with the same name (a setting that applies when the model loads) makes llama.cpp
                # call it "preset", but it is still Oracle's download.
                entry = {
                    "id": mid, "name": name, "quant": quant, "sizeBytes": size, "source": "cache",
                    "path": rm.path, "current": mid == current, "settings": cfg["models"].get(mid, {}),
                    "fit": fit, "fitText": fit_text, "usable": True,
                    "contextMax": await self._trained_context(mid),
                }
                if cat and cat.get("params"):
                    entry["params"] = cat["params"]
                out[mid] = entry
            entry["state"] = _router_state(rm)  # type: ignore[typeddict-item]
            if entry["state"] == "loading":
                entry["progress"] = round(rm.load_progress, 3)
            entry["vision"] = self._model_vision(mid)
        for mid, entry in out.items():
            entry["pooled"] = mid in self._pooled  # type: ignore[typeddict-unknown-key]
            plan = self._plans.get(mid)
            if plan is not None and plan.uses:
                # Oracle 3.1: which machines it uses, and a warning when one is on a slow link.
                entry["poolText"] = plan.text()  # type: ignore[typeddict-unknown-key]
                slow = plan.slow()
                if slow:
                    entry["poolWarning"] = (  # type: ignore[typeddict-unknown-key]
                        f"The connection to {split_mod._join(slow)} is slow (it looks like Wi-Fi). This model will "
                        "answer noticeably faster with a network cable between the machines.")
            tools = self.caps.known_tools(mid)
            if tools is not None:
                entry["tools"] = tools
            thinking = self._known_thinking(mid)
            if thinking is not None:
                entry["thinking"] = thinking.thinking is True
        items = list(out.values())
        items.sort(key=lambda m: (not m.get("current"), m.get("name", "").lower()))
        return items

    async def _download_size(self, mid: str) -> int:
        """Size of a downloaded model: its files in llama.cpp's cache (the router lists
        downloads by repo, not by file), else the catalog's size; 0 if unknown."""
        hit = self._sizes.get(mid)
        if hit is not None and time.monotonic() - hit[0] < 60:
            return hit[1]
        try:
            size = await asyncio.to_thread(models_mod.hf_cache_size, mid)
        except Exception:  # noqa: BLE001
            log.debug("sizing %s failed", mid, exc_info=True)
            size = 0
        if not size:
            cat = models_mod.catalog_entry(mid)
            size = int(cat.get("sizeBytes", 0)) if cat else 0
        self._sizes[mid] = (time.monotonic(), size)
        return size

    async def _trained_context(self, mid: str) -> int:
        """The most context a downloaded model takes, read from its file once; 0 if unknown.
        (RouterModel.context_length is what it has now, with the settings of the moment.)"""
        hit = self._trained.get(mid)
        if hit is not None and (hit[1] or time.monotonic() - hit[0] < 60):
            return hit[1]
        try:
            size = await asyncio.to_thread(models_mod.hf_cache_context, mid)
        except Exception:  # noqa: BLE001
            log.debug("reading the context size of %s failed", mid, exc_info=True)
            size = 0
        self._trained[mid] = (time.monotonic(), size)
        return size

    def _untold_contexts(self) -> list[str]:
        now = time.monotonic()
        return [mid for mid, rm in self._router_models.items()
                if _is_download_id(mid) and rm.status not in ("downloading", "incomplete")
                and (mid not in self._trained or not self._trained[mid][1] and now - self._trained[mid][0] >= 60)]

    async def _read_contexts(self) -> None:
        """For Status.model.contextMax, which can't wait for a file."""
        found = [await self._trained_context(mid) for mid in self._untold_contexts()]
        if any(found):
            self._emit()

    async def _known_model(self, mid: str) -> bool:
        if any(m.id == mid and m.usable for m in self._local):
            return True
        if mid in self._router_models:
            return True
        sup = self.supervisor
        if not sup or sup.state != "running" or not sup.client:
            # llama.cpp is (re)starting and can't list its downloads yet: trust what Oracle knows.
            cfg = self.config.get()
            return _is_download_id(mid) and (mid in cfg["downloaded"] or mid == cfg["lastModelId"])
        await self._refresh_router_models()
        return mid in self._router_models

    async def select_model(self, model_id: str) -> str:
        """Make ``model_id`` the selected model and load it. While a reply is using the current
        model, the switch waits until the reply is finished: the answer is a sentence that says
        so ("" when the switch starts now)."""
        model_id = (model_id or "").strip()
        if not model_id or not await self._known_model(model_id):
            if engines_mod.is_remote(model_id):
                raise UserError(self._machine_away(model_id), 503)
            raise NotFound("That model isn't on this PC any more. Try Rescan in Settings → Models.")
        if model_id != self.config.get()["lastModelId"] and self._model_busy():
            self._after_work("model", lambda: self.select_model(model_id))
            return MSG_SWITCH_LATER.format(name=self._model_name(model_id))
        self._deferred.pop("model", None)  # (a switch or Unload that was waiting is replaced)
        self.config.update(lambda c: c.__setitem__("lastModelId", model_id))
        self._emit()
        if not self._server_path():
            raise UserError("Install llama.cpp first (Settings → llama.cpp).", 409)
        sup = self.supervisor
        state = sup.state if sup else "stopped"
        if state != "running":
            # Loaded as soon as llama.cpp runs. Start it only if nothing is starting it already.
            self._pending_load = True
            if state not in ("starting", "restarting") and not self._supervisor_lock.locked() \
                    and not self._booting:
                self._spawn(self._restart_server(load_last=True))
            return ""
        if model_id not in self._router_models and not engines_mod.is_remote(model_id):
            # A model folder changed since the server started: rewrite presets and reload the list.
            await asyncio.to_thread(self._write_presets)
            await self._refresh_router_models(reload=True)
        self._begin_load(model_id)
        return ""

    def _router_client(self) -> Optional[engines_mod.MultiClient]:
        """llama.cpp, for the models of this machine and of the others (oracle.engines); None
        while this machine's llama-server isn't there."""
        sup = self.supervisor
        if sup is None or sup.client is None:
            return None
        return engines_mod.MultiClient(sup.client, lambda: self._remotes, self._machine_name)

    async def _ask_unload(self, client: llamasrv.RouterClient, mid: str) -> None:
        """Ask llama.cpp to unload a model. It answers at once, but the model stays "loaded" (and
        keeps its memory and its place as the one running model) until its process has exited.
        Oracle shows it as unloaded right away and remembers the request until llama.cpp reports
        the model as gone (see _apply_oracle_view and _wait_unloaded)."""
        self._oracle_unloads[mid] = time.monotonic()
        self._remote_mine.pop(mid, None)
        try:
            stopping = await client.unload(mid)
        except Exception:  # noqa: BLE001
            log.info("unload of %s failed", mid, exc_info=True)
            self._oracle_unloads.pop(mid, None)
            return
        if not stopping:
            self._oracle_unloads.pop(mid, None)  # it wasn't running
        rm = self._router_models.get(mid)
        if rm is not None and rm.status in _RUNNING:
            rm.status = "unloaded"
            rm.load_progress = 0.0
        self._model_changed.set()
        self._emit()

    async def _wait_unloaded(self, deadline: float) -> bool:
        """Wait until every model Oracle asked llama.cpp to unload is gone (the event stream
        says so; the model list is read too, in case the stream is down). False if some are
        still there at ``deadline``."""
        interval = 0.05
        while self._oracle_unloads and time.monotonic() < deadline:
            self._model_changed.clear()
            try:
                await asyncio.wait_for(self._model_changed.wait(), interval)
            except asyncio.TimeoutError:
                await self._refresh_router_models()
                interval = min(interval * 2, 1.0)
        return not self._oracle_unloads

    def _begin_load(self, model_id: str) -> None:
        """Load ``model_id`` in the background. It is shown as loading from this moment on, also
        while its switch waits for an earlier one to finish."""
        rm = self._router_models.get(model_id)
        if rm is not None and rm.status == "unloaded":
            self._loading_target = model_id
            rm.status = "loading"
            rm.failed, rm.exit_code = False, None
            rm.load_progress = 0.0
            self._model_changed.set()
            self._emit()
        self._spawn(self._load(model_id, self._unload_gen))

    async def _load(self, model_id: str, gen: Optional[int] = None) -> None:
        """Make ``model_id`` the loaded model: unload the others, wait until they are gone, then
        load it. llama.cpp runs one model at a time and refuses a load ("model limit reached")
        while another model is still loading, answering or on its way out, so the order matters.

        One switch runs at a time. When its turn comes, a switch does nothing unless its model
        is still the selected one, and it stops when the user picks another model or presses
        Unload meanwhile; picking B and then A again therefore ends with A loaded."""
        if gen is None:
            gen = self._unload_gen

        def wanted() -> bool:
            return (not self._stopping and gen == self._unload_gen
                    and self.config.get()["lastModelId"] == model_id)

        while True:
            # A model the council holds keeps its place: the switch waits until it is let go
            # (without holding the switch lock, which the council needs to let go of it).
            while wanted() and self._holds_block(model_id):
                await self._wait_change(HOLD_POLL_SECONDS)
            async with self._load_lock:
                if wanted() and self._holds_block(model_id):
                    continue  # (the council took the room meanwhile)
                await self._load_locked(model_id, gen, wanted)
                return

    async def _load_locked(self, model_id: str, gen: int, wanted: Callable[[], bool]) -> None:
        """The work of _load, under the switch lock."""
        rm = self._router_models.get(model_id)
        if not wanted() or self._router_client() is None:
            if self.config.get()["lastModelId"] == model_id and self._router_client() is not None:
                return  # (Unload was pressed, or a newer request for this model is waiting its turn)
            if self._loading_target == model_id:
                self._loading_target = ""
            if rm is not None and rm.status == "loading" and not await self._refresh_router_models():
                rm.status = "unloaded"
                self._model_changed.set()
                self._emit()
            return
        keep = frozenset(self._holds) - {model_id}
        # (Models on other machines don't take this one's room: they stay loaded there.)
        others = any(mid != model_id and r.status in _RUNNING and mid not in keep and self._same_machine(mid, model_id)
                     for mid, r in self._router_models.items())
        started = rm is not None and (rm.status in ("loaded", "sleeping")
                                      or (rm.status == "loading" and self._loading_target != model_id))
        if started and not others and not self._oracle_unloads:
            return  # it is the running model already (llama.cpp wakes a sleeping one by itself)
        self._loading_target = model_id
        if rm is not None:
            if rm.status != "loading":
                rm.load_progress = 0.0
            rm.status = "loading"
            rm.failed, rm.exit_code = False, None
        self._model_changed.set()
        self._emit()
        accepted, error = False, None
        try:
            accepted, error = await self._switch_to(model_id, wanted, gen, keep=keep, room=self._room(model_id))
        finally:
            if self._loading_target == model_id:
                self._loading_target = ""
        rm = self._router_models.get(model_id)
        if error is not None:
            log.warning("load failed: %s", error.message)
            if rm is not None:
                rm.status = "unloaded"
                # (503: llama.cpp is restarting or busy. The model itself isn't the problem.)
                rm.failed = error.status != 503
            self._model_changed.set()
            self._emit()
        elif not accepted and not await self._refresh_router_models():
            # (Given up, or the model was running already: show what llama.cpp reports. Here it
            # couldn't be asked.)
            rm = self._router_models.get(model_id)
            if rm is not None and rm.status == "loading":
                rm.status = "unloaded"
            self._model_changed.set()
            self._emit()

    async def _switch_to(self, model_id: str, wanted: Callable[[], bool], gen: int, *,
                         keep: frozenset[str] = frozenset(), room: int = 1) -> tuple[bool, Optional[UserError]]:
        """The work of _load: (llama.cpp accepted the load, the error if it refused for good).

        ``room``: how many models llama.cpp may run together (``--models-max``); as many running
        models are unloaded as the new one needs room for (with 1: all of them), never one in
        ``keep`` (models the council is using), and the selected model last."""
        deadline = time.monotonic() + SWITCH_WAIT_SECONDS
        delay = 0.2
        remote = engines_mod.is_remote(model_id)
        while True:
            client = self._router_client()
            if client is None or not wanted():
                return False, None
            # On another machine: only the models this one loaded there (see _remote_mine). Its
            # own llama.cpp makes room among the rest itself, or says it has none.
            others = [mid for mid, rm in list(self._router_models.items())
                      if mid != model_id and rm.status in _RUNNING and self._same_machine(mid, model_id)
                      and (not remote or mid in self._remote_mine)]
            selected = self.config.get()["lastModelId"]
            spare = sorted((mid for mid in others if mid not in keep), key=lambda mid: mid == selected)
            for mid in spare[:max(0, len(others) + 1 - max(1, room))]:
                await self._ask_unload(client, mid)
            gone = await self._wait_unloaded(min(deadline, time.monotonic() + UNLOAD_WAIT_SECONDS))
            client = self._router_client()
            if client is None or not wanted():
                return False, None
            if not gone:
                if time.monotonic() < deadline:
                    continue
                log.warning("loading %s: the models before it didn't unload in time", model_id)
                return False, None
            self._dismissed.pop(model_id, None)  # from here on, a failure of this model is a real one
            # The other machines may have come or gone since presets.ini was written (it is not
            # rewritten while a model runs: llama.cpp would unload it). Nothing runs now here;
            # a model on another machine leaves this one's alone.
            if not remote:
                await self._wait_for_lender(model_id, wanted)
                if not wanted():
                    return False, None
            if not remote and await asyncio.to_thread(self._write_presets):
                await self._refresh_router_models(reload=True)
            refusal = self._load_refusal(model_id)
            if refusal:
                return False, UserError(refusal, 409)
            try:
                started = await client.load(model_id)
            except llamasrv.ModelLimitReached:
                # A model Oracle didn't know about is running (e.g. loaded through the API), or
                # one is still on its way out: look again, unload, and try again. (On another
                # machine: one its own user is using, which stays.)
                if time.monotonic() >= deadline:
                    log.warning("loading %s: llama.cpp had no room for it in time", model_id)
                    if remote:
                        name = self._machine_name(engines_mod.split_id(model_id)[1]) or "The other machine"
                        return False, UserError(MSG_MACHINE_FULL.format(name=name), 503)
                    return False, None
                await asyncio.sleep(delay)
                delay = min(delay * 2, 2.0)
                await self._refresh_router_models()
                continue
            except UserError as e:
                return False, e
            if not started:
                return False, None  # running already
            if remote:
                self._remote_mine[model_id] = time.monotonic()  # (this machine's load, not theirs)
            self._load_sent[model_id] = time.monotonic()
            self._load_reasons.pop(model_id, None)
            self._lost_loans.pop(model_id, None)
            if gen != self._unload_gen:
                await self._ask_unload(client, model_id)  # Unload was pressed while llama.cpp took the load
            return True, None

    async def unload_model(self) -> str:
        """Unload the model. While a reply is using it, Unload waits until the reply is finished:
        the answer is a sentence that says so ("" when the model is unloaded now)."""
        if self._model_busy():
            self._after_work("model", self.unload_model)
            return MSG_UNLOAD_LATER
        self._deferred.pop("model", None)
        self._unload_gen += 1  # (also stops a model switch that is under way, see _load)
        self._loading_target = ""
        self._lost_loans.clear()  # (it doesn't load again by itself now, so nothing may say so)
        client = self._router_client()
        if client is None:
            return ""
        selected = self.config.get()["lastModelId"]
        for mid, rm in list(self._router_models.items()):
            # (On the other machines: the selected model and the ones this machine loaded there,
            # not what their own user is using.)
            if rm.status in _RUNNING and (not engines_mod.is_remote(mid) or mid == selected or mid in self._remote_mine):
                await self._ask_unload(client, mid)
        await self._refresh_router_models()
        return ""

    async def reload_model(self) -> str:
        """Reload the selected model: unload it, wait until it is gone, then load it again, so
        it starts afresh with what applies now (the machines paired since it loaded, its
        settings). While a reply is using it, that waits until the reply is finished (the answer
        says so; "" when the reload starts now). A model on another machine reloads there."""
        mid = self.config.get()["lastModelId"]
        if not mid:
            raise UserError("No model is selected. Pick one first.")
        if self._model_busy():
            self._after_work("model", self.reload_model)
            return MSG_RELOAD_LATER
        await self.unload_model()
        await self._wait_unloaded(time.monotonic() + UNLOAD_WAIT_SECONDS)
        if self.config.get()["lastModelId"] != mid:  # (another model was picked meanwhile)
            return ""
        await self._refresh_router_models()
        self._begin_load(mid)
        return ""

    async def _prepare_load_for_machine(self, model_id: str) -> Optional[str]:
        """Before a paired machine loads one of this machine's models (the router gate): write
        presets.ini again when nothing runs here, so the model uses the machines paired since it
        was written (it isn't rewritten while a model runs: _pool_changed). Returns why this
        machine won't load it (too big), or None."""
        try:
            if not any(rm.status in _RUNNING for rm in self._router_models.values()) \
                    and await asyncio.to_thread(self._write_presets) and self._router_client() is not None:
                await self._refresh_router_models(reload=True)
        except Exception:  # noqa: BLE001 - the load goes ahead with the model list as it was
            log.warning("could not update the model list before another machine's load", exc_info=True)
        return self._load_refusal(model_id)

    # -- the council's models (Oracle 2.3, oracle.council) ------------------------------------

    def _room(self, model_id: str = "") -> int:
        """How many models the llama.cpp of ``model_id``'s machine may keep loaded together. The
        other machines: one at a time, as far as this machine knows (their own Oracle decides)."""
        if engines_mod.is_remote(model_id):
            return 1
        sup = self.supervisor
        n = getattr(sup, "models_max", 1) if sup is not None else 1
        return max(1, n) if isinstance(n, int) and not isinstance(n, bool) else 1

    def _holds_block(self, model_id: str) -> bool:
        """Loading ``model_id`` now would need the room of a model the council holds."""
        held = [mid for mid in self._holds if mid != model_id and self._same_machine(mid, model_id)]
        return bool(held) and len(held) + 1 > self._room(model_id)

    async def _wait_change(self, seconds: float) -> None:
        """Wait until a model changes state or the council lets go of one (or ``seconds``)."""
        self._model_changed.clear()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._model_changed.wait(), seconds)

    def _let_go(self, model_id: str) -> None:
        n = self._holds.get(model_id, 0) - 1
        if n > 0:
            self._holds[model_id] = n
        else:
            self._holds.pop(model_id, None)
        self._model_changed.set()  # (wakes the loads that waited for the room)

    @contextlib.asynccontextmanager
    async def _hold_model(self, model_id: str) -> AsyncIterator[None]:
        """``oracle.council.Hooks.hold``: load ``model_id`` for the council and keep it loaded
        until the block ends. Raises UserError when it can't be loaded."""
        await self._bring_up(model_id, hold=True)
        try:
            yield
        finally:
            self._let_go(model_id)

    async def _bring_up(self, model_id: str, *, hold: bool = False) -> None:
        """Load ``model_id`` for the council and wait until it is ready. Unloads only models that
        neither the council nor a reply being written uses, as few as the room needs; while
        there is no room, it waits. ``hold``: the model is held from the moment its load is
        under way (see _hold_model; on an error it isn't held)."""
        if not model_id:
            raise UserError(chats_mod.NO_MODEL)
        if not self._server_path():
            raise UserError("llama.cpp isn't installed yet. Open Settings → llama.cpp to install it.")
        name = self._model_name(model_id)
        gen = self._unload_gen
        deadline = time.monotonic() + LOAD_WAIT_SECONDS
        held = asked = False

        def wanted() -> bool:
            return not self._stopping and gen == self._unload_gen

        try:
            while True:
                if self._stopping:
                    raise UserError(chats_mod.CLOSING, 503)
                if gen != self._unload_gen:
                    raise UserError(MSG_COUNCIL_UNLOADED)
                if time.monotonic() > deadline:
                    raise UserError("The model is taking too long to load. Try again, or pick a smaller model.")
                sup = self.supervisor
                if sup is not None and sup.state == "error":
                    raise UserError(_brief(sup.message) or "llama.cpp has stopped. Try Settings → llama.cpp → Restart.")
                client = self._router_client()
                if sup is None or sup.state != "running" or client is None:
                    await self._wait_change(HOLD_POLL_SECONDS)
                    continue
                rm = self._router_models.get(model_id)
                if rm is None:
                    await self._refresh_router_models(reload=not engines_mod.is_remote(model_id))
                    rm = self._router_models.get(model_id)
                    if rm is None and engines_mod.is_remote(model_id):
                        raise llamasrv.ModelLost(self._machine_away(model_id), 503)
                    if rm is None:
                        raise UserError(MSG_COUNCIL_GONE.format(model=name))
                if rm.status in ("loaded", "sleeping"):
                    if hold and not held:
                        self._holds[model_id] = self._holds.get(model_id, 0) + 1
                        held = True
                    return  # (the router wakes a sleeping model on the request)
                if asked and rm.failed and rm.status != "loading":
                    reason = self._load_reason(model_id)
                    raise UserError(f"{name} couldn't be loaded. {reason}" if reason
                                    else MSG_COUNCIL_CANT_LOAD.format(model=name))
                if rm.status != "loading" or not asked:
                    async with self._load_lock:
                        rm = self._router_models.get(model_id)
                        if rm is not None and rm.status not in ("loaded", "sleeping"):
                            running = {mid for mid, r in self._router_models.items()
                                       if r.status in _RUNNING and self._same_machine(mid, model_id)}
                            held_here = {mid for mid in self._holds if self._same_machine(mid, model_id)}
                            in_use = (held_here | (self.chat_manager.models_in_use() & running)) - {model_id}
                            if len(in_use) + 1 <= self._room(model_id):
                                if hold and not held:
                                    self._holds[model_id] = self._holds.get(model_id, 0) + 1
                                    held = True
                                if rm.status != "loading":
                                    rm.failed, rm.exit_code = False, None
                                    accepted, error = await self._switch_to(
                                        model_id, wanted, gen, keep=frozenset(in_use), room=self._room(model_id))
                                    if error is not None:
                                        raise error
                                    if accepted and rm.status not in ("loaded", "sleeping"):
                                        rm.status, rm.load_progress = "loading", 0.0
                                        self._emit()
                                asked = True
                await self._wait_change(HOLD_POLL_SECONDS)
                if not self._sse_connected:
                    await self._refresh_router_models()
        except BaseException:
            if held:
                self._let_go(model_id)
            raise

    async def _ensure_loaded(self) -> None:
        """Called by the chat manager before generating: wait until the selected model (read
        again on every pass, since the user may pick another one meanwhile) is ready."""
        if not self.config.get()["lastModelId"]:
            raise UserError("No model is selected yet. Pick one with the model button next to Send.")
        if not self._server_path():
            raise UserError("llama.cpp isn't installed yet. Open Settings → llama.cpp to install it.")
        deadline = time.monotonic() + LOAD_WAIT_SECONDS
        kicks: dict[str, int] = {}  # model id -> loads started for this message
        kicked_at: dict[str, int] = {}  # model id -> self._unload_gen when it was last started
        while time.monotonic() < deadline:
            mid = self.config.get()["lastModelId"]
            if not mid:
                raise UserError("No model is selected yet. Pick one with the model button next to Send.")
            sup = self.supervisor
            if sup and sup.state == "error":
                raise UserError(_brief(sup.message)
                                or "llama.cpp has stopped. Try Settings → llama.cpp → Restart.")
            rm = self._router_models.get(mid)
            if rm and rm.status in ("loaded", "sleeping"):
                return  # (the router wakes a sleeping model on the request)
            if self._holds_block(mid):
                # The council is using the room this model needs: wait until it lets go (that time
                # doesn't count against the wait for the load itself).
                await self._wait_change(HOLD_POLL_SECONDS)
                deadline = max(deadline, time.monotonic() + LOAD_WAIT_SECONDS)
                continue
            n = kicks.get(mid, 0)
            if rm and rm.failed and n and rm.status not in ("loading", "loaded"):
                key = engines_mod.split_id(mid)[1]
                loan = self._lost_loans.get(mid)
                if loan is not None:
                    raise UserError(loan.text(self._model_name(mid)))
                reason = self._load_reason(mid)
                if reason:
                    raise UserError(f"{self._model_name(mid)} couldn't be loaded. {reason}")
                where = (self._machine_name(key) or "that machine") if key else "your PC"
                raise UserError(f"{self._model_name(mid)} couldn't be loaded. It may need more memory than "
                                f"{where} has free. Try a smaller model, or see Settings → Logs.")
            if sup and sup.state == "running" and sup.client and (rm is None or rm.status != "loading"):
                if rm is None:
                    # (A model on another machine: only listed again, this machine's presets stay.)
                    await self._refresh_router_models(reload=not engines_mod.is_remote(mid))
                    rm = self._router_models.get(mid)
                    if rm is None and engines_mod.is_remote(mid):
                        raise llamasrv.ModelLost(self._machine_away(mid), 503)
                    if rm is None:
                        raise UserError("The selected model can't be found any more. Pick another model.")
                if rm.status not in ("loading", "loaded", "sleeping"):
                    if n and kicked_at.get(mid) != self._unload_gen:
                        raise UserError("The model was unloaded before it finished loading. Send your message "
                                        "again to load it.")
                    if n >= LOAD_KICKS:
                        raise UserError(f"{self._model_name(mid)} stopped loading several times. Try again, or "
                                        "see Settings → Logs.")
                    kicks[mid] = n + 1
                    kicked_at[mid] = self._unload_gen
                    await self._load(mid)
                    continue
            self._model_changed.clear()
            try:
                await asyncio.wait_for(self._model_changed.wait(), 2.0)
            except asyncio.TimeoutError:
                await self._refresh_router_models()
        raise UserError("The model is taking too long to load. Try again, or pick a smaller model.")

    def _request_options(self, model_id: str) -> dict[str, Any]:
        """Sampling settings sent with each chat request: the catalog's recommended values for a
        downloaded catalog model, overridden by the user's own settings for the model. (Folder
        models also have them in their preset; downloaded models don't, see _write_presets.)"""
        inner = engines_mod.split_id(model_id)[0]  # (a model on another machine: its own id there)
        s: dict[str, Any] = models_mod.catalog_defaults(inner) if _is_download_id(inner) else {}
        s.update(self.config.get()["models"].get(model_id, {}))
        out: dict[str, Any] = {}
        for key, field in (("temperature", "temperature"), ("topP", "top_p"), ("topK", "top_k"),
                           ("minP", "min_p"), ("presencePenalty", "presence_penalty")):
            v = s.get(key)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                continue
            out[field] = int(v) if key == "topK" else float(v)
        return out

    async def _complete(self, model_id: str, messages: list[dict],
                        on_delta: Callable[[str, str], None], *, extra: Optional[dict] = None) -> dict:
        """One chat request. ``extra`` (fields of a step of the tool loop: tools, tool_choice,
        max_tokens, presence_penalty, ...) goes over the model's sampling settings."""
        client = self._router_client()
        if client is None:
            raise llamasrv.ModelLost("llama.cpp isn't running. Try Settings → llama.cpp → Restart.", 503)
        options = self._request_options(model_id)
        if extra:
            options.update(extra)
        # (counted for the live monitor: one streamed piece is about one token)
        began = time.monotonic()
        with monitor_mod.tracking(model_id, self.activity) as (tick, done):
            def counted(content: str, reasoning: str) -> None:
                tick()
                if on_delta is not None:
                    on_delta(content, reasoning)

            try:
                result = await client.chat_stream(model_id, messages, options=options, on_delta=counted)
            except UserError as e:
                if isinstance(e, llamasrv.ModelLost) and not isinstance(e, llamasrv.ModelBroken):
                    self._poll_wake.set()  # (the list may still say "loaded": look now, not in 15 seconds)
                    raise
                loan = self._lost_loans.get(model_id)
                if loan is None or loan.at < began:
                    if isinstance(e, llamasrv.ModelBroken) and not await self._load_afresh(model_id, began):
                        raise UserError(f"{e.message} {MSG_LOADS_AGAIN}", e.status) from e
                    raise
                # ("Compute error", for example: the memory went away in the middle of it.)
                raise llamasrv.ModelLost(loan.text(self._model_name(model_id)), 503) from e
            done(result.get("stats") if isinstance(result, dict) else None)
            return result

    async def _load_afresh(self, model_id: str, began: float) -> bool:
        """The model stopped a request that ``began`` then with "Compute error". It is listed as loaded
        but may answer nothing any more (llamasrv.ModelBroken; on Delphi eight messages in a row
        got only that error, 2026-12-20). So it is unloaded, and the next one who needs it loads it.
        False: that was tried a moment ago already, so the reply shouldn't wait for it again."""
        at, again = self._broken.get(model_id, (-math.inf, True))
        if at >= began:
            return again  # (several replies were using it, and another one was here first)
        now = time.monotonic()
        again = now - at > BROKEN_SECONDS
        self._broken[model_id] = (now, again)
        log.warning("%s stopped with a compute error: unloading it%s", model_id, "" if again else ", again")
        rm = self._router_models.get(model_id)
        if rm is not None and rm.status in _RUNNING:
            rm.status, rm.load_progress = "unloaded", 0.0  # (at once: the next message must not go to it)
        client = self._router_client()
        if client is not None:
            await self._ask_unload(client, model_id)
        return again

    async def set_model_settings(self, model_id: str, settings: ModelSettings) -> Model:
        if not isinstance(settings, dict):
            raise UserError("Settings must be an object.")
        clean = _clean_model_settings(settings)
        if not await self._known_model(model_id):
            raise NotFound("That model isn't on this PC any more.")
        if engines_mod.is_remote(model_id):
            # (How it loads is set on its own machine; the sampling settings and the system prompt
            # go with each request from here.)
            clean = {k: v for k, v in clean.items() if k in _REMOTE_KEYS}  # type: ignore[assignment]
        self.config.update(lambda c: c["models"].__setitem__(model_id, clean))
        changed = await asyncio.to_thread(self._write_presets)
        if changed and self._router_client() is not None:
            if self._model_busy() and model_id in self._router_models \
                    and self._router_models[model_id].status in _RUNNING:
                # llama.cpp would reload the model under the reply: the new settings apply once
                # the reply is finished (they are saved already).
                self._after_work(f"settings:{model_id}", lambda: self._apply_model_settings(model_id))
                return await self._model_entry(model_id)
            await self._apply_model_settings(model_id)
        return await self._model_entry(model_id)

    # -- speed modes and their comparison (Oracle 3.10, oracle.speed) ------------------------

    def _speed_checked(self, model_id: str, s: ModelSettings) -> ModelSettings:
        """The model's settings with the speed mode it loads with: the one being tried, else its
        own; none when this llama.cpp build lacks an option of it (blocking the first time)."""
        trial = self._speed_trial
        mode = trial[1] if trial is not None and trial[0] == model_id else (s or {}).get("speed") or ""
        if mode in speed_mod.STORED and mode not in speed_mod.supported(self._server_path() or ""):
            log.warning("this llama.cpp build doesn't have the options of the speed mode %s", mode)
            mode = ""
        out = {k: v for k, v in (s or {}).items() if k != "speed"}
        if mode in speed_mod.STORED:
            out["speed"] = mode
        return out  # type: ignore[return-value]

    async def speed_state(self) -> dict[str, Any]:
        """GET /api/models/speed: {"running", "modelId", "mode", "step", "steps", "rows",
        "fastest", "message", "supported"}."""
        modes = await asyncio.to_thread(speed_mod.supported, self._server_path() or "")
        return {**self._speed_state, "supported": [m for m in speed_mod.MODES if m in modes]}

    async def start_speed_test(self, model_id: str) -> dict[str, Any]:
        """Load the selected model once in every mode and time the same tasks. Only when nothing
        else uses a model; a message that comes meanwhile ends it."""
        if self._speed_task is not None and not self._speed_task.done():
            raise UserError("A comparison is already running.", 409)
        if engines_mod.is_remote(model_id):
            raise UserError("This model runs on another machine. Compare its speeds in Oracle there.", 409)
        if not await self._known_model(model_id):
            raise NotFound("That model isn't on this PC any more.")
        if model_id != self.config.get()["lastModelId"]:
            raise UserError("Choose this model for your chats first, then compare its speeds.", 409)
        if self._model_busy() or not self._model_free():
            raise UserError("The model is in use right now. Try again when the reply is finished.", 409)
        if self._router_client() is None:
            raise UserError("llama.cpp isn't running. Try Settings → llama.cpp → Restart.", 503)
        modes = await asyncio.to_thread(speed_mod.supported, self._server_path() or "")
        if len(modes) < 2:
            raise UserError("This llama.cpp build doesn't have the speed modes. Update llama.cpp in Settings.", 409)
        order = [m for m in speed_mod.MODES if m in modes]
        self._speed_state = {"running": True, "modelId": model_id, "mode": order[0], "step": 0,
                             "steps": len(order) * len(speed_mod.TASKS), "rows": [], "fastest": "", "message": ""}
        self._speed_task = self._spawn(self._compare_speeds(model_id, order))
        return await self.speed_state()

    async def stop_speed_test(self) -> dict[str, Any]:
        task = self._speed_task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait([task])
        return await self.speed_state()

    async def _compare_speeds(self, model_id: str, modes: list[str]) -> None:
        state = self._speed_state
        kept: Optional[list[speed_mod.Sample]] = None
        try:
            for mode in modes:
                state["mode"] = mode
                await self._load_speed(model_id, mode)
                try:
                    await self._speed_sample(model_id, speed_mod.WARM_UP)  # (the first one after a load is slower)
                    samples = []
                    for task in speed_mod.TASKS:
                        samples.append(await self._speed_sample(model_id, task))
                        state["step"] += 1
                    found = speed_mod.row(mode, samples, kept)
                except ValueError:
                    if kept is None:
                        raise UserError("The model wrote nothing that could be timed.") from None
                    continue
                if kept is None:
                    kept = samples
                state["rows"].append(found)
            state["fastest"] = speed_mod.fastest(state["rows"])
        except asyncio.CancelledError:
            state["message"] = "The comparison was stopped."
        except UserError as e:
            state["message"] = e.message
        except Exception:  # noqa: BLE001 - the model must get its own mode back
            log.exception("the speed comparison failed")
            state["message"] = "The comparison didn't work this time."
        finally:
            self._speed_trial = None
            state["running"] = False
            if not self._stopping:
                self._after_work(f"speed:{model_id}", lambda: self._reapply(model_id))

    async def _reapply(self, model_id: str) -> None:
        if await asyncio.to_thread(self._write_presets):
            await self._apply_model_settings(model_id)

    async def _load_speed(self, model_id: str, mode: str) -> None:
        self._speed_alone(model_id)
        self._speed_trial = (model_id, mode)
        await self._reapply(model_id)
        deadline = time.monotonic() + LOAD_WAIT_SECONDS
        started = False
        while time.monotonic() < deadline:
            self._speed_alone(model_id)
            rm = self._router_models.get(model_id)
            if rm is not None and rm.status in ("loaded", "sleeping") and not self._oracle_unloads:
                return
            if rm is not None and rm.failed:
                raise UserError(f"The model couldn't load in the mode {speed_mod.NAMES[mode]}.")
            if rm is not None and rm.status == "unloaded" and not started:
                started = True
                self._begin_load(model_id)
            await self._wait_change(0.5)
            await self._refresh_router_models()  # (the event stream may be down)
        raise UserError("The model took too long to load.")

    def _speed_alone(self, model_id: str) -> None:
        """The person comes first: a reply or another model ends the comparison."""
        if self.chat_manager.busy() or self._model_busy() or self.config.get()["lastModelId"] != model_id:
            raise UserError("The comparison stopped because the model was needed for something else.")

    async def _speed_sample(self, model_id: str, task: str) -> speed_mod.Sample:
        self._speed_alone(model_id)
        client = self._router_client()
        if client is None:
            raise UserError("llama.cpp stopped during the comparison.")
        began = time.perf_counter()
        first = 0.0

        def heard(content: str, reasoning: str) -> None:
            nonlocal first
            if not first and (content.strip() or reasoning.strip()):
                first = time.perf_counter() - began

        result = await client.chat_stream(model_id, [{"role": "user", "content": task}], options=dict(speed_mod.OPTIONS),
                                          on_delta=heard)
        total = time.perf_counter() - began
        self._speed_alone(model_id)  # (another request at the same time makes the numbers worthless)
        stats = result.get("stats") if isinstance(result.get("stats"), dict) else {}
        return speed_mod.Sample(int(stats.get("completionTokens") or 0), first, total)

    async def set_model_context(self, model_id: str, size: int) -> dict[str, Any]:
        """The Context button of the message box: change the context size of ``model_id`` and
        keep its other settings. ``size``: 0 = Auto, -1 = the model's maximum, else 1024 or more
        tokens (no more than the model's maximum when that is known). A loaded model loads again
        with it: now, or once the reply that uses it is finished (``notice`` says so)."""
        key = engines_mod.split_id(model_id)[1]
        if key:
            name = self._machine_name(key) or "that machine"
            raise UserError(f"This model runs on {name}. Change its context size there (Settings → Models).")
        if not isinstance(size, int) or isinstance(size, bool) or not (size in (0, -1) or MIN_CONTEXT <= size <= llamasrv.INT_MAX):
            raise UserError(f"The context size must be Auto, Max or a number of tokens from {MIN_CONTEXT:,}.")
        if not await self._known_model(model_id):
            raise NotFound("That model isn't on this PC any more.")
        if _is_download_id(model_id):
            await self._trained_context(model_id)
        cmax = self._context_max(model_id)
        if cmax > 0 and size > cmax:
            raise UserError(f"This model takes at most {cmax:,} tokens of context.")
        settings: dict[str, Any] = dict(self.config.get()["models"].get(model_id, {}))
        if size == 0:
            settings.pop("contextSize", None)
        else:
            settings["contextSize"] = size
        rm = self._router_models.get(model_id)
        running = rm is not None and rm.status in _RUNNING
        busy = bool(self._model_busy()) and running
        same = _context_setting(self.config.get()["models"].get(model_id, {})) == size
        model = await self.set_model_settings(model_id, settings)  # type: ignore[arg-type]
        notice = MSG_CONTEXT_AFTER_REPLY if busy and not same else ""
        return {"model": model, "notice": notice}

    def _context_max(self, model_id: str) -> int:
        """The most context the model was trained for, in tokens (0: not known)."""
        for m in self._local:
            if m.id == model_id and m.context_max > 0:
                return int(m.context_max)
        return self._trained.get(model_id, (0.0, 0))[1]

    def _no_room(self, model_id: str, n_ctx: int) -> str:
        """Why this model gets none of Oracle's own tools, and what helps (Toolkit.no_room)."""
        name, need = self._model_name(model_id), toolkit_mod.OWN_MIN_CTX
        if n_ctx >= need:
            return (f"There isn't enough context size left in this chat. Start a new chat, or give {name} a larger "
                    "context size.")
        why = f"{name} runs with a context size of {n_ctx:,} tokens, and Oracle's tools need at least {need:,}."
        cmax = self._context_max(model_id)
        if 0 < cmax < need:
            return f"{why} That is more than this model takes, so choose another model for it."
        size = "Max" if 0 < cmax < 16384 else "16K or more"
        key = engines_mod.split_id(model_id)[1]
        if key:
            return f"{why} Choose {size} for it on {self._machine_name(key) or 'that machine'} (Settings → Models)."
        return f"{why} Choose {size} with the Context button of the message box."

    async def _apply_model_settings(self, model_id: str) -> None:
        """Let llama.cpp read the model list again after the settings of ``model_id`` changed."""
        if self._router_client() is not None:
            was_loaded = self._router_models.get(model_id)
            was = was_loaded.status if was_loaded else ""
            if was in _RUNNING:
                # llama.cpp unloads a running model whose settings changed when it reads the model
                # list again, and answers once the model is gone: that is Oracle's doing, not a crash.
                self._oracle_unloads[model_id] = time.monotonic()
            await self._refresh_router_models(reload=True)
            if self._oracle_unloads.pop(model_id, None) is not None:
                # It is still running (these settings need no reload): show what llama.cpp reports.
                await self._refresh_router_models()
            if was in ("loaded", "loading") and model_id == self.config.get()["lastModelId"]:
                self._begin_load(model_id)

    async def _model_entry(self, model_id: str) -> Model:
        for m in await self.models():
            if m["id"] == model_id:
                return m
        raise NotFound()

    async def rescan_models(self) -> None:
        self._spawn(self._rescan(force_reload=True))

    async def find_models(self) -> dict[str, Any]:
        # One search at a time: a second page asking meanwhile gets the same answer. The search
        # is bounded in time by models.find_model_folders() and outlives a caller that went away.
        while True:
            task = self._find_task
            if task is None or task.done():
                break
            if not self._find_cancel.is_set():
                return await asyncio.shield(task)
            await asyncio.wait([task])  # a cancelled search is ending: start afresh after it
        self._find_cancel = threading.Event()
        cfg = self.config.get()
        task = self._find_task = self._spawn(models_mod.find_model_folders(
            list(cfg["settings"]["modelFolders"]),
            # Never offered: llama.cpp's download cache (the router lists those models itself)
            # and Oracle's own data folder.
            [models_mod.hf_cache_dir(), str(self.paths.data_dir)],
            cancel=self._find_cancel))
        return await asyncio.shield(task)

    async def cancel_find_models(self) -> None:
        self._find_cancel.set()

    async def list_folder(self, path: str) -> dict[str, Any]:
        return await models_mod.list_folder(path)

    async def _rescan_loop_once(self) -> None:
        await asyncio.sleep(0.5)
        await self._rescan(force_reload=False)

    async def _rescan(self, force_reload: bool) -> None:
        # One scan at a time, each with the folder list current when it starts: an older, slower
        # scan can't overwrite the result of a newer one.
        async with self._rescan_lock:
            cfg = self.config.get()
            folders = cfg["settings"]["modelFolders"]
            try:
                found = await models_mod.scan(folders, [models_mod.hf_cache_dir()])
            except Exception:  # noqa: BLE001
                log.exception("model scan failed")
                return
            self._local = found
            try:
                models_mod.save_scan_cache(self.paths.models_cache, found)
            except (OSError, ValueError):
                log.warning("could not save the model list", exc_info=True)
            changed = await asyncio.to_thread(self._write_presets)
            if (changed or force_reload) and self.supervisor and self.supervisor.client:
                await self._refresh_router_models(reload=True)
            self._emit()

    # ------------------------------------------------------------------
    # machines (oracle.cluster)
    # ------------------------------------------------------------------

    def _use_pool(self, s: ModelSettings, size: int, moe: bool, lent: int) -> bool:
        """Does a model run across the other machines? "pool" and "local" say so; "auto" (the
        default) uses them when it wouldn't run well on this machine alone. An MoE model that
        fits here with its experts on the CPU stays here: that is quick, the network is not."""
        placement = (s or {}).get("placement") or "auto"
        if placement in ("local", "pool"):
            return placement == "pool"
        if not size or not self._hw or not lent:
            return False
        if models_mod.fits_mac_alone(size, self._hw) and not split_mod.roomy((s or {}).get("contextSize")):
            return False  # (close to the limit: alone is much quicker than over the network)
        here, _ = models_mod.fit_verdict(size, moe, self._hw)
        return not (here == "gpu" or (moe and here in ("partial", "cpu")))

    def _borrows_from(self, model_id: str) -> str:
        """The machines whose memory a model here uses, for a sentence ("": none)."""
        plan = self._plans.get(model_id)
        return split_mod._join([use.name for use in plan.uses]) if plan is not None else ""

    def _load_reason(self, model_id: str) -> str:
        """Why llama.cpp couldn't load this model just now, in words for the person ("" when it doesn't say,
        or the model is on another machine, whose log isn't here)."""
        if model_id not in self._load_reasons and not engines_mod.is_remote(model_id):
            reason = llamasrv.load_failure(self.server_log.tail(2000), model_id)
            if not reason:
                return ""  # (its last lines may still be on their way: looked for again)
            log.warning("%s couldn't be loaded: %s", model_id, reason)
            self._load_reasons[model_id] = reason
        return self._load_reasons.get(model_id, "")

    def _load_refusal(self, model_id: str) -> Optional[str]:
        """Why this machine won't load ``model_id`` ("" / None: it may): the model is too big for
        it, with the memory its other machines lend it now. llama.cpp would load it anyway and stop
        partway through an answer with "Compute error" when the memory runs out (GPT-OSS 120B,
        65 GB, on a 64 GB Mac mini, 2026-12-20). "This machine" (placement "local") in the model's
        settings tries anyway; a model on another machine is that machine's to check."""
        if engines_mod.is_remote(model_id) or not self._hw:
            return None
        s = self.config.get()["models"].get(model_id, {}) or {}
        if s.get("placement") == "local":
            return None
        size, moe, name = 0, False, ""
        for m in self._local:
            if m.id == model_id:
                size, moe, name = m.size_bytes, m.moe, m.name
                break
        else:
            rm = self._router_models.get(model_id)
            if rm is None:
                return None
            size = _file_size(rm.path)
            cat = models_mod.catalog_entry(model_id)
            low = model_id.lower()
            moe = "a3b" in low or "moe" in low or bool(cat and "moe" in cat.get("tags", []))
            name = models_mod.friendly_from_router_id(model_id)[0]
        if not size:
            return None
        lent = self.cluster.lent_bytes() if self.cluster.endpoints() else 0
        fit, _ = models_mod.fit_verdict(size, moe, self._hw, lent)
        if fit != "too-big":
            return None
        need = round(models_mod.needed_bytes(size) / 1e9)
        where = "these machines together" if lent else ("this Mac" if models_mod._is_mac(self._hw) else "this PC")
        return (f"{name or 'This model'} is {llamasrv.TOO_BIG_MARK} on {where}: it needs about {need} GB of "
                "memory for models. Pick a smaller model, or let your other machines lend their memory "
                "(Settings \u2192 Machines). To try anyway, set \"Where it runs\" to \"This machine\" in "
                "Settings \u2192 Models.")

    def _pool_changed(self) -> None:
        """The machines a model can use changed: write presets.ini again now, unless a model is
        running (llama.cpp would unload one whose section changed); then it is done right before
        the next load (_switch_to)."""
        if not self._stopping:
            self._spawn(self._apply_pool())
            self._spawn(self._sync_remotes())

    def _lender_lost(self, helper: cluster_mod.Helper) -> None:
        """A machine ended its loan (HelperLink._lost). A model here that was using it can't answer
        any more, though llama.cpp lists it as loaded until the next message fails. So it is
        unloaded now, the person is told why, and it is loaded again once that machine is back."""
        now = time.monotonic()
        hit = [mid for mid, rm in self._router_models.items()
               if rm.status in _RUNNING and not engines_mod.is_remote(mid) and mid in self._plans
               and mid not in self._oracle_unloads  # (one model has several tunnels: they all end)
               and any(use.id == helper.id for use in self._plans[mid].uses)]
        if not hit or self._stopping:
            return  # (llama.cpp only asked what is there)
        for mid in hit:
            log.warning("%s used the memory of %s, which is gone: unloading it", mid, helper.name)
            lately = [t for t in self._losses.get(mid, ()) if now - t < LOSSES_SECONDS] + [now]
            self._losses[mid] = lately
            self._lost_loans[mid] = _LostLoan(helper.id, helper.name, now, time.time(), len(lately) >= LOSSES_MAX)
            self._oracle_unloads[mid] = now  # (from now on its end is no crash of the model's own)
            rm = self._router_models[mid]
            rm.status, rm.load_progress = "unloaded", 0.0  # (at once: the next message must not go to it)
        self._model_changed.set()
        self._spawn(self._after_loss(hit, self._unload_gen))

    async def _after_loss(self, models: list[str], gen: int) -> None:
        client = self._router_client()
        for mid in models:
            if client is not None:
                await self._ask_unload(client, mid)
            else:
                self._oracle_unloads.pop(mid, None)  # (llama.cpp is restarting: nothing runs)
        self._emit()
        mid = self.config.get()["lastModelId"]
        if mid not in models:
            return
        loan = self._lost_loans.get(mid)
        ready = 0
        while loan is not None and not loan.often and time.monotonic() - loan.at < LENDER_BACK_SECONDS:
            await asyncio.sleep(LENDER_LOOK_SECONDS)
            # Not when the person unloaded it or chose another model, and not when a message loads it already.
            if self._stopping or gen != self._unload_gen or self.config.get()["lastModelId"] != mid \
                    or self._lost_loans.get(mid) is not loan \
                    or any(rm.status in _RUNNING and not engines_mod.is_remote(other)
                           for other, rm in self._router_models.items()):
                return
            # (Twice in a row: a Mac that wakes up for a moment in its sleep isn't back.)
            ready = ready + 1 if self._lender_back(loan) else 0
            if ready >= 2:
                log.info("%s lends its memory again: loading %s", loan.name, mid)
                self._begin_load(mid)
                return

    def _lender_back(self, loan: _LostLoan) -> bool:
        """Has that machine said since the loss that a model here can use its memory?"""
        link = self.cluster.links.get(loan.machine)
        return link is not None and link.last_seen > loan.wall and link.ready(self._engine_tag())

    async def _wait_for_lender(self, model_id: str, wanted: Callable[[], bool]) -> None:
        """Before a model whose lender went away is loaded again: give that machine a moment to
        come back (its Oracle updates itself in about half a minute). Longer when the model
        doesn't fit without it; both count from the loss. Afterwards it is loaded with what there is."""
        loan = self._lost_loans.get(model_id)
        if loan is None:
            return
        while wanted() and not self._lender_back(loan):
            link = self.cluster.links.get(loan.machine)
            if link is None or not link.helper.enabled:
                return  # (removed or switched off here: it won't come back)
            alone = link.last_seen > loan.wall or not link.online  # (only then is what it lends known again)
            fits = alone and self._load_refusal(model_id) is None
            if time.monotonic() - loan.at > LENDER_WAIT_SECONDS[0 if fits else 1]:
                return
            link.poke()
            await asyncio.sleep(min(1.0, LENDER_LOOK_SECONDS))

    async def _apply_pool(self) -> None:
        if any(rm.status in _RUNNING for rm in self._router_models.values()):
            self._emit()
            return
        if await asyncio.to_thread(self._write_presets) and self._router_client() is not None:
            await self._refresh_router_models(reload=True)
        self._emit()

    def _engine_tag(self) -> str:
        """The llama.cpp build this machine runs ("b8492"), "" for a program chosen by hand."""
        cfg = self.config.get()
        if cfg["settings"].get("engineBackend") == "custom":
            return ""
        tag = str(cfg["engine"].get("tag") or "")
        return tag if re.fullmatch(r"b\d+", tag) else ""

    def _engine_backend(self) -> str:
        return str(self.config.get()["engine"].get("backend") or "")

    # -- the models on the other machines (Oracle 2.9, oracle.engines) ------------------------

    def _own_router(self) -> Optional[tuple[int, str]]:
        """This machine's llama-server for the machines it lends itself to: (port of the gate in
        front of it, its key) while it runs and is the one Oracle started (see upstream), else
        None. The gate (oracle.gateway.routergate) lets through only what they need."""
        up = self.upstream()
        if up is None or not self._gate.port:
            return None
        return self._gate.port, up[1]

    # -- Oracle 3.0: one set of chats on every machine (oracle.sync) -------------------------

    async def _home_for_machine(self, user: cluster_mod.User) -> Optional[tuple[int, str]]:
        """For a machine that paired with this one: (port of the gate in front of this Oracle's
        API, the token of the paired device it uses here), or None while this machine doesn't
        share its chats with it (Settings → Machines, or its device was removed on the Devices page).
        The device is made the first time that machine asks."""
        settings = self.config.get()["settings"]
        if settings.get("shareChats") is not True or not self._home_gate.port or self.gateway is None:
            return None
        devices = self.gateway.auth.devices
        if devices.read_only:
            return None
        lock = self._home_locks.setdefault(user.id, asyncio.Lock())
        async with lock:
            if user.home_token and user.home_device:
                if user.home_device in devices:
                    return self._home_gate.port, user.home_token
                return None  # (removed on the Devices page: that machine no longer sees the chats)
            token, device = await devices.add(f"{user.name} (Oracle)", "app", "linked machine")
            user.home_token, user.home_device = token, device["id"]
            self.cluster.save()
            log.info("sharing this machine's chats with %s", user.name)
            return self._home_gate.port, token

    def _reshare(self) -> None:
        """“Share this machine's chats” was switched on: a machine whose device here was removed on
        the Devices page gets a new one the next time it asks (switching sharing off and on again
        is how the user shares the chats with it again)."""
        devices = self.gateway.auth.devices if self.gateway is not None else None
        if devices is None or devices.read_only:
            return
        gone = [u for u in self.cluster.store.users.values() if u.home_device and u.home_device not in devices]
        for user in gone:
            user.home_token = user.home_device = ""
        if gone:
            self.cluster.save()

    def _home_forget(self, user: cluster_mod.User) -> None:
        """A machine was removed here: the device it used for the chats goes too."""
        if user.home_device and self.gateway is not None and user.home_device in self.gateway.auth.devices:
            self._spawn(self.gateway.auth.devices.revoke(user.home_device))

    def _sharing_with(self) -> list[str]:
        """Names of the machines that can show this one's chats (their device is still paired)."""
        devices = self.gateway.auth.devices if self.gateway is not None else None
        if devices is None or self.config.get()["settings"].get("shareChats") is not True:
            return []
        # (Only those that say they show them now: Oracle 3.1.1. Using this machine's memory or
        # models isn't showing its chats.)
        return sorted(u.name for u in self.cluster.store.users.values()
                      if u.home_token and u.home_device and u.home_device in devices
                      and self.cluster.user_chats.get(u.id) is True)

    def is_machine_device(self, device_id: str) -> bool:
        """The gateway: is this paired device one that another machine's Oracle uses here?"""
        return bool(device_id) and any(u.home_device == device_id and u.home_token
                                       for u in self.cluster.store.users.values())

    def home_link(self) -> Optional[sync_mod.HomeLink]:
        """The gateway: the home whose chats this machine shows now (it answers the requests
        about them, see oracle.gateway.linked), or None."""
        return self.sync.link()

    def home_down(self) -> None:
        """The gateway: the home didn't answer a request (look again at once)."""
        link = self.cluster.links.get(self.sync.home_id())
        if link is not None:
            link.poke()
        self.sync.poke()

    def _busy_for_moving(self, chat_id: str) -> bool:
        """A chat that can't move to the home now: a reply is being written in it, or it is a
        thread still at work here."""
        if self.chat_manager.generating(chat_id):
            return True
        try:
            summary = next((c for c in self.chat_store.list() if c["id"] == chat_id), None)
        except Exception:  # noqa: BLE001
            return True
        thread = summary.get("thread") if summary else None
        return isinstance(thread, dict) and thread.get("state") in THREAD_OPEN_STATES

    async def import_chat(self, raw: Any, *, origin: Any, project_id: str = "",
                          reminders: Any = ()) -> tuple[Chat, bool]:
        """A chat from another machine (see ChatStore.import_chat): its artifacts are kept again
        here, under the new chat, and the reminders that wait in it (``reminders``: [{"message",
        "at"}]) come due here."""
        if project_id and not self.project_store.exists(project_id):
            raise NotFound(MSG_PROJECT_GONE)
        chat, new = self.chat_store.import_chat(raw, origin=origin if isinstance(origin, str) else "",
                                                project_id=project_id)
        if not new:
            return chat, False
        for item in list(reminders or ())[:sync_mod.MAX_MOVED_REMINDERS]:
            at = item.get("at") if isinstance(item, dict) else None
            if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 < at < 4e10:
                continue
            try:
                await asyncio.to_thread(self.reminder_store.add, item.get("message"), float(at),
                                        chat_id=chat["id"], chat_title=chat.get("title") or "")
            except UserError as exc:  # (an empty one, or too many wait here)
                log.warning("a reminder of a chat from another machine wasn't kept: %s", exc)
        return await self._own_artifacts(chat), True

    async def _own_artifacts(self, chat: Chat) -> Chat:
        """A chat whose messages were copied (from another machine, or a branch) gets its own
        copies of the artifacts in them; a temporary one gets none."""
        sealed: dict[str, list] = {}
        for msg in chat.get("messages") or ():
            text = msg.get("content")
            if msg.get("role") == "assistant" and isinstance(text, str) and "artifact" in text.lower() \
                    and chat.get("temporary") is not True:
                sealed[msg.get("id") or ""] = await asyncio.to_thread(
                    self.artifact_store.seal, chat["id"], msg.get("id") or "", text,
                    model_name=msg.get("modelName") or "", ended_well=not msg.get("error"))

        def change(c: Chat) -> bool:
            changed = False
            for msg in c.get("messages") or ():
                refs = sealed.get(msg.get("id") or "")
                if refs:
                    msg["artifacts"] = refs  # type: ignore[typeddict-unknown-key]
                    changed = True
                elif msg.get("artifacts"):
                    msg.pop("artifacts", None)  # type: ignore[misc]
                    changed = True
            return changed

        return await self.chat_store.patch_async(chat["id"], change)

    async def _sync_remotes(self) -> None:
        """Keep one llama.cpp client per paired machine whose models can be used now."""
        now: dict[str, engines_mod.Remote] = {}
        stale: list[llamasrv.RouterClient] = []
        for link in list(self.cluster.links.values()):
            if not link.serves_models():
                continue
            key = engines_mod.machine_key(link.helper.id)
            url = f"http://127.0.0.1:{link.router_port}"
            old = self._remotes.get(key)
            if old is not None and old.client.base_url == url and old.client.api_key == link.router_key:
                old.name = link.helper.name
                now[key] = old
                continue
            if old is not None:
                stale.append(old.client)
            now[key] = engines_mod.Remote(key=key, machine_id=link.helper.id, name=link.helper.name,
                                          client=llamasrv.RouterClient(url, link.router_key))
        for key, old in self._remotes.items():
            if key not in now:
                stale.append(old.client)
        changed = set(now) != set(self._remotes) or bool(stale)
        self._remotes = now
        for client in stale:
            with contextlib.suppress(Exception):
                await client.close()
        if changed and not self._stopping:
            await self._refresh_router_models()

    def _machine_name(self, key: str) -> str:
        """The name of the paired machine whose key is ``key`` ("" if none)."""
        r = self._remotes.get(key)
        if r is not None:
            return r.name
        h = next((h for h in self.cluster.store.helpers.values() if engines_mod.machine_key(h.id) == key), None)
        return h.name if h is not None else ""

    def _machine_away(self, model_id: str) -> str:
        """The sentence for a model whose machine can't be reached now."""
        name = self._machine_name(engines_mod.split_id(model_id)[1]) or "The machine this model is on"
        return engines_mod.MSG_MACHINE_AWAY.format(name=name)

    @staticmethod
    def _same_machine(a: str, b: str) -> bool:
        return engines_mod.split_id(a)[1] == engines_mod.split_id(b)[1]

    def _rpc_folder(self, tag: str) -> Optional[Path]:
        """A folder of llama.cpp build ``tag`` here (one with rpc-server first, then this machine's
        own build type), or None."""
        try:
            builds = [i for i in self.installer.list_installed() if i.tag == tag]
        except OSError:
            return None
        backend = self._engine_backend()
        builds.sort(key=lambda i: (cluster_mod.find_rpc_server(i.dir) is None, i.backend != backend))
        return builds[0].dir if builds else None

    def _rpc_folders(self) -> list[Path]:
        """Builds the machines that use this one need (prune must keep them)."""
        out = []
        for tag in set(self.cluster.user_tags.values()):
            folder = self._rpc_folder(tag)
            if folder is not None:
                out.append(folder)
        return out

    def _rpc_problem(self, tag: str) -> str:
        failed = self._rpc_failed.get(tag)
        if failed and time.monotonic() - failed[0] < RPC_RETRY_SECONDS:
            return failed[1]
        return ""

    def _want_rpc_build(self, tag: str) -> None:
        """A machine that uses this one runs llama.cpp ``tag``: get the same build (in the
        background; this machine's own llama.cpp stays as it is)."""
        if self._stopping or (self._rpc_task is not None and not self._rpc_task.done()):
            return
        if self._install_task is not None and not self._install_task.done():
            return  # (this machine is installing its own llama.cpp: asked again in a few seconds)
        if self._rpc_problem(tag):
            return
        self._rpc_task = self._spawn(self._get_rpc_build(tag))

    async def _get_rpc_build(self, tag: str) -> None:
        self._rpc_installing = {"tag": tag, "progress": 0.0}
        self._emit()
        try:
            if not self._hw:
                await self._detect_hardware()
            rel = await self.installer.release(tag)

            def progress(done: int, total: int, _msg: str) -> None:
                self._rpc_installing = {"tag": tag, "progress": round(done / total, 3) if total else 0.0}
                self._emit()

            inst = await self.installer.install(rel, self._engine_backend() or "auto", self._hw, progress)
            if cluster_mod.find_rpc_server(inst.dir) is None:
                self._rpc_failed[tag] = (time.monotonic(), f"llama.cpp {tag} for this computer has no RPC helper "
                                                           "program (rpc-server).")
            log.info("llama.cpp %s is ready for the machines that use this one", tag)
        except UserError as e:
            self._rpc_failed[tag] = (time.monotonic(), e.message)
            log.warning("getting llama.cpp %s for another machine failed: %s", tag, e.message)
        except Exception:  # noqa: BLE001
            log.exception("getting llama.cpp %s for another machine failed", tag)
            self._rpc_failed[tag] = (time.monotonic(), "Getting llama.cpp failed. Details are in Settings → Logs.")
        finally:
            self._rpc_installing = None
            self._emit()

    def machines(self, *, from_pc: bool) -> dict[str, Any]:
        out = self.cluster.view(from_pc=from_pc)
        out["models"] = sorted(self._pooled)
        return out

    # -- sharing the work between machines (Oracle 3.5, oracle.dispatch) -----------

    def _share_mode(self) -> str:
        mode = self.config.get()["settings"].get("shareWork")
        return mode if mode in dispatch_mod.MODES else dispatch_mod.DEFAULT_MODE

    def _own_busy(self) -> int:
        """How many replies and requests use this machine's own models right now."""
        n = sum(1 for j in self.chat_manager.jobs()
                if j["state"] == "writing" and j["model"] and not engines_mod.is_remote(j["model"]))
        n += int(getattr(self._gate, "in_flight", 0) or 0)  # (the user's other machines)
        n += gateway_proxy.requests_in_flight()  # (other apps through /v1)
        if self.screen.locked():
            n += 1
        return n

    def _own_loaded(self) -> list[dispatch_mod.Loaded]:
        sizes = {m.id: m.size_bytes for m in self._local}
        return [dispatch_mod.Loaded(model_id=mid, name=self._model_name(mid), base=mid, size=sizes.get(mid, 0))
                for mid, rm in self._router_models.items()
                if not engines_mod.is_remote(mid) and _router_state(rm) == "loaded"]

    async def _work_machines(self) -> list[dispatch_mod.Machine]:
        """This machine and each paired machine whose models can be used, as oracle.dispatch sees
        them: how busy each is now and which models it has loaded (its live reading)."""
        ours: dict[str, int] = {}
        for j in self.chat_manager.jobs():
            if j["state"] == "writing" and j["model"]:
                key = engines_mod.split_id(j["model"])[1]
                ours[key] = ours.get(key, 0) + 1
        for key, n in self._agent_out.items():
            ours[key] = ours.get(key, 0) + n
        out = [dispatch_mod.Machine(key="", name=self.cluster.name(), busy=self._own_busy(),
                                    loaded=self._own_loaded())]

        async def one(r: engines_mod.Remote) -> dispatch_mod.Machine:
            link = self.cluster.links.get(r.machine_id)
            unknown = dispatch_mod.Machine(key=r.key, name=r.name, known=False)
            if link is None:
                return unknown
            try:
                live = await asyncio.wait_for(link.live(), cluster_mod.LIVE_TIMEOUT + 0.5)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001 - then that machine isn't used
                return unknown
            snap = live.get("live") if isinstance(live, dict) and live.get("state") == "ok" else None
            models = snap.get("models") if isinstance(snap, dict) else None
            if not isinstance(models, dict):
                return unknown
            mine = ours.get(r.key, 0)
            others = models.get("forOthers")
            others = others if isinstance(others, int) and not isinstance(others, bool) else 0
            own_replies = sum(1 for x in models.get("replies") or () if isinstance(x, dict) and not x.get("machine"))
            loaded = []
            for x in models.get("loaded") or ():
                if isinstance(x, dict) and x.get("state") == "loaded" and isinstance(x.get("id"), str) and x["id"]:
                    rid = engines_mod.remote_id(x["id"], r.machine_id)
                    loaded.append(dispatch_mod.Loaded(model_id=rid, name=self._model_name(rid), base=x["id"],
                                                      size=self._router_size(rid),
                                                      context=ctx if type(ctx := x.get("context")) is int else 0))
            return dispatch_mod.Machine(key=r.key, name=r.name, busy=mine + max(0, others - mine) + own_replies,
                                        loaded=loaded)

        out.extend(await asyncio.gather(*(one(r) for r in list(self._remotes.values()))))
        return out

    def _router_size(self, mid: str) -> int:
        rm = self._router_models.get(mid)
        size = getattr(rm, "size", 0) if rm is not None else 0
        return size if isinstance(size, int) and not isinstance(size, bool) else 0

    async def _route_reply(self, model_id: str, pictures: bool) -> Optional[tuple[str, str, str]]:
        """ChatManager's ``route``: when the machine of the chat's model is busy, a free machine's
        copy of it (or, with Share the work set to "any", another loaded model) writes the reply."""
        mode = self._share_mode()
        if mode == "off" or not self._remotes:
            return None
        base, key = engines_mod.split_id(model_id)
        if key == "" and self._own_busy() <= 0:
            return None  # (the usual case: asked nobody)
        machines = await self._work_machines()
        choice = dispatch_mod.pick(model_id, base, key, machines, mode,
                                   usable=(self._model_vision if pictures else None))
        if choice is None:
            return None
        own = next((m.name for m in machines if m.key == key), "") or "Your model's machine"
        log.info("a reply goes to %s (%s): %s was busy", choice.machine, choice.model_id, own)
        return choice.model_id, choice.name, dispatch_mod.notice(choice, own, self._model_name(model_id))

    # -- agents: other programs on the /v1 API (Oracle 3.13, docs/dev/CLUSTER.md) ----------

    def _agent_name(self, agent: str) -> str:
        if agent == dispatch_mod.AGENT_HERE:
            return "A program without a key"
        return self._device_name(agent) or "A removed key"

    async def route_agent(self, agent: str, body: dict[str, Any], *,
                          failed: bool) -> Optional[dispatch_mod.AgentRoute]:
        s = self.config.get()["settings"]
        if not self._remotes or s["agentFailover" if failed else "agentShare"] is not True:
            return None
        mode = s["agentModes"].get(agent, dispatch_mod.AGENT_DEFAULT)
        if mode == "off" or (not failed and self._own_busy() <= 0):
            return None  # (the usual case: asked nobody, and nothing awaited)
        model = body.get("model")
        model = model if isinstance(model, str) else ""
        need, media = dispatch_mod.request_needs(body)
        async with self._agent_lock:  # (two at once don't both take the one free machine)
            choice = dispatch_mod.pick_for_agent(model, await self._work_machines(), mode, failed=failed, need=need,
                                                 usable=self._model_vision if media else None)
            remote = self._remotes.get(choice.key) if choice is not None else None
            if choice is None or remote is None or not remote.client.api_key:
                return None
            self._agent_out[choice.key] = self._agent_out.get(choice.key, 0) + 1
        key = choice.key
        entry = {"at": time.time(), "agent": self._agent_name(agent), "why": "down" if failed else "busy",
                 "machine": choice.machine, "model": choice.name.removesuffix(f" · {choice.machine}"),
                 "same": choice.same, "state": "running"}
        self._agent_log.appendleft(entry)
        log.info("an agent's request goes to %s (%s): %s", choice.machine, choice.model_id,
                 "llama.cpp here doesn't answer" if failed else "this machine is busy")
        finished = False

        def done(ok: bool) -> None:
            nonlocal finished
            if finished:
                return
            finished = True
            entry["state"] = "done" if ok else "failed"
            left = self._agent_out.get(key, 1) - 1
            if left > 0:
                self._agent_out[key] = left
            else:
                self._agent_out.pop(key, None)

        return dispatch_mod.AgentRoute(base_url=remote.client.base_url, api_key=remote.client.api_key,
                                       model=engines_mod.split_id(choice.model_id)[0], machine=choice.machine, done=done)

    async def agents_view(self) -> dict[str, Any]:
        """``GET /api/agents``: the programs that have an API key here, the machines that could
        answer them now, and the last requests that moved. Never what a request said."""
        s = self.config.get()["settings"]
        devices = getattr(getattr(self.gateway, "auth", None), "devices", None)
        keys = [d for d in devices.list() if d["kind"] == "api"] if devices is not None else []
        machines = await self._work_machines()
        mine = {m.base.lower() for m in machines[0].loaded}

        def view(m: dispatch_mod.Machine) -> dict[str, Any]:
            state = ("away" if not m.known else "busy" if m.busy else "free")
            return {"name": m.name, "state": state,
                    "models": [{"name": x.name.removesuffix(f" · {m.name}"), "same": x.base.lower() in mine}
                               for x in m.loaded]}

        here = view(machines[0])
        if self.upstream() is None:
            here["state"] = "down"
        seen = {m.key for m in machines}
        others = [view(m) for m in machines[1:]]
        others += [{"name": h.name, "state": "away", "models": []} for h in self.cluster.store.helpers.values()
                   if engines_mod.machine_key(h.id) not in seen]
        return {"share": s["agentShare"], "failover": s["agentFailover"], "modes": s["agentModes"],
                "agents": [{"id": d["id"], "name": d["name"], "lastSeen": d["lastSeen"]} for d in keys],
                "here": here, "machines": others, "recent": [dict(e) for e in self._agent_log]}

    def jobs_view(self) -> dict[str, Any]:
        """``GET /api/jobs`` (Oracle 3.5): the replies being written now, where, and with which
        model, for the Monitor. On a machine that shows another one's chats the home answers."""
        def machine(mid: str) -> str:
            key = engines_mod.split_id(mid)[1]
            return (self._machine_name(key) or "another machine") if key else self.cluster.name()

        jobs = []
        for j in self.chat_manager.jobs():
            mid, src = j["model"], j["routedFrom"]
            jobs.append({**j, "modelName": self._model_name(mid) if mid else "", "machine": machine(mid) if mid else "",
                         "routedFromMachine": machine(src) if src else ""})
        return {"jobs": jobs, "shareWork": self._share_mode(), "machine": self.cluster.name()}

    # -- the shared folder (Oracle 3.5, oracle.sharedfolder) ----------------------

    def _shared_root(self) -> Path:
        path = self.config.get()["settings"].get("sharedFolderPath")
        return Path(path) if isinstance(path, str) and path else shared_mod.default_path()

    def _shared(self) -> Optional[shared_mod.Folder]:
        """This machine's shared folder while it is switched on here, else None."""
        if self.config.get()["settings"].get("sharedFolder") is not True:
            return None
        root = self._shared_root()
        if self._shared_folder is None or self._shared_folder.root != root:
            self._shared_folder = shared_mod.Folder(root, self.paths.data_dir / "shared")
        return self._shared_folder

    def _check_shared_path(self, value: Any) -> str:
        """The setting sharedFolderPath as stored, or UserError: "" (the default place) or a
        folder that may hold work (not a system folder, not Oracle's own, not the whole home)."""
        if not isinstance(value, str) or len(value) > 1000:
            raise UserError("The shared folder's place must be a folder path.")
        value = value.strip()
        if not value:
            return ""
        expanded = os.path.expanduser(os.path.expandvars(value))
        if not os.path.isabs(expanded):
            raise UserError("Give the shared folder's whole path (for example /Users/alex/Oracle Shared).")
        target = expanded if os.path.isdir(expanded) else os.path.dirname(expanded.rstrip("\\/"))
        problem = folders_mod.folder_problem(target, protected=self._own_folders()) if os.path.isdir(target) \
            else "That folder's parent folder doesn't exist."
        if problem:
            raise UserError(problem)
        return expanded

    def _shared_setup(self) -> None:
        """Make the folder (when switched on) and, on the machine that keeps the chats, add it to
        the work folders as "Shared" (the model can read and change it in any chat that switches
        it on, with Settings → Folders' usual questions). Leftover upload pieces are cleared."""
        folder = self._shared()
        if folder is None:
            return
        folder.ensure()
        folder.clean_uploads_folder()
        folder.clean_trash()
        if self.config.get()["settings"].get("chatsHome"):
            return  # (this machine shows another one's chats: the model works in the home's copy)
        real = os.path.realpath(folder.root)
        if any(os.path.normcase(os.path.realpath(f["path"])) == os.path.normcase(real)
               for f in self.folder_store.list()):
            return
        try:
            self.folder_store.add(str(folder.root), "edit", name=shared_mod.WORK_FOLDER_NAME)
        except UserError as e:
            log.warning("the shared folder couldn't be added to the work folders: %s", e.message)

    def _shared_or_off(self) -> shared_mod.Folder:
        folder = self._shared()
        if folder is None:
            raise UserError(shared_mod.MSG_OFF, 404, code="off")
        return folder

    @staticmethod
    def _shared_call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except shared_mod.SharedError as e:
            raise UserError(e.message, e.status, code=e.code) from None

    async def shared_view(self) -> dict[str, Any]:
        """``GET /api/shared``: the shared folder on this machine, for Settings and the Monitor."""
        s = self.config.get()["settings"]
        on = s.get("sharedFolder") is True
        out: dict[str, Any] = {"on": on, "shareWork": self._share_mode(), "path": str(self._shared_root()),
                               "default": str(shared_mod.default_path()),
                               "custom": bool(s.get("sharedFolderPath")), "maxGb": shared_mod.MAX_FILE_BYTES // 1024 ** 3}
        if not on:
            out["role"] = "off"
            return out
        if s.get("chatsHome"):
            out["role"] = "copy"
            out["mirror"] = self.mirror.view()
            return out
        out["role"] = "home"
        now = time.monotonic()
        out["copiedBy"] = [{"name": n, "seconds": int(now - t)} for n, t in sorted(self._shared_seen.items())
                           if now - t < 600]
        at, stats = self._shared_stats
        if now - at > 10:
            folder = self._shared_or_off()
            try:
                index = await asyncio.to_thread(folder.index)
                stats = {"files": len(index), "bytes": sum(v["size"] for v in index.values()),
                         "tooBig": len(folder.too_big), "tooMany": folder.too_many}
            except (OSError, shared_mod.SharedError):
                stats = {"missing": True}
            self._shared_stats = (now, stats)
        out.update(stats)
        return out

    async def shared_index(self, caller: str) -> dict[str, Any]:
        folder = self._shared_or_off()
        if caller:
            self._shared_seen[caller[:80]] = time.monotonic()
        found = await asyncio.to_thread(self._shared_call, folder.scan)
        return {"files": found.files, "name": self.cluster.name(), "folder": found.folder,
                "unread": sorted(found.unread), "tooBig": sorted(found.too_big), "tooMany": found.too_many}

    def shared_file(self, rel: str) -> Path:
        folder = self._shared_or_off()
        path = self._shared_call(folder.path_of, rel)
        if not path.is_file():
            raise UserError("That file isn't in the shared folder (any more).", 404, code="gone")
        return path

    async def shared_upload(self, rel: Any, base: Any, size: Any, sha: Any) -> str:
        folder = self._shared_or_off()
        return await asyncio.to_thread(self._shared_call, folder.begin_upload, rel, base, size, sha)

    async def shared_chunk(self, upload: str, offset: Any, data: bytes) -> int:
        folder = self._shared_or_off()
        return await asyncio.to_thread(self._shared_call, folder.add_chunk, upload, offset, data)

    async def shared_done(self, upload: str) -> str:
        folder = self._shared_or_off()
        sha = await asyncio.to_thread(self._shared_call, folder.finish_upload, upload)
        self._shared_stats = (0.0, {})
        return sha

    async def shared_delete(self, rel: Any, base: Any) -> None:
        folder = self._shared_or_off()
        rel = self._shared_call(shared_mod.clean_rel, rel)
        await asyncio.to_thread(self._shared_call, folder.delete, rel, base)
        self._shared_stats = (0.0, {})

    async def shared_sync_now(self) -> dict[str, Any]:
        self.mirror.poke()
        return await self.shared_view()

    # -- the live monitor (Oracle 3.0) ----------------------------------------

    async def live_reading(self) -> dict[str, Any]:
        """This machine now: memory, processor, graphics cards (monitor.Sampler) and what its
        models are doing. Also what the machines paired with this one are told."""
        snap = dict(await self.sampler.sample())
        snap.update(v=monitor_mod.LIVE_VERSION, name=self.cluster.name(), os=cluster_mod.os_key(),
                    version=__version__)
        loaded = []
        for mid, rm in self._router_models.items():
            if engines_mod.is_remote(mid):
                continue
            state = _router_state(rm)
            if state in ("loaded", "loading", "sleeping"):
                item: dict[str, Any] = {"id": mid, "name": self._model_name(mid), "state": state}
                if state == "loading":
                    item["progress"] = round(rm.load_progress, 3)
                elif rm.context_length:
                    item["context"] = rm.context_length  # (Oracle 3.13: oracle.dispatch.pick_for_agent)
                loaded.append(item)
        replies = []
        for r in self.activity.view():
            r = dict(r, name=self._model_name(r["model"]))
            key = engines_mod.split_id(r["model"])[1]
            r["machine"] = (self._machine_name(key) or "another machine") if key else ""
            replies.append(r)
        last = self.activity.last
        snap["models"] = {
            "loaded": loaded,
            "replies": replies,
            # requests from the user's other machines to the models here, and machines using
            # this one's memory for a split model
            "forOthers": int(getattr(self._gate, "in_flight", 0) or 0),
            "lentTo": self.cluster.used_by(),
            "last": dict(last, name=self._model_name(last["model"])) if last else None,
        }
        return snap

    async def monitor(self) -> dict[str, Any]:
        """The Monitor panel: this machine first, then each paired machine (Cluster.live_all)."""
        async def own() -> dict[str, Any]:
            try:
                live = await self.live_reading()
            except Exception as e:  # noqa: BLE001 - the panel shows the sentence
                log.warning("monitor: reading this machine failed: %r", e)
                return {"state": "failed", "text": "Oracle couldn't read this machine just now."}
            return {"state": "ok", "live": live}

        mine, others = await asyncio.gather(own(), self.cluster.live_all())
        first = {"id": self.cluster.store.id, "name": self.cluster.name(), "os": cluster_mod.os_key(), "self": True,
                 **mine}
        return {"machines": [first, *others]}

    async def search_machines(self, *, from_pc: bool) -> dict[str, Any]:
        await asyncio.gather(self.cluster.search(), self.cluster.refresh_addresses())
        return self.machines(from_pc=from_pc)

    async def add_machine(self, address: str, code: str) -> dict[str, Any]:
        await self.cluster.add(address, code)
        return self.machines(from_pc=True)

    async def remove_machine(self, machine_id: str) -> dict[str, Any]:
        await self.cluster.remove(machine_id)
        return self.machines(from_pc=True)

    async def set_machine_enabled(self, machine_id: str, enabled: bool) -> dict[str, Any]:
        await self.cluster.set_enabled(machine_id, enabled)
        return self.machines(from_pc=True)

    async def open_machine_pairing(self) -> dict[str, Any]:
        await self.cluster.refresh_addresses()
        await self.cluster.open_pairing()
        return self.machines(from_pc=True)

    async def close_machine_pairing(self) -> dict[str, Any]:
        self.cluster.close_pairing()
        return self.machines(from_pc=True)

    async def forget_machine_user(self, machine_id: str) -> dict[str, Any]:
        if machine_id not in self.cluster.store.users:
            raise NotFound("That machine can't use this one any more.")
        await self.cluster.remove_user(machine_id)
        return self.machines(from_pc=True)

    async def clear_machine_cache(self) -> dict[str, Any]:
        await self.cluster.clear_cache()
        return self.machines(from_pc=True)

    async def catalog(self) -> list[CatalogEntry]:
        installed = {m["id"] for m in await self.models()}
        return models_mod.catalog_for(self._hw, installed, self.cluster.lent_bytes())

    async def download_model(self, model_id: str) -> None:
        model_id = (model_id or "").strip()
        if not _valid_hf_id(model_id):
            raise UserError('Use the form "user/repo:QUANT", for example unsloth/gemma-4-12b-it-GGUF:Q4_K_M.')
        sup = self.supervisor
        if not sup or not sup.client or sup.state != "running":
            raise UserError("llama.cpp needs to be running to download models. Install it first.", 409)
        current = self._downloads.get(model_id)
        if current and current.get("state") == "downloading":
            return  # already on its way (e.g. a double click)
        self._downloads[model_id] = {"id": model_id, "name": self._model_name(model_id), "done": 0,
                                     "total": 0, "state": "downloading"}
        self._emit()
        try:
            await sup.client.download(model_id)
        except UserError as e:
            self._downloads[model_id].update(state="failed", error=e.message)
            self._spawn(self._forget_download_later(model_id))
            self._emit()
            raise
        self._download_sent[model_id] = time.monotonic()

    async def cancel_download(self, model_id: str) -> None:
        sup = self.supervisor
        if not sup or not sup.client:
            return
        try:
            await sup.client.delete(model_id)  # drops partial files and stops the download
        except UserError:
            rm = self._router_models.get(model_id)
            if rm is not None and rm.status in ("downloading", "incomplete"):
                raise
            # llama.cpp doesn't know this download any more (it restarted): nothing left to stop.
            log.info("cancelling the download of %s: llama.cpp no longer has it", model_id, exc_info=True)
        finally:
            d = self._downloads.get(model_id)
            self._download_sent.pop(model_id, None)
            if d:
                d.update(state="cancelled")
                d.pop("error", None)
                self._spawn(self._forget_download_later(model_id))
            self._emit()

    async def delete_model(self, model_id: str) -> None:
        model_id = (model_id or "").strip()
        if engines_mod.is_remote(model_id):
            name = self._machine_name(engines_mod.split_id(model_id)[1]) or "that machine"
            raise UserError(f"This model is on {name}. Delete it there (Settings → Models).")
        if not _is_download_id(model_id):
            raise UserError("Oracle only deletes models it downloaded. Delete your own files in File Explorer.")
        sup = self.supervisor
        if not sup or not sup.client or sup.state != "running":
            raise UserError("llama.cpp isn't running.", 409)
        rm = self._router_models.get(model_id)
        if rm is None:
            await self._refresh_router_models()
            rm = self._router_models.get(model_id)
            if rm is None:
                raise NotFound("That model isn't on this PC any more.")
        if rm.status == "downloading":
            raise UserError("This model is still downloading. Cancel the download instead.", 409)
        if rm.status in _RUNNING and self._model_busy():
            raise UserError(MSG_DELETE_BUSY, 409)
        running = rm.status in _RUNNING or model_id in self._oracle_unloads
        # Its settings are forgotten first, so no preset section brings it back as a model without
        # files (llama.cpp also refuses to delete a model that has a section). They are kept here
        # and put back if the model can't be deleted after all.
        cfg = self.config.get()
        settings = cfg["models"].get(model_id)
        place = cfg["downloaded"].index(model_id) if model_id in cfg["downloaded"] else -1
        selected = cfg["lastModelId"] == model_id

        def forget(c: dict) -> None:
            c["models"].pop(model_id, None)
            c["downloaded"] = [x for x in c["downloaded"] if x != model_id]
            if c["lastModelId"] == model_id:
                c["lastModelId"] = ""

        def put_back(c: dict) -> None:
            if settings is not None:
                c["models"].setdefault(model_id, settings)
            if place >= 0 and model_id not in c["downloaded"]:
                c["downloaded"].insert(min(place, len(c["downloaded"])), model_id)
            if selected and not c["lastModelId"]:
                c["lastModelId"] = model_id

        self.config.update(forget)
        try:
            await self._delete_download(sup, model_id, running, rm.source)
        except BaseException as e:
            # Unless llama.cpp's list shows that the model is gone after all, it is still there,
            # and so are its settings.
            if await self._refresh_router_models() and model_id not in self._router_models:
                if isinstance(e, Exception):
                    log.info("deleting %s ended with an error, but the model is gone: %s", model_id, e)
                    self._sizes.pop(model_id, None)
                    self._trained.pop(model_id, None)
                    self._forget_model_counts(model_id)
                    return
                raise
            self.config.update(put_back)
            try:
                if await asyncio.to_thread(self._write_presets):
                    await self._refresh_router_models(reload=True)
            except Exception:  # noqa: BLE001
                log.exception("restoring the settings of %s failed", model_id)
            self._emit()
            if isinstance(e, UserError) or not isinstance(e, Exception):
                raise
            log.exception("deleting %s failed", model_id)
            raise UserError("Oracle couldn't delete this model. Try again in a moment.", 503) from e
        self._sizes.pop(model_id, None)
        self._trained.pop(model_id, None)
        self._forget_model_counts(model_id)
        await self._refresh_router_models(reload=True)

    def _forget_model_counts(self, model_id: str) -> None:
        """A deleted model's token counts are dropped from every project (design 5.3)."""
        try:
            self.project_store.forget_model(model_id)
        except Exception:  # noqa: BLE001 - only stale counts stay behind
            log.exception("forgetting the token counts of %s failed", model_id)

    async def _delete_download(self, sup: Any, model_id: str, running: bool, source: str) -> None:
        """The steps of delete_model that talk to llama.cpp. Raises UserError (503) when llama.cpp
        restarts in the middle: its client is looked up again after every wait."""

        def client() -> llamasrv.RouterClient:
            current = self.supervisor
            if current is None or current is not sup or current.client is None or current.state != "running":
                raise UserError(MSG_ENGINE_RESTARTING, 503)
            return current.client

        if running:
            await self._ask_unload(client(), model_id)
            await self._wait_unloaded(time.monotonic() + UNLOAD_WAIT_SECONDS)
        changed = await asyncio.to_thread(self._write_presets)
        if source not in ("cache", ""):
            # llama.cpp started while the model had a preset section, so it lists it as a preset
            # model and refuses to delete it. Without the section, a restart lists it as a download.
            client()
            await self._restart_server(load_last=True)
            sup = self.supervisor
            if not sup or not sup.client or sup.state != "running":
                raise UserError("llama.cpp didn't restart, so the model couldn't be deleted. Try again.", 503)
            if model_id not in self._router_models:
                return  # its files were already gone
        elif changed:
            client()
            await self._refresh_router_models(reload=True)
        await client().delete(model_id)

    def resolve_model_for_api(self, requested: str) -> str:
        requested = (requested or "").strip()
        if requested and not engines_mod.is_remote(requested) \
                and (requested in self._router_models or any(m.id == requested for m in self._local)):
            return requested
        last = self.config.get()["lastModelId"]
        if last and not engines_mod.is_remote(last):
            return last
        return "" if engines_mod.is_remote(requested) else requested

    def upstream(self) -> Optional[tuple[str, str]]:
        """Where the gateway may forward a request together with llama.cpp's key. None unless the
        llama-server Oracle started is known to be the one listening there: ``state`` alone is
        not enough, because it still says "running" for a moment after the process has gone
        (the supervisor reads the last of its output first) and the port is already free."""
        sup = self.supervisor
        if not sup or sup.state != "running" or not sup.base_url or not sup.api_key:
            return None
        if sup.client is None or sup.client.suspended:
            return None
        return sup.base_url, sup.api_key

    # ------------------------------------------------------------------
    # chats
    # ------------------------------------------------------------------

    async def chats(self) -> list[ChatSummary]:
        for old in self.chat_store.stale_temporary(TEMPORARY_SECONDS):  # (their page was closed)
            with contextlib.suppress(NotFound):
                await self.delete_chat(old)
        out = self.chat_store.list()
        for c in out:
            c["generating"] = self.chat_manager.generating(c["id"])
            self._hide_gone_project(c)
        return out

    def _project_gone(self, project_id: Any) -> bool:
        """A chat's projectId whose project doesn't exist (any more): it counts as none."""
        return bool(project_id) and not self.project_store.exists(project_id)

    def _hide_gone_project(self, chat: Any) -> Any:
        if isinstance(chat, dict) and self._project_gone(chat.get("projectId")):
            chat.pop("projectId", None)
        return chat

    def _check_chat_extras(self, project_id: Optional[str], tools: Optional[dict]) -> Optional[dict]:
        """A chat can be put only into a project that exists (404 otherwise; "" takes it out of
        its project). Returns the switches the chat store keeps (``{"web": bool}``) or None when
        web search isn't among them. (Screen control is never stored: see _screen_switch.)"""
        if project_id and not self.project_store.exists(project_id):
            raise NotFound(MSG_PROJECT_GONE)
        if not isinstance(tools, dict) or not isinstance(tools.get("web"), bool):
            return None
        return {"web": tools["web"]}

    def _device_wrote(self, chat_ids: Any, who: str) -> None:
        """A caller that is not the PC (``who``: a device id, or "" when not known) changed these
        chats or their project: screen control is switched off for each of them that has it
        switched on (design 3.5), and the PC's row says which device it was. "pc" changes
        nothing. Never raises: the write itself has already happened."""
        screen = self.screen
        if who == "pc" or screen is None:
            return
        device = clean_name(self._device_name(who) or "", 60) or ANOTHER_DEVICE
        changed = False
        for chat_id in list(chat_ids or ()):
            try:
                if screen.armed(chat_id):
                    screen.disarm(chat_id, MSG_DISARMED_BY_DEVICE.format(device=device))
                    changed = True
            except Exception:  # noqa: BLE001
                log.exception("switching screen control off for a chat failed")
        if changed:
            self._emit()

    def _screen_problem(self, chat: Any, *, from_pc: bool) -> None:
        """Screen control may be switched on for this chat now, or UserError with the line of
        design 1.4 (403 from another device, 409 otherwise). The page itself says when it is
        not Oracle's app window: the PC can't tell one window of its own from another."""
        problem = self.toolkit.screen_problem(chat if isinstance(chat, dict) else {}, self.config.get()["lastModelId"],
                                              from_pc=from_pc)
        if problem:
            raise UserError(problem, 403 if problem == screen_mod.ARM_PC_ONLY else 409)

    def _screen_switch(self, chat_id: str, on: bool) -> None:
        if on:
            self._arm(chat_id)
        else:
            self.screen.disarm(chat_id)
            self._armed_seen.discard(chat_id)
            self._emit()

    def _with_screen(self, chat: Any) -> Any:
        """Chat.tools as the PC sees it: ``screen`` while the chat is switched on for screen
        control, ``screenWhy`` when it was switched off from elsewhere (never stored; the
        gateway leaves both out for other devices)."""
        if not isinstance(chat, dict) or not isinstance(chat.get("id"), str):
            return chat
        on = self.screen.armed(chat["id"])
        why = "" if on else self.screen.why_off(chat["id"])
        if on or why:
            tools = dict(chat.get("tools") or {})
            tools.pop("screen", None)
            tools.pop("screenWhy", None)
            if on:
                tools["screen"] = True
            else:
                tools["screenWhy"] = why
            chat["tools"] = tools
        return chat

    async def create_chat(self, title: str = "", system_prompt: str = "", *, project_id: str = "",
                          tools: Optional[dict] = None, from_pc: bool = False, by: str = "",
                          folders: Optional[list] = None, temporary: bool = False) -> Chat:
        """A new chat. (``temporary``, Oracle 3.10: in memory only, never listed, learned from or
        saved; it is gone when it is deleted or Oracle closes.) With a ``tools`` object that has no web switch it gets the setting
        webSearchDefault, as switched on at the PC (that setting can only be changed there).
        Without ``tools`` at all (an app from before 2.0, which can't show or switch web search)
        web search stays off. It starts with the council style of councilDefault (Oracle 2.3)."""
        switches = self._check_chat_extras(project_id, tools)
        if folders is not None:
            folders = self._clean_folder_ids(folders)
        screen = tools.get("screen") if isinstance(tools, dict) else None
        if screen is True:
            self._screen_problem({}, from_pc=from_pc)
        if not system_prompt:
            mid = self.config.get()["lastModelId"]
            system_prompt = self.config.get()["models"].get(mid, {}).get("systemPrompt", "") if mid else ""
        chat = self.chat_store.create(title or "", system_prompt or "", project_id=project_id or "",
                                      tools=switches, by=by, temporary=temporary)
        if switches is None and isinstance(tools, dict) and self.config.get()["settings"].get("webSearchDefault") is True:
            chat = await self.chat_store.update_async(chat["id"], tools={"web": True}, by="pc")
        settings = self.config.get()["settings"]
        if settings.get("council") is not False and settings.get("councilDefault") in council_mod.STORED_STYLES:
            # (Oracle 2.3: a new chat starts with the council style of the setting councilDefault)
            chat = await self.chat_store.update_async(chat["id"], council=settings["councilDefault"])
        if folders:
            chat = await self._set_chat_folders(chat["id"], folders) or chat
        if screen is True:
            self._screen_switch(chat["id"], True)
        return self._with_screen(chat)

    async def branch_chat(self, chat_id: str, message_id: str) -> Chat:
        """A new chat that goes on from this reply (ChatStore.branch)."""
        chat = await self._own_artifacts(await self.chat_store.branch(chat_id, message_id))
        return chats_mod.light_chat(self._with_screen(self._hide_gone_project(chat)))

    async def keep_chat(self, chat_id: str) -> Chat:
        """A temporary chat becomes an ordinary, saved one (ChatStore.keep)."""
        return chats_mod.light_chat(self._with_screen(self._hide_gone_project(await self.chat_store.keep(chat_id))))

    async def get_chat(self, chat_id: str) -> Chat:
        chat = await self.chat_store.get_async(chat_id)
        chat["generating"] = self.chat_manager.generating(chat_id)
        return chats_mod.light_chat(self._with_screen(self._hide_gone_project(chat)))

    async def update_chat(self, chat_id: str, title: Optional[str] = None,
                          system_prompt: Optional[str] = None, starred: Optional[bool] = None, *,
                          project_id: Optional[str] = None, tools: Optional[dict] = None,
                          from_pc: bool = False, by: str = "", effort: Optional[str] = None,
                          council: Optional[str] = None, folders: Optional[list] = None) -> Chat:
        """Change a chat; ``None`` leaves a field as it is (``folders``: the folders switched on in
        it, Oracle 2.4) (``effort``: its thinking level,
        ``council``: its council style). A
        projectId whose project is gone is cleared with this save. A change of the system prompt, the project or the web switch
        from a device switches screen control off for the chat."""
        switches = self._check_chat_extras(project_id, tools)
        if folders is not None:
            folders = self._clean_folder_ids(folders)
        screen = tools.get("screen") if isinstance(tools, dict) else None
        if screen is True:
            self._screen_problem(await self.chat_store.get_async(chat_id), from_pc=from_pc)
        if folders is not None:
            await self._set_chat_folders(chat_id, folders)
        chat = await self.chat_store.update_async(chat_id, title=title, system_prompt=system_prompt,
                                                  starred=starred, project_id=project_id, tools=switches, by=by,
                                                  effort=effort, council=council)
        if not from_pc and (system_prompt is not None or project_id is not None or tools is not None):
            self._device_wrote([chat_id], by)
        if isinstance(screen, bool) and (from_pc or not screen):
            self._screen_switch(chat_id, screen)
        if project_id is None and self._project_gone(chat.get("projectId")):
            chat = await self.chat_store.update_async(chat_id, project_id="")
        return chats_mod.light_chat(self._with_screen(self._hide_gone_project(chat)))

    async def delete_chat(self, chat_id: str) -> None:
        if self.screen.active_chat() == chat_id:
            self.screen.stop("chat")
        if self.chat_manager.generating(chat_id):
            await self.chat_manager.stop(chat_id)
        self.chat_store.delete(chat_id)
        self._screen_switch(chat_id, False)
        self.reach.disarm(chat_id)
        await asyncio.to_thread(self.screen.delete_chat, chat_id)  # its screenshots go with it
        await asyncio.to_thread(self.artifact_store.delete_for_chat, chat_id)  # ... and what it made
        self.threads.chat_deleted(chat_id)
        self.keeper.chat_deleted(chat_id)

    async def _check_force(self, chat_id: str, force: str) -> None:
        """A reply that must start with a web search ("Search the web for this") is refused with
        409 and a plain reason before anything is written when it can't."""
        if not force:
            return
        chat = await self.chat_store.get_async(chat_id)
        problem = self.toolkit.force_problem(chat, self.config.get()["lastModelId"], force)
        if problem:
            raise UserError(problem, 409)

    async def send_message(self, chat_id: str, content: str, images: Optional[list[str]] = None, *,
                           from_pc: bool = False, via: str = "", force: str = "",
                           effort: Optional[str] = None, spoken: bool = False,
                           council: Optional[str] = None) -> tuple[Message, str]:
        await self._check_force(chat_id, force)
        if images and not self._model_vision(self.config.get()["lastModelId"]):
            raise UserError("The current model can't look at pictures. Pick a model marked 'vision'.")
        if not from_pc:
            self._owe_notice(chat_id)
        await self.threads.person_writes(chat_id)  # (a thread that waited for an answer goes on)
        try:
            sent = await self.chat_manager.send(chat_id, content, images or [], from_pc=from_pc, via=via,
                                                force=force, effort=effort, spoken=spoken, council=council)
        except BaseException:
            await self.threads.person_gave_up(chat_id)
            raise
        if not from_pc:
            self._device_wrote([chat_id], via)
        return sent

    async def regenerate(self, chat_id: str, *, from_pc: bool = False, force: str = "",
                         effort: Optional[str] = None, message_id: str = "", council: Optional[str] = None) -> str:
        await self._check_force(chat_id, force)
        if not from_pc:
            self._owe_notice(chat_id)
        started = await self.chat_manager.regenerate(chat_id, from_pc=from_pc, force=force, effort=effort,
                                                     message_id=message_id, council=council)
        if not from_pc:
            self._device_wrote([chat_id], "")
        return started

    # message actions (Oracle 2.2): edit and send again, delete, versions, thumbs up or down

    async def edit_message(self, chat_id: str, message_id: str, content: str, *, from_pc: bool = False,
                           via: str = "", force: str = "", effort: Optional[str] = None) -> tuple[Message, str]:
        await self._check_force(chat_id, force)
        if not from_pc:
            self._owe_notice(chat_id)
        await self.threads.person_writes(chat_id)
        sent = await self.chat_manager.edit_message(chat_id, message_id, content, from_pc=from_pc, via=via,
                                                    force=force, effort=effort)
        if not from_pc:
            self._device_wrote([chat_id], via)
        return sent

    async def delete_message(self, chat_id: str, message_id: str) -> Chat:
        chat = await self.chat_manager.delete_message(chat_id, message_id)
        return self._with_screen(self._hide_gone_project(chat))

    async def show_version(self, chat_id: str, message_id: str, version: int) -> Chat:
        chat = await self.chat_manager.show_version(chat_id, message_id, version)
        return self._with_screen(self._hide_gone_project(chat))

    async def react(self, chat_id: str, message_id: str, reaction: Optional[dict]) -> Message:
        msg = await self.chat_manager.react(chat_id, message_id, reaction)
        if reaction is not None:
            self.lesson_book.rated(chat_id)  # (Oracle 2.7.2: the next review reads this chat)
        return msg

    # the queue: messages typed while a reply is being written (oracle.chats, queue_add)

    async def queue_message(self, chat_id: str, content: str, images: Optional[list[str]] = None, *,
                            from_pc: bool = False, via: str = "", effort: Optional[str] = None,
                            council: Optional[str] = None) -> tuple[list, Optional[tuple[Message, str]]]:
        if images and not self._model_vision(self.config.get()["lastModelId"]):
            raise UserError("The current model can't look at pictures. Pick a model marked 'vision'.")
        result = await self.chat_manager.queue_add(chat_id, content, images or [], via=via, effort=effort,
                                                   council=council)
        if not from_pc:
            self._device_wrote([chat_id], via)
        return result

    async def edit_queued(self, chat_id: str, item_id: str, content: str, *, from_pc: bool = False,
                          by: str = "") -> list:
        queue = await self.chat_manager.queue_edit(chat_id, item_id, content, via="pc" if from_pc else by)
        if not from_pc:
            self._device_wrote([chat_id], by)
        return queue

    async def remove_queued(self, chat_id: str, item_id: str) -> list:
        return await self.chat_manager.queue_remove(chat_id, item_id)

    async def send_queued_now(self, chat_id: str, item_id: str, *, from_pc: bool = False,
                              by: str = "") -> tuple[Message, str]:
        # Pressed at the PC: the message goes out as the one who typed it (its "via"). Pressed on
        # another device: as sent from that device (so a message typed at the PC can't start
        # screen control from a phone).
        return await self.chat_manager.queue_send_now(chat_id, item_id, stop=self.stop_generation,
                                                      via=None if from_pc else by)

    async def _send_queued(self, chat_id: str, item: dict) -> tuple[Message, str]:
        """How a waiting message is sent (automatically, or with "Send now"): as if it had just
        been sent by whoever typed it, with every check of a send."""
        via = item.get("via") if isinstance(item.get("via"), str) else ""
        return await self.send_message(chat_id, item.get("content") or "", item.get("images") or None,
                                       from_pc=via == "pc", via=via, effort=item.get("effort"),
                                       council=item.get("council"))

    async def stop_generation(self, chat_id: str) -> None:
        if self.screen.active_chat() == chat_id:
            self.screen.stop("chat")  # (the run's notice goes on the reply, then it stops)
        await self.chat_manager.stop(chat_id)

    def stream_chat(self, chat_id: str) -> AsyncIterator[StreamEvent]:
        return self.chat_manager.stream(chat_id)

    # ------------------------------------------------------------------
    # the toolkit: projects, web search, screen control, the test report
    # ------------------------------------------------------------------
    #
    # The test report is a stub: it answers "This isn't available yet." (NotYet, HTTP 501) until
    # the package that owns it fills it in. Projects, web search and screen control are wired in.
    #
    # Projects (oracle.projects): the store's quick methods take a lock and write small files, so
    # those that write run in a worker thread; reading text, searching and counting are async or
    # threaded in the store and the toolkit. Writes by a device switch screen control off for the
    # project's chats (_device_wrote).

    def _plain_chats(self) -> list[ChatSummary]:
        """The chats people started themselves: a project counts these, not its own chat and
        its threads."""
        return [c for c in self.chat_store.list() if not c.get("kind")]

    async def projects(self) -> list[ProjectSummary]:
        out = self.project_store.list(self._plain_chats())
        for summary in out:
            summary["threads"], summary["review"] = self.threads.counts(summary["id"])
        return out

    # -- folders the model may work in (Oracle 2.4) ------------------------------

    async def _folder_history_loop(self) -> None:
        """Old versions of changed files are kept for a week: forget older ones now and then."""
        while True:
            try:
                await asyncio.to_thread(self.folder_history.clean)
            except Exception:  # noqa: BLE001 - tried again in a few hours
                log.warning("Tidying the folder history failed", exc_info=True)
            await asyncio.sleep(6 * 3600)

    def _own_folders(self) -> list[str]:
        """Oracle's own folders, which can never be shared with the model."""
        own = [str(self.paths.data_dir)]
        if getattr(sys, "frozen", False):
            own.append(os.path.dirname(sys.executable))
        return own

    def _folder_kit(self, chat: Chat) -> Optional[FolderKit]:
        """The folders of a reply in ``chat`` (toolkit.folders), or None when it has none: the
        ones on this machine, and (Oracle 3.3) the ones on the person's other machines that the
        chat switched on and that are offered right now."""
        folders = self.folder_store.in_use(chat)
        elsewhere = self.reach.in_use(chat, self._folder_names())
        if not folders and not elsewhere:
            return None
        kit = self._kit_for_machine(folders + elsewhere)
        kit.auto = self.autopilot
        if elsewhere:
            kit.remote = self.reach.runner(elsewhere)
        return kit

    def _kit_for_machine(self, folders: list[dict]) -> FolderKit:
        """This machine's kit for a reply with these folders (its own reply's, or a paired
        machine's: ``oracle.reach.ReachGate``)."""
        ask = self.config.get()["settings"].get("folderAsk")
        return FolderKit(folders=folders, history=self.folder_history, asks=self.folder_asks,
                         ask_mode=ask if ask in folders_mod.ASK_MODES else "changes", temp_dir=self.paths.temp_dir,
                         extract=extract_mod.extract_in_child, cache=self._folder_texts)

    def _folder_names(self) -> list[str]:
        return [f["name"] for f in self.folder_store.list()]

    def _reach_changed(self) -> None:
        """What a paired machine lets this one use changed: every page loads the folders again."""
        self._reach_rev += 1
        self._emit()

    def _clean_folder_ids(self, ids: Any) -> list[str]:
        """The ids of the folders a chat may switch on: this machine's own (which must exist)
        and those on other machines (kept while that machine is away: they come back with it)."""
        if not isinstance(ids, list) or len(ids) > 2 * folders_mod.MAX_FOLDERS \
                or not all(isinstance(i, str) for i in ids):
            raise UserError("“folders” must be a list of folder ids.", 400)
        elsewhere = self.reach.clean_ids(ids)
        here = self.folder_store.clean_ids([i for i in ids if i not in elsewhere])
        return list(dict.fromkeys([i for i in ids if i in here or i in elsewhere]))

    # -- Oracle's own tools (Oracle 2.6): earlier chats, the memory, programs, reminders -----

    def _own_tools(self, chat: Chat) -> list:
        """Oracle's own tools for a reply in ``chat`` (toolkit.own): what the settings switch on."""
        settings = self.config.get()["settings"]
        chat_id = chat.get("id") if isinstance(chat.get("id"), str) else ""
        project_id = self._living_project(chat.get("projectId"))
        kit = OwnKit(chat_id=chat_id, chat_title=chat.get("title") if isinstance(chat.get("title"), str) else "",
                     project_id=project_id)
        if settings.get("chatSearch") is True:
            async def search(query: str, limit: int) -> list:
                return await self._search_chats(query, limit=limit, project_id=project_id, skip=chat_id)
            kit.search = search
        if settings.get("memory") is True and chat.get("temporary") is not True:
            async def remember(scope: str, subject: str, note: str) -> bool:
                return await self._own_remember(scope, subject, note, chat)
            kit.remember = remember
            kit.recall = lambda scope, room, query: asyncio.to_thread(self.memory_store.block, scope, room, query)
        here = settings.get("codeRun") is True
        if here:
            kit.run_code = self._run_code
            kit.asks = self.folder_asks
            kit.auto = self.autopilot
            kit.code_folder = str(self.paths.code_dir)
        # (Another machine that lets this one run commands: also while nothing may be run here, Oracle 3.12.)
        shell = self._shell_kit()
        shell.here = here
        shell.machines, shell.closed = self.reach.command_machines(shell.name)
        shell.away, shell.shells = self.reach.commands_away(shell.name), self.reach.shells(shell.name)
        shell.remote, shell.auto = self.reach.run_command_tool, self.autopilot
        if here or shell.machines:  # (none answers: the model is told why instead, ``_no_commands``)
            kit.shell = make_shell_tools(shell)
        if settings.get("reminders") is True:
            kit.reminders = self.reminder_store
        return make_own_tools(kit)

    # -- commands in the terminal (Oracle 3.7, oracle.commands) ------------------------------

    def _commands_allowed(self) -> bool:
        return self.config.get()["settings"].get("codeRun") is True

    def _no_commands(self) -> str:
        """Why a chat can run no command at all now, and what would change that; "" when it can.
        The model is told this, and the page shows it (Oracle 3.12)."""
        own = clean_name(self.cluster.name(), 60) or "this computer"
        if self._commands_allowed() or self.reach.command_machines(own)[0]:
            return ""
        away = " and ".join(self.reach.commands_away(own))
        if away:
            return NO_COMMANDS_AWAY.format(name=away)
        return NO_COMMANDS_OFF.format(name=own) + (NO_COMMANDS_OTHER.format(name=own) if self.cluster.links else "")

    def _commands_shared(self, machine: str) -> bool:
        """That machine (its id) may run commands here: both switches are on, and the person chose it."""
        settings, user = self.config.get()["settings"], self.cluster.store.users.get(machine)
        return self._commands_allowed() and settings.get("shareCommands") is True and user is not None \
            and _pairing_key(user) in settings.get("shareCommandsWith", [])

    def _reach_forget(self, user: cluster_mod.User) -> None:
        """A machine was removed here: its way in goes, and it isn't one that may run commands any more."""
        self._reach_gate.forget(user)
        if any(m.startswith(user.id) for m in self.config.get()["settings"]["shareCommandsWith"]):
            self.config.update(lambda c: c["settings"].__setitem__(
                "shareCommandsWith", [m for m in c["settings"]["shareCommandsWith"] if not m.startswith(user.id)]))

    def _shell_kit(self, owner: str = "") -> ShellKit:
        """This computer's kit for the terminal tools; ``owner``: the paired machine it is for."""
        return ShellKit(name=clean_name(self.cluster.name(), 60) or "this computer", commands=self.commands,
                        asks=self.folder_asks, owner=owner, folders=self.folder_store.list,
                        allowed=(lambda: self._commands_shared(owner)) if owner else self._commands_allowed,
                        listed=self.autopilot.listed if owner else ())

    async def programs(self) -> dict:
        """GET /api/programs: what a model started here and left running, the newest first."""
        return {"programs": [p.view() for p in reversed(self.commands.programs())]}

    async def stop_program(self, program_id: str) -> dict:
        if await self.commands.stop(program_id) is None:
            raise NotFound("That program isn't running any more.")
        return await self.programs()

    # -- live information (Oracle 3.4): the weather, places, news ... and where the user is ----

    def _region(self) -> str:
        """The country this computer is set to (two letters, "" when it doesn't say)."""
        if self._pc_region is None:
            try:
                self._pc_region = live_mod.pc_region()
            except Exception:  # noqa: BLE001 - not known: the units are then the United States'
                log.debug("reading the computer's region failed", exc_info=True)
                self._pc_region = ""
        return self._pc_region

    def _where(self) -> tuple[str, bool]:
        """toolkit.where: (the place the user is in, True when they set it by hand), ("", False)
        when Oracle doesn't know. Also the moment to look again when what is known is old."""
        self.locator.kick()
        place = self.locator.current()
        if place is None:
            return "", False
        return place.label(), self.config.get()["settings"].get("location") == "manual"

    def _live_tools(self, chat: Chat, *, web: bool, from_pc: bool) -> list:
        """The live tools for a reply in ``chat`` (toolkit.live)."""
        settings = self.config.get()["settings"]
        self.locator.kick()
        kit = LiveKit(live=self.live, here=self.locator.current, here_exact=settings.get("location") == "manual",
                      units=str(settings.get("units") or "auto"), region=self._region(), web=web,
                      now=lambda: datetime.datetime.now().astimezone(), find_here=self.locator.settle, google=self.google_maps)
        return make_live_tools(kit)

    # -- Google (Oracle 3.6): Gmail, Calendar, Drive and the Google Maps key --------------------

    def _google_tools(self, chat: Chat) -> list:
        """The Google tools for a reply in ``chat`` (toolkit.google): the products that are switched
        on and that the owner allowed on Google's page."""
        settings = self.config.get()["settings"]
        products = frozenset(p for p, key in (("mail", "googleMail"), ("calendar", "googleCalendar"),
                                              ("drive", "googleDrive"))
                             if settings.get(key) is True and self.google.may(p))
        return make_google_tools(GoogleKit(account=self.google, products=products, asks=self.folder_asks,
                                           refs=self._google_refs, temp_dir=self.paths.temp_dir, auto=self.autopilot))

    async def google_status(self) -> GoogleStatus:
        """GET /api/google/status."""
        used = self.google_maps.usage.counts()
        return {**self.google.status(),  # type: ignore[typeddict-item]
                "mapsUsage": {kind: {"used": used[kind], "limit": limit} for kind, limit in gmaps_mod.LIMITS.items()}}

    async def google_client(self, text: str) -> GoogleStatus:
        """POST /api/google/client. PC-only in the gateway, as the three below."""
        self.google.set_client(text)
        return await self.google_status()

    async def google_signin(self) -> GoogleStatus:
        """POST /api/google/signin."""
        url = await self.google.sign_in()
        return {**await self.google_status(), "url": url}

    async def google_signout(self) -> GoogleStatus:
        """POST /api/google/signout."""
        await self.google.sign_out()
        return await self.google_status()

    async def google_maps_key(self, key: str) -> GoogleStatus:
        """POST /api/google/maps."""
        self.google.set_maps_key(key)
        self.live.net.forget()  # (a refusal of the key before is no reason to wait with this one)
        return await self.google_status()

    async def live_status(self, *, from_pc: bool = True) -> LiveStatus:
        """GET /api/live/status: whether live information is on, and where Oracle thinks the user
        is. Looks the place up in the background when it is time to. ``from_pc``: the PC's own
        page asks; another device gets the sentence about the place in words that are right
        there ("the computer running Oracle", not "this computer")."""
        settings = self.config.get()["settings"]
        self.locator.kick()
        status = self.locator.status(here=from_pc)
        place = self.locator.current()
        units = units_for(settings.get("units"), (place.country_code if place is not None else "")
                          or self._region())
        return {"enabled": settings.get("liveInfo") is True, "mode": status["mode"], "place": status["place"],
                "message": status["message"], "ok": bool(status["ok"]), "at": status["at"],
                "looking": bool(status["looking"]),
                "unitsNow": ("°F" if units.fahrenheit else "°C") + " and " + ("miles" if units.miles else "kilometers")}

    async def live_locate(self) -> LiveStatus:
        """POST /api/live/locate ("Check now"): find the place again, now. PC-only in the gateway."""
        self.live.net.forget()  # (a fresh look: not what a service said a few minutes ago)
        await self.locator.refresh(force=True)
        return await self.live_status()

    def _living_project(self, project_id: Any) -> str:
        """A chat's project, or "" when it has none or the project was deleted (such a chat is
        an ordinary chat everywhere else too)."""
        return project_id if isinstance(project_id, str) and project_id and self.project_store.exists(project_id) else ""

    async def _search_chats(self, query: str, *, limit: int, project_id: str = "", skip: str = "",
                            everywhere: bool = False, per_chat: int = chatsearch_mod.PER_CHAT,
                            as_typed: bool = False) -> list:
        """The messages of earlier chats that match ``query``. A chat outside a project looks
        through the chats outside projects, a chat in a project through that project's chats
        (``everywhere``: all of them, for the sidebar). Project chats and threads are never
        searched, and neither is the chat that asks (``skip``)."""
        # One search at a time: the first one after a start reads every chat's file, and the
        # searches typed meanwhile would each do the same in a worker thread of their own (the
        # threads that also save chats). Waiting, they find the text in memory.
        async with self._chat_search_lock:
            summaries = [s for s in self.chat_store.list() if not s.get("kind") and s.get("id") != skip
                         and (everywhere or self._living_project(s.get("projectId")) == project_id)]
            return await asyncio.to_thread(chatsearch_mod.search, self.chat_texts, summaries, query, limit=limit,
                                           per_chat=per_chat, as_typed=as_typed)

    async def search_chats(self, query: str) -> list[dict]:
        """GET /api/chats/search: the chats whose text or title has these words, best first, one
        entry per chat with the passage that matched."""
        if not isinstance(query, str) or not chatsearch_mod.query_terms(query):
            return []
        # (asked while the person types: the last word counts from its first letters on)
        hits = await self._search_chats(query, limit=MAX_CHAT_SEARCH_RESULTS, everywhere=True, per_chat=1,
                                        as_typed=True)
        return [{"chatId": h.chat_id, "title": h.title, "updatedAt": h.updated_at, "messageId": h.message_id,
                 "role": h.role, "createdAt": h.created_at, "inTitle": h.in_title,
                 "snippet": chatsearch_mod.snippet(h.text, query, SEARCH_SNIPPET_CHARS, as_typed=True)} for h in hits]

    async def _own_remember(self, scope: str, subject: str, note: str, chat: Chat) -> bool:
        """The model's ``remember`` tool saves a line (Oracle's memory, or the project's). True
        when the line is new (it is then listed with what Oracle learned), False when the memory
        has it already. UserError when it could not be saved (507: the memory is full, or its
        file could not be written)."""
        if self.config.get()["settings"].get("memory") is not True:
            raise UserError("Memory is switched off in Settings.", 409)
        if scope != memory_mod.APP and not self.project_store.exists(scope):
            scope = memory_mod.APP
        if await asyncio.to_thread(self.memory_store.remember, scope, subject, note) is None:
            if await asyncio.to_thread(self.memory_store.knows, scope, subject, note):
                return False
            raise UserError(MSG_MEMORY_NOT_SAVED, 507)
        self._memory_changed(scope)
        try:
            self.keeper.noted(scope, subject, note, chat)
        except Exception:  # noqa: BLE001 - the line is saved; only its entry in "what Oracle learned" is missing
            log.debug("noting a remembered line failed", exc_info=True)
        return True

    async def _run_code(self, code: str) -> coderun_mod.CodeResult:
        """Run a program the person allowed (the ``run_python`` tool), in Oracle's code folder."""
        if self.config.get()["settings"].get("codeRun") is not True:  # (switched off while the question waited)
            return coderun_mod.CodeResult(failed=MSG_CODE_RUN_OFF)
        return await coderun_mod.run_code(code, workdir=self.paths.code_dir, temp_dir=self.paths.temp_dir)

    def _reminders_changed(self) -> None:
        """The list of reminders changed (any thread): the loop looks again, open pages hear."""
        loop = self.loop
        if loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._reminder_wake.set()
            self._emit()
        else:
            loop.call_soon_threadsafe(self._reminders_changed)

    async def _reminder_loop(self) -> None:
        """Shows every reminder when its time comes: as a message in the chat it was set in, in
        open windows (Status.reminders) and as a Windows notification. One that came due while
        Oracle was closed is shown now. Reminders shown more than a week ago leave the list."""
        store = self.reminder_store
        tidied = 0.0
        while True:
            try:
                if time.monotonic() - tidied > 86_400 or not tidied:
                    tidied = time.monotonic()
                    await asyncio.to_thread(store.tidy)
                await self._show_due_reminders()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the next round tries again
                log.exception("showing reminders failed")
            delay = REMINDER_POLL_SECONDS
            due = store.next_at()
            if due is not None:
                delay = min(delay, max(0.2, due - time.time()))
            if store.unposted():
                delay = min(delay, REMINDER_RETRY_SECONDS)
            self._reminder_wake.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._reminder_wake.wait(), delay)

    async def _show_due_reminders(self) -> None:
        store = self.reminder_store
        for item in store.due():
            late = time.time() - item["at"] > reminders_mod.LATE_SECONDS
            posted = await self._post_reminder(item, late)
            # (the store's changes write a file: in a worker thread, never on the event loop)
            if await asyncio.to_thread(store.mark_shown, item["id"], posted=posted) is None:
                continue  # (deleted this moment)
            self._notify_reminder(item, late)
        for item in store.unposted():  # its chat was busy: now, or when the reply there is done
            late = item.get("shownAt", item["at"]) - item["at"] > reminders_mod.LATE_SECONDS
            if (await self._post_reminder(item, late)
                    or time.time() - item.get("shownAt", item["at"]) > REMINDER_GIVE_UP_SECONDS):
                await asyncio.to_thread(store.mark_posted, item["id"])

    def _reminder_text(self, item: dict, late: bool, chat: Optional[Chat] = None) -> str:
        """The reminder as a message in its chat (``chat``: made safe to show there, see
        ``chats.shown_later``) or as plain words for a notification."""
        message = chats_mod.shown_later(chat, item["message"]) if chat is not None else item["message"]
        text = REMINDER_TEXT.format(message=message)
        if late:
            when = reminders_mod.when_text(datetime.datetime.fromtimestamp(item["at"]))
            text += "\n\n" + REMINDER_LATE.format(when=when)
        return text

    async def _post_reminder(self, item: dict, late: bool) -> bool:
        """Write a reminder into the chat it was set in, as a message of Oracle's. True when it
        is there (or has no chat any more), False while a reply is being written in the chat."""
        chat_id = item.get("chatId") or ""
        if not chats_mod.valid_id(chat_id):
            return True
        if self.chat_manager.generating(chat_id):
            return False
        done = False

        def change(chat: Chat) -> bool:
            nonlocal done
            messages = chat.setdefault("messages", [])
            if any(isinstance(m, dict) and m.get("pending") for m in messages[-2:]):
                return False
            if any(isinstance(m, dict) and m.get("reminder") == item["id"] for m in messages[-30:]):
                done = True  # (it was written just before Oracle was closed)
                return False
            now = chats_mod.now_iso()
            text = self._reminder_text(item, late, chat)
            messages.append({"id": chats_mod.new_message_id(), "role": "assistant", "content": text,
                             "createdAt": now, "reminder": item["id"]})  # type: ignore[typeddict-unknown-key]
            chat["updatedAt"] = now
            done = True
            return True

        try:
            await self.chat_store.patch_async(chat_id, change)
        except NotFound:
            return True
        except UserError:  # (the disk is full: tried again)
            return False
        return done

    def _notify_reminder(self, item: dict, late: bool) -> None:
        """The Windows notification of a reminder (from the tray icon; none without one)."""
        tray = self.tray
        if tray is None or not hasattr(tray, "notify"):
            return
        try:
            tray.notify(REMINDER_TITLE, item["message"])
        except Exception:  # noqa: BLE001 - the chat and the open windows still show it
            log.debug("the reminder's notification failed", exc_info=True)

    @staticmethod
    def _reminder_out(item: dict) -> dict:
        """A reminder as the API gives it: times as ISO 8601 UTC."""
        def iso(seconds: Any) -> str:
            try:
                moment = datetime.datetime.fromtimestamp(float(seconds), datetime.timezone.utc)
            except (TypeError, ValueError, OverflowError, OSError):
                return ""
            return moment.isoformat(timespec="seconds").replace("+00:00", "Z")

        out = {"id": item["id"], "message": item["message"], "at": iso(item["at"]), "chatId": item.get("chatId") or "",
               "chatTitle": item.get("chatTitle") or "", "state": item.get("state") or "waiting"}
        if out["state"] == "shown":
            out["shownAt"] = iso(item.get("shownAt") or item["at"])
            out["seen"] = item.get("seen") is True
            out["late"] = (item.get("shownAt") or item["at"]) - item["at"] > reminders_mod.LATE_SECONDS
        return out

    async def reminders(self) -> dict:
        """GET /api/reminders: the reminders that wait (the next first) and the ones shown in the
        last week (the newest first)."""
        store = self.reminder_store
        return {"enabled": self.config.get()["settings"].get("reminders") is True, "version": store.version,
                "waiting": [self._reminder_out(r) for r in store.waiting()],
                "shown": [self._reminder_out(r) for r in store.shown()]}

    async def delete_reminder(self, reminder_id: str) -> None:
        rid = reminder_id if isinstance(reminder_id, str) else ""
        if await asyncio.to_thread(self.reminder_store.cancel, rid) is None:
            raise NotFound(MSG_REMINDER_GONE)

    async def reminder_seen(self, reminder_id: str) -> None:
        """The person closed a reminder in a window: no window shows it again."""
        rid = reminder_id if isinstance(reminder_id, str) else ""
        if await asyncio.to_thread(self.reminder_store.mark_seen, rid) is None:
            raise NotFound(MSG_REMINDER_GONE)

    async def work_folders(self) -> list[dict]:
        """GET /api/workfolders: this machine's folders, then (Oracle 3.3) the folders the
        person's other machines let this one use (``remote``: that machine's id; ``machine``:
        its name; they are changed and removed on that machine)."""
        here = await asyncio.to_thread(self.folder_store.list)
        return here + self.reach.folders([f["name"] for f in here])

    async def own_folders(self) -> list[dict]:
        """This machine's own folders (GET /api/reach; never the home's, see gateway.linked)."""
        return await asyncio.to_thread(self.folder_store.list)

    async def reach_view(self) -> dict:
        """GET /api/reach: what this machine lets its other machines use, as its own Settings →
        Machines page shows it (answered here even while this machine shows another one's chats)."""
        settings = self.config.get()["settings"]
        screen = self.screen
        problem = ""
        if screen is not None:
            problem = await asyncio.to_thread(screen.available)
        try:
            check = self.toolstate.screen_check() or {}
        except Exception:  # noqa: BLE001
            check = {}
        return {"shareFolders": settings.get("shareFolders") is True, "shareScreen": settings.get("shareScreen") is True,
                "shareCommands": settings.get("shareCommands") is True, "codeRun": settings.get("codeRun") is True,
                "lending": settings.get("lendMachine") is True,
                "folders": await self.own_folders(),
                "users": [u.name for u in self.cluster.store.users.values()],
                "commandMachines": [{"id": u.id, "name": u.name, "key": _pairing_key(u),
                                     "on": _pairing_key(u) in settings.get("shareCommandsWith", [])}
                                    for u in sorted(self.cluster.store.users.values(), key=lambda u: u.name.lower())],
                "usedBy": self._reach_gate.used_by(),
                "screen": {"has": screen is not None and screen.backend is not None,
                           "enabled": settings.get("screenControl") is True,
                           "checked": bool(screen is not None and screen.pc_checked()),
                           "available": problem,
                           "checkMessage": check.get("message") if isinstance(check.get("message"), str) else ""}}

    async def set_screen_machine(self, chat_id: str, machine_id: str) -> dict:
        """POST /api/chats/{id}/screen-machine: switch a chat on for the screen of another of
        the person's machines (``machine_id``), or off (""). Any of the person's devices may:
        the machine itself decides whether its screen may be used (its own setting), and every
        action is asked about in the chat."""
        chat = await self.chat_store.get_async(chat_id)
        if not machine_id:
            self.reach.disarm(chat_id)
            return {"machine": ""}
        if chat.get("kind"):
            raise UserError("A project's own chat and its threads work without anybody watching, so they can't use "
                            "a screen.", 409)
        problem = self.reach.arm_problem(machine_id) or self.toolkit.remote_screen_problem(
            chat, self.config.get()["lastModelId"])
        if problem:
            raise UserError(problem, 409)
        if self.screen.armed(chat_id):
            self._screen_switch(chat_id, False)  # (one screen per chat)
        self.reach.arm(chat_id, machine_id)
        return {"machine": machine_id}

    async def add_work_folder(self, path: str, access: str = "read", name: str = "") -> dict:
        return await asyncio.to_thread(self.folder_store.add, path, access, name)

    async def update_work_folder(self, folder_id: str, *, access: Optional[str] = None, name: Optional[str] = None,
                                 from_pc: bool = False) -> dict:
        """Change a folder's access or name. Only the PC itself may allow changes (``edit``)."""
        if access == "edit" and not from_pc and self.folder_store.get(folder_id)["access"] != "edit":
            raise UserError(MSG_PC_ONLY_FOLDER_EDIT, 403)
        return await asyncio.to_thread(self.folder_store.update, folder_id, access=access, name=name)

    async def remove_work_folder(self, folder_id: str) -> None:
        await asyncio.to_thread(self.folder_store.remove, folder_id)

    async def answer_step(self, chat_id: str, step_id: str, answer: str, ask_id: str = "") -> None:
        """The person's answer to a reply's question (a folder change, or running a program): "allow",
        "allow-all" or "deny". ``ask_id``: the question's Step.askId (see ``Asks.answer``)."""
        if answer not in folders_mod.ANSWERS:
            raise UserError("“answer” must be “allow”, “allow-all” or “deny”.", 400)
        if not self.folder_asks.answer(chat_id, step_id, answer, ask_id) \
                and not self.screen.answer(chat_id, ask_id, "skip" if answer == "deny" else "allow"):
            raise UserError("This question isn't waiting for an answer any more.", 409)

    def _writes_from(self, chat: Chat) -> str:
        """The id of the machine in whose Oracle the chat's newest message was written ("" = this one, a
        phone, or not known): it shows this machine's chats, signed in as a device of its own."""
        via = screen_mod.newest_user_via(chat)
        return next((u.id for u in self.cluster.store.users.values() if via and u.home_device == via), "")

    async def set_approvals(self, mode: Optional[str] = None, always_ask: Optional[str] = None) -> dict:
        """Ask, Auto or bypass (Oracle 3.7 and 3.8). Holds from the next action on: a question that is
        waiting already still waits for the person. ``always_ask``: the setting alwaysAsk."""
        if mode is not None and mode not in autopilot_mod.MODES:
            raise UserError("“mode” must be “ask”, “auto” or “bypass”.", 400)
        changes = {"approvalMode": mode, "alwaysAsk": always_ask}
        await self.update_settings({key: value for key, value in changes.items() if value is not None})
        return self.autopilot.status()

    async def _undo_here(self, change_id: str) -> dict:
        """Put back what a change in one of this machine's folders replaced."""
        roots = [f["path"] for f in self.folder_store.list()]
        return await asyncio.to_thread(self.folder_history.undo, change_id, roots)

    async def undo_change(self, change_id: str) -> dict:
        """Put back what a change in a folder replaced, and mark its step as undone. A change
        made on another machine (Oracle 3.3) is undone there, by that machine."""
        info = await self.reach.undo(change_id)
        if info is None:
            info = await self._undo_here(change_id)
        chat_id = info.get("chatId") or ""
        if chat_id:
            def mark(chat: Chat) -> bool:
                changed = False
                for msg in chat.get("messages") or ():
                    if not isinstance(msg, dict) or msg.get("pending"):
                        continue
                    for step in msg.get("steps") or ():
                        if isinstance(step, dict) and step.get("change") == change_id and step.get("undone") is not True:
                            step["undone"] = True
                            changed = True
                return changed

            with contextlib.suppress(NotFound, UserError, OSError):
                await self.chat_store.patch_async(chat_id, mark)
        return info

    async def _set_chat_folders(self, chat_id: str, folders: Optional[list]) -> Optional[Chat]:
        """Switch exactly these folders on in a chat (None: leave them as they are)."""
        if folders is None:
            return None
        ids = self._clean_folder_ids(folders)

        def change(chat: Chat) -> bool:
            if (chat.get("folders") or []) == ids:
                return False
            if ids:
                chat["folders"] = ids  # type: ignore[typeddict-unknown-key]
            else:
                chat.pop("folders", None)  # type: ignore[misc]
            return True

        return await self.chat_store.patch_async(chat_id, change)

    async def _project_out(self, project_id: str) -> Project:
        """The project as GET /api/projects/{id} shows it, with ``knowledge``, its own chat, its
        threads, and how much it has made and remembers."""
        project = self.project_store.get(project_id, self._plain_chats())
        project["knowledge"] = await self._knowledge(project_id)  # type: ignore[typeddict-item]
        project["chatId"] = self.threads.project_chat_id(project_id)
        project["threads"] = self.threads.project_threads(project_id)  # type: ignore[typeddict-item]
        ids = self.chat_store.ids_in_project(project_id)
        project["artifacts"] = len(await asyncio.to_thread(self.artifact_store.list, ids)) if ids else 0
        project["memoryNotes"] = len(await asyncio.to_thread(self.memory_store.notes, project_id))
        project["folders"] = self.folder_store.for_project(project_id)  # type: ignore[typeddict-unknown-key]
        return project

    def _project_name(self, project_id: str) -> Optional[str]:
        """A project's name, or None when it doesn't exist."""
        try:
            return self.project_store.name_of(project_id) if project_id else None
        except (NotFound, UserError):
            return None

    # -- threads -------------------------------------------------------------

    async def _oracle_send(self, chat_id: str, text: str, via: str) -> Any:
        """A message the thread runner sends: Oracle's own (the task, "go on", a report), or the
        person's answer to a thread's question (``via`` is then "pc" or a device id)."""
        return await self.chat_manager.send(chat_id, text, [], from_pc=via == "pc", via=via)

    def _project_remember(self, project_id: str, subject: str, note: str) -> bool:
        """A thread or the project chat saves a line in the project's memory (in a worker thread).
        True when the line is new."""
        if self.config.get()["settings"].get("memory") is not True:
            raise UserError("Memory is switched off in Settings.", 409)
        if self.memory_store.remember(project_id, subject, note) is None:
            return False
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self._memory_changed, project_id)
        return True

    async def project_chat(self, project_id: str, *, by: str = "pc") -> Chat:
        chat = await self.threads.project_chat(project_id)
        chat["generating"] = self.chat_manager.generating(chat["id"])
        return chats_mod.light_chat(self._with_screen(chat))

    async def start_thread(self, project_id: str, title: str, task: str, *, by: str = "pc") -> Chat:
        return await self.threads.start_thread(project_id, title, task, by=by or "pc")

    async def thread_action(self, chat_id: str, action: str, *, answer: str = "", by: str = "pc") -> Chat:
        if action == "answer" and by != "pc":
            self._owe_notice(chat_id)
        chat = await self.threads.action(chat_id, action, answer=answer, by=by or "pc")
        return chats_mod.light_chat(self._with_screen(self._hide_gone_project(chat)))

    async def _knowledge(self, project_id: str) -> dict:
        """Project.knowledge: how the project's files reach the selected model, worked out as for
        a new chat in this project (the model's own system prompt; web search as new chats get
        it). Token counts are asked of llama.cpp only while the model is loaded and awake.

        * ``tokens`` and ``exact`` always; ``modelId`` and ``modelName`` when a model is selected.
        * ``mode``, ``budget`` and ``canSearch`` when that model's context size is known: now, or
          from the last time it was loaded.
        * ``contextSize`` only while the model is loaded (or asleep): without it the page says
          that a model has to be loaded to see how much of this it can read."""
        mid = self.config.get()["lastModelId"]
        rm = self._router_models.get(mid) if mid else None
        state = _router_state(rm) if rm is not None else "unloaded"
        caps = self.caps.get(mid) if mid and state in ("loaded", "sleeping") else None
        if caps is None and mid and state == "loaded":
            with contextlib.suppress(Exception):
                caps = await asyncio.wait_for(self.caps.current(mid), 5)
        live = caps is not None and caps.n_ctx > 0
        if not live and mid:
            last = self.toolstate.caps(mid)
            caps = llamasrv.ModelCaps.from_dict(last) if isinstance(last, dict) else None
        known = caps is not None and caps.n_ctx > 0
        n_ctx = caps.n_ctx if caps is not None and known else toolkit_mod.ASSUMED_CTX
        can_search = bool(caps is not None and caps.tools)
        settings = self.config.get()["settings"]
        web_on = can_search and settings.get("webSearch") is True and settings.get("webSearchDefault") is True
        prompt = self.config.get()["models"].get(mid, {}).get("systemPrompt", "") if mid else ""
        found, _budget_ctx = await self.toolkit.project_knowledge(
            project_id, model_id=mid, n_ctx=n_ctx, can_search=can_search, web_on=web_on,
            system_prompt=prompt if isinstance(prompt, str) else "",
            count_exact=live and state == "loaded", tags=caps.control_tags if live and caps is not None else ())
        out = found.as_dict()
        if not mid:
            return {"tokens": out["tokens"], "exact": out["exact"]}
        out.update(modelId=mid, modelName=self._model_name(mid), canSearch=can_search)
        if not known:
            for key in ("mode", "budget", "canSearch"):
                out.pop(key, None)
        if live and caps is not None:
            out["contextSize"] = caps.n_ctx
        return out

    async def create_project(self, name: str, description: str = "", instructions: str = "", *,
                             by: str = "pc", project_id: str = "") -> Project:
        made = await asyncio.to_thread(self.project_store.create, name, description, instructions, by=by or "pc",
                                       project_id=project_id)
        return await self._project_out(made["id"])

    async def get_project(self, project_id: str) -> Project:
        return await self._project_out(project_id)

    async def update_project(self, project_id: str, *, name: Optional[str] = None,
                             description: Optional[str] = None, instructions: Optional[str] = None,
                             starred: Optional[bool] = None, by: str = "pc",
                             folders: Optional[list] = None) -> Project:
        """Change what is given (None: leave it). Instructions record who changed them
        (``instructionsBy``); a change of anything but the star from a device switches screen
        control off for the project's chats."""
        if folders is not None:
            folders = self.folder_store.clean_ids(folders)
        await asyncio.to_thread(self.project_store.update, project_id, name=name, description=description,
                                instructions=instructions, starred=starred, by=by or "pc")
        if folders is not None:
            await asyncio.to_thread(self.folder_store.set_project, project_id, folders)
        if name is not None or description is not None or instructions is not None:
            self._device_wrote(self.chat_store.ids_in_project(project_id), by)
        return await self._project_out(project_id)

    async def delete_project(self, project_id: str, *, delete_chats: bool = False, by: str = "pc") -> None:
        """Delete a project. Its chats first (design 5.7), so a crash in between leaves nothing
        that points nowhere: ``delete_chats`` deletes them (a reply being written in one is
        stopped), otherwise they become ordinary chats (a reply being written in one finishes
        with what it has). Then the project's folder with its files."""
        if not self.project_store.exists(project_id):
            raise NotFound(MSG_PROJECT_GONE)
        chat_ids = self.chat_store.ids_in_project(project_id)
        self._device_wrote(chat_ids, by)
        if delete_chats:
            for chat_id in chat_ids:
                with contextlib.suppress(NotFound):
                    await self.delete_chat(chat_id)
        else:
            await self.chat_store.set_project_async(chat_ids, "")
        await asyncio.to_thread(self.project_store.delete, project_id)
        await asyncio.to_thread(self.folder_store.forget_project, project_id)
        with contextlib.suppress(UserError):
            await asyncio.to_thread(self.memory_store.clear, project_id)  # its memory goes with it
        self.keeper.forget_scope(project_id)
        self.threads.touch()  # (its threads are ordinary chats now, or gone)

    def check_project_upload(self, project_id: str, size: int) -> None:
        self.project_store.check_upload(project_id, size)

    async def readable_picture(self, data: bytes) -> str:
        return await extract_mod.photo_in_child(data)

    async def add_project_file(self, project_id: str, name: str, data: bytes, *, added_by: str) -> ProjectFile:
        added = await self.project_store.add_file(project_id, name, data, added_by=added_by or "pc")
        self._device_wrote(self.chat_store.ids_in_project(project_id), added_by)
        return added

    async def delete_project_file(self, project_id: str, file_id: str, *, by: str = "pc") -> None:
        await asyncio.to_thread(self.project_store.delete_file, project_id, file_id)
        self._device_wrote(self.chat_store.ids_in_project(project_id), by)

    async def project_file_text(self, project_id: str, file_id: str, offset: int = 0,
                                limit: int = 20_000) -> dict:
        return await asyncio.to_thread(self.project_store.file_text, project_id, file_id, offset, limit)

    def project_file_path(self, project_id: str, file_id: str) -> tuple[Path, str]:
        return self.project_store.file_path(project_id, file_id)

    # ------------------------------------------------------------------
    # replies: what hangs on one (Oracle 2.1)
    # ------------------------------------------------------------------

    async def _seal_reply(self, chat: Chat, msg: Message) -> None:
        """Called when a reply has ended, before it is saved: the artifacts in its text are
        kept (``oracle.artifacts``) and the reply notes which version each one is."""
        msg.pop("artifacts", None)  # type: ignore[misc]
        text = msg.get("content")
        if self.config.get()["settings"].get("artifacts") is not True or not isinstance(text, str) \
                or chat.get("temporary") is True:
            return
        if "artifact" not in text.lower():
            return  # (nearly every reply: no need to leave the event loop)
        refs = await asyncio.to_thread(
            self.artifact_store.seal, chat["id"], msg.get("id") or "", text,
            model_name=msg.get("modelName") or "", ended_well=not msg.get("error"))
        if refs:
            msg["artifacts"] = refs  # type: ignore[typeddict-unknown-key]

    def _reply_started(self, chat_id: str) -> None:
        """A reply starts in some chat (the person's, or a thread's): the memory keeper lets go
        of the model, and a thread's reply makes room for one the person asked for."""
        self.keeper.reply_started(chat_id)
        self.lesson_book.reply_started()
        self.threads.reply_started(chat_id)

    def _reply_asks(self, chat_id: str, on: bool, followed: bool) -> None:
        """A reply waits for the person's answer (or got it). Every device's chat list shows it
        (ChatSummary.asking). When nobody has the chat open, or nobody answers for a while, a
        Windows notification says so too: the question itself waits for as long as it takes."""
        self._forget_question(chat_id)
        if on and self.loop is not None:
            self._ask_notes[chat_id] = self.loop.call_later(
                ASKING_NOTE_SECONDS if followed else 0.0, self._notify_question, chat_id)

    def _forget_question(self, chat_id: str) -> None:
        timer = self._ask_notes.pop(chat_id, None)
        if timer is not None:
            timer.cancel()

    def _notify_question(self, chat_id: str) -> None:
        self._ask_notes.pop(chat_id, None)
        tray = self.tray
        if tray is None or not hasattr(tray, "notify") or self.screen.active_chat() == chat_id:
            return  # (screen control puts its own question on the screen)
        chat = next((c for c in self.chat_store.list() if c["id"] == chat_id), None)
        if chat is None:
            return
        title = chat.get("title") or "A chat"
        try:
            tray.notify(ASKING_TITLE, ASKING_TEXT.format(title=title))
        except Exception:  # noqa: BLE001 - the chat and the lists still show it
            log.debug("the question's notification failed", exc_info=True)

    def _reply_done(self, chat_id: str, msg: Message, error: str) -> None:
        """A reply has ended and its last event went out."""
        self._forget_question(chat_id)
        self.threads.reply_done(chat_id, msg, error)
        if not self.chat_store.is_temporary(chat_id):  # (nothing of a temporary chat is remembered)
            self.keeper.reply_done(chat_id, msg, error)
        self.lesson_book.reply_done()

    # -- the memory keeper's view of the PC ------------------------------------

    def _keeper_model(self) -> str:
        """The model the keeper may ask: the selected one while it is loaded and awake."""
        mid = self.config.get()["lastModelId"]
        rm = self._router_models.get(mid) if mid else None
        return mid if rm is not None and _router_state(rm) == "loaded" else ""

    def _model_free(self) -> bool:
        """Nothing else needs the model: no reply, no thread at work or in line, no screen run,
        no council at work."""
        threads = self.threads.status()
        return not (self.chat_manager.busy() or self.screen.active_chat() or self._diagnosing or self._speed_trial
                    or threads["working"] or threads["queued"] or self._stopping or self._holds)

    def _keeper_free(self) -> bool:
        """The memory keeper may ask the model: it is free, and no review of lessons uses it."""
        return self._model_free() and not self.lesson_book.reviewing

    def _lessons_free(self) -> bool:
        """A review of lessons may ask the model: it is free, and the memory keeper isn't using it."""
        return self._model_free() and not self.keeper.learning

    async def _keeper_complete(self, model_id: str, messages: list[dict], extra: dict) -> str:
        fields = dict(extra)
        with contextlib.suppress(Exception):
            off = await self._effort(model_id, "off")  # (no thinking: the answer is a few lines)
            if off is not None:
                fields.update(off[0])
        result = await self._complete(model_id, messages, lambda _c, _r: None, extra=fields)
        return str(result.get("content") or "")

    # ------------------------------------------------------------------
    # artifacts
    # ------------------------------------------------------------------

    async def artifacts(self, *, chat_id: str = "", project_id: str = "") -> list[dict]:
        chats = {c["id"]: c for c in self.chat_store.list()}
        if chat_id:
            ids: Optional[list[str]] = [chat_id]
        elif project_id:
            if not self.project_store.exists(project_id):
                raise NotFound(MSG_PROJECT_GONE)
            ids = self.chat_store.ids_in_project(project_id)
        else:
            ids = None
        found = await asyncio.to_thread(self.artifact_store.list, ids)
        return [self._artifact_out(item, chats) for item in found]

    def _artifact_out(self, item: dict, chats: Optional[dict] = None) -> dict:
        """A summary with the title and project of the chat it was made in."""
        if chats is None:
            chats = {c["id"]: c for c in self.chat_store.list()}
        chat = chats.get(item["chatId"])
        if chat is not None:
            item["chatTitle"] = chat.get("title") or ""
            if chat.get("projectId") and not self._project_gone(chat["projectId"]):
                item["projectId"] = chat["projectId"]
        return item

    async def get_artifact(self, artifact_id: str) -> dict:
        full = await asyncio.to_thread(self.artifact_store.get, artifact_id)
        out = self._artifact_out(self.artifact_store.summary(artifact_id))
        out["history"] = full["versions"]
        return out

    async def artifact_version(self, artifact_id: str, n: Optional[int] = None) -> tuple[dict, dict]:
        return await asyncio.to_thread(self.artifact_store.version, artifact_id, n)

    async def save_artifact(self, artifact_id: str, content: str, *, by: str = "pc") -> dict:
        await asyncio.to_thread(self.artifact_store.add_version, artifact_id, content, by=by or "pc")
        return await self.get_artifact(artifact_id)

    async def rename_artifact(self, artifact_id: str, title: str) -> dict:
        await asyncio.to_thread(self.artifact_store.rename, artifact_id, title)
        return await self.get_artifact(artifact_id)

    async def delete_artifact(self, artifact_id: str) -> None:
        await asyncio.to_thread(self.artifact_store.delete, artifact_id)

    # ------------------------------------------------------------------
    # memory
    # ------------------------------------------------------------------

    def _memory_scope(self, scope: str) -> str:
        """"app", or the id of a project that exists (NotFound otherwise)."""
        if scope == memory_mod.APP:
            return scope
        if not isinstance(scope, str) or not self.project_store.exists(scope):
            raise NotFound(MSG_PROJECT_GONE)
        return scope

    def _memory_changed(self, scope: str) -> None:
        """Open pages hear that a memory changed (Status.memory.version)."""
        self._memory_rev += 1
        self._emit()

    async def memory(self, scope: str = "app", *, from_pc: bool = False) -> dict:
        scope = self._memory_scope(scope)
        settings = self.config.get()["settings"]
        out: dict[str, Any] = {
            "scope": scope, "enabled": settings.get("memory") is True, "auto": settings.get("memoryAuto") is True,
            "notes": await asyncio.to_thread(self.memory_store.notes, scope),
            "recent": self._memory_recent(scope),
        }
        if from_pc:
            out["folder"] = str(self.memory_store.folder(scope))
        return out

    def _memory_recent(self, scope: str) -> list[dict]:
        return self.keeper.recent(scope)

    async def memory_note(self, scope: str, note: str) -> dict:
        return await asyncio.to_thread(self.memory_store.read, self._memory_scope(scope), note)

    async def save_memory_note(self, scope: str, note: Optional[str], *, name: Optional[str] = None,
                               text: Optional[str] = None) -> dict:
        scope = self._memory_scope(scope)
        saved = await asyncio.to_thread(lambda: self.memory_store.save(scope, note, name=name, text=text))
        self._memory_changed(scope)
        return saved

    async def delete_memory_note(self, scope: str, note: str) -> None:
        scope = self._memory_scope(scope)
        await asyncio.to_thread(self.memory_store.delete, scope, note)
        self._memory_changed(scope)

    async def clear_memory(self, scope: str) -> None:
        scope = self._memory_scope(scope)
        await asyncio.to_thread(self.memory_store.clear, scope)
        self.keeper.forget_scope(scope)
        self._memory_changed(scope)

    async def export_memory(self, scope: str) -> str:
        return await asyncio.to_thread(self.memory_store.export, self._memory_scope(scope))

    # -- lessons (Oracle 2.7) -------------------------------------------------

    async def lessons(self) -> dict:
        out = self.lesson_book.view()
        out["report"] = await self.lesson_book.report()
        return out

    async def add_lesson(self, text: Any) -> dict:
        return self.lesson_book.add(text)

    async def update_lesson(self, lesson_id: str, *, text: Any = None, status: Any = None) -> dict:
        return self.lesson_book.update(lesson_id, text=text, status=status)

    async def delete_lesson(self, lesson_id: str) -> None:
        self.lesson_book.delete(lesson_id)

    async def undo_lesson_change(self, entry_id: str) -> dict:
        self.lesson_book.undo(entry_id)
        return await self.lessons()

    async def review_lessons(self) -> dict:
        self.lesson_book.request_review()  # (the review starts within a moment; Status.lessons tells)
        return self.lesson_book.view()

    def screen_search_state(self) -> ScreenSearchState:
        """Read local switches directly, without collecting chat, window or action details."""
        return {"web": self.config.get()["settings"].get("webSearch") is True,
                "enabled": self.screen.enabled(), "active": bool(self.screen.active_chat())}

    async def web_status(self) -> WebStatus:
        return {"enabled": self.config.get()["settings"].get("webSearch") is True,
                "providers": self.toolkit.search.health()}

    async def web_search(self, query: str) -> dict[str, Any]:
        """POST /api/web/search: what the person typed, straight to the search services."""
        if self.config.get()["settings"].get("webSearch") is not True:
            raise UserError(MSG_WEB_SEARCH_OFF, 409)
        try:
            found = await self.toolkit.search.search(query, count=websearch.MAX_RESULTS)
        except websearch.SearchUnavailable as exc:
            raise UserError(exc.message, 503) from None
        results = []
        for hit in found.hits:
            try:
                url = str(netguard.check_url(hit.url))
            except netguard.BlockedAddress:
                continue
            results.append({"title": " ".join(hit.title.split())[:websearch.MAX_TITLE], "url": url,
                            "site": web_tools.site_of(url), "snippet": " ".join(hit.snippet.split())[:websearch.MAX_SNIPPET]})
        return {"results": results, "provider": found.provider_name, "limited": found.limited}

    async def server_start(self, verb: str) -> dict[str, Any]:
        return await serverstart.ask(verb)

    async def web_test(self) -> WebStatus:
        providers = await self.toolkit.search.test()
        return {"enabled": self.config.get()["settings"].get("webSearch") is True, "providers": providers,
                "offline": bool(self.toolkit.search.offline())}

    async def stop_screen(self) -> None:
        """Stop a screen run (anyone who may use Oracle may stop it). Nothing happens when none
        runs."""
        self.screen.stop("chat")

    async def screen_check(self) -> ScreenCheck:
        """"Check this PC" (design 6.10): a few seconds on the real desktop."""
        return await self.screen.check_pc()  # type: ignore[return-value]

    async def screen_test(self) -> ScreenTest:
        """"Test this model" (design 6.10) with the loaded model: nine questions about a picture,
        nothing is clicked. 409 when no model is loaded, or it can't see or can't use tools."""
        mid = self.config.get()["lastModelId"]
        rm = self._router_models.get(mid) if mid else None
        if not mid or rm is None or _router_state(rm) not in ("loaded", "sleeping"):
            raise UserError(MSG_TEST_NEEDS_MODEL, 409)
        if not self._model_vision(mid):
            raise UserError(MSG_TEST_NEEDS_VISION, 409)
        caps = await self.caps.current(mid)
        if caps is None or not caps.tools:
            raise UserError(MSG_TEST_NEEDS_TOOLS, 409)
        complete = _test_pointer if self.screen_testing else self._complete
        result = await self.screen.pointing_test(complete, mid, self._screen_key(mid),
                                                 sampling=self.toolkit.screen_sampling(mid, caps),
                                                 qwen=caps.family == "qwen")
        return {k: v for k, v in result.items() if k != "scores"}  # type: ignore[return-value]

    def screenshot_path(self, chat_id: str, run_id: str, n: int) -> Path:
        path = self.screen.shot_path(chat_id, run_id, n)
        if path is None:
            raise NotFound(MSG_SHOT_GONE)
        return path

    async def delete_screenshots(self) -> None:
        """"Delete screenshots now": every stored screenshot (the running run's stay)."""
        await asyncio.to_thread(self.screen.purge, everything=True)

    async def diagnose(self) -> dict:
        """"Save a test report" (oracle.diagnose): the checks only this PC can answer, written to
        the Desktop. Takes minutes; 409 while a reply is being written, a screen run is active
        or a report is already being made."""
        if self._diagnosing:
            raise UserError("A test report is already being made. Wait for it to finish.", 409)
        if self.chat_manager.busy():
            raise UserError("Oracle is writing a reply right now. Wait for it to finish, then try again.", 409)
        if self.screen.active_chat():
            raise UserError(MSG_LOCKED_PC, 409)
        self._diagnosing = True
        try:
            # The Desktop, unless it can't be written to: then Oracle's own folder, so minutes of
            # checks are never lost to a refused save at the end.
            spare = self.paths.data_dir / "reports"
            folder = await asyncio.to_thread(diagnose_mod.desktop_folder)
            on_desktop = await asyncio.to_thread(diagnose_mod.can_write, folder)
            today = datetime.date.today()
            path = await asyncio.to_thread(diagnose_mod.report_path, folder if on_desktop else spare, today)
            facts, checks = await self._report_parts(path.with_suffix(""))
            sections = await diagnose_mod.run_checks(checks)
            text = diagnose_mod.render(facts(), sections)
            try:
                await asyncio.to_thread(diagnose_mod.save, text, path)
            except OSError:
                if not on_desktop:
                    raise
                on_desktop = False
                path = await asyncio.to_thread(diagnose_mod.report_path, spare, today)
                await asyncio.to_thread(diagnose_mod.save, text, path)
        finally:
            self._diagnosing = False
        log.info("Test report saved: %s", path.name)
        if on_desktop:
            return {"path": str(path), "message": f"Saved to your Desktop: {path.name}"}
        return {"path": str(path),
                "message": f"Your Desktop couldn't be written to, so the report is in {path.parent}: {path.name}"}

    async def _report_parts(self, pages_dir: Path) -> tuple[Any, list]:
        """The header facts (a function: read after the checks, so the display scaling of "Check
        this PC" is in it) and the checks of the test report."""
        found: dict[str, Any] = {}
        mid = self.config.get()["lastModelId"]
        st = self.status()
        model = st.get("model") or {}
        loaded = bool(mid) and model.get("state") in ("loaded", "sleeping")
        caps = await self.caps.current(mid) if loaded else None

        def facts() -> list[tuple[str, str]]:
            eng = st.get("engine") or {}
            settings = self.config.get()["settings"]
            out = [("Oracle", __version__), ("Windows" if sys.platform == "win32" else "System", platform.platform()),
                   ("llama.cpp", " · ".join(x for x in (eng.get("version"), eng.get("backend")) if x) or "not installed"),
                   ("This PC", (st.get("hardware") or {}).get("text") or "not known")]
            if found.get("scaling"):
                out.append(("Display scaling", f"{found['scaling']} %"))
            if loaded:
                out += [("Model", model.get("name") or mid),
                        ("Context size", f"{caps.n_ctx:,} tokens" if caps and caps.n_ctx else "not known"),
                        ("Uses tools", "yes" if caps and caps.tools else "no"),
                        ("Thinks", "yes" if caps and caps.thinking else "no" if caps and caps.thinking is False else "not known"),
                        ("Sees pictures", "yes" if self._model_vision(mid) else "no")]
            else:
                out.append(("Model", "none loaded (the model checks were skipped)"))
            out += [("Web search", "on" if settings.get("webSearch") is True else "off"),
                    ("Screen control", "on" if settings.get("screenControl") is True else "off")]
            return out

        def need_model() -> None:
            if not loaded:
                raise UserError("no model is loaded. Load one, then save the report again.")

        async def pc_check() -> list[str]:
            if sys.platform not in ("win32", "darwin") and not self.screen_testing:
                raise UserError("screen control works on Windows and macOS only.")
            result = await self.screen.check_pc()
            found["scaling"] = result.get("scaling") or 0
            return [result.get("message") or ("Pass" if result.get("ok") else "Fail"),
                    *[f"- {p}" for p in result.get("problems") or []][1:]]

        async def model_test() -> list[str]:
            need_model()
            if sys.platform not in ("win32", "darwin") and not self.screen_testing:
                raise UserError("screen control works on Windows and macOS only.")
            result = await self.screen_test()
            return [str(result.get("message") or ""),
                    f"Hits: {result.get('hits', 0)} of {result.get('total', 0)} · "
                    f"about {round(float(result.get('secondsPerAnswer') or 0))} seconds per answer"]

        async def tool_call() -> list[str]:
            need_model()
            if caps is None or not caps.tools:
                raise UserError("this model can't use tools.")
            off = llamasrv.effort_fields("off", caps)  # (a quick, deterministic answer)
            return await diagnose_mod.tool_call_check(self._complete, mid, off if isinstance(off, dict) else None)

        async def control_tokens() -> list[str]:
            need_model()
            client = self._router_client()
            if client is None:
                raise UserError("llama.cpp isn't running.")

            async def tokenize(text: str, special: bool) -> Optional[list[int]]:
                return await client.tokenize(mid, text, parse_special=special)

            return await diagnose_mod.control_token_check(tokenize, caps.control_tags if caps else ())

        async def search() -> list[str]:
            entries = await self.toolkit.search.probe(pages_dir)
            return diagnose_mod.search_lines(entries)

        checks = [("Check this PC (screen control)", pc_check), ("Test this model (screen control)", model_test),
                  ("Tool call", tool_call), ("Control tokens", control_tokens), ("Web search", search)]
        return facts, checks

    def locked_reason(self, *, from_pc: bool) -> str:
        """Empty normally; while Oracle controls the screen, the sentence a caller gets with 423
        (schema.MSG_LOCKED_PC or MSG_LOCKED_DEVICE)."""
        if not self.screen.locked():
            return ""
        return MSG_LOCKED_PC if from_pc else MSG_LOCKED_DEVICE

    def answer_locked_reason(self, *, from_pc: bool) -> str:
        """The same for the answer to a reply's question (Oracle 3.12). A reply may ask while its screen run is
        open: about a file or a command, or about the screen when the person is somewhere else. Only a page on
        this screen can't answer while a step is being carried out on it: it might be the model's click."""
        return MSG_LOCKED_PC if from_pc and self.screen.locked() and self.screen.acting() else ""

    async def confirm_native(self, what: str) -> bool:
        """The question on the PC itself before a guarded action (schema.NATIVE_CONFIRMATIONS),
        while screen control is switched on in Settings: True only for Yes. True at once while
        it is off. No, no answer in 60 seconds, or another question already open: False."""
        if self.config.get()["settings"].get("screenControl") is not True:
            return True
        question = CONFIRM_QUESTIONS.get(what, "Go ahead?")
        try:
            return await self._ask_native(CONFIRM_TITLE, f"{question}\n\n{CONFIRM_WHY}")
        except UserError:  # another question is open
            return False

    async def _ask_native(self, title: str, message: str) -> bool:
        """A native Yes/No question on the PC (winsys.ask_yes_no, in a thread of its own). Raises
        UserError 409 while another one is open. ORACLE_TEST_SCREEN=fake answers Yes."""
        if self.screen_testing:
            return True
        from oracle import winsys

        return await asyncio.to_thread(winsys.ask_yes_no, title, message)

    # ------------------------------------------------------------------
    # settings
    # ------------------------------------------------------------------

    SETTINGS_REVISIONS_KEPT = 50

    def settings(self) -> Settings:
        """The settings plus "revision", which a client sends back with a whole Settings object so
        that only the fields it changed are applied (see update_settings).

        If config.json couldn't be read at startup, it is read again first: once it can be, its
        settings (with a new revision) are shown instead of the stand-in defaults, and a page that
        loaded the defaults has only the fields it changed applied. The gateway's checks for
        paired devices start here too, so they compare against the real settings."""
        self.config.refresh()
        return {**self.config.get()["settings"], "personalityDefault": persona_mod.DEFAULT,  # type: ignore[typeddict-item]
                "revision": self._settings_revision()}

    def _settings_revision(self) -> int:
        """The revision of the current settings, a new one whenever they changed (from any page,
        the tray icon or Oracle itself)."""
        current = self.config.get()["settings"]
        if self._settings_snaps.get(self._settings_rev) != current:
            self._settings_rev = max(self._settings_rev + 1, int(time.time() * 1000))
            self._settings_snaps[self._settings_rev] = copy.deepcopy(current)
            while len(self._settings_snaps) > self.SETTINGS_REVISIONS_KEPT:
                self._settings_snaps.popitem(last=False)
        return self._settings_rev

    async def update_settings(self, settings: Settings) -> Settings:
        if not isinstance(settings, dict):
            raise UserError("Settings must be an object.")
        if not self.config.refresh():
            # Oracle is running on stand-in defaults: a change made now would be made against them,
            # and lost (or written over the user's real settings) once the file can be read.
            raise UserError(MSG_SETTINGS_UNREADABLE, 503)
        old = copy.deepcopy(self.config.get()["settings"])
        incoming = {k: v for k, v in settings.items() if k in _SETTINGS_KEYS}
        rev = settings.get("revision")
        if rev is not None:
            current_rev = self._settings_revision()
            if rev != current_rev:
                base = self._settings_snaps.get(rev) if isinstance(rev, int) and not isinstance(rev, bool) else None
                if base is None:
                    raise UserError(MSG_SETTINGS_STALE, 409)
                # The page loaded older settings: apply only what it changed, so it doesn't undo
                # changes made meanwhile somewhere else.
                incoming = {k: v for k, v in incoming.items() if k not in base or v != base[k]}
        incoming = await self._check_settings(incoming, old)
        new = self.config.update(lambda c: c["settings"].update(incoming))["settings"]

        if new["startAtLogin"] != old["startAtLogin"]:
            self._apply_start_at_login(new["startAtLogin"])
        if new["remoteMode"] != old["remoteMode"]:
            await self._apply_remote(new["remoteMode"])
        if new["modelFolders"] != old["modelFolders"]:
            self._spawn(self._rescan(force_reload=True))
        if old.get("screenControl") is True and new.get("screenControl") is not True:
            self.screen.switched_off()  # a run stops and every chat is switched off
            self._armed_seen.clear()
        if new.get("screenKeepDays") != old.get("screenKeepDays"):
            self._spawn(asyncio.to_thread(self.screen.purge))
        if any(new.get(k) != old.get(k) for k in ("voice", "voiceQuality", "voiceLanguage", "voiceDevice")):
            self.voice.settings_changed()
        if any(new.get(k) != old.get(k) for k in ("talk", "speakVoice", "speakSpeed")):
            self.speech.settings_changed()
        if new.get("chatsHome") != old.get("chatsHome"):
            self.sync.poke()  # (shows the home's chats, or this machine's own again, at once)
            for link in self.cluster.links.values():
                link.poke()  # (each machine learns at once whether this one shows its chats)
        if new.get("shareChats") is True and old.get("shareChats") is not True:
            self._reshare()
        if old.get("shareScreen") is True and new.get("shareScreen") is not True:
            self._reach_gate.forget_runs()  # (a run another machine has on this screen ends now)
        if any(new.get(k) != old.get(k) for k in ("codeRun", "shareCommands", "shareCommandsWith")):
            self._reach_gate.end_commands()  # (what a machine runs here that may not any more)
        if any(new.get(k) != old.get(k) for k in ("sharedFolder", "sharedFolderPath", "chatsHome")):
            await asyncio.to_thread(self._shared_setup)
            self.mirror.poke()
        if new.get("smartSplit") != old.get("smartSplit"):
            self._pool_changed()  # (presets.ini is written again, at once or before the next load)
        if any(new.get(k) != old.get(k) for k in ("liveInfo", "location", "locationPlace")):
            self.locator.kick()  # (the place the new settings ask for is looked up now)
        if any(new.get(k) != old.get(k) for k in ("lendMachine", "machineName", "lendMemory")):
            await self.cluster.apply_settings()
            for link in self.cluster.links.values():
                link.poke()  # (the other machines learn the new name with the next question)
        if (new["idleUnloadMinutes"] != old["idleUnloadMinutes"]
                or (new["engineBackend"] == "custom") != (old["engineBackend"] == "custom")
                or new.get("enginePath") != old.get("enginePath")
                or _models_max(new) != _models_max(old)):
            self._refresh_engine_status()
            if self._server_path():
                self._after_work("restart", lambda: self._restart_server(load_last=True))
        self._emit()
        return self.settings()

    async def _check_settings(self, incoming: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
        """Validate the fields of a settings change, raising UserError (400) for a wrong one
        instead of quietly putting the default back. Returns the cleaned fields."""
        defaults = default_settings()
        out: dict[str, Any] = {}
        for key, v in incoming.items():
            default = defaults[key]
            if key == "screenConfirm":
                if v != "each":
                    raise UserError(MSG_SCREEN_CONFIRM)
            elif key == "screenControl":
                if not isinstance(v, bool):
                    raise UserError(f"{_SETTING_LABELS[key]} must be on or off (true or false).")
                if v and not old.get(key) and not await self._screen_yes():
                    raise UserError(MSG_SCREEN_STAYS_OFF, 403)
            elif key in INT_RANGES:
                lo, hi = INT_RANGES[key]
                if (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                        or v != int(v) or not lo <= v <= hi):
                    raise UserError(f"{_SETTING_LABELS[key]} must be a whole number from {lo} to {hi}.")
                v = int(v)
            elif key == "screenKeepDays":
                if isinstance(v, bool) or not isinstance(v, (int, float)) or v not in SCREEN_KEEP_DAYS:
                    raise UserError(MSG_SCREEN_KEEP_DAYS)
                v = int(v)
            elif key == "searxngUrl":
                v = clean_searxng_url(v)
                if v is None:
                    raise UserError(MSG_SEARXNG_URL)
            elif key == "sharedFolderPath":
                v = await asyncio.to_thread(self._check_shared_path, v)
            elif key == "alwaysAsk":
                cleaned = clean_always_ask(v)
                if cleaned is None:
                    raise UserError(f"The list of what Oracle always asks about must be text of at most {MAX_LIST_CHARS:,} characters.")
                v = cleaned
            elif key == "shareCommandsWith":
                v = clean_machine_ids(v)
                users = self.cluster.store.users
                if v is None or not {m[:32] for m in v} <= set(users):
                    raise UserError("Which machines may run commands here must be a list of machines paired with this one.")
                v = [m for m in v if m == _pairing_key(users[m[:32]])]  # (not one that was paired again since)
            elif key == "locationPlace":
                v = clean_location_place(v)
                if v is None:
                    raise UserError(MSG_LOCATION_PLACE)
            elif key in CHOICES:
                if v not in CHOICES[key]:
                    raise UserError(f"{_SETTING_LABELS.get(key, key)} must be one of: "
                                    f"{', '.join(CHOICES[key])}.")
            elif isinstance(default, bool):
                if not isinstance(v, bool):
                    raise UserError(f"{_SETTING_LABELS.get(key, key)} must be on or off (true or false).")
            elif key == "idleUnloadMinutes":
                if (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                        or v != int(v) or not 0 <= v <= MAX_IDLE_UNLOAD_MINUTES):
                    raise UserError(f"Unload after idle must be a whole number of minutes from 0 (never) to "
                                    f"{MAX_IDLE_UNLOAD_MINUTES} (a week).")
                v = int(v)
            elif key == "modelFolders":
                if not isinstance(v, list) or not all(isinstance(f, str) for f in v):
                    raise UserError("Model folders must be a list of folder paths.")
                # Variables like %USERPROFILE% are filled in once, in a folder being added (only the PC
                # can add folders, see gateway); folders already in the list are kept as they are.
                stored = set(old.get("modelFolders") or [])
                folders: list[str] = []
                for f in v:
                    f = models_mod.clean_folder(f)
                    f = f if f in stored else models_mod.expand_folder(f)
                    if f and f not in folders:
                        folders.append(f)
                v = folders[:20]
            elif key == "userName":
                if not isinstance(v, str):
                    raise UserError("Your name must be text.")
                v = v[:40]
            elif key == "personality":
                cleaned = persona_mod.clean(v)
                if cleaned is None:
                    raise UserError(MSG_PERSONALITY)
                v = cleaned
            elif key == "agentModes":
                v = dispatch_mod.clean_agent_modes(v)
                if v is None:
                    raise UserError("Each agent's models must be same, any or off.")
            elif key == "councilLineups":
                # (a client may send only the styles it changes; the others keep their lineups)
                v = council_mod.clean_lineups(v, strict=True, old=old.get("councilLineups"))
            elif key == "machineName":
                if not isinstance(v, str):
                    raise UserError("This machine's name must be text.")
                v = cluster_mod.clean_name(v)
            elif key == "chatsHome":
                if not isinstance(v, str):
                    raise UserError("Pick one of your paired machines, or this machine.")
                if v and v != old.get("chatsHome") and v not in self.cluster.store.helpers:
                    raise UserError("That machine isn't paired with this one. Add it on the Machines page first.")
            elif key == "enginePath":
                if not isinstance(v, str):
                    raise UserError("The llama.cpp program path must be text.")
                v = models_mod.clean_folder(v)
                if v and v != old.get("enginePath") and not await asyncio.to_thread(os.path.isfile, v):
                    raise UserError("That llama-server file doesn't exist.")
            elif type(v) is not type(default):
                raise UserError(f"{_SETTING_LABELS.get(key, key)} has the wrong type.")
            out[key] = v
        return out

    async def _screen_yes(self) -> bool:
        """Switching screen control on (design 1.4): "Check this PC" must have passed (409), and
        the person at the PC must say Yes to the native question (409 while another question
        is open)."""
        if not self.screen.pc_checked():
            raise UserError(MSG_CHECK_PC_FIRST, 409)
        return await self._ask_native(SCREEN_QUESTION_TITLE, SCREEN_QUESTION)

    def _sync_start_at_login(self) -> None:
        """Show the real "start with Windows" state (the user can also switch it
        off in Task Manager → Startup apps, which Oracle must respect). When it is on but
        starts another copy of Oracle (e.g. one that was moved or deleted), it is pointed
        at the command this copy registers. On a Mac: the LaunchAgent, which the person can
        also remove in System Settings → General → Login Items."""
        if sys.platform in ("win32", "darwin"):
            from oracle import winsys
            try:
                if winsys.is_frozen():
                    real = winsys.refresh_start_at_login(winsys.app_command(autostart=True))
                    if real != self.config.get()["settings"]["startAtLogin"]:
                        self.config.update(lambda c: c["settings"].__setitem__("startAtLogin", real))
            except Exception:  # noqa: BLE001
                log.debug("could not read the start-with-Windows state", exc_info=True)
        if self.tray:
            self.tray.set_start_at_login(bool(self.config.get()["settings"]["startAtLogin"]))

    def _apply_start_at_login(self, enabled: bool) -> None:
        if sys.platform not in ("win32", "darwin"):
            return
        from oracle import winsys
        try:
            winsys.set_start_at_login(enabled, winsys.app_command(autostart=True))
        except (OSError, UserError):
            log.exception("could not change start-at-login")
        if self.tray:
            self.tray.set_start_at_login(enabled)

    # ------------------------------------------------------------------
    # remote access
    # ------------------------------------------------------------------

    # How often remote access is checked again: often while it is turning on or has a problem,
    # rarely while it works (Tailscale can log out, the PC's address can change).
    REMOTE_CHECK_SECONDS = 15.0
    REMOTE_ON_CHECK_SECONDS = 300.0

    async def remote_status(self) -> RemoteStatus:
        st = await self.remote.status()
        self._set_remote_status(st)
        return dict(self._remote_status)  # type: ignore[return-value]

    def _set_remote_status(self, st: RemoteStatus) -> None:
        """Keep a fresh remote-access status and tell the windows and the tray when it changed."""
        if self._remote_applying:
            return  # _apply_remote reports the outcome itself
        st = dict(st)  # type: ignore[assignment]
        if self._remote_listen_error and st.get("mode") == "lan" and st.get("state") == "on":
            st = {"mode": "lan", "state": "error", "message": self._remote_listen_error}  # type: ignore[assignment]
        if st != self._remote_status:
            self._remote_status = st
            self._emit()

    async def _remote_watch_loop(self) -> None:
        while True:
            state = self._remote_status.get("state")
            await asyncio.sleep(self.REMOTE_ON_CHECK_SECONDS if state in ("on", "off")
                                else self.REMOTE_CHECK_SECONDS)
            if self.remote.mode == "off" or self._remote_applying:
                continue
            try:
                await self.remote_status()
            except Exception:  # noqa: BLE001
                log.info("checking remote access failed", exc_info=True)

    async def set_remote_mode(self, mode: str) -> RemoteStatus:
        if mode not in ("off", "tailscale", "lan"):
            raise UserError("Remote access must be off, tailscale or lan.")
        self.config.update(lambda c: c["settings"].__setitem__("remoteMode", mode))
        return await self._apply_remote(mode)

    async def resolve_remote(self, how: str, target: str = "") -> RemoteStatus:
        """Settle "something else is already shared on the Tailscale address" the way the
        person at the PC chose: "replace" (remove the share named by ``target``, put Oracle
        there) or "keep-both" (Oracle gets its own port). Turns Tailscale mode on."""
        if how not in remote_mod.RESOLVES:
            raise UserError(remote_mod.MSG_RESOLVE)
        self.config.update(lambda c: c["settings"].__setitem__("remoteMode", "tailscale"))
        return await self._apply_remote("tailscale", resolve=(how, target))

    async def _apply_remote(self, mode: str, quiet: bool = False,
                            resolve: Optional[tuple[str, str]] = None) -> RemoteStatus:
        self._remote_applying += 1
        failure: Optional[UserError] = None
        try:
            if not (quiet and mode == "off"):
                self._remote_status = {"mode": mode, "state": "starting"}  # type: ignore[typeddict-item]
                self._emit()
            try:
                st = await (self.remote.resolve(*resolve) if resolve else self.remote.apply(mode))
            except Exception as e:  # noqa: BLE001
                if resolve is not None and isinstance(e, UserError):
                    # Tailscale refused to remove the other share: say so, the choice is still open.
                    failure = e
                    st = await self.remote.status()
                else:
                    log.exception("remote access change failed")
                    st = {"mode": mode, "state": "error",
                          "message": "Oracle couldn't change remote access. Details are in Settings → Logs."}
            self._remote_status = st
            self._remote_listen_error = ""
            if self.gateway:
                try:
                    await self.gateway.set_extra_hosts(self.remote.bind_addrs())
                except (OSError, ValueError):
                    log.exception("could not listen on the home network")
                    self._remote_listen_error = (
                        f"Oracle couldn't listen on your home network. Another program may be using port "
                        f"{self.config.get()['port']}, or Windows blocked it. Details are in Settings → Logs.")
                    self._remote_status = {"mode": mode, "state": "error", "message": self._remote_listen_error}
        finally:
            self._remote_applying -= 1
        self._emit()
        if failure is not None:
            raise failure
        return dict(self._remote_status)  # type: ignore[return-value]

    async def remote_urls(self) -> list[str]:
        try:
            urls = await self.remote.urls()
        except Exception:  # noqa: BLE001
            return [self.gateway.local_url().rstrip("/")] if self.gateway else []
        try:
            self._set_remote_status(await self.remote.status())  # (urls() just checked it)
        except Exception:  # noqa: BLE001
            log.debug("remote status after urls failed", exc_info=True)
        return urls

    # ------------------------------------------------------------------
    # misc
    # ------------------------------------------------------------------

    def logs(self, source: str, tail: int) -> str:
        tail = max(1, min(int(tail or 500), 5000))
        if source == "server":
            return self.server_log.tail(tail)
        if source == "voice":
            return self.voice_log.tail(tail)
        return self.app_log.tail(tail)


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------


def _brief(message: str) -> str:
    """A llama.cpp status message without the raw log lines the supervisor appends to it (people
    see those in Settings → Logs, not in a status line or a chat)."""
    if not message:
        return ""
    head, sep, _ = message.partition(_LOG_TAIL_MARK)
    head = head.strip()
    if sep:
        head += " Details are in Settings → Logs."
    return head


def _is_download_id(mid: str) -> bool:
    """A model llama.cpp downloaded ("user/repo:QUANT"), as opposed to a model found in a folder
    (whose ids never contain "/"). llama.cpp may list either kind as a "preset" model."""
    return isinstance(mid, str) and "/" in mid and not engines_mod.is_remote(mid)


_SAMPLING_KEYS = ("temperature", "topP", "topK", "minP", "presencePenalty")
# The settings of a model on another machine that this one keeps (the rest are set over there).
_REMOTE_KEYS = (*_SAMPLING_KEYS, "systemPrompt")


def _cache_load_args(s: ModelSettings, backend: str, has_gpu: bool, auto_ctx: int) -> dict[str, str]:
    """The settings of a downloaded model that llama.cpp needs when it loads the model: a context
    size the user chose, GPU layers, thinking and "vision off". An "Auto" context comes from the
    [*] section and sampling settings are sent with each request, so a model with only those
    gets no section of its own."""
    load = {k: v for k, v in (s or {}).items() if k not in _SAMPLING_KEYS}
    args = llamasrv.build_args(load, backend, 0, has_gpu, auto_ctx)  # type: ignore[arg-type]
    auto = llamasrv.build_args({}, backend, 0, has_gpu, auto_ctx)
    ctx_only = llamasrv.build_args({"contextSize": load.get("contextSize")},  # type: ignore[typeddict-item]
                                   backend, 0, has_gpu, auto_ctx)
    if ctx_only == auto:
        for key in auto:
            args.pop(key, None)
    return args


@dataclass(frozen=True)
class _LostLoan:
    """A model here used the memory of another machine, and that machine went away."""

    machine: str
    name: str
    at: float  # (time.monotonic)
    wall: float  # (time.time, as HelperLink.last_seen)
    often: bool  # it happened several times lately: Oracle doesn't load the model again by itself

    def text(self, model: str, loading: bool = False) -> str:
        why = f"{self.name} stopped lending its memory to {model}"
        if loading:
            return f"{why}. Oracle is loading the model again."
        if self.often:
            return (f"{why} several times. Check that {self.name} stays awake and connected (a cable helps). "
                    "The model loads with your next message.")
        return f"{why}, so the model was unloaded. It loads again when {self.name} is back or with your next message."


def _router_state(rm: llamasrv.RouterModel) -> str:
    if rm.status in ("loaded", "loading", "sleeping", "downloading"):
        return rm.status
    if rm.failed:
        return "failed"
    return "unloaded"


def _file_size(path: str) -> int:
    try:
        return os.path.getsize(path) if path else 0
    except OSError:
        return 0


def _tag_num(tag: str) -> int:
    try:
        return int(tag.lstrip("bB"))
    except ValueError:
        return 0


def _valid_hf_id(mid: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][\w.-]*/[\w.-]+(:[\w.-]+)?", mid)) and len(mid) <= 200


def _context_setting(settings: dict) -> int:
    """A model's chosen context size: 0 = Auto, -1 = Max, else the tokens."""
    v = settings.get("contextSize") if isinstance(settings, dict) else None
    if isinstance(v, int) and not isinstance(v, bool) and (v == -1 or v > 0):
        return v
    return 0


def _clean_model_settings(s: dict) -> ModelSettings:
    out: dict[str, Any] = {}
    for k, v in s.items():
        if k not in _MODEL_SETTINGS_KEYS or v is None or v == "":
            continue
        if k == "contextSize":
            v = int(v)
            if v < -1 or v > 4_194_304:
                raise UserError("Context size is out of range.")
        elif k == "gpuLayers":
            if isinstance(v, bool) or not isinstance(v, (str, int)):
                raise UserError('GPU layers must be "auto", "all" or a number.')
            v = str(v).strip().lower()
            if v not in ("auto", "all") and not (v.isascii() and v.isdigit()):
                raise UserError('GPU layers must be "auto", "all" or a number.')
            if v not in ("auto", "all"):
                if len(v) > 9 or int(v) > llamasrv.MAX_GPU_LAYERS:
                    raise UserError(f"GPU layers must be {llamasrv.MAX_GPU_LAYERS} or less. "
                                    'Choose "all" to put the whole model on the GPU.')
                v = str(int(v))
        elif k == "thinking":
            v = str(v).lower()
            if v not in ("auto", "on", "off"):
                raise UserError('Thinking must be "auto", "on" or "off".')
        elif k in ("temperature", "topP", "minP", "presencePenalty"):
            v = float(v)
            if not (-2.0 <= v <= 5.0):
                raise UserError(f"{k} is out of range.")
        elif k == "topK":
            v = int(v)
            if not (0 <= v <= 1000):
                raise UserError("Top-K is out of range.")
        elif k == "vision":
            v = bool(v)
        elif k == "systemPrompt":
            v = str(v)[:20000]
        elif k == "speed":
            v = str(v).lower()
            if v not in speed_mod.MODES:
                raise UserError("The speed must be Standard, Eco, Fast or Turbo.")
            if v == "standard":
                continue  # (the default)
        elif k == "placement":
            v = str(v).lower()
            if v not in PLACEMENTS:
                raise UserError('Where the model runs must be "auto", "local" or "pool".')
            if v == "auto":
                continue  # (the default)
        out[k] = v
    return out  # type: ignore[return-value]
