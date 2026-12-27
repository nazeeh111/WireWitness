# Did this report have a reading behind it?

This directory contains the OpenTitan filter, its WireWitness qualification under
`evidence/` and two scans. `marked.vcd` is an Icarus recording. `changed.vcd`
intentionally changes one recorded Known bit. It is a negative control.
No hardware fault was injected.

Use WireWitness 0.8.0 with OSS CAD Suite 2026-10-25. Run these commands from
the unpacked directory. For a wheel installation, replace `ww` with
`wirewitness`. For a checkout or the Linux archive, use the full path to
its `ww` launcher. Keep the old directories intact.

```sh
ww qualify project.json --replay evidence
for capture in marked changed
do
  ww scan project.json "$capture.vcd" --from-qualification evidence \
    --tap-bus capture.probe --present-bus capture.present \
    --report-bus capture.flags --single-flips --clock capture.clk --reset-net capture.rst_n \
    --skip 1 --anchor reset --at 14 --replay "$capture"
done
```

In both runs the event at 14 is ambiguous. All three opportunities to read
it were lost, at 14, 45 and 141. In the recording, all 900 pre-edge flag
words agree. In the altered copy, sample 141 reads `1101` instead of `1001`
in valid, known, alarm, prior-sticky order. The one-word mismatch is the
expected result of a successful replay. A successful command alone does
not imply a match. Look at `flag_audit.status` in the JSON output.

In the altered trace, three alternative changes are consistent with all 900 words.
One is to restore Known at 141. The others are to mark lane 2 at 45 or lane 1 at
141 as present. Each of those payloads is X and can be completed to a zero.
The direct payload at 14 is one, so changing its mark cannot explain a clear.
The alternatives are independent hypotheses. No VCD value is edited by the scan.

Replace `--replay "$capture"` with `-o "view-$capture"` in the loop to make new
interactive HTML reports. A viewer is optional in the replay directories.
The reset must be sampled by the filter and the monitor. Each asserted
presence mark must indicate a truthful binary reading. The recording cannot
establish that these physical assumptions held. X and Z stand for unavailable
observations of binary levels.

The lowRISC RTL is distributed with LICENSE and NOTICE. The WireWitness
sources and notices are covered by WIREWITNESS-LICENSE.txt and
WIREWITNESS-NOTICE.txt. See the [installation and proof boundaries](https://github.com/nazeeh111/WireWitness/blob/main/docs/flag-audit.md).
