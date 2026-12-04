"""Chats: history files on the PC plus background reply generation.

``ChatStore`` keeps one JSON file per chat (``chats/<id>.json``, written
atomically) and an in-memory list of chat summaries. When it loads, any reply
that was still being written when Oracle stopped (crash, power cut) is marked
``error: "Interrupted"``.

``ChatManager`` writes replies in asyncio Tasks that are *not* tied to an HTTP
request, so a reply keeps being written on the PC even if the phone that asked
for it disconnects. Any number of ``stream()`` subscribers can attach, detach
and re-attach at any time: each gets a ``snapshot`` of the reply so far, then
``delta`` events, then ``done`` or ``error``, and always ends up with the true
message. A subscriber that can't keep up never slows the reply down: its
backlog is dropped and replaced by a fresh snapshot.

Threading: use both classes from the event-loop thread only. Saves made while a
reply is being written run in worker threads; a per-chat sequence number makes
sure an older snapshot of a chat never overwrites a newer one on disk.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import itertools
import json
import logging
import re
import sys
import threading
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from oracle.config import write_bytes_atomic
from oracle.schema import Busy, Chat, ChatSummary, Message, NotFound, StreamEvent, UserError

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunables (module-level so tests can monkeypatch them)
# ---------------------------------------------------------------------------

SAVE_INTERVAL = 2.0  # seconds between saves of a reply that is being written
SUBSCRIBER_QUEUE_SIZE = 256  # events buffered per stream before it gets a fresh snapshot instead
MAX_HISTORY_CHARS = 400_000  # oldest turns are left out of the request beyond this much text
MAX_IMAGES = 8
MAX_IMAGE_BYTES = 8 * 1024 * 1024  # per data: URL
MAX_CONTENT = 2_000_000
MAX_TITLE = 500
MAX_SYSTEM_PROMPT = 200_000
TITLE_CHARS = 60
PREVIEW_CHARS = 120
STALE_TEMP_SECONDS = 600  # leftover temp files from interrupted saves older than this are removed

# Plain-English texts shown to the user
STOPPED = "Stopped"
INTERRUPTED = "Interrupted"
CHAT_NOT_FOUND = "That chat doesn't exist any more. It may have been deleted."
CHAT_DELETED = "This chat was deleted."
EMPTY_REPLY = "The model didn't write anything. Try again, or pick another model."
# Small thinking models can think in circles until the context is full, then stop without an answer.
THOUGHT_TOO_LONG = ("The model used all its room for thinking and never got to an answer. Try again, or turn "
                    "off Thinking for this model in Settings → Models.")
NO_ANSWER_AFTER_THINKING = "The model finished thinking but didn't write an answer. Try again, or pick another model."
NO_MODEL = "No model is selected yet. Pick one with the model button next to Send."
NOTHING_TO_ANSWER = "There's no message to answer yet. Send a message first."
TIMEOUT_ERROR = "The model took too long to answer. Try again in a moment."
CONNECTION_ERROR = "Oracle lost the connection to llama.cpp while writing this reply. Try again in a moment."
GENERIC_ERROR = "Something went wrong while writing this reply. Details are in Oracle's log."
CLOSING = "Oracle is shutting down, so it can't write a reply right now."

Completer = Callable[[str, list[dict], Callable[[str, str], None]], Awaitable[dict]]
"""``(model_id, openai_messages, on_delta) -> result`` like ``RouterClient.chat_stream``:
``on_delta(content, reasoning)`` gets new text only; the result is
``{"content", "reasoning", "finishReason", "stats"}``."""

_ID_RE = re.compile(r"[a-f0-9]{8,32}")
_ROLES = ("user", "assistant", "system")
_CHAT_KEYS = ("id", "title", "systemPrompt", "createdAt", "updatedAt", "starred", "messages", "generating")
_MESSAGE_KEYS = ("id", "role", "content", "images", "reasoning", "modelId", "modelName", "createdAt",
                 "stats", "pending", "error", "truncated")
_DATA_URL_RE = re.compile(r"data:image/(png|jpeg|jpg|webp|gif);base64,", re.IGNORECASE)
_TITLE_MARKUP_RE = re.compile(r"^(?:#{1,6}\s+|>\s*)+")
_SURROGATE_RE = re.compile("[\ud800-\udfff]")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def now_iso() -> str:
    """The current time as ISO 8601 UTC with milliseconds and a ``Z``."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def valid_id(value: Any) -> bool:
    """True if ``value`` is a safe chat id (``^[a-f0-9]{8,32}$``): never a path."""
    return isinstance(value, str) and _ID_RE.fullmatch(value) is not None


def new_chat_id() -> str:
    """A fresh random chat id (16 hex characters)."""
    return uuid.uuid4().hex[:16]


def new_message_id() -> str:
    """A fresh random message id (12 hex characters)."""
    return uuid.uuid4().hex[:12]


def _require_id(chat_id: Any) -> str:
    if not valid_id(chat_id):
        raise NotFound(CHAT_NOT_FOUND)
    return chat_id


def _clean_text(text: str) -> str:
    """Replace lone surrogates (which can't be saved as UTF-8) with U+FFFD."""
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return _SURROGATE_RE.sub("�", text)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _reason(exc: OSError) -> str:
    return exc.strerror or exc.__class__.__name__


def _disk_error(action: str, exc: OSError) -> UserError:
    return UserError(f"Oracle couldn't {action} ({_reason(exc)}). Check that the disk isn't full, "
                     "then try again.", 500)


def make_title(text: str, limit: int = TITLE_CHARS) -> str:
    """A chat title from a message: its first line of real text, at most
    ``limit`` characters, cut at a word boundary (with "…") when longer.
    Markdown heading/quote markers and code fences are skipped. "" if no text."""
    line = ""
    for raw in (text or "").splitlines():
        candidate = raw.strip()
        if not candidate or candidate.startswith(("```", "~~~")):
            continue
        candidate = _one_line(_TITLE_MARKUP_RE.sub("", candidate))
        if candidate:
            line = candidate
            break
    if len(line) <= limit:
        return line
    space = line.rfind(" ", 0, limit)  # index ≤ limit - 1, so there is room for "…"
    head = line[:space] if space >= limit // 3 else line[:limit - 1]
    head = head.rstrip(" ,.;:!?-–—")
    return (head or line[:limit - 1]) + "…"


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------


def _sniff_image(head: bytes) -> str:
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return ""


