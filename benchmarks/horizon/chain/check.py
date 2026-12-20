"""Compare arithmetic pair-chain RTL, a combinations oracle and ww horizon."""

import argparse
import json
import os
import shutil
import subprocess
from hashlib import sha256
from itertools import combinations
from math import comb
from pathlib import Path
from time import monotonic

HERE = Path(__file__).resolve().parent


def project(n, loop):
    return {
        "top": "pair_chain",
        "sources": ["pair_chain.sv"],
        "parameters": {"N": n, "LOOP": int(loop)},
        "clock": "clk",
        "reset": {"signal": "rst", "active": 1},
        "start": "reachable",
        "assume": ["legal"],
        "event": "hit",
        "observed": ["lo", "hi"],
        "candidates": [{"name": "State LSB", "cost": 1, "signals": ["q[0]"]}],
        "budget": 0,
    }


def oracle(n, loop):
    pairs = list(combinations(range(n), 2))
    # The last row has no ordinary successor unless the chain wraps in reverse.
    targets = pairs[1:] + ([(1, 0)] if loop else [])
    rows = [(0, 0, 0, b, b, b) for b in (0, 1)]
    for letter, target in zip(pairs, targets):
        for q, after in zip(letter, target, strict=True):
            rows.extend((q, *letter, b, 0, after) for b in (0, 1))
    return sorted(rows)


def run(folder, *args):
    return subprocess.run(
        args,
        cwd=folder,
        stdout=subprocess.PIPE,
        text=True,
        timeout=420,
        check=True,
        env={**os.environ, "TMPDIR": "."} if args[0] == "yosys" else None,
    ).stdout


def simulate(folder, n, loop, rtl):
    run(
        folder,
        "iverilog",
        "-g2012",
        "-s",
        "check_tb",
        f"-Pcheck_tb.N={n}",
        f"-Pcheck_tb.LOOP={int(loop)}",
        "-o",
        "sim",
        rtl,
        HERE / "check_tb.sv",
    )
    lines = run(folder, "vvp", "sim").splitlines()
    assert "DONE" in lines
    return [tuple(map(int, line.split()[1:])) for line in lines if line.startswith("MOVE ")]


def prepare(folder, n, loop):
    folder.mkdir()
    cfg = project(n, loop)
    (folder / "project.json").write_text(json.dumps(cfg, indent=2) + "\n")
    source = (HERE / "pair_chain.sv").read_text()
    (folder / "pair_chain.sv").write_text(source)
    rows = oracle(n, loop)
    assert simulate(folder, n, loop, "pair_chain.sv") == rows
    if loop:
        # The wrong wrap orientation changes two drives at each endpoint.
        mutant = source.replace("final_pair ? W'(low) :", "final_pair ? W'(!low) :")
        bad = folder / "wrong-wrap"
        bad.mkdir()
        (bad / "mutant.sv").write_text(mutant)
        wrong = simulate(bad, n, loop, "mutant.sv")
        assert sum(a != b for a, b in zip(rows, wrong, strict=True)) == 4
    run(
        folder,
        "yosys",
        "-q",
        "-p",
        f"read_verilog -sv pair_chain.sv; chparam -set N {n} -set LOOP {int(loop)} pair_chain; "
        "synth_ice40 -top pair_chain; check -assert; tee -o cells.json stat -json",
    )
    cells = json.loads((folder / "cells.json").read_text())
    return {
        "icarus_drives": n * (2 << (2 * (n - 1).bit_length())),
        "legal_drives": len(rows),
        "reversal_mutant_differences": 4 if loop else None,
        "ice40": cells["design"]["num_cells_by_type"],
    }


