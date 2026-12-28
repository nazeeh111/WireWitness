"""Source-derived six-state oracle. No compiler imports or generated graph."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from benchmarks.trial.oracle import Machine
from integration.width_trial.oracle import cover, masks

PINS = ("req", "oe", "busy", "done")
CASES = tuple(product(("idle", "pause"), ("cube", "boolean")))
STATES = range(6)
COMMANDS = range(4)


def check(condition, why):
    if not condition:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inputs():
    spec = json.loads((HERE / "inputs.json").read_bytes())
    for name, digest in spec["sha256"].items():
        check(sha((HERE / name).read_bytes()) == digest, f"Changed input {name}")
    check(sha((HERE / "PROTOCOL.md").read_bytes()) == spec["registration"]["sha256"], "Protocol")
    return spec


def move(state, command):
    # Idle and completion both accept a request. During a line, only
    # output enable advances the pixel. The 4th advance produces done.
    req, oe = command & 1, command >> 1
    busy, done = int(1 <= state <= 4), int(state == 5)
    word = req + 2 * oe + 4 * busy + 8 * done
    return word, state + oe if busy else req


def trigger(event, word):
    req, oe, busy = (word >> i & 1 for i in range(3))
    if event == "idle":
        return int(req and not busy)
    check(event == "pause", "Unknown event")
    return int(req and busy and not oe)


def sample(commands):
    """Pre-edge pin and output predictions. A reset does not assign x."""
    check(commands and commands[0] is None, "First edge must reset")
    state = 0
    rows = []
    for command in commands:
        if command is None:
            state = 0
            rows.append((1, 0, 0, 0, 0, 0, None))
            continue
        check(type(command) is int and command in COMMANDS, "Unknown command")
        word, next_state = move(state, command)
        req, oe, busy, done = (word >> i & 1 for i in range(4))
        coord = state - 1 if busy else 3 if done else None
        rows.append((0, req, oe, busy, done, busy & oe, coord))
        state = next_state
    return rows


def representatives():
    # Visit each state by a shortest prefix then try every command and a
    # reset. The following active edge exposes the successor's status.
    seen = {0: [None]}
    todo = [0]
    for s in todo:
        for u in COMMANDS:
            _, dest = move(s, u)
            if dest not in seen:
                seen[dest] = [*seen[s], u]
                todo.append(dest)
    check(set(seen) == set(STATES), "Unreachable control state")
    return [sample([*seen[s], u, 2]) for s in STATES for u in (*COMMANDS, None)]


def graph(event, family):
    rows = []
    for s, u in product(STATES, COMMANDS):
        w, t = move(s, u)
        rows.append((s, w, trigger(event, w), t, u))
    return Machine(0, rows, 4, family)


class Costs:
    """Each bit in a response mask denotes an actual rival table."""

    def __init__(self, machine):
        self.m = machine
        self.all = (1 << len(machine.rivals)) - 1
        self.high = {
            w: sum(1 << i for i, table in enumerate(machine.rivals) if table >> j & 1)
            for w, j in machine.index.items()
        }
        self.ones = sum(1 << w for w in machine.ones)

    def hit(self, pool):
        # Pool bits are indexed by the *numeric pin word*, including
        # on correlated domains. Truth tables instead use word rank.
        fired = 0
        for w, high in self.high.items():
            if pool >> w & 1:
                fired |= high
        return fired ^ (self.all if self.ones & pool else 0)

    def global_prices(self):
        m = self.m
        arcs = {s: [(w, t) for w, _, t in row.values()] for s, row in m.graph.items()}
        pools = masks(m.start, arcs)
        raw = {("alarm", 1 << w): self.hit(1 << w) for w in m.words}
        sticky = {("sticky", p): self.hit(p) for p in pools}
        hidden = self.all
        for caught in sticky.values():
            hidden &= ~caught
        check(hidden.bit_count() == sum(m.hidden(t) for t in m.rivals), "Sticky disagreement")
        direct = cover(raw, hidden)
        total = cover({**raw, **sticky}, self.all)
        visible = set()
        reachable = [m.start]
        for s in reachable:
            for w, hit, t in m.graph[s].values():
                visible.add(w)
                if not hit and t not in reachable:
                    reachable.append(t)
        blind = sorted(set(m.words) - visible)
        if m.family == "boolean":
            check(len(direct) == len(blind), "Blind count disagrees with cover")
            check(hidden.bit_count() == (1 << len(blind)) - 1, "Hidden Boolean tables")
        return {
            "blind": blind,
            "sticky_survivors": hidden.bit_count(),
            "prefix_sets": len(pools),
            "minimum_raw": len(direct),
            "minimum_total": len(total),
            "raw_witness": sorted(p.bit_length() - 1 for _, p in direct),
            "cover": [[label, [w for w in m.words if pool >> w & 1]] for label, pool in total],
        }


def reference(event, family):
    m = graph(event, family)
    result = {
        "legal": m.words,
        "hit": m.ones,
        "states": len(m.graph),
        "moves": sum(map(len, m.graph.values())),
        "rivals": len(m.rivals),
        "clock_rivals": len(m.search),
        **Costs(m).global_prices(),
    }
    try:
        (paid, length), route, expanded = m.shortest(True)
    except ValueError as e:
        if str(e) != "Reference exceeded 380,000 states":
            raise
        return dict(result, clocks=None, clock_limit=str(e))
    check(paid == result["minimum_raw"], "Direct prices disagree")
    check(m.survivors(route) == 0, "Relaxed witness fails full-family simulation")
    return dict(
        result,
        clocks=length,
        expanded=expanded,
        commands=[u for u, _, _ in route],
        raw_edges=[i for i, (_, raw, _) in enumerate(route, 1) if raw],
    )


def compute():
    inputs()
    return {event + "/" + family: reference(event, family) for event, family in CASES}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    results = compute()
    if args.out:
        with args.out.open("x") as stream:
            stream.write(json.dumps(results, indent=2, sort_keys=True) + "\n")
    else:
        check(json.loads((HERE / "oracle.json").read_bytes()) == results, "Changed oracle")
    for name, row in results.items():
        print(
            name,
            "blind",
            row["blind"],
            "hidden",
            row["sticky_survivors"],
            "raw",
            row["minimum_raw"],
            "clocks",
            row["clocks"],
            "total",
            row["minimum_total"],
        )
