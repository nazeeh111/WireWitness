"""Emit a streaming monitor and test the exported implementation independently."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory

from . import recurrence as arithmetic
from . import validation
from .attachment import check_attachment, source_attachment
from .common import Limit, execute, tool
from .hardware import exposed, instrumented, probe_map
from .spec import require


class Monitor:
    erasures = 0

    def __init__(self, w, chosen, machine, *, async_clear=False, recurrence=None):
        # Pure table quotations have no installation target. Emitting a
        # real attachment still requires the matching project identity.
        self._origin = getattr(w, "origin", None)
        self.recurrence = recurrence
        self.async_clear = async_clear
        self.chosen = chosen
        self.pins = probe_map(w, self)
        self.width = max(1, len(self.pins))
        self.memory = max(1, (len(machine["table"]) - 1).bit_length())
        self.table = machine["table"]
        self.rules = [(i, *r) for i, row in enumerate(self.table) for r in row]

    def taps(self, w):
        return [w.all_taps[k] for k in self.chosen]

    def rtl(self):
        width, memory = self.width, self.memory
        port = "probe" if self.pins else "1'b0"
        code = [
            "// Sample immediately before each rising edge. Assert clear with the DUT reset.",
            "// The observer needs every active clock from reset, including idle clocks.",
            *(
                ["// Active-high asynchronous clear. Observe recovery and removal constraints."]
                if self.async_clear
                else []
            ),
            *(f"// probe[{p['index']}] = {p['net']}" for p in self.pins),
            "module ww_monitor (",
            "    input wire clk, clear,",
            f"    input wire [{width - 1}:0] probe,",
            "    output wire valid, alarm,",
            "    output reg sticky",
            ");",
        ]
        if self.recurrence:
            body = arithmetic.body(
                self.table, len(self.pins), self.recurrence, async_clear=self.async_clear
            )
            return "\n".join([*code, *body, "endmodule", ""])
        code += [
            f"    reg [{memory - 1}:0] ww_memory, next_state;",
            "    reg decision;",
            "    assign valid = !clear;",
            "    assign alarm = valid && decision;",
            "    always @* begin",
            f"        case ({{ww_memory, {port}}})",
        ]
        for state, word, alarm, target in self.rules:
            code.append(
                f"            {memory + width}'d{(state << width) | word}: {{decision, next_state}} = {1 + memory}'d{(alarm << memory) | target};"
            )
        code.extend(
            [
                "            default: {decision, next_state} = 0;",
                "        endcase",
                "    end",
                "    always @(posedge clk or posedge clear) begin"
                if self.async_clear
                else "    always @(posedge clk) begin",
                "        if (clear) begin",
                "            ww_memory <= 0;",
                "            sticky <= 0;",
                "        end else begin",
                "            ww_memory <= next_state;",
                "            if (decision) sticky <= 1;",
                "        end",
                "    end",
                "endmodule",
                "",
            ]
        )
        return "\n".join(code)

    def miter(self):
        """A separate encoding of each output bit, including behavior off the table."""
        width, memory = self.width, self.memory
        code = [
            "module ww_step(",
            "    input wire clk, clear,",
            f"    input wire [{width - 1}:0] probe,",
            "    output wire outputs_ok, state_ok",
            ");",
            f"    wire [{memory - 1}:0] memory, following;",
            f"    reg [{memory - 1}:0] delayed;",
            "    wire valid, alarm, sticky;",
            "    reg latched;",
            "    ww_monitor dut(.clk(clk), .clear(clear), .probe(probe), .valid(valid),",
            "                   .alarm(alarm), .sticky(sticky), .ww_memory(memory));",
        ]
        equations = [[] for _ in range(memory + 1)]
        for i, (state, word, alarm, target) in enumerate(self.rules):
            test = f"memory == {memory}'d{state}"
            if self.pins:
                test += f" && probe == {width}'d{word}"
            code.append(f"    wire match_{i} = {test};")
            if alarm:
                equations[-1].append(f"match_{i}")
            for j in range(memory):
                if target & (1 << j):
                    equations[j].append(f"match_{i}")
        for j, terms in enumerate(equations):
            name = "wire expected" if j == memory else f"assign following[{j}]"
            expr = " || ".join(terms) or "1'b0"
            code.append(f"    {name} = {expr};")
        code.extend(
            [
                "    assign outputs_ok = (valid == !clear) && (alarm == (!clear && expected));",
                "    always @(posedge clk) begin",
                "        delayed <= clear ? 0 : following;",
                "        latched <= !clear && (sticky || expected);",
                "    end",
                "    assign state_ok = clear ? ((memory == 0) && !sticky) : ((memory == delayed) && (sticky == latched));"
                if self.async_clear
                else "    assign state_ok = (memory == delayed) && (sticky == latched);",
                "endmodule",
                "",
            ]
        )
        return "\n".join(code)

    def testbench(self):
        """Drive all defined machine transitions, entering through a reset each time."""
        prefix = {0: []}
        todo = deque(prefix)
        while todo:
            i = todo.popleft()
            for rule in self.table[i]:
                after = rule[2]
                if after not in prefix:
                    prefix[after] = [*prefix[i], rule]
                    todo.append(after)
        require(len(prefix) == len(self.table), "Observer has an unreachable memory state")
        if sum(1 + len(prefix[i]) for i, *_ in self.rules) > 200000:
            raise Limit("Observer simulation needs too many samples")
        code = [
            "module ww_replay;",
            "    reg clk = 0, clear = 0, latched = 0;",
            f"    reg [{self.width - 1}:0] probe = 0;",
            "    wire valid, alarm, sticky;",
            "    ww_monitor dut(.*);",
            "    task reset_step;",
            "        begin",
            "            clear = 1; #1;",
            '            if (valid !== 0 || alarm !== 0) $fatal(1, "Clear outputs");',
            "            clk = 1; #1; clk = 0; latched = 0;",
            '            if (dut.ww_memory !== 0 || sticky !== 0) $fatal(1, "Reset");',
            "        end",
            "    endtask",
            f"    task sample(input [{self.width - 1}:0] word, input expected, input [{self.memory - 1}:0] future);",
            "        begin",
            "            clear = 0; probe = word; #1;",
            '            if (valid !== 1 || alarm !== expected || sticky !== latched) $fatal(1, "Outputs");',
            "            latched = latched || expected;",
            "            clk = 1; #1; clk = 0;",
            '            if (dut.ww_memory !== future || sticky !== latched) $fatal(1, "Update");',
            "        end",
            "    endtask",
            "    initial begin",
        ]
        for i, x, y, z in self.rules:
            code.append("        reset_step;")
            for w, a, d in [*prefix[i], (x, y, z)]:
                code.append(f"        sample({self.width}'d{w}, {a}, {d});")
            if self.async_clear:
                code.extend(
                    [
                        "        clear = 1; #1;",
                        '        if (valid !== 0 || alarm !== 0 || dut.ww_memory !== 0 || sticky !== 0) $fatal(1, "Async assertion");',
                        "        clear = 0; #1;",
                        '        if (valid !== 1 || dut.ww_memory !== 0 || sticky !== 0) $fatal(1, "Async release");',
                    ]
                )
        code.extend(
            [
                '        $display("WIREWITNESS STREAM PASS");',
                "        $finish;",
                "    end",
                "endmodule",
                "",
            ]
        )
        return "\n".join(code)

    def files(self, project):
        project.check_origin(self._origin)
        wrapper = source_attachment(project.circuit, self.pins, masked=bool(self.erasures))
        return {
            "monitor.sv": self.rtl(),
            **({"attached.sv": wrapper} if wrapper is not None else {}),
            "instrumented.sv": instrumented(project.window, self, masked=bool(self.erasures)),
            "step.sv": self.miter(),
            "step.ys": ASYNC_CHECK if self.async_clear else CHECK,
            "replay_tb.sv": self.testbench(),
        }

    def validate(self, project, files, timeout):
        project.check_origin(self._origin)
        result = {}
        c = project.circuit
        with TemporaryDirectory(prefix="ww-step-") as wd:
            job = Path(wd)
            for k, text in files.items():
                (job / k).write_text(text)
            validation.simulate(
                job, "ww_replay", ["monitor.sv", "replay_tb.sv"], "WIREWITNESS STREAM PASS", timeout
            )
            result["simulated_rules"] = len(self.rules)
            taps = exposed(c, self.pins)["modules"]["ww_exposed"]["ports"]["ww_taps"]
            result["dut_preservation"] = validation.check_preservation(
                job, c, "monitor.sv", timeout, taps, masked=bool(self.erasures)
            )
            if "attached.sv" in files:
                result["attachment"] = check_attachment(
                    c,
                    self.pins,
                    project.sources,
                    files["monitor.sv"],
                    files["attached.sv"],
                    masked=bool(self.erasures),
                    timeout=timeout,
                )
            log = execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=job, timeout=timeout)
            count = 3 if self.async_clear else 2
            require(
                log.count("SAT proof finished - no model found: SUCCESS!") == count,
                "Expected every output, update and requested reset check to succeed",
            )
            result["yosys_step_checks"] = count
            if self.async_clear:
                result["simulated_reset_pulses"] = len(self.rules)
        return result


CHECK = """read_verilog -sv -noautowire monitor.sv
proc
expose ww_monitor/ww_memory
read_verilog -sv -noautowire step.sv
prep -top ww_step -flatten
memory_map
opt_clean
check -assert
sat -verify -seq 1 -prove outputs_ok 1
sat -verify -seq 2 -prove-skip 1 -prove state_ok 1
"""

# Yosys SAT operates on the sampled model. Separate simulation pulses
# clear without any intervening clock to check the actual sensitivity list.
ASYNC_CHECK = CHECK.replace("memory_map\n", "memory_map\nasync2sync\n") + (
    "sat -verify -seq 1 -set clear 1 -prove state_ok 1\n"
)
