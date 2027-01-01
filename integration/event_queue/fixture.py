"""Reproduce the scope capture and compare 32,768 drives in both RTL versions."""

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PANEL = ("ready", "valid", "tag", "warning")
EXTRA = ("pulse0", "pulse1")


def check(ok, why):
    if not ok:
        raise ValueError(why)


def digest(body):
    return hashlib.sha256(body).hexdigest()


def verify_source():
    original = (ROOT / "soc_event_arbiter.sv").read_text()
    check(
        specialize(original) == (ROOT / "soc_event_arbiter_2.sv").read_text(),
        "Changed two-input specialization",
    )
    before, after = [json.loads((ROOT / p).read_bytes()) for p in ("project.json", "adapted.json")]
    check(before["sources"][1] == "soc_event_arbiter.sv", "Missing original arbiter")
    before["sources"][1] = "soc_event_arbiter_2.sv"
    check(before == after, "The project contract changed")


def specialize(text):
    """The unrolled final prefix combines j with the other lane."""
    key = "    // last prefix level\n"
    assert text.count(key) == 1 and text.count("parameter EVNT_NUM = 256") == 1
    start = text.index(key)
    end = text.index("\n  end\n", start)
    assert text[start:end].count("g[S][j]") == 2
    first = "// WireWitness two-input specialization. EVNT_NUM must be 2.\n"
    lines = """    // S=1, shift by 1 with wraparound.
    g[1][0] = g[0][0] | (p[0][0] & g[0][1]);
    g[1][1] = g[0][1] | (p[0][1] & g[0][0]);"""
    return (
        first
        + text[:start].replace("parameter EVNT_NUM = 256", "parameter EVNT_NUM = 2")
        + lines
        + text[end:]
    )


def simulate(project, wd):
    sources = json.loads((ROOT / project).read_bytes())["sources"]

    def run(*cmd):
        return subprocess.check_output(cmd, cwd=wd, timeout=480)

    run(
        "iverilog",
        "-g2012",
        "-s",
        "bench",
        "-o",
        "run.vvp",
        *(ROOT / p for p in sources),
        ROOT / "bench.sv",
    )
    one = run("vvp", "run.vvp")
    wave = (wd / "dispatch.vcd").read_bytes()
    normalized, removed = re.subn(rb"^\$date\n[^\n]*\n\$end\n", b"", wave)
    check(removed == 1, "Expected one Icarus date field")
    rows = [s for s in run("vvp", "run.vvp", "+enum").splitlines() if s.startswith(b"TRACE ")]
    check(len(rows) == 32768, "Incomplete five-cycle sweep")
    for drive, row in enumerate(rows):
        check(row.startswith(f"TRACE {drive:04x} ".encode()), "Missing or reordered drive")
    check(rows[0x6487] in one.splitlines(), "Capture differs from the corresponding sweep row")
    return normalized, rows


def checked_sweep():
    verify_source()
    with tempfile.TemporaryDirectory(prefix="event-queue-") as tmp:
        original, rows = simulate("project.json", Path(tmp))
        adapted, other = simulate("adapted.json", Path(tmp))
        check(original == adapted == (ROOT / "dispatch.vcd").read_bytes(), "Capture changed")
        check(rows == other, "Front panel or movement accounting changed")
        check(
            digest(b"\n".join(rows) + b"\n")
            == "c4997ac5a6b378a46cef862cea424dec62e4dfdba63776297b025d682d7ee5dd",
            "Changed sweep transcript",
        )
        return rows


if __name__ == "__main__":
    rows = checked_sweep()
    print("Reproduced capture, dispatch before/after each active edge and all", len(rows), "drives")
    print("TRACE SHA-256", digest(b"\n".join(rows) + b"\n"))
