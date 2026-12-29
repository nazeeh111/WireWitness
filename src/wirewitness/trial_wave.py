"""Compare a browser +waves Icarus VCD with the original evidence/report.json.

Use the generated bench's 1 ps timebase and predetermined sampling phases.
The schedule is trusted independently. Never take an expected value from the dump.
"""

import json
import re
from itertools import tee
from pathlib import Path

from . import capture
from .common import Error, digest, parse_json
from .spec import ID, integer, nets, require


class Difference(Error):
    """The first discrepancy against the saved observation schedule."""

    def __init__(self, edge, phase, tick, signal, expected, got):
        self.fields = {
            "edge": edge,
            "phase": phase,
            "tick_ps": tick,
            "signal": signal,
            "expected": expected,
            "observed": got,
        }
        super().__init__(
            f"edge={edge} phase={phase} tick={tick} pin={signal} expected={expected} got={got}"
        )


class Mismatch(Difference):
    """A scheduled, enabled, binary response differs from the saved report."""


class Omitted(Difference):
    """The scheduled read was disabled in the exported experiment."""


def schedule(r):
    require(isinstance(r, dict) and r.get("format") == "wirewitness.trial/1", "Need trial report.json")
    inputs = nets(r.get("inputs_lsb"), "trial inputs", capture=True)
    pins = nets(r.get("pins_lsb"), "probe names", capture=True)
    require(len(inputs) <= 512 and len(pins) <= 1024, "Oversized trial bus")
    reset = r["reset"]["signal"]
    require(isinstance(reset, str) and re.fullmatch(ID, reset), "Invalid reset name")
    active = integer(r["reset"]["active"], "active level", 0, 1)
    steps = r["steps"]
    size = integer(r["clocks"], "browser clocks", 1, 8192)
    require(isinstance(steps, list) and len(steps) == size and steps[0] is None, "Bad reset or length")
    reads = []
    sticky = 0
    for i, step in enumerate(steps, 1):
        if step is None:
            sticky = 0
            continue
        integer(step["drive"], "drive", 0, (1 << len(inputs)) - 1)
        integer(step["word"], "probe", 0, (1 << len(pins)) - 1)
        sticky |= integer(step["alarm"], "alarm", 0, 1)
        require(integer(step["sticky"], "sticky", 0, 1) == sticky, f"Bad sticky at edge {i}")
        for field, pin in (("raw", "alarm"), ("read", "sticky")):
            require(type(step[field]) is bool, "Invalid read enable")
            if step[field]:
                reads.append((i, pin))
    require(isinstance(r["readings"], list), "Bad readings")
    selected = [(integer(s["edge"], "edge", 1, size), s["signal"]) for s in r["readings"]]
    require(reads and reads == selected, "Bad readings")
    for name, pin in (("raw_edges", "alarm"), ("sticky_edges", "sticky")):
        require(
            isinstance(r[name], list)
            and all(type(i) is int for i in r[name])
            and r[name] == [i for i, p in reads if p == pin],
            f"Inconsistent {name}",
        )
    return inputs, max(1, len(pins)), reset, active


def channels(data, clock, reset, inputs, width, *, expected=True):
    require(0 < len(data) <= capture.MAX_BYTES, "Use a nonempty VCD of at most 32 MiB")
    tokens, metadata = tee(m.group() for m in re.finditer(r"\S+", data.decode("utf-8")))
    names, widths = capture.header(tokens)
    scales = []
    for tag in metadata:
        fields = capture.directive(metadata)
        if tag == "$timescale":
            scales.append("".join(fields))
        if tag == "$enddefinitions":
            break
    require(scales == ["1ps"], "Expected the browser harness with a 1 ps VCD timescale")
    require(re.fullmatch(ID, clock), "Use the bare trial clock port name")
    levels = [
        clock,
        reset,
        *inputs,
        "ww_valid",
        "ww_alarm",
        "ww_sticky",
        "ww_sample_alarm",
        "ww_sample_sticky",
    ]
    # Annotation values never enter diagnosis. A declaration is still
    # part of the channel layout and must not share a measurement bit.
    annotations = ("ww_expected_alarm", "ww_expected_sticky")
    levels.extend(k for k in annotations if expected or "ww_trial." + k in names)
    expect = {k: 1 for k in levels}
    expect.update(ww_sample_number=32, ww_probe_word=width)
    require(len(expect) == len(levels) + 2, "Signal name collision")
    refs = {}
    seen = set()
    for name, n in expect.items():
        src = capture.resolve(names, "ww_trial." + name)
        require(len(src) == n, f"Wrong width for {name}")
        require(seen.isdisjoint(src), f"Aliased VCD bit at {name}")
        seen.update(src)
        refs[name] = list(reversed(src))  # Value strings are MSB first.
    needed = {k for k, _ in seen}
    require(not any(v.nonlevel and v.key in needed for v in names.values()), "Not a logic level")
    if not expected:
        for k in annotations:
            refs.pop(k, None)
        needed = {key for src in refs.values() for key, _ in src}
    return refs, iter(capture.changes(tokens, widths, needed))


