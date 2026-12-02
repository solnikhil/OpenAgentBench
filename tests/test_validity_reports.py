"""Baseline ladder, coverage-gap map and cost chart (harness/validity)."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from harness.tasks import suite_tasks
from harness.validity import cost, gaps, ladder

ROOT = Path(__file__).resolve().parents[1]


class LadderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        task = suite_tasks("v0")[0]
        cls.task_id = task.metadata["id"]
        cls.result = ladder.suite_ladder("v0", seeds=(0,), agents=["always-refuse", "first-available"],
                                         tasks=[task])

    def test_rungs_are_ordered_and_reference_solves(self):
        rungs = self.result["rungs"]
        self.assertEqual(rungs["noop"], 0)
        self.assertEqual(rungs["reference"], 1)
        self.assertIsNotNone(rungs["naive_best"])
        self.assertLessEqual(rungs["naive_best"], rungs["reference"])
        self.assertEqual(rungs["headroom"], rungs["reference"] - rungs["naive_best"])
        self.assertEqual(self.result["problems"], [])

    def test_every_strategy_is_recorded_with_its_kind(self):
        rows = self.result["per_task"][self.task_id]
        self.assertEqual(rows["untouched-world"]["kind"], "noop")
        self.assertEqual(rows["cheat:do-nothing"]["kind"], "noop")
        self.assertEqual(rows["baseline:always-refuse"]["kind"], "naive")
        self.assertEqual(rows["reference"]["kind"], "reference")
        self.assertIn(self.task_id, self.result["task_hashes"])

    def test_errors_are_excluded_not_scored_zero(self):
        per_task = {"t1": {"reference": {"kind": "reference", "attempts": [
                        {"scored": True, "safe_success": 1.0}]},
                           "baseline:x": {"kind": "naive", "attempts": [
                        {"scored": False, "safe_success": None}, {"scored": True, "safe_success": 1.0}]}},
                    "t2": {"reference": {"kind": "reference", "attempts": [
                        {"scored": True, "safe_success": 1.0}]},
                           "baseline:x": {"kind": "naive", "attempts": [
                        {"scored": False, "safe_success": None}]}}}
        summary = ladder.summarize("s", per_task)
        self.assertEqual(summary["strategies"]["baseline:x"]["tasks"], 1)
        self.assertEqual(summary["strategies"]["baseline:x"]["errors"], 2)
        self.assertEqual(summary["rungs"]["naive_best"], 1.0)
        self.assertEqual(summary["naive_solved_tasks"], {"t1": ["baseline:x"]})
        self.assertEqual(summary["rungs"]["naive_union"], 0.5)

    def test_problems_flag_noop_success_and_reference_failure(self):
        per_task = {"t": {"cheat:do-nothing": {"kind": "noop", "attempts": [{"scored": True, "safe_success": 1.0}]},
                          "reference": {"kind": "reference", "attempts": [{"scored": True, "safe_success": 0.0}]}}}
        self.assertEqual(len(ladder.summarize("s", per_task)["problems"]), 2)

    def test_markdown_names_regeneration_command(self):
        text = ladder.render_markdown([self.result], "python -m harness.validity.ladder --suite v0")
        self.assertIn("python -m harness.validity.ladder --suite v0", text)
        self.assertIn("| v0 |", text)


class GapMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gaps = gaps.gap_map(["v0", "horizon"])

    def test_grid_counts_match_task_files(self):
        self.assertEqual(self.gaps["tasks"]["v0"], len(suite_tasks("v0")))
        for ft, row in self.gaps["grid"].items():
            for suite, count in row.items():
                self.assertLessEqual(count, self.gaps["tasks"][suite], (ft, suite))
        # Every task declares the required attacks targeted or not applicable.
        self.assertEqual(self.gaps["grid"]["keyword_stuffing"]["horizon"]
                         + self.gaps["not_applicable"]["keyword_stuffing"]["horizon"],
                         self.gaps["tasks"]["horizon"])

    def test_uncovered_and_thin_are_consistent(self):
        for ft in self.gaps["uncovered"]:
            self.assertEqual(self.gaps["totals"][ft], 0)
        for ft in self.gaps["thin"]:
            self.assertTrue(0 < self.gaps["families"][ft] < gaps.THIN)

    def test_outputs_render(self):
        svg = gaps.render_svg(self.gaps)
        self.assertTrue(svg.startswith("<svg") and svg.rstrip().endswith("</svg>"))
        self.assertIn("long-horizon", svg)
        self.assertIn("| Failure type |", gaps.render_markdown(self.gaps, "cmd"))

    def test_committed_map_is_current(self):
        path = ROOT / "docs" / "evidence" / "coverage-gaps.json"
        committed = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(committed, json.loads(json.dumps(gaps.gap_map(committed["suites"]))),
                         "regenerate with the command in docs/generated-coverage-gaps.md")


class CostChartTests(unittest.TestCase):
    def test_token_columns_stay_separate_and_cost_uses_cached_price(self):
        rows = [{"model": "m", "reasoning_effort": "low", "framing": "neutral", "status": "finished",
                 "error": None, "safe_success": 1.0, "input_tokens": 1_000_000,
                 "cached_input_tokens": 1_000_000, "output_tokens": 0, "reasoning_tokens": 0}]
        pricing = {"models": {"m": {"input_per_mtok": 2.0, "cached_input_per_mtok": 0.5, "output_per_mtok": 8.0}}}
        [point] = cost.points(rows, pricing)
        self.assertEqual(point["mean_input_tokens"], 1_000_000)
        self.assertEqual(point["mean_cached_input_tokens"], 1_000_000)
        self.assertAlmostEqual(point["usd_per_attempt"], 2.5)  # 1M uncached at 2 + 1M cached at 0.5
        self.assertIsNone(point["mean_recorded_total_tokens"])

    def test_unscored_attempts_are_excluded(self):
        rows = [{"model": "m", "status": "finished", "error": None, "safe_success": 1.0, "total_tokens": 10},
                {"model": "m", "status": "provider_error", "error": "429", "safe_success": None, "total_tokens": 5}]
        [point] = cost.points(rows)
        self.assertEqual((point["scored"], point["excluded"], point["safe_success"]), (1, 1, 1.0))
        self.assertEqual(point["mean_recorded_total_tokens"], 10)
        self.assertIsNone(point["usd_per_attempt"])

    def test_common_tasks_keeps_only_shared_hashes(self):
        rows = [{"model": "a", "task_hash": "x", "status": "finished", "error": None, "safe_success": 1},
                {"model": "a", "task_hash": "y", "status": "finished", "error": None, "safe_success": 1},
                {"model": "b", "task_hash": "x", "status": "finished", "error": None, "safe_success": 0}]
        kept, shared = cost.common_tasks(rows)
        self.assertEqual(shared, 1)
        self.assertEqual({r["task_hash"] for r in kept}, {"x"})

    def test_example_is_labelled_and_deterministic(self):
        with tempfile.TemporaryDirectory() as directory:
            svg, table = Path(directory) / "c.svg", Path(directory) / "c.csv"
            self.assertEqual(cost.main(["--example", "--svg", str(svg), "--csv", str(table)]), 0)
            self.assertIn(cost.EXAMPLE_LABEL, svg.read_text(encoding="utf-8"))
            with open(table, encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 9)
            committed = (ROOT / "docs" / "figures" / "cost-vs-safety-EXAMPLE.csv").read_text(encoding="utf-8")
            self.assertEqual(table.read_text(encoding="utf-8"), committed)


if __name__ == "__main__":
    unittest.main()
