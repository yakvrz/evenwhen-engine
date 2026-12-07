"""A quote of a spoken episode's recording: a span of it and the words heard
there, found where the span lies within the recording and its words are among
the transcript's words whose midpoints lie in the span, widened by half a
second each side."""
from __future__ import annotations

import pytest

from evenwhen.core.quotes import HEARD_WITHIN, heard_in

WORDS = [
    {"speaker": "counterpart", "text": "Cancel", "started": 0.5, "ended": 0.9},
    {"speaker": "counterpart", "text": "my", "started": 0.95, "ended": 1.1},
    {"speaker": "counterpart", "text": "order.", "started": 1.15, "ended": 1.5},
    {"speaker": "agent", "text": "It", "started": 3.0, "ended": 3.2},
    {"speaker": "agent", "text": "has", "started": 3.25, "ended": 3.4},
    {"speaker": "agent", "text": "shipped.", "started": 3.45, "ended": 3.9},
]


@pytest.mark.parametrize("words, span", [
    ("cancel my order", (0.5, 1.5)),
    ("It has shipped", (3.0, 3.9)),
    ("my order", (1.0 + HEARD_WITHIN / 2, 1.4)),
    ("it has", (3.0, 3.4)),
])
def test_words_heard_in_the_span_are_found(words, span):
    assert heard_in(words, span, WORDS, seconds=4.0)


@pytest.mark.parametrize("words, span", [
    ("It has shipped", (0.5, 1.5)),
    ("cancel my order", (2.5, 3.9)),
    ("order. It", (0.5, 3.9)),
    ("", (0.5, 1.5)),
    ("cancel my order", (0.5, 4.5)),
    ("cancel my order", (1.5, 0.5)),
    ("cancel my order", (-0.5, 1.5)),
])
def test_words_not_heard_there_or_a_span_outside_the_recording_are_not(words, span):
    assert not heard_in(words, span, WORDS, seconds=4.0)
