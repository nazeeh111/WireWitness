"""Prove enabled writes independent of lowered X on unused ports.

Only a register with a direct hold arm is eligible. A successful local
simplification is necessary even for exploration. Checked results also
include the unreduced variation flag and a separate comparison against
the actual update with fresh Boolean inputs at every X occurrence.
"""

from .common import Limit
from .definedness import GateGraph, lift
from .logic import FALSE, TRUE, Graph
from .obligations import Network
from .rtl import _Unknown
from .spec import require


class Write:
    def __init__(self, c, q):
        self.q = q
        self.label = c.labels.get(q, str(q))
        self.xs = 0
        raw = self.raw = GateGraph()
        self.leaves = {}
        seen = {}

        def expand(wire):
            if wire == "x":
                # Do not identify two undefined ports with each other,
                # even if their JSON strings are identical.
                self.xs += 1
                return (FALSE, TRUE), raw.var(f"undefined:{self.xs}")
            if wire in ("0", "1"):
                v = TRUE if wire == "1" else FALSE
                return (v, FALSE), v
            if wire in seen:
                return seen[wire]
            if wire in c.gates:
                kind, inputs = c.gates[wire]
                nodes = [expand(i) for i in inputs]
                pair = lift(raw, kind, *(rails for rails, _ in nodes))
                direct = [literal for _, literal in nodes]
                if kind in ("$_MUX_", "$_NMUX_"):
                    a, b, s = direct
                    v = raw.mux(s, b, a)
                    if kind == "$_NMUX_":
                        v = -v
                else:
                    v = c.gate(kind, *direct, graph=raw)
            elif wire in c.ff or (wire in c.inputs and wire != c.clk):
                name = f"step:{wire}"
                self.leaves[name] = wire
                v = raw.var(name)
                pair = v, FALSE
            else:
                raise _Unknown("Unknown or high-impedance write input")
            seen[wire] = pair, v
            return seen[wire]

        (value, self.flag), self.actual = expand(c.ff[q])
        self.repr = Graph()
        self.result, possible = self.repr.import_from(raw, [value, self.flag], {})
        if not self.xs or possible != FALSE:
            raise _Unknown(f"Unknown or high-impedance value may affect write to {self.label}")
        if len(raw.names) > 512:
            raise Limit("Write check exceeds 512 binary inputs")

    def at(self, c, t):
        # Read the original state and inputs of this edge. Never substitute
        # a representative for an internal signal or another time's X.
        refs = {name: c.read(wire, t) for name, wire in self.leaves.items()}
        (result,) = c.graph.import_from(
            self.repr, [self.result], {i: refs[name] for i, name in self.repr.names.items()}
        )
        return result

    def problem(self):
        net = Network(dict.fromkeys(self.raw.names.values(), 2))

        def lower(g, refs):
            return net.lower(g, refs, {i: net.wire[name] for i, name in g.names.items()})

        flag, actual = lower(self.raw, [self.flag, self.actual])
        (candidate,) = lower(self.repr, [self.result])
        same = net.inv(net.xor(candidate, actual))
        invalid = net.inv(net.land(net.inv(flag), same))
        return net.problem(f"All X completions agree on write to {self.label} (Q{self.q})", invalid)


def bind(c, other, *, display=False):
    """Each circuit expands its own netlist. Share only identical questions."""
    require(c.writes is not None and c.design is other.design, "Different write models")
    for wire, model in other.writes.items():
        if wire not in c.writes:
            require(not display, "A display signal requires a separate check of an unrelated write")
            c.writes[wire] = Write(c, wire)
        require(c.writes[wire].problem() == model.problem(), "Different write equations")


def attach(c, problems):
    if not c.writes:
        return {}
    rows = []
    for wire, model in sorted(c.writes.items()):
        rows.append(
            {"register": model.label, "wire": wire, "x_inputs": model.xs, "question": len(problems)}
        )
        question = Write(c, wire).problem()
        require(question == model.problem(), "Write equation changed during import")
        problems.append(question)
    return {"write_checks": rows}
