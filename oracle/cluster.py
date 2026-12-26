"""Machines: other computers that lend this one their memory, so bigger models fit (Oracle 2.9).

Every machine runs Oracle. A machine that *lends* itself (Settings → Machines → "Let my other
machines use this one") answers on the home network:

* UDP ``CLUSTER_PORT`` (8486): a "who is there?" broadcast (``ASK``) gets its id, name and system,
  so another machine can list it.
* TCP ``CLUSTER_PORT``: the machines API (``/cluster/...``, JSON). ``hello`` and ``pair`` are
  open; every other request is signed with the key the two machines agreed on when they paired
  (``sign_request``), and so is every answer.
* TCP ``CLUSTER_PORT + 1`` (8487): llama.cpp's RPC protocol, after a handshake in which both
  ends prove they hold that key (``tunnel_*``). Behind it llama.cpp's ``rpc-server`` listens on
  127.0.0.1 only: it has no password of its own and must never be reachable from the network.

The machine you chat on *uses* the others. For each paired machine it keeps a relay on
127.0.0.1:<port>; llama-server is started with ``--rpc 127.0.0.1:<port>,...`` for a model that
runs across the machines, and the relay does the handshake and then passes the bytes through.
A lending machine serves one machine at a time ("busy" otherwise), with the llama.cpp build of
that machine (the RPC protocol changes between builds): it installs that build by itself.

Pairing: the lending machine shows a six-digit code for 10 minutes (``PairingWindow``). The two
machines run SPAKE2 (a password-authenticated key exchange, in RFC 3526 group 14) with that code,
so someone listening learns nothing, and even a machine that places itself in the middle can only
test one guess of the code per attempt; the machine where the code was typed proves it knows the
code first, and five wrong codes close the window. See docs/dev/MACHINES.md.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import struct
import sys
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union

import aiohttp
from aiohttp import web

from oracle import procutil, seal, serverstart
from oracle.config import write_bytes_atomic
from oracle.schema import Hardware, UserError

log = logging.getLogger(__name__)

PROTOCOL = 1
CLUSTER_PORT = 8486  # TCP: the machines API; UDP: answers to "who is there?"
TUNNEL_OFFSET = 1  # the RPC tunnel listens on CLUSTER_PORT + 1
ASK = {"oracle": PROTOCOL, "ask": True}
PAIR_SECONDS = 600  # how long a pairing code works
PAIR_FAILURES = 5  # wrong codes before the window closes
POLL_SECONDS = 5.0  # how often the machine you chat on asks the others how they are
# Oracle 3.1, the connection check: how long a paired machine takes to answer a bare TCP
# connection (one trip there and back, no work on either side).
PING_SECONDS = 30.0  # how often it is measured
PING_TRIES = 3  # connections per measurement: the quickest counts (the others met a busy moment)
PING_KEEP = 8  # measurements kept: their median is "the delay"
PING_MIN = 3  # measurements before a connection is called slow
BETTER_SECONDS = 120.0  # between two looks for a quicker way to a machine (a cable plugged in while Wi-Fi is in use)
BETTER_FROM_MS = 1.0  # ... and only for a connection slower than this: a cable is quicker already
# A cable between two machines at home answers in well under a millisecond; Wi-Fi rarely under
# two, and unevenly. Between the two marks a connection keeps the class it had.
SLOW_MS = 2.5
QUICK_MS = 1.5
POLL_TIMEOUT = 4.0
LIVE_TIMEOUT = 3.0  # Oracle 3.0: a live monitor reading from another machine
LIVE_CACHE = 1.0  # (seconds a reading of another machine is handed out again)
SIGN_WINDOW = 300  # seconds a signed request is good for (machines' clocks may differ a little)
TUNNEL_HANDSHAKE_SECONDS = 60.0  # the lending machine may first have to start rpc-server
RPC_START_SECONDS = 30.0
RPC_IDLE_SECONDS = 600.0  # rpc-server is stopped when no machine used it for this long
MAX_FRAME = 64 * 1024
MAX_BODY = 256 * 1024
RELAY_CHUNK = 256 * 1024
TUNNEL_BUFFER = 4 * RELAY_CHUNK
NAME_MAX = 60

MSG_NOT_LENDING = ("{name} doesn't lend itself yet. On {name}, open Settings → Machines and switch on "
                   "“Let my other machines use this one”.")
MSG_NO_CODE = ("{name} isn't showing a pairing code. On {name}, open Settings → Machines and press "
               "“Show pairing code”, then type that code here.")
MSG_WRONG_CODE = "That code isn't right. Check the code shown on {name} and try again."
MSG_WINDOW_CLOSED = ("Too many wrong codes. On {name}, press “Show pairing code” again for a new code.")
MSG_UNREACHABLE = ("Oracle couldn't reach {address}. Check that the other machine is on, runs Oracle "
                   "and is on the same network.")
MSG_NOT_ORACLE = "Something answered at {address}, but it isn't Oracle."
MSG_SELF = "That is this machine. Type the address of another machine."
MSG_BAD_ADDRESS = "Type the other machine's address, for example 192.168.1.20 or mac-mini.local."
MSG_OLD_PROTOCOL = ("{name} runs another version of Oracle that can't pair with this one. Update Oracle "
                    "on both machines.")

# RFC 3526, group 14 (2048-bit MODP), used for SPAKE2 (pairing with a short code); tests/test_cluster.py
# checks it against the RFC's formula.
DH_P = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F1437"
    "4FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF05"
    "98DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB"
    "9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF695581718"
    "3995497CEA956AE515D2261898FA051015728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)
DH_G = 2  # (p is 7 mod 8: 2 generates the subgroup of prime order Q)
DH_Q = (DH_P - 1) // 2
DH_BYTES = 256

_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_HEX_RE = re.compile(r"^[0-9a-f]+$")
RPC_SERVER_NAMES = ("ggml-rpc-server", "llama-rpc-server", "rpc-server")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def os_key(platform: str = sys.platform) -> str:
    if platform.startswith("win"):
        return "windows"
    if platform == "darwin":
        return "macos"
    return "linux"


def default_name() -> str:
    """This computer's own name: the Mac's Computer Name, Windows' computer name, the host name."""
    if sys.platform == "darwin":
        with contextlib.suppress(Exception):
            res = procutil.run(["scutil", "--get", "ComputerName"], timeout=5)
            if res.returncode == 0 and res.stdout.strip():
                return clean_name(res.stdout)
    if sys.platform == "win32" and os.environ.get("COMPUTERNAME"):
        return clean_name(os.environ["COMPUTERNAME"])
    host = socket.gethostname().split(".")[0]
    return clean_name(host) or "This computer"


def clean_name(value: Any) -> str:
    """A machine name as shown: one line, no control characters, at most NAME_MAX characters."""
    if not isinstance(value, str):
        return ""
    text = "".join(ch if ch.isprintable() else " " if ch.isspace() else "" for ch in value)
    return " ".join(text.split())[:NAME_MAX]


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: Any) -> bytes:
    if not isinstance(text, str):
        return b""
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return b""


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_ID_RE.match(value))


def new_id() -> str:
    return secrets.token_hex(16)


def code_digits(code: Any) -> str:
    """The six digits of a typed code ("482 913", "482-913" and "482913" are the same); "" if none."""
    if not isinstance(code, str):
        return ""
    digits = "".join(ch for ch in code if ch.isdigit())
    return digits if len(digits) == 6 and digits.isascii() else ""


def format_code(code: str) -> str:
    return f"{code[:3]} {code[3:]}"


def parse_address(text: Any, default_port: int = CLUSTER_PORT) -> tuple[str, int]:
    """(host, port) from what someone typed: "192.168.1.20", "mac-mini.local:8486", "[fe80::1]:8486",
    "http://192.168.1.20:8486/". Raises UserError when it can't be an address."""
    if not isinstance(text, str):
        raise UserError(MSG_BAD_ADDRESS)
    t = text.strip()
    t = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", t).split("/", 1)[0].strip()
    if not t or len(t) > 255 or any(ch.isspace() for ch in t) or "@" in t:
        raise UserError(MSG_BAD_ADDRESS)
    host, port = t, default_port
    if t.startswith("["):
        end = t.find("]")
        if end < 0:
            raise UserError(MSG_BAD_ADDRESS)
        host, rest = t[1:end], t[end + 1:]
        if rest:
            if not rest.startswith(":") or not (rest[1:].isascii() and rest[1:].isdigit()):
                raise UserError(MSG_BAD_ADDRESS)
            port = int(rest[1:])
    elif t.count(":") == 1:
        host, _, p = t.partition(":")
        if not (p.isascii() and p.isdigit()):
            raise UserError(MSG_BAD_ADDRESS)
        port = int(p)
    if not (0 < port < 65536):
        raise UserError(MSG_BAD_ADDRESS)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9-]{0,62})(\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}))*\.?", host):
            raise UserError(MSG_BAD_ADDRESS) from None
    return host, port


def _url_host(host: str) -> str:
    return f"[{host}]" if ":" in host else host


# ---------------------------------------------------------------------------
# Keys: Diffie-Hellman, HKDF, proofs, signed requests
# ---------------------------------------------------------------------------


def _hash_to_group(label: bytes) -> int:
    """A group element nobody knows the discrete logarithm of (squared: in the order-Q subgroup)."""
    h = int.from_bytes(hashlib.shake_256(b"oracle-spake2-v1|" + label).digest(DH_BYTES + 32), "big") % DH_P
    return pow(h, 2, DH_P)


SPAKE_M = _hash_to_group(b"M")  # masks the half of the machine where the code is typed
SPAKE_N = _hash_to_group(b"N")  # masks the half of the lending machine


def in_group(value: Any) -> bool:
    """A usable element of the order-Q subgroup (not 0, 1 or p-1)."""
    return isinstance(value, int) and 1 < value < DH_P - 1 and pow(value, DH_Q, DH_P) == 1


def code_scalar(code: str) -> int:
    """The pairing code as a number for SPAKE2."""
    return int.from_bytes(hkdf(code.encode("ascii"), b"oracle-pair-code", b"w", 64), "big") % DH_Q


def spake_half(w: int, mask: int) -> tuple[int, int]:
    """(private, public) for SPAKE2: public = g^x * mask^w. Without the code, the public half says
    nothing about it, and a machine in the middle can test one guess per attempt, not all of them."""
    x = secrets.randbelow(DH_Q - 2) + 2
    return x, pow(DH_G, x, DH_P) * pow(mask, w, DH_P) % DH_P


def spake_shared(x: int, w: int, theirs: int, their_mask: int) -> bytes:
    """The value both machines end up with (g^xy) when they used the same code."""
    if not in_group(theirs):
        raise ValueError("bad public value")
    unmasked = theirs * pow(pow(their_mask, w, DH_P), -1, DH_P) % DH_P
    shared = pow(unmasked, x, DH_P)
    if shared in (0, 1, DH_P - 1):
        raise ValueError("bad shared value")
    return shared.to_bytes(DH_BYTES, "big")


def int_to_hex(value: int) -> str:
    return format(value, "x")


def hex_to_int(text: Any) -> int:
    if not isinstance(text, str) or not text or len(text) > 2 * DH_BYTES or not _HEX_RE.match(text):
        return 0
    return int(text, 16)


