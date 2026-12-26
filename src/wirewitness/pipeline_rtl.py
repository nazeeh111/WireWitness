"""Clock a purchased pipeline tap the remaining distance to its deadline.

The allocation proof supplies the tap's age. These checks establish the
delay after the tap, the clear and sticky behavior and the wrapper wiring.
"""

from __future__ import annotations

from .common import canonical, digest
from .hardware import probe_map
from .spec import integer, require
from .stream_rtl import Monitor


class PipelineRTL(Monitor):
    """A one-pin observer. Age is a property of the tap in the design."""

    async_clear = False
    rules = ()  # The stream validator also supports table-based emitters.

    def __init__(self, w, index, *, age, delay, prior):
        self._origin = w.origin
        require(w.all_taps, "A pipeline monitor needs a live tap")
        self.chosen = (integer(index, "pipeline tap", 0, len(w.all_taps) - 1),)
        self.delay = integer(delay, "delay", 0, 512)
        self.age = integer(age, "tap age", 0, self.delay)
        self.prior = integer(prior, "history", 0, 512)
        self._tap = w.all_taps[index]
        require(self._tap.age == 0 and w.spec.last == 0, "A pipeline tap must be live")
        self.pins = probe_map(w, self)
        self._bound = self._identity()
        self._exports = None

    def _identity(self):
        return (
            self._origin,
            self._tap,
            canonical([self.chosen, self.pins, self.delay, self.age, self.prior]),
        )

    @property
    def fill(self):
        return self.delay + self.prior

    @property
    def bits(self):
        return self.delay - self.age

    def check_binding(self):
        require(self._identity() == self._bound, "Changed pipeline monitor subject")

    def stats(self):
        self.check_binding()
        phase = self.fill.bit_length()
        return {
            "kind": "pipeline",
            "delay": self.delay,
            "previous_samples": self.prior,
            "age": self.age,
            "data_bits": self.bits,
            "phase_bits": phase,
            "sticky_bits": 1,
            "state_bits": self.bits + phase + 1,
        }

    def rtl(self):
        self.check_binding()
        p, r = self.fill.bit_length(), self.bits
        lines = [
            "// WireWitness. Sample before each rising edge, including idle clocks.",
            "// Assert clear across a rising edge before use and with each design reset.",
            f"// probe[0] = {self._tap.label}, age {self.age}. Store {r} more samples.",
            f"// First valid sample {self.fill} (zero-based). Alarm at t reports t - {self.delay}.",
            "module ww_monitor (",
            "    input wire clk, clear,",
            "    input wire [0:0] probe,",
            "    output wire valid, alarm,",
            "    output reg sticky",
            ");",
        ]
        ready, source = "!clear", "probe[0]"
        if p:
            lines += [
                f"    localparam [{p - 1}:0] LAST = {p}'d{self.fill};",
                f"    reg [{p - 1}:0] phase;",
                "    always @(posedge clk)",
                "        if (clear) phase <= 0;",
                "        else if (phase != LAST) phase <= phase + 1'b1;",
            ]
            ready += " && (phase == LAST)"
        if r:
            shifted = "probe[0]" if r == 1 else f"{{history[{r - 2}:0], probe[0]}}"
            lines += [
                f"    reg [{r - 1}:0] history;",
                "    always @(posedge clk)",
                "        if (clear) history <= 0;",
                f"        else history <= {shifted};",
            ]
            source = f"history[{r - 1}]"
        lines += [
            f"    assign valid = {ready};",
            f"    assign alarm = valid && {source};",
            "    always @(posedge clk)",
            "        if (clear) sticky <= 0;",
            "        else if (alarm) sticky <= 1;",
            "endmodule",
            "",
        ]
        return "\n".join(lines)

    def _registers(self):
        self.check_binding()
        regs = {"sticky": 1, "phase": self.fill.bit_length(), "history": self.bits}
        return {name: bits for name, bits in regs.items() if bits}

    def check_script(self):
        """Check the actual clock and register widths before cutting the flops."""
        regs = self._registers()
        widths = "\n".join(
            f"select -assert-count 1 ww_monitor/i:{name}_q ww_monitor/s:{bits} %i"
            for name, bits in regs.items()
        )
        return f"""read_verilog -sv -noautowire monitor.sv
proc
select -assert-count 3 ww_monitor/i:*
select -assert-count 3 ww_monitor/o:*
select -assert-count 6 ww_monitor/i:* ww_monitor/o:* %u ww_monitor/s:1 %i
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
sat -verify -enable_undef -set-def-inputs -prove outputs_ok 1
sat -verify -enable_undef -set-def-inputs -prove state_ok 1
"""

    def miter(self):
        """Compare every Q pattern with a one-step FIFO and elapsed-time reference."""
        regs = self._registers()
        lines = [
            "module ww_step(",
            "    input wire clk, clear, probe,",
            *(f"    input wire [{n - 1}:0] {k}_q," for k, n in regs.items()),
            "    output wire outputs_ok, state_ok",
            ");",
            "    wire valid, alarm, sticky;",
            *(f"    wire [{n - 1}:0] {k}_d;" for k, n in regs.items()),
            "    ww_monitor dut(.clk(clk), .clear(clear), .probe(probe),",
            *(f"                   .{k}_q({k}_q), .{k}_d({k}_d)," for k in regs),
            "                   .alarm(alarm), .valid(valid), .sticky(sticky));",
        ]
        checks = ["sticky_d == (!clear && (sticky_q || hit))"]
        ready = "!clear"
        if self.fill:
            p = regs["phase"]
            # Progress one step at every non-final pattern. Spare patterns
            # wrap modulo the actual register width and stay invalid.
            lines += [
                f"    wire full = phase_q == {p}'d{self.fill};",
                f"    wire [{p - 1}:0] following = phase_q + !full;",
            ]
            ready += " && full"
            checks.append(f"phase_d == (clear ? {p}'d0 : following)")
        if self.bits:
            # Form the complete word by appending once. The high bit is
            # due now and the lower bits must remain after this edge.
            r = self.bits
            lines.append(f"    wire [{r}:0] word = {{history_q, probe}};")
            checks.append(f"history_d == (clear ? {r}'d0 : word[{r - 1}:0])")
        due = f"word[{self.bits}]" if self.bits else "probe"
        lines += [
            f"    wire ready = {ready};",
            f"    wire hit = ready && {due};",
            "    assign outputs_ok = valid == ready && alarm == hit && sticky == sticky_q;",
            "    assign state_ok = " + " && ".join(f"({c})" for c in checks) + ";",
            "endmodule",
            "",
        ]
        return "\n".join(lines)

    def testbench(self):
        """Index sampled inputs directly. Include rearm just as an alarm would fire."""
        self.check_binding()
        return f"""module ww_replay;
    localparam integer FILL = {self.fill}, DATA = {self.bits};
    reg clk = 0, clear, probe, held, ready, hit;
    wire valid, alarm, sticky;
    ww_monitor dut(.*);
    reg samples [0:FILL+DATA+8];
    integer t = 0, i, edges = 0;

    task tick(input reset, input x);
        begin
            clear = reset; probe = x; #1;
            samples[t] = x;
            ready = !reset && t >= FILL;
            hit = ready ? samples[t-DATA] : 0;
            if (valid !== ready || alarm !== hit || (edges && sticky !== held))
                $fatal(1, "Bad pipeline outputs at edge %0d", edges);
            held = !reset && (held || hit);
            t = reset ? 0 : t + 1;
            clk = 1; #1; clk = 0;
            if (sticky !== held) $fatal(1, "Bad sticky update at edge %0d", edges);
            edges = edges + 1;
        end
    endtask

    initial begin
        tick(1, 0);
        for (i = 0; i < FILL; i = i + 1) tick(0, 1);
        tick(1, 1);
        for (i = 0; i < FILL+DATA+8; i = i + 1)
            tick(0, i == FILL-DATA || i % 7 == 4);
        tick(1, 1);
        for (i = 0; i <= FILL; i = i + 1) tick(0, 0);
        $display("WIREWITNESS STREAM PASS");
        $finish;
    end
endmodule
"""

    def _installation(self, project):
        self.check_binding()
        require(
            self.chosen[0] < len(project.window.all_taps)
            and self.pins == probe_map(project.window, self)
            and self.taps(project.window) == [self._tap]
            and project.circuit.wires(self._tap.label) == (self._tap.wire,),
            "Changed pipeline probe binding",
        )

    def files(self, project):
        self._installation(project)
        files = {**super().files(project), "step.ys": self.check_script()}
        # Emit the large DUT wrapper only once. Remember the exact bytes in
        # either naming convention, including AllocationBundle's annotations.
        exported = {k: digest(v.encode()) for k, v in files.items()}
        named = dict(exported)
        for name in ("attached.sv", "instrumented.sv"):
            if name in files:
                text = files[name].replace(
                    " and monitor.sv. Use ww_", f" and b{self.bits}-monitor.sv. Use ww_"
                )
                named[name] = digest(text.encode())
        self._exports = exported, named
        return files

    def validate(self, project, files, timeout):
        self._installation(project)
        fresh = project.fresh()
        self._installation(fresh)
        if self._exports is None:
            self.files(fresh)
        require(type(files) is dict, "Invalid pipeline export")
        files = files.copy()
        require(
            all(type(k) is str and type(v) is str for k, v in files.items())
            and {k: digest(v.encode()) for k, v in files.items()} in self._exports,
            "Changed pipeline export or validation inputs",
        )
        result = super().validate(fresh, files, timeout)
        result.pop("simulated_rules")
        result["simulated_samples"] = 3 * self.fill + self.bits + 9
        result["simulated_reset_edges"] = 3
        result["pipeline_relation"] = "all_binary_transitions"
        return result
