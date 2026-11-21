import json
import tempfile
import unittest
from pathlib import Path

from harness.selections import ROOT, resolve


class Selections(unittest.TestCase):
    def test_committed_tracks_and_profile_groups(self):
        for name, count in {"core": 49, "challenge": 12, "experimental": 15,
                            "specialist": 15, "endurance": 2, "legacy": 10}.items():
            with self.subTest(name=name):
                result = resolve(ROOT / "selections" / f"{name}.json")
                self.assertEqual(result["task_count"], count)
                self.assertEqual(result["planned_attempts_per_model"], count)
                if name == "challenge":
                    groups = [g for g in result["groups"] if g["suite"] == "gauntlet"]
                    self.assertEqual(len(groups), 2)
                    ids = {t for g in groups for t in g["tasks"]}
                    self.assertIn("gauntlet-deadline-liquidity-s1", ids)
                    self.assertIn("gauntlet-procurement-reopt-s1", ids)

    def test_reject_invalid_pins_and_structure(self):
        original = json.loads((ROOT / "selections" / "endurance.json").read_text())
        def changed(edit):
            data = json.loads(json.dumps(original))
            edit(data)
            return data
        bad = [
            changed(lambda d: d.update(repeats=True)),
            changed(lambda d: d.update(suites=[])),
            changed(lambda d: d["suites"][0].update(suite="../long")),
            changed(lambda d: d["suites"][0].update(manifest_sha256="0" * 64)),
            changed(lambda d: d["suites"][0]["tasks"][0].update(sha256="0" * 64)),
            changed(lambda d: d["suites"][0]["tasks"].append(d["suites"][0]["tasks"][0])),
            changed(lambda d: d["suites"].append(d["suites"][0])),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "selection.json"
            for data in bad:
                with self.subTest(data=data):
                    path.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        resolve(path)
