"""The tool loop: one reply in which the model may call tools.

``run_loop`` asks the model, runs the one tool it called, hands the result back and asks
again, until the model answers in text or a limit says it must. It knows no tool by name: the
tools, the limits and the budgets come in a ``RunPlan``, and everything it reports goes to a
``StepSink`` (the generation in ``oracle.chats``).

What it guarantees, whatever the model does:

* One tool call per model turn (``parallel_tool_calls: false``; extra calls are dropped).
* Every request it builds is one llama-server accepts: it never ends with an assistant
  message, an assistant call message always carries valid JSON arguments, a tool message always
  has ``content``, and it adds no system message.
* Call markup the model wrote as plain text is never run and never reaches the reader.
* A reply ends in bounded time and a bounded number of steps, with one final answer that is
  asked for with ``tool_choice: "none"`` and the same ``tools`` array (so llama.cpp's prompt
  cache stays valid).

* A long job (``RunPlan.total_seconds``, Oracle 3.12) goes on for hours: every step that gets
  somewhere gives it more time and more steps. When the context fills up, the model writes notes on
  what it did, and they take the place of the older steps. Nobody answers a question in the
  person's place: a step that asks waits, and the clock stands still.

Dependency rule: this module imports only the standard library, ``oracle.schema``,
``oracle.tools`` (and its ``prompt``), ``oracle.worktime`` and the errors of ``oracle.llamasrv``.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from oracle.llamasrv import EFFORT_BUDGET_MESSAGE, EFFORT_FIELDS, MSG_CONTEXT_FULL, ModelLost, ModelOutputError
from oracle.schema import MAX_STEP_DETAIL, UserError
from oracle.tools import Promise, RunPlan, StepSink, Tool, ToolContext, ToolResult, clean_name, defang
from oracle.tools import prompt as texts
from oracle.worktime import span_text

log = logging.getLogger(__name__)

__all__ = ["run_loop"]

# ---------------------------------------------------------------------------
# Limits (ceilings; what a small context really allows is decided by the budget in the plan)
# ---------------------------------------------------------------------------

MAX_ROUNDS = 8  # model turns that end in a tool call, per reply (RunPlan.max_rounds)
WEB_MAX_ROUNDS = 14  # the same for a reply that may search the web: several searches, and pages read in between
PER_TOOL = {"web_search": 8, "read_page": 8, "search_files": 3, "read_file": 6}  # calls per reply
MAX_SECONDS = 900.0  # one reply, not counting model loading (RunPlan.max_seconds)
STEP_MAX_TOKENS = 8192  # max_tokens of one step, when that much is free
SCREEN_TOOL = "computer"  # the tool whose older pictures are taken out (RunPlan.compact)
SCREEN_STEP_MAX_TOKENS = 2048  # the same for a screen run (RunPlan.step_max_tokens)
STEP_HEADROOM = 256  # tokens left free beside max_tokens
FORCED_MAX_TOKENS = 512  # a forced first call: Qwen's grammar allows text before it ...
CHASE_MAX_TOKENS = 1024  # the call a reply promised but did not make (RunPlan.promises): room for its task
MAX_INSISTS = 2  # times a reply is sent back for a look or a deed it only wrote about (RunPlan.insist)
KEEP_MORE = (8, 5)  # a long job tries first whether it is enough to shorten what is older than so many results
KEEP_RESULTS = 3  # the newest tool results stay whole when a reply gets a new share of steps (RunPlan.shares)
MAX_CHASED = 8  # such calls per reply, whatever the promises allow
FORCED_THINK_BUDGET = 256  # ... and thinking: a model that thinks gets this budget, and the room
ANSWER_ROOM = 1024  # beside a thinking budget: room for the call or the answer after it
LOW_ROOM = 4096  # an answer forced with less room than this may think a third of it at most
MAX_BAD_CALLS = 3  # malformed calls in a row, then the answer is forced
MAX_REPEATS = 2  # the same call again: not run; this many times in a row forces the answer
MAX_REFUSALS = 3  # screen runs: refused actions, then the run ends
RESCUE_MAX_TOKENS = 2048  # the request after the model stumbled twice
FINAL_MAX_TOKENS = 1024  # the last request when the time is up
FINAL_SECONDS = 120.0  # and how long it may take
GUARD_REPLY_TOKENS = 2048  # screen runs: room the next step needs for its answer ...
GUARD_MARGIN = 300  # ... and for what the template adds
GUARD_SUMMARY_TOKENS = 1024  # max_tokens of the summary once that room is gone
GUARD_SUMMARY_HEADROOM = 64
MIN_MAX_TOKENS = 64  # max_tokens is never asked for below this
# Long jobs (Oracle 3.12, RunPlan.total_seconds).
NOTES_TOKENS = (300, 1_500)  # the least and the most room for the notes that take the place of older steps
NOTES_MARGIN = 400  # tokens the question for them and the template add
NOTES_LAST = 12  # the last steps that Oracle itself names beside them ...
NOTES_REFUSED = 10  # ... and what the person said no to
CUT_SHOWN = 300  # characters of a call that was cut off which the model is told
MAX_CUTS = 3  # turns in a row that the context cut off are sent back to work; so many new steps forgive one:
CUT_FORGIVEN = 4
TURN_MARGIN = 1.25  # room for the next turn: the longest of the last turns, and a little more ...
CUT_MARGIN = 1.5  # ... and after a turn that was cut off, which would have been longer
IDLE_ENDS = 2  # with an asked-for time: how often in a row a turn without a step is sent back to work
LIMIT_SPARE = (0.2, 300.0)  # of a time that is a limit: the share, and the most seconds, kept for the answer
LAST_SECONDS = 300.0  # so long before the end of a long reply the model is told to finish its last change ...
CLOSING_SECONDS = 150.0  # ... and so long before it, it gets no more tools and writes the closing words
CLOSING_CHARS = 400  # when the time runs out in the middle of a text: from this length on it counts as those words
READ_AGAIN = 3  # files read again without a change in between, before the model is told that this leads nowhere
NAMES_SHARE = 10  # the names in the files that were written get at most one part in this many of the space
MIN_GRACE = 120.0  # "until 6 PM", and the answer to a question came later: time to finish
WORK_LEFT_MIN = 60.0  # ... while at least this many seconds are left
# Oracle 2.7.1: a slow model (one that writes a few tokens a second because it doesn't fit in the
# graphics card) may think for the whole reply's time and never answer. When the model's speed is
# known, a step's thinking is capped at what it can write in this share of the time that is left,
# so the rest of the time is there for the answer.
THINK_TIME_SHARE = 0.5
MIN_TIME_THINK = 256  # the time cap never goes below this many tokens
MIN_SPEED_TOKENS = 32  # a turn that wrote fewer tokens than this says little about the speed
# llama-server accepts a per-request thinking budget. None: nothing is sent (not every build
# honours it); a number is sent as "reasoning_budget_tokens" with every step that offers tools.
TOOL_REASONING_BUDGET: int | None = None

# A command that may well change a file ("2>&1" doesn't): then reading it again is no going round.
WRITES = re.compile(r"(?<![0-9&=-])>(?!&)|\b(?:sed -i|mv|cp|tee|patch|git|Set-Content|Out-File|Add-Content)\b")

_POLL = 0.25  # seconds between two looks at the reply's clock while a step is awaited
_CANCEL_GRACE = 5.0  # how long a cancelled step gets to end before the loop moves on without it

Complete = Callable[..., Awaitable[dict]]
"""``complete(model_id, messages, on_delta, extra=<request fields>) -> result`` like
``RouterClient.chat_stream`` (see ``oracle.chats.Completer``)."""


ComeBack = Callable[[ModelLost, bool], Awaitable[bool]]
"""``come_back(error, wrote) -> bool``: wait until a model that went away can answer again
(``wrote``: it had begun this turn). False: it doesn't, and the reply ends with the error."""


class _TimeUp(Exception):
    """The reply's time ran out while a step was awaited (the step was cancelled)."""


class _Timer:
    """The time a reply has left. It stands still while it is paused: while the model is being
    loaded and while a step waits for the user."""

    def __init__(self, clock: Callable[[], float], seconds: float, total: float = 0.0, grace: float | None = None):
        """``total``: the most ``more`` can make of it (0: it can't). ``grace``: the total ends at a time of day,
        so a pause uses it up too; at most this much of it is left after a long one."""
        self._grace = grace
        self._clock = clock
        self._start = clock()
        self._deadline = self._start + max(0.0, float(seconds))
        self._end = self._start + total if total > 0 else self._deadline
        self._deadline = min(self._deadline, self._end)
        self._paused: float | None = None

    def left(self) -> float:
        return math.inf if self._paused is not None else self._deadline - self._clock()

    def pause(self) -> None:
        if self._paused is None:
            self._paused = self._clock()

    def resume(self) -> None:
        if self._paused is not None:
            now = self._clock()
            stood = now - self._paused
            self._start += stood
            self._deadline += stood
            if self._grace is None:
                self._end += stood
            else:
                self._end = max(self._end, now + min(self._grace, max(0.0, self._end - self._paused)))
                self._deadline = min(self._deadline, self._end)
            self._paused = None

    def used(self) -> float:
        """The time that counted so far."""
        return (self._paused if self._paused is not None else self._clock()) - self._start

    def more(self, seconds: float) -> None:
        """At least ``seconds`` from now, within the total."""
        now = self._paused if self._paused is not None else self._clock()
        self._deadline = min(self._end, max(self._deadline, now + seconds))

    def whole(self) -> float:
        """What is left of the total, whatever ``more`` does."""
        return math.inf if self._paused is not None else self._end - self._clock()

    def at_end(self) -> bool:
        """The total is used up (not only the time since the last ``more``)."""
        return self._deadline >= self._end

    def restart(self, seconds: float) -> None:
        self._paused = None
        self._deadline = self._end = self._clock() + seconds


