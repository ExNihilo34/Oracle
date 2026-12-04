"""Tests for the release tooling: packaging/launcher.py (Oracle.exe's entry point and its
``--cleanup-remote`` uninstall mode), packaging/installer.iss, .github/workflows/ci.yml and
tools/e2e_real.py (GitHub API rate limits in CI)."""

from __future__ import annotations

import importlib.util
import io
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from oracle import engine, remote
from oracle.config import Paths

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


launcher = _load("oracle_launcher", ROOT / "packaging" / "launcher.py")
e2e = _load("oracle_e2e_real", ROOT / "tools" / "e2e_real.py")


# ---------------------------------------------------------------------------
# CI: authenticated GitHub API calls in both end-to-end runs
# ---------------------------------------------------------------------------


def _workflow_steps(text: str) -> list[str]:
    """The text of each step (``      - ...`` up to the next step) of every job."""
    steps: list[str] = []
    for line in text.splitlines():
        if re.match(r"^ {6}- ", line):
            steps.append(line + "\n")
        elif steps and (line.startswith("       ") or not line.strip() or line.lstrip().startswith("#")):
            steps[-1] += line + "\n"
        elif steps and not line.startswith("       "):
            steps.append("")  # left the steps list (next job / top-level key)
    return [s for s in steps if s]


def test_ci_end_to_end_runs_authenticate_to_github():
    steps = [s for s in _workflow_steps((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
             if "tools/e2e_real.py" in s]
    assert len(steps) == 2  # from source, and the built Oracle.exe
    for s in steps:
        assert re.search(r"^ {8}env:\n(?: {10}.*\n)*? {10}ORACLE_GITHUB_TOKEN: \$\{\{ secrets\.GITHUB_TOKEN \}\}$",
                         s, re.M), s


class FakeClient:
    """Stands in for e2e_real.Client: each install POST takes the next engine outcome."""

    def __init__(self, outcomes: list[dict]):
        self.outcomes = list(outcomes)
        self.installs = 0
        self.engine: dict = {"state": "missing"}

    def ok(self, method: str, path: str, body: Any = None, timeout: float = 30) -> Any:
        if method == "POST":
            assert path == "/api/engine/install"
            self.installs += 1
            self.engine = self.outcomes.pop(0)
            return {"ok": True}
        assert (method, path) == ("GET", "/api/status")
        return {"engine": dict(self.engine), "server": {}}


def _rate_limit_message() -> str:
    """The message Oracle really shows when GitHub's API limit is used up."""
    err = engine._github_error(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 300)})
    return err.message


READY = {"state": "ready", "version": "b12939", "backend": "cpu"}


def test_e2e_install_waits_for_github_rate_limit_and_retries_once():
    c = FakeClient([{"state": "error", "message": _rate_limit_message()}, READY])
    slept: list[float] = []
    st = e2e.install_engine(c, "cpu", rate_limit_wait=lambda: 120.0, sleep=slept.append)
    assert st["engine"]["state"] == "ready"
    assert c.installs == 2
    assert slept and 120 <= slept[0] <= 130


def test_e2e_install_retries_only_once():
    msg = _rate_limit_message()
    c = FakeClient([{"state": "error", "message": msg}, {"state": "error", "message": msg}, READY])
    with pytest.raises(e2e.Fail, match="engine install failed"):
        e2e.install_engine(c, "cpu", rate_limit_wait=lambda: 1.0, sleep=lambda s: None)
    assert c.installs == 2


def test_e2e_install_does_not_retry_other_failures():
    c = FakeClient([{"state": "error", "message": "Oracle couldn't reach GitHub to look for llama.cpp."}, READY])
    waited: list[bool] = []
    with pytest.raises(e2e.Fail, match="couldn't reach GitHub"):
        e2e.install_engine(c, "cpu", rate_limit_wait=lambda: waited.append(True) or 1.0, sleep=lambda s: None)
    assert c.installs == 1 and not waited


def test_e2e_install_gives_up_when_the_limit_resets_too_late():
    c = FakeClient([{"state": "error", "message": _rate_limit_message()}, READY])
    with pytest.raises(e2e.Fail, match="limit resets in 50 min"):
        e2e.install_engine(c, "cpu", rate_limit_wait=lambda: 50 * 60.0, sleep=lambda s: pytest.fail("slept"))
    assert c.installs == 1


class _Resp(io.BytesIO):
    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def _opener(limits: dict[str, dict]):
    """Fake urlopen for GET /rate_limit: limits keyed by "token" / "anon" (missing = network error)."""
    seen: list[tuple[str, str]] = []

    def opener(req, timeout=None):
        auth = req.get_header("Authorization") or ""
        seen.append((req.full_url, auth))
        core = limits.get("token" if auth else "anon")
        if core is None:
            raise OSError("network down")
        return _Resp(json.dumps({"resources": {"core": core}}).encode())

    opener.seen = seen  # type: ignore[attr-defined]
    return opener


