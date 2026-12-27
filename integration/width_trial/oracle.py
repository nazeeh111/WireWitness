"""Independent cost oracle for the pinned AXI Stream width converters.

Transcribe only handshake control. Enumerate observations across all
reset epochs as sets of words. Solve two unweighted covers over every
wrong truth table. A separate breadth-first search accounts for clocks.
No compiler, SMT solver or generated graph enters these computations.
"""

import argparse
import hashlib
import json
from collections import deque
from functools import cache
from itertools import product
from pathlib import Path

STUDY = Path(__file__).resolve().parent
PINS = ["m_ready", "m_valid", "s_ready", "s_valid"]
WIDTHS = ((8, 8), (8, 16), (16, 8), (8, 64), (64, 8))
SOURCES = {
    "axis_adapter.v": "42e8a1289d4aa2dfd90785c983d3f5790c9c4a2cb957cfd42ea1d39435032c67",
    "adapter.sv": "156664d6bf449ccea9756cab78bd8560c1b319b090bc7b12c70789c595ff45e0",
    "project.json": "3e9bfa12a3a44286ee5e42a59f823a4245259a0985c4c82271d7d9b9029ff3b3",
}


def plant(a, b):
    """Reachable control states with unobservable dormant bits omitted.

    Buffer = held last flag, or -1 if empty, for a widening converter.
    Buffer = number of segments still to drain for a narrowing converter.
    Hold = required source last flag, or -1 with no outstanding stall.
    Every input byte is valid. Data bits cannot affect this handshake.
    """
    ratio = max(a, b) // min(a, b)
    root = (1, -1, 0, -1 if a < b else 0, 0)
    todo, seen = [root], {root}
    arcs = {}
    while todo:
        state = todo.pop()
        first, hold, seg, buf, valid = state
        arcs[state] = set()
        for send, last, drain in product((0, 1), repeat=3):
            if first and send or hold != -1 and (not send or hold != last):
                continue
            ready = drain if a == b else (buf == -1 if a < b else buf == 0)
            word = 8 * send + 4 * ready + 2 * (send if a == b else valid) + drain
            nseg, nb, nv = seg, buf, valid
            if a < b:  # axis_adapter.v lines 162 through 225
                if not valid or drain:
                    nv = 0
                    if buf != -1 or send:
                        finish = (buf if buf != -1 else last) or seg == ratio - 1
                        nseg = 0 if finish else seg + 1
                        nb, nv = -1, int(finish)
                elif send and ready:
                    nb = last
            elif a > b:  # axis_adapter.v lines 252 through 319
                if not valid or drain:
                    nb, nv = (buf - 1, 1) if buf else ((ratio - 1, 1) if send else (0, 0))
                elif send and ready:
                    nb = ratio
            nxt = (0, last if send and not ready else -1, nseg, nb, nv)
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
            arcs[state].add((word, nxt))
    return root, arcs


def masks(root, arcs):
    """Every possible nonempty set of words from reset through one edge."""
    todo = [(root, 0)]
    seen = set(todo)
    while todo:
        state, mask = todo.pop()
        for word, target in arcs[state]:
            pair = target, mask | (1 << word)
            if pair not in seen:
                seen.add(pair)
                todo.append(pair)
    return {mask for _, mask in seen if mask}


def cover(options, needed):
    """Pick a minimum number of readings that distinguish every needed rival."""
    # A superset of distinguished rivals costs the same. Keep one
    # representative for equal tests and discard strictly dominated ones.
    picks = {}
    for site, hit in sorted(options.items()):
        if hit & needed:
            picks.setdefault(hit & needed, site)
    retained = []
    for row in sorted(picks, key=int.bit_count, reverse=True):
        if all(row & prev != row for prev in retained):
            retained.append(row)

    @cache
    def solve(todo):
        if not todo:
            return ()
        one = todo & -todo
        return min(((picks[row],) + solve(todo & ~row) for row in retained if row & one), key=len)

    solution = solve(needed)
    for site in solution:
        needed &= ~options[site]
    if needed:
        raise ValueError("Incomplete solution")
    return solution


