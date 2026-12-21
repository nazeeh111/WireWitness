"""Rebuild the minimum-history study and its four actual filter implementations."""

import argparse
import gc
import json
import platform
import resource
import sys
import time
import tracemalloc
from collections import defaultdict
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pair_layers
import windows

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import horizon_graph, proof
from wirewitness.common import Budget, digest
from wirewitness.engine import Project
from wirewitness.horizon import Horizon
from wirewitness.horizon_witness import history_depth
from wirewitness.plant import Plant
from wirewitness.spec import load_project, require
from wirewitness.validation import ice40

TIME = 480


def oracle(method, p):
    return method.Windows(p.moves, p.initial, p.free, p.groups, p.costs)


def signature(rows):
    return [(d, c, h) for d, (c, h) in enumerate(rows) if not d or (c, h) != rows[d - 1]]


def by_layers(method, p, stop):
    w = oracle(method, p)
    result = []
    for d in range(stop + 1):
        cost, history, _ = w.best(d)
        if cost == "empty":
            break
        result.append((None if cost == "hidden" else cost, history))
    return signature(result)


def ranked(p, stats=None):
    cert = horizon_graph.discover(p, Budget(TIME), lookback="finite", stats=stats)
    steps = []
    for row in cert["bands"]:
        js = row["selected"]
        cost = None if js is None else sum(p.costs[j] for j in js)
        h = None if js is None else history_depth(row["ranks"])
        steps.append((row["start"], cost, h))
    return steps


def compare(p, repeats):
    a, b = oracle(windows, p), oracle(pair_layers, p)
    limit = max(a.dcap, b.dcap)
    total = 0
    for d in range(limit + 1):
        require(
            a.best(d) == b.best(d) and a.plans(None, d) == b.plans(None, d), "Optimal masks differ"
        )
        for h in range(max(a.hcap, b.hcap) + 1):
            for m in a.masks:
                require(
                    a.status(m, h, d) == b.status(m, h, d),
                    f"Different verdict at H{h}, D{d}, mask {m}",
                )
                total += 1
    stats = {}
    answer = ranked(p, stats)
    expected = by_layers(windows, p, limit)
    require(answer == expected, f"Different frontiers {answer} vs {expected}")
    methods = {
        "paired": lambda: by_layers(pair_layers, p, limit),
        "subsets": lambda: by_layers(windows, p, limit),
        "ranked": lambda: ranked(p),
    }
    measurements = time_methods(methods, repeats, expected)
    return {
        "states": len(p.states),
        "moves": len(p.moves),
        "masks": len(a.masks),
        "projections": a.projections,
        "subset_width": a.max_width,
        "subset_limits": [a.hcap, a.dcap],
        "paired_limits": [b.hcap, b.dcap],
        "mask_cells": total,
        "frontier": answer,
        "counts": stats,
        "measurements": measurements,
        "ties": [a.best(d)[2] for d, _, _ in answer],
    }


