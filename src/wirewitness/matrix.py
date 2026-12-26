"""One native NAND question evaluated on each of a list of binary rows.

The first two inputs are the fixed false and true wires. A closed frame
says the root is defined and false on each supplied row. The caller must
establish that those rows cover the intended cases.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

from .common import Limit, digest
from .spec import require

MAX_INPUTS = 65_536
MAX_ROWS = 16_384
MAX_WORK = 1 << 24


@dataclass(frozen=True)
class Matrix:
    label: str
    inputs: tuple[str, ...]
    gates: tuple[tuple[int, int], ...]
    root: int
    rows: tuple[bytes, ...]

    def __post_init__(self):
        n = len(self.inputs)
        self.check_size(n, len(self.gates), len(self.rows))
        require(
            type(self.root) is int and 0 <= self.root < n + len(self.gates),
            "Invalid matrix root",
        )
        for i, (a, b) in enumerate(self.gates, n):
            require(
                type(a) is int and type(b) is int and 0 <= a < i and 0 <= b < i,
                "Matrix gate references a missing input",
            )
        for row in self.rows:
            require(
                isinstance(row, bytes)
                and len(row) == n
                and row.startswith(b"\x00\x01")
                and max(row) == 1,
                "Matrix rows must be binary, fixed-width and pin false and true",
            )

    @staticmethod
    def check_size(n, gates, count):
        require(n >= 2 and count > 0, "Empty or undersized matrix")
        if n > MAX_INPUTS or count > MAX_ROWS or (n + gates) * count > MAX_WORK:
            raise Limit("Matrix exceeds the native input, row or work limit")

    def _prefix(self):
        return [
            0,
            0,
            515,
            len(self.inputs),
            len(self.gates),
            *(index for pair in self.gates for index in pair),
            self.root,
            len(self.rows),
        ]

    def header(self):
        return [*self._prefix(), *(x for row in self.rows for x in row)]

    def encode(self, separator=b" "):
        """Write fixed binary columns without building millions of decimal strings."""
        result = BytesIO()
        result.write(separator.join(str(x).encode("ascii") for x in self._prefix()))
        digits = bytes.maketrans(b"\x00\x01", b"01")
        line = bytearray(separator * (2 * len(self.inputs)))
        for row in self.rows:
            line[1::2] = row.translate(digits)
            result.write(line)
        return result.getvalue()

    def summary(self):
        return {
            "kind": "matrix",
            "label": self.label,
            "inputs": list(self.inputs),
            "gates": len(self.gates),
            "rows": len(self.rows),
            "sha256": digest(b"[" + self.encode(b",") + b"]\n"),
        }
