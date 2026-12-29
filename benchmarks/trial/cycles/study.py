"""Check an experimental stress graph with the unchanged Rattle protocol."""

import argparse
import json
import subprocess
import time
from pathlib import Path

from burst import bounds, build, pairs, propose
from seeds import cases, distinct_bound

from wirewitness import proof, replay, trial_claims, trial_readings, trial_separation
from wirewitness.common import Budget, Error, canonical, digest


def one(n, native):
    c = pairs(n)
    d = propose(c)
    clocks, reads = bounds(c, d)
    steps = build(c, d)
    assert steps and not any(s and s["raw"] for s in steps)
    assert sum(1 for s in steps if s is None) == (n + 2) // 3
    packing = trial_separation.choose(c)
    assert trial_separation.check(c, packing) == 2
    b = Budget(90, max_calls=0)
    examples = trial_readings.apply(c, steps, trial_readings.propose(c, steps, b))
    assert clocks == n + 1 + (n + 2) // 3 and reads == 1 + (n + 2) // 3
    assert len(steps) == clocks and len(examples) == reads
    qs = [
        trial_claims.passes(c, steps),
        trial_claims.witnesses(c, steps, examples),
        trial_claims.separation(c, packing),
        distinct_bound(c, d, reads, clocks),
    ]
    assert qs[0].seeds.count(2) == n + 1
    row = {
        "n": n,
        "states": len(c.nodes),
        "moves": len(c.moves),
        "clocks": clocks,
        "reads": reads,
        "gates": [len(q.gates) for q in qs],
        "labels": len(c.table),
        "drive": digest(canonical(steps)),
    }
    if native:
        start = time.monotonic_ns()
        trees = proof.check(qs, timeout=300)
        elapsed = time.monotonic_ns() - start
        assert trees[1:] == [[0]] * 3 and trees.replay_hash
        data = proof.frame(qs, trees)
        row.update(
            ns=elapsed,
            bytes=len(data),
            digest=digest(data),
            leaves=(len(trees[0]) + 2) // 3,
            kernel=trees.kernel_hash,
            replay=trees.replay_hash,
        )
    return row


def negatives(n):
    tested = 0
    for i, q in enumerate(cases(n)):
        try:
            proof.check([q], timeout=90)
        except Error as exc:
            if not i or "did not close" not in str(exc):
                raise
        else:
            assert not i, "Accepted invalid price claim"
        code = subprocess.run(
            [replay.executable(proof.executable())],
            input=proof.frame([q], [[0]]),
            capture_output=True,
            check=False,
            timeout=90,
        )
        assert code.returncode == int(i > 0) and not code.stdout and not code.stderr
        tested += int(i > 0)
    assert tested == 6
    return tested


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--native", action="store_true")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    table = []
    for n in [4, 6, 10, 12, 16, 32, 64, 126] if args.native else [4, 6, 10]:
        row = one(n, args.native)
        print(row, flush=True)
        table.append(row)
    out = {"cases": table}
    if args.native:
        out["negative_checks"] = sum(negatives(n) for n in (4, 10, 32))
        print("Rejected in both programs:", out["negative_checks"])
    if args.out:
        with args.out.open("x") as f:
            json.dump(out, f, indent=2, sort_keys=True)


if __name__ == "__main__":
    main()
