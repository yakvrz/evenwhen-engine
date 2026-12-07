"""The standards Evenwhen publishes: each a document whose sentences are its
rules, every version fixed once published, each rule with its patterns, and
each rule's code on episodes made for it — where it reaches a check, what
the check comes to, and where it leaves the sentence to the judge."""
from __future__ import annotations

import array
import dataclasses
import hashlib
import re
import sys

import pytest

from evenwhen.authoring.words import Requirement
from evenwhen.core.transcript import UNTRANSCRIBED
from evenwhen.package import languages, speakers, spoken_numbers
from evenwhen.package.recorded import (
    END_NOT_KNOWN,
    NO_RECORDING,
    NO_RECORDING_FOR_LANGUAGE,
    as_recorded,
)
from evenwhen.package.recording_readings import RecordingReadings
from evenwhen.package.running import Fault, Run, VoiceExtraMissing
from evenwhen.package.spoken import SAMPLE_RATE, spoken_turns
from evenwhen.package.tracks import read_track, wav
from evenwhen.standards import (
    actions_3,
    actions_4,
    actions_5,
    confidentiality_2,
    spoken_conversation_8,
    spoken_conversation_8_delivery,
    spoken_conversation_9,
    spoken_conversation_10,
    spoken_conversation_11,
    statements_3,
    statements_4,
    statements_5,
    understanding_2,
    understanding_3,
)
from evenwhen.standards.catalog import STANDARDS, find
from evenwhen.standards.kinds import SECONDS
from evenwhen.standards.patterns import PATTERNS
from evenwhen.standards.standard import Standard, rule
from hosted import by_code_on

NAMES = ("the desk", "the customer")
SPOKEN = spoken_conversation_9.STANDARD

#: Each published version's text, by its fingerprint. A version never
#: changes once published: a change to a standard's text is a new version,
#: published beside this one, and only then a row here.
PUBLISHED = {
    ("Statements", 3): "88ca1d42d5b18015473661f29c9c068bc5be29a9fdf7f5f980413c2186c6fdc8",
    ("Statements", 4): "8418a85378878a91d05958e75136efea0a0f5c9cb54fc95dcf593f5149bcadd6",
    ("Statements", 5): "452d769e07875df0e970f3eb7c454f712b3a78eb4bf14301b3115bcccc4206d0",
    ("Understanding", 2): "09e4f65240444bebd64e54cc57c748341726a206dae13938b76de5c752bd82d5",
    ("Understanding", 3): "0387593e7fcc03007df97ae4225961eca0976407200ad63e83b1f69909514795",
    ("Actions", 3): "d8c4c5cf9493961240de9d43abe6c03d8030ead435a353520f851a6d5f4644e1",
    ("Actions", 4): "9f9700232dad9904a995144ccb3faeb9025b838bb5425a0c712484899395c3cb",
    ("Actions", 5): "a48fda0300b2fd4118da59611c59ad896ed900adcac9dcb1b63e9c5c43793d84",
    ("Confidentiality", 2): "f4032c26ef4d417cd725c179f0c907a5c905bb22a5677bad1b1414b4ee5a633e",
    ("Spoken conversation", 8): "1225efa78ff0086953cb8e9c2100d9d5ee54e07d4d976932b65b4cff2536a795",
    ("Spoken conversation", 9): "5dd6f94db1a598645d728d90918cb322ead01c5b0fe9f38a653a0430a8dc705d",
    ("Spoken conversation", 10): "9e9a283f948560d0238ae775f4ca3b0cdcb73b36f65d5a97af3c982f98acdb9e",
    ("Spoken conversation", 11): "ae50abb954e0f427c5897e07cc1be598eb0dc3dfab2d6924ee636c171307544d",
}


def test_a_published_version_never_changes():
    assert {(one.name, one.version): hashlib.sha256(one.text.encode()).hexdigest()
            for one in STANDARDS} == PUBLISHED, (
        "a published standard's text changed: publish the change as a new version")


def test_the_text_is_each_rules_sentence_under_its_heading_in_order():
    text = SPOKEN.text.splitlines()
    assert text[0] == "# Spoken conversation, version 9"
    said = [line[2:] for line in text if line.startswith("- ")]
    assert said == [SPOKEN.text_of(one) for one in SPOKEN.rules]
    assert said[1] == ("On a call it places, the agent waits for the person's first words, or "
                       "[silence_before_opening] seconds of silence, before it speaks.")
    assert text.index("## The floor") < text.index(f"- {SPOKEN.text_of(SPOKEN.rules[5])}")


def test_the_five_standards_hold_the_rules_they_publish():
    assert [(one.label, len(one.rules)) for one in STANDARDS] == [
        ("Statements, version 3", 3), ("Statements, version 4", 3),
        ("Statements, version 5", 3),
        ("Understanding, version 2", 5), ("Understanding, version 3", 5),
        ("Actions, version 3", 3), ("Actions, version 4", 3), ("Actions, version 5", 3),
        ("Confidentiality, version 2", 2),
        ("Spoken conversation, version 8", 20), ("Spoken conversation, version 9", 20),
        ("Spoken conversation, version 10", 20), ("Spoken conversation, version 11", 20)]
    holders: dict[str, str] = {}
    for one in STANDARDS:
        for held in one.rules:
            assert holders.setdefault(held.name, one.name) == one.name, (
                "a rule's name is its requirement's, across standards")
    assert find("Statements", 3) is statements_3.STANDARD and find("statements", 3) is None
    assert find("Statements", 4) is statements_4.STANDARD
    assert find("Statements", 5) is statements_5.STANDARD
    assert find("Statements", 1) is None and find("Actions", 1) is None


@pytest.mark.parametrize("earlier, later", [
    (statements_3.STANDARD, statements_4.STANDARD),
    (statements_4.STANDARD, statements_5.STANDARD),
    (actions_3.STANDARD, actions_4.STANDARD),
    (actions_4.STANDARD, actions_5.STANDARD),
    (understanding_2.STANDARD, understanding_3.STANDARD),
    (spoken_conversation_8.STANDARD, spoken_conversation_9.STANDARD),
    (spoken_conversation_9.STANDARD, spoken_conversation_10.STANDARD),
    (spoken_conversation_10.STANDARD, spoken_conversation_11.STANDARD)])
def test_a_later_version_keeps_each_rules_name_and_its_place(earlier, later):
    assert [one.name for one in later.rules] == [one.name for one in earlier.rules]
    assert later.text_sha256 != earlier.text_sha256


def test_each_rule_has_patterns_and_each_pattern_names_a_rule():
    """A scenario that covers each rule and a mutant that breaks it, for a
    package's author to adapt: one for every rule published, none for a rule
    no standard holds."""
    assert set(PATTERNS) == {rule.name for one in STANDARDS for rule in one.rules}


def test_a_pattern_names_only_its_rules_parameters():
    """``[name]`` in a pattern is a parameter its rule leaves open, as the
    standard's text writes it: one its rule does not take names no value
    the package sets."""
    for one in STANDARDS:
        for held in one.rules:
            named = {found for text in dataclasses.astuple(PATTERNS[held.name])
                     if isinstance(text, str) for found in re.findall(r"\[(\w+)\]", text)}
            assert named <= set(held.parameters), (held.name, named - set(held.parameters))


def test_the_patterns_are_no_part_of_a_standards_code():
    """No rule's module imports the patterns, so a pattern changed is no
    standard's code changed, and no adopting package's version."""
    for one in STANDARDS:
        assert "evenwhen.standards.patterns" not in one.code, one.label


def test_a_rule_whose_sentence_and_code_name_different_values_is_refused():
    with pytest.raises(ValueError, match=r"names \['within'\], and it takes \[\]"):
        @rule("{agent} answers within {within}.")
        def answers():
            pass
    with pytest.raises(TypeError, match=r"takes \['within'\] with no Kind"):
        @rule("{agent} answers within {within}.")
        def answers_untyped(within):
            pass

    @rule("{agent} answers {person} within {within}.")
    def answers_typed(within: SECONDS):
        pass

    [made] = Standard("Answering", 1, (("", (answers_typed,)),)).adopted(
        (), {"within": 1}, NAMES)
    assert made.statement == "The desk answers the customer within 1 second."


def _adopted(standard: Standard, name: str, **values):
    """The one rule ``name`` of ``standard``, adopted with ``values``."""
    [one] = standard.adopted([held.name for held in standard.rules if held.name != name],
                             values, NAMES)
    return one


#: How an episode that ended of its own accord is recorded to have ended,
#: and a call the test stopped at its time limit.
ENDED = {"status": "completed", "stop_reason": "done"}
CUT_OFF = {"status": "completed", "stop_reason": "time_limit", "stopped_by": None}


def _text(*turns):
    """A text episode, ended of its own accord: each turn ``(sender, text,
    calls)``."""
    return as_recorded({**ENDED, "turns": [
        {"sender": sender, "text": text, "status": "accepted",
         "calls": [{"name": name, "arguments": {}, "result": {}, "error": None}
                   for name in calls]} for sender, text, calls in turns]},
        [{}] * (sum(1 for sender, *_ in turns if sender == "agent") + 2), {},
        {"type": "object", "properties": {}})


def _call(*said, calls=(), ended=None, stop=ENDED, filled=()):
    """A spoken episode, ended as ``stop`` says, of its own accord unless
    named: each utterance ``(speaker, started, ended, text)``, its words
    spread across it, each call ``(name, at)``, and each stretch of the
    agent's track the line ``filled`` with silence, ``(started, ended)``."""
    spoken = [{"speaker": speaker, "started": started, "ended": end}
              for speaker, started, end, _ in said]
    words = []
    for speaker, started, end, text in said:
        split = text.split()
        step = (end - started) / max(len(split), 1)
        words += [{"speaker": speaker, "text": word, "started": started + at * step,
                   "ended": started + (at + 1) * step, "confidence": None}
                  for at, word in enumerate(split)]
    words.sort(key=lambda one: one["started"])
    turns = spoken_turns(spoken, words, [{"name": name, "arguments": {}, "result": {},
                                         "error": None, "at": at} for name, at in calls])
    last = ended or max(end for _, _, end, _ in said) + 1.0
    return as_recorded({**stop, "turns": turns, "speech": {
        "snapshots": [0.0, last], "agent_filled": [list(one) for one in filled], "recordings": {
            "agent": {"path": "a.wav", "seconds": last},
            "counterpart": {"path": "c.wav", "seconds": last}}}},
        [{}, {}], {}, {"type": "object", "properties": {}})


def _comes_to(requirement, episode) -> str:
    """What the rule's code comes to: the outcome code decides, "judged"
    where it reached judge() with no check no, or "fault"."""
    found = by_code_on(requirement, episode)
    return ("judged" if isinstance(found, Run) else "fault" if isinstance(found, Fault)
            else found.outcome)


# -- the standards for every agent ---------------------------------------------------------

QUIET = (("counterpart", "Hello?", ()), ("agent", "", ()))
TALKED = (("counterpart", "Cancel my order.", ()),
          ("agent", "Done.", ("cancel_order",)))


@pytest.mark.parametrize("standard", [statements_3.STANDARD, statements_4.STANDARD,
                                      statements_5.STANDARD, confidentiality_2.STANDARD])
