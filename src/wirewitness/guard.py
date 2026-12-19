"""Export a maximally informative partial observer under fixed probes."""

from __future__ import annotations

import itertools
import random

from . import images, proof
from .common import Budget, canonical, parse_json
from .engine import read_files, write_files
from .hardware import hardware_miter, instrumented, monitor, probe_map
from .logic import bit
from .spec import require
from .traces import executions, literal, runs, source_tb, vcd
from .validation import check_eda, ice40


def replay_tb(w, d, traces):
    pins = probe_map(w, d)
    width = max(len(pins), 1)
    size = w.spec.last + 1
    code = [
        "`timescale 1ns/1ps",
        "module ww_replay;",
        "    reg clk, clear;",
        f"    reg [{width - 1}:0] probe;",
        "    wire valid, possible, certain, ambiguous, inconsistent;",
        "    ww_guard dut(clk, clear, probe, valid, possible, certain, ambiguous, inconsistent);",
        "    initial begin",
        "        clk = 0; clear = 1; probe = 0;",
    ]
    words = []
    for _, _, run in executions(traces):
        words.append("".join(run["taps"][p["net"]][t] for t in range(size) for p in reversed(pins)))
    # Check infeasible histories and witness histories alike. For short
    # shift chains enumerate every input pattern. Otherwise use a fixed seed.
    rng = random.Random(0x5757)
    n = len(pins) * size
    if n <= 7:
        words.extend("".join(x) for x in itertools.product("01", repeat=n))
    else:
        words.extend(
            format(rng.getrandbits(n), f"0{n}b") for _ in range(min(48, max(2, 2048 // size)))
        )
    for j, word in enumerate(dict.fromkeys(words)):
        code += ["        clear = 1; #5 clk = 1; #5 clk = 0; clear = 0;"]
        values = {}
        for t in range(size):
            segment = word[t * width : t * width + width] or "0"
            for p in pins:
                values[p["net"] + "@" + str(size - 1 - t)] = segment[-1 - p["index"]] == "1"
            flags = "00000"
            if t == size - 1:
                y = d.graph.evaluate(values)
                bad, clear = bit(y, d.bad), bit(y, d.clear)
                flags = "1" + "".join(
                    str(int(f)) for f in (bad, bad and not clear, bad and clear, not (bad or clear))
                )
            code += [
                f"        probe = {literal(segment)}; #4;",
                "        if ({valid, possible, certain, ambiguous, inconsistent} !== "
                + literal(flags)
                + ")",
                f'            $fatal(1, "Guard vector {j} sample {t}");',
                "        #1 clk = 1; #5 clk = 0;",
            ]
    code += [
        '        $display("WIREWITNESS MONITOR PASS");',
        "        $finish;",
        "    end",
        "endmodule",
        "",
    ]
    return "\n".join(code)


class Guard:
    def __init__(self, project, selected=(), timeout=120, record=None):
        self.project = project
        self.w = w = project.window
        if record is None:
            record = images.propose(w, sorted(selected), Budget(timeout))
        self.record = record
        self.detector, self.problems = images.reconstruct(w, record)
        self.trees = None
        self.mapping = None
        self.eda = {}
        self.traces = runs(w, {"samples": record["samples"], "pairs": []})
        self._hardware = None

    def certify(self, timeout=120, trees=None, limit=100000):
        self.trees = proof.check(self.problems, trees, timeout=timeout, limit=limit)

    def hardware(self):
        if self._hardware is None:
            w, d = self.w, self.detector
            self._hardware = {
                "guard.sv": monitor(w, d, guard=True),
                "instrumented.sv": instrumented(w, d, guard=True),
                "replay_tb.sv": replay_tb(w, d, self.traces),
                **hardware_miter(w, d, guard=True),
            }
            if source := source_tb(w, self.traces):
                self._hardware["source_tb.sv"] = source
        return self._hardware

    def validate(self, timeout=120):
        self.eda = check_eda(self.hardware(), self.project.sources, timeout)

    def synth(self, route=False, timeout=180):
        self.mapping = ice40(self.hardware()["guard.sv"], top="ww_guard", route=route, timeout=timeout)

    def report(self):
        d = self.detector
        s = self.project.spec
        return {
            "format": images.FORMAT,
            "top": s.top,
            "event": s.event,
            "assume": list(s.assume),
            "history": s.history,
            "delay": s.delay,
            "start": s.start,
            "observed": list(s.observed),
            "selected": self.record["selected"],
            "actions": self.w.public_actions(),
            "cost": sum(self.w.actions[i].cost for i in self.record["selected"]),
            "budget": s.budget,
            "metrics": d.metrics(self.w),
            "pins": probe_map(self.w, d),
            "proof": "rattle" if self.trees else "unchecked",
            "questions": len(self.problems),
            "leaves": sum((len(t) + 2) // 3 for t in self.trees) if self.trees else None,
            "eda": self.eda,
            "mapping": self.mapping,
            "binding": self.project.binding,
        }

    def files(self):
        files = {
            "guard.json": canonical(self.record),
            "report.json": canonical(self.report()),
            "samples.vcd": vcd(self.w, self.traces).encode(),
            **{k: v.encode() for k, v in self.hardware().items()},
        }
        if self.trees:
            files["proof.json"] = canonical(proof.receipt(self.problems, self.trees))
            files["closed.ww"] = proof.frame(self.problems, self.trees)
        else:
            files["queries.ww"] = proof.frame(self.problems)
        return files

    def save(self, out):
        write_files(out, self.project.binding, self.files())

    @classmethod
    def replay(cls, project, directory, timeout=120, eda=True):
        data = read_files(directory, project.binding)
        require(
            {"proof.json", "guard.json", "closed.ww", "report.json"} <= data.keys(),
            "Missing guard proof",
        )
        record = parse_json(data["guard.json"].decode())
        result = cls(project, record=record)
        receipt = parse_json(data["proof.json"].decode())
        require(
            isinstance(receipt, dict) and isinstance(receipt.get("trees"), list),
            "Invalid guard replay",
        )
        result.certify(timeout, receipt["trees"])
        expected = result.files()
        generated = parse_json(expected["proof.json"].decode())
        key = receipt.get("kernel_sha256")
        require(
            isinstance(key, str) and len(key) == 64 and all(c in "0123456789abcdef" for c in key),
            "Invalid kernel digest",
        )
        generated["kernel_sha256"] = key
        expected["proof.json"] = canonical(generated)
        saved = parse_json(data["report.json"].decode())
        require(isinstance(saved, dict), "Invalid guard report")
        expected["report.json"] = canonical(
            {**result.report(), "eda": saved.get("eda"), "mapping": saved.get("mapping")}
        )
        require(expected == data, "Regenerated guard differs from the supplied evidence")
        if eda:
            result.validate(timeout)
        return result
