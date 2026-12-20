"""Replayable, exact projection of failure AND clear histories.

For each class, a forward miter checks all legal executions. A separate
inverse miter checks that a supplied family of witness circuits realizes
every classified observation, simultaneously on all purchased bits.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import cuts, reach
from .common import Error
from .logic import Graph
from .obligations import Network, boundary, existence, indices
from .projection import Image, tile
from .solver import Oracle
from .spec import require

FORMAT = "wirewitness.guard/1"
CLASSES = ("bad", "clear")


def relevant(w, selected):
    """Every price is positive. Never silently buy more than the stated budget."""
    indices(selected, w)
    cost = sum(w.actions[i].cost for i in selected)
    require(
        w.spec.budget is None or cost <= w.spec.budget,
        "The guard selection exceeds the project budget",
    )
    return w.bought(selected)


def forward_terms(w, image, taps, side):
    required = {image.graph.names[i] for i in image.graph.cone([image.root]) if i in image.graph.names}
    actual = [t for t in taps if t.key in required]
    roots = [w.legal, w.event if side == "bad" else -w.event, *[t.ref for t in actual]]
    return roots, actual


def choose_depth(w, image, taps, side, budget):
    roots, actual = forward_terms(w, image, taps, side)
    g = Graph()
    tried = set()
    with Oracle(g, budget) as sat:
        for depth in (0, 1, 2, 3, 4, 6, 8, 16, 32, 64, None):
            frontier = boundary(w.graph, roots, depth)
            if tuple(frontier) in tried:
                continue
            tried.add(tuple(frontier))
            m = {i: g.var(f"cut:{i}") for i in frontier}
            legal, hit, *values = g.import_from(w.graph, roots, m)
            word = {t.key: v for t, v in zip(actual, values)}
            out = g.import_from(
                image.graph,
                [image.root],
                {i: word[k] for i, k in image.graph.names.items() if k in word},
            )[0]
            if not sat.sat([legal, hit, -out]):
                return depth
    raise Error("A reachable observation was lost during projection")


def forward(w, image, taps, side, depth):
    require(depth is None or type(depth) is int and 0 <= depth <= 64, "Invalid projection boundary")
    roots, actual = forward_terms(w, image, taps, side)
    frontier = boundary(w.graph, roots, depth)
    n = Network({f"cut:{i}": 2 for i in frontier})
    legal, hit, *values = n.lower(w.graph, roots, {i: n.wire[f"cut:{i}"] for i in frontier})
    word = {t.key: v for t, v in zip(actual, values)}
    out = n.lower(
        image.graph, [image.root], {i: word[k] for i, k in image.graph.names.items() if k in word}
    )[0]
    return n.problem(f"All {side} runs recognized", n.all([legal, hit, n.inv(out)]))


def inverse(w, image, taps, side):
    """Witnesses are functions only of the observed word, never of hidden bits."""
    n = Network({t.key: 2 for t in taps})
    refs = [image.root, *[image.choose[k] for k in w.graph.names.values()]]
    accept, *chosen = n.lower(image.graph, refs, {i: n.wire[k] for i, k in image.graph.names.items()})
    roots = [w.legal, w.event if side == "bad" else -w.event, *[t.ref for t in taps]]
    legal, hit, *view = n.lower(w.graph, roots, dict(zip(w.graph.names, chosen)))
    exact = n.all([legal, hit, *[n.inv(n.xor(n.wire[t.key], v)) for t, v in zip(taps, view)]])
    return n.problem(
        f"Every accepted {side} word has a matching execution", n.land(accept, n.inv(exact))
    )


def suggest(problem):
    return cuts.suggest(problem) if problem.seeds.count(2) > 8 else []


def propose(w, selected, budget):
    reach.discover(w, budget)
    taps = relevant(w, selected)
    examples = {}
    with Oracle(w.graph, budget) as sat:
        for side in CLASSES:
            if sat.sat([w.legal, w.event if side == "bad" else -w.event]):
                examples[side] = sat.model()
    if not examples:
        raise Error("No legal execution in the project domain")
    classes = {}
    for side in CLASSES:
        image = tile(w, taps, side == "bad", budget)
        depth = choose_depth(w, image, taps, side, budget)
        classes[side] = {
            "image": image.serialize(),
            "cut": depth,
            "forward": suggest(forward(w, image, taps, side, depth)),
            "inverse": suggest(inverse(w, image, taps, side)),
        }
    return {
        **reach.evidence(w),
        "format": FORMAT,
        "selected": selected,
        "classes": classes,
        "samples": examples,
    }


@dataclass
class Classifier:
    graph: Graph
    bad: int
    clear: int

    def taps(self, w):
        found = {
            self.graph.names[i]
            for i in self.graph.cone([self.bad, self.clear])
            if i in self.graph.names
        }
        return [t for t in w.all_taps if t.key in found]

    def metrics(self, w):
        ages = {}
        for t in self.taps(w):
            ages[t.label] = max(t.age, ages.get(t.label, 0))
        return {
            "wires": len(ages),
            "history_ff": sum(ages.values()),
            "and_nodes": sum(
                i not in self.graph.names for i in self.graph.cone([self.bad, self.clear])
            ),
            "depth": max(self.graph.depth(self.bad), self.graph.depth(self.clear)),
        }


def reconstruct(w, doc):
    require(
        isinstance(doc, dict)
        and set(doc) - {reach.FIELD} == {"format", "selected", "classes", "samples"}
        and doc["format"] == FORMAT,
        "Unknown guard record",
    )
    taps = relevant(w, doc["selected"])
    classes, samples = doc["classes"], doc["samples"]
    require(
        isinstance(classes, dict)
        and set(classes) == set(CLASSES)
        and isinstance(samples, dict)
        and 0 < len(samples) <= 2
        and set(samples) <= set(CLASSES),
        "Missing guard classes or examples",
    )
    problems = reach.bind(w, doc)
    problems += [existence(w, samples[k], k == "bad") for k in sorted(samples)]
    outputs = Graph()
    flags = []
    for side in CLASSES:
        r = classes[side]
        require(
            isinstance(r, dict) and set(r) == {"image", "cut", "forward", "inverse"},
            "Invalid class record",
        )
        image = Image.restore(r["image"], {t.key for t in taps}, w.graph.names.values())
        a = forward(w, image, taps, side, r["cut"])
        b = inverse(w, image, taps, side)
        problems.extend(cuts.expand(a, r["forward"], Network))
        problems.extend(cuts.expand(b, r["inverse"], Network))
        flags.append(outputs.import_from(image.graph, [image.root], {})[0])
    return Classifier(outputs, *flags), problems
