"""Auto (Oracle 3.7): answering a reply's own questions where the action is low in risk.

With the setting ``approvalMode`` on "auto", Oracle itself says yes to the folder changes and
programs of which it can tell, by plain rules, that little can go wrong. Everything else is asked,
as with "ask" (the default), and the question says why Auto left it to the person. No model has a
say in it: what a model writes about its own action proves nothing.

The rules lean one way: whatever they don't know is asked.

* Never answered here: deleting, screen control, anything in the person's Google account, a file a
  computer can run, hidden and startup files, instruction files of assistants, whole folders, and
  whatever looks like trading, money or live mode.
* A folder change is left to the person once the reply has read text from outside (a web page, an
  email, a project file): that text could be what asked for the change.
* Something the person said in the chat ("don't change ...", "ask me first") counts more than the
  mode, and stays in force in that chat.
* A program is allowed only when it is a calculation: ``program_problem`` reads its syntax tree and
  accepts a fixed list of modules and built-in functions. It is not a sandbox, and the program
  runs with the same time limit as any other.
* After ``MAX_PER_REPLY`` yeses in one reply the person is asked again: a model that goes in
  circles must not go on by itself.

Every yes is written on its step (``Step.auto``), and every folder change can be undone as usual.
"""

from __future__ import annotations

import ast
import builtins
import re
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

MODES = ("ask", "auto")  # the setting approvalMode
MAX_PER_REPLY = 20
KEEP_SECONDS = 6 * 3600.0  # how long the count of a reply is remembered

WHY_DELETE = "it deletes something"
WHY_LIMIT = "a message in this chat sets a limit on changes"
WHY_OUTSIDE = "this reply has read text from outside"
WHY_PATHS = "where the change goes isn't clear"
WHY_HIDDEN = "it touches a hidden, startup or instruction file"
WHY_RUNNABLE = "it touches a file a computer can run"
WHY_MONEY = "it may affect trading, money or live mode"
WHY_FOLDER = "it moves a whole folder"
WHY_ACROSS = "it moves a file to another shared folder"
WHY_LONG = "the change is too long to check"
WHY_REMOVES = "it removes most of the affected text"
WHY_UNKNOWN = "Auto doesn't know this action"
WHY_MANY = f"Auto has already allowed {MAX_PER_REPLY} actions in this reply"
WHY_PROGRAM = "the program does more than a plain calculation"
WHY_PROGRAM_LONG = "the program is long"
WHY_COMMAND = "Auto never runs commands by itself"

# The tools a reply may have used before a folder change that Auto answers: they bring in nothing
# but the person's own shared folders, or facts without free text. (A tool that isn't here, a new
# one too, counts as text from outside.)
QUIET_TOOLS = frozenset({
    "list_folder", "find_in_folder", "open_file", "write_file", "edit_file", "move_file", "delete_file",
    "run_python", "remember", "recall", "set_reminder", "list_reminders", "cancel_reminder",
    "update_checklist", "get_time", "convert_currency",
})

_LIMIT = re.compile(
    r"\b(?:do not|don['’]?t|never|without|stop|avoid|no)\s+(?:\w+\s+){0,3}?"
    r"(?:chang|edit|modif|writ|overwrit|touch|mov|renam|delet|remov|run|execut)\w*"
    r"|\b(?:ask|check with|confirm with|wait for)\s+me\b|\bread[- ]only\b|\bmy (?:approval|permission|ok)\b", re.I)
_MONEY = re.compile(
    r"(?<![a-z])(?:trad(?:e|es|ing|er)|broker(?:age)?|wallet|crypto|portfolio|withdraw(?:al)?|payment|payout|purchase|"
    r"checkout|live|paper|dry[_ -]?run|real[_ -]?money|leverage|stop[_ -]?loss|position|budget|"
    r"(?:max|min|limit|cap|risk)[_ -]?(?:\w+[_ -])*(?:usd|loss|order|spend|notional|dollars?|size|exposure))(?![a-z])",
    re.I)
