"""Compile a one-clock pulse resolver into a synchronous circular buffer.

A candidate sampled at t is resolved and written at t+1, read at t+D-1
and observed at t+D. Neither the RAM nor its read register needs reset.
"""

from __future__ import annotations

from .hardware import probe_map
from .spacing_rtl import _predicate
from .spec import require
from .stream_rtl import Monitor


class RingRTL(Monitor):
    """Hardware and independent induction for a certified pulse resolver."""

    async_clear = False
    candidate = confirm = when_zero = ()
    code = None

    def _resolver(self):
        """Encode first samples by equality and decode the next by code."""
        w = self.width
        if self.code is None:
            answer = "pending && confirm"
            if self.when_zero:
                answer = f"pending ? confirm : ({_predicate(self.when_zero, w)})"
            return (
                f"""    wire candidate = {_predicate(self.candidate, w)};
    wire confirm = {_predicate(self.confirm, w)};
    reg pending, warmed;""",
                answer,
            )
        code = self.code
        lines = [f"    wire [{code.bits - 1}:0] candidate;"]
        for j in range(code.bits):
            words = [x for x, c in enumerate(code.send) if c >> j & 1]
            lines.append(f"    assign candidate[{j}] = {_predicate(words, w)};")
        lines.extend([f"    reg [{code.bits - 1}:0] pending;", "    reg warmed;"])
        terms = [
            f"(pending == {code.bits}'d{c} && ({_predicate(words, w)}))"
            for c, words in enumerate(code.accept)
            if words
        ]
        return "\n".join(lines), " || ".join(terms) or "1'b0"

    def _reference(self):
        """Index independent truth masks with the packed code and probe."""
        w = self.width
        if self.code is None:
            starts = sum(1 << x for x in self.candidate)
            confirms = sum(1 << x for x in self.confirm)
            when_zero = sum(1 << x for x in self.when_zero)
            tables = f"""    localparam [{(1 << w) - 1}:0] START = {1 << w}'h{starts:x};
    localparam [{(1 << w) - 1}:0] CONFIRM = {1 << w}'h{confirms:x};
    localparam [{(1 << w) - 1}:0] ZERO = {1 << w}'h{when_zero:x};"""
            return tables, "!clear && START[probe]", "(previous ? CONFIRM[probe] : ZERO[probe])"
        n = 1 << w
        code = self.code
        masks = []
        for i in range(code.bits):
            mask = sum(((c >> i) & 1) << x for x, c in enumerate(code.send))
            masks.append(f"    localparam [{n - 1}:0] START_{i} = {n}'h{mask:x};")
        table = sum(1 << (n * c + y) for c, row in enumerate(code.accept) for y in row)
        total = n << code.bits
        masks.append(f"    localparam [{total - 1}:0] RESOLVE = {total}'h{table:x};")
        start = "{" + ", ".join(f"START_{j}[probe]" for j in reversed(range(code.bits))) + "}"
        return "\n".join(masks), "clear ? 0 : " + start, "RESOLVE[{previous, probe}]"

    def rtl(self):
        d, a = self.delay, self.address_bits
        require(
            3 <= d <= 128
            and 0 <= self.prior <= 128
            and self.fill == d + self.prior
            and a == (self.fill - 1).bit_length(),
            "Invalid pulse ring geometry",
        )
        require(
            1 <= self.width == len(self.pins) <= 8
            and all(
                list(words) == sorted(set(words))
                and all(type(x) is int and 0 <= x < 1 << self.width for x in words)
                for words in (self.candidate, self.when_zero, self.confirm)
            ),
            "Invalid pulse resolver masks",
        )
        legend = "\n".join(f"// probe[{p['index']}] = {p['net']}" for p in self.pins)
        logic, answer = self._resolver()
        return f"""// WireWitness. Sample before every rising edge, including idle clocks.
// A valid alarm at t reports the event at t - {d}.
// Sample clear high first. Wait for {self.fill} active edges before valid.
// The ring is deliberately uninitialized. Warm-up masks old storage.
{legend}
module ww_monitor (
    input wire clk, clear,
    input wire [{self.width - 1}:0] probe,
    output wire valid, alarm,
    output reg sticky
);
{logic}
    reg [{a - 1}:0] cursor;
    // One clock resolves the candidate. Another clocks the RAM output.
    // A nonzero distance below the depth keeps both ports distinct.
    wire [{a - 1}:0] read_slot = cursor - {a}'d{d - 2};
    (* ram_style = "block" *) reg memory [0:{(1 << a) - 1}];
    reg delayed;
    always @(posedge clk) begin
        // Even a clear edge may overwrite an old slot. No pre-clear
        // word is live in the next epoch.
        memory[cursor] <= {answer};
        delayed <= memory[read_slot];
    end
    assign valid = !clear && warmed;
    assign alarm = valid && delayed;
    always @(posedge clk) begin
        pending <= candidate;
        if (clear) begin
            cursor <= 0;
            warmed <= 0;
            sticky <= 0;
        end else begin
            cursor <= cursor + 1'b1;
            if (cursor == {a}'d{self.fill - 1}) warmed <= 1;
            if (alarm) sticky <= 1;
        end
    end
endmodule
"""

    def miter(self):
        """Induct over a literal queue and a universally chosen storage address."""
        d, a, w = self.delay, self.address_bits, self.width
        depth = 1 << a
        slots = "\n".join(f"        .\\memory[{i}] (store[{i}])," for i in range(depth))
        masks, start, resolved = self._reference()
        outputs = "warmed, pending, delayed;"
        state = "previous, expected_sticky, applied;"
        if self.code:
            outputs = f"warmed, delayed;\n    wire [{self.code.bits - 1}:0] pending;"
            state = f"[{self.code.bits - 1}:0] previous;\n    reg expected_sticky, applied;"
        return f"""module ww_step(
    input wire clk, clear,
    input wire [{w - 1}:0] probe,
    input wire [{a - 1}:0] address,
    output wire outputs_ok, state_ok
);
    wire valid, alarm, sticky, {outputs}
    wire [{a - 1}:0] cursor, read_slot;
    wire [{depth - 1}:0] store;
    ww_monitor dut(
{slots}
        .*
    );
    // Independent truth masks and shift register over arbitrary probe words.
{masks}
    localparam integer D = {d}, FILL = {self.fill};
    reg [D-2:0] queue;
    reg [{self.fill.bit_length() - 1}:0] age;
    reg {state}
    reg [{a - 1}:0] chosen;
    wire ready = !clear && age == FILL;
    wire hit = ready && queue[D-2];

    // A slot at distance k holds the event k+1 samples ago. Neither
    // old epochs nor the first post-clear write carry an obligation.
    function automatic live(input [{a - 1}:0] slot);
        reg [{a - 1}:0] k;
        begin
            k = cursor - slot;
            live = k == 0 || k > D-2 || age <= k || store[slot] == queue[k-1];
        end
    endfunction
    wire invariant = age <= FILL && warmed == (age == FILL)
        && (warmed || cursor == age)
        && (age == 0 || pending == previous)
        && (age < D || delayed == queue[D-2])
        && sticky == expected_sticky;

    // Assume the old slot relation at an arbitrary address and at
    // the required read slot. Prove it at that same arbitrary address
    // after the edge. On clear no precondition on state is needed.
    wire [{a - 1}:0] required_slot = cursor - {a}'d{d - 2};
    wire applies = clear || (invariant && live(address) && live(required_slot));
    assign outputs_ok = read_slot != cursor && read_slot == required_slot
        && (!applies || (valid == ready && alarm == hit));
    always @(posedge clk) begin
        chosen <= address;
        applied <= applies;
        previous <= {start};
        queue <= clear ? 0 : {{queue[D-3:0], {resolved}}};
        expected_sticky <= !clear && (expected_sticky || hit);
        if (clear) age <= 0;
        else if (age < FILL) age <= age + 1'b1;
    end
    assign state_ok = !applied || (invariant && live(chosen));
endmodule
"""

    def check_script(self):
        """Expose the actual register and RAM outputs for a two-frame SAT proof."""
        return f"""read_verilog -sv -noautowire monitor.sv
proc
select -assert-none ww_monitor/a:init ww_monitor/t:$meminit*
# Check the two actual port addresses before lowering the RAM.
select -module ww_monitor
select -assert-count 1 t:$memrd
select -assert-count 1 t:$memwr_v2
rename -enumerate -pattern ww_read_% t:$memrd
rename -enumerate -pattern ww_write_% t:$memwr_v2
connect -assert -port ww_read_0 ADDR read_slot
connect -assert -port ww_write_0 ADDR cursor
connect -assert -port ww_write_0 CLK clk
connect -assert -port ww_write_0 EN 1'b1
select -clear
memory_map
opt_clean
select -assert-none ww_monitor/a:init
select -assert-none ww_monitor/t:*latch* ww_monitor/t:*ff* ww_monitor/t:$dff %d %u
select -assert-none ww_monitor/t:$dff ww_monitor/r:CLK_POLARITY=1'1 %d ww_monitor/r:CLK_POLARITY=1 %d
select -assert-none ww_monitor/t:$dff ww_monitor/w:clk %co1:+[$dff,CLK] %d
select -module ww_monitor
select -assert-count {1 << self.address_bits} w:memory*
expose w:memory* w:warmed w:cursor w:read_slot w:pending w:delayed
select -clear
read_verilog -sv -noautowire step.sv
prep -top ww_step -flatten
check -assert
sat -verify -seq 1 -enable_undef -set-def-inputs -set-init-def -prove outputs_ok 1
sat -verify -seq 2 -enable_undef -set-def-inputs -set-init-def -prove-skip 1 -prove state_ok 1
"""

    @property
    def rules(self):
        """Cancel at the deadline, cover every probe word and wrap twice."""
        words = range(1 << self.width)
        quiet = next((w for w in words if w not in self.candidate), 0)
        take = next(iter(self.candidate), 0)
        yes = next(iter(self.confirm), 0)
        if self.code:
            take, yes = next(
                (x, row[0]) for x, c in enumerate(self.code.send) if (row := self.code.accept[c])
            )
        pulse = [quiet] * self.prior + [take, yes] + [quiet] * (self.delay - 2)
        return [
            None,
            None,
            *pulse,
            None,
            *pulse,
            quiet,
            None,
            quiet,
            None,
            *words,
            *reversed(words),
            *([take, yes, quiet] * (1 << self.address_bits)),
            None,
        ]

    def testbench(self):
        """Compare pre-edge outputs and post-edge sticky with raw probe history."""
        samples = []
        epoch = []
        for word in self.rules:
            if word is None:
                epoch.clear()
                samples.append("        tick(1, 'x, 0, 0);")
                continue
            valid = len(epoch) >= self.fill
            hit = False
            if valid and self.code:
                hit = self.code.event(epoch[-self.delay], epoch[1 - self.delay])
            elif valid:
                saved = epoch[-self.delay] in self.candidate
                hit = epoch[1 - self.delay] in (self.confirm if saved else self.when_zero)
            epoch.append(word)
            samples.append(f"        tick(0, {self.width}'d{word}, {int(valid)}, {int(hit)});")
        body = "\n".join(samples)
        return f"""module ww_replay;
    reg clk = 0, clear = 0, seen = 0, latched = 0;
    reg [{self.width - 1}:0] probe;
    wire valid, alarm, sticky;
    ww_monitor dut(.*);
    task tick(input reset, input [{self.width - 1}:0] word, input ready, hit);
        begin
            clear = reset; probe = word; #1;
            if (valid !== ready || alarm !== hit) $fatal(1, "Delayed output");
            if (seen && sticky !== latched) $fatal(1, "Previous sticky");
            if (seen && dut.read_slot === dut.cursor) $fatal(1, "Address alias");
            latched = !reset && (latched || hit);
            clk = 1; #1; clk = 0;
            if (sticky !== latched) $fatal(1, "Sticky update");
            seen = 1;
        end
    endtask
    initial begin
{body}
        $display("WIREWITNESS STREAM PASS");
        $finish;
    end
endmodule
"""

    def files(self, project):
        require(
            self.pins == probe_map(project.window, self)
            and [p["net"] for p in self.pins] == [t.label for t in self.taps(project.window)],
            "Packed monitor pin order changed",
        )
        return {**super().files(project), "step.ys": self.check_script()}

    def validate(self, project, files, timeout):
        result = super().validate(project, files, timeout)
        count = self.rules.count(None)
        result["simulated_reset_edges"] = count
        result["simulated_samples"] = result.pop("simulated_rules") - count
        result["ring_relation"] = "inductive_resolver_queue"
        return result