def hkdf(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """HKDF-SHA256 (RFC 5869)."""
    prk = hmac.new(salt or bytes(32), ikm, hashlib.sha256).digest()
    out, block, counter = b"", b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        out += block
        counter += 1
    return out[:length]


def pair_transcript(user_id: str, helper_id: str, a_hex: str, b_hex: str) -> bytes:
    return f"oracle-pair-v{PROTOCOL}|{user_id}|{helper_id}|{a_hex}|{b_hex}".encode("ascii")


def pair_keys(shared: bytes, w: int, transcript: bytes) -> tuple[bytes, bytes]:
    """(key for the two proofs, the key the machines keep) from the SPAKE2 value and the code."""
    okm = hkdf(shared, w.to_bytes(DH_BYTES, "big"), transcript, 64)
    return okm[:32], okm[32:]


def proof(key: bytes, label: str, data: bytes) -> str:
    return hmac.new(key, label.encode("ascii") + b"|" + data, hashlib.sha256).hexdigest()


def proof_ok(key: bytes, label: str, data: bytes, given: Any) -> bool:
    return isinstance(given, str) and hmac.compare_digest(proof(key, label, data), given)


def body_hash(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def sign_request(secret: bytes, method: str, path: str, stamp: str, nonce: str, body: bytes) -> str:
    data = f"{method.upper()}|{path}|{stamp}|{nonce}|{body_hash(body)}".encode("ascii")
    return proof(secret, "request", data)


def sign_reply(secret: bytes, nonce: str, body: bytes) -> str:
    return proof(secret, "reply", f"{nonce}|{body_hash(body)}".encode("ascii"))


class NonceCache:
    """Nonces seen in the last ``SIGN_WINDOW`` x 2 seconds, so a signed request can't be sent twice."""

    def __init__(self, limit: int = 4096):
        self._seen: OrderedDict[str, float] = OrderedDict()
        self.limit = limit

    def fresh(self, nonce: str, now: float) -> bool:
        horizon = now - 2 * SIGN_WINDOW
        while self._seen and next(iter(self._seen.values())) < horizon:
            self._seen.popitem(last=False)
        if nonce in self._seen:
            return False
        if len(self._seen) >= self.limit:
            # Full of nonces that are still valid: forgetting one would let its request be sent
            # again, so this request waits for a quieter moment instead (the sender retries).
            return False
        self._seen[nonce] = now
        return True


# ---------------------------------------------------------------------------
# The paired machines (machines.json)
# ---------------------------------------------------------------------------


@dataclass
class Helper:
    """A machine this one may use (it lends itself to this one)."""

    id: str
    name: str
    address: str
    port: int
    secret: bytes
    os: str = ""
    paired_at: str = ""
    enabled: bool = True

    def as_json(self) -> dict[str, Any]:
        return {"name": self.name, "address": self.address, "port": self.port, "secret": _b64(self.secret),
                "os": self.os, "pairedAt": self.paired_at, "enabled": self.enabled}


@dataclass
class User:
    """A machine that may use this one."""

    id: str
    name: str
    secret: bytes
    os: str = ""
    paired_at: str = ""
    # Oracle 3.0, chats from here: the token of the paired device that machine's Oracle uses for
    # this machine's chats ("" until it first asks), and that device's id in devices.json.
    home_token: str = ""
    home_device: str = ""

    def as_json(self) -> dict[str, Any]:
        out = {"name": self.name, "secret": _b64(self.secret), "os": self.os, "pairedAt": self.paired_at}
        if self.home_token and self.home_device:
            out["homeToken"], out["homeDevice"] = self.home_token, self.home_device
        return out


class Store:
    """``machines.json``: this machine's id and the keys of the machines it paired with.

    Holds secrets: never sent to a page. A file that can't be read is set aside (``.broken``) and
    Oracle starts without paired machines rather than not at all."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.id = ""
        self.helpers: dict[str, Helper] = {}
        self.users: dict[str, User] = {}
        # True when machines.json is there but couldn't be read at the start: nothing is written
        # to it in this run (the pairings in it come back with the next start).
        self.frozen = False

    def load(self) -> None:
        """Read machines.json. A file that is there but can't be read now (another program has it
        open) raises OSError after a few tries: it is never replaced then, since that would
        forget every pairing and give this machine a new id. A file whose content is broken is
        set aside (machines.json.broken) and Oracle starts without paired machines."""
        raw: Any = None
        text: Optional[str] = None
        for attempt in range(5):
            try:
                text = self.path.read_text(encoding="utf-8")
                break
            except FileNotFoundError:
                break
            except UnicodeDecodeError:
                text = "\ufffd"  # (broken content: set aside below)
                break
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(0.2)
        if text is not None:
            try:
                raw = json.loads(text)
            except (ValueError, RecursionError) as e:
                raw = e
            if not isinstance(raw, dict):
                log.warning("machines.json can't be read (%s); starting without paired machines",
                            raw if isinstance(raw, Exception) else "not an object")
                with contextlib.suppress(OSError):
                    os.replace(self.path, self.path.with_suffix(".json.broken"))
        data = raw if isinstance(raw, dict) else {}
        self.id = data.get("id") if _is_id(data.get("id")) else new_id()
        self.helpers, self.users = {}, {}
        for hid, h in (data.get("helpers") or {}).items() if isinstance(data.get("helpers"), dict) else ():
            secret = _unb64(h.get("secret")) if isinstance(h, dict) else b""
            if not _is_id(hid) or len(secret) != 32 or not isinstance(h.get("address"), str):
                continue
            port = h.get("port") if isinstance(h.get("port"), int) and 0 < h.get("port") < 65536 else CLUSTER_PORT
            self.helpers[hid] = Helper(id=hid, name=clean_name(h.get("name")) or "Machine", address=h["address"],
                                       port=port, secret=secret, os=str(h.get("os") or ""),
                                       paired_at=str(h.get("pairedAt") or ""), enabled=h.get("enabled") is not False)
        for uid, u in (data.get("users") or {}).items() if isinstance(data.get("users"), dict) else ():
            secret = _unb64(u.get("secret")) if isinstance(u, dict) else b""
            if not _is_id(uid) or len(secret) != 32:
                continue
            token, device = u.get("homeToken"), u.get("homeDevice")
            ok = isinstance(token, str) and isinstance(device, str) and token.isascii() and device.isascii() \
                and 0 < len(token) <= 128 and 0 < len(device) <= 64
            self.users[uid] = User(id=uid, name=clean_name(u.get("name")) or "Machine", secret=secret,
                                   os=str(u.get("os") or ""), paired_at=str(u.get("pairedAt") or ""),
                                   home_token=token if ok else "", home_device=device if ok else "")
        if not isinstance(raw, dict) or raw.get("id") != self.id:
            self.save()

    def save(self) -> None:
        if self.frozen:
            log.warning("machines.json couldn't be read at the start: not writing it in this run")
            return
        data = {"version": 1, "id": self.id,
                "helpers": {k: v.as_json() for k, v in sorted(self.helpers.items())},
                "users": {k: v.as_json() for k, v in sorted(self.users.items())}}
        write_bytes_atomic(self.path, (json.dumps(data, indent=2) + "\n").encode("utf-8"))
        if sys.platform != "win32":
            with contextlib.suppress(OSError):
                os.chmod(self.path, 0o600)


# ---------------------------------------------------------------------------
# Pairing (on the lending machine)
# ---------------------------------------------------------------------------


class PairError(UserError):
    """A pairing attempt that failed; ``left`` = wrong codes still allowed (None: not about the code)."""

    def __init__(self, message: str, status: int = 403, left: Optional[int] = None):
        super().__init__(message, status)
        self.left = left


@dataclass
class PairingWindow:
    """The pairing code a lending machine shows, and its Diffie-Hellman half, for PAIR_SECONDS."""

    code: str = ""
    session: str = ""
    private: int = 0
    public: int = 0
    until: float = 0.0
    failures: int = 0
    clock: Callable[[], float] = field(default=time.monotonic, repr=False)

    def open(self) -> str:
        """A new code (and SPAKE2 half). Takes a few milliseconds: may run in a thread."""
        code = f"{secrets.randbelow(10 ** 6):06d}"
        private, public = spake_half(code_scalar(code), SPAKE_N)
        self.code, self.session, self.private, self.public = code, secrets.token_hex(8), private, public
        self.until = self.clock() + PAIR_SECONDS
        self.failures = 0
        return self.code

    def close(self) -> None:
        self.code, self.session, self.private, self.public, self.until, self.failures = "", "", 0, 0, 0.0, 0

    def active(self) -> bool:
        if self.code and self.clock() >= self.until:
            self.close()
        return bool(self.code)

    def seconds_left(self) -> int:
        return max(0, int(self.until - self.clock())) if self.active() else 0

    def offer(self) -> Optional[dict[str, str]]:
        """What hello shows while the window is open: the session and this machine's SPAKE2 half."""
        if not self.active():
            return None
        return {"session": self.session, "B": int_to_hex(self.public)}

    def accept(self, *, session: Any, a_hex: Any, given: Any, user_id: str, my_id: str,
               my_name: str) -> tuple[bytes, str]:
        """Check a pairing attempt. Returns (the key to keep, this machine's proof) or raises PairError."""
        if not self.active() or session != self.session:
            raise PairError(MSG_NO_CODE.format(name=my_name), 409)
        a = hex_to_int(a_hex)
        w = code_scalar(self.code)
        try:
            shared = spake_shared(self.private, w, a, SPAKE_M)
        except ValueError:
            raise PairError("The other machine sent something Oracle can't use. Try again.", 400) from None
        transcript = pair_transcript(user_id, my_id, int_to_hex(a), int_to_hex(self.public))
        confirm, secret = pair_keys(shared, w, transcript)
        if not proof_ok(confirm, "user", transcript, given):
            self.failures += 1
            left = PAIR_FAILURES - self.failures
            if left <= 0:
                self.close()
                raise PairError(MSG_WINDOW_CLOSED.format(name=my_name), 403, 0)
            raise PairError(MSG_WRONG_CODE.format(name=my_name), 403, left)
        mine = proof(confirm, "helper", transcript)
        self.close()
        return secret, mine


# ---------------------------------------------------------------------------
# Finding machines on the home network
# ---------------------------------------------------------------------------


def broadcast_addresses(ipv4s: list[str]) -> list[str]:
    """Where a "who is there?" goes: the limited broadcast plus each network's own broadcast
    address (/24 is assumed for private addresses, /16 for link-local ones such as a
    Thunderbolt cable between two Macs)."""
    out = ["255.255.255.255"]
    for text in ipv4s:
        try:
            ip = ipaddress.IPv4Address(text)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_multicast or ip.is_unspecified:
            continue
        prefix = 16 if ip.is_link_local else 24
        net = ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False)
        out.append(str(net.broadcast_address))
    return list(dict.fromkeys(out))


def parse_answer(data: bytes, source: str) -> Optional[dict[str, Any]]:
    """A lending machine's answer to ASK as listed: id, name, os, version, address, port."""
    if len(data) > MAX_FRAME:
        return None
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(obj, dict) or obj.get("oracle") != PROTOCOL or not _is_id(obj.get("id")):
        return None
    port = obj.get("port")
    if not isinstance(port, int) or not 0 < port < 65536:
        return None
    return {"id": obj["id"], "name": clean_name(obj.get("name")) or "Machine", "os": str(obj.get("os") or "")[:16],
            "version": str(obj.get("version") or "")[:32], "address": source, "port": port,
            "pairing": obj.get("pairing") is True}


class _Responder(asyncio.DatagramProtocol):
    def __init__(self, answer: Callable[[], dict[str, Any]]):
        self.answer = answer
        self.transport: Optional[asyncio.DatagramTransport] = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        if len(data) > 512 or self.transport is None:
            return
        try:
            obj = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return
        if not isinstance(obj, dict) or obj.get("oracle") != PROTOCOL or obj.get("ask") is not True:
            return
        with contextlib.suppress(OSError):
            self.transport.sendto(json.dumps(self.answer()).encode("utf-8"), addr)


class _Collector(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.found: dict[str, dict[str, Any]] = {}
        # Every (address, port) that answered for an id: anyone on the network can answer with a
        # paired machine's id (it is no secret), so a new address is only taken once that
        # machine's signature proves it (Cluster._proven_at).
        self.seen: dict[str, list[tuple[str, int]]] = {}

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        answer = parse_answer(data, addr[0])
        if answer is not None:
            self.found.setdefault(answer["id"], answer)
            where = self.seen.setdefault(answer["id"], [])
            if (answer["address"], answer["port"]) not in where and len(where) < 8:
                where.append((answer["address"], answer["port"]))

    def error_received(self, exc: Exception) -> None:  # e.g. ICMP "port unreachable"
        log.debug("machine search: %s", exc)


async def discover(port: int = CLUSTER_PORT, *, seconds: float = 1.5,
                   addresses: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """Ask the home network who lends itself; the answers that came within ``seconds``."""
    loop = asyncio.get_running_loop()
    if addresses is None:
        addresses = broadcast_addresses(await asyncio.to_thread(local_ipv4s))
    try:
        transport, proto = await loop.create_datagram_endpoint(
            _Collector, local_addr=("0.0.0.0", 0), allow_broadcast=True)
    except OSError as e:
        log.info("machine search: no UDP socket (%s)", e)
        return []
    try:
        data = json.dumps(ASK).encode("utf-8")
        for _ in range(2):  # (a broadcast can get lost on Wi-Fi)
            for addr in addresses:
                with contextlib.suppress(OSError):
                    transport.sendto(data, (addr, port))
            await asyncio.sleep(seconds / 2)
    finally:
        transport.close()
    for a in proto.found.values():
        a["candidates"] = list(proto.seen.get(a["id"]) or [(a["address"], a["port"])])
    return sorted(proto.found.values(), key=lambda a: (a["name"].lower(), a["id"]))


def local_ipv4s() -> list[str]:
    """This machine's IPv4 addresses on its networks (not 127.x). May block briefly."""
    from oracle import remote  # (remote imports a lot; only needed here)
    with contextlib.suppress(Exception):
        return remote.all_ipv4s()
    return []


def shown_addresses() -> list[str]:
    """The addresses to type on another machine: home network ones first. May block briefly."""
    from oracle import remote
    with contextlib.suppress(Exception):
        lan = remote.lan_addresses()
        rest = [ip for ip in remote.all_ipv4s() if ip not in lan and not ip.startswith("169.254.")]
        return (lan + rest)[:4]
    return []


# ---------------------------------------------------------------------------
# Signed HTTP between machines
# ---------------------------------------------------------------------------


class PeerError(Exception):
    """A request to another machine failed; ``message`` is for people."""

    def __init__(self, message: str, *, status: int = 0, code: str = ""):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


async def _read_json(resp: aiohttp.ClientResponse) -> tuple[bytes, Any]:
    body = await resp.content.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise PeerError("The other machine sent too much.")
    try:
        return body, json.loads(body.decode("utf-8")) if body else {}
    except (UnicodeDecodeError, ValueError):
        return body, None


async def signed_call(session: aiohttp.ClientSession, helper: Helper, my_id: str, path: str,
                      payload: Optional[dict[str, Any]] = None, *, timeout: float = POLL_TIMEOUT) -> dict[str, Any]:
    """POST ``payload`` to ``helper``'s machines API, signed; its signed JSON answer. Raises PeerError."""
    body = json.dumps(payload or {}, separators=(",", ":")).encode("utf-8")
    stamp, nonce = str(int(time.time())), secrets.token_hex(12)
    headers = {"Content-Type": "application/json", "X-Oracle-Id": my_id, "X-Oracle-Time": stamp,
               "X-Oracle-Nonce": nonce,
               "X-Oracle-Proof": sign_request(helper.secret, "POST", path, stamp, nonce, body)}
    url = f"http://{_url_host(helper.address)}:{helper.port}{path}"
    try:
        async with session.post(url, data=body, headers=headers,
                                timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            raw, obj = await _read_json(resp)
            if resp.status != 200:
                msg = obj.get("error") if isinstance(obj, dict) and isinstance(obj.get("error"), str) else ""
                raise PeerError(msg or f"{helper.name} answered {resp.status}.", status=resp.status,
                                code=str(obj.get("code") or "") if isinstance(obj, dict) else "")
            if not hmac.compare_digest(resp.headers.get("X-Oracle-Proof", ""),
                                       sign_reply(helper.secret, nonce, raw)):
                raise PeerError(f"The answer from {helper.address} wasn't signed by {helper.name}.", code="unsigned")
            if not isinstance(obj, dict):
                raise PeerError(f"{helper.name} sent an answer Oracle can't read.")
            return obj
    except PeerError:
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
        raise PeerError(f"{helper.name} doesn't answer.", code="offline") from e


# ---------------------------------------------------------------------------
# The RPC tunnel: framing and handshake
# ---------------------------------------------------------------------------

TUNNEL_MAGIC = b"ARCT\x01"


async def read_frame(reader: asyncio.StreamReader) -> dict[str, Any]:
    head = await reader.readexactly(4)
    (size,) = struct.unpack(">I", head)
    if size > MAX_FRAME:
        raise ValueError("frame too large")
    try:
        obj = json.loads((await reader.readexactly(size)).decode("utf-8"))
    except RecursionError as e:  # (nested too deeply: not a frame of ours)
        raise ValueError("frame too deep") from e
    if not isinstance(obj, dict):
        raise ValueError("frame is not an object")
    return obj


def frame(obj: dict[str, Any]) -> bytes:
    data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(data)) + data


def _nodelay(writer: asyncio.StreamWriter) -> None:
    sock = writer.get_extra_info("socket")
    if sock is not None:
        with contextlib.suppress(OSError):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)


KEEPALIVE = (20, 10, 3)  # seconds of silence before the first question, between two, and how many go unanswered


def _notice_silence(writer: asyncio.StreamWriter) -> None:
    """End a tunnel whose other machine is gone without a word (asleep, unplugged, crashed) after
    about a minute. Nothing travels through it while a model is loaded and nobody asks it anything,
    so nobody would notice: the model stayed "ready" and the next message waited for nothing."""
    sock = writer.get_extra_info("socket")
    if sock is None:
        return
    idle, between, tries = KEEPALIVE
    with contextlib.suppress(OSError):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    for option, value in (("TCP_KEEPIDLE", idle), ("TCP_KEEPALIVE", idle), ("TCP_KEEPINTVL", between),
                          ("TCP_KEEPCNT", tries)):
        if hasattr(socket, option):  # (macOS calls the first one TCP_KEEPALIVE)
            with contextlib.suppress(OSError):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, option), value)
    if sys.platform == "darwin":  # and when something is on its way: TCP_RXT_CONNDROPTIME
        with contextlib.suppress(OSError):
            sock.setsockopt(socket.IPPROTO_TCP, 0x80, idle + between * tries)


