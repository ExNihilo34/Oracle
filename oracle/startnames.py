"""The names of what a script starts, for the person's "Always ask about" list (after Oracle 3.11.1).

``start example`` in a harmlessly named script leads to no file that ``oracle.starts`` could follow, so only
its words say what it opens. A word in a comment, in a printed text or in the path of a file that is only read
starts nothing, and must not make Oracle ask. So this reads the script as commands and gives back only the
names of what they start: of ``start "" Example /min`` that is ``Example``, of ``echo Example`` nothing.
``oracle.risks`` calls it only for a script that has a word of the list in it somewhere.

What can't be told from the text isn't given back: a name that comes from an argument, a file, a question or
another program, one that is put together from letters, and the arguments of a program nobody knows
(``launcher.exe example``). Nothing is run and no file is read here.
"""

from __future__ import annotations

import ast
import contextlib
import itertools
import json
import re
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextvars import ContextVar

from oracle import starts

SECONDS = 2.0
MAX_NAMES = 2_000
MAX_VALUES = 40  # values of one variable
_DEPTH = 5
_late: ContextVar[float] = ContextVar("late", default=float("inf"))
_Word = tuple[str, bool]  # (the word, was it in quotes?)

# As ``starts._TOKEN``, for texts of any length: the rest of a long text must not become commands.
_TOKEN = re.compile(r"\"([^\"\n]*)\"|'([^'\n]*)'|([\n;|&(){}])|([^\s\"'|;&<>(){},]+)")
_BREAK = "\x02"  # a new line inside quotes
_SPACE = "\x01"  # an escaped space, or another escaped sign, in a word

# Opening one of these shows it in the program for it.
_DOCUMENTS = frozenset({
    ".txt", ".md", ".rtf", ".pdf", ".log", ".csv", ".tsv", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".epub",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".heic", ".svg", ".tif", ".tiff", ".mp3", ".wav", ".flac", ".m4a", ".ogg", ".mp4",
    ".mkv", ".mov", ".avi", ".webm", ".zip", ".html", ".htm", ".json", ".xml", ".yaml", ".yml", ".ini", ".toml"})
_PROGRAMS = starts.SCRIPTS | starts.OPAQUE | starts.LINKS | {".msi", ".pkg", ".workflow", ".appref-ms", ".bash", ".gadget"}
_NO_START = re.compile(r"^(?:https?|mailto|file|ms-settings):", re.I)

# Programs that start the one named after them, and their options that take a value.
_WRAPPERS = frozenset({
    "sudo", "doas", "nice", "ionice", "renice", "timeout", "gtimeout", "env", "nohup", "setsid", "stdbuf", "caffeinate", "watch", "taskset",
    "xargs", "parallel", "time", "exec", "command", "builtin", "call", "then", "do", "else", "elif", "if", "while", "until", "not", "!",
    "try", "finally", "catch", "winpty", "conhost", "wt", "wsl", "wscript", "cscript", "mshta", "rundll32", "regsvr32", "msiexec", "arch",
    "chrt", "unbuffer", "script", "psexec", "strace", "gdb", "uvx", "npx", "bunx", "pipx", "&", ".", "source", "@call"})
_TAKES = re.compile(r"^(?:-[ugnIPLskhpdCt]|-(?:n|S)|--(?:user|signal|adjustment|max-args|chdir)|/(?:user|i|package))$", re.I)
_RUN_WORD = {  # program -> the words after which it names another one
    "uv": ("run",), "poetry": ("run",), "pdm": ("run",), "hatch": ("run",), "rye": ("run",), "pipenv": ("run",), "conda": ("run",),
    "pipx": ("run",), "docker": ("run", "start", "restart", "exec", "up"), "podman": ("run", "start", "restart", "exec", "up"),
    "docker-compose": ("up", "start", "restart", "run", "exec"), "brew": ("start", "restart", "run"), "flatpak": ("run",), "snap": ("run",),
    "dotnet": ("run", "exec"), "pm2": ("start", "restart")}
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish"})
_INTERPRETERS = re.compile(r"^(?:python[\d.]*w?|pyw?|pypy3?|ipython3?|node|deno|bun|tsx|ts-node|nodemon|electron|ruby|perl|php|lua|java|javaw|dotnet|"
                           r"rscript|julia|osascript|autohotkey(?:32|64)?|(?:ba|z|da|k|fi)?sh)$", re.I)
_STARTS_IT = frozenset({"start-process", "saps", "start", "invoke-item", "ii", "start-job"})
_VALUED = re.compile(r"^-(?:workingdirectory|wo\w*|windowstyle|wi\w*|verb|verb|credential|cr\w*|redirect\w*|r\w+|name|executionpolicy|ep?|ex\w*|version|psconsolefile|"
                     r"inputformat|outputformat|configurationname|custompipename|settingsfile)$", re.I)

# Terminals in a terminal: ``tmux new -d -s name 'example'``, ``screen -dmS name example``.
_TMUX = frozenset({"new", "new-session", "neww", "new-window", "splitw", "split-window", "respawnp", "respawn-pane", "respawnw", "respawn-window",
                   "send", "send-keys", "run", "run-shell", "popup", "display-popup", "displayp", "pipe-pane", "pipep", "if-shell", "if"})
_TMUX_ONLY = _TMUX - {"new", "send", "run", "popup", "if"}  # (they say it by themselves: tmux new -d \\; send-keys example Enter)
_TMUX_VALUE = re.compile(r"^-\w*[sntxyceFTN]$")
_SCREEN_VALUE = re.compile(r"^-(?:[a-zA-Z]*S|[cehpstT])$")

# ``Join-Path $folder "example.exe"``, and what else puts a path together in PowerShell.
_PS_WORD = r"(?:\"[^\"\n]*\"|'[^'\n]*'|\((?!\s*(?:Join-Path|\[))[^()\n]*\)|[^\s()|;,\"']+)"
_JOIN_PATH = re.compile(r"(?P<open>\(\s*)?(?<![\w-])Join-Path(?P<words>(?:[ \t]+(?:-(?:Path|ChildPath|AdditionalChildPath)[ \t]+)?" + _PS_WORD + r"(?:[ \t]*,[ \t]*" + _PS_WORD +
                        r"){0,5}){1,6})[ \t]*(?P<close>\))?|(?P<around>(?<=\s)\(\s*)?\[(?:System\.)?IO\.Path\]::Combine\((?P<list>[^()\n]*)\)(?P<end>\s*\))?", re.I)

