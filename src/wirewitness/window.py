"""Represent an engineer's experiment as a projection of legal two-state runs."""

from __future__ import annotations

from dataclasses import dataclass

from .expression import parse
from .rtl import guarded_read, port_positions
from .spec import require


@dataclass(frozen=True)
class Tap:
    label: str
    wire: int | str
    age: int
    ref: int

    @property
    def key(self):
        return f"{self.label}@{self.age}"


@dataclass
class Action:
    group: int
    name: str
    depth: int
    cost: int
    taps: list[Tap]


class Window:
    def __init__(self, circuit, *, origin=None, port_aliases=False):
        self.origin = origin
        self.circuit = circuit
        self.positions = port_positions(circuit) if port_aliases else {}
        self.spec = s = circuit.spec
        self.graph = g = circuit.graph
        self.domain = None
        self.preferences = {}
        for name, wave in s.prefer.items():
            ids = circuit.wires(name)
            require(
                len(ids) == 1
                and ids[0] in circuit.inputs
                and ids[0] not in (circuit.rst, circuit.clk),
                f"Preference {name} must name an input bit",
            )
            for t, value in enumerate(wave[: s.last + 1]):
                if value != "?":
                    self.preferences[f"in:{t}:{circuit.inputs[ids[0]]}"] = value == "1"
        self.expr = parse(s.event)
        self.event = self.expr.predicate(circuit, s.history)
        self.constraints = [parse(x) for x in s.assume]
        self.legal = g.all(
            c.predicate(circuit, t) for c in self.constraints for t in range(s.last + 1)
        )
        # A conformance test may keep two distinct connector positions
        # even if a bypass mode aliases them. Never relax a priced group.
        self.observed = self.taps(s.observed, s.last, port_aliases=port_aliases)
        self.actions = []
        for j, group in enumerate(s.candidates):
            end = s.last if group.max_age is None else min(s.last, group.max_age)
            taps = self.taps(group.signals, end)
            count = len(taps) // (end + 1)
            for age in range(end + 1) if group.storage else [end]:
                self.actions.append(
                    Action(
                        j,
                        group.name,
                        age,
                        group.cost + group.storage * age * count,
                        taps[: (age + 1) * count],
                    )
                )
        require(
            len(self.actions) <= 512,
            "Over 512 purchase options. Reduce the history or group related wires.",
        )
        self.all_taps = self.bought(list(range(len(self.actions))))
        require(
            len(self.all_taps) <= 32768, "Over 32,768 distinct wire samples. Narrow the candidate set."
        )

    def taps(self, signals, depth, *, port_aliases=False):
        bits = self.circuit.expand(signals)
        # Trial replay can supply either whole buses or expanded names.
        # Use the same physical positions as the hardware wrapper.
        ports_only = port_aliases and all(label in self.positions for label, _ in bits)
        labels, wires = set(), set()
        for label, w in bits:
            require(w != self.circuit.rst and w != self.circuit.clk, f"{label} is a control input")
            # Different bits can legitimately both be tied to zero or one.
            # Expanding a vector and naming one of its bits again is a duplicate
            # even when synthesis has replaced that bit by a constant.
            # foo and foo[0] name one scalar even when its synthesized
            # value is a constant shared by unrelated physical positions.
            position = self.circuit.scalar_names.get(label, label)
            require(
                position not in labels and (ports_only or w not in wires),
                f"{label} duplicates a probe bit in the same bundle",
            )
            labels.add(position)
            if type(w) is int:
                wires.add(w)
        return [
            Tap(name, w, age, guarded_read(self.circuit, w, self.spec.last - age))
            for age in range(depth + 1)
            for name, w in bits
        ]

    def bought(self, indices):
        by_name = {t.key: t for t in self.observed}
        for i in indices:
            for t in self.actions[i].taps:
                require(by_name.setdefault(t.key, t) == t, f"Conflicting wire samples for {t.key}")
        return sorted(by_name.values(), key=lambda t: (t.age, t.label))

    def public_actions(self):
        return [
            {
                "name": a.name,
                "depth": a.depth,
                "cost": a.cost,
                "signals": list(self.spec.candidates[a.group].signals),
            }
            for a in self.actions
        ]


def bits(mask):
    while mask:
        low = mask & -mask
        yield low.bit_length() - 1
        mask ^= low
