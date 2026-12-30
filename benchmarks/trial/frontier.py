"""Clock-certificate controls. Pure signatures first, optional comparison with the host planner."""

import argparse
import hashlib
import json
import sys
from collections import deque
from pathlib import Path


def require(ok, context):
    if not ok:
        raise ValueError(context)


def family(branches):
    # One choice per reset. The middle word is a known high via one previous
    # direct observation. The last word can repeat without leaving its branch.
    n = branches
    return sorted(
        [(0, i, i + 1) for i in range(n)]
        + [(i + 1, 2 * n, n + 1 + i) for i in range(n)]
        + [(n + 1 + i, n + i, n + 1 + i) for i in range(n)]
    )


def split(edges, free, zeros, limit, *, omit_skip=False, physical=False):
    """Shortest path distinguishing the maximum from each clear-one rival.

    Physical mode stores one sticky bit for every rival. Product mode stores
    one quiet bit instead. Both permit unlimited sticky readings.
    """
    bits = {w: 1 << j for j, w in enumerate(sorted(free))}
    full = (1 << len(bits)) - 1
    if not full:
        return 0
    # In physical mode the high bit is the maximum table, one lower bit
    # per deletion table. Only differences from the high bit count.
    signatures = (full << 1) | 1
    initial = (0, 0 if physical else True, 0, 0)
    queue = deque([(initial, 1)])
    reached = {initial}
    while queue:
        (s, level, seen, direct), cost = queue.popleft()
        choices = [(0, initial[1], seen, direct)]
        for source, w, t in edges:
            if s != source:
                continue
            bit = bits.get(w, 0)
            if physical:
                outputs = 0 if w in zeros else signatures ^ bit
                sticky = level | outputs
                latched = (sticky ^ signatures) if sticky & (full + 1) else 0
                raw = (outputs ^ signatures) if outputs & (full + 1) else 0
                choices.append((t, sticky, seen | latched, direct))
                if direct < limit:
                    choices.append((t, sticky, seen | latched | raw, direct + 1))
            else:
                quiet = level and w in zeros
                if bit and not seen & bit and not level and direct < limit:
                    choices.append((t, False, seen | bit, direct + 1))
                    if omit_skip:
                        continue
                choices.append((t, quiet, seen | bit if level else seen, direct))
        for state in choices:
            if state[2] == full:
                return cost + 1
            if state not in reached:
                reached.add(state)
                queue.append((state, cost + 1))
    return None


def physical_cases():
    # A visit to y after x, or x after y, must be skippable. The two
    # direct measurements are reserved for the respective terminal labels.
    crossed = [(0, 0, 1), (0, 1, 2), (1, 1, 3), (2, 0, 4), (3, 2, 5), (4, 3, 5)]
    free = set(range(4))
    paths = {
        "physical": split(crossed, free, set(), 2, physical=True),
        "credited": split(crossed, free, set(), 2),
        "without_skip": split(crossed, free, set(), 2, omit_skip=True),
    }
    require(tuple(paths.values()) == (8, 8, 10), paths)
    totals = {"cases": 0, "unreachable": 0}
    for choices in range(64):
        # All five labels reachable, endpoints vary, plus optional moves.
        arcs = [(0, 0, 1), (1, 1, 2), (2, 2, 0), (1, 3, 0), (0, 4, 2)]
        options = [(0, 1, 0), (0, 3, 1), (0, 2, 2), (1, 2, 1), (2, 3, 2), (2, 4, 0)]
        arcs.extend(e for j, e in enumerate(options) if choices >> j & 1)
        for zeros, ones in [(set(), set()), ({0}, set()), (set(), {0}), ({1}, {4})]:
            free = set(range(5)) - zeros - ones
            for d in range(len(free) + 1):
                shortest = split(arcs, free, zeros, d, physical=True)
                verified = split(arcs, free, zeros, d)
                require(verified == shortest, (arcs, free, zeros, d, shortest, verified))
                totals["cases"] += 1
                totals["unreachable"] += int(shortest is None)
    require(totals == {"cases": 1280, "unreachable": 272}, totals)
    return totals, paths


def proof(n):
    # Independently execute the proposed optimal drive for every surviving
    # table, including the raw middle observation in the original record.
    edges = family(n)
    menu = {(s, w): t for s, w, t in edges}
    answers = set()
    for t in range(1 << (2 * n)):
        table = t | (1 << (2 * n))
        observed = 0
        for j in range(n):
            state, latch = 0, 0
            for w in (j, 2 * n, n + j):
                state = menu[state, w]
                alarm = table >> w & 1
                latch |= alarm
                if w == j:
                    observed = 2 * observed + latch
                if w == n + j:
                    observed = 2 * observed + alarm
        answers.add(observed)
    require(len(answers) == 1 << (2 * n), (n, len(answers)))
    # Each second target can only be sampled directly behind the forced high.
    # No segment reaches two branches. Each branch costs at least four clocks.
    return {"branches": n, "tables": len(answers), "direct": n, "fixed_clocks": 4 * n}


def compare(n):
    from wirewitness import trial_inference as host
    from wirewitness.trial_model import Campaign

    moves = [(s, w, int(w < n or w == 2 * n), t, w if s == 0 else 0) for s, w, t in family(n)]
    graph = Campaign((2 * n).bit_length(), [0], moves, "boolean")
    prior = [host.Sample(1, 3, "alarm", 1, frozenset([2 * n]))]
    record = host.classify(set(graph.table), prior)
    count, low = host.count(prior, record)
    require(count == 1 << (2 * n), "posterior")
    result = {}
    for budget in [0, 50_000, 250_000]:
        _, plan = host.recovery(graph, record, low, work=budget)
        require(sum(q.raw for q in plan) == n and len(plan) == 2 * n, (n, budget))
        clocks = len(host.commands(graph, plan))
        require(clocks >= 4 * n, (n, clocks))
        result[budget] = {"clocks": clocks, "setup_bound": host.clock_bound(graph, record, plan).lower}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    tests, bad = physical_cases()
    summary = {"physical": tests, "mutant": bad, "families": [proof(n) for n in (5, 6, 7)]}
    if args.compare:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
        from wirewitness import trial_inference as host

        summary["host_sha256"] = hashlib.sha256(Path(host.__file__).read_bytes()).hexdigest()
        summary["planner"] = {n: compare(n) for n in (5, 6, 7)}
    print(json.dumps(summary, sort_keys=True, indent=2))
