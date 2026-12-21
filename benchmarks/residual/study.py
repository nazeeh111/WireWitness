#!/usr/bin/env python3
"""Compare the produced machine to an independent oracle, then measure its logic.

The same complete combinational function is the specification for both
implementations. Pin price and choosing values on don't-care inputs are
separate experiments. The discovery CPU samples exclude native checking.
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
import time
import tracemalloc
from pathlib import Path
from types import SimpleNamespace

from oracle import build, compare, evaluator, require
from workloads import cases

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import proof
from wirewitness.common import Budget, canonical, digest, execute, tool
from wirewitness.hardware import monitor
from wirewitness.residual import Memory
from wirewitness.residual_rtl import relation
from wirewitness.synthesis import Detector
from wirewitness.validation import ice40

TIME = 600


def implementation(m):
    """Expand only the achieved data states and current alphabet for comparison."""
    nodes = m.record["step"]

    def read(ref, x):
        while ref >= 0:
            pin, lo, hi = nodes[ref]
            ref = hi if x >> pin & 1 else lo
        return [(~ref) & 1, (~ref) >> 1]

    return [[read(r, x) for x in range(1 << m.width)] for r in m.record["roots"]]


def detector(case):
    d = case["detector"]
    taps = [
        SimpleNamespace(key=f"{p['net']}@{age}", label=p["net"], age=age)
        for p in case["pins"]
        for age in range(p["oldest"] + 1)
    ]
    graph = Detector.restore(d, {t.key for t in taps})
    s = SimpleNamespace(last=case["fill"], delay=case["delay"], start="any")
    return graph, SimpleNamespace(all_taps=taps, spec=s)


def stimuli(case, oracle):
    """Visit every reachable data state, then try every current symbol."""
    evaluate, _ = evaluator(case)
    pad = [0] * (case["fill"] - oracle["depth"])
    for q, history in enumerate(oracle["representatives"]):
        for x, (hit, _) in enumerate(oracle["table"][q]):
            yield 1, 0, 0, 0
            path = [*pad, *history, x]
            for word in path[:-1]:
                yield 0, word, 0, 0
            require(evaluate(path) == hit, "Oracle alarm disagrees with direct window")
            yield 0, x, 1, hit
            # Two further overlapping reports, including after any hit.
            for word in (x, 0):
                path.append(word)
                yield 0, word, 1, evaluate(path)


def exercise(folder, case, oracle, memory, window, graph):
    old = monitor(window, graph, direct_start=True, reference=True)
    new = monitor(window, graph, direct_start=True, memory=memory)
    miter, script = relation(memory, case["fill"])
    files = {
        "reference.sv": old,
        "monitor.sv": new,
        "relation.sv": miter,
        "check.ys": script,
    }
    for name, text in files.items():
        (folder / name).write_text(text)
    log = execute(
        [tool("yosys"), "-Q", "-s", "check.ys"], cwd=folder, timeout=TIME, log=folder / "sat.log"
    )
    require(log.count("SAT proof finished - no model found: SUCCESS!") == 2, "Induction step failed")
    records = list(stimuli(case, oracle))
    (folder / "stimuli.txt").write_text("".join(" ".join(map(str, row)) + "\n" for row in records))
    bench = Path(__file__).with_name("compare.sv").resolve()
    execute(
        [
            tool("iverilog"),
            "-g2012",
            "-s",
            "compare",
            f"-Pcompare.WIDTH={memory.width}",
            "-o",
            "run",
            bench,
            "reference.sv",
            "monitor.sv",
        ],
        cwd=folder,
        timeout=TIME,
    )
    result = execute([tool("vvp"), "run"], cwd=folder, timeout=TIME)
    require(f"PASS {len(records)}" in result.splitlines(), "Incomplete simulation")
    return old.replace("module ww_reference (", "module ww_monitor ("), new, len(records)


def measure(case, out, seeds):
    folder = out / case["name"]
    folder.mkdir()
    ref = build(case)
    graph, window = detector(case)

    def search():
        return Memory(graph, case["pins"], case["fill"], Budget(TIME))

    tracemalloc.start()
    m = search()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    times = []
    for _ in range(7):
        start = time.process_time_ns()
        again = search()
        times.append(time.process_time_ns() - start)
        require(m.record == again.record, "Nondeterministic state assignment")
    candidate = {"name": case["name"], "initial": m.initial, "table": implementation(m)}
    require(compare(ref, candidate) == m.k, "Reference state count differs")
    start = time.monotonic_ns()
    trees = proof.check(m.problems, timeout=TIME)
    elapsed = time.monotonic_ns() - start
    raw = proof.frame(m.problems, trees)
    (folder / "closed.ww").write_bytes(raw)
    (folder / "memory.json").write_bytes(canonical(m.record))
    (folder / "table.json").write_bytes(canonical([candidate]))
    old, new, n = exercise(folder, case, ref, m, window, graph)
    maps = {}
    for method, text in (("shift", old), ("encoded", new)):
        maps[method] = [ice40(text, route=bool(seed), seed=seed, timeout=TIME) for seed in seeds]
    result = {
        "name": case["name"],
        **{
            k: ref[k]
            for k in (
                "raw_bits",
                "raw_states",
                "current_classes",
                "states",
                "data_bits",
                "fill_bits",
                "pairs",
                "saved_bits",
            )
        },
        "encoder_nodes": len(m.encoder),
        "step_nodes": len(m.record["step"]),
        "tests": len(m.record["tests"]),
        "discovery_cpu_ns": times,
        "peak_python_bytes": peak,
        "native_wall_ns": elapsed,
        "proof_bytes": len(raw),
        "leaves": [(len(t) + 2) // 3 for t in trees],
        "gates": [len(p.gates) for p in m.problems],
        "simulated_edges": n,
        "yosys_step_checks": 2,
        "maps": maps,
        "sha256": {
            f: digest((folder / f).read_bytes())
            for f in ("monitor.sv", "reference.sv", "memory.json", "closed.ww")
        },
    }
    print(case["name"], ref["raw_bits"], m.k, m.bits, n, flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--route",
        action="store_true",
        help="run three unconstrained placement seeds per implementation",
    )
    parser.add_argument("--only", choices=[c["name"] for c in cases()])
    opt = parser.parse_args()
    out = opt.out.resolve()
    out.mkdir(parents=True)
    seeds = [1, 7, 29] if opt.route else [0]
    results = [measure(c, out, seeds) for c in cases() if not opt.only or c["name"] == opt.only]
    multiplier = 1 if sys.platform == "darwin" else 1024
    data = {
        "results": results,
        "platform": sys.platform,
        "host_peak_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * multiplier,
        "child_peak_bytes": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * multiplier,
        "checker": digest(proof.executable().read_bytes()),
    }
    (out / "results.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
