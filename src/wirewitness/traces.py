"""Concrete executions for the studio, VCD and executable Verilog replays."""

from __future__ import annotations

from itertools import chain

from .common import Error
from .hardware import probe_map, property_sv, shape
from .logic import bit
from .rtl import Circuit, port_labels


def signed_word(bits, values):
    return "".join("1" if bit(values, x) else "0" for x in reversed(bits))


def operands(w):
    """Record exactly which source samples the temporal event reads."""
    names = {}

    def name(key, age):
        return names.setdefault((key, w.spec.history - age), f"ww_arg_{len(names)}")

    expr = property_sv(w.expr, name, 0)
    return names, expr


def varying_context(w, c, channels, base, assignment, trace):
    """Find incidental display bits that change with the initial memory.

    Allow variation only outside the event, assumptions and all probe rows.
    Flip the affected initial bits, keeping reset, every stimulus and all
    other state fixed. Require agreement at every required source sample.
    """
    alternative = dict(assignment)
    initialized = {
        wire
        for net in c.module["netnames"].values()
        if "init" in net.get("attributes", {})
        for wire in net["bits"]
    }
    for q in c.writes.keys() - initialized:
        name = f"q:{q}"
        if name in alternative:
            alternative[name] = not alternative[name]
    other = c.graph.evaluate(alternative)
    used, _ = operands(w)
    constraints = {k for expr in w.constraints for k in expr.names()}
    changes = []
    for name, frames in base.items():
        for t, refs in enumerate(frames):
            value = signed_word(refs, other)
            if value == trace[name][t]:
                continue
            if channels[name]["kind"] != "context" or (name, t) in used or name in constraints:
                return []
            changes.append({"signal": name, "cycle": t, "other": value})
    return changes


def runs(w, record, extra=(), *, post=None, compare_source=False):
    """Complete unconstrained state and input bits with 0 only for display.

    Use a separate graph, so expanding an unobserved signal cannot change
    the claim, its primary input order or the code of an earlier proof.
    """
    s = w.spec
    writes = getattr(w.circuit, "writes", None)
    c = Circuit(w.circuit.design, s, masked_writes=writes is not None)
    channels = {}

    def add(name, role):
        if name in channels:
            return
        bits = c.wires(name)
        channels[name] = {"kind": role, "name": name, "width": len(bits)}

    for k in extra or s.observed:
        add(k, "observed")
    for group in s.candidates:
        for k in group.signals:
            add(k, "candidate")
    for expr in (w.expr, *w.constraints):
        for k in expr.names():
            add(k, "context")
    for k, p in c.ports.items():
        if p["direction"] == "input" and k not in (s.clock, s.reset):
            add(k, "input")
    times = range(s.last + 1)
    base = {k: [tuple(c.read(i, t) for i in c.wires(k)) for t in times] for k in channels}
    # Pin labels can name single bits of a displayed bus.
    probes = {t.label: [c.read(t.wire, j) for j in times] for t in w.all_taps}
    events = []
    for t in times:
        try:
            events.append(w.expr.predicate(c, t))
        except Error as error:
            if "earlier cycle" not in str(error):
                raise
            events.append(None)

    def evaluate(model):
        assignment = {k: model.get(k, False) for k in c.graph.names.values()}
        values = c.graph.evaluate(assignment)
        trace = {k: [signed_word(refs, values) for refs in frames] for k, frames in base.items()}
        tap = {k: ["1" if bit(values, x) else "0" for x in refs] for k, refs in probes.items()}
        pulse = ["x" if x is None else ("1" if bit(values, x) else "0") for x in events]

        def at(pins, t):
            before = {}
            for name, p in c.ports.items():
                if p["direction"] != "input" or name in (s.clock, s.reset):
                    continue
                before[name] = "".join(
                    "1" if pins.get(f"in:{t}:" + c.inputs[x], False) else "0"
                    for x in reversed(p["bits"])
                )
            return before

        run = {
            "signals": trace,
            "taps": tap,
            "event": pulse,
            "reset_inputs": at(model, -1) if s.start == "reset" else {},
        }
        if compare_source and writes:
            run["varying_context"] = varying_context(w, c, channels, base, assignment, trace)
        if post:
            run["post"] = post.waveform(model, trace)
        if w.domain:
            path = w.domain.path(model)
            run["state_path"] = path
            run["reset_inputs"] = at(w.domain.rows[path[0]]["model"], -1)
            run["prefix"] = [at(w.domain.rows[k]["model"], 0) for k in path[1:]]
        return run

    samples = {k: evaluate(v) for k, v in record["samples"].items()}
    pairs = [
        {
            "bad": evaluate(p["bad"]),
            "clear": evaluate(p["clear"]),
            "different": p["different"],
            "tested": p["tested"],
        }
        for p in record["pairs"]
    ]
    if c.writes:
        from .writes import bind

        bind(w.circuit, c, display=True)
    return {"signals": list(channels.values()), "pairs": pairs, "samples": samples}


