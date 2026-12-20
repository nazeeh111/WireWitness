"""Check the generated source attachments and alarm alignment with Yosys and ABC."""

import re
from pathlib import Path

from filter_ref import HERE, check, run, sha


def prove(wd, mode, files):
    wd.mkdir()
    wrapper = files["attached.sv"]
    monitor = files["monitor.sv"]
    raw = (HERE / "prim_filter.sv").read_text() + "\n" + (HERE / "prim_filter_ctr.sv").read_text()
    miter = (Path(__file__).resolve().parent / "miter.sv").read_text()
    macro = " -DCOUNTER" if mode == "counter" else ""

    def build(name, subject=monitor, attachment=wrapper, threshold=3):
        (wd / f"{name}.sv").write_text(f"{raw}\n{subject}\n{attachment}\n{miter}")
        script = (
            f"read_verilog -sv -defer -noautowire{macro} {name}.sv; "
            f"hierarchy -check -top filter_miter -chparam THRESH {threshold}; "
            "proc; flatten; opt; memory_map; opt; async2sync; opt; techmap; opt; "
            "dffunmap; aigmap; setundef -anyseq; opt_clean; check -assert; "
            f"write_aiger -zinit -map {name}.map {name}.aig"
        )
        run(wd, "yosys", "-q", "-p", script)
        ports = (wd / f"{name}.map").read_text().splitlines()
        for k, expected in [("input", {"clk", "i", "e"}), ("output", {"mismatch"})]:
            check(
                {line.split()[3] for line in ports if line.startswith(k + " ")} == expected,
                "Wrong AIG interface",
            )
        log = run(wd, "yosys-abc", "-s", "-c", f"read_aiger {name}.aig; lcorr; dc2; pdr")
        (wd / (name + ".log")).write_bytes(log)
        return log.decode()

    log = build("verified")
    check("Property proved." in log, f"ABC did not prove {mode}: {log}")
    result = {"wrapper_sha256": sha(wrapper.encode()), "proved": True, "faults": {}}
    controls = {
        "threshold": {"threshold": 2},
        "silent": {"subject": monitor.replace("alarm = valid && decision", "alarm = 1'b0")},
        "always_bypass": {"attachment": wrapper.replace(".enable_i(enable_i)", ".enable_i(1'b0)")},
        "never_bypass": {"attachment": wrapper.replace(".enable_i(enable_i)", ".enable_i(1'b1)")},
    }
    for name, variant in controls.items():
        log = build(name, **variant)
        match = re.search(r"asserted in frame (\d+)", log)
        check(match, f"Undetected {name} fault: {log}")
        result["faults"][name] = int(match[1])
    return result
