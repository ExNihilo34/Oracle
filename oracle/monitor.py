"""The live monitor (Oracle 3.0): how busy this machine is right now, and what its model is doing.

``Sampler.sample()`` reads the memory in use, the processor's load and the graphics card's use
and memory, cheaply, and only when asked: the web app asks every two seconds while its Monitor
panel is open and on screen, and never otherwise. Readings are kept for a second, so several open
windows (the PC's own and a phone) don't multiply the work.

Where the numbers come from (no extra package, no program left running):

* Memory in use: ``GlobalMemoryStatusEx`` (Windows), ``host_statistics64`` (macOS, the way
  Activity Monitor counts "Memory Used"), ``/proc/meminfo`` (Linux).
* Processor: the difference between two readings of the time spent idle and busy
  (``GetSystemTimes``, ``host_statistics``, ``/proc/stat``). The first reading after a pause
  has nothing to compare with, so it says nothing (None) rather than a made-up number.
* NVIDIA cards: NVML, the library that comes with the driver and that ``nvidia-smi`` itself
  uses (no program started); ``nvidia-smi`` only if NVML can't be loaded.
* Apple silicon: ``ioreg``'s performance statistics of the GPU (its use in % and the memory it
  has in use, which on a Mac is where a model's weights live).
* Other graphics cards: their name and size only (Windows has no cheap reading for them).

``Activity`` counts the replies being written through this Oracle and how fast the text comes
(one streamed piece is about one token), per model, including models on the user's other
machines. A reply's own numbers from llama.cpp (``timings``) replace the estimate when it ends.
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import itertools
import logging
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional

from oracle import procutil

log = logging.getLogger(__name__)

CACHE_SECONDS = 1.0  # a reading this young is handed out again instead of measured anew
GPU_TIMEOUT = 4.0  # nvidia-smi / ioreg
SPEED_WINDOW = 3.0  # tokens per second over the last this many seconds
LIVE_VERSION = 1  # the shape of a snapshot (other machines check it)


# ---------------------------------------------------------------------------
# Pure helpers (tested on every OS)
# ---------------------------------------------------------------------------


def parse_proc_stat(text: str) -> Optional[tuple[int, int]]:
    """(idle, total) processor ticks from the first line of Linux's ``/proc/stat``."""
    for line in (text or "").splitlines():
        parts = line.split()
        if parts and parts[0] == "cpu":
            try:
                nums = [int(x) for x in parts[1:9]]
            except ValueError:
                return None
            if len(nums) < 4:
                return None
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)  # idle + iowait
            return idle, sum(nums)
    return None


def cpu_percent(before: Optional[tuple[int, int]], after: Optional[tuple[int, int]]) -> Optional[float]:
    """The processor's load between two (idle, total) readings, 0-100; None when it can't be told
    (no earlier reading, no time between them, or a counter that went backwards)."""
    if not before or not after:
        return None
    idle = after[0] - before[0]
    total = after[1] - before[1]
    if total <= 0 or idle < 0 or idle > total:
        return None
    return round(100.0 * (total - idle) / total, 1)


def parse_meminfo_used(text: str) -> tuple[int, int]:
    """(total, in use) bytes from Linux's ``/proc/meminfo`` (in use = total - available)."""
    vals: dict[str, int] = {}
    for line in (text or "").splitlines():
        m = re.match(r"^(MemTotal|MemAvailable|MemFree):\s+(\d+)\s*kB", line)
        if m:
            vals[m.group(1)] = int(m.group(2)) * 1024
    total = vals.get("MemTotal", 0)
    avail = vals.get("MemAvailable", vals.get("MemFree", 0))
    return total, max(0, min(total, total - avail))


def mac_used_bytes(*, internal: int, purgeable: int, wired: int, compressed: int, page: int, total: int) -> int:
    """macOS "Memory Used" as Activity Monitor shows it: app memory (anonymous pages that can't
    be purged) + wired memory + what the compressor holds."""
    used = (max(0, internal - purgeable) + wired + compressed) * page
    return max(0, min(total, used)) if total > 0 else max(0, used)


