"""In-memory fakes shared by the test suite.

* ``FakeBackend``: a complete ``oracle.schema.Backend`` with fake models (one
  of them loading), chats with a streaming fake generation (asyncio), settings
  (with revisions, as oracle.app keeps them), engine and remote state. Devices
  are handled by the gateway itself.
* ``create_echo_app()``: a tiny aiohttp app that stands in for llama-server.
  It echoes every request as JSON and streams ``/v1/chat/completions`` when
  asked to; point ``FakeBackend.upstream_value`` at it.

Hooks for tests: ``backend.failures[name] = exc`` makes that method raise;
``backend.calls`` records every call; ``backend.hold_generation()`` /
``backend.release_generation()`` pause and resume the fake reply.
"""

from __future__ import annotations

import asyncio
import copy
import json
import sys
import uuid
from datetime import datetime, timezone
from typing import Any, Optional
from collections.abc import AsyncIterator

from aiohttp import web

from oracle.config import default_settings, normalize
from oracle.schema import MSG_SETTINGS_STALE, NotFound, UserError

FAKE_REPLY = "Hello from the **fake** model. It streams word by word."
CURRENT_MODEL = "gemma-3-4b-it-Q4_K_M"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _models() -> list[dict[str, Any]]:
    return [
        {"id": CURRENT_MODEL, "name": "Gemma 3 4B", "quant": "Q4_K_M", "params": "4B", "arch": "gemma3",
         "sizeBytes": 2_500_000_000, "contextMax": 131072, "vision": True, "source": "folder",
         "path": "C:/Models/gemma-3-4b-it-Q4_K_M.gguf", "state": "loaded", "progress": 1.0, "current": True,
         "settings": {}, "fit": "gpu", "fitText": "Fits your GPU", "usable": True, "problem": ""},
        {"id": "qwen3-8b-Q4_K_M", "name": "Qwen3 8B", "quant": "Q4_K_M", "params": "8B", "arch": "qwen3",
         "sizeBytes": 5_000_000_000, "contextMax": 40960, "vision": False, "source": "folder",
         "path": "C:/Models/qwen3-8b-Q4_K_M.gguf", "state": "loading", "progress": 0.4, "current": False,
         "settings": {"thinking": "on"}, "fit": "gpu", "fitText": "Fits your GPU", "usable": True,
         "problem": ""},
        {"id": "unsloth/Apertus-8B-GGUF:Q4_K_M", "name": "Apertus 8B", "quant": "Q4_K_M", "params": "8B",
         "arch": "apertus", "sizeBytes": 5_100_000_000, "contextMax": 65536, "vision": False,
         "source": "cache", "path": "", "state": "unloaded", "progress": 0.0, "current": False, "settings": {},
         "fit": "partial", "fitText": "Runs, partly on CPU", "usable": True, "problem": ""},
    ]


class FakeSubscription:
    """Backend.subscribe() result: async-iterate to get Status dicts."""

    def __init__(self, backend: FakeBackend):
        self._backend = backend
        self._queue: asyncio.Queue[Optional[dict]] = asyncio.Queue(maxsize=64)
        self.closed = False

    def push(self, status: dict) -> None:
        if self.closed:
            return
        if self._queue.full():  # keep only the newest statuses
            self._queue.get_nowait()
        self._queue.put_nowait(status)

    def __aiter__(self) -> FakeSubscription:
        return self

    async def __anext__(self) -> dict:
        if self.closed:
            raise StopAsyncIteration
        item = await self._queue.get()
        if item is None or self.closed:
            raise StopAsyncIteration
        return item

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self._backend.subscriptions.discard(self)
        try:
            self._queue.put_nowait(None)
        except asyncio.QueueFull:
            pass


