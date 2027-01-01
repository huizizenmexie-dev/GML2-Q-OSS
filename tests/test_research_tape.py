"""Synthetic research fixtures must reach observers through the ordinary tape."""
import unittest
from itertools import islice

from gmlq.datahub import ASSETS, Blocked, Labels, replay, validate
from gmlq.datahub.schema import DAY
from gmlq.research.synthetic import CUTS, SCENARIOS, STEP_MS, events, frames


class ResearchTape(unittest.TestCase):
    def test_wire_and_fixed_public_clock(self):
        tape = list(events(days=2))
        for event in tape:
            validate(event)
        self.assertEqual({e["stream"] for e in tape}, {"order", "trade", "quote"})
        raw = replay(tape, step_ms=STEP_MS)
        observed = list(frames(days=2))
        self.assertEqual(observed, [f for f in raw if f["t"] % DAY])
        self.assertEqual([f["t"] for f in observed],
                         [d * DAY + k * 30_000 for d in range(2) for k in range(1, 11)])
        for frame in observed:
            self.assertEqual(tuple(row["code"] for row in frame["rows"]), ASSETS)
            self.assertTrue(all(row["published"] <= frame["t"] for row in frame["rows"]))

    def test_no_scenario_or_run_length_in_discovery_prefix(self):
        # Compare entire observed frames including prefixes and all flow metadata.
        expected = list(frames(days=3))
        for scenario in SCENARIOS:
            self.assertEqual(list(islice(frames(scenario, days=4), 3 * CUTS)), expected)
        self.assertNotEqual(next(frames(seed=18)), expected[0])

    def test_exact_maturity_and_stale_endpoints(self):
        labels, scored = Labels((60_000,)), []
        for f in frames(days=1):
            cut = f["t"] // STEP_MS
            scored.extend(labels.push(f, issue=cut in (1, 3, 5, 7)))
        self.assertFalse(labels.pending())
        self.assertEqual(len(scored), 4)
        rows = [r for item in scored for r in item["rows"]]
        self.assertEqual([r["reason"] for r in rows if r["reason"] != "OK"],
                         ["NO_END", "NO_START"])
        self.assertEqual({r["delta_mid_x2"] for r in rows}, {-2, 2, None})

    def test_planted_regime_and_return(self):
        def alignment(scenario, days):
            # Measure agreement on published odd cuts without reading generator internals.
            tape = frames(scenario, days=days)
            for _ in range(days):
                cuts = list(islice(tape, CUTS))
                valid = [(a, b) for k in (0, 2, 4, 6)
                         for a, b in zip(cuts[k]["rows"], cuts[k+2]["rows"])
                         if a["mask"] and b["mask"]]
                votes = [(a["bids"][0] > a["asks"][0]) == (b["bid"] > a["bid"])
                         for a, b in valid]
                yield sum(votes) / len(votes)

        recurrent = list(alignment("recurrent", 21))
        self.assertGreater(min(recurrent[:7] + recurrent[14:20]), .75)
        self.assertLess(max(recurrent[7:14] + recurrent[20:]), .75)
        self.assertLess(list(alignment("null", 4))[3], .75)
        self.assertLess(list(alignment("reversal", 8))[7], .25)
        self.assertGreater(list(alignment("persistent", 8))[7], .75)
        self.assertLess(list(alignment("burst", 8))[7], .75)

    def test_bad_parameters_rejected(self):
        for kwargs in (dict(days=0), dict(days=True), dict(seed=-1), dict(scenario="oops")):
            with self.assertRaises(Blocked):
                next(frames(**kwargs))
