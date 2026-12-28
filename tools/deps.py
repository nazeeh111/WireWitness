#!/usr/bin/env python3
"""Fetch pinned upstream source, or explicitly opt into community bootstrap artifacts.

No global installation. Every executable and nested proof archive is pinned
before extraction. Never extract links, special files or unselected paths.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
REVISION = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
PREFIX = "https://github.com/suryarajendhran/rattle-builds/releases/download/rattle-3237c1496/"
KIT = "rattle-x86_64-unknown-linux-musl"
RELEASE = KIT + ".tar.gz"
HASHES = {
    RELEASE: "509ed75e6e466a3a7220822d75ddd119bac5bd3feea1ca69dd84c620b00d9859",
    "checked.tar.gz": "5e7eba556b6e8ea40790132df99c77328b25a58ea0beb02f2bbf1f9613d0f785",
}
COMPILER_SHA = "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0"
LIBS = ("core", "os", "access", "global", "heap", "alloc", "std")


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as reader:
        for block in iter(lambda: reader.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def check_source(path):
    revision = subprocess.check_output(["git", "-C", path, "rev-parse", "HEAD"], text=True).strip()
    if revision != REVISION:
        raise SystemExit(f"Expected anthropics/rattle revision {REVISION} at {path}")
    for name in ("rattle", "antt", "x86-model"):
        if not (path / name).is_dir():
            raise SystemExit(f"Missing upstream directory {name}")
    subprocess.run(
        [
            "git",
            "-C",
            path,
            "diff",
            "--exit-code",
            "--quiet",
            "HEAD",
            "--",
            "rattle",
            "antt",
            "x86-model",
        ],
        check=True,
    )


def checkout(path):
    if not path.exists():
        path.mkdir(parents=True)

        def git(*args):
            subprocess.run(["git", "-C", path, *args], check=True)

        git("init", "-q")
        git("fetch", "--depth=1", "https://github.com/anthropics/rattle.git", REVISION)
        git("checkout", "--detach", "--quiet", REVISION)
    check_source(path)
    print(f"Source {path} at {REVISION}", flush=True)


def fetch(file, url, expected, *, headers=()):
    """Publish only complete, verified bytes. Preserve existing cache entries."""
    file.parent.mkdir(exist_ok=True, parents=True)
    if not file.exists() and not file.is_symlink():
        print("Downloading", url, flush=True)
        # The exclusive link also handles two processes fetching the same
        # pin. A failed download cannot turn into a persistent cache error.
        with tempfile.NamedTemporaryFile(dir=file.parent) as stream:
            subprocess.run(
                [
                    "curl",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "-fsSL",
                    "--max-time",
                    "900",
                    "--retry",
                    "2",
                    *(arg for line in headers for arg in ("--header", line)),
                    url,
                ],
                stdout=stream,
                check=True,
            )
            staged = Path(stream.name)
            if sha(staged) != expected:
                raise SystemExit(f"Digest mismatch for download from {url}")
            try:
                file.hardlink_to(staged)
            except FileExistsError:
                pass
    if file.is_symlink() or not file.is_file() or sha(file) != expected:
        raise SystemExit(f"Digest mismatch for {file}. Inspect and move it before retrying.")
    return file


def copy_regular(tar, m, path, root):
    if (
        not m.isfile()
        or m.size < 0
        or m.size > 4 * 1024**3
        or not path.resolve().is_relative_to(root.resolve())
    ):
        raise ValueError(f"Refusing archive entry {m.name}")
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("xb") as output, tar.extractfile(m) as data:
        shutil.copyfileobj(data, output, 1 << 20)


def extract_tools(archive, out):
    with tarfile.open(archive, "r|gz") as tar:
        for m in tar:
            if not m.isfile():
                continue
            name = PurePosixPath(m.name)
            if name.parts[:1] != (KIT,) or ".." in name.parts:
                raise ValueError(m.name)
            path = out / name.relative_to(KIT)
            if len(name.parts) == 2 and name.name in ("rattle", "antt", "antt-core"):
                copy_regular(tar, m, path, out)
                path.chmod(0o755)
            elif name.parts[1:2] == ("notices",):
                copy_regular(tar, m, path, out)
    if sha(out / "rattle") != COMPILER_SHA:
        raise ValueError("Unexpected compiler digest")


def extract_sdk(archive, out):
    wanted = {
        name + suffix
        for name in LIBS
        for suffix in (
            ".contracts",
            ".contracts.below",
            ".contracts.layouts",
            ".contracts.records",
            ".theorem",
        )
    }
    written = set()
    with tarfile.open(archive, "r|gz") as stream:
        for item in stream:
            if not item.isfile() or not item.name.endswith(".tar"):
                continue
            with tarfile.open(fileobj=stream.extractfile(item), mode="r|") as tar:
                for m in tar:
                    if not m.isfile():
                        continue
                    path = PurePosixPath(m.name)
                    if path.is_absolute() or ".." in path.parts:
                        raise ValueError(m.name)
                    if path.parts[:2] in (
                        ("bazel", "checked_logic"),
                        ("bazel", "checked_linux_logic"),
                    ):
                        dest = out / path.relative_to("bazel")
                    elif len(path.parts) == 3 and path.parts[0] == "library" and path.name in wanted:
                        dest = out / path.name
                        written.add(path.name)
                    else:
                        continue
                    copy_regular(tar, m, dest, out)
    if written != wanted or any(
        not (out / name).is_dir() for name in ("checked_logic", "checked_linux_logic")
    ):
        raise SystemExit(f"Incomplete dependency cache. Missing {sorted(wanted - written)}")


def prepare_output(path):
    """Allow empty directory scaffolding, never an existing kit or a linked path."""
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise SystemExit(f"Choose a new directory for the community kit. Found {path}")
    path.mkdir(parents=True, exist_ok=True)
    if any(p.is_symlink() or not p.is_dir() for p in path.rglob("*")):
        raise SystemExit(f"Community output must be empty. Inspect {path} before retrying.")


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--upstream", type=Path, default=BUILD / "rattle")
    p.add_argument(
        "--accept-community-sdk",
        action="store_true",
        help="trust pinned third-party binaries and library proofs",
    )
    p.add_argument("--cache", type=Path, default=BUILD / "downloads")
    p.add_argument("--output", type=Path, default=BUILD / "community")
    args = p.parse_args()
    checkout(args.upstream)
    if args.accept_community_sdk:
        prepare_output(args.output)
        files = {k: fetch(args.cache / k, PREFIX + k, h) for k, h in HASHES.items()}
        print("Extracting tools and license notices", flush=True)
        extract_tools(files[RELEASE], args.output)
        print("Extracting cached logic and library proofs", flush=True)
        extract_sdk(files["checked.tar.gz"], args.output / "sdk")
        (args.output / "READY").write_text(REVISION + "\n")
        print("Pinned community dependencies ready in", args.output)


if __name__ == "__main__":
    main()
