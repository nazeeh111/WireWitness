"""Stateless channel RTL and independent checks of the supplied Boolean care tables."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from . import channel_lut, validation
from .channel_support import projected_encoder
from .common import execute, tool
from .spec import require


def _bus(bits):
    return f"[{max(1, bits) - 1}:0]"


def _module(name, inputs, output, width, rows):
    """Build a shared mux DAG. Don't-care words can take either binary value."""
    ports = [f"input wire {_bus(size)} {port}" for port, size in inputs]
    ports.append(f"output wire {_bus(width)} {output}")
    lines = [f"module {name}(", "    " + ",\n    ".join(ports), ");"]
    pins = [f"{port}[{i}]" for port, size in reversed(inputs) for i in range(size)]
    table, gates = {}, {}
    for word, value in rows:
        require(table.setdefault(word, value) == value, f"Conflicting {name} outputs")
    require(table, f"Empty {name} table")

    def split(low, high, bit):
        if not low or not high:
            return "1'b1" if high else "1'b0"
        mask = 1 << bit
        lo = {x for x in low if x & mask}
        hi = {x for x in high if x & mask}
        if not (lo or hi) or (lo == low and hi == high):
            return split(low, high, bit - 1)
        zero = split(low - lo, high - hi, bit - 1)
        one = split(lo, hi, bit - 1)
        if zero == one:
            return zero
        pin = pins[bit]
        if (zero, one) == ("1'b0", "1'b1"):
            return pin
        if (zero, one) == ("1'b1", "1'b0"):
            return "~" + pin
        key = pin, one, zero
        if key not in gates:
            gates[key] = f"g{len(gates)}"
            lines.append(f"    wire {gates[key]} = {pin} ? {one} : {zero};")
        return gates[key]

    for i in range(max(1, width)):
        low = {word for word, value in table.items() if not value & (1 << i)}
        high = table.keys() - low
        # Greedily remove pins if their projection still determines this output bit.
        for j in range(len(pins)):
            mask = ~(1 << j)
            a, b = {x & mask for x in low}, {x & mask for x in high}
            if a.isdisjoint(b):
                low, high = a, b
        expr = split(low, high, len(pins) - 1)
        lines.append(f"    assign {output}[{i}] = {expr};")
    return "\n".join([*lines, "endmodule", ""])


def _sizes(model):
    return (
        len(model["sender"]),
        len(model["side"]),
        len(model["events"]),
        model["width"],
        len(model["raw"]),
    )


def _hardware(model):
    n, m, p, w, r = _sizes(model)

    def module(name, inputs, output, width, rows):
        if "lut4" in model:
            return channel_lut.emit("ww_" + name, inputs, output, width, model["lut4"][name])
        return _module("ww_" + name, inputs, output, width, rows)

    # Keep the original port numbering but prevent the mux builder from
    # substituting a correlated input outside the certified support.
    table = projected_encoder(model, packed=False) if "support" in model else model["encoder"]
    sender = module("sender", [("x", n)], "code", w, table)
    decoder = (((c << m) | y, e) for c, y, e in model["decoder"])
    receiver = module("receiver", [("code", w), ("y", m)], "events", p, decoder)
    channel = f"""// Packed MSB first. Logical widths: x={n}, y={m}, code={w}, events={p}.
// A zero-width port has one dummy bit. Only the listed Boolean rows are specified.
{sender}
{receiver}
module ww_channel(
    input wire {_bus(n)} x,
    input wire {_bus(m)} y,
    output wire {_bus(w)} code,
    output wire {_bus(p)} events
);
    ww_sender tx(.x(x), .code(code));
    ww_receiver rx(.code(code), .y(y), .events(events));
endmodule
"""

    def project(x):
        raw = 0
        for index in model["raw"]:
            raw = (raw << 1) | ((x >> (n - 1 - index)) & 1)
        return raw

    baseline = (((project(x) << m) | y, e) for x, y, e in model["rows"])
    raw = module("raw", [("raw", r), ("y", m)], "events", p, baseline)
    return {"channel.sv": channel, "raw.sv": raw}


def _literal(size, word):
    return f"{max(1, size)}'d{word:d}"


