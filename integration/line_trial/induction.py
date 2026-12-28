"""Check the six-phase projection directly against the pinned RTL with Yosys SAT.

Each time step samples settled binary inputs and advances one rising edge.
No initial register values are assumed in the three inductive queries. The
relation leaves x unconstrained only in the idle phase. A separate witness
starts with all registers undefined and reaches every phase.
"""

import hashlib
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
PHASES = range(6)


def script():
    # The last sample of a -seq N query sees the first N-1 updates.
    witness = " ".join(f"-set-at {p + 2} phase {p} -set-at {p + 2} related 1" for p in PHASES)
    sat = "sat -enable_undef -set-def-inputs"
    launch = "-set-init-undef -set rst 0 -set-at 1 rst 1 -set req 0 -set-at 2 req 1"
    busy = f"{sat} -seq 3 {launch} -set oe 0 -prove-skip 2 -prove busy"
    return f"""read_verilog -sv draw_line_1d.sv line_source.sv
hierarchy -check -top line_source
proc
flatten
cd line_source
expose w:line.state
rename line.state rtl_state
cd ..
read_verilog -sv line_relation.sv
hierarchy -check -top line_relation
proc
flatten
opt_clean
check -assert

# Reset from an arbitrary state. Even on reset, req and oe are free.
{sat} -seq 2 -set-at 1 rst 1 -prove-skip 1 -prove phase 0 -prove related 1 -verify
# Preservation under every command, including another reset.
{sat} -seq 2 -set-at 1 related 1 -prove-skip 1 -prove related 1 -verify
# Drawing and pixel validity at the current sample.
{sat} -seq 1 -set-at 1 related 1 -prove visible 1 -verify

# Reach all six related states with x still undefined after reset.
{sat} -seq 7 {launch} -set oe 1 -set-at 1 oe 0 -set-all-undef-at 2 x {witness} -show phase
# Invert one expected busy bit on the same reset/start/pause drive.
{busy} 1 -verify
{busy} 0 -falsify
"""


def check(work: Path):
    """Leave the exact commands and log in a new subdirectory."""
    folder = work / "induction"
    folder.mkdir(parents=True)
    expected = json.loads((HERE / "inputs.json").read_bytes())["sha256"]
    hashes = {}
    for name in ("draw_line_1d.sv", "line_source.sv", "line_relation.sv"):
        data = (HERE / name).read_bytes()
        hashes[name] = hashlib.sha256(data).hexdigest()
        if name != "line_relation.sv" and hashes[name] != expected[name]:
            raise ValueError(f"Changed line study source {name}")
        (folder / name).write_bytes(data)

    commands = script().encode()
    (folder / "proof.ys").write_bytes(commands)
    log = folder / "yosys.log"
    with log.open("wb") as dst:
        subprocess.run(
            ["yosys", "-Q", "-T", "proof.ys"],
            cwd=folder,
            stdout=dst,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=300,
        )
    passed = "SAT proof finished - no model found: SUCCESS!"
    reached = "SAT solving finished - model found:"
    rejected = "SAT proof finished - model found: FAIL!"
    outcomes = [line for line in log.read_text().splitlines() if line.startswith("SAT ")]
    if outcomes != [passed, passed, passed, reached, passed, rejected]:
        raise ValueError(f"Incomplete line projection check in {log}")
    return {
        "engine": "yosys-sat",
        "inputs_sha256": hashes,
        "script_sha256": hashlib.sha256(commands).hexdigest(),
        "reset": True,
        "step": True,
        "visible": True,
        "reached": list(PHASES),
        "inverted_busy_rejected_at": 3,
    }
