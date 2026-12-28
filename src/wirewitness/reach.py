"""Exact reset reachability for small, finite control state.

A table needs evidence in both directions. Every listed state has a
concrete reset or predecessor edge, with a strictly earlier parent. No
reset or allowed step can lead outside the table. SAT proposes the table
and plays no role during replay.
"""

from __future__ import annotations

from dataclasses import replace

from .common import Limit, canonical
from .logic import FALSE, TRUE, bit
from .rtl import Circuit, guarded_read
from .solver import Oracle
from .spec import integer, require

MAX_BITS = 64
MAX_STATES = 128
FIELD = "reachability"


def code(values, wires):
    return sum(int(bit(values, ref)) << i for i, ref in enumerate(wires))


def signed(refs, state):
    return [ref if (state >> i) & 1 else -ref for i, ref in enumerate(refs)]


def contains(g, refs, states):
    """Membership decision diagram for the host's window restriction."""

    def branch(k, words):
        if not words:
            return FALSE
        if len(words) == 1 << k:
            return TRUE
        lo = [n for n in words if not (n >> (k - 1)) & 1]
        hi = [n for n in words if (n >> (k - 1)) & 1]
        return g.mux(refs[k - 1], branch(k - 1, hi), branch(k - 1, lo))

    return branch(len(refs), states)


class Transition:
    """Use a separate graph for the reset image and for a normal edge."""

    def __init__(self, w, registers, reset, *, mask=None):
        c = Circuit(w.circuit.design, replace(w.spec, start="reset" if reset else "any"))
        self.graph = g = c.graph
        self.before = [] if reset else [guarded_read(c, q, 0) for q in registers]
        self.after = [guarded_read(c, q, 0 if reset else 1) for q in registers]
        if mask is not None:
            self.after = mask.project(g, self.after)
        self.allow = TRUE if reset else g.all(e.predicate(c, 0) for e in w.constraints)
        self.reset = reset

    def extend(self, budget, index, rows):
        g = self.graph
        admitted, fresh = (TRUE if self.reset else FALSE), TRUE
        with Oracle(g, budget) as sat:
            represented = 0
            while True:
                for row in rows[represented:]:
                    n = row["state"]
                    admitted = g.lor(admitted, g.all(signed(self.before, n)))
                    fresh = g.land(fresh, -g.all(signed(self.after, n)))
                represented = len(rows)
                if not sat.sat([self.allow, admitted, fresh]):
                    return
                if represented >= MAX_STATES:
                    raise Limit(f"More than {MAX_STATES} reachable states. No reachability verdict.")
                model = sat.model()
                values = g.evaluate(model)
                n = code(values, self.after)
                require(n not in index, "The state oracle repeated an excluded successor")
                parent = None if self.reset else index[code(values, self.before)]
                index[n] = represented
                rows.append({"state": n, "parent": parent, "model": model})

    def circuit(self, fixed):
        from .obligations import Network

        g = self.graph
        n = Network({name: int(fixed.get(name, 2)) for name in g.names.values()})
        allowed, *targets = n.lower(
            g, [self.allow, *self.after], {k: n.wire[name] for k, name in g.names.items()}
        )
        return n, allowed, targets

    @staticmethod
    def matches(n, refs, state):
        return n.all(x if state & (1 << i) else n.inv(x) for i, x in enumerate(refs))

    def witness(self, number, row, states):
        model = row["model"]
        require(
            isinstance(model, dict)
            and set(model) == set(self.graph.names.values())
            and all(type(v) is bool for v in model.values()),
            "Incomplete transition witness",
        )
        n, allowed, targets = self.circuit(model)
        conditions = [allowed, self.matches(n, targets, row["state"])]
        if not self.reset:
            refs = [n.wire[self.graph.names[k]] for k in self.before]
            conditions.append(self.matches(n, refs, states[row["parent"]]))
        return n.problem(f"Reach entry {number}", n.inv(n.all(conditions)))

    def closure(self, states, number=None):
        fixed = {}
        if not self.reset:
            fixed = {self.graph.names[k]: (states[number] >> j) & 1 for j, k in enumerate(self.before)}
        n, allowed, targets = self.circuit(fixed)
        # Direct equality against every row is deliberately independent of
        # the decision diagram and incremental blocking used in discovery.
        missed = n.all(n.inv(self.matches(n, targets, state)) for state in states)
        label = "All reset successors included" if self.reset else f"Closure from entry {number}"
        return n.problem(label, n.land(allowed, missed))


