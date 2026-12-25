"""Machines (oracle.cluster): pairing with a code, the signed machines API, the sealed RPC
tunnel, searching the network, machines.json, and when a model runs across the machines."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import itertools
import json
import os
import random
import socket
import stat
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from oracle import cluster as c
from oracle.schema import UserError

TAG = "b12939"
HW_MAC = {"os": "darwin", "ramBytes": 64 << 30,
          "gpus": [{"vendor": "apple", "name": "Apple M5 Pro", "vramBytes": 48 << 30, "integrated": True}]}


# ---------------------------------------------------------------------------
# The numbers
# ---------------------------------------------------------------------------


def _pi_times_2_to(bits: int) -> int:
    """floor(pi * 2**bits), with integers only (Machin's formula and guard bits)."""
    guard = 64
    one = 1 << (bits + guard)

    def arctan_inv(x: int) -> int:
        total = term = one // x
        x2, n, sign = x * x, 1, 1
        while term:
            term //= x2
            n += 2
            sign = -sign
            total += sign * (term // n)
        return total

    return (4 * (4 * arctan_inv(5) - arctan_inv(239))) >> guard


def _probably_prime(n: int, rounds: int) -> bool:
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    rng = random.Random(14)
    for _ in range(rounds):
        x = pow(rng.randrange(2, n - 2), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def test_the_group_is_rfc_3526_group_14() -> None:
    """The prime is the RFC's formula, and 2 generates its subgroup of prime order Q (SPAKE2 works
    in that subgroup)."""
    rfc = 2**2048 - 2**1984 - 1 + 2**64 * (_pi_times_2_to(1918) + 124476)
    assert rfc == c.DH_P
    assert c.DH_P % 8 == 7 and pow(c.DH_G, c.DH_Q, c.DH_P) == 1
    assert _probably_prime(c.DH_Q, 6)
    assert c.SPAKE_M != c.SPAKE_N and c.in_group(c.SPAKE_M) and c.in_group(c.SPAKE_N)


def test_spake2_gives_both_machines_the_same_key_only_with_the_same_code() -> None:
    w = c.code_scalar("482913")
    x, t = c.spake_half(w, c.SPAKE_M)
    y, s = c.spake_half(w, c.SPAKE_N)
    assert c.spake_shared(x, w, s, c.SPAKE_N) == c.spake_shared(y, w, t, c.SPAKE_M)
    wrong = c.code_scalar("482914")
    assert c.spake_shared(x, wrong, s, c.SPAKE_N) != c.spake_shared(y, w, t, c.SPAKE_M)
    assert c.in_group(t) and c.in_group(s)
    non_residue = next(v for v in range(3, 100) if pow(v, c.DH_Q, c.DH_P) != 1)
    for bad in (0, 1, c.DH_P - 1, c.DH_P, c.DH_P + 4, -4, non_residue, "4"):
        assert not c.in_group(bad), bad
        with pytest.raises(ValueError):
            c.spake_shared(x, w, bad, c.SPAKE_N)  # type: ignore[arg-type]


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


USER, HELPER = "1" * 32, "2" * 32


def attempt(window: c.PairingWindow, code: str) -> dict[str, Any]:
    """What the machine where ``code`` was typed sends (and keeps)."""
    offer = window.offer()
    assert offer is not None
    w = c.code_scalar(code)
    x, t = c.spake_half(w, c.SPAKE_M)
    shared = c.spake_shared(x, w, c.hex_to_int(offer["B"]), c.SPAKE_N)
    transcript = c.pair_transcript(USER, HELPER, c.int_to_hex(t), offer["B"])
    confirm, secret = c.pair_keys(shared, w, transcript)
    return {"session": offer["session"], "a_hex": c.int_to_hex(t), "given": c.proof(confirm, "user", transcript),
            "confirm": confirm, "secret": secret, "transcript": transcript}


def accept(window: c.PairingWindow, sent: dict[str, Any]) -> tuple[bytes, str]:
    return window.accept(session=sent["session"], a_hex=sent["a_hex"], given=sent["given"], user_id=USER,
                         my_id=HELPER, my_name="Mac mini")


def test_the_right_code_pairs_once_and_both_machines_keep_the_same_key() -> None:
    window = c.PairingWindow()
    code = window.open()
    assert len(code) == 6 and code.isdigit() and c.format_code(code) == f"{code[:3]} {code[3:]}"
    sent = attempt(window, code)
    kept, helper_proof = accept(window, sent)
    assert kept == sent["secret"] and len(kept) == 32
    assert c.proof_ok(sent["confirm"], "helper", sent["transcript"], helper_proof)
    assert not window.active()  # a code works once
    with pytest.raises(c.PairError) as e:
        accept(window, sent)
    assert e.value.status == 409 and "isn't showing a pairing code" in e.value.message


def test_five_wrong_codes_close_the_window() -> None:
    window = c.PairingWindow()
    code = window.open()
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    for left in (4, 3, 2, 1):
        with pytest.raises(c.PairError) as e:
            accept(window, attempt(window, wrong))
        assert e.value.left == left and "isn't right" in e.value.message and window.active()
    with pytest.raises(c.PairError) as e:
        accept(window, attempt(window, wrong))
    assert e.value.left == 0 and "Too many wrong codes" in e.value.message
    assert not window.active() and window.offer() is None


def test_a_pairing_code_lasts_ten_minutes() -> None:
    clock = Clock()
    window = c.PairingWindow(clock=clock)
    window.open()
    clock.t += c.PAIR_SECONDS - 1
    assert window.active() and window.seconds_left() == 1
    clock.t += 1
    assert not window.active() and window.seconds_left() == 0 and window.offer() is None


def test_something_that_is_not_a_spake2_half_is_refused_without_costing_a_try() -> None:
    window = c.PairingWindow()
    window.open()
    sent = attempt(window, "000000")
    for bad in ("1", c.int_to_hex(c.DH_P - 1), "zz", "", None):
        with pytest.raises(c.PairError) as e:
            accept(window, {**sent, "a_hex": bad})
        assert e.value.status == 400
    assert window.failures == 0 and window.active()


def test_a_repeated_nonce_is_refused_until_it_is_long_forgotten() -> None:
    cache = c.NonceCache(limit=3)
    assert cache.fresh("a", 0.0) and not cache.fresh("a", 1.0)
    assert cache.fresh("a", 2 * c.SIGN_WINDOW + 1.0)
    assert cache.fresh("b", 2 * c.SIGN_WINDOW + 2.0) and cache.fresh("c", 2 * c.SIGN_WINDOW + 2.0)
    # Full of nonces that are still valid: none of them is forgotten early (its request could be
    # sent again); a new request waits until the oldest have run out.
    assert not cache.fresh("d", 2 * c.SIGN_WINDOW + 3.0)
    assert not cache.fresh("a", 2 * c.SIGN_WINDOW + 3.0)
    assert cache.fresh("d", 4 * c.SIGN_WINDOW + 2.0)
    assert len(cache._seen) <= 3


# ---------------------------------------------------------------------------
# The sealed tunnel
# ---------------------------------------------------------------------------


async def test_the_tunnel_seals_every_chunk_and_notices_any_change() -> None:
    secret = os.urandom(32)
    send, _ = c.tunnel_sealers(secret, b"n1|n2|helper|user")
    recv, _ = c.tunnel_sealers(secret, b"n1|n2|helper|user")
    chunks = [b"x", os.urandom(1000), os.urandom(c.RELAY_CHUNK)]
    sealed = [send.seal(ch) for ch in chunks]
    end = send.end()
    assert chunks[1] not in sealed[1]  # encrypted
    reader = asyncio.StreamReader(limit=c.TUNNEL_BUFFER)
    for blob in [*sealed, end]:
        reader.feed_data(blob)
    reader.feed_eof()
    assert [await recv.read(reader) for _ in range(4)] == [*chunks, b""]

    def opened(blobs: list[bytes]) -> tuple[c.Sealer, asyncio.StreamReader]:
        r = c.tunnel_sealers(secret, b"n1|n2|helper|user")[0]
        reader = asyncio.StreamReader(limit=c.TUNNEL_BUFFER)
        for b in blobs:
            reader.feed_data(b)
        reader.feed_eof()
        return r, reader

    changed = bytearray(sealed[1])
    changed[-1] ^= 1
    for blobs in ([sealed[0], bytes(changed)],  # a changed byte
                  [sealed[1]],  # one dropped
                  [sealed[0], sealed[0]],  # one repeated
                  [sealed[0], sealed[1][:50]],  # cut short
                  [sealed[0], sealed[1]],  # cut short between two chunks (no end)
                  [sealed[0], end]):  # an end that isn't the next chunk
        r, reader = opened(blobs)
        with pytest.raises(ValueError):
            for _ in range(len(blobs) + 1):
                await r.read(reader)
    # Keys differ from tunnel to tunnel (fresh nonces), and from direction to direction.
    a, b = c.tunnel_sealers(secret, b"n1|n2|helper|user")
    other, _ = c.tunnel_sealers(secret, b"n3|n4|helper|user")
    assert len({a.enc_key, b.enc_key, other.enc_key, a.mac_key, b.mac_key}) == 5


# ---------------------------------------------------------------------------
# What people type, what the network says, machines.json
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "expected"), [
    ("192.168.1.20", ("192.168.1.20", 8486)),
    ("  mac-mini.local ", ("mac-mini.local", 8486)),
    ("mac-mini.local:9000", ("mac-mini.local", 9000)),
    ("http://192.168.1.20:8486/", ("192.168.1.20", 8486)),
    ("[fe80::1]:8690", ("fe80::1", 8690)),
    ("fe80::1", ("fe80::1", 8486)),
])
def test_addresses_people_type(text: str, expected: tuple[str, int]) -> None:
    assert c.parse_address(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "mac mini", "me@mac-mini", "mac-mini:99999", "mac-mini:x",
                                  "[fe80::1", "bad_host!", None, 5])
