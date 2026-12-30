"""Derived features at observation time and a separate maturity queue for labels."""
from heapq import heappop, heappush

from .schema import ASSETS, SCHEMA, require, session, uint

TOTALS = ("trade", "order", "amount", "volume", "trade_count", "order_count",
          "trade_revision", "order_revision", "volume_revision", "amount_revision")


def _check(frame, last):
    t = frame["t"]
    require(uint(t) and t > last and frame["source"] == SCHEMA and
            frame["session_start"] == session(t)[0], "FRAME")
    require(tuple(r["code"] for r in frame["rows"]) == ASSETS, "UNIVERSE")
    for r in frame["rows"]:
        require(type(r["mask"]) is bool and (not r["mask"] or
                (0 < r["bid"] < r["ask"] and 0 <= r["stamp"] <= r["published"] <= t
                 and 1000 <= r["age"] == t-r["stamp"] <= 6000)), "BOOK")
    return t


def _scales(values):
    values = tuple(values)
    require(values and all(uint(v, 1, 86_400_000) for v in values)
            and len(set(values)) == len(values), "SCALES")
    return tuple(sorted(values))


def windows(frames, spans=(30_000, 60_000, 300_000), step_ms=1000):
    """Rolling publication-time sums on an unbroken fixed grid, (t-span, t]."""
    scales = _scales(spans)
    require(uint(step_ms, 1) and all(v % step_ms == 0 for v in scales), "ALIGNMENT")
    last = -1
    part = None
    for frame in frames:
        t = _check(frame, last)
        if part != frame["session_start"]:
            part = frame["session_start"]
            start = t
            # Prefix counters and immutable samples let different scales share the same history.
            running = [[0]*(len(TOTALS)+2) for _ in ASSETS]
            history = {}
        elif t == session(t)[1]-1 and 0 < t-last < step_ms:
            last = t
            yield dict(t=t, day=frame["day"], prefix=frame["prefix"], partial=True,
                       scales={span: None for span in scales})
            continue
        else:
            require(t == last + step_ms, "DISCONTINUOUS_GRID")
        last = t
        rows = frame["rows"]
        for row, sums in zip(rows, running):
            for k, name in enumerate(TOTALS):
                sums[k] += row[name]
            sums[-1] += int(not row["mask"])
            sums[-2] += int(any(m["interrupted"] for m in row["marks"].values()))
        history[t] = (tuple(tuple(x) for x in running), frame["prefix"])
        scales_out = {}
        for span in scales:
            boundary = t-span
            if boundary < start:
                scales_out[span] = None
                continue
            base, prefix = history[boundary]
            features = []
            for row, now, prev in zip(rows, running, base):
                fields = {k: now[j]-prev[j] for j, k in enumerate(TOTALS)}
                fields.update(code=row["code"], interrupted_cells=now[-2]-prev[-2],
                              missing_books=now[-1]-prev[-1],
                              mid_x2=row["bid"]+row["ask"] if row["mask"] else None,
                              spread=row["ask"]-row["bid"] if row["mask"] else None)
                features.append(fields)
            scales_out[span] = dict(rows=features, left_prefix=prefix, feed_complete=None)
        history.pop(t-scales[-1], None)
        yield dict(t=t, day=frame["day"], prefix=frame["prefix"], partial=False, scales=scales_out)


class Labels:
    """Never access a future tape. Only exact public endpoints yield a numeric change."""
    def __init__(self, horizons=(30_000, 150_000, 300_000)):
        self.horizons = _scales(horizons)
        self._queue = []
        self._last = -1

    def push(self, frame, *, issue=True):
        t = _check(frame, self._last)
        require(type(issue) is bool, "ISSUE")
        self._last = t
        levels = tuple(r["bid"] + r["ask"] if r["mask"] else None for r in frame["rows"])
        released = []
        while self._queue and self._queue[0][0] <= t:
            target, origin, prefix, mids = heappop(self._queue)
            cross = session(origin) != session(t)
            rows = []
            for code, left, right in zip(ASSETS, mids, levels):
                if cross:
                    reason = "SESSION_CROSS"
                elif t != target:
                    reason = "NO_ENDPOINT"
                elif left is None:
                    reason = "NO_START"
                elif right is None:
                    reason = "NO_END"
                else:
                    reason = "OK"
                rows.append(dict(code=code, reason=reason,
                                 delta_mid_x2=right-left if reason == "OK" else None))
            released.append(dict(origin=origin, target=target, released=t, rows=rows,
                                 start_prefix=prefix, end_prefix=frame["prefix"]))
        if issue:
            for h in self.horizons:
                heappush(self._queue, (t+h, t, frame["prefix"], levels))
        return released

    def pending(self):
        """Right-censored at the current stopping time. No inferred closing quote."""
        return [dict(origin=t, target=target, start_prefix=p, as_of=self._last)
                for target, t, p, _ in sorted(self._queue)]
