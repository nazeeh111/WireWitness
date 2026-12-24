#!/usr/bin/env python3
"""Price every subset of SERV's three optional taps at exactly four clocks."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import check

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

from wirewitness import access, proof
from wirewitness.common import Budget, Error, ProcessFailure, canonical, digest, parse_json
from wirewitness.engine import Project
from wirewitness.horizon import Horizon
from wirewitness.spec import load_project, require
from wirewitness.validation import ice40

SECONDS = 480
LABELS = "CAH"


def whole_bus(h):
    """Rediscover legal prefixes with competitors seeing even unused purchased signals."""
    p, t = h.plant, h.tail
    require(t and t.access and not p.independent, "Missing explicit control table or implementation")
    budget = Budget(SECONDS)
    mask = (1 << len(p.ports)) - 1
    goal = t.access.upper
    args = (p, mask, t.delay, t.fill, goal)
    pack = access._discover(*args, budget)
    lower = len(pack["prefixes"]) if pack else 1
    if lower < goal:
        pack = access._refine(*args, lower, budget) or pack
    require(pack and len(pack["prefixes"]) == goal, "Inconclusive full-bus lower bound")
    upper = {key: t.access.record[key] for key in ("invariant", "reduce")}
    rebuilt = Horizon(h.project, {**h.record, "access": {**pack, **upper}}, timeout=SECONDS)
    require(rebuilt.tail.access.all_menu, "Lower bound covers only the connected pins")
    return rebuilt


def scope_control(h):
    """Change one suffix edge legally while keeping the monitor's smaller bus unchanged."""
    p, t = h.plant, h.tail
    pins = access._pins(p, t)
    connected = sum(1 << j for j in pins)
    record = deepcopy(t.access.record)
    for pair in record["pairs"]:
        for side in pair:
            path = side[1] if "sticky" in record else side
            for i, old in enumerate(path):
                q, x, hit, nxt, _ = p.moves[old]
                for new, (a, y, event, b, _) in enumerate(p.moves):
                    if (a, event, b) == (q, hit, nxt) and x != y and not (x ^ y) & connected:
                        path[i] = new
                        return check_scope(p, t, record, pins, old, new)
    raise Error("No distinguishing control found")


def check_scope(p, t, record, pins, old, new):
    _, full, prefixes, pairs = access._shape(p, t, record, pins)
    require(not full, "Changed suffix was incorrectly certified for every purchased pin")

    def submit(bus):
        question = access._packing(p, t, prefixes, pairs, record.get("sticky"), bus, Budget(SECONDS))
        proof.check([question], [[0]], timeout=SECONDS)

    submit(pins)
    try:
        submit(range(len(p.ports)))
    except Error as exc:
        cause = exc.__cause__
        if isinstance(cause, ProcessFailure) and cause.code == 1 and cause.final == "":
            diff = p.moves[old][1] ^ p.moves[new][1]
            changed = [tap.label for j, tap in enumerate(p.w.all_taps) if diff >> j & 1]
            return {
                "edge": [old, new],
                "changed": changed,
                "connected": "accepted",
                "purchased": "rejected",
            }
        raise
    raise Error("Rattle accepted unequal purchased observations")


def independent(bundle):
    """Use the holdout's literal four-event queue on both exported wrappers."""
    with TemporaryDirectory() as temp:
        wd = Path(temp)
        for name in (check.DUT, "miter.sv", "sim.sv"):
            shutil.copyfile(HERE / name, wd / name)
        for name in ("monitor.sv", "attached.sv", "instrumented.sv"):
            shutil.copyfile(bundle / name, wd / name)
        base = [check.DUT, "monitor.sv"]
        direct, flat = [*base, "attached.sv"], ["-DFLAT", *base, "instrumented.sv"]
        sim = check.simulate(wd, direct, 2, 4)
        require(sim == check.simulate(wd, flat, 2, 4), "Different wrapper traces")
        return {
            "simulation": sim,
            "attached": check.prove(wd, direct, 2),
            "flat": check.prove(wd, flat, 2),
        }


def trial(folder, cfg, sources, price, checker):
    folder.mkdir()
    path, bundle = folder / "project.json", folder / "bundle"
    path.write_bytes(canonical({"format": "wirewitness.project/1", "config": cfg, "sources": sources}))
    (folder / "LICENSE").write_bytes((HERE / "LICENSE").read_bytes())
    project = Project(*load_project(path), seconds=SECONDS)
    h = Horizon(project, implement=4, lookback="finite", legal_data=True, timeout=SECONDS)
    if h.monitor:
        h = whole_bus(h)
    h.certify(timeout=SECONDS)
    h.validate(SECONDS)
    if h.monitor:
        h.mapping = ice40(h.hardware()["monitor.sv"], timeout=SECONDS)
    h.save(bundle)
    replay = Horizon.replay(Project(*load_project(path), seconds=SECONDS), bundle, timeout=SECONDS)
    require(h.trees.kernel_hash == replay.trees.kernel_hash == checker, "Checker changed")
    r = h.report()
    require(replay.report() == {**r, "mapping": None}, "Replay changed the result")
    require(r["proof"] == "rattle" and r["control"]["signals"] == sorted(cfg["observed"]), "Wrong bus")
    row = {
        "price": price,
        "binding": r["binding"]["project"],
        "bus": cfg["observed"],
        "questions": r["questions"],
        "moves": r["control"]["moves"],
        "earliest": r["earliest_in_budget"],
    }
    names = ["horizon.json", "closed.ww"]
    if h.monitor:
        m = r["monitor"]
        require(
            m["delay"] == 4 and m["data_states"] == m["legal_data"]["data_states_lower"],
            "Wrong implementation",
        )
        row.update(
            independent=independent(bundle),
            pins=[x["net"] for x in m["pins"]],
            legal=m["legal_data"],
            mapping=r["mapping"],
            eda=r["eda"],
            state_bits=m["state_bits"],
        )
        if len(m["pins"]) < len(cfg["observed"]):
            row["control"] = scope_control(replay)
        names += ["monitor.sv", "attached.sv", "instrumented.sv"]
    else:
        require(
            len(r["bands"]) == 1
            and r["bands"][0]["end"] is None
            and r["bands"][0]["cost"] is None
            and r["witnesses"][0]["loop"] is not None,
            "Missing perpetual ambiguity",
        )
        names += ["pair-1.vcd"]
        row["loop"] = r["witnesses"][0]["loop"]
    row["sha256"] = {name: digest((bundle / name).read_bytes()) for name in names}
    return row


