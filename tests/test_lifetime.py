import json
import unittest

from gmlq.research.lifetime import summarize


def series(*gains):
    return [
        dict(age=i, phase="demo", n=0 if g is None else 1, gain=g)
        for i, g in enumerate(gains, start=1)
    ]


class LifetimeTests(unittest.TestCase):
    def test_delay_is_measured_in_sessions_not_rows(self):
        rows = series(.2, .1, None, .4, .5, .6, .7, .8, .9, 1.)
        del rows[1]  # Age 2 is absent entirely, age 3 has no scored pairs.
        out = summarize(rows[::-1], delta=.01)
        self.assertEqual(out["missing_pairs_ages"], [3])
        self.assertEqual(out["windows"][0], {
            "delay": 0, "start": 1, "end": 5, "status": "partial",
            "days": 3, "mean_gain": None, "n": 3,
        })
        self.assertAlmostEqual(out["windows"][2]["mean_gain"], .6)
        self.assertEqual(out["windows"][3], out["late"])
        self.assertEqual(out["pattern"], "insufficient")
        self.assertIsNone(out["early_minus_late"])
        self.assertEqual(out["followup"]["status"], "unavailable")
        json.dumps(out, allow_nan=False)

    def test_equal_days_and_disjoint_age_ranges(self):
        rows = series(.2, 0., .1, 0., .2, *([.05] * 5))
        rows[0]["n"] = 100
        out = summarize(rows, delta=.01, width=2, delays=(0, 1, 5, 9, 12))
        self.assertAlmostEqual(out["early"]["mean_gain"], .1)
        self.assertEqual(out["early"]["n"], 102)
        self.assertAlmostEqual(out["day5"]["mean_gain"], .2)
        self.assertAlmostEqual(out["early_minus_late"], .05)
        self.assertEqual(out["windows"][0]["mean_gain"], .1)
        self.assertEqual(out["windows"][1]["mean_gain"], .05)
        self.assertEqual(out["windows"][3]["status"], "partial")
        self.assertIsNone(out["windows"][3]["mean_gain"])
        self.assertEqual(out["windows"][4]["status"], "unavailable")
        self.assertEqual(out["pattern"], "sustained")

    def test_patterns_require_scored_observations(self):
        samples = {
            "no_pairs": [None] * 10,
            "insufficient": [.08] * 9,
            "no_early_gain": [.003] * 10,
            "below_baseline": [.08] * 5 + [-.02] * 5,
            "faded_by_day5": [.08] * 4 + [0.] * 6,
            "late_gain": [.08] * 4 + [-.04] + [.05] * 5,
            "later_fade": [.08] * 5 + [0.] * 5,
            "recurrent_gain": [.08] * 4 + [0.] * 6 + [.05] * 10,
        }
        for expected, gains in samples.items():
            with self.subTest(expected):
                self.assertEqual(summarize(series(*gains), delta=.01)["pattern"], expected)
        self.assertEqual(summarize(series(*([.08]*4 + [-.03] + [0.]*5)), delta=.01)["pattern"],
                         "faded_by_day5")
        # No opportunities during the middle interval is not observed decay.
        gap = series(*([.08] * 4 + [None] * 6 + [.05] * 10))
        self.assertEqual(summarize(gap, delta=.01)["pattern"], "insufficient")
        self.assertEqual(summarize([], delta=.01)["pattern"], "insufficient")

    def test_bad_inputs(self):
        row = series(.1)[0]
        for invalid in ({"age": 0}, {"age": True}, {"n": -1}, {"n": 0},
                        {"gain": 1.01}, {"gain": float("nan")}, {"gain": None},
                        {"gain": True}, {"n": 1.5}):
            with self.subTest(invalid), self.assertRaises(ValueError):
                summarize([row | invalid], delta=.01)
        with self.assertRaises(ValueError):
            summarize([row, row], delta=.01)
        for invalid in ({"width": 0}, {"delays": (-1,)}, {"delta": 0},
                        {"delta": float("nan")}, {"delta": True}):
            with self.subTest(invalid), self.assertRaises(ValueError):
                summarize([], **({"delta": .01} | invalid))
