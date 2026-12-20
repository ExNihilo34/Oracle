"""Smart split (Oracle 3.1): which of the user's other machines a model uses, and in what order.

A model that runs across machines is a relay race, not a team effort: every word passes through
each machine's part of the model in turn. So the fewer machines, the less slow memory and the
quicker the links, the better. Without a plan, llama.cpp spreads a model over everything it is
offered in proportion to the free memory (and, with the context on Auto, grows the context until
everything offered is full): a model that needs 6 GB more than this machine has would put a
quarter of itself in another computer's ordinary memory (RAM, worked by its processor: the
slowest place there is) just because that memory was on offer.

``plan`` offers llama.cpp only what the model needs, best first:

1. this machine (llama.cpp always uses it; it fills it first when the fit is tight);
2. the other machines' graphics memory: one machine if one is enough, machines on a quick
   connection before ones on a slow one (Wi-Fi), bigger before smaller;
3. their ordinary memory, only for what is still left, and then only as much as that takes
   (``fit_target``: llama.cpp's --fit-target keeps the rest of it free).

The order of ``rpc`` matters: llama.cpp lists the other machines' devices first, in this order,
then this machine's, and --fit fills that list from the back. So the slowest goes first.

No sockets, no clock: App._write_presets_locked calls ``plan`` with what Cluster.lenders() knows.
The plan must stay the same while nothing real changes (llama.cpp unloads a model whose settings
changed), so it only uses sizes, kinds and the connection's class, never a measured delay.
"""

from __future__ import annotations

from dataclasses import dataclass, field

GiB = 1024 ** 3
MiB = 1024 ** 2

USABLE = 0.9  # the part of another machine's graphics memory to count on (its screen uses some) ...
DEVICE_MARGIN = GiB  # ... less what llama.cpp's --fit leaves free on every device (--fit-target)
RAM_SLACK = 1.5  # ordinary memory left to llama.cpp: this many times what the plan needs there ...
RAM_EXTRA = 3 * GiB  # ... plus this (layers are whole; the context grows with them)
# A context set by hand above this (or "the model's maximum") can take many GB that
# models.needed_bytes doesn't count, and --fit doesn't shrink a context set by hand: such a model
# is offered everything, as before, only in the better order.
ROOMY_CONTEXT = 32768
MIN_MARGIN = GiB  # llama.cpp's own --fit-target (1024 MiB): a smaller one of ours changes nothing
DEFAULT_TARGET_MIB = 1024


@dataclass(frozen=True)
class Lender:
    """One machine a model can use now, as Cluster.lenders() describes it."""

    id: str
    name: str
    endpoint: str  # the --rpc address for everything it lends
    gpu_endpoint: str = ""  # ... for its graphics memory alone ("": it has no such choice)
    gpu_bytes: int = 0  # graphics memory in what it lends (a Mac's whole share)
    ram_bytes: int = 0  # ordinary memory in what it lends (0: none)
    ram_first: bool = False  # behind ``endpoint``, the ordinary memory is llama.cpp's first device
    slow_link: bool = False  # the connection to it is slow (like Wi-Fi)


@dataclass(frozen=True)
class Use:
    """A machine in a plan. ``part``: "gpu" (its graphics memory), "all" (and its ordinary memory)
    or "ram" (it has no graphics memory to lend)."""

    id: str
    name: str
    part: str
    slow_link: bool = False


@dataclass(frozen=True)
class Plan:
    rpc: str = ""  # the --rpc value ("": no other machine)
    fit_target: str = ""  # the --fit-target value ("": llama.cpp's own)
    uses: tuple[Use, ...] = field(default_factory=tuple)

    def args(self) -> dict[str, str]:
        """The preset options of this plan."""
        out: dict[str, str] = {}
        if self.rpc:
            out["rpc"] = self.rpc
        if self.fit_target:
            out["fit-target"] = self.fit_target
        return out

    def text(self) -> str:
        """One sentence for the person: what the model uses besides this machine."""
        if not self.uses:
            return ""
        what = {"gpu": "graphics memory", "all": "graphics memory and ordinary memory", "ram": "memory"}
        parts = [f"{u.name}’s {what.get(u.part, 'memory')}" for u in self.uses]
        return "Uses this machine first, then " + _join(parts) + "."

    def slow(self) -> list[str]:
        """Names of the machines in the plan that are on a slow connection."""
        return [u.name for u in self.uses if u.slow_link]


