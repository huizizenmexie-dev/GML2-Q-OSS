"""Causal publication groups, fixed clocks, recovery and manual forward playback."""
from hashlib import sha256
from itertools import groupby
from typing import NamedTuple

from .schema import (ASSETS, DAY, WIDTH, DEPTH, SCHEMA, Blocked, digest, encode,
                     fixture, key, require, session, uint, validate)


class Outage(NamedTuple):
    """Known publication-time interruption, [start, end) within one session."""
    i: int
    stream: str  # quote, order, trade or halt
    start: int
    end: int


class Notice(NamedTuple):
    revision: int
    stamp: int
    received: int
    published: int
    fingerprint: str
    action: str
    signed: int
    volume: int
    amount: int


class Chain:
    """One current notice per physical identity in this session, never keyed by business ID."""
    def __init__(self):
        self.part = None
        self.history = {}
        self.last = -1

    def append(self, e):
        validate(e)
        p = e["published"]
        require(p >= self.last, "REVERSE")
        if session(p) != self.part:
            self.part = session(p)
            self.history.clear()
        ident = key(e)
        previous = self.history.get(ident)
        fingerprint = digest(e)
        if previous and previous.fingerprint == fingerprint:
            return previous, None
        if previous:
            require(previous.action != "RETRACT" and e["rev"] == previous.revision + 1
                    and e["prev"] == previous.fingerprint and previous.stamp == e["stamp"]
                    and e["received"] >= previous.received and p > previous.published
                    and e["action"] in (previous.action, "RETRACT"), "BROKEN_CHAIN")
        else:
            require(e["rev"] == 0, "ORPHAN")
        q = e.get("qty", 0)
        volume = q if e["action"] == "EXECUTE" else 0
        sign = {"EXECUTE": 1, "ADD": 1, "CANCEL": -1}.get(e["action"], 0)
        notice = Notice(e["rev"], e["stamp"], e["received"], p, fingerprint,
                        e["action"], sign * e.get("side", 0) * q, volume,
                        e.get("price", 0) * volume)
        self.history[ident] = notice
        self.last = p
        return previous, notice


def _batches(events):
    last = -1
    def publication(e):
        require(type(e) is dict and uint(e.get("published")), "PUBLICATION")
        return e["published"]
    for t, batch in groupby(events, publication):
        require(t > last, "REVERSE")
        yield t, batch
        last = t


def _ordered(batch):
    rows = list(batch)
    for row in rows:
        validate(row)
    return tuple(sorted(rows, key=key))


def groups(events):
    """Controller-side atomic batches. Stable serialization order conveys no priority."""
    for t, batch in _batches(events):
        yield t, _ordered(batch)


def empty_flow():
    return dict(trade=0, order=0, volume=0, amount=0, order_count=0, trade_count=0,
                cancels=0, trade_cancels=0, trade_revision=0, order_revision=0,
                volume_revision=0, amount_revision=0, corrections=0)


