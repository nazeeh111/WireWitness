"""Check one adapter bundle using the original RTL and no compiler imports.

Run only on locally generated or freshly replayed hardware. The simulator
executes the supplied Verilog. Reset and ordinary steps in the test drive
use zero payload. A separate stream varies payload, holds it through stalls
and inserts resets every 509 clocks. The seed and cycle count are recorded.
"""

import json
import subprocess
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = 0xC95ED218
CYCLES = 8192
TIMEOUT = 300


def check(ok, message):
    if not ok:
        raise ValueError(message)


def upper_bound(work, ib, ob):
    """Prove an overapproximation of the legal words by base and step SAT calls."""
    source = f"""
read_verilog -sv -defer -DWW_DOMAIN axis_adapter.v sim.sv
hierarchy -top width_reference -chparam IB {ib} -chparam OB {ob}
proc
flatten
setattr -unset init w:*
opt
sat -seq 2 -set-at 1 rst 1 -prove-skip 1 -prove possible 1 -verify
sat -seq 2 -set-at 1 possible 1 -prove-skip 1 -prove possible 1 -verify
"""
    (work / "domain.ys").write_text(source)
    log = subprocess.run(
        ["yosys", "-Q", "domain.ys"],
        cwd=work,
        check=True,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
    ).stdout
    check(log.count("SAT proof finished - no model found: SUCCESS!") == 2, "Incomplete SAT proof")
    if ib == ob:
        # Bypass equates input and output valid, and input and output ready.
        return [0, 5, 10, 15]
    return [word for word in range(16) if word & 6]