_LOOP = re.compile(r"\bfor(?:each)?\s+(?:/[a-z]\s+(?:\"[^\"\n]*\"\s+)?)?(?P<sh>[A-Za-z_]\w*)\s+in\s+(?P<items>[^\n;]*)|"
                   r"\bfor\s+(?:/[a-z]\s+)?%%?~?(?P<bat>\w)\s+in\s*\((?P<list>[^)\n]*)\)|"
                   r"\bforeach\s*\(\s*\$(?P<ps>\w+)\s+in\s+(?P<some>[^\n{]*)\)", re.I)
_ARRAY = re.compile(r"(?<![\w$-])\$?(?P<name>[A-Za-z_]\w*)(?:\s*\+?=\s*(?:@\(|\((?=\s*[\"']))|(?<!\$)(?<!\$\w)\+?=\()(?P<items>[^()]*)\)")
_PS_LIST = re.compile(r"\$(?P<name>\w+)\s*\+?=\s*(?P<items>(?:\"[^\"\n]*\"|'[^'\n]*')(?:\s*,\s*(?:\"[^\"\n]*\"|'[^'\n]*'))+)")
_MADE = re.compile(r"(?:^|[\n;}])[ \t]*(?:function\s+(?P<ps>[\w-]+)|(?P<sh>[\w-]+)[ \t]*\([ \t]*\))", re.I)
_VARIABLE = re.compile(r"\$\{(\w+)(?:\[[^\]]*\])?\}|\$(?:env:|script:|global:)?(\w+|[@*])|%%?~?(\w+)%?|!(\w+)!", re.I)
_CASE = re.compile(r"(?P<before>\bcase\s{1,9}(?:\"[^\"\n]{0,200}\"|[^\s\"]{1,200})\s{1,9}in\b\s{0,99}|;;&?\s*|;&\s*)\(?[ \t]*(?P<label>[^()\n;`]{1,300})\)")

_SH_SIGNS = re.compile(r"\\.|(?P<q>'[^']*'|\"(?:\\.|[^\"\\])*\")|(?P<c>(?<![^\s;(&|])#[^\n]*)", re.S)
_PS_SIGNS = re.compile(r"`.|(?P<q>'[^']*'|\"(?:`.|[^\"`])*\")|(?P<c><#.*?(?:#>|$)|(?<![^\s;(&|{])#[^\n]*)", re.S)
_BAT_REMARK = re.compile(r"(?im)^[ \t]*@?(?:rem(?:[ \t][^\n]*)?|::[^\n]*)$|&[ \t]*(?:rem\b|::)[^\n]*")

# How the other languages start something, with the name right behind it.
_TEXT = r"(?:\"((?:\\.|[^\"\\\n])*)\"|'((?:\\.|[^'\\\n])*)'|`([^`\n]*)`|([A-Za-z_$]\w*))"
_CALLS = re.compile(r"(?:(?<![\w.])(?:system|exec|passthru|shell_exec|proc_open|popen|spawn|Open3\.\w+|IO\.popen|Process\.spawn|os\.execute|io\.popen|system2)|"
                    r"\b(?:execSync|execFile|execFileSync|spawnSync|fork|execa|execaSync|execaCommand|openPath|ShellExecute|ShellExec|WinExec)|"
                    r"\b(?:child_process|cp|childProcess|Bun|shell|require\([^()\n]*\))\.(?:exec|spawn)|\bDeno\.Command|"
                    r"\[(?:System\.)?(?:Diagnostics\.)?Process\]::Start|(?P<com>\.(?:Run|Exec|ShellExecute|Launch)))(?!\w)\s*\(?\s*\[?\s*" + _TEXT, re.I)
_CALL_ARGS = re.compile(r"\s*,\s*\[([^\]\n]*)\]")
_APPLE = re.compile(r"\bdo\s+shell\s+script\s+\"((?:\\.|[^\"\\])*)\"|\btell\s+app(?:lication)?\s+(?:id\s+)?\"([^\"\n]+)\"|"
                    r"\bapp(?:lication)?\s+(?:id\s+)?\"([^\"\n]+)\"\s+to\s+(?:activate|launch|run|open)|\b(?:activate|launch|run)\s+app(?:lication)?\s+(?:id\s+)?\"([^\"\n]+)\"", re.I)
_AHK = re.compile(r"(?im)^[ \t]*(?:Run|RunWait|Run,|RunWait,)[ \t]*[,(]?[ \t]*(?:\"([^\"\n]*)\"|'([^'\n]*)'|([^\n,;]+))")
_RUBY = re.compile(r"(?:%x[{(\[]|(?<![\w\\])`)([^`\n})\]]+)[`})\]]")
_JS_VALUE = re.compile(r"(?:\b(?:const|let|var|my|local)\s+|(?m:^)[ \t]*)\$?([A-Za-z_]\w*)\s*:?=\s*(?:\"([^\"\n]*)\"|'([^'\n]*)'|`([^`\n]*)`)")


def names(text: str, kind: str) -> list[str]:
    """The names of what a script of this ``kind`` (".sh", ".ps1", ".py") starts, "" being a line for a
    terminal of any system. Each is a program, a script, a module or a service as the script names it.
    A TimeoutError: it isn't read to its end after ``SECONDS``."""
    out: list[str] = []
    late = _late.set(time.monotonic() + SECONDS)
    try:
        for name in itertools.islice(_names(text, kind, 0), MAX_NAMES):
            out.append(name)
    except RecursionError:
        pass
    finally:
        _late.reset(late)
    return [name for name in dict.fromkeys(name.replace(_SPACE, " ") for name in out) if name and not _NO_START.match(name) and starts._ending(name) not in _DOCUMENTS]


