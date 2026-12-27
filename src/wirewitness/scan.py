"""Per-edge VCD diagnosis using finite histories and a checked transition table."""

from __future__ import annotations

import csv
import io
import json
from copy import deepcopy
from types import SimpleNamespace

from . import proof, scan_viewer
from .capture import edges
from .common import Budget, Limit, canonical, digest
from .engine import read_files, read_record, verify_artifacts, write_files
from .flag_audit import Audit
from .hindsight import NAMES, Sweep
from .pipeline_graph import Line
from .pipeline_scan import FORMAT as PIPELINE
from .pipeline_scan import AlignedSweep, Delivery
from .plant import Plant, reuse
from .scan_transfer import Transfers
from .spec import integer, require

FORMAT = "wirewitness.scan/1"
# A v1 table reader cannot interpret representatives plus input substitutions.
PROJECTED = "wirewitness.scan/2"
MAX_SAMPLES = 250000


def binding(
    project, data, settings, anchor, target, qualification=None, report_bus=None, single_flips=False
):
    require(
        type(single_flips) is bool and (not single_flips or report_bus is not None),
        "Use --single-flips with --report-bus",
    )
    extra = {}
    if single_flips:
        extra["single_flips"] = digest(canonical("wirewitness.single-flips/1"))
    if qualification is not None:
        extra["qualification"] = digest(canonical(qualification.record))
        if report_bus is not None:
            extra["report_bus"] = digest(canonical(report_bus))
    return {
        **extra,
        **project.binding,
        "capture": digest(data),
        "scan": digest(canonical([settings, anchor, target])),
    }


def sample_words(w, data, settings, anchor, *, budget=None, presence=None, audit=None):
    require(anchor in ("reset", "reachable"), "Use the reset or reachable starting domain")
    order = {t.label: j for j, t in enumerate(w.all_taps)}
    columns = None
    times = []
    words = []
    for time, values in edges(
        w, data, settings, after_reset=anchor == "reset", presence=presence, audit=audit
    ):
        if budget is not None and len(times) % 4096 == 0:
            budget.remaining()
        if len(times) >= MAX_SAMPLES:
            raise Limit(f"Scan exceeds {MAX_SAMPLES:,} samples. Select a shorter capture.")
        if columns is None:
            columns = []
            for name, _, _ in values:
                require(name in order, f"{name} must be an observed or candidate tap in the project")
                columns.append(1 << order[name])
        known = word = 0
        for mask, (_, _, value) in zip(columns, values, strict=True):
            if value in "01":
                known |= mask
                if value == "1":
                    word |= mask
        times.append(time)
        words.append((known, word))
    require(times, "No retained rising edges in the VCD")
    return times, words, len(columns)


def _project(plant, patterns):
    """Apply the plant's universally checked substitution to every local transfer.

    Retain even unrecorded control taps for reading advice. Independent inputs
    have an arbitrary completion on *each* history, so cannot decide an event.
    Row indices and states are unchanged. Only the query alphabet is packed.
    """
    keep, symbols = plant.project((1 << len(plant.ports)) - 1)
    moves = [(s, word, e, d, x) for (s, _, e, d, x), word in zip(plant.moves, symbols, strict=True)]
    table = SimpleNamespace(states=plant.states, ports=keep, moves=moves)

    def pack(word):
        return sum(1 << j for j, k in enumerate(keep) if word >> k & 1)

    return table, [(pack(mask), pack(value)) for mask, value in patterns], keep


def _fills(plant, patterns, end):
    """Physical tap and primary input bits to OR into either representative row.

    Unknown or unmapped independent bits take the same legal zero completion
    on both sides. Input numbering can differ from alphabetical tap order.
    """
    result = []
    for i in range(end):
        taps = patterns[i][1] & plant.independent
        drives = sum(1 << k for j, k in plant.replacements.items() if taps >> j & 1)
        result.append([taps, drives])
    return result


