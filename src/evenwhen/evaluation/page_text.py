"""Small text helpers the parts of a page share: a capitalised first letter,
whether a text ends a sentence, and the lines of a text that hold anything.
"""
from __future__ import annotations


def capitalised(text: str) -> str:
    return text[:1].upper() + text[1:]


def ends_a_sentence(text: str) -> bool:
    return text.endswith((".", "!", "?"))


def lines_of(text: str) -> tuple[str, ...]:
    """The lines of a text the page shows that hold anything."""
    return tuple(line for line in text.splitlines() if line.strip())
