"""The formats an agent's voice channel carries its audio in, and the
conversion each way between the agent's format and the line's.

**The formats.** The agent names its format in its ``ready`` frame:
``encoding``, ``"pcm16"`` (signed 16-bit little-endian, mono), ``"mulaw"``
or ``"alaw"`` (G.711, mono), and ``sample_rate``, one of the rates
:data:`RATES` gives its encoding. Either left out takes its default, the
line's own format, in which the agent is sent and laid its audio byte for
byte. Audio both ways is frames of
:data:`~evenwhen.package.spoken.FRAME_SECONDS` in the agent's format.

**The conversion** (:class:`AgentAudio`). The line is PCM at
:data:`~evenwhen.package.spoken.SAMPLE_RATE`. Each frame of the agent's is
decoded and resampled to it, and each frame the agent is sent is resampled
from it and encoded. G.711 is coded by its tables. The resampler is a
polyphase filter, a Kaiser-windowed sinc computed at the two rates' common
multiple: its stopband begins at half the lower rate, :data:`STOPBAND_DB`
down, so what the lower rate cannot carry is filtered out and none of it
folds back into what it can, and its passband is flat to :data:`PASSBAND`
of that half. Each direction keeps its filter's history across frames and
gives exactly one frame for each frame it is given, so the filter delays
the audio by half its length (:attr:`AgentAudio.delay`). The history the
conversion of the agent's audio holds is dropped by :meth:`AgentAudio.clear`,
which the line calls as the agent clears its audio and before a frame it
lays after a gap, so a stretch the agent sends carries nothing of the one
before it.

The conversion is the standard library's alone: ``audioop`` is not on every
Python this runs on.
"""
from __future__ import annotations

import array
import math
import sys
from collections.abc import Mapping
from functools import cache
from operator import mul
from typing import Any

from evenwhen.package.spoken import FRAME_SECONDS, SAMPLE_RATE, SAMPLE_WIDTH

#: The encodings an agent's audio may be in, each with the sample rates it
#: may be at.
RATES = {"pcm16": (8000, 16000, 24000, 48000), "mulaw": (8000,), "alaw": (8000,)}
#: The format of an agent that names none: the line's own.
DEFAULTS = {"encoding": "pcm16", "sample_rate": SAMPLE_RATE}

#: How far below the passband the resampler's stopband lies, in decibels.
STOPBAND_DB = 60.0
#: How much further down each filter is designed for than
#: :data:`STOPBAND_DB`, so that the window's formulas, which are
#: approximations, still meet it.
DESIGN_MARGIN_DB = 1.0
#: Where the resampler's passband ends, as a share of half the lower rate.
PASSBAND = 0.85


def _summed_products(one: list[float], other: list[float]) -> float:
    return sum(map(mul, one, other))


#: The sum of two lists' products, pair by pair: :func:`math.sumprod` where
#: the Python has it, which is several times as fast.
_dot = getattr(math, "sumprod", _summed_products)


