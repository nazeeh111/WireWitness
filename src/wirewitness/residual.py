"""Translate a submitted window-memory certificate to native Boolean goals.

Discovery may change freely. Replay uses only the signed detector, the
submitted DAGs, concrete tape representatives and a classification tree.
The host checks structural bounds and assembles questions. Rattle checks
the actual encoder identities and every required Boolean response.
"""

from __future__ import annotations

from .common import Limit
from .obligations import Network
from .residual_search import MAX_NODES, MAX_STATES, discover
from .spec import integer, require


def _list(value, low, high, field):
    require(isinstance(value, list) and low <= len(value) <= high, f"Invalid {field} length")
    return value


def _dag(nodes, terminals, slots, roots):
    """Check topological order, strict slot order, terminal bounds and usage."""
    _list(nodes, 0, MAX_NODES, "decision graph")
    for i, node in enumerate(nodes):
        slot, low, high = _list(node, 3, 3, "decision node")
        integer(slot, "input slot", 0, slots - 1)
        for ref in (low, high):
            integer(ref, "branch reference", -terminals, i - 1)
            require(ref < 0 or nodes[ref][0] > slot, "Decision slots out of order")
    used = {integer(x, "root", -terminals, len(nodes) - 1) for x in roots}
    for i in reversed(range(len(nodes))):
        require(i in used, "Unused node in memory certificate")
        used.update(nodes[i][1:])


def _paths(record, k, h, width):
    """For each leaf, derive its required query answers without evaluating any."""

    def words(tape, length):
        for w in _list(tape, length, h, "sample sequence"):
            integer(w, "sample", 0, (1 << width) - 1)

    for row in _list(record["representatives"], k, k, "representatives"):
        words(row, h)
    tests = _list(record["tests"], k - 1, k - 1, "tests")
    entries = set()
    for i, row in enumerate(tests):
        stimuli, low, high = _list(row, 3, 3, "test")
        words(stimuli, 1)
        for ref in (low, high):
            integer(ref, "test reference", -k, i - 1)
            require(ref not in entries, "Repeated classification branch")
            entries.add(ref)
    # Each non-root test and each state occurs once. The root of the
    # one-state case is leaf ~0. Every query restarts at the original tape.
    paths = {}
    queue = [(len(tests) - 1, [])]
    while queue:
        ref, path = queue.pop()
        if ref < 0:
            paths[~ref] = path
        else:
            words_in, low, high = tests[ref]
            queue.append((low, [*path, (words_in, 0)]))
            queue.append((high, [*path, (words_in, 1)]))
    require(len(paths) == k, "Missing state in classification tree")
    return paths


def _mux(net, select, low, high):
    if low == high:
        return low
    return net.nand(net.nand(net.inv(select), low), net.nand(select, high))


def _bits(value, size):
    return [value >> j & 1 for j in range(size)]


def _read(net, nodes, roots, inputs, bits):
    """Translate terminal-valued decisions into little-endian Boolean vectors."""
    values = []

    def value(ref):
        return values[ref] if ref >= 0 else _bits(~ref, bits)

    for slot, low, high in nodes:
        values.append(
            [_mux(net, inputs[slot], a, b) for a, b in zip(value(low), value(high), strict=True)]
        )
    return [value(ref) for ref in roots]


def _select(net, code, rows):
    # A spare physical pattern uses the behavior of state zero.
    choices = rows + [rows[0]] * ((1 << len(code)) - len(rows))
    for bit in code:
        choices = [
            [_mux(net, bit, a, b) for a, b in zip(x, y, strict=True)]
            for x, y in zip(choices[::2], choices[1::2], strict=True)
        ]
    return choices[0]


