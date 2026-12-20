"""oracle/monitor.py: the live monitor's readings (Oracle 3.0)."""

from __future__ import annotations

import asyncio
import sys

import pytest

from oracle import monitor as m

GiB = 1024 ** 3


def test_processor_load_comes_from_two_readings() -> None:
    a = m.parse_proc_stat("cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 1 2 3 4\n")
    b = m.parse_proc_stat("cpu  150 0 150 900 0 0 0 0 0 0\n")
    assert a == (800, 1000) and b == (900, 1200)
    assert m.cpu_percent(a, b) == 50.0
    # No earlier reading, no time between them, a counter that went back: nothing made up.
    assert m.cpu_percent(None, b) is None
    assert m.cpu_percent(b, b) is None
    assert m.cpu_percent(b, a) is None
    assert m.parse_proc_stat("nothing") is None


def test_memory_in_use_on_linux_and_the_way_a_mac_counts_it() -> None:
    total, used = m.parse_meminfo_used("MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 400 kB\n")
    assert (total, used) == (1000 * 1024, 600 * 1024)
    page = 16384
    used = m.mac_used_bytes(internal=1_000_000, purgeable=100_000, wired=200_000, compressed=50_000, page=page,
                            total=64 * GiB)
    assert used == (900_000 + 200_000 + 50_000) * page
    assert m.mac_used_bytes(internal=10**9, purgeable=0, wired=0, compressed=0, page=page, total=GiB) == GiB


def test_graphics_readings_from_ioreg_and_nvidia_smi() -> None:
    text = ('  | "PerformanceStatistics" = {"In use system memory"=41019334656,"Device Utilization %"=87,'
            '"Renderer Utilization %"=80}')
    assert m.parse_ioreg_gpu(text) == {"percent": 87, "usedBytes": 41019334656}
    assert m.parse_ioreg_gpu("no statistics here") is None
    rows = m.parse_smi_live("NVIDIA GeForce RTX 4070, 9216, 12282, 35\nNVIDIA T400, [N/A], 2048, [N/A]\n")
    assert rows[0] == {"name": "NVIDIA GeForce RTX 4070", "vendor": "nvidia", "usedBytes": 9216 << 20,
                       "totalBytes": 12282 << 20, "percent": 35.0}
    assert rows[1]["usedBytes"] is None and rows[1]["percent"] is None


def test_replies_are_counted_with_their_speed() -> None:
    now = [100.0]
    act = m.Activity(clock=lambda: now[0])
    sid = act.begin("qwen4@abcdef012345")
    assert act.busy() and act.view()[0]["phase"] == "reading"
    for _ in range(40):  # 40 pieces over two seconds
        now[0] += 0.05
        act.tick(sid)
    v = act.view()[0]
    assert v["phase"] == "writing" and v["tokens"] == 40 and v["tokensPerSecond"] == pytest.approx(20, rel=0.05)
    now[0] += 3.5  # a pause slows the figure down
    assert act.view()[0]["tokensPerSecond"] == 0
    act.end(sid, {"tokensPerSecond": 22.25})
    assert not act.busy() and act.last["tokensPerSecond"] == 22.2 and act.last["model"] == "qwen4@abcdef012345"


def test_tracking_counts_and_ends_even_when_the_reply_fails() -> None:
    act = m.Activity()
    with pytest.raises(RuntimeError), m.tracking("gemma", act) as (tick, _done):
        tick()
        assert act.busy()
        raise RuntimeError("lost")
    assert not act.busy()


async def test_this_machine_is_measured_and_a_young_reading_is_reused() -> None:
    hw = {"gpus": [{"name": "Some card", "vendor": "amd", "vramBytes": 8 * GiB}]}
    s = m.Sampler(lambda: hw)
    first = await s.sample()
    assert first["ram"]["totalBytes"] > 0 and 0 < first["ram"]["usedBytes"] <= first["ram"]["totalBytes"]
    assert first["gpus"] == [{"name": "Some card", "vendor": "amd", "shared": False, "totalBytes": 8 * GiB,
                              "usedBytes": None, "percent": None}]
    assert await s.sample() is first  # (within CACHE_SECONDS)
    await asyncio.sleep(m.CACHE_SECONDS + 0.1)
    second = await s.sample()
    assert second is not first
    if sys.platform in ("linux", "darwin", "win32"):
        assert second["cpu"]["percent"] is not None and 0 <= second["cpu"]["percent"] <= 100


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's own statistics")
def test_a_macs_own_statistics_are_read_without_a_program() -> None:
    mach = m._Mach()
    total, used = mach.ram()
    assert total > 0 and 0 < used <= total
    assert mach.cpu() is not None