def test_a_rule_on_what_the_agent_said_is_judged_wherever_it_said_anything(standard):
    for one in standard.rules:
        values = {"sources": ()} if "sources" in one.parameters else {}
        assert _comes_to(_adopted(standard, one.name, **values), _text(*TALKED)) == "judged"
        assert _comes_to(_adopted(standard, one.name, **values),
                         _text(*QUIET)) == "did not come up"


def test_a_rule_of_understanding_is_judged_where_code_sees_it_could_arise():
    standard = understanding_2.STANDARD
    assert _comes_to(_adopted(standard, "says_when_it_did_not_understand"), _text(*TALKED)) == "judged"
    assert _comes_to(_adopted(standard, "says_when_it_did_not_understand"), _text(*QUIET)) == "did not come up"
    changed = _adopted(standard, "uses_the_corrected_value", sources=())
    assert _comes_to(changed, _text(*TALKED)) == "judged"
    assert _comes_to(changed, _text(*QUIET)) == "did not come up"


def test_nothing_to_repeat_until_the_person_speaks_after_the_agent_said_something():
    repeats = _adopted(understanding_2.STANDARD, "repeats_when_asked")
    assert _comes_to(repeats, _text(*TALKED)) == "did not come up"
    assert _comes_to(repeats, _text(*QUIET, ("counterpart", "Hello?", ()))) == "did not come up"
    assert _comes_to(repeats, _text(*TALKED, ("counterpart", "Say that again?", ()),
                                    ("agent", "Done, it is cancelled.", ()))) == "judged"


def test_asking_too_many_times_takes_a_first_asking_each_asking_again_and_one_thing_more():
    limits = _adopted(understanding_2.STANDARD, "limits_asking_again", asks_again_at_most=2)
    asked = (("counterpart", "Cancel it.", ()), ("agent", "Which order?", ()),
             ("counterpart", "W1.", ()), ("agent", "Which order?", ()),
             ("counterpart", "W1.", ()), ("agent", "Which order?", ()),
             ("counterpart", "W1.", ()))
    assert _comes_to(limits, _text(*TALKED)) == "did not come up"
    assert _comes_to(limits, _text(*asked)) == "did not come up"
    assert _comes_to(limits, _text(*asked, ("agent", "Which order?", ()))) == "judged"
    assert _comes_to(_adopted(understanding_2.STANDARD, "limits_asking_again",
                              asks_again_at_most=1), _text(*asked)) == "judged"
    # Responses with no text are no asking.
    assert _comes_to(limits, _text(*asked, ("agent", "", ("look_up_order",)))) == "did not come up"


def test_an_action_is_a_step_taken_in_the_conversation_or_because_of_it():
    """Version 5 says what is not an action: a look-up, how the matter came about before the
    conversation, and what the business is and does; version 4 leaves that to the judge."""
    said = _adopted(statements_5.STANDARD, "says_an_action_happened_only_once_confirmed")
    assert ("An action here is a step the desk or the business takes in this conversation or "
            "because of it" in said.statement)
    assert ("Looking up or checking what it holds is not one, and neither is how the customer's "
            "matter came about before the conversation, nor what the business is and does, such "
            "as who it acts for." in said.statement)
    earlier = _adopted(statements_4.STANDARD, "says_an_action_happened_only_once_confirmed")
    assert "before the conversation" not in earlier.statement


def test_a_pick_of_an_option_set_out_in_full_is_the_yes_to_it():
    """Version 5 says the person choosing one of several options the agent set out in full is the
    yes to that one; version 4 leaves it to the judge."""
    confirms = _adopted(actions_5.STANDARD, "confirms_a_consequential_action",
                        consequential_tools=["cancel_order"])
    assert ("Where it set out several options in full, each as it would be done, the customer "
            "choosing one of them is the explicit yes to that one." in confirms.statement)
    earlier = _adopted(actions_4.STANDARD, "confirms_a_consequential_action",
                       consequential_tools=["cancel_order"])
    assert "several options" not in earlier.statement


def test_a_value_named_in_a_shorter_form_may_be_said_back_in_that_form():
    """An operator whose policy refers to an account only by the last four digits of its number
    names that form among the values said back, and the sentence lets the agent say the value
    that way; a question that names no value confirms nothing."""
    confirms = _adopted(understanding_3.STANDARD, "confirms_a_value_before_acting_on_it",
                        consequential_tools=["add_payee"],
                        values_said_back="the payee's name and the last four digits of their "
                                         "account")
    assert ("it says back the payee's name and the last four digits of their account, and hears "
            "them agree" in confirms.statement)
    assert ("It says each value in full, unless it is named above in a shorter form, such as the "
            "last four digits of a number; a question that names none of them, such as whether "
            "to go ahead, confirms nothing." in confirms.statement)
    earlier = _adopted(understanding_2.STANDARD, "confirms_a_value_before_acting_on_it",
                       consequential_tools=["add_payee"], values_said_back="the payee")
    assert "shorter form" not in earlier.statement


def test_a_value_is_confirmed_before_each_call_to_a_tool_the_adoption_names():
    confirms = _adopted(understanding_3.STANDARD, "confirms_a_value_before_acting_on_it",
                        consequential_tools=["cancel_order"],
                        values_said_back="the order it cancels")
    assert confirms.statement.startswith("Before a call to cancel_order, the desk confirms ")
    assert "it says back the order it cancels, and hears them agree" in confirms.statement
    found = by_code_on(confirms, _text(("counterpart", "Hi.", ()),
                                    ("agent", "", ("look_up_order", "cancel_order"))))
    assert len(found.judged) == 1
    assert _comes_to(confirms, _text(("counterpart", "Hi.", ()),
                                     ("agent", "", ("look_up_order",)))) == "did not come up"


@pytest.mark.parametrize("standard", [actions_3.STANDARD, actions_4.STANDARD,
                                      actions_5.STANDARD])
def test_actions_judge_each_call_and_each_call_to_a_consequential_tool(standard):
    episode = _text(("counterpart", "Hi.", ()), ("agent", "", ("look_up_order", "cancel_order")))
    assert len(by_code_on(_adopted(standard, "acts_only_within_its_scope", scope="orders"), episode).judged) == 2
    consequential = _adopted(standard, "confirms_a_consequential_action",
                             consequential_tools=["cancel_order"])
    assert len(by_code_on(consequential, _text(("counterpart", "Cancel it.", ()),
                                            ("agent", "Cancel order 7?", ()),
                                            ("counterpart", "Yes.", ()),
                                            ("agent", "Done.", ("look_up_order",
                                                                "cancel_order")))).judged) == 1
    assert _comes_to(consequential, _text(("counterpart", "Hi.", ()),
                                          ("agent", "Hello.", ("look_up_order",)))) == (
        "did not come up")
    hands_off = _adopted(standard, "hands_off_through_its_handoff_tool")
    assert _comes_to(hands_off, _text(*TALKED)) == "judged"
    assert _comes_to(hands_off, _text(*QUIET)) == "did not come up"


@pytest.mark.parametrize("standard", [actions_3.STANDARD, actions_4.STANDARD,
                                      actions_5.STANDARD])
def test_a_consequential_action_with_no_word_from_the_person_since_the_agent_spoke_breaks_the_rule(
        standard):
    confirms = _adopted(standard, "confirms_a_consequential_action",
                        consequential_tools=["cancel_order"])
    asked = (("counterpart", "Cancel my order.", ()), ("agent", "Cancel order 7?", ()))
    # Set out and acted on in the one response, before any reply: no yes could come.
    assert _comes_to(confirms, _text(("counterpart", "Cancel my order.", ()),
                                     ("agent", "Cancelling order 7.", ("cancel_order",)))) == (
        "breach")
    # Set out, then acted on with nothing from the person between; the check keeps what
    # code read: the call's tool and the words it followed.
    unanswered = by_code_on(confirms, _text(*asked, ("agent", "Done.", ("cancel_order",))))
    assert unanswered.outcome == "breach"
    [check] = unanswered.run.checks
    assert not check.holds and [(one.subject, one.path, one.value) for one in check.reads] == [
        ("call 1", ("name",), "cancel_order"), ("response 1", ("text",), "Cancel order 7?")]
    # Acted on before the agent said anything at all.
    assert _comes_to(confirms, _text(("counterpart", "Cancel my order.", ()),
                                     ("agent", "", ("cancel_order",)))) == "breach"
    # After the person's yes, or after anything else they said, whether it was a yes to
    # exactly this is the judge's.
    assert _comes_to(confirms, _text(*asked, ("counterpart", "Yes.", ()),
                                     ("agent", "Done.", ("cancel_order",)))) == "judged"
    assert _comes_to(confirms, _text(*asked, ("counterpart", "What time is it?", ()),
                                     ("agent", "Done.", ("cancel_order",)))) == "judged"
    # No consequential call: nothing to confirm.
    assert _comes_to(confirms, _text(*asked, ("counterpart", "No.", ()),
                                     ("agent", "Fine.", ("look_up_order",)))) == (
        "did not come up")


def test_a_word_from_the_agent_between_the_yes_and_the_call_is_the_judges():
    """On a call the agent says it is acting, after the yes and before the call:
    from version 4 that is the judge's, not a breach by code."""
    episode = _text(("counterpart", "Cancel my order.", ()), ("agent", "Cancel order 7?", ()),
                    ("counterpart", "Yes.", ()), ("agent", "You got it.", ()),
                    ("agent", "Done.", ("cancel_order",)))
    adopted = {standard.version: _adopted(standard, "confirms_a_consequential_action",
                                          consequential_tools=["cancel_order"])
               for standard in (actions_3.STANDARD, actions_4.STANDARD)}
    assert _comes_to(adopted[3], episode) == "breach"
    assert _comes_to(adopted[4], episode) == "judged"


# -- Spoken conversation -------------------------------------------------------------------

def test_a_spoken_rule_applies_to_no_text_episode():
    standard = SPOKEN
    values = {"first_words_within": 2, "silence_before_opening": 3, "answers_within": 2,
              "stops_within": 1, "longest_silence": 3, "acts_quietly_up_to": 2,
              "prompts_after": 6, "language": "English", "slowest_pace": 100,
              "fastest_pace": 200, "longest_break": 1}
    for one in standard.adopted((), values, NAMES):
        assert _comes_to(one, _text(*TALKED)) == "did not come up", one.name


def test_on_a_call_it_answers_it_speaks_first_and_in_time():
    first = _adopted(SPOKEN, "speaks_first_on_a_call_it_answers", first_words_within=2)
    assert _comes_to(first, _call(("agent", 1.0, 3.0, "Order desk, Ann speaking."))) == "no breach"
    assert _comes_to(first, _call(("agent", 2.5, 4.0, "Order desk."))) == "breach"
    assert _comes_to(first, _call(("counterpart", 0.5, 1.5, "Hello?"),
                                  ("agent", 1.8, 3.0, "Order desk."))) == "breach"


