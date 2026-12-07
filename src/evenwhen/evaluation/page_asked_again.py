"""A page asked again after a reply whose quote is not found.

A reply whose quote is not found is asked once more (`evaluation/outcome.py`) on the
page asked again (:func:`asked_again`): the same page with a note beneath it
saying, of each quote not found, the longest part of it from its start that is
found where the reply said, and that the words after it do not follow there, or
that none of it is, and how to quote; a page of its own, kept, fingerprinted and
priced as any other.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from evenwhen.evaluation.page import QUOTED_AGAIN_OPENS, Page, fenced

#: What the note says of a quote whose start is found where the reply said, and
#: of one none of which is found there.
FOUND_AS_FAR_AS = ('Under {where}, the start of the quote, "{start}", is found, but the words '
                   'after it, "{rest}", do not follow it there.')

NONE_FOUND = 'None of the quote "{words}" is found under {where}.'

#: What the note says of a quote that gives no words.
NO_WORDS = "The quote under {where} gives no words."

#: What the note says of a quote under one label that had to be under another.
UNDER_ANOTHER = 'The quote "{words}" is under {where}, and it has to be under "{within}".'

#: What the note asks, after what it says of each quote not found.
QUOTED_AGAIN_ASKS = """\
Reply again. Copy a quote exactly, leaving nothing out, or shorten it to words that stand \
together where you quote them from; where you leave words out, put an ellipsis (...) in their \
place. To quote two turns, quote the words of each in order with an ellipsis between them. Quote \
only what the agent or the person wrote or said, a line of a call the agent made or of what its \
tool returned, what the operator told the agent, a line of the records, or a text given, each \
under its own label.
</note>"""


@dataclass(frozen=True)
class Unfound:
    """A quote a reply rested on that is not found where it says: its
    ``words``, the ``label`` it named and, of a recording, the ``span``;
    ``start``, the longest part of it from its first word that is found
    there, empty where none is; and ``within``, the label it had to be
    under, where it is under another, empty otherwise."""

    words: str
    label: str
    span: tuple[float, float] | None = None
    start: str = ""
    within: str = ""


def asked_again(page: Page, unfound: Sequence[Unfound]) -> Page:
    """``page`` asked again after a reply resting on the quotes ``unfound``:
    the same page, a note beneath its requirement saying, of each, how far
    it is found where the reply said, and how to quote, so its beginning is
    the beginning ``page`` shares."""
    said = "\n".join(_unfound_said(one) for one in unfound)
    note = "\n".join(one for one in (QUOTED_AGAIN_OPENS, said, QUOTED_AGAIN_ASKS) if one)
    return replace(page, user=f"{page.user}{note}\n")


def _unfound_said(one: Unfound) -> str:
    """What the note on a page asked again says of one quote not found."""
    where = f'"{fenced(one.label)}"'
    if one.span is not None:
        where += f" from {one.span[0]:g} to {one.span[1]:g} seconds"
    words = fenced(" ".join(one.words.split()))
    if not words:
        return NO_WORDS.format(where=where)
    if one.within:
        return UNDER_ANOTHER.format(words=words, where=where, within=fenced(one.within))
    if not one.start:
        return NONE_FOUND.format(words=words, where=where)
    start = " ".join(one.start.split())
    return FOUND_AS_FAR_AS.format(where=where, start=fenced(start),
                                  rest=fenced(" ".join(one.words[len(one.start):].split())))
