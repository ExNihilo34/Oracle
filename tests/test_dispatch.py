"""Oracle 3.5: sharing the work between machines (oracle.dispatch), the choice itself and a
real reply that goes to a free machine (two Apps with their stand-in llama.cpp, as in
tests/test_app.py's "models on another machine")."""

from __future__ import annotations

import asyncio

from oracle import dispatch, engines
from tests.test_app import CACHE, MAC_ID, make_app, reply_of, wait_for, with_mac  # noqa: F401 (make_app)

L = dispatch.Loaded
M = dispatch.Machine


def machines(pc_busy=1, mac_busy=0, air_busy=0, mac_loaded=("gemma@mac",), air_loaded=("qwen@air",)):
    return [
        M(key="", name="Gaming PC", busy=pc_busy, loaded=[L("gemma", "Gemma", "gemma", 8)]),
        M(key="mac", name="Mac mini", busy=mac_busy,
          loaded=[L(x, x.split("@")[0].title(), x.split("@")[0], 9) for x in mac_loaded]),
        M(key="air", name="MacBook Air", busy=air_busy,
          loaded=[L(x, x.split("@")[0].title(), x.split("@")[0], 20) for x in air_loaded]),
    ]


def test_a_free_machine_with_the_same_model_writes_the_reply() -> None:
    got = dispatch.pick("gemma", "gemma", "", machines(), "same")
    assert got is not None and (got.model_id, got.machine, got.same) == ("gemma@mac", "Mac mini", True)
    assert "Gaming PC was busy, so Mac mini wrote this reply with its copy of Gemma" in \
        dispatch.notice(got, "Gaming PC", "Gemma")


def test_the_notice_names_each_machine_once() -> None:
    """A model on another machine is called "Gemma · Mac mini"; its copy on the Air isn't the Mac mini's."""
    same = dispatch.Choice("gemma@air", "Gemma · MacBook Air", "MacBook Air", "air", True)
    assert dispatch.notice(same, "Mac mini", "Gemma · Mac mini") == \
        "Mac mini was busy, so MacBook Air wrote this reply with its copy of Gemma."
    other = dispatch.Choice("qwen@air", "Qwen · MacBook Air", "MacBook Air", "air", False)
    assert "wrote this reply with Qwen (Share" in dispatch.notice(other, "Mac mini", "Gemma · Mac mini")


def test_nothing_moves_when_it_needn_t_or_can_t() -> None:
    assert dispatch.pick("gemma", "gemma", "", machines(pc_busy=0), "same") is None  # (the PC is free)
    assert dispatch.pick("gemma", "gemma", "", machines(), "off") is None  # (switched off)
    assert dispatch.pick("gemma", "gemma", "", machines(mac_busy=1), "same") is None  # (the Mac is busy too)
    assert dispatch.pick("gemma", "gemma", "", machines(mac_loaded=()), "same") is None  # (nothing loaded there)
    # Only the same model in "same": the Air's Qwen isn't used.
    assert dispatch.pick("gemma", "gemma", "", machines(mac_loaded=("llama@mac",)), "same") is None
    # A machine whose state couldn't be read is never picked; nor is the chat's own machine unknown.
    ms = machines()
    ms[1] = M(key="mac", name="Mac mini", known=False, loaded=ms[1].loaded)
    assert dispatch.pick("gemma", "gemma", "", ms, "same") is None
    assert dispatch.pick("gemma@zzz", "gemma", "zzz", machines(), "same") is None
    # A model the reply can't use (it can't read the pictures) isn't picked.
    assert dispatch.pick("gemma", "gemma", "", machines(), "same", usable=lambda m: m != "gemma@mac") is None


def test_any_free_machine_takes_the_same_model_first_then_the_biggest() -> None:
    got = dispatch.pick("gemma", "gemma", "", machines(), "any")
    assert got is not None and got.model_id == "gemma@mac"  # (the same model, though the Air's is bigger)
    got = dispatch.pick("gemma", "gemma", "", machines(mac_loaded=("llama@mac",)), "any")
    assert got is not None and (got.model_id, got.same) == ("qwen@air", False)
    assert "with Qwen (Share the work: any free machine)" in dispatch.notice(got, "Gaming PC", "Gemma")
    # The chat's model on another machine that is busy: this machine's own model can answer.
    ms = machines(pc_busy=0, mac_busy=2)
    got = dispatch.pick("gemma@mac", "gemma", "mac", ms, "same")
    assert got is not None and (got.model_id, got.key) == ("gemma", "")


