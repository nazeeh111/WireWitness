"""Audit the recorded study, or compare it to a fresh run from the pinned Linux tools."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import induction
import model
import verify
from model import HERE, check, sha

sys.path.insert(0, str(HERE.parents[1] / "tools"))
from trial_receipts import producers

from wirewitness.common import canonical, parse_json

ITEMS = ("trial", "project", "bytes")
CASES = {a + "-" + b for a, b in model.CASES}
PAYLOAD = (
    "alternative.sv",
    "attached.sv",
    "closed.ww",
    "instrumented.sv",
    "monitor.sv",
    "report.json",
    "trial.json",
    "trial.sv",
)


def audit(folder, expected_producer):
    contact = verify.read(folder / "contact.json")
    checked = verify.read(folder / "checked.json")
    first = verify.first_contact()
    verify.logs(contact)
    for field in ("tools", "inputs"):
        check(contact[field] == checked[field] == first[field], f"Different {field}")
    check(contact["protocol"] == first["protocol"], "Protocol differs")
    check(set(contact["cases"]) == set(checked["cases"]) == CASES, "Changed case list")
    names = dict(zip(("kernel", "replay"), expected_producer, strict=True))
    check(checked["checkers"] == contact["checkers"] == names, "Unexpected checker pair")
    oracle = verify.read(HERE / "oracle.json")
    results = {}
    for event, family in model.CASES:
        label = event + "-" + family
        row = checked["cases"][label].copy()
        captured = contact["cases"][label]
        times = row.pop("elapsed_ns")
        check(set(times) == set(ITEMS), "Missing timing")
        for stage, ns in times.items():
            cmd = captured[stage]
            check(type(ns) is int and ns == cmd["elapsed_ns"] and cmd["outcome"] == 0, "Bad attempt")
        check(captured["trial"]["stdout"] == captured["project"]["stdout"], "Replay changed")
        raw = parse_json(contact["logs"][captured["trial"]["stdout"]])
        independent = parse_json(contact["logs"][captured["bytes"]["stdout"]])
        hardware = raw.pop("eda")
        check(
            hardware["alternative_rejected"] is True
            and hardware["trial_full_trace"] is True
            and hardware["trial_readings"] is True
            and hardware["integration_elaborated"] is True
            and hardware["dut_preservation"]
            == {"dut_output_bits": 7, "state_bits": 38, "tap_bus_bits": 4},
            "Missing hardware controls",
        )
        files = captured["artifacts"]
        check(
            set(files) == {*PAYLOAD, "proof.json", "manifest.json", "report.html"}, "Incomplete bundle"
        )
        check(sha(canonical(raw)) == files["report.json"], "Wrong measured report")
        check(
            independent["replay_sha256"] == names["replay"]
            and independent["status"] == "accepted"
            and independent["bytes"] == row["transcript_bytes"]
            and independent["transcript_sha256"] == row["transcript_sha256"] == files["closed.ww"],
            "Wrong byte replay",
        )
        key = event + "/" + family
        expected = oracle[key]
        check(raw["event"] == verify.read(HERE / (event + ".json"))["event"], "Changed expression")
        trace, drops, fixed = verify.score(event, family, raw, expected)
        check(
            row["removed_read_survivors"] == drops and row["fixed_minimum"] == fixed,
            "Wrong rival count",
        )
        check(
            row["rivals"] == expected["rivals"]
            and row["sticky_survivors"] == expected["sticky_survivors"]
            and raw["clock_lower"] == raw["clocks"] == expected["clocks"]
            and raw["read_lower"] == len(drops) == expected["minimum_total"] == fixed
            and raw["moves"] == expected["moves"]
            and raw["states"] == expected["states"],
            "Different optimum or control graph",
        )
        commands = [None if x is None else x["drive"] for x in raw["steps"]]
        check(row["commands"] == commands and len(trace) == raw["clocks"], "Changed drive")
        check(
            all(canonical(row[k]) == canonical(raw[k]) for k in row.keys() & raw.keys()),
            "Different reported result",
        )
        check(
            row["simulation"]["instrumented"] and row["simulation"]["traces"] == 31,
            "Expected instrumented trace comparisons",
        )
        check(
            row["projection"]["original"]["status"] == "search limit"
            and row["projection"]["split"]["rejected_truncation"] is True,
            "Missing split controls",
        )
        results[label] = {"result": row, "eda": hardware, "files": {f: files[f] for f in PAYLOAD}}
    return canonical(results)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compare", type=Path)
    args = p.parse_args()
    archived = verify.first_contact()["checkers"]
    pair = archived["kernel"], archived["replay"]
    source = verify.read(HERE / "source.json")["induction"]
    check(source["script_sha256"] == sha(induction.script().encode()), "Changed SAT script")
    check(
        all(
            sha((HERE / name).read_bytes()) == digest
            for name, digest in source["inputs_sha256"].items()
        ),
        "Changed SAT inputs",
    )
    check(
        all(source[k] for k in ("reset", "step", "visible"))
        and source["reached"] == list(model.STATES)
        and source["inverted_busy_rejected_at"] == 3,
        "Missing controller checks",
    )
    original = audit(HERE, pair)
    if args.compare:
        expected, actual = producers()
        check(expected == pair, "Wrong archived producer")
        check(original == audit(args.compare, actual), "Different reconstructed study")
        check(
            verify.read(args.compare / "source.json") == verify.read(HERE / "source.json"),
            "Different SAT and Icarus checks",
        )
    print("Four original limits and four checked results agree with the six-state reference.")


if __name__ == "__main__":
    main()
