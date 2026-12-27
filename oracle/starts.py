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
import base64
import contextlib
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
MAX_TREE = 10_000  # files of a whole project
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
    "shasum", "sha256sum", "md5sum", "free", "vm_stat", "lscpu", "lsblk", "id", "groups", "who", "last", "dmesg", "journalctl", "sleep",
    "true", "false", "test", "[", "basename", "dirname", "realpath", "readlink", "seq", "nproc", "tr", "nl", "column", "paste", "comm", "nvidia-smi", "ipconfig", "ifconfig", "ping", "netstat", "lsof", "write-host", "write-output", "printf"})
# Commands that put a file in place, for a program that may read it later.
_PLACES = frozenset({"copy", "cp", "move", "mv", "ren", "rename", "xcopy", "robocopy", "rsync", "ln", "mklink", "install", "tee", "sed",
                     "copy-item", "move-item", "rename-item", "set-content", "add-content", "out-file"})
# Commands that work on files without starting them.
_QUIET = LOOKS | _PLACES | {
    "git", "gh", "svn", "mkdir", "md", "touch", "chmod", "set", "export", "find", "awk", "jq", "diff", "fc", "cmp", "zip", "unzip", "tar", "7z",
    "7za", "gzip", "curl", "wget", "ffmpeg", "ffprobe", "magick", "pip", "pip3", "winget", "choco", "brew", "scoop", "apt", "apt-get", "gem",
    "ruff", "black", "isort", "mypy", "pyright", "flake8", "pylint", "eslint", "prettier", "tsc", "gcc", "g++", "clang", "clang++", "cl",
    "rustc", "javac", "msbuild", "cmake", "code", "notepad", "vim", "nano", "exit", "kill", "pkill", "killall", "taskkill", "tskill", "alias", "unset", "rm", "del", "erase", "rmdir", "rd"}
_CMDLET = re.compile(r"^(?:add|clear|compare|compress|expand|save|restore|edit|unblock|convert|convertfrom|convertto|copy|disable|enable|export|find|format|get|group|join|measure|move|"
                     r"out|pop|push|read|remove|rename|reset|resolve|select|set|show|sort|split|stop|tee|test|update|wait|where|write)-[a-z]+$", re.I)
_QUIET_MODULES = frozenset({
    "pip", "ruff", "black", "isort", "mypy", "flake8", "pylint", "py_compile", "compileall", "venv", "virtualenv", "build", "twine",
    "ensurepip", "json", "zipfile", "tarfile", "http", "PyInstaller", "ast", "tokenize", "dis", "site", "sysconfig", "webbrowser"})
_MODULES = _QUIET_MODULES | {
    "pytest", "unittest", "tox", "nox", "coverage", "uvicorn", "gunicorn", "hypercorn", "flask", "django", "celery", "streamlit",
    "jupyter", "jupyterlab", "notebook", "ipykernel", "IPython", "poetry", "uv", "pdm", "hatch", "pre_commit", "mkdocs", "sphinx"}

# Words that stand before the program a line starts.
_BEFORE = frozenset({"start", "call", "cmd", "cmd.exe", "start-process", "saps", "invoke-item", "ii", "nohup", "time", "exec", "sudo",
                     "open", "xdg-open", "explorer", "explorer.exe", "command", "env", "&", ".", "source", "then", "do", "else", "if", "while",
                     "invoke-command", "icm", "invoke-expression", "iex", "start-job", "wscript", "cscript", "conhost", "eval", "@echo",
                     "powershell", "powershell.exe", "pwsh", "pwsh.exe", "wsl", "wsl.exe", "wt", "wt.exe", "winpty", "not", "try", "finally"})
# Words of the shells themselves, no programs.
_WORDS = frozenset({
    "if", "then", "else", "elif", "elseif", "fi", "for", "foreach", "while", "until", "do", "done", "case", "esac", "in", "function", "return",
    "break", "continue", "try", "catch", "finally", "throw", "param", "begin", "process", "end", "switch", "local", "shift", "trap", "wait", "read",
    "setlocal", "endlocal", "goto", "rem", "title", "color", "cls", "clear", "pause", "chcp", "assoc", "ftype", "path", "prompt", "popd", "pushd",
    "vol", "verify", "not", "exist", "history", "jobs", "fg", "bg", "umask", "ulimit", "measure", "using", "class", "enum", "man", "help"})
_WORDS_ONLY = frozenset({"rem", "title", "color", "for", "function", "param", "class", "enum", "help", "man", "prompt"})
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
# What starts something by a name that says nothing about it.
_BY_NAME = re.compile(
    r"\bschtasks\b[^\n;&|]*\s/run\b|\bstart-scheduledtask\b|\blaunchctl\s+(?:start|kickstart|load|bootstrap|submit)\b|"
    r"\b(?:start|restart|resume)-service\b|\bsc(?:\.exe)?\s+start\b|\bnet(?:\.exe)?\s+start[ \t]+[^\s|;&>]|"
    r"\bsystemctl\s+(?:--\S+\s+)*(?:start|restart)\b|\bpm2\s+(?:start|restart|reload|resurrect)\b|"
    r"\bdocker\s+(?:container\s+)?(?:start|restart)\s+\S|\bshell:appsfolder\b|\bshortcuts\s+run\b|"
    r"\b(?:nssm|supervisorctl)\s+(?:start|restart)\b|\bxargs\b[^\n;&|]*\s(?:net|sc|docker|systemctl|launchctl)\s+start\b", re.I)

# A line doesn't always say what it runs: the name is put together, comes from another command or a variable,
# or is handed on (``xargs python``). Then the whole project is looked through (``_Walk.unsure``).
_RUNS = (r"(?<![\w.-])(?:python[\d.]*w?|pyw?|ipython3?|pypy3?|node|deno|bun|tsx|ts-node|(?:ba|z|da|k|c|tc|fi)?sh|ruby|perl|php|osascript|"
         r"powershell|pwsh|cmd|wscript|cscript|lua|rscript|julia)(?:\.exe)?(?![\w./\\:=-])[\"']?")
_RUN = re.compile(_RUNS, re.I)
_OPTIONS = r"(?:\s+(?:-[WXo]\s+[\w:.]+|-(?!\w*[cemp]\b|(?:encoded)?command\b)[\w-]+(?:=\S*)?|/[a-z]))*"
_GIVEN = re.compile(_RUNS + _OPTIONS + r"\s+((?:\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'|;&])+)", re.I)
_ODD = re.compile(r"[$`(){}\[\]*?^!]|%\w+%|[\w.][\"'][\w.]")
_HANDED = re.compile(r"(?:\bxargs\b|\bparallel\b|\s-(?:exec|ok)(?:dir)?\s)[^;|&\n]{0,300}?" + _RUNS + r"(?:\s+-[a-z]{1,2})*\s*(?:$|[;|&<\n)\"'+\\]|\{|:::)", re.I)
_FED = re.compile(r"\|\s*(?:&\s*)?(?:sudo\s+)?[\"']?(?:[^\s\"'|;&]*[/\\])?(?:" + _RUNS + r"|(?:iex|invoke-expression|at|batch)\b)"
                  r"(?:\s+(?:-(?![cemp]\b)[a-z]{0,2}(?![\w-])|now\b[^\n;|&]*))*\s*(?=$|[\n;|&>)\"'`])|" + _RUNS + r"[^\n;|&<]*<<<", re.I)
_CODE_OF = re.compile(_RUNS + r"[^\n;|&\"']*\s-\w*(?:c|e|command|eval)\s+(?:\(|[\"']?(?:\$\(|`|(?:\$\{?\w+\}?|%\w+%)[\"']?\s*(?:$|[\n;|&])))|"
                      r"\b(?:python[\d.]*|py|node|deno|bun|ruby|perl|php)\s(?:[^\n;|&\"']*\s)?-\w*[cer]\s+\"[^\"\n]*(?:\$\(|`)", re.I)
_VALUE = re.compile(
    r"(?:^|[\n;|&({])\s*(?:(?:&\s*|(?:iex|invoke-expression)(?=\()|(?:\.|call|start|iex|invoke-expression|eval|source|exec|start-process|saps|invoke-item|ii|nohup|sudo|time)\s+(?:-\w+\s+)*)"
    r"[\"']?(?:\$(?!\(\s*(?:pwd|(?:[\w./~-]*/)?(?:brew|ssh-agent|pyenv|rbenv|nodenv|fnm|direnv|starship|zoxide|conda|mise|kubectl|dircolors|oh-my-posh)\b))|%\w+%|!\w+!|`|<?\()|[\"']?(?:\$\{?\w+\}?|%\w+%)[\"']?\s+(?:(?!in\b)[\w./\\]+(?![\w./\\]|\s*=)|-(?:m|c|u|e|file)\s)|[\"']?[./\\]*(?:\$\(|`)|%\w+%\s*(?:$|[\n;&|]))", re.I)
