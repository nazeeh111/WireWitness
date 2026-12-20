"""Independent replay of the upper and lower ends of each delay interval."""

from __future__ import annotations

from collections import defaultdict
from itertools import pairwise, product

from . import horizon_witness as witness
from .causal import MAX_ARCS, MAX_PAIRS
from .common import Limit
from .obligations import Network, indices
from .spec import integer, require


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


def rank_claim(p, selected, delay, rows, budget):
    """Compile local induction to NAND. No product reachability or peeling.

    The sorted partition saves all pairs from unequal classes. Its members
    must have identical readings and adjacent classes must be strictly
    ordered. Check these facts in the same query as reset, closure and rank
    decrease. Membership, ranks, readings and events are fixed input bits.
    """
    direct = rows == "direct"
    ranks = {} if direct else rank_rows(p, rows, delay)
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

    n = Network(seeds)
    conditions = []

    def check_size():
        budget.remaining()
        if len(n.gates) > 800_000:
            raise Limit("Delay induction exceeds the native question budget")

    def equal(xs, ys):
        return n.all(n.inv(n.xor(x, y)) for x, y in zip(xs, ys, strict=True))

    def less(xs, ys):
        lt = 0
        for x, y in zip(xs, ys, strict=True):
            lt = n.nand(n.nand(n.inv(x), y), n.nand(n.inv(n.xor(x, y)), lt))
        return lt

    def read(i):
        return [n.wire[f"read:{i}:{k}"] for k in chosen]

    previous = None
    outgoing = defaultdict(lambda: defaultdict(list))
    for word in sorted(classes):
        moves = classes[word]
        head = read(moves[0])
        if previous is not None:
            conditions.append(less(previous, head))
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
        conditions.append(n.inv(less(bound, xs)))

    def present(a, b):
        return n.wire.get(f"in:{a}:{b}", 0)

    conditions.extend(present(a, b) for a, b in product(p.initial, repeat=2))
    arcs = 0
    for src in ranks:
        a, b = src
        for word, xs in outgoing[a].items():
            ys = outgoing[b].get(word, ())
            arcs += len(xs) * len(ys)
            if arcs > MAX_ARCS:
                raise Limit("Delay induction exceeds the matched move budget")
            for x, y in product(xs, ys):
                dst = p.moves[x][3], p.moves[y][3]
                conditions.append(present(*dst))
                conflict = n.xor(n.wire[f"event:{x}"], n.wire[f"event:{y}"])
                if dst in ranks:
                    conditions.append(n.nand(conflict, n.inv(positive[dst])))
                    if width:
                        fall = n.land(positive[dst], less(bits[dst], bits[src]))
                        conditions.append(n.nand(positive[src], n.inv(fall)))
                if len(conditions) > 1_000_000:
                    raise Limit("Too many delay induction conditions")
            check_size()
    root = n.inv(n.all(conditions))
    check_size()
    return n.problem(f"Reset closure and decreasing ambiguity ranks at delay {delay}", root)


def verify(p, record, budget):
    require(
        isinstance(record, dict) and set(record) == {"witnesses", "bands"},
        "Invalid delay certificate",
    )
    rows, bands = record["witnesses"], record["bands"]
    require(isinstance(rows, list) and len(rows) <= MAX_PAIRS, "Invalid witness count")
    for row in rows:
        witness.validate(p, row)
    require(
        isinstance(bands, list) and 1 <= len(bands) <= 1 + len(p.states) ** 2,
        "Invalid number of delay intervals",
    )
    for band in bands:
        require(
            isinstance(band, dict) and set(band) == {"start", "ranks", "selected", "pairs", "charges"},
            "Malformed delay interval",
        )
        integer(band["start"], "first delay", 0, len(p.states) ** 2)
    starts = [b["start"] for b in bands]
    require(
        starts[0] == 0 and all(a < b for a, b in pairwise(starts)),
        "Delay intervals must start at zero and increase",
    )
    used = set()
    costs = []
    problems = []
    for i, band in enumerate(bands):
        budget.remaining()
        start = starts[i]
        end = starts[i + 1] - 1 if i + 1 < len(starts) else None
        refs = band["pairs"]
        require(isinstance(refs, list) and len(refs) <= len(rows), "Invalid delay witness list")
        for j in refs:
            integer(j, "delay witness", 0, len(rows) - 1)
        require(len(set(refs)) == len(refs), "Repeated witness in one delay interval")
        used.update(refs)
        pairs = [witness.truncate(p, rows[j], end) for j in refs]
        selected = band["selected"]
        if selected is None:
            require(i == 0 and band["ranks"] is None, "Only an initial interval can be hidden")
            cost = None
        else:
            indices(selected, p.w)
            cost = sum(p.costs[j] for j in selected)
            require(not costs or costs[-1] is None or cost < costs[-1], "Prices must decrease")
            problems.append(rank_claim(p, selected, start, band["ranks"], budget))
        problems.extend(witness.price_claims(p, pairs, end, cost, band["charges"]))
        costs.append(cost)
    require(len(used) == len(rows), "Unused delay witness")
    return costs, problems
