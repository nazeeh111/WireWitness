"""Compare fixed-pin register and single-word RAM reporters and replay the physical store."""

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
from integration.erasures.qualified import mapped_queue, word_induct
from integration.erasures.qualified.run import bench, cli, routes
from wirewitness import proof
from wirewitness.common import digest, execute, tool
from wirewitness.qualified_checks import questions
from wirewitness.qualified_rtl import QualifiedRTL
from wirewitness.spec import require
from wirewitness.validation import ice40


def exercise(wd):
    execute(
        [
            tool("iverilog"),
            "-g2012",
            "-s",
            "capture",
            "-o",
            "sim",
            "prim_filter.sv",
            "monitor.sv",
            "instrumented.sv",
            "../word_tb.sv",
        ],
        cwd=wd,
        timeout=240,
    )
    out = execute([tool("vvp"), "-n", "sim"], cwd=wd, timeout=900)
    rows = [s for s in out.splitlines() if s.startswith("PASS ")]
    require(len(rows) == 1, "Missing three-lane result")
    counts = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", rows[0])}
    require(
        counts
        == {
            "samples": 6434,
            "live": 5362,
            "hits": 2111,
            "unknown": 1089,
            "hidden_hits": 542,
            "resets": 8,
        },
        "Unexpected independent scoreboard counts",
    )
    vcd = (wd / "marked.vcd").read_bytes()
    data, n = re.subn(rb"\A\$date\s+.*?\s+\$end\s+", b"", vcd, count=1, flags=re.DOTALL)
    require(n == 1 and data.startswith(b"$version"), "Unexpected capture header")
    (wd / "marked.vcd").write_bytes(data)
    return {**counts, "vcd_sha256": digest(data)}


def qualification(out, curve, plan, key, ram, checker, times):
    extra = ["--delay-ram"] if ram else []
    start = time.monotonic()
    made = cli(out, "qualify", "--from-allocation", curve, "--plan", plan, *extra, "-o", key)
    times["compile_seconds"] = round(time.monotonic() - start, 4)
    start = time.monotonic()
    again = cli(out, "qualify", "--replay", key, "--no-eda")
    times["replay_seconds"] = round(time.monotonic() - start, 4)
    require(again == {**made, "eda": {}} and made["proof"] == "rattle", "Replay mismatch")
    info = json.loads((out / key / "proof.json").read_bytes())
    require(info["kernel_sha256"] == checker, "Checker changed")
    return {
        "sha256": {
            p.name: digest(p.read_bytes())
            for p in (out / key).iterdir()
            if p.suffix in (".ww", ".sv", ".ys") or p.name == "qualification.json"
        },
        "reporter_rows": [p["rows"] for p in info["questions"][-made["reporter_questions"] :]],
        **{
            k: made[k]
            for k in ("monitor", "pins", "fixed_probe_cost", "allocation_sha256", "questions", "eda")
        },
    }


def trial(out, key, source, wrapper, plan):
    wd = out / ("test-" + key)
    wd.mkdir()
    shutil.copyfile(out / "prim_filter.sv", wd / "prim_filter.sv")
    (wd / "monitor.sv").write_text(source)
    (wd / "instrumented.sv").write_text(wrapper)
    counts = bench(wd) if plan == 1 else exercise(wd)
    target = routes(source + wrapper)
    target["standalone"] = ice40(source, route=True, timeout=600)
    return wd, counts, target


