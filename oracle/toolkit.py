"""The toolkit: decides, for every reply, which tools the model gets and how the context is shared.

``Toolkit`` is the one ``oracle.tools.ToolProvider``. For each reply it reads the settings, what
the loaded model can do (``ModelCaps``, from ``CapsCache``), the chat's switches and who sent the
message, and returns a ``RunPlan``: the tools, the tools section of the system message, the
budgets of design 2.5, the notices, and the three hooks that talk to llama-server (``count``,
``verify``, ``refresh``). A plan without tools is a plain reply as before, but its history is
still sized for the real context size once that is known.

``CapsCache`` keeps what each loaded model said about itself (``GET /props``): in memory while
the model is loaded, and the last known value per model on disk (``ToolState.caps``) for the
model list. ``loaded()`` is called on every change of a model to "loaded", wake-ups included
(``--fit`` may give a model another context size each time it loads), and counts ``epoch``.

Test mode (``ORACLE_TEST_TOOLS=1``, read once when Oracle starts, ignored by the installed
program): web search and page reading answer from canned texts without touching the network,
and a message that names the tool ``get_code`` gets it as a forced first step (it returns
``ZX-417``) with one tool round, so a real model's run is short and predictable.

Dependency rule: this module imports ``oracle.tools`` (and its ``prompt`` and ``web``),
``oracle.websearch``, ``oracle.llamasrv`` (types only), ``oracle.config`` (types only) and
``oracle.schema``; nothing imports it but ``oracle.app``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
from collections.abc import Awaitable, Callable, Sequence
from datetime import date
from typing import Any

from oracle import websearch
from oracle.llamasrv import ModelCaps, parse_caps
from oracle.schema import MSG_NOT_YET, MSG_WEB_OFF_IN_CHAT, Chat, Message
from oracle.tools import RunPlan, Tool, ToolContext, ToolResult, ToolSpec, clean_name, est_tokens
from oracle.tools import loop as loop_mod
from oracle.tools import prompt as texts
from oracle.tools.web import PageError, PageReader, PageText, ReadPageTool, WebSearchTool

log = logging.getLogger(__name__)

__all__ = ["CapsCache", "Toolkit", "canned_web", "in_test_mode", "make_test_tools"]

# What the person is told (design 1.1). The first three are the greyed rows' lines and the 409
# answers to "Search the web for this" when it can't be done.
MSG_WEB_MASTER_OFF = "Web search is turned off in Settings → Tools."
MSG_NO_TOOLS = "This model can't use tools."
MSG_UPDATE_LLAMA = "Update llama.cpp to use tools: Settings → llama.cpp."
NOTICE_WEB_SWITCHED = "Web search was switched on from {device}."
ANOTHER_DEVICE = "another device"

ASSUMED_CTX = 8_192  # the context size a reply with tools assumes while the real one is unknown
FORCE_CHOICES = ("web_search",)
TEST_ENV = "ORACLE_TEST_TOOLS"
TEST_CODE = "ZX-417"

# The wrapper lines of oracle.tools.wrap_untrusted, after "<" and ">" became "‹" and "›".
_WRAP_OPEN_RE = re.compile(r"^‹‹(?!end of )[a-z ]{1,40} [0-9a-f]{4}››$", re.MULTILINE)
_WRAP_END_RE = re.compile(r"^‹‹end of [a-z ]{1,40} [0-9a-f]{4}››$", re.MULTILINE)


# ---------------------------------------------------------------------------
# What each model can do
# ---------------------------------------------------------------------------


class CapsCache:
    """What each loaded model said about itself (``GET /props?model=<id>&autoload=false``).

    ``router()`` returns the current ``RouterClient`` (None while llama.cpp is not running).
    ``state`` is ``config.ToolState``: the last known value of each model is kept there for the
    model list (``Model.tools``). ``on_change()`` is called when something new was learned.

    * ``get(model_id)``: the capabilities of a model that is loaded now (None: not loaded, or not
      asked yet).
    * ``current(model_id)``: the same, asking llama.cpp when it is not known yet (or waiting for
      the question already under way).
    * ``loaded(model_id)``: the model has just become "loaded" (also after sleeping): ``epoch``
      changes and the question is asked again in the background.
    * ``dropped(model_id)``: the model is no longer loaded; what it said is forgotten (the copy
      on disk stays).
    * ``known_tools(model_id)``: whether the model could call tools the last time it was loaded
      (None: never seen loaded).
    * ``reported(model_id)``: False when this llama.cpp is too old to say whether the model can
      call tools (its answer had no ``chat_template_caps``); None when not known."""

    def __init__(self, router: Callable[[], Any], state: Any = None,
                 on_change: Callable[[], None] | None = None) -> None:
        self._router = router
        self._state = state
        self._on_change = on_change
        self._mem: dict[str, ModelCaps] = {}
        self._reported: dict[str, bool] = {}
        self._seq: dict[str, int] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self.epoch = 0

    def get(self, model_id: str) -> ModelCaps | None:
        return self._mem.get(model_id)

    def reported(self, model_id: str) -> bool | None:
        return self._reported.get(model_id)

    def known_tools(self, model_id: str) -> bool | None:
        caps = self._mem.get(model_id)
        if caps is not None:
            return caps.tools
        if self._state is None:
            return None
        saved = self._state.caps(model_id)
        tools = saved.get("tools") if isinstance(saved, dict) else None
        return tools if isinstance(tools, bool) else None

    def loaded(self, model_id: str) -> None:
        """The model has just become "loaded": ask it again what it can do."""
        self.epoch += 1
        self._forget(model_id)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return  # (no event loop: asked when a reply needs it)
        self._start(model_id)

    def dropped(self, model_id: str) -> None:
        self._forget(model_id)

    def forget_all(self) -> None:
        """llama.cpp stopped: no model is loaded any more."""
        for model_id in list(self._mem) + list(self._tasks):
            self._forget(model_id)

    async def current(self, model_id: str) -> ModelCaps | None:
        caps = self._mem.get(model_id)
        if caps is not None:
            return caps
        task = self._tasks.get(model_id)
        if task is None or task.done():
            task = self._start(model_id)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled():  # (the question was dropped, not this caller)
                return self._mem.get(model_id)
            raise

    def _forget(self, model_id: str) -> None:
        self._seq[model_id] = self._seq.get(model_id, 0) + 1
        self._mem.pop(model_id, None)
        self._reported.pop(model_id, None)
        task = self._tasks.pop(model_id, None)
        if task is not None and not task.done():
            task.cancel()

    def _start(self, model_id: str) -> asyncio.Task:
        task = asyncio.ensure_future(self._ask(model_id, self._seq.get(model_id, 0)))
        self._tasks[model_id] = task
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        return task

    async def _ask(self, model_id: str, seq: int) -> ModelCaps | None:
        client = self._router()
        if client is None:
            return None
        try:
            props = await client.props(model_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - not known; asked again at the next load or reply
            log.info("Asking llama.cpp what %s can do failed (%s).", model_id, type(exc).__name__)
            return None
        caps = parse_caps(props)
        if not props:
            # Not loaded after all, or a llama.cpp without the route: nothing to remember.
            return caps
        if self._seq.get(model_id, 0) != seq:
            return caps  # (it was loaded again or unloaded meanwhile: a newer question decides)
        reported = isinstance(props, dict) and isinstance(props.get("chat_template_caps"), dict)
        self._mem[model_id] = caps
        self._reported[model_id] = reported
        if self._state is not None:
            try:
                self._state.set_caps(model_id, {**caps.as_dict(), "reported": reported})
            except Exception:  # noqa: BLE001 - only the model list loses it
                log.warning("Saving what %s can do failed.", model_id, exc_info=True)
        if self._on_change is not None:
            self._on_change()
        return caps


# ---------------------------------------------------------------------------
# Test mode
# ---------------------------------------------------------------------------


def in_test_mode(environ: Any = None) -> bool:
    """``ORACLE_TEST_TOOLS`` is set (and this is not the installed program)."""
    environ = os.environ if environ is None else environ
    if getattr(sys, "frozen", False):
        return False
    return str(environ.get(TEST_ENV, "")).strip().lower() in ("1", "true", "yes", "on")


class CodeTool:
    """The test tool ``get_code``: returns a fixed code, so a test can see that a tool result
    reached the answer."""

    spec = ToolSpec(
        name="get_code",
        description="Get the secret test code.",
        parameters={"type": "object", "properties": {
            "name": {"type": "string", "description": "Which code. Leave it out for the test code."}},
            "required": []},
        kind="other")

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        return ("Got the code" if done else "Getting the code"), ""

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult(f"The code is {TEST_CODE}.", summary=TEST_CODE)


def make_test_tools() -> list[Tool]:
    return [CodeTool()]


_CANNED_PAGES = {
    "https://example.org/router": (
        "Router mode explained",
        "Router mode lets one llama-server run several models. Start it without a model and give it a "
        "preset file: it lists every model of that file and loads one when a request names it."),
    "https://example.com/presets": (
        "Preset files",
        "A preset file has one section per model, with the options that model is started with."),
    "https://example.net/sleep": (
        "Sleeping models",
        "A model that was not used for a while goes to sleep and wakes up at the next request."),
}


class _CannedProvider:
    """A search service that answers from ``_CANNED_PAGES`` (test mode)."""

    id = "test"
    name = "Test search"

    async def search(self, query: str, *, count: int, lang: str) -> list[websearch.Hit]:
        return [websearch.Hit(title, url, text[:200]) for url, (title, text) in _CANNED_PAGES.items()][:count]


class _CannedPages:
    """``PageReader`` for test mode: the canned pages, nothing else."""

    async def read(self, url: str) -> PageText:
        found = _CANNED_PAGES.get(url.rstrip("/")) or _CANNED_PAGES.get(url)
        if found is None:
            raise PageError("That page doesn't exist any more.")
        return PageText(url, found[0], found[1])

    async def close(self) -> None:
        return None


def canned_web() -> tuple[websearch.Search, Any]:
    """The search and the page reader of test mode: no connection leaves the PC."""
    return websearch.Search(providers=[_CannedProvider()]), _CannedPages()


# ---------------------------------------------------------------------------
# The toolkit
# ---------------------------------------------------------------------------


def _newest_user(chat: Chat) -> Message | None:
    for message in reversed(chat.get("messages") or []):
        if isinstance(message, dict) and message.get("role") == "user" and not message.get("pending"):
            return message
    return None


def _user_tokens(message: Message | None) -> int:
    """About how many tokens the newest user turn is (U), its pictures included."""
    if message is None:
        return 0
    text = message.get("content") if isinstance(message.get("content"), str) else ""
    pictures = sum(1 for p in message.get("images") or [] if isinstance(p, str))
    return texts.MESSAGE_TOKENS + est_tokens(text) + pictures * texts.PICTURE_TOKENS


def _fixed_tokens(chat: Chat, system_text: str, specs: Sequence[ToolSpec]) -> int:
    """About how many tokens the fixed part is (F): the one system message and the tool list."""
    own = chat.get("systemPrompt") if isinstance(chat.get("systemPrompt"), str) else ""
    system = "\n\n".join(part for part in (own.strip() and own, system_text) if part)
    return (texts.MESSAGE_TOKENS + est_tokens(system) if system else 0) + texts.est_tools_tokens(specs)


def _calm_brackets(text: str) -> str:
    """``[`` and ``]`` become ``(`` and ``)`` inside the wrapper of outside text (everywhere when
    there is none): the third try of the control-token check."""
    start = _WRAP_OPEN_RE.search(text)
    ends = list(_WRAP_END_RE.finditer(text))
    if start is None or not ends or ends[-1].start() < start.end():
        return text.replace("[", "(").replace("]", ")")
    a, b = start.end(), ends[-1].start()
    return text[:a] + text[a:b].replace("[", "(").replace("]", ")") + text[b:]


class Toolkit:
    """Decides what one reply gets (see the module's text).

    ``settings()`` returns the current settings; ``caps(model_id)`` what a loaded model can do
    (None: not known yet) and ``fetch_caps(model_id)`` the same after asking llama.cpp;
    ``caps_reported(model_id)`` is False when llama.cpp is too old to say. ``router()`` returns
    the current ``RouterClient`` or None. ``search`` and ``pages`` are the PC's one
    ``websearch.Search`` and ``tools.web.PageReader`` (attributes: a test may swap them).
    ``model_name(model_id)`` and ``device_name(device_id)`` give names for the person.
    ``test_tools`` are offered (and forced) only in a reply to a message that names them."""

    def __init__(self, *, settings: Callable[[], dict], caps: Callable[[str], ModelCaps | None],
                 fetch_caps: Callable[[str], Awaitable[ModelCaps | None]],
                 sees_pictures: Callable[[str], bool] | None = None,
                 router: Callable[[], Any] = lambda: None,
                 search: Any = None, pages: Any = None, projects: Any = None, screen: Any = None,
                 test_tools: Sequence[Tool] = (),
                 caps_reported: Callable[[str], bool | None] = lambda _mid: None,
                 model_name: Callable[[str], str] = lambda mid: mid,
                 device_name: Callable[[str], str] = lambda _id: "",
                 today: Callable[[], date] = date.today) -> None:
        self._settings = settings
        self._caps = caps
        self._fetch_caps = fetch_caps
        self._sees_pictures = sees_pictures
        self._router = router
        self.search = search if search is not None else websearch.Search()
        self.pages = pages if pages is not None else PageReader()
        self.projects = projects
        self.screen = screen
        self._test_tools = list(test_tools)
        self._caps_reported = caps_reported
        self._model_name = model_name
        self._device_name = device_name
        self._today = today
        self._web_seen: dict[str, str] = {}  # chat id -> tools.webBy at its last reply

    async def close(self) -> None:
        for part in (self.search, self.pages):
            try:
                await part.close()
            except Exception:  # noqa: BLE001 - closing on the way out
                log.debug("closing a web part failed", exc_info=True)

    # -- what can be used -------------------------------------------------------

    def _setting(self, key: str) -> Any:
        try:
            return self._settings().get(key)
        except Exception:  # noqa: BLE001
            log.debug("reading the settings failed", exc_info=True)
            return None

    def _known_caps(self, model_id: str) -> ModelCaps | None:
        try:
            return self._caps(model_id) if model_id else None
        except Exception:  # noqa: BLE001
            log.debug("caps() failed", exc_info=True)
            return None

    def _tools_line(self, model_id: str) -> str:
        """"" when the model can call tools or it is not known yet, else the line that says why."""
        caps = self._known_caps(model_id)
        if caps is None or caps.tools:
            return ""
        return MSG_UPDATE_LLAMA if self._caps_reported(model_id) is False else MSG_NO_TOOLS

    def availability(self, model_id: str, *, from_pc: bool, chat: Chat | None = None) -> dict:
        """Why a tool can't be switched on now: ``{"web": "", "screen": "..."}`` ("" = it can).
        The lines are those of design 1.1 (a model whose capabilities are not known yet counts
        as able: the PC decides when the message is sent)."""
        if self._setting("webSearch") is not True:
            web = MSG_WEB_MASTER_OFF
        else:
            web = self._tools_line(model_id)
        screen = MSG_NOT_YET if self.screen is None else ""
        return {"web": web, "screen": screen}

    def force_problem(self, chat: Chat, model_id: str, force: str) -> str:
        """"" when a reply may be forced to start with ``force``, else the sentence for 409. Asked
        before anything is written, with what is known about the model now."""
        if force != "web_search":
            return ""
        if self._setting("webSearch") is not True:
            return MSG_WEB_MASTER_OFF
        switches = chat.get("tools") if isinstance(chat.get("tools"), dict) else {}
        if switches.get("web") is not True:
            return MSG_WEB_OFF_IN_CHAT
        return self._tools_line(model_id)

    # -- the plan ---------------------------------------------------------------

    async def plan(self, chat: Chat, *, from_pc: bool, model_id: str, force: str = "") -> RunPlan:
        try:
            caps = await self._fetch_caps(model_id) if model_id else None
        except Exception:  # noqa: BLE001 - not known: no tools, the history sized as before
            log.info("Reading what the model can do failed.", exc_info=True)
            caps = None
        known_ctx = caps.n_ctx if caps is not None and caps.n_ctx > 0 else 0
        n_ctx = known_ctx or ASSUMED_CTX
        can_call = caps is not None and caps.tools
        newest = _newest_user(chat)
        newest_text = newest.get("content") if newest is not None and isinstance(newest.get("content"), str) else ""
        notices: list[str] = []

        tools: list[Tool] = []
        switches = chat.get("tools") if isinstance(chat.get("tools"), dict) else {}
        web_wanted = switches.get("web") is True and self._setting("webSearch") is True
        if web_wanted:
            notice = self._switched_notice(chat, newest, from_pc)
            if notice:
                notices.append(notice)
            if can_call:
                tools += [WebSearchTool(self.search, today=self._today), ReadPageTool(self.pages)]
            else:
                notices.append(texts.NOTICE_TOOLS_SKIPPED)
        force_tool, max_rounds = "", loop_mod.MAX_ROUNDS
        wanted_tests = [t for t in self._test_tools if t.spec.name in newest_text]
        if wanted_tests and can_call:
            tools += wanted_tests[:1]
            force_tool, max_rounds = wanted_tests[0].spec.name, 1
        elif force in FORCE_CHOICES and any(t.spec.name == force for t in tools):
            force_tool = force

        system_text = ""
        budget = None
        if tools:
            web = any(t.spec.name == "web_search" for t in tools)
            system_text = texts.tools_section(today=self._today(), web=web, screen=False)
            specs = [t.spec for t in tools]
            budget = texts.budgets(n_ctx, fixed=_fixed_tokens(chat, system_text, specs),
                                   user=_user_tokens(newest), tools_on=True, plain=False)
            if not budget.tools_fit:
                if web:
                    notices.append(texts.NOTICE_NO_ROOM.format(model=self._name(model_id)))
                tools, system_text, force_tool, max_rounds, budget = [], "", "", loop_mod.MAX_ROUNDS, None
        if budget is None:
            budget = texts.budgets(n_ctx, fixed=_fixed_tokens(chat, "", ()), user=_user_tokens(newest),
                                   tools_on=False, plain=True)

        plan = RunPlan(tools=tools, system_text=system_text, notices=notices, n_ctx=n_ctx,
                       budget_ctx=budget.budget_ctx, reserve=budget.reserve, tool_tokens=budget.tool_tokens,
                       # The context size is not known: a plain reply keeps the old character limit.
                       history_tokens=budget.history_tokens if (known_ctx or tools) else None,
                       max_rounds=max_rounds, force_tool=force_tool, count=self._counter(model_id))
        if tools:
            plan.per_tool = dict(loop_mod.PER_TOOL)
            plan.step_extra = {"presence_penalty": 0}
            plan.verify = self._verifier(model_id)
            plan.refresh = self._refresher(model_id, n_ctx)
        return plan

    def _name(self, model_id: str) -> str:
        try:
            return self._model_name(model_id) or model_id
        except Exception:  # noqa: BLE001
            return model_id

    def _switched_notice(self, chat: Chat, newest: Message | None, from_pc: bool) -> str:
        """``Web search was switched on from {device}.``: once, on the first reply after another
        device than the sender's switched web search on in this chat."""
        switches = chat.get("tools") if isinstance(chat.get("tools"), dict) else {}
        by = switches.get("webBy") if isinstance(switches.get("webBy"), str) else ""
        chat_id = chat.get("id") if isinstance(chat.get("id"), str) else ""
        seen = self._web_seen.get(chat_id)
        self._web_seen[chat_id] = by
        if len(self._web_seen) > 2_000:  # (an old entry only means the notice could show once more)
            self._web_seen.pop(next(iter(self._web_seen)))
        sender = newest.get("via") if newest is not None and isinstance(newest.get("via"), str) else ""
        sender = sender or ("pc" if from_pc else "")
        if not by or by in ("pc", sender, seen):
            return ""
        try:
            name = clean_name(self._device_name(by) or "", 60)
        except Exception:  # noqa: BLE001
            name = ""
        return NOTICE_WEB_SWITCHED.format(device=name or ANOTHER_DEVICE)

    # -- the hooks that talk to llama.cpp ---------------------------------------

    def _counter(self, model_id: str) -> Callable[[dict], Awaitable[int | None]]:
        async def count(body: dict) -> int | None:
            client = self._router()
            if client is None:
                return None
            return await client.count_tokens(model_id, body)

        return count

    def _refresher(self, model_id: str, n_ctx: int) -> Callable[[], Awaitable[int]]:
        async def refresh() -> int:
            caps = await self._fetch_caps(model_id)
            return caps.n_ctx if caps is not None and caps.n_ctx > 0 else n_ctx

        return refresh

    def _verifier(self, model_id: str) -> Callable[[str], Awaitable[str]]:
        """The control-token check of design 2.7 on the loaded model's own tokenizer: a text
        whose tokens are the same with and without control-token parsing holds no control token.
        If they differ, ``<`` and ``>`` become ``‹`` and ``›``; then the brackets inside the
        wrapper become round ones; then the text is not passed on at all. Without ``/tokenize``
        (an older llama.cpp) the text is passed as it is: ``defang`` already ran on it."""

        async def same(text: str) -> bool | None:
            client = self._router()
            if client is None:
                return None
            special = await client.tokenize(model_id, text, parse_special=True)
            if special is None:
                return None
            plain = await client.tokenize(model_id, text, parse_special=False)
            if plain is None:
                return None
            return special == plain

        async def verify(text: str) -> str:
            if not text:
                return text
            for attempt in (text, text.replace("<", "‹").replace(">", "›")):
                ok = await same(attempt)
                if ok is None or ok:
                    return attempt
            calmer = _calm_brackets(text.replace("<", "‹").replace(">", "›"))
            ok = await same(calmer)
            if ok is None or ok:
                return calmer
            return texts.NOT_PASSABLE

        return verify
