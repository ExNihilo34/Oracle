"""How Oracle starts on the user's always-on Mac (Oracle 3.10, from the native Windows app).

A Mac without a screen is best with Oracle started at login, kept awake and no chat window; one
somebody sits at wants the window. A small helper on that Mac (installed with the native app)
reads and sets exactly those three switches; this asks it over the user's own SSH connection.

Three fixed words can be sent, nothing else. The address is the one line of a file on this PC,
and it must be a private one; signing in and checking the Mac's identity belong to OpenSSH, with
everything that could ask a question or forward something switched off. Nothing it says is logged.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Optional

from oracle import procutil
from oracle.schema import UserError

FIELDS = ("keepAwake", "startAtLogin", "openChatOnStartup")
MODES = {"server": (True, True, False), "interactive": (True, True, True)}
VERBS = ("status", *MODES)
TIMEOUT = 18.0
MAX_ANSWER = 512
HELPER = '/usr/bin/python3 -I "$HOME/Library/Application Support/Oracle/Control-v4.1.0/DelphiHost.py" '
MSG_NOT_SET_UP = "No always-on Mac is set up on this PC."
MSG_FAILED = ("The Mac didn't answer. Check that it is on, and that this PC can sign in to it over SSH. "
              "If you just changed the mode, check again before you rely on it.")
_USER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9._-]{0,31}")
_PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def valid_host(value: str) -> bool:
    """``user@address`` with a private IPv4 address, and never root."""
    user, at, address = value.partition("@")
    if not at or not _USER_RE.fullmatch(user) or user.lower() == "root":
        return False
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return str(ip) == address and any(ip in n for n in _PRIVATE)


def read_host(env: Mapping[str, str] = os.environ) -> str:
    """The Mac's address from the native app's profile, or "" when none is set up."""
    base = env.get("LOCALAPPDATA") or ""
    if sys.platform != "win32" or not base:
        return ""
    path = Path(base) / "Oracle-Windows-v4" / "DelphiHost.txt"
    try:
        if path.is_symlink() or path.stat().st_size > 128:
            return ""
        host = path.read_text(encoding="utf-8-sig").rstrip("\r\n")
    except (OSError, ValueError):
        return ""
    return host if valid_host(host) else ""


def command(host: str, verb: str, env: Mapping[str, str] = os.environ) -> list[str]:
    if verb not in VERBS or not valid_host(host):
        raise ValueError("not a known request")
    ssh = os.path.join(env.get("SystemRoot") or r"C:\Windows", "System32", "OpenSSH", "ssh.exe")
    options = ("BatchMode=yes", "StrictHostKeyChecking=yes", "UpdateHostKeys=no", "ForwardAgent=no",
               "ClearAllForwardings=yes", "ConnectTimeout=4")
    return [ssh, "-F", "none", "-T", "-n", *(x for o in options for x in ("-o", o)), host, HELPER + verb]


def parse(data: bytes) -> dict[str, Any]:
    """The helper's answer: exactly the three switches. ValueError for anything else."""
    if not 0 < len(data) <= MAX_ANSWER:
        raise ValueError("no answer")
    value = json.loads(data.decode("utf-8"))
    if not isinstance(value, dict) or set(value) != set(FIELDS) or any(type(v) is not bool for v in value.values()):
        raise ValueError("an unknown answer")
    now = tuple(value[k] for k in FIELDS)
    return {**value, "mode": next((m for m, want in MODES.items() if want == now), "custom")}


async def _run(args: list[str]) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=procutil.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), TIMEOUT)
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
    if proc.returncode != 0:
        raise ValueError("it failed")
    return out


async def ask(verb: str, *, run: Any = None, host: Optional[str] = None) -> dict[str, Any]:
    """Read ("status") or set ("server", "interactive") how Oracle starts on the Mac."""
    host = read_host() if host is None else host
    if not host:
        raise UserError(MSG_NOT_SET_UP, 404)
    try:
        got = parse(await (run or _run)(command(host, verb)))
    except (OSError, ValueError, asyncio.TimeoutError):
        raise UserError(MSG_FAILED, 502) from None
    if verb != "status" and got["mode"] != verb:
        raise UserError(MSG_FAILED, 502)
    return got
