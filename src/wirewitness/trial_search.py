"""Untrusted conformance planner. Only proposes walks and local prices."""

from __future__ import annotations

import re
from collections import deque
from heapq import heappop, heappush

from .common import Limit, execute, tool
from .spec import integer, require
from .trial_model import MAX_CLOCKS


def _plus(xs):
    xs = list(xs)
    return "(+ " + " ".join(xs) + ")" if len(xs) > 1 else xs[0] if xs else "0"


def _solve(names, conditions, score, budget):
    # All symbols are local indices. No project text enters the SMT script.
    script = ["(set-logic QF_LIA)"]
    for name in names:
        script.extend((f"(declare-const {name} Int)", f"(assert (>= {name} 0))"))
    script.extend(f"(assert {c})" for c in conditions)
    script.extend((score, "(check-sat)", "(get-value (" + " ".join(names) + "))"))
    result = execute(
        [tool("z3"), "-in", "-smt2"],
        data=("\n".join(script) + "\n").encode(),
        timeout=budget.call(),
    )
    if not result.startswith("sat\n"):
        raise Limit("No proposal for the drive certificate")
    found = {k: int(val) for k, val in re.findall(r"\(([a-z][0-9]+)\s+(\d+)\)", result)}
    require(found.keys() == set(names), "Missing solver variables")
    return found


def choose_raw(c, budget):
    if len(c.raw_words) == sum(len(c.goals[i]) for i in c.missing):
        return {c.goals[i][0] for i in c.missing}
    names = {w: f"b{i}" for i, w in enumerate(sorted(c.raw_words))}
    terms = [_plus(names[w] for w in c.goals[i]) for i in c.missing]
    answer = _solve(
        list(names.values()),
        [f"(>= {t} 1)" for t in terms],
        f"(minimize {_plus(names.values())})",
        budget,
    )
    return {w for w, k in names.items() if answer[k]}


def prices(c, budget, raw):
    p = [f"p{i}" for i in range(c.required)]
    h = {s: f"h{s}" for s in c.nodes}
    inequalities = []
    for s in c.nodes:
        for a in c.arcs[s]:
            fee = _plus([h[a.target]] + [p[i] for i in a.hits])
            allowance = "z0" if a.raw else "0"
            inequalities.append(f"(<= {fee} (+ 1 {h[s]} {allowance}))")
    result = _solve(
        p + list(h.values()) + ["z0"],
        inequalities,
        f"(maximize (- {_plus(p)} {h[c.start]} (* z0 {raw})))\n(minimize z0)",
        budget,
    )
    return [result[k] for k in p], [result[h[s]] for s in c.nodes], result["z0"]


def _simple(c, raw):
    # Reach every required group by a shortest prefix from reset. Samples
    # on one prefix can discharge several groups. This needs no product search.
    q = deque([c.start])
    prev = {c.start: None}
    found = {}
    while q:
        s = q.popleft()
        for a in c.arcs[s]:
            if a.raw and c.moves[a.move][1] not in raw:
                continue
            for i in a.hits:
                found.setdefault(i, a)
            if a.target not in prev:
                prev[a.target] = a
                q.append(a.target)
    require(len(found) == c.required, "Raw reads do not cover all hidden alarm errors")
    covered = set()
    path = []
    for i, a in reversed(list(found.items())):
        if i in covered:
            continue
        leg = []
        while a:
            covered.update(a.hits)
            leg.append([a.move, int(a.raw)])
            a = prev[a.source]
        path.append([-1, 0])
        path.extend(reversed(leg))
    return path


def _exceptions(c, p, credit, weight, cap, dist, length):
    # A* has settled every prefix whose best possible completion is
    # strictly shorter than the returned drive. Only these vertices need
    # stronger values. Omit the refinement if its local checks grow large.
    rows = []
    edges = 0
    for (s, todo, spent), used in dist.items():
        due = sum(price for j, price in enumerate(p) if todo >> j & 1)
        estimate = max(0, due - credit[s] - weight * (cap - spent))
        if used + estimate < length:
            rows.append([s, todo, spent, length - used])
            edges += len(c.arcs[s])
            if len(rows) > 512 or edges > 2048:
                return []
    return sorted(rows)


