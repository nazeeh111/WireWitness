"""Test the silent 771 reader against archived transcripts and discriminating controls."""

import argparse
import json
import subprocess
import sys
from base64 import b64decode
from collections import Counter
from hashlib import sha256
from io import BytesIO
from itertools import product
from pathlib import Path
from runpy import run_path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# Pin the shared fixture provider to this checkout, including when run via run_path.
frames = run_path(str(HERE / "vectors.py"))
batch = frames["batch"]
changed = frames["changed"]
END = frames["END"]
MATRIX = [0, 0, 515, 2, 0, 0, 1, 0, 1]
# Accepted by the discovery executable. The confined entry point takes only
# replay trees and a narrower ASCII grammar, even on otherwise correct inputs.
DISCOVERY_ONLY = {
    "search then replay",
    "512 free search rails",
    "large pinned question",
    "prefix discovery",
    "noncanonical plus and tabs",
    "mixed whitespace",
}


def captures():
    """Check the download envelope and independently pin the three replay inputs."""
    expected = {
        "changed": "a13db019c1da181558f6dc444ad84d4154fc813cd997bb2733167f81c1d647c8",
        "marked": "962b0346a6a7ebf0132e2abb814ede8a7542132ba40a1297c72a3dff7a4d2ec0",
        "evidence": "95ac53f36faf61c60f71fadb2be10d1af782fffc8bfef2a6a63333df56f598e8",
    }
    page = (ROOT / "docs/scan.html").read_bytes()
    body = page.split(b'id="experiment">', 1)[1].split(b"</script>", 1)[0]
    item = json.loads(body)["downloads"]["flag-lab.zip"]
    data = b64decode(item["data"], validate=True)
    if len(data) != item["bytes"] or sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("Flag lab archive disagrees with its download manifest")
    with ZipFile(BytesIO(data)) as archive:
        result = {name: archive.read(name + "/closed.ww") for name in expected}
    for name, tape in result.items():
        if sha256(tape).hexdigest() != expected[name]:
            raise ValueError(f"OpenTitan transcript changed for {name}")
    return result


def decimal():
    tape = batch(END)
    # Replace the magic separator with every possible byte. Digits would
    # join two numerals and change the magic. Only LF and space can succeed.
    for byte in range(256):
        yield f"separator 0x{byte:02x}", tape[:3] + bytes([byte]) + tape[4:], byte in (10, 32)
    yield "all spaces", tape.replace(b"\n", b" "), True
    yield "all LF", tape.replace(b" ", b"\n"), True
    yield "zero padding", b"00" + tape.replace(b" 0", b" 0000"), True
    for label, data in (
        ("leading separator", b" " + tape),
        ("extra separator", tape.replace(b" ", b"  ", 1)),
        ("CRLF", tape.replace(b"\n", b"\r\n")),
        ("trailing separator", tape + b"\n"),
        ("absent terminator", tape[:-1]),
        ("plus", b"+" + tape),
        ("negative zero", tape.replace(b" 0", b" -0", 1)),
        ("NUL at EOF", tape + b"\0"),
        # Wrapping the multiplication or addition would produce 771 or zero.
        ("carry on multiply", str(2**64 + 771).encode() + tape[3:]),
        ("carry on add", tape[:-2] + str(2**64).encode() + b"\n"),
    ):
        yield label, data, False


def mixed():
    # At every position break just its own root while retaining the same
    # frame kind and length. The rest of the batch remains well formed.
    for n in range(1, 5):
        for bits in product((0, 1), repeat=n):
            parts = [MATRIX if bit else END for bit in bits]
            yield str(bits), batch(*parts), True
            for i, bit in enumerate(bits):
                wrong = changed(parts[i], 5 if bit else 1, 1)
                yield f"{bits} root {i}", batch(*parts[:i], wrong, *parts[i + 1 :]), False
    # Test the boundaries of every tag, including modes and lengthless trees.
    ring = [
        END,
        frames["PAYMENT"],
        frames["HIDDEN"],
        frames["BOUND"],
        frames["BEST"],
        frames["PREFIX"] + frames["BRANCH"],
        MATRIX,
    ]
    for i in range(len(ring)):
        items = ring[i:] + ring[:i]
        yield f"rotation {i}", batch(*items), True
        yield f"short last item {i}", batch(*items[:-1], items[-1][:-1]), False


def accounts():
    # A price-only terminal mark is immaterial. For a linked account, the
    # corresponding bit must be zero even though no debit reads its value.
    yield "price mark", batch(changed(frames["PAYMENT"], 5, 1)), True
    yield "linked mark", batch(changed(frames["BOUND"], 15, 1)), False
    for size in (512, 513):
        wide = [0, size, 1, 1, *([0, 0] * size), 1, *([1, 1] * size)]
        deep = [0, 1, size, size, 0, 0, *(x for k in range(1, size + 1) for x in (1, k, 1))]
        yield f"{size} prices", batch(wide), size == 512
        yield f"{size} debits", batch(deep), size == 512
    for value in (2**64 - 1, 2**64, 2**64 + 1):
        yield f"price {value}", batch([0, 1, 1, value, 0, 0, value, value, 1]), value < 2**64
    # Event a AND b. The last debit charges b, so it arrives first with
    # the pair differing only on b. Reassigning pairs leaves all sums valid.
    model = [0, 0, 2, 2, 5, 4, 2, 2, 3, 4, 4, 1, 5, 0, 1, 2, 1, 3]
    terminal = [0, 0, 0, 0]
    b = [3, 3, 1, 0, 0]
    a = [2, 3, 0, 2, 1]
    pair_a = [0, 1, 1, 1, 0, 1, 0, 1]
    pair_b = [0, 1, 1, 1, 0, 1, 1, 0]
    for label, first, second, ok in (
        ("paired debits", pair_b, pair_a, True),
        ("swapped witnesses", pair_a, pair_b, False),
        ("reversed trial", pair_b[4:] + pair_b[:4], pair_a, False),
    ):
        yield label, batch(model + terminal + b + first + a + second, END), ok