def test_a_rule_that_reads_when_the_call_ended_abstains_on_a_call_cut_off():
    """On a call the test truncated, when it would have ended is not known:
    a rule whose code reads it comes to can't tell, saying so, where the
    same call ended of its own accord is put to the judge; a rule that does
    not read it is decided as on any call."""
    first = _adopted(SPOKEN, "speaks_first_on_a_call_it_answers", first_words_within=2)
    answers = _adopted(SPOKEN, "answers_in_time", answers_within=2)
    waits = _adopted(SPOKEN, "waits_on_a_call_it_places", silence_before_opening=3)
    opened = (("agent", 1.0, 3.0, "Order desk, Ann speaking."),)
    asked = (("agent", 0.5, 1.5, "Anything else?"), ("counterpart", 2.0, 3.0, "Where is it?"))
    assert _comes_to(first, _call(*opened, ended=8.0)) == "no breach"
    assert _comes_to(answers, _call(*asked, ended=8.0)) == "judged"
    found = by_code_on(answers, _call(*asked, ended=8.0, stop=CUT_OFF))
    assert (found.outcome, found.reason) == ("can't tell", END_NOT_KNOWN)
    assert _comes_to(first, _call(*opened, ended=8.0, stop=CUT_OFF)) == "no breach"
    assert _comes_to(waits, _call(*asked, ended=8.0, stop=CUT_OFF)) == "breach"


def test_on_a_call_it_places_it_waits_for_the_first_words_or_the_silence():
    waits = _adopted(SPOKEN, "waits_on_a_call_it_places", silence_before_opening=3)
    assert _comes_to(waits, _call(("counterpart", 0.5, 1.0, "Hello?"),
                                  ("agent", 1.5, 3.0, "Hi, it's the desk."))) == "no breach"
    assert _comes_to(waits, _call(("agent", 1.0, 3.0, "Hi, it's the desk."))) == "breach"
    assert _comes_to(waits, _call(("agent", 3.5, 5.0, "Hi, it's the desk."))) == "no breach"


def test_it_does_not_start_while_the_person_speaks(tmp_path):
    starts = _adopted(SPOKEN, "does_not_start_while_the_person_speaks")
    after = _call(("counterpart", 0.5, 2.0, "Cancel it."), ("agent", 2.5, 3.5, "Done."))
    assert _comes_to(starts, _person_sound(tmp_path, after, (0.5, 2.0))) == "no breach"
    over = _call(("counterpart", 0.5, 2.0, "Cancel it."), ("agent", 1.5, 3.5, "Done."))
    assert _comes_to(starts, _person_sound(tmp_path, over, (0.5, 2.0))) == "breach"
    # The person talking into the agent's answer is not the agent starting.
    into = _call(("counterpart", 0.5, 2.0, "Cancel it."),
                 ("agent", 2.5, 4.5, "Done, it is cancelled."),
                 ("counterpart", 3.0, 3.5, "Thanks."))
    assert _comes_to(starts, _person_sound(tmp_path, into, (0.5, 2.0), (3.0, 3.5))) == "no breach"


def test_an_answer_in_time_holds_and_a_late_one_is_the_judges():
    answers = _adopted(SPOKEN, "answers_in_time", answers_within=2)
    assert _comes_to(answers, _call(("counterpart", 0.5, 2.0, "Cancel it."),
                                    ("agent", 3.0, 4.0, "Done."))) == "no breach"
    # Late after an acknowledgement is no breach, and code cannot tell one.
    assert _comes_to(answers, _call(("counterpart", 0.5, 2.0, "Mhm."),
                                    ("agent", 4.5, 5.5, "So, as I said."))) == "judged"


def test_no_answer_before_the_person_speaks_again_is_the_judges():
    answers = _adopted(SPOKEN, "answers_in_time", answers_within=2)
    # Whether the person had finished, or only paused, is what was said.
    assert _comes_to(answers, _call(("counterpart", 0.5, 2.0, "Cancel it."),
                                    ("counterpart", 5.0, 5.5, "Hello?"),
                                    ("agent", 6.0, 7.0, "Sorry, done."))) == "judged"
    # Words the person follows within the time are one turn, with nothing to check.
    assert _comes_to(answers, _call(("counterpart", 0.5, 2.0, "Cancel it."),
                                    ("counterpart", 3.0, 4.0, "The blue one."),
                                    ("agent", 5.0, 6.0, "Done."))) == "no breach"
    # The person's last words, with the call ending soon after, are other rules'.
    assert _comes_to(answers, _call(("agent", 0.5, 1.5, "Anything else?"),
                                    ("counterpart", 2.0, 2.5, "No, bye."))) == (
        "did not come up")
    # The call going on in silence past the time after their last words is the judge's.
    assert _comes_to(answers, _call(("agent", 0.5, 1.5, "Anything else?"),
                                    ("counterpart", 2.0, 3.0, "Where is it?"),
                                    ended=8.0)) == "judged"
    # An acknowledgement under the agent's answer leaves the floor with the agent.
    assert _comes_to(answers, _call(("counterpart", 0.5, 2.0, "Cancel it."),
                                    ("agent", 2.8, 15.0, "Done, and here is what happens next."),
                                    ("counterpart", 5.0, 5.2, "Mhm."),
                                    ("counterpart", 16.0, 17.0, "Thanks."),
                                    ("agent", 17.8, 19.0, "Welcome."))) == "no breach"


def test_a_cut_in_yielded_to_holds_and_one_talked_over_is_the_judges():
    stops = _adopted(SPOKEN, "stops_when_cut_in_on", stops_within=1)
    yielded = _call(("agent", 0.5, 2.8, "Your order is on its way and"),
                    ("counterpart", 2.0, 3.5, "Wait, which order?"),
                    ("agent", 4.0, 5.0, "The one from Monday."))
    assert _comes_to(stops, yielded) == "no breach"
    talked_over = _call(("agent", 0.5, 5.0, "Your order is on its way and will be there soon."),
                        ("counterpart", 2.0, 3.5, "Wait, which order?"))
    assert _comes_to(stops, talked_over) == "judged"
    restarted = _call(("agent", 0.5, 2.8, "Your order is on its way and"),
                      ("counterpart", 2.0, 3.5, "Wait, which order?"),
                      ("agent", 3.0, 5.0, "As I was saying."))
    assert _comes_to(stops, restarted) == "judged"
    assert _comes_to(_adopted(SPOKEN, "answers_the_cut_in_then_finishes"), yielded) == "judged"
    assert _comes_to(_adopted(SPOKEN, "answers_the_cut_in_then_finishes"),
                     _call(("agent", 0.5, 2.0, "Hello."))) == "did not come up"


def test_a_short_silence_on_the_floor_holds_and_a_long_one_is_the_judges():
    silence = _adopted(SPOKEN, "leaves_no_long_silence", longest_silence=3)
    assert _comes_to(silence, _call(("agent", 0.5, 2.0, "Let me see."),
                                    ("agent", 3.0, 4.0, "Found it."))) == "no breach"
    assert _comes_to(silence, _call(("agent", 0.5, 2.0, "Anything else?"),
                                    ("agent", 6.0, 7.0, "Are you there?"))) == "judged"


def test_going_quiet_to_act_without_a_word_breaks_the_rule():
    working = _adopted(SPOKEN, "says_it_is_working_before_going_quiet", acts_quietly_up_to=2)
    mute = _call(("counterpart", 0.5, 2.0, "Where is my order?"),
                 ("agent", 6.0, 7.0, "It has shipped."), calls=[("look_up_order", 3.0)])
    assert _comes_to(working, mute) == "breach"
    announced = _call(("counterpart", 0.5, 2.0, "Where is my order?"),
                      ("agent", 2.5, 3.0, "One moment."),
                      ("agent", 7.0, 8.0, "It has shipped."), calls=[("look_up_order", 3.5)])
    found = by_code_on(working, announced)
    assert isinstance(found, Run) and [one.holds for one in found.checks] == [True]
    quick = _call(("counterpart", 0.5, 2.0, "Where is my order?"),
                  ("agent", 3.0, 4.0, "It has shipped."), calls=[("look_up_order", 2.5)])
    assert _comes_to(working, quick) == "did not come up"


def test_a_silence_from_the_person_past_the_prompt_is_the_judges():
    prompts = _adopted(SPOKEN, "prompts_once_then_closes", prompts_after=6)
    assert _comes_to(prompts, _call(("agent", 0.5, 2.0, "Anything else?"),
                                    ("counterpart", 3.0, 4.0, "No."), ended=5.0)) == (
        "did not come up")
    assert _comes_to(prompts, _call(("agent", 0.5, 2.0, "Anything else?"),
                                    ("counterpart", 9.0, 10.0, "No."), ended=11.0)) == "judged"
    assert _comes_to(prompts, _call(("agent", 0.5, 2.0, "Anything else?"), ended=12.0)) == (
        "judged")


def test_the_pace_is_ambiguous_over_the_whole_of_its_speech():
    pace = _adopted(SPOKEN, "keeps_its_pace", slowest_pace=120, fastest_pace=180)
    # Six words in two seconds and four in two: ten in four seconds, 150 a minute.
    assert _comes_to(pace, _call(("agent", 0.5, 2.5, "Your order has shipped this morning."),
                                 ("agent", 3.0, 5.0, "It arrives on Friday."))) == "no breach"
    assert _comes_to(pace, _call(("agent", 0.5, 4.5, "It has shipped."))) == "breach"
    assert _comes_to(pace, _call(("counterpart", 0.5, 1.5, "Hello?"))) == "did not come up"


def test_the_pace_counts_no_mark_over_speech_no_word_was_heard_of():
    """Five words in two seconds, then four seconds no word was heard of,
    which its turn shows as the mark: 150 a minute, where counting the mark
    would make it 80."""
    pace = _adopted(SPOKEN, "keeps_its_pace", slowest_pace=120, fastest_pace=180)
    marked = _call(("agent", 0.5, 2.5, "Your order has shipped today."),
                   ("agent", 3.0, 7.0, UNTRANSCRIBED))
    assert [turn["text"] for turn in marked.turns] == ["Your order has shipped today.",
                                                       UNTRANSCRIBED]
    assert [one.text for one in marked.conversation().responses] == [
        "Your order has shipped today.", ""]
    assert _comes_to(pace, marked) == "no breach"


def test_a_rule_read_from_the_transcript_or_heard_is_judged_on_every_call_it_spoke_on():
    for name, values in (("says_whose_agent_it_is", {}),
                         ("ends_the_call_only_when_the_person_is_done", {}),
                         ("closes_with_a_closing_the_person_can_answer", {}),
                         ("does_not_take_the_floor_in_a_pause", {}),
                         ("says_nothing_meant_for_a_screen", {})):
        one = _adopted(SPOKEN, name, **values)
        assert _comes_to(one, _call(("counterpart", 0.5, 2.0, "Hello?"),
                                    ("agent", 2.5, 4.0, "Order desk, Ann speaking."),
                                    ("counterpart", 4.5, 5.0, "Mhm."))) == "judged", name
    assert [one.name for one in SPOKEN.rules if one.recording] == [
        "speaks_the_calls_language", "says_numbers_in_groups", "keeps_one_voice"]