class FakeBackend:
    """A complete in-memory implementation of oracle.schema.Backend."""

    def __init__(self, *, upstream: Optional[tuple[str, str]] = None, remote_urls: Optional[list[str]] = None,
                 settings: Optional[dict[str, Any]] = None, word_delay: float = 0.005):
        self.upstream_value = upstream
        self.remote_urls_value: list[str] = list(remote_urls or ["http://127.0.0.1:8484"])
        cfg = normalize({"settings": {**default_settings(), "modelFolders": ["/tmp/models"], **(settings or {})}})
        self._settings: dict[str, Any] = cfg["settings"]
        # Settings revisions, as oracle.app keeps them (tests may change _settings directly).
        self._settings_rev = 1000
        self._settings_snaps: dict[int, dict[str, Any]] = {1000: copy.deepcopy(self._settings)}
        self._models = _models()
        self._downloads: list[dict[str, Any]] = []
        self._remote: dict[str, Any] = {"mode": "off", "state": "off", "url": "", "message": "Remote access is off."}
        self._engine_state = "ready"
        self._chats: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._chat_subs: dict[str, set[asyncio.Queue]] = {}
        self._gate: Optional[asyncio.Event] = None
        self.subscriptions: set[FakeSubscription] = set()
        self.calls: list[tuple[str, tuple]] = []
        self.failures: dict[str, BaseException] = {}
        self.reply = FAKE_REPLY
        self.word_delay = word_delay
        self.quit_called = False
        self.logs_text = {"server": "llama-server started\nmodel loaded\n", "app": "Oracle started\n"}

    # -- helpers -----------------------------------------------------------

    def _call(self, name: str, *args: Any) -> None:
        self.calls.append((name, args))
        exc = self.failures.get(name)
        if exc is not None:
            raise exc

    def called(self, name: str) -> list[tuple]:
        return [args for n, args in self.calls if n == name]

    def _current(self) -> Optional[dict[str, Any]]:
        return next((m for m in self._models if m.get("current")), None)

    def publish(self) -> None:
        """Push the current status to every subscriber."""
        st = self.status_snapshot()
        for sub in list(self.subscriptions):
            sub.push(copy.deepcopy(st))

    def set_model_state(self, state: str, progress: float = 1.0) -> None:
        cur = self._current()
        if cur is not None:
            cur["state"], cur["progress"] = state, progress
        self.publish()

    def hold_generation(self) -> None:
        """Pause fake replies before their first word until release_generation()."""
        self._gate = asyncio.Event()

    def release_generation(self) -> None:
        if self._gate is not None:
            self._gate.set()

    # -- status ------------------------------------------------------------

    def status_snapshot(self) -> dict[str, Any]:
        cur = self._current() or {}
        return {
            "app": {"name": "Oracle", "version": "1.0.0", "os": sys.platform},
            "engine": {"state": self._engine_state, "version": "b12939", "backend": "cpu", "path": "/fake/llama-server"},
            "server": {"state": "running" if self.upstream_value else "stopped", "message": ""},
            "model": {"id": cur.get("id", ""), "name": cur.get("name", ""), "state": cur.get("state", "unloaded"),
                      "progress": cur.get("progress", 0.0), "vision": bool(cur.get("vision"))},
            "downloads": copy.deepcopy(self._downloads),
            "remote": copy.deepcopy(self._remote),
            "hardware": {"text": "Mock CPU · 16 GB RAM"},
            "firstRun": False,
        }

    def status(self) -> dict[str, Any]:
        self._call("status")
        return self.status_snapshot()

    def subscribe(self) -> FakeSubscription:
        self._call("subscribe")
        sub = FakeSubscription(self)
        self.subscriptions.add(sub)
        return sub

    async def hardware(self) -> dict[str, Any]:
        self._call("hardware")
        return {"os": sys.platform, "cpu": "Mock CPU", "cores": 8, "threads": 16, "ramBytes": 16 << 30,
                "ramFreeBytes": 8 << 30, "gpus": [], "recommendedBackend": "cpu", "detectedAt": _now()}

    # -- models ------------------------------------------------------------

    async def models(self) -> list[dict[str, Any]]:
        self._call("models")
        return copy.deepcopy(self._models)

    def _model(self, model_id: str) -> dict[str, Any]:
        for m in self._models:
            if m["id"] == model_id:
                return m
        raise NotFound("That model isn't installed.")

    async def select_model(self, model_id: str) -> None:
        self._call("select_model", model_id)
        target = self._model(model_id)
        for m in self._models:
            m["current"] = m is target
            if m is not target and m["state"] == "loaded":
                m["state"] = "unloaded"
        target["state"], target["progress"] = "loading", 0.0
        self.publish()

    async def unload_model(self) -> None:
        self._call("unload_model")
        cur = self._current()
        if cur is not None:
            cur["state"], cur["progress"] = "unloaded", 0.0
        self.publish()

    async def set_model_settings(self, model_id: str, settings: dict[str, Any]) -> dict[str, Any]:
        self._call("set_model_settings", model_id, settings)
        m = self._model(model_id)
        m["settings"] = dict(settings)
        return copy.deepcopy(m)

    async def rescan_models(self) -> None:
        self._call("rescan_models")

    async def find_models(self) -> dict[str, Any]:
        self._call("find_models")
        return {"folders": [{"path": "/home/me/AI", "name": "AI", "app": "", "models": 2,
                             "sizeBytes": 6_000_000_000, "names": ["Gemma 3 4B", "Qwen 3 8B"]}],
                "complete": True, "ollama": False}

    async def cancel_find_models(self) -> None:
        self._call("cancel_find_models")

    async def list_folder(self, path: str) -> dict[str, Any]:
        self._call("list_folder", path)
        return {"path": path, "name": path.rsplit("/", 1)[-1], "parent": None if not path else "",
                "folders": [{"name": "Models", "path": (path or "/home/me") + "/Models", "models": 2}],
                "models": 0, "truncated": False, "usable": bool(path), "error": ""}

    async def catalog(self) -> list[dict[str, Any]]:
        self._call("catalog")
        return [{"id": "ggml-org/gemma-3-4b-it-GGUF:Q4_K_M", "name": "Gemma 3 4B", "description": "Fast.",
                 "sizeBytes": 2_500_000_000, "params": "4B", "tags": ["fast", "vision"], "defaults": {},
                 "fit": "gpu", "fitText": "Runs great on your GPU",
                 "installed": any(m["id"] == "ggml-org/gemma-3-4b-it-GGUF:Q4_K_M" for m in self._models)}]

    async def download_model(self, model_id: str) -> None:
        self._call("download_model", model_id)
        self._downloads.append({"id": model_id, "name": model_id, "done": 0, "total": 1000, "state": "downloading"})
        self.publish()

    async def cancel_download(self, model_id: str) -> None:
        self._call("cancel_download", model_id)
        for d in self._downloads:
            if d["id"] == model_id:
                d["state"] = "cancelled"
        self.publish()

    async def delete_model(self, model_id: str) -> None:
        self._call("delete_model", model_id)
        m = self._model(model_id)
        if m.get("source") != "cache":
            raise UserError("Oracle only deletes models it downloaded. Your own files are never touched.", 400)
        self._models.remove(m)

    # -- chats -------------------------------------------------------------

    def _chat(self, chat_id: str) -> dict[str, Any]:
        chat = self._chats.get(chat_id)
        if chat is None:
            raise NotFound("That chat doesn't exist (it may have been deleted).")
        return chat

    async def chats(self) -> list[dict[str, Any]]:
        self._call("chats")
        out = []
        for c in self._chats.values():
            last = next((m for m in reversed(c["messages"]) if m.get("content")), None)
            out.append({"id": c["id"], "title": c["title"], "updatedAt": c["updatedAt"],
                        "preview": (last or {}).get("content", "")[:80], "generating": c["id"] in self._tasks,
                        "messages": len(c["messages"]), "starred": c["starred"]})
        out.sort(key=lambda s: s["updatedAt"], reverse=True)
        return out

    async def create_chat(self, title: str = "", system_prompt: str = "") -> dict[str, Any]:
        self._call("create_chat", title, system_prompt)
        chat_id = uuid.uuid4().hex[:16]
        now = _now()
        self._chats[chat_id] = {"id": chat_id, "title": title, "systemPrompt": system_prompt, "createdAt": now,
                                "updatedAt": now, "messages": [], "generating": False, "starred": False}
        return copy.deepcopy(self._chats[chat_id])

    async def get_chat(self, chat_id: str) -> dict[str, Any]:
        self._call("get_chat", chat_id)
        chat = copy.deepcopy(self._chat(chat_id))
        chat["generating"] = chat_id in self._tasks
        return chat

    async def update_chat(self, chat_id: str, title: Optional[str] = None, system_prompt: Optional[str] = None,
                          starred: Optional[bool] = None) -> dict[str, Any]:
        self._call("update_chat", chat_id, title, system_prompt, starred)
        chat = self._chat(chat_id)
        if title is not None:
            chat["title"] = title
        if system_prompt is not None:
            chat["systemPrompt"] = system_prompt
        if starred is not None:
            chat["starred"] = starred
        chat["updatedAt"] = _now()
        return copy.deepcopy(chat)

    async def delete_chat(self, chat_id: str) -> None:
        self._call("delete_chat", chat_id)
        self._chat(chat_id)
        await self._cancel(chat_id)
        del self._chats[chat_id]

    async def send_message(self, chat_id: str, content: str,
                           images: Optional[list[str]] = None) -> tuple[dict[str, Any], str]:
        self._call("send_message", chat_id, content, images)
        chat = self._chat(chat_id)
        if chat_id in self._tasks:
            raise UserError("Oracle is still writing a reply in this chat.", 409)
        if not content.strip() and not images:
            raise UserError("Type a message first.", 400)
        user = {"id": uuid.uuid4().hex[:12], "role": "user", "content": content, "createdAt": _now()}
        if images:
            user["images"] = list(images)
        chat["messages"].append(user)
        if not chat["title"]:
            chat["title"] = content.strip().splitlines()[0][:60] if content.strip() else "Image"
        assistant_id = self._start_reply(chat)
        return copy.deepcopy(user), assistant_id

    async def regenerate(self, chat_id: str) -> str:
        self._call("regenerate", chat_id)
        chat = self._chat(chat_id)
        if chat_id in self._tasks:
            raise UserError("Oracle is still writing a reply in this chat.", 409)
        if chat["messages"] and chat["messages"][-1]["role"] == "assistant":
            chat["messages"].pop()
        return self._start_reply(chat)

    def _start_reply(self, chat: dict[str, Any]) -> str:
        cur = self._current() or {}
        msg = {"id": uuid.uuid4().hex[:12], "role": "assistant", "content": "", "reasoning": "",
               "modelId": cur.get("id", ""), "modelName": cur.get("name", ""), "createdAt": _now(),
               "pending": True}
        chat["messages"].append(msg)
        chat["updatedAt"] = _now()
        self._tasks[chat["id"]] = asyncio.ensure_future(self._generate(chat["id"], msg))
        return msg["id"]

    def _emit(self, chat_id: str, event: dict[str, Any]) -> None:
        for q in list(self._chat_subs.get(chat_id, ())):
            q.put_nowait(copy.deepcopy(event))

    async def _generate(self, chat_id: str, msg: dict[str, Any]) -> None:
        try:
            if self._gate is not None:
                await self._gate.wait()
            msg["reasoning"] = "Thinking about it."
            self._emit(chat_id, {"type": "delta", "messageId": msg["id"], "content": "",
                                 "reasoning": "Thinking about it."})
            for i, word in enumerate(self.reply.split(" ")):
                await asyncio.sleep(self.word_delay)
                piece = word if i == 0 else " " + word
                msg["content"] += piece
                self._emit(chat_id, {"type": "delta", "messageId": msg["id"], "content": piece, "reasoning": ""})
            msg["pending"] = False
            msg["stats"] = {"completionTokens": len(self.reply.split()), "tokensPerSecond": 42.0}
            self._emit(chat_id, {"type": "done", "messageId": msg["id"], "message": copy.deepcopy(msg)})
        except asyncio.CancelledError:
            msg["pending"] = False
            msg["error"] = "Stopped"
            self._emit(chat_id, {"type": "error", "messageId": msg["id"], "error": "Stopped",
                                 "message": copy.deepcopy(msg)})
            raise
        finally:
            self._tasks.pop(chat_id, None)
            self._emit(chat_id, {"type": "_end"})

    async def _cancel(self, chat_id: str) -> None:
        task = self._tasks.get(chat_id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def stop_generation(self, chat_id: str) -> None:
        self._call("stop_generation", chat_id)
        self._chat(chat_id)
        await self._cancel(chat_id)

    async def stream_chat(self, chat_id: str) -> AsyncIterator[dict[str, Any]]:
        """snapshot (or idle), then deltas, then done/error. Ends afterwards."""
        self._call("stream_chat", chat_id)
        chat = self._chat(chat_id)
        if chat_id not in self._tasks:
            yield {"type": "idle"}
            return
        q: asyncio.Queue = asyncio.Queue()
        self._chat_subs.setdefault(chat_id, set()).add(q)
        try:
            pending = next(m for m in reversed(chat["messages"]) if m.get("pending"))
            yield {"type": "snapshot", "messageId": pending["id"], "message": copy.deepcopy(pending)}
            while True:
                event = await q.get()
                if event["type"] == "_end":
                    return
                yield event
                if event["type"] in ("done", "error"):
                    return
        finally:
            subs = self._chat_subs.get(chat_id)
            if subs is not None:
                subs.discard(q)
                if not subs:
                    del self._chat_subs[chat_id]

    def chat_subscribers(self, chat_id: str) -> int:
        return len(self._chat_subs.get(chat_id, ()))

    # -- settings, engine, remote -----------------------------------------

    def _settings_revision(self) -> int:
        if self._settings_snaps.get(self._settings_rev) != self._settings:
            self._settings_rev += 1
            self._settings_snaps[self._settings_rev] = copy.deepcopy(self._settings)
        return self._settings_rev

    def _settings_out(self) -> dict[str, Any]:
        return {**copy.deepcopy(self._settings), "revision": self._settings_revision()}

    def settings(self) -> dict[str, Any]:
        self._call("settings")
        return self._settings_out()

    async def update_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        """Like oracle.app: a PUT from an older revision applies only the fields that page
        changed; an unknown revision gets 409."""
        self._call("update_settings", settings)
        incoming = {k: v for k, v in settings.items() if k in self._settings}
        rev = settings.get("revision")
        if rev is not None and rev != self._settings_revision():
            base = self._settings_snaps.get(rev) if isinstance(rev, int) and not isinstance(rev, bool) else None
            if base is None:
                raise UserError(MSG_SETTINGS_STALE, 409)
            incoming = {k: v for k, v in incoming.items() if k not in base or v != base[k]}
        self._settings = normalize({"settings": {**self._settings, **incoming}})["settings"]
        return self._settings_out()

    async def engine(self) -> dict[str, Any]:
        self._call("engine")
        return {"status": {"state": self._engine_state, "version": "b12939", "backend": "cpu"}, "latest": "b12939",
                "backends": ["cpu"], "installed": ["b12939-cpu"], "devices": ["CPU: Mock CPU"], "vcRuntimeOk": True}

    async def install_engine(self, backend: str = "auto") -> None:
        self._call("install_engine", backend)
        self._engine_state = "installing"
        self.publish()

    async def restart_server(self) -> None:
        self._call("restart_server")

    async def remote_status(self) -> dict[str, Any]:
        self._call("remote_status")
        return copy.deepcopy(self._remote)

    async def set_remote_mode(self, mode: str) -> dict[str, Any]:
        self._call("set_remote_mode", mode)
        if mode == "tailscale":
            self._remote = {"mode": "tailscale", "state": "on", "url": "https://pc.tail1234.ts.net",
                            "message": "Ready."}
        elif mode == "lan":
            self._remote = {"mode": "lan", "state": "on", "url": "http://192.168.1.20:8484", "message": "Ready."}
        else:
            self._remote = {"mode": "off", "state": "off", "url": "", "message": "Remote access is off."}
        self.publish()
        return copy.deepcopy(self._remote)

    async def resolve_remote(self, how: str, target: str = "") -> dict[str, Any]:
        self._call("resolve_remote", how, target)
        url = "https://pc.tail1234.ts.net" + (":8443" if how == "keep-both" else "")
        self._remote = {"mode": "tailscale", "state": "on", "url": url, "message": "Ready."}
        self.publish()
        return copy.deepcopy(self._remote)

    async def remote_urls(self) -> list[str]:
        self._call("remote_urls")
        return list(self.remote_urls_value)

    def logs(self, source: str, tail: int) -> str:
        self._call("logs", source, tail)
        lines = self.logs_text.get(source, "").splitlines()
        return "\n".join(lines[-tail:]) + ("\n" if lines else "")

    def upstream(self) -> Optional[tuple[str, str]]:
        self._call("upstream")
        return self.upstream_value

    def resolve_model_for_api(self, requested: str) -> str:
        self._call("resolve_model_for_api", requested)
        if any(m["id"] == requested for m in self._models):
            return requested
        cur = self._current()
        return cur["id"] if cur else ""

    def quit(self) -> None:
        self._call("quit")
        self.quit_called = True

    async def shutdown(self) -> None:
        """Cancel fake generations (call at the end of a test)."""
        for chat_id in list(self._tasks):
            await self._cancel(chat_id)
        for sub in list(self.subscriptions):
            sub.close()


# ---------------------------------------------------------------------------
# Echo upstream (stands in for llama-server)
# ---------------------------------------------------------------------------

ECHO_REQUESTS = web.AppKey("echo_requests", list)
ECHO_GATE = web.AppKey("echo_gate", asyncio.Event)
ECHO_CLIENT_GONE = web.AppKey("echo_client_gone", asyncio.Event)


def create_echo_app() -> web.Application:
    """An aiohttp app that records each request in ``app[ECHO_REQUESTS]`` and
    answers with it as JSON. It also sends ``Set-Cookie`` and
    ``Access-Control-Allow-Origin`` so tests can check that proxies drop them.

    ``POST /v1/chat/completions`` with ``"stream": true`` sends one SSE chunk,
    then waits for ``app[ECHO_GATE]`` before the rest (to test prompt flushing).
    If its client (the proxy) has hung up by then, it sets
    ``app[ECHO_CLIENT_GONE]`` instead (llama-server would stop generating).
    """
    app = web.Application(client_max_size=128 * 1024 * 1024)
    app[ECHO_REQUESTS] = []
    app[ECHO_GATE] = asyncio.Event()
    app[ECHO_CLIENT_GONE] = asyncio.Event()

    async def handle(request: web.Request) -> web.StreamResponse:
        body = await request.read()
        try:
            parsed = json.loads(body) if body else None
        except ValueError:
            parsed = None
        record = {"method": request.method, "path": request.path, "raw_path": request.raw_path,
                  "query": dict(request.query), "headers": {k: v for k, v in request.headers.items()},
                  "header_names": [k.lower() for k in request.headers],
                  "body": body.decode("utf-8", "replace"), "json": parsed}
        request.app[ECHO_REQUESTS].append(record)
        extra = {"Set-Cookie": "upstream=1; Path=/", "Access-Control-Allow-Origin": "*",
                 "Access-Control-Allow-Credentials": "true", "X-Upstream": "echo"}
        if request.path == "/v1/chat/completions" and isinstance(parsed, dict) and parsed.get("stream"):
            resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", **extra})
            await resp.prepare(request)
            chunk = {"choices": [{"index": 0, "delta": {"content": "Hel"}}], "model": parsed.get("model")}
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
            await request.app[ECHO_GATE].wait()
            if request.transport is None or request.transport.is_closing():
                request.app[ECHO_CLIENT_GONE].set()
                return resp
            chunk = {"choices": [{"index": 0, "delta": {"content": "lo"}}], "model": parsed.get("model")}
            try:
                await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
                await resp.write(b"data: [DONE]\n\n")
                await resp.write_eof()
            except ConnectionError:
                request.app[ECHO_CLIENT_GONE].set()
            return resp
        if request.path == "/":
            return web.Response(text="<!doctype html><title>Llama Chat</title>", content_type="text/html",
                                headers=extra)
        return web.json_response(record, headers=extra)

    app.router.add_route("*", "/{tail:.*}", handle)
    return app
