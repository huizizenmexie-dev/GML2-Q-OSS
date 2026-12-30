"""Strict synthetic wire format. No source path or arbitrary metadata fields."""
from hashlib import sha256
import json
import random
import re

ASSETS = tuple(f"SIM{i:02d}" for i in range(22))
DAY = 86_400_000
AM_END, PM_START, PM_END = 7_200_000, 12_600_000, 19_620_000
SESSIONS = ((0, AM_END), (PM_START, PM_END))
WIDTH = {"quote": 1000, "trade": 10, "order": 10}
ACTIONS = {"quote": ("BOOK",), "order": ("ADD", "CANCEL"), "trade": ("EXECUTE", "TRADE_CANCEL")}
DEPTH = ("bid_px", "ask_px", "bids", "asks")
FLOW = ("side", "price", "qty")
HEADER = ("source", "i", "stream", "seq", "stamp", "received", "released",
          "published", "rev", "prev", "action")
SCHEMA = "Q.synthetic.v1"


class Blocked(ValueError):
    """Fails closed. Errors use fixed codes and contain no untrusted field values."""


def require(value, reason):
    if not value:
        raise Blocked(reason)


def uint(x, low=0, high=2**63 - 1):
    return type(x) is int and low <= x <= high


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(value):
    return sha256(encode(value)).hexdigest()


def session(t):
    require(uint(t), "CLOCK")
    base = t - t % DAY
    for start, end in SESSIONS:
        if start <= t - base < end:
            return base + start, base + end
    raise Blocked("OUT_OF_SESSION")


def key(e):
    return e["i"], e["stream"], e["seq"]


def validate(e):
    require(type(e) is dict and e.get("source") == SCHEMA, "SOURCE")
    stream = e.get("stream")
    require(type(stream) is str and stream in WIDTH, "STREAM")
    action = e.get("action")
    retract = action == "RETRACT"
    require(retract or action in ACTIONS[stream], "ACTION")
    fields = () if retract else DEPTH if stream == "quote" else FLOW
    require(e.keys() == set(HEADER + fields), "FIELDS")
    require(uint(e["i"], 0, len(ASSETS)-1) and uint(e["seq"]), "IDENTITY")
    require(uint(e["rev"]), "REVISION")
    if e["rev"]:
        require(type(e["prev"]) is str and re.fullmatch("[a-f0-9]{64}", e["prev"]), "PARENT")
    else:
        require(e["prev"] is None and not retract, "INITIAL")
    a, b, c, p = (e[x] for x in ("stamp", "received", "released", "published"))
    require(all(uint(x) for x in (a, b, c, p)) and a <= b <= c, "CLOCK")
    require(a % WIDTH[stream] == 0, "GRID")
    require(p == max(a + WIDTH[stream], c), "VISIBILITY")
    require(session(a) == session(p), "SESSION_CROSS")
    if retract:
        return
    if stream == "quote":
        for field in DEPTH:
            values = e[field]
            require(type(values) is list and len(values) == 10 and
                    all(uint(x, 1, 10**12) for x in values), "DEPTH")
        bid, ask = e["bid_px"], e["ask_px"]
        require(bid[0] < ask[0], "CROSSED")
        require(all(bid[k] > bid[k+1] and ask[k] < ask[k+1] for k in range(9)), "LADDER")
    else:
        require(type(e["side"]) is int and e["side"] in (-1, 1), "SIDE")
        require(uint(e["price"], 1, 10**12) and uint(e["qty"], 1, 10**12), "FLOW")


def revise(e, received, released, *, retract=False, **fields):
    """Mint a new notice. The old record and old as-of snapshots remain unchanged."""
    validate(e)
    require(e["action"] != "RETRACT" and set(fields) <= set(DEPTH + FLOW), "REVISION")
    require(uint(received) and uint(released) and received >= e["received"] and
            released > e["published"], "REVISION_TIME")
    out = {k: e[k] for k in HEADER} if retract else {**e, **fields}
    if retract:
        require(not fields, "RETRACTION_FIELDS")
        out["action"] = "RETRACT"
    out.update(received=received, released=released, published=released,
               prev=digest(e), rev=e["rev"] + 1)
    validate(out)
    return {k: v.copy() if type(v) is list else v for k, v in out.items()}


def fixture(days=2, seconds=120, seed=391508):
    """Yield a repeatable asynchronous tape in the synthetic universe order, using a local RNG."""
    require(uint(days, 1, 3660) and uint(seconds, 1, 14220) and uint(seed), "FIXTURE")
    rng = random.Random(seed)
    mids = [1000] * len(ASSETS)
    for day in range(days):
        for sec in range(seconds):
            start = day * DAY + sec * 1000 + (PM_START - AM_END if sec >= 7200 else 0)
            batch = []
            for i in range(len(ASSETS)):
                price = mids[i] = min(1250, max(750, mids[i] + rng.choice((-1, 0, 0, 1))))
                common = dict(source=SCHEMA, i=i, seq=sec, rev=0, prev=None)
                for stream, offset in (("order", 10), ("trade", 50)):
                    if stream == "trade" and rng.random() < .30:
                        continue
                    stamp = start + offset
                    received = stamp + rng.randrange(20, 250)
                    side = rng.choice((-1, 1))
                    action = "EXECUTE" if stream == "trade" else rng.choice(("ADD", "ADD", "CANCEL"))
                    batch.append(dict(common, stream=stream, stamp=stamp, received=received,
                                      released=received, published=received, action=action, side=side,
                                      price=price + (side if stream == "trade" else -side),
                                      qty=100*rng.randint(1, 4)))
                # Thin names, one deterministic gap and per-asset refresh cadences.
                if (i == 16 and sec % 4) or (i == 4 and 31 <= sec < 42) or (
                        i % 5 == 3 and sec % 2) or start + 1000 == session(start)[1]:
                    continue
                received = start + rng.randrange(300, 1000)
                batch.append(dict(common, stream="quote", stamp=start, received=received,
                                  released=received, published=start + 1000, action="BOOK",
                                  bid_px=list(range(price-1, price-11, -1)),
                                  ask_px=list(range(price+1, price+11)),
                                  bids=[100*rng.randint(3, 15) for _ in range(10)],
                                  asks=[100*rng.randint(3, 15) for _ in range(10)]))
            yield from sorted(batch, key=lambda e: (e["published"], key(e)))
