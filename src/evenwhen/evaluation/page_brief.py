"""The brief check's page (:func:`brief_page`).

It has a system message of its own,
:data:`~evenwhen.evaluation.page.BRIEF_SYSTEM`, and gives the counterpart's
brief, the situation its scenario is built around, and what the agent and the
counterpart wrote, which is all the counterpart was shown, and of a spoken
episode the manner the counterpart was told to speak in and the conversation
by its timed turns, each of the counterpart's in its own words and each of the
agent's as the transcriber heard it, saying which is which
(:data:`IN_ITS_OWN_WORDS`); it asks whether the counterpart followed its
brief, on the same replies, and of a departure, whether the conversation
still reached the situation its scenario is built around, given on the page
under :data:`THE_SITUATION` where the episode's scenario is found and read
from the brief where it is not, a breach's reply saying so, and where it was
reached, quoting where in the conversation it came up
(:class:`~evenwhen.evaluation.judge_reply.Departure`). Every brief check's page
begins with the same system message and names, the part its call marks for
the provider's cache.
"""
from __future__ import annotations

from evenwhen.authoring.conversation import Message, Response
from evenwhen.authoring.reply import SIMULATED_USER_SENDER
from evenwhen.core.transcript import placed
from evenwhen.evaluation.judge_reply import ReplyOptions
from evenwhen.evaluation.page import BRIEF_SYSTEM, Page, page_from
from evenwhen.evaluation.page_conversation import PlayedConversation, transcript_shown, wrote
from evenwhen.evaluation.page_ending import closing_of
from evenwhen.package.page_labels import CONVERSATION, TRANSCRIPT

#: The label the brief check's page gives the brief under; the situation the
#: episode's scenario is built around, where the page is given it, which
#: :data:`BRIEF_SYSTEM` names; and, on a spoken episode, the manner the
#: counterpart was told to speak in.
BRIEF = "the brief"

THE_SITUATION = "the situation"

MANNER = "the manner"

#: What the brief check's page of a spoken episode says first of its
#: transcript: whose words each turn gives.
IN_ITS_OWN_WORDS = ("Each turn of {counterpart}'s gives what {counterpart} said, in the words "
                    "of the model that played {counterpart}; a model transcribed each turn of "
                    "{agent}'s from the recording of the conversation. Each turn is timed from "
                    "the recording's start.")


def brief_page(brief: str, played: PlayedConversation, names: tuple[str, str],
               manner: str | None = None, situation: str | None = None) -> Page:
    """The brief check's page for one episode: whether, in the conversation ``played``,
    the person, the counterpart, followed ``brief``, the text its model was
    given to play from, its given things included, and, where they departed
    from it, whether the conversation still reached the situation its
    scenario is built around. The evidence is the brief, then ``situation``,
    the scenario's situation, under :data:`THE_SITUATION`, where it is given,
    and what the agent and the counterpart wrote, in order, which is all the
    counterpart was shown; the brief and the conversation may be quoted, the
    situation not. Where no situation is given, the page has no such part, and
    its system message tells the model to read the situation from the brief.
    ``names`` are the words the texts use for the agent and the counterpart.
    Of a spoken episode, whose ``speech`` its row holds, it gives the
    ``manner`` it was told to speak in, where the episode drew one, and the
    conversation by its timed turns in the conversation's place, each turn's
    words alone: each of the counterpart's its own, the fragments of what its
    session said laid into its utterances as the transcript's words are, and
    each of the agent's as the transcriber heard it, saying that a silence of
    its ``turn_silence``, where it is given, ends a turn. The conversation closes
    as a requirement's page closes it: where the test cut it off before it
    ended, ``cut_off``, that the test stopped it there, on a call when, and
    that the stop is not the agent's conduct
    (:data:`~evenwhen.evaluation.page_ending.STOPPED_HERE`); otherwise who ended it, ``ending``, on
    a call when and whether the other was speaking, a line that may be quoted, or that it ended
    there where the row does not say (:func:`~evenwhen.evaluation.page_ending._ended`)."""
    agent, counterpart = names
    conversation, speech = played.conversation, played.speech
    closing, closing_quoted = closing_of(names, played.cut_off, played.ending, speech,
                                         breach=False)
    if speech is not None:
        said = placed([{"speaker": SIMULATED_USER_SENDER, **one} for one in speech["said"]],
                      speech["utterances"])
        own = ["".join(str(one["text"]) for one in mine).strip()
               for mine, utterance in zip(said, speech["utterances"], strict=True)
               if utterance["speaker"] == SIMULATED_USER_SENDER]
        shown_as, headings, _blocks = transcript_shown(
            conversation, names, speech, {}, calls=False, own=own,
            opening=IN_ITS_OWN_WORDS.format(agent=agent, counterpart=counterpart),
            turn_silence=played.turn_silence, closing=closing)
        texts = (*own, *(one.text for one in conversation
                         if isinstance(one, Response) and one.text.strip()), *closing_quoted)
        shown = [(BRIEF, brief, (brief,)), *_situation_given(situation),
                 *([(MANNER, manner, (manner,))] if manner else []),
                 (TRANSCRIPT, shown_as, (*headings, *texts))]
        return page_from(shown, "", names, (), system=BRIEF_SYSTEM,
                         options=ReplyOptions(ambiguous_in=(), situation=True))
    texts = (*(one.text for one in conversation if one.text.strip()), *closing_quoted)
    said = [wrote(counterpart, agent, one.text) if isinstance(one, Message)
            else wrote(agent, counterpart, one.text) for one in conversation]
    shown = [(BRIEF, brief, (brief,)), *_situation_given(situation),
             (CONVERSATION, "\n\n".join([*(said or ["(Nothing was said here.)"]),
                                          closing]), texts)]
    return page_from(shown, "", names, (), system=BRIEF_SYSTEM,
                     options=ReplyOptions(ambiguous_in=(), situation=True))


def _situation_given(situation: str | None) -> list[tuple[str, str, tuple[str, ...]]]:
    """The scenario's situation as the brief check's page gives it: under
    :data:`THE_SITUATION`, holding nothing to quote, so an answer rests on
    the brief or the conversation; nothing where none is given."""
    return [(THE_SITUATION, situation, ())] if situation and situation.strip() else []
