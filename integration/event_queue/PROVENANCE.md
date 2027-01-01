# Source and test provenance

The queues and arbiter are copyright 2018 ETH Zurich and University of Bologna. Their headers specify the Solderpad Hardware License version 0.51. [LICENSE](LICENSE) is the accompanying unmodified license from the [same upstream subtree](https://github.com/openhwgroup/core-v-mcu/blob/8a6d6812ee38e3b603311f9ee21ebc7010afb383/rtl/core-v-mcu/LICENSE). Include this file, both source headers and the specialization notice with redistributions.

The two original files below came from [OpenHW Group's CORE-V MCU](https://github.com/openhwgroup/core-v-mcu/tree/8a6d6812ee38e3b603311f9ee21ebc7010afb383/rtl/core-v-mcu/soc/soc_event_generator/rtl) at commit `8a6d6812ee38e3b603311f9ee21ebc7010afb383`. GitHub returned these blob identities and the downloaded bytes produced the same Git hashes.

| Upstream path | Git blob |
| --- | --- |
| `rtl/core-v-mcu/soc/soc_event_generator/rtl/soc_event_queue.sv` | `ce87dc6e660b185bd122f441c1fe1bab400a1eae` |
| `rtl/core-v-mcu/soc/soc_event_generator/rtl/soc_event_arbiter.sv` | `4771dcc7c5e4ef3c5caed52c3a9c8697ca12174f` |
| `rtl/core-v-mcu/LICENSE` | `18e4f67692a9203423564bcd81b8c6c85140e747` |

`soc_event_arbiter_2.sv` adapts only the default parameter and the final prefix level. It retains the original license and identifies the modification. `dispatch.sv` and `bench.sv` are new WireWitness test material. The measured object is a two-source, one-recipient integration of those components.

## Recorded eligibility checks

- Native Apple Silicon Python 3.13.2 and OSS CAD Suite 2026-10-25. Yosys 0.70+219 revision 5053d0e26, Icarus Verilog and vvp 14.0 devel `s20260301-670-g2b8d42dc0-dirty`. No emulator. The import checked WireWitness 0.14.0 directly from the `src` tree at `60a695ca6c9fcf0a0dc7133792cc37ac5f4671a1`.
- The first import and the arithmetic-only substitution failed as recorded in [the protocol](README.md). The explicit two-lane specialization imported. Its local netlist binding was `1df9e8792fc587c8b217513094f4d6fb8a9e6beed2fbd04ce95e4bcc4b8983b7`. The loader's original 15 symbolic input bits admit the stimulus. Evaluating that one assignment reproduced 30 pre-edge samples. This only checks alignment.
- Icarus emitted the same 646-byte scope recording in two original runs and one specialized run after removing only the volatile date. The three ordered sweeps matched at all 32,768 drives. Each compared five panel samples and five accounting results. The SHA-256 of all `TRACE` lines with one LF after each was `c4997ac5a6b378a46cef862cea424dec62e4dfdba63776297b025d682d7ee5dd`.
- The baseline's independent VCD parser reconstructed the fixed stimulus and front panel. The case selection step never consulted the optimizer's code, plans, diagnostic verdicts, inferred minima or erasure-tolerance outcomes. The selection is independent within this project, without a third-party blinding authority.