_RUNNABLE = frozenset({
    ".exe", ".dll", ".com", ".scr", ".msi", ".msix", ".sys", ".bat", ".cmd", ".ps1", ".psm1", ".psd1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".hta", ".reg", ".lnk", ".url", ".jar", ".sh", ".bash", ".zsh", ".command",
    ".plist", ".service", ".desktop", ".pth", ".so", ".dylib", ".py", ".pyw", ".rb", ".pl", ".app", ".workflow",
    ".scpt", ".applescript", ".docm", ".xlsm", ".pptm", ".xlam", ".dotm"})
_INSTRUCTIONS = ("agents", "claude", "gemini", "copilot-instructions", "makefile", "dockerfile")


@dataclass(frozen=True)
class Verdict:
    allow: bool
    why: str = ""  # why the person is asked ("" when allowed)


YES = Verdict(True)


@dataclass
class Autopilot:
    """What the tools ask before they ask the person. ``mode()``: the setting, read each time, so
    that switching back to "ask" holds from the very next action on."""

    mode: Callable[[], str]
    clock: Callable[[], float] = time.monotonic
    _counts: dict[str, tuple[int, float]] = field(default_factory=dict)

    @property
    def on(self) -> bool:
        return self.mode() == "auto"

    def folder(self, *, run_id: str, tool: str, question: str, paths: Sequence[str], diff: str = "",
               said: Iterable[str] = (), earlier: Iterable[str] = ()) -> Verdict:
        """May this folder change go ahead by itself? ``paths``: as the person sees them
        ("Notes/a.txt"), one, or two for a move. ``said``: what the person wrote in the chat;
        ``earlier``: the tools the reply has used."""
        why = folder_problem(tool, question, paths, diff)
        if not why and any(name not in QUIET_TOOLS for name in earlier):
            why = WHY_OUTSIDE
        return self._verdict(run_id, why, said)

    def program(self, *, run_id: str, code: str, said: Iterable[str] = ()) -> Verdict:
        """May this program run by itself?"""
        return self._verdict(run_id, program_problem(code), said)

    def answered(self, run_id: str) -> None:
        """The person answered a question of this reply: they are watching, the count starts again."""
        self._counts.pop(run_id, None)

    def _verdict(self, run_id: str, why: str, said: Iterable[str]) -> Verdict:
        if not why and sets_limit(said):
            why = WHY_LIMIT
        count = self._counts.get(run_id, (0, 0.0))[0]
        if not why and count >= MAX_PER_REPLY:
            why = WHY_MANY
        if why:
            return Verdict(False, why)
        now = self.clock()
        self._counts = {run: kept for run, kept in self._counts.items() if now - kept[1] < KEEP_SECONDS}
        self._counts[run_id] = (count + 1, now)
        return YES


def sets_limit(said: Iterable[str]) -> bool:
    """Did the person set a limit in this chat? A false match costs one question more. (Of a long
    message, with a document pasted into it, only the beginning and the end are the person's words.)"""
    return any(_LIMIT.search(text if len(text) <= 4_000 else text[:2_000] + "\n" + text[-2_000:])
               for text in said if isinstance(text, str))


def folder_problem(tool: str, question: str, paths: Sequence[str], diff: str) -> str:
    """Why a folder change needs the person, "" when it doesn't."""
    if tool == "delete_file":
        return WHY_DELETE
    if tool not in ("write_file", "edit_file", "move_file"):
        return WHY_UNKNOWN
    if len(paths) != (2 if tool == "move_file" else 1):
        return WHY_PATHS
    split = []
    for path in paths:
        parts = [part for part in str(path).replace("\\", "/").split("/") if part]
        if len(parts) < 2 or ".." in parts:
            return WHY_PATHS
        for part in parts:
            low = part.lower().rstrip(". ")
            if part.startswith((".", "~")) or low == "startup" or low == "launchagents" or \
                    low.split(".")[0] in _INSTRUCTIONS or ":" in part:
                return WHY_HIDDEN
        name = parts[-1].lower().rstrip(". ")
        if any("." + piece in _RUNNABLE for piece in name.split(".")[1:]):
            return WHY_RUNNABLE
        if _MONEY.search(path):
            return WHY_MONEY
        split.append(parts)
    if tool == "move_file":
        if question.startswith("Move the folder "):
            return WHY_FOLDER
        return "" if split[0][0].lower() == split[1][0].lower() else WHY_ACROSS
    return _diff_problem(diff)


