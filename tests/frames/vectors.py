"""Regression frames for the Linux kernel. No native run is implied by importing this file."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

RIGHT = [1, 0, 0, 1, 1, 0, 0]
LEFT = [1, 0, 1, 1, 0, 0, 0]
HEAD = [2, 2, 2, 5, 1, 1, 1, 2, 3, 3, 0, 4, 5, 5, 6]
FIRST = [*HEAD, 0, *RIGHT]
END = [1, 0, 0, 0, 0, 0]
SEARCH = [*HEAD, 1, 31]
ECHO = b"1 0\n0\n1 1\n0\n0\n"
SINGLE = b"0\nCLOSED\n"
PAIR = ECHO + SINGLE
# The first question is x AND (y AND NOT y), whose right child needs a split.
# Ask the existing independent generators to reproduce every positive replay.
PAYMENT = [0, 1, 1, 3, 0, 0, 3, 3, 1]
HIDDEN = [0, 0, 0, 3, 1, 2, 2, 1, 3, 0, 0, 1, 0, 0, 1, 1]
BOUND = [0, 0, 1, 1, 3, 3, 1, 2, 2, 1, 3, 0, 1, 2, 0, 0, 3, 3, 1, 0, 1, 0, 0, 1, 1]
BEST = [0, 0, 513, *BOUND[2:], 1, 1, 2, 2, 3, 0, 1, 2, 0, 0]
# x -> !x on slot 3 -> x on slot 4. Buy !x for three and invert
# the purchased sample in the separate detector. The lower witnesses
# are x=1 and x=0. The upper tree splits on slot 3 after the first gate.
# fmt: off
PREFIX = [
    0, 0, 514, 1, 1, 1, 3,
    3, 2, 2, 2, 3, 3, 1, 4, 0, 1, 3,
    0, 0, 3, 3, 1, 0, 1, 1, 0, 1, 0,
    1, 1, 2, 2, 3,
]
# fmt: on
BRANCH = [0, 1, 3, 0, 0]
DISCOVER = [1, 3, 1, 3]
PREFIX_REPLY = b"1 3\n0\n0\n"
MIXED = [FIRST, PAYMENT, HIDDEN, BOUND, BEST, END]
MIXED_REPLY = ECHO + b"0\n0\n0\n1 2\n0\n0\n" + SINGLE


def batch(*lines):
    return (f"771 {len(lines)}\n" + "".join(" ".join(map(str, row)) + "\n" for row in lines)).encode()


def changed(xs, index, value):
    ys = list(xs)
    assert ys[index] != value
    ys[index] = value
    return ys


def cases():
    def ok(label, raw, response):
        return label, raw, 0, response

    def bad(label, raw, partial):
        return label, raw, 1, partial

    # x AND y is false on the first three rows. The last possible
    # reading must be rejected wherever it occurs in the matrix.
    header = [0, 0, 515, 4, 2, 2, 3, 4, 4, 5]
    matrix = header + [3, 0, 1, 0, 0, 0, 1, 0, 1, 0, 1, 1, 0]
    yield ok("ground matrix", batch(matrix), SINGLE)
    yield ok("matrix consumes exact rows", batch(matrix, FIRST, matrix), b"0\n" + ECHO + SINGLE)
    yield ok("matrix without gates", batch([0, 0, 515, 2, 0, 0, 1, 0, 1]), SINGLE)
    yield ok("matrix largest row count", batch([0, 0, 515, 2, 0, 0, 16384, *([0, 1] * 16384)]), SINGLE)
    for title, index, value in (
        ("false pin", 11, 1),
        ("true pin", 16, 0),
        ("free rail", 13, 2),
        ("first row", 14, 1),
        ("middle row", 17, 1),
        ("last row", 22, 1),
        ("self reference", 6, 4),
        ("bad output", 9, 6),
        ("wrong function", 9, 4),
    ):
        wrong = changed(matrix, index, value)
        if title == "first row":
            wrong[13] = 1
        yield bad("matrix " + title, batch(wrong), b"")
    for i in range(len(matrix)):
        yield bad(f"matrix truncated after {i}", batch(matrix[:i]), b"")
    yield bad("matrix empty", batch(header + [0]), b"")
    yield bad("matrix short input", batch([0, 0, 515, 1, 0, 0, 1, 0]), b"")
    # Supply every row. Otherwise the test would also pass if only
    # end of file caused rejection, even with a missing resource check.
    yield ok(
        "matrix maximum width", batch([0, 0, 515, 65536, 0, 65535, 1, 0, 1, *([0] * 65534)]), SINGLE
    )
    yield bad("matrix too many rows", batch([0, 0, 515, 2, 0, 0, 16385, *([0, 1] * 16385)]), b"")
    yield bad("matrix oversized width", batch([0, 0, 515, 65537, 0, 0, 1, 0, 1, *([0] * 65535)]), b"")
    yield bad(
        "matrix more than work cap",
        batch([0, 0, 515, 2, 1023, *([1, 1] * 1023), 0, 16384, *([0, 1] * 16384)]),
        b"",
    )
    yield bad("matrix suffix", batch([*matrix, 0]), b"0\n")

    standard = batch(FIRST, END)
    yield ok("asymmetric replay", standard, PAIR)
    yield ok("search then replay", batch(SEARCH, END), PAIR)
    yield ok("all shared readers", batch(*MIXED), MIXED_REPLY)
    yield ok("payment then ordinary", batch(PAYMENT, END), b"0\n" + SINGLE)
    yield ok("depth zero gate list", batch(END), SINGLE)
    yield ok("three rail codes", batch([3, 0, 1, 2, 1, 1, 1, 3, 0, 0]), SINGLE)
    # This permutation preserves the truth table. The parser must still
    # retain the exact operand order of whichever frame it was sent.
    swapped = FIRST.copy()
    swapped[6:8] = reversed(swapped[6:8])
    yield ok("commuted NAND", batch(swapped, END), PAIR)
    yield ok("512 free search rails", batch([513, 0, *([2] * 512), 0, 0, 1, 1]), SINGLE)
    yield ok("513 free replay rails", batch([514, 0, *([2] * 513), 0, 0, 0, 0]), SINGLE)
    yield ok("large pinned question", batch([1024, *([0] * 1024), 0, 0, 1, 1]), SINGLE)
    yield ok("noncanonical plus and tabs", b"+771\t01\r\n+1 0 0 0 0 0\n", SINGLE)
    yield ok("mixed whitespace", b"\r\n771 1\n1\t0\n0\r0\f0 0", SINGLE)
    # One false root, one separate split input. Repeated splits on a
    # single right spine grow the depth independently of graph size.
    spine = [2, 0, 2, 0, 0, 0]
    yield ok("depth 512", batch([*spine, *([1, 1, 0] * 512), 0]), b"1 1\n0\n" * 512 + SINGLE)
    yield bad("depth 513", batch([*spine, *([1, 1, 0] * 513), 0]), b"")
    yield bad("out of range split that still closes", batch([*END[:-1], 1, 1, 0, 0]), b"")
    yield bad("vertical tab is not a separator", b"771\v1\n1 0 0 0 0 0\n", b"")
    yield bad("tree tag outside 0 and 1", batch([*END[:-1], 2]), b"")
    yield bad("fuel", batch([*HEAD, 1, 1]), b"FUEL\n")
    yield bad("513 free search rails", batch([514, 0, *([2] * 513), 0, 0, 1, 1]), b"")
    yield bad("bad magic", standard.replace(b"771 2", b"770 2"), b"")
    yield bad("zero cases", batch(), b"")
    yield bad("missing final case", standard.replace(b"771 2", b"771 3"), ECHO + b"0\n")
    yield bad("unread suffix", standard + b"0\n", ECHO + b"0\n")
    yield bad("empty", b"", b"")
    yield bad("overflowing count", b"771 18446744073709551616\n", b"")
    yield bad("nondecimal suffix", standard + b"not-a-number\n", b"")
    yield bad("negative seed", batch([1, -1, 0, 0, 0, 0]), b"")
    yield bad("invalid seed", batch(changed(END, 1, 3)), b"")
    yield bad("wrong fixed bit", batch(changed(END, 1, 1)), b"")
    yield bad("unknown is not false", batch(changed(END, 1, 2)), b"")
    yield bad("first gate self reference", batch(changed(FIRST, 4, 2)), b"")
    yield bad("second gate forward reference", batch(changed(FIRST, 7, 4)), b"")
    yield bad("wrong but in-bounds gate", batch(changed(FIRST, 8, 2)), b"")
    yield bad("root equals first fresh index", batch(changed(FIRST, 14, 7)), b"")
    yield bad("root changed to true", batch(changed(FIRST, 14, 5)), b"")
    yield bad("mode two", batch(changed(FIRST, 15, 2)), b"")
    yield bad("truncated gates", batch(FIRST[:7]), b"")
    yield bad("missing mode", batch(HEAD), b"")
    yield bad("truncated final proof", standard[:-2], ECHO)
    yield bad("children swapped", batch([*HEAD, 0, *LEFT]), b"")
    yield bad("false terminal", batch([*HEAD, 0, 0]), b"")
    yield bad("wrong child index", batch(changed(FIRST, 20, 0)), b"")
    yield bad("invalid split index", batch(changed(FIRST, 20, 2)), b"")
    yield bad("unused tree word", batch([*FIRST, 1]), ECHO)
    yield bad("invalid model graph", batch(changed(HIDDEN, 5, 3)), b"")
    yield bad("invalid detector graph", batch(changed(BEST, -8, 3)), b"")
    for name, proof in (("replay", BRANCH), ("discovery", DISCOVER)):
        yield ok("prefix " + name, batch(PREFIX + proof, END), PREFIX_REPLY + SINGLE)
    yield bad("prefix out of fuel", batch(PREFIX + [1, 2, 1, 3]), b"FUEL\n")
    for name, index, value in (
        ("unknown version", 2, 516),
        ("empty cut", 3, 0),
        ("cut after final wire", 3, 3),
        ("stale branch after both gates", 3, 2),
        ("increased claim", 6, 4),
        ("forward reference before cut", 10, 3),
        ("forward reference after cut", 11, 4),
        ("constant purchased observation", 9, 0),
        ("illegal trial", 13, 2),
        ("different event", 14, 3),
        ("mismatched observation", 17, 2),
        ("overcharged row", 20, 4),
        ("lost hit", 22, 0),
        ("duplicated trial", 25, 0),
        ("bad detector root", 33, 2),
    ):
        yield bad("prefix " + name, batch(changed(PREFIX, index, value) + BRANCH), b"")
    for name, proof in (
        ("missing fork", [0, 0]),
        ("missing child", BRANCH[:-1]),
        ("split on suffix", [0, 1, 4, 0, 0]),
        ("order names suffix", [1, 3, 1, 4]),
        ("split on old input", [0, 1, 2, 0, 0]),
    ):
        yield bad("prefix " + name, batch(PREFIX + proof), b"")


def corpus_cases(root):
    manifest = json.loads(Path(__file__).with_name("corpus.json").read_text())
    for item in manifest["replay"]:
        relative = Path(item["file"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(relative)
        data = (root / relative).read_bytes()
        if sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"Corpus file changed: {relative}")
        yield str(relative), data, 0, item["expected_stdout_sha256"]


def run(binary, corpus=None, runner=None):
    binary = binary.resolve()
    original = sha256(binary.read_bytes()).hexdigest()
    results = []
    from itertools import chain

    cmd = [binary] if runner is None else [runner.resolve(), binary]
    for label, frame, expected, reply in chain(
        cases(), () if corpus is None else corpus_cases(corpus)
    ):
        p = subprocess.run(cmd, input=frame, capture_output=True, check=False, timeout=120)
        echo = sha256(p.stdout).hexdigest() if isinstance(reply, str) else p.stdout
        if p.returncode != expected or echo != reply or (expected == 1 and b"CLOSED" in p.stdout):
            raise SystemExit(f"{label} failed: status {p.returncode}, stdout {p.stdout[:180]!r}")
        results.append(
            {
                "name": label,
                "exit": p.returncode,
                "input": sha256(frame).hexdigest(),
                "stdout": sha256(p.stdout).hexdigest(),
            }
        )
    if sha256(binary.read_bytes()).hexdigest() != original:
        raise SystemExit("Checker changed during the test")
    return {"kernel": original, "runner": runner is not None, "tests": results}


if __name__ == "__main__":
    cmd = argparse.ArgumentParser()
    cmd.add_argument("kernel", type=Path)
    cmd.add_argument("--out", type=Path)
    cmd.add_argument(
        "--corpus",
        type=Path,
        help="repository root with unmodified benchmark and documentation frames",
    )
    cmd.add_argument("--runner", type=Path, help="optional explicit launcher for kernel")
    opt = cmd.parse_args()
    if opt.out and opt.out.exists():
        cmd.error("Choose a fresh output file")
    result = run(opt.kernel, opt.corpus, opt.runner)
    print(f"PASS {len(result['tests'])} transcripts")
    if opt.out:
        with opt.out.open("x") as stream:
            json.dump(result, stream, indent=2)
            stream.write("\n")
