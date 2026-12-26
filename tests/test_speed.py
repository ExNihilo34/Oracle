"""Speed modes and their comparison (Oracle 3.10): oracle.speed and the parts of App around it."""

from __future__ import annotations

import asyncio

import pytest
from test_app import CACHE, make_app, read_presets, wait_for  # noqa: F401 - make_app is a fixture

from oracle import speed
from oracle.gateway.server import clean_model_settings
from oracle.schema import NotFound, UserError


def six(tokens: int, total: float, first: float = 0.1) -> list[speed.Sample]:
    return [speed.Sample(tokens, first, total)] * 6


def test_modes_only_add_their_own_options():
    assert speed.arguments("standard") == speed.arguments("") == speed.arguments(None) == speed.arguments("warp") == {}
    assert speed.arguments("eco", 16) == {"poll": "0", "threads": "4", "threads-batch": "4", "ubatch-size": "128",
                                          "cache-ram": "128"}
    assert speed.arguments("eco", 2)["threads"] == "1"
    assert speed.arguments("fast")["spec-draft-n-max"] == "6" and speed.arguments("turbo")["spec-draft-n-max"] == "12"


def test_a_mode_wins_only_when_it_is_faster_in_both_rounds():
    base = six(50, 1.0)
    assert speed.row("fast", six(50, 0.8), base) == {"mode": "fast", "tokensPerSecond": 62.5, "firstMs": 100, "gain": 25,
                                                     "faster": True}
    assert speed.row("fast", six(50, 0.98), base)["faster"] is False  # 2 % is noise
    one_round = [speed.Sample(50, 0.1, 0.5)] * 3 + [speed.Sample(50, 0.1, 1.0)] * 3
    assert speed.row("fast", one_round, base)["faster"] is False
    assert speed.row("fast", six(50, 0.8, first=0.5), base)["faster"] is False  # the first word comes later
    assert speed.row("fast", six(90, 1.2), base)["faster"] is False  # more words, and a longer wait
    assert speed.row("standard", base)["faster"] is False


def test_the_quickest_that_qualified_is_recommended():
    base = six(50, 1.0)
    rows = [speed.row("standard", base), speed.row("fast", six(50, 0.8), base), speed.row("turbo", six(50, 0.7), base)]
    assert speed.fastest(rows) == "turbo"
    assert speed.fastest(rows[:1]) == "standard"
    for bad in (base[:5], six(0, 1.0), six(5, 0.0)):
        with pytest.raises(ValueError):
            speed.row("fast", bad, base)


def test_a_build_without_the_options_offers_only_what_it_has(tmp_path):
    old = tmp_path / "llama-server.py"
    old.write_text("print('--poll N --threads, --threads-batch N --ubatch-size N --cache-ram N --spec-type a,b')")
    assert speed.supported(str(old)) == {"standard", "eco"}
    assert speed.supported(str(tmp_path / "gone.py")) == {"standard"}


def test_the_setting_is_checked():
    assert clean_model_settings({"speed": "turbo"})["speed"] == "turbo"
    with pytest.raises(UserError):
        clean_model_settings({"speed": "warp"})


async def test_the_mode_reaches_llama_cpp_unless_the_build_is_too_old(make_app, monkeypatch):  # noqa: F811
    app = (await make_app(router=True)).app
    await app.set_model_settings(CACHE, {"speed": "fast"})
    assert app.config.get()["models"][CACHE]["speed"] == "fast"
    assert read_presets(app)[CACHE]["spec-type"] == "ngram-simple"
    monkeypatch.setattr(speed, "supported", lambda _path: frozenset({"standard"}))
    app._write_presets()
    assert "spec-type" not in read_presets(app).get(CACHE, {})
    await app.set_model_settings(CACHE, {"speed": "standard"})
    assert "speed" not in (app.config.get()["models"].get(CACHE) or {})


async def _ready(make):
    ns = await make(router=True, strict=True, speed=200.0)
    await ns.app.select_model(CACHE)
    await wait_for(lambda: ns.router.models[CACHE].status == "loaded", what="load")
    await ns.app._refresh_router_models()
    return ns


@pytest.mark.parametrize("own", ["", "eco"])
async def test_the_comparison_tries_every_mode_and_gives_the_model_its_own_back(make_app, monkeypatch, own):  # noqa: F811
    ns = await _ready(make_app)
    app = ns.app
    if own:
        await app.set_model_settings(CACHE, {"speed": own})
        await wait_for(lambda: ns.router.models[CACHE].status == "loaded", what="load with its mode")
        await app._refresh_router_models()
    tried = []

    async def sample(model_id, task):
        tried.append(read_presets(app).get(model_id, {}).get("spec-draft-n-max", ""))
        app._speed_alone(model_id)
        return speed.Sample(50, 0.1, 0.5 if tried[-1] == "12" else 1.0)

    monkeypatch.setattr(app, "_speed_sample", sample)
    assert (await app.start_speed_test(CACHE))["running"] is True
    with pytest.raises(UserError):
        await app.start_speed_test(CACHE)
    await wait_for(lambda: not app._speed_state["running"], 30, what="the comparison")
    state = await app.speed_state()
    assert state["message"] == "" and [r["mode"] for r in state["rows"]] == list(speed.MODES)
    assert state["fastest"] == "turbo" and state["step"] == state["steps"] == 24
    assert tried == [""] * 14 + ["6"] * 7 + ["12"] * 7
    await wait_for(lambda: ("poll" in read_presets(app).get(CACHE, {})) == bool(own)
                   and "spec-type" not in read_presets(app).get(CACHE, {}), what="its own mode")
    assert (app.config.get()["models"].get(CACHE) or {}).get("speed", "") == own  # (only the person changes it)


async def test_a_real_request_is_timed(make_app):  # noqa: F811
    app = (await _ready(make_app)).app
    got = await app._speed_sample(CACHE, speed.WARM_UP)
    assert got.valid and got.tokens > 0


async def test_a_message_or_stop_ends_the_comparison(make_app, monkeypatch):  # noqa: F811
    app = (await _ready(make_app)).app
    going = asyncio.Event()

    async def sample(_model_id, _task):
        going.set()
        await asyncio.sleep(0.01)
        app._speed_alone(CACHE)
        return speed.Sample(50, 0.1, 1.0)

    monkeypatch.setattr(app, "_speed_sample", sample)
    await app.start_speed_test(CACHE)
    await asyncio.wait_for(going.wait(), 20)
    monkeypatch.setattr(app, "_model_busy", lambda: "reply")
    await wait_for(lambda: not app._speed_state["running"], what="the end")
    assert "needed for something else" in app._speed_state["message"] and app._speed_trial is None
    with pytest.raises(UserError):
        await app.start_speed_test(CACHE)
    monkeypatch.setattr(app, "_model_busy", lambda: "")
    await wait_for(lambda: app._router_models[CACHE].status == "loaded", what="the model")
    going.clear()
    await app.start_speed_test(CACHE)
    await asyncio.wait_for(going.wait(), 20)
    assert (await app.stop_speed_test())["message"] == "The comparison was stopped."
    with pytest.raises(NotFound):
        await app.start_speed_test("nobody/has-this:Q4")
