"""End-to-end test of Oracle against a REAL llama.cpp build and a real (tiny) model.

Runs on the Windows CI runner (it also works on Linux/macOS where llama.cpp
publishes builds). Only the standard library is used, so it tests Oracle from
the outside exactly as the web app and the iPhone app talk to it.

    python tools/e2e_real.py [--backend cpu] [--model user/repo:QUANT] [--exe dist/Oracle/Oracle.exe]

Steps:
 1. start Oracle headless in a fresh data folder on a free port (ORACLE_GITHUB_TOKEN, if set, is
    passed on to it) and check that it serves the chat web app itself: the page, every file the
    page and its scripts ask for, the manifest and its icons (a built Oracle.exe that lost its
    web folder still answers the API)
 2. install llama.cpp through the API and wait until the engine is ready (if GitHub's API
    rate limit stops it, wait for the limit to reset and try once more; set
    ORACLE_GITHUB_TOKEN so Oracle's release lookup is authenticated, as CI does);
    then check that Oracle found out how much memory the PC has and what its processor is;
    source tree only: start the installed build's rpc-server the way Oracle does when this PC
    lends itself to another machine (check_rpc_server; it imports Oracle's own
    oracle/cluster.py): with "lend the memory too" (--device CPU -c), then with its own choice
    of devices (-c), listening on 127.0.0.1 only, and gone once stopped
 3. download a tiny model through the API (first candidate that exists)
 4. select it, chat with it over the streaming API, check the reply
 5. the 2.0 features with the real model (check_features): Status lists them and knows the
    model's context size and whether it uses tools and thinks; "Save a test report" writes its
    report and the model passes its forced tool call and control-token checks (the file is
    deleted again); the tool loop (source tree only: Oracle is started with ORACLE_TEST_TOOLS=1,
    which the built app ignores, so a message that names the test tool get_code makes the model
    call it and answer with its code); a reply at the thinking level Low thinks first; a text
    file added to a project is read and a chat in the project answers from it; a message lined
    up while a reply is written goes out by itself afterwards, and "Send now" stops the reply
    and sends at once. What the model can't do (no tools, no thinking) is skipped, except for
    the first of TINY_MODELS, which must do all of it. Then what 2.1 adds (memory, artifacts,
    a project's own chat, a thread that works by itself) and what 2.3 adds: the Council (a
    Merge council of two seats on the model writes drafts and the model answers from them;
    the Magi's chair proposes, the three judges vote and the reply tells the outcome)
 6. check the OpenAI-compatible passthrough (/v1/models, /v1/chat/completions) the way another
    program on this PC uses it: no Origin header, no key
 7. check that a request that looks remote is refused without pairing (401) and that a foreign
    Host header is refused (403, DNS-rebinding protection)
 8. create an API key the way Settings → Connect iPhone → "Create an API key" does, check that
    it works for /v1 (and GET /api/models) but not for the rest of /api, then sign it out
 5b. voice typing (check_voice): download whisper.cpp's CPU build and Whisper's tiny English
    model through the API, then dictate real speech (Windows' speech synthesizer, or whisper.cpp's
    own sample recording) in one-second pieces and check the words that come back
 9. restart Oracle and time "launch → first word of a reply" (the 60-second promise); each
    time Oracle is stopped, nothing it started from its data folder (llama-server, whisper-server)
    may stay running

Prints a JSON summary and exits non-zero on failure.

Two more checks, each run instead of the steps above:

    python tools/e2e_real.py --check-builds

asks GitHub for llama.cpp's newest releases, exactly as Oracle does before an install, and checks
that Oracle finds a complete download for every kind of graphics card on a Windows PC (CUDA with
its runtime archive, Vulkan, AMD ROCm, Intel SYCL, CPU). Nothing is downloaded. It imports Oracle's
own code (oracle/engine.py), so it runs from the source tree with the requirements installed.

    python tools/e2e_real.py --installer dist/Oracle-Setup-v1.2.3.exe

(Windows only; meant for a CI machine, because it really installs and uninstalls Oracle for the
current user) installs Oracle silently, checks the installed copy starts, serves the web app and
has registered "start with Windows", installs again over the running Oracle (Setup has to close it
by itself), installs once more the way Oracle updates itself (Setup with /RELAUNCH=tray closes
Oracle and must start it again by itself), then uninstalls while Oracle is running and checks that the program, its shortcut and
the start-up entry are gone while the data folder is kept.
"""

from __future__ import annotations

import argparse
import ctypes
import base64
import json
import os
import posixpath
import re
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
TEST_TOOLS_ENV = "ORACLE_TEST_TOOLS"  # source tree only: the test tool get_code (oracle/toolkit.py)
VOICE_TINY_ENV = "ORACLE_VOICE_TINY"  # voice typing downloads Whisper's tiny English model (oracle/voice.py)
# What the voice check says (Windows' own speech synthesizer reads it, three times with pauses, so
# the dictation is long enough to be cut at pauses like long speech is), and the words it must hear.
VOICE_SENTENCE = "The quick brown fox jumps over the lazy dog. Please remind me to water the plants tomorrow morning."
VOICE_WORDS = ("quick", "brown", "fox", "lazy", "dog", "remind", "water", "plants", "tomorrow", "morning")
# When the PC can't speak (no speech synthesizer), a recording from whisper.cpp's own samples.
VOICE_SAMPLE_URL = "https://raw.githubusercontent.com/ggml-org/whisper.cpp/master/samples/jfk.wav"
VOICE_SAMPLE_WORDS = ("fellow", "americans", "country", "ask", "what", "you")
TEST_CODE = "ZX-417"  # what get_code returns
FEATURES = ("tools", "projects", "screen", "effort", "queue")
PROJECT_NOTES = "The roof offer is 12,400 euros. The roof tiles are red."
PROJECT_QUESTION = "What colour are the roof tiles?"  # (the answer, "red", is only in the file)
LONG_PROMPT = "Count from 1 to 150, with each number on a line of its own."  # (seconds on a CPU)
COUNCIL_QUESTION = "What is one simple way to keep family photos safe? Answer in two sentences."
MAGI_QUESTION = "Should I keep a second copy of my photos on an external drive? Answer in two sentences."
REPORT_SECONDS = 45 * 60  # "Save a test report": up to 10 minutes per check (oracle/diagnose.py)
RATE_LIMIT_MAX_WAIT_S = 20 * 60  # longest wait for GitHub's API limit to reset (then fail)
RATE_LIMIT_FALLBACK_WAIT_S = 60.0  # when GitHub doesn't say when (secondary limits)
# Any of the proxy headers makes a request "not from this PC" (tailscale serve adds this one).
REMOTE_LOOKING = {"X-Forwarded-For": "100.101.102.103"}
# The web app: fetched besides everything the page itself refers to.
WEB_FILES = ("/assets/app.js", "/assets/app.css", "/manifest.webmanifest", "/sw.js",
             "/assets/ui/micworklet.js")  # (voice typing loads it as an audio worklet, not an import)
WEB_TYPES = {".js": "javascript", ".css": "text/css", ".webmanifest": "json", ".png": "image/png",
             ".svg": "image/svg", ".ico": "image/"}
WEB_MAX_FILES = 300
_HTML_REF_RE = re.compile(r'''(?:href|src)=["\'](/[^"\'#?]+)["\']''')
# A line that ends an import or re-export: `import ... from './x.js';`, `} from "../y.js"`,
# or a bare `import './z.js';`.
_JS_IMPORT_RE = re.compile(r'''^[^\'"\n]*\b(?:from|import)\s*["\'](\.{1,2}/[^"\'\n]+)["\']\s*;?\s*$''', re.M)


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

    def raw(self, path: str, timeout: float = 30) -> tuple[int, bytes, str]:
        """GET a file of the web app as a browser does: (status, body, content type)."""
        r = urllib.request.Request(self.base + path, headers=self.headers({"Accept": "*/*"}))
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                return resp.status, resp.read(), resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers.get("Content-Type", "")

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


SELF_UPDATE_OFF_ENV = "ORACLE_NO_SELF_UPDATE"  # oracle.selfupdate.DISABLE_ENV


