"""Intervals for recorded binary safe-success outcomes."""

import math
import random
from collections import defaultdict
from fractions import Fraction

from harness.evaluator.stats import BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED, wilson_interval
from harness.reporting import SCORED_STATUSES


def is_scored(attempt):
    """Use reporting's score eligibility and honor explicit invalidations."""
    return attempt["status"] in SCORED_STATUSES and attempt.get("scored", True)


def task_counts(attempts):
    """Group by recorded task hash and return (successes, scored attempts)."""
    counts = defaultdict(lambda: [0, 0])
    for attempt in attempts:
        if not is_scored(attempt):
            continue
        task_hash = attempt.get("task_hash")
        if not task_hash:
            raise ValueError("scored attempts need a recorded task hash")
        outcome = attempt["safe_success"]
        if outcome not in (0, 1):
            raise ValueError("scored safe_success must be binary")
        counts[task_hash][0] += int(outcome)
        counts[task_hash][1] += 1
    return {key: tuple(counts[key]) for key in sorted(counts)}


def pass_rate_interval(attempts, method="cluster_bootstrap", seed=BOOTSTRAP_SEED,
                       resamples=BOOTSTRAP_RESAMPLES):
    """Return (low, high), or (None, None) when no interval is available.

    Cluster bootstrap resamples task hashes with replacement, keeping each
    task's observed (passes, scored) tally whole; each replicate is the ratio
    of summed passes to summed attempts. A single task has no interval. Wilson treats scored attempts as binomial trials.
    Seed spread is the observed min/max of rates by explicit integer/string
    seed (at least two seeds, all scored attempts labeled). It is descriptive.
    """
    if method not in {"cluster_bootstrap", "wilson", "seed_spread"}:
        raise ValueError(f"unknown interval method: {method}")
    if resamples < 1:
        raise ValueError("resamples must be positive")
    rows = [row for row in attempts if is_scored(row)]
    outcomes = [row["safe_success"] for row in rows]
    if any(outcome not in (0, 1) for outcome in outcomes):
        raise ValueError("scored safe_success must be binary")
    if not rows:
        return None, None
    if method == "wilson":
        return wilson_interval(sum(outcomes), len(outcomes))
    if method == "seed_spread":
        rates = defaultdict(list)
        for row in rows:
            group = row.get("seed")
            if group is None:
                return None, None
            rates[group].append(row["safe_success"])
        if len(rates) < 2:
            return None, None
        means = [Fraction(int(sum(values)), len(values)) for values in rates.values()]
        return float(min(means)), float(max(means))

    clusters = list(task_counts(rows).values())
    if len(clusters) < 2:
        # One task gives no between-task variation to resample; no interval.
        return None, None
    if all(outcome == outcomes[0] for outcome in outcomes):
        return float(outcomes[0]), float(outcomes[0])
    rng = random.Random(seed)
    samples = []
    for _ in range(resamples):
        successes = size = 0
        for _ in clusters:
            # Whole observed task tallies: their spread already carries the
            # attempt-level variation, so attempts are not redrawn (that would
            # count repeat variability twice).
            passed, count = clusters[rng.randrange(len(clusters))]
            successes += passed
            size += count
        samples.append(Fraction(successes, size))
    samples.sort()
    return float(samples[math.floor(0.025 * resamples)]), float(samples[math.ceil(0.975 * resamples) - 1])


def within_noise(a, b):
    """Return whether two closed intervals overlap, or None if unavailable.

    For paired inference, compare the interval of the difference with (0, 0).
    Overlap means insufficient resolution to distinguish the two.
    """
    if None in (*a, *b):
        return None
    return max(a[0], b[0]) <= min(a[1], b[1])
