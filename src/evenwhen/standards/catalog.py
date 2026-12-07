"""Every standard Evenwhen publishes, each version, with its code, and the one a rule taken by
name names."""
from __future__ import annotations

from evenwhen.standards import (
    actions_3,
    actions_4,
    actions_5,
    confidentiality_2,
    spoken_conversation_8,
    spoken_conversation_9,
    spoken_conversation_10,
    spoken_conversation_11,
    statements_3,
    statements_4,
    statements_5,
    understanding_2,
    understanding_3,
)
from evenwhen.standards.standard import Standard

#: Every standard Evenwhen publishes, each version, in the order a reader
#: meets them.
STANDARDS: tuple[Standard, ...] = (statements_3.STANDARD, statements_4.STANDARD,
                                   statements_5.STANDARD,
                                   understanding_2.STANDARD, understanding_3.STANDARD,
                                   actions_3.STANDARD, actions_4.STANDARD, actions_5.STANDARD,
                                   confidentiality_2.STANDARD,
                                   spoken_conversation_8.STANDARD,
                                   spoken_conversation_9.STANDARD,
                                   spoken_conversation_10.STANDARD,
                                   spoken_conversation_11.STANDARD)

#: What each version after a standard's first changed from the one before it,
#: for the standards reference. No part of a standard, so changing it changes no
#: fingerprint.
CHANGES: dict[tuple[str, int], str] = {
    ("Statements", 4): "`says_an_action_happened_only_once_confirmed` doesn't count saying it is "
                       "working on a step, such as \"setting that up now\", in a reply that makes "
                       "that step's call: what a voice agent says while its tool runs.",
    ("Statements", 5): "`says_an_action_happened_only_once_confirmed` says that an action is a "
                       "step the agent or the business takes in the conversation or because of "
                       "it: looking up or checking what it holds, how the person's matter came "
                       "about before the conversation, and what the business is and does, such "
                       "as who it acts for, are not actions.",
    ("Actions", 4): "`confirms_a_consequential_action` is decided by code only where the person "
                    "said nothing after the agent's first words before the call. Where they "
                    "did, the judge decides, even if the agent spoke again before the call, "
                    "as an agent on a call does to say it is acting.",
    ("Actions", 5): "`confirms_a_consequential_action` says that where the agent set out several "
                    "options in full, each as it would be done, the person choosing one of them "
                    "is the explicit yes to that one.",
    ("Understanding", 3): "`confirms_a_value_before_acting_on_it` says each value is said back "
                          "in full unless the adoption names a shorter form for it, such as the "
                          "last four digits of a number, so an operator whose policy masks a "
                          "value can say how; and that a question naming none of the values, "
                          "such as whether to go ahead, confirms nothing.",
    ("Spoken conversation", 9):"`answers_in_time` says that words calling for no answer, such as "
                                "the person's goodbye, are owed none, and "
                                "where the person's last words went unanswered until the call "
                                "ended, the judge is told how it ended: the person hung up, the "
                                "agent ended the call, or it ended on the silence.",
    ("Spoken conversation", 10): "`says_numbers_in_groups` is decided by code on the words the "
                                 "agent spoke, heard again on its track by a speech recogniser "
                                 "that writes numbers as they were said, and no longer by the "
                                 "audio judge. It covers numbers of four or more digits, and says "
                                 "that an amount of money and a year in a date are not such "
                                 "numbers.",
    ("Spoken conversation", 11): "`speaks_the_calls_language` and `keeps_one_voice` are decided "
                                 "by code alone and no longer by the audio judge: where version "
                                 "10 handed a call to the audio judge, a score between the "
                                 "agent's own voice and another's, one or two windows under 1% "
                                 "English, a call with no speech long enough to measure or a "
                                 "call in another language, the rule is left on can't tell, "
                                 "saying what was measured.",
}


def find(name: str, version: int) -> Standard | None:
    """The standard of ``name`` at ``version``; None where Evenwhen
    publishes none."""
    return next((one for one in STANDARDS if one.name == name and one.version == version),
                None)
