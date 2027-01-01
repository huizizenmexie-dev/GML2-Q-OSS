# Prototype acceptance notes

Based on the GML2-Q-OSS public tree at commit `b5e27bedb33f19bc54a22f4e0699584c879e3b03`. The original files were checked against the project's SHA256SUMS. The original demo and tests remain in place.

## Run from the repository root

```sh
python -m unittest discover -s tests -v
python -m gmlq.demo
python -m gmlq.research run --scenario burst --out runs/acceptance
python -m gmlq.research verify runs/acceptance
python -m gmlq.research.showcase runs/example.html
```

Use fresh paths. Verification recomputes the ledger, all score files and the report in a temporary directory. Save your original manifest separately. A rewritten, internally consistent external response history cannot be authenticated by its own manifest.

## Controls on the synthetic fixture

Five scenarios have identical first three days per seed. Each uses 22 fictitious instruments, 10 cuts per day and 4 non-overlapping 60-second forecast origins per instrument per day. The generator rotates a missed book at cut 5. This invalidates its preceding forecast endpoint and the new forecast at that cut. Discovery always uses only 12 instruments. Holdout paths share a simulated environment, so separate instrument IDs alone do not establish statistical independence.

| Scenario | Planted sign agreement after discovery | Default seed 17 observation |
| --- | --- | --- |
| burst | 92% for ages 1–4, then 50% | Early gain fades by age 5 |
| persistent | 92% throughout | Gain persists into the second week |
| recurrent | As burst, with 92% returning for ages 12–17 | Gain returns in the follow-up window |
| null | 50% throughout | Rejected on development, still tracked in shadow |
| reversal | 92% for ages 1–4, then 8% | Second-week Brier score below baseline |

The generator uses independent random draws conditional on the planted state. These are controls on the simulator, with no external market evidence. The fixed default threshold and directional probability are demonstration choices. Real research requires separate calibration, stronger conditional baselines and a genuinely unused test period.

## Results and limitations

With seed 17 and the burst scenario, the shadow gain is +0.03250 for ages 1–5 and approximately −0.00308 for ages 6–10. After delivery the same 980 eligible observations give approximately −0.00260 for the original rule and −0.04041 for the stronger fitted factor. Higher confidence after the planted effect ends makes calibration worse. These values are differences in Brier loss. They are not returns.

In development, a single weak day could dominate the original negative-gain label. The current diagnostic uses the five-day late mean to flag underperformance and separately shows day 5. A second check used seeds 101 through 110 inclusive with the default 33 sessions. All 10 null trials failed the development gate. All 10 persistent paths retained gain, all 10 inverted paths fell below baseline. In 9 of 10 burst paths and 9 of 10 recurrent paths the expected descriptive label appeared. The remaining path in each group fell below the negative threshold in week two. The scenarios share random draws within each seed. These checks illustrate sampling noise and do not estimate market accuracy.

Reproduce the second check from the project root in Python.

```python
from collections import Counter
from gmlq.research.agents import Local
from gmlq.research.engine import Design, experiment
from gmlq.research.synthetic import SCENARIOS

for scenario in SCENARIOS:
    results = [experiment(Design(scenario=scenario, seed=i), Local())
               for i in range(101, 111)]
    print(scenario, Counter((c["status"], c["lifetime"]["pattern"])
                            for r in results for c in r["cards"]))
```

## Boundaries

The replay deliberately pauses at peer requests. Changing the delay grid shifts the assessment of one fixed rule. Changing the simulated mining and delivery lags changes actual eligibility of the final version. The engine never substitutes real broker time or live execution. Conditional state groups, the placebo and single-path patterns are diagnostic. State selection, candidate search and repeated trials require an independent design before making any inferential claims.