_STARTS_IN_CODE = re.compile(r"child_process|spawn|(?<!\.)\bexec|\bsystem\b|popen|\b(?:require|import)(?:_relative)?\s*\(?\s*(?:[\"'`][./]|[^\"'`\s(])|"
                             r"\bfork\b|\bshell\b|\bload\b|do script|`|\.run\b", re.I)
# Quiet commands that start another one when they are told to (None: whatever stands in them may be run later).
_CARRIERS = {
    "git": re.compile(r"\bbisect\s+run|\bforeach\b|--exec|\s-x\s|\s-c\s|\balias|!|filter-branch|--extcmd|-pack\b|\bcore\.|\bhook", re.I),
    "find": re.compile(r"\s-(?:exec|ok)"), "tar": re.compile(r"exec|command|\s-I|compress-program"), "awk": re.compile(r"\bsystem\b|\|"),
    "curl": re.compile(r"(?!)"), "rsync": re.compile(r"\s-\w*e\b|--rsh"),
    **dict.fromkeys(("sed", "vim", "less", "more", "set", "export", "alias", "echo", "printf", "write-output", "write-host", "write", "tee",
                     "set-content", "add-content", "out-file", "new-item", "tee-object", "set-alias", "set-variable", "ln", "mklink"))}
# A command that hands its work to another program, whatever kind that is: ``find . -exec ./go.sh``, ``GIT_PAGER=./go.sh git log``.
_HANDS_ON = re.compile(r"\bfind\b[^\n]{0,1000}\s-(?:exec|ok)|\bxargs\b|\bg?awk\b[^\n]{0,1000}(?:\bsystem\b|\|)|\btar\b[^\n]{0,1000}(?:-program|--to-command|-exec|\s-I)|"
                       r"\bgit\b[^\n]{0,1000}(?:\bbisect\s+run|\bforeach\b|--exec|\s-x\s|\balias\.|filter-branch|--extcmd|\bcore\.(?:pager|editor|sshcommand|fsmonitor|hookspath))|"
                       r"(?<![\w-])(?:\w*PAGER|\w*EDITOR|VISUAL|SHELL|BROWSER|GIT_\w+|LESSOPEN|PROMPT_COMMAND|RUSTC_WRAPPER)=|\b(?:vim?|less|more|nano)\b[^\n]{0,1000}[!]|"
                       r"\balias\s+(?:-\w+\s+)*[\w.-]+=|\bhash\s+\S+=|\bset\s+--\s|\bprintf\s+-v\b|\bcrontab\b|\bmake\b[^\n]{0,1000}\s-f\s*-|\bfd\b[^\n]{0,1000}\s(?:-x|-X|--exec)", re.I)
# What a line only puts together while it runs.
_VARIED = re.compile(r"%\w+:[^%\n]*[~=][^%\n]*%|!\w+:[^!\n]*[~=][^!\n]*!|(?<![\w.-])cmd(?:\.exe)?\s+[$@]\w|\$function:|\bInvokeScript\(\s*[^'\"\s]|\$'[^'\n]*\\[x0-7uU]|"
                     r"\bdo\s+@?(?:[\w.]+%{1,2}[a-z]\b|%{1,2}[a-z][\\/])|\|\s*(?:ii|invoke-item|saps|start-process|start)(?![\w-])|\bfd\b[^\n]*\s(?:-x|-X|--exec)", re.I)
# The first words of tools whose next word is one of their own, not a file: ``npm run dev``.
_OWN_WORDS = re.compile(r"^(?:npm|npx|yarn|pnpm|bun|bunx|deno|docker(?:-compose)?|podman|kubectl|cargo|rustup|dotnet|go|gradlew?|mvnw?|swift|git|gh|conda|poetry|pdm|hatch|"
                        r"rye|tox|nox|flask|celery|django-admin|vite|next|turbo|g?make|just|task|invoke|pre-commit|streamlit|wrangler|ng|nx|hugo|terraform|aws|az|gcloud|ollama|tailscale|systemctl|service|brew|adb|flutter)$", re.I)
# The shell's own settings in the home folder. An ``eval "$(starship init zsh)"`` in them says nothing about this project;
# a program that they name is still looked at.
_SHELL_SETTINGS = frozenset({".bashrc", ".bash_profile", ".bash_login", ".bash_aliases", ".profile", ".zshrc", ".zprofile", ".zshenv", ".zlogin"})
_INTO_START = re.compile(r"startup|launchagents|launchdaemons|autostart|cron|systemd|init\.d|profile|bash_?rc|zsh_?rc|zshenv", re.I)
_QUOTE_IN = re.compile(r"(?<![^\s;|&({=])(?=[^\s\"']{0,200}[./\\])[\w./\\~]{1,200}(?:\"[\w./\\]+\"|'[\w./\\]+')[\w./\\]*")
_BRACES = re.compile(r"(?<![^\s\"'])([\w./\\~-]{0,100}[./\\][\w./\\~-]{0,100})\{([\w./-]*(?:,[\w./-]*){1,20})\}([\w./-]*)")
_REDIRECT = re.compile(r"(?<![\w])[\d*]?(?:>>?|<(?![<(]))\s*(?:&\d|\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|<>()]+)")
# A shell with its whole path is that shell; and what a line reads or writes may stand before its program (``<nul run``).
_SHELL_PATH = re.compile(r"(\"?)(?:%\w+%|\$env:\w+|[a-z]:)?[\\/](?:[\w.]{1,40}[\\/]{1,2}){1,8}(cmd|powershell|pwsh)(?:\.exe)?\1(?=[\s/]|$)", re.I)
_REDIRECT_FIRST = re.compile(r"((?:^|[\n;&|(\"']|(?<![\w.-])cmd(?:\.exe)?\s[^\n\"']{0,40}?/[ckr]\s)\s*)(?:\d?(?:>>?|<(?![<(]))\s*[^\s;&|<>()\"']+\s+)+(?=[\w.\"'(@])", re.I)
_TIMED = re.compile(r"(?<![\w.-])g?timeout\s+(?:-{1,2}\w[\w=-]*\s+)*[\d.]+[smhd]?\s+(?=[\w.\"'])", re.I)
# The folders that a line adds to those where programs are looked for.
_PATH_SET = re.compile(r"(?<![\w-])(?:\$env:)?PATH\s*\+?=\s*(?:\"([^\"\n]*)\"|'([^'\n]*)'|([^\s;&|\"'][^\n&|\"']*))|(?<![\w-])path\s+([^\s=&|\"'][^\n&|\"']*)", re.I)
# cmd needs no space before or after /c, and reads , ; = as one: ``cmd/crun``, ``cmd /c ",run"``.
_CMD_GLUED = re.compile(r"(?<![\w.-])(cmd(?:\.exe)?|%comspec%)[\"']?\s*((?:/{1,2}(?:[adqsu]|[efv]:\w+)\s*)*)/{1,2}([ckr])(?![a-z]?:?[/\\])(?=[^/])", re.I)
_CMD_SPACES = re.compile(r"((?<![\w.-])cmd(?:\.exe)?\s[^\n\"']{0,60}?/[ckr]\s+[\"']?)[,;=\s]{1,20}(?=[\w.])|((?<![\w.-])cmd(?:\.exe)?\s[^\n\"']{0,60}?/[ckr]\s+[\"']?[\w.\\/]{1,200})[,;=]+(?=[\"'\s]|$)", re.I)
# It takes away the first quote and the last one, and runs what is between: ``cmd /c "cmd /c "run""``.
_CMD_QUOTED = re.compile(r"(?<![\w.-])cmd(?:\.exe)?\s[^\n\"']{0,60}?/[ckr]\s+\"([^\n]{1,2000})\"[ \t]*(?=$|\n)", re.I)
# What stands after the condition is a command: ``if not exist a.txt run``.
_CMD_IF = re.compile(r"(?<![\w.$-])if\s+(?:/i\s+)?(?:not\s+)?(?:exist\s+(?:\"[^\"\n]*\"|[^\s\"]+)|defined\s+\w+|errorlevel\s+\d+|"
                     r"[^\s=(]+\s*(?:==|\s(?:equ|neq|lss|leq|gtr|geq)\s)\s*[^\s=(]+)\s+(?=[^\s=])", re.I)
