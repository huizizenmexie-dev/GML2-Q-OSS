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

The original source bytes of the 16 input files matched their original engineering manifest at extraction. That verifies source consistency, not copyright ownership or authorization to redistribute. A source-level review and local restricted-pattern scan were carried out for the selected candidate. No claim of exhaustive security or legal review is made. No third-party packages are bundled. The original core uses the Python standard library.

## 0.2.0 addition

The observation prototype adds a separately generated synthetic tape, a bounded hypothesis language, a forward controller, file-based peer interfaces, scoring, local reports and tests. The original data hub, evaluation, science and demo modules retain their 0.1.0 contents. No original private hypotheses, market records, model logs, research outputs or external model software are redistributed. The new synthetic response schedules are intentionally planted test cases. The bundled viewer template is part of this repository. Its controls replay offline sample outputs, never a live feed.

## 0.3.0 addition

The new gmlq.observe package adds an optional NumPy and PyArrow adapter for authorized local Parquet files, an explicit model transport and mailbox helper, a bounded rule interpreter, a multi-round controller, replay verification and synthetic integration tests. The public tree excludes the original remote data client, data access configuration, instrument selection, actual observations and case results. This adapter implements the documented format and does not guarantee equivalence with every historical vendor export. No live model endpoint is configured. The synthetic demo makes no external requests.
