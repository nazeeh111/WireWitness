"""Bind the AnTT command-byte literals to the AXI and setup-window downloads.

The fixed wrapper is digest-pinned. No host decoder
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
WIDE = "wide-boolean"
# Fixed byte intervals outside the command blocks in trial.sv, covering
# phase controls, reset guards, instantiation, WW_REFERENCE and trailer.
# Both trailers are exactly 96 bytes long.
WRAPPERS = {
    SLUG: (
        2189,
        "05cc40c7d82fb503d29b2822a30b2f5857cf06471268be354461972bd9df85bf",
        "478c9575173c92cacc96ce118df5cc7757387e4876e53be6b51e4af6015ed779",
    ),
    WIDE: (
        1604,
        "b94f8730746c8d430068a2e4b7f7f19ed99af49e3fa8b7c7f5ce464e3adfbbc5",
        "2567061edfadce0d2420e90f612ebf1e3dede46d8dc51d0740d2211310feb7d5",
    ),
}
QUOTES = {SLUG: LITERAL, WIDE: ROOT / "theory/wide/Bytes.antt"}


def archived(page: bytes, slug=SLUG):
    """Read a single, consistent experiment. Do not execute HTML or ZIP contents."""
    marker = b'id="experiment">'
    if page.count(marker) != 1:
        raise Error("Expected a single experiment payload")
    raw = page.split(marker, 1)[1].split(b"</script>", 1)[0]
    items = parse_json(raw.decode("utf8"))["items"]
    cases = [item for item in items if item["slug"] == slug]
    if len(cases) != 1:
        raise Error(f"Expected a single experiment for {slug}")
    case = cases[0]
    project = project_files(slug)
    data = decode(case["bundle"], project)
    if canonical(case) != canonical(inspect(slug, data, project)):
        raise Error("Displayed experiment and ZIP disagree")
    return data, digest(b64decode(case["bundle"], validate=True))


def block(bench: bytes, slug=SLUG) -> bytes:
    """Slice by byte offsets. Anything between the fixed ends belongs to the proof."""
    offset, header, footer = WRAPPERS[slug]
    if digest(bench[:offset]) != header or digest(bench[-96:]) != footer:
        raise Error("Changed SystemVerilog wrapper")
    return bench[offset:-96]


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


def verify(quote: Path | None = None, bench: Path | None = None, *, slug=SLUG):
    if quote is None:
        quote = QUOTES[slug]
    data, bundle = archived(PAGE.read_bytes(), slug)
    original = data["trial.sv"]
    commands = block(original, slug)
    if quote.read_bytes() != literal(commands):
        raise Error("AnTT byte literals differ from the command block")
    if bench is not None and bench.read_bytes() != original:
        raise Error("Supplied testbench differs from the trial download")
    receipt = {
        "case": slug,
        "zip_sha256": bundle,
        "trial_sv_sha256": digest(original),
        "command_bytes": len(commands),
        "command_sha256": digest(commands),
    }
    if slug == WIDE:
        # Pin the actual design and emitted gate network for the independent
        # correspondence checks. Their HDL interpretation remains external.
        receipt["rtl_sha256"] = digest(project_files(slug)["wide_window.sv"])
        for name in ("monitor", "instrumented"):
            receipt[name + "_sha256"] = digest(data[name + ".sv"])
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case", choices=tuple(QUOTES), default=SLUG)
    p.add_argument("--bench", type=Path, help="also compare this local trial.sv byte for byte")
    args = p.parse_args()
    try:
        result = verify(bench=args.bench, slug=args.case)
    except (OSError, Error) as e:
        raise SystemExit(str(e)) from e
    print(json.dumps(result, indent=2))
    print("Bytes match. Run make check-logic to recheck the AnTT theorems.")


if __name__ == "__main__":
    main()
