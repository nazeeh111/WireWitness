#!/usr/bin/env python3
"""Replay a projected AXI-Lite observer and real captures from the checkout root."""
# SPDX-License-Identifier: Apache-2.0

import argparse
import json
import sys
from collections import defaultdict
from itertools import islice
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parents[2]
AXI = ROOT / "integration/axil_write"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(AXI))
import reference

from wirewitness.capture import options
from wirewitness.common import canonical, digest, execute, tool
from wirewitness.engine import Project, read_files
from wirewitness.proof import frame
from wirewitness.scan import Scan
from wirewitness.spec import load_project, require

TIME = 600
BUS = {"s_axil_awaddr": 32, "s_axil_awprot": 3, "s_axil_wdata": 32, "s_axil_wstrb": 4}
CONTROL = ("s_axil_awvalid", "s_axil_wvalid", "s_axil_bready", "reg_wr_wait", "reg_wr_ack")
PINS = ("reg_wr_en", "s_axil_awready", "s_axil_wready")
LETTERS = (
    "s_axil_wready",
    "reg_wr_en",
    "s_axil_bvalid",
    "s_axil_awvalid",
    "s_axil_wvalid",
    "s_axil_bready",
    "s_axil_awready",
)
STATES = (
    "s_axil_awvalid_reg",
    "s_axil_wvalid_reg",
    "s_axil_bvalid",
    "reg_wr_en",
    "timeout_count_reg[1]",
    "timeout_count_reg[0]",
)
BENCH = Path(__file__).with_name("wide_axi_tb.sv").resolve()


def traffic():
    """Two writes per block, varying skew, backpressure, wait, ack and timeout."""
    rng = Random(1729)

    def payload(i):
        return rng.getrandbits(32) << 39 | (i % 8) << 36 | rng.getrandbits(32) << 4 | (i % 16)

    for i in range(16):
        first, second, idle = (payload(2 * i + j) for j in range(3))
        for u in ((3,), (1, 2), (2, 1))[i % 3]:
            yield u, first
        # Offer both halves of the next transfer while the first still owns the slots.
        for u in ((11, 19), (3, 3, 3, 3), (19,), (3, 19))[i % 4]:
            yield u, second
        yield 3 if i % 2 == 0 else 7, second
        if i % 2 == 0:
            yield 0, idle
            yield 4, idle
        yield 16, idle
        yield 4, idle
    # A fresh two-channel accept at the penultimate edge. Removing one
    # control reading from the last edge should leave two possible answers.
    for i, u in enumerate((3, 16, 3, 0)):
        yield u, payload(i) | (1 << 35)


def simulate(out, name, timer, drives, capture=False):
    folder = out / name
    folder.mkdir()
    text = f"{timer} {len(drives)}\n" + "".join(f"{u:x} {p:x}\n" for u, p in drives)
    (folder / "drives.txt").write_text(text)
    cmd = [tool("vvp"), out / "sim"] + (["+capture"] if capture else [])
    log = execute(cmd, cwd=folder, timeout=TIME, log=folder / "icarus.log")
    rows = []
    for line in log.splitlines():
        if line.startswith("ROW "):
            _, index, state, u, payload, bus, event, status = line.split()
            require(int(index) == len(rows), "Dropped simulation sample")
            rows.append(
                (
                    int(state, 16),
                    int(u, 16),
                    int(payload, 16),
                    int(bus, 16),
                    int(event),
                    int(status, 2),
                )
            )
    require(
        [r[1:3] for r in rows] == drives and f"PASS {len(rows)}" in log.splitlines(),
        "Incomplete stimulus replay",
    )
    return rows


