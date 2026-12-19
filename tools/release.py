#!/usr/bin/env python3
"""Assemble a deterministic source-plus-checker archive. No network or upload."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path

from deps import REVISION, ROOT

VERSION = "0.1.0"
PACKAGE = f"wirewitness-{VERSION}-linux-x86_64"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def files(root=ROOT, notices=None):
    """Take only versioned project material and positive allowlists of build outputs."""
    paths = subprocess.check_output(["git", "-C", root, "ls-files", "-z"]).decode().split("\0")
    result = {}

    def include(file, name, mode):
        if not file.is_file() or file.is_symlink() or name in result:
            raise SystemExit(f"Missing, duplicate or linked file {name}")
        result[name] = (file.read_bytes(), mode)

    for name in paths:
        if not name or name.startswith((".github/", ".gitignore")):
            continue
        if ".env" in Path(name).name or name.startswith((".work/", "build/", "dist/")):
            raise SystemExit(f"Private path in the source manifest {name}")
        include(root / name, name, 0o755 if name == "ww" else 0o644)
    for name in ("README.md", "ww", "docs/demo.html", "kernel/src/main.rt", "LICENSE", "NOTICE"):
        if name not in result:
            raise SystemExit(f"Build from the versioned checkout. Missing {name}")
    binary = root / "build/wirewitness-kernel"
    include(binary, "build/wirewitness-kernel", 0o755)
    header = result["build/wirewitness-kernel"][0]
    if not (header[:6] == b"\x7fELF\x02\x01" and header[18:20] == b"\x3e\x00"):
        raise SystemExit("Expected a Linux x86-64 checker")
    notices = notices or root / "build/community/notices"
    if not (notices / "rattle" / "LICENSE").is_file():
        raise SystemExit("Missing upstream redistribution notices")
    for path in sorted(notices.rglob("*")):
        if path.is_file():
            include(path, "licenses/" + path.relative_to(notices).as_posix(), 0o644)
    manifest = {
        "format": "wirewitness.release/1",
        "name": PACKAGE,
        "version": VERSION,
        "rattle_revision": REVISION,
        "sha256": {k: digest(data) for k, (data, _) in result.items()},
    }
    result["RELEASE.json"] = ((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(), 0o644)
    return result


def pack(output, contents):
    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        output.open("xb") as stream,
        gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w|", format=tarfile.PAX_FORMAT) as bundle,
    ):
        for name, (data, mode) in sorted(contents.items()):
            info = tarfile.TarInfo(f"{PACKAGE}/{name}")
            info.mode = mode
            info.size = len(data)
            info.mtime = 0
            bundle.addfile(info, io.BytesIO(data))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=ROOT / "dist" / (PACKAGE + ".tar.gz"))
    p.add_argument("--notices", type=Path)
    args = p.parse_args()
    contents = files(notices=args.notices)
    pack(args.out, contents)
    line = digest(args.out.read_bytes()) + "  " + args.out.name
    with args.out.with_name(args.out.name + ".sha256").open("x") as sums:
        sums.write(line + "\n")
    print(line)


if __name__ == "__main__":
    main()
