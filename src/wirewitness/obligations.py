"""Bind a proposed result to Boolean and budget problems consumed by Rattle.

This is part of the trusted *translation*, not a proof checker. Never trust
a result's own list of obligations. Rebuild it from the original project.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import cuts, packing, reach
from .common import Error, Limit, canonical, digest
from .logic import TRUE, Graph
from .model_claim import ModelClaim
from .optimum import Optimum, joint, zero_prices
from .solver import Oracle
from .spec import require
from .synthesis import Detector

LEGACY = "wirewitness.experiment/2"
FORMAT = "wirewitness.experiment/3"


@dataclass
class Problem:
    label: str
    inputs: list[str]
    seeds: list[int]
    gates: list[tuple[int, int]]
    root: int
    advice: list[int] | None = field(default=None, compare=False)

    def header(self):
        return [
            len(self.seeds),
            *self.seeds,
            len(self.gates),
            *(x for gate in self.gates for x in gate),
            self.root,
        ]

    def summary(self):
        return {
            "label": self.label,
            "gates": len(self.gates),
            "free": self.seeds.count(2),
            "inputs": self.inputs,
            "sha256": digest(canonical(self.header())),
        }


class Network:
    """Binary proof IR. No simplification across the equivalence boundary."""

    def __init__(self, seeds):
        self.inputs = ["false", "true", *seeds]
        self.seeds = [0, 1, *seeds.values()]
        self.wire = {k: i for i, k in enumerate(self.inputs)}
        self.gates = []
        self.neg = {0: 1, 1: 0}
        self.table = {}

    def nand(self, a, b):
        key = (min(a, b), max(a, b))
        if key not in self.table:
            self.table[key] = len(self.seeds) + len(self.gates)
            self.gates.append(key)
        return self.table[key]

    def inv(self, x):
        if x not in self.neg:
            y = self.nand(x, x)
            self.neg[x] = y
            self.neg[y] = x
        return self.neg[x]

    def land(self, a, b):
        return self.inv(self.nand(a, b))

    def xor(self, a, b):
        p = self.nand(a, b)
        return self.nand(self.nand(a, p), self.nand(b, p))

    def all(self, values):
        row = list(values)
        if not row:
            return 1
        while len(row) > 1:
            row = [self.land(a, b) for a, b in zip(row[::2], row[1::2])] + (
                row[-1:] if len(row) % 2 else []
            )
        return row[0]

    def matches(self, refs, word):
        """Equality with an MSB-first Boolean word."""
        return self.all(t if word >> j & 1 else self.inv(t) for j, t in enumerate(reversed(refs)))

    def lower(self, graph, refs, map_in):
        mapping = {TRUE: 1, **map_in}

        def get(x):
            return mapping[x] if x > 0 else self.inv(mapping[-x])

        for n in graph.cone(refs, mapping):
            op = graph.nodes[n]
            if isinstance(op, str):
                raise Error(f"Unbound variable {op!r} in proof translation")
            mapping[n] = self.land(get(op[0]), get(op[1]))
        return [get(x) for x in refs]

    def problem(self, label, root):
        return Problem(label, self.inputs, self.seeds, self.gates, root)


def concrete(w, values):
    require(
        isinstance(values, dict)
        and set(values) == set(w.graph.names.values())
        and all(type(x) is bool for x in values.values()),
        "Incomplete or invalid concrete execution",
    )


def existence(w, values, bad):
    concrete(w, values)
    net = Network({k: int(values[k]) for k in w.graph.names.values()})
    legal, event = net.lower(
        w.graph, [w.legal, w.event], {i: net.wire[k] for i, k in w.graph.names.items()}
    )
    return net.problem(
        "Feasible failure" if bad else "Feasible clear run",
        net.nand(legal, event if bad else net.inv(event)),
    )


def pair_problem(w, pair, j):
    """A cut is justified only by two complete, legal runs with exactly this mask."""
    require(
        isinstance(pair, dict) and set(pair) == {"bad", "clear", "tested", "different"},
        "Malformed pair",
    )
    for side in ("bad", "clear"):
        concrete(w, pair[side])
    ds = indices(pair["different"], w)
    tested = indices(pair["tested"], w)
    require(not set(ds).intersection(tested), "A reported collision differs on a tested probe")
    net = Network(
        {
            side + "/" + k: int(pair[side][k])
            for side in ("bad", "clear")
            for k in w.graph.names.values()
        }
    )
    keys = [t.key for t in w.all_taps]
    roots = [w.legal, w.event] + [t.ref for t in w.all_taps]

    def run(side):
        return net.lower(
            w.graph, roots, {i: net.wire[side + "/" + k] for i, k in w.graph.names.items()}
        )

    a, b = run("bad"), run("clear")
    equal = {key: net.inv(net.xor(x, y)) for key, x, y in zip(keys, a[2:], b[2:])}
    conditions = [a[0], b[0], a[1], net.inv(b[1]), *[equal[t.key] for t in w.observed]]
    for i, act in enumerate(w.actions):
        same = net.all(equal[t.key] for t in act.taps)
        conditions.append(net.inv(same) if i in ds else same)
    return net.problem(f"Collision {j + 1}", net.inv(net.all(conditions)))


def lower_bound(w, pairs, cost):
    """A hypothetical cheaper purchase must hit every witnessed difference set.

    Omitting actions that hit no cut is sound because all prices are positive.
    An empty difference set proves impossibility without this problem.
    """
    hits = [p["different"] for p in pairs]
    relevant = set().union(*hits)
    order = sorted(relevant, key=lambda i: (-sum(i in e for e in hits), -w.actions[i].cost, i))
    g = Graph()
    choose = {i: g.var(f"buy:{i}") for i in order}
    hit = g.all(g.any(choose[i] for i in e) for e in hits)
    cheap = g.cheaper(list(choose.values()), [w.actions[i].cost for i in order], cost)
    n = Network({name: 2 for name in g.names.values()})
    cover, under = n.lower(g, [hit, cheap], {i: n.wire[k] for i, k in g.names.items()})
    return n.problem(f"No cover below {cost}", n.land(cover, under))


def roots_for(w, d):
    taps = d.taps(w)
    return [w.event, w.legal] + [t.ref for t in taps], taps


def boundary(graph, roots, depth):
    """Return an antichain of fresh inputs, relaxing correlations upstream.

    A path reaching an earlier root is expanded consistently. Sharing is
    preserved, as is polarity. Every concrete execution induces a valuation
    of these cut wires, whether or not the converse holds.
    """
    expanded = set()
    layer = {abs(x) for x in roots if abs(x) != TRUE}
    if depth is None:
        return [n for n in graph.cone(roots) if n in graph.names]
    for _ in range(depth):
        todo = layer - expanded
        if not todo:
            break
        layer = set()
        for k in todo:
            node = graph.nodes[k]
            if isinstance(node, tuple):
                expanded.add(k)
                layer.update(abs(x) for x in node if abs(x) != TRUE)
    # Trace directly to the first unexpanded node on each path.
    todo = [abs(x) for x in reversed(roots)]
    frontier = []
    seen = {TRUE}
    while todo:
        k = todo.pop()
        if k in seen:
            continue
        seen.add(k)
        if k in expanded:
            todo.extend(abs(x) for x in graph.nodes[k])
        else:
            frontier.append(k)
    return frontier


def select_cut(w, d, budget):
    roots, taps = roots_for(w, d)
    candidates = Graph()
    tried = set()
    with Oracle(candidates, budget) as solver:
        for depth in (0, 1, 2, 3, 4, 6, 8, 16, 32, 64, None):
            cut = boundary(w.graph, roots, depth)
            if tuple(cut) in tried:
                continue
            tried.add(tuple(cut))
            mapping = {i: candidates.var(f"cut:{i}") for i in cut}
            event, legal, *values = candidates.import_from(w.graph, roots, mapping)
            alarm = d.composed(candidates, {t.key: x for t, x in zip(taps, values)})
            if not solver.sat([legal, candidates.xor(event, alarm)]):
                return depth
    raise Error("The proposed detector disagrees with a legal execution. No hardware emitted.")


def equivalence(w, d, depth):
    require(depth is None or (type(depth) is int and 0 <= depth <= 64), "Invalid proof boundary")
    roots, taps = roots_for(w, d)
    cut = boundary(w.graph, roots, depth)
    n = Network({f"cut:{i}": 2 for i in cut})
    event, legal, *values = n.lower(w.graph, roots, {i: n.wire[f"cut:{i}"] for i in cut})
    mapping = {t.key: v for t, v in zip(taps, values)}
    alarm = n.lower(d.graph, [d.root], {i: mapping[k] for i, k in d.graph.names.items()})[0]
    return n.problem("No false alarms or misses", n.land(legal, n.xor(event, alarm)))


def indices(xs, w):
    require(
        isinstance(xs, list)
        and all(type(i) is int and 0 <= i < len(w.actions) for i in xs)
        and xs == sorted(set(xs)),
        "Invalid action indices",
    )
    return xs


def materialize(w, record, *, search=None):
    """Reconstruct all obligations. Only initial preparation can request split advice."""
    require(
        isinstance(record, dict)
        and set(record) - {"charges", reach.FIELD, "full_model", "prefix_gates"}
        == {"format", "selected", "samples", "pairs", "cut", "detector", "rewrites"}
        and record["format"] in (LEGACY, FORMAT),
        "Unknown experiment format",
    )
    direct = record["format"] == FORMAT
    required = record.get("full_model", False)
    require(
        "full_model" not in record or (direct and required is True), "Invalid full-model requirement"
    )
    prefix = record.get("prefix_gates", 0)
    require(
        "prefix_gates" not in record
        or (required and record["selected"] is not None and type(prefix) is int and prefix > 0),
        "Invalid joint proof prefix",
    )
    pairs, samples = record["pairs"], record["samples"]
    if "charges" in record:
        require(
            isinstance(record["charges"], list) and record["charges"] and record["selected"],
            "Payment needs a nonzero repair",
        )
    require(isinstance(pairs, list) and len(pairs) <= 2048, "Invalid collision list")
    require(
        isinstance(samples, dict) and 0 < len(samples) <= 2 and set(samples) <= {"bad", "clear"},
        "Existence witnesses are missing",
    )
    problems = reach.bind(w, record)
    problems += [existence(w, samples[k], k == "bad") for k in sorted(samples)]
    problems.extend(pair_problem(w, p, i) for i, p in enumerate(pairs))
    selected = record["selected"]
    if selected is None:
        require(
            record["detector"] is None
            and record["cut"] is None
            and record["rewrites"] == []
            and pairs
            and not pairs[-1]["different"]
            and len(samples) == 2,
            "Impossibility needs a pair that survives every available probe",
        )
        problems.append(ModelClaim.bind(w, pairs))
        return None, None, problems
    selected = indices(selected, w)
    cost = sum(w.actions[i].cost for i in selected)
    require(
        all(set(selected).intersection(p["different"]) for p in pairs),
        "The proposed repair does not split every collision",
    )
    d = Detector.restore(record["detector"], {t.key for t in w.bought(selected)})
    ledger = None
    if cost:
        require(pairs, "Nonzero price needs a lower bound")
        if "charges" in record:
            ledger = packing.Payment.bind(w, pairs, cost, record["charges"])
        else:
            if required:
                raise Limit("No tight payment certificate found for the full-model claim. No verdict.")
            problems.append(lower_bound(w, pairs, cost))
    elif direct:
        ledger = zero_prices(w)
    if ledger is not None:
        claim = (
            joint(w, pairs, selected, d, ledger, required=required, search=search, prefix=prefix)
            if direct
            else ModelClaim.bind(w, pairs, ledger)
        )
        if claim is not None:
            problems.append(claim)
    if len(samples) == 1:
        require(
            d.root == (1 if "bad" in samples else -1), "Missing class witness for nonconstant detector"
        )
    problems.extend(cuts.expand(equivalence(w, d, record["cut"]), record["rewrites"], Network))
    return d, cost, problems


def prepare(w, plan, detector, budget, *, full_model=False):
    # A cone may simplify away one input entirely. Complete its value for replay.
    names = w.graph.names.values()
    for side in [*plan["samples"].values(), *(p[k] for p in plan["pairs"] for k in ("bad", "clear"))]:
        for k in names:
            side.setdefault(k, False)
    record = {
        **reach.evidence(w),
        "format": FORMAT,
        **({"full_model": True} if full_model else {}),
        "selected": plan["selected"],
        "pairs": plan["pairs"],
        "samples": plan["samples"],
        "detector": detector.serialize() if detector else None,
        "cut": select_cut(w, detector, budget) if detector else None,
    }
    if plan["cost"]:
        charges = packing.suggest(
            [a.cost for a in w.actions], [p["different"] for p in plan["pairs"]], plan["cost"]
        )
        if charges:
            record["charges"] = charges
    record["rewrites"] = []
    if detector:
        raw = equivalence(
            w,
            Detector.restore(record["detector"], {t.key for t in w.bought(plan["selected"])}),
            record["cut"],
        )
        if raw.seeds.count(2) > 8:
            record["rewrites"] = cuts.suggest(raw)
    d, cost, problems = materialize(w, record, search=budget)
    # Retain the proof path, never the heuristic. Replay consumes the stored
    # split tree directly and must work when untrusted search is unavailable.
    for p in problems:
        if isinstance(p, Optimum) and p.advice is not None:
            record["full_model"] = True
            if p.prefix:
                record["prefix_gates"] = p.prefix
    require(cost == plan["cost"], "Inconsistent placement cost")
    return record, d, cost, problems
