"""Replay the failure caused by moving one missing reading between pipeline stages."""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness.common import digest
from wirewitness.spec import require


def invoke(wd, *args):
    p = subprocess.run(args, cwd=wd, text=True, check=False, capture_output=True, timeout=1200)
    require(not p.returncode, (p.stderr + p.stdout)[-1800:])
    return p.stdout


def experiment(wd):
    wd.mkdir(parents=True)
    ww = (sys.executable, "-B", str(ROOT / "ww"))
    invoke(wd, *ww, "init", "input", "--example", "denied")
    project = "input/project.json"
    common = ("--timeout", "600", "--json")
    allocate = (*ww, "allocate", project, *common)
    curve = json.loads(
        invoke(
            wd,
            *allocate,
            "--pipeline",
            "--delay",
            "5",
            "--history",
            "2",
            "--erasures",
            "1",
            "--route",
            "-o",
            "curve",
        )
    )
    again = json.loads(invoke(wd, *allocate, "--replay", "curve", "--data-states", "15"))
    require(
        again["decision"]["name"] == "b3"
        and again["decision"]["required_price"] == 18
        and curve["decision"]["name"] == "b4"
        and again == {**curve, "mapping": None, "decision": again["decision"]},
        "Allocation replay changed",
    )
    require(
        [(q["bits"], q["cost"]) for q in curve["points"]] == [(3, 18), (4, 7)]
        and curve["proof"] == "rattle",
        "Unexpected erasure prices",
    )
    print("Replayed b3 at 15 states and b4 at 16 or more", flush=True)
    result = {"curve": curve, "cases": {}}
    invoke(
        wd,
        "iverilog",
        "-g2012",
        "-s",
        "top",
        "-o",
        "sim",
        "input/denied.sv",
        *[f"curve/b4-{name}.sv" for name in ("monitor", "instrumented", "attached")],
        str(HERE / "loss_tb.sv"),
    )
    for name, switched in (("fixed", False), ("switched", True)):
        raw = invoke(wd, "vvp", "-n", "sim", *(["+switch"] if switched else []))
        require(
            f"WIREWITNESS 16 SAMPLES, {int(switched)} MISSED" in raw.splitlines(),
            "Unexpected alarm count",
        )
        vcd = (wd / "capture.vcd").read_bytes()
        # Remove the run date only. Keep the simulator, tick scale, all
        # declarations and every value change, including unknown values.
        stable, count = re.subn(rb"\A\$date\s+.*?\s+\$end\s+", b"", vcd, count=1, flags=re.DOTALL)
        require(count == 1 and stable.startswith(b"$version"), "Unexpected Icarus VCD header")
        capture = name + ".vcd"
        (wd / capture).write_bytes(stable)
        scan = (
            *ww,
            "scan",
            project,
            capture,
            "--from-allocation",
            "curve",
            "--plan",
            "b4",
            "--tap-bus",
            "top.tap",
            "--present-bus",
            "top.present",
            "--clock",
            "top.clk",
            "--reset-net",
            "top.reset",
            "--skip",
            "1",
            "--anchor",
            "reset",
            "--at",
            "4",
            *common,
        )
        report = json.loads(invoke(wd, *scan, "-o", name))
        require(json.loads(invoke(wd, *scan, "--replay", name)) == report, "Scan replay changed")
        focus = report["focus"]
        require(
            report["proof"] == "rattle"
            and report["unknown"] == 16
            and report["known"] == 16
            and focus["verdict"] == ("ambiguous" if switched else "failure")
            and focus["decided_at"] == (None if switched else 6)
            and focus["single_reads"] == (4 if switched else 2)
            and report["delivery"]
            == {
                "lanes": 2,
                "received": 14 - int(switched),
                "lost": int(switched),
                "first_lost": 4 if switched else None,
                "uncertain": 0,
                "pending": 2,
            },
            "Wrong loss diagnosis",
        )
        timeline = wd / name / "timeline.csv"
        rows = list(csv.DictReader(timeline.read_text().splitlines()))
        for t, row in enumerate(rows):
            missing = switched and t == 4
            expected = "pending" if t >= 14 else "lost" if missing else "received"
            expected_time = "" if missing or t >= 14 else str(t + 1 if switched and t == 5 else t + 2)
            verdict = "ambiguous" if not expected_time else "failure" if t in (4, 7) else "clear"
            require(
                row["delivery"] == expected
                and row["decided_at"] == expected_time
                and row["verdict"] == verdict,
                f"Wrong {name} answer at {t}",
            )
        result["cases"][name] = {
            "focus": focus,
            "questions": report["questions"],
            "counts": report["counts"],
            "delivery": report["delivery"],
            "observed_misses": int(switched),
            "vcd": digest(stable),
            "timeline": digest(timeline.read_bytes()),
        }
        print(name, focus["verdict"], report["delivery"], flush=True)
    result["files"] = {
        str(path.relative_to(wd)): digest(path.read_bytes())
        for folder in ("curve", "fixed", "switched")
        for path in sorted((wd / folder).iterdir())
        if path.name in ("allocation.json", "scan.json", "closed.ww") or path.name.endswith(".sv")
    }
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path, help="fresh output directory")
    p.add_argument("--compare", action="store_true", help="compare all logical results and RTL")
    args = p.parse_args()
    wd = args.out.resolve()
    result = experiment(wd)
    (wd / "results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    if args.compare:
        saved = json.loads((HERE / "results.json").read_bytes())
        for data in (result, saved):
            data["curve"].pop("mapping")
        require(saved == result, "Logical results or hardware changed")
        print("All non-routing results matched")


if __name__ == "__main__":
    main()
