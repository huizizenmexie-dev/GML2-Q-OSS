"""Presentation checks use only synthetic score summaries."""
import unittest
from html.parser import HTMLParser

from gmlq.research.report import render


class Elements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.summary = dict(scenario="burst", seed=17, days=8, frames=80, mode="offline", cards=[])
        self.card = dict(
            id="TEST", claim='<img src="https://invalid/"> & 1', status="DELIVERED",
            clocks={f"T{i}": dict(day=i+3, utc="test", t=0) for i in range(4)},
            validation=dict(status="PASS", mean_gain=.05, n=14, placebo_gain=-.1),
            shadow=[dict(day=day, age=day-3, phase="tight", n=0 if value is None else 3,
                         gain=value) for day, value in [(4, .1), (5, 0.), (6, None), (7, -.1)]],
            final=[dict(day=7, age=1, phase="tight", n=2, gain=.0123)],
            lifetime=dict(pattern="insufficient", delta=.02, windows=[dict(
                start=1, end=5, delay=0, status="partial", days=3, n=9, mean_gain=None)]),
            comparison=dict(n=2, factor_gain=.0123, rule_gain=-.1),
        )

    def test_output_is_static_and_escaped(self):
        self.summary["cards"] = [self.card]
        report = render(self.summary)
        self.assertEqual(render(self.summary), report)
        parser = Elements()
        parser.feed(report)
        self.assertFalse(any(tag in ("script", "img", "iframe") for tag, _ in parser.tags))
        self.assertIn("&lt;img", report)
        self.assertIn("&amp;", report)
        self.assertIn("+0.1123", report)
        self.assertIn("缺测", report)
        self.assertIn("0.0000", report)
        self.assertIn("3/5", report)
        for i in range(4):
            self.assertIn(f"T{i}", report)

    def test_no_cards_or_no_handoff(self):
        self.assertIn("尚未登记", render(self.summary))
        card = self.card | dict(status="REJECTED", clocks={"T0": self.card["clocks"]["T0"]},
                                shadow=[], final=[], comparison=dict(n=0, factor_gain=None, rule_gain=None))
        self.summary["cards"] = [card, card | dict(id="NEXT")]
        result = render(self.summary)
        self.assertIn("NEXT", result)
        self.assertIn("未交付", result)
        self.assertNotIn("None", result)
