# Security and responsible use

WireWitness is a research preview for local analysis of **trusted RTL and projects**. The compiler invokes native EDA tools and a research toolchain with its own [threat model](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md). Neither the CLI nor the local studio is a sandbox.

- Review the input project, HDL, dependency sources and executable search path before use. A launcher selected by `WIREWITNESS_RUNNER` runs with your privileges.
- Keep the studio on loopback. Close the server after the session. Keep sensitive designs out of hosted pages and public bug reports.
- Treat reports as active HTML. For outside evidence, start with your own trusted checkout and source files. Run the matching replay command in an isolated, resource-limited environment before viewing anything. A bundle manifest is unsigned.
- A proof is conditional on the modeled question. Review clock, reset, input assumptions, supported cells and target timing before connecting any generated monitor. See [proof boundaries](docs/verification.md).

## Report a vulnerability

Use [GitHub private vulnerability reporting](https://github.com/nazeeh111/WireWitness/security/advisories/new) for sensitive problems. Include the affected revision, platform, smallest safe reproduction and observed impact. Exclude secrets, third-party designs and private waveforms. If private reporting is unavailable, open a public issue asking for a private channel without disclosing the problem.

Ordinary incorrect results on nonsensitive examples belong in [Issues](https://github.com/nazeeh111/WireWitness/issues). This project has no long-term support branch or guaranteed response interval.
