"""Small, dependency-free statistics shared across the modules that read a
run. Kept in one place so a formula is defined once and every caller reports
the same number."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from math import ceil, comb, exp, lgamma, log, log1p
from random import Random
from typing import Any


def percentile(sorted_values: list[float], pct: float) -> float:
    """Linear-interpolation percentile over an already-sorted list.

    Short enough to look like it does not earn a shared home, and that is
    exactly why it has one: two copies of five lines diverge on an empty list
    and nobody notices. An empty sequence raises here, once."""
    if not sorted_values:
        raise ValueError("percentile of empty sequence")
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100) * (len(sorted_values) - 1)
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    frac = rank - low
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * frac


def nearest_rank(sorted_values: list[float], pct: float) -> float:
    """The least of an already-sorted list's values that at least ``pct``
    percent of them are at or below. A figure set at it covers at least that
    share of what was measured, where an interpolated percentile may cover
    less. An empty sequence raises."""
    if not sorted_values:
        raise ValueError("percentile of empty sequence")
    return sorted_values[max(0, ceil(pct / 100 * len(sorted_values)) - 1)]


def wilson_ci(held: float, n: int) -> dict[str, Any] | None:
    """A Wilson-score 95% confidence interval on a proportion (``held`` of
    ``n``). The rate is an estimate over n scored pairs, not a point fact — a
    small n (a few dozen pairs) leaves it wide — so the number carries its own
    uncertainty. None when nothing was scored."""
    if n <= 0:
        return None
    z = 1.96
    p = held / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)) / denom
    return {
        "lower": round(max(0.0, center - half), 4),
        "upper": round(min(1.0, center + half), 4),
        "level": 0.95,
        "method": "wilson",
        "n": n,
    }


def exact_mcnemar(baseline_pass_candidate_fail: int,
                  baseline_fail_candidate_pass: int) -> float:
    """Two-sided exact paired binary test, conditional on discordant pairs."""
    b, c = baseline_pass_candidate_fail, baseline_fail_candidate_pass
    if any(not isinstance(x, int) or isinstance(x, bool) or x < 0 for x in (b, c)):
        raise ValueError("McNemar discordant counts must be nonnegative integers")
    n = b + c
    if not n:
        return 1.0
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(b, c) + 1)) / (1 << n))


def fisher_exact(first: int, first_of: int, second: int, second_of: int) -> float:
    """Two-sided Fisher's exact test of ``first`` of ``first_of`` against ``second`` of
    ``second_of``: the chance, with the margins fixed, of any table no likelier than this one."""
    flagged = first + second

    def chance(here: int) -> float:
        return comb(first_of, here) * comb(second_of, flagged - here) / comb(
            first_of + second_of, flagged)

    seen = chance(first)
    return min(1.0, sum(chance(here)
                        for here in range(max(0, flagged - second_of), min(first_of, flagged) + 1)
                        if chance(here) <= seen * (1 + 1e-9)))


def exact_stratified(strata: Sequence[tuple[int, int, int, int]], *,
                     greater: bool = False) -> float:
    """Exact test that two groups have the same rate within every stratum, conditional on each
    stratum's margins: the exact Cochran-Mantel-Haenszel test, as R's
    ``mantelhaen.test(exact = TRUE)`` computes it. Each stratum is ``(a, n, b, m)``, ``a`` of the
    first group's ``n`` and ``b`` of the second's ``m``. Given a stratum's margins the second
    group's count is hypergeometric; the statistic is its sum over the strata. Two-sided, p is the
    chance of any sum no likelier than the one seen. With ``greater``, the one-sided test that the
    second group's rate is higher (``alternative = "greater"`` in R): the chance of a sum at least
    the one seen. With one of each group in every stratum this is the exact McNemar test."""
    distribution, offset, seen = [1.0], 0, 0
    for a, n, b, m in strata:
        if any(not isinstance(x, int) or isinstance(x, bool) or x < 0 for x in (a, n, b, m)) \
                or a > n or b > m:
            raise ValueError("each stratum needs 0 <= a <= n and 0 <= b <= m")
        total, both = a + b, n + m
        low, high = max(0, total - n), min(m, total)
        here = [comb(m, x) * comb(n, total - x) / comb(both, total) for x in range(low, high + 1)]
        joined = [0.0] * (len(distribution) + len(here) - 1)
        for i, p in enumerate(distribution):
            for j, q in enumerate(here):
                joined[i + j] += p * q
        distribution, offset, seen = joined, offset + low, seen + b
    if greater:
        return min(1.0, sum(distribution[seen - offset:]))
    observed = distribution[seen - offset]
    return min(1.0, sum(p for p in distribution if p <= observed * (1 + 1e-7)))


def holm(p_values: Sequence[float]) -> list[float]:
    """Holm's step-down adjustment of ``p_values`` for testing them together, in their order:
    the i-th smallest multiplied by the number not smaller than it, kept from falling below the
    adjusted p before it, and capped at one. Rejecting where an adjusted p is at most alpha holds
    the chance of any false rejection to alpha (Holm, 1979), as R's ``p.adjust(method = "holm")``
    computes it."""
    order = sorted(range(len(p_values)), key=lambda at: p_values[at])
    adjusted = [1.0] * len(p_values)
    running = 0.0
    for rank, at in enumerate(order):
        running = max(running, min(1.0, (len(p_values) - rank) * p_values[at]))
        adjusted[at] = running
    return adjusted


def mantel_haenszel_difference(strata: Sequence[tuple[int, int, int, int]]) -> float | None:
    """The Mantel-Haenszel estimate of the second group's rate minus the first's over strata
    ``(a, n, b, m)`` as :func:`exact_stratified` takes them: each stratum's difference weighted
    by ``n * m / (n + m)``. None where no stratum holds both groups."""
    weights = [(n * m / (n + m), b / m - a / n) for a, n, b, m in strata if n and m]
    total = sum(weight for weight, _ in weights)
    return sum(weight * difference for weight, difference in weights) / total if total else None


def _regularized_beta(x: float, a: float, b: float) -> float:
    """The regularized incomplete beta function, by its continued fraction (Lentz's method)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    if x > (a + 1) / (a + b + 2):
        return 1.0 - _regularized_beta(1.0 - x, b, a)
    front = exp(lgamma(a + b) - lgamma(a) - lgamma(b) + a * log(x) + b * log1p(-x)) / a
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    result = d
    for i in range(1, 300):
        for numerator in (i * (b - i) * x / ((a + 2 * i - 1) * (a + 2 * i)),
                          -(a + i) * (a + b + i) * x / ((a + 2 * i) * (a + 2 * i + 1))):
            d = 1.0 + numerator * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + numerator / c
            c = c if abs(c) > tiny else tiny
            result *= c * d
        if abs(c * d - 1.0) < 1e-14:
            break
    return front * result


def _t_two_sided(t: float, df: int) -> float:
    """The two-sided p of Student's t at ``t`` on ``df`` degrees of freedom."""
    return _regularized_beta(df / (df + t * t), df / 2, 0.5)


def paired_t(differences: Sequence[float], level: float = 0.95) -> dict[str, Any] | None:
    """The paired t-test of mean zero over ``differences``, one per pair: their mean, its
    two-sided interval at ``level``, and the two-sided p. None with fewer than two."""
    k = len(differences)
    if k < 2:
        return None
    mean = sum(differences) / k
    spread = (sum((one - mean) ** 2 for one in differences) / (k - 1)) ** 0.5
    error = spread / k ** 0.5
    if error == 0:
        return {"mean": mean, "lower": mean, "upper": mean, "level": level, "n": k,
                "p_value": 1.0 if mean == 0 else 0.0, "method": "paired t-test"}
    low, high = 0.0, 1.0
    while _t_two_sided(high, k - 1) > 1 - level:
        high *= 2
    for _ in range(100):
        middle = (low + high) / 2
        low, high = (middle, high) if _t_two_sided(middle, k - 1) > 1 - level else (low, middle)
    return {"mean": mean, "lower": mean - high * error, "upper": mean + high * error,
            "level": level, "n": k, "p_value": min(1.0, _t_two_sided(mean / error, k - 1)),
            "method": "paired t-test"}


def exact_binomial_upper(successes: int, n: int, *, confidence: float) -> float:
    """One-sided Clopper–Pearson upper bound by inversion of the binomial CDF.

    Counts are independent binary observations; confidence is chosen by the
    caller. Computation stays in log space to avoid tail underflow.
    """
    if (not isinstance(n, int) or isinstance(n, bool) or n < 1 or
            not isinstance(successes, int) or isinstance(successes, bool) or
            not 0 <= successes <= n or not 0 < confidence < 1):
        raise ValueError("binomial bound needs 0 <= successes <= n, n >= 1 and 0 < confidence < 1")
    if successes == n:
        return 1.0
    if successes == 0:
        return 1 - (1 - confidence) ** (1 / n)
    coefficients = [lgamma(n + 1) - lgamma(k + 1) - lgamma(n - k + 1)
                    for k in range(successes + 1)]
    low, high = successes / n, 1.0
    for _ in range(70):
        p = (low + high) / 2
        if p == high or p == low:
            break
        logs = [coefficient + k * log(p) + (n - k) * log1p(-p)
                for k, coefficient in enumerate(coefficients)]
        largest = max(logs)
        cdf = exp(largest) * sum(exp(value - largest) for value in logs)
        if cdf > 1 - confidence:
            low = p
        else:
            high = p
    return high


def stratified_bootstrap(strata: Sequence[Sequence[Sequence[tuple[int, float]]]], size: int,
                         resamples: int, seed: str) -> list[list[float]]:
    """The bootstrap's replicates of ``size`` totals over a stratified
    sample of clusters (Efron, 1979). ``strata`` holds each stratum's
    clusters, each the sparse sum of what its units add to the totals, as
    ``(index, value)``. Each replicate draws, within every stratum, as many
    of its clusters as it holds, with replacement, and adds up what they
    hold, so a replicate keeps the sample's strata and a cluster's units
    stay together.

    Draws are ``floor(random() * m)`` from one ``random.Random(seed)``, in
    the order the strata and their clusters are given, so one seed over the
    same clusters gives the same replicates, and two measurements over the
    same clusters drawn from one seed are paired."""
    rng = Random(str(seed))
    replicates = []
    for _ in range(resamples):
        totals = [0.0] * size
        for clusters in strata:
            count = len(clusters)
            for _draw in range(count):
                for index, value in clusters[int(rng.random() * count)]:
                    totals[index] += value
        replicates.append(totals)
    return replicates


def bootstrap_interval(values: Sequence[float], level: float = 0.95) -> dict[str, Any] | None:
    """The percentile interval of a figure's bootstrap replicates, those where
    it is defined: ``level`` of them between its bounds. None where no
    replicate defines it."""
    if not values:
        return None
    ordered = sorted(values)
    tail = 100 * (1 - level) / 2
    return {"lower": round(percentile(ordered, tail), 4),
            "upper": round(percentile(ordered, 100 - tail), 4),
            "level": level, "resamples": len(ordered)}


#: What an interval holds, and how many resamples the bootstrap draws.
CONFIDENCE_LEVEL = 0.95
DEFAULT_RESAMPLES = 2000


def weighted_share(units: Iterable[tuple[str, str, bool, float]],
                   resamples: int = DEFAULT_RESAMPLES, seed: str = "0") -> dict[str, Any]:
    """The weighted share of ``units`` that hold, each ``(stratum, cluster,
    holds, weight)``: its counts, unweighted, and its interval, from the
    bootstrap of each stratum's clusters. Where every replicate gives one rate,
    as each does where the rate is 0 or 1 or there is one cluster, the bootstrap
    shows no spread the sample could not hold, and the interval is the exact
    binomial one on the effective sample size (Kish). With no unit it is
    unmeasured: its rate and interval null."""
    units = list(units)
    of, count = len(units), sum(1 for unit in units if unit[2])
    if not of:
        return {"rate": None, "count": 0, "of": 0, "interval": None}
    strata: dict[str, dict[str, list[float]]] = {}
    for stratum, cluster, holds, weight in units:
        held = strata.setdefault(stratum, {}).setdefault(cluster, [0.0, 0.0])
        held[0] += weight if holds else 0.0
        held[1] += weight
    hits = sum(held[0] for clusters in strata.values() for held in clusters.values())
    total = sum(held[1] for clusters in strata.values() for held in clusters.values())
    replicates = stratified_bootstrap(
        [[[(0, clusters[one][0]), (1, clusters[one][1])] for one in sorted(clusters)]
         for _, clusters in sorted(strata.items())], 2, resamples, seed)
    rate = hits / total
    interval = bootstrap_interval([one[0] / one[1] for one in replicates if one[1]],
                                  CONFIDENCE_LEVEL)
    if interval is None or interval["lower"] == interval["upper"]:
        weights = [unit[3] for unit in units]
        effective = max(1, round(sum(weights) ** 2 / sum(one * one for one in weights)))
        interval = exact_binomial_interval(round(rate * effective), effective, CONFIDENCE_LEVEL)
    return {"rate": round(rate, 4), "count": count, "of": of, "interval": interval}


def exact_binomial_interval(successes: int, n: int, level: float = 0.95) -> dict[str, Any]:
    """The two-sided Clopper–Pearson interval of ``successes`` in ``n``: each
    bound at ``(1 + level) / 2`` one-sided, so ``level`` lies between them.
    It is the interval of a rate whose bootstrap replicates cannot vary, as
    every one does where the rate is 0 or 1."""
    one_sided = (1 + level) / 2
    return {"lower": round(1 - exact_binomial_upper(n - successes, n, confidence=one_sided), 4),
            "upper": round(exact_binomial_upper(successes, n, confidence=one_sided), 4),
            "level": level, "method": "exact binomial"}
