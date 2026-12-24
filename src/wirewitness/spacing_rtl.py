"""Emit and check a fixed-delay monitor with independently encoded pulse blocks.

Physical block zero holds the newest sample in its low bit after decoding.
Only that sample still needs confirmation. Each block transfers one old
bit into its neighbor, so a clock never has to ripple across blocks.
"""

from __future__ import annotations

from .hardware import probe_map
from .spec import require
from .stream_rtl import Monitor


def _bits(n, value):
    return f"{n}'d{value}"


def _predicate(words, width):
    return " || ".join(f"probe == {_bits(width, v)}" for v in words) or "1'b0"


def _transition(name, block, first):
    """Pack one bit plane per lookup, indexed in unsigned code order.

    Carry uses only the stored code (and confirmation for a one-sample
    head), so the propagation path ends at the immediately older block.
    """
    b = block.bits
    length = 1 << b
    cond = ", input resolve" if first else ""
    lines = [
        f"    function automatic [{b}:0] {name}(",
        f"        input [{b - 1}:0] state, input feed{cond});",
    ]

    def mask(label, bits):
        size = len(bits)
        value = sum(int(bit) << j for j, bit in enumerate(bits))
        lines.append(f"        localparam [{size - 1}:0] {label} = {size}'h{value:x};")

    def bits(label, values, select):
        parts = []
        for i in range(b):
            ref = f"{label}_{i}"
            mask(ref, [(v >> i) & 1 for v in values])
            parts.append(f"{ref}[{select}]")
        return "{" + ", ".join(reversed(parts)) + "}"

    resolve_out = first and block.size == 1
    data, sends = [], []
    require(len(block.table) == length, "Incomplete physical codes")
    for row in block.table:
        require(
            len(row) == 4 and all(type(v) is int and 0 <= v < 2 * length for v in row),
            "Invalid block transition",
        )
        carry = row[2] & 1
        require(
            all((v & 1) == (carry if (not resolve_out or j >= 2) else 0) for j, v in enumerate(row)),
            "Oldest-bit output depends on inserted data",
        )
        require(first or row[:2] == row[2:], "An older block depends on confirmation")
        sends.append(carry)
        data.append(tuple(v >> 1 for v in row))
    mask("SEND", sends)
    outgoing = "SEND[state]" + (" && resolve" if resolve_out else "")

    if b <= 3:
        # At most five inputs per bit including both control predicates.
        index = "{state, resolve, feed}" if first else "{state, feed}"
        table = [value for row in data for value in (row if first else row[:2])]
        following = bits("NEXT", table, index)
    else:
        # With zero inserted the low bit is zero. A legal one increases
        # its rank by one. Cancelling the newest candidate clears bit one
        # of the shifted word, lowering the rank by two. Check these
        # identities against the complete table, spare patterns included.
        for low, with_bit, base, high in data:
            require(
                base - low in (0, 2)
                and high in (0, base + 1)
                and with_bit == (low + 1 if high or base != low else 0),
                "Unsupported pulse rank update",
            )
        lines += [
            "        // BASE shifts in zero. FREE permits a one instead.",
            *(["        // A cancelled candidate subtracts two before insertion."] if first else []),
        ]
        source = bits("BASE", [v[2] for v in data], "state")
        mask("FREE", [v[3] != 0 for v in data])
        if first:
            mask("CANCEL", [v[0] != v[2] for v in data])
        lines += [f"        reg [{b - 1}:0] moved;"]
        if first:
            lines += ["        reg drop;", "        drop = CANCEL[state] && !resolve;"]
        room = " || drop" if first else ""
        # The sign-extended drop bit and feed encode feed - 2 * drop.
        adjust = f"{{{{{b - 1}{{drop}}}}, feed}}" if first else f"{{{b - 1}'d0, feed}}"
        lines += [
            f"        moved = {source};",
            f"        if (!feed || FREE[state]{room}) moved = moved + {adjust};",
            "        else moved = 0;",
        ]
        following = "moved"
    lines += [f"        {name} = {{{following}, {outgoing}}};", "    endfunction"]
    return lines


def _book(block, label):
    """Independent codebook, including the default for an invalid shifted word."""
    lines = []
    for decoding in (False, True):
        name = ("decode_" if decoding else "encode_") + label
        source, target = (block.bits, block.size) if decoding else (block.size, block.bits)
        lines += [
            f"    function automatic [{target - 1}:0] {name}(input [{source - 1}:0] x);",
            "        case (x)",
        ]
        for i, word in enumerate(block.words):
            a, b = (i, word) if decoding else (word, i)
            lines.append(f"            {_bits(source, a)}: {name} = {_bits(target, b)};")
        lines += [
            f"            default: {name} = 0;",
            "        endcase",
            "    endfunction",
        ]
    return lines


