"""Host-only adaptive check of the entry price against a physical Bellman search.

Synthetic priors are arbitrary consistent OR clauses, not necessarily
captures realizable on the sampled graph. Each edge permits a free
sticky reading and an optional simultaneous direct reading. The policy
may choose its next edge or reset based on both answers.
"""

import json
import random
from collections import Counter, defaultdict
from dataclasses import replace
from functools import cache

from wirewitness import trial_entry as entry
from wirewitness import trial_inference as infer
from wirewitness.spec import require
from wirewitness.trial_model import Campaign

SEED = 95163
DRAWS = 350


def policy(arcs, tables):
    """One bit per table. Keep its actual latch value, without any target mask."""
    moves = defaultdict(list)
    for s, w, t in arcs:
        alarm = sum(1 << j for j, table in enumerate(tables) if table >> w & 1)
        moves[s].append((alarm, t))

    @cache
    def wins(left, state, live, sticky, direct):
        if live.bit_count() == 1:
            return True
        if left <= 0:
            return False
        for alarm, target in moves[state]:
            high = live & (sticky | alarm)
            low = live ^ high
            # Always observe sticky after the edge. All possible replies must win.
            if all(wins(left - 1, target, b, b & high, direct) for b in (high, low) if b):
                return True
            # The pre-edge alarm can split only the sticky-high branch.
            if direct and high & alarm and high & ~alarm:
                parts = (high & alarm, high & ~alarm, low)
                if all(wins(left - 1, target, b, b & high, direct - 1) for b in parts if b):
                    return True
        if state or sticky:
            return wins(left - 1, 0, live, 0, direct)
        return False

    def possible(direct, clocks):
        return wins(clocks - 1, 0, (1 << len(tables)) - 1, 0, direct)

    return possible, wins.cache_info


def closed(task):
    values = task.seeds[:]
    require(set(values) <= {0, 1}, "Expected fully seeded NAND network")
    for a, b in task.gates:
        values.append(1 - (values[a] & values[b]))
    return values[task.root] == 0


def campaign(words, arcs):
    moves = [(s, w, 0, t, i) for i, (s, w, t) in enumerate(arcs)]
    return Campaign((words - 1).bit_length(), [0], moves, "boolean")


def control():
    """Two sticky tests each need reset, zero prefix and target. One more direct costs one."""
    arcs = [(0, 0, 1), (1, 1, 1), (1, 2, 1), (1, 3, 1)]
    c = campaign(4, arcs)
    f = infer.Findings({0: 0}, {}, frozenset([1, 2, 3]))
    price = entry.propose(c, f, 1)
    possible, _ = policy(arcs, range(0, 16, 2))
    require(price.lower == 7 and possible(1, 7) and not possible(1, 6), "Bad control")
    require(closed(entry.question(c, f, 1, price)), "Rejected sound control")
    # Raise the total and a fee together to preserve the sum equality.
    bad = replace(price, lower=8, fees=price.fees | {1: price.fees[1] + 1})
    require(not closed(entry.question(c, f, 1, bad)), "Accepted an overcharged word")
    return {"optimum": price.lower, "surcharge": price.surcharge, "rejected": bad.lower}


def study():
    rng = random.Random(SEED)
    stats = Counter()
    examples = {}
    for i in range(DRAWS):
        words, states = rng.randint(1, 4), rng.randint(1, 5)
        arcs = [(j, rng.randrange(words), j + 1) for j in range(states - 1)]
        arcs += [(rng.randrange(states), w, rng.randrange(states)) for w in range(words)]
        arcs += [
            (rng.randrange(states), rng.randrange(words), rng.randrange(states))
            for _ in range(rng.randrange(6))
        ]
        secret = rng.randrange(1 << words)
        pools = [rng.randrange(1, 1 << words) for _ in range(rng.randrange(4))]
        tables = [y for y in range(1 << words) if all(bool(y & p) == bool(secret & p) for p in pools)]
        rows = [
            infer.Sample(
                1, j, "sticky", int(bool(secret & p)), frozenset(w for w in range(words) if p >> w & 1)
            )
            for j, p in enumerate(pools, 1)
        ]
        f = infer.classify(set(range(words)), rows)
        require(max(tables) == sum(1 << w for w in f.maximum), "Changed maximum")
        require(bool(f.free) == (len(tables) > 1), "Changed ambiguity")
        if not f.free:
            continue
        c = campaign(words, arcs)
        _, plan = infer.recovery(c, f, None, separate=True)
        possible, info = policy(arcs, tables)
        stats["ambiguous"] += 1
        stats["coupled_priors"] += int(len(tables) < 1 << len(f.free))
        for cap in range(sum(q.raw for q in plan), len(f.free) + 1):
            price = entry.propose(c, f, cap)
            chain = entry.chain(c, f, None, cap)
            clocks = len(infer.commands(c, chain))
            require(sum(q.raw for q in chain) <= cap, "Direct allowance exceeded")
            raised = entry.propose(c, f, cap, strengthen=True)
            require(raised.lower >= price.lower, "Lower bound weakened")
            require(closed(entry.question(c, f, cap, raised)), "Residual NAND check failed")
            require(not possible(cap, raised.lower - 1), "Overclaim with a residual")
            stats["carry_stronger"] += int(raised.lower > price.lower)
            stats["carry_tight"] += int(possible(cap, raised.lower))
            require(closed(entry.question(c, f, cap, price)), "NAND check failed")
            require(not possible(cap, price.lower - 1), f"Overclaim at draw {i}, cap {cap}")
            require(possible(cap, clocks), f"Unattainable drive at draw {i}, cap {cap}")
            stats["budgets"] += 1
            stats["positive_surcharge"] += int(price.surcharge > 0)
            for name, miss in (
                ("chain_long", clocks > price.lower and possible(cap, clocks - 1)),
                ("price_loose", clocks > price.lower and not possible(cap, price.lower)),
            ):
                stats[name] += int(miss)
                if miss and name not in examples:
                    examples[name] = {
                        "draw": i,
                        "arcs": arcs,
                        "tables": tables,
                        "direct_limit": cap,
                        "entry": price.lower,
                        "optimum": next(d for d in range(1, clocks + 1) if possible(cap, d)),
                        "chain": clocks,
                    }
        stats["memoized_states"] += info().currsize
    return {
        "seed": SEED,
        "draws": DRAWS,
        "counts": stats,
        "negative_examples": examples,
        "overcharge_control": control(),
    }


if __name__ == "__main__":
    print(json.dumps(study(), indent=2, sort_keys=True))