def experiment(out, checker):
    start = time.monotonic()
    files = prepare(out)
    for name in ("bench.sv", "reference.sv", "word_tb.sv", "separate.sv"):
        shutil.copyfile(HERE / name, out / name)
        files[name] = digest((out / name).read_bytes())
    files.pop("invariant.sv")  # The old register proof is not used here.
    mapping = {"original": routes((out / "prim_filter.sv").read_text() + BASELINE, "baseline")}
    results, times = {}, {}
    for i, plan, ages, depth, width in [
        (1, "b96", [127, 31], 96, 2),
        (2, "b127", [0, 127, 31], 31, 8),
    ]:
        curve = f"e{i}"
        cli(
            out,
            "allocate",
            "--pipeline",
            "--delay",
            "127",
            "--history",
            "7",
            "--erasures",
            str(i),
            "-o",
            curve,
        )
        for ram in (False, True):
            key = curve + ("-word" if ram else "-register")
            t = times[key] = {}
            row = qualification(out, curve, plan, key, ram, checker, t)
            require(
                [p["age"] for p in row["pins"]] == ages and row["fixed_probe_cost"] == 5,
                "Physical plan changed",
            )
            source = (out / key / "monitor.sv").read_text()
            wrapper = (out / key / "instrumented.sv").read_text()
            wd, row["simulation"], mapping[key] = trial(out, key, source, wrapper, i)
            require(
                mapping[key]["ram"] == int(ram) and mapping[key]["standalone"]["ram"] == int(ram),
                "Unexpected mapped memory count",
            )
            if ram:
                old = results[curve + "-register"]
                require(
                    all(old[k] == row[k] for k in ("pins", "simulation", "allocation_sha256")),
                    "Different logical subjects or reported flags",
                )
                require(
                    row["monitor"]["depth"] == depth and row["monitor"]["word_bits"] == width,
                    "Changed RAM geometry",
                )
                now = time.monotonic()
                row["installed"] = word_induct.prove(wd, i, timeout=900)
                t["installation_seconds"] = round(time.monotonic() - now, 4)
                row["reversed"] = word_induct.prove(wd, i, corrupt=True, timeout=900)
                now = time.monotonic()
                row["store"] = mapped_queue.prove(source, depth, width, controls=True, timeout=900)
                t["store_with_controls_seconds"] = round(time.monotonic() - now, 4)
            print(key, mapping[key]["routes"][0], row["simulation"], flush=True)
            results[key] = row
        if i == 2:
            separate = (out / "separate.sv").read_text()
            _, control, mapping["separate"] = trial(out, "separate", separate, wrapper, i)
            require(
                control == row["simulation"] and mapping["separate"]["ram"] == 2,
                "Independent two-memory comparison changed",
            )
            results["separate"] = {"simulation": control, "wrapper": row["sha256"]["instrumented.sv"]}

    # Largest supported period, tested independently of the project importer.
    edge = QualifiedRTL((0,), 512, 0, 1, True)
    text = edge.rtl()
    cuts = questions(edge, text, 600)
    trees = proof.check(cuts, timeout=600)
    now = time.monotonic()
    results["512"] = {
        "closed_sha256": digest(proof.frame(cuts, trees)),
        "checks": edge.validate(edge.files(), 900),
        "rows": [len(c.rows) for c in cuts],
        "store": mapped_queue.prove(text, 512, 2, timeout=900),
    }
    times["max_period_seconds"] = round(time.monotonic() - now, 4)
    times["total_seconds"] = round(time.monotonic() - start, 4)
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    times["max_child_rss_kib"] = rss // 1024 if sys.platform == "darwin" else rss
    return {
        "input_sha256": files,
        "results": results,
        "resources": times,
        "mapping": mapping,
        "checker_sha256": checker,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="fresh evidence folder")
    p.add_argument("--compare", action="store_true", help="check all logical and post-map results")
    args = p.parse_args()
    folder = args.out.resolve()
    path = proof.executable()
    require(path is not None, "Install the native Rattle checker")
    checker = digest(path.read_bytes())
    result = experiment(folder, checker)
    require(checker == digest(path.read_bytes()), "Checker changed during the experiment")
    (folder / "results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    if args.compare:
        published = json.loads((HERE / "word.json").read_bytes())
        require(
            all(result[k] == published[k] for k in ("input_sha256", "results")),
            "Logical results, gate model, physical slot assignment or exported bytes changed",
        )
        print("Published checker", published["checker_sha256"], "local checker", checker)
        print("Matched all qualification, installation, simulation and mapped store checks")
