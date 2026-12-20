#!/usr/bin/env python3
"""Check the AXIS control proof against the original RTL and the saved one-bit channel."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from channel_terms import Quotation, expect
from check_quote import evidence_json, recheck
from deps import REVISION, ROOT, check_source

HERE = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "docs/evidence/channel/axis/bundle"
PHASES = {0: "start", 4: "empty", 6: "loaded", 3: "full"}  # RVT
CLAIMS = (
    "exact-states",
    "exact-rows",
    "exact-channel",
    "exact-raw",
    "message-bound",
    "raw-bound",
    "unique-sender",
    "unique-receiver",
    "sender-support",
    "control-agreement",
    "circuit-agreement",
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inputs(rtl):
    manifest = evidence_json((BUNDLE / "manifest.json").read_bytes())
    pin = json.loads((ROOT / "benchmarks/sources.json").read_bytes())["axis_register"]["sha256"]
    files = {
        "axis_register.v": rtl.read_bytes(),
        "control_tb.sv": (HERE / "integration/channel/control_tb.sv").read_bytes(),
        "Lib.antt": (HERE / "theory/axis/Lib.antt").read_bytes(),
    }
    expect(
        digest(files["axis_register.v"]) == pin == manifest["binding"]["sources"]["axis_register.v"],
        "Incorrect axis_register.v",
    )
    for name in ("channel.json", "channel.sv", "raw.sv"):
        files[name] = (BUNDLE / name).read_bytes()
        expect(digest(files[name]) == manifest["files"][name], f"Changed {name}")
    return files


def simulate(files, directory):
    names = ["axis_register.v", "channel.sv", "raw.sv", "control_tb.sv"]
    for name in names:
        (directory / name).write_bytes(files[name])
    cmd = ["iverilog", "-g2012", "-s", "control_tb", "-o", "sim", *names]
    subprocess.run(cmd, cwd=directory, check=True, timeout=120)
    return subprocess.check_output(["vvp", "sim"], cwd=directory, text=True, timeout=120)


def observations(log):
    """Keep the order of every deposit. Reject missing, repeated or four-state data."""

    def rows(tag, count, widths):
        lines = [line.split()[1:] for line in log.splitlines() if line.startswith(tag + " ")]
        expect(len(lines) == count, f"Expected {count} {tag} samples")
        result = []
        for i, parts in enumerate(lines):
            expect(len(parts) == 1 + len(widths) and parts[0] == str(i), f"Expected {tag} {i}")
            values = tuple(map(int, parts[1:]))
            expect(all(0 <= x < (1 << n) for x, n in zip(values, widths)), "Invalid sample")
            result.append(values)
        return result

    expect(log.splitlines().count("CONTROL PASS") == 1, "Incomplete simulation")
    edge = rows("EDGE", 64, (3, 2))
    wire = rows("WIRE", 32, (1, 2, 1, 2, 2))
    return edge, wire


def projected(model, wire):
    """Index each saved row once by phase and current SD, using the SVT,RD pin packing."""
    q = Quotation(model)
    expect(model["width"] == 1 and model["raw"] == [0, 1] and model["hidden"] is None)
    expect(model["sender"] == ["s_axis_tvalid", "m_axis_tvalid", "genblk1.temp_m_axis_tvalid_reg"])
    expect(model["side"] == ["s_axis_tready", "m_axis_tready"])
    expect(
        model["events"]
        == [
            "genblk1.store_axis_input_to_temp && s_axis_tvalid",
            "genblk1.store_axis_temp_to_output && genblk1.temp_m_axis_tvalid_reg",
        ]
    )
    index = {}
    for x, y, e in q.rows:
        expect(x < 8 and y < 4 and e < 4, "Wrong AXIS word width")
        rvt = ((y >> 1) << 2) | (x & 3)
        sd = ((x >> 2) << 1) | (y & 1)
        expect(rvt in PHASES and (rvt, sd) not in index, "Invalid AXIS row")
        index[rvt, sd] = (x, y, e)
    expect(len(index) == 16, "Incomplete AXIS rows")
    expect(all(wire[x << 2][0] == c for x, c in model["encoder"]), "Encoder changed")
    expect(all(wire[c << 2 | y][1] == e for c, y, e in model["decoder"]), "Decoder changed")
    return index


def bits(value, width):
    return ["true" if b == "1" else "false" for b in f"{value:0{width}b}"]


def word(value, width):
    return "(" + ", ".join(bits(value, width)) + ")"


def row(x, y, e):
    return f"({word(x, 3)}, {word(y, 2)}, {word(e, 2)})"


def quote(name, cases, signature, theorem):
    """Concrete right-hand sides come only from bounded Boolean tuples."""
    lines = [f"abbrev pub {name} : {signature}"]
    lines.extend(f"{name} {args} = {value}" for args, value in cases)
    lines.append(theorem)
    proof = theorem.split()[1]
    lines.extend(f"{proof} {args} = refl" for args, _ in cases)
    return "\n".join(lines)


def source(files, edge, wire):
    rows = projected(evidence_json(files["channel.json"]), wire)
    controls, circuits, saved = [], [], []
    for i in range(32):
        args = " ".join(bits(i, 5))
        q, u = divmod(i, 4)
        x, y = ((u >> 1) << 2) | (q & 3), ((q >> 2) << 1) | (u & 1)
        active, event = edge[i]
        reset, _ = edge[i + 32]  # No event contract while reset is asserted.
        controls.append((args, f"({word(active, 3)}, {word(reset, 3)}, {row(x, y, event)})"))
        tx, rx, code, decoded, raw = wire[i]
        outputs = [bits(tx, 1)[0], word(rx, 2), bits(code, 1)[0], word(decoded, 2), word(raw, 2)]
        circuits.append((args, "(" + ", ".join(outputs) + ")"))
    for q, phase in PHASES.items():
        for u in range(4):
            saved.append((phase + " " + " ".join(bits(u, 2)), row(*rows[q, u])))

    head = "Bool → Bool → Bool → Bool → Bool → "
    return "\n\n".join(
        [
            files["Lib.antt"].decode(),
            quote(
                "controls",
                controls,
                head + "Triple × Triple × Row",
                """
