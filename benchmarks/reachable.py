#!/usr/bin/env python3
"""Compare arbitrary entry, reset reachability and a one-edge warm-up."""

import argparse
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from run import HERE, ROOT, environment, obtain, save_project, usage

from wirewitness.common import Budget, Limit, digest, execute, tool
from wirewitness.engine import Project, verify_bundle, write_bundle
from wirewitness.reach import MAX_BITS, MAX_STATES
from wirewitness.spec import require


def state_set(circuit, width, record):
    """Translate queue contents into register codes independently of the solver."""
    order = record["registers"]
    wires = [
        wire
        for name in ("o_valid", "o_data", "LOGIC.r_valid", "LOGIC.r_data")
        for wire in circuit.wires(name)
    ]
    require(
        len(wires) == len(order) == 2 + 2 * width and set(wires) == set(order), "Changed state layout"
    )
    bits = [1 << order.index(wire) for wire in wires]
    expected = set()
    for size in range(3):
        for payload in range(1 << (size * width)):
            code = (bits[0] if size else 0) | (bits[width + 1] if size == 2 else 0)
            for j, register in enumerate(bits[1 : 1 + width] + bits[width + 2 :]):
                if payload & (1 << j):
                    code |= register
            expected.add(code)
    require(expected == {r["state"] for r in record["rows"]}, "Wrong reachable state set")
    return len(expected)


def transitions(width, source, result, timeout):
    expected = (1 + (1 << width) + (1 << (2 * width))) * (4 << width)
    with TemporaryDirectory(prefix="ww-skid-") as directory:
        wd = Path(directory)
        files = {"skidbuffer.v": source, "skid_tb.sv": (HERE / "skid_tb.sv").read_text()}
        flags = ["-DSOURCE_ONLY"]
        if result is not None:
            files.update({k: result.hardware()[k] for k in ("monitor.sv", "attached.sv")})
            flags = []
        for name, text in files.items():
            (wd / name).write_text(text)
        execute(
            [
                tool("iverilog"),
                "-g2012",
                "-s",
                "skid_tb",
                "-o",
                "sim",
                f"-Pskid_tb.WIDTH={width}",
                *flags,
                *files,
            ],
            cwd=wd,
            timeout=timeout,
        )
        output = execute([tool("vvp"), "sim"], cwd=wd, timeout=timeout)
    require(f"QUEUE PASS {expected}" in output.splitlines(), "Incomplete transition simulation")
    return expected


def warmup_check(source, files, timeout):
    """Ask Yosys about the generated attachment on the original 32-bit RTL."""
    with TemporaryDirectory(prefix="ww-skid-") as directory:
        wd = Path(directory)
        (wd / "skidbuffer.v").write_text(source)
        for name in ("monitor.sv", "attached.sv"):
            (wd / name).write_text(files[name])
        for name in ("skid_miter.sv", "skid.ys"):
            (wd / name).write_bytes((HERE / name).read_bytes())
        log = execute([tool("yosys"), "-Q", "-T", "skid.ys"], cwd=wd, timeout=timeout)
    require(log.count("No constraints for initial state found.") == 3, "Unexpected initial state")
    require(log.count("SAT proof finished - model found") == 1, "Missing arbitrary-entry witness")
    require(log.count("SAT proof finished - no model found") == 2, "Incomplete warm-up checks")
    return {
        "arbitrary_counterexample": True,
        "first_after_reset": True,
        "after_any_ordinary_edge": True,
        "sha256": {
            **{name: digest(files[name].encode()) for name in ("monitor.sv", "attached.sv")},
            **{name: digest((HERE / name).read_bytes()) for name in ("skid_miter.sv", "skid.ys")},
        },
    }