def connect_ms(address: str, port: int, tries: int = PING_TRIES, timeout: float = 2.0) -> Optional[float]:
    """Milliseconds until ``address``:``port`` accepts a TCP connection: the quickest of ``tries``
    (blocking: call it in a thread). None if it never did."""
    best: Optional[float] = None
    for _ in range(max(1, tries)):
        t0 = time.perf_counter()
        try:
            with socket.create_connection((address, port), timeout=timeout):
                took = (time.perf_counter() - t0) * 1000.0
        except OSError:
            continue
        best = took if best is None else min(best, took)
    return best


def link_class(delay_ms: Optional[float], samples: int, before: str = "") -> str:
    """"quick" | "slow" | "" (not known yet) for a connection whose delay (median) is
    ``delay_ms`` after ``samples`` measurements; ``before``: the class it had."""
    if delay_ms is None or samples < 1:
        return before
    if delay_ms >= SLOW_MS:
        return "slow" if samples >= PING_MIN else before
    if delay_ms <= QUICK_MS:
        return "quick"
    return before or "quick"


def link_text(name: str, kind: str, delay_ms: Optional[float]) -> str:
    """The Machines page's sentence about the connection to ``name``."""
    if delay_ms is None or not kind:
        return ""
    ms = f"{delay_ms:.1f} ms" if delay_ms < 10 else f"{delay_ms:.0f} ms"
    if kind == "slow":
        return (f"Slow connection ({ms} there and back): this looks like Wi-Fi. A model that runs across both "
                f"machines answers noticeably faster with a network cable between them.")
    return f"Quick connection ({ms} there and back)."


def _xor(data: bytes, pad: bytes) -> bytes:
    return (int.from_bytes(data, "little") ^ int.from_bytes(pad[:len(data)], "little")).to_bytes(len(data), "little")


SEAL_HEAD = 4 + 32  # chunk length, HMAC-SHA256


class Sealer:
    """One direction of a tunnel after its handshake: every chunk is encrypted (a SHAKE-256 key
    stream) and signed (HMAC-SHA256) with keys only these two machines have, and numbered, so
    nothing can be read, changed, added, dropped or replayed on the way unnoticed. (Only Python's
    own hashlib/hmac: no extra library.) The end is a signed chunk of its own (``end()``): a
    stream cut short on the way, even between two chunks, is noticed too."""

    def __init__(self, enc_key: bytes, mac_key: bytes):
        self.enc_key, self.mac_key, self.seq = enc_key, mac_key, 0

    def _pad(self, n: int) -> bytes:
        return hashlib.shake_256(self.enc_key + self.seq.to_bytes(8, "big")).digest(n)

    def _tag(self, ct: bytes) -> bytes:
        msg = self.seq.to_bytes(8, "big") + len(ct).to_bytes(4, "big") + ct
        return hmac.new(self.mac_key, msg, hashlib.sha256).digest()

    def seal(self, data: bytes) -> bytes:
        ct = _xor(data, self._pad(len(data)))
        out = struct.pack(">I", len(ct)) + self._tag(ct) + ct
        self.seq += 1
        return out

    def end(self) -> bytes:
        """The signed end of this direction (a chunk with nothing in it)."""
        return self.seal(b"")

    async def read(self, reader: asyncio.StreamReader) -> bytes:
        """The next chunk, opened; b"" at the signed end. Raises ValueError if anything was
        changed, or if the stream stops without its end (cut short on the way)."""
        try:
            head = await reader.readexactly(SEAL_HEAD)
        except asyncio.IncompleteReadError as e:
            raise ValueError("ended without its end mark" if not e.partial else "cut short") from e
        (n,) = struct.unpack(">I", head[:4])
        if n == 0:
            if not hmac.compare_digest(head[4:], self._tag(b"")):
                raise ValueError("chunk not signed")
            self.seq += 1
            return b""
        if not n <= RELAY_CHUNK:
            raise ValueError("bad chunk size")
        try:
            ct = await reader.readexactly(n)
        except asyncio.IncompleteReadError as e:
            raise ValueError("cut short") from e
        if not hmac.compare_digest(head[4:], self._tag(ct)):
            raise ValueError("chunk not signed")
        data = _xor(ct, self._pad(n))
        self.seq += 1
        return data


AnySealer = Union[Sealer, seal.QuickSealer]


def tunnel_sealers(secret: bytes, data: bytes, quick: bool = False) -> tuple[AnySealer, AnySealer]:
    """(user → lending machine, lending machine → user) for one tunnel; ``data`` holds both
    machines' fresh nonces, so every tunnel has its own keys. ``quick``: oracle.seal."""
    if quick:
        k = hkdf(secret, seal.KEY_LABEL, data, 64)
        return seal.QuickSealer(k[:32], RELAY_CHUNK), seal.QuickSealer(k[32:], RELAY_CHUNK)
    k = hkdf(secret, b"oracle-tunnel-v1", data, 128)
    return Sealer(k[0:32], k[32:64]), Sealer(k[64:96], k[96:128])


ROUTER_KEY_INFO = b"oracle router key"
HOME_KEY_INFO = b"oracle home token"  # (Oracle 3.0: the token for the chats on that machine)
REACH_KEY_INFO = b"oracle reach token"  # (Oracle 3.3: the token for the folders and screen of that machine)
MAX_REACH_FOLDERS = 20


def seal_router_key(secret: bytes, key: str, info: bytes = ROUTER_KEY_INFO) -> tuple[str, str]:
    """The API key of this machine's llama-server, for a paired machine's eyes only: (nonce,
    hex of the key XOR a key stream from HKDF over the pairing secret and the nonce). It goes in
    the signed status answer, which a listener on the network can read but not change."""
    raw = key.encode("utf-8")
    nonce = secrets.token_hex(16)
    pad = hkdf(secret, bytes.fromhex(nonce), info, len(raw))
    return nonce, _xor(raw, pad).hex()


def open_router_key(secret: bytes, nonce: Any, sealed: Any, info: bytes = ROUTER_KEY_INFO) -> str:
    """The other side of seal_router_key; "" when the fields aren't what it makes."""
    if not isinstance(nonce, str) or not isinstance(sealed, str) or not _HEX_RE.match(nonce) \
            or not _HEX_RE.match(sealed) or len(nonce) != 32 or len(sealed) % 2 or len(sealed) > 512:
        return ""
    raw = bytes.fromhex(sealed)
    try:
        key = _xor(raw, hkdf(secret, bytes.fromhex(nonce), info, len(raw))).decode("ascii")
    except UnicodeDecodeError:
        return ""
    return key if key.isprintable() and key.strip() == key else ""


def read_reach(secret: bytes, raw: Any) -> tuple[str, dict[str, Any]]:
    """(token, what is offered) from the ``reach`` part of a machine's status answer (Oracle 3.3):
    ("", {}) when it offers nothing. Only what has the expected shape is kept: the names are
    shown to the person and given to the model, so they are cleaned like any outside name."""
    if not isinstance(raw, dict) or raw.get("on") is not True:
        return "", {}
    token = open_router_key(secret, raw.get("keyNonce"), raw.get("key"), REACH_KEY_INFO)
    if not token:
        return "", {}
    folders = []
    for f in (raw.get("folders") if isinstance(raw.get("folders"), list) else [])[:MAX_REACH_FOLDERS]:
        if not isinstance(f, dict):
            continue
        fid, name = f.get("id"), clean_name(f.get("name"))
        if isinstance(fid, str) and re.fullmatch(r"[a-f0-9]{12}", fid) and name:
            folders.append({"id": fid, "name": name, "access": "edit" if f.get("access") == "edit" else "read"})
    screen = raw.get("screen") if isinstance(raw.get("screen"), dict) else {}
    why = screen.get("why") if isinstance(screen.get("why"), str) else ""
    return token, {"folders": folders, "screen": {"on": screen.get("on") is True, "why": " ".join(why.split())[:200]},
                   "commands": raw.get("commands") is True}


def _end(writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(Exception):
        if writer.can_write_eof():
            writer.write_eof()


class _Ending:
    """Which side ended a tunnel first: the program on this machine, or the other machine."""

    def __init__(self, lost: Optional[Callable[[], None]]):
        self._lost: Optional[Callable[[], None]] = lost
        self._over = False

    def here(self) -> None:
        self._over = True

    def there(self) -> None:
        if not self._over:
            self._over = True
            if self._lost is not None:
                self._lost()


async def _seal_pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, sealer: AnySealer,
                     ending: _Ending) -> bool:
    try:
        while True:
            try:
                data = await reader.read(RELAY_CHUNK)
            except (ConnectionError, OSError):
                ending.here()
                raise
            if not data:
                ending.here()
                break
            writer.write(sealer.seal(data))
            await writer.drain()
        writer.write(sealer.end())  # (only a real end: after a broken connection the other side sees it cut)
        await writer.drain()
    except (ConnectionError, OSError, asyncio.IncompleteReadError):
        ending.there()
    _end(writer)
    return True


async def _open_pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, opener: AnySealer,
                     ending: _Ending) -> bool:
    """False if the other machine's data was tampered with (then everything is closed at once)."""
    try:
        while True:
            data = await opener.read(reader)
            if not data:
                ending.there()
                break
            try:
                writer.write(data)
                await writer.drain()
            except (ConnectionError, OSError):
                ending.here()
                raise
    except ValueError as e:
        log.warning("Tunnel: what came from the other machine was cut short or changed on the way (%s); closed", e)
        ending.there()
        return False
    except (ConnectionError, OSError, asyncio.IncompleteReadError):
        ending.there()
    _end(writer)
    return True


async def relay(plain: tuple[asyncio.StreamReader, asyncio.StreamWriter],
                sealed: tuple[asyncio.StreamReader, asyncio.StreamWriter], send: AnySealer, recv: AnySealer,
                lost: Optional[Callable[[], None]] = None) -> None:
    """Pass bytes both ways, sealing what goes to the other machine and checking what comes from
    it, until either side is done; then close both. ``lost`` is called at once, at most once, when it
    was the other machine that ended it (or the way to it broke), not the program on this one."""
    ending = _Ending(lost)
    try:
        tasks = [asyncio.ensure_future(_seal_pipe(plain[0], sealed[1], send, ending)),
                 asyncio.ensure_future(_open_pipe(sealed[0], plain[1], recv, ending))]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        # One direction ended: give the other a moment to deliver what is in flight (not after tampering).
        if pending and all(t.result() for t in done):
            _, pending = await asyncio.wait(pending, timeout=5.0)
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.wait(pending, timeout=1.0)
    finally:
        for w in (plain[1], sealed[1]):
            w.close()
        for w in (plain[1], sealed[1]):
            with contextlib.suppress(Exception):
                await asyncio.wait_for(w.wait_closed(), 2.0)


async def tunnel_open(helper: Helper, my_id: str, tag: str, *, timeout: float = TUNNEL_HANDSHAKE_SECONDS,
                      service: str = "rpc", only: str = "", quick: bool = False) -> tuple[
                          asyncio.StreamReader, asyncio.StreamWriter, AnySealer, AnySealer]:
    """Connect to ``helper``'s tunnel and prove who we are: (reader, writer, sealer for what we
    send, sealer for what we get). ``service``: "rpc" (its rpc-server: its memory for a model
    that runs here) or "router" (its llama-server: the models on that machine, Oracle 2.9).
    ``only`` = "gpu" (service "rpc", Oracle 3.1): its graphics memory alone, not its ordinary
    memory; only for a machine whose status says it has that choice (``memory.gpuOnly``).
    ``quick``: seal with AES-256-GCM; only for a machine whose status names it (``seal.offered``).
    Raises PeerError (``code``: offline, busy, installing, off, unknown, unsigned, rpc, engine)."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(helper.address, helper.port + TUNNEL_OFFSET, limit=TUNNEL_BUFFER), 8.0)
    except (OSError, asyncio.TimeoutError) as e:
        raise PeerError(f"{helper.name} doesn't answer.", code="offline") from e
    _nodelay(writer)
    _notice_silence(writer)
    try:
        mine = secrets.token_hex(16)
        hello: dict[str, Any] = {"id": my_id, "nonce": mine, "tag": tag}
        if service != "rpc":
            hello["service"] = service  # (a machine before 2.9 offers only rpc and ignores this)
        elif only:
            hello["only"] = only
        if quick:
            hello["seal"] = seal.NAME
        writer.write(TUNNEL_MAGIC + frame(hello))
        await writer.drain()
        first = await asyncio.wait_for(read_frame(reader), 10.0)
        if first.get("error"):
            raise PeerError(str(first.get("error")), code=str(first.get("code") or ""))
        theirs = first.get("nonce")
        if not isinstance(theirs, str) or not _HEX_RE.match(theirs) or first.get("id") != helper.id:
            raise PeerError(f"Something else answered at {helper.address}.", code="unsigned")
        data = f"{mine}|{theirs}|{helper.id}|{my_id}".encode("ascii")
        if service != "rpc":
            data += f"|{service}".encode("ascii")  # (so nobody on the way can swap the service)
        else:
            data += f"|{tag}".encode("ascii")  # (... or the llama.cpp build the memory is lent with)
            if only:
                data += f"|{only}".encode("ascii")  # (... or which of its memory)
        if quick:
            data = seal.NAME.encode("ascii") + b"|" + data  # (... or how it is sealed; no nonce looks like it)
        writer.write(frame({"proof": proof(helper.secret, "tunnel-user", data)}))
        await writer.drain()
        second = await asyncio.wait_for(read_frame(reader), timeout)
        if second.get("error"):
            raise PeerError(str(second.get("error")), code=str(second.get("code") or ""))
        if not proof_ok(helper.secret, "tunnel-helper", data, second.get("proof")):
            raise PeerError(f"Something else answered at {helper.address}.", code="unsigned")
        send, recv = tunnel_sealers(helper.secret, data, quick)
        return reader, writer, send, recv
    except PeerError:
        writer.close()
        raise
    except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.TimeoutError) as e:
        writer.close()
        raise PeerError(f"{helper.name} closed the connection.", code="offline") from e


# ---------------------------------------------------------------------------
# rpc-server (on the lending machine)
# ---------------------------------------------------------------------------


def find_rpc_server(folder: Path) -> Optional[Path]:
    """llama.cpp's RPC server program in a build folder (its name changed over the years)."""
    ext = ".exe" if sys.platform == "win32" else ""
    for name in RPC_SERVER_NAMES:
        p = Path(folder) / f"{name}{ext}"
        if p.is_file():
            return p
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _port_open(port: int) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 1.0)
    except (OSError, asyncio.TimeoutError):
        return False
    w.close()
    with contextlib.suppress(Exception):
        await w.wait_closed()
    return True


