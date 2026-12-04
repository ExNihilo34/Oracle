"""Oracle UI preview: serves oracle/web and fakes the whole HTTP API (docs/API.md) in memory.

Lets anyone work on the web app without llama.cpp, a GPU or Windows:

    python tools/ui_preview.py                 # http://127.0.0.1:8484, this PC is trusted
    python tools/ui_preview.py --port 9000
    python tools/ui_preview.py --first-run     # fresh install: no llama.cpp, no models, no chats
    python tools/ui_preview.py --unauth        # require pairing; the code ABCD-EFGH always works

What it fakes: status + SSE events, models (one with vision, one too big for the PC, one with a
problem), loading that takes ~2 s after selecting a model, the download catalog with fit labels,
downloads with progress, chats across all date groups (one starred, one with a very long title),
streaming replies (snapshot / delta / done) with markdown (code block, table, list), "thinking"
when the prompt contains "think", errors when it contains "fail", a long reply when it contains
"long", settings, devices, pairing codes with a QR (segno), llama.cpp engine info and install,
remote access, and logs.

Dev-only helper for tests: POST /__preview/drop-events?seconds=N closes every /api/events stream
and refuses new ones for N seconds (to show the "Reconnecting…" banner).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import copy
import datetime as dt
import json
import random
import re
import secrets
import time
import uuid
from pathlib import Path
from typing import Any

import segno
from aiohttp import web

WEB_DIR = Path(__file__).resolve().parent.parent / "oracle" / "web"
GIB = 1024**3
VERSION = "1.0.0"
CSP = "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'"
PAIR_FIXED = "ABCDEFGH"
HW_TEXT = "NVIDIA GeForce RTX 4070 (12 GB) · 32 GB RAM"


def now_iso(delta: dt.timedelta = dt.timedelta(0)) -> str:
    return (dt.datetime.now(dt.timezone.utc) + delta).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def mid() -> str:
    return uuid.uuid4().hex[:12]


# ---------------------------------------------------------------------------------------------
# Canned content
# ---------------------------------------------------------------------------------------------

RICH_REPLY = """Here's a quick overview of **how Oracle runs models** on your PC, with a small example you can try.

## How it works

1. Oracle starts *llama.cpp* in the background when your PC starts.
2. The model you picked loads into GPU memory (this takes a few seconds).
3. Replies stream back to this window, word by word, and are saved on your PC.

Things worth knowing:

