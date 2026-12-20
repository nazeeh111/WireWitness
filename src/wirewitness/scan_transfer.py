"""Finite-trace transfer certificates on a validated one-clock plant.

Seed each local NAND question with the actual masks and proposed outputs.
Repeated calls use a direct question or a ternary one covering every
matching completion of selected input bits. Absolute clock numbers stay
outside the network. Every output bit remains fixed in both formats.
"""

from .common import Limit
from .obligations import Network, Problem
from .spec import require

MAX_TRANSFERS = 8192
MAX_WORDS = 5_000_000


def _product_plan(rows, pins):
    """Minimize distinct subproducts for a common binary tree over tap and state factors."""
    # Bit j selects the predicate on tap j. The high dimension selects
    # the active state literal. Every distinct projection of the rows
    # onto an internal subset needs one AND node, shared by all its uses.
    state = 1 << pins
    values = {w | (q << pins) for q, w in rows}
    cost = {}
    tree = {}
    for mask in range(1, 2 * state):
        rest = mask & (mask - 1)
        if not rest:
            cost[mask] = 0
            tree[mask] = mask.bit_length() - 1
            continue
        # Only one side of a split contains the least significant bit.
        part = rest
        options = []
        while part:
            options.append((cost[part] + cost[mask ^ part], part))
            part = (part - 1) & rest
        subtotal, left = min(options)
        # A state dimension retains all bits of q, including above the
        # mask's high bit. States 0 and 2 must remain distinct.
        projection = mask | -state if mask & state else mask
        cost[mask] = subtotal + len({v & projection for v in values})
        tree[mask] = tree[left], tree[mask ^ left]
    return tree[2 * state - 1]


def _product(g, tree, factors):
    if isinstance(tree, int):
        return factors[tree]
    left, right = tree
    return g.land(_product(g, left, factors), _product(g, right, factors))


def _disjunction(g, wires):
    return g.inv(g.all(g.inv(wire) for wire in wires))


def _products(g, vectors, moves, states, pins, kind):
    """Try plain products and distributing either shared factor across rows."""
    source, target = (0, 3) if kind == "post" else (3, 0)
    active = vectors["from" if kind == "post" else "to"]
    m, v = vectors["known"], vectors["observed"]
    left, right = _product_plan(((row[source], row[1]) for row in moves), pins)
    groups = [[] for _ in range(2 * states)]
    for row in moves:
        w, event = row[1:3]
        bits = [g.nand(m[j], g.inv(v[j]) if w >> j & 1 else v[j]) for j in range(pins)]
        bits.append(active[row[source]])
        groups[event * states + row[target]].append(
            (_product(g, left, bits), _product(g, right, bits))
        )
    yield [[g.land(a, b) for a, b in terms] for terms in groups]
    for side in (0, 1):
        # (a & b) | (a & c) becomes a & (b | c).
        folded = []
        for terms in groups:
            parts = {}
            for pair in terms:
                parts.setdefault(pair[side], []).append(pair[1 - side])
            folded.append([g.land(a, _disjunction(g, bs)) for a, bs in parts.items()])
        yield folded


def _live(net):
    """Drop unused inversions, keeping seed numbers and topological order."""
    n = len(net.seeds)
    used = {net.root}
    for i in reversed(range(len(net.gates))):
        if n + i in used:
            used.update(net.gates[i])
    wire = {i: i for i in range(n)}
    gates = []
    for i, (a, b) in enumerate(net.gates, n):
        if i in used:
            wire[i] = n + len(gates)
            gates.append((wire[a], wire[b]))
    return Problem(net.label, net.inputs, net.seeds, gates, wire[net.root])


def template(moves, states, pins, kind, *, compact=False):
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
    elif compact and kind in ("pre", "post") and 0 < pins <= 10:
        # The exponential search is bounded to eleven dimensions.
        # Keep the smallest live NAND graph across the three variants.
        variants = _products(g, vectors, moves, states, pins, kind)
        checked = (_outputs(g, vectors, parts, kind, True) for parts in variants)
        return min(checked, key=lambda net: len(net.gates)), [n for _, n in layout]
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
    return _outputs(g, vectors, groups, kind, compact), [n for _, n in layout]


