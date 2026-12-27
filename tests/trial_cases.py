"""Independent finite controls for sticky conformance.

The two-state enumerator tries concrete commands and the raw read bit
at every position. It uses no product transition labels or solver.
"""

from itertools import product

# A shortest witness to either word can take at most two active steps,
# and at least one word occurs straight after reset. Hence two separate
# reset drives together need at most five clocks. If the longest route's
# second edge is masked on every drive, no sticky-only solution exists.
ALL = sorted(
    (sum(c > 2 for c in script), len(script) + 1, script)
    for k in range(5)
    for script in product(range(5), repeat=k)
)


def trial(machine, script, f):
    state = sticky = 0
    levels = []
    raw = []
    for command in script:
        if command == 0:
            state = sticky = 0
            levels.append(None)
            continue
        state, word = machine[2 * state + (command - 1) % 2]
        alarm = (f >> word) & 1
        sticky |= alarm
        levels.append(sticky)
        if command > 2:
            raw.append(alarm)
    return levels, raw


def pass_case(machine, script, f, alts):
    levels, raw = trial(machine, script, f)
    # Record only the last low and first high indices. These are fixed
    # according to the target before looking at any alternative.
    first = {i for i, b in enumerate(levels) if b == 1 and (i == 0 or levels[i - 1] != 1)}
    last = {i for i, b in enumerate(levels) if b == 0 and (i + 1 == len(levels) or levels[i + 1] != 0)}
    for other in alts:
        y, x = trial(machine, script, other)
        if x == raw and all(y[i] == levels[i] for i in (first | last)):
            return False
    return True


def two_state_cases():
    for trans in product(range(4), repeat=4):
        machine = tuple(divmod(t, 2) for t in trans)
        reachable = {w for _, w in machine[:2]}
        if any(q for q, _ in machine[:2]):
            reachable.update(w for _, w in machine[2:])
        for f in range(4):
            alts = [h for h in range(4) if any((h ^ f) & (1 << w) for w in reachable)]
            cost = next((r, k) for r, k, script in ALL if pass_case(machine, script, f, alts))
            moves = [(i // 2, w, (f >> w) & 1, q, i % 2) for i, (q, w) in enumerate(machine)]
            yield moves, cost


def stress_cases():
    # Fresh singleton positive and negative, including a zero-pin constant.
    for hit in (0, 1):
        yield f"zero{hit}", 0, [(0, 0, hit, 0, 0)], (0, 2), (0, 2)
    # A single signal rises before any path to a clear word.
    yield "late-zero", 1, [(0, 1, 1, 1, 0), (1, 1, 1, 2, 0), (2, 0, 0, 2, 0)], (1, 4), (1, 4)
    # Correlated legal words. The raw negative-only disagreement set is tied.
    origin = [(0, 0, 1, 1, 0), (0, 4, 1, 1, 1)]
    yield "tied", 3, [*origin, (1, 1, 0, 1, 0), (1, 5, 0, 1, 1)], (1, 5), (2, 6)
    yield "tied-visible", 3, [*origin, (0, 1, 0, 0, 2), (1, 5, 0, 1, 0)], (0, 5), (1, 6)

    # A positive word may be followed by other positives. One paid word
    # can expose several missing coordinates. Picking the widest first fails.
    def menu(n, words):
        return [(0, 1 << n, 0, 0, 0), (0, 0, 1, 1, 1), *((1, w, 1, 1, i) for i, w in enumerate(words))]

    yield "greedy", 7, menu(6, [15, 19, 44, 17, 18, 36, 40]), (2, 5), (7, 10)
    # Every two of the three hidden positive words are sufficient.
    yield "triangle", 4, menu(3, [3, 5, 6]), (2, 5), (3, 6)
    # Within a segment the final negative is hidden on its second visit.
    yield "terminal", 1, [(0, 0, 0, 1, 0), (1, 1, 1, 2, 0), (2, 0, 0, 3, 0)], (0, 3), (0, 3)
    # An all-negative system must distinguish every legal single-word change.
    yield "all-clear", 2, [(0, i, 0, 0, i) for i in range(4)], (0, 5), (0, 5)
    # The all-positive answer also has the constant-false rival.
    yield "all-alarm", 2, [(0, i, 1, 0, i) for i in range(4)], (0, 4), (0, 8)
    # Redundant inputs and repeated symbols. Only the first word is visible.
    yield (
        "repeat",
        2,
        [(i, w, int(w == 0), i + 1, 0) for i, w in enumerate([0, 0, 1, 1, 2])],
        (2, 6),
        (2, 6),
    )
    # A nine-clock no-raw route. Reading once yields a four-clock route.
    yield (
        "lex",
        2,
        [
            (0, 1, 0, 0, 0),
            (0, 0, 1, 1, 1),
            (0, 1, 0, 2, 2),
            (1, 2, 0, 0, 0),
            *((s, 1, 0, s + 1, 0) for s in range(2, 7)),
            (7, 2, 0, 0, 0),
        ],
        (0, 9),
        (0, 9),
    )
    # The first active word is 4 or 0. The one-read route waits for
    # word 3. Reading both 1 and 2 early reaches the goal in five clocks.
    for lag in [1, 5, 29]:
        yield (
            f"wait{lag}",
            3,
            [
                (0, 4, 0, 0, 0),
                (0, 0, 1, 1, 1),
                (1, 1, 1, 1, 0),
                (1, 2, 1, 1, 1),
                *((s, 0, 1, s + 1, 3) for s in range(1, lag + 1)),
                (lag + 1, 3, 1, 1, 0),
            ],
            (1, lag + 4),
            (3, lag + 6),
        )
