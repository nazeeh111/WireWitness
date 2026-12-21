"""Independent replay of the upper and lower ends of each delay interval."""

from __future__ import annotations

from collections import defaultdict
from itertools import pairwise, product

from . import horizon_witness as witness
from .causal import MAX_ARCS, MAX_PAIRS
from .common import Limit
from .obligations import Network, indices
from .spec import integer, require


def less(n, xs, ys):
    """Unsigned strict order, little-endian."""
    lt = 0
    for x, y in zip(xs, ys, strict=True):
        lt = n.nand(n.nand(n.inv(x), y), n.nand(n.inv(n.xor(x, y)), lt))
    return lt


def extent_claim(p, last):
    """Check the exact maximum duration using local successor constraints.

    With N reachable states any path of length N contains a cycle. Use N
    as infinity. A state labelled infinity needs an infinite successor.
    At a finite state every edge must decrease the label and some edge
    must attain the bound unless it is zero.
    """
    size = len(p.states)
    limit = size if last is None else integer(last, "last legal sample", 0, size - 2) + 1
    successors = [sorted({p.moves[j][3] for j in p.out[i]}) for i in range(size)]
    heights = [0] * size
    for _ in range(size):
        heights = [max((1 + heights[j] for j in row), default=0) for row in successors]

    width = size.bit_length()
    seeds = {f"length:{i}:{k}": h >> k & 1 for i, h in enumerate(heights) for k in range(width)}
    n = Network(seeds)
    bits = [[n.wire[f"length:{i}:{k}"] for k in range(width)] for i in range(size)]
    infinite = [n.matches(xs[::-1], size) for xs in bits]
    top = [(limit >> k) & 1 for k in range(width)]
    checks = [n.inv(less(n, top, xs)) for xs in bits]
    checks.append(n.inv(n.all(n.inv(n.matches(bits[q][::-1], limit)) for q in p.initial)))
    for i, (xs, row) in enumerate(zip(bits, successors, strict=True)):
        if not row:
            checks.append(n.matches(xs[::-1], 0))
            continue
        checks.extend(n.nand(n.inv(infinite[i]), n.inv(less(n, bits[j], xs))) for j in row)
        # A single maximizing child suffices, even when the bound is infinite.
        best = max(row, key=heights.__getitem__)
        checks.append(n.nand(infinite[i], n.inv(infinite[best])))
        carry = 1
        for x, y in zip(xs, bits[best], strict=True):
            checks.append(n.nand(n.inv(infinite[i]), n.xor(x, n.xor(y, carry))))
            carry = n.land(y, carry)
    return n.problem("Nonempty windows and exact legal duration", n.inv(n.all(checks)))


def rank_rows(p, rows, delay):
    count = len(p.states)
    require(isinstance(rows, list) and 0 < len(rows) <= count**2, "Missing or oversized rank table")
    last = ()
    ranks = {}
    for row in rows:
        require(isinstance(row, list) and len(row) == 3, "Malformed product row")
        a, b = (integer(s, "control state", 0, count - 1) for s in row[:2])
        require((a, b) > last, "Duplicate or out-of-order product pair")
        last = a, b
        ranks[last] = integer(row[2], "ambiguity rank", 0, delay)
    return ranks


