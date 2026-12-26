"""Report a purchased pipeline tap or recover from missing delayed copies.

The allocation proof supplies the tap ages. These checks establish the
delay after each tap, the clear and sticky behavior and the wrapper wiring.
"""

from __future__ import annotations

from itertools import pairwise

from .common import canonical, digest
from .hardware import probe_map
from .spec import integer, require
from .stream_rtl import Monitor


class PipelineRTL(Monitor):
    """A one-pin observer. Age is a property of the tap in the design."""

    async_clear = False
    rules = ()  # The stream validator also supports table-based emitters.

    def __init__(self, w, index, *, age, delay, prior):
        self._bind(w, (index,), (age,), delay, prior)

    def _bind(self, w, indices, ages, delay, prior):
        self._origin = w.origin
        self.delay = integer(delay, "delay", 0, 512)
        self.prior = integer(prior, "history", 0, 512)
        require(w.all_taps, "A pipeline monitor needs a live tap")
        self.chosen = tuple(integer(i, "pipeline tap", 0, len(w.all_taps) - 1) for i in indices)
        self.ages = tuple(integer(a, "tap age", 0, self.delay) for a in ages)
        self.age = self.ages[0]
        self.erasures = len(self.chosen) - 1
        self._taps = tuple(self.taps(w))
        require(
            w.spec.last == 0 and all(t.age == 0 for t in self._taps), "A pipeline tap must be live"
        )
        self.pins = probe_map(w, self)
        require(len(self.pins) == len(self.chosen), "Pipeline taps must have distinct pins")
        self._bound = self._identity()
        self._exports = None

    def _identity(self):
        return (
            self._origin,
            self._taps,
            canonical(
                [self.chosen, self.pins, self.delay, self.age, self.prior, self.ages, self.erasures]
            ),
        )

    @property
    def fill(self):
        return self.delay + self.prior

    @property
    def bits(self):
        return self.delay - self.age

    def check_binding(self):
        require(
            type(self.chosen) is tuple
            and type(self.ages) is tuple
            and type(self.pins) is list
            and self._identity() == self._bound,
            "Changed pipeline monitor subject",
        )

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

    def _pin_notes(self):
        return [
            f"// probe[0] = {self._taps[0].label}, age {self.age}. Store {self.bits} more samples."
        ]

    def _datapath(self):
        r = self.bits
        shifted = "probe[0]" if r == 1 else f"{{history[{r - 2}:0], probe[0]}}"
        return [], shifted, f"history[{r - 1}]"

    def rtl(self):
        self.check_binding()
        p, r = self.fill.bit_length(), self.bits
        lines = [
            "// WireWitness. Sample before each rising edge, including idle clocks.",
            "// Assert clear across a rising edge before use and with each design reset.",
            *self._pin_notes(),
            f"// First valid sample {self.fill} (zero-based). Alarm at t reports t - {self.delay}.",
            "module ww_monitor (",
            "    input wire clk, clear,",
            f"    input wire [{self.erasures}:0] probe{', present' if self.erasures else ''},",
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
            logic, shifted, source = self._datapath()
            lines += [
                f"    reg [{r - 1}:0] history;",
                *logic,
                "    always @(posedge clk)",
                "        if (clear) history <= 0;",
                f"        else history <= {shifted};",
            ]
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
        inputs, single = (4, 5) if self.erasures else (3, 6)
        # Split sparse masks before SAT so long runs of identical shift
        # logic collapse structurally on both sides of the comparison.
        simplify = "\nopt -fine\nsimplemap\nopt -fine" if self.erasures else ""
        buses = ""
        if self.erasures:
            buses = (
                "\nselect -assert-count 2 ww_monitor/i:probe ww_monitor/i:present %u "
                f"ww_monitor/s:{len(self.pins)} %i"
            )
        return f"""read_verilog -sv -noautowire monitor.sv
proc
select -assert-count {inputs} ww_monitor/i:*
select -assert-count 3 ww_monitor/o:*
select -assert-count {single} ww_monitor/i:* ww_monitor/o:* %u ww_monitor/s:1 %i{buses}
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
check -assert{simplify}
sat -verify -enable_undef -set-def-inputs -prove outputs_ok 1
sat -verify -enable_undef -set-def-inputs -prove state_ok 1
"""

    def _reference(self):
        # Append once. The high bit is due now and lower bits remain after this edge.
        return [f"    wire [{self.bits}:0] word = {{history_q, probe}};"], []

    def miter(self):
        """Compare every Q pattern with a one-step FIFO and elapsed-time reference."""
        regs = self._registers()
        ports, connect = ["    input wire clk, clear, probe,"], ""
        if self.erasures:
            ports = [
                "    input wire clk, clear,",
                f"    input wire [{self.erasures}:0] probe, present,",
                # Source values and past receipt flags are for checking only.
                f"    input wire [{self.erasures}:0] truth, seen,",
            ]
            connect = " .present(present),"
        lines = [
            "module ww_step(",
            *ports,
            *(f"    input wire [{n - 1}:0] {k}_q," for k, n in regs.items()),
            "    output wire outputs_ok, state_ok",
            ");",
            "    wire valid, alarm, sticky;",
            *(f"    wire [{n - 1}:0] {k}_d;" for k, n in regs.items()),
            "    ww_monitor dut(.clk(clk), .clear(clear), .probe(probe)," + connect,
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
            r = self.bits
            reference, obligations = self._reference()
            lines += reference
            checks += obligations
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
            max(self.chosen) < len(project.window.all_taps)
            and self.pins == probe_map(project.window, self)
            and tuple(self.taps(project.window)) == self._taps
            and all(project.circuit.wires(t.label) == (t.wire,) for t in self._taps),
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
        if self.erasures:
            result["simulated_samples"] += 2 * len(self.pins)
        result["simulated_reset_edges"] = 3
        result["pipeline_relation"] = "all_binary_transitions"
        return result


class ErasureRTL(PipelineRTL):
    """E+1 copies in increasing age order, with one presence bit per physical pin.

    At least one copy of each event must arrive, counting across the different
    clocks when those copies are due. No register holds a validity mask.
    """

    def __init__(self, w, indices, *, ages, delay, prior):
        require(
            type(indices) is tuple and type(ages) is tuple and len(indices) == len(ages) >= 2,
            "An erasure monitor needs matching tuples of at least two taps and ages",
        )
        self._bind(w, indices, ages, delay, prior)
        require(
            all(a < b for a, b in pairwise(ages)),
            "Erasure tap ages must be strictly increasing",
        )

    def _pin_ages(self):
        by_name = {t.label: age for t, age in zip(self._taps, self.ages)}
        return [by_name[p["net"]] for p in self.pins]

    def stats(self):
        return {**super().stats(), "erasures": self.erasures, "ages": self._pin_ages()}

    def _pin_notes(self):
        return [
            "// present[i] marks a reliable probe[i]. For each source event at u,",
            "// at least one lane i must be present at u + age[i].",
            "// valid indicates elapsed time only. No loss detector is included.",
            *(
                f"// probe[{i}] = {pin['net']}, age {age}."
                for i, (pin, age) in enumerate(zip(self.pins, self._pin_ages()))
            ),
        ]

    def _datapath(self):
        # Shift gaps as slices. Only selected ages need a multiplexer.
        r = self.bits
        lane = {p["net"]: p["index"] for p in self.pins}
        logic = [
            "    // Combinational. The last slot is due now.",
            f"    wire [{r}:0] carried = {{history, 1'b0}};",
            f"    wire [{r}:0] slots;",
        ]
        for tap, (age, end) in zip(self._taps, pairwise((*self.ages, self.delay + 1))):
            i, j = lane[tap.label], age - self.age
            logic.append(f"    assign slots[{j}] = present[{i}] ? probe[{i}] : carried[{j}];")
            if age + 1 < end:
                span = f"[{end - self.age - 1}:{j + 1}]"
                logic.append(f"    assign slots{span} = carried{span};")
        return logic, f"slots[{r - 1}:0]", f"slots[{r}]"

    def _reference(self):
        """Scatter physical inputs onto the time axis and check a masked merge."""
        r, high = self.bits, self.erasures
        offsets = [a - self.age for a in self._pin_ages()]
        pins = {j: i for i, j in enumerate(offsets)}

        def scatter(bus):
            parts, stop = [], r + 1
            for j in sorted(pins, reverse=True):
                if stop > j + 1:
                    parts.append(f"{stop - j - 1}'d0")
                parts.append(f"{bus}[{pins[j]}]")
                stop = j
            return "{" + ", ".join(parts) + "}"

        def gather(cell):
            return "{" + ", ".join(cell(j) for j in reversed(offsets)) + "}"

        # Check the full transition without assumptions, including arbitrary
        # data on absent lanes and masks outside the guarantee. At each
        # overwrite point also check recovery if any aligned copy arrived.
        # Untapped slots simply carry the preceding bit by the full check.
        before = gather(lambda j: f"history_q[{j - 1}]" if j else "1'b0")
        after = gather(lambda j: "alarm" if j == r else f"history_d[{j}]")
        due = gather(lambda j: "full" if j == r else "1'b1")
        eligible = gather(lambda j: "1'b1" if j else "1'b0")
        reference = [
            f"    wire [{r}:0] mask = {scatter('present')};",
            f"    wire [{r}:0] data = {scatter('probe')};",
            f"    wire [{r}:0] word = (data & mask) | ({{history_q, 1'b0}} & ~mask);",
            "    // truth[i] is the source at t - age[i]. seen[i] marks receipt of",
            "    // this event at an earlier tap. The earliest has no predecessor.",
            f"    wire [{high}:0] previous = {before};",
            f"    wire [{high}:0] inherited = seen & {eligible};",
            f"    wire [{high}:0] actual = {after};",
            f"    wire [{high}:0] covered = (inherited | present) & {due};",
            "    wire aligned = (((previous ^ truth) & inherited) == 0) &&",
            "                   (((probe ^ truth) & present) == 0);",
            "    wire preserved = ((actual ^ truth) & covered) == 0;",
        ]
        return reference, ["clear || !aligned || preserved"]

    def testbench(self):
        """Check against the source sequence, rotating the sole survivor by event."""
        self.check_binding()
        ages = "\n".join(f"        age[{i}] = {a};" for i, a in enumerate(self._pin_ages()))
        return f"""module ww_replay;
    localparam integer D = {self.delay}, H = {self.prior}, K = {self.age}, LANES = {len(self.pins)};
    localparam integer FILL = D+H, DATA = D-K;
    reg clk = 0, clear, held, ready, hit;
    reg [LANES-1:0] probe, present;
    wire valid, alarm, sticky;
    ww_monitor dut(.*);
    reg samples [0:FILL+DATA+2*LANES+8];
    integer age [0:LANES-1];
    integer t = 0, i, edges = 0;

    task tick(input reset, input integer mode);
        integer j, u;
        begin
            clear = reset;
            samples[t] = mode == 0 || t % 7 == 4 || t % 5 == 2;
            // Each lane must deliver a one and a zero on its own.
            if (mode == 1 && t >= H && t < H+2*LANES)
                samples[t] = (((t-H) % LANES) % 2 == 0) ^ (t >= H+LANES);
            for (j = 0; j < LANES; j = j+1) begin
                u = t - age[j];
                present[j] = u >= 0 && (mode == 0 ||
                    (mode == 1 && (u >= H+2*LANES || u % LANES == j)) ||
                    (mode == 2 && age[j] == K));
                probe[j] = present[j] ? samples[u] :
                           (u < 0 || (t+j) % 2 == 0 ? 1'bx : !samples[u]);
            end
            #1;
            ready = !reset && t >= FILL;
            hit = ready ? samples[t-D] : 0;
            if (valid !== ready || alarm !== hit || (edges && sticky !== held))
                $fatal(1, "Bad erasure outputs at edge %0d", edges);
            held = !reset && (held || hit);
            t = reset ? 0 : t + 1;
            clk = 1; #1; clk = 0;
            if (sticky !== held) $fatal(1, "Bad sticky update at edge %0d", edges);
            edges = edges + 1;
        end
    endtask

    initial begin
{ages}
        tick(1, 0);
        for (i = 0; i < FILL; i = i+1) tick(0, 0);
        tick(1, 0); // cancel the first live alarm
        for (i = 0; i < FILL+2*LANES+8; i = i+1) tick(0, 1);
        tick(1, 1);
        // Permanently lose every lane after the earliest.
        for (i = 0; i <= FILL+DATA; i = i+1) tick(0, 2);
        $display("WIREWITNESS STREAM PASS");
        $finish;
    end
endmodule
"""
