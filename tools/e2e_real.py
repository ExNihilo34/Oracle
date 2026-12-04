"""End-to-end test of Oracle against a REAL llama.cpp build and a real (tiny) model.

Runs on the Windows CI runner (it also works on Linux/macOS where llama.cpp
publishes builds). Only the standard library is used, so it tests Oracle from
the outside exactly as the web app and the iPhone app talk to it.

    python tools/e2e_real.py [--backend cpu] [--model user/repo:QUANT] [--exe dist/Oracle/Oracle.exe]

Steps:
 1. start Oracle headless in a fresh data folder on a free port (ORACLE_GITHUB_TOKEN, if set, is
    passed on to it)
 2. install llama.cpp through the API and wait until the engine is ready (if GitHub's API
    rate limit stops it, wait for the limit to reset and try once more; set
    ORACLE_GITHUB_TOKEN so Oracle's release lookup is authenticated, as CI does)
 3. download a tiny model through the API (first candidate that exists)
 4. select it, chat with it over the streaming API, check the reply
 5. check the OpenAI-compatible passthrough (/v1/models, /v1/chat/completions) the way another
    program on this PC uses it: no Origin header, no key
 6. check that a request that looks remote is refused without pairing (401) and that a foreign
    Host header is refused (403, DNS-rebinding protection)
 7. create an API key the way Settings → Connect iPhone → "Create an API key" does, check that
    it works for /v1 (and GET /api/models) but not for the rest of /api, then sign it out
 8. restart Oracle and time "launch → first word of a reply" (the 60-second promise)

Prints a JSON summary and exits non-zero on failure.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional
from collections.abc import Mapping

ROOT = Path(__file__).resolve().parent.parent
TINY_MODELS = [
    "unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M",
    "Qwen/Qwen2.5-0.5B-Instruct-GGUF:Q4_K_M",
    "bartowski/SmolLM2-360M-Instruct-GGUF:Q4_K_M",
    "bartowski/SmolLM2-135M-Instruct-GGUF:Q4_K_M",
]
STARTUP_BUDGET_S = 60.0
GITHUB_API = "https://api.github.com"
TOKEN_ENV = "ORACLE_GITHUB_TOKEN"  # CI: Oracle's release lookup authenticates with it
RATE_LIMIT_MAX_WAIT_S = 20 * 60  # longest wait for GitHub's API limit to reset (then fail)
RATE_LIMIT_FALLBACK_WAIT_S = 60.0  # when GitHub doesn't say when (secondary limits)
# Any of the proxy headers makes a request "not from this PC" (tailscale serve adds this one).
REMOTE_LOOKING = {"X-Forwarded-For": "100.101.102.103"}


class Fail(Exception):
    pass


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Client:
    """Talks to Oracle as the PC's own browser would (local trust + same-origin Origin header).

    ``origin=False``: like another program on the PC (an OpenAI-compatible app or a script),
    which sends no Origin header. ``token``: sent as ``Authorization: Bearer`` (an API key)."""

    def __init__(self, port: int, *, origin: bool = True, token: Optional[str] = None):
        self.base = f"http://127.0.0.1:{port}"
        self.origin = origin
        self.token = token

    def headers(self, extra: Optional[Mapping[str, str]] = None) -> dict[str, str]:
        h = {"Accept": "application/json"}
        if self.origin:
            h["Origin"] = self.base
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        h.update(extra or {})
        return h

    def req(self, method: str, path: str, body: Any = None, headers: Optional[dict] = None,
            timeout: float = 30) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        h = self.headers()
        if data is not None:
            h["Content-Type"] = "application/json"  # Oracle refuses changes without it (415)
        h.update(headers or {})
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                raw = resp.read()
                code = resp.status
        except urllib.error.HTTPError as e:
            raw, code = e.read(), e.code
        try:
            return code, json.loads(raw.decode() or "null")
        except ValueError:
            return code, raw.decode(errors="replace")

    def ok(self, method: str, path: str, body: Any = None, timeout: float = 30,
           headers: Optional[dict] = None) -> Any:
        code, out = self.req(method, path, body, headers=headers, timeout=timeout)
        if code >= 300:
            raise Fail(f"{method} {path} -> {code}: {out}")
        return out

    def stream(self, path: str, timeout: float = 600):
        """Yield parsed SSE `data:` payloads."""
        r = urllib.request.Request(self.base + path, headers=self.headers({"Accept": "text/event-stream"}))
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line.startswith("data:"):
                    payload = line[5:].strip()
                    try:
                        yield json.loads(payload)
                    except ValueError:
                        continue


def wait_until(fn, timeout: float, what: str, interval: float = 1.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = fn()
            if last:
                return last
        except (OSError, Fail) as exc:
            last = exc
        time.sleep(interval)
    raise Fail(f"timed out after {timeout:.0f}s waiting for {what} (last: {last!r})")


def oracle_env(base: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    """The environment Oracle is started with: this script's own, with ORACLE_GITHUB_TOKEN
    passed on (trimmed) when it is set, so Oracle's llama.cpp release lookup authenticates to
    GitHub's API. A blank value is left out."""
    env = dict(os.environ if base is None else base)
    token = env.pop(TOKEN_ENV, "").strip()
    if token:
        env[TOKEN_ENV] = token
    return env


