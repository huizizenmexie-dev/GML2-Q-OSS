"""End-to-end checks use hypothetical inputs and synthetic paths only."""
from pathlib import Path
import json
import tempfile
import unittest

from gmlq.research.engine import Design, experiment
from gmlq.research.agents import Local
from gmlq.research.protocol import validate_registration
from gmlq.research.run import run, verify


class Trials(unittest.TestCase):
    def test_shadow_starts_before_delivery(self):
        r = experiment(Design(days=15), Local())
        card = r['cards'][0]
        self.assertEqual([card['clocks'][k]['day'] for k in ('T0','T1','T2','T3')], [3,6,7,8])
        self.assertEqual(card['shadow'][0]['day'], 4)
        self.assertEqual(card['final'][0]['day'], 9)
        self.assertTrue(all(a['day'] >= 9 for a in card['final']))
        self.assertGreater(card['lifetime']['early']['mean_gain'], .01)
        self.assertGreater(card['comparison']['n'], 0)

    def test_null_is_kept_without_handoff(self):
        agent = Local()
        result = experiment(Design(scenario='null', days=8), agent)
        card = result['cards'][0]
        self.assertEqual(card['status'], 'REJECTED')
        self.assertNotIn('T2', card['clocks'])
        self.assertEqual(len(card['shadow']), 5)
        self.assertFalse(card['final'])

    def test_replay_and_changed_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'example'
            run(Design(days=10), out)
            verify(out)
            with self.assertRaises(FileExistsError):
                run(Design(days=10), out)
            path = out / 'summary.json'
            path.write_text('{}', encoding='utf-8')
            with self.assertRaises(ValueError):
                verify(out)

    def test_observer_and_miner_never_see_blind_records(self):
        local = Local()
        visits = []
        def peer(role, req):
            visits.append(role)
            forbidden = {"scenario", "seed", "shadow", "outcomes", "future", "labels", "clocks"}
            self.assertTrue(forbidden.isdisjoint(req))
            self.assertNotIn("SIM12", json.dumps(req))
            if role == "astra":
                self.assertEqual(len(req["rows"]), 12)
                self.assertNotIn("up", req["rows"][0])
                return local(role, req)
            self.assertEqual(req["validation"]["status"], "PASS")
            self.assertEqual(len(req["development_only"]), 3)
            return {"action": "compose", "weights": {"book": 211, "flow": 20}, "reason": "try"}
        s = experiment(Design(days=10), peer)
        self.assertEqual(visits, ["astra"] * 30 + ["grokbot"])
        c = s["cards"][0]
        self.assertEqual(c["factor"]["weights"]["book"], 211)
        self.assertEqual(c["frozen"][0]["day"], 8)
        self.assertEqual([d["day"] for d in c["final"]], [9, 10])
        self.assertEqual(c["comparison"]["n"], 80)

    def test_abstain_and_early_registration(self):
        def abstain(role, req):
            return {"action": "abstain", "note": "no idea"}
        self.assertFalse(experiment(Design(days=1), abstain)["cards"])

        def early(role, req):
            if role == "grokbot":
                return {"action": "decline", "reason": "not enough"}
            return dict(action="register", note="trial", cards=[
                dict(id="First", claim="a", mechanism="b", falsifier="c",
                     rule=dict(feature="book", direction=1, min_abs=0, state="any")),
                dict(id="Second", claim="a", mechanism="b", falsifier="c",
                     rule=dict(feature="book", direction=-1, min_abs=0, state="any"))])

        a, b = experiment(Design(days=6), early)["cards"]
        self.assertEqual(a["intraday"]["plan"], 30)
        self.assertEqual(a["shadow"][0]["day"], 2)
        self.assertEqual(a["status"], "NOT_MINED")
        self.assertEqual(b["status"], "REJECTED")
        self.assertEqual(len(b["shadow"]), 5)

    def test_lag_changes_readiness_not_the_shadow(self):
        def simulate(lag):
            plan = Design(days=11, delivery_lag=lag, mine_lag=0)
            return experiment(plan, Local())["cards"][0]
        now, later = simulate(0), simulate(4)
        self.assertEqual(now["shadow"], later["shadow"])
        self.assertEqual(now["frozen"], later["frozen"])
        self.assertEqual(later["final"][0]["day"], 11)
        self.assertEqual(now["final"][0]["day"], 7)
        self.assertEqual(later["final"][0]["gain"], now["final"][-1]["gain"])

    def test_incomplete_windows_and_missing_pairs(self):
        card = experiment(Design(days=5), Local())["cards"][0]
        self.assertEqual(card["status"], "PENDING")
        self.assertEqual(card["validation"]["status"], "INCOMPLETE")
        self.assertEqual(card["lifetime"]["windows"][0]["status"], "partial")
        self.assertEqual(card["validation"]["n"], 92)
        self.assertEqual(card["validation"]["daily"][0]["reasons"], {"NO_START": 1, "NO_END": 1})

    def test_exchange_abort_is_not_an_offline_fallback(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch(
            "gmlq.research.agents.time.monotonic", side_effect=[0, 2]
        ):
            out = Path(tmp) / "out"
            with self.assertRaises(TimeoutError):
                run(Design(days=1, roles=("astra",)), out, exchange=Path(tmp)/"box", timeout=1)
            self.assertTrue((out/"incomplete.json").exists())
            self.assertFalse((out/"outcomes.jsonl").exists())
            self.assertFalse((out/"manifest.json").exists())

    def test_invalid_rules_and_factors(self):
        from gmlq.research.protocol import validate_mining
        for weights in ({"future": 3}, {"book": 401}, {"flow": True}, {}, {"trade": float("nan")}):
            with self.assertRaises(ValueError):
                validate_mining({"action": "compose", "weights": weights, "reason": "test"})
        with self.assertRaises(ValueError):
            validate_registration({"action": "register", "note": "x", "cards": [
                dict(id="A", claim="a", mechanism="b", falsifier="c",
                     rule=dict(feature="future", direction=1, min_abs=0, state="any"))]})

    def test_reforged_file_list_still_fails_replay(self):
        from hashlib import sha256
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "a"
            run(Design(days=4), out)
            manifest = out/"manifest.json"
            data = json.loads(manifest.read_bytes())
            (out/"outcomes.jsonl").write_bytes(b"")
            data["files"]["outcomes.jsonl"] = sha256(b"").hexdigest()
            manifest.write_text(json.dumps(data), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "replay mismatch"):
                verify(out)

    def test_neutral_probabilities_and_right_edge(self):
        from gmlq.research.scoring import daily
        row = dict(reason="OK", phase="tight", p=dict(final=500), y=0)
        out = daily([row], 4, 3, "final")
        self.assertEqual(out["gain"], 0)
        self.assertEqual(out["directional_n"], 0)
        self.assertIsNone(out["agreement"])
        self.assertEqual(experiment(Design(days=2), Local())["cards"], [])
