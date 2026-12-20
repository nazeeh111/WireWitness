"""Ask the real elaborator to reject broken claims about the published FIFO tape."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_tape import source
from deps import check_source
from quote import settings

# Deliberately false. Keep the original successful proof in the same module.
# The first two leaves differ on bit 9, so reusing lane one must fail.
BAD = """
wrong-gate : correct tape75 10 (5, 5) ≡ true
wrong-gate = refl

forward-read : correct tape75 10 (10, 10) ≡ true
forward-read = refl

shifted-page : checked tape75 11 part75-0 ≡ true
shifted-page = refl

wrong-high : (tape75 389).1 ≡ 0
wrong-high = refl

out-of-range : ltb 390 (10 + length gates75) ≡ true
out-of-range = refl

wrong-lane : inputs tape75 0 10 0 ≡ inputs tape75 1 10 0
wrong-lane = refl

unbound-bit : inputs tape75 0 10 0 ≡ seeds75
unbound-bit = refl

damaged-wire : correct (λ j. cond (eqb j 10) (0, 0) (tape75 j)) 10 (4, 4) ≡ true
damaged-wire = refl
"""


def check(upstream, folder):
    check_source(upstream)
    text, _, _ = source((ROOT / "docs/evidence/recurrence/closed.ww").read_bytes(), 75)
    expected = set(re.findall(r"^([a-z-]+) = refl$", BAD, re.MULTILINE))
    (folder / "src").mkdir()
    (folder / "antt-project.json").write_text(json.dumps(settings(upstream)))
    (folder / "src/Lib.antt").write_text(text + BAD)
    p = subprocess.run(
        [
            "antt",
            "check",
            "--no-cache",
            "--arena-nodes",
            "4194304",
            "--memory-limit",
            "512MiB",
            "-j",
            "1",
            "src",
        ],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    log = p.stdout + p.stderr
    failed = set(re.findall(r"TypeMismatch: in `([a-z-]+)`", log))
    if (
        p.returncode != 1
        or not expected
        or failed != expected
        or f"declaration(s) admitted, {len(expected)} rejected, 0 with holes" not in log
        or "memory-limit:" in log
    ):
        raise SystemExit("Unexpected rejection result\n" + log[-2600:])
    print(f"Rejected all {len(expected)} false FIFO claims", *sorted(failed))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--keep", type=Path, help="retain generated source in a fresh directory")
    args = p.parse_args()
    if args.keep:
        args.keep.mkdir(exist_ok=False, parents=True)
        check(args.upstream.resolve(), args.keep.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ww-bad-tape-") as temp:
            check(args.upstream.resolve(), Path(temp))
