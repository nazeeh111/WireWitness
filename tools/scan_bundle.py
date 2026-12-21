"""Load a scan directory for independent proof of its projected table and timeline.

Only finite numbers, booleans and a closed verdict vocabulary enter AnTT.
Input labels and paths are never interpolated into the proof source.
"""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

from deps import ROOT
from scan_export import (
    MAX_BITS,
    MAX_EDGES,
    MAX_SAMPLES,
    MAX_STATES,
    MAX_VOLUME,
    bounded,
    expect,
    terms,
)

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.capture import validate
from wirewitness.common import canonical, digest, parse_json
from wirewitness.engine import read_files, read_record

COLUMNS = (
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
)
VERDICTS = {"clear", "failure", "inconsistent", "ambiguous"}


def table(scan, report):
    expect(
        scan["format"] == report["format"] == "wirewitness.scan/1"
        and "independent" not in scan["plant"]
        and "transfer_pins" not in scan
        and "independent_inputs" not in report,
        "This AnTT exporter needs an explicit scan (format 1). "
        "Use ww scan --replay for symbolic input bundles.",
    )
    labels = scan["signals"]
    expect(
        isinstance(labels, list)
        and 0 < len(labels) <= MAX_BITS
        and all(isinstance(k, str) and k for k in labels)
        and len(set(labels)) == len(labels)
        and labels == report["signals"],
        "Invalid signal order or count",
    )
    plant = scan["plant"]
    states = plant["domain"]["rows"]
    inputs = plant["inputs"]
    moves = plant["moves"]
    expect(isinstance(inputs, list) and len(inputs) <= 512, "Malformed move support")
    expect(
        isinstance(states, list) and 0 < len(states) <= MAX_STATES,
        f"Choose a scan with 1 to {MAX_STATES} states",
    )
    expect(
        isinstance(moves, list) and 0 < len(moves) <= MAX_EDGES,
        f"Choose a scan with 1 to {MAX_EDGES} edges",
    )
    size, width = len(states), len(labels)
    expect(
        canonical([size, len(moves)]) == canonical([report["states"], report["moves"]]),
        "Different plant dimensions",
    )
    n = report["samples"]
    expect(bounded(n, MAX_SAMPLES + 1) and n > 0, f"Choose a scan with 1 to {MAX_SAMPLES} samples")
    expect(
        n * width * size * len(moves) <= MAX_VOLUME,
        f"Reduce samples × bits × states × edges to at most {MAX_VOLUME}",
    )
    reset = 0
    for i, row in enumerate(states):
        if row["parent"] is None:
            reset |= 1 << i
        else:
            expect(bounded(row["parent"], i), "Invalid predecessor in state domain")
    entry = scan["initial"]
    expect(
        report["anchor"] in ("reset", "reachable")
        and bounded(entry, 1 << size)
        and entry == (reset if report["anchor"] == "reset" else (1 << size) - 1),
        "Wrong initial state mask",
    )
    bounds = (size, 1 << width, 2, size, 1 << len(inputs))
    previous = []
    for move in moves:
        expect(
            isinstance(move, list)
            and len(move) == 5
            and all(bounded(x, m) for x, m in zip(move, bounds, strict=True))
            and previous < move[:4],
            "Invalid, duplicate or unordered control edge",
        )
        previous = move[:4]
    return size, width, moves, entry


def timeline(raw, report, width):
    reader = csv.DictReader(io.StringIO(raw.decode("ascii")), strict=True)
    expect(reader.fieldnames == list(COLUMNS), "Wrong scan timeline header")
    n = report["samples"]
    conflict = report["first_conflict"]
    expect(conflict is None or bounded(conflict, n), "Conflict index outside trace")
    expect(
        report["status"] == ("compatible" if conflict is None else "inconsistent"), "Wrong scan status"
    )
    rows, samples = [], []
    last = -1
    for i, row in enumerate(reader):
        expect(i < n and None not in row and None not in row.values(), "Malformed or extra scan row")
        for name in COLUMNS:
            x = row[name]
            if name in ("online", "verdict"):
                expect(x in VERDICTS, "Unknown verdict")
            elif name in ("known_mask", "observed_word"):
                v = int(x, 16)
                expect(hex(v) == x and bounded(v, 1 << width), "Noncanonical or oversized sample word")
                row[name] = v
            elif not x and name not in ("sample", "time"):
                row[name] = None
            else:
                v = int(x)
                expect(
                    v >= 0 and str(v) == x and (name == "time" or v <= n), "Invalid scan coordinate"
                )
                row[name] = v
        expect(row["sample"] == i and row["time"] > last, "Non-monotone sample or timestamp")
        last = row["time"]
        mask, value = row["known_mask"], row["observed_word"]
        expect(value & ~mask == 0, "Recorded value contains an unknown bit")
        expect((row["verdict"] == "inconsistent") == (conflict is not None), "Wrong row status")
        expect(
            (row["delay"] is not None) == (row["verdict"] in ("clear", "failure")),
            "Missing or extraneous verdict delay",
        )
        if conflict is None:
            for key in ("clear_end", "failure_end"):
                expect(row[key] is not None and i <= row[key] <= n, "Invalid exclusive horizon")
        samples.append((mask, value))
        rows.append(row)
    expect(len(rows) == n, "Incomplete scan timeline")
    focus = report["focus"]
    target = focus["sample"]
    expect(bounded(target, n), "Invalid focus sample")
    expect(
        all(canonical(focus[key]) == canonical(rows[target][key]) for key in COLUMNS[:6]),
        "Focus and timeline disagree",
    )
    return samples, rows, conflict, target