def test_github_rate_limit_wait():
    now = lambda: 1000.0  # noqa: E731
    used_up = {"limit": 60, "remaining": 0, "reset": 1300}
    fine = {"limit": 1000, "remaining": 990, "reset": 4600}
    op = _opener({"token": fine, "anon": used_up})
    assert e2e.github_rate_limit_wait("tok", opener=op, now=now) == 300.0
    assert op.seen == [("https://api.github.com/rate_limit", "Bearer tok"), ("https://api.github.com/rate_limit", "")]
    assert e2e.github_rate_limit_wait("", opener=_opener({"anon": fine}), now=now) is None
    assert e2e.github_rate_limit_wait("", opener=_opener({}), now=now) is None  # can't tell: no wait
    assert e2e.github_rate_limit_wait("t", opener=_opener({"token": used_up, "anon": used_up}), now=now) == 300.0


# ---------------------------------------------------------------------------
# Uninstall: remove Oracle's Tailscale Serve share
# ---------------------------------------------------------------------------


def _iss_section(name: str) -> list[str]:
    text = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    m = re.search(rf"^\[{re.escape(name)}\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S)
    assert m, name
    return [ln for ln in m.group(1).splitlines() if ln.strip() and not ln.lstrip().startswith(";")]


def _iss_entry(line: str) -> dict[str, str]:
    out = {}
    for part in line.split(";"):
        k, _, v = part.strip().partition(":")
        out[k.strip()] = v.strip().strip('"')
    return out


def test_uninstaller_removes_oracles_tailscale_share_after_stopping_oracle():
    entries = [_iss_entry(ln) for ln in _iss_section("UninstallRun")]
    kill = next(i for i, e in enumerate(entries) if e["Filename"].endswith("taskkill.exe"))
    cleanup = next(i for i, e in enumerate(entries) if e.get("Parameters") == launcher.CLEANUP_REMOTE)
    assert kill < cleanup  # a running Oracle can't share itself again afterwards
    e = entries[cleanup]
    assert e["Filename"] == r"{app}\Oracle.exe"
    flags = e["Flags"].split()
    assert "runhidden" in flags and "waituntilterminated" in flags
    assert e.get("RunOnceId")
    # Never a blanket `tailscale serve ... off`: it could remove something else the user shares.
    assert not any("tailscale" in x["Filename"].lower() for x in entries)


FAKE_TS = r'''
import json, os, sys
args = sys.argv[1:]
d = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(d, "calls.log"), "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\n")
serve = os.path.join(d, "serve.json")
if args == ["status", "--json"]:
    print(json.dumps({"BackendState": "Running", "Self": {"DNSName": "pc.tail1234.ts.net.",
                      "TailscaleIPs": ["100.101.102.103"]}, "CertDomains": ["pc.tail1234.ts.net"]}))
elif args == ["serve", "status", "--json"]:
    print(open(serve, encoding="utf-8").read() if os.path.exists(serve) else "{}")
elif args == ["serve", "--https=443", "off"]:
    if os.path.exists(serve):
        os.remove(serve)
else:
    sys.stderr.write("unexpected command\n")
    sys.exit(2)
'''


class ScriptTailscale(remote.Tailscale):
    def _command(self, exe: str, args):  # run the fake CLI with this Python
        return [sys.executable, exe, *args]


def _setup(tmp_path: Path, port: Any, target: str | None) -> tuple[Paths, ScriptTailscale, Path]:
    home = tmp_path / "home"
    home.mkdir()
    paths = Paths.at(home)
    if port is not None:
        paths.config.write_text(json.dumps({"port": port}), encoding="utf-8")
    ts_dir = tmp_path / "ts"
    ts_dir.mkdir()
    script = ts_dir / "tailscale.py"
    script.write_text(FAKE_TS, encoding="utf-8")
    if target:
        (ts_dir / "serve.json").write_text(json.dumps({
            "TCP": {"443": {"HTTPS": True}},
            "Web": {"pc.tail1234.ts.net:443": {"Handlers": {"/": {"Proxy": target}}}}}), encoding="utf-8")
    return paths, ScriptTailscale(str(script)), ts_dir


def _calls(ts_dir: Path) -> list[list[str]]:
    log = ts_dir / "calls.log"
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def test_cleanup_remote_removes_the_share_for_oracles_configured_port(tmp_path):
    paths, ts, ts_dir = _setup(tmp_path, 9123, "http://127.0.0.1:9123")
    assert launcher.cleanup_remote(ts, paths) == 0
    assert ["serve", "--https=443", "off"] in _calls(ts_dir)
    assert not (ts_dir / "serve.json").exists()
    assert not any("funnel" in c for c in _calls(ts_dir))


def test_cleanup_remote_uses_the_default_port_without_a_config(tmp_path):
    paths, ts, ts_dir = _setup(tmp_path, None, "http://127.0.0.1:8484")
    assert launcher.cleanup_remote(ts, paths) == 0
    assert ["serve", "--https=443", "off"] in _calls(ts_dir)


@pytest.mark.parametrize("target", ["http://127.0.0.1:8484", "http://127.0.0.1:3000", "https://example.com"])
def test_cleanup_remote_leaves_other_shares_alone(tmp_path, target):
    paths, ts, ts_dir = _setup(tmp_path, 9123, target)  # Oracle used port 9123, not 8484
    assert launcher.cleanup_remote(ts, paths) == 0
    assert ["serve", "--https=443", "off"] not in _calls(ts_dir)
    assert (ts_dir / "serve.json").exists()


def test_cleanup_remote_without_tailscale_or_a_share(tmp_path):
    paths, ts, ts_dir = _setup(tmp_path, 8484, None)
    assert launcher.cleanup_remote(ts, paths) == 0
    assert ["serve", "--https=443", "off"] not in _calls(ts_dir)
    missing = ScriptTailscale(str(tmp_path / "no-such-dir" / "tailscale.py"))
    missing._command = lambda exe, args: [str(tmp_path / "no-such-dir" / "tailscale"), *args]  # type: ignore[method-assign]
    assert launcher.cleanup_remote(missing, paths) == 0


def test_cleanup_remote_never_raises(tmp_path):
    class Broken(remote.Tailscale):
        async def status(self):
            raise RuntimeError("boom")

    paths, _, _ = _setup(tmp_path, 8484, None)
    assert launcher.cleanup_remote(Broken("x"), paths) == 1


def test_launcher_cleanup_flag_does_not_start_oracle(monkeypatch):
    import oracle.main

    monkeypatch.setattr(oracle.main, "main", lambda argv=None: pytest.fail("Oracle started"))
    monkeypatch.setattr(launcher, "cleanup_remote", lambda: 7)
    assert launcher.run(["--cleanup-remote"]) == 7

    started: list[Any] = []
    monkeypatch.setattr(oracle.main, "main", lambda argv=None: started.append(argv) or 0)
    assert launcher.run(["--no-window"]) == 0
    assert started == [["--no-window"]]


# ---------------------------------------------------------------------------
# CI: web tests, the smoke test's Python, permissions; e2e passes the GitHub token on
# ---------------------------------------------------------------------------


def _ci_text() -> str:
    return (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def _ci_jobs(text: str) -> dict[str, str]:
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _job_permissions(job: str) -> dict[str, str]:
    m = re.search(r"^ {4}permissions:\n((?: {6}\S+: \S+\n)+)", job, re.M)
    return dict(re.findall(r"^ {6}(\S+): (\S+)$", m.group(1), re.M)) if m else {}


def test_ci_runs_the_web_unit_tests_by_file():
    steps = [s for s in _workflow_steps(_ci_text()) if "node --test" in s]
    assert steps
    for s in steps:
        assert "node --test tests/web/*.test.mjs" in s  # Node 22 refuses a folder
        assert "shell: bash" in s  # bash expands the glob


def test_ci_smoke_test_uses_the_python_that_has_the_requirements():
    text = _ci_text()
    assert re.search(r"^ {6}- uses: actions/setup-python@\S+\n {8}id: py$", text, re.M)
    smoke = next(s for s in _workflow_steps(text) if "node tests/web/smoke.mjs" in s)
    assert "ORACLE_PYTHON: ${{ steps.py.outputs.python-path }}" in smoke


def test_ci_permissions_are_read_only_except_for_the_release():
    text = _ci_text()
    assert re.search(r"^permissions:\n  contents: read\n", text, re.M)
    jobs = _ci_jobs(text)
    assert set(jobs) >= {"linux", "windows", "release"}
    for name, job in jobs.items():
        if name == "release":
            assert _job_permissions(job) == {"contents": "write"}
        else:
            assert _job_permissions(job) in ({}, {"contents": "read"}), name


def test_e2e_passes_the_github_token_on_to_oracle(monkeypatch, tmp_path):
    assert e2e.TOKEN_ENV == engine.GITHUB_TOKEN_ENV
    assert e2e.oracle_env({"PATH": "/bin", e2e.TOKEN_ENV: "  ghp_x\n"}) == {"PATH": "/bin", e2e.TOKEN_ENV: "ghp_x"}
    assert e2e.oracle_env({"PATH": "/bin", e2e.TOKEN_ENV: "  "}) == {"PATH": "/bin"}
    assert e2e.oracle_env({"PATH": "/bin"}) == {"PATH": "/bin"}

    started: dict[str, Any] = {}
    monkeypatch.setenv(e2e.TOKEN_ENV, "ghp_y")
    monkeypatch.setattr(e2e.subprocess, "Popen", lambda cmd, **kw: started.update(kw, cmd=cmd) or object())
    e2e.start_oracle(None, tmp_path, 1234)
    started["stdout"].close()
    assert started["env"][e2e.TOKEN_ENV] == "ghp_y"
    assert started["cmd"][-5:] == ["--home", str(tmp_path), "--port", "1234", "--verbose"]