def coverage(rows):
    aw, data = [], []
    for i, (state, u, word, pins, event, status) in enumerate(rows):
        if u & pins & 1:
            aw.append(word >> 36)
        if u & pins & 2:
            data.append(word & ((1 << 36) - 1))
        # Offers must remain asserted with the same payload until accepted.
        for bit, mask in ((1, ((1 << 35) - 1) << 36), (2, (1 << 36) - 1)):
            if u & bit and not pins & bit:
                require(
                    i + 1 < len(rows) and rows[i + 1][1] & bit and not (rows[i + 1][2] ^ word) & mask,
                    "Unstable offer",
                )
    require(len(aw) == len(data) == 34, "Missing write acceptance")
    require(
        len({p & 7 for p in aw}) == 8 and len({p & 15 for p in data}) == 16, "Missing sideband cases"
    )
    changed = 0
    for a, d in zip(aw, data, strict=True):
        changed |= ((a ^ aw[0]) << 36) | (d ^ data[0])
    require(changed == (1 << 71) - 1, "Not all payload bits varied on accepted transfers")
    return {
        "samples": len(rows),
        "address_accepts": len(aw),
        "data_accepts": len(data),
        "payload_bits_varied": changed.bit_count(),
        "address_only": sum((r[1] & r[3] & 3) == 1 for r in rows),
        "data_only": sum((r[1] & r[3] & 3) == 2 for r in rows),
        "both": sum((r[1] & r[3] & 3) == 3 for r in rows),
        "distinct_payload_words": len({r[2] for r in rows}),
        "states_seen": len({row[0] for row in rows}),
        "strobe_patterns": len({p & 15 for p in data}),
        "protection_patterns": len({p & 7 for p in aw}),
        "events": sum(row[4] for row in rows),
        "alarms": sum(row[5] >> 1 & 1 for row in rows),
        "timeouts": sum(1 for s, u, *_ in rows if s & 4 and s & 3 == 0 and not u & 16),
    }