class AgentAudio:
    """The agent's audio format, ``encoding`` at ``sample_rate``, and the
    conversion each way between it and the line's: :meth:`heard` takes a
    frame of the agent's to the line's format, :meth:`said` a frame of the
    line's to the agent's, and :meth:`clear` drops the history the first
    holds."""

    def __init__(self, encoding: str, sample_rate: int) -> None:
        self.encoding, self.sample_rate = encoding, sample_rate
        #: Whether the agent's format is the line's, which is passed through
        #: as it is.
        self.same = (encoding, sample_rate) == (DEFAULTS["encoding"], DEFAULTS["sample_rate"])
        #: The bytes of one of the agent's frames.
        self.frame_bytes = (round(sample_rate * FRAME_SECONDS)
                            * (SAMPLE_WIDTH if encoding == "pcm16" else 1))
        self._in = _Resampler(sample_rate, SAMPLE_RATE)
        self._out = _Resampler(SAMPLE_RATE, sample_rate)
        #: How long the conversion delays the audio each way, in seconds.
        self.delay = self._in.delay

    @classmethod
    def named_in(cls, ready: Mapping[str, Any]) -> AgentAudio:
        """The format the agent's ``ready`` names, each part it leaves out
        its default (:data:`DEFAULTS`); a ``ValueError`` saying what it named
        and what it may name, where that is no format :data:`RATES` holds."""
        encoding = ready.get("encoding", DEFAULTS["encoding"])
        if not isinstance(encoding, str) or encoding not in RATES:
            raise ValueError(f"the agent's ready message gives the encoding {encoding!r}, and the "
                             f"encoding must be {_either(list(RATES))}")
        rate = ready.get("sample_rate", DEFAULTS["sample_rate"])
        if isinstance(rate, bool) or not isinstance(rate, int) or rate not in RATES[encoding]:
            left = [name for name in DEFAULTS if name not in ready]
            raise ValueError(f"the agent's ready message gives {encoding} at {rate!r} samples a "
                             f"second{f', with no {left[0]}' if left else ''}, and {encoding} must "
                             f"be sent at {_either(RATES[encoding])} samples a second")
        return cls(encoding, rate)

    def recorded(self) -> dict[str, Any]:
        """The format, as the episode's speech record keeps it."""
        return {"encoding": self.encoding, "sample_rate": self.sample_rate}

    def heard(self, frame: bytes) -> bytes:
        """One frame of the agent's, in the line's format."""
        if self.same:
            return frame
        samples = (_samples(frame) if self.encoding == "pcm16"
                   else decoded(self.encoding, frame))
        return _pcm(self._in.frame(samples))

    def said(self, frame: bytes) -> bytes:
        """One frame of the line's, in the agent's format."""
        if self.same:
            return frame
        samples = self._out.frame(_samples(frame))
        return _pcm(samples) if self.encoding == "pcm16" else encoded(self.encoding, samples)

    def clear(self) -> None:
        """Drop the history the conversion of the agent's audio holds, so
        what it sends next carries nothing of what it sent before."""
        self._in.reset()


def _either(named: list[Any] | tuple[Any, ...]) -> str:
    """``named``, each written out, the last after ``or``."""
    held = [str(one) for one in named]
    return held[0] if len(held) == 1 else f"{', '.join(held[:-1])} or {held[-1]}"