def executions(traces):
    for i, pair in enumerate(traces["pairs"], 1):
        for side in ("bad", "clear"):
            yield f"pair_{i}_{side}", side == "bad", pair[side]
    for side, sample in sorted(traces["samples"].items()):
        yield f"sample_{side}", side == "bad", sample


def vcd(w, traces, *, legacy=False):
    """Emit each execution in its own scope on a shared sample clock."""
    code = [
        "$timescale 1 ns $end",
        "$scope module WireWitness $end",
        "$var wire 1 c clk $end",
        "$var wire 1 t target $end",
        "$var wire 1 d decision $end",
    ]
    # The VCD bus already names its bits. Declaring a second VCD identifier
    # for one of them would make that bit ambiguous during diagnosis.
    covered = set()
    if not legacy:
        names = {row["name"] for row in traces["signals"]}
        bases = {name.rpartition("[")[0] for name in names if name.endswith("]")}
        for name in names & bases:
            net = w.circuit.module["netnames"][name]
            labels = port_labels(name, net)
            covered.update([name + "[0]"] if labels == [name] else labels)
    signals = []
    post = {}
    for title, _, run in executions(traces):
        code.append(f"$scope module {title} $end")
        event = "ww_event"
        while event in run["signals"] or (not legacy and event + "[0]" in run["signals"]):
            event += "_"
        for name, values in chain([(event, run["event"])], run["signals"].items()):
            if name in covered:
                continue
            key = f"n{len(signals)}"
            meta = None if name == event else w.circuit.module["netnames"].get(name)
            span = ""
            if (
                meta
                and (meta.get("upto") or meta.get("offset"))
                and len(meta["bits"]) == len(values[0])
            ):
                span = " " + shape(meta).strip()
            code.append(f"$var wire {len(values[0])} {key} \\{name}{span} $end")
            signals.append((key, values))
            if name != event:
                for row in run.get("post", ()):
                    post.setdefault(row["cycle"], []).append((key, row["signals"][name]))
        code.append("$upscope $end")
    code += ["$upscope $end", "$enddefinitions $end"]
    for t in range(w.spec.last + 1):
        code.extend([f"#{t * 10}", "0c", f"{int(t == w.spec.history)}t", f"{int(t == w.spec.last)}d"])
        for name, seq in signals:
            code.append(f"{seq[t]}{name}" if len(seq[t]) == 1 else f"b{seq[t]} {name}")
        code.extend([f"#{t * 10 + 5}", "1c"])
        for name, word in post.get(t, ()):
            code.append(f"{word}{name}" if len(word) == 1 else f"b{word} {name}")
    code.extend([f"#{(w.spec.last + 1) * 10}", "0c", "0t", "0d", ""])
    return "\n".join(code)


def literal(word):
    return f"{len(word)}'b{word}"


def monitor_tb(w, d, traces):
    pins = probe_map(w, d)
    code = [
        "`timescale 1ns/1ps",
        "module ww_replay;",
        "    reg clk, clear;",
        f"    reg [{max(1, len(pins)) - 1}:0] probe;",
        "    wire valid, alarm, sticky;",
        "    ww_monitor observer(clk, clear, probe, valid, alarm, sticky);",
        "    initial begin",
        "        clk = 0; clear = 1; probe = 0;",
    ]
    for name, bad, run in executions(traces):
        code += [f"        // {name}", "        clear = 1; #5 clk = 1; #5 clk = 0; clear = 0;"]
        for t in range(w.spec.last + 1):
            value = "".join(run["taps"][p["net"]][t] for p in reversed(pins)) or "0"
            live = t == w.spec.last
            code += [
                f"        probe = {literal(value)}; #4;",
                f"        if (valid !== 1'b{int(live)} || alarm !== 1'b{int(live and bad)})",
                f'            $fatal(1, "{name} sample {t}");',
                "        #1 clk = 1; #5 clk = 0;",
            ]
        code.append(f'        if (sticky !== 1\'b{int(bad)}) $fatal(1, "sticky {name}");')
    code += [
        '        $display("WIREWITNESS MONITOR PASS");',
        "        $finish;",
        "    end",
        "endmodule",
        "",
    ]
    return "\n".join(code)