def _outputs(g, vectors, groups, kind, compact):
    outputs = (*vectors["out0"], *vectors["out1"])
    equal = []
    for expected, contributors in zip(outputs, groups, strict=True):
        if compact and not contributors:
            # An empty OR is false. Check the proposed zero bit as well.
            equal.append(g.inv(expected))
            continue
        computed = _disjunction(g, contributors)
        equal.append(g.inv(g.xor(expected, computed)))
    mismatch = g.inv(g.all(equal))
    graph = g.problem(kind, mismatch)
    return _live(graph) if compact else graph


def covers(seeds, args, result, layout):
    """A seed 2 may stand for an input completion. Answers must be fully pinned."""
    if seeds[:2] != [0, 1] or len(seeds) != 2 + sum(layout):
        return False
    pos = 2
    for j, (word, width) in enumerate(zip((*args, *result), layout, strict=True)):
        for i in range(width):
            if seeds[pos] != (word >> i & 1) and not (j < len(args) and seeds[pos] == 2):
                return False
            pos += 1
    return True


class Transfers:
    """Bitset evaluation and the native questions that must justify it."""

    def __init__(self, plant, budget=None, *, factor=True):
        self.factor = factor
        self.plant = plant
        self.budget = budget
        self.requests = 0
        self.pins = len(plant.ports)
        self.states = len(plant.states)
        self.all_states = (1 << self.states) - 1
        self.all_pins = (1 << self.pins) - 1
        self._schemas = {}
        self._cache = {}
        self._cubes = None
        self._columns = {}
        self.problems = []
        self.words = 0

    @property
    def compressed(self):
        return self._cubes is not None

    def _compile(self, kind):
        """Keep direct transcripts unchanged. Factor only after the first overflow."""
        if kind != "overlap" and self.pins * len(self.plant.moves) > 65536:
            raise Limit("Too many tap and move combinations to certify a capture transfer")
        direct = self._schemas.get(kind)
        if direct is None:
            net, layout = template(self.plant.moves, self.states, self.pins, kind)
        else:
            net, layout, _ = direct
        if self.factor and self.compressed and kind in ("pre", "post"):
            proposal, fields = template(self.plant.moves, self.states, self.pins, kind, compact=True)
            require(
                fields == layout and proposal.inputs == net.inputs,
                "Factoring changed the meaning of a transfer input",
            )
            # The cost minimizes subproducts in one restricted family.
            # Compare actual graphs too. The original can be smaller.
            if len(proposal.gates) < len(net.gates):
                net = proposal
        self._schemas[kind] = net, layout, 2 * len(net.gates) + len(net.seeds) + 5

    def checked(self, kind, *args):
        self.requests += 1
        if self.budget is not None and self.requests % 1024 == 0:
            self.budget.remaining()
        key = (kind, *args)
        if key in self._cache:
            return self._cache[key]
        if kind not in self._schemas:
            self._compile(kind)
        result = self.evaluate(kind, *args)
        if self._cubes is None and (
            self.words + self._schemas[kind][2] > MAX_WORDS or len(self.problems) >= MAX_TRANSFERS
        ):
            # Every direct question is still in the exact cache. Replace
            # them all with universal questions before trying the new one.
            self._cubes = {}
            for direction in ("pre", "post"):
                if self.factor and direction in self._schemas:
                    self._compile(direction)
            self.problems.clear()
            self.words = 0
            for (old, *values), answer in self._cache.items():
                self._record(old, values, answer)
        self._record(kind, args, result)
        if len(self._cache) >= MAX_TRANSFERS:
            self._cache.clear()  # Bounded memoization. Proven cubes stay present.
        self._cache[key] = result
        return result

    def _covered(self, kind, args, result):
        # Bit j names question j. Keep a question only if its output is
        # the proposed result and each seed is free or the actual value.
        candidates = self._cubes.get((kind, result), 0)
        if not candidates:
            return False
        for v, field in zip(args, self._columns[kind], strict=True):
            for bit, column in enumerate(field):
                candidates &= column[v >> bit & 1]
                if not candidates:
                    return False
        # Independently check the winning index against the exact question
        # Rattle will receive. A faulty column or key must never certify a
        # different input, graph, or output. No gate evaluation occurs here.
        j = (candidates & -candidates).bit_length() - 1
        problem = self.problems[j]
        net, layout, _ = self._schemas[kind]
        require(
            problem.gates is net.gates
            and problem.root == net.root
            and covers(problem.seeds, args, result, layout),
            "Transfer index names a question that does not cover this request",
        )
        return True

    def _record(self, kind, args, result):
        net, layout, cost = self._schemas[kind]
        require(
            all(0 <= v < 1 << n for v, n in zip((*args, *result), layout, strict=True)),
            "Capture mask exceeds the transfer width",
        )
        if self._cubes is not None and self._covered(kind, args, result):
            return
        if self.words + cost > MAX_WORDS or len(self.problems) >= MAX_TRANSFERS:
            raise Limit(
                "Too many distinct capture transfers. Shorten the trace or reduce the tap menu."
            )
        self.words += cost
        pins = self._support(kind, args, result) if self._cubes is not None else ()
        seeds = [0, 1]
        for j, (value, size) in enumerate(zip((*args, *result), layout, strict=True)):
            fixed = pins[j] if j < len(pins) else -1
            seeds.extend(value >> i & 1 if fixed >> i & 1 else 2 for i in range(size))
        index = len(self.problems)
        self.problems.append(
            Problem(f"Capture {kind} {index}", net.inputs, seeds, net.gates, net.root, [0])
        )
        if self._cubes is not None:
            idx = 1 << index
            key = kind, result
            self._cubes[key] = self._cubes.get(key, 0) | idx
            if kind not in self._columns:
                self._columns[kind] = [[[0, 0] for _ in range(w)] for w in layout[: len(args)]]
            incoming = iter(seeds[2:])
            for field in self._columns[kind]:
                for column in field:
                    seed = next(incoming)
                    if seed != 1:
                        column[0] |= idx
                    if seed != 0:
                        column[1] |= idx
            require(self._covered(kind, args, result), "Input outside its transfer certificate")

    def _support(self, kind, args, result):
        """Propose pinned bits. Rattle must close the original graph for all other bits."""
        if kind == "overlap":
            front, a, b = args
            # One shared state witnesses a hit. For an empty intersection,
            # keep the event mask and the front bits it selects.
            x, y = front & a, front & b
            u, v = x & -x or a, y & -y or b
            return u | v, u if x else -1, v if y else -1
        if kind not in ("pre", "post"):
            return (-1,) * len(args)
        known, observed, active = args
        seen = [0, 0]
        zero = reject = states = 0
        for s, w, e, d, _ in self.plant.moves:
            if kind == "pre":
                s, d = d, s
            different = observed ^ w
            mismatch = known & different
            if result[e] >> d & 1:
                # Pin one witness per positive output. A matching row
                # stays enabled if disagreements stay unmeasured and
                # the other observed values stay fixed.
                if not mismatch and active >> s & 1 and not (seen[e] >> d & 1):
                    seen[e] |= 1 << d
                    states |= 1 << s
                    zero |= different
            elif not mismatch:
                states |= 1 << s
            elif states >> s & 1 and not (active >> s & 1):
                # This source has already been pinned inactive.
                continue
            elif not (reject & mismatch):
                # For each other row to a zero output, preserve one
                # known mismatch, reusing earlier exclusions if possible.
                reject |= mismatch & -mismatch
        return zero | reject, (self.all_pins ^ zero if any(result) else 0) | reject, states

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
