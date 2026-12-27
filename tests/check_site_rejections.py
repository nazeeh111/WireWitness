"""Require the named type error after each change to the trial-site proof."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_antt

CASES = [
    ("keep", "take _ false tail = tail", "take _ false tail = []"),
    ("step", "step true p q eq = inl refl", "step true p q eq = inr (refl, true≢false)"),
    (
        "site-coverage",
        "mark e x false → f x ≡ true → hit l e ≡ true",
        "mark e x true → f x ≡ true → hit l e ≡ true",
    ),
    ("site-clocks", "(le_trans costs budget)", "(le_trans budget costs)"),
]


def check(folder):
    (job,) = [job for job in check_antt.JOBS if job[0] == "sites"]
    args = SimpleNamespace(upstream=ROOT / "build/rattle", antt="antt", core="antt-core", runner=None)
    # First require a successful elaboration and both kernel checks of
    # the unchanged theorem in the same fresh project.
    with patch.object(check_antt, "JOBS", [job]):
        check_antt.check(args, folder)
    work = folder / "sites"
    source = work / "src/Lib.antt"
    original = source.read_text()
    for claim, old, new in CASES:
        if original.count(old) != 1:
            raise ValueError(f"{claim} mutation is no longer unique")
        source.write_text(original.replace(old, new))
        r = subprocess.run(
            [check_antt.resolve("antt"), "check", "--arena-nodes", "4194304", "-j", "1", "src"],
            cwd=work,
            check=False,
            text=True,
            capture_output=True,
            timeout=120,
            env={**os.environ, "ANTT_CACHE_DIR": str(work / "artifacts")},
        )
        expected = f"in `{claim}`"
        if r.returncode != 1 or not any(
            "TypeMismatch" in line and expected in line for line in (r.stdout + r.stderr).splitlines()
        ):
            raise ValueError(f"Expected a type error in {claim}\n{(r.stdout + r.stderr)[-1500:]}")
        print(f"Rejected changed {claim}", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ww-sites-") as name:
        check(Path(name))
