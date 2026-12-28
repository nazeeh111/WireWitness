"""Recognize invalid payload state without assuming a register initializer.

When a guard is inactive, canonicalize its payload to zero. Search is
heuristic. Replay checks legality, the actual observation and the normalized
next state on the *unrestricted* dormant slice, even before reachability.
This does not add reset logic to the circuit.
"""

from __future__ import annotations

from . import proposal, reach
from .common import Limit
from .logic import FALSE, TRUE, Graph
from .obligations import Network
from .rtl import guarded_read
from .solver import Oracle
from .spec import integer, require


class Mask:
    def __init__(self, registers, record):
        require(
            isinstance(record, dict)
            and set(record) - {"per_output"} == {"enable", "active", "payload"}
            and record.get("per_output", True) is True,
            "Malformed reset projection",
        )
        enable, payload = record["enable"], record["payload"]
        require(
            type(enable) is int
            and enable in registers
            and isinstance(payload, list)
            and 0 < len(payload) < len(registers)
            and all(type(q) is int and q in registers for q in payload)
            and payload == sorted(set(payload))
            and enable not in payload,
            "Invalid enable or payload registers",
        )
        self.enable = registers.index(enable)
        self.payload = [registers.index(q) for q in payload]
        self.active = integer(record["active"], "valid level", 0, 1)
        self.record = dict(record)

    def project(self, graph, after):
        result = list(after)
        enable = after[self.enable]
        for i in self.payload:
            result[i] = graph.land(after[i], enable if self.active else -enable)
        return result

    def compatible(self, w, registers, budget):
        """Test one candidate with a temporary graph. No solver on replay."""
        before, roots = _signals(w, registers)
        g = Graph()
        off = {before[self.enable]: FALSE if self.active else TRUE}
        original = g.import_from(w.graph, roots, dict(off))
        cleared = g.import_from(w.graph, roots, {**off, **{before[i]: FALSE for i in self.payload}})
        for row in (original, cleared):
            row[-len(registers) :] = self.project(g, row[-len(registers) :])
        differs = g.any(g.xor(a, b) for a, b in zip(original[1:], cleared[1:], strict=True))
        bad = g.lor(g.xor(original[0], cleared[0]), g.land(original[0], differs))
        if abs(bad) == TRUE:
            return bad == FALSE
        with Oracle(g, budget) as sat:
            return not sat.sat([bad])

    def _copies(self, w, registers):
        """Use the same inputs for both copies, including the fixed dormant flag."""
        before, roots = _signals(w, registers)
        g = w.graph
        n = Network(
            {name: 1 - self.active if k == before[self.enable] else 2 for k, name in g.names.items()}
        )
        left = {k: n.wire[name] for k, name in g.names.items()}
        right = {**left, **{before[i]: 0 for i in self.payload}}
        ordinary, canonical = (n.lower(g, roots, x) for x in (left, right))
        # Each copy is projected with its own successor enable. Never
        # assume that the two successors share the same control bits.
        base = len(roots) - len(registers)
        for row in (ordinary, canonical):
            flag = row[base + self.enable]
            for i in self.payload:
                row[base + i] = n.land(row[base + i], flag if self.active else n.inv(flag))
        return n, ordinary, canonical

    def question(self, w, registers):
        """Original single question. Retained exactly for old transcripts."""
        return _combined(*self._copies(w, registers))

    def questions(self, w, registers, budget):
        """Check each output separately when one split tree would mix many cones."""
        n, actual, cleared = self._copies(w, registers)
        if "per_output" in self.record:
            # A declared proof format must replay exactly, even when too large.
            return _separate(n, actual, cleared, len(registers), budget)
        # A full binary split over 16 independent bits has 131071 nodes.
        # Try factoring only during discovery. Large shared cones can
        # still be cheaper to check together.
        if (
            budget is not None
            and n.seeds.count(2) >= 16
            and sum(x != y for x, y in zip(actual, cleared, strict=True)) >= 16
        ):
            try:
                result = _separate(n, actual, cleared, len(registers), budget)
            except _SplitSize:
                # Rebuild without any gates appended during the failed attempt.
                return [self.question(w, registers)]
            self.record["per_output"] = True
            return result
        return [_combined(n, actual, cleared)]


def _combined(n, ordinary, canonical):
    agrees = n.all(
        n.inv(n.xor(a, b)) for a, b in zip(ordinary[1:], canonical[1:], strict=True) if a != b
    )
    legal = n.inv(n.xor(ordinary[0], canonical[0])) if ordinary[0] != canonical[0] else 1
    safe = n.land(legal, n.nand(ordinary[0], n.inv(agrees)))
    return n.problem(
        "Invalid payload preserves legality, pins, event and normalized successor", n.inv(safe)
    )


def _cone(n, root, label):
    """Copy the full fan-in without constant folding or changing input numbers."""
    count = len(n.seeds)
    pending = [root]
    used = set()
    while pending:
        ref = pending.pop()
        if ref >= count and ref not in used:
            used.add(ref)
            pending.extend(n.gates[ref - count])
    local = Network(dict(zip(n.inputs[2:], n.seeds[2:], strict=True)))
    refs = {i: i for i in range(count)}
    for ref in sorted(used):
        a, b = n.gates[ref - count]
        refs[ref] = local.nand(refs[a], refs[b])
    return local.problem("Invalid payload preserves " + label, refs[root])


class _SplitSize(Limit):
    """The optional split would duplicate too many gates."""


def _separate(n, actual, cleared, count, budget):
    # Reconstruct the entire output list, independent of the saved proof.
    # Legality must agree unconditionally. Every other bit is compared
    # under the original legal predicate, including both successor enables.
    labels = ["legality", "event"]
    labels.extend(f"pin {i}" for i in range(len(actual) - 2 - count))
    labels.extend(f"normalized successor {i}" for i in range(count))
    questions = []
    size = 0
    for i, (x, y, label) in enumerate(zip(actual, cleared, labels, strict=True)):
        if x == y and i != 0:
            continue
        mismatch = n.xor(x, y) if x != y else 0
        root = n.land(actual[0], mismatch) if i else mismatch
        q = _cone(n, root, label)
        size += len(q.gates) + len(q.seeds)
        if size > 1 << 19:
            raise _SplitSize("Reset projection exceeds the split proof size limit. No verdict.")
        questions.append(q)
    if budget is not None:
        for q in questions:
            graph = len(q.seeds), q.gates, (q.root, 0, 1)
            q.advice = proposal.propose(graph, proposal.priority(graph), budget, size, fixed=q.seeds)
    return questions


def _signals(w, registers):
    before = [guarded_read(w.circuit, q, 0) for q in registers]
    after = [guarded_read(w.circuit, q, 1) for q in registers]
    return before, [w.legal, w.event, *(t.ref for t in w.all_taps), *after]


def discover(w, registers, budget):
    """Try a shared valid bit for the nonconstant part of the reset image."""
    reset = reach.Transition(w, registers, True)
    bits = dict(zip(registers, reset.after, strict=True))
    payload = [q for q, x in bits.items() if abs(x) != TRUE]
    if payload:
        for enable, x in bits.items():
            if abs(x) != TRUE:
                continue
            mask = Mask(registers, {"enable": enable, "active": int(x == FALSE), "payload": payload})
            if mask.compatible(w, registers, budget):
                return mask
    return None
