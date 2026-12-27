"""Folders on this PC that the model may work in (Oracle 2.4).

The person chooses each folder on the PC itself (Settings → Folders) and says what the model may
do there: **read** (look and read) or **edit** (also make, change, move and delete files). A chat
then switches some of those folders on (``Chat.folders``), and a project can be linked to folders
(its chats and threads get them). The tools themselves are in ``oracle.tools.folders``; this
module holds everything they stand on:

* ``FolderStore``: the folders (``folders.json``), which projects each one is linked to, and the
  rules for a folder that may be added (``folder_problem``: never a drive, the whole user folder,
  Windows, the program folders or Oracle's own data).
* ``locate``: a path the model wrote (``Notes/ideas/todo.txt``, or a full Windows path inside a
  folder) made into a real path that is certain to lie inside one of the folders of the reply,
  after links and junctions are followed. Names Windows treats specially (``CON``, ``a.txt:hidden``,
  a trailing dot) are refused.
* ``History``: before any change, Oracle keeps the old file (or moves a deleted one) into its
  own data folder, so every change can be undone for ``KEEP_DAYS`` days.
* ``Asks``: the questions a reply puts to the person ("Change Notes/todo.txt?") and their
  answers from any device: allow, allow everything in this reply, or don't allow.
* Reading and writing text the way Windows programs expect: a file's encoding mark and line
  endings stay as they were.

Nothing here logs a file's contents, a path or a name: log lines carry at most a kind of error.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import difflib
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import stat
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from oracle.schema import NotFound, UserError

log = logging.getLogger(__name__)

__all__ = [
    "ACCESS", "ASK_MODES", "Asks", "FolderError", "FolderStore", "History", "Located", "MAX_FOLDERS",
    "TextFile", "folder_problem", "locate", "read_text_file", "unified_diff", "write_text_file",
]

# ---------------------------------------------------------------------------
# Limits and words
# ---------------------------------------------------------------------------

MAX_FOLDERS = 20
ACCESS = ("read", "edit")
ASK_MODES = ("changes", "deletes")  # the setting folderAsk: what Oracle asks about first
MAX_NAME = 60  # characters of a folder's name
MAX_PATH_TEXT = 1024  # characters of a path from a page or from the model
KEEP_DAYS = 7  # how long the old version of a changed file is kept
MAX_KEEP_BYTES = 200 * 1024 * 1024  # the most Oracle copies to keep the old version of one change
MAX_WRITE_CHARS = 1_000_000  # characters one write may put into a file
MAX_TEXT_BYTES = 20 * 1024 * 1024  # bytes of a text file Oracle reads
ALLOW_ALL_SECONDS = 3600.0  # "Allow all" holds for one reply, but never longer than this
MAX_DIFF_CHARS = 12_000
MAX_DIFF_LINES = 400

MSG_FOLDER_GONE = "That folder isn't in Oracle's list any more."
MSG_TOO_MANY = f"You can add up to {MAX_FOLDERS} folders."
MSG_NOT_A_FOLDER = "Oracle can't find that folder. Check the path and try again."
_ON_WINDOWS = sys.platform == "win32"  # (the messages give this system's kind of path)
MSG_NOT_ABSOLUTE = ("Give the full path of the folder, for example "
                    + ("C:\\Users\\Alex\\Documents\\Notes." if _ON_WINDOWS else "/Users/Alex/Documents/Notes."))
MSG_DRIVE = "Choose a folder, not a whole drive."
MSG_HOME = "Choose a folder inside your user folder, not the whole user folder."
MSG_SYSTEM = f"{'Windows' if _ON_WINDOWS else 'System'} and program folders can't be shared with the model."
MSG_ORACLE = "Oracle's own folders can't be shared with the model."
MSG_ALREADY = "This folder is already in the list."
MSG_ACCESS = "“access” must be “read” or “edit”."
MSG_NAME = "Give the folder a name."
MSG_NAME_TAKEN = "Another folder already has this name."
MSG_SAVE = "Oracle couldn't save the list of folders. Check that the disk isn't full."
MSG_CHANGE_GONE = "Oracle doesn't have this change any more (changes are kept for 7 days)."
MSG_UNDONE = "This change was already undone."
MSG_CHANGED_SINCE = "The file was changed again after this. Undo the later change first."
MSG_IN_THE_WAY = "Something else now has that name, so Oracle can't put the old version back."
MSG_UNDO_FAILED = "Oracle couldn't undo this change: {why}"

# Folders a walk through a folder never goes into (they are huge and never what anyone means).
SKIP_DIRS = frozenset({".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "$recycle.bin",
                       "system volume information", ".oracle-history"})
_RESERVED = frozenset({"con", "prn", "aux", "nul", "conin$", "conout$",
                       *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10)),
                       "com¹", "com²", "com³", "lpt¹", "lpt²", "lpt³"})
_BAD_CHARS = re.compile(r'[\x00-\x1f<>:"|?*]')
_DRIVE_RE = re.compile(r"^[A-Za-z]:(?:[\\/]|$)")
_ID_RE = re.compile(r"^[a-f0-9]{12}$")


class FolderError(Exception):
    """A path, or a change, that can't be used; ``message`` says why in Oracle's words (it is
    shown to the model, and through it to the person). ``invalid``: the model's call was
    malformed (counts toward "three bad calls in a row")."""

    def __init__(self, message: str, *, invalid: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.invalid = invalid


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _new_id() -> str:
    return secrets.token_hex(6)


def _norm(path: str) -> str:
    """A path as two paths are compared: real case rules of the PC, no trailing separator."""
    out = os.path.normcase(os.path.normpath(path))
    return out.rstrip("\\/") or out


def is_inside(path: str, root: str) -> bool:
    """``path`` is ``root`` or lies under it (both already real paths)."""
    p, r = _norm(path), _norm(root)
    return p == r or p.startswith(r + os.sep) or (os.altsep is not None and p.startswith(r + os.altsep))


def _real(path: str | os.PathLike) -> str:
    return os.path.realpath(os.fspath(path))


# ---------------------------------------------------------------------------
# Which folders may be added
# ---------------------------------------------------------------------------


def _system_folders(environ: Mapping[str, str]) -> list[str]:
    names = ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData",
             "CommonProgramFiles", "CommonProgramFiles(x86)")
    out = [environ[n] for n in names if environ.get(n)]
    if sys.platform != "win32":
        out += ["/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/sbin", "/sys", "/usr", "/var", "/System",
                "/Library", "/Applications"]
    return out


def folder_problem(path: str, *, protected: Sequence[str] = (), home: str | None = None,
                   environ: Mapping[str, str] | None = None) -> str:
    """"" when ``path`` may be added as a folder for the model, else the sentence that says why
    not. ``protected``: Oracle's own folders (its data, its program); none of them may be the
    folder, lie inside it or contain it."""
    if not isinstance(path, str) or not path.strip() or len(path) > MAX_PATH_TEXT or _has_control(path):
        return MSG_NOT_ABSOLUTE
    path = path.strip()
    if not (os.path.isabs(path) or _DRIVE_RE.match(path)):
        return MSG_NOT_ABSOLUTE
    try:
        real = _real(path)
        if not os.path.isdir(real):
            return MSG_NOT_A_FOLDER
    except (OSError, ValueError):
        return MSG_NOT_A_FOLDER
    if os.path.dirname(real.rstrip("\\/")) in ("", real.rstrip("\\/")) or _norm(os.path.dirname(real)) == _norm(real):
        return MSG_DRIVE
    home = home if home is not None else os.path.expanduser("~")
    if home and _norm(real) == _norm(_real(home)):
        return MSG_HOME
    if home and is_inside(_real(home), real):
        return MSG_HOME  # (a folder that holds the whole user folder)
    for system in _system_folders(environ if environ is not None else os.environ):
        try:
            sys_real = _real(system)
        except (OSError, ValueError):
            continue
        if is_inside(real, sys_real) or is_inside(sys_real, real):
            return MSG_SYSTEM
    for own in protected:
        if not own:
            continue
        own_real = _real(own)
        if is_inside(real, own_real) or is_inside(own_real, real):
            return MSG_ORACLE
    return ""


def _has_control(text: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text)


def _clean_name(name: Any) -> str:
    """A folder's name as it is shown and as the model writes it: one line, no slashes or
    brackets, at most MAX_NAME characters."""
    if not isinstance(name, str):
        return ""
    text = re.sub(r"[\\/\x00-\x1f\x7f<>\[\]{}\"`|:*?]", " ", name)
    return " ".join(text.split())[:MAX_NAME].strip(" .")


# ---------------------------------------------------------------------------
# The folders
# ---------------------------------------------------------------------------


def _clean_folder(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    fid, path, name = raw.get("id"), raw.get("path"), _clean_name(raw.get("name"))
    if not isinstance(fid, str) or not _ID_RE.match(fid) or not isinstance(path, str) or not path or not name:
        return None
    projects = [p for p in raw.get("projects") or () if isinstance(p, str) and re.fullmatch(r"[a-f0-9]{8,32}", p)]
    return {"id": fid, "name": name, "path": path, "access": raw.get("access") if raw.get("access") in ACCESS else "read",
            "addedAt": raw["addedAt"] if isinstance(raw.get("addedAt"), str) else now_iso(),
            "projects": list(dict.fromkeys(projects))}


class FolderStore:
    """The folders the model may work in, kept in ``folders.json``. Thread-safe; every method
    returns copies. ``protected``: Oracle's own folders (see ``folder_problem``)."""

    def __init__(self, path: Path, *, protected: Sequence[str] = (), home: str | None = None,
                 environ: Mapping[str, str] | None = None,
                 on_change: Callable[[], None] | None = None) -> None:
        self.path = Path(path)
        self.protected = [str(p) for p in protected if p]
        self._home = home
        self._environ = environ
        self._on_change = on_change
        self._lock = threading.Lock()
        self._folders: list[dict] = []
        self.version = 0
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            log.warning("folders.json can't be read; Oracle starts without folders for the model.")
            return
        items = raw.get("folders") if isinstance(raw, dict) else None
        seen: set[str] = set()
        for item in items if isinstance(items, list) else ():
            folder = _clean_folder(item)
            if folder is not None and folder["id"] not in seen and len(self._folders) < MAX_FOLDERS:
                seen.add(folder["id"])
                self._folders.append(folder)

    def _save(self) -> None:
        from oracle.config import write_json_atomic  # (config imports much; only needed here)

        try:
            write_json_atomic(self.path, {"version": 1, "folders": self._folders})
        except OSError as exc:
            log.warning("Saving folders.json failed: %s", type(exc).__name__)
            raise UserError(MSG_SAVE, 507) from exc
        self.version += 1
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:  # noqa: BLE001
                log.debug("on_change failed", exc_info=True)

    @staticmethod
    def _view(folder: dict) -> dict:
        out = {k: (list(v) if isinstance(v, list) else v) for k, v in folder.items()}
        out["exists"] = os.path.isdir(folder["path"])
        return out

    def list(self) -> list[dict]:
        with self._lock:
            folders = [dict(f, projects=list(f["projects"])) for f in self._folders]
        return [self._view(f) for f in folders]

    def get(self, folder_id: str) -> dict:
        with self._lock:
            return dict(self._find(folder_id), projects=list(self._find(folder_id)["projects"]))

    def _find(self, folder_id: Any) -> dict:
        for folder in self._folders:
            if folder["id"] == folder_id:
                return folder
        raise NotFound(MSG_FOLDER_GONE)

    def _unique(self, name: str, skip: str = "") -> str:
        taken = {f["name"].lower() for f in self._folders if f["id"] != skip}
        if name.lower() not in taken:
            return name
        for n in range(2, 100):
            candidate = f"{name[:MAX_NAME - 4]} {n}"
            if candidate.lower() not in taken:
                return candidate
        return f"{name[:MAX_NAME - 13]} {_new_id()}"

    def add(self, path: str, access: str = "read", name: str = "") -> dict:
        """Add a folder. Raises UserError (400, 409) with the reason."""
        if access not in ACCESS:
            raise UserError(MSG_ACCESS, 400)
        problem = folder_problem(path, protected=self.protected, home=self._home, environ=self._environ)
        if problem:
            raise UserError(problem, 400)
        real = _real(path.strip())
        with self._lock:
            if any(_norm(_real(f["path"])) == _norm(real) for f in self._folders):
                raise UserError(MSG_ALREADY, 409)
            if len(self._folders) >= MAX_FOLDERS:
                raise UserError(MSG_TOO_MANY, 409)
            shown = _clean_name(name) or _clean_name(os.path.basename(real.rstrip("\\/"))) or "Folder"
            folder = {"id": _new_id(), "name": self._unique(shown), "path": real, "access": access,
                      "addedAt": now_iso(), "projects": []}
            self._folders.append(folder)
            try:
                self._save()
            except UserError:
                self._folders.remove(folder)
                raise
            return self._view(dict(folder, projects=[]))

    def update(self, folder_id: str, *, access: str | None = None, name: str | None = None) -> dict:
        if access is not None and access not in ACCESS:
            raise UserError(MSG_ACCESS, 400)
        with self._lock:
            folder = self._find(folder_id)
            before = dict(folder)
            if name is not None:
                clean = _clean_name(name)
                if not clean:
                    raise UserError(MSG_NAME, 400)
                if self._unique(clean, skip=folder_id) != clean:
                    raise UserError(MSG_NAME_TAKEN, 409)
                folder["name"] = clean
            if access is not None:
                folder["access"] = access
            if folder != before:
                try:
                    self._save()
                except UserError:
                    folder.clear()
                    folder.update(before)
                    raise
            return self._view(dict(folder, projects=list(folder["projects"])))

    def remove(self, folder_id: str) -> None:
        with self._lock:
            folder = self._find(folder_id)
            i = self._folders.index(folder)
            self._folders.remove(folder)
            try:
                self._save()
            except UserError:
                self._folders.insert(i, folder)
                raise

    # -- which folders a chat or project uses ------------------------------------------

    def clean_ids(self, ids: Any) -> list[str]:
        """The ids of folders that exist, in order, each once; UserError for anything that
        isn't a list of ids, NotFound for an id that is gone."""
        if not isinstance(ids, list) or len(ids) > MAX_FOLDERS or not all(isinstance(i, str) for i in ids):
            raise UserError("“folders” must be a list of folder ids.", 400)
        with self._lock:
            known = {f["id"] for f in self._folders}
        out = list(dict.fromkeys(ids))
        if any(i not in known for i in out):
            raise NotFound(MSG_FOLDER_GONE)
        return out

    def for_project(self, project_id: str) -> list[str]:
        with self._lock:
            return [f["id"] for f in self._folders if project_id and project_id in f["projects"]]

    def set_project(self, project_id: str, ids: Sequence[str]) -> list[str]:
        """Link exactly these folders to the project. Returns the linked ids."""
        wanted = set(self.clean_ids(list(ids)))
        with self._lock:
            before = {f["id"]: list(f["projects"]) for f in self._folders}
            changed = False
            for folder in self._folders:
                has = project_id in folder["projects"]
                if folder["id"] in wanted and not has:
                    folder["projects"].append(project_id)
                    changed = True
                elif folder["id"] not in wanted and has:
                    folder["projects"].remove(project_id)
                    changed = True
            if changed:
                try:
                    self._save()
                except UserError:
                    for folder in self._folders:
                        folder["projects"] = before.get(folder["id"], [])
                    raise
            return [f["id"] for f in self._folders if project_id in f["projects"]]

    def forget_project(self, project_id: str) -> None:
        with contextlib.suppress(UserError):
            self.set_project(project_id, [])

    def in_use(self, chat: Mapping) -> list[dict]:
        """The folders a reply in ``chat`` may use: the chat's own (``chat["folders"]``) and its
        project's, in the order of the list, each once; folders that are gone are left out."""
        own = chat.get("folders") if isinstance(chat.get("folders"), list) else []
        project = chat.get("projectId") if isinstance(chat.get("projectId"), str) else ""
        with self._lock:
            return [dict(f, projects=list(f["projects"])) for f in self._folders
                    if f["id"] in own or (project and project in f["projects"])]