def parse_ioreg_gpu(text: str) -> Optional[dict[str, Optional[int]]]:
    """The Apple GPU's use from ``ioreg -r -d 1 -w 0 -c IOAccelerator``: {"percent", "usedBytes"};
    None when the output has no performance statistics."""
    text = text or ""
    pct = re.search(r'"Device Utilization %"\s*=\s*(\d+)', text)
    used = re.search(r'"In use system memory"\s*=\s*(\d+)', text)
    if not pct and not used:
        return None
    return {"percent": min(100, int(pct.group(1))) if pct else None,
            "usedBytes": int(used.group(1)) if used else None}


def parse_smi_live(text: str) -> list[dict[str, Any]]:
    """Rows of ``nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu
    --format=csv,noheader,nounits`` (MiB and %)."""
    out: list[dict[str, Any]] = []
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4 or not parts[0]:
            continue

        def num(s: str) -> Optional[float]:
            try:
                return float(s)
            except ValueError:
                return None  # "[N/A]", "[Not Supported]"

        used, total, pct = num(parts[1]), num(parts[2]), num(parts[3])
        out.append({"name": parts[0], "vendor": "nvidia",
                    "usedBytes": int(used * 1024 * 1024) if used is not None else None,
                    "totalBytes": int(total * 1024 * 1024) if total is not None else 0,
                    "percent": max(0.0, min(100.0, pct)) if pct is not None else None})
    return out


# ---------------------------------------------------------------------------
# Readings, per OS (each one small, each one allowed to fail)
# ---------------------------------------------------------------------------


def _ram_windows() -> tuple[int, int]:
    from oracle.hardware import _win_memory

    total, avail = _win_memory()
    return total, max(0, total - avail)


def _cpu_windows() -> Optional[tuple[int, int]]:
    import ctypes

    idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if not k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    # (the kernel time includes the idle time)
    return int(idle.value), int(kernel.value) + int(user.value)


