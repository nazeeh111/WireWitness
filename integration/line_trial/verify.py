"""Check the registered measurements against independent traces and prices."""

from __future__ import annotations

import argparse
import json
import signal
import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import model
import simulate
from model import CASES, HERE, check, sha

ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import proof
from wirewitness.common import Error, Limit, canonical, parse_json
from wirewitness.engine import Project
from wirewitness.spec import load_project
from wirewitness.trial import Trial


def read(path):
    return parse_json(path.read_text())


def logs(record):
    """Bind every log to an actual attempt. No dropped failures or duplicate fields."""
    used = set()
    for item in record["cases"].values():
        for stage in ("trial", "project", "bytes"):
            if item[stage]["outcome"] != "no bundle":
                row = item[stage]
                check(type(row["elapsed_ns"]) is int and row["elapsed_ns"] > 0, "Missing runtime")
                for stream in ("stdout", "stderr"):
                    used.add(row[stream])
    check(set(record["logs"]) == used, "Unexpected log set")
    for digest, data in record["logs"].items():
        check(digest == sha(data.encode()), "Changed log bytes")


def first_contact():
    first = read(HERE / "first-contact.json")
    spec = model.inputs()
    check(first["protocol"] == spec["registration"]["sha256"], "Registration changed")
    check(first["inputs"] == spec["sha256"], "Different first study inputs")
    check(set(first["cases"]) == {a + "-" + b for a, b in CASES}, "Incomplete first attempts")
    logs(first)
    for case in first["cases"].values():
        trial = case["trial"]
        check(
            trial["outcome"] == 3
            and "100,000-node search budget" in first["logs"][trial["stderr"]]
            and first["logs"][trial["stdout"]] == ""
            and case["project"]["outcome"] == case["bytes"]["outcome"] == "no bundle",
            "Expected the original inconclusive native search",
        )
    return first


def reorder(n, names, desired):
    check(sorted(names) == sorted(desired), "Pin map changed")
    check(type(n) is int and 0 <= n < (1 << len(names)), "Invalid word")
    return sum((n >> names.index(name) & 1) << k for k, name in enumerate(desired))


def score(event, family, row, expected):
    """Run the issued commands on the hand model. Count all surviving wrong tables."""
    m = model.graph(event, family)

    def word(w):
        return reorder(w, row["pins_lsb"], model.PINS)

    for name, key in (("legal_words", "legal"), ("alarm_words", "hit"), ("post_rise_only", "blind")):
        check(sorted(map(word, row[name])) == expected[key], f"Changed {name}")
    check(row["steps"] and row["steps"][0] is None, "Missing initial reset")
    route, state, sticky = [], 0, 0
    for step in row["steps"]:
        if step is None:
            route.append((None, False, False))
            state = sticky = 0
            continue
        cmd = reorder(step["drive"], row["inputs_lsb"], ("req", "oe"))
        observed, alarm, state = m.graph[state][cmd]
        sticky |= alarm
        check(
            (word(step["word"]), step["alarm"], step["sticky"]) == (observed, alarm, sticky),
            "Different sample on the hand graph",
        )
        route.append((cmd, step["raw"], step["read"]))
    check(m.survivors(route) == 0, "A rival passes the full test")
    counts = []
    for site, (cmd, raw, readout) in enumerate(route):
        for k, on in enumerate((raw, readout)):
            if not on:
                continue
            altered = route.copy()
            altered[site] = cmd, raw and k != 0, readout and k != 1
            counts.append(m.survivors(altered))
    raw = [i for i, (_, a, _) in enumerate(route, 1) if a]
    hold = [i for i, (_, _, b) in enumerate(route, 1) if b]
    check(counts and min(counts) > 0 and len(counts) == len(row["readings"]), "Redundant readings")
    check(raw == row["raw_edges"] and hold == row["sticky_edges"], "Different sites")
    check(
        row["proof"] == "rattle"
        and row["status"] == "complete"
        and row["alarm_family"] == family
        and row["keep_pins"]
        and not row["assume"]
        and row["requested_raw"] is None,
        "Different problem",
    )
    check(row["minimum_raw"] == len(raw) == expected["minimum_raw"], "Direct minimum")
    check(row["clocks"] == len(route) and row["clock_bound_at_raw"] == len(raw), "Clock count")
    # For this fixture the oracle found exact clock and total prices.
    check(row["clock_lower"] <= expected["clocks"] <= len(route), "Clock bound")
    check(row["clock_optimal"] == (row["clock_lower"] == len(route)), "Clock status")
    check(row["read_lower"] <= expected["minimum_total"] <= len(counts), "Global read bound")
    check(row["read_optimal"] == (row["read_lower"] == len(counts)), "Global read status")
    # Compute the fixed-drive price independently, allowing other locations.
    costs = model.Costs(m)
    sites = {}
    prefix = 0
    for k, step in enumerate(row["steps"]):
        if step is None:
            prefix = 0
            continue
        bit = 1 << word(step["word"])
        prefix |= bit
        sites[k, 0] = costs.hit(bit)
        sites[k, 1] = costs.hit(prefix)
    fixed = len(model.cover(sites, costs.all))
    check(row["read_lower_on_drive"] <= fixed <= len(counts), "Fixed read bound")
    check(row["read_optimal_on_drive"] == (row["read_lower_on_drive"] == len(counts)), "Fixed status")
    return model.sample([u for u, _, _ in route]), counts, fixed


