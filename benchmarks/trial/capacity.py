"""Independent finite oracle, constructive drives and native graph certificates."""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
import tracemalloc
from collections import Counter, deque
from hashlib import sha256
from pathlib import Path

from prefix import WINDOWS, explicit, graphs, window

from wirewitness import proof, trial_capacity, trial_claims, trial_readings, trial_separation
from wirewitness.common import Budget, canonical, digest, parse_json
from wirewitness.spec import require
from wirewitness.trial_model import Campaign
from wirewitness.trial_search import _simple

RESULT = Path(__file__).with_suffix(".json")


def clocks(arcs, ref):
    """Exact time for all direct allowances on the four-word corpus.

    A bit is one whole Boolean alarm. Track all 16 latches, even those
    already ruled out. Read every settled latch for free. Optionally pay
    to read the pre-edge pin. A fifth paid read could only repeat a word.
    """
    columns = [sum(1 << f for f in range(16) if f >> w & 1) for w in range(4)]
    full = (1 << 16) - 1

    def agree(outputs):
        return outputs if outputs >> ref & 1 else full ^ outputs

    # Distance one includes the first reset. A later reset preserves knowledge.
    optimum = [None] * 5
    queue = deque([(0, 0, full ^ (1 << ref), 0, 1)])
    seen = set()
    while queue:
        s, latched, alive, paid, count = queue.popleft()
        key = s, latched, alive, paid
        if key in seen or optimum[paid] is not None:
            continue
        seen.add(key)
        if not alive:
            for i in range(paid, 5):
                if optimum[i] is None:
                    optimum[i] = count
            continue
        queue.append((0, 0, alive, paid, count + 1))
        for w, t in arcs[s]:
            now = columns[w] | latched
            rest = alive & agree(now)
            queue.append((t, now, rest, paid, count + 1))
            direct = rest & agree(columns[w])
            if paid < 4 and rest != direct:
                queue.append((t, now, direct, paid + 1, count + 1))
    return optimum


def corpus():
    counts = Counter()
    checks = sha256()
    for kind, arcs in graphs():
        for ref in range(16):
            moves = [
                (s, w, (ref >> w) & 1, t, i)
                for s, row in enumerate(arcs)
                for i, (w, t) in enumerate(row)
            ]
            c = Campaign(2, [0], moves, "boolean")
            target = explicit(arcs, range(16), ref)
            packed = trial_separation.check(c, trial_separation.choose(c))
            rec = trial_capacity.propose(c, 0, Budget())
            estimate = trial_capacity.check(c, rec).lower if rec else 1
            require(max(packed, estimate) <= target, "Reading bound exceeds explicit optimum")
            counts["cases"] += 1
            counts["issued"] += int(rec is not None)
            counts["improved"] += int(estimate > packed)
            counts["weaker"] += int(estimate < packed)
            counts["loose"] += int(max(estimate, packed) < target)
            bounds = []
            optima = clocks(arcs, ref)
            require(
                next(i for i, v in enumerate(optima) if v is not None) == len(c.missing),
                "Direct price",
            )
            if rec and rec["cap"] > 1:
                for cap, length in enumerate(optima):
                    if length is None:
                        continue
                    plan = {"allowance": cap, "raw_cover": []}
                    result, lower = trial_capacity.scale_clock(c, plan, 1, rec)
                    if "scale" in result:
                        require(lower <= length, "Clock bound exceeds explicit optimum")
                        counts["clock_bounds"] += 1
                        counts["clock_tight"] += int(lower == length)
                        bounds.append([cap, lower])
            checks.update(canonical([kind, arcs, ref, target, packed, rec, optima, bounds]))
    return {**counts, "sha256": checks.hexdigest()}


def shortcuts():
    # 42 triples offered twice, with nine faster ways to skip ahead.
    moves = [
        (s, (3 * s + (u if u < 3 else u * 13)) % 126, 0, min(84, s + (1 if u < 3 else u)), u)
        for s in range(84)
        for u in range(12)
    ]
    return Campaign(7, [0], [*moves, (84, 126, 1, 0, 0)], "boolean")


