"""Untrusted small-cut discovery and a separate translator for local obligations.

A merge (u, v, S) asks to replace gate u by an earlier wire v. Neither a
functional hash nor a solver verdict licenses it. Both cones are opened down
to exactly the SAME free boundary S, then sent to the native proof machine.
If a primary input escapes that boundary, translation fails closed.
"""

from __future__ import annotations

from .common import Limit
from .spec import require


def suggest(problem, k=4, keep=18):
    """Propose aliases by local truth tables, ignoring unreachable words.

    The table is only a search key. It is neither stored nor trusted on
    replay. Bound both support size and the frontier count at each gate.
    """
    start = len(problem.seeds)
    if start < 5 or len(problem.gates) > 12000:
        return []
    parent = list(range(start))
    cuts = [[()] if i < 2 else [(i,)] for i in range(start)]
    defs = {}
    signatures = {}
    proof = []
    for i, (x, y) in enumerate(problem.gates, start):
        a, b = parent[x], parent[y]
        defs[i] = (a, b)
        combined = {tuple(sorted(set(l).union(r))) for l in cuts[a] for r in cuts[b]}
        choices = sorted((s for s in combined if len(s) <= k), key=lambda s: (len(s), s))[:keep]
        found = None
        keys = []
        for boundary in choices:
            mask = (1 << (1 << len(boundary))) - 1
            vals = {0: 0, 1: mask}
            for j, v in enumerate(boundary):
                vals[v] = sum(1 << n for n in range(1 << len(boundary)) if (n >> j) & 1)

            def fingerprint(u, vals=vals, mask=mask):
                if u not in vals:
                    left, right = defs[u]
                    vals[u] = mask ^ (fingerprint(left) & fingerprint(right))
                return vals[u]

            table = fingerprint(i)
            key = (boundary, table)
            keys.append(key)
            candidate = next((v for v in (0, 1, *boundary) if vals[v] == table), None)
            if candidate is None:
                candidate = signatures.get(key)
            if candidate is not None:
                found = (candidate, boundary)
                break
        if found is None:
            for key in keys:
                signatures.setdefault(key, i)
            cuts.append([(i,), *choices])
            parent.append(i)
        else:
            v, cut = found
            proof.append([i, v, list(cut)])
            cuts.append(cuts[v])
            parent.append(v)
    return proof


def _emit(problem, defs, roots, stop, make_network, *, compare=False):
    """Translate a cone without trusting its semantic fingerprints."""
    todo = list(roots)
    seen = {0, 1, *stop}
    work = []
    inputs = set(stop)
    while todo:
        x = todo.pop()
        if x in seen:
            continue
        seen.add(x)
        if x < len(problem.seeds):
            require(not compare, "The proposed proof cut misses a primary input")
            inputs.add(x)
        else:
            work.append(x)
            todo.extend(defs[x])
    ordered = sorted(inputs)

    def label(x):
        return f"wire:{x}" if compare else problem.inputs[x]

    net = make_network({label(x): 2 if compare else problem.seeds[x] for x in ordered})
    wires = {0: 0, 1: 1, **{x: net.wire[label(x)] for x in ordered}}
    for x in sorted(work):
        a, b = defs[x]
        wires[x] = net.nand(wires[a], wires[b])
    if compare:
        a, b = roots
        output = net.xor(wires[a], wires[b])
        return net.problem(f"Replace wire {a} by {b}", output)
    return net.problem(problem.label, wires[roots[0]])


def expand(problem, proof, make_network):
    """Each step contributes an unconditional equality before aliasing.

    Equalities are conditional on the earlier aliases being valid, so order
    and strict backward references are essential. The entire list must pass.
    """
    require(isinstance(proof, list) and len(proof) <= len(problem.gates), "Invalid rewrite count")
    if not proof:
        return [problem]
    require(
        problem.seeds[:2] == [0, 1] and all(v == 2 for v in problem.seeds[2:]),
        "Expected an open miter",
    )
    start = len(problem.seeds)
    records = {}
    last = start - 1
    for record in proof:
        require(isinstance(record, list) and len(record) == 3, "Malformed gate substitution")
        i, v, cut = record
        require(
            type(i) is int and type(v) is int and last < i < start + len(problem.gates) and 0 <= v < i,
            "Substitutions must be ordered and point strictly backwards",
        )
        require(
            isinstance(cut, list)
            and len(cut) <= 6
            and all(type(w) is int and 1 < w < i for w in cut)
            and sorted(set(cut)) == cut,
            "Invalid proof frontier",
        )
        records[i] = (v, cut)
        last = i
    parent = list(range(start))
    defs = {}
    questions = []
    total = 0
    for i, (x, y) in enumerate(problem.gates, start):
        defs[i] = (parent[x], parent[y])
        if i not in records:
            parent.append(i)
            continue
        v, cut = records[i]
        require(
            parent[v] == v and all(parent[x] == x for x in cut), "A proof cut used an obsolete alias"
        )
        obligation = _emit(problem, defs, [i, v], cut, make_network, compare=True)
        total += len(obligation.gates)
        if total > 250000:
            raise Limit("Substitution proof exceeds 250,000 gates")
        questions.append(obligation)
        parent.append(v)
    questions.append(_emit(problem, defs, [parent[problem.root]], [], make_network))
    return questions