class _Pool:
    def __init__(self, outages):
        self.outages = tuple(outages)
        for gap in self.outages:
            require(type(gap) is Outage and uint(gap.i, 0, len(ASSETS)-1)
                    and gap.stream in (*WIDTH, "halt") and uint(gap.start) and uint(gap.end)
                    and gap.start < gap.end and session(gap.start) == session(gap.end-1), "OUTAGE")
        self.outages = tuple(sorted(self.outages, key=lambda x: (x.start, x.i, x.stream)))
        self.chain = Chain()
        self.part = None
        self.versions = [0] * len(ASSETS)
        self.prefix = sha256(encode([SCHEMA, ASSETS, WIDTH]))
        self.clock = -1

    def reset(self, part):
        self.part = part
        self.ties = [{} for _ in ASSETS]
        self.stamps = [-1 for _ in ASSETS]
        self.releases = [-1 for _ in ASSETS]
        self.marks = [{s: [-1, -1, 0] for s in WIDTH} for _ in ASSETS]
        self.flows = [empty_flow() for _ in ASSETS]

        self.interrupted = set()
        self.floors = [{s: -1 for s in WIDTH} for _ in ASSETS]

    def advance(self, t):
        if self.part != session(t):
            self.reset(session(t))
        active = {}
        boundaries = []
        for i, stream, start, end in self.outages:
            if start > t:
                break
            if start < self.part[0]:
                continue
            if self.clock < start:
                boundaries.append((start, i, stream, "START"))
            if self.clock < end <= t:
                boundaries.append((end, i, stream, "END"))
            for s in WIDTH if stream == "halt" else (stream,):
                if self.clock < end:
                    self.interrupted.add((i, s))
                if self.clock < start:
                    self.marks[i][s] = [-1, -1, 0]
                    self.floors[i][s] = max(end, self.floors[i][s])
                    if s == "quote":
                        self.ties[i].clear()
                        self.stamps[i] = self.releases[i] = -1
                if t < end:
                    if stream == "halt":
                        active[i, s] = "HALTED"
                    else:
                        active.setdefault((i, s), "SOURCE_GAP")
        for edge in sorted(boundaries):
            self.prefix.update(sha256(encode(edge)).digest())
        return active

    def take(self, t, batch):
        require(t > self.clock, "REVERSE")
        self.advance(t)
        visible = False
        changed = set()
        for e in batch:
            old, new = self.chain.append(e)
            if new is None:
                continue
            i, stream, seq = key(e)
            if new.stamp < self.floors[i][stream]:
                continue
            visible = True
            self.prefix.update(bytes.fromhex(new.fingerprint))
            stamp = new.stamp
            mark = self.marks[i][stream]
            mark[:] = max(mark[0], stamp), t, mark[2] + 1
            if stream == "quote":
                if stamp < self.stamps[i]:
                    continue  # Retain late history, never roll the current book backwards.
                if stamp > self.stamps[i]:
                    self.ties[i].clear()
                self.stamps[i] = stamp
                self.releases[i] = t
                if new.action == "RETRACT":
                    self.ties[i].pop(seq, None)
                else:
                    self.ties[i][seq] = tuple(tuple(e[k]) for k in DEPTH)
                changed.add(i)
                continue
            flow = self.flows[i]
            if old:
                flow["corrections"] += 1
                flow[stream + "_revision"] += new.signed - old.signed
                flow["volume_revision"] += new.volume - old.volume
                flow["amount_revision"] += new.amount - old.amount
            elif new.action == "TRADE_CANCEL":
                flow["trade_cancels"] += 1
            else:
                flow[stream + "_count"] += 1
                flow[stream] += new.signed
                flow["cancels"] += int(new.action == "CANCEL")
                flow["volume"] += new.volume
                flow["amount"] += new.amount
        for i in changed:
            self.versions[i] += 1
        self.clock = t
        return visible

    def frame(self, t):
        require(t >= self.clock, "REVERSE")
        active = self.advance(t)
        rows = []
        for i, code in enumerate(ASSETS):
            stamp = self.stamps[i]
            age = t - stamp if stamp >= 0 else -1
            copies = set(self.ties[i].values())
            if stamp < 0:
                status = active.get((i, "quote"),
                                    "AWAITING" if self.floors[i]["quote"] >= 0 else "SILENT")
            elif not copies:
                status = "RETRACTED"
            elif len(copies) > 1:
                status = "TIE_CONFLICT"
            elif age > 6000:
                status = "STALE"
            else:
                status = "OK"
            bp, ap, bids, asks = (next(iter(copies)) if status == "OK" else ((0,)*10,)*4)
            marks = {s: dict(stamp=v[0], published=v[1], count=v[2],
                             age=t-v[0] if v[0] >= 0 else -1, complete_through=None)
                     for s, v in self.marks[i].items()}
            for s, mark in marks.items():
                mark["interrupted"] = (i, s) in self.interrupted or (i, s) in active
                mark["state"] = active.get((i, s), "PRESENT" if mark["count"] else
                    "AWAITING" if self.floors[i][s] >= 0 else "SILENT")
            marks["quote"]["state"] = status
            rows.append(dict(i=i, code=code, bid=bp[0], ask=ap[0], bids=list(bids),
                             asks=list(asks), bid_px=list(bp), ask_px=list(ap),
                             stamp=stamp, published=self.releases[i], age=age,
                             version=self.versions[i], mask=status == "OK", status=status,
                             marks=marks, ties=len(self.ties[i]), **self.flows[i]))
        self.flows = [empty_flow() for _ in ASSETS]
        self.interrupted.clear()
        self.clock = t
        return dict(t=t, day=t//DAY + 1, session_start=self.part[0], rows=rows,
                    prefix=self.prefix.hexdigest(), source=SCHEMA)


def _frames(pool, events, step_ms, until):
    """A clock is local to one session. Do not fabricate overnight/lunch observations."""
    if step_ms is not None:
        require(uint(step_ms, 1, DAY), "STEP")
    if until is not None:
        session(until)
    part = tick = None
    for t, batch in _batches(events):
        if until is not None and t > until:
            break
        if step_ms is None:
            if pool.take(t, _ordered(batch)):
                yield pool.frame(t)
            continue
        if part != session(t):
            if part is not None and tick - step_ms < pool.clock:
                yield pool.frame(min(tick, part[1]-1))
            part = session(t)
            tick = part[0]
        while tick < t:
            yield pool.frame(tick)
            tick += step_ms
        pool.take(t, _ordered(batch))
        if tick == t:
            yield pool.frame(tick)
            tick += step_ms
    if step_ms is None:
        return
    if until is not None:
        if part != session(until):
            if part is not None and tick - step_ms < pool.clock:
                yield pool.frame(min(tick, part[1]-1))
            part = session(until)
            tick = part[0]
        while tick <= until:
            yield pool.frame(tick)
            tick += step_ms
        if until == part[1]-1 and tick - step_ms < pool.clock:
            yield pool.frame(until)
    elif part and tick - step_ms < pool.clock:
        yield pool.frame(min(tick, part[1]-1))


class M0:
    """Read-only controller. Hand only detached frames to an observer."""
    def __init__(self, events, step_ms=1000, *, until=None, resume=None, outages=()):
        self._pool = _Pool(outages)
        self._policy = digest(self._pool.outages)
        self._iterator = _frames(self._pool, events, step_ms, until)
        self._step = step_ms
        self._mark = None
        if resume is not None:
            require(type(resume) is dict and uint(resume.get("t")), "CHECKPOINT")
            for frame in self:
                if frame["t"] >= resume["t"]:
                    require(encode(self._mark) == encode(resume), "CHECKPOINT")
                    break
            else:
                raise Blocked("CHECKPOINT_MISSING")

    def __iter__(self):
        return self

    def __next__(self):
        frame = next(self._iterator)
        self._mark = dict(t=frame["t"], step_ms=self._step, prefix=frame["prefix"],
                          frame=digest(frame), schema=SCHEMA, policy=self._policy)
        return frame

    def checkpoint(self):
        require(self._mark is not None, "EMPTY")
        return self._mark.copy()


def replay(events, step_ms=1000, *, until=None, resume=None, outages=()):
    return M0(events, step_ms, until=until, resume=resume, outages=outages)


class M3:
    """One manual step per complete synthetic publication group. No external input port."""
    def __init__(self, days=2, seconds=120, seed=391508):
        self.__feed = M0(fixture(days, seconds, seed), step_ms=None)

    def advance(self):
        return next(self.__feed)