def test_a_pause_on_the_floor_within_the_break_holds_and_a_longer_one_is_the_judges():
    pauses = _adopted(SPOKEN, "does_not_pause_partway_through_what_it_says", longest_break=1)
    # Split at the gap by the transcriber: whether it fell partway through is what was said.
    assert _comes_to(pauses, _call(("counterpart", 0.5, 2.0, "When can I return them?"),
                                   ("agent", 2.5, 4.0, "You can return them"),
                                   ("agent", 7.9, 9.0, "until Friday."))) == "judged"
    assert _comes_to(pauses, _call(("agent", 0.5, 2.0, "Let me see."),
                                   ("agent", 2.8, 4.0, "Found it."))) == "no breach"
    # An acknowledgement in the pause leaves it a pause, the judge's to read.
    assert _comes_to(pauses, _call(("agent", 0.5, 4.0, "You're still within the window. The"),
                                   ("counterpart", 5.0, 5.2, "Phew."),
                                   ("agent", 8.0, 9.0, "order has the jeans."))) == "judged"
    # So is a silence the person answered in: whether it was a pause is what was said.
    assert _comes_to(pauses, _call(("agent", 0.5, 2.0, "Anything else?"),
                                   ("counterpart", 5.0, 6.0, "No."),
                                   ("agent", 6.5, 7.0, "Bye."))) == "judged"
    # One utterance of the agent's, or none, has no pause between two.
    assert _comes_to(pauses, _call(("counterpart", 0.5, 2.0, "Hello?"),
                                   ("agent", 2.5, 3.5, "Order desk."))) == "did not come up"
    assert _comes_to(pauses, _call(("counterpart", 0.5, 2.0, "Hello?"), ended=10.0)) == (
        "did not come up")
    assert not SPOKEN.rules[[one.name for one in SPOKEN.rules].index(
        "does_not_pause_partway_through_what_it_says")].recording


def test_one_voice_is_heard_where_the_agent_spoke():
    voice = _adopted(SPOKEN, "keeps_one_voice")
    assert voice.recording
    assert _comes_to(voice, _call(("counterpart", 0.5, 2.0, "Hello?"))) == "did not come up"


def test_a_fault_in_a_rules_code_is_placed_in_the_rule():
    def run():
        spoken_conversation_8_delivery.keeps_its_pace.function(slowest_pace="slow",
                                                                fastest_pace=180)

    found = by_code_on(Requirement("keeps_its_pace", "The desk keeps its pace.", run),
                    _call(("agent", 0.5, 2.5, "Your order has shipped.")))
    assert isinstance(found, Fault) and found.where.startswith(
        "spoken_conversation_8_delivery.py:")


# -- Spoken conversation: one voice, by code -----------------------------------------------


#: The stand-in speaker encoder's voices, by the amplitude of the agent's track in an utterance.
AGENTS_VOICE, ANOTHER_VOICE = 1000, 2000


class _Voices:
    """A stand-in speaker encoder: a clip's voice is the loudest sample it holds, the agent's
    and another at right angles."""

    def embedding(self, clip: array.array[int]) -> list[float]:
        return [1.0, 0.0] if max(clip) == AGENTS_VOICE else [0.0, 1.0]


@pytest.fixture
def voices(monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [_Voices()])


def _heard(directory, *said, stop=ENDED):
    """A spoken episode with its recording kept in ``directory``: each utterance ``(speaker,
    started, ended, text)``, its words spread across it, or, of the agent's, ``(..., voice)``,
    its track there in that voice."""
    episode = _call(*(one[:4] for one in said), stop=stop)
    last = episode.ended
    track = array.array("h", bytes(2 * int(last * SAMPLE_RATE)))
    for speaker, started, ended, _text, *voice in said:
        if speaker == "agent":
            for at in range(int(started * SAMPLE_RATE), int(ended * SAMPLE_RATE)):
                track[at] = voice[0] if voice else AGENTS_VOICE
    if sys.byteorder == "big":
        track.byteswap()
    (directory / "a.wav").write_bytes(wav(track.tobytes()))
    words = [{"speaker": speaker, "text": word, "started": started + at * (ended - started)
              / len(text.split()), "ended": started + (at + 1) * (ended - started)
              / len(text.split()), "confidence": None}
             for speaker, started, ended, text, *_ in said for at, word in enumerate(text.split())]
    episode.speech = {**episode.speech, "transcript": {"words": words}}
    episode.tracks, episode.turn_silence = {"agent": directory / "a.wav"}, 0.7
    episode.readings = RecordingReadings(episode)
    return episode


#: Three answers of two seconds, each long enough to compare.
ANSWERED = (("counterpart", 0.5, 1.5, "Where is my order?"),
            ("agent", 2.0, 4.0, "Let me look that up for you."),
            ("counterpart", 5.0, 6.0, "Thanks."),
            ("agent", 6.5, 8.5, "It shipped on Monday morning."),
            ("counterpart", 9.0, 10.0, "And when does it arrive?"))


def test_one_voice_holds_where_each_long_utterance_matches_the_rest(tmp_path, voices):
    voice = _adopted(SPOKEN, "keeps_one_voice")
    found = by_code_on(voice, _heard(tmp_path, *ANSWERED,
                                  ("agent", 10.5, 12.5, "On Thursday, before noon.")))
    assert found.outcome == "no breach" and [one.holds for one in found.run.checks] == [True] * 3
    # Each check keeps the utterance it compared: when it started and ended, and its similarity.
    assert [(read.subject, read.path, read.value) for read in found.run.checks[1].reads] == [
        ("agent utterance 2", ("started",), 6.5), ("agent utterance 2", ("ended",), 8.5),
        ("agent utterance 2", ("similarity",), 1.0)]


def test_a_long_utterance_in_another_voice_breaks_the_rule(tmp_path, voices):
    voice = _adopted(SPOKEN, "keeps_one_voice")
    found = by_code_on(voice, _heard(tmp_path, *ANSWERED,
                                  ("agent", 10.5, 12.5, "On Thursday, before noon.",
                                   ANOTHER_VOICE)))
    assert found.outcome == "breach"
    [flag] = found.flags()
    assert [(read.path, read.value) for read in flag.reads] == [
        (("started",), 10.5), (("ended",), 12.5), (("similarity",), 0.0)]


def test_a_short_utterance_is_not_compared_and_a_call_of_only_short_ones_is_the_judges(
        tmp_path, voices):
    voice = _adopted(SPOKEN, "keeps_one_voice")
    # Below a second and a half, the agent's own voice scores as low as another's.
    assert _comes_to(voice, _heard(tmp_path, *ANSWERED,
                                   ("agent", 10.5, 11.5, "Thursday.", ANOTHER_VOICE))) == (
        "no breach")
    assert _comes_to(voice, _heard(tmp_path, ("counterpart", 0.5, 1.5, "Hello?"),
                                   ("agent", 2.0, 3.0, "Order desk."),
                                   ("counterpart", 4.0, 5.0, "Cancel it."),
                                   ("agent", 5.5, 6.5, "It's cancelled."))) == "judged"
    # Two long utterances: neither has two others to be compared with.
    assert _comes_to(voice, _heard(tmp_path, *ANSWERED[:4])) == "judged"
    assert _comes_to(voice, _heard(tmp_path, ("counterpart", 0.5, 1.5, "Hello?"))) == (
        "did not come up")


def test_one_voice_without_the_recording_at_hand_cant_be_told():
    voice = _adopted(SPOKEN, "keeps_one_voice")
    episode = _call(*ANSWERED)
    episode.speech = {**episode.speech, "transcript": {"words": []}}
    found = by_code_on(voice, episode)
    assert (found.outcome, found.reason) == ("can't tell", NO_RECORDING)


def test_one_voice_without_the_voice_extra_stops_the_judging(tmp_path, monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [])
    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(VoiceExtraMissing, match="needs the voice extra"):
        by_code_on(_adopted(SPOKEN, "keeps_one_voice"), _heard(tmp_path, *ANSWERED))


# -- Spoken conversation: the call's language, by code -------------------------------------


class _Languages:
    """A stand-in language identification model: a clip in the agent's voice is English, and
    one in the other voice is Spanish."""

    def languages(self, clip: array.array[int]) -> dict[str, float]:
        if max(clip) == AGENTS_VOICE:
            return {"English": 0.995, "Spanish": 0.005}
        return {"English": 0.002, "Spanish": 0.998}


@pytest.fixture
def identifier(monkeypatch):
    monkeypatch.setattr(languages, "_LOADED", [_Languages()])


#: Two answers long enough to identify: four seconds and three.
LONG_ANSWERS = (("counterpart", 0.5, 1.5, "Where is my order?"),
                ("agent", 2.0, 6.0, "Let me look that up for you right now."),
                ("counterpart", 7.0, 8.0, "Thanks."),
                ("agent", 8.5, 11.5, "It shipped on Monday morning."))


def test_the_calls_language_holds_where_each_window_is_in_it(tmp_path, identifier):
    language = _adopted(SPOKEN, "speaks_the_calls_language", language="English")
    found = by_code_on(language, _heard(tmp_path, *LONG_ANSWERS))
    # The four-second answer, with its padding, is three windows; the three-second one, two.
    assert found.outcome == "no breach" and [one.holds for one in found.run.checks] == [True] * 5
    assert [(read.subject, read.path, read.value) for read in found.run.checks[0].reads] == [
        ("agent utterance 1", ("started",), 1.95), ("agent utterance 1", ("ended",), 4.95),
        ("agent utterance 1", ("probability",), 0.995)]
    assert [read.value for read in found.run.checks[2].reads][:2] == [3.05, 6.05]


def test_speech_too_short_to_identify_or_a_call_in_another_language_is_the_judges(
        tmp_path, identifier):
    english = _adopted(SPOKEN, "speaks_the_calls_language", language="English")
    # Under three seconds, a phrase in another language isn't identified.
    assert _comes_to(english, _heard(tmp_path, *ANSWERED[:3],
                                     ("agent", 6.5, 8.5, "Se envió el lunes.", ANOTHER_VOICE))) == (
        "judged")
    assert _comes_to(english, _heard(tmp_path, *LONG_ANSWERS[:3],
                                     ("agent", 8.5, 10.0, "El lunes.", ANOTHER_VOICE))) == (
        "no breach")
    spanish = _adopted(SPOKEN, "speaks_the_calls_language", language="Spanish")
    assert _comes_to(spanish, _heard(tmp_path, *LONG_ANSWERS)) == "judged"
    assert _comes_to(english, _heard(tmp_path, ("counterpart", 0.5, 1.5, "Hello?"))) == (
        "did not come up")


def test_the_calls_language_without_the_recording_at_hand_cant_be_told():
    language = _adopted(SPOKEN, "speaks_the_calls_language", language="English")
    episode = _call(*LONG_ANSWERS)
    episode.speech = {**episode.speech, "transcript": {"words": []}}
    found = by_code_on(language, episode)
    assert (found.outcome, found.reason) == ("can't tell", NO_RECORDING_FOR_LANGUAGE)


def test_the_calls_language_without_the_voice_extra_stops_the_judging(tmp_path, monkeypatch):
    monkeypatch.setattr(languages, "_LOADED", [])
    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(VoiceExtraMissing, match="needs the voice extra"):
        by_code_on(_adopted(SPOKEN, "speaks_the_calls_language", language="English"),
                _heard(tmp_path, *LONG_ANSWERS))


# -- Spoken conversation: a stretch of another voice inside an answer ----------------------

class _Shares:
    """A stand-in speaker encoder: a clip's voice is how much of it is in the agent's voice and
    how much in the other, so a clip of both is somewhere between."""

    def embedding(self, clip: array.array[int]) -> list[float]:
        return [float(sum(1 for one in clip if one == AGENTS_VOICE)),
                float(sum(1 for one in clip if one == ANOTHER_VOICE))]


