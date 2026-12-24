#!/usr/bin/env python3
"""Audit committed SERV receipts or compare a fresh run. No EDA dependencies."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from check import validate
from run import HERE, PROJECTS, hash_file, require, trials


def inputs(compiler, hardware):
    require(
        set(compiler["inputs"])
        == {"serv_aligner.v", "LICENSE", "README.md", *(p + ".json" for p in PROJECTS)},
        "Changed SERV input set",
    )
    require(
        set(hardware["inputs"]) == {"serv_aligner.v", "cells_sim.v", "sim.sv", "miter.sv", "cuts.sv"},
        "Changed hardware fixture list",
    )
    for table in (compiler["inputs"], hardware["inputs"]):
        for name, expected in table.items():
            if name != "cells_sim.v":
                require(hash_file(HERE / name) == expected, f"Different input {name}")
    require(hardware["protocol_pdr"] == "proved", "Missing controller proof")


def stable(row):
    return {k: v for k, v in row.items() if k not in {"compile_ns", "replay_ns", "checker", "routes"}}


def observed_bounds(rows):
    """Two follow-ups change only the lower witnesses and their reports."""
    data = json.loads((HERE / "observed.json").read_bytes())
    require(set(data) == {"advance-legal", "stray-legal"}, "Changed follow-up set")
    result = {}
    for key, lower, states, cut, paths, flag, scope in (
        ("advance-legal", 8, 16, 6, 16, True, True),
        ("stray-legal", 16, 24, 5, 40, False, False),
    ):
        change, old = data[key], rows[key]
        summary = change["legal_data"]
        require(
            old["monitor"]["data_states"] == states
            and old["monitor"]["legal_data"]["data_states_lower"] == lower
            and old["monitor"]["legal_data"]["all_menu"] is True
            and summary["sticky"] is flag
            and summary["all_menu"] is scope
            and summary
            == {
                "data_states_lower": states,
                "data_states_upper": states,
                "data_bits_lower": (states - 1).bit_length(),
                "data_bits_upper": (states - 1).bit_length(),
                "cut": cut,
                "pairs": states * (states - 1) // 2,
                "sticky": flag,
                "prefix_paths": paths,
                "all_menu": scope,
            }
            and set(change["sha256"]) == {"horizon.json", "closed.ww"}
            and all(
                len(v) == 64 and set(v) <= set("0123456789abcdef") for v in change["sha256"].values()
            ),
            f"Changed observed-prefix result at {key}",
        )
        result[key] = {
            **stable(old),
            "monitor": {**old["monitor"], "legal_data": summary},
            "sha256": {**old["sha256"], **change["sha256"]},
        }
    return result


def validate_hardware(row, result, delay, index):
    require(row["eda"]["dut_preservation"]["dut_output_bits"] == 66, "Missing output checks")
    sims = result["simulation"]
    require(
        set(sims) == {"attached", "flat", "restart"} and sims["attached"] == sims["flat"],
        "Missing simulation",
    )
    require(
        all(
            s["edges"] == 1239 + 3 * delay
            and s["alarms"] >= 300
            and s["cancelled"]
            and s["wraps"]
            and s["strays"]
            for s in sims.values()
        ),
        "Bad coverage",
    )
    require(
        set(result["faults"]) == {"aliased_tap", "address"}
        and all(p["edge"] > 0 for p in result["faults"].values()),
        "Missing mutation",
    )
    if delay == 4:
        validate(result["cuts"], index)
        require(
            result["pdr"] == dict.fromkeys(sims, "proved")
            and all(p["pdr_frame"] > 0 for p in result["faults"].values()),
            "Missing PDR result",
        )
    else:
        require(result["mapped"] == sims["restart"], "Changed netlist simulation")
        routes = result["routes"]
        require(
            [r["seed"] for r in routes] == [1, 7, 29]
            and all(
                r["cells"] > 0
                and r["ram"] == row["mapping"]["ram"]
                and math.isfinite(r["mhz"])
                and r["mhz"] > 0
                for r in routes
            ),
            "Changed placement",
        )


def verify(compiler, hw, baseline=None):
    inputs(compiler, hw)
    cases = compiler["trials"]
    names = {key for key, *_ in trials()}
    require(set(cases) == names or (baseline and set(cases) == {"stray-ram"}), "Incomplete trial set")
    if baseline is None:
        require(
            {k for k, r in cases.items() if r["status"] == "limit"} == {"stray-ram", "advance-block3"},
            "Original limits changed",
        )
        require(
            sum(r.get("questions", 0) for r in cases.values()) == 493,
            "Changed original obligation count",
        )
    followups = observed_bounds(baseline["compiler"]["trials"] if baseline else cases)
    seen = set()
    for key, project, d, _ in trials():
        if key not in cases:
            continue
        row = cases[key]
        initial = baseline["compiler"]["trials"][key] if baseline else None
        if row["status"] == "limit":
            require(
                row["exit"] == 3
                and key in ("stray-ram", "advance-block3")
                and row["reason"].startswith("Limit reached"),
                f"Unexpected limit on {key}",
            )
            continue
        require(
            row["status"] == "replayed" and row["exit"] == 0 and row["questions"] > 0,
            f"No replay on {key}",
        )
        project_text = (
            json.dumps(
                json.loads((HERE / (project + ".json")).read_bytes()),
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
        )
        require(
            row["binding"]["project"] == hashlib.sha256(project_text.encode()).hexdigest()
            and row["binding"]["sources"] == {"serv_aligner.v": compiler["inputs"]["serv_aligner.v"]},
            f"Changed source at {key}",
        )
        expected = (3, 1) if project == "stray" else (2, 0)
        require(
            [(b["start"], b["end"], b["cost"], b["minimum_history"]) for b in row["bands"]]
            == [(0, 0, expected[0], 0), (1, None, expected[1], 0)],
            f"Changed price or history on {key}",
        )
        if initial and initial["status"] == "replayed":
            require(
                stable(row) in (stable(initial), followups.get(key)),
                f"Changed proof or implementation at {key}",
            )
        if d is None:
            continue
        required = ["i_ibus_adr[2]", "o_wb_ibus_adr[2]"]
        if project == "stray":
            required.append("o_wb_ibus_cyc")
        require(
            row["monitor"]["delay"] == d
            and [pin["net"] for pin in row["monitor"]["pins"]] == required,
            f"Changed time or pin assignment at {key}",
        )
        seen.add(key)
        current = hw["profiles"][key]
        validate_hardware(row, current, d, PROJECTS.index(project))
        if initial and initial["status"] == "replayed":
            reference = baseline["hardware"]["profiles"][key]
            require(
                stable(current) == stable(reference),
                f"Different proof, implementation or validation at {key}",
            )
            require(
                [v["cells"] for v in current.get("routes", [])]
                == [v["cells"] for v in reference.get("routes", [])],
                f"Changed area on {key}",
            )
    require(seen == set(hw["profiles"]), "Unexpected hardware profiles")


def load(file):
    return json.loads(file.read_bytes())


def check_code(first):
    """Check the recorded second trial separately from the frozen limits."""
    record = load(HERE / "coded.json")
    verify(record["compiler"], record["hardware"], first)
    run = record["compiler"]["trials"]["stray-ram"]
    ch = record["channel"]
    result = record["mapping"]
    require(
        run["checker"] == record["tools"]["checker_sha256"]
        and run["questions"] == 49
        and ch["raw"] == [0, 1, 2]
        and ch["width"] == 2
        and ch["hidden"] is None
        and ch["clique"] == [0, 1, 4]
        and ch["encoder"] == [[x, 2 if x & 4 else (x ^ x >> 1) & 1] for x in range(8)]
        and ch["decoder"]
        == [[m, y, int(m < 2 and (m ^ y ^ y >> 1) & 1)] for m in range(3) for y in range(8)]
        and run["monitor"]["pending_code"]
        == {"bits": 2, "raw_bits": 3, "messages": 3, "clique": [0, 1, 4]}
        and [q["free"] for q in record["checks"]] == [0, 3, 1, 6]
        and result["monitor_sha256"] == run["sha256"]["monitor.sv"]
        and result["detected_faults"] == ["RADDR", "WDATA"]
        and result["after_sampled_clear"] == "inductive"
        and result["slots"] == 64
        and record["checker"] == hash_file(HERE.parents[1] / "benchmarks/residual/mapped_ring.py"),
        "Changed coded SERV evidence",
    )
    return record


def current_bounds(compiler, original):
    if set(compiler["trials"]) != {"stray-ram"}:
        for key, updated in observed_bounds(original["compiler"]["trials"]).items():
            require(stable(compiler["trials"][key]) == updated, f"Missing improved bound on {key}")


def check_repeat(original, coded):
    repeat = load(HERE / "linux.json")
    compiler, hw = repeat["compiler"], repeat["hardware"]
    verify(compiler, hw, original)
    current_bounds(compiler, original)
    trials = compiler["trials"]
    require(
        set(trials) == set(original["compiler"]["trials"])
        and {k for k, v in trials.items() if v["status"] == "limit"} == {"advance-block3"}
        and sum(r.get("questions", 0) for r in trials.values()) == 542
        and all(
            r["checker"] == repeat["tools"]["checker_sha256"]
            for r in trials.values()
            if r["status"] == "replayed"
        )
        and stable(trials["stray-ram"]) == stable(coded["compiler"]["trials"]["stray-ram"])
        and stable(hw["profiles"]["stray-ram"]) == stable(coded["hardware"]["profiles"]["stray-ram"]),
        "Changed SERV replication or remaining limit",
    )


def compare_code(folder, saved, compiler, hardware):
    key = "stray-ram"
    subject = folder / key
    run = compiler["trials"][key]
    old = saved["compiler"]["trials"][key]
    fresh = hardware["profiles"][key]
    arch = saved["hardware"]["profiles"][key]
    claims = load(subject / "proof.json")["questions"][-4:]
    require(
        stable(run) == stable(old)
        and all(hash_file(subject / f) == d for f, d in old["sha256"].items())
        and load(subject / "horizon.json")["ram"]["channel"] == saved["channel"]
        and [{k: q[k] for k in ("label", "sha256", "free", "gates")} for q in claims]
        == saved["checks"]
        and stable(fresh) == stable(arch)
        and [r["cells"] for r in fresh["routes"]] == [r["cells"] for r in arch["routes"]]
        and load(folder / "stray-map.json") == [saved["mapping"]],
        "Changed native certificate, circuit or mapped result",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="a complete rerun or a --stray-only follow-up")
    parser.add_argument(
        "--current", action="store_true", help="also require the new coded result and map"
    )
    args = parser.parse_args()
    if args.current and not args.compare:
        parser.error("--current requires --compare")
    first = json.loads((HERE / "results.json").read_bytes())
    verify(first["compiler"], first["hardware"])
    coded = check_code(first)
    check_repeat(first, coded)
    if args.compare:
        compiler = load(args.compare / "results.json")
        hardware = load(args.compare / "hardware.json")
        verify(compiler, hardware, first)
        if args.current:
            compare_code(args.compare, coded, compiler, hardware)
            current_bounds(compiler, first)
    print("SERV inputs, price bands, simulated state distinctions and hardware outcomes agree.")
