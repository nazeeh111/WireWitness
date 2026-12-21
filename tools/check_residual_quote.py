#!/usr/bin/env python3
"""Recheck one small window-memory certificate against the total signed AIG."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from check_quote import evidence_json, recheck
from deps import REVISION, ROOT, check_source
from residual_terms import render
from scan_terms import expect

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.common import Error, canonical, digest
from wirewitness.engine import read_files

LIBRARIES = {
    "Lib.antt": "theory/residual/Lib.antt",
    "Observer.antt": "theory/src/Lib.antt",
    "Counts.antt": "theory/channel/Lib.antt",
}


def stage(folder, upstream, text):
    base, project = folder / "residual", folder / "certificate"
    std = str(upstream / "antt/lib")
    contents = {base / "src" / name: (ROOT / path).read_bytes() for name, path in LIBRARIES.items()}
    contents[project / "src/Lib.antt"] = text.encode()
    for path, mounts in ((base, {}), (project, {"residual": str(base)})):
        contents[path / "antt-project.json"] = canonical(
            {"name": path.name, "mounts": {"std": std, **mounts}}
        )
    for path, body in contents.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(body)
    return project, contents


def match(obj, **fields):
    for key, value in fields.items():
        expect(canonical(obj[key]) == canonical(value), f"Unexpected residual field {key}")


def read(bundle):
    manifest = bundle / "manifest.json"
    expect(
        not manifest.is_symlink() and manifest.is_file() and manifest.stat().st_size <= 65536,
        "Missing or invalid manifest",
    )
    raw = manifest.read_bytes()
    binding = evidence_json(raw)["binding"]
    files = read_files(bundle, binding)
    expect(
        {"proof.json", "closed.ww", "horizon.json", "report.json", "monitor.sv"} <= files.keys(),
        "Expected a native horizon bundle with a monitor",
    )
    model, report = (evidence_json(files[k]) for k in ("horizon.json", "report.json"))
    monitor = report["monitor"]
    expect(
        model["format"] in ("wirewitness.horizon/1", "wirewitness.horizon/2"), "Unsupported horizon"
    )
    match(
        report,
        format=model["format"],
        binding=binding,
        proof="rattle",
        implement=model["implement"],
        semantics="sliding_window",
        sampling_phase="before_rising_edge",
        lookback=model["lookback"],
    )
    match(monitor, delay=model["implement"], kind="window", valid="warm")
    match(
        report["compact"],
        possible=True,
        pin_count=len(monitor["pins"]),
        history_bits=monitor["history_bits"],
    )
    hashes = {
        "manifest": digest(raw),
        **{k: digest(files[k]) for k in ("monitor.sv", "horizon.json", "report.json")},
    }
    reference = files.get("reference.sv")
    if reference is not None:
        module = b"\nmodule ww_reference (\n"
        expect(len(reference) <= 16384 and reference.count(module) == 1, "Unexpected reference module")
        hashes["reference.sv"] = digest(reference)
        reference = reference.replace(module, b"\nmodule ww_monitor (\n")
    return model, monitor, binding, files["monitor.sv"], hashes, reference


def source(bundle, shift=None):
    model, monitor, binding, rtl, hashes, reference = read(bundle)
    record = model["memory"]
    detector = model["compact"]["detector"]
    match(monitor, minimum_for="total_detector", separating_tests=len(record["tests"]))
    inputs = {
        "binding": binding,
        "residual": hashes,
        "memory": digest(canonical(record)),
        "detector": digest(canonical(detector)),
    }
    prior = reference
    if shift is not None:
        base, original, origin, prior, inputs["shift"], _ = read(shift)
        expect(
            reference is None or reference == prior,
            "Reference differs from the original shift monitor",
        )
        expect(
            canonical(origin) == canonical(binding) and "memory" not in base,
            "Expected the direct monitor on the same design",
        )
        match(base, implement=model["implement"])
        match(base["compact"], detector=detector)
        expected = {
            k: v
            for k, v in monitor.items()
            if k not in ("minimum_for", "separating_tests", "data_bits", "data_states")
        }
        expected["state_bits"] = (
            monitor["history_bits"] + monitor["startup_bits"] + monitor["sticky_bits"]
        )
        expect(canonical(expected) == canonical(original), "Different shift monitor pins or timing")
    text, claims = render(monitor, detector, record, rtl, shift=prior)
    return text, claims, inputs


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    text, claims, inputs = source(args.bundle, args.shift)
    project, contents = stage(folder, upstream, text)
    cache = folder / "cache"
    cache.mkdir()
    result = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    expect(source(args.bundle, args.shift) == (text, claims, inputs), "Changed memory or detector")
    expect(all(p.read_bytes() == body for p, body in contents.items()), "Changed AnTT project")
    imports = {
        path: digest(contents[folder / "residual/src" / name]) for name, path in LIBRARIES.items()
    }
    expect(
        all(digest((ROOT / path).read_bytes()) == h for path, h in imports.items()),
        "Changed theory imports",
    )
    return {**result, "inputs": inputs, "imports": imports, "upstream": REVISION}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="small --min-data horizon bundle")
    parser.add_argument(
        "--shift",
        type=Path,
        help="compare with an external --compact shift bundle as well as any built-in reference",
    )
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    parser.add_argument("--antt", default="antt")
    parser.add_argument("--core", default="antt-core")
    parser.add_argument("--runner")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--emit", type=Path, help="only stage unchecked AnTT terms")
    target.add_argument("--out", type=Path, help="fresh two-kernel receipt")
    args = parser.parse_args()
    path = args.emit or args.out
    if path and (
        path.exists()
        or path.is_symlink()
        or any(path.resolve().is_relative_to(p.resolve()) for p in (args.bundle, args.shift) if p)
    ):
        parser.error("Choose a fresh output outside both bundles")
    try:
        if args.emit:
            source_text, claims, _ = source(args.bundle, args.shift)
            args.emit.mkdir(parents=True)
            project, _ = stage(args.emit.resolve(), args.upstream.resolve(), source_text)
            print(f"Staged {len(claims)} unchecked AnTT claims in {project}")
            return
        with tempfile.TemporaryDirectory(prefix="ww-residual-") as folder:
            result = check(args, Path(folder))
        text = json.dumps(result, indent=2, sort_keys=True)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        print(text)
    except (Error, OSError, ValueError, TypeError, KeyError, IndexError, RecursionError) as exc:
        raise SystemExit(f"Cannot quote window memory. {exc}") from exc


if __name__ == "__main__":
    main()