def test_same_model_ignores_case_but_not_the_quantization() -> None:
    assert dispatch.same_model("ggml-org/Gemma-4-12B-GGUF:Q4_K_M", "ggml-org/gemma-4-12b-gguf:q4_k_m")
    assert not dispatch.same_model("ggml-org/gemma-4-12b-GGUF:Q4_K_M", "ggml-org/gemma-4-12b-GGUF:Q8_0")
    assert not dispatch.same_model("", "")


class _LiveLink:
    """Stands in for the machine link's live reading (HelperLink.live) of the other machine."""

    def __init__(self, app) -> None:
        self.app = app

    async def live(self) -> dict:
        return {"state": "ok", "live": await self.app.live_reading()}


async def test_a_reply_goes_to_the_free_mac_while_the_pc_is_busy(make_app) -> None:  # noqa: F811
    pc = await make_app(router=True)
    mac = await make_app(router=True)
    await with_mac(pc, mac)
    remote = engines.remote_id(CACHE, MAC_ID)
    await pc.app.select_model(CACHE)
    await wait_for(lambda: pc.router.models[CACHE].status == "loaded", what="the PC's model")
    await mac.app.select_model(CACHE)
    await wait_for(lambda: mac.router.models[CACHE].status == "loaded", what="the Mac's model")
    for side in (pc, mac):  # (each Oracle's own view of its llama.cpp, which the live reading tells)
        await side.app._refresh_router_models()
        await wait_for(lambda side=side: side.app._router_models[CACHE].status == "loaded", what="the view")
    links = pc.app.cluster.links
    links[MAC_ID] = _LiveLink(mac.app)  # type: ignore[assignment]
    try:
        assert pc.app._share_mode() == "same"
        assert await pc.app._route_reply(CACHE, False) is None  # (the PC is free: nothing moves)
        pc.app._gate.in_flight = 1  # (one of the person's other machines is using the PC's model)
        routed = await pc.app._route_reply(CACHE, False)
        assert routed is not None and routed[0] == remote and "Mac mini wrote this reply" in routed[2]
        # A real reply: it is written by the Mac's llama.cpp, and says so.
        chat = await pc.app.create_chat("Busy PC")
        mac.router.last_request = None
        pc.router.last_request = None
        await pc.app.send_message(chat["id"], "Say hi.")
        await reply_of(pc.app, chat["id"])
        msg = pc.app.chat_store.get(chat["id"])["messages"][-1]
        assert msg["modelId"] == remote and not msg.get("error")
        assert mac.router.last_request is not None and mac.router.last_request["model"] == CACHE
        assert any("Mac mini wrote this reply" in n for n in msg.get("notices") or []), msg.get("notices")
        # The Mac busy too, or the setting off: the PC's own model answers (waiting its turn).
        mac.app._gate.in_flight = 1
        assert await pc.app._route_reply(CACHE, False) is None
        mac.app._gate.in_flight = 0
        await pc.app.update_settings({"shareWork": "off"})
        assert await pc.app._route_reply(CACHE, False) is None
        # The Monitor's jobs: none now.
        assert pc.app.jobs_view()["jobs"] == [] and pc.app.jobs_view()["shareWork"] == "off"
    finally:
        pc.app._gate.in_flight = 0
        links.pop(MAC_ID, None)


async def test_jobs_lists_the_reply_being_written(make_app) -> None:  # noqa: F811
    ns = await make_app(router=True)
    app = ns.app
    await app.select_model(CACHE)
    await wait_for(lambda: ns.router.models[CACHE].status == "loaded", what="the model")
    ns.router.delay = 0.5 if hasattr(ns.router, "delay") else None
    chat = await app.create_chat("A long one")
    await app.send_message(chat["id"], "Tell me a story.")
    jobs = app.jobs_view()["jobs"]
    assert [j["chatId"] for j in jobs] == [chat["id"]] and jobs[0]["title"] == "A long one"
    assert (jobs[0]["state"], jobs[0]["machine"]) in (("waiting", ""), ("writing", app.cluster.name()))
    await reply_of(app, chat["id"])
    await asyncio.sleep(0)
    assert app.jobs_view()["jobs"] == []
