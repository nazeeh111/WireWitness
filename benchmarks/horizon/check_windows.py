"""Differential check of price, shortest lookback and the cuts for both.

Run with python3 benchmarks/horizon/check_windows.py. No EDA or native replay.
"""
# SPDX-License-Identifier: Apache-2.0

import json
import sys
from collections import Counter, defaultdict
from itertools import combinations, pairwise, product
from pathlib import Path
from random import Random

from windows import Windows

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from wirewitness.common import Budget
from wirewitness.horizon_graph import discover
from wirewitness.horizon_witness import history_depth, truncate
from wirewitness.plant import Plant, last_sample


class Table:
    independent = 0
    mask = Plant.mask

    def __init__(self, rows, initial, free, groups, costs):
        # The optimizer expects exactly the independently reachable states.
        reached = set(initial)
        for _ in rows:
            reached |= {t for s, _, _, t in rows if s in reached}
        ids = {s: i for i, s in enumerate(sorted(reached))}
        self.initial = [ids[s] for s in initial]
        self.states = range(len(ids))
        self.free, self.groups, self.costs = free, groups, costs
        self.moves = [(ids[s], v, b, ids[t], i) for i, (s, v, b, t) in enumerate(rows) if s in ids]
        self.out = defaultdict(list)
        for i, row in enumerate(self.moves):
            self.out[row[0]].append(i)


def cases():
    # 37 outgoing sets per state, three reset images and two visibility masks.
    choices = [c for k in range(3) for c in combinations(product(range(2), repeat=3), k)]
    for a, b, start, free in product(choices, choices, ([0], [1], [0, 1]), (0, 1)):
        rows = [(s, *v) for s, out in enumerate((a, b)) for v in out]
        yield "tiny", Table(rows, start, free, [], [])
    for i in range(256):
        rng = Random(173300 + i)
        n, k = rng.randint(2, 5), rng.randint(2, 5)
        costs = [rng.randint(1, 4) for _ in range(k)]
        groups = [1 << j for j in range(k)]
        if i % 3 == 0:
            groups.append(rng.randrange(1, 1 << k))
            costs.append(rng.randint(1, 7))
        rows = []
        for s in range(n):
            start = s + 1 if i % 4 == 1 else 0
            if start < n:
                for _ in range(rng.randint(1, 4)):
                    rows.append((s, rng.randrange(2 << k), rng.randrange(2), rng.randrange(start, n)))
        rng.shuffle(rows)
        yield (
            "weighted",
            Table(rows, [0] if i % 3 == 0 else range(n), 1 << k if i % 4 else 0, groups, costs),
        )


def edge(p, row, h, d, counts):
    mark, pre, post = row["mark"], row["past_loop_end"], row["loop"]
    bad, clear = ([p.moves[j] for j in row[key]] for key in ("bad", "clear"))
    size = len(bad)
    assert size == len(clear) and (bad[mark][2], clear[mark][2]) == (1, 0)
    for path in (bad, clear):
        assert all(a[3] == b[0] for a, b in pairwise(path))
        if h == "finite" or h > mark:
            assert pre is not None and 0 < pre <= mark and path[0][0] == path[pre][0]
        if d is None or mark + d >= size:
            assert post is not None and mark < post < size and path[-1][3] == path[post][0]
    # Repeating a full lap never adds another differing pin.
    left = 0 if h == "finite" else max(0, mark - h)
    right = size if d is None else min(size, mark + d + 1)
    counts["clip_left"] += left > 0
    counts["clip_right"] += right < size
    diff = 0
    for i in range(left, right):
        diff |= bad[i][1] ^ clear[i][1]
    assert not diff & p.free
    ids = [j for j, g in enumerate(p.groups) if diff & g]
    assert ids == truncate(p, row, d, history=h)["different"]
    return sum(1 << j for j in ids)


def pay(p, w, rows, data, h, d, claim, counts):
    cuts = [edge(p, rows[j], h, d, counts) for j in data["pairs"]]
    counts["cuts"] += len(cuts)
    for m in w.masks:
        if claim is None or w.prices[m] < claim:
            assert any(not cut & m for cut in cuts)
    if data["charges"] is not None:
        load = [0] * len(p.costs)
        total = 0
        for j, amount in data["charges"]:
            assert amount > 0 and cuts[j]
            total += amount
            for k in range(len(load)):
                if cuts[j] >> k & 1:
                    load[k] += amount
        assert total >= claim and all(x <= y for x, y in zip(load, p.costs, strict=True))
        counts["packed"] += 1


def check(p, counts):
    w = Windows(p.moves, p.initial, p.free, p.groups, p.costs)
    last = last_sample(p)
    if last == -1:
        assert w.best(0)[0] == "empty"
        counts["empty"] += 1
        return
    record = discover(p, Budget(), lookback="finite")
    rows, bands = record["witnesses"], record["bands"]
    starts = [b["start"] for b in bands]
    assert starts[0] == 0 and starts == sorted(set(starts))
    if last is not None:
        assert starts == list(range(last + 1)) and w.best(last + 1)[0] == "empty"
    previous = None
    for i, b in enumerate(bands):
        start = b["start"]
        end = starts[i + 1] - 1 if i + 1 < len(bands) else last
        choice = b["selected"]
        assert choice is None or choice == sorted(set(choice))
        mask = None if choice is None else sum(1 << j for j in choice)
        price = None if mask is None else w.prices[mask]
        depth = None if mask is None else history_depth(b["ranks"])
        if i and last is None and p.groups:
            assert previous != (price, depth)
            counts["history_changes" if price == previous[0] else "price_changes"] += 1
        previous = price, depth
        # Beyond the final fixed point the reference repeats its last column.
        stop = max(w.dcap, start) + 1 if end is None else end
        for d in range(start, stop + 1):
            cost, h, ties = w.best(d)
            assert cost != "empty" and (cost, h) == ("hidden" if price is None else price, depth)
            assert (mask is None and not ties) or mask in ties
            counts["deadlines"] += 1
        pay(p, w, rows, b, "finite" if last is None else last - start, end, price, counts)
        if depth:
            short = b["shorter"]
            pay(p, w, rows, short, depth - 1, end, None if short["hidden"] else price + 1, counts)
            counts["secondary"] += 1
        counts["bands"] += 1


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    counts = Counter()
    for kind, p in cases():
        counts[kind] += 1
        try:
            check(p, counts)
        except Exception as exc:
            raise AssertionError((kind, counts[kind], p.moves)) from exc
    assert counts["tiny"] == 8214 and counts["weighted"] == 256
    assert all(counts[k] for k in ("clip_left", "clip_right", "price_changes", "history_changes"))
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    main()
