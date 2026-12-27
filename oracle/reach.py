"""Working on another of the person's computers (Oracle 3.3): its folders, and its screen.

A chat runs on one machine (the one that keeps it). With this module a reply there can read and
change files in folders that are on *another* of the person's machines, and use the mouse and
keyboard of another machine, as long as that machine's own Oracle is running and its owner
switched this on there. Two machines take part, joined by the Machines pairing (``oracle.cluster``):

* **The machine that is worked on** runs a ``ReachGate``: a small server on 127.0.0.1 that only the
  sealed tunnel of a paired machine reaches (service "reach"). It never hands out raw file access
  or raw input. It runs *its own* folder tools (``oracle.tools.folders``) and *its own* screen run
  (``oracle.screen``) for the other machine, so every rule of this machine holds: only the folders
  in its own list, read-only stays read-only, the old version of a changed file is kept here (for
  Undo), the screen rules decide every action, the bar shows and Esc stops. Nothing is offered
  until the person switches it on, on this machine itself: ``shareFolders``, ``shareScreen`` and
  (Oracle 3.7) ``shareCommands``, for commands in this machine's terminal, each of them asked about.
* **The machine the chat runs on** has a ``Reach``: it lists what the paired machines offer, hands
  a tool call for a folder over there to that machine and brings the answer back, and passes the
  questions a call asks ("Change Notes/todo.txt?", "Click here?") to the chat, where the person
  answers them on whatever device they hold.

A call is a *job* on the gate: started with one request, followed with a long poll (the step's
changes and questions, then the result), answered and cancelled with further requests. So no
request stays open for longer than ``WAIT`` seconds, whatever the person takes to answer.

What comes back from the other machine is outside text like any file's: the gate's tools wrap it
(``wrap_untrusted``) before it leaves, and the names it offers are cleaned on arrival
(``cluster.read_reach``). Nothing here logs a path, a file name, a question or typed text.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import json
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Optional

import aiohttp
from aiohttp import web

from oracle import commands as commands_mod
from oracle import risks
from oracle import screen as screen_mod
from oracle import workfolders as wf
from oracle.autopilot import Autopilot
from oracle.config import write_json_atomic
from oracle.schema import NotFound, UserError
from oracle.tools import ToolContext, ToolResult, clean_name
from oracle.tools.folders import FolderKit, make_folder_tools
from oracle.tools.own import STEP_OUTPUT_CHARS
from oracle.tools.shell import TOOL_NAMES as COMMAND_TOOLS
from oracle.tools.shell import ShellKit, make_shell_tools

log = logging.getLogger(__name__)

__all__ = ["Reach", "ReachGate", "RemoteComputerTool", "RemoteScreenSession", "remote_folder_id", "split_folder_id"]

MAX_BODY = 6 * 1024 * 1024  # (write_file carries up to a million characters)
WAIT = 25.0  # seconds a long poll stays open
CALL_TIMEOUT = 20.0  # an ordinary request to the other machine
JOB_KEEP = 120.0  # a finished job is forgotten after this long
MAX_JOBS = 64
# A machine that is being switched off says for a moment that it shares nothing, before it is gone. Only a "no"
# that lasts this long means that its commands were switched off there (Oracle 3.12).
COMMANDS_NO_SECONDS = 30.0
HEARTBEAT = 75.0  # a screen run nobody asked about for this long ends (the other machine went away)
REMOTE_ARM_SECONDS = screen_mod.ARM_SECONDS
CHANGE_KEEP_DAYS = wf.KEEP_DAYS
FOLDER_TOOLS = ("list_folder", "find_in_folder", "open_file", "write_file", "edit_file", "move_file", "delete_file")
# What a step of the other machine may change in the step here.
STEP_KEYS = ("status", "ask", "askId", "askKind", "diff", "detail", "typed", "code", "risk")
RESULT_TEXT = 400_000
MAX_IMAGE = 3 * 1024 * 1024  # characters of one screenshot's data: address

_MACHINE_RE = re.compile(r"^[0-9a-f]{32}$")
_FOLDER_RE = re.compile(r"^[a-f0-9]{12}$")
_REMOTE_FOLDER_RE = re.compile(r"^([0-9a-f]{32})\.([a-f0-9]{12})$")
_CHAT_RE = re.compile(r"^[a-f0-9]{8,32}$")
_STEP_RE = re.compile(r"^s[0-9]{1,6}$|^$")
_RUN_RE = re.compile(r"^[a-f0-9]{12}$")
_ASK_RE = re.compile(r"^[0-9a-f]{1,32}$")
_JOB_RE = re.compile(r"^[0-9a-f]{24}$")
_CHANGE_RE = re.compile(r"^[a-f0-9]{12}$")
_RISK_RE = re.compile(r"^[a-z]{1,20}$")

MSG_UNKNOWN = "This machine doesn't know you."
MSG_FOLDERS_OFF = "{name} doesn't let its other machines use its folders any more. The user can switch that on there."
MSG_COMMANDS_OFF = ("{name} doesn't let its other machines run commands on it. The user can switch that on there: "
                    "Settings → Machines → “Run commands here”.")
MSG_SCREEN_OFF = "{name} doesn't let its other machines use its screen."
MSG_JOB_GONE = "That work isn't running here any more."
MSG_UNREACHABLE = "Oracle couldn't reach {name}. Tell the user: it may be off, asleep, or Oracle isn't running there."
STEP_UNREACHABLE = "{name} didn't answer."
# A command that was handed over, and then no answer: nobody here knows what became of it (Oracle 3.12).
MSG_UNKNOWN_END = ("The connection to {name} broke after the command was sent. It is NOT known whether it ran, finished or is "
                   "still running there. Don't run it again: first check on {name}, with a command that only looks, what it "
                   "did. If {name} doesn't answer, tell the user that the result is unknown.")
STEP_UNKNOWN_END = "The connection to {name} broke: it isn't known whether this ran or finished"
MSG_COMMANDS_ENDED = ("{name} stopped this: this computer may not run commands there any more. Part of it may have been done. "
                      "Tell the user.")
MSG_BAD = "That request can't be used."
NOTICE_REMOTE_ENDED = "Screen control of {name} ended: {reason}."
NOTICE_REMOTE_SKIPPED = "Screen control of {name} wasn't used: {reason}."
ARM_GONE = "That machine isn't on the Machines page any more."
ARM_OFFLINE = "{name} doesn't answer right now. It must be on, with Oracle running."
ARM_NOT_SHARED = ("{name} doesn't let your other machines use its screen. On {name}, open Settings → Machines → "
                  "“Let my other machines work on this one” and switch on “Use this screen”.")
ARM_REMOTE_WHY = "{name} can't be used right now: {why}."


def remote_folder_id(machine_id: str, folder_id: str) -> str:
    """The id a folder on another machine has here: ``<machine id>.<its id there>``."""
    return f"{machine_id}.{folder_id}"


def split_folder_id(folder_id: Any) -> tuple[str, str]:
    """(machine id, folder id there) of a folder on another machine, or ("", "")."""
    found = _REMOTE_FOLDER_RE.match(folder_id) if isinstance(folder_id, str) else None
    return (found.group(1), found.group(2)) if found else ("", "")


# ---------------------------------------------------------------------------
# What travels between the two machines
# ---------------------------------------------------------------------------


def result_out(result: ToolResult) -> dict[str, Any]:
    """A tool's result as it is sent to the machine the chat runs on."""
    out: dict[str, Any] = {"text": result.text, "ok": result.ok}
    for key in ("invalid", "refused", "acted", "last", "waiting", "moving"):
        if getattr(result, key):
            out[key] = True
    for key in ("summary", "error", "image_note", "short_note", "end_run"):
        if getattr(result, key):
            out[key] = getattr(result, key)
    if result.images:
        out["images"] = list(result.images)
    if result.step:
        out["step"] = {k: v for k, v in result.step.items() if isinstance(v, (str, int, bool))}
    return out


def _text(value: Any, limit: int) -> str:
    return value[:limit] if isinstance(value, str) else ""


