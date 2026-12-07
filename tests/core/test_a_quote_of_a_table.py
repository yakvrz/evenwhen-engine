"""A message holding a table is quoted whole: its separator row is a line of
marks, which no quote can point at, and it does not stop the words around it
from being found (`core/quotes.py`)."""
from __future__ import annotations

from evenwhen.core.quotes import quoted_from

MESSAGE = "The options:\n\n| Item | Price |\n|---|---|\n| Lamp | $5 |\n\nWhich one?"
PAGE = ("The agent wrote:\n   The options:\n\n   | Item | Price |\n   |---|---|\n"
        "   | Lamp | $5 |\n\n   Which one?\n")


def test_a_message_with_a_table_is_found_on_its_page():
    assert quoted_from(MESSAGE, [PAGE]) == (0,)


def test_a_row_the_page_does_not_hold_is_not_found():
    assert quoted_from("| Item | Price |\n|---|---|\n| Chair | $9 |", [PAGE]) is None


def test_marks_alone_are_found_only_as_a_whole_text():
    assert quoted_from("|---|---|", [PAGE]) is None
    assert quoted_from("|---|---|", ["|---|---|"]) == (0,)
