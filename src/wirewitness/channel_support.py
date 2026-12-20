"""Minimum sender inputs at a fixed channel width.

Discovery contracts equal projections and recolors. A failed coloring
yields groups of words that cannot all remain merged. Replay checks the
group graph and the final cover bound in Rattle, without either search.
"""

from __future__ import annotations

from itertools import combinations

from . import channel_graph as cg
from .common import Limit
from .logic import Graph
from .search import minimal_edges, weighted_cover
from .spec import integer, require

MAX_CUTS = 256


def _quotient(graph, groups):
    owner = {x: i for i, group in enumerate(groups) for x in group}
    out = {i: set() for i in range(len(groups))}
    for x, i in owner.items():
        out[i].update(owner[y] for y in graph[x] if y in owner)
        require(i not in out[i], "Internal conflict in sender group")
    return out


def _mask(groups):
    # A support missing this union is constant on every group.
    mask = 0
    for group in groups:
        for x in group[1:]:
            mask |= x ^ group[0]
    return mask


def _binary(graph):
    """Return a two-coloring or a simple odd cycle in path order."""
    paths, palette = {}, {}
    for root in graph:
        if root in paths:
            continue
        paths[root], palette[root] = [root], 0
        queue = [root]
        for x in queue:
            for y in sorted(graph[x]):
                if y not in paths:
                    paths[y], palette[y] = paths[x] + [y], 1 - palette[x]
                    queue.append(y)
                elif palette[x] == palette[y]:
                    a, b = paths[x], paths[y]
                    # Same-parity neighbors of a BFS tree have equal depth.
                    i = next(i for i in range(len(a)) if a[i] != b[i])
                    return None, a[i - 1 :] + b[: i - 1 : -1], 2
    return palette, [], 0


def _trial(graph, width, budget):
    if width == 1:
        return _binary(graph)
    capacity = 1 << width
    anchors = cg.clique(graph)
    palette = cg.color(graph, anchors, capacity, budget)
    if palette is not None:
        return palette, [], 0
    if len(anchors) > capacity:
        return None, anchors[: capacity + 1], capacity
    # Keep a vertex-minimal obstruction. A rejected deletion stays rejected.
    for v in sorted(graph, key=lambda x: (len(graph[x]), x)):
        budget.remaining()
        sub = {x: adj - {v} for x, adj in graph.items() if x != v}
        clique = cg.clique(sub)
        if len(clique) > capacity:
            return None, clique[: capacity + 1], capacity
        if cg.color(sub, clique, capacity, budget) is None:
            graph, anchors = sub, clique
    return None, anchors + sorted(set(graph) - set(anchors)), len(anchors)


def _lift(graph, groups, core):
    """Keep one real edge per quotient edge, discarding unrelated equalities."""
    words = [set() for _ in core]
    for i, j in combinations(range(len(core)), 2):
        a, b = groups[core[i]], groups[core[j]]
        pair = next(((x, y) for x in a for y in b if y in graph[x]), None)
        if pair:
            words[i].add(pair[0])
            words[j].add(pair[1])
    return [sorted(xs) for xs in words]


def solve(record, budget):
    """Return a fresh channel record, replacing the width-only code if needed."""
    width = record["width"]
    require(width is not None, "A hidden channel has no sender support")
    n = len(record["sender"])
    graph, witnesses = cg.conflicts(record["rows"])
    clauses = list(cg.raw_edges(witnesses))  # Every projected loop must be split.
    cuts = []
    while True:
        budget.remaining()
        selected = weighted_cover(clauses, [1] * n, budget)
        require(selected is not None, "Unavoidable sender conflict")
        mask = sum(1 << i for i in selected)
        buckets = {}
        for x in sorted(graph):
            buckets.setdefault(x & mask, []).append(x)
        groups = list(buckets.values())
        palette, core, fixed = _trial(_quotient(graph, groups), width, budget)
        budget.remaining()
        if palette is not None:
            codes = {x: palette[i] for i, group in enumerate(groups) for x in group}
            pins = sorted(n - i - 1 for i in selected)
            return {
                **record,
                "encoder": [[x, codes[x]] for x in sorted(graph)],
                "decoder": cg.decoder(record["rows"], codes),
                "support": {"pins": pins, "cuts": cuts if len(pins) > len(record["raw"]) else []},
            }
        if len(cuts) >= MAX_CUTS:
            raise Limit("Too many sender obstructions. No support verdict.")
        lifted = _lift(graph, groups, core)
        clause = _mask(lifted)
        require(clause and not clause & mask, "Invalid sender obstruction")
        clauses.append(clause)
        cuts.append({"groups": lifted, "fixed": fixed})


