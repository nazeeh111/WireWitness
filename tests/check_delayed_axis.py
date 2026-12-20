"""Check strict and compact one-clock AXI observers with the same ready-only menu.

Both generated implementations and a hand-coded falling-edge detector face the
same original RTL and arbitrary binary controls. Only strict also has to match
an independent controller on impossible ready prefixes. Each generated plan
must pass native replay before the independent wrapper checks.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from wirewitness.common import digest, execute, tool
from wirewitness.engine import Project
from wirewitness.horizon import Horizon
from wirewitness.spec import load_project, require
from wirewitness.validation import ice40

AXI = ROOT / "integration/axis_scan"
TIME = 3600
PIN = "s_axis_tready"
REFERENCE = Path(__file__).with_name("ready_reference.sv").read_text()
RTL = ("monitor.sv", "attached.sv", "instrumented.sv")


def spills():
    """Independent queue model. Initial ready is low for one warm-up edge."""
    paths = {0: (1, 0)}
    for t in range(8):
        after = {}
        for n, (count, events) in paths.items():
            for put, take in product(range(2), repeat=2):
                arrival = bool(t and put and n < 2)
                spill = arrival and n == 1 and not take
                k = n + arrival - bool(n and take)
                more, hits = after.get(k, (0, 0))
                after[k] = (more + count, hits + events + spill * count)
        paths = after
    return sum(events for _, events in paths.values())


def generate(folder, project, compact, bundle):
    plan = Horizon(project, implement=1, compact=compact, timeout=TIME)
    plan.certify(timeout=TIME)
    report = plan.report()
    m = report["monitor"]
    require(
        m
        and m["delay"] == 1
        and m["kind"] == ("window" if compact else "support")
        and m["valid"] == ("warm" if compact else "warm_and_possible")
        and m["pins"] == [{"index": 0, "net": PIN, "oldest": int(compact)}],
        "Unexpected monitor, fallback or history",
    )
    band = report["bands"][m["band"]]
    p = plan.plant
    chosen, letters = p.project(p.mask(band["selected"]))
    require(
        band["selected"] == []
        and band["cost"] == 0
        and [p.w.all_taps[i].label for i in chosen] == [PIN]
        and set(letters) == {0, 1},
        "Expected only the free ready pin",
    )
    files = plan.hardware()
    for name in RTL:
        data = files[name].encode()
        if bundle:
            require((bundle / name).read_bytes() == data, f"Different {name} in {bundle}")
        (folder / name).write_bytes(data)
    plan.validate(TIME)
    evidence = folder / "evidence"
    plan.save(evidence)
    review = Horizon.replay(project, evidence, timeout=TIME, eda=False)
    require(review.hardware() == files, "Hardware changed during replay")
    return {
        "questions": len(plan.problems),
        "sha256": {name: digest(files[name].encode()) for name in RTL},
        "stats": m,
        "validation": plan.eda,
        "mapping": ice40(files["monitor.sv"], timeout=TIME),
    }


def simulate(folder):
    execute(
        [
            tool("iverilog"),
            "-g2012",
            "-DSIMULATE",
            "-s",
            "axis_delay_tb",
            "-o",
            "test",
            "axis_register.v",
            "monitor.sv",
            "attached.sv",
            "instrumented.sv",
            "delay.sv",
        ],
        cwd=folder,
        timeout=TIME,
    )
    log = execute([tool("vvp"), "test"], cwd=folder, timeout=TIME)
    (folder / "icarus.log").write_text(log)
    expected = spills()
    require(
        f"PASS trajectories=65536 targets=524288 events={expected}" in log.splitlines(),
        "Incomplete comparison of AXI histories",
    )
    return {"trajectories": 65536, "targets": 524288, "events": expected}


def legal_stream(folder, variants, original):
    files = "axis_register.v attached.sv instrumented.sv delay.sv"
    inputs = {"clk": 1, "s": 1, "d": 1, "reset": 1, "payload": 54}
    return prove(folder, variants, original, "delayed_axis", files, inputs)


def attached(folder, compact):
    normal = (folder / "monitor.sv").read_text()
    updates = "past_0 <= probe[0];" if compact else "else ww_memory <="
    held = "if (probe[0]) past_0 <= probe[0];" if compact else "else if (probe[0]) ww_memory <="
    variants = {
        "correct": normal,
        "disabled": re.sub("assign alarm = [^;]+;", "assign alarm = 1'b0;", normal),
        "warm": re.sub("assign valid = [^;]+;", "assign valid = !clear;", normal),
        "sticky": re.sub("if \\(alarm\\) sticky <= [^;]+;", "if (alarm) sticky <= 0;", normal),
        "held": normal.replace(updates, held),
    }
    return legal_stream(folder, variants, "correct")


def falling_edge(folder):
    # Substitute just this module in the very same two compact wrappers.
    fall = REFERENCE[REFERENCE.index("module ww_fall") :].replace("ww_fall", "ww_monitor")
    variants = {"fall": fall, "no_history": fall.replace("previous && !probe", "!probe")}
    return {
        "pdr": legal_stream(folder, variants, "fall"),
        "mapping": ice40(fall, timeout=TIME),
    }


def all_words(folder):
    # Compare the monitor even on impossible ready sequences. The
    # legal-stream miter alone cannot detect a bad response to those.
    text = REFERENCE
    variants = {
        "strict": text,
        "early": text.replace("ONE: phase<=ready ? TWO : LOST;", "ONE: phase<=ready ? HIGH : LOST;"),
        "ignore": text.replace("START: phase<=ready ? LOST : ONE;", "START: phase<=ONE;"),
    }
    result = prove(
        folder, variants, "strict", "all_words", "monitor.sv", {"clk": 1, "rst": 1, "probe": 1}
    )
    hand = text.split("module all_words")[0]
    binary = hand.replace("reg [2:0] phase;", '(* fsm_encoding = "none" *) reg [2:0] phase;')
    require(hand != binary, "Missing binary encoding control")
    result["hand"] = ice40(hand, top="ww_hand", timeout=TIME)
    result["hand_binary"] = ice40(binary, top="ww_hand", timeout=TIME)
    return result


def prove(folder, variants, original, top, files, inputs):
    faults = {}
    for name, source in variants.items():
        require(name == original or source != variants[original], f"Missing mutation {name}")
        (folder / f"{name}.sv").write_text(source)
        script = (
            f"read_verilog -sv -defer -noautowire {files} {name}.sv; "
            f"hierarchy -check -top {top}; proc; flatten; opt; memory_map; opt; "
            "techmap; opt; dffunmap; aigmap; setundef -anyseq; opt_clean; check -assert; "
            f"write_aiger -zinit -map {name}.map {name}.aig"
        )
        execute([tool("yosys"), "-q", "-p", script], cwd=folder, timeout=TIME)
        lines = (folder / f"{name}.map").read_text().splitlines()
        for key, ports in (("input", inputs), ("output", {"mismatch": 1})):
            expected = {(name, i) for name, width in ports.items() for i in range(width)}
            rows = [x.split() for x in lines if x.startswith(key + " ")]
            require(
                {(row[3], int(row[2])) for row in rows} == expected
                and len({row[1] for row in rows}) == len(expected),
                "Unexpected AIG ports",
            )
        log = execute(
            [tool("yosys-abc"), "-s", "-c", f"read_aiger {name}.aig; lcorr; dc2; pdr"],
            cwd=folder,
            timeout=TIME,
        )
        (folder / f"{name}.log").write_text(log)
        if name == original:
            require("Property proved." in log, "ABC did not establish the wrapper property")
        else:
            match = re.search(r"asserted in frame (\d+)", log)
            require(match, f"ABC did not detect {name}")
            faults[name] = int(match[1])
    return {"proved": True, "faults": faults}


def check(folder, args):
    config, sources = load_project(AXI / "project.json")
    menu = [k for k in config["observed"] if k != PIN]
    config.update(observed=[PIN], candidates=[{"name": k, "signals": [k], "cost": 1} for k in menu])
    project = Project(config, sources, seconds=TIME)
    result = {}
    for compact, label in enumerate(("strict", "compact")):
        path = folder / label
        path.mkdir()
        (path / "axis_register.v").write_text(sources["axis_register.v"])
        (path / "delay.sv").write_bytes(Path(__file__).with_name("delayed_axis.sv").read_bytes())
        case = generate(path, project, bool(compact), args.bundle[compact] if args.bundle else None)
        case["legal_stream"] = attached(path, compact)
        if compact:
            case["hand_legal_only"] = falling_edge(path)
        else:
            case["all_words"] = all_words(path)
        case["simulation"] = None if args.skip_exhaustive else simulate(path)
        result[label] = case
    text = json.dumps(result, indent=2, sort_keys=True)
    (folder / "results.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle",
        type=Path,
        nargs=2,
        metavar=("STRICT", "COMPACT"),
        help="compare the regenerated monitor and both wrappers byte for byte",
    )
    parser.add_argument(
        "--skip-exhaustive", action="store_true", help="omit the two long Icarus sweeps"
    )
    parser.add_argument("--keep", type=Path, help="retain the circuits and logs in a fresh directory")
    args = parser.parse_args()
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=False)
        check(args.keep.resolve(), args)
    else:
        with tempfile.TemporaryDirectory(prefix="ww-delay-") as temp:
            check(Path(temp), args)