def result_in(obj: Any) -> ToolResult:
    """The other machine's result as the tool loop here takes it. Only fields of the expected
    kind are taken, each within its limit; anything else is dropped."""
    if not isinstance(obj, dict) or not isinstance(obj.get("text"), str):
        return ToolResult("The other computer's answer couldn't be read.", ok=False,
                          error="The other computer's answer couldn't be read.")
    images = [i for i in (obj.get("images") if isinstance(obj.get("images"), list) else [])[:2]
              if isinstance(i, str) and i.startswith("data:image/jpeg;base64,") and len(i) <= MAX_IMAGE]
    step = {k: v for k, v in (obj.get("step") if isinstance(obj.get("step"), dict) else {}).items()
            if k in ("detail", "change", "diff", "shot", "typed", "code", "output", "problem") and isinstance(v, (str, int)) and not isinstance(v, bool)}
    for key, limit in (("detail", 200), ("diff", wf.MAX_DIFF_CHARS + 200), ("shot", 40), ("change", 12),
                       ("code", commands_mod.MAX_COMMAND_CHARS), ("output", STEP_OUTPUT_CHARS + 100), ("problem", 1_000)):
        if isinstance(step.get(key), str):
            step[key] = step[key][:limit]
    if "change" in step and not (isinstance(step["change"], str) and _CHANGE_RE.match(step["change"])):
        step.pop("change")
    return ToolResult(
        text=obj["text"][:RESULT_TEXT], ok=obj.get("ok") is True, invalid=obj.get("invalid") is True,
        refused=obj.get("refused") is True, acted=obj.get("acted") is True, last=obj.get("last") is True,
        waiting=obj.get("waiting") is True, moving=obj.get("moving") is True,
        summary=_text(obj.get("summary"), 200), error=_text(obj.get("error"), 400),
        image_note=_text(obj.get("image_note"), 2000), short_note=_text(obj.get("short_note"), 200),
        end_run=_text(obj.get("end_run"), 400), images=images, step=step)


def step_in(obj: Any) -> dict[str, Any]:
    """The changes to a step that the other machine reports, as ``ctx.update_step`` takes them."""
    if not isinstance(obj, dict):
        return {}
    out: dict[str, Any] = {}
    if obj.get("status") in ("running", "waiting"):
        out["status"] = obj["status"]
    for key, limit in (("ask", 2000), ("diff", wf.MAX_DIFF_CHARS + 200), ("detail", 200)):
        if isinstance(obj.get(key), str):
            out[key] = obj[key][:limit]
    code = obj.get("code")
    if isinstance(code, str):
        if len(code) > commands_mod.MAX_COMMAND_CHARS:  # (never ask about a part of a command)
            return {}
        out["code"] = code
    if isinstance(obj.get("askId"), str) and _ASK_RE.match(obj["askId"]):
        out["askId"] = obj["askId"]
    if obj.get("askKind") in ("screen", "pause"):
        out["askKind"] = obj["askKind"]
    if isinstance(obj.get("risk"), str) and _RISK_RE.match(obj["risk"]):
        out["risk"] = obj["risk"]
    return out


def paths_asked(tool: str, question: str, args: dict) -> list[str]:
    """The paths a question of the other machine names ([]: not certain)."""
    for start, name in (("Change ", "edit_file"), ("Replace all the text of ", "write_file")):
        if tool == name and question.startswith(start) and question.endswith("?"):
            return [question[len(start):-1]]
    if tool == "move_file":
        src, dst = args.get("path"), args.get("to")
        if isinstance(src, str) and isinstance(dst, str) and question == f"Move {src} to {dst}?":
            return [src, dst]
    return []


# ---------------------------------------------------------------------------
# The machine that is worked on: the gate
# ---------------------------------------------------------------------------


@dataclass
class _Job:
    id: str
    user: str  # the machine it runs for
    kind: str  # "folders" | "screen"
    chat: str
    step: str
    events: list[dict[str, Any]] = field(default_factory=list)
    news: asyncio.Event = field(default_factory=asyncio.Event)
    task: Optional[asyncio.Task] = None
    done_at: float = 0.0
    run: Optional[_Run] = None
    ended: str = ""  # why this machine stopped it, for the other one

    def push(self, event: dict[str, Any]) -> None:
        self.events.append(event)
        self.news.set()


@dataclass
class _Run:
    """A screen run here for another machine."""

    id: str
    user: str
    name: str
    session: Any  # screen.ScreenSession
    seen: float
    stopped: str = ""  # the notice, once this machine stopped the run (Esc, the bar, the tray)
    news: asyncio.Event = field(default_factory=asyncio.Event)
    busy: Optional[_Job] = None


