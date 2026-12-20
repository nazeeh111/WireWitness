# Diagnose a lost write through Wishbone

The [mailbox](../../src/wirewitness/examples/mailbox.sv) accepts a write when the slot is empty or a reader takes its contents on the same edge. Two successive writes appear in a simulated [32-word readback](readback.vcd). Can you tell whether the second write succeeded using only the request and acknowledgement?

## Read the same capture twice

From the repository root, use the [installed checker and EDA tools](../../docs/install.md). These commands read the bundled VCD and need no upstream scope download.

```sh
project=src/wirewitness/examples/mailbox.json
trace=integration/wbscope/readback.vcd
./ww diagnose "$project" "$trace" --scope scope --skip 17 --delay 0 -o build/now
./ww diagnose "$project" "$trace" --scope scope --skip 17 --delay 1 -o build/later
./ww diagnose "$project" "$trace" --scope scope --skip 17 --delay 1 --replay build/later
```

The buffer starts at tag 15. Discarding 17 rising edges puts sample 0 at tag 32. The project's history of 9 places the target at tag 41 for **both** runs.

| Tag | Sample | `put` | `ack` | What the reader knows |
| ---: | ---: | ---: | ---: | --- |
| 40 | 8 | 1 | 0 | A write was requested. |
| 41 | 9 | 1 | 1 | The first write succeeded. The second might still coincide with a read. |
| 42 | 10 | 0 | 0 | The second write failed. Its acknowledgement would be high if accepted. |

At delay 0 the result is **ambiguous**. Inspect `build/now/compatible.vcd` to see two legal completions. At delay 1 the result is **failure**. The decisive subset is `put[cycle 9] = 1` and `ack[cycle 10] = 0`. Removing either reading from this subset admits a clear execution. The compiler ignores the recorded alarm, sticky flag, payload and tag when answering the question. Only `put` and `ack` are specified in [the project](../../src/wirewitness/examples/mailbox.json). Reset inactivity is assumed.

## Reproduce the acquisition

```sh
make scope
```

The [runner](../../benchmarks/wbscope.py) obtains [ZipCPU WBScope](https://github.com/ZipCPU/wbscope/blob/999f35f445817f69be3cd826cc66287f4cc760f7/rtl/wbscope.v) at a pinned revision and verifies its SHA-256 digest. The upstream source carries its own GPL license and is fetched separately. The runner builds the one-cycle monitor, checks its pin order and replays the evidence. It then runs Icarus twice with the [bridge](bridge.sv) and [Wishbone testbench](readback_tb.sv). Both the compiled and hand-written triggers must reproduce the bundled VCD byte for byte.

The bridge operates on one clock with capture enabled every cycle. It connects `{put,ack}` to the monitor, drives `i_trigger` from the combinational alarm and uses a four-sample holdoff. The testbench checks the trigger at tag 42, a single interrupt, the stopped status, Wishbone acknowledgements, 32 continuous tags and the stored payload of 40. The captured tags run from 15 through 46. The pre-edge sticky bit rises at tag 43.

| Word bits | Contents |
| --- | --- |
| 31–16 | Sample tag |
| 15, 14, 13 | Sticky, alarm, valid |
| 12, 11 | Registered acknowledgement, write request |
| 10–3 | Eight-bit input payload |
| 2–0 | Zero |

[readback.py](readback.py) also converts a simulator log or consecutive eight-digit hex words in this layout. It checks tag continuity, including wraparound. It reconstructs a synthetic clock to preserve ordering. The timestamps do not measure physical time.

```sh
python3 integration/wbscope/readback.py words.txt -o converted.vcd
```

Each run requires a fresh output directory. For another run use `python3 benchmarks/wbscope.py --route --out build/scope-again`. Omit `--route` to skip nextpnr.

## Compare the integrated cost

The [recorded run](../../benchmarks/results/wbscope.json) includes the full mailbox, scope and trigger. The simple write trigger supplies an area reference and fires on successful writes too. Only the two equivalent triggers underwent readback.

| Trigger | LUT4s | Flip-flops | Block RAMs | Routed clock estimate |
| --- | ---: | ---: | ---: | ---: |
| Any write | 183 | 198 | 2 | 170.184 MHz |
| Hand-written delayed | 190 | 206 | 2 | 168.379 MHz |
| Compiled delayed | 190 | 206 | 2 | 150.761 MHz |

The compiled and hand-written designs mapped to the same resource counts. Their routing estimates differed. This is one unconstrained-pin iCE40 HX8K-CT256 run per variant, using seed 1 and a 48 MHz target. It supports no general speed ranking. The acquisition was simulated. No board measurements are included.
