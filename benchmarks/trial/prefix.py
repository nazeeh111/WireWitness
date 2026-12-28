"""Independent small-machine search and scaling controls for all-length reading bounds."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import sys
import time
import tracemalloc
from collections import Counter, deque
from itertools import permutations, product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import proof as native
from wirewitness import trial_cover, trial_separation
from wirewitness.common import Budget, canonical, digest, parse_json
from wirewitness.spec import require
from wirewitness.trial_claims import cover_bound
from wirewitness.trial_model import Campaign

# Fixed before measuring. A branch with no returned certificate must
# retain the cheaper pairwise lower bound, including on replay.
WINDOWS = (
    (3, 2),
    (5, 2),
    (7, 2),
    (9, 2),
    (11, 2),
    (13, 2),
    (15, 2),
    (6, 3),
    (7, 3),
    (8, 3),
    (9, 3),
    (10, 3),
    (12, 3),
    (8, 4),
    (10, 5),
    (13, 6),
    (32, 2),
)
RESULT = Path(__file__).with_name("prefix.json")


def alternatives():
    """All functions on two pins, or every signed cube plus constant false."""
    cubes = {0}
    for term in product((0, 1, None), repeat=2):
        cubes.add(
            sum(
                1 << w
                for w in range(4)
                if all(b is None or w >> i & 1 == b for i, b in enumerate(term))
            )
        )
    return {"boolean": list(range(16)), "cube": sorted(cubes)}


def explicit(arcs, tables, ref, *, direct=True):
    """Simulate a separate sticky bit per possible table. No disagreement groups.

    Reach all joint histories, including reference-high ones, with a queue.
    A second breadth-first search takes unions of the eliminated tables.
    Sample sites can be concatenated by inserting resets at no reading cost.
    """
    who = [t for t in tables if t != ref] + [ref]
    goal = (1 << (len(who) - 1)) - 1
    signals = [sum(((t >> w) & 1) << i for i, t in enumerate(who)) for w in range(4)]
    sites = set()
    visited = {(0, 0)}
    todo = deque(visited)
    while todo:
        state, levels = todo.popleft()
        for word, dest in arcs[state]:
            pins = signals[word]
            after = levels | pins
            for outputs in (pins, after) if direct else (after,):
                sites.add((~outputs if outputs > goal else outputs) & goal)
            pair = dest, after
            if pair not in visited:
                visited.add(pair)
                todo.append(pair)
    todo = deque([(0, 0)])
    seen = {0}
    while todo:
        excluded, cost = todo.popleft()
        if excluded == goal:
            return cost
        for mask in sites:
            joined = excluded | mask
            if joined not in seen:
                seen.add(joined)
                todo.append((joined, cost + 1))
    return None


def graphs():
    for nexts in product(range(2), repeat=4):
        if nexts[:2] != (0, 0):
            for labels in permutations(range(4)):
                yield "machine", [[(labels[i], nexts[i]) for i in (2 * s, 2 * s + 1)] for s in (0, 1)]
    # Two setup slots, any nonempty dictionary of requests in each.
    # Require all four words reachable. Code 3 repeats after expiry.
    for a, b in product(range(1, 16), repeat=2):
        if (a | b) & 7 == 7:
            yield (
                "window",
                [
                    [(w, 1) for w in range(4) if a >> w & 1],
                    [(w, 2) for w in range(4) if b >> w & 1],
                    [(3, 2)],
                ],
            )


def small(questions):
    totals = {}
    checks = hashlib.sha256()
    tables = alternatives()
    for name, arcs in graphs():
        for family, fs in tables.items():
            counts = totals.setdefault(name + "/" + family, Counter())
            for ref in fs:
                optimum = explicit(arcs, fs, ref)
                moves = [
                    (s, w, (ref >> w) & 1, t, j)
                    for s, row in enumerate(arcs)
                    for j, (w, t) in enumerate(row)
                ]
                c = Campaign(2, [0], moves, family)
                price = trial_separation.check(c, trial_separation.choose(c))
                # Deliberately request every nontrivial prefix certificate,
                # even if the faster pair bound already sufficed.
                proof = trial_cover.propose(c, 1, Budget())
                doc = trial_cover.check(c, proof) if proof else None
                lower = doc.lower if doc else 1
                if doc and lower > price:
                    questions.append(cover_bound(c, doc))
                require(lower == optimum and price <= lower, f"{arcs} {family} {ref}")
                counts["cases"] += 1
                counts["nontrivial"] += int(proof is not None)
                counts["improved"] += int(lower > price)
                checks.update(canonical([arcs, family, ref, price, lower, proof]))
    # Changing the raw allowance can change the total optimum for conjunctions.
    split = [[(0, 1), (1, 2)], [(3, 1)], [(2, 2)]]
    free = explicit(split, tables["cube"], 8)
    sticky = explicit(split, tables["cube"], 8, direct=False)
    require((free, sticky) == (2, 3), "Lost the direct-access counterexample")
    return {"families": totals, "sha256": checks.hexdigest(), "cube_split": [free, sticky]}


def window(banks, slots):
    # All requests are reachable until the setup window expires.
    moves = [(s, w, int(w == banks), s + 1, w) for s in range(slots) for w in range(banks + 1)] + [
        (slots, banks, 1, slots, 0)
    ]
    return Campaign(banks.bit_length(), [0], moves, "boolean")


def evaluate(c, old, questions=None):
    """Extra host work, including generation of the fixed Rattle question."""
    proof = trial_cover.propose(c, old, Budget())
    if proof is None:
        return {"lower": old, "strengthened": False}
    doc = trial_cover.check(c, proof)
    question = cover_bound(c, doc)
    if questions is not None:
        questions.append(question)
    values = list(question.seeds)
    require(2 not in values, "Expected a closed question")
    for a, b in question.gates:
        values.append(1 - (values[a] & values[b]))
    require(values[question.root] == 0, "False host check")
    return {
        "lower": doc.lower,
        "strengthened": True,
        "bytes": len(canonical(proof)),
        "gates": len(question.gates),
        "questions_sha256": question.summary()["sha256"],
        "prefix_masks": sum(map(len, doc.frontier.values())),
        "menu": len(doc.menu),
        "residual_rows": sum(map(len, doc.layers)),
    }


def measure(repeat, questions):
    rows = []
    for n, slots in WINDOWS:
        c = window(n, slots)
        old = trial_separation.check(c, trial_separation.choose(c))
        # One test for the positive code, and at least ceil(n/slots)
        # for the n zero codes. Partitioning requests attains it.
        exact = 1 + (n + slots - 1) // slots
        sample = evaluate(c, old, questions)
        require(old == 2 and sample["lower"] in (old, exact), "Window bound mismatch")
        row = {"banks": n, "slots": slots, "packing": old, "exact": exact, **sample}
        if repeat:
            ns = []
            for _ in range(repeat):
                start = time.perf_counter_ns()
                result = evaluate(c, old)
                ns.append(time.perf_counter_ns() - start)
                require(result == sample, "Nondeterministic certificate")
            tracemalloc.start()
            try:
                result = evaluate(c, old)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            require(result == sample, "Memory run changed the result")
            row["timing_ns"] = ns
            row["peak_python_bytes"] = peak
        rows.append(row)
    return rows


def closed(questions, run):
    """One fixed leaf per question. Bind the bytes even on a portable audit."""
    trees = [[0] for _ in questions]
    transcript = native.frame(questions, trees)
    receipt = {"count": len(questions), "bytes": len(transcript), "sha256": digest(transcript)}
    if run:
        answer = native.check(questions, trees, timeout=180)
        require(
            answer.replay_hash and answer.transcript_hash == receipt["sha256"],
            "Both Rattle programs must close the same bytes",
        )
        print("Native check and replay", receipt, answer.kernel_hash, answer.replay_hash)
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, help="record new timings in a fresh file")
    p.add_argument("--audit", type=Path, default=RESULT)
    p.add_argument(
        "--native", action="store_true", help="check all improved bounds with both Rattle programs"
    )
    args = p.parse_args()
    questions = []
    report = {"small": small(questions), "windows": measure(7 if args.out else 0, questions)}
    report["transcript"] = closed(questions, args.native or args.out is not None)
    if args.out:
        report["host"] = [sys.platform, platform.machine(), platform.python_version()]
        with args.out.open("x") as stream:
            stream.write(json.dumps(report, sort_keys=True, indent=2) + "\n")
    else:
        original = parse_json(args.audit.read_text())
        host = original.pop("host")
        require(len(host) == 3 and all(type(x) is str and x for x in host), "Missing host details")
        for row in original["windows"]:
            times = row.pop("timing_ns")
            peak = row.pop("peak_python_bytes")
            require(
                len(times) == 7 and all(type(x) is int and x > 0 for x in [*times, peak]), "Bad run"
            )
        require(canonical(original) == canonical(report), "Changed reading cover benchmark")
    print(report["small"])
    for row in report["windows"]:
        timing = f"{statistics.median(row['timing_ns']) / 1e6:.3f} ms" if args.out else ""
        print(row["banks"], row["slots"], row["lower"], row["exact"], timing)


if __name__ == "__main__":
    main()
