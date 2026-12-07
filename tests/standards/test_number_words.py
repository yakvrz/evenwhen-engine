"""How a number is read from words: the digits a run of number words says, and whether it says
them as one number or digit by digit and in small groups, as a recogniser or a transcriber writes
them."""
from __future__ import annotations

import pytest

from evenwhen.standards.number_words import (
    holds_a_long_figure,
    number_runs,
    number_tokens,
    run_digits,
    said_as_one_number,
)


def _runs(text: str) -> list[tuple[str, bool]]:
    """Each run of number words in ``text``: its digits, and whether it says them as one
    number."""
    return [(run_digits(run), said_as_one_number(run))
            for run in number_runs(number_tokens(text.split()))]


@pytest.mark.parametrize("text, digits", [
    ("three hundred twenty two thousand", "322000"),
    ("three hundred and twenty two thousand", "322000"),
    ("two thousand twenty six", "2026"),
    ("twenty three hundred", "2300"),
    ("one million two hundred thousand", "1200000"),
])
def test_a_number_said_as_one_number_is_read_as_one(text, digits):
    assert _runs(text) == [(digits, True)]


@pytest.mark.parametrize("text, digits", [
    ("nine five zero one one nine", "950119"),
    ("nine three seven one", "9371"),
    ("ninety three seventy one", "9371"),
    ("three twenty two zero zero zero", "322000"),
    ("four oh nine two", "4092"),
    ("five o one", "501"),
    ("double five oh one", "5501"),
    ("triple seven", "777"),
    ("five seven to three", "5723"),
    ("eight for one two", "8412"),
    ("twenty twenty six", "2026"),
])
def test_a_number_said_digit_by_digit_or_in_small_groups_is_not_one_number(text, digits):
    assert _runs(text) == [(digits, False)]


def test_a_word_that_is_no_number_ends_the_run():
    assert _runs("r m a dash nine five zero one one nine") == [("950119", False)]
    assert _runs("it's w two three three five five nine dash one") == [("233559", False),
                                                                        ("1", False)]
    # "and" joins only after hundred or thousand, before another number word.
    assert _runs("four and five") == [("4", False), ("5", False)]
    # "to" is two only between two digit words.
    assert _runs("five days to ship") == [("5", False)]


def test_a_figure_is_a_group_of_its_own_and_a_long_one_says_nothing_of_how_it_was_said():
    [run] = number_runs(number_tokens(["RMA-322000."]))
    assert run_digits(run) == "322000" and holds_a_long_figure(run)
    assert not said_as_one_number(run)
    [run] = number_runs(number_tokens(["322,000"]))
    assert run_digits(run) == "322000" and holds_a_long_figure(run)
    [run] = number_runs(number_tokens(["322", "000"]))
    assert run_digits(run) == "322000" and not holds_a_long_figure(run)


def test_each_group_names_the_words_it_spans():
    [run] = number_runs(number_tokens("order three hundred twenty two thousand please".split()))
    assert (run[0]["first"], run[-1]["last"]) == (1, 5)
