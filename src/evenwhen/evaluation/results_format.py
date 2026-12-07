"""How the results report words a figure in a sentence or a cell: shares, counts, names and reasons,
and the numbering of its sections, tables and figures."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import (
    AMBIGUOUS,
    BREACH,
    CANT_TELL,
    DID_NOT_COME_UP,
    EXPERIMENTAL_MEANS,
    NO_BREACH,
)
from evenwhen.core.report_format import counted
from evenwhen.evaluation.document import Code, Heading

#: How an answer reads where the report shows what one came to before and after a change.
ANSWERS = {BREACH: "Flag", NO_BREACH: "No flag", DID_NOT_COME_UP: "Did not apply",
            AMBIGUOUS: "Ambiguous", CANT_TELL: "Can't tell", None: "Error"}


def of_the(count: int, whole: int, noun: str) -> str:
    """How many of a whole, as a sentence says it: ``3 of the 4 rules``, ``all 4 rules``, ``the one
    rule``."""
    if whole == 1:
        return f"the one {noun}"
    return f"all {whole:,} {noun}s" if count == whole else f"{count} of the {whole:,} {noun}s"


def pct(share: float, places: int = 0) -> str:
    return f"{100 * share:.{places}f}%"


def of(count: int, whole: int, places: int = 0) -> str:
    if not whole:
        return "–"
    return f"{count:,} of {whole:,} ({pct(count / whole, places)})"


def sentence(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}"


def _few(count: int) -> str:
    """A small count as a sentence says it."""
    return {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}.get(count, f"{count:,}")


def per_scenario(counts: Mapping[str, int], *, noun: bool = True) -> str:
    """How many conversations each scenario has, as a sentence says it."""
    held = set(counts.values())
    if not held:
        return "no scenario"
    said = "conversation" + ("" if held == {1} else "s") + " " if noun else ""
    if len(held) == 1:
        return f"{_few(held.pop())} {said}per scenario"
    return f"{min(held)} to {max(held)} {said}per scenario"


#: What the report says the mark on the audio judge's answers means.
EXPERIMENTAL_SAID = f"The audio judge's answers are experimental: {EXPERIMENTAL_MEANS}"


def experimental_flags_said(flags: int) -> str:
    """The sentence that counts the audio judge's ``flags`` apart from the flags counted."""
    return (f"{counted(flags, 'flag')} from the audio judge {'is' if flags == 1 else 'are'} "
            f"counted apart and not in these figures. {EXPERIMENTAL_SAID}")


def code_words(names: Sequence[str]) -> list[Any]:
    """Names in a sentence, each as code: ``a``, ``a and b``, ``a, b and c``."""
    words: list[Any] = []
    for at, name in enumerate(names):
        if at:
            words.append(" and " if at == len(names) - 1 else ", ")
        words.append(Code(name))
    return words


class Labels:
    """Numbers the report's sections, tables and figures in the order they appear."""

    def __init__(self) -> None:
        self.section = self.subsection = self.table_at = self.figure_at = 0

    def heading(self, text: str) -> Heading:
        self.section += 1
        self.subsection = 0
        return Heading(2, f"{self.section}. {text}")

    def sub(self, text: str) -> Heading:
        self.subsection += 1
        return Heading(3, f"{self.section}.{self.subsection} {text}")

    def table(self) -> str:
        self.table_at += 1
        return f"Table {self.table_at}."

    def figure(self) -> str:
        self.figure_at += 1
        return f"Figure {self.figure_at}."


#: What a reason opens with to say who gave it, which the report's own words already say.
_WHO_SAID = re.compile(r"^.*? (?:said it can't tell|said it didn't apply|said it did not come up"
                       r"|found it ambiguous): ")


def without_who(reason: str) -> str:
    return sentence(_WHO_SAID.sub("", reason, count=1))
