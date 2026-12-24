# Does the iCE40 netlist preserve the monitor?

[The checker](mapped.py) compares each freshly mapped circuit with its generated SystemVerilog on **every binary input sequence after a sampled clear**. That includes warm-up, repeated clears and overlapping alarms.

For [eight detectors](README.md) and 16 standalone maps, the [receipt](mapped-results.json) records **32 Yosys SAT proofs**, eight witnesses for the highest register codes and **64 counterexamples** to deliberately broken maps. [Rattle checks the detector obligations and AnTT covers the generated source for two pairs](../../docs/window-memory.md#what-the-proofs-cover).

## Reproduce

Use the [pinned tools](../../docs/install.md). Mapping needs Python, Yosys and the matching `yosys-config` with iCE40 cell models.

```sh
make memory-study
python3 benchmarks/residual/mapped.py --study build/window-memory/comparison --check
python3 -m unittest discover -s tests -p test_mapped.py -v
```

Omit `--check` to print a fresh JSON record. For one trusted pair of `monitor.sv` and `reference.sv`, run this command. Omit `--controls` to check only the intact maps.

```sh
python3 benchmarks/residual/mapped.py build/window-memory/axil_d1 --controls
```

The study matches the [original RTL hashes and cell counts](results.json). It preserves the reference module name that the placement study changed before synthesis. Only the **new** netlists have proof receipts. The checker hashes the canonical JSON top without machine-specific `src` attributes and proves the complete top. `--check` compares the driver, RTL, cell models, miter, queries, maps, counts and outcomes. Yosys build strings can vary by host.

To check a particular JSON top before handing it to nextpnr, run this in the repository root with trusted files and a matching top name.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from benchmarks.residual.mapped import parse_json, verify

top = "ww_monitor"
cells = parse_json(Path("ice.json").read_text())["modules"][top]
with TemporaryDirectory() as tmp:
    job = Path(tmp)
    (job / "source.sv").write_bytes(Path("monitor.sv").read_bytes())
    print(verify(job, top, cells))
```

## How two short checks cover arbitrary streams

The comparison circuit shares the inputs and gives the source and gate registers **independent** initial binary values. Two states are linked if sticky, fill and any data code agree. For each history of width W, only its newest `min(fill, W)` bits must match. History shifts even during clear.

1. In linked states, valid, alarm and sticky agree before the rising edge. On clear, valid and alarm are low even from unrelated states.
2. If the states are linked **or** clear is asserted, the next states are linked. Both next sticky bits equal `!clear && (sticky || alarm)`.

The second query establishes the relation at a sampled clear and preserves it on every later step. The first transfers the relation to every report. Sticky may differ until the first clear takes effect.

The checker accounts for every flip-flop and imposes no reachability filter. A separate SAT query finds a linked pair with valid high at the largest representable code, including code 3 in the three-state bank detector and code 7 in the five-state serial detector. These spare codes remain unreachable after reset.

## How the proof can fail

Each fault must produce a SAT counterexample. The checker freezes a high sticky bit across clear, forces valid high during clear and replaces the alarm lookup table with all zeros or all Xs during a true source alarm. The last query requires an undefined mapped output. Fault injection needs a direct sticky flip-flop and separate LUTs for valid and alarm.

In the [Icarus test](../../tests/test_mapped.py) both AXI-Lite ready pins fall while write enable stays low. The source raises the alarm and the corrupted map leaves it undefined.

| Sample | Clear | Probe [2:0] | Source valid / alarm | Broken valid / alarm |
| --- | --- | --- | --- | --- |
| 1 | 1 | `000` | 0 / 0 | 0 / X |
| 2 | 0 | `110` | 0 / 0 | 0 / X |
| 3 | 0 | `000` | 1 / 1 | 1 / X |

Another test changes only the transition for spare code 3 of a three-state run counter. The checker catches the difference despite the unused branch.

## Limits

Supported cells are LUT4s, carry cells and rising-edge flip-flops with synchronous controls. The checker audits clock wiring before and after flattening because Yosys SAT advances all registers together. It removes the cell library's power-up zeros and rejects remaining initialization, black boxes and undefined netlist constants. The X control deliberately bypasses the binary LUT restriction to test undefined-value tracking.

A timeout, lost state name or unsupported cell leaves the comparison open. The result trusts the checker, Yosys and the cell models. Timing, glitches, between-edge resets, X or Z inputs, bitstream generation and physical boards are outside its scope.