def compare(report, record, n, loop):
    m = comb(n, 2)
    prices = [(0, 0, None), (1, None, 1)] if loop else [(0, 0, None), (1, m - 1, 1), (m, None, 0)]
    assert [(b["start"], b["end"], b["cost"]) for b in report["bands"]] == prices
    assert report["earliest_in_budget"] == (None if loop else m)
    ctl = report["control"]
    assert ctl["states"] == n and ctl["reset_states"] == 1 and ctl["terminal_states"] == 0
    assert ctl["moves"] == 2 * (m + loop)
    (w,) = report["witnesses"]
    assert w["target"] == 0 and w["loop"] == (1 if loop else None)
    assert w["first_difference"] == [1]
    size = 1 + 2 * m if loop else m
    assert all(len(side["moves"]) == size for side in w["paths"])

    # Decode physical pin names instead of assuming the imported state order.
    plant = record["plant"]

    def read(word, names, key):
        return sum(
            ((word >> names.index(f"{key}[{j}]")) & 1) << j for j in range((n - 1).bit_length())
        )

    states = [read(row["state"], ctl["registers"], "q") for row in plant["domain"]["rows"]]
    expected = set(oracle(n, loop))
    decoded = []
    for s, word, event, t, drive in plant["moves"]:
        q = states[s]
        lo, hi = [read(word, ctl["signals"], key) for key in ("lo", "hi")]
        assert [lo, hi] == [read(drive, ctl["inputs"], "in:0:" + key) for key in ("lo", "hi")]
        assert (word >> ctl["signals"].index("q[0]")) & 1 == q & 1
        hidden = (drive >> ctl["inputs"].index("in:0:hidden")) & 1
        assert (q, lo, hi, hidden, event, states[t]) in expected
        decoded.append((q, lo, hi, event, states[t]))
    assert set(decoded) == {(q, a, b, e, t) for q, a, b, _, e, t in expected}
    # Both paths must traverse the precise sequence of legal public letters.
    pairs = list(combinations(range(n), 2))
    letters = [(0, 0)] + (2 * pairs if loop else pairs[:-1])
    for path, bit in zip(w["paths"], (1, 0), strict=True):
        state = 0
        for t, (letter, j) in enumerate(zip(letters, path["moves"], strict=True)):
            q, a, b, event, after = decoded[j]
            assert (q, (a, b), event) == (state, letter, bit if t == 0 else 0)
            state = after
            if t == m:
                assert state == 1 - bit
        assert state == (bit if loop else n - 2 + bit)
    return {
        "moves": len(decoded),
        "prices": prices,
        "witness_samples": size,
        "questions": report["questions"],
    }


def cli(folder, n, loop, command):
    args = [*command, "horizon", "project.json", "--json", "--timeout", "420"]
    report = json.loads(run(folder, *args, "-o", "proof"))
    assert report["proof"] == "rattle"
    assert json.loads(run(folder, *args, "--replay", "proof")) == report
    proof = folder / "proof"
    data = compare(report, json.loads((proof / "horizon.json").read_text()), n, loop)
    receipt = json.loads((proof / "proof.json").read_text())
    assert sha256((proof / "closed.ww").read_bytes()).hexdigest() == receipt["transcript_sha256"]
    return {
        **data,
        "replayed": True,
        "closed_bytes": (proof / "closed.ww").stat().st_size,
        "nand_gates": sum(q["gates"] for q in receipt["questions"]),
        "transcript_sha256": receipt["transcript_sha256"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="Fresh run directory")
    parser.add_argument("--n", type=int, default=24, choices=range(3, 25))
    parser.add_argument("--ww", default="wirewitness", help="CLI executable")
    parser.add_argument("--rtl-only", action="store_true", help="Run Icarus and Yosys only")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Use Python without -O")
    exe = shutil.which(args.ww)
    if not exe and not args.rtl_only:
        parser.error("Install wirewitness or point --ww at the checkout's ww")
    args.out.mkdir(parents=True)
    for loop in (False, True):
        folder = args.out / ("loop" if loop else "finite")
        start = monotonic()
        result = prepare(folder, args.n, loop)
        if not args.rtl_only:
            result.update(cli(folder, args.n, loop, [str(Path(exe).resolve())]))
        result.update(n=args.n, loop=loop, seconds=round(monotonic() - start, 3))
        (folder / "results.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
