"""Untrusted discovery of a small Mealy machine for a total window decoder.

A signature is a tuple of Boolean functions, one for each output that can
still depend on the current tape. Build them together. Branch on old bits
before fresh bits, newest history first. The decision diagram need never
materialize a truth table over tape contents or current probe values.
"""

from __future__ import annotations

from .common import Limit
from .spec import require

MAX_STATES = 256
MAX_NODES = 4096
MAX_FUNCTIONS = 65536
MAX_PAIRS = 250000
MAX_WORK = 4_000_000


class Nodes:
    """Postorder DAG. Negative edges are complemented indices of terminals."""

    def __init__(self, limit=MAX_NODES):
        self.rows = []
        self.index = {}
        self.limit = limit

    def node(self, slot, low, high):
        if low == high:
            return low
        key = (slot, low, high)
        if key not in self.index:
            if len(self.rows) == self.limit:
                raise Limit(f"Decision diagram exceeds {self.limit:,} nodes. Omit --min-data.")
            self.index[key] = len(self.rows)
            self.rows.append(list(key))
        return self.index[key]

    def top(self, ref):
        return self.rows[ref][0] if ref >= 0 else float("inf")

    def split(self, ref, slot, high):
        return self.rows[ref][high + 1] if self.top(ref) == slot else ref

    def evaluate(self, ref, word):
        while ref >= 0:
            slot, low, high = self.rows[ref]
            ref = high if word >> slot & 1 else low
        return ~ref


ZERO, ONE = ~0, ~1


class Functions(Nodes):
    """Reduced ordered Boolean functions with a fixed variable order."""

    def __init__(self, budget):
        super().__init__(MAX_FUNCTIONS)
        self.products = {}
        self.complements = {ZERO: ONE, ONE: ZERO}
        self.budget = budget
        self.work = 0

    def charge(self, size=1):
        self.work += size
        if self.work > MAX_WORK:
            raise Limit("Window minimization exceeded its work limit. Omit --min-data.")
        if self.work % 1024 < size:
            self.budget.remaining()

    def inv(self, ref):
        if ref not in self.complements:
            self.charge()
            slot, low, high = self.rows[ref]
            other = self.node(slot, self.inv(low), self.inv(high))
            self.complements[ref] = other
            self.complements[other] = ref
        return self.complements[ref]

    def land(self, a, b):
        if a == b or b == ONE:
            return a
        if a == ONE:
            return b
        if ZERO in (a, b) or a == self.complements.get(b):
            return ZERO
        key = min(a, b), max(a, b)
        if key not in self.products:
            self.charge()
            slot = min(self.top(a), self.top(b))
            zero = self.land(self.split(a, slot, 0), self.split(b, slot, 0))
            one = self.land(self.split(a, slot, 1), self.split(b, slot, 1))
            if len(self.products) >= MAX_PAIRS:
                raise Limit("Too many Boolean products during window minimization")
            self.products[key] = self.node(slot, zero, one)
        return self.products[key]

    def root(self, detector, order):
        graph, root = detector.graph, detector.root
        refs = {1: ONE}

        def read(k):
            return refs[k] if k > 0 else self.inv(refs[-k])

        for i in graph.cone([root]):
            self.charge()
            term = graph.nodes[i]
            if isinstance(term, str):
                refs[i] = self.node(order[term], ZERO, ONE)
            else:
                refs[i] = self.land(read(term[0]), read(term[1]))
        return read(root)

    def distinguish(self, a, b):
        """One total assignment on which two reduced functions differ."""
        require(a != b, "Cannot separate equal signatures")
        result = 0
        while a >= 0 or b >= 0:
            slot = min(self.top(a), self.top(b))
            bit = int(self.split(a, slot, 0) == self.split(b, slot, 0))
            a, b = self.split(a, slot, bit), self.split(b, slot, bit)
            result |= bit << slot
        require(a != b, "Failed to separate two functions")
        return result