def oracle_env(base: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    """The environment Oracle is started with: this script's own, with ORACLE_GITHUB_TOKEN
    passed on (trimmed) when it is set, so Oracle's llama.cpp release lookup authenticates to
    GitHub's API. A blank value is left out."""
    env = dict(os.environ if base is None else base)
    token = env.pop(TOKEN_ENV, "").strip()
    if token:
        env[TOKEN_ENV] = token
    env[SELF_UPDATE_OFF_ENV] = "1"  # no automatic update checks (the check below asks once, by hand)
    return env


def start_oracle(exe: Optional[str], home: Path, port: int) -> subprocess.Popen:
    """Oracle, headless, on this data folder and port. From the source tree it runs in toolkit
    test mode (ORACLE_TEST_TOOLS=1: the test tool get_code; a built Oracle.exe ignores it)."""
    env = oracle_env()
    env[VOICE_TINY_ENV] = "1"  # the voice check downloads a 32 MB model, not 574 MB
    if exe:
        cmd = [exe]
    else:
        cmd = [sys.executable, "-m", "oracle"]
        env[TEST_TOOLS_ENV] = "1"
    cmd += ["--headless", "--no-window", "--home", str(home), "--port", str(port), "--verbose"]
    log = open(home / "e2e-oracle-stdout.log", "ab")  # noqa: SIM115
    kw: dict[str, Any] = {"cwd": str(ROOT), "stdout": log, "stderr": subprocess.STDOUT, "env": env}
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


def check_hardware(c: Client) -> dict:
    """What Oracle found out about this PC must be real: the build for the PC's graphics card and
    the "will this model fit" advice are worked out from it. A detection that quietly failed
    reports no memory and no processor name."""
    hw = c.ok("GET", "/api/hardware")
    ram, cpu = hw.get("ramBytes"), hw.get("cpu")
    if not isinstance(ram, int) or isinstance(ram, bool) or ram <= 0:
        raise Fail(f"GET /api/hardware reports no memory (ramBytes: {ram!r})")
    if not isinstance(cpu, str) or not cpu.strip():
        raise Fail(f"GET /api/hardware reports no processor name (cpu: {cpu!r})")
    return {"cpu": cpu.strip(), "ramGB": round(ram / 2**30, 1), "backend": hw.get("recommendedBackend", "")}


def check_quick_seal(c: Client) -> dict:
    """The library behind the quick seal between two machines (oracle.seal) must be inside the
    built app and work: without it Oracle says nothing and quietly uses the slower one."""
    if c.ok("GET", "/api/machines")["this"].get("quickSeal") is not True:
        raise Fail("GET /api/machines: no quick seal (AES-256-GCM) in this build")
    return {"seal": "AES-256-GCM"}


def _real(path: str) -> str:
    """One spelling for a path (Windows: long names, one letter case)."""
    return os.path.normcase(os.path.realpath(path))


def _inside(path: str, folder: str) -> bool:
    try:
        return os.path.commonpath([_real(path), _real(folder)]) == _real(folder)
    except ValueError:  # different drives
        return False


def running_programs(platform: str = sys.platform, run=subprocess.run) -> list[tuple[int, str]]:
    """(process id, program file) of every running program whose file this user may see."""
    out: list[tuple[int, str]] = []
    if platform.startswith("linux"):
        for entry in os.listdir("/proc"):
            if entry.isdigit():
                try:
                    out.append((int(entry), os.readlink(f"/proc/{entry}/exe")))
                except OSError:
                    continue  # gone meanwhile, or another user's
        return out
    if platform == "win32":
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
               "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath } | "
               "ForEach-Object { \"$($_.ProcessId)`t$($_.ExecutablePath)\" }"]
    else:
        cmd = ["ps", "-axo", "pid=,comm="]
    done = run(cmd, capture_output=True, text=True, timeout=120)  # noqa: S603
    if done.returncode != 0:
        raise Fail(f"could not list the running programs ({cmd[0]} ended with {done.returncode}): "
                   f"{(done.stderr or '').strip()[:300]}")
    for line in done.stdout.splitlines():
        pid, _, exe = line.strip().partition("\t" if platform == "win32" else " ")
        if pid.isdigit() and exe.strip():
            out.append((int(pid), exe.strip()))
    return out


def check_engine_stopped(home: Path, timeout: float = 20.0, *, programs=running_programs) -> None:
    """After Oracle has gone, nothing it started from its data folder (llama-server and the
    per-model copies its router starts) may still be running: a leftover keeps the graphics
    card's memory and the port. Oracle is ended here the hard way (TerminateProcess on Windows),
    so this is the "kill with Oracle" job doing its work; it may take a moment."""
    def left() -> list[tuple[int, str]]:
        return [(pid, exe) for pid, exe in programs() if _inside(exe, str(home))]

    deadline = time.monotonic() + timeout
    still = left()
    while still and time.monotonic() < deadline:
        time.sleep(0.5)
        still = left()
    if still:
        names = ", ".join(f"{Path(exe).name} (process {pid})" for pid, exe in still[:5])
        raise Fail(f"Oracle was stopped, but programs it started are still running after {timeout:.0f} s: {names}")


# ---------------------------------------------------------------------------
# rpc-server: what lends this PC to another machine (oracle/cluster.py)
# ---------------------------------------------------------------------------


def _oracle_cluster() -> Any:
    """Oracle's own oracle/cluster.py, from this source tree."""
    _oracle_engine()  # (puts this source tree on sys.path)
    from oracle import cluster

    return cluster


def _network_address() -> str:
    """This computer's address on its network, or "" when it has none. Nothing is sent: connecting
    a UDP socket only picks the way out (192.0.2.1 is a documentation address)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            address = str(s.getsockname()[0])
    except OSError:
        return ""
    return "" if address.startswith("127.") or address == "0.0.0.0" else address


def _answers_on(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def check_rpc_server(home: Path) -> dict:
    """llama.cpp's helper program that lends this PC to another machine (rpc-server) comes with the
    build Oracle installed and starts the way Oracle starts it (oracle/cluster.py
    RpcServer): with the options for "lend the memory too" (--device, -c for the model cache),
    then with rpc-server's own choice of devices, each time on 127.0.0.1 only, and it is gone once
    Oracle stops it. Oracle falls back to a plainer command line when a build doesn't know an
    option; here that fails, because the owner would quietly lend less. The unit tests use a
    stand-in written in Python, which Windows can't start: this is the real program."""
    import asyncio

    engine, cluster = _oracle_engine(), _oracle_cluster()
    builds = engine.Installer(home / "engine", home / "tmp").list_installed()
    program = next((p for p in (cluster.find_rpc_server(b.dir) for b in builds) if p is not None), None)
    if program is None:
        raise Fail("the llama.cpp build Oracle installed has no rpc-server: "
                   + (", ".join(b.dir.name for b in builds) or "no build installed"))
    started: list[list[str]] = []  # the options of each start that worked
    refused: list[str] = []  # what rpc-server said when a start didn't work

    class Recording(cluster.RpcServer):
        async def _start(self, program: Path, extra: list[str]) -> int:
            port = await super()._start(program, extra)
            if port:
                started.append(list(extra))
            else:
                refused.append(f"{' '.join(extra) or 'no options'}: {' '.join(self.tail[-3:]) or 'no output'}")
            return port

    async def lend() -> dict:
        rpc = Recording(home / "rpc-cache", home / "logs" / "rpc-server.log")
        address, port = _network_address(), 0
        try:
            for devices, want in ((["CPU"], ["--device", "CPU", "-c"]), (None, ["-c"])):
                try:
                    port = await rpc.ensure(program, devices)
                except engine.UserError as exc:
                    raise Fail(f"{program.name} didn't start: {exc.message} (refused: {'; '.join(refused)})") from exc
                if started[-1] != want:
                    raise Fail(f"{program.name} didn't take {' '.join(want)}: it only started with "
                               f"{' '.join(started[-1]) or 'no options'} (refused: {'; '.join(refused)})")
                if not _answers_on("127.0.0.1", port):
                    raise Fail(f"{program.name} doesn't answer on 127.0.0.1:{port}")
                if address and _answers_on(address, port):
                    raise Fail(f"{program.name} answers on {address}:{port}: it must only listen on 127.0.0.1")
        finally:
            await rpc.stop()
        if _answers_on("127.0.0.1", port):
            raise Fail(f"{program.name} still answers on port {port} after Oracle stopped it")
        return {"program": program.name, "build": program.parent.name,
                "started": [" ".join(extra) for extra in started], "networkChecked": bool(address)}

    return asyncio.run(lend())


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


def _short(value: Any, limit: int = 600) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)[:limit]


def follow(c: Client, chat_id: str, timeout: float = 900) -> dict:
    """Follow a chat's stream to the end of the reply being written: its ``done`` or ``error``
    event, or ``idle`` when no reply is being written (any more)."""
    for ev in c.stream(f"/api/chats/{chat_id}/stream", timeout=timeout):
        if ev.get("type") in ("done", "error", "idle"):
            return ev
    raise Fail(f"the stream of chat {chat_id} ended before the reply did")


def new_chat(c: Client, **extra: Any) -> str:
    return c.ok("POST", "/api/chats", {"title": "", "systemPrompt": "", **extra})["id"]


def _answer(c: Client, chat_id: str, body: dict, check, what: str, tries: int = 2) -> dict:
    """Send ``body``, follow the reply; ``check(message)`` says what is wrong with it ("" when
    nothing). A reply that is wrong only in what a tiny model chose to say is regenerated once."""
    c.ok("POST", f"/api/chats/{chat_id}/send", body, timeout=60)
    problems = []
    for attempt in range(tries):
        if attempt:
            c.ok("POST", f"/api/chats/{chat_id}/regenerate", {k: v for k, v in body.items() if k == "effort"},
                 timeout=60)
        end = follow(c, chat_id)
        if end.get("type") != "done":
            raise Fail(f"{what}: the reply ended with {_short(end)}")
        message = end.get("message") or {}
        problem = check(message)
        if not problem:
            return message
        problems.append(problem)
    raise Fail(f"{what}: {' / '.join(problems)}")