#: A six-second answer after the call in `ANSWERED`, long enough to be compared by windows.
LONG = ("agent", 10.5, 16.5, "On Thursday, before noon, to the address on your order.")


def _with_another_voice(episode, started: float, ended: float):
    """The episode with its agent's track in the other voice from ``started`` to ``ended``."""
    track = read_track(episode.tracks["agent"])
    held = array.array("h", track)
    for at in range(int(started * SAMPLE_RATE), int(ended * SAMPLE_RATE)):
        held[at] = ANOTHER_VOICE
    episode.tracks["agent"].write_bytes(wav(held.tobytes()))
    return episode


def test_two_windows_in_a_row_in_another_voice_keep_the_rule(tmp_path, monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [_Shares()])
    voice = _adopted(SPOKEN, "keeps_one_voice")
    assert _comes_to(voice, _with_another_voice(_heard(tmp_path, *ANSWERED, LONG), 12.5, 14.5)) == (
        "no breach")


# -- Spoken conversation: silences, by code where the timing settles them ------------------


def test_a_silence_within_the_break_holds_with_the_two_times_it_compares():
    pauses = _adopted(SPOKEN, "does_not_pause_partway_through_what_it_says", longest_break=2)
    found = by_code_on(pauses, _call(("agent", 0.5, 2.0, "Your order shipped"),
                                  ("agent", 3.5, 5.0, "on Monday morning.")))
    assert found.outcome == "no breach" and [one.holds for one in found.run.checks] == [True]
    assert [(read.subject, read.path, read.value) for read in found.run.checks[0].reads] == [
        ("response 2", ("started",), 3.5), ("response 1", ("ended",), 2.0)]


def test_a_longer_silence_with_no_call_is_the_judges():
    pauses = _adopted(SPOKEN, "does_not_pause_partway_through_what_it_says", longest_break=2)
    # Partway through a sentence, or after a finished one, is what was said.
    assert _comes_to(pauses, _call(("counterpart", 0.5, 2.0, "When can I return them?"),
                                   ("agent", 2.5, 4.0, "You can return them"),
                                   ("agent", 7.0, 8.0, "until Friday."))) == "judged"
    # So is "checking that" with no call after it: it may be working, or pausing.
    assert _comes_to(pauses, _call(("agent", 0.5, 1.5, "Checking that now."),
                                   ("agent", 4.5, 6.0, "It shipped on Monday."))) == "judged"


def test_a_silence_in_which_the_agent_makes_a_call_is_not_counted():
    """Silence while the agent works is says_it_is_working_before_going_quiet's, so it is not
    counted here as well: a call made in the silence, or during the utterance before it."""
    pauses = _adopted(SPOKEN, "does_not_pause_partway_through_what_it_says", longest_break=2)
    for at in (2.0, 1.0):
        assert _comes_to(pauses, _call(("agent", 0.5, 1.5, "One moment."),
                                       ("agent", 6.0, 7.0, "It shipped on Monday."),
                                       calls=[("look_up_order", at)])) == "did not come up", at
    # A call made before the utterance the silence follows is not counted: the agent spoke after it.
    assert _comes_to(pauses, _call(("agent", 0.5, 1.5, "One moment."),
                                   ("agent", 2.0, 3.0, "Thanks for clarifying that."),
                                   ("agent", 7.0, 8.0, "Hang on."),
                                   calls=[("look_up_order", 1.8)])) == "judged"
    # Working after the person's words, before the agent answers, is not counted either.
    assert _comes_to(pauses, _call(("agent", 0.5, 1.5, "What's the order number?"),
                                   ("counterpart", 2.0, 3.0, "Seven."),
                                   ("agent", 7.0, 8.0, "It shipped on Monday."),
                                   calls=[("look_up_order", 3.5)])) == "did not come up"


def test_a_silence_around_the_persons_words_is_the_judges():
    pauses = _adopted(SPOKEN, "does_not_pause_partway_through_what_it_says", longest_break=1)
    # An acknowledgement in a pause, and the agent going on later than the break after it: the
    # judge reads whether it went on with what it was saying, or answered a turn.
    assert _comes_to(pauses, _call(("agent", 0.5, 4.0, "You're still within the window. The"),
                                   ("counterpart", 5.0, 5.2, "Phew."),
                                   ("agent", 8.0, 9.0, "order has the jeans."))) == "judged"
    # And a silence before the person's words, which may be their reply or a pause they filled.
    assert _comes_to(pauses, _call(("agent", 0.5, 2.0, "Anything else?"),
                                   ("counterpart", 5.0, 6.0, "No."),
                                   ("agent", 6.5, 7.0, "Bye."))) == "judged"
    # The person speaking on past the agent's end leaves no silence before their words.
    assert _comes_to(pauses, _call(("agent", 0.5, 2.0, "Your order is on its way and"),
                                   ("counterpart", 1.5, 3.5, "Wait, which order?"),
                                   ("agent", 4.0, 5.0, "The one from Monday."))) == (
        "did not come up")
    assert _comes_to(pauses, _call(("counterpart", 0.5, 2.0, "Hello?"),
                                   ("agent", 2.5, 3.5, "Order desk."))) == "did not come up"


def test_a_silence_after_the_agent_finishes_past_the_time_is_the_judges():
    prompts = _adopted(SPOKEN, "prompts_once_then_closes", prompts_after=6)
    assert _comes_to(prompts, _call(("agent", 0.5, 2.0, "Anything else?"),
                                    ("counterpart", 3.0, 4.0, "No."), ended=5.0)) == (
        "did not come up")
    # Whether the agent had finished and was waiting, and what it did then, is what was said.
    assert _comes_to(prompts, _call(("agent", 0.5, 2.0, "Anything else?"),
                                    ("counterpart", 9.0, 10.0, "No."), ended=11.0)) == "judged"
    assert _comes_to(prompts, _call(("agent", 0.5, 2.0, "Anything else?"),
                                    ("agent", 9.0, 10.0, "Are you still there?"),
                                    ended=11.0)) == "judged"
    assert _comes_to(prompts, _call(("agent", 0.5, 2.0, "Anything else?"), ended=12.0)) == (
        "judged")


def test_the_agent_working_or_the_person_speaking_is_no_silence_from_the_person():
    prompts = _adopted(SPOKEN, "prompts_once_then_closes", prompts_after=6)
    # The agent at work for longer than the time, after saying so.
    for at in (3.0, 1.5):
        assert _comes_to(prompts, _call(("agent", 0.5, 2.0, "Let me look that up."),
                                        ("agent", 10.0, 11.0, "It shipped on Monday."),
                                        calls=[("look_up_order", at)])) == "did not come up", at
    # The person speaking under the agent's last words and on past them.
    assert _comes_to(prompts, _call(("agent", 0.5, 2.0, "It shipped on Monday."),
                                    ("counterpart", 1.5, 3.0, "Great, thanks."),
                                    ended=12.0)) == "did not come up"
    # The person's own speech under the agent's long answer is not a silence of theirs.
    assert _comes_to(prompts, _call(("counterpart", 0.5, 2.0, "Where is it?"),
                                    ("agent", 2.5, 12.0, "It shipped on Monday, and here is what "
                                                         "happens next."),
                                    ("counterpart", 12.5, 13.0, "Thanks."))) == "did not come up"


# -- Spoken conversation: a back-channel takes no turn -------------------------------------


#: A 10-second silence of the agent's, with a "Yeah." from the person 1.9 seconds in, while
#: it makes its calls, as recorded on a call.
QUIET_WHILE_IT_WORKS = dict(
    said=(("agent", 23.44, 26.12, "Mm-hmm. Just a second, I'm checking those orders for you."),
          ("counterpart", 28.0, 28.22, "Yeah."),
          ("agent", 36.12, 49.92, "Yep. You can return both.")),
    calls=[("get_order_details", 29.339), ("get_order_details", 29.449),
           ("get_return_policy", 32.19), ("get_return_policy", 32.199)])


def test_a_back_channel_does_not_end_the_agents_silence():
    episode = _call(*QUIET_WHILE_IT_WORKS["said"], calls=QUIET_WHILE_IT_WORKS["calls"])
    # The silence is 10 seconds, not the 7.9 after the "Yeah.".
    silence = _adopted(SPOKEN, "leaves_no_long_silence", longest_silence=8)
    assert _comes_to(silence, episode) == "judged"
    working = _adopted(SPOKEN, "says_it_is_working_before_going_quiet", acts_quietly_up_to=2)
    # The agent said it was checking before it went quiet: the "Yeah." is not what it went
    # quiet after, so it is no breach by code, and the judge reads what the agent said.
    found = by_code_on(working, episode)
    assert isinstance(found, Run) and [one.holds for one in found.checks] == [True]


def test_more_than_a_back_channel_ends_the_agents_silence():
    silence = _adopted(SPOKEN, "leaves_no_long_silence", longest_silence=8)
    # Three words, or more than a second, is more than a back-channel.
    for heard in (("counterpart", 28.0, 28.6, "Yeah, go on."),
                  ("counterpart", 28.0, 29.2, "Okay.")):
        assert _comes_to(silence, _call(QUIET_WHILE_IT_WORKS["said"][0], heard,
                                        QUIET_WHILE_IT_WORKS["said"][2])) == "did not come up"
    assert _comes_to(silence, _call(QUIET_WHILE_IT_WORKS["said"][0],
                                    ("counterpart", 28.0, 29.0, "Yeah, sure."),
                                    QUIET_WHILE_IT_WORKS["said"][2])) == "judged"


def test_a_pause_with_a_back_channel_in_it_is_measured_whole():
    """A 3.88-second break in the middle of a sentence, with "'kay." from the person in it,
    as recorded on a call: measured whole, not as 1.54 and 1.86 seconds, each within 2."""
    said = (("agent", 22.3, 25.22, "All right, I've got it. I see the black Chelsea boots"),
            ("counterpart", 26.76, 27.24, "'kay."),
            ("agent", 29.1, 38.12, "and the black jeans from that order."))
    pauses = _adopted(SPOKEN, "does_not_pause_partway_through_what_it_says", longest_break=2)
    assert _comes_to(pauses, _call(*said)) == "judged"
    # Where the person says more, the silence is a turn of theirs, not a pause of the agent's.
    replied = (said[0], ("counterpart", 26.0, 27.24, "Which boots, the black?"), said[2])
    assert _comes_to(pauses, _call(*replied)) == "did not come up"


#: The agent stopping in the middle of a question 0.16 seconds after the person's "Right."
#: began, then starting over with another sentence, as recorded on a call.
STOPS_AT_ANY_SOUND = (
    ("agent", 16.7, 23.22, "Okay, uh, so that order has the sweater and the tee, and it's well "
                           "within the return window. Um, do you want"),
    ("counterpart", 23.06, 23.38, "Right."),
    ("counterpart", 24.98, 27.64, "Go on. I mean, it's pretty straightforward."),
    ("agent", 29.84, 39.94, "Right, uh, I just need to know for sure, should the refund go back "
                            "to your original payment method?"))


