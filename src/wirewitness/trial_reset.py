"""Recognize invalid payload state without assuming a register initializer.

When a guard is inactive, canonicalize its payload to zero. Search is
heuristic. Replay checks legality, the actual observation and the normalized
next state on the *unrestricted* dormant slice, even before reachability.
This does not add reset logic to the circuit.
"""

from __future__ import annotations

from . import reach
from .logic import FALSE, TRUE, Graph
from .obligations import Network
from .rtl import guarded_read
from .solver import Oracle
from .spec import integer, require


class Mask:
    def __init__(self, registers, record):
        require(
            isinstance(record, dict) and set(record) == {"enable", "active", "payload"},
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
        self.record = record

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

    def question(self, w, registers):
        """Compare two copies at the same command. Active is the identity."""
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
        agrees = n.all(
            n.inv(n.xor(a, b)) for a, b in zip(ordinary[1:], canonical[1:], strict=True) if a != b
        )
        legal = n.inv(n.xor(ordinary[0], canonical[0])) if ordinary[0] != canonical[0] else 1
        safe = n.land(legal, n.nand(ordinary[0], n.inv(agrees)))
        return n.problem(
            "Invalid payload preserves legality, pins, event and normalized successor", n.inv(safe)
        )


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
