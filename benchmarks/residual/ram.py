#!/usr/bin/env python3
"""Check the compiler's synchronous delay RAM on the same AXI fixture as the hand ring."""

from __future__ import annotations

import argparse
import copy
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import mapped
import mapped_ring
import pulse_hand as hand
from pulse import SUBJECTS, observer, queue, read, require, run, save, sha

HERE = Path(__file__).resolve().parent
DELAYS = (3, 4, 10, 64, 128)
LONG = (64, 128)


def examine(folder, d, wd):
    """Route the same standalone JSON that the mapped induction consumes."""
    hand.fixture(wd, folder / "attached.sv")
    for name in ("monitor.sv", "instrumented.sv"):
        shutil.copyfile(folder / name, wd / name)
    observer.run(wd, "verilator", "--lint-only", "--top-module", "ww_monitor", "monitor.sv")
    modes = {
        "attached": [observer.DUT, "monitor.sv", "attached.sv"],
        "independent_clear": ["-DRESTART", observer.DUT, "monitor.sv"],
        "flattened": ["-DFLAT", observer.DUT, "monitor.sv", "instrumented.sv"],
    }
    result = {"simulation": {}, "pdr": {}}
    for label, inputs in modes.items():
        totals, _ = observer.simulate(wd, d, inputs)
        result["simulation"][label] = totals
        if d <= 4:
            result["pdr"][label] = observer.prove(wd, d, inputs)
    (wd / "cells_sim.v").write_bytes(mapped.cell_models())
    if d in LONG:
        result["standalone"] = hand.measure(wd, "standalone", d)
    else:
        observer.run(
            wd,
            "yosys",
            "-q",
            "-p",
            "read_verilog -sv -noautowire monitor.sv; synth_ice40 -top ww_monitor -json ice.json",
        )
    gate = read(wd / "ice.json")["modules"]["ww_monitor"]
    result["translated"] = mapped_ring.verify(
        wd, gate, (folder / "step.sv").read_text(), controls=True
    )
    if d in LONG:
        result["attached"] = hand.measure(wd, "attached", d)
    return result


def measure(base, folder, d):
    a, build = run(
        ["--from-horizon", base, "--implement", str(d), "--delay-ram", "--synth", "-o", folder]
    )
    b, replay = run(["--replay", folder])
    require(a == read(folder / "report.json") and b == {**a, "mapping": None}, "Changed RAM report")
    require(a["proof"] == "rattle" and a["binding"]["project"] == queue.PROJECT, "Wrong proof subject")
    answers = read(folder / "proof.json")
    x, y = [(f / "closed.ww").read_bytes().splitlines()[1:] for f in (base, folder)]
    require(y[:-2] == x[: len(y) - 2], "Expected an unchanged native frontier")
    with TemporaryDirectory() as tmp:
        tests = examine(folder, d, Path(tmp))
    return {
        "delay": d,
        "sha256": {n: sha(folder / n) for n in (*SUBJECTS, "instrumented.sv")},
        "monitor": a["monitor"],
        "mapping": a["mapping"],
        "eda": a["eda"],
        "checker_sha256": answers["kernel_sha256"],
        "obligations": len(answers["questions"]),
        "ram_checks": [
            {k: r[k] for k in ("label", "gates", "free", "sha256")} for r in answers["questions"][-2:]
        ],
        "compile": build,
        "replay": replay,
        **tests,
    }