def start_oracle(exe: Optional[str], home: Path, port: int) -> subprocess.Popen:
    if exe:
        cmd = [exe]
    else:
        cmd = [sys.executable, "-m", "oracle"]
    cmd += ["--headless", "--no-window", "--home", str(home), "--port", str(port), "--verbose"]
    log = open(home / "e2e-oracle-stdout.log", "ab")  # noqa: SIM115
    kw: dict[str, Any] = {"cwd": str(ROOT), "stdout": log, "stderr": subprocess.STDOUT, "env": oracle_env()}
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen(cmd, **kw)


def stop_oracle(p: subprocess.Popen) -> None:
    if p.poll() is not None:
        return
    p.terminate()
    try:
        p.wait(20)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait(10)


def hf_exists(model_id: str) -> bool:
    repo = model_id.split(":")[0]
    try:
        with urllib.request.urlopen(f"https://huggingface.co/api/models/{repo}/tree/main", timeout=20) as r:
            files = json.loads(r.read())
    except (OSError, ValueError):
        return False
    quant = model_id.split(":")[1].lower() if ":" in model_id else ""
    return any(f.get("path", "").lower().endswith(".gguf") and quant in f.get("path", "").lower()
               and "mmproj" not in f.get("path", "").lower() for f in files)


def github_rate_limit_wait(token: str = "", opener=urllib.request.urlopen,
                           now=time.time) -> Optional[float]:
    """Seconds until GitHub's core API limit resets, if it is used up right now; else None.

    Checks the token's limit (what Oracle uses when ORACLE_GITHUB_TOKEN is set) and this
    machine's unauthenticated one. GET /rate_limit itself doesn't count against the limit."""
    waits: list[float] = []
    for auth in ([token, ""] if token else [""]):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "oracle-e2e"}
        if auth:
            headers["Authorization"] = f"Bearer {auth}"
        try:
            with opener(urllib.request.Request(f"{GITHUB_API}/rate_limit", headers=headers), timeout=20) as r:
                core = json.loads(r.read())["resources"]["core"]
            if int(core["remaining"]) <= 0:
                waits.append(max(0.0, float(core["reset"]) - now()))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return min(waits) if waits else None


def _rate_limited(message: str) -> bool:
    """Oracle's plain-English install error says GitHub's request limit was reached."""
    low = (message or "").lower()
    return "github" in low and "limit" in low


