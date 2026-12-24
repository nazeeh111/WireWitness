"""Exact tiny-plant oracle. No compiler plant, pricing, packing or proof code is used."""

import shutil
import unittest
from collections import defaultdict
from functools import cache, partial
from itertools import product


def pack(groups, cap):
    """Enumerate possible next data cells for one value of the next sticky bit."""
    # Each group is the image of one deterministic update argument. Its
    # members must travel together. The code numbers themselves are immaterial.
    bags = {frozenset(g) for g in groups}
    # If a group is covered by another, it can always follow the latter's
    # update. Further merging buys nothing when spare codes are available.
    bags = [b for b in bags if not any(b < c for c in bags)]
    if len(bags) > 9:
        raise AssertionError("oracle partition too large")
    count = min(len(bags), cap)

    def assign(i, cells):
        if len(cells) + len(bags) - i < count:
            return
        if i == len(bags):
            yield frozenset(cells)
            return
        if len(cells) < count:
            yield from assign(i + 1, [*cells, bags[i]])
        for j, cell in enumerate(cells):
            yield from assign(i + 1, [*cells[:j], cell | bags[i], *cells[j + 1 :]])

    return set(assign(0, []))


def possible(edges, delay, history, cap, *, feedback=True):
    """A cell holds all feasible (plant state, event queue) pairs at one data code.

    At each elapsed time a rule reads the code, previous sticky and current
    observation. Every image of that triple needs one common destination.
    Codes may be renamed separately for each time and sticky value.
    """
    fill = delay + history
    active, dead = set(), set()

    def visit(age, slots):
        node = age, slots
        if node in active:
            # Age saturates only once valid. Repeating this path (renaming
            # the data codes as necessary) covers arbitrarily long traces.
            return True
        if node in dead:
            return False
        if len(active) > 150 or len(dead) > 2000:
            raise AssertionError("oracle case too large")
        groups = [[], []]
        for sticky, cells in enumerate(slots):
            for cell in cells:
                answers, images = {}, defaultdict(set)
                for state, queue in cell:
                    for word, event, dst in edges[state]:
                        pending = queue + (event,)
                        alarm = pending[0] if age == fill else 0
                        if answers.setdefault(word, alarm) != alarm:
                            dead.add(node)
                            return False
                        images[word].add((dst, pending[1:]))
                for word, image in images.items():
                    groups[(sticky | answers[word]) if feedback else 0].append(image)
        active.add(node)
        choices = [pack(g, cap) for g in groups]
        if len(choices[0]) * len(choices[1]) > 20000:
            raise AssertionError("oracle branching too large")
        for nxt in product(*choices):
            if visit(min(fill, age + 1), nxt):
                return True
        active.remove(node)
        dead.add(node)
        return False

    initial = frozenset((s, (0,) * delay) for s in edges)
    return visit(0, (frozenset([initial]), frozenset()))


def minimum(edges, delay, history, **options):
    # Every later window also starts in a reachable state. A first-report
    # collision defeats unlimited memory. Otherwise storing the last D+H
    # observed words gives an upper bound, with arbitrary startup behavior.
    paths = [(s, (), ()) for s in edges]
    for _ in range(delay + history):
        paths = [
            (dst, tape + (word,), hits + (event,))
            for s, tape, hits in paths
            for word, event, dst in edges[s]
        ]
    answers = {}
    for s, tape, hits in paths:
        for word, event, _ in edges[s]:
            alarm = (hits + (event,))[history]
            if answers.setdefault(tape + (word,), alarm) != alarm:
                return None
    assert answers, "no eligible target in fixture"
    for cap in range(1, len({tape for _, tape, _ in paths}) + 1):
        if possible(edges, delay, history, cap, **options):
            return cap
    raise AssertionError("failed to realize the direct window")


def stream(allowed, hits, visible):
    """Two stages storing previous inputs. Enumerate every legal state from reset."""
    masks = {"d": 0xAA, "p": 0xCC, "q": 0xF0, "z": 0xC0}
    edges, todo = {}, [0]
    for s in todo:
        edges[s] = []
        for d in (0, 1):
            i = 2 * s + d
            if allowed >> i & 1:
                dst = i % 4
                word = tuple((masks[pin] >> i) & 1 for pin in visible)
                edges[s].append((word, hits >> i & 1, dst))
                if dst not in todo:
                    todo.append(dst)
    return edges


