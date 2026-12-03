"""Retirement record (harness/validity/retirement.py, docs/VALIDITY.md section 6)."""
import json
import tempfile
import unittest
from pathlib import Path

from harness.validity import retirement


class RetirementTests(unittest.TestCase):
    def test_committed_record_agrees_with_ladder_and_selections(self):
        self.assertEqual(retirement.check(), [])

    def test_legacy_v0_v1_are_retired(self):
        record = json.loads(retirement.RECORD.read_text(encoding="utf-8"))
        retired = {e["task"] for e in record["tasks"] if e["status"] == "retired"}
        suites = {e["suite"] for e in record["tasks"] if e["status"] == "retired"}
        self.assertEqual(suites, {"v0", "v1"})
        self.assertIn("travel-investigation", retired)

    def _write(self, directory, name, tasks):
        Path(directory, f"{name}.json").write_text(json.dumps({"name": name, "suites": [
            {"suite": "s", "tasks": [{"id": t, "sha256": "h"} for t in tasks]}]}), encoding="utf-8")

    def test_retired_task_in_a_scored_selection_is_a_problem(self):
        with tempfile.TemporaryDirectory() as sel, tempfile.TemporaryDirectory() as lad:
            self._write(sel, "legacy", ["t"])
            self._write(sel, "core", ["t"])
            record = {"tasks": [{"task": "t", "suite": "s", "sha256": "h", "status": "retired"}]}
            problems = retirement.check(record, lad, sel)
            self.assertTrue(any("scored selection" in p for p in problems))

    def test_unrecorded_saturated_task_is_a_problem(self):
        with tempfile.TemporaryDirectory() as sel, tempfile.TemporaryDirectory() as lad:
            self._write(sel, "core", ["t"])
            Path(lad, "s.json").write_text(json.dumps({"suite": "s", "task_hashes": {"t": "h"},
                                                       "naive_solved_tasks": {"t": ["baseline:x"]}}),
                                           encoding="utf-8")
            problems = retirement.check({"tasks": []}, lad, sel)
            self.assertTrue(any("not in the retirement record" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