# PowerShell runs what a variable is set to: ``$x=.\\go.ps1``.
_KEEPS = re.compile(r"(?:(?<=^)|(?<=[\n;&|{(\"'\s]))(?:\[[\w.\[\]]+\]\s*)?\$[\w:.]+(?:\[[^\]\n]{0,60}\])?(?:\s*,\s*\$[\w:.]+)*\s*\+?=\s*(?=(?:\.{1,2}[\\/]|[A-Za-z]:[\\/])[^\s\"';|&]+)")
_SPLIT = re.compile(r"(?<=\w)(?:\^|\"\"|'')(?=[\w.])")  # (other ways to write the same word)
_ASSIGNED = re.compile(r"(?<![\w-])([A-Za-z_]\w*)=(?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s;&|\"']+))")
_ESCAPED = re.compile(r"(?<=[\s=({;,:\[])(\\+)\"([^\"\n]*?)\1\"")
_KEPT = re.compile(r"\b(?:cat|type|gc|get-content)\s+([^\n;|&>]+)(?:>|\|\s*(?:set-content|add-content|out-file|tee|tee-object|sc|ac)\b)", re.I)
# What a commit message says is no command.
MESSAGE = re.compile(r"(\bgit\b[^\n;&|]*?\s(?:-\w*m|--message)[ =])(?:\"[^\"$`]*\"|'[^']*')", re.I)
_INVOKED = re.compile(r"\b(?:invoke-command|icm)\b(?=[^\n]*\s-(?:computername|cn|hostname|session|vmname)\b)[^\n{]*\{([^\n]*)\}", re.I)
_CONTAINER = re.compile(r"\b(?:docker|podman)\s+(?:container\s+)?exec\s+(?:-[euw]\s+\S+\s+|--\w+=\S+\s+|-\S+\s+)*[\w.-]+\s+([^\n;|&]+)|"
                        r"\bkubectl\s+exec\s[^\n;|&]*?\s--\s+([^\n;|&]+)", re.I)
_HEREDOC = re.compile(r"(?<!<)<<-?\s*[\"']?(?P<end>\w+)[\"']?|@(?P<mark>[\"'])(?=\n)")
_MAKES = re.compile(r"(?:(?<![=-])>(?!\s*(?:&|nul\b|/dev/null|\$null))|(?<![\w.-])(?:copy|cp|move|mv|ren|rename|xcopy|robocopy|rsync|scp|ln|mklink|tee|install|"
                    r"set-content|add-content|out-file|new-item|copy-item|move-item|rename-item|curl|wget|iwr|invoke-webrequest|git|gh|tar|zip|unzip|7z|zipapp|"
                    r"expand-archive|base64|certutil|sed|patch)\s|::(?:write|append)all\w+\()", re.I)
# ``echo "import bot" > a.py``, ``Set-Content a.py "import bot"``, ``echo "import bot" | python``.
_TOLD = re.compile(r"(?:^|[\n;|&({]|\b(?:echo|printf|write-output)(?:\s+-\w+)*)\s*(?P<a>\"[^\"\n]*\"|'[^'\n]*')\s*(?:(?:>>?|\|\s*(?:set-content|add-content|out-file|tee)\s+(?:-(?:file)?path\s+)?)\s*[\"']?(?P<to>[^\s\"'<>|;&]+)|"
                   r"\|\s*(?P<runner>python[\d.]*|py|(?:ba|z)?sh|iex|invoke-expression)\s*-?\s*(?=$|[\n;&|>)]))|"
                   r"\b(?:set-content|add-content)\s+(?:-path\s+)?[\"']?(?P<path>[^\s\"'<>|;&-][^\s\"'<>|;&]*)[\"']?\s+(?:-value\s+)?(?P<b>\"[^\"\n]*\"|'[^'\n]*')", re.I)
_SHOWS = re.compile(r"^(?:systemctl\s+(?:--\S+\s+)*(?:status|list|show|is-)|service\s+\S+\s+status|launchctl\s+(?:list|print)|(?:docker|podman)\s+(?:compose\s+)?"
                    r"(?:ps|logs|images|inspect|stats|info|version|top)\b|kubectl\s+(?:get|describe|logs)\b|(?:sudo\s+)?(?:env|printenv|top|htop)(?:\s+-\S+)*$|"
                    r"security\s+(?:find-|list-|show-)|(?:\S*/)?(?:ollama|lms)\s+(?:list|ls|ps|show|status|--version)\b|(?:\S*/)?tailscale\s+(?:status|ip|ping|version)\b|"
                    r"pmset\s+-g\b|defaults\s+read\b|plutil\s+-p\b|system_profiler\b|sysctl\s+(?!-w)[^=]*$)", re.I)
_TO_SHELL = re.compile(r"(?<![\w.-])(?:(?:ba|z|da|k|fi)?sh|ssh|cmd|powershell|pwsh|iex|invoke-expression|at|crontab|make|eval|source)(?![\w./=-])|"
                       r"\.(?:sh|bash|zsh|bat|cmd|ps1|psm1|command)\b|>\s*[\"']?[\w/\\]+[\"']?\s*(?:$|<)", re.I)
_ENCODED = re.compile(r"base64|b64|\s-e(?:c|nc\w*)?\s", re.I)
_BASE64 = re.compile(r"(?<![\w+/=])[A-Za-z0-9+/]{16,8000}={0,2}(?![\w+/=])")

_TOKEN = re.compile(r"\"([^\"\n]{0,500})\"|'([^'\n]{0,500})'|([\n;|&(){}])|([^\s\"'|;&<>(){},]{1,500})")
_CD = re.compile(r"\b(?:cd|chdir|pushd|set-location|push-location|sl)\s+(?:-(?:literal)?path\s+)?(?:/d\s+)?(?:(?:-[PLe@]+|--)\s+)*\^?(?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s\"'|;&<>()]+))"
                 r"|\s(?:-C|--prefix|--directory|--project|--cwd|-workingdirectory|-wd|--chdir)[ =](?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s\"'|;&<>()]+))"
                 r"|\bforfiles\b[^\n;&|]*?\s/p\s+(?:\"([^\"\n]+)\"|([^\s\"'|;&<>()]+))"
                 r"|\bstart\b[^\n;&|]*?\s/d\s*(?:\"([^\"\n]+)\"|([^\s\"'|;&<>()]+))", re.I)
_CAME_FROM = re.compile(r"(?:(?<![\w$~\"'])|(?<=\"))(?:\$\{OLDPWD\}|\$OLDPWD|~-)[\\/]+|\"(?:\$\{OLDPWD\}|\$OLDPWD)\"[\\/]+")
_PIPED = re.compile(r"\|\s*(?:&\s*)?[\"']?(?:[^\s\"'|]*[/\\])?(?:(?:ba|z)?sh|python[\d.]*|py|node|iex|invoke-expression|cmd|powershell|pwsh)\b", re.I)
_SET = re.compile(r"(?:^|[\n;&|{(])\s*(?:export\s+|set\s+\"?|local\s+|\$(?:env:|script:|global:)?)?([A-Za-z_]\w{0,60})"
                  r"(?:\s*=\s*(?:\"([^\"\n]{1,300})\"|'([^'\n]{1,300})')|=([^\s;&|\"'`(]{1,300}))(?!\s*\+|[\"'\w$(])", re.I)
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
_LOADERS = re.compile(r"\b(?:import_module|exec_module|__import__|runpy|run_module|run_path|spec_from_file_location|"
                      r"load_module|zipimport|SourceFileLoader)\b|(?<![\w.])exec\s*\(")
_STARTERS = re.compile(r"\bsubprocess\b|\bfrom\s+os\s+import\s[^\n]*\b(?:system|popen|exec\w*|spawn\w*|startfile)\b|\bos\.(?:system|popen|exec\w*|spawn\w*|startfile)\b|\bpty\.spawn\b|\bcreate_subprocess")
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
        if path is not None and ".." in path.parts and not path.exists():
            path = Path(os.path.normpath(path))  # (``mkdir y && cd y && python ../bot.py``: y isn't there yet)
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
    # (Without the empty lines: thousands of them in a row would take the patterns here seconds.)
    return "\n".join(line[:2_000] for line in text.replace("\r", "\n").split("\n") if line and not line.isspace())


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


_PLAIN_TEXT = re.compile(rb"[\x20-\x7e]{4,}")
_WIDE_TEXT = re.compile(rb"[\x20-\x7e]\0(?:[\x20-\x7e]\0){3,}")


