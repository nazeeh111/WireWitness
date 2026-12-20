"""Check small LUT4 lower bounds for the full requests contract."""

import argparse
import json
from itertools import combinations, permutations
from pathlib import Path

from map import check, load


def single_lut(rows, bit, extra):
    # Can a LUT use up to four primary pins plus a subset of earlier outputs
    # within that same four-pin budget? A pin set works exactly when equal keys
    # always imply equal target bits.
    for pins in combinations(range(5 + len(extra)), 4):
        by_key = {}
        for x, e in rows:
            values = [x >> j & 1 for j in range(5)] + [e >> j & 1 for j in extra]
            key = tuple(values[j] for j in pins)
            target = e >> bit & 1
            if by_key.setdefault(key, target) != target:
                break
        else:
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mapped", type=Path, help="also check the hand and factored circuits in a map.py result"
    )
    args = parser.parse_args()
    table, _ = load("requests")
    events = {(x, y): e for x, y, e in table["rows"]}
    check(set(events.values()) == {0, 1, 2, 4}, "Expected three distinct events")
    behavior = {x: tuple(events[x, y] for y in range(8)) for x in range(32)}
    classes = sorted(set(behavior.values()))
    check(len(classes) == 4, "Unexpected number of distinct receiver responses")
    for perm in permutations(range(4)):
        code = {x: perm[classes.index(row)] for x, row in behavior.items()}
        tx = list(code.items())
        rx = [(code[x] * 8 + y, e) for (x, y), e in events.items()]
        check(not any(single_lut(tx, bit, []) for bit in range(2)), "Sender has a direct output")
        # With only three LUTs, every LUT must produce a distinct event.
        for first, second in permutations(range(3), 2):
            if single_lut(rx, first, []):
                check(not single_lut(rx, second, [first]), "Receiver might use three LUTs")
    # Every raw event depends on all eight primary pins.
    for bit in range(3):
        for pos in range(8):
            check(
                any(
                    (e ^ events[x ^ ((1 << pos) >> 3), y ^ ((1 << pos) & 7)]) >> bit & 1
                    for (x, y), e in events.items()
                ),
                "Missing raw dependency",
            )
    print("Checked 24 labelings. LUT4 lower bounds are 3 for TX, 4 for RX and 5 for raw RX.")
    if args.mapped:
        designs = json.loads(args.mapped.read_bytes())["designs"]["requests"]
        for mode, expected in (
            ("hand", (2, 3, 4)),
            ("generated", (2, 3, 4)),
            ("raw", (5, 0, 5)),
            ("direct", (5, 0, 5)),
        ):
            got = tuple(designs[mode][k] for k in ("bits", "tx_lut4", "rx_lut4"))
            check(got == expected, f"{mode} did not attain the bound")
        print("The measured hand and factored circuits attain those bounds.")


if __name__ == "__main__":
    main()