class Scan:
    """A certificate contains the plant, local transfer claims and aligned sample verdicts."""

    def __init__(
        self,
        project,
        data,
        settings,
        *,
        anchor="reachable",
        target=None,
        track=None,
        horizon=None,
        allocation=None,
        qualification=None,
        report_bus=None,
        single_flips=False,
        record=None,
        independent=False,
        pipeline=False,
        timeout=240,
    ):
        sources = [
            (k, path)
            for k, path in (("track", track), ("horizon", horizon), ("allocation", allocation))
            if path is not None
        ]
        require(
            len(sources) + (record is not None) <= 1,
            "Choose a single transition source",
        )
        require(
            type(independent) is bool and (not independent or (not sources and record is None)),
            "Choose symbolic inputs only for a new control model",
        )
        require(
            type(pipeline) is bool
            and (not pipeline or (not independent and not sources and record is None)),
            "Select a pipeline only for a fresh capture",
        )
        self.project = project.fresh()
        self.anchor = anchor
        self.settings = settings = deepcopy(settings)
        require(
            report_bus is None or (qualification is not None and anchor == "reset"),
            "Use --report-bus with --from-qualification and --anchor reset",
        )
        if qualification is not None:
            require(
                not sources and not independent and not pipeline,
                "Use the qualification as the only transition source",
            )
            qualification._check()
            qualification.project.check_origin(self.project.origin)
            proof.receipt(qualification.problems, qualification.trees)
            require(
                set(settings.get("present", {})) == {p["net"] for p in qualification.pins},
                "Use the physical data and presence pins of the qualification",
            )
        self.audit = (
            Audit(qualification, report_bus, single_flips=single_flips)
            if report_bus is not None
            else None
        )
        self.binding = binding(
            self.project, data, settings, anchor, target, qualification, report_bus, single_flips
        )
        w, s = self.project.window, self.project.spec
        require(
            s.start == "reachable" and s.last == 0,
            "Scan needs start=reachable, a reset and zero history and delay, as for track",
        )
        budget = Budget(timeout)
        flags = {}
        self.times, patterns, self.channels = sample_words(
            w, data, settings, anchor, budget=budget, presence=flags, audit=self.audit
        )
        # Only short interactive reports need the mark of each physical copy.
        if self.audit and len(patterns) <= scan_viewer.MAX_DISPLAY:
            self.marks = flags
        if target is not None:
            integer(target, "sample to explain", 0, len(patterns) - 1)
        self._prefix = None
        if qualification is not None:
            plant = Line(self.project, budget, qualification.record["allocation"]["line"])
            self._prefix = qualification.trees[: len(plant.problems)]
        elif pipeline:
            plant = Line(self.project, budget)
        elif isinstance(record, dict) and record.get("format") == PIPELINE:
            require(isinstance(record.get("line"), dict), "Missing pipeline graph")
            plant = Line(self.project, budget, record["line"])
        elif sources:
            # A fresh scan needs only the checked transition prefix.
            kind, path = sources[0]
            plant, _, trees = reuse(self.project, path, kind, budget=budget)
            self._prefix = trees[: len(plant.problems)]
        elif record is not None:
            require(
                isinstance(record, dict) and record.get("format") in (FORMAT, PROJECTED),
                "Expected a scan bundle",
            )
            require(isinstance(record.get("plant"), dict), "Missing transition certificate")
            plant = Plant(self.project, record=record["plant"])
        else:
            plant = Plant(self.project, budget=budget, independent=independent, auto_project=True)
        budget.remaining()
        self.plant = plant
        self.signals = [t.label for t in w.all_taps]
        require(not flags or isinstance(plant, Line), "Presence bits require a pipeline")
        self.delivery = None
        if isinstance(plant, Line):
            if flags:
                self.delivery = Delivery(plant, flags, budget)
            self.tables = self.sweep = AlignedSweep(plant, patterns, anchor, budget)
            self.focus = self.sweep.focus() if target is None else target
            self.record = {
                "format": PIPELINE,
                "line": plant.model,
                "signals": self.signals,
                "detail": self.sweep.explain(self.focus),
            }
            self.problems = [*plant.problems, *self.tables.problems]
            if self.audit:
                self.problems.extend(self.audit.check(self.sweep, self.times, budget))
                self.record["flag_audit"] = deepcopy(self.audit.summary)
            if record is not None:
                require(canonical(record) == canonical(self.record), "Changed pipeline scan evidence")
            self.trees = None
            budget.remaining()
            return
        # Older compressed bundles use literal row products. Match their
        # exact NAND frame on replay without weakening any obligation.
        factor = record is None or record.get("products") == "shared/1"
        model, queries, positions = plant, patterns, None
        projected = bool(plant.record.get("independent"))
        if projected:
            model, queries, positions = _project(plant, patterns)
        self.tables = Transfers(model, budget, factor=factor)
        initial = sum(1 << i for i in plant.initial) if anchor == "reset" else self.tables.all_states
        self.sweep = sweep = Sweep(
            self.tables, queries, initial, physical=patterns, positions=positions
        )
        budget.remaining()
        self.focus = sweep.focus() if target is None else target
        detail = sweep.explain(self.focus)
        if projected and detail:
            detail["fills"] = _fills(plant, patterns, detail["end"])
        budget.remaining()
        self.record = {
            "format": PROJECTED if projected else FORMAT,
            **({"products": "shared/1"} if self.tables.compressed and factor else {}),
            "plant": plant.record,
            **({"transfer_pins": positions} if projected else {}),
            "signals": self.signals,
            "initial": initial,
            "detail": detail,
        }
        if record is not None:
            require(
                canonical(record) == canonical(self.record),
                "Scan histories or transition evidence changed",
            )
        self.problems = [*plant.problems, *self.tables.problems]
        self.trees = None

    def witness_move(self, side, sample):
        """Reconstruct a full (source, taps, event, successor, input) step."""
        detail = self.record["detail"]
        if isinstance(self.plant, Line):
            return self.sweep.move(detail, side, sample)
        row = self.plant.moves[detail[side][sample]]
        if "fills" not in detail:
            return row
        taps, drives = detail["fills"][sample]
        s, word, event, d, stimulus = row
        return [s, word | taps, event, d, stimulus | drives]

    def certify(self, trees=None, timeout=240):
        if trees is None and self._prefix is not None:
            trees = [*self._prefix, *([0] for _ in self.problems[len(self._prefix) :])]
        self.trees = proof.check(self.problems, trees, timeout=timeout)

    def report(self):
        # Callers commonly annotate a report. The evidence must keep its original
        # names, physical pin mapping, source binding and witness data.
        return deepcopy(self._report())

    def _report(self):
        t, scan = self.focus, self.sweep
        n = scan.count
        now = scan.decided(t)
        detail = self.record["detail"]
        known = sum(mask.bit_count() for mask, _ in scan.patterns)
        extra = {}
        if self.tables.compressed:
            free = [q.seeds.count(2) for q in self.tables.problems]
            extra["compression"] = {
                "universal_transfers": sum(n > 0 for n in free),
                "free_seed_bits": sum(free),
                "transfer_words": self.tables.words,
            }
        return {
            "format": self.record["format"],
            "binding": self.binding,
            **(
                {"transfer_pins": self.record["transfer_pins"], **self.plant.payload_info()}
                if "transfer_pins" in self.record
                else {}
            ),
            "top": self.project.spec.top,
            "event": self.project.spec.event,
            "assume": list(self.project.spec.assume),
            "anchor": self.anchor,
            "settings": self.settings,
            **(
                {
                    "reset_assumption": {
                        "signal": self.project.spec.reset,
                        "inactive": 1 - self.project.spec.active,
                    }
                }
                if self.settings["reset"] is None
                else {}
            ),
            "status": "compatible" if scan.conflict is None else "inconsistent",
            "first_conflict": scan.conflict,
            "samples": n,
            "mapped_channels": self.channels,
            "known": known,
            "unknown": n * self.channels - known,
            "signals": self.signals,
            **({"delivery": self.delivery.summary()} if self.delivery else {}),
            **({"flag_audit": self.record["flag_audit"]} if self.audit else {}),
            "counts": {name: scan.final.count(code) for code, name in enumerate(NAMES)},
            "delayed": sum(
                a == 3 and b in (1, 2) for a, b in zip(scan.online, scan.final, strict=True)
            ),
            "longest_delay": max(
                (scan.decided(i) - i for i in range(n) if scan.decided(i) is not None), default=None
            ),
            "focus": {
                "sample": t,
                "time": self.times[t],
                "online": NAMES[scan.online[t]],
                "verdict": NAMES[scan.final[t]],
                "decided_at": now,
                "delay": None if now is None else now - t,
                "opposed_through": detail["end"] - 1 if detail else None,
                "single_reads": detail["single_reads"] if detail else None,
                "nearest": [
                    {
                        "signal": self.signals[x["pin"]],
                        "sample": x["sample"],
                        "failure_if": x["failure_if"],
                    }
                    for x in detail["nearest"]
                ]
                if detail
                else [],
            },
            "proof": "rattle" if self.trees is not None else "unchecked",
            "questions": len(self.problems),
            "transfers": len(self.tables.problems),
            **extra,
            **(
                {
                    "pipeline": {
                        "depth": self.plant.depth,
                        "ages": list(self.plant.ages),
                        "distinct_rows": sum(len(p.rows) for p in self.tables.problems),
                    }
                }
                if isinstance(self.plant, Line)
                else {
                    "states": len(self.plant.states),
                    "moves": len(self.plant.moves),
                    "max_reverse_masks": scan.width,
                }
            ),
        }

    def timeline(self):
        out = io.StringIO(newline="")
        rows = csv.writer(out, lineterminator="\n")
        rows.writerow(
            [
                "sample",
                "time",
                "online",
                "verdict",
                "decided_at",
                "delay",
                "clear_end",
                "failure_end",
                "known_mask",
                "observed_word",
                *(["delivery"] if self.delivery else []),
                *(["reported_flags", "possible_flags"] if self.audit else []),
                *(
                    ["flip_report", "flip_present", "flip_probe"]
                    if self.audit and self.audit.flips
                    else []
                ),
            ]
        )
        s = self.sweep
        for i, time in enumerate(self.times):
            decision = s.decided(i)
            known, value = s.patterns[i]
            rows.writerow(
                [
                    i,
                    time,
                    NAMES[s.online[i]],
                    NAMES[s.final[i]],
                    decision,
                    decision - i if decision is not None else None,
                    *(s.ends[i] or (None, None)),
                    hex(known),
                    hex(value),
                    *([self.delivery.status(i)] if self.delivery else []),
                    *(self.audit.timeline(i) if self.audit else []),
                ]
            )
        return out.getvalue().encode()

    def files(self):
        return {
            "scan.json": canonical(self.record),
            "timeline.csv": self.timeline(),
            "report.json": canonical(self.report()),
            **proof.artifacts(self.problems, self.trees),
        }

    def render(self, files):
        return scan_viewer.render([scan_viewer.case(self, files)])

    def save(self, path):
        require(self.trees, "A scan requires native verification")
        files = self.files()
        if self.sweep.count <= scan_viewer.MAX_DISPLAY:
            files["report.html"] = self.render(files)
        write_files(path, self.binding, files)

    @classmethod
    def replay(
        cls,
        project,
        data,
        settings,
        path,
        *,
        anchor="reachable",
        target=None,
        timeout=240,
        qualification=None,
        report_bus=None,
        single_flips=False,
    ):
        files = read_files(
            path,
            binding(project, data, settings, anchor, target, qualification, report_bus, single_flips),
        )
        result = cls(
            project,
            data,
            settings,
            anchor=anchor,
            target=target,
            record=read_record(files, "scan.json"),
            qualification=qualification,
            report_bus=report_bus,
            single_flips=single_flips,
            timeout=timeout,
        )
        verify_artifacts(result, files, timeout, viewer=True)
        return result


