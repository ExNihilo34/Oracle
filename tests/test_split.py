"""Smart split (oracle.split, Oracle 3.1): which machines a model uses, and in what order."""

from __future__ import annotations

from oracle import split
from oracle.split import GiB, Lender, MiB

# Jake's machines (2026-12-20): the model runs on the Mac mini (56 GiB for models).
MINI = 56 * GiB
PC = Lender(id="pc", name="Gaming PC", endpoint="127.0.0.1:1", gpu_endpoint="127.0.0.1:2",
            gpu_bytes=8 * GiB, ram_bytes=22 * GiB, ram_first=True)
AIR = Lender(id="air", name="MacBook Air", endpoint="127.0.0.1:3", gpu_bytes=18 * GiB, slow_link=True)


def test_no_other_machine_no_plan() -> None:
    assert split.plan(60 * GiB, MINI, []) == split.Plan()
    assert split.Plan().args() == {} and split.Plan().text() == ""


def test_a_model_that_needs_a_little_more_uses_the_graphics_card_alone() -> None:
    """Mistral 5 Nano Q8 (58 GB) on the Mac mini: before, a quarter of it went to the PC's ordinary
    memory just because that was on offer."""
    p = split.plan(60 * GiB, MINI, [PC])
    assert p.rpc == "127.0.0.1:2" and p.fit_target == ""  # (the door to the card alone)
    assert p.uses == (split.Use("pc", "Gaming PC", "gpu"),)
    assert p.text() == "Uses this machine first, then Gaming PC’s graphics memory."
    assert p.args() == {"rpc": "127.0.0.1:2"}


def test_ordinary_memory_is_used_only_for_what_is_left_and_kept_mostly_free() -> None:
    """GPT-OSS 120B F16 (needs about 66 GiB): 56 here, 7.2 on the card, about 3 in the PC's memory."""
    need = 66 * GiB
    p = split.plan(need, MINI, [PC])
    assert p.rpc == "127.0.0.1:1" and p.uses == (split.Use("pc", "Gaming PC", "all"),)
    in_ram = need - MINI - split.usable(PC)
    free = int((PC.ram_bytes - (split.RAM_SLACK * in_ram + split.RAM_EXTRA)) // MiB)
    assert p.fit_target == f"{free},1024" and 12 * 1024 < free < 15 * 1024  # (it may use about 9 of 22 GiB)
    assert "graphics memory and ordinary memory" in p.text()
    # A model that needs nearly all of it: llama.cpp's own targets.
    assert split.plan(MINI + 28 * GiB, MINI, [PC]).fit_target == ""
    # A machine with Oracle 3.0 (which device is which isn't known): both, no target.
    old = Lender(id="pc", name="Gaming PC", endpoint="127.0.0.1:1", gpu_bytes=8 * GiB, ram_bytes=22 * GiB)
    for n in (60 * GiB, need):
        q = split.plan(n, MINI, [old])
        assert q.rpc == "127.0.0.1:1" and q.fit_target == "" and q.uses[0].part == "all"


def test_a_machine_on_a_cable_comes_before_one_on_wifi_and_one_machine_before_two() -> None:
    # 6 GiB more: the PC's card (cable) is enough, though the Air (Wi-Fi) has more.
    p = split.plan(MINI + 6 * GiB, MINI, [AIR, PC])
    assert p.rpc == "127.0.0.1:2" and [u.id for u in p.uses] == ["pc"] and p.slow() == []
    # 6.5 GiB more is too close for an 8 GiB card (its screen, and what --fit leaves free).
    assert split.usable(PC) == 0.9 * 8 * GiB - GiB
    assert [u.id for u in split.plan(MINI + int(6.5 * GiB), MINI, [AIR, PC]).uses] == ["air"]
    # 12 GiB more: only the Air's graphics memory holds that alone; the PC stays out of it.
    p = split.plan(MINI + 12 * GiB, MINI, [AIR, PC])
    assert p.rpc == "127.0.0.1:3" and [u.id for u in p.uses] == ["air"] and p.slow() == ["MacBook Air"]
    # 20 GiB more: both graphics memories; in --rpc the slow link goes first (filled last).
    p = split.plan(MINI + 20 * GiB, MINI, [AIR, PC])
    assert p.rpc == "127.0.0.1:3,127.0.0.1:2" and [(u.id, u.part) for u in p.uses] == [("pc", "gpu"), ("air", "gpu")]
    # 30 GiB more: ordinary memory too, first in --rpc, with the target on it.
    p = split.plan(MINI + 30 * GiB, MINI, [AIR, PC])
    assert p.rpc == "127.0.0.1:1,127.0.0.1:3" and p.fit_target.endswith(",1024")
    assert [(u.id, u.part) for u in p.uses] == [("air", "gpu"), ("pc", "all")]
    # More than everything by this count: everything is offered (llama.cpp measures for real).
    p = split.plan(MINI + 60 * GiB, MINI, [AIR, PC])
    assert sorted(p.rpc.split(",")) == ["127.0.0.1:1", "127.0.0.1:3"] and p.fit_target == ""


def test_a_model_that_fits_here_but_is_set_to_all_machines_gets_the_best_one() -> None:
    p = split.plan(20 * GiB, MINI, [AIR, PC])
    assert [u.id for u in p.uses] == ["pc"] and p.rpc == "127.0.0.1:2"
    cpu_only = Lender(id="old", name="Old PC", endpoint="127.0.0.1:9", ram_bytes=11 * GiB, ram_first=True)
    p = split.plan(20 * GiB, MINI, [cpu_only])
    assert p.rpc == "127.0.0.1:9" and p.uses == (split.Use("old", "Old PC", "ram"),)
    assert p.text() == "Uses this machine first, then Old PC’s memory."


def test_a_context_set_large_by_hand_gets_everything_in_the_better_order() -> None:
    assert not split.roomy(None) and not split.roomy(0) and not split.roomy(32768) and not split.roomy(True)
    assert split.roomy(-1) and split.roomy(131072)
    p = split.plan(MINI + 3 * GiB, MINI, [AIR, PC], everything=True)
    assert p.rpc == "127.0.0.1:1,127.0.0.1:3" and p.fit_target == ""  # (ordinary memory first: filled last)
    assert [(u.id, u.part) for u in p.uses] == [("air", "gpu"), ("pc", "all")]


def test_the_plan_does_not_depend_on_the_order_machines_are_given_in() -> None:
    for need in (MINI + 6 * GiB, MINI + 20 * GiB, MINI + 30 * GiB, MINI + 60 * GiB):
        assert split.plan(need, MINI, [AIR, PC]) == split.plan(need, MINI, [PC, AIR])


def test_switched_off_everything_is_offered_as_before() -> None:
    p = split.plain([AIR, PC])
    assert p.rpc == "127.0.0.1:3,127.0.0.1:1" and p.fit_target == ""
    assert [(u.id, u.part) for u in p.uses] == [("air", "gpu"), ("pc", "all")]
