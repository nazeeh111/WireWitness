"""Independent clock reference on small controllable, repeatably reset graphs."""

import json
from collections import Counter, deque
from itertools import combinations, product


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def plants():
    # Every two-state graph with three labels and three or four moves.
    options = list(product(range(2), range(3), range(2)))
    for size in (3, 4):
        for arcs in combinations(options, size):
            if len({w for _, w, _ in arcs}) == 3 and any(s == 0 and t == 1 for s, _, t in arcs):
                yield 2, 3, arcs
    # Three-state controls, one outgoing word at each state plus a fourth.
    for extra, targets in product(range(3), product(range(3), repeat=4)):
        arcs = tuple((s, w, targets[w]) for w, s in enumerate([0, 1, 2, extra]))
        if len(distances(arcs, [0], 15)) == 3:
            yield 3, 4, arcs


def distances(arcs, roots, allowed):
    todo = list(set(roots))
    distance = dict.fromkeys(todo, 0)
    for state in todo:
        for s, w, t in arcs:
            if s == state and allowed >> w & 1 and t not in distance:
                distance[t] = distance[s] + 1
                todo.append(t)
    return distance


def estimates(n, arcs, free, low):
    # Compute the candidate from the graph and forced bits only.
    if not free:
        return 0, 0, 0, 0
    quiet = distances(arcs, [0], low)
    prefix = distances(arcs, [0], ((1 << n) - 1) ^ free)
    depth = {}
    for s, w, _ in arcs:
        if free >> w & 1 and s in quiet:
            depth[w] = min(depth.get(w, quiet[s]), quiet[s])
    f = free.bit_count()
    direct = f - len(depth)
    clocks = f + sum(1 + length for length in depth.values())
    if not depth:
        clocks += 1 + min(prefix[s] for s, w, _ in arcs if free >> w & 1 and s in prefix)
    # Extra comparison. Before a direct target, charge only the cheapest
    # gap from any OTHER target's destination or a fresh reset.
    gaps = 0
    reset = distances(arcs, [0], (1 << n) - 1)
    for x in range(n):
        if not free >> x & 1 or x in depth:
            continue
        previous = [t for _, w, t in arcs if w != x and free >> w & 1]
        gap = distances(arcs, previous, (1 << n) - 1)
        gaps += min(min(gap.get(s, 1 + reset[s]), 1 + reset[s]) for s, w, _ in arcs if w == x)
    return direct, clocks, max(clocks, f + sum(1 + d for d in depth.values()) + gaps), len(depth)


class Experiment:
    def __init__(self, states, n, arcs):
        self.tables = 1 << n
        self.all = (1 << self.tables) - 1
        self.moves = [[] for _ in range(states)]
        for s, w, t in arcs:
            # One bit per possible table. A raw sample on this edge returns
            # one for the tables with this word in their ON set.
            answer = sum(1 << j for j in range(self.tables) if j >> w & 1)
            self.moves[s].append((t, answer))
        self.pairs = tuple(combinations(range(self.tables), 2))
        self.splits = {}

    def evidence(self):
        # Sweep physical latch signatures to closure. Then take both possible
        # continuations of each diagnosis by every available response.
        stack = [(0, 0)]
        seen = set(stack)
        tests = set()
        for state, latch in stack:
            for target, raw in self.moves[state]:
                sticky = latch | raw
                tests.update((raw, sticky))
                if (target, sticky) not in seen:
                    stack.append((target, sticky))
                    seen.add((target, sticky))
        beliefs = {self.all}
        for yes in sorted(tests):
            beliefs.update({b & mask for b in beliefs for mask in (yes, ~yes)})
        return sorted(beliefs - {0})

    def split(self, yes):
        if yes not in self.splits:
            self.splits[yes] = sum(
                1 << k for k, (a, b) in enumerate(self.pairs) if ((yes >> a) ^ (yes >> b)) & 1
            )
        return self.splits[yes]

    def unresolved(self, belief, maximum=None):
        return sum(
            1 << k
            for k, (a, b) in enumerate(self.pairs)
            if (belief >> a) & (belief >> b) & 1 and (maximum is None or maximum in (a, b))
        )

    def optimum(self, pending, raw_limit, read_limit=None):
        """Shortest physical path. A state stores all table latch values and unresolved pairs."""
        if not pending:
            return 0
        start = (0, 0, pending, raw_limit, read_limit)
        work = deque([(start, 1)])  # sampled reset
        seen = {start}
        while work:
            (state, latch, pairs, raw, reads), clocks = work.popleft()
            reset = (0, 0, pairs, raw, reads)
            if reset not in seen:
                seen.add(reset)
                work.append((reset, clocks + 1))
            for target, output in self.moves[state]:
                sticky = latch | output
                a, b = self.split(output), self.split(sticky)
                for mask, direct, cost in ((0, 0, 0), (a, 1, 1), (b, 0, 1), (a | b, 1, 2)):
                    if direct > raw or (reads is not None and cost > reads):
                        continue
                    left = pairs & ~mask
                    if not left:
                        return clocks + 1
                    if cost and left == pairs:
                        continue
                    after = (
                        target,
                        sticky,
                        left,
                        raw - direct,
                        None if reads is None else reads - cost,
                    )
                    if after not in seen:
                        seen.add(after)
                        work.append((after, clocks + 1))
        return None

    def close(self):
        self.splits.clear()