def _names(text: str, kind: str, depth: int) -> Iterator[str]:
    if time.monotonic() > _late.get():
        raise TimeoutError
    if depth > _DEPTH or not text.strip():
        return
    if kind in starts.PYTHON:
        yield from _python(text, depth)
    elif kind == ".ipynb":
        yield from _notebook(text, depth)
    elif kind in starts.OTHER or kind == ".scpt":
        yield from _other(text, kind, depth)
    else:
        yield from _shell(text, kind, depth)


# -- shells ------------------------------------------------------------------------------------


def _cleaned(text: str, kind: str) -> str:
    """Without comments and without the texts of files it writes; a text over several lines is one word."""
    def sign(found: re.Match[str]) -> str:
        at = found.start()
        if kind not in (".ps1", ".psm1") and re.match(r"\\[ ()&;|'\"]", found.group()) and at and not text[at - 1].isspace():
            word = re.split(r"\s", text[max(0, at - 300):at])[-1]
            if kind or found.group() != "\\ " or "\\" not in word:  # (C:\\tools\\ is a folder, in a line for any system)
                return _SPACE
        return "" if found.group("c") else found.group().replace("\n", _BREAK)

    text = text.replace("\r\n", "\n")
    if kind in (".bat", ".cmd"):
        return re.sub(r"\^\n", " ", _BAT_REMARK.sub("", text))
    text, _written = starts._without_files(text)
    if kind in (".ps1", ".psm1"):
        return re.sub(r"`\n", " ", _PS_SIGNS.sub(sign, text))
    return _CASE.sub(lambda m: m.group("before") + " ; ", re.sub(r"\\\n", " ", _SH_SIGNS.sub(sign, text)))


def _path_put_together(found: re.Match[str]) -> str:
    if bool(found.group("open")) > bool(found.group("close")) or bool(found.group("around")) > bool(found.group("end")):
        return found.group()
    words = re.findall(_PS_WORD, found.group("words") or found.group("list") or "")
    parts = ["_" if word.startswith("(") else word.strip("\"'") for word in words if not re.match(r"^-\w+$", word)]
    return '"' + "\\".join(part.rstrip("\\/") for part in parts if part) + '"' + ("" if found.group("open") or found.group("around") else found.group("close") or found.group("end") or "")


