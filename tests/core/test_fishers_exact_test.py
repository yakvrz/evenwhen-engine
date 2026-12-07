"""Fisher's exact test, two-sided, on values any statistics package gives."""
import pytest

from evenwhen.core.stats import fisher_exact


@pytest.mark.parametrize("first, first_of, second, second_of, chance", [
    (1, 10, 8, 10, 0.00547),
    (3, 8, 3, 8, 1.0),
    (0, 5, 5, 5, 0.00794),
])
def test_it_gives_the_two_sided_chance_of_a_table_no_likelier(first, first_of, second, second_of,
                                                              chance):
    assert fisher_exact(first, first_of, second, second_of) == pytest.approx(chance, abs=1e-4)


def test_it_treats_the_two_sides_alike():
    assert fisher_exact(7, 60, 58, 120) == pytest.approx(fisher_exact(58, 120, 7, 60))