def test_addresses_that_cannot_be_used(text: Any) -> None:
    with pytest.raises(UserError):
        c.parse_address(text)


def test_codes_people_type() -> None:
    assert c.code_digits("482 913") == c.code_digits("482-913") == c.code_digits("482913") == "482913"
    for bad in ("48291", "4829134", "", None, "٤٨٢٩١٣"):
        assert c.code_digits(bad) == ""


def test_where_a_search_is_sent() -> None:
    assert c.broadcast_addresses(["192.168.1.20", "169.254.3.4", "127.0.0.1", "bogus", "10.0.0.5", "192.168.1.9"]) \
        == ["255.255.255.255", "192.168.1.255", "169.254.255.255", "10.0.0.255"]


def test_answers_to_a_search() -> None:
    good = {"oracle": c.PROTOCOL, "id": "3" * 32, "name": " Mac\nmini ", "os": "macos", "port": 8486,
            "pairing": True, "version": "0.2.0"}
    assert c.parse_answer(json.dumps(good).encode(), "192.168.1.20") == {
        "id": "3" * 32, "name": "Mac mini", "os": "macos", "version": "0.2.0", "address": "192.168.1.20",
        "port": 8486, "pairing": True}
    for bad in ({**good, "oracle": 99}, {**good, "id": "nope"}, {**good, "port": 0}, {**good, "port": "8486"}):
        assert c.parse_answer(json.dumps(bad).encode(), "192.168.1.20") is None
    assert c.parse_answer(b"\xff garbage", "192.168.1.20") is None


def test_machines_json_keeps_the_keys_and_a_broken_one_is_set_aside(tmp_path: Path) -> None:
    path = tmp_path / "machines.json"
    store = c.Store(path)
    store.load()
    assert c._is_id(store.id) and path.exists()
    if sys.platform != "win32":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600  # (it holds keys)
    store.helpers["4" * 32] = c.Helper(id="4" * 32, name="Mac mini", address="192.168.1.20", port=8486,
                                       secret=b"k" * 32, os="macos")
    store.users["5" * 32] = c.User(id="5" * 32, name="Gaming PC", secret=b"u" * 32, os="windows")
    store.save()
    again = c.Store(path)
    again.load()
    assert again.id == store.id and again.helpers == store.helpers and again.users == store.users

    data = json.loads(path.read_text(encoding="utf-8"))
    data["helpers"]["not-an-id"] = data["helpers"]["4" * 32]
    data["helpers"]["6" * 32] = {"name": "x", "address": "y", "secret": "c2hvcnQ="}  # (a short key)
    data["users"]["7" * 32] = "nonsense"
    path.write_text(json.dumps(data), encoding="utf-8")
    again.load()
    assert set(again.helpers) == {"4" * 32} and set(again.users) == {"5" * 32}

    path.write_text("{ not json", encoding="utf-8")
    broken = c.Store(path)
    broken.load()
    assert broken.helpers == {} and c._is_id(broken.id)
    assert (tmp_path / "machines.json.broken").read_text(encoding="utf-8") == "{ not json"
    # Valid JSON that isn't the file's shape is set aside too, not just overwritten.
    path.write_text("[]", encoding="utf-8")
    c.Store(path).load()
    assert (tmp_path / "machines.json.broken").read_text(encoding="utf-8") == "[]"


def test_a_machines_json_that_cant_be_read_right_now_is_left_alone(tmp_path: Path, monkeypatch) -> None:
    """Another program holding the file (antivirus on Windows) must not cost every pairing."""
    path = tmp_path / "machines.json"
    store = c.Store(path)
    store.load()
    store.helpers["4" * 32] = c.Helper(id="4" * 32, name="Mac mini", address="192.168.1.20", port=8486,
                                       secret=b"k" * 32)
    store.save()
    before = path.read_bytes()
    real = Path.read_text

    def locked(self: Path, *a: Any, **k: Any) -> str:
        if self == path:
            raise PermissionError(13, "in use")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", locked)
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    with pytest.raises(OSError):
        c.Store(path).load()
    assert path.read_bytes() == before and not (tmp_path / "machines.json.broken").exists()


