"""The quick seal between two machines (oracle.seal, Oracle 3.9): nothing on the way can read or
change a tunnel, both machines agree on the seal under their signatures, and a machine that doesn't
have it is used with the older one."""

from __future__ import annotations

import asyncio
import os
import struct
from pathlib import Path
from typing import Any

import pytest

from oracle import cluster as c
from oracle import seal
from tests.test_cluster import TAG, lent_tunnel, machine, pair  # noqa: F401 (machine is a fixture)

pytestmark = pytest.mark.skipif(not seal.available(), reason="no AES-256-GCM here")
DATA = b"n1|n2|helper|user"


async def read_all(opener: Any, blobs: list[bytes], count: int) -> list[bytes]:
    reader = asyncio.StreamReader(limit=c.TUNNEL_BUFFER)
    for b in blobs:
        reader.feed_data(b)
    reader.feed_eof()
    return [await opener.read(reader) for _ in range(count)]


async def test_every_chunk_arrives_as_it_was_and_unreadable_on_the_way() -> None:
    secret = os.urandom(32)
    send, recv = c.tunnel_sealers(secret, DATA, True)[0], c.tunnel_sealers(secret, DATA, True)[0]
    assert isinstance(send, seal.QuickSealer)
    chunks = [b"x", os.urandom(1000), os.urandom(c.RELAY_CHUNK)]
    sealed = [send.seal(ch) for ch in chunks]
    assert chunks[1] not in sealed[1]
    assert await read_all(recv, [*sealed, send.end()], 4) == [*chunks, b""]
    same = c.tunnel_sealers(secret, DATA, True)[0]
    assert same.seal(b"again")[4:9] != same.seal(b"again")[4:9]  # the same text looks different each time


async def test_any_change_on_the_way_is_noticed() -> None:
    secret = os.urandom(32)
    send = c.tunnel_sealers(secret, DATA, True)[0]
    first, second, end = send.seal(b"a" * 100), send.seal(b"b" * 100), send.end()
    back = c.tunnel_sealers(secret, DATA, True)[1].seal(b"a" * 100)
    other = c.tunnel_sealers(secret, b"n3|n4|helper|user", True)[0].seal(b"a" * 100)
    old = c.tunnel_sealers(secret, DATA)[0].seal(b"a" * 100)

    def flipped(blob: bytes, at: int) -> bytes:
        return blob[:at] + bytes([blob[at] ^ 1]) + blob[at + 1:]

    for blobs in ([flipped(first, 3)],  # its length
                  [flipped(first, 10)],  # its text
                  [flipped(first, -1 % len(first))],  # its signature
                  [second],  # one dropped
                  [first, first],  # one repeated
                  [second, first],  # two swapped
                  [first, second[:50]],  # cut short
                  [first, second[:2]],
                  [first, second],  # cut short between two chunks (no end)
                  [first, end],  # an end that isn't the next chunk
                  [struct.pack(">I", 0) + bytes(16)],  # an end that anyone could write
                  [back],  # sent back to where it came from
                  [other],  # from another tunnel of the same two machines
                  [old]):  # sealed the older way
        with pytest.raises(ValueError):
            await read_all(c.tunnel_sealers(secret, DATA, True)[0], blobs, len(blobs) + 1)


async def test_a_length_that_cannot_be_is_refused_before_anything_is_waited_for() -> None:
    opener = c.tunnel_sealers(os.urandom(32), DATA, True)[0]
    reader = asyncio.StreamReader()
    reader.feed_data(struct.pack(">I", c.RELAY_CHUNK + 1))  # (and the stream stays open)
    with pytest.raises(ValueError, match="bad chunk size"):
        await asyncio.wait_for(opener.read(reader), 2)
    with pytest.raises(ValueError):
        opener.seal(bytes(c.RELAY_CHUNK + 1))


async def test_no_number_is_used_twice_and_no_key_is_shared() -> None:
    secret = os.urandom(32)
    a, b = c.tunnel_sealers(secret, DATA, True)
    d, e = c.tunnel_sealers(secret, b"n3|n4|helper|user", True)
    old = c.tunnel_sealers(secret, DATA)
    keys = [a.key, b.key, d.key, e.key, *(k for s in old for k in (s.enc_key, s.mac_key))]
    assert len(set(keys)) == len(keys) == 8
    nonces = [a._nonce() for _ in range(1000)]
    assert len(set(nonces)) == 1000 and {len(n) for n in nonces} == {12}
    # A chunk that isn't genuine uses its number up as well.
    before = b.seq
    with pytest.raises(ValueError):
        await read_all(b, [struct.pack(">I", 4) + bytes(20)], 1)
    assert b.seq == before + 1
    a.seq = 2**64  # no starting again at 0
    with pytest.raises(struct.error):
        a.seal(b"x")


