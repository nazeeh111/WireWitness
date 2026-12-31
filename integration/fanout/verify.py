"""Replay two devices on the same stimulus, compare hardware and route the recovered monitors."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from study import HERE, ROOT, stage

# The width-converter study defines the paired seeds, placement checks
# and the normalized mapped-graph digest used for both comparisons.
sys.path.insert(0, str(ROOT / "integration/width_trial"))
from route import place, run

from wirewitness.spec import require

SOURCES = "axisbroadcast.v skidbuffer.v sfifo.v fanout_test.sv"
WW = (sys.executable, "-B", ROOT / "ww")


def compile_rtl(work, top, monitor, bench):
    run(
        work,
        "iverilog",
        "-g2012",
        "-s",
        top,
        "-o",
        "test.vvp",
        "trial/instrumented.sv",
        monitor,
        bench,
    )


def route(work, name):
    installed = name != "original"
    top = "fanout_instrumented" if installed else "fanout_test"
    files = f"trial/instrumented.sv {name}/recovered.sv check.sv" if installed else SOURCES
    script = (
        f"read_verilog -sv -defer {files}\n"
        f"hierarchy -check -top {top}\n"
        f"synth_ice40 -top {top} -json net.json\n"
    )
    (work / "map.ys").write_text(script)
    run(work, "yosys", "-Q", "-s", "map.ys")
    return place(work, top, script, 11 if installed else 8, name)


def preservation(work, name, extra, *, reject=False):
    """Cover twelve sampled steps after an initial shared synchronous reset."""
    mode = "-falsify" if reject else "-verify"
    source = (
        f"read_verilog -sv -defer {SOURCES} trial/instrumented.sv {name}/recovered.sv check.sv\n"
        f"hierarchy -check -top preservation -chparam EXTRA_HIT {int(extra)}\n"
        "prep -flatten -top preservation\nmemory_map\nopt_clean\n"
        f"sat {mode} -seq 13 -set-def-inputs -set-at 1 rst 1 "
        "-prove-skip 1 -prove agrees 1\n"
    )
    (work / "check.ys").write_text(source)
    output = run(work, "yosys", "-Q", "-s", "check.ys")
    require(("FAIL!" if reject else "SUCCESS!") in output, "Missing SAT verdict")


def learn(work, name, monitor, expected):
    compile_rtl(work, "ww_trial", monitor, "capture/experiment.sv")
    require(
        "EXPERIMENT MATCH steps=54 reads=1" in run(work, "vvp", "test.vvp", "+waves"),
        "Trial response changed",
    )
    wave = f"{name}.vcd"
    (work / "trial.vcd").rename(work / wave)
    cli = (*WW, "trial-diagnose", "project.json", "trial", wave, "--timeout", "300", "--json")
    first = json.loads(run(work, *cli, "-o", name + "-plan"))
    p = first["recovery"]
    require(
        first["matching_tables"] == "49152"
        and p["direct_readings"] == 12
        and p["clocks"] == 25
        and p["clock_lower"] == 20
        and not p["clock_optimal"],
        "Unexpected single-site result",
    )
    bench = name + "-plan/readback.sv"
    compile_rtl(work, "ww_readback", monitor, bench)
    output = run(work, "vvp", "test.vvp")
    answers = name + ".txt"
    (work / answers).write_text(output)
    with_answers = (*cli, "--readback", answers)
    learned = json.loads(run(work, *with_answers, "-o", name))
    require(
        learned["alarm_words"] == expected
        and learned["proof"] == "rattle"
        and learned == json.loads(run(work, *with_answers, "--replay", name)),
        "Wrong recovered monitor",
    )
    restored = f"{name}/recovered.sv"
    compile_rtl(work, "ww_readback", restored, bench)
    require(run(work, "vvp", "test.vvp") == output, "Learned monitor disagrees")
    preservation(work, name, 7 in expected)
    if 7 in expected:
        preservation(work, name, False, reject=True)
    return {
        "alarm_words": learned["alarm_words"],
        "sticky_at_39": first["observations"][0]["value"],
        "followup_clocks": p["clocks"],
        "remaining_tables": int(first["matching_tables"]),
        "post_reset_steps": 12,
        "recovered_sha256": hashlib.sha256((work / restored).read_bytes()).hexdigest(),
        "hardware": route(work, name),
    }


def evaluate(work):
    stage(work)
    (work / "check.sv").write_bytes((HERE / "check.sv").read_bytes())
    args = (*WW, "trial", "project.json", "--timeout", "300", "--json")
    trial = json.loads(
        run(
            work,
            *args,
            "--keep-pins",
            "--drive-limit",
            "0",
            "--experiment",
            "capture",
            "--only",
            "sticky@39",
            "-o",
            "trial",
        )
    )
    require(
        trial["proof"] == "rattle"
        and trial["eda"]["trial_readings"]
        and trial["pins_lsb"] == ["ready0", "ready1", "valid0", "valid1"]
        and trial["clocks"] == 54
        and trial["states"] == 30
        and trial == json.loads(run(work, *args, "--replay", "trial")),
        "Unexpected trial",
    )
    return {
        "original": route(work, "original"),
        "reference": learn(work, "reference", "trial/monitor.sv", [13]),
        "fault": learn(work, "fault", "capture/fault.sv", [7, 13]),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", type=Path, help="retain the generated hardware and tool reports in a fresh directory"
    )
    args = parser.parse_args()
    if args.out:
        result = evaluate(args.out.absolute())
    else:
        with TemporaryDirectory(prefix="ww broadcaster ") as tmp:
            result = evaluate(Path(tmp) / "measured")
    print(json.dumps(result, indent=2, sort_keys=True))