def validate_images(images: Any) -> list[str]:
    """Check pictures attached to a message and return them as canonical
    ``data:image/<type>;base64,...`` URLs.

    At most ``MAX_IMAGES``; each must be a base64 data URL of a PNG, JPEG or GIF
    picture of at most ``MAX_IMAGE_BYTES``. The real type is read from the
    picture itself (an iPhone HEIC photo labelled as JPEG is refused). WebP is
    refused with its own message: llama.cpp can only read it with ffmpeg
    installed, which a normal PC doesn't have (Oracle's own apps convert such
    pictures before sending them). Decodes every picture to validate it, so
    call it in a worker thread for big inputs. Raises UserError with a
    plain-English reason."""
    if images is None:
        return []
    if not isinstance(images, (list, tuple)):
        raise UserError("Pictures must be sent as a list.")
    if len(images) > MAX_IMAGES:
        raise UserError(f"You can attach up to {MAX_IMAGES} images to one message.")
    out: list[str] = []
    for n, url in enumerate(images, 1):
        label = "The image" if len(images) == 1 else f"Image {n}"
        if not isinstance(url, str):
            raise UserError(f"{label} couldn't be read. Try attaching it again.")
        if len(url) > MAX_IMAGE_BYTES:
            mb = MAX_IMAGE_BYTES // (1024 * 1024)
            raise UserError(f"{label} is too large (the limit is {mb} MB). Try a smaller picture.")
        m = _DATA_URL_RE.match(url)
        if not m:
            raise UserError(f"{label} isn't a PNG, JPEG or GIF picture. "
                            "Try a different picture or a screenshot.")
        payload = url[m.end():]
        try:
            head = base64.b64decode(payload[:16], validate=True)
            base64.b64decode(payload, validate=True)
        except ValueError:  # binascii.Error, or non-ASCII text
            raise UserError(f"{label} couldn't be read. Try attaching it again.") from None
        kind = _sniff_image(head)
        if kind == "webp":
            raise UserError(f"{label} is a WebP picture, which the model can't read. "
                            "Save it as PNG or JPEG and attach it again.")
        if not kind:
            raise UserError(f"{label} isn't a PNG, JPEG or GIF picture. "
                            "Try a different picture or a screenshot.")
        prefix = f"data:image/{kind};base64,"
        out.append(url if url.startswith(prefix) else prefix + payload)
    return out


# ---------------------------------------------------------------------------
# Chat records
# ---------------------------------------------------------------------------


def _clean_message(raw: Any) -> Optional[Message]:
    """A tidy copy of a stored message, or None if it is unusable."""
    if not isinstance(raw, dict) or raw.get("role") not in _ROLES:
        return None
    mid = raw.get("id")
    msg: dict[str, Any] = {
        "id": mid if isinstance(mid, str) and 0 < len(mid) <= 64 else new_message_id(),
        "role": raw["role"],
        "content": raw["content"] if isinstance(raw.get("content"), str) else "",
    }
    images = raw.get("images")
    if isinstance(images, list):
        kept = [i for i in images if isinstance(i, str)]
        if kept:
            msg["images"] = kept
    for key in ("reasoning", "modelId", "modelName", "createdAt"):
        if isinstance(raw.get(key), str):
            msg[key] = raw[key]
    if isinstance(raw.get("stats"), dict):
        msg["stats"] = copy.deepcopy(raw["stats"])
    if raw.get("pending") is True:
        msg["pending"] = True
    if isinstance(raw.get("error"), str) and raw["error"]:
        msg["error"] = raw["error"]
    if raw.get("truncated") is True:
        msg["truncated"] = True
    for key, value in raw.items():  # keep fields from newer versions
        if key not in _MESSAGE_KEYS:
            msg[key] = copy.deepcopy(value)
    return msg  # type: ignore[return-value]


def _clean_chat(raw: Any, chat_id: str) -> Chat:
    """A tidy deep copy of a stored chat (without the transient "generating")."""
    if not isinstance(raw, dict):
        raise ValueError("a chat file must hold a JSON object")
    created = raw.get("createdAt") if isinstance(raw.get("createdAt"), str) and raw.get("createdAt") else now_iso()
    msgs = raw.get("messages") if isinstance(raw.get("messages"), list) else []
    chat: dict[str, Any] = {
        "id": chat_id,
        "title": raw["title"] if isinstance(raw.get("title"), str) else "",
        "systemPrompt": raw["systemPrompt"] if isinstance(raw.get("systemPrompt"), str) else "",
        "createdAt": created,
        "updatedAt": raw["updatedAt"] if isinstance(raw.get("updatedAt"), str) and raw.get("updatedAt") else created,
        "starred": raw.get("starred") is True,
        "messages": [m for m in (_clean_message(x) for x in msgs) if m is not None],
    }
    for key, value in raw.items():
        if key not in _CHAT_KEYS:
            chat[key] = copy.deepcopy(value)
    return chat  # type: ignore[return-value]


def _recover_pending(chat: Chat) -> bool:
    """Mark replies left half-written by a crash as interrupted. True if any changed."""
    changed = False
    for msg in chat["messages"]:
        if msg.get("pending"):
            msg.pop("pending", None)
            if not msg.get("error"):
                msg["error"] = INTERRUPTED
            changed = True
    return changed


def _summary(chat: Chat) -> ChatSummary:
    preview = ""
    for msg in reversed(chat["messages"]):
        text = msg.get("content") or ""
        if text.strip():
            preview = _one_line(text)[:PREVIEW_CHARS]
            break
    return {"id": chat["id"], "title": chat["title"], "updatedAt": chat["updatedAt"], "preview": preview,
            "generating": False, "messages": len(chat["messages"]), "starred": bool(chat.get("starred"))}


def _encode(record: Chat) -> bytes:
    try:
        return json.dumps(record, ensure_ascii=False, indent=1).encode("utf-8")
    except UnicodeEncodeError:  # lone surrogates: escape them instead of failing the save
        return json.dumps(record, ensure_ascii=True, indent=1).encode("ascii")


def _unlink(path: Path) -> None:
    for attempt in range(5):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:  # Windows: an antivirus scanner may hold the file for a moment
            if sys.platform != "win32" or attempt == 4:
                raise
            time.sleep(0.03 * (attempt + 1))


# ---------------------------------------------------------------------------
# History sent to the model
# ---------------------------------------------------------------------------


def _picture_note(count: int) -> str:
    return "[picture]" if count == 1 else f"[{count} pictures]"


