"""Deletions that lose nothing: a file that the same command writes again right after (after Oracle 3.12.0).

``rm -f main.py && cat > main.py <<'EOF' ...`` leaves what ``cat > main.py <<'EOF' ...`` alone leaves, and Oracle
doesn't ask about that one. Jake decided on 2026-12-27 that Auto needn't ask about the first either. Exactly this
counts, and every other deletion is asked about as before:

* ``rm`` without options or with ``-f``, and files named in full: no folder (``-r``), wildcard, variable, ``~``,
  ``..`` or hidden file;
* the very next commands, joined by ``&&``, write every one of those files from the start: ``cat > file <<WORD``
  with its text, or ``echo`` or ``printf`` with plain text. ``>>`` adds to a file, so it doesn't count;
* everything before it in the command is simple, too: programs that run on their own (``ls``, ``python3``), ``cd``
  and the like, with plain words. After anything this module doesn't know, nothing counts: it could have given
  ``cat`` or ``rm`` another meaning.

It is about deleting only. What the text says about trading, keys or a listed program is looked at unchanged.
"""

from __future__ import annotations

import re

__all__ = ["without_rewrites"]

_PART = r"[A-Za-z0-9_][\w.-]*"
_PATH = rf"(?:\./|/)?{_PART}(?:/{_PART})*"
_SPACED = r"[A-Za-z0-9_][\w. -]*"
_NAME = rf"(?:'(?:\./|/)?{_SPACED}(?:/{_SPACED})*'|\"(?:\./|/)?{_SPACED}(?:/{_SPACED})*\"|{_PATH})(?=[ \t;&]|$)"
_GAP = r"[ \t]+"
_WORD = r"(?:'[^']*'|\"[^\"$`\\!]*\"|[\w.,:/=+@%-]+)"

_DELETE = re.compile(rf"rm(?:{_GAP}-f)?((?:{_GAP}{_NAME})+)", re.A)
_FILE = re.compile(rf"cat[ \t]*>[ \t]*({_NAME})[ \t]*<<[ \t]*(?:'(\w+)'|\"(\w+)\"|(\w+))", re.A)
_LINE = re.compile(rf"(?:echo|printf)(?:{_GAP}{_WORD})+{_GAP}>[ \t]*({_NAME})", re.A)
# (Programs, and words of the shell that change nothing in it. What they do themselves is judged elsewhere: oracle.risks.)
_PROGRAMS = r"(?:ls|pwd|true|sleep|wc|head|tail|grep|cat|sort|diff|date|which|echo|printf|find|mkdir|touch|cp|python[\d.]*|pytest|node|git)"
_PLAIN = re.compile(rf"(?:cd{_GAP}{_NAME}|set{_GAP}-e|{_PROGRAMS}(?:{_GAP}(?:2>&1|2>[ \t]*/dev/null|{_WORD}))*)(?=[ \t]*(?:[;&|]|$))", re.A)
_JOIN = re.compile(r"[ \t]*(&&|;|\|(?!\|)|$)[ \t]*")


def _same(name: str) -> str:
    return name.strip("'\"").removeprefix("./")


def without_rewrites(command: str) -> str:
    """``command`` with ``true`` in the place of each deletion that the same command makes good at once."""
    lines = command.split("\n")
    row = 0
    while row < len(lines):
        first, line = row, lines[row]
        row += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cuts, ends, known = _read_line(line)
        for end in ends:  # (the texts of the files come after the line, one after the other)
            while row < len(lines) and lines[row] != end:
                row += 1
            if row == len(lines):
                return "\n".join(lines)  # (it doesn't end: nothing in this line is sure)
            row += 1
        for start, stop in reversed(cuts):
            line = line[:start] + "true" + line[stop:]
        lines[first] = line
        if not known:
            break
    return "\n".join(lines)


def _read_line(line: str) -> tuple[list[tuple[int, int]], list[str], bool]:
    """(where the deletions stand that count, the words that end the texts after the line, is all of it known?)"""
    cuts: list[tuple[int, int]] = []
    ends: list[str] = []
    waiting: set[str] = set()  # deleted, and not written yet
    place = (0, 0)
    at = len(line) - len(line.lstrip(" \t"))
    while at < len(line):
        wrote = _FILE.match(line, at) or _LINE.match(line, at)
        gone = None if wrote else _DELETE.match(line, at)
        found = wrote or gone or _PLAIN.match(line, at)
        joined = _JOIN.match(line, found.end()) if found else None
        if found is None or joined is None or (waiting and not wrote):
            return cuts, ends, False
        if wrote:
            if wrote.re is _FILE:
                ends.append(next(word for word in wrote.groups()[1:] if word))
            if waiting:
                waiting.discard(_same(wrote.group(1)))
                if not waiting:
                    cuts.append(place)
        elif gone:
            waiting = {_same(name) for name in re.findall(_NAME, gone.group(1), re.A)}
            place = gone.span()
        if waiting and joined.group(1) != "&&":
            return cuts, ends, False
        at = joined.end()
    return cuts, ends, not waiting