def _diff_problem(diff: str) -> str:
    lines = diff.split("\n")
    if len(lines) < 3 or not lines[0].startswith("--- ") or not lines[1].startswith("+++ "):
        return WHY_LONG
    added = removed = 0
    for line in lines[2:]:
        if line.startswith("…") or (len(line) >= 500 and line.endswith("…")):  # (cut: workfolders.unified_diff)
            return WHY_LONG
        if line[:1] not in ("+", "-"):
            continue
        if _MONEY.search(line):
            return WHY_MONEY
        if line[0] == "-":
            removed += 1
        elif line[1:].strip():
            added += 1
    return WHY_REMOVES if removed >= 20 and added * 4 < removed else ""


# ---------------------------------------------------------------------------
# Programs
# ---------------------------------------------------------------------------

MAX_PROGRAM_CHARS = 6_000
MAX_PROGRAM_LINES = 150
MODULES = frozenset({"math", "cmath", "statistics", "datetime", "random", "json", "re", "itertools", "collections",
                     "decimal", "fractions", "textwrap", "heapq", "bisect", "calendar"})
_BUILTINS = frozenset({
    "abs", "all", "any", "ascii", "bin", "bool", "bytearray", "bytes", "chr", "complex", "dict", "divmod",
    "enumerate", "filter", "float", "format", "frozenset", "hash", "hex", "int", "isinstance", "issubclass", "iter",
    "len", "list", "map", "max", "min", "next", "object", "oct", "ord", "pow", "print", "property", "range", "repr",
    "reversed", "round", "set", "slice", "sorted", "staticmethod", "classmethod", "str", "sum", "super", "tuple", "zip",
    "NotImplemented", "Ellipsis"})
# Attributes with the name of a module lead from a module that is allowed to one that isn't
# (``statistics.sys``). These few are ordinary methods and types.
_MODULE_NAMES = frozenset(getattr(sys, "stdlib_module_names", ())) - MODULES - {"copy", "time", "string", "select"}
_REACHING = re.compile(r"^(?:_.*|(?:gi|cr|ag|f|tb|co)_.*|mro|with_traceback|main|attrgetter|methodcaller|itemgetter|"
                       r"error_perm|different_locale)$")
_STRING_NAME = re.compile(r"__\w|\b(?:gi|cr|ag)_frame\b")


def _bad_builtin(name: str) -> bool:
    if name in _BUILTINS:
        return False
    found = getattr(builtins, name, None)
    if isinstance(found, type) and issubclass(found, BaseException):
        return False
    return found is not None or name in ("exit", "quit", "copyright", "credits", "license", "help")


def program_problem(code: str) -> str:
    """Why a program needs the person, "" for a plain calculation."""
    if len(code) > MAX_PROGRAM_CHARS or code.count("\n") >= MAX_PROGRAM_LINES:
        return WHY_PROGRAM_LONG
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return WHY_PROGRAM
    for node in ast.walk(tree):
        if not _plain(node):
            return WHY_PROGRAM
    return ""


def _plain(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return all(alias.name in MODULES for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        return node.level == 0 and node.module in MODULES and all(_plain_name(alias.name) for alias in node.names)
    if isinstance(node, ast.Name):
        # (an underscore alone is the usual name for a value nobody needs)
        return not node.id.strip("_") if set(node.id) == {"_"} else \
            not node.id.startswith("__") and not _bad_builtin(node.id)
    if isinstance(node, ast.Attribute):
        return _plain_name(node.attr)
    if isinstance(node, ast.MatchClass):  # ``case object(__class__=x)`` reads an attribute too
        return all(_plain_name(name) for name in node.kwd_attrs)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):  # ("{0.__class__}".format(x))
        return not _STRING_NAME.search(node.value)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return not node.name.startswith("__") or node.name in ("__init__", "__repr__", "__str__", "__eq__", "__lt__",
                                                               "__add__", "__hash__", "__len__", "__iter__")
    return True


def _plain_name(name: str) -> bool:
    return name != "*" and not _REACHING.match(name) and name not in _MODULE_NAMES