class Domain:
    def __init__(self, w, record, budget, *, registers=None, mask=None):
        self.registers = registers = sorted(w.circuit.ff if registers is None else registers)
        if len(registers) > MAX_BITS:
            raise Limit(f"Reachability supports at most {MAX_BITS} register bits. No verdict.")
        reset = Transition(w, registers, True, mask=mask)
        step = Transition(w, registers, False, mask=mask)
        self.reset_independent = not any(k.startswith("q:") for k in reset.graph.names.values())
        if record is None:
            require(budget is not None, "No reset-closure certificate")
            rows, index = [], {}
            reset.extend(budget, index, rows)
            step.extend(budget, index, rows)
            record = {"registers": registers, "rows": rows}
        require(
            isinstance(record, dict)
            and set(record) == {"registers", "rows"}
            and canonical(record["registers"]) == canonical(registers),
            "Wrong register order in reachability table",
        )
        self.record = record
        self.rows = rows = record["rows"]
        require(isinstance(rows, list) and 0 < len(rows) <= MAX_STATES, "Invalid state count")
        self.states, self.depths, self.problems = [], [], []
        for i, row in enumerate(rows):
            require(
                isinstance(row, dict) and set(row) == {"state", "parent", "model"},
                "Invalid reachability row",
            )
            n = integer(row["state"], "state", 0, (1 << len(registers)) - 1)
            require(n not in self.states, "Duplicate state in reachability table")
            parent = row["parent"]
            if parent is not None:
                integer(parent, "predecessor", 0, i - 1)
            transition = reset if parent is None else step
            self.problems.append(transition.witness(i, row, self.states))
            self.depths.append(0 if parent is None else self.depths[parent] + 1)
            self.states.append(n)
        self.problems.append(reset.closure(self.states))
        self.problems.extend(step.closure(self.states, i) for i in range(len(rows)))
        refs = [guarded_read(w.circuit, q, 0) for q in registers]
        # Only trials can pass a mask. The normalized state is a
        # representative, not necessarily an actual flop assignment.
        if mask is not None:
            self.problems.extend(mask.questions(w, registers, budget))
            refs = mask.project(w.graph, refs)
        self.mask = mask
        self.member = contains(w.graph, refs, self.states)

    def path(self, model):
        state = sum(int(model[f"q:{q}"]) << i for i, q in enumerate(self.registers))
        if self.mask is not None and (state >> self.mask.enable & 1) != self.mask.active:
            state &= ~sum(1 << i for i in self.mask.payload)
        require(state in self.states, "Execution starts outside the reachable set")
        i = self.states.index(state)
        path = []
        while i is not None:
            path.append(i)
            i = self.rows[i]["parent"]
        return path[::-1]

    def summary(self):
        return {
            "register_bits": len(self.registers),
            "reachable_states": len(self.states),
            "max_witness_steps": max(self.depths),
            "reset_independent": self.reset_independent,
        }


def discover(w, budget):
    if w.spec.start == "reachable" and w.domain is None:
        w.domain = Domain(w, None, budget)
        w.legal = w.graph.land(w.legal, w.domain.member)


def evidence(w):
    return {FIELD: w.domain.record} if w.domain else {}


def bind(w, record):
    """Attach only a provided certificate in replay. Never call discovery."""
    if w.spec.start == "reachable":
        require(FIELD in record and record[FIELD] is not None, "Missing reset-closure certificate")
        if w.domain is None:
            w.domain = Domain(w, record[FIELD], None)
            w.legal = w.graph.land(w.legal, w.domain.member)
        require(canonical(record[FIELD]) == canonical(w.domain.record), "Different state certificate")
        return list(w.domain.problems)
    require(FIELD not in record, "Unexpected state table for the specified start mode")
    return []


def summary(w):
    return {FIELD: w.domain.summary()} if w.domain else {}