def ports():
    # Legal is true. The event is source wire 2. The same collision is
    # hidden by any number of constant ports, including zero.
    pair = [0, 1, 1, 0, 1, 0]
    for size in (0, 32768, 32769):
        gap = [0, 0, 0, 3, 0, 1, 2, size, *([0] * size), *pair]
        yield f"free width {size}", batch(gap), size <= 32768
    yield "port at limit", batch([0, 0, 0, 3, 0, 1, 2, 1, 3, *pair]), False

    # Buy the first group for seven. Two free constants occupy slots 2
    # and 3. Reversing just the purchased ports moves the event to slot 5.
    header = [0, 0, 513, 2, 1, 7, 3, 0, 1, 2, 2, 1, 0]
    ledger = [11, 0, 0, 0, 7, 11, 0, 7, 1, *pair]
    for label, bought, other, root in (
        ("ordered", [2, 0], [1], 4),
        ("reversed", [0, 2], [1], 4),
        ("retargeted", [0, 2], [1], 5),
        ("swapped groups", [1], [2, 0], 4),
        ("empty unselected", [2, 0], [], 4),
        ("repeated", [0, 0, 2], [1], 6),
    ):
        groups = [len(bought), *bought, len(other), *other]
        tail = [1, 0, 0, root, 0, 1, 2, 0, 0]
        ok = 2 not in other and [0, 1, 1, 0, *bought][root] == 2
        yield label, batch(header + groups + ledger + tail), ok


def detectors():
    # Select only the last group. The detector sees its repeated event
    # ports in their own space. Splits still refer to source inputs.
    for n, widths in ((3, [0, 2]), (4, [1]), (3, [1, 0, 2]), (4, [1, 1, 0, 4])):
        event = n - 1
        width = len(widths)
        groups = [x for length in widths[:-1] for x in (length, *([1] * length))]
        groups += [widths[-1], *([event] * widths[-1])]
        other = [4, 0] * (width - 1)
        debit = [0, 0, *other, 7, 7, 1, *other]
        low = [0, 1, *([0] * (n - 2))]
        pair = [*low[:-1], 1, *low]
        plan = [*([0] * (width - 1)), 1]
        head = [0, 0, 513, width, 1, 7, n, 0, 1, event, 0, *groups, *debit, *pair, *plan]
        arity = 2 + widths[-1]
        branch = [1, event, 0, 0]
        root = [0, arity - 1, 0]
        yield f"{widths} last port", batch(head + root + branch), True
        # An unused gate still must not refer to its own output.
        yield f"{widths} self reference", batch(head + [1, arity, 1, arity - 1, 0] + branch), False
        yield f"{widths} bad root", batch(head + [0, arity, 0] + branch), False
        yield f"{widths} bad split", batch(head + root + [1, n, *branch, *branch]), False
    for width in (0, 512, 513):
        # Empty groups, price one each. The constant event needs no purchase.
        offer = [
            0,
            0,
            513,
            width,
            0,
            0,
            3,
            0,
            1,
            0,
            0,
            *([0] * width),
            *([1, 0] * width),
            *([0] * width),
            0,
            0,
            0,
            0,
        ]
        yield f"{width} groups", batch(offer), width <= 512


def vectors():
    for name, tape, status, _ in frames["cases"]():
        yield "shared", name, tape, status == 0 and name not in DISCOVERY_ONLY
    for name, tape, _, _ in frames["corpus_cases"](ROOT):
        yield "archive", name, tape, True
    for name, tape in captures().items():
        yield "OpenTitan", name, tape, True
        head, body = tape.split(b"\n", 1)
        count = int(head.split()[1])
        for n in (count - 1, count + 1):
            yield "damaged", f"{name} count {n}", f"771 {n}\n".encode() + body, False
        yield "damaged", name + " suffix", tape + b"0\n", False
        yield "damaged", name + " truncated", tape.rsplit(b" ", 1)[0] + b"\n", False
    for group in (decimal, mixed, accounts, ports, detectors):
        for label, tape, ok in group():
            yield group.__name__, label, tape, ok


def arguments(description):
    parser = argparse.ArgumentParser(description=description)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare-only", action="store_true", help="inspect fixtures without running")
    mode.add_argument("--binary", type=Path, help="native Linux wirewitness-replay executable")
    binary = parser.parse_args().binary
    if binary and sys.platform != "linux":
        parser.error("Use --prepare-only outside Linux")
    return binary.resolve(strict=True) if binary else None


def main():
    binary = arguments(__doc__)
    totals = Counter()
    questions = Counter()
    statuses = Counter()
    for group, name, tape, ok in vectors():
        totals[group] += 1
        expected = int(not ok)
        statuses[expected] += 1
        if group in ("archive", "OpenTitan"):
            head, *rows = tape.splitlines()
            if not rows or head != f"771 {len(rows)}".encode():
                raise ValueError(f"Bad question count in {name}")
            questions[group] += len(rows)
        if binary:
            p = subprocess.run([binary], input=tape, capture_output=True, timeout=30, check=False)
            if p.returncode != expected or p.stdout or p.stderr:
                raise AssertionError(
                    (group, name, expected, p.returncode, p.stdout[:100], p.stderr[:100])
                )
    print("Batches by group", dict(totals), "recorded questions", dict(questions))
    mode = "PASS" if binary else "Prepared only"
    print(f"{mode} {totals.total()} batches ({statuses[0]} accept, {statuses[1]} reject)")


if __name__ == "__main__":
    main()
