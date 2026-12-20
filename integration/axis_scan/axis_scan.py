#!/usr/bin/env python3
"""Use a full Icarus input sweep to score a partially observed AXI capture."""

import argparse
import csv
import hashlib
import json
import re
import subprocess
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROTOCOL = "6ff533d9f05f2421f033749087fcdf15742878e9ff46f49e53e319ec2735e568"
PROJECT = "80928f1d0a4ad9134167639fd16a66746ce05dc144c68765c467a05452d602c4"
N = 1 << 16
T = 8
COLUMNS = ("sample", "time", "online", "verdict", "decided_at", "delay", "clear_end", "failure_end")


def check(ok, why):
    if not ok:
        raise SystemExit(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(wd, *cmd):
    p = subprocess.run(cmd, cwd=wd, capture_output=True, text=True, timeout=900, check=False)
    check(p.returncode == 0, f"{cmd[0]} failed: {(p.stdout + p.stderr)[-800:]}")
    return p.stdout


def pack(keys):
    return sum(1 << (31 - 4 * int(k[1]) - "SRVD".index(k[0])) for k in keys)


def stimuli(protocol, challenge):
    for name, shot in protocol["cases"].items():
        sd = int(shot["sd"].replace(" ", ""), 2)
        yield name, sd, pack(shot["hide"]), pack(shot.get("invert", []))
    for i in range(64 if challenge else 0):
        seed = hashlib.sha256(f"axis-register-scan-v1/{i}".encode()).digest()
        yield f"extra_{i:02d}", int.from_bytes(seed[:2], "big"), int.from_bytes(seed[2:6], "big"), 0


def sweep(log):
    """Transpose observations and event bits. Each integer bit indexes a whole SD input path."""
    columns = [bytearray(N) for _ in range(5 * T)]
    count = 0
    for line in log.splitlines():
        if line.startswith("PATH "):
            _, index, pins, event = line.split()
            check(int(index, 16) == count and count < N, "Incomplete or duplicate input sweep")
            values = (f"{int(pins, 16):032b}{int(event, 16):08b}").encode()
            for column, value in zip(columns, values, strict=True):
                column[count] = value
            count += 1
    check(count == N, f"Expected {N} complete input paths, got {count}")
    bits = [int(column[::-1], 2) for column in columns]
    return bits[: 4 * T], bits[4 * T :]


def sample(raw, labels):
    """Tiny independent reader for this one Icarus bench's six scalar declarations."""
    header, body = raw.decode("ascii").split("$enddefinitions $end")
    check(re.findall(r"\$scope module (\w+) \$end", header) == ["axis_bench", "probe"], "Scope")
    check(re.search(r"\$timescale\s+1ps\s+\$end", header), "Unexpected VCD timescale")
    keys = dict(re.findall(r"\$var wire 1 (\S) (\w+) \$end", header))
    check(set(keys.values()) == {"clk", "rst", *labels}, "Unexpected VCD declarations")
    groups = re.split(r"(?m)^#(\d+)$", body)[1:]
    known = {}
    snapshots = []
    for at, changes in zip(groups[::2], groups[1::2], strict=True):
        delta = {}
        for value, key in re.findall(r"(?m)^([01xz])(\S)$", changes):
            check(key in keys and keys[key] not in delta, "Unexpected change in test VCD")
            delta[keys[key]] = value
        if delta.get("clk") == "1":
            check(known.get("clk") == "0", "Missing low clock level")
            check(known["rst"] == ("0" if snapshots else "1"), "Reset mismatch")
            snapshots.append((int(at), "".join(known[k] for k in labels)))
        known.update(delta)
    check([at for at, _ in snapshots] == list(range(1000, 27000, 3000)), "Wrong rising edges")
    return snapshots[1:]


def record(wd, labels, pins, events, sd, hide, invert):
    log = run(wd, "vvp", "sim", f"+sd={sd:x}", f"+hide={hide:x}", f"+invert={invert:x}")
    # The date directive is the only non-reproducible datum.
    raw = (wd / "capture.vcd").read_bytes()
    vcd = re.sub(rb"^\$date\s+.*?\$end\n", b"", raw, count=1, flags=re.DOTALL)
    rows = sample(vcd, labels)
    check(rows == sample(raw, labels), "Changing VCD header changed samples")
    actual = "".join(str((column >> sd) & 1) for column in pins)
    event = "".join(str((column >> sd) & 1) for column in events)
    check(
        f"PATH {sd:04x} {int(actual, 2):08x} {int(event, 2):02x}" in log.splitlines(),
        "Independent reset trajectory differs from the sweep",
    )
    expected = "".join(
        "xz"[(j // 4) % 2] if hide >> (31 - j) & 1 else str(int(b) ^ ((invert >> (31 - j)) & 1))
        for j, b in enumerate(actual)
    )
    check(expected == "".join(word for _, word in rows), "VCD differs from pre-edge oracle")
    return vcd, rows


def outcome(paths, event):
    if not paths:
        return "inconsistent"
    if not paths & event:
        return "clear"
    if not paths & ~event:
        return "failure"
    return "ambiguous"


def reference(pins, events, rows):
    """Intersect complete simulated trajectories after each reading, including the target."""
    prefixes = []
    alive = (1 << N) - 1
    for i, (_, word) in enumerate(rows):
        for k, value in enumerate(word):
            column = pins[4 * i + k]
            if value in "01":
                alive &= column if value == "1" else ~column
        prefixes.append(alive)
    conflict = prefixes.index(0) if not alive else None
    timeline = []
    for i, (at, word) in enumerate(rows):
        event = events[i]
        online = outcome(prefixes[i], event)
        final = outcome(alive, event)
        decided = delay = clear_end = failure_end = None
        if alive:
            clear_end = next((j for j in range(i, T) if not prefixes[j] & ~event), T)
            failure_end = next((j for j in range(i, T) if not prefixes[j] & event), T)
            if final != "ambiguous":
                decided = next(j for j in range(i, T) if outcome(prefixes[j], event) == final)
                delay = decided - i
        values = i, at, online, final, decided, delay, clear_end, failure_end
        timeline.append(dict(zip(COLUMNS, values, strict=True)))
    return conflict, timeline


def score(name, folder, conflict, expected):
    report = json.loads((folder / "report.json").read_bytes())
    status = "inconsistent" if conflict is not None else "compatible"
    check(report["status"] == status and report["first_conflict"] == conflict, f"{name}: status")
    with (folder / "timeline.csv").open(newline="") as source:
        actual = list(csv.DictReader(source))
    check(len(actual) == len(expected) == T, f"{name}: incomplete timeline")
    for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
        for field in COLUMNS:
            if conflict is not None and field in ("clear_end", "failure_end"):
                continue
            value = "" if b[field] is None else str(b[field])
            check(a[field] == value, f"{name}[{i}] {field}: got {a[field]!r}, expected {value!r}")


def totals(shots):
    counts = Counter()
    for conflict, timeline in shots.values():
        if conflict is not None:
            counts["inconsistent_captures"] += 1
            continue
        counts["compatible_captures"] += 1
        for row in timeline:
            if row["verdict"] == "ambiguous":
                counts["ambiguous"] += 1
                continue
            when = "immediate" if row["delay"] == 0 else "delayed"
            counts[when + "_" + row["verdict"]] += 1
            counts["maximum_delay"] = max(counts["maximum_delay"], row["delay"])
    return dict(sorted(counts.items()))


def generate(args):
    frozen = (HERE / "protocol.json").read_bytes()
    project = (HERE / "project.json").read_bytes()
    bench = (HERE / "axis_tb.sv").read_bytes()
    check(sha(frozen) == PROTOCOL and sha(project) == PROJECT, "Protocol or project changed")
    protocol = json.loads(frozen)
    src = args.rtl.read_bytes()
    check(sha(src) == protocol["source"]["sha256"], "Upstream source differs from protocol")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "axis_register.v").write_bytes(src)
    (out / "project.json").write_bytes(project)
    outputs = {}
    failures = []
    try:
        (out / "axis_tb.sv").write_bytes(bench)
        run(
            out,
            "iverilog",
            "-g2012",
            "-s",
            "axis_bench",
            "-o",
            "sim",
            "axis_register.v",
            "axis_tb.sv",
        )
        print("Enumerating 65,536 full input sequences in Icarus", flush=True)
        paths = run(out, "vvp", "sim", "+sweep")
        pins, events = sweep(paths)
        oracle_hash = sha(
            "".join(l + "\n" for l in paths.splitlines() if l.startswith("PATH ")).encode()
        )
        for name, sd, hide, invert in stimuli(protocol, args.challenge):
            vcd, rows = record(out, protocol["pins"].values(), pins, events, sd, hide, invert)
            (out / (name + ".vcd")).write_bytes(vcd)
            conflict, timeline = reference(pins, events, rows)
            outputs[name] = (conflict, timeline)
            if name in protocol["cases"]:
                shot = protocol["cases"][name]
                if conflict != shot.get("conflict"):
                    failures.append([name, "first_conflict", conflict])
                for target, answer in shot.get("expect", {}).items():
                    row = timeline[int(target)]
                    value = [row["verdict"], row["decided_at"]]
                    if answer != value:
                        failures.append([name, target, value])
                print(
                    name,
                    "first conflict",
                    conflict,
                    "at target 2",
                    timeline[2]["verdict"],
                    timeline[2]["decided_at"],
                    flush=True,
                )
    finally:
        (out / "sim").unlink(missing_ok=True)
        (out / "capture.vcd").unlink(missing_ok=True)
    with (out / "expected.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, ("case", *COLUMNS), lineterminator="\n")
        writer.writeheader()
        for name, (_, timeline) in outputs.items():
            for row in timeline:
                writer.writerow({"case": name, **row})
    fixed = {k: v for k, v in outputs.items() if k in protocol["cases"]}
    extra = {k: v for k, v in outputs.items() if k not in fixed}
    receipt = {
        "protocol": PROTOCOL,
        "project": PROJECT,
        "axis_register.v": sha(src),
        "bench": sha(bench),
        "iverilog": run(out, "iverilog", "-V").splitlines()[0],
        "paths": N,
        "pre_edge_events": N * T,
        "paths_sha256": oracle_hash,
        "expected.csv": sha((out / "expected.csv").read_bytes()),
        "named": totals(fixed),
        "challenge": totals(extra),
        "disagreements": failures,
        "first_conflict": {
            name: conflict for name, (conflict, _) in outputs.items() if conflict is not None
        },
    }
    (out / "results.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))
    check(not failures, f"Frozen predictions disagreed: {failures}")


def compare(args):
    receipt = json.loads((args.oracle / "results.json").read_bytes())
    table = args.oracle / "expected.csv"
    check(
        sha(table.read_bytes()) == receipt["expected.csv"]
        and receipt["protocol"] == PROTOCOL
        and receipt["project"] == PROJECT
        and not receipt["disagreements"],
        "Oracle bundle is incomplete",
    )
    shots = {}
    with table.open(newline="") as f:
        for row in csv.DictReader(f):
            name = row.pop("case")
            shots.setdefault(name, []).append({k: v or None for k, v in row.items()})
    frozen = json.loads((HERE / "protocol.json").read_bytes())
    names = {name for name, *_ in stimuli(frozen, bool(receipt["challenge"]))}
    check(shots.keys() == names, "Missing or extra cases in oracle table")
    selected = args.only or list(shots)
    for name in selected:
        check(name in shots, f"Unknown shot {name}")
        folder = args.scans / name
        score(name, folder, receipt["first_conflict"].get(name), shots[name])
    print(f"Matched {len(selected)} captures and {T * len(selected)} timeline samples")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(required=True)
    gen = sub.add_parser("generate")
    gen.add_argument("--rtl", type=Path, required=True)
    gen.add_argument("--out", type=Path, required=True)
    gen.add_argument("--challenge", action="store_true", help="include 64 deterministic dropouts")
    gen.set_defaults(action=generate)
    diff = sub.add_parser("compare")
    diff.add_argument("--oracle", type=Path, required=True)
    diff.add_argument("--scans", type=Path, required=True)
    diff.add_argument("--only", nargs="+", help="score only these named captures")
    diff.set_defaults(action=compare)
    args = p.parse_args()
    args.action(args)
