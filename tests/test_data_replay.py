import copy
import json
from pathlib import Path
import unittest

from gmlq.datahub import (
    ASSETS, M0, M3, Blocked, Labels, Outage, fixture, groups, replay, revise, validate, windows
)
from gmlq.datahub.schema import DAY, PM_START, PM_END, AM_END


def first(stream="quote", i=0):
    return next(e for e in fixture(1, 2) if e["stream"] == stream and e["i"] == i)


def shift(e, delta):
    return {k: v + delta if k in ("stamp", "published", "released", "received") else v
            for k, v in e.items()}


class Replay(unittest.TestCase):
    def test_contract_day_reset_determinism(self):
        self.assertEqual(ASSETS, tuple(f"SIM{i:02d}" for i in range(22)))
        tape = list(fixture(2, 45))
        frames = list(replay(tape))
        self.assertEqual(frames, list(replay(fixture(2, 45))))
        self.assertEqual(len(frames), 92)
        self.assertEqual([r["code"] for r in frames[0]["rows"]], list(ASSETS))
        self.assertTrue(all(r["mask"] for r in frames[1]["rows"]))
        self.assertEqual(frames[38]["rows"][4]["status"], "STALE")
        self.assertEqual((frames[46]["t"], frames[46]["day"]), (DAY, 2))
        old, new, fresh = (frames[k]["rows"][0] for k in (45, 46, 47))
        self.assertEqual((new["stamp"], new["age"], new["mask"]), (-1, -1, False))
        self.assertEqual(old["version"], new["version"])
        self.assertEqual(new["version"]+1, fresh["version"])
        for f in frames:
            for r in f["rows"]:
                self.assertEqual(r["mask"], bool(r["bid"]))
                if r["mask"]:
                    self.assertEqual(len(r["bids"]), 10)
                    self.assertEqual(len(r["asks"]), 10)
                    self.assertTrue(1000 <= r["age"] <= 6000)
                    self.assertLessEqual(r["published"], f["t"])
                    self.assertLess(r["bid"], r["ask"])

    def test_independent_prefix_oracle(self):
        tape = list(fixture(1, 12, seed=328))
        for t, f in enumerate(replay(tape, 500)):
            cutoff = t*500
            self.assertEqual(f["t"], cutoff)
            for i, row in enumerate(f["rows"]):
                seen = [e for e in tape if e["i"] == i and e["published"] <= cutoff]
                books = [e for e in seen if e["stream"] == "quote"]
                self.assertEqual(row["version"], len(books))
                self.assertEqual(row["bids"], books[-1]["bids"] if books else [0]*10)
                flow = [e for e in seen if e["published"] > cutoff-500]
                prints = [e for e in flow if e["action"] == "EXECUTE"]
                self.assertEqual(row["volume"], sum(e["qty"] for e in prints))
                self.assertEqual(row["trade"], sum(e["qty"]*e["side"] for e in prints))
                self.assertEqual(row["amount"], sum(e["qty"]*e["price"] for e in prints))
                self.assertEqual(row["order"], sum(
                    e["qty"]*e["side"]*(1 if e["action"] == "ADD" else -1)
                    for e in flow if e["stream"] == "order"))

    def test_visibility_age_detachment(self):
        q = first()
        it = replay([q], step_ms=1, until=6001)
        for k in range(6002):
            r = next(it)["rows"][0]
            if k == 1000:
                r["bids"][0] = -1
                r["marks"]["quote"]["stamp"] = 55555
            if k == 1001:
                self.assertEqual(r["bids"], q["bids"])
                self.assertEqual(r["marks"]["quote"]["stamp"], 0)
            self.assertEqual(r["mask"], 1000 <= k <= 6000)
        self.assertEqual((r["status"], r["bid"], sum(r["bids"])), ("STALE", 0, 0))

    def test_atomic_ties_and_revisions(self):
        a = first()
        b = dict(a, seq=77)
        c = dict(a, seq=78, asks=[15000]*10)
        d = revise(c, 1001, 2000, asks=a["asks"])
        self.assertEqual(list(replay([a, a, b])), list(replay([b, a])))
        r = list(replay([a, b]))[-1]["rows"][0]
        self.assertEqual((r["ties"], r["version"], r["mask"]), (2, 1, True))
        f = list(replay([a, b, c, d]))
        self.assertEqual(f[1]["rows"][0]["status"], "TIE_CONFLICT")
        self.assertFalse(f[1]["rows"][0]["mask"])
        self.assertEqual(f[2]["rows"][0]["version"], 2)
        self.assertTrue(f[2]["rows"][0]["mask"])
        self.assertEqual(f, list(replay([c, a, b, d])))
        retract = revise(a, 1100, 1400, retract=True)
        self.assertEqual(list(replay([a, retract]))[-1]["rows"][0]["status"], "RETRACTED")
        with self.assertRaises(Blocked):
            revise(retract, 2100, 3000)

    def test_late_book_old_correction_never_rewinds(self):
        a = first()
        b = dict(shift(a, 1000), seq=1)
        late = dict(a, received=2100, released=2500, published=2500)
        correction = revise(late, 2600, 3500, bids=[300]*10)
        rows = [f["rows"][0] for f in replay([b, late, correction], step_ms=None)]
        self.assertEqual([r["stamp"] for r in rows], [1000]*3)
        self.assertEqual([r["version"] for r in rows], [1]*3)
        self.assertEqual(rows[-1]["bids"], b["bids"])

    def test_trade_correction_cancel_not_fill(self):
        a = dict(first("order"), stream="trade", action="EXECUTE", qty=200, side=1)
        b = revise(a, 1600, 1700, qty=400)
        c = revise(b, 2700, 2900, retract=True)
        d = dict(a, action="TRADE_CANCEL", seq=1000)
        rows = [f["rows"][0] for f in replay([a, d, b, c])]
        self.assertEqual([r["volume"] for r in rows], [0, 200, 0, 0])
        self.assertEqual([r["volume_revision"] for r in rows], [0, 0, 200, -400])
        self.assertEqual(rows[1]["trade_cancels"], 1)
        self.assertEqual(sum(r["amount"] + r["amount_revision"] for r in rows), 0)

    def test_broken_links_rejected(self):
        a = first()
        b = revise(a, 1100, 1500, bids=[1100]*10)
        for bad in ([b], [a, dict(a, asks=[1]*10)], [a, dict(b, prev="0"*64)],
                    [a, dict(b, rev=2)], [a, shift(b, 1000)], [b, a]):
            with self.assertRaises(Blocked):
                list(replay(bad))

    def test_outage_halt_and_resumption(self):
        events = list(fixture(1, 8))
        outages = [Outage(0, "halt", 2000, 4000), Outage(1, "quote", 3000, 6000),
                   Outage(2, "order", 1000, 3000)]
        f = list(replay(events, outages=outages))
        self.assertEqual([x["rows"][0]["status"] for x in f[1:6]],
                         ["OK", "HALTED", "HALTED", "AWAITING", "OK"])
        self.assertEqual(f[3]["rows"][0]["marks"]["order"]["state"], "HALTED")
        self.assertEqual(f[3]["rows"][1]["status"], "SOURCE_GAP")
        self.assertEqual(f[6]["rows"][1]["status"], "AWAITING")
        self.assertEqual(f[7]["rows"][1]["stamp"], 6000)
        self.assertEqual(f[2]["rows"][2]["order"], 0)
        self.assertEqual(f[2]["rows"][2]["marks"]["order"]["state"], "SOURCE_GAP")
        self.assertTrue(f[2]["rows"][2]["mask"])
        self.assertIsNone(f[4]["rows"][1]["marks"]["trade"]["complete_through"])
        for bad in (Outage(0, "x", 0, 1), Outage(0, "trade", 0, PM_START+1)):
            with self.assertRaises(Blocked):
                replay(events, outages=[bad])

    def test_hidden_arrival_does_not_signal_or_leak_duration(self):
        q = first()
        a = Outage(0, "quote", 900, 1500)
        b = Outage(0, "quote", 900, 2100)
        self.assertEqual(list(replay([q], step_ms=None, outages=[a])), [])
        self.assertEqual(list(replay([q], until=1000, outages=[a])),
                         list(replay([q], until=1000, outages=[b])))
        it = replay([q], until=3000, outages=[Outage(0, "trade", 100, 200)])
        cells = list(windows(it, spans=(1000,)))
        self.assertEqual(cells[1]["scales"][1000]["rows"][0]["interrupted_cells"], 1)
        self.assertEqual(cells[2]["scales"][1000]["rows"][0]["interrupted_cells"], 0)

    def test_sessions_boundaries(self):
        q = first()
        a = shift(q, AM_END-2000)
        b = shift(q, PM_START)
        f = list(replay([a, b], step_ms=1000*60*60))
        cells = list(windows(f, spans=(3600000,), step_ms=3600000))
        self.assertTrue(cells[2]["partial"])
        self.assertIsNone(cells[2]["scales"][3600000])
        self.assertEqual(f[:3], list(replay([a, b], step_ms=3600000, until=AM_END-1)))
        self.assertEqual(f[2]["t"], AM_END-1)
        self.assertEqual(f[3]["t"], PM_START)
        self.assertFalse(f[3]["rows"][0]["mask"])
        for delta in (AM_END-1000, AM_END, PM_START-1000, PM_END-1000, PM_END):
            with self.assertRaises(Blocked):
                validate(shift(q, delta))

    def test_restore_validates_visible_history_only(self):
        tape = list(fixture(1, 7))
        it = M0(tape)
        with self.assertRaises(Blocked):
            it.checkpoint()
        prefix = [next(it) for _ in range(5)]
        mark = it.checkpoint()
        self.assertEqual(list(replay(tape, resume=mark)), list(it))
        past = copy.deepcopy(tape)
        past[0]["qty"] += 1
        with self.assertRaises(Blocked):
            replay(past, resume=mark)
        with self.assertRaises(Blocked):
            replay(tape, step_ms=500, resume=mark)
        with self.assertRaises(Blocked):
            replay(tape, outages=[Outage(1, "trade", 5000, 6500)], resume=mark)
        future = copy.deepcopy(tape)
        future[-1]["bids"][0] += 1
        self.assertEqual(prefix, list(replay(future, until=4000)))
        corrupt_future = next(e for e in future if e["published"] > 4000)
        self.assertEqual(prefix, list(replay([e for e in tape if e["published"] <= 4000]
                                            + [dict(corrupt_future, i=-1)], until=4000)))
        self.assertNotEqual(list(replay(future, resume=mark)), list(replay(tape, resume=mark)))

    def test_manual_only_event_steps(self):
        tape = list(fixture(1, 2))
        expected = list(replay(tape, step_ms=None))
        manual = M3(1, 2)
        self.assertEqual([manual.advance() for _ in expected], expected)
        self.assertEqual(len(expected), len(set(e["published"] for e in tape)))
        self.assertEqual(sum(len(g) for _, g in groups(tape)), len(tape))
        with self.assertRaises(StopIteration):
            manual.advance()
        with self.assertRaises(TypeError):
            manual.advance({"url": "forbidden"})
        self.assertFalse(hasattr(manual, "submit"))
        self.assertFalse(hasattr(M0([]), "submit"))

    def test_windows_release_and_discontinuity(self):
        f = list(replay(fixture(2, 6)))
        w = list(windows(f, spans=(2000, 4000)))
        self.assertIsNone(w[3]["scales"][4000])
        self.assertIsNone(w[7]["scales"][2000])
        for i in range(22):
            self.assertEqual(w[5]["scales"][4000]["rows"][i]["amount"],
                             sum(x["rows"][i]["amount"] for x in f[2:6]))
        with self.assertRaises(Blocked):
            list(windows([f[0], f[2]]))
        with self.assertRaises(Blocked):
            list(windows(f, spans=(1500,)))

    def test_labels_censor_missing_or_late(self):
        f = list(replay(fixture(2, 5)))
        labels = Labels((2000, 4000))
        self.assertEqual(labels.push(f[1]), [])
        self.assertEqual(labels.push(f[2], issue=False), [])
        self.assertEqual(len(labels.pending()), 2)
        result, = labels.push(f[3])
        self.assertEqual(result["released"], result["target"])
        self.assertEqual(result["rows"][0]["delta_mid_x2"],
                         2*(f[3]["rows"][0]["bid"]-f[1]["rows"][0]["bid"]))
        for row in labels.push(f[6]):
            self.assertEqual(row["rows"][0]["reason"], "SESSION_CROSS")
        with self.assertRaises(Blocked):
            labels.push(f[5])
        labels = Labels((1000,))
        labels.push(f[0])
        self.assertEqual(labels.push(f[1])[0]["rows"][0]["reason"], "NO_START")
        self.assertEqual(labels.push(f[3])[0]["rows"][0]["reason"], "NO_ENDPOINT")
