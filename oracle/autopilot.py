"""Who answers a reply's questions: the person, or the mode they chose (Oracle 3.8).

The setting ``approvalMode``:

* "ask" (the default): the person, every time.
* "auto": Oracle goes ahead, and asks the person only about the actions with the highest risk, as
  ``oracle.risks`` names them: deleting for good, money, passwords, sending something out, changes to
  the computer itself and the like. What the person said in the chat ("don't change ...", "ask me
  first") counts more than the mode, and stays in force in that chat.
* "bypass": Oracle goes ahead with everything. Two things are still asked about, because only the
  person decides them: trading and money, and what is on their own list (the setting ``alwaysAsk``).

The switches in Settings are another matter: a mode never turns on running programs, a folder or
the screen. Every action nobody was asked about is written on its step (``Step.auto``), and every
folder change can be undone as usual.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from oracle import risks

MODES = ("ask", "auto", "bypass")  # the setting approvalMode

WHY_LIMIT = "a message in this chat sets a limit"

_LIMIT = re.compile(
    r"\b(?:do not|don['’]?t|never|stop)\s+(?:\w+\s+){0,2}?"
    r"(?:chang|edit|modify|writ|overwrit|touch|mov|renam|delet|remov|run|execut)\w*"
    r"|\bwithout (?:asking|checking with|my)\b|\b(?:ask|check with|confirm with|wait for)\s+me\s+(?:before|first)\b"
    r"|\bread[- ]only\b|\bmy (?:approval|permission|ok)\b", re.I)


@dataclass(frozen=True)
class Verdict:
    allow: bool
    why: str = ""  # why the person is asked ("" when allowed)


YES = Verdict(True)


@dataclass
class Autopilot:
    """What the tools ask before they ask the person. ``mode()`` and ``always_ask()``: the settings,
    read each time, so that switching back to "ask" holds from the very next action on."""

    mode: Callable[[], str]
    always_ask: Callable[[], str] = lambda: ""

    @property
    def on(self) -> bool:
        """Does anything go ahead without the person?"""
        return self.mode() in ("auto", "bypass")

    @property
    def listed(self) -> tuple[str, ...]:
        """The person's own list, for ``oracle.risks``."""
        return risks.listed_words(self.always_ask())

    def judge(self, risk: str, said: Iterable[str] = (), *, looks: bool = False) -> Verdict:
        """May an action with this risk (``oracle.risks``; "" for an ordinary one) go ahead without
        the person? ``said``: what the person wrote in the chat. ``looks``: it only shows something,
        which no "don't change anything" is about."""
        mode = self.mode()
        if risk in risks.ALWAYS or (risk and mode != "bypass"):
            return Verdict(False, risks.WHY.get(risk, risks.UNKNOWN))
        if mode == "bypass":
            return YES
        if mode != "auto":
            return Verdict(False)
        return Verdict(False, WHY_LIMIT) if not looks and sets_limit(said) else YES

    def status(self) -> dict:
        """``Status.approvals`` and the answer of PUT /api/approvals. An app from before 3.8 reads
        only ``mode``: to it, bypass is "auto", which is nearer to the truth than "ask"."""
        mode = self.mode()
        return {"mode": "auto" if mode == "bypass" else mode if mode in MODES else "ask", "bypass": mode == "bypass",
                "alwaysAsk": self.always_ask()}


def sets_limit(said: Iterable[str]) -> bool:
    """Did the person set a limit in this chat? (Of a long message, with a document pasted into it,
    only the beginning and the end are the person's words.)"""
    return any(_LIMIT.search(text if len(text) <= 4_000 else text[:2_000] + "\n" + text[-2_000:])
               for text in said if isinstance(text, str))
