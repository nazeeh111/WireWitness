"""Differential tests with complete short trajectory enumeration.

No Yosys or compiler imports. The small-system check is independently complete
by a concrete pumping bound. Bounded checks on the RTL profiles are one-sided.
"""

import argparse
import json
from collections import Counter, defaultdict
from itertools import combinations, product
from pathlib import Path

from delay_oracle import bound, check_observation, plans


def enumerate_paths(moves, init, taps, depth):
    """Explicit concrete paths. Bit zero is the event at the final edge."""
    rows = defaultdict(list)
    for src, word, event, dst in moves:
        rows[src].append((word & taps, event, dst))
    paths = [(q, (), 0) for q in range(init.bit_length()) if init >> q & 1]
    total = 0
    ambiguous = 0
    for _ in range(depth):
        by_reading = {}
        paths = [
            (dst, prefix + (reading,), (events << 1) | event)
            for src, prefix, events in paths
            for reading, event, dst in rows[src]
        ]
        total += len(paths)
        for _, signature, bits in paths:
            ambiguous |= bits ^ by_reading.setdefault(signature, bits)
    return ambiguous, total


def tiny_worlds(compare=None):
    """Every binary-letter binary-event two-state graph with outdegree <= 2.

    A shortest common prehistory to the focused pair uses at most 3 clocks
    (four concrete state pairs, simple shortest path). A conflicting aligned
    edge then takes one clock. Survival for the next 4 clocks proves a repeated
    concrete pair on that suffix. Repeating that piece produces disagreements
    at arbitrary delays by truncation. Hence depth 8 decides *all* delays.
    """
    letters = list(product(range(2), repeat=3))
    outgoing = [c for n in range(3) for c in combinations(letters, n)]
    hist = Counter()
    count = 0
    for left, right, initial, taps in product(outgoing, outgoing, (1, 2, 3), (0, 1)):
        moves = [(s, *row) for s, edges in enumerate((left, right)) for row in edges]
        hot, total = enumerate_paths(moves, initial, taps, 8)
        count += total
        answer = next((i for i in range(5) if not hot >> i & 1), None)
        got = bound(moves, initial, taps)
        check_observation(moves, initial, taps, got)
        assert answer == got["first_delay"], (moves, initial, taps, answer, got)
        if compare is not None:
            compare(moves, initial, taps, answer)
        hist[str(answer)] += 1
    return {"cases": sum(hist.values()), "paths": count, "first_delays": dict(hist)}


def profiles(results):
    summary = {}
    for name, graph in results["profiles"].items():
        moves, init = graph["moves"], graph["initial"]
        assert graph["prediction_match"]
        groups, free = graph["groups"], graph["free"]
        rerun = plans(moves, init, free, groups)
        for k in rerun:
            assert graph[k] == rerun[k]
        paths = 0
        expected_matches = 0
        for row in graph["projections"]:
            hot, total = enumerate_paths(moves, init, row["taps"], 6)
            delay = row["first_delay"]
            if delay is not None:
                assert not hot >> delay, (name, row, hot)
            # If an exact prediction comes with a short enough clash,
            # explicit paths must rediscover it at every truncated length.
            if w := row["witness"]:
                room = 6 - len(w["past"])
                if delay is not None:
                    room = min(room, delay)
                if room > 0:
                    assert hot & ((1 << room) - 1) == (1 << room) - 1
                    expected_matches += room
            paths += total
        if name.startswith("resource"):
            n = int(name[8:])
            free_only = graph["projections"][0]
            assert len(graph["control_values"]) == n + 1
            assert free_only["beliefs"] == 1 << n and free_only["first_delay"] is None
        summary[name] = {
            "paths": paths,
            "masks": len(graph["projections"]),
            "clash_delays": expected_matches,
            "icarus_edges": graph["verified_icarus"]["paths"],
        }
    return {
        "profiles": summary,
        "totals": {k: sum(r[k] for r in summary.values()) for k in next(iter(summary.values()))},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Use Python without -O")
    report = profiles(json.loads(args.results.read_text()))
    report["two_state_graphs"] = tiny_worlds()
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
