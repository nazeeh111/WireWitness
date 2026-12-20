"""Cross-check the independent menus, measure search and build the checked observers.

Start with compare.py in a fresh output directory. This stage never feeds
the oracle's transitions or correct purchases to the compiler.
"""

from __future__ import annotations

import argparse
import gc
import json
import platform
import resource
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path
from types import SimpleNamespace

import audit
from delay_oracle import plans

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import horizon_graph as graph
from wirewitness import proof
from wirewitness.common import Budget, digest
from wirewitness.engine import Project
from wirewitness.horizon import Horizon
from wirewitness.spec import load_project, require
from wirewitness.validation import ice40

TIME = 360


def check_tiny(moves, initial, taps, answer):
    p = SimpleNamespace(
        moves=[(*row, i) for i, row in enumerate(moves)],
        initial=[i for i in range(2) if initial >> i & 1],
        free=taps,
        groups=[],
    )
    actual, _, _ = graph.analyze(p, taps, Budget(TIME))
    require(actual == answer, "Wrong delay for a two-state enumerated system")


def repeat(p, out):
    """Same input relation for both searches. No import, replay or synthesis in this timing."""
    groups = list(zip(p.groups, p.costs, strict=True))
    initial = sum(1 << q for q in p.initial)
    moves = [tuple(row[:4]) for row in p.moves]
    methods = {
        "paired_beliefs": lambda: plans(moves, initial, p.free, groups),
        "rank_cuts": lambda: graph.discover(p, Budget(TIME)),
    }
    metrics = {key: {"cpu_ns": [], "wall_ns": []} for key in methods}
    for i in range(6):
        for k in list(methods) if i % 2 == 0 else reversed(methods):
            gc.collect()
            begin = time.perf_counter_ns()
            cpu = time.process_time_ns()
            value = methods[k]()
            used = time.process_time_ns() - cpu
            wall = time.perf_counter_ns() - begin
            scores = (
                value["frontier"]
                if k == "paired_beliefs"
                else [
                    [
                        b["start"],
                        None if b["selected"] is None else sum(p.costs[j] for j in b["selected"]),
                    ]
                    for b in value["bands"]
                ]
            )
            require(scores == out, "Wrong cost during the timed comparison")
            metrics[k]["wall_ns"].append(wall)
            metrics[k]["cpu_ns"].append(used)
    for key, fn in methods.items():
        gc.collect()
        tracemalloc.start()
        result = fn()
        metrics[key]["peak_python_bytes"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        del result
    return metrics


def measured(record, key, fn):
    start = time.perf_counter_ns()
    out = fn()
    record[key] = time.perf_counter_ns() - start
    return out


def memory(who):
    return resource.getrusage(who).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def implement(project, model, out, delay, compact, route):
    key = f"{'compact' if compact else 'support'}-{delay}"
    timing = {}
    result = measured(
        timing,
        "plan_ns",
        lambda: Horizon(project, source=model, implement=delay, compact=compact, timeout=TIME),
    )
    measured(timing, "native_ns", lambda: result.certify(timeout=TIME))
    measured(timing, "eda_ns", lambda: result.validate(TIME))
    files = result.hardware()
    mapped = measured(
        timing, "synth_ns", lambda: ice40(files["monitor.sv"], route=route, timeout=TIME)
    )
    result.mapping = mapped
    result.save(out / key)
    copy = measured(
        timing, "replay_ns", lambda: Horizon.replay(project, out / key, timeout=TIME, eda=False)
    )
    require(
        copy.hardware() == files and copy.costs == result.costs, "Replay changed the selected hardware"
    )
    summary = result.report()
    return {
        "implementation": key,
        "rtl_sha256": {
            k: digest(v.encode())
            for k, v in files.items()
            if k in ("monitor.sv", "attached.sv", "instrumented.sv")
        },
        "monitor": summary["monitor"],
        "compact": summary["compact"],
        "eda": summary["eda"],
        "mapping": mapped,
        "queries": len(result.problems),
        "wall_ns": timing,
    }


def run(name, folder, expected):
    work = folder / name
    timing = {}
    config, sources = load_project(work / "project.json")
    project = measured(timing, "import", lambda: Project(config, sources, seconds=TIME))
    h = measured(timing, "discovery", lambda: Horizon(project, timeout=TIME))
    measured(timing, "native", lambda: h.certify(timeout=TIME))
    model = work / "plan"
    h.save(model)
    measured(timing, "replay", lambda: Horizon.replay(project, model, timeout=TIME))
    p = h.plant
    output = [[b["start"], b["cost"]] for b in h.intervals()]
    require(output == expected["frontier"], f"{name} cost curve differs from independent reference")
    for b in h.intervals():
        row = expected["every_delay"][b["start"]]
        if b["selected"] is not None:
            require(
                sum(1 << i for i in b["selected"]) in row["ties"], "Plan absent from exact price ties"
            )
    for plan in expected["projections"]:
        chosen = [j for j in range(len(p.groups)) if plan["groups"] >> j & 1]
        delay, _, _ = graph.analyze(p, p.mask(chosen), Budget(TIME))
        require(delay == plan["first_delay"], f"Disagreement at {name} menu {chosen}")
    stats = {}
    graph.discover(p, Budget(TIME), stats=stats)
    record = {
        "states": len(p.states),
        "moves": len(p.moves),
        "prices": output,
        "witnesses": len(h.traces),
        "masks_checked": len(expected["projections"]),
        "counters": stats,
        "rank_rows": [b["rank_rows"] for b in h.intervals()],
        "queries": len(h.problems),
        "closed_bytes": len((model / "closed.ww").read_bytes()),
        "plan_wall_ns": timing,
        "search": repeat(p, output),
    }
    record["implementations"] = [
        implement(project, model, work, b["start"], compact, name in ("dispatch", "skid", "fifo"))
        for b in h.intervals()
        if b["selected"] is not None
        for compact in (False, True)
    ]
    record.update(
        process_peak_bytes=memory(resource.RUSAGE_SELF),
        child_peak_bytes=memory(resource.RUSAGE_CHILDREN),
    )
    with (work / "measured.json").open("x") as f:
        json.dump(record, f, indent=2, sort_keys=True)
    print(
        name,
        output,
        len(h.problems),
        "native price queries",
        len(record["implementations"]),
        "exports",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="fresh output of compare.py")
    parser.add_argument("--one", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Use Python without -O")
    root = args.folder.resolve()
    oracle = json.loads((root / "results.json").read_bytes())
    if args.one is not None:
        run(args.one, root, oracle["profiles"][args.one])
        return
    checks = audit.profiles(oracle)
    checks["two_state_graphs"] = audit.tiny_worlds(check_tiny)
    records = {}
    for name in sorted(oracle["profiles"]):
        subprocess.run([sys.executable, "-B", __file__, root, "--one", name], check=True, timeout=900)
        records[name] = json.loads((root / name / "measured.json").read_bytes())
    result = {
        "protocol_sha256": oracle["protocol_sha256"],
        "audit": checks,
        "measurements": records,
        "python": sys.version.split()[0],
        "platform": platform.system() + " " + platform.machine(),
        "checker_sha256": digest(proof.executable().read_bytes()),
    }
    (root / "compiled.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