def check_model_facts(c: Client) -> dict:
    """Status lists the 2.0 features and knows the loaded model's context size, and whether it
    uses tools and thinks (the web app and the iPhone app show the tools, Projects' room and the
    Thinking button from these)."""
    st = c.ok("GET", "/api/status")
    missing = [f for f in FEATURES if f not in (st.get("features") or [])]
    if missing:
        raise Fail(f"Status.features lacks {missing}: {st.get('features')}")

    def known():
        model = c.ok("GET", "/api/status").get("model") or {}
        return model if isinstance(model.get("contextSize"), int) and model["contextSize"] > 0 else None

    model = wait_until(known, 120, "the loaded model's context size in Status")
    return {"contextSize": model["contextSize"], "tools": bool(model.get("tools")),
            "thinking": bool(model.get("thinking")), "effort": model.get("effort")}


def parse_report(text: str) -> dict[str, list[str]]:
    """The blocks of a test report (oracle/diagnose.py render): title -> its lines."""
    lines = text.replace("\r\n", "\n").split("\n")
    out: dict[str, list[str]] = {}
    title = ""
    for i, line in enumerate(lines):
        if i + 1 < len(lines) and line and lines[i + 1] == "-" * len(line):
            title = line
            out[title] = []
        elif title and line and line != "-" * len(title):
            out[title].append(line)
    return out


def check_report(c: Client, *, tools: bool) -> dict:
    """"Save a test report" (Settings → About, on the PC) with the real engine: the report is
    saved (on the Desktop) and its model checks pass (a forced tool call when the model uses
    tools; control tags read as plain text after Oracle's protection). The file, and the folder of
    search pages saved beside it, are deleted again."""
    def made():
        code, out = c.req("POST", "/api/diagnose", {}, timeout=REPORT_SECONDS)
        if code == 409 and "writing a reply" in str(out):
            return None  # the last reply is still being saved
        if code >= 300:
            raise Fail(f"POST /api/diagnose -> {code}: {out}")
        return out

    t = time.monotonic()
    out = wait_until(made, REPORT_SECONDS, "the test report", 1.0)
    path = Path(str(out.get("path") or ""))
    if not path.is_file() or path.suffix != ".txt" or path.name not in str(out.get("message")):
        raise Fail(f"the test report was not saved where it says: {out}")
    try:
        text = path.read_text(encoding="utf-8")
    finally:
        path.unlink(missing_ok=True)
        shutil.rmtree(path.with_suffix(""), ignore_errors=True)  # the search pages it saved beside it
    blocks = parse_report(text)
    wanted = ["Tool call", "Control tokens"] if tools else ["Control tokens"]
    for name in wanted:
        if not any(line.startswith("Pass") for line in blocks.get(name, [])):
            raise Fail(f"test report, {name}: {blocks.get(name)!r}\n{text[:3000]}")
    if not text.startswith("Oracle test report"):
        raise Fail(f"the test report doesn't start as it should: {text[:300]!r}")
    return {"seconds": round(time.monotonic() - t, 1),
            "results": {k: (v[0] if v else "")[:120] for k, v in blocks.items()}}


def check_tool_loop(c: Client) -> dict:
    """(Oracle started with ORACLE_TEST_TOOLS=1.) The tool loop with the real engine: a message
    that names the test tool get_code makes the model call it (forced, one round), Oracle runs
    it, and the model answers with the code it returned."""
    def check(message: dict) -> str:
        steps = [(s.get("tool"), s.get("status"), s.get("result")) for s in message.get("steps") or []]
        if steps != [("get_code", "done", TEST_CODE)]:
            raise Fail(f"the tool step is not as it should be: {_short(message.get('steps'))}")
        if TEST_CODE not in (message.get("content") or ""):
            return f"the answer doesn't give the code: {(message.get('content') or '')[:200]!r}"
        return ""

    chat_id = new_chat(c)
    message = _answer(c, chat_id, {"content": "Use get_code and tell me the code."}, check, "tool call")
    return {"reply": message["content"][:120], "rounds": (message.get("stats") or {}).get("steps")}


def check_effort(c: Client) -> dict:
    """The Thinking level of the message box: a reply at Low thinks first (although the model's
    own setting is Off, as run() sets it), then answers; the reply and the chat keep the level."""
    def check(message: dict) -> str:
        if message.get("effort") != "low":
            raise Fail(f"the reply doesn't say it was written at Low: {_short(message)}")
        if not (message.get("reasoning") or "").strip():
            raise Fail(f"the model didn't think at Low: {_short(message)}")
        if not (message.get("content") or "").strip():
            return f"no answer after thinking ({len(message.get('reasoning') or '')} characters of thinking)"
        return ""

    chat_id = new_chat(c)
    message = _answer(c, chat_id, {"content": "What is 3 + 4? Reply with the number only.", "effort": "low"},
                      check, "thinking at Low")
    chat = c.ok("GET", f"/api/chats/{chat_id}")
    if chat.get("effort") != "low":
        raise Fail(f"the chat didn't keep the level Low: {chat.get('effort')!r}")
    return {"reasoningChars": len(message.get("reasoning") or ""), "reply": message["content"][:80]}


def check_project(c: Client) -> dict:
    """Projects with the real engine and the real file reader (a child process; in the built app
    too): a text file added to a project is read, the model reads it in full, and a chat in the
    project answers from it and lists the file as its source."""
    project = c.ok("POST", "/api/projects", {"name": "E2E house", "description": "",
                                             "instructions": "Answer in one short sentence."})
    pid = project["id"]
    added = c.ok("POST", f"/api/projects/{pid}/files",
                 {"name": "roof notes.txt", "data": base64.b64encode(PROJECT_NOTES.encode()).decode()})

    def read():
        got = c.ok("GET", f"/api/projects/{pid}")
        f = next((x for x in got.get("files") or [] if x.get("id") == added["id"]), None)
        if f is None or f.get("status") in ("failed", "empty"):
            raise Fail(f"the project file was not read: {_short(f)}")
        return got if f.get("status") == "ready" else None

    t = time.monotonic()
    got = wait_until(read, 180, "the project file to be read")
    read_s = round(time.monotonic() - t, 1)
    knowledge = got.get("knowledge") or {}
    if knowledge.get("mode") != "full":
        raise Fail(f"the model should read this small project in full: {_short(knowledge)}")

    def check(message: dict) -> str:
        files = [s for s in message.get("sources") or [] if s.get("kind") == "file"]
        if not files:
            raise Fail(f"the reply lists no file as its source: {_short(message)}")
        if "red" not in (message.get("content") or "").lower():
            return f"the answer doesn't come from the file: {(message.get('content') or '')[:200]!r}"
        return ""

    chat_id = new_chat(c, projectId=pid)
    message = _answer(c, chat_id, {"content": PROJECT_QUESTION}, check, "project chat")
    return {"readSeconds": read_s, "tokens": knowledge.get("tokens"), "reply": message["content"][:120]}


def check_v21(c: Client) -> dict:
    """What Oracle 2.1 adds, with the real engine: the features are listed; a note in Oracle's
    memory can be written, read, exported and deleted; the list of artifacts answers; a project
    has a chat of its own; and a thread started by hand begins to work by itself (its task
    appears as its first message and a reply is being written or has been) and stops when told.
    What a tiny model then writes is not judged: that it works by itself is."""
    features = c.ok("GET", "/api/status").get("features") or []
    for need in ("artifacts", "memory", "threads"):
        if need not in features:
            raise Fail(f"Status lists no feature {need!r}: {features}")
    note = c.ok("POST", "/api/memory/notes", {"name": "E2E check", "text": "- The test word is heliotrope."})
    read = c.ok("GET", f"/api/memory/notes/{note['id']}")
    if "heliotrope" not in (read.get("text") or ""):
        raise Fail(f"the memory note came back without its text: {_short(read)}")
    listed = [n.get("id") for n in c.ok("GET", "/api/memory").get("notes") or []]
    if note["id"] not in listed:
        raise Fail(f"the memory does not list the new note: {listed}")
    code, body, _ctype = c.raw("/api/memory/export")
    if code != 200 or b"heliotrope" not in body:
        raise Fail(f"the memory's copy to save: GET /api/memory/export -> {code}, {len(body)} bytes")
    c.ok("DELETE", f"/api/memory/notes/{note['id']}", {})
    if not isinstance(c.ok("GET", "/api/artifacts").get("artifacts"), list):
        raise Fail("GET /api/artifacts returned no list")

    project = c.ok("POST", "/api/projects", {"name": "E2E threads", "description": "", "instructions": ""})
    pid = project["id"]
    try:
        own = c.ok("POST", f"/api/projects/{pid}/chat", {})
        if own.get("kind") != "project-chat" or c.ok("POST", f"/api/projects/{pid}/chat", {}).get("id") != own["id"]:
            raise Fail(f"the project's own chat: {_short(own)}")
        thread = c.ok("POST", f"/api/projects/{pid}/threads",
                      {"title": "E2E thread", "task": "Write one short sentence about roofs, then call finish."})
        tid = thread["id"]

        def begun():
            chat = c.ok("GET", f"/api/chats/{tid}")
            state = (chat.get("thread") or {}).get("state")
            if state == "failed":
                raise Fail(f"the thread failed: {_short(chat.get('thread'))}")
            messages = chat.get("messages") or []
            started = bool(messages) and messages[0].get("via") == "oracle:task"
            return chat if started and (chat.get("generating") or len(messages) > 1 or state != "working") else None

        t = time.monotonic()
        chat = wait_until(begun, 180, "the thread to begin its work by itself")
        begun_s = round(time.monotonic() - t, 1)
        state = (chat.get("thread") or {}).get("state")
        if state in ("queued", "working", "waiting"):
            stopped = c.ok("POST", f"/api/chats/{tid}/thread", {"action": "stop"})
            # (It may have ended by itself between the look and the stop: then it is at rest too.)
            if (stopped.get("thread") or {}).get("state") in ("queued", "working", "waiting"):
                raise Fail(f"the thread did not stop: {_short(stopped.get('thread'))}")
        wait_until(lambda: not c.ok("GET", f"/api/chats/{tid}").get("generating"), 60, "the thread to stop writing")
        threads = c.ok("GET", f"/api/projects/{pid}").get("threads") or []
        if [x.get("id") for x in threads] != [tid]:
            raise Fail(f"the project lists its threads as {_short(threads)}")
    finally:
        c.ok("DELETE", f"/api/projects/{pid}?chats=delete", {})
    return {"beganSeconds": begun_s, "stateWhenSeen": state}