class SpacedRTL(Monitor):
    """Use the standard source attachment and DUT preservation checks."""

    async_clear = False

    def rtl(self):
        bits = self.bits
        require(
            sum(b.size for b in self.blocks) == self.delay
            and 1 <= self.delay <= self.fill
            and sum(b.bits for b in self.blocks) == bits,
            "Pulse blocks do not cover the declared delay and register widths",
        )
        age = self.fill.bit_length()
        limit = _bits(age, self.fill)
        lines = [
            "// WireWitness. Sample before each rising edge, including idle clocks.",
            f"// A valid alarm at t reports the event at t - {self.delay}.",
            f"// Wait for {self.fill} active edge{'s' if self.fill != 1 else ''} after a sampled clear.",
            "// Valid marks warm-up only. Use legal streams and clear across a rising edge.",
            *(f"// probe[{p['index']}] = {p['net']}" for p in self.pins),
            "module ww_monitor (",
            "    input wire clk, clear,",
            f"    input wire [{self.width - 1}:0] probe,",
            "    output wire valid, alarm,",
            "    output reg sticky",
            ");",
            f"    wire candidate = {_predicate(self.candidate, self.width)};",
            f"    wire confirm = {_predicate(self.confirm, self.width)};",
            f'    (* fsm_encoding = "none" *) reg [{bits - 1}:0] ww_memory;',
            f"    wire [{bits - 1}:0] following;",
            f"    reg [{age - 1}:0] fill;",
            "    // Low bits hold the youngest block. SEND passes its oldest bit.",
            "    // Each function returns the next code followed by this outgoing bit.",
        ]
        keys = {}
        offset = 0
        incoming = "candidate"
        for i, block in enumerate(self.blocks):
            first = i == 0
            b = block.bits
            key = (first, b, block.table)
            if key not in keys:
                name = f"advance_{i}"
                keys[key] = name
                lines.extend(_transition(name, block, first))
            name = keys[key]
            window = f"[{offset + b - 1}:{offset}]"
            carry = f"carry_{i}"
            update = f"{name}(ww_memory{window}, {incoming}" + (", confirm)" if first else ")")
            lines += [
                (
                    f"    // Block {i} stores {block.size} sample{'s' if block.size != 1 else ''} "
                    f"in {b} bit{'s' if b != 1 else ''}."
                ),
                f"    wire {carry};",
                f"    assign {{following{window}, {carry}}} = {update};",
            ]
            incoming = carry
            offset += b
        lines += [
            f"    assign valid = !clear && (fill >= {limit});",
            f"    assign alarm = valid && {incoming};",
            "    always @(posedge clk) begin",
            "        if (clear) begin",
            "            fill <= 0;",
            "            ww_memory <= 0;",
            "            sticky <= 0;",
            "        end else begin",
            f"            if (fill < {limit}) fill <= fill + 1'b1;",
            "            ww_memory <= following;",
            "            if (alarm) sticky <= 1;",
            "        end",
            "    end",
            "endmodule",
            "",
        ]
        return "\n".join(lines)

    def miter(self):
        """Decode every lane, shift the whole tape once, then independently encode."""
        d = self.delay
        age = self.fill.bit_length()
        limit = _bits(age, self.fill)
        n = 1 << self.width
        candidates = sum(1 << x for x in self.candidate)
        confirms = sum(1 << x for x in self.confirm)
        lines = [
            "module ww_step(",
            "    input wire clk, clear,",
            f"    input wire [{self.width - 1}:0] probe,",
            "    output wire outputs_ok, state_ok",
            ");",
            f"    wire [{self.bits - 1}:0] source, dest;",
            f"    wire [{age - 1}:0] fill;",
            "    wire valid, alarm, sticky;",
            "    ww_monitor dut(.clk(clk), .clear(clear), .probe(probe), .valid(valid),",
            "                   .alarm(alarm), .sticky(sticky), .ww_memory(source), .fill(fill));",
            f"    localparam [{n - 1}:0] START = {n}'h{candidates:x};",
            f"    localparam [{n - 1}:0] CONFIRM = {n}'h{confirms:x};",
            f"    wire [{d - 1}:0] tape, resolved, shifted;",
            "    assign resolved[0] = tape[0] && CONFIRM[probe];",
            "    assign shifted[0] = START[probe];",
        ]
        if d > 1:
            lines += [
                f"    assign resolved[{d - 1}:1] = tape[{d - 1}:1];",
                f"    assign shifted[{d - 1}:1] = resolved[{d - 2}:0];",
            ]
        books = {}
        at = base = 0
        for block in self.blocks:
            key = block.bits, block.size, block.words
            if key not in books:
                books[key] = str(len(books))
                lines.extend(_book(block, books[key]))
            tag = books[key]
            bits = f"[{base + block.bits - 1}:{base}]"
            times = f"[{at + block.size - 1}:{at}]"
            lines += [
                f"    assign tape{times} = decode_{tag}(source{bits});",
                f"    assign dest{bits} = encode_{tag}(shifted{times});",
            ]
            base += block.bits
            at += block.size
        lines += [
            f"    wire ready = !clear && !(fill < {limit});",
            f"    wire hit = ready && resolved[{d - 1}];",
            "    assign outputs_ok = (valid == ready) && (alarm == hit);",
            f"    reg [{age - 1}:0] expected_age;",
            f"    reg [{self.bits - 1}:0] expected_memory;",
            "    reg expected_sticky;",
            "    always @(posedge clk) begin",
            f"        expected_age <= clear ? 0 : (fill >= {limit} ? fill : fill + 1'b1);",
            "        expected_memory <= clear ? 0 : dest;",
            "        expected_sticky <= !clear && (sticky || hit);",
            "    end",
            "    assign state_ok = (expected_age == fill) && (expected_memory == source)",
            "        && (expected_sticky == sticky);",
            "endmodule",
            "",
        ]
        return "\n".join(lines)

    @property
    def rules(self):
        """Warm up, resolve isolated pulses, stress every pin word and re-arm."""
        words = range(1 << self.width)
        quiet = next((w for w in words if w not in self.candidate), 0)
        take = next(iter(self.candidate), 0)
        yes = next(iter(self.confirm), 0)
        one = [take, yes, *([quiet] * self.delay)]
        return [
            None,
            *([quiet] * self.fill),
            *one,
            *one,
            None,
            *one[: self.delay],
            None,
            *words,
            *reversed(words),
            *([quiet] * self.fill),
            *one,
            None,
        ]

    def testbench(self):
        """Compare all sampled registers with an independently shifted bit string."""
        code = [
            "module ww_replay;",
            "    reg clk = 0, clear = 0, latched = 0;",
            f"    reg [{self.width - 1}:0] probe = 0;",
            "    wire valid, alarm, sticky;",
            "    ww_monitor dut(.*);",
            f"    task step(input reset, input [{self.width - 1}:0] word,",
            f"              input ready, input hit, input [{self.bits - 1}:0] updated,",
            f"              input [{self.fill.bit_length() - 1}:0] age);",
            "        begin",
            "            clear = reset; probe = word; #1;",
            '            if (valid !== ready || alarm !== hit) $fatal(1, "Delayed output");',
            '            if (!reset && sticky !== latched) $fatal(1, "Previous sticky");',
            "            latched = !reset && (latched || hit);",
            "            clk = 1; #1; clk = 0;",
            '            if (sticky !== latched || dut.fill !== age) $fatal(1, "Control update");',
            '            if (dut.ww_memory !== updated) $fatal(1, "Encoded update");',
            "        end",
            "    endtask",
            "    initial begin",
        ]
        age = tape = 0
        for word in self.rules:
            if word is None:
                age = tape = 0
                code.append("        step(1, 0, 0, 0, 0, 0);")
                continue
            if word not in self.confirm:
                tape &= ~1
            ready = int(age >= self.fill)
            hit = ready & (tape >> (self.delay - 1))
            age = min(age + 1, self.fill)
            tape = (tape << 1) | int(word in self.candidate)
            after = base = at = kept = 0
            for block in self.blocks:
                raw = (tape >> at) & ((1 << block.size) - 1)
                rank = block.words.index(raw) if raw in block.words else 0
                after |= rank << base
                kept |= block.words[rank] << at
                base += block.bits
                at += block.size
            tape = kept
            code.append(
                f"        step(0, {self.width}'d{word}, {ready}, {hit}, "
                f"{self.bits}'d{after}, {_bits(self.fill.bit_length(), age)});"
            )
        code += [
            '        $display("WIREWITNESS STREAM PASS");',
            "        $finish;",
            "    end",
            "endmodule",
            "",
        ]
        return "\n".join(code)

    def files(self, project):
        require(
            1 <= self.width == len(self.pins) <= 8
            and self.pins == probe_map(project.window, self)
            and [p["net"] for p in self.pins] == [t.label for t in self.taps(project.window)],
            "Packed monitor pin order changed",
        )
        return {**super().files(project), "step.ys": CHECK}

    def validate(self, project, files, timeout):
        result = super().validate(project, files, timeout)
        count = self.rules.count(None)
        result["simulated_reset_edges"] = count
        result["simulated_samples"] = result.pop("simulated_rules") - count
        result["block_relation"] = "all_binary_transitions"
        return result


# Yosys SAT models logical steps. Require rising-edge registers on clk and
# reject initializers before checking arbitrary state, clear and probe values.
CHECK = """read_verilog -sv -noautowire monitor.sv
proc
select -assert-none ww_monitor/a:init
select -assert-count 3 ww_monitor/t:$dff
select -assert-count 3 ww_monitor/t:$dff ww_monitor/r:CLK_POLARITY=1'1 %i
select -assert-none ww_monitor/t:$dff ww_monitor/w:clk %co1:+[$dff,CLK] %d
expose ww_monitor/ww_memory ww_monitor/fill
read_verilog -sv -noautowire step.sv
prep -top ww_step -flatten
memory_map
opt_clean
check -assert
sat -verify -seq 1 -enable_undef -set-def-inputs -set-init-def -prove outputs_ok 1
sat -verify -seq 2 -enable_undef -set-def-inputs -set-init-def -prove-skip 1 -prove state_ok 1
"""
