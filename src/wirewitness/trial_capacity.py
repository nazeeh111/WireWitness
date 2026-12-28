"""Bound a reading's price without enumerating all quiet histories.

Charge Boolean single-word errors. A state allowance bounds the price
of a reference-low history, counting even repetitions. A high discrepancy
requires a missed first rise. See theory/capacity.
"""

from __future__ import annotations

from dataclasses import dataclass

from .spec import integer, require
from .trial_readings import selected
from .trial_separation import states


def supported(c):
    # One explicit native truth table per possible single flip.
    return c.family == "boolean" and len(c.table) <= 128 and len(c.moves) <= 1024


def propose(c, bound, budget):
    """Charge one full read for a hit or a blind word. Charge one unit
    for each other word that cannot occur on a reference-low cycle.
    """
    if not supported(c) or bound >= len(c.table):
        return None
    quiet = [(s, w, t) for s, w, y, t, _ in c.moves if s in c.quiet and not y]
    index = {s: i for i, s in enumerate(sorted(c.quiet))}
    reach = {s: 1 << i for s, i in index.items()}
    for s, _, t in quiet:
        reach[s] |= 1 << index[t]
    for mid, i in index.items():
        for s in index:
            if reach[s] >> i & 1:
                reach[s] |= reach[mid]
    cyclic = {w for s, w, t in quiet if reach[t] >> index[s] & 1}
    visible = {w for _, w, _ in quiet}
    if visible == cyclic:
        return None

    # With zero fees on all cycles, a simple path attains the maximum.
    allowance = dict.fromkeys(index, 0)
    for _ in index:
        budget.remaining()
        changed = False
        for s, w, t in quiet:
            cost = allowance[s] + int(w not in cyclic)
            if cost > allowance[t]:
                allowance[t] = cost
                changed = True
        if not changed:
            break
    cap = max(allowance.values())
    if not 1 <= cap <= 128:
        return None
    fees = [cap if w not in visible else int(w not in cyclic) for w in sorted(c.table)]
    if sum(fees) <= bound * cap:
        return None
    return {"cap": cap, "prices": fees, "allowance": [allowance.get(s) for s in states(c)]}


@dataclass
class Capacity:
    cap: int
    prices: dict[int, int]
    allowance: dict[int, int | None]

    @property
    def lower(self):
        return (sum(self.prices.values()) + self.cap - 1) // self.cap


def decode(c, proof):
    require(supported(c), "Unsupported reading price table")
    require(
        isinstance(proof, dict) and set(proof) == {"cap", "prices", "allowance"},
        "Malformed reading capacity",
    )
    cap = integer(proof["cap"], "reading capacity", 1, 128)
    fees, levels = proof["prices"], proof["allowance"]
    vertices = states(c)
    require(isinstance(fees, list) and len(fees) == len(c.table), "Missing word price")
    require(isinstance(levels, list) and len(levels) == len(vertices), "Missing state allowance")
    for fee in fees:
        integer(fee, "rival price", 0, 128)
    for x in levels:
        if x is not None:
            integer(x, "prefix allowance", 0, 128)
    require(any(fees), "Empty price table")
    return Capacity(
        cap, dict(zip(sorted(c.table), fees, strict=True)), dict(zip(vertices, levels, strict=True))
    )


def check(c, proof):
    """Verify local inequalities, independently of the proposal algorithm."""
    doc = decode(c, proof)
    active = doc.allowance
    require(active[c.start // 2] is not None, "Missing reset allowance")
    require(max(doc.prices.values()) <= doc.cap, "One raw read exceeds capacity")
    require(all(x is None or x <= doc.cap for x in active.values()), "Oversized state allowance")
    for s, w, hit, t, _ in c.moves:
        if not hit and active[s] is not None:
            require(
                active[t] is not None and active[s] + doc.prices[w] <= active[t],
                "Invalid allowance on a quiet transition",
            )
    return doc


def scale_clock(c, plan, lower, price_table):
    """Give each read unit a share of a clock. No new search is needed."""
    doc = check(c, price_table)
    q = doc.cap
    if q <= 1:
        return plan, lower
    # Each required word costs one clock. A word consuming one unit of
    # quiet allowance also earns a fraction 1/q. Beyond the first rise,
    # only a paid raw sample can collect this extra unit.
    p = [q + int(w in c.blind or (not c.table[w] and doc.prices[w] == 1)) for (w,) in c.goals]
    if c.required > len(p):  # redundant first-rise obligation
        p.append(0)
    # Try keeping the same credit after a first rise. When this works,
    # even unlimited direct access cannot beat the price. Otherwise
    # discard all high-state credit and grant one unit per direct sample.
    credit = {s: q - value if value is not None else 0 for s, value in doc.allowance.items()}
    bonus = {w: fee - q for (w,), fee in zip(c.goals, p[: len(c.goals)], strict=True)}
    debit = int(any(credit[t] + bonus[w] > credit[s] for s, w, _, t, _ in c.moves))
    h = [0 if debit and s & 1 else credit[s // 2] for s in c.nodes]
    raw = max(plan["allowance"] or 0, len(plan["raw_cover"]))
    if sum(p) <= h[c.nodes.index(c.start)] + debit * raw + (lower - 1) * q:
        return plan, lower
    result = c.clocks(p, h, debit, raw, scale=q)
    return dict(plan, prices=p, credit=h, weight=debit, corrections=[], scale=q), result


def attain(c, bound, budget, allowance=None):
    """Try a drive that meets both prices without a subset search.

    Take a fresh quiet word before any fresh alarm. Clear when neither
    is available. Failure has no logical force. A successful proposal
    still goes through the usual drive, alarm and local price checks.
    """
    if c.missing:
        return None
    data = propose(c, bound, budget)
    if data is None or data["cap"] == 1:
        return None
    plan = {"raw_cover": [], "allowance": allowance, "corrections": []}
    plan, lower = scale_clock(c, plan, 1, data)
    if "scale" not in plan:
        return None
    credit = dict(zip(c.nodes, plan["credit"], strict=True))
    todo = set(c.table)
    path = [[-1, 0]]
    state = c.start
    while todo:
        if len(path) >= lower:
            return None
        budget.remaining()
        choices = []
        for arc in c.arcs[state]:
            if not arc.hits or arc.raw:
                continue
            _, w, hit, _, _ = c.moves[arc.move]
            if w in todo:
                # Prefer successors with more credit left for later words.
                choices.append((hit, -credit[arc.target], -w, arc.move, arc.target))
        if choices:
            _, _, neg, move, state = min(choices)
            todo.remove(-neg)
            path.append([move, 0])
        elif state == c.start:
            return None
        else:
            path.append([-1, 0])
            state = c.start
    if len(path) != lower or len(selected(c.play(path))) != check(c, data).lower:
        return None
    return dict(plan, path=path), lower, data