async def seals_used(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    used: list[bool] = []
    real = c.tunnel_sealers

    def noted(secret: bytes, data: bytes, quick: bool = False) -> Any:
        used.append(quick)
        return real(secret, data, quick)

    monkeypatch.setattr(c, "tunnel_sealers", noted)
    return used


async def test_two_new_machines_use_the_quick_seal(machine, tmp_path: Path, monkeypatch) -> None:  # noqa: F811
    used = await seals_used(monkeypatch)
    t = await lent_tunnel(machine, tmp_path, monkeypatch)
    assert used == [True, True]  # both ends
    seen = t.pc.cluster.view(from_pc=True)
    assert seen["this"]["quickSeal"] is True and [m["quickSeal"] for m in seen["machines"]] == [True]
    big = os.urandom(3 * c.RELAY_CHUNK + 17)
    t.writer.write(big)
    assert await asyncio.wait_for(t.reader.readexactly(len(big)), 20) == big
    t.writer.close()
    t.rpc.close()


@pytest.mark.parametrize("without", ["helper", "user"])
async def test_a_machine_without_it_is_used_the_older_way(machine, tmp_path: Path, monkeypatch,  # noqa: F811
                                                          without: str) -> None:
    used = await seals_used(monkeypatch)
    if without == "helper":  # (its status doesn't name it, like every Oracle before 3.9)
        monkeypatch.setattr(seal, "names", lambda: [])
    else:
        monkeypatch.setattr(seal, "offered", lambda _info: False)
    t = await lent_tunnel(machine, tmp_path, monkeypatch)
    assert used == [False, False]
    assert [m["quickSeal"] for m in t.pc.cluster.view(from_pc=True)["machines"]] == [False]
    t.writer.close()
    t.rpc.close()


async def test_a_machine_put_back_to_an_older_oracle_still_lends(machine, tmp_path: Path,  # noqa: F811
                                                                 monkeypatch) -> None:
    """Between two of its statuses this machine still believes in the quick seal. An Oracle before
    3.9 ignores what the hello says about it."""
    t = await lent_tunnel(machine, tmp_path, monkeypatch)
    link = t.pc.cluster.links[t.mac.id]
    assert link._quick()
    used = await seals_used(monkeypatch)
    opened: list[bool] = []
    real_open, real_frame = c.tunnel_open, c.frame

    async def noted(*args: Any, **kw: Any) -> Any:
        opened.append(kw.get("quick", False))
        return await real_open(*args, **kw)

    def older(obj: dict[str, Any]) -> bytes:
        return real_frame({k: v for k, v in obj.items() if k != "seal"})

    monkeypatch.setattr(c, "tunnel_open", noted)
    monkeypatch.setattr(c, "frame", older)

    # Somebody on the way takes the word out, and the machine still says under its signature that it
    # has the quick seal: no tunnel, rather than one that somebody else chose the seal of.
    with pytest.raises(c.PeerError) as e:
        await link._open(service="rpc")
    assert e.value.code == "unknown" and opened == [True] and used == []

    monkeypatch.setattr(seal, "names", lambda: [])  # what its next status says
    reader, writer = await asyncio.open_connection("127.0.0.1", link.relay_port)
    writer.write(b"again")
    assert await asyncio.wait_for(reader.readexactly(5), 20) == b"again"
    assert opened == [True, True, False] and used == [False, False] and link.tunnel_error == ""
    writer.close()
    t.writer.close()
    t.rpc.close()


async def test_nobody_on_the_way_can_choose_the_seal(machine, monkeypatch) -> None:  # noqa: F811
    """What the hello says about the seal is part of what both machines sign: taken out, put in or
    changed on the way, the tunnel doesn't open."""
    mac = await machine("Mac mini", lend=True)
    pc = await machine("Gaming PC")
    await pair(pc, mac)
    helper = pc.cluster.store.helpers[mac.id]
    real = c.frame

    def on_the_way(change: Any) -> Any:
        def framed(obj: dict[str, Any]) -> bytes:
            if "tag" in obj and "nonce" in obj:
                obj = dict(obj)
                change(obj)
            return real(obj)
        return framed

    for quick, change in ((True, lambda o: o.pop("seal")),
                          (True, lambda o: o.update(seal="none")),
                          (True, lambda o: o.update(seal=None)),
                          (True, lambda o: o.update(seal=[seal.NAME])),
                          (False, lambda o: o.update(seal=seal.NAME))):
        monkeypatch.setattr(c, "frame", on_the_way(change))
        with pytest.raises(c.PeerError) as e:
            await c.tunnel_open(helper, pc.id, TAG, quick=quick)
        assert e.value.code == "unknown"


def test_only_a_list_that_names_it_counts(monkeypatch) -> None:
    assert seal.offered({"seals": ["something newer", seal.NAME]})
    for info in (None, {}, {"seals": None}, {"seals": seal.NAME}, {"seals": []}, {"seals": {seal.NAME: 1}},
                 {"seals": ["aes256gcm2"]}):
        assert not seal.offered(info)
    monkeypatch.setattr(seal, "available", lambda: False)
    assert not seal.offered({"seals": [seal.NAME]}) and seal.names() == []


def test_a_library_that_does_not_work_is_left_alone(monkeypatch) -> None:
    """Broken or missing, or giving wrong results: the older seal is used, and nothing fails."""
    from cryptography.hazmat.primitives.ciphers import aead

    class Wrong:
        def __init__(self, _key: bytes):
            pass

        def encrypt(self, _nonce: bytes, data: bytes, _more: Any) -> bytes:
            return data + bytes(16)

    class Trusting:
        real = aead.AESGCM

        def __init__(self, key: bytes):
            self.inner = self.real(key)

        def encrypt(self, *a: Any) -> bytes:
            return self.inner.encrypt(*a)

        def decrypt(self, _nonce: bytes, sealed: bytes, _more: Any) -> bytes:
            return sealed[:-16]

    def broken(_key: bytes) -> Any:
        raise OSError("no such instruction")

    for bad in (Wrong, Trusting, broken):
        seal.available.cache_clear()
        monkeypatch.setattr(aead, "AESGCM", bad)
        assert seal.available() is False
    monkeypatch.undo()
    seal.available.cache_clear()
    assert seal.available() is True
