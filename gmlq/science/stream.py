"""Causal features of already published, ordered Q03 cuts. No label dependency."""
from math import fsum

DAY_MS = 86_400_000
MAX_AGE = 6000
FEATURES = (
    "mid", "spread", "imbalance", "depth_imbalance", "microprice",
    "trade", "order", "mid_change", "peer_gap", "trade_pressure", "order_pressure",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def integer(x):
    return type(x) is int and -(1 << 63) <= x < (1 << 63)


def session(t):
    local = t % DAY_MS
    if 0 <= local < 7_200_000:
        return "am"
    if 12_600_000 <= local < 19_620_000:
        return "pm"
    return None


def _row(r, t, prior):
    require(type(r) is dict and type(r.get("mask")) is bool, "mask")
    if not r["mask"]:
        return dict.fromkeys(FEATURES) | dict(mask=False, published=None, stamp=None, version=None, age=None), None
    stamp, age, v, bid, ask, trade, order = (
        r.get(k) for k in ("stamp", "age", "version", "bid", "ask", "trade", "order")
    )
    require(all(map(integer, (stamp, age, v, bid, ask, trade, order))), "numeric fields")
    require(0 <= stamp <= t and 1000 <= t - stamp == age <= MAX_AGE
            and session(stamp) == session(t) and stamp // DAY_MS == t // DAY_MS, "time fence")
    published = r.get("published", stamp + 1000)
    require(integer(published) and stamp + 1000 <= published <= t, "quote publication")
    if "marks" in r:
        marks = r["marks"]
        require(type(marks) is dict and set(marks) == {"quote", "trade", "order"}, "marks")
        for name, mark in marks.items():
            require(type(mark) is dict, "watermark")
            a, p = mark.get("stamp"), mark.get("published")
            lag = 1000 if name == "quote" else 10
            require(integer(a) and integer(p) and (
                (a == p == -1 and name != "quote" and r[name] == 0) or
                (0 <= a <= p-lag and p <= t and session(a) == session(t)
                 and a // DAY_MS == t // DAY_MS)), "future stream")
    require(0 < bid < ask and v >= 0, "invalid spread or version")
    sides = r.get("bids"), r.get("asks")
    for side in sides:
        require(type(side) in (tuple, list) and len(side) == 10
                and all(integer(q) and q >= 0 for q in side) and side[0] > 0, "depth")
    bids, asks = map(tuple, sides)
    quote = (stamp, bid, ask, bids, asks)
    change = None
    mid = (bid + ask) / 2
    if prior:
        version, previous, old_mid = prior
        require(v >= version and stamp >= previous[0], "backwards publication")
        if version == v:
            require(quote == previous, "quote changed without a new publication")
        else:
            change = mid - old_mid
    b, a = bids[0], asks[0]
    B, A = sum(bids), sum(asks)
    row = dict(
        mask=True, published=published, stamp=stamp, version=v, age=age,
        mid=mid, spread=ask - bid, imbalance=(b-a)/(b+a),
        depth_imbalance=(B-A)/(B+A), microprice=(ask*b+bid*a)/(a+b),
        trade=trade, order=order, mid_change=change, peer_gap=None,
        trade_pressure=trade/(abs(trade)+B+A), order_pressure=order/(abs(order)+B+A),
    )
    return row, (v, quote, mid)


class FactorStream:
    """One ordered cut at a time. A rejected cut cannot partially advance state."""

    def __init__(self, width=22):
        require(integer(width) and 1 <= width <= 4096, "width")
        self.width = width
        self._previous = [None] * width
        self._t = -1
        self._day = 0
        self._identities = None

    @property
    def identities(self):
        return self._identities

    def push(self, frame):
        require(type(frame) is dict, "frame")
        t, day, rows = (frame.get(k) for k in ("t", "day", "rows"))
        require(integer(t) and t > self._t and integer(day) and day == t // DAY_MS + 1
                and session(t) is not None,
                "ordered cuts")
        require(type(rows) in (list, tuple) and len(rows) == self.width, "asset count")
        identities = tuple((r.get("i"), r.get("code")) for r in rows if type(r) is dict)
        require(self._identities is None or self._identities == identities, "asset drift")
        require(all((i is None or (integer(i) and i >= 0))
                    and (c is None or (type(c) is str and 1 <= len(c) <= 32))
                    for i, c in identities), "asset schema")
        for column in zip(*identities):
            require(all(x is None for x in column) or
                    (None not in column and len(set(column)) == self.width), "asset identity")
        restart = day != self._day or t - self._t > MAX_AGE
        output, history = [], []
        for row, previous in zip(rows, self._previous, strict=True):
            values, state = _row(row, t, None if restart else previous)
            # Preserve explicit wire identity for consumers that prohibit relabeling.
            if "code" in row:
                values["code"] = row["code"]
            output.append(values)
            history.append(state)
        valid = [r for r in output if r["mask"]]
        if len(valid) > 1:
            total = fsum(r["imbalance"] for r in valid)
            for r in valid:
                r["peer_gap"] = r["imbalance"] - (total-r["imbalance"])/(len(valid)-1)
        self._t, self._day, self._previous = t, day, history
        self._identities = identities
        return {"t": t, "rows": output}


def factors(frames, width=22):
    stream = FactorStream(width)
    return [stream.push(frame) for frame in frames]
