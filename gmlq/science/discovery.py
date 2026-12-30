"""Unsupervised engineering screens. This module cannot read labels or issue orders."""
from dataclasses import asdict, dataclass
from itertools import combinations
from math import isfinite
from statistics import fmean, pstdev

from .common import digest
from .stream import FactorStream, integer, require, session

ATOMS = ("imbalance", "depth_imbalance", "trade_pressure", "order_pressure", "peer_gap")
SESSIONS = ("am", "pm")
RULES = {"minimum_coverage": 0.8, "minimum_samples_per_cell": 3,
         "minimum_sd": 1e-8, "maximum_abs_mean_shift": 0.5,
         "status": "ENGINEERING_ONLY"}


@dataclass(frozen=True)
class Expression:
    op: str
    left: str
    right: str | None = None

    def __post_init__(self):
        require(self.left in ATOMS and (
            (self.op == "raw" and self.right is None)
            or (self.op in ("mean", "difference", "product")
                and self.right in ATOMS and self.left != self.right)), "expression")

    @property
    def key(self):
        return self.left if not self.right else f"{self.op}({self.left},{self.right})"

    def value(self, row):
        if not row["mask"]:
            return None
        x = row[self.left]
        if not self.right:
            return x
        y = row[self.right]
        if x is None or y is None:
            return None
        if self.op == "product":
            return x*y
        if self.op == "difference":
            return (x-y)/2
        return (x+y)/2


def discover():
    """Deterministic grammar with all pairs and no outcome-based optimization."""
    return tuple(Expression("raw", x) for x in ATOMS) + tuple(
        Expression(op, a, b) for a, b in combinations(ATOMS, 2)
        for op in ("mean", "difference", "product")
    )


def _screen(spec, cuts, schedule, width):
    cells, values, lagged, zeros, reversal, seen = {}, [], [], [], [], {}
    # Compare a frozen, strictly earlier value within the same asset/day/session/activity.
    for t, day, rows in cuts:
        period = session(t)
        for asset, row in enumerate(rows):
            cell = asset, day, period
            x = spec.value(row)
            if x is None:
                continue
            require(isfinite(x), "nonfinite factor")
            cells.setdefault(cell, []).append(x)
            values.append(x)
            activity = (row["trade"] != 0, row["order"] != 0)
            key = cell, activity
            old = seen.get(key)
            if old:
                require(old[0] < t, "future donor")
                lagged.append(abs(x - old[1]))
            seen[key] = t, x
            flat = dict(row, trade_pressure=0., order_pressure=0.)
            zeros.append(abs(x - spec.value(flat)))
            inverted = row | {k: -row[k] if row[k] is not None else None for k in ATOMS}
            sign = 1 if spec.op == "product" else -1
            reversal.append(abs(spec.value(inverted) - sign*x))
    failures, coverage, stats = [], [], []
    for day, period, expected in schedule:
        for asset in range(width):
            xs = cells.get((asset, day, period), [])
            key = [asset, day, period]
            coverage.append([*key, len(xs), expected])
            if len(xs) < RULES["minimum_samples_per_cell"] or len(xs)/expected < RULES["minimum_coverage"]:
                failures.append(["coverage", *key])
            elif pstdev(xs) <= RULES["minimum_sd"]:
                failures.append(["frozen", *key])
            stats.append([*key, fmean(xs) if xs else None])
    if any(reversal):
        failures.append(["sign_parity"])
    if not lagged or max(lagged) <= RULES["minimum_sd"]:
        failures.append(["indistinguishable_from_lag"])
    flow = any(k in (spec.left, spec.right) for k in ("trade_pressure", "order_pressure"))
    if flow and not any(zeros):
        failures.append(["flow_ablation_unchanged"])
    return {
        "expression": asdict(spec), "status": "REJECTED" if failures else "SCREENED",
        "counterexamples": failures, "coverage": coverage, "cell_means": stats,
        "observations": len(values), "fingerprint": digest(values),
        "controls": {"max_sign_error": max(reversal, default=None), "lag_pairs": len(lagged),
                     "mean_abs_lag_delta": fmean(lagged) if lagged else None,
                     "flow_zero_delta": fmean(zeros) if zeros else None},
    }


