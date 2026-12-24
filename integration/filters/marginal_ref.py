"""Independent allocation bounds for the five-sample filter. Standard library only."""

from itertools import combinations, product

HISTORIES = tuple("".join(w) for w in product("01", repeat=4))
AGES = (1, 2, 3, 4)
PLANS = {1: AGES, 2: (1, 3), 3: (2,), 5: ()}


def check(ok, why):
    if not ok:
        raise ValueError(why)


def trace(prefix, tail, taps):
    """Filter after reset, enable always high, no reads of compiler artifacts."""
    check(tail and tail[-1] == "0", "Expected a falling or low sample")
    held = high = low = 0
    history = "0000"
    observations = []
    for i, raw in enumerate(prefix + tail):
        rejected = not held and high == 4 and raw == "0"
        high = high + 1 if raw == "1" else 0
        low = low + 1 if raw == "0" else 0
        if i >= 4:
            # Every tested continuation ends at its first low. Neither
            # sticky bit can change before the final sample.
            observations.append((raw, held, *(history[-j] for j in taps)))
        if high == 5:
            held = 1
        if low == 5:
            held = 0
        history = history[1:] + raw
    return observations, rejected


def packing(taps):
    """Build a clique from four-sample prefixes of equal age and clear sticky."""
    compatible = {}
    for n in range(4):
        tail = "1" * n + "0"
        rows = {p: trace(p, tail, taps) for p in HISTORIES}
        for a, b in combinations(HISTORIES, 2):
            if rows[a][0] == rows[b][0] and rows[a][1] != rows[b][1]:
                compatible[a, b] = tail
    best = ()
    for count in range(1, len(HISTORIES) + 1):
        for group in combinations(HISTORIES, count):
            if all(pair in compatible for pair in combinations(group, 2)):
                best = group
                break
        else:
            break
    return best


def encode(size, history):
    q4, q3, q2, q1 = map(int, history)
    if size == 1:
        return 0
    if size == 2:
        return q2 & q4
    if size == 3:
        return q3 * (1 + (q1 & q4))
    return len(history) - len(history.rstrip("1"))


def hand(size, code, raw, pins):
    """Output before enable, output and raw gating. Return the next code too."""
    if size == 1:
        return all(pins), 0
    if size == 2:
        return code and all(pins), int(all(pins))
    if size == 3:
        (age2,) = pins
        return code == 2 and age2, age2 * (1 + int(raw and code != 0))
    return code == 4, min(code + 1, 4) if raw else 0


def check_hand(size, taps):
    def step(history, code, x):
        return hand(size, code, int(x), [int(history[-j]) for j in taps])

    # Every possible pre-clear vector followed by all four-sample words.
    for initial, word in product(HISTORIES, repeat=2):
        history, code = initial, 0
        for x in word:
            _, code = step(history, code, x)
            check(0 <= code < size, "Invalid startup code")
            history = history[1:] + x
        check(code == encode(size, word), "Startup did not establish the relation")

    for history, x, enabled, held in product(HISTORIES, "01", range(2), range(2)):
        full, after = step(history, encode(size, history), x)
        visible = held if enabled else int(x)
        alarm = enabled and not visible and x == "0" and full
        target = enabled and not held and x == "0" and history == "1111"
        check(alarm == target, "Wrong report")
        check(after == encode(size, history[1:] + x), "Relation lost")


def reference():
    for size, taps in PLANS.items():
        check_hand(size, taps)
    witnesses = {
        taps: packing(taps) for count in range(len(AGES) + 1) for taps in combinations(AGES, count)
    }
    for count in range(len(AGES) + 1):
        lower = min(len(p) for taps, p in witnesses.items() if len(taps) <= count)
        upper = min(size for size, taps in PLANS.items() if len(taps) <= count)
        check(lower == upper, "Price bound did not close")
    return witnesses


if __name__ == "__main__":
    for subset, members in reference().items():
        print(subset, len(members), *members)