pub control-agreement : (r v t s d : Bool) → controls r v t s d ≡
    (tick false (r, v, t) (s, d), tick true (r, v, t) (s, d), read (r, v, t) (s, d))""",
            ),
            quote(
                "circuits",
                circuits,
                head + "Bool × Pair × Bool × Pair × Pair",
                """
pub circuit-agreement : (s v t r d : Bool) → circuits s v t r d ≡
    (send (s, v, t), receive t (r, d), send (s, v, t),
     receive (send (s, v, t)) (r, d), baseline (raw (s, v, t)) (r, d))""",
            ),
            quote(
                "saved",
                saved,
                "Phase → Bool → Bool → Row",
                """
pub row-agreement : (a : Phase) (s d : Bool) → saved a s d ≡ legal a (s, d)""",
            ),
            """abbrev pub Occurs : Pair → Row → Type 0
Occurs u w = (h : Prefix) × (sample h u ≡ w)

abbrev pub Recorded : Pair → Row → Type 0
Recorded u w = (a : Phase) × (saved a u.0 u.1 ≡ w)

pub exact-rows : (u : Pair) (w : Row) →
    (Occurs u w → Recorded u w) × (Recorded u w → Occurs u w)
exact-rows u w =
    (λ p. let a = rows-cover p.0 u in (a.0, row-agreement a.0 u.0 u.1 ∙ sym a.1 ∙ p.1),
     λ a. let p = rows-reached a.0 u in (p.0, p.1 ∙ sym (row-agreement a.0 u.0 u.1) ∙ a.1))
""",
        ]
    )


def check(args, directory):
    upstream = args.upstream.resolve()
    check_source(upstream)
    files = inputs(args.rtl)
    edge, wire = observations(simulate(files, directory))
    text = source(files, edge, wire)
    project = directory / "axis"
    (project / "src").mkdir(parents=True)
    src = project / "src/Lib.antt"
    src.write_text(text)
    settings = json.dumps({"name": "certificate", "mounts": {"std": str(upstream / "antt/lib")}})
    config = project / "antt-project.json"
    config.write_text(settings)
    cache = directory / "cache"
    cache.mkdir()
    result = recheck(project, cache, args.antt, args.core, args.runner, CLAIMS, extensions=())
    if inputs(args.rtl) != files or src.read_text() != text or config.read_text() != settings:
        raise SystemExit("Changed AXIS inputs during AnTT replay")
    if args.source:
        args.source.parent.mkdir(parents=True, exist_ok=True)
        with args.source.open("x", encoding="utf-8") as f:
            f.write(text)
    return {
        **result,
        "upstream": REVISION,
        "inputs": {name: digest(data) for name, data in files.items()},
        "observations": digest(json.dumps([edge, wire], separators=(",", ":")).encode()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", type=Path, default=ROOT / "build/upstream/axis_register.v")
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    parser.add_argument("--antt", default="antt")
    parser.add_argument("--core", default="antt-core")
    parser.add_argument("--runner")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--source", type=Path, help="also save the complete checked AnTT source")
    parser.add_argument("--keep", type=Path, help="new directory for the simulation and proof project")
    args = parser.parse_args()
    if args.keep:
        args.keep.mkdir(exist_ok=False, parents=True)
        receipt = check(args, args.keep.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ww-axis-") as folder:
            receipt = check(args, Path(folder))
    text = json.dumps(receipt, sort_keys=True, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    print("RTL sampling, signal selection and quotation are trusted. No payload or timing claim.")


if __name__ == "__main__":
    main()
