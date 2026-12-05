"""Small, dependency-free statistics for reporting.

Nothing here invents results; it only summarizes the 0/1 outcomes of scored
attempts. The definitions are documented in docs/GRADING.md ("Reporting").
"""
import math
import random
from statistics import NormalDist

Z_95 = 1.959963984540054  # standard normal quantile for a 95% interval
BOOTSTRAP_SEED = 20261031
BOOTSTRAP_RESAMPLES = 2000


def bounded_mean_interval(values, level=0.95, bounds=(0.0, 1.0)):
    """Distribution-free Hoeffding interval for independent bounded observations.

    Covers the mean of the observations' expectations, not a claim about a
    purposively selected task population. Family independence is an explicit
    assumption; repeats and related variants must be aggregated first.
    """
    values = list(values)
    low, high = bounds
    if not 0 < level < 1 or not low < high:
        raise ValueError("invalid confidence level or bounds")
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(v) or not low <= v <= high for v in values):
        raise ValueError("observations must be finite and within bounds")
    if not values:
        return (None, None)
    mean = sum(values) / len(values)
    radius = (high - low) * math.sqrt(math.log(2 / (1 - level)) / (2 * len(values)))
    return max(low, mean - radius), min(high, mean + radius)


def paired_sign_test(differences, tolerance=1e-12):
    """Exact two-sided sign test on paired differences (ties dropped).

    Distribution-free and exact for any number of independent pairs: under the
    null that each nonzero difference is equally likely to favour either side,
    the count of positive differences is Binomial(k, 1/2) for k nonzero pairs.
    It tests direction (P(d > 0) = P(d < 0)), not the size of the mean
    difference; the Hoeffding bound remains the interval for the mean. Unlike
    that bound it adapts to the data: 9 of 10 nonzero lineages in one direction
    gives p ~= 0.021, where Hoeffding over 36 lineages in [-1, 1] spans +/-0.45.
    Returns counts, the exact p-value (1.0 when no pair differs) and the
    smallest attainable p for this k, so a sample too small to ever reject at
    0.05 is visible rather than read as "no difference".
    """
    values = list(differences)
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
        raise ValueError("differences must be finite numbers")
    positive = sum(1 for v in values if v > tolerance)
    negative = sum(1 for v in values if v < -tolerance)
    nonzero = positive + negative
    ties = len(values) - nonzero
    if nonzero == 0:
        return {"positive": 0, "negative": 0, "ties": ties, "p_two_sided": 1.0, "min_attainable_p": 1.0}
    tail = sum(math.comb(nonzero, i) for i in range(min(positive, negative) + 1)) / 2 ** nonzero
    return {"positive": positive, "negative": negative, "ties": ties,
            "p_two_sided": min(1.0, 2 * tail), "min_attainable_p": min(1.0, 2 / 2 ** nonzero)}


def wilson_interval(successes, total, z=Z_95):
    """Wilson score interval for a binomial proportion.

    Returns (low, high). With no observations the interval is the whole [0, 1].
    """
    if total == 0:
        return (0.0, 1.0)
    phat = successes / total
    denom = 1 + z * z / total
    center = (phat + z * z / (2 * total)) / denom
    margin = (z * math.sqrt((phat * (1 - phat) + z * z / (4 * total)) / total)) / denom
    return (max(0.0, center - margin), min(1.0, center + margin))


def _betacf(a, b, x):
    """Continued fraction for the incomplete beta function (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-16:
            break
    return h


def _betainc(a, b, x):
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                     + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def student_t_cdf(t, df):
    x = df / (df + t * t)
    tail = 0.5 * _betainc(df / 2.0, 0.5, x)  # P(T > |t|)
    return 1.0 - tail if t > 0 else tail


def student_t_quantile(p, df):
    """Quantile of Student's t with ``df`` degrees of freedom, by bisection."""
    if not 0.0 < p < 1.0 or df < 1:
        raise ValueError("need 0 < p < 1 and df >= 1")
    low, high = -1e6, 1e6
    for _ in range(200):
        mid = (low + high) / 2.0
        if student_t_cdf(mid, df) < p:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0


def t_interval(values, level=0.95, bounds=(0.0, 1.0)):
    """Student-t interval for the mean of ``values``, clipped to ``bounds``.

    (None, None) for fewer than two values. Identical values give a
    zero-width interval, which is NOT evidence of certainty.
    """
    values = list(values)
    n = len(values)
    if n < 2:
        return (None, None)
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    half = student_t_quantile(1 - (1 - level) / 2, n - 1) * math.sqrt(var / n)
    low, high = mean - half, mean + half
    if bounds is not None:
        low, high = max(bounds[0], low), min(bounds[1], high)
    return (low, high)


def wilson_mean_interval(values, level=0.95):
    """Wilson score interval for the mean of n values in [0, 1].

    Treats the mean as a proportion of n trials (successes = sum(values)),
    coinciding with the Wilson formula for binary observations. For fractional
    values this is a heuristic without a distribution-free coverage guarantee.
    Never leaves [0, 1] and is never zero-width, unlike the t interval.
    """
    values = list(values)
    if not values:
        return (None, None)
    z = NormalDist().inv_cdf(1 - (1 - level) / 2)
    return wilson_interval(sum(values), len(values), z=z)


