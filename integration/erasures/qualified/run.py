"""Test and map qualified b96 installations at all five packing sizes."""

from __future__ import annotations

import argparse
import json
import re
import resource
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from integration.erasures.deep.run import BASELINE, prepare
from wirewitness.common import digest, execute, tool
from wirewitness.proof import executable
from wirewitness.spec import require
from wirewitness.validation import ice40

EXPECTED = {
    "samples": 4614,
    "live": 3542,
    "known": 2508,
    "hits": 1286,
    "unknown": 1034,
    "hidden_hits": 514,
    "moving_unknown": 256,
    "resets": 8,
}
SEEDS = (1, 7, 23)


def cli(wd, command, *args):
    return json.loads(
        execute(
            [
                sys.executable,
                "-B",
                ROOT / "ww",
                command,
                "project.json",
                *args,
                "--timeout",
                "600",
                "--json",
            ],
            cwd=wd,
            timeout=2400,
        )
    )


def bench(wd):
    execute(
        [
            tool("iverilog"),
            "-g2012",
            "-s",
            "ww_qualified_bench",
            "-o",
            "sim",
            "../prim_filter.sv",
            "monitor.sv",
            "instrumented.sv",
            "../reference.sv",
            "../bench.sv",
        ],
        cwd=wd,
        timeout=180,
    )
    out = execute([tool("vvp"), "-n", "sim"], cwd=wd, timeout=300)
    lines = [s for s in out.splitlines() if s.startswith("PASS ")]
    require(len(lines) == 1, "Missing installation comparison")
    counts = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", lines[0])}
    require(counts == EXPECTED, "Installation disagrees with the independent input scoreboard")
    return counts


def induct(wd, block, *, corrupt=False):
    for name in ("invariant.sv", "prim_filter.sv"):
        shutil.copyfile(wd.parent / name, wd / name)
    script = (HERE / "induct.ys").read_text().replace("BLOCK=1", f"BLOCK={block}")
    name = "installation"
    if corrupt:
        text = (wd / "instrumented.sv").read_text()
        require(text.count(".present(ww_present)") == 1, "Expected exactly one presence bus")
        text = text.replace(".present(ww_present)", ".present({ww_present[0],ww_present[1]})")
        name = "reversed"
        (wd / "reversed.sv").write_text(text)
        script = script.replace("instrumented.sv", "reversed.sv").split("sat -verify")[0]
        script += "sat -falsify -seq 3 -set clear 0 -set-at 2 present 1 -prove ok 1\n"
    (wd / f"{name}.ys").write_text(script)
    out = execute([tool("yosys"), "-s", f"{name}.ys"], cwd=wd, timeout=600, log=wd / f"{name}.log")
    if corrupt:
        require("SAT proof finished - model found: FAIL!" in out, "Reversed mask went unnoticed")
    else:
        require(
            "Base case for induction length 1 proven." in out
            and "Induction step proven: SUCCESS!" in out,
            "Installed invariant was not established",
        )
    return {"script": digest(script.encode()), "result": "counterexample" if corrupt else "inductive"}


def routes(text, top="ww_instrumented"):
    # Repeat synthesis so an inconsistent baseline cannot be hidden by averaging.
    stats = None
    runs = []
    for seed in SEEDS:
        row = ice40(text, top=top, route=True, seed=seed, timeout=600)
        runs.append(row.pop("route"))
        require(stats is None or stats == row, "Netlist statistics changed between seeds")
        stats = row
    return {**stats, "routes": runs}


