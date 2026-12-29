"""Build fresh native tasks for a drive, including all unseen alarms at once."""

from __future__ import annotations

from . import proposal, trial_separation
from .common import Limit
from .horizon_claims import less
from .logic import Graph
from .obligations import Network
from .reach import Transition
from .spec import integer, require
from .trial_readings import cube, selected


class QuestionLimit(Limit):
    """An optional proof may revert to a smaller question during discovery."""


class _Network(Network):
    """Bound trial-specific expansion before a large question exhausts RAM."""

    def nand(self, a, b):
        if len(self.gates) >= 1 << 19:
            raise QuestionLimit("Trial question reached 524,288 NAND gates. Reduce the trial size.")
        return super().nand(a, b)


def _inputs(c, name, flips=None):
    """Free bits range over the entire class. Fixed bits describe one rival."""
    high = None if flips is None else {w for w, y in c.table.items() if y ^ (w in flips)}
    if c.family == "boolean":
        # A negative row can refute a low before splitting any positives.
        return {
            f"{name}f:{w}": 2 if high is None else int(w in high)
            for w in sorted(c.table, key=lambda w: (c.table[w], w))
        }
    term = cube(c.width, high) if high is not None else None
    fixed, value = term or (0, 0)
    return {
        name + "never": 2 if high is None else int(not high),
        **{
            f"{name}pin:{i}={b}": 2 if high is None else int(fixed >> i & 1 and value >> i & 1 == b)
            for i in range(c.width)
            for b in (0, 1)
        },
    }


def _truth(c, n, name):
    if c.family == "boolean":
        return {w: n.wire[f"{name}f:{w}"] for w in c.table}
    return {
        w: n.all(
            [n.inv(n.wire[name + "never"])]
            + [n.inv(n.wire[f"{name}pin:{i}={1 - (w >> i & 1)}"]) for i in range(c.width)]
        )
        for w in c.table
    }


def _mismatches(n, bit, steps):
    sticky = 0
    for i, step in enumerate(steps):
        if step is None:
            sticky = 0
            continue
        alarm = bit[step["word"]]
        sticky = n.nand(n.inv(sticky), n.inv(alarm))
        for site, x, y in ((2 * i, alarm, step["alarm"]), (2 * i + 1, sticky, step["sticky"])):
            yield site, n.inv(x) if y else x


def passes(c, steps, budget=None):
    """Require every passing classifier to agree on *all* legal pin words."""
    n = _Network(_inputs(c, ""))
    bit = _truth(c, n, "")
    sites = selected(steps)
    match = n.all(n.inv(diff) for site, diff in _mismatches(n, bit, steps) if site in sites)
    same = n.all(bit[w] if c.table[w] else n.inv(bit[w]) for w in c.table)
    query = n.problem(
        f"No wrong {c.family} alarm passes the selected readings", n.land(match, n.inv(same))
    )
    # The free bits encode two signs per pin. Lexicographic splitting can
    # exhaust the native search budget even for a single 16-bit decoder.
    # Suggest splits using the active gates. Neither the question nor the
    # replay path depends on this heuristic. Rattle checks every leaf.
    if budget is not None and c.family == "cube" and 16 <= len(n.inputs) - 2 <= 512:
        width = len(n.inputs) + len(n.gates)
        network = len(n.inputs), n.gates, (query.root, 0, 1)
        query.advice = proposal.propose(network, proposal.priority(network), budget, width)
    return query


def witnesses(c, steps, examples):
    """Check the alternatives, isolated errors and all-site packing, including unselected sites."""
    names = {tuple(group): f"r{j}:" for j, group in enumerate(c.goals)}
    for x in examples:
        names.setdefault(tuple(x["flips"]), f"r{len(names)}:")
    n = _Network(
        {k: v for group, prefix in names.items() for k, v in _inputs(c, prefix, set(group)).items()}
    )
    tables = {}
    checks = []
    for group, prefix in names.items():
        bits = tables[group] = _truth(c, n, prefix)
        flips = set(group)
        checks.extend(bits[w] if y ^ (w in flips) else n.inv(bits[w]) for w, y in c.table.items())
    sites = selected(steps)
    paid = {}
    for x in examples:
        only = 2 * (x["edge"] - 1) + int(x["signal"] == "sticky")
        for site, delta in _mismatches(n, tables[tuple(x["flips"])], steps):
            if site in sites:
                checks.append(delta if only == site else n.inv(delta))
            if x["packed"]:
                # At most one charged alternative differs at any possible reading.
                if site in paid:
                    checks.append(n.nand(paid[site], delta))
                    delta = n.nand(n.inv(paid[site]), n.inv(delta))
                paid[site] = delta
    bound = sum(x["packed"] for x in examples)
    return n.problem(
        f"Every reading has a rival and {bound} have disjoint responses on this drive",
        n.inv(n.all(checks)),
    )


