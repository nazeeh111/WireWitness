"""Compare the reset-segment bound against explicit walks on reused controller RTL.

Run from WireWitness. Uses the host compiler, no submitted proof objects.
"""

import hashlib
import json
import sys
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import trial, trial_visits
from wirewitness.common import Budget, Error
from wirewitness.engine import Project
from wirewitness.spec import load_project

BASE = ROOT / "integration"
CASES = {
    "axis_scan/project": (),
    "arbiter/project": (),
    "axil_write/project": (
        "s_axil_wready",
        "s_axil_bvalid",
        "s_axil_awvalid",
        "s_axil_wvalid",
        "s_axil_bready",
    ),
    "serv/complete": ("i_wb_ibus_ack", "i_ibus_adr[1]", "o_ibus_ack"),
    "filters/vector": ("stored_value_q", "update_stored_value", "enable_i"),
}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def walk(start, edges, lows, quiet):
    """Greedy nearest-new low word. A successful path certifies that the cap is trivial.

    A failure is inconclusive since a different order may succeed.
    Return move indices allowing direct replay against the recorded graph.
    """
    missing = set(lows)
    route = []
    at = start
    while missing:
        queue = deque([(at, [])])
        seen = {at}
        match = None
        while queue and match is None:
            state, prefix = queue.popleft()
            for i, (s, w, y, t, _) in enumerate(edges):
                if s != state or (quiet and y):
                    continue
                if w in missing:
                    match = (w, t, prefix + [i])
                    break
                if t not in seen:
                    seen.add(t)
                    queue.append((t, prefix + [i]))
        if match is None:
            return None
        w, at, path = match
        route.extend(path)
        missing.remove(w)
    at = start
    visited = set()
    for i in route:
        s, w, y, t, _ = edges[i]
        check(at == s and not (quiet and y), "Path discontinuity")
        visited.add(w)
        at = t
    check(lows <= visited, "Unvisited low")
    return route


def run(name, added):
    cfg, sources = load_project(BASE / (name + ".json"))
    for field in ("budget", "candidates"):
        cfg.pop(field, None)
    cfg["observed"] += list(added)
    check(not cfg.get("assume"), "Unexpected input restrictions")
    result = {
        "config": cfg,
        "sources": {k: hashlib.sha256(v.encode()).hexdigest() for k, v in sources.items()},
    }
    try:
        t = trial.Trial(
            Project(cfg, sources, seconds=240, port_aliases=True), keep_pins=True, limit=0, timeout=480
        )
        graph = t.c
        lows = {k for k, v in graph.table.items() if not v}
        check(0 < len(lows) < len(graph.table), "Constant event")
        start = graph.start // 2
        report = t.report()
        check(report["proof"] == "unchecked", "Host checks only")
        packed = len(report["separated_flips"])
        result.update(
            states=report["states"],
            moves=[list(move) for move in graph.moves],
            start=start,
            pins=report["pins_lsb"],
            words=len(graph.table),
            nonalarm=len(lows),
            clock_count=report["clocks"],
            clock_bound=report["clock_lower"],
            read_count=len(report["readings"]),
            read_bound=report["read_lower"],
            packing=packed,
            raw=report["minimum_raw"],
            method=report.get("read_bound_method", "packing"),
            available=trial_visits.supported(graph),
            visits=trial_visits.propose(graph, packed, Budget()),
            visits_zero_lower=trial_visits.propose(graph, 0, Budget()),
            quiet=walk(start, graph.moves, lows, True),
            all_edges=walk(start, graph.moves, lows, False),
            inspected=len(t.problems),
        )
    except Error as exc:
        result["error"] = str(exc)[:320]
    return result


if __name__ == "__main__":
    before = json.loads((HERE / "controllers.json").read_bytes())
    check(set(before) == set(CASES), "Changed controller list")
    for case, pins in CASES.items():
        row = run(case, pins)
        check(row == before[case], f"Changed controller data for {case}")
        print(case, row.get("error", f"Improved bound found = {bool(row.get('visits'))}"))