def check_queue(c: Client) -> dict:
    """Waiting messages, as the message box lines them up while a reply is being written: one
    goes out by itself when the reply ends; "Send now" stops the reply and sends at once."""
    chat_id = new_chat(c)
    c.ok("POST", f"/api/chats/{chat_id}/send", {"content": LONG_PROMPT}, timeout=60)
    out = c.ok("POST", f"/api/chats/{chat_id}/queue", {"content": "Say OK."})
    if out.get("sent") or [q.get("content") for q in out.get("queue") or []] != ["Say OK."]:
        raise Fail(f"the message was not lined up: {_short(out)}")
    end = follow(c, chat_id)
    nxt = end.get("next") or {}
    if end.get("type") != "done" or not nxt.get("assistantId"):
        raise Fail(f"the reply ended without sending the waiting message: {_short(end)}")
    follow(c, chat_id)  # the waiting message's own reply ("idle" when it has ended already)
    chat = c.ok("GET", f"/api/chats/{chat_id}")
    msgs = chat.get("messages") or []
    if chat.get("queue") or [m.get("role") for m in msgs] != ["user", "assistant", "user", "assistant"]:
        raise Fail(f"the chat after the waiting message: {_short(chat, 2000)}")
    if (msgs[2].get("content"), msgs[2].get("id"), msgs[3].get("id")) != (
            "Say OK.", nxt.get("messageId"), nxt.get("assistantId")):
        raise Fail(f"the waiting message went out wrong: {_short(msgs[2:], 1500)}")
    if msgs[3].get("pending") or msgs[3].get("error") or not (msgs[3].get("content") or "").strip():
        raise Fail(f"the waiting message's reply: {_short(msgs[3])}")

    # "Send now": the reply in progress is stopped and the waiting message is sent at once. A
    # reply that ended by itself just before "Send now" had nothing left to stop (a fast runner,
    # a fast model): then once more, in a new chat.
    late: list[str] = []
    reply = send_now(c, chat_id, len(msgs), late)
    if reply is None:
        reply = send_now(c, new_chat(c), 0, late)
    if reply is None:
        raise Fail("the long reply ended by itself before \"Send now\" twice, so nothing was stopped: "
                   + "; ".join(late))
    return {"lined up": msgs[3]["content"][:60], "sent now": reply["content"][:60]}


def send_now(c: Client, chat_id: str, before: int, late: Optional[list[str]] = None) -> Optional[dict]:
    """In a chat of ``before`` messages: send LONG_PROMPT, line up "Say yes." while the reply is
    written and press "Send now" on it. The reply is stopped (keeping what it wrote) and "Say
    yes." answered: its reply is returned. None when the long reply was already through when
    "Send now" came (then whole, and "Say yes." answered all the same); ``late`` then gets a line
    that says how long "Send now" took to come and how long the reply was by then, so that a
    failure shows which of the two was not as expected."""
    t = time.perf_counter()
    c.ok("POST", f"/api/chats/{chat_id}/send", {"content": LONG_PROMPT}, timeout=60)
    queued = c.ok("POST", f"/api/chats/{chat_id}/queue", {"content": "Say yes."})
    if queued.get("sent") or len(queued.get("queue") or []) != 1:
        raise Fail(f"the second message was not lined up: {_short(queued)}")
    sent = c.ok("POST", f"/api/chats/{chat_id}/queue/{queued['queue'][0]['id']}/send", {}, timeout=120)
    answered = time.perf_counter() - t
    end = follow(c, chat_id)
    if end.get("type") not in ("done", "idle"):
        raise Fail(f"the reply to the message sent now ended with {_short(end)}")
    chat = c.ok("GET", f"/api/chats/{chat_id}")
    msgs = chat.get("messages") or []
    if chat.get("queue") or len(msgs) != before + 4:
        raise Fail(f"the chat after Send now: {_short(chat, 2000)}")
    stopped, user, reply = msgs[before + 1], msgs[before + 2], msgs[before + 3]
    if (user.get("content"), reply.get("id")) != ("Say yes.", sent.get("assistantId")):
        raise Fail(f"Send now sent the wrong message: {_short(msgs[before + 2:], 1500)}")
    if reply.get("pending") or reply.get("error") or not (reply.get("content") or "").strip():
        raise Fail(f"the reply to the message sent now: {_short(reply)}")
    if stopped.get("pending") or stopped.get("error") not in ("Stopped", None, ""):
        raise Fail(f"Send now didn't stop the reply in progress: {_short(stopped)}")
    if stopped.get("error") != "Stopped":
        if not (stopped.get("content") or "").strip():
            raise Fail(f"Send now didn't stop the reply in progress: {_short(stopped)}")
        if late is not None:
            late.append(f"\"Send now\" was answered {answered:.2f} s after the long message was sent, and the "
                        f"reply had {len(stopped['content'].split())} words by then")
        return None  # through before "Send now" came
    return reply


def check_council(c: Client) -> dict:
    """What Oracle 2.3 adds, with the real engine: the Council. A Merge council of two seats,
    both on the chat's model (the one loaded, so no other model loads): each seat writes its
    draft as llama.cpp streams it, and the model writes the reply from the drafts. Then the
    Magi: the chair proposes a reply, the three judges vote on it, and the reply tells the
    outcome. Seats are kept short and the Magi vote once (no amended proposal): a tiny model on
    a CPU takes long enough. What a tiny model writes and how it votes is not judged (a reply
    with a seat that wrote nothing is asked again once); that every step runs and the reply
    keeps its council is. tests/test_integration.py follows each style's steps with the mock."""
    features = c.ok("GET", "/api/status").get("features") or []
    if "council" not in features:
        raise Fail(f"Status lists no feature 'council': {features}")
    lineups = c.ok("GET", "/api/settings").get("councilLineups") or {}
    magi = dict(lineups.get("magi") or {})
    if [seat.get("role") for seat in magi.get("seats") or []] != ["scientist", "protector", "intuitive"]:
        raise Fail(f"the Magi's lineup: {_short(lineups.get('magi'))}")
    magi["amend"] = False
    merge = {"seats": [{"name": "Analyst", "role": "analyst", "model": ""},
                       {"name": "Skeptic", "role": "skeptic", "model": ""}], "chair": ""}
    c.ok("PUT", "/api/settings", {"councilLength": "short", "councilLineups": {"merge": merge, "magi": magi}})
    model_id = (c.ok("GET", "/api/status").get("model") or {}).get("id")

    def council_of(message: dict, style: str) -> dict:
        record = message.get("council")
        if not isinstance(record, dict) or record.get("style") != style or record.get("phase") != "done":
            raise Fail(f"the reply's council: {_short(record, 1500)}")
        if message.get("error"):
            raise Fail(f"the council's reply ended with an error: {_short(message, 1500)}")
        if (record.get("final") or {}).get("modelId") != model_id:
            raise Fail(f"the council's reply wasn't written by {model_id}: {_short(record.get('final'))}")
        return record

    def merged(message: dict) -> str:
        record = council_of(message, "merge")
        turns = record.get("turns") or []
        if [(t.get("kind"), t.get("seat")) for t in turns] != [("draft", 1), ("draft", 2)]:
            raise Fail(f"the Merge council's turns: {_short(turns, 1500)}")
        if [seat.get("modelId") for seat in record.get("seats") or []] != [model_id, model_id]:
            raise Fail(f"the seats aren't on the chat's model: {_short(record.get('seats'))}")
        silent = [t.get("seat") for t in turns if t.get("status") != "done"]
        if silent:  # (a tiny model's doing: it wrote nothing)
            return f"seat {silent} wrote no draft: {_short(turns)}"
        if not (message.get("content") or "").strip():
            return "the reply from the drafts is empty"
        if not str(message.get("stepsSummary") or "").startswith("Council of 2"):
            raise Fail(f"the reply's summary: {message.get('stepsSummary')!r}")
        return ""

    def voted(message: dict) -> str:
        record = council_of(message, "magi")
        turns = record.get("turns") or []
        if not turns or (turns[0].get("kind"), turns[0].get("seat")) != ("proposal", 0):
            raise Fail(f"the Magi's turns: {_short(turns, 1500)}")
        if turns[0].get("status") != "done":
            return f"the chair wrote no proposal: {_short(turns[0])}"
        if [(t.get("kind"), t.get("seat")) for t in turns[1:]] != [("vote", 1), ("vote", 2), ("vote", 3)]:
            raise Fail(f"the Magi's turns: {_short(turns, 1500)}")
        state = record.get("magi") or {}
        if state.get("result") not in ("approved", "denied", "none") or len(state.get("rounds") or []) != 1:
            raise Fail(f"the Magi's count: {_short(state, 1000)}")
        if not (message.get("content") or "").strip():
            return "the reply after the vote is empty"
        if not str(message.get("stepsSummary") or "").startswith("Magi: "):
            raise Fail(f"the reply's summary: {message.get('stepsSummary')!r}")
        return ""

    t = time.monotonic()
    chat_id = new_chat(c)
    message = _answer(c, chat_id, {"content": COUNCIL_QUESTION, "council": "merge"}, merged, "Merge council")
    merge_s = round(time.monotonic() - t, 1)
    chat = c.ok("GET", f"/api/chats/{chat_id}")
    saved = (chat.get("messages") or [{}])[-1]
    if chat.get("council") != "merge" or (saved.get("council") or {}).get("turns") != message["council"]["turns"]:
        raise Fail(f"the chat didn't keep its council: {_short(chat, 2000)}")
    drafts = [turn.get("tokens") for turn in message["council"]["turns"]]

    t = time.monotonic()
    chat_id = new_chat(c)
    message = _answer(c, chat_id, {"content": MAGI_QUESTION, "council": "magi"}, voted, "Magi")
    state = message["council"]["magi"]
    return {"mergeSeconds": merge_s, "draftTokens": drafts, "magiSeconds": round(time.monotonic() - t, 1),
            "magi": state["result"], "votes": [turn.get("vote") for turn in message["council"]["turns"][1:]],
            "stakes": state.get("stakes"), "reply": message["content"][:80]}