def _join(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def plain(lenders: list[Lender]) -> Plan:
    """Everything every machine lends, in the order given (Oracle 2.9 and 3.0; smart split off)."""
    return Plan(rpc=",".join(x.endpoint for x in lenders),
                uses=tuple(Use(x.id, x.name, _part(x, True), x.slow_link) for x in lenders))


def usable(x: Lender) -> float:
    """The graphics memory of ``x`` a plan counts on."""
    return max(0.0, USABLE * x.gpu_bytes - DEVICE_MARGIN) if x.gpu_bytes else 0.0


def roomy(context_size: object) -> bool:
    """Is this ModelSettings.contextSize one that needs room the plan can't count?"""
    if isinstance(context_size, bool) or not isinstance(context_size, int):
        return False
    return context_size == -1 or context_size > ROOMY_CONTEXT


def _part(x: Lender, everything: bool) -> str:
    """What of ``x`` a model gets: "gpu", "all" (graphics and ordinary memory) or "ram" (it has
    no graphics memory to lend)."""
    if not x.gpu_bytes:
        return "ram"
    if x.ram_bytes and (everything or not x.gpu_endpoint):
        return "all"  # (a machine that can't lend its graphics memory alone lends both)
    return "gpu"


def plan(need: int, own: int, lenders: list[Lender], *, everything: bool = False) -> Plan:
    """The machines a model that needs ``need`` bytes uses, when this machine holds ``own``.

    A model that fits here (``need`` <= ``own``; it runs across the machines because its settings
    say so) still gets one machine: the best one. ``everything``: all that is lent, only in the
    better order (a model whose context was set large by hand, see ``roomy``).
    """
    if not lenders:
        return Plan()
    rest = max(0, int(need) - max(0, int(own)))
    if everything:
        chosen = sorted(((x, _part(x, True)) for x in lenders), key=_order)
        return Plan(rpc=",".join(x.endpoint for x, _p in chosen),
                    uses=tuple(Use(x.id, x.name, part, x.slow_link) for x, part in reversed(chosen)))

    def quick(x: Lender) -> tuple[bool, int, str]:
        return (x.slow_link, -x.gpu_bytes, x.id)

    with_gpu = sorted((x for x in lenders if x.gpu_bytes > 0), key=quick)
    with_ram = sorted((x for x in lenders if x.ram_bytes > 0), key=lambda x: (x.slow_link, -x.ram_bytes, x.id))
    picked: dict[str, bool] = {}  # lender id -> its ordinary memory too?

    def have() -> float:
        by_id = {x.id: x for x in lenders}
        total = 0.0
        for lid, everything in picked.items():
            x = by_id[lid]
            total += usable(x)
            if x.ram_bytes and (everything or _part(x, False) != "gpu"):
                total += x.ram_bytes
        return total

    # 1. Graphics memory: one machine if one is enough, else the best ones until it is.
    one = next((x for x in with_gpu if usable(x) >= rest and _part(x, False) == "gpu"), None)
    if one is not None:
        picked[one.id] = False
    else:
        for x in with_gpu:
            if have() >= rest and picked:
                break
            picked[x.id] = False
    # 2. Ordinary memory, for what is still left.
    for x in with_ram:
        if have() >= rest and picked:
            break
        picked[x.id] = True
    if have() < rest:  # 3. Not enough by this count: offer everything, llama.cpp measures for real.
        picked = {x.id: True for x in lenders}

    by_id = {x.id: x for x in lenders}
    chosen = [(by_id[lid], _part(by_id[lid], everything)) for lid, everything in picked.items()]

    chosen.sort(key=_order)
    rpc = ",".join(x.endpoint if part != "gpu" or not x.gpu_endpoint else x.gpu_endpoint for x, part in chosen)
    uses = tuple(Use(x.id, x.name, part, x.slow_link) for x, part in reversed(chosen))
    return Plan(rpc=rpc, fit_target=_fit_target(rest, chosen), uses=uses)


def _order(item: tuple[Lender, str]) -> tuple[int, int, bool, int, str]:
    """Slowest first (llama.cpp fills from the back): ordinary memory, then slow links, then small."""
    x, part = item
    slowest = part != "gpu"  # (its ordinary memory is used)
    return (0 if slowest else 1, 0 if slowest and x.ram_first else 1, not x.slow_link, x.gpu_bytes, x.id)


def _fit_target(rest: int, chosen: list[tuple[Lender, str]]) -> str:
    """--fit-target that keeps llama.cpp from filling one machine's ordinary memory further than
    the model needs: "<MiB to leave free on the first device>,1024". Only when exactly one
    machine's ordinary memory is used, that memory is known to be llama.cpp's first device, and
    the model needs clearly less than all of it."""
    with_ram = [x for x, part in chosen if part != "gpu" and x.ram_bytes]
    if len(with_ram) != 1 or not chosen or chosen[0][0] is not with_ram[0] or not with_ram[0].ram_first:
        return ""
    x = with_ram[0]
    graphics = sum(usable(y) for y, _part_ in chosen)
    in_ram = max(0.0, rest - graphics)
    keep_free = x.ram_bytes - (RAM_SLACK * in_ram + RAM_EXTRA)
    if keep_free < MIN_MARGIN:
        return ""
    return f"{int(keep_free // MiB)},{DEFAULT_TARGET_MIB}"
