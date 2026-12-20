#!/usr/bin/env python3
"""Challenge the published FIFO claims directly, without the compiler or EDA."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path


def claims(folder, kind):
    source = Path(__file__).parent / "results" / folder
    raw = (source / "closed.ww").read_bytes()
    proof = json.loads((source / "proof.json").read_bytes())
    if proof["transcript_sha256"] != hashlib.sha256(raw).hexdigest():
        raise ValueError("Transcript and receipt disagree")
    (index,) = (i for i, q in enumerate(proof["questions"]) if q.get("kind") == kind)
    words = list(map(int, raw.splitlines()[index + 1].split()))
    encoded = (json.dumps(words, separators=(",", ":")) + "\n").encode()
    if proof["questions"][index]["sha256"] != hashlib.sha256(encoded).hexdigest():
        raise ValueError("The requested question differs from its receipt")
    # Model claims begin with two zeroes, followed by the group count.
    # A non-empty menu also carries the number of charges and the claim.
    size = 5 if kind == "bound" else 3
    inputs, gates = words[size : size + 2]
    event = size + 2 + 2 * gates + 1  # Skip NAND pairs and the legal-run wire.
    if words[:2] != [0, 0] or bool(words[2]) != (kind == "bound") or not words[event + 1]:
        raise ValueError("Expected a model with observations")
    yield "original", words
    # The frame ends in the two input vectors of one collision.
    same = words.copy()
    same[-inputs:] = words[-2 * inputs : -inputs]
    yield "identical runs", same
    visible = words.copy()
    visible[event + 2] = words[event]
    yield "event supplied for free", visible
    if kind == "bound":
        higher = words.copy()
        higher[4] += 1
        yield "inflated price", higher


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("kernel", type=Path, help="path to the native WireWitness checker")
    p.add_argument("--out", type=Path, help="save the native exit codes and frame digests")
    args = p.parse_args()
    if args.out and args.out.exists():
        p.error("Choose a new output file")
    results = {
        "format": "wirewitness.refusals/1",
        "kernel": hashlib.sha256(args.kernel.read_bytes()).hexdigest(),
        "runner": bool(os.getenv("WIREWITNESS_RUNNER")),
        "rows": [],
    }
    command = [args.kernel.resolve()]
    if runner := os.getenv("WIREWITNESS_RUNNER"):
        command.insert(0, Path(runner).resolve())
    for folder, kind in [("fifo", "bound"), ("hidden", "hidden")]:
        for label, words in claims(folder, kind):
            frame = ("771 1\n" + " ".join(map(str, words)) + "\n").encode()
            result = subprocess.run(
                command, check=False, input=frame, capture_output=True, timeout=300
            )
            if label == "original":
                if result.returncode != 0 or result.stdout.split() != [b"0", b"CLOSED"]:
                    raise SystemExit(f"{kind} control did not close")
            elif result.returncode != 1 or b"CLOSED" in result.stdout:
                raise SystemExit(f"{kind} {label} did not receive an explicit refusal")
            results["rows"].append(
                {
                    "source": folder,
                    "kind": kind,
                    "change": label,
                    "request_sha256": hashlib.sha256(frame).hexdigest(),
                    "exit": result.returncode,
                    "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
                }
            )
            print(kind, label, "exit", result.returncode, flush=True)
    if hashlib.sha256(args.kernel.read_bytes()).hexdigest() != results["kernel"]:
        raise SystemExit("The selected checker changed during the run")
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
