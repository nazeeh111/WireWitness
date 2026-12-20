#!/usr/bin/env python3
"""Exhaustive differential test on partial words, including terminal states."""

import sys
from collections import Counter
from itertools import combinations, product
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from wirewitness.hindsight import Sweep
from wirewitness.scan_transfer import Transfers


def oracle(moves, initial, trace):
    # Enumerate entire edge sequences. A finite path is legal at its own
    # end even if the last state cannot consume one more sample.
    live = [(i, ()) for i in (0, 1) if initial >> i & 1]
    online, paths, ends = [], [], [[i, i] for i in range(len(trace))]
    for j, (mask, value) in enumerate(trace):
        live = [
            (d, (*path, k))
            for q, path in live
            for k, (s, w, _, d, _) in enumerate(moves)
            if s == q and w & mask == value
        ]
        if not live:
            return j, online, None, paths
        paths.append([path for _, path in live])
        online.append(sum(1 << b for b in {moves[path[-1]][2] for _, path in live}))
        for _, path in live:
            for i, k in enumerate(path):
                ends[i][moves[k][2]] = j + 1
    return None, online, list(map(tuple, ends)), paths


def check(tables, moves, initial, trace, counts):
    ref, online, ends, paths = oracle(moves, initial, trace)
    result = Sweep(tables, trace, initial)
    assert ref == result.conflict
    assert list(result.online) == online + [0] * (len(trace) - len(online))
    if ref is not None:
        assert not any(result.final) and result.ends == [None] * len(trace)
        counts["inconsistent"] += 1
        return
    assert result.ends == ends
    for i, (clear, bad) in enumerate(ends):
        end = min(clear, bad)
        if end == len(trace):
            counts["ambiguous"] += 1
            assert result.final[i] == 3 and result.decided(i) is None
        else:
            assert result.final[i] == (1 if bad < clear else 2) and result.decided(i) == end
            counts["delayed" if end > i else "immediate"] += 1
        if end == i:
            assert result.explain(i) is None
            continue
        detail = result.explain(i)
        by_event = [[path for path in paths[end - 1] if moves[path[i]][2] == b] for b in (0, 1)]
        assert detail["end"] == end and by_event[0] and by_event[1]
        for b, key in enumerate(("clear", "failure")):
            assert tuple(detail[key]) in by_event[b]
        # Check each missing sample against every compatible path, not a
        # selected pair. One differing pair is not sufficient.
        readings = set()
        for j, (m, _) in enumerate(trace[:end]):
            if not m:
                zero, one = [{moves[path[j]][1] for path in side} for side in by_event]
                if not zero.intersection(one):
                    readings.add((j, 0, next(iter(one))))
        actual = {(x["sample"], x["pin"], x["failure_if"]) for x in detail["nearest"]}
        assert readings == actual and detail["single_reads"] == len(readings)
        counts["single_read_targets"] += bool(readings)


def compare():
    counts = Counter()
    arcs = [(*edge, 0) for edge in product(range(2), repeat=4)]
    examples = list(product(((0, 0), (1, 0), (1, 1)), repeat=3))
    for k in range(5):
        for moves in combinations(arcs, k):
            counts["graphs"] += 1
            tables = Transfers(SimpleNamespace(states=(0, 1), ports=(0,), moves=moves))
            for trace in examples:
                for initial in (1, 2, 3):
                    try:
                        check(tables, moves, initial, trace, counts)
                    except AssertionError as exc:
                        raise AssertionError((moves, initial, trace)) from exc
                    counts["captures"] += 1
    print(dict(counts))
    assert counts["captures"] == 203877 and counts["graphs"] == 2517


if __name__ == "__main__":
    compare()
