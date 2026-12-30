"""An end-to-end example on deterministic synthetic events only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import Counter

from ._common import digest
from .datahub import encode, fixture, seal, verify, load, replay, Labels
from .evaluation import staged_scores
from .science import FactorStream
from .science.discovery import screen

HORIZONS = (1000, 5000, 10000)


def run(seed=391508, seconds=60):
    """Run the fixture in a fresh temporary directory; no downloads or live trades."""
    with TemporaryDirectory(prefix="gmlq-demo-") as tmp:
        store = Path(tmp)
        archive = seal(store, map(encode, fixture(1, seconds, seed)))
        if verify(store, archive["version"]) != archive:
            raise RuntimeError("archive verification failed")
        frames = list(replay(load(store, archive["version"])))
        stream, maturity = FactorStream(), Labels(HORIZONS)
        predictions, labels = [], []
        for frame in frames:
            # All features are available at this frame; targets are separately matured.
            features = stream.push(frame)
            labels.extend(maturity.push(frame))
            p = [None if not row["mask"] else 500 + round(200 * row["imbalance"])
                 for row in features["rows"]]
            for horizon in HORIZONS:
                record = dict(day=frame["day"], t=frame["t"], horizon=horizon,
                              prefix=frame["prefix"], p=p, features=digest(features))
                predictions.append(record | {"seal": digest(record)})
        scores = staged_scores(predictions, labels, pending=maturity.pending())
        research = screen(frames, schedule=[(1, "am", len(frames))])
        return dict(mode="synthetic-only", seed=seed, seconds=seconds,
                    archive_rows=archive["rows"], eligible_frames=len(frames),
                    opportunities=sum(x["plan"] for x in scores),
                    mature_scored=sum(x["valid"] for x in scores),
                    reasons=dict(sum((Counter(x["reasons"]) for x in scores), Counter())),
                    scores=[{k: x[k] for k in ("horizon", "plan", "valid", "brier", "ece")} for x in scores],
                    screen_status=dict(Counter(x["status"] for x in research["candidates"].values())),
                    release=False)


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False))
