"""Find a minimum-storage direct decoder on a selected live probe bus.

For continuous operation the window begins at the target. A fixed lookback
can add pre-target samples. All starting states use the same live
control projection that was established for the continuous observer.
"""

from __future__ import annotations

from . import reach
from .common import Limit
from .engine import Project
from .hardware import monitor, probe_map
from .optimum import Optimum
from .spec import require
from .validation import check_eda


class Tail:
    def __init__(self, project, plant, chosen, delay, budget, record=None, *, prior=0):
        self._origin = plant.w.origin
        project.check_origin(self._origin)
        self.memory = None
        self.access = None
        self.recode = None
        self.prior = prior
        self.fill = prior + delay
        if prior > 64 or delay > 64 or (self.fill + 1) * len(chosen) > 512:
            raise Limit(
                "Direct decoding requires history and delay at most 64 each "
                "and at most 512 pin samples. Shorten the window or narrow the bus."
            )
        pins = [plant.w.all_taps[i] for i in chosen]
        # Every additional storage bit costs more than the entire bus.
        # At positive prices nested purchases of one pin are dominated.
        stride = len(pins) + 1
        cfg = {
            **project.cfg,
            "delay": delay,
            "history": prior,
            "observed": [],
            "budget": None,
            "candidates": [
                {"name": f"Pin {i}", "signals": [tap.label], "cost": 1, "storage": stride}
                for i, tap in enumerate(pins)
            ],
        }
        direct = Project(cfg, project.sources, design=project.design)
        w = direct.window
        require(
            [(t.label, t.wire) for t in w.all_taps if t.age == 0] == [(t.label, t.wire) for t in pins],
            "Window projection does not match the selected observations",
        )
        require(
            all(not v.startswith("q:") or v in plant.state_names for v in w.graph.names.values()),
            "Window depends on an untracked register",
        )
        w.domain = reach.Domain(w, plant.domain.record, None, registers=plant.registers)
        w.legal = w.graph.land(w.legal, w.domain.member)
        if record is None:
            result = direct.search(budget)
        else:
            require(
                isinstance(record, dict) and reach.FIELD not in record and "memory" not in record,
                "Invalid compact certificate",
            )
            result = direct.reconstruct({**record, **reach.evidence(w)})
        self.record = {k: v for k, v in result.record.items() if k != reach.FIELD}
        self.result = result
        self.delay = delay
        shared = len(plant.domain.problems)
        require(result.problems[:shared] == plant.domain.problems, "Changed reset domain obligations")
        self.problems = result.problems[shared:]
        self.pins = probe_map(w, result.detector) if result.detector else []
        self.cells = sum(pin["oldest"] for pin in self.pins)
        if result.detector:
            require(
                result.cost == self.cells * stride + len(self.pins),
                "Decoder does not use the claimed minimum storage and pin count",
            )

    def minimize(self, budget, record=None, *, counter=False):
        self.result.minimize(budget, record, counter=counter)
        self.memory = self.result.memory
        self.problems.extend(self.memory.problems)

    def specialize(self, plant, budget, saved=None):
        from . import access
        from .legal_rtl import Dense

        require(
            self.memory and not self.access and "counter" not in self.memory.record,
            "Legal recoding requires a direct window table",
        )
        item = (
            access.find(plant, self, budget)
            if saved is None
            else access.Packing(plant, self, budget, saved)
        )
        if item is None:
            raise Limit("No nontrivial legal lower bound found. Try --min-data for the total window.")
        self.access = item
        self.recode = Dense(self.memory, item)
        self.problems.extend(item.problems)
        self.problems.append(self.recode.problem(self.memory))

    def files(self, project):
        project.check_origin(self._origin)
        if self.recode is not None:
            require(
                self.recode.problem(self.memory) == self.problems[-1],
                "Physical code changed since preparation",
            )
            return self.result._emit(recode=self.recode)
        files = self.result.hardware()
        if self.fill == 1 and not self.memory:
            files = {
                **files,
                "monitor.sv": monitor(self.result.w, self.result.detector, direct_start=True),
            }
        return files

    def validate(self, project, files, timeout):
        project.check_origin(self._origin)
        result = check_eda(
            files,
            project.sources,
            timeout,
            circuit=self.result.project.circuit,
            observer=self.result.record,
            pins=self.pins,
        )

        if self.access:
            result["state_relation"] = "all_representative_transitions"
        return result

    def stats(self):
        bits = self.memory.bits if self.memory else self.cells
        attrs = self.memory.stats() if self.memory else {}
        if self.access:
            bits = self.access.bits
            attrs = {
                "data_states": self.access.upper,
                "data_bits": bits,
                "total_detector": attrs,
                "legal_data": self.access.stats(),
            }
        return {
            "kind": "window",
            "valid": "warm",
            "delay": self.delay,
            **({"previous_samples": self.prior} if self.prior else {}),
            "state_bits": bits + self.fill.bit_length() + 1,
            **attrs,
            "history_bits": self.cells,
            "startup_bits": self.fill.bit_length(),
            "sticky_bits": 1,
        }

    def report(self):
        return {
            "possible": bool(self.result.detector),
            "history_bits": self.cells if self.result.detector else None,
            "pin_count": len(self.pins) if self.result.detector else None,
            "joint_certificate": any(isinstance(q, Optimum) for q in self.problems),
        }
