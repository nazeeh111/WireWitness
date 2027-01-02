"""CLI for planning, exporting and independently checking an observation experiment."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from . import __version__, proof, replay
from .common import Budget, Error, Limit
from .engine import MAX_FILE_BYTES, Project, outside_evidence, verify_bundle, write_bundle
from .spec import load_project

EXAMPLES = Path(__file__).with_name("examples")
TITLES = {
    "observable": "Observable with the current probes",
    "repair": "Additional probes required",
    "over_budget": "Minimum repair exceeds budget",
    "hidden": "Hidden even with every offered probe",
    "constant": "The event is constant in this window",
}


def doctor():
    ok = True
    print(f"WireWitness {__version__} · Python {sys.version.split()[0]}")
    for name, flag, required in (
        ("yosys", "-V", True),
        ("z3", "-version", True),
        ("iverilog", "-V", True),
        ("vvp", "-V", True),
        ("nextpnr-ice40", "--version", False),
    ):
        command = shutil.which(name)
        if not command:
            print(f"  {name:<19} missing" + (" (optional)" if not required else ""))
            ok &= not required
            continue
        # Some OSS CAD launchers create HOME-relative files, even for
        # --version, and may split absolute paths that contain spaces.
        with TemporaryDirectory(prefix="ww-doctor-") as directory:
            p = subprocess.run(
                [os.path.abspath(command), flag],
                cwd=directory,
                env={**os.environ, "HOME": "."},
                check=False,
                capture_output=True,
                timeout=15,
                text=True,
            )
        version = (p.stdout or p.stderr).strip().splitlines()
        summary = version[0] if version else "version unknown"
        if p.returncode:
            summary = f"version check exited {p.returncode}" + (" (optional)" if not required else "")
        print(f"  {name:<19} {summary}")
        ok &= p.returncode == 0 or not required
    kernel = proof.executable()
    print(f"  {'Rattle kernel':<19} {kernel or 'missing'}")
    companion = replay.executable(kernel)
    print(f"  {'Rattle replay':<19} {companion or 'absent (legacy kernel only)'}")
    if not companion:
        ok = False
        print("  Install wirewitness-replay beside the kernel or set WIREWITNESS_REPLAY.")
    if kernel:
        from .matrix import Matrix
        from .model_claim import ModelClaim
        from .obligations import Problem
        from .optimum import Optimum
        from .packing import Payment

        sample = Problem("self-test", ["x"], [2], [(0, 0), (0, 1), (2, 2)], 3)
        inputs = ["false", "true", "x"]
        trials = [([0, 1, 1], [0, 1, 0])]
        price = ModelClaim(inputs, [], 1, 2, [], [[2]], trials, Payment([7], 7, [(0, 7, {0})]))
        hidden = ModelClaim(inputs, [], 1, 2, [0], [], trials, None)
        optimum = Optimum(price, [1], [], 2, [2])
        cut = ModelClaim(inputs, [(2, 2), (3, 3)], 1, 4, [], [[3]], trials, price.payment)
        prefix = Optimum(cut, [1], [(2, 2)], 3, [3], prefix=1)
        try:
            matrix = Matrix(
                "two rows",
                tuple(inputs),
                ((2, 2), (2, 3), (4, 4)),
                5,
                (bytes([0, 1, 0]), bytes([0, 1, 1])),
            )
            accepted = proof.check([sample, price, hidden, optimum, prefix, matrix])
        except Error as exc:
            raise Error(
                "Kernel self-test failed. Check that the native executable supports "
                f"matrix proofs (WireWitness 0.5 or newer).\n{exc}"
            ) from exc
        if accepted != [[1, 0, 0, 0], [0], [0], [1, 2, 0, 0], [1, 3, 0, 0], [0]]:
            raise Error("Kernel self-test failed")
        print(
            "  Native split tree, price, impossibility, detector, prefix and matrix self-tests passed"
        )
        if accepted.replay_hash:
            print(f"  Confined replay passed  {accepted.replay_hash}")
    else:
        print("  Build the kernel for checked results. Use --explore only for preliminary searches.")
        ok = False
    return 0 if ok else 1


def replay_file(args):
    report = replay.transcript(args.file, proof.executable(), args.timeout, MAX_FILE_BYTES)
    if args.json:
        print(json.dumps(report, sort_keys=True))
        return
    print(f"Rattle accepted {report['bytes']:,} transcript bytes")
    print(f"  Transcript SHA-256  {report['transcript_sha256']}")
    print(f"  Checker SHA-256     {report['replay_sha256']}")
    print("Transcript only. Use project verification to bind the claims to RTL and sampling.")


def load(args):
    if args.command == "demo":
        return load_project(EXAMPLES / (args.example + ".json"))
    cfg, sources = load_project(args.project)
    for key in ("history", "delay", "budget", "event"):
        value = getattr(args, key, None)
        if value is not None:
            cfg[key] = value
    return cfg, sources


def example(args):
    cfg, sources = load_project(EXAMPLES / (args.example + ".json"))
    outside_evidence(args.out)
    args.out.mkdir(parents=True, exist_ok=True)
    data = {"project.json": json.dumps(cfg, indent=2) + "\n", **sources}
    if any((args.out / name).exists() or (args.out / name).is_symlink() for name in data):
        raise Error("The example would overwrite existing files. Choose an empty directory.")
    for k, v in data.items():
        with (args.out / k).open("x", encoding="utf-8") as file:
            file.write(v)
    print(args.out / "project.json")


def show(result, as_json=False, out=None):
    report = result.report()
    if as_json:
        print(json.dumps(report, sort_keys=True))
        return
    s = result.w.spec
    checked = report["proof"] == "rattle"
    print(f"{s.top}  ·  {TITLES[result.status]}" + ("" if checked else "  [UNCHECKED]"))
    print(f"  {s.event}  ·  {s.history} prior cycle(s)  ·  {s.delay} cycle(s) of delay")
    print(
        "  "
        + (
            "First complete window after reset"
            if s.start == "reset"
            else f"Sliding window from {len(result.w.domain.states)} reset-reachable states"
            if result.w.domain
            else "Sliding window from arbitrary state"
        )
    )
    if s.assume:
        print("  Conditional on " + " and ".join(s.assume))
    if result.status == "constant":
        print(
            "  "
            + ("Always fails" if report["constant"] else "No failure in this domain")
            + " — check for vacuity"
        )
    if result.cost is not None:
        names = [
            f"{report['actions'][i]['name']} (through age {report['actions'][i]['depth']})"
            for i in report["selected"]
        ]
        print(
            f"  Cost {result.cost}"
            + (f" / {s.budget}" if s.budget is not None else "")
            + ("  ·  " + ", ".join(names) if names else "")
        )
        print("  Monitor inputs  " + (", ".join(p["net"] for p in report["pins"]) or "constant"))
    if memory := report.get("memory"):
        label = "Total window function" if checked else "Proposed window encoding"
        print(
            f"  {label}  ·  {memory['data_states']} states"
            f"  ·  stored data bits {memory['data_bits']}  ·  direct history {report['metrics']['history_ff']}"
        )
        if "counter" in memory:
            print("  Saturating run-length counter")
    if report["traces"]["pairs"]:
        pairs = len(report["traces"]["pairs"])
        where = f"  ·  see {out / 'witnesses.vcd'}" if out else ""
        print(f"  {pairs} conflicting pair{'s' if pairs != 1 else ''}{where}")
    if checked:
        print(f"  Rattle accepted {len(result.problems)} obligations")
        if result.certificate_path == "optimum":
            print("  One NAND model binds detector correctness, price and optimality")
            for question in report["proof_questions"]:
                if prefix := question.get("prefix_gates"):
                    print(
                        f"  Joint proof  ·  {prefix:,} gates before splitting  ·  "
                        f"{question['leaves']:,} leaves"
                    )
        elif result.certificate_path == "bound_and_miter":
            print("  Model-bound price and separate detector proof")
        elif result.certificate_path == "cover_and_miter":
            print("  Boolean cover exclusion and separate detector proof")
        elif result.certificate_path == "miter":
            print("  Separate equivalence proof for a zero-cost detector")
        elif result.certificate_path == "hidden":
            print("  One opposed pair survives every offered observation")
    else:
        print("  Exploratory result. The native proof machine did not run.")
    if report["eda"]:
        print("  Independent checks  " + ", ".join(k for k, v in report["eda"].items() if v))
    if report["mapping"]:
        stats = report["mapping"]
        print(f"  iCE40 standalone  {stats['lut4']} LUT4, {stats['ff']} FF")
    if out:
        print(f"  Bundle  {out}")


def build(args):
    if not args.explore and proof.executable() is None:
        raise Error("Checked builds need the native Rattle kernel. Run ./ww doctor or pass --explore.")
    cfg, sources = load(args)
    project = Project(cfg, sources, seconds=args.timeout, masked_writes=True)
    budget = Budget(seconds=args.timeout, max_calls=args.calls, max_leaves=args.fuel)
    result = project.search(
        budget, full_model=args.full_model, min_data=args.min_data, counter=args.counter
    )
    if args.counter:
        from .residual_counter import notice

        notice(result.memory)
    if not args.explore:
        result.certify(timeout=args.timeout, limit=budget.max_leaves)
    if not args.no_eda:
        result.validate(args.timeout)
    if args.synth or args.route:
        result.synth(args.route, args.timeout)
    if args.out:
        write_bundle(args.out, result)
    show(result, args.json, args.out)


def verify(args):
    project = Project(*load(args), seconds=args.timeout, masked_writes=True)
    result = verify_bundle(project, args.bundle, eda=not args.no_eda, timeout=args.timeout)
    if args.full_model and result.certificate_path not in ("optimum", "hidden"):
        raise Error(
            "This bundle uses separate claims. Build with --full-model for a joint certificate."
        )
    show(result, args.json, args.bundle)


def sweep(args):
    cfg, src = load(args)
    base = None
    results = []
    for delay in range(args.through + 1):
        project = Project(
            {**cfg, "delay": delay}, src, design=base, seconds=args.timeout, masked_writes=True
        )
        base = project.design
        results.append(project.search(Budget(seconds=args.timeout), full_model=args.full_model))
    if not args.explore:
        trees = iter(proof.check([p for r in results for p in r.problems], timeout=args.timeout))
        for result in results:
            result.proofs = [next(trees) for _ in result.problems]
    rows = []
    for result in results:
        s = result.w.spec
        rows.append(
            {
                "delay": s.delay,
                "status": result.status,
                "cost": result.cost,
                "proof": "rattle" if result.proofs else "unchecked",
                "certificate_path": result.certificate_path,
                "probes": [result.w.actions[i].name for i in result.record["selected"] or []],
                "logic": result.detector.metrics(result.w) if result.detector else None,
            }
        )
    if args.json:
        print(json.dumps(rows))
    else:
        print(
            "Rattle-checked placement frontier"
            if not args.explore
            else "UNCHECKED proposed placement and certificate paths"
        )
        print("Delay    Cost   History FF   Certificate         Additional probes")
        for r in rows:
            cost = "—" if r["cost"] is None else str(r["cost"])
            flops = str(r["logic"]["history_ff"]) if r["logic"] else "—"
            print(
                f"{r['delay']:>5}   {cost:>5}   {flops:>10}   {r['certificate_path']:<17}   "
                + (", ".join(r["probes"]) or r["status"])
            )


def inspect(args):
    from .rtl import Circuit, lower
    from .spec import Spec

    cfg, src = load(args)
    s = Spec.parse(cfg)
    c = Circuit(lower(s, src, args.timeout), s)
    if args.actions:
        from .window import Window

        choices = Window(c).public_actions()
        if args.json:
            print(json.dumps(choices))
        else:
            for i, a in enumerate(choices):
                print(
                    f"{i:>4}  {a['name']}  ·  age {a['depth']}  ·  cost {a['cost']}  ·  "
                    + ", ".join(a["signals"])
                )
        return
    rows = c.inventory()
    if args.json:
        print(json.dumps(rows))
    else:
        print(f"{s.top}  ·  {len(c.ff)} state bits  ·  {len(c.gates)} gates")
        for r in rows:
            print(
                f"{r['width']:>5}  {r['direction']:<9}  {r['name']}"
                + ("  [register]" if r["register"] else "")
            )


def studio(args):
    from .studio import serve

    serve(args.project, port=args.port, timeout=args.timeout, offline=args.offline)


def capture_inputs(args):
    from .capture import options, read_bytes
    from .spec import require

    if args.replay and (getattr(args, "explore", False) or args.out):
        raise Error("Use --replay by itself with the original project, capture and sampling options")
    project = Project(*load(args), seconds=args.timeout, masked_writes=True)
    mapping = {}
    for arg in args.probe:
        key, sep, path = arg.partition("=")
        require(sep and key and path and key not in mapping, "Provide each --probe once as NET=PATH")
        mapping[key] = path
    settings = options(project.spec, args.scope, args.clock, args.skip, mapping, args.reset_net)
    if args.post:
        settings["post"] = sorted(args.post)
    if args.hold:
        require(args.post, "--hold requires --post")
        settings["hold"] = sorted(args.hold)
    return project, read_bytes(args.capture), settings


def resolve(args):
    from .resolution import Resolution

    if args.uniform and not args.available:
        raise Error("--uniform requires channels from this VCD with --available")
    if args.frontier and not args.available:
        raise Error("--frontier requires channels from this VCD with --available")
    if args.available and args.answers is not None:
        raise Error("--available takes the answers from this VCD. Omit --answers.")
    project, data, settings = capture_inputs(args)
    factory, menu = Resolution, args.read
    if args.available:
        from .recorded import RecordedResolution

        factory, menu = RecordedResolution, args.available
        if args.frontier:
            from .priority import IncidentFrontier

            factory = IncidentFrontier
        elif args.uniform:
            from .uniform import UniformResolution

            factory = UniformResolution
    if args.replay:
        result = factory.replay(project, data, settings, menu, args.replay, args.timeout)
    else:
        result = factory(project, data, settings, menu, timeout=args.timeout)
    outcome = {} if args.available else result.follow(args.answers or "")
    if not args.replay and not args.explore:
        result.certify(args.timeout)
    if args.out:
        result.save(args.out)
    report = {**result.report(), **outcome}
    if "next" not in outcome:
        report.pop("next", None)
    if args.json:
        print(json.dumps(report, sort_keys=True))
        return
    print(
        f"{project.spec.top}  ·  Reads of this execution" + ("" if result.trees else "  [UNCHECKED]")
    )
    print(
        f"  {report['event']} at cycle {report['target_cycle']}  ·  {report['known_bits']} known bits"
    )
    from .settled import describe as describe_post

    describe_post(report)
    if args.available:
        print(
            f"  {len(result.menu)} available bits  ·  {report['omitted_unknown']} extra X/Z samples omitted"
        )
    if report["status"] == "inconsistent":
        print("  No legal execution fits the primary and extra measurements together")
    elif result.fixed is None:
        print("  No policy can guarantee a decision for every legal set of answers")
        if args.available:
            print(f"  Using all recorded answers here  {report['all_readings_status']}")
        else:
            print("  Two compatible executions disagree even with every offered reading")
    else:
        print(
            f"  Minimum fixed cost {result.fixed}  ·  Minimum worst-case adaptive cost {result.worst}"
        )
        fixed = [f"{result.menu[q][0]}@{result.menu[q][1]}" for q in report["fixed_readings"]]
        if fixed:
            print("  Fixed set  " + ", ".join(fixed))
        for q, bit in report["path"]:
            name, t, _ = result.menu[q]
            print(
                f"  Read {name} at cycle {t} = {bit}  ·  VCD time {report['edge_times'][t]} before the rising edge"
            )
        if report["status"] == "ask":
            name, t, price = result.menu[report["next"]]
            print(
                f"  Next  {name} at cycle {t}, immediately before the rising edge at VCD time {report['edge_times'][t]} (price {price})"
            )
            prefix = args.answers or ""
            print(f"  Continue with --answers {prefix}0 or --answers {prefix}1")
        else:
            print(f"  Outcome  {report['status']}  ·  Spent {report['spent']}")
    if args.uniform:
        u = report["uniform"]
        print(f"  Equal weight for each of {u['vectors']} feasible answer vectors")
        print(
            f"  Total {u['original_total']} → {u['total']} reads  ·  Worst case {u['worst']}  ·  {u['spent']} here"
        )
        labels = [f"{result.menu[q][0]}@{result.menu[q][1]}={b}" for q, b in u["path"]]
        print("  Uniform policy  " + ("  ".join(labels) or "No readings needed"))
    if args.frontier:
        print("  Retrospective policies chosen with knowledge of this recording")
        for point in report["frontier"]:
            labels = [f"{result.menu[q][0]}@{result.menu[q][1]}={b}" for q, b in point["path"]]
            print(
                f"    {point['spent']} here, at most {point['worst']} on any compatible run  "
                + "  ".join(labels)
            )
    print("  Read from this same execution. A new capture may have different hidden state.")
    if result.trees:
        print(f"  Rattle accepted {report['questions']} circuit obligations")
        if result.worst:
            print(f"  Replayed {report['lower_bound_nodes']} adversary nodes in the host")
    if args.out or args.replay:
        print(f"  Evidence  {args.out or args.replay}")


def diagnose(args):
    from .diagnosis import Diagnosis

    factory, options = Diagnosis, {}
    if args.minimum or args.survive:
        from .explanation import Explanation

        factory = Explanation
        options = {"loss": args.survive or "none", "full_model": args.full_model}
    elif args.full_model:
        raise Error("Use --full-model with --minimum or --survive")
    project, data, settings = capture_inputs(args)
    if args.replay:
        result = factory.replay(project, data, settings, args.replay, args.timeout, **options)
    else:
        result = factory(project, data, settings, timeout=args.timeout, **options)
        if not args.explore:
            result.certify(args.timeout)
        if args.out:
            result.save(args.out)
    r = result.report()
    if args.json:
        print(json.dumps(r, sort_keys=True))
        return
    verdict = {
        "failure": "Every compatible execution fails",
        "clear": "Every compatible execution is clear",
        "ambiguous": "The trace permits both failure and clear executions",
        "inconsistent": "No execution matches the trace and this model",
    }[result.status]
    print(f"{project.spec.top}  ·  {verdict}" + ("" if result.trees else "  [UNCHECKED]"))
    print(f"  {r['event']}  ·  VCD time {r['edge_times'][r['target_cycle']]} before the rising edge")
    print(f"  {r['known_bits']} measured bits  ·  {r['unknown_bits']} wildcard bits")
    from .settled import describe as describe_post

    describe_post(r)
    print("  " + ", ".join(f"{k} = {v}" for k, v in settings["map"].items()))
    if project.spec.reset:
        print(
            "  "
            + (
                "Reset checked at sampled edges"
                if args.reset_net
                else "Reset contract assumed. Use --reset-net PATH to check it."
            )
        )
    if project.spec.assume:
        print("  Conditional on " + " and ".join(project.spec.assume))
    if result.status != "ambiguous":
        if options:
            from .explanation import describe

            describe(r)
        else:
            print("  Irredundant reason" if r["reason"] else "  The model alone fixes this outcome")
        for f in r["reason"] or []:
            phase = " post" if f.get("phase") else ""
            print(f"    cycle {f['cycle']}{phase}  {f['signal']} = {f['value']}")
    if result.trees:
        print(f"  Rattle accepted {r['questions']} obligations")
    if args.out or args.replay:
        print(f"  Evidence  {args.out or args.replay}")


def guard(args):
    from .guard import Guard

    if not args.explore and proof.executable() is None:
        raise Error("A checked guard needs the native kernel. Run ./ww doctor or choose --explore.")
    if bool(args.replay) == bool(args.out):
        raise Error("Choose either --out for a new guard or --replay for existing evidence")
    p = Project(*load(args), seconds=args.timeout, masked_writes=True)
    if args.replay:
        if args.explore or args.action or args.synth or args.route:
            raise Error("Replay takes the selection from the bundle and always requires Rattle")
        result = Guard.replay(p, args.replay, args.timeout, eda=not args.no_eda)
    else:
        result = Guard(p, args.action, args.timeout)
        if not args.explore:
            result.certify(args.timeout, limit=args.fuel)
        if not args.no_eda:
            result.validate(args.timeout)
        if args.synth or args.route:
            result.synth(args.route, args.timeout)
        result.save(args.out)
    r = result.report()
    if args.json:
        print(json.dumps(r, sort_keys=True))
        return
    print(f"{p.spec.top}  ·  Partial observer" + ("" if result.trees else "  [UNCHECKED]"))
    print("  possible covers every failure · certain excludes every clear run")
    print("  ambiguous marks both outcomes · inconsistent marks impossible readings")
    print(f"  Cost {r['cost']}  ·  " + (", ".join(x["net"] for x in r["pins"]) or "constant"))
    if result.trees:
        print(f"  Rattle accepted {len(result.problems)} obligations")
    if result.mapping:
        print(f"  iCE40 standalone  {result.mapping['lut4']} LUT4, {result.mapping['ff']} FF")
    print(f"  Bundle  {args.out or args.replay}")


def parser():
    from . import (
        allocation_cli,
        channel,
        horizon,
        qualify,
        scan,
        tracking,
        trial,
        trial_diagnose,
        trial_wave,
        variants,
    )

    cli = argparse.ArgumentParser(
        prog="wirewitness", description="Compile an FPGA trigger or explain why no trigger can work."
    )
    cli.add_argument("--version", action="version", version=__version__)
    sub = cli.add_subparsers(dest="command", required=True)

    def command(name, fn, about):
        c = sub.add_parser(name, help=about)
        c.set_defaults(run=fn)
        return c

    command("doctor", lambda _: doctor(), "check local tool availability")
    reader = command("replay", replay_file, "check a closed.ww transcript without RTL or EDA tools")
    reader.description = (
        "Check the transcript only. Use WIREWITNESS_REPLAY to select the checker. "
        "Otherwise try the kernel's sibling, PATH and the checkout's build directory."
    )
    reader.add_argument("file", type=Path, help="path to closed.ww")
    reader.add_argument("--timeout", type=int, default=90)
    reader.add_argument("--json", action="store_true")
    init = command("init", example, "copy an editable example")
    init.add_argument("out", type=Path)
    choices = sorted(p.stem for p in EXAMPLES.glob("*.json"))
    init.add_argument("--example", choices=choices, default="mailbox")
    for name, fn, about in [
        ("build", build, "plan, synthesize and check a bundle"),
        ("demo", build, "compile a bundled experiment"),
        ("guard", guard, "compile a partial observer with possible and certain outputs"),
        ("scan", scan.run, "find when each event in a VCD first becomes decidable"),
        ("diagnose", diagnose, "explain a VCD capture under the project and replay its evidence"),
        ("resolve", resolve, "choose the cheapest next readings for the same captured execution"),
        ("inspect", inspect, "list retained RTL nets and widths"),
        ("verify", verify, "reconstruct and replay a bundle without placement search or Z3"),
        ("sweep", sweep, "compare instrumentation cost against allowed detection delay"),
        ("studio", studio, "serve the local interactive debugger"),
    ]:
        c = command(name, fn, about)
        if name == "demo":
            c.add_argument("example", choices=choices, nargs="?", default="mailbox")
        elif name == "studio":
            c.add_argument("project", type=Path, nargs="?")
            c.add_argument("--port", type=int, default=0)
            c.add_argument(
                "--offline",
                type=Path,
                metavar="HTML",
                help="write a standalone studio with RTL editor and recorded results",
            )
        else:
            c.add_argument("project", type=Path)
        c.add_argument(
            "--timeout", type=float, default=120, help="seconds per analysis or external check"
        )
        if name != "studio":
            c.add_argument("--json", action="store_true", help="machine-readable output")
        if name in ("demo", "build", "sweep", "diagnose", "resolve", "guard"):
            c.add_argument(
                "--explore", action="store_true", help="skip Rattle and mark results unchecked"
            )
        if name in ("build", "demo", "verify", "sweep"):
            c.add_argument(
                "--full-model",
                action="store_true",
                help="require one model for detector exactness and minimum price, or a hidden pair",
            )
        if name in ("build", "demo", "guard"):
            c.add_argument(
                "--out", "-o", type=Path, required=name == "build", help="fresh bundle directory"
            )
            c.add_argument("--synth", action="store_true", help="map the standalone monitor to iCE40")
            c.add_argument("--route", action="store_true", help="run standalone HX8K place and route")
            if name != "guard":
                c.add_argument(
                    "--min-data",
                    action="store_true",
                    help="minimize stored data for the total sliding detector over all binary words",
                )
                c.add_argument(
                    "--counter",
                    action="store_true",
                    help="try a saturating run-length counter, keeping the table on no match (implies --min-data)",
                )
                c.add_argument("--calls", type=int, default=8000, help="maximum SAT queries")
            c.add_argument(
                "--fuel", type=int, default=100000, help="maximum native search nodes per obligation"
            )
        if name in ("build", "demo", "verify", "guard"):
            c.add_argument(
                "--no-eda", action="store_true", help="skip independent simulation and Yosys SAT"
            )
        if name in ("build", "verify", "sweep", "diagnose", "resolve", "guard"):
            c.add_argument("--history", type=int)
            c.add_argument("--event")
            c.add_argument("--budget", type=int)
            if name != "sweep":
                c.add_argument("--delay", type=int)
        if name == "inspect":
            c.add_argument(
                "--actions", action="store_true", help="show indexed probe choices for guard"
            )
        if name == "guard":
            c.add_argument(
                "--action",
                type=int,
                action="append",
                default=[],
                metavar="ID",
                help="enable a probe choice in addition to current observations. See inspect --actions",
            )
            c.add_argument(
                "--replay", type=Path, help="rebuild and verify a guard without projection search"
            )
        if name in ("diagnose", "resolve"):
            c.add_argument(
                "--post",
                action="append",
                metavar="BIT[@CYCLE]",
                help="also sample a mapped bit after one or all rising edges. Assumes settling within each VCD timestamp",
            )
            c.add_argument(
                "--hold",
                action="append",
                metavar="INPUT",
                help="assume this data input stays stable through requested post samples. Others may change",
            )
        if name == "diagnose":
            c.add_argument(
                "--minimum", action="store_true", help="find a smallest decisive subset of known bits"
            )
            c.add_argument(
                "--survive",
                choices=["bit", "edge", "wire"],
                help="find a smallest subset that still decides after any one loss of this kind",
            )
            c.add_argument(
                "--full-model",
                action="store_true",
                help="require a joint native optimum or obstruction when the full capture excludes an outcome",
            )
        if name == "resolve":
            compare = c.add_mutually_exclusive_group()
            compare.add_argument(
                "--uniform",
                action="store_true",
                help="minimize total reads over distinct feasible answer vectors at the same worst cost (up to 12 bits)",
            )
            compare.add_argument(
                "--frontier",
                action="store_true",
                help="compare policies tailored to these recorded answers with their worst-case costs",
            )
            offers = c.add_mutually_exclusive_group(required=True)
            offers.add_argument(
                "--available",
                action="append",
                metavar="NET=PATH",
                help="offer every known bit on this extra VCD channel at unit cost and follow the policy",
            )
            offers.add_argument(
                "--read",
                action="append",
                metavar="BIT@CYCLE=PRICE",
                help="offer one more bit from the same run, indexed from the first retained sample",
            )
            c.add_argument("--answers", help="answer prefix for --read in policy order, e.g. 01")
        if name == "scan":
            c.add_argument("--at", type=int, help="target sample to explain, indexed from zero")
            c.add_argument(
                "--anchor",
                choices=("reachable", "reset"),
                default="reachable",
                help="start at any reachable state or immediately after a measured reset",
            )
            c.add_argument(
                "--tap-bus",
                metavar="PATH",
                help="read one packed VCD bus in the verified monitor pin order",
            )
            c.add_argument(
                "--present-bus",
                metavar="PATH",
                help="parallel validity bits for an erasure-tolerant --tap-bus",
            )
            source = c.add_mutually_exclusive_group()
            source.add_argument(
                "--pipeline",
                action="store_true",
                help="align earlier copies of a free binary event on a certified delay line",
            )
            source.add_argument(
                "--independent",
                action="store_true",
                help="group arbitrary input bus values in a new, checked control model",
            )
            c.add_argument(
                "--plan", metavar="NAME", help="pin order of a named allocation, for example s3"
            )
            c.add_argument(
                "--report-bus",
                metavar="PATH",
                help="audit {valid,known,alarm,sticky} after a sampled reset with --from-qualification",
            )
            c.add_argument(
                "--single-flips",
                action="store_true",
                help="find every single binary acquisition change that fits the taps and --report-bus",
            )
            for kind in ("track", "horizon", "allocation", "qualification"):
                source.add_argument(f"--from-{kind}", type=Path, help=f"recheck the plant from {kind}")
        if name in ("diagnose", "resolve", "scan"):
            c.add_argument("capture", type=Path)
            c.add_argument("--scope", default="", help="VCD prefix for the project probes and clock")
            c.add_argument("--clock", help="absolute VCD clock path")
            c.add_argument("--reset-net", help="absolute VCD reset path to check at sampled edges")
            c.add_argument("--skip", type=int, default=0, help="number of rising edges to discard")
            c.add_argument(
                "--probe",
                action="append",
                default=[],
                metavar="NET=PATH",
                help="use these explicit project-to-VCD bindings instead of the observed list",
            )
            c.add_argument("-o", "--out", type=Path, help="fresh evidence directory")
            c.add_argument("--replay", type=Path, help="replay this directory without search")
        if name == "verify":
            c.add_argument("bundle", type=Path)
        if name == "sweep":
            c.add_argument("--through", type=int, choices=range(65), metavar="N", default=3)
    variants.add_parser(sub)
    channel.add_parser(sub)
    tracking.add_parser(sub)
    trial.add_parser(sub)
    trial_wave.add_parser(sub)
    trial_diagnose.add_parser(sub)
    horizon.add_parser(sub)
    allocation_cli.add_parser(sub)
    qualify.add_parser(sub)
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if hasattr(args, "timeout") and not 0 < args.timeout <= 86400:
            raise Error("--timeout must be positive and no greater than 86400")
        if hasattr(args, "calls") and not 1 <= args.calls <= 1000000:
            raise Error("--calls must be between 1 and 1000000")
        if hasattr(args, "fuel") and not 1 <= args.fuel <= 300000:
            raise Error("--fuel must be between 1 and 300000")
        return args.run(args) or 0
    except Limit as exc:
        print(f"Limit reached — {exc}", file=sys.stderr)
        return 3
    except (Error, OSError, ValueError, subprocess.TimeoutExpired, RecursionError) as exc:
        print(f"wirewitness — {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
