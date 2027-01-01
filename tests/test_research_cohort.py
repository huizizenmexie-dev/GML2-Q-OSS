import json
import math
import unittest

from gmlq.research.cohort import cohort
from gmlq.research.lifetime import summarize


def path(seed, days=10):
    lifetime = summarize([
        dict(age=i, n=1000, gain=.03 if i <= 5 else .01)
        for i in range(1, days + 1)
    ], delta=.005)
    card = dict(id="A", rule={"sign": 1}, validation="failed", lifetime=lifetime,
                clocks={"T0": dict(day=3, t=40, utc=str(seed))})
    return dict(mode="offline", scenario="burst", days=20, seed=seed,
                design_hash="fixture", cards=[card])


class CohortTests(unittest.TestCase):
    def test_unregistered_partial_and_failed_paths_remain(self):
        out = cohort([path(1), path(2, 8), path(3) | {"cards": []}], "A")
        self.assertEqual((out["paths"], out["registered"], out["unregistered"]), (3, 2, 1))
        self.assertEqual(out["endpoints"]["early"]["observed"], 2)
        late = out["endpoints"]["late"]
        self.assertEqual(late["missing"], 2)
        self.assertAlmostEqual(late["mean_observed"], .01)
        self.assertAlmostEqual(late["imputed_range"][0], (.01 - 2 * .0525) / 3)
        self.assertIsNone(late["interval"])
        paired = out["endpoints"]["early_minus_late"]
        self.assertEqual(paired["observed"], 1)
        self.assertAlmostEqual(paired["imputed_range"][1], (.02 + .2) / 3)
        json.dumps(out, allow_nan=False)

    def test_independence_declaration_and_four_endpoints(self):
        out = cohort([path(i) for i in range(400)], "A", independent=True)
        radius = .1 * math.sqrt(math.log(2 * 4 / .05) / 800)
        self.assertAlmostEqual(out["endpoints"]["early"]["interval"][0], .03 - radius)
        diff = out["endpoints"]["early_minus_late"]
        self.assertAlmostEqual(diff["interval"][1], .02 + 2 * radius)
        unknown = cohort([path(0)], "absent", independent=True)["endpoints"]["early"]
        self.assertEqual(unknown["interval"], [-.0525, .0475])
        self.assertIsNone(unknown["mean_observed"])
        p = path(1)
        p["cards"][0]["lifetime"]["day5"]["mean_gain"] = .25 - .55**2
        self.assertEqual(cohort([p], "A")["endpoints"]["day5"]["mean_observed"], -.0525)

    def test_incompatible_or_invalid_paths(self):
        for change in ({"seed": 1}, {"days": 12}, {"mode": "exchange"},
                       {"scenario": "recurrent"}, {"design_hash": "other"}):
            with self.subTest(change), self.assertRaises(ValueError):
                cohort([path(1), path(2) | change], "A")
        for key in ("t", "day", "rule", "gain", "duplicate"):
            other = path(2)
            card = other["cards"][0]
            if key in ("day", "t"):
                card["clocks"]["T0"][key] += 1
            elif key == "rule":
                card["rule"]["sign"] *= -1
            elif key == "gain":
                card["lifetime"]["early"]["mean_gain"] = .05
            else:
                other["cards"].append(card)
            with self.subTest(key), self.assertRaises(ValueError):
                cohort([path(1), other], "A")
        with self.assertRaises(ValueError):
            cohort([], "A")
        with self.assertRaises(ValueError):
            cohort([path(1)], "A", independent="yes")