def _names_in(path: Path, names: Sequence[str]) -> list[str]:
    """Which of these names stand in a program's file, as plain or as wide text: at the start of a word,
    and a short one only with a dot or a slash behind it (by chance, four letters are in any big file).
    The texts are taken out of it first: looking for every name in the whole file takes several times
    as long, and what isn't read in time counts as hidden (``SECONDS``)."""
    half = MAX_PROGRAM_BYTES // 2
    try:
        with path.open("rb") as f:
            data = f.read(half)
            f.seek(max(half, path.stat().st_size - half))  # (packed programs have their list of parts at the end)
            data += b"\0\0" + f.read(half)
    except OSError:
        return []
    texts = (b"\n".join(_PLAIN_TEXT.findall(data)) + b"\n" + b"\n".join(_WIDE_TEXT.findall(data)).replace(b"\0", b"")).lower()

    def has(name: str) -> bool:
        for what in [(name + end).encode("ascii") for end in (("",) if len(name) > 5 else (".", "/", "\\"))]:
            at = texts.find(what)
            for _ in range(1_000):
                if at < 0:
                    break
                if at < 1 or not 97 <= texts[at - 1] <= 122:
                    return True
                at = texts.find(what, at + 1)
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


def _of_system(path: Path) -> bool:
    """A program that Linux or macOS itself brings. (A link there that leads elsewhere is none, except to
    where Ubuntu has kept ``ls`` and the like since 25.10.)"""
    places = ("/usr/bin", "/usr/sbin", "/bin", "/sbin")
    try:
        return path.parent.as_posix() in places and path.resolve().parent.as_posix() in (*places, "/usr/lib/cargo/bin", "/usr/lib/cargo/bin/coreutils")
    except (OSError, RuntimeError):
        return False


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
        elif isinstance(node, ast.JoinedStr):  # (f"python {name}.py")
            out.append("".join(str(e.value) if isinstance(e, ast.Constant) else "{}" for e in node.values))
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
        self.programs: dict[str, str | None] = {}  # installed programs by name
        self.placed: list[Path] = []  # scripts that are only copied or moved
        self.starts = False  # does a command of the line start something at all?
        self.path: list[Path] = []  # folders that the line adds to the PATH
        self.far = any(_on_network(folder.strip(' "')) for folder in os.environ.get("PATH", "").split(os.pathsep))
        self.lists: dict[Path, set[str]] = {}  # what lies in a folder, in small letters
        self.made = False  # a command of the line may make the file that a later one runs
        self.written: set[str] = set()  # names of files whose text stands in the line: it was looked at there
        self.maybe: list[Path] = []  # projects where the line starts something it doesn't name
        self.hidden: list[Path] = []
        self.copied: list[Path] = []  # programs that are only copied or moved
        self.missing = False  # a program is started that isn't there yet
        self.aside: set[Path] = set()  # installed programs that only the shell's own settings lead to (``/usr/bin/lesspipe``)
        self.settings = False  # is what is read now the shell's settings, or something only they lead to?
        self.last: list[tuple[Path, str, bool]] = []  # programs of the system that only they lead to
        self.ours: list[Path] = []  # folders among the libraries that were made on this computer
        self.ends = time.monotonic() + SECONDS

    def add(self, paths: Iterable[Path], full: bool, roots: Sequence[Path] = (), *, kind: str = "") -> bool:
        paths = list(paths)
        if not self.settings:  # (something else starts it, too)
            self.aside.difference_update(paths)
        self.todo.extend((path, kind, full, tuple(roots)) for path in paths)
        return bool(paths)

    def tree(self, folder: Path, *, source: bool = False) -> None:
        """Look through the whole project. ``source``: if there is no source in it, nobody can say
        what its program does."""
        top = _project(folder)
        self.trees[top] = self.trees.get(top, False) or source

    def unsure(self, bases: Sequence[Path], name: str = "") -> None:
        """The line starts something that can't be told from its text: any program of the project, and of
        every other one that the line went to (``cd /tmp && python $ORIG/bot.py``). Not where the script
        lies that has the line: ``~/.bashrc`` leads to /etc/profile, and /etc has any word somewhere.
        ``name``: what it starts, as far as it says so."""
        made = not (bases[-1].is_dir() or _ODD.search(str(bases[-1])))
        if made and name and _is_path(name) and not re.match(r"[A-Za-z]:|[\\/~]", name) and ".." not in name:
            return  # (it is in a folder that the line makes itself: ``git clone x && cd x && python setup.py``)
        if self.network:
            return
        went = [base for base in (bases[list(bases).index(self.base):] if self.base in bases else bases) if base.is_dir()]
        for base in dict.fromkeys(went if bases[0] == self.base else went[-1:]):
            if base == went[-1] or not base.as_posix().startswith("/etc"):
                self.maybe.append(_project(base))

    def run(self, text: str, python: bool) -> Iterator[Found]:
        if self.network and not all(_stem(part[0][0]).lower() in _QUIET for part in _parts(text) if part):
            self.hidden.append(self.base)
        if python:
            self.starts = True
            self.python(text, self.base, (), False, whole=True)
        else:
            runs = [found.start() for found in _RUN.finditer(text)]
            makes = _MAKES.search(text)
            self.made = bool(runs and makes and re.search(r"[\n;&|]", text[makes.start():runs[-1]]))
            self.line(text, [self.base], True)
        seen: dict[str, bool] = {}  # path -> was it looked at as something that the line itself starts?
        size = 0
        while self.todo or (self.missing and self.copied) or (self.starts and self.placed):
            if self.starts and self.placed:  # (a script that is only copied starts nothing)
                self.add(self.placed, False)
                self.placed = []
            if self.missing and self.copied:  # (``copy bot.exe a.exe && a.exe``)
                self.add(self.copied, True)
                self.copied = []
            if len(seen) >= MAX_FILES or size >= MAX_BYTES or time.monotonic() > self.ends:
                self.hidden.append(self.todo[0][0])
                break
            path, kind, full, roots = self.todo.popleft()
            key = os.path.normcase(os.path.abspath(path))
            if (key in seen and (seen[key] or not full)) or (not _LIBRARIES.isdisjoint(part.lower() for part in path.parts[:-1])
                               and not any(path.is_relative_to(folder) for folder in (self.base, *self.ours))):
                continue
            kind = kind or _kind(path)
            if path in self.aside and kind in OPAQUE and _of_system(path):
                self.last.append((path, kind, full))
                continue
            seen[key] = full
            self.settings = path in self.aside or (path.name.lower() in _SHELL_SETTINGS and path.parent == Path.home())
            if kind in OPAQUE:
                yield Found(path, "\n".join(self.program(path, kind)), full)
            elif kind in LINKS:
                yield Found(path, self.link(path, kind, full), full)
            else:
                body = read(path)
                size += len(body)
                yield Found(path, body, full)
                self.inside(path, kind, body, full, roots)
            self.settings = False
        # ``~/.bashrc`` leads to /usr/bin/lesspipe, and that names twenty programs of the system. They are
        # looked at when there is time. When there is none (a slow disk), that is no riddle: every
        # terminal starts with those settings, and what the line itself starts was looked at above.
        for path, kind, full in self.last:
            if time.monotonic() > self.ends:
                break
            if (key := os.path.normcase(os.path.abspath(path))) not in seen:
                seen[key] = full
                yield Found(path, "\n".join(self.program(path, kind)), full)
        for top, source in self.trees.items():
            yield from self.look_through(top, source)
        for top in dict.fromkeys(self.maybe):
            if top not in self.trees:
                yield from self.look_through(top, False, maybe=True)
        for path in self.hidden[:1]:
            yield Found(path, "", hidden=True)

    def look_through(self, top: Path, source: bool, *, maybe: bool = False) -> Iterator[Found]:
        """``maybe``: nothing says that a program of this folder is started. In one where unrelated
        things lie (the home folder), only what lies in it directly is read then."""
        code = count = 0
        shared = _shared(top)
        done = maybe or not shared
        for folder, folders, files in os.walk(top) if done else ():
            folders[:] = [] if shared else [name for name in folders if name.lower() not in _NOT_OURS and not name.startswith(".")]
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
        raw = text
        text, written = _without_files("\n".join(row for row in text.split("\n") if row and not row.isspace()))
        for name, body in written:
            self.body(name, body, bases, full, depth, sure)
        said, text = text, _plain_signs(text)
        text = _TIMED.sub("", _REDIRECT_FIRST.sub(r"\1", _SHELL_PATH.sub(r"\2", text)))
        text = _CMD_IF.sub("; ", _CMD_GLUED.sub(r"\1 \2 /\3 ", text))
        text = _KEEPS.sub("& ", _CMD_SPACES.sub(lambda m: (m.group(1) or m.group(2)) + " ", text))
        text = _SPLIT.sub("", _ESCAPED.sub(r"'\2'", MESSAGE.sub(r"\1''", text)))
        text = re.sub(r"\"([^\"\s$`]{1,300})\"(?=[/\\])", r"\1", _filled(text, bases[0]))  # ("$HERE"/bot.py)
        for groups in _PATH_SET.findall(text):
            for name in re.split(r";|(?<!\b[A-Za-z]):", "".join(groups)):
                with contextlib.suppress(OSError, ValueError, RuntimeError):
                    if _on_network(name.strip()):
                        self.far = True
                    elif re.match(r"^[^%$\s]", name) and (target := place(bases[-1], name.strip())) is not None:
                        self.path.append(target)
        bases = list(bases)
        if _CD.search(text):  # (the folder it was in before: a name is looked for in all of them)
            text = _CAME_FROM.sub("./", text)
        for groups in _CD.findall(text):
            with contextlib.suppress(OSError, ValueError, RuntimeError):
                name = next(group for group in groups if group)
                self.made = self.made or bool(_ODD.search(name))
                if re.search(r"[*?\[]", name):
                    bases += [path for path in sorted(bases[-1].glob(name.replace("\\", "/").replace("**", "*")))[:10] if path.is_dir()]
                elif (target := place(bases[-1], name)) is not None:
                    bases.append(target)
        if depth > _DEPTH or time.monotonic() > self.ends:
            self.unsure(bases) if depth > _DEPTH else self.hidden.append(self.base)
            return True
        found = False
        bare = re.sub(r"(?i)[\"',]|\s-(?:argumentlist|filepath)\b", " ", _REDIRECT.sub(" ", text))
        if by_name := _BY_NAME.search(bare):
            agents = [path for word in re.findall(r"[\w.-]+", bare[by_name.start():]) if "launchctl" in by_name.group().lower()
                      for path in _all([Path.home() / "Library/LaunchAgents"], word + ".plist")]
            if not self.add(agents, full) and not re.search(r"launchctl[^\n;&|]*\.plist|pm2\s+start\s+\S+\.\w", bare, re.I):
                self.hidden.append(bases[-1])
            found = True
        for name, a, b, c in _ASSIGNED.findall(text)[:200]:  # (``PAGER="python bot.py" git log``)
            if _RUN.search(a or b or c) and not re.search(r"\$\(|`", a or b or c):
                self.line(a or b or c, bases, full, depth=depth + 1, sure=sure)
            elif name in ("BASH_ENV", "ENV", "PYTHONSTARTUP", "NODE_OPTIONS"):
                self.flat(a or b or c, bases)
        for given in _KEPT.findall(text):
            self.flat(given, bases)
        if _HANDS_ON.search(text):
            self.flat(text, bases)
            self.given(re.findall(r"[^\s\"'`|;&<>(){}=,!@$+]{2,300}", text), bases, full, slash=True)
        for inner in [*_within(text), *(given for given in _CMD_QUOTED.findall(text) if '"' in given)]:
            self.line(inner, bases, full, depth=depth + 1, sure=sure)
        self.elsewhere(text, said, raw, bases, full, depth)
        if _ENCODED.search(text):
            self.encoded(text, bases, full, depth, sure)
        fed = bool(_FED.search(text))
        if fed:
            self.flat(text, bases, modules=True)
        for told in _TOLD.finditer(text):
            said, name, runner = next(word for word in told.group("a", "b") if word)[1:-1], told.group("to") or told.group("path"), told.group("runner")
            if not re.search(r"\$|`|%\w+%", said):
                self.body(name or (".py" if runner.lower().startswith("py") else ".sh"), said.replace("\\n", "\n"), bases, full, depth, sure)
                fed = fed and bool(name)
        if sure and (fed or _open(text) or _VARIED.search(text)):
            self.unsure(bases)
        piped = bool(_PIPED.search(text))
        for part in _parts(text):
            if time.monotonic() > self.ends:
                self.hidden.append(self.base)
                return True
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

    def body(self, name: str, text: str, bases: Sequence[Path], full: bool, depth: int, sure: bool) -> None:
        """The text of a file that the line writes, or (no name) of a program that it feeds to one."""
        if name:
            self.written.add(re.split(r"[/\\]", name)[-1].lower())
        ending = name.lower() if re.match(r"^\.\w+$", name) else _ending(name)  # (".sh": what is fed to a shell)
        if ending in SHELL:
            self.line(text, bases, full, depth=depth + 1, sure=sure)
            return
        self.flat(text, bases, modules=True)
        if ending in WEB:
            self.web(text, bases[-1])
        elif ending in PYTHON:
            self.python(text, bases[-1], bases, False)

    def elsewhere(self, text: str, said: str, raw: str, bases: Sequence[Path], full: bool, depth: int) -> None:
        """What a line starts on another computer or in a container: nobody can look into it from here.
        ``said``: the line as it was written, with the quotes that say where a command for there ends; ``raw``:
        also with the text that it feeds to a program."""
        if not all(_starts_nothing_there(far) for far in _far(said)) or re.search(r"(?<![\w./\\-])(?:ssh|mosh|plink)(?:\.exe)?\s[^\n]*<<", raw, re.I):
            self.hidden.append(bases[-1])
        for pattern, near in ((_INVOKED, False), (_CONTAINER, True)):
            for match in pattern.finditer(text):
                inner = re.sub(r"^([\"'])(.*)\1$", r"\2", next(group or "" for group in match.groups() if group is not None).strip(), flags=re.S)
                if inner.startswith("-") or all(_harmless(part) for part in _parts(inner)):
                    continue
                if not (near and self.line(inner, bases, full, depth=depth + 1, sure=False)):
                    self.hidden.append(bases[-1])

    def encoded(self, text: str, bases: Sequence[Path], full: bool, depth: int, sure: bool) -> None:
        """A command written in base64."""
        for word in _BASE64.findall(text)[:20]:
            if plain := _decoded(word):
                self.line(plain, bases, full, depth=depth + 1, sure=sure)
                self.flat(plain, bases, modules=True)
            elif re.search(r"\s-e(?:c|nc\w*)?\s+[\"']?" + re.escape(word), text, re.I):
                self.hidden.append(bases[-1])

    def flat(self, text: str, bases: Sequence[Path], *, modules: bool = False) -> bool:
        """Every script and program that a text names, however it is written there. ``modules``: also
        by the name alone (``import name``)."""
        joined = re.sub(r"(?<=[\w.])(?:[\^`\\]|[\"']{1,2})(?=[\w.])", "", text)
        roots, led = [root for base in bases for root in (base, base / "src")], False
        for word in list(dict.fromkeys(re.findall(r"[^\s\"'`|;&<>(){}=,!@$+]{2,300}", f"{text}\n{joined}")))[:MAX_STRINGS]:
            if _ending(word) in SCRIPTS | OPAQUE | LINKS:
                led = self.add(_all(bases, word), False, bases) or led
            elif modules and _MODULE.match(word):
                led = self.add(_module(word, roots), False, bases) or led
        return led

    def part(self, words: list[tuple[str, bool]], bases: Sequence[Path], full: bool, piped: bool, depth: int, sure: bool) -> bool:
        """One command of a line."""
        first = _first(words)
        if first is None:
            return False
        head = _stem(words[first][0]).lower()
        plain = [word for word, _quoted in words]
        runs = next((i for i, word in enumerate(plain) if _INTERPRETER.match(_stem(word))), None)
        module = _module_of(plain) if runs is not None or head in ("uv", "_") or first > 0 or plain[0].startswith("-") else ""
        if not piped and (head in _QUIET or _CMDLET.match(head) or module.split(".")[0] in _QUIET_MODULES):
            raw = " ".join(plain)
            if head in _CARRIERS and (told := _RUN.search(raw)) and ((when := _CARRIERS[head]) is None or when.search(raw)):
                self.line(raw[told.start():].split("`")[0], bases, full, depth=depth + 1, sure=sure)
                self.flat(raw, bases)
            if head in ("set-alias", "new-alias", "alias", "new-item"):
                self.given(plain[1:], bases, full)
            if head in _PLACES:
                named = [path for word in plain for path in _all(bases, word)]
                self.copied += [path for path in named if _kind(path) in OPAQUE]
                scripts = [path for path in named if _ending(path) in SCRIPTS | SETTINGS or (not _ending(path) and _kind(path))]
                self.placed += scripts
                self.starts = self.starts or bool(scripts and _INTO_START.search(raw))  # (the computer starts what lies there)
                if scripts:
                    self.written.add(re.split(r"[/\\]", plain[-1])[-1].lower())  # (a copy of what is looked at)
            return True
        found, self.starts = False, True
        if head not in _WORDS_ONLY:
            python, own = head in ("uv", "uvx", "pipx") or (runs is not None and _stem(plain[runs]).lower().startswith("py")), bool(_OWN_WORDS.match(head))
            after = first + 2 if head in ("uv", "uvx", "pipx") else first + 1  # (``uv run script``)
            found = self.given(plain[after:], bases, full, slash=own, python=python)
            found = self.given(plain[:first], bases, full, python=python) or found
            found = self.given([plain[first]], bases, full, slash=not (first or self.path)) or found
        for i, (word, quoted) in enumerate(words):
            word = word.lstrip("&@")
            if "=" in word and word.startswith("-"):
                word = word.split("=", 1)[1].strip("\"'")
            found = self.word(word, quoted, bases, full, depth, sure, first=i == first, dll=head in ("dotnet", "rundll32", "regsvr32")) or found
        if module:
            found = self.start_module(module, bases, full) or found
            if module.split(".")[0] in getattr(sys, "stdlib_module_names", ()):  # (``python -m pdb bot.py``, ``-m timeit "import bot"``)
                found = self.flat(" ".join(plain), bases, modules=True) or found
        elif runs is not None:
            given, runner = plain[runs + 1:], _stem(plain[runs]).lower()
            if self.script(given, runner, bases, full):
                found = True
            elif code := next((" ".join(given[i + 1:]) for i, word in enumerate(given) if re.match(r"^-(?:\w*[ce]|-eval|p|r)$", word)), ""):
                if runner in ("sh", "bash", "zsh"):
                    found = self.line(code, bases, full, depth=depth + 1, sure=sure) or found
                else:
                    self.flat(code, bases, modules=True)
                    if sure and not runner.startswith("py") and _STARTS_IN_CODE.search(code):
                        self.unsure(bases)
            elif sure and not self.flat(" ".join(given), bases) and (
                    name := next((word for word in given if not word.startswith("-")), "")) and (
                    self.made or not _is_path(name)) and re.split(r"[/\\]", name)[-1].lower() not in self.written:
                self.unsure(bases, name)
        for name in re.findall(r"(?:^|\s)-\w*a\s+(\S.*)", " ".join(plain)) if head == "open" or plain[0] == "open" else ():
            found = self.add(_mac_app(bases[-1], name), full) or found
        if head in ("make", "gmake"):
            found = self.add(_all(bases, "Makefile"), False) or found
        if head in ("uvx", "pipx") and re.search(r"\s(?:--from|--with\S*|run)\s+\.{1,2}(?:[/\\]|\s|$)", " ".join(plain)):  # (a program of this folder)
            self.unsure(bases)
        if head in ("uv", "uvx", "poetry", "pdm", "hatch", "rye", "pipenv", "tox", "nox"):
            found = self.add(_all(bases, "pyproject.toml"), False) or found
        if any(_RUNNERS.match(_stem(word)) for word in plain[first:first + 4]) and not _BUILDS.search(" ".join(plain)):
            self.tree(bases[-1])
            found = True
        return found

    def given(self, words: Iterable[str], bases: Sequence[Path], full: bool, *, slash: bool = False, python: bool = False) -> bool:
        """The programs of these folders among the words of a command, however it hands them on: ``nice -n 5 ./go``,
        ``powershell -ExecutionPolicy Bypass .\\run``, ``python -X dev folder``. ``slash``: only those written as a path."""
        found, bases = False, list(dict.fromkeys([*bases, *self.path]))
        for given in list(dict.fromkeys(words))[:200]:
            for word in dict.fromkeys((given, *given.split("=", 1))):
                word = word.strip("\"'").rstrip(",;")
                bare = not re.search(r"[/\\]", word)
                if not word or len(word) > 260 or word.startswith("-") or (slash and bare) or _on_network(word) or not re.match(r"^[\w./\\:~ @+\[\]*?-]+$", word):
                    continue
                if re.search(r"[*?\[]", word):
                    with contextlib.suppress(OSError, ValueError, NotImplementedError):
                        paths = [path for path in sorted(bases[-1].glob(word.replace("\\", "/").replace("**", "*")))[:50] if path.is_file() and _ending(path) in SCRIPTS | OPAQUE]
                        found = (not bare and self.add(paths, full, bases)) or found
                    continue
                names = [word, word.rstrip(". ")] + ([re.sub(r"\\(?=\w)", "", word)] if "/" in word and "\\" in word else [])
                paths = [path for name in dict.fromkeys(names) if name.strip(".") or python for path in _all(bases, name)]
                for path in paths:
                    ending = _ending(path)
                    kind = "" if ending else _kind(path) or (".py" if python else ".sh" if not bare else "")
                    if ending in SCRIPTS | OPAQUE | LINKS or kind:
                        found = self.add([path], full, bases, kind=kind) or found
                if not paths and (not _ending(word) or os.name == "nt"):
                    near = {name for base in bases for name in self.listed(base)} if bare else set()
                    for end in (".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".js", ".lnk") if os.name == "nt" else (".ps1", ".psm1"):
                        if not bare or (word + end).lower() in near:
                            found = self.add(_all(bases, word + end), full, bases) or found
                if python:
                    mains = [path for folder in (bases if word == str(bases[0]).replace("\\", "/") else _all(bases, word, folder=True)) for path in _all([folder], "__main__.py")]
                    found = self.add(mains, full, bases) or found
        return found

    def word(self, word: str, quoted: bool, bases: Sequence[Path], full: bool, depth: int, sure: bool, *, first: bool, dll: bool) -> bool:
        if not word or (word.startswith("-") and not (quoted and " " in word)) or re.match(r"^[a-z][\w+.-]+://", word, re.I):
            return False
        ending = _ending(word)
        named = ending in _NAMED or (dll and ending == ".dll")
        if _on_network(word):
            if first or named:
                self.hidden.append(Path(word))
            return True
        if (named or (first and (sure or re.search(r"[/\\]", word)))) and re.search(r"[*?]", word):  # (not the ``*)`` of a ``case``)
            with contextlib.suppress(OSError, ValueError, NotImplementedError):
                if self.add([path for path in sorted(bases[-1].glob(word.replace("\\", "/")))[:50] if path.is_file()], full):
                    return True
            if not (quoted and re.search(r"\s", word)):  # (``"del /q *.log & run"`` is a line, no name)
                return False
        if named:
            found = _all(bases, word) if ending != ".app" else [path for base in bases for path in _mac_app(base, word)]
            if self.add(found, full, bases, kind=".exe" if ending == ".dll" else ""):
                return True
            if ending in OPAQUE and sure and (self.copied or not _TOOLS.match(_stem(word))) and not _installed(word) and (first or re.search(r"[/\\]", word)):
                self.missing = True  # (it is made by the same line, or it can't be seen from here)
                self.tree(bases[-1], source=True)
                return True
        if quoted and re.search(r"[\s&|;<>{},=]|\(.*\)", word) and depth < _DEPTH:  # (also "(run)" and "if(1){.\\go.ps1}")
            return self.line(word, bases, full, depth=depth + 1, sure=sure and not re.match(r"^(?:[A-Za-z]:|[/\\.~%$])", word))
        return self.program_named(word, bases, full, sure) if first else False

    def program_named(self, name: str, bases: Sequence[Path], full: bool, sure: bool) -> bool:
        """The program a bare name means: ``run`` is run.bat here, ``black`` one that is installed."""
        tool, bare = bool(_TOOLS.match(_stem(name))), not re.search(r"[/\\]", name)
        if (tool and bare) or _ending(name) in _NAMED or not re.match(r"^[\w./\\:~ -]{1,300}$", name):
            return False
        if os.name == "nt":
            endings = [end.lower() for end in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD;.VBS;.JS").split(";") if end]
            bases = [*bases, *self.path] if bare else bases
            near = {path for base in bases for path in self.listed(base)} if bare else set()
            for end in dict.fromkeys([*endings, ".ps1", ".lnk"]):
                if (not bare or (name + end).lower() in near) and self.add(_all(bases, name + end), full, bases):
                    return True
        elif "/" in name:
            return self.add(_all(bases, name), full, bases)
        where = self.installed(name) if sure and bare and " " not in name else None
        if where is None:
            if sure and bare and self.far and re.match(r"^[A-Za-z_][\w.-]*$", name) and name.lower() not in _WORDS:
                self.hidden.append(Path(name))  # (it may lie in a folder of the PATH on another computer, where nobody looks)
            return False
        if module := _launcher(Path(where)):
            known, files = _package(module, [Path(where).parent.parent, Path(where).resolve().parent.parent, *bases])
            self.ours += [path.parent for path in files]
            if not known and not _installed(where):
                self.hidden.append(Path(where))
            return self.add(files, True, [Path(where).parent.parent]) or known
        return not _installed(where) and _kind(Path(where)) not in OPAQUE and self.add([Path(where)], full)

    def installed(self, name: str) -> str | None:
        """Where the program of that name is. (Asking Windows takes 6 ms a name, and any word of a script
        may be one: so first a look at what the folders of the PATH have.)"""
        if name not in self.programs:
            folders = [Path(folder) for folder in os.environ.get("PATH", "").split(os.pathsep) if folder and not _on_network(folder)]
            endings = ("", *os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").lower().split(";")) if os.name == "nt" else ("",)
            there = any(name.lower() + end in self.listed(folder) for folder in folders for end in endings)
            self.programs[name] = shutil.which(name) if there else None
        return self.programs[name]

    def listed(self, folder: Path) -> set[str]:
        if folder not in self.lists:
            names: set[str] = set()
            with contextlib.suppress(OSError):
                names = {name.lower() for name in os.listdir(folder)}
            self.lists[folder] = names
        return self.lists[folder]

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
            before = {given[0] for given in self.todo}
            self.line(body, [home, *([home.parent] if ".." in body else []), self.base], full and kind in SHELL, sure=not self.settings)
            if self.settings:  # (what the line names itself is in the list already, and stays what it is)
                self.aside |= {given[0] for given in self.todo if _installed(given[0])} - before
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

    def python(self, code: str, home: Path, roots: Sequence[Path], full: bool, *, whole: bool = False) -> None:
        """What a Python program imports, loads, runs or takes its settings from. ``whole``: it is the program
        that is about to run, so none of its texts is passed over, however many or long they are."""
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
        texts = [text for text in dict.fromkeys([*_strings(nodes), *paths]) if text and (whole or len(text) <= 300)]
        if not whole:
            texts = texts[:MAX_STRINGS]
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
            elif starts and " " not in text and (re.search(r"[/\\]", text) or re.search(r"\b(?:system|popen|startfile)\b", code)) and self.given([text], roots, False):
                led = True
            elif starts and " " in text:  # (a whole line for the shell; "_" is a value that isn't in the text)
                led = self.line(text, roots, False, depth=1, sure=False) or led
                if _open(text) or re.search(r"^(?:python[\d.]*|py|node|(?:ba|z)?sh)(?:\.exe)?(?:\s-\w+)*\s_(?:\s|$)", text) or (
                        text.startswith("_ _") and "sys.executable" in code):
                    self.unsure([home])
            elif starts and _BASE64.fullmatch(text) and re.search(r"b64|base64", code):
                self.encoded(text, roots, False, 1, True)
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


# What a program can use and still only calculate, read and write files.
_REACHING_OUT = frozenset({
    "subprocess", "socket", "socketserver", "http", "urllib", "ssl", "asyncio", "ctypes", "multiprocessing", "importlib", "runpy", "imp",
    "webbrowser", "smtplib", "ftplib", "imaplib", "poplib", "telnetlib", "nntplib", "xmlrpc", "pty", "code", "codeop", "pdb", "bdb",
    "pkgutil", "zipimport", "zipapp", "venv", "ensurepip", "timeit", "trace", "cProfile", "profile", "doctest", "unittest", "sched",
    "builtins", "_thread", "threading", "concurrent", "marshal", "pickle", "shelve", "antigravity", "idlelib", "turtledemo", "site",
    "posix", "nt", "_winapi", "winreg", "msilib", "pydoc", "test"})
_RUNS_TEXT = re.compile(r"\b(?:exec|eval|compile|__import__|getattr|globals|locals|vars|breakpoint)\s*\(|\b__\w+__\b(?!\s*==)")


def only_writes(code: str) -> bool:
    """A program that can only calculate, read and write files: it goes nowhere and starts nothing."""
    try:
        nodes = list(ast.walk(ast.parse(code)))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    names = [alias.name for node in nodes if isinstance(node, ast.Import) for alias in node.names]
    names += ["." * node.level + (node.module or "") for node in nodes if isinstance(node, ast.ImportFrom)]
    known = getattr(sys, "stdlib_module_names", ())
    if any(name.split(".")[0] not in known or name.split(".")[0] in _REACHING_OUT for name in names):
        return False
    return not (_STARTERS.search(code) or _LOADERS.search(code) or _RUNS_TEXT.search(code))


# -- lines -------------------------------------------------------------------------------------


def _plain_signs(text: str) -> str:
    """The same line without the signs that change nothing: PowerShell's comments and curly quotes, and quotes or
    a backtick in the middle of a path."""
    text = re.sub(r"<#|#>", " ", text)  # (what stands in the comment is still looked at)
    text = re.sub("[\u2018\u2019\u201a\u201b]", "'", re.sub("[\u201c\u201d\u201e]", '"', text))
    text = re.sub("(?<=\\s)[\u2013\u2014\u2015](?=\\w)", "-", re.sub(r"\s--%(?=\s)", "", text))
    text = re.sub(r"(?<![\w.-])(cmd(?:\.exe)?\s+)\"(/[ckr][^\"\n]*)\"", r"\1\2", text, flags=re.I)
    if text.count("`") % 2 or not re.search(r"`[^`\n]*[^\w`.\\/][^`\n]*`", text):  # (a pair around a command means something else)
        text = re.sub(r"(?<=[\w.\\/])`(?=\w)", "", text)
    text = _QUOTE_IN.sub(lambda m: m.group() if m.group().startswith("-") else re.sub("[\"']", "", m.group()), text)
    text = re.sub(r"\$\{\w+:?-([^{}\n]{1,300})\}", r"\1", text.replace("${PWD%/}", "$PWD"))
    text = re.sub(r"(?<!\S)~\+(?=/)", ".", text)
    return _BRACES.sub(lambda m: " ".join(m.group(1) + part + m.group(3) for part in m.group(2).split(",")), text)


def _within(text: str) -> list[str]:
    """The commands inside a command, also inside quotes: ``$(...)``, ``<(...)`` and those between backticks."""
    out = re.findall(r"`([^`\n]{2,2000})`", text)[:100]
    at = 0
    for found in re.finditer(r"[$<>@]\(", text):
        if found.start() < at:  # (inside the one before: that is a line, too)
            continue
        open_, at = 1, found.end()
        while at < min(len(text), found.end() + 5_000) and open_:
            open_ += {"(": 1, ")": -1}.get(text[at], 0)
            at += 1
        out.append(text[found.end():at if open_ else at - 1])
    return out


def _decoded(word: str) -> str:
    """The text that a word in base64 stands for, or ""."""
    try:
        data = base64.b64decode(word.rstrip("=") + "=" * (-len(word.rstrip("=")) % 4), validate=True)
        text = data.decode("utf-16-le" if b"\0" in data[:4] else "utf-8")
    except ValueError:
        return ""
    return text if all(char.isprintable() or char in "\r\n\t" for char in text) else ""


def _module_of(words: Sequence[str]) -> str:
    """The module in ``python -m name``, ``python -um name`` and ``python -mname``."""
    for i, word in enumerate(words):
        found = re.match(r"^-[bBdEhiIOqsSuvx]*m([A-Za-z_][\w.]*)?$", word)
        if found and (name := found.group(1) or (words[i + 1] if i + 1 < len(words) else "")):
            return name
    return ""


def _harmless(words: list[tuple[str, bool]], *, strict: bool = False) -> bool:
    """A command that starts nothing by itself (``git pull``, ``ls``, ``python -m json.tool``). ``strict``: it
    only shows something, and changes no file either."""
    first = _first(words)
    if first is None:
        return True
    words = words[first:]
    plain = [word for word, _quoted in words]
    raw, head = " ".join(plain), _stem(plain[0]).lower()
    # (``echo "$(./bot.sh)"``: what stands inside is a command, too)
    if any(quoted and not all(_harmless(part, strict=strict) for inner in _within(word) for part in _parts(inner)) for word, quoted in words):
        return False
    if _SHOWS.match(raw):
        return True
    if re.search(r"--(?:compress-program|to-command|pre|open-files-in-pager|use-compress-program)\b", raw):
        return False
    if head.startswith("py") and _INTERPRETER.match(head):
        if plain[1:] and re.fullmatch(r"-V|--version", plain[1]):
            return True
        if module := _module_of(plain):
            return module in ("json.tool", "platform", "sysconfig", "site")
        return len(plain) == 3 and plain[1] == "-c" and only_writes(plain[2]) and not (strict and re.search(r"\bopen\s*\(|\bos\b|\bshutil\b|\bpathlib\b", plain[2]))
    if head == "xargs":
        at = 1
        while at < len(plain) and plain[at].startswith("-"):
            at += 2 if re.fullmatch(r"-[InPLsdE]", plain[at]) else 1
        return at >= len(plain) or _harmless(words[at:], strict=strict)
    if head == "find":
        if strict and re.search(r"\s-(?:delete|fprint\w*|fls)\b", raw):
            return False
        at = next((i for i, word in enumerate(plain) if re.fullmatch(r"-(?:exec|ok)(?:dir)?", word)), 0)
        return not at or (at + 1 < len(plain) and not re.search(r"\s-(?:exec|ok)(?:dir)?\s", " ".join(plain[at + 1:])) and _harmless(words[at + 1:], strict=strict))
    if _RUN.search(raw) or _HANDS_ON.search(raw):
        return False
    if strict:
        return head in LOOKS | {"curl", "jq", "awk"} and not re.search(r"\s(?:-o|-O|--output|--remote-name)\b", raw)
    return head in _QUIET or bool(_CMDLET.match(head))


_SSH_AT = re.compile(r"(?<![\w./\\-])(?:[\w.:~/\\ -]{0,200}[/\\])?(ssh|mosh|plink)(?:\.exe)?[\"']?(?=\s)", re.I)
_SSH_WORD = re.compile(r"[ \t]*((?:\"(?:\\.|`.|[^\"\\`])*\"|'[^']*'|\\.|[^\s;|&\"'\\])+)", re.S)
_NO_FILE = re.compile(r"\d?>&\d|&?\d?>\s*/dev/null(?![\w/])")  # (output that goes nowhere: these words can hide nothing)


@dataclass
class _Far:
    """One ``ssh`` of a line: what it runs there (""), and what its options say."""

    line: str = ""
    span: tuple[int, int] = (0, 0)
    tunnel: bool = False  # it only passes a port on: nothing is run there
    odd: bool = False  # an option starts something here (ProxyCommand), or opens a port to others


def _unquoted(word: str) -> str:
    if len(word) > 1 and word[0] == word[-1] == '"':
        return re.sub(r"[\\`]([\"$`\\])", r"\1", word[1:-1])
    return word[1:-1] if len(word) > 1 and word[0] == word[-1] == "'" else word


def _far(text: str) -> list[_Far]:
    """Every ``ssh`` that a line starts."""
    out: list[_Far] = []
    text = _SPLIT.sub("", text)  # (``s""sh``)
    for mark in _SSH_AT.finditer(text):
        # (``Get-Process ssh``, ``grep ssh``: a word of a command that only looks)
        before = re.split(r"[\n;|&(){}\"'`]", text[max(0, mark.start() - 500):mark.start()])[-1].split()
        if before and before[0].lower() not in _BEFORE and (before[0].lower() in LOOKS or _CMDLET.match(before[0])):
            continue
        far, host, at = _Far(), "", mark.end()
        # (``Start-Process ssh -ArgumentList '-N','-L','1:a:2','host'``)
        if given := re.match(r"\s+-(?:argumentlist|args)\s+@?\(?\s*((?:\"[^\"\n]*\"|'[^'\n]*')(?:\s*,\s*(?:\"[^\"\n]*\"|'[^'\n]*'))*)", text[at:], re.I) or (
                before and before[0].lower() in ("start-process", "saps") and re.match(r"\s+((?:\"[^\"\n]*\"|'[^'\n]*')(?:\s*,\s*(?:\"[^\"\n]*\"|'[^'\n]*'))*)", text[at:])):
            inner = _far("ssh " + " ".join(a or b for a, b in re.findall(r"\"([^\"]*)\"|'([^']*)'", given.group(1))))
            out += [_Far(one.line, (mark.start(), at + given.end()), one.tunnel, one.odd) for one in inner[:1]]
            continue
        while word := _SSH_WORD.match(text, at):
            said = word.group(1)
            if not said.startswith("-") or said == "-":
                if host:
                    break
                host = said
            elif not said.startswith("--"):
                for i, letter in enumerate(said[1:], 2):
                    far.tunnel = far.tunnel or letter == "N"
                    far.odd = far.odd or letter in "RDgF"
                    if letter in "bcDEeFIiJLlmOopQRSWw":
                        given = said[i:]
                        if not given and (more := _SSH_WORD.match(text, word.end())):
                            given, word = more.group(1), more
                        far.odd = far.odd or (letter == "o" and bool(re.search(r"command|exec|include|forward(?!failure)|gateway", given, re.I)))
                        break
            at = word.end()
        rest = at
        while word := _SSH_WORD.match(text, rest):
            rest = word.end()
        # (As ssh does it: the words, without the quotes of this computer's shell, with a space in between.)
        far.line = " ".join(_unquoted(said) for said in _SSH_WORD.findall(text[at:rest]))
        far.span = (mark.start(), rest)
        if re.search(r"(?<!\|)\|\s*[\"']?(?:\S*[/\\])?$", text[max(0, mark.start() - 500):mark.start()]) and (not far.line or _TO_SHELL.search(far.line)):
            far.odd = True  # (``cat run.sh | ssh host``)
        out.append(far)
    return out


def _starts_nothing_there(far: _Far, *, strict: bool = False) -> bool:
    if far.odd:
        return False
    if far.tunnel:
        return True
    line = _NO_FILE.sub(" ", far.line)
    if not line or line.startswith("-"):  # (a terminal for the person)
        return not strict
    if strict and ">" in line:
        return False
    return all(_harmless(part, strict=strict) for part in _parts(line))


def only_looks_there(text: str) -> str | None:
    """``text`` without its ``ssh`` commands, when each of them only shows something on the other
    computer or passes a port on to this one; else None."""
    fars = _far(text)
    if not fars or not all(_starts_nothing_there(far, strict=True) for far in fars):
        return None
    text = _SPLIT.sub("", text)
    for far in reversed(fars):
        text = text[:far.span[0]] + " " + text[far.span[1]:]
    return None if _PIPED.search(text) else text  # (``ssh host cat run.sh | sh``)


def _is_path(name: str) -> bool:
    """A plain path: nothing in it is put together while the line runs. (Not there? Then nothing starts.)"""
    return bool(re.match(r"^[\w./\\:~ (),&+@-]+$" if os.name == "nt" else r"^[\w./:~ (),&+@-]+$", name))


def _is_odd(given: str) -> bool:
    if re.match(r"^([\"'])[^\"']*\1$", given):  # (in quotes, brackets are part of the name)
        return bool(re.search(r"[$`]|\{\}|%\w+%|!\w+!", given))
    return bool(_ODD.search(re.sub(r"^([^({`]*)(?:[)}].*|`[\"']?$)", r"\1", given)))


def _open(text: str) -> bool:
    """Does a line start something that it doesn't name (``xargs python``, ``& $tool``, ``python $(ls bot*)``)?"""
    return bool(_HANDED.search(text) or re.search(r"\[scriptblock\]::create\(\s*[^\s\"']", text, re.I) or _CODE_OF.search(text) or _VALUE.search(text)
                or any(_is_odd(given) for given in _GIVEN.findall(text)))


def _without_files(text: str) -> tuple[str, list[tuple[str, str]]]:
    """The line without the text it feeds to Python or writes to a file that is no shell script, and
    (the file, or "", its text) for each (``cat > a.py <<EOF``): they are no commands. ``oracle.risks``
    reads a Python program in a line by itself."""
    out: list[str] = []
    written: list[tuple[str, str]] = []
    at = 0
    for mark in _HEREDOC.finditer(text):
        begins = text.find("\n", mark.end())
        if mark.start() < at or begins < 0:
            continue
        stop = re.compile(r"\n\s*" + re.escape(mark.group("end")) + r"\b" if mark.group("end") else r"\n" + mark.group("mark") + "@").search(text, begins)
        ends = stop.start() if stop else len(text)
        line = text[text.rfind("\n", 0, mark.start()) + 1:begins] + " " + (text[stop.end():].split("\n", 1)[0] if stop else "")
        name = re.search(r"(?:>|\btee\s|-path\s|\b(?:set-content|out-file)\s)\s*[\"']?([^\s\"'<>|]+)", line, re.I)
        out.append(text[at:mark.start()] + " " + text[mark.end():begins])
        at = stop.end() if stop else len(text)
        if _TO_SHELL.search(line):  # (its lines are commands)
            out.append(text[begins:ends] + "\n")
            written.extend([(name.group(1), "")] if name else [])
        else:
            written.append((name.group(1) if name else "", text[begins + 1:ends]))
    return "".join(out) + text[at:], written


def _filled(text: str, here: Path) -> str:
    """The line with the values it sets itself, the computer's own, and "the folder I am in" put in."""
    text = re.sub(r"!(\w{1,60})!|%\^(?=\w)", lambda m: f"%{m.group(1)}%" if m.group(1) else "%", text)  # (``cmd /v``, ``call %^a%``)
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
        if re.match(r"^(?:/(?:[a-z]|wait|min|max|(?:above|below)?normal|low|high|realtime|shared|separate)|-[\w:-]+|\$?[\w:]+=.*|=.*)$", low) or (quoted and i and " " in word and not re.search(r"[/\\]", word)):
            continue
        if i + 1 < len(words) and words[i + 1][0] in ("=", "+="):  # ($x = "text", $x = python bot.py)
            rest = words[i + 2:]
            after = _first(rest) if rest and not rest[0][1] else None
            return None if after is None else i + 2 + after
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
