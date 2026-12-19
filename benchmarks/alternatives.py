"""Independent optimizers for the placement subproblem.

MaxSMT shares the DUT encoding, collision oracle and witness preferences
with production. Subset search and deletion stop after proving feasibility.
"""

from __future__ import annotations

import re
import subprocess

from wirewitness.common import Error, Limit, tool
from wirewitness.window import bits


class MaxSMT:
    """Incremental weighted soft constraints in the stock Z3 executable."""

    def __init__(self):
        self.proc = None
        self.count = 0
        self.rounds = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        p = self.proc
        if p is None:
            return
        try:
            p.stdin.close()
            p.wait(timeout=3)
        except (BrokenPipeError, subprocess.TimeoutExpired):
            p.kill()
            p.wait()
        finally:
            p.stdout.close()

    def write(self, line):
        self.proc.stdin.write(line + "\n")

    def line(self):
        x = self.proc.stdout.readline().strip()
        if not x or x.startswith("(error"):
            raise Error(f"Z3 Optimize failed {x}")
        return x

    def __call__(self, edges, costs, budget):
        if self.proc is None:
            self.proc = subprocess.Popen(
                [tool("z3"), "-in", "-smt2"],
                text=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            self.write("(set-option :print-success false)")
            for i, cost in enumerate(costs):
                self.write(f"(declare-const q{i} Bool)")
                self.write(f"(assert-soft (not q{i}) :weight {cost})")
        for edge in edges[self.count :]:
            if not edge:
                return None
            self.write("(assert (or " + " ".join(f"q{k}" for k in bits(edge)) + "))")
        self.count = len(edges)
        self.rounds += 1
        self.write(f"(set-option :timeout {max(1, int(budget.remaining() * 1000))})")
        self.write("(check-sat)")
        self.proc.stdin.flush()
        status = self.line()
        if status == "unknown":
            raise Limit("MaxSMT returned unknown")
        if status != "sat":
            raise Error(f"Unexpected Optimize status {status}")
        self.write("(get-value (" + " ".join(f"q{i}" for i in range(len(costs))) + "))")
        self.write('(echo "end")')
        self.proc.stdin.flush()
        values = {}
        while True:
            text = self.line()
            if text == "end":
                break
            for j, b in re.findall(r"\(q(\d+)\s+(true|false)\)", text):
                values[int(j)] = b == "true"
        if len(values) != len(costs):
            raise Error("Incomplete Optimize model")
        return [i for i in range(len(costs)) if values[i]]
