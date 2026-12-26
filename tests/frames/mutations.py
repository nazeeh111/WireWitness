"""Exercise Rattle proof obligations on isolated copies of the Boolean reader and joint prefix checker."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = "kernel/src/main.rt"
CASES = {
    "binary": ("proof_bit", "if tag == 1 { return Some(true);", "if tag == 1 { return Some(false);"),
    "bit-order": ("input_bits", "bs.push(b);", "bs.push(!b);"),
    "matrix-root": ("matrix_rows", "if bit(&values, root)", "if bit(&values, 0)"),
    "matrix-skip": ("matrix_rows", "while left > 0", "while left > 1"),
    "matrix-limit": ("matrix", "if root >= width", "if root > width"),
    "count": ("start_batch", "Some((count, words))", "Some((1, words))"),
    "rail": ("proof_rail", "2 { return Some((true, true));", "2 { return Some((true, false));"),
    "commute": ("read_gates", "gates.push((a, b));", "gates.push((b, a));"),
    "future": ("read_gates", "if a >= end ||", "if a > end ||"),
    "mode": ("read_problem", "root, mode, holes))", "root, 0, holes))"),
    "split": ("tree", "depth == 0 || i >= slots", "depth == 0 || i > slots"),
    "wrong_root": ("replay_checked", "slots, root) {", "slots, 0) {"),
    "prefix_lower": (
        "prefix_witnessed",
        "gates.extend_from_copies(after);",
        "gates.extend_from_copies(before);",
    ),
    "prefix_upper": (
        "prefix_exact",
        "replay(initial(n), before)",
        "replay(initial(n), after)",
    ),
    "prefix_price": (
        "prefix_optimal",
        "priced(row, plan, claim),",
        "priced(row, plan, 0),",
    ),
    "boundary": (
        "request",
        "return Some(Request::Answer(proof));",
        "let _ = proof_word(words)?;\n        return Some(Request::Answer(proof));",
    ),
}


def altered(source, name):
    fn, before, after = CASES[name]
    i = source.index("fn " + fn + "(")
    j = source.index("\n}", i)
    if source[i:j].count(before) != 1:
        raise ValueError(f"Changed source in {fn}")
    return source[:i] + source[i:j].replace(before, after) + source[j:]


def check(root, source, name):
    variant = altered(source, name)
    (root / TARGET).write_text(variant)
    fn = CASES[name][0]
    job = subprocess.run(
        [
            sys.executable,
            root / "tools/build_kernel.py",
            "--upstream",
            ROOT / "build/rattle",
            "--kit",
            ROOT / "build/community",
            "--work",
            root / "run",
            "--jobs",
            "2",
        ],
        cwd=root,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=420,
    )
    output = re.sub(r"\x1b\[[0-9;]*m", "", job.stdout)
    _, stage, tail = output.partition("Checking theorem witness")
    detail = tail.split("Traceback (most recent call last):")[0].strip()
    print(name, detail[:1000], flush=True)
    rejection = f"error: `{fn}` has goals that its tactic doesn't prove"
    if name == "prefix_price":
        # This mismatch is caught when AnTT applies the contract evidence,
        # before the automatic goal tactic. Require the specific two types.
        eq = "price known.args.row.now known.args.plan.now ≡"
        rejection = f"error: expected type `{eq} known.args.claim`, but this has type `{eq} 0`"
    if (
        not stage
        or job.returncode == 0
        or "Checking verdict witness" in tail
        or rejection not in detail
    ):
        raise RuntimeError(f"Missing theorem rejection for {name}\n{output[-3000:]}")
    return {
        "function": fn,
        "sha256": hashlib.sha256(variant.encode()).hexdigest(),
        "phase": "theorem",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", action="append", choices=CASES)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.out is not None and args.out.exists():
        parser.error("Choose a fresh output")
    code = (ROOT / TARGET).read_text()
    baseline = json.loads((ROOT / "build/native/build.json").read_bytes())
    if baseline["steps"][-1]["kind"] != "verdict" or any(
        hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != sha
        for path, sha in baseline["sources"].items()
    ):
        parser.error("Run make community on these sources before testing mutations")
    results = {}
    for name in args.only or CASES:
        with tempfile.TemporaryDirectory(prefix="reader-") as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "kernel", root / "kernel")
            (root / "tools").mkdir()
            for tool in ("build_kernel.py", "deps.py", "logic.json"):
                shutil.copyfile(ROOT / "tools" / tool, root / "tools" / tool)
            results[name] = check(root, code, name)
    if args.out is not None:
        with args.out.open("x") as f:
            json.dump(results, f, indent=2, sort_keys=True)
            f.write("\n")
    print(f"Rejected {len(results)} checker changes at proof time")


if __name__ == "__main__":
    main()