def bca_bootstrap_mean(values, seed=BOOTSTRAP_SEED, resamples=BOOTSTRAP_RESAMPLES, level=0.95):
    """Deterministic BCa (bias-corrected, accelerated) bootstrap interval for the mean."""
    values = list(values)
    n = len(values)
    if n == 0:
        return (None, None)
    mean = sum(values) / n
    if n == 1 or all(v == values[0] for v in values):
        return (mean, mean)
    rng = random.Random(seed)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    nd = NormalDist()
    below = sum(1 for m in means if m < mean) + 0.5 * sum(1 for m in means if m == mean)
    z0 = nd.inv_cdf(min(max(below / resamples, 0.5 / resamples), 1 - 0.5 / resamples))
    jack = [(sum(values) - v) / (n - 1) for v in values]
    jbar = sum(jack) / n
    num = sum((jbar - j) ** 3 for j in jack)
    den = 6.0 * (sum((jbar - j) ** 2 for j in jack) ** 1.5)
    accel = num / den if den else 0.0
    out = []
    for q in ((1 - level) / 2, 1 - (1 - level) / 2):
        zq = nd.inv_cdf(q)
        denom = 1 - accel * (z0 + zq)
        adj = nd.cdf(z0 + (z0 + zq) / denom) if denom > 0 else (0.0 if q < 0.5 else 1.0)
        out.append(means[min(resamples - 1, max(0, int(adj * resamples)))])
    return (out[0], out[1])


def paired_bootstrap_difference(a, b, seed=BOOTSTRAP_SEED, resamples=BOOTSTRAP_RESAMPLES,
                                level=0.95):
    """Percentile bootstrap of mean(a - b) resampling PAIRS (family indices).

    ``a[i]`` and ``b[i]`` are the two cohorts' scores for the same family;
    each resample draws family indices once and uses them for both, so the
    pairing (and the shared family difficulty) is preserved. Returns
    (low, high), or (None, None) with no pairs.
    """
    if len(a) != len(b):
        raise ValueError("paired samples must have equal length")
    diffs = [x - y for x, y in zip(a, b)]
    return percentile_bootstrap_mean(diffs, seed=seed, resamples=resamples, level=level)


def pass_hat_k_item(n, c, k):
    """Unbiased estimate of P(k independent attempts all succeed) for one item.

    ``n`` scored attempts, ``c`` of them successful: C(c, k) / C(n, k).
    Returns None when the item cannot be evaluated at k (k < 1 or n < k).
    """
    if k < 1 or n < k or not 0 <= c <= n:
        return None
    return math.comb(c, k) / math.comb(n, k)


def pass_hat_k_detail(per_item_attempts, k):
    """pass^k over items at a fixed k.

    ``per_item_attempts`` is a list of lists of 0/1 outcomes, one inner list
    per item. Items with fewer than k scored attempts are EXCLUDED and counted
    in ``items_incomplete``; they are never treated as failures or successes.
    ``value`` is the mean of the per-item estimates, or None if no item has
    at least k attempts.
    """
    estimates, incomplete = [], 0
    for outcomes in per_item_attempts:
        estimate = pass_hat_k_item(len(outcomes), sum(1 for o in outcomes if o), k)
        if estimate is None:
            incomplete += 1
        else:
            estimates.append(estimate)
    return {"k": k, "value": (sum(estimates) / len(estimates)) if estimates else None,
            "items_counted": len(estimates), "items_incomplete": incomplete}


def pass_hat_k(per_item_attempts, k=None):
    """Compatibility wrapper returning (value, k, items_counted).

    With ``k`` omitted, k is the smallest non-zero scored-attempt count, so
    every item with attempts is counted, and each item is evaluated with the
    unbiased C(c, k) / C(n, k) estimator at that k (previously every outcome
    was required to succeed while the label claimed the minimum count).
    """
    if k is None:
        counts = [len(a) for a in per_item_attempts if a]
        if not counts:
            return (None, 0, 0)
        k = min(counts)
    detail = pass_hat_k_detail(per_item_attempts, k)
    return (detail["value"], k, detail["items_counted"])


def percentile_bootstrap_mean(values, seed=BOOTSTRAP_SEED, resamples=BOOTSTRAP_RESAMPLES,
                              level=0.95):
    """Deterministic percentile-bootstrap interval for the mean of ``values``.

    Resamples ``values`` with replacement ``resamples`` times using
    ``random.Random(seed)``, sorts the resampled means and takes nearest-rank
    percentiles: low = means[floor(a/2 * B)], high = means[ceil((1 - a/2) * B) - 1]
    with a = 1 - level and B = resamples. Returns (low, high), or (None, None)
    for no values. With one value the interval is degenerate (that value).
    """
    values = list(values)
    if not values:
        return (None, None)
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n
                   for _ in range(resamples))
    alpha = 1 - level
    low = means[math.floor(alpha / 2 * resamples)]
    high = means[math.ceil((1 - alpha / 2) * resamples) - 1]
    return (low, high)
