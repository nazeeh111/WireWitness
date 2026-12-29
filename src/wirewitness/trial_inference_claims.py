"""Native obligations for partial readings and a fixed identification plan.

The VCD parser and the translation of the validated trial remain trusted.
Recompute support, fixed cells, one-bit witnesses and accessibility here.
"""

from itertools import pairwise

from .horizon_claims import less
from .spec import require
from .trial_claims import _add, _Network
from .trial_inference import clock_bound
from .trial_separation import states


def _cells(c, result):
    return {
        **{f"low:{w}": int(w in result.zero) for w in sorted(c.table)},
        **{f"high:{w}": int(w in result.one) for w in sorted(c.table)},
    }


def consequences(c, steps, rows, result):
    """Check named explanations, including a positive covered by low readings."""
    require(c.family == "boolean", "A partial diagnosis requires independent Boolean cells")
    seeds = _cells(c, result)
    seeds.update({f"read:{i}": r.value for i, r in enumerate(rows)})
    n = _Network(seeds)
    bits = [n.wire[f"read:{i}"] for i in range(len(rows))]
    low = {w: n.wire[f"low:{w}"] for w in c.table}
    high = {w: n.wire[f"high:{w}"] for w in c.table}
    # Construct the union from the schedule, independently of discovery's sets.
    supports = {}
    for i, r in enumerate(rows):
        require(1 <= r.edge <= len(steps) and r.signal in ("alarm", "sticky"), "Bad sample site")
        key = r.edge, r.signal
        if key not in supports:
            j = r.edge - 1
            step = steps[j]
            require(
                step is not None and step["raw" if r.signal == "alarm" else "read"],
                "Unscheduled sample",
            )
            pool = {step["word"]}
            if r.signal == "sticky":
                while j and steps[j - 1] is not None:
                    j -= 1
                    pool.add(steps[j]["word"])
            supports[key] = pool
        require(r.support == supports[key], "Changed sample support")

    checks = []
    for w in c.table:
        i = result.zero.get(w)
        if i is not None:
            require(w in rows[i].support, "Missing low explanation")
            checks.append(n.inv(bits[i]))
        # Seeded readings with low results force every word in the pool.
        allowed = n.all(bits[j] for j, r in enumerate(rows) if w in r.support)
        checks.append(n.xor(low[w], allowed))
    if result.conflict is not None:
        i = result.conflict
        checks.append(bits[i])
        checks.extend(low[w] for w in rows[i].support)
        return n.problem("A positive reading covered by negative readings", n.inv(n.all(checks)))

    require(
        set(c.table) == result.free.union(result.zero, result.one)
        and len(c.table) == len(result.free) + len(result.zero) + len(result.one),
        "Bad partition",
    )
    for w, i in result.one.items():
        require(w in rows[i].support, "Missing high explanation")
        checks.extend([bits[i], high[w], n.inv(low[w])])
        checks.extend(low[v] for v in rows[i].support if v != w)
    return n.problem("Every fixed alarm bit follows from the recorded readings", n.inv(n.all(checks)))


def alternatives(c, steps, rows, result):
    """One free selector covers the maximum and all single deletions.

    Its zero code selects the maximum. Codes 1 through k each clear one
    free word. Unused codes also select the maximum. Compare chronological
    raw and sticky levels, without folding them into pool constraints.
    """
    free = sorted(result.free)
    width = len(free).bit_length()
    seeds = {f"choose:{j}": 2 for j in range(width)}
    seeds.update({f"max:{w}": int(w in result.maximum) for w in sorted(c.table)})
    seeds.update({f"read:{j}": r.value for j, r in enumerate(rows)})
    n = _Network(seeds)
    selector = [n.wire[f"choose:{j}"] for j in reversed(range(width))]
    signal = {w: n.wire[f"max:{w}"] for w in c.table}
    checks = []
    for j, w in enumerate(free, 1):
        choose = n.matches(selector, j)
        checks.append(signal[w])
        signal[w] = n.land(signal[w], n.inv(choose))
    for w in result.zero:
        checks.append(n.inv(signal[w]))
    for w in result.one:
        checks.append(signal[w])
    sticky = 0
    levels = {}
    for edge, step in enumerate(steps, 1):
        if step is None:
            sticky = 0
            continue
        alarm = signal[step["word"]]
        sticky = n.nand(n.inv(sticky), n.inv(alarm))
        levels[edge, "alarm"] = alarm
        levels[edge, "sticky"] = sticky
    for i, r in enumerate(rows):
        checks.append(n.inv(n.xor(levels[r.edge, r.signal], n.wire[f"read:{i}"])))
    return n.problem(
        f"Maximum and {len(free)} single-deletion alarms reproduce all enabled readings",
        n.inv(n.all(checks)),
    )


