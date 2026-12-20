#!/usr/bin/env python3
"""Elaborate the independent AnTT libraries, then run both core checkers.

The fresh directory is intentional. This never reads an object or theorem
from a supplied example, compiler cache or WireWitness evidence bundle.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVISION = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
JOBS = [
    (
        "observability",
        "theory/src/Lib.antt",
        (),
        (
            "necessary",
            "impossible",
            "sufficient",
            "lower-bound",
            "tight",
            "ambiguity",
            "certain",
            "close-table",
            "reachable-iff",
            "transfer-exact",
            "transfer-collision",
        ),
    ),
    (
        "ww",
        "kernel/specs/Lib.antt",
        ("nat",),
        ("sound", "dual-sound", "collision-hit", "bound-sound", "hidden-sound"),
    ),
    (
        "phase",
        "theory/phase/Lib.antt",
        ("nat",),
        ("exact-states", "exact-monitor", "unrestricted-impossible", "missing-request"),
    ),
]


def resolve(name):
    tool = shutil.which(name)
    if tool is None:
        raise SystemExit(f"Cannot find {name}")
    return Path(tool).resolve()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content_receipt(report):
    """AnTT statements use references by name. Bind every emitted hash line."""
    lines = [line for line in report.splitlines() if line.startswith("-- content hash of ")]
    if not lines:
        raise SystemExit("No AnTT content hashes")
    return {
        "lines": len(lines),
        "sha256": hashlib.sha256(("\n".join(lines) + "\n").encode()).hexdigest(),
    }


def run(cmd, env, folder):
    p = subprocess.run(
        check=False,
        args=cmd,
        env=env,
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if p.returncode:
        print(p.stdout[-6000:], file=sys.stderr)
        raise SystemExit(f"{cmd[0]} failed with status {p.returncode}")
    return p.stdout


def check(args, folder):
    upstream = args.upstream.resolve()
    from deps import check_source

    check_source(upstream)
    revision = REVISION
    antt = resolve(args.antt)
    core = resolve(args.core)
    prefix = [resolve(args.runner)] if args.runner else []
    summary = {
        "upstream": revision,
        "tools": {"antt": sha(antt), "antt-core": sha(core)},
        "libraries": {},
    }
    for name, source, extensions, claims in JOBS:
        project = folder / name
        src = project / "src"
        src.mkdir(parents=True)
        cache = project / "artifacts"
        cache.mkdir()
        std = upstream / "antt" / "lib"
        mounts = {"std": str(std)}
        settings = {"name": name, "mounts": mounts}
        if extensions:
            mounts["native"] = str(std / "native")
            settings["native-extensions"] = list(extensions)
        (project / "antt-project.json").write_text(json.dumps(settings))
        bindings = {"Lib.antt": source}
        if name == "phase":
            bindings["Nand.antt"] = "kernel/specs/Lib.antt"
            bindings["Observer.antt"] = "theory/src/Lib.antt"
        for module, path in bindings.items():
            shutil.copyfile(ROOT / path, src / module)
        env = {**os.environ, "ANTT_CACHE_DIR": str(cache)}
        print("Checking", source, flush=True)
        output = run(
            [*prefix, antt, "check", "--arena-nodes", "4194304", "-j", "1", "src"], env, project
        )
        print(output, flush=True)
        counts = re.findall(r"(\d+) declaration\(s\) admitted, 0 rejected, 0 with holes", output)
        if len(counts) != len(bindings):
            raise SystemExit("No complete elaboration receipt")
        entry = {
            "source": source,
            "sha256": sha(src / "Lib.antt"),
            "extensions": list(extensions),
            "declarations": sum(map(int, counts)),
            "claims": {},
        }
        if len(bindings) > 1:
            entry["imports"] = {
                path: sha(src / mod) for mod, path in bindings.items() if mod != "Lib.antt"
            }
        summary["libraries"][name] = entry
        allow = [word for ext in extensions for word in ("--allow-native-ext", ext)]
        for claim in claims:
            goal = f"{name}.{claim}"
            print("Rechecking", goal, flush=True)
            report = run(
                [*prefix, core, "--kernel", "both", *allow, "--show", goal, "--hashes", cache],
                env,
                project,
            )
            (project / (claim + ".txt")).write_text(report)
            key = re.search(
                r'content hash of the statement of "' + re.escape(goal) + r'": ([a-f0-9]{64})', report
            )
            status = re.search(
                r"it rests on (\d+) other items; items that took an answer from native code: (\d+); axioms: none",
                report,
            )
            if not (
                key
                and status
                and report.strip().endswith("passed")
                and "kernel: proved" in report
                and "kernel: new" in report
            ):
                print(report[-1600:], file=sys.stderr)
                raise SystemExit("Expected both checkers, no axioms and a statement hash")
            entry["claims"][claim] = {
                "statement": key[1],
                "content": content_receipt(report),
                "dependencies": int(status[1]),
                "native_items": int(status[2]),
                "axioms": [],
                "kernels": ["new", "proved"],
            }
            print("Accepted", key[1], flush=True)
        for module, path in bindings.items():
            if (src / module).read_bytes() != (ROOT / path).read_bytes():
                raise SystemExit(f"{path} changed during AnTT replay")
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, default=ROOT / "build" / "rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument(
        "--runner", help="optional local Linux compatibility launcher that passes ANTT_CACHE_DIR"
    )
    p.add_argument("--out", type=Path, default=ROOT / "build" / "antt.json")
    p.add_argument("--keep", type=Path, help="fresh directory to retain the objects and logs")
    args = p.parse_args()
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=False)
        result = check(args, args.keep.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ww-antt-") as folder:
            result = check(args, Path(folder))
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(result, f, sort_keys=True, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
