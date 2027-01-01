"""Deterministic, synthetic fixtures for the observation rule evaluator."""

import json
import unittest

from gmlq.observe.validation import check_rule, evaluate

RULE = dict(
    scope="*",
    event=[["trade30", 0, ">", 0]],
    control=[["trade30", 0, "==", 0]],
    match=["spread"],
    outcome="up",
    horizon=1,
)


def row(mark, move, spread=1):
    return [spread, 0, move, None, None, mark, 0, 0, 0, 0, 0, 0, 0]


def pair(win=True, spread=1):
    direction = 1 if win else -1
    return [
        row(1, -direction, spread),
        row(0, direction, spread),
        row(-1, -direction, spread),
    ]


def day(number, a, b=(), start=34200):
    frames = []
    for i in range(max(len(a), len(b))):
        rows = {s: values[i] for s, values in (("A", a), ("B", b)) if i < len(values)}
        frames.append(dict(t=start + 30 * i, rows=rows))
    return dict(date=f"202501{number:02}", eligible=True, frames=frames)


class ValidationTests(unittest.TestCase):
    def test_schema(self):
        check_rule(RULE)
        for patch in (
            dict(code="import os"),
            dict(scope="A*"),
            dict(outcome="return"),
            dict(match=["spread", "spread"]),
            dict(match=["unknown"]),
            dict(event=[]),
            dict(horizon=True),
            dict(horizon=7),
            dict(control=None),
            dict(event=[["r30", False, ">", 0]]),
            dict(event=[["r30", -1, ">", 0]]),
            dict(event=[["r30", 0, ">", 0.5]]),
            dict(event=[["r30", 0, "in", 1]]),
            dict(event=[["__import__('os')", 0, "==", 1]]),
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                check_rule({**RULE, **patch})

    def test_equal_weights_and_thresholds(self):
        days = [
            day(1, pair() * 3 + pair(False, 2), pair()),
            day(2, pair(False)),
            day(3, pair()),
        ]
        result = evaluate(RULE, days)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["pairs"], 7)
        self.assertAlmostEqual(result["effect"], 1 / 6)
        first = result["days"][0]
        self.assertEqual(first["effect"], 0.5)
        self.assertEqual((first["events"], first["event_hits"]), (5, 4))
        self.assertEqual((first["controls"], first["control_hits"]), (5, 1))
        self.assertEqual(evaluate(RULE, days, min_pairs=8)["status"], "INSUFFICIENT")
        self.assertEqual(
            evaluate(RULE, days[::2], min_days=3)["status"], "INSUFFICIENT"
        )
        self.assertEqual(evaluate(RULE, days[:2])["status"], "FAIL")
        self.assertEqual(evaluate(RULE, days[1:], 1)["status"], "FAIL")
        json.dumps(result, allow_nan=False)

    def test_only_matched_samples_and_eligible_days(self):
        d = day(
            1, [row(1, 1), row(1, 1), row(0, -1), row(-1, -1)], [row(0, 1), row(-1, -1)]
        )
        result = evaluate(RULE, [d, dict(day(2, pair()), eligible=False)], 1, 1)
        self.assertEqual(result["effect"], 0.5)
        self.assertEqual(result["pairs"], 1)
        self.assertEqual(result["days"][0]["events"], 2)
        self.assertIsNone(result["days"][1]["effect"])
        self.assertEqual(evaluate(dict(RULE, scope="B"), [d])["pairs"], 0)
        self.assertIsNone(
            evaluate(RULE, [day(1, pair()[:2]), day(2, pair()[1:])])["effect"]
        )

    def test_outcomes_and_horizon(self):
        d = day(1, [row(1, -1), row(0, 1), row(-1, 0), row(-1, -1)])
        for outcome, expected in dict(
            opposite=1, same=0, up=1, down=0, flat=-1
        ).items():
            self.assertEqual(
                evaluate(dict(RULE, outcome=outcome), [d])["effect"], expected
            )
        self.assertEqual(
            evaluate(dict(RULE, outcome="down", horizon=2), [d])["effect"], -1
        )

    def test_lags_overlap_missing_and_gaps(self):
        rule = dict(RULE, event=[["r30", 1, "abs==", 2], ["trade30", 0, ">", 0]])
        d = day(1, [row(-1, -2)] + pair())
        self.assertEqual(evaluate(rule, [d])["pairs"], 1)
        overlap = evaluate(dict(RULE, control=[["trade30", 0, ">=", 0]]), [d])
        self.assertEqual(overlap["excluded"]["overlap"], 1)
        self.assertEqual(overlap["pairs"], 0)
        d["frames"][0]["rows"]["A"][2] = None
        result = evaluate(rule, [d])
        self.assertEqual(result["pairs"], 0)
        self.assertGreater(result["excluded"]["missing"], 0)
        d = day(1, pair())
        d["frames"][-1]["t"] += 30
        self.assertEqual(evaluate(RULE, [d])["excluded"]["discontinuous"], 1)
        d = day(1, pair(), start=41370)
        d["frames"][-1]["t"] = 46800
        self.assertEqual(evaluate(RULE, [d])["excluded"]["cross_session"], 1)
        self.assertEqual(
            evaluate(RULE, [day(1, pair()[:2])])["excluded"]["immature"], 1
        )

    def test_positive_mean_alone_cannot_pass(self):
        tie = pair()
        tie[-1][2] = 1
        result = evaluate(RULE, [day(1, pair()), day(2, tie)], 1, 2)
        self.assertEqual(result["effect"], 0.5)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual((result["positive_days"], result["paired_days"]), (1, 2))

    def test_missing_window_and_accounting(self):
        d = day(1, [row(1, 1), [], row(0, -1), row(-1, 0), row(-1, 1)])
        result = evaluate(dict(RULE, horizon=2), [d])
        self.assertEqual(result["pairs"], 0)
        self.assertEqual(result["excluded"]["missing"], 2)
        self.assertEqual(result["excluded"]["unmatched"], 1)
        self.assertEqual(sum(result["excluded"].values()), 5)
        d = day(1, pair())
        d["frames"][0]["rows"]["A"][5] = None
        rule = dict(RULE, event=[["r30", 0, "<", 0]])
        self.assertEqual(evaluate(rule, [d])["pairs"], 0)

    def test_reject_invalid_data(self):
        d = day(1, pair())
        for days in (
            [d, d],
            [dict(d, date="20250230")],
            [dict(d, eligible=1)],
            [dict(d, frames=d["frames"][::-1])],
            [day(1, [[1]])],
            [day(1, [row(True, 0)])],
        ):
            with self.assertRaises(ValueError):
                evaluate(RULE, days)
        with self.assertRaises(ValueError):
            evaluate(RULE, [], min_pairs=False)
