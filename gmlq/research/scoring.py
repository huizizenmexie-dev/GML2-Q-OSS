"""Issue forecasts without outcomes, then match only exact published endpoints."""
from collections import Counter
from statistics import mean

from .._common import check, digest
from .protocol import DEV_SIZE, FACTORS, gain, predict, state

HORIZON = 60_000
MIN_PAIRS = 12
VALIDATE_DAYS = 3


def issue(card, frame, observations, development):
    """The deterministic negative control permutes forecasts before seeing y."""
    dev = observations[:DEV_SIZE] if development else []
    blind = observations[DEV_SIZE:]
    rule = card["rule"]
    rows = []
    for obs in dev + blind:
        dev_slot = len(rows) < len(dev)
        probs = {"reference": predict(obs, rule)}
        if not dev_slot and "T2" in card["clocks"]:
            probs["frozen"] = predict(obs, rule, card["factor"])
            if "T3" in card["clocks"]:
                probs["final"] = probs["frozen"]
        rows.append(dict(code=obs["code"], phase=state(obs), dev=dev_slot, p=probs))
    eligible = [r for r in rows[:len(dev)] if r["p"]["reference"] is not None]
    if eligible:
        for a, b in zip(eligible, eligible[1:] + eligible[:1]):
            a["p"]["placebo"] = b["p"]["reference"]
    record = dict(id=card["id"], day=frame["day"], origin=frame["t"],
                  prefix=frame["prefix"], rule_pin=card["pin"],
                  factor_pin=card.get("factor_pin"), rows=rows)
    return dict(record, seal=digest(record))


def settle(pending, result):
    check(pending["seal"] == digest({k: v for k, v in pending.items() if k != "seal"}),
          "forecast changed before maturity")
    check(pending["prefix"] == result["start_prefix"] and
          result["origin"] == pending["origin"] and
          result["target"] == result["released"] == pending["origin"] + HORIZON,
          "incorrect maturity")
    labels = {r["code"]: r for r in result["rows"]}
    for row in pending["rows"]:
        end = labels[row["code"]]
        reason = end["reason"]
        if reason == "OK" and row["p"]["reference"] is None:
            reason = "ABSTAIN"
        y = int(end["delta_mid_x2"] > 0) if reason == "OK" else None
        yield dict(row, id=pending["id"], day=pending["day"], origin=pending["origin"],
                   released=result["released"], forecast=pending["seal"], reason=reason, y=y)


def _mean(items):
    return mean(items) if items else None


def daily(rows, day, start, key="reference"):
    valid = [r for r in rows if r["reason"] == "OK"]
    directional = [r for r in valid if r["p"][key] != 500]
    reasons = Counter(r["reason"] for r in rows if r["reason"] != "OK")
    phases = {r["phase"] for r in rows} - {"unknown"}
    return dict(day=day, age=day - start, n=len(valid), plan=len(rows), reasons=dict(reasons),
                phase=next(iter(phases)) if len(phases) == 1 else "unknown",
                gain=_mean([gain(r["p"][key], r["y"]) for r in valid]),
                directional_n=len(directional),
                agreement=_mean([int((r["p"][key] > 500) == r["y"]) for r in directional]))


def validate(dev, delta):
    """The single precommitted development gate. No holdout scores enter."""
    complete = (len(dev) == VALIDATE_DAYS and
                all(d["n"] >= MIN_PAIRS and d["placebo"] is not None for d in dev))
    score = mean(d["gain"] for d in dev) if complete else None
    placebo = mean(d["placebo"] for d in dev) if complete else None
    passed = complete and score > delta and score - placebo > delta
    return dict(status=("PASS" if passed else "FAIL") if complete else "INCOMPLETE",
                mean_gain=score, placebo_gain=placebo, n=sum(d["n"] for d in dev),
                daily=dev.copy())


def mine_grid(rule, history):
    """Re-fit on development rows only. These in-sample values never earn credit."""
    table = {}
    for name, formula in FACTORS.items():
        profile = []
        for pairs in history:
            profile.append(mean(gain(predict(obs, rule, name), y) for obs, y in pairs))
        table[name] = dict(formula=formula, daily=profile, mean_gain=mean(profile))
    return table


def paired(rows):
    """Exactly the same eligible forward observations, event-weighted."""
    pair = [r for r in rows if "final" in r["p"] and r["reason"] == "OK"]
    return dict(n=len(pair), rule_gain=_mean([gain(r["p"]["reference"], r["y"]) for r in pair]),
                factor_gain=_mean([gain(r["p"]["final"], r["y"]) for r in pair]))