def isolate(project, folder):
    """Test the original combined question alone, with the very same mask."""
    record = read(folder / "trial.json")
    control = deepcopy(record)
    check(control["plant"]["normalization"].pop("per_output") is True, "No split in use")
    before = Trial(project, record=control, timeout=300)
    after = Trial(project, record=record, timeout=300)
    mask = "Invalid payload preserves "

    def select(x, flag):
        return [q for q in x.problems if q.label.startswith(mask) == flag]

    (combined,) = select(before, True)
    split = select(after, True)
    check(
        [q.summary() for q in select(before, False)] == [q.summary() for q in select(after, False)],
        "Unrelated native question changed",
    )
    try:
        proof.check([combined], timeout=300)
    except Limit as error:
        check("100,000-node search budget" in str(error), "Unexpected native limit")
    else:
        raise ValueError("The combined reset question now closes. Revisit the attribution.")
    receipt = read(folder / "proof.json")
    questions = receipt["questions"]
    trees = [
        t for q, t in zip(questions, receipt["trees"], strict=True) if q["label"].startswith(mask)
    ]
    check(
        [p.summary() for p in split] == [q for q in questions if q["label"].startswith(mask)],
        "Reset components drifted",
    )
    with patch("wirewitness.proposal.propose", side_effect=AssertionError("Search during replay")):
        done = proof.check(split, trees, timeout=300)
    check(done.replay_hash, "Missing companion checker")
    mutations = deepcopy(trees)
    mutations[next(i for i, t in enumerate(trees) if len(t) > 1)] = [0]
    try:
        proof.check(split, mutations, timeout=300)
    except Error as error:
        check(not isinstance(error, Limit) and "did not close" in str(error), "Wrong rejection")
    else:
        raise ValueError("Native checker accepted an unresolved leaf")
    return {
        "original": {
            "gates": len(combined.gates),
            "free": combined.seeds.count(2),
            "sha256": combined.summary()["sha256"],
            "status": "search limit",
        },
        "split": {
            "count": len(split),
            "gates": sum(len(p.gates) for p in split),
            "nodes": sum(2 * ((len(t) - 1) // 3) + 1 for t in trees),
            "largest_tree": max(2 * ((len(t) - 1) // 3) + 1 for t in trees),
            "transcript_sha256": done.transcript_hash,
            "rejected_truncation": True,
        },
    }


def results(folder):
    first = first_contact()
    doc = read(folder / "contact.json")
    reference = read(HERE / "oracle.json")
    check(
        doc["protocol"] == first["protocol"] and doc["inputs"] == first["inputs"], "Unmatched inputs"
    )
    check(doc["tools"] == first["tools"], "Different EDA tools")
    logs(doc)
    answers = {}
    for event, family in CASES:
        label = event + "-" + family
        path = folder / label
        run = doc["cases"][label]
        check(
            all(run[k]["outcome"] == 0 for k in ("trial", "project", "bytes")), f"Incomplete {label}"
        )
        check(run["trial"]["stdout"] == run["project"]["stdout"], "Replay output changed")
        for file, digest in run["artifacts"].items():
            check(
                (path / file).parent == path and sha((path / file).read_bytes()) == digest,
                "Artifact bytes changed",
            )
        report = read(path / "report.json")
        full = parse_json(doc["logs"][run["trial"]["stdout"]])
        eda = full.pop("eda")
        check(
            canonical(full) == canonical(report)
            and eda["alternative_rejected"]
            and eda["trial_readings"]
            and eda["trial_full_trace"],
            "EDA or report discrepancy",
        )
        receipt = read(path / "proof.json")
        replay = parse_json(doc["logs"][run["bytes"]["stdout"]])
        raw = (path / "closed.ww").read_bytes()
        check(
            sha(raw) == receipt["transcript_sha256"] == replay["transcript_sha256"]
            and replay["bytes"] == len(raw),
            "Transcript mismatch",
        )
        check(
            doc["checkers"]["replay"] == receipt["replay_sha256"] == replay["replay_sha256"]
            and doc["checkers"]["kernel"] == receipt["kernel_sha256"],
            "Tool identity",
        )
        expected = reference[event + "/" + family]
        trace, deletion, price = score(event, family, report, expected)
        work = folder / ("cross-" + label)
        work.mkdir()
        sim = simulate.check(work, [*model.representatives(), trace], evidence=path)
        project = Project(*load_project(HERE / (event + ".json")), port_aliases=True)
        reset = isolate(project, path)
        subset = (
            "pins_lsb",
            "inputs_lsb",
            "design_bits",
            "live_bits",
            "states",
            "moves",
            "legal_words",
            "alarm_words",
            "post_rise_only",
            "minimum_raw",
            "raw_edges",
            "sticky_edges",
            "clock_lower",
            "clocks",
            "clock_optimal",
            "read_lower",
            "read_lower_on_drive",
            "read_optimal",
            "read_optimal_on_drive",
            "normalization",
        )
        answers[label] = {
            **{k: report[k] for k in subset},
            "commands": [None if not x else x["drive"] for x in report["steps"]],
            "removed_read_survivors": deletion,
            "fixed_minimum": price,
            "rivals": expected["rivals"],
            "sticky_survivors": expected["sticky_survivors"],
            "transcript_bytes": len(raw),
            "transcript_sha256": sha(raw),
            "questions": len(receipt["questions"]),
            "projection": reset,
            "simulation": sim,
            "elapsed_ns": {k: run[k]["elapsed_ns"] for k in ("trial", "project", "bytes")},
        }
        print(
            label,
            "raw",
            len(report["raw_edges"]),
            "total",
            len(deletion),
            "clocks",
            len(trace),
            "native",
            len(raw),
            "split",
            reset["split"]["nodes"],
            flush=True,
        )
    return {
        "checkers": doc["checkers"],
        "inputs": doc["inputs"],
        "tools": doc["tools"],
        "cases": answers,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    signal.alarm(600)
    report = results(args.folder.resolve())
    signal.alarm(0)
    with (args.folder / "checked.json").open("x") as out:
        out.write(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
