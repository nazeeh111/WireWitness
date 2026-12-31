"""All direct allowances after one retained reference sample.

The older and optional drives see the same controller, caps and surviving
tables. The independent latch simulation tests each proposed reading over
all survivors. Use --native for the separate finite certificate checks.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / d) for d in ("src", "tools", "benchmarks/trial", ".")]
from retained import Receipts, simulate, table_bits, verify

from integration.admission import oracle as admission
from integration.fanout import study as fanout
from wirewitness import trial_anchor, trial_packed
from wirewitness import trial_inference as infer
from wirewitness import trial_inference_claims as checks
from wirewitness.common import canonical, digest, tool
from wirewitness.engine import Project
from wirewitness.spec import load_project, require
from wirewitness.trial import Trial
from wirewitness.trial_diagnose import _route


def fixture(name):
    """Use each experiment's pinned inputs, transition check and negative control."""
    with TemporaryDirectory(prefix="ww phase ") as tmp:
        folder = Path(tmp) / "src"
        if name == "admission":
            index = admission.HERE / "SHA256SUMS"
            require(
                digest(index.read_bytes())
                == "a12be650a2061f208459513f030c1c027947b57c9cf37b9288daca32c4585816",
                "Changed experiment commitment",
            )
            for line in index.read_text().splitlines():
                sha, file = line.split()
                require(digest((admission.HERE / file).read_bytes()) == sha, f"Changed {file}")
            admission.stage(folder)
        else:
            fanout.stage(folder)
        project = Project(*load_project(folder / "project.json"), port_aliases=True, seconds=240)
        trial = Trial(project, keep_pins=True, limit=0, timeout=480)
        if name == "admission":
            model = admission.assess(trial, folder)
            require(model == json.loads((admission.HERE / "checked.json").read_bytes()), "Changed SPI")
        else:
            model = fanout.test_icarus(trial.c, folder)
            recorded = json.loads((fanout.HERE / "measured.json").read_bytes())
            require(model == recorded["icarus"], "Changed broadcaster")
        return trial.c, trial.steps, model


def budgets(c, steps, receipt, times):
    universe, columns = table_bits(c)
    for edge, pin, _, answers in simulate(c, steps, columns):
        value = steps[edge - 1][pin]
        site = f"{pin}@{edge}"
        live = answers if value else universe ^ answers
        samples = infer.samples(steps, [[(edge, pin, value)]])
        f = infer.classify(set(c.table), samples)
        total, low = infer.count(samples, f)
        free = {w for w, col in columns.items() if 0 < (col & live) < live}
        require(total == live.bit_count() and free == f.free and live, "Changed surviving tables")
        base = {"site": site, "value": value, "tables": total, "free": len(free)}
        if not free:
            yield base
            continue
        reach, minimum = infer.recovery(c, f, low)
        floor = sum(q.raw for q in minimum)
        receipt.add(checks.isolates(c, f, reach, minimum))
        for cap in range(floor, len(free) + 1):
            start = time.perf_counter_ns()
            ordered = infer.with_access(c, f, minimum, cap)
            old, before, evidence = _route(c, f, minimum, ordered, cap, low, {}, None, False)
            prior = infer.clock_bound(c, f, minimum, cap).lower
            if evidence:
                name, problem, record = evidence
                if name == "clock.json":
                    prior = len(before)
                elif record["certificate"]:
                    prior = record["certificate"]["lower"]
            routed = time.perf_counter_ns()
            if evidence and problem:
                receipt.add(problem)
            old_direct = verify(c, before, columns, live, free, cap)
            search = time.perf_counter_ns()
            plan = old
            if prior < len(before):
                plan = trial_packed.solve(c, f, cap, len(before) - 1) or old
            follow = infer.commands(c, plan)
            priced = time.perf_counter_ns()
            lower = prior
            kind = "prior"
            if lower < len(follow) and len(c.moves) <= trial_anchor.MAX_MOVES:
                record = trial_anchor.improve(c, f, cap, lower, 120)
                if record:
                    question = trial_anchor.question(c, f, cap, record)
                    lower = record["lower"]
                    kind = "anchor"
            end = time.perf_counter_ns()
            if kind == "anchor":
                receipt.add(question)
            require(prior <= lower <= len(follow) <= len(before), "Inconsistent clock bounds")
            direct = verify(c, follow, columns, live, free, cap)
            for task in checks.tradeoff(c, f, reach, minimum, plan, cap):
                receipt.add(task)
            times.append([routed - start, priced - search, end - priced])
            yield dict(
                **base,
                cap=cap,
                minimum=floor,
                old_direct=old_direct,
                direct=direct,
                old_clocks=len(before),
                old_lower=prior,
                clocks=len(follow),
                lower=lower,
                price=kind,
                drive=digest(canonical(follow)),
            )


def run(name, native):
    tool("z3")
    c, steps, model = fixture(name)
    receipt = Receipts(native)
    times = []
    rows = list(budgets(c, steps, receipt, times))
    if name == "fanout":
        old = json.loads((fanout.HERE / "measured.json").read_bytes())["comparisons"]
        endpoints = [r for r in rows if r["cap"] in (r["minimum"], r["free"])]
        for x, y in zip(endpoints, old, strict=True):
            require(
                all(x[k] == y[k] for k in ("site", "value", "tables", "cap", "free"))
                and all(x["old_" + k] == y[k] for k in ("direct", "clocks", "lower")),
                "Different 0.13.0 broadcaster comparison",
            )
    print(
        json.dumps(
            {"controller": name, "icarus": model, "initial": digest(canonical(steps))}, sort_keys=True
        )[:-1]
        + ', "comparisons": ['
    )
    print(",\n".join(json.dumps(row, sort_keys=True) for row in rows))
    print('], "transcripts": ' + json.dumps(receipt.report(), sort_keys=True) + "}")
    return times


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("controller", choices=["admission", "fanout"])
    parser.add_argument(
        "--native", action="store_true", help="check each fixed question in both programs"
    )
    parser.add_argument("--timings", type=Path, help="save diagnostic stage durations separately")
    args = parser.parse_args()
    samples = run(args.controller, args.native)
    if args.timings:
        with args.timings.open("x") as f:
            json.dump({"order_ns": ["baseline", "route", "price"], "samples": samples}, f)
            f.write("\n")
