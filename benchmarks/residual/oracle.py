#!/usr/bin/env python3
"""Independent truth-table oracle for total fixed-window data transducers."""

import argparse
import json
from collections import Counter
from itertools import combinations
from pathlib import Path

from workloads import cases


def require(ok, why):
    if not ok:
        raise ValueError(why)


def evaluator(case):
    """Decode signed AND nodes directly. Bit j of each symbol is pin j."""
    detector = case["detector"]
    pins = case["pins"]
    names = {p["net"]: p["index"] for p in pins}
    require(
        len(names) == len(pins)
        and all(
            p["index"] == i and type(p["oldest"]) is int and 0 <= p["oldest"] <= 128
            for i, p in enumerate(pins)
        ),
        "bad pin map",
    )
    root = detector["root"]
    require(type(root) is int and 0 < abs(root) < 2 + len(detector["nodes"]), "bad graph root")
    taps = {}
    for k, x in enumerate(detector["nodes"], 2):
        if isinstance(x, str):
            pin, age = x.rsplit("@", 1)
            j = names[pin]
            require(0 <= int(age) <= pins[j]["oldest"], "tap outside declared history")
            taps[k] = (j, int(age))
        else:
            require(len(x) == 2 and all(type(i) is int and 0 < abs(i) < k for i in x), "invalid gate")

    def output(seq):
        vals = [0, 1]

        def bit(i):
            return vals[abs(i)] ^ int(i < 0)

        for k, x in enumerate(detector["nodes"], 2):
            if k in taps:
                pin, age = taps[k]
                vals.append(seq[-1 - age] >> pin & 1)
            else:
                vals.append(bit(x[0]) & bit(x[1]))
        return bit(detector["root"])

    return output, set(taps.values())


def run(machine, start, word):
    outputs = []
    for letter in word:
        y, start = machine["table"][start][letter]
        outputs.append(y)
    return tuple(outputs), start


def report(case, table, reps, sizes, separators, method):
    depth = max((p["oldest"] for p in case["pins"]), default=0)
    raw = sum(p["oldest"] for p in case["pins"])
    n = len(table)
    require(case["fill"] >= depth, "window is still incomplete at first valid")
    require(n == case.get("expected", n) and sum(sizes) == 1 << raw, "count disagreement")
    return {
        "name": case["name"],
        "method": method,
        "depth": depth,
        "fill": case["fill"],
        "raw_bits": raw,
        "raw_states": str(1 << raw),
        "current_classes": len({tuple(y for y, _ in row) for row in table}),
        "states": n,
        "data_bits": (n - 1).bit_length(),
        "fill_bits": case["fill"].bit_length(),
        "sticky_bits": 1,
        "saved_bits": raw - (n - 1).bit_length(),
        "initial": 0,
        "table": table,
        "representatives": reps,
        "class_sizes": list(map(str, sizes)),
        "separators": separators,
    }


def exhaustive(case):
    """Compare output at every age before the starting history washes out.

    At offset t the only future variables in that particular output are
    the pins at offsets t-age for taps whose age is at most t. Enumerate
    every assignment to them. Other continuation coordinates can be zero.
    This does not assume that earlier outputs or taps are legal DUT words.
    """
    output, taps = evaluator(case)
    pins = case["pins"]
    depth = max((p["oldest"] for p in pins), default=0)
    slots = [(p["index"], a) for p in pins for a in range(1, p["oldest"] + 1)]
    n = 1 << len(slots)
    require(len(slots) + len(pins) <= 18, "transition budget exceeded")
    alphabet = range(1 << len(pins))
    tests = []
    for t in range(depth):
        variables = sorted((t - age, j) for j, age in taps if age <= t)
        require(
            n * (len(tests) + (1 << len(variables)) + len(alphabet)) <= 500000,
            "truth-table budget exceeded",
        )
        for assignment in range(1 << len(variables)):
            word = [0] * (t + 1)
            for k, (pos, pin) in enumerate(variables):
                word[pos] |= (assignment >> k & 1) << pin
            tests.append(tuple(word))
    require(n * len(alphabet) <= 500000, "transition budget exceeded")

    def decode(raw):
        prior = [0] * depth
        for k, (j, age) in enumerate(slots):
            prior[-age] |= (raw >> k & 1) << j
        return tuple(prior)

    def encode(seq):
        return sum((seq[-age] >> j & 1) << k for k, (j, age) in enumerate(slots))

    classes = {}
    labels = []
    reps = []
    for code in range(n):
        h = decode(code)
        sig = tuple(output(h + u) for u in tests)
        if sig not in classes:
            classes[sig] = len(classes)
            reps.append(h)
        labels.append(classes[sig])

    table = [None] * len(classes)
    for code, label in enumerate(labels):
        h = decode(code)
        row = []
        for letter in alphabet:
            seq = h + (letter,)
            row.append([output(seq), labels[encode(seq)]])
        require(table[label] is None or table[label] == row, "not a transition congruence")
        table[label] = row

    # Retain one shortest distinguishing input for each pair, sharing identical words.
    distinct = set()
    require(len(classes) <= 512, "pairwise comparison budget exceeded")
    for a, b in combinations(classes, 2):
        k = next(k for k, (x, y) in enumerate(zip(a, b, strict=True)) if x != y)
        distinct.add(tests[k])
    sizes = Counter(labels)
    result = report(
        case,
        table,
        reps,
        [sizes[i] for i in range(len(reps))],
        sorted(distinct, key=lambda w: (len(w), w)),
        "complete output signatures",
    )
    result.update(history_checks=n, transition_checks=n * len(alphabet), columns=len(tests))
    return result