- Models are just files ending in `.gguf`. Oracle finds them in your **Models** folder.
- Bigger models are smarter but need more memory. See [llama.cpp](https://github.com/ggml-org/llama.cpp) for details.
- [x] Works offline
- [ ] Needs an account

### Example

```python
def greet(name: str) -> str:
    \"\"\"Return a friendly greeting.\"\"\"
    # f-strings keep it short
    return f"Hello, {name}! You have {3 * 7} new ideas."

print(greet("Jake"))
```

| Model | Size | Speed on your PC |
|:------|-----:|:----------------:|
| Gemma 4 12B | 7.3 GB | Fast |
| Qwen 3.6 35B A3B | 20.6 GB | Quick |
| Llama 3.3 8B Instruct | 8.5 GB | Very fast |

> Everything stays on your PC. Nothing you type is sent to the internet.

Want me to go deeper on any of these?"""

SHORT_REPLY = "Hello! I'm running privately on your PC. What would you like to work on today?"

LONG_REPLY = "\n\n".join(
    [
        "Let's take this one step at a time. " + " ".join(
            f"This is sentence {i} of a deliberately long answer, so there is time to press Stop and to scroll"
            f" while the reply is still being written." for i in range(1, 7))
        for _ in range(8)
    ]
)

THINKING = (
    "The user wants me to think this through before answering. Let me consider what they actually need: "
    "a clear explanation first, then a concrete example, then a short summary they can act on. "
    "A table would help compare the options, and a code sample makes it concrete. I'll keep the tone friendly "
    "and avoid jargon, since they may not be technical."
)

TRANSFORMERS_REPLY = """A **transformer** is a kind of neural network that reads a whole piece of text at once and works out which words matter to each other.

## The key idea: attention

Every word looks at every other word and decides how much to "pay attention" to it. In *"The cat sat on the mat because it was tired"*, attention helps the model link **it** to **cat**.

1. Text is split into small pieces called *tokens*.
2. Each token becomes a list of numbers (an *embedding*).
3. Layers of attention mix information between tokens.
4. The model predicts the next token, again and again.

That's really all a chat model does: predict the next word, very well."""

BUG_REPLY = """The problem is on line 4: `range(len(items) + 1)` goes one step past the end of the list, so the last loop reads an item that doesn't exist.

```python
def total(items):
    result = 0
    for i in range(len(items)):   # was: len(items) + 1
        result += items[i]["price"]
    return result
```

Even simpler, loop over the items directly:

```python
total = sum(item["price"] for item in items)
```"""


# ---------------------------------------------------------------------------------------------
# Fake backend
# ---------------------------------------------------------------------------------------------


class Fake:
    def __init__(self, *, first_run: bool, unauth: bool) -> None:
        self.unauth = unauth
        self.tokens: dict[str, str] = {}  # token -> device id
        self.pair_codes: dict[str, float] = {PAIR_FIXED: time.time() + 10 * 365 * 86400}
        self.status_subs: set[asyncio.Queue] = set()
        self.chat_subs: dict[str, set[asyncio.Queue]] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self.events_blocked_until = 0.0
        self.remote_tries = 0
        self.settings: dict[str, Any] = {
            "userName": "Jake",
            "startAtLogin": True,
            "openChatOnStartup": True,
            "openAs": "app",
            "autoLoadLastModel": True,
            "modelFolders": ["C:\\Users\\Jake\\Models", "C:\\Users\\Jake\\.lmstudio\\models", "C:\\Users\\Jake\\Downloads"],
            "remoteMode": "off",
            "requireLoginOnPC": False,
            "idleUnloadMinutes": 0,
            "engineBackend": "auto",
            "enginePath": "",
            "checkUpdates": True,
            "digitalRain": True,
            "sendWithEnter": True,
        }
        self.devices: list[dict[str, Any]] = [
            {"id": "dev1a2b3c", "name": "Jake's iPhone", "kind": "app", "createdAt": now_iso(-dt.timedelta(days=9)),
             "lastSeen": now_iso(-dt.timedelta(minutes=14)), "lastIp": "100.101.12.7"},
            {"id": "dev4d5e6f", "name": "iPhone (Safari)", "kind": "browser", "createdAt": now_iso(-dt.timedelta(days=9)),
             "lastSeen": now_iso(-dt.timedelta(days=2)), "lastIp": "100.101.12.7"},
        ]
        self.remote: dict[str, Any] = {"mode": "off", "state": "off", "message": "Only this PC can use Oracle."}
        self.downloads: dict[str, dict[str, Any]] = {}
        self.models: dict[str, dict[str, Any]] = {}
        self.current = ""
        self.chats: dict[str, dict[str, Any]] = {}
        if first_run:
            self.engine: dict[str, Any] = {"state": "missing", "message": "llama.cpp isn't installed yet."}
        else:
            self.engine = {"state": "ready", "version": "b12939", "backend": "cuda",
                           "path": "C:\\Users\\Jake\\AppData\\Local\\Oracle\\engine\\b12939-cuda\\llama-server.exe",
                           "updateAvailable": "b13020"}
            self._seed_models()
            self._seed_chats()
            self.current = "gemma-4-12b-it-Q4_K_M"
            self.models[self.current]["state"] = "loaded"

    # ---- seed data -------------------------------------------------------------------------

    def _model(self, mid_: str, name: str, quant: str, params: str, size_gb: float, *, vision: bool = False,
               fit: str = "gpu", fit_text: str = "Fits your GPU", source: str = "folder", usable: bool = True,
               problem: str = "", ctx: int = 131072, arch: str = "gemma3") -> None:
        self.models[mid_] = {
            "id": mid_, "name": name, "quant": quant, "params": params, "arch": arch,
            "sizeBytes": int(size_gb * GIB), "contextMax": ctx, "vision": vision, "source": source,
            "path": f"C:\\Users\\Jake\\Models\\{mid_}.gguf" if source == "folder" else "",
            "state": "unloaded", "progress": 0.0, "current": False, "settings": {}, "fit": fit,
            "fitText": fit_text, "usable": usable, "problem": problem,
        }

    def _seed_models(self) -> None:
        self._model("gemma-4-12b-it-Q4_K_M", "Gemma 4 12B", "Q4_K_M", "12B", 7.3, vision=True)
        self._model("qwen3.6-35b-a3b-UD-Q4_K_XL", "Qwen 3.6 35B A3B", "UD-Q4_K_XL", "35B-A3B", 20.6,
                    fit="partial", fit_text="Runs partly on CPU, still quick", source="cache", arch="qwen3moe")
        self._model("llama-3.3-8b-instruct-Q8_0", "Llama 3.3 8B Instruct", "Q8_0", "8B", 8.5, arch="llama")
        self._model("deepseek-r2-distill-qwen-32b-instruct-preview-Q5_K_M",
                    "DeepSeek R2 Distill Qwen 32B Instruct Preview (Long Name Edition)", "Q5_K_M", "32B", 21.7,
                    fit="partial", fit_text="Runs partly on CPU, slower", arch="qwen2")
        self._model("qwen3.8-235b-a22b-Q4_K_M", "Qwen 3.8 235B A22B", "Q4_K_M", "235B-A22B", 132.0,
                    fit="too-big", fit_text="Too big for this PC", arch="qwen3moe")
        self._model("phi-5-mini-Q4_K_M", "Phi 5 Mini", "Q4_K_M", "4B", 2.4, usable=False,
                    problem="The folder name contains ';' or '#', which llama.cpp can't read. Rename the folder.",
                    arch="phi3")

    def _seed_chats(self) -> None:
        def chat(title: str, ago: dt.timedelta, msgs: list[tuple[str, str, dict[str, Any]]], starred: bool = False) -> None:
            cid = uuid.uuid4().hex[:16]
            t0 = -ago - dt.timedelta(minutes=2 * len(msgs))
            messages = []
            for k, (role, content, extra) in enumerate(msgs):
                m = {"id": mid(), "role": role, "content": content, "createdAt": now_iso(t0 + dt.timedelta(minutes=2 * k))}
                m.update(extra)
                messages.append(m)
            self.chats[cid] = {"id": cid, "title": title, "systemPrompt": "", "createdAt": now_iso(t0),
                               "updatedAt": now_iso(-ago), "messages": messages, "generating": False,
                               "starred": starred}

        gemma = {"modelId": "gemma-4-12b-it-Q4_K_M", "modelName": "Gemma 4 12B"}
        qwen = {"modelId": "qwen3.6-35b-a3b-UD-Q4_K_XL", "modelName": "Qwen 3.6 35B A3B"}

        def stats(tokens: int, tps: float, thinking: int = 0) -> dict[str, Any]:
            s = {"promptTokens": 412, "completionTokens": tokens, "tokensPerSecond": tps,
                 "durationMs": int(tokens / tps * 1000)}
            if thinking:
                s["thinkingMs"] = thinking
            return {"stats": s}

        chat("Explain how transformers work", dt.timedelta(minutes=25), [
            ("user", "Can you explain how transformers work, in simple words?", {}),
            ("assistant", TRANSFORMERS_REPLY, {**gemma, **stats(214, 46.2)}),
            ("user", "Think about it again: what's the single most important idea?", {}),
            ("assistant", "**Attention.** It lets every word look at every other word, so the model understands "
                          "context instead of reading strictly left to right.",
             {**qwen, "reasoning": THINKING, **stats(48, 31.5, thinking=6200)}),
        ])
        chat("Plan a weekend in Lisbon", dt.timedelta(hours=3), [
            ("user", "Plan a relaxed weekend in Lisbon for two.", {}),
            ("assistant", "**Saturday:** Alfama in the morning, lunch at a tasca, sunset at Miradouro da Senhora do Monte.\n\n"
                          "**Sunday:** Belém, pastéis de nata, and a walk along the river to LX Factory.", {**gemma, **stats(96, 44.0)}),
        ])
        chat("Fix the bug in my Python script", dt.timedelta(days=1, hours=2), [
            ("user", "My total() function crashes with IndexError. Here's the loop:\n\nfor i in range(len(items) + 1):\n    result += items[i]['price']", {}),
            ("assistant", BUG_REPLY, {**gemma, **stats(156, 45.1)}),
        ], starred=True)
        chat("A really long title about organizing a home office with plants, good lighting and a standing desk on a budget",
             dt.timedelta(days=4), [
                 ("user", "How do I organize a small home office with plants and good light?", {}),
                 ("assistant", "Put the desk **beside** the window (not facing it) to avoid glare, add one tall plant "
                               "like a snake plant in the corner, and use a warm desk lamp for evenings.", {**gemma, **stats(61, 47.3)}),
             ])
        chat("Recipe ideas for dinner", dt.timedelta(days=12), [
            ("user", "Quick vegetarian dinner ideas?", {}),
            ("assistant", "- Chickpea curry with spinach\n- Mushroom risotto\n- Halloumi and vegetable traybake", {**gemma, **stats(40, 48.0)}),
        ])
        chat("Notes from the book club", dt.timedelta(days=48), [
            ("user", "Summarize our notes on *Klara and the Sun*.", {}),
            ("assistant", "The group agreed the book is about **love and replacement**, told through Klara's hopeful, "
                          "limited view of the world.", {**gemma, **stats(52, 45.5)}),
        ], starred=True)

    # ---- status ----------------------------------------------------------------------------

    def first_run(self) -> bool:
        return not (self.engine.get("state") == "ready" and self.models)

    def current_model_status(self) -> dict[str, Any]:
        m = self.models.get(self.current)
        if not m:
            return {}
        out = {"id": m["id"], "name": m["name"], "state": m["state"], "vision": m["vision"]}
        if m["state"] == "loading":
            out["progress"] = round(m["progress"], 3)
        if m["state"] == "failed":
            out["message"] = ("The model stopped while loading. It may need more memory than your PC has free. "
                              "Try a smaller model or see Settings → Logs.")
        return out

    def status(self) -> dict[str, Any]:
        return {
            "app": {"name": "Oracle", "version": VERSION, "os": "win32"},
            "engine": dict(self.engine),
            "server": {"state": "running" if self.engine.get("state") == "ready" else "stopped"},
            "model": self.current_model_status(),
            "downloads": [dict(d) for d in self.downloads.values()],
            "remote": dict(self.remote),
            "hardware": {"text": HW_TEXT},
            "firstRun": self.first_run(),
        }

    def emit(self) -> None:
        st = self.status()
        for q in list(self.status_subs):
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(st)

    def models_list(self) -> list[dict[str, Any]]:
        out = []
        for m in self.models.values():
            m = copy.deepcopy(m)
            m["current"] = m["id"] == self.current
            out.append(m)
        out.sort(key=lambda m: (not m["current"], m["name"].lower()))
        return out

    # ---- models ----------------------------------------------------------------------------

    async def load(self, model_id: str) -> None:
        for m in self.models.values():
            if m["state"] in ("loaded", "loading", "failed"):
                m["state"] = "unloaded"
                m["progress"] = 0.0
        self.current = model_id
        m = self.models[model_id]
        m["state"] = "loading"
        m["progress"] = 0.0
        self.emit()
        steps = 20
        for k in range(1, steps + 1):
            await asyncio.sleep(0.1)
            if self.current != model_id or m["state"] != "loading":
                return
            m["progress"] = k / steps
            if m["fit"] == "too-big" and m["progress"] >= 0.55:
                m["state"] = "failed"
                m["progress"] = 0.0
                self.emit()
                return
            self.emit()
        m["state"] = "loaded"
        m["progress"] = 1.0
        self.emit()

    async def download(self, entry: dict[str, Any]) -> None:
        d = {"id": entry["id"], "name": entry["name"], "done": 0, "total": entry["sizeBytes"], "state": "downloading"}
        self.downloads[entry["id"]] = d
        self.emit()
        for k in range(1, 41):
            await asyncio.sleep(0.12)
            if d["state"] != "downloading":
                return
            d["done"] = int(d["total"] * k / 40)
            self.emit()
        d["state"] = "done"
        rid = entry["id"]
        self._model(rid.split("/")[-1].replace(":", "-"), entry["name"], rid.split(":")[-1], entry["params"],
                    entry["sizeBytes"] / GIB, vision="vision" in entry["tags"], fit=entry["fit"],
                    fit_text=entry["fitText"].replace("Runs great on your GPU", "Fits your GPU"), source="cache")
        self.emit()
        await asyncio.sleep(3)
        self.downloads.pop(rid, None)
        self.emit()

    async def install_engine(self, backend: str) -> None:
        backend = "cuda" if backend in ("", "auto") else backend
        label = {"cuda": "CUDA", "vulkan": "Vulkan", "cpu": "CPU"}.get(backend, backend)
        self.engine = {"state": "installing", "progress": 0.0, "backend": backend,
                       "message": f"Downloading llama.cpp ({label} build)…"}
        self.emit()
        total = 235
        for k in range(1, 31):
            await asyncio.sleep(0.12)
            done = int(total * k / 30)
            self.engine["progress"] = k / 30 * 0.9
            self.engine["message"] = f"Downloading llama.cpp ({label} build) {done} / {total} MB"
            self.emit()
        self.engine["message"] = "Unpacking and checking llama.cpp…"
        self.engine["progress"] = 0.95
        self.emit()
        await asyncio.sleep(0.6)
        self.engine = {"state": "ready", "version": "b13020", "backend": backend,
                       "path": f"C:\\Users\\Jake\\AppData\\Local\\Oracle\\engine\\b13020-{backend}\\llama-server.exe"}
        self.emit()

    def catalog(self) -> list[dict[str, Any]]:
        installed_names = {m["name"] for m in self.models.values()}
        entries = [
            ("unsloth/gemma-4-12b-it-GGUF:Q4_K_M", "Gemma 4 12B", "Google's all-rounder. Fast, understands images, great for everyday questions.", 7.3, "12B", ["fast", "vision"], "gpu", "Runs great on your GPU"),
            ("unsloth/Qwen3.6-35B-A3B-GGUF:Q4_K_M", "Qwen 3.6 35B A3B", "Smart and quick. Strong at reasoning, writing and code.", 20.6, "35B-A3B", ["smart", "coding"], "partial", "Runs, partly on CPU"),
            ("unsloth/Qwen3.8-27B-GGUF:Q4_K_M", "Qwen 3.8 27B", "The most capable model that still runs at home. Thinks before answering.", 16.5, "27B", ["smart", "thinking"], "partial", "Runs, partly on CPU"),
            ("ggml-org/gpt-oss-20b-GGUF:MXFP4", "gpt-oss 20B", "OpenAI's open model. Good at step-by-step reasoning.", 11.3, "20B", ["thinking"], "gpu", "Runs great on your GPU"),
            ("unsloth/Phi-5-mini-GGUF:Q4_K_M", "Phi 5 Mini", "Small and very fast. Good for quick questions on any PC.", 2.4, "4B", ["small", "fast"], "gpu", "Runs great on your GPU"),
            ("unsloth/Qwen3.8-235B-A22B-GGUF:Q4_K_M", "Qwen 3.8 235B A22B", "Frontier-class model for workstations with lots of memory.", 132.0, "235B-A22B", ["smart"], "too-big", "Too big for this PC"),
        ]
        return [{"id": i, "name": n, "description": d, "sizeBytes": int(s * GIB), "params": p, "tags": t, "defaults": {},
                 "fit": f, "fitText": ft, "installed": n in installed_names} for (i, n, d, s, p, t, f, ft) in entries]

    # ---- chats -----------------------------------------------------------------------------

    def summaries(self) -> list[dict[str, Any]]:
        out = []
        for c in self.chats.values():
            preview = ""
            for m in reversed(c["messages"]):
                if m.get("content"):
                    preview = re.sub(r"\s+", " ", m["content"])[:120]
                    break
            out.append({"id": c["id"], "title": c["title"], "updatedAt": c["updatedAt"], "preview": preview,
                        "generating": c["id"] in self.tasks, "messages": len(c["messages"]), "starred": c["starred"]})
        out.sort(key=lambda s: s["updatedAt"], reverse=True)
        return out

    def chat_public(self, cid: str) -> dict[str, Any]:
        c = copy.deepcopy(self.chats[cid])
        c["generating"] = cid in self.tasks
        return c

    def publish(self, cid: str, event: dict[str, Any]) -> None:
        for q in list(self.chat_subs.get(cid, ())):
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(event)

    def start_reply(self, cid: str) -> str:
        c = self.chats[cid]
        cur = self.models.get(self.current, {})
        msg = {"id": mid(), "role": "assistant", "content": "", "reasoning": "", "modelId": self.current,
               "modelName": cur.get("name", ""), "createdAt": now_iso(), "pending": True}
        c["messages"].append(msg)
        c["updatedAt"] = now_iso()
        task = asyncio.ensure_future(self.generate(cid, msg))
        self.tasks[cid] = task
        task.add_done_callback(lambda _t: self.tasks.pop(cid, None) if self.tasks.get(cid) is _t else None)
        return msg["id"]

    async def generate(self, cid: str, msg: dict[str, Any]) -> None:
        c = self.chats[cid]
        prompt = next((m["content"] for m in reversed(c["messages"]) if m["role"] == "user"), "").lower()
        try:
            # The server waits for a loading model before replying.
            while self.models.get(self.current, {}).get("state") == "loading":  # noqa: ASYNC110
                await asyncio.sleep(0.1)
            cur = self.models.get(self.current)
            if not cur or cur["state"] != "loaded":
                raise RuntimeError("No model is ready. Pick a model from the model button in the message box, then try again.")
            msg["modelId"], msg["modelName"] = cur["id"], cur["name"]
            t0 = time.monotonic()
            thinking_ms = 0
            if "think" in prompt:
                for chunk in re.findall(r"\S+\s*", THINKING):
                    await asyncio.sleep(0.03)
                    msg["reasoning"] += chunk
                    self.publish(cid, {"type": "delta", "messageId": msg["id"], "reasoning": chunk})
                thinking_ms = int((time.monotonic() - t0) * 1000)
            if "fail" in prompt:
                text = "Let me look into that. The first step is to"
            elif "long" in prompt:
                text = LONG_REPLY
            elif re.search(r"\b(hi|hello|hey)\b", prompt):
                text = SHORT_REPLY
            else:
                text = RICH_REPLY
            delay = 0.06 if "long" in prompt else 0.018
            words = re.findall(r"\S+\s*|\n+", text)
            for k in range(0, len(words), 2):
                chunk = "".join(words[k:k + 2])
                await asyncio.sleep(delay)
                msg["content"] += chunk
                self.publish(cid, {"type": "delta", "messageId": msg["id"], "content": chunk})
            if "fail" in prompt:
                raise RuntimeError("The model stopped unexpectedly. Try again, or pick a smaller model.")
            dur = time.monotonic() - t0
            tokens = int(len(words) * 1.3)
            msg["stats"] = {"promptTokens": 380 + len(prompt) // 4, "completionTokens": tokens,
                            "tokensPerSecond": round(random.uniform(38, 48), 1), "durationMs": int(dur * 1000)}
            if thinking_ms:
                msg["stats"]["thinkingMs"] = thinking_ms
            msg["pending"] = False
            if not msg["reasoning"]:
                msg.pop("reasoning")
            c["updatedAt"] = now_iso()
            self.publish(cid, {"type": "done", "messageId": msg["id"], "message": copy.deepcopy(msg)})
        except asyncio.CancelledError:
            msg["pending"] = False
            msg["error"] = "Stopped"
            c["updatedAt"] = now_iso()
            self.publish(cid, {"type": "done", "messageId": msg["id"], "message": copy.deepcopy(msg)})
            raise
        except RuntimeError as e:
            msg["pending"] = False
            msg["error"] = str(e)
            c["updatedAt"] = now_iso()
            self.publish(cid, {"type": "error", "messageId": msg["id"], "error": str(e), "message": copy.deepcopy(msg)})


# ---------------------------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------------------------


def err(message: str, status: int = 400) -> web.Response:
    return web.json_response({"error": message}, status=status)


def create_app(fake: Fake) -> web.Application:
    routes = web.RouteTableDef()

    def device_for(request: web.Request) -> dict[str, Any] | None:
        tok = request.cookies.get("oracle_token") or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        dev_id = fake.tokens.get(tok)
        return next((d for d in fake.devices if d["id"] == dev_id), None)

    @web.middleware
    async def middleware(request: web.Request, handler):
        path = request.path
        public = (not path.startswith("/api/") and not path.startswith("/v1/")) or path in ("/api/ping", "/api/auth", "/api/pair")
        if fake.unauth and not public and path.startswith(("/api/", "/v1/")) and not device_for(request):
            return err("pairing required", 401)
        resp = await handler(request)
        resp.headers.setdefault("Content-Security-Policy", CSP)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        return resp

    async def body(request: web.Request) -> dict[str, Any]:
        try:
            data = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    # ---- auth ------------------------------------------------------------------------------

    @routes.get("/api/ping")
    async def ping(_r):
        return web.json_response({"app": "oracle", "version": VERSION})

    @routes.get("/api/auth")
    async def auth(request):
        dev = device_for(request)
        if not fake.unauth:
            return web.json_response({"authenticated": True, "local": True, "pairingRequired": False})
        out = {"authenticated": dev is not None, "local": False, "pairingRequired": dev is None}
        if dev:
            out["device"] = {**dev, "current": True}
        return web.json_response(out)

    @routes.post("/api/pair")
    async def pair(request):
        data = await body(request)
        code = re.sub(r"[\s-]", "", str(data.get("code", ""))).upper()
        await asyncio.sleep(0.35)
        if code not in fake.pair_codes or fake.pair_codes[code] < time.time():
            return err("That code didn't work or has expired. Make a new one on your PC in Settings → Connect iPhone.")
        dev = {"id": "dev" + secrets.token_hex(3), "name": str(data.get("name") or "Browser")[:60],
               "kind": data.get("kind") if data.get("kind") in ("browser", "app") else "browser",
               "createdAt": now_iso(), "lastSeen": now_iso(), "lastIp": "100.101.12.7"}
        fake.devices.append(dev)
        token = secrets.token_urlsafe(32)
        fake.tokens[token] = dev["id"]
        resp = web.json_response({"token": token, "device": {**dev, "current": True}})
        resp.set_cookie("oracle_token", token, httponly=True, samesite="Strict", max_age=10 * 365 * 86400, path="/")
        return resp

    @routes.post("/api/logout")
    async def logout(request):
        dev = device_for(request)
        if dev:
            fake.devices.remove(dev)
        resp = web.json_response({})
        resp.del_cookie("oracle_token", path="/")
        return resp

    @routes.get("/api/devices")
    async def devices(request):
        me = device_for(request)
        return web.json_response([{**d, "current": me is not None and d["id"] == me["id"]} for d in fake.devices])

    @routes.patch("/api/devices")
    async def rename_device(request):
        data = await body(request)
        for d in fake.devices:
            if d["id"] == request.query.get("id"):
                d["name"] = str(data.get("name", d["name"]))[:60] or d["name"]
                return web.json_response(d)
        return err("Not found.", 404)

    @routes.delete("/api/devices")
    async def delete_device(request):
        fake.devices = [d for d in fake.devices if d["id"] != request.query.get("id")]
        return web.json_response({})

    @routes.post("/api/devices/pair-code")
    async def pair_code(request):
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        raw = "".join(random.choice(alphabet) for _ in range(8))
        fake.pair_codes[raw] = time.time() + 600
        code = f"{raw[:4]}-{raw[4:]}"
        base = fake.remote.get("url") or f"http://{request.host}"
        url = f"{base}/#pair={code}"
        qr = segno.make(url, error="m").png_data_uri(scale=8, border=2)
        return web.json_response({"code": code, "expiresAt": now_iso(dt.timedelta(minutes=10)), "url": url, "qr": qr,
                                  "serverUrl": base})

    # ---- status ----------------------------------------------------------------------------

    @routes.get("/api/status")
    async def status(_r):
        return web.json_response(fake.status())

    @routes.get("/api/events")
    async def events(request):
        if time.time() < fake.events_blocked_until:
            return err("Oracle is restarting.", 503)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
                                           "X-Accel-Buffering": "no"})
        await resp.prepare(request)
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        fake.status_subs.add(q)
        try:
            await resp.write(f"event: status\ndata: {json.dumps(fake.status())}\n\n".encode())
            while True:
                try:
                    st = await asyncio.wait_for(q.get(), 20)
                except asyncio.TimeoutError:
                    await resp.write(b": ping\n\n")
                    continue
                if st is None:
                    break
                await resp.write(f"event: status\ndata: {json.dumps(st)}\n\n".encode())
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            fake.status_subs.discard(q)
        return resp

    @routes.post("/__preview/drop-events")
    async def drop_events(request):
        fake.events_blocked_until = time.time() + float(request.query.get("seconds", "3"))
        for q in list(fake.status_subs):
            q.put_nowait(None)
        return web.json_response({})

    @routes.get("/api/hardware")
    async def hardware(_r):
        return web.json_response({
            "os": "Windows 11 Pro (24H2)", "cpu": "AMD Ryzen 7 7800X3D 8-Core Processor", "cores": 8, "threads": 16,
            "ramBytes": 32 * GIB, "ramFreeBytes": 19 * GIB,
            "gpus": [{"name": "NVIDIA GeForce RTX 4070", "vendor": "nvidia", "vramBytes": 12 * GIB, "freeBytes": 11 * GIB,
                      "driver": "581.29", "cuda": "13.0", "computeCap": "8.9", "integrated": False}],
            "recommendedBackend": "cuda", "detectedAt": now_iso()})

    @routes.get("/api/logs")
    async def logs(request):
        src = request.query.get("source", "server")
        t = dt.datetime.now()
        lines = []
        for k in range(60):
            ts = (t - dt.timedelta(seconds=(60 - k) * 7)).strftime("%H:%M:%S")
            if src == "server":
                msg = random.choice([
                    "srv  log_server_r: request: POST /v1/chat/completions 127.0.0.1 200",
                    "slot launch_slot_: id  0 | task 812 | processing task",
                    "slot update_slots: id  0 | task 812 | prompt processing progress, n_past = 412, progress = 1.000000",
                    "slot      release: id  0 | task 812 | stop processing: n_past = 640, truncated = 0",
                    "srv  update_slots: all slots are idle",
                    "load_tensors: offloaded 49/49 layers to GPU",
                    "llama_context: n_ctx = 16384, n_batch = 2048",
                ])
            else:
                msg = random.choice([
                    "INFO oracle.gateway: GET /api/events 200",
                    "INFO oracle.app: model gemma-4-12b-it-Q4_K_M loaded in 2.1 s",
                    "INFO oracle.remote: tailscale status: running, https available",
                    "INFO oracle.chats: reply finished (214 tokens, 46.2 tok/s)",
                ])
            lines.append(f"{ts} {msg}")
        return web.Response(text="\n".join(lines) + "\n", content_type="text/plain")

    # ---- models ----------------------------------------------------------------------------

    @routes.get("/api/models")
    async def models(_r):
        return web.json_response({"current": fake.current, "models": fake.models_list()})

    @routes.post("/api/models/select")
    async def select(request):
        model_id = str((await body(request)).get("id", ""))
        m = fake.models.get(model_id)
        if not m:
            return err("That model isn't on this PC anymore.", 404)
        if not m["usable"]:
            return err(m["problem"])
        asyncio.ensure_future(fake.load(model_id))
        return web.json_response({}, status=202)

    @routes.post("/api/models/unload")
    async def unload(_r):
        m = fake.models.get(fake.current)
        if m:
            m["state"] = "unloaded"
            m["progress"] = 0.0
        fake.emit()
        return web.json_response({}, status=202)

    @routes.post("/api/models/settings")
    async def model_settings(request):
        data = await body(request)
        m = fake.models.get(str(data.get("id", "")))
        if not m:
            return err("Not found.", 404)
        m["settings"] = dict(data.get("settings") or {})
        if m["state"] == "loaded":
            asyncio.ensure_future(fake.load(m["id"]))
        out = copy.deepcopy(m)
        out["current"] = m["id"] == fake.current
        return web.json_response(out)

    @routes.post("/api/models/rescan")
    async def rescan(_r):
        return web.json_response({}, status=202)

    @routes.get("/api/catalog")
    async def catalog(_r):
        return web.json_response(fake.catalog())

    @routes.post("/api/models/download")
    async def download(request):
        rid = str((await body(request)).get("id", "")).strip()
        entry = next((e for e in fake.catalog() if e["id"] == rid), None)
        if entry is None:
            if not re.fullmatch(r"[\w.-]+/[\w.-]+(:[\w.-]+)?", rid):
                return err("That doesn't look like a Hugging Face model. Use the form user/repo:QUANT.")
            name = rid.split("/")[-1].split(":")[0].replace("-GGUF", "").replace("-", " ")
            entry = {"id": rid, "name": name, "sizeBytes": int(4.1 * GIB), "params": "", "tags": [], "fit": "gpu",
                     "fitText": "Runs great on your GPU"}
        if rid in fake.downloads and fake.downloads[rid]["state"] == "downloading":
            return err("That model is already downloading.", 409)
        asyncio.ensure_future(fake.download(entry))
        return web.json_response({}, status=202)

    @routes.post("/api/models/download/cancel")
    async def cancel_download(request):
        rid = str((await body(request)).get("id", ""))
        d = fake.downloads.pop(rid, None)
        if d:
            d["state"] = "cancelled"
        fake.emit()
        return web.json_response({})

    @routes.delete("/api/models")
    async def delete_model(request):
        model_id = request.query.get("id", "")
        m = fake.models.get(model_id)
        if not m:
            return err("Not found.", 404)
        if m["source"] != "cache":
            return err("Oracle only deletes models it downloaded. Delete your own files in File Explorer.")
        del fake.models[model_id]
        if fake.current == model_id:
            fake.current = ""
        fake.emit()
        return web.json_response({})

    # ---- chats -----------------------------------------------------------------------------

    def get_chat(request) -> dict[str, Any] | None:
        return fake.chats.get(request.match_info["id"])

    @routes.get("/api/chats")
    async def chats(_r):
        return web.json_response(fake.summaries())

    @routes.post("/api/chats")
    async def create_chat(request):
        data = await body(request)
        cid = uuid.uuid4().hex[:16]
        fake.chats[cid] = {"id": cid, "title": str(data.get("title", "")), "systemPrompt": str(data.get("systemPrompt", "")),
                           "createdAt": now_iso(), "updatedAt": now_iso(), "messages": [], "generating": False,
                           "starred": False}
        return web.json_response(fake.chat_public(cid))

    @routes.get("/api/chats/{id}")
    async def chat_get(request):
        c = get_chat(request)
        return web.json_response(fake.chat_public(c["id"])) if c else err("This chat was deleted.", 404)

    @routes.patch("/api/chats/{id}")
    async def chat_patch(request):
        c = get_chat(request)
        if not c:
            return err("This chat was deleted.", 404)
        data = await body(request)
        if "title" in data:
            c["title"] = str(data["title"]).strip()[:200]
        if "systemPrompt" in data:
            c["systemPrompt"] = str(data["systemPrompt"])
        if "starred" in data:
            c["starred"] = bool(data["starred"])
        return web.json_response(fake.chat_public(c["id"]))

    @routes.delete("/api/chats/{id}")
    async def chat_delete(request):
        c = get_chat(request)
        if c:
            t = fake.tasks.get(c["id"])
            if t:
                t.cancel()
            del fake.chats[c["id"]]
        return web.json_response({})

    @routes.post("/api/chats/{id}/send")
    async def chat_send(request):
        c = get_chat(request)
        if not c:
            return err("This chat was deleted.", 404)
        if c["id"] in fake.tasks:
            return err("Oracle is still writing a reply in this chat.", 409)
        data = await body(request)
        content = str(data.get("content", ""))
        images = [i for i in (data.get("images") or []) if isinstance(i, str) and i.startswith("data:image/")]
        if not content.strip() and not images:
            return err("Type a message first.")
        if images and not fake.models.get(fake.current, {}).get("vision"):
            return err("This model can't see images. Pick a model that supports images.")
        msg = {"id": mid(), "role": "user", "content": content, "createdAt": now_iso()}
        if images:
            msg["images"] = images[:8]
        c["messages"].append(msg)
        if not c["title"]:
            first = (content.strip().splitlines() or ["Image"])[0]
            c["title"] = first if len(first) <= 60 else first[:60].rsplit(" ", 1)[0] + "…"
        aid = fake.start_reply(c["id"])
        return web.json_response({"message": msg, "assistantId": aid})

    @routes.post("/api/chats/{id}/regenerate")
    async def chat_regenerate(request):
        c = get_chat(request)
        if not c:
            return err("This chat was deleted.", 404)
        if c["id"] in fake.tasks:
            return err("Oracle is still writing a reply in this chat.", 409)
        if c["messages"] and c["messages"][-1]["role"] == "assistant":
            c["messages"].pop()
        return web.json_response({"assistantId": fake.start_reply(c["id"])})

    @routes.post("/api/chats/{id}/stop")
    async def chat_stop(request):
        c = get_chat(request)
        if c and c["id"] in fake.tasks:
            fake.tasks[c["id"]].cancel()
        return web.json_response({})

    @routes.get("/api/chats/{id}/stream")
    async def chat_stream(request):
        c = get_chat(request)
        if not c:
            return err("This chat was deleted.", 404)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
                                           "X-Accel-Buffering": "no"})
        await resp.prepare(request)

        async def send(ev: dict[str, Any]) -> None:
            await resp.write(f"data: {json.dumps(ev)}\n\n".encode())

        cid = c["id"]
        if cid not in fake.tasks:
            await send({"type": "idle"})
            return resp
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        fake.chat_subs.setdefault(cid, set()).add(q)
        try:
            pending = next((m for m in reversed(c["messages"]) if m.get("pending")), None)
            if pending:
                await send({"type": "snapshot", "messageId": pending["id"], "message": copy.deepcopy(pending)})
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), 20)
                except asyncio.TimeoutError:
                    await resp.write(b": ping\n\n")
                    continue
                await send(ev)
                if ev["type"] in ("done", "error"):
                    break
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            fake.chat_subs.get(cid, set()).discard(q)
        return resp

    # ---- settings, engine, remote ----------------------------------------------------------

    @routes.get("/api/settings")
    async def settings_get(_r):
        return web.json_response(fake.settings)

    @routes.put("/api/settings")
    async def settings_put(request):
        data = await body(request)
        for k, v in data.items():
            if k in fake.settings:
                fake.settings[k] = v
        return web.json_response(fake.settings)

    @routes.get("/api/engine")
    async def engine(_r):
        st = dict(fake.engine)
        ready = st.get("state") == "ready"
        return web.json_response({
            "status": st, "latest": "b13020", "backends": ["cuda", "vulkan", "cpu"],
            "installed": [f"{st.get('version')}-{st.get('backend')}"] if ready else [],
            "devices": ["CUDA0: NVIDIA GeForce RTX 4070 (12281 MiB, 11034 MiB free)"] if ready else [],
            "vcRuntimeOk": True})

    @routes.post("/api/engine/install")
    async def engine_install(request):
        if fake.engine.get("state") == "installing":
            return err("llama.cpp is already being installed.", 409)
        backend = str((await body(request)).get("backend", "auto"))
        asyncio.ensure_future(fake.install_engine(backend))
        return web.json_response({}, status=202)

    @routes.post("/api/server/restart")
    async def server_restart(_r):
        return web.json_response({}, status=202)

    @routes.get("/api/remote")
    async def remote_get(_r):
        return web.json_response(fake.remote)

    @routes.post("/api/remote")
    async def remote_set(request):
        mode = str((await body(request)).get("mode", "off"))
        fake.settings["remoteMode"] = mode
        if mode == "tailscale":
            fake.remote = {"mode": "tailscale", "state": "starting", "message": "Turning on Tailscale access…"}
            fake.emit()
            await asyncio.sleep(0.8)
            fake.remote_tries += 1
            if fake.remote_tries == 1:
                fake.remote = {"mode": "tailscale", "state": "needs-https",
                               "message": "Turn on HTTPS for your Tailscale network, then come back here.",
                               "actionUrl": "https://login.tailscale.com/admin/dns"}
            else:
                fake.remote = {"mode": "tailscale", "state": "on", "url": "https://jake-pc.tail1234.ts.net",
                               "message": "Your iPhone can reach Oracle from anywhere through Tailscale."}
        elif mode == "lan":
            fake.remote = {"mode": "lan", "state": "on", "url": "http://192.168.1.20:8484",
                           "message": "Devices on your home Wi-Fi can reach Oracle. It won't work away from home."}
        else:
            fake.remote = {"mode": "off", "state": "off", "message": "Only this PC can use Oracle."}
        fake.emit()
        return web.json_response(fake.remote)

    @routes.route("*", "/v1/{tail:.*}")
    async def v1(_r):
        return err("The OpenAI-compatible API isn't available in the UI preview.", 503)

    # ---- static ----------------------------------------------------------------------------

    def static_file(path: Path) -> web.StreamResponse:
        resp = web.FileResponse(path)
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @routes.get("/{tail:.*}")
    async def static(request):
        rel = request.match_info["tail"]
        if rel.startswith("api/"):
            return err("Not found.", 404)
        target = (WEB_DIR / rel).resolve() if rel else WEB_DIR / "index.html"
        if WEB_DIR.resolve() not in target.parents and target != WEB_DIR / "index.html":
            return err("Not found.", 404)
        if target.is_file():
            return static_file(target)
        if rel.startswith(("assets/", "icons/")):
            return err("Not found.", 404)
        return static_file(WEB_DIR / "index.html")

    app = web.Application(middlewares=[middleware], client_max_size=64 * 1024**2)
    app.add_routes(routes)
    return app


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=8484)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--first-run", action="store_true", help="start like a fresh install")
    ap.add_argument("--unauth", action="store_true", help="require pairing (code ABCD-EFGH works)")
    args = ap.parse_args()
    fake = Fake(first_run=args.first_run, unauth=args.unauth)
    print(f"Oracle UI preview on http://{args.host}:{args.port}/" + ("  (pairing code ABCD-EFGH)" if args.unauth else ""),
          flush=True)
    web.run_app(create_app(fake), host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
