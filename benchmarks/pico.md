# Catch one kind of memory stall on PicoRV32

At cycles 15, 23 and 31, the scope shows a data transfer waiting for memory. All three have `mem_valid=1`, `mem_ready=0` and `mem_instr=0`. Only one is a stalled store to the upper half of the address space. [Open the Icarus recording](results/pico.vcd) or inspect the [transfer log and evidence](results/pico.json).

The [project](cases/picorv32.json) asks for an alarm at each sample where the following condition holds. A hit is an intentional test event. It does not indicate a CPU bug.

```verilog
mem_valid && !mem_ready && (|mem_wstrb) && mem_addr[31]
```

## Reproduce

From the repository root, use the [native checker and EDA tools](../docs/install.md).

```sh
python3 benchmarks/pico.py --route
```

This builds and replays the detector, runs the program and checks five diagnoses before mapping both designs. For a faster rerun after `make bench`, supply `--bundle build/bench/picorv32`. To skip placement, omit `--route`. Use a new `--out` directory for each run.

The following commands work on the same capture. First replay the original diagnosis, then supply exactly the channel set used by the detector. The second command treats the four write-enable bits as one bus.

```sh
./ww diagnose build/pico/project.wwproj build/pico/bus.vcd \
  --scope cpu_tb --skip 23 --reset-net cpu_tb.resetn \
  --timeout 1800 --replay build/pico/original
./ww diagnose build/pico/project.wwproj build/pico/bus.vcd \
  --scope cpu_tb --skip 23 --reset-net cpu_tb.resetn --timeout 1800 \
  --probe mem_valid=cpu_tb.mem_valid --probe mem_ready=cpu_tb.mem_ready \
  --probe 'mem_addr[31]=cpu_tb.mem_addr[31]' --probe mem_wstrb=cpu_tb.mem_wstrb \
  -o build/pico/detail
```

The first verdict is **ambiguous**. The second is **failure**, meaning the event is certain at this sample. The selected action costs four units and buys five bits, the high address bit and four byte enables. Together with `mem_valid` and `mem_ready` these give a seven-wire trigger. The original instruction marker is unnecessary. The alarm in the VCD is outside both evidence sets.

At sample 23 the seven channels reduce to four decisive bits. The address is high, the request is valid, memory is waiting and byte lane 0 is enabled. The other byte lanes cannot change that conclusion. To rule out a write at sample 31, all four byte lanes must instead be known low.

## One program, three indistinguishable stalls

The [testbench](pico_tb.sv) runs six [RV32I instructions](https://docs.riscv.org/reference/isa/v20260120/unpriv/rv32.html) on an original and a monitored CPU in lockstep. It stores 42 at a low address, stores the same value at a high address, reads that value back and writes the loaded value at a second high address. The memory model delays the first three transfers by three cycles each. The last store is acknowledged immediately. An address is meaningful below only while the request is valid.

| First wait or request cycle | Address | Write enables | Transfer | Alarm cycles | Decisive evidence |
| ---: | --- | --- | --- | --- | --- |
| 15 | `0x00000100` | `1111` | Low store | None | Address bit 31 is low |
| 23 | `0x80000000` | `1111` | High store | 23–25 | Valid, stalled, high address, at least one byte enabled |
| 31 | `0x80000000` | `0000` | High load | None | All four write enables are low |
| 39 | `0x80000004` | `1111` | High store | None | Memory is ready |

These are zero-based rising-edge counts including the two reset edges. WireWitness samples the complete VCD timestamp **before** same-time updates. At cycle 23 the timestamp is 235,000 ps. Sticky state is visible from the following edge. The testbench compares the trap signal and every output of the memory interface after reset and rejects an incorrect alarm sequence, dropped request, wrong stored value, wrong wait length or trap.

The analysis uses one arbitrary-entry sample. The proof addresses all legal samples of the imported two-state model. The 40-cycle simulation demonstrates one execution starting from reset. It is separate from the proof and does not establish processor correctness.

## Why use a different top?

Directly exporting every core port would require 409 package I/Os before instrumentation and 412 afterward. [Both full-interface attempts](results/direct.json) exceeded the 206 available. The [memory-bus top](pico_bus.sv) keeps the [native PicoRV32 handshake](https://github.com/YosysHQ/picorv32/blob/ef203c2b0a3fb793280f5114941416c425c5b461/README.md#picorv32-native-memory-interface), trap, clock and reset. The default CPU configuration disables interrupts and external coprocessors, so those inputs are tied inactive. Look-ahead and other unused outputs do not become package pins. There are 106 port bits before and 109 after adding valid, alarm and sticky outputs.

| Mapped top | LUT4 | FF | Carry | RAM | Placed logic cells | Estimated MHz |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Memory bus | 1,616 | 597 | 339 | 4 | 1,759 | 72.453 |
| Memory bus with detector | 1,614 | 598 | 339 | 4 | 1,758 | 66.186 |

Both runs exceeded the 48 MHz target. The instrumented layout has a lower estimated frequency. The apparent saving of two LUTs is a change in whole-design mapping. It would be misleading to count it as a negative monitor cost.

The simulation memory and test program are outside both mapped tops. Routing targets iCE40-HX8K-CT256 at 48 MHz, seed 1, with unconstrained pins and timing failure allowed. These are tool estimates only. No board was programmed.

[All measurements](README.md) · [Hardware integration](../docs/hardware.md) · [Proof boundary](../docs/verification.md)
