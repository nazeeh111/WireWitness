"""Finite-trace transfer certificates on a validated one-clock plant.

Seed each local NAND question with the actual masks and proposed outputs.
Repeated calls reuse a question only when all its inputs match. Absolute
clock numbers stay outside the network. Each output is checked at every
position of the state or signal mask, including zeros.
"""

from .common import Limit
from .obligations import Network, Problem

MAX_TRANSFERS = 8192
MAX_WORDS = 5_000_000


def template(moves, states, pins, kind):
    """Create a NAND graph once, independently of the discovery shortcuts."""
    layout = {
        "post": (("known", pins), ("observed", pins), ("from", states)),
        "pre": (("known", pins), ("observed", pins), ("to", states)),
        "overlap": (("from", states), ("clear", states), ("failure", states)),
        "decisive": tuple((key, pins) for key in ("known", "clear0", "clear1", "bad0", "bad1")),
        "read": (
            ("known", pins),
            ("observed", pins),
            ("from", states),
            ("to", states),
            ("allowed", 2),
        ),
    }[kind]
    nout = 1 if kind == "overlap" else pins if kind in ("read", "decisive") else states
    layout = (*layout, ("out0", nout), ("out1", nout))
    seeds = {}
    vectors = {}
    for name, size in layout:
        start = len(seeds) + 2
        seeds.update({f"{name}[{j}]": 0 for j in range(size)})
        vectors[name] = range(start, start + size)
    g = Network(seeds)
    groups = [[] for _ in range(2 * nout)]
    if kind == "overlap":
        for i in range(states):
            for e, key in enumerate(("clear", "failure")):
                groups[e].append(g.land(vectors["from"][i], vectors[key][i]))
    elif kind == "decisive":
        # Check both orientations. Require the two positive possibilities
        # as well as the absence of both cross-cases.
        for b in (0, 1):
            for j in range(pins):
                groups[b * pins + j].append(
                    g.all(
                        [
                            g.inv(vectors["known"][j]),
                            vectors[f"bad{b}"][j],
                            vectors[f"clear{1 - b}"][j],
                            g.inv(vectors[f"bad{1 - b}"][j]),
                            g.inv(vectors[f"clear{b}"][j]),
                        ]
                    )
                )
    else:
        m, v = vectors["known"], vectors["observed"]
        match = {}
        for s, w, event, d, _inputs in moves:
            if w not in match:
                match[w] = g.all(
                    g.nand(m[j], g.inv(v[j]) if w >> j & 1 else v[j]) for j in range(pins)
                )
            if kind == "post":
                groups[event * states + d].append(g.land(match[w], vectors["from"][s]))
            elif kind == "pre":
                groups[event * states + s].append(g.land(match[w], vectors["to"][d]))
            else:
                eligible = g.all(
                    [match[w], vectors["from"][s], vectors["to"][d], vectors["allowed"][event]]
                )
                for j in range(pins):
                    groups[((w >> j) & 1) * pins + j].append(eligible)
    outputs = (*vectors["out0"], *vectors["out1"])
    equal = []
    for expected, contributors in zip(outputs, groups, strict=True):
        computed = g.inv(g.all(g.inv(wire) for wire in contributors))
        equal.append(g.inv(g.xor(expected, computed)))
    mismatch = g.inv(g.all(equal))
    return g.problem(kind, mismatch), [n for _, n in layout]


class Transfers:
    """Bitset evaluation and the native questions that must justify it."""

    def __init__(self, plant):
        self.plant = plant
        self.pins = len(plant.ports)
        self.states = len(plant.states)
        self.all_states = (1 << self.states) - 1
        self.all_pins = (1 << self.pins) - 1
        self._schemas = {}
        self._cache = {}
        self.problems = []
        self.words = 0

    def checked(self, kind, *args):
        key = (kind, *args)
        if key in self._cache:
            return self._cache[key]
        if kind not in self._schemas:
            if kind != "overlap" and self.pins * len(self.plant.moves) > 65536:
                raise Limit("Too many tap and move combinations to certify a capture transfer")
            self._schemas[kind] = template(self.plant.moves, self.states, self.pins, kind)
        net, layout = self._schemas[kind]
        self.words += 2 * len(net.gates) + len(net.seeds) + 5
        if self.words > MAX_WORDS or len(self.problems) >= MAX_TRANSFERS:
            raise Limit(
                "Too many distinct capture transfers. Shorten the trace or reduce the tap menu."
            )
        result = self.evaluate(kind, *args)
        seeds = [0, 1]
        for value, size in zip((*args, *result), layout, strict=True):
            seeds.extend(value >> i & 1 for i in range(size))
        self.problems.append(
            Problem(
                f"Capture {kind} {len(self.problems)}", net.inputs, seeds, net.gates, net.root, [0]
            )
        )
        self._cache[key] = result
        return result

    def evaluate(self, kind, *args):
        if kind == "overlap":
            front, clear, bad = args
            return int(bool(front & clear)), int(bool(front & bad))
        if kind == "decisive":
            known, zero, one, bad_zero, bad_one = args
            common = (zero & bad_zero) | (one & bad_one)
            decisive = self.all_pins & ~(known | common)
            # Both sides are live in a scan. Retain both positive witnesses
            # here as well, so even unused input patterns match the NAND graph.
            return decisive & bad_zero & one, decisive & bad_one & zero
        known, observed, mask, *rest = args
        observed &= known
        rows = self.plant.moves
        if kind == "read":
            back, allowed = rest
            zero = one = 0
            for s, w, e, d, _ in rows:
                if w & known == observed and mask >> s & 1 and back >> d & 1 and allowed >> e & 1:
                    one |= w
                    zero |= w ^ self.all_pins
            return zero, one
        i, j = (0, 3) if kind == "post" else (3, 0)
        out = [0, 0]
        for row in rows:
            if row[1] & known == observed and mask >> row[i] & 1:
                out[row[2]] |= 1 << row[j]
        return tuple(out)