def partition(f, roots, now):
    """Return a classification of tapes by their joint future responses."""
    encoding = Nodes()
    classes = []
    known = {}

    def visit(signature, tape):
        if signature in known:
            return known[signature]
        f.charge(len(signature))
        slot = min(map(f.top, signature))
        if slot >= now:
            if len(classes) >= MAX_STATES:
                raise Limit(f"More than {MAX_STATES} window states. Omit --min-data.")
            point = ~len(classes)
            classes.append((signature, tape))
        else:
            low = visit(tuple(f.split(x, slot, 0) for x in signature), tape)
            high = visit(tuple(f.split(x, slot, 1) for x in signature), tape | (1 << slot))
            point = encoding.node(slot, low, high)
        known[signature] = point
        return point

    require(visit(roots, 0) == len(encoding.rows) - 1, "Invalid encoder root")
    return encoding, classes


def step(f, encoding, symbol, width, now, alarm, tape):
    """Zip the current alarm with the encoder applied to a shifted tape.

    At a fixed state only the incoming word varies. Encoder decisions past
    that first word can read the concrete representative directly.
    """
    known = {}

    def visit(answer, dest):
        key = (answer, dest)
        if key in known:
            return known[key]
        f.charge()
        source = f.top(answer) - now
        require(answer < 0 or 0 <= source < width, "Answer depends on a later sample")
        slot = min(source, encoding.top(dest))
        if slot >= width:
            state = encoding.evaluate(dest, tape << width)
            edge = ~((state << 1) | ~answer)
        else:
            low = visit(f.split(answer, now + slot, 0), encoding.split(dest, slot, 0))
            high = visit(f.split(answer, now + slot, 1), encoding.split(dest, slot, 1))
            edge = symbol.node(slot, low, high)
        known[key] = edge
        return edge

    return visit(alarm, len(encoding.rows) - 1)


def experiments(f, classes, width, now):
    """A classification tree, with each query starting at the original state."""
    result = []

    def branch(group):
        if len(group) == 1:
            return ~group[0]
        mid = len(group) // 2
        a, b = (classes[i][0] for i in group[mid - 1 : mid + 1])
        offset = next(j for j in range(len(a)) if a[j] != b[j])
        bits = f.distinguish(a[offset], b[offset])
        sides = [[], []]
        for i in group:
            sides[f.evaluate(classes[i][0][offset], bits)].append(i)
        require(all(sides), "Uninformative experiment")
        query = [(bits >> (now + t * width)) & ((1 << width) - 1) for t in range(offset + 1)]
        left, right = (branch(g) for g in sides)
        result.append([query, left, right])
        return len(result) - 1

    branch(range(len(classes)))
    return result


def discover(detector, pins, budget):
    width = len(pins)
    h = max((p["oldest"] for p in pins), default=0)
    now = width * h
    f = Functions(budget)
    taps = {
        p["net"] + "@" + str(age): (p["index"], age) for p in pins for age in range(p["oldest"] + 1)
    }

    def view(t):
        # Tapes run from age 1 to H. All fresh words are chronological,
        # starting at slot H*width. At t=H no original tape bits survive.
        order = {
            key: (age - 1 - t if age > t else h + t - age) * width + j
            for key, (j, age) in taps.items()
        }
        return f.root(detector, order)

    roots = tuple(view(t) for t in range(max(1, h)))
    encoding, classes = partition(f, roots, now)
    symbol = Nodes()
    outputs, access = [], []
    for signature, bits in classes:
        outputs.append(step(f, encoding, symbol, width, now, signature[0], bits))
        access.append([(bits >> (t * width)) & ((1 << width) - 1) for t in reversed(range(h))])
    return {
        "initial": 0,
        "encoder": encoding.rows,
        "step": symbol.rows,
        "roots": outputs,
        "representatives": access,
        "tests": experiments(f, classes, width, now),
    }
