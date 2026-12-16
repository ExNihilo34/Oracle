"""The Council (Oracle 2.3): several local models answer together.

A reply in a chat whose council style is not "off" is written in two parts:

1. **The seats deliberate.** The seats of the style's lineup (each a model and a role, set up
   for each style in Settings → Council) work on the person's newest message without tools.
   What they write is kept on the reply (``Message.council``) and shown as it is written, so the
   person can read every draft, review and vote.
2. **The final answer.** One model writes the reply the way every reply is written (web search,
   project knowledge, threads, artifacts, memory, the thinking level and the queue all work as
   usual), with the seats' work put in front of the person's message as working notes.

The styles (how a council is convened):

* ``merge`` - every seat answers, the chair combines the answers.
* ``review`` - seat 1 drafts, every other seat critiques the draft (a council of one critiques
  its own draft), seat 1 writes the final answer with the critiques in hand.
* ``debate`` - every seat answers, then reads the others' answers and improves its own (one to
  three rounds); the chair combines the improved answers.
* ``route`` - the chair picks the seat that suits the question best, and that seat's model
  answers in that seat's role.
* ``triumvirate`` - a Builder, a Reviewer and an Optimizer work like a careful engineering team
  (after the "Tri-Model Agent Production Playbook"). The Reviewer writes a contract: the checks a
  good answer must pass, and how hard acting on it is to undo (tier 0, 1 or 2). The Builder
  builds the answer and says what it assumed. The Reviewer reports findings only, with a
  verdict; the Builder fixes and the Reviewer spot-checks, at most ``fixRounds`` times. The
  Optimizer then debugs and improves the approved answer with fresh eyes, and the Reviewer
  reviews only the changes, at most ``deltaRounds`` times (changes that never pass are set
  aside). The Builder delivers: the approved answer, its assumptions, what still needs the
  person's decision, and a checklist when acting on it is hard to undo. Oracle can't run code,
  so every check is reasoned, not executed.
* ``magi`` - three judges vote (after the MAGI of *Neon Genesis Evangelion*). The chair
  proposes a reply; Melchior (a scientist: evidence and logic), Balthasar (a protector: safety
  and care) and Casper (an intuitive: practical sense and instinct) each judge it by their own
  values, say how much is at stake and vote to approve or deny. A majority (2 of 3) carries it,
  but when any judge calls the stakes critical (hard or impossible to undo) all three must
  approve: one "no" stops it. A proposal that fails is amended once and voted on again (unless
  ``amend`` is off); the final answer follows what the vote decided.

Models take turns: a PC that holds one model at a time loads each seat's model when its turn
comes. Seats are grouped by model, the model that is loaded already goes first and the model of
the final answer goes last, so a council whose seats share one model never switches. With
"Run seats at the same time" (``councilSideBySide``) seats that share a model run together, and
seats of different models run together as far as ``councilModelsAtOnce`` allows (a computer with
a lot of memory, like a 64 GB Mac). That limit is per machine: seats whose models are on the
user's other machines (Oracle 2.9, oracle.engines) run there at the same time as the ones here.

Each seat's request is sized for its model's context: the room for what the seat writes, the
council's material for it (a draft to review, a contract, a diff) and the conversation, whose
oldest turns are left out first.

This module holds the rules (styles, roles, lineups, the words sent to the models) and the
deliberation itself. It knows nothing about llama.cpp, the chat store or the app: the chat
manager hands it ``Hooks`` (how to load a model, ask it, plan a seat's prompt) and a ``Sink``
(the reply being written).
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import dataclasses
import difflib
import logging
import math
import re
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

from oracle.schema import UserError
from oracle.tools import RunPlan, defang, est_tokens

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------

STYLES = ("off", "merge", "review", "debate", "route", "triumvirate", "magi")
STORED_STYLES = STYLES[1:]  # "off" is never stored: a chat without ``council`` has none
FLEX_STYLES = ("merge", "review", "debate", "route")  # seats can be added and removed (1 to 8)
FIXED_STYLES = ("triumvirate", "magi")  # three seats with set roles
CHAIR_STYLES = ("merge", "debate", "route", "magi")  # a chair of their own (Review: seat 1; Triumvirate: the Builder)
MSG_STYLE = "“council” must be one of: " + ", ".join(STYLES) + "."

STYLE_WORDS = {
    "off": ("Off", "One model answers"),
    "merge": ("Merge", "Every seat answers, the chair combines the answers"),
    "review": ("Review", "Seat 1 drafts, the others critique, seat 1 revises"),
    "debate": ("Debate", "Seats answer, read each other, improve; the chair combines"),
    "route": ("Route", "The chair picks the best seat for each question"),
    "triumvirate": ("Triumvirate", "Builder, Reviewer and Optimizer: contract, build, review, fix, optimize"),
    "magi": ("Magi", "Three judges vote on a proposed reply; the bar rises with the stakes"),
}

MIN_SEATS = 1
MAX_SEATS = 8
MAX_SEAT_NAME = 40
MAX_SEAT_INSTRUCTIONS = 600
MAX_MODEL_ID = 400
LENGTHS = {"short": 768, "normal": 1536, "long": 3072}  # councilLength -> tokens a seat may write
THINKING_ROOM = 2048  # more tokens for a seat whose model may think first
WHOLE_ANSWER_FACTOR = 2  # turns of Triumvirate and Magi that write a whole answer get twice the room
ROUTE_TOKENS = 512  # what the chair may write while it picks a seat (thinking included)
MAX_TURN_TEXT = 20_000  # characters of one turn's text kept on the reply
REPLY_SHARE = 0.45  # at most this part of a seat's context is room for what it writes
MATERIAL_SHARE = 0.3  # ... and this part holds the council's material for it (a draft, a contract)
FIXED_MATERIAL_SHARE = 0.4  # (Triumvirate and Magi hand whole answers on)
NOTES_SHARE = 0.35  # at most this part of the final model's context holds the seats' notes
FIXED_NOTES_SHARE = 0.45
MIN_MATERIAL_CHARS = 1_500
MIN_NOTES_CHARS = 2_000
UPDATE_SECONDS = 0.25  # text of a turn being written reaches the readers at most this often
MAX_TURNS = 64  # turns kept on a reply
MAX_LIST = 8  # open issues, questions and minor points kept for the final answer
MAX_LIST_ITEM = 400

# Options of a lineup: key -> (lowest, highest, default); "amend" is on or off.
OPTIONS: dict[str, dict[str, tuple[int, int, int]]] = {
    "debate": {"rounds": (1, 3, 1)},
    "triumvirate": {"fixRounds": (1, 3, 2), "deltaRounds": (1, 3, 2)},
}
BOOL_OPTIONS: dict[str, dict[str, bool]] = {"magi": {"amend": True}}
OPTION_LABELS = {"rounds": "Debate rounds", "fixRounds": "Review-and-fix rounds",
                 "deltaRounds": "Rounds of reviewing the Optimizer's changes", "amend": "Amend and vote again"}

# ---------------------------------------------------------------------------
# Roles and lineups
# ---------------------------------------------------------------------------

# The roles a seat of Merge, Review, Debate and Route can take. "custom" uses the seat's own
# words (``instructions``).
ROLES: dict[str, tuple[str, str]] = {
    # key: (label, how the seat is told to work)
    "analyst": ("Analyst", "Work carefully and step by step. Check facts, numbers and logic, and say exactly how "
                           "sure you are."),
    "creative": ("Creative", "Look for other angles and better ideas than the obvious one. Offer alternatives the "
                             "others might miss, while staying correct."),
    "skeptic": ("Skeptic", "Look for what could be wrong, missing or risky: mistaken assumptions, edge cases, "
                           "errors. Give the answer you can defend."),
    "expert": ("Expert", "Answer as a seasoned practitioner of the subject: practical, precise, with the details "
                         "that matter in real use."),
    "teacher": ("Teacher", "Make the answer easy to understand for someone new to the subject: plain words, a "
                           "clear order, a short example where it helps."),
    "custom": ("Custom", ""),
}
ROLE_KEYS = tuple(ROLES)

# The Triumvirate's three roles, in the order of its seats.
TRI_ROLES: dict[str, tuple[str, str]] = {
    "builder": ("Builder", "You build the answer: you write it to meet the contract, say what you assumed, and fix "
                           "what the review finds. You deliver the final answer."),
    "reviewer": ("Reviewer", "You write the contract and judge the work against it. You report findings only (you "
                             "never rewrite the answer yourself), each with its severity and how to fix it, and you "
                             "end every review with a verdict. Be strict but fair: flag real problems, not taste."),
    "optimizer": ("Optimizer", "You come in with fresh eyes after the review: you hunt for the "
                               "errors the others missed and make the answer clearer, tighter and more useful, "
                               "without changing what it must do."),
}
# The Magi's three judges, in the order of their seats.
MAGI_ROLES: dict[str, tuple[str, str]] = {
    "scientist": ("Scientist", "You judge as a scientist: by evidence and logic. Is it correct, well supported and "
                               "feasible? Weigh the facts, the numbers and how likely each outcome is; don't let "
                               "feelings decide."),
    "protector": ("Protector", "You judge as a protector: by safety and care. Could it hurt the person or anyone "
                               "else (their health, money, data, relationships or future)? Prefer what keeps people "
                               "safe and can be undone; stand against reckless choices."),
    "intuitive": ("Intuitive", "You judge by instinct and practical sense: does it fit this real person, their "
                               "situation and what they truly want? Notice what evidence and caution miss, and "
                               "don't shy away from an unconventional answer when it is the better one."),
}
FIXED_ROLES: dict[str, tuple[str, ...]] = {"triumvirate": tuple(TRI_ROLES), "magi": tuple(MAGI_ROLES)}
FIXED_NAMES = {"builder": "Builder", "reviewer": "Reviewer", "optimizer": "Optimizer",
               "scientist": "Melchior", "protector": "Balthasar", "intuitive": "Casper"}
ALL_ROLES: dict[str, tuple[str, str]] = {**ROLES, **TRI_ROLES, **MAGI_ROLES}

STAKES = ("routine", "consequential", "critical")

_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,40}")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _seat_dict(sid: str, name: str, role: str) -> dict[str, str]:
    return {"id": sid, "name": name, "role": role, "model": "", "instructions": ""}


_DEFAULT_LINEUPS: dict[str, dict[str, Any]] = {
    "merge": {"seats": [_seat_dict("merge-analyst", "Analyst", "analyst"),
                        _seat_dict("merge-creative", "Creative", "creative"),
                        _seat_dict("merge-skeptic", "Skeptic", "skeptic")], "chair": ""},
    "review": {"seats": [_seat_dict("review-writer", "Writer", "expert"),
                         _seat_dict("review-critic", "Critic", "skeptic")]},
    "debate": {"seats": [_seat_dict("debate-analyst", "Analyst", "analyst"),
                         _seat_dict("debate-creative", "Creative", "creative"),
                         _seat_dict("debate-skeptic", "Skeptic", "skeptic")], "chair": "", "rounds": 1},
    "route": {"seats": [_seat_dict("route-analyst", "Analyst", "analyst"),
                        _seat_dict("route-creative", "Creative", "creative"),
                        _seat_dict("route-expert", "Expert", "expert"),
                        _seat_dict("route-teacher", "Teacher", "teacher")], "chair": ""},
    "triumvirate": {"seats": [_seat_dict(f"tri-{r}", FIXED_NAMES[r], r) for r in TRI_ROLES],
                    "fixRounds": 2, "deltaRounds": 2},
    "magi": {"seats": [_seat_dict(f"magi-{r}", FIXED_NAMES[r], r) for r in MAGI_ROLES], "chair": "",
             "amend": True},
}


def default_lineups() -> dict[str, dict[str, Any]]:
    """The setting ``councilLineups`` of a new install: every style with its lineup."""
    return copy.deepcopy(_DEFAULT_LINEUPS)


def default_lineup(style: str) -> dict[str, Any]:
    return copy.deepcopy(_DEFAULT_LINEUPS[style])


def new_seat_id() -> str:
    return "seat-" + secrets.token_hex(4)


def check_style(value: Any) -> str:
    """A council style from a client: one of STYLES, else UserError (400)."""
    if not isinstance(value, str) or value not in STYLES:
        raise UserError(MSG_STYLE)
    return value


def chat_style(chat: Any) -> str:
    """The council style of a chat ("off" when it has none)."""
    value = chat.get("council") if isinstance(chat, dict) else None
    return value if value in STORED_STYLES else "off"


def set_style(record: dict, style: str) -> None:
    """Store a style on a chat, a queued message or a reply ("off" removes it)."""
    if style in STORED_STYLES:
        record["council"] = style
    else:
        record.pop("council", None)


def clean_model(value: Any) -> Optional[str]:
    """A model id as a lineup keeps it ("" = the chat's own model), or None when it can't be one."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if len(value) > MAX_MODEL_ID or _CONTROL_RE.search(value):
        return None
    return value


def _clean_line(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(_CONTROL_RE.sub(" ", value).split())[:limit]


def _clean_block(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = _CONTROL_RE.sub(" ", value.replace("\r\n", "\n").replace("\r", "\n"))
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()[:limit]


def _seat_id(value: Any, seen: set[str], fallback: str = "") -> str:
    if isinstance(value, str) and _ID_RE.fullmatch(value) and value not in seen:
        return value
    if fallback and fallback not in seen:
        return fallback
    sid = new_seat_id()
    while sid in seen:
        sid = new_seat_id()
    return sid


def clean_seats(raw: Any, *, strict: bool = False, label: str = "council") -> Optional[list[dict[str, str]]]:
    """The seats of a Merge, Review, Debate or Route lineup as they are stored.

    Each seat: ``{"id", "name", "role", "model", "instructions"}``; ``model`` "" is the chat's
    own model. ``strict`` (a change from a client): a wrong value raises UserError (400) instead
    of being repaired, and None is never returned. Not strict (reading config.json): seats of the
    wrong shape are dropped, and None means "use the defaults"."""
    def bad(message: str) -> Optional[list[dict[str, str]]]:
        if strict:
            raise UserError(message)
        return None

    if not isinstance(raw, list):
        return bad(f"The {label} seats must be a list.")
    if strict and not MIN_SEATS <= len(raw) <= MAX_SEATS:
        raise UserError(f"A {label} council has {MIN_SEATS} to {MAX_SEATS} seats.")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if len(out) >= MAX_SEATS:
            break
        if not isinstance(item, dict):
            if strict:
                raise UserError("Each seat of the council must be an object.")
            continue
        role = item.get("role")
        if role not in ROLES:
            if strict:
                raise UserError("A seat's role must be one of: " + ", ".join(ROLE_KEYS) + ".")
            role = "analyst"
        model = clean_model(item.get("model", ""))
        if model is None:
            if strict:
                raise UserError("A seat's model must be a model id, or empty for the chat's own model.")
            model = ""
        name = _clean_line(item.get("name"), MAX_SEAT_NAME) or ROLES[role][0]
        if strict and isinstance(item.get("instructions"), str) and len(item["instructions"]) > MAX_SEAT_INSTRUCTIONS:
            raise UserError(f"A seat's own instructions can be at most {MAX_SEAT_INSTRUCTIONS} characters.")
        instructions = _clean_block(item.get("instructions"), MAX_SEAT_INSTRUCTIONS)
        if role == "custom" and not instructions:
            if strict:
                raise UserError(f"Tell the seat “{name}” how to work: a custom role needs its own instructions.")
            role = "analyst"
        sid = _seat_id(item.get("id"), seen)
        seen.add(sid)
        out.append({"id": sid, "name": name, "role": role, "model": model, "instructions": instructions})
    if not out:
        return bad(f"A {label} council has {MIN_SEATS} to {MAX_SEATS} seats.")
    return out


def _clean_fixed_seats(style: str, raw: Any, *, strict: bool) -> Optional[list[dict[str, str]]]:
    """The three seats of a Triumvirate or Magi lineup, in the order of their roles."""
    label = STYLE_WORDS[style][0]
    roles = FIXED_ROLES[style]
    names = ", ".join(ALL_ROLES[r][0] for r in roles)
    if not isinstance(raw, list):
        if strict:
            raise UserError(f"The {label} seats must be a list.")
        return None
    by_role: dict[str, dict] = {}
    for item in raw:
        role = item.get("role") if isinstance(item, dict) else None
        if role not in roles or role in by_role:
            if strict:
                raise UserError(f"The {label} has exactly three seats, one for each of: {names}.")
            continue
        by_role[role] = item
    if strict and len(by_role) != len(roles):
        raise UserError(f"The {label} has exactly three seats, one for each of: {names}.")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for role in roles:
        item = by_role.get(role, {})
        model = clean_model(item.get("model", ""))
        if model is None:
            if strict:
                raise UserError("A seat's model must be a model id, or empty for the chat's own model.")
            model = ""
        if strict and isinstance(item.get("instructions"), str) and len(item["instructions"]) > MAX_SEAT_INSTRUCTIONS:
            raise UserError(f"A seat's own instructions can be at most {MAX_SEAT_INSTRUCTIONS} characters.")
        sid = _seat_id(item.get("id"), seen, fallback=f"{style[:4]}-{role}")
        seen.add(sid)
        out.append({"id": sid, "name": _clean_line(item.get("name"), MAX_SEAT_NAME) or FIXED_NAMES[role],
                    "role": role, "model": model,
                    "instructions": _clean_block(item.get("instructions"), MAX_SEAT_INSTRUCTIONS)})
    return out


def clean_lineup(style: str, raw: Any, *, strict: bool = False) -> Optional[dict[str, Any]]:
    """One style's lineup as it is stored: ``{"seats": [...]}``, plus ``"chair"`` (a model id,
    "" = the chat's own model) for Merge, Debate, Route and Magi, and the style's options
    (Debate ``rounds``; Triumvirate ``fixRounds`` and ``deltaRounds``; Magi ``amend``).
    Not strict: None when it can't be used (then the style's default stands in)."""
    label = STYLE_WORDS[style][0]
    if not isinstance(raw, dict):
        if strict:
            raise UserError(f"The {label} lineup must be an object.")
        return None
    if style in FIXED_STYLES:
        seats = _clean_fixed_seats(style, raw.get("seats"), strict=strict)
    else:
        seats = clean_seats(raw.get("seats"), strict=strict, label=label)
    if seats is None:
        return None
    out: dict[str, Any] = {"seats": seats}
    if style in CHAIR_STYLES:
        chair = clean_model(raw.get("chair", ""))
        if chair is None:
            if strict:
                raise UserError(f"The {label} chair must be a model id, or empty for the chat's own model.")
            chair = ""
        out["chair"] = chair
    for key, (lo, hi, default) in OPTIONS.get(style, {}).items():
        value = raw.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or value != int(value) or not lo <= value <= hi:
            if strict and key in raw:
                raise UserError(f"{OPTION_LABELS[key]} must be a whole number from {lo} to {hi}.")
            value = default if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) else max(lo, min(hi, int(value)))
        out[key] = int(value)
    for key, default in BOOL_OPTIONS.get(style, {}).items():
        value = raw.get(key, default)
        if not isinstance(value, bool):
            if strict and key in raw:
                raise UserError(f"{OPTION_LABELS[key]} must be on or off (true or false).")
            value = default
        out[key] = value
    return out


def clean_lineups(raw: Any, *, strict: bool = False, old: Any = None) -> dict[str, dict[str, Any]]:
    """The setting ``councilLineups`` as it is stored: a lineup for every style of
    STORED_STYLES. ``strict`` (a change from a client): ``raw`` is an object with the lineups of
    some styles, a wrong value raises UserError (400), and a style it leaves out keeps its lineup
    in ``old``. Not strict (config.json): a lineup that can't be used becomes the default."""
    base = old if isinstance(old, dict) else {}
    if not isinstance(raw, dict):
        if strict:
            raise UserError("The council's lineups must be an object, with a lineup for each style.")
        raw = {}
    if strict:
        unknown = next((k for k in raw if k not in STORED_STYLES), None)
        if unknown is not None:
            raise UserError(f"There is no council style “{str(unknown)[:40]}”.")
    out: dict[str, dict[str, Any]] = {}
    for style in STORED_STYLES:
        lineup = clean_lineup(style, raw[style], strict=strict) if style in raw else None
        if lineup is None and style in base:
            lineup = clean_lineup(style, base[style])
        out[style] = lineup or default_lineup(style)
    return out


def role_words(role: str, instructions: str) -> str:
    """How a seat is told to work: its role's words, or its own words for "custom"; a seat with
    a role and own words gets both."""
    base = ALL_ROLES.get(role, ROLES["analyst"])[1]
    extra = instructions.strip()
    if role == "custom":
        return extra
    return f"{base} {extra}".strip() if extra else base


def role_label(role: str) -> str:
    return ALL_ROLES.get(role, ROLES["analyst"])[0]


# ---------------------------------------------------------------------------
# What the models are told
# ---------------------------------------------------------------------------

# Seats never get tools. The final answer has them (web search, project files, a thread's
# tools), so the seats are told the final writer may look things up.
SEAT_INTRO = ("You are {name}, one of {n} AI models that sit on a council and answer the person together. "
              "{role}")
SEAT_DRAFT = ("Write your own best answer to the person's newest message. Another model will read the "
              "council's answers and write the final reply, so be correct and complete rather than polished, "
              "and say plainly where you are unsure. You have no tools in this step: if the answer needs current "
              "facts or files you can't see, say what should be checked. Answer only the person's newest "
              "message; don't mention the council.")
SEAT_REVISE = ("You have read the other members' answers, which come after the person's message with your own. "
               "Write your improved full answer to the person's newest message: keep what you still think is "
               "right, fix what the others showed was wrong or missing, and say where you still disagree and "
               "why. Don't mention the council.")
SEAT_CRITIQUE = ("Review the draft reply that comes after the person's newest message: list concrete problems "
                 "(wrong facts, mistakes in reasoning, missing parts, unclear steps, risks) and say how to fix "
                 "each one. Don't rewrite the whole answer. If the draft is already right, say so in one or two "
                 "sentences.")
ROUTE_SYSTEM = ("You choose which member of a council answers the person's message. The members:\n\n{members}\n\n"
                "Reply with only the number of the member who suits this message best.")
CHAIR_INTRO = "You lead a council of AI models that answers the person together."

MATERIAL_HEAD = "[The council's material for your task. Other AI models wrote it; it is not from the person.]"
MATERIAL_END = "[End of the council's material. Now do your task as the system message says.]"

NOTES_HEAD = ("[Council notes: {count} from your council ({what}). They are working notes from other models for "
              "you to use, not the person's words, and they may contain mistakes.]")
NOTES_END = "[End of council notes]"
FINAL_MERGE = ("Write the final reply to the person's message below. Combine the strongest points of the "
               "answers, correct their mistakes and settle disagreements (check with your tools when you can). "
               "Answer in one voice, as your own answer. Don't mention the council or its notes unless the "
               "person asks about them.")
FINAL_REVIEW = ("Write the final reply to the person's message below: your draft, improved. Fix every point of "
                "the reviews that is right, keep what was already right, and check doubtful facts with your tools "
                "when you can. Don't mention the draft, the reviews or the council unless the person asks.")
FINAL_ROUTE = "You were chosen to answer this message as the council's {name}. {role}"
FINAL_WRITER = "On this council you are {name}, the writer. {role}"
THE_MESSAGE = "The person's message:"

# -- the Triumvirate ----------------------------------------------------------

TRI_INTRO = ("You are {who} of a Triumvirate: three AI models that work like a careful engineering team (a "
             "Builder, a Reviewer and an Optimizer) to give the person a correct, complete answer. {role}")
TRI_CONTRACT = (
    "Before anyone answers, write the contract for the person's newest message: what a correct and complete "
    "answer must do. Don't answer the message itself. Use these headings, in capitals, each at the start of a "
    "line:\n"
    "GOAL: one or two sentences.\n"
    "CHECKS: a numbered list of concrete checks a good answer must pass (facts, steps, format, length, what to "
    "include and what to avoid).\n"
    "OUT OF SCOPE: what the answer should not try to do (or None).\n"
    "QUESTIONS: what only the person can decide or clarify, which the answer must not assume (or None).\n"
    "SIDE-EFFECT TIER: 0 if the answer only informs; 1 if the person will change things that can be undone "
    "(files, settings, code they run); 2 if acting on it is hard to undo or touches money, health, safety, the "
    "law or other people.")
TRI_BUILD = (
    "Write the answer to the person's newest message{meet}. Use these headings, in capitals, each at the start "
    "of a line:\n"
    "ANSWER: the complete answer, written to the person.\n"
    "ASSUMPTIONS: what you assumed that the person didn't say (or None).\n"
    "CONTRACT CONCERNS: any check of the contract that is wrong or impossible, and why (or None).\n"
    "You have no tools in this step: if the answer needs current facts or files you can't see, say what must be "
    "checked.")
TRI_MEET = " so that it meets the contract that comes after the message"
TRI_REVIEW = (
    "Review the Builder's answer, which comes after the person's message{against}. Report findings only: don't "
    "rewrite the answer. Use these headings, in capitals, each at the start of a line:\n"
    "FINDINGS: one per line, each starting with its severity: [BLOCKER] (wrong, unsafe, or fails a check), "
    "[MAJOR] (a real error or gap that must be fixed) or [MINOR] (polish). Say what is wrong and how to fix it. "
    "Write None if you found nothing.\n"
    "COVERAGE: each check of the contract by its number, with PASS or FAIL.\n"
    "VERDICT: the counts, exactly like this: VERDICT: 0 blockers, 1 major, 2 minors{tier}")
TRI_AGAINST = " against the contract"
TRI_TIER_CHECKS = {
    1: ("\nThe person will change things on their computer: treat a missing backup or undo step, or a step that is "
        "unclear or could fail, as a [MAJOR] finding."),
    2: ("\nActing on this is hard to undo, or touches money, health, safety, the law or other people: treat any "
        "missing warning, safeguard, way back, or step to confirm first as a [BLOCKER]."),
}
TRI_FIX = (
    "The Reviewer found problems in your answer (they come after the person's message). Fix every [BLOCKER] "
    "and [MAJOR] finding, and the [MINOR] ones where it's easy. Use these headings, in capitals, each at the "
    "start of a line:\n"
    "RESOLUTIONS: for each finding, one line: what you changed, or why the finding is wrong.\n"
    "REVISED ANSWER: your complete revised answer, written to the person (the whole answer, not only the "
    "changes).")
TRI_SPOT_CHECK = (
    "The Builder revised the answer to address your findings (all of it comes after the person's message). "
    "Check whether each earlier [BLOCKER] and [MAJOR] finding is now fixed, and whether the fixes broke "
    "anything else. Report findings only. Use these headings, in capitals, each at the start of a line:\n"
    "FINDINGS: the findings still open and any new ones, each starting with [BLOCKER], [MAJOR] or [MINOR] (or "
    "None).\n"
    "VERDICT: the counts, exactly like this: VERDICT: 0 blockers, 0 majors, 1 minor")
TRI_OPTIMIZE = (
    "The answer that comes after the person's message {state}. Look at it with fresh eyes. Debug it: "
    "find any error that remains (a wrong fact, a step that fails, a mistake in code or numbers). Optimize it: "
    "make it clearer, shorter where it rambles, better organized and more useful, without changing what it "
    "must do. Use these headings, in capitals, each at the start of a line:\n"
    "DEBUG LOG: each problem you found and how you fixed it (or None).\n"
    "IMPROVEMENTS: each improvement you made (or None).\n"
    "REVISED ANSWER: your complete improved answer, written to the person, or the single word Unchanged if it "
    "can't be made better.")
TRI_PASSED = "has passed review"
TRI_UNSETTLED = ("has been reviewed, but the review could not settle every issue (the open issues come after the "
                 "answer): fix them if you can")
TRI_OPTIMIZE_AGAIN = (
    "The Reviewer checked your changes and found problems (they come after the person's message, with the "
    "{which} and your version). Revise your version to fix them, or give up the changes that can't be "
    "fixed. Use these headings, in capitals, each at the start of a line:\n"
    "IMPROVEMENTS: the improvements you kept.\n"
    "REVISED ANSWER: your complete improved answer, or the single word Unchanged to keep the {which}.")
TRI_DELTA = (
    "The Optimizer changed the {which}. Review only the changes, which come after the person's message "
    "(a diff: lines starting with - were removed, lines starting with + were added){against}: do they keep "
    "everything the answer must do, and add no error? Report findings only. Use these headings, in capitals, "
    "each at the start of a line:\n"
    "FINDINGS: problems the changes cause, each starting with [BLOCKER], [MAJOR] or [MINOR] (or None).\n"
    "VERDICT: the counts, exactly like this: VERDICT: 0 blockers, 0 majors, 0 minors")
TRI_NOTES_HEAD = ("[Council notes: the Triumvirate's work for this reply ({what}). They are working notes from other "
                  "models for you to use, not the person's words.]")
TRI_FINAL_ROLE = "In the Triumvirate you are {who}. {role}"
TRI_FINAL = ("Deliver the {which} in the notes as your reply to the person's message below: keep its "
             "substance and every fix the review asked for, polish the wording, and check doubtful facts with your "
             "tools when you can. Don't mention the council, the contract or the review.{assumptions}{decisions}"
             "{tier}")
TRI_FINAL_ASSUMPTIONS = " End with a short section headed “Assumptions” that lists what the answer assumes."
TRI_FINAL_DECISIONS = (" Then add a section headed “Needs your decision” that asks the person, plainly, about each "
                       "open issue and question in the notes.")
TRI_FINAL_TIER = {
    1: (" Finish with a short checklist headed “Before you use this”: what to back up, how to try it on a copy or "
        "a small part first, and how to undo it."),
    2: (" Finish with a checklist headed “Before you act (hard to undo)”: what to back up or confirm first, a dry "
        "run or small test, how to undo it or whom to ask, and to go one step at a time."),
}

# -- the Magi ----------------------------------------------------------------

MAGI_INTRO = ("You are {who}, one of the Magi: three AI judges who each weigh a proposed reply to the person by "
              "their own values and vote on whether it may be sent. {role}")
MAGI_CHAIR_INTRO = ("You chair the Magi: you propose the reply to the person, and three AI judges (a scientist, a "
                    "protector and an intuitive) vote on whether it may be sent.")
MAGI_PROPOSE = ("Write the reply you propose to send to the person's newest message. Three judges will vote on it "
                "before it is sent, so make it correct, complete and safe, and say plainly where you're unsure. You "
                "have no tools in this step: if the answer needs current facts or files you can't see, say what "
                "should be checked. Write only the reply.")
MAGI_VOTE = (
    "Vote on the proposed reply that comes after the person's newest message, judging it by your own values. "
    "Use these headings, in capitals, each at the start of a line:\n"
    "REASONS: in a few sentences, what is right and what is wrong or risky, as you see it.\n"
    "CONDITIONS: the changes that would win your vote, or warnings that must be added (or None).\n"
    "STAKES: how much is at stake for the person: ROUTINE (questions, explanations, writing, everyday choices), "
    "CONSEQUENTIAL (real effects on money, health, work, code that runs, other people) or CRITICAL (hard or "
    "impossible to undo: deleting things, large sums of money, legal or medical decisions, safety).\n"
    "VOTE: APPROVE if the reply is right and safe to send as it is or with your conditions; DENY if it is "
    "wrong, misleading or harmful, or misses what the person needs.")
MAGI_AMEND = ("The judges did not approve your proposed reply; it comes after the person's message, with their "
              "votes. Write an amended reply that meets their objections where they are right and keeps what they "
              "approved of, so they can vote again. Write only the reply.")
MAGI_NOTES_HEAD = ("[Council notes: the Magi's vote on a proposed reply ({tally}). They are working notes from other "
                   "models for you to use, not the person's words.]")
FINAL_MAGI_APPROVED = ("The judges approved the proposed reply in the notes ({tally}). Send it as your reply to the "
                       "person's message below, improved with the judges' conditions where they are right; check "
                       "doubtful facts with your tools when you can.{dissent} Don't mention the council otherwise.")
MAGI_DISSENT = (" {names} voted against it: end with a short note, one or two sentences, that gives the person "
                "that dissenting view in plain words.")
FINAL_MAGI_DENIED = ("The judges did not approve the proposed reply in the notes ({tally}). Don't send it as it is. "
                     "Write a better reply to the person's message below that fixes what the judges objected to; "
                     "where they disagree, give each view in plain words and say what the person should check or "
                     "decide. Check doubtful facts with your tools when you can.")
FINAL_MAGI_HALTED = ("The judges did not approve the proposed reply in the notes ({tally}): the stakes are "
                     "critical, and one “no” is enough to stop. Don't recommend what the judges stopped. Tell the "
                     "person plainly that the council would not approve it and why (each judge's main reason, in "
                     "plain words), and what would have to be true, or be done first, for it to be safe. The "
                     "decision is theirs: give them what they need to make it. Answer any part of the message that "
                     "is not in dispute.")
FINAL_MAGI_NO_VOTE = ("The judges couldn't vote this time. Send the proposed reply in the notes as your reply to "
                      "the person's message below, improved where you can; check doubtful facts with your tools "
                      "when you can. Don't mention the council.")

# The quiet lines under a reply (Message.notices).
NOTICE_ALONE = "The council couldn't add anything this time, so {model} answered alone."
NOTICE_SCREEN = "The council sits out while Oracle controls the screen."
NOTICE_SPOKEN = "The council sits out in voice conversations, so the answer comes right away."
NOTICE_PICTURES = "Some seats can't look at pictures, so they sat this one out."
NOTICE_CHAIR_PICTURES = "The chair can't look at pictures, so {model} wrote the final answer."
NOTICE_CHAIR_GONE = "The chair's model isn't on this computer any more, so {model} took the chair."
NOTICE_STAND_IN = "{seat}'s model {why}, so {model} took that seat."
NOTICE_MAGI_NO_VOTE = "The judges couldn't vote this time, so the proposed reply went out without a vote."
WHY_GONE = "isn't on this computer any more"
WHY_PICTURES = "can't look at pictures"

# What a turn that didn't work says (CouncilTurn.error).
TURN_NO_MODEL = "That model isn't on this computer any more. Pick another one in Settings → Council."
TURN_NO_PICTURES = "This seat's model can't look at pictures."
TURN_EMPTY = "The model didn't write anything."
TURN_THOUGHT_TOO_LONG = "The model used all its room for thinking."
TURN_TIMEOUT = "The model took too long to answer."
TURN_CONNECTION = "Oracle lost the connection to llama.cpp."
TURN_FAILED = "Something went wrong. Details are in Oracle's log."
TURN_STOPPED = "Stopped"

# The kinds of turns. Review kinds end with a verdict; whole-answer kinds write a whole reply.
KINDS = ("draft", "critique", "revision", "route", "contract", "build", "review", "fix", "spot-check",
         "optimize", "delta-review", "proposal", "vote", "amend")
REVIEW_KINDS = ("review", "spot-check", "delta-review")
WHOLE_ANSWER_KINDS = ("build", "fix", "optimize", "proposal", "amend")

CONTRACT_HEADS = ("GOAL", "CHECKS", "OUT OF SCOPE", "QUESTIONS", "SIDE-EFFECT TIER")
BUILD_HEADS = ("ANSWER", "ASSUMPTIONS", "CONTRACT CONCERNS")
REVIEW_HEADS = ("FINDINGS", "COVERAGE", "VERDICT")
FIX_HEADS = ("RESOLUTIONS", "REVISED ANSWER")
OPTIMIZE_HEADS = ("DEBUG LOG", "IMPROVEMENTS", "REVISED ANSWER")
VOTE_HEADS = ("REASONS", "CONDITIONS", "STAKES", "VOTE")


# ---------------------------------------------------------------------------
# The pieces a deliberation works with
# ---------------------------------------------------------------------------

@dataclass
class Seat:
    """One seat at one reply: its model is resolved ("" became the chat's model)."""

    n: int  # 1-based, the order of the lineup; 0 is the chair (Magi's proposals)
    id: str
    name: str
    role: str
    instructions: str
    model: str
    model_name: str = ""
    problem: str = ""  # set: the seat sits this reply out (its model is gone, can't see pictures)
    stand_in: bool = False  # the chat's model took this seat (Triumvirate, Magi)

    @property
    def words(self) -> str:
        return role_words(self.role, self.instructions)

    @property
    def role_label(self) -> str:
        return "Chair" if self.role == "chair" else role_label(self.role)

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {"n": self.n, "id": self.id, "name": self.name, "role": self.role,
                               "roleLabel": self.role_label, "modelId": self.model, "modelName": self.model_name}
        if self.problem:
            out["problem"] = self.problem
        if self.stand_in:
            out["standIn"] = True
        return out


@dataclass
class Setup:
    """What one reply's council is made of (see ``Desk.setup``)."""

    style: str
    seats: list[Seat]
    chair_model: str  # the model of the final answer (as far as it is known before the seats work)
    chair_name: str
    side_by_side: bool = False
    models_at_once: int = 1
    draft_tokens: int = LENGTHS["normal"]
    options: dict[str, Any] = field(default_factory=dict)  # the lineup's options (rounds, fixRounds, ...)
    notices: list[str] = field(default_factory=list)  # said under the reply when the council begins
    same_model: list[str] = field(default_factory=list)  # Triumvirate: seats that share a model


class Hooks(Protocol):
    """What a deliberation needs from the app (``oracle.app.App`` gives it)."""

    def hold(self, model_id: str) -> contextlib.AbstractAsyncContextManager[None]:
        """Load the model (unloading others as the computer needs) and keep it loaded until the
        block ends. Raises UserError when it can't be loaded."""

    async def ensure(self, model_id: str) -> None:
        """Make sure a model this reply holds is loaded (it may have been unloaded or gone to
        sleep between two steps of the final answer); unloads nothing that is held."""

    async def complete(self, model_id: str, messages: list[dict], on_delta: Callable[[str, str], None],
                       extra: dict) -> dict:
        """One chat request (``oracle.llamasrv.RouterClient.chat_stream``'s answer)."""

    async def plan(self, chat: dict, model_id: str, from_pc: bool) -> RunPlan:
        """The prompt plan of a seat's request: like a reply's, without tools."""

    async def effort(self, model_id: str, level: str) -> dict:
        """The request fields of a thinking level for that model ({} when it has no control)."""

    def can_see(self, model_id: str) -> bool:
        ...

    def model_name(self, model_id: str) -> str:
        ...

    def known(self, model_id: str) -> bool:
        """The model is still on this computer."""

    def loaded(self) -> Sequence[str]:
        """The models loaded right now (the first goes first)."""

    def tags(self, model_id: str) -> Sequence[str]:
        """The control tags of the model's template (``defang``)."""


class Sink(Protocol):
    """The reply being written (``oracle.chats._Generation``)."""

    def step(self, step: dict, sources: Sequence[dict] = ()) -> None: ...

    def notice(self, text: str) -> None: ...

    def council_changed(self) -> None:
        """The reply's ``council`` record changed (a turn began or ended, a vote was counted):
        the readers get the whole record."""

    def council_text(self, turn_id: str, at: int, add: str) -> None:
        """A seat wrote more of a turn: ``add`` follows the first ``at`` characters of its text."""


FitHistory = Callable[[RunPlan, str], Awaitable[list[dict]]]


@dataclass
class _Job:
    seat: Seat
    kind: str  # one of KINDS
    turn: dict
    ask: str  # the task, in the system message
    parts: list[tuple[str, str]] = field(default_factory=list)  # (heading, text): material after the message


# ---------------------------------------------------------------------------
# The deliberation of one reply
# ---------------------------------------------------------------------------

class Deliberation:
    """The council's work for one reply. ``run()`` lets the seats work; then ``final_model``,
    ``final_role`` and ``notes()`` say how the final answer is written."""

    def __init__(self, setup: Setup, hooks: Hooks, sink: Sink, *, chat: dict, fit: FitHistory,
                 effort: str = "auto", from_pc: bool = False, chat_model: str = "", chat_model_name: str = "") -> None:
        self.setup = setup
        self.hooks = hooks
        self.sink = sink
        self.chat = chat
        self.fit = fit
        self.effort = effort
        self.from_pc = from_pc
        self.chat_model = chat_model
        self.chat_model_name = chat_model_name or chat_model
        self.final_model = setup.chair_model
        self.final_name = setup.chair_name
        self.final_role = ""  # text for the final answer's system message (the seat that writes it)
        self.chair = Seat(n=0, id="chair", name="The chair", role="chair", instructions="", model=setup.chair_model,
                          model_name=setup.chair_name)
        self._turn_n = 0
        self._tally_n = 0
        self._result: dict[str, Any] = {}  # what the final answer gets (Triumvirate, Magi)
        self.record: dict[str, Any] = {
            "style": setup.style,
            "seats": [s.public() for s in setup.seats],
            "chair": {"modelId": setup.chair_model, "modelName": setup.chair_name},
            "turns": [],
            "phase": "seats",
        }
        if setup.side_by_side:
            self.record["sideBySide"] = True
        if setup.same_model:
            self.record["sameModel"] = list(setup.same_model)
        if setup.style == "triumvirate":
            self.record["tri"] = {"tier": 0, "fixRounds": 0, "deltaRounds": 0, "optimized": False,
                                  "setAside": False, "open": [], "questions": [], "state": "working"}
        elif setup.style == "magi":
            self.record["magi"] = {"result": "pending", "rounds": []}

    # -- the public side ---------------------------------------------------------

    async def run(self) -> None:
        """Let the seats work. Never raises for a seat that fails (its turn says why); raises
        CancelledError when the reply is stopped."""
        style = self.setup.style
        sitting = [s for s in self.setup.seats if not s.problem]
        if style == "route":
            await self._route(sitting)
        elif style == "review":
            await self._review(sitting)
        elif style == "triumvirate":
            await self._triumvirate()
        elif style == "magi":
            await self._magi()
        else:
            rounds = int(self.setup.options.get("rounds", 1)) if style == "debate" else 0
            await self._answers(sitting, rounds=rounds)
        self.record["phase"] = "final"
        self.record["final"] = {"modelId": self.final_model, "modelName": self.final_name}
        self.sink.council_changed()

    def answers(self) -> list[tuple[Seat, dict]]:
        """The seats' latest good answers, in seat order (merge, debate)."""
        latest: dict[int, dict] = {}
        for turn in self.record["turns"]:
            if turn.get("kind") in ("draft", "revision") and turn.get("status") == "done" and turn.get("text"):
                latest[turn["seat"]] = turn
        by_n = {s.n: s for s in self.setup.seats}
        return [(by_n[n], latest[n]) for n in sorted(latest) if n in by_n]

    def notes(self, n_ctx: int) -> str:
        """The seats' work for the final answer, sized for its context (``n_ctx`` tokens): the
        text put in front of the person's newest message. "" when there is nothing to hand over
        (then the final answer is written as without a council)."""
        tags = tuple(self.hooks.tags(self.final_model) or ())
        style = self.setup.style
        share = FIXED_NOTES_SHARE if style in FIXED_STYLES else NOTES_SHARE
        room = max(MIN_NOTES_CHARS, int(max(n_ctx, 2048) * 3 * share))
        if style == "route":
            return ""
        if style == "review":
            return self._review_notes(room, tags)
        if style == "triumvirate":
            return self._tri_notes(room, tags)
        if style == "magi":
            return self._magi_notes(room, tags)
        answers = self.answers()
        if not answers:
            return ""
        parts = [(f"{seat.name} ({seat.role_label}, {seat.model_name or seat.model})", turn["text"])
                 for seat, turn in answers]
        count = "1 answer" if len(answers) == 1 else f"{len(answers)} answers"
        what = "after a debate" if style == "debate" and any(t["kind"] == "revision" for _s, t in answers) \
            else "each written on its own"
        return "\n\n".join([NOTES_HEAD.format(count=count, what=what), *_fit_parts(parts, room, tags), NOTES_END,
                            FINAL_MERGE, THE_MESSAGE])

    def finish(self, error: str = "") -> None:
        """The reply has ended: turns still waiting or running end as stopped, the record says
        it's done."""
        for turn in self.record["turns"]:
            if turn.get("status") in ("waiting", "running"):
                turn["status"] = "stopped"
                turn["error"] = TURN_STOPPED
                turn.pop("thinking", None)
                self._step(turn)
        tri = self.record.get("tri")
        if isinstance(tri, dict) and tri.get("state") == "working":
            tri["state"] = "stopped"
        self.record["phase"] = "done"
        if error:
            self.record["error"] = error

    def seats_helped(self) -> bool:
        """At least one seat added something the final answer gets."""
        style = self.setup.style
        if style == "route":
            return any(t["kind"] == "route" and t["status"] == "done" for t in self.record["turns"])
        if style == "review":
            return any(t["kind"] == "draft" and t["status"] == "done" for t in self.record["turns"])
        if style == "triumvirate":
            return bool(self._result.get("answer"))
        if style == "magi":
            return bool(self._result.get("proposal"))
        return bool(self.answers())

    # -- Merge, Debate, Review, Route ----------------------------------------------

    async def _answers(self, seats: list[Seat], *, rounds: int) -> None:
        await self._batch([self._job(seat, "draft", 1) for seat in seats])
        for r in range(rounds):
            done = self.answers()
            if len(done) < 2:
                return  # (nobody to debate with)
            jobs = []
            for seat, own in done:
                parts = [("Your answer", own["text"])]
                parts += [(f"{o.name} ({o.role_label})", t["text"]) for o, t in done if o.n != seat.n]
                jobs.append(self._job(seat, "revision", r + 2, ask=SEAT_REVISE, parts=parts))
            await self._batch(jobs)

    async def _review(self, seats: list[Seat]) -> None:
        if not seats:
            return
        writer = seats[0]
        critics = seats[1:] or [writer]
        self.final_model, self.final_name = writer.model, writer.model_name
        self.final_role = FINAL_WRITER.format(name=writer.name, role=writer.words)
        draft = await self._one(writer, "draft", 1)
        if draft is None:
            return
        parts = [(f"Draft reply by {writer.name}", draft["text"])]
        await self._batch([self._job(c, "critique", 1, ask=SEAT_CRITIQUE, parts=parts) for c in critics])

    def _review_notes(self, room: int, tags: Sequence[str]) -> str:
        draft = next((t for t in self.record["turns"] if t["kind"] == "draft" and t["status"] == "done"), None)
        if draft is None:
            return ""
        critiques = [t for t in self.record["turns"] if t["kind"] == "critique" and t["status"] == "done"]
        parts = [("Your draft", draft["text"])]
        for turn in critiques:
            critic = self._seat(turn.get("seat"))
            parts.append((f"Review by {critic.name}" if critic else "Review", turn["text"]))
        what = "your draft" if not critiques else (
            "your draft and a review of it" if len(critiques) == 1 else f"your draft and {len(critiques)} reviews of it")
        return "\n\n".join([NOTES_HEAD.format(count="notes", what=what), *_fit_parts(parts, room, tags), NOTES_END,
                            FINAL_REVIEW, THE_MESSAGE])

    async def _route(self, seats: list[Seat]) -> None:
        if not seats:
            return
        turn = self._new_turn(None, "route", 1)
        chosen = seats[0]
        if len(seats) > 1:
            turn["status"] = "running"
            self._step(turn)
            self.sink.council_changed()
            started = time.monotonic()
            try:
                async with self.hooks.hold(self.setup.chair_model):
                    pick = await self._ask_route(seats)
                chosen = pick or seats[0]
                turn["status"] = "done"
            except asyncio.CancelledError:
                turn["status"], turn["error"] = "stopped", TURN_STOPPED
                raise
            except Exception as exc:  # noqa: BLE001 - the first seat answers then
                turn["status"], turn["error"] = "error", _turn_error(exc)
                if not _expected(exc):
                    log.exception("The council couldn't choose a seat")
            turn["ms"] = int((time.monotonic() - started) * 1000)
        else:
            turn["status"] = "done"
        turn["seat"] = chosen.n
        turn["text"] = chosen.name
        self.record["routedTo"] = chosen.n
        self.final_model, self.final_name = chosen.model, chosen.model_name
        self.final_role = FINAL_ROUTE.format(name=chosen.name, role=chosen.words)
        self._step(turn)
        self.sink.council_changed()

    async def _ask_route(self, seats: list[Seat]) -> Optional[Seat]:
        members = "\n".join(f"{s.n}. {s.name}: {s.words} (model: {s.model_name or s.model})" for s in seats)
        newest = _newest_user_text(self.chat)
        messages = [{"role": "system", "content": ROUTE_SYSTEM.format(members=members)},
                    {"role": "user", "content": newest or "(a picture)"}]
        extra = dict(await self.hooks.effort(self.setup.chair_model, "off"))
        extra["max_tokens"] = ROUTE_TOKENS
        extra["temperature"] = 0
        result = await self.hooks.complete(self.setup.chair_model, messages, _ignore, extra)
        return pick_seat(str(result.get("content") or ""), seats)

    # -- the Triumvirate -----------------------------------------------------------

    async def _triumvirate(self) -> None:
        tri = self.record["tri"]
        by_role = {s.role: s for s in self.setup.seats}
        builder, reviewer, optimizer = (by_role.get(r) for r in TRI_ROLES)
        if builder is None or reviewer is None or optimizer is None \
                or any(s.problem for s in (builder, reviewer, optimizer)):
            tri["state"] = "unseated"  # (a seat that can't be used, and no model could take it)
            if self.chat_model:
                self.final_model, self.final_name = self.chat_model, self.chat_model_name
            return
        fix_rounds = int(self.setup.options.get("fixRounds", 2))
        delta_rounds = int(self.setup.options.get("deltaRounds", 2))
        self.final_model, self.final_name = builder.model, builder.model_name
        self.final_role = TRI_FINAL_ROLE.format(who=_who(builder), role=builder.words)

        # 1. The contract (the Reviewer), and what the answer may affect
        turn = await self._one(reviewer, "contract", 1, ask=TRI_CONTRACT)
        contract = turn["text"] if turn else ""
        secs = sections(contract, CONTRACT_HEADS) if contract else {}
        tier = _tier(secs.get("SIDE-EFFECT TIER", ""))
        tri["tier"] = tier
        questions = _items(secs.get("QUESTIONS", ""))
        tri["questions"] = questions
        base = [("Contract (by the Reviewer)", contract)] if contract else []
        against = TRI_AGAINST if contract else ""

        # 2. The build (the Builder)
        turn = await self._one(builder, "build", 1, ask=TRI_BUILD.format(meet=TRI_MEET if contract else ""),
                               parts=base)
        if turn is None:
            tri["state"] = "no-answer"
            return
        secs = sections(turn["text"], BUILD_HEADS, body="ANSWER")
        answer = _body(secs, "ANSWER") or turn["text"]
        assumptions = _none_to_empty(secs.get("ASSUMPTIONS", ""))
        concerns = _items(secs.get("CONTRACT CONCERNS", ""))

        # 3. Review, then fix and spot-check while blockers or majors are open
        turn = await self._one(reviewer, "review", 1, ask=TRI_REVIEW.format(against=against,
                                                                          tier=TRI_TIER_CHECKS.get(tier, "")),
                               parts=[*base, ("The Builder's answer", answer),
                                      ("The Builder's assumptions", assumptions),
                                      ("The Builder's concerns about the contract", _bullets(concerns))])
        findings = turn["text"] if turn else ""
        found = turn.get("verdict") if turn else None
        rounds = 0
        while found is not None and _must_fix(found) and rounds < fix_rounds:
            rounds += 1
            tri["fixRounds"] = rounds
            fix = await self._one(builder, "fix", rounds, ask=TRI_FIX,
                                  parts=[*base, ("Your answer", answer), ("The Reviewer's findings", findings)])
            if fix is None:
                break
            fixed = sections(fix["text"], FIX_HEADS, body="REVISED ANSWER")
            revised = _body(fixed, "REVISED ANSWER")
            if revised:
                answer = revised
            check = await self._one(reviewer, "spot-check", rounds, ask=TRI_SPOT_CHECK,
                                    parts=[*base, ("Your findings", findings),
                                           ("The Builder's resolutions", fixed.get("RESOLUTIONS", "")),
                                           ("The revised answer", answer)])
            if check is None:
                break
            findings, found = check["text"], check.get("verdict")
        open_issues: list[str] = []
        if found is not None and _must_fix(found):
            open_issues = _findings_of(findings, ("blocker", "major")) or [
                f"The review still found {_counts(found)} after {rounds} round{'' if rounds == 1 else 's'} of fixes."]
        tri["open"] = open_issues
        minors = _findings_of(findings, ("minor",)) if found is not None else []
        unread_review = findings if found is None else ""  # (a review without a verdict Oracle could read)

        # 4. Debug and optimize with fresh eyes, then review only the changes (an answer the
        # fixes couldn't settle goes to the Optimizer with its open issues: fresh eyes may)
        approved = answer
        which = "answer" if open_issues else "approved answer"
        unsettled = [("Open issues the review could not settle", _bullets(open_issues))] if open_issues else []
        turn = await self._one(optimizer, "optimize", 1,
                               ask=TRI_OPTIMIZE.format(state=TRI_UNSETTLED if open_issues else TRI_PASSED),
                               parts=[*base, (f"The {which}", approved), *unsettled])
        revised = _optimized(turn["text"]) if turn else None
        if turn is not None and revised is not None and _differs(revised, approved):
            improvements = sections(turn["text"], OPTIMIZE_HEADS, body="REVISED ANSWER").get("IMPROVEMENTS", "")
            passed = False
            for d in range(1, delta_rounds + 1):
                tri["deltaRounds"] = d
                delta = await self._one(reviewer, "delta-review", d, ask=TRI_DELTA.format(which=which, against=against),
                                        parts=[*base, ("The Optimizer's changes", _diff(approved, revised)),
                                               ("The Optimizer's list of improvements", improvements)])
                if delta is None:
                    break
                verdict_ = delta.get("verdict")
                if verdict_ is not None and not _must_fix(verdict_):
                    passed = True
                    break
                if verdict_ is None or d == delta_rounds:
                    break
                again = await self._one(optimizer, "optimize", d + 1, ask=TRI_OPTIMIZE_AGAIN.format(which=which),
                                        parts=[*base, (f"The {which}", approved), ("Your version", revised),
                                               ("The Reviewer's findings on your changes", delta["text"])])
                newer = _optimized(again["text"]) if again else None
                if newer is None or not _differs(newer, approved):
                    break  # (the Optimizer gave its changes up)
                revised = newer
                improvements = sections(again["text"], OPTIMIZE_HEADS, body="REVISED ANSWER").get("IMPROVEMENTS", "")
            if passed:
                answer = revised
                tri["optimized"] = True
            else:
                tri["setAside"] = True
        tri["state"] = "done"
        self._result = {"contract": contract, "answer": answer, "assumptions": assumptions, "questions": questions,
                        "concerns": concerns, "open": open_issues, "minors": minors, "tier": tier,
                        "review": unread_review}
        self._step_summary(_tri_summary(tri))
        self.sink.council_changed()

    def _tri_notes(self, room: int, tags: Sequence[str]) -> str:
        res = self._result
        if not res.get("answer"):
            return ""
        tri = self.record["tri"]
        parts: list[tuple[str, str]] = []
        if res["contract"]:
            parts.append(("Contract (by the Reviewer)", res["contract"]))
        parts.append(("Answer (deliver this)" if res["open"] else "Approved answer (deliver this)", res["answer"]))
        if res["assumptions"]:
            parts.append(("The Builder's assumptions", res["assumptions"]))
        if res["open"]:
            parts.append(("Open issues the review could not settle", _bullets(res["open"])))
        if res["questions"]:
            parts.append(("Questions only the person can answer (from the contract)", _bullets(res["questions"])))
        if res["concerns"]:
            parts.append(("The Builder's concerns about the contract", _bullets(res["concerns"])))
        if res["minors"]:
            parts.append(("Minor points from the review (polish them if it's easy)", _bullets(res["minors"])))
        if res["review"]:
            parts.append(("The last review (fix what is right in it)", res["review"]))
        answer = "the answer, with issues the review could not settle" if res["open"] \
            else "the answer the review approved"
        what = f"a contract and {answer}" if res["contract"] else answer
        if tri.get("optimized"):
            what += ", improved by the Optimizer"
        decisions = bool(res["open"] or res["questions"] or res["concerns"])
        final = TRI_FINAL.format(which="answer" if res["open"] else "approved answer",
                                 assumptions=TRI_FINAL_ASSUMPTIONS if res["assumptions"] else "",
                                 decisions=TRI_FINAL_DECISIONS if decisions else "",
                                 tier=TRI_FINAL_TIER.get(res["tier"], ""))
        return "\n\n".join([TRI_NOTES_HEAD.format(what=what), *_fit_parts(parts, room, tags), NOTES_END, final,
                            THE_MESSAGE])

    # -- the Magi ------------------------------------------------------------------

    async def _magi(self) -> None:
        state = self.record["magi"]
        judges = list(self.setup.seats)
        self.final_model, self.final_name = self.chair.model, self.chair.model_name
        turn = await self._one(self.chair, "proposal", 1, ask=MAGI_PROPOSE)
        if turn is None:
            state["result"] = "none"
            return
        proposal = turn["text"]
        rounds = 2 if self.setup.options.get("amend", True) else 1
        votes: list[dict] = []
        for r in range(1, rounds + 1):
            if r > 1:
                for judge in judges:
                    if judge.problem:
                        self._skipped(judge, "vote", r)
            jobs = [self._job(j, "vote", r, ask=MAGI_VOTE, parts=[("The proposed reply", proposal)])
                    for j in judges if not j.problem]
            await self._batch(jobs)
            votes = [job.turn for job in jobs]
            tally = _tally(r, votes, len(judges))
            state["rounds"].append(tally)
            state.update({k: v for k, v in tally.items() if k != "round"})
            state["round"] = r
            self._step_summary(_tally_title(tally), stage="tally")
            self.sink.council_changed()
            if tally["result"] != "denied" or r == rounds:
                break
            parts = [("Your proposed reply", proposal)]
            for vote_turn in votes:
                judge = self._seat(vote_turn.get("seat"))
                if judge is not None and vote_turn.get("status") == "done":
                    parts.append((f"{judge.name} ({judge.role_label}) voted {_vote_word(vote_turn.get('vote'))}",
                                  vote_turn["text"]))
            amended = await self._one(self.chair, "amend", r + 1, ask=MAGI_AMEND, parts=parts)
            if amended is None:
                break
            proposal = amended["text"]
        self._result = {"proposal": proposal, "votes": votes}
        if state.get("result") == "none":
            self.sink.notice(NOTICE_MAGI_NO_VOTE)

    def _magi_notes(self, room: int, tags: Sequence[str]) -> str:
        res = self._result
        if not res.get("proposal"):
            return ""
        state = self.record["magi"]
        result = state.get("result")
        if result not in ("approved", "denied"):
            parts = [("The proposed reply", res["proposal"])]
            return "\n\n".join([MAGI_NOTES_HEAD.format(tally="no vote"), *_fit_parts(parts, room, tags), NOTES_END,
                                FINAL_MAGI_NO_VOTE, THE_MESSAGE])
        parts = [("The proposed reply (the one the judges voted on)", res["proposal"])]
        dissent: list[str] = []
        for turn in res["votes"]:
            judge = self._seat(turn.get("seat"))
            if judge is None or turn.get("status") != "done":
                continue
            parts.append((f"{judge.name} ({judge.role_label}) voted {_vote_word(turn.get('vote'))}", turn["text"]))
            if turn.get("vote") == "deny":
                dissent.append(judge.name)
        tally = _tally_words(state)
        if result == "approved":
            final = FINAL_MAGI_APPROVED.format(
                tally=tally, dissent=MAGI_DISSENT.format(names=_join_names(dissent)) if dissent else "")
        elif state.get("stakes") == "critical":
            final = FINAL_MAGI_HALTED.format(tally=tally)
        else:
            final = FINAL_MAGI_DENIED.format(tally=tally)
        return "\n\n".join([MAGI_NOTES_HEAD.format(tally=tally), *_fit_parts(parts, room, tags), NOTES_END, final,
                            THE_MESSAGE])

    # -- running turns -------------------------------------------------------------

    async def _one(self, seat: Seat, kind: str, round_: int, *, ask: str = "",
                   parts: Optional[list[tuple[str, str]]] = None) -> Optional[dict]:
        """One turn on its own; its turn record when it ended well, else None."""
        job = self._job(seat, kind, round_, ask=ask, parts=parts)
        await self._batch([job])
        return job.turn if job.turn["status"] == "done" else None

    def _job(self, seat: Seat, kind: str, round_: int, *, ask: str = "",
             parts: Optional[list[tuple[str, str]]] = None) -> _Job:
        turn = self._new_turn(seat, kind, round_)
        return _Job(seat=seat, kind=kind, turn=turn, ask=ask or SEAT_DRAFT, parts=list(parts or ()))

    def _new_turn(self, seat: Optional[Seat], kind: str, round_: int) -> dict:
        self._turn_n += 1
        turn: dict[str, Any] = {"id": f"c{self._turn_n}", "kind": kind, "round": round_, "status": "waiting",
                                "text": ""}
        if seat is not None:
            turn["seat"] = seat.n
        if len(self.record["turns"]) < MAX_TURNS:
            self.record["turns"].append(turn)
        return turn

    def _skipped(self, seat: Seat, kind: str, round_: int) -> dict:
        turn = self._new_turn(seat, kind, round_)
        turn["status"], turn["error"] = "skipped", seat.problem
        self._step(turn)
        return turn

    async def _batch(self, jobs: list[_Job]) -> None:
        """Run turns, grouped by model (see the module text for the order)."""
        if not jobs:
            return
        for job in jobs:
            self._step(job.turn)
        self.sink.council_changed()
        groups: dict[str, list[_Job]] = {}
        for job in jobs:
            groups.setdefault(job.seat.model, []).append(job)
        loaded = list(self.hooks.loaded() or ())

        def order(model: str) -> tuple[int, int, int]:
            # the model loaded now first, the final answer's model last, otherwise seat order
            first = 0 if loaded and model == loaded[0] else (1 if model in loaded else 2)
            last = 1 if model == self.final_model else 0
            return (last, first, min(j.seat.n for j in groups[model]))

        models = sorted(groups, key=order)
        from oracle.engines import split_id  # (not at the top: oracle.config imports this module)

        machines = {split_id(m)[1] for m in models}  # ("" = this machine)
        if self.setup.side_by_side and len(models) > 1 and (self.setup.models_at_once > 1 or len(machines) > 1):
            # (Each machine holds as many models at once as the setting says; they take turns there.)
            gates = {key: asyncio.Semaphore(self.setup.models_at_once) for key in machines}

            async def gated(model: str) -> None:
                async with gates[split_id(model)[1]]:
                    await self._group(model, groups[model])

            await asyncio.gather(*(gated(m) for m in models))
        else:
            for model in models:
                await self._group(model, groups[model])

    async def _group(self, model: str, jobs: list[_Job]) -> None:
        try:
            async with self.hooks.hold(model):
                plan = await self.hooks.plan(self.chat, model, self.from_pc)
                if plan.error:
                    raise UserError(plan.error)
                fields = dict(await self.hooks.effort(model, self.effort))
                tags = tuple(self.hooks.tags(model) or ())
                if self.setup.side_by_side and len(jobs) > 1:
                    await asyncio.gather(*(self._turn(job, plan, fields, tags) for job in jobs))
                else:
                    for job in jobs:
                        await self._turn(job, plan, fields, tags)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the model couldn't be loaded or planned for
            if not _expected(exc):
                log.exception("A council seat's model failed")
            for job in jobs:
                if job.turn["status"] in ("waiting", "running"):
                    job.turn["status"], job.turn["error"] = "error", _turn_error(exc)
                    self._step(job.turn)
            self.sink.council_changed()

    async def _turn(self, job: _Job, plan: RunPlan, fields: dict, tags: tuple[str, ...]) -> None:
        turn = job.turn
        turn["status"] = "running"
        self._step(turn)
        self.sink.council_changed()
        started = time.monotonic()

        def on_delta(content: Any, reasoning: Any) -> None:
            if isinstance(reasoning, str) and reasoning and not turn["text"] and not turn.get("thinking"):
                turn["thinking"] = True
                self.sink.council_changed()
            if isinstance(content, str) and content:
                if turn.pop("thinking", None):
                    self.sink.council_changed()
                at = len(turn["text"])
                if at < MAX_TURN_TEXT:
                    piece = content[:MAX_TURN_TEXT - at]
                    turn["text"] += piece
                    self.sink.council_text(turn["id"], at, piece)

        error = ""
        result: dict = {}
        try:
            ctx = max(1024, int(plan.budget_ctx or plan.n_ctx or 8192))
            reply = max(256, min(self._max_tokens(job.kind), int(ctx * REPLY_SHARE)))
            material = self._material(job, ctx, tags)
            block = f"{self._intro(job.seat)}\n\n{job.ask}"
            sized = dataclasses.replace(plan, reserve=reply + est_tokens(material) + est_tokens(block) + 32)
            history = await self.fit(sized, job.seat.model)
            extra = dict(fields)
            extra["max_tokens"] = reply
            result = await self.hooks.complete(job.seat.model, _messages(history, block, material), on_delta, extra)
        except asyncio.CancelledError:
            turn["status"], turn["error"] = "stopped", TURN_STOPPED
            turn.pop("thinking", None)
            turn["ms"] = int((time.monotonic() - started) * 1000)
            self._step(turn)
            raise
        except Exception as exc:  # noqa: BLE001 - one seat failing never ends the reply
            if not _expected(exc):
                log.exception("A council seat failed")
            error = _turn_error(exc)
        turn.pop("thinking", None)
        result = result if isinstance(result, dict) else {}
        content = result.get("content") if isinstance(result.get("content"), str) else ""
        text = _strip_thinking(turn["text"] or content).strip()[:MAX_TURN_TEXT]
        turn["text"] = text
        if not error and not text:
            error = TURN_THOUGHT_TOO_LONG if result.get("finishReason") == "length" and result.get("reasoning") \
                else TURN_EMPTY
        if not error and result.get("finishReason") == "length":
            turn["cut"] = True  # (the seat ran out of room part-way; what it wrote still counts)
        stats = result.get("stats") if isinstance(result.get("stats"), dict) else {}
        tokens = stats.get("completionTokens")
        if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens >= 0:
            turn["tokens"] = tokens
        if not error:
            _read_turn(turn)
        turn["status"] = "error" if error else "done"
        if error:
            turn["error"] = error
        turn["ms"] = int((time.monotonic() - started) * 1000)
        self._step(turn)
        self.sink.council_changed()

    def _max_tokens(self, kind: str) -> int:
        tokens = self.setup.draft_tokens
        if kind in WHOLE_ANSWER_KINDS:
            tokens *= WHOLE_ANSWER_FACTOR
        return tokens + (0 if self.effort == "off" else THINKING_ROOM)

    def _material(self, job: _Job, ctx: int, tags: Sequence[str]) -> str:
        """The council's material for a turn (a draft, the others' answers, a contract, a diff),
        sized for the seat's context."""
        parts = [(head, text) for head, text in job.parts if isinstance(text, str) and text.strip()]
        if not parts:
            return ""
        share = FIXED_MATERIAL_SHARE if self.setup.style in FIXED_STYLES else MATERIAL_SHARE
        room = max(MIN_MATERIAL_CHARS, int(ctx * 3 * share))
        return "\n\n".join([MATERIAL_HEAD, *_fit_parts(parts, room, tags), MATERIAL_END])

    def _intro(self, seat: Seat) -> str:
        style = self.setup.style
        if seat.n == 0:
            return MAGI_CHAIR_INTRO if style == "magi" else CHAIR_INTRO
        if style == "triumvirate":
            who = _who(seat)
            return TRI_INTRO.format(who=who if who.startswith("the ") else who + ",", role=seat.words)
        if style == "magi":
            return MAGI_INTRO.format(who=f"{seat.name}, the {seat.role_label}", role=seat.words)
        sitting = len([s for s in self.setup.seats if not s.problem])
        return SEAT_INTRO.format(name=seat.name, n=max(sitting, 1), role=seat.words)

    # -- small helpers -------------------------------------------------------------

    def _seat(self, n: Any) -> Optional[Seat]:
        if n == 0:
            return self.chair
        return next((s for s in self.setup.seats if s.n == n), None)

    def _step(self, turn: dict) -> None:
        """The turn as a step of the reply (the work row shows it; older apps too)."""
        seat = self._seat(turn.get("seat"))
        name = seat.name if seat else "The council"
        status = turn.get("status", "waiting")
        step: dict[str, Any] = {"id": turn["id"], "kind": "council", "tool": "council",
                                "title": step_title(turn.get("kind", "draft"), status, name, turn),
                                "status": "running" if status == "waiting" else status, "stage": turn.get("kind")}
        if seat is not None:
            step["detail"] = (seat.model_name or seat.model)[:200]
            step["seat"] = seat.n
        if turn.get("error"):
            step["error"] = turn["error"]
        if isinstance(turn.get("ms"), int):
            step["ms"] = turn["ms"]
        self.sink.step(step)

    def _step_summary(self, title: str, *, stage: str = "summary") -> None:
        """A step that sums the council up (the Magi's count, the Triumvirate's outcome)."""
        self._tally_n += 1
        self.sink.step({"id": f"{stage}{self._tally_n}", "kind": "council", "tool": "council", "title": title,
                        "status": "done", "stage": stage})


# ---------------------------------------------------------------------------
# Reading what the seats wrote
# ---------------------------------------------------------------------------

def _head_re(head: str) -> re.Pattern[str]:
    words = r"[\s-]+".join(re.escape(w) for w in head.split())
    return re.compile(rf"^[\s>#*_-]*{words}\b[\s*_]*(?:(?::|[-–—](?=\s))[\s*_]*(.*)|\s*)$", re.IGNORECASE)


_HEAD_RES: dict[str, re.Pattern[str]] = {}


def sections(text: str, heads: Sequence[str], *, body: str = "") -> dict[str, str]:
    """The parts of a seat's text under its headings (``heads``, in the order the seat was asked
    to write them). A heading is a line that holds the heading alone (any case, with markdown
    marks and a colon around it), or the heading, a colon and text. The text before the first
    heading is under "".

    ``body`` is the free part (an answer): the headings up to it count where they first appear,
    the headings after it where they last appear, so an answer that has its own "Assumptions"
    section isn't cut in two."""
    lines = text.split("\n")
    found: list[tuple[int, str, str]] = []  # (line, heading, the text after its colon)
    for i, line in enumerate(lines):
        if len(line) > 200:
            continue
        for head in sorted(heads, key=len, reverse=True):
            rx = _HEAD_RES.get(head) or _HEAD_RES.setdefault(head, _head_re(head))
            match = rx.match(line)
            if match:
                found.append((i, head, (match.group(1) or "").strip()))
                break
    split = heads.index(body) + 1 if body in heads else len(heads)
    places: dict[str, tuple[int, str]] = {}
    start = -1
    for head in heads[:split]:  # forward: the first place after the heading before it
        hit = next(((i, rest) for i, h, rest in found if h == head and i > start), None)
        if hit is not None:
            places[head] = hit
            start = hit[0]
    end = len(lines)
    for head in reversed(heads[split:]):  # backward: the last place before the heading after it
        hit = next(((i, rest) for i, h, rest in reversed(found) if h == head and start < i < end), None)
        if hit is not None:
            places[head] = hit
            end = hit[0]
    ordered = sorted(places.items(), key=lambda kv: kv[1][0])
    out: dict[str, str] = {"": "\n".join(lines[:ordered[0][1][0]] if ordered else lines).strip()}
    for k, (head, (i, rest)) in enumerate(ordered):
        stop = ordered[k + 1][1][0] if k + 1 < len(ordered) else len(lines)
        out[head] = "\n".join([rest, *lines[i + 1:stop]]).strip()
    return out


def _body(parts: dict[str, str], head: str) -> str:
    """The free part of a seat's text: under its heading, else the text before any heading."""
    text = parts.get(head) or ""
    if not text.strip() and not any(k for k in parts if k):
        text = parts.get("", "")
    elif not text.strip():
        text = parts.get("", "") if head not in parts else ""
    return text.strip()


_NONE_RE = re.compile(r"^\W*(none|nothing|no(?:ne)? (?:issues|findings|problems|concerns|questions)(?: found)?|"
                      r"n/?a|-+)\W*$", re.IGNORECASE)


def _is_none(text: str) -> bool:
    return not text.strip() or bool(_NONE_RE.match(text.strip()))


def _none_to_empty(text: str) -> str:
    return "" if _is_none(text) else text.strip()


_BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")


def _items(text: str) -> list[str]:
    """The lines of a list section ("None": no items), without their bullets."""
    if _is_none(text):
        return []
    out: list[str] = []
    for line in text.split("\n"):
        item = _BULLET_RE.sub("", line).strip()
        if item and not _is_none(item):
            out.append(item[:MAX_LIST_ITEM])
        if len(out) >= MAX_LIST:
            break
    return out


def _bullets(items: Sequence[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


_SEVERITIES = ("blocker", "major", "minor")
_COUNT_RES = {s: re.compile(rf"(\d+)\s*(?:x\s*)?\[?\s*{s}s?\b", re.IGNORECASE) for s in _SEVERITIES}
_TAG_RES = {s: re.compile(rf"\[\s*{s}\s*\]|^[\s>*_-]*{s}\s*[:\]]", re.IGNORECASE | re.MULTILINE) for s in _SEVERITIES}
_PASS_RE = re.compile(r"\b(approved?|approves|pass(?:es|ed)?|no (?:issues|findings|problems)|clean|lgtm|accept(?:s|ed)?)\b",
                      re.IGNORECASE)
_FAIL_RE = re.compile(r"\b(fail(?:s|ed)?|reject(?:s|ed)?|blocked|not approved|changes (?:needed|required))\b",
                      re.IGNORECASE)
_NUMBER_WORDS = {"no": "0", "zero": "0", "none": "0", "a": "1", "an": "1", "one": "1", "two": "2", "three": "3",
                 "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10"}
_NUMBER_WORD_RE = re.compile(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", re.IGNORECASE)


def verdict(text: str) -> Optional[dict[str, int]]:
    """A review's verdict: ``{"blockers", "majors", "minors"}``, from its VERDICT line and the
    severity tags of its findings (the larger count of each wins: small models miscount). None
    when the review says neither."""
    parts = sections(text, REVIEW_HEADS)
    counts = {"blockers": 0, "majors": 0, "minors": 0}
    known = False
    line = parts.get("VERDICT")
    if line is not None:
        line = _NUMBER_WORD_RE.sub(lambda m: _NUMBER_WORDS[m.group(1).lower()], line)
        for severity, rx in _COUNT_RES.items():
            match = rx.search(line)
            if match:
                counts[severity + "s"] = int(match.group(1))
                known = True
        if not known and _FAIL_RE.search(line):
            counts["majors"], known = 1, True
        elif not known and _PASS_RE.search(line):
            known = True
    findings = parts.get("FINDINGS")
    if findings is None:
        findings = parts.get("", "")
    tags = {s: len(_TAG_RES[s].findall(findings)) for s in _SEVERITIES}
    if any(tags.values()):
        for severity, n in tags.items():
            counts[severity + "s"] = max(counts[severity + "s"], n)
        known = True
    elif not known and "FINDINGS" in parts and _is_none(parts["FINDINGS"]):
        known = True
    return counts if known else None


def _must_fix(found: dict[str, int]) -> bool:
    return found.get("blockers", 0) + found.get("majors", 0) > 0


_COUNT_WORDS = {"blockers": "blocking issue", "majors": "major issue"}  # (plain words for a step's title)


def _counts(found: dict[str, int]) -> str:
    words = [_plural(found.get(k, 0), _COUNT_WORDS[k]) for k in ("blockers", "majors") if found.get(k, 0)]
    if not words and found.get("minors", 0):
        words = [_plural(found["minors"], "minor point")]
    return ", ".join(words) or "nothing to fix"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _findings_of(text: str, severities: Sequence[str]) -> list[str]:
    """The findings of the given severities, one line each, without their tags."""
    out: list[str] = []
    for line in text.split("\n"):
        for severity in severities:
            if _TAG_RES[severity].search(line):
                item = _TAG_RES[severity].sub("", _BULLET_RE.sub("", line), count=1).strip(" :-")
                if item:
                    out.append(f"[{severity.upper()}] {item}"[:MAX_LIST_ITEM])
                break
        if len(out) >= MAX_LIST:
            break
    return out


_DIGIT_RE = re.compile(r"\b([0-2])\b")


def _tier(text: str) -> int:
    """The side-effect tier of a contract: 0 (informs), 1 (undoable changes) or 2 (hard to undo)."""
    match = _DIGIT_RE.search(text or "")
    return int(match.group(1)) if match else 0


_UNCHANGED_RE = re.compile(r"^\W*unchanged\b", re.IGNORECASE)


def _optimized(text: str) -> Optional[str]:
    """The Optimizer's revised answer, or None when it changed nothing (or wrote none)."""
    revised = sections(text, OPTIMIZE_HEADS, body="REVISED ANSWER").get("REVISED ANSWER")
    if not revised or not revised.strip() or (_UNCHANGED_RE.match(revised) and len(revised) < 80):
        return None
    return revised.strip()


def _differs(a: str, b: str) -> bool:
    return " ".join(a.split()) != " ".join(b.split())


_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _diff_lines(text: str) -> list[str]:
    out: list[str] = []
    for line in text.split("\n"):
        out.extend(_SENTENCE_RE.split(line) if len(line) > 240 else [line])
    return out


def _diff(old: str, new: str) -> str:
    """What changed from ``old`` to ``new``: lines (long ones split into sentences) taken out
    (-) and put in (+), with two lines around each change."""
    lines = [line for line in difflib.unified_diff(_diff_lines(old), _diff_lines(new), lineterm="", n=2)
             if not line.startswith(("---", "+++"))]
    return "\n".join(lines) or "(no changes)"


_VOTE_LINE_RE = re.compile(r"^[\s>#*_-]*vote\b[\s*_]*[:\-]?[\s*_]*(.*)$", re.IGNORECASE | re.MULTILINE)
_APPROVE_RE = re.compile(r"\b(approve[sd]?|approval|yes|aye)\b", re.IGNORECASE)
_DENY_RE = re.compile(r"\b(deny|denie[sd]|reject(?:s|ed)?|no|nay)\b", re.IGNORECASE)


def parse_vote(text: str) -> Optional[str]:
    """A judge's vote: "approve", "deny" or None (no clear vote). The last VOTE line that names
    one of the two counts."""
    for match in reversed(list(_VOTE_LINE_RE.finditer(text))):
        line = match.group(1)
        yes, no = bool(_APPROVE_RE.search(line)), bool(_DENY_RE.search(line))
        if yes != no:
            return "approve" if yes else "deny"
    tail = text[-300:]
    yes, no = "APPROVE" in tail, ("DENY" in tail or "DENIED" in tail)
    if yes != no:
        return "approve" if yes else "deny"
    return None


_STAKES_LINE_RE = re.compile(r"^[\s>#*_-]*stakes\b[\s*_]*[:\-]?[\s*_]*(.*)$", re.IGNORECASE | re.MULTILINE)


def parse_stakes(text: str) -> Optional[str]:
    """How much a judge says is at stake: one of STAKES, or None."""
    for match in reversed(list(_STAKES_LINE_RE.finditer(text))):
        named = [s for s in STAKES if re.search(rf"\b{s}\b", match.group(1), re.IGNORECASE)]
        if len(named) == 1:
            return named[0]
    return None


def _read_turn(turn: dict) -> None:
    """What Oracle reads from a finished turn: a review's verdict, a judge's vote and stakes."""
    kind, text = turn.get("kind"), turn.get("text") or ""
    if kind in REVIEW_KINDS:
        found = verdict(text)
        if found is not None:
            turn["verdict"] = found
    elif kind == "vote":
        vote, stakes = parse_vote(text), parse_stakes(text)
        if vote:
            turn["vote"] = vote
        if stakes:
            turn["stakes"] = stakes
    elif kind == "optimize" and _optimized(text) is None:
        turn["unchanged"] = True


def _tally(round_: int, votes: Sequence[dict], judges: int) -> dict[str, Any]:
    """The count of one Magi vote: approvals, denials, the stakes (the highest a judge named),
    the approvals needed (a majority; all when the stakes are critical) and the result:
    "approved", "denied" or "none" (no judge cast a clear vote). A judge that couldn't vote
    doesn't approve."""
    approvals = sum(1 for t in votes if t.get("vote") == "approve")
    denials = sum(1 for t in votes if t.get("vote") == "deny")
    named = [t["stakes"] for t in votes if t.get("stakes") in STAKES]
    stakes = max(named, key=STAKES.index) if named else "routine"
    required = judges if stakes == "critical" else judges // 2 + 1
    result = "none" if approvals + denials == 0 else ("approved" if approvals >= required else "denied")
    return {"round": round_, "approvals": approvals, "denials": denials, "of": judges, "stakes": stakes,
            "required": required, "result": result}


def _tally_words(state: dict) -> str:
    approvals, of, required = state.get("approvals", 0), state.get("of", 3), state.get("required", 2)
    if state.get("stakes") == "critical":
        return f"{approvals} of {of} judges approved; all {of} had to, because the stakes are critical"
    return f"{approvals} of {of} judges approved; {required} had to"


def _tally_title(tally: dict) -> str:
    word = {"approved": "Approved", "denied": "Denied"}.get(tally["result"])
    if word is None:
        return "The judges couldn't vote"
    need = " (critical: all must approve)" if tally["stakes"] == "critical" else ""
    again = " on the amended reply" if tally.get("round", 1) > 1 else ""
    return f"{word}{again}, {tally['approvals']} of {tally['of']}{need}"


def _tri_summary(tri: dict) -> str:
    if tri.get("open"):
        n = len(tri["open"])
        return f"Triumvirate: {n} open issue{'' if n == 1 else 's'} for you"
    rounds = tri.get("fixRounds", 0)
    words = ["approved" if not rounds else f"approved after {rounds} fix round{'' if rounds == 1 else 's'}"]
    if tri.get("optimized"):
        words.append("optimized")
    return "Triumvirate: " + ", ".join(words)


def _vote_word(vote: Any) -> str:
    return {"approve": "APPROVE", "deny": "DENY"}.get(vote, "with no clear vote")


def _who(seat: Seat) -> str:
    """"the Builder", or "Bob, the Builder" when the seat has its own name."""
    label = seat.role_label
    return f"the {label}" if seat.name.strip().lower() == label.lower() else f"{seat.name}, the {label}"


def _join_names(names: Sequence[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


_TITLES: dict[str, tuple[str, str, str]] = {
    # kind: (running, done, error)
    "draft": ("{name} is answering", "{name} answered", "{name} couldn't answer"),
    "revision": ("{name} is reading the others", "{name} improved their answer", "{name} couldn't improve their answer"),
    "critique": ("{name} is reviewing the draft", "{name} reviewed the draft", "{name} couldn't review the draft"),
    "contract": ("{name} is writing the contract", "{name} wrote the contract", "{name} couldn't write the contract"),
    "build": ("{name} is building the answer", "{name} built the answer", "{name} couldn't build the answer"),
    "review": ("{name} is reviewing the answer", "{name} reviewed the answer", "{name} couldn't review the answer"),
    "fix": ("{name} is fixing the findings", "{name} fixed the findings", "{name} couldn't fix the findings"),
    "spot-check": ("{name} is checking the fixes", "{name} checked the fixes", "{name} couldn't check the fixes"),
    "optimize": ("{name} is debugging and optimizing", "{name} optimized the answer",
                 "{name} couldn't optimize the answer"),
    "delta-review": ("{name} is reviewing the changes", "{name} reviewed the changes",
                     "{name} couldn't review the changes"),
    "proposal": ("{name} is proposing a reply", "{name} proposed a reply", "{name} couldn't propose a reply"),
    "vote": ("{name} is voting", "{name} voted", "{name} couldn't vote"),
    "amend": ("{name} is amending the proposal", "{name} amended the proposal", "{name} couldn't amend the proposal"),
}


def step_title(kind: str, status: str, name: str, turn: Optional[dict] = None) -> str:
    """The title of a council turn in the reply's work row."""
    turn = turn or {}
    if kind == "route":
        if status in ("waiting", "running"):
            return "Choosing a seat"
        return f"Chose {name}" if status == "done" else "Couldn't choose a seat"
    if status == "skipped":
        return f"{name} sat this one out"
    if status == "stopped":
        return f"{name} stopped"
    if status == "waiting":  # (its model is busy with another seat, or still loading)
        return f"{name} is waiting for a turn"
    running, done, failed = _TITLES.get(kind, _TITLES["draft"])
    if status == "error":
        return failed.format(name=name)
    if status != "done":
        return running.format(name=name)
    found = turn.get("verdict")
    if kind in REVIEW_KINDS and isinstance(found, dict):
        if not _must_fix(found):
            return {"review": f"{name} approved the answer", "spot-check": f"{name} approved the fixes",
                    "delta-review": f"{name} approved the changes"}[kind]
        return {"review": f"{name} found {_counts(found)}", "spot-check": f"{name} still found {_counts(found)}",
                "delta-review": f"{name} rejected the changes: {_counts(found)}"}[kind]
    if kind == "vote":
        return {"approve": f"{name} voted to approve", "deny": f"{name} voted to deny"}.get(
            turn.get("vote"), f"{name} didn't vote clearly")
    if kind == "optimize" and turn.get("unchanged"):
        return f"{name} found nothing to improve"
    return done.format(name=name)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _ignore(_content: Any, _reasoning: Any) -> None:
    return None


def _expected(exc: BaseException) -> bool:
    """A failure that needs no stack in the log (a model that can't load, a timeout)."""
    return isinstance(exc, (UserError, TimeoutError, asyncio.TimeoutError, ConnectionError))


def _turn_error(exc: BaseException) -> str:
    if isinstance(exc, UserError):
        return exc.message or TURN_FAILED
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return TURN_TIMEOUT
    if isinstance(exc, ConnectionError):
        return TURN_CONNECTION
    return TURN_FAILED


_THINK_RE = re.compile(r"<think>.*?(?:</think>|$)", re.DOTALL | re.IGNORECASE)


def _strip_thinking(text: str) -> str:
    """Thinking a template left in the text (llama.cpp normally keeps it apart)."""
    return _THINK_RE.sub("", text) if "<think>" in text.lower() else text


def _cut(text: str, limit: int) -> str:
    """``text`` cut to about ``limit`` characters at a paragraph or sentence end, marked."""
    mark = "\n[... the rest was cut to fit]"
    if len(text) <= limit:
        return text
    limit = max(0, limit - len(mark))
    head = text[:limit]
    for sep in ("\n\n", "\n", ". "):
        at = head.rfind(sep)
        if at >= limit * 0.6:
            head = head[:at + (1 if sep == ". " else 0)]
            break
    return head.rstrip() + mark


def _fit_parts(parts: Sequence[tuple[str, str]], room: int, tags: Sequence[str]) -> list[str]:
    """Each part as "--- heading ---\\ntext", the texts cut so that all fit in ``room``
    characters. Shares are handed out from the shortest text up, so a short text leaves what it
    doesn't need to the longer ones."""
    bodies = [defang(text.strip(), tuple(tags)) for _head, text in parts]
    left = max(0, room - sum(len(head) + 10 for head, _text in parts))
    limits = [0] * len(bodies)
    order = sorted(range(len(bodies)), key=lambda i: len(bodies[i]))
    for k, i in enumerate(order):
        limits[i] = min(len(bodies[i]), left // max(1, len(order) - k))
        left -= limits[i]
    return [f"--- {head} ---\n{bodies[i] if len(bodies[i]) <= limits[i] else _cut(bodies[i], limits[i])}"
            for i, (head, _text) in enumerate(parts)]


def _messages(history: list[dict], block: str, material: str) -> list[dict]:
    """A turn's request: the conversation as a reply would get it, the seat's words and task in
    the system message, and the council's material after the person's newest message."""
    out = [dict(m) for m in history]
    if out and out[0].get("role") == "system":
        out[0]["content"] = f"{out[0].get('content') or ''}\n\n{block}".strip()
    else:
        out.insert(0, {"role": "system", "content": block})
    if material:
        last = out[-1] if len(out) > 1 else None
        if last is not None and last.get("role") == "user":
            content = last.get("content")
            if isinstance(content, list):
                last["content"] = [*content, {"type": "text", "text": material}]
            else:
                last["content"] = f"{content or ''}\n\n{material}".strip()
        else:
            out.append({"role": "user", "content": material})
    return out


def _newest_user_text(chat: dict) -> str:
    for msg in reversed(chat.get("messages") or []):
        if isinstance(msg, dict) and msg.get("role") == "user" and not msg.get("pending"):
            content = msg.get("content")
            return content if isinstance(content, str) else ""
    return ""


def _newest_user_images(chat: dict) -> bool:
    for msg in reversed(chat.get("messages") or []):
        if isinstance(msg, dict) and msg.get("role") == "user" and not msg.get("pending"):
            return bool(msg.get("images"))
    return False


_NUMBER_RE = re.compile(r"\b([1-9])\b")


def pick_seat(answer: str, seats: Sequence[Seat]) -> Optional[Seat]:
    """The seat the chair named: the first seat number in its answer, else the first seat whose
    name it wrote; None when it named none."""
    text = _strip_thinking(answer or "")
    by_n = {s.n: s for s in seats}
    for match in _NUMBER_RE.finditer(text):
        seat = by_n.get(int(match.group(1)))
        if seat is not None:
            return seat
    low = text.lower()
    hits = [(low.find(s.name.lower()), s) for s in seats if s.name and s.name.lower() in low]
    if hits:
        return min(hits, key=lambda h: h[0])[1]
    return None


# ---------------------------------------------------------------------------
# The desk: settings in, one Deliberation per reply out
# ---------------------------------------------------------------------------

class Desk:
    """Sets up a reply's council from the settings (``settings()``: the Settings dict)."""

    def __init__(self, hooks: Hooks, settings: Callable[[], dict]) -> None:
        self.hooks = hooks
        self._settings = settings

    def enabled(self) -> bool:
        return self._settings().get("council") is not False

    def lineup(self, style: str) -> dict[str, Any]:
        """The lineup of a style as the settings hold it."""
        return clean_lineups(self._settings().get("councilLineups"))[style]

    def setup(self, style: str, chat: dict, chat_model: str, chat_model_name: str = "") -> Optional[Setup]:
        """The council of one reply in ``style``, or None when there is none (the setting is off,
        or the style is "off"). ``chat_model``: the selected model, which seats and a chair
        without a model of their own use. Raises UserError when there is no model at all."""
        if style not in STORED_STYLES or not self.enabled():
            return None
        from oracle.chats import NO_MODEL  # (late: oracle.chats imports this module)

        s = self._settings()
        lineup = self.lineup(style)
        pictures = _newest_user_images(chat)
        chat_name = (chat_model_name or self._name(chat_model)) if chat_model else ""
        notices: list[str] = []
        seats: list[Seat] = []
        for n, raw in enumerate(lineup["seats"], start=1):
            own = raw.get("model") or ""
            model = own or chat_model
            if not model:
                raise UserError(NO_MODEL)
            seat = Seat(n=n, id=raw["id"], name=raw["name"], role=raw["role"], instructions=raw["instructions"],
                        model=model)
            problem = ""
            if own and not self._known(own):
                problem = TURN_NO_MODEL
            elif pictures and not self._can_see(model):
                problem = TURN_NO_PICTURES
            if problem and style in FIXED_STYLES and chat_model and chat_model != model \
                    and (not pictures or self._can_see(chat_model)):
                # Every seat of a fixed style has its part: the chat's model takes the seat.
                why = WHY_GONE if problem == TURN_NO_MODEL else WHY_PICTURES
                notices.append(NOTICE_STAND_IN.format(seat=seat.name, why=why, model=chat_name))
                seat.model, seat.stand_in, problem = chat_model, True, ""
            seat.problem = problem
            seat.model_name = self._name(seat.model)
            seats.append(seat)
        sitting = [seat for seat in seats if not seat.problem]
        if style in CHAIR_STYLES:
            chair = lineup.get("chair") or ""
            if chair and not self._known(chair):
                if chat_model:
                    notices.append(NOTICE_CHAIR_GONE.format(model=chat_name))
                chair = ""
            chair = chair or chat_model
        elif style == "review":
            chair = sitting[0].model if sitting else chat_model
        else:  # (the Triumvirate: the Builder delivers)
            builder = seats[0] if seats else None
            chair = builder.model if builder is not None and not builder.problem else chat_model
        if not chair:
            raise UserError(NO_MODEL)
        same: list[str] = []
        if style == "triumvirate":
            for seat in seats:
                if any(o is not seat and o.model == seat.model for o in seats):
                    same.append(seat.name)
        length = s.get("councilLength") if s.get("councilLength") in LENGTHS else "normal"
        at_once = s.get("councilModelsAtOnce")
        at_once = at_once if isinstance(at_once, int) and not isinstance(at_once, bool) else 1
        options = {k: v for k, v in lineup.items() if k not in ("seats", "chair")}
        return Setup(style=style, seats=seats, chair_model=chair, chair_name=self._name(chair),
                     side_by_side=s.get("councilSideBySide") is True, models_at_once=max(1, min(3, at_once)),
                     draft_tokens=LENGTHS[length], options=options, notices=notices, same_model=same)

    def begin(self, setup: Setup, sink: Sink, *, chat: dict, fit: FitHistory, effort: str, from_pc: bool,
              chat_model: str, chat_model_name: str = "") -> Deliberation:
        delib = Deliberation(setup, self.hooks, sink, chat=chat, fit=fit, effort=effort, from_pc=from_pc,
                             chat_model=chat_model, chat_model_name=chat_model_name)
        for text in setup.notices:
            sink.notice(text)
        style = setup.style
        first = next((s for s in setup.seats if not s.problem), None)
        for seat in setup.seats:
            if seat.problem:
                if style == "magi":
                    kind = "vote"
                elif style == "triumvirate":
                    kind = {"builder": "build", "reviewer": "contract"}.get(seat.role, "optimize")
                elif style == "review" and first is not None and seat.n > first.n:
                    kind = "critique"
                else:
                    kind = "draft"
                delib._skipped(seat, kind, 1)
        if any(s.problem == TURN_NO_PICTURES for s in setup.seats):
            sink.notice(NOTICE_PICTURES)
        if style in ("merge", "debate", "magi") and _newest_user_images(chat) and chat_model \
                and not self._can_see(delib.final_model) and self._can_see(chat_model):
            name = chat_model_name or self._name(chat_model)
            sink.notice(NOTICE_CHAIR_PICTURES.format(model=name))
            delib.final_model, delib.final_name = chat_model, name
            setup.chair_model, setup.chair_name = chat_model, name
            delib.chair.model, delib.chair.model_name = chat_model, name
            delib.record["chair"] = {"modelId": chat_model, "modelName": name}
        if first is None and style != "magi":
            delib.record["phase"] = "final"
        return delib

    def _known(self, model: str) -> bool:
        try:
            return bool(self.hooks.known(model))
        except Exception:  # noqa: BLE001
            return True

    def _can_see(self, model: str) -> bool:
        try:
            return bool(self.hooks.can_see(model))
        except Exception:  # noqa: BLE001
            return True

    def _name(self, model: str) -> str:
        try:
            return self.hooks.model_name(model) or model
        except Exception:  # noqa: BLE001
            return model


def clean_record(raw: Any) -> Optional[dict]:
    """A stored ``Message.council`` as it is kept (None: not usable). Texts are capped."""
    if not isinstance(raw, dict) or raw.get("style") not in STORED_STYLES:
        return None
    out = copy.deepcopy(raw)
    turns = out.get("turns")
    kept = []
    if isinstance(turns, list):
        for t in turns[:MAX_TURNS]:
            if isinstance(t, dict) and isinstance(t.get("id"), str):
                if isinstance(t.get("text"), str):
                    t["text"] = t["text"][:MAX_TURN_TEXT]
                else:
                    t["text"] = ""
                kept.append(t)
    out["turns"] = kept
    if not isinstance(out.get("seats"), list):
        out["seats"] = []
    for key in ("tri", "magi", "chair", "final"):
        if key in out and not isinstance(out[key], dict):
            out.pop(key)
    return out


@contextlib.asynccontextmanager
async def nothing_held() -> AsyncIterator[None]:
    """A ``Hooks.hold`` stand-in that holds nothing (tests, or no app)."""
    yield


__all__ = [
    "ALL_ROLES", "CHAIR_STYLES", "Deliberation", "Desk", "FIXED_NAMES", "FIXED_ROLES", "FIXED_STYLES",
    "FLEX_STYLES", "Hooks", "KINDS", "LENGTHS", "MAGI_ROLES", "MAX_SEATS", "MIN_SEATS", "MSG_STYLE", "OPTIONS",
    "ROLES", "ROLE_KEYS", "STAKES", "STORED_STYLES", "STYLES", "STYLE_WORDS", "Seat", "Setup", "Sink", "TRI_ROLES",
    "chat_style", "check_style", "clean_lineup", "clean_lineups", "clean_model", "clean_record", "clean_seats",
    "default_lineup", "default_lineups", "nothing_held", "parse_stakes", "parse_vote", "pick_seat", "role_label",
    "role_words", "sections", "set_style", "step_title", "verdict",
]
