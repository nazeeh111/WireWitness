"""Recompute the split-placement table and compare paired routes without EDA tools."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from statistics import median

from map import CASES, HELD_OUT, HERE, SEEDS, check, load

LABELS = {
    "axis": "Skid from reset",
    "any": "Skid at any entry",
    "requests": "Memory requests",
}
MODES = {
    "raw": "raw",
    "direct": "hand raw",
    "hand": "hand code",
    "generated": "compiled code",
    "mux_raw": "mux raw",
    "mux": "mux code",
}


def comparison(data):
    check(data["split_seeds"] == list(SEEDS) and data["held_out"] == list(HELD_OUT), "Changed seeds")
    check(set(data["designs"]) == CASES.keys(), "Unexpected experiments")
    check(
        data["inputs"]["rtl"]
        == {f: sha256((HERE / f).read_bytes()).hexdigest() for f in ("registered.sv", "place_bus.py")},
        "Changed registered shell or site rules",
    )
    indices = [SEEDS.index(i) for i in HELD_OUT]
    header = [
        "| Contract | Implementation | Bits | TX / RX LUT4 | Logic cells | Bus PIPs | Data PIPs | Split ns | Free ns |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    pairs = []
    for name, title in LABELS.items():
        table, _ = load(name)
        here = HERE.parents[1] / "docs/evidence/channel" / name / "bundle/channel.json"
        check(
            data["inputs"]["tables"][name] == sha256(here.read_bytes()).hexdigest(), "Changed channel"
        )
        check(data["rtl_and_mapped_rows_per_design"][name] == len(table["rows"]), "Wrong test size")
        group = data["designs"][name]
        keys = list(MODES) if name == "requests" else ["raw", "hand", "generated"]
        check(set(group) == set(keys), "Missing comparator")
        for mode in keys:
            run = group[mode]
            routes = run["split"]
            check(
                len(routes) == len(SEEDS)
                and all(
                    len(row) == 7 and row[1] >= 19 and row[2] > 0 and row[3] >= row[2]
                    for row in routes
                ),
                "Invalid separated route",
            )
            width = len(table["raw"]) if mode in ("raw", "direct", "mux_raw") else table["width"]
            check(run["bits"] == width, "Changed width")
            lc, _, bus, total, _, _, delay = (
                median(c) for c in zip(*(routes[i] for i in indices), strict=True)
            )
            header.append(
                f"| {title} | {MODES[mode]} | {width} | {run['tx_lut4']} / {run['rx_lut4']} | "
                f"{lc} | {bus} | {total} | {delay:.3f} | {run['free'][-1]:.3f} |"
            )
        for i in indices:
            pairs.append((group["generated"]["split"][i], group["raw"]["split"][i]))

    def wins(i):
        return sum(a[i] < b[i] for a, b in pairs), sum(a[i] == b[i] for a, b in pairs)

    summary = []
    for index, metric in (
        (2, "bus PIPs"),
        (3, "data PIPs"),
        (0, "packed logic cells"),
        (6, "critical delay"),
    ):
        better, equal = wins(index)
        summary.append(f"| {metric} | {better} | {equal} | {len(pairs) - better - equal} |")
    return "\n".join(header), "\n".join(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=HERE / "mapped.json")
    parser.add_argument("--check", action="store_true", help="check the published numbers")
    args = parser.parse_args()
    table, comparisons = comparison(json.loads(args.input.read_bytes()))
    print(table, comparisons, sep="\n\n")
    if args.check:
        text = (HERE / "MAPPING.md").read_text()
        check(table in text and comparisons in text, "Stale mapping summary")
