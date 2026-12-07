"""Speech for the tests' tracks: a tone loud enough to be speech, followed by
the quiet end real speech has, a fade below the threshold for speech that is
never silent, so a track's utterances end a hangover after the tone as they
do after a spoken word.
"""
from __future__ import annotations

import math
from collections.abc import MutableSequence, Sequence

from evenwhen.package.spoken import SAMPLE_RATE

#: How long the quiet end of a stretch of speech lasts: longer than the
#: hangover that keeps it in the utterance.
FADE_SECONDS = 0.16
#: The fade's loudness against the tone's: from the first share of the
#: tone's peak to the second, below a tenth of its energy throughout.
FADE_FROM, FADE_TO = 1 / 25, 1 / 100


def sine(loud: float, pitch: float, at: int, rate: int = SAMPLE_RATE, phase: float = 0.0) -> int:
    """The sample ``at`` of a tone of ``pitch`` whose peak is ``loud``, at
    ``rate`` samples a second."""
    return int(loud * math.sin(2 * math.pi * pitch * at / rate + phase))


def fade(count: int, loud: float, pitch: float = 440.0, *, start: int = 0,
         rate: int = SAMPLE_RATE, phase: float = 0.0) -> list[int]:
    """The first ``count`` samples, at most :data:`FADE_SECONDS` of them, of
    the quiet end of a tone of ``pitch`` whose peak is ``loud``, from its
    sample ``start`` on: the tone falling from :data:`FADE_FROM` of that peak
    to :data:`FADE_TO`."""
    each = round(FADE_SECONDS * rate)
    return [sine(loud * (FADE_FROM - (FADE_FROM - FADE_TO) * at / each), pitch, start + at,
                 rate, phase)
            for at in range(min(count, each))]


def lay(samples: MutableSequence[int], bursts: Sequence[tuple[int, int, float]], *,
        pitch: float = 440.0, rate: int = SAMPLE_RATE, phase: float = 0.0) -> None:
    """Lay into ``samples`` a tone of ``pitch`` over each burst, ``(first,
    after, loud)``, its first sample, the sample after its last and its peak,
    each followed by its fade (:func:`fade`), which a burst laid over it
    replaces."""
    for _first, after, loud in bursts:
        for at, one in enumerate(fade(len(samples) - after, loud, pitch, start=after, rate=rate,
                                      phase=phase), start=after):
            samples[at] = one
    for first, after, loud in bursts:
        for at in range(first, after):
            samples[at] = sine(loud, pitch, at, rate, phase)
