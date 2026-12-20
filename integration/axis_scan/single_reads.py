#!/usr/bin/env python3
"""Optional single-bit investigation over independent simulated AXI input trajectories."""

import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from axis_scan import (
    HERE,
    PROJECT,
    PROTOCOL,
    N,
    check,
    outcome,
    reference,
    run,
    sample,
    sha,
    stimuli,
    sweep,
)


def choices(pins, events, rows, timeline):
    survivors = []
    alive = (1 << N) - 1
    for j, (_, word) in enumerate(rows):
        for k, bit in enumerate(word):
            if bit in "01":
                observed = pins[4 * j + k]
                alive &= observed if bit == "1" else ~observed
        survivors.append(alive)
    for entry in timeline:
        if entry["online"] != "ambiguous":
            continue
        i = entry["sample"]
        # For a delayed answer, consider the last still-ambiguous prefix.
        end = entry["decided_at"] or len(rows)
        left = survivors[end - 1]
        event = events[i]
        check(outcome(left, event) == "ambiguous", "The comparison needs both outcomes")
        direct, inverse = [], []
        for j, (_, word) in enumerate(rows[:end]):
            for k, bit in enumerate(word):
                if bit in "01":
                    continue
                sensor = pins[4 * j + k]
                zero = outcome(left & ~sensor, event)
                one = outcome(left & sensor, event)
                name = f"{'SRVD'[k]}{j}"
                if zero == "clear" and one == "failure":
                    direct.append(name)
                if zero == "failure" and one == "clear":
                    inverse.append(name)
        yield {
            "target": i,
            "prefix_length": end,
            "clear_paths": (left & ~event).bit_count(),
            "failure_paths": (left & event).bit_count(),
            "event_equals_bit": direct,
            "event_equals_complement": inverse,
        }


def sweep_again(folder):
    with NamedTemporaryFile(prefix="axis-singles-", dir=folder) as tmp:
        wd = folder
        run(
            wd,
            "iverilog",
            "-g2012",
            "-s",
            "axis_bench",
            "-o",
            tmp.name,
            folder / "axis_register.v",
            HERE / "axis_tb.sv",
        )
        return run(wd, "vvp", tmp.name, "+sweep")


def analyze(folder, reuse):
    facts = json.loads((folder / "results.json").read_bytes())
    protocol = json.loads((HERE / "protocol.json").read_bytes())
    check(
        facts["protocol"] == sha((HERE / "protocol.json").read_bytes()) == PROTOCOL
        and facts["project"] == sha((folder / "project.json").read_bytes()) == PROJECT
        and facts["bench"] == sha((HERE / "axis_tb.sv").read_bytes())
        and sha((folder / "axis_register.v").read_bytes()) == protocol["source"]["sha256"],
        "Inconsistent case inputs",
    )
    raw = reuse.read_text() if reuse else sweep_again(folder)
    rows = "".join(line + "\n" for line in raw.splitlines() if line.startswith("PATH "))
    check(sha(rows.encode()) == facts["paths_sha256"], "Sweep changed")
    pins, events = sweep(rows)
    data = {}
    for name, *_ in stimuli(protocol, bool(facts["challenge"])):
        samples = sample((folder / (name + ".vcd")).read_bytes(), protocol["pins"].values())
        conflict, timeline = reference(pins, events, samples)
        if conflict is None:
            data[name] = list(choices(pins, events, samples, timeline))
    hits = [x for values in data.values() for x in values]
    return {
        "targets": len(hits),
        "resolvable_by_one": sum(
            bool(x["event_equals_bit"] or x["event_equals_complement"]) for x in hits
        ),
        "cases": data,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("oracle", type=Path)
    parser.add_argument("--reuse", type=Path, help="use a matching Icarus +sweep log")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = analyze(args.oracle.resolve(), args.reuse)
    with args.out.open("x") as result:
        result.write(json.dumps(report, separators=(",", ":")) + "\n")
    print(report["resolvable_by_one"], "of", report["targets"], "targets admit a decisive reading")
