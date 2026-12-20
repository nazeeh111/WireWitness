#!/usr/bin/env python3
"""Measure checked per-edge VCD diagnosis against independent FIFO occupancy recurrences."""

import argparse
import json
import os
import platform
import re
import resource
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from functools import cache, lru_cache
from hashlib import shake_256
from io import BytesIO
from itertools import product
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import __version__, proof
from wirewitness.capture import options
from wirewitness.common import Limit, canonical, digest, execute
from wirewitness.engine import Project
from wirewitness.hindsight import Sweep
from wirewitness.scan import Scan, sample_words
from wirewitness.scan_transfer import MAX_TRANSFERS, MAX_WORDS, template
from wirewitness.spec import load_project, require

FIFO = ROOT / "integration/stream_fifo"
TRACK = ROOT / "docs/evidence/stream_fifo/bundle"
TB = HERE / "fifo_scan_tb.sv"
SCOPE = "fifo_scan_tb.probe"
CASES = {
    "late15": (15, 8),
    "late1000": (1000, 8),
    "late200015": (200015, 8),
    "hidden": (200015, 8),
    "burst": (1000, 8),
    "mixed": (1000, 999),
    "stress": (131072, 131071),
    "control": (131072, 0),
    "wide": (4096, 0),
    "narrow": (4096, 0),
    "wide65536": (65536, 0),
    "wide131072": (131072, 0),
    "holdout": (200015, 0),
    "blockloss": (240000, 120011),
}
WIDE = {"wide", "wide65536", "wide131072", "holdout", "blockloss"}
TIMEOUT = 600


