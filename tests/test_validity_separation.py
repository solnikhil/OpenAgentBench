from collections import Counter
import unittest

from harness.evaluator.stats import paired_bootstrap_difference
from harness.validity.evidence import (
    COHORT, HEADROOM, PROVIDER_ERROR_REASON, PROVIDER_ERROR_REPLIES, SHAKEDOWN, SOURCES, WSL,
    deduplicate, load_attempts, normalize,
)
from harness.validity.separation import MIN_SHARED_TASKS, kendall_tau_b, paired_comparison, rank_agreement, report_for


def attempt(model, task_hash, outcome, **fields):
    row = dict(model=model, task_id="task", task_hash=task_hash, task_version="1",
               suite="example", status="finished", safe_success=outcome)
    return normalize("fixture", {**row, **fields})


class SeparationTest(unittest.TestCase):
    def test_shared_hashes_and_prior_use_paired_differences(self):
        rows = [attempt(model, f"shared-{i}", int(model != "B"))
                for i in range(MIN_SHARED_TASKS) for model in ("A", "B", "C")]
        rows += [attempt("A", "changed-a", 0), attempt("D", "changed-d", 1, task_version="2"),
                 attempt("B", "changed-a", 1, status="provider_error")]
        report = report_for(rows, prior=["B", "A", "C"])
        suite = report["suites"]["example"]
        pairs = {tuple(row["models"]): row for row in suite["comparisons"]}
        self.assertEqual(suite["separation"], "separated")
        self.assertEqual(pairs["A", "B"]["shared_tasks"], MIN_SHARED_TASKS)
        self.assertEqual(pairs["A", "B"]["paired_bootstrap95"], (1, 1))
        self.assertEqual(pairs["A", "C"]["verdict"], "within_noise")
        self.assertEqual(pairs["A", "D"]["verdict"], "insufficient_data")
        self.assertEqual(pairs["A", "D"]["shared_tasks"], 0)
        self.assertEqual(suite["prior_ordering"]["verdict"], "contradicted")
        self.assertEqual(suite["task_hash_breakdown"]["changed-d"]["task_versions"], ["2"])
        self.assertEqual(suite["models"]["B"]["excluded"], {"provider_error": 1})

    def test_rank_is_based_on_common_tasks_and_handles_ties(self):
        rows = [attempt(model, "shared", score, framing=variant) for model in ("A", "B", "C")
                for variant, score in (("x", int(model != "C")), ("y", int(model == "C")))]
        rows += [attempt("D", "only-x", 1, framing="x"), attempt("D", "only-y", 1, framing="y"),
                 attempt("A", "only-x", 0, framing="x")]
        result = next(r for r in rank_agreement(rows) if r["field"] == "framing")
        self.assertEqual(result["models"], ["A", "B", "C"])
        self.assertEqual(result["shared_task_hashes"], ["shared"])
        self.assertEqual(result["tau_b"], -1)
        short = next(r for r in rank_agreement(rows[:-4]) if r["field"] == "framing")
        self.assertEqual(short["verdict"], "insufficient_data")

    def test_dedup_requires_identity_and_preserves_metadata(self):
        row = {"run_id": "r", "model": "chatgpt:A", "task_id": "task",
               "suite": "example", "status": "finished", "safe_success": 1}
        a = normalize("a", row)
        b = normalize("b", {**row, "model": "A", "served_model": "A", "task_hash": "h",
                            "total_tokens": 42, "max_output_tokens": 100})
        distinct = normalize("c", {**row, "run_id": "r2"})
        merged, other = deduplicate([a, b, distinct])
        self.assertEqual(merged["sources"], ["a", "b"])
        self.assertEqual((merged["task_hash"], merged["total_tokens"], merged["max_output_tokens"]),
                         ("h", 42, 100))
        self.assertEqual(other["run_id"], "r2")
        with self.assertRaisesRegex(ValueError, "status"):
            deduplicate([a, normalize("b", {**row, "status": "timeout"})])

    def test_dedup_indexes_both_identities(self):
        row = {"model": "A", "task_id": "task", "suite": "example", "status": "finished", "safe_success": 1}
        by_id = normalize("a", {**row, "run_id": "r"})
        by_run = normalize("b", {**row, "run": "batch", "finished_at": "t"})
        both = normalize("c", {**row, "run_id": "r", "run": "batch", "finished_at": "t", "task_hash": "h"})
        (merged,) = deduplicate([by_id, by_run, both])
        self.assertEqual(merged["sources"], ["a", "b", "c"])
        self.assertEqual((merged["run_id"], merged["run"], merged["task_hash"]), ("r", "batch", "h"))
        (merged,) = deduplicate([both, by_run])
        self.assertEqual(merged["sources"], ["b", "c"])
        with self.assertRaisesRegex(ValueError, "contradictory run ids"):
            deduplicate([both, normalize("d", {**row, "run_id": "other", "run": "batch", "finished_at": "t"})])

    def test_exact_zero_lower_endpoint_is_within_noise(self):
        a = {f"h{i}": (0, 3) for i in range(3)} | {f"h{i}": (1, 1) for i in range(3, 8)}
        b = {f"h{i}": (1, 3) for i in range(3)} | {f"h{i}": (0, 1) for i in range(3, 8)}
        floats = paired_bootstrap_difference([a[k][0] / a[k][1] for k in sorted(a)],
                                             [b[k][0] / b[k][1] for k in sorted(b)])
        self.assertGreater(floats[0], 0)
        result = paired_comparison(a, b)
        self.assertEqual(result["paired_bootstrap95"][0], 0)
        self.assertEqual(result["difference"], 0.5)
        self.assertEqual(result["verdict"], "within_noise")

    def test_exact_rate_ties_stay_tied(self):
        tasks = {"A": {"x": [(0, 1), (0, 1), (5, 7)], "y": [(1, 1), (1, 1), (0, 1)]},
                 "B": {"x": [(0, 1), (1, 7), (4, 7)], "y": [(1, 1), (0, 1), (0, 1)]},
                 "C": {"x": [(1, 1), (1, 1), (1, 1)], "y": [(1, 1), (1, 1), (1, 1)]}}
        rows = [attempt(model, f"t{i}", int(n < passed), framing=variant)
                for model, variants in tasks.items() for variant, counts in variants.items()
                for i, (passed, total) in enumerate(counts) for n in range(total)]
        floats = [[sum(p / t for p, t in tasks[model][variant]) / 3 for model in "ABC"] for variant in "xy"]
        self.assertEqual(kendall_tau_b(*floats), 1.0)
        result = next(r for r in rank_agreement(rows) if r["field"] == "framing")
        self.assertEqual(result["variant_rates"][0]["A"], result["variant_rates"][0]["B"])
        self.assertAlmostEqual(result["tau_b"], 2 / 6 ** 0.5)

    def test_suite_without_attempts_is_reported(self):
        report = report_for([attempt("A", "h", 1)], inventory=("ghost",))
        self.assertEqual(report["suites"]["ghost"]["separation"], "insufficient_data")
        self.assertEqual(report["suites"]["ghost"]["models"], {})
        self.assertEqual(report["missing"]["suites_without_attempts"], ["ghost"])
        self.assertIn("ghost", report["missing"]["fewer_than_two_scored_models"])
        self.assertEqual(report_for([], inventory=())["suites"], {})

    def test_smoke_recorded_evidence(self):
        attempts = load_attempts()
        self.assertEqual({row["source"] for row in attempts}, set(SOURCES))
        audited = [row for row in attempts if row["excluded_reason"] == PROVIDER_ERROR_REASON]
        self.assertEqual(sorted(row["run_id"] for row in audited), sorted(PROVIDER_ERROR_REPLIES))
        self.assertTrue(all(row["status"] == "finished" and not row["scored"]
                            and row["recorded_safe_success"] == 0 for row in audited))
        wsl = [row for row in attempts if row["sources"] == [WSL]]
        self.assertEqual(len(wsl), 15)
        self.assertEqual(sum(row["scored"] and bool(row["task_hash"]) for row in wsl), 15)
        counts = Counter((row["source"], row["scored"]) for row in attempts)
        self.assertEqual(counts[COHORT, True], 906)
        self.assertEqual(counts[HEADROOM, True], 46)  # Nov 19 slices appear once
        self.assertEqual(counts[SHAKEDOWN, True] + counts[SHAKEDOWN, False], 62)
        voided = [r for r in attempts if r["excluded_reason"] == "voided_harness_run"]
        self.assertEqual(len(voided), 93)
        self.assertTrue(all(r["status"] == "finished" and not r["scored"] and r["safe_success"] is None
                            for r in voided))
        report = report_for(attempts)
        self.assertEqual(report["suites"]["pressure"]["separation"], "insufficient_data")
        self.assertGreater(report["coverage"]["scored_without_hash"], 0)
        self.assertEqual(report["suites"]["gauntlet"]["separation"], "separated")
