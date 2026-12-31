"""Two-phase lower bounds on the clocks needed to identify a Boolean alarm.

A phase changes when one distinguished word first earns its reading. The
phase persists across reset, while quietness starts afresh. Discovery uses
integer optimization. Replay checks the local inequalities and the entire
price sum from the saved integers with no optimizer.
"""

from __future__ import annotations

import shutil

from .common import Budget, Limit
from .horizon_claims import less
from .spec import integer, require
from .trial_claims import _add, _Network
from .trial_search import _plus, _solve
from .trial_separation import states

FORMAT = "wirewitness.anchor/1"
MAX_LEVEL = 255
MAX_MOVES = 1024


def propose(c, result, limit, timeout, *, anchor=None):
    """Try one free word. Its name affects strength, never validity."""
    free = sorted(result.free)
    require(c.family == "boolean" and free and result.conflict is None, "Need free Boolean words")
    integer(limit, "direct allowance", 0, len(free))
    if anchor is None:
        anchor = free[-1]
    require(type(anchor) is int and anchor in result.free, "Anchor must be a free word")
    vertices = states(c)
    # All solver names are generated locally. h and k are the ordinary
    # levels before and after the anchor, u and v their quiet counterparts.
    fees = {w: f"p{i}" for i, w in enumerate(free)}
    names = ["z0", *fees.values(), *(f"{a}{s}" for s in vertices for a in "hkuv")]
    inequalities = [f"(<= {name} {MAX_LEVEL})" for name in names]
    for h, q in (("h", "u"), ("k", "v")):
        inequalities.append(f"(<= {q}{c.start // 2} 1)")
        for s in vertices:
            inequalities.append(f"(<= {h}{s} {q}{s})")
        for s, w, _, t, _ in c.moves:
            inequalities.append(f"(<= {h}{t} (+ 1 {h}{s}))")
            if w in result.zero:
                inequalities.append(f"(<= {q}{t} (+ 1 {q}{s}))")
            if w not in fees or (w == anchor and h == "k"):
                continue
            dest = "k" if w == anchor else h
            due = f"(+ {fees[w]} {dest}{t})"
            inequalities.append(f"(<= {due} (+ 1 {q}{s}))")
            inequalities.append(f"(<= {due} (+ 1 {h}{s} z0))")
    score = f"(- {_plus(fees.values())} (* {limit} z0))"
    values = _solve(names, inequalities, f"(maximize {score})", Budget(seconds=timeout))
    return {
        "format": FORMAT,
        "anchor": anchor,
        "direct_limit": limit,
        "direct_surcharge": values["z0"],
        "lower": sum(values[name] for name in fees.values()) - limit * values["z0"],
        "prices": [[w, values[name]] for w, name in fees.items()],
        "levels": [[s, *(values[f"{a}{s}"] for a in "hkuv")] for s in vertices],
    }


def improve(c, result, limit, previous, timeout):
    """Retain the earlier bound if search runs out of time or finds no gain."""
    if not shutil.which("z3"):
        return None
    try:
        proposal = propose(c, result, limit, timeout)
    except Limit:
        return None
    return proposal if proposal["lower"] > previous else None


def trace(c, steps, zero, claim):
    """Evaluate the proved rank along the displayed drive for inspection.

    A quiet opportunity can count before the user samples the word. Resets
    clear the sticky bit, preserving both earned credit and the phase.
    """
    fees = dict(claim["prices"])
    levels = {s: v for s, *v in claim["levels"]}
    targets = {(s, w, d): t for s, w, _, t, d in c.moves}
    seen = set()
    earned = used = last = 0
    quiet = True
    state = c.start // 2
    change = None
    rows = []
    for edge, step in enumerate(steps, 1):
        credit = None
        if step is None:
            state = c.start // 2
            quiet = True
        else:
            w = step["word"]
            state = targets[state, w, step["drive"]]
            used += int(step["raw"])
            if (quiet or step["raw"]) and w in fees and w not in seen:
                credit = fees[w]
                seen.add(w)
                earned += credit
                if w == claim["anchor"]:
                    change = edge
            quiet = quiet and w in zero
        reserve = levels[state][2 * int(quiet) + int(change is not None)]
        rank = max(0, earned + reserve - used * claim["direct_surcharge"])
        require(rank <= last + 1, "Clock score rose by more than one")
        rows.append([state, credit, earned, reserve, used, rank])
        last = rank
    require(
        change and seen == fees.keys() and used <= claim["direct_limit"] and last >= claim["lower"],
        "Clock score did not reach the bound",
    )
    return {"switch": change, "tax": claim["direct_surcharge"], "total": earned, "rows": rows}


