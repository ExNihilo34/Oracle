"""Tests for oracle/persona.py (Oracle 2.8): Oracle's personality, at the top of every reply's
system message, for every model and in every chat, project chat and thread."""

from __future__ import annotations

from typing import Any

import pytest

from oracle import chats
from oracle import persona
from oracle.chats import build_history
from oracle.llamasrv import ModelCaps
from oracle.schema import UserError
from oracle.tools import RunPlan
from tests.test_app import make_app, no_restart  # noqa: F401 - fixtures
from tests.test_toolkit import MODEL, _chat, _Threads, make_toolkit


def test_the_default_is_short_and_has_the_parts_that_matter() -> None:
    text = persona.DEFAULT
    for head in ("Personality", "Thinking", "Honesty (most important)", "Style", "Tools"):
        assert f"\n{head}\n" in text
    assert "Never claim you did something unless a tool actually did it." in text
    assert len(text) < 3_000  # small models follow a short list better than an essay
    assert "Jake" not in text  # (the repository is public: no real names)


def test_the_name_is_filled_in_or_the_person_stands_in() -> None:
    named = persona.text({"userName": "Alex"})
    assert "running entirely on Alex's own computer." in named and "{name}" not in named
    assert "\n- Alex is a quick learner" in named and "Match Alex's tone" in named
    plain = persona.text({})
    assert "running entirely on the person's own computer." in plain and "{name}" not in plain
    assert "\n- The person is a quick learner" in plain


def test_own_text_off_and_blank() -> None:
    assert persona.text({"personality": "Be terse, {name}.", "userName": "Sam"}) == "Be terse, Sam."
    assert persona.text({"personality": "   "}) == persona.text({})  # blank: the default
    assert persona.text({"personality": "Be terse.", "personalityOn": False}) == ""
    assert persona.text({"personalityOn": False}) == ""


def test_clean_stores_the_default_as_empty() -> None:
    assert persona.clean(persona.DEFAULT) == ""
    assert persona.clean("  \r\n" + persona.DEFAULT + "\n ") == ""
    assert persona.clean("Line one\r\nLine two ") == "Line one\nLine two"
    assert persona.clean("") == ""
    assert persona.clean(5) is None and persona.clean("x" * (persona.MAX_CHARS + 1)) is None


def test_the_personality_comes_first_then_the_chats_prompt_then_the_rest() -> None:
    chat = _chat("Hello", web=False, prompt="Answer in French.")
    history = build_history(chat, system_extra="# Tools\nEXTRA", persona="PERSONA")
    assert history[0] == {"role": "system", "content": "PERSONA\n\nAnswer in French.\n\n# Tools\nEXTRA"}
    # Without a personality the request is exactly what it was before 2.8.
    assert build_history(chat, system_extra="EXTRA")[0]["content"] == "Answer in French.\n\nEXTRA"
    only = build_history(_chat("Hello", web=False), persona="PERSONA")
    assert only[0] == {"role": "system", "content": "PERSONA"}


async def test_fit_history_puts_the_plans_personality_in() -> None:
    chat = _chat("Hello", web=False)
    plan = RunPlan(persona="PERSONA", house_text="HOUSE")
    history = await chats.fit_history(chat, None, plan)
    assert history[0] == {"role": "system", "content": "PERSONA\n\nHOUSE"}


@pytest.mark.parametrize("kind", ["", "project-chat", "thread"])
async def test_every_kind_of_chat_gets_the_personality(kind: str) -> None:
    kit = make_toolkit(ModelCaps(tools=True, n_ctx=32_768), settings={"userName": "Alex"})
    kit.threads = _Threads()
    chat: dict[str, Any] = _chat("Plan it.", web=False)
    if kind:
        chat["kind"] = kind
    plan = await kit.plan(chat, from_pc=True, model_id=MODEL)
    assert plan.persona == persona.text({"userName": "Alex"}) and "Alex" in plan.persona
    history = await chats.fit_history(chat, None, plan)
    assert history[0]["content"].startswith("You are Oracle, a private AI assistant running entirely on Alex's")


async def test_a_council_seat_and_a_plan_without_it() -> None:
    kit = make_toolkit(ModelCaps(tools=True, n_ctx=32_768), settings={"personality": "Be kind."})
    plan = await kit.plan(_chat(web=False), from_pc=True, model_id=MODEL, seat=True)
    assert plan.persona == "Be kind."
    kit = make_toolkit(ModelCaps(tools=True, n_ctx=32_768), settings={"personalityOn": False})
    plan = await kit.plan(_chat(web=False), from_pc=True, model_id=MODEL)
    assert plan.persona == ""


async def test_the_personality_is_counted_in_the_budget() -> None:
    small = ModelCaps(tools=True, n_ctx=8_192)
    with_it = await make_toolkit(small).plan(_chat(web=False), from_pc=True, model_id=MODEL)
    without = await make_toolkit(small, settings={"personalityOn": False}).plan(_chat(web=False), from_pc=True,
                                                                                 model_id=MODEL)
    assert with_it.history_tokens is not None and without.history_tokens is not None
    assert with_it.history_tokens < without.history_tokens


async def test_settings_keep_validate_and_reset_the_personality(make_app, monkeypatch) -> None:  # noqa: F811
    app = (await make_app()).app
    await no_restart(app, monkeypatch)
    s = app.settings()
    assert s["personality"] == "" and s["personalityOn"] is True and s["personalityDefault"] == persona.DEFAULT
    saved = await app.update_settings({**s, "personality": "  Be brief.\r\n"})
    assert saved["personality"] == "Be brief."
    # A page sends the whole object back, personalityDefault too: it is read-only and ignored.
    saved = await app.update_settings({**saved, "personalityDefault": "hacked", "personalityOn": False})
    assert saved["personalityOn"] is False and saved["personalityDefault"] == persona.DEFAULT
    # Saving the default text is the same as Reset: it is stored as "".
    saved = await app.update_settings({**saved, "personality": persona.DEFAULT})
    assert saved["personality"] == ""
    with pytest.raises(UserError, match="personality must be text"):
        await app.update_settings({"personality": 3})
    with pytest.raises(UserError, match="at most 12,000 characters"):
        await app.update_settings({"personality": "x" * 12_001})
    assert "personalityDefault" not in app.config.get()["settings"]
