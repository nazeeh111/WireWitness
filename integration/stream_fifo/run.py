#!/usr/bin/env python3
"""Replay the FIFO monitor, check the attached RTL and compare total iCE40 area."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))

from holdout import SOURCE
from run import environment
from ties import RESOURCES, implementation

from wirewitness.common import Error, digest, execute, parse_json, tool
from wirewitness.spec import require
from wirewitness.validation import ice40

MONITORED = ("generated", "direct", "counter")

# Each mutation must compile and be rejected for the indicated reason.
FAULTS = {
    "swapped_taps": (".probe({i_wr, i_rd})", ".probe({i_rd, i_wr})", "Alarm disagreement"),
    "hold_on_both": (
        "ww_memory <= next_state;",
        "if (probe != 2'b11) ww_memory <= next_state;",
        "Alarm disagreement",
    ),
    "pulse_sticky": ("if (decision) sticky <= 1;", "sticky <= decision;", "Sticky disagreement"),
    "always_valid": ("assign valid = !clear;", "assign valid = 1'b1;", "Valid disagreement"),
    "accept_on_full": (".OPT_WRITE_ON_FULL(0)", ".OPT_WRITE_ON_FULL(1)", "Changed DUT flags"),
    "corrupt_data": (".i_data(i_data)", ".i_data(~i_data)", "Changed DUT data"),
}


def track(out, timeout, route):
    cmd = [
        sys.executable,
        "-B",
        ROOT / "ww",
        "track",
        "project.json",
        "--json",
        "--timeout",
        str(timeout),
    ]

    def checked(*flags):
        data = execute([*cmd, *flags], cwd=out, timeout=timeout * 12)
        return json.loads(data)

    built = checked("-o", "bundle", "--route" if route else "--synth")
    replay = checked("--replay", "bundle")
    standalone = built.pop("mapping")
    require(replay.pop("mapping") is None and built == replay, "Tracking replay disagrees")
    require(
        replay["status"] == "repair"
        and replay["binding"]["sources"] == {"sfifo.v": SOURCE["sha256"]}
        and replay["cost"] == replay["budget"] == 1
        and replay["selected"] == [0]
        and replay["observed"] == ["i_wr"]
        and replay["assume"] == []
        and [(p["index"], p["net"]) for p in replay["pins"]] == [(0, "i_rd"), (1, "i_wr")]
        and replay["lookback"]["finite"] is False
        and replay["memory"]["states"] == replay["memory"]["lower_bound"] == 9
        and replay["control"]["transitions"] == replay["memory"]["rules"] == 36
        and replay["proof"] == "rattle"
        and replay["questions"] > 0
        and replay["eda"]["attachment"] == {"dut_ports": 9, "pin_bits": 2}
        and replay["eda"]["simulated_rules"] == 36
        and replay["eda"]["dut_preservation"]["dut_output_bits"] == 14,
        "Unexpected tracking result",
    )
    print("Replayed", replay["questions"], "native obligations", flush=True)
    replay.pop("traces")
    return {**replay, "standalone": standalone}


def simulate(out, rtl, timeout, expect_failure=None):
    with TemporaryDirectory(prefix="ww-stream-") as folder:
        wd = Path(folder)
        (wd / "attached.sv").write_text(rtl)
        execute(
            [
                tool("iverilog"),
                "-g2012",
                "-s",
                "fifo_tb",
                "-o",
                "sim",
                out / "sfifo.v",
                "attached.sv",
                out / "fifo_tb.sv",
            ],
            cwd=wd,
            timeout=timeout,
        )
        run = subprocess.run(
            [tool("vvp"), "sim"], cwd=wd, capture_output=True, text=True, check=False, timeout=timeout
        )
    log = run.stdout + run.stderr
    if expect_failure:
        found = re.search(rf"{expect_failure} at cycle (\d+)", log)
        require(run.returncode > 0 and found, f"Mutation escaped or failed unexpectedly\n{log}")
        return {"detected": expect_failure, "cycle": int(found[1])}
    lines = [line for line in log.splitlines() if line.startswith("PASS ")]
    require(run.returncode == 0 and len(lines) == 1, f"FIFO simulation failed\n{log}")
    return {k: int(value) for k, value in re.findall(r"(\w+)=(\d+)", lines[0])}


def prove(source, designs, out, timeout):
    """Compare public outputs against another original FIFO after a synchronous reset."""
    script = (
        "read_verilog -sv -noautowire design.sv; hierarchy -check -top fifo_equiv; "
        "proc; flatten; opt; memory_map; opt; techmap; opt; dffunmap; aigmap; "
        "setundef -anyseq; opt_clean; check -assert; write_aiger -zinit miter.aig"
    )
    miter = (out / "miter.sv").read_text()

    def check(name, variant):
        with TemporaryDirectory(prefix="ww-pdr-") as folder:
            wd = Path(folder)
            (wd / "design.sv").write_text(f"{source}\n{variant}\n{miter}")
            execute(
                [tool("yosys"), "-Q", "-p", script],
                cwd=wd,
                timeout=timeout,
                log=out / f"{name}.yosys.log",
            )
            return execute(
                [tool("yosys-abc"), "-s", "-c", "read_aiger miter.aig; lcorr; dc2; pdr"],
                cwd=wd,
                timeout=timeout,
                log=out / f"{name}.abc.log",
            )

    for name in MONITORED:
        log = check(name, designs[name])
        require("Property proved." in log, f"Yosys/ABC could not prove {name}\n{log}")
        print("ABC proved", name, flush=True)
    frames = {}
    for name in ("hold_on_both", "corrupt_data"):
        before, after, _ = FAULTS[name]
        log = check(name, designs["generated"].replace(before, after))
        frame = re.search(r"asserted in frame (\d+)", log)
        require(frame, f"ABC failed to detect {name}\n{log}")
        frames[name] = int(frame[1])
    print("ABC counterexample frames", frames, flush=True)
    version = execute([tool("yosys-abc"), "-s", "-c", "version"], timeout=timeout).splitlines()[-1]
    return {"abc": version, "proved": MONITORED, "counterexample_frames": frames}


def compare(args, source):
    out = args.out
    monitor = (out / "bundle/monitor.sv").read_text()
    wrapper = (out / "bundle/attached.sv").read_text()
    baseline = (out / "baseline.sv").read_text()
    generated = monitor + "\n" + wrapper
    designs = {
        "bare": "`define WW_BARE\n" + baseline,
        "direct": baseline,
        "counter": "`define WW_COUNTER\n" + baseline,
        "generated": generated,
    }
    faults = {}
    for name, (before, after, reason) in FAULTS.items():
        require(generated.count(before) == 1, f"Missing or ambiguous mutation site for {name}")
        faults[name] = simulate(out, generated.replace(before, after), args.timeout, reason)
    print("Rejected", ", ".join(faults), flush=True)

    pdr = prove(source, designs, out, args.timeout) if args.pdr else None
    summary = simulate(out, generated, args.timeout)
    require(
        summary.get("cycles") == 286547
        and summary.get("resets") == 18602
        and summary.get("active_cases") == 18432
        and summary.get("reset_cases") == 72
        and summary.get("alarms") == 10545
        and summary.get("underflows") == 1367
        and summary.get("both_full") == 631
        and summary.get("both_empty") == 671,
        f"Simulation coverage changed {summary}",
    )
    print("Generated", summary, flush=True)
    for name in MONITORED[1:]:
        require(simulate(out, designs[name], args.timeout) == summary, f"{name} simulation disagrees")
        print(name, "matched", flush=True)

    summary["matched"] = MONITORED
    totals = {}
    for name, rtl in designs.items():
        text = source + "\n" + rtl
        if args.route:
            row = implementation(text, "ww_attached", args)
            require(
                all(r["logic_cells"] > 0 and len(r["clock_mhz"]) == 1 for r in row["routes"]),
                f"Incomplete routing estimates for {name}",
            )
        else:
            row = ice40(text, top="ww_attached", timeout=args.timeout)
        totals[name] = row
        row["delta"] = {k: row[k] - totals["bare"][k] for k in RESOURCES}
        print(name, {k: row[k] for k in RESOURCES}, flush=True)
    return {"simulation": summary, "negative_controls": faults, "pdr": pdr, "integrated": totals}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=HERE, help="local directory with the pinned sfifo.v")
    p.add_argument("--out", type=Path, default=ROOT / "build/stream-fifo", help="fresh directory")
    p.add_argument("--pdr", action="store_true", help="prove DUT and monitor outputs with yosys-abc")
    p.add_argument("--route", action="store_true", help="route all four designs at seeds 1, 2, 3")
    p.add_argument("--timeout", type=int, default=600, help="seconds per analysis or EDA check")
    p.set_defaults(seeds=(1, 2, 3))
    args = p.parse_args()
    args.out = out = args.out.absolute()
    require(args.timeout > 0, "Use a positive timeout")
    require(
        not out.exists() and not out.is_symlink(), f"Choose a fresh output directory. {out} exists"
    )

    file = args.cache / "sfifo.v"
    require(file.is_file(), "Missing pinned sfifo.v")
    source = file.read_bytes()
    require(digest(source) == SOURCE["sha256"], "Source hash mismatch for sfifo.v")
    project = (HERE / "project.json").read_bytes()
    cfg = parse_json(project.decode())
    require(
        isinstance(cfg, dict) and cfg.get("sources") == ["sfifo.v"], "Expected only the pinned FIFO"
    )
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    (out / "sfifo.v").write_bytes(source)
    (out / "project.json").write_bytes(project)
    # Pin the bench and controls before starting the longer tool invocations.
    for name in ("fifo_tb.sv", "miter.sv", "baseline.sv"):
        (out / name).write_bytes((HERE / name).read_bytes())

    versions = environment(out, args.route)
    versions["vvp"] = subprocess.check_output(
        [tool("vvp"), "-V"], stderr=subprocess.STDOUT, text=True, timeout=args.timeout
    ).splitlines()[0]
    tools = (
        "wirewitness",
        "python",
        "platform",
        "yosys",
        "z3",
        "iverilog",
        "vvp",
        "nextpnr",
        "kernel",
        "runner",
    )
    report = track(out, args.timeout, args.route)
    proof = json.loads((out / "bundle/proof.json").read_bytes())
    require(proof["kernel_sha256"] == versions["kernel"], "Checker changed while tracking")
    results = {
        "format": "wirewitness.stream-fifo/1",
        "source": SOURCE,
        "timeout_s": args.timeout,
        "track": report,
        "sha256": {
            path.name: digest(path.read_bytes())
            for path in (
                HERE / "run.py",
                out / "fifo_tb.sv",
                out / "baseline.sv",
                out / "miter.sv",
                out / "project.json",
                out / "bundle/monitor.sv",
                out / "bundle/attached.sv",
                out / "bundle/closed.ww",
                out / "bundle/proof.json",
                out / "bundle/track.json",
            )
        },
        **compare(args, source.decode()),
        "tools": {k: versions[k] for k in tools},
    }
    (out / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
    print("Saved", out / "results.json")


if __name__ == "__main__":
    try:
        main()
    except (Error, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
