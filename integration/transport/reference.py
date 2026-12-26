"""Independent finite reference for the four JPEG valid bits observed in simulation."""

from itertools import combinations, product


def advance(table, bits):
    state = 0
    for launch in bits:
        yield state
        state = table[2 * state + launch]


def prefix_tests(table):
    """All 10-bit histories, all subsets. Save an indistinguishable pair if one exists."""
    histories = [(bits, tuple(advance(table, bits))) for bits in product((0, 1), repeat=10)]
    witnesses = {}
    for mask in range(16):
        seen = {}
        for bits, states in histories:
            word = 0
            for t, state in enumerate(states):
                word = (word << 4) | (state & mask)
                previous = seen.setdefault((t, word), bits)
                for delay in (0, 2, 4):
                    if t >= delay and previous[t - delay] != bits[t - delay]:
                        witnesses.setdefault(
                            (delay, mask), {"t": t, "left": previous[: t + 1], "right": bits[: t + 1]}
                        )
    return witnesses


def conflicts(table, delay, mask):
    """A common known phase, zero prior sticky, then an identical all-zero continuation."""
    words = tuple(product((0, 1), repeat=delay))
    future = [tuple(advance(table, w + (0,) * delay))[delay:] for w in words]
    edges = [set() for _ in words]
    for i, j in combinations(range(len(words)), 2):
        for t in range(delay):
            if (future[i][t] ^ future[j][t]) & mask:
                break
            if words[i][t] != words[j][t]:
                edges[i].add(j)
                break

    def clique(nodes):
        best = []
        while len(nodes) > len(best):
            i = min(nodes)
            nodes.remove(i)
            option = [i, *clique(nodes & edges[i])]
            if len(option) > len(best):
                best = option
        return best

    return clique(set(range(len(words))))


def realizes(table, delay, bit, memory):
    """All reachable products of the inferred 16-state model and a trial FIFO."""
    pending = [(0, (), (0,) * memory)]
    seen = set()
    while pending:
        state, past, saved = pending.pop()
        if (state, past, saved) in seen:
            continue
        seen.add((state, past, saved))
        probe = (state >> bit) & 1
        result = saved[0] if saved else probe
        for launch in (0, 1):
            if len(past) == delay and result != (past[0] if past else launch):
                return False
            history = (past + (launch,))[-delay:] if delay else ()
            fifo = (saved + (probe,))[1:]
            pending.append((table[2 * state + launch], history, fifo))
    return True


def evaluate(table):
    if len(table) != 32 or any(not 0 <= x < 16 for x in table):
        raise ValueError("Incomplete four-bit transition table")
    witnesses = prefix_tests(table)
    report = {}
    for d in (0, 2, 4):
        solutions = [(1 << n, i) for n in range(d + 1) for i in range(4) if realizes(table, d, i, n)]
        rows = []
        for mask in range(16):
            cost = sum(p for i, p in enumerate((1, 2, 4, 7)) if mask >> i & 1)
            row = {"mask": mask, "cost": cost}
            rows.append(row)
            candidates = [(states, i) for states, i in solutions if mask >> i & 1]
            if (d, mask) in witnesses:
                if candidates:
                    raise ValueError("A replayable collision contradicts a proposed FIFO")
                row["collision"] = witnesses[d, mask]
            else:
                clique = conflicts(table, d, mask)
                if not candidates or min(candidates)[0] != len(clique):
                    raise ValueError(f"Inconclusive gap at delay {d}, mask {mask}")
                row.update(states=len(clique), clique=clique, bit=min(candidates)[1])
        curve = []
        for capacity in sorted({r["states"] for r in rows if "states" in r}):
            price = min(r["cost"] for r in rows if r.get("states", capacity + 1) <= capacity)
            if not curve or price < curve[-1][1]:
                curve.append([capacity, price])
        report[str(d)] = {"rows": rows, "curve": curve}
    return report
