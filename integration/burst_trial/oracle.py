"""Check a minimum sticky-only burst_window report using a direct controller model."""

import argparse
import json
from collections import Counter
from functools import cache
from math import ceil
from pathlib import Path

OPEN, PICK, CLOSED = -1, -2, -3  # 0..15 denote the locked regions.
DENIAL = 32
WORDS = frozenset(range(DENIAL + 1))


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def expect(row, **fields):
    require(isinstance(row, dict), "Expected a report object")
    for key, value in fields.items():
        # JSON comparison also distinguishes true from 1 inside lists and objects.
        require(
            key in row and json.dumps(row[key], sort_keys=True) == json.dumps(value, sort_keys=True),
            f"Expected {key} = {value!r}",
        )


def tick(state, request):
    """Return the bank word before the edge and the controller state after it."""
    if state == CLOSED or request >= DENIAL:
        return DENIAL, CLOSED
    if state == OPEN:
        return request, PICK
    if state == PICK:
        return request, request >> 1
    return 2 * state + (request & 1), state


@cache
def graph():
    """Explore every finite segment from reset, including requests after denial."""
    queue = [(OPEN, frozenset())]
    seen = set(queue)
    arcs = {}
    for state, banks in queue:
        if state not in arcs:
            arcs[state] = {tick(state, request) for request in range(64)}
        for word, target in arcs[state]:
            pair = target, banks if word == DENIAL else banks | {word}
            if pair not in seen:
                seen.add(pair)
                queue.append(pair)
    sizes = Counter(map(len, {banks for _, banks in seen if banks}))
    require(sizes == {1: 32, 2: 496, 3: 480}, "Changed reachable sets of banks")
    return len(arcs), sum(map(len, arcs.values())), tuple(sorted(sizes.items()))


def passing(pools):
    """Count all truth tables on legal words agreeing with the retained sticky levels."""
    zero = set()
    high = []
    for pool in pools:
        if DENIAL in pool:
            high.append(pool)
        else:
            zero.update(pool)
    # At the clock minimum each word occurs once and denial ends its segment.
    require(len(high) <= 1, "Multiple high samples in a minimum drive")
    free = WORDS - zero
    return 2 ** len(free) - (2 ** len(free - high[0]) if high else 0)


def check(doc):
    states, moves, histogram = graph()
    capacity = histogram[-1][0]
    resets = ceil((len(WORDS) - 1) / capacity)
    clocks, reads = len(WORDS) + resets, 1 + resets
    expect(
        doc,
        top="burst_window",
        event="denied",
        status="complete",
        alarm_family="boolean",
        assume=[],
        reset={"signal": "rst", "active": 1},
        inputs_lsb=[f"request[{i}]" for i in range(6)],
        pins_lsb=[f"bank[{i}]" for i in range(6)],
        legal_words=sorted(WORDS),
        alarm_words=[DENIAL],
        states=states,
        moves=moves,
        minimum_raw=0,
        raw_edges=[],
        clocks=clocks,
        clock_lower=clocks,
        clock_optimal=True,
        read_lower=reads,
        read_optimal=True,
    )
    extra = {"segment_capacity": capacity, "reset_lower": resets, "unrestricted_clock_lower": clocks}
    if extra.keys() & doc.keys():
        expect(doc, **extra)

    steps = doc["steps"]
    require(
        isinstance(steps, list) and len(steps) == clocks and steps[0] is None,
        "Bad length or initial reset",
    )
    require(steps.count(None) == resets, "Unexpected reset count")
    samples = {}
    for edge, row in enumerate(steps, 1):
        if row is None:
            state, prefix = OPEN, frozenset()
            continue
        request = row["drive"]
        require(type(request) is int and 0 <= request < 64, f"Bad request at edge {edge}")
        word, state = tick(state, request)
        prefix = prefix | {word}
        try:
            expect(row, word=word, alarm=int(word == DENIAL), sticky=int(DENIAL in prefix), raw=False)
            require(type(row["read"]) is bool, "Invalid sample flag")
        except ValueError as exc:
            raise ValueError(f"Edge {edge}: {exc}") from exc
        if row["read"]:
            samples[edge] = prefix
    expect(doc, sticky_edges=list(samples))
    require(len(samples) == reads, "Wrong sample count")
    total = passing(samples.values())
    require(total == 1, f"{total} Boolean tables pass the drive")

    remaining = set(samples)
    for witness in doc["readings"]:
        expect(witness, signal="sticky")
        edge, flips = witness["edge"], witness["flips"]
        require(type(edge) is int and edge in remaining, "Unknown or repeated witness edge")
        remaining.remove(edge)
        require(
            isinstance(flips, list)
            and flips
            and all(type(w) is int and w in WORDS for w in flips)
            and sorted(set(flips)) == flips,
            f"Invalid rival for edge {edge}",
        )
        rival = {DENIAL}.symmetric_difference(flips)
        failed = [j for j, pool in samples.items() if bool(pool & rival) != (DENIAL in pool)]
        require(failed == [edge], f"Rival does not isolate edge {edge}")
    require(not remaining, "Missing deletion witness")

    omissions = {i: passing(pool for j, pool in samples.items() if i != j) for i in samples}
    return {
        "states": states,
        "moves": moves,
        "bank_sets_by_size": dict(histogram),
        **extra,
        "clocks": clocks,
        "reads": reads,
        "raw": 0,
        "passing": total,
        "passing_if_omitted": omissions,
    }


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Repeated JSON key")
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="report.json from the Boolean burst-window trial")
    args = parser.parse_args()
    try:
        result = check(json.loads(args.report.read_bytes(), object_pairs_hook=unique))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(f"{args.report}: {exc}")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
