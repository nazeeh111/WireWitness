"""Incremental SAT oracle over SMT-LIB. No solver verdict is a WireWitness proof."""

from __future__ import annotations

import re
import subprocess

from .common import Error, Limit, tool


def atom(lit):
    return f"n{lit}" if lit > 0 else f"(not n{-lit})"


class Oracle:
    def __init__(self, graph, budget):
        self.graph, self.budget = graph, budget
        self.sent = 2
        self.proc = subprocess.Popen(
            [tool("z3"), "-in", "-smt2"],
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="ascii",
        )
        self.write(
            "(set-option :print-success false)\n(set-logic QF_BV)\n(define-fun n1 () Bool true)"
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=3)
        except (BrokenPipeError, subprocess.TimeoutExpired):
            self.proc.kill()
            self.proc.wait()
        finally:
            self.proc.stdout.close()

    def write(self, line):
        try:
            self.proc.stdin.write(line + "\n")
        except BrokenPipeError as exc:
            raise Error("Z3 terminated unexpectedly") from exc

    def read(self):
        line = self.proc.stdout.readline().strip()
        if not line or line.startswith("(error"):
            raise Error(f"Z3 rejected the query. {line or 'Unexpected end of output.'}")
        return line

    def sync(self):
        lines = []
        for n in range(self.sent, len(self.graph.nodes)):
            pair = self.graph.nodes[n]
            lines.append(f"(declare-fun n{n} () Bool)")
            if isinstance(pair, tuple):
                lines.append(f"(assert (= n{n} (and {atom(pair[0])} {atom(pair[1])})))")
        self.sent = len(self.graph.nodes)
        if lines:
            self.write("\n".join(lines))

    def sat(self, literals) -> bool:
        left = self.budget.call()
        self.sync()
        self.write(f"(set-option :timeout {max(1, int(1000 * left))})")
        self.write("(check-sat-assuming (" + " ".join(map(atom, literals)) + "))")
        self.proc.stdin.flush()
        result = self.read()
        if result == "unknown":
            raise Limit("Z3 returned unknown. No verdict.")
        if result not in ("sat", "unsat"):
            raise Error(f"Unexpected Z3 response {result!r}")
        return result == "sat"

    def model(self) -> dict[str, bool]:
        names = self.graph.names
        if not names:
            return {}
        self.write("(get-value (" + " ".join(f"n{i}" for i in names) + "))")
        self.write('(echo "done")')
        self.proc.stdin.flush()
        result = {}
        while True:
            line = self.read()
            if line == "done":
                break
            for key, value in re.findall(r"\(n(\d+)\s+(true|false)\)", line):
                result[names[int(key)]] = value == "true"
        if len(result) != len(names):
            raise Error("Incomplete Z3 model")
        return result