def _checks(model):
    """Free-input implications for SAT and literal input/output vectors for Icarus."""
    n, m, p, w, r = _sizes(model)
    raw = "{" + ", ".join(f"x[{n - 1 - i}]" for i in model["raw"]) + "}" if r else "dummy"
    wiring = f"""    wire {_bus(w)} code, sent;
    wire {_bus(p)} events, decoded, baseline;
    ww_channel dut(.x(x), .y(y), .code(code), .events(events));
    ww_sender sender(.x(x), .code(sent));
    ww_receiver receiver(.code(given_code), .y(y), .events(decoded));
    ww_raw reference(.raw({raw}), .y(y), .events(baseline));"""
    inputs = [("x", n), ("y", m), ("given_code", w)]
    if not r:
        inputs.append(("dummy", 1))
    names = ["sender", "receiver", "channel", "raw"]
    ports = [f"input wire {_bus(bits)} {name}" for name, bits in inputs]
    ports.extend(f"output wire {name}_ok" for name in names)
    miter = ["module ww_channel_miter(", "    " + ",\n    ".join(ports), ");", wiring]
    if "support" in model:
        # Check independence even off the care set. For every X, clearing all
        # omitted bits must leave the generated message unchanged.
        mask = sum(1 << (n - i - 1) for i in model["support"]["pins"])
        miter.extend(
            [
                f"    wire {_bus(w)} restricted;",
                f"    ww_sender masked(.x(x & {_literal(n, mask)}), .code(restricted));",
            ]
        )
    tb = [
        "module ww_channel_tb;",
        *(f"    reg {_bus(bits)} {name} = 0;" for name, bits in inputs),
        wiring,
        "    initial begin",
    ]
    # Schedule checks sharing a sample together. Preserve any extra local care rows.
    encoder = dict(model["encoder"])
    samples = {(x, y, encoder[x]): [] for x, y, e in model["rows"]}
    sender = {x: (x, y, c) for x, y, c in samples}
    receiver = {(c, y): (x, y, c) for x, y, c in samples}
    for name, rows in zip(names, (model["encoder"], model["decoder"], model["rows"], model["rows"])):
        miter.append(f"    wire [{len(rows) - 1}:0] {name}_cases;")
        for i, row in enumerate(rows):
            if name == "sender":
                x, c = row
                sample = sender.get(x, (x, 0, c))
                drive = [("x", n, x)]
                result, expected = "sent", _literal(w, c)
            elif name == "receiver":
                c, y, e = row
                sample = receiver.get((c, y), (0, y, c))
                drive = [("given_code", w, c), ("y", m, y)]
                result, expected = "decoded", _literal(p, e)
            else:
                x, y, e = row
                sample = x, y, encoder[x]
                drive = [("x", n, x), ("y", m, y)]
                result, expected = "baseline", _literal(p, e)
                if name == "channel":
                    result = "{code, events}"
                    expected = "{" + _literal(w, encoder[x]) + ", " + expected + "}"
            # Dummy inputs are unconstrained, including a zero-bit receiver code.
            guard = "".join(f"{pin} != {_literal(k, v)} || " for pin, k, v in drive if k)
            miter.append(f"    assign {name}_cases[{i}] = {guard}({result} === {expected});")
            samples.setdefault(sample, []).append(
                f'        if ({result} !== {expected}) $fatal(1, "{name} row {i}");'
            )
        extra = " && (sent === restricted)" if name == "sender" and "support" in model else ""
        miter.append(f"    assign {name}_ok = &{name}_cases{extra};")
    for (x, y, c), checks in samples.items():
        tb.append(
            f"        x = {_literal(n, x)}; y = {_literal(m, y)}; given_code = {_literal(w, c)}; #1;"
        )
        tb.extend(checks)
    tb.extend(['        $display("WIREWITNESS CHANNEL PASS");', "        $finish;", "    end"])
    script = [
        "read_verilog -sv -noautowire channel.sv raw.sv channel_miter.sv",
        *(["setattr -mod -unset keep_hierarchy"] if "lut4" in model else []),
        "prep -top ww_channel_miter -flatten",
        "check -assert",
        # Restrict each proof to the complete fan-in of its own result.
        *(
            f"sat -verify -enable_undef -set-def-inputs -prove {name}_ok 1 */w:{name}_ok %ci*"
            for name in names
        ),
    ]
    return {
        "channel_tb.sv": "\n".join([*tb, "endmodule", ""]),
        "channel_miter.sv": "\n".join([*miter, "endmodule", ""]),
        "channel.ys": "\n".join([*script, ""]),
    }


def emit(model) -> dict[str, str]:
    """Export a validated, feasible channel record. No user labels enter the RTL."""
    return {**_hardware(model), **_checks(model)}


def validate(model, files, timeout):
    """Check trusted, freshly generated RTL against a reference rebuilt from the record."""
    with TemporaryDirectory(prefix="ww-channel-") as directory:
        job = Path(directory)
        for name, text in _checks(model).items():
            require(files.get(name) == text, f"Changed channel check {name}")
            (job / name).write_text(text)
        for name in ("channel.sv", "raw.sv"):
            require(name in files, f"Missing channel hardware {name}")
            (job / name).write_text(files[name])
        validation.simulate(
            job,
            "ww_channel_tb",
            ["channel.sv", "raw.sv", "channel_tb.sv"],
            "WIREWITNESS CHANNEL PASS",
            timeout,
        )
        log = execute([tool("yosys"), "-Q", "-s", "channel.ys"], cwd=job, timeout=timeout)
        require(
            log.count("SAT proof finished - no model found: SUCCESS!") == 4,
            "Expected SAT proofs of the sender, receiver, channel and raw baseline",
        )
    return {
        "simulated_rows": len(model["rows"]),
        "encoder_words": len(model["encoder"]),
        "decoder_rows": len(model["decoder"]),
        "raw_checked": True,
        "yosys_sat_checks": 4,
    }
