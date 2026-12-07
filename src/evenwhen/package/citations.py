"""Checking a rule's citation against the text of the document it cites.

A citation's passage is the document's own words: one or more whole units, where a unit is a
heading, a list item, a table row or a sentence. The text is read as CommonMark, line by line,
with ``\\r\\n`` and ``\\r`` read as ``\\n``:

- A heading (one to six ``#`` and a space, closing ``#`` marks dropped) is one unit, unless
  empty.
- A list item (``-``, ``*``, ``+``, or one to nine digits and ``.`` or ``)``, then a space), at any
  indentation, is one unit, with every following line until a blank line or the next block. A
  nested item is a unit of its own.
- A table row (a line starting with ``|``) is one unit, written as the line. A delimiter row is
  none.
- A thematic break (three or more ``-``, ``*`` or ``_``) is none.
- Every other run of non-blank lines is a paragraph, split into sentences. A sentence ends at
  ``.``, ``!`` or ``?``, with any closing quotes or brackets after it, where a space follows.

A unit's words are its text without list markers and heading marks, each run of whitespace
written as one space. A passage is found where its own words, read the same way, are the words
of a run of consecutive units of the text.

A citation names a reference the package declares, or :data:`AGENTS_INSTRUCTIONS`. The load
checks a reference's citations against its text (`package/reference_checks.py`). The agent's
instructions come from the agent at run time, so ``run`` and ``judge`` check those against the
instructions the run's agent turns recorded (:func:`not_in_the_instructions`).
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

#: The name a citation gives the agent's instructions as its document.
AGENTS_INSTRUCTIONS = "the agent's instructions"

_HEADING = re.compile(r"^ {0,3}(#{1,6})(?=[ \t]|$)(.*)$")
_CLOSING_HASHES = re.compile(r"(?:^|[ \t]+)#+[ \t]*$")
_LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|[0-9]{1,9}[.)])[ \t]+(.*)$")
_THEMATIC_BREAK = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_DELIMITER_ROW = re.compile(r"^\|?(?:[ \t]*:?-+:?[ \t]*\|)*[ \t]*:?-+:?[ \t]*\|?[ \t]*$")
_SENTENCE_END = re.compile(r"[.!?][\"'”’)\]}»]*(?= )")
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class ChangedCitation:
    """A rule whose cited ``passage`` of ``document`` isn't in the document's new text. ``around``
    is the new text's units where the passage was: those that stand in its place, or, where it was
    removed with nothing in its place, the unit on each side of where it was. It's empty where the
    old text doesn't hold the passage either."""

    rule: str
    document: str
    passage: str
    around: tuple[str, ...]


def units(text: str) -> list[str]:
    """The words of each unit of ``text``, in order."""
    found: list[str] = []
    paragraph: list[str] = []
    item: list[str] | None = None

    def close() -> None:
        nonlocal item
        if item is not None:
            found.append(_words(" ".join(item)))
            item = None
        if paragraph:
            found.extend(_sentences(_words(" ".join(paragraph))))
            paragraph.clear()

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip() or _THEMATIC_BREAK.match(line):
            close()
        elif heading := _HEADING.match(line):
            close()
            found.append(_words(_CLOSING_HASHES.sub("", heading.group(2))))
        elif listed := _LIST_ITEM.match(line):
            close()
            item = [listed.group(1)]
        elif line.lstrip().startswith("|"):
            close()
            if not _DELIMITER_ROW.match(line.strip()):
                found.append(_words(line))
        elif item is not None:
            item.append(line)
        else:
            paragraph.append(line)
    close()
    return [one for one in found if one]


def found_in(passage: str, text: str) -> bool:
    """Whether ``passage`` is whole units of ``text``."""
    return _place(passage, units(text)) is not None


def not_in_the_instructions(citations: Mapping[str, Mapping[str, str]],
                            instructions: Iterable[str]) -> list[tuple[str, str]]:
    """Each rule, with its passage, whose citation of the agent's instructions isn't whole units
    of any of ``instructions``, the texts the agent's turns recorded."""
    texts = [units(one) for one in dict.fromkeys(instructions)]
    return [(rule, cited["passage"]) for rule, cited in citations.items()
            if cited["document"] == AGENTS_INSTRUCTIONS
            and not any(_place(cited["passage"], one) is not None for one in texts)]


def changed(citations: Mapping[str, Mapping[str, str]], old: Mapping[str, str],
            new: Mapping[str, str]) -> list[ChangedCitation]:
    """Each rule of ``citations``, ``{document, passage}`` by the rule's name, whose passage isn't
    whole units of its document's text in ``new``, in the order of ``citations``. ``old`` and
    ``new`` hold each document's text by its name: a reference's, or the agent's instructions
    under :data:`AGENTS_INSTRUCTIONS`. A document missing from ``new`` reads as having no text, and
    a citation of a document in neither is left out."""
    listed = []
    for rule, cited in citations.items():
        document, passage = cited["document"], cited["passage"]
        if document not in old and document not in new:
            continue
        before, after = units(old.get(document, "")), units(new.get(document, ""))
        if _place(passage, after) is not None:
            continue
        was = _place(passage, before)
        listed.append(ChangedCitation(rule, document, passage,
                                      () if was is None else _around(before, after, was)))
    return listed


def _words(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _sentences(text: str) -> list[str]:
    sentences: list[str] = []
    start = 0
    for end in _SENTENCE_END.finditer(text):
        sentences.append(text[start:end.end()].strip())
        start = end.end()
    sentences.append(text[start:].strip())
    return sentences


def _place(passage: str, held: Sequence[str]) -> tuple[int, int] | None:
    """Where ``passage`` stands in the units ``held``, as the first unit and the one after its
    last; None where it isn't a run of them."""
    wanted = " ".join(units(passage))
    if not wanted:
        return None
    for first, unit in enumerate(held):
        if not wanted.startswith(unit):
            continue
        joined, last = unit, first + 1
        while len(joined) < len(wanted) and last < len(held):
            joined, last = f"{joined} {held[last]}", last + 1
        if joined == wanted:
            return first, last
    return None


def _around(before: Sequence[str], after: Sequence[str], was: tuple[int, int]) -> tuple[str, ...]:
    """The units of ``after`` that stand where the units ``was`` names stood in ``before``, as a
    diff of the two lists of units matches them; where none do, the unit on each side of that
    place."""
    start, end = was
    low = high = point = None
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        inside = start < i1 < end if i1 == i2 else i1 < end and i2 > start
        if not inside:
            continue
        if point is None:
            point = j1
        if tag == "equal":
            j1, j2 = j1 + max(start, i1) - i1, j1 + min(end, i2) - i1
        if j2 > j1:
            low = j1 if low is None else min(low, j1)
            high = j2 if high is None else max(high, j2)
    if low is not None and high is not None:
        return tuple(after[low:high])
    point = point or 0
    return tuple(after[max(point - 1, 0):point + 1])
