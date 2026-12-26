"""One set of chats on every machine (Oracle 3.0): this Oracle shows the chats of a "home" Oracle.

The user picks one of the machines this one paired with (Settings → Machines, setting ``chatsHome``;
the Machines page pairs them, oracle.cluster). From then on, while that machine can be reached:

* The chats, projects, artifacts, memory, lessons and reminders shown here are the home's.
  The gateway sends those requests to the home's Oracle through the sealed machine link
  (``HomeSync.link``; oracle.gateway.linked), so a change made on any device shows on every
  other one at once: nothing is copied, so nothing can conflict.
* This Oracle follows the home's live status (``/api/events``) and shows the parts of it that are
  about the chats (``merge_status``); what is about this machine itself (its llama.cpp, its
  downloads, its updates, its machines, its microphone) stays this machine's.
* The chats and projects this machine has itself (made before it showed the home's, or while
  the home couldn't be reached) are moved to the home (``Mover``): each chat and project under
  its own id (a new one if that is taken there), a project with its files, instructions and
  memory. A copy of each stays in ``<data>/sync/moved/`` on this machine. The home keeps a chat sent twice only once.

While the home can't be reached, this Oracle shows its own chats again (Status.sync says so) and
moves what was made meanwhile as soon as the home is back.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import aiohttp

from oracle.config import read_json, write_json_atomic
from oracle.memory import fact_key
from oracle.selfupdate import parse_version, version_text

log = logging.getLogger(__name__)

RETRY_SECONDS = (2.0, 4.0, 8.0, 15.0)  # waits between tries to follow the home's status
MOVE_SECONDS = 20.0  # how often the moving of this machine's own chats is tried while linked
IDLE_SECONDS = 2.0  # how often an Oracle that isn't linked looks whether it is now
MAX_MOVE_BYTES = 60 * 1024 * 1024  # a chat larger than this (pictures) stays here, and says so
EVENT_TIMEOUT = aiohttp.ClientTimeout(total=None, connect=10, sock_connect=10, sock_read=75)
CALL_TIMEOUT = aiohttp.ClientTimeout(total=300, connect=10, sock_connect=10)

# What of the home's status is about the chats (the rest is about this machine).
HOME_KEYS = ("model", "memory", "lessons", "reminders", "threads", "chats", "workFolders", "reach", "approvals")
# Status.features that are about this machine itself (its updates, voice typing, Oracle's voice,
# the live monitor): this machine's own, not the home's. The rest say what the chats can do there.
MACHINE_FEATURES = ("appUpdate", "voice", "talk", "monitor", "screen")
# ...and of those, what isn't offered while the home's chats are shown: screen control would act on
# the machine that writes the reply (the home), not on this one.
NOT_WHILE_LINKED = ("screen",)


@dataclass(frozen=True)
class HomeLink:
    """Where this Oracle reaches the home's: ``url`` (127.0.0.1, the relay of the machine link),
    the ``token`` of the paired device it is there, and the home's ``id`` and ``name``.
    ``me``: this machine's own id (its models are in the home's list under its key)."""

    id: str
    name: str
    url: str
    token: str
    me: str = ""

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


def _own_id(link: Any) -> str:
    """This machine's id, from its machine link ("" if it can't be told)."""
    store = getattr(getattr(link, "cluster", None), "store", None)
    value = getattr(store, "id", "")
    return value if isinstance(value, str) else ""


MAX_CHAIN = 8  # machines named in Status.sync.chain
SHARES_SINCE = (3, 0, 0)  # the first Oracle that can share its chats with another machine


def merge_status(local: dict[str, Any], home: Optional[dict[str, Any]], sync: dict[str, Any]) -> dict[str, Any]:
    """This machine's status, with the home's parts about the chats when there is one.

    ``sync.chain`` (while linked) names the machines whose chats this one shows, the home first
    and then the home's own home and so on: a machine that finds itself in its home's chain
    doesn't follow it (``_shows``), so machines set to show each other's chats in a circle of any
    size stop instead of passing their status round forever."""
    out = dict(local)
    out["sync"] = sync
    if home is None:
        return out
    theirs_sync = home.get("sync") if isinstance(home.get("sync"), dict) else {}
    chain = theirs_sync.get("chain") if isinstance(theirs_sync.get("chain"), list) else []
    hid = sync.get("home")
    out["sync"] = {**sync, "chain": ([hid] if isinstance(hid, str) and hid else [])
                   + [c for c in chain if isinstance(c, str)][:MAX_CHAIN - 1]}
    for key in HOME_KEYS:
        if key in home:
            out[key] = home[key]
    theirs = home.get("features") if isinstance(home.get("features"), list) else []
    mine = local.get("features") if isinstance(local.get("features"), list) else []
    out["features"] = ([f for f in theirs if f not in MACHINE_FEATURES]
                       + [f for f in mine if f in MACHINE_FEATURES and f not in NOT_WHILE_LINKED])
    out["firstRun"] = False  # (the home answers: this machine needs no model of its own)
    return out


class HomeSync:
    """Follows the home's Oracle while this one shows its chats, and moves this one's chats there.

    ``links()``: this machine's links to the machines it paired with (oracle.cluster, by id);
    ``settings()``: the settings; ``changed()``: the status changed; ``mover``: moves this
    machine's own chats (None: nothing is moved, e.g. in tests)."""

    def __init__(self, *, links: Callable[[], dict[str, Any]], settings: Callable[[], dict[str, Any]],
                 changed: Callable[[], None], machine_id: Callable[[], str] = lambda: "",
                 mover: Optional[Mover] = None) -> None:
        self._links = links
        self._machine_id = machine_id
        self.loop = False  # the home shows this machine's chats itself (Sync is on at both ends)
        self._settings = settings
        self._changed = changed
        self.mover = mover
        self._session: Optional[aiohttp.ClientSession] = None
        self._task: Optional[asyncio.Task] = None
        self._wake = asyncio.Event()
        self.home_status: Optional[dict[str, Any]] = None  # the home's newest status while followed
        self._following = ""  # id of the home whose status this is
        self.error = ""

    # -- what the rest of Oracle asks --------------------------------------------------------------

    def home_id(self) -> str:
        value = self._settings().get("chatsHome")
        return value if isinstance(value, str) else ""

    def _ready_link(self) -> Optional[HomeLink]:
        hid = self.home_id()
        if not hid:
            return None
        link = self._links().get(hid)
        if link is None or not link.shares_chats():
            return None
        return HomeLink(id=hid, name=link.helper.name, url=f"http://127.0.0.1:{link.home_port}", token=link.home_token,
                        me=_own_id(link))

    def link(self) -> Optional[HomeLink]:
        """The home, while its chats are shown here (its status is being followed), else None."""
        if self.home_status is None or self._following != self.home_id():
            return None
        return self._ready_link()

    def view(self) -> dict[str, Any]:
        """Status.sync."""
        hid = self.home_id()
        if not hid:
            return {"state": "off"}
        link = self._links().get(hid)
        name = link.helper.name if link is not None else "your other machine"
        out: dict[str, Any] = {"home": hid, "name": name}
        if link is None:
            out.update(state="missing", text=f"{name} isn't paired with this machine any more. Pair it again "
                                             "on the Machines page, or set “Show the chats of” to “This machine”.")
        elif self.link() is not None:
            out.update(state="linked", text=f"Your chats and projects live on {name}.")
        elif self.loop:
            out.update(state="loop", text=f"{name} shows this machine's chats itself (or those of a machine that "
                                          "does), so showing its chats here would go round in a circle. On the "
                                          "machine that should keep the chats, set “Show the chats of” to "
                                          "“This machine”.")
        elif link.online and link.info and not link.home_token:
            theirs = parse_version(link.info.get("version"))
            if theirs is not None and theirs < SHARES_SINCE:
                out.update(state="old", text=f"{name} has Oracle {version_text(theirs)}, which can't share its "
                                             f"chats yet. Update Oracle on {name} to show its chats here.")
            else:
                out.update(state="refused", text=f"{name} doesn't share its chats with this machine. On {name}, "
                                                 "switch on “Share this machine’s chats” in Settings → Machines (if "
                                                 "it is on, switch it off and on again).")
        else:
            out.update(state="offline", text=f"{name} can't be reached right now, so you see this machine's own "
                                             f"chats. New ones move to {name} when it's back.")
        if self.mover is not None:
            out["moving"] = self.mover.left
            if self.mover.problem:
                out["problem"] = self.mover.problem
        return out

    def poke(self) -> None:
        """Look again now (the setting changed)."""
        self._wake.set()

    # -- lifecycle -----------------------------------------------------------------------------------

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.ensure_future(self._run())

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            # trust_env=False: never through a system proxy (the relay is on 127.0.0.1).
            self._session = aiohttp.ClientSession(trust_env=False, auto_decompress=True)
        return self._session

    async def _run(self) -> None:
        tries = 0
        while True:
            link = self._ready_link()
            if link is None:
                self._forget()
                self._wake.clear()
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), IDLE_SECONDS)
                continue
            mover = asyncio.ensure_future(self._move_loop(link)) if self.mover is not None else None
            try:
                ok = await self._follow(link)
            finally:
                if mover is not None:
                    mover.cancel()
                    with contextlib.suppress(BaseException):
                        await mover
            self._forget()
            tries = 0 if ok else tries + 1
            for hl in (self._links().get(link.id),):
                if hl is not None:
                    hl.poke()
            self._wake.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), RETRY_SECONDS[min(tries, len(RETRY_SECONDS) - 1)])

    def _forget(self) -> None:
        if self.home_status is not None:
            self.home_status = None
            self._following = ""
            self._changed()

    async def _follow(self, link: HomeLink) -> bool:
        """Read the home's live status until it ends or the setting changes. True when it was
        followed for a while (then the next try comes soon)."""
        got = False
        try:
            async with self.session().get(f"{link.url}/api/events", headers=link.headers(),
                                          timeout=EVENT_TIMEOUT) as resp:
                if resp.status != 200:
                    self.error = f"{link.name} answered {resp.status}."
                    log.warning("following the chats on %s: HTTP %s", link.name, resp.status)
                    return False
                event = ""
                data: list[str] = []
                async for raw in resp.content:
                    if self.home_id() != link.id or self._ready_link() is None:
                        return True  # (the setting changed, or the home stopped sharing)
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        data.append(line[5:].lstrip(" "))
                    elif not line:
                        if event == "status" and data:
                            try:
                                status = json.loads("\n".join(data))
                            except ValueError:
                                status = None
                            if isinstance(status, dict) and _shows(status, self._machine_id()):
                                if not self.loop:
                                    self.loop = True
                                    log.warning("%s shows this machine's chats itself: not following it", link.name)
                                    self._changed()
                                return False
                            if isinstance(status, dict):
                                self.loop = False
                                first = self.home_status is None
                                same = status == self.home_status and self._following == link.id
                                self.home_status = status
                                self._following = link.id
                                self.error = ""
                                got = True
                                if first:
                                    log.info("showing the chats on %s", link.name)
                                if not same:  # (the same status again changes nothing here)
                                    self._changed()
                        event, data = "", []
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            self.error = f"{link.name} can't be reached."
            log.info("following the chats on %s ended: %s", link.name, exc)
        return got

    async def _move_loop(self, link: HomeLink) -> None:
        assert self.mover is not None
        await asyncio.sleep(1.0)  # (the home's status first: the page switches before anything moves)
        while True:
            if self.link() == link:
                try:
                    await self.mover.run(link, self.session())
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - tried again later
                    log.exception("moving chats to %s failed", link.name)
                self._changed()
            await asyncio.sleep(MOVE_SECONDS)