async def _within(timer: _Timer, awaitable: Awaitable[Any]) -> Any:
    """Await ``awaitable`` inside what is left of the reply's time. When the time runs out, or
    when the reply itself is cancelled, what was awaited is cancelled first.

    The clock is looked at every ``_POLL`` seconds (not one fixed timeout), because the time
    left can grow while a step runs: it stands still while the step waits for the user."""
    task = asyncio.ensure_future(awaitable)
    try:
        while True:
            left = timer.left()
            if left <= 0:
                raise _TimeUp
            done, _ = await asyncio.wait({task}, timeout=min(_POLL, max(left, 0.001)))
            if done:
                return task.result()
    except BaseException:
        if task.done():
            if not task.cancelled():
                task.exception()  # (looked at, so asyncio doesn't report it as never retrieved)
        else:
            task.cancel()
            try:
                await asyncio.wait({task}, timeout=_CANCEL_GRACE)
            except asyncio.CancelledError:  # a second cancel: the first one is raised below anyway
                pass
            if not task.done():
                log.warning("A step of a reply did not end when it was cancelled")
        raise


@dataclass
class _Shot:
    """A tool result with pictures (a screenshot) in the run, and what is left of it."""

    call_index: int  # index in the run of the assistant message that made the call
    index: int  # index in the run of the message that holds the pictures
    text: str  # the tool result's text
    short: str  # what the caption becomes once a newer screenshot exists
    parts: list[dict]  # the picture parts
    in_tool: bool  # the pictures are in the tool message (else in a user message after it)
    call_id: str = ""
    name: str = ""
    removed: bool = False


