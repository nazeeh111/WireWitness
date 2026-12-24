"""Decode the complete D=128, seven-bit cursor RAM monitor, including clear edges."""

from __future__ import annotations

import re
from math import comb
from pathlib import Path

from bank_terms import field, numeral
from residual_terms import number
from scan_terms import bit, expect

BASE = Path(__file__).resolve().parents[1] / "theory/access"
CLAIMS = [
    "ram-widths",
    "unsigned-fits",
    "ram-cursor-encoding",
    "ram-literals",
    "ram-geometry",
    "ram-schedule",
    "ram-distinct",
    "ram-read-order",
    "ram-depth-bound",
    "ram-pointer-bound",
    "ram-taps",
    "ram-resolves",
    "ram-mask",
    "ram-latch",
    "ram-clear-edge",
    "ram-update",
    "ram-path",
    "ram-drive",
    "ram-restart",
    "ram-ready",
    "ram-all-clocks",
    "ram-bank-agree",
    "ram-raw-exact",
    "ram-independent",
    "impossible-burst",
    "ram-bank-separate",
    "unrestricted-rules",
    "unrestricted-cycle",
    "raw-count",
    "raw-cardinality",
    "raw-limits",
    "raw-contract",
    "raw-fit",
    "raw-state-optimum",
    "raw-no-bank",
    "raw-minimum",
]
MONITOR = """// WireWitness. Sample before every rising edge, including idle clocks.
// A valid alarm at t reports the event at t - 128.
// Sample clear high first. Wait for 128 active edges before valid.
// The ring is deliberately uninitialized. Warm-up masks old storage.
// probe[0] = reg_wr_en
// probe[1] = s_axil_awready
// probe[2] = s_axil_wready
module ww_monitor (
    input wire clk, clear,
    input wire [2:0] probe,
    output wire valid, alarm,
    output reg sticky
);
    wire candidate = probe == 3'd@first@ || probe == 3'd@second@;
    wire confirm = probe == 3'd@confirm@;
    reg pending, warmed;
    reg [6:0] cursor;
    // One clock resolves the candidate. Another clocks the RAM output.
    // A nonzero distance below the depth keeps both ports distinct.
    wire [6:0] read_slot = cursor - 7'd@distance@;
    (* ram_style = "block" *) reg memory [0:127];
    reg delayed;
    always @(posedge clk) begin
        // Even a clear edge may overwrite an old slot. No pre-clear
        // word is live in the next epoch.
        memory[cursor] <= @prior@pending && confirm;
        delayed <= memory[read_slot];
    end
    assign valid = @mask@clear && warmed;
    assign alarm = valid && @alarm@delayed;
    always @(posedge clk) begin
        pending <= candidate;
        if (@clear@clear) begin
            cursor <= 0;
            warmed <= 0;
            sticky <= 0;
        end else begin
            cursor <= cursor + 1'b@increment@;
            if (cursor == 7'd@stop@) warmed <= 1;
            if (@sticky@alarm) sticky <= 1;
        end
    end
endmodule
"""


def decode(raw):
    """Only constants and polarities may vary. Reject all other changes."""
    expect(len(raw) <= 2048, "Oversized RAM monitor")
    pattern = re.escape(MONITOR)
    for name in ("first", "second", "confirm"):
        pattern = pattern.replace(f"@{name}@", f"(?P<{name}>[0-7])")
    for name in ("distance", "stop"):
        pattern = pattern.replace(f"@{name}@", rf"(?P<{name}>[0-9]{{1,3}})")
    pattern = pattern.replace("@increment@", "(?P<increment>[01])")
    invert = {"prior": "p", "mask": "c", "alarm": "b", "clear": "c", "sticky": "hit"}
    for name in invert:
        pattern = pattern.replace(f"@{name}@", f"(?P<{name}>!?)")
    m = re.fullmatch(pattern, raw.decode("ascii"))
    expect(m is not None, "Unexpected RAM monitor wiring, clock or update")
    return {
        **{k: field(int(m[k]), 3) for k in ("first", "second", "confirm")},
        **{k: field(number(int(m[k]), 128), 7) for k in ("distance", "stop")},
        "increment": bit(int(m["increment"])),
        **{k: f"not {x}" if m[k] else x for k, x in invert.items()},
    }


def emit(controller, raw):
    # Choose k nonadjacent pulse positions by removing the k-1 forced
    # gaps. AnTT rederives this number by a two-term recurrence.
    states = sum(comb(129 - k, k) for k in range(65))
    fields = {
        **decode(raw),
        "controller": controller,
        "raw-count": numeral(states, width=90),
        "raw-excess": numeral(states - (1 << 89) - 1, width=90),
        "raw-room": numeral((1 << 90) - states, width=90),
    }
    terms = "\n".join((BASE / name).read_text() for name in ("WriteRAM.antt", "RawCost.antt"))
    for name, value in fields.items():
        marker = f"@{name}@"
        expect(terms.count(marker) == 1, f"Missing {name} in RAM equations")
        terms = terms.replace(marker, value)
    expect("@" not in terms, "Incomplete RAM equations")
    return terms
