"""Check AXI trigger drives against an independent Icarus transition table."""

import argparse
import hashlib
import itertools
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
AXIS = HERE.parent
ROOT = AXIS.parents[1]
START = (0, False)
PINS = ["m_axis_tready", "m_axis_tvalid", "s_axis_tready", "s_axis_tvalid"]  # low bit first
INPUTS = [PINS[0], PINS[3]]


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def materials():
    """Use the same exact projects and sources in the study and the offline lab."""
    ref = AXIS / "project.json"
    cfg = json.loads(ref.read_bytes())
    src = (AXIS / "axis_register.v").read_bytes()
    pin = json.loads((AXIS / "protocol.json").read_bytes())["source"]
    check(hashlib.sha256(src).hexdigest() == pin["sha256"], "Unexpected skid buffer bytes")
    check(cfg.pop("parameters") == {"DATA_WIDTH": 32, "REG_TYPE": 2}, "Changed parameters")
    check(cfg["observed"] == PINS[::-1], "Changed scope")
    cfg.update(top="axis_source", event="skid." + cfg["event"])
    cfg["sources"].append("axis_source.sv")
    files = {"axis_register.v": src, "axis_source.sv": (HERE / "axis_source.sv").read_bytes()}
    cfg["assume"] = ["!held || s_axis_tvalid"]
    for mode in ("hold", "quiet"):
        if mode == "quiet":
            cfg["assume"].append("!first || !s_axis_tvalid")
        files[f"{mode}.json"] = (json.dumps(cfg, indent=2) + "\n").encode()
    return files


def projects(out):
    """Put both constrained projects beside one copy of the pinned RTL."""
    files = materials()
    out.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        (out / name).write_bytes(data)
    return {"free": AXIS / "project.json", "hold": out / "hold.json", "quiet": out / "quiet.json"}


