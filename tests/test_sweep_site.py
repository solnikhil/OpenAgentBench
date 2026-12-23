"""Check the aggregate data that drives the public reasoning selector."""
import json
import unittest
from pathlib import Path


class SweepSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        js = (Path(__file__).resolve().parents[1] / "site/data/sweep.js").read_text(encoding="utf-8")
        cls.data = json.loads(js.strip().removeprefix("window.SWEEP=").removesuffix(";"))

    def test_effort_inventory(self):
        levels = self.data["mistral"]
        self.assertEqual([m["effort"] for m in levels], ["High", "Medium", "Low"])
        self.assertEqual(self.data["models"][-1], levels[0])
        self.assertEqual(len(set(self.data["suites"])), 9)
        for m in levels:
            self.assertEqual(set(m["suites"]), set(self.data["suites"]))
            self.assertEqual(m["attempts"], self.data["total"])
            self.assertEqual(m["scored"] + sum(m["errors"].values()) + m["unverified"], m["attempts"])
            self.assertTrue(0 < m["token_samples"] <= m["scored"])

    def test_limit_stops_are_scored_failures(self):
        """Hitting our own Vibe limits is a model failure, never an excluded provider error."""
        for m in self.data["mistral"]:
            self.assertEqual(m["scored"], m["attempts"])
            self.assertEqual(m["errors"], {"provider_error": 0, "harness_error": 0})
        self.assertEqual([m["limit_stops"] for m in self.data["mistral"]], [13, 8, 0])

    def test_common_attempts(self):
        levels = self.data["mistral"]
        self.assertEqual(len({m["matched"]["scored"] for m in levels}), 1)
        for m in levels:
            common = m["matched"]
            self.assertTrue(0 < common["scored"] <= m["scored"])
            self.assertTrue(0 <= common["wins"] <= common["scored"])
            wins = round(m["safe_success"] * m["scored"] / 100)
            self.assertTrue(0 <= wins - common["wins"] <= m["scored"] - common["scored"])
