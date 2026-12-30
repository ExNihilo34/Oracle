"""Sharing the work between machines (Oracle 3.5, docs/dev/CLUSTER.md).

When a reply is about to start and the machine of the chat's model is already writing another
reply, a free machine can write it instead. Which one is decided here, from plain facts the app
gathers (``Machine``): how many replies or requests each machine is working on right now, and
which models it has loaded.

The setting ``shareWork``:

* ``"off"``: every reply uses the chat's model, as before 3.5.
* ``"same"`` (the default): only another machine's copy of *the same model* (the same name in
  llama.cpp's list, e.g. both machines downloaded ``ggml-org/gemma-4-12b-GGUF:Q4_K_M``). The
  answer is just as good, only sooner.
* ``"any"``: also a different model that is loaded on a free machine, the same model first,
  then the biggest. The reply says which model wrote it.

Only models that are loaded already are used: Oracle never loads a model on another machine
for this (that could take minutes and push out a model the person over there is using), and
never makes a reply wait for a machine. A machine counts as free when nothing at all is
running there. Nothing here talks to the network: ``pick`` is a pure function.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Optional

MODES = ("off", "same", "any")
DEFAULT_MODE = "same"


@dataclass(frozen=True)
class Loaded:
    """A model that is loaded on a machine, under the id this machine uses for it."""

    model_id: str  # e.g. "gemma-4-12b" (this machine's) or "gemma-4-12b@a1b2c3d4e5f6" (another's)
    name: str = ""
    base: str = ""  # the model's id on its own machine (engines.split_id(model_id)[0])
    size: int = 0  # bytes of the model file, 0 when not known
    context: int = 0  # tokens one request gets there now, 0 when not known


@dataclass(frozen=True)
class Machine:
    """One machine as the dispatcher sees it. ``key``: "" for this machine, else the 12 hex
    characters of its id (engines.machine_key). ``busy``: replies or requests running there now
    (any number above 0 means busy). ``known``: False when its state couldn't be read just now
    (then it is never picked)."""

    key: str
    name: str
    busy: int = 0
    loaded: Sequence[Loaded] = field(default_factory=tuple)
    known: bool = True


@dataclass(frozen=True)
class Choice:
    model_id: str
    name: str
    machine: str  # the machine's name
    key: str  # its key ("" = this machine)
    same: bool  # the same model as the chat's (False: another model, mode "any")


def same_model(a: str, b: str) -> bool:
    """Two machines' ids name the same model (case doesn't matter; the quantization does)."""
    return bool(a) and a.strip().lower() == b.strip().lower()


def pick(model_id: str, base: str, own_key: str, machines: Sequence[Machine], mode: str, *,
         usable: Optional[Callable[[str], bool]] = None) -> Optional[Choice]:
    """Where a reply with the chat's model ``model_id`` (``base``: its id on its own machine,
    ``own_key``: that machine's key) should be written, or None to keep the chat's model.

    None when: sharing is off; the chat's machine is free (or isn't in ``machines``: nothing is
    known about it, so nothing is moved); or no other machine is free with a model that fits.
    ``usable(model_id)``: False for a model this reply can't use (e.g. it can't read the
    pictures of the newest message)."""
    if mode not in ("same", "any"):
        return None
    own = next((m for m in machines if m.key == own_key), None)
    if own is None or not own.known or own.busy <= 0:
        return None
    best: Optional[tuple[tuple, Choice]] = None
    for m in machines:
        if m.key == own_key or not m.known or m.busy > 0:
            continue
        for lm in m.loaded:
            if not lm.model_id or lm.model_id == model_id:
                continue
            same = same_model(lm.base or lm.model_id, base)
            if not same and mode != "any":
                continue
            if usable is not None and not usable(lm.model_id):
                continue
            rank = (0 if same else 1, -max(0, lm.size), (lm.name or lm.model_id).lower(), m.name.lower())
            choice = Choice(model_id=lm.model_id, name=lm.name or lm.base or lm.model_id, machine=m.name,
                            key=m.key, same=same)
            if best is None or rank < best[0]:
                best = (rank, choice)
    return best[1] if best is not None else None


def notice(choice: Choice, own_name: str, chat_model_name: str) -> str:
    """The line the reply shows when another machine wrote it. (The name of another machine's
    model ends with that machine: "Gemma · Mac mini". The line names both machines itself.)"""
    chat_model_name = chat_model_name.removesuffix(f" · {own_name}")
    if choice.same:
        return f"{own_name} was busy, so {choice.machine} wrote this reply with its copy of {chat_model_name}."
    return (f"{own_name} was busy, so {choice.machine} wrote this reply with "
            f"{choice.name.removesuffix(f' · {choice.machine}')} "
            f"(Share the work: any free machine).")


# ---------------------------------------------------------------------------
# Requests from agents (Oracle 3.13): other programs on the /v1 API
# ---------------------------------------------------------------------------

AGENT_MODES = ("same", "any", "off")
AGENT_DEFAULT = "same"
AGENT_HERE = "pc"  # stands for programs on this computer that use no API key
_AGENT_ID = re.compile(r"^(?:pc|[0-9a-f]{8,64})$")
MAX_AGENTS = 200
REPLY_TOKENS = 1024  # room kept for an answer whose length the request doesn't say


def clean_agent_modes(value: object) -> Optional[dict[str, str]]:
    """The setting agentModes as it is stored, or None when it can't be one: which models may answer
    an agent (its API key's device id, or ``AGENT_HERE``) on another machine: "same", "any" or "off"
    (it never leaves this machine). Those with the default aren't kept."""
    if not isinstance(value, dict) or len(value) > MAX_AGENTS:
        return None
    if not all(isinstance(k, str) and _AGENT_ID.match(k) and v in AGENT_MODES for k, v in value.items()):
        return None
    return {k: v for k, v in value.items() if v != AGENT_DEFAULT}


def request_needs(body: Mapping[str, Any]) -> tuple[int, bool]:
    """(about how many tokens a chat request needs, whether it has pictures or other media). The
    count is a guess on the high side: 3 characters a token, and the answer it asks for."""
    chars, media = 0, False
    stack: list[Any] = [body.get("messages"), body.get("tools")]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            if x.startswith("data:"):
                media = True  # (a file's own characters aren't text)
            else:
                chars += len(x)
        elif isinstance(x, dict):
            kind = x.get("type")
            media = media or (isinstance(kind, str) and any(w in kind for w in ("image", "audio", "video")))
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    asked = next((v for v in (body.get("max_completion_tokens"), body.get("max_tokens"))
                  if isinstance(v, int) and not isinstance(v, bool) and v > 0), REPLY_TOKENS)
    return chars // 3 + asked, media


def pick_for_agent(model_id: str, machines: Sequence[Machine], mode: str, *, failed: bool, need: int = 0,
                   usable: Optional[Callable[[str], bool]] = None) -> Optional[Choice]:
    """Which other machine answers an agent's request for this machine's model ``model_id``, or None.

    ``failed`` False: only when this machine is busy, and only a machine that is free. True: this
    machine's llama.cpp doesn't answer, so a busy machine will do too (the least busy one first).
    ``need``: tokens the request needs; a model known to give a request fewer isn't used."""
    if mode not in ("same", "any"):
        return None
    own = next((m for m in machines if m.key == ""), None)
    if not failed and (own is None or own.busy <= 0):
        return None
    best: Optional[tuple[tuple, Choice]] = None
    for m in machines:
        if m.key == "" or not m.known or (m.busy > 0 and not failed):
            continue
        for lm in m.loaded:
            same = same_model(lm.base or lm.model_id, model_id)
            if not lm.model_id or (not same and mode != "any"):
                continue
            if (lm.context and need > lm.context) or (usable is not None and not usable(lm.model_id)):
                continue
            rank = (0 if same else 1, m.busy, -max(0, lm.size), (lm.name or lm.model_id).lower(), m.name.lower())
            if best is None or rank < best[0]:
                best = (rank, Choice(model_id=lm.model_id, name=lm.name or lm.base or lm.model_id,
                                     machine=m.name, key=m.key, same=same))
    return best[1] if best is not None else None


@dataclass
class AgentRoute:
    """Where the gateway sends an agent's request instead of this machine's llama-server."""

    base_url: str
    api_key: str
    model: str  # the model's id over there
    machine: str
    done: Callable[[bool], None]  # call once: did that machine answer?
