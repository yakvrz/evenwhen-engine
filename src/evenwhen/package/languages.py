"""Which language the agent speaks in each stretch of a call, by spoken
language identification: what a rule that the agent speaks the call's
language reads. It calls no model provider; the model runs on this machine.

**The utterances** are the agent's, as :func:`~evenwhen.package.speakers.utterances`
groups the transcriber's words. Each utterance of at least :data:`WINDOW`
seconds, with :data:`~evenwhen.package.speakers.PADDING` of the track either
side, is cut into windows of :data:`WINDOW` seconds, one every :data:`HOP`
seconds and the last ending where the utterance's clip ends. A
shorter utterance is not identified: too little speech for the model to tell
a language reliably.

**The identification** of a window is SpeechBrain's `ECAPA-TDNN` language
identification model trained on VoxLingua107 (:data:`MODEL` at
:data:`REVISION`), run on the CPU on the window resampled to
:data:`ENCODER_RATE`: the probability it gives each of the 107 languages it
knows, by the language's English name, such as "Spanish".

**The model** needs the ``voice`` extra, as the speaker encoder does
(:mod:`evenwhen.package.speakers`), and is imported only when an
identification is first asked for; without it the read is refused, naming the
extra. Its weights are downloaded once into the Hugging Face cache and read
from there after.
"""
from __future__ import annotations

import array
import threading
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.package.call_readings import Identified
from evenwhen.package.running import VoiceExtraMissing
from evenwhen.package.speakers import EXTRA, LOADING, PADDING, utterances
from evenwhen.package.spoken import SAMPLE_RATE
from evenwhen.package.tracks import samples

#: The language identification model, by its Hugging Face repository, and the
#: revision of it read.
MODEL = "speechbrain/lang-id-voxlingua107-ecapa"
REVISION = "0253049ae131d6a4be1c4f0d8b0ff483a0f8c8e9"
#: How many languages the model tells apart.
LANGUAGE_COUNT = 107
#: The sample rate the model was trained on.
ENCODER_RATE = 16_000
#: How long each window is, in seconds; an utterance shorter than this is
#: not identified.
WINDOW = 3.0
#: The seconds between the starts of two windows of an utterance.
HOP = 1.0


def identified(pcm: bytes, words: Sequence[Mapping[str, Any]], *,
               apart: float) -> list[Identified]:
    """Each window of the agent's utterances of at least :data:`WINDOW` seconds
    on its track ``pcm``, in the recording's format, in order, with the
    probability of each language, as the module says."""
    held = samples(pcm)
    found = []
    for at, (started, ended) in enumerate(utterances(words, apart), 1):
        if ended - started < WINDOW:
            continue
        for first in _starts(max(0.0, started - PADDING), ended + PADDING):
            last = first + WINDOW
            clip = held[int(first * SAMPLE_RATE):int(last * SAMPLE_RATE)]
            found.append(Identified(at, round(first, 3), round(last, 3),
                                    _model().languages(clip)))
    return found


def _starts(started: float, ended: float) -> list[float]:
    """Where each window of an utterance from ``started`` to ``ended`` starts:
    every :data:`HOP` seconds, and the last :data:`WINDOW` seconds before its
    end."""
    starts = []
    at = started
    while at + WINDOW <= ended:
        starts.append(at)
        at += HOP
    if starts[-1] + WINDOW < ended:
        starts.append(ended - WINDOW)
    return starts


class _Model:
    """The language identification model, loaded once, and the resampling to
    its rate."""

    def __init__(self) -> None:
        try:
            import torch
            import torchaudio
            from speechbrain.inference.classifiers import EncoderClassifier
            from speechbrain.utils.fetching import FetchConfig
        except ImportError as missing:
            raise VoiceExtraMissing(
                f"Identifying the language the agent speaks needs the {EXTRA} extra, and "
                f"{missing.name} isn't installed. Install Evenwhen with it, as "
                f"pip install \"evenwhen[{EXTRA}]\" does") from None
        torch.backends.nnpack.set_flags(False)
        self._torch = torch
        self._resample = torchaudio.transforms.Resample(SAMPLE_RATE, ENCODER_RATE)
        self._model = EncoderClassifier.from_hparams(
            source=MODEL, fetch_config=FetchConfig(revision=REVISION),
            run_opts={"device": "cpu"})
        encoder = self._model.hparams.label_encoder
        encoder.expect_len(LANGUAGE_COUNT)
        # Each label is a language's code and its name, as "es: Spanish".
        self._names = [encoder.ind2lab[at].split(": ", 1)[-1]
                       for at in range(len(encoder.ind2lab))]
        self._lock = threading.Lock()

    def languages(self, clip: array.array[int]) -> dict[str, float]:
        """The probability of each language in one clip of the track's samples."""
        torch = self._torch
        with self._lock, torch.no_grad():
            wave = torch.frombuffer(bytearray(clip.tobytes()), dtype=torch.int16)
            wave = wave.to(torch.float32) / 32768.0
            scores = self._model.classify_batch(self._resample(wave).unsqueeze(0))[0]
        return {name: float(one)
                for name, one in zip(self._names, scores.reshape(-1).exp(), strict=True)}


_LOADED: list[_Model] = []


def _model() -> _Model:
    """The language identification model, loaded on first use."""
    with LOADING:
        if not _LOADED:
            _LOADED.append(_Model())
        return _LOADED[0]
