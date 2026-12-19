#!/usr/bin/env python3
"""Turn the mailbox bridge's 32-bit Wishbone data beats into sampled VCD."""

import argparse
import re
from pathlib import Path


def parse(text):
    words = []
    for line in text.splitlines():
        if line.startswith("CAPTURE "):
            line = line[8:]
        elif not re.fullmatch(r"(?:0x)?[0-9a-fA-F]{8}", line.strip()):
            continue
        if not re.fullmatch(r"(?:0x)?[0-9a-fA-F]{8}", line.strip()):
            raise ValueError("Malformed data word")
        data = int(line.strip(), 16)
        if words and data >> 16 != (1 + (words[-1] >> 16)) % 65536:
            raise ValueError("Discontinuous capture tags")
        words.append(data)
    if not words:
        raise ValueError("No 32-bit hex words found")
    return words


def vcd(words):
    # A synthetic clock expresses the sample order. It does not measure board time.
    output = [
        "$comment Sample ordinals on a synthetic clock from Wishbone data $end",
        "$timescale 1 ns $end",
        "$scope module scope $end",
        "$var wire 1 c clk $end",
        "$var wire 16 t tag [15:0] $end",
        "$var wire 1 s sticky $end",
        "$var wire 1 g alarm $end",
        "$var wire 1 v valid $end",
        "$var wire 1 a ack $end",
        "$var wire 1 p put $end",
        "$var wire 8 d payload [7:0] $end",
        "$upscope $end",
        "$enddefinitions $end",
    ]
    for i, word in enumerate(words):
        output.extend([f"#{i * 10}", "0c", f"b{word >> 16:016b} t", f"b{(word >> 3) & 255:08b} d"])
        for j, key in zip(range(15, 10, -1), "sgvap"):
            output.append(f"{(word >> j) & 1}{key}")
        output.extend([f"#{i * 10 + 5}", "1c"])
    output.extend([f"#{len(words) * 10}", "0c", ""])
    return "\n".join(output).encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("words", type=Path, help="one 8-digit hex value per line or the simulator log")
    p.add_argument("-o", "--out", type=Path, required=True)
    args = p.parse_args()
    values = parse(args.words.read_text())
    data = vcd(values)
    with args.out.open("xb") as stream:
        stream.write(data)
    print(f"Converted {len(values)} samples")


if __name__ == "__main__":
    main()
