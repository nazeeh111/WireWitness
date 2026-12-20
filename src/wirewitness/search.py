"""Counterexample-guided instrumentation placement.

A failed experiment is also a global constraint. Every successful design
must buy at least one action separating that particular pair. The next
experiment is the cheapest cover of all constraints collected so far.
"""

from __future__ import annotations

from functools import lru_cache

from .common import Error, Limit
from .logic import Graph, bit
from .solver import Oracle
from .window import bits


def minimal_edges(edges):
    keep = []
    for edge in sorted(set(edges), key=lambda e: (e.bit_count(), e)):
        if not any(e & edge == e for e in keep):
            keep.append(edge)
    return tuple(keep)


def weighted_cover(edges, costs, budget):
    """Solve a positive-cost hypergraph via residual components and dominance.

    Each key is the set of edges still uncovered. Alternatives covering a
    subset of the edges at no better price cannot improve the objective.
    """
    edges = minimal_edges(edges)
    if not edges:
        return []
    if not edges[0]:
        return None
    incidence = [0] * len(costs)
    for j, e in enumerate(edges):
        for i in bits(e):
            incidence[i] |= 1 << j

    @lru_cache(maxsize=65536)
    def solve(rest):
        budget.branches += 1
        if budget.branches % 128 == 0:
            budget.remaining()
        if not rest:
            return 0, ()
        first = (rest & -rest).bit_length() - 1
        edge = edges[first]
        if edge & (edge - 1):
            # Separate disjoint populations before making a Cartesian product.
            component = 1 << first
            todo = component
            while todo:
                head = todo & -todo
                todo ^= head
                for i in bits(edges[head.bit_length() - 1]):
                    update = rest & incidence[i] & ~component
                    todo |= update
                    component |= update
            if component != rest:
                a, xs = solve(component)
                b, ys = solve(rest ^ component)
                return a + b, tuple(sorted(xs + ys))
        best = None
        covered = []
        for i in sorted(bits(edge), key=lambda j: (costs[j], j)):
            reach = incidence[i] & rest
            if any(reach & r == reach for r in covered):
                continue
            covered.append(reach)
            left = rest ^ reach
            if best and costs[i] + int(bool(left)) > best[0]:
                continue
            price, others = solve(left)
            pick = (price + costs[i], tuple(sorted((*others, i))))
            if best is None or (pick[0], len(pick[1]), pick[1]) < (best[0], len(best[1]), best[1]):
                best = pick
        return best

    return list(solve((1 << len(edges)) - 1)[1])


def lift(values, side):
    return {k[2:]: v for k, v in values.items() if k.startswith(side + "/")}