def _shows(status: dict[str, Any], machine_id: str) -> bool:
    """Whether a home's status says that it shows this machine's chats itself, or the chats of a
    machine that shows this one's (``sync.chain``, see merge_status)."""
    sync = status.get("sync") if isinstance(status.get("sync"), dict) else {}
    chain = sync.get("chain") if isinstance(sync.get("chain"), list) else []
    return bool(machine_id) and (sync.get("home") == machine_id or machine_id in chain)


class MoveError(Exception):
    """Something couldn't move; ``offline``: because the home can't be reached (stop for now);
    ``status``: the HTTP status the home answered with (0: none)."""

    def __init__(self, message: str, *, offline: bool = False, status: int = 0) -> None:
        super().__init__(message)
        self.offline = offline
        self.status = status


MAX_MOVED_REMINDERS = 50  # waiting reminders moved with one chat


def merge_lines(there: str, here: str) -> str:
    """A memory note's text with the lines of ``here`` that ``there`` lacks added at its end
    (the model keeps one fact per line, so nothing is said twice and nothing is lost)."""
    have = {fact_key(line) for line in there.split("\n") if line.strip()}
    extra = []
    for line in here.split("\n"):
        key = fact_key(line) if line.strip() else ""
        if key and key not in have:
            have.add(key)
            extra.append(line.rstrip())
    if not extra:
        return there
    return "\n".join([there.rstrip("\n"), *extra]) if there.strip() else "\n".join(extra)


