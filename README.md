# GML2-Q-OSS · Observation-led market research

**v0.3.0 · 研究原型**　[交给 grokBot 的任务书](GROKBOT.md) · [三流输入](docs/FEED.zh-CN.md) · [模型接入](docs/PEER.zh-CN.md) · [验证规则](docs/VALIDATION-DSL.zh-CN.md)

新入口 `gmlq.observe` 支持自有模型逐帧盲观察、冻结猜想、按后续日期做配对验证、条件式因子挖掘、独立留出检验和多轮重放。每轮使用新日期。猜想允许弃权，样本不足不会触发挖掘。默认只演示合成数据，公开包不含行情、凭据或模型日志。

```sh
python -m gmlq.observe demo --out runs/check
python -m gmlq.observe verify --out runs/check
```

The two offline rounds exercise a pass through mining and holdout, then a rejected hypothesis. For a real run, use authorized local Parquet inputs or precomputed frames, and explicitly select a private mailbox or a compatible chat endpoint. Only the Parquet adapter needs NumPy and PyArrow. All supplied fixtures are artificial. The screen is exploratory and the miner is limited to binary event indicators. No execution or brokerage integration is included.

## Earlier synthetic experiments

[中文研究框架与运行手册](docs/RESEARCH.zh-CN.md) · [Astra / GrokBot 接入协议](docs/EXCHANGE.zh-CN.md) · [Regression notes](docs/VALIDATION.md)

### Synthetic observation-to-factor prototype

Run a complete offline trial from the project root with Python 3.11+.

```sh
python -m gmlq.research
```

Open the printed path to read the local Chinese report. To try five scenarios interactively, build a self-contained HTML walkthrough with the next command and open it in a browser.

```sh
python -m gmlq.research.showcase runs/walkthrough.html
```

An observer sees one published cut at a time. The first registration freezes the rule and opens a parallel blind record. Later development sessions test it against a constant and a rotated negative control. Only a pass reaches the miner. New factors earn forward scores after freezing, with delivery tracked separately. Compare the **same** reference rule at six simulated delays, including failed trials. All scenarios use artificial prices, clocks and effects.

The offline peers are small deterministic programs. External observers and miners can implement the optional JSON [file protocol](docs/EXCHANGE.zh-CN.md). Role names identify interfaces only. This older gmlq.research entry point runs offline. These summaries are exploratory diagnostics and cannot certify market effects.

```sh
python -m gmlq.research run --scenario recurrent --out runs/study-a
python -m gmlq.research verify runs/study-a
python -m gmlq.research run --scenario recurrent --seed 18 --out runs/study-b
python -m gmlq.research cohort runs/study-a runs/study-b
```

Use new output paths for new trials. Keep local runs and mailboxes outside tracked source. The earlier demo remains available below.

## Synthetic data hub

- Three synthetic streams (quote snapshots, order notices, trade notices), with explicit event, receipt, release and publication times; 22 anonymous synthetic instrument IDs.
- A content-addressed archive with input validation, revision history, traceability, integrity verification and deterministic replays.
- Publication-time rolling windows, causal factor projections and controlled exploratory factor screens.
- A separate label maturity queue and evaluation that preserves abstention, missing endpoints and right censoring. Frozen bounded-root comparisons use simultaneous Hoeffding intervals under the stated independence assumption.
- Reference code and automated regression tests for clock barriers, corrupted inputs, idempotency, delayed corrections, missingness, forecast maturity and attribution reconciliation.

It is **not** a profitable trading strategy, broker interface, live execution engine, trainable model, or a release of the complete original research archive. No real quote records, raw fills, model-call logs, accounts, credentials, third-party packages, or original Git history are included. The evaluation rules do not establish real market performance and never authorize trading.

## Original data hub demo

Python 3.11 or later; standard library only. Tested on Python 3.12. No API key, data download, installed dependencies or network connection is needed.

From the extracted project root:

```sh
python -m gmlq.demo
python -m unittest discover -s tests -v
```

The demo generates fictitious events from a fixed seed in a new temporary directory, seals and verifies the archive, creates public-time frames, computes features, freezes illustrative arithmetic predictions, then scores only matured labels. It is deleted when the temporary directory closes. Example results on the default fixture: 3,401 input events, 61 frames, 4,026 planned asset/horizon prediction slots, 3,578 valid scored slots. The 448 other slots have explicit missingness or censoring reasons. These are synthetic engineering outputs, not live observations or performance forecasts.

## Data hub design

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
| Forward trial, peer protocol, lifetime and audit | `gmlq/research/` |
| Model-driven rounds, validation and data adapters | `gmlq/observe/` |
| Integrated example | `gmlq/demo.py` |

All supplied input is artificial. The generator's timing and market mechanics are simplified, not an exchange specification. Factor screens are development hypotheses; absence of measured failure is not evidence of generalizability. Independent root assumptions must be justified by the experimenter, and evaluation strength, economic results, and actual risk are separate.

## Development and contributions

See [CONTRIBUTING.md](CONTRIBUTING.md). For this candidate, first work is reproducing the local demo, documenting input and output definitions, adding edge-case regressions, and improving independent validation, not requesting market or brokerage credentials.

## License and provenance

The code in this candidate is derived from the owner's original GML 2.0 engineering modules, with selected integration changes documented in [SOURCE_SCOPE.md](SOURCE_SCOPE.md). It does not include redistributed third-party package code or data. The selected code is released under the MIT License. See [LICENSE](LICENSE).
