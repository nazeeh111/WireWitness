"""Optional second observations at a rising VCD timestamp.

The original sample, event, transitions, assumptions and paid questions
are pre-edge. A post sample sees the state after exactly one tick and
a fresh input vector, with only explicitly held pins shared. Never
borrow the inputs from the next pre-edge sample.
"""

from __future__ import annotations

import re
from collections import defaultdict

from .logic import bit
from .rtl import Circuit, guarded_read
from .spec import CAPTURE_NET, nets, require


def requests(settings, last):
    items = settings.get("post")
    require(isinstance(items, list) and 1 <= len(items) <= 256, "Supply 1 to 256 --post samples")
    holds = settings.get("hold", [])
    nets(holds, "--hold", capture=True)
    require(len(holds) <= 256, "Select at most 256 --hold signals")
    result = defaultdict(set)
    for item in items:
        match = isinstance(item, str) and re.fullmatch(rf"({CAPTURE_NET})(?:@([0-9]{{1,3}}))?", item)
        require(match, "Use --post BIT or --post BIT@CYCLE for an already mapped bit")
        cycles = range(last + 1) if match[2] is None else [int(match[2])]
        for cycle in cycles:
            require(match[1] not in result[cycle], f"Duplicate post sample {match[1]}@{cycle}")
            result[cycle].add(match[1])
    require(sum(map(len, result.values())) <= 256, "Select at most 256 post samples")
    return result


class PostPanel:
    def __init__(self, w, settings):
        self.times = requests(settings, w.spec.last)
        labels = {name for name, _ in w.circuit.expand(settings["map"])}
        for t, names in self.times.items():
            require(t <= w.spec.last, f"Post sample at cycle {t} is outside the capture")
            require(names <= labels, "Each --post bit must be on the primary panel")
        self.held = set()
        c = w.circuit
        for name, wire in c.expand(settings.get("hold", [])):
            require(
                wire in c.inputs
                and wire not in (c.clk, c.rst)
                and c.scalar_names.get(name, name)
                == c.scalar_names.get(c.inputs[wire], c.inputs[wire]),
                f"--hold {name} must name a primary data input",
            )
            require(c.inputs[wire] not in self.held, f"Duplicate held input {name}")
            self.held.add(c.inputs[wire])
        self.samples = []
        self.refs = {}
        self.circuit = c
        # Unroll in isolation. At cycle t+1 only the primary data inputs
        # are new. The register values are functions of cycles through t.
        self.shadow = Circuit(c.design, c.spec, masked_writes=c.writes is not None)

    def observe(self, t, at, selected, previous, updates, reset):
        if t not in self.times:
            return
        c = self.circuit
        if reset:
            require(
                all(v == str(1 - c.spec.active) for v in updates.get(reset, ())),
                "Reset changed or became unknown at a post sample",
            )
        targets = []
        for label, wire, key, pos in selected:
            before = previous[key][pos] if key in previous else "x"
            levels = [word[pos] for word in updates.get(key, ())]
            if c.inputs.get(wire) in self.held:
                require(
                    len({before, *levels} & {"0", "1"}) <= 1,
                    f"VCD contradicts --hold {label} at cycle {t}",
                )
            if label not in self.times[t]:
                continue
            # A repeated #N block is part of this timestamp. Never use
            # a transient or pick one of several conflicting values.
            value = levels[-1] if levels else before
            if len(set(levels)) > 1:
                value = "x"
            self.samples.append(
                {
                    "signal": label,
                    "cycle": t,
                    "time": at,
                    "value": int(value) if value in "01" else None,
                }
            )
            if value in "01":
                targets.append((label, value, guarded_read(self.shadow, wire, t + 1)))

        source = self.shadow.graph
        roots = [ref for _, _, ref in targets]
        remap = {}
        prefix = f"in:{t + 1}:"
        for i in source.cone(roots):
            name = source.names.get(i, "")
            if name.startswith(prefix):
                pin = name[len(prefix) :]
                key = f"in:{t}:{pin}" if pin in self.held else f"post:{t}:{pin}"
                remap[i] = c.graph.var(key)
        if self.shadow.writes:
            from .writes import bind

            bind(c, self.shadow)
        refs = c.graph.import_from(source, roots, remap)
        self.refs[t] = [
            (label, value == "1", ref) for (label, value, _), ref in zip(targets, refs, strict=True)
        ]

    def summary(self):
        return {
            "post_samples": self.samples,
            "post_contract": {
                "state": "after_one_rising_edge",
                "timing": "settled_within_same_vcd_timestamp",
                "held_inputs": sorted(self.held),
                "other_data_inputs": "independent_of_pre_edge_and_next_cycle",
                "reset": "inactive",
            },
        }

    def waveform(self, model, trace):
        """Write only modeled post levels. Other channels are X until the next row."""
        c = self.circuit
        values = c.graph.evaluate(model)
        rows = []
        for t in sorted(self.refs):
            known = {}
            for name, _, ref in self.refs[t]:
                (wire,) = c.wires(name)
                known[wire] = str(int(bit(values, ref)))
            for wire, pin in c.inputs.items():
                key = f"in:{t}:{pin}" if pin in self.held else f"post:{t}:{pin}"
                if key in model:
                    known[wire] = str(int(model[key]))
            levels = {
                name: "".join(known.get(i, "x") for i in reversed(c.wires(name))) for name in trace
            }
            rows.append({"cycle": t, "signals": levels})
        return rows


def describe(report):
    if "post_samples" not in report:
        return
    pins = report["post_contract"]["held_inputs"]
    print("  Post samples assume settled logic at the rising timestamp and inactive reset")
    if pins:
        print("  Inputs assumed held through those samples  " + ", ".join(pins))
    print("  Other data inputs can change at the edge")
    for item in report["post_samples"]:
        level = item["value"] if item["value"] is not None else "?"
        print(
            f"    cycle {item['cycle']} post  {item['signal']} = {level}  ·  VCD time {item['time']}"
        )
