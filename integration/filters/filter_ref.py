"""Recover an accepted rising transition using only complete Icarus trajectories."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROTOCOL = "52b1115895f768506e1ce3c97b3adf0265e4f93f2ebadd4d6fa86d2348c08c9b"
PINS = {"E": "enable_i", "I": "filter_i", "O": "filter_o"}
CLOCKS = 8
N = 1 << (2 * CLOCKS)


def check(truth, message):
    if not truth:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def protocol():
    raw = (HERE / "protocol.json").read_bytes()
    check(sha(raw) == PROTOCOL, "Predictions or stimuli changed")
    spec = json.loads(raw)
    for path, key in spec["source"]["files"].items():
        check(sha((HERE / Path(path).name).read_bytes()) == key, f"Unpinned source {path}")
    return spec["cases"]


def run(wd, *args):
    proc = subprocess.run(args, cwd=wd, timeout=600, check=True, stdout=subprocess.PIPE)
    return proc.stdout


def bit(word, t):
    return (word >> (CLOCKS - 1 - t)) & 1


def stable(bits, enable, length):
    """A reference built from a count of consecutive samples opposite to storage."""
    level = age = outputs = rises = 0
    for t in range(CLOCKS):
        x = bit(bits, t)
        outputs = (outputs << 1) | (level if bit(enable, t) else x)
        age = age + 1 if level != x else 0
        rises = (rises << 1) | int(age == length and x)
        if age == length:
            level, age = x, 0
    return outputs, rises


def compile_bench(wd, monitor=None):
    flags = ["-DMONITOR", monitor.resolve()] if monitor else []
    run(
        wd,
        "iverilog",
        "-g2012",
        "-s",
        "filter_tb",
        "-o",
        "sim",
        *flags,
        HERE / "prim_filter.sv",
        HERE / "prim_filter_ctr.sv",
        HERE / "filter_tb.sv",
    )


def rows(log):
    for line in log.splitlines():
        if line.startswith(b"ROW "):
            yield tuple(int(s, 16) for s in line.split()[1:])


def sweep(wd):
    paths = []
    stamp = hashlib.sha256()
    disagreement = mismatched_histories = 0
    for index, row in enumerate(rows(run(wd, "vvp", "sim", "+all"))):
        x, e, o, r, early = row
        check((x, e) == divmod(index, 256), f"Missing trajectory {index}")
        check((o, r) == stable(x, e, 4) and early == stable(x, e, 3)[1], f"Bad history {index}")
        stamp.update(bytes(row))
        disagreement += (early ^ r).bit_count()
        mismatched_histories += early != r
        paths.append(row)
    check(len(paths) == N and disagreement, "Incomplete or insensitive control")
    check(paths[0xE0FF][3:] == (0, 0x20), "Three-clock pulse control")
    return paths, {
        "histories": len(paths),
        "sampled_edges": len(paths) * CLOCKS,
        "histories_sha256": stamp.hexdigest(),
        "earlier_threshold_different_histories": mismatched_histories,
        "earlier_threshold_different_samples": disagreement,
    }


def word(row, t):
    x, e, o, _, _ = row
    return bit(e, t) | (bit(x, t) << 1) | (bit(o, t) << 2)


def selections(tokens):
    return [sum(1 << j for j, k in enumerate(PINS) if k + str(t) in tokens) for t in range(CLOCKS)]


def capture(wd, shot, glitch=False):
    hide, flip = (selections(shot.get(k, [])) for k in ("hide", "flip"))

    def bus(masks):
        # Testbench masks use IEO from high to low. The CSV uses EIO from low to high.
        return sum(
            (((m & 2) << 1) | ((m & 1) << 1) | ((m & 4) >> 2)) << (3 * (7 - t))
            for t, m in enumerate(masks)
        )

    x, e = int(shot["I"], 2), int(shot["E"], 2)
    log = run(
        wd,
        "vvp",
        "sim",
        f"+bits={x:x}",
        f"+enables={e:x}",
        f"+hide={bus(hide):x}",
        f"+flip={bus(flip):x}",
        *(["+glitch"] if glitch else []),
    )
    (row,) = rows(log)
    raw = (wd / "pins.vcd").read_bytes()
    vcd = re.sub(rb"^\$date\s+.*?\$end\n", b"", raw, count=1, flags=re.DOTALL)
    seen = [(7 ^ h, (word(row, t) ^ flip[t]) & (7 ^ h)) for t, h in enumerate(hide)]
    return vcd, row, seen


def label(paths, t):
    values = {bit(row[3], t) for row in paths}
    return {(): "inconsistent", (0,): "clear", (1,): "failure", (0, 1): "ambiguous"}[
        tuple(sorted(values))
    ]


def answer(paths, seen, target):
    # Every prefix can be extended in this experiment. Threshold is fixed,
    # with no constraint between successive input or enable values.
    prefixes = []
    ends = [[i, i] for i in range(CLOCKS)]
    for t, (mask, value) in enumerate(seen):
        paths = [row for row in paths if word(row, t) & mask == value]
        prefixes.append(paths)
        for k in range(t + 1):
            for value in {bit(row[3], k) for row in paths}:
                ends[k][value] = t + 1
    conflict = next((i for i, p in enumerate(prefixes) if not p), None)
    timeline = []
    for i, (mask, value) in enumerate(seen):
        a, b = ends[i] if paths else (None, None)
        first = min(a, b) if a != b else None
        timeline.append(
            [
                i,
                6 * (i + 1),
                label(prefixes[i], i),
                label(paths, i),
                first,
                None if first is None else first - i,
                a,
                b,
                hex(mask),
                hex(value),
            ]
        )
    options = None
    if paths and timeline[target][2] == "ambiguous":
        stop = timeline[target][4] or CLOCKS
        pool = prefixes[stop - 1]
        options = {}
        for t, (mask, _) in enumerate(seen[:stop]):
            for j, k in enumerate(PINS):
                if mask >> j & 1:
                    continue
                readings = [set(), set()]
                for row in pool:
                    readings[bit(row[3], target)].add((word(row, t) >> j) & 1)
                if readings[0].isdisjoint(readings[1]):
                    options[k + str(t)] = next(iter(readings[1]))
    return {
        "first_conflict": conflict,
        "timeline": timeline,
        "target": target,
        "single_reads": options,
    }


def export_csv(shots, path):
    with path.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(
            [
                "case",
                "sample",
                "time",
                "online",
                "verdict",
                "decided_at",
                "delay",
                "clear_end",
                "failure_end",
                "known_mask",
                "observed_word",
            ]
        )
        for name in sorted(shots):
            for row in shots[name]["timeline"]:
                writer.writerow([name, *row])


def project_io(paths, shots):
    """Post hoc comparison on the very same recordings, omitting the enable probe."""
    for name in ("accepted", "rejected", "extra"):
        prior = shots[name]
        observed = [(int(r[-2], 16) & 6, int(r[-1], 16) & 6) for r in prior["timeline"]]
        target = prior["target"]
        alt = answer(paths, observed, target)
        check(
            alt["timeline"][target][3:5] == prior["timeline"][target][3:5]
            and alt["single_reads"] == {"I3": 1},
            f"Different two-pin result for {name}",
        )
        shots[name + "_io"] = {
            **alt,
            "capture": name,
            "probes": "IO",
            "vcd_sha256": prior["vcd_sha256"],
        }


def generate(out):
    spec = protocol()
    out.mkdir(parents=True)
    compile_bench(out)
    paths, stats = sweep(out)
    shots = {}
    for name, shot in spec.items():
        vcd, row, seen = capture(out, shot)
        check(paths[256 * row[0] + row[1]] == row, f"Replay disagrees for {name}")
        (out / (name + ".vcd")).write_bytes(vcd)
        record = answer(paths, seen, shot["target"])
        local = record["timeline"][shot["target"]]
        check(
            local[3:5] == shot["expected"] and record["first_conflict"] == shot.get("conflict"),
            f"Prediction failed for {name}",
        )
        if "expected_reads" in shot:
            check(
                sorted(record["single_reads"]) == shot["expected_reads"], f"Wrong readings for {name}"
            )
        shots[name] = {**record, "vcd_sha256": sha(vcd)}
        print(name, local[3:5], record["single_reads"], flush=True)
    project_io(paths, shots)
    glitch, _, _ = capture(out, spec["accepted"], glitch=True)
    (out / "glitch.vcd").write_bytes(glitch)
    result = {
        "protocol": PROTOCOL,
        "bench": sha((HERE / "filter_tb.sv").read_bytes()),
        **stats,
        "glitch_sha256": sha(glitch),
        "cases": shots,
    }
    (out / "expected.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    export_csv(shots, out / "expected.csv")
    print(stats, flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    generate(parser.parse_args().out)
