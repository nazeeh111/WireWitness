"""Compare exact single-acquisition explanations on decoded, tap-consistent captures.

The WireWitness host includes matrix preparation and output conversion.
No timed method opens a VCD, executes a checker, or synthesizes hardware.
Each measurement uses a fresh process. See the protocol in the README.
"""

import argparse
import gc
import hashlib
import json
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path


def rescan(rows, ages, delay, history):
    """Try every known bit. On each trial read all flags until a contradiction.

    Marks, Valid and Known are binary here. Data, Alarm and Sticky can be
    missing. Each source is independent. Its true bit must fit every marked
    observation, including one behind a mark we have just changed.
    """
    table = [[list(word) for word in row] for row in rows]
    n = len(rows)

    def readings(u):
        marked = False
        possible = {"0", "1"} if u >= 0 else {"0"}
        for bit, age in enumerate(ages):
            i = u + age
            if 0 <= i < n and table[i][0][bit] == "1":
                marked = True
                value = table[i][1][bit]
                if value in "01":
                    possible.intersection_update(value)
        return marked, possible

    def fits():
        sticky = {"0"}
        for t, (_, _, (valid, known, alarm, held)) in enumerate(table):
            u = t - delay
            due = u >= history
            if (valid == "1") != due:
                return False
            if held in "01":
                sticky.intersection_update(held)
                if not sticky:
                    return False
            marked, values = readings(u) if due else (False, None)
            if (known == "1") != marked:
                return False
            if not marked:
                values = {"0"}
            if alarm in "01":
                values.intersection_update(alarm)
            if not values:
                return False
            sticky = {max(p, a) for p in sticky for a in values}
        # Check all launches outside the reporting window too.
        return all(readings(u)[1] for u in range(-max(ages), n) if not history <= u < n - delay)

    options = set()
    for t, row in enumerate(table):
        for key, word in zip(("present", "probe", "report"), row, strict=True):
            for j, value in enumerate(word):
                if value in "01":
                    word[j] = "0" if value == "1" else "1"
                    if fits():
                        options.add((t, key, 3 - j if key == "report" else j))
                    word[j] = value
    return options


def subject(case, n, reader):
    if case == "filter":
        return reader(), (0, 127, 31), 127, 7
    if case == "two":
        wrong = ("1", "0", "0100")
        rows = [wrong] + [("1", "0", "1100")] * (n - 2) + [wrong]
    else:
        first = "11xx" if case == "hidden" else "1100"
        rows = [("1", "0", first)] * (n - 1) + [("1", "0", "1101")]
    return rows, (0,), 0, 0


def expected(case, n):
    if case == "filter":
        return {(45, "present", 2), (141, "present", 1), (141, "report", 2)}
    if case == "two":
        return set()
    options = {(n - 1, "report", 0)}
    if case == "hidden":
        options.update((t, "probe", 0) for t in range(n - 1))
    return options


def peak():
    n = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return n if sys.platform == "darwin" else n * 1024


def digest(obj):
    return hashlib.sha256(json.dumps(obj, separators=(",", ":")).encode()).hexdigest()


def measure(case, n, method):
    root = next(
        p for p in Path(__file__).resolve().parents if (p / "tests/test_single_flips.py").is_file()
    )
    sys.path[:0] = [str(root / "tests"), str(root / "src")]
    from test_single_flips import actual, parallel, recorded_rows

    execute = {"host": actual, "parallel": parallel, "rescan": rescan}[method]
    rows, ages, delay, history = subject(case, n, recorded_rows)
    if len(rows) != n or any(set(m + f[:2]) - set("01") for m, _, f in rows):
        raise ValueError("Unexpected fixture size, mark or report type")
    if method == "parallel" and any(set(f) - set("01") for _, _, f in rows):
        raise ValueError("Parallel reference needs binary flags")
    gc.collect()
    before = peak()
    wall, cpu = time.perf_counter_ns(), time.process_time_ns()
    result = execute(rows, ages, delay, history)
    elapsed = {
        "cpu_ns": time.process_time_ns() - cpu,
        "wall_ns": time.perf_counter_ns() - wall,
        "peak_bytes": peak(),
        "prior_peak_bytes": before,
    }
    if result != expected(case, n):
        raise AssertionError((case, n, method, "wrong set of single edits"))
    return {
        "input": digest((rows, ages, delay, history)),
        "eligible_bits": sum(c in "01" for row in rows for word in row for c in word),
        "options": len(result),
        "set_sha256": digest(sorted(result)),
        "measurement": elapsed,
    }