def citations(scan, report, rows):
    # A valid opposed pair exists precisely when the selected sample
    # was ambiguous online and the complete capture has a history.
    detail, focus = scan["detail"], report["focus"]
    target = focus["sample"]
    if report["first_conflict"] is not None or focus["online"] != "ambiguous":
        expect(
            detail is None
            and focus["opposed_through"] is None
            and focus["single_reads"] is None
            and focus["nearest"] == [],
            "Unexpected opposition explanation",
        )
        return None
    expect(isinstance(detail, dict), "Missing opposing histories")
    n = detail["end"]
    expect(
        bounded(n, len(rows) + 1)
        and target < n
        and canonical(detail["target"]) == canonical(target)
        and canonical(focus["opposed_through"]) == canonical(n - 1),
        "Invalid opposing prefix",
    )
    for side in ("clear", "failure"):
        ids = detail[side]
        expect(
            isinstance(ids, list) and len(ids) == n and all(bounded(j, report["moves"]) for j in ids),
            "Invalid cited edge sequence",
        )
    total = detail["single_reads"]
    labels = scan["signals"]
    offers = detail["nearest"]
    expect(
        bounded(total, n * len(labels) + 1)
        and canonical(total) == canonical(focus["single_reads"])
        and isinstance(offers, list)
        and len(offers) == min(32, total),
        "Wrong reading count",
    )
    visible = []
    order = []
    for x in offers:
        at, pin, d = x["sample"], x["pin"], x["failure_if"]
        expect(
            bounded(at, n) and bounded(pin, len(labels)) and bounded(d, 2), "Bad recommended reading"
        )
        visible.append({"sample": at, "signal": labels[pin], "failure_if": d})
        order.append((abs(at - target), at, pin))
    expect(
        order == sorted(set(order)) and canonical(visible) == canonical(focus["nearest"]),
        "Reading order or reported polarity differs",
    )
    return detail


def source(path: Path):
    """Validate framing, bind all evidence bytes, and emit the semantic claims."""
    manifest = path / "manifest.json"
    expect(
        manifest.is_file() and not manifest.is_symlink() and manifest.stat().st_size <= 1024**2,
        "Expected a WireWitness scan bundle",
    )
    raw = manifest.read_bytes()
    try:
        binding = parse_json(raw.decode())["binding"]
        files = read_files(path, binding)
        names = ("scan.json", "timeline.csv", "report.json")
        expect(all(len(files[n]) <= 2 * 1024**2 for n in names), "Oversized scan evidence")
        scan = read_record(files, "scan.json")
        report = read_record(files, "report.json")
        info = table(scan, report)
        samples, answers, conflict, target = timeline(files["timeline.csv"], report, info[1])
        detail = citations(scan, report, answers)
        settings = report["settings"]
        validate(settings)
        expect(
            canonical(report["binding"]) == canonical(binding)
            and binding["scan"]
            in {digest(canonical([settings, report["anchor"], t])) for t in (target, None)},
            "Inconsistent sampling or focus binding",
        )
        text, claims = terms(*info, samples, answers, conflict, target, detail)
        inputs = {k: digest(files[k]) for k in names}
        inputs["manifest.json"] = digest(raw)
        return (ROOT / "theory/hindsight/Lib.antt").read_text() + "\n" + text, claims, inputs
    except (IndexError, TypeError, KeyError, AttributeError, csv.Error) as exc:
        raise ValueError("Malformed scan bundle") from exc
