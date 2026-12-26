"""Keep an allocation's physical lanes and distinguish a lost reading from a clear event."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from . import proof
from .allocation import Allocation
from .attachment import check_attachment, source_attachment
from .common import canonical, digest
from .engine import Project, read_files, read_record, verify_artifacts, write_files
from .hardware import exposed, instrumented
from .pipeline import Pipeline
from .qualified_checks import questions
from .qualified_rtl import QualifiedRTL
from .spec import load_project, require
from .validation import check_preservation, ice40

FORMAT = "wirewitness.qualified/1"
WORD_FORMAT = "wirewitness.qualified/word/1"


class Qualification:
    """A self-contained refinement. The original price claim keeps its original loss model."""

    def __init__(self, source, name, *, block=1, delay_ram=False, timeout=300):
        require(isinstance(source, Pipeline), "Qualification needs a pipeline allocation")
        source._check()
        point = next((p for p in source.points if p.name == name), None)
        require(point is not None, "Unknown pipeline plan. Use a name such as b4 from ww allocate.")
        project = self.project = source.project.fresh()
        self._origin = project.origin
        tail = point.tail
        tail._installation(project)
        by_name = {source.plant.w.all_taps[i].label: source.plant.ages[i] for i in tail.chosen}
        ages = tuple(by_name[p["net"]] for p in tail.pins)
        self.rtl = QualifiedRTL(ages, source.time.delay, source.time.prior, block, delay_ram)
        self.pins = [{**p, "age": age} for p, age in zip(tail.pins, ages, strict=True)]
        self.record = {
            "format": WORD_FORMAT if delay_ram else FORMAT,
            "allocation": deepcopy(source.record),
            "plan": name,
            **({"blocks": list(self.rtl.bank.blocks)} if delay_ram else {"block": block}),
        }
        self.price = point.cost
        self._hardware = self.rtl.files()
        attached = source_attachment(project.circuit, self.pins, masked=True, qualified=True)
        if attached is not None:
            self._hardware["attached.sv"] = attached
        self._hardware["instrumented.sv"] = instrumented(
            project.window, tail, masked=True, qualified=True
        )
        cuts = questions(self.rtl, self._hardware["monitor.sv"], timeout)
        self.problems = [*source.problems, *cuts]
        self.cut_count = len(cuts)
        self._prefix = deepcopy(list(source.trees)) if source.trees else None
        self.trees = self.mapping = None
        self.eda = {}
        self._bound = self._identity()

    def _identity(self):
        return digest(
            canonical(
                [
                    self.record,
                    self.pins,
                    self.price,
                    self.cut_count,
                    vars(self.rtl),
                    {k: digest(v.encode()) for k, v in self._hardware.items()},
                    [p.summary() for p in self.problems],
                ]
            )
        )

    def _check(self):
        self.project.check_origin(self._origin)
        require(self._identity() == self._bound, "Changed qualification subject or hardware")

    def certify(self, trees=None, timeout=300):
        self._check()
        self.trees = proof.check(
            self.problems, trees, timeout, prefix=self._prefix if trees is None else None
        )

    def validate(self, timeout=300):
        self._check()
        files = self._hardware
        checks = self.rtl.validate(files, timeout)
        project = self.project.fresh()
        c = project.circuit
        taps = exposed(c, self.pins)["modules"]["ww_exposed"]["ports"]["ww_taps"]
        with TemporaryDirectory(prefix="ww-install-") as wd:
            job = Path(wd)
            for key in ("monitor.sv", "instrumented.sv"):
                (job / key).write_text(files[key])
            checks["dut_preservation"] = check_preservation(
                job, c, "monitor.sv", timeout, taps, masked=True, qualified=True
            )
        if "attached.sv" in files:
            checks["attachment"] = check_attachment(
                c,
                self.pins,
                project.sources,
                files["monitor.sv"],
                files["attached.sv"],
                masked=True,
                qualified=True,
                timeout=timeout,
            )
        self.eda = checks

    def synth(self, route=False, timeout=300):
        self._check()
        self.mapping = ice40(self._hardware["monitor.sv"], route=route, timeout=timeout)

    def report(self):
        self._check()
        spec = self.project.spec
        r = self.rtl
        pending = r.delay - min(r.ages)
        codes = 3**pending
        return deepcopy(
            {
                "format": self.record["format"],
                "binding": self.project.binding,
                "top": spec.top,
                "event": spec.event,
                "clock": spec.clock,
                "reset": {"signal": spec.reset, "active": spec.active},
                "assume": list(spec.assume),
                "sampling_phase": "before_rising_edge",
                "delay": r.delay,
                "history": r.prior,
                "first_due": r.fill,
                "allocation_sha256": digest(canonical(self.record["allocation"])),
                "plan": self.record["plan"],
                "fixed_probe_cost": self.price,
                "pins": self.pins,
                "loss_model": "arbitrary_marked_omissions",
                "monitor": {
                    "trits": pending,
                    **({"storage": "shared_word_ram"} if r.ram else {"block": r.block}),
                    "data_codes": codes,
                    "data_bit_floor": (codes - 1).bit_length(),
                    **r.stats(),
                },
                "proof": "rattle" if self.trees else "unchecked",
                "questions": len(self.problems),
                "reporter_questions": self.cut_count,
                "eda": self.eda,
                "mapping": self.mapping,
            }
        )

    def files(self):
        return {
            "qualification.json": canonical(self.record),
            "report.json": canonical(self.report()),
            **proof.artifacts(self.problems, self.trees),
            **{k: v.encode() for k, v in self._hardware.items()},
        }

    def save(self, path):
        require(self.trees and self.eda, "Qualify the reporter and its installation before saving")
        write_files(path, self.project.binding, self.files())

    @classmethod
    def replay(cls, project, path, *, timeout=300, eda=True):
        data = read_files(path, project.binding)
        rec = read_record(data, "qualification.json")
        delay_ram = rec.get("format") == WORD_FORMAT
        require(
            rec.get("format") in (FORMAT, WORD_FORMAT)
            and isinstance(rec.get("allocation"), dict)
            and set(rec) == {"format", "allocation", "plan", "blocks" if delay_ram else "block"},
            "Expected a pipeline qualification with its allocation record",
        )
        source = Pipeline(project, rec["allocation"], timeout=timeout)
        obj = cls(source, rec["plan"], block=rec.get("block", 1), delay_ram=delay_ram, timeout=timeout)
        require(canonical(obj.record) == canonical(rec), "Changed qualification schedule")
        verify_artifacts(obj, data, timeout, measurements=True)
        if eda:
            obj.validate(timeout)
        return obj


def run(args):
    require(proof.executable(), "Qualification needs the native checker. Run ww doctor.")
    path = args.replay or args.out
    if args.replay:
        require(
            args.from_allocation is args.plan is args.block is None and not args.delay_ram,
            "Replay uses the embedded allocation, plan and packing",
        )
    else:
        require(args.from_allocation and args.plan, "Supply --from-allocation and --plan")
        require(not args.no_eda, "--no-eda is for replay only")
        require(not path.exists() and not path.is_symlink(), "Choose a fresh output directory")
    project = Project(*load_project(args.project), seconds=args.timeout)
    if args.replay:
        obj = Qualification.replay(project, path, timeout=args.timeout, eda=not args.no_eda)
    else:
        source = Allocation.replay(project, args.from_allocation, timeout=args.timeout, eda=False)
        obj = Qualification(
            source,
            args.plan,
            block=1 if args.block is None else args.block,
            delay_ram=args.delay_ram,
            timeout=args.timeout,
        )
        obj.certify(timeout=args.timeout)
        obj.validate(args.timeout)
    if args.synth or args.route:
        obj.synth(route=args.route, timeout=args.timeout)
    if not args.replay:
        obj.save(path)
    report = obj.report()
    if args.json:
        print(json.dumps(report, sort_keys=True))
        return
    m = report["monitor"]
    print(f"{report['plan']}  ·  {report['event']}  ·  first due at sample {report['first_due']}")
    for pin in report["pins"]:
        print(f"  probe[{pin['index']}]  {pin['net']}  ·  age {pin['age']}")
    print("  Mark each reliable reading in present. When valid, known=0 means every copy was lost.")
    print(f"  {m['trits']} pending trits  ·  {m['data_bits']} data bits (floor {m['data_bit_floor']})")
    if obj.rtl.ram:
        print(
            f"  {m['depth']} clocks × {m['word_bits']} RAM lanes  ·  {m['ram_bits']} declared RAM bits"
            f"  ·  {m['register_bits']} register bits including the read port"
        )
    else:
        print(f"  {m['state_bits']} total register bits")
    print(f"  Rattle accepted {report['questions']} obligations  ·  {path}")
    if report["mapping"]:
        mapping = report["mapping"]
        print(f"  iCE40  ·  {mapping['ff']} FF  ·  {mapping['lut4']} LUT4  ·  {mapping['ram']} RAM")


def add_parser(sub):
    p = sub.add_parser("qualify", help="report unknown in hardware when a pipeline loses every copy")
    p.add_argument("project", type=Path)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("-o", "--out", type=Path, help="new reporter and evidence directory")
    mode.add_argument("--replay", type=Path, help="recheck a self-contained qualification")
    p.add_argument("--from-allocation", type=Path, help="pipeline allocation to replay before export")
    p.add_argument("--plan", help="fixed lane set from ww allocate, for example b4")
    storage = p.add_mutually_exclusive_group()
    storage.add_argument(
        "--block", type=int, choices=range(1, 6), help="maximum trits per register block (default 1)"
    )
    storage.add_argument(
        "--delay-ram",
        action="store_true",
        help="share a synchronous word RAM across gaps between taps",
    )
    p.add_argument(
        "--no-eda", action="store_true", help="skip extra SAT and simulation on replay only"
    )
    p.add_argument("--synth", action="store_true", help="map this monitor to iCE40")
    p.add_argument("--route", action="store_true", help="also estimate placement on iCE40 HX8K CT256")
    p.add_argument("--timeout", type=float, default=300, help="seconds per analysis or external check")
    p.add_argument("--json", action="store_true", help="emit a machine-readable report")
    p.set_defaults(run=run)