class Memory:
    """A total decoder's steady data state, separate from startup and sticky."""

    def __init__(self, detector, pins, fill, budget, record=None, *, counter=False):
        self.width = width = len(pins)
        self.h = h = max((p["oldest"] for p in pins), default=0)
        require(0 <= h <= fill, "Fill shorter than the data window")
        require([p["index"] for p in pins] == list(range(width)), "Invalid probe order")
        if (h + 1) * width > 512 or h > 128:
            raise Limit("Data minimization exceeds the direct window size")
        self.detector = detector
        self.columns = {
            f"{p['net']}@{age}": age * width + p["index"] for age in range(h + 1) for p in pins
        }
        require(
            len(self.columns) == (h + 1) * width
            and all(
                detector.graph.names[k] in self.columns
                for k in detector.graph.cone([detector.root])
                if k in detector.graph.names
            ),
            "Window pin order disagrees with the detector",
        )
        searching = record is None
        require(
            type(counter) is bool and (searching or not counter),
            "Replay uses the counter descriptor in the certificate",
        )
        if searching:
            record = discover(detector, pins, budget)
        require(
            isinstance(record, dict)
            and set(record) - {"counter", "identity"}
            == {"initial", "step", "roots", "encoder", "tests", "representatives"},
            "Invalid window state certificate",
        )
        self.record = record
        roots = _list(record["roots"], 1, MAX_STATES, "state roots")
        self.k = k = len(roots)
        self.bits = (k - 1).bit_length()
        self.initial = integer(record["initial"], "initial code", 0, k - 1)
        self.encoder = _list(record["encoder"], 0, MAX_NODES, "encoder")
        _dag(self.encoder, k, h * width, [len(self.encoder) - 1])
        _dag(record["step"], 2 * k, width, roots)
        paths = _paths(record, k, h, width)
        work = (k + 1) * self.bits * len(self.encoder) + sum(map(len, paths.values())) * len(
            detector.graph.nodes
        )
        if work > 5_000_000:
            raise Limit("Window certificate exceeds the classification work bound")
        keep = set(range(self.width))
        keep.update(self.columns[k] for k in self.detector.graph.names.values() if k in self.columns)
        # A million raw words versus at most 4096 remaining assignments.
        # Preserve the exact question of all existing bundles on replay.
        if searching and len(self.columns) >= 20 and len(keep) <= 12:
            record["identity"] = "paired"
        if "identity" in record:
            require(record["identity"] == "paired" and len(keep) <= 12, "Invalid identity projection")
            identity = self._paired(keep, budget)
        else:
            identity = self._identity()
            if searching:
                self._advise(identity, budget)
        self.problems = [identity, self._claims(paths, budget)]
        if counter or "counter" in record:
            from . import residual_counter

            if counter and (proposal := residual_counter.discover(self)) is not None:
                record["counter"] = proposal
            if "counter" in record:
                self.problems.append(residual_counter.problem(self, record["counter"]))
        budget.remaining()

    def stats(self):
        return {
            "data_states": self.k,
            "data_bits": self.bits,
            "minimum_for": "total_detector",
            **({"counter": self.record["counter"]} if "counter" in self.record else {}),
            "separating_tests": len(self.record["tests"]),
        }

    def _encode(self, net, values):
        return _read(net, self.encoder, [len(self.encoder) - 1], values, self.bits)[0]

    def _reference(self, net, values):
        d = self.detector
        inputs = {
            i: values[self.columns[name]] for i, name in d.graph.names.items() if name in self.columns
        }
        return net.lower(d.graph, [d.root], inputs)[0]

    @staticmethod
    def _advise(identity, budget):
        """Propose a split tree if unused ages would dominate native search.

        Keep the original question unchanged, including its free tape. A
        proposal has to close under Rattle. Replay needs no proposal engine.
        """
        from . import proposal

        n = len(identity.seeds)
        if n <= 16:
            return
        network = n, identity.gates, (identity.root, 0, 1)
        order = proposal.priority(network)
        # Four unused positions can replicate a subtree sixteen times.
        if n - 2 - len(order) >= 4:
            identity.advice = proposal.propose(network, order, budget, n + len(identity.gates))

    def _paired(self, keep, budget):
        """Eliminate tape-only inputs from the discrepancy, never from the detector.

        Pair two reads of the same ordered DAG, one with and one without
        the newest word. At equal slots, advance BOTH with the same bit.
        Unretained slots occur only in the two reads. Such a slot cannot
        recur below either child, so OR over its two subproblems is exactly
        existential projection. The root is false on every retained input
        iff the original discrepancy is false on every full tape.
        """
        nodes = self.encoder
        net = Network({name: 2 for name, j in self.columns.items() if j in keep})
        tape = [None] * len(self.columns)
        for name, j in self.columns.items():
            if j in keep:
                tape[j] = net.wire[name]
        rows = _read(net, self.record["step"], self.record["roots"], tape[: self.width], self.bits + 1)
        event = self._reference(net, tape)
        memo = {}

        def visit(a, b):
            key = a, b
            if key in memo:
                return memo[key]
            if a < 0 and b < 0:
                hit, *successor = rows[~a]
                same = net.matches(successor[::-1], ~b)
                bad = net.nand(net.inv(net.xor(hit, event)), same)
            else:
                i = nodes[a][0] + self.width if a >= 0 else len(tape)
                j = nodes[b][0] if b >= 0 else len(tape)
                low = visit(nodes[a][1] if i <= j else a, nodes[b][1] if j <= i else b)
                high = visit(nodes[a][2] if i <= j else a, nodes[b][2] if j <= i else b)
                slot = tape[min(i, j)]
                bad = (
                    net.nand(net.inv(low), net.inv(high))
                    if slot is None
                    else _mux(net, slot, low, high)
                )
            if len(memo) >= 32_768:
                raise Limit("Too many paired encoder decisions")
            if len(memo) % 256 == 0:
                budget.remaining()
            memo[key] = bad
            return bad

        root = visit(len(nodes) - 1, len(nodes) - 1)
        return net.problem("Projected window encoder preserves output and next code", root)

    def _identity(self):
        """No DUT assumptions. Demand output AND state equality on every bit vector."""
        # Native search takes free inputs in order. Keep all pins of the
        # current word together, then earlier samples from newest to oldest.
        net = Network(dict.fromkeys(self.columns, 2))
        tape = [0] * len(self.columns)
        for name, slot in self.columns.items():
            tape[slot] = net.wire[name]
        now = self._encode(net, tape[self.width :])
        later = self._encode(net, tape[: self.width * self.h])
        choices = _read(
            net, self.record["step"], self.record["roots"], tape[: self.width], self.bits + 1
        )
        actual = _select(net, now, choices)
        expected = [self._reference(net, tape), *later]
        ok = net.all(net.inv(net.xor(a, b)) for a, b in zip(actual, expected, strict=True))
        return net.problem("Window encoder preserves the output and next code", net.inv(ok))

    def _claims(self, paths, budget):
        """Every claimed code is reached and answers a unique set of tests."""
        net = Network({})
        facts = []

        def equal(inputs, word):
            facts.append(net.matches(inputs[::-1], word))

        equal(self._encode(net, [0] * (self.width * self.h)), self.initial)
        for code, history in enumerate(self.record["representatives"]):
            budget.remaining()
            tape = [bit for x in reversed(history) for bit in _bits(x, self.width)]
            equal(self._encode(net, tape), code)
            for experiment, answer in paths[code]:
                prefix = [bit for x in reversed(experiment) for bit in _bits(x, self.width)]
                hit = self._reference(net, prefix + tape)
                facts.append(hit if answer else net.inv(hit))
        return net.problem(
            "Zero tape, access witnesses and distinguishing continuations", net.inv(net.all(facts))
        )