def sample(out):
    """Measure the four skid states and check a deliberately inverted stall condition."""
    source = (out / "axis_source.sv").read_text()
    check(source.count("&& !s_axis_tready;") == 1, "Cannot locate the stall condition")
    audit = out / "audit"
    audit.mkdir()
    (audit / "broken.sv").write_text(source.replace("&& !s_axis_tready;", "&& s_axis_tready;"))
    for name in ("audit/broken.sv", "axis_source.sv"):
        cmd = ["iverilog", "-g2012", "-s", "controls", "-o", "audit/controls.vvp"]
        subprocess.run(
            [*cmd, "axis_register.v", name, HERE / "controls.sv"],
            cwd=out,
            check=True,
            timeout=60,
        )
        run = subprocess.run(
            ["vvp", "audit/controls.vvp"],
            cwd=out,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if name == "audit/broken.sv":
            check(
                run.returncode == 1 and "stall marker mismatch" in run.stdout,
                "Inverted stall condition escaped the negative control",
            )
        else:
            run.check_returncode()
    rows = [tuple(map(int, line.split())) for line in run.stdout.splitlines()]
    edges = {(s, cmd): (word, hit, nxt) for s, cmd, word, hit, nxt in rows}
    check(
        len(rows) == 16 and set(edges) == set(itertools.product([0, 1, 3, 6], range(4))),
        "Incomplete control graph",
    )
    # Zero occurs only at reset. A full skid state (6) is entered only via
    # word 14. The two distinct exits are words 3 and 11.
    check(all(t != 0 for _, _, t in edges.values()), "Unexpected spontaneous reset")
    check(
        all((s == 0) == (w & 6 == 0) for (s, _), (w, _, _) in edges.items()),
        "Changed reset-only words",
    )
    check({w for (s, _), (w, _, t) in edges.items() if s != 6 and t == 6} == {14}, "Changed entry")
    check({w for (s, _), (w, _, t) in edges.items() if s == 6 and t != 6} == {3, 11}, "Changed exits")
    return edges


def graph(edges, mode):
    """Form the reachable product with the two environment rules, independently of Yosys."""
    pending = [START]
    states = {}
    while pending:
        key = pending.pop()
        if key in states:
            continue
        s, stalled = key
        states[key] = {}
        for cmd in range(4):
            word, hit, target = edges[s, cmd]
            valid = cmd >> 1
            if (stalled and not valid) or (mode == "quiet" and s == 0 and valid):
                continue
            nxt = (target, mode != "free" and bool(valid and not (word & 4)))
            states[key][cmd] = (word, hit, nxt)
            pending.append(nxt)
    return states


def compare_graph(states, plant):
    """Match every command and successor, allowing a permutation of control states."""
    check(plant["inputs"] == ["in:0:" + x for x in INPUTS], "Changed drive bus")
    rows = plant["domain"]["rows"]
    (root,) = (i for i, row in enumerate(rows) if row["parent"] is None)
    moves = plant["moves"]
    edges = {(s, cmd): (w, y, t) for s, w, y, t, cmd in moves}
    check(len(edges) == len(moves) == sum(map(len, states.values())), "Wrong edge count")
    mapped = {START: root}
    queue = [START]
    while queue:
        s = queue.pop()
        for cmd, (word, hit, target) in states[s].items():
            w, y, t = edges[mapped[s], cmd]
            check((word, hit) == (w, y), "Wrong pin word or alarm")
            if target not in mapped:
                mapped[target] = t
                queue.append(target)
            check(mapped[target] == t, "Wrong successor")
    check(len(mapped) == len(rows) and set(mapped.values()) == set(range(len(rows))), "Wrong states")


def indistinguishable(states, function):
    """Follow the DUT and two latches. A shared clear always returns to START."""
    todo = [(START, 0)]
    visited = set()
    while todo:
        state, old = todo.pop()
        if (state, old) in visited:
            continue
        visited.add((state, old))
        for word, hit, target in states[state].values():
            level = old | hit
            if level != (old | ((function >> word) & 1)):
                return False
            todo.append((target, level))
    return True


def verify_drive(states, report, family):
    """Count the distinct functions agreeing with exactly the designated samples."""
    legal = {w for row in states.values() for w, _, _ in row.values()}
    check(report["pins_lsb"] == PINS and report["inputs_lsb"] == INPUTS, "Pin order changed")
    check(report["legal_words"] == sorted(legal) and report["alarm_words"] == [14], "Wrong domain")
    check(report["steps"][0] is None, "Missing initial clear")
    checks = []
    state, seen = START, 0
    for step in report["steps"]:
        if step is None:
            state, seen = START, 0
            continue
        word, hit, state = states[state][step["drive"]]
        seen |= 1 << word
        sticky = int(bool(seen & (1 << 14)))
        check(
            (word, hit, sticky) == (step["word"], step["alarm"], step["sticky"]),
            "Trace differs from the DUT",
        )
        if step["raw"]:
            checks.append((1 << word, hit))
        if step["read"]:
            checks.append((seen, sticky))
    if family == "boolean":
        mask = sum(1 << w for w in legal)
        functions = {f & mask for f in range(1 << 16)}
    else:
        functions = {0}
        for literals in itertools.product((None, 0, 1), repeat=4):
            functions.add(
                sum(
                    1 << w
                    for w in legal
                    if all(b is None or ((w >> i) & 1) == b for i, b in enumerate(literals))
                )
            )
    # Each one-word rival forces an occurrence of that word. A rival
    # surviving *all* sticky comparisons also forces its own raw reading.
    target = 1 << 14
    silent = {f for f in functions if indistinguishable(states, f)}
    required = {w for w in legal if target ^ (1 << w) in functions}
    direct = {w for w in legal if target ^ (1 << w) in silent}
    first = {w for w, _, _ in states[START].values()}
    if family == "boolean":
        check(
            required == legal and direct == {2, 3, 10, 11} and len(silent) == 16,
            "Unexpected blind set",
        )
        check(report["post_rise_only"] == sorted(direct), "Reported hidden words do not match")
        clocks = len(legal) + len(first) + 1  # Clear per first word, plus a second entry.
    else:
        check(
            required == {6, 10, 12, 14, 15} and direct == {10} and len(silent) == 2,
            "Unexpected cube rivals",
        )
        check(first.isdisjoint(required), "A first word may now cover a required case")
        clocks = len(required) + 2  # One clear and one initial command.
    raw = len(direct)
    check({s["word"] for s in report["steps"] if s and s["raw"]} == direct, "Unexpected raw sites")
    survivors = {f for f in functions if all(bool(f & query) == bit for query, bit in checks)}
    check(survivors == {target}, "The selected samples leave a wrong alarm")
    check(
        raw == report["minimum_raw"] == sum(bool(s and s["raw"]) for s in report["steps"]),
        "Unexpected direct read cost",
    )
    check(
        clocks == report["clock_lower"] == len(report["steps"]) and report["clock_optimal"],
        "Unexpected clock cost",
    )
    return {"functions": len(functions), "sticky_only": len(silent), "raw": raw, "clocks": clocks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new study directory")
    parser.add_argument("--projects-only", action="store_true", help="only prepare the two projects")
    args = parser.parse_args()
    paths = projects(args.out)
    if args.projects_only:
        return
    edges = sample(args.out)
    results = {}
    for mode, path in paths.items():
        states = graph(edges, mode)
        result = {"states": len(states), "moves": sum(map(len, states.values()))}
        for family in ("cube", "boolean"):
            out = args.out / f"{mode}-{family}"
            cmd = [sys.executable, ROOT / "ww", "trial", path, "--json", "--timeout", "300"]
            built = subprocess.check_output([*cmd, "--family", family, "-o", out], timeout=600)
            replay = subprocess.check_output([*cmd, "--replay", out], timeout=600)
            check(built == replay, "Replay changed the report")
            report = json.loads(replay)
            check(report["proof"] == "rattle" and report["alarm_family"] == family, "Unchecked trial")
            compare_graph(states, json.loads((out / "trial.json").read_bytes())["plant"])
            result[family] = verify_drive(states, report, family)
        results[mode] = result
        print(mode, json.dumps(result), flush=True)
    (args.out / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
