"""Optional stress cases for continuation ranks, shortest exits and merge closure."""

from collections import Counter, defaultdict
from itertools import combinations, permutations, product
from random import Random

from test_causal_reference import ReferenceTests, Tiny, reference

from wirewitness import causal
from wirewitness.common import Budget


def sample():
    rng = Random(20261220)
    for size in range(3, 7):
        for _ in range(64):
            # A chain from 0 ensures reachability. Remaining moves are partial.
            moves = []
            for q, u in product(range(size), range(2)):
                if u == 0 and q + 1 < size:
                    target = q + 1
                elif rng.randrange(3):
                    target = rng.randrange(size)
                else:
                    continue
                moves.append((q, 2 * u + rng.randrange(2), rng.randrange(2), target, u))
            initial = tuple(q for q in range(size) if not q or not rng.randrange(5))
            yield Tiny(range(size), initial, moves)


def last_disagreement(p, symbols, start, history):
    """Enumerate words directly up to the independently computed finite maximum."""
    words = {(): set(start)}
    last = 0
    for depth in range(1, history + 1):
        events, following = defaultdict(set), defaultdict(set)
        for prefix, states in words.items():
            for (q, _, y, t, _), symbol in zip(p.moves, symbols, strict=True):
                if q in states:
                    word = (*prefix, symbol)
                    events[word].add(y)
                    following[word].add(t)
        if any(len(outputs) == 2 for outputs in events.values()):
            last = depth
        words = following
    return last


def check_continuations():
    stats = Counter()
    reader = ReferenceTests()
    for p in sample():
        for mask in range(4):
            symbols = [r[1] & mask for r in p.moves]
            budget = Budget()
            stats["projections"] += 1
            depth, seen = reference(p, symbols)
            pair = causal.conflict(p, mask, budget)
            if depth:
                assert pair is not None and len(pair["bad"]) == depth
                reader.collision(p, symbols, pair)
                stats["hidden"] += 1
                continue
            assert pair is None
            history, _ = reference(p, symbols, suffix=True)
            cert = causal.suffix(p, symbols, budget)
            assert cert["history"] == history
            causal.check_suffix(p, symbols, cert)
            stats["history_" + str(history)] += 1
            if history is None:
                start = reader.walk(p, symbols, cert["repeat"], cycle=True)
                assert start == reader.walk(p, symbols, cert["exit"])
            elif history:
                assert len(cert["exit"]) == history and not cert["repeat"]
                reader.walk(p, symbols, cert["exit"])

            shortest = {}
            for i, j in permutations(p.states, 2):
                depth, _ = reference(Tiny(p.states, (i, j), p.moves), symbols)
                if depth:
                    shortest[i, j] = depth
            assert sorted(shortest) == [(i, j) for i, j, *_ in cert["distinguishable"]]
            for i, j, a, b, rank in cert["distinguishable"]:
                left, right = p.moves[a], p.moves[b]
                assert (left[0], right[0]) == (i, j) and symbols[a] == symbols[b]
                if left[2] != right[2]:
                    assert shortest[i, j] == 1
                else:
                    assert shortest[left[3], right[3]] + 1 == shortest[i, j]
                if history is None:
                    assert rank is None
                else:
                    assert rank == last_disagreement(p, symbols, (i, j), history)
                stats["continuations"] += 1
            clique = cert["clique"]
            assert all(pair in shortest for pair in permutations(clique, 2))
            machine = causal.synthesize(p, symbols, len(clique), budget)
            support, rows = machine["support"], machine["table"]
            assert len(clique) <= len(rows) <= len(seen)
            assert set(p.initial) <= set(support[0])
            for block, row in zip(support, rows, strict=True):
                rules = {k: (event, dst) for k, event, dst in row}
                assert len(rules) == len(row)
                for (q, _, event, after, _), k in zip(p.moves, symbols, strict=True):
                    if q in block:
                        expected, dest = rules[k]
                        assert event == expected and after in support[dest]
            stats["merged"] += len(rows) < len(seen)
    return dict(stats)


def check_partitions():
    stats = Counter()
    options = [None, *product(range(2), range(3))]
    for cells in product(options, repeat=6):
        rows = [{} for _ in range(3)]
        for i, cell in enumerate(cells):
            if cell is not None:
                rows[i // 2][i % 2] = cell
        for a, b in combinations(range(3), 2):
            # For a forced pair, either the third state is distinct, or all join.
            c = 3 - a - b
            separated = all(
                rows[a][k][0] == rows[b][k][0] and (rows[a][k][1] == c) == (rows[b][k][1] == c)
                for k in rows[a].keys() & rows[b].keys()
            )
            united = all(len({r[k][0] for r in rows if k in r}) < 2 for k in range(2))
            merged = causal.merge(rows, a, b)
            assert bool(merged) == (separated or united)
            if merged:
                owner, blocks = merged
                assert owner[a] == owner[b]
                assert (owner[c] != owner[a]) == separated
                for i, row in enumerate(rows):
                    for k, (y, t) in row.items():
                        event, dest = blocks[owner[i]][k]
                        assert event == y and owner[dest] == owner[t]
            stats["distinct" if separated else "united" if united else "impossible"] += 1
    return dict(stats)


if __name__ == "__main__":
    print(check_continuations(), flush=True)
    print(check_partitions(), flush=True)
