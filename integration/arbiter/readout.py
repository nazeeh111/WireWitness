"""Remove either grant reading, then identify the monitor by active measurement.

The reference simulates the literal OR responses of all 1,024 tables.
Use --native for Rattle certification, Yosys and full-drive checks.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import trial, trial_rtl, trial_wave
from wirewitness import trial_inference as inf
from wirewitness.common import canonical
from wirewitness.engine import Project
from wirewitness.spec import load_project
from wirewitness.trial_diagnose import Diagnosis


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def run(work, *cmd, stdin=None):
    return subprocess.run(
        cmd, cwd=work, input=stdin, capture_output=True, check=True, timeout=120
    ).stdout


def sim(work, top, sv):
    source = work / "experiment.sv"
    source.write_text(sv)
    run(work, "iverilog", "-g2012", "-s", top, "-o", "run.vvp", "instrumented.sv", source.name)
    return run(work, "vvp", "run.vvp", *(["+waves"] if top == "ww_trial" else []))


def capture(work, code):
    sim(work, "ww_trial", code)
    p = work / "trial.vcd"
    raw = p.read_bytes()
    p.unlink()
    return raw


def fits(t, rows):
    answers = set()
    for mask in range(1024):
        alarm = {word: (mask >> j) & 1 for j, word in enumerate(sorted(t.c.table))}
        sticky = 0
        trace = {}
        for i, step in enumerate(t.steps, 1):
            if step is None:
                sticky = 0
            else:
                bit = alarm[step["word"]]
                sticky |= bit
                trace[i, "alarm"] = bit
                trace[i, "sticky"] = sticky
        if all(trace[i, k] == y for i, k, y in rows):
            answers.add(mask)
    return answers


def distinguish(t, survivors, plan):
    # Simulate each survivor directly under the returned schedule.
    indexes = {w: i for i, w in enumerate(sorted(t.c.table))}
    signatures = set()
    for mask in survivors:
        stream = []
        for step in plan["steps"]:
            if not step:
                sticky = 0
                continue
            alarm = (mask >> indexes[step["word"]]) & 1
            sticky |= alarm
            if step["raw"]:
                stream.append(alarm)
            if step["read"]:
                stream.append(sticky)
        signatures.add(tuple(stream))
    check(len(signatures) == len(survivors), "Readback failed to separate two possible alarms")
    # Structural lower certificate on these two fixtures. Against the maximum,
    # distinguishability of each one-bit deletion requires a separate read.
    top = max(survivors)
    required = {w for w, j in indexes.items() if top & (1 << j) and top ^ (1 << j) in survivors}
    check(len(required) == plan["minimum_readings"], "Single deletion lower bound changed")
    if top == 1023:
        # All outputs start high in this alternative. On any sticky test the
        # first post-reset word is idle, so grant-word flips are invisible.
        first = {w for s, w, _, _, _ in t.c.moves if s == t.c.start // 2}
        check(first == {0, 1} and required - first == set(range(8, 16)), "Wrong idle prefix")
    return len(signatures)


def main(work, native):
    def verify(item):
        if native:
            item.certify(timeout=300)
            check(bool(item.trees.replay_hash), "No companion replay")
        return item

    cfg, source = load_project(HERE / "trial.json")
    original, _ = load_project(HERE / "project.json")
    check(
        cfg == {k: v for k, v in original.items() if k not in ("budget", "candidates")},
        "Expected fixed connector",
    )
    proj = Project(cfg, source, seconds=240, port_aliases=True)
    pins = {
        "priority_encoder.v": "df28220d95b47df349a72803a9751aad331eb8e1435416e8686d00572a974dd5",
        "arbiter.v": "d54d337db4812f927b2e9b5788dfa39f9bd578ad01b7846c5fa7f2610b0923fa",
    }
    check(
        {k: hashlib.sha256(v.encode()).hexdigest() for k, v in source.items()} == pins,
        "Changed upstream",
    )
    t = verify(trial.Trial(proj, keep_pins=True, timeout=480))
    if native:
        t.validate(timeout=300)
    r = json.loads(canonical(t.report()))
    check(
        r["proof"] == ("rattle" if native else "unchecked") and r["sticky_edges"] == [10, 11],
        "Changed trial shape",
    )
    check(r["legal_words"] == [0, 1, *range(8, 16)] and r["alarm_words"] == [8], "Changed grant words")
    print("Default drive", [s and s["word"] for s in t.steps], flush=True)
    hw = t.source.hardware()
    (work / "instrumented.sv").write_text(hw["instrumented.sv"])
    for sample in r["readings"]:
        sample["monitor"] = trial_rtl.fault_monitor(len(t.pins), sample["flips"], r["alarm_words"])
    payload = canonical({"r": r, "bench": t.bench})
    pairs = json.loads(run(work, "node", ROOT / "tools/drive_samples.mjs", stdin=payload))
    records = []
    check(len(pairs) == 2, "Wrong number of browser exports")
    for idx, (dropped, _) in enumerate(pairs):
        sample = r["readings"][idx]
        mutant = sample["monitor"]
        check(dropped.endswith(mutant), "No exported witness")
        fault = capture(work, dropped)
        golden = capture(work, dropped.removesuffix(mutant) + hw["monitor.sv"])
        sites, stop = trial_wave.measurements(t.report(), fault)
        check(
            stop is None and (sites, stop) == trial_wave.measurements(t.report(), golden), "Not twins"
        )
        survivors = fits(t, sites)
        count = len(survivors)
        rows = inf.samples(t.steps, [sites])
        f = inf.classify(set(t.c.table), rows)
        _, split = inf.count(rows, f)
        _, independent = inf.recovery(t.c, f, split, separate=True)
        baseline = len(inf.commands(t.c, independent))
        d = Diagnosis(t, [fault])
        rr = d.report()
        plan = rr["recovery"]
        check(count == int(rr["matching_tables"]), "Different survivor counts")
        check(count == [1023, 2][idx], "Changed test order")
        check(
            plan["minimum_readings"] == [10, 1][idx] and plan["minimum_direct"] == [8, 0][idx],
            "Changed optimality",
        )
        check(
            baseline == [28, 3][idx] and plan["clock_lower"] == plan["clocks"] == [12, 3][idx],
            "Clock cost changed",
        )
        check(plan["clock_optimal"], "Clock bound is loose")
        signatures = distinguish(t, survivors, plan)
        seen = []
        expected = set(r["alarm_words"])
        for vcd, monitor, target in [
            (golden, hw["monitor.sv"], expected),
            (fault, mutant, expected.symmetric_difference(sample["flips"])),
        ]:
            session = verify(Diagnosis(t, [vcd]))
            raw = sim(work, "ww_readback", session.extra["readback.sv"].decode() + monitor)
            finish = verify(Diagnosis(t, [vcd], raw))
            final = finish.report()
            check(
                final["status"] == "identified" and final["alarm_words"] == sorted(target),
                "Wrong readback",
            )
            recovered = finish.extra["recovered.sv"].decode()
            repeated = sim(work, "ww_readback", session.extra["readback.sv"].decode() + recovered)
            check(repeated == raw, "Recovered monitor disagrees on readback")
            seen.append(final["alarm_words"])
        result = {
            "omitted": sample["edge"],
            "separate_clocks": baseline,
            "samples": sites,
            "survivors": count,
            "signatures": signatures,
            "recovery": {k: v for k, v in plan.items() if k not in {"test_sha256", "steps"}},
            "alarm_words_reference_then_fault": seen,
        }
        print(
            f"Removed edge {sample['edge']} · {count} compatible tables · readings {plan['minimum_readings']} · direct {plan['minimum_direct']} · {plan['clocks']} clocks",
            flush=True,
        )
        records.append(result)
    return (json.dumps(records, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--native",
        action="store_true",
        help="also require both Rattle checkers and the full RTL checks",
    )
    p.add_argument(
        "--out", type=Path, help="write a new comparison instead of checking the published file"
    )
    args = p.parse_args()
    with TemporaryDirectory(prefix="ww arbiter ") as tmp:
        result = main(Path(tmp), args.native)
    if args.out:
        with args.out.open("xb") as stream:
            stream.write(result)
    else:
        check(
            result == (HERE / "readback.json").read_bytes(), "Changed arbiter identification results"
        )
    print(
        "Checked through both Rattle programs" if args.native else "Host enumeration and Icarus only"
    )