def projected_encoder(record, *, packed=True):
    """Care table for projected input pins, or for a masked full-width RTL port."""
    pins = record["support"]["pins"]
    n = len(record["sender"])
    mask = sum(1 << (n - i - 1) for i in pins)
    table = {}
    for x, code in record["encoder"]:
        key = cg.project(x, n, pins) if packed else x & mask
        require(table.setdefault(key, code) == code, "Code depends on unselected sender inputs")
    return [[x, table[x]] for x in sorted(table)]


def check(record):
    """Rebuild channel bounds and optional support questions after Relation.bind."""
    rows, n, width = record["rows"], len(record["sender"]), record["width"]
    problems = cg.check(rows, n, record)
    if "support" not in record:
        return problems
    support = record["support"]
    if width is None:
        require(support is None, "Unexpected sender support for a hidden channel")
        return problems
    require(
        isinstance(support, dict) and set(support) == {"pins", "cuts"},
        "Invalid sender support",
    )
    pins, cuts = support["pins"], support["cuts"]
    require(
        isinstance(pins, list)
        and len(record["raw"]) <= len(pins) <= n
        and all(type(i) is int and 0 <= i < n for i in pins)
        and pins == sorted(set(pins)),
        "Invalid sender pins",
    )
    projected_encoder(record)  # cg.check already checked the lifted decoder on every row.
    require(isinstance(cuts, list) and len(cuts) <= MAX_CUTS, "Invalid support cuts")
    if len(pins) == len(record["raw"]):
        require(not cuts, "Unnecessary sender cuts")
        return problems  # Sending those pins raw also works. Reuse the certified raw bound.
    graph, witnesses = cg.conflicts(rows)
    clauses = list(cg.raw_edges(witnesses))
    work = 0
    for j, cut in enumerate(cuts):
        require(isinstance(cut, dict) and set(cut) == {"groups", "fixed"}, "Invalid sender cut")
        groups = cut["groups"]
        require(isinstance(groups, list) and 1 <= len(groups) <= len(graph), "Invalid groups")
        seen = set()
        for group in groups:
            require(
                isinstance(group, list)
                and 1 <= len(group) <= len(graph) - len(seen)
                and all(type(x) is int and x in graph and x not in seen for x in group)
                and group == sorted(set(group)),
                "Invalid sender group",
            )
            seen.update(group)
        h = _quotient(graph, groups)
        work += width * sum(map(len, h.values())) // 2
        if work > 100_000:
            raise Limit("Sender obstruction proofs exceed the work limit. No support verdict.")
        fixed = integer(cut["fixed"], "fixed colors", 1, min(len(h), 1 << width))
        anchors = list(range(fixed))
        require(all(y in h[x] for x, y in combinations(anchors, 2)), "Invalid support clique")
        problem = cg.exclude_narrow(h, anchors, width + 1)
        problem.label = f"Sender obstruction {j} admits no {width}-bit coloring"
        problems.append(problem)
        clauses.append(_mask(groups))
    g = Graph()
    picks = [g.var(f"local:{i}") for i in range(n)]
    hit = g.all(
        g.any(t for i, t in enumerate(picks) if mask >> i & 1) for mask in minimal_edges(clauses)
    )
    cheap = g.cheaper(picks, [1] * n, len(pins))
    problems.append(cg.question(g, g.land(hit, cheap), f"No sender support below {len(pins)} inputs"))
    return problems
