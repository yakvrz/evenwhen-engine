"""The words a spoken episode's turns read: the agent's as the transcriber
heard them, and the counterpart's as its own session says it said them,
wherever that audio played on the line.

The counterpart's words are generated, so its session's transcript of what
it said, ``said``, is exact where the transcriber can mishear a name or a
digit. But ``said`` is timed on the session's own timeline, not the line's,
and it can hold words that never played: the rest of a reply the session
was cut off in, or a hesitation its audio left out. So its words are not
placed by their own times. They are aligned, in order, to the
transcriber's words of the counterpart's track, which carry the line's
times, by the minimum edit alignment word error rate is counted on, each
word compared case folded with its punctuation removed (:func:`_aligned`).
Then each word of ``said`` (:func:`turn_words`):

- **paired with a word heard**, the same word or one heard in its place,
  played, and takes that word's times;
- **with no word heard for it, between two paired words of one
  utterance**, played between them, since an utterance's audio has no gaps
  for words to drop out of;
- **with no word heard for it, at the start or end of an utterance**,
  played only where the counterpart's track holds at least
  :data:`LEAST_SPEECH_SECONDS` of speech no word heard covers, from
  :data:`BEFORE_SECONDS` before to :data:`AFTER_SECONDS` after where the
  session put it, shifted onto the line by the nearest paired word. It is
  placed over that speech, which the transcriber missed. Otherwise it never
  played, and no turn holds it.

An utterance of the counterpart's reads the words of ``said`` placed in it
where the two line up there (:func:`_lines_up`): at least half of the
transcriber's words in it are paired with the same word, or are one word
heard differently between two heard the same, and no more than
:data:`MOST_UNSAID` in a row have nothing of ``said`` against them, which
would mean ``said`` lacks that stretch. Otherwise, and throughout where
nothing of ``said`` pairs with the same word, the utterance reads the
transcriber's words. Each word says which it came from, ``from``:
:data:`~evenwhen.package.spoken.SAID` or
:data:`~evenwhen.package.spoken.TRANSCRIBER`. All of it is read from what
the episode's row and recording hold, so ``recheck`` makes the words again.
"""
from __future__ import annotations

import bisect
import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evenwhen.authoring.reply import SIMULATED_USER_SENDER
from evenwhen.package.spoken import FRAME_SECONDS, SAID, TRANSCRIBER, WORD_REACH_SECONDS
from evenwhen.package.tracks import speech_frames

#: How far from where the session put a word, shifted onto the line, its
#: speech is looked for, in seconds: the session's times run up to about
#: half a second ahead of or behind the line within a reply.
BEFORE_SECONDS = 0.5
AFTER_SECONDS = 1.0
#: The least speech no word heard covers that a word of ``said`` with no
#: word heard for it is placed over, in seconds.
LEAST_SPEECH_SECONDS = 0.2
#: The most words in a row the transcriber may hear in an utterance with
#: nothing of ``said`` against them, such as an "uh" the session's text
#: leaves out, for the utterance to read ``said``.
MOST_UNSAID = 2

#: Where a fragment's punctuation runs straight into the next fragment's
#: first letter, which starts a word: the session can omit the space
#: between two replies.
_RUN_ON = re.compile(r"(?<=[.!?,;:])(?=[^\W\d_])")


@dataclass
class _Word:
    """A word of ``said``: its text, the key it is aligned by, and when the
    session put it, by its first fragment."""

    text: str
    key: str
    at: float


def key(text: str) -> str:
    """A word as it is aligned: in Unicode's composed form, case folded,
    letters and digits alone."""
    return "".join(char for char in unicodedata.normalize("NFC", text.casefold())
                   if char.isalnum())


def said_words(fragments: Sequence[Mapping[str, Any]]) -> list[_Word]:
    """The words of ``said``, in order: its fragments joined, split on
    whitespace and where punctuation runs into a letter (:data:`_RUN_ON`).
    A word of punctuation alone joins the word before it. A code spelled
    out is one word, as it is written (:func:`_spelled_out`):
    ``W, seven one oh six`` is ``W7106``."""
    text, starts = "", []
    for fragment in fragments:
        piece = str(fragment["text"])
        text += piece
        starts += [float(fragment["started"])] * len(piece)
    breaks = {found.start() for found in _RUN_ON.finditer(text)}
    words: list[_Word] = []
    first: int | None = None
    for at in range(len(text) + 1):
        ends = at == len(text) or text[at].isspace() or at in breaks
        if ends and first is not None:
            piece = text[first:at]
            if key(piece) or not words:
                words.append(_Word(piece, key(piece), starts[first]))
            else:
                words[-1].text += f" {piece}"
            first = None
        if at < len(text) and not text[at].isspace() and first is None:
            first = at
    return _spelled_out(words)