class Mover:
    """Moves this machine's own chats and projects to the home, and adds its memory there.

    ``chats`` and ``projects``: this machine's stores; ``memory``: its MemoryStore;
    ``reminders``: its ReminderStore (the waiting reminders of a chat move with it);
    ``busy(chat_id)``: a reply is being written there or a thread is at work (it waits);
    ``machine_id``: this machine's id (the home keeps a chat sent twice once);
    ``folder``: where copies of what moved are kept, and what moved where (state.json).

    Chats and projects leave this machine once they are on the home (a copy is kept). Memory
    notes stay (this machine still knows them while the home can't be reached): what is new or
    changed in them is added to the home's note of the same name, line by line."""

    def __init__(self, *, chats: Any, projects: Any, memory: Any, busy: Callable[[str], bool],
                 machine_id: Callable[[], str], folder: Path,
                 machine_name: Callable[[], str] = lambda: "another machine", reminders: Any = None) -> None:
        self.chats = chats
        self.projects = projects
        self.memory = memory
        self.reminders = reminders
        self.busy = busy
        self.machine_id = machine_id
        self.machine_name = machine_name
        self.folder = Path(folder)
        self.left = 0  # chats and projects still to move
        self.problem = ""  # why something stays here ("" when nothing does)
        self._lock = asyncio.Lock()
        self._state_path = self.folder / "state.json"

    async def _call(self, session: aiohttp.ClientSession, link: HomeLink, method: str, path: str,
                    body: Any = None) -> Any:
        try:
            async with session.request(method, f"{link.url}{path}", headers=link.headers(),
                                       json=body, timeout=CALL_TIMEOUT) as resp:
                text = await resp.text()
                try:
                    data = json.loads(text) if text else None
                except ValueError:
                    data = None
                if resp.status >= 400:
                    msg = data.get("error") if isinstance(data, dict) and isinstance(data.get("error"), str) else ""
                    raise MoveError(msg or f"{link.name} answered {resp.status}.", status=resp.status)
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise MoveError(f"{link.name} can't be reached.", offline=True) from exc

    # -- what moved where (state.json, per home) ---------------------------------------------------

    def _state(self, home: str) -> dict[str, Any]:
        """What moved to this home: {"projects": {here: there}, "pending": {here: there},
        "notes": {scope: {note id: updatedAt}}}."""
        raw = read_json(self._state_path)
        homes = raw.get("homes") if isinstance(raw, dict) and isinstance(raw.get("homes"), dict) else {}
        state = homes.get(home) if isinstance(homes.get(home), dict) else {}
        for key in ("projects", "pending", "notes"):
            if not isinstance(state.get(key), dict):
                state[key] = {}
        return state

    def _save_state(self, home: str, state: dict[str, Any]) -> None:
        raw = read_json(self._state_path)
        homes = raw.get("homes") if isinstance(raw, dict) and isinstance(raw.get("homes"), dict) else {}
        homes[home] = state
        self.folder.mkdir(parents=True, exist_ok=True)
        write_json_atomic(self._state_path, {"homes": homes})

    # -- one round ---------------------------------------------------------------------------------

    async def run(self, link: HomeLink, session: aiohttp.ClientSession) -> None:
        if not self.machine_id():
            return  # (machines.json wasn't read: the home couldn't keep what moved once)
        async with self._lock:
            problems: list[str] = []
            state = await asyncio.to_thread(self._state, link.id)
            # Projects first (a chat of a project goes into the project's copy there).
            projects = await asyncio.to_thread(self.projects.list) if self.projects is not None else []
            chats = [c for c in self.chats.list() if not c.get("generating")]
            self.left = len(projects) + len(chats)
            mapped: dict[str, str] = state["projects"]
            offline = False
            for summary in projects:
                pid = summary["id"]
                if pid in mapped:
                    continue
                try:
                    mapped[pid] = await self._move_project(session, link, pid, state)
                    state["pending"].pop(pid, None)
                    await asyncio.to_thread(self._save_state, link.id, state)
                except MoveError as exc:
                    problems.append(str(exc))
                    offline = exc.offline
                    break
            for summary in [] if offline else chats:
                cid = summary["id"]
                own_project = summary.get("projectId") or ""
                if own_project and own_project not in mapped:
                    continue  # (its project didn't move yet)
                if self.busy(cid):
                    continue
                try:
                    await self._move_chat(session, link, cid, mapped.get(own_project, ""))
                    self.left = max(0, self.left - 1)
                except MoveError as exc:
                    problems.append(str(exc))
                    if exc.offline:
                        offline = True
                        break
            # A project whose chats have all moved goes too (its copy is kept).
            for pid in list(mapped):
                if self.projects is None or not self.projects.exists(pid):
                    continue
                if any(c.get("projectId") == pid for c in self.chats.list()):
                    continue
                try:
                    await asyncio.to_thread(self._keep_copy_of_project, pid)
                    await asyncio.to_thread(self.projects.delete, pid)
                except Exception as exc:  # noqa: BLE001 - it stays here; tried again later
                    log.warning("removing a moved project here failed: %s", exc)
            if not offline and self.memory is not None:
                try:
                    await self._move_memory(session, link, "app", "/api/memory", state)
                except MoveError as exc:
                    problems.append(str(exc))
                await asyncio.to_thread(self._save_state, link.id, state)
            projects_left = len(self.projects.list()) if self.projects is not None else 0
            self.left = len(self.chats.list()) + projects_left
            self.problem = problems[0] if problems else ""

    async def _move_project(self, session: aiohttp.ClientSession, link: HomeLink, pid: str,
                            state: dict[str, Any]) -> str:
        """Make the project on the home (or finish one begun there before: what it has already
        isn't sent again) with its files and memory. Returns its id there."""
        project = await asyncio.to_thread(self.projects.get, pid)
        home_pid = state["pending"].get(pid) or ""
        there_files: set[str] = set()
        if home_pid:
            try:
                there = await self._call(session, link, "GET", f"/api/projects/{home_pid}")
                there_files = {f.get("name") for f in (there or {}).get("files") or () if isinstance(f, dict)}
            except MoveError as exc:
                if exc.status != 404:
                    raise
                home_pid = ""  # (deleted there meanwhile: made again)
        if not home_pid:
            made = await self._call(session, link, "POST", "/api/projects", {
                "id": pid, "name": project.get("name") or "Project",
                "description": project.get("description") or "",
                "instructions": project.get("instructions") or ""})
            if not isinstance(made, dict) or not isinstance(made.get("id"), str):
                raise MoveError(f"{link.name} didn't make the project.")
            home_pid = made["id"]
            state["pending"][pid] = home_pid
            await asyncio.to_thread(self._save_state, link.id, state)
        for entry in project.get("files") or ():
            if entry.get("name") in there_files:
                continue
            try:
                path, name = self.projects.file_path(pid, entry["id"])
                data = await asyncio.to_thread(path.read_bytes)
            except Exception:  # noqa: BLE001 - a file that can't be read stays here
                log.warning("a project file couldn't be read for moving")
                continue
            await self._call(session, link, "POST", f"/api/projects/{home_pid}/files",
                             {"name": name, "data": base64.b64encode(data).decode("ascii")})
        if self.memory is not None:
            await self._move_memory(session, link, pid, f"/api/projects/{home_pid}/memory", state)
        return home_pid

    async def _move_memory(self, session: aiohttp.ClientSession, link: HomeLink, scope: str, path: str,
                           state: dict[str, Any]) -> None:
        """Add the notes of one memory here that are new or changed since they last went there."""
        try:
            notes = await asyncio.to_thread(self.memory.notes, scope)
        except Exception:  # noqa: BLE001 - no memory here
            return
        done: dict[str, str] = state["notes"].setdefault(scope, {})
        todo = [n for n in notes if done.get(n["id"]) != n.get("updatedAt", "")]
        if not todo:
            return
        listing = await self._call(session, link, "GET", path)
        there = {str(n.get("name", "")).casefold(): n for n in (listing or {}).get("notes") or () if isinstance(n, dict)}
        for note in todo:
            full = await asyncio.to_thread(self.memory.read, scope, note["id"])
            await self._put_note(session, link, path, there, full["name"], full.get("text", ""))
            done[note["id"]] = note.get("updatedAt", "")

    async def _put_note(self, session: aiohttp.ClientSession, link: HomeLink, path: str, there: dict[str, Any],
                        name: str, text: str) -> None:
        """Add a note there, or the lines its note of the same name lacks (when that would make
        it too long: a note "<name> (from <this machine>)")."""
        for candidate in (name, f"{name} (from {self.machine_name()})"):
            have = there.get(candidate.casefold())
            if have is None or not isinstance(have.get("id"), str):
                made = await self._call(session, link, "POST", f"{path}/notes", {"name": candidate, "text": text})
                if isinstance(made, dict):
                    there[str(made.get("name", candidate)).casefold()] = made
                return
            full = await self._call(session, link, "GET", f"{path}/notes/{have['id']}")
            current = full.get("text", "") if isinstance(full, dict) and isinstance(full.get("text"), str) else ""
            merged = merge_lines(current, text)
            if merged == current:
                return
            try:
                await self._call(session, link, "PATCH", f"{path}/notes/{have['id']}", {"text": merged})
                return
            except MoveError as exc:
                if exc.status != 413:
                    raise
        raise MoveError(f"The memory note “{name}” is too long to add on {link.name}; it stays on this machine.")

    async def _move_chat(self, session: aiohttp.ClientSession, link: HomeLink, cid: str, home_pid: str) -> None:
        chat = await asyncio.to_thread(self.chats.load_file, cid)
        body: dict[str, Any] = {"chat": chat, "origin": f"{self.machine_id()}:{cid}"}
        if home_pid:
            body["projectId"] = home_pid
        waiting = self._waiting_reminders(cid)
        if waiting:
            body["reminders"] = [{"message": r["message"], "at": r["at"]} for r in waiting]
        size = len(json.dumps(body, ensure_ascii=False).encode("utf-8"))
        if size > MAX_MOVE_BYTES:
            raise MoveError(f"A chat is too large to move ({size // (1024 * 1024)} MB); it stays on this machine.")
        await self._call(session, link, "POST", "/api/chats/import", body)
        await asyncio.to_thread(self._keep_copy_of_chat, cid, chat)
        for reminder in waiting:  # (they come due on the home now)
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self.reminders.cancel, reminder["id"])
        if self.busy(cid):
            return  # (it started working meanwhile: it moves again later, and the home keeps it once)
        with contextlib.suppress(Exception):
            self.chats.delete(cid)

    def _waiting_reminders(self, cid: str) -> list[dict]:
        if self.reminders is None:
            return []
        try:
            waiting = self.reminders.waiting()
        except Exception:  # noqa: BLE001
            return []
        return [r for r in waiting if r.get("chatId") == cid][:MAX_MOVED_REMINDERS]

    def _keep_copy_of_chat(self, cid: str, chat: Any) -> None:
        folder = self.folder / "moved" / "chats"
        folder.mkdir(parents=True, exist_ok=True)
        write_json_atomic(folder / f"{cid}.json", chat)

    def _keep_copy_of_project(self, pid: str) -> None:
        src = self.projects.root / pid
        dst = self.folder / "moved" / "projects" / pid
        if src.is_dir() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dst)
