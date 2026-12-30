"""Replay sampled, zero-age conformance tests on generated hardware."""

from .hardware import shape
from .rtl import port_labels
from .spec import require
from .trial_readings import cube


def _bits(value, width):
    require(isinstance(value, int) and 0 <= value < 1 << width, "Trial word outside its bus")
    width = max(1, width)
    return f"{width}'b{value:0{width}b}"


def _ports(project, inputs):
    spec = project.spec
    ports = {k: p for k, p in project.circuit.ports.items() if p["direction"] == "input"}
    slots = {key: i for i, key in enumerate(inputs)}
    used = set()
    drive = []
    for name, port in ports.items():
        if name in (spec.clock, spec.reset):
            continue
        # Pack full ports in Verilog significance order, including ascending vectors.
        labels = ["in:0:" + s for s in reversed(port_labels(name, port))]
        used.update(k for k in labels if k in slots)
        bits = [f"ww_drive[{slots[k]}]" if k in slots else "1'b0" for k in labels]
        rhs = "{" + ", ".join(bits) + "}" if any(k in slots for k in labels) else "'0"
        drive.append(f"            {name} = {rhs};")
    require(len(used) == len(inputs), "Unknown or repeated trial input")
    outputs = ("ww_valid", "ww_alarm", "ww_sticky")
    connections = ", ".join(f".{k}({k})" for k in (*ports, *outputs))
    return ports, drive, connections


def testbench(project, inputs, pins, steps, *, waves=False):
    """Only selected pre-edge alarm and settled sticky readings judge the trial.

    With WW_REFERENCE, audit the entire drive including unselected readings.
    A reset edge has no predicted probe word. Its prior state may be unknown.
    """
    spec = project.spec
    require(spec.reset and not spec.last, "A trial needs sampled reset and a zero-age detector")
    require(steps and steps[0] is None, "A trial starts with a reset edge")
    ports, drive, connections = _ports(project, inputs)
    clk = spec.clock
    trace = []
    samples = []
    verdict = "TRIAL PASS"
    if waves:
        verdict = "EXPERIMENT MATCH"
        trace = [
            "    integer ww_sample_number;",
            f"    wire [{max(1, len(pins)) - 1}:0] ww_probe_word = ww_unit.ww_taps;",
            "    reg ww_sample_alarm, ww_sample_sticky;",
            "    reg ww_expected_alarm, ww_expected_sticky;",
            '    initial if ($test$plusargs("waves")) begin',
            '        $dumpfile("trial.vcd");',
            "        $dumpvars(1, ww_trial);",
            "    end",
        ]
        samples = [
            "            ww_sample_number = ww_edge;",
            "            ww_sample_alarm = ww_raw; ww_sample_sticky = ww_read;",
            "            ww_expected_alarm = ww_hit; ww_expected_sticky = ww_hold;",
        ]
    code = [
        "`timescale 1ns/1ps",
        "module ww_trial;",
        *trace,
        *(f"    reg {shape(p)}{k};" for k, p in ports.items()),
        "    wire ww_valid, ww_alarm, ww_sticky;",
        f"    ww_instrumented ww_unit({connections});",
        "`ifdef WW_REFERENCE",
        "    localparam ww_all = 1'b1;",
        "`else",
        "    localparam ww_all = 1'b0;",
        "`endif",
        "    task ww_tick;",
        "        input integer ww_edge;",
        "        input ww_reset;",
        f"        input [{max(1, len(inputs)) - 1}:0] ww_drive;",
        f"        input [{max(1, len(pins)) - 1}:0] ww_word;",
        "        input ww_hit, ww_hold, ww_raw, ww_read;",
        "        begin",
        f"            {spec.reset} = {'' if spec.active else '!'}ww_reset;",
        *drive,
        *samples,
        "            #4;",
        "`ifdef WW_REFERENCE",
        "            if (!ww_reset && ww_unit.ww_taps !== ww_word)",
        '                $fatal(1, "WIREWITNESS TRIAL MISMATCH edge=%0d pin=probe expected=%b got=%b", ww_edge, ww_word, ww_unit.ww_taps);',
        "            if (ww_valid !== !ww_reset)",
        '                $fatal(1, "WIREWITNESS TRIAL MISMATCH edge=%0d pin=valid expected=%b got=%b", ww_edge, !ww_reset, ww_valid);',
        "`endif",
        "            if ((ww_all || ww_raw) && ww_alarm !== ww_hit)",
        '                $fatal(1, "WIREWITNESS TRIAL MISMATCH edge=%0d pin=alarm expected=%b got=%b", ww_edge, ww_hit, ww_alarm);',
        f"            #1 {clk} = 1; #1;",
        "            if ((ww_all || ww_read) && ww_sticky !== ww_hold)",
        '                $fatal(1, "WIREWITNESS TRIAL MISMATCH edge=%0d pin=sticky expected=%b got=%b", ww_edge, ww_hold, ww_sticky);',
        f"            #4 {clk} = 0;",
        "        end",
        "    endtask",
        "    initial begin",
        f"        {clk} = 0;",
        "        // edge, reset, drive, probes, alarm, sticky, read alarm, read sticky",
    ]
    reads = 0
    for edge, step in enumerate(steps, 1):
        reset = step is None
        data = 0 if reset else step["drive"]
        word = 0 if reset else step["word"]
        flags = [0] * 4 if reset else [step[k] for k in ("alarm", "sticky", "raw", "read")]
        reads += sum(flags[2:])
        args = [_bits(reset, 1), _bits(data, len(inputs)), _bits(word, len(pins))]
        code.append(f"        ww_tick({edge}, {', '.join(args + [_bits(x, 1) for x in flags])});")
    code += [
        f'        $display("WIREWITNESS {verdict} steps={len(steps)} reads={reads}");',
        "        $finish;",
        "    end",
        "endmodule",
        "",
    ]
    return "\n".join(code)


