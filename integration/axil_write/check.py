"""Compare the pinned AXI-Lite slave, an occupancy oracle and ww horizon."""

import argparse
import json
import shutil
import subprocess
from functools import reduce
from hashlib import sha256
from itertools import pairwise
from operator import or_
from pathlib import Path

import reference

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_bytes())


def simulate(out, traces):
    text = "".join(" ".join(map(str, [initial, len(seq), *seq])) + "\n" for initial, seq in traces)
    (out / "controls.txt").write_text(text)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-s",
            "control_tb",
            "-o",
            "sim",
            HERE / "axil_reg_if_wr.v",
            HERE / "control_tb.sv",
        ],
        cwd=out,
        timeout=60,
        check=True,
    )
    result = subprocess.run(
        ["vvp", "sim"], cwd=out, timeout=60, capture_output=True, text=True, check=True
    )
    (out / "icarus.log").write_text(result.stdout)
    lines = result.stdout.splitlines()
    assert "DONE" in lines
    measured = [tuple(map(int, line.split()[1:])) for line in lines if line.startswith("ROW ")]
    expected = [row for trial in traces for row in reference.run(*trial)]
    for i, (got, want) in enumerate(zip(measured, expected, strict=True)):
        assert got == want, (i, got, want)
    return len(measured)


def bits(value, labels, expected):
    return sum((value >> labels.index(key) & 1) << j for j, key in enumerate(expected))


def decode(plan, rows, control, plant):
    # Map the imported FF order into the independent counter and occupancy order.
    names = [
        "timeout_count_reg[0]",
        "timeout_count_reg[1]",
        "reg_wr_en",
        "s_axil_bvalid",
        "s_axil_wvalid_reg",
        "s_axil_awvalid_reg",
    ]
    labels = control["registers"]
    names = [k if k in labels else k + "_reg" for k in names]
    states = [bits(row["state"], labels, names) for row in plant["domain"]["rows"]]
    initial = {states[i] for i, row in enumerate(plant["domain"]["rows"]) if row["parent"] is None}
    assert initial == reference.RESET
    config = read("project.json")
    pins = [group["signals"][0] for group in config["candidates"]] + config["observed"]
    inputs = ["in:0:" + key for key in plan["contract"]["inputs_lsb_first"]]
    by_drive = set(rows)
    moves = []
    for i, word, event, j, drive in plant["moves"]:
        u = bits(drive, control["inputs"], inputs)
        value = bits(word, control["signals"], pins)
        assert (states[i], u, value, event, states[j]) in by_drive
        moves.append((states[i], value, event, states[j]))
    assert set(moves) == {(s, w, e, t) for s, _, w, e, t in rows}
    return moves


def difference(row, moves, end):
    mark, loop = row["mark"], row["loop"]
    sides = []
    for key, bit in (("bad", 1), ("clear", 0)):
        path = [moves[j] for j in row[key]]
        assert path[0][0] in reference.RESET and path[mark][2] == bit
        assert all(x[3] == y[0] for x, y in pairwise(path))
        if end is None:
            assert loop is not None and loop > mark and path[-1][3] == path[loop][0]
        else:
            assert len(path) > mark + end
            path = path[: mark + end + 1]
        sides.append(path)
    support = reduce(or_, (a[1] ^ b[1] for a, b in zip(*sides, strict=True)))
    assert 0 < support < reference.FREE
    return [k for k in range(6) if support >> k & 1]


def compare(plan, rows, report, record):
    expected = plan["predictions"]
    ctl = report["control"]
    assert ctl["states"] == expected["states"] and ctl["reset_states"] == expected["reset_images"]
    assert ctl["moves"] == expected["moves"] and ctl["terminal_states"] == 0
    assert report["earliest_in_budget"] == expected["earliest_within_budget"]
    moves = decode(plan, rows, ctl, record["plant"])
    bands = report["bands"]
    assert [[b["start"], b["cost"]] for b in bands] == expected["minimum_price_steps"]
    assert [b["end"] for b in bands] == [0, None]
    witnesses = record["frontier"]["witnesses"]
    summary = []
    for b, key, minimum in zip(
        bands,
        ("optimal_masks_now", "optimal_masks_later"),
        expected["minimum_simultaneous_witnesses"],
        strict=True,
    ):
        mask = sum(1 << k for k in b["selected"])
        assert mask in expected[key]
        edges = [difference(witnesses[k], moves, b["end"]) for k in b["proof_pairs"]]
        assert edges == b["separators"] and len(edges) >= minimum
        # Every purchase must hit every row. Exhaustively price this witness list.
        cover = min(m.bit_count() for m in range(64) if all(any(m >> i & 1 for i in e) for e in edges))
        assert cover == b["cost"]
        summary.append(
            {"mask": mask, "pairs": b["proof_pairs"], "separators": edges, "minimum": cover}
        )
    return summary


def native(out, exe, plan, rows):
    command = [
        str(Path(exe).resolve()),
        "horizon",
        str(HERE / "project.json"),
        "--json",
        "--timeout",
        "240",
    ]

    def run(option):
        return json.loads(subprocess.check_output([*command, option, out / "proof"], timeout=260))

    report = run("-o")
    assert report["proof"] == "rattle" and run("--replay") == report
    record = json.loads((out / "proof" / "horizon.json").read_bytes())
    return {
        "questions": report["questions"],
        "bands": compare(plan, rows, report, record),
        "replayed": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="fresh directory")
    parser.add_argument("--ww", default="wirewitness")
    parser.add_argument("--reference-only", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("use Python without -O")
    exe = shutil.which(args.ww)
    if not exe and not args.reference_only:
        parser.error("Use --ww to select the compiler or --reference-only")
    plan = read("protocol.json")
    source = plan["design"]
    assert sha256((HERE / source["file"]).read_bytes()).hexdigest() == source["sha256"]
    args.out.mkdir(parents=True)
    rows, traces, stats = reference.score(plan)
    stats["history"] = reference.history_test(rows, read("history.json"), traces)
    stats["memory_rows"] = reference.induction(rows)
    stats["icarus_samples"] = simulate(args.out, traces)
    if not args.reference_only:
        stats["native"] = native(args.out, exe, plan, rows)
    (args.out / "results.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
