"""Shared staging and dual-kernel checks for replayed allocation subjects."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from check_access_quote import stage_libraries
from check_quote import recheck
from deps import REVISION, ROOT, check_source
from scan_terms import expect

from wirewitness.common import Error, digest


def verify(args, folder, subject, libraries, extensions):
    upstream = args.upstream.resolve()
    check_source(upstream)
    text, claims, inputs = subject()
    project, contents = stage_libraries(folder, upstream, text, libraries, extensions=extensions)
    if args.emit:
        print(f"Native replay passed. Staged {len(claims)} unchecked AnTT claims in {project}")
        return
    cache = folder / "cache"
    cache.mkdir()
    report = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=extensions)
    expect(subject() == (text, claims, inputs), "Changed allocation proof inputs")
    expect(all(p.read_bytes() == b for p, b in contents.items()), "Changed AnTT stage")
    imports = {p: digest(contents[folder / name]) for name, p in libraries.items()}
    expect(
        all(digest((ROOT / k).read_bytes()) == v for k, v in imports.items()), "Changed AnTT imports"
    )
    return {**report, "inputs": inputs, "imports": imports, "upstream": REVISION}


def run(description, kind, subject, libraries, *, extensions=(), configure=None):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("project", type=Path)
    p.add_argument("bundle", type=Path)
    if configure:
        configure(p)
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner", help="optional AnTT launcher. Use WIREWITNESS_RUNNER for Rattle")
    targets = p.add_mutually_exclusive_group()
    targets.add_argument("--out", type=Path, help="fresh dual-kernel receipt")
    targets.add_argument("--emit", type=Path, help="only stage AnTT sources after native replay")
    args = p.parse_args()
    target = args.emit or args.out

    def check(folder):
        return verify(args, folder, lambda: subject(args), libraries, extensions)

    if target and (
        target.exists()
        or target.is_symlink()
        or target.resolve().is_relative_to(args.bundle.resolve())
    ):
        p.error("Choose a fresh output outside the bundle")
    try:
        if args.emit:
            args.emit.mkdir(parents=True)
            check(args.emit.resolve())
            return
        with tempfile.TemporaryDirectory(prefix=f"ww-{kind}-") as folder:
            report = check(Path(folder))
        text = json.dumps(report, indent=2, sort_keys=True)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        print(text)
    except (
        Error,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        StopIteration,
    ) as exc:
        raise SystemExit(f"Cannot quote {kind} observer. {exc}") from exc