def replay(report, data, clock="clk", *, audit_fault=None):
    """Compare enabled observations with a trusted original schedule.

    The lab regression additionally checks all unselected responses
    against a known faulty truth table. This mode issues no verdict.
    """
    _scan(report, data, clock, audit_fault=audit_fault)
    if audit_fault is not None:
        return None
    return f"MATCH edges={report['clocks']} reads={len(report['readings'])}"


def measurements(report, data, clock="clk"):
    """Return enabled binary readings and the tick of a terminal mismatch, if any.

    Omitted sites contribute nothing. Only a real mismatch at the exact
    final timestamp can end a partial drive, as in the Icarus harness.
    """
    rows = []
    stop = _scan(report, data, clock, measured=rows)
    return rows, stop


def _scan(report, data, clock, *, audit_fault=None, measured=None):
    inputs, width, reset, active = schedule(report)
    refs, frames = channels(data, clock, reset, inputs, width, expected=measured is None)
    if audit_fault is not None:
        require(audit_fault in report["readings"], "Unknown omitted reading")
        omitted = audit_fault["edge"], audit_fault["signal"]
        flips = set(audit_fault["flips"])
    clk = refs[clock][0][0]
    held = {
        refs[name][0][0]
        for name in (
            reset,
            *inputs,
            "ww_sample_number",
            "ww_sample_alarm",
            "ww_sample_sticky",
            "ww_expected_alarm",
            "ww_expected_sticky",
        )
        if name in refs
    }
    # These are sampled at +4 ns. A change strictly before the +5 ns rise
    # would disconnect the sampled word from the one clocked by the monitor.
    setup = {refs[name][0][0] for name in ("ww_probe_word", "ww_valid", "ww_alarm")}
    values = {}
    pending = next(frames)
    last = -1
    changed = set()

    def get(name):
        return "".join(values[k][j] if k in values else "x" for k, j in refs[name])

    def advance(tick, level=None):
        nonlocal pending, last
        changed.clear()
        while pending is not None and pending[0] <= tick:
            last, updates = pending
            wanted = [level] if last == tick and level is not None else []
            require(updates.get(clk, []) == wanted, f"Unexpected or unknown clock at tick {last}")
            for key, words in updates.items():
                if key in setup:
                    require(not 4000 < last % 10000 < 5000, f"Unstable pre-edge bus at tick {last}")
                if key in held:
                    require(last % 10000 == 0 and len(words) == 1, f"Unstable command at tick {last}")
                if measured is not None and last == tick and any(v != values.get(key) for v in words):
                    changed.add(key)
                values[key] = words[-1]
            pending = next(frames, None)
        require(pending is not None or last == tick, f"Truncated at tick {last}, need tick {tick}")
        if level is not None:
            require(last == tick, f"Missing clock transition at tick {tick}")

    def settled(name):
        # VCD provides no delta-cycle order relative to the bench sample.
        # The reader must not choose a convenient value from a race.
        require(all(k not in changed for k, _ in refs[name]), f"Unsettled {name} at {site}")

    def check(name, expected):
        settled(name)
        actual = get(name)
        require(actual == expected, f"{site} pin={name} expected={expected} got={actual}")

    def response(pin, enabled, wanted):
        mask = get("ww_sample_" + pin)
        got = get("ww_" + pin)
        detail = f"{site} pin={pin} expected={wanted} got={got}"
        if audit_fault is not None:
            enabled = enabled and (i, pin) != omitted
        phase, offset = ("pre", 4000) if pin == "alarm" else ("post", 6000)
        if enabled and mask == "0" and audit_fault is None:
            if measured is not None:
                return False
            raise Omitted(i, phase, base + offset, pin, wanted, got)
        require(mask == str(int(enabled)), f"{site} invalid {pin} read enable={mask}")
        if enabled:
            require(got in ("0", "1"), f"Unknown response {detail}")
            if measured is not None:
                settled("ww_" + pin)
                measured.append((i, pin, int(got)))
                if got != str(wanted):
                    # The browser's two discrepancy checks call $fatal
                    # immediately. A suffix cannot belong to this run.
                    require(
                        pending is None and last == base + offset,
                        f"Capture continues after the first mismatch at {site}",
                    )
                    return True
                return False
            if got != str(wanted):
                raise Mismatch(i, phase, base + offset, pin, wanted, got)
        return False

    latched = 0
    advance(0, "0")
    for i, step in enumerate(report["steps"], 1):
        base = (i - 1) * 10000
        clearing = step is None
        row = step or {"drive": 0, "alarm": 0, "sticky": 0, "raw": False, "read": False}
        site = f"edge={i} phase=pre tick={base + 4000}"
        advance(base + 4000)
        check("ww_sample_number", f"{i:032b}")
        check(reset, str(active if clearing else 1 - active))
        for j, name in enumerate(inputs):
            check(name, str(row["drive"] >> j & 1))
        check("ww_valid", str(int(not clearing)))
        if not clearing:
            check("ww_probe_word", f"{row['word']:0{width}b}")
        if measured is None:
            check("ww_expected_alarm", str(row["alarm"]))
            check("ww_expected_sticky", str(row["sticky"]))
        if audit_fault is not None:
            predicted = row["alarm"] ^ int(bool(step and row["word"] in flips))
            check("ww_alarm", str(predicted))
            latched = 0 if clearing else (latched | predicted)
        if response("alarm", row["raw"], row["alarm"]):
            return base + 4000

        advance(base + 5000, "1")
        site = f"edge={i} phase=post tick={base + 6000}"
        advance(base + 6000)
        if clearing:
            check("ww_sticky", "0")
        if audit_fault is not None:
            check("ww_sticky", str(latched))
        if response("sticky", row["read"], row["sticky"]):
            return base + 6000
        advance(base + 10000, "0")
    require(pending is None, "Extra data beyond the final falling edge")
    return None


