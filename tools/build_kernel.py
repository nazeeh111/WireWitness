#!/usr/bin/env python3
"""Direct driver for pinned Rattle contracts and proof caches on Linux x86-64.

Use the upstream Bazel route to re-prove all dependencies. This smaller
driver reconstructs the locked logic input and compiles WireWitness with the
same theorem and verdict steps, accepting cached dependency theorems.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path, PurePosixPath

from deps import BUILD, COMPILER_SHA, LIBS, REVISION, ROOT, check_source, sha

DEPS = {
    "core": (),
    "os": ("core",),
    "access": ("core", "os"),
    "global": ("core",),
    "heap": ("core", "access", "os"),
    "alloc": ("core", "global"),
    "std": ("core", "access", "alloc", "global", "heap", "os"),
}


def linux_table(upstream, directory):
    """Implement the pinned logic/linux/table/{model,call_table}.bzl data transform.

    Adapted from Anthropic PBC, 2026. Apache-2.0. This version never evaluates
    Starlark or Python supplied by the checkout.
    """
    lock = upstream / "rattle/logic/linux/table/model.lock"
    children = {}
    for row in lock.read_text().splitlines():
        checksum, file = row.split()
        if file.startswith("/") or ".." in PurePosixPath(file).parts:
            raise ValueError("Invalid model path")
        text = (upstream / "x86-model" / file).read_text()
        if text.startswith("-- Copyright "):
            lines = text.split("\n")
            for i, line in enumerate(lines):
                if line.startswith(("-- SPDX-License-Identifier: ", "-- Modified by ")):
                    text = "\n".join(lines[i + 1 :])
                    break
                if not line.startswith("--"):
                    break
        if hashlib.sha256(text.encode()).hexdigest() != checksum:
            raise SystemExit(f"x86 model check failed at {file}")
        text = re.sub(r"(?<!\w)(?:X86|X86User)\.(?=[A-Z])", "RattleCallTable.", text)
        module = PurePosixPath(file.split("/", 3)[3])
        out = directory / module
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        parent = directory
        for part in module.with_suffix("").parts:
            children.setdefault(parent, {})[part] = None
            parent = parent / part
    for parent, names in children.items():
        if not parent.with_suffix(".antt").exists():
            (parent / "Lib.antt").write_text("".join(f"pub mod {key}\n" for key in names))


def logic_args(upstream, out, linux):
    base = upstream / "rattle"
    meta = (base / "bazel/BUILD.bazel").read_text()
    refs = re.findall(r'"//((?:logic/|antt:)[\w:/-]+)": "(\w+)"', meta)
    mounts = dict(
        re.findall(r'name = "(\w+)",\s+folder = "([\w/-]+)"', (base / "antt/BUILD.bazel").read_text())
    )
    hashes = out / ("linux.hashes" if linux else "logic.hashes")
    options = ["--logic-hashes", hashes]
    lines = []
    for path, name in refs:
        if name == "RattleLinuxHost" and not linux:
            continue
        root = base / ("antt/" + mounts[path[5:]] if path.startswith("antt:") else path) / "src"
        if name == "RattleCallTable":
            root = out / "table" / "src"
        sources = sorted(p.relative_to(root).as_posix() for p in root.rglob("*.antt"))
        if not sources:
            raise SystemExit(f"No AnTT modules for {name}")
        payload = b"".join((root / f).read_bytes() + b"\0" for f in sources)
        key = hashlib.sha256(len(payload).to_bytes(8, "little") + payload).hexdigest()
        lines.append(" ".join([name, key, *sources]) + "\n")
        options += ["--logic", f"{name}={root}"]
    hashes.write_text("".join(lines))
    reference = ROOT / "tools" / "logic.json"
    if sha(hashes) != json.loads(reference.read_text())[hashes.name]:
        raise SystemExit(f"Wrong source closure for {hashes.name}")
    return options


def repeated(flag, items):
    return [v for item in items for v in (flag, item)]


def theorem_flags(work, kernel, base, logic, library):
    """Use the same checked logic and interfaces for builds and rejection tests."""
    flags = base + ["--checked-logic", logic / "checked_logic"]
    flags += repeated("--interface", (work / (name + ".rti") for name in ("core", "std")))
    flags += repeated("--contracts", (library / (name + ".contracts") for name in LIBS))
    for option, folder in (("--antt", "proofs"), ("--spec", "specs")):
        for f in sorted((kernel / folder).rglob("*.antt")):
            flags.extend([option, f"{f.relative_to(kernel / folder).as_posix()}={f}"])
    # Bazel's --untracked mode. We record inputs separately in build.json.
    return [*flags, "--untracked", kernel / "src" / "main.rt"]


def test_replay(command):
    stream = b"771 2\n0 0 515 2 0 0 1 0 1\n1 0 0 0 0 0\n"
    for frame, expected in (
        (stream, 0),
        (b"", 1),
        (stream[:-1], 1),
        (stream + b"0\n", 1),
        (stream.replace(b"515", b"514"), 1),
        (stream.replace(b"771", b"18446744073709551616"), 1),
        (b"771 1\n1 0 0 0 1 1\n", 1),
    ):
        check = subprocess.run(command, input=frame, capture_output=True, timeout=120, check=False)
        if check.returncode != expected or check.stdout or check.stderr:
            raise SystemExit(f"The replay checker failed its self-test for {frame!r}")


def test_kernel(command):
    check = subprocess.run(
        command,
        input=(
            b"771 5\n1 2 3 0 0 0 1 2 2 3 1 20\n0 2 1 3 1 0 0 0 3 4 1 3 1\n"
            b"0 0 1 1 7 3 0 1 2 0 1 2 0 0 7 7 1 0 1 1 0 1 0\n"
            b"0 0 0 3 0 1 2 1 0 0 1 1 0 1 0\n"
            b"0 0 513 1 1 7 3 0 1 2 0 1 2 0 0 7 7 1 0 1 1 0 1 0 1 0 2 0 1 2 0 0\n"
        ),
        check=True,
        capture_output=True,
        timeout=120,
    )
    if check.stdout.split() != [b"1", *([b"0"] * 6), b"1", b"2", b"0", b"0", b"CLOSED"]:
        raise SystemExit("The generated checker failed its positive self-test")
    limited = subprocess.run(
        command,
        input=b"771 1\n1 2 3 0 0 0 1 2 2 3 1 1\n",
        check=False,
        capture_output=True,
        timeout=120,
    )
    if limited.returncode != 1 or limited.stdout.split() != [b"FUEL"]:
        raise SystemExit("The checker failed to distinguish exhausted search from rejection")
    for reject in (
        b"771 1\n1 0 0 0 0 2 0 0 0\n",
        b"771 1\n1 0 0 0 2 100\n",
        b"771 1 1 2 0 0 0 0\n",
        b"771 1 0 2 1 4 1 0 0 0 4 4 1 3 1\n",
        # Rebalanced arithmetic cannot rescue an omitted separator.
        b"771 1\n0 0 1 1 7 3 0 1 2 0 1 2 7 0 7 7 0 0 1 1 0 1 0\n",
        # The price is certified but this detector uses the constant true.
        b"771 1\n0 0 513 1 1 7 3 0 1 2 0 1 2 0 0 7 7 1 0 1 1 0 1 0 1 0 1 0 1 2 0 0\n",
        # Revealing the target invalidates an all-observations collision.
        b"771 1\n0 0 0 3 0 1 2 1 2 0 1 1 0 1 0\n",
    ):
        check = subprocess.run(command, input=reject, check=False, capture_output=True, timeout=120)
        if check.returncode != 1 or b"CLOSED" in check.stdout:
            raise SystemExit("The generated checker failed a negative self-test")


def build(args):
    source = args.upstream.resolve()
    check_source(source)
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=False)
    linux_table(source, work / "table" / "src")
    base = logic_args(source, work, False)
    linux = logic_args(source, work, True)
    print("Verified x86 model and both logic hash lists", flush=True)
    if args.prepare_only:
        return
    community = args.kit.resolve()
    if (community / "READY").read_text() != REVISION + "\n" or sha(
        community / "rattle"
    ) != COMPILER_SHA:
        raise SystemExit("Incomplete or modified toolchain. Run tools/deps.py --accept-community-sdk")
    sdk = community / "sdk"
    logic = args.logic.resolve() if args.logic else sdk
    library = args.library.resolve() if args.library else sdk
    prefix = [args.runner.resolve()] if args.runner else []
    kernel = ROOT / "kernel"
    sources = {
        p.relative_to(ROOT).as_posix(): sha(p)
        for p in sorted(kernel.rglob("*"))
        if p.is_file() and p.suffix in (".rt", ".antt")
    }
    stats = {
        "upstream": REVISION,
        "compiler": COMPILER_SHA,
        "sources": sources,
        "cached_logic": not args.logic,
        "cached_library": not args.library,
        "steps": [],
    }

    if args.replay:
        from replay_sources import assemble, hashes, write_units
        from replay_sources import sources as replay_inputs

        inputs = replay_inputs()
        units = assemble(inputs)
        sources = hashes(inputs)
        stats.update(profile="replay", sources=sources, units=hashes(units))
        kernel = work / "units"
        write_units(units, kernel)

    def step(kind, name, dest, options):
        cmd = [
            *prefix,
            community / "rattle",
            kind,
            "--crate-name",
            name,
            "--threads",
            str(args.jobs),
            "--output",
            dest,
            *options,
        ]
        print("Checking", kind, name, flush=True)
        start = time.monotonic()
        subprocess.run(cmd, check=True, cwd=work)
        if not dest.is_file() or not dest.stat().st_size:
            raise SystemExit(f"No {kind} result")
        stats["steps"].append(
            {
                "kind": kind,
                "crate": name,
                "seconds": round(time.monotonic() - start, 3),
                "sha256": sha(dest),
            }
        )
        (work / "build.json").write_text(json.dumps(stats, indent=2, sort_keys=True) + "\n")

    def interfaces(deps):
        return repeated("--interface", (work / (n + ".rti") for n in deps))

    for name, deps in DEPS.items():
        flags = [
            "--library-crates",
            name,
            *interfaces(deps),
            *repeated("--codegen-interface", (work / (n + ".rtc") for n in deps)),
        ]
        step(
            "interface",
            name,
            work / (name + ".rti"),
            [
                *flags,
                "--codegen-output",
                work / (name + ".rtc"),
                source / f"rattle/library/{name}/src/lib.rt",
            ],
        )

    theorem = work / "witness.theorem"
    options = theorem_flags(work, kernel, base, logic, library)
    step("theorem", "witness", theorem, options)
    binary = work / ("wirewitness-replay" if args.replay else "wirewitness-kernel")
    step(
        "verdict",
        "witness",
        binary,
        [
            *linux,
            "--checked-logic",
            logic / "checked_linux_logic",
            *[library / (n + ".theorem") for n in LIBS],
            theorem,
        ],
    )
    for path, h in sources.items():
        if sha(ROOT / path) != h:
            raise SystemExit("Kernel sources changed during the proof")
    if args.replay:
        if any(sha(kernel / path) != h for path, h in stats["units"].items()):
            raise SystemExit("Assembled replay sources changed during the proof")
        test_replay([*prefix, binary])
    else:
        test_kernel([*prefix, binary])
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with binary.open("rb") as src, args.output.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        args.output.chmod(0o755)
    print("Checked", binary, sha(binary), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, default=BUILD / "rattle")
    p.add_argument("--kit", type=Path, default=BUILD / "community")
    p.add_argument("--replay", action="store_true", help="build the silent replay process")
    p.add_argument("--work", type=Path, help="fresh directory")
    p.add_argument("--output", type=Path, help="optionally install to a fresh path")
    p.add_argument(
        "--logic", type=Path, help="own trusted, freshly checked logic subtree instead of SDK"
    )
    p.add_argument(
        "--library", type=Path, help="own trusted, fresh contracts and theorems instead of SDK"
    )
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--runner", type=Path, help="optional executable to launch Linux ELF files")
    p.add_argument(
        "--prepare-only", action="store_true", help="check source closure without a compiler"
    )
    args = p.parse_args()
    if not args.work:
        args.work = BUILD / ("stream" if args.replay else "native")
    if args.jobs < 1:
        p.error("Use at least one thread")
    build(args)


if __name__ == "__main__":
    main()
