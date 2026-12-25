"""Ask, Auto and bypass (Oracle 3.7 and 3.8): who answers a reply's questions."""

from __future__ import annotations

import pytest

from oracle import autopilot as ap
from oracle import risks
from oracle.config import clean_always_ask


def pilot(mode: str = "auto", always: str = "") -> ap.Autopilot:
    return ap.Autopilot(mode=lambda: mode, always_ask=lambda: always)


def test_ask_asks_about_everything():
    assert not pilot("ask").on and not pilot("").on and not pilot("nonsense").on
    assert not pilot("ask").judge("").allow and not pilot("nonsense").judge("").allow


def test_auto_asks_only_about_what_is_risky():
    auto = pilot("auto")
    assert auto.on and auto.judge("").allow
    for risk, why in risks.WHY.items():
        assert auto.judge(risk) == ap.Verdict(False, why), risk
    assert auto.judge("a risk of next year") == ap.Verdict(False, risks.UNKNOWN)


def test_bypass_asks_only_about_money_and_the_persons_own_list():
    free = pilot("bypass")
    assert free.on
    for risk in ("", *risks.WHY, "unknown"):
        assert free.judge(risk).allow is (risk not in ("money", "listed", "hidden")), risk
    assert free.judge("", ["don't change anything"]).allow


def test_what_the_person_said_counts_more_than_auto():
    for text in ("Please don't change anything yet", "ask me before you write", "This is read-only", "never touch the notes",
                 "Don’t run programs", "Do it, but not without asking", "you need my permission for that"):
        assert pilot().judge("", [text, "go on"]).why == ap.WHY_LIMIT, text
    for text in ("Tidy up my notes, please", "Run it when you are ready", "Rewrite it without changing the meaning",
                 "There is no need to edit much", "Ask me anything you need to know"):
        assert pilot().judge("", [text]).allow, text
    assert pilot().judge("", ["Summarize:\n" + "a " * 3000 + "do not delete the logs" + " b" * 3000]).allow


def test_an_app_from_before_bypass_sees_auto():
    assert pilot("ask").status() == {"mode": "ask", "bypass": False, "alwaysAsk": ""}
    assert pilot("auto", "Ledger").status() == {"mode": "auto", "bypass": False, "alwaysAsk": "Ledger"}
    assert pilot("bypass").status() == {"mode": "auto", "bypass": True, "alwaysAsk": ""}
    assert pilot("nonsense").status()["mode"] == "ask"


def test_the_list_as_it_is_kept_and_read():
    assert clean_always_ask(" Broker  bot,\nD:\\Ledger ; ,") == "Broker bot, D:\\Ledger"
    assert clean_always_ask("x" * 1001) is None and clean_always_ask(3) is None
    assert pilot(always="Broker bot, D:\\Ledger, x").listed == ("broker bot", "d:\\ledger")


@pytest.mark.parametrize("text, found", [
    ("python C:/Broker bot/main.py", True), ("type d:/ledger/2026.csv", True), ("python robrokerbot.py", False),
    ("BROKER BOT", True), ("ledgers", False), ("", False)])
def test_the_list_is_matched_by_whole_words(text, found):
    assert risks.is_listed([text], ("broker bot", "d:\\ledger")) is found