def offers(cfg):
    require(
        [a["signals"] for a in cfg["candidates"]]
        == [["o_wb_ibus_cyc"], ["i_wb_ibus_ack"], ["i_ibus_adr[1]"]],
        "Expected cycle, acknowledge and halfword actions in that order",
    )
    for mask in range(8):
        chosen = [i for i in range(3) if mask >> i & 1]
        name = "".join(LABELS[i] for i in chosen) or "none"
        actions = [cfg["candidates"][i] for i in chosen]
        taps = cfg["observed"] + [signal for a in actions for signal in a["signals"]]
        project = {**cfg, "observed": taps, "candidates": [], "budget": 0}
        yield name, project, sum(a["cost"] for a in actions)


def audit(rows, cfg):
    require(
        len(rows) == 8 and sum(r["questions"] for r in rows.values()) == 297,
        "Incomplete SERV frontier or different native question count",
    )
    points = {}
    for name, project, price in offers(cfg):
        row = rows[name]
        require(
            row["binding"] == digest(canonical(project))
            and row["price"] == price
            and row["bus"] == project["observed"]
            and row["earliest"] == (None if "C" not in name else int(name != "CAH")),
            f"Different purchase at {name}",
        )
        if row["earliest"] is None:
            require("legal" not in row and row["loop"] >= 0, "Missing lasso")
            continue
        require("legal" in row and row["earliest"] <= 4, "Missing implementation")
        bound = row["legal"]
        states = bound["data_states_lower"]
        bits = (states - 1).bit_length()
        require(
            bound["all_menu"] is True
            and states == bound["data_states_upper"] == (16 if name == "CAH" else 24)
            and row["state_bits"] == bits + 4
            and row["independent"]["simulation"]["edges"] == 1251
            and bound["data_bits_lower"] == bound["data_bits_upper"] == bits
            and bound["pairs"] == states * (states - 1) // 2
            and set(row["pins"]) <= set(row["bus"])
            and row["eda"]["dut_preservation"]["dut_output_bits"] == 66
            and row["independent"]["attached"] == row["independent"]["flat"] == "proved",
            f"Incomplete support for {name}",
        )
        unused = set(row["bus"]) - set(row["pins"])
        if unused:
            negative = row["control"]
            require(
                set(negative["changed"]) == unused
                and negative["connected"] == "accepted"
                and negative["purchased"] == "rejected",
                "Missing scope control",
            )
        points[name] = (price, states)
    return {
        name: (cost, states)
        for name, (cost, states) in points.items()
        if not any(c <= cost and s <= states and (c, s) != (cost, states) for c, s in points.values())
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Build and replay all eight in a new directory")
    parser.add_argument("--bits", type=int, help="Restrict the frontier to this many data bits")
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Require the same receipts as menu.json, except checker identity",
    )
    args = parser.parse_args()
    if args.bits is not None and args.bits < 0:
        parser.error("--bits must be nonnegative")
    if args.compare and not args.out:
        parser.error("--compare needs --out")
    cfg, sources = load_project(HERE / "stray.json")
    inputs = {
        name: digest((HERE / name).read_bytes())
        for name in ("stray.json", check.DUT, "miter.sv", "sim.sv")
    }
    reference = HERE / "menu.json"
    if args.out:
        kernel = proof.executable()
        require(kernel, "Build the native Rattle kernel first")
        checker = digest(kernel.read_bytes())
        args.out.mkdir(parents=True)
        rows = {}
        for name, project, price in offers(cfg):
            print(f"Checking {name}", file=sys.stderr, flush=True)
            rows[name] = trial(args.out / name, project, sources, price, checker)
        data = {"inputs": inputs, "kernel": checker, "rows": rows}
        (args.out / "menu.json").write_text(json.dumps(data, indent=2) + "\n")
        if args.compare:
            saved = parse_json(reference.read_text())
            require(
                canonical({**saved, "kernel": checker}) == canonical(data),
                "Different receipts, inspect the new menu.json",
            )
    else:
        print("Recorded results only. Use --out to run the native and RTL checks.")
        data = parse_json(reference.read_text())
        require(data["inputs"] == inputs, "SERV inputs differ from menu.json")
    frontier = audit(data["rows"], cfg)
    if args.out:
        total = sum(r["questions"] for r in data["rows"].values())
        print(f"Replayed {total} native questions across eight purchases.")
        if args.compare:
            print("Receipts match with the checker digest excluded.")
    options = [
        f"{name} costs {cost} and needs {states} states ({(states - 1).bit_length()} data bits)"
        for name, (cost, states) in frontier.items()
        if args.bits is None or (states - 1).bit_length() <= args.bits
    ]
    print("\n".join(options) or "No purchase fits this data budget.")


if __name__ == "__main__":
    try:
        main()
    except (Error, OSError, KeyError, ValueError, TypeError) as exc:
        sys.exit(f"SERV menu failed. {exc}")
