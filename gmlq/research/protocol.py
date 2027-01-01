"""Bounded, declarative research instructions. No model-supplied code runs."""
from math import copysign
import re

from .._common import check

FEATURES = ("book", "trade", "order", "flow", "divergence")
FACTORS = {
    "reference": "p = .5 + .05 * s",
    "fixed10": "p = .5 + .10 * s",
    "fixed20": "p = .5 + .20 * s",
    "linear": "p = .5 + .40 * abs(x) * s",
    "threshold": "p = .5 + (.30 if abs(x) >= .4 else .10) * s",
    "joint": "p = .5 + .20 * s + .10 * flow",
    "liquidity": "p = .5 + (.20 if spread <= 2 else .05) * s",
}
TARGET = "mid(t+60000ms) > mid(t)"
DEV_SIZE = 12
ORIGINS = (1, 3, 5, 7)


def fields(row):
    """Quote sizes and net signed flows as known at one cut. No labels."""
    spread = row["ask"] - row["bid"] if row["mask"] else None
    result = dict(code=row["code"], status=row["status"], spread=spread,
                  mid_x2=row["bid"] + row["ask"] if row["mask"] else None,
                  bid_sizes=row["bids"] if row["mask"] else None,
                  ask_sizes=row["asks"] if row["mask"] else None,
                  trade_qty=row["trade"], order_qty=row["order"])
    if not row["mask"]:
        return result | dict.fromkeys(FEATURES)
    b, a = row["bids"][0], row["asks"][0]
    book = (b - a) / (b + a)
    trade = max(-1, min(1, row["trade"] / 500))
    order = max(-1, min(1, row["order"] / 500))
    return result | dict(book=book, trade=trade, order=order,
                         flow=(trade + order) / 2, divergence=(book - trade) / 2)


def predict(obs, rule, factor="reference"):
    """Return probability in thousandths. No event means explicit abstention."""
    x = obs[rule["feature"]]
    if x is None or not x or abs(x) < rule["min_abs"]:
        return None
    if rule["state"] != "any" and rule["state"] != state(obs):
        return None
    if isinstance(factor, dict):
        # A new convex-budget linear factor proposed by the mining peer.
        value = sum(obs[k] * w for k, w in sorted(factor["weights"].items()))
        return 500 + round(value)
    if factor == "joint":
        return 500 + rule["direction"] * int(copysign(200, x)) + round(100 * obs["flow"])
    steps = {"reference": 50, "fixed10": 100, "fixed20": 200,
             "linear": round(400 * abs(x)), "threshold": 300 if abs(x) >= .4 else 100,
             "joint": "p = .5 + .20 * s + .10 * flow",
    "liquidity": 200 if obs["spread"] <= 2 else 50}
    return 500 + rule["direction"] * int(copysign(steps[factor], x))


def state(obs):
    if obs["spread"] is None:
        return "unknown"
    return "tight" if obs["spread"] <= 2 else "wide"


def gain(p, y):
    return (250000 - (p - 1000 * y) ** 2) / 1_000_000


def _text(value, limit=500):
    return (type(value) is str and 0 < len(value.strip()) <= len(value) <= limit
            and all(c.isprintable() or c == "\n" for c in value))


def validate_registration(reply):
    check(type(reply) is dict and _text(reply.get("note")), "observer note")
    action = reply.get("action")
    if action in ("observe", "abstain"):
        check(set(reply) == {"action", "note"}, "unexpected observer fields")
        return []
    check(action == "register" and set(reply) == {"action", "note", "cards"},
          "unknown observation response")
    cards = reply["cards"]
    check(type(cards) is list and 1 <= len(cards) <= 3, "register 1 to 3 cards")
    seen = set()
    for c in cards:
        check(type(c) is dict and set(c) == {"id", "claim", "mechanism", "falsifier", "rule"},
              "hypothesis fields")
        check(_text(c["id"], 32) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", c["id"])
              and c["id"].casefold() not in seen, "duplicate or invalid hypothesis id")
        seen.add(c["id"].casefold())
        check(all(_text(c[k]) for k in ("claim", "mechanism", "falsifier")), "missing rationale")
        r = c["rule"]
        check(type(r) is dict and set(r) == {"feature", "direction", "min_abs", "state"}
              and r["feature"] in FEATURES and r["state"] in ("tight", "wide", "any")
              and type(r["direction"]) is int and r["direction"] in (-1, 1)
              and type(r["min_abs"]) in (int, float) and 0 <= r["min_abs"] <= 1, "invalid rule")
    return cards


def validate_mining(reply):
    check(type(reply) is dict and _text(reply.get("reason")), "mining rationale")
    if reply.get("action") == "decline":
        check(set(reply) == {"action", "reason"}, "unexpected decline fields")
        return None
    if reply.get("action") == "compose":
        weights = reply.get("weights")
        check(set(reply) == {"action", "weights", "reason"}
              and type(weights) is dict and weights.keys() <= set(FEATURES)
              and all(type(w) is int for w in weights.values())
              and 0 < sum(abs(w) for w in weights.values()) <= 400, "invalid factor weights")
        return {"weights": weights}
    check(reply.get("action") == "freeze" and set(reply) == {"action", "candidate", "reason"}
          and type(reply["candidate"]) is str and reply["candidate"] in FACTORS,
          "unknown factor response")
    return reply["candidate"]
