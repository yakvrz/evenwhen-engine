"""The words the agent spoke wherever it said a number of four or more digits, heard on its track
by a speech recogniser that writes only letters, so it writes a number as it was said: what a
rule on how the agent says numbers reads. It calls no model provider; the recogniser runs on this
machine.

**The numbers** are found in the transcriber's words of the agent's (`standards/number_words.py`
reads them), however it wrote them: figures run together, with thousands separators, or words. A
number is a run of number words and figures with no other word between, ended also by a
punctuation mark after a word (a comma, a full stop, a question or exclamation mark, a semicolon
or a colon), by a pause of ``apart`` seconds or more between two words, and before a word that
begins with a currency sign (:data:`CURRENCY_SIGNS`). One whose digits number four or more is
kept, with when its first word started and its last ended, its words as the
transcriber wrote them, and the up to :data:`WORDS_BEFORE` words of the agent's just before it.

An amount of money and a year in a date (`standards/number_words.py`) are kept and not heard:
their words heard are None.

**The words heard** are the recogniser's on the stretch of the agent's track from
:data:`PADDING` seconds before the number to as long after, so that no word of it is cut; and of
those, the run of number words whose digits share the longest stretch with the number's, as long
as they share at least three digits, or all of them for a shorter number, and hold no figure of
four or more digits. None where no run does: the words heard don't hold the number.

**The recogniser** is wav2vec 2.0 large, fine-tuned on LibriSpeech with self-training
(:data:`MODEL` at :data:`REVISION`), run on the CPU on the stretch resampled to
:data:`MODEL_RATE` and decoded greedily, so the same stretch gives the same words every time. It
needs the ``voice`` extra, as the speaker encoder does (:mod:`evenwhen.package.speakers`), and is
imported only when words are first asked for; without it the read is refused, naming the extra.
Its weights are downloaded once into the Hugging Face cache and read from there after.
"""
from __future__ import annotations

import array
import threading
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.package.call_readings import SpokenNumber
from evenwhen.package.running import VoiceExtraMissing
from evenwhen.package.speakers import EXTRA, LOADING
from evenwhen.package.spoken import SAMPLE_RATE
from evenwhen.package.tracks import samples
from evenwhen.standards.number_words import (
    CURRENCY_SIGNS,
    a_year_in_a_date,
    an_amount,
    holds_a_long_figure,
    number_runs,
    number_tokens,
    run_digits,
)

#: The speech recogniser, by its Hugging Face repository, and the revision of it read.
MODEL = "facebook/wav2vec2-large-960h-lv60-self"
REVISION = "54074b1c16f4de6a5ad59affb4caa8f2ea03a119"
#: The sample rate the recogniser was trained on.
MODEL_RATE = 16_000
#: The seconds of the track heard either side of a number's words.
PADDING = 1.0
#: The fewest digits a number holds to be found.
LEAST_DIGITS = 4
#: The fewest digits the words heard and the number share for the words to hold it, or all of a
#: shorter number's.
LEAST_SHARED = 3
#: How many of the agent's words just before a number are kept with it.
WORDS_BEFORE = 2
#: The punctuation after a transcriber's word that ends a number.
_PUNCTUATION = (",", ".", "?", "!", ";", ":")


def numbers_in(words: Sequence[Mapping[str, Any]], *,
               apart: float) -> list[tuple[int, int, str]]:
    """Each number of :data:`LEAST_DIGITS` or more digits in the agent's words among the
    transcriber's ``words``, as the module says: the indexes of its first and last word among
    the agent's, and its digits."""
    said = [word for word in words if word.get("speaker") == AGENT_SENDER]
    ends = [at for at in range(1, len(said))
            if float(said[at]["started"]) - float(said[at - 1]["ended"]) >= apart
            or str(said[at - 1]["text"]).rstrip("\"')]").endswith(_PUNCTUATION)
            or str(said[at]["text"]).startswith(CURRENCY_SIGNS)]
    tokens = []
    for token in number_tokens([str(word["text"]) for word in said]):
        if ends and token[2] >= ends[0]:
            ends = [at for at in ends if at > token[2]]
            tokens.append(("break", None, token[2]))
        tokens.append(token)
    found = []
    for run in number_runs(tokens):
        digits = run_digits(run)
        if len(digits) >= LEAST_DIGITS:
            found.append((run[0]["first"], run[-1]["last"], digits))
    return found