# ---------------------------------------------------------------------------
# Paths the model writes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Located:
    """A path inside one of the reply's folders."""

    folder: dict  # the folder (id, name, path, access)
    root: str  # the folder's real path
    path: str  # the real path of the place (it may not exist yet)
    parts: tuple[str, ...]  # the names below the folder ((): the folder itself)

    @property
    def shown(self) -> str:
        """How the place is shown and how the model writes it: ``Notes/ideas/todo.txt``."""
        return "/".join((self.folder["name"], *self.parts))

    @property
    def is_root(self) -> bool:
        return not self.parts


def _check_part(part: str) -> None:
    if part == "..":
        raise FolderError("Paths can't go up with “..”. Write the path from the folder's name.", invalid=True)
    if _BAD_CHARS.search(part):
        raise FolderError(f"“{_short(part)}” can't be a file name on Windows: names can't contain < > : \" | ? * "
                          "or control characters.", invalid=True)
    if part.endswith((" ", ".")):
        raise FolderError(f"“{_short(part)}” can't be a file name on Windows: names can't end with a space or "
                          "a dot.", invalid=True)
    stem = part.split(".", 1)[0].strip().lower()
    if stem in _RESERVED:
        raise FolderError(f"“{_short(part)}” is a name Windows keeps for itself. Choose another name.", invalid=True)
    if len(part) > 255:
        raise FolderError("That name is too long for Windows (255 characters at most).", invalid=True)