def _parse_args(raw: Any) -> dict | None:
    """The arguments of a call as a dict, or None when they are not a JSON object."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    try:
        value = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if math.isfinite(value) else None


def _join(*pieces: str) -> str:
    return " ".join(p for p in pieces if p)


def _by_number(sources: Any, *, copies: bool = False) -> dict[int, dict]:
    """The sources of a list by their number ``n`` (entries without one are left out).
    ``copies``: deep copies, so that a later change to an entry can be seen."""
    out: dict[int, dict] = {}
    if not isinstance(sources, (list, tuple)):
        return out
    for source in sources:
        n = source.get("n") if isinstance(source, dict) else None
        if isinstance(n, int) and not isinstance(n, bool):
            out[n] = copy.deepcopy(source) if copies else source
    return out


def _gap(text: str) -> str:
    """What must be written after ``text`` so that what follows starts a new paragraph."""
    if not text or text.endswith("\n\n"):
        return ""
    return "\n" if text.endswith("\n") else "\n\n"


async def run_loop(*, complete: Complete, model_id: str, history: list[dict], plan: RunPlan, sink: StepSink,
                   make_context: Callable[[int, bool], ToolContext],
                   before_step: Callable[[], Awaitable[bool]],
                   clock: Callable[[], float] = time.monotonic, come_back: ComeBack | None = None) -> dict:
    """Write one reply with the tools of ``plan``.

    ``complete(model_id, messages, on_delta, extra=...)`` writes one model turn (see
    ``oracle.chats.Completer``). ``history`` is the request for the reply without tools (the
    one system message, the earlier turns, the newest user message); the loop never changes it
    and appends the messages of this reply's steps to it. ``make_context(budget_chars,
    more_room)`` builds the ToolContext for one tool run (the loop sets its ``update_step``).
    ``before_step()`` is awaited before every model turn: it waits for the model if it is being
    loaded again and returns True when it was (the plan then re-reads the context size), and it
    raises UserError when another model is current now. ``clock`` is the reply's clock.

    Text and thinking go to ``sink.on_delta`` as they arrive (a blank line between two steps),
    steps to ``sink.step``, quiet lines for the user to ``sink.notice``.

    Returns a result like the completer's: ``content`` and ``reasoning`` are everything that
    was passed on, ``stats`` the figures of all steps together (``steps`` = model turns),
    ``toolCalls`` is empty. When the reply ends without any answer text because the model
    stumbled, ``problem`` says how: ``"call-unreadable"`` (it wrote a tool call nobody could
    read), ``"cut-in-call"`` (the context ended inside a call) or ``"time-up"`` (the reply's time
    ran out, and the last short request wrote no answer either).

    Raises what ``complete`` and ``before_step`` raise (a full context, an unreachable
    llama-server, a changed model: only a model that went away is asked again, when ``come_back`` says that it
    is there), ``asyncio.TimeoutError`` when the
    time ran out and even the last short request wrote nothing, and ``CancelledError`` when the
    reply is stopped (whatever was awaited is cancelled first)."""
    return await _Run(complete, model_id, history, plan, sink, make_context, before_step, clock, come_back).go()


class _Run:
    """The state of one ``run_loop`` call."""

    def __init__(self, complete: Complete, model_id: str, history: list[dict], plan: RunPlan, sink: StepSink,
                 make_context: Callable[[int, bool], ToolContext], before_step: Callable[[], Awaitable[bool]],
                 clock: Callable[[], float], come_back: ComeBack | None = None):
        self.complete = complete
        self.come_back = come_back
        self.model_id = model_id
        self.history = list(history)
        self.plan = plan
        self.sink = sink
        self.make_context = make_context
        self.before_step = before_step
        self.clock = clock

        self.tools: dict[str, Tool] = {t.spec.name: t for t in plan.tools}
        self.specs = [t.spec for t in plan.tools]
        self.tools_array = [s.openai() for s in self.specs]
        self.screen = plan.max_actions is not None
        self.choice: Any = "auto"
        if plan.force_tool and plan.force_tool in self.tools:
            self.choice = {"type": "function", "function": {"name": plan.force_tool}}

        self.run: list[dict] = []  # the messages of this reply's steps
        self.shots: list[_Shot] = []
        self.rounds = self.actions = self.bad = self.refused = self.failures = self.repeats = 0
        self.last_call: tuple[str, str] | None = None
        self.used: Counter[str] = Counter()  # runs per tool
        # The share of steps the reply is in (RunPlan.shares): what was used up before it, and what it brought.
        self.shares = 0
        self.rounds_before = 0
        self.used_before: Counter[str] = Counter()
        self.done: set[tuple[str, str]] = set()  # the calls that worked (name, arguments)
        self.new_done = 0  # ... for the first time, in this share
        self.worked: Counter[str] = Counter()  # runs per tool that ended well
        self.chasing: Promise | None = None  # the reply said it used this tool and did not: the call is asked for
        self.chased = 0  # calls made while chasing
        self.asked: set[str] = set()  # the tools that were chased
        self.answer = ""  # the reply's own last turn, before the chase began
        self.insisted = 0  # times a turn without a call was sent back (RunPlan.insist)
        self.taken_back = ""  # the text of the first such turn that was made up: shown again if nothing better comes
        self.used_tokens = 0  # tool results so far, against plan.tool_tokens
        self.no_think = False  # thinking is switched off for the requests that are left
        self.rescue = False  # the model stumbled twice: one short forced answer
        self.guard = False  # a screen run that ran out of context: a short summary
        self.problem = ""
        self.step: dict | None = None  # the step whose tool is running
        self.step_n = 0

        self.gate = texts.MarkupGate()
        self.content = ""  # all text passed on to the sink
        self.reasoning = ""
        self.turn_content = ""  # the same, of the model turn that is being written
        self.turn_reasoning = ""
        self.gap_content = self.gap_reasoning = False

        # A long job (Oracle 3.12): max_seconds is the time without anything new, total_seconds the whole.
        self.long = plan.total_seconds > 0 and not self.screen
        self.timer = _Timer(clock, plan.max_seconds, plan.total_seconds if self.long else 0.0,
                            max(MIN_GRACE, plan.total_seconds - plan.work_seconds) if self.long and plan.work_until else None)
        self.log: list[tuple[str, bool]] = []  # a line on every step, and whether the person said no to it
        self.notes = ""  # the newest notes, which stand in the run in place of older steps
        self.noted_at = -1  # the step they were taken after
        self.recovered = False  # a stumble was answered with fresh notes, and nothing new has worked since
        self.fresh = False  # do that before the next turn
        self.long_turn = 0  # tokens of the longest of the last turns: the next one may need as much
        self.names: dict[str, list[str]] = {}  # the names the files of this job define, by the step's detail, newest last
        self.looked: set[tuple[str, str]] = set()  # the files that were read ...
        self.read_again = 0  # ... and how many of them again since the last change
        self.hurried = False  # the model was told that the end is near
        self.told_chars = 0  # how long a call may be, as the model was told after one was cut off
        self.cuts = 0  # turns that the context cut off, less those that new work made up for
        self.since_cut = 0  # new steps that worked, towards the next one forgiven
        self.idle_ends = 0  # turns in a row without a step that were sent back to work
        self.wrapped = False  # the model was told that the asked-for time is over
        self.time_step: dict | None = None  # the step that says how long Oracle works
        self.scale = 1.0  # real tokens per estimated token
        self.t0 = clock()
        self.turns = 0  # model turns that came back
        self.last_prompt: int | None = None
        self.completion_tokens = 0
        self.have_completion = False
        self.thinking_ms = 0
        self.generation_seconds = 0.0
        # The prompt of the next request: the real figure of the last turn plus an estimate of
        # what was added since; an estimate of everything until there is a real figure.
        self.real_prompt: int | None = None
        self.turn_tokens: int | None = None  # what the last turn wrote (it becomes a call message)
        self.pending = 0
        self.history_estimate = texts.est_messages_tokens(self.history) + texts.est_tools_tokens(self.specs)
        speed = plan.speed
        self.speed = float(speed) if isinstance(speed, (int, float)) and not isinstance(speed, bool) \
            and math.isfinite(speed) and speed > 0 else None  # tokens a second

    # -- the loop ------------------------------------------------------------------------

    async def go(self) -> dict:
        self._show_time()
        while True:
            await self._check_model()
            if self.fresh:
                self.fresh = False
                await self._recover(texts.NOTES_CIRCLES)
            await self._make_room(turn=True)
            if self.plan.compact:
                self._compact()
            self._check_room()
            if self._closing():
                self._say(texts.CLOSING)
                self.choice, self.no_think = "none", True
            self._begin_turn()
            try:
                raw = await _within(self.timer, self.complete(self.model_id, self.history + self.run,
                                                              self._on_delta, extra=self._extra()))
            except _TimeUp:
                self._end_turn()
                text = self.turn_content.strip()
                # (at work, a sentence is what the model was about to do, not an answer)
                return await self._time_up(self.chasing is not None or len(text) >= (
                    CLOSING_CHARS if self.long and self.step_n and self.choice != "none" else 1))
            except ModelOutputError:
                self._end_turn()
                if self.chasing is not None:
                    return self._result("stop")
                self.problem = "call-unreadable"
                if await self._gives_up():
                    return self._result("stop")
                continue
            except ModelLost as exc:
                self._end_turn()
                if self.chasing is not None:
                    return self._result("stop")  # (the answer is written)
                if not await self._came_back(exc):
                    raise
                continue
            except UserError as exc:
                self._end_turn()
                if exc.message != MSG_CONTEXT_FULL or self.turn_content or not await self._recover(full=True):
                    raise
                continue
            self._end_turn()
            raw = raw if isinstance(raw, dict) else {}
            self._add_stats(raw)
            finish = raw.get("finishReason") if isinstance(raw.get("finishReason"), str) else ""
            calls = [] if self.choice == "none" else [c for c in raw.get("toolCalls") or () if isinstance(c, dict)]
            wrote = bool(self.turn_content.strip())
            cut = bool(calls) and finish == "length"
            if self.chasing is not None:
                # The answer is written; only the promised calls are still asked for.
                promise, forced = self.chasing, isinstance(self.choice, dict)
                worked = False
                if calls and not cut:
                    before = self.worked[promise.tool]
                    await self._call(calls[0])
                    worked = self.worked[promise.tool] > before
                elif forced or cut:
                    return self._result("stop")  # (it does not call even when it must)
                if self.choice == "none" or self.chased >= MAX_CHASED or self.timer.left() <= 0:
                    return self._result("stop")
                if worked and promise.again and self.worked[promise.tool] < max(1, promise.limit):
                    self._ask_again()
                    continue
                following = self._owes()
                if following is None:
                    return self._result("stop")
                self._chase(following)
                continue
            if finish == "length" and self._unfinished(cut):
                if await self._after_cut(calls[0] if calls else None):
                    continue
                if cut or not wrote:  # (a text without a call ends below, shown as cut off)
                    self.problem = "cut-in-call" if cut else self.problem
                    if self._stumbled(futile=True):
                        return self._result(finish)
                    continue
            if not wrote and (not calls or cut):
                # Nothing a reader can use: no text and no call (reported for small models right
                # after a tool result), only thinking, only call markup that was held back, or
                # a call the context cut off.
                self.problem = "cut-in-call" if cut else "call-unreadable" if self.gate.held() else self.problem
                if await self._gives_up(futile=finish == "length" and (
                        cut and self.long or not calls and bool(self.turn_reasoning.strip()))):
                    return self._result(finish)
                continue
            if not calls or cut:
                if not cut and finish != "length" and self._keep_working():
                    continue
                owed = self._owes() if not cut and finish != "length" else None
                if owed is not None:
                    self._chase(owed)
                    continue
                if not cut and finish != "length" and self._insist():
                    continue
                return self._result(finish)  # the answer (a call that was cut off is never run)
            if await self._call(calls[0]):  # further calls of the same turn are dropped
                return await self._time_up(False)

    # -- going on by itself (Oracle 3.8.1) -------------------------------------------------

    async def _came_back(self, lost: ModelLost) -> bool:
        """The model went away while this turn was asked for: wait for it. True: it is there again
        and the turn can be asked for once more. What the turn had written is taken back."""
        if self.come_back is None or self.screen:  # (what is on the screen went on without us)
            return False
        wrote = bool(self.turn_content or self.turn_reasoning)
        self.timer.pause()
        try:
            if not await self.come_back(lost, wrote):
                return False
        finally:
            self.timer.resume()
        # (with the blank line that led into the turn)
        text, thinking = self.turn_content and self.content[:-len(self.turn_content)].rstrip(), \
            self.turn_reasoning and self.reasoning[:-len(self.turn_reasoning)].rstrip()
        cut = (len(self.content) - len(text) if self.turn_content else 0,
               len(self.reasoning) - len(thinking) if self.turn_reasoning else 0)
        if any(cut):
            self.sink.take_back(*cut)
            self.content = text if self.turn_content else self.content
            self.reasoning = thinking if self.turn_reasoning else self.reasoning
        self.real_prompt = None  # (another prompt cache, perhaps another context size)
        return True

    def _rounds_up(self) -> bool:
        """The model turns with a call are used up, those of this share."""
        return self.rounds - self.rounds_before >= max(1, self.plan.max_rounds)

    def _next_share(self) -> bool:
        """A limit is reached. True: the reply goes on with a new share of steps, because what it
        did in this one got somewhere (at least every fourth step was new and worked) and there
        is room once the older results are shortened."""
        steps = self.rounds - self.rounds_before
        if self.screen or self.chasing is not None or self.shares >= self.plan.shares or self.choice != "auto" \
                or self.new_done < max(1, steps // 4) or self.timer.left() <= 0:
            return False
        if not self.long:  # (a long job makes room when it needs it, see _make_room)
            self._shorten_results()
            if self._free() < self._room_wanted():
                return False
        self.shares += 1
        self.rounds_before, self.used_before = self.rounds, Counter(self.used)
        self.used_tokens = self.new_done = 0
        return True

    def _shorten_results(self, keep: int = KEEP_RESULTS) -> None:
        """Keep the beginning and the end of the older tool results, and drop the thinking of their
        steps: the newest ``keep`` stay as they are."""
        results = [i for i, m in enumerate(self.run) if m.get("role") == "tool" and isinstance(m.get("content"), str)]
        old = results[:max(0, len(results) - keep)]
        names: list[str] | None = [] if self.long else None  # (the newest of two looks at a file keeps its names)
        for index in reversed(old):
            short = texts.shortened(self.run[index]["content"], names=names)
            if short:
                self._replace(index, {**self.run[index], "content": short})
        for index in reversed(range(old[-1] if old else 0)):  # (the calls stand before their results)
            message = self.run[index]
            if message.get("role") == "assistant" and "reasoning_content" in message:
                self._replace(index, {k: v for k, v in message.items() if k != "reasoning_content"})
            if self.long and message.get("tool_calls"):  # (a program or a file that was written)
                short_call = _short_call(self.run[index], names)
                if short_call is not None:
                    self._replace(index, short_call)

    # -- long jobs (Oracle 3.12) -----------------------------------------------------------

    def _free(self) -> int:
        """What the context has left beside the room for the answer."""
        return self.plan.n_ctx - self._prompt() - self.plan.reserve

    def _room_wanted(self) -> int:
        """The least that must be free for the next steps."""
        return max(2 * texts.TOOL_RUN_MIN_TOKENS, self.plan.tool_tokens // 3)

    def _turn_room(self) -> int:
        """What the next turn needs to be written in full, going by the last ones. At most half of what the
        context holds beside the conversation: more can't be had."""
        if not self.long_turn:
            return 0
        space = self.plan.n_ctx - int(self.history_estimate * self.scale)
        return min(int(self.long_turn * TURN_MARGIN) + STEP_HEADROOM, max(0, space // 2))

    async def _make_room(self, carry: int = 0, *, turn: bool = False) -> None:
        """The context is nearly full: shorten the older results, and when that doesn't bring much, let
        notes take the place of the older steps. ``carry``: tokens of a call that isn't in the run yet.
        ``turn``: the model is about to write, which takes room too."""
        if not self.long or self.choice != "auto" or self.chasing is not None or not self.run:
            return
        wanted, turn_room = self._room_wanted(), self._turn_room() if turn else 0

        def enough(times: int) -> bool:
            return self._free() >= times * wanted and self.plan.n_ctx - self._prompt() >= turn_room

        if enough(1):
            return
        # (Twice as much, or it would shorten something before every step, and the model would have to read
        # the whole request again each time.)
        before = self._prompt()
        for keep in (*KEEP_MORE, KEEP_RESULTS, 1, 0) if carry else (*KEEP_MORE, KEEP_RESULTS, 1):  # (with one under way, that is the newest)
            self._shorten_results(keep)
            if enough(2):
                log.info("A long reply made room: about %d tokens instead of %d (older steps shortened)", self._prompt(), before)
                return
        if await self._take_notes(carry=carry):
            log.info("A long reply made room: about %d tokens instead of %d (with notes)", self._prompt(), before)

    # -- a turn that the context cut off ---------------------------------------------------

    def _unfinished(self, cut: bool) -> bool:
        """A turn ended because there was no room for more. True: it isn't the reply's end, because the
        reply is at work (a plain long text without any step ends as it always did)."""
        return self.long and self.choice == "auto" and self.chasing is None \
            and (cut or bool(self.run) or self._work_left() >= WORK_LEFT_MIN)

    async def _after_cut(self, call: dict | None) -> bool:
        """Make room and send the model back to work. The call that was cut off is not carried out.
        False: this happened too often without new work in between, so the same would happen again."""
        self.cuts += 1
        self.since_cut = 0
        wrote = self.turn_tokens or texts.est_tokens(self.turn_content + self.turn_reasoning + str((call or {}).get("arguments") or ""))
        self.long_turn = max(self.long_turn, int(wrote * CUT_MARGIN))
        log.info("A turn of a long reply was cut off after %d tokens (%d in a row)", wrote, self.cuts)
        if self.cuts > MAX_CUTS:
            return False
        await self._make_room(turn=True)
        # A length that fits at any later turn too (_turn_room), not only now: half of that room for thinking, about
        # three characters a token. After another cut it is less.
        space = self.plan.n_ctx - int(self.history_estimate * self.scale)
        room = min(self.plan.step_max_tokens or STEP_MAX_TOKENS, space // 2, self.plan.n_ctx - self._prompt() - STEP_HEADROOM)
        chars = min(room // 2 * 3, self.told_chars * 2 // 3 if self.told_chars else room * 3)
        self.told_chars = chars = max(1_000, chars // 500 * 500)
        self.long_turn = min(self.long_turn, chars // 3 * 2)  # (what it writes when it heeds that)
        if call is not None:
            name = str(call.get("name") or "")
            began = " ".join(str(call.get("arguments") or "")[:CUT_SHOWN].split())
            words = texts.CUT_CALL.format(name=name if texts.TOOL_NAME_RE.fullmatch(name) else texts.UNKNOWN_TOOL_NAME,
                                          began=await self._verify(defang(began)), chars=chars)
            self.log.append((texts.CUT_LINE.format(began=began[:100]), False))
        else:
            words = (texts.CUT_TEXT if self.turn_content.strip() else texts.CUT_THINKING).format(chars=chars)
        self._send_back(" ".join([words, *self._reminders()[1:]]))
        return True

    def _reminders(self) -> list[str]:
        """What was told to the model before and must not be lost with the older steps: first the length of a
        call ("": nothing was said), then the time."""
        size = texts.CALL_SIZE.format(chars=self.told_chars) if self.told_chars else ""
        if self.wrapped:
            return [size, texts.TIME_NEARLY_OVER if self.plan.work_limit else texts.TIME_OVER]
        left = self._work_left()
        return [size, texts.TIME_LEFT.format(left=span_text(left))] if left >= WORK_LEFT_MIN else [size]

    async def _recover(self, why: str = "", *, full: bool = False) -> bool:
        """The model stumbled or went in circles in a long job: go on with fresh notes instead of ending
        the reply. Once, until something new has worked."""
        if not self._can_recover():
            return False
        self.recovered = True
        if not await self._take_notes(why, ask=not full):
            return False
        self.bad = self.repeats = 0
        self.last_call = None
        return True

    def _can_recover(self) -> bool:
        return self.long and not self.recovered and self.choice == "auto" and self.chasing is None and self.step_n > 0

    async def _gives_up(self, futile: bool = False) -> bool:
        """``_stumbled``, but a long job goes on with fresh notes first."""
        if (futile or self.failures) and await self._recover():
            self.failures = max(self.failures, 1)
            return False
        return self._stumbled(futile)

    async def _take_notes(self, why: str = "", *, ask: bool = True, carry: int = 0) -> bool:
        """Put notes on what was done in the place of the older steps. The model writes them; when it
        can't, Oracle's own list of the steps has to do. False: there is nothing to replace."""
        calls = [i for i, m in enumerate(self.run) if m.get("tool_calls")]
        if not calls or self.noted_at == self.step_n:
            return False
        self.step_n += 1
        step = {"id": f"s{self.step_n}", "kind": "checklist", "tool": texts.NOTE_TOOL, "status": "running",
                "title": texts.STEP_NOTING, "detail": ""}
        self.sink.step(dict(step))
        space = max(0, self.plan.n_ctx - self.plan.reserve - int(self.history_estimate * self.scale))
        most = max(NOTES_TOKENS[0], min(NOTES_TOKENS[1], space // 4))
        written = await self._ask_for_notes(most, carry) if ask else ""
        self.notes = written or self.notes
        # The newest steps stay as they are, as far as they fit in a third of the space and leave room for a turn.
        fits = min(space // 3, self.plan.n_ctx - int(self.history_estimate * self.scale) - most - 2 * NOTES_MARGIN - carry
                   - texts.est_tokens(self._names_text(space // NAMES_SHARE * 3))
                   - max(self._turn_room(), self.plan.reserve + self._room_wanted()))
        start = len(self.run)
        for index in reversed(calls[-KEEP_RESULTS:]):
            if texts.est_messages_tokens(self.run[index:]) * self.scale > fits:
                break
            start = index
        lines = [line for line, _ in self.log]
        facts = [texts.NOTES_STEPS.format(n=len(lines), lines="\n".join(f"- {line}" for line in lines[-NOTES_LAST:]))]
        refused = list(dict.fromkeys(line for line, no in self.log if no))[-NOTES_REFUSED:]
        if refused:
            facts.append(texts.NOTES_REFUSED.format(lines="\n".join(f"- {line}" for line in refused)))
        names = self._names_text(space // NAMES_SHARE * 3)
        if names:
            facts.append(texts.NOTES_NAMES.format(names=names))
        notes = await self._verify(defang(self.notes or texts.NOTES_NONE))
        told = await self._verify(defang("\n".join([texts.NOTES_GO_ON, *([why] if why else []), *facts,
                                                     *filter(None, self._reminders())])))
        self.run = [{"role": "assistant", "content": notes}, {"role": "user", "content": told}, *self.run[start:]]
        self.shots = []
        self.real_prompt = int((self.history_estimate + texts.est_messages_tokens(self.run)) * self.scale)
        self.pending, self.used_tokens = carry, 0
        self.noted_at = self.step_n
        step.update(status="done", title=texts.STEP_NOTED, note=self.notes or "\n".join(facts))
        step["detail"] = " ".join((self.notes or texts.NOTES_NONE).split())[:MAX_STEP_DETAIL]
        self.sink.step(dict(step))
        return True

    async def _ask_for_notes(self, most: int, carry: int = 0) -> str:
        """The model's own notes ("": it wrote none). ``carry``: see ``_make_room``; the question goes without it."""
        if self._prompt() - carry + most + NOTES_MARGIN > self.plan.n_ctx:
            return ""
        question = {"role": "user", "content": texts.NOTES_ASK.format(words=most // 2)}
        choice, quiet = self.choice, self.no_think
        self.choice, self.no_think = "none", True
        try:
            extra = self._extra()
        finally:
            self.choice, self.no_think = choice, quiet
        extra["max_tokens"] = most
        while True:
            pieces: list[str] = []
            try:
                raw = await _within(self.timer, self.complete(
                    self.model_id, [*self.history, *self.run, question],
                    lambda content, _reasoning, pieces=pieces: pieces.append(content) if isinstance(content, str) else None,
                    extra=extra))
            except ModelLost as exc:
                self.turn_content = self.turn_reasoning = ""
                if not await self._came_back(exc):
                    raise
                continue
            except (_TimeUp, UserError):  # (the time: the next turn sees it too)
                return ""
            stats = raw.get("stats") if isinstance(raw, dict) and isinstance(raw.get("stats"), dict) else {}
            self.completion_tokens += _as_int(stats.get("completionTokens")) or 0
            return texts.strip_call_markup("".join(pieces)).strip()

    def _work_left(self) -> float:
        """What is left of the time the person asked for (0: none was asked for)."""
        plan = self.plan
        if not self.long or plan.work_seconds <= 0:
            return 0.0
        return plan.work_seconds - (self.clock() - self.t0 if plan.work_until else self.timer.used())

    def _spare(self) -> float:
        """How long before the end of the asked-for time the model is told to finish."""
        share, most = LIMIT_SPARE
        return min(most, share * self.plan.work_seconds) if self.plan.work_limit else 0.0

    def _show_time(self) -> None:
        if not self.long or self.plan.work_seconds <= 0:
            return
        self.time_step = {"id": "w0", "kind": "clock", "tool": texts.TIME_TOOL, "status": "done",
                          "title": (texts.STEP_WORK_LIMIT if self.plan.work_limit else texts.STEP_WORK_TIME).format(time=span_text(self.plan.work_seconds)),
                          "detail": self.plan.work_detail[:MAX_STEP_DETAIL]}
        self.sink.step(dict(self.time_step))

    def _keep_working(self) -> bool:
        """A turn without a call, although the person asked for more time than was used: True when the model
        was sent back to work. When it has nothing to add IDLE_ENDS times in a row, it is done."""
        left = 0.0 if self.plan.work_limit else self._work_left()
        if left < WORK_LEFT_MIN or self.choice != "auto" or self.idle_ends >= IDLE_ENDS or self.timer.left() <= 0:
            return False
        self.idle_ends += 1
        done = self.plan.work_seconds - left
        self._send_back(texts.KEEP_WORKING.format(asked=span_text(self.plan.work_seconds), done=span_text(done),
                                                  left=span_text(left)))
        return True

    def _closing(self) -> bool:
        """The whole time of a long job is nearly over: from now on it only writes its closing words."""
        return self.long and self.choice == "auto" and self.chasing is None and self.step_n > 0 \
            and self.timer.whole() <= min(CLOSING_SECONDS, self.plan.total_seconds / 10)

    def _say(self, words: str) -> None:
        """Words of Oracle's at the end of the run."""
        added = {"role": "user", "content": words}
        self.run.append(added)
        self.pending += texts.est_message_tokens(added)

    def _send_back(self, words: str) -> None:
        """The model's turn without a call goes into the run, and ``words`` after it."""
        added = [{"role": "assistant", "content": self.turn_content.strip() and self.turn_content or texts.NO_TEXT},
                 {"role": "user", "content": words}]
        self.run += added
        self.pending += texts.est_messages_tokens(added)
        self.turn_tokens = None

    # -- a call the reply says it made (RunPlan.promise) -----------------------------------

    def _owes(self) -> Promise | None:
        """The next promise the reply's text makes and no call kept."""
        if self.screen or self.choice == "none" or self._rounds_up():
            return None
        for promise in self.plan.promises:
            if promise.tool not in self.tools or promise.tool in self.asked or self.worked[promise.tool]:
                continue
            try:
                if promise.said(self.content):
                    return promise
            except Exception:  # noqa: BLE001 - then the reply ends as it is
                log.debug("A promise could not read the reply", exc_info=True)
        return None

    def _insist(self) -> bool:
        """A turn that says what it is about to do, or what a look showed, and called nothing:
        True when the model was sent back to do it (at most MAX_INSISTS times in a reply)."""
        ask = self.plan.insist
        if ask is None or self.screen or self.choice != "auto" or self.insisted >= MAX_INSISTS \
                or self._rounds_up() or self.timer.left() <= 0:
            return False
        try:
            what = ask(self.turn_content, self.step_n > 0)
        except Exception:  # noqa: BLE001 - then the reply ends as it is
            log.debug("Reading a turn for what it left undone failed", exc_info=True)
            return False
        if what is None:
            return False
        self.insisted += 1
        self._send_back(what.nudge)
        if what.again:
            # (what stands before this turn stays, without the blank line that led into the turn)
            keep = self.content[:len(self.content) - len(self.turn_content)].rstrip()
            self.taken_back = self.taken_back or self.turn_content
            self.sink.take_back(len(self.content) - len(keep))
            self.content = keep
        return True

    def _chase(self, promise: Promise) -> None:
        """Ask for the promised call: the model sees its reply and the nudge, and must call."""
        if self.chasing is None:
            self.answer = self.turn_content
            added = [{"role": "assistant", "content": self.answer}]
            if self.turn_tokens is not None:
                self.pending += self.turn_tokens
                self.turn_tokens = None
            else:
                self.pending += texts.est_message_tokens(added[0])
        else:  # (after another promise's call and its result: the reply once more, then the nudge)
            added = [{"role": "assistant", "content": self.answer}]
            self.pending += texts.est_message_tokens(added[0])
        added.append({"role": "user", "content": promise.nudge})
        self.pending += texts.est_message_tokens(added[1])
        self.run += added
        self.chasing = promise
        self.asked.add(promise.tool)
        self.choice = {"type": "function", "function": {"name": promise.tool}}

    def _ask_again(self) -> None:
        """After a promised call that worked: the model may make the next one, or end."""
        again = self.chasing.again if self.chasing is not None else ""
        last = self.run[-1] if self.run else None
        if again and last is not None and last.get("role") == "tool" and isinstance(last.get("content"), str):
            last["content"] = f"{last['content'].rstrip()}\n\n{again}"
            self.pending += texts.est_tokens(again)

    async def _check_model(self) -> None:
        self.timer.pause()  # loading the model does not count
        try:
            reloaded = await self.before_step()
        finally:
            self.timer.resume()
        if not reloaded:
            return
        if self.plan.refresh is not None:
            n_ctx = _as_int(await self.plan.refresh())
            if n_ctx and n_ctx > 0:
                self.plan.n_ctx = n_ctx
        if self.screen and self.choice != "none":  # what is on the screen was left alone meanwhile
            self._end_screen(texts.SCREEN_RELOADED)

    def _check_room(self) -> None:
        """Screen runs: end the run while there is still room for the summary."""
        if not self.screen or self.choice == "none":
            return
        need = self._prompt() + texts.PICTURE_TOKENS + GUARD_REPLY_TOKENS + GUARD_MARGIN
        if need > self.plan.n_ctx:
            self.guard = True
            self._end_screen(texts.SCREEN_NO_CONTEXT)

    def _extra(self) -> dict:
        """The request fields of the next step. llama.cpp counts thinking in max_tokens, and the
        models Oracle is made for think by default: so a step that may think gets room for its
        thinking budget and for the call or answer after it, a forced call thinks briefly, and
        an answer forced with little room left thinks little."""
        plan = self.plan
        free = plan.n_ctx - self._prompt() - STEP_HEADROOM
        extra = dict(plan.step_extra)
        kwargs = extra.get("chat_template_kwargs")
        thinks = not self.no_think and not (isinstance(kwargs, dict) and kwargs.get("enable_thinking") is False)
        budget = _budget_of(extra) if thinks else None
        if self.guard:
            max_tokens = min(GUARD_SUMMARY_TOKENS, plan.n_ctx - self._prompt() - GUARD_SUMMARY_HEADROOM)
        elif self.rescue:
            max_tokens = min(RESCUE_MAX_TOKENS, free)
        elif isinstance(self.choice, dict):
            if thinks:
                budget = FORCED_THINK_BUDGET if budget is None else min(budget, FORCED_THINK_BUDGET)
                _set_budget(extra, budget)
            max_tokens = min((CHASE_MAX_TOKENS if self.chasing is not None else FORCED_MAX_TOKENS) + (budget or 0), free)
        else:
            cap = plan.step_max_tokens or STEP_MAX_TOKENS
            if thinks and self.choice == "none" and free < LOW_ROOM:
                small = max(MIN_MAX_TOKENS, free // 3)
                budget = small if budget is None else min(budget, small)
                _set_budget(extra, budget)
            if budget is not None:
                cap = max(cap, budget + ANSWER_ROOM)
            max_tokens = min(cap, free)
            if self.long and thinks and self.choice == "auto" and free < min(cap, 2 * STEP_MAX_TOKENS) and (budget is None or budget > free // 2):
                budget = max(MIN_MAX_TOKENS, free // 2)  # (or the thinking leaves no room for the call)
                _set_budget(extra, budget)
            in_time = self._time_think() if thinks else None
            if in_time is not None and in_time + ANSWER_ROOM < max_tokens and (budget is None or in_time < budget):
                _set_budget(extra, in_time)  # (a slow model: thinking that fits in the time left)
        extra.update(tools=self.tools_array, tool_choice=self.choice, parallel_tool_calls=False,
                     max_tokens=max(MIN_MAX_TOKENS, max_tokens))
        if self.no_think:
            kwargs = extra.get("chat_template_kwargs")
            extra["chat_template_kwargs"] = {**(kwargs if isinstance(kwargs, dict) else {}), "enable_thinking": False}
            for key in EFFORT_FIELDS:  # (the reply's thinking level: a template may refuse it with thinking off)
                extra.pop(key, None)
        elif (TOOL_REASONING_BUDGET is not None and self.choice != "none"
              and not any(key in extra for key in EFFORT_FIELDS)):
            extra["reasoning_budget_tokens"] = TOOL_REASONING_BUDGET
        return extra

    def _time_think(self) -> int | None:
        """The most a step may think so that a model of the known speed can still answer in the
        reply's time (None: the speed isn't known, or the clock stands still)."""
        left = self.timer.left()
        if self.speed is None or not math.isfinite(left):
            return None
        return max(MIN_TIME_THINK, int(self.speed * max(0.0, left) * THINK_TIME_SHARE))

    def _stumbled(self, futile: bool = False) -> bool:
        """The rescue ladder. True: the reply ends here. ``futile``: the same request would fail
        the same way (it only thought until max_tokens): straight to the short answer."""
        self.failures += 1
        if futile:
            self.failures = max(self.failures, 2)
        if self.failures == 1:
            return False  # the same request once more
        self._notice(texts.NOTICE_TROUBLE)
        if self.failures == 2:  # one short request that can only answer, without thinking
            self.choice = "none"
            self.no_think = self.rescue = True
            return False
        return True

    async def _time_up(self, has_answer: bool) -> dict:
        """The reply's time is over. With answer text after the last step it ends there;
        otherwise the model gets one short request to answer with what it has."""
        stalled = self.long and not self.timer.at_end()
        seconds = self.plan.total_seconds if self.long and not stalled else self.plan.max_seconds
        minutes = max(1, int(seconds / 60 + 0.5))
        if stalled and self.step_n:
            self._notice(texts.NOTICE_STALLED.format(minutes=minutes))
            self.choice = "none"
        elif self.screen:
            self._end_screen(texts.SCREEN_TIME_LIMIT.format(minutes=minutes))
        else:
            self._notice(texts.NOTICE_TIME_LIMIT.format(minutes=minutes))
            self.choice = "none"
        if has_answer:
            return self._result("stop")
        if self.long and self.step_n:
            self._say(texts.CLOSING)
        self.problem = "time-up"  # (what the reply ends with when even the last request writes no answer)
        self.timer.restart(FINAL_SECONDS)
        await self._check_model()
        self.no_think = True
        extra = self._extra()
        extra["max_tokens"] = max(MIN_MAX_TOKENS, min(FINAL_MAX_TOKENS, extra["max_tokens"]))
        self._begin_turn()
        try:
            raw = await _within(self.timer, self.complete(self.model_id, self.history + self.run, self._on_delta,
                                                          extra=extra))
        except _TimeUp:
            self._end_turn()
            if self.content.strip():
                return self._result("stop")
            raise asyncio.TimeoutError from None
        except ModelOutputError:
            self._end_turn()
            return self._result("stop")
        self._end_turn()
        raw = raw if isinstance(raw, dict) else {}
        self._add_stats(raw)
        return self._result(raw.get("finishReason") if isinstance(raw.get("finishReason"), str) else "")

    # -- text ----------------------------------------------------------------------------

    def _begin_turn(self) -> None:
        self.gate.reset()
        self.turn_content = self.turn_reasoning = ""
        # Text after a step starts a new paragraph, in the answer and in the thinking.
        self.gap_content, self.gap_reasoning = bool(self.content), bool(self.reasoning)

    def _end_turn(self) -> None:
        self._emit(self.gate.flush(), "")

    def _on_delta(self, content: Any, reasoning: Any) -> None:
        self._emit(self.gate.feed(content) if isinstance(content, str) and content else "",
                   reasoning if isinstance(reasoning, str) else "")

    def _emit(self, content: str, reasoning: str) -> None:
        if self.chasing is not None:  # (the answer is written: only the call counts, and its thinking goes back with it)
            self.turn_reasoning += reasoning
            return
        if content:
            self.turn_content += content
            if self.gap_content:
                content, self.gap_content = _gap(self.content) + content, False
            self.content += content
        if reasoning:
            self.turn_reasoning += reasoning
            if self.gap_reasoning:
                reasoning, self.gap_reasoning = _gap(self.reasoning) + reasoning, False
            self.reasoning += reasoning
        if content or reasoning:
            self.sink.on_delta(content, reasoning)

    def _notice(self, text: str) -> None:
        if text:
            self.sink.notice(text)

    def _end_screen(self, reason: str) -> None:
        self.choice = "none"
        self._notice(texts.NOTICE_SCREEN_ENDED.format(reason=reason))

    # -- figures -------------------------------------------------------------------------

    def _prompt(self) -> int:
        """About how many tokens the next request's prompt is."""
        if self.real_prompt is None:
            return int((self.history_estimate + texts.est_messages_tokens(self.run)) * self.scale)
        return max(0, self.real_prompt + self.pending)

    def _add_stats(self, raw: dict) -> None:
        stats = raw.get("stats") if isinstance(raw.get("stats"), dict) else {}
        self.turns += 1
        prompt, completion = _as_int(stats.get("promptTokens")), _as_int(stats.get("completionTokens"))
        if prompt is not None and prompt > 0:
            self.last_prompt = self.real_prompt = prompt
            if self.long:  # (for the size of a request with the older steps gone)
                self.scale = min(1.5, max(0.5, prompt / max(1, self.history_estimate + texts.est_messages_tokens(self.run))))
            self.pending = 0
        else:
            self.real_prompt = None
        self.turn_tokens = completion
        self.long_turn = max(completion or 0, int(self.long_turn * 0.9))
        if completion is not None and completion >= 0:
            self.completion_tokens += completion
            self.have_completion = True
            rate = stats.get("tokensPerSecond")
            if isinstance(rate, (int, float)) and not isinstance(rate, bool) and rate > 0:
                self.generation_seconds += completion / rate
                if completion >= MIN_SPEED_TOKENS and math.isfinite(rate):
                    self.speed = float(rate)  # (the speed now, for the next step's thinking)
        thinking = _as_int(stats.get("thinkingMs"))
        if thinking is not None and thinking > 0:
            self.thinking_ms += thinking

    def _stats(self) -> dict:
        stats: dict[str, Any] = {}
        if self.last_prompt is not None:
            stats["promptTokens"] = self.last_prompt  # the context in use
        if self.have_completion:
            stats["completionTokens"] = self.completion_tokens
            if self.generation_seconds > 0:
                stats["tokensPerSecond"] = round(self.completion_tokens / self.generation_seconds, 2)
        stats["durationMs"] = max(0, int(round((self.clock() - self.t0) * 1000)))
        if self.thinking_ms:
            stats["thinkingMs"] = self.thinking_ms
        stats["steps"] = self.turns
        return stats

    def _result(self, finish: str) -> dict:
        if self.time_step is not None:
            self.sink.step({**self.time_step, "result": texts.STEP_WORKED.format(time=span_text(self.timer.used()))})
        if self.taken_back and not self.content.strip():  # (nothing came in its place: the check of the reply marks it)
            self.content = self.taken_back
            self.sink.on_delta(self.taken_back, "")
        has_text = bool(self.content.strip())
        if self.failures >= 3 and has_text:
            finish = "stop"  # ends as a normal reply; the notice says it may be incomplete
        out: dict[str, Any] = {"content": self.content, "reasoning": self.reasoning,
                               "finishReason": "stop" if finish in ("", "tool_calls") else finish,
                               "stats": self._stats(), "toolCalls": []}
        if not has_text and self.problem:
            out["problem"] = self.problem
        return out

    # -- one tool call -------------------------------------------------------------------

    async def _call(self, call: dict) -> bool:
        """Carry out the model's call and put it and its result into the run. True: the reply's
        time ran out while the tool ran."""
        self.rounds += 1
        self.choice = "auto"  # a forced first call is forced once
        if self.turn_tokens is not None:  # what the model just wrote is part of the next prompt
            self.pending += self.turn_tokens
        await self._make_room(carry=self.turn_tokens or 0)
        name = call.get("name") if isinstance(call.get("name"), str) else ""
        tool = self.tools.get(name)
        args = _parse_args(call.get("arguments"))
        # What goes back into the request must be valid whatever the model wrote: llama-server
        # refuses the whole request when an earlier call has arguments that are not JSON.
        stored_name = name if texts.TOOL_NAME_RE.fullmatch(name) else texts.UNKNOWN_TOOL_NAME
        stored_args = json.dumps(args, ensure_ascii=False) if args is not None else "{}"
        call_id = call.get("id") if isinstance(call.get("id"), str) else ""
        if not call_id or len(call_id) > 64 or not call_id.isprintable():
            call_id = f"call_{self.rounds}"
        valid = tool is not None and args is not None
        key = (stored_name, stored_args)
        repeated = valid and not self.screen and key == self.last_call and not tool.spec.changes_by_itself
        self.repeats = self.repeats + 1 if repeated else 0
        self.last_call = key if valid else None

        step = self._new_step(tool, name, stored_name, args)
        time_up = skipped = False
        went_on = valid and not repeated and self._calls_up(name) and self._next_share()
        if tool is None:
            result = ToolResult(texts.unknown_tool(name, self.specs), ok=False, invalid=True,
                                error=texts.STEP_UNKNOWN_TOOL)
        elif args is None:
            result = ToolResult(texts.unreadable_input(tool.spec), ok=False, invalid=True,
                                error=texts.STEP_UNREADABLE)
        elif self._calls_up(name):
            result = ToolResult(texts.PER_TOOL_LIMIT.format(name=name), ok=False, error=texts.STEP_LIMIT)
            skipped = True
            self.choice = "none"
            self._notice(texts.NOTICE_STEP_LIMIT.format(n=self.rounds - 1))
        elif repeated:
            result = ToolResult(texts.REPEATED_CALL, ok=False, error=texts.STEP_REPEAT)
            skipped = True
            if self.repeats >= MAX_REPEATS and self._can_recover():
                self.fresh = True
            elif self.repeats >= MAX_REPEATS:
                self.choice = "none"
                self._notice(texts.NOTICE_TROUBLE)
        else:
            left = self._room()
            if not self.screen and left < texts.TOOL_RUN_MIN_TOKENS and self._next_share():
                went_on, left = True, self._room()
            if self.long and left < texts.TOOL_RUN_MIN_TOKENS:
                # The call itself is what fills the context (a long file or program): it is carried out
                # whole, and the model keeps its beginning and end.
                short_call = _short_call({"tool_calls": [{"function": {"arguments": stored_args}}]})
                if short_call is not None:
                    before = stored_args
                    stored_args = short_call["tool_calls"][0]["function"]["arguments"]
                    saved = int((texts.est_tokens(before) - texts.est_tokens(stored_args)) * self.scale)
                    self.pending -= min(self.pending, saved)
                    left = self._room()
            if not self.screen and left < texts.TOOL_RUN_MIN_TOKENS:
                result = ToolResult(texts.NO_ROOM, ok=False, error=texts.STEP_NO_ROOM)
                skipped = True
                self.choice = "none"
                self._notice(texts.NOTICE_NO_STEP_ROOM)
            else:
                result, time_up = await self._run_tool(tool, args, step, left)

        if result.acted:
            self.actions += 1
        if result.ok and tool is not None:
            self.worked[name] += 1
            if result.waiting and self.long:  # (a look at a program that still runs: neither new nor a step used up)
                self.rounds_before += 1
                self.used_before[name] += 1
                if result.moving:
                    self.idle_ends = 0
                    self.timer.more(self.plan.max_seconds)
            elif key not in self.done:
                self.done.add(key)
                self.new_done += 1
                if self.long:  # (it gets somewhere: more time, and earlier trouble is forgotten)
                    self.failures = self.insisted = self.idle_ends = 0
                    self.recovered = False
                    self.since_cut += 1
                    if self.cuts and self.since_cut >= CUT_FORGIVEN:
                        self.cuts, self.since_cut = self.cuts - 1, 0
                    self.timer.more(self.plan.max_seconds)
        if self.chasing is not None:
            self.chased += 1
        self.bad = self.bad + 1 if result.invalid else 0
        if result.refused:
            self.refused += 1
        told = ""  # the last line of the result when this was the last call the reply gets
        if result.end_run:
            self._notice(result.end_run)
            self.choice = "none"
        elif result.last:
            self.choice = "none"
        elif self.choice != "none" and not time_up:
            told = self._limit_reached() or (texts.GO_ON if went_on else "")
            if self.choice == "auto" and self.plan.work_seconds > 0 and self.long and not self.wrapped \
                    and self._work_left() <= self._spare():
                self.wrapped, told = True, texts.TIME_NEARLY_OVER if self.plan.work_limit else texts.TIME_OVER
            elif self.wrapped and not self.hurried and not self.plan.work_limit and self.timer.whole() <= LAST_SECONDS:
                self.hurried, told = True, texts.TIME_LAST.format(left=span_text(max(60.0, self.timer.whole() - CLOSING_SECONDS)))
            told = " ".join(filter(None, (self._going_round(tool, key, result), told)))

        text = await self._verify(result.text if isinstance(result.text, str) else str(result.text or ""))
        images = [u for u in result.images or () if isinstance(u, str) and u]
        note = await self._verify(result.image_note) if images and isinstance(result.image_note, str) else ""
        if told and note:
            note = f"{note} {told}"
        elif told:
            text = f"{text.rstrip()}\n\n{told}" if text.strip() else told

        step["status"] = "done" if result.ok else "refused" if result.refused or skipped else "error"
        if result.ok and tool is not None:
            step["title"], detail = self._describe(tool, args or {}, True)
            if detail:
                step["detail"] = detail[:MAX_STEP_DETAIL]
        if result.summary:
            step["result"] = result.summary
        if result.error and not result.ok:
            step["error"] = result.error
        if result.acted:
            step["acted"] = True
        step.pop("ask", None)
        step.pop("askId", None)
        step.pop("autoWhy", None)
        for field, value in (result.step or {}).items():
            if field not in ("id", "status"):
                step[field] = value
        self.step = None
        self.sink.step(dict(step), list(result.sources or ()))
        if self.long:
            self.log.append((_step_line(step), result.refused))
            if result.ok:
                self._keep_names(step, args or {}, text)

        self._append(call_id, stored_name, stored_args, text, images, note, result.short_note or "")
        self.used_tokens += texts.est_tokens(text)
        return time_up

    def _keep_names(self, step: dict, args: dict, text: str) -> None:
        """What the program in this call or its result defines: it goes into the notes later on."""
        name = str(step.get("detail") or "")
        old, new = args.get("old_text"), args.get("new_text")
        if name in self.names and isinstance(old, str) and isinstance(new, str):  # (a part of it was replaced)
            gone, more = texts.outline(old, 1), texts.outline(new, 1)
            found = list(self.names[name])
            at = next((i for i, line in enumerate(found) if line in gone), len(found))
            found = [line for line in found[:at] if line not in more] + more + [line for line in found[at:] if line not in gone + more]
        else:
            found = texts.outline(max((v for v in args.values() if isinstance(v, str)), key=len, default="")) or texts.outline(text)
        if name and found:
            self.names.pop(name, None)
            self.names[name] = found

    def _names_text(self, most: int) -> str:
        """The names in the job's files, the newest first, in at most ``most`` characters."""
        out: list[str] = []
        each = max(200, most * 2 // 5)
        for name, lines in reversed(self.names.items()):
            block = f"{name}:\n{texts.cut_lines(lines, each)}"
            most -= len(block) + 1
            if most < 0:
                break
            out.append(block)
        return "\n".join(out)

    def _going_round(self, tool: Tool | None, key: tuple[str, str], result: ToolResult) -> str:
        """The model reads the same files again and again, because older ones are shortened: tell it so."""
        if not self.long or tool is None or not result.ok:
            return ""
        if tool.spec.kind != "folder" or (result.step or {}).get("change"):
            if (result.step or {}).get("change") or WRITES.search(key[1]):
                self.read_again = 0
            return ""
        self.read_again += key in self.looked
        again = key in self.looked and self.read_again % READ_AGAIN == 0
        self.looked.add(key)
        if not again:
            return ""
        space = self.plan.n_ctx - int(self.history_estimate * self.scale) - NOTES_TOKENS[1] - self.plan.reserve - self._room_wanted()
        return texts.READ_AGAIN.format(chars=max(2_000, space * 3 // 1_000 * 1_000))

    def _calls_up(self, name: str) -> bool:
        """This tool was called as often as one share of the reply allows."""
        return self.used[name] - self.used_before[name] >= self.plan.per_tool.get(name, math.inf)

    def _room(self) -> int:
        """How many tokens the next tool result may have."""
        plan = self.plan
        return min(plan.tool_tokens - self.used_tokens, plan.n_ctx - self._prompt() - plan.reserve)

    def _limit_reached(self) -> str:
        """Check the counters after a call. When one is at its limit: the next request only
        answers, the user gets the notice, and the sentence for the model is returned. (Or the
        reply goes on with a new share of steps, and the model is told that.)"""
        plan = self.plan
        if self.screen:
            if plan.max_actions is not None and self.actions >= plan.max_actions:
                reason = texts.SCREEN_ACTION_LIMIT.format(n=plan.max_actions)
            elif self.refused >= MAX_REFUSALS:
                reason = texts.SCREEN_REFUSED
            elif self.bad >= MAX_BAD_CALLS or self.rounds >= max(1, plan.max_rounds):
                reason = texts.SCREEN_CIRCLES
            else:
                return ""
            self._end_screen(reason)
            return texts.LIMIT_REACHED
        if self.bad >= MAX_BAD_CALLS and self._can_recover():
            self.fresh = True
            return ""
        if self.bad >= MAX_BAD_CALLS:
            self._notice(texts.NOTICE_TROUBLE)
        elif self._rounds_up():
            if self._next_share():
                return texts.GO_ON
            self._notice(texts.NOTICE_STEP_LIMIT.format(n=self.rounds))
        else:
            return ""
        self.choice = "none"
        return texts.LIMIT_REACHED

    def _new_step(self, tool: Tool | None, name: str, stored_name: str, args: dict | None) -> dict:
        self.step_n += 1
        if tool is not None:
            kind = tool.spec.kind
            title, detail = self._describe(tool, args or {}, False)
        else:  # (the name is the model's own text: it is shown, but tidied)
            kind, title, detail = "other", "Tried to use a tool", clean_name(name, 60)
        step = {"id": f"s{self.step_n}", "kind": kind, "tool": stored_name, "status": "running", "title": title,
                "detail": detail[:MAX_STEP_DETAIL]}
        self.sink.step(dict(step))
        return step

    @staticmethod
    def _describe(tool: Tool, args: dict, done: bool) -> tuple[str, str]:
        try:
            title, detail = tool.describe(args, done)
            if isinstance(title, str) and title and isinstance(detail, str):
                return title, detail
        except Exception as exc:  # noqa: BLE001 - a title must never end a reply
            log.debug("Tool %s could not describe a call: %s", tool.spec.name, type(exc).__name__)
        return tool.spec.name, ""

    async def _run_tool(self, tool: Tool, args: dict, step: dict, left: int) -> tuple[ToolResult, bool]:
        plan = self.plan
        name = tool.spec.name
        earlier = tuple(used for used, times in self.used.items() if times > 0)
        self.used[name] += 1
        if self.screen:  # (no share for tool text: screenshots dominate, see _check_room)
            budget, more_room = max(0, plan.n_ctx - self._prompt() - plan.reserve) * 3, True
        else:
            budget = max(0, left) * 3
            more_room = left >= 2 * math.ceil(texts.part_chars(plan.budget_ctx) / 3)
        ctx = self.make_context(budget, more_room)
        ctx.update_step = self._update_step
        ctx.step_id = str(step.get("id") or "")
        ctx.earlier_tools = earlier
        before = _by_number(ctx.reply_sources, copies=True)
        self.step = step
        started = self.clock()
        time_up = False
        try:
            if tool.spec.name != SCREEN_TOOL and hasattr(plan.session, "rest"):
                await plan.session.rest()  # (the screen is the person's again while another tool works)
            result = await _within(self.timer, tool.run(args, ctx))
            if not isinstance(result, ToolResult):
                raise TypeError("a tool must return a ToolResult")
            # A tool may change a source the reply already has in place (read_page marks the
            # page it opened as read). The sink only hears of sources it is handed, so those
            # go along with the new ones.
            mentioned = _by_number(result.sources or ())
            changed = [copy.deepcopy(source) for n, source in _by_number(ctx.reply_sources).items()
                       if n in before and n not in mentioned and source != before[n]]
            if changed:
                result.sources = [*changed, *(result.sources or ())]
        except _TimeUp:
            result, time_up = ToolResult(texts.TOOK_TOO_LONG, ok=False, error=texts.STEP_TOO_LONG), True
        except Exception as exc:  # noqa: BLE001 - a tool that breaks must not end the reply
            # Only these three facts: arguments, addresses, file names, titles and typed text
            # must never reach the log, which paired devices can read.
            log.warning("Tool %s failed in step %s: %s", name, step["id"], type(exc).__name__)
            result = ToolResult(texts.TOOL_CRASHED, ok=False, error=texts.STEP_CRASHED)
        finally:
            self.timer.resume()  # (a step that was still waiting for the user when it ended)
        step["ms"] = max(0, int(round((self.clock() - started) * 1000)))
        return result, time_up

    def _update_step(self, **fields: Any) -> None:
        """``ToolContext.update_step``: the running tool changes its own step, for example
        ``update_step(status="waiting", ask="...")``. While a step waits for the user the
        reply's clock stands still."""
        step = self.step
        if step is None:
            return
        for field, value in fields.items():
            if field != "id":
                step[field] = value[:MAX_STEP_DETAIL] if field == "detail" and isinstance(value, str) else value
        if step.get("status") == "waiting":
            self.timer.pause()
        else:
            self.timer.resume()
            step.pop("ask", None)
            step.pop("askId", None)
            step.pop("autoWhy", None)
        self.sink.step(dict(step))

    async def _verify(self, text: str) -> str:
        """The control-token check on the model's own tokenizer (see RunPlan.verify)."""
        if self.plan.verify is None or not text:
            return text
        try:
            checked = await self.plan.verify(text)
        except Exception as exc:  # noqa: BLE001 - without the check, defang alone applies
            log.debug("The control-token check failed: %s", type(exc).__name__)
            return text
        return checked if isinstance(checked, str) else text

    # -- the messages of the run ---------------------------------------------------------

    def _append(self, call_id: str, name: str, arguments: str, text: str, images: list[str], note: str,
                short: str) -> None:
        """Add one step to the run: the model's call, the tool's result, and the pictures."""
        plan = self.plan
        # The text the model wrote before the call stays in the visible reply, but it is not
        # sent back: Gemma's template would replay it after the tool result, as if it were the
        # answer. The thinking of this step is sent back (both vendors ask for that).
        said = plan.call_content if isinstance(plan.call_content, str) and (self.screen or name == SCREEN_TOOL) else ""
        call_message: dict[str, Any] = {
            "role": "assistant", "content": said,
            "tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}]}
        if self.turn_reasoning.strip():
            call_message["reasoning_content"] = self.turn_reasoning
        call_index = len(self.run)
        self.run.append(call_message)
        if self.turn_tokens is None:
            self.pending += texts.est_message_tokens(call_message)
        parts = [{"type": "image_url", "image_url": {"url": url}} for url in images]
        in_tool = bool(parts) and plan.image_role == "tool"
        tool_message: dict[str, Any] = {"role": "tool", "tool_call_id": call_id, "name": name, "content": text}
        if in_tool:
            tool_message["content"] = [{"type": "text", "text": _join(text, note)}, *parts]
        added = [tool_message]
        if parts and not in_tool:
            added.append({"role": "user", "content": [*parts, {"type": "text", "text": note}] if note else parts})
        if parts:
            if self.shots and not self.shots[-1].removed:
                self._shorten(self.shots[-1])  # only the newest caption restates the task
            self.shots.append(_Shot(call_index, len(self.run) + len(added) - 1, text, short, parts, in_tool,
                                    call_id, name))
        self.run.extend(added)
        self.pending += texts.est_messages_tokens(added)

    def _replace(self, index: int, message: dict) -> None:
        """Put ``message`` in the place of a message of the run (never changed in place: a
        request that is being sent holds the old one)."""
        self.pending += texts.est_message_tokens(message) - texts.est_message_tokens(self.run[index])
        self.run[index] = message

    def _shorten(self, shot: _Shot) -> None:
        if not shot.short:
            return
        if shot.in_tool:
            content: list[dict] = [{"type": "text", "text": _join(shot.text, shot.short)}, *shot.parts]
        else:
            content = [*shot.parts, {"type": "text", "text": shot.short}]
        self._replace(shot.index, {**self.run[shot.index], "content": content})

    def _compact(self) -> None:
        """Pictures of a screen: when one more than ``plan.keep_images`` is in the run, the two
        oldest are taken out and the thinking of the steps before the ones that are kept goes
        with them. Done in pairs, so the part of the prompt llama.cpp has cached changes only at
        every second step."""
        live = [s for s in self.shots if not s.removed and (self.screen or s.name == SCREEN_TOOL)]
        keep = max(1, self.plan.keep_images)
        if len(live) <= keep:
            return
        drop = len(live) - max(1, keep - 1)
        for shot in live[:drop]:
            shot.removed = True
            if shot.in_tool:
                self._replace(shot.index, {"role": "tool", "tool_call_id": shot.call_id, "name": shot.name,
                                           "content": _join(shot.text, shot.short, texts.SCREENSHOT_REMOVED)})
            else:
                self._replace(shot.index, {"role": "user", "content": texts.SCREENSHOT_REMOVED})
        for index in range(live[drop].call_index):
            message = self.run[index]
            if message.get("role") == "assistant" and "reasoning_content" in message:
                self._replace(index, {k: v for k, v in message.items() if k != "reasoning_content"})


def _short_call(message: dict, names: list[str] | None = None) -> dict | None:
    """A call message with only the beginning and end of its long texts (None: it has none)."""
    calls, changed = [], False
    for call in message.get("tool_calls") or ():
        function = call.get("function") or {}
        args = _parse_args(function.get("arguments"))
        if args is not None:
            short = {k: texts.shortened(v, texts.CALL_SHORTENED, names) or v if isinstance(v, str) else v for k, v in args.items()}
            if short != args:
                changed = True
                call = {**call, "function": {**function, "arguments": json.dumps(short, ensure_ascii=False)}}
        calls.append(call)
    return {**message, "tool_calls": calls} if changed else None


def _step_line(step: dict) -> str:
    """One line on a step, for the notes."""
    line = str(step.get("title") or step.get("tool") or "")
    detail = " ".join(str(step.get("detail") or "").split())[:140]
    end = " ".join(str(step.get("error") or step.get("problem") or step.get("result") or "").split())[:100]
    return f"{line}{': ' + detail if detail else ''}{' (' + end + ')' if end else ''}"


def _budget_of(extra: dict) -> int | None:
    """The thinking budget a request carries (llama.cpp reads reasoning_budget_tokens first), or
    None when its thinking is not capped."""
    for key in ("reasoning_budget_tokens", "thinking_budget_tokens"):
        value = extra.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def _set_budget(extra: dict, tokens: int) -> None:
    extra.pop("reasoning_budget_tokens", None)
    extra["thinking_budget_tokens"] = tokens
    extra.setdefault("reasoning_budget_message", EFFORT_BUDGET_MESSAGE)
