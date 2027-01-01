"""One prespecified card across repeated synthetic paths of the same design."""

import json
import math
from statistics import mean

from .synthetic import SCENARIOS

# 0.25 minus squared error of a 0.55 / 0.45 binary forecast.
_LOW, _HIGH = -.0525, .0475
_ALPHA = .05
_WINDOWS = {"early": (1, 3), "day5": (5, 5), "late": (6, 10)}


def _gain(window, span):
    if (window["start"], window["end"]) != span:
        raise ValueError("incompatible session windows")
    x = window["mean_gain"]
    if window["status"] in ("partial", "unavailable") and x is None:
        return None
    if (window["status"] != "complete" or window["days"] != span[1] - span[0] + 1
            or type(x) not in (int, float) or not _LOW - 1e-12 <= x <= _HIGH + 1e-12):
        raise ValueError("invalid complete window or out-of-range Brier gain")
    return min(_HIGH, max(_LOW, x))


def _endpoint(values, total, lo, hi, independent):
    missing = total - len(values)
    # Missing paths contribute both extremal outcomes, even for partial windows.
    known = math.fsum(values)
    lower = (known + missing * lo) / total
    upper = (known + missing * hi) / total
    interval = None
    if independent:
        radius = (hi - lo) * math.sqrt(math.log(2 * 4 / _ALPHA) / (2 * total))
        interval = [max(lo, lower - radius), min(hi, upper + radius)]
    return dict(observed=len(values), missing=missing,
                mean_observed=mean(values) if values else None,
                imputed_range=[lower, upper], interval=interval)


def cohort(summaries: list[dict], card_id: str, *, independent: bool = False) -> dict:
    """Summarize all planned paths, including failed or absent registrations.

    Supply all fixed-design synthetic runs without selection or optional stopping.
    Only an explicit independence declaration enables simultaneous two-sided
    Hoeffding intervals for the four endpoints of this single card. The sample
    size is the number of paths, never the number of symbols, days or events.
    """
    if not summaries or not isinstance(card_id, str) or not card_id or type(independent) is not bool:
        raise ValueError("expected paths, card id and boolean independence declaration")
    design = {k: summaries[0][k] for k in ("scenario", "mode", "days", "design_hash")}
    if (design["scenario"] not in SCENARIOS or design["mode"] not in ("offline", "exchange")
            or type(design["days"]) is not int or design["days"] < 1
            or not isinstance(design["design_hash"], str) or not design["design_hash"]):
        raise ValueError("invalid synthetic path design")
    seeds, frozen, registered = set(), None, 0
    values = {k: [] for k in (*_WINDOWS, "early_minus_late")}
    for run in summaries:
        seed = run["seed"]
        if type(seed) is not int or seed < 0 or seed in seeds:
            raise ValueError("expected distinct nonnegative integer seeds")
        seeds.add(seed)
        if any(run[k] != v or type(run[k]) is not type(v) for k, v in design.items()):
            raise ValueError("paths must share the same design")
        matches = [c for c in run["cards"] if c["id"] == card_id]
        if not matches:
            continue
        if len(matches) != 1:
            raise ValueError("duplicate card on one path")
        card = matches[0]
        t0 = card["clocks"]["T0"]
        if (not isinstance(card["rule"], dict) or type(t0["day"]) is not int
                or type(t0["t"]) is not int):
            raise ValueError("invalid rule or origin")
        key = (json.dumps(card["rule"], sort_keys=True, allow_nan=False), t0["day"], t0["t"])
        if frozen is not None and key != frozen:
            raise ValueError("rule or replay origin changed")
        frozen = key
        registered += 1
        gains = {k: _gain(card["lifetime"][k], span) for k, span in _WINDOWS.items()}
        if gains["early"] is not None and gains["late"] is not None:
            gains["early_minus_late"] = gains["early"] - gains["late"]
        for k, v in gains.items():
            if v is not None:
                values[k].append(v)

    total = len(summaries)
    endpoints = {}
    for k, sample in values.items():
        lo, hi = (_LOW, _HIGH) if k in _WINDOWS else (-.1, .1)
        endpoints[k] = _endpoint(sample, total, lo, hi, independent)
    return dict(**design, card_id=card_id, paths=total, registered=registered,
                unregistered=total - registered, independent=independent,
                family_alpha=_ALPHA if independent else None, endpoints=endpoints,
                warnings=[
                    "Synthetic paths only. Distinct seeds do not establish independence.",
                    "Observed means omit missing paths. Bounds retain every supplied path.",
                    "Intervals require a prespecified card, independent paths, fixed sample size "
                    "and no outcome-based selection. No adjustment across cards or scenarios.",
                ])
