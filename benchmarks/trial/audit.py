"""Tie the native records and the six-run comparison to the same reference."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
METHODS = ("planner", "priced", "reference")
REPEAT = 6
MIB = 1 << 20


def check(condition, message):
    if not condition:
        raise ValueError(message)


def integer(x):
    return type(x) is int and x >= 0


def memory(method, row):
    fields = ("host_before_bytes", "host_peak_bytes", "child_peak_bytes", "rusage_peak_bytes")
    check(all(integer(row[k]) for k in fields), "Invalid peak")
    check(0 < row["host_before_bytes"] <= row["host_peak_bytes"], "Invalid host peaks")
    check(row["rusage_peak_bytes"] > 0, "Missing launch peak")
    if method != "planner":
        check(bool(row["child_peak_bytes"]) == (method == "priced"), "Unexpected child peak")


def check_trial(label, record, family, expected):
    r = record["report"]
    check(r["alarm_family"] == family and r["proof"] == "rattle", label)
    for k in ("kernel", "replay", "closed_sha256", "monitor_sha256"):
        check(len(bytes.fromhex(record[k])) == 32, label)
    check(record["closed_bytes"] > 0 and record["questions"] > 0, label)
    check(r["minimum_raw"] == len(r["raw_edges"]) == expected["raw"], label)
    check(r["clocks"] == r["clock_lower"] == len(r["steps"]) == expected["clocks"], label)
    check(r["clock_optimal"] and r["clock_bound_at_raw"] == expected["raw"], label)
    reads = len(r["raw_edges"]) + len(r["sticky_edges"])
    check(reads == len(r["readings"]) == r["read_lower"] == r["read_lower_on_drive"], label)
    check(
        reads == len(r["separated_flips"]) and r["read_optimal"] and r["read_optimal_on_drive"], label
    )
    return reads


def audit(timing, native, reference):
    data = json.dumps(reference, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(data).hexdigest()
    check(timing["reference_sha256"] == native["reference_sha256"] == digest, "Reference changed")
    check(timing["os"] == "Linux" and timing["arch"] == "x86_64", "Different platform")
    cases = {f"{name}/{family}" for name in reference for family in ("cube", "boolean")}
    check(len(cases) == 14 and set(timing["samples"]) == set(native["cases"]) == cases, "Study rows")
    control = timing["memory_control"]
    size = control["driver_padding_bytes"]
    check(size == 64 * MIB, "Changed control")
    for method in METHODS:
        memory(method, control[method])
        check(control[method]["host_peak_bytes"] < size, "Driver memory in measured host")
    output = [
        "| Design / family | Reads | Default ms | Priced ms | Reference ms | Host peak MiB |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for label in sorted(cases):
        name, family = label.split("/")
        expected = reference[name][family]["mixed"]
        reads = check_trial(label, native["cases"][label], family, expected)
        rows = timing["samples"][label]
        check(set(rows) == set(METHODS), label)
        times, peaks = [], []
        for method in METHODS:
            runs = rows[method]
            check(len(runs) == REPEAT, label)
            for x in runs:
                memory(method, x)
                check(x["cost"] == [expected["raw"], expected["clocks"]], label)
                for key in ("ns", "expanded", "replay_ns"):
                    check(integer(x[key]) and x[key] > 0, label)
                if method == "reference":
                    check(x["expanded"] == expected["settled"], label)
                else:
                    check(0 <= x["canonical_sticky_reads"] <= expected["clocks"], label)
            check(len({x["expanded"] for x in runs}) == 1, label)
            times.append(f"{median(x['ns'] for x in runs) / 1e6:.2f}")
            peaks.append(f"{max(x['host_peak_bytes'] for x in runs) / MIB:.1f}")
        fast = {x["child_peak_bytes"] == 0 for x in rows["planner"]}
        check(len(fast) == 1, "Inconsistent process launches")
        marker = " *" if True in fast else ""
        output.append(
            f"| {name} / {family}{marker} | {reads} | "
            + " | ".join(times)
            + " | "
            + " / ".join(peaks)
            + " |"
        )
    return "\n".join(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--show", action="store_true", help="print the table without checking the README"
    )
    parser.add_argument("--receipts", type=Path, help="compare freshly generated native study")
    args = parser.parse_args()

    def saved(name):
        return json.loads((HERE / name).read_bytes())

    native = saved("native.json")
    if args.receipts:
        sys.path.insert(0, str(HERE.parents[1] / "tools"))
        from trial_receipts import compare_cases, producers

        compare_cases(native, json.loads(args.receipts.read_bytes()), producers())
    table = audit(saved("timing-linux.json"), native, saved("reference.json"))
    if not args.show:
        check(table in (HERE / "README.md").read_text(), "Timing table differs from the records")
    print(table)


if __name__ == "__main__":
    main()