def trial(source, width, start, args, history=0):
    began = time.monotonic()
    cfg = {
        "top": "skidbuffer",
        "sources": ["skidbuffer.v"],
        "parameters": {"DW": width, "OPT_LOWPOWER": 1},
        "clock": "i_clk",
        "reset": {"signal": "i_reset", "active": 1},
        "start": start,
        "history": history,
        "delay": 0,
        "event": "!o_ready && o_valid && !i_ready",
        "observed": ["o_ready", "i_ready"],
        "candidates": [{"name": "Output validity", "signals": ["o_valid"], "cost": 1}],
    }
    name = f"{start}-{width}" + (f"-h{history}" if history else "")
    project = Project(cfg, {"skidbuffer.v": source}, seconds=args.timeout)
    save_project(args.out / f"{name}.wwproj", project)
    row = {
        "width": width,
        "start": start,
        "history": history,
        "binding": project.binding,
        "registers": len(project.circuit.ff),
    }
    try:
        result = project.search(Budget(args.timeout))
    except Limit as exc:
        # Keep the two expected limits visible. Unexpected resource failures must
        # still stop the experiment rather than turning into successful rows.
        bit_limit = row["registers"] > MAX_BITS and "register bits" in str(exc)
        state_limit = 1 + 2**width + 4**width > MAX_STATES and "reachable states" in str(exc)
        if start != "reachable" or not (bit_limit or state_limit):
            raise
        row.update({"status": "unknown", "reason": str(exc)})
        result = None
    if result is not None:
        result.certify(timeout=args.timeout)
        result.validate(args.timeout)
        out = args.out / name
        write_bundle(out, result)
        fresh = Project(cfg, project.sources, seconds=args.timeout)
        checked = verify_bundle(fresh, out, eda=False, timeout=args.timeout)
        expected = {"any": ("repair", 1), "reset": ("constant", 0), "reachable": ("observable", 0)}
        if history:
            expected["any"] = ("observable", 0)
            row["source_sat"] = warmup_check(source, checked.hardware(), args.timeout)
        require((checked.status, checked.cost) == expected[start], "Unexpected control result")
        if start == "reset":
            require(checked.report()["constant"] is False, "The freshly reset queue must be empty")
        if start == "reachable":
            require(width <= 4, "Independent enumeration is restricted to small configurations")
            count = state_set(fresh.circuit, width, checked.record["reachability"])
            require(count == 1 + 2**width + 4**width, "Unexpected queue count")
            row["matched_states"] = count
        row.update(
            {
                "status": checked.status,
                "cost": checked.cost,
                "pins": checked.report()["pins"],
                "metrics": checked.report()["metrics"],
                "eda": result.eda,
                "questions": len(checked.problems),
                "transcript_sha256": digest((out / "closed.ww").read_bytes()),
                "replayed": True,
            }
        )
    if start == "reachable" and width <= 4:
        row["transitions"] = transitions(width, source, result, args.timeout)
        row["simulated_monitor"] = result is not None
    row["wall_s"] = round(time.monotonic() - began, 3)
    print(name, row["status"], row.get("matched_states"), row.get("transitions"), flush=True)
    (args.out / f"{name}.json").write_text(json.dumps(row, indent=2) + "\n")
    return row


def main():
    started = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "reachable")
    p.add_argument("--timeout", type=int, default=600)
    args = p.parse_args()
    args.out.mkdir(parents=True)
    meta = json.loads((HERE / "sources.json").read_text())["skidbuffer"]
    source = obtain(meta, args.cache)
    data = {
        "format": "wirewitness.reachable/1",
        **environment(args.out),
        "source": meta,
        "timeout_s": args.timeout,
        "max_states": MAX_STATES,
        "max_bits": MAX_BITS,
        "testbench_sha256": digest((HERE / "skid_tb.sv").read_bytes()),
    }
    tests = [(1, "any"), (1, "reset"), *((n, "reachable") for n in (1, 2, 3, 4, 32))]
    tests.extend([(32, "any"), (32, "reset")])
    data["rows"] = [trial(source, n, start, args) for n, start in tests]
    data["rows"].append(trial(source, 32, "any", args, history=1))
    data.update(usage(started))
    (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
