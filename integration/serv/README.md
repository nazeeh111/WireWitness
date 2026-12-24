# SERV instruction fetch holdout

Does an acknowledged memory word advance a split instruction fetch? Can the same trace flag an advance outside a request? The [SERV integration notes](https://github.com/olofk/serv/blob/f200eb2ed7b69ac1c6b8eddd47654522aeee5ce8/README.md#L211) warn against returning acknowledgements without an active cycle. We include those stimuli deliberately to test visibility of an integration fault. We make no claim of a CPU defect.

This is a purposive holdout for WireWitness's delayed observers. We checked the repository inventory at `0d18a3c02f49b8dc2ce85c21eb8777086c348ebf`, read the upstream RTL and ran Icarus on the original module before registering the questions. No synthesis, WireWitness run or monitor trial on this module preceded this protocol. The predictions below follow from reading the RTL. They are not measured results.

## Fixed questions

Two existing taps carry bit 2 of the requested and issued instruction addresses. Additional channels each cost one. Sample immediately before every rising edge, including idle cycles. Begin after a sampled active-high reset. No protocol assumptions restrict the binary inputs. In particular, a response can arrive while the cycle line is low.

| Project | Hidden event | Predicted extra cost now / after one clock | Prediction for the minimum-price bus at 64 clocks |
| --- | --- | --- | --- |
| [Advance](advance.json) | A response advances the split-fetch phase | 2 / 0 | One saved bit with two different next-word answers |
| [Complete](complete.json) | A split-phase response also acknowledges the instruction | 2 / 0 | One saved bit suffices. Completions need at least two clocks of separation |
| [Stray](stray.json) | The phase advances with no instruction cycle | 3 / 1 | A single bit carried between adjacent samples is insufficient |

Write q for the XOR of the two address taps. Adding four flips bit 2, including across carry and wrap, so q is the current phase. An advance toggles q. A completion changes it from one to zero. For a stray advance the next phase must be different **and** the prior cycle must be low. Depending on the first sample, the answer as a function of the next phase is constant zero, the phase itself, or its complement. All three functions can face the same two next readings. This predicts a limit of a particular two-sample implementation even when the delayed event is observable.

## Registered trials

1. Run `ww horizon` with `--lookback finite` on each project. Record price, history, pin choices and any unresolved outcome. Try `--implement 4 --legal-data` as a short control.
2. At delay 64 try `--delay-ram` on all three and `--pulse-block 3` on advance and complete. For complete also try `--pulse-block 4`. A four-sample block has eight allowed strings. A three-sample block has five, so only the former should save register bits over a shift. Use the pinned OSS CAD suite, 480 seconds per check and the stock proof limits.
3. Replay each successful export. Compare the original and instrumented port values and the delayed alarms against direct stimulus in Icarus. Cover both phases, address wrap, response gaps, stray acknowledgements, data assembly, reset near a deadline and multiple RAM wraps. Keep counts and failures. Measure the standalone iCE40 mappings and route the successful long designs on HX8K CT256 with seeds 1, 7 and 29, 48 MHz requested and unconstrained pins.
4. Keep the first outcome if a trial fails. Identify any changed compiler or additional experiment separately. A resource limit is inconclusive. A failed RAM encoding is not an observability verdict.

## Input identity

Unmodified [RTL](https://github.com/olofk/serv/blob/f200eb2ed7b69ac1c6b8eddd47654522aeee5ce8/rtl/serv_aligner.v) and [ISC license](https://github.com/olofk/serv/blob/f200eb2ed7b69ac1c6b8eddd47654522aeee5ce8/LICENSE) from [olofk/serv](https://github.com/olofk/serv/commit/f200eb2ed7b69ac1c6b8eddd47654522aeee5ce8). The file carries its own 2022 copyright notice. Retain it alongside the upstream [license](LICENSE).

| File | Git blob | SHA-256 |
| --- | --- | --- |
| `serv_aligner.v` | `27aefa4146b9c9847c0df673e40aac4755eca8fd` | `adeff8f442db6c93f48e551721146b40c398ab14dcb5b22339746329e7a24f3b` |
| `LICENSE` | `8572ea025a826ea952e317ea505e2c76f18ec221` | `d9a1bd691f04280a8369a4aa69b6be20c0e2ee6d164a17ad8a8ef49da8ea0ea9` |
