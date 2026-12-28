"""Compare reproduced trials without conflating the two Rattle build modes.

The proof object identifies its producer. Keep these bytes in each bundle.
Compare the producer names with their respective binaries or release records
before comparing all remaining evidence. Never edit an archived receipt.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from wirewitness import proof, replay
from wirewitness.common import canonical, digest, parse_json


def lab_notices():
    """Keep the license and attribution block for the projects in the lab ZIPs."""
    notice = (ROOT / "NOTICE").read_bytes().partition(b"\nSource-only RTL fixtures\n")[0]
    return {"NOTICE": notice, "LICENSE": (ROOT / "LICENSE").read_bytes()}


def read_receipts(path):
    """Reject duplicate fields before comparing producers or omitting timings."""
    return parse_json(path.read_bytes().decode())


def producers():
    kernel = proof.executable()
    reader = replay.executable(kernel)
    if not kernel or not reader:
        raise ValueError("Comparing regenerated trials requires both native programs")
    stored = ROOT / "docs/evidence"
    saved = tuple(
        read_receipts(stored / name)["steps"][-1]["sha256"] for name in ("rattle.json", "replay.json")
    )
    current = digest(kernel.read_bytes()), digest(reader.read_bytes())
    print("Archived kernel and replay", *saved)
    print("Installed kernel and replay", *current)
    return saved, current


def content(record, expected, suffix=""):
    data = record.copy()
    if (data.pop("kernel" + suffix), data.pop("replay" + suffix)) != expected:
        raise ValueError("Wrong trial producer identity")
    return data


def compare_cases(saved, fresh, pairs):
    def payload(document, producer):
        rows = {k: content(item, producer) for k, item in document["cases"].items()}
        return canonical({**document, "cases": rows})

    if payload(saved, pairs[0]) != payload(fresh, pairs[1]):
        raise ValueError("Regenerated trials differ from the archived results")


def compare_lab(saved, fresh, pairs):
    # Both manifests were separately reconstructed over the exact member
    # bytes by drive_lab.inspect. Their proof file hashes may differ.
    def payload(data, producer):
        files = data.copy()
        binding = parse_json(files.pop("manifest.json").decode())["binding"]
        encoded = files.pop("proof.json")
        receipt = parse_json(encoded.decode())
        if canonical(receipt) != encoded:
            raise ValueError("Noncanonical lab receipt")
        return canonical(binding), files, canonical(content(receipt, producer, "_sha256"))

    if payload(saved, pairs[0]) != payload(fresh, pairs[1]):
        raise ValueError("Rebuilt lab files, proof or input binding changed")
