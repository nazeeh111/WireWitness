"""Recheck both native programs with a fresh Bazel output base on x86-64 Linux.

Rebuild Rattle logic and library proofs in a private copy of the pinned tree.
The compiler itself remains trusted. Keep installed binaries untouched.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import build_kernel
import deps
import release
import replay_sources
from deps import BUILD, COMPILER_SHA, LIBS, REVISION, ROOT, sha

TARGETS = {"kernel": "kernel", "replay": "build/standalone"}


def require(test, message):
    if not test:
        raise SystemExit(message)


def setup(folder, source, use_binary):
    """Isolate the selected compiler from any existing bootstrap or SDK."""
    work = folder / "workspace"
    upstream = work / "build/rattle"
    subprocess.run(["git", "clone", "-q", "--local", "--no-checkout", source, upstream], check=True)
    subprocess.run(["git", "-C", upstream, "checkout", "-q", "--detach", REVISION], check=True)
    deps.check_source(upstream)
    binary = Path("rattle/build/rattle")
    if use_binary:
        kit = folder / "compiler"
        package = deps.fetch(
            BUILD / "downloads" / deps.RELEASE, deps.PREFIX + deps.RELEASE, deps.HASHES[deps.RELEASE]
        )
        deps.extract_tools(package, kit)
        compiler = kit / "rattle"
    else:
        compiler = source / binary
        require(
            compiler.is_file() and os.access(compiler, os.X_OK),
            "Run make bootstrap first or explicitly select the pinned compiler.",
        )
    installed = upstream / binary
    installed.parent.mkdir(parents=True, exist_ok=True)
    require(not installed.exists() and not installed.is_symlink(), "Compiler present in source")
    shutil.copy2(compiler, installed)
    require(not (installed.parent / "checked").exists(), "Upstream proof archives present")
    require(sha(compiler) == sha(installed), "Compiler changed while staging")
    for filename in ("MODULE.bazel", ".bazelversion"):
        shutil.copyfile(ROOT / filename, work / filename)
    inputs = replay_sources.sources()
    units = replay_sources.assemble(inputs)
    replay_sources.write_units(units, work / TARGETS["replay"])
    kernel = {k.removeprefix("kernel/"): v for k, v in inputs.items() if k.startswith("kernel/")}
    replay_sources.write_units(kernel, work / TARGETS["kernel"])
    for path in TARGETS.values():
        shutil.copyfile(ROOT / "kernel/BUILD.bazel", work / path / "BUILD.bazel")
    return work, {
        "upstream": REVISION,
        "compiler": sha(installed),
        "compiler_source": "community" if use_binary else "local",
        "inputs": replay_sources.hashes(inputs),
        "replay_units": replay_sources.hashes(units),
        "bazel_files": {
            k: sha(work / k) for k in ("MODULE.bazel", ".bazelversion", "kernel/BUILD.bazel")
        },
    }


def bazel_pair(folder, work, exe, jobs):
    """Use the upstream proved-binary rules. No user rc, prior outputs or proof tarballs."""
    log = folder / "actions.json"
    command = [
        exe,
        "--batch",
        "--ignore_all_rc_files",
        f"--output_base={folder / 'base'}",
        "build",
        f"--jobs={jobs}",
        "--define",
        "checked=off",
        "--incompatible_strict_action_env",
        "--sandbox_default_allow_network=false",
        f"--execution_log_json_file={log}",
        *(f"//{path}:witness" for path in TARGETS.values()),
    ]
    subprocess.run(command, cwd=work, check=True)
    out = work / "bazel-bin"
    pair = {name: out / path / "witness" for name, path in TARGETS.items()}
    return pair, log


def tested(pair):
    before = {key: sha(p) for key, p in pair.items()}
    build_kernel.test_kernel([pair["kernel"]])
    build_kernel.test_replay([pair["replay"]])
    require(before == {key: sha(p) for key, p in pair.items()}, "Executable changed during its tests")
    return before


def check_actions(log):
    """Check each Bazel action against the pinned targets, including test crates."""
    text = log.read_text()
    decoder = json.JSONDecoder()
    pos = 0
    counts = Counter()
    programs = {f"//{target}:witness" for target in TARGETS.values()}
    libraries = {f"@@rattle+//library/{lib}:{lib}" for lib in LIBS}
    crates = programs | libraries
    scopes = {
        "RattleLogic": {"@@rattle+//bazel:checked_logic", "@@rattle+//bazel:checked_linux_logic"},
        "RattleContracts": libraries.copy(),
        "RattleBodies": crates.copy(),
        "RattleInterface": libraries.copy(),
        "RattleTheorem": crates | {label + ".tests" for label in crates},
        "RattleTyping": libraries.copy(),
        "RattleVerdict": programs.copy(),
        "RattlePublish": programs.copy(),
    }
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        row, pos = decoder.raw_decode(text, pos)
        require(not row.get("cacheHit"), "Bazel reported a cache hit")
        name = row["mnemonic"]
        if name.startswith("Rattle"):
            require(
                row.get("runner") in ("linux-sandbox", "processwrapper-sandbox", "local"),
                "Expected a local Rattle action",
            )
            label = row.get("targetLabel", "")
            if label and ":" not in label:
                label += ":" + label.rsplit("/", 1)[-1]
            require(label in scopes.get(name, ()), f"Unexpected or repeated {name} for {label}")
            scopes[name].remove(label)
            counts[name] += 1
    missing = {k: sorted(v) for k, v in scopes.items() if v}
    require(not missing, f"Missing Rattle actions: {missing}")
    return dict(counts)


def release_mode(folder, work, jobs, snapshot):
    """Run the release verdicts with only the newly checked dependencies."""
    bins = work / "bazel-bin"
    matches = list((bins / "external").glob("rattle*/library/core/core.contracts"))
    require(len(matches) == 1, "Missing or ambiguous Bazel library outputs")
    libs = matches[0].parents[1]
    logic = libs.parent / "bazel"
    dest = folder / "contracts"
    dest.mkdir()
    for name in LIBS:
        for suffix in (
            "contracts",
            "contracts.below",
            "contracts.layouts",
            "contracts.records",
            "theorem",
        ):
            f = libs / name / f"{name}.{suffix}"
            require(f.is_file(), f"Bazel did not produce {f.name}")
            (dest / f.name).symlink_to(f.resolve())
    kit = folder / "compiler"
    require(not (kit / "sdk").exists(), "Unexpected SDK in compiler directory")
    (kit / "READY").write_text(REVISION + "\n")
    pair = {}
    for name, package in TARGETS.items():
        out = folder / name
        # Only the compiler and its interfaces are memory-limited. Bazel
        # and the JVM have already exited. The release uses this same cap.
        subprocess.run(
            [
                "bash",
                "-c",
                'ulimit -v 8388608 && exec "$@"',
                "reprove",
                sys.executable,
                "-B",
                ROOT / "tools/build_kernel.py",
                "--kit",
                kit,
                "--upstream",
                work / "build/rattle",
                "--logic",
                logic,
                "--library",
                dest,
                "--jobs",
                str(jobs),
                "--work",
                out,
                *(["--replay"] if name == "replay" else []),
            ],
            cwd=ROOT,
            check=True,
        )
        binary = out / ("wirewitness-" + name)
        receipt = json.loads((out / "build.json").read_bytes())
        ledger = "rattle" if name == "kernel" else "replay"
        expected = json.loads((ROOT / "docs/evidence" / (ledger + ".json")).read_bytes())
        inputs = {k: (v, 0) for k, v in replay_sources.sources().items()}
        for record in (expected, receipt):
            release.checked_build(
                inputs, binary.read_bytes(), record, replay=name == "replay", work=out
            )
        require(
            receipt["cached_logic"] is False and receipt["cached_library"] is False,
            "Expected fresh proof inputs",
        )
        require(
            sha(bins / package / "witness.theorem") == expected["steps"][-2]["sha256"],
            f"The Bazel {name} theorem differs from the release",
        )
        pair[name] = binary
    snapshot["library_theorems"] = {n: sha(dest / (n + ".theorem")) for n in LIBS}
    return pair


def install(pair, receipt, destination):
    """Publish only a complete tested pair, never overwrite an installed checker."""
    receipt["executables"] = {k: sha(v) for k, v in pair.items()}
    destination.mkdir(exist_ok=False, parents=True)
    for k, v in pair.items():
        binary = destination / ("wirewitness-" + k)
        with v.open("rb") as source, binary.open("xb") as out:
            shutil.copyfileobj(source, out)
        binary.chmod(0o755)
        require(sha(binary) == receipt["executables"][k], "Changed checker during copy")
    with (destination / "reprove.json").open("x") as f:
        json.dump(receipt, f, sort_keys=True, indent=2)
        f.write("\n")


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--bazel", default="bazel", help="Bazelisk or Bazel at the pinned version")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument(
        "--out", type=Path, default=BUILD / "reproved", help="new directory for the pair and receipt"
    )
    p.add_argument(
        "--accept-community-compiler",
        action="store_true",
        help="use just the pinned binary tool archive in place of a local bootstrap",
    )
    p.add_argument(
        "--compare-release",
        action="store_true",
        help="require the release-mode rebuild to reproduce all interface, theorem and binary hashes",
    )
    args = p.parse_args()
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64":
        p.error("Both native builds require x86-64 Linux")
    if args.jobs < 1:
        p.error("Choose at least one build job")
    if args.compare_release and not args.accept_community_compiler:
        p.error("The recorded release uses --accept-community-compiler")
    if args.out.exists() or args.out.is_symlink():
        p.error(f"Keep the existing output and choose a new --out directory. Found {args.out}")
    bazel = shutil.which(args.bazel)
    require(bazel, "Install Bazelisk as bazel or pass --bazel")
    source = BUILD / "rattle"
    deps.checkout(source)
    with tempfile.TemporaryDirectory(prefix="ww-proofs-") as temp:
        folder = Path(temp).resolve()
        work, receipt = setup(folder, source, args.accept_community_compiler)
        if args.accept_community_compiler:
            require(receipt["compiler"] == COMPILER_SHA, "Unexpected compiler")
        pair, log = bazel_pair(folder, work, str(Path(bazel).absolute()), args.jobs)
        receipt["actions"] = check_actions(log)
        receipt["bazel_executables"] = tested(pair)
        receipt["bazel_theorems"] = {k: sha(f.with_name("witness.theorem")) for k, f in pair.items()}
        if args.compare_release:
            pair = release_mode(folder, work, args.jobs, receipt)
        require(
            receipt["inputs"] == replay_sources.hashes(replay_sources.sources()),
            "Changed proof inputs",
        )
        receipt["release_comparison"] = args.compare_release
        install(pair, receipt, args.out)
    print("Checked both native programs in", args.out, flush=True)
    if args.compare_release:
        print("Reproduced the recorded release binaries from the freshly proved dependencies.")


if __name__ == "__main__":
    main()
