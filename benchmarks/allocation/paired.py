"""Validate the same external machines in both native encodings.

The input directory must be a completed run of memin.py. Alternate the order
of the two arms. Each timed run gets a new Python process and the same checker.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

from memin import REVISION, check, replay, sha, specification, trials

HERE = Path(__file__).resolve().parent
ARMS = ("expanded", "matrix")


def read(path):
    return json.loads(path.read_bytes())


def audit(data, tables, restore=None):
    """Independently re-evaluate each archived machine on the legal product."""
    base = data["models"]
    check(base["reference_revision"] == REVISION, "Different MeMin revision")
    names = set()
    prices = {}
    if restore:
        (restore / "results.json").write_text(json.dumps(base, sort_keys=True, indent=2) + "\n")
    check(
        data["input_sha256"] == sha((json.dumps(base, sort_keys=True, indent=2) + "\n").encode()),
        "Input receipt changed",
    )
    for i, (case, row) in enumerate(zip(trials(), base["trials"], strict=True)):
        name, buy, cost, clock, edges, minimum = case
        check(
            row["design"] == name
            and row["price"] == cost
            and row["purchase"] == list(buy)
            and all(row[k] == v for k, v in vars(clock).items()),
            "Different design or timing",
        )
        machine = specification(edges, clock)
        if machine is None:
            check(row["status"] == "conflict" and minimum in (None, "unscored"), "Missed collision")
        else:
            text, count, steps = machine
            check(
                row["status"] == "checked"
                and row["input_sha256"] == sha(text)
                and row["context_states"] == count
                and row["context_transitions"] == steps,
                "The legal machine or trial outcome changed",
            )
            key = f"{i:03}-{name}"
            names.add(key)
            binary = tables[key].encode("ascii")
            check(sha(binary) == row["output_sha256"], f"Different external machine {key}")
            actual = replay(edges, clock, binary)
            check(all(row[k] == v for k, v in actual.items()), f"Different product {key}")
            if minimum != "unscored":
                check(minimum is not None and actual["states"] >= minimum, f"Wrong bound {key}")
            if name in ("marginal", "stray"):
                prices.setdefault(name, set()).add((actual["states"], cost))
            if restore:
                folder = restore / key
                folder.mkdir()
                (folder / "context.kiss").write_bytes(text)
                (folder / "result.kiss").write_bytes(binary)
    check(names == set(tables), "Unexpected archived machines")
    # Compute nondominance directly, independently of the benchmark's sorted sweep.
    for name, rows in prices.items():
        frontier = [
            [s, c]
            for s, c in sorted(rows)
            if not any((k < s and p <= c) or (k <= s and p < c) for k, p in rows)
        ]
        check(frontier == base["best_checked"][name], f"Different cost curve for {name}")
    check(set(prices) == set(base["best_checked"]), "Unknown design in cost curves")
    expected = [i for i, q in enumerate(base["trials"]) if q["status"] == "checked"]
    check(
        expected and all(q["status"] in ("checked", "conflict") for q in base["trials"]),
        "Incomplete minimization study. Keep the timeout records and retry with a higher limit.",
    )
    old, new = (data["proofs"][arm] for arm in ARMS)
    for which, doc in zip(ARMS, (old, new), strict=True):
        check(
            doc["encoding"] == which and doc["input"] == data["input_sha256"],
            "Unmatched experiment input",
        )
        check(
            sorted(i for group in doc["checks"].values() for i in group["trials"]) == expected,
            "Different machines validated",
        )
    check(
        old["kernel"] == new["kernel"] and old["checks"].keys() == new["checks"].keys(),
        "Checker or workloads changed",
    )
    for name, subject in old["checks"].items():
        peer = new["checks"][name]
        for k in ("questions", "trials", "plant_questions", "transitions"):
            check(subject[k] == peer[k], f"Mismatched {name} {k}")
        check(
            len(subject["trials"]) + subject["plant_questions"] == subject["questions"],
            "Expected one additional step check per returned observer",
        )
    measurements = data["measurements"]
    check(measurements and len(measurements) % 4 == 0, "Use a complete pair of alternating rounds")
    for i, row in enumerate(measurements):
        check(row["arm"] == (ARMS + ARMS[::-1])[i % 4], "Different run order")
        check(
            all(row[k] > 0 for k in ("elapsed_ns", "driver_peak_bytes", "max_child_peak_bytes")),
            "Missing measurements",
        )
    for arm in ARMS:
        groups = list(data["proofs"][arm]["checks"].values())
        wall = median(v["elapsed_ns"] for v in measurements if v["arm"] == arm)
        print(
            arm,
            len(expected),
            "machines,",
            sum(q["questions"] for q in groups),
            "obligations,",
            sum(q["closed_bytes"] for q in groups),
            "bytes,",
            round(wall / 1e9, 3),
            "s median",
        )


def run(folder, out, rounds):
    out.mkdir(parents=True)
    src = folder / "results.json"
    models = read(src)
    input_hash = sha(src.read_bytes())
    proofs = {}
    samples = []
    for i in range(rounds):
        for arm in ARMS if i % 2 == 0 else ARMS[::-1]:
            target = out / f"{i}-{arm}.json"
            args = [sys.executable, "-B", HERE / "check_machines.py", folder, "--out", target]
            if arm == "expanded":
                args.append("--expanded")
            start = time.perf_counter_ns()
            subprocess.run(args, timeout=1800, check=True)
            elapsed = time.perf_counter_ns() - start
            result = read(target)
            samples.append(
                {
                    "arm": arm,
                    "elapsed_ns": elapsed,
                    "driver_peak_bytes": result.pop("driver_peak_bytes"),
                    "max_child_peak_bytes": result.pop("max_child_peak_bytes"),
                }
            )
            check(result == proofs.setdefault(arm, result), "Nonrepeatable proof in same environment")
    check(sha(src.read_bytes()) == input_hash, "Changed experiment input")
    doc = {"models": models, "input_sha256": input_hash, "proofs": proofs, "measurements": samples}
    tables = {p.parent.name: p.read_text("ascii") for p in folder.glob("*/result.kiss")}
    audit(doc, tables)
    (out / "machines.json").write_text(json.dumps(tables, indent=2, sort_keys=True) + "\n")
    (out / "paired.json").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    item = p.add_mutually_exclusive_group(required=True)
    item.add_argument(
        "--audit", type=Path, help="check one recorded paired.json without running either tool"
    )
    item.add_argument(
        "--replay", type=Path, help="also replay archived tables on the RTL using Rattle"
    )
    item.add_argument("--input", type=Path, help="directory from memin.py")
    p.add_argument("--out", type=Path, help="fresh output directory")
    p.add_argument("--rounds", type=int, default=4)
    opts = p.parse_args()
    if opts.replay:
        from check_machines import bind

        doc = read(opts.replay)
        with tempfile.TemporaryDirectory() as tmp:
            audit(doc, read(opts.replay.with_name("machines.json")), Path(tmp))
            actual = bind(Path(tmp))
            expected = doc["proofs"]["matrix"]
            # A fresh compiler may produce another executable. All native
            # obligations, transcripts and counts must still agree.
            check(actual == {**expected, "kernel": actual["kernel"]}, "Changed matrix replay")
            print("Replayed with checker", actual["kernel"])
    elif opts.audit:
        audit(read(opts.audit), read(opts.audit.with_name("machines.json")))
    elif opts.rounds < 2 or opts.rounds % 2 or not opts.out:
        p.error("Choose --out and an even number of rounds, at least two")
    else:
        run(opts.input, opts.out, opts.rounds)