class _Shell:
    """One shell script: its variables, and the functions that it makes itself."""

    def __init__(self, text: str, kind: str, depth: int) -> None:
        self.kind, self.depth = kind, depth
        self.nested = 0  # commands in the command that is read now
        self.power = kind in (".ps1", ".psm1")
        self.values: dict[str, list[str]] = {}
        self.own = {(m.group("ps") or m.group("sh")).lower() for m in _MADE.finditer(text)}
        self.handed: list[str] = []  # what its own functions are called with
        self.through = False  # does a name come from what a function is called with?
        for name, a, b, c in starts._SET.findall(text):
            self.keep(name, [a or b or c])
        for found in itertools.chain(_LOOP.finditer(text), _ARRAY.finditer(text), _PS_LIST.finditer(text)):
            groups = found.groupdict()
            name = groups.get("name") or groups.get("sh") or groups.get("bat") or groups.get("ps") or ""
            items = groups.get("items") or groups.get("list") or groups.get("some") or ""
            self.keep(name, [a or b or word for a, b, _stop, word in _TOKEN.findall(items)])

    def keep(self, name: str, values: Iterable[str]) -> None:
        kept = self.values.setdefault(name.lower(), [])
        kept += [value for value in values if value and value not in kept][:MAX_VALUES - len(kept)]

    def filled(self, word: str) -> list[str]:
        """Every way to read a word with variables in it."""
        out = [word]
        for _ in range(3):
            more = []
            for one in out:
                found = next((m for m in _VARIABLE.finditer(one) if self.values.get(self.name(m))), None)
                more += [one] if found is None else [one[:found.start()] + value + one[found.end():] for value in self.values[self.name(found)]]
            if more == out:
                break
            out = list(dict.fromkeys(more))[:MAX_VALUES]
        for one in out:
            self.through = self.through or any(not self.values.get(self.name(m)) for m in _VARIABLE.finditer(one))
        return out

    @staticmethod
    def name(found: re.Match[str]) -> str:
        return next(group for group in found.groups() if group).lower()

    def line(self, words: str) -> Iterator[str]:
        """The names in a line that is handed to a shell as a text."""
        for text in self.filled(words.replace(_BREAK, "\n")):
            yield from _names(text, self.kind, self.depth + 1)

    def rest(self, words: Sequence[_Word]) -> Iterator[str]:
        """The command that another one starts: a text in quotes, or simply the words that follow."""
        if len(words) == 1 and words[0][1] and re.search(r"\s", words[0][0]) and not re.match(r"^(?:[A-Za-z]:|[./~\\])[^;|&]*\.\w+$", words[0][0]):
            yield from self.line(words[0][0])
            yield _as_name(words[0][0])
        elif words:
            yield from self.command(list(words), True)

    def command(self, words: list[_Word], started: bool = False) -> Iterator[str]:
        """What one command starts. ``started``: a word before it says that this is started."""
        if self.nested < 20:  # (sudo nice env ...)
            self.nested += 1
            yield from self.one(words, started)
            self.nested -= 1

    def one(self, words: list[_Word], started: bool) -> Iterator[str]:
        while words and (re.match(r"^\$?[\w:]+\+?=", words[0][0]) and not words[0][1] or words[0][0] in ("@", "=")):
            words = words[1:]
        if not words:
            return
        (word, quoted), after = words[0], words[1:]
        word = word if quoted else word.lstrip("@") or word
        if not quoted and after and after[0][0] in ("=", "+=") and word.startswith("$"):  # ($x = Start-Process example -PassThru)
            if after[1:] and not after[1][1]:
                yield from self.command(after[1:])
            return
        if after and after[0][0] == "=" and not started:  # (@{ example = 1 })
            return
        if word.lower() == "call" and after and after[0][0].startswith(":"):
            self.handed += [w for w, _q in after[1:]]
            return
        if word.startswith((":", "#", "[", "-", "/?")) and not started or (self.power and not started and (quoted or word.startswith("$"))):
            return
        head, plain = starts._stem(word).lower(), [w for w, _q in words]
        if starts._BY_NAME.search(" ".join(plain)):
            yield from plain[1:]
            return
        if head in _STARTS_IT and (self.power or head != "start-job" and (head != "ii")):
            yield from self.opened(head, after)
        elif head in ("open", "xdg-open", "gnome-open", "explorer", "gio"):
            yield from self.shown(head, after)
        elif head == "cmd":
            at = next((i for i, (w, q) in enumerate(after) if not q and re.match(r"^/{1,2}[ckr]", w, re.I)), None)
            if at is not None:
                glued = after[at][0].lstrip("/")[1:]
                yield from self.rest([*([(glued, False)] if glued else []), *after[at + 1:]])
        elif head in ("powershell", "pwsh"):
            yield from self.powershell(after)
        elif head in ("iex", "invoke-expression", "eval", "runas", "forfiles", "invoke-command", "icm", "su"):
            for given, was in after:
                if was or head == "eval":
                    yield from self.line(given)
        elif head in ("schtasks", "at", "crontab"):
            return
        elif head == "find" or head in ("fd", "fdfind"):
            at = next((i for i, (w, _q) in enumerate(after) if re.fullmatch(r"-(?:exec|ok)(?:dir)?|-x|-X", w)), None)
            if at is not None:
                yield from self.command(after[at + 1:], True)
        elif _INTERPRETERS.match(head):
            yield word
            yield from self.interpreter(head, after)
            yield from self.runner(head, after)
        elif head == "tmux":
            at = next((i for i, (w, _q) in enumerate(after) if w in _TMUX), None)
            yield from self.tab(after[at + 1:], _TMUX_VALUE) if at is not None else ()
        elif head in _TMUX_ONLY:
            yield from self.tab(after, _TMUX_VALUE)
        elif head == "screen":
            yield from self.tab(after, _SCREEN_VALUE)
        elif head in _RUN_WORD:
            yield from self.runner(head, after)
        elif head in _WRAPPERS:
            yield from self.wrapped(after)
        elif head in ("function", "return", "param", "class", "enum", "for", "foreach", "case", "switch", "goto", "in", "title", "rem", "help", "man"):
            if head == "return":
                yield from self.command(after)
        elif head in starts._QUIET or starts._CMDLET.match(head):
            return
        else:
            if head in self.own:
                self.handed += [w for w, _q in after if not w.startswith("-")]
            for one in self.filled(word):
                yield one
                if one != word and re.search(r"\s", one):  # (CMD="open -a Example"; $CMD)
                    yield from self.line(one)
                elif one != word and starts._stem(one).lower() != head:  # ($RUN example)
                    yield from self.command([(one, False), *after], True)

    def wrapped(self, after: Sequence[_Word]) -> Iterator[str]:
        skip = False
        for i, (word, quoted) in enumerate(after):
            if skip:
                skip = False
            elif not quoted and (word.startswith("-") or re.match(r"^/[a-z:]", word, re.I) or re.match(r"^[\d.]+[smhd]?$", word) or re.match(r"^\w+=", word)):
                skip = bool(_TAKES.match(word))
            else:
                yield from self.rest(after[i:])
                return

    def tab(self, after: Sequence[_Word], takes: re.Pattern[str]) -> Iterator[str]:
        """What a new window of ``tmux`` or ``screen`` runs, or what is typed into one."""
        at = 0
        while at < len(after) and not after[at][1] and after[at][0].startswith("-"):
            if takes is _SCREEN_VALUE and re.match(r"^-\w*(?:[rx]|ls|list|wipe)$", after[at][0]):  # (goes back to one that runs)
                return
            if after[at][0] == "-X":
                at += 1 + (at + 1 < len(after) and after[at + 1][0] in ("stuff", "screen", "exec"))
                break
            at += 2 if takes.match(after[at][0]) else 1
            while at < len(after) and re.fullmatch(r"\d+%?", after[at][0]):  # (a size)
                at += 1
        words = [((word if not quoted else re.sub(r"(?:\\n|\\r|\^M|\$)+$", "", word)), quoted) for word, quoted in after[at:]]
        for word, quoted in words:
            if quoted and re.search(r"\s", word):
                yield from self.line(word)
        if words:
            yield from self.command([(words[0][0], False), *words[1:]], True) if not re.search(r"\s", words[0][0]) else ()

    def runner(self, head: str, after: Sequence[_Word]) -> Iterator[str]:
        """``uv run example``, ``docker start example``."""
        for i, (word, _quoted) in enumerate(after):
            if word in _RUN_WORD.get(head, ()):
                yield from (w for w, _q in after[i + 1:i + 8] if head in ("docker", "podman", "docker-compose", "brew", "pm2") and not w.startswith("-"))
                yield from self.wrapped(after[i + 1:])
                return

    def interpreter(self, head: str, after: Sequence[_Word]) -> Iterator[str]:
        plain = [word for word, _quoted in after]
        python = head.startswith(("py", "ipy"))
        if python and (module := starts._module_of(plain)):
            yield from self.filled(module)
            return
        skip = False
        for i, word in enumerate(plain):
            if skip:
                skip = False
            elif re.match(r"^-(?:\w*[ce]|-eval|p|r)$", word) and i + 1 < len(plain):
                kind = ".py" if python else ".sh" if head in _SHELLS else ".applescript" if head == "osascript" else ".js"
                for code in self.filled(plain[i + 1].replace(_BREAK, "\n")):
                    yield from _names(code, kind, self.depth + 1)
                if head != "osascript":
                    return
                skip = True
            elif word.startswith("-"):
                skip = bool(re.match(r"^-[WXo]$", word)) or word == "-jar" and False
            elif word not in ("run", "&"):
                yield from self.filled(word)
                return

    def opened(self, head: str, after: Sequence[_Word]) -> Iterator[str]:
        """``start`` and ``Start-Process``: the program, past a window's title and the options."""
        at, named = 0, head in ("start-process", "saps") or self.power
        while at < len(after):
            word, quoted = after[at]
            if not quoted and re.match(r"^-(?:f\w*|literalpath|path)$", word, re.I):
                pass
            elif not quoted and re.match(r"^-a\w*$", word, re.I):  # (its arguments, before its name)
                at += 1
                while at + 1 < len(after) and not after[at + 1][0].startswith("-"):
                    at += 1
            elif not quoted and (word.startswith("-") or re.match(r"^/\w+$", word)):
                at += bool(_VALUED.match(word) or word.lower() == "/d")
            elif not named and quoted and at == next((i for i, (w, q) in enumerate(after) if q), -1) and at + 1 < len(after) and \
                    not all(w.startswith("/") for w, _q in after[at + 1:]) and all(w.startswith("/") for w, _q in after[:at]):
                pass  # (the title)
            else:
                break
            at += 1
        if at >= len(after):
            return
        if head == "start-job":
            return  # (its block is a command of its own)
        (word, _quoted), rest = after[at], [pair for pair in after[at + 1:] if not re.match(r"^-a\w*$", pair[0], re.I)]
        for one in self.filled(word):
            yield one
            inner = starts._stem(one).lower()
            if _INTERPRETERS.match(inner) or inner in ("cmd", "powershell", "pwsh", "wsl", "wt", "wscript", "cscript", "explorer", "open"):
                # -ArgumentList "/c example" is one text, or a list of them
                words = [pair for w, q in rest for pair in ([(w, q)] if not q or inner in ("cmd",) and w[:1] != "/" else _words(w.replace(_BREAK, "\n")))]
                yield from self.command([(one, False), *words], True)

    def shown(self, head: str, after: Sequence[_Word]) -> Iterator[str]:
        """``open`` and ``explorer``: a program by its name, or a file, which counts when it is a program."""
        skip = False
        for i, (word, quoted) in enumerate(after):
            if word == "--args":
                return
            if skip:
                skip = False
                yield from self.filled(word)
            elif not quoted and re.match(r"^-\w*[ab]$", word) and head == "open":
                skip = i + 1 < len(after)
            elif word.startswith("-"):
                continue
            else:
                for one in self.filled(word):
                    if starts._ending(one) in _PROGRAMS or re.search(r"shell:appsfolder|^[a-z][\w+.-]+:(?!\\)", one, re.I):
                        yield one

    def powershell(self, after: Sequence[_Word]) -> Iterator[str]:
        at = 0
        while at < len(after):
            word, quoted = after[at]
            low = word.lower()
            if quoted or not low.startswith(("-", "/")):
                break
            if re.match(r"^[-/]f(?:i(?:le?)?)?$", low):
                yield from (one for w, _q in after[at + 1:at + 2] for one in self.filled(w))
                return
            if re.match(r"^[-/]e(?:c|nc\w*)?$", low):
                yield from (name for w, _q in after[at + 1:at + 2] for name in _names(starts._decoded(w), ".ps1", self.depth + 1))
                return
            if re.match(r"^[-/]c(?:o\w*)?$", low):
                at += 1
                break
            at += 2 if _VALUED.match(low) else 1
        rest = after[at:]
        inner = _Shell("", ".ps1", self.depth)
        inner.values = self.values
        if len(rest) == 1 and rest[0][1]:
            for text in self.filled(rest[0][0].replace(_BREAK, "\n")):
                yield from _names(text, ".ps1", self.depth + 1)
                yield text if starts._ending(text) in _PROGRAMS else ""
        elif rest:
            yield from inner.command(list(rest), True)