def methods_for(case, n, quick):
    methods = ["host"]
    if case != "hidden" and n <= 4096:
        methods.append("parallel")
    if n <= 256 or (case == "filter" and not quick):
        methods.append("rescan")
    return methods


def study(case, n, repeats, quick):
    methods = methods_for(case, n, quick)
    runs = {key: [] for key in methods}
    seen = None
    for i in range(repeats):
        for method in methods:
            cmd = [sys.executable, "-B", __file__, "--trial", case, str(n), method]
            report = json.loads(subprocess.check_output(cmd, timeout=180))
            runs[method].append(report.pop("measurement"))
            if seen is not None and seen != report:
                raise AssertionError("Input or candidate sets differ across trials")
            seen = report
        methods = methods[1:] + methods[:1]
    return {"case": case, "edges": n, **seen, "runs": runs}


def audit(path):
    """Recompute the clock, lane and candidate sets bound by the published data."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    from test_single_flips import recorded_rows

    data = json.loads(path.read_text())
    if data["quick"] or data["repeat"] != 5:
        raise ValueError("Expected five full trials")
    for record, (name, n) in zip(data["cases"], profiles(False), strict=True):
        rows, ages, delay, history = subject(name, n, recorded_rows)
        answers = expected(name, n)
        if (
            (record["case"], record["edges"]) != (name, n)
            or record["input"] != digest((rows, ages, delay, history))
            or record["set_sha256"] != digest(sorted(answers))
            or record["options"] != len(answers)
            or record["eligible_bits"] != sum(c in "01" for row in rows for w in row for c in w)
            or set(record["runs"]) != set(methods_for(name, n, False))
        ):
            raise ValueError(f"Changed subject or answer on {name} {n}")
        for runs in record["runs"].values():
            if len(runs) != data["repeat"] or any(
                not (
                    r["wall_ns"] > 0
                    and r["cpu_ns"] > 0
                    and r["peak_bytes"] >= r["prior_peak_bytes"] > 0
                )
                for r in runs
            ):
                raise ValueError(f"Missing measurements on {name} {n}")
    print("Checked", len(data["cases"]), "input and output sets, methods and measurement fields")


def profiles(quick):
    sizes = (16,) if quick else (64, 256, 1024, 4096, 16384)
    return [("filter", 900)] + [(c, n) for c in ("late", "hidden", "two") for n in sizes]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trial", nargs=3, help=argparse.SUPPRESS)
    p.add_argument("--quick", action="store_true")
    p.add_argument("--audit", type=Path, help="check an existing five-run comparison without timing")
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.audit:
        if args.quick or args.out or args.trial:
            p.error("Use --audit alone")
        audit(args.audit)
        return
    if args.trial:
        case, n, method = args.trial
        print(json.dumps(measure(case, int(n), method)))
        return
    if not 1 <= args.repeat <= 20 or (args.out and args.out.exists()):
        p.error("Choose 1 to 20 repeats and a fresh output path")
    cases = profiles(args.quick)
    result = {
        "python": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
        "quick": args.quick,
        "repeat": args.repeat,
        "cases": [study(c, n, args.repeat, args.quick) for c, n in cases],
    }
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        with args.out.open("x") as f:
            f.write(text + "\n")
    else:
        print(text)


if __name__ == "__main__":
    main()
