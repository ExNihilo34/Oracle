"""The quick seal of a tunnel between two machines (Oracle 3.9): AES-256-GCM.

Every byte between two machines is encrypted and signed. ``oracle.cluster.Sealer`` does that with
Python's own hashlib alone, which one processor core manages at about 180 MB/s: a model that is
lent over a Thunderbolt or 10-gigabit cable waited for the seal, not for the cable. AES-256-GCM
from the ``cryptography`` package uses the processor's own instructions for it, many times as fast.

Both machines must have it. The lending machine names it in its signed status (``SEALS``), so
nobody on the way can hide it; the machine that opens a tunnel then names it in its hello, and
both put it in front of what their proofs cover (``cluster.tunnel_open``). A machine that doesn't
name it (Oracle before 3.9, or a processor where ``available()`` says no) keeps the older seal.

AES-GCM must never see the same nonce twice under one key. Here the nonce is the number of the
chunk, and each direction of each tunnel has a key of its own (HKDF over the pairing secret and
both machines' fresh nonces, under a label only this seal uses), so it can't.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import struct
from typing import Any

log = logging.getLogger(__name__)

NAME = "aes256gcm"
KEY_LABEL = b"oracle-tunnel-v2-aes256gcm"  # HKDF: never the keys of the older seal
HEAD = 4  # the length of the chunk's text, which the signature covers too
TAG = 16


@functools.lru_cache(maxsize=1)
def available() -> bool:
    """Whether this computer has a working AES-256-GCM: checked once against a published test
    vector (NIST's GCM test case 14, and that a changed tag is refused)."""
    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        aead, nonce = AESGCM(bytes(32)), bytes(12)
        sealed = aead.encrypt(nonce, bytes(16), None)
        if sealed.hex() != "cea7403d4d606b6e074ec5d3baf39d18d0d1c8a799996bf0265b98b5d48ab919":
            log.warning("AES-256-GCM gives wrong results on this computer; the older seal is used")
            return False
        try:
            aead.decrypt(nonce, sealed[:-1] + bytes([sealed[-1] ^ 1]), None)
        except InvalidTag:
            return True
        log.warning("AES-256-GCM accepts changed data on this computer; the older seal is used")
    except Exception as e:  # noqa: BLE001 (whatever is wrong with the library, the older seal works)
        log.info("no AES-256-GCM on this computer (%s); the older seal is used", e)
    return False


def names() -> list[str]:
    """What a machine says in its signed status."""
    return [NAME] if available() else []


class QuickSealer:
    """One direction of a tunnel, like ``cluster.Sealer``: chunks are numbered, encrypted and
    signed, so nothing can be read, changed, added, dropped, repeated or reordered on the way
    unnoticed, and the end is a signed chunk of its own.

    On the wire: 4 bytes length of the text, the encrypted text, 16 bytes tag."""

    def __init__(self, key: bytes, longest: int):
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        if len(key) != 32:
            raise ValueError("a key of 32 bytes is needed")
        self.key, self.longest, self.seq = key, longest, 0
        self._aead, self._invalid = AESGCM(key), InvalidTag

    def _nonce(self) -> bytes:
        """The next chunk's number; used once, whatever becomes of the chunk."""
        n = self.seq
        self.seq += 1
        return struct.pack(">IQ", 0, n)  # (raises after 2**64 chunks instead of starting again)

    def seal(self, data: bytes) -> bytes:
        if len(data) > self.longest:
            raise ValueError("chunk too long")
        head = struct.pack(">I", len(data))
        return head + self._aead.encrypt(self._nonce(), data, head)

    def end(self) -> bytes:
        """The signed end of this direction (a chunk with nothing in it)."""
        return self.seal(b"")

    async def read(self, reader: asyncio.StreamReader) -> bytes:
        """The next chunk, opened; b"" at the signed end. Raises ValueError if anything was
        changed, or if the stream stops without its end (cut short on the way)."""
        try:
            head = await reader.readexactly(HEAD)
        except asyncio.IncompleteReadError as e:
            raise ValueError("ended without its end mark" if not e.partial else "cut short") from e
        (n,) = struct.unpack(">I", head)
        if n > self.longest:  # (before anything of that size is waited for or kept)
            raise ValueError("bad chunk size")
        try:
            sealed = await reader.readexactly(n + TAG)
        except asyncio.IncompleteReadError as e:
            raise ValueError("cut short") from e
        try:
            return self._aead.decrypt(self._nonce(), sealed, head)
        except self._invalid as e:
            raise ValueError("chunk not signed") from e


def offered(info: Any) -> bool:
    """Whether a machine's signed status names the quick seal, and this computer has it."""
    said = info.get("seals") if isinstance(info, dict) else None
    return isinstance(said, list) and NAME in said and available()