def speak_to_wav(text: str, path: Path, repeat: int = 3) -> bool:
    """Windows' speech synthesizer says ``text`` ``repeat`` times into a 16 kHz mono 16-bit WAV
    file. False where it can't (not Windows, or no voice installed)."""
    if sys.platform != "win32":
        return False
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
        "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono); "
        f"$s.SetOutputToWaveFile('{path}', $f); $s.Rate = 0; "
        "$p = New-Object System.Speech.Synthesis.PromptBuilder; "
        + "".join(f"$p.AppendText('{text}'); $p.AppendBreak([TimeSpan]::FromMilliseconds(900)); " for _ in range(repeat))
        + "$s.Speak($p); $s.Dispose()")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and path.is_file() and path.stat().st_size > 16000 * 2


def check_voice(c: Client, home: Path) -> dict:
    """Voice typing (2.2) with the real whisper.cpp: the microphone's one-time download (the CPU
    build and Whisper's tiny English model, see VOICE_TINY_ENV), then a dictation of real speech
    sent in one-second pieces as the apps do, which must come back as the words that were said."""
    if "voice" not in (c.ok("GET", "/api/status").get("features") or []):
        raise Fail("Status lists no feature 'voice'")
    c.ok("PUT", "/api/settings", {"voiceDevice": "cpu", "voiceLanguage": "en", "voiceQuality": "fast"})
    voice = c.ok("GET", "/api/status").get("voice") or {}
    if voice.get("state") not in ("missing", "ready"):
        raise Fail(f"voice typing before its download: {_short(voice)}")
    t = time.monotonic()
    code, out = c.req("POST", "/api/voice/install", {})
    if code != 202:
        raise Fail(f"POST /api/voice/install -> {code}: {out}")

    def installed():
        v = c.ok("GET", "/api/status").get("voice") or {}
        if v.get("state") == "failed":
            raise Fail(f"the voice download failed: {v.get('message')}")
        return v if v.get("state") == "ready" else None

    wait_until(installed, 900, "voice typing's download", 2)
    install_s = round(time.monotonic() - t, 1)

    wav = home / "e2e-voice.wav"
    if speak_to_wav(VOICE_SENTENCE, wav):
        source, words = "speech synthesizer", VOICE_WORDS
    else:
        with urllib.request.urlopen(VOICE_SAMPLE_URL, timeout=60) as resp:
            wav.write_bytes(resp.read())
        source, words = "whisper.cpp sample", VOICE_SAMPLE_WORDS
    import wave
    with wave.open(str(wav), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise Fail(f"the recording is {w.getframerate()} Hz, {w.getnchannels()} channels, {w.getsampwidth() * 8} bit")
        pcm = w.readframes(w.getnframes())
    seconds = len(pcm) / 32000

    t = time.monotonic()
    d = c.ok("POST", "/api/dictation", {})
    live: list[str] = []
    seq = 0
    step_bytes = 32000
    for i in range(0, len(pcm), step_bytes):
        seq += 1
        out = c.ok("POST", f"/api/dictation/{d['id']}/audio",
                   {"seq": seq, "audio": base64.b64encode(pcm[i:i + step_bytes]).decode()}, timeout=300)
        live.append(f"{out.get('text', '')} | {out.get('partial', '')}")
    final = c.ok("POST", f"/api/dictation/{d['id']}/audio", {"seq": seq + 1, "audio": "", "final": True},
                 timeout=300)
    took = round(time.monotonic() - t, 1)
    text = (final.get("text") or "").strip()
    heard = [w for w in words if w in text.lower()]
    if len(heard) < len(words) * 0.7:
        raise Fail(f"voice typing wrote {text!r} for the {source}; heard only {heard}")
    if not any(x.strip(" |") for x in live):
        raise Fail("no text came back while the recording was being sent")
    if source == "speech synthesizer" and text.lower().count("fox") > 4:
        raise Fail(f"voice typing wrote words twice: {text!r}")
    status = c.ok("GET", "/api/status").get("voice") or {}
    if not status.get("running") or status.get("sessions"):
        raise Fail(f"after the dictation: {_short(status)}")
    return {"downloadSeconds": install_s, "source": source, "audioSeconds": round(seconds, 1),
            "dictationSeconds": took, "text": text[:300]}


CODE_PROGRAM = """\
import importlib, json, sqlite3, statistics
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

missing = []
for name in json.loads(NAMES):
    try:
        importlib.import_module(name)
    except Exception as exc:
        missing.append(f"{name}: {type(exc).__name__}")
print("missing:", missing)
print("sum:", sqlite3.connect(":memory:").execute("select 6 * 7").fetchone()[0], statistics.mean([1, 2, 3]),
      Decimal("0.1") + Decimal("0.2"))
print("lisbon:", datetime(2026, 7, 1, 12, 0, tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Europe/Lisbon")).hour)
open("made.txt", "w", encoding="utf-8").write("made by the program")
"""


def check_code_runner(exe: Optional[str]) -> dict:
    """Oracle 2.6: the one-shot mode that runs a program a model wrote (``--run-code``), started
    the way Oracle starts it. In the built app this is the real test that the standard library
    and the time zones a program may ask for are inside Oracle.exe."""
    sys.path.insert(0, str(ROOT))
    try:
        from oracle import coderun
    finally:
        sys.path.pop(0)
    names = [*coderun.STDLIB_MODULES, *coderun.STDLIB_PACKAGES, "xml.etree.ElementTree", "urllib.request",
             "http.client", "email.message", "concurrent.futures", "collections.abc", "html.parser", "json.decoder"]
    work = Path(tempfile.mkdtemp(prefix="oracle-e2e-code-"))
    try:
        program, result, folder = work / "program.py", work / "result.json", work / "code"
        folder.mkdir()
        program.write_text(f"NAMES = {json.dumps(json.dumps(names))}\n" + CODE_PROGRAM, encoding="utf-8")
        cmd = [exe, coderun.FLAG] if exe else [sys.executable, "-m", "oracle", coderun.FLAG]
        t = time.monotonic()
        done = subprocess.run([*cmd, str(program), str(result), str(folder)], cwd=str(ROOT), env=oracle_env(),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=120, check=False)
        seconds = round(time.monotonic() - t, 2)
        if done.returncode != 0 or not result.is_file():
            raise Fail(f"--run-code ended with code {done.returncode} and "
                       f"{'a' if result.is_file() else 'no'} result: {_short(done.stderr.decode('utf-8', 'replace'))}")
        found = json.loads(result.read_text(encoding="utf-8"))
        output = found.get("output") or ""
        if found.get("error"):
            raise Fail(f"the program failed: {_short(found['error'])}")
        for needed in ("missing: []", "sum: 42 2 0.3", "lisbon: 13"):
            if needed not in output:
                raise Fail(f"the program's output lacks {needed!r}: {_short(output)}")
        if (folder / "made.txt").read_text(encoding="utf-8") != "made by the program":
            raise Fail("the program's file isn't in its working folder")
        return {"seconds": seconds, "modules": len(names)}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def check_features(c: Client, step, *, model_id: str, source: bool) -> None:
    """Step 5 of run(): the 2.0 features with the real model. ``source``: Oracle runs from the
    source tree (in toolkit test mode). The first of TINY_MODELS must use tools and think."""
    facts = check_model_facts(c)
    step("2.0 features listed", **facts)
    must = model_id == TINY_MODELS[0]
    for need in ("tools", "thinking"):
        if must and not facts[need]:
            raise Fail(f"{model_id} should {'use tools' if need == 'tools' else 'think'}, "
                       f"but Status says {need}: false")
    step("test report", **check_report(c, tools=facts["tools"]))
    if not facts["tools"]:
        step("tool loop skipped", reason="the model can't use tools")
    elif not source:
        step("tool loop skipped", reason="the built app has no test tool")
    else:
        step("tool loop", **check_tool_loop(c))
    if facts["thinking"]:
        step("thinking level", **check_effort(c))
    else:
        step("thinking level skipped", reason="the model can't think")
    step("project", **check_project(c))
    step("queue", **check_queue(c))
    step("2.1 memory, artifacts and threads", **check_v21(c))
    step("2.3 council", **check_council(c))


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


def check_web_app(c: Client) -> dict:
    """Oracle serves the chat web app itself, not only the API: the page, every file the page
    refers to, every script those scripts import, the manifest and its icons. Each must arrive
    (200), have content and be the right kind of file: an unknown path outside /assets and /icons
    is answered with the page itself, so a missing manifest would otherwise look fine.
    Returns ``{"files": how many were checked}``."""
    code, body, ctype = c.raw("/")
    if code != 200 or "text/html" not in ctype:
        raise Fail(f"the web app's page: GET / -> {code} ({ctype or 'no content type'}): "
                   f"{body[:200].decode('utf-8', 'replace')}")
    page = body.decode("utf-8", "replace")
    todo = [*dict.fromkeys([*_HTML_REF_RE.findall(page), *WEB_FILES])]
    if not any(p.endswith(".js") for p in _HTML_REF_RE.findall(page)):
        raise Fail("the web app's page doesn't load any script")
    seen: set[str] = set()
    while todo:
        path = todo.pop(0)
        if path in seen:
            continue
        if len(seen) >= WEB_MAX_FILES:
            raise Fail(f"the web app refers to more than {WEB_MAX_FILES} files")
        seen.add(path)
        code, body, ctype = c.raw(path)
        ext = posixpath.splitext(path)[1].lower()
        kind = ctype.lower()
        if code != 200 or not body or "text/html" in kind or WEB_TYPES.get(ext, "") not in kind:
            raise Fail(f"the web app's file {path} -> {code}, {len(body)} bytes, {ctype or 'no content type'}")
        if ext == ".js":
            text = body.decode("utf-8", "replace")
            todo += [posixpath.normpath(posixpath.join(posixpath.dirname(path), rel))
                     for rel in _JS_IMPORT_RE.findall(text)]
        elif ext == ".webmanifest":
            try:
                manifest = json.loads(body.decode("utf-8"))
                todo += [str(icon["src"]) for icon in manifest["icons"]]
            except (ValueError, KeyError, TypeError) as exc:
                raise Fail(f"the web app's manifest can't be read: {exc!r}") from exc
            if not manifest.get("name") or not manifest["icons"]:
                raise Fail("the web app's manifest has no name or no icons")
    return {"files": len(seen)}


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


# ---------------------------------------------------------------------------
# --check-builds: llama.cpp's newest release has a download for every graphics card
# ---------------------------------------------------------------------------

_GiB = 1024 ** 3
_NVIDIA_NEW = {"name": "NVIDIA GeForce RTX 4070", "vendor": "nvidia", "vramBytes": 12 * _GiB,
               "computeCap": "8.9", "cuda": "13.0", "driver": "581.57", "integrated": False}
_NVIDIA_OLD = {"name": "NVIDIA GeForce GTX 1080", "vendor": "nvidia", "vramBytes": 8 * _GiB,
               "computeCap": "6.1", "cuda": "12.4", "driver": "551.61", "integrated": False}
_AMD = {"name": "AMD Radeon RX 7900 XTX", "vendor": "amd", "vramBytes": 24 * _GiB, "integrated": False}
_ARC = {"name": "Intel(R) Arc(TM) A770 Graphics", "vendor": "intel", "vramBytes": 16 * _GiB, "integrated": False}
_UHD = {"name": "Intel(R) UHD Graphics 770", "vendor": "intel", "vramBytes": 128 * 1024 ** 2, "integrated": True}
# (the PC, its graphics cards, the engine type asked for, the build Oracle must choose, the
# builds it must be able to fall back to). "auto" is what a new owner gets; the rest can be
# chosen in Settings → llama.cpp. A CUDA build is two archives: llama.cpp and NVIDIA's runtime.
BUILD_CASES: list[tuple[str, list[dict], str, str, tuple[str, ...]]] = [
    ("a recent NVIDIA card", [_NVIDIA_NEW], "auto", "cuda", ("vulkan", "cpu")),
    ("an older NVIDIA card with a CUDA 12 driver", [_NVIDIA_OLD], "auto", "cuda", ("vulkan", "cpu")),
    ("an AMD card", [_AMD], "auto", "vulkan", ("cpu",)),
    ("an Intel Arc card", [_ARC], "auto", "vulkan", ("cpu",)),
    ("Intel graphics built into the processor", [_UHD], "auto", "cpu", ()),
    ("no graphics card", [], "auto", "cpu", ()),
    ("an AMD card, AMD ROCm chosen by hand", [_AMD], "hip", "hip", ()),
    ("an Intel Arc card, Intel SYCL chosen by hand", [_ARC], "sycl", "sycl", ()),
]
BUILDS_PLATFORM, BUILDS_MACHINE = "win32", "AMD64"  # what owners run, whatever runs this check


def _oracle_engine() -> Any:
    """Oracle's own oracle/engine.py, from this source tree."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from oracle import engine

    return engine


def plan_builds(rel: Any) -> list[dict]:
    """For every PC in BUILD_CASES, the llama.cpp build Oracle would install from ``rel`` (an
    ``oracle.engine.Release``, with its ``older`` releases to fall back on). Raises Fail naming
    every PC that would get no build, the wrong one, or an incomplete set of files."""
    engine = _oracle_engine()
    out: list[dict] = []
    problems: list[str] = []
    for what, gpus, asked, expected, fallbacks in BUILD_CASES:
        hw = {"os": BUILDS_PLATFORM, "cpu": "AMD Ryzen 7 5800X", "ramBytes": 32 * _GiB, "gpus": gpus}
        try:
            plan = engine._plan([rel, *rel.older], asked, hw, BUILDS_PLATFORM, BUILDS_MACHINE)
        except engine.UserError as exc:
            problems.append(f"{what} ({asked}): {exc.message}")
            continue
        first = plan[0]
        files = [a.name for a in first.assets]
        bad = [a.name or "(no name)" for c in plan for a in c.assets
               if not a.name or not str(a.url).startswith("https://") or a.size <= 0]
        names = engine._BACKEND_NAMES
        missing = [names.get(f, f) for f in fallbacks if f not in [c.backend for c in plan[1:]]]
        if first.backend != expected:
            problems.append(f"{what} ({asked}): Oracle would install the {first.label} build, not the "
                            f"{names.get(expected, expected)} build")
        elif bad:
            problems.append(f"{what} ({asked}): incomplete files in the release list: {', '.join(bad)}")
        elif len(files) != (2 if expected == "cuda" else 1) or (expected == "cuda" and "cudart" not in files[1]):
            problems.append(f"{what} ({asked}): unexpected files for the {first.label} build: {', '.join(files)}")
        elif missing:
            problems.append(f"{what} ({asked}): no {' or '.join(missing)} build to fall back on")
        out.append({"pc": what, "asked": asked, "build": f"{first.rel.tag} {first.label}", "files": files,
                    "fallbacks": [f"{c.rel.tag} {c.label}" for c in plan[1:]]})
    if problems:
        raise Fail(f"llama.cpp {rel.tag}: Oracle finds no complete download for: " + "; ".join(problems))
    return out


def check_builds(*, latest=None, rate_limit_wait=None, sleep=time.sleep) -> dict:
    """Ask GitHub for llama.cpp's newest releases the way Oracle does (Installer.latest(), as a
    Windows PC) and run plan_builds() on the answer. Waits once for GitHub's API rate limit."""
    engine = _oracle_engine()
    if latest is None:
        def latest() -> Any:
            import asyncio

            tmp = Path(tempfile.gettempdir()) / "oracle-e2e-unused"  # nothing is downloaded
            installer = engine.Installer(tmp / "engine", tmp / "temp", platform=BUILDS_PLATFORM,
                                         machine=BUILDS_MACHINE)
            return asyncio.run(installer.latest())
    if rate_limit_wait is None:
        rate_limit_wait = lambda: github_rate_limit_wait(os.environ.get(TOKEN_ENV, "").strip())  # noqa: E731
    for attempt in (1, 2):
        try:
            rel = latest()
            break
        except engine.UserError as exc:
            if attempt == 2 or not _rate_limited(exc.message):
                raise Fail(f"Oracle couldn't read llama.cpp's releases: {exc.message}") from exc
            wait = rate_limit_wait()
            wait = RATE_LIMIT_FALLBACK_WAIT_S if wait is None else wait
            if wait > RATE_LIMIT_MAX_WAIT_S:
                raise Fail(f"GitHub's API limit resets in {wait / 60:.0f} min, longer than the "
                           f"{RATE_LIMIT_MAX_WAIT_S / 60:.0f} min this check waits") from exc
            print(f"[e2e] GitHub's API rate limit was reached; retrying in {wait + 5:.0f} s", flush=True)
            sleep(wait + 5)
    return {"release": rel.tag, "older": [r.tag for r in rel.older], "builds": plan_builds(rel)}


