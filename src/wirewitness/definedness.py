"""Check noninterference of X at simultaneous arbitrary-entry endpoints."""

from . import proof, proposal
from .common import Error, Limit
from .logic import FALSE, TRUE, Graph
from .obligations import Network
from .rtl import _Unknown
from .spec import require


def lift(g, kind, lhs, rhs=None, control=None):
    """Track the all-zero substitution and whether some completion could differ.

    The representative alone is never sufficient evidence. All uses of this
    reader issue a separate obligation that the endpoint flag is false.
    """
    a, da = lhs
    if kind == "$_BUF_":
        return a, da
    if kind == "$_NOT_":
        return -a, da
    b, db = rhs
    if kind in ("$_ANDNOT_", "$_ORNOT_"):
        b = -b
    if kind in ("$_AND_", "$_NAND_", "$_ANDNOT_"):
        value = g.land(a, b)
        varies = g.lor(g.land(da, g.lor(b, db)), g.land(db, a))
    elif kind in ("$_OR_", "$_NOR_", "$_ORNOT_"):
        value = g.lor(a, b)
        varies = g.lor(g.land(da, g.lor(-b, db)), g.land(db, -a))
    elif kind in ("$_XOR_", "$_XNOR_"):
        value = g.xor(a, b)
        varies = g.lor(da, db)
    else:
        require(kind in ("$_MUX_", "$_NMUX_"), "Unsupported possibility gate")
        sel, ds = control
        value = g.mux(sel, b, a)
        varies = g.mux(sel, db, da)
        if ds != FALSE:
            varies = g.mux(ds, g.any([da, db, g.xor(a, b)]), varies)
    if kind in ("$_NAND_", "$_NOR_", "$_XNOR_", "$_NMUX_"):
        value = -value
    return value, varies


class GateGraph(Graph):
    """Keep symbolic products, even contradictions such as x AND (NOT x).

    Reuse identical gates and propagate Boolean constants. Leave all other
    reasoning about the flag to the native checker.
    """

    def land(self, a, b):
        if abs(a) == 1 or abs(b) == 1:
            return super().land(a, b)
        return self._add((a, b))

    def xor(self, a, b):
        return self.lor(self.land(a, -b), self.land(-a, b))

    def mux(self, s, yes, no):
        return self.lor(self.land(s, yes), self.land(-s, no))


class CheckedInputs:
    """Wrap only the outer reads, preserving ordinary recursive gate semantics.

    A possibly unknown internal value can be masked downstream. Nothing
    depending on a reachability or user assumption is used to discharge X.
    """

    def __init__(self, circuit):
        self.circuit = circuit
        self.raw = GateGraph()
        self._pairs = {}
        self.endpoints = {}

    def __getattr__(self, key):
        return getattr(self.circuit, key)

    def pair(self, wire):
        if wire == "x":
            return FALSE, TRUE
        if wire not in self._pairs:
            if wire in self.gates:
                kind, args = self.gates[wire]
                self._pairs[wire] = lift(self.raw, kind, *(self.pair(x) for x in args))
            else:
                ref = self.circuit.read(wire, 0)
                if abs(ref) != 1:
                    # With arbitrary entry and one sample, these leaves
                    # are primary inputs or current register bits.
                    require(ref in self.graph.names, "Invalid X-check leaf")
                    ref = self.raw.var(self.graph.names[ref])
                self._pairs[wire] = (ref, FALSE)
        return self._pairs[wire]

    def read(self, wire, t):
        if wire in self.endpoints and t == 0:
            return self.endpoints[wire][0]
        try:
            return self.circuit.read(wire, t)
        except _Unknown:
            if self.spec.start != "any" or t != 0 or type(wire) != int:
                raise
            value, flag = self.pair(wire)
            require(flag != TRUE, "Unknown or high-impedance endpoint remains possible")
            (value,) = self.graph.import_from(self.raw, [value], {})
            self.endpoints[wire] = (value, flag)
            return value

    def problems(self, budget=None):
        result = []
        g = self.raw
        for wire, (_, flag) in self.endpoints.items():
            keys = {i: g.names[i] for i in g.cone([flag]) if i in g.names}
            if len(keys) > 512:
                raise Limit("Unknown-independence question exceeds the native input limit")
            net = Network({name: 2 for name in keys.values()})
            mapping = {i: net.wire[k] for i, k in keys.items()}
            (root,) = net.lower(g, [flag], mapping)
            q = net.problem(f"No X can affect selected wire {wire}", root)
            if budget is not None and len(keys) > 6:
                # Ask for a proof of the constant zero function, using the
                # same active-cone strategy as direct detector verification.
                problem = (len(q.inputs), q.gates, (q.root, 0, 1))
                q.advice = proposal.propose(
                    problem, proposal.priority(problem), budget, len(q.inputs) + len(q.gates)
                )
            result.append(q)
        # Avoid planning from a provisional value before the reader has
        # proved it defined. The final bundle checks the same questions
        # again. Replay takes the saved trees and never suggests new ones.
        if result and budget is not None:
            try:
                trees = proof.check(result, timeout=budget.remaining())
            except Limit:
                raise
            except Error as error:
                labels = ", ".join(self.labels.get(p, str(p)) for p in self.endpoints)
                raise Error(
                    f"Could not rule out X at {labels}. No channel verdict. {error}"
                ) from error
            for q, tree in zip(result, trees, strict=True):
                q.advice = tree
        return result
