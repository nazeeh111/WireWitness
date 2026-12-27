"""Check the minimum direct readings, then minimum clocks, on sampled RTL."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from fixtures import BUS, ROOT, SOURCES, project, sample
from oracle import Machine

HERE = Path(__file__).resolve().parent
REFERENCE = HERE / "reference.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def outcome(m, sticky):
    (raw, clocks), route, expanded = m.shortest(sticky)
    require(not m.survivors(route), "Lower bound witness failed exhaustive replay")
    raw_edges = [i for i, (_, direct, _) in enumerate(route, 1) if direct]
    require((len(raw_edges), len(route)) == (raw, clocks), "Inconsistent reference cost")
    return {
        "raw": raw,
        "clocks": clocks,
        "commands": [u for u, _, _ in route],
        "raw_edges": raw_edges,
        "settled": expanded,
    }


def setup(case, work):
    # Use the same FIFO configuration as the integration study, but make
    # full immediately visible. The trigger receives only write and full.
    path = project(case)
    if case == "stream_fifo":
        cfg = json.loads(path.read_bytes())
        cfg.update(observed=["i_wr", "o_full"], candidates=[])
        cfg["sources"] = ["sfifo.v"]
        (work / "sfifo.v").write_bytes((path.parent / "sfifo.v").read_bytes())
        path = work / "project.json"
        path.write_bytes(encode(cfg))
    return path


def check_steps(machine, steps, expected):
    state = machine.start
    route = []
    for step in steps:
        if step is None:
            state, latch = machine.start, 0
            route.append((None, False, False))
            continue
        require(route, "Output omitted the first reset")
        u = step["drive"]
        word, alarm, state = machine.graph[state][u]
        latch |= alarm
        require(
            (word, alarm, latch) == (step["word"], step["alarm"], step["sticky"]),
            f"Pre/post-edge disagreement at clock {len(route) + 1}",
        )
        require(type(step["raw"]) is bool and type(step["read"]) is bool, "Invalid sample selection")
        route.append((u, step["raw"], step["read"]))
    require(
        (sum(q for _, q, _ in route), len(route)) == (expected["raw"], expected["clocks"]),
        "Drive cost differs from the independent optimum",
    )
    require(not machine.survivors(route), "Selected samples leave a wrong alarm")


def all_drives(machine, groups):
    """Simulate every pair of charged alarms together with the reference.

    A reset always returns all three latches to zero. Reachability of
    ordinary prefixes therefore covers any number of reset segments.
    """
    from itertools import combinations

    rivals = []
    for words in groups:
        require(words and words == sorted(set(words)), "Malformed charged rival")
        f = machine.ref ^ sum(1 << machine.index[w] for w in words)
        require(f in machine.rivals and f not in rivals, "Invalid charged rival")
        rivals.append(f)
    states = 0
    for a, b in combinations(rivals, 2):
        pending = [(machine.start, 0, 0, 0)]
        seen = set(pending)
        while pending:
            s, r, x, y = pending.pop()
            for w, bit, t in machine.graph[s].values():
                u = a >> machine.index[w] & 1
                v = b >> machine.index[w] & 1
                require(bit in (u, v), "One raw bit catches both rivals")
                step = t, r | bit, x | u, y | v
                require(step[1] in step[2:], "One sticky bit catches both rivals")
                if step not in seen:
                    seen.add(step)
                    pending.append(step)
        states += len(seen)
    return states


def check_readings(machine, report):
    """Evaluate the claimed witnesses directly, independent of the compiler."""
    steps = report["steps"]
    asked = {
        (i, k)
        for i, s in enumerate(steps, 1)
        if s
        for k in ("alarm", "sticky")
        if s["raw" if k == "alarm" else "read"]
    }
    used = set()
    packed = 0
    explained = set()
    for wit in report["readings"]:
        site = (wit["edge"], wit["signal"])
        require(site in asked and site not in explained, "Unscheduled or duplicate observation")
        explained.add(site)
        rival = machine.ref ^ sum(1 << machine.index[w] for w in wit["flips"])
        require(rival in machine.rivals, "Unknown rival")
        sticky = 0
        changed = set()
        for i, s in enumerate(steps, 1):
            if not s:
                sticky = 0
                continue
            bit = (rival >> machine.index[s["word"]]) & 1
            sticky |= bit
            if bit != s["alarm"]:
                changed.add((i, "alarm"))
            if sticky != s["sticky"]:
                changed.add((i, "sticky"))
        require(changed & asked == {site}, "Reading has no isolating alternative")
        if wit["packed"]:
            require(used.isdisjoint(changed), "One site detects two charged rivals")
            used.update(changed)
            packed += 1
    lower = len(report["separated_flips"])
    visits = all_drives(machine, report["separated_flips"])
    require(
        0 < lower <= len(asked)
        and lower == report["read_lower"]
        and report["read_optimal"] == (lower == len(asked)),
        "Wrong all-drive reading bound",
    )
    packed = max(packed, lower)
    require(
        explained == asked
        and packed == report["read_lower_on_drive"]
        and report["read_optimal_on_drive"] == (packed == len(asked)),
        "Wrong reading bound",
    )
    return visits


def check_report(case, family, m, ref, report):
    require((report["inputs_lsb"], report["pins_lsb"]) == BUS[case], "Changed command or pin order")
    require(
        report["alarm_family"] == family and report["status"] == "complete" and not report["assume"],
        "Wrong scope for the unconstrained control graph",
    )
    require(
        report["legal_words"] == m.words and report["alarm_words"] == m.ones,
        "Reachable truth table differs from original RTL",
    )
    require(
        report["minimum_raw"] == report["clock_bound_at_raw"] == ref["raw"]
        and report["clock_lower"] == report["clocks"] == ref["clocks"]
        and report["clock_optimal"] is True,
        "Missing or incorrect optimality claim",
    )
    require(report["sticky_sufficient"] == (ref["raw"] == 0), "Incorrect observability decision")
    flips = report["alternative_flips"]
    require(flips == sorted(set(flips)), "Invalid rival word set")
    rival = m.ref ^ sum(1 << m.index[w] for w in flips)
    require(rival in m.rivals and m.hidden(rival) == bool(ref["raw"]), "Incorrect alternative")
    steps = report["steps"]
    for key, kind in [("raw_edges", "raw"), ("sticky_edges", "read")]:
        require(
            report[key] == [i for i, x in enumerate(steps, 1) if x and x[kind]], "Changed sample index"
        )
    check_steps(m, steps, ref)
    return check_readings(m, report)


def native(case, family, m, ref, path, work):
    folder = work / (case + "-" + family)
    base = [sys.executable, "-B", ROOT / "ww"]
    cmd = [*base, "trial", path, "--json", "--timeout", "420"]
    if case == "mailbox":
        cmd += ["--history", "0"]

    def ww(args):
        return json.loads(subprocess.check_output(args, cwd=ROOT, timeout=900))

    r = ww([*cmd, "--family", family, "-o", folder])
    require(r == ww([*cmd, "--replay", folder]), "Replay changed report or EDA results")
    eda = r.pop("eda")
    require(
        eda and all(eda[x] for x in ("trial_full_trace", "trial_readings", "alternative_rejected")),
        "Missing trial simulation evidence",
    )
    require(
        r == json.loads((folder / "report.json").read_bytes()) and r["proof"] == "rattle",
        "Unverified saved report",
    )
    proof = json.loads((folder / "proof.json").read_bytes())
    verdict = ww([*base, "replay", folder / "closed.ww", "--json"])
    require(
        verdict["status"] == "accepted"
        and verdict["replay_sha256"] == proof["replay_sha256"]
        and verdict["transcript_sha256"] == sha((folder / "closed.ww").read_bytes()),
        "Missing or changed transcript check",
    )
    visits = check_report(case, family, m, ref, r)
    require(r["read_optimal"], "Open total-read gap on a reference case")
    return {
        "report": r,
        "questions": len(proof["questions"]),
        "states_over_rival_pairs": visits,
        "closed_bytes": (folder / "closed.ww").stat().st_size,
        "monitor_sha256": sha((folder / "monitor.sv").read_bytes()),
        "kernel": proof["kernel_sha256"],
        "replay": proof["replay_sha256"],
        "closed_sha256": proof["transcript_sha256"],
    }


def maxrss(children=False):
    import resource

    who = resource.RUSAGE_CHILDREN if children else resource.RUSAGE_SELF
    return resource.getrusage(who).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def host_peak():
    if sys.platform == "darwin":
        return maxrss()
    if sys.platform == "linux":
        # ru_maxrss may include the launching process's RSS before exec.
        # VmHWM belongs to the current address space.
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                _, value, unit = line.split()
                require(unit == "kB" and int(value) > 0, "Invalid VmHWM")
                return int(value) * 1024
    raise ValueError("Measurements require Linux with /proc or macOS")


def worker(method):
    """Time one mixed search and its separate exhaustive replay."""
    data, family = json.load(sys.stdin)
    start, moves, width = data
    if method != "reference":
        sys.path.insert(0, str(ROOT / "src"))
        from wirewitness.common import Budget
        from wirewitness.trial_model import Campaign
        from wirewitness.trial_search import plan

    require(maxrss(children=True) == 0, "A child ran before search")
    before = host_peak()
    t0 = time.perf_counter_ns()
    if method != "reference":
        c = Campaign(width, [start], moves, family)
        record, effort = plan(c, Budget(180), unit_first=method == "planner")
        steps = c.play(record["path"])
        cost = sum(x["raw"] for x in steps if x), len(steps)
    else:
        m = Machine(start, moves, width, family)
        cost, route, effort = m.shortest(True)
    elapsed = time.perf_counter_ns() - t0

    result = {
        "ns": elapsed,
        "host_peak_bytes": host_peak(),
        "host_before_bytes": before,
        "child_peak_bytes": maxrss(children=True),
        "rusage_peak_bytes": maxrss(),
        "expanded": effort,
        "cost": cost,
    }
    t0 = time.perf_counter_ns()
    replay = Machine(*data, family)
    if method != "reference":
        check_steps(replay, steps, {"raw": cost[0], "clocks": cost[1]})
    else:
        require(not replay.survivors(route), "Measured witness failed exhaustive replay")
    result["replay_ns"] = time.perf_counter_ns() - t0
    if method != "reference":
        result["canonical_sticky_reads"] = sum(x["read"] for x in steps if x)
    print(json.dumps(result))


def measure(data, family, expected, repeat):
    rows = {"reference": [], "planner": [], "priced": []}
    methods = list(rows)
    for i in range(repeat):
        offset = i % len(methods)
        for method in methods[offset:] + methods[:offset]:
            row = json.loads(
                subprocess.check_output(
                    [sys.executable, "-B", __file__, "--worker", method],
                    input=encode([data, family]),
                    timeout=400,
                )
            )
            require(row["cost"] == [expected["raw"], expected["clocks"]], "Measured cost mismatch")
            if method != "planner":
                require((row["child_peak_bytes"] > 0) == (method == "priced"), "Unexpected child RSS")
            rows[method].append(row)
    return rows


def memory_control():
    """Run all three searches from a deliberately large driver on a tiny common graph."""
    data = [0, [[0, 0, 0, 0, 0], [0, 1, 1, 0, 1]], 1]
    pad = b"x" * (64 << 20)
    results = measure(data, "boolean", {"raw": 0, "clocks": 3}, 1)
    control = {"driver_padding_bytes": len(pad)}
    for method, (row,) in results.items():
        control[method] = {key: val for key, val in row.items() if key.endswith("_bytes")}
        require(row["host_peak_bytes"] < len(pad), f"{method} failed driver isolation control")
    return control


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("x") as f:
        json.dump(data, f, sort_keys=True, indent=2)
        f.write("\n")


def run(args):
    tables, samples, receipts = {}, {}, {}
    require(not args.receipts or args.native, "--receipts needs --native")
    with TemporaryDirectory(prefix="trial-study-") as name:
        work = Path(name)
        for case in SOURCES:
            data = sample(case, work)
            path = setup(case, work)
            info = {
                "project_sha256": sha(encode(json.loads(path.read_bytes()))),
                "rtl_sha256": {p.name: sha(p.read_bytes()) for p in SOURCES[case][3]},
                "commands_lsb": BUS[case][0],
                "pins_lsb": BUS[case][1],
                "graph_sha256": sha(encode(data)),
                "transitions": len(data[1]),
            }
            for family in ("cube", "boolean"):
                m = Machine(*data, family)
                ref = outcome(m, True)
                baseline = outcome(m, False)
                hidden = sum(m.hidden(f) for f in m.rivals)
                require(bool(hidden) == bool(ref["raw"]), "Inconsistent sticky-only diagnosis")
                info[family] = {
                    "indistinguishable_by_sticky": hidden,
                    "mixed": ref,
                    "direct_only": baseline,
                    "rivals": len(m.rivals),
                    "search_rivals": len(m.search),
                }
                detail = ""
                if args.native:
                    receipt = native(case, family, m, ref, path, work)
                    receipts[f"{case}/{family}"] = receipt
                    reads = len(receipt["report"]["sticky_edges"])
                    detail = f", CLI passed with {reads} sticky reads"
                print(
                    f"{case:12} {family:7} raw/clocks {ref['raw']}/{ref['clocks']}, "
                    f"direct only {baseline['raw']}/{baseline['clocks']}{detail}",
                    flush=True,
                )
                if args.measure:
                    samples[f"{case}/{family}"] = measure(data, family, ref, args.repeat)
            info.update(words=m.words, positive=m.ones, states=len(m.graph))
            tables[case] = info
    if args.compare:
        require(encode(tables) == encode(json.loads(REFERENCE.read_bytes())), "Reference changed")
    if args.out:
        save(args.out, tables)
    if args.receipts:
        save(args.receipts, {"reference_sha256": sha(encode(tables)), "cases": receipts})
    if args.measure:
        save(
            args.measure,
            {
                "os": platform.system(),
                "arch": platform.machine(),
                "python": platform.python_version(),
                "z3": subprocess.check_output(["z3", "--version"], text=True).strip(),
                "reference_sha256": sha(encode(tables)),
                "memory_control": memory_control(),
                "samples": samples,
            },
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--out", type=Path, help="fresh file for deterministic graph and reference results"
    )
    mode.add_argument("--compare", action="store_true", help="compare with the archived reference")
    parser.add_argument("--native", action="store_true", help="also build and replay each ww trial")
    parser.add_argument("--measure", type=Path, help="fresh file for host search measurements")
    parser.add_argument("--receipts", type=Path, help="fresh file for reports and native identities")
    parser.add_argument("--repeat", type=int, choices=range(1, 11), default=3)
    parser.add_argument("--worker", choices=["reference", "planner", "priced"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker)
    else:
        run(args)