# ---------------------------------------------------------------------------
# --installer: install, upgrade over a running Oracle, uninstall (Windows)
# ---------------------------------------------------------------------------

# What packaging/installer.iss and Oracle itself use (tests/test_packaging.py keeps them in step).
INSTALL_DIR = ("Programs", "Oracle")  # under %LOCALAPPDATA% (DefaultDirName)
DATA_DIR = ("Oracle",)  # under %LOCALAPPDATA%: chats and settings, kept by the uninstaller
NATIVE_SHORTCUT = ("Microsoft", "Windows", "Start Menu", "Programs", "Oracle native app.lnk")
START_MENU_SHORTCUT = ("Microsoft", "Windows", "Start Menu", "Programs", "Oracle.lnk")  # under %APPDATA%
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "Oracle"
DEFAULT_PORT = 8484
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]



def check_app_update(c: Client) -> dict:
    """Settings → About → "Check now": Oracle asks GitHub for its own newest release. A build
    being tested is never older than the newest release, so there must be nothing to install."""
    info = c.ok("POST", "/api/app-update/check", {})
    if info.get("state") not in ("current", "available", "ready"):
        raise Fail(f"Oracle's update check ended in state {info.get('state')!r}: {info.get('message')}")
    msg = info.get("message") or ""
    if info.get("latest") and "source" not in msg:
        raise Fail(f"the update check offers {info['latest']}, which isn't newer than this build ({info.get('current')})")
    return {"state": info.get("state"), "current": info.get("current"), "checkedAt": info.get("checkedAt", ""),
            "note": msg}