def qualified(case):
    """A constructive quotient by the trailing run of (valid AND NOT error).

    Check that the supplied graph is *exactly* the conjunction to which this
    proof applies. A negative internal gate or a missing age invalidates it.
    """
    output, _ = evaluator(case)
    depth = case["pins"][0]["oldest"]
    require(
        [p["net"] for p in case["pins"]] == ["error", "valid"]
        and all(p["oldest"] == depth for p in case["pins"]),
        "different qualification alphabet",
    )
    pending = [case["detector"]["root"]]
    terms = []
    while pending:
        ref = pending.pop()
        require(abs(ref) > 1 and len(terms) < 2 * (depth + 1), "not an exact qualification tree")
        item = case["detector"]["nodes"][abs(ref) - 2]
        if isinstance(item, str):
            terms.append((item, ref > 0))
        else:
            require(ref > 0, "not an AND of signed input literals")
            pending.extend(item)
    expected = [(f"{pin}@{k}", pin == "valid") for k in range(depth + 1) for pin in ("error", "valid")]
    require(sorted(terms) == sorted(expected), "qualification terms changed")
    good = 2

    def trailing(prior):
        count = 0
        for x in reversed(prior):
            if x != good or count == depth:
                break
            count += 1
        return count

    reps = []
    sizes = []
    table = []
    for r in range(depth + 1):
        h = [0] * (depth - r) + [good] * r
        reps.append(h)
        # For r < depth the preceding non-good symbol has three possibilities.
        sizes.append(1 if r == depth else 3 * 4 ** (depth - r - 1))
        row = []
        for x in range(4):
            want = [int(r == depth and x == good), min(depth, r + 1) if x == good else 0]
            require([output(h + [x]), trailing(h + [x])] == want, "qualification recurrence changed")
            row.append(want)
        table.append(row)
    # One shared word separates every pair by the time of its first one.
    return report(case, table, reps, sizes, [[good] * depth], "analytic trailing run")


def audit(case, machine):
    """Reach every representative *after* fill, then separate every class pair."""
    size = machine["states"]
    depth = machine["depth"]
    fill = machine["fill"]
    histories = machine["representatives"]
    require(len(machine["table"]) == len(histories) == size, "wrong number of representatives")
    require(all(len(row) == 1 << len(case["pins"]) for row in machine["table"]), "wrong alphabet")
    for j, h in enumerate(histories):
        require(
            len(h) == depth and run(machine, 0, [0] * (fill - depth) + list(h))[1] == j,
            "unreachable representative",
        )
    responses = {tuple(run(machine, j, w)[0] for w in machine["separators"]) for j in range(size)}
    require(len(responses) == size, "states have no exhibited separating continuation")
    return size * (size - 1) // 2


def compare(reference, candidate, minimal=True):
    """Check a proposed data table independently of its state numbering.

    Each row is indexed by the input symbol. Each entry is [alarm, next].
    Invalid startup outputs are ignored. At fill, require equal outputs on
    every later edge of every reachable synchronized state pair.
    """
    width = len(reference["table"][0])
    table = candidate["table"]
    start = candidate["initial"]
    require(type(start) is int and 0 <= start < len(table), "bad initial state")
    for row in table:
        require(len(row) == width, "wrong candidate alphabet")
        for y, q in row:
            require(
                type(y) is int and y in (0, 1) and type(q) is int and 0 <= q < len(table), "bad row"
            )

    def pairs(q, r):
        return zip(reference["table"][q], table[r], strict=True)

    active = {(reference["initial"], start)}
    for _ in range(reference["fill"]):
        active = {(n, m) for q, r in active for (_, n), (_, m) in pairs(q, r)}
    todo = list(active)
    while todo:
        q, r = todo.pop()
        for letter, ((a, n), (b, m)) in enumerate(pairs(q, r)):
            require(a == b, f"different output at states {(q, r)} on letter {letter}")
            if (n, m) not in active:
                todo.append((n, m))
                active.add((n, m))
    count = len({r for q, r in active})
    require(not minimal or count == reference["states"], "equivalent but nonminimal data table")
    return count


def build(case):
    obj = qualified(case) if case["name"] == "qualify64" else exhaustive(case)
    obj["pairs"] = audit(case, obj)
    compare(obj, obj)
    return obj


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--out", type=Path, help="fresh output directory for detector inputs and reference tables"
    )
    ap.add_argument(
        "--candidate", type=Path, help="check a JSON array of name, initial and table records"
    )
    args = ap.parse_args()
    inputs = cases()
    machines = [build(case) for case in inputs]
    if args.candidate:
        lookup = {m["name"]: m for m in machines}
        proposed = json.loads(args.candidate.read_text())
        require(isinstance(proposed, list) and proposed, "empty comparison")
        for candidate in proposed:
            size = compare(lookup[candidate["name"]], candidate)
            print(candidate["name"], "equivalent and minimal at", size, "reachable data states")
    if args.out:
        args.out.mkdir(parents=True)
        for path, items in (("cases.json", inputs), ("oracle.json", machines)):
            (args.out / path).write_text(json.dumps(items, separators=(",", ":")) + "\n")
    print("name  depth  fill  raw_bits  immediate_classes  states  data_bits  saved_bits  pairs")
    for m in machines:
        print(
            *(
                m[k]
                for k in (
                    "name",
                    "depth",
                    "fill",
                    "raw_bits",
                    "current_classes",
                    "states",
                    "data_bits",
                    "saved_bits",
                    "pairs",
                )
            )
        )