def requests(case, n):
    """Each 5-bit code packs mask[full, wr, rd] above the actual two requests."""
    gap = [0b01110] * 6 + [0b01011] * 2 + [0b01110]
    if case == "burst":
        return [0b01010 + (i % 2) for i in range(n)]
    if case == "blockloss":
        # The decoder loses the same subset of three trace lines for a
        # whole 8-clock block. Traffic is independent of those losses.
        traffic = shake_256(b"fifo-traffic-blocks-1").digest(n)
        masks = shake_256(b"pin-select-blocks-1").digest((n + 7) // 8)
        return [(d & 3) | (masks[i // 8] & 28) for i, d in enumerate(traffic)]
    if case in WIDE or case in ("mixed", "stress", "control", "narrow"):
        seed = b"stream-scan-holdout" if case == "holdout" else b"stream-scan-v1"
        data = shake_256(seed).digest(n - 17)
        return [x & 31 for x in data] + [0b01101] * 8 + gap
    return gap + [0b01100] * (n - 10) + [0b01100 if case == "hidden" else 0b11100]


def simulate(case, n, wd):
    """The expected symbols come from the stimulus, independently of the VCD parser."""
    extra = ["-DWITH_FILL"] if case in WIDE or case == "narrow" else []
    execute(
        ["iverilog", "-g2012", *extra, "-s", "fifo_scan_tb", "-o", "sim", FIFO / "sfifo.v", TB], cwd=wd
    )
    q = 0
    trace = []
    with (wd / "traffic.hex").open("w", encoding="ascii") as stream:
        seed = b"stream-fill-holdout" if case == "holdout" else b"stream-fill-v1"
        masks = shake_256(seed).digest(n) if extra else bytes(n)
        if case == "blockloss":
            # Fill pins share a separate 13-clock sampling schedule.
            blocks = shake_256(b"fill-select-blocks-1").digest((n + 12) // 13)
            masks = bytes(blocks[i // 13] for i in range(n))
        for code, z in zip(requests(case, n), masks, strict=True):
            fill_mask = z & 15
            stream.write(f"{(fill_mask << 9) + (q << 5) + code:x}\n")
            rd, wr, full = code & 1, code >> 1 & 1, int(q == 8)
            trace.append(
                (rd if code & 4 else None, wr if code & 8 else None, full if code & 16 else None)
            )
            if case in WIDE:
                trace[-1] += tuple(q >> j & 1 if fill_mask >> j & 1 else None for j in range(4))
            q += int(wr and not full) - int(rd and q > 0)
    log = execute(["vvp", "sim", f"+n={n}"], cwd=wd, timeout=TIMEOUT)
    require(f"SIMULATED {n}" in log.splitlines() and len(trace) == n, "Incomplete simulation")
    raw = (wd / "capture.vcd").read_bytes()
    vcd = re.sub(rb"^\$date\s+.*?\$end\n", b"", raw, count=1, flags=re.DOTALL)
    return trace, vcd


@cache
def moves(symbol):
    """Direct arithmetic on the queue length. No netlist or tracker rows are used here."""
    rows = []
    for q, rd, wr in product(range(9), range(2), range(2)):
        pins = (rd, wr, q == 8) + tuple(q >> j & 1 for j in range(len(symbol) - 3))
        if all(x is None or x == b for x, b in zip(symbol, pins, strict=True)):
            event = int(q == 8 and wr)
            new = q + (wr if q < 8 else 0) - (rd if q else 0)
            rows.append((q, event, new))
    return rows


@cache
def step(front, symbol):
    return frozenset(d for q, _, d in moves(symbol) if q in front)


def reachable(trace):
    front = [frozenset({0})]
    for symbol in trace:
        front.append(step(front[-1], symbol))
    require(front[-1], "Simulated trace contradicts the arithmetic FIFO")
    return front


def direct(trace):
    """Compute a numeric latest exclusive end at every occupancy, with no mask compression."""
    front = reachable(trace)
    n = len(trace)
    future = [n] * 9
    ends = [None] * n
    for i in reversed(range(n)):
        now, event = [i] * 9, [i, i]
        for q, b, d in moves(trace[i]):
            now[q] = max(now[q], future[d])
            if q in front[i]:
                event[b] = max(event[b], future[d])
        require(n in event, f"No complete run at sample {i}")
        ends[i] = tuple(event)
        future = now
    return ends


def per_target(trace):
    """Share the prefix pass. Propagate two tagged sets until one dies or the trace ends."""
    front = reachable(trace)
    n = len(trace)
    ends = []
    for i, symbol in enumerate(trace):
        sets = [set(), set()]
        for q, b, d in moves(symbol):
            if q in front[i]:
                sets[b].add(d)
        a, b = map(frozenset, sets)
        j = i
        while a and b and j + 1 < n:
            j += 1
            a, b = step(a, trace[j]), step(b, trace[j])
        ends.append((n if a else j, n if b else j))
    return ends


def compare(trace, ends, data):
    """Compare all ten CSV fields with the independent stimulus and occupancy model."""
    rows = BytesIO(data)
    header = (
        b"sample,time,online,verdict,decided_at,delay,clear_end,failure_end,known_mask,observed_word\n"
    )
    require(next(rows) == header, "Unexpected timeline header")
    n = len(trace)
    for i, (word, (a, b), line) in enumerate(zip(trace, ends, rows, strict=True)):
        mask = sum(1 << j for j, v in enumerate(word) if v is not None)
        value = sum(1 << j for j, v in enumerate(word) if v)
        online = "ambiguous" if min(a, b) > i else "clear" if b == i else "failure"
        final = "ambiguous" if a == b else "clear" if a == n else "failure"
        decision, delay = ("", "") if a == b else (min(a, b), min(a, b) - i)
        expected = (i, 2 * i + 3, online, final, decision, delay, a, b, hex(mask), hex(value))
        require(line == (",".join(map(str, expected)) + "\n").encode(), f"Wrong CSV row at {i}")


def archived_pair(project, trace):
    """Which completions of our first nine samples are in the tracking example?"""
    raw = (TRACK / "collision.vcd").read_bytes()
    pair = {}
    for event, side in enumerate(("clear", "failure")):
        mapping = {k: f"WireWitness.{side}.signals.{k}" for k in ("i_rd", "i_wr", "o_full")}
        settings = options(project.spec, clock="WireWitness.clock", mapping=mapping)
        # The archived histories start at reset by construction. They omit the reset edge.
        times, rows, _ = sample_words(project.window, raw, settings, "reachable")
        require(times == list(range(5, 86, 10)), "Unexpected tracker witness length")
        q = 0
        for i, (mask, word) in enumerate(rows):
            pins = tuple(word >> k & 1 for k in range(3))
            require(
                mask == 7 and all(x is None or x == v for x, v in zip(trace[i], pins, strict=True)),
                "A tracker witness conflicts with the opening samples",
            )
            choices = [(b, d) for source, b, d in moves(pins) if source == q]
            require(len(choices) == 1, "Invalid tracker witness transition")
            b, q = choices[0]
        require(b == event and q == 8, "Unexpected event or terminal occupancy in tracker witness")
        pair[side] = {"event_at_8": b, "occupancy_after": q}
    return pair


@cache
def transitions(symbol):
    """Enumerate completions in CSV order, retaining the bits of each reading."""
    rows = []
    width = len(symbol)
    for level, rd, wr in product(range(9), range(2), range(2)):
        full = int(level == 8)
        word = rd | (wr << 1) | (full << (width - 1)) | ((level << 2) if width == 7 else 0)
        if all(v is None or v == word >> j & 1 for j, v in enumerate(symbol)):
            new = level + wr * (1 - full) - rd * (level > 0)
            rows.append((level, wr * full, new, word))
    return rows


def advice(trace, target, end):
    """Look for separating readings using all edges on complete paths of each polarity.

    The compiler prunes clocks using a witness pair. This reference examines every
    clock and every pin, using numeric occupancies and an independent path filter.
    """
    if end == target:
        return None
    width = len(trace[0])
    all_bits = (1 << width) - 1

    @lru_cache(maxsize=8192)
    def advance(before, symbol, want):
        return frozenset(
            d
            for q, event, d, _ in transitions(symbol)
            if q in before and (want is None or want == event)
        )

    @lru_cache(maxsize=8192)
    def retreat(before, symbol, want, after):
        parents = set()
        zero = one = 0
        for q, event, d, word in transitions(symbol):
            if q in before and d in after and (want is None or want == event):
                parents.add(q)
                zero |= word ^ all_bits
                one |= word
        require(zero | one == all_bits, "Expected a complete opposing history")
        return frozenset(parents), zero, one

    labels = []
    for event in (0, 1):
        front = [frozenset({0})]
        for i in range(end):
            front.append(advance(front[-1], trace[i], event if i == target else None))
        back = front[-1]
        can0, can1 = bytearray(end), bytearray(end)
        for i in reversed(range(end)):
            back, can0[i], can1[i] = retreat(front[i], trace[i], event if i == target else None, back)
        require(back == {0}, "No path to the initial occupancy")
        labels.append((can0, can1))
    advance.cache_clear()
    retreat.cache_clear()
    (a0, a1), (b0, b1) = labels
    choices = []
    for i in range(end):
        shared = (a0[i] & b0[i]) | (a1[i] & b1[i])
        if shared != all_bits:
            for j, value in enumerate(trace[i]):
                if not (shared >> j & 1):
                    require(value is None, "Proposed recovering a known reading")
                    choices.append((abs(i - target), i, j, b1[i] >> j & 1))
    choices.sort()
    nearest = [{"sample": i, "pin": j, "failure_if": v} for _, i, j, v in choices[:32]]
    return len(choices), nearest


def histories(scan, trace, target, end):
    detail = scan.record["detail"]
    expected = advice(trace, target, end)
    if expected is None:
        require(detail is None, "An immediate verdict cannot have opposing histories")
        return
    require(
        detail and (detail["single_reads"], detail["nearest"]) == expected,
        "Incorrect count, order or polarity of decisive readings",
    )
    for event, label in enumerate(("clear", "failure")):
        path = detail[label]
        require(len(path) == detail["end"] == end > target, "Wrong history length")
        level = 0
        for i, k in enumerate(path):
            _, word, b, _, _ = scan.plant.moves[k]
            successors = {
                d
                for q, value, d, pins in transitions(trace[i])
                if q == level and value == b and pins == word
            }
            require(len(successors) == 1, f"Invalid {label} witness at {i}")
            if i == target:
                require(b == event, "Wrong event in witness")
            level = successors.pop()


def all_read_cost(trace, scan):
    """Unscreened transfer-word floor for the stress trace with the target at its last clock."""

    @cache
    def before(symbol, back, allowed):
        return frozenset(q for q, b, d in moves(symbol) if d in back and allowed >> b & 1)

    front = reachable(trace)
    keys = set()
    for event in (0, 1):
        back = frozenset(range(9))
        for i in reversed(range(len(trace))):
            symbol = trace[i]
            allowed = 1 << event if i == len(trace) - 1 else 3
            if None in symbol:
                keys.add((symbol, front[i], back, allowed))
            back = before(symbol, back, allowed)
    read = set()
    other = 0
    for p in scan.tables.problems:
        kind = p.label.split()[1]
        words = 2 * len(p.gates) + len(p.seeds) + 5
        if kind == "read":
            read.add(words)
        elif kind != "decisive":
            other += words
    require(len(read) == 1, "Expected one read template")
    words = read.pop()
    return {
        "distinct_reads": len(keys),
        "per_read_words": words,
        "other_words": other,
        "min_words": other + words * len(keys),
    }


def direct_budget(scan):
    """Count original exact-key calls on a short scan with and without cube reuse."""
    tables, trace = scan.tables, scan.sweep
    require(trace.count <= 4096, "Use a short case for direct counts")
    costs, keys = {}, set()

    def count(kind, *args):
        if kind not in costs:
            net, _ = template(scan.plant.moves, tables.states, tables.pins, kind)
            costs[kind] = 2 * len(net.gates) + len(net.seeds) + 5
        keys.add((kind, *args))
        return tables.evaluate(kind, *args)

    independent = SimpleNamespace(
        plant=scan.plant, checked=count, all_states=tables.all_states, all_pins=tables.all_pins
    )
    raw = Sweep(independent, trace.patterns, trace.initial)
    require(
        raw.online == trace.online
        and raw.ends == trace.ends
        and raw.final == trace.final
        and raw.explain(scan.focus) == scan.record["detail"],
        "Direct calls changed a scan answer",
    )
    counts = Counter(key[0] for key in keys)
    return {
        "exact_calls": len(keys),
        "exact_words": sum(n * costs[k] for k, n in counts.items()),
        "exact_by_kind": counts,
        "free_transfer_seeds": sum(q.seeds.count(2) for q in scan.tables.problems),
    }


def cpu():
    return sum(
        v.ru_utime + v.ru_stime
        for v in (
            resource.getrusage(resource.RUSAGE_SELF),
            resource.getrusage(resource.RUSAGE_CHILDREN),
        )
    )


@contextmanager
def measure(row, name):
    start, used = time.perf_counter(), cpu()
    try:
        yield
    finally:
        row["ms"][name] = {
            "wall": round((time.perf_counter() - start) * 1000, 2),
            "cpu": round((cpu() - used) * 1000, 2),
        }


def one(case, host_only, wd):
    n, target = CASES[case]
    row = {"case": case, "samples": n, "target": target, "ms": {}}
    with measure(row, "simulate"):
        trace, vcd = simulate(case, n, wd)
    row.update(vcd_bytes=len(vcd), vcd_sha256=digest(vcd))
    with measure(row, "import"):
        cfg, sources = load_project(FIFO / "project.json")
        labels = ["i_rd", "i_wr", "o_full"]
        if case in WIDE:
            cfg["observed"].append("o_fill")
            labels.append("o_fill")
        p = Project(cfg, sources, seconds=TIMEOUT)
    settings = options(
        p.spec,
        SCOPE,
        skip=1,
        reset=SCOPE + ".i_reset",
        mapping={k: SCOPE + "." + k for k in labels},
    )
    scan = None
    try:
        with measure(row, "scan"):
            scan = Scan(
                p,
                vcd,
                settings,
                anchor="reset",
                target=target,
                track=None if case in WIDE else TRACK,
                timeout=TIMEOUT,
            )
    except Limit as exc:
        if case not in ("holdout", "blockloss") or "Too many distinct capture transfers" not in str(
            exc
        ):
            raise
        row.update(status="unknown", reason=str(exc))
    if scan is not None:
        if not host_only:
            with measure(row, "native"):
                scan.certify(timeout=TIMEOUT)
            row.update(
                checked_by=scan.trees.kernel_hash,
                closed_sha256=scan.trees.transcript_hash,
                closed_bytes=len(proof.frame(scan.problems, scan.trees)),
            )
        with measure(row, "export"):
            data = scan.timeline()
            r = scan.report()
        order = ["i_rd", "i_wr", "o_full"]
        if case in WIDE:
            order[2:2] = [f"o_fill[{i}]" for i in range(4)]
        require(r["signals"] == order, "Unexpected signal order")
        row.update(
            status=r["proof"],
            counts=r["counts"],
            delayed=r["delayed"],
            focus=r["focus"],
            width=r["max_reverse_masks"],
            csv_sha256=digest(data),
            csv_bytes=len(data),
            questions=r["questions"],
            transfers=r["transfers"],
            transfer_words=scan.tables.words,
            by_kind=Counter(q.label.split()[1] for q in scan.tables.problems),
        )
    if sys.platform in ("linux", "darwin"):
        scale = 1 if sys.platform == "darwin" else 1024
        row["host_peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale
        row["children_maxrss_bytes"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * scale
    if scan is not None and not host_only:
        with measure(row, "save"):
            scan.save(wd / "verified")
        with measure(row, "replay"):
            again = Scan.replay(
                p, vcd, settings, wd / "verified", anchor="reset", target=target, timeout=TIMEOUT
            )
        require(
            again.report() == r and again.trees.transcript_hash == row["closed_sha256"],
            "Replay changed the report or closed transcript",
        )
        row["replayed"] = True
        del again
    with measure(row, "occupancy"):
        ends = direct(trace)
    if n <= 1000:
        step.cache_clear()
        moves.cache_clear()
        with measure(row, "per_target"):
            other = per_target(trace)
        require(other == ends, "Single-target propagation disagrees with occupancy DP")
    row["reference_ends"] = ends[target]
    if case == "late15":
        row["archived_pair"] = archived_pair(p, trace)
    counts = Counter("ambiguous" if a == b else "clear" if a == n else "failure" for a, b in ends)
    delayed = sum(a != b and min(a, b) > i for i, (a, b) in enumerate(ends))
    if scan is None:
        row.update(reference_counts=counts, reference_delayed=delayed)
    else:
        if case in WIDE:
            trace = [(rd, wr, *bits, full) for rd, wr, full, *bits in trace]
        compare(trace, ends, data)
        require(
            counts == Counter(row["counts"]) and delayed == row["delayed"], "Incorrect report counts"
        )
        histories(scan, trace, target, min(ends[target]))
        row["matched_csv_rows"] = n
        if paths := scan.record["detail"]:
            table = scan.plant.moves
            row["agreement_clocks"] = sum(
                table[a][1] == table[b][1]
                for a, b in zip(paths["clear"], paths["failure"], strict=True)
            )
        if scan.tables.compressed:
            row["compression"] = r["compression"]
        if case == "wide":
            row["uncompressed"] = direct_budget(scan)
        if case == "stress":
            row["unscreened_floor"] = all_read_cost(trace, scan)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/scan-study.json")
    parser.add_argument(
        "--host-only", action="store_true", help="skip Rattle, label results unchecked"
    )
    parser.add_argument("--cases", choices=CASES, nargs="+", default=list(CASES))
    parser.add_argument("--worker", choices=CASES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    kernel = None if args.host_only else proof.executable()
    require(args.host_only or kernel, "Build the native checker first or select --host-only")
    args.out.parent.mkdir(exist_ok=True, parents=True)
    if args.worker:
        with tempfile.TemporaryDirectory(prefix="fifo-scan-") as wd:
            print(json.dumps(one(args.worker, args.host_only, Path(wd))))
        return
    require(
        not args.out.exists() and len(set(args.cases)) == len(args.cases),
        "Choose a new output and distinct cases",
    )
    files = [
        Path(__file__),
        TB,
        TRACK / "track.json",
        TRACK / "collision.vcd",
        FIFO / "sfifo.v",
        FIFO / "project.json",
    ]
    host = sorted((ROOT / "src/wirewitness").glob("*.py"))
    meta = {
        "wirewitness": __version__,
        "python": platform.python_version(),
        "system": [platform.system(), platform.release(), platform.machine()],
        "input_sha256": {f.name: digest(f.read_bytes()) for f in files},
        "host_sha256": digest(canonical({f.name: digest(f.read_bytes()) for f in host})),
        "kernel_sha256": digest(kernel.read_bytes()) if kernel else None,
        "runner": bool(kernel and os.environ.get("WIREWITNESS_RUNNER")),
        "limits": {"transfers": MAX_TRANSFERS, "words": MAX_WORDS},
    }
    for name in ("iverilog", "vvp", "yosys", "z3"):
        if name == "z3" and not WIDE.intersection(args.cases):
            continue
        v = subprocess.run(
            [name, "-version" if name == "z3" else "-V"],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        meta[name] = (v.stdout or v.stderr).strip().splitlines()[0]
    records = []
    for name in args.cases:
        print(name, flush=True)
        cmd = [sys.executable, "-B", __file__, "--worker", name, "--out", args.out]
        if args.host_only:
            cmd.append("--host-only")
        data = subprocess.check_output(cmd, timeout=TIMEOUT * 4)
        row = json.loads(data)
        if not args.host_only and row["status"] != "unknown":
            require(
                row["status"] == "rattle" and row.pop("checked_by") == meta["kernel_sha256"],
                "Native checker changed during the study",
            )
        print(" ", row["status"], row.get("transfers"), row["reference_ends"], flush=True)
        records.append(row)
    late = [r for r in records if r["case"].startswith("late")]
    if not args.host_only and len(late) > 1:
        require(
            len({r["closed_sha256"] for r in late}) == 1,
            "Idle clocks unexpectedly changed the checked frame",
        )
    for pair in ({"control", "stress"}, {"narrow", "wide"}):
        if not pair.issubset(args.cases):
            continue
        require(
            len({r["vcd_sha256"] for r in records if r["case"] in pair}) == 1,
            "Paired captures differ",
        )
    if {"control", "stress"}.issubset(args.cases):
        require(
            len({r["csv_sha256"] for r in records if r["case"] in ("control", "stress")}) == 1,
            "Changing explanation target changed the timeline",
        )
    with args.out.open("x") as f:
        json.dump(
            {"format": "wirewitness.scan-study/1", "tools": meta, "rows": records},
            f,
            indent=2,
            sort_keys=True,
        )
        f.write("\n")


if __name__ == "__main__":
    main()
