# Source scope and modifications

This standalone candidate derives from the existing GML 2.0 engineering research platform. It starts a separate history; it is not a fork or clone containing the original private Git objects.

| Area | Treatment |
| --- | --- |
| Archive, clock/replay, label queue and factor exploration | Selected original synthetic-only modules retained |
| Synthetic universe | Instrument labels replaced with SIM00–SIM21; all input generated in memory |
| Evaluation | Original module; shared hashing and invariant checks extracted to a small dependency-free utility |
| Tests | 25 adapted existing synthetic regressions; 3 added public-candidate integration tests |
| Demo | New offline composition of archive, replay, factors, separate target maturity, and scorer |
| Rights/calendar and market-specific rules | Excluded |
| OMS, brokerage, private risk settings, real-data and model research modules | Excluded |
| Original reports, trading records, real data, credentials, private archives and history | Excluded |

The original source bytes of the 16 input files matched their original engineering manifest at extraction. That verifies source consistency, not copyright ownership or authorization to redistribute. A source-level review and local restricted-pattern scan were carried out for the selected candidate. No claim of exhaustive security or legal review is made. No third-party packages are bundled or imported; the candidate uses the Python standard library.
