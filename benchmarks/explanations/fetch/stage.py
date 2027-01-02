"""Rebuild the four-edge capture and all 4096 binary histories with Icarus."""

import argparse
import hashlib
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
PINS = {
    "serv_aligner.v": "adeff8f442db6c93f48e551721146b40c398ab14dcb5b22339746329e7a24f3b",
    "LICENSE": "d9a1bd691f04280a8369a4aa69b6be20c0e2ee6d164a17ad8a8ef49da8ea0ea9",
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def stage(root, folder):
    """Create a separate ready-to-import project. Preserve the source and license."""
    folder.mkdir()
    for name, digest in PINS.items():
        raw = (root / "integration/serv" / name).read_bytes()
        if sha(raw) != digest:
            raise ValueError(f"Changed SERV input {name}")
        (folder / name).write_bytes(raw)
    for name in ("bench.sv", "fetch.sv", "project.json"):
        (folder / name).write_bytes((HERE / name).read_bytes())

    def run(*args):
        return subprocess.check_output(args, cwd=folder, timeout=120)

    run("iverilog", "-g2012", "-s", "bench", "-o", "sim", "serv_aligner.v", "fetch.sv", "bench.sv")
    incident = run("vvp", "sim").splitlines()
    capture = folder / "fetch.vcd"
    stable, removed = re.subn(rb"^\$date\n[^\n]*\n\$end\n", b"", capture.read_bytes())
    if removed != 1:
        raise ValueError("Expected exactly one Icarus VCD date")
    capture.write_bytes(stable)
    lines = [row for row in run("vvp", "sim", "+enumerate").splitlines() if row.startswith(b"TRACE ")]
    (folder / "sim").unlink()
    if len(lines) != 4096 or lines[0o1634] not in incident:
        raise ValueError("The exhaustive replay must include the captured drive")
    rows = []
    for drive, row in enumerate(lines):
        if not re.fullmatch(rb"TRACE [0-9a-f]{3} [0-9a-f] [0-9a-f]", row):
            raise ValueError("Invalid RTL response")
        number, panel, signature = [int(field, 16) for field in row.split()[1:]]
        if number != drive:
            raise ValueError("Missing or reordered drive")
        rows.append((number, panel, signature))
    sweep = b"\n".join(lines) + b"\n"
    (folder / "sweep.txt").write_bytes(sweep)
    return stable, rows, sha(sweep)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="repository or distribution root")
    parser.add_argument("folder", type=Path, help="fresh staging directory")
    args = parser.parse_args()
    stable, rows, digest = stage(args.root, args.folder)
    print("Icarus histories", len(rows))
    print("Normalized VCD", sha(stable))
    print("Ordered sweep", digest)
