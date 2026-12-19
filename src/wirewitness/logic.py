"""Untrusted search IR. A literal is a signed reference into a hash-consed AND graph.

One denotes true. Inversion is free. All other nodes have two predecessors
or a unique name identifying a primary input. No Z3 objects enter a certificate.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache

from .common import Limit

TRUE, FALSE = 1, -1


class Graph:
    def __init__(self, limit: int = 250000):
        self.nodes: list[tuple[int, int] | str | None] = [None, None]
        self.unique: dict[tuple[int, int] | str, int] = {}
        self.names: dict[int, str] = {}
        self.limit = limit

    def _add(self, key) -> int:
        current = self.unique.get(key)
        if current is not None:
            return current
        n = len(self.nodes)
        if n >= self.limit:
            raise Limit(f"Exceeded {self.limit} logic nodes. Reduce the window or data width.")
        self.unique[key] = n
        self.nodes.append(key)
        return n

    def var(self, name: str) -> int:
        i = self._add(name)
        self.names[i] = name
        return i

    def land(self, a: int, b: int) -> int:
        if a == FALSE or b == FALSE or a == -b:
            return FALSE
        if a == TRUE or a == b:
            return b
        if b == TRUE:
            return a
        for x, y in ((a, b), (b, a)):
            pair = self.nodes[abs(x)]
            if not isinstance(pair, tuple):
                continue
            if x > 0:
                if y in pair:
                    return x
                if -y in pair:
                    return FALSE
            elif -y in pair:
                return y
        return self._add((a, b) if a < b else (b, a))

    def lor(self, a: int, b: int) -> int:
        return -self.land(-a, -b)

    def xor(self, a: int, b: int) -> int:
        if abs(a) == abs(b):
            return FALSE if a == b else TRUE
        # Normalize polarity so XNOR reuses the same pair of products.
        x, y = abs(a), abs(b)
        diff = self.lor(self.land(x, -y), self.land(-x, y))
        return diff if (a > 0) == (b > 0) else -diff

    def mux(self, s: int, yes: int, no: int) -> int:
        if yes == no:
            return yes
        if yes == -no:
            return self.xor(s, no)
        return self.lor(self.land(s, yes), self.land(-s, no))

    def all(self, items: Iterable[int]) -> int:
        row = list(dict.fromkeys(items))
        if not row:
            return TRUE
        while len(row) > 1:
            row = [self.land(a, b) for a, b in zip(row[::2], row[1::2])] + (
                row[-1:] if len(row) % 2 else []
            )
        return row[0]

    def any(self, items: Iterable[int]) -> int:
        return -self.all(-item for item in items)

    def cone(self, roots: Iterable[int], stop=()) -> list[int]:
        seen = {TRUE, *stop}
        work = [abs(x) for x in roots]
        result = []
        while work:
            n = work.pop()
            if n in seen:
                continue
            seen.add(n)
            result.append(n)
            op = self.nodes[n]
            if isinstance(op, tuple):
                work.extend((abs(op[0]), abs(op[1])))
        return sorted(result)

    def import_from(self, src: Graph, refs: Iterable[int], mapping: dict[int, int], prefix=""):
        refs = list(refs)
        mapping[TRUE] = TRUE
        for i in src.cone(refs, mapping):
            pair = src.nodes[i]
            if isinstance(pair, str):
                mapping[i] = self.var(prefix + pair)
            else:
                a, b = pair
                mapping[i] = self.land(literal(mapping, a), literal(mapping, b))
        return [literal(mapping, x) for x in refs]

    def evaluate(self, values: dict[str, bool]) -> list[bool]:
        out = [False, True]
        for pair in self.nodes[2:]:
            if isinstance(pair, str):
                out.append(values[pair])
            else:
                a, b = pair
                out.append(bit(out, a) and bit(out, b))
        return out

    def depth(self, node: int) -> int:
        depth = {TRUE: 0}
        for n in self.cone([node]):
            op = self.nodes[n]
            depth[n] = 0 if isinstance(op, str) else 1 + max(depth[abs(x)] for x in op)
        return depth[abs(node)]

    def cheaper(self, variables: list[int], costs: list[int], bound: int) -> int:
        """A pruned weighted threshold diagram. No integer overflow or wrap."""
        suffix = [0]
        for cost in reversed(costs):
            suffix.append(suffix[-1] + cost)
        suffix.reverse()

        @lru_cache(None)
        def threshold(i, remaining):
            if remaining <= 0:
                return FALSE
            if suffix[i] < remaining:
                return TRUE
            return self.mux(
                variables[i], threshold(i + 1, remaining - costs[i]), threshold(i + 1, remaining)
            )

        return threshold(0, bound)


def literal(mapping, signed):
    return mapping[signed] if signed > 0 else -mapping[-signed]


def bit(values, signed):
    return values[signed] if signed > 0 else not values[-signed]
