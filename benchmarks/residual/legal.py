#!/usr/bin/env python3
"""Compare total and legal monitor memory on a fixed bus, delay and warm-up."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from time import monotonic_ns

ROOT = Path(__file__).resolve().parents[2]
BASE = {"axil_d1": 1, "axil_d4": 4, "filter_rise": 0}
SUBJECTS = ("monitor.sv", "reference.sv", "relation.sv", "closed.ww", "horizon.json")


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def read(path):
    return json.loads(path.read_bytes())


def measure(args):
    start = monotonic_ns()
    job = subprocess.run(
        [sys.executable, "-B", ROOT / "ww", "horizon", *args, "--timeout", "240", "--json"],
        capture_output=True,
        text=True,
        timeout=1600,
        check=False,
    )
    if job.returncode == 3 and job.stderr.startswith("Limit reached"):
        return {"limit": job.stderr.strip()}, monotonic_ns() - start
    require(job.returncode == 0, f"{args}\n{job.stderr[-4096:]}")
    return json.loads(job.stdout), monotonic_ns() - start


def enumerate_product(model, monitor):
    """Exercise every legal move to closure against an event queue.

    All reachable control states are possible when data memory clears.
    A path may end at a terminal control state.
    """
    plant, mem, legal = model["plant"], model["memory"], model["access"]
    delay = monitor["delay"]
    warm = delay + monitor.get("previous_samples", 0)
    menu = model["menu"]["signals"]
    pins = [menu.index(x["net"]) for x in monitor["pins"]]
    reduce = legal["reduce"]
    reps = sorted(set(reduce))
    encode = [reps.index(r) for r in reduce]
    edges = [[] for _ in plant["domain"]["rows"]]
    for s, word, event, dest, _ in plant["moves"]:
        key = tuple(word >> k & 1 for k in pins)
        edges[s].append((key, event, dest))

    def step(code, word):
        ref = mem["roots"][code]
        while ref >= 0:
            pos, lo, hi = mem["step"][ref]
            ref = (lo, hi)[word[pos]]
        return divmod(~ref, 2)

    pending = [(s, mem["initial"], encode[mem["initial"]], ()) for s in range(len(edges))]
    seen = set(pending)
    transitions = 0
    while pending:
        state, old, new, past = pending.pop()
        require(new == encode[old], "A representative transition left the relation")
        for word, event, target in edges[state]:
            old_next, old_hit = step(old, word)
            rep_next, hit = step(reps[new], word)
            require(old_hit == hit, "Representative changes the raw answer")
            answers = (*past, event)
            if len(past) == warm:
                require(hit == answers[-1 - delay], "Legal event disagrees with the delayed output")
            item = (target, old_next, encode[rep_next], answers[-warm:] if warm else ())
            transitions += 1
            if item not in seen:
                require(len(seen) < 200000, "Reference traversal limit")
                seen.add(item)
                pending.append(item)
    return {"tuples": len(seen), "moves": transitions, "live": len({r[1] for r in seen})}


def profile(out, name, delay, project):
    summaries = {}
    previous = None
    for method in ("total", "legal"):
        path = out / (name + "-" + method)
        goal = (
            ["--lookback", "finite", "--min-data"]
            if not previous
            else ["--from-horizon", previous, "--legal-data"]
        )
        r, elapsed = measure([project, "--implement", str(delay), *goal, "--synth", "-o", path])
        if "limit" in r:
            summaries[method] = r
            break
        replay, again = measure([project, "--replay", path])
        require(
            r == read(path / "report.json") and replay == {**r, "mapping": None}, "Different replay"
        )
        require(
            r["proof"] == "rattle"
            and r["eda"]["state_relation"]
            == ("all_binary_transitions" if method == "total" else "all_representative_transitions"),
            "Missing required checks",
        )
        m = r["monitor"]
        record = read(path / "horizon.json")
        row = summaries[method] = {
            "monitor": m,
            "mapping": r["mapping"],
            "eda": r["eda"],
            "questions": r["questions"],
            "build_ns": elapsed,
            "replay_ns": again,
            "sha256": {k: hashlib.sha256((path / k).read_bytes()).hexdigest() for k in SUBJECTS},
        }
        if previous is not None:
            require(
                read(previous / "horizon.json") == {k: v for k, v in record.items() if k != "access"},
                "Different total detector or control table",
            )
            a, b = [(d / "closed.ww").read_bytes().splitlines()[1:] for d in (previous, path)]
            require(a == b[:-3], "Expected three new Rattle questions and an identical proof prefix")
            row["product"] = enumerate_product(record, m)
        previous = path
        print(name, method, m["data_states"], "states,", m["data_bits"], "bits", flush=True)
    return summaries


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--sweep", action="store_true", help="also try AXI delays 2 through 8 and report limits"
    )
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    ctl = read(ROOT / "benchmarks/horizon/protocol.json")["cases"]["bypass"]
    source = ROOT / ctl["file"]
    filter_cfg = out / "filter.wwproj"
    filter_cfg.write_text(
        json.dumps(
            {
                "format": "wirewitness.project/1",
                "config": ctl["project"],
                "sources": {source.name: source.read_text()},
            }
        )
    )
    cases = dict(BASE)
    if args.sweep:
        cases.update({f"axil_d{d}": d for d in range(2, 9)})
    result = {}
    for name, delay in cases.items():
        project = filter_cfg if name == "filter_rise" else ROOT / "integration/axil_write/payload.json"
        result[name] = profile(out, name, delay, project)
        (out / "results.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
        if name in BASE:
            wanted = {"axil_d1": 2, "axil_d4": 6, "filter_rise": 4}[name]
            current = result[name].get("legal", {})
            require("monitor" in current, f"{name} reached a limit")
            bounds = current["monitor"]["legal_data"]
            require(
                bounds["all_menu"]
                and bounds["data_states_lower"] == bounds["data_states_upper"] == wanted,
                f"{name} optimum changed",
            )


if __name__ == "__main__":
    main()
