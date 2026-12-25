"""What a command or a program starts (Oracle 3.8.1): the files that ``oracle.risks`` reads.

``python bot.py`` says nothing about trading, and neither does ``Larkspur.exe`` or ``npm start``. What
they start may. ``walk`` follows a line to the scripts it runs, to what those import, load or run,
and, for a program that can't be read (an .exe, a shortcut, a Mac app), to the settings and source
files that lie with it. It gives back their text; what is risky about it is decided in
``oracle.risks``. Nothing is run here, nothing is logged, and no path on the network is opened:
looking there would tell that machine who is looking, before the person was asked.

This finds what an ordinary project does. A program written to hide what it starts can.
"""

from __future__ import annotations

import ast
import json
import os
import re
from collections import deque
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

SHELL = frozenset({".bat", ".cmd", ".ps1", ".psm1", ".sh", ".bash", ".zsh", ".command"})
PYTHON = frozenset({".py", ".pyw"})
WEB = frozenset({".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx"})
OTHER = WEB | {".rb", ".pl", ".php", ".lua", ".vbs", ".wsf"}
SETTINGS = frozenset({".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".conf"})
SCRIPTS = SHELL | PYTHON | OTHER
# Programs nobody can read. What they do shows in the files that lie with them, if anywhere.
OPAQUE = frozenset({".exe", ".com", ".scr", ".jar", ".pyz", ".pyc", ".lnk", ".app", ".appimage", ".run"})
_SOURCE = SCRIPTS | {".cs", ".fs", ".vb", ".go", ".rs", ".java", ".kt", ".swift", ".c", ".cc", ".cpp", ".h"}

MAX_FILES = 160
MAX_BESIDE = 60  # files that lie with one program
MAX_STRINGS = 2_000  # texts looked at in one program
MAX_FILE_BYTES = 256 * 1024
MAX_BYTES = 6 * 1024 * 1024  # all of them together

_WORD = re.compile(r"\"([^\"\n]{1,300})\"|'([^'\n]{1,300})'|([^\s\"'|;&<>(),]{1,300})")
_CD = re.compile(r"\b(?:cd|chdir|pushd|set-location|sl)\s+(?:/d\s+)?(?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s\"'|;&<>()]+))"
                 r"|\s(?:-C|--prefix|--directory|--project|--cwd|-workingdirectory)[ =](?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s\"'|;&<>()]+))",
                 re.I)
# Words that stand before the program a line starts.
_BEFORE = frozenset({"start", "call", "cmd", "cmd.exe", "start-process", "saps", "invoke-item", "ii", "nohup", "time", "exec",
                     "open", "xdg-open", "explorer", "explorer.exe", "command", "env", "&", ".", "then", "do", "else"})
# Programs that everybody has: what lies beside them says nothing about what they do.
_TOOLS = re.compile(r"^(?:python[\d.]*w?|py|pyw|pip[\d.]*|uv|uvx|node|npm|npx|deno|bun|git|bash|sh|zsh|cmd|powershell|pwsh|conda|java|javaw|"
                    r"dotnet|cargo|rustc|go|make|cmake|ninja|docker|ffmpeg|ffprobe|curl|tar|7z|7za|code|pytest|ruff|"
                    r"wscript|cscript|explorer|notepad|llama-\w+)$", re.I)
_BUILT = frozenset({"dist", "build", "bin", "obj", "out", "target", "release", "debug", "publish", "win-x64", "x64", "app",
                    "macos", "contents", "scripts"})
_INNER = frozenset({"config", "configs", "conf", "settings", "src"})
_SETTINGS_NAME = re.compile(r"config|setting|param|option|account|strateg|limit|\blive\b|package\.json|project\.toml|compose", re.I)
_MODULE = re.compile(r"^\.*[A-Za-z_][\w]*(?:\.[A-Za-z_]\w*)*$")
_IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import|import[ \t]+([\w., \t]+))", re.M)
_WEB_IMPORT = re.compile(r"(?:\bfrom\s*|\brequire(?:\.resolve)?\s*\(\s*|\bimport\s*\(?\s*|\bnew\s+Worker\s*\(\s*|\bfork\s*\(\s*)"
                         r"[\"'`](\.{1,2}/[^\"'`\n]{1,200})[\"'`]")
_NPM = re.compile(r"\b(?:npm|yarn|pnpm|bun)(?:\.cmd)?\b((?:\s+--?[\w-]+(?:[ =](?![\w:-]*\s*(?:$|&))\S+)?)*)\s+(?:run(?:-script)?\s+)?([\w:.-]+)", re.I)
_BUILD_AND_RUN = re.compile(r"\b(?:dotnet|cargo|swift|go|gradlew?|mvnw?)(?:\.(?:exe|bat|cmd))?\b[^\n;&|]*\s(?:run|watch|bootrun|exec)\b", re.I)
_ENTRY = re.compile(r"=\s*[\"']([A-Za-z_][\w.]*):\w+[\"']")
_LINK_PATH = re.compile(r"[A-Za-z]:\\[^\x00-\x1f\"<>|*?]{1,250}?\.(?:exe|com|bat|cmd|ps1|pyw?|vbs|js|jar|lnk)\b", re.I)


@dataclass(frozen=True)
class Found:
    """A file that takes part. ``full``: the line itself starts it, so all it does counts; else it
    is a part (an import, a settings file), where only money and the person's list count."""

    path: Path
    text: str
    full: bool


def place(base: Path, name: str) -> Path | None:
    """The path a line means, or None for one on the network."""
    name = os.path.expandvars(os.path.expanduser(name)).replace("\\", "/")
    return None if name.startswith("//") else base / name


def _is_file(path: Path | None) -> bool:
    try:
        return path is not None and path.is_file()
    except (OSError, ValueError):
        return False


def _file(base: Path, name: str) -> Path | None:
    try:
        path = place(base, name)
    except (OSError, ValueError, RuntimeError):
        return None
    return path if _is_file(path) else None


def _ending(path: Path | str) -> str:
    return os.path.splitext(str(path))[1].lower()


def _words(text: str) -> list[str]:
    return [a or b or c for a, b, c in _WORD.findall(text)]


def _first_words(text: str) -> Iterator[str]:
    """The programs a line starts: the first word of each of its parts, past ``start``, ``call``, ..."""
    for part in re.split(r"[\n;|&(){}]+", text):
        for a, b, c in _WORD.findall(part):
            word = a or b or c
            low = word.lower()
            if low in _BEFORE or re.match(r"^(?:/[a-z]|-[\w-]+|\w+=.*)$", low) or (a and " " in a and "\\" not in a and "/" not in a):
                continue
            yield word
            break


def read(path: Path) -> str:
    try:
        with path.open("rb") as f:
            data = f.read(MAX_FILE_BYTES)
    except OSError:
        return ""
    text = data.decode("utf-16", "replace") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else data.decode("utf-8", "replace")
    return "\n".join(line[:2_000] for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"))


# -- from a line of shell text ----------------------------------------------------------------


def _bases(text: str, base: Path) -> list[Path]:
    """The folders a line works in: where it starts, and where it goes."""
    bases = [base]
    for groups in _CD.findall(text):
        try:
            target = place(bases[-1], next(g for g in groups if g))
        except (OSError, ValueError, RuntimeError):
            continue
        if target is not None:
            bases.append(target)
    return bases


def _by_name(base: Path, name: str) -> Path | None:
    """The program a bare name means there: ``run`` is run.bat, ``Larkspur`` is Larkspur.exe."""
    if _ending(name) in _SOURCE | OPAQUE or _TOOLS.match(name):
        return None
    if os.name == "nt":
        endings = [e.lower() for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD;.VBS;.JS").split(";") if e] + [".ps1", ".lnk"]
        return next((path for end in dict.fromkeys(endings) if (path := _file(base, name + end)) is not None), None)
    return _file(base, name) if "/" in name else None


def _mac_app(base: Path, name: str) -> Path | None:
    """The bundle that ``open Larkspur.app`` or ``open -a Larkspur`` means."""
    named = name if name.lower().endswith(".app") else name + ".app"
    for folder in (base, Path("/Applications"), Path.home() / "Applications"):
        try:
            path = place(folder, named)
            if path is not None and path.is_dir():
                return path
        except (OSError, ValueError, RuntimeError):
            continue
    return None


def _in_line(text: str, bases: Sequence[Path]) -> list[Path]:
    """The files a line of shell text starts or names."""
    words = [word.lstrip("&@") for word in _words(text)]
    found: list[Path] = []
    for word in words:
        ending = _ending(word)
        if ending in SCRIPTS | SETTINGS | OPAQUE:
            found += [path for base in bases if (path := _file(base, word)) is not None]
            if ending == ".app":
                found += [path for base in bases if (path := _mac_app(base, word)) is not None]
    for word in _first_words(text):
        found += [path for base in bases if (path := _by_name(base, word)) is not None]
    for name in re.findall(r"\bopen\s+(?:-\w+\s+)*-\w*a\s+(\"[^\"\n]+\"|'[^'\n]+'|[^\s;&|]+)", text):
        found += [path for path in [_mac_app(bases[-1], name.strip("\"'"))] if path is not None]
    for module in re.findall(r"\s-m\s+([\w.]+)", text):
        for base in bases:
            found += _module(module, [base])
    for words_, name in ((r"make", "Makefile"), (r"uv|uvx|poetry|pdm|hatch|rye", "pyproject.toml")):
        if re.search(rf"\b(?:{words_})\b", text):
            found += [path for base in bases if (path := _file(base, name)) is not None]
    if re.search(r"\bdocker(?:-compose)?\b[^\n;&|]*\s(?:up|run|start|restart|exec)\b", text):
        for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml", "Dockerfile"):
            found += [path for base in bases if (path := _file(base, name)) is not None]
    return found


def _npm_scripts(text: str, bases: Sequence[Path]) -> list[tuple[Path, str]]:
    """(package.json, the line it runs) for ``npm start``, ``yarn dev`` and the like."""
    out = []
    names = [name for _options, name in _NPM.findall(text)]
    if not names and not re.search(r"\bnode\s+\.(?:\s|$)", text):
        return []
    for base in bases:
        path = _file(base, "package.json")
        if path is None:
            continue
        try:
            package = json.loads(read(path))
        except (ValueError, RecursionError):
            package = {}
        package = package if isinstance(package, dict) else {}
        scripts = package.get("scripts") if isinstance(package.get("scripts"), dict) else {}
        lines = [str(scripts.get(prefix + name, "")) for name in names for prefix in ("pre", "", "post")]
        if "start" in names and not scripts.get("start"):
            lines.append("node server.js")
        if not names:
            lines.append(f"node {package.get('main') or 'index.js'}")
        out.append((path, "\n".join(line for line in lines if line)))
    return out


# -- from the text of a program ---------------------------------------------------------------


def _module(name: str, roots: Iterable[Path]) -> list[Path]:
    """The files that importing ``a.b`` reads, in every folder that has it."""
    parts = [part for part in name.split(".") if part]
    if not parts or not _MODULE.match(name):
        return []
    found: list[Path] = []
    for root in dict.fromkeys(roots):
        for end in range(1, len(parts) + 1):
            stem = root.joinpath(*parts[:end])
            found += [p for p in (stem.with_name(stem.name + ".py"), stem / "__init__.py", *([stem / "__main__.py"] if end == len(parts) else []))
                      if _is_file(p)]
    return found


def _strings(tree: ast.AST) -> list[str]:
    """The short texts in a program, each once."""
    texts = (node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str))
    return list(dict.fromkeys(text for text in texts if 0 < len(text) <= 300))[:MAX_STRINGS]


_LOADERS = re.compile(r"\b(?:importlib|import_module|__import__|runpy|run_module|run_path|exec|spec_from_file_location)\b")


def _in_python(code: str, home: Path, roots: Sequence[Path]) -> tuple[list[Path], list[Path]]:
    """(the files a Python program imports, loads, runs or takes its settings from, its folders)."""
    roots = list(dict.fromkeys([*roots, home]))
    found: list[Path] = []
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        for source, plain in _IMPORT.findall(code):
            for name in [source] if source else [part.split()[0] for part in plain.split(",") if part.split()]:
                found += _module(name.lstrip("."), [home] if name.startswith(".") else roots)
        return found, roots
    strings = _strings(tree)
    if re.search(r"\bsys\.path\b|\bos\.chdir\b|\bcwd\s*=|\bPYTHONPATH\b", code):  # (more places to look in)
        for text in strings:
            if "/" in text or "\\" in text or text.isidentifier():
                try:
                    folder = place(home, text)
                    if folder is not None and folder.is_dir():
                        roots.append(folder)
                except (OSError, ValueError, RuntimeError):
                    continue
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found += _module(alias.name, roots)
        elif isinstance(node, ast.ImportFrom):
            where = roots
            if node.level:
                above = home
                for _ in range(node.level - 1):
                    above = above.parent
                where = [above]
            found += _module(node.module, where) if node.module else []
            for alias in node.names:  # (``from pkg import part``: part may be a file of its own)
                found += _module(f"{node.module}.{alias.name}" if node.module else alias.name, where)
    loads = bool(_LOADERS.search(code))
    for text in strings:
        ending = _ending(text)
        if ending in SCRIPTS | OPAQUE or (ending in SETTINGS and _SETTINGS_NAME.search(text)):
            found += [path for root in roots if (path := _file(root, text)) is not None]
        elif loads and _MODULE.match(text):
            found += _module(text, roots)
        elif " " in text:  # (a whole line for the shell)
            found += [path for path in _in_line(text, roots[:2]) if _ending(path) not in SETTINGS]
    return found, roots


def _in_web(code: str, home: Path) -> list[Path]:
    found = []
    for name in _WEB_IMPORT.findall(code):
        stem = _ending(name)
        names = [name] if stem in WEB | {".json"} else []
        if stem in (".js", ".mjs", ".cjs"):  # (TypeScript names the file it will become)
            names.append(name[:-len(stem)] + stem.replace("js", "ts"))
        names += [name + end for end in (".js", ".ts", ".mjs", ".cjs", ".tsx", ".jsx", "/index.js", "/index.ts")]
        first = next((path for path in (_file(home, n) for n in names) if path is not None), None)
        found += [first] if first is not None else []
    return found


def _in_other(code: str, home: Path) -> list[Path]:
    """The scripts and programs that any other script names in quotes."""
    names = [a or b for a, b in re.findall(r"\"([^\"\n]{1,300})\"|'([^'\n]{1,300})'", code)]
    return [path for name in names for word in {name, *name.split()} if _ending(word) in SCRIPTS | OPAQUE
            and (path := _file(home, word)) is not None]


# -- a program that can't be read --------------------------------------------------------------


def _shared_place(folder: Path) -> bool:
    """A folder where unrelated things lie together: what lies there says nothing about a program."""
    try:
        folder, home = folder.resolve(), Path.home().resolve()
    except (OSError, RuntimeError):
        return True
    if folder == folder.parent or folder == home or home.is_relative_to(folder):
        return True
    if folder.name.lower() in ("downloads", "desktop", "documents", "temp", "tmp", "applications", "program files", "program files (x86)"):
        return True
    windows = os.environ.get("SYSTEMROOT", "")
    system = [Path(p) for p in (windows, "/usr", "/bin", "/sbin", "/System", "/opt/homebrew/bin") if p]
    return any(folder == place_ or folder.is_relative_to(place_) for place_ in system)


def _tells(name: str) -> bool:
    """Source, or settings (by their name: any other .json is somebody's data)."""
    ending = _ending(name)
    return ending in _SOURCE or name == "Info.plist" or (ending in SETTINGS and bool(_SETTINGS_NAME.search(name)))


def beside(folder: Path) -> Iterator[Path]:
    """The settings and source files of the project that the programs in ``folder`` belong to."""
    folders = [folder]
    while folders[-1].name.lower() in _BUILT or folders[-1].parent.name.lower() in _BUILT:
        if folders[-1].parent == folders[-1] or len(folders) > 4:
            break
        folders.append(folders[-1].parent)
    count = 0
    for place_ in folders:
        if _shared_place(place_):
            continue
        inside = [place_]
        for current in inside:
            try:
                entries = sorted(os.scandir(current), key=lambda e: (_ending(e.name) not in SETTINGS, e.name.lower()))
            except OSError:
                continue
            for entry in entries:
                try:
                    if current == place_ and entry.name.lower() in _INNER and entry.is_dir(follow_symlinks=False):
                        inside.append(Path(entry.path))
                    elif _tells(entry.name) and entry.is_file():
                        count += 1
                        if count > MAX_BESIDE:
                            return
                        yield Path(entry.path)
                except OSError:
                    continue


def _link_targets(path: Path) -> list[Path]:
    """What a Windows shortcut opens (its paths stand in the file as plain text)."""
    try:
        with path.open("rb") as f:
            data = f.read(64 * 1024)
    except OSError:
        return []
    texts = (data.decode("latin-1"), data.decode("utf-16-le", "replace"), data[1:].decode("utf-16-le", "replace"))
    names = dict.fromkeys(name for text in texts for name in _LINK_PATH.findall(text))
    return [found for name in names if (found := _file(path.parent, name)) is not None]


# -- all of it -----------------------------------------------------------------------------------


def walk(text: str, folder: str, *, python: bool = False) -> Iterator[Found]:
    """Every file that takes part when ``text`` runs in ``folder``: a command line, or (``python``)
    the text of a Python program."""
    if folder.replace("\\", "/").startswith("//"):
        return
    base = Path(folder or ".")
    todo: deque[tuple[Path, bool, tuple[Path, ...]]] = deque()

    def add(paths: Iterable[Path], full: bool, roots: Sequence[Path] = ()) -> None:
        todo.extend((path, full, tuple(roots)) for path in paths)

    def line(words: str, bases: Sequence[Path], full: bool) -> None:
        add(_in_line(words, bases), full, bases)
        for package, script in _npm_scripts(words, bases):
            add([package], False)
            add(_in_line(script, [package.parent]), full)
        if _BUILD_AND_RUN.search(words):
            for place_ in bases:
                add(beside(place_), False)

    if python:
        add(*_reached(text, base, ()))
    else:
        line(text, _bases(text, base), True)
    seen: set[str] = set()
    size = 0
    while todo and len(seen) < MAX_FILES and size < MAX_BYTES:
        path, full, roots = todo.popleft()
        key = os.path.normcase(os.path.abspath(path))
        if key in seen:
            continue
        seen.add(key)
        ending = _ending(path)
        if ending in OPAQUE:
            yield Found(path, "", full)
            if ending == ".lnk":
                add(_link_targets(path), full)
            elif ending == ".app":
                add(beside(path / "Contents"), False)
                add(beside(path / "Contents" / "Resources"), False)
            elif not _TOOLS.match(path.stem):
                add(beside(path.parent), False)
            continue
        body = read(path)
        size += len(body)
        yield Found(path, body, full)
        if ending in PYTHON:
            files, more = _in_python(body, path.parent, roots)
            add(files, False, more)
        elif ending in SHELL:
            line(body, _bases(body, path.parent) + [base], full)
        elif ending in WEB:
            add(_in_web(body, path.parent) + _in_other(body, path.parent), False)
        elif ending in OTHER:
            add(_in_other(body, path.parent), False)
        elif path.name == "pyproject.toml":
            for name in _ENTRY.findall(body):
                add(_module(name, [path.parent, path.parent / "src"]), False, [path.parent, path.parent / "src"])
        elif path.name == "Makefile":
            add(_in_line(body, [path.parent]), False)


def _reached(code: str, base: Path, roots: Sequence[Path]) -> tuple[list[Path], bool, list[Path]]:
    files, more = _in_python(code, base, roots)
    return files, False, more
