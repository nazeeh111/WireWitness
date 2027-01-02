"""Shortest explanations of eight sampled AXI controls, using exhaustive input paths.

Run from a clean repository root with Python 3.10+. Add --host for the ordinary
Yosys/Z3 diagnosis comparison only. No native checker is invoked. Each trial
chooses individual cells. A loss removes one such cell, every chosen cell at
one time, or every chosen occurrence of one pin. The reset and clock are trusted.
"""

import argparse
import hashlib
import json
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path.cwd()
HERE = ROOT / "integration/axis_scan"
sys.path.insert(0, str(HERE))
from axis_scan import sample  # Independent reader for this specific Icarus bench.

if not __debug__:
    raise SystemExit("Run this reference without Python optimization flags")

CONFIG = json.loads((HERE / "project.json").read_bytes())
PINS = json.loads((HERE / "protocol.json").read_bytes())["pins"]
ORDER = sorted(PINS, key=PINS.get)  # D, V, R, S in host fact order.
CASES = ("refill", "empty", "unresolved", "bad_refill")
SCOPE = "axis_bench.probe"


def trajectories():
    """All binary S,D drives. No source stability assumption on stalls."""
    digest = hashlib.sha256()
    paths = []
    for drive in range(65536):
        ready = valid = temp = pins = events = 0
        for t in range(8):
            s, d = divmod((drive >> (14 - 2 * t)) & 3, 2)
            pins = 16 * pins + 8 * s + 4 * ready + 2 * valid + d
            events = 2 * events + (s and ready and valid and not d)
            next_ready = d or (not temp and (not valid or not s))
            if ready:
                if d or not valid:
                    valid = s
                else:
                    temp = s
            elif d:
                valid, temp = temp, 0
            ready = next_ready
        digest.update(f"PATH {drive:04x} {pins:08x} {events:02x}\n".encode())
        paths.append((pins, events))
    recorded = json.loads((HERE / "results.json").read_bytes())
    assert digest.hexdigest() == recorded["paths_sha256"]
    rtl = (HERE / "axis_register.v").read_bytes()
    assert hashlib.sha256(rtl).hexdigest() == recorded["axis_register.v"]
    return paths


def smallest(rows):
    # If a path already disagrees on a subset, satisfying it covers the superset
    # even after any fixed deletion. A minimum explanation needs no other cell.
    minimal = []
    for diff in sorted(set(rows), key=int.bit_count):
        if all(diff & prev != prev for prev in minimal):
            minimal.append(diff)
    return minimal


def optima(rows, names, loss):
    relevant = [b for b in names if any(row & b for row in rows)]
    key = {"edge": 1, "pin": 0}
    if loss == "none":
        removals = [0]
    else:
        groups = {}
        for b in relevant:
            label = names[b]
            group = label if loss == "cell" else label[key[loss]]
            groups[group] = groups.get(group, 0) | b
        removals = list(groups.values()) or [0]
    constraints = smallest(row & ~gone for row in rows for gone in removals)
    if 0 in constraints:
        return None  # Some opposing path survives even the complete capture.
    for size in range(len(relevant) + 1):
        answers = []
        for selected in combinations(relevant, size):
            mask = sum(selected)
            if all(mask & row for row in constraints):
                answers.append([names[b] for b in selected])
        if answers:
            return answers
    raise AssertionError("The full selection must work")


def compare_host(target, raw, names, verdict, design):
    from wirewitness.capture import options
    from wirewitness.diagnosis import Diagnosis
    from wirewitness.engine import Project

    cfg = dict(CONFIG, start="reset", history=target, delay=7 - target)
    project = Project(cfg, {n: (HERE / n).read_text() for n in cfg["sources"]}, design=design)
    settings = options(project.spec, SCOPE, skip=1, reset=SCOPE + ".rst")
    record = Diagnosis(project, raw, settings)
    assert record.status == verdict
    assert [(f.signal, f.cycle, int(f.value)) for f in record.capture.facts] == [
        (PINS[k], int(t), int(value)) for k, t, _, value in names.values()
    ]
    return [list(names.values())[i] for i in record.record["reason"]], project.design


def trial(case, paths, host):
    raw = (HERE / f"{case}.vcd").read_bytes()
    mask = observed = 0
    names = {}
    for t, (_, word) in enumerate(sample(raw, [PINS[k] for k in ORDER])):
        for k, value in zip(ORDER, word, strict=True):
            if value in "01":
                b = 1 << (28 - 4 * t + "DVRS".index(k))
                mask |= b
                observed |= int(value) * b
                names[b] = f"{k}{t}={value}"
    rows = [((pins ^ observed) & mask, events) for pins, events in paths]
    fits = [events for diff, events in rows if not diff]
    design = None
    result = []
    for target in range(8):
        flag = 128 >> target
        outcomes = {bool(e & flag) for e in fits}
        if len(outcomes) == 2:
            item = {"status": "ambiguous"}
        else:
            status = ("failure" if True in outcomes else "clear") if outcomes else "inconsistent"
            oppose = smallest(diff for diff, e in rows if bool(e & flag) not in outcomes)
            item = {"status": status}
            for group in ("none", "cell", "edge", "pin"):
                item[group] = optima(oppose, names, group)
        if host:
            item["deletion"], design = compare_host(target, raw, names, item["status"], design)
        result.append(item)
    return {"facts": len(names), "paths": len(fits), "targets": result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true")
    args = parser.parse_args()
    if args.host:
        sys.path.insert(0, str(ROOT / "src"))
    paths = trajectories()
    print(json.dumps({name: trial(name, paths, args.host) for name in CASES}, indent=2))
