"""Re-prove the assembled checker, then require specific Rattle theorem failures."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not sys.path or sys.path[0] != str(ROOT / "tools"):
    sys.path.insert(0, str(ROOT / "tools"))
import build_kernel
from deps import BUILD, COMPILER_SHA, REVISION, check_source, sha
from replay_sources import assemble, hashes, sources, write_units

# Each edit is local to one function. Keep every specification and proof
# fixed, including the process and return contracts.
TARGET = "src/main.rt"
CASES = {
    "descriptor": ("receive", "io::read(0", "io::read(2"),
    "bytes": ("receive", "input.extend_from_bytes(chunk);", "input.extend_from_bytes(&buffer);"),
    "read-error": ("receive", "Err(_) => return 2", "Err(_) => return 0"),
    "status": ("verdict", "None => 1", "None => 0"),
    "delimiter": ("decimal", "n == 32 ||", "n == 33 ||"),
    "radix": ("decimal", "checked_mul(10)", "checked_mul(11)"),
    "final": ("decimal", "if live { return None; }", "if live && false { return None; }"),
    "assembly": (
        "verify_input",
        "let words = decimal(input)?;",
        "let mut words = decimal(input)?;\n    let _ = words.pop()?;",
    ),
    "suffix": ("closed_words", "if !words.is_empty()", "if false && !words.is_empty()"),
    "count": ("closed_items", "while left > 0", "while left > 1"),
    "discovery": ("closed_item", "_, _) => None", "_, _) => Some(())"),
    "tag": ("typed_replay", "if code == 515", "if code == 514"),
    "boolean": ("replay_checked", "slots, root) {", "slots, 0) {"),
    "matrix": ("matrix_rows", "if bit(&values, root)", "if bit(&values, 0)"),
    "ports": ("read_ports", "wire >= limit", "wire > limit"),
    "groups": ("read_groups", "if count == 0", "if count <= 1"),
    "prices": ("read_prices", "Slot(price, marked,", "Slot(price, !marked,"),
    "trials": ("read_account", "Trial(x, y,", "Trial(y, x,"),
    "projection": ("read_picks", "extra.checked_add(ports.len())", "extra.checked_add(1)"),
    "split": ("read_detector", "tree(words, slots,", "tree(words, bound,"),
    "root": ("read_detector", "if root >= bound", "if root > bound"),
    "invoice": ("closed_invoice", "funded(&row, &ledger, claim)", "funded(&row, &ledger, 0)"),
    "bound": ("closed_bound", "funded(&row, &ledger, claim)", "funded(&row, &ledger, 0)"),
    "gap": ("closed_gap", "m.3, m.4,", "m.4, m.3,"),
    "offer": ("closed_offer", "priced(&row, &plan, claim)", "priced(&row, &plan, 0)"),
    "cut": ("typed_replay", "closed_offer(words, cut)", "closed_offer(words, 0)"),
}

# Handwritten proofs can fail while checking an equality or applying a
# constructor, before the automated tactic emits a named goal.
MANUAL = {
    "read-error": ("error: expected type", "but this has type", "failedRead refl"),
    "bound": (
        "error: expected type",
        "but this has type",
        "known.funded.ensures.value known.if-not-funded.is",
    ),
    "bytes": (
        "error: list the missing equation",
        (
            "`cc`: the equations do not join `known.loop-buffer.input ++ take "
            "known.in-Ok.field-0 known.borrow-read.new` to `known.borrow-extend_from_bytes.new`"
        ),
    ),
    "count": (
        "error: expected type `0 < known.loop-left.left`, but this has type `1 < known.loop-left.left`",
        "known.loop-left.left known.loop-left-test.is",
    ),
    "discovery": (
        "error: expected type `std.Path.Path (Option (Unit {0})) (some (tt {0})) none`",
        "absurd (some-ne-none tt (sym accepted ∙ way.value-is))",
    ),
}


def altered(source, name):
    fn, before, after = CASES[name]
    anchor = f"\nfn {fn}("
    if source.count(anchor) != 1:
        raise ValueError(f"Missing or duplicate function {fn}")
    start = source.index("\n{\n", source.index(anchor)) + 3
    stop = source.index("\n}", start)
    body = source[start:stop]
    if before == after or body.count(before) != 1:
        raise ValueError(f"Ambiguous or ineffective change {name} in {fn}")
    return source[:start] + body.replace(before, after) + source[stop:]


def matches(name, log):
    fn = CASES[name][0]
    tactic = f"error: `{fn}` has goals that its tactic doesn't prove"
    if name == "descriptor":
        # ReadOnly, error, EOF and positive-count paths each fail. The
        # inferred size of the final read can introduce extra metavariables.
        prefix, *errors = re.split("^error: ", log, flags=re.MULTILINE)
        return (
            not prefix
            and len(errors) == 4
            and all(
                "expected type `Reads 0 " in line and "but this has type `Reads 2 " in line
                for line in errors
            )
        )
    expected = MANUAL.get(name, (tactic,))
    # A single mutation can break several proof obligations. For example,
    # each branch of the read loop uses descriptor zero, and changing the
    # count breaks both the handwritten step and the automatic exit proof.
    # Long expected and actual types can be prefaced by the precise
    # difference, with the full comparison below the source excerpt.
    if name in ("bound", "read-error") and log.startswith("error: as printed, "):
        expected = ("error: as printed, ", "expected type", *expected[1:])
    errors = re.findall("^error:.*", log, re.MULTILINE)
    return (
        log.startswith(expected[0])
        and all(part in log for part in expected[1:])
        and all(line == tactic or line.startswith(expected[0]) for line in errors)
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_baseline(work, kit, units):
    build = json.loads((work / "build.json").read_bytes())
    steps = build["steps"]
    interfaces = {s["crate"]: s["sha256"] for s in steps if s["kind"] == "interface"}
    inputs = sources()
    if (
        build["profile"] != "replay"
        or build["compiler"] != COMPILER_SHA
        or build["upstream"] != REVISION
        or not (build["cached_logic"] and build["cached_library"])
        or build["sources"] != hashes(inputs)
        or build["units"] != hashes(units)
        or assemble(inputs) != units
        or [s["kind"] for s in steps[-2:]] != ["theorem", "verdict"]
        or any(interfaces.get(n) != sha(work / f"{n}.rti") for n in ("core", "std"))
        or sha(kit / "rattle") != COMPILER_SHA
        or (kit / "READY").read_text() != REVISION + "\n"
    ):
        raise ValueError("Rebuild the replay checker on the current sources with the pinned SDK")


def theorem(args, base, units, name, program):
    with tempfile.TemporaryDirectory(prefix="ww-replay-") as tmp:
        root = Path(tmp)
        kernel = root / "units"
        write_units({**units, TARGET: program}, kernel)
        sdk = args.kit / "sdk"
        output = root / "witness.theorem"
        result = subprocess.run(
            [
                args.kit / "rattle",
                "theorem",
                "--crate-name",
                "witness",
                "--threads",
                str(args.jobs),
                "--output",
                output,
                *build_kernel.theorem_flags(args.work, kernel, base, sdk, sdk),
            ],
            cwd=root,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=600,
        )
        log = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout).strip()
        if name is None:
            if result.returncode == 0 and output.is_file() and output.stat().st_size:
                return
            raise RuntimeError(f"Baseline theorem failed\n{log[:1500]}")
        if result.returncode != 1 or output.exists() or not matches(name, log):
            raise RuntimeError(
                f"{name} unexpected status {result.returncode} or diagnostic\n{log[:5000]}"
            )
        print(f"{name} rejected on {log.splitlines()[0]}", flush=True)


def read_units(folder):
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.suffix in (".rt", ".antt")
    }


def check(args, units, variants):
    check_source(args.upstream)
    check_baseline(args.work, args.kit, units)
    changes = {}
    failures = []
    # Reuse built interfaces. Generate the locked logic list in a fresh
    # directory because the build helper writes the table and the hash file.
    with tempfile.TemporaryDirectory(prefix="ww-logic-") as tmp:
        folder = Path(tmp)
        build_kernel.linux_table(args.upstream, folder / "table" / "src")
        base = build_kernel.logic_args(args.upstream, folder, False)
        theorem(args, base, units, None, units[TARGET])
        print("Baseline theorem passed", digest(units[TARGET]), flush=True)
        for name, variant in variants.items():
            try:
                theorem(args, base, units, name, variant)
            except RuntimeError as error:
                print(error, flush=True)
                failures.append(name)
                continue
            changes[name] = {"function": CASES[name][0], "sha256": digest(variant), "phase": "theorem"}
    if failures:
        raise SystemExit(f"Missing expected proof rejections for {', '.join(failures)}")
    check_baseline(args.work, args.kit, units)
    if units != read_units(args.work / "units"):
        raise SystemExit("The assembled units changed during the run")
    return {
        "compiler": COMPILER_SHA,
        "upstream": REVISION,
        "units": hashes(units),
        "mutations": changes,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, default=BUILD / "stream")
    p.add_argument("--upstream", type=Path, default=BUILD / "rattle")
    p.add_argument("--kit", type=Path, default=BUILD / "community")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument(
        "--prepare-only", action="store_true", help="Check edit sites without running Rattle"
    )
    p.add_argument("--units", type=Path, help="Assembled unit folder for --prepare-only")
    p.add_argument("--only", choices=CASES, action="append")
    p.add_argument("--out", type=Path, help="Fresh path for successful theorem rejection results")
    args = p.parse_args()
    if args.jobs < 1 or (args.only and len(set(args.only)) != len(args.only)):
        p.error("Use positive job counts and select each mutation at most once")
    if args.units and not args.prepare_only:
        p.error("--units requires --prepare-only")
    if args.out and (args.prepare_only or args.out.exists() or args.out.is_symlink()):
        p.error("Use a fresh output path with a full compiler run")
    args.work = args.work.resolve()
    args.kit = args.kit.resolve()
    args.upstream = args.upstream.resolve()
    units = read_units(args.units or args.work / "units")
    if TARGET not in units:
        p.error("Missing assembled replay program")
    variants = {name: altered(units[TARGET].decode(), name).encode() for name in args.only or CASES}
    if len(set(variants.values())) != len(variants):
        p.error("Duplicate program variants")
    if args.prepare_only:
        print(f"Prepared {len(variants)} changes to {digest(units[TARGET])}. No compiler run.")
        return
    if sys.platform != "linux":
        p.error("Run the theorem checks on native Linux x86-64")
    receipt = check(args, units, variants)
    if args.out:
        with args.out.open("x") as stream:
            json.dump(receipt, stream, indent=2, sort_keys=True)
            stream.write("\n")
    print(f"Rejected {len(variants)} replay checker changes at theorem time")


if __name__ == "__main__":
    main()
