"""Measure uniform tie-breaking against independent depth and total recurrences."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import policies as p
from policy_reference import check, optimum, replay


def interleave(a, b):
    return "".join(x + y for x, y in zip(f"{a:04b}", f"{b:04b}", strict=True))


def candidates(tables):
    """Convert the logs to complete panel groups, without using any policy."""
    for name, source in tables.items():
        groups = defaultdict(dict)
        for row in source:
            if name == "queue":
                _, word, levels, events = row.split()
                drive, out = int(word, 16), int(events, 16) & 1
                key = f"{int(levels, 16):020b}"
            elif name == "drain":
                drive, a, b, _, _, out = row
                key = interleave(a, b)
            elif name == "readback":
                drive, a, b, out, _ = row
                key = interleave(a, b)
            else:
                check(name == "fetch", "Unknown fixture")
                drive, levels, out = row
                key = f"{levels:04b}"
            groups[key][drive] = out & 1
        check(sum(map(len, groups.values())) == len(source), "Duplicate input")
        keys = sorted(
            k for k, g in groups.items() if p.SOURCES[name][2] not in g and len(set(g.values())) == 2
        )
        yield name, len(keys), [(k, groups[k]) for k in sorted(set(keys[:1] + keys[-1:]))]


def make_vcd(name, panel, drive, project):
    """Encode the original RTL sweep row. Only pre-edge levels are observed."""
    cfg = json.loads(project.read_bytes())
    reset = cfg["reset"]["signal"]
    active = cfg["reset"]["active"]
    levels = p.inputs(name, drive)
    columns = cfg["observed"]
    for i, pin in enumerate(columns):
        seq = panel[i :: len(columns)]
        check(levels.setdefault(pin, seq) == seq, "Panel disagrees with input")
    lines = ["$timescale 1ps $end", "$scope module bench $end", "$scope module scope $end"]
    pins = list(levels)
    for i, k in enumerate(["clk", reset, *pins]):
        lines.append(f"$var wire 1 v{i} {k} $end")
    lines += [
        "$upscope $end",
        "$upscope $end",
        "$enddefinitions $end",
        "#0",
        "0v0",
        f"{active}v1",
        *(f"0v{i + 2}" for i in range(len(pins))),
        "#5000",
        "1v0",
    ]
    for t in range(p.SOURCES[name][1]):
        lines.extend([f"#{(t + 1) * 10000}", "0v0", f"{1 - active}v1"])
        lines.extend(f"{levels[pin][t]}v{i + 2}" for i, pin in enumerate(pins))
        lines.extend([f"#{15000 + 10000 * t}", "1v0"])
    return ("\n".join(lines) + "\n").encode()


def run(folder, key, name, drives, ref, panel=None):
    item = p.receipt(name)["conditions"][p.PROFILES[name if panel else key][1]]
    original = [s for s in item["cmd"][1:] if s != "--frontier"]
    args = [s.replace("build/" + name + "/", str(folder / name) + "/") for s in original]
    target = p.SOURCES[name][2]
    if panel:
        target = min(drives)
        wave = folder / (key + ".vcd")
        wave.write_bytes(make_vcd(name, panel, target, Path(args[1])))
        args[2] = str(wave)
    menu = p.columns(item, name)
    here = p.word(name, target, menu)
    rows = {}
    for d, event in drives.items():
        check(rows.setdefault(p.word(name, d, menu), event) == event, "Ambiguous answer vector")
    gold = optimum(rows, here, len(menu)) if panel else ref[key]["reference"]
    cap = gold["frontier"][0][0]
    best = gold["least_total_at_minimax"]
    result = {
        "panel": panel,
        "drive": target,
        "capture": p.sha(Path(args[2]).read_bytes()),
        "vectors": len(rows),
        "event_vectors": sum(rows.values()),
        "cap": cap,
        "minimum": best,
    }
    dest = folder / ("uniform-" + key)

    def invoke(tail, measure=False):
        cmd = [sys.executable, "-B", p.ROOT / "ww", *args, "--uniform", *tail]
        if measure:
            cmd = ["/usr/bin/time", "-f", "%M", "-o", folder / "usage", *cmd]
        return subprocess.run(
            cmd,
            env={**os.environ, "PYTHONHASHSEED": "0"},
            check=False,
            capture_output=True,
            cwd=p.ROOT,
            timeout=600,
        )

    start = time.monotonic()
    job = invoke(["-o", dest], sys.platform == "linux")
    result["ms"] = round(1000 * (time.monotonic() - start))
    if sys.platform == "linux":
        result["rss_kib"] = int((folder / "usage").read_text().splitlines()[-1])
    if job.returncode:
        return {**result, "error": job.stderr.decode()[-500:], "exit": job.returncode}
    report = json.loads(job.stdout)
    check(report["proof"] == "rattle", "Expected a native result")
    raw = invoke(["--replay", dest])
    check(not raw.returncode and raw.stdout == job.stdout, f"Replay failed for {key}")
    for label, x in [("initial", report), ("uniform", report["uniform"])]:
        path = replay(x["tree"], rows, here, len(menu))
        check(
            path["path"] == x["path"] and len(path["path"]) == x["spent"], "Mismatch on selected drive"
        )
        check(path["worst"] == cap, "Worst cost changed")
        result[label] = path
    u = report["uniform"]
    check(
        (u["total"], u["worst"], u["vectors"], u["event_vectors"])
        == (best, cap, len(rows), sum(rows.values())),
        "Wrong cost, cap or word count",
    )
    check(
        u["original_total"] == result["initial"]["total"] and result["uniform"]["total"] == best,
        "Disagreement with exhaustive reference",
    )
    return {
        **result,
        "tree": u["tree"],
        "bounds": u["bounds"],
        "questions": report["questions"],
        "bytes": (dest / "closed.ww").stat().st_size,
        "table_bytes": (dest / "uniform.json").stat().st_size,
        "transcript": p.sha((dest / "closed.ww").read_bytes()),
        "replay": True,
    }


def study():
    ref = p.load("policies.json")
    with tempfile.TemporaryDirectory(prefix="ww-mean-") as tmp:
        folder = Path(tmp)
        tables = {}
        domains = p.cases(folder, tables)
        cases = {k: run(folder, k, name, domains[k], ref) for k, (name, _) in p.PROFILES.items()}
        counts = {}
        for name, count, selected in candidates(tables):
            counts[name] = count
            for i, (panel, drives) in enumerate(selected):
                key = f"{name}-{i + 1}"
                cases[key] = run(folder, key, name, drives, ref, panel)
    return {"eligible_alternatives": counts, "cases": cases}


def stable(data):
    return {
        **data,
        "cases": {
            k: {f: v for f, v in x.items() if f not in ("ms", "rss_kib")}
            for k, x in data["cases"].items()
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="compare stable results and all replay hashes"
    )
    args = parser.parse_args()
    result = study()
    print(json.dumps(result, sort_keys=True, indent=2))
    if args.check:
        check(all(r.get("replay") for r in result["cases"].values()), "An experiment did not finish")
        check(stable(result) == stable(p.load("averages.json")), "Uniform policy results changed")
