"""Compare a fixed phase contract with an external MeMin executable.

Neither the KISS encoder nor the product check calls the WireWitness compiler.
An impossible input can stay unspecified. Every possible input must have
the right answer and successor, including the last step into a dead state.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import resource
import subprocess
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from test_allocation_oracle import fixtures, prices

REVISION = "42106d010eb22cdc1309142bb78c6dda1ae5b66d"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Clock:
    delay: int
    history: int
    start: int
    period: int
    feedback: bool

    def advance(self, age):
        return age + 1 if age + 1 < self.start + self.period else self.start

    def prefix(self, age, sticky):
        digits = (self.start + self.period - 1).bit_length()
        phase = format(age, f"0{digits}b") if digits else ""
        return phase + (str(sticky) if self.feedback else "")


def word(bits):
    return str(bits) if isinstance(bits, int) else "".join(map(str, reversed(bits)))


def specification(edges, clock):
    """Determinize the legal context, with a single independent clear state."""
    fill = clock.history + clock.delay
    initial = frozenset((s, 0) for s in edges)
    todo = [(0, 0, initial)]
    index = {todo[0]: 0}
    rows = []
    for src, (age, sticky, cell) in enumerate(todo):
        outputs, next_cells = {}, defaultdict(set)
        for state, queue in cell:
            for pins, event, dst in edges[state]:
                full = (queue << 1) | event
                answer = full >> clock.delay if age >= fill else 0
                k = clock.prefix(age, sticky) + word(pins) or "0"
                if outputs.setdefault(k, answer) != answer:
                    return None
                next_cells[k].add((dst, full % (1 << clock.delay)))
        for k in sorted(outputs):
            alarm = outputs[k]
            flag = (sticky | alarm) if clock.feedback else 0
            nxt = clock.advance(age), flag, frozenset(next_cells[k])
            if nxt not in index:
                check(len(todo) < 2048, "Subset construction over limit")
                index[nxt] = len(todo)
                todo.append(nxt)
            rows.append(f"{k} S{src} S{index[nxt]} {alarm}")
    header = [f".i {len(rows[0].split()[0])}", ".o 1", f".s {len(todo)}", f".p {len(rows)}", ".r S0"]
    return ("\n".join(header + rows) + "\n").encode(), len(todo), len(rows)


def parse(result):
    meta, update = {}, {}
    for line in result.decode("ascii").splitlines():
        if line.startswith("."):
            key, value = line.split()
            check(key not in meta, "Repeated KISS header")
            meta[key] = value
        else:
            x, src, dst, answer = line.split()
            check(answer in ("0", "1") and not set(x) - {"0", "1"}, "Expected binary KISS")
            check((src, x) not in update, "Overlapping KISS keys")
            update[src, x] = int(answer), dst
    count, initial = int(meta[".s"]), meta[".r"]
    names = {f"S{i}" for i in range(count)}
    check(meta[".o"] == "1" and len(update) == int(meta[".p"]) and initial in names, "Invalid header")
    check(
        all(
            s in names and v in names and len(k) == int(meta[".i"])
            for (s, k), (_, v) in update.items()
        ),
        "Invalid rule",
    )
    return count, initial, update


def replay(edges, clock, result, *, table=None):
    """Cross the returned machine with concrete paths, independently of determinization."""
    count, initial, update = parse(result)
    todo = [(s, (), 0, 0, initial) for s in edges]
    seen, live = set(todo), set()
    names = {initial: 0}
    rules = {}
    steps = 0
    for state, queue, age, sticky, code in todo:
        live.add(code)
        for pins, event, dst in edges[state]:
            x = clock.prefix(age, sticky) + word(pins) or "0"
            check((code, x) in update, "MeMin omitted a legal input")
            alarm, after = update[code, x]
            full = queue + (event,)
            expected = full[-1 - clock.delay] if age >= clock.history + clock.delay else 0
            check(alarm == expected, "Changed event on a legal input")
            if table is not None:
                # Recode initial to zero. The public phase, old sticky and
                # physical word, not the context state, are visible inputs.
                key = age, sticky, names[code], int(word(pins) or "0", 2)
                action = alarm, names.setdefault(after, len(names))
                check(rules.setdefault(key, action) == action, "Conflicting observer rules")
            next_age = age + 1
            if next_age == clock.start + clock.period:
                next_age = clock.start
            nxt = dst, full[-clock.delay :] if clock.delay else (), next_age, sticky | alarm, after
            if nxt not in seen:
                todo.append(nxt)
                seen.add(nxt)
            steps += 1
    check(count == len(live), "Unused data code in minimized table")
    if table is not None:
        table.update(
            states=count,
            transient=clock.start,
            period=clock.period,
            rules=[[*k, *rules[k]] for k in sorted(rules)],
        )
    return {"states": count, "pairs": len(seen), "transitions": steps}


def marginal(taps):
    """Independent five-sample OpenTitan model. Tap j is age j+1."""
    out = {}
    for stored in (0, 1):
        for history in range(16):
            row = []
            for enable, raw in product(range(2), repeat=2):
                visible = stored if enable else raw
                pins = (enable, raw, visible, *(history >> j & 1 for j in taps))
                alarm = int(enable and not stored and not raw and history == 15)
                full = 2 * history + raw
                new = 1 if full == 31 else 0 if not full else stored
                row.append((pins, alarm, new * 16 + full % 16))
            out[stored * 16 + history] = row
    return out


def stray(taps):
    """SERV bit two flips on realignment. Toggle alignment on halfword replies."""
    out = {}
    for active in (0, 1):
        row = []
        for cy, ack, offset, bit in product(range(2), repeat=4):
            # Order by the RTL labels used on the packed port.
            paid = (("o_wb_ibus_cyc", cy), ("i_wb_ibus_ack", ack), ("i_ibus_adr[1]", offset))
            outputs = [
                ("i_ibus_adr[2]", bit),
                ("o_wb_ibus_adr[2]", bit ^ active),
                *(paid[j] for j in taps),
            ]
            pins = tuple(value for _, value in sorted(outputs))
            row.append((pins, ack & offset & (1 - cy), active ^ (ack & offset)))
        out[active] = row
    return out


def trials():
    # For the three cyclic plants, separate the effects of the schedule
    # and feedback. All other profiles use an age that saturates at fill.
    calendars = {"time": (3, 1), "feedback": (3, 2), "combined": (5, 1)}
    for name, d, h, cfg, _, build, _ in fixtures():
        _, plans = prices(build, cfg, d, h)
        for buy, (minimum, cost) in plans.items():
            pins = set(cfg["observed"]).union(*(cfg["candidates"][j]["signals"] for j in buy))
            edges = build(tuple(sorted(pins)))
            yield name, buy, cost, Clock(d, h, d + h, 1, True), edges, minimum
            if name in calendars:
                start, period = calendars[name]
                for l, p, flag in ((d + h, 1, False), (start, period, False), (start, period, True)):
                    yield name, buy, cost, Clock(d, h, l, p, flag), edges, minimum
    for name, construct, n, d, h in (("marginal", marginal, 4, 0, 4), ("stray", stray, 3, 4, 0)):
        for mask in range(1 << n):
            buy = tuple(i for i in range(n) if mask >> i & 1)
            yield name, buy, len(buy), Clock(d, h, d + h, 1, True), construct(buy), "unscored"


def trial(folder, binary, clock, edges, timeout):
    start = time.perf_counter_ns()
    spec = specification(edges, clock)
    construction = time.perf_counter_ns() - start
    if spec is None:
        return {"status": "conflict", "construction_ns": construction}
    data, before, steps = spec
    folder.mkdir()
    (folder / "context.kiss").write_bytes(data)
    result = {
        "construction_ns": construction,
        "context_states": before,
        "context_transitions": steps,
        "input_sha256": sha(data),
    }
    begin = time.perf_counter_ns()
    try:
        job = subprocess.run(
            [binary, "context.kiss"], cwd=folder, capture_output=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return {**result, "status": "timeout", "process_ns": time.perf_counter_ns() - begin}
    result["process_ns"] = time.perf_counter_ns() - begin
    check(job.returncode == 0, f"MeMin process failed in {folder}, {job.stderr[-300:]!r}")
    output = (folder / "result.kiss").read_bytes()
    return {
        **result,
        "status": "checked",
        "output_sha256": sha(output),
        **replay(edges, clock, output),
    }


def compare(binary, out, timeout):
    out.mkdir(parents=True)
    summaries = []
    curves = defaultdict(set)
    for i, (name, buy, cost, clock, edges, minimum) in enumerate(trials()):
        r = trial(out / f"{i:03}-{name}", binary, clock, edges, timeout)
        if minimum != "unscored":
            check((r["status"] == "conflict") == (minimum is None), f"Wrong collision for {name}")
            if r["status"] == "checked":
                check(r["states"] >= minimum, f"Reference beaten on {name}")
        if name in ("marginal", "stray") and r["status"] == "checked":
            curves[name].add((r["states"], cost))
        print(
            name,
            list(buy),
            clock.start,
            clock.period,
            int(clock.feedback),
            r.get("states", r["status"]),
            flush=True,
        )
        summaries.append({"design": name, "purchase": list(buy), "price": cost, **vars(clock), **r})
    best = {}
    for name, rows in curves.items():
        best[name] = []
        for s, c in sorted(rows):
            if not best[name] or best[name][-1][1] > c:
                best[name].append([s, c])
    # These are high water marks for the full comparison, not a sum
    # over invocations. MeMin is the only child of this process.
    scale = 1 if sys.platform == "darwin" else 1024
    report = {
        "driver_peak_bytes": scale * resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "max_child_peak_bytes": scale * resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
        "reference_revision": REVISION,
        "binary_sha256": sha(binary.read_bytes()),
        "python": platform.python_version(),
        "machine": platform.machine(),
        "system": platform.system(),
        "timeout": timeout,
        "trials": summaries,
        "best_checked": best,
    }
    (out / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print("Best checked", best)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--memin", required=True, type=Path, help="trusted external executable")
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--timeout", default=15, type=int, help="seconds per MeMin process")
    args = cli.parse_args()
    if not __debug__ or args.timeout < 1:
        cli.error("Require positive timeout and Python without -O")
    compare(args.memin.resolve(), args.out.resolve(), args.timeout)
