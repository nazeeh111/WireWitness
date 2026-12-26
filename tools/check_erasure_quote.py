"""Recheck a small delayed-tap purchase under a per-event erasure budget.

Quote the NAND line, pin occurrences, groups, prices, actual coverage labels
and selected lanes to AnTT. Prove the minimum for each finite capacity or
that no purchase works at this deadline. Decode the fixed redundant monitor
template. Check the slot equations for every binary register and bus value,
then the active trace theorem under truthful per-event delivery and sampled
clear. The template reader, RTL translation and physical wiring remain trusted.

At most two erasures, eight stages, delay and history up to eight, eight
drive bits, 24 NANDs, four groups, total price 64, ten occurrences and
24 sparse labels. See erasure_terms.py for the exact limits.
"""

from allocation_quote import run
from check_pipeline_quote import replay
from check_scheduled_quote import LIBRARIES as SCHEDULED
from erasure_terms import emit
from masked_terms import hardware

LIBRARIES = {
    **SCHEDULED,
    **{
        f"{name}/src/Lib.antt": f"theory/{name}/Lib.antt"
        for name in (
            "lags",
            "erasures",
            "stepped",
            "masked",
            "coverage",
            "frontier",
            "bellman",
            "columns",
            "market",
            "budget",
            "wires",
            "grouped",
        )
    },
    "wires/src/Nand.antt": "kernel/specs/Lib.antt",
}


def source(config, bundle):
    result, data, inputs = replay(config, bundle)
    text, names = hardware(result, data, *emit(result))
    return text, names, inputs


if __name__ == "__main__":
    run(
        __doc__,
        "erasure",
        lambda args: source(args.project, args.bundle),
        LIBRARIES,
        extensions=("nat",),
    )
