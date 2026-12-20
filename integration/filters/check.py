#!/usr/bin/env python3
"""Compare both OpenTitan filters and the generated hardware with an independent oracle."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

from filter_ref import HERE, PINS, bit, check, compile_bench, generate, run, sha, stable, sweep

ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
from wirewitness import proof
from wirewitness.capture import options
from wirewitness.common import Error
from wirewitness.engine import Project
from wirewitness.scan import Scan
from wirewitness.spec import load_project
from wirewitness.tracking import Tracker

SCOPE = "filter_tb.probe"
TIME = 600


def machine(table):
    """A bijection to the eight reachable (level, run length) reference states."""
    rows = [{x: (alarm, dst) for x, alarm, dst in row} for row in table]
    check(len(rows) == 8 and all(set(r) == {0, 1} for r in rows), "Wrong memory or input alphabet")
    lookup = {}
    for b in (0, 1):
        for age in range(4):
            state = 0
            for x in [1] * (4 * b) + [1 - b] * age:
                state = rows[state][x][1]
            lookup[b, age] = state
    check(set(lookup.values()) == set(range(8)), "Not all eight states reached")
    for (b, age), state in lookup.items():
        for x in (0, 1):
            length = 0 if b == x else age + 1
            target = (x, 0) if length == 4 else (b, length)
            check(
                rows[state][x] == (int(b == 0 and length == 4), lookup[target]),
                "Bad detector transition",
            )


def check_paths(scan, oracle):
    """Both reported paths must realize a possible history of the independent filter."""
    detail = scan.record["detail"]
    if oracle["single_reads"] is None:
        check(detail is None, "Unexpected path pair")
        return
    target = oracle["target"]
    stop = oracle["timeline"][target][4] or len(oracle["timeline"])
    check(detail is not None and detail["end"] == stop, "Wrong ambiguous prefix")
    for event, key in enumerate(("clear", "failure")):
        moves = [scan.plant.moves[k] for k in detail[key]]
        check(len(moves) == stop and moves[target][2] == event, "Wrong witness target or length")
        x = sum(((w >> 1) & 1) << (7 - t) for t, (_, w, _, _, _) in enumerate(moves))
        e = sum((w & 1) << (7 - t) for t, (_, w, _, _, _) in enumerate(moves))
        visible, rises = stable(x, e, 4)
        for t, (_, w, b, _, _) in enumerate(moves):
            mask, value = (int(k, 16) for k in oracle["timeline"][t][-2:])
            check(
                w & mask == value and w >> 2 == bit(visible, t) and b == bit(rises, t),
                f"Illegal {key} path at {t}",
            )


def compare(scan, oracle):
    r = scan.report()
    check(
        r["signals"] == list(PINS.values()) and r["first_conflict"] == oracle["first_conflict"],
        "Probe or conflict mismatch",
    )
    rows = list(csv.reader(io.StringIO(scan.timeline().decode())))
    expected = [["" if v is None else str(v) for v in row] for row in oracle["timeline"]]
    check(rows[1:] == expected, "Mismatch with Icarus trajectory enumeration")
    check_paths(scan, oracle)
    f = r["focus"]
    check(f["sample"] == oracle["target"], "Wrong target sample")
    wanted = oracle["single_reads"]
    names = {v: k for k, v in PINS.items()}
    got = {names[t["signal"]] + str(t["sample"]): t["failure_if"] for t in f["nearest"]}
    if wanted is None:
        check(not got and f["single_reads"] is None, "Unexpected recommendation")
    else:
        check(
            got == wanted and len(got) == len(f["nearest"]) == f["single_reads"],
            "Incorrect reading advice",
        )


def assess(mode, expected, out, native, pdr=False):
    root = out / mode
    root.mkdir()
    cfg = HERE / (mode + ".json")
    p = Project(*load_project(cfg), seconds=TIME)
    plan = Tracker(p, timeout=TIME)
    if native:
        plan.certify(timeout=TIME)
    plan.validate(timeout=TIME)
    plan.synth(False, TIME)
    report = plan.report()
    check(
        report["cost"] == 0 and [v["net"] for v in report["pins"]] == ["filter_i"], "Wrong pin choice"
    )
    check(
        not report["lookback"]["finite"] and report["memory"]["minimal_for_pins"],
        "Wrong observer bound",
    )
    machine(plan.record["machine"]["table"])
    monitor = plan.hardware()["monitor.sv"].encode()
    if native:
        plan.save(root / "track")
        replayed = Tracker.replay(p, root / "track", timeout=TIME)
        check(replayed.record == plan.record, "Changed monitor on replay")
    (root / "observer.sv").write_bytes(monitor)
    result = {
        "project_sha256": sha(cfg.read_bytes()),
        "monitor_sha256": sha(monitor),
        "control_states": report["control"]["reachable_states"],
        "moves": len(plan.plant.moves),
        "states": report["memory"]["states"],
        "cost": report["cost"],
        "validation": report["eda"],
        "mapping": report["mapping"],
        "proof": report["proof"],
        "questions": report["questions"],
        "cases": {},
    }
    if native:
        result["closed_sha256"] = plan.trees.transcript_hash
    # Hold the proved memory table and pin choice fixed. Change only
    # the reset implementation and check both generated wrappers.
    pulse = Tracker(p, record=plan.record | {"async_clear": True}, timeout=TIME)
    if native:
        pulse.certify(trees=plan.trees, timeout=TIME)
        check(
            pulse.trees.transcript_hash == plan.trees.transcript_hash,
            "The sampled monitor proof changed with reset sensitivity",
        )
    pulse.validate(timeout=TIME)
    pulse.synth(False, TIME)
    if native:
        pulse.save(root / "async-track")
        checked = Tracker.replay(p, root / "async-track", timeout=TIME)
        check(checked.record == pulse.record, "Asynchronous clear changed on replay")
    hardware = pulse.hardware()
    (root / "async.sv").write_text(hardware["monitor.sv"])
    result["async_clear"] = {
        "monitor_sha256": sha(hardware["monitor.sv"].encode()),
        "mapping": pulse.mapping,
        "validation": pulse.eda,
        "proof": pulse.report()["proof"],
    }
    if pdr:
        from prove import prove

        result["pdr"] = prove(root / "pdr", mode, plan.hardware())
        result["async_clear"]["pdr"] = prove(root / "async-pdr", mode, hardware)
    settings = options(
        p.spec,
        SCOPE,
        skip=1,
        reset=SCOPE + ".rst_ni",
        mapping={v: SCOPE + "." + v for v in PINS.values()},
    )
    glitch = (out / "oracle/glitch.vcd").read_bytes()
    try:
        Scan(p, glitch, settings, anchor="reset", target=3, timeout=TIME)
    except Error as e:
        check("Asynchronous reset" in str(e), "Unexpected reset diagnostic")
    else:
        raise ValueError("Reset pulse between edges was ignored")
    for name, oracle in expected["cases"].items():
        data = (out / "oracle" / (oracle.get("capture", name) + ".vcd")).read_bytes()
        check(sha(data) == oracle["vcd_sha256"], "Changed capture")
        pins = {PINS[k]: SCOPE + "." + PINS[k] for k in oracle.get("probes", PINS)}
        selected = {**settings, "map": pins}
        args = {"anchor": "reset", "target": oracle["target"], "timeout": TIME}
        scan = Scan(p, data, selected, track=root / "track" if native else None, **args)
        if native:
            scan.certify(timeout=TIME)
            scan.save(root / name)
            replayed = Scan.replay(p, data, selected, root / name, **args)
            check(replayed.report() == scan.report(), "Changed scan on replay")
        compare(scan, oracle)
        r = scan.report()
        check(r["proof"] == report["proof"], "Checker mismatch")
        result["cases"][name] = {"questions": r["questions"], "timeline_sha256": sha(scan.timeline())}
        if native:
            result["cases"][name]["closed_sha256"] = scan.trees.transcript_hash
        print(mode, name, r["focus"]["verdict"], r["focus"]["decided_at"], r["proof"], flush=True)
    return result


def reset_control(wd, monitor):
    """Exercise both kinds of monitor with a pulse wholly between rising edges."""
    run(
        wd,
        "iverilog",
        "-g2012",
        "-s",
        "reset_tb",
        "-o",
        "reset",
        HERE / "prim_filter.sv",
        HERE / "prim_filter_ctr.sv",
        HERE / "reset_tb.sv",
        monitor,
    )
    log = run(wd, "vvp", "reset").decode()
    groups = [r.split() for r in log.splitlines() if r.startswith("GROUP ")]
    check([r[1] for r in groups] == ["0", "1", "2"], "Incomplete reset control")
    alarms = [r[2] for r in groups]
    check(alarms[0] == alarms[2] == "0001", "Observer failed after a shared reset edge")
    return {"expected": "0001", "armed": alarms[0], "between_edges": alarms[1], "rearmed": alarms[2]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--host-only", action="store_true", help="Unverified host and EDA comparison")
    parser.add_argument("--pdr", action="store_true", help="Check attached monitors with ABC PDR")
    args = parser.parse_args()
    native = not args.host_only
    check(not native or proof.executable(), "Build the Rattle checker before native replay")
    out = args.out.resolve()
    out.mkdir(parents=True)
    expected = generate(out / "oracle")
    check(
        (HERE / "expected.csv").read_bytes() == (out / "oracle/expected.csv").read_bytes(),
        "Different oracle results",
    )
    for name in ("accepted", "rejected", "bypass"):
        check(
            (HERE / f"{name}.vcd").read_bytes() == (out / "oracle" / f"{name}.vcd").read_bytes(),
            f"Changed {name} capture",
        )
    result = {
        "protocol": expected["protocol"],
        "oracle_sha256": sha((out / "oracle/expected.json").read_bytes()),
    }
    for mode in ("vector", "counter"):
        result[mode] = assess(mode, expected, out, native, args.pdr)
    check(
        result["vector"]["monitor_sha256"] == result["counter"]["monitor_sha256"],
        "Different observer bytes",
    )
    bench = out / "observer"
    bench.mkdir()
    compile_bench(bench, out / "vector/observer.sv")
    _, observed = sweep(bench)
    check(all(expected[k] == v for k, v in observed.items()), "Changed path set in instrumented bench")
    result["simulation"] = observed
    result["reset"] = reset_control(bench, out / "vector/observer.sv")
    check(result["reset"]["between_edges"] == "0000", "Expected a synchronous clear to miss the pulse")
    check(
        result["vector"]["async_clear"]["monitor_sha256"]
        == result["counter"]["async_clear"]["monitor_sha256"],
        "Different asynchronous monitor bytes",
    )
    result["async_reset"] = reset_control(bench, out / "vector/async.sv")
    check(
        result["async_reset"]["between_edges"] == "0001",
        "Asynchronous clear did not re-arm the monitor",
    )
    (out / "results.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print("The shared monitor agrees with both filters on all 524,288 samples", flush=True)


if __name__ == "__main__":
    main()
