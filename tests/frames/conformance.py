"""Enumerate the mailbox monitor grammar and optionally compare every case with Icarus.

Rows are (full, put, take, clear, old sticky). A response is a four-bit word
(valid, alarm, old sticky, new sticky). The only sequential observations
needed for this grammar are the sticky bits after clocks four and five.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections import Counter
from hashlib import sha256
from itertools import combinations, product
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from mailbox_monitor import MONITOR, TOKENS

DUT = ROOT / "src/wirewitness/examples/mailbox.sv"
BENCH = HERE / "five.sv"
BITS = (0, 1)
ROWS = tuple(product(BITS, repeat=5))
SUITE = (0b11000, 0b01000, 0b10000, 0b11100, 0b00011)
PINS = tuple(f"probe[{i}]" for i in range(3))
OPERANDS = (*PINS, *("~" + p for p in PINS))


def require(test, reason):
    if not test:
        raise ValueError(reason)


def programs():
    return product(BITS, range(6), range(6), range(6), range(4), (5, 6), BITS, BITS)


def render(code):
    enable, a, b, c, link, root, reset, latch = code
    return (
        TOKENS["open"]
        + str(enable)
        + TOKENS["first"]
        + OPERANDS[a]
        + TOKENS["and"]
        + OPERANDS[b]
        + TOKENS["second"]
        + OPERANDS[c]
        + TOKENS["and"]
        + (*PINS, "gate_5")[link]
        + TOKENS["alarm"]
        + str(root)
        + TOKENS["clear"]
        + str(reset)
        + TOKENS["set"]
        + str(latch)
        + TOKENS["end"]
    ).encode("ascii")


def table(code):
    enable, a, b, c, link, root, reset, latch = code
    result = bytearray()
    for full, put, take, clear, old in ROWS:
        pins = (full, put, take)
        signals = (*pins, 1 - full, 1 - put, 1 - take)
        first = signals[a] & signals[b]
        second = signals[c] & (*pins, first)[link]
        valid = enable & (1 - clear)
        alarm = valid & (first if root == 5 else second)
        updated = reset if clear else latch if alarm else old
        result.append(8 * valid + 4 * alarm + 2 * old + updated)
    return bytes(result)


def reference():
    result = bytearray()
    for full, put, take, clear, old in ROWS:
        valid = not clear
        alarm = valid and put and full and not take
        result.append(8 * valid + 4 * alarm + 2 * old + (valid and (old or alarm)))
    return bytes(result)


def sequence(rows, full, old):
    # Clear the DUT, fill the empty slot, hold it full, replace it, then
    # block a write. Each edge uses the preceding monitor state.
    trace = bytearray()
    for state in (16 * full + 2, 0b01000, 0b10000, 0b11100, 0b11000):
        edge = rows[state + old]
        trace.append(edge)
        old = edge & 1
    return bytes(trace)


def controls(raw):
    # Zero-based offsets for the seven counterexamples in Controls.antt
    # and the empty-mailbox mutant in Minimal.antt.
    faults = (
        ("pin", 480, 481, b"1", 24, 4),
        ("polarity", 473, 474, b"", 24, 4),
        ("link", 524, 530, b"probe[0]", 28, 4),
        ("root", 565, 566, b"5", 16, 4),
        ("valid", 452, 453, b"0", 24, 8),
        ("clear", 632, 633, b"1", 3, 1),
        ("latch", 672, 673, b"0", 24, 1),
        ("empty", 491, 492, b"1", 8, 4),
    )
    swapped = raw[:473] + raw[485:493] + raw[482:485] + raw[473:482] + raw[493:]
    edits = {raw: ("original", None, None), swapped: ("commuted", None, None)}
    for name, lo, hi, change, row, bit in faults:
        edits[raw[:lo] + change + raw[hi:]] = name, row, bit
    require(len(edits) == 10, "Missing distinct control")
    return edits


def simulate(batch, work):
    """Rename modules only, leaving each program body intact."""
    with (work / "programs.sv").open("wb") as sources, (work / "instances.svh").open("w") as pins:
        for j, (raw, _) in enumerate(batch):
            require(raw.count(b"module ww_monitor (") == 1, "Changed module declaration")
            sources.write(raw.replace(b"module ww_monitor (", f"module monitor_{j} (".encode()))
            pins.write(f"monitor_{j} m{j}(clk, clear, probe, valid[{j}], alarm[{j}], sticky[{j}]);\n")
        pins.write("task seed_sticky(input state); begin\n")
        for j in range(len(batch)):
            pins.write(f"    m{j}.sticky = state;\n")
        pins.write("end endtask\n")
    (work / "five.vvp").unlink(missing_ok=True)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            f"-DCOUNT={len(batch)}",
            "-s",
            "five",
            "-o",
            "five.vvp",
            DUT,
            "programs.sv",
            BENCH,
        ],
        check=True,
        cwd=work,
        timeout=120,
    )
    run = subprocess.run(["vvp", "five.vvp"], check=True, cwd=work, capture_output=True, timeout=120)
    expected = zip(*(samples for _, samples in batch), strict=True)
    for index, (line, row) in enumerate(zip(run.stdout.splitlines(), expected, strict=True)):
        for shift, bits in zip((3, 2, 1, 0), line.split(), strict=True):
            wanted = bytes(48 + ((r >> shift) & 1) for r in row)
            if bits != wanted:
                require(len(bits) == len(batch), "Unexpected simulator output width")
                j = next(j for j in range(len(batch)) if bits[j] != wanted[j])
                raise ValueError(
                    f"Icarus disagreement on row {index}, bit {shift}, program {sha256(batch[j][0]).hexdigest()}"
                )


def suite_counts(failures):
    # A subset is complete exactly when it intersects every wrong program's
    # failing rows. Merge identical failure sets before counting all subsets.
    counts = []
    for n in range(6):
        masks = (sum(1 << i for i in rows) for rows in combinations(range(32), n))
        counts.append(sum(all(tests & f for f in failures) for tests in masks))
    require(counts == [0, 0, 0, 0, 0, 256], "Unexpected minimal suites")
    return counts


def schedules(behaviors):
    """Search clear-first drives and post-edge reading schedules through five clocks."""
    correct = reference()
    counts = Counter()
    minimal = []
    for size in range(1, 6):
        for commands in product(tuple(product(BITS, repeat=2)), repeat=size - 1):
            # full resets low. Rows are addressed by full, put, take, clear and old sticky.
            full = 0
            rows = [2]
            for put, take in commands:
                rows.append(16 * full + 8 * put + 4 * take)
                full = put or (full and not take)

            def read(table, addresses=rows):
                sticky = 0
                value = 0
                for i, row in enumerate(addresses):
                    sticky = table[row + sticky] & 1
                    value |= sticky << i
                return value

            expected = read(correct)
            differences = {read(table) ^ expected for table in behaviors if table != correct}
            for n in (1, 2):
                for positions in combinations(range(size), n):
                    counts[n] += 1
                    mask = sum(1 << i for i in positions)
                    if all(mask & diff for diff in differences):
                        minimal.append(
                            {
                                "put_take": [f"{put}{take}" for put, take in commands],
                                "read_after": [i + 1 for i in positions],
                            }
                        )
    require(counts == {1: 1593, 2: 2996}, "Incomplete stimulus search")
    require(
        minimal
        == [
            {"put_take": ["10", "00", "11", "10"], "read_after": [4, 5]},
            {"put_take": ["10", "11", "00", "10"], "read_after": [4, 5]},
        ],
        "Changed minimal drives",
    )
    return {"one_level": counts[1], "two_levels": counts[2], "complete": minimal}


def source_hashes():
    return {
        path.relative_to(ROOT).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in (
            ROOT / MONITOR,
            DUT,
            BENCH,
            ROOT / "tools/mailbox_monitor.py",
            Path(__file__).resolve(),
        )
    }


def audit(work=None):
    sources = source_hashes()
    raw = (ROOT / MONITOR).read_bytes()
    require(
        sha256(raw).hexdigest() == "35179bd1a312a8d218b46734d38d863c5f7c235c6da8dd9130c096b764f77fab",
        "Changed archived monitor",
    )
    edits = controls(raw)
    target = reference()
    suite = sum(1 << i for i in SUITE)
    seen, behaviors, failures = set(), set(), set()
    batch = []
    samples_hash = sha256()
    programs_hash = sha256()
    matches = []
    controls_checked = {}
    pairs = Counter()
    for code in programs():
        source = render(code)
        checksum = sha256(source).digest()
        require(checksum not in seen, "Duplicated spelling")
        seen.add(checksum)
        programs_hash.update(checksum)
        rows = table(code)
        behaviors.add(rows)
        miss = sum(1 << i for i in range(32) if rows[i] != target[i])
        require(bool(miss & suite) == bool(miss), "Five isolated tests missed a fault")
        if miss:
            failures.add(miss)
        else:
            matches.append(checksum.hex())
        traces = [sequence(rows, f, s) for f, s in product(BITS, repeat=2)]
        pair = "".join(str(v & 1) for v in traces[0][-2:])
        require(all(t[-2:] == traces[0][-2:] for t in traces), "Reset did not remove initial state")
        require((pair == "01") == (not miss), "Two sticky readings missed a fault")
        pairs[pair] += 1
        if source in edits:
            name, row, bit = edits.pop(source)
            if row is None:
                require(not miss, f"Expected equivalent program {name}")
            else:
                require((rows[row] ^ target[row]) & bit, f"Missing counterexample for {name}")
            controls_checked[name] = {"sha256": checksum.hex(), "sticky": pair}
        samples = rows + b"".join(traces)
        samples_hash.update(samples)
        if work is not None:
            batch.append((source, samples))
            if len(batch) == 256:
                simulate(batch, work)
                batch.clear()
    if batch:
        simulate(batch, work)
    require(
        len(seen) == 13824 and len(behaviors) == 108 and len(matches) == 6 and not edits,
        "Incomplete grammar check",
    )
    require(
        len(failures) == 61 and pairs == {"00": 6906, "01": 6, "10": 6, "11": 6906},
        "Unexpected signature counts",
    )
    require(sources == source_hashes(), "Changed inputs during conformance tests")
    return {
        "format": "wirewitness.mailbox-conformance/1",
        "programs": len(seen),
        "behaviors": len(behaviors),
        "equivalent": sorted(matches),
        "failure_patterns": len(failures),
        "isolated_suite": [f"{x:05b}" for x in SUITE],
        "complete_subsets_by_size": suite_counts(failures),
        "clear_put_take": ["100", "010", "000", "011", "010"],
        "sticky_after_4_and_5": dict(pairs),
        "controls": controls_checked,
        "reset_first": schedules(behaviors),
        # Hash the ordered sequence of 32-byte digests. Each corresponding
        # response is 52 bytes, one per isolated or connected observation.
        "ordered_program_digests_sha256": programs_hash.hexdigest(),
        "response_sha256": samples_hash.hexdigest(),
        "source_sha256": sources,
        "icarus": {
            "programs": len(seen),
            "isolated_rows": 32 * len(seen),
            "connected_edges": 20 * len(seen),
        }
        if work is not None
        else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--icarus",
        action="store_true",
        help="compile and simulate all 13,824 monitors in bounded batches",
    )
    parser.add_argument("--out", type=Path, help="fresh output for the checked counts and hashes")
    args = parser.parse_args()
    if args.out and (args.out.exists() or args.out.is_symlink()):
        parser.error("Choose a fresh output")
    if args.icarus:
        with tempfile.TemporaryDirectory(prefix="ww-five-") as tmp:
            result = audit(Path(tmp))
    else:
        result = audit()
    text = json.dumps(result, sort_keys=True, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        with args.out.open("x", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