def build_history(chat: Chat, upto: Optional[int] = None, max_chars: Optional[int] = None, *,
                  old_pictures: bool = True) -> list[dict]:
    """The OpenAI ``messages`` for a reply to ``chat["messages"][:upto]``.

    * The chat's system prompt first (none if it is empty).
    * Pending replies and assistant messages without text (e.g. failed or
      stopped before writing anything) are left out; a reply stopped part-way
      keeps its partial text.
    * Pictures become ``[{"type": "text"}, {"type": "image_url"}]`` parts.
      With ``old_pictures=False`` (the answering model can't read pictures)
      only the newest user message keeps its pictures; in every earlier
      message a short note ("[picture]") stands in their place, so a chat that
      once had a picture in it still works with a text-only model.
    * Consecutive messages of the same role are merged (chat templates of many
      models require user/assistant turns to alternate).
    * When the text exceeds ``max_chars`` (default ``MAX_HISTORY_CHARS``), the
      oldest turns are left out; the system prompt and the last user message
      are always kept.
    """
    limit = MAX_HISTORY_CHARS if max_chars is None else max_chars
    messages = chat.get("messages") or []
    if upto is not None:
        messages = messages[:upto]
    newest_user = next((m for m in reversed(messages) if isinstance(m, dict) and not m.get("pending")
                        and m.get("role") == "user"), None)
    turns: list[tuple[str, list[str], list[str]]] = []
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("pending"):
            continue
        role = msg.get("role")
        text = msg.get("content") if isinstance(msg.get("content"), str) else ""
        has_text = bool(text.strip())
        images: list[str] = []
        if role == "user":
            images = [u for u in (msg.get("images") or []) if isinstance(u, str)]
            if not has_text and not images:
                continue
            if images and not old_pictures and msg is not newest_user:
                note = _picture_note(len(images))
                text = f"{text}\n\n{note}" if has_text else note
                has_text, images = True, []
        elif role == "assistant":
            if not has_text:
                continue
        else:
            continue
        if turns and turns[-1][0] == role:
            if has_text:
                turns[-1][1].append(text)
            turns[-1][2].extend(images)
        else:
            turns.append((role, [text] if has_text else [], images))
    while turns and turns[0][0] != "user":
        turns.pop(0)

    system = chat.get("systemPrompt") if isinstance(chat.get("systemPrompt"), str) else ""
    system = system if system.strip() else ""
    sizes = [sum(len(t) for t in texts) for _, texts, _ in turns]
    total = len(system) + sum(sizes)
    users = [i for i, t in enumerate(turns) if t[0] == "user"]
    last_user = users[-1] if users else len(turns)
    start = 0
    while total > limit and start < last_user:
        end = start + 1
        while end < len(turns) and turns[end][0] != "user":
            end += 1
        total -= sum(sizes[start:end])
        start = end
    turns = turns[start:]

    out: list[dict] = []
    if system:
        out.append({"role": "system", "content": system})
    for role, texts, images in turns:
        text = "\n\n".join(texts)
        if role == "user" and images:
            parts: list[dict] = [{"type": "text", "text": text}] if text else []
            parts.extend({"type": "image_url", "image_url": {"url": u}} for u in images)
            out.append({"role": "user", "content": parts})
        else:
            out.append({"role": role, "content": text})
    return out


# ---------------------------------------------------------------------------
# ChatStore
# ---------------------------------------------------------------------------


class _Live:
    """A chat held in memory while a reply is being written (or while its
    latest state hasn't reached the disk yet)."""

    __slots__ = ("chat", "refs")

    def __init__(self, chat: Chat):
        self.chat = chat
        self.refs = 0


