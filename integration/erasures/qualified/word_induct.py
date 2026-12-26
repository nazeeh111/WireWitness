"""Induct over a sampled OpenTitan installation with a shared logical word RAM."""

from pathlib import Path

from wirewitness.common import digest, execute, tool
from wirewitness.spec import integer, require

HERE = Path(__file__).resolve().parent


def prove(wd, plan, *, corrupt=False, timeout=420):
    """Plan 1 uses b96 with two taps. Plan 2 uses b127 with three."""
    integer(plan, "installation", 1, 2)
    depth = 128 if plan == 1 else 32
    define = "-DTWO" if plan == 1 else ""
    tail = "" if plan == 1 else " w:wrapper.observer.history"
    rows = "".join(
        f"        .\\wrapper.observer.store.memory[{i}] (memory[{i}]),\n" for i in range(depth)
    )
    invariant = (HERE / "word_invariant.sv").read_bytes()
    (wd / "word_invariant.sv").write_bytes(invariant)
    (wd / "word_rows.svh").write_text(rows)
    installed = "instrumented.sv"
    tag = "word_install"
    goal = """sat -verify -seq 1 -enable_undef -set-def-inputs -set-init-def -prove outputs_ok 1
sat -verify -seq 2 -enable_undef -set-def-inputs -set-init-def -prove-skip 1 -prove state_ok 1"""
    if corrupt:
        tag = "word_reversed"
        text = (wd / installed).read_text()
        require(text.count(".present(ww_present)") == 1, "Expected one presence connection")
        bits = ", ".join(f"ww_present[{i}]" for i in range(plan + 1))
        installed = "word_reversed.sv"
        (wd / installed).write_text(text.replace(".present(ww_present)", ".present({" + bits + "})"))
        # The first active write after reset already disagrees with the
        # receipt history. Demand a reachable violation, not a failed proof.
        goal = (
            "sat -falsify -seq 3 -enable_undef -set-def-inputs -set-init-def"
            " -set-at 1 clear 1 -set-at 2 clear 0 -set-at 2 x 1 -set-at 2 present 1"
            " -set-at 2 address 0 -set-at 3 clear 0 -prove-skip 2 -prove state_ok 1"
        )
    script = f"""read_verilog -sv -defer -noautowire {define} -DSUBJECT prim_filter.sv monitor.sv {installed} word_invariant.sv
hierarchy -check -top subject
proc
memory_map
flatten
select -module subject
select -assert-count {depth} w:wrapper.observer.store.memory*
expose w:*stored_vector_q w:*stored_value_q w:wrapper.observer.store.cursor w:wrapper.observer.store.following w:wrapper.observer.store.memory* w:wrapper.observer.phase w:wrapper.observer.word{tail}
select -clear
read_verilog -sv -noautowire {define} word_invariant.sv
hierarchy -check -top invariant
proc
flatten
async2sync
opt_clean
check -assert
opt -fine
simplemap
opt -fine
{goal}
"""
    (wd / f"{tag}.ys").write_text(script)
    log = execute(
        [tool("yosys"), "-Q", "-s", f"{tag}.ys"], cwd=wd, timeout=timeout, log=wd / f"{tag}.log"
    )
    if corrupt:
        require("SAT proof finished - model found: FAIL!" in log, "Reversed flags went unnoticed")
    else:
        require(
            log.count("SAT proof finished - no model found: SUCCESS!") == 2,
            "Expected both current outputs and next-state checks",
        )
    return {
        "result": "counterexample" if corrupt else "inductive",
        "script_sha256": digest(script.encode()),
        "invariant_sha256": digest(invariant),
        "rows_sha256": digest(rows.encode()),
    }
