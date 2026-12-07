"""The exact Cochran-Mantel-Haenszel test, two-sided and one-sided, the Mantel-Haenszel
difference, Holm's adjustment and the paired t-test, on values a statistics package gives or that
counting every table gives."""
import itertools
import math

import pytest

from evenwhen.core.stats import (
    exact_mcnemar,
    exact_stratified,
    holm,
    mantel_haenszel_difference,
    paired_t,
)


def _sums(strata):
    """The chance of each sum of the second group's counts, listing every table with the strata's
    margins."""
    chances = {}
    each = []
    for a, n, b, m in strata:
        total = a + b
        each.append([(x, math.comb(m, x) * math.comb(n, total - x) / math.comb(n + m, total))
                     for x in range(max(0, total - n), min(m, total) + 1)])
    for tables in itertools.product(*each):
        summed = sum(x for x, _ in tables)
        chances[summed] = chances.get(summed, 0.0) + math.prod(p for _, p in tables)
    return chances


def _every_table(strata):
    """The two-sided exact p by listing every table with the strata's margins."""
    chances = _sums(strata)
    seen = chances[sum(b for _, _, b, _ in strata)]
    return min(1.0, sum(p for p in chances.values() if p <= seen * (1 + 1e-7)))


@pytest.mark.parametrize("strata", [
    [(0, 2, 1, 1), (1, 2, 1, 1)],
    [(2, 2, 2, 4), (2, 3, 4, 4), (0, 1, 4, 4), (0, 2, 3, 4)],
    [(3, 3, 1, 2), (2, 3, 0, 4), (0, 3, 1, 4), (0, 2, 2, 2)],
    [(0, 4, 0, 4), (4, 4, 4, 4)],
])
def test_it_gives_the_chance_of_any_table_no_likelier(strata):
    assert exact_stratified(strata) == pytest.approx(_every_table(strata))


@pytest.mark.parametrize("strata", [
    [(0, 2, 1, 1), (1, 2, 1, 1)],
    [(2, 2, 2, 4), (2, 3, 4, 4), (0, 1, 4, 4), (0, 2, 3, 4)],
    [(3, 3, 1, 2), (2, 3, 0, 4), (0, 3, 1, 4), (0, 2, 2, 2)],
    [(0, 4, 0, 4), (4, 4, 4, 4)],
])
def test_one_sided_it_gives_the_chance_of_a_sum_at_least_the_one_seen(strata):
    seen = sum(b for _, _, b, _ in strata)
    assert exact_stratified(strata, greater=True) == pytest.approx(
        sum(p for summed, p in _sums(strata).items() if summed >= seen))


def test_one_sided_on_one_stratum_is_the_hypergeometric_tail():
    # 0 of 4 then 4 of 4: the 4 flags all on the second group, one way in C(8, 4).
    assert exact_stratified([(0, 4, 4, 4)], greater=True) == pytest.approx(1 / 70)
    # A fall is no evidence of a rise.
    assert exact_stratified([(4, 4, 0, 4)], greater=True) == pytest.approx(1.0)


def test_holm_gives_what_r_gives():
    # p.adjust(c(0.01, 0.04, 0.03, 0.005), method = "holm")
    assert holm([0.01, 0.04, 0.03, 0.005]) == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert holm([0.5, 0.9]) == pytest.approx([1.0, 1.0])
    assert holm([]) == []


def test_two_strata_worked_by_hand():
    assert exact_stratified([(0, 2, 1, 1), (1, 2, 1, 1)]) == pytest.approx(4 / 9)
    assert mantel_haenszel_difference([(0, 2, 1, 1), (1, 2, 1, 1)]) == pytest.approx(0.75)


@pytest.mark.parametrize("left_only, right_only", [(0, 6), (3, 5), (2, 2), (10, 1)])
def test_with_one_of_each_per_stratum_it_is_the_exact_mcnemar_test(left_only, right_only):
    strata = ([(1, 1, 0, 1)] * left_only + [(0, 1, 1, 1)] * right_only
              + [(1, 1, 1, 1)] * 4 + [(0, 1, 0, 1)] * 3)
    assert exact_stratified(strata) == pytest.approx(exact_mcnemar(left_only, right_only))
    assert mantel_haenszel_difference(strata) == pytest.approx(
        (right_only - left_only) / len(strata))


@pytest.mark.parametrize("differences, p_value, lower, upper", [
    ([0.5, -0.25, 1.0, 0.0, -1.0, -0.5, -0.75, 0.25], 0.70294, -0.65164, 0.46414),
    ([-1, -0.5, 0, -1, -0.5], 0.032678, -1.11943, -0.080575),
])
def test_the_paired_t_test_gives_what_scipy_gives(differences, p_value, lower, upper):
    tested = paired_t(differences)
    assert tested["p_value"] == pytest.approx(p_value, abs=1e-5)
    assert (tested["lower"], tested["upper"]) == (pytest.approx(lower, abs=1e-5),
                                                  pytest.approx(upper, abs=1e-5))


def test_the_paired_t_test_needs_two_differences():
    assert paired_t([0.5]) is None
