#!/usr/bin/env python3
"""Compare FIFO measurements against an independent, two-entry queue model.

This portable experiment reads published data. It does not check certificates.
"""

import argparse
import json
from itertools import product
from pathlib import Path


def table(write_on_full, length, restricted):
    # The three input bits per edge are write, read and payload.
    # Earlier payloads cannot affect occupancy. Only the last one is offered.
    rows = []
    for controls in product(range(4), repeat=length):
        size = 0
        history = ()
        word = 0
        for t, symbol in enumerate(controls):
            push, pop = divmod(symbol, 2)
            empty = size == 0
            full = size == 2 and not (write_on_full and pop)
            word = word * 4 + 2 * full + push
            history = (pop, *history)
            before = size
            size += int(push and not full) - int(pop and not empty)
            if t == 2:
                hit = (before, size) == (1, 2)
        for payload in (0, 1):
            taps = [history[:k] for k in range(1, length + 1)] + [before % 2, empty, payload]
            rows.append((word, taps[-2:] if restricted else taps, hit))
    return rows


def expected(write_on_full, delay, restricted):
    length = 3 + delay
    rows = table(write_on_full, length, restricted)
    classes = [0] * 4**length
    for word, _, hit in rows:
        classes[word] |= 1 << hit
    # Restore the omitted payload bits and all three inputs at reset.
    hits = sum(hit for _, _, hit in rows) * 2 ** (length - 1) * 8
    menu = [(["o_empty"], 0, 1), (["i_data"], 0, 1)]
    if not restricted:
        reads = [(["i_rd"], age, age + 1) for age in range(length)]
        menu = [*reads, (["o_fill[0]"], 0, 2), *menu]
    prices = [price for _, _, price in menu]
    valid = {}
    for mask in range(1 << len(prices)):
        choice = [j for j in range(len(prices)) if mask & (1 << j)]
        decision = {}
        for word, taps, hit in rows:
            key = (word, *(taps[j] for j in choice))
            if decision.setdefault(key, hit) != hit:
                break
        else:
            valid[mask] = sum(prices[j] for j in choice)
    return hits, classes, menu, valid


def compare(row):
    name = row["name"]
    write = int(name.startswith("write_on_full_"))
    delay = int(name.endswith("_late"))
    if (write, delay) != (row["write_on_full"], row["delay"]):
        raise SystemExit(f"Inconsistent FIFO mode for {name}")
    hits, classes, menu, valid = expected(write, delay, name == "missing_read")
    minimum = min(valid.values(), default=None)
    # The fixture's installation budget is two units.
    if minimum is None:
        status = "hidden"
    elif not minimum:
        status = "observable"
    else:
        status = "repair" if minimum <= 2 else "over_budget"
    minima = [
        [j for j in range(mask.bit_length()) if mask & (1 << j)]
        for mask, price in valid.items()
        if price == minimum
    ]
    oracle = row["oracle"]
    exact = row["exact"]
    checks = {
        "input sequences": row["simulation"]["input_sequences"] == 8 ** (4 + delay),
        "distinct rows": row["simulation"]["distinct_rows"] == 8 ** (3 + delay),
        "positive sequences": hits == row["simulation"]["positive_sequences"],
        "menu": menu == [(a["signals"], a["depth"], a["cost"]) for a in exact["actions"]],
        "probe subset count": oracle["subsets"] == 1 << len(menu),
        "feasible probe subsets": list(valid) == oracle["feasible_masks"]
        and len(valid) == oracle["feasible"],
        "minimum price": minimum == oracle["minimum"] == exact["cost"],
        "minimum plans": minima == oracle["minima"],
        "status": exact["status"] == status,
        "chosen subset": exact["selected"] in minima if valid else exact["selected"] is None,
    }
    if name != "missing_read":
        checks["word count"] = len(classes) == row["guard"]["words"]
        checks["four-way decisions"] = classes == row["guard"]["outcome_masks"]
        labels = ["inconsistent", "clear", "certain", "ambiguous"]
        checks["class counts"] = {label: classes.count(i) for i, label in enumerate(labels)} == row[
            "guard"
        ]["classes"]
    for label, passed in checks.items():
        if not passed:
            raise SystemExit(f"{name} disagrees on {label}")
    print(name, "matches", len(valid), "feasible subsets,", "minimum", minimum)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "record", type=Path, nargs="?", default=Path(__file__).parent / "results/holdout.json"
    )
    args = p.parse_args()
    data = json.loads(args.record.read_text())
    if data.get("format") != "wirewitness.holdout/1" or not data.get("rows"):
        p.error("Expected a nonempty FIFO holdout record")
    expected_cases = {
        "normal_now",
        "normal_late",
        "write_on_full_now",
        "write_on_full_late",
        "missing_read",
    }
    names = [r["name"] for r in data["rows"]]
    if len(names) != len(set(names)) or set(names) != expected_cases:
        p.error("Expected one run of each FIFO case")
    for row in data["rows"]:
        compare(row)


if __name__ == "__main__":
    main()
