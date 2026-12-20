"""Cross-check projected classes, lifted arcs and the checked-cover implication."""

import itertools
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import channel_graph as graph
from wirewitness import channel_support as support
from wirewitness.common import Budget


def partitions(size, start=()):
    """One canonical palette per equivalence relation on the sender words."""
    if len(start) == size:
        yield start
    else:
        for word in range(max(start, default=-1) + 2):
            yield from partitions(size, start + (word,))


def masks_for(words, edges):
    # Full functions are represented up to renaming their output labels.
    # A function factors through a selected pin list iff every colliding
    # pair receives equal labels. This ignores the production graph search.
    all_masks = range(1 << max(words).bit_length())
    for labels in partitions(len(words)):
        code = dict(zip(words, labels))
        same = sum(1 << i for i, (x, y) in enumerate(edges) if code[x] == code[y])
        possible = {m for m in all_masks if all((x ^ y) & m or code[x] == code[y] for x, y in edges)}
        yield max(labels).bit_length(), same, possible


def check(words):
    n = max(words).bit_length()
    edges = list(itertools.combinations(words, 2))
    oracle = sorted(masks_for(words, edges), key=lambda r: r[0])
    stats = Counter()
    for pattern in range(1 << len(edges)):
        actual = [(x, y) for i, (x, y) in enumerate(edges) if pattern >> i & 1]
        base = [[x, 100 + i, 0] for i, x in enumerate(words)]
        rows = sorted(base + [[x, i, b] for i, e in enumerate(actual) for b, x in enumerate(e)])
        record = dict(sender=list(range(n)), rows=rows, **graph.solve(rows, n, Budget()))
        result = support.solve(record, Budget())
        width = result["width"]
        assert next(w for w, same, m in oracle if not pattern & same) == width
        feasible = set().union(*(m for w, same, m in oracle if w <= width and not pattern & same))
        pins = result["support"]["pins"]
        best = sum(1 << (n - p - 1) for p in pins)
        assert best in feasible
        assert len(pins) == min(m.bit_count() for m in feasible)
        clauses = [x ^ y for x, y in actual]
        for cut in result["support"]["cuts"]:
            groups = cut["groups"]
            owner = {x: i for i, xs in enumerate(groups) for x in xs}
            witness = {}
            for x, y in actual:
                if x in owner and y in owner:
                    i, j = owner[x], owner[y]
                    assert i != j
                    witness.setdefault(tuple(sorted((i, j))), (x, y))
            # Check unanchored non-colorability on the quotient directly.
            assert not any(
                max(c) < 1 << width and all(c[i] != c[j] for i, j in witness)
                for c in partitions(len(groups))
            )
            lifted = 0
            for x, y in witness.values():
                lifted |= (x ^ groups[owner[x]][0]) | (y ^ groups[owner[y]][0])
            replay = support._mask(groups)
            assert lifted & ~replay == 0
            assert all(m & lifted for m in feasible)
            clauses.append(replay)
            stats["cuts"] += 1
            stats["two_or_more_groups_vary"] += sum(len(g) > 1 for g in groups) > 1
            stats["proper_submask"] += lifted != replay
        covers = [m for m in range(1 << n) if all(m & c for c in clauses)]
        assert feasible <= set(covers)
        assert len(pins) == min(m.bit_count() for m in covers)
        stats["graphs"] += 1
        stats["feasible_masks"] += len(feasible)
        stats["width_" + str(width)] += 1
    return stats


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Use ordinary Python without -O for the comparison")
    answer = {}
    for alphabet in [(0, 1, 2, 5, 10), (0, 2, 3, 4, 6, 7)]:
        tally = check(alphabet)
        print(alphabet, dict(tally), flush=True)
        answer[str(alphabet)] = tally
    expect = json.loads((ROOT / "theory/support/exhaustive.json").read_text())
    if answer != expect:
        raise SystemExit("Recomputed support results differ from the published comparison")
    print("All 33,792 graph comparisons agree.")
