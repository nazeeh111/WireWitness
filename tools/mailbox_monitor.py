"""Byte grammar for the archived two-gate mailbox monitor."""

from __future__ import annotations

from deps import ROOT
from replay_sources import hashes

MONITOR = "docs/evidence/mailbox/monitor.sv"
MONITOR_PARTS = ("Syntax", "Clock", "Controls", "Equivalent", "Five", "Minimal", "Drive", "Lower")
MONITOR_CLAIMS = (
    "sv-unique",
    "sv-binding",
    "sv-correspondence",
    "sv-step",
    "sv-all-edges",
    "sv-rearm",
    "sv-wrong-pin",
    "sv-wrong-polarity",
    "sv-wrong-link",
    "sv-wrong-root",
    "sv-no-valid",
    "sv-no-clear",
    "sv-no-latch",
    "sv-commute",
    "sv-reordered-code",
    "sv-changed",
    "sv-equivalent",
    "sv-cube",
    "sv-five-step",
    "sv-five-suffice",
    "sv-five-complete",
    "sv-five-needed",
    "mb-event",
    "mb-reference",
    "mb-export",
    "mb-backward",
    "mb-two-readings",
    "mb-one-insufficient",
    "mb-complete",
    "mb-five-necessary",
)

# Authored here independently of the input file. Everything else is data
# for Syntax.antt, including optional inversion, taps, root and output bits.
TOKENS = {
    "open": """// WireWitness. Sample the combinational outputs just before each rising edge.
// Target age 0. Discard the first 0 samples after clear.
// Assert synchronous clear for at least one edge before use.
// probe[0] = full
// probe[1] = put
// probe[2] = take
module ww_monitor (
    input  wire clk,
    input  wire clear,
    input  wire [2:0] probe,
    output wire valid,
    output wire alarm,
    output reg  sticky
);
    assign valid = !clear && 1'b""",
    "first": ";\n    wire gate_5 = ",
    "and": " & ",
    "second": ";\n    wire gate_6 = ",
    "alarm": ";\n    assign alarm = valid && gate_",
    "clear": ";\n    always @(posedge clk) begin\n        if (clear) sticky <= 1'b",
    "set": ";\n        else if (alarm) sticky <= 1'b",
    "end": ";\n    end\nendmodule\n",
}


def quoted(name, raw):
    chunks = ("[ " + ", ".join(str(b) for b in raw[i : i + 48]) + " ]" for i in range(0, len(raw), 48))
    return f"\nabbrev pub sv-{name} : List ℕ\nsv-{name} =\n    " + " ++\n    ".join(chunks) + "\n"


def extend_mailbox(mailbox):
    """Extend check_replay.mailbox() with the literal HDL and its interpretation."""
    base_text, claims, inputs = mailbox
    names = [f"theory/mailbox/{part}.antt" for part in MONITOR_PARTS]
    files = {path: (ROOT / path).read_bytes() for path in (*names, MONITOR)}
    raw = files[MONITOR]
    if len(raw) != 693:
        raise ValueError("Unexpected length of the archived mailbox monitor")
    imports = (
        "from std.Bool use and_comm\nfrom std.List use append_cancel_left\nfrom native.List use drop\n"
    )
    text = imports + base_text + quoted("bytes", raw)
    text += "".join(quoted(name, token.encode("ascii")) for name, token in TOKENS.items())
    text += "".join("\n" + files[name].decode() for name in names)
    return text, claims + MONITOR_CLAIMS, {**inputs, **hashes(files)}
