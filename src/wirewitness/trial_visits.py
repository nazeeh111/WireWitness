"""Charge each distinct low word at most once per reset segment.

All ordinary moves, even after an alarm, must respect the same upper bound.
A word on a cycle can have positive price. See theory/cycles.
"""

from __future__ import annotations

from dataclasses import dataclass

from .spec import integer, require
from .trial_readings import selected
from .trial_separation import states


def supported(c):
    return c.family == "boolean" and len(c.table) <= 128 and len(c.moves) <= 1024


def _word_bits(c):
    low = sorted(w for w, hit in c.table.items() if not hit)
    return {w: 1 << i for i, w in enumerate(low)}


@dataclass
class Visits:
    cap: int
    reserve: dict[int, int]
    level: dict[int, int]
    low: dict[int, int]
    words: int

    @property
    def groups(self):
        return (len(self.low) + self.cap - 1) // self.cap

    @property
    def lower(self):
        # Each positive needs a separate reading to catch its missed first rise.
        return self.words - len(self.low) + self.groups

    @property
    def clocks(self):
        return self.words + self.groups


def decode(c, data):
    require(supported(c), "Unsupported distinct-word graph")
    require(
        isinstance(data, dict) and set(data) == {"cap", "reserve", "level"},
        "Malformed distinct-word certificate",
    )
    keys = states(c)
    low = _word_bits(c)
    require(bool(low), "Distinct-word proof needs a non-alarm word")
    cap = integer(data["cap"], "distinct-word limit", 1, len(low))

    def table(name, high):
        row = data[name]
        require(isinstance(row, list) and len(row) == len(keys), "Incomplete state table")
        for x in row:
            integer(x, name, 0, high)
        return dict(zip(keys, row, strict=True))

    return Visits(cap, table("reserve", (1 << len(low)) - 1), table("level", cap), low, len(c.table))


def check(c, data):
    """Check every local inequality without discovering components or paths."""
    doc = decode(c, data)
    masks, level = doc.reserve, doc.level
    start = c.start // 2
    require(masks[start].bit_count() <= level[start], "Unpaid initial reserve")
    for s, w, _, t, _ in c.moves:
        delta = (masks[t] | doc.low.get(w, 0)) & ~masks[s]
        require(level[s] + delta.bit_count() <= level[t], "Unpaid distinct-word transition")
    return doc


def propose(c, bound, budget):
    """Charge a component's internal words at entry, ignoring later repeats.

    States have the same reachable set precisely when mutually reachable.
    Use no reset edges here. Recheck the resulting proposal from scratch.
    """
    if not supported(c) or bound >= len(c.table):
        return None
    vertices = states(c)
    low = _word_bits(c)
    index = {s: 1 << j for j, s in enumerate(vertices)}
    reach = index.copy()
    for s, _, _, t, _ in c.moves:
        reach[s] |= index[t]
    for mid in vertices:
        budget.remaining()
        for s in vertices:
            if reach[s] & index[mid]:
                reach[s] |= reach[mid]

    internal = dict.fromkeys(reach.values(), 0)
    for s, w, _, t, _ in c.moves:
        if reach[s] == reach[t]:
            internal[reach[s]] |= low.get(w, 0)
    if not any(internal.values()):
        return None
    masks = {s: internal[reach[s]] for s in vertices}
    level = {s: mask.bit_count() for s, mask in masks.items()}
    for _ in vertices:
        budget.remaining()
        changed = False
        for s, w, _, t, _ in c.moves:
            delta = (masks[t] | low.get(w, 0)) & ~masks[s]
            cost = level[s] + delta.bit_count()
            if cost > len(low):
                return None
            if cost > level[t]:
                level[t] = cost
                changed = True
        if not changed:
            break
    cap = max(level.values())
    if cap == len(low):
        return None
    proof = {"cap": cap, "reserve": list(masks.values()), "level": list(level.values())}
    return proof if check(c, proof).lower > bound else None


def attain(c, bound, budget, allowance):
    """Prefer components whose reserved words are still needed.

    Only return a path attaining both bounds without direct readings.
    Failure leaves the usual planner intact.
    """
    if c.missing:
        return None
    proof = propose(c, bound, budget)
    if proof is None:
        return None
    doc = check(c, proof)
    pending = set(c.table)
    path = [[-1, 0]]
    state = c.start
    while pending and len(path) < doc.clocks:
        budget.remaining()
        left = sum(doc.low.get(w, 0) for w in pending)
        options = []
        for arc in c.arcs[state]:
            if arc.raw or not arc.hits:
                continue
            s, word, hit, t, _ = c.moves[arc.move]
            if word not in pending:
                continue
            delta = (doc.reserve[t] | doc.low.get(word, 0)) & ~doc.reserve[s]
            options.append((hit, (delta & ~left).bit_count(), -word, arc.move, arc.target))
        if options:
            _, _, negative, move, state = min(options)
            pending.remove(-negative)
            path.append([move, 0])
        elif state != c.start:
            path.append([-1, 0])
            state = c.start
        else:
            return None
    if pending or len(path) != doc.clocks or len(selected(c.play(path))) != doc.lower:
        return None
    # Ordinary prices charge each required word once. The distinct-word
    # obligation independently accounts for additional reset clocks.
    return {
        "path": path,
        "prices": [1] * len(c.goals) + [0] * (c.required - len(c.goals)),
        "credit": [0] * len(c.nodes),
        "weight": 0,
        "corrections": [],
        "raw_cover": [],
        "allowance": allowance,
    }, proof
