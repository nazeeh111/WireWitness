"""Capture one memory collision, optionally checking every drive and RAM seed."""

import argparse
import hashlib
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
PINS = {
    "fifomem.v": "a6cb3d3ebf74e5a9681829a8e4d3303347815fd48cf8f246d973fcdcf9fea555",
    "LICENSE": "eaf3d24afd9835e3f892a3480f2afbb0dbb349651b0ca6b484e88a38c04a84bb",
}
DRIVE = 0o0362


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stage(folder, sweep=False):
    inputs = {
        name: (HERE / name).read_bytes() for name in (*PINS, "readback.sv", "bench.sv", "project.json")
    }
    for name, sha in PINS.items():
        if digest(inputs[name]) != sha:
            raise ValueError(f"Changed upstream input {name}")
    folder.mkdir()
    for name, raw in inputs.items():
        (folder / name).write_bytes(raw)

    def run(*args):
        return subprocess.check_output(args, cwd=folder, timeout=180)

    rows = []
    try:
        run("iverilog", "-g2012", "-s", "bench", "-o", "sim", "fifomem.v", "readback.sv", "bench.sv")
        incident = run("vvp", "sim").splitlines()
        wave = folder / "readback.vcd"
        clean, count = re.subn(rb"^\$date\n[^\n]*\n\$end\n", b"", wave.read_bytes())
        if count != 1:
            raise ValueError("Expected exactly one Icarus VCD date")
        wave.write_bytes(clean)
        if sweep:
            lines = [s for s in run("vvp", "sim", "+sweep").splitlines() if s.startswith(b"TRACE ")]
            if len(lines) != 4096 or lines[DRIVE] not in incident:
                raise ValueError("Missing rows or different response for recorded drive")
            for drive, row in enumerate(lines):
                if not re.fullmatch(rb"TRACE [0-9a-f]{3}( [0-9a-f]){4}", row):
                    raise ValueError("Invalid simulation output")
                values = tuple(int(s, 16) for s in row.split()[1:])
                if values[0] != drive:
                    raise ValueError("Missing or reordered drive")
                rows.append(values)
            (folder / "sweep.txt").write_bytes(b"\n".join(lines) + b"\n")
    finally:
        (folder / "sim").unlink(missing_ok=True)
    return clean, rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="fresh destination for the runnable project")
    parser.add_argument("--sweep", action="store_true", help="also check all drives and RAM seeds")
    args = parser.parse_args()
    data, rows = stage(args.folder, args.sweep)
    if data != (HERE / "readback.vcd").read_bytes():
        raise ValueError("Captured waveform differs")
    print("VCD SHA-256", digest(data))
    if rows:
        print("Icarus checked", len(rows), "histories, each with four initial RAM images")
        print("Sweep SHA-256", digest((args.folder / "sweep.txt").read_bytes()))
