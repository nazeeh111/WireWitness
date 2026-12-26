"""Check original RTL against a run counter and every exported monitor independently."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from marginal_ref import PLANS, reference

HERE = Path(__file__).resolve().parent
WW = [sys.executable, HERE.parents[1] / "ww"]
PROJECT = HERE / "marginal.json"
CURVE = [(size, len(taps)) for size, taps in PLANS.items()]
SOURCE = "a93454041ca882103395f8b1ce418591368de67b6e60edd395a8a158494c554a"


def check(ok, why):
    if not ok:
        raise ValueError(why)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(folder, *args):
    task = subprocess.run(args, cwd=folder, capture_output=True, text=True, timeout=480, check=False)
    check(task.returncode == 0, task.stderr + task.stdout)
    return task.stdout


def pdr(wd, width, mode, fault):
    name = f"m{mode}-f{fault}"
    sources = "origin.sv monitor.sv instrumented.sv miter.sv"
    if mode == 2:
        sources += " attached.sv"
    params = f"-chparam WIDTH {width} -chparam MODE {mode} -chparam FAULT {fault}"
    script = (
        f"read_verilog -sv -defer -noautowire {sources}; "
        f"hierarchy -check -top marginal_miter {params}; "
        "proc; flatten; opt; memory_map; opt; async2sync; opt; techmap; opt; "
        "dffunmap; aigmap; setundef -anyseq; opt_clean; check -assert; "
        f"write_aiger -zinit -map {name}.map {name}.aig"
    )
    run(wd, "yosys", "-q", "-p", script)
    ports = (wd / f"{name}.map").read_text().splitlines()
    for kind, expected in [("input", {"clk", "rst", "i", "e", "rearm"}), ("output", {"mismatch"})]:
        names = {line.split()[3] for line in ports if line.startswith(kind + " ")}
        check(names == expected, f"Unexpected ports: {kind} {names}")
    log = run(wd, "yosys-abc", "-s", "-c", f"read_aiger {name}.aig; lcorr; dc2; pdr")
    (wd / f"{name}.log").write_text(log)
    if not fault:
        check("Property proved." in log, f"ABC did not prove {wd} {name}: {log}")
        return "proved"
    match = re.search(r"asserted in frame (\d+)", log)
    check(match, f"ABC failed to find an expected fault {wd} {name}: {log}")
    return int(match[1])


def capture(wd, bundle, plan, width):
    """The s5 recording loses an input. A later word recovers it on the other buses."""
    run(
        wd,
        "iverilog",
        "-g2012",
        "-s",
        "near_miss",
        f"-Pnear_miss.WIDTH={width}",
        "-o",
        "compare",
        "origin.sv",
        "monitor.sv",
        "instrumented.sv",
        HERE / "marginal_tb.sv",
    )
    log = run(wd, "vvp", "compare").splitlines()
    check("PASS near miss" in log, "Expected a successful comparison with upstream")
    samples = [line.split()[1:] for line in log if line.startswith("SAMPLE ")]
    check([int(row[0]) for row in samples] == list(range(16)), "Missing simulated sample")
    words = [row[1] for row in samples]
    check("".join(words).count("x") == 1 and words[1][-2] == "x", "Unexpected missing reading")
    # Only the wall-clock date varies. Preserve the Icarus timing and values.
    path = wd / "pulse.vcd"
    path.write_bytes(re.sub(rb"^\$date\s+[^$]+\$end\s*", b"", path.read_bytes()))
    if plan in ("s3", "s5"):
        check(
            path.read_bytes() == (HERE / f"near-miss-{plan}.vcd").read_bytes(),
            "Published capture changed",
        )
    args = [
        *WW,
        "scan",
        PROJECT,
        path,
        "--scope",
        "near_miss",
        "--skip",
        "1",
        "--anchor",
        "reset",
        "--reset-net",
        "near_miss.rst_ni",
        "--at",
        "4",
        "--from-allocation",
        bundle,
        "--plan",
        plan,
        "--tap-bus",
        "near_miss.captured",
        "--json",
        "--timeout",
        "420",
    ]
    result = json.loads(run(wd, *args, "-o", "scan"))
    check(result == json.loads(run(wd, *args, "--replay", "scan")), "Different capture replay")
    focus = result["focus"]
    check(
        result["proof"] == "rattle"
        and result["samples"] == 16
        and result["unknown"] == 1
        and result["mapped_channels"] == width
        and result["counts"]["clear"] == 15
        and focus["sample"] == 4,
        "Unexpected timeline",
    )
    if plan == "s5":
        check(
            focus["verdict"] == "ambiguous"
            and focus["opposed_through"] == 15
            and focus["single_reads"] == 5
            and {"signal": "stored_vector_q[1]", "sample": 3, "failure_if": 1} in focus["nearest"],
            "Lost the two incompatible explanations or the restoring tap",
        )
    else:
        check(
            focus["verdict"] == "failure" and focus["decided_at"] == 4,
            "A delayed copy should recover the missing bit",
        )
    return {
        "bus": words,
        "focus": focus,
        "vcd_sha256": digest(path),
        "questions": result["questions"],
        "transcript": digest(wd / "scan" / "closed.ww"),
        "samples": result["samples"],
    }


def study(folder, bundle):
    witnesses = reference()
    folder, bundle = folder.resolve(), bundle.resolve()
    cfg = json.loads(
        run(
            HERE,
            *WW,
            "allocate",
            PROJECT,
            "--replay",
            bundle,
            "--budget",
            "1",
            "--bit-cost",
            "2",
            "--json",
            "--timeout",
            "420",
        )
    )
    check(cfg["decision"]["name"] == "s3" and cfg["decision"]["total"] == 5, "Unexpected tariff")
    check([p["name"] for p in cfg["points"]] == ["s1", "s2", "s3", "s5"], "Wrong reporter names")
    check(digest(HERE / "prim_filter.sv") == SOURCE, "Wrong RTL")
    check(cfg["complete"] and cfg["proof"] == "rattle", "Run allocation and replay first")
    check((cfg["delay"], cfg["history"]) == (0, 4), "Wrong timing")
    check([(p["states"], p["cost"]) for p in cfg["points"]] == CURVE, "Wrong curve")
    folder.mkdir(parents=True)
    results = {"packings": [{"ages": k, "prefixes": v} for k, v in witnesses.items()]}
    for p in cfg["points"]:
        wd = folder / p["name"]
        wd.mkdir()
        files = {"origin.sv": HERE / "prim_filter.sv", "miter.sv": HERE / "marginal_miter.sv"}
        for part in ("monitor.sv", "instrumented.sv", "attached.sv"):
            target = bundle / (p["name"] + "-" + part)
            if part != "attached.sv" or target.exists():
                files[part] = target
        for path, src in files.items():
            (wd / path).write_bytes(src.read_bytes())
        width = len(p["pins"])
        modes = {"instrumented": 0, "independent_clear": 1}
        if "attached.sv" in files:
            modes["attached"] = 2
        test = {
            "sha256": {path: digest(src) for path, src in files.items()},
            "abc": {label: pdr(wd, width, m, 0) for label, m in modes.items()},
            "fault_frames": {
                "three_highs": pdr(wd, width, 0, 1),
                "ignore_bypass": pdr(wd, width, 0, 2),
                "miss_rearm": pdr(wd, width, 1, 3),
            },
        }
        check(set(test["fault_frames"].values()) == {5}, "Faults must be visible at first validity")
        test["capture"] = capture(wd, bundle, p["name"], width)
        results[p["name"]] = test
        print(p["name"], test["abc"], test["fault_frames"], flush=True)
    (folder / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--compare", action="store_true", help="match the published study")
    args = parser.parse_args()
    study(args.out, args.bundle)
    if args.compare:
        recorded = json.loads((HERE / "marginal-results.json").read_bytes())
        check(
            json.loads((args.out / "results.json").read_bytes()) == recorded["checks"],
            "Changed plans, hardware checks or diagnosis",
        )