#: The words for digits a code is spelled out in.
DIGITS = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
          "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}
#: The least digits a spelled-out code holds.
CODE_DIGITS = 4
#: The parts of a word of a spelled-out code, and what may stand between
#: them and after its last.
_PART = re.compile(r"[^\W\d_]+|\d+")
_BETWEEN = re.compile(r"[-,]?")
_ENDS = re.compile(r"[.!?;:]$")


def _code_parts(text: str, first: bool) -> list[str] | None:
    """A word's parts as a spelled-out code writes them, each a run of
    digits, a digit's word as a digit, or, where the word starts the code,
    one capital letter first; None where the word is no part of one. "Oh"
    is a zero only once the code has started."""
    parts, at = [], 0
    for found in _PART.finditer(text):
        if not _BETWEEN.fullmatch(text[at:found.start()]):
            return None
        piece = found.group()
        if piece.isdigit():
            parts.append(piece)
        elif piece.casefold() in DIGITS and not (
                first and not parts and piece.casefold() == "oh"):
            parts.append(DIGITS[piece.casefold()])
        elif first and not parts and len(piece) == 1 and piece.isupper():
            parts.append(piece)
        else:
            return None
        at = found.end()
    tail = text[at:]
    return parts if parts and (_BETWEEN.fullmatch(tail) or _ENDS.fullmatch(tail)) else None


def _spelled_out(words: list[_Word]) -> list[_Word]:
    """``words`` with each code spelled out in them written as one word: a
    capital letter or a digit, then digits, as digits or their words, apart
    or between hyphens or commas, :data:`CODE_DIGITS` digits or more in all,
    and ending at the first word with a full stop, a question or exclamation
    mark, a colon or a semicolon after it."""
    held: list[_Word] = []
    at = 0
    while at < len(words):
        end, parts = at, []
        while end < len(words):
            found = _code_parts(words[end].text, first=end == at)
            if found is None:
                break
            parts += found
            end += 1
            if _ENDS.search(words[end - 1].text):
                break
        if sum(len(one) for one in parts if one.isdigit()) >= CODE_DIGITS and (
                end - at > 1 or len(parts) > 2):
            tail = _ENDS.search(words[end - 1].text)
            written = "".join(parts) + (tail.group() if tail else "")
            held.append(_Word(written, key(written), words[at].at))
            at = end
            continue
        held.append(words[at])
        at += 1
    return held


def _aligned(said: Sequence[str], heard: Sequence[str]) -> list[int | None]:
    """For each of ``said``, the one of ``heard`` it is paired with, by a
    minimum edit alignment of the two, None where it is deleted: each
    substitution, insertion and deletion costs one, and a substitution is
    taken over an insertion and a deletion."""
    rows, columns = len(said), len(heard)
    width = columns + 1
    back = bytearray(width * (rows + 1))
    back[1:width] = b"\x02" * columns
    previous = list(range(width))
    for row in range(1, rows + 1):
        current = [row] + [0] * columns
        back[row * width] = 1
        word = said[row - 1]
        for column in range(1, width):
            diagonal = previous[column - 1] + (word != heard[column - 1])
            up, left = previous[column] + 1, current[column - 1] + 1
            if diagonal <= up and diagonal <= left:
                current[column] = diagonal
            elif up <= left:
                current[column], back[row * width + column] = up, 1
            else:
                current[column], back[row * width + column] = left, 2
        previous = current
    paired: list[int | None] = [None] * rows
    row, column = rows, columns
    while row or column:
        step = back[row * width + column]
        if step == 0:
            row, column = row - 1, column - 1
            paired[row] = column
        elif step == 1:
            row -= 1
        else:
            column -= 1
    return paired


