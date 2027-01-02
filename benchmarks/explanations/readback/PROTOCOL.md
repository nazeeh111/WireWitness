# Did a blocked write erase the marker?

A two-slot table stores one marker bit per slot. A producer offers an update at every active edge. Backpressure can block it. At the same time the consumer reads the old value in the addressed slot. A zero after an update can mean the bit was already clear or that the consumer saw a set bit just before the update. A blocked write in the preceding cycle complicates the reconstruction.

The question is whether the consumer saw a valid set marker **immediately before the fourth active rising edge**. Use `seen && stored` at cycle 3. The read port is combinational. A write accepted at this edge takes effect too late to determine what the consumer saw.

## Model and selection

The only upstream candidate selected for this experiment was [dpretet/async_fifo's memory primitive](https://github.com/dpretet/async_fifo/blob/606b27ebf9e3c754205d5b6b044c027cd2e84f14/rtl/fifomem.v). This is a test of direct memory access in one clock domain. It makes no claim about FIFO pointer logic or crossings between clocks. The wrapper connects both clocks to the same rising edge and configures two one-bit words. Both addresses are `slot`. The upstream memory drives read data continuously. The wrapper enables writes outside reset and passes `blocked` to the full input. A high value inhibits a write. Reset clears only the two validity flags. RAM contents start arbitrary. The output `seen` says whether an earlier update to this slot has been accepted since reset.

- Sample a single synchronous high reset at 5000 ps. The active samples are at 15000, 25000, 35000 and 45000 ps. Index these 0 through 3. Use the values before all changes at each rising timestamp.
- The primary panel gives `blocked` and `seen` at all four edges. The auxiliary channels are `slot` and `mark` at all four edges, charged one per bit and time. The incoming `mark` is data for the proposed write. The panel and the auxiliary channels never expose the stored word directly.
- The stimulus for making the VCD is `000 011 110 010` in chronological `blocked slot mark` triples. All twelve bits may vary independently in the counterfactual experiment. No assumption fixes the auxiliary values, initial RAM bits or slot order.
- Keep the first diagnostic, the blind policy result and the retrospective comparison, including any refusal, timeout or tie. Use 120 seconds per analysis or check and the default proof fuel. Replay successful evidence. Record fixed cost, maximum adaptive cost and the incident path separately.

## Practical reconstruction

A debugger can start at the consumer's slot, skip blocked updates, then scan backwards to the most recent accepted write to that slot. Check the marker on that write. Use the observed validity levels to infer whether an accepted write used a different slot when this is forced. There are only two slots. Do not charge for a value inferred from readings already in hand. Compare with fetching all eight auxiliary bits. Test all proposed decisions against every matching history in the sweep. For any insufficiency, show two executions that agree on the given information and answer the question differently.

## Replay

Set `fixture` to this directory and choose a fresh `ram-run` destination. The stage script needs Python and Icarus. Capture preparation used Python 3.13.2 and OSS CAD Suite 2026-10-25, with Icarus 14.0 devel (s20260301-670-g2b8d42dc0-dirty). Rebuilding removes only the Icarus date from the VCD.

```sh
(cd "$fixture" && shasum -a 256 -c SHA256SUMS)
python3 -B "$fixture/stage.py" ram-run --sweep
cmp "$fixture/readback.vcd" ram-run/readback.vcd
set -- ram-run/project.json ram-run/readback.vcd --scope bench.scope --skip 1 --reset-net bench.scope.rst --timeout 120 --json
./ww diagnose "$@" -o ram-panel
set -- "$@" --available slot=bench.scope.slot --available mark=bench.scope.mark
./ww resolve "$@" -o ram-policy
./ww resolve "$@" --frontier -o ram-priority
```

Repeat a successful command with `--replay` in place of `-o`. The sweep checks all 4096 drives. Before each reset the bench primes both words with each of four binary images through ordinary writes. A separate scoreboard scans accepted updates from the drive prefix. The four initializations must agree on every logged bit. Each `TRACE` line gives the hexadecimal drive followed by four nibbles, oldest bit first. They encode `blocked`, `seen`, the pre-edge predicate and the predicate 1 ns after each edge. The final column tests timing and is outside the panel.
