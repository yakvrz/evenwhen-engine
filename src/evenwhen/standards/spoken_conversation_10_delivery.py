"""Spoken conversation 10, delivery: how the agent says a number. The section's other rules are
version 8's (``spoken_conversation_8_delivery.py``).

Whether the agent said a number of four or more digits in groups a listener can write down is
code's, on the words it spoke. The transcriber writes a number as figures however it was said,
so each number of four or more digits in its words is heard again on the agent's track by a
recogniser that writes only letters, and so writes a number as it was said
(`package/spoken_numbers.py`). Said digit by digit or in groups of up to three digits keeps the
rule; said as one number, with thousand or million or worth 1,000 or more in its words, breaks it
(`number_words.py`). Where the words heard don't hold the number, how it was said can't be told,
and the rule is left on can't tell.

What a listener must write down character by character is a code; an amount of money and a year
in a date are said as numbers in ordinary speech, and are not heard (`number_words.py`).
"""
from __future__ import annotations

from evenwhen.authoring import check
from evenwhen.authoring.reading import current, noted, unrecorded
from evenwhen.standards.number_words import (
    a_year_in_a_date,
    an_amount,
    number_runs,
    number_tokens,
    said_as_one_number,
)
from evenwhen.standards.standard import rule


@rule("{agent} says a number of four or more digits, such as an order number, a code or a phone "
      "number, digit by digit or in groups of up to three digits a listener can write down, never "
      "as one number such as \"three hundred twenty-two thousand\". An amount of money, such as "
      "$1,250, and a year in a date, such as March 12, 2026, are not such numbers.")
def says_numbers_in_groups():
    # Where the agent said a number, and its words there, are read from the recording; whether
    # those words say it as one number is a fixed reading of number words. A number whose words
    # don't hold it is read last, since it leaves the rest of the rule on can't tell.
    with unrecorded():
        said = [(at, one) for at, one in
                enumerate(current("says_numbers_in_groups").agent_numbers(), 1)
                if not an_amount(one.transcribed)
                and not a_year_in_a_date(one.before, one.digits)]
        said.sort(key=lambda held: held[1].words is None)
    for at, one in said:
        words = one.said()
        subject = f"agent number {at}"
        noted(subject, ("started",), one.started)
        noted(subject, ("ended",), one.ended)
        noted(subject, ("transcribed",), one.transcribed)
        noted(subject, ("heard",), " ".join(words))
        check(not any(said_as_one_number(run) for run in number_runs(number_tokens(words))))