class _Mach:
    """macOS's statistics calls through ctypes (no program started). ``mach_host_self`` hands out
    a port each time it is called, so it is called once."""

    HOST_CPU_LOAD_INFO = 3
    HOST_VM_INFO64 = 4

    def __init__(self) -> None:
        import ctypes
        import ctypes.util

        self.ct = ctypes
        lib = ctypes.CDLL(ctypes.util.find_library("System") or "/usr/lib/libSystem.B.dylib")
        lib.mach_host_self.restype = ctypes.c_uint32
        lib.mach_host_self.argtypes = []
        self.host = lib.mach_host_self()
        self.lib = lib

        class VmStats64(ctypes.Structure):
            _fields_ = [
                ("free_count", ctypes.c_uint32), ("active_count", ctypes.c_uint32),
                ("inactive_count", ctypes.c_uint32), ("wire_count", ctypes.c_uint32),
                ("zero_fill_count", ctypes.c_uint64), ("reactivations", ctypes.c_uint64),
                ("pageins", ctypes.c_uint64), ("pageouts", ctypes.c_uint64), ("faults", ctypes.c_uint64),
                ("cow_faults", ctypes.c_uint64), ("lookups", ctypes.c_uint64), ("hits", ctypes.c_uint64),
                ("purges", ctypes.c_uint64),
                ("purgeable_count", ctypes.c_uint32), ("speculative_count", ctypes.c_uint32),
                ("decompressions", ctypes.c_uint64), ("compressions", ctypes.c_uint64),
                ("swapins", ctypes.c_uint64), ("swapouts", ctypes.c_uint64),
                ("compressor_page_count", ctypes.c_uint32), ("throttled_count", ctypes.c_uint32),
                ("external_page_count", ctypes.c_uint32), ("internal_page_count", ctypes.c_uint32),
                ("total_uncompressed_pages_in_compressor", ctypes.c_uint64),
            ]

        self.VmStats64 = VmStats64
        lib.host_statistics64.restype = ctypes.c_int
        lib.host_statistics64.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p,
                                          ctypes.POINTER(ctypes.c_uint32)]
        lib.host_statistics.restype = ctypes.c_int
        lib.host_statistics.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p,
                                        ctypes.POINTER(ctypes.c_uint32)]
        self.page = int(os.sysconf("SC_PAGE_SIZE"))
        size = ctypes.c_uint64()
        n = ctypes.c_size_t(ctypes.sizeof(size))
        lib.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                                     ctypes.c_void_p, ctypes.c_size_t]
        lib.sysctlbyname.restype = ctypes.c_int
        self.total = int(size.value) if lib.sysctlbyname(b"hw.memsize", ctypes.byref(size), ctypes.byref(n),
                                                         None, 0) == 0 else 0

    def ram(self) -> tuple[int, int]:
        ct = self.ct
        st = self.VmStats64()
        count = ct.c_uint32(ct.sizeof(st) // 4)
        if self.lib.host_statistics64(self.host, self.HOST_VM_INFO64, ct.byref(st), ct.byref(count)) != 0:
            raise OSError("host_statistics64 failed")
        used = mac_used_bytes(internal=st.internal_page_count, purgeable=st.purgeable_count,
                              wired=st.wire_count, compressed=st.compressor_page_count,
                              page=self.page, total=self.total)
        return self.total, used

    def cpu(self) -> Optional[tuple[int, int]]:
        ct = self.ct
        ticks = (ct.c_uint32 * 4)()  # user, system, idle, nice
        count = ct.c_uint32(4)
        if self.lib.host_statistics(self.host, self.HOST_CPU_LOAD_INFO, ticks, ct.byref(count)) != 0:
            return None
        return int(ticks[2]), int(ticks[0]) + int(ticks[1]) + int(ticks[2]) + int(ticks[3])


class _Nvml:
    """NVIDIA's NVML through ctypes: memory in use and load per card, without starting a program."""

    def __init__(self) -> None:
        import ctypes

        self.ct = ctypes
        lib = None
        names = (["nvml.dll", os.path.join(os.environ.get("PROGRAMW6432") or r"C:\Program Files",
                                           "NVIDIA Corporation", "NVSMI", "nvml.dll")]
                 if sys.platform == "win32" else ["libnvidia-ml.so.1", "libnvidia-ml.so"])
        for name in names:
            try:
                lib = ctypes.CDLL(name)
                break
            except OSError:
                continue
        if lib is None:
            raise OSError("NVML isn't installed")
        for fn in ("nvmlInit_v2", "nvmlDeviceGetCount_v2", "nvmlDeviceGetHandleByIndex_v2",
                   "nvmlDeviceGetMemoryInfo", "nvmlDeviceGetUtilizationRates", "nvmlDeviceGetName"):
            getattr(lib, fn).restype = ctypes.c_int
        lib.nvmlDeviceGetCount_v2.argtypes = [ctypes.POINTER(ctypes.c_uint)]
        lib.nvmlDeviceGetHandleByIndex_v2.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]
        lib.nvmlDeviceGetMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.nvmlDeviceGetUtilizationRates.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.nvmlDeviceGetName.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint]
        if lib.nvmlInit_v2() != 0:
            raise OSError("NVML didn't start")
        self.lib = lib

        class Memory(ctypes.Structure):
            _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]

        class Utilization(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        self.Memory, self.Utilization = Memory, Utilization

    def read(self) -> list[dict[str, Any]]:
        ct, lib = self.ct, self.lib
        n = ct.c_uint(0)
        if lib.nvmlDeviceGetCount_v2(ct.byref(n)) != 0:
            raise OSError("NVML couldn't count the cards")
        out = []
        for i in range(min(int(n.value), 16)):
            handle = ct.c_void_p()
            if lib.nvmlDeviceGetHandleByIndex_v2(i, ct.byref(handle)) != 0:
                continue
            name = ct.create_string_buffer(96)
            lib.nvmlDeviceGetName(handle, name, 96)
            mem, util = self.Memory(), self.Utilization()
            has_mem = lib.nvmlDeviceGetMemoryInfo(handle, ct.byref(mem)) == 0
            has_util = lib.nvmlDeviceGetUtilizationRates(handle, ct.byref(util)) == 0
            out.append({"name": name.value.decode("utf-8", "replace").strip() or f"NVIDIA card {i + 1}",
                        "vendor": "nvidia",
                        "usedBytes": int(mem.used) if has_mem else None,
                        "totalBytes": int(mem.total) if has_mem else 0,
                        "percent": float(min(100, util.gpu)) if has_util else None})
        return out


def _ioreg_gpu() -> Optional[dict[str, Optional[int]]]:
    res = procutil.run(["/usr/sbin/ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"], timeout=GPU_TIMEOUT)
    return parse_ioreg_gpu(res.stdout) if res.returncode == 0 else None


def _smi_gpus() -> list[dict[str, Any]]:
    from oracle.hardware import _find_nvidia_smi

    exe = _find_nvidia_smi()
    if not exe:
        return []
    res = procutil.run([exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                        "--format=csv,noheader,nounits"], timeout=GPU_TIMEOUT)
    return parse_smi_live(res.stdout) if res.returncode == 0 else []


# ---------------------------------------------------------------------------
# Sampler
# ---------------------------------------------------------------------------


class Sampler:
    """Measures this machine when asked (see the module text). ``hardware()`` is what Oracle
    found at start (names and sizes of the graphics cards)."""

    def __init__(self, hardware: Callable[[], dict[str, Any]], *, platform: str = sys.platform) -> None:
        self.hardware = hardware
        self.platform = platform
        self._lock = asyncio.Lock()
        self._last: Optional[dict[str, Any]] = None
        self._last_at = -1e9
        self._cpu_prev: Optional[tuple[int, int]] = None
        self._mach: Any = None
        self._nvml: Any = None
        self._nvml_failed = False
        self._smi_failed = False
        self._ioreg_failed = 0
        self._warned: set[str] = set()

    async def sample(self) -> dict[str, Any]:
        async with self._lock:
            now = time.monotonic()
            if self._last is not None and now - self._last_at < CACHE_SECONDS:
                return self._last
            snap = await asyncio.to_thread(self._measure)
            self._last, self._last_at = snap, time.monotonic()
            return snap

    # (in a worker thread)
    def _measure(self) -> dict[str, Any]:
        total, used = self._try("memory", self._ram, (0, 0))
        times = self._try("processor", self._cpu, None)
        pct = cpu_percent(self._cpu_prev, times)
        self._cpu_prev = times
        return {"at": time.time(), "ram": {"totalBytes": int(total), "usedBytes": int(used)},
                "cpu": {"percent": pct, "threads": os.cpu_count() or 0},
                "gpus": self._try("graphics card", self._gpus, [])}

    def _try(self, what: str, fn: Callable[[], Any], default: Any) -> Any:
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - a reading that fails is just left out
            if what not in self._warned:  # (once: this runs every two seconds)
                self._warned.add(what)
                log.info("monitor: can't read the %s here: %r", what, e)
            return default

    def _mac(self) -> _Mach:
        if self._mach is None:
            self._mach = _Mach()
        return self._mach

    def _ram(self) -> tuple[int, int]:
        if self.platform == "win32":
            return _ram_windows()
        if self.platform == "darwin":
            try:
                return self._mac().ram()
            except Exception:  # noqa: BLE001 - vm_stat then (a program, but always there)
                from oracle.hardware import parse_vm_stat

                total = int((self.hardware() or {}).get("ramBytes") or 0)
                free = parse_vm_stat(procutil.run(["vm_stat"], timeout=5).stdout)
                return total, max(0, total - free)
        return parse_meminfo_used(Path("/proc/meminfo").read_text())

    def _cpu(self) -> Optional[tuple[int, int]]:
        if self.platform == "win32":
            return _cpu_windows()
        if self.platform == "darwin":
            return self._mac().cpu()
        return parse_proc_stat(Path("/proc/stat").read_text())

    def _gpus(self) -> list[dict[str, Any]]:
        known = [g for g in (self.hardware() or {}).get("gpus") or [] if isinstance(g, dict)]
        live: list[dict[str, Any]] = []
        if any(g.get("vendor") == "nvidia" for g in known):
            live = self._nvidia()
        out: list[dict[str, Any]] = []
        nvidia_live = iter(live)
        for g in known:
            name = str(g.get("name") or "")
            total = int(g.get("vramBytes") or 0)
            entry: dict[str, Any] = {"name": name, "vendor": str(g.get("vendor") or ""),
                                     "shared": bool(g.get("integrated")) or g.get("vendor") == "apple",
                                     "totalBytes": total, "usedBytes": None, "percent": None}
            if g.get("vendor") == "nvidia":
                row = next(nvidia_live, None)
                if row:
                    entry.update(usedBytes=row["usedBytes"], percent=row["percent"],
                                 totalBytes=row["totalBytes"] or total, name=row["name"] or name)
            elif g.get("vendor") == "apple" and self.platform == "darwin" and self._ioreg_failed < 3:
                stats = None
                try:
                    stats = _ioreg_gpu()
                except Exception:  # noqa: BLE001
                    stats = None
                if stats is None:
                    self._ioreg_failed += 1  # (three misses in a row: stop asking)
                else:
                    self._ioreg_failed = 0
                    entry.update(percent=stats["percent"], usedBytes=stats["usedBytes"])
            out.append(entry)
        return out

    def _nvidia(self) -> list[dict[str, Any]]:
        if not self._nvml_failed:
            try:
                if self._nvml is None:
                    self._nvml = _Nvml()
                return self._nvml.read()
            except Exception as e:  # noqa: BLE001
                self._nvml_failed = True
                log.info("monitor: NVML not usable (%r); asking nvidia-smi instead", e)
        if self._smi_failed:
            return []
        try:
            rows = _smi_gpus()
        except Exception:  # noqa: BLE001
            rows = []
        if not rows:
            self._smi_failed = True
        return rows


# ---------------------------------------------------------------------------
# Activity: the replies being written through this Oracle
# ---------------------------------------------------------------------------


class _Stream:
    __slots__ = ("model", "started", "tokens", "first", "recent")

    def __init__(self, model: str, now: float) -> None:
        self.model = model
        self.started = now
        self.tokens = 0
        self.first: Optional[float] = None
        self.recent: collections.deque[float] = collections.deque(maxlen=512)


class Activity:
    """Counts streamed pieces per reply (thread-safe; ``clock`` for tests)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._streams: dict[int, _Stream] = {}
        self.last: Optional[dict[str, Any]] = None  # the reply that ended last: {"model", "tokensPerSecond", "at"}

    def begin(self, model: str) -> int:
        with self._lock:
            sid = next(self._ids)
            self._streams[sid] = _Stream(model, self.clock())
            return sid

    def tick(self, sid: int, n: int = 1) -> None:
        now = self.clock()
        with self._lock:
            s = self._streams.get(sid)
            if s is None:
                return
            if s.first is None:
                s.first = now
            s.tokens += n
            s.recent.append(now)

    def end(self, sid: int, stats: Optional[dict[str, Any]] = None) -> None:
        now = self.clock()
        with self._lock:
            s = self._streams.pop(sid, None)
            if s is None:
                return
            tps = (stats or {}).get("tokensPerSecond") if isinstance(stats, dict) else None
            if not isinstance(tps, (int, float)) and s.first is not None and s.tokens > 1 and now > s.first:
                tps = s.tokens / (now - s.first)
            if isinstance(tps, (int, float)) and tps > 0:
                self.last = {"model": s.model, "tokensPerSecond": round(float(tps), 1), "at": time.time()}

    def view(self) -> list[dict[str, Any]]:
        """The replies under way: model, phase ("reading" the message or "writing"), tokens so far
        and speed (None until there is enough to tell)."""
        now = self.clock()
        out = []
        with self._lock:
            for s in self._streams.values():
                # Pieces in the last few seconds over those seconds (or over the time since the
                # first piece, early on): a pause slows the figure down instead of freezing it.
                speed: Optional[float] = None
                if s.first is not None and now - s.first >= 0.5:
                    recent = sum(1 for t in s.recent if now - t <= SPEED_WINDOW)
                    speed = recent / min(SPEED_WINDOW, now - s.first)
                out.append({"model": s.model, "phase": "writing" if s.tokens else "reading",
                            "tokens": s.tokens, "seconds": round(now - s.started, 1),
                            "tokensPerSecond": round(speed, 1) if speed is not None else None})
        return out

    def busy(self) -> bool:
        with self._lock:
            return bool(self._streams)


ACTIVITY = Activity()


@contextlib.contextmanager
def tracking(model: str, activity: Activity = ACTIVITY):
    """``with tracking(model) as (tick, done):`` count one reply: call ``tick()`` per streamed
    piece and ``done(stats)`` with the reply's stats when it ends (left out when it fails)."""
    sid = activity.begin(model)
    final: dict[str, Any] = {}

    def tick() -> None:
        activity.tick(sid)

    def done(stats: Any) -> None:
        if isinstance(stats, dict):
            final.update(stats)

    try:
        yield tick, done
    finally:
        activity.end(sid, final or None)