def validate(result, delays):
    ref = read(HERE / "hand-linux.json")
    require(
        result["protocol_pdr"] == "proved"
        and result["baseline"] == sha(HERE / "hand-linux.json")
        and result["checker"] == sha(HERE / "mapped_ring.py"),
        "Changed RAM comparison inputs",
    )
    require(set(result["cases"]) == {str(d) for d in delays}, "Wrong RAM cases")
    for d in delays:
        name = str(d)
        r = result["cases"][name]
        m, translated, sims = r["monitor"], r["translated"], r["simulation"]
        require(
            r["delay"] == m["delay"] == d
            and m["kind"] == "ram"
            and m["previous_samples"] == 0
            and m["ram_bits"] == translated["slots"] == 1 << (d - 1).bit_length()
            and m["address_bits"] == r["ram_checks"][1]["free"] == (d - 1).bit_length()
            and [x["net"] for x in m["pins"]] == queue.PINS
            and m["candidate"] == [6, 7]
            and m["confirm_zero"] == []
            and m["confirm_one"] == [0]
            and r["sha256"]["attached.sv"] == queue.ATTACHED
            and r["eda"]["ring_relation"] == "inductive_resolver_queue"
            and r["eda"]["dut_preservation"]["dut_output_bits"] == 74
            and r["mapping"]["ram"] == 1
            and translated["after_sampled_clear"] == "inductive"
            and translated["source_step_sha256"] == r["sha256"]["step.sv"]
            and translated["detected_faults"] == ["RADDR", "WDATA"],
            f"Failed hardware contract at D{d}",
        )
        require(
            set(sims) == {"attached", "flattened", "independent_clear"}
            and sims["attached"] == sims["flattened"]
            and all(row["alarms"] >= d and row["cancelled"] > 0 for row in sims.values()),
            f"Missing simulation coverage D{d}",
        )
        if d <= 4:
            require(r["pdr"] == dict.fromkeys(sims, "proved"), f"Missing direct proof D{d}")
        if d in LONG:
            require(r["standalone"]["cells"] == r["mapping"]["cells"], "Different standalone map")
            for scope, mode in (("standalone", "independent_clear"), ("attached", "attached")):
                t = r[scope]
                prior = ref["profiles"][f"d{d}ring"][scope]
                require(
                    t["ram"] == 1
                    and all(v["ram"] == 1 for v in t["routes"])
                    and [v["seed"] for v in t["routes"]] == list(hand.SEEDS)
                    and t["mapped_simulation"] == sims[mode] == prior["mapped_simulation"],
                    f"Different {scope} comparison D{d}",
                )


def stable(record):
    result = copy.deepcopy(record)
    for name in ("compile", "replay", "checker_sha256"):
        result.pop(name)
    for scope in ("standalone", "attached"):
        if scope in result:
            for seed in result[scope]["routes"]:
                seed.pop("mhz")
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="fresh directory for the exports and receipts")
    mode.add_argument(
        "--audit", action="store_true", help="check published evidence without running EDA"
    )
    mode.add_argument("--compare", type=Path, help="compare a completed run against published results")
    cli.add_argument("--base", type=Path, default=Path("build/legal-data/axil_d4-legal"))
    cli.add_argument("--quick", action="store_true", help="only D4 and D128")
    args = cli.parse_args()
    delays = (4, 128) if args.quick else DELAYS
    if args.out:
        require(args.base.is_dir(), "Run make access-study first")
        args.out.mkdir(parents=True)
        result = {
            "protocol_pdr": queue.protocol(),
            "baseline": sha(HERE / "hand-linux.json"),
            "checker": sha(HERE / "mapped_ring.py"),
            "cases": {},
        }
        for d in delays:
            print(f"Compiling and checking RAM delay {d}", flush=True)
            result["cases"][str(d)] = measure(args.base, args.out / f"d{d}", d)
            save(args.out / "results.json", result)
        validate(result, delays)
    else:
        expected = read(HERE / "ram-results.json")
        validate(expected, DELAYS)
        require(
            all(
                v["checker_sha256"] == expected["tools"]["checker_sha256"]
                for v in expected["cases"].values()
            ),
            "Changed native checker",
        )
        if args.compare:
            actual = read(args.compare / "results.json")
            validate(actual, delays)
            for name, case in actual["cases"].items():
                require(stable(case) == stable(expected["cases"][name]), f"Changed RAM case D{name}")
    print("Checked RAM source, address schedules, physical mappings and simulated controllers.")


if __name__ == "__main__":
    main()
