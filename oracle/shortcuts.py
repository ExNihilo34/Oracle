"""Reading Windows shortcut files (``.lnk``): what they open, with which arguments, in which folder.

For ``open_app`` (``oracle.screen``) and for what a command starts (``oracle.starts``). Only the bytes
of the file are read: no shell, no lookup, on any system.
"""

from __future__ import annotations

import os
import re
import struct
import sys
from collections.abc import Mapping
from typing import NamedTuple


class Shortcut(NamedTuple):
    target: str  # the program file
    arguments: str
    folder: str = ""  # where it runs ("" when the shortcut doesn't say)


_LNK_CLSID = bytes.fromhex("0114020000000000c000000000000046")
_HAS_IDLIST, _HAS_LINKINFO, _HAS_NAME, _HAS_RELPATH, _HAS_WORKDIR, _HAS_ARGS, _HAS_ICON, _IS_UNICODE = (
    0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x40, 0x80)
_HAS_EXP_STRING = 0x200
_ENV_BLOCK = 0xA0000001
_ENV_VAR_RE = re.compile(r"%([^%]{1,64})%")
# Shortcuts written without Unicode hold their text in the PC's own ANSI code page ("mbcs" on
# Windows: cp1252 in the US and western Europe, cp932 in Japan, ...).
_ANSI = "mbcs" if sys.platform == "win32" else "cp1252"


def _cstring(data: bytes, start: int, *, wide: bool) -> str:
    if start <= 0 or start >= len(data):
        return ""
    if wide:
        end = start
        while end + 1 < len(data) and data[end:end + 2] != b"\0\0":
            end += 2
        return data[start:end].decode("utf-16-le", "replace")
    end = data.find(b"\0", start)
    return data[start:end if end >= 0 else len(data)].decode(_ANSI, "replace")


def read_shortcut(data: bytes, environ: Mapping[str, str] | None = None) -> Shortcut | None:
    """A Windows shortcut file (``.lnk``, [MS-SHLLINK]) -> its target program and arguments, read
    by Oracle itself (no shell). None for anything that isn't a readable shortcut to a file
    (Store apps have no file path). ``%VAR%`` in a target is filled from ``environ``."""
    try:
        return _read_shortcut(data, environ if environ is not None else os.environ)
    except (struct.error, IndexError, ValueError):
        return None


def _read_shortcut(data: bytes, environ: Mapping[str, str]) -> Shortcut | None:
    if len(data) < 0x4C or struct.unpack_from("<I", data, 0)[0] != 0x4C or data[4:20] != _LNK_CLSID:
        return None
    flags = struct.unpack_from("<I", data, 0x14)[0]
    wide = bool(flags & _IS_UNICODE)
    pos = 0x4C
    if flags & _HAS_IDLIST:
        pos += 2 + struct.unpack_from("<H", data, pos)[0]
    target = ""
    if flags & _HAS_LINKINFO:
        info = pos
        size, header, info_flags, _volume, base, _net, suffix = struct.unpack_from("<7I", data, info)
        if size < header or info + size > len(data):
            return None
        block = data[info:info + size]
        if info_flags & 0x1:
            if header >= 0x24:
                base_w, suffix_w = struct.unpack_from("<2I", block, 0x1C)
                target = _cstring(block, base_w, wide=True) + _cstring(block, suffix_w, wide=True)
            else:
                target = _cstring(block, base, wide=False) + _cstring(block, suffix, wide=False)
        pos += size
    strings: dict[int, str] = {}
    for flag in (_HAS_NAME, _HAS_RELPATH, _HAS_WORKDIR, _HAS_ARGS, _HAS_ICON):
        if flags & flag:
            count = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            length = count * 2 if wide else count
            if pos + length > len(data):
                return None
            raw = data[pos:pos + length]
            strings[flag] = raw.decode("utf-16-le" if wide else _ANSI, "replace")
            pos += length
    if not target and flags & _HAS_EXP_STRING:
        while pos + 8 <= len(data):
            block_size, signature = struct.unpack_from("<2I", data, pos)
            if block_size < 4:
                break
            if signature == _ENV_BLOCK and block_size >= 0x314:
                unicode = data[pos + 8 + 260:pos + 8 + 260 + 520]
                ansi = data[pos + 8:pos + 8 + 260]
                text = unicode.decode("utf-16-le", "replace").split("\0", 1)[0] or \
                    ansi.decode(_ANSI, "replace").split("\0", 1)[0]
                target = _ENV_VAR_RE.sub(lambda m: str(environ.get(m.group(1), environ.get(m.group(1).upper(),
                                                                                           m.group(0)))), text)
                break
            pos += block_size
    if not target or "%" in target:
        return None
    return Shortcut(target, strings.get(_HAS_ARGS, ""), strings.get(_HAS_WORKDIR, ""))
