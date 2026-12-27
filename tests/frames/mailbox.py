"""Independent finite reference, byte corruptions and RTL checks for the mailbox."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from hashlib import sha256
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ARCHIVE = ROOT / "docs/evidence/mailbox"
DUT = ROOT / "src/wirewitness/examples/mailbox.sv"
TRANSCRIPT = "90ef8104d79815ea68f6ca8086e28706fac798084e50d3e5afba964d6a957b0c"
EDITS = (
    ("price", 1629, b"2", b"1"),
    ("witness", 1850, b"0", b"1"),
    ("root", 1902, b"1", b"0"),
)


def require(test, reason):
    if not test:
        raise ValueError(reason)


def versions(raw):
    require(sha256(raw).hexdigest() == TRANSCRIPT, "Unexpected example bytes")
    yield "original", raw
    for field, offset, old, new in EDITS:
        require(raw[offset : offset + 1] == old, f"Unexpected {field} byte")
        yield field, raw[:offset] + new + raw[offset + 1 :]


def evaluate(bits, gates):
    values = list(bits)
    for i, j in gates:
        values.append(1 - (values[i] & values[j]))
    return values


def inspect(data):
    """Independently inspect only the fifth question in this fixed, pinned layout."""
    q = [int(word) for word in data.splitlines()[5].split()]
    require(q[:5] == [0, 0, 513, 4, 2] and q[6:8] == [14, 5], "Unexpected joint frame")
    source = list(zip(q[8:18:2], q[9:18:2], strict=True))
    require(
        q[18:38] == [1, 18, 2, 2, 5, 1, 3, 1, 4, 1, 15, 8, 6, 7, 8, 9, 10, 11, 12, 13],
        "Unexpected probes",
    )
    require(q[120:125] == [1, 1, 0, 0, 5], "Unexpected plan")
    detector = list(zip(q[125:135:2], q[126:135:2], strict=True))
    costs = [q[i] for i in (90, 88, 86, 84)]
    require(costs == [1, 1, 4, 8], "Unexpected prices")
    issues = []
    if q[5] != sum(cost * bit for cost, bit in zip(costs, q[120:124], strict=True)):
        issues.append("price")
    for k in (55, 92):
        x, y = (evaluate(q[i : i + 14], source) for i in (k, k + 14))
        if (x[18], y[18]) != (1, 0):
            issues.append("witness")
    wrong = 0
    for bits in product((0, 1), repeat=12):
        p = evaluate([0, 1, *bits], source)
        require(p[18] == (p[2] and p[3] and not p[4]), "Changed mailbox behavior")
        if evaluate([0, 1, p[2], p[5], p[3], p[4]], detector)[q[135]] != p[18]:
            wrong += 1
    if wrong:
        issues.append("root")
    return issues, wrong


def menus():
    """Group by equal observations, with no use of the emitted circuits."""
    exact = []
    for include in product((0, 1), repeat=4):
        outcomes = {}
        for put, full, take, ack, *bus in product((0, 1), repeat=12):
            event = put and full and not take
            signals = (full, take, not full or take, tuple(bus))
            word = (put, ack, *(v for v, b in zip(signals, include, strict=True) if b))
            if outcomes.setdefault(word, event) != event:
                break
        else:
            price = sum(n * b for n, b in zip((1, 1, 4, 8), include, strict=True))
            exact.append((price, include))
    require(len(exact) == 10, "Expected ten exact menus")
    require([p for c, p in exact if c <= 2] == [(1, 1, 0, 0)], "Unexpected affordable choice")
    return sorted(exact)


def simulate(directory):
    """Exhaust the DUT registers, data input, control inputs, clear and old sticky."""
    source = (ARCHIVE / "monitor.sv").read_text()
    cases = (
        ("good", source, "PASS 4194304 transitions, 262144 alarms"),
        ("tap", source.replace("~probe[2]", "~probe[1]"), "Pre-edge disagreement"),
        (
            "clear",
            source.replace("if (clear) sticky <= 1'b0", "if (clear) sticky <= 1'b1"),
            "Sticky disagreement",
        ),
    )
    output = directory / "check.vvp"
    monitor = directory / "monitor.sv"
    for name, code, expected in cases:
        monitor.write_text(code)
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                "-s",
                "mailbox_check",
                "-o",
                output,
                DUT,
                monitor,
                HERE / "mailbox.sv",
            ],
            check=True,
            timeout=90,
        )
        run = subprocess.run(
            ["vvp", output], capture_output=True, text=True, check=False, timeout=1800
        )
        log = run.stdout + run.stderr
        require((run.returncode == 0) == (name == "good") and expected in log, f"{name} {log[:1000]}")
        print(name, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, help="also test the native silent Rattle process")
    parser.add_argument("--rtl", action="store_true", help="also run Icarus on the exported monitor")
    parser.add_argument("--bundle", type=Path, help="compare fresh transcript and monitor bytes")
    args = parser.parse_args()
    if args.binary and sys.platform != "linux":
        parser.error("Use the native binary on Linux x86-64")
    if args.bundle:
        for name in ("closed.ww", "monitor.sv"):
            require(
                (ARCHIVE / name).read_bytes() == (args.bundle / name).read_bytes(), f"Changed {name}"
            )
    for name, raw in versions((ARCHIVE / "closed.ww").read_bytes()):
        issues, wrong = inspect(raw)
        expected = [] if name == "original" else [name]
        require(issues == expected and wrong == (512 if name == "root" else 0), f"{name} {issues}")
        if args.binary:
            run = subprocess.run(
                [args.binary.resolve()], input=raw, capture_output=True, timeout=30, check=False
            )
            require(
                run.returncode == len(expected) and not run.stdout and not run.stderr,
                f"{name} checker status {run.returncode}",
            )
        print(name, sha256(raw).hexdigest(), wrong, "detector disagreements")
    print("Exact menus by price", json.dumps(menus()))
    if args.binary:
        print("Rattle accepted the original and rejected the three one-byte changes")
    if args.rtl:
        with tempfile.TemporaryDirectory(prefix="ww-mailbox-") as folder:
            simulate(Path(folder))


if __name__ == "__main__":
    main()
