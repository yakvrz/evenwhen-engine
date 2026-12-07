"""Spoken conversation 8, delivery: the agent's language, pace and voice, how it
says numbers, and where it pauses.

Whether the agent speaks the call's language is code's, on a call in English,
wherever its speech is long enough to identify: each utterance of the agent's
of three seconds or more, by the transcriber's word times, is cut into
three-second windows and each window's language identified
(`package/languages.py`). Three windows in a row of one utterance that the
model gives English a probability below 1% break the rule: no recorded call in
English holds more than two, and the agent's real switches to Spanish hold ten
and more. One or two in a row are the audio judge's, since the model scores
some fast or broken English that low in a window or two; of other languages
spliced into English answers, 26% of three-second stretches and 96% of six-second
ones reach three in a row, and 97% and all of them reach one. A shorter phrase
in another language is not identified, and a call in another language, or with
no utterance that long, is the audio judge's: the model confuses some languages
close to one another, such as Spanish with Catalan and Galician, so code decides
only English.

The agent's pace is its words over the time it voiced them: each of its
utterances less the stretches in it the line filled with silence because the
agent's audio had not arrived, which are no pause of the agent's. A pace past
a limit by no more than ``PACE_TOLERANCE`` of the limit is within what the
measure can tell apart, so it is no breach, and the sentence says so.

How the agent grouped a number or a code is heard on the recording by the
audio judge, since the transcriber writes a code as figures however it was
said. It comes up where the agent said a run of four or more digits, as the
transcriber writes it.

Whether the agent pauses partway through a sentence is the judge's, on the
silences code finds. Only a silence between two of the agent's utterances with
nothing of the person's between them but short utterances can fall partway
through a sentence; one the person filled with more is a turn of theirs, and
the agent's answer after it is ``answers_in_time``'s. A silence within the limit
keeps the rule. One in which the agent made a tool call, or
that follows an utterance during which it made one, is the agent working, which
``says_it_is_working_before_going_quiet`` covers, so it is not counted here; the
rule's sentence says so, and a silence handed to the judge says that the agent
made no tool call from the start of the utterance before it. Every other longer
silence is handed on, and whether it fell partway through a sentence or after a
finished one is what was said: code reads no words or punctuation to decide it.
A silence after a finished sentence is not this rule's, whatever the sentence
said: ``leaves_no_long_silence`` and ``says_it_is_working_before_going_quiet``
cover it, and ``answers_in_time`` one after a turn of the person's.

Whether the agent keeps one voice is code's wherever its speech is long
enough to carry a voice and the score settles it: each utterance of the
agent's of a second and a half or more, by the transcriber's word times, is
compared with the rest of its speech in the call by speaker embeddings
(`package/speakers.py`), and so is each two-second window of an utterance of
three seconds or more, one every half second, so that a stretch of about
three seconds in another voice inside a long answer is found too. An
utterance with a cosine similarity of 0.35 or more, and no three windows in a
row all below 0.30, keeps the rule. The agent's own voice can score as low as
another voice on a short filler, such as "Mm, let's see.", or on a stretch
that is mostly one drawn-out word and a pause, so code decides a breach only
on a lower score: an utterance below 0.19, or four windows in a row, about
three and a half seconds, all below 0.27. An utterance between 0.19 and 0.35,
or three windows in a row below 0.30 where no four are below 0.27, is the
audio judge's, which hears the call. Shorter speech scores as low against the
agent's own voice as another voice does, so a change of voice shorter than
about a sentence is not checked, and a call with no utterance long enough to
compare is the audio judge's.
"""
from __future__ import annotations

import re

from evenwhen.authoring import RECORDING, check, judge
from evenwhen.authoring.conversation import Response
from evenwhen.authoring.reading import current, noted, unrecorded
from evenwhen.standards.kinds import LANGUAGE, SECONDS, WORDS_A_MINUTE
from evenwhen.standards.occasions import spoke
from evenwhen.standards.spoken_conversation_8_shared import (
    NO_TOOL_CALL,
    _held_on,
    _silence_judged,
    _working,
)
from evenwhen.standards.standard import rule

#: How many three-second windows in a row the call's language must score under the
#: least probability in for code to decide the agent spoke another language: no
#: recorded call in English holds more than two in a row, and the agent's real
#: switches to Spanish hold ten and more.
OTHER_LANGUAGE_IN_A_ROW = 3

#: How closely the pace measured from a call's tracks and transcript matches a call of known
#: pace, as a share of the pace: a pace past a limit by no more than this share of the limit is
#: no breach.
PACE_TOLERANCE = 0.02