def install_engine(c: Client, backend: str, *, rate_limit_wait=None, sleep=time.sleep,
                   timeout: float = 900, interval: float = 2) -> dict:
    """POST /api/engine/install and wait until the engine is ready. If the install fails because
    GitHub's API rate limit was reached (shared CI runner IPs), wait for the limit to reset (at
    most RATE_LIMIT_MAX_WAIT_S) and try once more. Returns the final /api/status."""
    if rate_limit_wait is None:
        rate_limit_wait = lambda: github_rate_limit_wait(os.environ.get(TOKEN_ENV, "").strip())  # noqa: E731
    for attempt in (1, 2):
        c.ok("POST", "/api/engine/install", {"backend": backend})
        st = wait_until(lambda: (s := c.ok("GET", "/api/status"))["engine"].get("state") in ("ready", "error")
                        and s, timeout, "llama.cpp to install", interval)
        if st["engine"]["state"] == "ready":
            return st
        message = st["engine"].get("message") or ""
        if attempt == 2 or not _rate_limited(message):
            break
        wait = rate_limit_wait()
        wait = RATE_LIMIT_FALLBACK_WAIT_S if wait is None else wait
        if wait > RATE_LIMIT_MAX_WAIT_S:
            raise Fail(f"engine install failed: {message} (GitHub's limit resets in {wait / 60:.0f} min, "
                       f"longer than the {RATE_LIMIT_MAX_WAIT_S / 60:.0f} min this test waits)")
        print(f"[e2e] GitHub's API rate limit was reached; retrying in {wait + 5:.0f} s", flush=True)
        sleep(wait + 5)
    raise Fail(f"engine install failed: {message}")


def chat_once(c: Client, prompt: str, t0: Optional[float] = None) -> dict:
    chat = c.ok("POST", "/api/chats", {"title": "", "systemPrompt": ""})
    sent = c.ok("POST", f"/api/chats/{chat['id']}/send", {"content": prompt}, timeout=60)
    assistant_id = sent["assistantId"]
    first_token_at = None
    text = ""
    seen: dict = {}
    reasoning_chars = 0
    started = time.monotonic()
    for ev in c.stream(f"/api/chats/{chat['id']}/stream"):
        t = ev.get("type")
        seen[t] = seen.get(t, 0) + 1
        reasoning_chars += len(ev.get("reasoning") or "") if t == "delta" else 0
        if t == "delta":
            if ev.get("content") and first_token_at is None:
                first_token_at = time.monotonic()
            text += ev.get("content", "")
        elif t == "snapshot" and ev.get("message", {}).get("id") == assistant_id:
            text = ev["message"].get("content", "") or text
        elif t == "done":
            text = ev.get("message", {}).get("content", text)
            if first_token_at is None and text:
                first_token_at = time.monotonic()
            break
        elif t == "error":
            raise Fail(f"chat error: {ev.get('error')}")
    if not text.strip():
        detail = {"events": seen, "reasoningChars": reasoning_chars,
                  "seconds": round(time.monotonic() - started, 1)}
        try:
            saved = c.ok("GET", f"/api/chats/{chat['id']}")["messages"][-1]
            detail["saved"] = {k: (v if k != "reasoning" else f"{len(v)} chars, ends: {v[-300:]!r}")
                               for k, v in saved.items() if k not in ("content", "id")}
        except (OSError, Fail, KeyError, IndexError, TypeError) as exc:
            detail["saved"] = repr(exc)
        raise Fail(f"the model replied with nothing: {json.dumps(detail)[:3000]}")
    return {"reply": text[:200], "firstTokenS": None if t0 is None or first_token_at is None
            else round(first_token_at - t0, 2), "chatId": chat["id"]}


def _expect(code: int, allowed: tuple[int, ...], what: str) -> None:
    if code not in allowed:
        raise Fail(f"{what} got {code} instead of {' or '.join(map(str, allowed))}")


def check_openai(c: Client, headers: Optional[dict] = None, max_tokens: int = 16) -> None:
    """GET /v1/models and a short POST /v1/chat/completions must both work for ``c``."""
    v1 = c.ok("GET", "/v1/models", headers=headers)
    if not isinstance(v1, dict) or not v1.get("data"):
        raise Fail(f"/v1/models returned no models: {v1}")
    comp = c.ok("POST", "/v1/chat/completions", {
        "model": "anything", "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": "Say hi."}]}, timeout=120, headers=headers)
    if not isinstance(comp, dict) or not comp.get("choices"):
        raise Fail(f"/v1/chat/completions returned no choices: {comp}")


