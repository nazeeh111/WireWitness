"""Construct both directions of an observable language.

Existentially eliminate hidden primary bits, one factor bucket at a time.
While eliminating each bit, save a Boolean decision selecting a satisfying
cofactor. Back substitution gives a concrete execution circuit for *every*
accepted observation word. None of this code is needed to replay evidence.
"""

from __future__ import annotations

from dataclasses import dataclass

from .common import Limit
from .logic import FALSE, TRUE, Graph
from .spec import require


@dataclass
class Image:
    graph: Graph
    root: int
    choose: dict[str, int]

    def serialize(self):
        return {
            "nodes": [list(n) if isinstance(n, tuple) else n for n in self.graph.nodes[2:]],
            "root": self.root,
            "choose": self.choose,
        }

    @classmethod
    def restore(cls, doc, available, execution):
        require(
            isinstance(doc, dict)
            and set(doc) == {"nodes", "root", "choose"}
            and isinstance(doc["choose"], dict)
            and set(doc["choose"]) == set(execution)
            and isinstance(doc["nodes"], list),
            "Incomplete class image or witness function",
        )
        g = Graph()
        for j, v in enumerate(doc["nodes"], 2):
            if isinstance(v, str):
                require(v in available, "An image reads an unpurchased sample")
                i = g.var(v)
            else:
                require(
                    isinstance(v, list)
                    and len(v) == 2
                    and all(type(k) is int and 0 < abs(k) < j for k in v),
                    "Invalid image circuit edge",
                )
                i = g.land(*v)
            require(i == j, "Noncanonical image gate")
        roots = [doc["root"], *doc["choose"].values()]
        require(
            all(type(i) is int and 0 < abs(i) < len(g.nodes) for i in roots), "Invalid image output"
        )
        require(len(g.cone(roots)) == len(g.nodes) - 2, "Unused image logic")
        return cls(g, doc["root"], doc["choose"])


def tile(w, taps, bad, budget):
    """Project the selected class and recover constructive witnesses."""
    a = w.graph
    g = Graph(budget.max_nodes)
    inputs = {t.key: g.var(t.key) for t in taps}
    subst = {}
    # Direct (possibly complemented) reads of primary inputs give the
    # witness for free. Aliases still contribute consistency constraints.
    for tap in taps:
        v = abs(tap.ref)
        if v in a.names:
            subst.setdefault(v, inputs[tap.key] * (1 if tap.ref > 0 else -1))
    roots = [w.legal, w.event if bad else -w.event, *[t.ref for t in taps]]
    allowed, event, *observed = g.import_from(a, roots, subst, "hidden/")
    primary = {name: subst.get(i, FALSE) for i, name in a.names.items()}
    hidden = {i for i, name in g.names.items() if name.startswith("hidden/")}
    if len(hidden) > 512:
        raise Limit(
            "Projection has more than 512 hidden input bits. Reduce history or expose a boundary."
        )
    terms = [allowed, event, *[-g.xor(inputs[tap.key], r) for tap, r in zip(taps, observed)]]
    support = {TRUE: 0}
    index = {x: 1 << i for i, x in enumerate(sorted(hidden))}
    inverse = {mask: i for i, mask in index.items()}

    def deps(terms):
        for n in g.cone(terms, support):
            v = g.nodes[n]
            support[n] = (
                index.get(n, 0) if isinstance(v, str) else support[abs(v[0])] | support[abs(v[1])]
            )

    deps(terms)
    factors = {x: support[abs(x)] for x in terms if x != TRUE}
    choices = []
    while hidden and FALSE not in factors:
        budget.remaining()
        # Minimize the incidence of other hidden inputs in the new factor.
        joins = {v: 0 for v in hidden}
        counts = {v: 0 for v in hidden}
        for mask in factors.values():
            curr = mask
            while curr:
                flag = curr & -curr
                key = inverse[flag]
                joins[key] |= mask
                counts[key] += 1
                curr ^= flag
        var = min(hidden, key=lambda x: (joins[x].bit_count(), counts[x], x))
        hidden.remove(var)
        bucket = [term for term, mask in factors.items() if mask & index[var]]
        for term in bucket:
            del factors[term]
        if not bucket:
            choices.append((var, FALSE))
            continue
        joint = g.all(bucket)
        lo = g.import_from(g, [joint], {var: FALSE})[0]
        hi = g.import_from(g, [joint], {var: TRUE})[0]
        # Choosing either feasible branch is valid on their overlap.
        choice = hi if len(g.cone([hi])) < len(g.cone([lo])) else -lo
        choices.append((var, choice))
        projected = g.lor(lo, hi)
        if projected != TRUE:
            deps([projected])
            factors[projected] = support[abs(projected)]
    root = g.all(factors) if FALSE not in factors else FALSE
    dst = Graph()
    mapped = {i: FALSE for i in hidden}
    # A decision can mention only bits eliminated later. Share repeated
    # subexpressions across the inverse functions and the class test.
    for var, decision in reversed(choices):
        mapped[var] = dst.import_from(g, [decision], mapped)[0]
    names = sorted(primary)
    output, *wit = dst.import_from(g, [root, *[primary[k] for k in names]], mapped)
    require(
        not any(k.startswith("hidden/") for k in dst.names.values()), "A hidden bit escaped projection"
    )
    clean = Graph()
    output, *wit = clean.import_from(dst, [output, *wit], {})
    return Image(clean, output, dict(zip(names, wit)))