def drive(c, p, h, weight, raw_limit, budget, limit, *, tight=False):
    # The same price bound applies at every partial walk. Deduct remaining
    # state credit, and charge only a previously untested goal on each step.
    if not limit:
        return None, 0, []
    credit = dict(zip(c.nodes, h, strict=True))
    source = (c.start, (1 << len(p)) - 1, 0)
    dist = {source: 1}
    parent = {source: (None, [-1, 0])}
    queue = [(1 + sum(p) - credit[c.start] - weight * raw_limit, len(p), 1, source, sum(p))]
    out = {s: [(a, sum(1 << i for i in a.hits)) for a in c.arcs[s]] for s in c.nodes}
    goal_mask = (1 << len(c.goals)) - 1
    expanded = 0
    while queue:
        _, _, length, x, charge = heappop(queue)
        if dist[x] != length:
            continue
        v, todo, spent = x
        expanded += 1
        if expanded % 128 == 0:
            budget.remaining()
        if not todo:
            steps = []
            while x is not None:
                x, j = parent[x]
                steps.append(j)
            rows = (
                _exceptions(c, p, credit, weight, raw_limit, dist, len(steps))
                if len(steps) > 1 + sum(p) - credit[c.start] - weight * raw_limit
                else []
            )
            return steps[::-1], expanded, rows
        for a, hit in out[v]:
            if a.raw and spent == raw_limit:
                continue
            if tight and not (todo & hit & goal_mask):
                continue
            remaining = todo & ~hit
            step = a.target, remaining, spent + a.raw
            if length + 1 >= dist.get(step, MAX_CLOCKS + 1):
                continue
            if len(dist) >= limit:
                return None, expanded, []
            dist[step] = length + 1
            parent[step] = x, [a.move, int(a.raw)]
            left = charge - sum(p[i] for i in a.hits if todo >> i & 1)
            estimate = length + 1 + max(0, left - credit[a.target] - weight * (raw_limit - step[2]))
            heappush(queue, (estimate, remaining.bit_count(), length + 1, step, left))
    return None, expanded, []


def plan(c, budget, limit=100000, allowance=None, *, unit_first=True):
    integer(limit, "drive search limit", 0, 500000)
    raw = choose_raw(c, budget)
    requested = 0 if allowance is None else integer(allowance, "raw allowance", 0, 256)
    cap = max(len(raw), requested)
    path, expanded = None, 0
    # With pairwise disjoint disagreement groups an edge can cover at most
    # one. A drive attaining 1 + |groups| must cover a fresh group on every
    # ordinary edge, with no later resets. Try just these walks briefly.
    # The certificate is the same local price argument with unit fees.
    if unit_first and limit and sum(map(len, c.goals)) == len({w for g in c.goals for w in g}):
        p = [1] * len(c.goals) + [0] * (c.required - len(c.goals))
        h, weight = [0] * len(c.nodes), 0
        path, expanded, rows = drive(c, p, h, weight, cap, budget, min(limit, 512), tight=True)
    if path is None:
        p, h, weight = prices(c, budget, cap)
        c.clocks(p, h, weight, cap)
        path, effort, rows = drive(c, p, h, weight, cap, budget, limit)
        expanded += effort
    if path is None:
        path = _simple(c, raw)
    if len(path) > MAX_CLOCKS:
        raise Limit("Test exceeds the drive length limit")
    return {
        "prices": p,
        "credit": h,
        "weight": weight,
        "path": path,
        "raw_cover": sorted(raw),
        "corrections": rows,
        "allowance": allowance,
    }, expanded
