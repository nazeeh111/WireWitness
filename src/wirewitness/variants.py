"""Compare standalone monitors for distinct, certified minimum-price purchases."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from . import proof, reach
from .common import Budget, Limit, canonical, digest
from .engine import (
    Project,
    Result,
    outside_evidence,
    read_files,
    read_record,
    verify_artifacts,
    write_bundle,
    write_files,
)
from .logic import Graph
from .obligations import Network, pair_problem, prepare
from .search import Twin, find_plan
from .solver import Oracle
from .spec import integer, load_project, require
from .synthesis import synthesize

DEFAULT_LIMIT = 8
MAX_PLANS = 64
RESOURCES = ("lut4", "ff", "carry", "ram")


class Covers:
    """One bit per purchase, including aliases and unused offers."""

    def __init__(self, w, pairs, cost):
        self.graph = g = Graph()
        # Native discovery splits the first free input. Put common separators first.
        hits = [0] * len(w.actions)
        for pair in pairs:
            for i in pair["different"]:
                hits[i] += 1
        order = sorted(range(len(hits)), key=lambda i: (-hits[i], -w.actions[i].cost, i))
        self.buy = {i: g.var(f"buy:{i}") for i in order}
        self.constraints = [
            g.cheaper(list(self.buy.values()), [w.actions[i].cost for i in order], cost + 1)
        ]
        for pair in pairs:
            self.hit(pair)

    def hit(self, pair):
        self.constraints.append(self.graph.any(self.buy[i] for i in pair["different"]))

    def exclude(self, selected):
        taken = set(selected)
        exact = self.graph.all(v if i in taken else -v for i, v in self.buy.items())
        self.constraints.append(-exact)

    def question(self):
        g = self.graph
        root = g.all(self.constraints)
        net = Network({name: 2 for name in g.names.values()})
        wire = net.lower(g, [root], {i: net.wire[k] for i, k in g.names.items()})[0]
        return net.problem("No other cover at or below the certified price", wire)


def enumerate_plans(w, budget, limit):
    """Keep the original menu and refine its cover relaxation with new collisions."""
    integer(limit, "--limit", 1, MAX_PLANS)
    plan = find_plan(w, budget)
    choices = [plan["selected"]]
    cost = plan["cost"]
    if cost is None or cost == 0:
        return plan, choices, True
    pairs = plan["pairs"]
    covers = Covers(w, pairs, cost)
    covers.exclude(choices[0])
    twin = Twin(w, budget)
    with Oracle(covers.graph, budget) as propose, Oracle(twin.graph, budget) as test:
        while propose.sat(covers.constraints):
            if len(choices) == limit:
                return plan, choices, False
            values = propose.model()
            selected = [i for i in range(len(w.actions)) if values[f"buy:{i}"]]
            require(
                sum(w.actions[i].cost for i in selected) == cost and selected not in choices,
                "Inconsistent alternative cover",
            )
            pair = twin.conflict(test, selected)
            if pair is None:
                choices.append(selected)
                covers.exclude(selected)
            else:
                if len(pairs) >= 2048:
                    raise Limit("More than 2,048 collisions. Reduce the candidate set.")
                pairs.append(pair)
                covers.hit(pair)
    return plan, choices, True


def area_frontier(plans):
    """Keep equal maps and tradeoffs. Pins and timing are reported separately."""

    def dominates(a, b):
        x, y = a["mapping"], b["mapping"]
        return all(x[k] <= y[k] for k in RESOURCES) and any(x[k] < y[k] for k in RESOURCES)

    return [p["bundle"] for p in plans if not any(dominates(q, p) for q in plans)]


def _build(project, plan, selected, path, route, timeout):
    budget = Budget(timeout)
    trial = {**deepcopy(plan), "selected": selected}
    detector = synthesize(project.window, trial, budget)
    result = Result(project, *prepare(project.window, trial, detector, budget))
    result.certify(timeout=timeout)
    result.validate(timeout)
    result.synth(route, timeout)
    write_bundle(path, result)
    return result


def _replay(project, path, route, timeout):
    files = read_files(path, project.binding)
    result = project.reconstruct(read_record(files, "experiment.json"))
    verify_artifacts(result, files, timeout, measurements=True, viewer=True)
    # The artifact check already compared the report and allowed a known
    # producer version. Recompute exactly the two fields it left to us.
    saved = read_record(files, "report.json")
    measured = {"eda": result.validate(timeout), "mapping": result.synth(route, timeout)}
    require(
        all(canonical(saved[key]) == canonical(value) for key, value in measured.items()),
        f"EDA checks or iCE40 measurements changed for {path.name}",
    )
    return result


class Comparison:
    """Index the ordinary bundles and bind a separate native coverage question."""

    def __init__(self, children, limit, route, complete):
        plans, manifests, selections = [], {}, []
        first = None
        for path, result in children:
            if first is None:
                first = result
            require(
                result.cost == first.cost
                and result.status == first.status
                and result.record["pairs"] == first.record["pairs"]
                and reach.evidence(result.w) == reach.evidence(first.w),
                "Plans disagree on the price, status, state domain or shared collisions",
            )
            manifests[path.name] = digest((path / "manifest.json").read_bytes())
            if result.cost is not None:
                choice = result.record["selected"]
                require(choice not in selections, "Duplicate purchase in comparison")
                selections.append(choice)
                summary = result.report()
                plans.append(
                    {
                        "bundle": path.name,
                        "selected": choice,
                        "pins": summary["pins"],
                        "metrics": summary["metrics"],
                        "mapping": result.mapping,
                    }
                )
        require(first is not None, "Missing comparison bundles")
        w = first.w
        s = w.spec
        pairs = first.record["pairs"]
        self.problems = [pair_problem(w, pair, i) for i, pair in enumerate(pairs)]
        if first.cost is None:
            require(set(manifests) == {"hidden"}, "Expected one hidden witness")
            coverage = "hidden"
        else:
            require("hidden" not in manifests and len(plans) <= limit, "Invalid plan count")
            coverage = "complete" if complete else "partial"
            if complete:
                covers = Covers(w, pairs, first.cost)
                for selected in selections:
                    covers.exclude(selected)
                self.problems.append(covers.question())
            else:
                require(first.cost > 0 and len(plans) == limit, "Invalid partial comparison")
        self.trees = None
        self.report = {
            "format": "wirewitness.variants/1",
            "binding": first.project.binding,
            "top": s.top,
            "event": s.event,
            "start": s.start,
            **reach.summary(w),
            "history": s.history,
            "delay": s.delay,
            "assume": list(s.assume),
            "cost": first.cost,
            "budget": s.budget,
            "status": first.status,
            "constant": first.report()["constant"],
            "coverage": coverage,
            "collisions": len(pairs),
            "limit": limit,
            "scope": "standalone iCE40 monitor",
            "route": route,
            "observed": list(s.observed),
            "actions": w.public_actions(),
            "plans": plans,
            "area_frontier": area_frontier(plans),
            "bundle_manifests": manifests,
        }

    def certify(self, trees=None, timeout=120):
        self.trees = proof.check(self.problems, trees, timeout=timeout)
        self.report["proof"] = "rattle"

    def files(self):
        return {"report.json": canonical(self.report), **proof.artifacts(self.problems, self.trees)}


def build(project, out, *, limit=DEFAULT_LIMIT, route=False, timeout=120):
    require(not out.exists() and not out.is_symlink(), "Choose a fresh comparison directory")
    outside_evidence(out)
    plan, selections, complete = enumerate_plans(project.window, Budget(timeout), limit)
    out.mkdir(mode=0o700, parents=True)

    def generate():
        for i, selected in enumerate(selections, 1):
            path = out / ("hidden" if selected is None else f"plan-{i:03}")
            fresh = project.fresh()
            reach.bind(fresh.window, reach.evidence(project.window))
            yield path, _build(fresh, plan, selected, path, route, timeout)

    comparison = Comparison(generate(), limit, route, complete)
    comparison.certify(timeout=timeout)
    write_files(out / "index", project.binding, comparison.files())
    return comparison.report


def replay(project, out, *, timeout=120):
    require(out.is_dir() and not out.is_symlink(), "Expected a comparison directory")
    index = out / "index"
    require(not index.is_symlink(), "Linked comparison index")
    files = read_files(index, project.binding)
    report = read_record(files, "report.json")
    limit = integer(report.get("limit"), "limit", 1, MAX_PLANS)
    route = report.get("route")
    require(type(route) is bool, "Invalid routing selection")
    paths = sorted(p for p in out.iterdir() if p != index)
    links = report.get("bundle_manifests")
    require(
        1 <= len(paths) <= limit
        and isinstance(links, dict)
        and set(links) == {p.name for p in paths}
        and (
            paths == [out / "hidden"] or paths == [out / f"plan-{i + 1:03}" for i in range(len(paths))]
        )
        and all(p.is_dir() and not p.is_symlink() for p in paths),
        "Missing, linked or unexpected plan directories",
    )
    children = ((p, _replay(project.fresh(), p, route, timeout)) for p in paths)
    comparison = Comparison(children, limit, route, report.get("coverage") == "complete")
    verify_artifacts(comparison, files, timeout)
    return comparison.report


def run(args):
    require(
        not args.replay or (args.limit is None and not args.route),
        "Replay takes --limit and --route from the comparison",
    )
    require(proof.executable(), "A comparison needs the native Rattle kernel. Run ww doctor.")
    project = Project(*load_project(args.project), seconds=args.timeout)
    if args.replay:
        report = replay(project, args.replay, timeout=args.timeout)
    else:
        limit = DEFAULT_LIMIT if args.limit is None else args.limit
        report = build(project, args.out, limit=limit, route=args.route, timeout=args.timeout)
    if args.json:
        print(json.dumps(report, sort_keys=True))
        return
    print(f"{report['top']}  ·  {report['event']}  ·  {report['status']}")
    print(
        f"  Start {report['start']}  ·  {report['history']} prior cycle(s)"
        f"  ·  {report['delay']} cycle(s) of delay"
    )
    if report["assume"]:
        print("  Conditional on " + " and ".join(report["assume"]))
    if report["status"] == "hidden":
        print("  Hidden even with all offers. See the hidden bundle for a checked collision.")
    else:
        if report["status"] == "constant":
            print(
                "  Constant " + ("failure" if report["constant"] else "clear") + " · check for vacuity"
            )
        coverage = (
            "all minimum-price plans"
            if report["coverage"] == "complete"
            else "partial list at limit · further optima unknown"
        )
        budget = f" / budget {report['budget']}" if report["budget"] is not None else ""
        print(f"  Rattle checked price {report['cost']}{budget}  ·  {coverage}")
        print("  Standalone iCE40  ·  * marks the measured area frontier")
        for p in report["plans"]:
            star = "*" if p["bundle"] in report["area_frontier"] else " "
            names = [
                f"{a['name']} through age {a['depth']}"
                for a in (report["actions"][i] for i in p["selected"])
            ]
            m = p["mapping"]
            print(
                f" {star} {p['bundle']}  {m['lut4']} LUT4  {m['ff']} FF  {m['carry']} carry"
                f"  {m['ram']} RAM  {p['metrics']['wires']} wires  ·  "
                + (", ".join(names) or "no additions")
            )
            if "route" in m:
                r = m["route"]
                clocks = (
                    ", ".join(f"{v:g} MHz" for v in r["clock_mhz"].values()) or "no clock estimate"
                )
                print(f"    HX8K estimate  {r['logic_cells']} logic cells  ·  {clocks}")
    print(f"  Comparison  {args.out or args.replay}")


def add_parser(subparsers):
    parser = subparsers.add_parser(
        "variants", help="compare minimum-price plans using iCE40 synthesis"
    )
    parser.set_defaults(run=run)
    parser.add_argument("project", type=Path)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("-o", "--out", type=Path, help="fresh comparison directory")
    target.add_argument("--replay", type=Path, help="recheck evidence and repeat mapping")
    parser.add_argument(
        "--limit",
        type=int,
        metavar="N",
        choices=range(1, MAX_PLANS + 1),
        help=f"maximum plans to export, 1–{MAX_PLANS} (default {DEFAULT_LIMIT})",
    )
    parser.add_argument(
        "--route", action="store_true", help="also place and route standalone monitors"
    )
    parser.add_argument(
        "--timeout", type=float, default=120, help="seconds per analysis or external check"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
