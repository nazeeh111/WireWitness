"""Certify earlier copies of a freely variable binary event.

Reconstruct the active graph and roots from the project on every replay.
Each identity also gets a Rattle question on its original cone, keeping
the reset input explicit and every unrelated register unconstrained.
"""

from __future__ import annotations

from copy import copy

from .common import Limit, canonical
from .definedness import GateGraph
from .logic import FALSE, TRUE
from .obligations import Network
from .reach import Transition
from .rtl import guarded_read
from .solver import Oracle
from .spec import require

MAX_DEPTH = 512
MAX_INPUTS = 128


def _scope(ok, reason):
    if not ok:
        raise Limit(f"Cannot certify a delay line. {reason}")


def _chain(w, budget):
    """One ordered register per age. Multiple names can expose the same stage."""
    g = w.graph
    names = {f"q:{q}": q for q in w.circuit.ff}
    path, ages = [], []
    for tap in w.all_taps:
        steps, seen = [], set()
        ref = tap.ref
        while ref != w.event:
            budget.remaining()
            q = names.get(g.names.get(ref))
            _scope(q is not None, f"{tap.label} is not an unconditional copy of the event.")
            _scope(q not in seen, f"Feedback at {tap.label}.")
            _scope(len(steps) < MAX_DEPTH, f"{tap.label} exceeds {MAX_DEPTH} stages.")
            seen.add(q)
            steps.append(q)
            ref = guarded_read(w.circuit, q, 1)
        steps.reverse()
        k = min(len(path), len(steps))
        _scope(path[:k] == steps[:k], "Taps belong to different pipelines.")
        path.extend(steps[k:])
        ages.append(len(steps))
    return path, ages


def _leaves(g, refs):
    return [g.names[i] for i in g.cone(refs) if i in g.names]


def _drive(w, inputs, budget):
    """Propose one legal stimulus for each event value."""
    words = []
    with Oracle(w.graph, budget) as sat:
        for event in (-w.event, w.event):
            _scope(sat.sat([w.legal, event]), "Need both event values under the assumptions.")
            model = sat.model()
            words.append([int(model[name]) for name in inputs])
    return words


def _equation(raw, lhs, w, rhs, clear):
    """Compare two cones with shared leaves. Number distinct wires locally."""
    g = raw.graph
    reset = g.names[guarded_read(raw, w.circuit.rst, 0)]
    names = list(dict.fromkeys([*_leaves(w.graph, [rhs]), *_leaves(g, [lhs])]))
    _scope(len(names) <= 512, "A local equation exceeds 512 inputs.")
    values = [2] * len(names)
    if reset in names:
        names.remove(reset)
        names.insert(0, reset)
        values[0] = w.spec.active if clear else 1 - w.spec.active
    if clear and raw.async_init:
        # On the sampled reset edge only, every asynchronous Q is
        # already held at its reset value. A synchronous stage can
        # consume that Q even without its own reset mux.
        held = {f"q:{q}": int(v == TRUE) for q, v in raw.async_init.items()}
        values = [held.get(k, v) for k, v in zip(names, values, strict=True)]
    net = Network({f"x{i}": v for i, v in enumerate(values)})
    pos = {name: i + 2 for i, name in enumerate(names)}

    def lower(graph, ref):
        mapping = {k: pos[name] for k, name in graph.names.items() if name in pos}
        return net.lower(graph, [ref], mapping)[0]

    observed = lower(g, lhs)
    expected = lower(w.graph, rhs)
    return net.problem("Pipeline wire identity", net.xor(observed, expected))


