"""The ``computer`` tool in an ordinary reply (Oracle 3.12): the person just asks, and the model uses the
screen beside web search, files and the rest.

``ScreenUse`` is both the tool and the object the reply holds (``RunPlan.session``). Nothing happens
to the screen until the model's first call: only then does a run start (``oracle.screen.ScreenSession``
here, ``oracle.reach.RemoteScreenSession`` on another of the person's machines), with its bar, its stop
keys and its lock on Oracle's API. The run ends with the reply, or sooner: when another tool has its turn,
or the model thinks for longer than ``IDLE_SECONDS``, so that a job of hours doesn't keep the machine locked.
The next call starts a new one; what the person allowed for the chat still holds (``ScreenController.app_allowed``).

Every rule of a run is unchanged: ``oracle.screen`` decides what may be clicked, typed or shown. What
differs is how the end of a run counts. Esc, a corner and Stop end the whole reply, as always. A run
that ends for another reason (its stop key stopped working, Windows needed the person) is told to the
model, which goes on with its other tools; it doesn't get the screen again in that reply.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from oracle import screen as screen_mod
from oracle.schema import UserError
from oracle.tools import ToolContext, ToolResult, clean_name

log = logging.getLogger(__name__)

__all__ = ["IDLE_SECONDS", "Place", "ScreenUse"]

IDLE_SECONDS = 90.0  # the model does something else for this long: the run ends until it is needed again
OVER = "Screen control of {name} has ended in this reply: {reason}. Go on without it, or tell the user."
NOT_STARTED = "The screen of {name} can't be used now: {reason}. Go on without it, or tell the user."
UNKNOWN = "There is no computer of that name whose screen can be used. These can: {names}."


@dataclass(frozen=True)
class Place:
    """A computer whose screen the reply may use. ``machine``: its id ("" for this one)."""

    name: str
    machine: str = ""


class ScreenUse:
    """The tool. ``places``: the computers, the one that is meant without a name first. ``session(place)``
    makes the run there (an async context manager with ``step``)."""

    def __init__(self, places: Sequence[Place], session: Callable[[Place], Any], *, coords: str = "grid",
                 image_role: str = screen_mod.IMAGE_ROLE, idle: float = IDLE_SECONDS) -> None:
        self.places = list(places)
        self._session = session
        self._idle = idle
        self._local = screen_mod.ComputerTool(None, coords=coords, image_role=image_role)  # type: ignore[arg-type]
        self.image_role = self._local.image_role
        self.spec = screen_mod.computer_spec(coords, machines=[p.name for p in self.places], changes_by_itself=True)
        self._lock = asyncio.Lock()
        self._run: Any = None
        self._at: Place | None = None
        self._timer: asyncio.Task | None = None
        self._ended: dict[str, str] = {}  # machine -> why its screen isn't used any more in this reply
        # Counted over all the runs of the reply, by machine: the actions, and the pictures' numbers.
        self._actions: dict[str, int] = {}
        self._pictures = 0

    # -- held by the reply -----------------------------------------------------------------

    async def __aenter__(self) -> ScreenUse:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.rest()

    async def rest(self) -> None:
        """End the run until the next call: the reply is over, or another tool has its turn (whose question,
        about a file or a command, the person can only answer in Oracle once the screen is theirs again)."""
        self._stop_timer()
        async with self._lock:
            await self._close()

    # -- the tool --------------------------------------------------------------------------

    def describe(self, args: dict, done: bool) -> tuple[str, str]:
        title, detail = self._local.describe(args, done)
        place = self._place(args)
        if place is not None and place is not self.places[0]:
            title += f" on {place.name}"
        return title, detail

    def _place(self, args: Any) -> Place | None:
        wanted = args.get("machine") if isinstance(args, dict) else None
        if not isinstance(wanted, str) or not wanted.strip():
            return self._at or self.places[0]
        name = clean_name(wanted, 60).lower()
        return next((p for p in self.places if p.name.lower() == name), None)

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        args = args if isinstance(args, dict) else {}
        place = self._place(args)
        if place is None:
            text = UNKNOWN.format(names=", ".join(p.name for p in self.places))
            return ToolResult(text, ok=False, invalid=True, error="The model named a computer whose screen can't be used.")
        if place.machine in self._ended:
            reason = self._ended[place.machine]
            return ToolResult(OVER.format(name=place.name, reason=reason), ok=False, error=f"Not used: {reason}.")
        self._stop_timer()
        async with self._lock:
            try:
                if self._run is None or self._at is not place:
                    await self._close()
                    await self._open(place)
            except (UserError, screen_mod.ScreenError) as exc:
                reason = str(getattr(exc, "message", "") or exc).removeprefix("Screen control was skipped: ").rstrip(".")
                return ToolResult(NOT_STARTED.format(name=place.name, reason=reason), ok=False, error=f"{reason}.")
            call = {k: v for k, v in args.items() if k != "machine"}
            result = await self._run.step(call, ctx, image_role=self.image_role)
            if result.end_run:
                result = self._over(place, result)
                await self._close()
        if self._run is not None:
            self._timer = asyncio.create_task(self._leave_idle())
        return result

    def _over(self, place: Place, result: ToolResult) -> ToolResult:
        """The run ended by itself. (When the person stopped it, the reply is being stopped as well.)"""
        reason = result.end_run.partition(": ")[2].rstrip(".") or "it stopped working"
        self._ended[place.machine] = reason
        return ToolResult(OVER.format(name=place.name, reason=reason), ok=False, error=result.end_run, step=result.step)

    # -- the run ---------------------------------------------------------------------------

    async def _open(self, place: Place) -> None:
        run = self._session(place)
        run.actions = self._actions.get(place.machine, 0)
        run.pictures = self._pictures
        await run.__aenter__()
        self._run, self._at = run, place

    async def _close(self) -> None:
        run, self._run = self._run, None
        if run is None:
            return
        if self._at is not None:
            self._actions[self._at.machine] = run.actions
        self._pictures = max(self._pictures, run.pictures)
        try:
            await run.__aexit__(None, None, None)
        except Exception:  # noqa: BLE001 - the reply goes on
            log.exception("Ending a screen run failed")

    def _stop_timer(self) -> None:
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()

    async def _leave_idle(self) -> None:
        await asyncio.sleep(self._idle)
        self._timer = None  # (from here on nobody cancels it: a run is never left half ended)
        async with self._lock:
            if self._timer is None:
                await self._close()
