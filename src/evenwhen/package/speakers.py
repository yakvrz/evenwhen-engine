"""How closely each utterance of the agent's matches its voice in the rest of the
call, by speaker embeddings: what a rule that the agent keeps one voice reads.
It calls no model provider; the speaker encoder runs on this machine.

**The utterances** are the transcriber's words of the agent's, grouped where
less than ``apart`` seconds lie between one word's end and the next one's
start, each cut from the agent's track with :data:`PADDING` either side. They
come from the words and not from the track's energy: a voice model makes sounds
that are not speech, such as humming while it works, and those match its voice
poorly.

**The embedding** of each is SpeechBrain's `ECAPA-TDNN` speaker encoder trained on
VoxCeleb (:data:`MODEL` at :data:`REVISION`), run on the CPU on the utterance
resampled to :data:`ENCODER_RATE`, and scaled to length 1. Its **similarity** is
the cosine similarity between its embedding and the mean of the embeddings of
the agent's other utterances of at least :data:`REFERENCE_SECONDS`, rounded to
three places: None where fewer than two such utterances are left to compare it
with, or where it is shorter than :data:`SHORTEST_CLIP` with its padding.

**The windows** of an utterance of at least :data:`WINDOWED_SECONDS` are its
clip cut into windows of :data:`WINDOW` seconds, one every :data:`HOP` seconds
and the last ending where the clip ends, each embedded and compared with the
same mean as the whole utterance: a stretch of another voice inside a long
utterance is lost in the rest of it when the utterance is embedded whole, and
shows in the windows that fall on it.

**The encoder** needs the ``voice`` extra, torch, torchaudio and speechbrain,
which are imported only when a similarity is first asked for; without them the
read is refused, naming the extra (:class:`VoiceExtraMissing`). Its weights are
downloaded once into the Hugging Face cache, as any model from Hugging Face is,
and read from there after. `NNPACK`, which PyTorch uses for convolutions on some
CPUs, runs this encoder far slower, so it is turned off.
"""
from __future__ import annotations

import array
import threading
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.package.call_readings import Scored, Window
from evenwhen.package.running import VoiceExtraMissing
from evenwhen.package.spoken import SAMPLE_RATE
from evenwhen.package.tracks import samples

#: The speaker encoder, by its Hugging Face repository, and the revision of it
#: read.
MODEL = "speechbrain/spkrec-ecapa-voxceleb"
REVISION = "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"
#: The optional dependencies the encoder needs, by the extra that installs them.
EXTRA = "voice"
#: The sample rate the encoder was trained on.
ENCODER_RATE = 16_000
#: The seconds of the track cut with an utterance either side of its words.
PADDING = 0.05
#: How long another utterance must be for its embedding to be part of what an
#: utterance is compared with: shorter speech carries too little of a voice.
REFERENCE_SECONDS = 1.0
#: The shortest clip the encoder is run on, in seconds, padding included.
SHORTEST_CLIP = 0.1
#: How long an utterance must be, in seconds, for its windows to be compared too.
WINDOWED_SECONDS = 3.0
#: How long each window is, in seconds.
WINDOW = 2.0
#: The seconds between the starts of two windows of an utterance.
HOP = 0.5


def utterances(words: Sequence[Mapping[str, Any]], apart: float) -> list[tuple[float, float]]:
    """The agent's utterances by the transcriber's ``words``, in order: its
    words grouped where less than ``apart`` seconds lie between one word's end
    and the next one's start, each ``(started, ended)``."""
    found: list[list[float]] = []
    for word in words:
        if word.get("speaker") != AGENT_SENDER:
            continue
        started, ended = float(word["started"]), float(word["ended"])
        if found and started - found[-1][1] < apart:
            found[-1][1] = max(found[-1][1], ended)
        else:
            found.append([started, ended])
    return [(started, ended) for started, ended in found]


def scored(pcm: bytes, words: Sequence[Mapping[str, Any]], *, apart: float) -> list[Scored]:
    """Each of the agent's utterances (:func:`utterances`) on its track ``pcm``,
    in the recording's format, with its similarity to the rest of the agent's
    speech, as the module says."""
    spans = utterances(words, apart)
    held = samples(pcm)
    embedded = _embedded(held, spans)
    found = []
    for at, (started, ended) in enumerate(spans):
        others = [one for other, one in enumerate(embedded)
                  if other != at and one is not None
                  and spans[other][1] - spans[other][0] >= REFERENCE_SECONDS]
        own = embedded[at]
        if own is None or len(others) < 2:
            found.append(Scored(started, ended, None))
            continue
        reference = _mean(others)
        windows = (() if ended - started < WINDOWED_SECONDS
                   else _windows(held, started, ended, reference))
        found.append(Scored(started, ended, round(_cosine(own, reference), 3), windows))
    return found