class RpcServer:
    """One llama.cpp ``rpc-server`` on 127.0.0.1, started when a machine needs it."""

    def __init__(self, cache_dir: Path, log_path: Optional[Path] = None):
        self.cache_dir = Path(cache_dir)
        self.log_path = log_path
        self.proc: Optional[asyncio.subprocess.Process] = None
        self.job: Optional[procutil.Job] = None
        self.port = 0
        self.program: Optional[Path] = None
        self.devices: list[str] = []
        self.tail: list[str] = []
        self._lock = asyncio.Lock()
        self._reader: Optional[asyncio.Task] = None

    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def ensure(self, program: Path, devices: Optional[list[str]] = None) -> int:
        """Start ``program`` (or keep it running) and return its port once it accepts connections.
        ``devices``: what it offers (e.g. ["CUDA0", "CPU"]); none: its own choice (every graphics
        card, or the processor when there is none)."""
        devices = list(devices or [])
        async with self._lock:
            if self.running() and self.program == program and self.devices == devices:
                return self.port
            await self._stop_locked()
            # (A build that doesn't know an option gets the next, plainer command line.)
            tries = ([["--device", ",".join(devices), "-c"]] if devices else []) + [["-c"], []]
            for extra in tries:
                port = await self._start(program, extra)
                if port:
                    self.devices = devices
                    return port
            raise UserError("llama.cpp's helper program (rpc-server) didn't start: "
                            + (" ".join(self.tail[-3:]) or "no output"), 503)

    async def _start(self, program: Path, extra: list[str]) -> int:
        port = _free_port()
        env = dict(os.environ)
        env["LLAMA_CACHE"] = str(self.cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cmd = [str(program), "-H", "127.0.0.1", "-p", str(port), *extra]  # (never on the network itself)
        log.info("starting %s", " ".join(cmd))
        self.tail = []
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT, cwd=str(program.parent), env=env, **procutil.hidden_kwargs())
        except OSError as e:
            raise UserError(f"Oracle couldn't start llama.cpp's helper program ({e.strerror or e}).", 503) from e
        job = procutil.Job(kill_on_close=True)
        with contextlib.suppress(Exception):
            job.assign(proc.pid)
        self.proc, self.job, self.port, self.program = proc, job, port, program
        self._reader = asyncio.ensure_future(self._read(proc))
        deadline = time.monotonic() + RPC_START_SECONDS
        while time.monotonic() < deadline:
            if proc.returncode is not None:
                break
            if await _port_open(port):
                return port
            await asyncio.sleep(0.2)
        await self._stop_locked()
        return 0

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        out = None
        if self.log_path is not None:
            with contextlib.suppress(OSError):
                out = await asyncio.to_thread(_open_log, self.log_path)
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").rstrip()
                self.tail = (self.tail + [text])[-20:]
                if out is not None:
                    out.write(text + "\n")
                    out.flush()
        except (OSError, ValueError):
            pass
        finally:
            if out is not None:
                out.close()

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_locked()

    async def stop_if(self, idle: Callable[[], bool]) -> None:
        """Stop it if ``idle()`` still says so once no start is under way (a machine may have
        begun to use it again meanwhile)."""
        async with self._lock:
            if idle():
                await self._stop_locked()

    async def _stop_locked(self) -> None:
        proc, job = self.proc, self.job
        self.proc, self.job, self.port, self.program = None, None, 0, None
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(Exception):
                if job is not None:
                    job.terminate()
                proc.kill()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(procutil.wait_exit(proc), 5.0)
        if job is not None:
            with contextlib.suppress(Exception):
                job.close()
        if self._reader is not None:
            self._reader.cancel()
            self._reader = None


def _open_log(path: Path) -> Any:
    path.parent.mkdir(parents=True, exist_ok=True)
    return open(path, "a", encoding="utf-8")  # noqa: SIM115 - closed by RpcServer._read


def folder_bytes(folder: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(folder):
        for f in files:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(root, f))
    return total


# ---------------------------------------------------------------------------
# What a machine can lend
# ---------------------------------------------------------------------------


def model_memory(hw: Hardware, *, with_ram: bool = False) -> dict[str, Any]:
    """The memory llama.cpp can put a model in on a machine, as rpc-server offers it by default:
    the graphics cards (an Apple chip's share of the unified memory), or 70% of the RAM when there
    is no graphics card; ``with_ram``: graphics cards plus 70% of the RAM (Settings.lendMemory).
    ``bytes``, ``kind`` ("gpu" | "gpu+ram" | "apple" | "cpu") and a ``label``."""
    hw = hw if isinstance(hw, dict) else {}
    gpus = [g for g in (hw.get("gpus") or []) if isinstance(g, dict)]
    apple = [g for g in gpus if g.get("vendor") == "apple"]
    if apple:
        total = sum(int(g.get("vramBytes") or 0) for g in apple)
        return {"bytes": total, "kind": "apple", "label": str(apple[0].get("name") or "Apple GPU")}
    cards = [g for g in gpus if not g.get("integrated") and int(g.get("vramBytes") or 0) > 0]
    if cards:
        total = sum(int(g.get("vramBytes") or 0) for g in cards)
        names = sorted({str(g.get("name") or "graphics card") for g in cards})
        if with_ram:
            ram = int(hw.get("ramBytes") or 0)
            return {"bytes": total + int(ram * 0.7), "kind": "gpu+ram", "label": " + ".join(names) + " + memory"}
        return {"bytes": total, "kind": "gpu", "label": " + ".join(names)}
    ram = int(hw.get("ramBytes") or 0)
    return {"bytes": int(ram * 0.7), "kind": "cpu", "label": "processor and memory"}


# ---------------------------------------------------------------------------
# The machine you chat on: one link per paired machine
# ---------------------------------------------------------------------------