class ChatStore:
    """Chats on disk: ``<dir>/<id>.json``, one file per chat.

    Public methods are synchronous and meant for the event-loop thread. The
    list of chats is kept in memory; a chat itself is read from its file when
    asked for (or served from memory while a reply is being written into it).
    """

    def __init__(self, dir: Path):
        self.dir = Path(dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._summaries: dict[str, ChatSummary] = {}
        self._live: dict[str, _Live] = {}
        self._generating: set[str] = set()
        self._deleted: set[str] = set()
        self._seq = itertools.count(1)
        self._latest: dict[str, int] = {}  # newest snapshot taken, per chat
        self._written: dict[str, int] = {}  # newest snapshot on disk, per chat (updated by worker threads)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._delete_hooks: list[Callable[[str], None]] = []
        self._load_all()

    # -- public API ----------------------------------------------------------

    def list(self) -> list[ChatSummary]:
        """Summaries of all chats, most recently active first."""
        out: list[ChatSummary] = []
        for s in self._summaries.values():
            item = dict(s)
            item["generating"] = s["id"] in self._generating
            out.append(item)  # type: ignore[arg-type]
        out.sort(key=lambda s: (s.get("updatedAt", ""), s.get("id", "")), reverse=True)
        return out

    def get(self, chat_id: str) -> Chat:
        """A copy of the chat, including a reply in progress (``pending: True``).
        Raises NotFound."""
        _require_id(chat_id)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        live = self._live.get(chat_id)
        chat = copy.deepcopy(live.chat) if live is not None else self._read(chat_id)
        chat["generating"] = chat_id in self._generating
        return chat

    async def get_async(self, chat_id: str) -> Chat:
        """Like get(), but a chat that isn't in memory is read and parsed in a worker thread, so
        a big chat (pictures are stored inline) doesn't stall the event loop."""
        _require_id(chat_id)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        live = self._live.get(chat_id)
        if live is not None:
            chat = copy.deepcopy(live.chat)
        else:
            chat = await self._read_async(chat_id)
            live = self._live.get(chat_id)  # a send may have started while we were reading
            if live is not None:
                chat = copy.deepcopy(live.chat)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        chat["generating"] = chat_id in self._generating
        return chat

    def create(self, title: str = "", system_prompt: str = "") -> Chat:
        """Create and save a new empty chat."""
        title = self._check_title(title)
        system_prompt = self._check_prompt(system_prompt)
        while True:
            chat_id = new_chat_id()
            if chat_id not in self._summaries and chat_id not in self._deleted and not self._path(chat_id).exists():
                break
        now = now_iso()
        chat: Chat = {"id": chat_id, "title": title, "systemPrompt": system_prompt, "createdAt": now,
                      "updatedAt": now, "starred": False, "messages": []}
        try:
            self.save(chat)
        except OSError as exc:
            self._summaries.pop(chat_id, None)
            raise _disk_error("save the new chat", exc) from exc
        result = copy.deepcopy(chat)
        result["generating"] = False
        return result

    def update(self, chat_id: str, title: Optional[str] = None, system_prompt: Optional[str] = None,
               starred: Optional[bool] = None) -> Chat:
        """Change the title, system prompt and/or star; ``None`` leaves a field
        as it is. Doesn't change ``updatedAt`` (that tracks conversation
        activity, which orders the chat list). Works while a reply is being
        written. Raises NotFound / UserError."""
        _require_id(chat_id)
        if title is not None:
            title = self._check_title(title)
        if system_prompt is not None:
            system_prompt = self._check_prompt(system_prompt)
        if starred is not None and not isinstance(starred, bool):
            raise UserError("“starred” must be true or false.")
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        live = self._live.get(chat_id)
        chat = live.chat if live is not None else self._read(chat_id)
        before = {k: chat.get(k) for k in ("title", "systemPrompt", "starred")}
        if title is not None:
            chat["title"] = title
        if system_prompt is not None:
            chat["systemPrompt"] = system_prompt
        if starred is not None:
            chat["starred"] = starred
        if any(chat.get(k) != v for k, v in before.items()):
            try:
                self.save(chat)
            except OSError as exc:
                chat.update(before)  # type: ignore[typeddict-item]
                self._refresh_summary(chat)
                raise _disk_error("save this chat", exc) from exc
        result = copy.deepcopy(chat) if live is not None else chat  # a chat read from disk is already ours
        result["generating"] = chat_id in self._generating
        return result

    async def update_async(self, chat_id: str, title: Optional[str] = None, system_prompt: Optional[str] = None,
                           starred: Optional[bool] = None) -> Chat:
        """Like update(), but reading and writing the chat's file happen in a worker thread.
        The chat is held in memory meanwhile, so a send or reply sees the same object."""
        _require_id(chat_id)
        if title is not None:
            title = self._check_title(title)
        if system_prompt is not None:
            system_prompt = self._check_prompt(system_prompt)
        if starred is not None and not isinstance(starred, bool):
            raise UserError("“starred” must be true or false.")
        chat = await self._attach_async(chat_id)
        try:
            before = {k: chat.get(k) for k in ("title", "systemPrompt", "starred")}
            if title is not None:
                chat["title"] = title
            if system_prompt is not None:
                chat["systemPrompt"] = system_prompt
            if starred is not None:
                chat["starred"] = starred
            if any(chat.get(k) != v for k, v in before.items()):
                try:
                    await self._save_checked_async(chat)
                except OSError as exc:
                    chat.update(before)  # type: ignore[typeddict-item]
                    self._refresh_summary(chat)
                    raise _disk_error("save this chat", exc) from exc
            result = copy.deepcopy(chat)
            result["generating"] = chat_id in self._generating
            return result
        finally:
            self._detach(chat_id)

    def delete(self, chat_id: str) -> None:
        """Delete the chat's file. A reply still being written into it is
        stopped (see ChatManager). Raises NotFound."""
        _require_id(chat_id)
        path = self._path(chat_id)
        if chat_id in self._deleted or not (chat_id in self._summaries or chat_id in self._live or path.exists()):
            raise NotFound(CHAT_NOT_FOUND)
        with self._io_lock(chat_id):
            self._deleted.add(chat_id)  # from now on no save of this chat reaches the disk
            try:
                _unlink(path)
            except OSError as exc:
                self._deleted.discard(chat_id)
                raise UserError(f"Oracle couldn't delete this chat ({_reason(exc)}). Try again in a moment.",
                                500) from exc
        self._summaries.pop(chat_id, None)
        self._maybe_drop(chat_id)
        for hook in list(self._delete_hooks):
            try:
                hook(chat_id)
            except Exception:  # noqa: BLE001 - a hook must not break deleting
                log.exception("A chat delete hook failed")

    def save(self, chat: Chat) -> None:
        """Write ``chat`` to ``<dir>/<id>.json`` atomically (blocking) and update
        the chat list. A chat deleted meanwhile is not re-created. Raises Busy
        if a reply is being written into that chat and ``chat`` is a different
        copy (it would overwrite the reply); OSError if the disk write fails."""
        chat_id = _require_id(chat.get("id") if isinstance(chat, dict) else None)
        live = self._live.get(chat_id)
        if live is not None and live.chat is not chat:
            raise Busy()
        previous = self._latest.get(chat_id, 0)
        snap = self._prepare(chat)
        if snap is None:
            return
        try:
            self._write(chat_id, *snap)
        except BaseException:
            # The caller learns about the failure (and usually undoes its change),
            # so this snapshot doesn't count as "newer than the disk".
            if self._latest.get(chat_id) == snap[0]:
                self._latest[chat_id] = previous
            raise
        self._maybe_drop(chat_id)

    # -- internal API for ChatManager ---------------------------------------

    async def _save_async(self, chat: Chat) -> None:
        """Like save(), but the JSON encoding and the disk write run in a
        worker thread. The snapshot is taken now, on the caller's thread."""
        chat_id = _require_id(chat.get("id"))
        snap = self._prepare(chat)
        if snap is None:
            return
        await asyncio.to_thread(self._write, chat_id, *snap)
        self._maybe_drop(chat_id)

    async def _save_checked_async(self, chat: Chat) -> None:
        """save() with the encoding and the disk write in a worker thread (same rules: Busy for
        a stale copy of a chat being written into; OSError if the write fails)."""
        chat_id = _require_id(chat.get("id") if isinstance(chat, dict) else None)
        live = self._live.get(chat_id)
        if live is not None and live.chat is not chat:
            raise Busy()
        previous = self._latest.get(chat_id, 0)
        snap = self._prepare(chat)
        if snap is None:
            return
        try:
            await asyncio.to_thread(self._write, chat_id, *snap)
        except BaseException:
            if self._latest.get(chat_id) == snap[0]:
                self._latest[chat_id] = previous
            raise
        self._maybe_drop(chat_id)

    async def _attach_async(self, chat_id: str) -> Chat:
        """Like _attach(), but a chat that isn't in memory is read in a worker thread."""
        _require_id(chat_id)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        if chat_id not in self._live:
            chat = await self._read_async(chat_id)
            if chat_id in self._deleted:
                raise NotFound(CHAT_NOT_FOUND)
            if chat_id not in self._live:  # nobody attached it while we were reading
                self._live[chat_id] = _Live(chat)
        live = self._live[chat_id]
        live.refs += 1
        return live.chat

    def _attach(self, chat_id: str) -> Chat:
        """The chat's in-memory object, kept in memory until _detach()."""
        _require_id(chat_id)
        if chat_id in self._deleted:
            raise NotFound(CHAT_NOT_FOUND)
        live = self._live.get(chat_id)
        if live is None:
            live = self._live[chat_id] = _Live(self._read(chat_id))
        live.refs += 1
        return live.chat

    def _detach(self, chat_id: str) -> None:
        live = self._live.get(chat_id)
        if live is not None:
            live.refs = max(0, live.refs - 1)
        self._maybe_drop(chat_id)

    def _set_generating(self, chat_id: str, on: bool) -> None:
        if on:
            self._generating.add(chat_id)
        else:
            self._generating.discard(chat_id)

    def _is_deleted(self, chat_id: str) -> bool:
        return chat_id in self._deleted

    def _exists(self, chat_id: str) -> bool:
        return valid_id(chat_id) and chat_id not in self._deleted and (
            chat_id in self._summaries or chat_id in self._live or self._path(chat_id).exists())

    def _add_delete_hook(self, hook: Callable[[str], None]) -> None:
        self._delete_hooks.append(hook)

    def _refresh_summary(self, chat: Chat) -> None:
        """Re-derive a chat's summary (after rolling back a change that failed to save)."""
        if chat["id"] not in self._deleted:
            self._summaries[chat["id"]] = _summary(chat)

    # -- internals -----------------------------------------------------------

    def _path(self, chat_id: str) -> Path:
        return self.dir / f"{_require_id(chat_id)}.json"

    def _io_lock(self, chat_id: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._locks.get(chat_id)
            if lock is None:
                lock = self._locks[chat_id] = threading.Lock()
            return lock

    @staticmethod
    def _check_title(title: Any) -> str:
        if not isinstance(title, str):
            raise UserError("The chat title must be text.")
        title = _clean_text(_one_line(title))
        if len(title) > MAX_TITLE:
            raise UserError(f"The chat title is too long (the limit is {MAX_TITLE} characters).")
        return title

    @staticmethod
    def _check_prompt(prompt: Any) -> str:
        if not isinstance(prompt, str):
            raise UserError("The system prompt must be text.")
        if len(prompt) > MAX_SYSTEM_PROMPT:
            raise UserError(f"The system prompt is too long (the limit is {MAX_SYSTEM_PROMPT:,} characters).")
        return _clean_text(prompt)

    def _load_file(self, chat_id: str) -> Chat:
        """Read and parse a chat file (any thread; changes no state). Raises NotFound/UserError."""
        path = self._path(chat_id)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise NotFound(CHAT_NOT_FOUND) from None
        except OSError as exc:
            raise UserError(f"Oracle couldn't open this chat ({_reason(exc)}). Try again in a moment.", 500) from exc
        try:
            return _clean_chat(json.loads(text), chat_id)
        except ValueError:
            log.warning("Chat file %s is damaged", path)
            raise UserError("This chat's file on the PC is damaged, so it can't be opened.", 500) from None

    def _read(self, chat_id: str) -> Chat:
        try:
            chat = self._load_file(chat_id)
        except NotFound:
            self._summaries.pop(chat_id, None)
            raise
        self._summaries[chat_id] = _summary(chat)
        return chat

    async def _read_async(self, chat_id: str) -> Chat:
        """_read() with the file access and JSON parsing in a worker thread."""
        try:
            chat = await asyncio.to_thread(self._load_file, chat_id)
        except NotFound:
            if chat_id not in self._live:
                self._summaries.pop(chat_id, None)
            raise
        if chat_id not in self._deleted and chat_id not in self._live:
            self._summaries[chat_id] = _summary(chat)
        return chat

    def _prepare(self, chat: Chat) -> Optional[tuple[int, Chat]]:
        """Snapshot a chat for writing: (sequence number, clean copy), and
        refresh its summary. None if the chat was deleted."""
        chat_id = chat["id"]
        if chat_id in self._deleted:
            log.debug("Not saving chat %s: it was deleted", chat_id)
            return None
        record = _clean_chat(chat, chat_id)
        seq = next(self._seq)
        self._latest[chat_id] = seq
        self._summaries[chat_id] = _summary(record)
        return seq, record

    def _write(self, chat_id: str, seq: int, record: Chat) -> None:
        """Write a snapshot unless a newer one is already on disk (any thread)."""
        data = _encode(record)
        with self._io_lock(chat_id):
            if chat_id in self._deleted or seq <= self._written.get(chat_id, 0):
                return
            write_bytes_atomic(self._path(chat_id), data)
            self._written[chat_id] = seq

    def _maybe_drop(self, chat_id: str) -> None:
        """Forget the in-memory copy once nobody uses it and the disk is current."""
        live = self._live.get(chat_id)
        if live is None or live.refs > 0:
            return
        if chat_id in self._deleted or self._written.get(chat_id, 0) >= self._latest.get(chat_id, 0):
            del self._live[chat_id]

    def _load_all(self) -> None:
        """Build the chat list and recover replies interrupted by a crash."""
        try:
            entries = sorted(self.dir.iterdir())
        except OSError as exc:
            log.error("Can't read the chats folder %s: %s", self.dir, exc)
            return
        now = time.time()
        for path in entries:
            name = path.name
            if name.startswith(".") and ".json.tmp-" in name:
                try:  # a save interrupted by a crash; the real file is intact
                    if now - path.stat().st_mtime > STALE_TEMP_SECONDS:
                        path.unlink()
                except OSError:
                    pass
                continue
            if path.suffix != ".json" or not valid_id(path.stem):
                continue
            try:
                chat = _clean_chat(json.loads(path.read_text(encoding="utf-8")), path.stem)
            except (OSError, ValueError) as exc:
                log.warning("Skipping chat file %s: %s", path, exc)
                continue
            if _recover_pending(chat):
                log.info("Marked an interrupted reply in chat %s", path.stem)
                try:
                    snap = self._prepare(chat)
                    if snap is not None:
                        self._write(path.stem, *snap)
                except OSError as exc:
                    log.warning("Couldn't save recovered chat %s: %s", path, exc)
            self._summaries[path.stem] = _summary(chat)


# ---------------------------------------------------------------------------
# ChatManager
# ---------------------------------------------------------------------------


_RESYNC: Any = object()  # queue marker: "your deltas were dropped, send a fresh snapshot"


class _Subscriber:
    """One stream() reader: a bounded queue. If it fills up, the backlog is
    dropped and replaced by a single resync marker, and further deltas are
    skipped until the reader takes the marker (and gets a fresh snapshot)."""

    __slots__ = ("queue", "resync")

    def __init__(self, size: int):
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=max(1, int(size)))
        self.resync = False

    def _clear(self) -> None:
        while True:
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                return

    def push(self, event: StreamEvent) -> None:
        if self.resync:
            return
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            self._clear()
            self.queue.put_nowait(_RESYNC)
            self.resync = True

    def push_final(self, event: StreamEvent) -> None:
        # done/error carry the whole message, so they can replace any backlog
        if self.resync or self.queue.full():
            self._clear()
            self.resync = False
        self.queue.put_nowait(event)


class _Generation:
    """A reply being written into one chat."""

    def __init__(self, chat: Chat, message: Message):
        self.chat_id: str = chat["id"]
        self.chat = chat
        self.message = message
        self.subscribers: set[_Subscriber] = set()
        self.task: Optional[asyncio.Task] = None
        self.saver: Optional[asyncio.Task] = None
        self.stop_reason = ""  # "" | "stopped" | "shutdown" | "deleted"
        self.started = False  # the reply task has begun to run (only then can it be cancelled, see end())
        self.finishing = False
        self.dirty = False
        self.t_start = time.monotonic()
        self.t_reasoning: Optional[float] = None
        self.t_content: Optional[float] = None

    def end(self, reason: str) -> None:
        """Ask the reply to end now (``reason``: "stopped", "shutdown" or "deleted"; the first
        one given wins). It always ends through ChatManager._finish, which saves the reply and
        frees the chat.

        A task that is cancelled before it ran its first step never enters its coroutine, so a
        reply that hasn't begun yet is not cancelled: it sees the reason as soon as it starts."""
        self.stop_reason = self.stop_reason or reason
        if self.task is not None and self.started:
            self.task.cancel()

    def on_delta(self, content: Any, reasoning: Any) -> None:
        """Completer callback: add new text and tell every subscriber. Never
        raises and never waits, so a slow reader can't slow the reply down."""
        if self.finishing:
            return
        c = content if isinstance(content, str) else ""
        r = reasoning if isinstance(reasoning, str) else ""
        if not c and not r:
            return
        now = time.monotonic()
        msg = self.message
        if r:
            msg["reasoning"] = msg.get("reasoning", "") + r
            if self.t_reasoning is None:
                self.t_reasoning = now
        if c:
            msg["content"] = msg.get("content", "") + c
            if self.t_content is None:
                self.t_content = now
        self.dirty = True
        event: StreamEvent = {"type": "delta", "messageId": msg["id"], "content": c, "reasoning": r}
        for sub in list(self.subscribers):
            sub.push(event)


def _snapshot(message: Message) -> StreamEvent:
    return {"type": "snapshot", "messageId": message["id"], "message": copy.deepcopy(message)}


class ChatManager:
    """Sends messages and writes replies in the background.

    Each reply is written by its own asyncio Task, independent of whoever asked
    for it; ``stream()`` lets any number of readers follow it. Call
    ``shutdown()`` before the event loop ends so partial replies are saved.
    """

    def __init__(self, store: ChatStore, complete: Completer,
                 current_model: Callable[[], tuple[str, str]],
                 ensure_loaded: Callable[[], Awaitable[None]], *,
                 sees_pictures: Optional[Callable[[str], bool]] = None):
        """``sees_pictures(model_id)``: whether that model can read pictures (None: every model
        can). A model that can't is sent the pictures of the newest message only (so the user
        hears that it can't read them); pictures from earlier in the chat are left out."""
        self._store = store
        self._complete = complete
        self._current_model = current_model
        self._ensure_loaded = ensure_loaded
        self._sees_pictures = sees_pictures
        self._gens: dict[str, _Generation] = {}
        self._starting: set[str] = set()  # chats whose send/regenerate is saving before its reply starts
        self._start_done: dict[str, asyncio.Event] = {}  # set when that send/regenerate has returned or failed
        self._saves: set[asyncio.Task] = set()
        self._closing = False
        store._add_delete_hook(self._on_chat_deleted)

    # -- public API ----------------------------------------------------------

    async def send(self, chat_id: str, content: str, images: Optional[list[str]] = None) -> tuple[Message, str]:
        """Add a user message and start writing the reply in the background.

        Returns ``(user_message, assistant_message_id)`` once both are saved.
        Raises NotFound, Busy (a reply is already being written in this chat)
        or UserError (empty message, bad pictures, disk full, shutting down)."""
        self._check_open()
        _require_id(chat_id)
        self._check_free(chat_id)
        if not isinstance(content, str):
            raise UserError("The message must be text.")
        if len(content) > MAX_CONTENT:
            raise UserError(f"This message is too long (the limit is {MAX_CONTENT:,} characters). "
                            "Try sending it in parts.")
        content = _clean_text(content)
        clean_images = await asyncio.to_thread(validate_images, images) if images else []
        if not content.strip() and not clean_images:
            raise UserError("Type a message or attach an image first.")

        self._check_open()
        self._check_free(chat_id)
        # Reading a big chat from disk and saving it run in worker threads; the chat is marked
        # as starting meanwhile, so two concurrent sends can't both pass the Busy check.
        self._begin_start(chat_id)
        try:
            chat = await self._store._attach_async(chat_id)
            try:
                self._check_open()
                now = now_iso()
                user: Message = {"id": new_message_id(), "role": "user", "content": content, "createdAt": now}
                if clean_images:
                    user["images"] = clean_images
                pending = self._new_reply(now)
                before = (chat["title"], chat["updatedAt"], len(chat["messages"]))
                chat["messages"].extend([user, pending])
                if not chat["title"].strip():
                    first = next((m.get("content", "") for m in chat["messages"]
                                  if m.get("role") == "user" and (m.get("content") or "").strip()), "")
                    chat["title"] = make_title(first) or ("Image" if clean_images else "")
                chat["updatedAt"] = now
                await self._save_or_rollback_async(chat, before)
                await self._start_after_save(chat, pending)
            except BaseException:
                self._store._detach(chat_id)
                raise
        finally:
            self._end_start(chat_id)
        return copy.deepcopy(user), pending["id"]

    def _begin_start(self, chat_id: str) -> None:
        self._starting.add(chat_id)
        self._start_done[chat_id] = asyncio.Event()

    def _end_start(self, chat_id: str) -> None:
        self._starting.discard(chat_id)
        done = self._start_done.pop(chat_id, None)
        if done is not None:
            done.set()  # wakes a stop() that waited for the reply to start

    async def regenerate(self, chat_id: str) -> str:
        """Drop the last reply and write a new one. Returns the new reply's id.
        Raises NotFound, Busy or UserError (nothing to answer)."""
        self._check_open()
        _require_id(chat_id)
        self._check_free(chat_id)
        self._begin_start(chat_id)
        try:
            chat = await self._store._attach_async(chat_id)
            try:
                self._check_open()
                msgs = chat["messages"]
                before = (chat["title"], chat["updatedAt"], len(msgs))
                cut = len(msgs)
                while cut and msgs[cut - 1].get("role") == "assistant":
                    cut -= 1
                if not any(m.get("role") == "user" for m in msgs[:cut]):
                    raise UserError(NOTHING_TO_ANSWER)
                removed = msgs[cut:]
                del msgs[cut:]
                now = now_iso()
                pending = self._new_reply(now)
                msgs.append(pending)
                chat["updatedAt"] = now
                try:
                    await self._save_or_rollback_async(chat, (before[0], before[1], cut))
                except BaseException:
                    msgs.extend(removed)
                    self._store._refresh_summary(chat)
                    raise
                await self._start_after_save(chat, pending)
            except BaseException:
                self._store._detach(chat_id)
                raise
        finally:
            self._end_start(chat_id)
        return pending["id"]

    async def stop(self, chat_id: str) -> None:
        """Stop the reply being written in this chat, keeping what was written
        (``error: "Stopped"``), and wait until it is saved. Does nothing if no
        reply is being written. Raises NotFound for an unknown chat.

        A send or retry that is still saving its messages (the reply hasn't started yet) is
        waited for, and its reply is stopped as soon as it starts: a Stop pressed right after
        Send must not be lost."""
        _require_id(chat_id)
        starting = self._start_done.get(chat_id)
        if starting is not None:
            await starting.wait()
        gen = self._gens.get(chat_id)
        if gen is None:
            if not self._store._exists(chat_id):
                raise NotFound(CHAT_NOT_FOUND)
            return
        gen.end("stopped")
        if gen.task is not None:
            await asyncio.wait({gen.task})  # not `await task`: that would pass our own cancellation on

    def stream(self, chat_id: str) -> AsyncIterator[StreamEvent]:
        """Follow a chat's reply: ``snapshot`` (or ``idle`` with the last reply
        when nothing is being written), then ``delta``s, then ``done`` or
        ``error``; then the iterator ends. Safe to abandon and re-open at any
        time. Raises NotFound (when iterated) for an unknown chat."""
        return self._stream(chat_id)

    def generating(self, chat_id: str) -> bool:
        """True while a reply is being written in this chat."""
        return chat_id in self._gens

    def busy(self) -> bool:
        """True while a reply is being written in any chat."""
        return bool(self._gens)

    async def shutdown(self) -> None:
        """Stop every reply in progress, keeping and saving the partial text
        (``error: "Interrupted"``), and wait for all saves. New sends fail."""
        self._closing = True
        gens = list(self._gens.values())
        for gen in gens:
            gen.end("shutdown")
        tasks = {g.task for g in gens if g.task is not None}
        if tasks:
            await asyncio.wait(tasks)
        saves = set(self._saves)
        if saves:
            await asyncio.wait(saves)

    # -- internals -------------------------------------------------------------

    def _check_open(self) -> None:
        if self._closing:
            raise UserError(CLOSING, 503)

    def _check_free(self, chat_id: str) -> None:
        if chat_id in self._gens or chat_id in self._starting:
            raise Busy()

    def _model(self) -> tuple[str, str]:
        try:
            model_id, name = self._current_model()
        except Exception:  # noqa: BLE001 - the model name is cosmetic here
            log.debug("current_model() failed", exc_info=True)
            return "", ""
        return (model_id if isinstance(model_id, str) else "", name if isinstance(name, str) else "")

    def _can_see(self, model_id: str) -> bool:
        if self._sees_pictures is None:
            return True
        try:
            return bool(self._sees_pictures(model_id))
        except Exception:  # noqa: BLE001 - when in doubt, send the chat as it is
            log.debug("sees_pictures() failed", exc_info=True)
            return True

    def _new_reply(self, now: str) -> Message:
        model_id, model_name = self._model()
        return {"id": new_message_id(), "role": "assistant", "content": "", "reasoning": "",
                "modelId": model_id, "modelName": model_name, "createdAt": now, "pending": True}

    def _save_or_rollback(self, chat: Chat, before: tuple[str, str, int]) -> None:
        """Save after adding messages; on a disk error undo the change
        (``before`` = old title, old updatedAt, old message count) and raise UserError."""
        try:
            self._store.save(chat)
        except OSError as exc:
            chat["title"], chat["updatedAt"] = before[0], before[1]
            del chat["messages"][before[2]:]
            self._store._refresh_summary(chat)
            raise _disk_error("save this chat", exc) from exc

    async def _save_or_rollback_async(self, chat: Chat, before: tuple[str, str, int]) -> None:
        """_save_or_rollback() with the disk write in a worker thread."""
        try:
            await self._store._save_checked_async(chat)
        except OSError as exc:
            chat["title"], chat["updatedAt"] = before[0], before[1]
            del chat["messages"][before[2]:]
            self._store._refresh_summary(chat)
            raise _disk_error("save this chat", exc) from exc

    async def _start_after_save(self, chat: Chat, message: Message) -> None:
        """Start the reply, unless the chat was deleted or Oracle began shutting down while the
        new messages were being saved (then the reply is marked interrupted instead)."""
        if self._store._is_deleted(chat["id"]):
            raise NotFound(CHAT_NOT_FOUND)
        if self._closing:
            message.pop("pending", None)
            message["error"] = INTERRUPTED
            await self._save_quietly(chat)
            raise UserError(CLOSING, 503)
        self._start(chat, message)

    def _start(self, chat: Chat, message: Message) -> None:
        gen = _Generation(chat, message)
        self._gens[gen.chat_id] = gen
        self._store._set_generating(gen.chat_id, True)
        loop = asyncio.get_running_loop()
        gen.task = loop.create_task(self._run(gen), name=f"oracle-reply-{gen.chat_id}")
        gen.saver = loop.create_task(self._autosave(gen), name=f"oracle-autosave-{gen.chat_id}")

    def _on_chat_deleted(self, chat_id: str) -> None:
        gen = self._gens.get(chat_id)
        if gen is not None and not gen.finishing and gen.task is not None:
            gen.end("deleted")

    async def _run(self, gen: _Generation) -> None:
        gen.started = True
        msg = gen.message
        result: dict = {}
        error = ""
        try:
            if gen.stop_reason:  # Stop, Delete or Quit arrived before the reply began
                raise asyncio.CancelledError
            await self._ensure_loaded()
            model_id, model_name = self._model()
            if not model_id:
                raise UserError(NO_MODEL)
            msg["modelId"], msg["modelName"] = model_id, model_name  # the model that actually answers
            upto = next((i for i, m in enumerate(gen.chat["messages"]) if m is msg), len(gen.chat["messages"]))
            history = build_history(gen.chat, upto, old_pictures=self._can_see(model_id))
            if not history or history[-1].get("role") != "user":
                raise UserError(NOTHING_TO_ANSWER)
            gen.t_start = time.monotonic()
            raw = await self._complete(model_id, history, gen.on_delta)
            result = raw if isinstance(raw, dict) else {}
        except asyncio.CancelledError:
            # We are the only ones who cancel this task (stop, shutdown, delete,
            # or the loop closing); finish it properly instead of re-raising.
            error = {"stopped": STOPPED, "deleted": CHAT_DELETED}.get(gen.stop_reason, INTERRUPTED)
        except UserError as exc:
            error = exc.message or GENERIC_ERROR
        except (asyncio.TimeoutError, TimeoutError):
            error = TIMEOUT_ERROR
        except ConnectionError:
            error = CONNECTION_ERROR
        except Exception:  # noqa: BLE001
            log.exception("Writing a reply in chat %s failed", gen.chat_id)
            error = GENERIC_ERROR
        await self._finish(gen, result, error)

    async def _finish(self, gen: _Generation, result: dict, error: str) -> None:
        gen.finishing = True
        if gen.saver is not None:
            gen.saver.cancel()
        msg = gen.message
        if not error:
            for key in ("content", "reasoning"):
                if not msg.get(key) and isinstance(result.get(key), str):
                    msg[key] = result[key]
            msg["stats"] = self._stats(gen, result)
            if not (msg.get("content") or "").strip():
                if not (msg.get("reasoning") or "").strip():
                    error = EMPTY_REPLY
                elif result.get("finishReason") == "length":
                    error = THOUGHT_TOO_LONG
                else:
                    error = NO_ANSWER_AFTER_THINKING
            elif result.get("finishReason") == "length":
                # The model ran out of room (its context is full) in the middle of the answer.
                # The text is still a normal reply; clients show a quiet note under it.
                msg["truncated"] = True
        msg.pop("pending", None)
        if not msg.get("reasoning"):
            msg.pop("reasoning", None)
        if error:
            msg["error"] = error
        gen.chat["updatedAt"] = now_iso()
        try:
            if not self._store._is_deleted(gen.chat_id):
                save = asyncio.get_running_loop().create_task(self._save_quietly(gen.chat))
                self._saves.add(save)
                save.add_done_callback(self._saves.discard)
                try:
                    # Saved before "done" goes out, so a reader that saw "done"
                    # finds the same reply on disk. Shielded: a second cancel
                    # must not abandon the save.
                    await asyncio.shield(save)
                except asyncio.CancelledError:
                    log.debug("Stopped waiting for the final save of chat %s", gen.chat_id)
        finally:
            if self._gens.get(gen.chat_id) is gen:
                del self._gens[gen.chat_id]
                self._store._set_generating(gen.chat_id, False)
            event: StreamEvent = {"type": "error" if error else "done", "messageId": msg["id"],
                                  "message": copy.deepcopy(msg)}
            if error:
                event["error"] = error
            for sub in list(gen.subscribers):
                sub.push_final(event)
            self._store._detach(gen.chat_id)

    @staticmethod
    def _stats(gen: _Generation, result: dict) -> dict:
        raw = result.get("stats")
        stats = dict(raw) if isinstance(raw, dict) else {}
        end = time.monotonic()
        if "durationMs" not in stats:
            stats["durationMs"] = max(0, int(round((end - gen.t_start) * 1000)))
        if gen.t_reasoning is not None and "thinkingMs" not in stats:
            stats["thinkingMs"] = max(0, int(round(((gen.t_content or end) - gen.t_reasoning) * 1000)))
        return stats

    async def _save_quietly(self, chat: Chat) -> bool:
        try:
            await self._store._save_async(chat)
            return True
        except Exception:  # noqa: BLE001 - logged; the reply stays in memory and is saved next time
            log.exception("Couldn't save chat %s", chat.get("id"))
            return False

    async def _autosave(self, gen: _Generation) -> None:
        """Save the reply in progress every SAVE_INTERVAL seconds."""
        while not gen.finishing:
            await asyncio.sleep(SAVE_INTERVAL)
            if gen.finishing or not gen.dirty:
                continue
            gen.dirty = False
            try:
                await self._store._save_async(gen.chat)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.warning("Couldn't save the reply in progress in chat %s", gen.chat_id, exc_info=True)
                gen.dirty = True

    async def _idle_event(self, chat_id: str) -> StreamEvent:
        chat = await self._store.get_async(chat_id)
        event: StreamEvent = {"type": "idle"}
        if chat["messages"] and chat["messages"][-1].get("role") == "assistant":
            last = chat["messages"][-1]
            event["messageId"] = last["id"]
            event["message"] = last
        return event

    async def _stream(self, chat_id: str) -> AsyncIterator[StreamEvent]:
        _require_id(chat_id)
        gen = self._gens.get(chat_id)
        if gen is None:
            event = await self._idle_event(chat_id)
            gen = self._gens.get(chat_id)
            if gen is None:  # (a reply may have started while the chat was being read)
                yield event
                return
        sub = _Subscriber(SUBSCRIBER_QUEUE_SIZE)
        gen.subscribers.add(sub)  # registered and snapshotted in the same step: nothing missed or doubled
        try:
            yield _snapshot(gen.message)
            carry: Any = None
            while True:
                if carry is not None:
                    item, carry = carry, None
                else:
                    item = await sub.queue.get()
                if item is _RESYNC:
                    sub.resync = False
                    yield _snapshot(gen.message)
                    continue
                kind = item.get("type")
                if kind == "delta":
                    # Merge deltas that piled up so a slow reader catches up in one write.
                    content, reasoning = [item.get("content", "")], [item.get("reasoning", "")]
                    while not sub.queue.empty():
                        nxt = sub.queue.get_nowait()
                        if nxt is not _RESYNC and nxt.get("type") == "delta":
                            content.append(nxt.get("content", ""))
                            reasoning.append(nxt.get("reasoning", ""))
                        else:
                            carry = nxt
                            break
                    yield {"type": "delta", "messageId": item["messageId"], "content": "".join(content),
                           "reasoning": "".join(reasoning)}
                    continue
                out = dict(item)
                if "message" in out:
                    out["message"] = copy.deepcopy(out["message"])
                yield out  # type: ignore[misc]
                if kind in ("done", "error"):
                    return
        finally:
            gen.subscribers.discard(sub)