def oracle(rows, missing):
    """Independent control scan propagating possible readings for all path prefixes.

    Each bit in a state's two integers records whether some matching history
    reached that state with a zero or a one at the indexed position. Neither
    the exported transition table nor WireWitness transfer logic is used.
    """
    moves, _ = reference.paths()
    outgoing = defaultdict(set)
    for s, _, pins, event, dest in moves:
        outgoing[s].add((pins, event, dest))
    target = len(rows) - 2

    def walk(tag=None):
        current = {q: (0, 0) for q in reference.RESET}
        width = 1 if tag is None else 7
        for t, (_, _, _, bus, *_) in enumerate(rows):
            mask = reference.FREE | reference.WR | reference.EN
            if missing and t == target + 1:
                mask &= ~reference.EN
            letter = (bus & 1) << 6 | (bus >> 1 & 1) | (bus >> 3 & 1) << 1
            following = {}
            zeros = ones = 0
            for state, (a, b) in current.items():
                for pins, event, dest in outgoing[state]:
                    if (pins ^ letter) & mask or (tag is not None and t == target and tag != event):
                        continue
                    bits = event if tag is None else pins
                    lo, hi = following.get(dest, (0, 0))
                    lo |= a | (((1 << width) - 1) ^ bits) << (t * width)
                    hi |= b | bits << (t * width)
                    following[dest] = lo, hi
                    zeros |= lo
                    ones |= hi
            require(following, "No matching reference trajectory")
            current = following
            yield zeros, ones

    timeline = list(walk())
    online = bytearray()
    ends = []
    for t, (z, o) in enumerate(timeline):
        online.append((z >> t & 1) | (o >> t & 1) << 1)
        ends.append(
            tuple(
                max([t] + [k + 1 for k in range(t, len(rows)) if timeline[k][bit] >> t & 1])
                for bit in range(2)
            )
        )
    # At the last ambiguous prefix, retain all seven possible pin readings
    # in each event class. A disjoint pair is decisive in both directions.
    end = min(ends[target])
    clear0, clear1 = list(islice(walk(0), end))[-1]
    bad0, bad1 = list(islice(walk(1), end))[-1]
    common = (clear0 & bad0) | (clear1 & bad1)
    readings = {(LETTERS[k % 7], k // 7, bad1 >> k & 1) for k in range(7 * end) if not common >> k & 1}
    return online, ends, readings


def restore(scan, label, out, truth, registers, partial):
    """Decode both witness paths by HDL bit name, then simulate their actual inputs."""
    states = {
        i: sum((word >> registers.index(name) & 1) << (5 - j) for j, name in enumerate(STATES))
        for i, word in enumerate(scan.plant.states)
    }
    inp = {name.removeprefix("in:0:"): i for i, name in enumerate(scan.plant.inputs)}
    tap = {name: i for i, name in enumerate(scan.signals)}

    def payload(word, indices):
        value = 0
        for net, width in BUS.items():
            value = value << width | sum(
                (word >> indices[f"{net}[{j}]"] & 1) << j for j in range(width)
            )
        return value

    detail = scan.record["detail"]
    for side in ("clear", "failure"):
        drives = []
        expected = []
        for t in range(detail["end"]):
            s, word, event, d, stimulus = scan.witness_move(side, t)
            control = sum((stimulus >> inp[net] & 1) << j for j, net in enumerate(CONTROL))
            pins = sum((word >> tap[name] & 1) << j for j, name in enumerate(LETTERS))
            require(
                reference.step(states[s], control)[2:] == (pins, event, states[d]),
                "Reconstructed control step disagrees with occupancy model",
            )
            real = payload(stimulus, inp)
            known, measured = scan.sweep.patterns[t]
            require(word & known == measured, "Witness contradicts a measured pin")
            want = truth[t][2]
            if partial and t == len(truth) - 1:
                want &= ~(1 << 35)
            require(real == payload(word, tap) == want, "Wrong recovered payload or input bit order")
            drives.append((control, real))
            expected.append((states[s], event))
        rows = simulate(out, label + "-" + side, expected[0][0], drives)
        require(
            [(r[0], r[4]) for r in rows] == expected, "Witness control path differs in original RTL"
        )
        require(rows[scan.focus][4] == int(side == "failure"), "Missing event opposition")
    return {
        "replayed_steps": 2 * detail["end"],
        "known_payload_bits_replayed": 2 * (71 * detail["end"] - int(partial)),
    }


def analyze(name, project, bundle, out, rows, report, native):
    missing = name.startswith("masked")
    partial = name == "masked-partial"
    full = not name.endswith("-controls")
    scope = "wide_axi_tb."
    mapping = {k: scope + k for k in (*PINS, *(BUS if full else []))}
    if missing:
        mapping["reg_wr_en"] = scope + "missing_en"
    if partial:
        mapping["s_axil_wdata"] = scope + "partial_data"
    settings = options(project.spec, scope[:-1], skip=1, mapping=mapping, reset=scope + "rst")
    data = (out / "original/capture.vcd").read_bytes()
    target = len(rows) - 2
    opts = {"anchor": "reset", "target": target, "timeout": TIME}
    scan = Scan(project, data, settings, horizon=bundle, **opts)
    online, ends, readings = oracle(rows, missing)
    actual = scan.sweep
    require(
        actual.conflict is None and actual.online == online and actual.ends == ends,
        "Different timeline on independent control graph",
    )
    for t, row in enumerate(rows):
        value = 3 if missing and t == target else row[4] + 1
        require(actual.final[t] == value, f"Wrong diagnosis at {t}")
    r = scan.report()
    require(
        len(scan.plant.replacements) == 71 and len(scan.record["transfer_pins"]) == 7,
        "Unexpected projection",
    )
    require(
        r["unknown"] == int(missing) + int(partial) and r["mapped_channels"] == (74 if full else 3),
        "Lost channel or unexpected unknown value",
    )
    focus = r["focus"]
    require(
        focus["single_reads"] == len(readings)
        and readings == {(x["signal"], x["sample"], x["failure_if"]) for x in focus["nearest"]},
        "Reading advice differs from control-only model",
    )
    if missing:
        require(("reg_wr_en", target + 1, 0) in readings, "Missing decisive reading")
    else:
        require(
            focus["decided_at"] == target + 1 and focus["verdict"] == "failure", "Wrong decision time"
        )
    evidence = restore(scan, name, out, rows, report["control"]["registers"], partial) if full else {}
    folder = out / name
    if native:
        scan.certify(timeout=TIME)
        scan.save(folder)
        checked = Scan.replay(project, data, settings, folder, **opts)
        require(checked.files() == scan.files(), "Scan changed on native replay")
    else:
        folder.mkdir()
        (folder / "timeline.csv").write_bytes(scan.timeline())
        (folder / "scan.json").write_bytes(canonical(scan.record))
        (folder / "report.json").write_bytes(canonical(r))
    print(
        name,
        focus["verdict"],
        "known",
        r["known"],
        "missing",
        r["unknown"],
        "reads",
        focus["single_reads"],
        flush=True,
    )
    return {
        "known": r["known"],
        "unknown": r["unknown"],
        "focus": focus,
        "transfers": r["transfers"],
        "local_frames": digest(frame(scan.tables.problems)),
        **evidence,
    }


def check(bundle, out, native=False):
    cfg, sources = load_project(AXI / "payload.json")
    control, _ = load_project(AXI / "project.json")
    control["observed"].extend(["s_axil_awaddr", "s_axil_wdata", "s_axil_awprot", "s_axil_wstrb"])
    require(cfg == control, "Only the observed bus may differ between profiles")
    project = Project(cfg, sources, seconds=TIME)
    files = read_files(bundle, project.binding)
    report = json.loads(files["report.json"])
    require(
        report["format"] == "wirewitness.horizon/2"
        and report["lookback"] == "finite"
        and report["monitor"]["delay"] == 1
        and report["monitor"]["kind"] == "window"
        and [p["net"] for p in report["monitor"]["pins"]] == list(PINS),
        "Expected the projected delayed AXI-Lite monitor",
    )
    out.mkdir(parents=True)
    (out / "project.wwproj").write_bytes(
        canonical({"format": "wirewitness.project/1", "config": cfg, "sources": sources})
    )
    rtl = ["monitor.sv", "instrumented.sv", "attached.sv"]
    execute(
        [
            tool("iverilog"),
            "-g2012",
            "-s",
            "wide_axi_tb",
            "-o",
            "sim",
            AXI / "axil_reg_if_wr.v",
            *(bundle / f for f in rtl),
            BENCH,
        ],
        cwd=out,
        log=out / "compile.log",
        timeout=TIME,
    )
    drives = list(traffic())
    rows = simulate(out, "original", 3, drives, True)
    # Change one factor at a time. Every payload bit flips. Then keep the
    # traffic identical and vary only the timer value surviving reset.
    inverse = [(u, word ^ ((1 << 71) - 1)) for u, word in drives]
    inverted = simulate(out, "complement", 3, inverse)
    for a, b in zip(rows, inverted, strict=True):
        require(a[0] == b[0] and a[3] & 63 == b[3] & 63 and a[4:] == b[4:], "Payload affected control")
    for timer in range(3):
        other = simulate(out, f"timer-{timer}", timer, drives)
        require([r[3:] for r in other] == [r[3:] for r in rows], "Reset image affected outputs")
    log = (out / "original/icarus.log").read_text().splitlines()
    faults = next(int(line.split()[1]) for line in log if line.startswith("MISWIRED "))
    summary = {
        "native_scans": native,
        "miswired_alarms": faults,
        "reset_images": 4,
        "complemented_payload_bits": 71,
        "coverage": coverage(rows),
        "rtl": {k: digest(files[k]) for k in rtl},
        "scans": {},
    }
    print(summary["coverage"], flush=True)
    for name in ("complete", "complete-controls", "masked", "masked-controls", "masked-partial"):
        summary["scans"][name] = analyze(name, project, bundle, out, rows, report, native)
    for key in ("complete", "masked"):
        for field in ("focus", "local_frames"):
            require(
                summary["scans"][key][field] == summary["scans"][key + "-controls"][field],
                f"Payload changed {field}",
            )
    require(
        summary["scans"]["masked"]["local_frames"]
        == summary["scans"]["masked-partial"]["local_frames"],
        "A missing independent data bit changed the transfer questions",
    )
    (out / "results.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="projected one-cycle AXI-Lite observer")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--native", action="store_true", help="also certify and replay all five scans with Rattle"
    )
    args = parser.parse_args()
    check(args.bundle.resolve(), args.out.resolve(), args.native)