def isolates(c, result, reachable, plan, *, optional=frozenset()):
    """Check the closed set and one legal, isolating experiment per free word."""
    vertices = states(c)
    seeds = _cells(c, result)
    seeds.update({f"reach:{s}": int(s in reachable) for s in vertices})
    seeds.update({f"raw:{q.word}": int(q.raw) for q in plan})
    require(
        sorted(q.word for q in plan) == sorted(result.free), "Missing or repeated identification test"
    )
    n = _Network(seeds)
    low = {w: n.wire[f"low:{w}"] for w in c.table}
    reach = {s: n.wire[f"reach:{s}"] for s in vertices}
    raw = {w: n.wire[f"raw:{w}"] for w in result.free}
    require(optional <= {q.word for q in plan if q.raw}, "Invalid optional direct sites")
    start = c.start // 2
    checks = [reach[start]]
    for s, w, _, t, _ in c.moves:
        checks.append(n.nand(n.land(reach[s], low[w]), n.inv(reach[t])))
        if w in raw and w not in optional:
            # A sticky measurement distinguishing the single deletion
            # would need a first occurrence from inside the closed set.
            checks.append(n.nand(reach[s], raw[w]))
    at = start
    for position, q in enumerate(plan):
        require(q.path, "Empty identification experiment")
        if q.reset:
            at = start
        else:
            require(position > 0, "Missing initial reset")
            checks.append(raw[q.word])
        for j, k in enumerate(q.path):
            require(0 <= k < len(c.moves), "Unknown identification move")
            s, w, _, t, _ = c.moves[k]
            require(s == at, "Invalid identification path")
            at = t
            if j == len(q.path) - 1:
                require(w == q.word, "Wrong target in identification experiment")
            else:
                # An early high before a sticky test would mask its answer.
                checks.append(n.nand(n.inv(raw[q.word]), n.inv(low[w])))
        checks.extend([n.inv(low[q.word]), n.inv(n.wire[f"high:{q.word}"])])
    direct = sum(q.raw for q in plan)
    return n.problem(
        f"Isolate {len(plan)} free words with {direct} direct readings ({direct - len(optional)} required)",
        n.inv(n.all(checks)),
    )


def setup_clocks(c, result, plan, bound, limit=None):
    """Check distance labels, each charged prefix and their exact sum."""
    sticky = {q.word for q in plan if not q.raw}
    if limit is None:
        limit = len(plan) - len(sticky)
    require(len(plan) - len(sticky) <= limit <= len(plan), "Inconsistent clock allowance")
    required = len(plan) - limit
    if not required:
        sticky.clear()
    require(bound.sticky == bool(sticky) and plan, "Missing clock targets")
    targets = sticky or result.free
    offsets = bound.before
    if sticky:
        require(set(offsets) == sticky, "Missing sticky setup cost")
    else:
        require(offsets and set(offsets) <= targets, "Missing first access")
    depth = bound.levels
    start = c.start // 2
    require(
        start in depth
        and all(type(v) is int and 0 <= v < 128 for v in [*depth.values(), *offsets.values()]),
        "Invalid setup distances",
    )
    require(type(bound.lower) is int and len(plan) < bound.lower <= 65535, "Invalid clock claim")
    charges = offsets if sticky else {"first": min(offsets.values())}
    values = {**{f"d:{s}": v for s, v in depth.items()}, **{f"p:{w}": v for w, v in charges.items()}}
    seeds = {f"{name}:{j}": v >> j & 1 for name, v in values.items() for j in range(8)}
    seeds.update(_cells(c, result))
    n = _Network(seeds)

    def bits(name):
        return [n.wire[f"{name}:{j}"] for j in range(8)]

    def const(v, width):
        return [v >> j & 1 for j in range(width)]

    checks = [n.all(n.inv(v) for v in bits(f"d:{start}"))]
    for s, w, _, t, _ in c.moves:
        if s not in depth:
            continue
        source = bits(f"d:{s}")
        if w in targets:
            key = w if sticky else "first"
            checks.append(n.inv(less(n, source, bits(f"p:{key}"))))
        # A shortest prefix may use any forced bit before a direct-only
        # campaign. Sticky isolation can only traverse forced zeros.
        via = n.wire[f"low:{w}"]
        if not sticky:
            via = n.nand(n.inv(via), n.inv(n.wire[f"high:{w}"]))
        if t not in depth:
            checks.append(n.inv(via))
        else:
            step = _add(n, source, const(1, 8), checks=checks)
            checks.append(n.nand(via, less(n, step, bits(f"d:{t}"))))
    # For k=F-limit positive, use the k-th cheapest setup plus one
    # as the direct price. The limit other targets pay that full
    # price, cancelling the allowance in clock.tradeoff. The selected
    # k pay their own setup plus reset. Check the ordering on wires.
    paid = list(charges)
    if sticky and required < len(charges):
        paid = sorted(charges, key=charges.get)
        for a, b in pairwise(paid):
            checks.append(n.inv(less(n, bits(f"p:{b}"), bits(f"p:{a}"))))
        paid = paid[:required]
    total = const(len(plan) + len(paid), 16)
    for w in paid:
        total = _add(n, total, bits(f"p:{w}") + [0] * 8, checks=checks)
    checks.extend(n.inv(n.xor(x, y)) for x, y in zip(total, const(bound.lower, 16), strict=True))
    return n.problem(
        f"Setup distances force {bound.lower} clocks at up to {limit} direct reads",
        n.inv(n.all(checks)),
    )


def tradeoff(c, result, reachable, minimum, plan, limit):
    """The minimum plan's cut is already checked. Keep every blocked target direct."""
    blocked = {q.word for q in minimum if q.raw}
    direct = {q.word for q in plan if q.raw}
    require(blocked <= direct and len(direct) <= limit, "Identification exceeds the direct allowance")
    if minimum != plan:
        yield isolates(c, result, reachable, plan, optional=direct - blocked)
    yield setup_clocks(c, result, minimum, clock_bound(c, result, minimum, limit), limit)


def claims(c, steps, rows, result, reachable, plan):
    yield consequences(c, steps, rows, result)
    if result.conflict is None:
        yield alternatives(c, steps, rows, result)
        if result.free:
            yield isolates(c, result, reachable, plan)
            yield setup_clocks(c, result, plan, clock_bound(c, result, plan))