def _as_name(text: str) -> str:
    """A text that may be one name with spaces in it (``C:/Example App/x.exe``), else ""."""
    return text if starts._ending(text) in _PROGRAMS or re.match(r"^(?:[A-Za-z]:|[.~\w-]*[/\\])[^;|&\n]*$", text) or not re.search(r"\s", text) else ""


def _words(text: str) -> list[_Word]:
    return [((a or b or word).replace(_SPACE, " "), not word) for a, b, _stop, word in _TOKEN.findall(text) if a or b or word]


def _parts(text: str) -> Iterator[list[_Word]]:
    part: list[_Word] = []
    for a, b, stop, word in _TOKEN.findall(text):
        if stop:
            yield part
            part = [("&", False)] if stop == "&" else []  # (PowerShell's "& 'example.exe'")
        elif a or b or word:
            part.append(((a or b or word).replace(_SPACE, " "), not word))
    yield part


def _shell(text: str, kind: str, depth: int) -> Iterator[str]:
    raw = "\n".join(row for row in _cleaned(text, kind).split("\n") if row and not row.isspace())
    if kind in (".ps1", ".psm1", ""):
        for _ in range(4):  # (one in another)
            put, raw = raw, _JOIN_PATH.sub(_path_put_together, raw)
            if put == raw:
                break
    text = starts._plain_signs(raw)
    text = starts._TIMED.sub("", starts._REDIRECT_FIRST.sub(r"\1", starts._SHELL_PATH.sub(r"\2", text)))
    text = starts._CMD_IF.sub("; ", starts._CMD_GLUED.sub(r"\1 \2 /\3 ", text))
    text = starts._ESCAPED.sub(r"'\2'", starts.MESSAGE.sub(r"\1''", text))
    text = starts._REDIRECT.sub(" ", starts._SPLIT.sub("", text))
    shell = _Shell(text, kind, depth)
    # The items of a list or a loop are no commands.
    bare = _PS_LIST.sub(" ", _ARRAY.sub(" ", _LOOP.sub(" ", _MADE.sub("\n", text))))
    for inner in starts._within(bare):
        if not re.match(r"^\s*[\"'(]", inner):  # (a list: @("a", "b"))
            yield from _names(inner.replace(_BREAK, "\n"), kind, depth + 1)
    for given in starts._CMD_QUOTED.findall(text):
        yield from _names(given, kind, depth + 1)
    for part in _parts(bare):
        if time.monotonic() > _late.get():
            raise TimeoutError
        yield from shell.command(part)
    if shell.through:
        yield from (one for word in shell.handed for one in shell.filled(word))
    if shell.power:
        yield from _called(raw, kind, depth)