def controls():
    def test(states, n, arcs, known_high, expected, *, low=0, positive=0):
        exp = Experiment(states, n, arcs)
        belief = sum(
            1 << t
            for t in range(1 << n)
            if t & known_high == known_high and not t & low and (not positive or t & positive)
        )
        require(belief in exp.evidence(), (arcs, belief))
        free = ((1 << n) - 1) ^ (known_high | low)
        d, bound, gap, _ = estimates(n, arcs, free, low)
        pairs = exp.unresolved(belief)
        best = exp.optimum(pairs, d, free.bit_count())
        extra = exp.optimum(pairs, d + 1, free.bit_count())
        require(exp.optimum(exp.unresolved(belief, free | known_high), d) == best, arcs)
        result = (d, bound, gap, best, extra)
        require(result == expected, (arcs, result))
        exp.close()
        return result

    return {
        "one_extra_direct": test(1, 2, [(0, 0, 0), (0, 1, 0)], 0, (0, 4, 4, 4, 3)),
        "forced_hit_fork": test(
            3, 3, [(0, 0, 1), (1, 1, 2), (1, 2, 2), (2, 0, 2)], 1, (2, 4, 6, 6, 6)
        ),
        "forced_hit_chain": test(3, 3, [(0, 0, 1), (1, 1, 2), (2, 2, 2)], 1, (2, 4, 4, 4, 4)),
        "shared_zero_prefix": test(
            2, 3, [(0, 0, 1), (1, 1, 1), (1, 2, 1)], 0, (0, 6, 6, 6, 4), low=1, positive=6
        ),
        "mutual_predecessors": test(
            3, 4, [(0, 0, 1), (0, 1, 2), (1, 2, 1), (1, 3, 1)], 1, (2, 4, 4, 6, 6)
        ),
    }


def main():
    rows = {2: Counter(), 3: Counter()}
    for states, n, arcs in plants():
        row = rows[states]
        row["controllers"] += 1
        exp = Experiment(states, n, arcs)
        for belief in exp.evidence():
            possible = 0
            sure = (1 << n) - 1
            for truth in range(1 << n):
                if belief >> truth & 1:
                    possible |= truth
                    sure &= truth
            require(belief >> possible & 1, (arcs, belief))
            free = possible ^ sure
            for word in range(n):
                if free >> word & 1:
                    require(belief >> (possible ^ (1 << word)) & 1, (arcs, belief, word))
            low = ((1 << n) - 1) ^ possible
            d, lower, gap, sticky = estimates(n, arcs, free, low)
            all_max = exp.unresolved(belief, possible)
            fixed = exp.unresolved(belief)
            best = exp.optimum(fixed, d, free.bit_count())
            cheapest = exp.optimum(all_max, d)
            require(
                best is not None and lower <= gap <= best and best == cheapest,
                (arcs, belief, d, lower, gap, best, cheapest),
            )
            if d:
                require(exp.optimum(all_max, d - 1) is None, (arcs, belief, d))
            row["beliefs"] += 1
            row["already_solved"] += int(not free)
            row["mixed"] += int(bool(d and sticky))
            row["direct_only"] += int(bool(d and not sticky))
            row["prefix_cost_positive"] += int(lower > free.bit_count() + max(1, sticky))
            row["tight"] += int(best == lower)
            row["gap_tight"] += int(best == gap)
            row["max_slack"] = max(row["max_slack"], best - lower)
        exp.close()
    require((rows[2]["controllers"], rows[3]["controllers"]) == (244, 84), rows)
    return {"controls": controls(), "cases": rows}


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, sort_keys=True))
