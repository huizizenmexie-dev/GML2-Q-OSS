"""Short, planted-response mornings for exercising a research pipeline.

These scenarios are engineering controls. They make no claim about market dynamics.
Each synthetic session starts afresh. Its five non-overlapping 60 s blocks each
have two consecutive 30 s book cuts with the same signed top-level imbalance.
From an odd cut to the next odd cut, the midpoint moves exactly one tick.
Only the first four blocks have an observable 60 s endpoint within the session.
"""

from random import Random

from ..datahub import ASSETS, replay
from ..datahub.schema import DAY, SCHEMA, key, require, uint

STEP_MS = 30_000
CUTS = 10
SCENARIOS = ("burst", "persistent", "recurrent", "null", "reversal")


def _conditions(scenario, day):
    """Return sign agreement probability and half-spread in ticks.

    All paths share three discovery days. Ages 1–4 are days 4–7.
    The null loses predictability immediately without a spread change.
    The reversal flips after age 4, also without a spread change.
    Only in burst/recurrent is the spread an observable context cue.
    """
    if day <= 3 or scenario == "persistent":
        return .92, 1
    if scenario == "null":
        return .50, 1
    if day <= 7 or (scenario == "recurrent" and 15 <= day <= 20):
        return .92, 1
    if scenario == "reversal":
        return .08, 1
    return .50, 2


def _batch(day, cut, mids, pressure, half, rng):
    """Emit synthetic orders, trades and books, all visible by this cut."""
    end = (day - 1) * DAY + cut * STEP_MS
    batch = []
    for i, (mid, bias) in enumerate(zip(mids, pressure)):
        header = dict(source=SCHEMA, i=i, seq=cut, rev=0, prev=None)
        # Independent flow draws, no information from the next price draw.
        for stream, action, offset in (("order", "ADD", 800), ("trade", "EXECUTE", 400)):
            stamp = end - offset
            side = rng.choice((-1, 1))
            price = mid + half * (side if stream == "trade" else -side)
            batch.append(dict(header, stream=stream, action=action, stamp=stamp,
                              received=stamp + 20, released=stamp + 40, published=stamp + 40,
                              side=side, price=price, qty=rng.randint(1, 5) * 100))
        # Rotate a single missed book per day. Its 30 s old predecessor is stale.
        if cut == 5 and i == (day - 1) % len(ASSETS):
            continue
        batch.append(dict(header, stream="quote", action="BOOK", stamp=end - 1000,
                          received=end - 200, released=end - 100, published=end,
                          bid_px=[mid - half - j for j in range(10)],
                          ask_px=[mid + half + j for j in range(10)],
                          bids=[1000 + bias] + [1000] * 9,
                          asks=[1000 - bias] + [1000] * 9))
    yield from sorted(batch, key=lambda e: (e["published"], key(e)))


def events(scenario="burst", seed=17, days=33):
    """Yield schema-valid notices in publication order with no scenario fields."""
    require(scenario in SCENARIOS and uint(seed) and uint(days, 1, 3660), "RESEARCH_FIXTURE")
    rng = Random(seed)
    for day in range(1, days + 1):
        p_match, half = _conditions(scenario, day)
        mids = [1000] * len(ASSETS)
        for cut in range(1, CUTS, 2):
            # (bid size - ask size) / (bid size + ask size) is ±0.30 or ±0.60.
            pressure = [rng.choice((-600, -300, 300, 600)) for _ in ASSETS]
            yield from _batch(day, cut, mids, pressure, half, rng)
            yield from _batch(day, cut + 1, mids, pressure, half, rng)
            # Generate each response only after both books have been published.
            for i, bias in enumerate(pressure):
                sign = 1 if bias > 0 else -1
                mids[i] += sign if rng.random() < p_match else -sign


def frames(scenario="burst", seed=17, days=33):
    """Replay 10 ordinary public cuts per morning, skipping the empty opening tick."""
    for frame in replay(events(scenario, seed, days), step_ms=STEP_MS):
        if frame["t"] != frame["session_start"]:
            yield frame
