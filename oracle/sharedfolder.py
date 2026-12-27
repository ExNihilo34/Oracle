"""One shared folder on every machine (Oracle 3.5, docs/dev/CLUSTER.md).

Every Oracle can keep a folder called "Oracle Shared" (Settings → Machines → "Shared folder"). The
machine whose chats the others show (the *home*, Oracle 3.0, oracle.sync) holds the main copy; each
machine that shows the home's chats keeps its own copy of the same files in step with it, both
ways, every few seconds (``Mirror``). Replies are written on the home, so the model works in the
home's copy (it is one of the home's work folders, "Shared"), and what it writes shows up on the
other machines a moment later; a file put into the folder on the PC is there for the next reply.

How the copies are kept in step (a "three-way" comparison, as Dropbox-like programs do it): for each
file the mirror remembers the content (its SHA-256) both sides had when they last agreed (``base``).

* Only this side changed it (or added it, or deleted it): the change goes to the home.
* Only the home changed it: the change comes here.
* Both changed it differently: the home's version keeps the name, and this side's is kept next to
  it as "name (conflict, <machine> <date>).ext", which then goes to the home like any new file.
  Nothing is ever lost: a file a sync deletes or replaces here is moved to Oracle's own
  ``shared/trash`` folder first (kept 30 days).
* Only a file that is known to be gone counts as deleted. One that can't be read right now (open in
  another program), in a folder that can't be listed, beyond the limits below, or that became a link is left
  alone on both sides (``Listing.unsure``). When the whole folder goes while it is read, nothing counts.
* What was agreed holds for one folder on each side. When either is another one (its place was
  changed, or it was gone and made again: ``Folder.identify``), the two are compared afresh, so an
  empty new folder is filled and never empties the other side.

Every upload says which version it replaces (``base``): the home refuses it (409) when its file has
changed since, so two machines can't overwrite each other unseen; the next round sorts it out.

What is left out: hidden and temporary files (``.``, ``~$``, ``.tmp``, ``.part``...), links, files
over ``MAX_FILE_BYTES``, and more than ``MAX_FILES`` files. Uploads go in pieces of ``CHUNK``
bytes (the gateway takes JSON only, so each piece is base64).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple, Optional

import aiohttp

from oracle.config import write_json_atomic

log = logging.getLogger(__name__)

FOLDER_NAME = "Oracle Shared"
WORK_FOLDER_NAME = "Shared"
MAX_FILES = 10_000
MAX_FILE_BYTES = 4 * 1024 ** 3  # 4 GiB
CHUNK = 8 * 1024 * 1024  # bytes of a file per upload request (base64: about 11 MB of JSON)
MAX_PATH_CHARS = 400
SYNC_SECONDS = 10.0  # between two rounds of a mirror
ROUND_BYTES = 2 * 1024 ** 3  # at most this much is copied in one round (the rest in the next)
UPLOAD_IDLE_SECONDS = 3600  # an upload nobody finished is thrown away after this long
TRASH_DAYS = 30
HELD_SECONDS = 60.0  # a file that couldn't be replaced here (it is open) isn't tried again before this
CALL_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=120)
_ID_FILE = ".oracle-folder.json"  # inside the folder: which folder this is (Folder.identify)
_UPLOAD_DIR = ".oracle-uploads"  # inside the folder (same disk: the finished file is moved, not copied)

# Names never copied: hidden files, Office's lock files, downloads and saves in progress.
_SKIPPED_NAMES = re.compile(r"^(\.|~\$|\.~lock\.)|(\.tmp|\.temp|\.part|\.crdownload|\.download|\.swp|~)$",
                            re.IGNORECASE)
_SKIPPED_EXACT = frozenset({"thumbs.db", "desktop.ini", "icon\r"})
_BAD_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"|?*\\]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.IGNORECASE)
_SHA = re.compile(r"^[0-9a-f]{64}$")

MSG_BAD_PATH = "That isn't a file name inside the shared folder."
MSG_CHANGED = "The file changed on the other machine meanwhile; it will be compared again in a moment."
MSG_TOO_BIG = f"Files over {MAX_FILE_BYTES // 1024 ** 3} GB aren't shared."
MSG_UPLOAD_GONE = "That upload isn't going on any more. Start it again."
MSG_UPLOAD_BROKEN = "The file arrived damaged. It will be sent again."
MSG_OFF = "The shared folder is switched off on this machine."
MSG_MISSING = "The shared folder isn't there any more."


class SharedError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def default_path() -> Path:
    return Path.home() / FOLDER_NAME


def skipped(name: str) -> bool:
    """A file or folder name that is never shared (hidden, temporary, the system's own)."""
    return bool(_SKIPPED_NAMES.search(name)) or name.lower() in _SKIPPED_EXACT or name == _UPLOAD_DIR


def clean_rel(rel: Any) -> str:
    """A path inside the folder as the machines send it ("Notes/plan.md": "/" between the parts),
    or raise SharedError. Every part must be a name that works on Windows and macOS alike."""
    if not isinstance(rel, str) or not rel or len(rel) > MAX_PATH_CHARS or rel.startswith("/"):
        raise SharedError(MSG_BAD_PATH)
    parts = rel.split("/")
    for part in parts:
        if (not part or part in (".", "..") or part != part.strip() or part.endswith(".")
                or _BAD_CHARS.search(part) or _RESERVED.match(part) or skipped(part)):
            raise SharedError(MSG_BAD_PATH)
    return "/".join(parts)


def sha_ok(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA.match(value))


def conflict_name(rel: str, machine: str, when: Optional[datetime] = None) -> str:
    """'Notes/plan (conflict, PC 2026-12-21 10.15).md': where this side's version of a file both
    sides changed is kept."""
    when = when or datetime.now()
    folder, _, name = rel.rpartition("/")
    stem, dot, ext = name.rpartition(".")
    if not stem:  # (no extension, or a name like ".x", which is never shared anyway)
        stem, dot, ext = name, "", ""
    who = _BAD_CHARS.sub("", machine).strip().rstrip(".")[:40] or "another machine"
    new = f"{stem} (conflict, {who} {when.strftime('%Y-%m-%d %H.%M')}){dot}{ext}"
    return f"{folder}/{new}" if folder else new


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class Listing(NamedTuple):
    """What one side of the shared folder holds, and what it can't say."""

    files: dict[str, dict[str, Any]]  # rel -> {"size", "mtime" (seconds), "sha"}
    unread: frozenset[str]  # there, but unreadable right now; a folder ends in "/" ("" is the whole folder)
    too_big: frozenset[str]  # files over MAX_FILE_BYTES
    too_many: bool  # there are more than MAX_FILES files: the rest isn't in ``files``
    folder: str  # which folder this is (Folder.identify; "" from a home before Oracle 3.12)

    @classmethod
    def from_home(cls, data: dict[str, Any]) -> Listing:
        """The home's answer to /api/shared/index (``files`` is already known to be a dict)."""
        def names(key: str) -> frozenset[str]:
            value = data.get(key)
            return frozenset(n for n in value if isinstance(n, str)) if isinstance(value, list) else frozenset()

        files = {k: v for k, v in data["files"].items() if isinstance(v, dict) and sha_ok(v.get("sha"))}
        folder = data.get("folder")
        return cls(files, names("unread"), names("tooBig"), data.get("tooMany") is True,
                   folder if isinstance(folder, str) else "")

    def blocked(self) -> int:
        """How many files and folders can't be read right now. (A link is in ``unread`` as a file and as a folder: it
        is never shared, so it is no news.)"""
        return sum(1 for n in self.unread if f"{n}/" not in self.unread and not (n.endswith("/") and n[:-1] in self.unread))

    def unsure(self, rel: str, known: bool) -> bool:
        """True when ``rel`` isn't listed but may well be there, so it must not count as deleted.
        ``known``: both sides had it before."""
        if rel in self.files:
            return False
        if rel in self.unread or rel in self.too_big or (known and self.too_many):
            return True
        parts = rel.split("/")
        return any("".join(f"{part}/" for part in parts[:n]) in self.unread for n in range(len(parts)))


class Folder:
    """The shared folder on this machine (``root``) and Oracle's own files about it (``data``:
    unfinished uploads' notes, the trash). Thread-safe; the file work runs in worker threads."""

    def __init__(self, root: Path, data: Path) -> None:
        self.root = Path(root)
        self.data = Path(data)
        self._lock = threading.RLock()
        self._hashes: dict[str, tuple[int, int, str]] = {}  # rel -> (size, mtime_ns, sha)
        self._uploads: dict[str, dict[str, Any]] = {}
        self.too_many = False  # the last index stopped at MAX_FILES
        self.too_big: list[str] = []  # files the last index left out for their size

    # -- reading ---------------------------------------------------------------------------------

    def ensure(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.identify()

    def identify(self) -> str:
        """An id for this very folder in this very place. It is kept in a file inside the folder, so it goes with
        it: a folder that was made again, whoever made it, or an empty mount point has none and gets a new one.
        So does a copy in another place, which may not hold everything yet."""
        with self._lock:
            found = self._id()
            if found:
                return found
            new = uuid.uuid4().hex
            write_json_atomic(self.root / _ID_FILE, {"id": new, "root": str(self.root)})
            return new

    def _id(self) -> str:
        try:
            raw = json.loads((self.root / _ID_FILE).read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return ""
        if not isinstance(raw, dict) or raw.get("root") != str(self.root) or not isinstance(raw.get("id"), str):
            return ""
        return str(raw["id"])

    def path_of(self, rel: str) -> Path:
        """The file's place on disk, checked to be inside the folder (also through links)."""
        rel = clean_rel(rel)
        path = self.root.joinpath(*rel.split("/"))
        root = os.path.realpath(self.root)
        real = os.path.realpath(path)
        try:
            inside = os.path.normcase(os.path.commonpath([root, real])) == os.path.normcase(root)
        except ValueError:  # (Windows: another drive)
            inside = False
        if not inside:
            raise SharedError(MSG_BAD_PATH)
        return path

    def index(self) -> dict[str, dict[str, Any]]:
        """Every shared file: {rel: {"size", "mtime" (seconds), "sha"}}."""
        return self.scan().files

    def scan(self) -> Listing:
        """Every shared file, and what couldn't be looked at. Hashes are worked out only for files
        whose size or time changed since the last time."""
        out: dict[str, dict[str, Any]] = {}
        too_big: list[str] = []
        unread: set[str] = set()
        too_many = False
        if not self.root.is_dir():
            raise SharedError(MSG_MISSING, 404, "missing")
        folder_id = self.identify()
        stack = [(self.root, "")]
        while stack:
            folder, prefix = stack.pop()
            try:
                entries = sorted(os.scandir(folder), key=lambda e: e.name)
            except FileNotFoundError:  # (deleted this moment)
                continue
            except OSError:
                unread.add(prefix)
                continue
            for e in entries:
                if skipped(e.name):
                    continue
                rel = f"{prefix}{e.name}"
                try:
                    clean_rel(rel)
                except SharedError:
                    continue
                try:
                    if e.is_symlink():  # (not shared, but a file or folder that became a link isn't deleted)
                        unread.update((rel, rel + "/"))
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append((Path(e.path), rel + "/"))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    st = e.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                except OSError:
                    unread.add(rel)
                    continue
                if st.st_size > MAX_FILE_BYTES:
                    too_big.append(rel)
                    continue
                if len(out) >= MAX_FILES:
                    too_many = True
                    break
                with self._lock:
                    known = self._hashes.get(rel)
                if known and known[0] == st.st_size and known[1] == st.st_mtime_ns:
                    sha = known[2]
                else:
                    try:
                        sha = _file_sha(Path(e.path))
                    except FileNotFoundError:
                        continue
                    except OSError:  # (Windows: open in a program that lets nobody else read it)
                        unread.add(rel)
                        continue
                    with self._lock:
                        self._hashes[rel] = (st.st_size, st.st_mtime_ns, sha)
                out[rel] = {"size": st.st_size, "mtime": int(st.st_mtime), "sha": sha}
        if self._id() != folder_id:  # (it went, or became another one, while it was read: nothing here counts)
            raise SharedError(MSG_MISSING, 404, "missing")
        self.too_big, self.too_many = too_big[:20], too_many
        return Listing(out, frozenset(unread), frozenset(too_big), too_many, folder_id)

    def sha(self, rel: str) -> Optional[str]:
        path = self.path_of(rel)
        if not path.is_file() or path.is_symlink():
            return None
        st = path.stat()
        with self._lock:
            known = self._hashes.get(rel)
        if known and known[0] == st.st_size and known[1] == st.st_mtime_ns:
            return known[2]
        sha = _file_sha(path)
        with self._lock:
            self._hashes[rel] = (st.st_size, st.st_mtime_ns, sha)
        return sha

    def _check_base(self, rel: str, base: Any) -> None:
        """Refuse a change made against a version that isn't the current one any more."""
        if base not in ("", None) and not sha_ok(base):
            raise SharedError("“base” must be the SHA-256 of the file it replaces, or empty.")
        now = self.sha(rel)
        if (now or "") != (base or ""):
            raise SharedError(MSG_CHANGED, 409, "changed")

    # -- the trash ---------------------------------------------------------------------------------

    def to_trash(self, rel: str) -> None:
        """Move a file out of the folder into Oracle's trash (kept TRASH_DAYS days)."""
        path = self.path_of(rel)
        if not path.exists():
            return
        dest = self.data / "trash" / time.strftime("%Y%m%d-%H%M%S") / Path(*rel.split("/"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest = dest.with_name(f"{dest.name}.{uuid.uuid4().hex[:6]}")
        try:
            shutil.move(str(path), str(dest))
        except OSError:  # (it is open: moving may have copied it already, and it is tried again)
            if path.exists():
                self._drop_from_trash(dest)
            raise
        with self._lock:
            self._hashes.pop(rel, None)
        self._prune_empty(path.parent)

    def _drop_from_trash(self, kept: Path) -> None:
        """A file that stays in the folder after all needs no copy in the trash."""
        with contextlib.suppress(OSError):
            kept.unlink(missing_ok=True)
            for folder in kept.parents:
                if folder == self.data / "trash":
                    break
                folder.rmdir()  # (only an empty folder goes)

    def _prune_empty(self, folder: Path) -> None:
        root = Path(os.path.realpath(self.root))
        folder = Path(os.path.realpath(folder))
        while folder != root and root in folder.parents:
            try:
                folder.rmdir()  # (only an empty folder goes)
            except OSError:
                return
            folder = folder.parent

    def clean_trash(self, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        trash = self.data / "trash"
        if not trash.is_dir():
            return
        for day in trash.iterdir():
            try:
                if now - day.stat().st_mtime > TRASH_DAYS * 86400:
                    shutil.rmtree(day, ignore_errors=True)
            except OSError:
                continue

    # -- writing (both ends) -------------------------------------------------------------------

    def place(self, rel: str, temp: Path, sha: str, *, base: Any) -> None:
        """Put a finished file (``temp``, already checked to have ``sha``) at ``rel``, if the file
        there is still ``base`` ("" or None: there is none). The old one goes to the trash."""
        with self._lock:
            path = self.path_of(rel)
            self._check_base(rel, base)
            old: Optional[Path] = None
            if path.exists():
                old = self.data / "trash" / time.strftime("%Y%m%d-%H%M%S") / Path(*rel.split("/"))
                old.parent.mkdir(parents=True, exist_ok=True)
                if old.exists():
                    old = old.with_name(f"{old.name}.{uuid.uuid4().hex[:6]}")
                try:
                    shutil.copy2(path, old)
                except OSError:  # (half a copy helps nobody; the file itself is untouched)
                    self._drop_from_trash(old)
                    raise
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.replace(temp, path)
            except OSError:  # (Windows: the file is open in a program)
                if old is not None:
                    self._drop_from_trash(old)
                raise
            st = path.stat()
            self._hashes[rel] = (st.st_size, st.st_mtime_ns, sha)

    def delete(self, rel: str, base: Any) -> None:
        with self._lock:
            if not sha_ok(base):
                raise SharedError("Say which version of the file is deleted (“base”).")
            self._check_base(rel, base)
            self.to_trash(rel)

    def _temp(self) -> Path:
        folder = self.root / _UPLOAD_DIR
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{uuid.uuid4().hex}.part"

    # -- uploads (the home's end) ----------------------------------------------------------------

    def begin_upload(self, rel: Any, base: Any, size: Any, sha: Any) -> str:
        rel = clean_rel(rel)
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise SharedError("“size” must be the file's size in bytes.")
        if size > MAX_FILE_BYTES:
            raise SharedError(MSG_TOO_BIG, 413)
        if not sha_ok(sha):
            raise SharedError("“sha” must be the file's SHA-256.")
        self._drop_stale_uploads()
        self._check_base(rel, base)
        upload = uuid.uuid4().hex
        temp = self._temp()
        temp.write_bytes(b"")
        with self._lock:
            self._uploads[upload] = {"rel": rel, "base": base or "", "size": size, "sha": sha, "temp": temp,
                                     "got": 0, "at": time.monotonic()}
        return upload

    def add_chunk(self, upload: str, offset: Any, data: bytes) -> int:
        with self._lock:
            up = self._uploads.get(upload)
            if up is None:
                raise SharedError(MSG_UPLOAD_GONE, 404, "gone")
            if offset != up["got"]:
                raise SharedError(f"The next piece starts at byte {up['got']}.", 409, "offset")
            if up["got"] + len(data) > up["size"]:
                raise SharedError("That is more than the file's size.", 400)
            with open(up["temp"], "ab") as f:
                f.write(data)
            up["got"] += len(data)
            up["at"] = time.monotonic()
            return int(up["got"])

    def finish_upload(self, upload: str) -> str:
        with self._lock:
            up = self._uploads.pop(upload, None)
        if up is None:
            raise SharedError(MSG_UPLOAD_GONE, 404, "gone")
        temp: Path = up["temp"]
        try:
            if up["got"] != up["size"] or _file_sha(temp) != up["sha"]:
                raise SharedError(MSG_UPLOAD_BROKEN, 422, "broken")
            self.place(up["rel"], temp, up["sha"], base=up["base"])
        finally:
            with contextlib.suppress(OSError):
                temp.unlink()
        return str(up["sha"])

    def _drop_stale_uploads(self) -> None:
        now = time.monotonic()
        with self._lock:
            stale = [k for k, u in self._uploads.items() if now - u["at"] > UPLOAD_IDLE_SECONDS]
            for k in stale:
                with contextlib.suppress(OSError):
                    self._uploads[k]["temp"].unlink()
                del self._uploads[k]

    def clean_uploads_folder(self) -> None:
        """At start: pieces of uploads that were going on when Oracle stopped."""
        folder = self.root / _UPLOAD_DIR
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------------------
# The mirror: a machine that shows the home's chats keeps its copy in step
# ---------------------------------------------------------------------------


class HomeCallError(Exception):
    def __init__(self, message: str, status: int = 0, code: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


class Mirror:
    """Keeps this machine's shared folder in step with the home's.

    ``folder()``: this machine's Folder, None while the setting is off. ``link()``: the home
    (oracle.sync.HomeLink) while its chats are shown here, else None. ``session()``: an HTTP
    session for 127.0.0.1. ``machine()``: this machine's name (for conflict copies).
    ``changed()``: the state shown on the Machines page and the Monitor changed."""

    def __init__(self, *, folder: Callable[[], Optional[Folder]], link: Callable[[], Any],
                 session: Callable[[], aiohttp.ClientSession], state_path: Path,
                 machine: Callable[[], str], changed: Callable[[], None] = lambda: None) -> None:
        self._folder = folder
        self._link = link
        self._session = session
        self._state_path = Path(state_path)
        self._machine = machine
        self._changed = changed
        self._task: Optional[asyncio.Task] = None
        self._wake = asyncio.Event()
        self._lock = asyncio.Lock()
        self._held: dict[str, float] = {}  # rel -> when a file that is open here is tried again
        self.state = "off"
        self.text = ""
        self.last_sync = ""  # ISO time of the last round that finished without a problem
        self.files = 0
        self.bytes = 0
        self.conflicts = 0  # conflict copies made since Oracle started
        self.moved = 0  # files copied either way since Oracle started
        self.waiting = 0  # changes left for the next round
        self.home = ""

    # -- lifecycle -------------------------------------------------------------------------------

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.ensure_future(self._run())

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(BaseException):
                await task

    def poke(self) -> None:
        self._wake.set()

    async def _run(self) -> None:
        while True:
            self._wake.clear()  # (before the round: a poke during it starts the next one at once)
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - tried again in the next round
                log.exception("keeping the shared folder in step failed")
                self._set("problem", "Something went wrong copying the shared folder. Oracle tries again.")
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), SYNC_SECONDS)

    def _set(self, state: str, text: str) -> None:
        if (state, text) != (self.state, self.text):
            self.state, self.text = state, text
            self._changed()

    def view(self) -> dict[str, Any]:
        return {"state": self.state, "text": self.text, "lastSync": self.last_sync, "files": self.files,
                "bytes": self.bytes, "conflicts": self.conflicts, "moved": self.moved, "waiting": self.waiting,
                "home": self.home}

    # -- the state file: what both sides last agreed on ------------------------------------------

    def _load_base(self, home: str, here: str, there: str) -> dict[str, str]:
        """What was agreed with this ``home`` for these two folders (Folder.identify); nothing when
        either is another folder now, or when that isn't known (a state file from before Oracle 3.12): files
        are then compared afresh once, and nothing is taken for deleted."""
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict) or raw.get("home") != home or not isinstance(raw.get("base"), dict):
            return {}
        if raw.get("here", "") != here or raw.get("there", "") != there:
            return {}
        return {k: v for k, v in raw["base"].items() if isinstance(k, str) and sha_ok(v)}

    def _save_base(self, home: str, here: str, there: str, base: dict[str, str]) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "home": home, "here": here, "there": there,
                                   "base": base}), encoding="utf-8")
        os.replace(tmp, self._state_path)

    # -- talking to the home ---------------------------------------------------------------------

    async def _call(self, link: Any, method: str, path: str, body: Any = None) -> Any:
        try:
            async with self._session().request(method, f"{link.url}{path}", headers=link.headers(), json=body,
                                               timeout=CALL_TIMEOUT) as resp:
                text = await resp.text()
                try:
                    data = json.loads(text) if text else None
                except ValueError:
                    data = None
                if resp.status >= 400:
                    msg = data.get("error") if isinstance(data, dict) and isinstance(data.get("error"), str) else ""
                    code = data.get("code") if isinstance(data, dict) and isinstance(data.get("code"), str) else ""
                    raise HomeCallError(msg or f"{link.name} answered {resp.status}.", resp.status, code)
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise HomeCallError(f"{link.name} can't be reached right now.") from exc

    async def _download(self, link: Any, folder: Folder, rel: str, sha: str) -> Path:
        temp = await asyncio.to_thread(folder._temp)
        h = hashlib.sha256()
        try:
            async with self._session().get(f"{link.url}/api/shared/file", params={"path": rel},
                                           headers=link.headers(), timeout=CALL_TIMEOUT) as resp:
                if resp.status >= 400:
                    raise HomeCallError(f"{link.name} answered {resp.status}.", resp.status)
                f = await asyncio.to_thread(open, temp, "wb")
                try:
                    async for block in resp.content.iter_chunked(1024 * 1024):
                        h.update(block)
                        await asyncio.to_thread(f.write, block)
                finally:
                    await asyncio.to_thread(f.close)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            with contextlib.suppress(OSError):
                temp.unlink()
            raise HomeCallError(f"{link.name} can't be reached right now.") from exc
        except BaseException:
            with contextlib.suppress(OSError):
                temp.unlink()
            raise
        if h.hexdigest() != sha:  # (it changed over there meanwhile: the next round tries again)
            with contextlib.suppress(OSError):
                temp.unlink()
            raise HomeCallError(MSG_CHANGED, 409, "changed")
        return temp

    async def _upload(self, link: Any, folder: Folder, rel: str, sha: str, base: str) -> None:
        path = folder.path_of(rel)
        size = path.stat().st_size
        started = await self._call(link, "POST", "/api/shared/upload",
                                   {"path": rel, "base": base, "size": size, "sha": sha})
        upload = started.get("upload") if isinstance(started, dict) else None
        if not isinstance(upload, str):
            raise HomeCallError(f"{link.name} didn't start the upload.")
        offset = 0
        f = await asyncio.to_thread(open, path, "rb")
        try:
            while True:
                block = await asyncio.to_thread(f.read, CHUNK)
                if not block:
                    break
                await self._call(link, "POST", f"/api/shared/upload/{upload}",
                                 {"offset": offset, "data": base64.b64encode(block).decode("ascii")})
                offset += len(block)
        finally:
            await asyncio.to_thread(f.close)
        await self._call(link, "POST", f"/api/shared/upload/{upload}/done", {})

    # -- one round -------------------------------------------------------------------------------

    async def run_once(self) -> None:
        async with self._lock:
            await self._round()

    async def _round(self) -> None:
        folder = self._folder()
        if folder is None:
            self._set("off", "")
            return
        link = self._link()
        if link is None:
            self.home = ""
            self._set("alone", "Only on this machine: it isn't copied anywhere, because this machine shows its own "
                               "chats. To share it, choose your home machine under “Show the chats of”.")
            return
        self.home = link.name
        try:
            await asyncio.to_thread(folder.ensure)
            mine = await asyncio.to_thread(folder.scan)
        except (OSError, SharedError) as exc:
            self._set("problem", f"Oracle can't read the shared folder here ({type(exc).__name__}).")
            return
        try:
            theirs = await self._call(link, "GET", "/api/shared/index")
        except HomeCallError as exc:
            if exc.code == "off":
                self._set("homeoff", f"The shared folder is switched off on {link.name}. Switch it on there "
                                     "(Settings → Machines) to copy the files.")
            elif exc.code == "missing":
                self._set("problem", f"The shared folder isn't there any more on {link.name}. Switch it off and on "
                                     "there (Settings → Machines) to make it again.")
            elif exc.status == 404:
                self._set("old", f"Update Oracle on {link.name} to share a folder with it.")
            else:
                self._set("offline", f"{link.name} can't be reached right now; the files are copied when it's back.")
            return
        if not isinstance(theirs, dict) or not isinstance(theirs.get("files"), dict):
            self._set("problem", f"{link.name} answered something Oracle didn't expect.")
            return
        home = Listing.from_home(theirs)
        local, remote = mine.files, home.files
        base = self._load_base(link.id, mine.folder, home.folder)
        if self.state not in ("ok", "syncing"):
            self._set("syncing", f"Copying with {link.name}…")
        budget = ROUND_BYTES
        left = 0
        problem = ""
        for rel in sorted(set(local) | set(remote) | set(base)):
            try:
                clean_rel(rel)
            except SharedError:
                continue
            L = local.get(rel, {}).get("sha")
            R = remote.get(rel, {}).get("sha")
            B = base.get(rel)
            if L == R:
                if L:
                    base[rel] = L
                else:
                    base.pop(rel, None)
                continue
            if mine.unsure(rel, B is not None) or home.unsure(rel, B is not None):
                continue  # (it may be there: neither deleted nor replaced)
            size = max(int(local.get(rel, {}).get("size") or 0), int(remote.get(rel, {}).get("size") or 0))
            if budget <= 0 or self._held.get(rel, 0.0) > time.monotonic():
                left += 1
                continue
            try:
                done = await self._settle(link, folder, rel, L, R, B, base)
            except HomeCallError as exc:
                if exc.code in ("changed", "offset", "gone", "broken"):
                    left += 1  # (compared again in the next round)
                    continue
                problem = exc.message
                left += 1
                if exc.status == 0:
                    break  # (the home went away)
                continue
            except (OSError, SharedError) as exc:
                log.info("sharing %s: %r", rel, exc)
                if isinstance(exc, OSError):  # (it is open here: not fetched again every round)
                    self._held[rel] = time.monotonic() + HELD_SECONDS
                left += 1
                continue
            if done:
                budget -= size
                self.moved += 1
            await asyncio.to_thread(self._save_base, link.id, mine.folder, home.folder, base)
        await asyncio.to_thread(self._save_base, link.id, mine.folder, home.folder, base)
        self.files = sum(1 for _ in base)
        self.bytes = sum(int(v.get("size") or 0) for k, v in local.items() if k in base)
        self.waiting = left
        if problem:
            self._set("problem", problem)
            return
        self.last_sync = datetime.now().astimezone().isoformat(timespec="seconds")
        if left:
            self._set("syncing", f"Copying with {link.name}… ({left} to go)")
            if budget <= 0:
                self._wake.set()  # (straight on with the rest)
        else:
            text = f"In step with {link.name}."
            if folder.too_big:
                text += f" {len(folder.too_big)} file(s) over {MAX_FILE_BYTES // 1024 ** 3} GB stay on this machine."
            if folder.too_many:
                text += f" Only the first {MAX_FILES:,} files are shared."
            unread = mine.blocked() + home.blocked()
            if unread:
                text += (f" {unread} file(s) or folder(s) can't be read right now, maybe because another program has "
                         "them open. They are left alone until they can be.")
            self._set("ok", text)
        self._changed()

    async def _settle(self, link: Any, folder: Folder, rel: str, L: Optional[str], R: Optional[str],
                      B: Optional[str], base: dict[str, str]) -> bool:
        """Bring one file into step. True when a file was copied."""
        if L != B and R == B:  # only this side changed it
            if L is None:
                await self._call(link, "POST", "/api/shared/delete", {"path": rel, "base": R})
                base.pop(rel, None)
                return False
            await self._upload(link, folder, rel, L, R or "")
            base[rel] = L
            return True
        if R != B and L == B:  # only the home changed it
            if R is None:
                await asyncio.to_thread(self._trash_if, folder, rel, L)
                base.pop(rel, None)
                return False
            await self._fetch(link, folder, rel, R, base=L)
            base[rel] = R
            return True
        # Both changed it (or it is new on both sides with different content).
        if L is None:  # deleted here, changed there: the home's version comes back
            await self._fetch(link, folder, rel, str(R), base=None)
            base[rel] = str(R)
            return True
        if R is None:  # deleted there, changed here: this version goes back
            await self._upload(link, folder, rel, L, "")
            base[rel] = L
            return True
        copy = conflict_name(rel, self._machine())
        await asyncio.to_thread(self._keep_conflict, folder, rel, copy, L)
        self.conflicts += 1
        await self._fetch(link, folder, rel, R, base=None)
        base[rel] = R
        return True  # (the conflict copy goes to the home in the next round, as a new file)

    async def _fetch(self, link: Any, folder: Folder, rel: str, sha: str, *, base: Optional[str]) -> None:
        """Bring the home's version here, if the file here is still ``base``."""
        temp = await self._download(link, folder, rel, sha)
        try:
            await asyncio.to_thread(folder.place, rel, temp, sha, base=base)
        finally:
            with contextlib.suppress(OSError):
                temp.unlink(missing_ok=True)

    @staticmethod
    def _trash_if(folder: Folder, rel: str, expected: Optional[str]) -> None:
        if folder.sha(rel) == expected:
            folder.to_trash(rel)
        else:
            raise SharedError(MSG_CHANGED, 409, "changed")

    @staticmethod
    def _keep_conflict(folder: Folder, rel: str, copy: str, expected: str) -> None:
        if folder.sha(rel) != expected:
            raise SharedError(MSG_CHANGED, 409, "changed")
        src, dest = folder.path_of(rel), folder.path_of(copy)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dest)
