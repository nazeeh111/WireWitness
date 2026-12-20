"""Decode the one-bit AXI skid monitor independently of the RTL emitter.

Match the complete module, including clock polarity, nonblocking assignment
targets, omitted sticky else branch and ordered ports. Only a closed grammar
of scalar Boolean operands reaches AnTT. No SystemVerilog name is spliced in.
"""

from __future__ import annotations

import re
from pathlib import Path

from scan_terms import bit, expect

TEMPLATE = Path(__file__).resolve().parents[1] / "theory/horizon/SkidRTL.antt"
CLAIMS = [
    "rtl-equations",
    "sampled-reset",
    "power-counterexample",
    "warmup",
    "pre-edge",
    "rtl-target",
    "sticky-exact",
    "rtl-exact",
    "different-data",
    "history-register-needed",
]

HEADER = """// WireWitness. Sample the combinational outputs just before each rising edge.
// Target age 1. Discard the first 1 samples after clear.
// Assert synchronous clear for at least one edge before use.
// probe[0] = s_axis_tready
module ww_monitor (
    input  wire clk,
    input  wire clear,
    input  wire [0:0] probe,
    output wire valid,
    output wire alarm,
    output reg  sticky
);
"""

BODY = re.compile(r"""    reg \[0:0\] fill;
    always @\(posedge clk\) fill <= (?P<fill>!?clear);
    assign valid = (?P<enabled>!?clear) (?P<valid_op>&&|\|\|) \(fill >= 1'd(?P<threshold>[01])\);
    reg \[0:0\] past_0;
    always @\(posedge clk\) past_0 <= (?P<sample>~?probe\[0\]);
    wire gate_4 = (?P<now>~?probe\[0\]) (?P<gate_op>&|\|) (?P<old>~?past_0\[0\]);
    assign alarm = (?P<valid>!?valid) (?P<alarm_op>&&|\|\|) (?P<gate>!?gate_4);
    always @\(posedge clk\) begin
        if \((?P<reset>!?clear)\) sticky <= 1'b(?P<reset_bit>[01]);
        else if \((?P<set>!?alarm)\) sticky <= 1'b(?P<set_bit>[01]);
    end
endmodule
""")


def check_attachment(raw):
    """Require direct wiring to the shared clock, reset and the DUT's ready pin."""
    ports = ["input wire clk", "input wire rst"]
    channels = (
        ("data", 32),
        ("keep", 4),
        ("valid", 1),
        ("ready", 1),
        ("last", 1),
        ("id", 8),
        ("dest", 8),
        ("user", 1),
    )
    for side in ("s", "m"):
        for signal, width in channels:
            incoming = (side == "s") != (signal == "ready")
            direction = "input" if incoming else "output"
            size = "" if width == 1 else f"[{width - 1}:0] "
            ports.append(f"{direction} wire {size}{side}_axis_t{signal}")
    pins = [port.rsplit(" ", 1)[1] for port in ports]
    ports.extend(f"output wire ww_{name}" for name in ("valid", "alarm", "sticky"))
    decl = ",\n    ".join(ports)
    wires = ",\n        ".join(f".{pin}({pin})" for pin in pins)
    expected = f"""// Compile with the original RTL and monitor.sv. Use ww_attached as top.
module ww_attached (
    {decl}
);
    axis_register #(.DATA_WIDTH(32), .REG_TYPE(2)) ww_subject (
        {wires}
    );
    ww_monitor ww_observer (
        .clk(clk),
        .clear(rst),
        .probe({{s_axis_tready}}),
        .valid(ww_valid),
        .alarm(ww_alarm),
        .sticky(ww_sticky)
    );
endmodule
"""
    expect(raw == expected.encode("ascii"), "Unexpected AXI attachment or monitor wiring")


def equations(raw):
    expect(len(raw) <= 2048, "Unexpected compact module size")
    text = raw.decode("ascii")
    expect(text.startswith(HEADER), "Expected the one-wire AXI skid monitor header")
    match = BODY.fullmatch(text[len(HEADER) :])
    expect(match is not None, "Unsupported compact register layout or expression")

    def wire(key, term):
        return f"(not {term})" if match[key][0] in ("!", "~") else term

    def op(key):
        return "&&" if match[key] in ("&", "&&") else "||"

    def value(key):
        return bit(int(match[key]))

    return f"""abbrev pub wire-valid : Registers → Bool → Bool
wire-valid q c = {wire("enabled", "c")} {op("valid_op")} ge-bit q.0 {value("threshold")}

abbrev pub wire-gate : Registers → Bool → Bool
wire-gate q w = {wire("now", "w")} {op("gate_op")} {wire("old", "q.1")}

abbrev pub wire-alarm : Registers → Bool → Bool → Bool
wire-alarm q c w = {wire("valid", "(wire-valid q c)")} {op("alarm_op")} {wire("gate", "(wire-gate q w)")}

abbrev pub wire-step : Registers → Bool → Bool → Registers
wire-step q c w =
    ({wire("fill", "c")}, {wire("sample", "w")}, choose-bit {wire("reset", "c")} {value("reset_bit")}
        (choose-bit {wire("set", "(wire-alarm q c w)")} {value("set_bit")} q.2))"""


def extension(model, report, files, match):
    expect("compact" in model, "Expected --compact --implement 1 with a one-bit window")
    match(model, implement=1)
    match(report, implement=1)
    match(report["compact"], possible=True, history_bits=1, pin_count=1)
    match(
        report["monitor"],
        band=1,
        delay=1,
        history_bits=1,
        kind="window",
        pins=[{"index": 0, "net": "s_axis_tready", "oldest": 1}],
        startup_bits=1,
        state_bits=3,
        sticky_bits=1,
        valid="warm",
    )
    match(model["compact"]["detector"], nodes=["s_axis_tready@0", "s_axis_tready@1", [-2, 3]], root=4)
    check_attachment(files["attached.sv"])
    body = TEMPLATE.read_text()
    expect(body.count("-- @equations") == 1, "Missing or repeated hardware equations")
    return body.replace("-- @equations", equations(files["monitor.sv"]))
