"""Audit the four filter implementations, six controls and boundary harnesses."""

import argparse
import json
from pathlib import Path
from statistics import median

from installed import AGES, FILES, HERE, cases, need, sha


def check(fresh=None):
    result = json.loads((HERE / "installed-results.json").read_bytes())
    study = result["placed"]
    marginal = json.loads((HERE / "marginal-results.json").read_bytes())["checks"]
    inputs = {p: sha(HERE / p) for p in (*FILES, "installed.py", "prim_filter.sv", "marginal.json")}
    for size in AGES:
        name = f"s{size}"
        for part in ("monitor.sv", "instrumented.sv"):
            inputs[name + "-" + part] = marginal[name]["sha256"][part]
    inputs["cells_sim.v"] = "b5b2bcd86c0d6eea269015aaebff1d5fb66e7ec3f7eded0bde07406e5ac99527"
    need(study["inputs"] == inputs, "Different installed sources, monitors or cell models")
    rows = study["rows"]
    need(study["seeds"] == [1, 7, 29], "Unexpected seed protocol")
    need(set(rows) == {f"{a}-{b}" for a, b in cases()}, "Missing or extra measurement")
    need(rows["flat-original"] == rows["flat-echo"], "The null flat wrapper changed the design")
    for name, row in rows.items():
        runs = row["routes"]
        baseline = name.endswith(("original", "echo"))
        need(row["pdr"] == "proved" and row["fault_frame"] == (2 if baseline else 7), name)
        need([r["seed"] for r in runs] == study["seeds"], f"Changed seeds on {name}")
        need(all(r["lc"] == row["lc"] for r in runs), f"Changed cell count on {name}")
        need(median(r["mhz"] for r in runs) == row["median_mhz"], f"Wrong median on {name}")
        if "same_q" in row:
            need(row["same_q"] == (4 if name == "keep-async" else 0), f"Changed sharing on {name}")
    need(rows["keep-async"]["same_q"] == 4 and rows["split-async"]["same_q"] == 0, "Missing controls")
    print("Variant          FF   LUT4    LC   Median MHz")
    for name, row in rows.items():
        print(f"{name:15} {row['ff']:3} {row['lut4']:5} {row['lc']:5} {row['median_mhz']:12.3f}")
    if fresh:
        data = json.loads((fresh / "results.json").read_bytes())
        need(data["inputs"] == inputs and data["seeds"] == study["seeds"], "Different experiment")
        need(data["rows"].keys() == rows.keys(), "Different set of implementations")
        for name, row in rows.items():
            need(data["rows"][name] == row, f"Different reproduction on {name}")
        print("All mapped checks, negative controls and routes reproduced.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--compare", type=Path, help="fresh installed.py output directory")
    check(cli.parse_args().compare)
