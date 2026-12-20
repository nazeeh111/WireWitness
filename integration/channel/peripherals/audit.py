#!/usr/bin/env python3
"""Audit the paired peripheral measurements and fresh runs against the frozen cuts."""

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MEASURES = ("rows", "raw_bits", "encoded_bits", "response_classes", "upstream_rows_sha256")
ARTIFACTS = ("raw_sv", "channel_sv", "mapping", "pair_lut4", "eda")


def check(ok, detail):
    if not ok:
        raise SystemExit(detail)


def read(path):
    return json.loads(path.read_bytes())


def audit_rows(direct):
    """Recompute the rectangular lower bounds from the archived Icarus words, without WW."""
    for name, case in direct["cuts"].items():
        path = HERE / "rows" / (name + ".json")
        check(hashlib.sha256(path.read_bytes()).hexdigest() == case["upstream_rows_sha256"], name)
        rows = read(path)
        nx = 1 + max(x for x, _, _ in rows)
        ny = 1 + max(y for _, y, _ in rows)
        check(
            nx * ny == len(rows) == case["rows"]
            and nx & (nx - 1) == ny & (ny - 1) == 0
            and all((x, y) == divmod(i, ny) for i, (x, y, _) in enumerate(rows)),
            f"{name}, missing or repeated input",
        )
        answer = {(x, y): e for x, y, e in rows}
        functions = [tuple(answer[x, y] for y in range(ny)) for x in range(nx)]
        classes = len(set(functions))
        raw = sum(
            any(e != answer[x ^ (1 << j), y] for x, y, e in rows) for j in range(nx.bit_length() - 1)
        )
        check(
            classes == case["response_classes"]
            and (classes - 1).bit_length() == case["encoded_bits"]
            and raw == case["raw_bits"],
            f"{name}, incorrect minimum",
        )
        if name == "uart_tx":
            # Original expression predicts ready=0 for every nonzero bit count.
            original = read(HERE / "rows" / "uart_original.json")
            check(
                original == [[x, y, e & ~2 if x >> 1 else e] for x, y, e in rows]
                and sum(a != b for a, b in zip(rows, original, strict=True)) == 120,
                "Expected 120 incorrect ready bits for the first UART prediction",
            )


def audit(fresh=None):
    inputs = read(HERE / "cuts.json")["cuts"]
    direct = read(HERE / "results.json")
    ordered = read(HERE / "ordered.json")
    audit_rows(direct)
    shots = [direct, ordered]
    if fresh:
        shots.append(read(fresh))
    for i, shot in enumerate(shots):
        for source, field in (("cuts.json", "cuts_sha256"), ("amendment.json", "amendment_sha256")):
            digest = hashlib.sha256((HERE / source).read_bytes()).hexdigest()
            check(shot[field] == digest, f"Wrong {source} in run {i}")
        check(shot["direct"] is (i != 1) and not shot["original_uart"], f"Wrong protocol in run {i}")
        check(shot["cuts"].keys() == inputs.keys(), f"Incomplete cuts in run {i}")
        for name, cut in inputs.items():
            case = shot["cuts"][name]
            ref = direct["cuts"][name]
            label = f"Run {i}, {name}"
            check(case["status"] == "checked" and case["rows"] == cut["rows"], label)
            for field in MEASURES:
                check(case[field] == ref[field], f"{label}, different {field}")
            if case["import_sha256"] != cut["sha256"]:
                check(case.get("equiv_cells", 0) > 0, f"{label}, missing import equivalence")
            if shot["direct"]:
                check(case["import_sha256"] == ref["import_sha256"], f"{label}, unexpected import")
            for mode in ("mux", "lut4"):
                row, original = case[mode], ref[mode]
                for field in ARTIFACTS:
                    check(row[field] == original[field], f"{label}, {mode}, different {field}")
                check(
                    row["proof"] == "rattle"
                    and row["questions"] > 0
                    and row["mapped_simulated"]
                    and row["eda"]["simulated_rows"] == cut["rows"]
                    and row["eda"]["yosys_sat_checks"] == 4
                    and row["eda"]["raw_checked"],
                    f"{label}, incomplete {mode} checks",
                )
                if shot["direct"]:
                    check(
                        row["replayed"]
                        and row["x_independent"]
                        == original["x_independent"]
                        == ref["mux"]["x_independent"]
                        and bool(row["x_independent"]) == (name != "uart_tx"),
                        f"{label}, {mode}, replay or X guard changed",
                    )
    print(f"Checked {len(shots)} runs across {sum(c['rows'] for c in inputs.values())} upstream rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fresh", nargs="?", type=Path, help="fresh direct results.json")
    audit(parser.parse_args().fresh)