def construct(c, packing):
    budget = Budget(120, max_calls=0)
    result = trial_capacity.attain(c, len(packing["groups"]), budget, 0)
    require(result is not None, "No matching constructive schedule")
    route, bound, rec = result
    doc = trial_capacity.check(c, rec)
    steps = c.play(route["path"])
    readings = trial_readings.apply(c, steps, trial_readings.propose(c, steps, budget))
    require(not any(x and x["raw"] for x in steps), "Unexpected direct access")
    require(len(readings) == doc.lower and len(steps) == bound, "Bounds missed the schedule")
    questions = [
        trial_claims.passes(c, steps),
        trial_claims.witnesses(c, steps, readings),
        trial_claims.separation(c, packing),
        trial_claims.clock_question(c, route, bound),
        trial_claims.capacity_bound(c, doc),
    ]
    return {
        "readings": doc.lower,
        "clocks": bound,
        "scale": route["scale"],
        "debit": route["weight"],
        "price_bytes": len(canonical(rec)),
        "gates": [len(q.gates) for q in questions],
        "drive_sha256": digest(canonical(steps)),
    }, questions


def inspect(c, prior, record, native):
    pack = trial_separation.choose(c)
    baseline = trial_separation.check(c, pack)
    simple = c.play(_simple(c, []))
    details, qs = construct(c, pack)
    row = {
        "words": len(c.table),
        "moves": len(c.moves),
        "simple_clocks": len(simple),
        "packing": baseline,
        **details,
    }
    if len(c.table) == 127:
        require((row["readings"], row["clocks"]) == (3, 129), "Shortcut witness changed")
    else:
        n, slots = len(c.table) - 1, len(c.quiet) - 1
        exact = 1 + (n + slots - 1) // slots
        require(
            row["readings"] == exact and row["clocks"] == n + exact and row["debit"] == 0,
            "Setup window formula changed",
        )
        row.update(banks=n, slots=slots)
    if record:
        # Warm first call above. Do not include allocation tracing in timings.
        times = []
        for _ in range(7):
            start = time.perf_counter_ns()
            repeated = construct(c, pack)
            times.append(time.perf_counter_ns() - start)
            require(repeated[0] == details, "Changed constructive test")
            del repeated
        tracemalloc.start()
        try:
            repeated = construct(c, pack)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        require(repeated[0] == details, "Changed memory run")
        del repeated
        start = time.perf_counter_ns()
        answer = proof.check(qs, timeout=180)
        elapsed = time.perf_counter_ns() - start
        require(answer.replay_hash and answer[1:] == [[0]] * 4, "Missing native closure")
        trees = list(answer)
        row.update(timing_ns=times, peak_python_bytes=peak, native_ns=elapsed)
    else:
        times = prior.pop("timing_ns")
        require(
            len(times) == 7
            and all(
                type(v) is int and v > 0
                for v in [*times, prior.pop("native_ns"), prior.pop("peak_python_bytes")]
            ),
            "Bad measurements",
        )
        trees = [prior["tree"], *([[0]] * 4)]
        require(proof.valid_tree(qs[0], trees[0]), "Bad recorded tree")
        if native:
            answer = proof.check(qs, trees, timeout=180)
            require(answer.replay_hash, "Missing native replay")
    data = proof.frame(qs, trees)
    row.update(tree=trees[0], transcript_sha256=digest(data), transcript_bytes=len(data))
    if record or native:
        require(answer.transcript_hash == row["transcript_sha256"], "Changed native transcript")
    if not record:
        require(canonical(prior) == canonical(row), "Changed trial measurement")
    median = f" {statistics.median(times) / 1e6:.2f} ms" if record else ""
    print(
        row["words"],
        row["moves"],
        len(simple),
        row["clocks"],
        row["readings"],
        row["gates"],
        median,
        flush=True,
    )
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="record new timings with both native programs")
    parser.add_argument("--audit", type=Path, default=RESULT)
    parser.add_argument("--native", action="store_true", help="check every archived graph transcript")
    args = parser.parse_args()
    record = args.out is not None
    saved = None if record else parse_json(args.audit.read_text())
    cases = [window(*case) for case in WINDOWS] + [shortcuts()]
    small = corpus()
    print(small, flush=True)
    if not record:
        require(
            set(saved) == {"host", "small", "trials"}
            and len(saved["host"]) == 3
            and all(type(x) is str and x for x in saved["host"])
            and len(saved["trials"]) == len(cases)
            and canonical(saved["small"]) == canonical(small),
            "Unexpected corpus",
        )
    rows = [
        inspect(c, None if record else saved["trials"][i], record, args.native)
        for i, c in enumerate(cases)
    ]
    if record:
        report = {
            "host": [sys.platform, platform.machine(), platform.python_version()],
            "small": small,
            "trials": rows,
        }
        with args.out.open("x") as stream:
            stream.write(json.dumps(report, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
