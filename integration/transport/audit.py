"""Audit the archived study offline. Optionally compare a fresh study.py output tree."""

import argparse
import csv
import io
import json
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

from holdout import HERE, UPSTREAM, sha, write_capture
from reference import evaluate

# Digest of the reconstructed GitHub Actions payload, run 51921815103.
ARCHIVE = "d68a8050226958f2237ac7f497bb31fb90670e9b2539bf4b90400af2d2aa4220"
D = 127


def check(ok, label):
    if not ok:
        raise ValueError(label)


def jpeg(table, saved, finite):
    # Each row is indexed by 2 * state + launch. Independently check that
    # all measured successors implement the expected four-bit shift.
    check(table == [i % 16 for i in range(32)], "JPEG stage relation")
    # The reference keeps prefix pairs as tuples. The archive encodes them as arrays.
    reconstructed = json.loads(json.dumps(evaluate(table)))
    check(reconstructed == saved, "JPEG collisions, cliques or realizations changed")
    for d in (0, 2, 4):
        trial, summary = saved[str(d)], finite[str(d)]
        hidden = 0
        for row in trial["rows"]:
            latest = (row["mask"] & ((1 << d) - 1)).bit_length()
            if latest:
                check(row["states"] == 1 << (d - latest), "JPEG deadline and FIFO disagree")
            else:
                check("collision" in row, "Missing JPEG collision")
                hidden += 1
        check(
            summary["points"] == trial["curve"]
            and summary["hidden"] == hidden
            and summary["cases"] == len(trial["rows"]) == 16,
            "JPEG compiler comparison",
        )


