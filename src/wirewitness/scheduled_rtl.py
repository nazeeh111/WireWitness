"""Elapsed-phase observer with previous sticky as an explicit table input."""

from __future__ import annotations

from .attachment import unavailable_pins
from .hardware import probe_map
from .spec import require
from .stream_rtl import Monitor


class ScheduledRTL(Monitor):
    """Sparse Mealy rules. A missing row returns zero and selects data code zero."""

    async_clear = False

    def _shape(self):
        """Return phase count, phase bits and data bits. Zero bits omit a field."""
        self.check_binding()
        dimensions = (
            self.states,
            self.delay,
            self.prior,
            self.fill,
            self.transient,
            self.period,
            self.width,
        )
        require(all(type(x) is int for x in dimensions), "Expected integer schedule dimensions")
        n = self.transient + self.period
        require(
            1 <= self.states <= 64
            and self.delay >= 0
            and self.prior >= 0
            and self.delay + self.prior == self.fill <= self.transient < n <= 256
            and self.width == max(1, len(self.pins)),
            "Invalid scheduled monitor dimensions",
        )
        limits = (n, 2, self.states, 1 << len(self.pins), 2, self.states)
        last = None
        for row in self.rules:
            require(
                len(row) == 6
                and all(type(x) is int and 0 <= x < end for x, end in zip(row, limits, strict=True))
                and (last is None or last < row[:4]),
                "Invalid, repeated or unordered scheduled rule",
            )
            last = row[:4]
        return n, (n - 1).bit_length(), (self.states - 1).bit_length()

    def rtl(self):
        n, a, b = self._shape()
        w = len(self.pins)
        lines = [
            "// WireWitness. Sample before every rising edge, including idle clocks.",
            "// First hold clear high across a rising edge. Then sample every clock.",
            f"// Valid begins at active sample {self.fill}, counting from zero.",
            f"// At valid sample t, alarm reports the event at t - {self.delay}.",
            f"// Phases 0 through {n - 1}, then repeat from {self.transient}.",
            "// The key uses sticky before this edge. Bit 0 of row is the decision.",
            *(["// No probes are needed. Tie the unused probe port low."] if not w else []),
            *(f"// probe[{p['index']}] = {p['net']}" for p in self.pins),
            "module ww_monitor (",
            "    input wire clk, clear,",
            f"    input wire [{self.width - 1}:0] probe,",
            "    output wire valid, alarm,",
            "    output reg sticky",
            ");",
        ]
        fields = ["sticky"]
        ready = "!clear"
        if a:
            lines.append(f'    (* fsm_encoding = "none" *) reg [{a - 1}:0] phase;')
            fields.insert(0, "phase")
            ready += f" && phase >= {a}'d{self.fill} && phase <= {a}'d{n - 1}"
        if b:
            lines.append(f'    (* fsm_encoding = "none" *) reg [{b - 1}:0] ww_memory;')
            fields.append("ww_memory")
        if w:
            fields.append("probe")
        rows = []
        for p, s, q, x, hit, after in self.rules:
            if hit or after:
                key = (((p << 1 | s) << b | q) << w) | x
                rows.append(f"            {a + 1 + b + w}'h{key:x}: row = {b + 1}'d{2 * after + hit};")
        if rows:
            lines += [
                f"    reg [{b}:0] row;",
                "    always @* begin",
                f"        case ({{{', '.join(fields)}}})",
                *rows,
                "            default: row = 0;",
                "        endcase",
                "    end",
            ]
        else:
            lines.append(f"    wire [{b}:0] row = 0;")
        lines += [
            f"    assign valid = {ready};",
            "    assign alarm = valid && row[0];",
            "    always @(posedge clk) begin",
            "        if (clear) begin",
            "            sticky <= 0;",
            *(["            phase <= 0;"] if a else []),
            *(["            ww_memory <= 0;"] if b else []),
            "        end else begin",
            "            sticky <= sticky || alarm;",
        ]
        if a:
            lines += [
                f"            if (phase < {a}'d{n - 1}) phase <= phase + 1'b1;",
                f"            else if (phase == {a}'d{n - 1}) phase <= {a}'d{self.transient};",
                "            else phase <= 0;",
            ]
        if b:
            lines.append(f"            ww_memory <= row[{b}:1];")
        return "\n".join([*lines, "        end", "    end", "endmodule", ""])

    def miter(self):
        """Compare individual fields and OR matching rows per output bit.

        The step script cuts the actual flops. Q inputs range over every
        bit pattern, including spare codes, phases and prior sticky values.
        Compare the selected row even when clear or warm-up masks its answer.
        """
        n, a, b = self._shape()
        buses = [r for r in (("phase", a, "advance"), ("ww_memory", b, "following")) if r[1]]
        lines = [
            "module ww_step(",
            "    input wire clk, clear, sticky_q,",
            f"    input wire [{self.width - 1}:0] probe,",
            *(f"    input wire [{bits - 1}:0] {name}_q," for name, bits, _ in buses),
            "    output wire outputs_ok, state_ok",
            ");",
            "    wire sticky_d, valid, alarm, sticky;",
            f"    wire [{b}:0] row;",
            *(f"    wire [{bits - 1}:0] {name}_d, {expected};" for name, bits, expected in buses),
            "    ww_monitor dut(.clk(clk), .clear(clear), .probe(probe),",
            "                   .valid(valid), .alarm(alarm), .sticky(sticky),",
            *(f"                   .{name}_q({name}_q), .{name}_d({name}_d)," for name, _, _ in buses),
            "                   .sticky_q(sticky_q), .sticky_d(sticky_d), .row(row));",
        ]
        checks = ["sticky_d == (!clear && (sticky_q || hit))"]
        if a:
            # Independent truth tables for the whole phase space. Spare
            # positions have valid low and restart the prefix at zero.
            size = 1 << a
            warm = sum(1 << j for j in range(self.fill, n))
            lines += [
                f"    localparam [{size - 1}:0] WARM = {size}'h{warm:x};",
                "    wire ready = !clear && WARM[phase_q];",
            ]
            targets = [*range(1, n), self.transient]
            for i in range(a):
                mask = sum(1 << j for j, t in enumerate(targets) if t >> i & 1)
                lines += [
                    f"    localparam [{size - 1}:0] NEXT_{i} = {size}'h{mask:x};",
                    f"    assign advance[{i}] = NEXT_{i}[phase_q];",
                ]
            checks.append(f"phase_d == (clear ? {a}'d0 : advance)")
        else:
            lines.append("    wire ready = !clear;")

        count = len(self.rules)
        if count:
            lines.append(f"    wire [{count - 1}:0] matched;")
        for i, (p, s, q, x, _, _) in enumerate(self.rules):
            test = f"sticky_q == 1'b{s}"
            if a:
                test += f" && phase_q == {a}'d{p}"
            if b:
                test += f" && ww_memory_q == {b}'d{q}"
            if self.pins:
                test += f" && probe == {self.width}'h{x:x}"
            lines.append(f"    assign matched[{i}] = {test};")

        def lookup(column, bit):
            mask = sum(1 << i for i, r in enumerate(self.rules) if r[column] >> bit & 1)
            return f"|(matched & {count}'h{mask:x})" if mask else "1'b0"

        lines += [f"    wire answer = {lookup(4, 0)};", "    wire hit = ready && answer;"]
        if b:
            checks.append(f"row[{b}:1] == following")
            checks.append(f"ww_memory_d == (clear ? {b}'d0 : following)")
            for i in range(b):
                lines.append(f"    assign following[{i}] = {lookup(5, i)};")
        lines += [
            "    assign outputs_ok = (row[0] == answer) && (valid == ready)",
            "                      && (alarm == hit) && (sticky == sticky_q);",
            "    assign state_ok = " + " && ".join(f"({x})" for x in checks) + ";",
            "endmodule",
            "",
        ]
        return "\n".join(lines)

    def check_script(self):
        """Verify clock, state and widths before taking the combinational cut."""
        _, a, b = self._shape()
        fields = {"sticky": 1, "phase": a, "ww_memory": b}
        widths = "\n".join(
            f"select -assert-count 1 ww_monitor/i:{name}_q ww_monitor/s:{width} %i"
            for name, width in fields.items()
            if width
        )
        return f"""read_verilog -sv -noautowire monitor.sv
proc -norom
select -assert-count 3 ww_monitor/i:*
select -assert-count 3 ww_monitor/o:*
select -assert-count 2 ww_monitor/i:clk ww_monitor/i:clear %u ww_monitor/s:1 %i
select -assert-count 3 ww_monitor/o:* ww_monitor/s:1 %i
select -assert-none ww_monitor/a:init ww_monitor/t:*latch* ww_monitor/t:$mem*
select -assert-count {sum(bool(v) for v in fields.values())} ww_monitor/t:$dff
select -assert-none ww_monitor/t:*ff* ww_monitor/t:$dff %d
select -assert-none ww_monitor/t:$dff ww_monitor/r:CLK_POLARITY=1'1 %d ww_monitor/r:CLK_POLARITY=1 %d
select -assert-none ww_monitor/t:$dff ww_monitor/w:clk %co1:+[$dff,CLK] %d
select -assert-count 1 ww_monitor/w:row ww_monitor/s:{b + 1} %i
expose ww_monitor/row
expose -evert-dff -sep _ ww_monitor/t:$dff
{widths}
select -assert-count 1 ww_monitor/i:probe ww_monitor/s:{self.width} %i
opt_clean
read_verilog -sv -noautowire step.sv
prep -top ww_step -flatten
select -assert-none t:*ff* t:*latch* t:$mem*
check -assert
sat -verify -enable_undef -set-def-inputs -prove outputs_ok 1
sat -verify -enable_undef -set-def-inputs -prove state_ok 1
"""

    def testbench(self):
        """Check two reset-rooted traces and preload every declared row once."""
        n, a, b = self._shape()
        options = {}
        vectors = []
        for p, s, q, x, hit, z in self.rules:
            # Prefer a firing row if possible so that the next sample
            # exercises feedback. Pokes below also cover disconnected rows.
            key = p, s, q
            options[key] = max(options.get(key, (0, 0, 0)), (hit, z, x))
            vectors.append(f"        inject({p}, {s}, {q}, {self.width}'h{x:x}, {hit}, {z});")
        traces = []
        for phases in (range(self.fill), [*range(n), *range(self.transient, n)]):
            traces.append("        tick(1, 0, 0, 0);")
            s = q = 0
            for p in phases:
                hit, q, x = options.get((p, s, q), (0, 0, 0))
                if not self.pins:
                    x = 1  # The unused dummy pin must not influence any update.
                traces.append(f"        tick(0, {self.width}'h{x:x}, {hit}, {q});")
                if p >= self.fill:
                    s |= hit
        verify = ["sticky !== held"]
        preload = ["dut.sticky = held;"]
        if a:
            verify.append("dut.phase !== age")
            preload.append("dut.phase = p;")
        if b:
            verify.append("dut.ww_memory !== (reset ? 0 : dest)")
            preload.append("dut.ww_memory = q;")
        body = "\n".join([*traces, "        tick(1, 0, 0, 0);", *vectors])
        return f"""module ww_replay;
    reg clk = 0, clear, held, ready, hit, sampled = 0;
    integer age;
    reg [{self.width - 1}:0] probe;
    wire valid, alarm, sticky;
    ww_monitor dut(.*);

    task tick(input reset, input [{self.width - 1}:0] x, input answer, input integer dest);
        begin
            clear = reset; probe = x; #1;
            ready = !reset && age >= {self.fill} && age < {n};
            hit = ready && answer;
            if (valid !== ready || alarm !== hit || (sampled && sticky !== held))
                $fatal(1, "Bad scheduled outputs at phase %0d, probe %h", age, x);
            held = !reset && (held || hit);
            if (reset || age >= {n}) age = 0;
            else if (age + 1 == {n}) age = {self.transient};
            else age = age + 1;
            clk = 1; #1; clk = 0; sampled = 1;
            if ({" || ".join(verify)}) $fatal(1, "Bad scheduled update for probe %h", x);
        end
    endtask

    task inject(input integer p, input s, input integer q, input [{self.width - 1}:0] x,
                input answer, input integer dest);
        begin
            age = p; held = s;
            {" ".join(preload)}
            tick(0, x, answer, dest);
        end
    endtask

    initial begin
{body}
        $display("WIREWITNESS STREAM PASS");
        $finish;
    end
endmodule
"""

    def _installation(self, project):
        self.check_binding()
        project.check_origin(self._origin)
        require(
            self.pins == probe_map(project.window, self)
            and [p["net"] for p in self.pins] == [t.label for t in self.taps(project.window)],
            "Scheduled monitor pin order changed",
        )

    def files(self, project):
        self._installation(project)
        return {**super().files(project), "step.ys": self.check_script()}

    def validate(self, project, files, timeout):
        self._installation(project)
        names = {"monitor.sv", "instrumented.sv", "replay_tb.sv", "step.sv", "step.ys"}
        if not unavailable_pins(project.circuit, self.pins):
            names.add("attached.sv")
        require(
            files.keys() == names
            and files.get("step.ys") == self.check_script()
            and files.get("step.sv") == self.miter()
            and files.get("replay_tb.sv") == self.testbench(),
            "Scheduled reference checks changed",
        )
        result = super().validate(project, files, timeout)
        # Each injected row adds one active sample beyond the two traces.
        result["simulated_samples"] = self.fill + self.transient + 2 * self.period + len(self.rules)
        result["simulated_reset_edges"] = 3
        result["schedule_relation"] = "all_binary_transitions"
        return result