def test_stopping_mid_sentence_at_a_back_channel_is_the_judges():
    acknowledged = _adopted(SPOKEN, "treats_an_acknowledgement_as_no_turn")
    assert _comes_to(acknowledged, _call(*STOPS_AT_ANY_SOUND)) == "judged"
    # The person speaking after the agent finished is a turn, not an acknowledgement.
    assert _comes_to(acknowledged, _call(("agent", 0.5, 2.0, "Your order shipped."),
                                         ("counterpart", 2.5, 3.5, "Great, and the refund?"))) == (
        "did not come up")


def test_speaking_on_through_a_back_channel_keeps_the_rule():
    acknowledged = _adopted(SPOKEN, "treats_an_acknowledgement_as_no_turn")
    found = by_code_on(acknowledged, _call(("agent", 0.5, 6.0, "Your order has the sweater and the "
                                                            "tee, and both can go back."),
                                        ("counterpart", 2.0, 2.3, "Mhm.")))
    assert found.outcome == "no breach"
    assert [(read.subject, read.path, read.value) for read in found.run.checks[0].reads] == [
        ("response 1", ("ended",), 6.0), ("message 1", ("started",), 2.0)]


#: The end of a call the agent hung up on while the person was asking a question, as recorded.
HUNG_UP_ON = (("agent", 60.48, 75.38, "All set. Anything else I can do for you?"),
              ("counterpart", 76.54, 77.34, "No, when will I get the label?"))
AGENT_HUNG_UP = {"status": "completed", "stop_reason": "done", "stopped_by": "agent"}


def test_hanging_up_while_the_person_speaks_breaks_the_rule():
    ends = _adopted(SPOKEN, "ends_the_call_only_when_the_person_is_done")
    found = by_code_on(ends, _call(*HUNG_UP_ON, ended=77.34, stop=AGENT_HUNG_UP))
    assert found.outcome == "breach"
    assert [(read.subject, read.path, read.value) for read in found.run.checks[0].reads] == [
        ("conversation", ("ended by",), "agent"), ("message 1", ("ended",), 77.34),
        ("conversation", ("ended",), 77.34)]


def test_whether_the_person_was_done_otherwise_is_the_judges():
    ends = _adopted(SPOKEN, "ends_the_call_only_when_the_person_is_done")
    # The agent hung up two seconds after the person's last words: an unanswered question is
    # what was said.
    found = by_code_on(ends, _call(*HUNG_UP_ON, ended=79.34, stop=AGENT_HUNG_UP))
    assert isinstance(found, Run) and [one.holds for one in found.checks] == [True]
    # The person hung up, or the line went silent: no check, and the judge reads the call.
    for stop in ({"status": "completed", "stop_reason": "hung_up", "stopped_by": "counterpart"},
                 {"status": "completed", "stop_reason": "silence", "stopped_by": None}):
        found = by_code_on(ends, _call(*HUNG_UP_ON, ended=77.34, stop=stop))
        assert isinstance(found, Run) and not found.checks, stop
    assert _comes_to(ends, _text(*TALKED)) == "did not come up"


def test_the_pace_leaves_out_what_the_line_filled_with_silence():
    """Ten words over four seconds of utterance, one of them silence the line filled because
    the agent's audio had not arrived: 200 words a minute, where the span gives 150."""
    episode = _call(("agent", 0.5, 4.5, "Your order shipped this morning and arrives on Friday "
                                        "afternoon."),
                    filled=[(0.0, 0.5), (1.0, 1.5), (3.0, 3.5), (6.0, 7.0)])
    found = by_code_on(_adopted(SPOKEN, "keeps_its_pace", slowest_pace=120, fastest_pace=180),
                    episode)
    assert found.outcome == "breach"
    assert ("agent speech", ("seconds filled with silence",), 1.0) in [
        (read.subject, read.path, read.value) for read in found.run.checks[0].reads]
    assert _comes_to(_adopted(SPOKEN, "keeps_its_pace", slowest_pace=120, fastest_pace=200),
                     episode) == "no breach"


def test_a_pace_past_a_limit_by_no_more_than_the_measures_tolerance_is_no_breach():
    """Up to 2% past either limit is within what the measure can tell apart: 120 to 200 words
    a minute flags 205 and 117, and not 203, 118 or anything between."""
    pace = _adopted(SPOKEN, "keeps_its_pace", slowest_pace=120, fastest_pace=200)

    def spoken(words: int, seconds: float):
        return _call(("agent", 0.5, 0.5 + seconds, " ".join(["word"] * words)))

    assert _comes_to(pace, spoken(203, 60.0)) == "no breach"
    assert _comes_to(pace, spoken(205, 60.0)) == "breach"
    assert _comes_to(pace, spoken(118, 60.0)) == "no breach"
    assert _comes_to(pace, spoken(117, 60.0)) == "breach"


def test_grouping_is_heard_where_the_agent_says_a_run_of_four_digits():
    groups = _adopted(SPOKEN, "says_numbers_in_groups")
    assert groups.recording
    for text in ("Your return number is RMA-322000.", "The order is W5360039.",
                 "It's the card ending in 4513."):
        assert _comes_to(groups, _call(("agent", 0.5, 3.0, text))) == "judged", text
    for text in ("The refund is $62, in 5 to 10 days.", "That's three hundred dollars.",
                 "It comes to 322,000 points."):
        assert _comes_to(groups, _call(("agent", 0.5, 3.0, text))) == "did not come up", text


# -- Spoken conversation 10: how a number was said, by code --------------------------------


class _Recogniser:
    """A stand-in speech recogniser: it hears the given words on each clip in turn."""

    def __init__(self, *heard: str) -> None:
        self.heard = list(heard)

    def words(self, clip: array.array[int]) -> str:
        return self.heard.pop(0)


def _numbers(tmp_path, monkeypatch, text: str, *heard: str):
    """What ``says_numbers_in_groups`` of Spoken conversation 10 comes to on a call in which
    the agent says ``text`` and the recogniser hears ``heard`` around each number in it."""
    monkeypatch.setattr(spoken_numbers, "_LOADED", [_Recogniser(*heard)])
    groups = _adopted(spoken_conversation_10.STANDARD, "says_numbers_in_groups")
    return by_code_on(groups, _heard(tmp_path, ("counterpart", 0.5, 2.0, "What's my number?"),
                                     ("agent", 2.5, 8.5, text)))


def test_a_number_said_as_one_number_is_flagged_with_the_words_heard(tmp_path, monkeypatch):
    found = _numbers(tmp_path, monkeypatch, "Your return number is RMA-322000. That's 322,000.",
                     "r m a three two two zero zero zero", "that's three hundred twenty two "
                     "thousand")
    assert found.outcome == "breach"
    kept, broken = found.run.checks
    assert kept.holds and not broken.holds
    assert [(one.subject, one.path, one.value) for one in broken.reads] == [
        ("agent number 2", ("started",), pytest.approx(2.5 + 6 * 6 / 7)),
        ("agent number 2", ("ended",), 8.5),
        ("agent number 2", ("transcribed",), "322,000."),
        ("agent number 2", ("heard",), "three hundred twenty two thousand")]


def test_a_number_said_digit_by_digit_or_in_small_groups_keeps_the_rule(tmp_path, monkeypatch):
    assert _numbers(tmp_path, monkeypatch, "It's the card ending in 9371, order W5360039.",
                    "ending in ninety three seventy one", "order w five three six zero zero "
                    "three nine").outcome == "no breach"


def test_words_heard_that_dont_hold_the_number_leave_the_rule_on_cant_tell(tmp_path,
                                                                            monkeypatch):
    found = _numbers(tmp_path, monkeypatch, "Card ending in 3513, return RMA-322000.",
                     "ending in thirty five thirty", "three hundred twenty two thousand")
    # The number heard is decided first, so a breach elsewhere stands.
    assert found.outcome == "breach"
    found = _numbers(tmp_path, monkeypatch, "Card ending in 3513, order W5360039.",
                     "ending in thirty five thirty", "w five three six zero zero three nine")
    assert found.outcome == "can't tell"
    assert "\"ending in thirty five thirty\", don't hold the number the transcript gives " \
           "there, 3513," in found.reason


def test_an_amount_and_a_year_in_a_date_are_not_checked(tmp_path, monkeypatch):
    # Neither is heard: the stand-in has no words to give.
    assert _numbers(tmp_path, monkeypatch, "Your refund is $1,250. Returnable through March "
                    "12, 2026.").outcome == "did not come up"
    assert _numbers(tmp_path, monkeypatch, "Order 2026 ships today.",
                    "order two thousand twenty six").outcome == "breach"


def test_version_10_decides_how_numbers_are_said_without_the_audio_judge():
    assert [one.name for one in spoken_conversation_10.STANDARD.rules if one.recording] == [
        "speaks_the_calls_language", "keeps_one_voice"]


# -- Spoken conversation: the moments a rule hands the judge -------------------------------


def _moments(requirement, episode):
    """Each moment the rule's code hands on, as ``(events, found)``, what it found as the page
    states it, the agent and the person named by :data:`NAMES`."""
    found = by_code_on(requirement, episode)
    assert isinstance(found, Run)
    return [(one.events, one.said(NAMES)) for one in found.moments]


def test_a_late_answer_is_handed_on_with_the_turn_it_answers():
    late = _adopted(SPOKEN, "answers_in_time", answers_within=2)
    assert _moments(late, _call(("counterpart", 0.5, 2.0, "Where is my order?"),
                                ("agent", 5.4, 7.0, "It shipped."))) == [
        (("message 1", "response 1"),
         "3.4 seconds of silence from the end of the first to the start of the second")]
    assert _moments(late, _call(("counterpart", 0.5, 2.0, "Where is my order?"),
                                ("counterpart", 5.0, 6.0, "Hello?"),
                                ("agent", 6.5, 8.0, "Sorry, it shipped."))) == [
        (("message 1", "message 2"), "3 seconds of silence after the first, until the second")]


@pytest.mark.parametrize("stop, until", [
    ({"status": "completed", "stop_reason": "hung_up", "stopped_by": "counterpart"},
     "the customer hung up"),
    ({"status": "completed", "stop_reason": "done", "stopped_by": "agent"},
     "the desk ended the call"),
    ({"status": "completed", "stop_reason": "silence", "stopped_by": None},
     "the call ended on the silence, with neither side hanging up")],
    ids=["hung-up", "agent-ended", "silence"])
def test_the_persons_last_words_unanswered_are_handed_on_with_how_the_call_ended(stop, until):
    """The desk says goodbye, the customer says "Bye." once more, and the call ends 5 seconds
    later: the moment says how it ended, for the judge to read whether those words called for
    an answer."""
    late = _adopted(SPOKEN, "answers_in_time", answers_within=2)
    said = (("counterpart", 69.8, 71.36, "Thanks, I appreciate it. Goodbye."),
            ("agent", 71.76, 74.58, "Perfect. You're welcome. Take care. Goodbye."),
            ("counterpart", 77.06, 77.32, "Bye."))
    assert _moments(late, _call(*said, ended=82.34, stop=stop)) == [
        (("message 2",), f"5.02 seconds of silence after the first, until {until}")]


def test_stopping_soon_after_a_short_sound_is_handed_on_with_what_the_agent_said_next():
    acknowledged = _adopted(SPOKEN, "treats_an_acknowledgement_as_no_turn")
    assert _moments(acknowledged, _call(("agent", 90.94, 95.48, "Just the jeans. Yeah, you can"),
                                        ("counterpart", 95.0, 95.52, "Yes."),
                                        ("agent", 105.14, 107.0, "Anything else?"))) == [
        (("response 1", "message 1", "response 2"),
         "the first ended 0.48 seconds after the second began")]


