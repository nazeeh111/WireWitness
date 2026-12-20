"""Bind price and impossibility proofs to one concrete observation model.

Pass the original NAND cone and opposing input vectors to Rattle. The
kernel must calculate observations itself to justify a lower bound.
"""

from __future__ import annotations

from dataclasses import dataclass

from .common import canonical, digest
from .packing import Payment
from .spec import require


def observation_model(w):
    from .obligations import Network, concrete

    roots = [w.legal, w.event, *(tap.ref for tap in w.all_taps)]
    keys = [k for k in w.graph.cone(roots) if k in w.graph.names]
    names = [w.graph.names[k] for k in keys]
    net = Network(dict.fromkeys(names, 2))
    legal, event, *ports = net.lower(w.graph, roots, {k: net.wire[w.graph.names[k]] for k in keys})
    by_key = {tap.key: i for tap, i in zip(w.all_taps, ports, strict=True)}

    def vector(values):
        concrete(w, values)
        return [0, 1, *(int(values[k]) for k in names)]

    return net, legal, event, by_key, vector


@dataclass
class ModelClaim:
    inputs: list[str]
    gates: list[tuple[int, int]]
    legal: int
    event: int
    observed: list[int]
    groups: list[list[int]]
    trials: list[tuple[list[int], list[int]]]
    payment: Payment | None

    @classmethod
    def bind(cls, w, pairs, payment=None):
        net, legal, event, by_key, vector = observation_model(w)
        if payment is None:
            require(pairs and pairs[-1]["different"] == [], "Missing all-probe collision")
            observed = list(by_key.values())
            groups = []
            relevant = [pairs[-1]]
        else:
            require(len(payment.prices) == len(w.actions), "Price and group counts differ")
            observed = [by_key[t.key] for t in w.observed]
            groups = [[by_key[t.key] for t in action.taps] for action in w.actions]
            relevant = [pairs[j] for j, _, _ in payment.rows]
        trials = [(vector(p["bad"]), vector(p["clear"])) for p in relevant]
        return cls(net.inputs, net.gates, legal, event, observed, groups, trials, payment)

    @property
    def label(self):
        if self.payment is None:
            return "No detector even with every available sample"
        return f"Every exact detector costs at least {self.payment.claim}"

    def header(self):
        model = [
            len(self.inputs),
            len(self.gates),
            *(x for gate in self.gates for x in gate),
            self.legal,
            self.event,
            len(self.observed),
            *self.observed,
        ]
        if self.payment is None:
            ((bad, clear),) = self.trials
            return [0, 0, 0, *model, *bad, *clear]
        for ports in self.groups:
            model.extend([len(ports), *ports])
        return self.payment.header(model, self.trials)

    def summary(self):
        record = self.payment.summary() if self.payment is not None else {}
        return {
            **record,
            "kind": "bound" if self.payment is not None else "hidden",
            "label": self.label,
            "inputs": self.inputs,
            "gates": len(self.gates),
            "observations": len(self.observed),
            "trials": len(self.trials),
            "sha256": digest(canonical(self.header())),
        }
