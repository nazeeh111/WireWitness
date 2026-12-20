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
print(dict(stats))