def run(args):
    from .cli import capture_inputs

    require(proof.executable(), "Scan requires a native checker. Run ww doctor.")
    source = args.from_track or args.from_horizon or args.from_allocation or args.from_qualification
    require(
        not args.from_qualification or (args.tap_bus and args.present_bus),
        "Use --from-qualification with --tap-bus and --present-bus",
    )
    require(
        args.report_bus is None or (args.from_qualification and args.anchor == "reset"),
        "Use --report-bus with --from-qualification and --anchor reset",
    )
    require(not args.single_flips or args.report_bus, "Use --single-flips with --report-bus")
    qualified = None
    require(
        (args.plan is not None) == (args.from_allocation is not None and args.tap_bus is not None),
        "Choose --plan NAME together with --from-allocation and --tap-bus",
    )
    require(
        args.tap_bus is not None or not (args.replay and source),
        "Replay uses the scan bundle alone unless --tap-bus needs the exported pin order",
    )
    require(
        not ((args.independent or args.pipeline) and args.replay),
        "Replay uses the saved input projection",
    )
    require(not args.present_bus or args.tap_bus, "Use --present-bus with --tap-bus")
    project, data, settings = capture_inputs(args)
    schedule = None
    if args.tap_bus is not None:
        from .capture import tap_bus
        from .horizon import Horizon
        from .tracking import Tracker

        require(not args.probe, "Use either --tap-bus or explicit --probe mappings")
        require(
            source is not None,
            "--tap-bus needs --from-track, --from-horizon, --from-allocation or --from-qualification",
        )
        # Never take a pin order straight from a saved report. Reconstruct
        # the monitor, check its evidence and compare the actual HDL bytes.
        if args.from_qualification:
            from .qualify import Qualification

            qualified = monitor = Qualification.replay(
                project, source, timeout=args.timeout, eda=False
            )
        elif args.from_allocation:
            from .allocation import Allocation

            curve = Allocation.replay(project, source, timeout=args.timeout, eda=False)
            points = {q.name: q for q in curve.points}
            require(points, "No reporter in this allocation")
            require(args.plan in points, "Unknown allocation plan. Choose from " + ", ".join(points))
            monitor = points[args.plan].tail
        else:
            owner = Tracker if args.from_track else Horizon
            monitor = owner.replay(project, source, timeout=args.timeout, eda=False).monitor
        require(monitor is not None, "The selected bundle does not contain a monitor")
        settings["map"] = tap_bus(data, args.tap_bus, monitor.pins)
        require(
            bool(args.present_bus) == bool(qualified or getattr(monitor, "erasures", 0)),
            "Include --present-bus for qualified or erasure-tolerant plans only. Use --probe for a recording already masked with X.",
        )
        if args.present_bus:
            settings["present"] = tap_bus(data, args.present_bus, monitor.pins)
            if args.anchor == "reset":
                timing = qualified.rtl if qualified else monitor
                schedule = (timing.prior, timing.delay)
    options = {
        "anchor": args.anchor,
        "target": args.at,
        "timeout": args.timeout,
        "qualification": qualified,
        "report_bus": args.report_bus,
        "single_flips": args.single_flips,
    }
    if args.replay:
        result = Scan.replay(project, data, settings, args.replay, **options)
    else:
        result = Scan(
            project,
            data,
            settings,
            track=args.from_track,
            horizon=args.from_horizon,
            allocation=args.from_allocation,
            independent=args.independent,
            pipeline=args.pipeline,
            **options,
        )
        result.certify(timeout=args.timeout)
        if args.out:
            result.save(args.out)
    report = result.report()
    if args.json:
        print(json.dumps(report, sort_keys=True))
        return
    if args.out:
        report_path = args.out / (
            "report.html" if result.sweep.count <= scan_viewer.MAX_DISPLAY else "timeline.csv"
        )
        print(f"  See {report_path}")
    f = report["focus"]
    print(
        f"{report['top']}  ·  {report['event']}  ·  {report['samples']} samples  ·  {report['anchor']} entry"
    )
    if extra := report.get("independent_inputs"):
        print(f"  Preserved {len(extra)} independent data pins · {report['moves']} control moves")
    if report["anchor"] == "reset":
        print("  Entry covers all reset states. Data on the skipped reset edge is unconstrained.")
    if assumed := report.get("reset_assumption"):
        print(
            f"  Reset assumed inactive ({assumed['signal']}={assumed['inactive']}) throughout "
            "the retained capture. Use --reset-net PATH to check it."
        )
    if report["assume"]:
        print("  RTL assumptions  ·  " + "  ·  ".join(report["assume"]))
    if delivery := report.get("delivery"):
        print(
            f"  Event copies · {delivery['received']} marked present · {delivery['lost']} lost · {delivery['uncertain']} uncertain · {delivery['pending']} incomplete"
        )
        print("  Presence counts flags only. A marked X or Z value still leaves the data unknown.")
        if delivery["lost"]:
            print("  " + result.delivery.loss_note(schedule, qualified=bool(qualified)))
    if audit := report.get("flag_audit"):
        print(f"  Reporter flags · {audit['status']} · valid, known, alarm, prior sticky")
        if mismatch := audit.get("first_mismatch"):
            print(
                f"  First mismatch at sample {mismatch['sample']}  ·  saw {mismatch['observed']}  ·  allowed {' or '.join(mismatch['expected'])}"
            )
            span = mismatch["reports"]
            if span["needs_reset"]:
                print("  The conflict depends on the measured reset and the report prefix.")
            else:
                print(
                    f"  With the taps fixed, reports {span['start']} through {mismatch['sample']} conflict for either entering sticky value."
                )
        elif "exact" in audit:
            print(f"  {audit['exact']} exact matches  ·  {audit['partial']} partial comparisons")
        if (flips := audit.get("single_flips", {})).get("status") == "checked":
            print(f"  Single-bit changes consistent with the entire trace  ·  {flips['count']}")
            for choice in flips["examples"]:
                field, bit = choice["field"], choice["bit"]
                label = (
                    choice["name"] if field == "report" else f"{field} lane {bit} ({choice['name']})"
                )
                when = (
                    f"report {choice['report']}"
                    if choice["report"] is not None
                    else "reset value"
                    if choice["source"] is None
                    else "no report in this capture"
                )
                print(
                    f"    Sample {choice['sample']}  ·  {label}  {choice['before']} → {choice['after']}  ·  {when}"
                )
            if flips["count"] > len(flips["examples"]):
                print("  Showing the first 12. Save with -o for every position in timeline.csv.")
            print("  These are alternative explanations. No observations were changed.")
    if report["first_conflict"] is not None:
        print(
            f"  Inconsistent at sample {report['first_conflict']}. No complete execution matches the trace."
        )
    else:
        count = report["counts"]
        print(
            f"  {count['failure']} failure  ·  {count['clear']} clear  ·  {count['ambiguous']} ambiguous  ·  {report['delayed']} resolved later"
        )
        print(
            f"  Sample {f['sample']}  ·  {f['online']} at the time  ·  {f['verdict']} on the full trace"
        )
        if f["decided_at"] is not None:
            print(f"  First decided at sample {f['decided_at']}  ·  delay {f['delay']}")
        if f["single_reads"] is not None:
            print(
                f"  In the prefix through {f['opposed_through']}, {f['single_reads']} single readings would each settle the question."
            )
            if result.audit and f["single_reads"]:
                print("  These require reliable measurements. The flag audit stays unchanged.")
            for r in f["nearest"][:5]:
                site = ""
                if result.audit:
                    pins = list(result.audit.ages)
                    due = f["sample"] + result.audit.delay
                    name = r["signal"]
                    site = (
                        f"  ·  Installed lane {pins.index(name)}"
                        if name in pins
                        else "  ·  Extra probe"
                    )
                    if result.audit.first_due <= due < r["sample"]:
                        site += f" · after report {due}"
                print(f"    {r['signal']} at {r['sample']}  ·  failure if {r['failure_if']}{site}")
    kind = "first-reading matrices" if "pipeline" in report else "capture transfers"
    print(
        f"  Rattle accepted {report['questions']} obligations including {report['transfers']} {kind}"
    )
    if compressed := report.get("compression"):
        print(
            f"  {compressed['universal_transfers']} transfer certificates cover multiple inputs"
            f"  ·  {compressed['transfer_words']:,} transfer words"
        )
