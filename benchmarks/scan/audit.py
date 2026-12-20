"""Check both FIFO references against explicit paths, then corrupt every CSV column."""

from collections import Counter
from hashlib import sha256
from itertools import product

import run as actual

from wirewitness.common import Error

stats = Counter()
for index in range(256):
    trace = [(0, 1, None)] * 6
    level = 6
    data = sha256(f"lookahead-{index}".encode()).digest()
    for k, x in enumerate(data[:7]):
        a, b, c = (x & 1, x >> 1 & 1, level == 8)
        # Hide each request independently. The first three actual writes are high.
        if k < 3:
            b = 1
        trace.append(tuple(v if x >> j & 1 else None for j, v in enumerate((a, b, c), 2)))
        level += int(b and not c) - int(a and level > 0)
    runs = [(0, ())]
    n = len(trace)
    horizons = [[i, i] for i in range(n)]
    for i, symbol in enumerate(trace):
        new = []
        for level, h in runs:
            for read, write in product((0, 1), repeat=2):
                if any(
                    x is not None and x != v
                    for x, v in zip(symbol, (read, write, level == 8), strict=True)
                ):
                    continue
                queue = [0] * level
                event = bool(len(queue) >= 8 and write)
                if read and queue:
                    queue.pop()
                if write and not event:
                    queue.append(0)
                t = h + (int(event),)
                new.append((len(queue), t))
                for j, outcome in enumerate(t):
                    horizons[j][outcome] = i + 1
        runs = new
        assert runs
    stats["cases"] += 1
    stats["complete_paths"] += len(runs)
    expected = list(map(tuple, horizons))
    assert actual.direct(trace) == actual.per_target(trace) == expected
    for i, edge in enumerate(expected):
        stats["ambiguous" if min(edge) == n else "immediate" if min(edge) == i else "delayed"] += 1
header = "sample,time,online,verdict,decided_at,delay,clear_end,failure_end,known_mask,observed_word\n"
fields = ["0", "3", "clear", "clear", "0", "0", "1", "0", "0x3", "0x2"]
actual.compare([(0, 1, None)], [(1, 0)], (header + ",".join(fields) + "\n").encode())
for i in range(10):
    bad = list(fields)
    bad[i] = "?"
    try:
        actual.compare([(0, 1, None)], [(1, 0)], (header + ",".join(bad) + "\n").encode())
    except Error:
        stats["rejected_csv_mutations"] += 1
    else:
        raise RuntimeError(i)
assert stats["complete_paths"] == 38578 and stats["rejected_csv_mutations"] == 10

# Keep complete reading histories for short traces. Verify which lost bits
# separate all possible runs at the focus without inspecting any plant rows.
for index in range(128):
    data = sha256(f"advice-{index}".encode()).digest()
    for width in (3, 7):
        hidden = (0, 1, None) if width == 3 else (0, 1, None, None, None, None, None)
        trace = [hidden] * 7
        runs = [(7, [])]
        fill = 7
        for i, seed in enumerate(data[:5]):
            rd, wr = seed & 1, (seed >> 1) & 1
            state = (
                [rd, wr] + ([fill >> j & 1 for j in range(4)] if width == 7 else []) + [int(fill == 8)]
            )
            sample = tuple(v if data[5 + i] >> j & 1 else None for j, v in enumerate(state))
            trace.append(sample)
            fill += int(fill < 8 and wr) - int(fill > 0 and rd)
            new = []
            for q, word in runs:
                for r, w in product((0, 1), repeat=2):
                    bits = (
                        [r, w] + ([q >> j & 1 for j in range(4)] if width == 7 else []) + [int(q == 8)]
                    )
                    if all(v is None or v == b for v, b in zip(sample, bits, strict=True)):
                        nxt = q - int(r and q > 0) + int(w and q < 8)
                        new.append((nxt, word + [bits]))
            runs = new
        ends = actual.direct(trace if width == 3 else [(r, w, f, *a) for r, w, *a, f in trace])
        for t in range(7, 12):
            # Compare advice at the *whole recorded prefix* iff both values
            # survive. Earlier cutoffs appear as independent shorter tests.
            by_event = [[], []]
            for _, seq in runs:
                row = seq[t - 7]
                by_event[row[1] * row[-1]].append(seq)
            if not all(by_event):
                continue
            assert min(ends[t]) == len(trace)
            answers = []
            for i in range(7, len(trace)):
                for j in range(width):
                    a, b = [{path[i - 7][j] for path in side} for side in by_event]
                    if a.isdisjoint(b):
                        answers.append((abs(i - t), i, j, b.pop()))
            wanted = [
                {"sample": i, "pin": j, "failure_if": value} for _, i, j, value in sorted(answers)[:32]
            ]
            assert actual.advice(trace, t, len(trace)) == (len(answers), wanted)
            stats["advice_cases"] += 1
            stats["advice_bits"] += len(answers)
            stats["advice_empty"] += not answers
            stats["advice_multiple"] += len(answers) > 1
assert stats["advice_empty"] > 0 and stats["advice_multiple"] > 0
assert actual.advice([(0, 1, None)] * 4, 2, 2) is None
print(dict(stats))
