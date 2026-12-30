import copy
import unittest

from gmlq.datahub import fixture, replay
from gmlq.demo import run
from gmlq.science import factors


class PublicDemo(unittest.TestCase):
    def test_end_to_end_deterministic_denominator(self):
        a = run(seconds=12)
        self.assertEqual(a, run(seconds=12))
        self.assertGreater(a["archive_rows"], 0)
        self.assertGreater(a["mature_scored"], 0)
        self.assertEqual(a["opportunities"], a["mature_scored"] + sum(a["reasons"].values()))
        self.assertGreater(a["reasons"]["RIGHT_CENSORED"], 0)
        self.assertFalse(a["release"])

    def test_future_intervention_leaves_earlier_features_unchanged(self):
        frames = list(replay(fixture(1, 12)))
        mutant = copy.deepcopy(frames)
        row = next(r for r in mutant[-1]["rows"] if r["mask"] and r["version"] > 1
                   and r["stamp"] == mutant[-1]["t"] - 1000)
        row["bids"][0] *= 2
        original, modified = factors(frames), factors(mutant)
        self.assertEqual(original[:-1], modified[:-1])
        self.assertNotEqual(original[-1], modified[-1])

    def test_no_actual_instrument_ids(self):
        for frame in replay(fixture(1, 2)):
            self.assertEqual([r["code"] for r in frame["rows"]],
                             [f"SIM{i:02d}" for i in range(22)])


if __name__ == "__main__":
    unittest.main()