def _short(text: str, limit: int = 60) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _split(raw: str) -> list[str]:
    return [p for p in raw.replace("\\", "/").split("/") if p not in ("", ".")]


def folders_line(folders: Sequence[Mapping]) -> str:
    return ", ".join(f["name"] for f in folders)


def locate(folders: Sequence[Mapping], raw: Any) -> Located:
    """Where ``raw`` (a path the model wrote) points, inside one of ``folders``. Raises
    FolderError with a sentence for the model when it is outside all of them or not a name
    Windows can use.

    ``raw`` is ``<folder name>/<path inside>`` (``\\`` works too), a full path inside one of the
    folders, or, when only one folder is in use, a path inside that folder. "" or "/" is the one
    folder (or an error that lists the folders). Links and junctions are followed: a place whose
    real path leaves the folder is refused."""
    if not folders:
        raise FolderError("No folders are switched on in this chat.")
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise FolderError("“path” must be text, like " + f"{folders[0]['name']}/notes.txt.", invalid=True)
    text = raw.strip().strip('"').strip("'").strip()
    if len(text) > MAX_PATH_TEXT or _has_control(text):
        raise FolderError("That path can't be used.", invalid=True)
    chosen: Mapping | None = None
    parts: list[str] = []
    if os.path.isabs(text) or _DRIVE_RE.match(text) or text.startswith(("/", "\\")):
        want = _norm(text)
        for folder in sorted(folders, key=lambda f: -len(f["path"])):
            root = _norm(folder["path"])
            if want == root or want.startswith(root + os.sep) or want.startswith(root + "/"):
                chosen = folder
                parts = _split(os.path.normpath(text)[len(os.path.normpath(folder["path"])):])
                break
        if chosen is None:
            first = _split(text)[:1]
            if _DRIVE_RE.match(text) or text.startswith(("//", "\\\\")) or not first or \
                    first[0].lower() not in {f["name"].lower() for f in folders}:
                raise FolderError("That place is outside the folders you may use: " + folders_line(folders) + ".")
            text = text.lstrip("/\\")  # ("/Notes/todo.txt": the folder's name after a slash)
    if chosen is None:
        pieces = _split(text)
        if pieces:
            first = pieces[0].lower()
            for folder in folders:
                if folder["name"].lower() == first:
                    chosen, parts = folder, pieces[1:]
                    break
        if chosen is None:
            if len(folders) == 1:
                chosen, parts = folders[0], pieces
            elif not pieces:
                raise FolderError("Say which folder: start the path with one of " + folders_line(folders) + ".",
                                  invalid=True)
            else:
                raise FolderError("Start the path with the name of a folder: " + folders_line(folders)
                                  + f". For example {folders[0]['name']}/{'/'.join(pieces)}.", invalid=True)
    for part in parts:
        _check_part(part)
    root = _real(chosen["path"])
    if not os.path.isdir(root):
        raise FolderError(f"The folder {chosen['name']} isn't there any more (it was moved, renamed or its drive "
                          "is not connected).")
    target = os.path.join(root, *parts) if parts else root
    real = _real(target)
    if not is_inside(real, root):
        raise FolderError("That place leads outside the folder (through a link), so Oracle won't use it.")
    return Located(folder=dict(chosen), root=root, path=real if parts else root, parts=tuple(parts))