def check_speed(c: Client, model_id: str) -> dict:
    """The speed modes (Oracle 3.10) with a real llama.cpp and model: the newest build has the options
    of every mode, the model loads and writes in each, and gets its own settings back afterwards."""
    st = c.ok("POST", "/api/models/speed", {"id": model_id})
    if sorted(st["supported"]) != ["eco", "fast", "standard", "turbo"]:
        raise Fail(f"this llama.cpp only has the speed modes {st['supported']}")

    def finished() -> Optional[dict]:
        now = c.ok("GET", "/api/models/speed")
        return None if now["running"] else now

    st = wait_until(finished, 1200, "the comparison of the speed modes", 3)
    if st["message"] or [r["mode"] for r in st["rows"]] != ["standard", "eco", "fast", "turbo"] or not st["fastest"]:
        raise Fail(f"the comparison of the speed modes ended with {json.dumps(st)}")
    wait_until(lambda: c.ok("GET", "/api/status")["model"].get("state") == "loaded", 300, "the model to load again")
    chat_once(c, "Say hello in three words.")
    return {"fastest": st["fastest"], "tokensPerSecond": {r["mode"]: r["tokensPerSecond"] for r in st["rows"]}}


def setup_command(setup: Path, log: Path) -> list[str]:
    """Run Setup (or the uninstaller) without any window; Inno Setup writes what it did to ``log``."""
    return [str(setup), *SILENT, f"/LOG={log}"]


def run_value() -> Optional[str]:
    """The "start with Windows" command registered for this user, or None."""
    import winreg  # Windows only

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return str(winreg.QueryValueEx(key, RUN_VALUE)[0])
    except FileNotFoundError:
        return None


def shortcut_target(link: Path, new: Optional[Path] = None) -> str:
    """The program a Windows shortcut opens, after pointing it at ``new`` if that is given."""
    script = "$l = (New-Object -ComObject WScript.Shell).CreateShortcut($env:ORACLE_E2E_LINK); "
    if new is not None:
        script += "$l.TargetPath = $env:ORACLE_E2E_TARGET; $l.Save(); "
    env = {**os.environ, "ORACLE_E2E_LINK": str(link), "ORACLE_E2E_TARGET": str(new or "")}
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script + "$l.TargetPath"],
                          env=env, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise Fail(f"couldn't read the shortcut {link}: {done.stderr.strip()[-300:]}")
    return done.stdout.strip()


