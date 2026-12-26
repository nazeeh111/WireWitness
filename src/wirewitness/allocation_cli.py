"""Report and query a certified probe-price curve at a fixed delay."""

from __future__ import annotations

import json
from pathlib import Path

from . import proof
from .allocation import MAX_TRIALS, Allocation, check_query
from .engine import Project
from .pipeline import Pipeline
from .spec import load_project, require


def decision(report, bits=None, rate=0, budget=None, *, states=None):
    """Select a plan from an already checked curve without re-optimizing.

    The probe budget is a ceiling on probe price alone. When it binds,
    return the minimum price required to lift it. Unit charges on data
    bits are an optional second objective, unrelated to mapped area.
    """
    check_query({"bits": bits, "states": states, "rate": rate, "budget": budget})
    cap = states if bits is None else 1 << bits
    fitting = [row for row in report["points"] if cap is None or row["states"] <= cap]
    budget = report["budget"] if budget is None else budget
    query = {
        "data_bits": bits,
        "data_states": states,
        "bit_cost": rate,
        "budget": budget,
        "name": None,
    }
    if report["status"] == "hidden":
        return {**query, "status": "hidden"}
    if not fitting:
        status = "infeasible" if cap < report["minimum_states_lower"] else "unknown"
        return {**query, "status": status}
    price = fitting[-1]["cost"]
    query["required_price"] = price
    if budget is not None:
        fitting = [row for row in fitting if row["cost"] <= budget]
    if not fitting:
        return {**query, "status": "over_budget"}

    def objective(row):
        return row["cost"] + rate * row["bits"], row["cost"], row["states"]

    best = min(fitting, key=objective)
    status = "optimal" if not rate or report["complete"] else "feasible"
    return {**query, "name": best["name"], "status": status, "total": objective(best)[0]}


def describe(report, answer, path):
    clock = report["history"] + report["delay"]
    print(f"{report['top']}  ·  {report['event']}")
    d = report["delay"]
    lag = "same edge" if not d else "one clock later" if d == 1 else f"{d} clocks later"
    print(f"  Report {lag}  ·  first valid sample {clock}  ·  independent clear from reachable states")
    pipeline = report["control"].get("kind") == "pipeline"
    if pipeline:
        model = report["control"]
        print(
            f"  Delay line of depth {model['depth']}  ·  {model['equations']} endpoint checks"
            f" share {model['identities']} wire identities"
        )
        if losses := model.get("erasures"):
            print(
                f"  Up to {losses} missing copies per event across clocks · {model['coverage_rows']} price rows"
            )
            print(
                "  Supply present[i] with probe[i]. Valid indicates time only, even if all copies are missing."
            )
    if report["points"]:
        print("  Only data bits incur the bit tariff. Total RTL bits include phase and sticky.")
        print("  States   Data  Phase  Sticky   Total   Probe cost   Purchases")
        for q in report["points"]:
            choices = " + ".join(report["actions"][j]["name"] for j in q["selected"]) or "none"
            m = q["monitor"]
            phase = m["phase_bits"] if "phase_bits" in m else m["startup_bits"]
            capacity = f"2^{q['bits']}" if q["bits"] >= 20 and pipeline else str(q["states"])
            print(
                f"  {capacity:>6}   {q['bits']:>4}  {phase:>5}  {m['sticky_bits']:>6}"
                f"   {m['state_bits']:>5}   {q['cost']:>10}   {choices}"
            )
            if m.get("erasures"):
                print(
                    "         Probe ages "
                    + ", ".join(map(str, m["ages"]))
                    + " in bit order · ww_present required"
                )
            elif pipeline:
                print(f"         Tap age {m['age']}  +  {q['bits']} clocks of data delay")
            if m["kind"] == "scheduled":
                print(f"         Starts repeating at sample {m['transient']}  ·  period {m['period']}")
            print(
                f"         {q['rtl']}  ·  reads "
                + (", ".join(t["net"] for t in q["pins"]) or "no pins")
            )
            if estimate := (report.get("mapping") or {}).get(q["name"]):
                route = estimate.get("route")
                cells = f"  ·  {route['logic_cells']} placed logic cells" if route else ""
                print(
                    f"         iCE40 standalone  ·  {estimate['ff']} FF  ·  {estimate['lut4']} LUT4{cells}"
                )
        if not report["complete"]:
            first = report["points"][0]["states"]
            print(
                f"  Prices are exact from {first} data states up. "
                f"The smallest implementation needs at least {report['minimum_states_lower']}."
            )
    status = answer["status"]
    if status == "hidden":
        if report["control"].get("erasures"):
            print("  Allowed losses can hide every timely copy. No exact observer at this deadline.")
        else:
            print("  Opposite targets agree on the entire menu. No exact observer at this deadline.")
    elif status == "infeasible":
        print("  No purchase fits this storage limit, even with the entire probe menu.")
    elif status == "unknown":
        print("  This storage limit falls in the unresolved part of the curve.")
    elif status == "over_budget":
        print(
            f"  Required probe price {answer['required_price']} exceeds the probe budget of {answer['budget']}."
        )
    else:
        optimal = "Minimum" if status == "optimal" else "Feasible"
        print(
            f"  {optimal} combined cost {answer['total']} at {answer['bit_cost']} per data bit  ·  "
            f"{answer['name']}-monitor.sv"
        )
    n = len(report["cuts"])
    noun = "obstacle" if n == 1 else "obstacles"
    print(f"  {n} {noun}  ·  Rattle accepted {report['questions']} obligations  ·  {path}")