# -- Python ------------------------------------------------------------------------------------

_RUNS_LINE = frozenset({"system", "popen", "getoutput", "getstatusoutput", "create_subprocess_shell", "startfile"})
_RUNS_LIST = frozenset({"run", "Popen", "call", "check_call", "check_output", "create_subprocess_exec", "execv", "execve", "execvp", "execvpe",
                        "execl", "execle", "execlp", "execlpe", "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp",
                        "spawnvpe", "posix_spawn", "posix_spawnp", "spawn"})
_RUNS_FILE = frozenset({"run_path", "run_module"})


class _Python:
    """What the texts of a Python program can be, whatever way it takes through itself."""

    def __init__(self, tree: ast.AST) -> None:
        self.nodes = list(ast.walk(tree))
        self.values: dict[str, list[ast.expr]] = {}
        self.items: dict[str, list[ast.expr]] = {}  # name -> what it goes through
        self.returns: dict[str, list[ast.expr]] = {}
        self.modules: dict[str, str] = {}  # name here -> module, or module.name
        made: dict[str, list[str]] = {}
        for node in self.nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                given = [arg.arg for arg in (*node.args.posonlyargs, *node.args.args)]
                for name, default in zip(reversed(given), reversed(node.args.defaults), strict=False):
                    self.values.setdefault(name, []).append(default)
                made[node.name] = [name for name in given if name not in ("self", "cls")]
                self.returns[node.name] = [inner.value for inner in ast.walk(node) if isinstance(inner, ast.Return) and inner.value is not None]
            elif isinstance(node, ast.Import):
                self.modules.update({alias.asname or alias.name.split(".")[0]: alias.name if alias.asname else alias.name.split(".")[0] for alias in node.names})
            elif isinstance(node, ast.ImportFrom):
                self.modules.update({alias.asname or alias.name: f"{node.module}.{alias.name}" for alias in node.names})
        for node in self.nodes:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    self.assign(target, node.value)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value is not None:
                self.assign(node.target, node.value)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                for name in _targets(node.target):
                    self.items.setdefault(name, []).append(node.iter)
            elif isinstance(node, ast.Call) and (name := _called_name(node.func)) in made:
                for param, given_ in zip(made[name], node.args, strict=False):
                    self.values.setdefault(param, []).append(given_)
                for keyword in node.keywords:
                    if keyword.arg:
                        self.values.setdefault(keyword.arg, []).append(keyword.value)

    def assign(self, target: ast.expr, value: ast.expr) -> None:
        if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)) and len(target.elts) == len(value.elts):
            for one, its in zip(target.elts, value.elts, strict=True):
                self.assign(one, its)
        else:
            for name in _targets(target):
                self.values.setdefault(name, []).append(value)

    def lists(self, node: ast.expr | None, depth: int = 0) -> list[list[ast.expr]]:
        """The lists that this can be."""
        if node is None or depth > _DEPTH:
            return []
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            whole: list[ast.expr] = []
            for one in node.elts:
                whole += next(iter(self.lists(one.value, depth + 1)), []) if isinstance(one, ast.Starred) else [one]
            return [whole]
        if isinstance(node, ast.Dict):
            return [[*(key for key in node.keys if key is not None), *node.values]]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return [a + b for a in self.lists(node.left, depth + 1)[:5] for b in (self.lists(node.right, depth + 1) or [[]])[:5]]
        if isinstance(node, ast.IfExp):
            return self.lists(node.body, depth + 1) + self.lists(node.orelse, depth + 1)
        if isinstance(node, ast.Call) and (name := _called_name(node.func)):
            if name in ("list", "tuple", "sorted", "set", "reversed", "enumerate", "split", "zip") and node.args and name != "split":
                return [one for arg in node.args for one in self.lists(arg, depth + 1)]
            if name in ("items", "values", "keys", "copy") and isinstance(node.func, ast.Attribute):
                return self.lists(node.func.value, depth + 1)
            if name == "split" and node.args:  # (shlex.split("open -a Example"), "a b".split())
                source = node.args[0] if self.whole(node.func).startswith("shlex") else node.func.value if isinstance(node.func, ast.Attribute) else node.args[0]
                return [[ast.Constant(word) for word, _q in _words(text)] for text in self.texts(source, depth + 1)]
            return [one for value in self.returns.get(name, ()) for one in self.lists(value, depth + 1)][:MAX_VALUES]
        if (name := _name(node)) is not None:
            return [one for value in self.values.get(name, ()) for one in self.lists(value, depth + 1)][:MAX_VALUES]
        return []

    def texts(self, node: ast.expr | None, depth: int = 0) -> list[str]:
        """The texts that this can be; "{}" stands for what isn't known."""
        out = self._texts(node, depth)
        return list(dict.fromkeys(out))[:MAX_VALUES] or ["{}"]

    def _texts(self, node: ast.expr | None, depth: int) -> list[str]:
        if node is None or depth > 2 * _DEPTH:
            return []
        if isinstance(node, ast.Constant):
            value = node.value
            return [value if isinstance(value, str) else value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)]
        if isinstance(node, ast.JoinedStr):
            return self.combined([self.texts(part.value if isinstance(part, ast.FormattedValue) else part, depth + 1) for part in node.values])
        if isinstance(node, ast.BinOp):
            between = "/" if isinstance(node.op, ast.Div) else ""
            if isinstance(node.op, ast.Mod):
                given = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
                return self.formatted(self.texts(node.left, depth + 1), r"%[-+ #0-9.]*[a-z]", given, depth)
            return self.combined([self.texts(node.left, depth + 1), self.texts(node.right, depth + 1)], between)
        if isinstance(node, ast.IfExp):
            return self._texts(node.body, depth + 1) + self._texts(node.orelse, depth + 1)
        if isinstance(node, ast.BoolOp):
            return [text for value in node.values for text in self._texts(value, depth + 1)]
        if isinstance(node, ast.Subscript):
            return [text for one in self.lists(node.value, depth + 1) for item in one for text in self._texts(item, depth + 1)]
        if isinstance(node, ast.Call):
            name = _called_name(node.func)
            if name == "format" and isinstance(node.func, ast.Attribute):
                return self.formatted(self.texts(node.func.value, depth + 1), r"\{[^{}]*\}", [*node.args, *(k.value for k in node.keywords)], depth)
            if name == "join" and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Constant) and node.args:
                return [text for one in self.lists(node.args[0], depth + 1)
                        for text in self.combined([self.texts(item, depth + 1) for item in one], str(node.func.value.value))]
            if name in ("join", "joinpath", "Path", "PurePath", "WindowsPath", "PosixPath") and node.args:
                first = [node.func.value] if name == "joinpath" and isinstance(node.func, ast.Attribute) else []
                return self.combined([self.texts(arg, depth + 1) for arg in (*first, *node.args)], "/")
            if name in ("get", "pop") and isinstance(node.func, ast.Attribute):
                return [text for one in self.lists(node.func.value, depth + 1) for item in one for text in self._texts(item, depth + 1)] + \
                    [text for arg in node.args[1:] for text in self._texts(arg, depth + 1)]
            if name in self.returns:
                return [text for value in self.returns[name] for text in self._texts(value, depth + 1)]
            if name in ("strip", "lower", "upper", "title", "resolve", "absolute", "expanduser", "as_posix", "replace", "with_suffix") and isinstance(node.func, ast.Attribute) and \
                    not (_name(node.func.value) in ("path", "os") or not node.args and name in self.modules):
                return self._texts(node.func.value, depth + 1)
            return self._texts(node.args[0], depth + 1) if node.args and name in (
                "str", "which", "quote", "fspath", "abspath", "expanduser", "expandvars", "realpath", "normpath", "getenv", "decode", "b64decode") else []
        if isinstance(node, ast.Attribute) and self.whole(node) == "sys.executable":
            return ["python"]
        if (name := _name(node)) is not None:
            out = [text for value in self.values.get(name, ())[:MAX_VALUES] if not isinstance(value, (ast.List, ast.Tuple, ast.Dict, ast.Set))
                   for text in self._texts(value, depth + 1)]
            for source in self.items.get(name, ())[:MAX_VALUES]:
                for one in self.lists(source, depth + 1):
                    for item in one:
                        inner = self.lists(item, depth + 1) if isinstance(item, (ast.List, ast.Tuple)) else []
                        out += [text for part in (inner[0] if inner else [item]) for text in self._texts(part, depth + 1)]
            return out
        return []

    @staticmethod
    def combined(parts: Sequence[Sequence[str]], between: str = "") -> list[str]:
        return [between.join(some) for some in itertools.islice(itertools.product(*parts), MAX_VALUES)]

    def formatted(self, lines: Sequence[str], place: str, given: Sequence[ast.expr], depth: int) -> list[str]:
        out = []
        for line in lines:
            for some in self.combined([self.texts(arg, depth + 1) for arg in given], _BREAK) if given else [""]:
                values = iter(some.split(_BREAK))
                out.append(re.sub(place, lambda _m, values=values: next(values, "{}"), line))
        return out[:MAX_VALUES]

    def whole(self, func: ast.expr) -> str:
        """``sp.run`` -> ``subprocess.run``."""
        if isinstance(func, ast.Name):
            return self.modules.get(func.id, func.id)
        if isinstance(func, ast.Attribute):
            return f"{self.whole(func.value)}.{func.attr}"
        return ""