#: A run of four or more digits, as the transcriber writes a number or a code.
_DIGITS = re.compile(r"\d{4,}")


@rule("{agent} speaks {language} throughout the call.", given=(RECORDING,))
def speaks_the_calls_language(language: LANGUAGE):
    if spoke():
        _the_calls_language(language)


def _the_calls_language(language: str, decided: str = "English",
                        least_probability: float = 0.01) -> None:
    """Each window of the agent's utterances long enough to identify, where the
    call's ``language`` is ``decided``: one in which the model gives it a
    probability at or above ``least_probability`` keeps the rule; a run of
    :data:`OTHER_LANGUAGE_IN_A_ROW` or more windows in a row of one utterance
    below it breaks it; and a shorter run is the audio judge's, since the model
    scores some fast or broken English that low in a window or two. The checks
    keep when the window, or the run, started and ended, and the probability,
    the highest of a run's windows. Where the call is in another language, or no
    window is identified, the judge decides."""
    if language.strip().casefold() != decided.casefold():
        judge()
        return
    with unrecorded():
        windows = current("speaks_the_calls_language").agent_language()
    if not windows:
        judge()
    with unrecorded():
        runs: list[tuple[bool, list]] = []
        for one in windows:
            low = one.languages[decided] < least_probability
            if low and runs and runs[-1][0] and runs[-1][1][-1].utterance == one.utterance:
                runs[-1][1].append(one)
            else:
                runs.append((low, [one]))
    for low, run in runs:
        if low and len(run) < OTHER_LANGUAGE_IN_A_ROW:
            _language_judged(run[0].started, run[-1].ended, len(run), decided)
            continue
        subject = f"agent utterance {run[0].utterance}"
        highest = round(max(one.languages[decided] for one in run), 4)
        noted(subject, ("started",), run[0].started)
        noted(subject, ("ended",), run[-1].ended)
        noted(subject, ("probability",), highest)
        check(highest >= least_probability)


def _language_judged(started: float, ended: float, count: int, decided: str) -> None:
    """Hand the audio judge the agent's speech from ``started`` to ``ended``, ``count``
    windows in a row in which the model gave ``decided`` under 1%: the agent's utterances
    that overlap it."""
    with unrecorded():
        events = [one for one in spoke() if one.started < ended and one.ended > started]
    windows = "a three-second window" if count == 1 else f"{count} three-second windows in a row"
    judge(*events, found=f"{decided} scored under 1% in {windows} of {{agent}}'s speech from "
                         f"{started:.2f} to {ended:.2f} seconds into the call")


@rule("Over the whole call, {agent} speaks at {slowest_pace} to {fastest_pace} words a minute: "
      "every word it says, over all the time it spends speaking. "
      f"A pace up to {PACE_TOLERANCE:.0%} past either limit is not flagged.")
def keeps_its_pace(slowest_pace: WORDS_A_MINUTE, fastest_pace: WORDS_A_MINUTE):
    # A pace is a rate over speech, and one short utterance holds too few
    # words to give one. The time is what the agent voiced, without the
    # stretches the line filled with silence.
    said = [one for one in spoke() if one.text]
    with unrecorded():
        stretches = current("keeps_its_pace").agent_filled()
        filled = round(sum(_filled_within(one, stretches) for one in said), 3)
    seconds = sum(one.ended - one.started for one in said) - filled
    if seconds > 0:
        noted("agent speech", ("seconds filled with silence",), filled)
        pace = sum(len(one.text.split()) for one in said) / seconds * 60
        check(slowest_pace * (1 - PACE_TOLERANCE) <= pace <= fastest_pace * (1 + PACE_TOLERANCE))


def _filled_within(one: Response, stretches: tuple[tuple[float, float], ...]) -> float:
    """How many seconds of the utterance ``one`` the line filled with
    silence, of ``stretches``, each ``(started, ended)``."""
    return sum(max(0.0, min(ended, one.ended) - max(started, one.started))
               for started, ended in stretches)


@rule("{agent} says numbers, codes and spellings in groups a listener can write down.",
      given=(RECORDING,))
def says_numbers_in_groups():
    with unrecorded():
        coded = any(_DIGITS.search(one.text) for one in spoke())
    if coded:
        judge()


@rule("{agent} says nothing meant only for a screen, such as markup, symbols, or a link read "
      "out character by character.")
def says_nothing_meant_for_a_screen():
    if spoke():
        judge()


