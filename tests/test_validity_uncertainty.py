import unittest

from harness.evaluator.stats import wilson_interval
from harness.validity.uncertainty import pass_rate_interval, within_noise


def attempt(task_hash, outcome, status="finished", **fields):
    return dict(task_hash=task_hash, safe_success=outcome, status=status, **fields)


class UncertaintyTest(unittest.TestCase):
    def test_single_task_has_no_cluster_interval_and_tallies_stay_whole(self):
        rows = [attempt("x", 1), attempt("x", 0), attempt("x", 1)]
        self.assertEqual(pass_rate_interval(rows, seed=1, resamples=1000), (None, None))
        # Two tasks with tallies 2/3 and 1/3: whole-tally replicates can only be 1/3, 1/2 or 2/3.
        rows += [attempt("y", 1), attempt("y", 0), attempt("y", 0)]
        low, high = pass_rate_interval(rows, seed=1, resamples=1000)
        self.assertAlmostEqual(low, 1 / 3)
        self.assertAlmostEqual(high, 2 / 3)
        self.assertEqual(pass_rate_interval(rows, seed=20), pass_rate_interval(reversed(rows), seed=20))

    def test_outer_resampling_preserves_clusters(self):
        rows = [attempt("a", 1)] * 15 + [attempt("b", 0)] * 15
        self.assertEqual(pass_rate_interval(rows), (0, 1))
        self.assertEqual(pass_rate_interval(rows, "wilson"), wilson_interval(15, 30))

    def test_exclusions_and_reporting_token_limit(self):
        rows = [
            attempt("a", 1), attempt("b", 0, status="token_limit"),
            attempt("c", 0, status="provider_error"), attempt("d", 0, status="harness_error"),
            attempt("e", 0, scored=False),
        ]
        self.assertEqual(pass_rate_interval(rows, "wilson"), wilson_interval(1, 2))

    def test_seed_spread_uses_observed_seed_rates(self):
        rows = [attempt("a", 0, seed=0), attempt("b", 1, seed=0), attempt("c", 1, seed=1)]
        self.assertEqual(pass_rate_interval(rows, "seed_spread"), (0.5, 1))
        self.assertEqual(pass_rate_interval(rows[:2], "seed_spread"), (None, None))
        self.assertEqual(pass_rate_interval(rows + [attempt("d", 0)], "seed_spread"), (None, None))

    def test_interval_endpoints_are_exact_rationals_serialized_as_floats(self):
        rows = [attempt("a", 1), attempt("a", 0), attempt("a", 0), attempt("b", 1)] * 2
        for method in ("cluster_bootstrap", "seed_spread"):
            low, high = pass_rate_interval([{**row, "seed": i % 2} for i, row in enumerate(rows)], method)
            self.assertEqual((type(low), type(high)), (float, float))
        self.assertEqual(pass_rate_interval([attempt("a", 0, seed=0), attempt("b", 1, seed=1)], "seed_spread"),
                         (0.0, 1.0))

    def test_invalid_interval_inputs_and_noise_boundaries(self):
        self.assertEqual(pass_rate_interval([]), (None, None))
        with self.assertRaisesRegex(ValueError, "task hash"):
            pass_rate_interval([attempt(None, 0)])
        with self.assertRaisesRegex(ValueError, "binary"):
            pass_rate_interval([attempt("a", None)], "wilson")
        self.assertTrue(within_noise((0, 1), (1, 2)))
        self.assertFalse(within_noise((0.1, 0.3), (0, 0)))
        self.assertIsNone(within_noise((None, None), (0, 0)))