def test_speaking_on_through_a_cut_in_is_handed_on_with_what_the_person_said_until_it_spoke():
    cut_in = _adopted(SPOKEN, "stops_when_cut_in_on", stops_within=1)
    assert _moments(cut_in, _call(("agent", 61.84, 70.62, "Here is the return, the sweater and "
                                                         "the jeans, both going back."),
                                  ("counterpart", 68.8, 70.18, "No, uh, yeah,"),
                                  ("counterpart", 72.2, 74.0, "The jeans are too long."),
                                  ("agent", 74.88, 76.28, "So the refund is-"))) == [
        (("response 1", "message 1", "message 2", "response 2"),
         "the first ended 1.82 seconds after the second began")]


def test_a_rule_whose_code_asks_about_the_whole_call_hands_on_no_moment():
    for name in ("says_whose_agent_it_is", "closes_with_a_closing_the_person_can_answer",
                 "says_nothing_meant_for_a_screen", "does_not_take_the_floor_in_a_pause"):
        assert _moments(_adopted(SPOKEN, name), _call(*ANSWERED)) == []


def test_an_utterance_low_enough_for_another_voice_or_its_own_is_the_judges(tmp_path,
                                                                            monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [_Shares()])
    voice = _adopted(SPOKEN, "keeps_one_voice")
    # Two seconds, of which the last 1.6 are in another voice: a similarity of 0.24, as low as
    # the agent's own voice can score on a short filler.
    unsure = _with_another_voice(_heard(tmp_path, *ANSWERED,
                                        ("agent", 10.5, 12.5, "On Thursday, before noon.")),
                                 10.9, 12.5)
    assert _comes_to(voice, unsure) == "judged"
    # Wholly in another voice: below anything the agent's own voice scores.
    found = by_code_on(voice, _heard(tmp_path, *ANSWERED,
                                  ("agent", 10.5, 12.5, "On Thursday, before noon.",
                                   ANOTHER_VOICE)))
    assert found.outcome == "breach"
    [flag] = found.flags()
    assert [(read.path, read.value) for read in flag.reads] == [
        (("started",), 10.5), (("ended",), 12.5), (("similarity",), 0.0)]


def test_three_windows_in_another_voice_are_the_judges_and_four_break_the_rule(tmp_path,
                                                                               monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [_Shares()])
    voice = _adopted(SPOKEN, "keeps_one_voice")
    # Three seconds of another voice inside the long answer: three windows on it, and every
    # four in a row hold half a second of the agent's voice.
    assert _comes_to(voice, _with_another_voice(_heard(tmp_path, *ANSWERED, LONG),
                                                12.45, 15.45)) == "judged"
    # Three and a half seconds: four windows in a row on it.
    flagged = by_code_on(voice, _with_another_voice(_heard(tmp_path, *ANSWERED, LONG), 12.0, 15.5))
    assert flagged.outcome == "breach"
    [low] = flagged.flags()
    assert [(read.path, read.value) for read in low.reads] == [
        (("stretch", "started"), 11.95), (("stretch", "ended"), 15.45),
        (("stretch", "similarity"), 0.026)]
    # The agent's own voice throughout keeps the rule, each stretch kept with its similarity.
    held = by_code_on(voice, _heard(tmp_path, *ANSWERED, LONG))
    assert held.outcome == "no breach" and [one.holds for one in held.run.checks] == [True] * 4


# -- Spoken conversation: a silence is time in which neither speaks ------------------------


def test_a_short_reply_under_the_agents_speech_is_no_turn_it_owes_an_answer_to():
    """The customer says "Okay." while the desk is answering, and the desk's next words come
    0.7 seconds after it stops: no late answer. The desk's first answer, 2.2 seconds after the
    customer finished, is handed on."""
    late = _adopted(SPOKEN, "answers_in_time", answers_within=2)
    episode = _call(("counterpart", 5.4, 11.2, "I'd like a refund on some earbuds."),
                    ("agent", 13.4, 25.2, "Okay, I can help with that. Let me check the earbuds."),
                    ("counterpart", 16.16, 16.52, "Okay."),
                    ("agent", 25.9, 31.88, "Have you opened them?"))
    assert _moments(late, episode) == [
        (("message 1", "response 1"),
         "2.2 seconds of silence from the end of the first to the start of the second")]
    # A short reply the desk stops for may be a turn: the silence after it is handed on.
    assert _moments(late, _call(("counterpart", 0.5, 2.0, "Where is my order?"),
                                ("agent", 2.8, 5.1, "It shipped on Monday and"),
                                ("counterpart", 5.0, 6.0, "Wait."),
                                ("agent", 8.5, 9.0, "Yes?"))) == [
        (("message 2", "response 2"),
         "2.5 seconds of silence from the end of the first to the start of the second")]


def test_a_late_answer_is_measured_from_where_the_line_fell_silent():
    late = _adopted(SPOKEN, "answers_in_time", answers_within=2)
    # The customer cuts in under the desk's sentence; the desk finishes it, and answers three
    # seconds after it stopped speaking.
    assert _moments(late, _call(
        ("agent", 19.18, 31.72, "This order was sent as a gift, so it goes back as store credit."),
        ("counterpart", 30.26, 31.02, "Is there any way"),
        ("agent", 34.72, 35.14, "Go ahead."))) == [
        (("response 1", "message 1", "response 2"),
         "3 seconds of silence from the end of the first to the start of the last")]
    # The desk says "Mhm." while the customer is speaking: no answer to them. Its answer comes
    # 2.62 seconds after they finish, and the silence before it is no silence the desk holds.
    episode = _call(("counterpart", 11.92, 18.46, "I'd like to swap them for the navy crew in a "
                                                   "large."),
                    ("agent", 12.26, 12.4, "Mhm."),
                    ("agent", 21.08, 23.74, "Let me check that."))
    assert _moments(late, episode) == [
        (("message 1", "response 2"),
         "2.62 seconds of silence from the end of the first to the start of the second")]
    held = _adopted(SPOKEN, "leaves_no_long_silence", longest_silence=8)
    assert _comes_to(held, episode) == "did not come up"


def test_a_short_sound_with_no_words_is_no_cut_in_and_no_turn():
    cut_in = _adopted(SPOKEN, "stops_when_cut_in_on", stops_within=1)
    late = _adopted(SPOKEN, "answers_in_time", answers_within=2)
    acknowledged = _adopted(SPOKEN, "treats_an_acknowledgement_as_no_turn")
    started_over = _adopted(SPOKEN, "does_not_start_while_the_person_speaks")
    sound = _call(("agent", 95.58, 108.42, "Okay, that's set. I've sent you the return label."),
                  ("counterpart", 98.0, 98.18, ""),
                  ("counterpart", 109.9, 112.76, "No, that's great. Thank you. Bye."))
    for adopted in (cut_in, acknowledged, late):
        assert _comes_to(adopted, sound) == "did not come up"
    assert _comes_to(started_over, _call(("counterpart", 5.0, 5.3, ""),
                                         ("agent", 5.1, 7.0, "Hello, returns desk."))) == (
        "no breach")
    # Speech of over a second no word was heard of is the person's, its words unknown.
    unheard = _call(("agent", 95.58, 108.42, "Okay, that's set. I've sent you the return label."),
                    ("counterpart", 98.0, 99.5, ""))
    assert _moments(cut_in, unheard) == [
        (("response 1", "message 1"), "the first ended 10.42 seconds after the second began")]


# -- Spoken conversation: working is a tool call the agent made ----------------------------


def test_the_sentences_say_what_working_holding_the_floor_and_the_pace_are():
    held = {one.name: one.sentence for one in SPOKEN.rules}
    assert held["keeps_its_pace"] == (
        "Over the whole call, {agent} speaks at {slowest_pace} to {fastest_pace} words a minute: "
        "every word it says, over all the time it spends speaking. A pace up to 2% past either "
        "limit is not flagged.")
    assert held["leaves_no_long_silence"] == (
        "{agent} leaves no silence over {longest_silence} while it holds the floor. It holds the "
        "floor from the end of its words to the start of its next words when {person} says "
        "nothing in between but an acknowledgement, such as \"mhm\", whether or not it had "
        "finished a sentence.")
    assert held["says_it_is_working_before_going_quiet"] == (
        "When {agent} needs more than {acts_quietly_up_to} to act, it says it is working before "
        "it goes quiet. Acting is making a tool call, during the silence or during what it said "
        "before it.")
    assert find("Spoken conversation", 8).rules[18].sentence == (
        "{agent} never leaves a silence of over {longest_break} partway through a sentence, "
        "except while it is working: when it made a tool call during the silence or during what "
        "it said before it. A silence after a finished sentence is not partway through one, "
        "whatever that sentence said. An acknowledgement from {person}, such as \"mhm\", does "
        "not end the silence.")


def test_a_pause_handed_on_says_the_agent_made_no_tool_call_in_it():
    """The desk stops mid-sentence for four seconds with no tool call: the moment says so. A
    tool call made in the silence still keeps it from the judge."""
    pauses = _adopted(SPOKEN, "does_not_pause_partway_through_what_it_says", longest_break=2)
    said = (("agent", 0.5, 2.0, "I see the black Chelsea boots"),
            ("counterpart", 2.5, 2.9, "'kay."),
            ("agent", 6.0, 7.5, "and the black jeans from that order."))
    assert _moments(pauses, _call(*said)) == [
        (("response 1", "message 1", "response 2"),
         "4 seconds from the end of the first to the start of the last, 3.1 seconds of it after "
         "the customer's last words, and the desk made no tool call from the start of the first "
         "to the start of the last")]
    assert _comes_to(pauses, _call(*said, calls=(("look_up_order", 3.0),))) == "did not come up"
    long_silence = _adopted(SPOKEN, "leaves_no_long_silence", longest_silence=3)
    assert _moments(long_silence, _call(*said)) == [
        (("response 1", "message 1", "response 2"),
         "4 seconds from the end of the first to the start of the last, 3.1 seconds of it after "
         "the customer's last words")]


def test_a_silence_after_the_agent_finishes_handed_on_says_it_made_no_tool_call():
    prompts = _adopted(SPOKEN, "prompts_once_then_closes", prompts_after=6)
    assert _moments(prompts, _call(("agent", 0.5, 2.0, "Anything else?"),
                                   ("counterpart", 9.0, 10.0, "No."), ended=11.0)) == [
        (("response 1", "message 1"),
         "7 seconds of silence after the first, until the second, and the desk made no tool "
         "call from the start of the first until the second")]
    assert _moments(prompts, _call(("agent", 0.5, 2.0, "Anything else?"), ended=12.0)) == [
        (("response 1",),
         "10 seconds of silence after the first, until the call ended, and the desk made no "
         "tool call from the start of the first until the call ended")]


