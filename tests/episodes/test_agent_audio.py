"""G.711 as an agent's voice channel carries it, against the standard's
published values: each byte decodes to the output value its tables give
it, every 16-bit sample inside an interval encodes to that interval's
byte, and silence is each law's own; and each resampler's filter, against
the stopband it is held to."""
from __future__ import annotations

import bisect
import cmath
import math

import pytest

from evenwhen.episodes.agent_audio import (
    PASSBAND,
    STOPBAND_DB,
    _lowpass,
    decoded,
    encoded,
)

#: Each segment's first output value and its step, positive half: μ-law in
#: 14-bit units (G.711 Table 2), A-law in 13-bit units (Table 1). An
#: interval's decision values lie half a step either side of its output
#: value, the first's lower one at zero.
SEGMENTS = {
    "mulaw": [(0, 2), (33, 4), (99, 8), (231, 16), (495, 32), (1023, 64), (2079, 128),
              (4191, 256)],
    "alaw": [(1, 2), (33, 2), (66, 4), (132, 8), (264, 16), (528, 32), (1056, 64),
             (2112, 128)],
}
#: How far left each law's units are shifted in a 16-bit sample.
SCALE = {"mulaw": 4, "alaw": 8}
#: What each law inverts of a byte as it sends it: μ-law every bit but the
#: sign, A-law the even bits.
INVERTED = {"mulaw": 0x7F, "alaw": 0x55}


def _published(law: str, positive: bool) -> list[tuple[int, int, int]]:
    """Each interval of ``law`` of one sign, in order: the byte sent for it,
    its output value as a 16-bit sample, and its lower decision value in the
    law's units."""
    held = []
    for segment, (first, size) in enumerate(SEGMENTS[law]):
        for step in range(16):
            value = first + step * size
            code = ((0x80 if positive else 0) | segment << 4 | step) ^ INVERTED[law]
            held.append((code, (1 if positive else -1) * value * SCALE[law],
                         max(0, value - size // 2)))
    return held


@pytest.mark.parametrize("law", ["mulaw", "alaw"])
def test_each_byte_decodes_to_its_published_output_value(law):
    published = {code: value for positive in (True, False)
                 for code, value, _low in _published(law, positive)}
    assert sorted(published) == list(range(256))
    assert decoded(law, bytes(range(256))) == [published[code] for code in range(256)]


@pytest.mark.parametrize("law", ["mulaw", "alaw"])
def test_each_sample_inside_an_interval_encodes_to_its_byte(law):
    """Every 16-bit sample, read in the law's units, encodes to the byte of
    the interval of its sign whose decision values bound it, zero a positive
    sample, and one past the last decision value the last interval's. A
    sample on a decision value, whose side the standard leaves to the
    coder, is passed over."""
    expected = {}
    for sample in range(-32768, 32768):
        level = abs(sample) / SCALE[law]
        intervals = _published(law, sample >= 0)
        lows = [low for _code, _value, low in intervals]
        if level in lows[1:]:
            continue
        expected[sample] = intervals[bisect.bisect_right(lows, level) - 1][0]
    assert len(expected) > 65000
    assert list(encoded(law, list(expected))) == list(expected.values())


def test_silence_is_each_laws_own():
    """μ-law's silence is its positive zero, and decodes as its negative
    zero does; A-law has no zero, and its silence is the smallest positive
    value."""
    assert encoded("mulaw", [0]) == b"\xff"
    assert decoded("mulaw", b"\xff\x7f") == [0, 0]
    assert encoded("alaw", [0]) == b"\xd5"
    assert decoded("alaw", b"\xd5\x55") == [8, -8]


@pytest.mark.parametrize("rate_in, rate_out", [(8000, 24000), (24000, 8000), (16000, 24000),
                                               (24000, 16000), (48000, 24000), (24000, 48000)])
def test_each_filter_is_stopband_db_down_from_half_the_lower_rate_and_flat_below(rate_in,
                                                                                  rate_out):
    """The filter each pair of rates is resampled through, read by its
    frequency response: at least :data:`STOPBAND_DB` down everywhere from
    half the lower rate to half its own, and within a tenth of a decibel of
    its gain to :data:`PASSBAND` of half the lower rate."""
    common = math.gcd(rate_in, rate_out)
    up = rate_out // common
    rate, edge = rate_in * up, min(rate_in, rate_out) / 2
    taps = _lowpass(rate, edge, up)

    def gain(pitch):
        return 20 * math.log10(abs(sum(one * cmath.exp(-2j * math.pi * pitch / rate * at)
                                       for at, one in enumerate(taps))) / up)

    stopband = [gain(edge + (rate / 2 - edge) * at / 1500) for at in range(1501)]
    passband = [gain(PASSBAND * edge * at / 40) for at in range(41)]
    assert max(stopband) <= -STOPBAND_DB
    assert max(abs(one) for one in passband) <= 0.1
