"""Native witnesses for the cost of a fixed-delay reporter.

An action pays for the whole group. A row rules out every plan that
misses that group set, either always or below a given data-state count.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import access, horizon_witness
from .obligations import lower_bound
from .packing import Payment
from .spec import require


@dataclass(frozen=True)
class Clock:
    delay: int
    prior: int

    @property
    def fill(self):
        return self.delay + self.prior


@dataclass(frozen=True)
class Cut:
    different: tuple[int, ...]
    need: int | None

    def active(self, capacity):
        """None is unlimited capacity in a query, perpetual exclusion on a row."""
        return self.need is None or (capacity is not None and capacity < self.need)

    def edge(self):
        return sum(1 << i for i in self.different)


def collision(p, time, row):
    horizon_witness.validate(p, row, lookback=time.prior)
    pair = horizon_witness.truncate(p, row, time.delay, history=time.prior)
    return Cut(tuple(pair["different"]), None), pair


def memory(p, time, row):
    require(
        isinstance(row, dict)
        and set(row) - {"sticky", "reachable"} == {"prefixes", "pairs"}
        and ("reachable" not in row or row["reachable"] is True),
        "Expected a legal history packing",
    )
    histories, pairs, diff = access.check_paths(
        p, time, row, access.MAX_CODES, reachable="reachable" in row
    )
    require(not diff & p.free, "Memory witness disagrees on a free observation")
    edge = tuple(i for i, mask in enumerate(p.groups) if diff & mask)
    return Cut(edge, len(histories)), histories, pairs


def check_cut(p, time, item, budget):
    """Reconstruct the strongest bus this witness supports.

    Independent payloads can be fixed at zero for a lower witness. The
    native check therefore also reads them if a covered plan could.
    """
    require(
        isinstance(item, dict) and len(item) == 1 and set(item) <= {"collision", "packing"},
        "Malformed allocation obstacle",
    )
    if "collision" in item:
        cut, row = collision(p, time, item["collision"])
        paid = bool(cut.different)
        problems = horizon_witness.price_claims(
            p, [row], time.delay, 1 if paid else None, [[0, 1]] if paid else None, lookback=time.prior
        )
        return cut, problems
    certificate = item["packing"]
    cut, histories, pairs = memory(p, time, certificate)
    master = p.free
    for i, mask in enumerate(p.groups):
        if i not in cut.different:
            master |= mask
    pins = [i for i in range(len(p.ports)) if master >> i & 1]
    q = access._packing(
        p,
        time,
        histories,
        pairs,
        certificate.get("sticky"),
        pins,
        budget,
        reachable="reachable" in certificate,
    )
    return cut, [q]


def price_problem(w, cuts, selected, cost, high, charges):
    """The active rows at the largest capacity persist over this entire interval."""
    active = [{"different": list(c.different)} for c in cuts if c.active(high)]
    require(
        all(set(selected).intersection(r["different"]) for r in active),
        "Reported implementation misses an active requirement",
    )
    if not cost:
        require(charges is None, "A free plan has no price charges")
        return []
    require(active, "Missing lower bound on the price")
    if charges is not None:
        return [Payment.bind(w, active, cost, charges)]
    return [lower_bound(w, active, cost)]