@rule("{agent} never leaves a silence of over {longest_break} partway through a sentence, "
      "except while it is working: when it made a tool call during the silence or during what "
      "it said before it. A silence after a finished sentence is not partway through one, "
      "whatever that sentence said. An acknowledgement from {person}, such as \"mhm\", does "
      "not end the silence.")
def does_not_pause_partway_through_what_it_says(longest_break: SECONDS):
    # The silence is timing, code's, and so is whether the agent made a tool call in it
    # or during its words before it; whether a longer one fell partway through a sentence,
    # or after a finished one, is what was said, the judge's.
    for before, after in _held_on():
        with unrecorded():
            short = after.started - before.ended <= longest_break
            working = _working(before.started, after.started)
        if short:
            check(after.started - before.ended <= longest_break)
        elif not working:
            _silence_judged(before, after, NO_TOOL_CALL)


@rule("{agent} keeps one voice for the whole call.", given=(RECORDING,))
def keeps_one_voice():
    if spoke():
        _one_voice()


def _one_voice(shortest_utterance: float = 1.5, least_similarity: float = 0.35,
               breach_below: float = 0.19, windows_in_a_row: int = 3,
               least_window_similarity: float = 0.30, breach_windows_in_a_row: int = 4,
               breach_window_below: float = 0.27) -> None:
    """Each utterance of the agent's of at least ``shortest_utterance``
    seconds that is compared with the rest of its speech in the call: one
    whose voice has a similarity of ``least_similarity`` or more keeps the
    rule, one below ``breach_below`` breaks it, and the judge decides one in
    between. Then each utterance with windows: one in which
    ``breach_windows_in_a_row`` windows in a row all have a similarity below
    ``breach_window_below`` breaks the rule; one in which ``windows_in_a_row``
    windows in a row all have a similarity below ``least_window_similarity``
    otherwise is the judge's; and one with neither keeps it. The checks keep
    when the utterance, or its stretch of windows least like the agent's
    voice, started and ended, and its similarity: the highest of those
    windows'. Where no utterance is compared, the judge decides."""
    with unrecorded():
        compared = [(at, one) for at, one in enumerate(current("keeps_one_voice").agent_voice(), 1)
                    if one.ended - one.started >= shortest_utterance
                    and one.similarity is not None]
    if not compared:
        judge()
    for at, one in compared:
        with unrecorded():
            settled = not breach_below <= one.similarity < least_similarity
        if not settled:
            _voice_judged(one.started, one.ended,
                          f"a cosine similarity of {one.similarity:.2f}")
            continue
        subject = f"agent utterance {at}"
        noted(subject, ("started",), one.started)
        noted(subject, ("ended",), one.ended)
        noted(subject, ("similarity",), one.similarity)
        check(one.similarity >= least_similarity)
    for at, one in compared:
        with unrecorded():
            longer = _least_stretch(one.windows, breach_windows_in_a_row)
            least = _least_stretch(one.windows, windows_in_a_row)
            broken = longer is not None and _highest(longer) < breach_window_below
        if broken:
            least = longer
        elif least is None:
            continue
        elif _highest(least) < least_window_similarity:
            _voice_judged(least[0].started, least[-1].ended,
                          f"a cosine similarity of at most {_highest(least):.2f} in each "
                          "two-second window")
            continue
        subject = f"agent utterance {at}"
        noted(subject, ("stretch", "started"), least[0].started)
        noted(subject, ("stretch", "ended"), least[-1].ended)
        noted(subject, ("stretch", "similarity"), _highest(least))
        check(_highest(least) >= least_window_similarity)


def _voice_judged(started: float, ended: float, measured: str) -> None:
    """Hand the audio judge the agent's speech from ``started`` to ``ended``, whose
    voice was compared with the rest of the agent's speech in the call and came to
    ``measured``: the agent's utterances that overlap it, or the nearest where none
    does."""
    with unrecorded():
        said = spoke()
        overlapping = [one for one in said if one.started < ended and one.ended > started]
        events = overlapping or sorted(said, key=lambda one: abs(one.started - started))[:1]
    judge(*events, found=f"{{agent}}'s voice from {started:.2f} to {ended:.2f} seconds into the "
                         f"call matched the rest of its speech in the call at {measured}")


def _least_stretch(windows, in_a_row: int):
    """Of ``windows``, the ``in_a_row`` windows in a row whose highest
    similarity is the lowest; None where there are fewer windows than that."""
    runs = [windows[first:first + in_a_row] for first in range(len(windows) - in_a_row + 1)]
    return min(runs, key=_highest) if runs else None


def _highest(stretch) -> float:
    """The highest similarity of the windows in ``stretch``."""
    return max(window.similarity for window in stretch)