class _Resampler:
    """One direction's polyphase filter, from ``rate_in`` to ``rate_out``, fed
    a frame at a time: up by ``up`` and down by ``down``, the two rates'
    ratio in lowest terms, through a lowpass at ``rate_in * up`` whose
    stopband begins at half the lower rate (:func:`_lowpass`). Where the two
    rates are one, its one tap passes each sample as it is."""

    def __init__(self, rate_in: int, rate_out: int) -> None:
        common = math.gcd(rate_in, rate_out)
        up, down = rate_out // common, rate_in // common
        taps = [1.0] if up == down else _lowpass(rate_in * up, min(rate_in, rate_out) / 2, up)
        #: How long the filter delays what it is given, in seconds.
        self.delay = (len(taps) - 1) / 2 / (rate_in * up)
        #: How many inputs each output reaches.
        self.width = -(-len(taps) // up)
        taps += [0.0] * (self.width * up - len(taps))
        phases = [taps[phase::up][::-1] for phase in range(up)]
        #: For each output of a frame, where the inputs it reaches start,
        #: counted in the history and the frame together, and the taps of
        #: its phase, last first, which reach them in order.
        self.plan = [(at * down // up, phases[at * down % up])
                     for at in range(round(rate_out * FRAME_SECONDS))]
        self.history: list[float] = []
        self.reset()

    def reset(self) -> None:
        """Forget every input: the filter's history is silence."""
        self.history = [0.0] * (self.width - 1)

    def frame(self, samples: list[int]) -> list[float]:
        """A frame's outputs, the inputs before it in the filter's history.
        A silent frame after a silent history is silence, given as it is;
        otherwise the inputs are held as floats, which multiply faster than
        ints."""
        if not any(samples) and not any(self.history):
            return [0.0] * len(self.plan)
        held, width = self.history + list(map(float, samples)), self.width
        out = [_dot(taps, held[start:start + width]) for start, taps in self.plan]
        self.history = held[len(held) - width + 1:]
        return out


def _lowpass(rate: int, edge: float, gain: int) -> list[float]:
    """A Kaiser-windowed sinc lowpass at ``rate``, :data:`STOPBAND_DB` down
    from ``edge`` on and flat to :data:`PASSBAND` of it, its taps summing to
    ``gain``. Its length is odd, so it delays by a whole number of samples."""
    passband = PASSBAND * edge
    width = 2 * math.pi * (edge - passband) / rate
    designed = STOPBAND_DB + DESIGN_MARGIN_DB
    length = math.ceil((designed - 7.95) / (2.285 * width)) + 1
    length += 1 - length % 2
    beta = 0.1102 * (designed - 8.7)
    cutoff = (passband + edge) / 2 / rate
    middle = (length - 1) // 2
    taps = []
    for at in range(length):
        apart = at - middle
        ideal = (2 * cutoff if apart == 0
                 else math.sin(2 * math.pi * cutoff * apart) / (math.pi * apart))
        taps.append(ideal * _bessel(beta * math.sqrt(1 - (apart / middle) ** 2)))
    scale = gain / sum(taps)
    return [one * scale for one in taps]


def _bessel(x: float) -> float:
    """The modified Bessel function of the first kind and order zero, by its
    series, to a float's precision."""
    total, term, k = 1.0, 1.0, 0
    while term > total * 1e-17:
        k += 1
        term *= (x / (2 * k)) ** 2
        total += term
    return total


def _samples(pcm: bytes) -> list[int]:
    """The samples of 16-bit little-endian PCM."""
    held = array.array("h")
    held.frombytes(pcm)
    if sys.byteorder == "big":
        held.byteswap()
    return held.tolist()


def _pcm(samples: list[float]) -> bytes:
    """``samples``, each rounded and held to 16 bits, as little-endian
    PCM."""
    held = array.array("h", [_clipped(round(one)) for one in samples])
    if sys.byteorder == "big":
        held.byteswap()
    return held.tobytes()


def _clipped(sample: int) -> int:
    return -32768 if sample < -32768 else 32767 if sample > 32767 else sample


def decoded(law: str, coded: bytes) -> list[int]:
    """The 16-bit samples the bytes of the G.711 ``law`` decode to."""
    values = _values(law)
    return [values[code] for code in coded]


def encoded(law: str, samples: list[float] | list[int]) -> bytes:
    """``samples``, each rounded and held to 16 bits, in the G.711
    ``law``."""
    codes = _codes(law)
    return bytes(codes[(_clipped(round(one)) >> 2) + 8192] for one in samples)


@cache
def _values(law: str) -> tuple[int, ...]:
    """The 16-bit sample each byte of the G.711 ``law`` decodes to, by the
    byte."""
    value = _mulaw_value if law == "mulaw" else _alaw_value
    return tuple(value(code) for code in range(256))


@cache
def _codes(law: str) -> bytes:
    """The byte of the G.711 ``law`` each 16-bit sample encodes to, by the
    sample shifted right by 2, plus 8192: the 14 bits μ-law reads, of which
    A-law reads the top 13."""
    code = _mulaw_code if law == "mulaw" else _alaw_code
    return bytes(code(top << 2) for top in range(-8192, 8192))


def _mulaw_value(code: int) -> int:
    """The 16-bit sample a μ-law byte decodes to: G.711's output value, in
    14 bits, shifted left by 2."""
    inverted = ~code & 0xFF
    exponent, mantissa = inverted >> 4 & 0x7, inverted & 0xF
    step = 8 << exponent
    magnitude = (128 << exponent) + step * mantissa + step // 2 - 132
    return magnitude if code & 0x80 else -magnitude


def _mulaw_code(sample: int) -> int:
    """The μ-law byte a 16-bit sample encodes to. A negative sample is
    measured by its ones' complement, so a sample and its complement fall
    in one interval, and silence is the positive zero."""
    magnitude = min(((~sample if sample < 0 else sample) >> 2) + 33, 0x1FFF)
    segment = magnitude.bit_length() - 5
    code = (8 - segment) << 4 | (0xF - (magnitude >> segment & 0xF))
    return code | 0x80 if sample >= 0 else code


def _alaw_value(code: int) -> int:
    """The 16-bit sample an A-law byte decodes to: G.711's output value, in
    13 bits, shifted left by 3."""
    plain = code ^ 0x55
    exponent, mantissa = (plain & 0x7F) >> 4, plain & 0xF
    if exponent:
        mantissa += 16
    magnitude = (mantissa << 4) + 8
    if exponent > 1:
        magnitude <<= exponent - 1
    return magnitude if plain & 0x80 else -magnitude


def _alaw_code(sample: int) -> int:
    """The A-law byte a 16-bit sample encodes to, a negative sample measured
    by its ones' complement, as μ-law's is."""
    magnitude = (~sample if sample < 0 else sample) >> 4
    if magnitude > 15:
        exponent = magnitude.bit_length() - 4
        magnitude = exponent << 4 | (magnitude >> (exponent - 1)) - 16
    return (magnitude | 0x80 if sample >= 0 else magnitude) ^ 0x55