def _windows(held: array.array[int], started: float, ended: float,
             reference: Sequence[float]) -> tuple[Window, ...]:
    """The windows of the utterance from ``started`` to ``ended``, cut with its
    padding from the track's samples ``held``, each compared with
    ``reference``."""
    first = max(0, int((started - PADDING) * SAMPLE_RATE))
    last = min(len(held), int((ended + PADDING) * SAMPLE_RATE))
    width, hop = int(WINDOW * SAMPLE_RATE), int(HOP * SAMPLE_RATE)
    starts = list(range(first, last - width + 1, hop))
    if starts[-1] != last - width:
        starts.append(last - width)
    return tuple(Window(round(at / SAMPLE_RATE, 3), round((at + width) / SAMPLE_RATE, 3),
                        round(_cosine(_unit(_encoder().embedding(held[at:at + width])),
                                      reference), 3))
                 for at in starts)


def _mean(vectors: Sequence[Sequence[float]]) -> list[float]:
    """The mean of ``vectors``, scaled to length 1."""
    return _unit([sum(column) / len(vectors) for column in zip(*vectors, strict=True)])


def _unit(vector: Sequence[float]) -> list[float]:
    length = sum(one * one for one in vector) ** 0.5
    return [one / length for one in vector]


def _cosine(one: Sequence[float], other: Sequence[float]) -> float:
    """The cosine similarity of two vectors of length 1."""
    return sum(a * b for a, b in zip(one, other, strict=True))


def _embedded(held: array.array[int],
              spans: Sequence[tuple[float, float]]) -> list[list[float] | None]:
    """The embedding of each span of the track's samples ``held``, cut with its
    padding, scaled to length 1; None for a clip shorter than
    :data:`SHORTEST_CLIP`."""
    clips = []
    for started, ended in spans:
        first = max(0, int((started - PADDING) * SAMPLE_RATE))
        last = min(len(held), int((ended + PADDING) * SAMPLE_RATE))
        clips.append(held[first:last] if last - first >= SHORTEST_CLIP * SAMPLE_RATE else None)
    if not any(one is not None for one in clips):
        return [None] * len(clips)
    return [None if clip is None else _unit(_encoder().embedding(clip)) for clip in clips]


class _Encoder:
    """The speaker encoder, loaded once, and the resampling to its rate."""

    def __init__(self) -> None:
        try:
            import torch
            import torchaudio
            from speechbrain.inference.speaker import EncoderClassifier
            from speechbrain.utils.fetching import FetchConfig
        except ImportError as missing:
            raise VoiceExtraMissing(
                f"Comparing the agent's voice across a call needs the {EXTRA} extra, and "
                f"{missing.name} isn't installed. Install Evenwhen with it, as "
                f"pip install \"evenwhen[{EXTRA}]\" does") from None
        torch.backends.nnpack.set_flags(False)
        self._torch = torch
        self._resample = torchaudio.transforms.Resample(SAMPLE_RATE, ENCODER_RATE)
        self._model = EncoderClassifier.from_hparams(
            source=MODEL, fetch_config=FetchConfig(revision=REVISION),
            run_opts={"device": "cpu"})
        self._lock = threading.Lock()

    def embedding(self, clip: array.array[int]) -> list[float]:
        """The embedding of one clip of the track's samples."""
        torch = self._torch
        with self._lock, torch.no_grad():
            wave = torch.frombuffer(bytearray(clip.tobytes()), dtype=torch.int16)
            wave = wave.to(torch.float32) / 32768.0
            made = self._model.encode_batch(self._resample(wave).unsqueeze(0))
        return [float(one) for one in made.reshape(-1).double()]


#: Held while any of the speech models loads, the speaker encoder here, the
#: language model or the speech recogniser: SpeechBrain and transformers import
#: their modules lazily, and two threads importing them at once can deadlock.
LOADING = threading.Lock()
_LOADED: list[_Encoder] = []


def _encoder() -> _Encoder:
    """The speaker encoder, loaded on first use."""
    with LOADING:
        if not _LOADED:
            _LOADED.append(_Encoder())
        return _LOADED[0]