def time_methods(methods, repeats, expected):
    measurements = {n: {"cpu_ns": [], "wall_ns": []} for n in methods}
    order = list(methods)
    for trial in range(repeats):
        for name in order:
            gc.collect()
            before = time.perf_counter_ns()
            cpu = time.process_time_ns()
            result = methods[name]()
            cpu = time.process_time_ns() - cpu
            wall = time.perf_counter_ns() - before
            require(result == expected, "Result changed in timed comparison")
            measurements[name]["cpu_ns"].append(cpu)
            measurements[name]["wall_ns"].append(wall)
        order = order[1:] + order[:1]
    for name, fn in methods.items():
        gc.collect()
        tracemalloc.start()
        result = fn()
        measurements[name]["peak_python_bytes"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        require(result == expected, "Result changed in memory run")
    return measurements


def measure(data, name, fn):
    start = time.perf_counter_ns()
    value = fn()
    data[name] = time.perf_counter_ns() - start
    return value


def implement(project, target, out, name, d):
    timing = {}
    dest = out / (name + str(d))
    result = measure(
        timing, "plan", lambda: Horizon(project, source=target, implement=d, timeout=TIME)
    )
    measure(timing, "native", lambda: result.certify(timeout=TIME))
    measure(timing, "eda", lambda: result.validate(TIME))
    code = result.hardware()["monitor.sv"]
    result.mapping = measure(timing, "mapping", lambda: ice40(code, timeout=TIME))
    result.save(dest)
    measure(timing, "replay", lambda: Horizon.replay(project, dest, timeout=TIME))
    r = result.report()
    return {
        "monitor": r["monitor"],
        "mapping": r["mapping"],
        "eda": r["eda"],
        "questions": r["questions"],
        "time_ns": timing,
        "monitor_sha256": digest(code.encode()),
    }


def rtl(name, spec, out, repeats):
    duration = {}
    if "project" in spec:
        path = ROOT / spec["file"]
        config, sources = spec["project"], {path.name: path.read_text()}
    else:
        config, sources = load_project(ROOT / spec["file"])
    project = measure(duration, "import", lambda: Project(config, sources, seconds=TIME))
    target = out / name
    curve = measure(duration, "build", lambda: Horizon(project, lookback="finite", timeout=TIME))
    measure(duration, "native", lambda: curve.certify(timeout=TIME))
    curve.save(target)
    measure(duration, "replay", lambda: Horizon.replay(project, target, eda=False, timeout=TIME))
    p = curve.plant
    data = compare(p, repeats)
    seen = [(r["start"], r["cost"], r["minimum_history"]) for r in curve.intervals()]
    require(seen == data["frontier"], f"{name} curve differs")
    for b, winners in zip(curve.frontier["bands"], data["ties"], strict=True):
        if b["selected"] is not None:
            mask = sum(1 << j for j in b["selected"])
            require(mask in winners, "The purchased mask loses to a cheaper or shorter choice")

    data.update(
        binding=project.binding,
        questions=len(curve.problems),
        time_ns=duration,
        closed_bytes=(target / "closed.ww").stat().st_size,
        closed_sha256=digest((target / "closed.ww").read_bytes()),
        hardware=[],
    )
    for d in spec.get("emit", []):
        data["hardware"].append(implement(project, target, out, name, d))
    print(name, seen, len(curve.problems), flush=True)
    return data


def synthetic(rows, init, free, groups, costs):
    out = defaultdict(list)
    for i, r in enumerate(rows):
        out[r[0]].append(i)
    p = SimpleNamespace(
        states=range(1 + max(max(s, t) for s, w, b, t in rows)),
        moves=[(*r, i) for i, r in enumerate(rows)],
        initial=init,
        independent=0,
        free=free,
        groups=groups,
        costs=costs,
        out=out,
    )
    p.mask = Plant.mask.__get__(p)
    return p


def controls():
    yield (
        "split",
        synthetic([(0, 0, 0, 0), (0, 1, 0, 1), (0, 5, 1, 1), (1, 2, 0, 1)], [0], 3, [4], [7]),
    )
    yield "last", synthetic([(0, 0, 0, 1), (0, 2, 1, 1), (1, 0, 0, 2), (1, 3, 1, 2)], [0], 1, [2], [2])
    for r in (4, 6, 8, 10):
        rows = [
            (2 * i + b, x, b, 2 * (i + 1) + b if i + 1 < r else x)
            for i, b, x in product(range(r), range(2), range(2))
        ]
        yield "ring" + str(r), synthetic(rows, [0], 1, [], [])
    # Every subset is different. The control logic is still one state.
    # Each positive current word has a single set bit.
    for size in (4, 8, 12, 24, 48, 96):
        pins = [1 << j for j in range(size)]
        rows = [(0, 0, 0, 0), *((0, bit, 1, 0) for bit in pins)]
        yield "pins" + str(size), synthetic(rows, [0], 0, pins, [1] * size)


def wide(p, repeats):
    """Above 4,096 distinct purchases only the structural method is run."""
    expected = [(0, len(p.groups), 0)]
    stats = {}
    require(ranked(p, stats) == expected, "All of the independent pins should be necessary")
    return {
        "frontier": expected,
        "counts": stats,
        "masks": 1 << len(p.groups),
        "excluded": "more than 4096 purchases",
        "measurements": time_methods({"ranked": lambda: ranked(p)}, repeats, expected),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory")
    parser.add_argument("--filters", action="store_true", help="rebuild just the four filter exports")
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    profiles = json.loads((HERE / "protocol.json").read_bytes())["cases"]
    choices = json.loads((HERE / "window_protocol.json").read_bytes())
    repeats = choices["repeats"]
    observations = {}
    stress = {}
    for name, config in choices["profiles"].items():
        if args.filters and name not in ("bypass", "enabled"):
            continue
        spec = {**profiles.get(name, {}), **config}
        result = rtl(name, spec, args.out, 1 if args.filters else repeats)
        require([list(row) for row in result["frontier"]] == config["expected"], "Changed window plan")
        observations[name] = result
    if not args.filters:
        for name, p in controls():
            result = wide(p, repeats) if len(p.groups) > 12 else compare(p, repeats)
            if name.startswith("ring"):
                require(result["subset_width"] == 2 ** (len(p.states) // 2), "Wrong width")
            print(name, result["frontier"], flush=True)
            stress[name] = result
    receipt = {
        "python": platform.python_version(),
        "machine": platform.machine(),
        "platform": sys.platform,
        "kernel": digest(proof.executable().read_bytes()),
        "host_peak_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
        "child_peak_bytes": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
        "profiles": observations,
        "controls": stress,
    }
    (args.out / "measurements.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
