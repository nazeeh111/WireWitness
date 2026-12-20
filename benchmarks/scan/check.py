"""Check the FIFO chronology, commitment to earlier runs and native replay outputs."""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from wirewitness.common import digest, parse_json

BASELINE = "fb8c17150f53f77abb933e8e69c5a4aa8a9f29cfdd68b25369a26ea32668e2d3"
COMPRESSED = "d0713106746436a3ddb8a7718621a801e7d609472ed8018ff53572ebe3c3670b"


FACTORED = "68fa1579b9703c154e129d6251863c68ea83865585b08c725336b551fb5e0c55"


def need(condition, message):
    if not condition:
        raise SystemExit(message)


def load(path, expected=None):
    raw = path.read_bytes()
    if expected:
        need(digest(raw) == expected, f"Different recorded bytes in {path}")
    doc = parse_json(raw.decode())
    need(
        doc["format"] == "wirewitness.scan-study/1" and doc["tools"]["kernel_sha256"],
        f"Missing checker provenance in {path}",
    )
    records = {}
    for row in doc["rows"]:
        key = row["case"]
        need(key not in records, f"Repeated {key}")
        n = row["samples"]
        if row["status"] == "unknown":
            need(
                "Too many distinct capture transfers" in row["reason"]
                and sum(row["reference_counts"].values()) == n
                and "closed_sha256" not in row
                and "counts" not in row
                and "replayed" not in row,
                f"Unexplained limit on {key}",
            )
        else:
            need(
                row["status"] == "rattle"
                and row["replayed"]
                and row["matched_csv_rows"] == n
                and sum(row["counts"].values()) == n
                and not row["counts"]["inconsistent"]
                and row["questions"] == row["transfers"] + 65
                and row["transfers"] == sum(row["by_kind"].values())
                and row["transfer_words"] <= doc["tools"]["limits"]["words"]
                and row["transfers"] <= doc["tools"]["limits"]["transfers"]
                and len(row["closed_sha256"]) == len(row["csv_sha256"]) == 64,
                f"Incomplete native evidence for {key}",
            )
        records[key] = row
    return doc["tools"], records


def compare(before, after):
    # A solver update may turn a former limit into an answer. Require
    # it to match the independent arithmetic even in that case.
    for key, old in before.items():
        new = after[key]
        for field in ("samples", "target", "vcd_sha256", "reference_ends"):
            need(old[field] == new[field], f"{key} changed {field}")
        if old["status"] == "unknown":
            counts = new.get("counts", new.get("reference_counts"))
            delay = new.get("delayed", new.get("reference_delayed"))
            need(
                all(counts.get(k, 0) == v for k, v in old["reference_counts"].items())
                and delay == old["reference_delayed"],
                f"Different arithmetic result on {key}",
            )
        else:
            need(new["status"] == "rattle", f"Lost a checked result on {key}")
            for field in ("csv_sha256", "counts", "delayed", "focus"):
                need(old[field] == new[field], f"{key} changed {field}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compare", type=Path, help="fresh full run, timings and platform may vary")
    args = p.parse_args()
    previous, base = load(HERE / "baseline.json", BASELINE)
    tools, cases = load(HERE / "compression.json", COMPRESSED)
    need(previous["limits"] == tools["limits"], "Budgets differ")
    compare(base, cases)
    need(len(base) == 10 and len(cases) == 13, "Incomplete profile set")
    for key, row in base.items():
        if row["status"] == "rattle":
            need(
                cases[key]["closed_sha256"] == row["closed_sha256"], f"Unneeded frame change for {key}"
            )
    repeated = [r for r in cases.values() if r["case"].startswith("late")]
    need(
        len(repeated) == 3
        and all(r["focus"]["decided_at"] == r["samples"] - 1 for r in repeated)
        and len({r["closed_sha256"] for r in repeated}) == 1
        and cases["stress"]["csv_sha256"] == cases["control"]["csv_sha256"]
        and cases["stress"]["unscreened_floor"]["min_words"] > tools["limits"]["words"],
        "Missing repetition, target or screening comparison",
    )
    wide = cases["wide"]
    need(
        base["wide"]["status"] == "unknown"
        and wide["status"] == "rattle"
        and wide["uncompressed"]["exact_words"] > tools["limits"]["words"]
        and wide["uncompressed"]["exact_calls"] > tools["limits"]["transfers"]
        and wide["vcd_sha256"] == cases["narrow"]["vcd_sha256"]
        and wide["counts"]["ambiguous"] < cases["narrow"]["counts"]["ambiguous"]
        and cases["holdout"]["status"] == "unknown",
        "Missing seven-pin comparison or limit control",
    )
    updated, folded = load(HERE / "factored.json", FACTORED)
    need(
        tools["limits"] == updated["limits"] and set(folded) == set(cases) | {"blockloss"},
        "Unexpected new benchmark inputs or budget",
    )
    compare(cases, folded)
    for key, row in cases.items():
        if row["status"] == "rattle":
            if row.get("compression"):
                need(
                    folded[key]["transfers"] == row["transfers"]
                    and folded[key]["transfer_words"] < row["transfer_words"],
                    f"No reduction on {key}",
                )
            else:
                need(
                    folded[key]["closed_sha256"] == row["closed_sha256"],
                    f"Unexpected direct transcript change on {key}",
                )
    need(
        all(r["status"] == "rattle" for r in folded.values())
        and sum(r["matched_csv_rows"] for r in folded.values()) == 1310004
        and folded["blockloss"]["target"] == folded["blockloss"]["focus"]["decided_at"] == 120011
        and folded["holdout"]["counts"]["ambiguous"] == 6503,
        "Incomplete seven-pin or block-loss regression",
    )
    print("14 FIFO profiles replayed in the record. All 1,310,004 rows match the reference.")
    if args.compare:
        fresh, actual = load(args.compare)
        need(
            fresh["limits"] == tools["limits"] and actual.keys() == folded.keys(),
            "Different experiment",
        )
        compare(folded, actual)
        print("Every previously checked timeline reproduced and all reference counts agree.")


if __name__ == "__main__":
    main()
