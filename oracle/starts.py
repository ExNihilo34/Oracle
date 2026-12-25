"""What a command or a program starts (Oracle 3.8): the files that ``oracle.risks`` reads.

``python bot.py`` says nothing about trading, and neither does ``Larkspur.exe`` or ``npm start``. What
they start may. ``walk`` follows a line to the scripts it runs and to what those import, load or run.
Of a program that can't be read (an .exe, a Mac app) it looks at the names inside the file and at the
settings and source files that lie with it; of a shortcut, at what it opens. It gives back text; what
is risky about it is decided in ``oracle.risks``. Nothing is run here, nothing is logged, and no path
on the network is opened: looking there would tell that machine who is looking, before the person was
asked.

Some things nobody can look into: a program with nothing to read in it or beside it, a shortcut that
leads nowhere, a module that isn't found, a scheduled task, a file on the network. That is said
(``Found.hidden``), and the person is asked, because it could be a trading program. Not meant by it
are the programs everybody has (``_TOOLS``) and those in the places for installed ones.

This finds what an ordinary project does. A program written to hide what it starts can.
"""

from __future__ import annotations

import ast
import contextlib
import itertools
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from collections import deque
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from oracle.shortcuts import read_shortcut

SHELL = frozenset({".bat", ".cmd", ".ps1", ".psm1", ".sh", ".bash", ".zsh", ".command"})
PYTHON = frozenset({".py", ".pyw"})
WEB = frozenset({".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx"})
OTHER = WEB | {".rb", ".pl", ".php", ".lua", ".vbs", ".wsf", ".hta", ".ahk", ".applescript", ".ipynb", ".r", ".jl"}
SETTINGS = frozenset({".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".conf"})
SCRIPTS = SHELL | PYTHON | OTHER
# They only say what to open.
LINKS = frozenset({".lnk", ".url", ".desktop", ".scpt", ".plist"})
# Programs nobody can read. What they do shows in the names inside, and in the files that lie with them.
OPAQUE = frozenset({".exe", ".com", ".scr", ".pif", ".jar", ".pyz", ".pyc", ".app", ".appimage", ".run"})
_CODE = PYTHON | OTHER | {".cs", ".fs", ".vb", ".go", ".rs", ".java", ".kt", ".kts", ".swift", ".c", ".cc", ".cpp", ".h"}
_SOURCE = SCRIPTS | _CODE
_NAMED = _SOURCE | SETTINGS | LINKS | OPAQUE

MAX_FILES = 600
MAX_BESIDE = 60  # files that lie with one program
MAX_TREE = 3_000  # files of a whole project
MAX_STRINGS = 2_000  # texts looked at in one program
MAX_FILE_BYTES = 256 * 1024
MAX_BYTES = 12 * 1024 * 1024  # all of them together
MAX_PROGRAM_BYTES = 128 * 1024 * 1024
SECONDS = 3.0  # what isn't read by then counts as hidden
_DEPTH = 4  # a line in a line in a line

# Commands that only show something.
LOOKS = frozenset({
    "ls", "dir", "cat", "type", "head", "tail", "more", "less", "grep", "egrep", "rg", "findstr", "pwd", "cd", "echo", "where",
    "which", "tree", "stat", "file", "wc", "sort", "uniq", "cut", "du", "df", "ps", "tasklist", "hostname", "whoami", "date",
    "uname", "sw_vers", "ver", "systeminfo", "uptime", "get-content", "gc", "get-childitem", "gci", "select-string", "sls",
    "select-object", "select", "sort-object", "measure-object", "format-table", "ft", "format-list", "fl", "out-string", "get-item",
    "get-process", "get-date", "get-location", "test-path", "get-service", "get-computerinfo", "get-filehash", "certutil",
    "shasum", "sha256sum", "md5sum", "nvidia-smi", "ipconfig", "ifconfig", "ping", "netstat", "lsof", "write-host", "write-output", "printf"})
# Commands that put a file in place, for a program that may read it later.
_PLACES = frozenset({"copy", "cp", "move", "mv", "ren", "rename", "xcopy", "robocopy", "rsync", "ln", "mklink", "install", "tee", "sed",
                     "copy-item", "move-item", "rename-item", "set-content", "add-content", "out-file"})
# Commands that work on files without starting them.
_QUIET = LOOKS | _PLACES | {
    "git", "gh", "svn", "mkdir", "md", "touch", "chmod", "set", "export", "find", "awk", "jq", "diff", "fc", "cmp", "zip", "unzip", "tar", "7z",
    "7za", "gzip", "curl", "wget", "ffmpeg", "ffprobe", "magick", "pip", "pip3", "winget", "choco", "brew", "scoop", "apt", "apt-get", "gem",
    "ruff", "black", "isort", "mypy", "pyright", "flake8", "pylint", "eslint", "prettier", "tsc", "gcc", "g++", "clang", "clang++", "cl",
    "rustc", "javac", "msbuild", "cmake", "code", "notepad", "vim", "nano", "exit", "kill", "pkill", "killall", "taskkill", "tskill", "alias", "unset", "rm", "del", "erase", "rmdir", "rd"}
_CMDLET = re.compile(r"^(?!start-|invoke-|import-|enter-|new-|register-|foreach-)[a-z]+-[a-z]+$", re.I)
_QUIET_MODULES = frozenset({
    "pip", "ruff", "black", "isort", "mypy", "flake8", "pylint", "py_compile", "compileall", "venv", "virtualenv", "build", "twine",
    "ensurepip", "json", "zipfile", "tarfile", "http", "PyInstaller", "ast", "tokenize", "dis", "site", "sysconfig", "webbrowser"})
_MODULES = _QUIET_MODULES | {
    "pytest", "unittest", "tox", "nox", "coverage", "uvicorn", "gunicorn", "hypercorn", "flask", "django", "celery", "streamlit",
    "jupyter", "jupyterlab", "notebook", "ipykernel", "IPython", "poetry", "uv", "pdm", "hatch", "pre_commit", "mkdocs", "sphinx"}

# Words that stand before the program a line starts.
_BEFORE = frozenset({"start", "call", "cmd", "cmd.exe", "start-process", "saps", "invoke-item", "ii", "nohup", "time", "exec", "sudo",
                     "open", "xdg-open", "explorer", "explorer.exe", "command", "env", "&", ".", "source", "then", "do", "else", "if", "while",
                     "invoke-command", "icm", "invoke-expression", "iex", "start-job", "wscript", "cscript", "conhost", "eval", "@echo"})
# Programs that everybody has: what lies beside them says nothing about what they do.
_TOOLS = re.compile(r"^(?:python[\d.]*w?|py|pyw|pip[\d.]*|uv|uvx|node|npm|npx|yarn|pnpm|deno|bun|git|gh|bash|sh|zsh|cmd|powershell|pwsh|conda|"
                    r"java|javaw|dotnet|cargo|rustc|go|make|cmake|ninja|docker(?:-compose)?|ffmpeg|ffprobe|curl|wget|tar|7z|7za|code|pytest|ruff|"
                    r"wsl|wscript|cscript|mshta|explorer|notepad|calc|mspaint|chrome|msedge|firefox|ruby|perl|php|tailscale|ollama|llama-[\w-]+)$",
                    re.I)
_INTERPRETER = re.compile(r"^(?:python[\d.]*w?|py|pyw|node|deno|bun|bash|sh|zsh|ruby|perl|php|osascript|tsx|ts-node|nodemon|electron)$", re.I)
# Programs that run the project they are started in, or its tests.
_RUNNERS = re.compile(r"^(?:pytest|py\.test|unittest|tox|nox|coverage|uvicorn|gunicorn|hypercorn|daphne|flask|celery|streamlit|honcho|foreman|"
                      r"papermill|nodemon|electron|vitest|jest|mocha|next|nuxt|vite|expo|java|javaw|just|invoke|procfile)$", re.I)
_BUILDS = re.compile(r"(?:^|\s)(?:build|install|lint|check|--?version|--?help|-v)(?:\s|$)", re.I)
_BUILD_AND_RUN = re.compile(r"\b(?:dotnet|cargo|swift|go|gradlew?|mvnw?)(?:\.(?:exe|bat|cmd))?\b[^\n;&|]*\s(?:run|watch|bootrun|exec|test)\b", re.I)
_COMPOSE = re.compile(r"\bdocker(?:-compose)?\b[^\n;&|]*\s(?:up|run)\b|\bdocker(?:-compose|\s+compose)\b[^\n;&|]*\s(?:start|restart|exec)\b", re.I)
_COMPOSE_FILES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml", "Dockerfile")
# A name follows, also behind ``> nul`` (and not only that: ``net start`` alone is a list).
NAMED = r"[ \t]+(?:\d?>{1,2}[ \t]*&?[^\s;&|]+[ \t]+)*(?!\d?>)[^\s|;&]"
# What starts something by a name that says nothing about it.
_BY_NAME = re.compile(
    r"\bschtasks\b[^\n;&|]*\s/run\b|\bstart-scheduledtask\b|\blaunchctl\s+(?:start|kickstart|load|bootstrap|submit)\b|"
    r"\b(?:start|restart|resume)-service\b|\bsc(?:\.exe)?\s+start\b|\bnet(?:\.exe)?\s+start" + NAMED + r"|\bxargs\b[^\n;&|]*\bnet\s+start\b|"
    r"\bsystemctl\s+(?:--\S+\s+)*(?:start|restart)\b|\bpm2\s+(?:start|restart|reload|resurrect)\b|"
    r"\bdocker\s+(?:container\s+)?(?:start|restart)\s+\S|\bshell:appsfolder\b|\bshortcuts\s+run\b", re.I)

_QUOTED_WORD = re.compile(r"(?<=\s)([\"'])([\w./-]{1,60})\1(?=\s|$)")
_TOKEN = re.compile(r"\"([^\"\n]{0,500})\"|'([^'\n]{0,500})'|([\n;|&(){}])|([^\s\"'|;&<>(){},]{1,500})")
_CD = re.compile(r"\b(?:cd|chdir|pushd|set-location|sl)\s+(?:/d\s+)?(?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s\"'|;&<>()]+))"
                 r"|\s(?:-C|--prefix|--directory|--project|--cwd|-workingdirectory)[ =](?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s\"'|;&<>()]+))"
                 r"|\bstart\b[^\n;&|]*?\s/d\s*(?:\"([^\"\n]+)\"|([^\s\"'|;&<>()]+))", re.I)
_PIPED = re.compile(r"\|\s*(?:&\s*)?[\"']?(?:[^\s\"'|]*[/\\])?(?:(?:ba|z)?sh|python[\d.]*|py|node|iex|invoke-expression|cmd|powershell|pwsh)\b", re.I)
_SET = re.compile(r"(?:^|[\n;&|{(])\s*(?:export\s+|set\s+\"?|local\s+|\$(?:env:|script:|global:)?)?([A-Za-z_]\w{0,60})\s*=\s*"
                  r"(?:\"([^\"\n]{1,300})\"|'([^'\n]{1,300})'|([^\s;&|\"']{1,300}))", re.I)
_USED = re.compile(r"\$\{(\w+)\}|\$(?:env:)?(\w+)|%(\w+)%")
# How a script says "the folder I am in".
_HERE = re.compile(r"%~dp0|\$\{?PSScriptRoot\}?|\$\(\s*cd\s+[^\n]{0,80}?dirname[^\n]{0,60}?pwd(?:\s+-P)?\s*\)|\$\(\s*dirname\s+[^\n()]{1,40}\)|\$\{0%/\*\}|"
                   r"%cd%|\$\{?PWD\}?|\$\(\s*pwd\s*\)", re.I)

_BUILT = frozenset({"dist", "build", "bin", "obj", "out", "target", "release", "debug", "publish", "win-x64", "x64", "app",
                    "macos", "contents", "scripts"})
_INNER = frozenset({"config", "configs", "conf", "settings", "src"})
_NOT_OURS = frozenset({"node_modules", "site-packages", "dist-packages", "venv", "env", "__pycache__", "vendor", "coverage"})
_LIBRARIES = frozenset({"node_modules", "site-packages", "dist-packages"})
_MARKERS = frozenset({".git", "package.json", "pyproject.toml", "setup.py", "requirements.txt", "cargo.toml", "go.mod", "makefile",
                      "cmakelists.txt", "pom.xml", "build.gradle", "build.gradle.kts", "pipfile"})
_SETTINGS_NAME = re.compile(r"config|setting|param|option|account|strateg|limit|\blive\b|package\.json|project\.toml|compose", re.I)
_MODULE = re.compile(r"^\.*[A-Za-z_][\w]*(?:\.[A-Za-z_]\w*)*$")
_IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import|import[ \t]+([\w., \t]+))", re.M)
_WEB_IMPORT = re.compile(r"(?:\bfrom\s*|\brequire(?:\.resolve)?\s*\(\s*|\bimport\s*\(?\s*|\bnew\s+Worker\s*\(\s*|\bfork\s*\(\s*)"
                         r"[\"'`](\.{1,2}/[^\"'`\n]{1,200})[\"'`]")
_WEB_COMPUTED = re.compile(r"\b(?:require|import)\s*\(\s*(?:[\"'`][^\"'`\n)]*[\"'`]\s*\+|`[^`\n]*\$\{|[A-Za-z_])|\b(?:from|require\(|import)\s*[\"'](?:@|~|#)/")
_WEB_JOIN = re.compile(r"\b(?:join|resolve)\s*\(([^()\n]{1,300})\)")
_NPM = re.compile(r"\b(?:npm|yarn|pnpm|bun)(?:\.cmd)?\b((?:\s+--?[\w-]+(?:[ =](?![\w:-]*\s*(?:$|&))\S+)?)*)\s+(?:run(?:-script)?\s+)?([\w:.-]+)", re.I)
_ENTRY = re.compile(r"=\s*[\"']([A-Za-z_][\w.]*):\w+[\"']")
_LOADERS = re.compile(r"\b(?:importlib|import_module|__import__|runpy|run_module|run_path|spec_from_file_location)\b|(?<![\w.])exec\s*\(")
_STARTERS = re.compile(r"\bsubprocess\b|\bos\.(?:system|popen|exec\w*|spawn\w*|startfile)\b|\bpty\.spawn\b|\bcreate_subprocess")
_MACH_O = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf")


@dataclass(frozen=True)
class Found:
    """Something that takes part. ``full``: the line itself starts it, so all it does counts; else it
    is a part (an import, a settings file), where only money and the person's list count. ``near``: a
    file of the same project that perhaps takes no part. ``hidden``: nobody can say what this does."""

    path: Path
    text: str
    full: bool = False
    near: bool = False
    hidden: bool = False


# -- files -------------------------------------------------------------------------------------


def place(base: Path, name: str) -> Path | None:
    """The path a line means, or None for one on the network."""
    name = os.path.expandvars(os.path.expanduser(name)).replace("\\", "/")
    return None if name.startswith("//") else base / name


def _at(base: Path, name: str, *, folder: bool = False) -> Path | None:
    """The file (or the folder) of that name, if it is there."""
    try:
        path = place(base, name)
        return path if path is not None and (path.is_dir() if folder else path.is_file()) else None
    except (OSError, ValueError, RuntimeError):
        return None


def _all(bases: Iterable[Path], name: str, *, folder: bool = False) -> list[Path]:
    return [path for base in dict.fromkeys(bases) if (path := _at(base, name, folder=folder)) is not None]


def _ending(name: Path | str) -> str:
    return os.path.splitext(str(name))[1].lower()


def _stem(word: str) -> str:
    """``C:\\Python312\\python.exe`` -> ``python``."""
    name = re.split(r"[/\\]", word)[-1]
    return name[:-4] if name.lower().endswith((".exe", ".cmd", ".bat", ".com")) else name


def _on_network(word: str) -> bool:
    return bool(re.match(r"^(?:\\\\|//)[^\\/]", word))


def read(path: Path) -> str:
    try:
        with path.open("rb") as f:
            data = f.read(MAX_FILE_BYTES)
    except OSError:
        return ""
    text = data.decode("utf-16", "replace") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else data.decode("utf-8", "replace")
    return "\n".join(line[:2_000] for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"))


def _kind(path: Path) -> str:
    """What sort of file it is: its ending, or what its first bytes say when that tells nothing."""
    if (ending := _ending(path)) in _NAMED:
        return ending
    try:
        with path.open("rb") as f:
            start = f.read(120)
    except OSError:
        return ""
    if start[:2] == b"MZ" or start[:4] == b"\x7fELF" or start[:4] in _MACH_O:
        return ".exe"
    if start[:2] != b"#!":
        return ""
    line = start.split(b"\n", 1)[0]
    return ".py" if b"python" in line else ".js" if b"node" in line else ".sh" if b"sh" in line else ".rb"


def _names_in(path: Path, names: Sequence[str]) -> list[str]:
    """Which of these names stand in a program's file, as plain or as wide text: at the start of a word,
    and a short one only with a dot or a slash behind it (by chance, four letters are in any big file)."""
    half = MAX_PROGRAM_BYTES // 2
    try:
        with path.open("rb") as f:
            data = f.read(half)
            f.seek(max(half, path.stat().st_size - half))  # (packed programs have their list of parts at the end)
            data = (data + b"\0\0" + f.read(half)).lower()
    except OSError:
        return []

    def has(name: str) -> bool:
        ends = ("",) if len(name) > 5 else (".", "/", "\\")
        for what, step in [((name + end).encode(code), step) for end in ends for code, step in (("ascii", 1), ("utf-16-le", 2))]:
            at = data.find(what)
            for _ in range(1_000):
                if at < 0:
                    break
                if at < step or not 97 <= data[at - step] <= 122:
                    return True
                at = data.find(what, at + 1)
        return False

    return [name for name in names if has(name)]


def _shared(folder: Path) -> bool:
    """A folder where unrelated things lie together: what lies there says nothing about a program."""
    try:
        folder, home = folder.resolve(), Path.home().resolve()
        if folder in (folder.parent, home, Path(tempfile.gettempdir()).resolve()) or home.is_relative_to(folder):
            return True
    except (OSError, RuntimeError):
        return True
    return folder.name.lower() in ("downloads", "desktop", "documents", "temp", "tmp", "applications") or _installed(folder)


def _installed(path: Path | str) -> bool:
    """In one of the places where installed programs are."""
    text = str(path).replace("\\", "/").lower().rstrip("/") + "/"
    places = ["c:/windows/", "c:/program files/", "c:/program files (x86)/", "/usr/", "/bin/", "/sbin/", "/system/", "/library/",
              "/applications/", "/opt/", "/snap/"]
    for name in ("SYSTEMROOT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432"):
        if value := os.environ.get(name):
            places.append(value.replace("\\", "/").lower().rstrip("/") + "/")
    return any(text.startswith(place_) for place_ in places)


def _project(folder: Path) -> Path:
    """The project a folder belongs to: the nearest one above it that looks like one, or itself."""
    current = folder
    for _ in range(5):
        if _shared(current):
            break
        with contextlib.suppress(OSError):
            if any(name.lower() in _MARKERS or name.lower().endswith((".sln", ".csproj")) for name in os.listdir(current)):
                return current
        current = current.parent
    return folder


def _beside(folder: Path) -> Iterator[Path]:
    """The settings and source files that lie with the programs in ``folder``, also a few folders up
    when it is one that a build made."""
    folders = [folder]
    while folders[-1].name.lower() in _BUILT or folders[-1].parent.name.lower() in _BUILT:
        if folders[-1].parent == folders[-1] or len(folders) > 4:
            break
        folders.append(folders[-1].parent)
    count = 0
    for top in folders:
        inside = [] if _shared(top) else [top]
        for current in inside:
            try:
                entries = sorted(os.scandir(current), key=lambda e: (_ending(e.name) not in SETTINGS, e.name.lower()))
            except OSError:
                continue
            for entry in entries:
                ending = _ending(entry.name)
                with contextlib.suppress(OSError):
                    if current == top and entry.name.lower() in _INNER and entry.is_dir(follow_symlinks=False):
                        inside.append(Path(entry.path))
                    elif (ending in _SOURCE or entry.name == "Info.plist" or entry.name.lower().startswith(".env")
                          or (ending in SETTINGS and _SETTINGS_NAME.search(entry.name))) and entry.is_file():
                        count += 1
                        if count > MAX_BESIDE:
                            return
                        yield Path(entry.path)


# -- Python modules ----------------------------------------------------------------------------


def _module(name: str, roots: Iterable[Path]) -> list[Path]:
    """The files that importing ``a.b`` reads, in every folder that has it."""
    parts = [part for part in name.split(".") if part]
    if not parts or not _MODULE.match(name):
        return []
    found: list[Path] = []
    for root in dict.fromkeys(roots):
        for end in range(1, len(parts) + 1):
            stem = root.joinpath(*parts[:end])
            names = [stem.with_name(stem.name + ".py"), stem / "__init__.py", *([stem / "__main__.py"] if end == len(parts) else [])]
            found += [path for path in names if _at(path.parent, path.name) is not None]
    return found


def _libraries(near: Iterable[Path]) -> Iterator[Path]:
    """The folders where Python keeps installed packages: of the project's own environment first."""
    tops = [folder / name for folder in near for name in (".venv", "venv", "env", "..", ".")]
    tops += [Path(value) for value in (os.environ.get("VIRTUAL_ENV"), os.environ.get("CONDA_PREFIX")) if value]
    for name in ("python", "python3", "py"):
        if where := shutil.which(name):
            tops += [Path(where).parent, Path(where).resolve().parent, Path(where).resolve().parent.parent]
    home = Path.home()
    tops += [home / name for name in (".local", "miniconda3", "anaconda3", "miniforge3")]
    patterns = [(top, pattern) for top in dict.fromkeys(tops) for pattern in ("Lib/site-packages", "lib/python3*/site-packages", "lib/python3/dist-packages")]
    patterns += [(home, "AppData/Roaming/Python/Python3*/site-packages"), (home, "AppData/Local/Programs/Python/Python3*/Lib/site-packages"),
                 (home, "Library/Python/3*/lib/python/site-packages"), (Path("/Library/Frameworks/Python.framework/Versions"), "3*/lib/python3*/site-packages")]
    for top, pattern in patterns:
        with contextlib.suppress(OSError, ValueError):
            yield from top.glob(pattern)


def _package(name: str, near: Sequence[Path]) -> tuple[bool, list[Path]]:
    """(is a module of that name installed?, its files when it came from a folder of this computer
    and not from the library everybody uses)."""
    top = name.split(".")[0]
    for library in _libraries(near):
        local: list[Path] = []
        with contextlib.suppress(OSError, ValueError):
            for note in library.glob("*.dist-info/direct_url.json"):
                url = urlsplit(str(json.loads(read(note)).get("url", "")))
                if url.scheme == "file" and not url.netloc:
                    local.append(Path(re.sub(r"^/(?=[A-Za-z]:)", "", unquote(url.path))))
                    local += [library] if f"{top}/" in read(note.with_name("RECORD")) else []
        if files := _module(name, [root for folder in local for root in (folder, folder / "src")]):
            return True, files
        if _at(library, top, folder=True) or _at(library, top + ".py"):
            return True, []
    return False, []


def _launcher(path: Path) -> str:
    """The module that a program made by ``pip install`` starts, or ""."""
    try:
        if path.stat().st_size > 2_000_000:
            return ""
        if _kind(path) == ".exe":
            with zipfile.ZipFile(path) as z:
                text = z.read("__main__.py")[:4_000].decode("utf-8", "replace")
        else:
            text = read(path)[:4_000]
    except (OSError, KeyError, ValueError, RuntimeError, zipfile.BadZipFile):
        return ""
    found = re.search(r"^from\s+([\w.]+)\s+import\s+\w+[\s\S]*sys\.exit\(", text, re.M)
    return found.group(1) if found else ""


# -- the text of a program ---------------------------------------------------------------------


def strings(code: str) -> list[str]:
    """The texts in a Python program, and its lists of texts as one line each (``["rm", "-rf", "x"]``)."""
    try:
        return _strings(list(ast.walk(ast.parse(code))))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return [code]


def _strings(nodes: Iterable[ast.AST]) -> list[str]:
    out = []
    for node in nodes:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
        elif isinstance(node, (ast.List, ast.Tuple)):
            out.append(" ".join(e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else "_" for e in node.elts))
    return out


def _joined(nodes: Iterable[ast.AST]) -> list[str]:
    """The paths a program puts together: ``HERE / "bots" / "a.py"``, ``os.path.join(here, "bots", "a.py")``."""
    out = []
    for node in nodes:
        parts: list[str] = []
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left: ast.AST = node
            while isinstance(left, ast.BinOp) and isinstance(left.op, ast.Div):
                parts.insert(0, left.right.value if isinstance(left.right, ast.Constant) and isinstance(left.right.value, str) else "")
                left = left.left
            if isinstance(left, ast.Constant) and isinstance(left.value, str):
                parts.insert(0, left.value)
        elif isinstance(node, ast.Call) and isinstance(node.func, (ast.Attribute, ast.Name)) and \
                (node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id) in ("join", "joinpath", "Path"):
            parts = [arg.value for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
        if len(parts) > 1 and all(parts):
            out.append("/".join(parts))
    return out


def _json_lines(value: object) -> list[str]:
    """The texts in a settings file, and its lists of texts as one line each."""
    out, todo = [], [value]
    while todo and len(out) < MAX_STRINGS:
        item = todo.pop()
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            todo += item.values()
        elif isinstance(item, list):
            todo += item
            if len(item) > 1 and all(isinstance(part, str) for part in item):
                out.append(" ".join(f'"{part}"' if " " in part else part for part in item))
    return out


# -- all of it ---------------------------------------------------------------------------------


def walk(text: str, folder: str, *, python: bool = False, names: Sequence[str] = ()) -> Iterator[Found]:
    """Everything that takes part when ``text`` runs in ``folder``: a command line, or (``python``)
    the text of a Python program. ``names``: what to look for in a program that can't be read (lower
    case); those that are in it are the text of its ``Found``."""
    return _Walk(folder, names).run(text, python)


class _Walk:
    def __init__(self, folder: str, names: Sequence[str]) -> None:
        self.network = _on_network(folder)
        self.base = Path("." if self.network or not folder else folder)
        self.names = names
        self.todo: deque[tuple[Path, str, bool, tuple[Path, ...]]] = deque()  # (path, its kind, full, where its modules are)
        self.trees: dict[Path, bool] = {}  # projects to look through -> must there be source in it?
        self.hidden: list[Path] = []
        self.copied: list[Path] = []  # programs that are only copied or moved
        self.missing = False  # a program is started that isn't there yet
        self.ours: list[Path] = []  # folders among the libraries that were made on this computer
        self.lines: set[tuple[str, Path, bool]] = set()  # the commands in a line that were looked at
        self.ends = time.monotonic() + SECONDS

    def add(self, paths: Iterable[Path], full: bool, roots: Sequence[Path] = (), *, kind: str = "") -> bool:
        paths = list(paths)
        self.todo.extend((path, kind, full, tuple(roots)) for path in paths)
        return bool(paths)

    def tree(self, folder: Path, *, source: bool = False) -> None:
        """Look through the whole project. ``source``: if there is no source in it, nobody can say
        what its program does."""
        top = _project(folder)
        self.trees[top] = self.trees.get(top, False) or source

    def run(self, text: str, python: bool) -> Iterator[Found]:
        if self.network and not all(_stem(part[0][0]).lower() in _QUIET for part in _parts(text) if part):
            self.hidden.append(self.base)
        if python:
            self.python(text, self.base, (), False)
        else:
            self.line(text, [self.base], True)
        seen: set[str] = set()
        size = 0
        while self.todo or (self.missing and self.copied):
            if self.missing and self.copied:  # (``copy bot.exe a.exe && a.exe``)
                self.add(self.copied, True)
                self.copied = []
            if len(seen) >= MAX_FILES or size >= MAX_BYTES or time.monotonic() > self.ends:
                self.hidden.append(self.todo[0][0])
                break
            path, kind, full, roots = self.todo.popleft()
            key = os.path.normcase(os.path.abspath(path))
            if key in seen or (not _LIBRARIES.isdisjoint(part.lower() for part in path.parts[:-1])
                               and not any(path.is_relative_to(folder) for folder in (self.base, *self.ours))):
                continue
            seen.add(key)
            kind = kind or _kind(path)
            if kind in OPAQUE:
                yield Found(path, "\n".join(self.program(path, kind)), full)
            elif kind in LINKS:
                yield Found(path, self.link(path, kind, full), full)
            else:
                body = read(path)
                size += len(body)
                yield Found(path, body, full)
                self.inside(path, kind, body, full, roots)
        for top, source in self.trees.items():
            yield from self.look_through(top, source)
        for path in self.hidden[:1]:
            yield Found(path, "", hidden=True)

    def look_through(self, top: Path, source: bool) -> Iterator[Found]:
        code = count = 0
        done = not _shared(top)
        for folder, folders, files in os.walk(top) if done else ():
            folders[:] = [name for name in folders if name.lower() not in _NOT_OURS and not name.startswith(".")]
            for name in files:
                ending = _ending(name)
                if ending not in _SOURCE | SETTINGS and not name.lower().startswith((".env", "requirements")):
                    continue
                count += 1
                if count > MAX_TREE or time.monotonic() > self.ends + SECONDS:
                    done = False
                    break
                code += ending in _CODE
                path = Path(folder, name)
                yield Found(path, read(path), near=True)
            if not done:
                break
        if not done or (source and not code):
            self.hidden.append(top)

    # -- a line of shell text ------------------------------------------------------------------

    def line(self, text: str, bases: Sequence[Path], full: bool, *, depth: int = 0, sure: bool = True) -> bool:
        """What a line starts or names; True when that led to something. ``sure``: it is a line to
        run, not just a text that may be one."""
        text = _filled(text, bases[0])
        bases = list(bases)
        for groups in _CD.findall(text):
            with contextlib.suppress(OSError, ValueError, RuntimeError):
                if (target := place(bases[-1], next(group for group in groups if group))) is not None:
                    bases.append(target)
        found = False
        for inner, runs in _substituted(text) if depth < _DEPTH else ():
            if (key := (inner, bases[-1], full)) not in self.lines:
                self.lines.add(key)
                found = self.line(inner, bases, full, depth=depth + 1, sure=sure and runs) or found
        if by_name := _BY_NAME.search(_QUOTED_WORD.sub(r"\2", text)):
            agents = [path for word in re.findall(r"[\w.-]+", text[by_name.start():]) if "launchctl" in by_name.group().lower()
                      for path in _all([Path.home() / "Library/LaunchAgents"], word + ".plist")]
            if not self.add(agents, full) and not re.search(r"launchctl[^\n;&|]*\.plist|pm2\s+start\s+\S+\.\w", text, re.I):
                self.hidden.append(bases[-1])
            found = True
        piped = bool(_PIPED.search(text))
        for part in _parts(text):
            found = self.part(part, bases, full, piped, depth, sure) or found
        for package, script in _npm_scripts(text, bases):
            self.add([package], False)
            if script and not self.line(script, [package.parent], full, depth=depth + 1) and not _BUILDS.search(script):
                self.tree(package.parent)
            found = True
        if _BUILD_AND_RUN.search(text) or _COMPOSE.search(text):
            for base in bases:
                self.add(_beside(base), False)
                self.add([path for name in _COMPOSE_FILES for path in _all([base], name)], False)
            self.tree(bases[-1])
            found = True
        return found

    def part(self, words: list[tuple[str, bool]], bases: Sequence[Path], full: bool, piped: bool, depth: int, sure: bool) -> bool:
        """One command of a line."""
        first = _first(words)
        if first is None:
            return False
        head = _stem(words[first][0]).lower()
        plain = [word for word, _quoted in words]
        runs = next((i for i, word in enumerate(plain) if _INTERPRETER.match(_stem(word))), None)
        module = next((plain[i + 1] for i, word in enumerate(plain[:-1]) if word == "-m"), "") if runs is not None or head == "uv" or first > 0 or \
            plain[0] == "-m" else ""
        if not piped and (head in _QUIET or _CMDLET.match(head) or module.split(".")[0] in _QUIET_MODULES):
            if head in _PLACES or ">" in head:
                named = [path for word in plain for path in _all(bases, word)]
                self.copied += [path for path in named if _kind(path) in OPAQUE]
                self.add([path for path in named if _ending(path) in SCRIPTS | SETTINGS], False)
            return True
        found = False
        for i, (word, quoted) in enumerate(words):
            word = word.lstrip("&@")
            if "=" in word and word.startswith("-"):
                word = word.split("=", 1)[1].strip("\"'")
            found = self.word(word, quoted, bases, full, depth, sure, first=i == first, dll=head in ("dotnet", "rundll32", "regsvr32")) or found
        if module:
            found = self.start_module(module, bases, full) or found
        elif runs is not None:
            found = self.script(plain[runs + 1:], _stem(plain[runs]).lower(), bases, full) or found
        for name in re.findall(r"(?:^|\s)-\w*a\s+(\S.*)", " ".join(plain)) if head == "open" or plain[0] == "open" else ():
            found = self.add(_mac_app(bases[-1], name), full) or found
        if head in ("make", "gmake"):
            found = self.add(_all(bases, "Makefile"), False) or found
        if head in ("uv", "uvx", "poetry", "pdm", "hatch", "rye", "pipenv", "tox", "nox"):
            found = self.add(_all(bases, "pyproject.toml"), False) or found
        if any(_RUNNERS.match(_stem(word)) for word in plain[first:first + 4]) and not _BUILDS.search(" ".join(plain)):
            self.tree(bases[-1])
            found = True
        return found

    def word(self, word: str, quoted: bool, bases: Sequence[Path], full: bool, depth: int, sure: bool, *, first: bool, dll: bool) -> bool:
        if not word or word.startswith("-") or re.match(r"^[a-z][\w+.-]+://", word, re.I):
            return False
        ending = _ending(word)
        named = ending in _NAMED or (dll and ending == ".dll")
        if _on_network(word):
            if first or named:
                self.hidden.append(Path(word))
            return True
        if named and re.search(r"[*?]", word):
            with contextlib.suppress(OSError, ValueError, NotImplementedError):
                return self.add(sorted(bases[-1].glob(word.replace("\\", "/")))[:50], full)
        if named:
            found = _all(bases, word) if ending != ".app" else [path for base in bases for path in _mac_app(base, word)]
            if self.add(found, full, bases, kind=".exe" if ending == ".dll" else ""):
                return True
            if ending in OPAQUE and sure and not _TOOLS.match(_stem(word)) and not _installed(word) and (first or re.search(r"[/\\]", word)):
                self.missing = True  # (it is made by the same line, or it can't be seen from here)
                self.tree(bases[-1], source=True)
                return True
        if quoted and re.search(r"\s", word) and depth < _DEPTH:
            return self.line(word, bases, full, depth=depth + 1, sure=sure and not re.match(r"^(?:[A-Za-z]:|[/\\.~%$])", word))
        return self.program_named(word, bases, full, sure) if first else False

    def program_named(self, name: str, bases: Sequence[Path], full: bool, sure: bool) -> bool:
        """The program a bare name means: ``run`` is run.bat here, ``black`` one that is installed."""
        tool, bare = bool(_TOOLS.match(_stem(name))), not re.search(r"[/\\]", name)
        if (tool and bare) or _ending(name) in _NAMED or not re.match(r"^[\w./\\:~ -]{1,300}$", name):
            return False
        if os.name == "nt":
            endings = [end.lower() for end in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD;.VBS;.JS").split(";") if end]
            for end in dict.fromkeys([*endings, ".ps1", ".lnk"]):
                if self.add(_all(bases, name + end), full, bases):
                    return True
        elif "/" in name:
            return self.add(_all(bases, name), full, bases)
        where = shutil.which(name) if sure and bare and " " not in name else None
        if where is None:
            return False
        if module := _launcher(Path(where)):
            known, files = _package(module, [Path(where).parent.parent, *bases])
            self.ours += [path.parent for path in files]
            if not known and not _installed(where):
                self.hidden.append(Path(where))
            return self.add(files, True, [Path(where).parent.parent]) or known
        return not _installed(where) and _kind(Path(where)) not in OPAQUE and self.add([Path(where)], full)

    def start_module(self, name: str, bases: Sequence[Path], full: bool) -> bool:
        """``python -m name``."""
        name, top = name.split(":")[0], name.split(":")[0].split(".")[0]
        roots = [root for base in bases for root in (base, base / "src")]
        if self.add(_module(name, roots), full, roots):
            return True
        if top in _MODULES or top in getattr(sys, "stdlib_module_names", ()):
            return False
        known, files = _package(name, bases)
        self.ours += [path.parent for path in files]
        if not known:
            self.hidden.append(bases[-1])
        return self.add(files, full) or known

    def script(self, words: Sequence[str], runner: str, bases: Sequence[Path], full: bool) -> bool:
        """The file, or folder, that an interpreter is given, whatever its name."""
        if any(word in ("-c", "-e", "-p", "--eval", "--version", "-V", "--help") for word in words):
            return False
        name = next((word for word in words if not word.startswith("-") and word not in ("run", "&")), "")
        kind = ".py" if runner.startswith("py") else ".sh" if runner in ("bash", "sh", "zsh") else ".js" if runner in (
            "node", "deno", "bun", "tsx", "ts-node", "nodemon", "electron") else ".scpt" if runner == "osascript" else ".rb"
        if not name or _ending(name) in _NAMED:
            return False
        if kind == ".js":
            names = [name + end for end in ("", ".js", ".ts", ".mjs", "/index.js", "/index.ts")]
            found = next((path for n in names for path in _all(bases, n)), None)
            packages = [] if found else _main_of(_all(bases, name, folder=True))
            return self.add([found] if found else packages, full, kind=kind)
        found_ = _all(bases, name) + (_all(bases, name + "/__main__.py") if kind == ".py" else [])
        return self.add(found_, full, bases, kind=kind)

    # -- what a file starts --------------------------------------------------------------------

    def inside(self, path: Path, kind: str, body: str, full: bool, roots: Sequence[Path]) -> None:
        home = path.parent
        if kind in PYTHON:
            self.python(body, home, roots, full)
        elif kind in SHELL or path.name in ("Makefile", "Dockerfile"):
            self.line(body, [home, *([home.parent] if ".." in body else []), self.base], full and kind in SHELL)
        elif kind in WEB:
            self.web(body, home)
        elif kind in OTHER:
            self.quoted(body, home)
        elif path.name == "pyproject.toml":
            for name in _ENTRY.findall(body):
                self.add(_module(name, [home, home / "src"]), False, [home, home / "src"])
        elif path.name == "package.json":
            for name, folder in _local_packages(body):
                for target in (_all([home], folder, folder=True) if folder else []) or _all([home / "node_modules"], name, folder=True):
                    self.tree(target.resolve())
        elif kind == ".json" and full is False:
            with contextlib.suppress(ValueError, RecursionError):
                for text in _json_lines(json.loads(body)):
                    if _ending(text) in SCRIPTS | OPAQUE | LINKS or " " in text:
                        self.line(text if " " in text else f'"{text}"', [home], False, depth=1, sure=False)
        elif kind in (".yml", ".yaml"):
            self.line(body, [home], False, depth=1, sure=False)

    def python(self, code: str, home: Path, roots: Sequence[Path], full: bool) -> None:
        """What a Python program imports, loads, runs or takes its settings from."""
        roots = list(dict.fromkeys([*roots, home]))
        try:
            nodes = list(ast.walk(ast.parse(code)))
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            for source, plain in _IMPORT.findall(code):
                for name in [source] if source else [part.split()[0] for part in plain.split(",") if part.split()]:
                    self.add(_module(name.lstrip("."), [home] if name.startswith(".") else roots), False, roots)
            return
        loads, starts = bool(_LOADERS.search(code)), bool(_STARTERS.search(code))
        near = [*roots, home.parent, home.parent.parent]
        paths = _joined(nodes)
        texts = [text for text in dict.fromkeys([*_strings(nodes), *paths]) if 0 < len(text) <= 300][:MAX_STRINGS]
        if re.search(r"\bsys\.path\b|\bos\.chdir\b|\bcwd\s*=|\bPYTHONPATH\b", code):  # (more places to look in)
            for text in texts:
                if "/" in text or "\\" in text or text.isidentifier():
                    roots += _all(near if text in paths else [home], text, folder=True)[:1]
        for node in nodes:
            if isinstance(node, ast.Import):
                self.add([path for alias in node.names for path in _module(alias.name, roots)], False, roots)
            elif isinstance(node, ast.ImportFrom):
                where = [home, *home.parents][node.level - 1:][:1] if node.level else roots
                names = [node.module] if node.module else []
                names += [f"{node.module}.{alias.name}" if node.module else alias.name for alias in node.names]
                self.add([path for name in names for path in _module(name, where)], False, roots)
        lost, led = False, False
        for text in texts:
            ending = _ending(text)
            here = _all(roots, text) or _all(near, text.lstrip("/\\"))[:1] if ending in SCRIPTS | OPAQUE | LINKS else []
            if here or (ending in SCRIPTS | OPAQUE | LINKS and " " not in text):
                led = self.add(here, False, roots) or led
                lost = lost or not here
            elif ending in SETTINGS and (_SETTINGS_NAME.search(text) or starts or loads):
                self.add(_all(roots, text) or _all(near, text.lstrip("/\\"))[:1], False, roots)
            elif loads and _MODULE.match(text):
                led = self.add(_module(text, roots), False, roots) or led
            elif starts and " " in text:  # (a whole line for the shell)
                led = self.line(text, roots, False, depth=1, sure=False) or led
        if (loads and not led) or (starts and lost and not led):  # (what it runs is only known when it runs)
            self.tree(home)

    def web(self, code: str, home: Path) -> None:
        for name in _WEB_IMPORT.findall(code):
            stem = _ending(name)
            names = [name] if stem in WEB | {".json"} else []
            if stem in (".js", ".mjs", ".cjs"):  # (TypeScript names the file it will become)
                names.append(name[:-len(stem)] + stem.replace("js", "ts"))
            names += [name + end for end in (".js", ".ts", ".mjs", ".cjs", ".tsx", ".jsx", "/index.js", "/index.ts")]
            self.add(next((found for n in names if (found := _all([home], n))), []), False)
        for inner in _WEB_JOIN.findall(code):
            parts = [a or b for a, b in re.findall(r"\"([^\"\n]+)\"|'([^'\n]+)'", inner)]
            if parts and _ending(parts[-1]) in SCRIPTS | OPAQUE:
                self.add(_all([home, home.parent], "/".join(parts))[:1], False)
        self.quoted(code, home)
        if _WEB_COMPUTED.search(code):
            self.tree(home)

    def quoted(self, code: str, home: Path) -> None:
        """The scripts and programs that any other script names in quotes."""
        for a, b in re.findall(r"\"([^\"\n]{1,300})\"|'([^'\n]{1,300})'", code)[:MAX_STRINGS]:
            for word in {a or b, *(a or b).split()}:
                if _ending(word) in SCRIPTS | OPAQUE | LINKS:
                    self.add(_all([home], word), False)

    def program(self, path: Path, kind: str) -> list[str]:
        """What shows of a program that can't be read."""
        if _TOOLS.match(_stem(path.name)):
            return []
        if kind == ".app":
            inner = path / "Contents"
            for folder in (inner, inner / "Resources", inner / "MacOS"):
                self.add([p for p in _beside(folder) if p.is_relative_to(path)], False)
            with contextlib.suppress(OSError):
                files = sorted((inner / "MacOS").iterdir())[:20]
                self.add([p for p in files if _kind(p) in SCRIPTS], False)
                found = [name for p in files if _kind(p) in OPAQUE for name in _names_in(p, self.names)]
                if not _installed(path) and not any(_ending(p) in _CODE | SHELL for p in (*files, *_beside(inner / "Resources"))):
                    self.hidden.append(path)
                return found
            return []
        self.add(_beside(path.parent), False)
        if not _installed(path):
            self.tree(path.parent, source=True)
        return _names_in(path, self.names)

    def link(self, path: Path, kind: str, full: bool) -> str:
        """What a shortcut opens, and the text in it."""
        try:
            with path.open("rb") as f:
                data = f.read(MAX_FILE_BYTES)
        except OSError:
            data = b""
        text = data.decode("utf-8", "replace")
        if kind == ".url":
            url = urlsplit((re.findall(r"^URL=(.*)$", text, re.M) or [""])[0].strip())
            if url.scheme == "file":
                name = re.sub(r"^/(?=[A-Za-z]:)", "", unquote(url.path))
                if url.netloc or not self.add(_all([path.parent], name), full):
                    self.hidden.append(path)
            return text
        if kind == ".desktop" or b"<plist" in data[:400]:
            lines = re.findall(r"^Exec=(.*)$", text, re.M) if kind == ".desktop" else [
                " ".join(f'"{word}"' if " " in word else word for word in re.findall(r"<string>([^<]*)</string>", text))]
            if not any(self.line(line, [path.parent], full, depth=1) for line in lines):
                self.hidden.append(path)
            return text
        if kind == ".lnk" and (opens := read_shortcut(data)) is not None:
            bases = [Path(name) for name in (opens.folder, re.split(r"[/\\][^/\\]*$", opens.target)[0]) if name and not _on_network(name)]
            if not self.line(f'"{opens.target}" {opens.arguments}', [*bases, path.parent], full, depth=1) and not (
                    _TOOLS.match(_stem(opens.target)) or _installed(opens.target)):
                self.hidden.append(path)
            return "\n".join(opens)
        # (Another one: the texts that stand in it.)
        texts = [run.decode() for run in re.findall(rb"[\x20-\x7e]{4,500}", data)]
        texts += [run.decode("utf-16-le") for run in re.findall(rb"(?:[\x20-\x7e]\x00){4,500}", data)]
        led = [self.line(line, [path.parent], full, depth=1, sure=False) for line in texts[:MAX_STRINGS] if re.search(r"\.\w{2,4}\b|\s-m\s", line)]
        if not any(led):
            self.hidden.append(path)
        return "\n".join(texts)


# -- lines -------------------------------------------------------------------------------------


def _filled(text: str, here: Path) -> str:
    """The line with the values it sets itself, the computer's own, and "the folder I am in" put in."""
    if "$" not in text and "%" not in text:
        return text
    where = str(here).replace("\\", "/")
    text = _HERE.sub(lambda m: where + ("/" if m.group().lower() == "%~dp0" else ""), text)
    for _ in range(2):
        values = {name.lower(): a or b or c for name, a, b, c in _SET.findall(text)}
        text = _USED.sub(lambda m, v=values: _value(m, v), text[:200_000])
    return text


def _value(found: re.Match[str], values: dict[str, str]) -> str:
    name = found.group(1) or found.group(2) or found.group(3)
    value = values.get(name.lower())
    if value is None and name.upper() in ("USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA", "PROGRAMFILES", "PROGRAMDATA", "SYSTEMROOT", "TEMP"):
        value = os.environ.get(name.upper()) or (str(Path.home()) if name.upper() in ("HOME", "USERPROFILE") else None)
    return found.group() if value is None or found.group() in value else value


def _substituted(text: str) -> Iterator[tuple[str, bool]]:
    """The commands whose output a line puts into itself, which run in quotes too: ``"$(python a.py)"``
    and backticks. (The command, surely one? A backtick is also PowerShell's and Markdown's.)"""
    for begin in itertools.islice(re.finditer(r"\$\(", text), MAX_STRINGS):
        open_, inner = 1, text[begin.end():begin.end() + 4_000]
        for at, char in enumerate(inner):
            open_ += (char == "(") - (char == ")")
            if not open_:
                inner = inner[:at]
                break
        yield inner, True
    for inner in text.split("`")[1:-1][:MAX_STRINGS]:  # (all between two of them: which open and which close isn't sure)
        yield inner, False


def _parts(text: str) -> list[list[tuple[str, bool]]]:
    """The commands of a line, each as its words: (the word, was it in quotes?)."""
    if os.name != "nt":
        text = re.sub(r"(?<=\S)\\ (?=\S)", "\x01", text)
    parts: list[list[tuple[str, bool]]] = [[]]
    for a, b, stop, word in _TOKEN.findall(text):
        if stop:
            parts.append([])
        elif a or b or word:
            parts[-1].append(((a or b or word).replace("\x01", " "), not word))
    return [part for part in parts if part]


def _first(words: Sequence[tuple[str, bool]]) -> int | None:
    """Where the program stands that a command starts: past ``start``, ``call``, a title, options."""
    for i, (word, quoted) in enumerate(words):
        low = word.lower()
        if low in _BEFORE and i < len(words) - 1:
            continue
        if re.match(r"^(?:/[a-z]|-[\w:-]+|\$?[\w:]+=.*|=.*)$", low) or (quoted and i and " " in word and not re.search(r"[/\\]", word)):
            continue
        if i + 1 < len(words) and words[i + 1][0] == "=":  # ($x = ...)
            return None
        return i
    return 0 if words else None


def _mac_app(base: Path, name: str) -> list[Path]:
    """The bundle that ``open Larkspur.app`` or ``open -a Larkspur`` means."""
    named = name if name.lower().endswith(".app") else name + ".app"
    return _all([base, Path("/Applications"), Path.home() / "Applications"], named, folder=True)[:1]


def _package_json(folder: Path) -> tuple[Path | None, dict]:
    path = _at(folder, "package.json")
    if path is None:
        return None, {}
    try:
        package = json.loads(read(path))
    except (ValueError, RecursionError):
        package = {}
    return path, package if isinstance(package, dict) else {}


def _main_of(folders: Iterable[Path]) -> list[Path]:
    """The file that ``node .`` or ``electron .`` starts there."""
    out = []
    for folder in folders:
        _path, package = _package_json(folder)
        out += _all([folder], str(package.get("main") or "index.js"))
    return out


def _npm_scripts(text: str, bases: Sequence[Path]) -> list[tuple[Path, str]]:
    """(package.json, the line it runs) for ``npm start``, ``yarn dev`` and the like."""
    names = [name for _options, name in _NPM.findall(text)]
    out = []
    for base in bases if names else ():
        for folder in (base, *list(base.parents)[:3]):  # (npm looks for it in the folders above, too)
            path, package = _package_json(folder)
            if path is None:
                continue
            scripts = package.get("scripts") if isinstance(package.get("scripts"), dict) else {}
            lines = [str(scripts.get(prefix + name, "")) for name in names for prefix in ("pre", "", "post")]
            if "start" in names and not scripts.get("start"):
                lines.append("node server.js")
            out.append((path, "\n".join(line for line in lines if line)))
            break
    return out


def _local_packages(body: str) -> list[tuple[str, str]]:
    """(name, folder or "") of the packages a project takes from this computer."""
    try:
        package = json.loads(body)
    except (ValueError, RecursionError):
        return []
    out = []
    for key in ("dependencies", "devDependencies", "optionalDependencies"):
        group = package.get(key) if isinstance(package, dict) else None
        for name, value in group.items() if isinstance(group, dict) else ():
            if isinstance(value, str) and (local := re.match(r"^(file|link|portal|workspace):(.*)$", value)):
                out.append((name, "" if local.group(1) == "workspace" else local.group(2)))
    return out[:50]
