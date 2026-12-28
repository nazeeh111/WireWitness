"""Recheck the real download, then require semantic errors on paired mutations."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_antt
import check_issued

# One-based clock. Zero-based bit in reset | drive | probes | alarm sticky | masks.
CASES = (
    ("matches-block", [(7, 9)]),  # change the byte block alone
    ("aligned", [(2, 3)]),  # probe input-valid bit contradicts the drive
    ("path", [(7, 4)]),  # reference state cannot supply this ready bit
    ("passes", [(5, 8)]),  # claim the sticky level is already high
    ("forces", [(7, 9), (10, 9)]),  # same counts, misses a fault
)


WINDOW = (
    ("matches-block", [(4, 12)]),
    ("driven", [(2, 1)]),  # request changes one bank
    ("reference", [(2, 5)]),  # probe disagrees with the request
    ("passes", [(4, 10)]),  # bad expected sticky level
    ("correspondence", [(3, 12), (2, 12)]),  # earlier low misses the bank 9 fault
)


def change(body, source, edits, *, wide=False):
    """Flip the same bits in the SV commands and in the candidate typed decoding."""
    calls = body.splitlines(keepends=True)
    marker = "\nticks = [\n" if wide else "\nprogram = [\n"
    size = 13 if wide else 11
    start, ticks = source.split(marker)
    rows = ticks.splitlines(keepends=True)
    for edge, bit in edits:
        row = rows[edge - 1]
        line = calls[edge - 1]
        fields = list(re.finditer(r"true|false", row))
        offsets = [k for m in re.finditer(rb"'b([01]+)", line) for k in range(m.start(1), m.end(1))]
        if len(fields) != size or len(offsets) != size:
            raise ValueError(f"Ambiguous test input at edge {edge}")
        field, k = fields[bit], offsets[bit]
        if (field.group() == "true") != (line[k] == ord("1")):
            raise ValueError(f"Mismatched original bit at edge {edge}")
        flip = "false" if field.group() == "true" else "true"
        rows[edge - 1] = row[: field.start()] + flip + row[field.end() :]
        calls[edge - 1] = line[:k] + bytes([line[k] ^ 1]) + line[k + 1 :]
    return b"".join(calls), start + marker + "".join(rows)


def check(folder, *, wide=False):
    name = "wide" if wide else "issued"
    slug = check_issued.WIDE if wide else check_issued.SLUG
    (job,) = [job for job in check_antt.JOBS if job[0] == name]
    args = SimpleNamespace(upstream=ROOT / "build/rattle", antt="antt", core="antt-core", runner=None)
    with patch.object(check_antt, "JOBS", [job]):
        receipt = check_antt.check(args, folder)
    work = folder / name
    lib = work / "src/Lib.antt"
    original = lib.read_text()
    archive, _ = check_issued.archived(check_issued.PAGE.read_bytes(), slug)
    body = check_issued.block(archive["trial.sv"], slug)
    for claim, edits in WINDOW if wide else CASES:
        calls, source = change(body, original, edits, wide=wide)
        (work / "src/Bytes.antt").write_bytes(check_issued.literal(calls))
        lib.write_text(original if claim == "matches-block" else source)
        check = subprocess.run(
            [check_antt.resolve("antt"), "check", "--arena-nodes", "4194304", "-j", "1", "src"],
            cwd=work,
            check=False,
            text=True,
            capture_output=True,
            timeout=180,
            env={**os.environ, "ANTT_CACHE_DIR": str(work / "artifacts")},
        )
        output = check.stdout + check.stderr
        if check.returncode != 1 or not any(
            "TypeMismatch" in line and f"in `{claim}`" in line for line in output.splitlines()
        ):
            raise ValueError(f"Expected a type error in {claim}\n{output[-2300:]}")
        if claim != "matches-block" and "in `matches-block`" in output:
            raise ValueError(f"{claim} failed at byte matching instead of semantics")
        print(f"Rejected changed {name}.{claim}", flush=True)
    return receipt


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ww-issued-") as name:
        check(Path(name))
        check(Path(name), wide=True)
