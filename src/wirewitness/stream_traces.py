"""Aligned pre-edge counterexamples. State paths always begin at reset."""

from __future__ import annotations

from collections import deque

from .spec import require


def prefixes(p):
    path = {s: [] for s in p.initial}
    todo = deque(path)
    while todo:
        i = todo.popleft()
        for edge in p.out[i]:
            child = p.moves[edge][3]
            if child not in path:
                path[child] = [*path[i], edge]
                todo.append(child)
    require(len(path) == len(p.states), "Unreachable state in transition certificate")
    return path


def paths(p, plan, lookback):
    if plan["pairs"]:
        row = plan["pairs"][-1]
        yield "collision", row["bad"], row["clear"], len(row["bad"])
    if lookback and lookback["exit"]:
        # Two iterations show how to pump. Prefix ages can differ.
        repeated = lookback["repeat"] * 2
        matched = repeated + lookback["exit"]
        x, y = map(list, zip(*matched))
        if not p.moves[x[-1]][2]:
            x, y = y, x
        pre = prefixes(p)
        yield "lookback", pre[p.moves[x[0]][0]] + x, pre[p.moves[y[0]][0]] + y, len(matched)


def trace(p, bad, clear, matched, *, mark=None, loop=None, window=False, past_end=None):
    """Expose the two witness paths in GTKWave, aligning their final samples."""
    size = max(len(bad), len(clear))
    labels = ["clock", "in_suffix"]
    text = [
        "$timescale 1ns $end",
        "$scope module WireWitness $end",
        "$var wire 1 x0 clock $end",
        "$var wire 1 x1 in_suffix $end",
    ]
    if mark is not None:
        text.extend(["$var wire 1 xf target $end", "$var wire 1 xl loop_start $end"])
    if window:
        text.append("$var wire 1 xb past_loop_end $end")
    widths = (1, max(1, len(p.registers)), max(1, len(p.inputs)), *([1] * len(p.ports)))
    description = []
    for side, path in (("failure", bad), ("clear", clear)):
        text.append(f"$scope module {side} $end")
        names = ["event", "state", "step_inputs"]
        for name, width in zip(names, widths):
            text.append(f"$var wire {width} x{len(labels)} {name} $end")
            labels.append(name)
        text.append("$scope module signals $end")
        for tap in p.w.all_taps:
            text.append(f"$var wire 1 x{len(labels)} \\{tap.label} $end")
            labels.append(tap.label)
        text.extend(["$upscope $end", "$upscope $end"])
        start = p.moves[path[0]][0]
        chain = [start]
        if window:
            while (parent := p.domain.rows[chain[-1]]["parent"]) is not None:
                chain.append(parent)
        description.append(
            {
                "outcome": side,
                "first_sample": size - len(path),
                "moves": path,
                "reset": p.domain.rows[chain[-1]]["model"],
                **({"entry_path": chain[::-1]} if window else {}),
            }
        )
    text.extend(["$upscope $end", "$enddefinitions $end"])
    for i in range(size):
        text.extend([f"#{i * 10}", "0x0", f"{int(i >= size - matched)}x1"])
        if mark is not None:
            text.extend([f"{int(i == mark)}xf", f"{int(i == loop)}xl"])
        if window:
            text.append(f"{int(i == past_end)}xb")
        port = 2
        for path in (bad, clear):
            t = i - (size - len(path))
            values = None
            if t >= 0:
                state, word, event, _, stimulus = p.moves[path[t]]
                values = (
                    event,
                    p.states[state],
                    stimulus,
                    *[(word >> j) & 1 for j in range(len(p.ports))],
                )
            for j, width in enumerate(widths):
                bits = "x" * width if values is None else f"{values[j]:0{width}b}"
                text.append(f"{bits}x{port}" if width == 1 else f"b{bits} x{port}")
                port += 1
        text.extend([f"#{i * 10 + 5}", "1x0"])
    return "\n".join(text) + "\n", {"paths": description, "matched_samples": matched}