def recording(name, run, age, ages):
    # Use launch word B5 in chronological order. All reset and trailing bits
    # are zero. The two Xs mask tap readings, not source slots in the VCD.
    n = age + 12

    def bit(t):
        return (0xB5 >> t) & 1 if t >= 0 else 0

    samples = [(t, bit(t - age), bit(t)) for t in range(-1, n)]
    with TemporaryDirectory() as folder:
        capture = write_capture(Path(folder) / "episode.vcd", samples, age)
    check(capture == run["simulation"]["capture"], f"{name} capture")
    scan = run["recording"]
    signals = sorted(ages)
    channel = 1 << next(i for i, s in enumerate(signals) if ages[s] == age)
    out = io.StringIO()
    rows = csv.writer(out, lineterminator="\n")
    rows.writerow(
        [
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
    counts = dict.fromkeys(("failure", "clear", "ambiguous", "inconsistent"), 0)
    for t in range(n):
        mask = 0 if t - age in (0, 3) else channel
        end = t + age if t + age < n and t not in (0, 3) else n
        verdict = "ambiguous" if end == n else "failure" if bit(t) else "clear"
        counts[verdict] += 1
        rows.writerow(
            [
                t,
                15 + 10 * t,
                "ambiguous",
                verdict,
                end if end < n else "",
                age if end < n else "",
                end if bit(t) else n,
                n if bit(t) else end,
                hex(mask),
                hex(mask * bit(t - age)),
            ]
        )
    check(
        scan["timeline"] == sha(out.getvalue().encode())
        and scan["counts"] == counts
        and scan["delayed"] == n - counts["ambiguous"],
        f"{name} timeline",
    )
    advice = [
        {"sample": a, "signal": s, "failure_if": 1}
        for s, a in sorted(ages.items(), key=lambda item: item[1])
    ]
    focus = scan["focus"]
    check(
        focus["sample"] == 0
        and focus["verdict"] == "ambiguous"
        and focus["opposed_through"] == n - 1
        and focus["single_reads"] == len(advice)
        and focus["nearest"] == advice,
        f"{name} recommendations",
    )


def audit(name, run):
    spec = UPSTREAM[name]
    raw = (HERE / f"{name}.json").read_bytes()
    cfg = json.loads(raw)
    labels = [g["signals"][0] for g in cfg["candidates"]]
    ages = dict(zip(labels, spec.ages, strict=True))
    age = spec.default
    prices = [g["cost"] for g in cfg["candidates"]]
    single = {**cfg, "candidates": [cfg["candidates"][spec.ages.index(age)]]}
    sources = {cfg["sources"][0]: spec.digest}
    if name == "cordic":
        sources["cordic_stream.v"] = sha((HERE / "cordic_stream.v").read_bytes())
    files = {
        **sources,
        f"{name}.json": sha(raw),
        "single.json": sha((json.dumps(single, indent=2) + "\n").encode()),
    }
    project = sha((json.dumps(cfg, sort_keys=True, separators=(",", ":")) + "\n").encode())
    check(
        run["materials"] == {"age": age, "revision": spec.rev, "sha256": files}
        and run["binding"]["project"] == project
        and run["binding"]["sources"] == sources,
        f"{name} inputs",
    )
    check(
        run["control"]["ages"] == ages and run["control"]["reset"] == [0] * max(spec.ages),
        f"{name} stages",
    )
    # Tariffs strictly increase with age, so each singleton is nondominated.
    check(all(x < y for x, y in pairwise(prices)), f"{name} price order")
    points = [[f"b{D - a}", D - a, p] for a, p in zip(spec.ages, prices, strict=True)]
    check(run["curve"] == points[::-1] and run["monitor"] == f"b{D - age}", f"{name} deadline")
    sim = run["simulation"]
    hand = run["hand"]
    check(
        sim["source"] == spec.digest
        and sim["revision"] == spec.rev
        and sim["age"] == age
        and sim["delay"] == D
        and sim["adapter"] == "supplied"
        and sim["controls"]
        == ({"flush": 4, "noflush": 11} if name == "jpeg" else {"stall": 0, "enabled": 18})
        and hand["monitor"] == sha((HERE / "baseline.sv").read_bytes()),
        f"{name} simulation",
    )
    # Enumerate the bench schedule, including the two canceled epochs.
    epochs = [(word, D + 20) for word in range(256)] * (2 if name == "jpeg" else 1)
    epochs.extend((1, n) for n in (D + 20, D - 1, D + 20, D, D + 20))
    active = sum(n for _, n in epochs)
    expected = {
        "active": active,
        "resets": len(epochs),
        "valid": sum(max(n - D, 0) for _, n in epochs),
        "alarm": sum(w.bit_count() for w, n in epochs if n > D),
        "miter": active - (D + 20),
        "paired": D + 20,
    }
    check(
        sim["samples"] == hand["samples"] == expected
        and sim["pulse"] == [[a, a] for a in range(1, max(spec.ages) + 1)],
        f"{name} sampled outputs",
    )
    outputs = 39 if name == "jpeg" else 27
    for key, bits, _ in points:
        eda = run["eda"][key]
        check(
            run["mapping"][key]["ff"] == bits + D.bit_length() + 1
            and eda["yosys_step_checks"] == 2
            and eda["pipeline_relation"] == "all_binary_transitions"
            and eda["dut_preservation"]["dut_output_bits"] == outputs
            and eda["dut_preservation"]["tap_bus_bits"] == 1,
            f"{name} {key} storage or checks",
        )
    for chosen in (0, age):
        check(
            run["hand_mapping"][str(chosen)]["ff"] == D - chosen + D.bit_length() + 1,
            f"{name} baseline storage",
        )
    recording(name, run, age, ages)


def logical(data):
    # Timing and placement can vary. Each audit checks FF accounting.
    if isinstance(data, dict):
        return {
            k: logical(v)
            for k, v in data.items()
            if k not in {"seconds", "replay_seconds", "compile_s", "vvp_s", "mapping", "hand_mapping"}
        }
    return data


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--compare", type=Path, help="directory produced by study.py")
    args = cli.parse_args()
    raw = (HERE / "results.json").read_bytes()
    saved = json.loads(raw)
    runs = saved["measurements"]["runs"]
    for name in UPSTREAM:
        audit(name, runs[name])
    jpeg(runs["jpeg"]["simulation"]["transition"], saved["jpeg_reference"], runs["jpeg"]["finite"])
    check(sha(raw) == ARCHIVE, "Recorded bytes differ from the Actions payload")
    print("Verified both menus, two capture and timeline digests, and all 48 JPEG cases")
    if args.compare:
        root = args.compare
        current = json.loads((root / "results.json").read_bytes())["runs"]
        check(
            json.loads((root / "jpeg/reference.json").read_bytes()) == saved["jpeg_reference"],
            "New JPEG reference",
        )
        for name, run in runs.items():
            audit(name, current[name])
            path = root / name
            check(logical(current[name]) == logical(run), f"{name} logical results changed")
            for file, digest in run["materials"]["sha256"].items():
                check(sha((path / "input" / file).read_bytes()) == digest, f"{name} changed {file}")
            for file, digest in (
                ("curve/closed.ww", run["native_sha256"]),
                (f"curve/{run['monitor']}-monitor.sv", run["simulation"]["monitor"]),
                ("episode.vcd", run["simulation"]["capture"]["sha256"]),
                ("scan/timeline.csv", run["recording"]["timeline"]),
            ):
                check(sha((path / file).read_bytes()) == digest, f"{name} changed {file}")
        print("Fresh logical results, chosen monitors, transcripts and captures match")


if __name__ == "__main__":
    main()
