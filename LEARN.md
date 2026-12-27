# Recover a missing sample in the browser

You will use the WireWitness probe planner to decide whether an OpenTitan filter pulse lasted four clocks after a trace lost one input reading. The lesson runs directly in the browser with no installation at https://nazeeh111.github.io/WireWitness/allocation.html.

An OpenTitan filter needs five consecutive highs. The trace lost one input reading before a falling edge. The question is whether the pulse got within one clock of passing.

## Steps

1. Open https://nazeeh111.github.io/WireWitness/allocation.html.

   The planner loads the OpenTitan `prim_filter` capture titled "One sample short". The default plan is `s5`: public pins only, three data bits, and no added probes. The sample control opens on sample 4. The VCD lost the input at sample 1. The monitor itself saw every bit.

2. Follow the public-pin recording through the end of the capture.

   Stay on the public-pin plan. Move the sample control to sample 1. The readout says the input is unknown. Step through to the end of the capture. The banner still says `Still ambiguous at sample 15. Both 1011 and 1111 fit the first four inputs.` A two-clock pulse and a four-clock pulse both remain possible.

   The planner shows one capture at a time. The public-pin plan is `s5`. The Age 2 plan is `s3`. You switch between those recordings with the buttons under the banner.

3. Select **Recover the missing bit with Age 2**.

   The planner switches to plan `s3` and moves the sample control to sample 3. The readout shows Age 2 as 1. The banner says `Confirmed at sample 4. Age 2 copies the missing input into sample 3. It reads high, completing 1111 before the falling edge.` Move the sample control to sample 4 to see the falling input. Use **Compare with public pins only** if you want to switch back to the first recording.

4. Give the monitor one data bit and observe what changes.

   Under **Set your limits**, set **Data bits** to `1`. The planner selects plan `s2`. The line under the limits reads `Minimum probe price 2 with s2.` The purchase is Age 1 + Age 3. Monitor hardware lists 1 data bit. The banner now says Age 1 copies the missing input into sample 2.

5. Inspect the histories a cheaper choice would have to remember.

   Select **Why this price?** The page moves to **What rules out a cheaper solution?** With one data bit, the text reads `The active requirements overlap. The checked cover excludes every purchase below 2.` Each pair is numbered, for example `Histories 1 and 2 of 5`, and the traces are labeled A and B. In the first pair, the available signals agree from sample 4 and the event differs at sample 4. The caption says the two prefixes therefore need distinct data codes. Use the arrows to inspect the other pairs.

## Limits and scope

The monitor assumes intact inputs. The missing reading is in the recording.

Research preview. The model is single-clock and two-state. No physical board results are claimed.

## Next

Return to the [README](README.md) for the rest of the project, or open the [WireWitness studio](https://nazeeh111.github.io/WireWitness/).