def experiment(out, checker):
    start = time.monotonic()
    inputs = prepare(out)
    for name in ("invariant.sv", "bench.sv", "reference.sv"):
        shutil.copyfile(HERE / name, out / name)
        inputs[name] = digest((out / name).read_bytes())
    bounded = cli(
        out,
        "allocate",
        "--pipeline",
        "--delay",
        "127",
        "--history",
        "7",
        "--erasures",
        "1",
        "-o",
        "curve",
    )
    require(
        bounded["proof"] == "rattle" and bounded["points"][0]["name"] == "b96",
        "Expected the checked b96 allocation",
    )
    short = (out / "curve/b96-monitor.sv").read_text()
    fixed = (out / "curve/b96-instrumented.sv").read_text()
    hand = (out / "reference.sv").read_text()
    installs = {
        "original": routes((out / "prim_filter.sv").read_text() + BASELINE, "baseline"),
        "bounded": routes(short + fixed),
    }
    standalone = {
        "bounded": ice40(short, route=True),
        "hand": ice40(hand, top="ww_reference", route=True),
    }
    runs, resources = {}, {}
    for block in range(1, 6):
        label = f"q{block}"
        work = out / label
        t = time.monotonic()
        report = cli(
            out,
            "qualify",
            "--from-allocation",
            "curve",
            "--plan",
            "b96",
            "--block",
            str(block),
            "-o",
            label,
        )
        resources[label] = {"build_seconds": round(time.monotonic() - t, 4)}
        require(
            report["proof"] == "rattle"
            and report["eda"]["yosys_step_checks"] == 2
            and report["fixed_probe_cost"] == 5
            and report["first_due"] == 134
            and [p["age"] for p in report["pins"]] == [127, 31]
            and report["monitor"]["data_bits"] == (192, 192, 160, 168, 154)[block - 1]
            and report["monitor"]["data_codes"] == 3**96
            and report["monitor"]["data_bit_floor"] == 153,
            "Unexpected qualification contract",
        )
        proof = json.loads((work / "proof.json").read_bytes())
        require(proof["kernel_sha256"] == checker, "Build checker changed")
        t = time.monotonic()
        require(
            cli(out, "qualify", "--replay", label, "--no-eda") == {**report, "eda": {}},
            "Reconstructed installation changed",
        )
        resources[label]["replay_seconds"] = round(time.monotonic() - t, 4)
        files = {
            k.name: digest(k.read_bytes())
            for k in work.iterdir()
            if k.suffix in (".sv", ".ys", ".ww") or k.name == "qualification.json"
        }
        cases = proof["questions"][-report["reporter_questions"] :]
        runs[label] = {
            "monitor": report["monitor"],
            "pins": report["pins"],
            "allocation": report["allocation_sha256"],
            "checks": report["eda"],
            "questions": report["questions"],
            "reporter_cuts": [
                {"label": q["label"], "rows": q["rows"], "gates": q["gates"]} for q in cases
            ],
            "sha256": files,
        }
        # Use only a working copy for the independent EDA jobs. A replayable
        # qualification has an exact manifest and cannot contain extra outputs.
        wd = out / f"test-{block}"
        wd.mkdir()
        for name in ("monitor.sv", "instrumented.sv"):
            shutil.copyfile(work / name, wd / name)
        runs[label]["simulation"] = bench(wd)
        t = time.monotonic()
        runs[label]["installed"] = induct(wd, block)
        resources[label]["induction_seconds"] = round(time.monotonic() - t, 4)
        monitor = (work / "monitor.sv").read_text()
        wrapper = (work / "instrumented.sv").read_text()
        if block == 1:
            negative = induct(wd, block, corrupt=True)
            require(wrapper.count("ww_monitor observer") == 1, "Unexpected installation shape")
            installs["hand"] = routes(
                hand + wrapper.replace("ww_monitor observer", "ww_reference observer")
            )
        standalone[label] = ice40(monitor, route=True, timeout=600)
        installs[label] = routes(monitor + wrapper)
        print(label, report["monitor"]["data_bits"], installs[label]["routes"][0], flush=True)
    used = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    resources.update(
        seconds=round(time.monotonic() - start, 4),
        max_child_rss_kib=used // 1024 if sys.platform == "darwin" else used,
    )
    return {
        "input_sha256": inputs,
        "results": runs,
        "reversed_flags": negative,
        "resources": resources,
        "standalone": standalone,
        "installations": installs,
        "checker_sha256": checker,
    }


def logical(result):
    return {k: result[k] for k in ("input_sha256", "results", "reversed_flags")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new working directory")
    parser.add_argument(
        "--compare", action="store_true", help="require identical logical results and jobs"
    )
    args = parser.parse_args()
    target = args.out.resolve()
    path = executable()
    require(path is not None, "Install the native Rattle checker first")
    checker = digest(path.read_bytes())
    results = experiment(target, checker)
    require(checker == digest(path.read_bytes()), "Checker changed during the study")
    (target / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
    if args.compare:
        original = json.loads((HERE / "results.json").read_bytes())
        require(
            logical(original) == logical(results), "Changed logical results, proof frames or hardware"
        )
        print("Published checker", original["checker_sha256"], "local checker", checker)
        print("All logical results and hardware hashes matched")
