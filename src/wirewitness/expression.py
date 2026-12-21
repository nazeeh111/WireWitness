"""Width-checked safety predicates. The parser never evaluates Python or Verilog."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .common import Error, Limit
from .logic import FALSE, TRUE
from .rtl import guarded_read
from .spec import NET, require

TOKEN = re.compile(rf"\s*({NET}|\d+'[dDhHbB][a-fA-F0-9_]+|\d+|&&|\|\||==|!=|[(),!~&|^])")
PRECEDENCE = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6}
FUNCTIONS = {"rose", "fell", "changed", "stable", "past", "held", "any", "all"}


@dataclass(frozen=True)
class Expr:
    op: str
    args: tuple = ()

    def evaluate(self, circuit, time, *, sample=None):
        """Return a tuple of LSB-first graph references."""
        g = circuit.graph
        if time < 0:
            raise Error("The event refers to an earlier cycle than the window. Increase history.")
        if self.op == "wire":
            if sample is not None:
                return sample(self.args[0], time)
            return tuple(guarded_read(circuit, w, time) for w in circuit.wires(self.args[0]))
        if self.op == "number":
            n, w = self.args
            return tuple(TRUE if (n >> i) & 1 else FALSE for i in range(w))
        if self.op == "past":
            return self.args[0].evaluate(circuit, time - self.args[1], sample=sample)
        if self.op == "held":
            test, samples = self.args
            return (g.all(test.predicate(circuit, time - j, sample=sample) for j in range(samples)),)
        a = self.args[0].evaluate(circuit, time, sample=sample)
        op = self.op
        if op == "!":
            return (-g.any(a),)
        if op == "~":
            return tuple(-x for x in a)
        if op == "all":
            return (g.all(a),)
        if op == "any":
            return (g.any(a),)
        if op in ("rose", "fell", "changed", "stable"):
            b = self.args[0].evaluate(circuit, time - 1, sample=sample)
            if op in ("rose", "fell"):
                require(len(a) == 1, f"{op} requires a scalar")
                return (g.land(a[0], -b[0]) if op == "rose" else g.land(-a[0], b[0]),)
            diff = g.any(g.xor(x, y) for x, y in zip(a, b))
            return (diff if op == "changed" else -diff,)
        b = self.args[1].evaluate(circuit, time, sample=sample)
        if op == "&&":
            return (g.land(g.any(a), g.any(b)),)
        if op == "||":
            return (g.lor(g.any(a), g.any(b)),)
        require(
            len(a) == len(b),
            f"Width mismatch at {op} ({len(a)} and {len(b)} bits). Use a sized literal.",
        )
        if op in ("==", "!="):
            diff = g.any(g.xor(x, y) for x, y in zip(a, b))
            return (diff if op == "!=" else -diff,)
        fn = {"&": g.land, "|": g.lor, "^": g.xor}[op]
        return tuple(fn(x, y) for x, y in zip(a, b))

    def predicate(self, circuit, time, **kwargs):
        result = self.evaluate(circuit, time, **kwargs)
        require(
            len(result) == 1, "Expected one bit. Use any(bus), all(bus) or an explicit comparison."
        )
        return result[0]

    def names(self):
        if self.op == "wire":
            yield self.args[0]
        for arg in self.args:
            if isinstance(arg, Expr):
                yield from arg.names()


def parse(text):
    text = text.strip()
    tokens = []
    index = 0
    while index < len(text):
        match = TOKEN.match(text, index)
        if not match:
            raise Error(f"Unsupported expression near {text[index : index + 24]!r}")
        tokens.append(match[1])
        index = match.end()
    require(0 < len(tokens) <= 256, "Expression must contain 1 to 256 tokens")
    pos = 0

    def take(expected=None):
        nonlocal pos
        if pos == len(tokens):
            raise Error(f"Incomplete expression {text!r}")
        x = tokens[pos]
        pos += 1
        if expected and expected != x:
            raise Error(f"Expected {expected!r}, got {x!r}")
        return x

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def atom():
        x = take()
        if x in ("~", "!"):
            return Expr(x, (atom(),))
        if x == "(":
            a = expr()
            take(")")
            return a
        if x[0].isdigit():
            if "'" in x:
                w, value = x.split("'")
                width = int(w)
                try:
                    num = int(value[1:].replace("_", ""), {"h": 16, "b": 2, "d": 10}[value[0].lower()])
                except ValueError as exc:
                    raise Error(f"Malformed constant {x}") from exc
            else:
                num = int(x)
                width = 1
            require(
                1 <= width <= 4096 and num.bit_length() <= width,
                f"Constant {x!r} must fit its declared width. Give numbers above 1 a size.",
            )
            return Expr("number", (num, width))
        if peek() == "(":
            require(x in FUNCTIONS, f"Unknown event function {x!r}")
            take("(")
            arg = expr()
            if x == "past":
                distance = 1
                if peek() == ",":
                    take(",")
                    count = take()
                    require(
                        count.isdigit() and 1 <= int(count) <= 64, "past distance must be from 1 to 64"
                    )
                    distance = int(count)
                args = (arg, distance)
            elif x == "held":
                take(",")
                count = take()
                require(
                    count.isdigit() and 1 <= int(count) <= 65,
                    "held needs 1 to 65 samples including the target",
                )
                args = (arg, int(count))
            else:
                args = (arg,)
            take(")")
            return Expr(x, args)
        require(re.fullmatch(NET, x), f"Expected a signal, got {x!r}")
        return Expr("wire", (x,))

    def expr(low=1):
        a = atom()
        while PRECEDENCE.get(peek(), 0) >= low:
            op = take()
            a = Expr(op, (a, expr(PRECEDENCE[op] + 1)))
        return a

    out = expr()
    if peek() is not None:
        raise Error(f"Unexpected token {peek()!r}")

    # Both the Boolean interpreter and independent RTL miter expand temporal
    # operators. A short expression can encode an exponential expansion.
    def expanded(e):
        copies = 2 if e.op in ("rose", "fell", "changed", "stable") else 1
        if e.op == "held":
            copies = e.args[1]
        return 1 + copies * sum(expanded(x) for x in e.args if isinstance(x, Expr))

    if expanded(out) > 16384:
        raise Limit("Temporal expansion exceeds 16,384 expression nodes")
    return out
