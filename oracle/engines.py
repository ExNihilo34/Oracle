"""The models on the user's other machines (Oracle 2.9).

A paired machine that lends itself (oracle.cluster) also offers the models its own llama-server
runs: this machine reaches that llama-server through a sealed tunnel (``HelperLink.router_port``
on 127.0.0.1, with the key from the machine's last signed status), which ends at the gate in
front of it over there (oracle.gateway.routergate: listing, loading, unloading, counting and
chatting only). The models there are listed
next to this machine's own, under ids of their own:

    "<id on that machine>@<first 12 hex digits of that machine's id>"

(no model id llama.cpp or Oracle makes contains "@"). ``MultiClient`` stands where the App used
llama.cpp's ``RouterClient``: it sends each request to the llama-server of the model's machine,
with the model's id as that machine knows it, and lists the models of every machine together.
Load progress of a model on another machine comes from the model list (the App polls it every
two seconds while something loads), not from that machine's event stream.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any, Optional

from oracle.llamasrv import ModelLost, RouterClient, RouterEvent, RouterModel
from oracle.schema import UserError

log = logging.getLogger(__name__)

SEP = "@"
KEY_LEN = 12
_KEY_RE = re.compile(r"^[0-9a-f]{12}$")
REMOTE_LIST_TIMEOUT = 4.0  # a machine that doesn't answer in time: its last list stands in

MSG_MACHINE_AWAY = ("{name} can't be reached right now. Check that it is on and that Oracle runs there "
                    "(Settings → Machines).")


def machine_key(machine_id: str) -> str:
    """The short key of a machine in model ids."""
    return (machine_id or "")[:KEY_LEN]


def remote_id(inner: str, machine_id: str) -> str:
    return f"{inner}{SEP}{machine_key(machine_id)}"


def split_id(model_id: Any) -> tuple[str, str]:
    """(the id on its machine, the machine's key; "" for this machine)."""
    if not isinstance(model_id, str):
        return "", ""
    inner, sep, key = model_id.rpartition(SEP)
    if sep and inner and _KEY_RE.match(key):
        return inner, key
    return model_id, ""


def is_remote(model_id: Any) -> bool:
    return bool(split_id(model_id)[1])


@dataclass
class Remote:
    """One machine whose models this one can use now."""

    key: str  # machine_key of its id
    machine_id: str
    name: str
    client: RouterClient
    # Its models as last listed (ids as here). A listing that fails or comes too late uses these,
    # so a slow answer doesn't make the models there vanish (and a reply waiting for one fail).
    listed: Optional[list[RouterModel]] = None


class MultiClient:
    """``RouterClient``'s methods for the models of this machine and of the others together.

    ``local``: this machine's llama-server (None while it isn't running). ``remotes()``: the
    machines whose models can be used now, by key. Requests for a model on a machine that can't
    be reached raise UserError (503) with a plain sentence; the counting helpers return None."""

    def __init__(self, local: Optional[RouterClient], remotes: Callable[[], dict[str, Remote]],
                 names: Callable[[str], str] = lambda key: "") -> None:
        self.local = local
        self._remotes = remotes
        self._names = names

    # (the local llama-server's, for the /v1 proxy and llama.cpp's own page)
    @property
    def base_url(self) -> str:
        return self.local.base_url if self.local is not None else ""

    @property
    def api_key(self) -> str:
        return self.local.api_key if self.local is not None else ""

    @property
    def suspended(self) -> bool:
        return self.local.suspended if self.local is not None else True

    def _pick(self, model_id: str) -> tuple[RouterClient, str]:
        inner, key = split_id(model_id)
        if not key:
            if self.local is None:
                raise ModelLost("llama.cpp isn't running. Try Settings → llama.cpp → Restart.", 503)
            return self.local, model_id
        remote = self._remotes().get(key)
        if remote is None:
            name = self._names(key) or "That machine"
            raise ModelLost(MSG_MACHINE_AWAY.format(name=name), 503)
        return remote.client, inner

    def _try_pick(self, model_id: str) -> Optional[tuple[RouterClient, str]]:
        try:
            return self._pick(model_id)
        except UserError:
            return None

    async def close(self) -> None:
        return None  # (the clients belong to their owners)

    async def health(self) -> bool:
        return await self.local.health() if self.local is not None else False

    async def models(self, reload: bool = False) -> list[RouterModel]:
        """This machine's models (an error here raises, as RouterClient.models does), then each
        other machine's, renamed. The machines are asked at the same time as this one; one that
        fails to answer in time stands with its last list (``Remote.listed``)."""
        remotes = list(self._remotes().values())

        async def one(r: Remote) -> list[RouterModel]:
            try:
                rms = await asyncio.wait_for(r.client.models(), REMOTE_LIST_TIMEOUT)
            except (UserError, asyncio.TimeoutError, OSError) as e:
                log.debug("listing the models on %s failed: %s", r.name, e)
                return [dataclasses.replace(rm) for rm in r.listed or []]
            # Only models that are there: downloads in progress on that machine are its business.
            r.listed = [dataclasses.replace(rm, id=remote_id(rm.id, r.machine_id), path="", download={})
                        for rm in rms if rm.status not in ("downloading", "incomplete")]
            return [dataclasses.replace(rm) for rm in r.listed]

        others = asyncio.gather(*(one(r) for r in remotes))
        try:
            out: list[RouterModel] = list(await self.local.models(reload=reload)) if self.local is not None else []
        except BaseException:
            others.cancel()
            with contextlib.suppress(BaseException):
                await others
            raise
        for got in await others:
            out.extend(got)
        return out

    async def load(self, model_id: str) -> bool:
        client, inner = self._pick(model_id)
        return await client.load(inner)

    async def unload(self, model_id: str) -> bool:
        client, inner = self._pick(model_id)
        return await client.unload(inner)

    async def download(self, model_id: str) -> None:
        if is_remote(model_id):
            raise UserError("Download this model on the machine it belongs to.", 400)
        client, inner = self._pick(model_id)
        await client.download(inner)

    async def delete(self, model_id: str) -> None:
        if is_remote(model_id):
            raise UserError("Delete this model on the machine it belongs to.", 400)
        client, inner = self._pick(model_id)
        await client.delete(inner)

    async def events(self, on_open: Callable[[], None] | None = None) -> AsyncIterator[RouterEvent]:
        """This machine's event stream (the others' models are followed through the list)."""
        if self.local is None:
            raise UserError("llama.cpp isn't running.", 503)
        async for ev in self.local.events(on_open=on_open):
            yield ev

    async def props(self, model_id: str) -> dict:
        picked = self._try_pick(model_id)
        if picked is None:
            return {}
        return await picked[0].props(picked[1])

    async def tokenize(self, model_id: str, text: str, *, parse_special: bool = True) -> list[int] | None:
        picked = self._try_pick(model_id)
        if picked is None:
            return None
        return await picked[0].tokenize(picked[1], text, parse_special=parse_special)

    async def count_tokens(self, model_id: str, body: dict) -> int | None:
        picked = self._try_pick(model_id)
        if picked is None:
            return None
        return await picked[0].count_tokens(picked[1], body)

    async def chat_stream(self, model: str, messages: list[dict], *, options: dict | None = None,
                          on_delta: Callable[[str, str], None] | None = None) -> dict[str, Any]:
        client, inner = self._pick(model)
        return await client.chat_stream(inner, messages, options=options, on_delta=on_delta)