def test_what_a_machine_can_lend() -> None:
    assert c.model_memory(HW_MAC) == {"bytes": 48 << 30, "kind": "apple", "label": "Apple M5 Pro"}
    pc = {"ramBytes": 32 << 30, "gpus": [
        {"vendor": "nvidia", "name": "NVIDIA GeForce RTX 4060", "vramBytes": 8 << 30},
        {"vendor": "amd", "name": "AMD Radeon(TM) Graphics", "vramBytes": 512 << 20, "integrated": True}]}
    assert c.model_memory(pc) == {"bytes": 8 << 30, "kind": "gpu", "label": "NVIDIA GeForce RTX 4060"}
    assert c.model_memory({"ramBytes": 16 << 30, "gpus": []})["bytes"] == int((16 << 30) * 0.7)
    assert c.model_memory(None)["bytes"] == 0  # type: ignore[arg-type]
    # "Lend this computer's memory too": the graphics card and 70% of the memory.
    assert c.model_memory(pc, with_ram=True) == {"bytes": (8 << 30) + int((32 << 30) * 0.7), "kind": "gpu+ram",
                                                 "label": "NVIDIA GeForce RTX 4060 + memory"}
    assert c.model_memory(HW_MAC, with_ram=True)["kind"] == "apple"  # (a Mac's GPU already uses its memory)


HW_PC = {"os": "win32", "ramBytes": 32 << 30, "gpus": [
    {"vendor": "nvidia", "name": "NVIDIA GeForce RTX 4060", "vramBytes": 8 << 30},
    {"vendor": "amd", "name": "AMD Radeon(TM) Graphics", "vramBytes": 512 << 20, "integrated": True}]}


def test_a_pc_lends_its_memory_too_only_when_asked_and_only_with_an_nvidia_card(tmp_path: Path) -> None:
    settings: dict[str, Any] = {"lendMachine": True, "lendMemory": False}
    backend, hw = ["cuda"], [HW_PC]
    hooks = c.EngineHooks(tag=lambda: TAG, backend=lambda: backend[0], rpc_folder=lambda tag: None,
                          want_build=lambda tag: None, installing=lambda: None)
    pc = c.Cluster(tmp_path / "machines.json", data_dir=tmp_path, version="0.2.0", hardware=lambda: hw[0],
                   engine=hooks, settings=lambda: settings, host="127.0.0.1")
    assert pc.nvidia_cards() == 1 and pc.rpc_devices() == []  # (rpc-server's own choice: the card)
    assert pc.lent_memory()["bytes"] == 8 << 30
    settings["lendMemory"] = True
    assert pc.rpc_devices() == ["CPU", "CUDA0"] and pc.rpc_gpu_devices() == ["CUDA0"]
    assert pc.lent_memory() == {"bytes": (8 << 30) + int((32 << 30) * 0.7), "kind": "gpu+ram",
                                "label": "NVIDIA GeForce RTX 4060 + memory", "ramBytes": 32 << 30,
                                # Oracle 3.1: what of it is which, for the machine that plans with it
                                "gpuBytes": 8 << 30, "lentRamBytes": int((32 << 30) * 0.7),
                                "gpuOnly": True, "ramFirst": True}
    two = dict(HW_PC, gpus=[*HW_PC["gpus"], {"vendor": "nvidia", "name": "NVIDIA GeForce RTX 3060",
                                              "vramBytes": 12 << 30}])
    hw[0] = two
    assert pc.rpc_devices() == ["CPU", "CUDA0", "CUDA1"] and pc.rpc_gpu_devices() == ["CUDA0", "CUDA1"]
    backend[0] = "vulkan"  # (only llama.cpp's CUDA build is asked for both)
    assert pc.rpc_devices() == [] and pc.nvidia_cards() == 0
    backend[0], hw[0] = "metal", HW_MAC
    assert pc.rpc_devices() == [] and pc.lent_memory()["kind"] == "apple"


async def test_the_machines_page_counts_a_pcs_ram_for_models_run_there(tmp_path: Path) -> None:
    """A model run on the PC itself can use its card and 70% of its RAM: the Machines page says so."""
    hooks = c.EngineHooks(tag=lambda: TAG, backend=lambda: "cuda", rpc_folder=lambda tag: None,
                          want_build=lambda tag: None, installing=lambda: None)
    pc = c.Cluster(tmp_path / "machines.json", data_dir=tmp_path, version="0.2.0", hardware=lambda: HW_PC,
                   engine=hooks, settings=lambda: {}, host="127.0.0.1")
    ram_part = int((32 << 30) * 0.7)
    pool = pc.view(from_pc=True)["pool"]
    assert pool["thisBytes"] == (8 << 30) + ram_part and pool["thisRamBytes"] == ram_part


RECORDING_RPC_SERVER = '''
import json, os, socket, sys
args = sys.argv[1:]
with open(os.environ["RPC_ARGS_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\\n")
if "--device" in args and os.environ.get("RPC_KNOWS_DEVICE") != "1":
    sys.exit("error: unknown argument: --device")
srv = socket.socket()
srv.bind((args[args.index("-H") + 1], int(args[args.index("-p") + 1])))
srv.listen(4)
print("listening", flush=True)
while True:
    srv.accept()[0].close()
'''


@pytest.mark.skipif(sys.platform == "win32", reason="the fake rpc-server is a Python script "
                    "(tools/e2e_real.py starts the real one on Windows)")
@pytest.mark.parametrize("knows_device", [True, False])
async def test_rpc_server_offers_the_card_and_the_memory_or_falls_back(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, knows_device: bool) -> None:
    program = tmp_path / "rpc-server"
    program.write_text(f"#!{sys.executable}\n{RECORDING_RPC_SERVER}", encoding="utf-8")
    program.chmod(0o755)
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("RPC_ARGS_LOG", str(log))
    monkeypatch.setenv("RPC_KNOWS_DEVICE", "1" if knows_device else "0")
    rpc = c.RpcServer(tmp_path / "cache")
    try:
        port = await rpc.ensure(program, ["CUDA0", "CPU"])
        assert port and rpc.running() and rpc.devices == ["CUDA0", "CPU"]
        runs = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        assert runs[0][-3:] == ["--device", "CUDA0,CPU", "-c"]
        assert len(runs) == (1 if knows_device else 2)  # an older build: the plain command line
        assert runs[-1][:2] == ["-H", "127.0.0.1"]
        assert await rpc.ensure(program, ["CUDA0", "CPU"]) == port  # (kept running)
        await rpc.ensure(program)  # switched off: rpc-server's own choice again
        assert "--device" not in json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    finally:
        await rpc.stop()