class Line:
    """A projection onto a shift chain and the inputs defining the event."""

    def __init__(self, project, budget, saved=None):
        w = self.w = project.window
        s, c, g = w.spec, w.circuit, w.graph
        _scope(s.start == "reachable" and c.rst is not None, "Declare reset and start=reachable.")
        _scope(
            s.last == 0 and not any(a.storage or a.max_age is not None for a in s.candidates),
            "Use a current-cycle event and live probe groups.",
        )
        _scope(len(w.all_taps) <= 512, "The tap menu exceeds 512 distinct bits.")
        _scope(w.domain is None, "Use a fresh one-step model.")
        inputs = sorted(_leaves(g, (w.legal, w.event)))
        _scope(
            len(inputs) <= MAX_INPUTS and all(name.startswith("in:0:") for name in inputs),
            f"The event and assumptions must use at most {MAX_INPUTS} current input bits.",
        )
        stages, ages = _chain(w, budget)
        self.ages = tuple(ages)
        self.depth = len(stages)
        if saved is None:
            drives = _drive(w, inputs, budget)
        else:
            require(isinstance(saved, dict), "Invalid pipeline certificate")
            drives = saved.get("drive")
        require(
            isinstance(drives, list)
            and len(drives) == 2
            and all(
                isinstance(row, list)
                and len(row) == len(inputs)
                and all(type(b) is int and b in (0, 1) for b in row)
                for row in drives
            ),
            "Need two binary stimulus words",
        )
        reset = Transition(w, stages, True).after
        _scope(all(r in (FALSE, TRUE) for r in reset), "A stage has no fixed sampled reset value.")
        self.reset = tuple(int(r == TRUE) for r in reset)
        # Same seed order as theory/wires. The roots below are the actual
        # projected NAND endpoints. Verify their order, including aliases.
        registers = [f"q:{q}" for q in stages]
        seeds = dict.fromkeys([*registers, *inputs], 2)
        next_state = [guarded_read(c, q, 1) for q in stages]
        refs = [w.legal, w.event, *next_state, *(t.ref for t in w.all_taps)]
        net = Network(seeds)
        named = {k: net.wire[name] for k, name in g.names.items() if name in seeds}
        legal, target, *roots = net.lower(g, refs, named)
        order = [target, *(net.wire[k] for k in registers)]
        require(roots == order[:-1] + [order[a] for a in ages], "Pipeline roots disagree")
        self.problems = []
        for expected, drive in enumerate(drives):
            n = Network({**dict.fromkeys(registers, 2), **dict(zip(inputs, drive, strict=True))})
            n.gates = net.gates.copy()
            good = n.land(legal, target if expected else n.inv(target))
            p = n.problem(f"Force legal event {expected}", n.inv(good))
            p.advice = [0]
            self.problems.append(p)

        # Build the second side without sharing the simplifier's active
        # reset constant or shortcuts for repeated symbolic gates.
        raw = copy(c)
        raw.graph, raw.cache, raw._mux_visits = GateGraph(), {}, 0
        raw.rst = None
        indexes = {}
        uses = []

        def bind(lhs, rhs, *, clear=False):
            budget.remaining()
            p = _equation(raw, lhs, w, rhs, clear)
            key = tuple(p.header())
            if key not in indexes:
                indexes[key] = len(self.problems)
                self.problems.append(p)
            uses.append(indexes[key])

        bind(raw.graph.all(e.predicate(raw, 0) for e in w.constraints), w.legal)
        bind(w.expr.predicate(raw, 0), w.event)
        for q, rhs in zip(stages, next_state, strict=True):
            bind(guarded_read(raw, q, 1), rhs)
        for tap in w.all_taps:
            bind(guarded_read(raw, tap.wire, 0), tap.ref)
        for q, value in zip(stages, reset, strict=True):
            lhs = raw.async_init[q] if q in raw.async_init else guarded_read(raw, q, 1)
            bind(lhs, value, clear=True)
        self.model = {
            "registers": stages,
            "inputs": inputs,
            "reset": list(self.reset),
            "drive": drives,
            "gates": [list(pair) for pair in net.gates],
            "legal": legal,
            "target": target,
            "next": roots[: len(stages)],
            "ports": roots[len(stages) :],
            "ages": ages,
            "equations": uses,
        }
        if saved is not None:
            require(canonical(saved) == canonical(self.model), "Pipeline graph or wiring changed")
        budget.remaining()