class ReachGate:
    """The gate on the machine that is worked on. ``start()`` listens on 127.0.0.1 (``port``).

    ``folders_on()`` / ``screen_on()``: the settings shareFolders / shareScreen of this machine.
    ``folder_list()``: this machine's folders (``FolderStore.list``). ``folder_kit(folders)``:
    this machine's ``FolderKit`` for a reply with those of its folders. ``undo(change id)``: put
    back what a change here replaced. ``screen``: this machine's ``ScreenController``.
    ``on_change()``: what the Machines page shows changed (a machine began or ended a run)."""

    def __init__(self, *, folders_on: Callable[[], bool], folder_list: Callable[[], list[dict]],
                 folder_kit: Callable[[list[dict]], FolderKit], asks: wf.Asks,
                 undo: Callable[[str], Awaitable[dict]], screen: Any = None,
                 screen_on: Callable[[], bool] = lambda: False, on_change: Callable[[], None] = lambda: None,
                 name: Callable[[], str] = lambda: "This machine", clock: Callable[[], float] = time.monotonic,
                 commands_on: Callable[[str], bool] = lambda machine: False,
                 shell_kit: Optional[Callable[[str], ShellKit]] = None) -> None:
        self._commands_on = commands_on  # (the machine's id) -> may that one run commands here (Oracle 3.12)
        self._shell_kit = shell_kit  # (the machine's id) -> this machine's ShellKit for it (Oracle 3.7)
        self._folders_on = folders_on
        self._folder_list = folder_list
        self._folder_kit = folder_kit
        self._asks = asks
        self._undo = undo
        self.screen = screen
        self._screen_on = screen_on
        self._on_change = on_change
        self._name = name
        self.clock = clock
        self.port = 0
        self._runner: Optional[web.AppRunner] = None
        self._tokens: dict[str, tuple[str, str]] = {}  # token -> (machine id, its name)
        self._by_user: dict[str, str] = {}
        self._jobs: dict[str, _Job] = {}
        self._runs: dict[str, _Run] = {}
        self._watch: Optional[asyncio.Task] = None
        self._why = ("", -1e9)

    # -- start and stop ---------------------------------------------------------------------

    async def start(self) -> None:
        if self._runner is not None:
            return
        app = web.Application(client_max_size=MAX_BODY, middlewares=[self._errors])
        r = app.router
        r.add_post("/folders/run", self._h_folders_run)
        r.add_post("/commands/run", self._h_commands_run)
        r.add_post("/changes/{change}/undo", self._h_undo)
        r.add_post("/screen/open", self._h_screen_open)
        r.add_post("/screen/step", self._h_screen_step)
        r.add_get("/screen/wait", self._h_screen_wait)
        r.add_post("/screen/close", self._h_screen_close)
        r.add_get("/jobs/{job}", self._h_job)
        r.add_post("/jobs/{job}/answer", self._h_answer)
        r.add_post("/jobs/{job}/cancel", self._h_cancel)
        runner = web.AppRunner(app, access_log=None, handle_signals=False)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        if not runner.addresses:
            await runner.cleanup()
            raise OSError("the gate for folders and the screen didn't get a port")
        self.port = int(runner.addresses[0][1])
        self._runner = runner
        self._watch = asyncio.ensure_future(self._watchdog())

    async def stop(self) -> None:
        watch, self._watch = self._watch, None
        if watch is not None:
            watch.cancel()
            with contextlib.suppress(BaseException):
                await watch
        for job in list(self._jobs.values()):
            if job.task is not None and not job.task.done():
                job.task.cancel()
        for run in list(self._runs.values()):
            await self._close_run(run)
        runner, self._runner = self._runner, None
        self.port = 0
        if runner is not None:
            await runner.cleanup()

    @web.middleware
    async def _errors(self, request: web.Request, handler: Any) -> web.StreamResponse:
        try:
            return await handler(request)
        except web.HTTPException:
            raise
        except UserError as exc:
            return web.json_response({"error": exc.message}, status=getattr(exc, "status", 400) or 400)
        except (asyncio.CancelledError, ConnectionError):
            raise
        except Exception:  # noqa: BLE001 - the other machine gets a plain sentence
            log.exception("A request of another machine's failed here")
            return web.json_response({"error": "That didn't work on the other computer."}, status=500)

    # -- who may come in, and what they are offered ------------------------------------------

    def offer(self, user: Any) -> Optional[dict[str, Any]]:
        """What this machine lets the paired machine ``user`` use (``cluster.EngineHooks.reach``):
        the gate's port, that machine's token, the folders and whether the screen may be used."""
        folders_on, screen_on = self._folders_on(), self._screen_on() and self.screen is not None
        commands_on = self._commands_on(user.id) and self._shell_kit is not None
        if not self.port or not (folders_on or screen_on or commands_on):
            return None
        token = self._by_user.get(user.id)
        if token is None:
            token = secrets.token_hex(24)
            self._by_user[user.id] = token
        self._tokens[token] = (user.id, clean_name(getattr(user, "name", "") or "", 60) or "another machine")
        folders: list[dict[str, Any]] = []
        if folders_on:
            try:
                folders = [{"id": f["id"], "name": f["name"], "access": f.get("access", "read")}
                           for f in self._folder_list()]
            except Exception:  # noqa: BLE001
                log.exception("Listing this machine's folders for another machine failed")
        return {"port": self.port, "token": token, "folders": folders,
                "screen": {"on": screen_on, "why": self._screen_why() if screen_on else ""}, "commands": commands_on}

    def forget(self, user: Any) -> None:
        """That machine was removed here: its token goes, and what it was doing stops."""
        token = self._by_user.pop(getattr(user, "id", ""), None)
        if token:
            self._tokens.pop(token, None)
        for run in [r for r in self._runs.values() if r.user == getattr(user, "id", "")]:
            asyncio.ensure_future(self._close_run(run))
        self.end_commands(gone=getattr(user, "id", ""))

    def end_commands(self, gone: str = "") -> None:
        """What a machine runs here ends when it may not run commands here any more (or was removed:
        ``gone``): its commands under way, also one still asked about, and the programs it left running."""
        if self._shell_kit is None:
            return
        for job in list(self._jobs.values()):
            if job.kind == "commands" and job.task is not None and not job.task.done() and not self._may(job.user, gone):
                job.ended = MSG_COMMANDS_ENDED.format(name=self._name())
                job.task.cancel()
        commands = self._shell_kit("").commands
        for program in commands.programs():
            if program.owner and program.running and not self._may(program.owner, gone):
                asyncio.ensure_future(commands.stop(program.id))

    def _may(self, machine: str, gone: str = "") -> bool:
        return machine != gone and self._commands_on(machine)

    def forget_runs(self) -> None:
        """Sharing the screen was switched off here: every run of another machine's ends."""
        for run in list(self._runs.values()):
            asyncio.ensure_future(self._close_run(run))

    def _screen_why(self) -> str:
        """Why the screen can't be used at this moment ("" when it can), asked at most every
        ten seconds (it looks at the display)."""
        text, at = self._why
        if self.clock() - at < 10.0:
            return text
        try:
            text = self.screen.remote_problem() if self.screen is not None else screen_mod.WHY_NOT_WINDOWS
        except Exception:  # noqa: BLE001
            log.exception("Asking whether another machine may use the screen failed")
            text = "screen control isn't working there"
        if self._runs:  # (the run that is under way is this gate's own: say whose)
            text = "another of your machines is using its screen"
        self._why = (text, self.clock())
        return text

    def used_by(self) -> list[str]:
        """The names of the machines that are using this one's screen right now."""
        return [run.name for run in self._runs.values()]

    def _who(self, request: web.Request) -> tuple[str, str]:
        given = request.headers.get("Authorization", "")
        token = given[7:] if given.startswith("Bearer ") else ""
        for known, who in self._tokens.items():
            if secrets.compare_digest(known.encode(), token.encode()):
                return who
        raise UserError(MSG_UNKNOWN, 401)

    @staticmethod
    async def _body(request: web.Request) -> dict[str, Any]:
        try:
            obj = json.loads(await request.read())
        except (ValueError, UnicodeDecodeError) as exc:
            raise UserError(MSG_BAD, 400) from exc
        if not isinstance(obj, dict):
            raise UserError(MSG_BAD, 400)
        return obj

    @staticmethod
    def _ids(body: Mapping[str, Any]) -> tuple[str, str, str]:
        chat, step, run = body.get("chat"), body.get("step", ""), body.get("run")
        if not (isinstance(chat, str) and _CHAT_RE.match(chat) and isinstance(step, str) and _STEP_RE.match(step)
                and isinstance(run, str) and _RUN_RE.match(run)):
            raise UserError(MSG_BAD, 400)
        return chat, step, run

    # -- jobs ---------------------------------------------------------------------------------

    def _new_job(self, user: str, kind: str, chat: str, step: str) -> _Job:
        now = self.clock()
        for jid in [j.id for j in self._jobs.values() if j.done_at and now - j.done_at > JOB_KEEP]:
            self._jobs.pop(jid, None)
        if len(self._jobs) >= MAX_JOBS:
            raise UserError("The other computer is doing too much at once. Try again in a moment.", 429)
        job = _Job(id=secrets.token_hex(12), user=user, kind=kind, chat=chat, step=step)
        self._jobs[job.id] = job
        return job

    def _job(self, request: web.Request, user: str) -> _Job:
        job = self._jobs.get(request.match_info.get("job", ""))
        if job is None or job.user != user:
            raise UserError(MSG_JOB_GONE, 404)
        return job

    def _context(self, job: _Job, run_id: str, body: Mapping[str, Any], *, from_pc: bool) -> ToolContext:
        budget = body.get("budget")
        budget = budget if isinstance(budget, int) and not isinstance(budget, bool) else 6000
        return ToolContext(chat_id=job.chat, message_id="", run_id=run_id, from_pc=from_pc, model_id="", n_ctx=0,
                           budget_chars=max(300, min(budget, 200_000)), more_room=body.get("more") is not False,
                           user_texts=[], reply_sources=[], earlier_sources=[], next_n=lambda: 1,
                           update_step=lambda **fields: job.push({"step": fields}), step_id=job.step)

    def _start(self, job: _Job, work: Callable[[], Awaitable[ToolResult]]) -> None:
        async def run() -> None:
            try:
                result = await work()
            except asyncio.CancelledError:
                result = ToolResult(job.ended or "Stopped.", ok=False, error="Stopped.")
            except Exception:  # noqa: BLE001 - the model gets a sentence, the log the reason
                log.exception("A tool run for another machine failed")
                result = ToolResult("That didn't work on the other computer.", ok=False,
                                    error="That didn't work on the other computer.")
            job.done_at = self.clock()
            job.push({"done": result_out(result)})

        job.task = asyncio.ensure_future(run())

    async def _h_job(self, request: web.Request) -> web.Response:
        user, _name = self._who(request)
        job = self._job(request, user)
        raw = request.query.get("after", "0")
        after = int(raw) if raw.isdigit() and len(raw) < 7 else 0
        if len(job.events) <= after:
            job.news.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(job.news.wait(), WAIT)
        if job.run is not None:
            job.run.seen = self.clock()
        return web.json_response({"events": job.events[after:]})

    async def _h_answer(self, request: web.Request) -> web.Response:
        user, _name = self._who(request)
        job = self._job(request, user)
        body = await self._body(request)
        ask_id, answer = body.get("askId"), body.get("answer")
        if not (isinstance(ask_id, str) and _ASK_RE.match(ask_id)) or answer not in wf.ANSWERS:
            raise UserError(MSG_BAD, 400)
        if job.kind == "screen":
            ok = job.run is not None and job.run.session.answer(ask_id, "skip" if answer == "deny" else "allow")
        else:
            ok = self._asks.answer(job.chat, job.step, answer, ask_id)
        if not ok:
            raise UserError("This question isn't waiting for an answer any more.", 409)
        return web.json_response({"ok": True})

    async def _h_cancel(self, request: web.Request) -> web.Response:
        user, _name = self._who(request)
        job = self._job(request, user)
        if job.task is not None and not job.task.done():
            job.task.cancel()
        return web.json_response({"ok": True})

    # -- folders ------------------------------------------------------------------------------

    def _kit(self, wanted: Any) -> FolderKit:
        """This machine's kit for a reply over there, with the folders it switched on: only
        folders that are in this machine's own list now, under the names they have over there."""
        if not isinstance(wanted, list) or not wanted or len(wanted) > wf.MAX_FOLDERS:
            raise UserError(MSG_BAD, 400)
        mine = {f["id"]: f for f in self._folder_list()}
        folders: list[dict] = []
        names: set[str] = set()
        for item in wanted:
            fid = item.get("id") if isinstance(item, dict) else None
            name = wf._clean_name(item.get("name")) if isinstance(item, dict) else ""
            if not isinstance(fid, str) or fid not in mine or not name or name.lower() in names:
                continue
            names.add(name.lower())
            folders.append({**mine[fid], "name": name})
        if not folders:
            raise UserError(wf.MSG_FOLDER_GONE, 404)
        return self._folder_kit(folders)

    async def _h_folders_run(self, request: web.Request) -> web.Response:
        user, _name = self._who(request)
        if not self._folders_on():
            raise UserError(MSG_FOLDERS_OFF.format(name=self._name()), 403)
        body = await self._body(request)
        chat, step, run_id = self._ids(body)
        name, args = body.get("tool"), body.get("args")
        if name not in FOLDER_TOOLS or not isinstance(args, dict):
            raise UserError(MSG_BAD, 400)
        kit = await asyncio.to_thread(self._kit, body.get("folders"))
        tool = next((t for t in make_folder_tools(kit) if t.spec.name == name), None)
        job = self._new_job(user, "folders", chat, step)
        ctx = self._context(job, run_id, body, from_pc=False)

        async def work() -> ToolResult:
            if tool is None:  # (a tool that changes, and none of these folders may be changed)
                return ToolResult("These folders are shared for reading only, so Oracle can't change anything in "
                                  "them. The user can allow changes on that computer, in Settings → Folders.",
                                  ok=False, error="These folders are shared for reading only.")
            return await tool.run(args, ctx)

        self._start(job, work)
        return web.json_response({"job": job.id})

    # -- commands (Oracle 3.7) ------------------------------------------------------------------

    async def _h_commands_run(self, request: web.Request) -> web.Response:
        """Run one of the two terminal tools here. This machine makes the question from the command
        it was sent, and runs exactly that command only after its answer."""
        user, _name = self._who(request)
        if not self._commands_on(user) or self._shell_kit is None:
            raise UserError(MSG_COMMANDS_OFF.format(name=self._name()), 403)
        body = await self._body(request)
        chat, step, run_id = self._ids(body)
        name, args = body.get("tool"), body.get("args")
        if name not in COMMAND_TOOLS or not isinstance(args, dict):
            raise UserError(MSG_BAD, 400)
        args = {k: v for k, v in args.items() if k not in ("machine", "computer", "host")}  # (never passed on)
        # (Both lists count: this machine's own, and that of the machine whose chat it is, which can't
        # look into what a command starts here.)
        kit = self._shell_kit(user)
        theirs = body.get("listed") if isinstance(body.get("listed"), list) else []
        words = [w[:100].lower() for w in theirs[:risks.MAX_LISTED] if isinstance(w, str) and len(w) >= 2]
        kit = replace(kit, listed=tuple(dict.fromkeys([*kit.listed, *words])))
        tool = next(t for t in make_shell_tools(kit) if t.spec.name == name)
        job = self._new_job(user, "commands", chat, step)
        ctx = self._context(job, run_id, body, from_pc=False)
        self._start(job, lambda: tool.run(args, ctx))
        return web.json_response({"job": job.id})

    async def _h_undo(self, request: web.Request) -> web.Response:
        self._who(request)
        if not self._folders_on():
            raise UserError(MSG_FOLDERS_OFF.format(name=self._name()), 403)
        change = request.match_info.get("change", "")
        if not _CHANGE_RE.match(change):
            raise NotFound(wf.MSG_CHANGE_GONE)
        info = await self._undo(change)
        return web.json_response({"ok": True, "change": {"id": change, "kind": info.get("kind", ""),
                                                         "shown": info.get("shown", ""), "undone": True}})

    # -- the screen ---------------------------------------------------------------------------

    async def _h_screen_open(self, request: web.Request) -> web.Response:
        user, name = self._who(request)
        ctl = self.screen
        if ctl is None or not self._screen_on():
            raise UserError(MSG_SCREEN_OFF.format(name=self._name()), 403)
        body = await self._body(request)
        chat = body.get("chat")
        if not (isinstance(chat, str) and _CHAT_RE.match(chat)):
            raise UserError(MSG_BAD, 400)
        why = ctl.remote_problem()
        if why:
            raise UserError(why, 409)
        wanted = body.get("maxActions")
        most = ctl.max_actions()
        actions = min(most, wanted) if isinstance(wanted, int) and not isinstance(wanted, bool) and wanted > 0 else most
        run = _Run(id=secrets.token_hex(12), user=user, name=name, session=None, seen=self.clock())

        def stopped(notice: str) -> None:  # (Esc, a corner, the bar, the tray, here)
            run.stopped = notice or "it was stopped on that computer"
            run.news.set()

        mixed = body.get("mixed") is True
        session = ctl.session(chat, task=_text(body.get("task"), 2000), stop=stopped, max_actions=actions,
                              coords="pixels" if body.get("coords") == "pixels" else "grid", remote=name, mixed=mixed)
        done = body.get("actions")
        if mixed and isinstance(done, int) and not isinstance(done, bool) and 0 <= done < 1_000_000:
            session.actions = done
        await session.__aenter__()
        run.session = session
        self._runs[run.id] = run
        self._why = ("", -1e9)
        self._on_change()
        return web.json_response({"session": run.id, "maxActions": actions})

    def _run(self, user: str, run_id: Any) -> _Run:
        run = self._runs.get(run_id) if isinstance(run_id, str) else None
        if run is None or run.user != user:
            raise UserError(MSG_JOB_GONE, 404)
        run.seen = self.clock()
        return run

    async def _h_screen_step(self, request: web.Request) -> web.Response:
        user, _name = self._who(request)
        body = await self._body(request)
        run = self._run(user, body.get("session"))
        _chat, step, run_id = self._ids({**body, "chat": run.session.chat_id})
        args = body.get("args")
        if not isinstance(args, dict):
            raise UserError(MSG_BAD, 400)
        if run.busy is not None and not run.busy.done_at:
            raise UserError("The other computer is still carrying out the step before.", 409)
        run.session.remote_asks_apps = body.get("askApps") is True
        listed = body.get("listed") if isinstance(body.get("listed"), list) else []
        run.session.remote_listed = tuple(w[:100] for w in listed[:risks.MAX_LISTED] if isinstance(w, str) and w)
        job = self._new_job(user, "screen", run.session.chat_id, step)
        job.run = run
        run.busy = job
        ctx = self._context(job, run_id, body, from_pc=True)
        image_role = "tool" if body.get("imageRole") == "tool" else "user"
        self._start(job, lambda: run.session.step(args, ctx, image_role=image_role))
        return web.json_response({"job": job.id})

    async def _h_screen_wait(self, request: web.Request) -> web.Response:
        """Held open by the machine that runs this: it learns at once when the run was stopped
        here, and this machine knows that the other one is still there."""
        user, _name = self._who(request)
        run = self._run(user, request.query.get("session"))
        if not run.stopped:
            run.news.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(run.news.wait(), WAIT)
        run.seen = self.clock()
        return web.json_response({"stopped": run.stopped})

    async def _h_screen_close(self, request: web.Request) -> web.Response:
        user, _name = self._who(request)
        body = await self._body(request)
        run = self._runs.get(body.get("session")) if isinstance(body.get("session"), str) else None
        if run is not None and run.user == user:
            await self._close_run(run)
        return web.json_response({"ok": True})

    async def _close_run(self, run: _Run) -> None:
        if self._runs.pop(run.id, None) is None:
            return
        job = run.busy
        if job is not None and job.task is not None and not job.task.done():
            job.task.cancel()
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(asyncio.shield(job.task), 3.0)
        try:
            await run.session.__aexit__(None, None, None)
        except Exception:  # noqa: BLE001
            log.exception("Ending another machine's screen run failed")
        run.stopped = run.stopped or "it ended"
        run.news.set()
        self._why = ("", -1e9)
        self._on_change()

    async def _watchdog(self) -> None:
        """A screen run whose machine went away (no request for HEARTBEAT seconds) ends: this
        screen is never left in a run that nobody follows."""
        while True:
            await asyncio.sleep(5.0)
            self.end_commands()  # (also a program that was just being started as the permission went)
            for run in [r for r in self._runs.values() if self.clock() - r.seen > HEARTBEAT]:
                log.warning("A screen run for another machine ended: that machine went quiet")
                await self._close_run(run)


