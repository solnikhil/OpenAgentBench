"""Statistical definitions against analytic identities and limiting cases."""
import math
import unittest

from harness.evaluator.stats import (bounded_mean_interval, paired_bootstrap_difference,
                                     student_t_cdf, student_t_quantile, pass_hat_k_item)


class StatisticalBoundaryTests(unittest.TestCase):
    def test_hoeffding_boundary_does_not_claim_certainty(self):
        self.assertEqual(bounded_mean_interval([1.0]), (0.0, 1.0))
        self.assertEqual(bounded_mean_interval([]), (None, None))
        lo, hi = bounded_mean_interval([1.0] * 100)
        self.assertLess(lo, 1.0)
        self.assertEqual(hi, 1.0)
        radius = math.sqrt(math.log(40) / 200)
        self.assertAlmostEqual(lo, 1 - radius)

    def test_invalid_observations_rejected(self):
        for v in (float("nan"), float("inf"), -0.1, 1.1, True):
            with self.subTest(v=v), self.assertRaises(ValueError):
                bounded_mean_interval([v])

    def test_t_quantile_known_values(self):
        self.assertAlmostEqual(student_t_quantile(0.975, 1), 12.7062047364, places=6)
        self.assertAlmostEqual(student_t_quantile(0.975, 10), 2.2281388520, places=6)
        self.assertAlmostEqual(student_t_cdf(0, 10), 0.5)

    def test_pairs_preserve_shared_family_effect(self):
        a = [0.1, 0.5, 0.9]
        self.assertEqual(paired_bootstrap_difference(a, a), (0.0, 0.0))
        with self.assertRaises(ValueError):
            paired_bootstrap_difference(a, [])

    def test_reliability_estimator_at_fixed_k(self):
        self.assertEqual(pass_hat_k_item(5, 3, 2), 0.3)
        self.assertIsNone(pass_hat_k_item(1, 1, 2))
