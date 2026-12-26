"""Presence-aware pipeline reporter and checks for the emitted SystemVerilog.

A pending launch is missing, known clear, or known failed. Its trit moves
one place at every sampled clock. Later marked copies override earlier ones.
Truthful copies agree, so no bound on the number of omissions is needed.
The caller binds physical lanes to independently certified tap ages.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import execute, tool
from .spec import integer, require
from .validation import simulate
from .word_delay import choose


def layout(ages, delay, block):
    """Split each inter-tap gap into chunks. The deadline consumes no slot."""
    integer(delay, "delay", 0, 512)
    integer(block, "trits per block", 1, 5)
    require(type(ages) is tuple and 1 <= len(ages) <= 512, "Expected 1 to 512 tap ages")
    for age in ages:
        integer(age, "tap age", 0, delay)
    require(len(set(ages)) == len(ages), "Expected distinct tap ages")
    return [
        (start, min(block, stop - start))
        for a, stop in pairwise((*sorted(ages), delay))
        for start in range(a, stop, block)
    ]


def _width(length):
    return (3**length - 1).bit_length()


def cell(length):
    """Drop the most significant trit and insert at the least significant end."""
    integer(length, "cell length", 1, 5)
    w, unit = _width(length), 3 ** (length - 1)
    body = """    assign oldest = q;
    assign next_code = inserted;"""
    if length > 1:
        body = f"""    localparam [{w - 1}:0] ONE = {w}'d{unit}, TWO = {w}'d{2 * unit};
    wire [{w - 1}:0] tail = q >= TWO ? q - TWO : q >= ONE ? q - ONE : q;
    assign oldest = q >= TWO ? 2'd2 : q >= ONE ? 2'd1 : 2'd0;
    assign next_code = (tail << 1) + tail + inserted;"""
    return f"""module ww_trit_{length}(
    input wire [{w - 1}:0] q,
    input wire [1:0] inserted,
    output wire [{w - 1}:0] next_code,
    output wire [1:0] oldest
);
{body}
endmodule
"""


@dataclass(frozen=True)
class QualifiedRTL:
    """Ages are in physical pin order starting at probe[0]."""

    ages: tuple[int, ...]
    delay: int
    prior: int
    block: int
    ram: bool = False

    def __post_init__(self):
        integer(self.prior, "history", 0, 512)
        layout(self.ages, self.delay, self.block)
        require(
            type(self.ram) is bool and (not self.ram or self.block == 1),
            "Use either register packing or a shared word RAM",
        )
        if self.ram:
            choose(self.ages, self.delay)

    @property
    def bank(self):
        return choose(self.ages, self.delay) if self.ram else None

    @property
    def fill(self):
        return self.delay + self.prior

    @property
    def _blocks(self):
        return self.bank.blocks if self.ram else layout(self.ages, self.delay, self.block)

    def stats(self):
        phase = self.fill.bit_length()
        if self.ram:
            return {"phase_bits": phase, "sticky_bits": 1, **self.bank.stats(phase + 1)}
        blocks = self._blocks
        bits = sum(_width(n) for _, n in blocks)
        return {
            "data_bits": bits,
            "phase_bits": phase,
            "sticky_bits": 1,
            "state_bits": bits + phase + 1,
            "blocks": len(blocks),
        }

    def rtl(self):
        blocks = self._blocks
        bank = self.bank
        bits = bank.history_bits if bank else self.stats()["data_bits"]
        phase = self.fill.bit_length()
        lines = [
            "// WireWitness. Sample just before each rising edge, including idle clocks.",
            "// Hold clear through a rising edge before use and with every design reset.",
            f"// Sample {self.fill} is first valid. Sample t reports launch t - {self.delay}.",
            "// Mark only truthful readings present. Missing data may be arbitrary.",
            "// valid && !known means every copy of that launch was missing.",
            "// Sticky includes earlier alarms only and clears on the sampled edge.",
            "// Base 3, low digit newest. Missing = 0, clear = 1, failure = 2.",
            "// Spare codes are unreachable after clear. Reassert clear to recover.",
            *(f"// probe[{i}], present[{i}] have age {a}." for i, a in enumerate(self.ages)),
            "module ww_monitor (",
            "    input wire clk, clear,",
            f"    input wire [{len(self.ages) - 1}:0] probe, present,",
            "    output wire valid, known, alarm,",
            "    output reg sticky",
            ");",
        ]
        ready = "!clear"
        if phase:
            lines += [
                f"    localparam [{phase - 1}:0] LAST = {phase}'d{self.fill};",
                f"    reg [{phase - 1}:0] phase;",
                "    always @(posedge clk)",
                "        if (clear) phase <= 0;",
                "        else if (phase != LAST) phase <= phase + 1'b1;",
            ]
            ready += " && (phase == LAST)"
        if bits:
            lines += [
                f"    reg [{bits - 1}:0] history;",
                f"    wire [{bits - 1}:0] shifted;",
                "    always @(posedge clk)",
                "        if (clear) history <= 0;",
                "        else history <= shifted;",
            ]
        if bank:
            lines += bank.instance(phase)
        lane = {age: i for i, age in enumerate(self.ages)}
        carried = "2'd0"
        offset = 0
        for age, length in [*blocks, (self.delay, 0)]:
            if age in lane:
                i = lane[age]
                lines.append(
                    f"    wire [1:0] at_{age} = present[{i}] ? "
                    f"{{probe[{i}], !probe[{i}]}} : {carried};"
                )
                carried = f"at_{age}"
            if bank and length == bank.depth:
                lines += bank.connect(age, carried)
                carried = f"from_{age}"
            elif length:
                width = _width(length)
                span = f"[{offset + width - 1}:{offset}]"
                lines += [
                    f"    wire [1:0] from_{age};",
                    f"    ww_trit_{length} slot_{age}(.q(history{span}), .inserted({carried}),",
                    f"        .next_code(shifted{span}), .oldest(from_{age}));",
                ]
                carried = f"from_{age}"
                offset += width
        lines += [
            f"    assign valid = {ready};",
            f"    assign known = valid && |{carried};",
            f"    assign alarm = valid && {carried}[1];",
            "    always @(posedge clk)",
            "        if (clear) sticky <= 0;",
            "        else if (alarm) sticky <= 1;",
            "endmodule",
            "",
            *(cell(n) for n in sorted({length for _, length in blocks}) if not bank or n == 1),
            *([bank.module()] if bank else []),
        ]
        return "\n".join(lines)

    def _registers(self):
        stats = self.stats()
        regs = {
            "sticky": 1,
            "phase": stats["phase_bits"],
            "history": stats.get("history_bits", stats["data_bits"]),
        }
        if self.ram:
            regs["store.cursor"] = stats["cursor_bits"]
        return {name: width for name, width in regs.items() if width}

    def check_script(self):
        """Cut the actual positive-edge registers only after checking their interface."""
        if self.ram:
            from .word_step import check_script

            return check_script(self.bank)
        regs = self._registers()
        widths = "\n".join(
            f"select -assert-count 1 ww_monitor/i:{name}_q ww_monitor/s:{bits} %i"
            for name, bits in regs.items()
        )
        return f"""read_verilog -sv -noautowire monitor.sv