def cycle(length, taps, events, visible):
    assert visible == ("u",)
    return {i: [(taps >> i & 1, events >> i & 1, (i + 1) % length)] for i in range(length)}


def prices(build, cfg, delay, history):
    @cache
    def score(pins):
        return minimum(build(pins), delay, history)

    plans = {}
    actions = cfg["candidates"]
    for flags in product((False, True), repeat=len(actions)):
        selected = tuple(i for i, flag in enumerate(flags) if flag)
        cost = sum(actions[i]["cost"] for i in selected)
        pins = set(cfg["observed"]).union(*(actions[i]["signals"] for i in selected))
        plans[selected] = score(tuple(sorted(pins))), cost
    best = []
    for states, cost in sorted({p for p in plans.values() if p[0] is not None}):
        if not best or cost < best[-1][1]:
            best.append((states, cost))
    return best, plans


SHIFT = """module sample(input clk, rst, d, output reg p, q, output wire z);
    assign z = p && q;
    always @(posedge clk) begin
        p <= rst ? 0 : d;
        q <= rst ? 0 : p;
    end
endmodule"""

BASE = {
    "top": "sample",
    "sources": ["sample.sv"],
    "clock": "clk",
    "reset": {"signal": "rst", "active": 1},
    "start": "reachable",
}


def fixtures():
    # The reference interprets bit (4*q + 2*p + d) of each mask. The
    # compiler sees named RTL signals and ordinary predicate expressions.
    taps = [("p", 3), ("q", 8)]
    ties = taps + [("dp", 3), ("pq", 8)]
    for name, d, h, event, bits, allow, free, menu, expected in [
        # z reveals only 11. It merges 01 with 11 but 00, 01 and 10
        # require distinct states. The three- and four-state prices differ.
        ("same_bits", 2, 0, "d", 0xAA, 255, "d", [("z", 1), *taps], [(1, 8), (2, 3), (3, 1), (4, 0)]),
        ("tied", 2, 0, "d", 0xAA, 255, "d", ties, [(1, 8), (2, 3), (4, 0)]),
        ("paid", 2, 0, "d", 0xAA, 255, "", [("d", 1), *taps], [(1, 8), (2, 3), (4, 1)]),
        ("spacing", 3, 0, "d", 0xAA, 0x77, "d", taps, [(2, 8), (3, 3), (5, 0)]),
        ("run", 0, 2, "!d && !p && !q", 1, 255, "d", taps, [(1, 11), (2, 3), (3, 0)]),
        ("both", 1, 1, "d ^ p", 0x66, 255, "d", taps, [(1, 11), (2, 3), (4, 0)]),
        ("hidden", 0, 0, "p", 0xCC, 255, "d", [("q", 2)], []),
        ("later", 0, 1, "p", 0xCC, 255, "d", [("q", 2)], [(2, 0)]),
        ("overlap", 0, 0, "d ^ p", 0x66, 255, "", [("dq", 2), ("pq", 3), ("dp", 5)], [(1, 5)]),
        # Every positive report ends at a dead state. It must still be paid for.
        ("terminal", 1, 0, "d", 0xAA, 0x0F, "q", [("d", 1), ("p", 4)], [(1, 4), (2, 1)]),
        ("already", 1, 0, "d", 0xAA, 255, "p", [], [(1, 0)]),
    ]:
        actions = [{"name": pins, "signals": list(pins), "cost": price} for pins, price in menu]
        assume = {255: [], 0x77: ["!(p && d)"], 0x0F: ["!q"]}[allow]
        cfg = dict(BASE, event=event, observed=list(free), candidates=actions, assume=assume)
        yield name, d, h, cfg, SHIFT, partial(stream, allow, bits), expected

    # Implementation search can leave a gap. No correct lower bound may
    # rule out either a time-varying rule or the use of previous alarms.
    for name, d, h, n, taps, hits in [
        ("time", 0, 2, 5, 0x19, 0x14),
        ("feedback", 1, 2, 8, 0x5C, 0x24),
        ("combined", 3, 0, 8, 0xB0, 0xF9),
    ]:
        rtl = f"""module sample(input clk, rst, output wire u, hit);
    reg [2:0] phase;
    localparam [7:0] OBS = 8'd{taps}, EVENTS = 8'd{hits};
    assign u = OBS[phase];
    assign hit = EVENTS[phase];
    always @(posedge clk)
        if (rst || phase == 3'd{n - 1}) phase <= 0;
        else phase <= phase + 1'b1;
endmodule"""
        cfg = dict(BASE, event="hit", observed=["u"], candidates=[])
        yield name, d, h, cfg, rtl, partial(cycle, n, taps, hits), [(2, 0)]