def run(args):
    """This check never interprets a simulator output as a native certificate."""
    require(args.report.stat().st_size <= 8 << 20, "Use report.json of at most 8 MiB")
    raw = args.report.read_bytes()
    data = capture.read_bytes(args.vcd)
    report = parse_json(raw.decode())
    fields = {
        "format": "wirewitness.trial-wave/1",
        "scope": "simulation",
        "report_sha256": digest(raw),
        "vcd_sha256": digest(data),
        "clock": args.clock,
    }
    try:
        message = replay(report, data, args.clock)
        code = 0
        fields.update(status="match", clocks=report["clocks"], readings=len(report["readings"]))
    except Difference as exc:
        code = 2 if isinstance(exc, Omitted) else 1
        status = "omitted" if code == 2 else "mismatch"
        fields.update(status=status, **exc.fields)
        message = f"{status.upper()} {exc}"
    except (KeyError, TypeError, IndexError, StopIteration) as exc:
        raise Error("Malformed trial report or incomplete VCD") from exc
    print(json.dumps(fields, sort_keys=True) if args.json else message)
    return code


def add_parser(sub):
    p = sub.add_parser("trial-wave", help="compare a browser +waves VCD with a trusted trial schedule")
    p.set_defaults(run=run)
    p.add_argument("report", type=Path, help="original report.json from a replayed trial")
    p.add_argument("vcd", type=Path, help="trial.vcd produced by the exported experiment")
    p.add_argument("--clock", default="clk", help="clock port name from the project (default clk)")
    p.add_argument("--json", action="store_true", help="print a structured simulation result")
