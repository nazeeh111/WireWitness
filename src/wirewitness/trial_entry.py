"""Price the time between distinct targets in a Boolean follow-up.

A direct test can follow a different target without restarting. A sticky
test instead needs a reset and a forced-zero prefix. Keep only the two
nearest distinct origins at each state. Discovery proposes the labels;
the independent question checks local inequalities on all moves.
"""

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

    def record(self, limit):
        return {
            "format": "wirewitness.entry/1",
            "direct_limit": limit,
            "direct_surcharge": self.surcharge,
            "lower": self.lower,
            "prices": [[w, self.fees[w]] for w in sorted(self.fees)],
            "ranks": [[s, r.base, r.key, r.peak, r.quiet] for s, r in sorted(self.ranks.items())],
        }


def propose(c, result, limit):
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

    direct = {}
    sticky = {}
    for s, w, _, _, _ in c.moves:
        if w in result.free:
            fee = ranks[s].at(w) + 1
            direct[w] = min(fee, direct.get(w, fee))
            if s in quiet:
                cost = quiet[s] + 1
                sticky[w] = min(cost, sticky.get(w, cost))
    k = len(free) - limit
    premiums = sorted(v - direct[w] for w, v in sticky.items())
    require(k <= len(premiums), "Insufficient direct access for entry pricing")
    surcharge = premiums[k - 1] if k else 0
    fees = {w: min(direct[w] + surcharge, sticky.get(w, direct[w] + surcharge)) for w in free}
    # Quiet states outside the closure have no finite shortest prefix.
    # A common finite cap suffices even there for unconditional local checks.
    cap = max(max(fees.values()), len(best) + 1)
    for s, r in ranks.items():
        if s not in quiet:
            ranks[s] = Rank(r.base, r.key, r.peak, cap)
    return Prices(ranks, fees, surcharge, sum(fees.values()) - limit * surcharge)


def question(c, result, limit, proposal):
    """Check the compressed sum of prices without a product over all masks."""
    ranks, fees = proposal.ranks, proposal.fees
    free = sorted(result.free)
    vertices = states(c)
    require(c.family == "boolean" and free and result.conflict is None, "Need free words")
    require(set(ranks) == set(vertices) and set(fees) == set(free), "Incomplete entry prices")
    integer(limit, "direct allowance", 0, len(free))
    integer(proposal.lower, "clock bound", 1, 65536)
    values = {"direct": integer(proposal.surcharge, "surcharge", 0, 256)}
    for s in vertices:
        r = ranks[s]
        require(type(r.key) is int and r.key in result.free, "Invalid exceptional word")
        for field in ("base", "peak", "quiet"):
            values[f"{field}:{s}"] = integer(getattr(r, field), field, 0, 512)
    for w in free:
        values[f"fee:{w}"] = integer(fees[w], "word price", 1, 512)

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
            # Crediting w consumes the prefix. No other word can carry
            # any part of that credit across the transition.
            checks.append(zero(bits(f"base:{t}" if ranks[t].key == w else f"peak:{t}")))
            fee = bits(f"fee:{w}")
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


def refine(c, result, low, plan, limit, lower):
    """Keep the old answer on ties. Return only a claim that strengthens its lower bound."""
    prices = propose(c, result, limit)
    trial = chain(c, result, low, limit)
    best = min([plan, trial], key=lambda p: sum(len(q.path) + q.reset for q in p))
    if prices.lower <= lower:
        return best, None
    try:
        return best, (question(c, result, limit, prices), prices.record(limit))
    except QuestionLimit:
        return best, None
