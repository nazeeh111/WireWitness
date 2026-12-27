#!/usr/bin/env python3
"""Quote the installed filter's two public VCDs as literal inputs to AnTT.

This is a reproducible subject for one published circuit. The dedicated
reader checks the Icarus layout. Run tools/check_scan.py for separate
native replay of the scan and monitor, plus simulation of all four histories.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import tempfile
from pathlib import Path

from allocation_lab import ROOT, unpack
from allocation_quote import verify
from check_access_quote import stage_libraries
from check_scheduled_quote import LIBRARIES as SCHEDULED
from deps import check_source
from flag_cases import CASES, MONITOR, NAME, SCAN, recording_edges, sources

from wirewitness.common import digest, parse_json
from wirewitness.spec import require

PAGE = ROOT / "docs/scan.html"
THEORY = ROOT / "theory/flagscan"
IMPORTS = {
    **SCHEDULED,
    **{
        f"{name}/src/Lib.antt": f"theory/{name}/Lib.antt"
        for name in (
            "lags",
            "erasures",
            "stepped",
            "ternary",
            "masked",
            "qualified",
            "flagscan",
            "arrivals",
        )
    },
}
LOCAL = [
    "indexed",
    "hidden",
    "original",
    "altered",
    "known-alone",
    "direct-alone",
    "middle-alone",
    "late-alone",
    "direct-known",
    "certificate",
    "literal",
    "forced",
    "necessary",
    "exclusion-literal",
]


RECORDING = [
    "raw-at",
    "shifted",
    "aligned",
    "event-at",
    "band-at",
    "postponed",
    "sticky-at",
    "reset-at",
    "changed-at",
    "row-at",
    "prehistory",
    "sound",
    "literal",
    "pin-at",
    "realize",
    "add-at",
    "repairs",
]


def sample(page=PAGE):
    """Read the VCDs, independently of the reported verdict or predicted flag words."""
    data, items = unpack(
        page, NAME, sources(), MONITOR, extra={f"{k}/{f}" for k in CASES for f in SCAN}
    )
    report = parse_json(items["evidence/report.json"].decode())
    require(
        [(p["index"], p["age"], p["net"]) for p in report["pins"]]
        == [(0, 0, "filter_i"), (1, 127, "stored_vector_q[126]"), (2, 31, "stored_vector_q[30]")]
        and (report["history"], report["delay"], report["first_due"]) == (7, 127, 134),
        "Different physical pin order or schedule",
    )
    traces = []
    inputs = {
        "archive": data["downloads"][NAME]["sha256"],
        "monitor": digest(items["evidence/monitor.sv"]),
        "qualification": digest(items["evidence/qualification.json"]),
    }
    for key in CASES:
        raw = items[key + ".vcd"]
        timeline = items[key + "/timeline.csv"]
        edges = list(recording_edges(raw))
        require(
            len(edges) == 901 and all(set(r[2] + r[4]) <= set("01") for r in edges[1:]),
            "Expected 901 samples and binary active marks and flags",
        )
        saved = csv.DictReader(io.StringIO(timeline.decode()))
        require(
            [(int(row["sample"]), row["time"], row["reported_flags"]) for row in saved]
            == [(i, r[0], r[4]) for i, r in enumerate(edges[1:])],
            "Timeline does not match pre-edge sampling",
        )
        inputs[key] = {"capture": digest(raw), "timeline": digest(timeline)}
        traces.append(edges)
    good, bad = traces
    require(
        good[0][1] == "0"
        and all(r[1] == "1" for r in good[1:])
        and all(a[:4] == b[:4] for a, b in zip(good, bad, strict=True))
        and good[0] == bad[0],
        "Expected identical inputs and a single sampled reset",
    )
    return good, bad, inputs


def numeral(k):
    """Use the ordinary inductive naturals for the sparse proof."""
    if not k:
        return "zero"
    op, prev = ("suc", k - 1) if k % 2 else ("twice", k // 2)
    return op + " " + ("(" + numeral(prev) + ")" if prev else "zero")


def sparse(good, bad):
    def bits(s):
        names = {"0": "bit false", "1": "bit true", "x": "star", "z": "star"}
        return "(" + ", ".join(names[c] for c in s) + ")"

    def frame(i):
        _, _, mark, data, _ = good[i + 1]
        return f"({numeral(i)}, {bits(mark)}, {bits(data)})"

    return {
        "DIRECT": frame(14),
        "MIDDLE": frame(45),
        "LATE": frame(141),
        "GOOD": bits(good[142][4]),
        "BAD": bits(bad[142][4]),
    }


def packed(good, bad):
    # One bit per sample, no alignment, precomputed results or sticky predictions.
    def column(rows, field, bit, symbol="1"):
        return sum((r[field][-1 - bit] == symbol) << i for i, r in enumerate(rows))

    def flags(rows):
        return tuple(column(rows[1:], 4, j) for j in (3, 2, 1, 0))

    def term(value):
        if isinstance(value, tuple):
            return "(" + ", ".join(map(term, value)) + ")"
        return str(value)

    active = good[1:]
    lanes = tuple(
        (column(active, 2, j), column(active, 3, j, "0"), column(active, 3, j)) for j in range(3)
    )
    return {
        "RESET": term(column(good, 1, 0)),
        "LANES": term(lanes),
        "GOOD": term(flags(good)),
        "BAD": term(flags(bad)),
    }


def source(*, whole=False):
    good, bad, inputs = sample()
    terms = packed(good, bad) if whole else sparse(good, bad)
    text = (THEORY / ("Recording.antt" if whole else "Deadline.antt")).read_text()
    for key, term in terms.items():
        token = "@" + key + "@"
        occurrences = 2 if not whole and key == "GOOD" else 3
        require(text.count(token) == occurrences, "Missing or extra sampled term")
        text = text.replace(token, term)
    return text, RECORDING if whole else LOCAL, inputs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner")
    p.add_argument(
        "--all-edges", action="store_true", help="check all 900 flag words using native nat"
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--out", type=Path)
    mode.add_argument("--emit", type=Path, help="only stage the unchecked AnTT project")
    args = p.parse_args()

    def subject():
        return source(whole=args.all_edges)

    libraries, extensions = ({}, ("nat",)) if args.all_edges else (IMPORTS, ())
    path = args.out or args.emit
    if path and (path.exists() or path.is_symlink()):
        p.error("Choose a fresh path")
    if args.emit:
        upstream = args.upstream.resolve()
        check_source(upstream)
        text, claims, _ = subject()
        args.emit.mkdir(parents=True)
        stage_libraries(args.emit.resolve(), upstream, text, libraries, extensions=extensions)
        print(f"Staged {len(claims)} unchecked claims in {args.emit}/certificate")
        return
    with tempfile.TemporaryDirectory(prefix="ww-flags-") as tmp:
        receipt = verify(args, Path(tmp), subject, libraries, extensions)
    result = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x") as f:
            f.write(result + "\n")
    print(result)


if __name__ == "__main__":
    main()
