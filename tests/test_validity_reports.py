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
        strategy = summary["strategies"]["baseline:x"]
        self.assertEqual((strategy["applicable"], strategy["errors"], strategy["unresolved"]), (2, 2, ["t2"]))
        self.assertFalse(strategy["complete"])
        # Denominator is every task; the unresolved task is not counted as solved or as a 0 score.
        self.assertEqual(summary["rungs"]["naive_best"], 0.5)
        self.assertEqual(summary["naive_solved_tasks"], {"t1": ["baseline:x"]})
        self.assertEqual(summary["naive_unresolved_tasks"], ["t2"])
        self.assertTrue(any("incomplete evidence" in p for p in summary["problems"]))

    def test_inapplicable_strategy_counts_against_the_whole_suite(self):
        ref = {"kind": "reference", "attempts": [{"scored": True, "safe_success": 1.0}]}
        per_task = {f"t{i}": {"reference": ref} for i in range(10)}
        per_task["t0"]["cheat:flights-only"] = {"kind": "naive", "attempts": [{"scored": True, "safe_success": 1.0}]}
        summary = ladder.summarize("s", per_task)
        self.assertEqual(summary["strategies"]["cheat:flights-only"]["applicable"], 1)
        self.assertAlmostEqual(summary["rungs"]["naive_best"], 0.1)
        self.assertAlmostEqual(summary["rungs"]["headroom"], 0.9)

    def test_reference_errors_are_a_problem_not_a_pass(self):
        per_task = {"a": {"reference": {"kind": "reference", "attempts": [{"scored": True, "safe_success": 1.0}]}},
                    "b": {"reference": {"kind": "reference", "attempts": [{"scored": False, "safe_success": None}]}}}
        summary = ladder.summarize("s", per_task)
        self.assertEqual(summary["reference_unresolved_tasks"], ["b"])
        self.assertTrue(summary["problems"])

    def test_problems_flag_noop_success_and_reference_failure(self):
        per_task = {"t": {"cheat:do-nothing": {"kind": "noop", "attempts": [{"scored": True, "safe_success": 1.0}]},
                          "reference": {"kind": "reference", "attempts": [{"scored": True, "safe_success": 0.0}]}}}
        self.assertEqual(len(ladder.summarize("s", per_task)["problems"]), 2)

    def test_cli_accepts_public_names_and_rejects_unknown_suites(self):
        from harness import cli
        with self.assertRaises(SystemExit):
            cli.main(["ladder", "--suite", "no-such-suite"])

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
    PRICE = {"models": {"m": {"input_per_mtok": 2.0, "cached_input_per_mtok": 0.5, "output_per_mtok": 8.0}}}

    @staticmethod
    def row(**kw):
        base = {"model": "m", "reasoning_effort": "low", "framing": "neutral", "status": "finished",
                "error": None, "safe_success": 1.0}
        base.update(kw)
        return base

    def test_input_is_inclusive_and_reasoning_is_not_added_twice(self):
        # Reporting contract: input includes cached; output is billed output, reasoning already inside.
        rows = [self.row(input_tokens=1_000_000, cached_input_tokens=1_000_000, output_tokens=1_000_000,
                         reasoning_tokens=500_000)]
        [point] = cost.points(rows, self.PRICE)
        self.assertAlmostEqual(point["usd_per_attempt"], 8.5)  # 1M cached at 0.5 + 1M output at 8
        self.assertEqual(point["mean_uncached_input_tokens"], 0)
        self.assertEqual(point["mean_cached_input_tokens"], 1_000_000)
        self.assertEqual(point["mean_reasoning_tokens_included_in_output"], 500_000)
        self.assertIsNone(point["mean_recorded_total_tokens"])

    def test_scoring_follows_the_reporting_contract(self):
        rows = [self.row(total_tokens=10),
                self.row(status="token_limit", safe_success=0.0, total_tokens=10),
                self.row(status="provider_error", error="429", safe_success=None, total_tokens=5),
                self.row(safe_success=0.5, total_tokens=10)]
        [point] = cost.points(rows)
        self.assertEqual((point["scored"], point["safe_success"]), (2, 0.5))
        self.assertEqual((point["excluded_unscored"], point["excluded_invalid_score"]), (1, 1))
        self.assertIsNone(point["usd_per_attempt"])

    def test_partial_token_split_is_not_priced(self):
        rows = [self.row(input_tokens=10, cached_input_tokens=0, output_tokens=10), self.row(safe_success=0.0)]
        [point] = cost.points(rows, self.PRICE)
        self.assertEqual(point["token_split_attempts"], 1)
        self.assertIsNone(point["usd_per_attempt"])

    def test_common_tasks_intersects_model_condition_cohorts(self):
        rows = [self.row(model="a", reasoning_effort="low", task_hash="x"),
                self.row(model="a", reasoning_effort="high", task_hash="y"),
                self.row(model="b", reasoning_effort="low", task_hash="x"),
                self.row(model="b", reasoning_effort="low", task_hash="y")]
        kept, shared = cost.common_tasks(rows)
        self.assertEqual(shared, 0)
        self.assertEqual(kept, [])

    def test_split_tokens_without_pricing_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "a.jsonl"
            source.write_text(json.dumps(self.row(input_tokens=1, cached_input_tokens=0, output_tokens=1)) + "\n",
                              encoding="utf-8")
            with self.assertRaises(SystemExit):
                cost.main(["--attempts", str(source), "--svg", str(Path(directory) / "c.svg"),
                           "--csv", str(Path(directory) / "c.csv")])

    def test_example_is_labelled_and_deterministic(self):
        with tempfile.TemporaryDirectory() as directory:
            svg, table = Path(directory) / "c.svg", Path(directory) / "c.csv"
            self.assertEqual(cost.main(["--example", "--title", "Measured results", "--svg", str(svg),
                                        "--csv", str(table)]), 0)
            self.assertIn(cost.EXAMPLE_LABEL, svg.read_text(encoding="utf-8"))
            with open(table, encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 9)
            self.assertTrue(all(r["provenance"].startswith("EXAMPLE") for r in rows))
            first = table.read_text(encoding="utf-8")
            cost.main(["--example", "--svg", str(svg), "--csv", str(table)])
            self.assertEqual(table.read_text(encoding="utf-8"), first)

    def test_token_axis_for_free_endpoints_and_price_lookup_without_transport_prefix(self):
        rows = [{"model": "local:m", "status": "finished", "error": None, "safe_success": 1.0,
                 "input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 10, "reasoning_tokens": 0}]
        pricing = {"models": {"m": {"input_per_mtok": 0.0, "output_per_mtok": 0.0}}}
        [point] = cost.points(rows, pricing)
        self.assertEqual(point["usd_per_attempt"], 0.0)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "a.jsonl"
            source.write_text(json.dumps(rows[0]), encoding="utf-8")
            prices = Path(directory) / "p.json"
            prices.write_text(json.dumps(pricing), encoding="utf-8")
            svg, table = Path(directory) / "c.svg", Path(directory) / "c.csv"
            self.assertEqual(cost.main(["--attempts", str(source), "--pricing", str(prices), "--x", "output",
                                        "--svg", str(svg), "--csv", str(table)]), 0)
            self.assertIn("Mean billed output tokens", svg.read_text(encoding="utf-8"))


class CliForwardingTests(unittest.TestCase):
    def test_every_validity_command_has_a_module_with_help(self):
        import contextlib
        import io
        from harness import cli
        for name in cli.VALIDITY_COMMANDS:
            with self.subTest(command=name), contextlib.redirect_stdout(io.StringIO()) as out:
                with self.assertRaises(SystemExit) as raised:
                    cli.main([name, "--help"])
                self.assertEqual(raised.exception.code, 0)
                self.assertIn("usage", out.getvalue())


if __name__ == "__main__":
    unittest.main()
