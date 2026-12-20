"""Certify the requests LUT4 obstructions using the native WireWitness checker."""

import argparse
import sys
from itertools import combinations, permutations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import proof
from wirewitness.common import canonical, digest, parse_json
from wirewitness.obligations import Network
from wirewitness.spec import require

TABLE = ROOT / "docs/evidence/channel/requests/bundle/channel.json"


def some(n, choices):
    return n.inv(n.all(n.inv(c) for c in choices))


def fits(n, rows):
    """A single LUT can depend only on a projection of at most four pins.

    Last column is the desired bit. For each four-pin choice, retain a small
    set of opposing pairs. Omitting a pair only makes fitting easier. Rattle
    rechecks both the output disparity and the input equality of every witness.
    """

    def difference(a, b):
        if a == b:
            return 0
        if 2 not in (n.seeds[a], n.seeds[b]):
            return n.seeds[a] ^ n.seeds[b]
        return min(a, b), max(a, b)

    pairs = []
    for a, b in combinations(rows, 2):
        delta = [difference(x, y) for x, y in zip(a, b, strict=True)]
        if delta[-1]:
            pairs.append((a, b, delta))

    choices = []
    for pins in combinations(range(len(rows[0]) - 1), 4):
        seen = set()
        clashes = []
        for a, b, delta in pairs:
            support = frozenset(delta[j] for j in pins if delta[j])
            if 1 in support or (support, delta[-1]) in seen:
                continue
            seen.add((support, delta[-1]))
            agree = n.all(n.inv(n.xor(a[j], b[j])) for j in pins if a[j] != b[j])
            clashes.append(n.land(agree, n.xor(a[-1], b[-1])))
        choices.append(n.inv(some(n, clashes)))
    return some(n, choices)


def problem(table):
    rows = table["rows"]
    require(
        [len(table[k]) for k in ("sender", "side", "events")] == [5, 3, 3]
        and len(rows) == 256
        and all(
            type(x) is type(y) is type(e) is int and (x, y) == divmod(i, 8) and 0 <= e < 8
            for i, (x, y, e) in enumerate(rows)
        ),
        "Expected the full 5+3 to 3 requests table",
    )
    # A class is the full response vector across all eight receiver words.
    response = [tuple(e for _, _, e in rows[i : i + 8]) for i in range(0, 256, 8)]
    reps = [response.index(v) for v in dict.fromkeys(response)]
    require(len(reps) == 4, "Expected four response classes")
    group = [reps.index(response.index(v)) for v in response]
    event_bits = range(3)
    inputs = {f"label{j}": 2 for j in range(8)}
    inputs.update({f"e{i}.{k}": (e >> k) & 1 for i, (_, _, e) in enumerate(rows) for k in event_bits})
    n = Network(inputs)
    labels = [[n.wire[f"label{j}"] for j in (2 * i, 2 * i + 1)] for i in range(4)]
    events = [[n.wire[f"e{i}.{k}"] for k in event_bits] for i in range(256)]

    def different(a, b):
        return some(n, (n.xor(x, y) for x, y in zip(a, b, strict=True)))

    def witness(a, b):
        for i, j in zip(a, b, strict=True):
            if n.seeds[i] != n.seeds[j]:
                return n.xor(i, j)
        return 0

    vectors = [[b for row in events[i : i + 8] for b in row] for i in range(0, 256, 8)]
    facts = [
        n.inv(different(vectors[x], vectors[reps[g]])) for x, g in enumerate(group) if x != reps[g]
    ]
    facts.extend(witness(vectors[a], vectors[b]) for a, b in combinations(reps, 2))
    columns = list(zip(*events, strict=True))
    facts.extend(witness(a, b) for a, b in combinations(columns, 2))
    # Every raw event needs every input. Find one pin-flip witness per dependency.
    for col in columns:
        for bit in range(8):
            facts.append(witness(col, [col[i ^ (1 << bit)] for i in range(256)]))

    def bits(x, width):
        return [(x >> j) & 1 for j in range(width)]

    distinct = n.all(different(a, b) for a, b in combinations(labels, 2))
    direct_tx = [fits(n, [bits(x, 5) + [labels[g][k]] for x, g in enumerate(group)]) for k in range(2)]
    samples = [
        (labels[g] + bits(y, 3), events[8 * x + y]) for g, x in enumerate(reps) for y in range(8)
    ]
    first = [fits(n, [pins + [e[k]] for pins, e in samples]) for k in event_bits]
    chain = [
        n.land(first[i], fits(n, [pins + [e[i], e[j]] for pins, e in samples]))
        for i, j in permutations(event_bits, 2)
    ]
    counterexample = n.land(distinct, some(n, direct_tx + chain))
    # Rattle must show this violation is false for every assignment of the labels.
    return n.problem("Memory channel LUT4 obstructions", n.nand(n.all(facts), n.inv(counterexample)))


def load():
    table = parse_json(TABLE.read_text())
    binding = parse_json((ROOT / "integration/channel/results.json").read_text())
    require(
        binding["native_replay"]
        and binding["experiments"]["requests"]["inputs"] == digest(canonical(table)),
        "Unrecognized table",
    )
    return table


def certify(table, saved=None):
    question = problem(table)
    table_hash = digest(canonical(table))
    trees = None
    if saved is not None:
        require(isinstance(saved, dict) and "tree" in saved, "Malformed requests LUT4 certificate")
        require(saved.get("table_sha256") == table_hash, "Certificate and table differ")
        producer = saved.get("kernel_sha256")
        require(
            isinstance(producer, str)
            and len(producer) == 64
            and all(c in "0123456789abcdef" for c in producer),
            "Invalid checker digest",
        )
        trees = [saved["tree"]]
    # Even a full binary case split on the eight label bits has only 511 nodes.
    answers = proof.check([question], trees, limit=511, timeout=180)
    result = {
        "format": "wirewitness.requests-lut4/1",
        "table_sha256": table_hash,
        "kernel_sha256": answers.kernel_hash,
        "transcript_sha256": answers.transcript_hash,
        "tree": answers[0],
    }
    if saved is not None:
        # As in engine.verify_artifacts, the producer's binary hash is historical metadata.
        require(
            canonical({**result, "kernel_sha256": producer}) == canonical(saved),
            "Different native receipt",
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    saved = None
    if args.replay:
        saved = parse_json(args.replay.read_text())
        require(saved is not None, "Missing requests LUT4 certificate")
    result = certify(load(), saved)
    if args.out:
        with args.out.open("xb") as f:
            f.write(canonical(result))
    print("Rattle closed the requests LUT4 obstructions with checker", result["kernel_sha256"])
    print("By the gate ordering argument, TX needs >=3 LUTs, RX >=4 and raw RX >=5.")


if __name__ == "__main__":
    main()
