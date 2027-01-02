"""Recreate one FIFO scope window or also sweep all 4096 binary drives."""

import argparse
import hashlib
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = "integration/stream_fifo/sfifo.v"
PIN = "76a653781f1ecca1c1da92c4e5105ecd5d0f832b13cbfd31300ec88d9947e0c1"
DRIVE = 0o4702


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def play(source, folder, sweep=False):
    if digest(source) != PIN:
        raise ValueError("Wrong FIFO revision")
    folder.mkdir()
    (folder / "sfifo.v").write_bytes(source)
    for name in ("drain.sv", "bench.sv", "project.json"):
        (folder / name).write_bytes((HERE / name).read_bytes())

    def run(*cmd):
        return subprocess.check_output(cmd, cwd=folder, timeout=180)

    rows = []
    run("iverilog", "-g2012", "-s", "bench", "-o", "sim", "sfifo.v", "drain.sv", "bench.sv")
    try:
        incident = run("vvp", "sim").splitlines()
        vcd = folder / "drain.vcd"
        clean, count = re.subn(rb"^\$date\n[^\n]*\n\$end\n", b"", vcd.read_bytes())
        if count != 1:
            raise ValueError("Unexpected Icarus VCD date")
        vcd.write_bytes(clean)
        if sweep:
            lines = [s for s in run("vvp", "sim", "+sweep").splitlines() if s.startswith(b"TRACE ")]
            if len(lines) != 4096 or lines[DRIVE] not in incident:
                raise ValueError("Bad sweep length or incident replay")
            for i, line in enumerate(lines):
                if not re.fullmatch(rb"TRACE [0-9a-f]{3}( [0-9a-f]){5}", line):
                    raise ValueError("Unexpected result encoding")
                row = tuple(int(s, 16) for s in line.split()[1:])
                if row[0] != i:
                    raise ValueError("Missing or reordered drive")
                rows.append(row)
            (folder / "sweep.txt").write_bytes(b"\n".join(lines) + b"\n")
    finally:
        (folder / "sim").unlink()
    return clean, rows


def stage(root, folder, sweep=False):
    return play((root / SOURCE).read_bytes(), folder, sweep)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="source distribution or repository root")
    parser.add_argument("folder", type=Path, help="fresh destination directory")
    parser.add_argument("--sweep", action="store_true", help="also run all drives in order")
    args = parser.parse_args()
    data, rows = stage(args.root, args.folder, args.sweep)
    if data != (HERE / "drain.vcd").read_bytes():
        raise ValueError("Capture changed")
    print("VCD SHA-256", digest(data))
    if rows:
        print("Icarus histories", len(rows))
        print("Sweep SHA-256", digest((args.folder / "sweep.txt").read_bytes()))
