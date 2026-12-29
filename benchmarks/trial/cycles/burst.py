"""Price the distinct negative words visited per reset segment."""

from collections import defaultdict

from wirewitness import trial_capacity, trial_cover, trial_separation
from wirewitness.common import Budget
from wirewitness.trial_model import Campaign
from wirewitness.trial_readings import selected


def pairs(n):
    # One free bank, then any burst in a selected two-bank region.
    assert n >= 4 and n % 2 == 0
    halt = n // 2 + 2
    moves = []
    for w in range(n):
        q = 2 + w // 2
        moves.extend([(0, w, 0, 1, w), (1, w, 0, q, w), (q, w, 0, q, w % 2)])
    moves.extend((s, n, 1, halt, n) for s in range(halt + 1))
    return Campaign(n.bit_length(), [0], sorted(moves), "boolean")


def propose(c):
    words = [w for w in sorted(c.table) if not c.table[w]]
    bit = {w: 1 << j for j, w in enumerate(words)}
    n = len(words)
    vs = sorted({s // 2 for s in c.nodes})
    code = {s: 1 << j for j, s in enumerate(vs)}
    reach = code.copy()
    for s, w, y, t, _ in c.moves:
        reach[s] |= code[t]
    for v in vs:
        for s in vs:
            if reach[s] & code[v]:
                reach[s] |= reach[v]
    reserve = defaultdict(int)
    for s, w, y, t, _ in c.moves:
        if not y and reach[t] & code[s]:
            reserve[reach[s]] |= bit[w]
    W = {s: reserve[reach[s]] for s in vs}
    value = {s: W[s].bit_count() for s in vs}
    for _ in vs:
        changed = False
        for s, w, _, t, _ in c.moves:
            target = value[s] + ((W[t] | bit.get(w, 0)) & ~W[s]).bit_count()
            if target > n:
                return None
            if target > value[t]:
                value[t] = target
                changed = True
        if not changed:
            break
    cap = max(value.values())
    if not 0 < cap < n:
        return None
    return {"cap": cap, "reserve": W, "level": value, "bit": bit}


def bounds(c, d):
    cap, W, h, B = (d[k] for k in ("cap", "reserve", "level", "bit"))
    assert c.family == "boolean" and 0 < cap <= len(B)
    assert B == {w: 1 << j for j, w in enumerate(sorted(w for w, y in c.table.items() if not y))}
    assert set(h) == set(W) == {s // 2 for s in c.nodes}
    assert all(type(k) is int and 0 <= k <= cap for k in h.values())
    assert all(type(k) is int and 0 <= k < (1 << len(B)) for k in W.values())
    assert W[c.start // 2].bit_count() <= h[c.start // 2]
    for s, w, y, t, _ in c.moves:
        assert h[s] + ((W[t] | B.get(w, 0)) & ~W[s]).bit_count() <= h[t]
    batches = (len(B) + cap - 1) // cap
    return len(c.table) + batches, len(c.table) - len(B) + batches


def build(c, d, *, return_path=False):
    clocks, reads = bounds(c, d)
    W, B = d["reserve"], d["bit"]
    pending = set(c.table)
    path = [[-1, 0]]
    at = c.start
    while pending and len(path) < clocks:
        options = []
        left = sum(B.get(w, 0) for w in pending)
        for a in c.arcs[at]:
            if a.raw or not a.hits:
                continue
            _, w, y, t, _ = c.moves[a.move]
            if w not in pending:
                continue
            delta = (W[t] | B.get(w, 0)) & ~W[at // 2]
            options.append((y, (delta & ~left).bit_count(), -w, a.move, a.target))
        if options:
            _, _, neg, i, at = min(options)
            pending.remove(-neg)
            path.append([i, 0])
        elif at != c.start:
            path.append([-1, 0])
            at = c.start
        else:
            return None
    if pending:
        return None
    steps = c.play(path)
    if len(steps) != clocks or len(selected(steps)) != reads:
        return None
    return path if return_path else steps


if __name__ == "__main__":
    for n in [4, 6, 10, 12, 14, 24, 32, 64, 126]:
        c = pairs(n)
        budget = Budget(30, max_calls=0)
        base = trial_separation.check(c, trial_separation.choose(c))
        p = trial_cover.propose(c, base, budget)
        q = trial_capacity.propose(c, base, budget)
        d = propose(c)
        clk, reads = bounds(c, d)
        test = build(c, d)
        if not test:
            print(n, "no tight construction")
            continue
        assert clk == n + 1 + (n + 2) // 3 and reads == 1 + (n + 2) // 3
        print(
            n,
            len(c.moves),
            base,
            trial_cover.check(c, p).lower if p else None,
            trial_capacity.check(c, q).lower if q else None,
            reads,
            clk,
            flush=True,
        )
