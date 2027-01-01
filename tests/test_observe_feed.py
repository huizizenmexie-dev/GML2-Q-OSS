"""End-to-end fixtures use fictitious alphanumeric codes and a distant calendar."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

HAS_ARROW = all(importlib.util.find_spec(pkg) for pkg in ("numpy", "pyarrow"))
if HAS_ARROW:
    import pyarrow as pa
    import pyarrow.parquet as pq
    from gmlq.observe import feed


DAY = "99990101"
WATCH = "5TESTA"
CONTROL = "1TESTB"


def sample(code):
    short = code == WATCH
    common = dict(
        date=int(DAY),
        ex_code=code,
        wind_code=code + (".SH" if short else ".SZ"),
        price=10000,
        volume=1,
    )
    book = {}
    for rank in range(1, 11):
        for name, sign in (("ask", 1), ("bid", -1)):
            book[f"{name}_px{rank}"] = 10000 + sign * rank * 10
            book[f"{name}_vol{rank}"] = 100
    quotes = [
        dict(
            common,
            **book,
            time=t if short else t * 1000,
            prev_close=10000,
            num_trades=n,
            cum_volume=n,
            cum_amount=n,
        )
        for t, n in [(93429, 0), (93459, 1), (93500, 2), (150000, 2)]
    ]
    trades = [
        dict(
            common,
            time=t,
            bs_flag=side,
            trade_code=None if short else "0",
            ask_order_id=1,
            bid_order_id=2,
        )
        for t, side in [(93500000, "S"), (93459990, "B")]
    ]
    orders = [
        dict(common, time=t, order_code=side, order_type="A" if short else "2")
        for t, side in [(93430000, "S"), (93500000, "B")]
    ]
    return dict(quotes=quotes, trades=trades, orders=orders)


@unittest.skipUnless(HAS_ARROW, "optional Parquet adapter requires numpy and pyarrow")
class LocalFeed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.config = self.base / "config.json"
        self.out = self.base / "out"
        self.rows = sample(WATCH)
        qa = sample(CONTROL)
        self.entries = {}
        self.options = dict(
            watch=[WATCH], qa=[CONTROL], min_minutes=1, days={DAY: self.entries}
        )
        for stream in self.rows:
            self.rows[stream].extend(qa[stream])
            self.save(stream)

    def save(self, name):
        path = self.base / (name + ".parquet")
        pq.write_table(pa.Table.from_pylist(self.rows[name]), path, row_group_size=2)
        self.entries[name] = dict(
            path=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest()
        )

    def run_day(self):
        self.config.write_text(json.dumps(self.options), encoding="utf-8")
        feed.run(self.config, self.out)
        raw = (self.out / (DAY + ".json")).read_text(encoding="utf-8")
        for secret in [WATCH, CONTROL, ".parquet", ".SH", ".SZ"]:
            self.assertNotIn(secret, raw)
        return json.loads(raw)

    def test_cutoffs_grid_and_anonymity(self):
        result = self.run_day()
        self.assertIs(result["eligible"], True)
        frames = result["frames"]
        self.assertEqual(len(frames), 432)
        self.assertEqual(
            [frames[i]["t"] for i in (0, 220, 221, -1)], [34500, 41100, 47100, 53400]
        )
        self.assertEqual(
            frames[0]["rows"], {"A": [4, 0, 0, None, 0, 3, 3, -3, 0, 0, 0, 0, 4]}
        )
        self.assertEqual(frames[1]["rows"], {"A": []})
        self.assertEqual(frames[221]["rows"], {"A": []})
        with self.assertRaises(FileExistsError):
            feed.run(self.config, self.out)

    def test_later_price_is_invisible_and_grid_keeps_milliseconds(self):
        self.options.update(watch=[CONTROL, WATCH], qa=[])
        row = self.rows["quotes"][6]
        row["time"] = 93459010
        for level in range(1, 11):
            row[f"ask_px{level}"] += 100
        self.save("quotes")
        first = self.run_day()["frames"][0]["rows"]
        self.assertEqual(first["A"], first["B"])
        self.assertEqual(first["A"][0], 4)

    def test_normal_export_and_cancel_filters(self):
        for row in self.rows["quotes"][:4]:
            row["time"] *= 1000
        self.save("quotes")
        for row in self.rows["trades"][:2]:
            row["trade_code"] = "\x00"
        self.rows["trades"].append(
            dict(self.rows["trades"][-1], trade_code="C", volume=100)
        )
        self.save("trades")
        self.rows["orders"].append(
            dict(self.rows["orders"][0], order_type="D", order_code="B")
        )
        self.save("orders")
        result = self.run_day()
        self.assertTrue(result["eligible"])
        self.assertEqual(result["quality"]["qa_failed"], 0)
        self.assertEqual(result["frames"][0]["rows"]["A"][5:8], [3, 3, -3])

    def test_six_seconds_is_inclusive(self):
        self.options.update(watch=[CONTROL, WATCH], qa=[])
        self.rows["quotes"][1]["time"] = 93454
        self.rows["quotes"][5]["time"] = 93453990
        self.save("quotes")
        first = self.run_day()["frames"][0]["rows"]
        self.assertEqual(first["A"], [])
        self.assertEqual(first["B"][1], 1)

    def test_fifteen_visible_three_audited(self):
        names = [f"1SIM{i:02}" for i in range(18)]
        self.options.update(watch=names[:15], qa=names[15:])
        for stream in self.rows:
            self.rows[stream] = [row for code in names for row in sample(code)[stream]]
            self.save(stream)
        day = self.run_day()
        self.assertTrue(day["eligible"])
        self.assertEqual(list(day["frames"][0]["rows"]), list("ABCDEFGHIJKLMNO"))
        self.assertNotIn("1SIM", json.dumps(day))

    def test_conflicting_identity_fails_closed(self):
        self.rows["orders"][0]["wind_code"] = CONTROL + ".SZ"
        self.save("orders")
        result = self.run_day()
        self.assertEqual(result["quality"]["error"], "identity")
        self.assertFalse(result["eligible"])

    def test_different_suffix_audited_without_changing_venue(self):
        self.rows["orders"][0]["wind_code"] = WATCH + ".SZ"
        self.save("orders")
        result = self.run_day()
        self.assertEqual(result["quality"]["suffix_conflicts"], 1)
        self.assertTrue(result["eligible"])

    def test_unknown_type_rejects_day(self):
        self.rows["orders"][0]["order_type"] = "?"
        self.save("orders")
        result = self.run_day()
        self.assertEqual(result["quality"]["unknown_messages"], 1)
        self.assertFalse(result["eligible"])

    def test_conflict_cannot_fall_back_to_earlier_book(self):
        self.rows["quotes"].append(dict(self.rows["quotes"][1], bid_vol1=101))
        self.save("quotes")
        result = self.run_day()
        self.assertEqual(result["frames"][0]["rows"]["A"], [])
        self.assertEqual(result["quality"]["conflicting_stamps"], 1)

    def test_watch_failure_blocks_all_frames(self):
        self.rows["quotes"][3]["cum_volume"] += 1
        self.save("quotes")
        report = self.run_day()
        self.assertIs(report["eligible"], False)
        self.assertEqual(report["frames"], [])

    def test_control_checked_but_never_projected(self):
        self.rows["quotes"][-1]["num_trades"] += 1
        self.save("quotes")
        result = self.run_day()
        self.assertEqual(result["quality"]["qa_failed"], 1)
        self.assertEqual(set(result["frames"][0]["rows"]), {"A"})

    def test_mixed_units_rejected(self):
        self.rows["quotes"][1]["time"] *= 1000
        self.save("quotes")
        self.assertFalse(self.run_day()["eligible"])

    def test_compact_trade_requires_both_ids(self):
        self.rows["trades"][1]["ask_order_id"] = 0
        self.save("trades")
        self.assertFalse(self.run_day()["eligible"])

    def test_digest_blocks_changed_input(self):
        self.entries["orders"]["sha256"] = "0" * 64
        result = self.run_day()
        self.assertEqual(result["quality"]["error"], "checksum")
        self.assertFalse(result["eligible"])

    def test_default_coverage_blocks_sparse_day(self):
        del self.options["min_minutes"]
        self.assertFalse(self.run_day()["eligible"])

    def test_explicit_isolation(self):
        self.options.update(exclude=[DAY])
        self.assertFalse(self.run_day()["eligible"])

    def test_control_watch_overlap(self):
        self.options.update(qa=[WATCH])
        with self.assertRaises(ValueError):
            self.run_day()
        self.assertFalse(self.out.exists())