class ExactOracle(unittest.TestCase):
    def test_all_three_input_functions(self):
        # Every two-bit prefix is realizable with sticky clear. Two suffixes
        # are equivalent iff they agree on the next two answers for every
        # continuation. After those answers their old bits have shifted out.
        for bits in range(256):
            classes = {
                tuple(bits >> (2 * s + d) & 1 for d in range(2))
                + tuple(bits >> (4 * (s % 2) + w) & 1 for w in range(4))
                for s in range(4)
            }
            self.assertEqual(minimum(stream(255, bits, "d"), 0, 2), len(classes), bits)

    def test_elapsed_time_can_save_a_state(self):
        # Exhaust the 16 possible initial maps on two observations and
        # all 256 two-state updates indexed by data, sticky and observation.
        # An output table exists iff every revisited argument agrees.
        edges = cycle(5, 0x19, 0x14, ("u",))
        self.assertEqual(minimum(edges, 0, 2), 2)

        def stationary(start, update):
            todo, seen, answers = set(), set(), {}
            for s in edges:
                x, _, a = edges[s][0]
                y, _, b = edges[a][0]
                todo.add((b, start >> (2 * x + y) & 1, 0))
            while todo:
                s, code, sticky = todo.pop()
                seen.add((s, code, sticky))
                x, alarm, dst = edges[s][0]
                arg = 4 * sticky + 2 * code + x
                if answers.setdefault(arg, alarm) != alarm:
                    return False
                nxt = dst, update >> arg & 1, sticky | alarm
                if nxt not in seen:
                    todo.add(nxt)
            return True

        self.assertFalse(any(stationary(a, b) for a in range(16) for b in range(256)))

    def test_prices(self):
        for name, d, h, cfg, _, build, expected in fixtures():
            with self.subTest(name=name):
                self.assertEqual(prices(build, cfg, d, h)[0], expected)
                if name in ("feedback", "combined"):
                    self.assertEqual(minimum(build(("u",)), d, h, feedback=False), 3)


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "needs Yosys and Z3")
class Differential(unittest.TestCase):
    def test_allocation(self):
        from wirewitness.allocation import Allocation
        from wirewitness.engine import Project

        for name, d, h, cfg, rtl, build, _ in fixtures():
            with self.subTest(name=name):
                best, plans = prices(build, cfg, d, h)
                project = Project(cfg, {"sample.sv": rtl})
                r = Allocation(project, delay=d, history=h, timeout=45).report()
                for cut in r["cuts"]:
                    for buy, (states, _) in plans.items():
                        if states is not None and set(buy).isdisjoint(cut["separators"]):
                            self.assertEqual(cut["kind"], "packing")
                            self.assertLessEqual(cut["states"], states)

                curve = [(p["states"], p["cost"]) for p in r["points"]]
                if not best:
                    self.assertEqual((r["status"], r["complete"], curve), ("hidden", True, []))
                    continue
                self.assertTrue(curve)
                self.assertLessEqual(r["minimum_states_lower"], best[0][0])
                if r["complete"]:
                    self.assertEqual(r["status"], "exact")
                    self.assertEqual(curve, best)
                else:
                    self.assertEqual(r["status"], "partial")
                    self.assertIn(name, ("same_bits", "time", "feedback", "combined"))
                    # A partial curve certifies every price from its first
                    # feasible threshold up. It need not attain that price
                    # with the smallest possible reporter.
                    cap = curve[0][0]
                    lowest = min(c for k, c in best if k <= cap)
                    self.assertEqual(curve, [(cap, lowest)] + [p for p in best if p[0] > cap])
                for i, point in enumerate(r["points"]):
                    high = curve[i + 1][0] - 1 if i + 1 < len(curve) else None
                    self.assertEqual(point["price_through"], high)
                    self.assertEqual(point["bits"], (point["states"] - 1).bit_length())
                    if point["minimal_at_price"]:
                        self.assertIn(curve[i], best)
                    minimum_states, price = plans[tuple(sorted(point["selected"]))]
                    self.assertEqual(price, point["cost"])
                    self.assertIsNotNone(minimum_states)
                    self.assertLessEqual(minimum_states, point["states"])


if __name__ == "__main__":
    unittest.main()
