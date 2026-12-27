"""Build fresh native tasks for a drive, including all unseen alarms at once."""

from __future__ import annotations

from functools import cache

from .horizon_claims import less
from .logic import Graph
from .obligations import Network
from .reach import Transition


def passes(c, steps):
    """Ask for a passing classifier disagreeing on *any* legal input word.

    Replays the actual selected readings, even the sticky levels between
    segments. It does not rely on the searcher's coverage calculation.
    """
    words = sorted(c.table)
    if c.family == "boolean":
        n = Network({f"f:{w}": 2 for w in words})
        bit = {w: n.wire[f"f:{w}"] for w in words}
    else:
        literals = [(i, b) for i in range(c.width) for b in (0, 1)]
        n = Network({"never": 2, **{f"pin:{i}={b}": 2 for i, b in literals}})
        bit = {
            w: n.all(
                [n.inv(n.wire["never"])]
                + [n.inv(n.wire[f"pin:{i}={b}"]) for i, b in literals if (w >> i) & 1 != b]
            )
            for w in words
        }
    sticky = 0
    matches = []
    for step in steps:
        if step is None:
            sticky = 0
            continue
        alarm = bit[step["word"]]
        if step["raw"]:
            matches.append(alarm if step["alarm"] else n.inv(alarm))
        sticky = n.nand(n.inv(sticky), n.inv(alarm))
        if step["read"]:
            matches.append(sticky if step["sticky"] else n.inv(sticky))
    same = n.all(bit[w] if c.table[w] else n.inv(bit[w]) for w in words)
    return n.problem(
        f"No wrong {c.family} alarm passes the selected readings", n.land(n.all(matches), n.inv(same))
    )


def silence(c, p, columns):
    """Every low-to-low move stays in the quiet set. Blind words cannot occur there."""
    for s in sorted(c.quiet):
        n, legal, refs = p.circuit(s)
        word = [refs[1 + j] for j in columns]
        after = refs[1 + len(p.ports) :]
        unmasked = n.all(n.inv(Transition.matches(n, word, w)) for w in c.blind)
        outside = n.all(n.inv(Transition.matches(n, after, p.states[t])) for t in sorted(c.quiet))
        escapes = n.land(n.inv(refs[0]), outside)
        yield n.problem(
            f"Sticky low invariant at state {s}", n.land(legal, n.nand(unmasked, n.inv(escapes)))
        )


def minimum_raw(c, count):
    """Every invisible minimal disagreement requires a direct observation."""
    g = Graph()
    buys = {w: g.var(f"raw:{w}") for w in sorted(c.raw_words)}
    hit = g.all(g.any(buys[w] for w in c.goals[i]) for i in c.missing)
    lower = g.cheaper(list(buys.values()), [1] * len(buys), count)
    n = Network(dict.fromkeys(g.names.values(), 2))
    cover, cheap = n.lower(g, [hit, lower], {k: n.wire[v] for k, v in g.names.items()})
    return n.problem(
        f"No cover of invisible errors with fewer than {count} raw readings", n.land(cover, cheap)
    )


def clock_bound(c, prices, h, weight, raw, lower, rows=None):
    """Check every local credit inequality and the total with seeded, unsigned adders."""
    raised, _ = c.corrections(1, rows or [], raw)
    values = {
        "weight": weight,
        **{f"lift:{i}": v for i, v in enumerate(raised.values())},
        **{f"fee:{i}": v for i, v in enumerate(prices)},
        **{f"credit:{s}": v for s, v in zip(c.nodes, h, strict=True)},
    }
    # Include space for every possible carry. The sum of all fees,
    # a single credit, a lower bound and the initial reset all fit.
    width = (
        sum(prices) + max(h) + lower + max(raised.values(), default=0) + (raw + 1) * weight + 2
    ).bit_length()
    n = Network({f"{k}:{j}": (v >> j) & 1 for k, v in values.items() for j in range(width)})

    def bits(v):
        return [(v >> j) & 1 for j in range(width)]

    def read(k):
        return [n.wire[f"{k}:{j}"] for j in range(width)]

    def add(a, b):
        out, carry = [], 0
        for x, y in zip(a, b, strict=True):
            change = n.xor(x, y)
            out.append(n.xor(change, carry))
            carry = n.nand(n.nand(x, y), n.nand(change, carry))
        return out

    costs = [read(f"fee:{j}") for j in range(len(prices))]
    credit = {v: read(f"credit:{v}") for v in c.nodes}
    ok = []
    for s in c.nodes:
        available = add(credit[s], bits(1))
        for a in c.arcs[s]:
            due = credit[a.target]
            for i in a.hits:
                due = add(due, costs[i])
            budget = add(available, read("weight")) if a.raw else available
            ok.append(n.inv(less(n, budget, due)))
    # For unlisted vertices the remaining lower bound is max(0, due - available).
    # Its consistency follows by summing the local prices. For listed vertices
    # check both dominance and every outgoing edge, including cuts to the default.
    lifted = {key: read(f"lift:{i}") for i, key in enumerate(raised)}
    spare = [bits(0)]
    for _ in range(raw):
        spare.append(add(spare[-1], read("weight")))

    @cache
    def bill(mask):
        if mask == 0:
            return bits(0)
        low = mask & -mask
        return add(bill(mask ^ low), costs[low.bit_length() - 1])

    def allowance(key):
        s, _, spent = key
        return add(credit[s], spare[raw - spent])

    one = bits(1)
    for key, v in lifted.items():
        ok.append(n.inv(less(n, add(v, allowance(key)), bill(key[1]))))
        for other in c.successors(key, raw):
            if other in lifted:
                ok.append(n.inv(less(n, add(one, lifted[other]), v)))
            else:
                # v <= 1 + max(0, due - available).
                too_high = less(n, add(one, bill(other[1])), add(v, allowance(other)))
                ok.append(n.nand(less(n, one, v), too_high))
    start = c.start, (1 << c.required) - 1, 0
    if lifted:
        ok.append(n.inv(less(n, add(one, lifted[start]), bits(lower))))
    else:
        ok.append(n.inv(less(n, add(one, bill(start[1])), add(allowance(start), bits(lower)))))
    return n.problem(f"At least {lower} clocks including first clear", n.inv(n.all(ok)))


def claims(c, p, columns, steps, plan, lower):
    yield passes(c, steps)
    if c.missing:
        yield from silence(c, p, columns)
        yield minimum_raw(c, len(plan["raw_cover"]))
    yield clock_bound(
        c,
        plan["prices"],
        plan["credit"],
        plan["weight"],
        max(len(plan["raw_cover"]), plan["allowance"] or 0),
        lower,
        plan["corrections"],
    )