# ---------------------------------------------------------------------------
# Machines talking to each other (on 127.0.0.1)
# ---------------------------------------------------------------------------

SHIFT = bytes((i + 1) % 256 for i in range(256))
FAKE_RPC_SERVER = '''
import socket, sys, threading
args = sys.argv[1:]
host, port = args[args.index("-H") + 1], int(args[args.index("-p") + 1])
if host != "127.0.0.1":
    sys.exit("rpc-server must never listen on the network")
SHIFT = bytes((i + 1) % 256 for i in range(256))
srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind((host, port))
srv.listen(4)
print("fake rpc-server listening", flush=True)

def serve(conn):
    with conn:
        while True:
            data = conn.recv(65536)
            if not data:
                break
            conn.sendall(data.translate(SHIFT))

while True:
    conn, _ = srv.accept()
    threading.Thread(target=serve, args=(conn,), daemon=True).start()
'''


def fake_rpc_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "llama-b12939-rpc"
    folder.mkdir()
    program = folder / "rpc-server"
    program.write_text(f"#!{sys.executable}\n{FAKE_RPC_SERVER}", encoding="utf-8")
    program.chmod(0o755)
    return folder


_PORTS = itertools.count(random.randrange(20_000, 30_000, 2), 2)


def two_free_ports() -> int:
    """A port p where p (the machines API) and p + 1 (the tunnel) are both free. Not asked from
    the system: Windows hands out its ports in order, so the one after p was the very next that
    any program got, and sometimes that was before the test opened it. These are below the range
    that Windows, macOS and Linux hand out by themselves, and no two tests get the same."""
    for port in itertools.islice(_PORTS, 1000):
        try:
            for one in (port, port + 1):
                with socket.socket() as s:
                    s.bind(("127.0.0.1", one))
        except OSError:
            continue
        return port
    raise RuntimeError("no two free ports")


class Machine:
    """One Oracle's machines side, with a fake llama.cpp."""

    def __init__(self, root: Path, name: str, *, lend: bool = False, rpc_folder: Optional[Path] = None,
                 port: Optional[int] = None, hw: Optional[dict[str, Any]] = None, backend: str = "metal",
                 lend_memory: bool = False):
        self.settings: dict[str, Any] = {"lendMachine": lend, "machineName": name, "lendMemory": lend_memory}
        self.tag = TAG
        self.rpc_folder = rpc_folder
        self.wanted: list[str] = []
        self.changes = 0
        self.router: Optional[tuple[int, str]] = None  # this machine's llama-server: (port, key)
        hooks = c.EngineHooks(tag=lambda: self.tag, backend=lambda: backend,
                              rpc_folder=lambda tag: self.rpc_folder if tag == self.tag else None,
                              want_build=self.wanted.append, installing=lambda: None,
                              router=lambda: self.router)
        port = port or two_free_ports()
        self.cluster = c.Cluster(root / name / "machines.json", data_dir=root / name, version="0.2.0",
                                 hardware=lambda: hw or HW_MAC, engine=hooks, settings=lambda: self.settings,
                                 on_change=self._changed, port=port, host="127.0.0.1", discover_port=port)
        self.cluster.poll_seconds = 3600.0  # (the tests poll when they want to)

    def _changed(self) -> None:
        self.changes += 1

    @property
    def id(self) -> str:
        return self.cluster.store.id

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.cluster.port}"


@pytest.fixture
async def machine(tmp_path: Path):
    made: list[Machine] = []

    async def make(name: str, **kw: Any) -> Machine:
        m = Machine(tmp_path, name, **kw)
        await m.cluster.start()
        made.append(m)
        return m

    yield make
    for m in made:
        await m.cluster.stop()


async def pair(user: Machine, helper: Machine) -> dict[str, Any]:
    code = (await helper.cluster.open_pairing())["code"]
    return await user.cluster.add(helper.address, code)


