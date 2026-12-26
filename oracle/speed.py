"""Speed modes of a model on this machine, and the comparison that measures them (Oracle 3.10).

They come from the native Windows app. A mode only adds options to the model's own llama.cpp
process; context, thinking, pictures and sampling stay as they are:

* Standard: nothing added.
* Eco: fewer processor threads, no busy waiting and less memory kept, so the machine stays cool.
* Fast and Turbo: llama.cpp guesses the next words from words that already stand in the chat
  (``ngram-simple``) and the model checks every guess. Text that repeats (code, edits, lists)
  comes faster; Turbo guesses sooner and longer, which can cost time in new prose.

What is faster differs per machine and model, so the comparison runs the same six short tasks
in every mode, in two rounds, and only calls a mode faster when it won in both.

Nothing here talks to llama.cpp: ``oracle.app`` loads the model and passes in what it measured.
"""

from __future__ import annotations

import os
import re
import statistics
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Optional

MODES = ("standard", "eco", "fast", "turbo")
STORED = MODES[1:]  # (ModelSettings.speed; absent = standard)
NAMES = {"standard": "Standard", "eco": "Eco", "fast": "Fast", "turbo": "Turbo"}
MAX_TOKENS = 96
ROUND = 3  # tasks in a round
MIN_GAIN = 0.05
HELP_SECONDS = 30.0

_GUIDE = ("A mountain observatory is hosting a public night. The doors open at six, and the last shuttle departs at "
          "ten. The telescope platform has a step-free route from the east entrance. Visitors can borrow binoculars "
          "and red lights at the desk. White lights disturb night vision. A cloud cover forecast is posted at noon. ")
_GARDEN = ("A community garden has two public entrances. The gate by Maple Street has a paved ramp. The riverside gate "
           "closes before sunset. Visitors can refill bottles at the greenhouse. Seeds are available on Saturdays. ")
WARM_UP = "Write a short description of a glass of water in the morning light."
# Two rounds of three: writing something new, changing a list (words repeat), and writing from a text.
TASKS = (
    _GUIDE + "Write a welcoming guide for first-time visitors in about 70 words. Return only the guide.",
    "Rewrite all six lines, changing 'closed' to 'open'. Keep the exact wording otherwise. Return only the lines.\n"
    + "\n".join(f"Platform {n} is closed for evening visits from six to ten." for n in range(1, 7)),
    _GUIDE + "Write about 70 words of instructions for the volunteer at the entrance. Return only the instructions.",
    _GARDEN + "Create a short welcome note in 70 words for gardeners visiting for the first time.",
    "Replace July with August throughout the following schedule. Keep every line.\n"
    + "\n".join(f"The July {n} rehearsal is at the west theater at noon." for n in range(1, 7)),
    _GARDEN + "Explain the rules to a school group in 70 words. Return only the explanation.",
)
OPTIONS: dict[str, Any] = {"temperature": 0, "seed": 42, "max_tokens": MAX_TOKENS, "cache_prompt": True,
                           "chat_template_kwargs": {"enable_thinking": False}}


def arguments(mode: Any, processors: Optional[int] = None) -> dict[str, str]:
    """The llama.cpp options of a mode (long names without dashes); {} for Standard or anything unknown."""
    if mode == "eco":
        cpus = processors or os.cpu_count() or 4
        return {"poll": "0", "threads": str(min(4, max(1, cpus // 4))), "threads-batch": str(min(4, max(1, cpus // 3))),
                "ubatch-size": "128", "cache-ram": "128"}
    if mode in ("fast", "turbo"):
        lookup, length = ("4", "12") if mode == "turbo" else ("8", "6")
        return {"spec-type": "ngram-simple", "spec-ngram-simple-size-n": lookup, "spec-ngram-simple-size-m": length,
                "spec-draft-n-max": length}
    return {}


_known: dict[tuple[str, float], frozenset[str]] = {}


def supported(server_path: str) -> frozenset[str]:
    """The modes this llama.cpp build has every option for. An option it doesn't know would keep
    it from starting at all, with every model. Blocking (it runs ``--help`` once per build)."""
    try:
        key = (server_path, os.path.getmtime(server_path))
    except OSError:
        return frozenset({"standard"})
    if key not in _known:
        command = [sys.executable, server_path] if server_path.lower().endswith(".py") else [server_path]
        try:
            done = subprocess.run([*command, "--help"], capture_output=True, timeout=HELP_SECONDS,  # noqa: S603
                                  stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            text = (done.stdout + done.stderr).decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            return frozenset({"standard"})  # (not remembered: it may only have been busy)
        words = set(re.findall(r"[\w-]+", text))
        _known[key] = frozenset(m for m in MODES if all(f"--{o}" in words for o in arguments(m))
                                and (m not in ("fast", "turbo") or "ngram-simple" in words))
    return _known[key]


@dataclass(frozen=True)
class Sample:
    """One task: its tokens, the seconds until the first text and until the end."""

    tokens: int
    first: float
    total: float

    @property
    def rate(self) -> float:
        return self.tokens / self.total

    @property
    def valid(self) -> bool:
        return self.tokens > 0 and 0 < self.first <= self.total


def row(mode: str, samples: Sequence[Sample], standard: Optional[Sequence[Sample]] = None) -> dict[str, Any]:
    """What the comparison shows for a mode. ``faster``: it qualifies against ``standard``, the
    same tasks in Standard: at least 5 % more in the middle of both rounds and overall, without
    making the whole answer or the first word noticeably later."""
    if len(samples) != len(TASKS) or not all(s.valid for s in samples):
        raise ValueError("a mode needs every task")
    rate, first, total = (statistics.median(x) for x in
                          ([s.rate for s in samples], [s.first for s in samples], [s.total for s in samples]))
    out: dict[str, Any] = {"mode": mode, "tokensPerSecond": round(rate, 1), "firstMs": round(first * 1000),
                           "gain": 0, "faster": False}
    if standard is not None:
        base = row("standard", standard)
        gains = [s.rate / b.rate - 1 for s, b in zip(samples, standard, strict=True)]
        lowest = min(statistics.median(gains[:ROUND]), statistics.median(gains[ROUND:]))
        base_rate = statistics.median(s.rate for s in standard)
        out["gain"] = round((rate / base_rate - 1) * 100)
        out["faster"] = (lowest >= MIN_GAIN and rate >= base_rate * (1 + MIN_GAIN)
                         and total <= statistics.median(s.total for s in standard) * 1.05
                         and first * 1000 <= base["firstMs"] * 1.25 + 75)
    return out


def fastest(rows: Sequence[dict[str, Any]]) -> str:
    """The mode to recommend: the quickest that qualified, else Standard."""
    good = [r for r in rows if r.get("faster")]
    return max(good, key=lambda r: r["tokensPerSecond"])["mode"] if good else "standard"
