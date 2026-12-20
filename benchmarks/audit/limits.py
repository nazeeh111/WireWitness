#!/usr/bin/env python3
"""Repeat four native ablations and locate one exact discovery limit.

Only --regenerate imports the WireWitness compiler or needs Yosys and Z3.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
RAW = HERE / "results"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def regenerate(directory, cache):
    """Build the exact discovery requests from the scaling experiment."""
    sys.path.insert(0, str(HERE))
    from run import obtain
    from scaling import SECONDS, family

    from wirewitness.common import Budget
    from wirewitness.engine import Project
    from wirewitness.obligations import equivalence, lower_bound
    from wirewitness.proof import frame

    directory.mkdir(parents=True)
    lane = family(12)
    purchase = lane.search(Budget(SECONDS))
    boolean = lower_bound(lane.window, purchase.record["pairs"], purchase.cost)
    numeric = [p for p in purchase.problems if not hasattr(p, "seeds")]
    require(len(numeric) == 1, "Expected one linked bound")
    meta = json.loads((HERE / "sources.json").read_bytes())["uart_rx"]
    cfg = json.loads((HERE / "cases/uart_rx.json").read_bytes())
    project = Project(cfg, {cfg["sources"][0]: obtain(meta, cache)}, seconds=SECONDS)
    result = project.search(Budget(SECONDS))
    plain = equivalence(project.window, result.detector, result.record["cut"])
    reduced = result.problems[len(result.record["samples"]) :]
    for name, goals, fuel in (
        ("lanes-boolean", [boolean], 4096),
        ("lanes-bound", numeric, 4096),
        ("uart-plain", [plain], 100000),
        ("uart-cuts", reduced, 100000),
    ):
        (directory / f"{name}.ww").write_bytes(frame(goals, limit=fuel))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("kernel", type=Path)
    p.add_argument("--out", type=Path, help="record the results in a new file")
    p.add_argument("--regenerate", type=Path, help="derive requests in a new directory")
    p.add_argument("--cache", type=Path, default=HERE.parent / "build" / "upstream")
    args = p.parse_args()
    if args.out and args.out.exists():
        p.error("Choose a fresh output file")
    folder = args.regenerate or RAW / "queries"
    if args.regenerate:
        regenerate(folder, args.cache)
    command = [args.kernel.resolve()]
    if runner := os.getenv("WIREWITNESS_RUNNER"):
        command.insert(0, Path(runner).resolve())
    data = {
        "format": "wirewitness.limits/1",
        "kernel": sha(args.kernel.read_bytes()),
        "runner": bool(runner),
        "rows": [],
    }

    def test(name, raw, expected, fuel=None):
        run = subprocess.run(command, input=raw, capture_output=True, check=False, timeout=600)
        lines = run.stdout.splitlines()
        require(run.returncode == expected, f"{name} returned {run.returncode}")
        require((b"CLOSED" in lines) == (expected == 0), f"Unexpected verdict for {name}")
        row = {
            "name": name,
            "request_sha256": sha(raw),
            "exit": expected,
            "stdout_sha256": sha(run.stdout),
        }
        if fuel is not None:
            row["fuel"] = fuel
        if not expected:
            require(lines and lines[-1] == b"CLOSED", f"{name} lacked a final verdict")
            if fuel is not None:
                row["nodes"] = len(lines) - 1
                row["leaves"] = lines.count(b"0")
                goals = int(raw.splitlines()[0].split()[1])
                require(row["nodes"] == 2 * row["leaves"] - goals, "Invalid tree sizes")
        data["rows"].append(row)
        print(name, "exit", run.returncode, "nodes", row.get("nodes"), flush=True)
        return lines[:-1], row

    scaling = json.loads((RAW / "scaling.json").read_bytes())
    lane = next(r for r in scaling["lanes"] if r["lanes"] == 12)
    controls = {
        "uart-plain": scaling["uart"]["uncut"],
        "uart-cuts": scaling["uart"]["local_equalities_and_residual"],
        "lanes-bound": lane["price_question"],
        "lanes-boolean": lane["boolean_price_question"],
    }
    for name, reference in controls.items():
        raw = (folder / f"{name}.ww").read_bytes()
        require(sha(raw) == reference["request_sha256"], f"Request differs for {name}")
        require(reference["status"] in ("closed", "not_closed"), f"Inconclusive data for {name}")
        fuel = None if name == "lanes-bound" else reference["fuel"]
        _, row = test(name, raw, int(reference["status"] == "not_closed"), fuel)
        if fuel and "leaves" in reference:
            require(row.get("leaves") == reference["leaves"], f"Tree size differs for {name}")

    # Only the final fuel word changes. Each successful call of discover
    # visits one node. A full binary tree with L leaves has 2L-1 nodes.
    raw = (folder / "lanes-boolean.ww").read_bytes()
    require(raw.startswith(b"771 1\n") and raw.endswith(b" 1 4096\n"), "Expected a discovery frame")
    body = raw.removesuffix(b"1 4096\n")

    def at(limit):
        return body + f"1 {limit}\n".encode()

    tree, first = test("higher limit", at(400000), 0, 400000)
    count = first["nodes"]
    require(4096 < count <= 400000, "Unexpected discovery size")
    test("one node short", at(count - 1), 1, count - 1)
    exact, _ = test("exact node count", at(count), 0, count)
    require(exact == tree, "The discovered trees differ")
    replay = body + b"0 " + b" ".join(tree) + b"\n"
    echoed, final = test("replay", replay, 0)
    require(tree == echoed, "Checker did not echo the same tree")
    final["bytes"] = len(replay)
    require(sha(args.kernel.read_bytes()) == data["kernel"], "The checker changed")
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