def check_remote_refused(c: Client, port: int) -> None:
    """A request with a proxy header (as through tailscale serve) is not "this PC": it needs
    pairing (401). A Host that names Oracle's port under another name is refused (403: DNS
    rebinding protection; older versions answered 401)."""
    code, _ = c.req("GET", "/api/status", headers=REMOTE_LOOKING)
    _expect(code, (401,), "a forwarded (remote) request")
    code, _ = c.req("GET", "/v1/models", headers=REMOTE_LOOKING)
    _expect(code, (401,), "a forwarded (remote) request to /v1 without a key")
    code, _ = c.req("GET", "/api/status", headers={"Host": f"evil.example:{port}"})
    _expect(code, (401, 403), "a request with a foreign Host header")


def check_api_key(c: Client, port: int, max_tokens: int = 16) -> dict:
    """Create an API key the way Settings → Connect iPhone → "Create an API key" does (an
    API-only pairing code from the PC, redeemed at once), then check what it may use: /v1,
    GET /api/models and POST /api/logout; the rest of /api is refused (403). Its requests look
    remote, so local trust can't stand in for the key. Signs the key out at the end and checks
    that it stops working. Returns the key's device entry."""
    code = c.ok("POST", "/api/devices/pair-code", {"kind": "api"})
    paired = c.ok("POST", "/api/pair", {"code": code["code"], "name": "e2e API key", "kind": "api"})
    token, device = paired.get("token"), paired.get("device") or {}
    if not token or device.get("kind") != "api":
        raise Fail(f"/api/pair didn't make an API key: {device}")
    key = Client(port, origin=False, token=token)  # another app: no Origin header, Bearer key
    check_openai(key, REMOTE_LOOKING, max_tokens)
    models = key.ok("GET", "/api/models", headers=REMOTE_LOOKING)
    if not isinstance(models, dict) or "models" not in models:
        raise Fail(f"GET /api/models with an API key returned {models}")
    for method, path, body in (("GET", "/api/status", None), ("GET", "/api/chats", None),
                               ("POST", "/api/chats", {"title": "", "systemPrompt": ""})):
        status, _ = key.req(method, path, body, headers=REMOTE_LOOKING)
        _expect(status, (403,), f"{method} {path} with an API key")
    if not any(d.get("id") == device.get("id") for d in c.ok("GET", "/api/devices")):
        raise Fail("the new API key isn't in the list of paired devices")
    key.ok("POST", "/api/logout", {}, headers=REMOTE_LOOKING)
    status, _ = key.req("GET", "/v1/models", headers=REMOTE_LOOKING)
    _expect(status, (401,), "a signed-out API key")
    if any(d.get("id") == device.get("id") for d in c.ok("GET", "/api/devices")):
        raise Fail("a signed-out API key is still in the list of paired devices")
    return device


