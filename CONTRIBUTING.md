# Contributing

The intended scope is reproducible research engineering with synthetic tests. Do not add live trading connections, private datasets, access tokens, proprietary logs, or paid API requirements to core tests.

1. State the invariant or bug and the scope of input data.
2. Add a small deterministic failing test using fictitious identifiers before changing behavior.
3. Keep timestamps and data availability distinct; preserve missing observations and failed cases.
4. Run both the complete test suite and the offline example listed in the README.
5. Describe changed denominators, assumptions and any unverified claims. Do not infer actual model identity, alpha or profitability from fixture results.

Use isolated, generated inputs for debugging. Report security issues privately to the future public repository's maintainer rather than posting credentials, vulnerable secrets or private artifacts.
