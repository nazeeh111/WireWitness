"""Independent small-machine checks. No RTL tools, solver or native kernel."""

import unittest
from itertools import combinations, product

from wirewitness import causal, plant
from wirewitness.common import Budget


class Tiny:
    """One bit of input and one arbitrary Boolean tap, sold singly or together."""

    ports = (0, 1)
    free = 0
    independent = 0
    groups = (1, 2, 3)
    costs = (2, 3, 4)
    mask = plant.Plant.mask
    project = plant.Plant.project

    def __init__(self, states, initial, moves):
        self.states, self.initial, self.moves = states, initial, sorted(moves)
        self.out = {q: [] for q in states}
        for i, row in enumerate(self.moves):
            self.out[row[0]].append(i)


def machines():
    # Each (source, input) allows no move or any (tap, event, destination).
    options = [None, *product(range(2), repeat=3)]
    for cells in product(options, repeat=4):
        moves = [
            (j // 2, tap + 2 * (j % 2), event, target, j % 2)
            for j, cell in enumerate(cells)
            if cell is not None
            for tap, event, target in [cell]
        ]
        if moves:
            for initial in ((0,), (1,), (0, 1)):
                # Plant lists only states reachable from the reset image.
                if len(initial) == 2 or any(
                    q in initial and r not in initial for q, _, _, r, _ in moves
                ):
                    yield Tiny(range(2), initial, moves)


def reference(p, symbols, *, suffix=False):
    """Group observation words by the set of states possible after each word.

    From reset, stop at the first length admitting opposite final events.
    From arbitrary states, stop at the first length ruling them out, counting
    only the samples before the current one. A repeated layer settles infinity.
    """
    layer = frozenset([frozenset(p.states if suffix else p.initial)])
    visited, depth = set(), 0
    while layer not in visited:
        visited.add(layer)
        ambiguous, following = False, set()
        for states in layer:
            for word in set(symbols):
                edges = [
                    row
                    for row, symbol in zip(p.moves, symbols, strict=True)
                    if row[0] in states and symbol == word
                ]
                if edges:
                    ambiguous |= len({row[2] for row in edges}) > 1
                    following.add(frozenset(row[3] for row in edges))
        if ambiguous != suffix:
            return (depth if suffix else depth + 1), set().union(*visited)
        layer = frozenset(following)
        depth += 1
    return None, set().union(*visited)


class ReferenceTests(unittest.TestCase):
    def walk(self, p, symbols, path, *, cycle=False):
        self.assertTrue(path)
        for left, right in path:
            self.assertIn(left, range(len(p.moves)))
            self.assertIn(right, range(len(p.moves)))
            self.assertEqual(symbols[left], symbols[right])
        for side in (0, 1):
            rows = [p.moves[edge[side]] for edge in path]
            self.assertEqual([r[3] for r in rows[:-1]], [r[0] for r in rows[1:]])
            if cycle:
                self.assertEqual(rows[-1][3], rows[0][0])
        if not cycle:
            self.assertNotEqual(*(p.moves[i][2] for i in path[-1]))
        return tuple(p.moves[i][0] for i in path[0])

    def collision(self, p, symbols, pair):
        path = list(zip(pair["bad"], pair["clear"], strict=True))
        self.assertTrue(set(self.walk(p, symbols, path)) <= set(p.initial))
        self.assertEqual(p.moves[path[-1][0]][2], 1)
        different = [
            i
            for i, group in enumerate(p.groups)
            if any(p.moves[x][1] & group != p.moves[y][1] & group for x, y in path)
        ]
        self.assertEqual(pair["different"], different)

    def observer(self, p, symbols, seen, budget):
        history, _ = reference(p, symbols, suffix=True)
        cert = causal.suffix(p, symbols, budget)
        causal.check_suffix(p, symbols, cert)
        self.assertEqual(cert["history"], history)
        if history is None:
            start = self.walk(p, symbols, cert["repeat"], cycle=True)
            self.assertEqual(self.walk(p, symbols, cert["exit"]), start)
        else:
            self.assertEqual(cert["repeat"], [])
            self.assertEqual(len(cert["exit"]), history)
            if history:
                self.walk(p, symbols, cert["exit"])

        # In the two-state family, positive or infinite history means the
        # states are incompatible. The longer chains below separate all states.
        lower = 1 if history == 0 else len(p.states)
        self.assertEqual(len(cert["clique"]), lower)
        self.assertEqual(len(set(cert["clique"]) & set(p.states)), lower)
        members, rules = causal.beliefs(p, symbols, budget)
        self.assertEqual(set(members), seen)
        self.assertEqual(len(rules), len(seen))
        self.assertEqual(members[0], frozenset(p.initial))
        for states, row in zip(members, rules, strict=True):
            expected = {
                (word, e[2], e[3]) for e, word in zip(p.moves, symbols, strict=True) if e[0] in states
            }
            self.assertEqual({(k, y, q) for k, (y, t) in row.items() for q in members[t]}, expected)

        monitor = causal.synthesize(p, symbols, lower, budget)
        self.assertEqual(len(monitor["table"]), lower)
        support = monitor["support"]
        self.assertTrue(set(p.initial) <= set(support[0]))
        for states, row in zip(support, monitor["table"], strict=True):
            rules = {k: (y, t) for k, y, t in row}
            self.assertEqual(len(rules), len(row))
            enabled = set()
            for (q, _, alarm, target, _), k in zip(p.moves, symbols, strict=True):
                if q in states:
                    enabled.add(k)
                    output, dest = rules[k]
                    self.assertEqual(output, alarm)
                    self.assertIn(dest, range(lower))
                    self.assertIn(target, support[dest])
            self.assertEqual(set(rules), enabled)

    def test_all_two_state_partial_machines(self):
        count = 0
        for p in machines():
            count += 1
            budget = Budget()
            with self.subTest(initial=p.initial, moves=p.moves):
                good = set()
                for mask in range(4):
                    symbols = [r[1] >> 1 if mask == 2 else r[1] & mask for r in p.moves]
                    self.assertEqual(p.project(mask)[1], symbols)
                    depth, seen = reference(p, symbols)
                    pair = causal.conflict(p, mask, budget)
                    if depth is None:
                        self.assertIsNone(pair)
                        good.add(mask)
                        self.observer(p, symbols, seen, budget)
                    else:
                        self.assertIsNotNone(pair)
                        self.assertEqual(len(pair["bad"]), depth)
                        self.collision(p, symbols, pair)

                plan = causal.discover(p, budget)
                for pair in plan["pairs"]:
                    self.collision(p, [0] * len(p.moves), pair)
                # Exhaust all purchases, including overlapping bundles.
                prices = {}
                for flags in product((0, 1), repeat=3):
                    a, b, both = flags
                    if (3 if both else a + 2 * b) in good:
                        prices[tuple(i for i, bit in enumerate(flags) if bit)] = (
                            2 * a + 3 * b + 4 * both
                        )
                if prices:
                    self.assertEqual(prices[tuple(plan["selected"])], min(prices.values()))
                else:
                    self.assertIsNone(plan["selected"])
                    self.assertEqual(plan["pairs"][-1]["different"], [])
        self.assertEqual(count, 15632)

    def test_free_taps_and_overlapping_costs(self):
        # Report state XOR input. Both bits are indispensable.
        moves = [(q, q + 2 * u, q ^ u, q, u) for q, u in product(range(2), repeat=2)]
        p = Tiny(range(2), (0, 1), moves)
        for bundle in (4, 7):
            p.costs = (2, 3, bundle)
            for free, want in enumerate((min(5, bundle), 3, 2, 0)):
                p.free = free
                plan = causal.discover(p, Budget())
                self.assertEqual(sum(p.costs[i] for i in plan["selected"]), want)
                for pair in plan["pairs"]:
                    self.collision(p, [r[1] & free for r in p.moves], pair)

    def test_longer_lookback_and_nontrivial_pump(self):
        for size in range(3, 7):
            for last in (0, size - 1):
                moves = [(i, 0, 0, i + 1, 0) for i in range(size - 1)]
                p = Tiny(range(size), (0,), [*moves, (size - 1, 0, 1, last, 0)])
                symbols = [0] * size
                self.assertEqual(reference(p, symbols, suffix=True)[0], None if not last else size - 1)
                self.observer(p, symbols, reference(p, symbols)[1], Budget())

    def test_merge_closure(self):
        # All five partitions of three states, independently of union order.
        partitions = [(0, 0, 0), (0, 0, 1), (0, 1, 0), (0, 1, 1), (0, 1, 2)]
        options = [None, *product(range(2), range(3))]
        for cells in product(options, repeat=3):
            rows = [{} if cell is None else {0: cell} for cell in cells]
            for a, b in combinations(range(3), 2):
                possible = [
                    labels
                    for labels in partitions
                    if labels[a] == labels[b]
                    and len(
                        {
                            (labels[q], k, y, labels[t])
                            for q, r in enumerate(rows)
                            for k, (y, t) in r.items()
                        }
                    )
                    == len({(labels[q], k) for q, r in enumerate(rows) for k in r})
                ]
                merged = causal.merge(rows, a, b)
                self.assertEqual(merged is not None, bool(possible))
                if merged:
                    owner, _ = merged
                    canon = {v: j for j, v in enumerate(dict.fromkeys(owner))}
                    self.assertIn(tuple(canon[v] for v in owner), possible)
        # Merging 0 and 1 forces 1 and 2. The latter two share no input,
        # yet the resulting block disagrees on input 1 between 0 and 2.
        rows = [{0: (0, 1), 1: (0, 0)}, {0: (0, 2)}, {1: (1, 2)}]
        self.assertIsNone(causal.merge(rows, 0, 1))