def prefixes(ib, ob):
    """Reach each ready/valid combination, then sample every command pair."""
    # Tuples are (reset, input valid, last, output ready).
    empty = [(1, 0, 0, 0), (0, 0, 0, 0)]
    starts = [empty]
    if ib != ob:
        fill = [*empty, (0, 1, 1, 0)]
        # A second accepted input fills the wide-output buffer. For a
        # narrow output, drain through the penultimate output segment.
        extra = [(0, 1, 1, 0)] if ib < ob else [(0, 0, 0, 1)] * (ib // ob - 1)
        starts.extend((fill, fill + extra))
    for start in starts:
        for valid, ready in product(range(2), repeat=2):
            yield from start
            yield 0, valid, 0, ready


def commands(report):
    check(report["inputs_lsb"] == ["m_ready", "s_last", "s_valid"], "Unexpected command order")
    check(report["pins_lsb"] == ["m_ready", "m_valid", "s_ready", "s_valid"], "Unexpected pins")
    steps = report["steps"]
    check(report["clocks"] == len(steps) and steps and steps[0] is None, "Missing initial reset")
    for s in steps:
        if s is None:
            yield 1, 0, 0, 0
        else:
            u = s["drive"]
            check(type(u) is int and 0 <= u <= 7, "Command outside three-bit bus")
            yield 0, u >> 2, (u >> 1) & 1, u & 1


def samples(report, words, rows):
    """Use Icarus measurements to form the masks for the actual readings."""
    check(report["legal_words"] == words, "Reachable word mismatch")
    check(report["alarm_words"] == [w for w in words if w == 14], "Alarm mismatch")
    sites = {}
    prefix = 0
    for edge, (s, row) in enumerate(zip(report["steps"], rows, strict=True), 1):
        if s is None:
            check(row == (16, 0, 0), "Failed reset")
            prefix = 0
            continue
        w, alarm, sticky = row
        check(w in words and row == (s["word"], s["alarm"], s["sticky"]), f"Wrong edge {edge}")
        check(type(s["raw"]) is bool and type(s["read"]) is bool, "Invalid sample flag")
        prefix |= 1 << w
        if s["raw"]:
            sites[edge, "alarm"] = (1 << w, alarm)
        if s["read"]:
            sites[edge, "sticky"] = (prefix, sticky)
    for pin, field in (("alarm", "raw_edges"), ("sticky", "sticky_edges")):
        check([i for i, k in sites if k == pin] == report[field], f"Changed {pin} readings")
    return sites


def enumerate_alarms(report, words, sites):
    domain = sum(1 << w for w in words)
    target = domain & (1 << 14)
    # Enumerate literal signs directly, collapsing equal restrictions.
    cubes = {0}
    for signs in product((0, 1, None), repeat=4):
        cubes.add(
            sum(
                1 << w
                for w in words
                if all(b is None or ((w >> i) & 1) == b for i, b in enumerate(signs))
            )
        )

    def errors(f):
        return {key for key, (mask, level) in sites.items() if bool(f & mask) != level}

    family = report["alarm_family"]
    check(family in ("boolean", "cube") and target in cubes and not errors(target), "Wrong scope")
    # Submasks are exactly the Boolean tables on this reachable domain.
    # Count singleton failures to measure the cost of each deletion.
    omitted = dict.fromkeys(sites, 0)
    count = survivors = 0
    f = domain
    while True:
        failed = errors(f)
        if not failed:
            count += 1
            survivors += f in cubes
        elif len(failed) == 1 and (family == "boolean" or f in cubes):
            omitted[next(iter(failed))] += 1
        if f == 0:
            break
        f = (f - 1) & domain
    check((count if family == "boolean" else survivors) == 1, "A wrong trigger passes")
    remaining = set(sites)
    for item in report["readings"]:
        site = item["edge"], item["signal"]
        changed = item["flips"]
        check(
            site in remaining and changed == sorted(set(changed)) and set(changed) <= set(words),
            "Unexpected alternative",
        )
        remaining.remove(site)
        rival = target ^ sum(1 << w for w in changed)
        check(family != "cube" or rival in cubes, "Not a conjunction")
        check(errors(rival) == {site}, "Dropping that reading did not isolate the alternative")
    check(not remaining and all(omitted.values()), "Missing alternative")
    return {
        "boolean": 1 << len(words),
        "boolean_pass": count,
        "cube": len(cubes),
        "cube_pass": survivors,
        "wrong_if_omitted": {f"{pin}/{i}": n for (i, pin), n in omitted.items()},
    }


def verify(bundle: Path, work: Path, in_bits: int, out_bits: int):
    """Simulate one trusted export and return coverage and survivor counts."""
    check(
        (in_bits, out_bits) in {(8, 8), (8, 16), (16, 8), (8, 64), (64, 8)},
        "Unexpected adapter widths",
    )
    work.mkdir(parents=True, exist_ok=True)
    check(not any(work.iterdir()), "Use a fresh simulation directory")
    report = json.loads((bundle / "report.json").read_bytes())
    trial = list(commands(report))
    extra = list(prefixes(in_bits, out_bits))
    for k in ("axis_adapter.v", "sim.sv"):
        (work / k).write_bytes((HERE / k).read_bytes())
    words = upper_bound(work, in_bits, out_bits)
    with (work / "commands.txt").open("w") as stream:
        print(len(trial), len(extra), CYCLES, f"{SEED:08x}", file=stream)
        for row in trial + extra:
            print(*row, file=stream)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-s",
            "width_test",
            f"-Pwidth_test.IB={in_bits}",
            f"-Pwidth_test.OB={out_bits}",
            "-o",
            "compare.vvp",
            "axis_adapter.v",
            "sim.sv",
            bundle.resolve() / "instrumented.sv",
            bundle.resolve() / "monitor.sv",
        ],
        cwd=work,
        check=True,
        timeout=TIMEOUT,
    )
    cmd = ["vvp", "compare.vvp"]
    run = subprocess.run(cmd, cwd=work, check=False, capture_output=True, text=True, timeout=TIMEOUT)
    check(run.returncode == 0, "Hardware mismatch or vvp failure: " + (run.stdout + run.stderr)[-320:])
    bad = subprocess.run(
        [*cmd, "+invert"], cwd=work, check=False, capture_output=True, timeout=TIMEOUT
    )
    check(bad.returncode == 1 and b"changed stream data" in bad.stdout, "Missed data inversion")
    (work / "compare.vvp").unlink()
    trace = [tuple(map(int, x.split()[1:])) for x in run.stdout.splitlines() if x.startswith("EDGE ")]
    (result,) = (x for x in run.stdout.splitlines() if x.startswith("CHECK "))
    seen, pushes, pops, stalls, hits = map(int, result.split()[1:])
    check(seen == sum(1 << w for w in words), "The SAT upper bound was not attained")
    check(pushes and pops and stalls and bool(hits) == (14 in words), "Weak random coverage")
    sites = samples(report, words, trace)
    return {
        **enumerate_alarms(report, words, sites),
        "legal_words": words,
        "domain_edges": len(extra),
        "drive_edges": len(trial),
        "inversion_rejected": True,
        "random": {
            "seed": f"{SEED:08x}",
            "cycles": CYCLES,
            "inputs": pushes,
            "outputs": pops,
            "stalls": stalls,
            "triggers": hits,
        },
    }