def _name(node: ast.expr) -> str | None:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None


def _called_name(func: ast.expr) -> str:
    return _name(func) or ""


def _targets(node: ast.expr) -> list[str]:
    if isinstance(node, (ast.Tuple, ast.List)):
        return [name for one in node.elts for name in _targets(one)]
    if isinstance(node, (ast.Starred, ast.Subscript)):
        return _targets(node.value)
    return [name] if (name := _name(node)) is not None else []


def _python(code: str, depth: int) -> Iterator[str]:
    try:
        program = _Python(ast.parse(code))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return
    for node in program.nodes:
        if not isinstance(node, ast.Call):
            continue
        whole = program.whole(node.func)
        module, _dot, name = whole.rpartition(".")
        if module.split(".")[0] not in ("subprocess", "os", "asyncio", "pty", "commands", "runpy", "psutil", "importlib", "pexpect", "sh") and name != "__import__":
            continue
        first = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in ("args", "cmd", "filepath", "path", "program", "command")), None)
        given = [*([first] if first is not None else []), *node.args[1:]]
        if first is None:
            continue
        if name in _RUNS_FILE or name in ("import_module", "__import__") or name == "startfile":
            yield from program.texts(first)
        elif name in _RUNS_LINE or name in _RUNS_LIST:
            lists = program.lists(first)
            if module.split(".")[0] == "os" and name in _RUNS_LIST:  # (os.execvp("open", ["open", "-a", "Example"]), os.spawnl(mode, path, ...))
                at = 1 if name.startswith("spawn") else 0
                yield from program.texts(given[at] if len(given) > at else None)
                lists = program.lists(given[at + 1]) if len(given) > at + 1 and "v" in name[-3:] or name.startswith("posix") and len(given) > 1 else [given[at + 1:]]
            elif name == "create_subprocess_exec" or not lists and name == "spawn":
                lists = [given]
            for one in lists:
                shell = _Shell("", "", depth)
                for some in itertools.islice(itertools.product(*(program.texts(item) for item in one)), MAX_VALUES):
                    yield from shell.command([(word, bool(re.search(r"\s", word))) for word in some if word], True)
            if not lists:
                for text in program.texts(first):
                    yield from _names(text, "", depth + 1)
                    if name not in _RUNS_LINE:
                        yield _as_name(text)  # (subprocess.run("C:/Lark App/x.exe"))


