"""Check a reset-aligned monitor and three partial observers on a real FIFO.

The compiler supplies the exported hardware. The expected answers come from
the uninstrumented Icarus sweep. For a fifth clock use every possible fresh
input triple and the registered output of the fourth edge.
"""

import argparse
import hashlib
import json
import subprocess as sp
import sys
import tempfile
from collections import Counter
from pathlib import Path

from stage import DRIVE, stage

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SPECS = {
    "direct": ("build", ["push", "pop", "mark"], 0),
    "flags": ("guard", ["empty", "full"], 0),
    "early": ("guard", ["push", "mark", "empty"], 0),
    "late": ("guard", ["push", "mark", "empty"], 1),
}
# Hardware outputs are {possible, certain, ambiguous, inconsistent}.
CODES = {0: 1, 1: 0, 2: 12, 3: 10}
NAMES = {0: "inconsistent", 1: "clear", 2: "certain", 3: "ambiguous"}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def population(rows, pins, delay):
    """Classify every probe word by both existence tests."""
    edges = 4 + delay
    labels = [0] * (1 << (len(pins) * edges))
    words, outcomes = [], []
    for i, (drive, empty, full, after, after_full, events) in enumerate(rows):
        check(drive == i, "Wrong row order")
        for tail in range(1 << (3 * delay)):
            index = drive << (3 * delay) | tail
            word = 0
            for t in range(edges):
                triple = index >> (3 * (edges - 1 - t))
                levels = {
                    "push": (triple >> 2) & 1,
                    "pop": (triple >> 1) & 1,
                    "mark": triple & 1,
                    "empty": after & 1 if t == 4 else (empty >> (3 - t)) & 1,
                    "full": after_full & 1 if t == 4 else (full >> (3 - t)) & 1,
                }
                word = word << len(pins) | sum(levels[k] << j for j, k in enumerate(pins))
            outcome = events & 1
            labels[word] |= 1 << outcome
            words.append(word)
            outcomes.append(outcome)
    check(len(words) == 1 << (edges * 3), "Incomplete history domain")
    return labels, words, outcomes


def dump(path, values):
    path.write_text("".join(f"{v:x}\n" for v in values))


def audit(job, project, export, name, rows, report):
    mode, pins, delay = SPECS[name]
    partial = mode == "guard"
    order = [v["net"] for v in report["pins"]]
    check(sorted(order) == sorted(pins), "Exported different pins")
    check([v["index"] for v in report["pins"]] == list(range(len(order))), "Unexpected bus order")
    labels, words, outcomes = population(rows, order, delay)
    concrete = [labels[w] for w in words]
    if not partial:
        check(all(v in (1, 2) for v in concrete), "Ambiguous exact monitor")
    selected = set(concrete[DRIVE << (delay * 3) : (DRIVE + 1) << (delay * 3)])
    check(selected == ({2} if name in ("late", "direct") else {3}), "Changed incident")
    if delay:
        for i in range(0, len(words), 8):
            check(len(set(concrete[i : i + 8])) == 1, "Verdict depends on the future inputs")
    dump(job / "expected.hex", [CODES[v] for v in concrete] if partial else outcomes)
    dump(job / "truth.hex", [CODES[v] for v in labels])
    sp.run(
        [
            "iverilog",
            "-g2012",
            "-s",
            "audit",
            f"-DWIDTH={len(pins)}",
            f"-DEDGES={4 + delay}",
            *(["-DGUARD"] if partial else []),
            "-o",
            "all.vvp",
            project / "sfifo.v",
            project / "drain.sv",
            export / ("guard.sv" if partial else "monitor.sv"),
            export / "instrumented.sv",
            export / "attached.sv",
            HERE / "installed.sv",
        ],
        cwd=job,
        timeout=180,
        check=True,
    )
    lines = sp.check_output(["vvp", "all.vvp"], cwd=job, timeout=300, text=True).splitlines()
    check(f"DRIVES {len(words)}" in lines, "Missing hardware test result")
    if partial:
        check(f"GUARD WORDS {len(labels)}" in lines, "Missing impossible-word test")

    def hist(values):
        return dict(sorted(Counter(NAMES[x] for x in values).items()))

    return {
        "order": order,
        "drives": len(words),
        "samples_per_drive": 4 + delay,
        "windows": hist(concrete[:: (8 if delay else 1)]),
        "incident": NAMES[selected.pop()],
        "standalone": hist(labels) if partial else None,
        "expected_sha256": digest(job / "expected.hex"),
        "truth_sha256": digest(job / "truth.hex") if partial else None,
    }


def run(project, folder, name):
    folder.mkdir()
    mode, pins, delay = SPECS[name]
    cfg = json.loads((project / "project.json").read_bytes())
    path = project / (name + ".json")
    path.write_text(json.dumps({**cfg, "observed": pins, "delay": delay}, indent=2) + "\n")
    export = folder / "bundle"
    argv = [sys.executable, "-B", ROOT / "ww"]
    opts = ["--timeout", "120", "--json"]

    def execute(*args):
        return json.loads(sp.check_output([*argv, *args, *opts], cwd=ROOT, timeout=720))

    report = execute(mode, path, "--route", "-o", export)
    check(report["proof"] == "rattle" and len(report["write_checks"]) == 2, "Incomplete proof")
    again = (
        execute("verify", path, export)
        if mode == "build"
        else execute("guard", path, "--replay", export)
    )
    for key in ("proof", "write_checks", "metrics", "pins", "binding", "eda"):
        check(report[key] == again[key], f"Replay changed {key}")
    check(report["eda"]["source_replay"] and report["eda"]["attachment"], "Missing source checks")
    check(report["eda"]["dut_preservation"]["dut_output_bits"] == 5, "Missing output check")
    check(report["eda"]["yosys_sat_checks"] == (6 if mode == "build" else 5), "Missing SAT pass")
    return report, export


def study():
    with tempfile.TemporaryDirectory(prefix="ww-installed-") as tmp:
        root = Path(tmp).resolve()
        project = root / "drain"
        _, rows = stage(ROOT, project, sweep=True)
        result = {}
        for name in SPECS:
            job = root / name
            report, export = run(project, job, name)
            hardware = audit(job, project, export, name, rows, report)
            result[name] = {
                **hardware,
                **{k: report[k] for k in ("metrics", "mapping", "eda", "write_checks")},
                "questions": len(report["proof_questions"])
                if name == "direct"
                else report["questions"],
                "files": {
                    f.name: digest(f) for f in sorted(export.iterdir()) if f.suffix in (".sv", ".ww")
                },
            }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare to the published run")
    args = parser.parse_args()
    current = study()
    print(json.dumps(current, sort_keys=True, indent=2))
    if args.check:
        expected = json.loads((HERE / "installed.json").read_bytes())
        for group in (current, expected):
            for receipt in group.values():
                # Placement timing is an estimate, separate from the logic checks.
                del receipt["mapping"]["route"]["clock_mhz"]
        check(current == expected, "Installed results differ from the published experiment")
