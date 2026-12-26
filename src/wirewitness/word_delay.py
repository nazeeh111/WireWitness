"""Share an equal delay across disjoint parts of a marked pipeline.

Every full chunk occupies two columns of one synchronous memory. The
remaining trits stay in registers. The first and last ages are boundaries,
as is every live tap. No RAM chunk can swallow a possible overwrite.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

from .common import Limit
from .spec import require


@dataclass(frozen=True)
class Bank:
    depth: int
    blocks: tuple[tuple[int, int], ...]

    @property
    def address(self):
        return (self.depth - 1).bit_length()

    @property
    def columns(self):
        return tuple(a for a, n in self.blocks if n == self.depth)

    @property
    def width(self):
        return 2 * len(self.columns)

    @property
    def history_bits(self):
        return 2 * (len(self.blocks) - len(self.columns))

    def stats(self, controller_bits):
        w = self.width
        ram = w << self.address
        registers = controller_bits + self.address + w + self.history_bits
        return {
            "blocks": len(self.blocks),
            "data_bits": self.history_bits + self.depth * w,
            "history_bits": self.history_bits,
            "cursor_bits": self.address,
            "word_bits": w,
            "depth": self.depth,
            "column_ages": list(self.columns),
            "ram_bits": ram,
            "register_bits": registers,
            "state_bits": registers + ram,
        }

    def module(self):
        a, w = self.address, self.width
        return f"""module ww_delay_store(
    input wire clk, clear,
    input wire [{w - 1}:0] incoming,
    output reg [{w - 1}:0] word
);
    reg [{a - 1}:0] cursor;
    wire [{a - 1}:0] following = cursor == {a}'d{self.depth - 1} ? {a}'d0 : cursor + 1'b1;
    (* ram_style = "block" *) reg [{w - 1}:0] memory [0:{(1 << a) - 1}];
    always @(posedge clk) begin
        cursor <= clear ? 0 : following;
        memory[cursor] <= incoming;
        word <= memory[following];
    end
endmodule
"""

    def instance(self, phase):
        return [
            "    // Every column advances once per edge. On clear, discard the old epoch.",
            f"    wire [{self.width - 1}:0] incoming, word, delayed;",
            f"    wire live = !clear && phase >= {phase}'d{self.depth};",
            "    ww_delay_store store(.clk(clk), .clear(clear), .incoming(incoming), .word(word));",
            "    assign delayed = live ? word : 0;",
        ]

    def connect(self, age, carried):
        low = 2 * self.columns.index(age)
        return [
            f"    // Column {low // 2} carries ages {age} through {age + self.depth - 1}.",
            f"    assign incoming[{low + 1}:{low}] = {carried};",
            f"    wire [1:0] from_{age} = delayed[{low + 1}:{low}];",
        ]


def choose(ages, delay):
    """Minimize declared register bits for one word port with equal-depth delays.

    An iCE40 4K block can fit a 16-bit word through 256 addresses or an
    8-bit word through 512. Count the registered read word even if a mapper
    can absorb those bits. Break ties by narrower word, then smaller padding.
    """
    gaps = list(pairwise((*sorted(ages), delay)))
    choices = []
    for depth in range(2, delay - min(ages) + 1):
        available = sum((b - a) // depth for a, b in gaps)
        columns = min(available, 8 if depth <= 256 else 4)
        if columns:
            cursor = (depth - 1).bit_length()
            tail = delay - min(ages) - columns * depth
            choices.append((cursor + 2 * (tail + columns), columns, depth))
    if not choices:
        raise Limit("A shared RAM needs at least two consecutive slots with no intervening tap")
    _, columns, depth = min(choices)
    blocks = []
    left = columns
    for a, b in gaps:
        while left and a + depth <= b:
            blocks.append((a, depth))
            a += depth
            left -= 1
        blocks.extend((j, 1) for j in range(a, b))
    result = Bank(depth, tuple(blocks))
    require(
        not left and 2 <= result.width <= 16 and (result.width << result.address) <= 4096,
        "Invalid shared RAM layout",
    )
    return result
