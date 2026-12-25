"""How fast two machines exchange data through Oracle's own tunnel, with the older seal and with the
quick one (oracle.seal), and whether every byte arrives as it was sent.

    python tools/seal_speed.py                    both ends on this computer
    python tools/seal_speed.py lend ADDRESS       on one machine: ADDRESS is its own, for example on the cable
    python tools/seal_speed.py use ADDRESS        on the other machine, with the same ADDRESS

It uses the code that ships (``cluster.relay`` and both seals) with made-up data and a made-up key:
nothing of an installed Oracle is read, changed or needed. ``lend`` listens on that one address,
for at most ten minutes, and ends after one run. Needs ``pip install aiohttp cryptography``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import platform
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from oracle import cluster, seal  # noqa: E402

PORT = 8497
SECRET = hashlib.sha256(b"a speed test, no secret").digest()
BLOCK = 8 * 1024 * 1024
MOST = 4096  # MB in one transfer
DONE = b"as sent!"


def block() -> bytes:
    return hashlib.shake_256(b"seal speed").digest(BLOCK)


def program(role: str, port: int, blocks: int) -> None:
    """What stands behind the tunnel on each machine, in a process of its own as llama.cpp is: it sends
    the blocks and waits for the other's word, or compares what comes and says it."""
    data = block()
    with socket.create_connection(("127.0.0.1", port), timeout=120) as s:
        started = time.perf_counter()
        if role == "send":
            for _ in range(blocks):
                s.sendall(data)
            answer = b""
            while len(answer) < len(DONE) and (got := s.recv(64)):
                answer += got
            ok = answer == DONE
        else:
            ok, buffer = True, bytearray(BLOCK)
            for _ in range(blocks):
                view, at = memoryview(buffer), 0
                while at < BLOCK:
                    n = s.recv_into(view[at:])
                    if not n:
                        raise SystemExit("cut short")
                    at += n
                ok = ok and buffer == data
            s.sendall(DONE if ok else b"changed!")
            s.recv(1)  # (until the other side has it)
        print(json.dumps({"ok": ok, "seconds": time.perf_counter() - started}))


async def behind(role: str, blocks: int) -> tuple[asyncio.subprocess.Process, tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
    came: asyncio.Future = asyncio.get_running_loop().create_future()
    server = await asyncio.start_server(lambda r, w: came.done() or came.set_result((r, w)), "127.0.0.1", 0, limit=cluster.TUNNEL_BUFFER)
    child = await asyncio.create_subprocess_exec(sys.executable, __file__, "_program", role, str(server.sockets[0].getsockname()[1]),
                                                 str(blocks), stdout=asyncio.subprocess.PIPE)
    plain = await asyncio.wait_for(came, 30)
    server.close()
    return child, plain


async def lend(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, over: asyncio.Event) -> None:
    try:
        want = await asyncio.wait_for(cluster.read_frame(reader), 10)
        if want.get("over"):
            over.set()
            return
        blocks, quick, down = min(MOST * 1024 * 1024 // BLOCK, int(want["blocks"])), want["quick"] is True, want["down"] is True
        writer.write(cluster.frame({"quick": seal.available(), "machine": machine()}))
        child, plain = await behind("send" if down else "receive", blocks)
        from_user, to_user = cluster.tunnel_sealers(SECRET, str(want["n"]).encode(), quick)
        await cluster.relay(plain, (reader, writer), to_user, from_user)
        await child.wait()
    except (OSError, ValueError, KeyError, TypeError, asyncio.IncompleteReadError, asyncio.TimeoutError) as e:
        print("a connection ended:", e or type(e).__name__)
    finally:
        writer.close()


async def one(address: str, n: int, blocks: int, quick: bool, down: bool) -> dict:
    reader, writer = await asyncio.open_connection(address, PORT, limit=cluster.TUNNEL_BUFFER)
    cluster._nodelay(writer)
    writer.write(cluster.frame({"n": n, "blocks": blocks, "quick": quick, "down": down}))
    said = await asyncio.wait_for(cluster.read_frame(reader), 60)
    if quick and not (said.get("quick") and seal.available()):
        writer.close()
        return {"seal": "quick", "missing": True}
    child, plain = await behind("receive" if down else "send", blocks)
    send, recv = cluster.tunnel_sealers(SECRET, str(n).encode(), quick)
    cpu = time.process_time()
    await cluster.relay(plain, (reader, writer), send, recv)
    out, _ = await child.communicate()
    result = json.loads(out or b'{"ok": false, "seconds": 0}')
    seconds = result["seconds"] or 1
    return {"seal": "quick" if quick else "older", "way": "from the lender" if down else "to the lender", "MB": blocks * BLOCK // 1024 // 1024,
            "MB/s": round(blocks * BLOCK / 1e6 / seconds), "right": result["ok"], "coreUsed": round((time.process_time() - cpu) / seconds, 2)}


def machine() -> str:
    return f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"


async def use(address: str) -> bool:
    fine = True
    print(f"This computer: {machine()}, quick seal: {seal.available()}")
    for n, (quick, down, blocks) in enumerate([(False, False, 64), (False, True, 64), (True, False, 256), (True, True, 256)] * 2):
        result = await one(address, n, blocks, quick, down)
        fine = fine and result.get("right") is True
        print(json.dumps(result), flush=True)
    with contextlib.suppress(OSError):
        _, writer = await asyncio.open_connection(address, PORT)
        writer.write(cluster.frame({"over": True}))
        await writer.drain()
        writer.close()
    print("Every byte arrived as it was sent." if fine else "SOMETHING WAS MISSING OR WRONG.")
    return fine


async def main(args: list[str]) -> bool:
    address = args[1] if len(args) > 1 else "127.0.0.1"
    over = asyncio.Event()
    if args and args[0] == "use":
        return await use(address)
    server = await asyncio.start_server(lambda r, w: lend(r, w, over), address, PORT, limit=cluster.TUNNEL_BUFFER)
    async with server:
        if not args:
            return await use(address)
        print(f"{machine()}, quick seal: {seal.available()}. Waiting at {address}:{PORT}", flush=True)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(over.wait(), 600)
    return over.is_set()


if __name__ == "__main__":
    if sys.argv[1:2] == ["_program"]:
        program(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
    else:
        sys.exit(0 if asyncio.run(main(sys.argv[1:])) else 1)