def shown_path(located: Located, path: str) -> str:
    """How a real path inside ``located``'s folder is written for the model."""
    rel = os.path.relpath(path, located.root)
    parts = [] if rel in (".", "") else _split(rel)
    return "/".join((located.folder["name"], *parts))


# ---------------------------------------------------------------------------
# Text files
# ---------------------------------------------------------------------------


@dataclass
class TextFile:
    """A text file as Oracle read it, and how to write it back the same way."""

    text: str  # with "\n" line endings
    encoding: str = "utf-8"  # "utf-8", "utf-8-sig", "utf-16" or "cp1252"
    newline: str = "\n"  # "\r\n" when most of the file's lines ended that way
    digest: str = ""  # sha256 of the bytes on disk
    size: int = 0


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_digest(path: str) -> str:
    """sha256 of a file's bytes ("" when it can't be read)."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def decode_bytes(data: bytes) -> TextFile | None:
    """The text in ``data`` with its encoding and line endings, or None when it isn't text."""
    from oracle.extract import decode_text  # (extract imports pypdf lazily, but is large)

    if data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    else:
        encoding = "utf-8"
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            encoding = "cp1252"
    text = decode_text(data)
    if text is None:
        return None
    if text.startswith("\ufeff"):
        text = text[1:]
    crlf = text.count("\r\n")
    newline = "\r\n" if crlf and crlf * 2 >= text.count("\n") else "\n"
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return TextFile(text=text, encoding=encoding, newline=newline, digest=_digest(data), size=len(data))