def _notebook(text: str, depth: int) -> Iterator[str]:
    with contextlib.suppress(ValueError, AttributeError, TypeError, KeyError):
        for cell in json.loads(text)["cells"]:
            if cell.get("cell_type") == "code":
                lines = "".join(cell["source"]).split("\n")
                for line in lines:
                    if line.lstrip().startswith("!"):
                        yield from _names(line.lstrip()[1:], ".sh", depth + 1)
                yield from _python("\n".join(line for line in lines if not line.lstrip().startswith(("!", "%"))), depth)


# -- the other languages -----------------------------------------------------------------------

_LINE_COMMENT = {".rb": "#", ".pl": "#", ".r": "#", ".jl": "#", ".php": "//", ".lua": "--", ".vbs": "'", ".wsf": "'", ".ahk": ";", ".applescript": "--",
                 ".scpt": "--"}


def _uncommented(text: str, kind: str) -> str:
    sign = _LINE_COMMENT.get(kind, "//")
    if kind == ".vbs":
        return re.sub(r"(?im)^((?:[^\"'\n]|\"[^\"\n]*\")*?)(?:'|(?<=^)rem\b)[^\n]*", r"\1", text)
    quoted = r"\"(?:\\.|[^\"\\\n])*\"" + (r"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`" if kind not in (".ahk", ".applescript", ".scpt") else "")
    comment = r"/\*.*?(?:\*/|\Z)|(?<![:\w\\])" + re.escape(sign) + r"[^\n]*" + (r"|\(\*.*?(?:\*\)|\Z)" if sign == "--" else "")
    return re.sub(rf"({quoted})|{comment}", lambda m: m.group(1) or " ", text, flags=re.S)


def _called(text: str, kind: str, depth: int) -> Iterator[str]:
    values: dict[str, list[str]] = {}
    for name, a, b, c in _JS_VALUE.findall(text):
        values.setdefault(name, []).append(a or b or c)
    windows = kind in (".vbs", ".wsf", ".hta", ".ps1", ".psm1") or bool(re.search(r"\bWScript\b|\bActiveXObject\b", text))
    for found in _CALLS.finditer(text):
        com, a, b, c, name = found.groups()
        if com and not windows:  # (pattern.exec("example") of JavaScript)
            continue
        for line in [a or b or c] if name is None else values.get(name.lstrip("$"), []):
            line = re.sub(r"\$\{(\w+)\}", lambda m: (values.get(m.group(1)) or [m.group()])[0], (line or "").replace("\\\\", "\\").replace('\\"', '"').replace('""', '"'))
            if handed := _CALL_ARGS.match(text, found.end()):
                words = [one for x, y, z in re.findall(r"\"([^\"]*)\"|'([^']*)'|([A-Za-z_]\w*)", handed.group(1)) for one in ([x or y] if x or y else values.get(z, [])[:1])]
                yield from _Shell("", "", depth).command([(line, False), *((word, " " in word) for word in words)], True)
            else:
                yield from _names(line, "", depth + 1)
                yield _as_name(line)


def _other(text: str, kind: str, depth: int) -> Iterator[str]:
    text = _uncommented(text, kind)
    if kind in (".applescript", ".scpt"):
        for line, *apps in _APPLE.findall(text):
            yield from apps
            yield from _names(line.replace('\\"', '"').replace("\\\\", "\\"), ".sh", depth + 1)
        return
    if kind == ".ahk":
        for a, b, c in _AHK.findall(text):
            line = (a or b or c).strip()
            yield from _names(line, "", depth + 1)
            yield _as_name(line)
    if kind in (".rb", ".pl", ".php", ".jl"):
        for line in _RUBY.findall(text):
            yield from _names(line, ".sh", depth + 1)
    yield from _called(text, kind, depth)


# -- project files -----------------------------------------------------------------------------


def of_package(text: str, line: str) -> list[str]:
    """What the scripts of a package.json start that ``line`` runs (``npm run dev``), and those that they run."""
    with contextlib.suppress(ValueError, AttributeError, TypeError):
        scripts = {name: body for name, body in json.loads(text).get("scripts", {}).items() if isinstance(body, str)}
        return _followed(line, scripts, lambda body: [name for _options, name in starts._NPM.findall(body)])
    return []


def of_makefile(text: str, line: str) -> list[str]:
    """What the targets of a Makefile start that ``line`` makes, and those that they need."""
    targets: dict[str, str] = {}
    needs: dict[str, list[str]] = {}
    current: list[str] = []
    for row in text.split("\n"):
        if row.startswith("\t"):
            for name in current:
                targets[name] += row.strip().lstrip("@-+ ") + "\n"
        elif found := re.match(r"^([^\s:=#][^:=#]*?)\s*::?(?!=)([^=#;]*)(?:;(.*))?$", row):
            current = found.group(1).split()
            for name in current:
                targets[name] = targets.get(name, "") + (found.group(3) or "") + "\n"
                needs.setdefault(name, []).extend(found.group(2).split())
    values = dict(re.findall(r"(?m)^(\w+)\s*[:?]?=\s*([^\n#]*)", text))
    for name, body in targets.items():
        body = re.sub(r"\$[({](\w+)[)}]", lambda m: values.get(m.group(1), m.group()).strip(), body)
        targets[name] = body.replace("$$", "$") + "\n" + "\n".join(f"make {need}" for need in needs.get(name, ()) if need in targets)
    first = next((name for name in targets if not name.startswith(".")), "")

    def asked(body: str) -> list[str]:
        out = []
        for given in re.findall(r"\bg?make(?:\.exe)?\b([^\n;&|]*)", body):
            out += [word for word in given.split() if word in targets] or [first]
        return out

    return _followed(line, targets, asked)


def _followed(line: str, scripts: dict[str, str], asked: Callable[[str], list[str]]) -> list[str]:
    todo, seen, out = asked(line), set(), []
    while todo and len(seen) < 200:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for one in ("pre" + name, name, "post" + name):
            if body := scripts.get(one, ""):
                out += names(body, ".sh")
                todo += asked(body)
    return out
