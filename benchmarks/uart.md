# What the UART trigger detects

The same two bytes can be delivered with or without an overrun pulse. The [recording](results/uart.vcd) shows both bytes accepted and the pulse high for one sample. WireWitness detects the **condition that sets the status bit**. A separate property would be needed to count lost bytes.

[Run data](results/uart.json) · [Upstream receiver](https://github.com/alexforencich/verilog-uart/blob/1b867e53af738e4a8bc7c839ca2f1c07f40382dc/rtl/uart_rx.v#L79-L142) · [Two-monitor test](uart/serial_tb.sv) · [Source comparison](uart/compare.sv)

## Reproduce

Use the [measured revision and tools](README.md#which-version) from the repository root. If you already ran the full placement suite, skip the first command and omit `--bundles build/uart-check` in the second. The default input is `build/bench`.

```sh
python3 benchmarks/run.py --route --repeat 1 --out build/uart-check uart_now uart_rx
python3 benchmarks/uart --bundles build/uart-check --timeout 1800
python3 benchmarks/audit --compare uart build/uart-source
```

## Move the ready pulse by one edge

The testbench drives two back-to-back 8-N-1 frames, bytes `A5` and `3C`, at eight clocks per bit. The receiver uses its original source and `prescale=1`. We count a transfer when the receiver reports both valid data and a ready destination before the rising edge, following the [upstream handshake](https://github.com/alexforencich/verilog-uart/blob/1b867e53af738e4a8bc7c839ca2f1c07f40382dc/README.md#documentation). Each run has 170 edges including two initial reset edges. Edge numbers start at zero.

| Destination ready | Accepted transfers | Immediate alarm | Delayed alarm and overrun flag |
| --- | --- | ---: | ---: |
| Always | A5 at 83, 3C at 163 | — | — |
| From 166 | Only 3C at 166 | 162 | 163 |
| Pulse at 161, then from 166 | A5 at 161, 3C at 166 | — | — |
| Pulse at 162, then from 166 | A5 at 162, 3C at 166 | 162 | 163 |

In the last run, the destination takes A5 on the edge that puts 3C into the output register. The receiver assigns the overrun flag from the **old** output-valid bit on that edge. Moving the ready pulse to edge 161 clears the old bit one cycle earlier. Both runs deliver both bytes.

The two monitors agree on the event with one cycle of separation. Replay the last run using only the existing status channels, `busy` and `overrun_error`. Use `build/bench` in place of `build/uart-check` if using the full suite.

```sh
for name in uart_now uart_rx
do
  ./ww diagnose "build/uart-check/$name.wwproj" benchmarks/results/uart.vcd \
    --scope uart_trial --skip 162 --reset-net uart_trial.rst --timeout 1800 \
    --replay "build/uart-source/$name"
done
```

At edge 162 those two readings permit both outcomes. Adding the next sample forces the event. The single decisive reading is `overrun_error=1` at edge 163. The CLI calls this result `failure` because the specified event is certain. It has no access to the accepted-byte tally. The waveform includes both alarms for inspection, outside the evidence supplied to either diagnosis.

## Why the immediate price is 20

In the [immediate contract](cases/uart_now.json) the following expression is evaluated before the target edge. At that instant, all its terms refer to registers. Reset stays inactive in the sampled window.

```verilog
m_axis_tvalid && rxd_reg && (bit_cnt == 4'd1) && (prescale_reg == 19'd0)
```

Start from an assignment making it true. Changing any one field can make it false without changing `busy` or `overrun_error`. The arbitrary-entry contract permits all four changes. A detector must see the pending-byte and sampled-line bits at one unit each. It must also see both counters. They cost 4 and 19 separately or 18 together. The minimum is `1 + 1 + 18 = 20` for 25 input wires.

[The source test](uart/__main__.py) asks Yosys about all 32 subsets. It exposes the three internal registers on the original RTL and removes initialization constraints to allow arbitrary states. Two copies have independent inputs and state. A counterexample is a pair that agrees on the existing and purchased observations but has opposite event values. The [records](results/uart.json) preserve one such pair for each of 27 failing subsets. Five masks work. Only mask 25 reaches the minimum, selecting actions 0, 3 and 4.

In the [delayed contract](cases/uart_rx.json) the next `overrun_error` bit gives the answer at zero extra probe cost. The source test checks both emitted monitors against the upstream receiver and finds a collision when only the new `busy` bit is added to the original sample. The Yosys queries share the Verilog front end with the compiler. The Icarus runs are a separate check on four particular traces from reset.
