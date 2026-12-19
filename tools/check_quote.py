#!/usr/bin/env python3
"""Check each reified proposition in a fresh AnTT cache, using both kernels."""

import argparse
import json
import os
import re
import tempfile
from pathlib import Path

from check_antt import resolve, run, sha


def audit(project, cache, antt, core, runner):
    src = project / "src" / "Lib.antt"
    text = src.read_text()
    claims = re.findall(r"^pub (question\d+) :", text, re.MULTILINE)
    stamp = re.search(r"^-- Transcript SHA256 ([a-f0-9]{64})$", text, re.MULTILINE)
    if not claims or not stamp:
        raise SystemExit("Expected tools/quote.py output")
    prefix = [resolve(runner)] if runner else []
    core = resolve(core)
    antt = resolve(antt)
    env = {**os.environ, "ANTT_CACHE_DIR": str(cache)}
    print("Elaborating", len(claims), "concrete claims", flush=True)
    status = run([*prefix, antt, "check", "--arena-nodes", "16777216", "-j", "1", "src"], env, project)
    count = re.search(r"(\d+) declaration\(s\) admitted, 0 rejected, 0 with holes", status)
    if not count:
        raise SystemExit(status[-1200:])
    cmd = [*prefix, core, "--kernel", "both", "-j", "1", "--allow-native-ext", "nat", "--hashes"]
    for claim in claims:
        cmd.extend(["--show", "certificate." + claim])
    print("Running both core checkers", flush=True)
    output = run([*cmd, cache], env, project)
    if (
        "kernel: new" not in output
        or "kernel: proved" not in output
        or not output.strip().endswith("passed")
    ):
        raise SystemExit(output[-1600:])
    hashes = dict(
        re.findall(
            r'content hash of the statement of "certificate\.(question\d+)": ([a-f0-9]{64})', output
        )
    )
    if set(hashes) != set(claims) or output.count("axioms: none") < len(claims):
        raise SystemExit(output[-1600:])
    return {
        "source": sha(src),
        "transcript": stamp[1],
        "declarations": int(count[1]),
        "statements": hashes,
        "antt": sha(antt),
        "antt-core": sha(core),
        "kernels": ["new", "proved"],
        "extensions": ["nat"],
        "axioms": [],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner", help="optional local Linux launcher that passes ANTT_CACHE_DIR")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="ww-quote-") as folder:
        result = audit(args.project.resolve(), Path(folder), args.antt, args.core, args.runner)
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