class HelperLink:
    """Follows one paired machine: asks how it is every POLL_SECONDS and keeps the relay that
    llama-server reaches it through."""

    def __init__(self, cluster: Cluster, helper: Helper):
        self.cluster = cluster
        self.helper = helper
        self.relay_port = 0
        self.online = False
        self.info: dict[str, Any] = {}
        self.error = ""
        self.error_code = ""
        self.rtt_ms: Optional[float] = None
        # Oracle 3.1, the connection check: the last measurements (``connect_ms``), their median
        # and what that says about the connection ("quick" | "slow" | "": not known yet).
        self.pings: list[float] = []
        self.delay_ms: Optional[float] = None
        self.link = ""
        self._pinged = -1e9
        self._looked = -1e9  # when a quicker way to that machine was last looked for
        self._ping_task: Optional[asyncio.Task] = None
        self.last_seen = 0.0
        self.tunnels = 0  # open connections through the relay
        self.tunnel_error = ""
        # Oracle 2.9: the models on that machine. A second relay passes this machine's requests to
        # its llama-server (``router_port``), with the key from its last status (``router_key``).
        self.router_port = 0
        self.router_key = ""
        self.router_error = ""
        # Oracle 3.0: the chats on that machine (when it shares them). A third relay passes this
        # Oracle's requests to that Oracle's API (``home_port``), with the token from its last
        # status (``home_token``: a paired device's over there).
        self.home_port = 0
        self.home_token = ""
        self.home_error = ""
        # Oracle 3.3: the folders and the screen of that machine (when it lets its other machines
        # use them). A fourth relay passes this Oracle's requests to the gate over there
        # (oracle.reach.ReachGate), with the token from its last status. ``reach``: what it
        # offers: {"folders": [{"id", "name", "access"}], "screen": {"on": bool, "why": str}}.
        self.reach_port = 0
        self.reach_token = ""
        self.reach: dict[str, Any] = {}
        self.reach_error = ""
        self._reach_server: Optional[asyncio.base_events.Server] = None
        self._server: Optional[asyncio.base_events.Server] = None
        self._gpu_server: Optional[asyncio.base_events.Server] = None
        self.gpu_port = 0
        self._router_server: Optional[asyncio.base_events.Server] = None
        self._home_server: Optional[asyncio.base_events.Server] = None
        self._poller: Optional[asyncio.Task] = None
        self._wake = asyncio.Event()
        self._poll_lock = asyncio.Lock()
        self._live: Optional[dict[str, Any]] = None  # the last live reading (Oracle 3.0)
        self._live_at = -1e9
        self._live_lock = asyncio.Lock()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._relay, "127.0.0.1", 0, limit=TUNNEL_BUFFER)
        self.relay_port = int(self._server.sockets[0].getsockname()[1])
        # Oracle 3.1: a second door to the same machine, for its graphics memory alone.
        self._gpu_server = await asyncio.start_server(self._gpu_relay, "127.0.0.1", 0, limit=TUNNEL_BUFFER)
        self.gpu_port = int(self._gpu_server.sockets[0].getsockname()[1])
        self._router_server = await asyncio.start_server(self._router_relay, "127.0.0.1", 0, limit=TUNNEL_BUFFER)
        self.router_port = int(self._router_server.sockets[0].getsockname()[1])
        self._home_server = await asyncio.start_server(self._home_relay, "127.0.0.1", 0, limit=TUNNEL_BUFFER)
        self.home_port = int(self._home_server.sockets[0].getsockname()[1])
        self._reach_server = await asyncio.start_server(self._reach_relay, "127.0.0.1", 0, limit=TUNNEL_BUFFER)
        self.reach_port = int(self._reach_server.sockets[0].getsockname()[1])
        self._poller = asyncio.ensure_future(self._poll_loop())

    async def stop(self) -> None:
        if self._poller is not None:
            self._poller.cancel()
            with contextlib.suppress(BaseException):
                await self._poller
            self._poller = None
        if self._ping_task is not None:
            self._ping_task.cancel()
            with contextlib.suppress(BaseException):
                await self._ping_task
            self._ping_task = None
        for attr in ("_server", "_gpu_server", "_router_server", "_home_server", "_reach_server"):
            server = getattr(self, attr)
            if server is not None:
                server.close()
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(server.wait_closed(), 2.0)
                setattr(self, attr, None)

    def poke(self) -> None:
        self._wake.set()

    def ready(self, tag: str) -> bool:
        """Can llama-server use this machine now, with llama.cpp build ``tag``?"""
        eng = self.info.get("engine") if isinstance(self.info.get("engine"), dict) else {}
        busy = self.info.get("busy")
        return (self.online and self.helper.enabled and self.info.get("lend") is True and bool(tag)
                and eng.get("readyTag") == tag and not busy)

    def serves_models(self) -> bool:
        """Can this machine use the models on that one now (Oracle 2.9)? It is on, used, lends
        itself, its llama.cpp runs, and it sent the key of its llama-server."""
        router = self.info.get("router") if isinstance(self.info.get("router"), dict) else {}
        return (self.online and self.helper.enabled and self.info.get("lend") is True
                and router.get("running") is True and bool(self.router_key) and bool(self.router_port))

    async def _poll_loop(self) -> None:
        while True:
            await self.poll()
            self._wake.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self.cluster.poll_seconds)

    async def poll(self) -> None:
        """Ask the machine how it is (one question at a time: answers must not overtake each other)."""
        async with self._poll_lock:
            await self._poll_once()

    async def _poll_once(self) -> None:
        # (The key and port of its llama-server are part of it: App._sync_remotes makes a new client
        # when they change, e.g. after llama.cpp got a new key over there.)
        before = (self.online, self.ready(self.cluster.tag()), self.helper.address, self.serves_models(),
                  self.router_key, self.router_port, self.home_token, self._lends())
        reach_before = (self.online, self.reach_token, json.dumps(self.reach, sort_keys=True))
        t0 = time.monotonic()
        try:
            # ("chats": whether this machine shows that one's chats, Oracle 3.1.1: only then is a
            # device made for it over there, and only then is it listed as showing them.)
            info = await signed_call(self.cluster.session(), self.helper, self.cluster.store.id, "/cluster/status",
                                     {"tag": self.cluster.tag(), "name": self.cluster.name(),
                                      "chats": self.cluster.settings().get("chatsHome") == self.helper.id})
        except PeerError as e:
            if e.code == "offline":
                found = await self.cluster.find_again(self.helper)
                if found:
                    return await self._poll_once()
            elif e.status == 401:  # the other machine forgot this one
                e.message = (f"{self.helper.name} no longer knows this machine. Remove it here and add it "
                             "again.")
            self.online = False
            self.error, self.error_code = e.message, e.code or str(e.status or "")
            self.reach_token, self.reach = "", {}
        else:
            self.online = True
            self.error, self.error_code = "", ""
            self.rtt_ms = round((time.monotonic() - t0) * 1000, 1)
            self.last_seen = time.time()
            self.info = info
            router = info.get("router") if isinstance(info.get("router"), dict) else {}
            self.router_key = open_router_key(self.helper.secret, router.get("keyNonce"), router.get("key")) \
                if router.get("running") is True else ""
            home = info.get("home") if isinstance(info.get("home"), dict) else {}
            self.home_token = open_router_key(self.helper.secret, home.get("keyNonce"), home.get("key"),
                                              HOME_KEY_INFO) if home.get("on") is True else ""
            self.reach_token, self.reach = read_reach(self.helper.secret, info.get("reach"))
            name = clean_name(info.get("name"))
            if name and name != self.helper.name:
                self.helper.name = name
                self.cluster.save()
        after = (self.online, self.ready(self.cluster.tag()), self.helper.address, self.serves_models(),
                 self.router_key, self.router_port, self.home_token, self._lends())
        if after != before:
            self.cluster.changed()
        if reach_before != (self.online, self.reach_token, json.dumps(self.reach, sort_keys=True)):
            self.cluster.reach_changed()
        self.cluster.notify()
        if self.online and self._ping_task is None and time.monotonic() - self._pinged >= self.cluster.ping_seconds:
            self._ping_task = asyncio.ensure_future(self._ping())

    def _lends(self) -> tuple[Any, ...]:
        """What oracle.split plans with: a change here changes which machines a model uses."""
        x = self.lender()
        return (x.gpu_bytes, x.ram_bytes, bool(x.gpu_endpoint), x.ram_first)

    async def _ping(self) -> None:
        """Measure the connection once (off the event loop: the timing must not wait for it)."""
        try:
            self._pinged = time.monotonic()
            took = await asyncio.to_thread(connect_ms, self.helper.address, self.helper.port)
            if took is None:
                return
            self.pings = [*self.pings, took][-PING_KEEP:]
            ordered = sorted(self.pings)
            self.delay_ms = round(ordered[len(ordered) // 2], 2)
            kind = link_class(self.delay_ms, len(self.pings), self.link)
            if kind != self.link:
                was, self.link = self.link, kind
                if "slow" in (was, kind):  # (quick <-> slow changes the order machines are used in)
                    self.cluster.changed()
            self.cluster.notify()
            if (len(self.pings) >= PING_MIN and self.delay_ms >= BETTER_FROM_MS
                    and time.monotonic() - self._looked >= BETTER_SECONDS):
                self._looked = time.monotonic()
                if await self.cluster.take_quicker_way(self.helper, self.delay_ms):
                    self.pings, self._pinged = [], -1e9  # (measured afresh, over the new way)
                    self.poke()
        finally:
            self._ping_task = None

    def lender(self) -> Any:
        """This machine as oracle.split sees it (from its last status; one before Oracle 3.1 says
        less: then its ordinary memory can't be left out or kept mostly free)."""
        from oracle import split
        mem = self.info.get("memory") if isinstance(self.info.get("memory"), dict) else {}

        def num(key: str) -> int:
            v = mem.get(key)
            return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else 0

        total, kind = num("bytes"), str(mem.get("kind") or "")
        if "gpuBytes" in mem or "lentRamBytes" in mem:
            gpu, ram = num("gpuBytes"), num("lentRamBytes")
            gpu_only, ram_first = mem.get("gpuOnly") is True, mem.get("ramFirst") is True
        else:
            ram = total if kind == "cpu" else min(total, int(num("ramBytes") * 0.7)) if kind == "gpu+ram" else 0
            gpu, gpu_only, ram_first = total - ram, False, False
        return split.Lender(
            id=self.helper.id, name=self.helper.name, endpoint=f"127.0.0.1:{self.relay_port}",
            gpu_endpoint=f"127.0.0.1:{self.gpu_port}" if gpu_only and gpu and ram and self.gpu_port else "",
            gpu_bytes=gpu, ram_bytes=ram, ram_first=bool(ram_first and ram), slow_link=self.link == "slow")

    def _quick(self) -> bool:
        """Oracle 3.9: both machines have the quick seal (its status is signed)."""
        return seal.offered(self.info)

    async def _open(self, **kw: Any) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, AnySealer, AnySealer]:
        """``tunnel_open`` to this machine, with the quick seal if both have it. A machine that was put
        back to an Oracle without it since its last status refuses the hello that names it: then
        its status is asked for again. Only that decides (it is signed and fresh), never the refusal
        itself, so nobody on the way can choose the older seal."""
        quick = self._quick()
        try:
            return await tunnel_open(self.helper, self.cluster.store.id, self.cluster.tag(), quick=quick, **kw)
        except PeerError as e:
            if not quick or e.code != "unknown":
                raise
            await self.poll()
            if not self.online or self._quick():
                raise
        return await tunnel_open(self.helper, self.cluster.store.id, self.cluster.tag(), **kw)

    async def _gpu_relay(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await self._relay(reader, writer, only="gpu")

    async def _relay(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, only: str = "") -> None:
        _nodelay(writer)
        try:
            r, w, send, recv = await self._open(only=only)
        except PeerError as e:
            self.tunnel_error = e.message
            log.warning("RPC tunnel to %s: %s", self.helper.name, e.message)
            writer.close()
            self.cluster.notify()
            return
        self.tunnel_error = ""
        self.tunnels += 1
        self.cluster.notify()
        try:
            await relay((reader, writer), (r, w), send, recv, self._lost)
        finally:
            self.tunnels -= 1
            self.cluster.notify()

    def _lost(self) -> None:
        """The memory lent to a model that runs here is gone: that machine stopped lending, its
        rpc-server or its Oracle ended, it went to sleep, or the way to it broke."""
        if self.cluster.links.get(self.helper.id) is self:  # (not while this Oracle itself ends)
            log.warning("%s ended its loan of memory to a model that runs here", self.helper.name)
            self.poke()
        self.cluster.lender_lost(self.helper)

    async def _router_relay(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """A request of this machine's to the llama-server on that one (Oracle 2.9)."""
        _nodelay(writer)
        try:
            r, w, send, recv = await self._open(timeout=15.0, service="router")
        except PeerError as e:
            if e.message != self.router_error:
                self.router_error = e.message
                log.warning("models on %s: %s", self.helper.name, e.message)
                self.cluster.notify()
            writer.close()
            if e.code in ("off", "engine"):
                self.poke()  # (ask how it is now: its models may be gone)
            return
        if self.router_error:
            self.router_error = ""
            self.cluster.notify()
        await relay((reader, writer), (r, w), send, recv)

    def shares_chats(self) -> bool:
        """Oracle 3.0: that machine lets this one show its chats (and is reachable now)."""
        return self.online and bool(self.home_token) and bool(self.home_port)

    async def _home_relay(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """A request of this Oracle's to the chats on that machine (Oracle 3.0)."""
        _nodelay(writer)
        try:
            r, w, send, recv = await self._open(timeout=15.0, service="home")
        except PeerError as e:
            if e.message != self.home_error:
                self.home_error = e.message
                log.warning("chats on %s: %s", self.helper.name, e.message)
                self.cluster.notify()
            writer.close()
            self.poke()
            return
        if self.home_error:
            self.home_error = ""
            self.cluster.notify()
        await relay((reader, writer), (r, w), send, recv)

    def reaches(self) -> bool:
        """Oracle 3.3: that machine lets this one use its folders or its screen (and answers now)."""
        return self.online and self.helper.enabled and bool(self.reach_token) and bool(self.reach_port)

    async def _reach_relay(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """A request of this Oracle's to the folders or the screen of that machine (Oracle 3.3)."""
        _nodelay(writer)
        try:
            r, w, send, recv = await self._open(timeout=15.0, service="reach")
        except PeerError as e:
            if e.message != self.reach_error:
                self.reach_error = e.message
                log.warning("folders and screen of %s: %s", self.helper.name, e.message)
                self.cluster.notify()
            writer.close()
            self.poke()
            return
        if self.reach_error:
            self.reach_error = ""
            self.cluster.notify()
        await relay((reader, writer), (r, w), send, recv)

    async def live(self) -> dict[str, Any]:
        """That machine's live monitor reading (Cluster.live_all says what comes back)."""
        h = self.helper
        out: dict[str, Any] = {"id": h.id, "name": h.name, "os": h.os or str(self.info.get("os") or "")}
        if not h.enabled:
            return {**out, "state": "paused", "text": "Not used: switched off on the Machines page."}
        if not self.online:
            return {**out, "state": "offline", "text": self.error or f"{h.name} doesn't answer."}
        if self.info.get("lend") is not True:
            return {**out, "state": "offline", "text": f"Lending is switched off on {h.name}."}
        now = time.monotonic()
        if self._live is not None and now - self._live_at < LIVE_CACHE:
            return self._live
        async with self._live_lock:
            if self._live is not None and time.monotonic() - self._live_at < LIVE_CACHE:
                return self._live
            try:
                snap = await signed_call(self.cluster.session(), h, self.cluster.store.id, "/cluster/live",
                                         {}, timeout=LIVE_TIMEOUT)
                res = {**out, "state": "ok", "live": snap}
            except PeerError as e:
                if e.status == 404 and e.code != "none":
                    res = {**out, "state": "old", "text": f"Update Oracle on {h.name} to see it here."}
                elif e.code == "offline":
                    res = {**out, "state": "offline", "text": e.message}
                else:
                    res = {**out, "state": "failed", "text": e.message}
            self._live, self._live_at = res, time.monotonic()
            return res

    def view(self, tag: str) -> dict[str, Any]:
        info = self.info
        mem = info.get("memory") if isinstance(info.get("memory"), dict) else {}
        eng = info.get("engine") if isinstance(info.get("engine"), dict) else {}
        busy = info.get("busy") if isinstance(info.get("busy"), dict) else None
        if not self.online:
            state, text = "offline", self.error or f"{self.helper.name} doesn't answer."
        elif not self.helper.enabled:
            state, text = "paused", "Not used: switched off here."
        elif info.get("lend") is not True:
            state, text = "off", f"Lending is switched off on {self.helper.name}."
        elif busy:
            state, text = "busy", f"Busy: {clean_name(busy.get('name')) or 'another machine'} is using it."
        elif not tag:
            state, text = "waiting", "Install llama.cpp on this machine first (Settings → llama.cpp)."
        elif eng.get("readyTag") != tag:
            inst = eng.get("installing") if isinstance(eng.get("installing"), dict) else None
            if inst:
                state, text = "installing", f"Getting llama.cpp {tag} to match this machine…"
            else:
                state = "problem"
                text = str(eng.get("problem") or f"It doesn't have llama.cpp {tag} yet.")
        elif self.tunnels:
            state, text = "working", "Working on a model for this machine."
        else:
            state, text = "ready", "Ready"
        if self.tunnel_error and state in ("ready", "working"):
            state, text = "problem", self.tunnel_error
        inst = eng.get("installing") if isinstance(eng.get("installing"), dict) else None
        return {
            "id": self.helper.id, "name": self.helper.name, "os": self.helper.os or str(info.get("os") or ""),
            "address": self.helper.address, "enabled": self.helper.enabled, "online": self.online,
            "state": state, "stateText": text, "rttMs": self.rtt_ms,
            # Oracle 3.1, the connection check: "quick" | "slow" | "" (not measured yet)
            "link": self.link if self.online else "", "delayMs": self.delay_ms if self.online else None,
            "linkText": link_text(self.helper.name, self.link, self.delay_ms) if self.online else "",
            "memory": {"bytes": int(mem.get("bytes") or 0), "kind": str(mem.get("kind") or ""),
                       "label": str(mem.get("label") or ""), "ramBytes": int(mem.get("ramBytes") or 0)},
            "installing": {"tag": str(inst.get("tag") or ""), "progress": float(inst.get("progress") or 0.0)}
            if inst else None,
            "version": str(info.get("version") or ""), "pairedAt": self.helper.paired_at,
            "lastSeen": self.last_seen,
            # Oracle 2.9: this machine can use the models on that one (see App's remote engines)
            "models": self.serves_models(),
            "modelsText": self._models_text(),
            # Oracle 3.0: that machine shares its chats with this one (Settings → Machines)
            "chats": bool(self.home_token),
            # Oracle 3.9: what goes to and from it is sealed with AES-256-GCM (oracle.seal)
            "quickSeal": self._quick(),
        }

    def _models_text(self) -> str:
        """Why that machine's models can or can't be used from here, in one sentence."""
        name = self.helper.name
        router = self.info.get("router") if isinstance(self.info.get("router"), dict) else {}
        if self.serves_models():
            return self.router_error or f"The models on {name} are in your model list."
        if not self.online or not self.helper.enabled or self.info.get("lend") is not True:
            return ""
        if "router" not in self.info:
            return f"{name} runs an older Oracle: update it there to use its models from here."
        if router.get("running") is not True:
            return f"llama.cpp isn't running on {name}: start it there to use its models from here."
        return f"{name} didn't send what this machine needs to use its models. Remove it and add it again."


# ---------------------------------------------------------------------------
# The whole thing
# ---------------------------------------------------------------------------


@dataclass
class EngineHooks:
    """What the cluster needs from the rest of Oracle (App)."""

    tag: Callable[[], str]  # the llama.cpp build this machine runs ("" when unknown)
    backend: Callable[[], str]
    rpc_folder: Callable[[str], Optional[Path]]  # a build folder with rpc-server for that tag, or None
    want_build: Callable[[str], None]  # start getting that build (in the background)
    installing: Callable[[], Optional[dict[str, Any]]]  # {"tag", "progress"} while getting one
    problem: Callable[[str], str] = lambda tag: ""  # why that build can't be had ("" if none)
    # This machine's own llama-server (Oracle 2.9: the models here, used from the user's other
    # machines): (port on 127.0.0.1, its API key) while it runs, else None.
    router: Callable[[], Optional[tuple[int, str]]] = lambda: None
    # Oracle 3.0: this machine's chats, for a paired machine's Oracle (docs/dev/SYNC.md). Given
    # that machine, returns the port on 127.0.0.1 of the gate in front of this Oracle's own API
    # (oracle.gateway.homegate) and the token of the paired device that machine uses there, or
    # None while this machine doesn't share its chats with it.
    home: Optional[Callable[[User], Awaitable[Optional[tuple[int, str]]]]] = None
    # Called when that machine is removed here: the device it used for the chats goes too.
    home_forget: Callable[[User], None] = lambda user: None
    # Oracle 3.3: this machine's folders and screen, for a paired machine's Oracle
    # (oracle.reach). Given that machine: {"port": the gate's port on 127.0.0.1, "token": that
    # machine's token there, "folders": [{"id", "name", "access"}], "screen": {"on", "why"},
    # "commands": bool}, or None while this machine lets its other machines use none of it.
    reach: Optional[Callable[[User], Optional[dict[str, Any]]]] = None
    reach_forget: Callable[[User], None] = lambda user: None


class Cluster:
    """This machine's side of the machines feature: lending (``LendService`` parts) and using
    (``HelperLink`` per paired machine). ``on_change`` is called when the set of machines a model
    can use changes; ``on_status`` whenever something shown on the Machines page changed."""

    def __init__(self, store_path: Path, *, data_dir: Path, version: str, hardware: Callable[[], Hardware],
                 engine: EngineHooks, settings: Callable[[], dict[str, Any]],
                 on_change: Callable[[], None] = lambda: None, on_status: Callable[[], None] = lambda: None,
                 port: int = CLUSTER_PORT, host: str = "0.0.0.0", discover_port: Optional[int] = None):
        self.store = Store(store_path)
        self.data_dir = Path(data_dir)
        self.version = version
        self.hardware = hardware
        self.engine = engine
        self.settings = settings
        self.on_change = on_change
        self.on_status = on_status
        self.on_reach: Callable[[], None] = lambda: None  # Oracle 3.3: what a paired machine shares changed
        # Oracle 3.8.1: a machine that lent its memory to a model that runs here is gone.
        self.on_lost: Callable[[Helper], None] = lambda helper: None
        self.port = port
        self.host = host
        self.discover_port = discover_port if discover_port is not None else port
        self.poll_seconds = POLL_SECONDS
        self.ping_seconds = PING_SECONDS
        self.window = PairingWindow()
        self.links: dict[str, HelperLink] = {}
        self.found: dict[str, dict[str, Any]] = {}
        self.rpc = RpcServer(self.data_dir / "rpc-cache", self.data_dir / "logs" / "rpc-server.log")
        # Oracle 3.1: a second one that offers the graphics cards alone (same cache: its files
        # are named after their content).
        self.rpc_gpu = RpcServer(self.data_dir / "rpc-cache", self.data_dir / "logs" / "rpc-server-gpu.log")
        self.nonces = NonceCache()
        self.lending_error = ""
        self._session: Optional[aiohttp.ClientSession] = None
        self._runner: Optional[web.AppRunner] = None
        self._apply_lock = asyncio.Lock()  # (apply_settings: one start or stop of lending at a time)
        self._tunnel_server: Optional[asyncio.base_events.Server] = None
        self._udp: Optional[asyncio.DatagramTransport] = None
        self._active: dict[str, int] = {}  # user id -> open tunnels
        self._writers: dict[str, set[asyncio.StreamWriter]] = {}
        self._router_writers: dict[str, set[asyncio.StreamWriter]] = {}  # tunnels to llama-server here
        self._idle: Optional[asyncio.TimerHandle] = None
        self._pair_lock = asyncio.Lock()
        self._last_pair = 0.0
        self._started = False
        self._finding: dict[str, float] = {}
        self._addresses: list[str] = []
        self.user_tags: dict[str, str] = {}  # the llama.cpp build each machine that uses this one runs
        # Whether each machine that uses this one shows its chats, as it said last (Oracle 3.1.1;
        # an Oracle before 3.1.1 doesn't say: not in here).
        self.user_chats: dict[str, bool] = {}
        self._cache_size = 0
        self._cache_measured = -1e9
        self._cache_task: Optional[asyncio.Future] = None
        self._clearing = False  # the model parts kept here are being deleted (clear_cache)
        # Oracle 3.0: this machine's live monitor reading, for the machines that use it
        # (``/cluster/live``); set by App. None = it has none to give.
        self.live: Optional[Callable[[], Awaitable[dict[str, Any]]]] = None

    # -- lifecycle -------------------------------------------------------------

    async def start(self) -> None:
        try:
            await asyncio.to_thread(self.store.load)
        except OSError as e:
            # (Left as it is: the next start reads it. Until then, no paired machines.)
            log.warning("machines.json can't be read now (%s): no paired machines until Oracle starts again", e)
            self.store.id, self.store.helpers, self.store.users, self.store.frozen = new_id(), {}, {}, True
        self._started = True
        for h in self.store.helpers.values():
            await self._add_link(h)
        await self.apply_settings()

    async def stop(self) -> None:
        self._started = False
        for link in list(self.links.values()):
            await link.stop()
        self.links.clear()
        await self._stop_lending()
        if self._session is not None:
            await self._session.close()
            self._session = None

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(trust_env=False)
        return self._session

    def save(self) -> None:
        try:
            self.store.save()
        except OSError as e:
            log.warning("could not save machines.json: %s", e)

    def tag(self) -> str:
        return self.engine.tag() or ""

    def name(self) -> str:
        return clean_name(self.settings().get("machineName")) or default_name()

    def lending(self) -> bool:
        return self.settings().get("lendMachine") is True

    def rpc_devices(self) -> list[str]:
        """What rpc-server offers here when its default isn't right: with Settings.lendMemory and
        NVIDIA cards (CUDA), the processor with the computer's memory *and* the cards; [] = its
        default (every graphics card, or the processor when there is none).

        The processor comes first (Oracle 3.1): the machine that runs the model lists these
        devices in this order before its own, and llama.cpp's --fit fills that list from the
        back, so the cards fill before the (much slower) ordinary memory. It is also how that
        machine knows which device to keep mostly free (oracle.split, ``memory.ramFirst``)."""
        n = self.nvidia_cards()
        if self.settings().get("lendMemory") is not True or not n:
            return []
        return ["CPU", *(f"CUDA{i}" for i in range(n))]

    def rpc_gpu_devices(self) -> list[str]:
        """The graphics cards alone, for a model that doesn't need this computer's ordinary memory
        (Oracle 3.1); [] when rpc-server's default already is just that (``rpc_devices`` is [])."""
        return [d for d in self.rpc_devices() if d != "CPU"]

    def nvidia_cards(self) -> int:
        """NVIDIA cards llama.cpp runs on here (CUDA): only then can the memory be lent as well."""
        if self.engine.backend() != "cuda":
            return 0
        gpus = [g for g in (self.hardware() or {}).get("gpus") or [] if isinstance(g, dict)]
        return sum(1 for g in gpus if g.get("vendor") == "nvidia" and not g.get("integrated"))

    def lent_memory(self) -> dict[str, Any]:
        """What this machine offers a model, as the others are told."""
        hw = self.hardware() or {}
        both = bool(self.rpc_devices())
        mem = model_memory(hw, with_ram=both)
        mem["ramBytes"] = int(hw.get("ramBytes") or 0)
        # Oracle 3.1 (oracle.split): how much of it is graphics memory and how much ordinary
        # memory, whether a model can ask for the graphics memory alone, and whether the ordinary
        # memory is the first device rpc-server offers.
        if both:
            mem["gpuBytes"] = int(model_memory(hw)["bytes"])
            mem["lentRamBytes"] = max(0, int(mem["bytes"]) - mem["gpuBytes"])
        elif mem["kind"] == "cpu":
            mem["gpuBytes"], mem["lentRamBytes"] = 0, int(mem["bytes"])
        else:
            mem["gpuBytes"], mem["lentRamBytes"] = int(mem["bytes"]), 0
        mem["gpuOnly"] = both
        mem["ramFirst"] = both or mem["kind"] == "cpu"
        return mem

    def changed(self) -> None:
        with contextlib.suppress(Exception):
            self.on_change()

    def notify(self) -> None:
        with contextlib.suppress(Exception):
            self.on_status()

    def reach_changed(self) -> None:
        with contextlib.suppress(Exception):
            self.on_reach()

    def lender_lost(self, helper: Helper) -> None:
        if self._started:
            try:
                self.on_lost(helper)
            except Exception:  # noqa: BLE001 - the tunnel must close all the same
                log.exception("handling the loss of %s failed", helper.name)

    async def apply_settings(self) -> None:
        """Start or stop lending after the setting changed (also at start). One change at a time;
        a change made while one was under way is applied right after it (so switching lending on
        and quickly off again never leaves the ports open)."""
        if not self._started:
            return
        async with self._apply_lock:
            for _ in range(3):
                want = self.lending()
                if want and self._runner is None:
                    await self._start_lending()
                    if self._runner is None:
                        break  # (couldn't open the ports: lending_error says why)
                elif not want and self._runner is not None:
                    await self._stop_lending()
                if self.lending() == want:
                    break
        self.notify()

    # -- lending ---------------------------------------------------------------

    async def _start_lending(self) -> None:
        self.lending_error = ""
        app = web.Application(client_max_size=MAX_BODY)
        app.router.add_get("/cluster/hello", self._h_hello)
        app.router.add_post("/cluster/pair", self._h_pair)
        app.router.add_post("/cluster/status", self._h_status)
        app.router.add_post("/cluster/forget", self._h_forget)
        app.router.add_post("/cluster/live", self._h_live)
        runner = web.AppRunner(app, handle_signals=False, access_log=None)
        await runner.setup()
        try:
            site = web.TCPSite(runner, self.host, self.port)
            await site.start()
            if self.port == 0:
                self.port = int(runner.addresses[0][1])
            self._tunnel_server = await asyncio.start_server(self._h_tunnel, self.host, self.port + TUNNEL_OFFSET,
                                                             limit=TUNNEL_BUFFER)
        except OSError as e:
            await runner.cleanup()
            if self._tunnel_server is not None:
                self._tunnel_server.close()
                self._tunnel_server = None
            self.lending_error = (f"Oracle couldn't open port {self.port} or {self.port + TUNNEL_OFFSET} "
                                  f"({e.strerror or e}). Is another program using it?")
            log.warning("lending: %s", self.lending_error)
            return
        self._runner = runner
        try:
            loop = asyncio.get_running_loop()
            self._udp, _ = await loop.create_datagram_endpoint(
                lambda: _Responder(self._answer), local_addr=(self.host, self.discover_port), allow_broadcast=True)
        except OSError as e:
            # (Pairing by address still works; only the list of machines found stays empty.)
            log.warning("lending: no answers to searches (UDP %s: %s)", self.discover_port, e)
        log.info("lending this machine on port %s", self.port)

    async def _stop_lending(self) -> None:
        self.window.close()
        if self._udp is not None:
            self._udp.close()
            self._udp = None
        if self._tunnel_server is not None:
            self._tunnel_server.close()
            for writers in [*self._writers.values(), *self._router_writers.values()]:
                for w in list(writers):
                    w.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._tunnel_server.wait_closed(), 3.0)
            self._tunnel_server = None
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        await self.rpc.stop()
        await self.rpc_gpu.stop()

    def _answer(self) -> dict[str, Any]:
        return {"oracle": PROTOCOL, "id": self.store.id, "name": self.name(), "os": os_key(),
                "version": self.version, "port": self.port, "pairing": self.window.active()}

    async def open_pairing(self) -> dict[str, Any]:
        if not self.lending() or self._runner is None:
            raise UserError("Switch on “Let my other machines use this one” first.", 409)
        await asyncio.to_thread(self.window.open)
        self.notify()
        return self.pairing_view()

    def close_pairing(self) -> None:
        self.window.close()
        self.notify()

    def pairing_view(self) -> dict[str, Any]:
        if not self.window.active():
            return {"open": False}
        return {"open": True, "code": format_code(self.window.code), "secondsLeft": self.window.seconds_left()}

    async def _h_hello(self, request: web.Request) -> web.Response:
        out = self._answer()
        out["lend"] = self.lending()
        offer = self.window.offer()
        if offer:
            out["offer"] = offer
        return web.json_response(out)

    async def _h_pair(self, request: web.Request) -> web.Response:
        async with self._pair_lock:
            # One attempt per second at most: guessing codes stays hopeless.
            wait = self._last_pair + 1.0 - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_pair = time.monotonic()
            try:
                obj = await request.json()
            except (ValueError, UnicodeDecodeError):
                return web.json_response({"error": "Not JSON."}, status=400)
            if not isinstance(obj, dict) or not _is_id(obj.get("id")) or obj.get("id") == self.store.id:
                return web.json_response({"error": "Not a machine Oracle knows how to pair with."}, status=400)
            if obj.get("protocol") != PROTOCOL:
                return web.json_response({"error": MSG_OLD_PROTOCOL.format(name=self.name()), "code": "protocol"},
                                         status=409)
            try:
                # (a few big-number powers: off the event loop)
                secret, mine = await asyncio.to_thread(
                    self.window.accept, session=obj.get("session"), a_hex=obj.get("A"), given=obj.get("proof"),
                    user_id=obj["id"], my_id=self.store.id, my_name=self.name())
            except PairError as e:
                self.notify()
                return web.json_response({"error": e.message, "left": e.left}, status=e.status)
            uid = obj["id"]
            self.store.users[uid] = User(id=uid, name=clean_name(obj.get("name")) or "Machine", secret=secret,
                                         os=str(obj.get("os") or "")[:16], paired_at=utc_now())
            self.save()
            log.info("paired: %s may now use this machine", self.store.users[uid].name)
            self.notify()
            return web.json_response({"id": self.store.id, "name": self.name(), "os": os_key(), "proof": mine})

    async def _verify(self, request: web.Request) -> tuple[Optional[User], bytes, str]:
        """(the machine that signed it, the body, its nonce); (None, ...) if the signature fails."""
        body = await request.read()
        uid = request.headers.get("X-Oracle-Id", "")
        stamp = request.headers.get("X-Oracle-Time", "")
        nonce = request.headers.get("X-Oracle-Nonce", "")
        given = request.headers.get("X-Oracle-Proof", "")
        user = self.store.users.get(uid)
        if user is None or not (stamp.isascii() and stamp.isdigit()) or len(stamp) > 20:
            return None, body, nonce
        if not nonce or len(nonce) > 64 or not _HEX_RE.match(nonce):
            return None, body, nonce
        now = time.time()
        if abs(now - int(stamp)) > SIGN_WINDOW:
            return None, body, nonce
        if not hmac.compare_digest(sign_request(user.secret, request.method, request.path, stamp, nonce, body),
                                   given):
            return None, body, nonce
        if not self.nonces.fresh(f"{uid}:{nonce}", now):
            return None, body, nonce
        return user, body, nonce

    def _signed(self, user: User, nonce: str, obj: dict[str, Any], status: int = 200) -> web.Response:
        body = json.dumps(obj).encode("utf-8")
        return web.Response(body=body, status=status, content_type="application/json",
                            headers={"X-Oracle-Proof": sign_reply(user.secret, nonce, body)})

    async def _h_status(self, request: web.Request) -> web.Response:
        user, body, nonce = await self._verify(request)
        if user is None:
            return web.json_response({"error": "This machine doesn't know you.", "code": "unknown"}, status=401)
        try:
            obj = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, ValueError):
            obj = {}
        obj = obj if isinstance(obj, dict) else {}
        name = clean_name(obj.get("name"))
        if name and name != user.name:
            user.name = name
            self.save()
            self.notify()
        tag = obj.get("tag") if isinstance(obj.get("tag"), str) and re.fullmatch(r"b\d{1,7}", obj["tag"]) else ""
        if tag:
            self.user_tags[user.id] = tag
        wants = obj.get("chats")
        if isinstance(wants, bool) and self.user_chats.get(user.id) is not wants:
            self.user_chats[user.id] = wants
            self.notify()  # ("Shown now on" on the Machines page)
        ready = ""
        problem = ""
        if tag:
            folder = self.engine.rpc_folder(tag)
            if folder is not None and find_rpc_server(folder) is not None:
                ready = tag
            elif folder is not None:
                problem = (f"llama.cpp {tag} on {self.name()} has no RPC helper program (rpc-server). "
                           "Update llama.cpp on both machines.")
            elif self.lending():
                problem = self.engine.problem(tag)
                if not problem:
                    self.engine.want_build(tag)
        mem = self.lent_memory()
        busy_id = next((uid for uid, n in self._active.items() if n > 0 and uid != user.id), "")
        busy = {"id": busy_id, "name": self.store.users[busy_id].name} if busy_id in self.store.users else None
        out = {"id": self.store.id, "name": self.name(), "os": os_key(), "version": self.version,
               "lend": self.lending(), "memory": mem, "busy": busy, "seals": seal.names(),
               "engine": {"tag": self.engine.tag(), "backend": self.engine.backend(), "readyTag": ready,
                          "installing": self.engine.installing(), "problem": problem}}
        router = self.engine.router() if self.lending() else None
        out["router"] = {"running": router is not None}
        if router is not None:
            out["router"]["keyNonce"], out["router"]["key"] = seal_router_key(user.secret, router[1])
        # (A machine that says it doesn't show this one's chats gets no device for them: before
        # 3.1.1 every machine that used this one got one. One that doesn't say is from before.)
        home = await self._home_for(user) if obj.get("chats") is not False else None
        out["home"] = {"on": home is not None}
        if home is not None:
            out["home"]["keyNonce"], out["home"]["key"] = seal_router_key(user.secret, home[1], HOME_KEY_INFO)
        reach = self._reach_for(user)
        out["reach"] = {"on": reach is not None}
        if reach is not None:
            out["reach"].update(folders=reach.get("folders") or [], screen=reach.get("screen") or {},
                                commands=reach.get("commands") is True)
            out["reach"]["keyNonce"], out["reach"]["key"] = seal_router_key(user.secret, str(reach["token"]),
                                                                           REACH_KEY_INFO)
        return self._signed(user, nonce, out)

    def _reach_for(self, user: User) -> Optional[dict[str, Any]]:
        """What this machine lets that one use of its folders and screen (EngineHooks.reach), or None."""
        if self.engine.reach is None or not self.lending():
            return None
        try:
            found = self.engine.reach(user)
        except Exception:  # noqa: BLE001 - never let the status answer fail over it
            log.exception("Sharing folders and the screen with %s", user.name)
            return None
        return found if isinstance(found, dict) and found.get("port") and found.get("token") else None

    async def _home_for(self, user: User) -> Optional[tuple[int, str]]:
        """(gate port, device token) for that machine's use of the chats here, or None."""
        if self.engine.home is None or not self.lending():
            return None
        try:
            return await self.engine.home(user)
        except Exception:  # noqa: BLE001 - never let the status answer fail over it
            log.exception("Sharing chats with %s", user.name)
            return None

    async def _h_live(self, request: web.Request) -> web.Response:
        """This machine's live monitor reading (Oracle 3.0), for a machine paired with it."""
        user, _body, nonce = await self._verify(request)
        if user is None:
            return web.json_response({"error": "This machine doesn't know you.", "code": "unknown"}, status=401)
        if self.live is None:
            return self._signed(user, nonce, {"error": "No live reading here.", "code": "none"}, status=404)
        try:
            snap = await asyncio.wait_for(self.live(), LIVE_TIMEOUT)
        except Exception as e:  # noqa: BLE001 - the asking machine shows the sentence
            log.info("live reading for %s failed: %r", user.name, e)
            return self._signed(user, nonce, {"error": "The reading failed here.", "code": "failed"}, status=500)
        return self._signed(user, nonce, snap)

    async def live_all(self) -> list[dict[str, Any]]:
        """The live readings of the machines this one is paired with (Oracle 3.0), asked at the
        same time: {"id", "name", "os", "state": "ok" | "offline" | "paused" | "old" | "failed",
        "text" (why there is no reading), "live" (the reading, with "ok")}. A reading younger
        than LIVE_CACHE seconds is handed out again."""
        links = sorted(self.links.values(), key=lambda x: x.helper.name.lower())
        return list(await asyncio.gather(*(link.live() for link in links)))

    async def _h_forget(self, request: web.Request) -> web.Response:
        user, _body, nonce = await self._verify(request)
        if user is None:
            return web.json_response({"error": "This machine doesn't know you.", "code": "unknown"}, status=401)
        reply = self._signed(user, nonce, {"ok": True})
        await self.remove_user(user.id)
        return reply

    async def remove_user(self, user_id: str) -> None:
        user = self.store.users.pop(user_id, None)
        if user is None:
            return
        self.save()
        for w in [*self._writers.get(user_id, ()), *self._router_writers.pop(user_id, ())]:
            w.close()
        try:
            self.engine.home_forget(user)
        except Exception:  # pragma: no cover - defensive
            log.exception("Forgetting the chats device of %s", user.name)
        try:
            self.engine.reach_forget(user)
        except Exception:  # pragma: no cover - defensive
            log.exception("Forgetting the folders token of %s", user.name)
        self.notify()

    async def _h_tunnel(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        _nodelay(writer)
        _notice_silence(writer)  # (a machine that went to sleep must not keep this one busy for the others)
        uid = ""
        try:
            magic = await asyncio.wait_for(reader.readexactly(len(TUNNEL_MAGIC)), 10.0)
            if magic != TUNNEL_MAGIC:
                writer.close()
                return
            hello = await asyncio.wait_for(read_frame(reader), 10.0)
            uid = hello.get("id") if isinstance(hello.get("id"), str) else ""
            theirs = hello.get("nonce")
            tag = hello.get("tag") if isinstance(hello.get("tag"), str) else ""
            service = hello.get("service", "rpc")
            only = hello.get("only") if isinstance(hello.get("only"), str) else ""
            user = self.store.users.get(uid)
            if user is None or not isinstance(theirs, str) or not _HEX_RE.match(theirs) or len(theirs) > 64:
                writer.write(frame({"error": "This machine doesn't know you.", "code": "unknown"}))
                await writer.drain()
                writer.close()
                return
            mine = secrets.token_hex(16)
            writer.write(frame({"nonce": mine, "id": self.store.id}))
            await writer.drain()
            data = f"{theirs}|{mine}|{self.store.id}|{uid}".encode("ascii")
            if service != "rpc":
                data += f"|{service}".encode("ascii") if service in ("router", "home", "reach") else b"|?"
            else:
                data += f"|{tag}".encode("ascii")  # (a tag that isn't ASCII ends here: ValueError)
                if only:
                    data += b"|gpu" if only == "gpu" else b"|?"
            quick = "seal" in hello
            if quick:  # (one this machine doesn't have gives other data, so the proof below fails)
                known = hello["seal"] == seal.NAME and seal.available()
                data = (seal.NAME.encode("ascii") if known else b"?") + b"|" + data
            second = await asyncio.wait_for(read_frame(reader), 10.0)
            if not proof_ok(user.secret, "tunnel-user", data, second.get("proof")):
                writer.write(frame({"error": "This machine doesn't know you.", "code": "unknown"}))
                await writer.drain()
                writer.close()
                return
            if service == "router":
                await self._router_tunnel(user, data, quick, reader, writer)
                return
            if service == "home":
                await self._home_tunnel(user, data, quick, reader, writer)
                return
            if service == "reach":
                await self._reach_tunnel(user, data, quick, reader, writer)
                return
            if service != "rpc" or only not in ("", "gpu"):
                writer.write(frame({"error": "Update Oracle on this machine.", "code": "unknown"}))
                await writer.drain()
                writer.close()
                return
            refusal = self._tunnel_refusal(uid, tag)
            if refusal:
                writer.write(frame(refusal))
                await writer.drain()
                writer.close()
                return
            self._tunnel_opened(uid, writer)
            try:
                folder = self.engine.rpc_folder(tag)
                program = find_rpc_server(folder) if folder is not None else None
                if program is None:
                    writer.write(frame({"error": f"{self.name()} doesn't have llama.cpp {tag} ready yet.",
                                        "code": "installing"}))
                    await writer.drain()
                    writer.close()
                    return
                try:
                    # (Oracle 3.1: a model that doesn't need this computer's ordinary memory asks
                    # for the graphics cards alone; its own rpc-server, so a model that uses both
                    # keeps running next to it.)
                    cards = self.rpc_gpu_devices() if only == "gpu" else []
                    if cards:
                        port = await self.rpc_gpu.ensure(program, cards)
                    else:
                        port = await self.rpc.ensure(program, self.rpc_devices())
                    target = await asyncio.wait_for(
                        asyncio.open_connection("127.0.0.1", port, limit=TUNNEL_BUFFER), 10.0)
                except (UserError, OSError, asyncio.TimeoutError) as e:
                    msg = e.message if isinstance(e, UserError) else f"llama.cpp's helper program didn't answer ({e})."
                    writer.write(frame({"error": msg, "code": "rpc"}))
                    await writer.drain()
                    writer.close()
                    return
                _nodelay(target[1])
                writer.write(frame({"ok": True, "proof": proof(user.secret, "tunnel-helper", data)}))
                await writer.drain()
                from_user, to_user = tunnel_sealers(user.secret, data, quick)
                await relay(target, (reader, writer), to_user, from_user)
            finally:
                self._tunnel_closed(uid, writer)
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.TimeoutError):
            writer.close()

    async def _router_tunnel(self, user: User, data: bytes, quick: bool, reader: asyncio.StreamReader,
                             writer: asyncio.StreamWriter) -> None:
        """A paired machine uses the models on this one (Oracle 2.9): its requests go to the gate
        in front of this machine's own llama-server (oracle.gateway.routergate; both only listen
        on 127.0.0.1), which lets through only what using the models needs. Any number of these
        may be open, from any number of machines, next to one machine using the memory (rpc)."""
        if not self.lending():
            refusal: Optional[dict[str, Any]] = {"error": f"Lending is switched off on {self.name()}.", "code": "off"}
        elif self.engine.router() is None:
            refusal = {"error": f"llama.cpp isn't running on {self.name()}.", "code": "engine"}
        else:
            refusal = None
        target = None
        if refusal is None:
            port, _key = self.engine.router() or (0, "")
            try:
                target = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port, limit=TUNNEL_BUFFER), 10.0)
            except (OSError, asyncio.TimeoutError):
                refusal = {"error": f"llama.cpp on {self.name()} didn't answer.", "code": "engine"}
        # (Forgotten, or lending switched off, while llama-server was being reached: no relay.)
        if refusal is None and target is not None and (user.id not in self.store.users or not self.lending()):
            target[1].close()
            refusal, target = {"error": "This machine doesn't know you.", "code": "unknown"}, None
        if refusal is not None or target is None:
            writer.write(frame(refusal or {"error": "llama.cpp didn't answer.", "code": "engine"}))
            await writer.drain()
            writer.close()
            return
        _nodelay(target[1])
        self._router_writers.setdefault(user.id, set()).add(writer)
        try:
            writer.write(frame({"ok": True, "proof": proof(user.secret, "tunnel-helper", data)}))
            await writer.drain()
            from_user, to_user = tunnel_sealers(user.secret, data, quick)
            await relay(target, (reader, writer), to_user, from_user)
        finally:
            self._router_writers.get(user.id, set()).discard(writer)

    async def _home_tunnel(self, user: User, data: bytes, quick: bool, reader: asyncio.StreamReader,
                           writer: asyncio.StreamWriter) -> None:
        """A paired machine's Oracle shows the chats and projects of this one (Oracle 3.0): its
        requests go to the gate in front of this Oracle's own API (oracle.gateway.homegate), which
        makes them count as a paired device's (never as this machine's own), with the token of
        the device this machine made for it."""
        home = await self._home_for(user)
        target = None
        refusal: Optional[dict[str, Any]] = None
        if home is None:
            refusal = {"error": f"{self.name()} doesn't share its chats with this machine.", "code": "off"}
        else:
            try:
                target = await asyncio.wait_for(
                    asyncio.open_connection("127.0.0.1", home[0], limit=TUNNEL_BUFFER), 10.0)
            except (OSError, asyncio.TimeoutError):
                refusal = {"error": f"Oracle on {self.name()} didn't answer.", "code": "engine"}
        if refusal is None and target is not None and user.id not in self.store.users:
            target[1].close()
            refusal, target = {"error": "This machine doesn't know you.", "code": "unknown"}, None
        if refusal is not None or target is None:
            writer.write(frame(refusal or {"error": "Oracle didn't answer.", "code": "engine"}))
            await writer.drain()
            writer.close()
            return
        _nodelay(target[1])
        self._router_writers.setdefault(user.id, set()).add(writer)
        try:
            writer.write(frame({"ok": True, "proof": proof(user.secret, "tunnel-helper", data)}))
            await writer.drain()
            from_user, to_user = tunnel_sealers(user.secret, data, quick)
            await relay(target, (reader, writer), to_user, from_user)
        finally:
            self._router_writers.get(user.id, set()).discard(writer)

    async def _reach_tunnel(self, user: User, data: bytes, quick: bool, reader: asyncio.StreamReader,
                            writer: asyncio.StreamWriter) -> None:
        """A paired machine's Oracle works in the folders, or uses the screen, of this one (Oracle
        3.3): its requests go to this Oracle's gate for that (oracle.reach.ReachGate, on 127.0.0.1
        only), with the token this machine made for it. What it may do there is decided by the
        gate: only what this machine's own settings share."""
        reach = self._reach_for(user)
        target = None
        refusal: Optional[dict[str, Any]] = None
        if reach is None:
            refusal = {"error": f"{self.name()} doesn't share its folders or screen with this machine.", "code": "off"}
        else:
            try:
                target = await asyncio.wait_for(
                    asyncio.open_connection("127.0.0.1", int(reach["port"]), limit=TUNNEL_BUFFER), 10.0)
            except (OSError, asyncio.TimeoutError):
                refusal = {"error": f"Oracle on {self.name()} didn't answer.", "code": "engine"}
        if refusal is None and target is not None and user.id not in self.store.users:
            target[1].close()
            refusal, target = {"error": "This machine doesn't know you.", "code": "unknown"}, None
        if refusal is not None or target is None:
            writer.write(frame(refusal or {"error": "Oracle didn't answer.", "code": "engine"}))
            await writer.drain()
            writer.close()
            return
        _nodelay(target[1])
        self._router_writers.setdefault(user.id, set()).add(writer)
        try:
            writer.write(frame({"ok": True, "proof": proof(user.secret, "tunnel-helper", data)}))
            await writer.drain()
            from_user, to_user = tunnel_sealers(user.secret, data, quick)
            await relay(target, (reader, writer), to_user, from_user)
        finally:
            self._router_writers.get(user.id, set()).discard(writer)

    def _tunnel_refusal(self, uid: str, tag: str) -> Optional[dict[str, Any]]:
        if not self.lending():
            return {"error": f"Lending is switched off on {self.name()}.", "code": "off"}
        if self._clearing:
            return {"error": f"{self.name()} is deleting the model parts kept there. Try again in a moment.",
                    "code": "busy"}
        other = next((u for u, n in self._active.items() if n > 0 and u != uid), "")
        if other:
            who = self.store.users[other].name if other in self.store.users else "another machine"
            return {"error": f"{self.name()} is busy: {who} is using it.", "code": "busy"}
        if not re.fullmatch(r"b\d{1,7}", tag or ""):
            return {"error": "Install llama.cpp with Oracle on this machine first.", "code": "installing"}
        return None

    def _tunnel_opened(self, uid: str, writer: asyncio.StreamWriter) -> None:
        self._active[uid] = self._active.get(uid, 0) + 1
        self._writers.setdefault(uid, set()).add(writer)
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        self.notify()

    def _tunnel_closed(self, uid: str, writer: asyncio.StreamWriter) -> None:
        self._active[uid] = max(0, self._active.get(uid, 0) - 1)
        if not self._active[uid]:
            del self._active[uid]
        self._writers.get(uid, set()).discard(writer)
        self._cache_measured = -1e9  # (it may have grown)
        if not any(self._active.values()):
            loop = asyncio.get_running_loop()
            if self._idle is not None:
                self._idle.cancel()
            self._idle = loop.call_later(RPC_IDLE_SECONDS, self._idle_fired)
        self.notify()

    def _idle_fired(self) -> None:
        self._idle = None
        # (Checked again under rpc-server's lock: a tunnel may open in this very moment.)
        for rpc in (self.rpc, self.rpc_gpu):
            asyncio.ensure_future(rpc.stop_if(lambda: not any(self._active.values()) and self._idle is None))

    def cache_bytes(self) -> int:
        """The size of rpc-server's model cache here, as last measured (measured again in the
        background when that was more than a minute ago: it can hold thousands of files)."""
        if time.monotonic() - self._cache_measured > 60.0 and self._cache_task is None:
            self._cache_task = asyncio.ensure_future(self._measure_cache())
        return self._cache_size

    async def _measure_cache(self) -> None:
        try:
            cache = self.data_dir / "rpc-cache"
            size = await asyncio.to_thread(lambda: folder_bytes(cache) if cache.is_dir() else 0)
            self._cache_measured = time.monotonic()
            if size != self._cache_size:
                self._cache_size = size
                self.notify()
        finally:
            self._cache_task = None

    def used_by(self) -> list[str]:
        return [self.store.users[u].name for u, n in self._active.items() if n > 0 and u in self.store.users]

    async def clear_cache(self) -> None:
        """Delete the model parts other machines left here (they are sent again when needed).
        No machine may start to use this one meanwhile (_tunnel_refusal)."""
        if any(self._active.values()) or self._clearing:
            raise UserError("A machine is using this one right now. Try again when it is done.", 409)
        import shutil
        self._clearing = True
        try:
            await self.rpc.stop()  # (rpc-server may hold files open, which Windows can't delete)
            await self.rpc_gpu.stop()
            await asyncio.to_thread(shutil.rmtree, self.data_dir / "rpc-cache", True)
            if self._cache_task is not None:
                self._cache_task.cancel()  # (a measurement from before would bring the old size back)
                self._cache_task = None
            self._cache_size, self._cache_measured = 0, time.monotonic()
        finally:
            self._clearing = False
        self.notify()

    # -- using -------------------------------------------------------------------

    async def _add_link(self, helper: Helper) -> HelperLink:
        link = HelperLink(self, helper)
        await link.start()
        self.links[helper.id] = link
        return link

    async def hello(self, host: str, port: int) -> dict[str, Any]:
        address = f"{host}:{port}" if port != CLUSTER_PORT else host
        try:
            async with self.session().get(f"http://{_url_host(host)}:{port}/cluster/hello",
                                          timeout=aiohttp.ClientTimeout(total=6)) as resp:
                _raw, obj = await _read_json(resp)
                if resp.status != 200 or not isinstance(obj, dict):
                    raise UserError(MSG_NOT_ORACLE.format(address=address), 502)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, PeerError) as e:
            raise UserError(MSG_UNREACHABLE.format(address=address), 502) from e
        if obj.get("oracle") != PROTOCOL or not _is_id(obj.get("id")):
            if isinstance(obj.get("oracle"), int):
                raise UserError(MSG_OLD_PROTOCOL.format(name=clean_name(obj.get("name")) or address), 409)
            raise UserError(MSG_NOT_ORACLE.format(address=address), 502)
        return obj

    async def add(self, address: str, code: str) -> dict[str, Any]:
        """Pair with the lending machine at ``address`` using the code it shows."""
        host, port = parse_address(address)
        digits = code_digits(code)
        if not digits:
            raise UserError("Type the six-digit code shown on the other machine.")
        hello = await self.hello(host, port)
        name = clean_name(hello.get("name")) or host
        if hello["id"] == self.store.id:
            raise UserError(MSG_SELF)
        if hello.get("lend") is not True:
            raise UserError(MSG_NOT_LENDING.format(name=name), 409)
        offer = hello.get("offer") if isinstance(hello.get("offer"), dict) else None
        b = hex_to_int(offer.get("B")) if offer else 0
        if not offer or not in_group(b):
            raise UserError(MSG_NO_CODE.format(name=name), 409)
        w = code_scalar(digits)
        priv, pub = await asyncio.to_thread(spake_half, w, SPAKE_M)
        shared = await asyncio.to_thread(spake_shared, priv, w, b, SPAKE_N)
        a_hex, b_hex = int_to_hex(pub), int_to_hex(b)
        transcript = pair_transcript(self.store.id, hello["id"], a_hex, b_hex)
        confirm, secret = pair_keys(shared, w, transcript)
        payload = {"protocol": PROTOCOL, "id": self.store.id, "name": self.name(), "os": os_key(),
                   "version": self.version, "session": offer.get("session"), "A": a_hex,
                   "proof": proof(confirm, "user", transcript)}
        try:
            async with self.session().post(f"http://{_url_host(host)}:{port}/cluster/pair", json=payload,
                                           timeout=aiohttp.ClientTimeout(total=15)) as resp:
                _raw, obj = await _read_json(resp)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, PeerError) as e:
            raise UserError(MSG_UNREACHABLE.format(address=address), 502) from e
        if resp.status != 200 or not isinstance(obj, dict):
            msg = obj.get("error") if isinstance(obj, dict) and isinstance(obj.get("error"), str) else ""
            raise UserError(msg or f"{name} refused ({resp.status}).", 403 if resp.status == 403 else 409)
        if not proof_ok(confirm, "helper", transcript, obj.get("proof")):
            raise UserError(f"The answer didn't come from {name}. Try again on your home network.", 502)
        hid = hello["id"]
        old = self.links.pop(hid, None)
        if old is not None:
            await old.stop()
        helper = Helper(id=hid, name=clean_name(obj.get("name")) or name, address=host, port=port, secret=secret,
                        os=str(obj.get("os") or hello.get("os") or "")[:16], paired_at=utc_now())
        self.store.helpers[hid] = helper
        self.save()
        self.found.pop(hid, None)
        link = await self._add_link(helper)
        await link.poll()
        self.changed()
        self.notify()
        return link.view(self.tag())

    async def remove(self, machine_id: str) -> None:
        """Stop using a machine (and ask it to forget this one)."""
        helper = self.store.helpers.pop(machine_id, None)
        if helper is None:
            raise UserError("That machine isn't paired any more.", 404)
        self.save()
        link = self.links.pop(machine_id, None)
        if link is not None:
            await link.stop()
        with contextlib.suppress(PeerError):
            await signed_call(self.session(), helper, self.store.id, "/cluster/forget", {}, timeout=3.0)
        self.changed()
        self.notify()

    async def set_enabled(self, machine_id: str, enabled: bool) -> None:
        helper = self.store.helpers.get(machine_id)
        if helper is None:
            raise UserError("That machine isn't paired any more.", 404)
        helper.enabled = bool(enabled)
        self.save()
        self.changed()
        self.notify()

    async def search(self) -> list[dict[str, Any]]:
        """Look for lending machines on the network (the Machines page's list)."""
        found = await discover(self.discover_port)
        self.found = {a["id"]: a for a in found if a["id"] != self.store.id}
        for a in found:
            link = self.links.get(a["id"])
            if link is not None and await self._move_if_proven(link.helper, a):
                link.poke()
        self.notify()
        return self.found_view()

    async def _move_if_proven(self, helper: Helper, answer: dict[str, Any]) -> bool:
        """Take a paired machine's new address from a search answer, but only one where that
        machine answers a signed question with its own signature. True if it moved."""
        for address, port in answer.get("candidates") or [(answer["address"], answer["port"])]:
            if (address, port) == (helper.address, helper.port):
                return False  # (it answered where it already is)
        for address, port in answer.get("candidates") or [(answer["address"], answer["port"])]:
            if await self._proven_at(helper, address, port):
                log.info("%s moved to %s", helper.name, address)
                helper.address, helper.port = address, port
                self.save()
                return True
        return False

    async def take_quicker_way(self, helper: Helper, delay_ms: float) -> bool:
        """Oracle 3.7: a machine that is reached over Wi-Fi may also be reached by a cable, such
        as a Thunderbolt cable between two Macs. Take the address that answers clearly quicker
        (at least twice as quick), once the machine has proven itself there. True if it moved."""
        here = (helper.address, helper.port)
        for answer in await discover(self.discover_port, seconds=1.0):
            if answer["id"] != helper.id:
                continue
            ways = []
            for address, port in answer.get("candidates") or []:
                took = None if (address, port) == here else await asyncio.to_thread(connect_ms, address, port)
                if took is not None and took * 2 <= delay_ms and delay_ms - took >= 0.5:
                    ways.append((took, address, port))
            for _took, address, port in sorted(ways):
                if await self._proven_at(helper, address, port) and (helper.address, helper.port) == here:
                    log.info("a quicker connection to %s was found", helper.name)
                    helper.address, helper.port = address, port
                    self.save()
                    return True
        return False

    async def _proven_at(self, helper: Helper, address: str, port: int) -> bool:
        candidate = Helper(id=helper.id, name=helper.name, address=address, port=port, secret=helper.secret,
                           os=helper.os, paired_at=helper.paired_at, enabled=helper.enabled)
        try:
            await signed_call(self.session(), candidate, self.store.id, "/cluster/status",
                              {"tag": self.tag(), "name": self.name()}, timeout=3.0)
        except PeerError:
            return False
        return True

    async def find_again(self, helper: Helper) -> bool:
        """A paired machine that doesn't answer may have a new address: look for it (at most every
        30 s). True if it was found somewhere else."""
        now = time.monotonic()
        if now - self._finding.get(helper.id, 0.0) < 30.0:
            return False
        self._finding[helper.id] = now
        for a in await discover(self.discover_port, seconds=1.0):
            if a["id"] == helper.id:
                return await self._move_if_proven(helper, a)
        return False

    def found_view(self) -> list[dict[str, Any]]:
        return [{"id": a["id"], "name": a["name"], "os": a["os"], "address": a["address"] if a["port"] == CLUSTER_PORT
                 else f"{a['address']}:{a['port']}", "pairing": a["pairing"]}
                for a in self.found.values() if a["id"] not in self.store.helpers]

    # -- what models can use -------------------------------------------------------

    def endpoints(self) -> list[str]:
        """``--rpc`` value parts for the machines a model can use now (sorted by id: stable)."""
        tag = self.tag()
        return [f"127.0.0.1:{link.relay_port}" for _hid, link in sorted(self.links.items()) if link.ready(tag)]

    def lenders(self) -> list[Any]:
        """The machines a model can use now, as oracle.split plans with them (sorted by id)."""
        tag = self.tag()
        return [link.lender() for _hid, link in sorted(self.links.items()) if link.ready(tag)]

    def lent_bytes(self) -> int:
        """Memory the usable machines lend (what they report), for "does it fit?"."""
        tag = self.tag()
        total = 0
        for link in self.links.values():
            if link.ready(tag):
                mem = link.info.get("memory") if isinstance(link.info.get("memory"), dict) else {}
                total += int(mem.get("bytes") or 0)
        return total

    def summary(self) -> dict[str, Any]:
        """For the status every page gets: counts and the pooled memory."""
        tag = self.tag()
        ready = [link for link in self.links.values() if link.ready(tag)]
        return {"lending": self.lending(), "usedBy": self.used_by(), "paired": len(self.links),
                "ready": len(ready), "lentBytes": self.lent_bytes(), "pairing": self.window.active()}

    def view(self, *, from_pc: bool) -> dict[str, Any]:
        """Everything the Machines page shows. The pairing code only on the machine itself."""
        tag = self.tag()
        mine = self.lent_memory()
        # A model run from here can use the graphics card and, once that is full, 70% of the RAM
        # (what models.fit_verdict counts too). A Mac's GPU share already is its shared memory.
        hw = self.hardware() or {}
        gpu_only = int(model_memory(hw)["bytes"])
        own = int(model_memory(hw, with_ram=True)["bytes"])
        machines = [link.view(tag) for link in sorted(self.links.values(), key=lambda x: x.helper.name.lower())]
        users = [{"id": u.id, "name": u.name, "os": u.os, "pairedAt": u.paired_at,
                  "active": self._active.get(u.id, 0) > 0}
                 for u in sorted(self.store.users.values(), key=lambda x: x.name.lower())]
        out = {
            "this": {"id": self.store.id, "name": self.name(), "os": os_key(), "memory": mine,
                     "lending": self.lending(), "lendingError": self.lending_error, "usedBy": self.used_by(),
                     "port": self.port, "addresses": [],
                     "serverStart": from_pc and bool(serverstart.read_host()),
                     "cacheBytes": self.cache_bytes(), "canLendMemory": self.nvidia_cards() > 0,
                     "lendMemory": bool(self.rpc_devices()),
                     "ramBytes": int((self.hardware() or {}).get("ramBytes") or 0),
                     "quickSeal": seal.available()},
            "machines": machines,
            "users": users,
            "found": self.found_view(),
            "pool": {"bytes": own + self.lent_bytes(), "thisBytes": own,
                     "thisRamBytes": max(0, own - gpu_only) if model_memory(hw)["kind"] == "gpu" else 0,
                     "lentBytes": self.lent_bytes(), "ready": sum(1 for m in machines if m["state"] in
                                                                   ("ready", "working"))},
            "tag": tag,
        }
        if from_pc:
            out["pairing"] = self.pairing_view()
            out["this"]["addresses"] = list(self._addresses)
        return out

    async def refresh_addresses(self) -> None:
        self._addresses = await asyncio.to_thread(shown_addresses)