def read_text_file(path: str) -> TextFile | None:
    """Read a text file (at most MAX_TEXT_BYTES). None: it isn't text. Raises FolderError."""
    try:
        size = os.path.getsize(path)
        if size > MAX_TEXT_BYTES:
            raise FolderError("This file is too large to read (over 20 MB).")
        with open(path, "rb") as f:
            data = f.read(MAX_TEXT_BYTES + 1)
    except FolderError:
        raise
    except PermissionError as exc:
        raise FolderError("Windows didn't let Oracle open this file (it may be open in another program).") from exc
    except OSError as exc:
        raise FolderError("Oracle couldn't read this file.") from exc
    return decode_bytes(data)


def encode_text(text: str, like: TextFile | None) -> bytes:
    """``text`` (with "\n" line endings) as bytes the way ``like`` was written (UTF-8 for a new
    file). A character the old code page doesn't have makes the file UTF-8."""
    newline = like.newline if like is not None else ("\r\n" if sys.platform == "win32" else "\n")
    body = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", newline)
    encoding = like.encoding if like is not None else "utf-8"
    if encoding == "cp1252":
        try:
            return body.encode("cp1252")
        except UnicodeEncodeError:
            encoding = "utf-8"
    if encoding == "utf-16":
        return body.encode("utf-16")  # (with its mark, as Windows programs write it)
    if encoding == "utf-8-sig":
        return codecs.BOM_UTF8 + body.encode("utf-8")
    return body.encode("utf-8")