def rank_claim(p, selected, delay, rows, budget, *, lookback=None):
    """Compile local induction to NAND. No product reachability or peeling.

    The sorted partition saves all pairs from unequal classes. Its members
    must have identical readings and adjacent classes must be strictly
    ordered. Check these facts in the same query as reset, closure and rank
    decrease. Membership, ranks, readings and events are fixed input bits.
    """
    direct = rows == "direct"
    past = {}
    if not direct and lookback is not None:
        require(
            isinstance(rows, dict) and set(rows) == {"past", "future"}, "Invalid two-sided certificate"
        )
        cap = len(p.states) ** 2 if lookback == "finite" else lookback
        if rows["past"] != []:
            past = rank_rows(p, rows["past"], min(cap, len(p.states) ** 2))
            require(all(past.values()), "Past ranks must be positive")
        ranks = rank_rows(p, rows["future"], delay)
        require(
            past.keys().isdisjoint(ranks) and len(past) + len(ranks) == len(p.states) ** 2,
            "Two-sided ranks must partition all state pairs",
        )
    else:
        ranks = {} if direct else rank_rows(p, rows, delay)
    depth = witness.history_depth(rows)
    span = depth.bit_length()
    mask = p.mask(selected)
    chosen = [k for k in range(len(p.ports)) if mask >> k & 1]
    width = delay.bit_length()
    seeds = {}
    classes = defaultdict(list)
    for i, (_, word, event, _, _) in enumerate(p.moves):
        classes[word & mask].append(i)
        seeds[f"event:{i}"] = event
        for k in chosen:
            seeds[f"read:{i}:{k}"] = word >> k & 1
    for (a, b), rank in ranks.items():
        seeds[f"in:{a}:{b}"] = 1
        for k in range(width):
            seeds[f"rank:{a}:{b}:{k}"] = rank >> k & 1

    for (a, b), rank in past.items():
        for k in range(span):
            seeds[f"past:{a}:{b}:{k}"] = rank >> k & 1
    n = Network(seeds)
    conditions = []

    def check_size():
        budget.remaining()
        if len(n.gates) > 800_000:
            raise Limit("Delay induction exceeds the native question budget")

    def equal(xs, ys):
        return n.all(n.inv(n.xor(x, y)) for x, y in zip(xs, ys, strict=True))

    def read(i):
        return [n.wire[f"read:{i}:{k}"] for k in chosen]

    previous = None
    outgoing = defaultdict(lambda: defaultdict(list))
    for word in sorted(classes):
        moves = classes[word]
        head = read(moves[0])
        if previous is not None:
            conditions.append(less(n, previous, head))
        previous = head
        conditions.extend(equal(head, read(i)) for i in moves[1:])
        if direct:
            first = n.wire[f"event:{moves[0]}"]
            conditions.extend(n.inv(n.xor(first, n.wire[f"event:{i}"])) for i in moves[1:])
        for i in moves:
            outgoing[p.moves[i][0]][word].append(i)
        check_size()

    if direct:
        return n.problem("Each current observation fixes the event", n.inv(n.all(conditions)))

    bound = [(delay >> k) & 1 for k in range(width)]
    bits, positive = {}, {}
    for a, b in ranks:
        bits[a, b] = xs = [n.wire[f"rank:{a}:{b}:{k}"] for k in range(width)]
        positive[a, b] = n.inv(n.all(map(n.inv, xs)))
        conditions.append(n.inv(less(n, bound, xs)))

    def present(a, b):
        return n.wire.get(f"in:{a}:{b}", 0)

    # In a fixed window the start states may be independently reachable.
    # The complement of the forward region cannot have depth matched
    # predecessors, because each backwards step strictly decreases a
    # positive label. Closure prevents entry from the forward region.
    earlier = {}
    if lookback is None:
        conditions.extend(present(a, b) for a, b in product(p.initial, repeat=2))
    else:
        limit = [(depth >> k) & 1 for k in range(span)]
        for a, b in past:
            earlier[a, b] = xs = [n.wire[f"past:{a}:{b}:{k}"] for k in range(span)]
            conditions.extend([n.inv(n.all(map(n.inv, xs))), n.inv(less(n, limit, xs))])
    arcs = 0
    for src in (*ranks, *past):
        a, b = src
        for word, xs in outgoing[a].items():
            ys = outgoing[b].get(word, ())
            arcs += len(xs) * len(ys)
            if arcs > MAX_ARCS:
                raise Limit("Delay induction exceeds the matched move budget")
            for x, y in product(xs, ys):
                dst = p.moves[x][3], p.moves[y][3]
                if src in past:
                    if dst in past:
                        conditions.append(less(n, earlier[src], earlier[dst]))
                    continue
                conditions.append(present(*dst))
                conflict = n.xor(n.wire[f"event:{x}"], n.wire[f"event:{y}"])
                if dst in ranks:
                    conditions.append(n.nand(conflict, n.inv(positive[dst])))
                    if width:
                        fall = n.land(positive[dst], less(n, bits[dst], bits[src]))
                        conditions.append(n.nand(positive[src], n.inv(fall)))
                if len(conditions) > 1_000_000:
                    raise Limit("Too many delay induction conditions")
            check_size()
    root = n.inv(n.all(conditions))
    check_size()
    if lookback is not None:
        return n.problem(f"Sufficient past of {depth} samples and delay {delay}", root)
    return n.problem(f"Reset closure and decreasing ambiguity ranks at delay {delay}", root)


