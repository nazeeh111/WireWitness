#!/usr/bin/env python3
"""Check an upstream round-robin arbiter in three entry domains and replay the wrapper."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from deps import fetch, sha

REV = "48ff7a7e2ef782cf778d47910cf85835c64b1bce"
DIGESTS = {
    "priority_encoder.v": "df28220d95b47df349a72803a9751aad331eb8e1435416e8686d00572a974dd5",
    "arbiter.v": "d54d337db4812f927b2e9b5788dfa39f9bd578ad01b7846c5fa7f2610b0923fa",
}
BASE = f"https://raw.githubusercontent.com/alexforencich/verilog-axis/{REV}/rtl/"


def simulate(sources, result, target, *, change=False):
    wrapper = result / "attached.sv"
    if change:
        text = wrapper.read_text()
        old = ", acknowledge[0]})"
        if text.count(old) != 1:
            raise ValueError("The negative control needs one acknowledgement tap")
        wrapper = target / "mutant.sv"
        wrapper.write_text(text.replace(old, ", acknowledge[1]})"))
    name = "mutant" if change else "original"
    output = target / (name + ".vvp")
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-s",
            "checker_tb",
            "-o",
            output,
            *sources,
            result / "monitor.sv",
            wrapper,
            HERE / "checker_tb.sv",
        ],
        check=True,
        timeout=120,
    )
    run = subprocess.run(["vvp", output], check=False, capture_output=True, text=True, timeout=120)
    log = run.stdout + run.stderr
    if change:
        if run.returncode == 0 or "Alarm disagreement" not in log:
            raise ValueError(
                f"Wrong acknowledgement tap escaped simulation or unexpected failure\n{log}"
            )
        print("Rejected swapped acknowledgement tap")
    else:
        if run.returncode or "Checked 2048 transitions with 128 pre-edge alarms" not in log:
            raise ValueError(f"Wrapper failed independent reference simulation\n{log}")
        print(log.splitlines()[0])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=ROOT / "build/arbiter", help="fresh output directory")
    p.add_argument(
        "--cache", type=Path, help="optionally fetch or verify upstream RTL in this directory"
    )
    args = p.parse_args()
    out = args.out.resolve()
    cfg = json.loads((HERE / "project.json").read_bytes())
    sources = []
    for name in cfg["sources"]:
        source = HERE / name
        if args.cache:
            source = fetch(args.cache / name, BASE + name, DIGESTS[name])
        if source.is_symlink() or not source.is_file() or sha(source) != DIGESTS[name]:
            raise SystemExit(f"Missing or changed arbiter input {name}")
        sources.append(source.resolve())
    out.mkdir(exist_ok=False, parents=True)
    for src in sources:
        shutil.copyfile(src, out / src.name)

    def ww(*cmd):
        process = subprocess.run(
            [sys.executable, "-B", ROOT / "ww", *cmd, "--timeout", "420", "--json"],
            cwd=out,
            text=True,
            stdout=subprocess.PIPE,
            check=True,
        )
        return json.loads(process.stdout)

    summary = {"upstream": REV, "sources": DIGESTS, "domains": {}}
    for start, expected in {
        "any": ("over_budget", 1),
        "reset": ("constant", 0),
        "reachable": ("observable", 0),
    }.items():
        file = out / (start + ".json")
        file.write_text(json.dumps({**cfg, "start": start}, indent=2) + "\n")
        destination = out / start
        built = ww("build", file, "--synth", "-o", destination)
        checked = ww("verify", file, destination)
        for result in (built, checked):
            if (result["status"], result["cost"]) != expected or result["proof"] != "rattle":
                raise ValueError(f"Unexpected {start} result")
            if not result["eda"]["dut_preservation"] or not result["eda"]["attachment"]:
                raise ValueError("Missing preservation or wiring check")
        fields = ("status", "cost", "event", "proof", "pins", "mapping", "reachability")
        summary["domains"][start] = {k: built[k] for k in fields if k in built}
        print(f"{start}  {checked['status']}  price {checked['cost']}", flush=True)
    if checked["reachability"]["reachable_states"] != 8:
        raise ValueError("Unexpected entry-state count")
    simulate(sources, destination, out)
    simulate(sources, destination, out, change=True)
    summary["simulation"] = {
        "testbench_sha256": sha(HERE / "checker_tb.sv"),
        "transitions": 2048,
        "alarms": 128,
        "swapped_ack_rejected": True,
    }
    (out / "results.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