def separation(c, certificate):
    """One alarm or sticky site can expose at most one of these rivals."""
    mark, owner, mixed, outside = trial_separation.labels(c, certificate)
    width = outside.bit_length()
    ids = certificate["groups"]
    seeds = {f"mark:{s}:{k}": (v >> k) & 1 for s, v in mark.items() for k in range(width)}
    for j in ids:
        seeds.update(_inputs(c, f"r{j}:", set(c.goals[j])))
    n = _Network(seeds)
    codes = {s: [n.wire[f"mark:{s}:{k}"] for k in range(width)] for s in mark}

    def at(s, value):
        return Transition.matches(n, codes[s], value)

    def any_of(*bits):
        return n.inv(n.all(n.inv(b) for b in bits))

    checks = [n.inv(at(c.start // 2, outside))]
    # Verify the truth tables of all charged rivals against a single owner
    # per legal word. The same condition handles the first reference hit.
    for index, j in enumerate(ids, 1):
        bits = _truth(c, n, f"r{j}:")
        checks.extend(
            bits[w] if y ^ (owner[w] == index) else n.inv(bits[w]) for w, y in c.table.items()
        )
    for s, w, hit, t, _ in c.moves:
        if hit:
            continue
        same = n.all(n.inv(n.xor(a, b)) for a, b in zip(codes[s], codes[t], strict=True))
        keep = [n.inv(at(t, outside)), any_of(at(s, 0), at(t, mixed), same)]
        if j := owner[w]:
            keep.append(any_of(at(t, j), at(t, mixed)))
            keep.append(any_of(at(s, 0), at(s, j)))
        checks.append(any_of(at(s, outside), n.all(keep)))
    return n.problem(f"At least {len(ids)} readings across all drive lengths", n.inv(n.all(checks)))


def cover_bound(c, doc):
    """Encode the local prefix and residual checks for the AnTT cover theorem."""
    masks = set(doc.masks.values())
    for row in doc.frontier.values():
        masks.update(row)
    for layer in doc.layers:
        masks.update(layer)
    count = len(c.goals)
    seeds = {f"mask:{m}:{j}": m >> j & 1 for m in sorted(masks) for j in range(count)}
    for j, group in enumerate(c.goals):
        seeds.update(_inputs(c, f"r{j}:", set(group)))
    n = _Network(seeds)
    bits = {m: [n.wire[f"mask:{m}:{j}"] for j in range(count)] for m in masks}
    checks = list(bits[(1 << count) - 1])

    def include(a, b):
        checks.extend(n.nand(x, n.inv(y)) for x, y in zip(bits[a], bits[b], strict=True))

    # Compute the actual discrepancy of each candidate on each word.
    # Every column must belong to an alarm that is wrong somewhere.
    for j in range(count):
        rival = _truth(c, n, f"r{j}:")
        for w, y in c.table.items():
            delta = n.inv(rival[w]) if y else rival[w]
            checks.append(n.inv(n.xor(delta, bits[doc.masks[w]][j])))
        checks.append(n.inv(n.all(n.inv(bits[m][j]) for m in doc.masks.values())))

    def dominate(required, options):
        need = 0
        for m in required:
            need |= m
        for after in options:
            if need & ~after == 0:
                for m in required:
                    include(m, after)
                return
        checks.append(0)

    # The host chooses inclusion witnesses. Verify every implication even
    # for raw sites after a hit and for states with multiple possible pasts.
    for m in sorted(set(doc.masks.values()).union(*doc.frontier.values())):
        dominate([m], doc.menu)
    for s, w, hit, t, _ in c.moves:
        if not hit:
            for a in doc.frontier[s]:
                dominate([a, doc.masks[w]], doc.frontier[t])

    for i, layer in enumerate(doc.layers):
        for todo, pivot in layer.items():
            checks.append(bits[todo][pivot])
            for action in doc.menu:
                if not (action >> pivot & 1):
                    checks.append(n.inv(bits[action][pivot]))
                    continue
                checks.append(bits[action][pivot])
                # The last step needs a surviving rival. Higher rows
                # require a previously checked child disjoint from this site.
                child = todo & ~action
                if i == 0:
                    if child:
                        j = (child & -child).bit_length() - 1
                        checks.extend([bits[todo][j], n.inv(bits[action][j])])
                    else:
                        checks.append(0)
                elif child in doc.layers[i - 1]:
                    include(child, todo)
                    checks.extend(n.nand(x, y) for x, y in zip(bits[child], bits[action], strict=True))
                else:
                    checks.append(0)
    return n.problem(
        f"At least {doc.lower} readings by prefix and residual covers", n.inv(n.all(checks))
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
    n = _Network(dict.fromkeys(g.names.values(), 2))
    cover, cheap = n.lower(g, [hit, lower], {k: n.wire[v] for k, v in g.names.items()})
    return n.problem(
        f"No cover of invisible errors with fewer than {count} raw readings", n.land(cover, cheap)
    )


def _add(n, a, b, *, checks=None):
    out, carry = [], 0
    for x, y in zip(a, b, strict=True):
        change = n.xor(x, y)
        out.append(n.xor(change, carry))
        carry = n.nand(n.nand(x, y), n.nand(change, carry))
    if checks is not None:
        checks.append(n.inv(carry))
    return out


def capacity_bound(c, doc):
    """Single-flip price cap before, at and after the first reference hit."""
    # Local sums fit in nine bits. Both the total and a valid threshold
    # product are at most 128 * len(prices) on these fixed inputs.
    width = max(9, (128 * len(doc.prices)).bit_length())
    values = {
        "cap": doc.cap,
        **{f"price:{w}": fee for w, fee in doc.prices.items()},
        **{f"allow:{s}": v or 0 for s, v in doc.allowance.items()},
    }
    seeds = {f"{k}:{i}": v >> i & 1 for k, v in values.items() for i in range(width)}
    seeds.update({f"active:{s}": int(v is not None) for s, v in doc.allowance.items()})
    for w in doc.prices:
        seeds.update(_inputs(c, f"r{w}:", {w}))
    n = _Network(seeds)

    def read(k):
        return [n.wire[f"{k}:{i}"] for i in range(width)]

    active = {s: n.wire[f"active:{s}"] for s in doc.allowance}
    levels = {s: read(f"allow:{s}")[:9] for s in active}
    cap = read("cap")
    prices = {w: read(f"price:{w}") for w in doc.prices}
    checks = [active[c.start // 2], n.inv(n.all(n.inv(v) for v in cap))]
    total = [0] * width
    for w, price in prices.items():
        # Each rival differs at exactly one word. The price of that
        # rival is exactly the sum exposed by a direct reading of w.
        rival = _truth(c, n, f"r{w}:")
        checks.extend(rival[t] if hit ^ (w == t) else n.inv(rival[t]) for t, hit in c.table.items())
        checks.append(n.inv(less(n, cap, price)))
        total = _add(n, total, price)
    for s, level in levels.items():
        checks.append(n.nand(active[s], less(n, cap[:9], level)))
    for s, w, hit, t, _ in c.moves:
        if not hit:
            checks.append(n.nand(active[s], n.inv(active[t])))
            due = _add(n, levels[s], prices[w][:9])
            checks.append(n.nand(active[s], less(n, levels[t], due)))

    # A strictly larger bill than cap * (lower - 1) excludes that budget.
    threshold = [0] * width
    if not 1 <= doc.lower <= len(prices):
        checks.append(0)
    else:
        for _ in range(doc.lower - 1):
            threshold = _add(n, threshold, cap)
    checks.append(less(n, threshold, total))
    return n.problem(f"At least {doc.lower} readings by per-word prices", n.inv(n.all(checks)))


def visits_bound(c, doc, *, reads=None, clocks=None):
    """Charge distinct negative words over every ordinary move, including after a rise.

    The same induction bounds the words in a low sample and in a whole reset
    segment. All positive words have the full price for the reading bound,
    and zero price for the segment bound. See the joint AnTT theorem.
    """
    W, h, cap = doc.reserve, doc.level, doc.cap
    index = {w: i for i, w in enumerate(sorted(w for w, high in c.table.items() if not high))}
    count = len(index)
    length = len(c.table)
    positives = length - count
    vertices = trial_separation.states(c)
    reads = doc.lower if reads is None else reads
    clocks = doc.clocks if clocks is None else clocks
    require(c.family == "boolean" and 1 <= count <= length <= 128, "Invalid distinct-word family")
    integer(reads, "reading claim", positives + 1, length)
    integer(clocks, "clock claim", length + 1, length + count)
    masks = sorted(set(W.values()))
    values = {"cap": cap, **{f"h:{s}": h[s] for s in vertices}}
    seeds = {f"{name}:{i}": v >> i & 1 for name, v in values.items() for i in range(8)}
    # Sparse masks. A missing bit is the literal false wire. A present
    # bit has a fixed input so Rattle evaluates the local contribution.
    seeds.update({f"u:{m}:{j}": 1 for m in masks for j in range(count) if m >> j & 1})
    for w in sorted(c.table):
        seeds.update(_inputs(c, f"r{w}:", {w}))
    n = _Network(seeds)

    def bits(x, width=8):
        return [x >> j & 1 for j in range(width)]

    def read(key):
        return [n.wire[f"{key}:{j}"] for j in range(8)]

    fees = read("cap")
    ok = [n.inv(n.all(n.inv(z) for z in fees))]
    credit = {s: read(f"h:{s}") for s in vertices}
    sets = {m: tuple(n.wire.get(f"u:{m}:{j}", 0) for j in range(count)) for m in masks}
    for w in sorted(c.table):
        row = _truth(c, n, f"r{w}:")
        ok.extend(row[v] if high ^ (v == w) else n.inv(row[v]) for v, high in c.table.items())

    def count_bits(xs):
        # Balanced binary sums. Eight bits hold the count of up to 128
        # terms, and every subsequent local addition checks its carry.
        xs = [x for x in xs if x != 0]
        if not xs:
            return bits(0)
        layer = [[x] for x in xs]
        while len(layer) > 1:
            nxt = []
            for a, b in zip(layer[::2], layer[1::2]):
                carry = 0
                out = []
                for i, x in enumerate(a):
                    y = b[i] if i < len(b) else 0
                    if y == 0:
                        out.append(n.xor(x, carry))
                        carry = n.land(x, carry)
                    elif carry == 0:
                        out.append(n.xor(x, y))
                        carry = n.land(x, y)
                    else:
                        xy = n.xor(x, y)
                        out.append(n.xor(xy, carry))
                        carry = n.nand(n.nand(x, y), n.nand(xy, carry))
                nxt.append(out + [carry])
            if len(layer) % 2:
                nxt.append(layer[-1])
            layer = nxt
        return layer[0] + [0] * (8 - len(layer[0]))

    for s in vertices:
        ok.append(n.inv(less(n, fees, credit[s])))
    start = c.start // 2
    ok.append(n.inv(less(n, credit[start], count_bits(sets[W[start]]))))
    # Compute reserve differences once per pair of distinct masks.
    # Equal bit wires cannot contribute to destination minus source.
    stored = {}
    for s, w, hit, t, _ in c.moves:
        a, b = W[s], W[t]
        if (a, b) not in stored:
            stored[a, b] = count_bits(
                n.land(v, n.inv(u)) if v and u != v else 0
                for u, v in zip(sets[a], sets[b], strict=True)
            )
        paid = _add(n, credit[s], stored[a, b], checks=ok)
        if not hit:
            j = index[w]
            new = n.land(n.inv(sets[a][j]), n.inv(sets[b][j]))
            paid = _add(n, paid, [new] + [0] * 7, checks=ok)
        ok.append(n.inv(less(n, credit[t], paid)))
    # The same local ledger applies to every quiet prefix (read prices) and to
    # every segment (reset prices). The terms for positives cancel on both sides.
    # Each product is at most 128 * 127. Keep the two thresholds
    # independent so callers can test the two claims separately.
    for groups in (reads - positives, clocks - length):
        threshold = bits(0, 15)
        for _ in range(groups - 1):
            threshold = _add(n, threshold, fees + [0] * 7, checks=ok)
        ok.append(less(n, threshold, bits(count, 15)))
    return n.problem(f"Distinct-word proof for {reads} reads and {clocks} clocks", n.inv(n.all(ok)))


def clock_bound(c, prices, h, weight, raw, lower, rows=None, *, scale=1):
    """Check every local credit inequality and the total with seeded, unsigned adders."""
    integer(scale, "clock scale", 1, 128)
    require(scale == 1 or (weight in (0, 1) and rows == []), "Invalid scaled clock proof")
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
        sum(prices)
        + max(h)
        + scale * lower
        + max(raised.values(), default=0)
        + (raw + 1) * weight
        + scale
        + 1
    ).bit_length()
    n = _Network({f"{k}:{j}": (v >> j) & 1 for k, v in values.items() for j in range(width)})

    def bits(v):
        return [(v >> j) & 1 for j in range(width)]

    def read(k):
        return [n.wire[f"{k}:{j}"] for j in range(width)]

    def add(a, b):
        return _add(n, a, b)

    costs = [read(f"fee:{j}") for j in range(len(prices))]
    credit = {v: read(f"credit:{v}") for v in c.nodes}
    ok = []
    # A single transition can charge far fewer words than the full bill.
    # Use a short adder for its two sides. Check every discarded high bit
    # and carry in the question. Keep all old unit-price circuits identical.
    local = width
    if scale != 1:
        largest = max(sum(prices[i] for i in a.hits) for s in c.nodes for a in c.arcs[s])
        local = (max(h) + max(scale + weight, largest)).bit_length()
        for row in [read("weight"), *costs, *credit.values()]:
            ok.extend(n.inv(bit) for bit in row[local:])

    def step_add(x, y):
        return _add(n, x[:local], y[:local], checks=ok if scale != 1 else None)

    for s in c.nodes:
        available = step_add(credit[s], bits(scale))
        for a in c.arcs[s]:
            due = credit[a.target][:local]
            for i in a.hits:
                due = step_add(due, costs[i])
            budget = step_add(available, read("weight")) if a.raw else available
            ok.append(n.inv(less(n, budget, due)))
    # For unlisted vertices the remaining lower bound is max(0, due - available).
    # Its consistency follows by summing the local prices. For listed vertices
    # check both dominance and every outgoing edge, including cuts to the default.
    lifted = {key: read(f"lift:{i}") for i, key in enumerate(raised)}
    spare = [bits(0)]
    for _ in range(raw):
        spare.append(add(spare[-1], read("weight")))

    bills = {0: bits(0)}

    def bill(mask):
        # Share suffixes without one Python stack frame per obligation.
        pending = []
        while mask not in bills:
            pending.append(mask)
            mask &= mask - 1
        total = bills[mask]
        for mask in reversed(pending):
            total = bills[mask] = add(total, costs[(mask & -mask).bit_length() - 1])
        return total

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
        # A claim of L clocks (including the first reset) excludes at
        # most L-2 remaining steps. Use strict comparison before rounding.
        if scale == 1:
            ok.append(n.inv(less(n, add(one, bill(start[1])), add(allowance(start), bits(lower)))))
        elif lower >= 2:
            ok.append(less(n, add(allowance(start), bits(scale * (lower - 2))), bill(start[1])))
        else:
            ok.append(0)
    return n.problem(f"At least {lower} clocks including first clear", n.inv(n.all(ok)))


def claims(c, p, columns, steps, plan, budget=None):
    yield passes(c, steps, budget)
    if c.missing:
        yield from silence(c, p, columns)
        yield minimum_raw(c, len(plan["raw_cover"]))


def clock_question(c, plan, lower):
    return clock_bound(
        c,
        plan["prices"],
        plan["credit"],
        plan["weight"],
        max(len(plan["raw_cover"]), plan["allowance"] or 0),
        lower,
        plan["corrections"],
        scale=plan.get("scale", 1),
    )
