"""Optimize clock-by-clock observation from reset, with finite replay evidence."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from . import causal, proof, stream_traces
from . import recurrence as arithmetic
from .common import Budget, canonical
from .engine import Project, read_files, read_record, verify_artifacts, write_files
from .logic import TRUE
from .plant import Plant
from .spec import load_project, require
from .stream_rtl import Monitor
from .validation import ice40

FORMAT = "wirewitness.track/1"


class Tracker:
    def __init__(self, project, record=None, *, timeout=120, async_clear=False, recurrence=False):
        require(type(recurrence) is bool, "Recurrence selection requires a boolean")
        require(record is None or not recurrence, "Replay uses the implementation in the saved bundle")
        require(type(async_clear) is bool, "Asynchronous clear requires a boolean")
        require(record is None or not async_clear, "Replay uses the reset style in the saved bundle")
        self.project = project.fresh()
        record = deepcopy(record)
        w = self.project.window
        budget = Budget(timeout)
        discover = record is None
        if discover:
            plant = Plant(self.project, budget=budget)
        else:
            fields = {"format", "plant", "plan", "lookback", "machine", "menu"}
            require(
                isinstance(record, dict)
                and set(record) - {"async_clear", "recurrence"} == fields
                and ("recurrence" not in record or isinstance(record["recurrence"], dict))
                and record.get("async_clear", True) is True
                and record["format"] == FORMAT
                and isinstance(record["plant"], dict)
                and "independent" not in record["plant"],
                "Invalid tracker certificate",
            )
            plant = Plant(self.project, record=record["plant"])
            async_clear = "async_clear" in record
            recurrence = "recurrence" in record
        if async_clear:
            # A pulse without a rising clock must reproduce the reset
            # image used by the induction proof on every live state bit.
            init = w.circuit.async_init
            require(
                plant.registers and all(q in init for q in plant.registers),
                "Asynchronous clear needs every live control register on the declared asynchronous reset",
            )
            forced = sum(int(init[q] == TRUE) << i for i, q in enumerate(plant.registers))
            require(
                len(plant.initial) == 1 and plant.states[plant.initial[0]] == forced,
                "Asynchronous clear disagrees with the reset image",
            )
        self.async_clear = async_clear
        plan = causal.discover(plant, budget) if discover else record["plan"]
        self.plant = plant
        self.plan = plan
        self.cost, lower = causal.check_plan(plant, plan)
        self.problems = plant.problems + lower
        self.monitor = None
        self.recurrence = None
        require(
            not recurrence or self.cost is not None, "No exact observer to implement as a recurrence"
        )
        machine = lookback = None
        if self.cost is not None:
            chosen, symbols = plant.project(plant.mask(plan["selected"]))
            lookback = causal.suffix(plant, symbols, budget) if discover else record["lookback"]
            causal.check_suffix(plant, symbols, lookback)
            minimum = len(lookback["clique"])
            machine = (
                causal.synthesize(plant, symbols, minimum, budget) if discover else record["machine"]
            )
            if recurrence:
                if discover:
                    proposal = arithmetic.discover(machine["table"], len(chosen))
                    require(
                        proposal is not None,
                        "No supported arithmetic update found. Omit --recurrence for the table implementation.",
                    )
                    order, self.recurrence = proposal
                    machine = arithmetic.ordered(machine, order)
                else:
                    self.recurrence = record["recurrence"]
            self.problems.extend(causal.induction(plant, chosen, symbols, machine, minimum))
            if recurrence:
                self.problems.append(
                    arithmetic.problem(machine["table"], len(chosen), self.recurrence)
                )
            self.monitor = Monitor(
                w, chosen, machine, async_clear=async_clear, recurrence=self.recurrence
            )
            plant.check_pins(plan["selected"], self.monitor.pins)
        self.lookback = lookback
        self.record = {
            "format": FORMAT,
            **({"async_clear": True} if async_clear else {}),
            **({"recurrence": self.recurrence} if recurrence else {}),
            "plant": plant.record,
            "menu": {
                "signals": [t.label for t in w.all_taps],
                "free": plant.free,
                "groups": plant.groups,
                "prices": plant.costs,
            },
            "plan": plan,
            "lookback": lookback,
            "machine": machine,
        }
        if not discover:
            require(
                canonical(record) == canonical(self.record), "Incorrect history or memory evidence"
            )
        self.eda = {}
        self.mapping = None
        self.trees = None
        self._hardware = None
        self.traces = {}
        self.waves = {}
        for name, x, y, n in stream_traces.paths(plant, plan, lookback):
            wave, detail = stream_traces.trace(plant, x, y, n)
            self.traces[name] = detail
            self.waves[name + ".vcd"] = wave.encode()
        budget.remaining()

    def certify(self, trees=None, timeout=120):
        self.trees = proof.check(self.problems, trees, timeout)

    def hardware(self):
        if self._hardware is None:
            self._hardware = self.monitor.files(self.project) if self.monitor else {}
        return dict(self._hardware)

    def validate(self, timeout=120):
        if self.monitor:
            self.eda = self.monitor.validate(self.project, self.hardware(), timeout)

    def synth(self, route, timeout):
        if self.monitor:
            self.mapping = ice40(self.hardware()["monitor.sv"], route=route, timeout=timeout)

    def report(self):
        return deepcopy(self._report())

    def _report(self):
        w = self.project.window
        spec = w.spec
        p = self.plant
        outcomes = {row[2] for row in p.moves}
        constant = bool(next(iter(outcomes))) if len(outcomes) == 1 else None
        if self.cost is None:
            status = "hidden"
        elif constant is not None:
            status = "constant"
        elif self.cost == 0:
            status = "observable"
        elif spec.budget is not None and self.cost > spec.budget:
            status = "over_budget"
        else:
            status = "repair"
        memory, history = None, None
        if self.monitor:
            size = len(self.monitor.table)
            lower = len(self.lookback["clique"])
            memory = {
                "states": size,
                "state_bits": (size - 1).bit_length(),
                "lower_bound": lower,
                "minimal_for_pins": size == lower,
                "rules": len(self.monitor.rules),
            }
            count = self.lookback["history"]
            history = {
                "finite": count is not None,
                "previous_samples": count,
                "cycle_length": len(self.lookback["repeat"]),
                "exit_length": len(self.lookback["exit"]),
            }
        return {
            "format": FORMAT,
            "binding": self.project.binding,
            "top": spec.top,
            "event": spec.event,
            "status": status,
            "constant": constant,
            "start": spec.start,
            "semantics": "continuous_from_reset",
            **({"async_clear": True} if self.async_clear else {}),
            **({"recurrence": self.recurrence} if self.recurrence else {}),
            "sampling_phase": "before_rising_edge",
            "assume": list(spec.assume),
            "clock": spec.clock,
            "reset": {"signal": spec.reset, "active": spec.active},
            "cost": self.cost,
            "budget": spec.budget,
            "actions": w.public_actions(),
            "selected": self.plan["selected"],
            "observed": list(spec.observed),
            "pins": self.monitor.pins if self.monitor else [],
            "control": {
                "total_register_bits": len(w.circuit.ff),
                **p.domain.summary(),
                "reset_states": len(p.initial),
                "transitions": len(p.moves),
                "registers": [w.circuit.labels.get(q, f"wire {q}") for q in p.registers],
                "inputs": p.inputs,
                "signals": [t.label for t in w.all_taps],
            },
            "collisions": len(self.plan["pairs"]),
            "lookback": history,
            "memory": memory,
            "traces": self.traces,
            "proof": "rattle" if self.trees else "unchecked",
            "questions": len(self.problems),
            "eda": self.eda,
            "mapping": self.mapping,
        }

    def files(self):
        return {
            "track.json": canonical(self.record),
            "report.json": canonical(self.report()),
            **self.waves,
            **{k: v.encode() for k, v in self.hardware().items()},
            **proof.artifacts(self.problems, self.trees),
        }

    def render(self, files):
        from .track_viewer import render

        return render(self, files)

    def save(self, path):
        require(self.trees, "Tracking requires native certification")
        files = self.files()
        files["report.html"] = self.render(files)
        write_files(path, self.project.binding, files)

    @classmethod
    def replay(cls, project, path, *, timeout=120, eda=True):
        data = read_files(path, project.binding)
        out = cls(project, read_record(data, "track.json"), timeout=timeout)
        verify_artifacts(out, data, timeout, measurements=True, viewer=True)
        if eda:
            out.validate(timeout)
        return out


def run(args):
    import json

    require(proof.executable(), "A continuous monitor needs the native checker. Run ww doctor.")
    spec, src = load_project(args.project)
    project = Project(spec, src, seconds=args.timeout)
    if args.replay:
        require(not args.synth and not args.route, "Replay checks the machine without remapping it")
        require(not args.async_clear, "Replay uses the reset style in the saved bundle")
        require(not args.recurrence, "Replay uses the implementation in the saved bundle")
        result = Tracker.replay(project, args.replay, timeout=args.timeout, eda=not args.no_eda)
    else:
        result = Tracker(
            project, timeout=args.timeout, async_clear=args.async_clear, recurrence=args.recurrence
        )
        result.certify(timeout=args.timeout)
        if not args.no_eda:
            result.validate(args.timeout)
        if args.synth or args.route:
            result.synth(args.route, args.timeout)
        result.save(args.out)
    r = result.report()
    if args.json:
        print(json.dumps(r, sort_keys=True))
        return
    c = r["control"]
    print(f"{r['top']}  ·  {r['event']} at every legal sample after reset")
    print(
        f"  Control  {c['register_bits']} of {c['total_register_bits']} register bits"
        f"  ·  {c['reachable_states']} states  ·  {c['transitions']} distinct moves"
    )
    if r["assume"]:
        print("  Conditional on " + " and ".join(r["assume"]))
    if result.cost is None:
        print("  Hidden with every offered probe, even with the complete history from reset")
    else:
        m, h = r["memory"], r["lookback"]
        limit = f" / budget {r['budget']}" if r["budget"] is not None else ""
        print(f"  Minimum price {result.cost}{limit}  ·  {r['status']}")
        if r["constant"] is not None:
            print("  Always " + ("failure" if r["constant"] else "clear") + " on the specified domain")
        print("  Pins  " + (", ".join(pin["net"] for pin in r["pins"]) or "none"))
        label = (
            "minimum for these pins" if m["minimal_for_pins"] else f"lower bound {m['lower_bound']}"
        )
        print(
            f"  Memory  {m['states']} states ({label})  ·  {m['state_bits']} state bits before synthesis"
        )
        if h["finite"]:
            print(
                f"  Shortest fixed window  {h['previous_samples']} previous samples plus the current one"
            )
        else:
            print(
                f"  No finite lookback suffices  ·  matched cycle {h['cycle_length']}, exit {h['exit_length']} samples"
            )
        if result.recurrence:
            shape = "wrapping" if result.recurrence["wrap"] else "bounded"
            print(f"  Arithmetic update  ·  {shape} counter  ·  all binary codes checked")
        if result.async_clear:
            print("  Asynchronous clear  ·  all live registers share the declared reset")
        elif project.circuit.async_ff:
            print("  Synchronous monitor  ·  hold reset across a rising edge, including every restart")
        if r["mapping"]:
            print(f"  Standalone iCE40  {r['mapping']['lut4']} LUT4, {r['mapping']['ff']} FF")
    if r["collisions"]:
        print(f"  {r['collisions']} reset collision(s)  ·  see collision.vcd")
    if result.lookback and result.lookback["exit"]:
        print("  See lookback.vcd for the opposed suffix")
    print(f"  Rattle accepted {r['questions']} obligations  ·  {args.out or args.replay}")


def add_parser(sub):
    p = sub.add_parser(
        "track", help="compile a continuous observer and test whether a fixed window suffices"
    )
    p.set_defaults(run=run)
    p.add_argument("project", type=Path)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("-o", "--out", type=Path, help="fresh tracking bundle")
    target.add_argument("--replay", type=Path, help="reconstruct and recheck without SAT search")
    p.add_argument(
        "--async-clear",
        action="store_true",
        help="clear immediately when every live control register has the same asynchronous reset",
    )
    p.add_argument(
        "--recurrence",
        action="store_true",
        help="recover a bounded or wrapping counter and prove it implements the selected table",
    )
    p.add_argument("--synth", action="store_true", help="map the standalone observer to iCE40")
    p.add_argument("--route", action="store_true", help="place and route the standalone observer")
    p.add_argument("--no-eda", action="store_true", help="skip independent simulation and Yosys SAT")
    p.add_argument("--json", action="store_true", help="machine-readable report")
    p.add_argument("--timeout", type=float, default=120, help="seconds per analysis or external check")