async def wait_for(cond: Any, timeout: float = 10.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        v = cond()
        if v:
            return v
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def test_two_machines_pair_with_the_code_shown_on_the_lending_one(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    with pytest.raises(UserError) as e:
        await pc.cluster.add(mac.address, "123456")
    assert "isn't showing a pairing code" in e.value.message

    code = (await mac.cluster.open_pairing())["code"]
    assert mac.cluster.summary()["pairing"] is True
    wrong = f"{(int(code.replace(' ', '')) + 1) % 10**6:06d}"
    with pytest.raises(UserError) as e:
        await pc.cluster.add(mac.address, wrong)
    assert "isn't right" in e.value.message and mac.cluster.window.failures == 1

    view = await pc.cluster.add(mac.address, code)
    assert view["name"] == "Mac mini" and view["online"] and view["memory"]["bytes"] == 48 << 30
    assert not mac.cluster.window.active()
    helper, user = pc.cluster.store.helpers[mac.id], mac.cluster.store.users[pc.id]
    assert helper.secret == user.secret and user.name == "Gaming PC" and pc.changes >= 1
    # Both remember it after a restart.
    assert pc.id in json.loads((pc.cluster.store.path.parent.parent / "Mac mini" / "machines.json")
                               .read_text(encoding="utf-8"))["users"]
    # A new name travels with the next "how are you?".
    pc.settings["machineName"] = "Studio PC"
    await pc.cluster.links[mac.id].poll()
    assert mac.cluster.store.users[pc.id].name == "Studio PC"
    # Pairing with itself, and with something that doesn't lend, is refused in plain words.
    with pytest.raises(UserError) as e:
        await mac.cluster.add(mac.address, "123456")
    assert e.value.message == c.MSG_SELF
    with pytest.raises(UserError) as e:
        await mac.cluster.add(pc.address, "123456")
    assert "couldn't reach" in e.value.message  # (the PC doesn't lend: nothing listens there)


async def test_the_machines_api_refuses_unsigned_changed_old_and_repeated_requests(machine) -> None:
    import aiohttp

    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    helper = pc.cluster.store.helpers[mac.id]
    session = pc.cluster.session()
    info = await c.signed_call(session, helper, pc.id, "/cluster/status", {"tag": TAG})
    assert info["lend"] is True and info["engine"]["readyTag"] == "" and set(mac.wanted) == {TAG}

    with pytest.raises(c.PeerError) as e:
        await c.signed_call(session, dataclasses.replace(helper, secret=b"x" * 32), pc.id, "/cluster/status", {})
    assert e.value.status == 401
    with pytest.raises(c.PeerError) as e:
        await c.signed_call(session, helper, "8" * 32, "/cluster/status", {})
    assert e.value.status == 401

    url = f"http://{mac.address}/cluster/status"

    def signed(stamp: int, nonce: str, body: bytes = b"{}") -> dict[str, str]:
        return {"Content-Type": "application/json", "X-Oracle-Id": pc.id, "X-Oracle-Time": str(stamp),
                "X-Oracle-Nonce": nonce,
                "X-Oracle-Proof": c.sign_request(helper.secret, "POST", "/cluster/status", str(stamp), nonce, body)}

    now = int(time.time())
    headers = signed(now, "ab" * 12)
    async with session.post(url, data=b"{}", headers=headers, timeout=aiohttp.ClientTimeout(total=5)) as r:
        assert r.status == 200
    async with session.post(url, data=b"{}", headers=headers, timeout=aiohttp.ClientTimeout(total=5)) as r:
        assert r.status == 401  # the same request again
    async with session.post(url, data=b'{"tag":"b1"}', headers=signed(now, "cd" * 12),
                            timeout=aiohttp.ClientTimeout(total=5)) as r:
        assert r.status == 401  # another body under that signature
    async with session.post(url, data=b"{}", headers=signed(now - c.SIGN_WINDOW - 5, "ef" * 12),
                            timeout=aiohttp.ClientTimeout(total=5)) as r:
        assert r.status == 401  # too old


@pytest.mark.skipif(sys.platform == "win32", reason="the fake rpc-server is a Python script")
async def test_a_model_reaches_the_other_machine_through_the_sealed_tunnel(machine, tmp_path: Path) -> None:
    mac = await machine("Mac mini", lend=True, rpc_folder=fake_rpc_folder(tmp_path))
    pc = await machine("Gaming PC")
    view = await pair(pc, mac)
    assert view["state"] == "ready", view
    link = pc.cluster.links[mac.id]
    assert pc.cluster.endpoints() == [f"127.0.0.1:{link.relay_port}"]
    assert pc.cluster.lent_bytes() == 48 << 30 and pc.cluster.summary()["ready"] == 1

    # llama-server talks to the relay as if it were rpc-server itself.
    reader, writer = await asyncio.open_connection("127.0.0.1", link.relay_port)
    payload = os.urandom(700_000)
    writer.write(payload)
    await writer.drain()
    assert await asyncio.wait_for(reader.readexactly(len(payload)), 20) == payload.translate(SHIFT)
    assert mac.cluster.used_by() == ["Gaming PC"] and mac.cluster.rpc.running()

    # While it works for the PC, the Mac is busy for any other machine.
    laptop = await machine("MacBook Air")
    await pair(laptop, mac)
    other = laptop.cluster.links[mac.id]
    assert other.view(TAG)["state"] == "busy" and not other.ready(TAG) and laptop.cluster.endpoints() == []
    with pytest.raises(c.PeerError) as e:
        await c.tunnel_open(laptop.cluster.store.helpers[mac.id], laptop.id, TAG)
    assert e.value.code == "busy"

    writer.close()
    await wait_for(lambda: not mac.cluster.used_by())
    await other.poll()
    assert other.view(TAG)["state"] == "ready"


async def lent_tunnel(machine, tmp_path: Path, monkeypatch) -> SimpleNamespace:
    """A model on one machine talks through the tunnel to the memory of the other (an echo here)."""
    held: list[asyncio.StreamWriter] = []

    async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        held.append(writer)
        with contextlib.suppress(ConnectionError, OSError):
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        writer.close()

    rpc = await asyncio.start_server(echo, "127.0.0.1", 0)
    folder = tmp_path / "build"
    folder.mkdir()
    for name in ("rpc-server", "rpc-server.exe"):
        (folder / name).write_bytes(b"")
        (folder / name).chmod(0o755)
    mac = await machine("MacBook Air", lend=True, rpc_folder=folder)
    pc = await machine("Mac mini")

    async def ensure(*_args: Any, **_kw: Any) -> int:
        return rpc.sockets[0].getsockname()[1]

    monkeypatch.setattr(mac.cluster.rpc, "ensure", ensure)
    await pair(pc, mac)
    lost: list[str] = []
    pc.cluster.on_lost = lambda helper: lost.append(helper.name)
    reader, writer = await asyncio.open_connection("127.0.0.1", pc.cluster.links[mac.id].relay_port)
    writer.write(b"hello")
    await writer.drain()
    assert await asyncio.wait_for(reader.readexactly(5), 10) == b"hello"
    return SimpleNamespace(mac=mac, pc=pc, lost=lost, reader=reader, writer=writer, held=held, rpc=rpc)


async def test_a_loan_that_the_lender_ends_is_noticed_at_once(machine, tmp_path, monkeypatch) -> None:
    t = await lent_tunnel(machine, tmp_path, monkeypatch)
    t.held[0].close()  # its rpc-server ended (or that Oracle did, to update itself)
    await wait_for(lambda: t.lost == ["MacBook Air"], 5)
    assert await asyncio.wait_for(t.reader.read(), 5) == b""
    t.writer.close()
    await wait_for(lambda: not t.pc.cluster.links[t.mac.id].tunnels)
    assert t.lost == ["MacBook Air"]
    t.rpc.close()


async def test_a_loan_whose_connection_is_cut_is_noticed_too(machine, tmp_path, monkeypatch) -> None:
    t = await lent_tunnel(machine, tmp_path, monkeypatch)
    await t.mac.cluster.stop()  # (no goodbye: like a cable that is pulled out)
    await wait_for(lambda: t.lost == ["MacBook Air"], 5)
    t.writer.close()
    t.rpc.close()


async def test_a_model_that_is_unloaded_here_is_no_lost_loan(machine, tmp_path, monkeypatch) -> None:
    t = await lent_tunnel(machine, tmp_path, monkeypatch)
    t.writer.close()
    await wait_for(lambda: not t.pc.cluster.links[t.mac.id].tunnels and not t.mac.cluster.used_by())
    assert t.lost == []
    t.rpc.close()


async def test_what_was_changed_on_the_way_ends_the_loan_once() -> None:
    ends: list[int] = []
    key = os.urandom(32)

    async def pipe() -> tuple[tuple[Any, Any], tuple[Any, Any], Any]:
        got: asyncio.Future = asyncio.get_running_loop().create_future()
        server = await asyncio.start_server(lambda r, w: got.set_result((r, w)), "127.0.0.1", 0)
        return await asyncio.open_connection(*server.sockets[0].getsockname()[:2]), await got, server

    near, plain, s1 = await pipe()
    sealed, far, s2 = await pipe()
    task = asyncio.ensure_future(c.relay(plain, sealed, c.Sealer(key, key), c.Sealer(key, key), lambda: ends.append(1)))
    chunk = bytearray(c.Sealer(key, key).seal(b"x" * 100))
    chunk[-1] ^= 1
    far[1].write(bytes(chunk))
    await asyncio.wait_for(task, 5)
    assert ends == [1] and await near[0].read() == b""
    for writer in (near[1], far[1]):
        writer.close()
    s1.close()
    s2.close()


def test_a_tunnel_asks_whether_the_other_machine_is_still_there() -> None:
    with socket.socket() as sock:
        c._notice_silence(SimpleNamespace(get_extra_info=lambda _name: sock))
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
        if hasattr(socket, "TCP_KEEPIDLE"):
            assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE) == c.KEEPALIVE[0]
    c._notice_silence(SimpleNamespace(get_extra_info=lambda _name: None))


async def test_strangers_cannot_open_the_tunnel(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    real = pc.cluster.store.helpers[mac.id]
    for who, secret in (("9" * 32, real.secret), (pc.id, os.urandom(32))):
        with pytest.raises(c.PeerError) as e:
            await c.tunnel_open(dataclasses.replace(real, secret=secret), who, TAG)
        assert e.value.code == "unknown"
    # Something that isn't the tunnel's handshake is simply closed.
    reader, writer = await asyncio.open_connection("127.0.0.1", mac.cluster.port + c.TUNNEL_OFFSET)
    writer.write(b"GET / HTTP/1.1\r\n\r\n")
    await writer.drain()
    assert await asyncio.wait_for(reader.read(), 15) == b""
    writer.close()


async def test_a_search_answer_moves_a_machine_only_where_it_proves_itself(machine) -> None:
    """Anyone on the network can answer a search with a paired machine's id (it is no secret):
    the new address is taken only once the machine answers a signed question there."""
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    helper = pc.cluster.store.helpers[mac.id]
    real = (helper.address, helper.port)
    # A stranger's answer (a port where nothing of Mac's listens) arrives first: not taken.
    fake = {"id": mac.id, "address": "127.0.0.1", "port": c._free_port(), "name": "Mac mini"}
    fake["candidates"] = [(fake["address"], fake["port"])]
    assert not await pc.cluster._move_if_proven(helper, fake)
    assert (helper.address, helper.port) == real
    # The machine moved (its old address is dead now): of two answers, the one it proves is taken.
    helper.address, helper.port = "127.0.0.1", c._free_port()
    moved = {**fake, "candidates": [(fake["address"], fake["port"]), real]}
    assert await pc.cluster._move_if_proven(helper, moved)
    assert (helper.address, helper.port) == real
    assert (pc.cluster.store.helpers[mac.id].address, pc.cluster.store.helpers[mac.id].port) == real


async def test_no_machine_starts_using_this_one_while_its_cache_is_deleted(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    mac.cluster._clearing = True
    with pytest.raises(c.PeerError) as e:
        await c.tunnel_open(pc.cluster.store.helpers[mac.id], pc.id, TAG)
    assert e.value.code == "busy"
    with pytest.raises(UserError):
        await mac.cluster.clear_cache()  # (one at a time)
    mac.cluster._clearing = False


async def test_rpc_server_is_stopped_when_idle_only_if_still_idle(tmp_path: Path) -> None:
    rpc = c.RpcServer(tmp_path / "cache")
    stopped: list[int] = []

    async def stop_locked() -> None:
        stopped.append(1)

    rpc._stop_locked = stop_locked  # type: ignore[method-assign]
    await rpc.stop_if(lambda: False)  # (a machine began to use it again meanwhile)
    assert not stopped
    await rpc.stop_if(lambda: True)
    assert stopped == [1]


async def test_switching_lending_on_and_off_quickly_leaves_it_off(machine) -> None:
    mac = await machine("Mac mini")
    mac.settings["lendMachine"] = True
    first = asyncio.ensure_future(mac.cluster.apply_settings())
    await asyncio.sleep(0)
    mac.settings["lendMachine"] = False
    await asyncio.gather(first, mac.cluster.apply_settings())
    assert mac.cluster._runner is None and mac.cluster._tunnel_server is None and mac.cluster._udp is None


async def test_lending_switched_off_means_no_tunnel_and_no_answers(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    found = await c.discover(mac.cluster.discover_port, seconds=0.4, addresses=["127.0.0.1"])
    assert [(f["id"], f["name"], f["port"]) for f in found] == [(mac.id, "Mac mini", mac.cluster.port)]

    mac.settings["lendMachine"] = False
    await mac.cluster.apply_settings()
    assert await c.discover(mac.cluster.discover_port, seconds=0.4, addresses=["127.0.0.1"]) == []
    link = pc.cluster.links[mac.id]
    await link.poll()
    assert link.view(TAG)["state"] == "offline" and not link.ready(TAG)
    with pytest.raises(UserError):
        await mac.cluster.open_pairing()


async def test_removing_a_machine_makes_both_forget(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    await pc.cluster.remove(mac.id)
    assert mac.id not in pc.cluster.store.helpers and mac.id not in pc.cluster.links
    assert pc.id not in mac.cluster.store.users
    with pytest.raises(UserError) as e:
        await pc.cluster.remove(mac.id)
    assert e.value.status == 404


async def test_a_machine_that_was_forgotten_says_how_to_fix_it(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    await mac.cluster.remove_user(pc.id)
    link = pc.cluster.links[mac.id]
    await link.poll()
    view = link.view(TAG)
    assert not view["online"] and "no longer knows this machine" in view["stateText"]


async def test_a_machine_switched_off_here_is_not_used(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    await pc.cluster.set_enabled(mac.id, False)
    link = pc.cluster.links[mac.id]
    assert link.view(TAG)["state"] == "paused" and pc.cluster.endpoints() == []
    assert pc.cluster.store.helpers[mac.id].enabled is False


async def test_lending_says_when_its_port_is_taken(tmp_path: Path) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        m = Machine(tmp_path, "Mac mini", lend=True, port=s.getsockname()[1])
        await m.cluster.start()
        try:
            assert "couldn't open port" in m.cluster.lending_error
            assert m.cluster.view(from_pc=True)["this"]["lendingError"] == m.cluster.lending_error
        finally:
            await m.cluster.stop()


async def test_the_machines_page_shows_the_code_only_on_the_machine_itself(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    await mac.cluster.open_pairing()
    mine, theirs = mac.cluster.view(from_pc=True), mac.cluster.view(from_pc=False)
    assert mine["pairing"]["open"] and len(mine["pairing"]["code"]) == 7
    assert "pairing" not in theirs and theirs["this"]["addresses"] == []
    assert mine["pool"] == {"bytes": 48 << 30, "thisBytes": 48 << 30, "thisRamBytes": 0, "lentBytes": 0, "ready": 0}


# -- the models on another machine (Oracle 2.9) ---------------------------------------------------


def test_the_router_key_is_sealed_with_the_pairing_secret() -> None:
    secret = b"s" * 32
    nonce, sealed = c.seal_router_key(secret, "the-key_123")
    assert b"the-key_123".hex() != sealed
    assert c.open_router_key(secret, nonce, sealed) == "the-key_123"
    assert c.open_router_key(b"t" * 32, nonce, sealed) != "the-key_123"  # (another pairing can't read it)
    nonce2, sealed2 = c.seal_router_key(secret, "the-key_123")
    assert nonce2 != nonce and sealed2 != sealed  # (a new nonce every time)
    for bad in ((None, sealed), (nonce, None), ("xyz", sealed), (nonce, "abc"), (nonce[:-2], sealed)):
        assert c.open_router_key(secret, *bad) == ""


async def fake_llama_server() -> tuple[asyncio.base_events.Server, int, list[bytes]]:
    """A stand-in for llama-server on 127.0.0.1: answers every HTTP request with the request line
    and the Authorization header it got."""
    seen: list[bytes] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        seen.append(head)
        line = head.split(b"\r\n", 1)[0]
        auth = next((h.split(b":", 1)[1].strip() for h in head.split(b"\r\n") if h.lower().startswith(b"authorization:")), b"")
        body = line + b" | " + auth
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, int(server.sockets[0].getsockname()[1]), seen


async def http_get(port: int, path: str, key: str) -> bytes:
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {key}\r\nConnection: close\r\n\r\n".encode())
    await w.drain()
    data = await asyncio.wait_for(r.read(), 10.0)
    w.close()
    return data


async def test_the_models_on_another_machine_are_reached_through_the_sealed_tunnel(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    server, port, seen = await fake_llama_server()
    try:
        await pair(pc, mac)
        link = next(iter(pc.cluster.links.values()))
        await link.poll()
        assert not link.serves_models() and link.view(TAG)["models"] is False
        assert "llama.cpp isn't running on Mac mini" in link.view(TAG)["modelsText"]

        mac.router = (port, "mac-llama-key")
        await link.poll()
        assert link.serves_models() and link.router_key == "mac-llama-key"
        assert pc.changes >= 1  # (the App then lists the Mac's models)
        got = await http_get(link.router_port, "/models", link.router_key)
        assert got.endswith(b"GET /models HTTP/1.1 | Bearer mac-llama-key")
        assert len(seen) == 1
        # Using the models doesn't make the Mac "busy" for lending its memory.
        assert mac.cluster.used_by() == [] and link.view(TAG)["state"] != "busy"

        mac.router = None  # llama.cpp stopped on the Mac
        got = await http_get(link.router_port, "/models", "x")
        assert got == b"" and "llama.cpp isn't running on Mac mini" in link.router_error
        await link.poll()
        assert not link.serves_models() and link.router_key == ""
    finally:
        server.close()


async def test_the_models_of_a_machine_that_stopped_lending_or_was_removed_are_out_of_reach(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    server, port, seen = await fake_llama_server()
    try:
        mac.router = (port, "k")
        await pair(pc, mac)
        link = next(iter(pc.cluster.links.values()))
        await link.poll()
        assert link.serves_models()
        mac.settings["lendMachine"] = False
        await mac.cluster.apply_settings()
        assert await http_get(link.router_port, "/models", "k") == b""
        await link.poll()
        assert not link.serves_models()
        mac.settings["lendMachine"] = True
        await mac.cluster.apply_settings()
        await link.poll()
        assert link.serves_models()
        await mac.cluster.remove_user(pc.id)
        assert await http_get(link.router_port, "/models", "k") == b""
        assert seen == []
    finally:
        server.close()


async def test_a_stranger_cannot_reach_the_models_and_the_service_cannot_be_swapped(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    server, port, seen = await fake_llama_server()
    try:
        mac.router = (port, "k")
        await pair(pc, mac)
        helper = next(iter(pc.cluster.links.values())).helper
        stranger = c.Helper(id=helper.id, name="Mac mini", address=helper.address, port=helper.port,
                            secret=b"x" * 32, os="macos", paired_at="", enabled=True)
        with pytest.raises(c.PeerError):
            await c.tunnel_open(stranger, pc.id, TAG, service="router")
        with pytest.raises(c.PeerError):
            await c.tunnel_open(helper, pc.id, TAG, service="anything else")
        assert seen == []
    finally:
        server.close()


# -- the live monitor (Oracle 3.0) ------------------------------------------------------------


async def test_a_paired_machine_answers_the_live_monitor_and_an_old_one_says_to_update(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    link = pc.cluster.links[mac.id]
    await link.poll()
    # An Oracle without the monitor (before 3.0) has no /cluster/live: "update it there".
    mac.cluster.live = None
    [got] = await pc.cluster.live_all()
    assert got["state"] == "failed" and got["name"] == "Mac mini"  # (it has the route but no reading)
    link._live = None
    calls = []

    async def reading() -> dict:
        calls.append(1)
        return {"v": 1, "ram": {"totalBytes": 64 << 30, "usedBytes": 40 << 30}}

    mac.cluster.live = reading
    [got] = await pc.cluster.live_all()
    assert got["state"] == "ok" and got["live"]["ram"]["usedBytes"] == 40 << 30 and got["id"] == mac.id
    # A second panel asking within the second gets the same reading (the Mac measures once).
    await pc.cluster.live_all()
    assert len(calls) == 1
    # Before 3.0 the route isn't there at all (aiohttp's plain 404).
    link._live = None
    real = c.signed_call

    async def old_oracle(session, helper, my_id, path, payload=None, **kw):
        if path == "/cluster/live":
            raise c.PeerError("Mac mini answered 404.", status=404)
        return await real(session, helper, my_id, path, payload, **kw)

    c.signed_call = old_oracle
    try:
        [got] = await pc.cluster.live_all()
    finally:
        c.signed_call = real
    assert got["state"] == "old" and got["text"] == "Update Oracle on Mac mini to see it here."
    # Switched off here, or away: no question at all, and a plain sentence.
    pc.cluster.store.helpers[mac.id].enabled = False
    [got] = await pc.cluster.live_all()
    assert got["state"] == "paused" and "switched off" in got["text"]


async def test_the_live_monitor_refuses_a_machine_it_doesnt_know(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    helper = pc.cluster.store.helpers[mac.id]

    async def reading() -> dict:
        return {"v": 1}

    mac.cluster.live = reading
    with pytest.raises(c.PeerError) as e:
        await c.signed_call(pc.cluster.session(), dataclasses.replace(helper, secret=b"x" * 32), pc.id,
                            "/cluster/live", {})
    assert e.value.status == 401


# ---------------------------------------------------------------------------
# Oracle 3.1: graphics memory alone, and the connection check
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="the fake rpc-server is a Python script")
async def test_a_model_can_ask_for_a_pcs_graphics_card_alone(machine, tmp_path: Path, monkeypatch) -> None:
    """A PC that lends its card and its memory: a model that fits in the card (next to the machine
    it runs on) leaves the PC's ordinary memory, the slowest place there is, alone."""
    folder = tmp_path / "llama-b12939-rpc"
    folder.mkdir()
    program = folder / "rpc-server"
    program.write_text(f"#!{sys.executable}\n{RECORDING_RPC_SERVER}", encoding="utf-8")
    program.chmod(0o755)
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("RPC_ARGS_LOG", str(log))
    monkeypatch.setenv("RPC_KNOWS_DEVICE", "1")
    pc = await machine("Gaming PC", lend=True, rpc_folder=folder, hw=HW_PC, backend="cuda", lend_memory=True)
    mac = await machine("Mac mini")
    assert (await pair(mac, pc))["state"] == "ready"
    link = mac.cluster.links[pc.id]
    lender = link.lender()
    assert lender.gpu_bytes == 8 << 30 and lender.ram_bytes == int((32 << 30) * 0.7) and lender.ram_first
    assert lender.endpoint == f"127.0.0.1:{link.relay_port}" and lender.gpu_endpoint == f"127.0.0.1:{link.gpu_port}"
    assert mac.cluster.lenders() == [lender]

    def devices() -> list[str]:
        if not log.exists():
            return []
        runs = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        return [run[run.index("--device") + 1] for run in runs]

    _, writer = await asyncio.open_connection("127.0.0.1", link.gpu_port)
    await wait_for(lambda: devices() == ["CUDA0"])
    assert pc.cluster.rpc_gpu.running() and not pc.cluster.rpc.running()
    # Another model of the same machine uses everything: its own rpc-server, next to the first.
    _, writer2 = await asyncio.open_connection("127.0.0.1", link.relay_port)
    await wait_for(lambda: devices() == ["CUDA0", "CPU,CUDA0"])
    assert pc.cluster.rpc.running() and pc.cluster.rpc_gpu.running()
    writer.close()
    writer2.close()
    await wait_for(lambda: not pc.cluster.used_by())

    # Which memory is asked for is part of what both sides sign: it can't be swapped on the way.
    helper = mac.cluster.store.helpers[pc.id]
    with pytest.raises(c.PeerError) as e:
        await c.tunnel_open(helper, mac.id, TAG, only="everything")
    assert e.value.code == "unknown"  # (a kind this Oracle doesn't know never proves itself)


async def test_what_a_machine_with_an_older_oracle_lends_is_still_understood(machine) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    link = pc.cluster.links[mac.id]
    assert link.lender().gpu_bytes == 48 << 30 and link.lender().ram_bytes == 0 and not link.lender().gpu_endpoint
    # Oracle 3.0 on a PC that lends its card and its memory: no word on which is which.
    link.info = dict(link.info, memory={"bytes": (8 << 30) + int((32 << 30) * 0.7), "kind": "gpu+ram",
                                        "label": "RTX 4060 + memory", "ramBytes": 32 << 30})
    old = link.lender()
    assert old.gpu_bytes == 8 << 30 and old.ram_bytes == int((32 << 30) * 0.7)
    assert not old.gpu_endpoint and not old.ram_first  # (it can only lend both, in its own order)
    link.info = dict(link.info, memory={"bytes": 22 << 30, "kind": "cpu", "label": "processor and memory"})
    assert link.lender().gpu_bytes == 0 and link.lender().ram_bytes == 22 << 30


def test_a_connection_is_called_slow_only_after_a_few_measurements() -> None:
    assert c.link_class(None, 0) == "" and c.link_class(0.4, 1) == "quick"
    assert c.link_class(6.0, 1) == "" and c.link_class(6.0, 2, "quick") == "quick"  # (too early to say)
    assert c.link_class(6.0, c.PING_MIN) == "slow"
    # Between the two marks it keeps the class it had (no flapping).
    assert c.link_class(2.0, 8, "slow") == "slow" and c.link_class(2.0, 8, "quick") == "quick"
    assert c.link_class(2.0, 8) == "quick" and c.link_class(1.0, 8, "slow") == "quick"
    assert "Wi-Fi" in c.link_text("PC", "slow", 6.24) and "6.2 ms" in c.link_text("PC", "slow", 6.24)
    assert c.link_text("PC", "quick", 0.42) == "Quick connection (0.4 ms there and back)."
    assert c.link_text("PC", "", 3.0) == "" and c.link_text("PC", "slow", None) == ""


async def test_a_cable_is_taken_when_it_is_quicker_than_wifi_and_the_machine_proves_itself(machine, monkeypatch) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    link = pc.cluster.links[mac.id]
    await wait_for(lambda: link._ping_task is None and link.pings)
    wifi, port = link.helper.address, link.helper.port
    answers = [{"id": "f" * 32, "candidates": [("169.254.1.9", port)]},
               {"id": mac.id, "candidates": [(wifi, port), ("169.254.1.2", port), ("127.0.0.2", port), ("169.254.1.3", port)]}]
    took = {"169.254.1.2": 0.2, "127.0.0.2": 0.3, "169.254.1.3": 5.0}
    proven = []

    async def fake_discover(*_a: Any, **_k: Any) -> list:
        return answers

    async def fake_proof(_helper: Any, address: str, _port: int) -> bool:
        proven.append(address)
        return address == "127.0.0.2"  # (somebody else answers at 169.254.1.2)

    monkeypatch.setattr(c, "discover", fake_discover)
    monkeypatch.setattr(c, "connect_ms", lambda address, *_a, **_k: took.get(address, 6.0))
    monkeypatch.setattr(pc.cluster, "_proven_at", fake_proof)
    assert not await pc.cluster.take_quicker_way(link.helper, 0.5) and link.helper.address == wifi  # (quick already)
    link.pings = []
    for _ in range(c.PING_MIN):
        await link._ping()
    assert proven == ["169.254.1.2", "127.0.0.2"] and link.helper.address == "127.0.0.2" and link.pings == []
    # (It isn't looked for again at once.)
    link.helper.address = wifi
    for _ in range(c.PING_MIN):
        await link._ping()
    assert len(proven) == 2 and link.helper.address == wifi


async def test_the_connection_to_a_machine_is_measured_and_a_slow_one_changes_the_plan(machine, monkeypatch) -> None:
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    link = pc.cluster.links[mac.id]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = s.getsockname()[1]
    assert c.connect_ms("127.0.0.1", closed, tries=2, timeout=0.5) is None
    took = c.connect_ms("127.0.0.1", mac.cluster.port)
    assert took is not None and 0 <= took < 500
    await wait_for(lambda: link._ping_task is None and link.pings)  # (the first poll measured it)
    assert link.view(TAG)["link"] == "quick" and link.view(TAG)["delayMs"] == link.delay_ms
    assert link.view(TAG)["linkText"].startswith("Quick connection")
    # Wi-Fi: every measurement from now on takes 6 ms.
    monkeypatch.setattr(c, "connect_ms", lambda *a, **k: 6.0)
    before = pc.changes
    for _ in range(c.PING_KEEP):
        await link._ping()
    assert link.link == "slow" and link.delay_ms == 6.0 and link.lender().slow_link
    assert pc.changes == before + 1  # (told once: the models' settings are written again)
    assert "Wi-Fi" in link.view(TAG)["linkText"]