def run(args):
    require(proof.executable(), "Allocation needs the native checker. Run ww doctor.")
    request = None
    if any(x is not None for x in (args.data_bits, args.data_states, args.bit_cost, args.budget)):
        request = {
            "bits": args.data_bits,
            "states": args.data_states,
            "rate": args.bit_cost or 0,
            "budget": args.budget,
        }
        check_query(request)
    project = Project(*load_project(args.project), seconds=args.timeout)
    path = args.replay or args.out
    if args.replay:
        require(
            args.delay is args.history is args.limit is args.erasures is None and not args.pipeline,
            "Replay uses the saved delay, history and search result",
        )
        plan = Allocation.replay(project, path, timeout=args.timeout, eda=not args.no_eda)
    else:
        require(args.delay is not None, "Choose a reporting delay with --delay")
        require(not path.exists() and not path.is_symlink(), "Choose a fresh output directory")
        options = {
            "delay": args.delay,
            "history": args.history,
            "initial": request,
            "timeout": args.timeout,
        }
        if args.pipeline or args.erasures is not None or args.delay > 64 or (args.history or 0) > 64:
            require(args.limit is None, "--limit applies only to general allocation search")
            plan = Pipeline(project, erasures=args.erasures, **options)
        else:
            plan = Allocation(project, limit=args.limit, **options)
        plan.certify(timeout=args.timeout)
        if not args.no_eda:
            plan.validate(args.timeout)
    if args.synth or args.route:
        plan.synth(route=args.route, timeout=args.timeout)
    if not args.replay:
        plan.save(path)
    report = plan.report()
    answer = decision(report, **(request or report.get("initial", {})))
    if args.json:
        print(json.dumps({**report, "decision": answer}, sort_keys=True))
    else:
        describe(report, answer, path)


def add_parser(sub):
    p = sub.add_parser("allocate", help="price probe purchases against data memory at a fixed delay")
    p.add_argument("project", type=Path)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("-o", "--out", type=Path, help="fresh evidence and hardware directory")
    mode.add_argument("--replay", type=Path, help="check a recorded curve without searching")
    p.add_argument("--delay", type=int, help="reporting delay in clocks (0–64, pipelines up to 512)")
    p.add_argument(
        "--pipeline",
        action="store_true",
        help="check direct copies of a free binary event without enumerating controller states",
    )
    p.add_argument(
        "--erasures",
        type=int,
        metavar="E",
        help="pipeline with up to E missing ages per source event, flagged on present[]",
    )
    p.add_argument("--history", type=int, help="samples required before each target (default 0)")
    p.add_argument(
        "--limit", type=int, help=f"try at most N candidate purchases (default {MAX_TRIALS})"
    )
    p.add_argument(
        "--budget", type=int, help="query a different ceiling on probe price, including on replay"
    )
    limit = p.add_mutually_exclusive_group()
    limit.add_argument("--data-bits", type=int, help="limit the binary data bits")
    limit.add_argument("--data-states", type=int, help="limit the number of distinct data states")
    p.add_argument(
        "--bit-cost",
        type=int,
        help="add this integer price per data bit, independent of the probe budget",
    )
    p.add_argument(
        "--no-eda", action="store_true", help="skip additional Yosys SAT and simulation checks"
    )
    p.add_argument("--synth", action="store_true", help="map each standalone monitor to iCE40")
    p.add_argument("--route", action="store_true", help="also estimate placement on iCE40 HX8K CT256")
    p.add_argument("--timeout", type=float, default=300, help="seconds per analysis or external check")
    p.add_argument("--json", action="store_true", help="emit the curve and this query in JSON")
    p.set_defaults(run=run)
