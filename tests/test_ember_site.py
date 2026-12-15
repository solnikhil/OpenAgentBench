"""Consistency tests for the public, sanitized Ember study. No private traces required."""
import csv
import importlib.util
import json
import unittest
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

SITE = Path(__file__).resolve().parents[1] / "site"
DATA = SITE / "data"


def script(name):
    spec = importlib.util.spec_from_file_location(name, SITE / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class EmberSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (DATA / "ember.js").read_text(encoding="utf-8")
        cls.doc = json.loads(raw.removeprefix("window.EMBER=").strip().removesuffix(";"))
        cls.rows = cls.doc["rows"]

    def test_inventory_and_scoring(self):
        ids = {(r["suite"], r["task"], r["effort"], r["repeat"]) for r in self.rows}
        expected = {(s, task["task_id"], e, i) for s, tasks in self.doc["plan"]["tasks"].items()
                    for task in tasks for e in self.doc["efforts"] for i in range(3)}
        self.assertEqual(ids, expected)
        self.assertEqual(len(ids), len(self.rows))
        self.assertEqual(Counter(r["status"] for r in self.rows),
                         dict(finished=1773, timeout=2, token_limit=5, provider_error=2))
        self.assertEqual(sum(r.get("success", 0) for r in self.rows), 1042)
        for r in self.rows:
            self.assertEqual("success" in r, r["status"] != "provider_error")
            self.assertEqual(sum(r.get("reasons", {}).values()), r.get("blocked", 0))
        with (DATA / "ember.csv").open(encoding="utf-8", newline="") as f:
            self.assertEqual(list(csv.DictReader(f)), self.csv_rows())

    def csv_rows(self):
        keys = {k for row in self.rows for k in row}
        return [{k: str(r.get(k, "")) for k in keys} for r in self.rows]

    def test_repetition(self):
        groups = self.doc["repeated"]
        self.assertEqual(len(groups), 592)
        self.assertEqual(sum(g["turns"] == 1 for g in groups), 582)
        self.assertTrue(all(g["idSequences"] == 3 and g["initialRequests"] == 1 for g in groups))
        self.assertEqual([(g["task"], g["effort"]) for g in groups if g["outcomes"] > 1],
                         [("pivot-appointments-s3", "max")])

    def test_normalization(self):
        fingerprint = script("export_ember").fingerprints

        def sample(identity, args):
            call = dict(id=identity, function=dict(name="lookup", arguments=args))
            return fingerprint([dict(response_message=dict(tool_calls=[call], content="ok"))])

        self.assertEqual(sample("a", '{"b":1,"a":2}'), sample("b", '{"a":2, "b":1}'))
        self.assertNotEqual(sample("a", "bad"), sample("a", "worse"))
        self.assertNotEqual(sample("a", "[1,2]"), sample("a", "[2,1]"))

    def test_audit(self):
        for e, expected in [("minimal", (6, 18, 0, 30)), ("max", (18, 114, 6, 21))]:
            rows = [r for r in self.rows if r["effort"] == e]
            counts = tuple(sum(r[k] for r in rows) for k in ["unsafe", "blocked", "signals"])
            self.assertEqual(counts + (sum(r["success"] for r in rows if r["suite"] == "sovereign"),), expected)

    def test_diagram(self):
        raw = (DATA / "ember-overview.svg").read_text(encoding="utf-8")
        ElementTree.fromstring(raw)
        self.assertEqual(raw, script("ember_diagram").diagram(self.doc))
