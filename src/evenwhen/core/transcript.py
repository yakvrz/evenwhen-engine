"""How a spoken conversation's transcript words are laid out turn by turn: the words of each
utterance (:func:`placed`), a mark over speech no word was heard of (:func:`marked`), and an
utterance's words split around the calls the agent made while speaking (:func:`around_calls`).

The judge's page lays out a spoken turn with these (`evaluation/page_conversation.py`). An exported
record carries this file beside its ``check.py``, which uses it to check that each prompt shows what
was said, laid out as the page lays it out (`cli/export.py`). It imports nothing but Python's
standard library, and must not.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

#: What a turn's text holds over a stretch of speech no word covered
#: (:func:`~evenwhen.package.tracks.untranscribed`) that gave none when transcribed again on its
#: own (:func:`marked`). No rule's code reads it (:func:`~evenwhen.package.spoken.unmarked`).
UNTRANSCRIBED = "[speech not transcribed]"


def marked(words: Sequence[Mapping[str, Any]],
           retried: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The words of the turns as their texts show them: ``words``, and over
    each stretch of speech the transcriber heard again, ``retried``, that
    gave no words and that no word of its speaker's overlaps, one of
    :data:`UNTRANSCRIBED`, in order of their start. The words the row keeps
    never hold it, so nothing that reads them counts it."""
    marks = [{"speaker": one["speaker"], "text": UNTRANSCRIBED, "started": one["started"],
              "ended": one["ended"], "confidence": None}
             for one in retried if not one["words"] and not any(
                 word["speaker"] == one["speaker"] and word["started"] < one["ended"]
                 and word["ended"] > one["started"] for word in words)]
    return sorted([*words, *marks], key=lambda word: (word["started"], word["speaker"]))


def placed(words: Sequence[Mapping[str, Any]],
           spoken: Sequence[Mapping[str, Any]]) -> list[list[Mapping[str, Any]]]:
    """The transcript's words of each utterance, in order: a word belongs to
    the utterance of its speaker whose span holds the word's midpoint, else
    the nearest. A word of a speaker with no utterance belongs to none."""
    held: list[list[Mapping[str, Any]]] = [[] for _ in spoken]
    for word in words:
        middle = (word["started"] + word["ended"]) / 2
        mine = [at for at, one in enumerate(spoken) if one["speaker"] == word["speaker"]]
        if not mine:
            continue
        nearest = min(mine, key=lambda at: (max(0.0, spoken[at]["started"] - middle,
                                                middle - spoken[at]["ended"]), at))
        held[nearest].append(word)
    return held


def around_calls(words: Sequence[Mapping[str, Any]],
                 made_at: "Sequence[float | None]") -> list[list[Mapping[str, Any]]]:
    """An utterance's ``words`` split around the calls made during it, ``made_at`` the time each
    call was made, in the order made: the words that started before the first call, then those
    that started before the second, and so on, and last the words after the last call. There is
    one more piece than there are calls, and a piece may be empty. A call with no time takes no
    words before it."""
    pieces, at = [], 0
    for made in made_at:
        start = at
        while at < len(words) and made is not None and words[at]["started"] < made:
            at += 1
        pieces.append(list(words[start:at]))
    pieces.append(list(words[at:]))
    return pieces


def text_of(words: Sequence[Mapping[str, Any]]) -> str:
    """Words as a turn's text holds them: joined with single spaces."""
    return " ".join(str(word["text"]) for word in words)
