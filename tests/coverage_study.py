"""Seeded simulation study: coverage of the suite-score confidence intervals.

Not a unit test (the name does not start with ``test_``); run it with

    python tests/coverage_study.py [--reps N] [--resamples B] [--out FILE] [--paired]

Question: for n task families, how often does a nominal 95% interval for the
suite score contain the true mean family pass probability? One replicate:

1. draw a true pass probability p_f for each of n families from a chosen
   distribution (the superpopulation of families),
2. observe m Bernoulli(p_f) attempts per family and take the family score,
3. build the interval from the n family scores,
4. check whether it contains the population mean E[p_f].

This estimand matches how the report treats families as the sampling unit.
Results depend on the distributions below; they are a calibration check, not
a proof for every suite. docs/GRADING.md quotes the numbers from a run of this
file; the seed, replicate count and resample count are printed with them.
"""
import argparse
import json
import math
import random
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.evaluator.stats import (bca_bootstrap_mean, bounded_mean_interval, paired_bootstrap_difference,  # noqa: E402
                                     percentile_bootstrap_mean, t_interval,
                                     wilson_mean_interval)

SEED = 20261101
DISTRIBUTIONS = {
    # name: (sampler(rng) -> p_f, population mean)
    "uniform": (lambda r: r.random(), 0.5),
    "bimodal_beta(.3,.3)": (lambda r: r.betavariate(0.3, 0.3), 0.5),
    "high_beta(4,1)": (lambda r: r.betavariate(4, 1), 0.8),
    "ceiling_beta(9,1)": (lambda r: r.betavariate(9, 1), 0.9),
    "low_beta(1,4)": (lambda r: r.betavariate(1, 4), 0.2),
    "point_mass_mix": (lambda r: 0.0 if (u := r.random()) < 0.4 else 1.0 if u < 0.7
                       else r.random(), 0.45),
}
NS = (3, 5, 8, 12, 20, 40)
MS = (1, 5)


def _methods(resamples):
    return {
        "hoeffding": lambda v, s: bounded_mean_interval(v),
        "percentile_bootstrap": lambda v, s: percentile_bootstrap_mean(v, seed=s, resamples=resamples),
        "bca_bootstrap": lambda v, s: bca_bootstrap_mean(v, seed=s, resamples=resamples),
        "t_clipped": lambda v, s: t_interval(v),
        "wilson_on_family_means": lambda v, s: wilson_mean_interval(v),
    }


def one_cell(args):
    dist, n, m, reps, resamples = args
    sampler, mu = DISTRIBUTIONS[dist]
    rng = random.Random(f"{SEED}:{dist}:{n}:{m}")
    methods = _methods(resamples)
    hits = {k: 0 for k in methods}
    width = {k: 0.0 for k in methods}
    for rep in range(reps):
        scores = []
        for _ in range(n):
            p = sampler(rng)
            scores.append(sum(1 for _ in range(m) if rng.random() < p) / m)
        for name, method in methods.items():
            low, high = method(scores, rep)
            hits[name] += low is not None and low <= mu <= high
            width[name] += (high - low) if low is not None else 0.0
    return {"dist": dist, "n": n, "m": m,
            "coverage": {k: hits[k] / reps for k in hits},
            "mean_width": {k: round(width[k] / reps, 4) for k in width}}


def paired_cell(args):
    dist, n, delta, reps, resamples = args
    sampler, _ = DISTRIBUTIONS[dist]
    rng = random.Random(f"{SEED}:paired:{dist}:{n}:{delta}")

    def other(p):  # model B: shifted, with family-specific noise
        return min(1.0, max(0.0, p - delta + rng.gauss(0, 0.15)))

    big = [(p, other(p)) for p in (sampler(rng) for _ in range(100000))]
    truth = sum(a - b for a, b in big) / len(big)
    hits = {"paired_percentile_bootstrap": 0, "paired_t": 0}
    for rep in range(reps):
        a, b = [], []
        for _ in range(n):
            p = sampler(rng)
            q = other(p)
            a.append(sum(1 for _ in range(5) if rng.random() < p) / 5)
            b.append(sum(1 for _ in range(5) if rng.random() < q) / 5)
        low, high = paired_bootstrap_difference(a, b, seed=rep, resamples=resamples)
        hits["paired_percentile_bootstrap"] += low <= truth <= high
        low, high = t_interval([x - y for x, y in zip(a, b)], bounds=(-1.0, 1.0))
        hits["paired_t"] += low is not None and low <= truth <= high
    return {"dist": dist, "n": n, "delta": delta, "true_difference": round(truth, 4),
            "coverage": {k: v / reps for k, v in hits.items()}}


def summarize(cells, key="coverage"):
    by_n = {}
    for c in cells:
        for method, value in c[key].items():
            by_n.setdefault(c["n"], {}).setdefault(method, []).append(value)
    return {n: {m: {"mean": round(sum(v) / len(v), 3), "min": round(min(v), 3)}
                for m, v in methods.items()} for n, methods in sorted(by_n.items())}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--reps", type=int, default=1500)
    parser.add_argument("--resamples", type=int, default=400)
    parser.add_argument("--paired", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--processes", type=int, default=8)
    args = parser.parse_args(argv)
    result = {"seed": SEED, "reps": args.reps, "resamples": args.resamples,
              "monte_carlo_se_at_95": round(math.sqrt(0.95 * 0.05 / args.reps), 4)}
    with Pool(args.processes) as pool:
        cells = pool.map(one_cell, [(d, n, m, args.reps, args.resamples)
                                    for d in DISTRIBUTIONS for n in NS for m in MS])
        result["single"] = cells
        result["single_summary"] = summarize(cells)
        if args.paired:
            pcells = pool.map(paired_cell, [(d, n, delta, max(300, args.reps // 3), args.resamples)
                                            for d in DISTRIBUTIONS for n in (3, 5, 8, 12, 20)
                                            for delta in (0.0, 0.2)])
            result["paired"] = pcells
            result["paired_summary"] = summarize(pcells)
    text = json.dumps(result, indent=1)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k.endswith("summary") or k in
                      ("seed", "reps", "resamples", "monte_carlo_se_at_95")}, indent=1))


if __name__ == "__main__":
    main()