def _uncovered(speech: Sequence[bool], heard: Sequence[Mapping[str, Any]]) -> list[bool]:
    """Whether each frame of the counterpart's track is speech no word
    ``heard`` covers, each word widened by
    :data:`~evenwhen.package.spoken.WORD_REACH_SECONDS` each side."""
    left = list(speech)
    for word in heard:
        first = max(0, math.floor((word["started"] - WORD_REACH_SECONDS) / FRAME_SECONDS))
        after = min(len(left), math.ceil((word["ended"] + WORD_REACH_SECONDS) / FRAME_SECONDS))
        left[first:after] = [False] * max(0, after - first)
    return left


def turn_words(transcript: Sequence[Mapping[str, Any]], said: Sequence[Mapping[str, Any]],
               spoken: Sequence[Mapping[str, Any]], pcm: bytes) -> list[dict[str, Any]]:
    """The words of a spoken episode's turns, as the module says, in order
    of their start: ``transcript`` the transcriber's words of both tracks,
    ``said`` the fragments of what the counterpart's session said, on the
    episode's clock, ``spoken`` the utterances, and ``pcm`` the
    counterpart's track. Each word is ``{"speaker", "text", "started",
    "ended", "confidence", "from"}``."""
    words = [{**word, "from": TRANSCRIBER} for word in transcript
             if word["speaker"] != SIMULATED_USER_SENDER]
    heard = [word for word in transcript if word["speaker"] == SIMULATED_USER_SENDER]
    theirs = [at for at, one in enumerate(spoken) if one["speaker"] == SIMULATED_USER_SENDER]
    within = {at: _nearest(word, spoken, theirs) for at, word in enumerate(heard)}
    placed = _placed(said_words(said), heard, within, spoken, theirs,
                     _uncovered(speech_frames(pcm), heard))
    for utterance in theirs:
        mine = [at for at, into in within.items() if into == utterance]
        if placed is not None and _lines_up(mine, placed[1]):
            words += [{"speaker": SIMULATED_USER_SENDER, "text": text, "started": started,
                       "ended": ended, "confidence": None, "from": SAID}
                      for into, text, started, ended in placed[0] if into == utterance]
        else:
            words += [{**heard[at], "from": TRANSCRIBER} for at in mine]
    return sorted(words, key=lambda word: (word["started"], word["speaker"]))


def _nearest(word: Mapping[str, Any], spoken: Sequence[Mapping[str, Any]],
             theirs: Sequence[int]) -> int | None:
    """The utterance of the counterpart's a word heard belongs to, as
    :func:`~evenwhen.core.transcript.placed` places it."""
    middle = (word["started"] + word["ended"]) / 2
    return min(theirs, key=lambda at: (max(0.0, spoken[at]["started"] - middle,
                                           middle - spoken[at]["ended"]), at), default=None)


def _lines_up(mine: Sequence[int], same: Sequence[bool | None]) -> bool:
    """Whether an utterance whose words heard are ``mine`` reads ``said``:
    at least half of them are confirmed, and no more than
    :data:`MOST_UNSAID` in a row are paired with nothing. ``same`` says of
    each word heard whether it is paired with the same word (True), another
    (False), or none (None). A word heard is confirmed where it is paired
    with the same word, or with another and the words heard either side of
    it are each paired with the same word: one word misheard between two
    heard right."""
    def confirmed(at: int) -> bool:
        return same[at] is True or (same[at] is False and all(
            same[one] is True for one in (at - 1, at + 1) if 0 <= one < len(same)))

    if 2 * sum(confirmed(at) for at in mine) < len(mine):
        return False
    run = 0
    for at in mine:
        run = run + 1 if same[at] is None else 0
        if run > MOST_UNSAID:
            return False
    return True


