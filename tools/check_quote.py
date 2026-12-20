#!/usr/bin/env python3
"""Check each reified proposition in a fresh AnTT cache, using both kernels."""

import argparse
import json
import os
import re
import tempfile
from pathlib import Path

from check_antt import claims_in, content_receipt, resolve, run, sha
from deps import ROOT, check_source
from quote import document, settings


def evidence_json(raw):
    """Decode a quotation input. No ambiguous names, floats or non-finite numbers."""

    def unique(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("Duplicate key in quotation input")
            result[key] = item
        return result

    def invalid(value):
        raise ValueError("Expected integer in quotation input")

    try:
        return json.loads(
            raw.decode("utf-8") if isinstance(raw, bytes) else raw,
            object_pairs_hook=unique,
            parse_float=invalid,
            parse_constant=invalid,
        )
    except RecursionError as exc:
        raise ValueError("Quotation input is too deeply nested") from exc


def check_binding(project, transcript, questions, upstream):
    """Refuse any change in the proof term, goal set or library configuration."""
    raw = transcript.read_bytes()
    selected = sorted(set(questions)) if questions else list(range(raw.count(b"\n") - 1))
    expected = document(raw, selected)
    actual = (project / "src" / "Lib.antt").read_bytes()
    if actual != expected:
        raise SystemExit("Quotation differs from the selected transcript and questions")
    if evidence_json((project / "antt-project.json").read_text()) != settings(upstream):
        raise SystemExit("Quotation uses a different AnTT project or library mount")
    return selected


def audit(project, cache, antt, core, runner):
    src = project / "src" / "Lib.antt"
    text = src.read_text()
    claims = re.findall(r"^pub (question\d+) :", text, re.MULTILINE)
    stamp = re.search(r"^-- Transcript SHA256 ([a-f0-9]{64})$", text, re.MULTILINE)
    if not claims or not stamp:
        raise SystemExit("Expected tools/quote.py output")
    result = recheck(project, cache, antt, core, runner, claims)
    return {**result, "transcript": stamp[1]}


def recheck(project, cache, antt, core, runner, claims, *, extensions=("nat",)):
    """Elaborate from source, then demand both kernels for all selected statements."""
    src = project / "src" / "Lib.antt"
    before = sha(src)
    prefix = [resolve(runner)] if runner else []
    core = resolve(core)
    antt = resolve(antt)
    env = {**os.environ, "ANTT_CACHE_DIR": str(cache)}
    print("Elaborating", len(claims), "concrete claims", flush=True)
    status = run([*prefix, antt, "check", "--arena-nodes", "16777216", "-j", "1", "src"], env, project)
    count = re.search(r"(\d+) declaration\(s\) admitted, 0 rejected, 0 with holes", status)
    if not count:
        raise SystemExit(status[-1200:])
    allow = [token for name in extensions for token in ("--allow-native-ext", name)]
    cmd = [*prefix, core, "--kernel", "both", "-j", "1", *allow, "--hashes"]
    for claim in claims:
        cmd.extend(["--show", "certificate." + claim])
    print("Running both core checkers", flush=True)
    output = run([*cmd, cache], env, project)
    if sha(src) != before:
        raise SystemExit("Proof source changed during checking")
    reports = claims_in(output, ["certificate." + name for name in claims])
    if not reports or (not extensions and any(x["native_items"] for x in reports.values())):
        raise SystemExit("Missing or unexpected native dependencies in a quotation")
    hashes = {name.removeprefix("certificate."): r["statement"] for name, r in reports.items()}
    return {
        "source": sha(src),
        "declarations": int(count[1]),
        "statements": hashes,
        "content": content_receipt(output),
        "antt": sha(antt),
        "antt-core": sha(core),
        "kernels": ["new", "proved"],
        "extensions": list(extensions),
        "axioms": [],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("--transcript", type=Path, required=True, help="original closed.ww")
    p.add_argument("--questions", nargs="+", type=int, help="indices, default all questions")
    p.add_argument("--upstream", type=Path, default=ROOT / "build" / "rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner", help="optional local Linux launcher that passes ANTT_CACHE_DIR")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    check_source(args.upstream.resolve())
    selected = check_binding(args.project, args.transcript, args.questions, args.upstream)
    with tempfile.TemporaryDirectory(prefix="ww-quote-") as folder:
        result = audit(args.project.resolve(), Path(folder), args.antt, args.core, args.runner)
    check_binding(args.project, args.transcript, selected, args.upstream)
    if set(result["statements"]) != {f"question{i}" for i in selected}:
        raise SystemExit("Wrong set of checked questions")
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
