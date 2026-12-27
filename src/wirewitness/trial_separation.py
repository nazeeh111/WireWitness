"""A reading lower bound over every drive length and every legal placement.

Each charged rival differs on a nonempty set of legal input words. No
word may expose two. After the first reference hit at most the one rival
that missed that hit can still disagree with sticky. Before the hit,
track which rival could already have fired on a reference-low prefix.
"""

from __future__ import annotations

from collections import defaultdict, deque

from .spec import integer, require


def states(c):
    return sorted({n // 2 for n in c.nodes})


def choose(c):
    """Propose a packing. A greedy choice can leave a gap."""
    # A bit denotes a realizable alternative, not an assignment to a pin.
    owners = dict.fromkeys(c.table, 0)
    for j, words in enumerate(c.goals):
        for w in words:
            owners[w] |= 1 << j

    # Propagate the union of possible prior false positives over all quiet
    # paths. Two bits in one set can come from mutually exclusive prefixes.
    outgoing = defaultdict(list)
    for s, w, y, t, _ in c.moves:
        if not y and s in c.quiet:
            outgoing[s].append((owners[w], t))
    seen = dict.fromkeys(c.quiet, 0)
    pending = deque(sorted(seen))
    queued = set(pending)
    while pending:
        s = pending.popleft()
        queued.remove(s)
        for mask, t in outgoing[s]:
            add = (seen[s] | mask) & ~seen[t]
            if add:
                seen[t] |= add
                if t not in queued:
                    pending.append(t)
                    queued.add(t)

    conflict = [1 << i for i in range(len(c.goals))]

    def forbid(one, others):
        while one:
            bit = one & -one
            conflict[bit.bit_length() - 1] |= others
            one ^= bit

    for mask in owners.values():
        forbid(mask, mask)
    for s, arcs in outgoing.items():
        for mask, _ in arcs:
            if mask:
                # An earlier occurrence on one path and a new occurrence
                # on its continuation can be covered by a single sticky read.
                forbid(mask, seen[s])
                forbid(seen[s], mask)

    chosen = []
    remaining = (1 << len(conflict)) - 1
    while remaining:
        possible = (i for i in range(len(conflict)) if remaining >> i & 1)
        j = min(possible, key=lambda k: (conflict[k] & remaining).bit_count())
        chosen.append(j)
        remaining &= ~conflict[j]
    chosen.sort()

    # Tag 0 means none, 1..k mean a particular rival, k+1 overapproximates
    # several possible rivals, and k+2 excludes reference-low histories.
    def tag(s):
        if s not in seen:
            return len(chosen) + 2
        ids = [i for i, j in enumerate(chosen, 1) if seen[s] >> j & 1]
        return len(chosen) + 1 if len(ids) > 1 else sum(ids)

    return {"groups": chosen, "marks": [tag(s) for s in states(c)]}


def labels(c, proof):
    """Validate the encoding. Local comparisons suffice, even on replay."""
    require(isinstance(proof, dict) and set(proof) == {"groups", "marks"}, "Bad separation proof")
    ids = proof["groups"]
    require(
        isinstance(ids, list)
        and 1 <= len(ids) <= len(c.goals)
        and all(type(i) is int and 0 <= i < len(c.goals) for i in ids)
        and ids == sorted(set(ids)),
        "Invalid separated rivals",
    )
    marks = proof["marks"]
    vertices = states(c)
    require(isinstance(marks, list) and len(marks) == len(vertices), "Bad separation table")
    mixed, outside = len(ids) + 1, len(ids) + 2
    mark = {s: integer(x, "separation mark", 0, outside) for s, x in zip(vertices, marks, strict=True)}
    tag = dict.fromkeys(c.table, 0)
    for i, j in enumerate(ids, 1):
        for w in c.goals[j]:
            require(tag[w] == 0, "One alarm reading could expose two charged rivals")
            tag[w] = i
    return mark, tag, mixed, outside


def check(c, proof):
    """An inductive invariant for a single reference-low prefix."""
    mark, tag, mixed, outside = labels(c, proof)
    require(mark[c.start // 2] != outside, "Separation excludes the reset state")
    for s, w, y, t, _ in c.moves:
        if y or mark[s] == outside:
            continue
        require(
            mark[t] != outside
            and (mark[s] == 0 or mark[t] in (mixed, mark[s]))
            and (tag[w] == 0 or mark[t] in (mixed, tag[w])),
            "A false positive can escape the separation table",
        )
        require(
            tag[w] == 0 or mark[s] in (0, tag[w]),
            "One sticky reading could expose two charged rivals",
        )
    return len(proof["groups"])
