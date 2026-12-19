#!/usr/bin/env python3
"""Measure total area with and without the observer in the same synthesis flow.

A standalone monitor count misses the routing cost of exposing a probe,
logic sharing and optimization changes elsewhere. Use the identical lowered
DUT and original external ports in both variants. Keep failed routes visible.
"""

import argparse
import json
import time
from pathlib import Path

from run import HERE, ROOT, obtain

from wirewitness.common import Error, digest
from wirewitness.engine import Project, verify_bundle
from wirewitness.hardware import instance, port_decls
from wirewitness.spec import require
from wirewitness.validation import ice40


def reference(circuit):
    return "\n".join(
        [
            "module ww_reference(",
            "    " + ",\n    ".join(port_decls(circuit)),
            ");",
            instance(circuit, name="original"),
            "endmodule",
            "",
        ]
    )


def measure(text, top, args):
    start = time.monotonic()
    try:
        result = ice40(text, top=top, route=args.route, timeout=args.timeout)
    except Error as exc:
        # Never erase a placement failure by printing an area-only "pass".
        if not args.route or "nextpnr" not in str(exc):
            raise
        result = ice40(text, top=top, route=False, timeout=args.timeout)
        result["route_failure"] = str(exc)[-900:]
    result["elapsed_s"] = round(time.monotonic() - start, 3)
    return result


def compare(name, meta, args):
    cfg = json.loads((HERE / "cases" / (name + ".json")).read_bytes())
    src = obtain(meta, args.cache)
    project = Project(cfg, {cfg["sources"][0]: src}, seconds=args.timeout)
    # Never run producer-supplied code from a benchmark directory.
    result = verify_bundle(project, args.bundles / name, eda=False, timeout=args.timeout)
    require(result.detector is not None, "Expected a monitor for integration")
    files = result.hardware()
    common = files["monitor.sv"] + files["instrumented.sv"]
    text = common + reference(project.circuit)
    baseline = measure(text, "ww_reference", args)
    observed = measure(text, "ww_instrumented", args)
    delta = {k: observed[k] - baseline[k] for k in ("lut4", "ff", "carry", "ram")}
    return {
        "name": name,
        "binding": project.binding,
        "baseline": baseline,
        "instrumented": observed,
        "delta": delta,
        "monitor_sha256": digest(files["monitor.sv"].encode()),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--bundles", type=Path, default=ROOT / "build" / "bench")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "integrated")
    p.add_argument("--route", action="store_true")
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("designs", nargs="*")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    index = json.loads((HERE / "sources.json").read_bytes())
    rows = []
    for name in args.designs or index:
        if name not in index:
            p.error("Unknown design")
        print(name, flush=True)
        row = compare(name, index[name], args)
        (args.out / (name + ".json")).write_text(json.dumps(row, indent=2) + "\n")
        print("  Delta", row["delta"], flush=True)
        rows.append(row)
    summary = json.loads((args.bundles / "results.json").read_bytes())
    recorded = {k: summary[k] for k in ("yosys", "nextpnr", "platform", "kernel")}
    recorded["rows"] = rows
    (args.out / "results.json").write_text(json.dumps(recorded, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