def run(args: argparse.Namespace) -> dict:
    summary: dict[str, Any] = {"steps": []}
    home = Path(tempfile.mkdtemp(prefix="oracle-e2e-"))
    port = free_port()
    c = Client(port)
    proc = start_oracle(args.exe, home, port)
    summary["home"] = str(home)

    def step(name: str, **info: Any) -> None:
        summary["steps"].append({"step": name, **info})
        print(f"[e2e] {name} {json.dumps(info) if info else ''}", flush=True)

    try:
        t = time.monotonic()
        wait_until(lambda: c.ok("GET", "/api/ping"), 60, "Oracle to answer")
        step("gateway up", seconds=round(time.monotonic() - t, 2))
        st = c.ok("GET", "/api/status")
        if not st.get("firstRun"):
            raise Fail("a fresh data folder should start in first-run mode")

        # 2. engine
        t = time.monotonic()
        st = install_engine(c, args.backend)
        step("engine installed", seconds=round(time.monotonic() - t, 1), version=st["engine"].get("version"),
             backend=st["engine"].get("backend"))
        wait_until(lambda: c.ok("GET", "/api/status")["server"].get("state") == "running", 120, "llama-server")
        step("server running")

        # 3. model
        candidates = [args.model] if args.model else TINY_MODELS
        model_id = next((m for m in candidates if hf_exists(m)), None) or candidates[-1]
        t = time.monotonic()
        c.ok("POST", "/api/models/download", {"id": model_id})

        def downloaded():
            s = c.ok("GET", "/api/status")
            for d in s.get("downloads", []):
                if d.get("state") == "failed":
                    raise Fail(f"download failed: {d.get('error')}")
            models = c.ok("GET", "/api/models")["models"]
            repo = model_id.split(":")[0].split("/")[-1].lower()
            return next((m for m in models if repo in m["id"].lower() and m.get("usable", True)), None)

        model = wait_until(downloaded, 1200, "the model download", 3)
        step("model downloaded", id=model["id"], seconds=round(time.monotonic() - t, 1))

        # 4. select + chat. Thinking is turned off for the test model (also exercising per-model
        # settings): tiny thinking models such as Qwen 3.5 0.8B can think in circles until the
        # context is full and never answer, which would only test the model, not Oracle.
        c.ok("POST", "/api/models/settings", {"id": model["id"], "settings": {"thinking": "off"}})
        t = time.monotonic()
        c.ok("POST", "/api/models/select", {"id": model["id"]})
        wait_until(lambda: c.ok("GET", "/api/status")["model"].get("state") == "loaded", 300, "the model to load")
        step("model loaded", seconds=round(time.monotonic() - t, 1))
        res = chat_once(c, "Reply with one short sentence: what is 2 + 2?")
        step("chat reply", reply=res["reply"])
        chat = c.ok("GET", f"/api/chats/{res['chatId']}")
        if len(chat["messages"]) < 2 or chat["messages"][-1].get("pending"):
            raise Fail("the chat was not saved with the finished reply")

        # 5. OpenAI passthrough, as another program on this PC uses it (no Origin header, no key)
        check_openai(Client(port, origin=False))
        step("openai passthrough")

        # 6. remote-looking requests must need pairing; a foreign Host is refused
        check_remote_refused(c, port)
        step("remote requests need pairing")

        # 7. an API key works for /v1 only, and stops working once signed out
        check_api_key(c, port)
        step("api key")

        # 8. restart and time launch -> first token
        stop_oracle(proc)
        port2 = free_port()
        c = Client(port2)
        t0 = time.monotonic()
        proc = start_oracle(args.exe, home, port2)
        wait_until(lambda: c.ok("GET", "/api/ping"), 60, "Oracle to answer after restart", 0.2)
        up = round(time.monotonic() - t0, 2)
        res = chat_once(c, "Say hello in three words.", t0=t0)
        step("restart to first word", gatewaySeconds=up, firstTokenSeconds=res["firstTokenS"])
        summary["startupSeconds"] = res["firstTokenS"]
        if res["firstTokenS"] is None or res["firstTokenS"] > STARTUP_BUDGET_S:
            raise Fail(f"launch to first word took {res['firstTokenS']} s (budget {STARTUP_BUDGET_S:.0f} s)")
        summary["ok"] = True
    except Exception as exc:
        summary["ok"] = False
        summary["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        stop_oracle(proc)
        if not summary.get("ok"):
            print_log_tails(home)
        logs = home / "logs"
        if logs.is_dir():
            dest = Path(args.logs_out) if args.logs_out else None
            if dest:
                shutil.copytree(logs, dest, dirs_exist_ok=True)
                for extra in home.glob("*.log"):
                    shutil.copy2(extra, dest / extra.name)
        if not args.keep:
            shutil.rmtree(home, ignore_errors=True)
    return summary


def print_log_tails(home: Path, lines: int = 80) -> None:
    """Print the end of each log in the data folder, so a failed CI run explains itself in the job
    log (the logs are also uploaded as an artifact, but that is slower to reach)."""
    for f in sorted([*(home / "logs").glob("*.log"), *home.glob("*.log")]):
        try:
            tail = f.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
        except OSError:
            continue
        print(f"----- last {len(tail)} lines of {f.name} -----", flush=True)
        for ln in tail:
            print(ln[:500], flush=True)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--backend", default="cpu")
    p.add_argument("--model", default=os.environ.get("ORACLE_E2E_MODEL", ""))
    p.add_argument("--exe", default="", help="test a built Oracle.exe instead of the source tree")
    p.add_argument("--logs-out", default="", help="copy Oracle's logs here (CI artifact)")
    p.add_argument("--keep", action="store_true", help="keep the temporary data folder")
    args = p.parse_args()
    summary = run(args)
    print(json.dumps(summary, indent=2))
    return 0 if summary.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
