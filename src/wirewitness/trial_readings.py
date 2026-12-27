"""Explain why each observation is present on a fixed test drive.

Sites 2*i and 2*i+1 denote the pre-edge alarm and post-edge sticky bit
on zero-based step i. The public report uses one-based edges. An error
is a nonempty set of legal pin words on which an alternative disagrees.
"""

from __future__ import annotations

from .common import Limit
from .logic import FALSE, Graph, bit
from .solver import Oracle
from .spec import integer, require

# Limit the cross product before materializing per-rival site sets. The
# individual clock and word limits do not bound this scratch space tightly.
MAX_RESPONSES = 1 << 20


def _room(steps, rivals):
    if len(steps) * len(rivals) > MAX_RESPONSES:
        raise Limit(f"More than {MAX_RESPONSES:,} clock and rival pairs. Use a smaller trial.")


def cube(width, high):
    """The strongest conjunction accepting the listed words, or false."""
    if not high:
        return None
    value = min(high)
    fixed = (1 << width) - 1
    for w in high:
        fixed &= ~(w ^ value)
    return fixed, value & fixed


def selected(steps):
    return {
        2 * i + j
        for i, row in enumerate(steps)
        if row
        for j, k in enumerate(("raw", "read"))
        if row[k]
    }


def different(steps, flips):
    """All sites distinguishing an alternative, even sites outside the test."""
    old = 0
    seen = set()
    for i, s in enumerate(steps):
        if s is None:
            old = 0
            continue
        alarm = s["alarm"] ^ (s["word"] in flips)
        if alarm != s["alarm"]:
            seen.add(2 * i)
        old |= alarm
        if old != s["sticky"]:
            seen.add(2 * i + 1)
    return seen


def _alternatives(c, steps):
    """Untrusted graph for finding a rival when single errors are insufficient."""
    g = Graph()
    if c.family == "boolean":
        words = {w: g.var(str(w)) for w in c.table}
    else:
        omit = g.var("false")
        words = {
            w: g.all([-omit] + [-g.var(f"deny:{i}:{w >> i & 1}") for i in range(c.width)])
            for w in c.table
        }
    equal = {}
    sticky = FALSE
    for i, s in enumerate(steps):
        if s is None:
            sticky = FALSE
            continue
        alarm = words[s["word"]]
        sticky = g.lor(sticky, alarm)
        equal[2 * i] = alarm if s["alarm"] else -alarm
        equal[2 * i + 1] = sticky if s["sticky"] else -sticky
    return g, words, equal


def propose(c, steps, budget):
    """Strip redundant readings and retain an explicit counterexample to each deletion."""
    _room(steps, c.goals)
    keep = selected(steps)
    # The minimal disagreement sets usually supply all witnesses directly.
    rows = [(different(steps, set(group)), group) for group in c.goals]
    rows.sort(key=lambda r: (len(r[0]), len(r[1]), r[1]))
    chosen = {}

    def take(site, flips, delta):
        require(delta & keep == {site}, "An alternative does not isolate the chosen reading")
        chosen[site] = list(flips)

    for delta, flips in rows:
        hit = delta & keep
        if len(hit) == 1:
            site = next(iter(hit))
            if site not in chosen:
                take(site, flips, delta)
    if keep != chosen.keys():
        graph, words, equal = _alternatives(c, steps)
        with Oracle(graph, budget) as oracle:
            for site in sorted(keep - chosen.keys()):
                literals = [equal[j] if j != site else -equal[j] for j in sorted(keep)]
                if not oracle.sat(literals):
                    keep.remove(site)
                    continue
                values = graph.evaluate(oracle.model())
                flips = sorted(w for w, ref in words.items() if bit(values, ref) != c.table[w])
                take(site, flips, different(steps, set(flips)))
    return [[i, chosen[i]] for i in sorted(keep)]


def apply(c, steps, rows):
    """Check membership and every distinguishing site. Never ask a solver on replay."""
    possible = selected(steps)
    require(isinstance(rows, list) and 1 <= len(rows) <= len(possible), "Invalid reading count")
    kept = {}
    seen = set()
    last = -1
    for row in rows:
        require(isinstance(row, list) and len(row) == 2, "Malformed reading witness")
        i, words = row
        integer(i, "reading site", 0, 2 * len(steps) - 1)
        require(i in possible and i > last, "Unexpected or repeated reading")
        last = i
        require(
            isinstance(words, list)
            and 0 < len(words) <= len(c.table)
            and all(type(w) is int and w in c.table for w in words)
            and words == sorted(set(words)),
            "Expected distinct legal words",
        )
        key = tuple(words)
        require(key not in seen, "Repeated deletion witness")
        seen.add(key)
        kept[i] = words

    _room(steps, kept)
    outputs = {}
    for i, words in kept.items():
        flips = set(words)
        if c.family == "cube":
            high = {w for w, y in c.table.items() if y ^ (w in flips)}
            term = cube(c.width, high)
            if term is not None:
                mask, value = term
                require(
                    high == {w for w in c.table if w & mask == value},
                    "Alternative is not a conjunction",
                )
        outputs[i] = different(steps, flips)
        require(outputs[i] & kept.keys() == {i}, "Changed deletion witness")
    # Only sampled positions with singleton differences survive. Pairwise
    # disjoint differences on *all* raw and sticky positions give a stronger
    # lower bound, even when an engineer relocates the readings.
    used = set()
    packed = set()
    for i in sorted(kept, key=lambda k: len(outputs[k])):
        if used.isdisjoint(outputs[i]):
            packed.add(i)
            used.update(outputs[i])
    for site in possible - kept.keys():
        steps[site // 2]["read" if site % 2 else "raw"] = False
    return [
        {
            "edge": site // 2 + 1,
            "signal": "sticky" if site % 2 else "alarm",
            "flips": words,
            "packed": site in packed,
        }
        for site, words in kept.items()
    ]
