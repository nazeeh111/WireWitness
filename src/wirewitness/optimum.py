"""Joint lower and upper certificates for the same observation graph.

The detector gets its own NAND address space. An input is either a
constant or an occurrence in the projected sequence of purchased words.
All split priorities and the choice of proof strategy are untrusted.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import proposal
from .common import Limit, canonical, digest
from .model_claim import ModelClaim
from .packing import Payment
from .spec import require


@dataclass
class Optimum:
    model: ModelClaim
    selected: list[int]
    detector: list[tuple[int, int]]
    root: int
    order: list[int]
    advice: list[int] | None = None

    @property
    def label(self):
        return f"Exact detector and minimum price {self.model.payment.claim} on the same model"

    def header(self):
        return [
            0,
            0,
            513,
            *self.model.header()[2:],
            *self.selected,
            len(self.detector),
            *(v for pair in self.detector for v in pair),
            self.root,
        ]

    def summary(self):
        info = self.model.summary()
        return {
            **info,
            "kind": "optimum",
            "label": self.label,
            "detector_gates": len(self.detector),
            "selected": [i for i, take in enumerate(self.selected) if take],
            "sha256": digest(canonical(self.header())),
        }


def joint(w, pairs, selected, detector, payment, *, required=False, search=None):
    """Select the proof path before the first call to the native checker.

    A rejected proof never triggers a downgrade. Larger supports sometimes
    close quickly because the checker can prune entire subtrees.
    """
    from .obligations import Network

    model = ModelClaim.bind(w, pairs, payment)

    def alternative(reason):
        if required:
            raise Limit(reason + ". No full-model verdict.")
        return model if payment.claim else None

    if len(model.inputs) > 65536:
        return alternative("More than 65,536 model inputs")
    plan = [int(i in selected) for i in range(len(w.actions))]
    # Retain aliases and overlapping actions. A probe with several
    # occurrences can be read through any one of them.
    ports = [*w.observed, *(t for i in selected for t in w.actions[i].taps)]
    address = {}
    for k, t in enumerate(ports, 2):
        address.setdefault(t.key, k)
    require(set(detector.graph.names.values()) <= address.keys(), "Unpurchased detector input")
    mapping = {i: address[key] for i, key in detector.graph.names.items()}
    monitor = Network({f"slot:{k}": 2 for k in range(len(ports))})
    root = monitor.lower(detector.graph, [detector.root], mapping)[0]
    network = proposal.combined(model, plan, monitor.gates, root)
    order = proposal.priority(network)
    if len(order) > 512:
        return alternative("More than 512 supporting inputs for direct discovery")
    width = len(model.inputs) + len(model.gates) + len(ports) + len(monitor.gates)
    small = len(order) <= 12 and width * (1 << len(order)) <= 4_000_000
    advice = None
    if search is not None and (not small or len(order) > 6):
        advice = proposal.propose(network, order, search, width)
    if not (required or small or advice):
        return alternative("Full-model automatic work limit")
    return Optimum(model, plan, monitor.gates, root, order, advice)


def zero_prices(w):
    return Payment([a.cost for a in w.actions], 0, [])
