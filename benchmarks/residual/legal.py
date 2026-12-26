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


def projection(directory):
    """Count leaves in each submitted three-token split tree."""
    record = read(directory / "proof.json")
    require(
        read(directory / "horizon.json")["memory"].get("identity") == "paired",
        "Expected the paired tape traversal",
    )

    def summary(j):
        q = record["questions"][j]
        tokens = len(record["trees"][j])
        require(tokens % 3 == 1, "Invalid split tree")
        return {k: q[k] for k in ("label", "free", "gates")} | {"leaves": (tokens + 2) // 3}

    return {"identity": summary(-5), "invariant": summary(-2)}


def evidence(directory=None, sweep=False):
    """Audit historical hashes. A new run must preserve the actual proof subjects."""
    data = read(Path(__file__).with_name("legal-results.json"))
    quote = data["quote"]
    family = read(ROOT / "docs/evidence/axi-spacing.json")
    subject = quote["inputs"]
    require(
        family["inputs"] == subject
        and family["kernels"] == ["new", "proved"]
        and not family["axioms"]
        and not family["extensions"]
        and len(family["statements"]) == 63
        and family["declarations"] == 222
        and quote["statements"].items() <= family["statements"].items(),
        "Changed four-clock or all-delay quotation",
    )
    for path, ref in family["imports"].items():
        require(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == ref, f"Changed {path}")
    require(
        quote["kernels"] == ["new", "proved"]
        and not quote["extensions"]
        and not quote["axioms"]
        and len(quote["statements"]) == 45
        and quote["declarations"] == 188,
        "Incomplete four-clock quotation",
    )
    for path, ref in quote["imports"].items():
        require(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == ref, f"Changed {path}")
    profiles = data["profiles"]
    recovered = read(Path(__file__).with_name("projection.json"))
    require(
        recovered["tools"] == data["tools"]
        and set(recovered["profiles"]) == {"axil_d6", "axil_d7", "axil_d8"},
        "Changed projection toolchain or workloads",
    )
    for name, row in recovered["profiles"].items():
        m = row["legal"]["monitor"]
        states = {"axil_d6": 13, "axil_d7": 19, "axil_d8": 28}[name]
        require(
            "100,000-node" in profiles[name]["total"]["limit"]
            and row["identity"]["free"] == 8
            and row["identity"]["leaves"] == 48
            and m["legal_data"]["all_menu"]
            and m["legal_data"]["data_states_lower"] == m["data_states"] == states
            and row["legal"]["product"]["live"] == states,
            f"Missing original limit or recovered optimum on {name}",
        )
    profiles.update(recovered["profiles"])
    d4 = profiles["axil_d4"]["legal"]
    for name in ("monitor.sv", "closed.ww", "horizon.json"):
        require(d4["sha256"][name] == subject[name], f"Different proof subject {name}")
    # This experiment used the v0.4.0 checker. A fresh build can change
    # that binary while still replaying the identical evidence below.
    producer = ROOT / "docs/evidence/rattle-0.4.0.json"
    require(
        hashlib.sha256(producer.read_bytes()).hexdigest()
        == "08ef67901d27c54db23673131733bcd1ae7d90d3622428858268d153852ac0c7"
        and data["tools"]["checker_sha256"] == read(producer)["steps"][-1]["sha256"],
        "Changed historical checker",
    )
    source = ROOT / "integration/axil_write"
    traces = read(source / "six.json")
    for name, ref in traces["sha256"].items():
        require(ref == data["pdr"]["observer4"]["sha256"][name], f"Different simulated source {name}")
    require(
        {x["response"] for x in traces["traces"]} == {"0000", "1000", "0100", "0010", "0001", "1001"},
        "Changed diagnostic traces",
    )
    for name in ("observer1", "observer4"):
        measured = data["pdr"][name]
        require(
            measured["pdr"]
            == dict.fromkeys(("attached", "flattened", "independent_clear", "mapped"), "proved"),
            "Incomplete PDR",
        )
        for file in ("axil_reg_if_wr.v", "observer_tb.sv", "observer_miter.sv"):
            require(
                hashlib.sha256((source / file).read_bytes()).hexdigest() == measured["sha256"][file],
                f"Changed AXI-Lite input {file}",
            )
    if directory:
        fresh = read(directory / "results.json")

        def stable(profile):
            return {k: v for k, v in profile.items() if k not in ("build_ns", "replay_ns")}

        require(
            set(fresh) == set(profiles) or (not sweep and set(fresh) == set(BASE)),
            "Missing expected delay or extra workload",
        )
        for name in fresh:
            if name in recovered["profiles"]:
                for field, summary in projection(directory / (name + "-legal")).items():
                    require(summary == profiles[name][field], f"Different {field} on {name}")
            for implementation in ("total", "legal"):
                require(
                    stable(fresh[name][implementation]) == stable(profiles[name][implementation]),
                    f"Different proof or implementation on {name} {implementation}",
                )
        current = read(directory / "axi.json")
        # The manifest covers the renderer and historical kernel identity.
        # Compare every other binding, including the concrete source and each proof.
        for item in (current, family):
            item["inputs"].pop("manifest")
            item.pop("antt")
            item.pop("antt-core")
        require(current == family, "Different all-delay proof")
        for name, record in data["pdr"].items():
            require(
                read(directory / name / "results.json") == record,
                f"Different {name} controller results",
            )
    print("Checked the legal state counts, AXI controller, and quoted hardware subjects.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    goal = ap.add_mutually_exclusive_group(required=True)
    goal.add_argument("--out", type=Path)
    goal.add_argument("--compare", type=Path, help="compare a completed access-study and access-proof")
    goal.add_argument("--audit", action="store_true", help="audit the checked-in results")
    ap.add_argument(
        "--sweep", action="store_true", help="also try AXI delays 2 through 8 and report limits"
    )
    args = ap.parse_args()
    if args.compare or args.audit:
        return evidence(args.compare, args.sweep)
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
