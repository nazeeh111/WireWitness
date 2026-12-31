# Eligibility record

Original sources and question were fixed before eligibility measurement. Nandland's unmodified SPI master is already part of WireWitness under its upstream MIT terms, copyright (c) 2019 russell-merrick. The input record pins both the source and full license against the revision named in the upstream [project record](../spi/protocol.json). The earlier project studies history. The new admission wrapper and question are specific to this recovery holdout.

Only v0.13.0 at commit `9eec954cfc65861cefd3eaafddc73076c014727c` was imported for eligibility. From that checkout or source distribution, run the following from its root with the files in this directory and the normal EDA toolchain.

```sh
PYTHONPATH=src python3 -B integration/admission/oracle.py
```

The script reads the controller, license and upstream record from `integration/spi` and stages the exact pinned inputs in a temporary directory. No follow-up planning or pricing is part of this check. The experiment uses one independent source request and one MISO level on every tick. An unaccepted request is forgotten unless the caller presents it again. The wrapper is new. The pin word is the four bits of request, ready, MISO and completion in decreasing significance. Only the word `1010` raises the event. This is a fabric-edge trigger, regardless of whether the serial interface is sampling that MISO bit.

The first eligibility invocation reached normal temporary RTL cleanup and was interrupted by a local permission error removing an empty directory. Repeat invocations ignored temporary directory cleanup errors on this host. They used the same v0.13.0 source bytes and frozen inputs. No alternate controller or configuration was tried. A second full eligibility run additionally checked every reachable projected source state and each of its four physical input choices. Icarus followed a shortest prefix to each such source and sampled the control state, four connector pins and next state. The control tag uses the master's ready, done, receive bit count, leading edge, remaining clock edges and clock divider. It omits received data, transmit data and output shift registers. Replacing request with MISO at the transmit enable failed the comparison as intended.

The frozen trial is a control and stimulus eligibility check. This is independent simulation using paths from the imported model. It cannot prove arbitrary RTL import, unsampled reset pulses, board timing or protocol compliance.