def write_text_file(path: str, data: bytes) -> None:
    """Write ``data`` to ``path`` through a temporary file in the same folder, so a file is
    never left half-written. The file's folders are made when they are missing."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".oracle-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        with contextlib.suppress(OSError):
            if os.path.exists(path):
                shutil.copymode(path, tmp)
        for attempt in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if sys.platform != "win32" or attempt == 9:
                    raise
                time.sleep(0.05 * (attempt + 1))
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def unified_diff(before: str, after: str, name: str) -> str:
    """What changes, as a unified diff with two lines of context, at most MAX_DIFF_LINES lines
    and MAX_DIFF_CHARS characters ("" when nothing changes)."""
    if before == after:
        return ""
    lines = list(difflib.unified_diff(before.splitlines(), after.splitlines(), f"{name} (before)",
                                      f"{name} (after)", n=2, lineterm=""))
    out: list[str] = []
    used = 0
    for line in lines:
        line = line if len(line) <= 500 else line[:499] + "…"
        if len(out) >= MAX_DIFF_LINES or used + len(line) + 1 > MAX_DIFF_CHARS:
            out.append(f"… {len(lines) - len(out)} more lines")
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


def tree_size(path: str, limit: int) -> int:
    """Bytes of a file or a folder with everything in it, counting no further than ``limit``
    (then ``limit + 1``). Links are not followed."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if not stat.S_ISDIR(st.st_mode):
        return st.st_size
    total = 0
    for top, _dirs, files in os.walk(path, followlinks=False):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(top, name)).st_size
            if total > limit:
                return limit + 1
    return total


# ---------------------------------------------------------------------------
# History: every change can be undone
# ---------------------------------------------------------------------------


