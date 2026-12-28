"""Bind the AnTT command-byte literals to the unrestricted AXI lab download.

Only the fixed header and footer are digest-pinned here. No host decoder
chooses the control, probe, alarm or mask values in the AnTT proof.
"""

from __future__ import annotations

import argparse
import json
from base64 import b64decode
from pathlib import Path

from drive_lab import PAGE, ROOT, decode, inspect, project_files

from wirewitness.common import Error, canonical, digest, parse_json

SLUG = "free-boolean"
LITERAL = ROOT / "theory/issued/Bytes.antt"
# v0.10.0, evidence/trial.sv. These include clock phases, the reset guard,
# fixed wires, the DUT instance, WW_REFERENCE mode and the display trailer.
HEADER = "05cc40c7d82fb503d29b2822a30b2f5857cf06471268be354461972bd9df85bf"
FOOTER = "478c9575173c92cacc96ce118df5cc7757387e4876e53be6b51e4af6015ed779"


def archived(page: bytes):
    """Read a single, consistent experiment. Do not execute HTML or ZIP contents."""
    marker = b'id="experiment">'
    if page.count(marker) != 1:
        raise Error("Expected a single experiment payload")
    raw = page.split(marker, 1)[1].split(b"</script>", 1)[0]
    items = parse_json(raw.decode("utf8"))["items"]
    cases = [item for item in items if item["slug"] == SLUG]
    if len(cases) != 1:
        raise Error("Expected one unrestricted AXI experiment")
    case = cases[0]
    project = project_files(SLUG)
    data = decode(case["bundle"], project)
    if canonical(case) != canonical(inspect(SLUG, data, project)):
        raise Error("Displayed experiment and ZIP disagree")
    return data, digest(b64decode(case["bundle"], validate=True))


def block(bench: bytes) -> bytes:
    """Slice by byte offsets. Anything between the fixed ends belongs to the proof."""
    if digest(bench[:2189]) != HEADER or digest(bench[-96:]) != FOOTER:
        raise Error("Changed SystemVerilog wrapper")
    return bench[2189:-96]


def literal(body: bytes) -> bytes:
    """Quote bytes, including spaces and LF. AnTT checks spelling and uniqueness."""
    if not body.endswith(b"\n"):
        raise Error("Expected LF after last command")
    rows = (line + b"\n" for line in body[:-1].split(b"\n"))
    values = ",\n    ".join("[ " + ",".join(map(str, line)) + " ]" for line in rows)
    return (
        "-- Raw command lines in evidence/trial.sv, including each final LF.\n"
        "-- tools/check_issued.py checks these literals against the ZIP in docs/drive.html.\n"
        "from std.List use List, [], ◌∷◌\n"
        "from std.Nat use ℕ\n\n"
        "abbrev pub block : List (List ℕ)\n"
        "block = [\n    " + values + " ]\n"
    ).encode()


def verify(quote: Path = LITERAL, bench: Path | None = None):
    data, bundle = archived(PAGE.read_bytes())
    original = data["trial.sv"]
    commands = block(original)
    if quote.read_bytes() != literal(commands):
        raise Error("AnTT byte literals differ from the AXI command block")
    if bench is not None and bench.read_bytes() != original:
        raise Error("Supplied testbench differs from the AXI download")
    return {
        "case": SLUG,
        "zip_sha256": bundle,
        "trial_sv_sha256": digest(original),
        "command_bytes": len(commands),
        "command_sha256": digest(commands),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bench", type=Path, help="also compare this local trial.sv byte for byte")
    args = p.parse_args()
    try:
        result = verify(bench=args.bench)
    except (OSError, Error) as e:
        raise SystemExit(str(e)) from e
    print(json.dumps(result, indent=2))
    print("Bytes match. Run make check-logic to recheck the AnTT theorems.")


if __name__ == "__main__":
    main()