def readback(project, inputs, pins, steps, identity):
    """Observe a new trial without treating the reference as an answer key."""
    spec = project.spec
    ports, drive, connections = _ports(project, inputs)
    clk = spec.clock
    width = max(1, len(pins))
    code = [
        "`timescale 1ns/1ps",
        "module ww_readback;",
        *(f"    reg {shape(p)}{k};" for k, p in ports.items()),
        "    wire ww_valid, ww_alarm, ww_sticky;",
        f"    ww_instrumented ww_unit({connections});",
        "    task ww_read;",
        "        input integer ww_edge;",
        "        input ww_reset;",
        f"        input [{max(1, len(inputs)) - 1}:0] ww_drive;",
        f"        input [{width - 1}:0] ww_word;",
        "        input ww_raw, ww_sample;",
        "        begin",
        f"            {spec.reset} = {'' if spec.active else '!'}ww_reset;",
        *drive,
        "            #4;",
        "            if (ww_valid !== !ww_reset)",
        '                $fatal(1, "Invalid readback phase at edge %0d", ww_edge);',
        "            if (!ww_reset && ww_unit.ww_taps !== ww_word)",
        '                $fatal(1, "Unexpected pin word at edge %0d", ww_edge);',
        "            if (ww_raw) begin",
        "                if (ww_alarm !== 0 && ww_alarm !== 1)",
        '                    $fatal(1, "Unknown alarm at edge %0d", ww_edge);',
        '                $display("WW_READ %0d alarm %b %b", ww_edge, ww_word, ww_alarm);',
        "            end",
        f"            #1 {clk} = 1; #1;",
        "            if (ww_reset && ww_sticky !== 0)",
        '                $fatal(1, "Sticky reset failed at edge %0d", ww_edge);',
        "            if (ww_sample) begin",
        "                if (ww_sticky !== 0 && ww_sticky !== 1)",
        '                    $fatal(1, "Unknown sticky at edge %0d", ww_edge);',
        '                $display("WW_READ %0d sticky %b %b", ww_edge, ww_word, ww_sticky);',
        "            end",
        f"            #4 {clk} = 0;",
        "        end",
        "    endtask",
        "    initial begin",
        f"        {clk} = 0;",
        f'        $display("WW_BEGIN {identity}");',
        "        // edge, reset, drive, pin word, read alarm, read sticky",
    ]
    for edge, step in enumerate(steps, 1):
        row = step or {"drive": 0, "word": 0, "raw": False, "read": False}
        args = [
            _bits(step is None, 1),
            _bits(row["drive"], len(inputs)),
            _bits(row["word"], len(pins)),
            _bits(row["raw"], 1),
            _bits(row["read"], 1),
        ]
        code.append(f"        ww_read({edge}, {', '.join(args)});")
    code += [
        f'        $display("WW_END {identity}");',
        "        $finish(0);",
        "    end",
        "endmodule",
        "",
    ]
    return "\n".join(code)


def fault_monitor(width, disagreement_words, positive_words, family="boolean"):
    """Toggle the alarm exactly on the specified words. Retain clear and sticky."""
    positives = set(positive_words) ^ set(disagreement_words)
    if positives and (family == "cube" or width == 0):
        fixed, value = cube(width, positives)
        terms = [
            ("" if value >> i & 1 else "!") + f"probe[{i}]" for i in range(width) if fixed >> i & 1
        ]
        logic = " && ".join(terms) or "1'b1"
    else:
        terms = [f"probe == {_bits(w, width)}" for w in sorted(positives)]
        logic = " || ".join(terms) or "1'b0"
    return f"""module ww_monitor (
    input wire clk, clear,
    input wire [{max(1, width) - 1}:0] probe,
    output wire valid, alarm,
    output reg sticky
);
    assign valid = !clear;
    assign alarm = valid && ({logic});
    always @(posedge clk) begin
        if (clear) sticky <= 1'b0;
        else if (alarm) sticky <= 1'b1;
    end
endmodule
"""