def verify(p, record, budget, *, lookback=None, last=None):
    terminal = lookback == "finite" and last is not None
    require(
        isinstance(record, dict) and set(record) == {"witnesses", "bands"},
        "Invalid delay certificate",
    )
    rows, bands = record["witnesses"], record["bands"]
    require(isinstance(rows, list) and len(rows) <= MAX_PAIRS, "Invalid witness count")
    for row in rows:
        witness.validate(p, row, lookback=0 if lookback == "finite" else lookback)
    require(
        isinstance(bands, list) and 1 <= len(bands) <= 1 + len(p.states) ** 2,
        "Invalid number of delay intervals",
    )
    for band in bands:
        require(
            isinstance(band, dict)
            and set(band) - {"shorter"} == {"start", "ranks", "selected", "pairs", "charges"},
            "Malformed delay interval",
        )
        integer(band["start"], "first delay", 0, len(p.states) ** 2)
    starts = [b["start"] for b in bands]
    require(
        starts[0] == 0 and all(a < b for a, b in pairwise(starts)),
        "Delay intervals must start at zero and increase",
    )
    if terminal:
        require(
            starts == list(range(last + 1)), "Every eligible deadline needs its own terminal proof"
        )
    used = set()
    costs = []
    depths = []
    problems = [extent_claim(p, last)] if lookback is not None else []

    def check_price(data, end, history, cost):
        refs = data["pairs"]
        require(isinstance(refs, list) and len(refs) <= len(rows), "Invalid delay witness list")
        for j in refs:
            integer(j, "delay witness", 0, len(rows) - 1)
        require(len(set(refs)) == len(refs), "Repeated witness in one delay interval")
        used.update(refs)
        pairs = [witness.truncate(p, rows[j], end, history=history) for j in refs]
        problems.extend(witness.price_claims(p, pairs, end, cost, data["charges"], lookback=history))

    for i, band in enumerate(bands):
        budget.remaining()
        start = starts[i]
        end = starts[i + 1] - 1 if i + 1 < len(starts) else None
        history = lookback
        if terminal:
            end = start
            history = last - start
        selected = band["selected"]
        depth = 0
        if selected is None:
            require((terminal or i == 0) and band["ranks"] is None, "Invalid hidden interval")
            cost = None
        else:
            indices(selected, p.w)
            cost = sum(p.costs[j] for j in selected)
            problems.append(rank_claim(p, selected, start, band["ranks"], budget, lookback=history))
            depth = witness.history_depth(band["ranks"])
            if not terminal and costs and costs[-1] is not None:
                require(
                    cost < costs[-1]
                    or (lookback == "finite" and cost == costs[-1] and depth < depths[-1]),
                    "Prices or minimum histories must decrease",
                )
        check_price(band, end, history, cost)
        if lookback == "finite" and depth:
            # For the same (or lower) price even one fewer preceding
            # sample must be impossible. Price optimality alone is weaker.
            short = band.get("shorter")
            require(
                isinstance(short, dict)
                and set(short) == {"hidden", "pairs", "charges"}
                and type(short["hidden"]) is bool,
                "Missing or invalid minimum-history proof",
            )
            check_price(short, end, depth - 1, None if short["hidden"] else cost + 1)
        else:
            require("shorter" not in band, "Unexpected shorter-history proof")
        costs.append(cost)
        depths.append(depth)
    require(len(used) == len(rows), "Unused delay witness")
    return costs, problems