def _remove(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    else:
        with contextlib.suppress(OSError):
            os.remove(path)


def _move(src: str, dst: str) -> None:
    """Move a file or folder, also to another drive (then by copying)."""
    try:
        os.replace(src, dst)
    except OSError:
        shutil.move(src, dst)


class History:
    """The old versions of changed files, one folder per change under ``root``
    (``<id>/change.json`` and ``<id>/before``), kept for ``KEEP_DAYS`` days."""

    def __init__(self, root: Path, *, clock: Callable[[], float] = time.time) -> None:
        self.root = Path(root)
        self._clock = clock
        self._lock = threading.Lock()

    def _dir(self, change_id: str) -> Path:
        if not isinstance(change_id, str) or not _ID_RE.match(change_id):
            raise NotFound(MSG_CHANGE_GONE)
        return self.root / change_id

    def keep(self, kind: str, *, folder: Mapping, path: str, shown: str, to: str = "", to_shown: str = "",
             chat_id: str = "", move_original: bool = False) -> str:
        """Before a change: keep what is at ``path`` now and note the change. ``kind`` is
        "create", "change", "move" or "delete". ``move_original``: move the old file or
        folder away (a delete) instead of copying it. Returns the change's id. Raises
        FolderError when the old version can't be kept (the change must then not happen)."""
        change_id = _new_id()
        folder_dir = self.root / change_id
        before = folder_dir / "before"
        try:
            folder_dir.mkdir(parents=True, exist_ok=False)
            if kind in ("change", "delete") and os.path.lexists(path):
                if tree_size(path, MAX_KEEP_BYTES) > MAX_KEEP_BYTES:
                    raise FolderError("This is too large for Oracle to keep a copy of the old version (over 200 MB), "
                                      "so it can't change it. The user can do this by hand.")
                if move_original:
                    _move(path, str(before))
                elif os.path.isdir(path):
                    shutil.copytree(path, before, symlinks=True)
                else:
                    shutil.copy2(path, before)
            meta = {"id": change_id, "kind": kind, "folderId": folder.get("id", ""), "root": folder.get("path", ""),
                    "path": path, "shown": shown, "to": to, "toShown": to_shown, "chatId": chat_id, "at": self._clock(),
                    "after": "", "undone": False}
            (folder_dir / "change.json").write_text(json.dumps(meta), encoding="utf-8")
        except FolderError:
            _remove(str(folder_dir))
            raise
        except OSError as exc:
            if move_original and before.exists() and not os.path.lexists(path):
                with contextlib.suppress(OSError):
                    _move(str(before), path)  # (put it back where it was)
            _remove(str(folder_dir))
            log.warning("Keeping the old version of a file failed: %s", type(exc).__name__)
            raise FolderError("Oracle couldn't keep a copy of the old version, so it didn't change anything.") from exc
        return change_id

    def done(self, change_id: str, *, after_digest: str = "") -> None:
        """The change happened: note what the file is now (so undo can tell a later change)."""
        with contextlib.suppress(OSError, NotFound, ValueError):
            meta = self._meta(change_id)
            meta["after"] = after_digest
            meta["finished"] = True
            self._write(change_id, meta)

    def drop(self, change_id: str) -> None:
        """The change didn't happen after all: forget it (a moved original goes back first)."""
        with contextlib.suppress(NotFound):
            folder_dir = self._dir(change_id)
            _remove(str(folder_dir))

    def _meta(self, change_id: str) -> dict:
        try:
            meta = json.loads((self._dir(change_id) / "change.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise NotFound(MSG_CHANGE_GONE) from exc
        if not isinstance(meta, dict):
            raise NotFound(MSG_CHANGE_GONE)
        return meta

    def _write(self, change_id: str, meta: dict) -> None:
        (self._dir(change_id) / "change.json").write_text(json.dumps(meta), encoding="utf-8")

    def info(self, change_id: str) -> dict:
        meta = self._meta(change_id)
        return {"id": change_id, "kind": meta.get("kind", ""), "shown": meta.get("shown", ""),
                "undone": meta.get("undone") is True, "chatId": meta.get("chatId", "")}

    def undo(self, change_id: str, roots: Iterable[str]) -> dict:
        """Put back what the change replaced. ``roots``: the real paths of the folders that are
        still in Oracle's list (a folder that was removed can't be changed any more). Returns
        ``info``; raises NotFound, UserError (409) with the reason."""
        with self._lock:
            meta = self._meta(change_id)
            if meta.get("undone") is True:
                raise UserError(MSG_UNDONE, 409)
            if not meta.get("finished"):
                raise NotFound(MSG_CHANGE_GONE)
            path, to = str(meta.get("path") or ""), str(meta.get("to") or "")
            if not any(is_inside(_real(p), _real(r)) for r in roots for p in (path, to or path) if r and p):
                raise UserError("The folder of this change isn't in Oracle's list any more.", 409)
            for p in filter(None, (path, to)):
                if not any(is_inside(_real(p), _real(r)) for r in roots if r):
                    raise UserError("The folder of this change isn't in Oracle's list any more.", 409)
            before = str(self._dir(change_id) / "before")
            kind, after = meta.get("kind"), str(meta.get("after") or "")
            try:
                if kind == "create":
                    if os.path.lexists(path):
                        if os.path.isdir(path) or (after and file_digest(path) != after):
                            raise UserError(MSG_CHANGED_SINCE, 409)
                        os.remove(path)
                elif kind == "change":
                    if after and os.path.lexists(path) and file_digest(path) != after:
                        raise UserError(MSG_CHANGED_SINCE, 409)
                    if os.path.isdir(before):
                        raise UserError(MSG_UNDO_FAILED.format(why="the old version is a folder."), 409)
                    data = Path(before).read_bytes()
                    write_text_file(path, data)
                elif kind == "delete":
                    if os.path.lexists(path):
                        raise UserError(MSG_IN_THE_WAY, 409)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    _move(before, path)
                elif kind == "move":
                    if os.path.lexists(path):
                        raise UserError(MSG_IN_THE_WAY, 409)
                    if not os.path.lexists(to):
                        raise UserError(MSG_CHANGED_SINCE, 409)
                    if after and os.path.isfile(to) and file_digest(to) != after:
                        raise UserError(MSG_CHANGED_SINCE, 409)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    _move(to, path)
                else:
                    raise NotFound(MSG_CHANGE_GONE)
            except OSError as exc:
                log.warning("Undoing a change failed: %s", type(exc).__name__)
                why = "Windows didn't allow it (the file may be open in another program)." \
                    if isinstance(exc, PermissionError) else "the file couldn't be written."
                raise UserError(MSG_UNDO_FAILED.format(why=why), 409) from exc
            meta["undone"] = True
            self._write(change_id, meta)
        return self.info(change_id)

    def clean(self) -> int:
        """Forget changes older than KEEP_DAYS days (and anything that isn't a change).
        Returns how many were removed."""
        cutoff = self._clock() - KEEP_DAYS * 86400
        removed = 0
        try:
            entries = list(os.scandir(self.root))
        except OSError:
            return 0
        for entry in entries:
            try:
                meta = json.loads(Path(entry.path, "change.json").read_text(encoding="utf-8"))
                at = float(meta.get("at", 0))
            except (OSError, ValueError, TypeError, AttributeError):
                at = 0.0
                with contextlib.suppress(OSError):
                    at = entry.stat().st_mtime
                if at > self._clock() - 3600:
                    continue  # (being written right now)
            if at < cutoff:
                _remove(entry.path)
                removed += 1
        return removed


# ---------------------------------------------------------------------------
# Questions to the person
# ---------------------------------------------------------------------------

ANSWERS = ("allow", "allow-all", "deny")


@dataclass
class _Question:
    future: asyncio.Future
    run_id: str
    ask_id: str = ""
    once: bool = False


def new_ask_id() -> str:
    """A name for one question (Step.askId): an answer that carries another name is not for it."""
    return secrets.token_hex(8)


@dataclass
class Asks:
    """The questions replies wait on, by (chat id, step id); and the replies the person said
    "Allow all" to. A question waits until somebody answers it or the reply is stopped: it
    never runs out by itself (Oracle 3.7)."""

    _waiting: dict[tuple[str, str], _Question] = field(default_factory=dict)
    _all: dict[str, float] = field(default_factory=dict)

    def allowed_all(self, run_id: str) -> bool:
        at = self._all.get(run_id)
        return at is not None and time.monotonic() - at < ALLOW_ALL_SECONDS

    def forget_all(self, run_id: str) -> None:
        """"Allow all in this reply" ends (the person wrote "ask me first" meanwhile)."""
        self._all.pop(run_id, None)

    def waiting(self, chat_id: str) -> list[str]:
        return [step for (cid, step) in self._waiting if cid == chat_id]

    async def ask(self, chat_id: str, step_id: str, run_id: str, *, once: bool = False, ask_id: str = "") -> str:
        """Wait for the answer to the question of this step: "allow" or "deny"
        ("allow-all" counts as "allow" and holds for the rest of the reply). ``once`` (Oracle
        2.6, running a program): this question is asked every time: an earlier "Allow all"
        doesn't answer it, and "allow-all" as its answer allows only this one. ``ask_id``
        (Step.askId): the question's own name. Step ids start again with every reply, so an
        answer that comes late (a card left open, a request sent twice) could otherwise answer
        the question of a later reply; see ``answer``."""
        if not once and self.allowed_all(run_id):
            return "allow"
        key = (chat_id, step_id)
        old = self._waiting.pop(key, None)
        if old is not None and not old.future.done():
            old.future.cancel()
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiting[key] = _Question(future, run_id, ask_id, once)
        try:
            answer = await future
        finally:
            if self._waiting.get(key) is not None and self._waiting[key].future is future:
                del self._waiting[key]
            if not future.done():
                future.cancel()
        if answer == "allow-all" and once:
            return "allow"
        if answer == "allow-all":
            self._all[run_id] = time.monotonic()
            for stale in [r for r, at in self._all.items() if time.monotonic() - at >= ALLOW_ALL_SECONDS]:
                del self._all[stale]
            return "allow"
        return answer

    def answer(self, chat_id: str, step_id: str, value: str, ask_id: str = "") -> bool:
        """The person answered. False when no such question is waiting (answered already, or
        the reply ended), and when the answer is for another question: it names a different
        ``ask_id``, or names none although the question is asked every time (``once``: nobody
        may run a program they were not shown). A question that is not ``once`` still takes an
        answer without a name, from the apps before Oracle 2.6."""
        question = self._waiting.get((chat_id, step_id))
        if question is None or question.future.done() or value not in ANSWERS:
            return False
        if ask_id != question.ask_id and (ask_id or question.once):
            return False
        question.future.set_result(value)
        return True
