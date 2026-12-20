#!/usr/bin/env python3
"""Measure total area with and without the observer in the same synthesis flow.

A standalone monitor count misses the routing cost of exposing a probe,
logic sharing and optimization changes elsewhere. Compare each integration
with its uninstrumented counterpart and retain failed routes.
"""

import argparse
import json
import re
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from run import HERE, ROOT, environment, obtain, usage

from wirewitness.attachment import check_attachment, subject, unavailable_pins
from wirewitness.common import Error, digest
from wirewitness.engine import Project, verify_bundle
from wirewitness.hardware import instance, port_decls
from wirewitness.spec import require
from wirewitness.validation import ice40, simulate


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
        # The full PicoRV32 interface exceeds this package. Preserve that
        # negative result, but propagate timeouts, crashes and tool failures.
        detail = str(exc)
        pins = re.search(r"\bSB_IO:\s+(\d+)/\s*(\d+)", detail)
        if (
            not args.route
            or not detail.startswith("nextpnr-ice40 exited 125.")
            or "ERROR: Unable to find a placement location" not in detail
            or not pins
            or int(pins[1]) <= int(pins[2])
        ):
            raise
        result = ice40(text, top=top, route=False, timeout=args.timeout)
        result["route_failure"] = detail[-900:]
        result["route_exit"] = 125
        result["io_used"] = int(pins[1])
        result["io_available"] = int(pins[2])
    result["elapsed_s"] = round(time.monotonic() - start, 3)
    return result


def compare_direct(result, args):
    """Keep the original source available to memory and carry-chain inference."""
    project = result.project
    circuit = project.circuit
    pins = result.report()["pins"]
    files = result.hardware()
    monitor = files["monitor.sv"]
    text = "\n".join([*project.sources.values(), monitor, ""])
    bare = "\n".join(
        [
            "module ww_attached(",
            "    " + ",\n    ".join(port_decls(circuit)),
            ");",
            subject(circuit),
            "endmodule",
        ]
    )
    baseline = measure(text + bare, "ww_attached", args)
    missing = unavailable_pins(circuit, pins)
    if missing:
        require("attached.sv" not in files, "Unexpected source wrapper for internal probes")
        return {
            "baseline": baseline,
            "unavailable_pins": missing,
            "instrumented": None,
            "delta": None,
        }
    require("attached.sv" in files, "The source attachment is missing")
    wrapper = files["attached.sv"]
    checks = check_attachment(circuit, pins, project.sources, monitor, wrapper, timeout=args.timeout)
    if "source_tb.sv" in files:
        # Drive the same reset witnesses against the source-preserving wrapper.
        with TemporaryDirectory(prefix="ww-attached-") as directory:
            wd = Path(directory)
            paths = []
            for i, src in enumerate(project.sources.values()):
                paths.append(f"src{i}.sv")
                (wd / paths[-1]).write_text(src)
            tb = files["source_tb.sv"].replace("ww_instrumented ww_copy", "ww_attached ww_copy")
            require("ww_attached ww_copy" in tb, "No wrapper in source replay")
            (wd / "tb.sv").write_text(tb)
            (wd / "monitor.sv").write_text(monitor)
            (wd / "attached.sv").write_text(wrapper)
            simulate(
                wd,
                "ww_source_replay",
                ["tb.sv", *paths, "monitor.sv", "attached.sv"],
                "WIREWITNESS SOURCE PASS",
                args.timeout,
            )
        checks["source_replay"] = True
    observed = measure(text + wrapper, "ww_attached", args)
    return {
        "baseline": baseline,
        "instrumented": observed,
        "delta": delta(baseline, observed),
        "attachment_sha256": digest(wrapper.encode()),
        "attachment_checks": checks,
    }


def delta(baseline, observed):
    return {k: observed[k] - baseline[k] for k in ("lut4", "ff", "carry", "ram")}


def compare(name, meta, args):
    cfg = json.loads((HERE / "cases" / (name + ".json")).read_bytes())
    src = obtain(meta, args.cache)
    project = Project(cfg, {cfg["sources"][0]: src}, seconds=args.timeout)
    # Never run producer-supplied code from a benchmark directory.
    result = verify_bundle(project, args.bundles / name, eda=False, timeout=args.timeout)
    require(result.detector is not None, "Expected a monitor for integration")
    files = result.hardware()
    base = {
        "name": name,
        "binding": project.binding,
        "monitor_sha256": digest(files["monitor.sv"].encode()),
        "transcript_sha256": digest((args.bundles / name / "closed.ww").read_bytes()),
    }
    if args.direct:
        return {**base, **compare_direct(result, args)}
    common = files["monitor.sv"] + files["instrumented.sv"]
    text = common + reference(project.circuit)
    baseline = measure(text, "ww_reference", args)
    observed = measure(text, "ww_instrumented", args)
    return {
        **base,
        "instrumented_sha256": digest(files["instrumented.sv"].encode()),
        "baseline": baseline,
        "instrumented": observed,
        "delta": delta(baseline, observed),
    }


def main():
    started = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--bundles", type=Path, default=ROOT / "build" / "bench")
    p.add_argument("--out", type=Path)
    p.add_argument("--direct", action="store_true", help="Attach to top-level ports on original RTL")
    p.add_argument("--route", action="store_true")
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("designs", nargs="*")
    args = p.parse_args()
    mode = "direct" if args.direct else "integrated"
    if args.out is None:
        args.out = ROOT / "build" / mode
    index = json.loads((HERE / "sources.json").read_bytes())
    if len(set(args.designs)) != len(args.designs) or any(n not in index for n in args.designs):
        p.error(f"Choose distinct designs from {', '.join(index)}")
    args.out.mkdir(parents=True, exist_ok=False)
    recorded = {
        "format": f"wirewitness.{mode}/1",
        **environment(args.out, args.route),
        "timeout_s": args.timeout,
    }
    rows = []
    for name in args.designs or index:
        print(name, flush=True)
        row = compare(name, index[name], args)
        (args.out / (name + ".json")).write_text(json.dumps(row, indent=2) + "\n")
        if row["delta"] is None:
            print("  No direct attachment. Internal probes required.", flush=True)
        else:
            print("  Delta", row["delta"], flush=True)
        rows.append(row)
    recorded.update(usage(started))
    recorded["rows"] = rows
    (args.out / "results.json").write_text(json.dumps(recorded, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
