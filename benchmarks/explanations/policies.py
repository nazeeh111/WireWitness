"""Replay saved policies on complete Icarus populations and solve the two budgets directly.

Run as a script. No WireWitness, solver or kernel is used by the reference.
The separate --native pass recreates bundles and replays them in a new
process. The simulation labels only reach the comparison, never the planner.
"""

import argparse
import hashlib
import json
import os
import runpy
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from policy_reference import check, optimum, performance, replay

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
QUEUE = ROOT / "integration/event_queue"
SOURCES = {
    "queue": (("pulse0", "pulse1", "ready"), 5, 0x6487),
    "fetch": (("beat", "upper2", "low6"), 4, 0x39C),
    "drain": (("push", "pop", "mark"), 4, 0x9C2),
    "readback": (("blocked", "slot", "mark"), 4, 0x0F2),
}
PROFILES = {
    "queue": ("queue", "direct"),
    "fetch": ("fetch", "pre"),
    "fresh": ("fetch", "unheld"),
    "held": ("fetch", "held"),
    "data": ("fetch", "settled"),
    "drain": ("drain", "frontier"),
    "after": ("drain", "priority"),
    "spare": ("drain", "no_pop_after"),
    "readback": ("readback", "frontier"),
}


def load(name):
    return json.loads((HERE / name).read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def receipt(name):
    if name == "readback":
        return load("readback/first.json")
    return load(f"{name}-replay.json")


def inputs(name, drive):
    signals, n, _ = SOURCES[name]
    return {k: format(drive, f"0{n * 3}b")[i::3] for i, k in enumerate(signals)}


def cases(folder, tables=None):
    """Use the recorded panel only. Return drive IDs, never the computed internal state."""
    unpack = runpy.run_path
    queue = unpack(str(QUEUE / "fixture.py"))["checked_sweep"]()

    def get(k):
        return unpack(str(HERE / k / "stage.py"))["stage"]

    _, fetch, checksum = get("fetch")(ROOT, folder / "fetch")
    check(
        checksum == "63f36c186f393ea9d9565747a8906e2b7a640c150335bcd90d3e3161bb3253f2", "SERV changed"
    )
    _, drain = get("drain")(ROOT, folder / "drain", True)
    _, ram = get("readback")(folder / "readback", True)
    for name in ("readback", "drain"):
        check(
            sha((folder / name / "sweep.txt").read_bytes()) == load(name + "/first.json")["sweep"],
            name,
        )
    if tables is not None:
        tables.update(queue=queue, fetch=fetch, drain=drain, readback=ram)
    selected = {}
    for line in queue:
        _, index, front, events = line.split()
        d = int(index, 16)
        u = inputs("queue", d)
        a, b = u["pulse0"], u["pulse1"]
        # Independent correspondence to the panel in theory/incident.
        fits = (
            u["ready"] == "00001"
            and a[0] == "1"
            and a[:4] != "1111"
            and b[:4] != "1111"
            and 4 in (a.count("1"), b.count("1"))
        )
        check(fits == (int(front, 16) == 0x0444D), "Queue panel equivalence")
        if fits:
            selected[d] = int(events, 16) & 1
            check(selected[d] == int(b.count("1") == 4), "Unserved queue accounting")
    pending = {}
    held = {}
    original = {d: event & 1 for d, panel, event in fetch if panel == 1}
    for d, event in original.items():
        # A separate RTL bench (fetch/scope.py) checks the post change
        # experiment. A free beat after edge 1 can be high if the phase
        # is pending. With a hold, that same beat started the transfer.
        beats = inputs("fetch", d)["beat"]
        check(beats.count("1") == 2 and beats[-1] == "1", "Wrong transfer boundary")
        if beats[0] != beats[1]:
            pending[d] = event
        if beats[1] == "1":
            held[d] = event
    before = {d: h & 1 for d, e, f, _, _, h in drain if e == 8 and f == 0}
    after = {d: h & 1 for d, _, _, a, _, h in drain if d in before and a & 1}
    mem = {d: h & 1 for d, b, s, h, _ in ram if b == 2 and s == 3}
    check(ram[0x0F2][-1] & 1 == 0 and mem[0x0F2] == 1, "RAM timing")
    return {
        "queue": selected,
        "fetch": original,
        "fresh": pending,
        "held": held,
        "data": held,
        "drain": before,
        "after": after,
        "spare": after,
        "readback": mem,
    }


def columns(record, name):
    cmd = record["cmd"]
    if "--read" in cmd:
        return [cmd[i + 1].split("=")[0] for i, arg in enumerate(cmd) if arg == "--read"]
    names = sorted(cmd[i + 1].split("=")[0] for i, arg in enumerate(cmd) if arg == "--available")
    check(set(names) <= set(SOURCES[name][0]) and names, "Unexpected observations")
    return [f"{k}@{j}" for j in range(SOURCES[name][1]) for k in names]


def word(name, drive, menu):
    levels = inputs(name, drive)
    return sum(int(levels[k][int(t)]) << i for i, s in enumerate(menu) for k, t in [s.split("@")])


def engineer(case, menu):
    def ask(read, k, t):
        return read(menu.index(f"{k}@{t}"))

    def count(read):
        if not ask(read, "pulse1", 4):
            return False
        ones = 0
        for t in range(4):
            ones += ask(read, "pulse1", t)
            if ones >= 3:
                return True
            if ones + 3 - t < 3:
                return False
        raise ValueError("Impossible count")

    def shortcut(read):
        if not ask(read, "pulse0", 1) and not ask(read, "pulse0", 2):
            return True
        return count(read)

    def align(read, order):
        if ask(read, "low6", 3):
            return False
        for t in order[:-1]:
            if ask(read, "beat", t):
                return ask(read, "upper2", t)
        return ask(read, "upper2", order[-1])

    def drain(read):
        if case == "drain" and not ask(read, "pop", 3):
            return False
        for t in (2, 1):
            if ask(read, "push", t):
                return ask(read, "mark", t)
        return ask(read, "mark", 0)

    def ram(read):
        t = 1 if ask(read, "slot", 3) == ask(read, "slot", 1) else 0
        return ask(read, "mark", t)

    if case == "queue":
        return {"count": count, "shortcut": shortcut}
    if case == "fetch":
        return {
            "reverse": lambda ask: align(ask, [2, 1, 0]),
            "middle": lambda ask: align(ask, [1, 2, 0]),
        }
    if case in ("fresh", "held", "data"):
        return {"reverse": lambda ask: align(ask, [1, 0] if case == "fresh" else [1])}
    return {"last_write": ram if case == "readback" else drain}


def audit(key, drives, record):
    name, _ = PROFILES[key]
    target = SOURCES[name][2]
    menu = columns(record, name)
    n = len(menu)
    vectors = {d: word(name, d, menu) for d in drives}
    weights = Counter(vectors.values())
    check(len(set(weights.values())) == 1, "Different multiplicities require a weighted comparison")
    rows = {}
    for d, label in drives.items():
        check(rows.setdefault(vectors[d], label) == label, "Full menu is ambiguous")
    incident = vectors[target]
    check(
        rows[incident] == 1 and record["proof"] == "rattle" and record["replay"], "Incident or receipt"
    )
    ref = optimum(rows, incident, n)
    check(
        record["fixed_cost"] == len(ref["fixed"][0]) and record["fixed_readings"] in ref["fixed"],
        f"{key} wrong fixed solution",
    )
    refpoints = ref["frontier"]
    check([[p["worst"], p["spent"]] for p in record["frontier"]] == refpoints, f"{key} wrong frontier")
    results = []
    for i, point in enumerate([record, *record["frontier"]]):
        cost = replay(point["tree"], rows, incident, n)
        check(
            cost["path"] == point["path"] and len(cost["path"]) == point["spent"],
            "Wrong incident path",
        )
        check(cost["worst"] == point.get("worst", point.get("worst_cost")), "Wrong policy depth")
        if not i:
            check(cost["worst"] == refpoints[0][0], "Blind depth differs from optimum")
        else:
            end = refpoints[i][0] - 1 if i < len(refpoints) else n
            check(
                point["through"] == end and point["offset"] == end + 1 - point["spent"],
                "Wrong price interval",
            )
        results.append(cost)
    # Order-sensitive distribution of contexts left at every proposed prefix.
    alive = list(drives)
    counts = []
    for i in range(record["spent"] + 1):
        yes = sum(drives[d] for d in alive)
        counts.append([len(alive) - yes, yes])
        if i < record["spent"]:
            index, answer = record["path"][i]
            alive = [d for d in alive if (vectors[d] >> index) & 1 == answer]
    check(counts[-1][0] == 0 and target in alive, "Prefix did not reach the answer")
    experts = {k: performance(rows, incident, n, proc) for k, proc in engineer(key, menu).items()}
    return {
        "drive": target,
        "matching": len(drives),
        "events": sum(drives.values()),
        "vectors": len(rows),
        "menu": menu,
        "reference": ref,
        "blind": results[0],
        "tailored": results[1:],
        "expert": experts,
        "prefix_clear_event": counts,
    }


def native(folder):
    def invoke(argv):
        return subprocess.check_output(
            [sys.executable, "-B", ROOT / "ww", *argv],
            env={**os.environ, "PYTHONHASHSEED": "0"},
            cwd=ROOT,
            timeout=480,
        )

    for name in SOURCES:
        for key, record in receipt(name)["conditions"].items():
            if key.startswith("old_"):
                continue
            argv = [
                s.replace("build/" + name + "/", str(folder / name) + "/") for s in record["cmd"][1:]
            ]
            dest = folder / (name + "-" + key)
            raw = invoke([*argv, "-o", dest])
            row = json.loads(raw)
            for field in (
                "proof",
                "status",
                "tree",
                "fixed_readings",
                "worst_cost",
                "path",
                "spent",
                "frontier",
                "size",
                "reason",
                "write_checks",
                "all_readings_status",
            ):
                if field in record:
                    check(record[field] == row[field], f"{name}/{key} changed {field}")
            check(raw == invoke([*argv, "--replay", dest]), f"{name}/{key} replay changed stdout")
            source = dest / "closed.ww"
            check(
                sha(source.read_bytes()) == record.get("transcript", record.get("sha")),
                f"{name}/{key} changed native question bytes",
            )
            invoke(["replay", source, "--json"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--native", action="store_true", help="also rebuild proof bundles in temporary directories"
    )
    parser.add_argument(
        "--check", action="store_true", help="require agreement with the published tables"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ww-questions-") as tmp:
        folder = Path(tmp)
        groups = cases(folder)
        result = {
            k: audit(k, groups[k], receipt(n)["conditions"][i]) for k, (n, i) in PROFILES.items()
        }
        if args.native:
            native(folder)
    if args.check:
        check(result == load("policies.json"), "Comparisons changed")
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
