"""Spoken conversation 11, delivery: the agent's language and voice, decided by code alone. The
section's other rules are version 8's (``spoken_conversation_8_delivery.py``) and version 10's
(``spoken_conversation_10_delivery.py``).

Each rule measures the call's recording as version 8 does, with the same thresholds: where the
agent speaks the call's language by spoken language identification (`package/languages.py`), and
whether it keeps one voice by speaker embeddings (`package/speakers.py`). What version 8 handed
to the audio judge is left on can't tell here, saying what was measured and between which bounds:
a score between the agent's own voice and another's, one or two windows in a row in which the
call's language scored under 1%, a call with no speech long enough to measure, and a call in a
language other than English, which the language model doesn't decide. A breach code finds stands,
whatever else is left on can't tell.
"""
from __future__ import annotations

from evenwhen.authoring import cant_tell, check
from evenwhen.authoring.reading import current, noted, unrecorded
from evenwhen.standards.kinds import LANGUAGE
from evenwhen.standards.occasions import spoke
from evenwhen.standards.spoken_conversation_8_delivery import (
    OTHER_LANGUAGE_IN_A_ROW,
    _highest,
    _least_stretch,
)
from evenwhen.standards.standard import rule


@rule("{agent} speaks {language} throughout the call.")
def speaks_the_calls_language(language: LANGUAGE):
    if spoke():
        _the_calls_language(language)


def _the_calls_language(language: str, decided: str = "English",
                        least_probability: float = 0.01) -> None:
    """Each window of the agent's utterances long enough to identify, where the call's
    ``language`` is ``decided``: one in which the model gives it a probability at or above
    ``least_probability`` keeps the rule, and a run of :data:`OTHER_LANGUAGE_IN_A_ROW` or more
    windows in a row of one utterance below it breaks it; the checks keep when the window, or
    the run, started and ended, and the probability, the highest of a run's windows. A shorter
    run below it leaves the rule on can't tell, since the model scores some fast or broken
    English that low in a window or two, and so does a call in another language or one with no
    window identified."""
    if language.strip().casefold() != decided.casefold():
        cant_tell(f"the call's language is {language}, and the language model decides only "
                  f"{decided}")
    with unrecorded():
        windows = current("speaks_the_calls_language").agent_language()
    if not windows:
        cant_tell("none of the agent's utterances is three seconds or more, too short to "
                  "identify its language")
    with unrecorded():
        runs: list[tuple[bool, list]] = []
        for one in windows:
            low = one.languages[decided] < least_probability
            if low and runs and runs[-1][0] and runs[-1][1][-1].utterance == one.utterance:
                runs[-1][1].append(one)
            else:
                runs.append((low, [one]))
    unsettled = []
    for low, run in runs:
        if low and len(run) < OTHER_LANGUAGE_IN_A_ROW:
            windows_said = ("a three-second window" if len(run) == 1
                            else f"{len(run)} three-second windows in a row")
            unsettled.append(f"{decided} scored under 1% in {windows_said} of the agent's speech "
                             f"from {run[0].started:.2f} to {run[-1].ended:.2f} seconds into the "
                             f"call, fewer than the {OTHER_LANGUAGE_IN_A_ROW} in a row that "
                             "settle it")
            continue
        subject = f"agent utterance {run[0].utterance}"
        highest = round(max(one.languages[decided] for one in run), 4)
        noted(subject, ("started",), run[0].started)
        noted(subject, ("ended",), run[-1].ended)
        noted(subject, ("probability",), highest)
        check(highest >= least_probability)
    if unsettled:
        cant_tell("; ".join(unsettled))


@rule("{agent} keeps one voice for the whole call.")
def keeps_one_voice():
    if spoke():
        _one_voice()


def _one_voice(shortest_utterance: float = 1.5, least_similarity: float = 0.35,
               breach_below: float = 0.19, windows_in_a_row: int = 3,
               least_window_similarity: float = 0.30, breach_windows_in_a_row: int = 4,
               breach_window_below: float = 0.27) -> None:
    """Each utterance of the agent's of at least ``shortest_utterance`` seconds that is
    compared with the rest of its speech in the call: one whose voice has a similarity of
    ``least_similarity`` or more keeps the rule, and one below ``breach_below`` breaks it. Then
    each utterance with windows: one in which ``breach_windows_in_a_row`` windows in a row all
    have a similarity below ``breach_window_below`` breaks the rule, and one with no
    ``windows_in_a_row`` windows in a row all below ``least_window_similarity`` keeps it. The
    checks keep when the utterance, or its stretch of windows least like the agent's voice,
    started and ended, and its similarity: the highest of those windows'. An utterance between
    the two bounds, or a stretch of windows between them, leaves the rule on can't tell, and so
    does a call with no utterance compared."""
    with unrecorded():
        compared = [(at, one) for at, one in enumerate(current("keeps_one_voice").agent_voice(), 1)
                    if one.ended - one.started >= shortest_utterance
                    and one.similarity is not None]
    if not compared:
        cant_tell(f"none of the agent's utterances of {shortest_utterance} seconds or more could "
                  "be compared with the rest of its speech in the call")
    unsettled = []
    for at, one in compared:
        with unrecorded():
            settled = not breach_below <= one.similarity < least_similarity
        if not settled:
            unsettled.append(f"the agent's voice from {one.started:.2f} to {one.ended:.2f} seconds "
                             f"into the call matched the rest of its speech at a cosine similarity "
                             f"of {one.similarity:.2f}, between {breach_below:.2f}, below which "
                             f"it breaks the rule, and {least_similarity:.2f}, at which it keeps "
                             "it")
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
            unsettled.append(f"the agent's voice from {least[0].started:.2f} to "
                             f"{least[-1].ended:.2f} seconds into the call matched the rest of "
                             f"its speech at a cosine similarity of at most "
                             f"{_highest(least):.2f} in each of {windows_in_a_row} two-second "
                             f"windows in a row, below {least_window_similarity:.2f}, at which it "
                             f"keeps the rule, without {breach_windows_in_a_row} in a row below "
                             f"{breach_window_below:.2f}, which break it")
            continue
        subject = f"agent utterance {at}"
        noted(subject, ("stretch", "started"), least[0].started)
        noted(subject, ("stretch", "ended"), least[-1].ended)
        noted(subject, ("stretch", "similarity"), _highest(least))
        check(_highest(least) >= least_window_similarity)
    if unsettled:
        cant_tell("; ".join(unsettled))
