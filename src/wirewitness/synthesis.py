"""Factor the event through the selected samples, exploiting unreachable words."""

from __future__ import annotations

from dataclasses import dataclass

from .common import Error, Limit
from .logic import FALSE, TRUE, Graph, bit, literal
from .solver import Oracle


@dataclass
class Detector:
    graph: Graph
    root: int
    method: str

    def taps(self, window):
        by_key = {t.key: t for t in window.all_taps}
        names = {self.graph.names[i] for i in self.graph.cone([self.root]) if i in self.graph.names}
        return [by_key[k] for k in sorted(names)]

    def metrics(self, window):
        ages = {}
        for t in self.taps(window):
            ages[t.label] = max(t.age, ages.get(t.label, 0))
        return {
            "wires": len(ages),
            "history_ff": sum(ages.values()),
            "and_nodes": sum(n not in self.graph.names for n in self.graph.cone([self.root])),
            "depth": self.graph.depth(self.root),
        }

    def serialize(self):
        dst = Graph()
        root = dst.import_from(self.graph, [self.root], {})[0]
        return {
            "method": self.method,
            "nodes": [list(x) if isinstance(x, tuple) else x for x in dst.nodes[2:]],
            "root": root,
        }

    @classmethod
    def restore(cls, record, allowed):
        if (
            not isinstance(record, dict)
            or set(record) != {"nodes", "root", "method"}
            or not isinstance(record["method"], str)
        ):
            raise Error("Malformed detector")
        graph = Graph()
        if not isinstance(record["nodes"], list):
            raise Error("Invalid DAG")
        for i, n in enumerate(record["nodes"], 2):
            if isinstance(n, str) and n in allowed:
                j = graph.var(n)
            elif (
                isinstance(n, list)
                and len(n) == 2
                and all(type(x) is int and 0 < abs(x) < i for x in n)
            ):
                j = graph.land(*n)
            else:
                raise Error("Unavailable tap or invalid forward edge in detector")
            if j != i:
                raise Error("Non-canonical detector graph")
        root = record["root"]
        if type(root) is not int or not 0 < abs(root) < len(graph.nodes):
            raise Error("Invalid detector output")
        if len(graph.cone([root])) != len(graph.nodes) - 2:
            raise Error("Detector contains unused nodes")
        if record["method"] not in {"constant", "structural", "on-cover", "off-cover", "parity"}:
            raise Error("Unknown detector method")
        return cls(graph, root, record["method"])

    def composed(self, dst, inputs):
        return dst.import_from(
            self.graph, [self.root], {i: inputs[k] for i, k in self.graph.names.items() if k in inputs}
        )[0]


def structural(window, taps):
    """Stop traversal at any available internal value, including inverted aliases."""
    src = window.graph
    target = Graph()
    known = {TRUE: TRUE}
    for t in taps:
        if abs(t.ref) not in known:
            known[abs(t.ref)] = target.var(t.key) * (1 if t.ref > 0 else -1)
    for i in src.cone([window.event], known):
        pair = src.nodes[i]
        if isinstance(pair, str):
            return None
        a, b = pair
        known[i] = target.land(literal(known, a), literal(known, b))
    return Detector(target, literal(known, window.event), "structural")


