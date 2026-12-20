#!/usr/bin/env python3
"""Cross-check plans, ambiguity, partial observers and actual RTL on a held-out FIFO.

The oracle uses Icarus on the original source and a separately written
post-edge occupancy test. Only original-source observations and events
enter the reference projection and cost calculation.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from run import ROOT, environment, obtain, save_project, usage

from wirewitness.common import Budget, digest, execute, tool
from wirewitness.engine import Project, verify_bundle, write_bundle
from wirewitness.guard import Guard
from wirewitness.spec import require

HERE = Path(__file__).resolve().parent
SOURCE = {
    "repo": "ZipCPU/wb2axip",
    "rev": "2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b",
    "file": "rtl/sfifo.v",
    "sha256": "76a653781f1ecca1c1da92c4e5105ecd5d0f832b13cbfd31300ec88d9947e0c1",
}
# (allow a write into a full FIFO while reading, delay, restrict the menu)
CASES = {
    "normal_now": (0, 0, False),
    "normal_late": (0, 1, False),
    "write_on_full_now": (1, 0, False),
    "write_on_full_late": (1, 1, False),
    "missing_read": (0, 0, True),
}
# Order on the independent RTL testbench bus, MSB first.
MEASURED = ("i_wr", "o_full", "i_rd", "o_fill[0]", "o_empty", "i_data")
# Mask bits indicate existence of a clear run (1) and a hit (2).
LABELS = ("inconsistent", "clear", "certain", "ambiguous")
# possible, certain, ambiguous, inconsistent
FLAGS = ("0001", "0000", "1100", "1010")


def simulate(top, delay, sources, flags, timeout):
    """Use only the pinned upstream RTL and newly generated hardware."""
    with TemporaryDirectory(prefix="ww-fifo-") as job:
        wd = Path(job)
        for name, text in sources.items():
            (wd / name).write_text(text)
        (wd / "sfifo_tb.sv").write_bytes((HERE / "sfifo_tb.sv").read_bytes())
        execute(
            [
                tool("iverilog"),
                "-g2012",
                "-s",
                top,
                "-o",
                "sim",
                f"-P{top}.DELAY={delay}",
                *flags,
                *sources,
                "sfifo_tb.sv",
            ],
            cwd=wd,
            timeout=timeout,
        )
        return execute([tool("vvp"), "sim"], cwd=wd, timeout=timeout)


def enumerate_runs(source, result, write, delay, timeout):
    sources = {"sfifo.v": source}
    flags = [f"-Penumerate_fifo.WRITE_ON_FULL={write}"]
    if result.detector:
        sources.update({k: result.hardware()[k] for k in ("monitor.sv", "instrumented.sv")})
    else:
        flags.append("-DHIDDEN")
    output = simulate("enumerate_fifo", delay, sources, flags, timeout)
    records = set()
    count = hits = 0
    for line in output.splitlines():
        _, index, sample, hit = line.split()
        require(line.startswith("RUN ") and int(index) == count, "Missing or duplicate run")
        require(hit in ("0", "1"), "Reference produced an unknown event")
        records.add((int(sample, 16), int(hit)))
        hits += int(hit)
        count += 1
    require(count == 8 ** (4 + delay) and 0 < hits < count, "Incomplete or vacuous oracle")
    return records, {
        "input_sequences": count,
        "positive_sequences": hits,
        "distinct_rows": len(records),
        "simulation_sha256": digest(output.encode()),
        "wrapper_checked": bool(result.detector),
    }


def options(length, restricted):
    """Spell out the menu separately from the compiler's expansion rules."""
    actions = []

    def add(name, signal, depth, cost):
        bit = 1 << (5 - MEASURED.index(signal))
        mask = sum(bit << (6 * age) for age in range(depth + 1))
        actions.append(({"name": name, "signals": [signal], "depth": depth, "cost": cost}, mask))

    if not restricted:
        for age in range(length):
            add("Read", "i_rd", age, 1 + age)
        add("Fill low", "o_fill[0]", 0, 2)
    add("Empty", "o_empty", 0, 1)
    add("Data", "i_data", 0, 1)
    return actions


def exhaustive(records, length, restricted, report):
    actions = options(length, restricted)
    require(report["actions"] == [a for a, _ in actions], "Changed menu")
    # A subset works iff its projections of positive and negative runs are disjoint.
    free = sum(0b110000 << (6 * t) for t in range(length))
    valid = []
    for subset in range(1 << len(actions)):
        mask = free
        ids = [i for i in range(len(actions)) if subset & (1 << i)]
        for i in ids:
            mask |= actions[i][1]
        positive = {word & mask for word, hit in records if hit}
        if all(word & mask not in positive for word, hit in records if not hit):
            valid.append((sum(actions[i][0]["cost"] for i in ids), ids))
    price = min((cost for cost, _ in valid), default=None)
    minima = [choice for cost, choice in valid if cost == price]
    require(price == report["cost"], "Costs disagree")
    if minima:
        require(report["selected"] in minima, "Compiler selection fails the oracle")
    else:
        require(report["status"] == "hidden", "Expected an impossibility witness")

    def pack(run, hit):
        word = 0
        for t in range(length):
            for name in MEASURED:
                word = (word << 1) | int(run["signals"][name][t])
        require((word, hit) in records, "Compiler witness absent from source simulation")
        return word

    pairs = report["traces"]["pairs"]
    for pair in pairs:
        difference = pack(pair["bad"], 1) ^ pack(pair["clear"], 0)
        require(not difference & free, "Base observation differs")
        separating = [i for i, (_, m) in enumerate(actions) if m & difference]
        require(separating == pair["different"], "Wrong separating actions")
    if not minima:
        require(any(not p["different"] for p in pairs), "Missing all-options collision")
    return {
        "subsets": 1 << len(actions),
        "feasible": len(valid),
        "feasible_masks": [sum(1 << i for i in ids) for _, ids in valid],
        "minima": minima,
        "minimum": price,
        "checked_pairs": len(pairs),
    }


