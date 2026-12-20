"""Exact cost against every fixed reporting delay.

A matched pair of complete histories can rule out a purchase for many
different delays. Its cut changes only when a probe first separates them
or when the common suffix runs out. A matched loop never runs out.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import product

from . import packing
from .causal import MAX_ARCS, MAX_PAIRS, direct
from .common import Limit
from .search import minimal_edges, weighted_cover
from .spec import require


def obstruction(p, parent, edges, ranks, seed):
    """One longest disagreement, or a stem and one lap after the target."""
    source, mark_edge, pair = seed
    path = []
    while parent[source] is not None:
        source, edge = parent[source]
        path.append(edge)
    path.reverse()
    mark = len(path)
    path.append(mark_edge)
    visited = {}
    while edges[pair] and pair not in visited:
        visited[pair] = len(path)
        # Missing ranks survive sink peeling. Follow another survivor.
        nxt = next(q for q in edges[pair] if ranks.get(q, 0) == max(0, ranks.get(pair, 0) - 1))
        path.append(edges[pair][nxt])
        pair = nxt
    if not p.moves[path[mark][0]][2]:
        path = [(j, i) for i, j in path]
    return {
        "bad": [x for x, y in path],
        "clear": [y for x, y in path],
        "mark": mark,
        "loop": visited.get(pair),
    }


def analyze(p, mask, budget):
    """Pair graph from reset. Rank one means no further matched sample.

    Reachability is computed before marking a disagreement. After the mark,
    future event bits need not agree. Peeling *all* sinks at once lets any
    seed use the same longest-suffix table, including seeds inside a cycle.
    """
    budget.remaining()
    if direct(p, (row[1] & mask for row in p.moves)) is not None:
        return 0, "direct", None
    groups = defaultdict(lambda: defaultdict(list))
    for i, (a, word, _, _, _) in enumerate(p.moves):
        groups[a][word & mask].append(i)
    parent = dict.fromkeys(product(p.initial, repeat=2))
    todo = deque(parent)
    seeds = {}
    edges = {}
    pred = defaultdict(list)
    arcs = 0
    while todo:
        budget.remaining()
        source = a, b = todo.popleft()
        edges[source] = out = {}
        for sym, xs in groups[a].items():
            ys = groups[b].get(sym, ())
            arcs += len(xs) * len(ys)
            if arcs > MAX_ARCS:
                raise Limit("Too many matched move pairs for the delay analysis")
            for x, y in product(xs, ys):
                left, right = p.moves[x], p.moves[y]
                target = left[3], right[3]
                if left[2] != right[2]:
                    seeds.setdefault(target, (source, (x, y), target))
                if target in out:
                    continue
                out[target] = x, y
                pred[target].append(source)
                if target not in parent:
                    parent[target] = source, (x, y)
                    todo.append(target)
    left = {a: len(out) for a, out in edges.items()}
    todo = deque(q for q in edges if not left[q])
    ranks = {}
    while todo:
        q = todo.popleft()
        ranks[q] = 1 + max((ranks[c] for c in edges[q]), default=0)
        for a in pred[q]:
            left[a] -= 1
            if not left[a]:
                todo.append(a)
    worst = max(seeds, key=lambda q: ranks.get(q, len(edges) + 1), default=None)
    delay = 0 if worst is None else ranks.get(worst)
    pair = obstruction(p, parent, edges, ranks, seeds[worst]) if worst is not None else None
    # A rank-zero row is only a pre-event obligation. Positive ranks
    # form a forward-closed domain, strictly decreasing on matched moves.
    table = None
    if delay is not None:
        table = [
            [a, b, r if r <= delay else 0] for (a, b), r in sorted((q, ranks.get(q, 0)) for q in edges)
        ]
    return delay, table, pair


@dataclass
class Cut:
    """At delay d, buy a group first distinguishing the pair by mark+d."""

    row: dict
    expires: int | None
    first: dict[int, int]

    @classmethod
    def read(cls, p, row):
        mark = row["mark"]
        first = {}
        for i, (x, y) in enumerate(zip(row["bad"], row["clear"], strict=True)):
            changed = p.moves[x][1] ^ p.moves[y][1]
            require(not changed & p.free, "Free observations disagree in a delay witness")
            if changed:
                for j, mask in enumerate(p.groups):
                    if mask & changed:
                        first.setdefault(j, max(0, i - mark))
        expires = len(row["bad"]) - mark if row["loop"] is None else None
        return cls(row, expires, first)

    def edge(self, delay):
        if self.expires is not None and (delay is None or delay >= self.expires):
            return None
        return sum(1 << j for j, t in self.first.items() if delay is None or t <= delay)


def cheaper_at(cuts, start, price, solve):
    """Binary search actual changes in the relaxed lower bound, skipping gaps."""
    if price == 0:
        return None
    times = sorted(
        {d for cut in cuts for d in (*cut.first.values(), cut.expires) if d is not None and d > start}
    )
    lo, hi = 0, len(times)
    while lo < hi:
        mid = (lo + hi) // 2
        _, cost = solve(times[mid])
        if cost is not None and (price is None or cost < price):
            hi = mid
        else:
            lo = mid + 1
    return times[lo] if lo < len(times) else None


def lower(cuts, prices, end, cost):
    """Retain only evidence used at the least restrictive end of an interval."""
    by_edge = {edge: i for i, cut in enumerate(cuts) if (edge := cut.edge(end)) is not None}
    if cost is None:
        return [by_edge[0]], None
    if cost == 0:
        return [], None
    edges = minimal_edges(by_edge)
    pairs = [by_edge[e] for e in edges]
    rows = [[j for j in range(len(prices)) if e >> j & 1] for e in edges]
    charges = packing.suggest(prices, rows, cost)
    if charges:
        pairs = [pairs[j] for j, _ in charges]
        charges = [[i, amount] for i, (_, amount) in enumerate(charges)]
    return pairs, charges


def discover(p, budget, *, stats=None):
    """CEGAR over all nonnegative delays. Neither search nor jumps are trusted."""
    cuts = []
    bands = []
    products = covers = 0
    costs = []

    def solve(delay):
        nonlocal covers
        budget.remaining()
        covers += 1
        edges = [e for cut in cuts if (e := cut.edge(delay)) is not None]
        plan = weighted_cover(edges, p.costs, budget)
        return plan, None if plan is None else sum(p.costs[j] for j in plan)

    delay = 0
    while delay is not None:
        selected, price = solve(delay)
        table = None
        # The preceding purchase still works. If it ties the relaxed
        # lower bound, a fresh product cannot improve the answer.
        if not bands or costs[-1] != price:
            if selected is not None:
                products += 1
                bound, table, witness = analyze(p, p.mask(selected), budget)
                if bound is None or bound > delay:
                    if len(cuts) >= MAX_PAIRS:
                        raise Limit("Too many independent conflicts on the delay frontier")
                    cuts.append(Cut.read(p, witness))
                    continue
            bands.append({"start": delay, "selected": selected, "ranks": table})
            costs.append(price)
        delay = cheaper_at(cuts, delay, price, solve)

    used = {}
    for i, band in enumerate(bands):
        end = bands[i + 1]["start"] - 1 if i + 1 < len(bands) else None
        refs, charges = lower(cuts, p.costs, end, costs[i])
        band["pairs"] = [used.setdefault(k, len(used)) for k in refs]
        band["charges"] = charges
    if stats is not None:
        stats.update(products=products, covers=covers, learned=len(cuts))
    return {"witnesses": [cuts[k].row for k in used], "bands": bands}
