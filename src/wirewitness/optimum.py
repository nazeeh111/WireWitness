"""Joint lower and upper certificates for the same observation graph.

The detector gets its own NAND address space. An input is either a
constant or an occurrence in the projected sequence of purchased words.
All split priorities and the choice of proof strategy are untrusted.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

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
    prefix: int = 0

    @property
    def label(self):
        return f"Exact detector and minimum price {self.model.payment.claim} on the same model"

    def header(self):
        return [
            0,
            0,
            *([514, self.prefix] if self.prefix else [513]),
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
            **({"prefix_gates": self.prefix} if self.prefix else {}),
            "label": self.label,
            "detector_gates": len(self.detector),
            "selected": [i for i, take in enumerate(self.selected) if take],
            "sha256": digest(canonical(self.header())),
        }


def partition(model, ports):
    """Move the fan-in of the used port occurrences to a contiguous prefix.

    Stable topological order on each side. The input order, every NAND,
    all observations (even unpurchased ones), and both sides of every
    paid collision survive. The gate numbers are local to this claim.
    """
    n = len(model.inputs)
    before = set()
    # An observation and its inverse must not be split independently.
    # Keep the final inverter in the suffix wherever its output isn't
    # already needed by an earlier gate. A decision now fixes both rails.
    todo = []
    for wire in ports:
        while wire >= n:
            a, b = model.gates[wire - n]
            if a != b:
                break
            wire = a
        todo.append(wire)
    while todo:
        i = todo.pop()
        if i >= n and i not in before:
            before.add(i)
            todo.extend(model.gates[i - n])
    wires = list(range(n)) + [-1] * len(model.gates)
    gates = []
    for first in (True, False):
        for i, (a, b) in enumerate(model.gates, n):
            if (i in before) == first:
                require(min(wires[a], wires[b]) >= 0, "Gate moved before its fan-in")
                wires[i] = n + len(gates)
                gates.append((wires[a], wires[b]))
    return replace(
        model,
        gates=gates,
        legal=wires[model.legal],
        event=wires[model.event],
        observed=[wires[p] for p in model.observed],
        groups=[[wires[p] for p in group] for group in model.groups],
    ), len(before)


def _prefix_claim(model, plan, used, monitor, root, width, budget, saved):
    # Match the detector slot order, including repeated occurrences.
    slots = [0, 1, *model.observed]
    for take, group in zip(plan, model.groups, strict=True):
        if take:
            slots.extend(group)
    model, cut = partition(model, (slots[i] for i in used))
    if saved:
        require(cut == saved, "Proof prefix disagrees with the detector fan-in")
    if not cut:
        return None
    n, gates, roots = proposal.combined(model, plan, monitor, root)
    # The untrusted proposer need not evaluate the prefix. Treating every
    # output as an independent unknown is conservative. Rattle evaluates
    # those gates itself and checks every split against the resulting rails.
    suffix = n + cut, gates[cut:], roots
    order = proposal.priority(suffix)
    advice = None
    if not saved:
        if len(order) > 512:
            return None
        advice = proposal.propose(suffix, order, budget, width)
        if not advice:
            return None
    return Optimum(model, plan, monitor, root, order, advice, cut)


def joint(w, pairs, selected, detector, payment, *, required=False, search=None, prefix=0):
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
    width = len(model.inputs) + len(model.gates) + len(ports) + len(monitor.gates)
    args = model, plan, mapping.values(), monitor.gates, root, width
    if prefix:
        return _prefix_claim(*args, None, prefix)
    network = proposal.combined(model, plan, monitor.gates, root)
    order = proposal.priority(network)
    small = len(order) <= 12 and width * (1 << len(order)) <= 4_000_000
    advice = None
    if search is not None and (not small or len(order) > 6):
        if len(order) <= 512:
            advice = proposal.propose(network, order, search, width)
        if required and not small and not advice:
            prefixed = _prefix_claim(*args, search, 0)
            if prefixed is not None:
                return prefixed
    if len(order) > 512:
        return alternative("More than 512 supporting inputs for direct discovery")
    if not (required or small or advice):
        return alternative("Full-model automatic work limit")
    return Optimum(model, plan, monitor.gates, root, order, advice)


def zero_prices(w):
    return Payment([a.cost for a in w.actions], 0, [])