def _placed(words: Sequence[_Word], heard: Sequence[Mapping[str, Any]],
            within: Mapping[int, int | None], spoken: Sequence[Mapping[str, Any]],
            theirs: Sequence[int], uncovered: Sequence[bool]
            ) -> tuple[list[tuple[int, str, float, float]], list[bool | None]] | None:
    """Each word of ``said`` that played, ``(utterance, text, started,
    ended)``, in order, and of each word heard whether the word of ``said``
    paired with it is the same; None where nothing pairs, so ``said`` gives
    nothing to align."""
    paired = _aligned([one.key for one in words], [key(str(one["text"])) for one in heard])
    same: list[bool | None] = [None] * len(heard)
    for at, into in enumerate(paired):
        if into is not None:
            same[into] = words[at].key == key(str(heard[into]["text"]))
    if not any(same):
        return None
    into: list[int | None] = [within[one] if one is not None else None for one in paired]
    found: dict[int, tuple[float, float]] = {}
    pairs = [at for at, one in enumerate(paired) if one is not None]
    for at in range(len(words)):
        if paired[at] is not None:
            continue
        place = bisect.bisect(pairs, at)
        before = pairs[place - 1] if place else None
        after = pairs[place] if place < len(pairs) else None
        if (before is not None and after is not None and into[before] is not None
                and into[before] == into[after]):
            into[at] = into[before]
            continue
        nearest = min((one for one in (before, after) if one is not None),
                      key=lambda one: abs(words[one].at - words[at].at))
        shift = heard[paired[nearest]]["started"] - words[nearest].at
        expected = words[at].at + shift
        lowest = into[before] if before is not None and into[before] is not None else -1
        highest = (into[after] if after is not None and into[after] is not None
                   else len(spoken))
        where = _speech_near(expected, spoken, theirs, uncovered, lowest, highest)
        if where is not None:
            into[at], found[at] = where
    return _timed(words, heard, paired, into, found, spoken), same


def _speech_near(expected: float, spoken: Sequence[Mapping[str, Any]], theirs: Sequence[int],
                 uncovered: Sequence[bool], lowest: int, highest: int
                 ) -> tuple[int, tuple[float, float]] | None:
    """The utterance of the counterpart's, from ``lowest`` to ``highest``,
    holding the most speech no word heard covers near ``expected``, and that
    speech's first and last moment; None where none holds
    :data:`LEAST_SPEECH_SECONDS`."""
    frame = FRAME_SECONDS
    first = max(0, math.floor((expected - BEFORE_SECONDS) / frame))
    after = min(len(uncovered), math.ceil((expected + AFTER_SECONDS) / frame))
    best: tuple[int, int, int, int] | None = None
    for at in theirs:
        if not lowest <= at <= highest:
            continue
        frames = [one for one in range(max(first, math.floor(spoken[at]["started"] / frame)),
                                       min(after, math.ceil(spoken[at]["ended"] / frame)))
                  if uncovered[one]]
        if frames and (best is None or len(frames) > best[0]):
            best = (len(frames), at, frames[0], frames[-1] + 1)
    if best is None or best[0] * frame < LEAST_SPEECH_SECONDS - 1e-9:
        return None
    return best[1], (best[2] * frame, best[3] * frame)


def _timed(words: Sequence[_Word], heard: Sequence[Mapping[str, Any]],
           paired: Sequence[int | None], into: Sequence[int | None],
           found: Mapping[int, tuple[float, float]], spoken: Sequence[Mapping[str, Any]]
           ) -> list[tuple[int, str, float, float]]:
    """Each word of ``said`` placed in an utterance, ``into``, with its
    times: a paired word's those of the word heard; a run of words with
    none spread evenly between the words of their utterance either side and
    within the speech they were found over, ``found``, where any was, or
    the utterance's own start or end where neither bounds it."""
    times: dict[int, tuple[float, float]] = {
        at: (heard[one]["started"], heard[one]["ended"])
        for at, one in enumerate(paired) if one is not None and into[at] is not None}
    at = 0
    while at < len(words):
        if into[at] is None or at in times:
            at += 1
            continue
        utterance, end = into[at], at
        while end < len(words) and into[end] == utterance and end not in times:
            end += 1
        run = range(at, end)
        spans = [found[one] for one in run if one in found]
        before = times.get(at - 1) if at and into[at - 1] == utterance else None
        after = times.get(end) if end < len(words) and into[end] == utterance else None
        lows = [before[1]] if before is not None else []
        highs = [after[0]] if after is not None else []
        if spans:
            lows.append(min(span[0] for span in spans))
            highs.append(max(span[1] for span in spans))
        low = max(lows, default=spoken[utterance]["started"])
        high = max(low, min(highs, default=spoken[utterance]["ended"]))
        step = (high - low) / len(run)
        for number, one in enumerate(run):
            times[one] = (low + number * step, low + (number + 1) * step)
        at = end
    return [(into[at], words[at].text.strip(), round(times[at][0], 3), round(times[at][1], 3))
            for at in range(len(words)) if into[at] is not None]
