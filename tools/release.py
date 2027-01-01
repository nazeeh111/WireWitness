#!/usr/bin/env python3
"""Assemble a deterministic source-plus-checker archive. No network or upload."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import replay_sources
from deps import COMPILER_SHA, LIBS, REVISION, ROOT, sha

sys.path.insert(0, str(ROOT / "src"))
from wirewitness import __version__ as VERSION

PACKAGE = f"wirewitness-{VERSION}-linux-x86_64"
CHECKER = "wirewitness-kernel-linux-x86_64"
# Sorted relative paths and their SHA-256 map in the pinned community kit
# (tools/deps.py). Review both when updating the upstream toolchain.
NOTICE_PATHS = "ae0a61122cc1b58c659320c9e5a2579b944f794feafba212fa82e207ac5f6eda"
NOTICE_CONTENTS = "c9d6050f9050a975c0648e75f2fa8b782702fed183442a4a5bf1581f9c29ffc4"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def notice_files(folder):
    """Validate the inventory before reading files from an external directory."""
    names = []
    for path in folder.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise SystemExit("Linked or special file in redistribution notices")
        if path.is_file():
            names.append(path.relative_to(folder).as_posix())
    names.sort()
    if digest(json.dumps(names).encode()) != NOTICE_PATHS:
        raise SystemExit("Redistribution notice inventory differs from the pinned kit")
    files = {name: (folder / name).read_bytes() for name in names}
    hashes = {name: digest(data) for name, data in files.items()}
    if digest(json.dumps(hashes, sort_keys=True).encode()) != NOTICE_CONTENTS:
        raise SystemExit("Redistribution notice contents differ from the pinned kit")
    return files


def check_steps(receipt, *, work=None):
    """Validate the complete ordered build record, including stripped release receipts."""
    expected = [("interface", name) for name in LIBS] + [
        ("theorem", "witness"),
        ("verdict", "witness"),
    ]
    if not isinstance(receipt, dict):
        raise SystemExit("Expected a Rattle build record")
    steps = receipt.get("steps")
    if (
        receipt.get("compiler") != COMPILER_SHA
        or receipt.get("upstream") != REVISION
        or type(receipt.get("cached_logic")) is not bool
        or type(receipt.get("cached_library")) is not bool
        or not isinstance(steps, list)
        or len(steps) != len(expected)
    ):
        raise SystemExit("Incomplete Rattle build or different toolchain")
    for step, (kind, crate) in zip(steps, expected, strict=True):
        if (
            not isinstance(step, dict)
            or (step.get("kind"), step.get("crate")) != (kind, crate)
            or not isinstance(step.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", step["sha256"])
        ):
            raise SystemExit(f"Invalid Rattle build step for {kind} {crate}")
        # The intermediate files are present in a fresh compiler run.
        # Only the final executable is distributed in release archives.
        if work is not None and kind != "verdict":
            path = work / (f"{crate}.rti" if kind == "interface" else "witness.theorem")
            if path.is_symlink() or not path.is_file() or sha(path) != step["sha256"]:
                raise SystemExit(f"Missing or changed Rattle build output {path.name}")


def checked_build(tree, binary, receipt, *, replay=False, work=None):
    """Tie the shipped ELF to the recorded compiler run and exact source inputs."""
    check_steps(receipt, work=work)
    sources = {
        name: digest(data)
        for name, (data, _) in tree.items()
        if name.startswith("kernel/") and name.endswith((".rt", ".antt"))
    }
    if replay:
        components = {
            path: data
            for path, (data, _) in tree.items()
            if path in sources
            or path == "tools/replay_sources.py"
            or (path.startswith("replay/") and path.endswith((".rt", ".antt")))
        }
        if set(components) != set(replay_sources.SOURCES) or receipt.get("profile") != "replay":
            raise SystemExit("Incomplete set of replay sources or wrong Rattle profile")
        sources = replay_sources.hashes(components)
        if sources != receipt.get("sources"):
            raise SystemExit("Changed replay proof input")
        units = replay_sources.assemble(components)
        if receipt.get("units") != replay_sources.hashes(units):
            raise SystemExit("Assembled replay program differs from its proof inputs")
    if (
        not sources
        or receipt.get("sources") != sources
        or receipt["steps"][-1]["sha256"] != digest(binary)
    ):
        raise SystemExit("Checker or proof inputs differ from the recorded Rattle build")


def files(root=ROOT, notices=None):
    """Take only versioned project material and positive allowlists of build outputs."""
    git = ["git", "-C", root]
    if subprocess.run([*git, "diff", "--quiet", "HEAD", "--"], check=False).returncode:
        raise SystemExit("Build release archives from a clean tracked checkout")
    commit = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    paths = subprocess.check_output([*git, "ls-files", "--stage", "-z"]).decode().split("\0")
    result = {}

    def include(file, name, mode):
        if not file.is_file() or file.is_symlink() or name in result:
            raise SystemExit(f"Missing, duplicate or linked file {name}")
        result[name] = (file.read_bytes(), mode)

    for record in filter(None, paths):
        entry, name = record.split("\t", 1)
        mode, _, stage = entry.split()
        if mode not in ("100644", "100755") or stage != "0":
            raise SystemExit(f"Unexpected source entry {name}")
        if name.startswith((".github/", ".gitignore")):
            continue
        if ".env" in Path(name).name or name.startswith((".work/", "build/", "dist/")):
            raise SystemExit(f"Private path in the source manifest {name}")
        include(root / name, name, int(mode, 8) & 0o777)
    for name in (
        "README.md",
        "ww",
        "docs/demo.html",
        "docs/scan.html",
        "docs/horizon.html",
        "docs/state.html",
        "docs/allocation.html",
        "docs/loss.html",
        "docs/deep.html",
        "docs/trial.html",
        "docs/drive.html",
        "docs/recover.html",
        "docs/phase.html",
        "kernel/src/main.rt",
        "LICENSE",
        "NOTICE",
    ):
        if name not in result:
            raise SystemExit(f"Build from the versioned checkout. Missing {name}")

    def include_checker(name, folder, fallback):
        path = "build/wirewitness-" + name
        include(root / path, path, 0o755)
        header = result[path][0]
        if not (header[:6] == b"\x7fELF\x02\x01" and header[18:20] == b"\x3e\x00"):
            raise SystemExit(f"Expected a Linux x86-64 executable for {name}")
        receipt = root / "build" / folder / "build.json"
        work = receipt.parent if receipt.exists() else None
        if work is None:
            receipt = root / "docs/evidence" / fallback
        build = json.loads(receipt.read_bytes())
        checked_build(result, header, build, replay=name == "replay", work=work)
        for step in build["steps"]:
            step.pop("seconds", None)
        return build

    build = include_checker("kernel", "native", "rattle.json")
    replay = include_checker("replay", "stream", "replay.json")
    if notices is None:
        notices = root / "build/community/notices"
        if not (notices / "rattle/LICENSE").exists():
            notices = root / "build/replay/notices"
    if not (notices / "rattle" / "LICENSE").is_file():
        raise SystemExit("Missing upstream redistribution notices")
    for name, data in notice_files(notices).items():
        key = "licenses/" + name
        if key in result:
            raise SystemExit(f"Duplicate redistribution notice {key}")
        result[key] = (data, 0o644)
    manifest = {
        "format": "wirewitness.release/2",
        "replay_build": replay,
        "name": PACKAGE,
        "version": VERSION,
        "source_commit": commit,
        "rattle_revision": REVISION,
        "checker_build": build,
        "sha256": {k: digest(data) for k, (data, _) in result.items()},
    }
    result["RELEASE.json"] = ((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(), 0o644)
    return result


def checker_files(contents):
    """Derive the wheel companion from the checked full distribution.

    Its identity depends only on the two programs, proof and build sources and notices.
    Repacking the Python host leaves all of these bytes untouched.
    """
    manifest = json.loads(contents["RELEASE.json"][0])
    required = {
        "LICENSE",
        "NOTICE",
        "licenses/rattle/LICENSE",
        "tools/deps.py",
        "tools/logic.json",
        "tools/build_kernel.py",
        "tools/replay_sources.py",
    }
    result = {
        key: pair
        for key, pair in contents.items()
        if key in required or key.startswith(("licenses/", "kernel/", "replay/"))
    }
    if not required <= result.keys():
        raise SystemExit("Checker distribution has incomplete notices or sources")
    for name, field in (("kernel", "checker_build"), ("replay", "replay_build")):
        key = f"wirewitness-{name}"
        program, mode = contents["build/" + key]
        checked_build(result, program, manifest[field], replay=name == "replay")
        if mode != 0o755:
            raise SystemExit(f"Expected an executable for {key}")
        result[key] = program, mode
    info = {
        "format": "wirewitness.checker/2",
        "checker_build": manifest["checker_build"],
        "replay_build": manifest["replay_build"],
        "sha256": {k: digest(data) for k, (data, _) in result.items()},
    }
    result["CHECKER.json"] = (json.dumps(info, sort_keys=True, indent=2) + "\n").encode(), 0o644
    return result


def pack(output, contents, package=PACKAGE):
    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        output.open("xb") as stream,
        gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=0, compresslevel=9) as gz,
        tarfile.open(fileobj=gz, mode="w|", format=tarfile.PAX_FORMAT) as bundle,
    ):
        for name, (data, mode) in sorted(contents.items()):
            info = tarfile.TarInfo(f"{package}/{name}")
            info.mode = mode
            info.size = len(data)
            info.mtime = 0
            bundle.addfile(info, io.BytesIO(data))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path)
    p.add_argument(
        "--checker-only",
        action="store_true",
        help="package both checkers, their build inputs and notices for use with the wheel",
    )
    p.add_argument("--notices", type=Path)
    args = p.parse_args()
    contents = files(notices=args.notices)
    package = CHECKER if args.checker_only else PACKAGE
    if args.checker_only:
        contents = checker_files(contents)
    if args.out is None:
        args.out = ROOT / "dist" / (package + ".tar.gz")
    pack(args.out, contents, package)
    line = digest(args.out.read_bytes()) + "  " + args.out.name
    with args.out.with_name(args.out.name + ".sha256").open("x") as sums:
        sums.write(line + "\n")
    print(line)


if __name__ == "__main__":
    main()
