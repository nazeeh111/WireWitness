"""Evaluate the fixed width-converter protocol without hiding failed cases."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FROZEN = "045c1fbfa614b3d3b162c450d1b9161b76a7307c"
WIDTHS = ((8, 8), (8, 16), (16, 8), (8, 64), (64, 8))
VENDOR = "42e8a1289d4aa2dfd90785c983d3f5790c9c4a2cb957cfd42ea1d39435032c67"
WALL = 600


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inputs(out, a, b):
    project = json.loads((HERE / "project.json").read_bytes())
    project["parameters"] = {"IN_BITS": a, "OUT_BITS": b}
    out.mkdir()
    for k in project["sources"]:
        data = (HERE / k).read_bytes()
        if k == "axis_adapter.v" and sha(data) != VENDOR:
            raise ValueError("Upstream adapter bytes changed")
        (out / k).write_bytes(data)
    path = out / "project.json"
    path.write_text(json.dumps(project, indent=2) + "\n")
    return path


def call(args, work):
    return subprocess.run(args, cwd=work, text=True, capture_output=True, check=False, timeout=WALL)


def evaluate(ww, path, family, frozen):
    folder = path.parent / family
    command = [sys.executable, "-B", ww, "trial", path, "--timeout", "300", "--json"]
    start = time.monotonic_ns()
    try:
        flags = [] if frozen else ["--keep-pins"]
        p = call([*command, *flags, "--family", family, "-o", folder], path.parent)
    except subprocess.TimeoutExpired:
        return {"outcome": "timeout", "seconds": WALL}
    result = {"exit": p.returncode, "compile_ns": time.monotonic_ns() - start}
    if p.returncode:
        message = p.stderr.strip().splitlines()[-1]
        if len(message) > 300 or "/" in message:
            raise ValueError("Inspect unexpected diagnostic before publishing")
        return {
            **result,
            "outcome": "limit" if p.returncode == 3 else "rejected",
            "diagnostic": message,
        }
    if frozen:
        raise ValueError("The frozen baseline changed. Inspect the full result.")
    r = json.loads(p.stdout)
    replay = call([*command, "--replay", folder], path.parent)
    if replay.returncode or replay.stdout != p.stdout or r["proof"] != "rattle":
        raise ValueError(f"Trial replay failed for {path.parent.name}/{family}")
    if set(r["pins_lsb"]) != {"s_valid", "s_ready", "m_valid", "m_ready"}:
        raise ValueError("The trial must retain all four handshake positions")
    receipt = json.loads((folder / "proof.json").read_bytes())
    tape = (folder / "closed.ww").read_bytes()
    standalone = call(
        [sys.executable, "-B", ww, "replay", folder / "closed.ww", "--json"], path.parent
    )
    if standalone.returncode or json.loads(standalone.stdout)["transcript_sha256"] != sha(tape):
        raise ValueError("Confined replay failed")
    from verify import verify

    check = verify(folder, path.parent / ("verify-" + family), *path_widths(path))
    return {
        **result,
        "outcome": "checked",
        "normalization": r.get("normalization"),
        "report": {
            k: r[k]
            for k in (
                "clocks",
                "clock_lower",
                "clock_bound_at_raw",
                "read_lower",
                "minimum_raw",
                "read_lower_on_drive",
                "read_optimal",
                "clock_optimal",
                "separated_flips",
                "raw_edges",
                "sticky_edges",
                "legal_words",
                "alarm_words",
                "live_bits",
                "design_bits",
                "states",
                "moves",
                "inputs_lsb",
                "pins_lsb",
                "eda",
            )
        },
        "questions": len(receipt["questions"]),
        "kernel": receipt["kernel_sha256"],
        "replay": receipt["replay_sha256"],
        "transcript_bytes": len(tape),
        "transcript_sha256": sha(tape),
        "monitor_sha256": sha((folder / "monitor.sv").read_bytes()),
        "simulation": check,
    }


def path_widths(path):
    parameters = json.loads(path.read_bytes())["parameters"]
    return parameters["IN_BITS"], parameters["OUT_BITS"]


def run(out, compiler):
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    frozen = compiler is not None
    root = compiler.resolve() if frozen else ROOT
    if frozen:
        head = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
        if head != FROZEN:
            raise ValueError("Use the frozen compiler checkout")
        subprocess.run(["git", "-C", root, "diff", "--quiet", FROZEN, "--", "src", "ww"], check=True)
    results = {
        "compiler": FROZEN if frozen else "current",
        "inputs": {
            k: sha((HERE / k).read_bytes())
            for k in ("axis_adapter.v", "adapter.sv", "project.json", "PROTOCOL.md")
        },
        "cases": {},
    }
    if not frozen:
        results["harness"] = {
            k: sha((HERE / k).read_bytes()) for k in ("measure.py", "sim.sv", "verify.py")
        }
    for a, b in WIDTHS:
        path = inputs(out / f"{a}x{b}", a, b)
        for family in ("cube", "boolean"):
            name = f"{a}x{b}/{family}"
            case = evaluate(root / "ww", path, family, frozen)
            results["cases"][name] = case
            print(name, case["outcome"], case.get("diagnostic", ""), flush=True)
            (out / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new study folder")
    parser.add_argument("--frozen", type=Path, help="clean checkout of the frozen compiler")
    args = parser.parse_args()
    run(args.out, args.frozen)