def check_taskbar(exe: Path, shortcut: Path, *, timeout: float = 60.0) -> dict:
    """The chat window that Edge opened says it is Oracle, and so does the shortcut (oracle.taskbar).
    A machine without Edge, or where it shows no window, can only check the shortcut."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from oracle import taskbar

    def look() -> tuple[str, list[tuple[int, str, str]]]:
        with taskbar._Com():
            link = taskbar._file_store(str(shortcut), False)
            link_id = link.get(taskbar.ID) if link else ""
            if link:
                link.close()
            windows = []
            for hwnd in taskbar._edge_windows():
                store = taskbar._window_store(hwnd)
                if store is None:
                    continue
                app_id, command = store.get(taskbar.ID), store.get(taskbar.RELAUNCH_COMMAND)
                store.close()
                if app_id == taskbar.APP_ID or "127.0.0.1" in app_id:
                    windows.append((hwnd, app_id, command))
        return link_id, windows

    def right() -> bool:
        link_id, windows = look()
        return link_id == taskbar.APP_ID and any(w[1] == taskbar.APP_ID for w in windows)

    end = time.monotonic() + timeout
    while not right() and time.monotonic() < end:
        time.sleep(0.5)
    link_id, windows = look()
    for hwnd, _id, command in windows:
        if str(exe).lower() not in command.lower():
            continue  # (not this Oracle's: never close somebody's window)
        ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, None, None)  # WM_CLOSE
    if link_id != taskbar.APP_ID:
        raise Fail(f"the Start menu shortcut has the taskbar ID {link_id!r}")
    if not windows:
        return {"window": "none opened here"}
    if any(app_id != taskbar.APP_ID or str(exe).lower() not in command.lower() for _h, app_id, command in windows):
        raise Fail(f"the taskbar takes Oracle's window for another program: {windows}")
    return {"window": windows[0][1], "opens": windows[0][2]}


def _answers(port: int) -> bool:
    try:
        code, out = Client(port).req("GET", "/api/ping", timeout=3)
    except OSError:
        return False
    return code == 200 and isinstance(out, dict) and out.get("app") == "oracle"


def check_installer(setup_exe: str, logs_out: str = "", *, platform: str = sys.platform) -> dict:
    """Install Oracle with the real installer, check the installed copy, install again over the
    running Oracle, uninstall while it runs. See the module docstring. Returns the summary."""
    summary: dict[str, Any] = {"steps": []}

    def step(name: str, **info: Any) -> None:
        summary["steps"].append({"step": name, **info})
        print(f"[installer] {name} {json.dumps(info) if info else ''}", flush=True)

    setup = Path(setup_exe).resolve()
    logs = Path(logs_out or tempfile.mkdtemp(prefix="oracle-installer-logs-")).resolve()
    running: list[subprocess.Popen] = []
    data_dir: Optional[Path] = None
    try:
        if platform != "win32":
            raise Fail("--installer only works on Windows: it runs Oracle's Windows installer")
        if not setup.is_file():
            raise Fail(f"no installer at {setup}")
        logs.mkdir(parents=True, exist_ok=True)
        local = Path(os.environ["LOCALAPPDATA"])
        app_dir, data_dir = local.joinpath(*INSTALL_DIR), local.joinpath(*DATA_DIR)
        exe = app_dir / "Oracle.exe"
        shortcut = Path(os.environ["APPDATA"]).joinpath(*START_MENU_SHORTCUT)
        if exe.exists() or _answers(DEFAULT_PORT):
            raise Fail("Oracle is already installed or running here; this check is for a clean CI machine")

        # Oracle's automatic updates stay off here (Setup passes this on to the Oracle it starts).
        os.environ[SELF_UPDATE_OFF_ENV] = "1"

        def setup_run(program: Path, log_name: str, what: str, extra: tuple[str, ...] = ()) -> None:
            done = subprocess.run([*setup_command(program, logs / log_name), *extra], timeout=900)  # noqa: S603
            if done.returncode != 0:
                raise Fail(f"{what} ended with exit code {done.returncode} (see {log_name})")

        def start() -> subprocess.Popen:
            """The installed Oracle with its normal data folder and port, as after sign-in, but
            without tray icon and window."""
            p = subprocess.Popen([str(exe), "--headless", "--no-window"], cwd=str(app_dir),  # noqa: S603
                                 env=oracle_env(), creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            running.append(p)
            wait_until(lambda: _answers(DEFAULT_PORT), 90, "the installed Oracle to answer")
            return p

        # 1. install
        setup_run(setup, "install.log", "Setup")
        missing = [str(f) for f in (exe, shortcut) if not f.exists()]
        if missing or not list(app_dir.glob("unins*.exe")) or not list(app_dir.rglob("web/index.html")):
            raise Fail(f"Setup finished, but the installed copy is incomplete (missing: {missing or 'web app / uninstaller'})")
        step("installed", folder=str(app_dir))

        # 2. the installed copy works: a separate data folder and port, then stopped again
        home = Path(tempfile.mkdtemp(prefix="oracle-installed-"))
        port = free_port()
        quick = start_oracle(str(exe), home, port)
        try:
            c = Client(port)
            wait_until(lambda: c.ok("GET", "/api/ping"), 90, "the installed Oracle to answer")
            step("installed copy serves the web app", **check_web_app(c),
                 version=c.ok("GET", "/api/ping").get("version"))
        finally:
            stop_oracle(quick)
            for extra in [*(home / "logs").glob("*.log"), *home.glob("*.log")]:
                shutil.copy2(extra, logs / f"installed-{extra.name}")
            shutil.rmtree(home, ignore_errors=True)

        # 3. started normally, it registers "start with Windows" for the installed program
        first = start()
        registered = run_value() or ""
        if str(exe).lower() not in registered.lower():
            raise Fail(f"\"start with Windows\" isn't registered for the installed Oracle (Run value: {registered!r})")
        step("start with Windows registered", command=registered)

        # 4. a newer Setup run while Oracle is running: Setup closes Oracle by itself
        setup_run(setup, "upgrade.log", "Setup, run again while Oracle was running,")
        try:
            first.wait(30)
        except subprocess.TimeoutExpired:
            raise Fail("Setup replaced Oracle's files but the running Oracle was not closed") from None
        if not exe.exists() or not list(app_dir.rglob("web/index.html")):
            raise Fail("after installing over the old copy, Oracle's files are incomplete")
        if shortcut_target(shortcut).lower() != str(exe).lower():
            raise Fail(f"after installing over the old copy, the Start menu opens {shortcut_target(shortcut)}")
        step("installed over a running Oracle")

        # 4b. the way Oracle updates itself (oracle/selfupdate.py): Setup with /RELAUNCH=tray closes
        # the running Oracle and, once the new files are in, starts Oracle again by itself
        # (here the Start menu's "Oracle" opens another program, which stays so)
        other = Path(os.environ["SYSTEMROOT"]) / "System32" / "notepad.exe"
        shortcut_target(shortcut, other)
        updating = start()
        setup_run(setup, "self-update.log", "Setup, run the way Oracle updates itself,", ("/SP-", "/NOCANCEL", "/RELAUNCH=tray"))
        try:
            updating.wait(30)
        except subprocess.TimeoutExpired:
            raise Fail("a self-update Setup didn't close the running Oracle") from None
        wait_until(lambda: _answers(DEFAULT_PORT), 120, "Setup to start Oracle again after a self-update")
        step("self-update restarted Oracle")
        subprocess.run([str(exe), "--quit"], timeout=60)  # noqa: S603 - the Oracle Setup started
        wait_until(lambda: not _answers(DEFAULT_PORT), 60, "the restarted Oracle to quit")
        if shortcut_target(shortcut).lower() != str(other).lower():
            raise Fail(f"an update took the Start menu shortcut back: it opens {shortcut_target(shortcut)}")
        step("self-update left the changed shortcut alone")

        # 4c. the native Windows app (4.x) took the name "Oracle": Setup takes it back once, and the
        # native app gets a shortcut of its own. Pointed back at it, it stays that way.
        native = Path(tempfile.mkdtemp(prefix="oracle-native-")) / "Oracle-Windows-v4.7.1.exe"
        shutil.copy2(other, native)
        way_back = Path(os.environ["APPDATA"]).joinpath(*NATIVE_SHORTCUT)
        shortcut_target(shortcut, native)
        setup_run(setup, "native.log", "Setup, run where the native app was in use,")
        if shortcut_target(shortcut).lower() != str(exe).lower():
            raise Fail(f"Oracle in the Start menu still opens {shortcut_target(shortcut)}")
        if not way_back.exists() or Path(shortcut_target(way_back)).name.lower() != native.name.lower():
            raise Fail("the native app got no shortcut of its own")
        shortcut_target(shortcut, native)
        setup_run(setup, "native-again.log", "Setup, run after the person went back to the native app,")
        if Path(shortcut_target(shortcut)).name.lower() != native.name.lower():
            raise Fail("Setup undid the person's way back to the native app")
        way_back.unlink()
        shutil.rmtree(native.parent, ignore_errors=True)
        step("the native app keeps a shortcut of its own")

        # 4d. Oracle's window and shortcut have Oracle's identity in the taskbar, not Edge's
        shortcut_target(shortcut, exe)
        second = start()
        subprocess.run([str(exe)], timeout=60, env=oracle_env())  # noqa: S603 - a second start opens the window
        step("the taskbar shows Oracle, not Edge", **check_taskbar(exe, shortcut))

        # 5. uninstall while Oracle is running again
        uninstaller = sorted(app_dir.glob("unins*.exe"))[0]
        setup_run(uninstaller, "uninstall.log", "the uninstaller")
        wait_until(lambda: not exe.exists() and second.poll() is not None, 90,
                   "the uninstaller to stop Oracle and remove its program files")
        left = [n for n, there in (("the Start menu shortcut", shortcut.exists()),
                                   ("the start-with-Windows entry", run_value() is not None)) if there]
        if left:
            raise Fail(f"the uninstaller left behind: {', '.join(left)}")
        if not data_dir.is_dir():
            raise Fail(f"the uninstaller removed the data folder {data_dir}; chats and settings must be kept")
        step("uninstalled", kept=str(data_dir))
        summary["ok"] = True
    except Exception as exc:
        summary["ok"] = False
        summary["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        for p in running:
            stop_oracle(p)
        if data_dir is not None and logs.is_dir():  # what the installed Oracle logged
            for extra in (data_dir / "logs").glob("*.log"):
                shutil.copy2(extra, logs / f"oracle-{extra.name}")
        if not summary.get("ok") and logs.is_dir():
            print_log_tails(logs)
    return summary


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
        step("web app", **check_web_app(c))
        step("2.6 code runner", **check_code_runner(args.exe))

        # 2. engine
        t = time.monotonic()
        st = install_engine(c, args.backend)
        step("engine installed", seconds=round(time.monotonic() - t, 1), version=st["engine"].get("version"),
             backend=st["engine"].get("backend"))
        wait_until(lambda: c.ok("GET", "/api/status")["server"].get("state") == "running", 120, "llama-server")
        step("server running")
        step("hardware detected", **check_hardware(c))
        step("quick seal between machines", **check_quick_seal(c))
        if not args.exe:  # (Oracle's own code from this source tree: the built app's is the same)
            step("rpc-server lends this PC to other machines", **check_rpc_server(home))
        step("Oracle's own update check", **check_app_update(c))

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

        # 5. the 2.0 features: test report, tool loop, thinking level, projects, queue
        check_features(c, step, model_id=model_id, source=not args.exe)
        step("2.2 voice typing", **check_voice(c, home))

        if not args.exe:  # (Oracle's own code from this source tree: the built app's is the same)
            step("3.10 speed modes", **check_speed(c, model["id"]))

        # 6. OpenAI passthrough, as another program on this PC uses it (no Origin header, no key)
        check_openai(Client(port, origin=False))
        step("openai passthrough")

        # 7. remote-looking requests must need pairing; a foreign Host is refused
        check_remote_refused(c, port)
        step("remote requests need pairing")

        # 8. an API key works for /v1 only, and stops working once signed out
        check_api_key(c, port)
        step("api key")

        # 9. restart and time launch -> first token. Stopping Oracle must stop llama-server too.
        stop_oracle(proc)
        check_engine_stopped(home)
        step("llama-server stopped with Oracle")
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
        stop_oracle(proc)  # this time while a model is loaded and has just answered
        check_engine_stopped(home)
        step("llama-server stopped with Oracle again")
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
            tail = f.read_text(encoding="utf-8-sig", errors="replace").splitlines()[-lines:]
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
    p.add_argument("--check-builds", action="store_true",
                   help="only check that llama.cpp's newest release has a download for every graphics card")
    p.add_argument("--installer", default="", metavar="SETUP_EXE",
                   help="only test this Oracle-Setup exe: install, upgrade, uninstall (Windows CI machines)")
    args = p.parse_args()
    if args.check_builds:
        try:
            summary = {"ok": True, **check_builds()}
        except Fail as exc:
            summary = {"ok": False, "error": str(exc)}
    elif args.installer:
        summary = check_installer(args.installer, args.logs_out)
    else:
        summary = run(args)
    print(json.dumps(summary, indent=2))
    return 0 if summary.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