def readings(words, family, prefixes):
    """An OR over a prefix depends only on which words have appeared.

    Every set in prefixes is attainable. Experiments can be concatenated
    with a common reset, so the minimum over unrestricted lengths is an
    ordinary set cover. No independence of the pins is assumed.
    """
    domain = sum(1 << w for w in words)
    target = domain & (1 << 14)
    if family == "boolean":
        tables = {f & domain for f in range(1 << 16)}
    else:
        tables = {0}
        for term in product((0, 1, None), repeat=4):
            tables.add(
                sum(
                    1 << w
                    for w in words
                    if all(x is None or ((w >> i) & 1) == x for i, x in enumerate(term))
                )
            )
    if target not in tables:
        raise ValueError("Target missing from hypothesis family")
    wrong = sorted(tables - {target})
    all_wrong = (1 << len(wrong)) - 1
    # Bit i marks the response of the i-th wrong table.
    positive = {w: sum(1 << i for i, f in enumerate(wrong) if f & (1 << w)) for w in words}

    def hit(mask):
        high = 0
        for w in words:
            if mask & (1 << w):
                high |= positive[w]
        return high ^ (all_wrong if mask & target else 0)

    raw = {("alarm", 1 << w): hit(1 << w) for w in words}
    sticky = {("sticky", m): hit(m) for m in prefixes}
    survivors = all_wrong
    for row in sticky.values():
        survivors &= ~row
    direct = cover(raw, survivors)
    total = cover({**raw, **sticky}, all_wrong)
    for f in wrong:
        if not any(bool(f & m) != bool(target & m) for _, m in total):
            raise ValueError("Passing rival in selected cover")

    def describe(solution):
        return [
            {"signal": site, "words": [w for w in sorted(words) if mask & (1 << w)]}
            for site, mask in solution
        ]

    necessary = {w for w in words if (target ^ (1 << w)) in tables}
    return necessary, {
        "rivals": len(wrong),
        "survive_sticky": survivors.bit_count(),
        "minimum_direct": describe(direct),
        "minimum_total": describe(total),
    }


def earliest(root, arcs, necessary):
    """Bound clocks using only single-word rivals at minimum access.

    Follow every zero-alarm prefix. Any required word unavailable there
    demands its own direct sample because its singleton rival cannot
    change sticky. Any other required word must occur with sticky low
    when the direct budget is tight. Continuous sticky sampling is free.
    BFS includes resets and charges the compulsory initial one.
    """
    visible, low, todo = set(), {root}, [root]
    while todo:
        for w, t in arcs[todo.pop()]:
            visible.add(w)
            if w != 14 and t not in low:
                low.add(t)
                todo.append(t)
    hidden = necessary - visible
    full = sum(1 << w for w in necessary)
    initial = (root, 0, 0)
    reached, queue = {initial}, deque([(initial, 1)])
    while queue:
        (st, prior, covered), depth = queue.popleft()
        if covered == full:
            return len(hidden), depth, len(reached)
        for w, t in sorted(arcs[st] | {(-1, root)}):
            if w < 0:
                nxt = (root, 0, covered)
            else:
                add = (1 << w) if w in necessary and (not prior or w in hidden) else 0
                nxt = (t, prior or w == 14, covered | add)
            if nxt not in reached:
                reached.add(nxt)
                queue.append((nxt, depth + 1))
    raise AssertionError("No drive at the minimum access budget")


def compute():
    costs = {}
    for a, b in WIDTHS:
        root, arcs = plant(a, b)
        words = {w for row in arcs.values() for w, _ in row}
        prefixes = masks(root, arcs)
        for family in ("cube", "boolean"):
            name = f"{a}x{b}/{family}"
            required, record = readings(words, family, prefixes)
            raw, depth, nodes = earliest(root, arcs, required)
            if raw != len(record["minimum_direct"]):
                raise ValueError(f"Single-entry rivals do not force the full raw cost in {name}")
            costs[name] = {
                **record,
                "legal_words": sorted(words),
                "states": len(arcs),
                "moves": sum(map(len, arcs.values())),
                "prefix_sets": len(prefixes),
                "singleton_flips": sorted(required),
                "clock_lower": depth,
                "discovered": nodes,
            }
    return costs


def compare(costs, recorded):
    if set(costs) != set(recorded):
        raise ValueError("Different case list")
    for name, d in sorted(costs.items()):
        r = recorded[name]["report"]
        raw, total = len(d["minimum_direct"]), len(d["minimum_total"])
        if not (
            r["pins_lsb"] == PINS
            and r["alarm_words"] == sorted(set(d["legal_words"]) & {14})
            and all(d[k] == r[k] for k in ("states", "moves", "legal_words", "clock_lower"))
            and raw == r["minimum_raw"] == r["clock_bound_at_raw"] == len(r["raw_edges"])
            and d["clock_lower"] == r["clocks"]
            and total == r["read_lower"] == len(r["sticky_edges"]) + raw
        ):
            raise ValueError(f"Independent cost mismatch for {name}")
        print(
            name,
            d["prefix_sets"],
            "prefix sets,",
            raw,
            "direct,",
            total,
            "total,",
            d["clock_lower"],
            "clocks",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="write fresh costs instead of checking the archive")
    args = parser.parse_args()
    for filename, sha in SOURCES.items():
        if hashlib.sha256((STUDY / filename).read_bytes()).hexdigest() != sha:
            raise ValueError(f"Changed input {filename}")
    costs = compute()
    text = json.dumps(costs, sort_keys=True, indent=2) + "\n"
    if args.out:
        with args.out.open("x") as out:
            out.write(text)
    elif text != (STUDY / "oracle.json").read_text():
        raise ValueError("Independent result changed")
    compare(costs, json.loads((STUDY / "measured.json").read_bytes())["cases"])


if __name__ == "__main__":
    main()
