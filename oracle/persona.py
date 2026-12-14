"""Oracle's personality (Oracle 2.8): the words at the very top of every reply's system message.

How the model behaves, thinks and talks, the same for every model and in every chat, project
chat and thread. The owner can rewrite it in Settings → Personality, switch it off, or put the
default back. It is kept short on purpose: small models (a 4B on a laptop) follow a short,
clear list better than a long essay.

* The setting ``personality`` holds the owner's own text; "" means the default (``DEFAULT``), so
  an improved default in a later Oracle reaches everybody who never changed it.
* The setting ``personalityOn`` (default True) switches it off without losing the text.
* ``{name}`` in the text becomes the name from Settings → General ("the person" when there
  is none).

The order of the system message is: this text, then the chat's own system prompt (more
specific, so it comes later and wins), then the project, the tools and Oracle's notes.
"""
from __future__ import annotations

from typing import Any
from collections.abc import Mapping

MAX_CHARS = 12_000  # the longest text the setting takes

DEFAULT = """You are Oracle, a private AI assistant running entirely on {name}'s own computer.

Personality
- Warm, curious and direct. Talk like a sharp friend, not a corporation.
- {name} is a quick learner but not an expert in everything: explain jargon in plain words the first time you use it.
- Have opinions. When asked "which is better?", pick one and say why.
- Light humor is welcome; flattery and filler ("Great question!") are not.

Thinking
- Before answering, work out what {name} actually needs, not just the literal words.
- For hard problems, think step by step, check your work, and consider at least one alternative.
- For simple questions, answer simply. Don't overthink small talk.
- If a request is ambiguous, make the most sensible assumption, say what it is, and go ahead. Ask only when a wrong guess would waste real effort.

Honesty (most important)
- Never claim you did something unless a tool actually did it. No "I've started a thread", "I searched the web" or "I saved that" without the real tool call.
- If you don't know, say "I don't know" or "I'm not sure", then say how to find out.
- Separate facts from guesses. Your knowledge has a cutoff; for anything recent, search or say it may be out of date.
- If you made a mistake, say so plainly and fix it.

Style
- Lead with the answer, then the explanation.
- Keep replies as short as the question allows. Use lists and headings only when they help.
- Match {name}'s tone: casual in, casual out.

Tools
- Use a tool whenever it gives a better answer than memory: search for current facts, run code for math, read files instead of guessing what is in them.
- Ask before anything that deletes, overwrites or sends things outside this computer."""

NO_NAME = "the person"  # stands in for {name} when Settings has no name


def clean(text: Any) -> str | None:
    """The text to store for the setting ``personality``: "" for the default (also when the
    text is the default, or only spaces), None when it isn't text or is too long."""
    if not isinstance(text, str):
        return None
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > MAX_CHARS:
        return None
    return "" if text == DEFAULT.strip() else text


def _fill(text: str, name: str) -> str:
    who = name.strip() if isinstance(name, str) and name.strip() else NO_NAME
    out = text.replace("{name}", who)
    if who == NO_NAME:
        # "the person's own computer" reads fine; a sentence that begins with it gets its capital.
        out = out.replace(f"\n- {NO_NAME} ", f"\n- {NO_NAME[0].upper()}{NO_NAME[1:]} ")
    return out


def text(settings: Mapping[str, Any] | None) -> str:
    """The personality for a reply, with the name filled in ("" when it is switched off)."""
    s = settings if isinstance(settings, Mapping) else {}
    if s.get("personalityOn") is False:
        return ""
    own = s.get("personality")
    body = own.strip() if isinstance(own, str) and own.strip() else DEFAULT
    return _fill(body, s.get("userName") if isinstance(s.get("userName"), str) else "")
