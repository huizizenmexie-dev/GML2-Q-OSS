"""End-to-end checks for the offline research loop, without any model service."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from gmlq.observe.demo import fixture, sample
from gmlq.observe.loop import run


class ObserveLoopTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / "trial"
        self.days = sample()

    def test_disjoint_rounds_and_conditional_mining(self):
        calls = []

        def peer(role, request):
            calls.append(role)
            if role == "observe":
                self.assertNotIn("validation", request)
                if request["frame"] == 1:
                    self.assertIsNone(request["previous"])
                    self.assertEqual(request["notes"], [])
                    self.assertEqual(request["earlier_claims"], [])
            else:
                self.assertEqual(request["validation"]["status"], "PASS")
                self.assertNotIn("holdout", request)
                self.assertTrue((self.out / "round-001.frozen.json").is_file())
            return fixture(role, request)

        result = run(self.days, self.out, peer, rounds=2)
        self.assertEqual(calls, ["observe"] * 36 + ["mine"] + ["observe"] * 36)
        self.assertEqual(result["requests"], 73)
        first, second = result["rounds"]
        self.assertLess(max(first["holdout"]), min(second["discovery"]))
        self.assertEqual(first["decisions"][0]["status"], "HOLDOUT_PASS")
        self.assertEqual(second["decisions"][0]["status"], "FAIL")
        self.assertNotIn("holdout", second["decisions"][0])
        self.assertEqual(run(self.days, self.out, None, rounds=2), result)

    def test_holdout_changes_only_the_final_score(self):
        def collect(days, path):
            requests = []

            def peer(role, message):
                requests.append((role, message))
                return fixture(role, message)

            result = run(days, path, peer)
            return requests, result["rounds"][0]["decisions"][0]["status"]

        baseline, status = collect(self.days, self.out)
        self.assertEqual(status, "HOLDOUT_PASS")
        for i in (3, 4):
            self.days[i]["frames"] = self.days[i + 5]["frames"]
        changed, status = collect(self.days, self.out.parent / "second")
        self.assertEqual(changed, baseline)
        self.assertEqual(status, "HOLDOUT_FAIL")

    def test_resume_reuses_receipts_and_detects_tampering(self):
        calls = []

        def peer(role, request):
            if role == "observe":
                n = request["frame"]
                calls.append(n)
                if n == 7 and calls.count(7) == 1:
                    raise TimeoutError("interrupted")
            return fixture(role, request)

        with self.assertRaises(TimeoutError):
            run(self.days, self.out, peer)
        self.assertEqual(len(list(self.out.glob("q*.json"))), 6)
        run(self.days, self.out, peer)
        self.assertEqual(calls, list(range(1, 8)) + list(range(7, 37)))
        path = self.out / "q000001.json"
        receipt = json.loads(path.read_bytes())
        receipt["reply"]["note"] = "edited"
        path.write_text(json.dumps(receipt), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "receipt mismatch"):
            run(self.days, self.out, None)

    def test_unspecified_or_underpowered_cards_skip_miner(self):
        def peer(role, message):
            self.assertEqual(role, "observe")
            reply = fixture(role, message)
            if reply["cards"]:
                reply["cards"].append(dict(reply["cards"][0], rule=None))
            return reply

        result = run(self.days, self.out, peer, min_pairs=1000)
        decisions = result["rounds"][0]["decisions"]
        self.assertEqual(
            [d["status"] for d in decisions], ["INSUFFICIENT", "NEEDS_SPEC"]
        )
        self.assertTrue(all("holdout" not in d for d in decisions))

    def test_ineligible_day_is_skipped_and_bad_plans_stop_before_model(self):
        self.days[0]["eligible"] = False
        with self.assertRaisesRegex(ValueError, "insufficient eligible days"):
            run(self.days, self.out, None, rounds=2)
        with self.assertRaisesRegex(ValueError, "budget below observation count"):
            run(self.days, self.out, None, limit=35)
        self.assertFalse(self.out.exists())
        result = run(self.days, self.out, fixture)
        self.assertEqual(result["excluded"], [self.days[0]["date"]])
        self.assertEqual(result["rounds"][0]["discovery"], [self.days[1]["date"]])


if __name__ == "__main__":
    unittest.main()