def prefer_wave(solver, base, preferences, sides, model):
    """Favor a familiar input sequence only after establishing feasibility."""
    if not preferences:
        return model
    choices = []
    for i, label in sorted(solver.graph.names.items(), key=lambda item: item[1]):
        for side in sides:
            if not label.startswith(side):
                continue
            name = label[len(side) :]
            if name in preferences:
                choices.append(i if preferences[name] else -i)
    constraints = list(base)

    def add(items):
        nonlocal model
        if items and solver.sat(constraints + items):
            constraints.extend(items)
            model = solver.model()
        elif len(items) > 1:
            add(items[: len(items) // 2])
            add(items[len(items) // 2 :])

    add(choices)
    return model


class Twin:
    """Two independent DUT executions. Only the bought observations agree."""

    def __init__(self, window, budget):
        self.window = window
        self.graph = g = Graph(2 * budget.max_nodes + 100000)
        roots = [window.legal, window.event] + [t.ref for t in window.all_taps]
        left = g.import_from(window.graph, roots, {}, "A/")
        right = g.import_from(window.graph, roots, {}, "B/")
        diffs = {t.key: g.xor(a, b) for t, a, b in zip(window.all_taps, left[2:], right[2:])}
        self.base = [
            left[0],
            right[0],
            left[1],
            -right[1],
            -g.any(diffs[t.key] for t in window.observed),
        ]
        self.same = [-g.any(diffs[t.key] for t in action.taps) for action in window.actions]

    def conflict(self, solver, selected, shrink=True):
        constraint = self.base + [self.same[i] for i in selected]
        if not solver.sat(constraint):
            return None

        def model():
            val = solver.model()
            full = self.graph.evaluate(val)
            cut = sum(1 << i for i, s in enumerate(self.same) if not bit(full, s))
            return val, cut

        val, cut = model()
        if shrink and cut:
            # Keep all previous equalities. The cut can only shrink.
            order = sorted(bits(cut), key=lambda j: (-self.window.actions[j].cost, j))

            def prune(indices):
                nonlocal val, cut
                mask = sum(1 << i for i in indices) & cut
                if not mask:
                    return
                equal = [s for j, s in enumerate(self.same) if (mask >> j & 1) or not (cut >> j & 1)]
                if solver.sat(self.base + equal):
                    val, cut = model()
                elif len(indices) > 1:
                    mid = len(indices) // 2
                    prune(indices[:mid])
                    prune(indices[mid:])

            if len(order) > 12:
                prune(order)
            else:
                for i in order:
                    prune([i])
        # Prefer an explanation with a small causal difference. Fix the
        # learned action mask first, so this cannot weaken a cost lower bound.
        if shrink:
            variables = sorted(
                lift(val, "A"), key=lambda k: (-1 if k.startswith("q:") else int(k.split(":")[1]), k)
            )
            if len(variables) <= 1024:
                by_name = {name: i for i, name in self.graph.names.items()}
                equality = [-self.graph.xor(by_name["A/" + k], by_name["B/" + k]) for k in variables]
                clause = self.base + [(-s if cut & (1 << j) else s) for j, s in enumerate(self.same)]

                # Force a long common prefix in blocks, then minimize each
                # remaining input difference. Failed preferences are harmless.
                def prefer(lo, hi):
                    nonlocal val
                    if lo >= hi:
                        return
                    if solver.sat(clause + equality[lo:hi]):
                        clause.extend(equality[lo:hi])
                        val = solver.model()
                    elif hi - lo > 1:
                        mid = (lo + hi) // 2
                        prefer(lo, mid)
                        prefer(mid, hi)

                prefer(0, len(variables))
                val = prefer_wave(solver, clause, self.window.preferences, ("A/", "B/"), val)
        return {
            "bad": lift(val, "A"),
            "clear": lift(val, "B"),
            "different": list(bits(cut)),
            "tested": list(selected),
        }


def sensitivities(w, samples, budget, width=256):
    """Batch independent one-bit perturbations of a legal class witness.

    A machine integer represents up to 'width' complete hardware runs. A
    bit flip is useful only when it changes class, preserves all required
    observations, and stays legal. Missed interactions remain for the SAT
    miter. Every retained collision gets the same native replay as a SAT pair.
    """
    g = w.graph
    probes = [k for k in g.cone([w.event]) if k in g.names]
    if len(probes) > 4096:
        return []
    records = {}
    for outcome in ("clear", "bad"):
        seed = samples[outcome]
        reference = g.evaluate(seed)
        for at in range(0, len(probes), width):
            budget.remaining()
            group = probes[at : at + width]
            flips = {k: 1 << j for j, k in enumerate(group)}
            full = (1 << len(group)) - 1
            values = [0, full]

            def read(k, values=values, full=full):
                return values[k] if k > 0 else full ^ values[-k]

            for i, op in enumerate(g.nodes[2:], 2):
                if isinstance(op, str):
                    value = (full if seed[op] else 0) ^ flips.get(i, 0)
                else:
                    value = read(op[0]) & read(op[1])
                values.append(value)

            def different(literal, reference=reference):
                return read(-literal if bit(reference, literal) else literal)

            eligible = read(w.legal) & different(w.event)
            for tap in w.observed:
                eligible &= ~different(tap.ref)
                if not eligible:
                    break
            if not eligible:
                continue
            changes = []
            for action in w.actions:
                differing = 0
                for tap in action.taps:
                    differing |= different(tap.ref)
                changes.append(differing)
            for j in bits(eligible):
                mask = sum(1 << i for i, change in enumerate(changes) if (change >> j) & 1)
                if mask not in records:
                    records[mask] = (outcome, g.names[group[j]])
                if not mask or len(records) >= 256:
                    break
            if 0 in records or len(records) >= 256:
                break
        if 0 in records or len(records) >= 256:
            break
    pairs = []
    for mask in minimal_edges(records):
        outcome, name = records[mask]
        base = samples[outcome]
        changed = {**base, name: not base[name]}
        bad, clear = (base, changed) if outcome == "bad" else (changed, base)
        pairs.append({"bad": bad, "clear": clear, "tested": [], "different": list(bits(mask))})
    return pairs


def find_plan(window, budget, *, shrink=True, cover=weighted_cover, seed_conflicts=True):
    from .reach import discover

    discover(window, budget)
    costs = [a.cost for a in window.actions]
    samples = {}
    with Oracle(window.graph, budget) as sat:
        for k, polarity in (("bad", 1), ("clear", -1)):
            if sat.sat([window.legal, polarity * window.event]):
                samples[k] = prefer_wave(
                    sat,
                    [window.legal, polarity * window.event],
                    window.preferences,
                    ("",),
                    sat.model(),
                )
    if not samples:
        raise Error("No legal window exists. Check the assumptions and reset polarity.")
    if len(samples) == 1:
        # A vacuous detector is rarely useful. Explicitly flag it, even when
        # the constant function is correct for every legal trace.
        return {
            "selected": [],
            "cost": 0,
            "pairs": [],
            "samples": samples,
            "constant": "bad" in samples,
        }
    pairs = sensitivities(window, samples, budget) if seed_conflicts and len(costs) >= 12 else []
    edges = [sum(1 << i for i in p["different"]) for p in pairs]
    if 0 in edges:
        return {"selected": None, "cost": None, "pairs": pairs, "samples": samples, "constant": None}
    selected = cover(edges, costs, budget) if edges else []
    twin = Twin(window, budget)
    with Oracle(twin.graph, budget) as sat:
        while True:
            budget.remaining()
            pair = twin.conflict(sat, selected, shrink=shrink)
            if pair is None:
                return {
                    "selected": selected,
                    "cost": sum(costs[i] for i in selected),
                    "pairs": pairs,
                    "samples": samples,
                    "constant": None,
                }
            pairs.append(pair)
            if not pair["different"]:
                return {
                    "selected": None,
                    "cost": None,
                    "pairs": pairs,
                    "samples": samples,
                    "constant": None,
                }
            edge = sum(1 << i for i in pair["different"])
            if any(e & edge == e for e in edges):
                raise Error("Oracle returned an inconsistent conflict. No result.")
            edges.append(edge)
            if len(edges) > 2048:
                raise Limit("More than 2,048 independent conflicts. Reduce the candidate set.")
            selected = cover(edges, costs, budget)