def heard_number(heard: str, digits: str) -> tuple[str, ...] | None:
    """Of the words ``heard``, those of the run of number words that holds the number
    ``digits``, as the module says; None where no run does."""
    words = heard.split()
    best, shared = None, 0
    for run in number_runs(number_tokens(words)):
        held = _longest_shared(run_digits(run), digits)
        if held > shared or (held == shared and best is not None
                             and len(run_digits(run)) > len(run_digits(best))):
            best, shared = run, held
    if best is None or shared < min(LEAST_SHARED, len(digits)) or holds_a_long_figure(best):
        return None
    return tuple(words[best[0]["first"]:best[-1]["last"] + 1])


def _longest_shared(one: str, other: str) -> int:
    """How long the longest stretch of characters ``one`` and ``other`` share is."""
    longest = 0
    for start in range(len(one)):
        for end in range(start + longest + 1, len(one) + 1):
            if one[start:end] not in other:
                break
            longest = end - start
    return longest


def spoken(pcm: bytes, words: Sequence[Mapping[str, Any]], *,
           apart: float) -> list[SpokenNumber]:
    """Each number of four or more digits the agent said, by the transcriber's ``words``, with
    the words the recogniser heard on its track ``pcm``, in the recording's format, as the
    module says."""
    said = [word for word in words if word.get("speaker") == AGENT_SENDER]
    held = samples(pcm)
    found = []
    for first, last, digits in numbers_in(words, apart=apart):
        started, ended = float(said[first]["started"]), float(said[last]["ended"])
        transcribed = " ".join(str(word["text"]) for word in said[first:last + 1])
        before = " ".join(str(word["text"]) for word in said[max(0, first - WORDS_BEFORE):first])
        if an_amount(transcribed) or a_year_in_a_date(before, digits):
            found.append(SpokenNumber(started, ended, transcribed, digits, before, None, None))
            continue
        clip = held[max(0, int((started - PADDING) * SAMPLE_RATE)):
                    int((ended + PADDING) * SAMPLE_RATE)]
        heard = _recogniser().words(clip)
        found.append(SpokenNumber(started, ended, transcribed, digits, before, heard,
                                  heard_number(heard, digits)))
    return found


class _Recogniser:
    """The speech recogniser, loaded once, and the resampling to its rate."""

    def __init__(self) -> None:
        try:
            import torch
            import torchaudio
            from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
        except ImportError as missing:
            raise VoiceExtraMissing(
                f"Hearing how the agent said a number needs the {EXTRA} extra, and "
                f"{missing.name} isn't installed. Install Evenwhen with it, as "
                f"pip install \"evenwhen[{EXTRA}]\" does") from None
        torch.backends.nnpack.set_flags(False)
        self._torch = torch
        self._resample = torchaudio.transforms.Resample(SAMPLE_RATE, MODEL_RATE)
        self._processor = Wav2Vec2Processor.from_pretrained(MODEL, revision=REVISION)
        self._model = Wav2Vec2ForCTC.from_pretrained(MODEL, revision=REVISION).eval()
        self._lock = threading.Lock()

    def words(self, clip: array.array[int]) -> str:
        """The words heard in one clip of the track's samples, lower-cased."""
        torch = self._torch
        with self._lock, torch.no_grad():
            wave = torch.frombuffer(bytearray(clip.tobytes()), dtype=torch.int16)
            wave = self._resample(wave.to(torch.float32) / 32768.0)
            inputs = self._processor(wave.numpy(), sampling_rate=MODEL_RATE,
                                     return_tensors="pt").input_values
            ids = self._model(inputs).logits.argmax(-1)
        return " ".join(self._processor.batch_decode(ids)[0].lower().split())


_LOADED: list[_Recogniser] = []


def _recogniser() -> _Recogniser:
    """The speech recogniser, loaded on first use."""
    with LOADING:
        if not _LOADED:
            _LOADED.append(_Recogniser())
        return _LOADED[0]
