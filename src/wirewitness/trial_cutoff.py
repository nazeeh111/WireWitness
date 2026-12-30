"""Finite distance certificates for follow-up tests with a direct-read budget.

Search only supplies sparse distance labels. The Rattle question checks
their local inequalities against every outgoing move, including reset.
Unlisted nodes have the proposed lower bound as their distance.
"""

from collections import defaultdict

from .horizon_claims import less
from .spec import integer, require
from .trial_claims import QuestionLimit, _add, _Network
from .trial_separation import states

MAX_ROWS = 1024
MAX_ARCS = 4096


def propose(c, result, limit, clocks):
    """Record reachable prefixes shorter than the drive, or decline the refinement."""
    start = c.start // 2
    first = (start, True, 0, 0)
    ranks = {first: 1}
    queue = [first]
    arcs = defaultdict(list)
    bits = {w: 1 << j for j, w in enumerate(sorted(result.free))}
    goal = (1 << len(bits)) - 1
    for s, w, _, t, _ in c.moves:
        arcs[s].append((t, bits.get(w, 0), w in result.zero))
    work = MAX_ARCS
    for node in queue:
        s, quiet, mask, used = node
        work -= 1 + len(arcs[s])
        if mask == goal or work < 0:
            return None
        depth = ranks[node] + 1
        if depth >= clocks:
            continue
        targets = [(start, True, mask, used)]
        for t, bit, low in arcs[s]:
            targets.append((t, quiet and low, mask | bit if quiet else mask, used))
            if not quiet and bit and not bit & mask and used < limit:
                targets.append((t, False, mask | bit, used + 1))
        for target in targets:
            if target not in ranks:
                if len(ranks) >= MAX_ROWS:
                    return None
                ranks[target] = depth
                queue.append(target)
    return ranks


def question(c, result, limit, clocks, ranks):
    """The indices come from the project. No transition list comes from discovery."""
    integer(limit, "direct budget", 0, len(result.free))
    integer(clocks, "drive lower bound", 2, 65536)
    require(c.family == "boolean" and result.free and result.conflict is None, "Need free words")
    require(0 < len(ranks) <= MAX_ROWS, "Invalid distance table size")
    vertices = set(states(c))
    free = sorted(result.free)
    full = (1 << len(free)) - 1
    width = clocks.bit_length()
    labels = {}
    seeds = {f"zero:{w}": int(w in result.zero) for w in sorted(c.table)}
    for i, (node, depth) in enumerate(ranks.items()):
        s, quiet, mask, raw = node
        require(type(s) is int and s in vertices and type(quiet) is bool, "Invalid distance state")
        integer(mask, "covered words", 0, full)
        integer(raw, "direct readings", 0, limit)
        integer(depth, "distance", 1, clocks - 1)
        labels[node] = i
        for j in range(width):
            seeds[f"rank:{i}:{j}"] = depth >> j & 1
    n = _Network(seeds)
    one = [1] + [0] * (width - 1)
    default = [clocks >> j & 1 for j in range(width)]
    distance = {node: [n.wire[f"rank:{i}:{j}"] for j in range(width)] for node, i in labels.items()}
    start = c.start // 2
    checks = [n.inv(less(n, one, distance.get((start, True, 0, 0), default)))]
    arcs = defaultdict(set)
    for s, w, _, t, _ in c.moves:
        arcs[s].add((w, t))
    words = {w: j for j, w in enumerate(free)}
    work = MAX_ARCS
    for (s, quiet, mask, raw), d in distance.items():
        work -= len(arcs[s]) + 1
        require(work >= 0, "Too many distance checks")
        if mask == full:
            checks.append(n.inv(less(n, d, default)))
        step = _add(n, d, one, checks=checks)

        def valid(t, clean, seen, used, step=step):
            return n.inv(less(n, step, distance.get((t, clean, seen, used), default)))

        checks.append(valid(start, True, mask, raw))
        for w, t in sorted(arcs[s]):
            credit = mask | (1 << words[w]) if w in words else mask
            if quiet:
                # A zero preserves the quiet prefix. The first possible high
                # consumes it and credits that word even without a sample.
                zero = n.wire[f"zero:{w}"]
                clean = valid(t, True, mask, raw)
                dirty = valid(t, False, credit, raw)
                checks.extend([n.nand(zero, n.inv(clean)), n.nand(n.inv(zero), n.inv(dirty))])
            else:
                checks.append(valid(t, False, mask, raw))
                if credit != mask and raw < limit:
                    checks.append(valid(t, False, credit, raw + 1))
    return n.problem(
        f"Distance cut forces {clocks} clocks at up to {limit} direct reads", n.inv(n.all(checks))
    )


def refine(c, result, limit, clocks):
    ranks = propose(c, result, limit, clocks)
    if ranks is None:
        return None
    try:
        claim = question(c, result, limit, clocks, ranks)
    except QuestionLimit:
        return None
    record = {
        "format": "wirewitness.recovery-clock/1",
        "free_words": sorted(result.free),
        "direct_limit": limit,
        "clocks": clocks,
        "ranks": [[*node, depth] for node, depth in ranks.items()],
    }
    return claim, record