def check_guard(records, guard, delay, timeout):
    """Compare every guard decision to both images of the simulated source."""
    require([pin["net"] for pin in guard.report()["pins"]] == ["i_wr", "o_full"], "Pin order")
    length = 3 + delay
    images = [0] * (1 << (2 * length))
    for row, hit in records:
        key = 0
        for age in range(length):
            chunk = row >> (6 * age)
            key |= ((chunk >> 5) & 1) << (2 * age)
            key |= ((chunk >> 4) & 1) << (2 * age + 1)
        images[key] |= 1 << hit
    sources = {"guard.sv": guard.hardware()["guard.sv"]}
    output = simulate("enumerate_words", delay, sources, [], timeout)
    lines = output.splitlines()
    require(len(lines) == len(images), "Incomplete guard replay")
    for k, image in enumerate(images):
        require(lines[k] == f"WORD {k} {FLAGS[image]}", f"Wrong guard decision on word {k}")
    counts = Counter(images)
    return {
        "words": len(lines),
        "classes": {name: counts[i] for i, name in enumerate(LABELS)},
        "outcome_masks": images,
        "simulation_sha256": digest(output.encode()),
    }


def experiment(name, source, args):
    started = time.monotonic()
    write, delay, restricted = CASES[name]
    cfg = json.loads((HERE / "cases/sfifo.json").read_bytes())
    cfg["parameters"]["OPT_WRITE_ON_FULL"] = write
    cfg["delay"] = delay
    if restricted:
        cfg["candidates"] = cfg["candidates"][-2:]
    case = args.out / name
    case.mkdir()
    sources = {"sfifo.v": source}
    project = Project(cfg, sources, seconds=args.timeout)
    save_project(case / "project.wwproj", project)
    result = project.search(Budget(args.timeout))
    result.certify(timeout=args.timeout)
    result.validate(args.timeout)
    result.synth(args.route, args.timeout)
    write_bundle(case / "exact", result)
    fresh = Project(cfg, sources, seconds=args.timeout)
    verify_bundle(fresh, case / "exact", eda=False, timeout=args.timeout)
    report = result.report()
    records, simulation = enumerate_runs(source, result, write, delay, args.timeout)
    oracle = exhaustive(records, 3 + delay, restricted, report)
    row = {
        "name": name,
        "write_on_full": write,
        "delay": delay,
        "binding": project.binding,
        "simulation": simulation,
        "oracle": oracle,
        "exact": {
            **{
                k: report[k]
                for k in ("actions", "status", "cost", "selected", "pins", "eda", "mapping")
            },
            "questions": len(result.problems),
            "transcript_sha256": digest((case / "exact/closed.ww").read_bytes()),
            "replayed": True,
        },
    }
    # The restricted menu leaves the same base observer as normal_now.
    if not restricted:
        guard = Guard(project, timeout=args.timeout)
        guard.certify(args.timeout)
        guard.validate(args.timeout)
        guard.synth(args.route, args.timeout)
        guard.save(case / "guard")
        Guard.replay(fresh, case / "guard", timeout=args.timeout, eda=False)
        row["guard"] = {
            **check_guard(records, guard, delay, args.timeout),
            "questions": len(guard.problems),
            "transcript_sha256": digest((case / "guard/closed.ww").read_bytes()),
            "replayed": True,
            "eda": guard.eda,
            "mapping": guard.mapping,
        }
    row["wall_s"] = round(time.monotonic() - started, 3)
    return row


def main():
    started = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "holdout")
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("--route", action="store_true")
    p.add_argument("cases", nargs="*")
    args = p.parse_args()
    if len(set(args.cases)) != len(args.cases) or any(name not in CASES for name in args.cases):
        p.error(f"Choose distinct cases from {', '.join(CASES)}")
    args.out.mkdir(parents=True, exist_ok=False)
    source = obtain(SOURCE, args.cache)
    data = {
        "format": "wirewitness.holdout/1",
        "source": SOURCE,
        "timeout_s": args.timeout,
        "testbench_sha256": digest((HERE / "sfifo_tb.sv").read_bytes()),
        **environment(args.out, args.route),
        "rows": [],
    }
    for name in args.cases or CASES:
        print(name, flush=True)
        row = experiment(name, source, args)
        data["rows"].append(row)
        (args.out / f"{name}.json").write_text(json.dumps(row, indent=2) + "\n")
        print(
            "  checked",
            row["simulation"]["input_sequences"],
            "sequences and",
            row["oracle"]["subsets"],
            "subsets, minimum",
            row["oracle"]["minimum"],
            flush=True,
        )
    data.update(usage(started))
    (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