def screen(frames, *, schedule, width=22):
    """Schedule lists (day, session, planned cuts). Missing cells stay in denominators."""
    schedule = [list(item) for item in schedule]
    remaining = {}
    for day, period, n in schedule:
        require(integer(day) and day > 0 and period in SESSIONS and integer(n) and n > 0
                and (day, period) not in remaining, "duplicate or invalid schedule")
        remaining[day, period] = n
    require(remaining, "empty schedule")
    stream = FactorStream(width)
    cuts, prefixes = [], []
    for frame in frames:
        cut = stream.push(frame)
        day, t = frame["day"], cut["t"]
        key = day, session(t)
        require(remaining.get(key, 0) > 0, "unscheduled cut")
        remaining[key] -= 1
        cuts.append((t, day, cut["rows"]))
        prefixes.append(frame.get("prefix"))
    body = {
        "source_prefixes": digest(prefixes),
        "identities": [list(pair) for pair in stream.identities] if stream.identities else None,
        "schedule": schedule, "width": width, "rules": dict(RULES), "input": digest(cuts),
        "candidates": {s.key: _screen(s, cuts, schedule, width) for s in discover()},
    }
    return body | {"id": digest(body)}


def monitor(baseline, current):
    """A later engineering audit can invalidate, never promote or reactivate."""
    for report in (baseline, current):
        require(report["id"] == digest({k: v for k, v in report.items() if k != "id"})
                and report["rules"] == RULES, "report changed")
    require(baseline["width"] == current["width"]
            and (current["identities"] is None or baseline["identities"] == current["identities"])
            and max(r[0] for r in baseline["schedule"]) < min(r[0] for r in current["schedule"]),
            "non-comparable periods")
    changes = {}
    for expr in discover():
        name = expr.key
        a, b = baseline["candidates"][name], current["candidates"][name]
        if a["status"] != "SCREENED":
            continue
        failures = list(b["counterexamples"])
        history = {}
        for asset, day, period, mean in a["cell_means"]:
            history.setdefault((asset, period), []).append(mean)
        present = set()
        for asset, day, period, mean in b["cell_means"]:
            key = (asset, period)
            present.add(key)
            if key not in history:
                failures.append(["new_period", asset, day, period])
            elif mean is not None and abs(mean - fmean(history[key])) > RULES["maximum_abs_mean_shift"]:
                failures.append(["mean_shift", asset, day, period])
        failures.extend(["lost_period", *key] for key in sorted(history.keys()-present))
        changes[name] = {
            "status": "WITHDRAWN" if failures else "SCREENED", "counterexamples": failures,
            "next": "REVISE_AND_REREGISTER" if failures else "AWAIT_INDEPENDENT_REVIEW",
        }
    return {"baseline": baseline["id"], "current": current["id"], "changes": changes}


def lifecycle(baseline, reviews):
    """Replay ordered observations against a fixed baseline. Withdrawal is absorbing."""
    history = []
    last = max(r[0] for r in baseline["schedule"])
    parent = baseline["id"]
    states = {}
    for review in reviews:
        require(min(r[0] for r in review["schedule"]) > last, "review overlap")
        result = monitor(baseline, review)
        applied = {}
        for name, change in result["changes"].items():
            if name not in states or states[name]["status"] != "WITHDRAWN":
                applied[name] = states[name] = change
        event = {"parent": parent, "report": review["id"], "applied": applied}
        parent = digest(event)
        history.append(event)
        last = max(r[0] for r in review["schedule"])
    require(history, "review missing")
    return {"head": parent, "history": history, "states": states}