def source_tb(w, traces, integration=False):
    """For a reset experiment, drive the original RTL and compare named nets."""
    s = w.spec
    if s.start != "reset" and not (w.domain and w.domain.reset_independent):
        # Four-state simulation cannot generally realize arbitrary pre-reset bits.
        return None
    code = ["`timescale 1ns/1ps", "module ww_source_replay;"]
    inputs = [(name, p) for name, p in w.circuit.ports.items() if p["direction"] == "input"]
    for name, p in inputs:
        code.append(f"    reg {shape(p)}{name};")
    params = ", ".join(f".{name}({v})" for name, v in sorted(s.parameters.items()))
    param = f" #({params})" if params else ""
    ports = ", ".join(f".{name}({name})" for name, p in inputs)
    code.append(f"    {s.top}{param} ww_orig({ports});")
    compare = []
    if integration:
        code.append("    wire ww_valid, ww_alarm, ww_sticky;")
        conns = [ports, ".ww_valid(ww_valid)", ".ww_alarm(ww_alarm)", ".ww_sticky(ww_sticky)"]
        for name, p in w.circuit.ports.items():
            if p["direction"] != "output":
                continue
            code.append(f"    wire {shape(p)}ww_result_{name};")
            conns.append(f".{name}(ww_result_{name})")
            compare.append(
                f'        if (ww_orig.{name} !== ww_result_{name}) $fatal(1, "Wrapper changed {name}");'
            )
        code.append("    ww_instrumented ww_copy(" + ", ".join(conns) + ");")
    args, event = operands(w) if getattr(w.circuit, "writes", None) else ({}, None)
    for (key, _), var in args.items():
        code.append(f"    reg [{len(w.circuit.wires(key)) - 1}:0] {var};")
    code += ["    initial begin", f"        {s.clock} = 0;"]
    tick = f"        #5 {s.clock} = 1; #5 {s.clock} = 0;"
    for name, bad, run in executions(traces):
        code += [f"        // {name}", f"        {s.reset} = 1'b{s.active};"]
        variation = {(x["signal"], x["cycle"]): x["other"] for x in run.get("varying_context", [])}
        for key, value in run["reset_inputs"].items():
            code.append(f"        {key} = {literal(value)};")
        code += [tick, f"        {s.reset} = 1'b{1 - s.active};"]
        for earlier in run.get("prefix", ()):
            for key, value in earlier.items():
                code.append(f"        {key} = {literal(value)};")
            code.append(tick)
        for t in range(s.last + 1):
            for key in run["reset_inputs"]:
                code.append(f"        {key} = {literal(run['signals'][key][t])};")
            code.append("        #4;")
            for key, seq in run["signals"].items():
                if key in run["reset_inputs"]:
                    if (key, t) in args:
                        code.append(f"        {args[key, t]} = {key};")
                    continue
                original = key
                if key.endswith("[0]") and len(w.circuit.names.get(key[:-3], ())) == 1:
                    original = key[:-3]
                if (key, t) in args:
                    code.append(f"        {args[key, t]} = ww_orig.{original};")
                actual = f"ww_orig.{original}"
                expected = literal(seq[t])
                if (key, t) in variation:
                    other = variation[key, t]
                    mask = literal(
                        "".join(str(int(a == b)) for a, b in zip(seq[t], other, strict=True))
                    )
                    code.append(
                        f"        // Unused context varies with initial memory. Compare mask {mask}."
                    )
                    actual, expected = f"({actual} & {mask})", f"({expected} & {mask})"
                code += [
                    f"        if ({actual} !== {expected})",
                    f'            $fatal(1, "{name} sample {t} net {key}");',
                ]
            if event is not None and t == s.history:
                code.append(
                    f"""        if (({event}) !== 1'b{int(bad)}) $fatal(1, "Source event {name}");"""
                )
            if integration:
                code += compare
            if integration and (not w.domain or t == s.last):
                live = t == s.last
                code += [
                    f"        if (ww_valid !== 1'b{int(live)} || ww_alarm !== 1'b{int(live and bad)})",
                    f'            $fatal(1, "Integrated alarm {name} sample {t}");',
                ]
            code.append(f"        #1 {s.clock} = 1; #5 {s.clock} = 0;")
        if integration and not w.domain:
            code.append(
                f'        if (ww_sticky !== 1\'b{int(bad)}) $fatal(1, "Integrated sticky {name}");'
            )
    code += [
        '        $display("WIREWITNESS SOURCE PASS");',
        "        $finish;",
        "    end",
        "endmodule",
        "",
    ]
    return "\n".join(code)
