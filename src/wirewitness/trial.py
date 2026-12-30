"""Compile a post-reset conformance test for a zero-age trigger."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from . import (
    proof,
    reach,
    trial_capacity,
    trial_cover,
    trial_readings,
    trial_reset,
    trial_separation,
    trial_viewer,
    trial_visits,
)
from .common import Budget, ProcessFailure, canonical, execute, tool
from .engine import (
    Project,
    outside_evidence,
    read_files,
    read_record,
    verify_artifacts,
    verify_bundle,
    write_files,
)
from .hardware import probe_map
from .plant import Plant, live_registers, pack_words
from .rtl import Circuit
from .spec import integer, load_project, require
from .synthesis import Detector
from .trial_claims import (
    QuestionLimit,
    capacity_bound,
    claims,
    clock_question,
    cover_bound,
    separation,
    visits_bound,
    witnesses,
)
from .trial_model import Campaign
from .trial_rtl import fault_monitor, testbench
from .trial_search import plan
from .window import Window

FORMAT = "wirewitness.trial/1"


class _Connector(Detector):
    """Keep every bit of a declared observation bus, including unused inputs."""

    def taps(self, window):
        return window.observed


def _source(project, origin, projected, budget):
    """For new monitors, close just the registers that can affect the experiment."""
    w = project.window
    if projected and w.spec.start == "reachable":
        registers = live_registers(w)
        info = None if origin is None else origin.get(reach.FIELD)
        require(origin is None or isinstance(info, dict), "Missing control-state evidence")
        w.domain = reach.Domain(w, info, budget, registers=registers)
        w.legal = w.graph.land(w.legal, w.domain.member)
    if origin is None:
        return project.search(budget, full_model=True)
    return project.reconstruct(origin)


def _table(project, pins, record, budget):
    # Rebuild with exactly the implemented pin order. The menu may include
    # expensive payload buses which have no fan-in to the chosen alarm.
    # Whole buses can expand to names like bus[-1]. These are already
    # resolved by the netlist. Do not reinterpret them as project syntax.
    selected = replace(project.spec, start="reachable", observed=tuple(pins), candidates=())
    obs = SimpleNamespace(
        spec=selected,
        window=Window(Circuit(project.design, selected), port_aliases=project.port_aliases),
    )
    require(record is None or "independent" not in record, "Every physical input bit is needed")
    registers = live_registers(obs.window)
    if record is None:
        mask = trial_reset.discover(obs.window, registers, budget)
    elif "normalization" in record:
        mask = trial_reset.Mask(registers, record["normalization"])
    else:
        mask = None
    plant = Plant(obs, record=record, budget=budget if record is None else None, mask=mask)
    by_label = {t.label: i for i, t in enumerate(plant.w.all_taps)}
    require(set(by_label) == set(pins) and len(by_label) == len(pins), "Changed physical pin labels")
    columns = [by_label[name] for name in pins]
    words = pack_words(plant.moves, columns)
    rows = [[s, w, y, t, u] for (s, _, y, t, u), w in zip(plant.moves, words, strict=True)]
    return plant, columns, rows


def _read_plan(c, rec):
    require(
        isinstance(rec, dict)
        and set(rec) - {"scale"}
        == {"prices", "credit", "weight", "path", "raw_cover", "allowance", "corrections"},
        "Invalid trial schedule",
    )
    bought = rec["raw_cover"]
    require(
        isinstance(bought, list)
        and len(bought) <= len(c.raw_words)
        and all(type(w) is int and w in c.raw_words for w in bought)
        and bought == sorted(set(bought)),
        "Invalid direct-read cover",
    )
    require(
        all(not set(bought).isdisjoint(c.goals[i]) for i in c.missing), "Incomplete direct-read cover"
    )
    value = rec["allowance"]
    requested = 0 if value is None else integer(value, "raw allowance", 0, 256)
    cap = max(len(bought), requested)
    steps = c.play(rec["path"])
    paid = sum(x["raw"] for x in steps if x)
    require(len(bought) <= paid <= cap, "Drive conflicts with the direct-read budget")
    scale = 1
    if "scale" in rec:
        scale = integer(rec["scale"], "clock scale", 2, 128)
        require(rec["corrections"] == [], "Scaled clock proofs cannot mix correction rows")
    lower = c.clocks(rec["prices"], rec["credit"], rec["weight"], cap, scale=scale)
    require(scale == 1 or lower >= 2, "Scaled proof must exclude at least the initial reset alone")
    _, lower = c.corrections(lower, rec["corrections"], cap)
    require(lower <= len(steps), "Drive shorter than its own lower bound")
    return steps, lower


def _read_bound(c, packing, achieved, record, budget, candidate=None):
    """Preserve old transcripts. Discovery is never run on a replay."""
    lower = trial_separation.check(c, packing)
    methods = (
        ("prefix_cover", trial_cover, cover_bound),
        ("read_capacity", trial_capacity, capacity_bound),
        ("distinct_words", trial_visits, visits_bound),
    )
    if record is not None:
        require(sum(key in record for key, _, _ in methods) <= 1, "Conflicting reading certificates")
    elif candidate is not None:
        # Try the constructive method first. If its circuit is too large,
        # the same drive can still be certified by a different method.
        methods = sorted(methods, key=lambda row: row[0] not in candidate)
    for key, method, question in methods:
        if record is not None:
            if key not in record:
                continue
            data = record[key]
        elif candidate is not None and key in candidate:
            data = candidate[key]
        else:
            if lower >= achieved:
                break
            data = method.propose(c, lower, budget)
            if data is None:
                continue
        checked = method.check(c, data)
        require(lower < checked.lower <= achieved, "Inconsistent reading bound")
        try:
            return checked.lower, {key: data}, question(c, checked)
        except QuestionLimit:
            if record is not None:
                raise
    require(lower <= achieved, "Readings contradict the global lower bound")
    return lower, {}, None


def _discover(c, packing, budget, limit, allowance):
    integer(limit, "drive search limit", 0, 500000)
    if allowance is not None:
        integer(allowance, "raw allowance", 0, 256)
    # Keep the small explainable menu for up to eight errors. On larger
    # alphabets first try matching both prices with a constructive drive.
    if len(c.goals) > 8:
        proposed = trial_capacity.attain(c, len(packing["groups"]), budget, allowance)
        if proposed is not None:
            route, lower, data = proposed
            try:
                return route, clock_question(c, route, lower), {"read_capacity": data}
            except QuestionLimit:
                pass
        # A cyclic word may contribute only once per segment. Try the
        # structural bound before exploring subsets of outstanding words.
        result = trial_visits.attain(c, len(packing["groups"]), budget, allowance)
        if result is not None:
            route, data = result
            return route, None, {"distinct_words": data}
    return plan(c, budget, limit, allowance)[0], None, None


def _clock(c, route, lower, length, capacity):
    # A stronger price can need a larger circuit than the original.
    # Only discovery may try a different question. A saved one is binding.
    if capacity is not None and lower < length:
        candidate, bound = trial_capacity.scale_clock(c, route, lower, capacity)
        if bound > lower:
            require(bound <= length, "Drive contradicts scaled price")
            try:
                return candidate, bound, clock_question(c, candidate, bound)
            except QuestionLimit:
                pass
    return route, lower, clock_question(c, route, lower)


class Trial:
    def __init__(
        self,
        project,
        *,
        record=None,
        origin=None,
        family="boolean",
        keep_pins=False,
        allowance=None,
        limit=100000,
        timeout=120,
    ):
        self.project = project.fresh()
        spec = self.project.spec
        require(
            spec.reset is not None and spec.start != "reset" and spec.last == 0,
            "A trial needs a reset, start=any or reachable and zero history and delay",
        )
        budget = Budget(timeout)
        projected = origin is None
        plant_record = None
        if record is not None:
            require(
                isinstance(record, dict)
                and set(record) - {"keep_pins", "prefix_cover", "read_capacity", "distinct_words"}
                == {
                    "format",
                    "family",
                    "projected",
                    "origin",
                    "plant",
                    "plan",
                    "readings",
                    "separation",
                }
                and record["format"] == FORMAT
                and type(record["projected"]) is bool
                and isinstance(record["origin"], dict)
                and isinstance(record["plant"], dict),
                "Malformed trigger trial",
            )
            projected = record["projected"]
            origin = record["origin"]
            plant_record = record["plant"]
            family = record["family"]
            keep_pins = "keep_pins" in record
            require(not keep_pins or record["keep_pins"] is True, "Invalid pin policy")
        self.source = r = _source(self.project, origin, projected, budget)
        require(r.detector and r.memory is None, "A trial needs an exact, unencoded detector")
        if keep_pins:
            require(
                projected and not spec.candidates,
                "Keeping pins requires fixed observations and a new monitor",
            )
            d = r.detector
            r.detector = _Connector(d.graph, d.root, d.method)
        self.pins = pins = [q["net"] for q in probe_map(r.w, r.detector)]
        self.plant, columns, rows = _table(self.project, pins, plant_record, budget)
        self.c = c = Campaign(len(pins), self.plant.initial, rows, family)
        if record is None:
            packing = trial_separation.choose(c)
            route, clock, candidate = _discover(c, packing, budget, limit, allowance)
        else:
            packing = record["separation"]
            route, clock, candidate = record["plan"], None, None
        self.steps, self.lower = _read_plan(c, route)
        readings = (
            trial_readings.propose(c, self.steps, budget) if record is None else record["readings"]
        )
        self.examples = trial_readings.apply(c, self.steps, readings)
        self.read_lower, extra, refinement = _read_bound(
            c, packing, len(self.examples), record, budget, candidate
        )
        if clock is None:
            route, self.lower, clock = _clock(
                c,
                route,
                self.lower,
                len(self.steps),
                extra.get("read_capacity") if record is None else None,
            )
        self.visits = None
        if "distinct_words" in extra:
            # The ordinary clock question above retains its own price.
            # Only a checked additional question can raise the reported bound.
            self.visits = trial_visits.decode(c, extra["distinct_words"])
            require(self.visits.clocks <= len(self.steps), "Invalid reset lower bound")
            self.lower = max(self.lower, self.visits.clocks)
        self.read_method = next(iter(extra), None)
        self.record = {
            **extra,
            **({"keep_pins": True} if keep_pins else {}),
            "separation": packing,
            "readings": readings,
            "format": FORMAT,
            "family": family,
            "projected": projected,
            "origin": r.record,
            "plant": self.plant.record,
            "plan": route,
        }
        self.problems = [
            *r.problems,
            *self.plant.problems,
            *claims(
                c,
                self.plant,
                columns,
                self.steps,
                route,
                budget if record is None else None,
            ),
            clock,
            witnesses(c, self.steps, self.examples),
            separation(c, packing),
        ]
        if refinement is not None:
            self.problems.append(refinement)
        self.trees = None
        self.rival = c.goals[c.missing[0] if c.missing else 0]
        self.raw = [i for i, x in enumerate(self.steps, 1) if x and x["raw"]]
        self.read = [i for i, x in enumerate(self.steps, 1) if x and x["read"]]
        require(len(self.raw) >= len(route["raw_cover"]), "Readings contradict the minimum raw price")
        self.bench = testbench(self.project, self.plant.inputs, pins, self.steps)
        self.bad = fault_monitor(len(pins), self.rival, [w for w in c.table if c.table[w]], c.family)
        budget.remaining()

    def certify(self, trees=None, timeout=120):
        checked = proof.check(self.problems, trees, timeout=timeout)
        require(checked.replay_hash, "A trial requires the confined Rattle replay program")
        self.trees = checked

    def report(self):
        c = self.c
        schedule = self.record["plan"]
        minimum = len(schedule["raw_cover"])
        allowance = schedule["allowance"]
        over = allowance is not None and minimum > allowance
        return {
            "format": FORMAT,
            "top": self.project.spec.top,
            "event": self.project.spec.event,
            "status": "over_budget" if over else "complete",
            "monitor_price": self.source.cost,
            "monitor_status": self.source.status,
            "alarm_family": c.family,
            "assume": list(self.project.spec.assume),
            "reset": self.project.cfg["reset"],
            "inputs_lsb": [k.removeprefix("in:0:") for k in self.plant.inputs],
            "pins_lsb": self.pins,
            **({"keep_pins": True} if "keep_pins" in self.record else {}),
            "states": len(self.plant.states),
            "live_bits": len(self.plant.registers),
            **(
                {"normalization": self.plant.record["normalization"]}
                if "normalization" in self.plant.record
                else {}
            ),
            "design_bits": len(self.project.circuit.ff),
            "moves": len(c.moves),
            "legal_words": sorted(c.table),
            "alarm_words": sorted(w for w, y in c.table.items() if y),
            "post_rise_only": c.blind,
            "sticky_sufficient": not c.missing,
            "difference_groups": c.goals,
            "hidden_groups": c.missing,
            "alternative_flips": self.rival,
            "minimum_raw": minimum,
            "requested_raw": allowance,
            "clock_bound_at_raw": max(allowance or 0, minimum),
            "clock_lower": self.lower,
            **(
                {
                    "segment_capacity": self.visits.cap,
                    "reset_lower": self.visits.groups,
                    "unrestricted_clock_lower": self.visits.clocks,
                }
                if self.visits
                else {}
            ),
            "corrected_states": len(schedule["corrections"]),
            **(
                {"clock_scale": schedule["scale"], "clock_direct_debit": schedule["weight"]}
                if "scale" in schedule
                else {}
            ),
            "clocks": len(self.steps),
            "clock_optimal": self.lower == len(self.steps),
            "raw_edges": self.raw,
            "sticky_edges": self.read,
            "readings": self.examples,
            "separated_flips": [c.goals[j] for j in self.record["separation"]["groups"]],
            **({"read_bound_method": self.read_method} if self.read_method else {}),
            "read_lower": self.read_lower,
            "read_optimal": self.read_lower == len(self.examples),
            "read_lower_on_drive": max(self.read_lower, sum(x["packed"] for x in self.examples)),
            "read_optimal_on_drive": (
                self.read_lower == len(self.examples) or all(x["packed"] for x in self.examples)
            ),
            "steps": self.steps,
            "proof": "rattle" if self.trees else "unchecked",
        }

    def files(self):
        hw = self.source.hardware()
        return {
            **{k: hw[k].encode() for k in ("monitor.sv", "instrumented.sv", "attached.sv") if k in hw},
            "trial.sv": self.bench.encode(),
            "alternative.sv": self.bad.encode(),
            "trial.json": canonical(self.record),
            "report.json": canonical(self.report()),
            **proof.artifacts(self.problems, self.trees),
        }

    def render(self, files, *, legacy=False):
        return trial_viewer.render(
            [
                trial_viewer.case(
                    files, self.project.binding, clock=self.project.spec.clock, legacy=legacy
                )
            ]
        )

    def save(self, out):
        require(self.trees, "A trial needs both native programs")
        files = self.files()
        if trial_viewer.printable(files):
            files["report.html"] = self.render(files)
        write_files(out, self.project.binding, files)

    def experiment(self, omit, *, only=()):
        """Keep the certified drive intact. Remove only named sample enables."""
        require(len(self.steps) <= 8192, "A +waves experiment supports at most 8192 clocks")
        sites = {f"{row['signal']}@{row['edge']}": row for row in self.examples}
        require(not (only and omit), "Use either --omit or --only")
        requested = only or omit
        flag = "--only" if only else "--omit"
        selected = set(requested)
        require(len(selected) == len(requested), f"Repeated {flag} reading")
        for site in requested:
            require(site in sites, f"Unscheduled {flag} {site}. Choose from " + ", ".join(sites))
        if only:
            omit = [site for site in sites if site not in selected]
        sample = sites[omit[0]] if omit else self.examples[0]
        steps = [dict(s) if s else None for s in self.steps]
        for site in omit:
            row = sites[site]
            steps[row["edge"] - 1]["read" if row["signal"] == "sticky" else "raw"] = False
        bench = testbench(self.project, self.plant.inputs, self.pins, steps, waves=True)
        fault = fault_monitor(
            len(self.pins), sample["flips"], [w for w, y in self.c.table.items() if y], self.c.family
        )
        verdict = "matching selected readings" if omit else f"mismatch at edge {sample['edge']}"
        banner = (
            f"// Exploratory test of a known faulty monitor. Expect {verdict}.\n"
            "// This file is outside the certificate. Use +waves to write trial.vcd.\n"
        )
        return {"experiment.sv": banner + bench + "\n", "fault.sv": fault}

    def validate(self, timeout):
        self.source.validate(timeout, fixed_observations="keep_pins" in self.record)
        with TemporaryDirectory(prefix="ww-trial-") as tmp:
            work = Path(tmp)
            files = self.files()
            for f in ("monitor.sv", "alternative.sv", "instrumented.sv", "trial.sv"):
                (work / f).write_bytes(files[f])
            success = f"WIREWITNESS TRIAL PASS steps={len(self.steps)} reads={len(self.raw) + len(self.read)}"
            for dut, extra in (
                ("monitor.sv", ["-DWW_REFERENCE"]),
                ("monitor.sv", []),
                ("alternative.sv", []),
            ):
                execute(
                    [
                        tool("iverilog"),
                        "-g2012",
                        "-s",
                        "ww_trial",
                        "-o",
                        "trial.vvp",
                        *extra,
                        "instrumented.sv",
                        dut,
                        "trial.sv",
                    ],
                    cwd=work,
                    timeout=timeout,
                )
                try:
                    log = execute([tool("vvp"), "trial.vvp"], cwd=work, timeout=timeout)
                except ProcessFailure as exc:
                    if (
                        dut == "alternative.sv"
                        and exc.code == 1
                        and "WIREWITNESS TRIAL MISMATCH" in str(exc)
                    ):
                        continue
                    raise
                require(
                    dut == "monitor.sv" and success in log.splitlines(),
                    "Unexpected conformance simulation result",
                )

    @classmethod
    def replay(cls, project, path, timeout):
        files = read_files(path, project.binding)
        result = cls(project, record=read_record(files, "trial.json"), timeout=timeout)
        receipt = read_record(files, "proof.json")
        require(
            isinstance(receipt, dict) and "replay_sha256" in receipt, "Missing trial replay checker"
        )
        verify_artifacts(result, files, timeout, viewer=True)
        return result


def run(args):
    require(not args.omit or args.experiment, "--omit requires --experiment DIR")
    require(not args.only or args.experiment, "--only requires --experiment DIR")
    if args.experiment:
        dest = args.experiment
        require(not dest.is_symlink() and not dest.exists(), "Use a fresh experiment directory")
        outside_evidence(dest)
        base = (args.out or args.replay).resolve()
        target = dest.resolve()
        require(
            base != target and base not in target.parents and target not in base.parents,
            "Keep the experiment directory separate from the evidence directory",
        )
    cfg, sources = load_project(args.project)
    if args.history is not None:
        cfg["history"] = args.history
    project = Project(
        cfg, sources, seconds=args.timeout, port_aliases=bool(args.keep_pins or args.replay)
    )
    if args.replay:
        require(
            not args.keep_pins
            and all(
                x is None for x in (args.family, args.raw_budget, args.drive_limit, args.from_build)
            ),
            "Replay takes the detector, fault family, raw budget and drive from the saved trial",
        )
        result = Trial.replay(project, args.replay, args.timeout)
    else:
        source = None
        if args.from_build:
            source = verify_bundle(project, args.from_build, eda=False, timeout=args.timeout).record
        result = Trial(
            project,
            origin=source,
            family=args.family or "boolean",
            keep_pins=args.keep_pins,
            allowance=args.raw_budget,
            limit=100000 if args.drive_limit is None else args.drive_limit,
            timeout=args.timeout,
        )
        result.certify(timeout=args.timeout)
    extra = result.experiment(args.omit, only=args.only) if args.experiment else None
    if not args.no_eda:
        result.validate(args.timeout)
    if args.out:
        result.save(args.out)
    if extra:
        args.experiment.mkdir(parents=True)
        for name, contents in extra.items():
            with (args.experiment / name).open("x", encoding="utf-8") as f:
                f.write(contents)
    r = result.report()
    # EDA concerns this invocation. The saved mathematical report remains
    # identical when a replay explicitly omits simulation.
    r["eda"] = (
        None
        if args.no_eda
        else {
            **result.source.eda,
            "trial_readings": True,
            "trial_full_trace": True,
            "alternative_rejected": True,
        }
    )
    if args.json:
        print(json.dumps(r, sort_keys=True))
        return
    print(f"{r['top']}  ·  {r['event']}  ·  {r['alarm_family']} alternatives")
    print(
        f"  Monitor  {r['monitor_status']}, probe price {r['monitor_price']}. "
        f"{len(r['legal_words'])} legal input words after reset."
    )
    if r["assume"]:
        print("  Conditional on " + " and ".join(r["assume"]))
    if r["sticky_sufficient"]:
        print("  Sticky alone can expose every incorrect alarm in this family.")
    else:
        print("  Sticky alone cannot distinguish alternative.sv, even with unlimited clocks.")
        print(f"  Minimum direct alarm readings  {r['minimum_raw']}")
    if r["status"] == "over_budget":
        print(f"  Above the raw budget of {r['requested_raw']}. Showing the least additional access.")
    length = "minimum" if r["clock_optimal"] else f"feasible, lower bound {r['clock_lower']}"
    print(
        f"  {r['clocks']} clocks including reset ({length} at up to {r['clock_bound_at_raw']} raw readings)"
    )
    if "segment_capacity" in r:
        print(
            f"  Each reset interval can visit at most {r['segment_capacity']} distinct non-alarm words."
            f" At least {r['reset_lower']} resets are needed, even with unlimited direct reads."
        )
    for field, what in (("raw_edges", "Read alarm before"), ("sticky_edges", "Read sticky after")):
        if r[field]:
            print(f"  {what} edges  " + ", ".join(map(str, r[field])))
    if r["read_optimal"]:
        print(f"  Minimum total readings  {len(r['readings'])}, even with unlimited clocks.")
    elif r["read_optimal_on_drive"]:
        print(
            f"  This drive needs at least {len(r['readings'])} readings. The test attains that bound."
        )
    else:
        print(
            f"  Every chosen reading is essential. On this drive the minimum lies between {r['read_lower_on_drive']} and {len(r['readings'])}."
        )
    if not r["read_optimal"]:
        print(f"  Every drive needs at least {r['read_lower']} readings in total.")
    print("  Evidence replayed by both native Rattle programs.")
    if not args.no_eda:
        print("  Icarus passed the monitor and caught the generated alternative.")
    print("  Testbench  " + str((args.out or args.replay) / "trial.sv"))
    if extra:
        print(f"  Separate experiment  {args.experiment} (experiment.sv and fault.sv)")
        print("  Compile with instrumented.sv and run with +waves to record trial.vcd.")


def add_parser(sub):
    p = sub.add_parser(
        "trial", help="compile a reset drive to test a combinational alarm through sticky"
    )
    p.set_defaults(run=run)
    p.add_argument("project", type=Path)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("-o", "--out", type=Path, help="fresh testbench and evidence directory")
    target.add_argument("--replay", type=Path, help="reconstruct a saved drive without search")
    p.add_argument(
        "--experiment",
        type=Path,
        metavar="DIR",
        help="export a separate +waves testbench and a known faulty monitor",
    )
    observe = p.add_mutually_exclusive_group()
    observe.add_argument(
        "--omit",
        action="append",
        default=[],
        metavar="SIGNAL@EDGE",
        help="drop an experiment reading, e.g. sticky@10 or alarm@3 (repeatable)",
    )
    observe.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="SIGNAL@EDGE",
        help="keep only the named experiment readings, e.g. alarm@31 (repeatable)",
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--from-build", type=Path, help="use a checked zero-age ww build monitor")
    mode.add_argument(
        "--keep-pins",
        action="store_true",
        help="retain all fixed observed positions, even if the reference ignores them",
    )
    p.add_argument(
        "--family",
        choices=("boolean", "cube"),
        help="all Boolean functions (default) or signed conjunctions on legal pin words",
    )
    p.add_argument(
        "--raw-budget",
        type=int,
        metavar="N",
        help="permit up to N direct alarm samples to save clocks (default minimizes direct reads)",
    )
    p.add_argument(
        "--drive-limit",
        type=int,
        metavar="N",
        help="cap stored search states and fall back to a feasible test (default 100000)",
    )
    p.add_argument("--history", type=int, choices=(0,), help="explicitly set history to zero")
    p.add_argument("--no-eda", action="store_true", help="skip independent simulation and Yosys SAT")
    p.add_argument("--timeout", type=int, default=120, help="seconds per analysis or external tool")
    p.add_argument("--json", action="store_true", help="show the report including every test step")
