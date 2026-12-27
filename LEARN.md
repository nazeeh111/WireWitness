# Recover a missing sample in the browser

You will use the WireWitness probe planner to decide whether an OpenTitan filter pulse lasted four clocks after a trace lost one input reading. The lesson runs directly in the browser with no installation at https://nazeeh111.github.io/WireWitness/allocation.html.

An OpenTitan filter needs five consecutive highs. The trace lost one input reading before a falling edge. The question is whether the pulse got within one clock of passing.

## Steps

1. Open https://nazeeh111.github.io/WireWitness/allocation.html.

   The planner loads the OpenTitan `prim_filter` capture titled "One sample short". The default plan is `s5`: public pins only, three data bits, and no added probes. The VCD lost the input at sample 1. The monitor itself saw every bit.

2. Compare the two recordings side by side.

   Stay on the public-pin plan. Move the sample control to sample 1. The input reading is unknown. Step through to the end of the capture. The banner still says the result is ambiguous at sample 15. Both `1011` and `1111` fit the first four inputs, so a two-clock pulse and a four-clock pulse both remain possible.

   The planner shows one capture at a time. The two recordings in this lesson are the public-pin capture (`s5`) and the Age 2 capture (`s3`). Under **What rules out a cheaper solution?**, histories A and B sit side by side. Their public pins can agree while the event still differs.

3. Select **Recover the missing bit with Age 2**.

   The planner switches to plan `s3` and moves the sample control to sample 3. An existing history register exposes sample 1 again at sample 3. Age 2 reads high, so the missing bit was high and the first four inputs are `1111`. When the input falls at sample 4, the banner says the pulse is confirmed at sample 4. Use **Compare with public pins only** if you want to switch back to the first recording.

4. Give the monitor one data bit and observe what changes.

   Under **Set your limits**, set **Data bits** to `1`. The planner selects plan `s2`. The minimum probe price becomes 2, and the purchase is Age 1 + Age 3. Monitor hardware now lists 1 data bit. With only one data bit, the monitor needs two extra wires.

5. Explain which histories a cheaper monitor would confuse and why that extra bit resolves the ambiguity.

   Open **Why this price?** and inspect the paired histories under **What rules out a cheaper solution?** A cheaper monitor with public pins alone still sees the same capture for `1011` and `1111`, so it cannot tell a two-clock pulse from a four-clock pulse. Age 2 copies the missing sample-1 bit into sample 3. That extra bit is high, which rules out `1011` and leaves `1111`. The falling edge at sample 4 then settles the answer. With one data bit, a purchase cheaper than Age 1 + Age 3 would still confuse histories that need distinct data codes or extra probes.

## Limits and scope

The monitor assumes intact inputs. The missing reading is in the recording.

Research preview. The model is single-clock and two-state. No physical board results are claimed.

## Test the monitor itself

[Open the AXI register](https://nazeeh111.github.io/WireWitness/drive.html). The first two selected readings are equal on the reference and a faulty trigger. Both triggers fired on the accepted beat. The faulty one fires again on a blocked beat.

1. Select **Read alarm before edge 7**. A direct sample can still distinguish the triggers after both latches have gone high.
2. Remove the low sticky reading after edge 5. Examine the new alternative and locate the earliest difference.
3. Restore **Full test**. Try both controller examples. Allowing one additional direct reading shortens the test from nine clocks to five while keeping the total reading count at three.

[Run the edited test on the RTL](docs/drive.md) and inspect its VCD. For a smaller circuit with only a sticky pin, try [the mailbox](https://nazeeh111.github.io/WireWitness/trial.html).

## Next

Return to the [README](README.md) for the rest of the project, or open the [WireWitness studio](https://nazeeh111.github.io/WireWitness/).
