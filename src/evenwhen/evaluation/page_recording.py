"""A spoken episode's recording as a page is sent it.

The page of a requirement given ``RECORDING`` gives
:data:`~evenwhen.package.page_labels.RECORDING`, a line saying the recording
is attached (:class:`Heard`), sent with the page as audio, both speakers
mixed on one channel (:func:`mixed`); a breach may
quote a span of it, by its times and the words heard there, which are found
among the words of its turns in it (:func:`~evenwhen.core.quotes.heard_in`).
"""
from __future__ import annotations

import array
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from evenwhen.package.spoken import SAMPLE_WIDTH
from evenwhen.package.tracks import wav


@dataclass(frozen=True)
class Heard:
    """A spoken episode's recording as the page of a requirement given it
    holds it: ``audio``, one WAV file of its two tracks mixed on one channel
    (:func:`mixed`), sent with the page; how many ``seconds`` it lasts; and
    the ``words`` its turns read, among which a quote of it is found."""

    audio: bytes = field(repr=False)
    seconds: float
    words: tuple[Mapping[str, Any], ...]


def mixed(agent: bytes, counterpart: bytes) -> bytes:
    """The two tracks of a recording mixed into one WAV file of one
    channel: each sample the sum of the two, held within 16 bits, the
    shorter track padded with silence. A model that hears is sent one
    channel, since one that is sent two may hear them as one."""
    one, other = array.array("h"), array.array("h")
    one.frombytes(agent[:len(agent) - len(agent) % SAMPLE_WIDTH])
    other.frombytes(counterpart[:len(counterpart) - len(counterpart) % SAMPLE_WIDTH])
    if sys.byteorder == "big":
        one.byteswap()
        other.byteswap()
    length = max(len(one), len(other))
    one.extend([0] * (length - len(one)))
    other.extend([0] * (length - len(other)))
    both = array.array("h", (max(-32768, min(32767, left + right))
                             for left, right in zip(one, other, strict=True)))
    if sys.byteorder == "big":
        both.byteswap()
    return wav(both.tobytes())
