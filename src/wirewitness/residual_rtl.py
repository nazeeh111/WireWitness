"""A Mealy implementation of a checked total window function."""

from __future__ import annotations


def logic(memory):
    """At a pre-edge sample bit zero is the answer, higher bits are the next code."""
    bits = memory.bits
    rec = memory.record
    if "counter" in rec:
        from . import residual_counter

        return residual_counter.logic(memory, rec["counter"])

    def term(ref):
        return f"choice_{ref}" if ref >= 0 else f"{bits + 1}'d{~ref}"

    code = [
        f"    wire [{bits}:0] choice_{j} = probe[{pin}] ? {term(high)} : {term(low)};"
        for j, (pin, low, high) in enumerate(rec["step"])
    ]
    roots = rec["roots"]
    if bits == 0:
        return [*code, f"    wire [0:0] update = {term(roots[0])};"]
    code.extend(
        [
            # Preserve the verified binary width when the synthesizer supports it.
            f'    (* fsm_encoding = "none" *) reg [{bits - 1}:0] code;',
            f"    reg [{bits}:0] update;",
            "    always @* begin",
            "        case (code)",
            *(f"            {bits}'d{i}: update = {term(root)};" for i, root in enumerate(roots)),
            f"            default: update = {term(roots[0])};",
            "        endcase",
            "    end",
            f"    always @(posedge clk) code <= clear ? {bits}'d{memory.initial} : update[{bits}:1];",
        ]
    )
    return code


def relation(memory, fill, *, recode=None):
    """A two-frame induction step over the real registers, with a free reference tape.

    The reference shifts words even though the hardware never stores them.
    A clear must synchronize the implementations from *any* initial code.
    No encoding or feasibility assumption is made on the incoming probe bus.
    """
    count = fill.bit_length()
    bits = recode.bits if recode else memory.bits
    raw = memory.bits
    width = memory.width
    extra = []
    code = [
        "module ww_relation(input clk, clear,",
        f"    input [{max(1, width) - 1}:0] probe,",
        f"    input [{max(1, width * memory.h) - 1}:0] history,",
        "    output outputs_ok, state_ok);",
        "    wire valid, alarm, sticky;",
        "    reg enabled, expected_sticky;",
    ]
    if count:
        extra.append("fill")
        code += [f"    wire [{count - 1}:0] fill;", f"    reg [{count - 1}:0] expected_fill;"]
    if bits:
        extra.append("code")
        code += [f"    wire [{bits - 1}:0] code;", f"    reg [{bits - 1}:0] expected_code;"]
    ports = ", ".join(
        f".{p}({p})" for p in ["clk", "clear", "probe", "valid", "alarm", "sticky", *extra]
    )
    code.append(f"    ww_monitor subject({ports});")

    def stream(slot):
        if slot < width:
            return f"probe[{slot}]"
        return f"history[{slot - width}]"

    # Independently translate the original signed detector. Don't consult
    # the implementation's Mealy transitions to calculate the right answer.
    detector = memory.detector.serialize()
    refs = {1: "1'b1"}

    def value(ref):
        return refs[ref] if ref > 0 else "!" + refs[-ref]

    for idx, gate in enumerate(detector["nodes"], 2):
        if isinstance(gate, str):
            refs[idx] = stream(memory.columns[gate])
        else:
            refs[idx] = f"term_{idx}"
            code.append(f"    wire {refs[idx]} = {value(gate[0])} && {value(gate[1])};")

    def encode(prefix, read):
        def get(ref):
            return f"{prefix}_{ref}" if ref >= 0 else f"{raw}'d{~ref}"

        for j, (slot, low, high) in enumerate(memory.encoder):
            code.append(f"    wire [{raw - 1}:0] {get(j)} = {read(slot)} ? {get(high)} : {get(low)};")
        return get(len(memory.encoder) - 1)

    ok = ["sticky == expected_sticky"]
    related = "1'b1"
    assignments = []
    if bits:
        before = encode("old", lambda j: f"history[{j}]")
        after = encode("newcode", stream)
        related = f"(code == {before})"
        initial = memory.initial
        if recode:
            # Pick ANY tape for the current representative. Every representative
            # has a witness in the total certificate, including the fallback
            # used for spare codes. Its answer and packed successor fix the
            # entire physical transition on every word. The separate product
            # invariant connects those representatives to legal DUT histories.
            from .legal_rtl import lookup

            p = recode.packing
            code.extend(lookup("representative", "code", bits, raw, p.representatives))
            code.extend(lookup("packed_next", after, raw, bits, p.encode))
            related = f"(representative == {before})"
            # Derive the reset independently of the emitted register and
            # of the lowering's cached initial code.
            representatives = p.record["reduce"]
            reset_class = representatives[memory.record["initial"]]
            initial = sorted(set(representatives)).index(reset_class)
            after = "packed_next"
        elif memory.k < 1 << bits:
            # The implementation sends spare register values through the
            # transition for code 0. Use every tape that encodes to 0 as
            # its reference. Access witnesses ensure the class is nonempty.
            related += f" || (code >= {bits}'d{memory.k} && {before} == {bits}'d0)"
        assignments.append(f"        expected_code <= clear ? {bits}'d{initial} : {after};")
        ok.append("code == expected_code")
    ready = "!clear"
    if count:
        maximum = f"{count}'d{fill}"
        ready += f" && fill >= {maximum}"
        assignments.append(
            f"        expected_fill <= clear ? 0 : (fill >= {maximum} ? fill : fill + 1'b1);"
        )
        ok.append("fill == expected_fill")
    code += [
        f"    wire ready = {ready};",
        f"    wire hit = ready && {value(detector['root'])};",
        f"    wire linked = clear || {related};",
        "    assign outputs_ok = !linked || (valid == ready && alarm == hit);",
        "    always @(posedge clk) begin",
        "        enabled <= linked;",
        "        expected_sticky <= !clear && (sticky || hit);",
        *assignments,
        "    end",
        f"    assign state_ok = !enabled || ({' && '.join(ok)});",
        "endmodule",
        "",
    ]

    script = [
        "design -reset",
        "read_verilog -sv -noautowire monitor.sv",
        "proc",
        *[f"expose ww_monitor/{name}" for name in extra],
        "read_verilog -sv -noautowire relation.sv",
        "prep -top ww_relation -flatten",
        "memory_map",
        "opt_clean",
        "check -assert",
        "sat -verify -seq 1 -enable_undef -set-def-inputs -set-init-def -prove outputs_ok 1",
        "sat -verify -seq 2 -enable_undef -set-def-inputs -set-init-def -prove-skip 1 -prove state_ok 1",
        "",
    ]
    return "\n".join(code), "\n".join(script)