hierarchy -check -top ww_monitor
proc
flatten
select -assert-count 4 ww_monitor/i:*
select -assert-count 4 ww_monitor/o:*
select -assert-count 2 ww_monitor/i:probe ww_monitor/i:present %u ww_monitor/s:{len(self.ages)} %i
select -assert-count 6 ww_monitor/i:clk ww_monitor/i:clear %u ww_monitor/o:* %u ww_monitor/s:1 %i
select -assert-none ww_monitor/a:init ww_monitor/t:*latch* ww_monitor/t:$mem*
select -assert-count {len(regs)} ww_monitor/t:$dff
select -assert-none ww_monitor/t:*ff* ww_monitor/t:$dff %d
select -assert-none ww_monitor/t:$dff ww_monitor/r:CLK_POLARITY=1'1 %d ww_monitor/r:CLK_POLARITY=1 %d
select -assert-none ww_monitor/t:$dff ww_monitor/w:clk %co1:+[$dff,CLK] %d
expose -evert-dff -sep _ ww_monitor/t:$dff
{widths}
opt_clean
read_verilog -sv -noautowire step.sv
prep -top ww_step -flatten
select -assert-none t:*ff* t:*latch* t:$mem*
check -assert
opt -fine
simplemap
opt -fine
sat -verify -enable_undef -set-def-inputs -prove outputs_ok 1
sat -verify -enable_undef -set-def-inputs -prove state_ok 1
"""

    def _encoder(self, r, bits):
        """Independent weighted sum from two unpacked Boolean queues."""
        lines = [
            f"    function [{bits - 1}:0] encode(input [{r - 1}:0] seen, value);",
            "        begin",
        ]
        offset = 0
        for age, length in self._blocks:
            w = _width(length)
            start = age - min(self.ages)
            terms = [
                f"(seen[{j}] ? (value[{j}] ? {w}'d{2 * 3**k} : {w}'d{3**k}) : {w}'d0)"
                for k, j in enumerate(range(start, start + length))
            ]
            lines.append(f"            encode[{offset + w - 1}:{offset}] = " + " + ".join(terms) + ";")
            offset += w
        return [*lines, "        end", "    endfunction"]

    def miter(self):
        """Every valid code has an unpacked preimage. On clear allow *all* Q bits."""
        if self.ram:
            from .word_step import miter

            return miter(self, self.bank)
        regs = self._registers()
        first = min(self.ages)
        r = self.delay - first
        lane = {age: i for i, age in enumerate(self.ages)}

        def scatter(bus):
            parts = [
                f"{bus}[{lane[a]}]" if a in lane else "1'b0" for a in range(self.delay, first - 1, -1)
            ]
            return "{" + ", ".join(parts) + "}"

        lines = [
            "module ww_step(",
            "    input wire clk, clear,",
            f"    input wire [{len(self.ages) - 1}:0] probe, present,",
            *(f"    input wire [{n - 1}:0] {k}_q," for k, n in regs.items() if k != "history"),
        ]
        if r:
            bits = regs["history"]
            lines += [
                f"    input wire [{r - 1}:0] stored, payload,",
                f"    input wire [{bits - 1}:0] arbitrary_q,",
            ]
        lines += [
            "    output wire outputs_ok, state_ok",
            ");",
            "    wire valid, known, alarm, sticky;",
            *(f"    wire [{n - 1}:0] {k}_d;" for k, n in regs.items()),
            f"    wire [{r}:0] marks = {scatter('present')};",
            f"    wire [{r}:0] arrivals = {scatter('probe')};",
        ]
        checks = ["sticky_d == (!clear && (sticky_q || hit))"]
        ready = "!clear"
        if self.fill:
            p = regs["phase"]
            lines += [
                f"    wire full = phase_q == {p}'d{self.fill};",
                f"    wire [{p - 1}:0] following = phase_q + !full;",
            ]
            ready += " && full"
            checks.append(f"phase_d == (clear ? {p}'d0 : following)")
        if r:
            lines += [
                *self._encoder(r, bits),
                "    // Stored and payload vary independently. This covers every ternary state.",
                f"    wire [{bits - 1}:0] history_q = clear ? arbitrary_q : encode(stored, payload);",
                f"    wire [{r}:0] seen = marks | {{stored, 1'b0}};",
                f"    wire [{r}:0] value = (marks & arrivals) | (~marks & {{payload, 1'b0}});",
                f"    wire [{bits - 1}:0] packed_d = encode(seen[{r - 1}:0], value[{r - 1}:0]);",
            ]
            checks.append(f"history_d == (clear ? {bits}'d0 : packed_d)")
        else:
            lines += ["    wire [0:0] seen = marks, value = arrivals;"]
        lines += [
            "    ww_monitor dut(.clk(clk), .clear(clear), .probe(probe), .present(present),",
            *(f"                   .{k}_q({k}_q), .{k}_d({k}_d)," for k in regs),
            "                   .valid(valid), .known(known), .alarm(alarm), .sticky(sticky));",
            f"    wire ready = {ready};",
            f"    wire answered = ready && seen[{r}];",
            f"    wire hit = answered && value[{r}];",
            "    assign outputs_ok = valid == ready && known == answered &&",
            "                        alarm == hit && sticky == sticky_q;",
            "    assign state_ok = " + " && ".join(f"({c})" for c in checks) + ";",
            "endmodule",
            "",
        ]
        return "\n".join(lines)

    def testbench(self):
        """Generate launch-indexed receipts and compare at the exact due edge."""
        ages = "\n".join(f"        age[{i}] = {a};" for i, a in enumerate(self.ages))
        registers = self._registers()
        poison = "\n".join(f"        dut.{k} = '1;" for k in registers if k != "sticky")
        reset_check = " || ".join(f"dut.{k} !== 0" for k in registers)
        return f"""module ww_replay;
    localparam integer D = {self.delay}, H = {self.prior}, LANES = {len(self.ages)};
    localparam integer FILL = D+H, RUN = FILL+2*LANES+{36 + 2 * self.bank.depth if self.ram else 36};
    reg clk = 0, clear, held, ready, answered, hit;
    reg [LANES-1:0] probe, present;
    wire valid, known, alarm, sticky;
    ww_monitor dut(.*);
    reg samples [0:RUN];
    reg [LANES-1:0] receipts [0:RUN];
    integer age [0:LANES-1];
    integer t = 0, i, edges = 0, seed = 37;

    task tick(input reset, input integer mode);
        integer j, u;
        begin
            clear = reset;
            samples[t] = 1;
            receipts[t] = mode == 0 ? '1 : '0;
            if (mode == 1 && t > H) begin
                if (t <= H+2*LANES) begin
                    // Every lane is the sole witness for both outcomes.
                    receipts[t][(t-H-1) % LANES] = 1;
                    samples[t] = t > H+LANES;
                end else if (t <= H+2*LANES+2) begin
                    receipts[t] = '1;
                    samples[t] = t == H+2*LANES+1;
                end else begin
                    samples[t] = $random(seed);
                    for (j = 0; j < LANES; j = j+1)
                        receipts[t][j] = $random(seed);
                end
            end
            for (j = 0; j < LANES; j = j+1) begin
                u = t - age[j];
                present[j] = u >= 0 && receipts[u][j];
                probe[j] = present[j] ? samples[u] :
                           (u < 0 || (t+j) % 2 == 0 ? 1'bx : !samples[u]);
            end
            #1;
            ready = !reset && t >= FILL;
            answered = ready && |receipts[t-D];
            hit = answered && samples[t-D];
            if (valid !== ready || known !== answered || alarm !== hit || (edges && sticky !== held))
                $fatal(1, "Bad qualified outputs at edge %0d", edges);
            held = !reset && (held || hit);
            t = reset ? 0 : t + 1;
            clk = 1; #1; clk = 0;
            if (sticky !== held) $fatal(1, "Bad sticky update at edge %0d", edges);
            if (reset && ({reset_check})) $fatal(1, "Bad sampled clear");
            edges = edges + 1;
        end
    endtask

    initial begin
{ages}
        tick(1, 0);
        for (i = 0; i < FILL; i = i+1) tick(0, 0);
        tick(1, 0); // cancel the first due alarm
        for (i = 0; i < RUN; i = i+1) tick(0, 1);
        // Even spare codes must recover on a sampled clear.
{poison}
        tick(1, 2);
        for (i = 0; i <= FILL; i = i+1) tick(0, 2);
        $display("WIREWITNESS STREAM PASS");
        $finish;
    end
endmodule
"""

    def files(self):
        return {
            "monitor.sv": self.rtl(),
            "step.sv": self.miter(),
            "step.ys": self.check_script(),
            "replay_tb.sv": self.testbench(),
        }

    def validate(self, files, timeout):
        """Validate this reporter only. The caller checks any wrappers separately."""
        expected = self.files()
        require(
            type(files) is dict
            and all(type(name) is str for name in files)
            and all(
                type(files.get(name)) is str and files[name] == src for name, src in expected.items()
            ),
            "Changed qualified reporter or validation inputs",
        )
        with TemporaryDirectory(prefix="ww-qualified-") as wd:
            job = Path(wd)
            for name, text in expected.items():
                (job / name).write_text(text)
            simulate(
                job, "ww_replay", ["monitor.sv", "replay_tb.sv"], "WIREWITNESS STREAM PASS", timeout
            )
            log = execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=job, timeout=timeout)
            require(
                log.count("SAT proof finished - no model found: SUCCESS!") == 2,
                "Expected qualified output and next-state checks to succeed",
            )
        return {
            "simulated_samples": 3 * self.fill
            + 2 * len(self.ages)
            + 37
            + (2 * self.bank.depth if self.ram else 0),
            "simulated_reset_edges": 3,
            "yosys_step_checks": 2,
        }
