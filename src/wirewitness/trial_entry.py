"""Price the time between distinct targets in a Boolean follow-up.

A direct test can follow a different target without restarting. A sticky
test instead needs a reset and a forced-zero prefix. Keep only the two
nearest distinct origins at each state. Discovery proposes the labels;
the independent question checks local inequalities on all moves.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass

from . import trial_inference as infer
from .horizon_claims import less
from .spec import integer, require
from .trial_claims import QuestionLimit, _add, _Network
from .trial_separation import states


@dataclass(frozen=True)
class Rank:
    base: int
    key: int
    peak: int
    quiet: int

    def at(self, word):
        return self.peak if word == self.key else self.base


@dataclass(frozen=True)
class Prices:
    ranks: dict[int, Rank]
    fees: dict[int, int]
    surcharge: int
    lower: int
    carry: int | None = None

    def record(self, limit):
        return {
            "format": "wirewitness.entry/1",
            "direct_limit": limit,
            **({"carry_state": self.carry} if self.carry is not None else {}),
            "direct_surcharge": self.surcharge,
            "lower": self.lower,
            "prices": [[w, self.fees[w]] for w in sorted(self.fees)],
            "ranks": [[s, r.base, r.key, r.peak, r.quiet] for s, r in sorted(self.ranks.items())],
        }


def propose(c, result, limit, *, strengthen=False):
    """Compute all distances from a previous distinct word in one traversal."""
    free = sorted(result.free)
    require(free and result.conflict is None and c.family == "boolean", "Need free Boolean words")
    integer(limit, "direct allowance", 0, len(free))
    start = c.start // 2
    arcs = defaultdict(list)
    queue = deque()
    for s, w, _, t, _ in c.moves:
        arcs[s].append((w, t))
        if w in result.free:
            queue.append((t, w, 0))
    # After a different target, start at its destination with cost zero.
    # Reset can precede any target and costs one clock. No other source
    # can be excluded, so a third arrival cannot improve any price.
    queue.append((start, None, 1))
    best = defaultdict(dict)
    while queue:
        s, origin, depth = queue.popleft()
        if len(best[s]) == 2 or origin in best[s]:
            continue
        best[s][origin] = depth
        for _, t in arcs[s]:
            queue.append((t, origin, depth + 1))

    quiet = {start: 1}
    todo = [start]
    for s in todo:
        for w, t in arcs[s]:
            if w in result.zero and t not in quiet:
                quiet[t] = quiet[s] + 1
                todo.append(t)

    ranks = {}
    for s, costs in best.items():
        key, base = next(iter(costs.items()))
        peak = base if key is None else max(costs.values())
        ranks[s] = Rank(base, free[0] if peak == base else key, peak, quiet.get(s, 0))

    price = _price(c, result, limit, free, quiet, ranks.copy(), None)
    if strengthen:
        # A visit can leave one unit for the next target, provided every
        # target entering that state gives the unit up. Raising a zero
        # level to one preserves growth, and quiet levels are at least one.
        destinations = sorted({t for _, w, _, t, _ in c.moves if w in result.free})
        for t in destinations[: infer.MAX_ROUTE_ARCS // len(c.moves)]:
            r = ranks[t]
            if r.base:
                continue
            raised = ranks | {t: Rank(1, r.key, max(1, r.peak), r.quiet)}
            other = _price(c, result, limit, free, quiet, raised, t)
            if other.lower > price.lower:
                price = other
    return price


def _price(c, result, limit, free, quiet, ranks, carry):
    """Charge each word for its cheapest occurrence, including any credit left behind."""
    direct = {}
    sticky = {}
    for s, w, _, t, _ in c.moves:
        if w in result.free:
            fee = ranks[s].at(w) + 1 - int(t == carry)
            direct[w] = min(fee, direct.get(w, fee))
            if s in quiet:
                cost = quiet[s] + 1 - int(t == carry)
                sticky[w] = min(cost, sticky.get(w, cost))
    k = len(free) - limit
    premiums = sorted(v - direct[w] for w, v in sticky.items())
    require(k <= len(premiums), "Insufficient direct access for entry pricing")
    surcharge = premiums[k - 1] if k else 0
    fees = {w: min(direct[w] + surcharge, sticky.get(w, direct[w] + surcharge)) for w in free}
    # Quiet states outside the closure have no finite shortest prefix.
    # A common finite cap suffices even there for unconditional local checks.
    cap = max(max(fees.values()), len(ranks) + 1)
    for s, r in ranks.items():
        if s not in quiet:
            ranks[s] = Rank(r.base, r.key, r.peak, cap)
    return Prices(ranks, fees, surcharge, sum(fees.values()) - limit * surcharge, carry)


def question(c, result, limit, proposal):
    """Check the compressed sum of prices without a product over all masks."""
    ranks, fees = proposal.ranks, proposal.fees
    free = sorted(result.free)
    vertices = states(c)
    require(c.family == "boolean" and free and result.conflict is None, "Need free words")
    require(set(ranks) == set(vertices) and set(fees) == set(free), "Incomplete entry prices")
    integer(limit, "direct allowance", 0, len(free))
    integer(proposal.lower, "clock bound", 1, 65536)
    if proposal.carry is not None:
        require(type(proposal.carry) is int and proposal.carry in ranks, "Invalid carry state")
    values = {"direct": integer(proposal.surcharge, "surcharge", 0, 256)}
    for s in vertices:
        r = ranks[s]
        require(type(r.key) is int and r.key in result.free, "Invalid exceptional word")
        for field in ("base", "peak", "quiet"):
            values[f"{field}:{s}"] = integer(getattr(r, field), field, 0, 512)
    for w in free:
        values[f"fee:{w}"] = integer(fees[w], "word price", 0, 512)

    # The problem is fully seeded. Enforce every carry and the final sum.
    width = max(2, max(values.values()).bit_length() + 1)
    seeds = {f"{k}:{i}": (v >> i) & 1 for k, v in values.items() for i in range(width)}
    seeds.update({f"low:{w}": int(w in result.zero) for w in sorted(c.table)})
    n = _Network(seeds)
    checks = []
    one = [1] + [0] * (width - 1)

    def bits(k):
        return [n.wire[f"{k}:{i}"] for i in range(width)]

    def at(s, w):
        return bits(f"peak:{s}" if ranks[s].key == w else f"base:{s}")

    def le(x, y):
        return n.inv(less(n, y, x))

    def add(x, y):
        return _add(n, x, y, checks=checks)

    def zero(x):
        return n.all(n.inv(v) for v in x)

    checks.append(le(bits(f"quiet:{c.start // 2}"), one))
    for s in vertices:
        checks.append(le(bits(f"base:{s}"), bits(f"peak:{s}")))
        checks.append(le(bits(f"peak:{s}"), bits(f"quiet:{s}")))
    pairs = set()
    for s, w, _, t, _ in c.moves:
        if (s, t) not in pairs:
            pairs.add((s, t))
            # Ordinary words use the base inequality. The exceptional
            # target at t uses its own rank at s, even if s has a different key.
            checks.append(le(bits(f"base:{t}"), add(bits(f"base:{s}"), one)))
            checks.append(le(bits(f"peak:{t}"), add(at(s, ranks[t].key), one)))
        quiet = add(bits(f"quiet:{s}"), one)
        checks.append(n.nand(n.wire[f"low:{w}"], n.inv(le(bits(f"quiet:{t}"), quiet))))
        if w in result.free:
            # Pay for the largest level any other target can retain.
            # The original all-zero case keeps its compact transcript.
            remaining = bits(f"base:{t}" if ranks[t].key == w else f"peak:{t}")
            fee = bits(f"fee:{w}")
            if t == proposal.carry:
                checks.append(le(remaining, one))
                fee = add(fee, one)
            else:
                checks.append(zero(remaining))
            checks.append(le(fee, quiet))
            checks.append(le(fee, add(add(at(s, w), one), bits("direct"))))

    def wide(xs):
        return xs + [0] * (19 - len(xs))

    total = [0] * 19
    for w in free:
        total = add(total, wide(bits(f"fee:{w}")))
    required = [proposal.lower >> i & 1 for i in range(19)]
    for _ in range(limit):
        required = add(required, wide(bits("direct")))
    checks.extend(n.inv(n.xor(x, y)) for x, y in zip(total, required, strict=True))
    return n.problem(
        f"Entry prices force {proposal.lower} clocks with up to {limit} direct readings",
        n.inv(n.all(checks)),
    )


def chain(c, result, low, limit):
    """Continue from a sticky test to nearby raw targets before restarting."""
    _, separate = infer.recovery(c, result, low, separate=True)
    order = sorted(separate, key=lambda q: q.raw)
    pending = {q.word: q for q in order}
    extra = limit - sum(q.raw for q in order)
    require(extra >= 0, "Insufficient direct access")
    arcs = defaultdict(list)
    for i, (s, w, _, t, _) in enumerate(c.moves):
        arcs[s].append((w, t, i))
    route = []
    while pending:
        first = next(iter(pending))
        q = pending.pop(first)
        route.append(q)
        while pending:
            start = c.moves[q.path[-1]][3]
            paths = {start: ()}
            todo = [start]
            found = None
            for s in todo:
                for w, t, i in arcs[s]:
                    option = pending.get(w)
                    if option and (option.raw or extra) and len(paths[s]) < len(option.path):
                        found = infer.Query(w, True, (*paths[s], i), False)
                        break
                    if t not in paths:
                        todo.append(t)
                        paths[t] = (*paths[s], i)
                if found:
                    break
            if found is None:
                break
            q = found
            if not pending.pop(q.word).raw:
                extra -= 1
            route.append(q)
    return route


def _relocate(c, result, plan, lower):
    """Move one test to shorten a detour before a direct reading.

    _weave scans the graph once to index edges and at most once per
    reading. Cap total edge visits across trials. Each order uses the
    same direct targets. Only a strict improvement replaces the plan.
    """
    size = len(plan)
    remaining = infer.MAX_ROUTE_ARCS // ((size + 1) * len(c.moves))
    cost = infer._clocks(plan)
    while remaining and cost > lower:
        gaps = {i for i, q in enumerate(plan) if q.raw and (q.reset or len(q.path) > 1)}
        chosen = plan
        for i, q in enumerate(plan):
            rest = plan[:i] + plan[i + 1 :]
            for j in range(size):
                # Moving i breaks the links into i and i+1. Inserting
                # at j breaks the link into j in the shortened order.
                if i == j or gaps.isdisjoint((i, i + 1, j + (i < j))):
                    continue
                order = [*rest[:j], q, *rest[j:]]
                score, candidate = infer._weave(c, result.zero, order)
                if score < cost:
                    cost, chosen = score, list(candidate)
                remaining -= 1
                if not remaining or cost == lower:
                    return chosen
        if chosen is plan:
            break
        plan = chosen
    return plan


def refine(c, result, low, plan, limit, lower):
    """Keep the old answer on ties. Return only a claim that strengthens its lower bound."""
    prices = propose(c, result, limit, strengthen=True)
    trial = chain(c, result, low, limit)
    best = min([plan, trial], key=infer._clocks)
    best = _relocate(c, result, best, max(lower, prices.lower))
    if prices.lower <= lower:
        return best, None
    try:
        return best, (question(c, result, limit, prices), prices.record(limit))
    except QuestionLimit:
        return best, None