def _values(c, result, limit, claim):
    """Bind every row to exactly one expected vertex or free pin word."""
    free = sorted(result.free)
    require(c.family == "boolean" and free and result.conflict is None, "Need free Boolean words")
    integer(limit, "direct allowance", 0, len(free))
    fields = {"format", "anchor", "direct_limit", "direct_surcharge", "lower", "prices", "levels"}
    require(isinstance(claim, dict) and claim.keys() == fields, "Malformed anchor certificate")
    require(claim["format"] == FORMAT, "Unsupported anchor certificate")
    require(type(claim["anchor"]) is int and claim["anchor"] in result.free, "Invalid anchor")
    require(
        integer(claim["direct_limit"], "direct limit", 0, len(free)) == limit,
        "Different direct limit",
    )
    integer(claim["lower"], "clock bound", 1, 65536)
    values = {"tax": integer(claim["direct_surcharge"], "direct surcharge", 0, MAX_LEVEL)}
    for name, labels, keys in (
        ("prices", ("fee",), free),
        ("levels", ("before", "after", "quiet-before", "quiet-after"), states(c)),
    ):
        rows = claim[name]
        require(type(rows) is list and len(rows) == len(keys), f"Incomplete anchor {name}")
        for row, key in zip(rows, keys, strict=True):
            require(
                type(row) is list
                and len(row) == len(labels) + 1
                and type(row[0]) is int
                and row[0] == key,
                f"Wrong anchor {name} row",
            )
            for label, v in zip(labels, row[1:], strict=True):
                values[f"{label}:{key}"] = integer(v, label, 0, MAX_LEVEL)
    return values


def question(c, result, limit, claim):
    """Reconstruct the violation circuit from the original controller.

    For a skipped word the phase stays put. For a newly credited word
    check both ways of reading it, including quiet and ordinary source
    levels. No goal can be credited a second time.
    """
    values = _values(c, result, limit, claim)
    width = max(2, max(values.values()).bit_length() + 1)
    seeds = {f"{k}:{i}": (v >> i) & 1 for k, v in values.items() for i in range(width)}
    seeds.update({f"zero:{w}": int(w in result.zero) for w in sorted(c.table)})
    n = _Network(seeds)
    checks = []
    one = [1] + [0] * (width - 1)

    def bits(k):
        return [n.wire[f"{k}:{i}"] for i in range(width)]

    def add(x, y):
        return _add(n, x, y, checks=checks)

    def le(x, y):
        return n.inv(less(n, y, x))

    for phase in ("before", "after"):
        ordinary = {s: bits(f"{phase}:{s}") for s in states(c)}
        quiet = {s: bits(f"quiet-{phase}:{s}") for s in ordinary}
        checks.append(le(quiet[c.start // 2], one))
        for s, level in ordinary.items():
            checks.append(le(level, quiet[s]))
        for s, w, _, t, _ in c.moves:
            normal = add(ordinary[s], one)
            clean = add(quiet[s], one)
            checks.append(le(ordinary[t], normal))
            checks.append(n.nand(n.wire[f"zero:{w}"], n.inv(le(quiet[t], clean))))
            if w not in result.free:
                continue
            if w == claim["anchor"]:
                if phase == "after":
                    continue
                rest = bits(f"after:{t}")
            else:
                rest = ordinary[t]
            due = add(bits(f"fee:{w}"), rest)
            checks.append(le(due, clean))
            checks.append(le(due, add(normal, bits("tax"))))

    # At most 256 fees and 256 surcharges, each at most 255, with
    # a claimed bound up to 65536. Check every carry as well.
    def wide(xs):
        return xs + [0] * (17 - width)

    total = [0] * 17
    for w in sorted(result.free):
        total = add(total, wide(bits(f"fee:{w}")))
    required = [claim["lower"] >> i & 1 for i in range(17)]
    for _ in range(limit):
        required = add(required, wide(bits("tax")))
    checks.extend(n.inv(n.xor(x, y)) for x, y in zip(total, required, strict=True))
    return n.problem(
        f"Two-phase prices force {claim['lower']} clocks at up to {limit} direct readings",
        n.inv(n.all(checks)),
    )