# ---------------------------------------------------------------------------
# The machine the chat runs on
# ---------------------------------------------------------------------------


class ReachError(Exception):
    """A request to the other machine failed; ``message`` is a sentence."""

    def __init__(self, message: str, status: int = 0, sent: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.sent = sent  # it may have reached the other machine, whatever came back


class Reach:
    """What this machine's replies can use on the person's other machines.

    ``links()``: the paired machines (``cluster.HelperLink``). ``asks``: this machine's questions
    (the chat's answers go there). ``changes_path``: where it is noted which machine a change was
    made on (for Undo). ``shots_dir``: this machine's ``screens/`` folder (the screenshots of a
    run on another machine are kept here, where the chat is). ``on_change()``: the status changed."""

    def __init__(self, *, links: Callable[[], Iterable[Any]], asks: wf.Asks, changes_path: Path,
                 shots_dir: Optional[Path] = None, on_change: Callable[[], None] = lambda: None,
                 clock: Callable[[], float] = time.monotonic, auto: Optional[Autopilot] = None) -> None:
        self.auto = auto  # the mode the person chose, which may answer in their place (Oracle 3.7)
        self._links = links
        self._asks = asks
        self._changes_path = Path(changes_path)
        # The machines that let this one run commands when they last answered (Oracle 3.12): while one of
        # them is off, a chat can say so instead of having no tool for it. Kept beside the changes.
        self._ran_path = self._changes_path.with_name("remote-commands.json")
        self._ran: Optional[set[str]] = None
        self._no_since: dict[str, float] = {}  # (machine id) -> since when it says no
        self.shots_dir = Path(shots_dir) if shots_dir is not None else None
        self._on_change = on_change
        self.clock = clock
        self._http: Optional[aiohttp.ClientSession] = None
        self._changes: Optional[dict[str, dict[str, Any]]] = None
        self._armed: dict[str, tuple[str, float]] = {}  # chat id -> (machine id, switched on or last used)
        self._why: dict[str, str] = {}
        self._active: dict[str, RemoteScreenSession] = {}  # chat id -> the run

    async def close(self) -> None:
        if self._http is not None and not self._http.closed:
            await self._http.close()
        self._http = None

    # -- the machines and what they offer ------------------------------------------------------

    def _link(self, machine_id: str) -> Any:
        for link in self._links():
            if link.helper.id == machine_id:
                return link
        return None

    def machines(self) -> list[dict[str, Any]]:
        """Every paired machine and what it lets this one use: {"id", "name", "online",
        "folders": how many, "screen": bool, "screenWhy": why its screen can't be used now, "commands": may
        this one run commands there now, "commandsAway": it may, but that machine doesn't answer}."""
        out = []
        known = self._know_commands()
        for link in sorted(self._links(), key=lambda x: x.helper.name.lower()):
            ok = bool(link.reaches())
            offer = link.reach if ok and isinstance(link.reach, dict) else {}
            screen = offer.get("screen") if isinstance(offer.get("screen"), dict) else {}
            out.append({"id": link.helper.id, "name": link.helper.name, "online": bool(link.online),
                        "shares": ok, "folders": len(offer.get("folders") or []),
                        "screen": screen.get("on") is True, "screenWhy": str(screen.get("why") or ""),
                        "commands": offer.get("commands") is True,
                        "commandsAway": link.helper.id in known and not link.online and bool(link.helper.enabled)})
        return out

    def _know_commands(self) -> set[str]:
        """The ids of the machines that let this one run commands, as each last said."""
        if self._ran is None:
            try:
                raw = json.loads(self._ran_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = None
            self._ran = {m for m in raw if isinstance(m, str)} if isinstance(raw, list) else set()
        now = set(self._ran)  # (one that isn't linked yet, as while Oracle starts, is not forgotten)
        for link in self._links():
            if link.online:
                may = bool(link.reaches()) and isinstance(link.reach, dict) and link.reach.get("commands") is True
                if may:
                    now.add(link.helper.id)
                    self._no_since.pop(link.helper.id, None)
                elif self.clock() - self._no_since.setdefault(link.helper.id, self.clock()) >= COMMANDS_NO_SECONDS:
                    now.discard(link.helper.id)
            else:
                self._no_since.pop(link.helper.id, None)
        if now != self._ran:
            self._ran = now
            try:
                self._ran_path.write_text(json.dumps(sorted(now)), encoding="utf-8")
            except OSError:
                log.debug("noting which machines run commands failed", exc_info=True)
        return now

    def version(self) -> str:
        """Changes when the folders the other machines offer change (Status.workFolders.version)."""
        parts = [(m["id"], m["shares"]) for m in self.machines()]
        names = [(f["id"], f["name"], f["access"]) for f in self.folders()]
        return f"{abs(hash(json.dumps([parts, names]))) % 10 ** 8:08d}"

    def folders(self, taken: Iterable[str] = ()) -> list[dict[str, Any]]:
        """The folders on the other machines, as GET /api/workfolders lists them and as a reply
        gets them: {"id": "<machine>.<id there>", "name": "Notes on Mac mini", "access",
        "remote": the machine's id, "machine": its name, "there": its name over there}. The name
        is the one the model writes paths with, so no two folders share one (``taken``: the names
        of this machine's own folders)."""
        used = {n.lower() for n in taken}
        out: list[dict[str, Any]] = []
        for link in sorted(self._links(), key=lambda x: x.helper.name.lower()):
            if not link.reaches() or not isinstance(link.reach, dict):
                continue
            machine = clean_name(link.helper.name, 30) or "another machine"
            for f in link.reach.get("folders") or []:
                base = wf._clean_name(f"{f['name'][:wf.MAX_NAME - len(machine) - 4]} on {machine}") or f["name"]
                name, n = base, 2
                while name.lower() in used:
                    name = f"{base[:wf.MAX_NAME - 3]} {n}"
                    n += 1
                used.add(name.lower())
                out.append({"id": remote_folder_id(link.helper.id, f["id"]), "name": name, "access": f["access"],
                            "remote": link.helper.id, "machine": link.helper.name, "there": f["name"], "path": ""})
        return out

    def clean_ids(self, ids: Iterable[Any]) -> list[str]:
        """Those of ``ids`` that are folders on another machine (whether or not it answers now)."""
        return [i for i in ids if isinstance(i, str) and _REMOTE_FOLDER_RE.match(i)]

    def in_use(self, chat: Mapping[str, Any], taken: Iterable[str] = ()) -> list[dict[str, Any]]:
        """The folders on other machines that a reply in ``chat`` may use: those the chat has
        switched on that are offered right now."""
        own = chat.get("folders") if isinstance(chat.get("folders"), list) else []
        wanted = set(self.clean_ids(own))
        if not wanted:
            return []
        return [f for f in self.folders(taken) if f["id"] in wanted]

    # -- requests ------------------------------------------------------------------------------

    def _client(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(trust_env=False, connector=aiohttp.TCPConnector(limit=32))
        return self._http

    async def _call(self, link: Any, method: str, path: str, body: Optional[dict] = None, *,
                    timeout: float = CALL_TIMEOUT) -> dict[str, Any]:
        name = link.helper.name
        if not link.reaches():
            raise ReachError(MSG_UNREACHABLE.format(name=name))
        url = f"http://127.0.0.1:{link.reach_port}{path}"
        headers = {"Authorization": f"Bearer {link.reach_token}"}
        try:
            async with self._client().request(method, url, json=body, headers=headers,
                                              timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                raw = await resp.content.read(MAX_BODY + 1)
                try:
                    obj = json.loads(raw)
                except ValueError:
                    obj = None
                if resp.status >= 400 or not isinstance(obj, dict):
                    message = obj.get("error") if isinstance(obj, dict) and isinstance(obj.get("error"), str) else ""
                    raise ReachError(" ".join(message.split())[:300] or MSG_UNREACHABLE.format(name=name), resp.status,
                                     sent=resp.status >= 500 or resp.status < 400)
                return obj
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            link.poke()
            raise ReachError(MSG_UNREACHABLE.format(name=name),
                             sent=not isinstance(exc, aiohttp.ClientConnectorError)) from exc

    async def _follow(self, link: Any, job: str, ctx: ToolContext, *, screen: bool, tool: str = "",
                      args: Optional[dict] = None) -> ToolResult:
        """Follow a job on the other machine to its result: its step changes go to the step
        here, its questions to the chat here, the answers back."""
        asking: Optional[asyncio.Task] = None
        after = 0

        def stop_asking() -> None:
            nonlocal asking
            if asking is not None and not asking.done():
                asking.cancel()
            asking = None

        try:
            while True:
                got = await self._call(link, "GET", f"/jobs/{job}?after={after}", timeout=WAIT + 15.0)
                events = got.get("events") if isinstance(got.get("events"), list) else []
                for event in events:
                    after += 1
                    if not isinstance(event, dict):
                        continue
                    if "done" in event:
                        return result_in(event["done"])
                    fields = step_in(event.get("step"))
                    if not fields:
                        continue
                    stop_asking()
                    if fields.get("status") == "waiting" and fields.get("askId"):
                        asking = asyncio.ensure_future(self._ask(link, job, fields, ctx, screen=screen, tool=tool,
                                                                 args=args))
                    else:
                        fields.pop("askId", None)
                        fields.pop("askKind", None)
                        ctx.update_step(**fields)
        except asyncio.CancelledError:
            with contextlib.suppress(BaseException):
                await asyncio.shield(asyncio.wait_for(self._call(link, "POST", f"/jobs/{job}/cancel", {}), 5.0))
            raise
        finally:
            stop_asking()

    async def _ask(self, link: Any, job: str, fields: dict[str, Any], ctx: ToolContext, *, screen: bool,
                   tool: str = "", args: Optional[dict] = None) -> None:
        """A question of the other machine's, asked in the chat here. "Allow all in this reply" for a
        folder is kept here only (it ends when the person writes "ask me first"); a question about the
        screen or a command has no "allow all". The mode the person chose on this machine may answer in
        their place, only this one question; what is risky about it, the other machine says (it knows
        the file, the script or the window)."""
        ask_id, said = fields["askId"], fields.get("risk", "")
        fields = {key: value for key, value in fields.items() if key != "risk"}
        verdict = None
        if self.auto is not None and self.auto.on and fields.get("askKind") != "pause":
            risk = self._risk(said, fields, tool, args or {}, screen=screen)
            verdict = self.auto.judge(risk, ctx.user_texts)
        screen = screen or tool in COMMAND_TOOLS  # (asked each time: no "allow all")
        if not screen and self._asks.allowed_all(ctx.run_id):
            answer = "allow"
        elif verdict is not None and verdict.allow:
            kept = {key: fields[key] for key in ("diff", "detail", "code") if key in fields}
            ctx.update_step(status="running", auto=True, **kept)
            answer = "allow"
        else:
            if verdict is not None:
                fields = {**fields, "autoWhy": verdict.why}
            if screen:
                fields = {**fields, "askOnce": True}
            ctx.update_step(**fields)
            try:
                answer = await self._asks.ask(ctx.chat_id, ctx.step_id or "", ctx.run_id, once=screen, ask_id=ask_id)
            finally:
                ctx.update_step(status="running")
        with contextlib.suppress(ReachError):
            await self._call(link, "POST", f"/jobs/{job}/answer", {"askId": ask_id, "answer": answer})

    def _risk(self, said: str, fields: Mapping[str, Any], tool: str, args: dict, *, screen: bool) -> str:
        """What is risky about what the other machine asks. ``said``: its own word for it ("none"
        for an ordinary action), "" from an Oracle before 3.8, whose question is read here."""
        ask, code, diff = (str(fields.get(key) or "") for key in ("ask", "code", "diff"))
        listed = self.auto.listed if self.auto is not None else ()
        if risks.is_listed([ask, code, diff, str(fields.get("detail") or "")], listed):
            return "listed"
        if said:
            return "" if said == "none" else said
        if screen:
            return risks.screen(program_="", title=ask) or "unknown"
        if tool in COMMAND_TOOLS:
            return risks.command_elsewhere(code) if tool == "run_command" else ""
        return risks.folder(tool, paths_asked(tool, ask, args), changed=diff,
                            whole_folder=ask.startswith("Delete the folder "))

    # -- folders -------------------------------------------------------------------------------

    def runner(self, folders: list[dict]) -> Callable[[str, str, dict, ToolContext], Awaitable[ToolResult]]:
        """``FolderKit.remote`` for a reply with these folders."""
        by_machine: dict[str, list[dict[str, str]]] = {}
        for f in folders:
            machine, there = split_folder_id(f.get("id"))
            if machine and f.get("remote") == machine:
                by_machine.setdefault(machine, []).append({"id": there, "name": f["name"]})

        async def run(machine: str, tool: str, args: dict, ctx: ToolContext) -> ToolResult:
            link = self._link(machine)
            if link is None or machine not in by_machine:
                return ToolResult(MSG_UNREACHABLE.format(name="that computer"), ok=False,
                                  error=STEP_UNREACHABLE.format(name="That computer"))
            name = clean_name(link.helper.name, 60)
            try:
                started = await self._call(link, "POST", "/folders/run", {
                    "tool": tool, "args": args, "folders": by_machine[machine], "chat": ctx.chat_id,
                    "step": ctx.step_id or "", "run": ctx.run_id, "budget": ctx.budget_chars, "more": ctx.more_room})
                job = started.get("job")
                if not (isinstance(job, str) and _JOB_RE.match(job)):
                    raise ReachError(MSG_UNREACHABLE.format(name=name))
                result = await self._follow(link, job, ctx, screen=False, tool=tool, args=args)
            except ReachError as exc:
                return ToolResult(exc.message, ok=False, error=exc.message if exc.status else
                                  STEP_UNREACHABLE.format(name=name))
            change = result.step.get("change")
            if isinstance(change, str) and change:
                await asyncio.to_thread(self._note_change, change, machine, ctx.chat_id)
            return result

        return run

    # -- commands (Oracle 3.7) ------------------------------------------------------------------

    def command_machines(self, own: str = "") -> tuple[dict[str, str], list[str]]:
        """({name: id} of the machines that let this one run commands now, the names of those that
        don't). ``own``: this machine's name, which no other may take."""
        named = self._named(own)
        return ({name: m["id"] for name, m in named if m["commands"]}, [name for name, m in named if not m["commands"]])

    def commands_away(self, own: str = "") -> dict[str, str]:
        """{name: id} of the machines that let this one run commands but don't answer now."""
        return {name: m["id"] for name, m in self._named(own) if m["commandsAway"]}

    def shells(self, own: str = "") -> dict[str, str]:
        """{name: the shell its commands run in} of the machines whose system is known."""
        systems = {link.helper.id: str(getattr(link.helper, "os", "") or "").lower() for link in self._links()}
        return {name: "PowerShell" if systems[m["id"]].startswith("win") else "zsh" if systems[m["id"]].startswith("mac") else "bash"
                for name, m in self._named(own) if systems.get(m["id"])}

    def _named(self, own: str) -> list[tuple[str, dict[str, Any]]]:
        """Every paired machine with the one name it has here: no two are called the same."""
        taken, out = {own.lower()}, []
        for m in self.machines():
            name = clean_name(m["name"], 60) or "Another machine"
            base, n = name, 2
            while name.lower() in taken:
                name, n = f"{base} {n}", n + 1
            taken.add(name.lower())
            out.append((name, m))
        return out

    async def run_command_tool(self, machine: str, tool: str, args: dict, ctx: ToolContext) -> ToolResult:
        """``ShellKit.remote``: one of the terminal tools, run by the other machine."""
        link = self._link(machine)
        if link is None:
            return ToolResult(MSG_UNREACHABLE.format(name="that computer"), ok=False,
                              error=STEP_UNREACHABLE.format(name="That computer"))
        name = clean_name(link.helper.name, 60)
        folder = args.get("folder")
        if isinstance(folder, str):  # (a folder's name here, "Notes on Mac mini", is "Notes" over there)
            first, slash, rest = folder.replace("\\", "/").partition("/")
            there = next((f["there"] for f in self.folders() if f["remote"] == machine
                          and f["name"].lower() == first.lower()), "")
            if there:
                args = {**args, "folder": there + slash + rest}
        does = tool != "running_programs" or bool(args.get("stop"))  # (looking twice does no harm)
        handed = False
        try:
            started = await self._call(link, "POST", "/commands/run", {
                "tool": tool, "args": args, "chat": ctx.chat_id, "step": ctx.step_id or "", "run": ctx.run_id,
                "budget": ctx.budget_chars, "more": ctx.more_room,
                "listed": list(self.auto.listed) if self.auto is not None else []})
            handed = True
            job = started.get("job")
            if not (isinstance(job, str) and _JOB_RE.match(job)):
                raise ReachError(MSG_UNREACHABLE.format(name=name))
            return await self._follow(link, job, ctx, screen=False, tool=tool, args=args)
        except ReachError as exc:
            if does and (handed or exc.sent):
                return ToolResult(MSG_UNKNOWN_END.format(name=name), ok=False, error=STEP_UNKNOWN_END.format(name=name))
            return ToolResult(exc.message, ok=False, error=exc.message if exc.status else
                              STEP_UNREACHABLE.format(name=name))

    def _load_changes(self) -> dict[str, dict[str, Any]]:
        if self._changes is None:
            try:
                raw = json.loads(self._changes_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
            self._changes = {k: v for k, v in (raw if isinstance(raw, dict) else {}).items()
                             if isinstance(k, str) and _CHANGE_RE.match(k) and isinstance(v, dict)}
        return self._changes

    def _note_change(self, change: str, machine: str, chat_id: str) -> None:
        changes = self._load_changes()
        now = time.time()
        for old in [k for k, v in changes.items() if now - float(v.get("at") or 0) > CHANGE_KEEP_DAYS * 86400]:
            del changes[old]
        changes[change] = {"machine": machine, "chat": chat_id, "at": now}
        try:
            write_json_atomic(self._changes_path, changes)
        except (OSError, UserError):
            log.warning("Noting which machine a change was made on failed")

    def change_machine(self, change: str) -> tuple[str, str]:
        """(machine id, chat id) of a change made on another machine, or ("", "")."""
        found = self._load_changes().get(change)
        if not isinstance(found, dict):
            return "", ""
        return str(found.get("machine") or ""), str(found.get("chat") or "")

    async def undo(self, change: str) -> Optional[dict[str, Any]]:
        """Undo a change that was made on another machine: None when ``change`` wasn't;
        UserError with the reason when that machine can't do it now."""
        machine, chat_id = await asyncio.to_thread(self.change_machine, change)
        if not machine:
            return None
        link = self._link(machine)
        if link is None:
            raise UserError("The computer this change was made on isn't on the Machines page any more.", 409)
        try:
            got = await self._call(link, "POST", f"/changes/{change}/undo", {})
        except ReachError as exc:
            raise UserError(exc.message, 409 if exc.status in (0, 409) else exc.status) from exc
        info = got.get("change") if isinstance(got.get("change"), dict) else {}
        return {"id": change, "kind": _text(info.get("kind"), 20), "shown": _text(info.get("shown"), 400),
                "undone": True, "chatId": chat_id}

    # -- the screen ----------------------------------------------------------------------------

    def arm_problem(self, machine_id: str) -> str:
        """"" when a chat may be switched on for that machine's screen now, else the line why not."""
        link = self._link(machine_id) if isinstance(machine_id, str) and _MACHINE_RE.match(machine_id) else None
        if link is None:
            return ARM_GONE
        name = clean_name(link.helper.name, 60)
        if not link.online:
            return ARM_OFFLINE.format(name=name)
        offer = link.reach if link.reaches() and isinstance(link.reach, dict) else {}
        screen = offer.get("screen") if isinstance(offer.get("screen"), dict) else {}
        if screen.get("on") is not True:
            return ARM_NOT_SHARED.format(name=name)
        return ""

    def arm(self, chat_id: str, machine_id: str) -> None:
        self._armed[chat_id] = (machine_id, self.clock())
        self._why.pop(chat_id, None)
        self._on_change()

    def disarm(self, chat_id: str, why: str = "") -> None:
        was = self._armed.pop(chat_id, None) is not None
        if why:
            self._why[chat_id] = why
        if was:
            self._on_change()

    def armed(self, chat_id: str) -> str:
        """The machine whose screen this chat is switched on for ("" when none; off 30 minutes
        after it was switched on or last used)."""
        found = self._armed.get(chat_id)
        if found is None:
            return ""
        if chat_id not in self._active and self.clock() - found[1] > REMOTE_ARM_SECONDS:
            self._armed.pop(chat_id, None)
            return ""
        return found[0]

    def armed_all(self) -> dict[str, str]:
        return {cid: mid for cid in list(self._armed) if (mid := self.armed(cid))}

    def touch(self, chat_id: str) -> None:
        if chat_id in self._armed:
            self._armed[chat_id] = (self._armed[chat_id][0], self.clock())

    def active(self) -> dict[str, str]:
        """The runs under way: chat id -> the name of the machine whose screen is used."""
        return {cid: s.name for cid, s in self._active.items()}

    def gate(self, chat: Mapping[str, Any]) -> tuple[str, str]:
        """(machine id, "") when a reply in ``chat`` may use that machine's screen now;
        ("", notice) when the chat is switched on but the machine can't be used; ("", "") when
        the chat isn't switched on for another machine's screen."""
        chat_id = str(chat.get("id") or "")
        machine = self.armed(chat_id) if chat_id else ""
        if not machine:
            return "", ""
        link = self._link(machine)
        name = clean_name(link.helper.name, 60) if link is not None else "that machine"
        problem = self.arm_problem(machine)
        if not problem and link is not None:
            why = str((link.reach.get("screen") or {}).get("why") or "")
            if why:
                problem = ARM_REMOTE_WHY.format(name=name, why=why)
        if chat_id in self._active:
            problem = f"{name}'s screen is already being used by this chat."
        if problem:
            return "", NOTICE_REMOTE_SKIPPED.format(name=name, reason=problem.rstrip("."))
        return machine, ""

    def machine_name(self, machine_id: str) -> str:
        link = self._link(machine_id)
        return clean_name(link.helper.name, 60) if link is not None else ""

    def session(self, chat_id: str, machine_id: str, *, task: str, stop: Callable[[str], None], max_actions: int,
                coords: str, mixed: bool = False) -> RemoteScreenSession:
        return RemoteScreenSession(self, chat_id, machine_id, task=task, stop=stop, max_actions=max_actions,
                                   coords=coords, mixed=mixed)

    def screen_problem(self, machine: Mapping[str, Any]) -> str:
        """"" when that machine's screen (one of ``machines()``) can be used now, else why not, as a clause."""
        if not machine["online"]:
            return "it doesn't answer right now"
        if not machine["screen"]:
            return ("on that computer, “Use this screen” is off (Settings → Machines → “Let my other machines work on "
                    "this one”)")
        return machine["screenWhy"]

    def tool(self, coords: str = "grid", *, image_role: str = screen_mod.IMAGE_ROLE) -> RemoteComputerTool:
        return RemoteComputerTool(self, coords=coords, image_role=image_role)

    def stop(self, chat_id: str = "") -> None:
        """Stop the run of a chat (or every run) from here: the chat's Stop, quitting."""
        for cid, session in list(self._active.items()):
            if not chat_id or cid == chat_id:
                session.request_stop("you stopped it")

    def save_shot(self, chat_id: str, run_id: str, n: int, image: str) -> None:
        """Keep a screenshot of a run on another machine with the chat's own (``screens/``)."""
        if self.shots_dir is None or not (_CHAT_RE.match(chat_id) and _RUN_RE.match(run_id) and 0 < n < 1000):
            return
        try:
            data = base64.b64decode(image.split(",", 1)[1], validate=True)
        except (IndexError, ValueError, binascii.Error):
            return
        try:
            folder = self.shots_dir / chat_id / run_id
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "remote").write_text("1", encoding="ascii")  # (any of the person's devices may see these)
            (folder / f"{n:03d}.jpg").write_bytes(data)
        except OSError:
            log.warning("A screenshot of another machine could not be saved")


class RemoteScreenSession:
    """The run of one reply on another machine's screen: ``async with`` it for the whole reply,
    like ``screen.ScreenSession``. Entering starts the run over there (its bar appears, its
    keys answer and stop); leaving ends it, whatever happened here."""

    def __init__(self, reach: Reach, chat_id: str, machine_id: str, *, task: str, stop: Callable[[str], None],
                 max_actions: int, coords: str, mixed: bool = False) -> None:
        self.reach = reach
        self.chat_id = chat_id
        self.machine_id = machine_id
        self.task = task
        self._stop_cb = stop
        self.max_actions = max_actions
        self.coords = coords
        self.name = reach.machine_name(machine_id) or "the other machine"
        self.mixed = mixed
        self.actions = 0
        self.remote_id = ""
        self.ended = ""  # why the run over there is over ("" while it runs)
        self._watch: Optional[asyncio.Task] = None
        self.pictures = 0

    async def __aenter__(self) -> RemoteScreenSession:
        link = self.reach._link(self.machine_id)
        if link is None:
            raise UserError(NOTICE_REMOTE_SKIPPED.format(name=self.name, reason=ARM_GONE.rstrip(".")))
        if self.chat_id in self.reach._active:
            raise UserError(NOTICE_REMOTE_SKIPPED.format(name=self.name, reason="it is already being used by this chat"),
                            409)
        try:
            got = await self.reach._call(link, "POST", "/screen/open", {
                "chat": self.chat_id, "task": self.task[:2000], "maxActions": self.max_actions, "coords": self.coords,
                "mixed": self.mixed, "actions": self.actions})
        except ReachError as exc:
            raise UserError(NOTICE_REMOTE_SKIPPED.format(name=self.name, reason=exc.message.rstrip(".")),
                            exc.status or 502) from exc
        session = got.get("session")
        if not (isinstance(session, str) and _JOB_RE.match(session)):
            raise UserError(NOTICE_REMOTE_SKIPPED.format(name=self.name, reason="its answer couldn't be read"), 502)
        self.remote_id = session
        self.reach._active[self.chat_id] = self
        self._watch = asyncio.ensure_future(self._follow(link))
        self.reach._on_change()
        return self

    async def __aexit__(self, *exc: object) -> None:
        watch, self._watch = self._watch, None
        if watch is not None:
            watch.cancel()
            with contextlib.suppress(BaseException):
                await watch
        link = self.reach._link(self.machine_id)
        if link is not None and self.remote_id:
            with contextlib.suppress(BaseException):
                await asyncio.shield(asyncio.wait_for(
                    self.reach._call(link, "POST", "/screen/close", {"session": self.remote_id}), 8.0))
        if self.reach._active.get(self.chat_id) is self:
            del self.reach._active[self.chat_id]
        self.reach.touch(self.chat_id)
        self.reach._on_change()

    def request_stop(self, reason: str) -> None:
        if not self.ended:
            self.ended = reason
            with contextlib.suppress(Exception):
                self._stop_cb(NOTICE_REMOTE_ENDED.format(name=self.name, reason=reason))

    async def _follow(self, link: Any) -> None:
        """Keep asking the other machine whether it stopped the run (its Esc, its bar), which
        also tells it that this machine is still here. Three failures in a row: it is gone."""
        failures = 0
        while not self.ended:
            try:
                got = await self.reach._call(link, "GET", f"/screen/wait?session={self.remote_id}", timeout=WAIT + 15.0)
            except ReachError as exc:
                if exc.status == 404:
                    self.request_stop("it ended on that computer")
                    return
                failures += 1
                if failures >= 3:
                    self.request_stop(f"{self.name} stopped answering")
                    return
                await asyncio.sleep(2.0)
                continue
            failures = 0
            stopped = got.get("stopped")
            if isinstance(stopped, str) and stopped:
                # (the other machine's own notice names "the PC": say whose screen it was)
                self.request_stop("it was stopped on that computer")
                return

    def _asking(self, ctx: ToolContext) -> dict[str, Any]:
        """How the other machine asks: once for each program or before each action, and what is on the
        person's own list here (asked about every time)."""
        auto = self.reach.auto
        if not self.mixed or auto is None:
            return {}
        return {"askApps": screen_mod.asks_apps(auto, ctx.user_texts), "listed": list(auto.listed)}

    async def step(self, args: dict, ctx: ToolContext, *, image_role: str) -> ToolResult:
        link = self.reach._link(self.machine_id)
        if link is None or self.ended:
            reason = self.ended or "that machine is gone"
            return ToolResult(screen_mod.NOT_RUNNING, ok=False,
                              end_run=NOTICE_REMOTE_ENDED.format(name=self.name, reason=reason))
        try:
            started = await self.reach._call(link, "POST", "/screen/step", {
                "session": self.remote_id, "args": args, "step": ctx.step_id or "", "run": ctx.run_id,
                "budget": ctx.budget_chars, "imageRole": image_role, **self._asking(ctx)})
            job = started.get("job")
            if not (isinstance(job, str) and _JOB_RE.match(job)):
                raise ReachError(MSG_UNREACHABLE.format(name=self.name))
            result = await self.reach._follow(link, job, ctx, screen=True)
        except ReachError as exc:
            return ToolResult(exc.message, ok=False, error=STEP_UNREACHABLE.format(name=self.name),
                              end_run=NOTICE_REMOTE_ENDED.format(name=self.name, reason=f"{self.name} didn't answer"))
        if result.end_run:
            result.end_run = NOTICE_REMOTE_ENDED.format(name=self.name, reason="it ended on that computer")
        self.actions += result.acted
        result.step.pop("shot", None)
        if result.images:
            self.pictures += 1
            await asyncio.to_thread(self.reach.save_shot, self.chat_id, ctx.run_id, self.pictures, result.images[0])
            if self.reach.shots_dir is not None and _RUN_RE.match(ctx.run_id):
                result.step["shot"] = f"{ctx.run_id}/{self.pictures}"
        result.step["remote"] = self.name
        return result


class RemoteComputerTool:
    """The ``computer`` tool of a run on another machine's screen: the same tool the model
    knows, carried out over there by that machine's own screen control."""

    def __init__(self, reach: Reach, *, coords: str = "grid", image_role: str = screen_mod.IMAGE_ROLE) -> None:
        self.reach = reach
        self._local = screen_mod.ComputerTool(None, coords=coords, image_role=image_role)  # type: ignore[arg-type]
        self.spec = self._local.spec
        self.image_role = self._local.image_role

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        return self._local.describe(args, done)

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        session = self.reach._active.get(ctx.chat_id)
        if session is None:
            return ToolResult(screen_mod.NOT_RUNNING, ok=False,
                              end_run=screen_mod.NOTICE_ENDED.format(reason="it isn't available"))
        return await session.step(args if isinstance(args, dict) else {}, ctx, image_role=self.image_role)
