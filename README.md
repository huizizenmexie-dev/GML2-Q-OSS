# GML2-Q-OSS — synthetic market research toolkit

**Version 0.1.0.** A standalone open-source toolkit derived from GML 2.0's causal replay and research-evaluation modules. It is intended to help researchers test event-time correctness, missing-data handling, and reproducibility without acquiring proprietary market data or connecting to a brokerage.

## What it includes

- Three synthetic streams (quote snapshots, order notices, trade notices), with explicit event, receipt, release and publication times; 22 anonymous synthetic instrument IDs.
- A content-addressed archive with input validation, revision history, traceability, integrity verification and deterministic replays.
- Publication-time rolling windows, causal factor projections and controlled exploratory factor screens.
- A separate label maturity queue and evaluation that preserves abstention, missing endpoints and right censoring. Frozen bounded-root comparisons use simultaneous Hoeffding intervals under the stated independence assumption.
- Reference code and automated regression tests for clock barriers, corrupted inputs, idempotency, delayed corrections, missingness, forecast maturity and attribution reconciliation.

It is **not** a profitable trading strategy, broker interface, live execution engine, trainable model, or a release of the complete original research archive. No real quote records, raw fills, model-call logs, accounts, credentials, third-party packages, or original Git history are included. The evaluation rules do not establish real market performance and never authorize trading.

## Quick start

Python 3.11 or later; standard library only. Tested on Python 3.12. No API key, data download, installed dependencies or network connection is needed.

From the extracted project root:

```sh
python -m gmlq.demo
python -m unittest discover -s tests -v
```

The demo generates fictitious events from a fixed seed in a new temporary directory, seals and verifies the archive, creates public-time frames, computes features, freezes illustrative arithmetic predictions, then scores only matured labels. It is deleted when the temporary directory closes. Example results on the default fixture: 3,401 input events, 61 frames, 4,026 planned asset/horizon prediction slots, 3,578 valid scored slots. The 448 other slots have explicit missingness or censoring reasons. These are synthetic engineering outputs, not live observations or performance forecasts.

## Design

```text
synthetic generator → validation → hash-bound archive → replay cuts
                                                    ├── as-of features → frozen forecast
                                                    └── maturity queue → released label
                                  frozen forecast + released label → bounded evaluation
```

| Component | Location |
| --- | --- |
| Wire-format validation and deterministic fixture | `gmlq/datahub/schema.py` |
| Archive, trace and verification | `gmlq/datahub/archive.py` |
| Replay clocks and revision handling | `gmlq/datahub/tape.py` |
| Rolling windows and mature labels | `gmlq/datahub/derived.py` |
| Feature and exploration interfaces | `gmlq/science/` |
| Bounded comparison, prediction scoring and arithmetic attribution | `gmlq/evaluation.py` |
| Integrated example | `gmlq/demo.py` |

All supplied input is artificial. The generator's timing and market mechanics are simplified, not an exchange specification. Factor screens are development hypotheses; absence of measured failure is not evidence of generalizability. Independent root assumptions must be justified by the experimenter, and evaluation strength, economic results, and actual risk are separate.

## Development and contributions

See [CONTRIBUTING.md](CONTRIBUTING.md). For this candidate, first work is reproducing the local demo, documenting input and output definitions, adding edge-case regressions, and improving independent validation, not requesting market or brokerage credentials.

## License and provenance

The code in this candidate is derived from the owner's original GML 2.0 engineering modules, with selected integration changes documented in [SOURCE_SCOPE.md](SOURCE_SCOPE.md). It does not include redistributed third-party package code or data. The selected code is released under the MIT License. See [LICENSE](LICENSE).