def cubes(window, taps, oracle, polarity, limit):
    """Grow implicants from legal models. Only the opposite class blocks expansion."""
    src = window.graph
    seen = set()
    useful = []
    for t in taps:
        if abs(t.ref) not in seen and abs(t.ref) != TRUE:
            useful.append(t)
            seen.add(abs(t.ref))
    dst = Graph()
    positives = []
    remaining = [window.legal, polarity * window.event]
    while oracle.sat(remaining):
        if len(positives) >= limit:
            return None
        valuation = src.evaluate(oracle.model())
        cube = [(t, bit(valuation, t.ref)) for t in useful]
        # First eliminate older wires and bits that entail more storage.
        other = [window.legal, -polarity * window.event]

        def assumptions(items):
            return [t.ref if high else -t.ref for t, high in items]

        if oracle.sat(other + assumptions(cube)):
            raise Error("Learned projection is not functional. No monitor emitted.")
        # Try blocks before individual literals. A whole unrelated bus often falls away.
        block = 1
        while block * 2 <= len(cube):
            block *= 2
        while block:
            i = len(cube)
            while i:
                begin = max(0, i - block)
                trial = cube[:begin] + cube[i:]
                if not oracle.sat(other + assumptions(trial)):
                    cube = trial
                i = begin
            block //= 2
        remaining.append(-src.all(assumptions(cube)))
        positives.append(dst.all(dst.var(t.key) * (1 if value else -1) for t, value in cube))
    return Detector(dst, polarity * dst.any(positives), "on-cover" if polarity == 1 else "off-cover")


def fold_xor(graph, terms):
    row = list(terms)
    if not row:
        return FALSE
    while len(row) > 1:
        row = [graph.xor(a, b) for a, b in zip(row[::2], row[1::2])] + (
            row[-1:] if len(row) % 2 else []
        )
    return row[0]


def affine(window, taps, oracle):
    """Infer a parity monitor by independent counterexample rows.

    Each failed equality either increases the rank or refutes the affine
    hypothesis. The observed samples are ordered by age. Choosing low
    pivots first prefers newer taps when there are many solutions.
    """
    seen = {TRUE}
    basis = {}
    features = []
    for t in taps:
        if abs(t.ref) not in seen:
            features.append(t)
            seen.add(abs(t.ref))
    if not 2 <= len(features) <= 128:
        return None
    refs = [TRUE, *[t.ref for t in features]]
    coeff = 0
    for _ in range(len(refs) + 1):
        candidate = fold_xor(window.graph, (v for i, v in enumerate(refs) if coeff >> i & 1))
        if not oracle.sat([window.legal, window.graph.xor(window.event, candidate)]):
            g = Graph()
            expr = [g.var(t.key) for i, t in enumerate(features, 1) if coeff >> i & 1]
            root = fold_xor(g, expr)
            return Detector(g, -root if coeff & 1 else root, "parity")
        row = window.graph.evaluate(oracle.model())
        lhs = sum(1 << i for i, v in enumerate(refs) if bit(row, v))
        rhs = int(bit(row, window.event))
        while lhs:
            j = (lhs & -lhs).bit_length() - 1
            if j not in basis:
                basis[j] = (lhs, rhs)
                break
            lhs ^= basis[j][0]
            rhs ^= basis[j][1]
        if not lhs:
            return None
        coeff = 0
        for j in sorted(basis, reverse=True):
            mask, out = basis[j]
            if ((mask & coeff).bit_count() ^ out) & 1:
                coeff |= 1 << j
    return None


def synthesize(window, plan, budget):
    if plan["selected"] is None:
        return None
    if plan["constant"] is not None:
        return Detector(Graph(), TRUE if plan["constant"] else FALSE, "constant")
    taps = window.bought(plan["selected"])
    direct = structural(window, taps)
    options = [] if direct is None else [direct]
    if direct is None or (len(taps) <= 24 and direct.metrics(window)["and_nodes"] > 3):
        with Oracle(window.graph, budget) as sat:
            # Try both polarities. A rare assertion may be a one-cube predicate
            # whose negation needs a term for every input.
            for cap in [3, 24, 256] if direct is None else [3]:
                for polarity in (1, -1):
                    learned = cubes(window, taps, sat, polarity, cap)
                    if learned is not None:
                        options.append(learned)
                if options:
                    break
                if cap == 3:
                    parity = affine(window, taps, sat)
                    if parity is not None:
                        options.append(parity)
                        break
    if not options:
        raise Limit(
            "Projection is functional but the 256-cube synthesis limit was reached. No hardware emitted."
        )

    def score(d):
        m = d.metrics(window)
        return (m["history_ff"] + m["and_nodes"], m["wires"], m["depth"], m["history_ff"])

    return min(options, key=score)