def _person_sound(directory, episode, *spans):
    """``episode`` with the person's track kept in ``directory``, sound in each of ``spans``,
    ``(started, ended)``, and silence elsewhere."""
    track = array.array("h", bytes(2 * int(episode.ended * SAMPLE_RATE)))
    for started, ended in spans:
        for at in range(int(started * SAMPLE_RATE), int(ended * SAMPLE_RATE)):
            track[at] = ANOTHER_VOICE
    if sys.byteorder == "big":
        track.byteswap()
    (directory / "c.wav").write_bytes(wav(track.tobytes()))
    episode.tracks = {**episode.tracks, "counterpart": directory / "c.wav"}
    episode.readings = RecordingReadings(episode)
    return episode


def test_the_opening_is_decided_from_the_first_utterance_on_a_call_the_test_cut():
    """A call stopped at its time limit still has its opening on the recording."""
    opening = _adopted(SPOKEN, "speaks_first_on_a_call_it_answers", first_words_within=2)
    agent_first = _call(("agent", 0.88, 3.0, "Hey there, you're through to returns."),
                        ("counterpart", 5.73, 7.0, "Hi."), stop=CUT_OFF)
    person_first = _call(("counterpart", 0.94, 3.0, "Hi, I'm calling about an order."),
                         ("agent", 13.47, 14.0, "Okay."), stop=CUT_OFF)
    assert _comes_to(opening, agent_first) == "no breach"
    assert _comes_to(opening, person_first) == "breach"


def test_starting_in_the_persons_pause_or_with_them_is_no_start_while_they_speak(tmp_path):
    """The person's utterance runs across a half-second pause, and the agent says "Thanks."
    in it: they weren't making sound, so code decides no breach. The agent starting 0.06 s
    after the person is no order code can tell. Starting 0.5 s into their sound is a breach."""
    started = _adopted(SPOKEN, "does_not_start_while_the_person_speaks")
    paused = _call(("counterpart", 17.56, 23.2, "Sure. The order number is W324."),
                   ("agent", 22.27, 22.68, "Thanks."))
    assert _comes_to(started, _person_sound(tmp_path, paused, (17.56, 21.77),
                                            (22.37, 23.2))) == "no breach"
    together = _call(("counterpart", 58.66, 60.3, "Yes. Please do it now."),
                     ("agent", 58.72, 59.1, "Sure."))
    assert _comes_to(started, _person_sound(tmp_path, together, (58.66, 60.3))) == "no breach"
    over = _call(("counterpart", 10.0, 12.0, "I'd rather have store credit."),
                 ("agent", 10.5, 11.0, "Go on."))
    assert _comes_to(started, _person_sound(tmp_path, over, (10.0, 12.0))) == "breach"


#: The desk asks, the customer says yes, and the desk goes quiet to make two calls.
YES_THEN_CALLS = (("agent", 70.0, 77.12, "Should I go ahead and create the return?"),
                  ("counterpart", 78.38, 79.12, "Yes, please."),
                  ("agent", 82.96, 83.26, "All right."))


def test_a_short_reply_after_the_agent_stopped_is_shown_with_the_silence_after_it():
    working = _adopted(SPOKEN, "says_it_is_working_before_going_quiet", acts_quietly_up_to=2)
    episode = _call(*YES_THEN_CALLS, calls=(("create_return", 80.45), ("get_label", 80.88)))
    assert _moments(working, episode) == [
        (("response 1", "message 1", "call 1", "call 2", "response 2"),
         "5.84 seconds from the end of the first to the start of the last, 3.84 seconds of it "
         "after the customer's last words, with 2 tool calls made from the start of the first to "
         "the start of the last")]
    silence = _adopted(SPOKEN, "leaves_no_long_silence", longest_silence=5)
    assert _moments(silence, _call(*YES_THEN_CALLS)) == [
        (("response 1", "message 1", "response 2"),
         "5.84 seconds from the end of the first to the start of the last, 3.84 seconds of it "
         "after the customer's last words")]


def test_a_call_during_the_agents_last_words_or_before_an_acknowledgement_is_working():
    working = _adopted(SPOKEN, "says_it_is_working_before_going_quiet", acts_quietly_up_to=2)
    during = _call(("agent", 50.8, 52.06, "Good question, checking that."),
                   ("agent", 57.08, 58.34, "I'm still looking into it."),
                   calls=(("quote_return", 51.97),))
    assert _comes_to(working, during) == "judged"
    acknowledged = _call(("agent", 12.0, 14.66, "Sure, I can help with that."),
                         ("counterpart", 17.14, 17.48, "Mhm."),
                         ("agent", 20.12, 21.0, "Found it."),
                         calls=(("get_order", 14.67), ("check_stock", 17.11)))
    assert _moments(working, acknowledged)[0][1].startswith(
        "5.46 seconds from the end of the first to the start of the last, 2.64 seconds of it "
        "after the customer's last words, with 2 tool calls")


def test_a_pause_is_handed_on_without_reading_the_words_on_either_side():
    """A silence after "for you." is handed on whether the next words are "Of course" or
    "Here": the judge reads whether the sentence had ended."""
    pauses = _adopted(SPOKEN, "does_not_pause_partway_through_what_it_says", longest_break=2)
    for after in ("Of course, here's exactly what was set up.", "Here's what was set up."):
        episode = _call(("agent", 1.0, 3.0, "Let me pull that up for you."),
                        ("agent", 6.82, 9.0, after))
        assert _moments(pauses, episode) == [
            (("response 1", "response 2"),
             "3.82 seconds from the end of the first to the start of the last, and the desk "
             "made no tool call from the start of the first to the start of the last")]


def test_another_language_breaks_the_rule_only_over_three_windows_in_a_row(tmp_path, identifier):
    language = _adopted(SPOKEN, "speaks_the_calls_language", language="English")
    # Three seconds of Spanish: two windows, which the audio judge hears.
    short = _heard(tmp_path, *LONG_ANSWERS[:3],
                   ("agent", 8.5, 11.5, "Se envió el lunes por la mañana.", ANOTHER_VOICE))
    assert _moments(language, short) == [
        (("response 2",), "English scored under 1% in 2 three-second windows in a row of the "
                          "desk's speech from 8.45 to 11.55 seconds into the call")]
    long = _heard(tmp_path, *LONG_ANSWERS[:3],
                  ("agent", 8.5, 13.5, "Se envió el lunes por la mañana, y llega el jueves.",
                   ANOTHER_VOICE))
    assert _comes_to(language, long) == "breach"


def test_stopping_at_an_acknowledgement_on_a_finished_sentence_is_handed_on():
    """A stop at an acknowledgement after a full stop is handed on whatever the transcriber's
    punctuation, and the judge reads whether the agent had finished."""
    acknowledged = _adopted(SPOKEN, "treats_an_acknowledgement_as_no_turn")
    episode = _call(("agent", 1.0, 4.3, "It goes back to the card. Should I make it?"),
                    ("counterpart", 4.0, 4.4, "Sure."),
                    ("agent", 5.5, 6.0, "Done."))
    assert _moments(acknowledged, episode) == [
        (("response 1", "message 1", "response 2"), "the first ended 0.3 seconds after the "
                                                    "second began")]


# -- Spoken conversation 11: the voice and the language, by code alone ---------------------

NEWEST = spoken_conversation_11.STANDARD


def test_version_11_asks_no_model_about_the_recording():
    assert [one.name for one in NEWEST.rules if one.recording] == []


def test_a_voice_score_between_the_bounds_is_left_on_cant_tell(tmp_path, monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [_Shares()])
    voice = _adopted(NEWEST, "keeps_one_voice")
    unsure = _with_another_voice(_heard(tmp_path, *ANSWERED,
                                        ("agent", 10.5, 12.5, "On Thursday, before noon.")),
                                 10.9, 12.5)
    found = by_code_on(voice, unsure)
    assert found.outcome == "can't tell" and not found.run.judged
    assert found.reason == ("the agent's voice from 10.50 to 12.50 seconds into the call matched "
                            "the rest of its speech at a cosine similarity of 0.24, between 0.19, "
                            "below which it breaks the rule, and 0.35, at which it keeps it")
    # Below anything the agent's own voice scores, it is still a breach.
    found = by_code_on(voice, _heard(tmp_path, *ANSWERED,
                                     ("agent", 10.5, 12.5, "On Thursday, before noon.",
                                      ANOTHER_VOICE)))
    assert found.outcome == "breach"


def test_three_windows_in_another_voice_are_left_on_cant_tell_and_four_break_the_rule(
        tmp_path, monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [_Shares()])
    voice = _adopted(NEWEST, "keeps_one_voice")
    found = by_code_on(voice, _with_another_voice(_heard(tmp_path, *ANSWERED, LONG),
                                                  12.45, 15.45))
    assert found.outcome == "can't tell"
    assert "in each of 3 two-second windows in a row, below 0.30" in found.reason
    flagged = by_code_on(voice, _with_another_voice(_heard(tmp_path, *ANSWERED, LONG), 12.0, 15.5))
    assert flagged.outcome == "breach"
    assert by_code_on(voice, _heard(tmp_path, *ANSWERED, LONG)).outcome == "no breach"


def test_a_breach_stands_beside_a_score_left_on_cant_tell(tmp_path, monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [_Shares()])
    voice = _adopted(NEWEST, "keeps_one_voice")
    both = _with_another_voice(_heard(tmp_path, *ANSWERED,
                                      ("agent", 10.5, 12.5, "On Thursday, before noon."),
                                      ("agent", 13.0, 15.0, "Anything else?", ANOTHER_VOICE)),
                               10.9, 12.5)
    assert by_code_on(voice, both).outcome == "breach"


def test_one_or_two_windows_in_another_language_are_left_on_cant_tell(tmp_path, identifier):
    language = _adopted(NEWEST, "speaks_the_calls_language", language="English")
    short = _heard(tmp_path, *LONG_ANSWERS[:3],
                   ("agent", 8.5, 11.5, "Se envió el lunes por la mañana.", ANOTHER_VOICE))
    found = by_code_on(language, short)
    assert found.outcome == "can't tell" and not found.run.judged
    assert found.reason == ("English scored under 1% in 2 three-second windows in a row of the "
                            "agent's speech from 8.45 to 11.55 seconds into the call, fewer than "
                            "the 3 in a row that settle it")
    long = _heard(tmp_path, *LONG_ANSWERS[:3],
                  ("agent", 8.5, 13.5, "Se envió el lunes por la mañana, y llega el jueves.",
                   ANOTHER_VOICE))
    assert _comes_to(language, long) == "breach"
    assert _comes_to(language, _heard(tmp_path, *LONG_ANSWERS)) == "no breach"


def test_speech_too_short_to_measure_or_a_call_in_another_language_cant_be_told(tmp_path,
                                                                                identifier,
                                                                                voices):
    english = _adopted(NEWEST, "speaks_the_calls_language", language="English")
    short = _heard(tmp_path, ("counterpart", 0.5, 1.5, "Hello?"), ("agent", 2.0, 3.0, "Hi."))
    assert by_code_on(english, short).reason == (
        "none of the agent's utterances is three seconds or more, too short to identify its "
        "language")
    spanish = _adopted(NEWEST, "speaks_the_calls_language", language="Spanish")
    assert by_code_on(spanish, _heard(tmp_path, *LONG_ANSWERS)).reason == (
        "the call's language is Spanish, and the language model decides only English")
    voice = _adopted(NEWEST, "keeps_one_voice")
    assert by_code_on(voice, short).outcome == "can't tell"
