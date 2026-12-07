"""The pages a conversation is judged on: a rule's, written from the conversation as it was
recorded, and the brief check's; and the recording a page of a spoken conversation is sent
with."""
from __future__ import annotations

from dataclasses import replace

from evenwhen.authoring.reading import unrecorded
from evenwhen.core.endings import SNAPSHOT_FAILED
from evenwhen.evaluation.judge_interface import PackageFacts, RuleToJudge
from evenwhen.evaluation.page import Page
from evenwhen.evaluation.page_brief import brief_page
from evenwhen.evaluation.page_conversation import PlayedConversation
from evenwhen.evaluation.page_recording import Heard, mixed
from evenwhen.evaluation.page_requirement import EpisodeEvidence
from evenwhen.package.host import CodeFaulted, reference_from_json
from evenwhen.package.page_labels import AT_THE_END, AT_THE_START
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Fault, fault_of
from evenwhen.package.spoken import SAMPLE_RATE, SAMPLE_WIDTH
from evenwhen.package.tracks import read_track, seconds_of


def page_for(rule: RuleToJudge, recorded: Recorded, facts: PackageFacts) -> Page:
    """The page for ``rule`` on the conversation ``recorded`` holds, as first asked, whoever
    reads it: what it shows follows what ``rule`` is given and the moments its code handed on
    there, and its reply schema what the package's rules are given, as ``facts`` say, so every
    page of the conversation has the same one. An error in the package's code met writing it is
    raised.

    The page is kept on ``recorded``, and so is the evidence the pages of all its rules share
    (:class:`~evenwhen.evaluation.page_requirement.EpisodeEvidence`): each is written once,
    however many rules ask of the conversation and however many times. What a page shows is
    fixed by the conversation, the rule and the package's rules, since it is written outside any
    rule's run (:func:`~evenwhen.authoring.reading.unrecorded`)."""
    references = tuple(reference_from_json(one) for one in facts.references)
    given = (facts.names, tuple((one.name, one) for one in references), facts.instructions)
    kept = recorded.pages.get((rule, given))
    if kept is not None:
        return kept
    named = {one.name: one for one in references}
    with unrecorded():
        evidence = recorded.evidence.get(given)
        if evidence is None:
            end = len(recorded.snapshots) - 1
            evidence = recorded.evidence.setdefault(given, EpisodeEvidence(
                _played(recorded), recorded.state(0, AT_THE_START),
                recorded.state(end, AT_THE_END), recorded.tools, facts.names,
                references=references, instructions=facts.instructions))
        page = evidence.page(rule.statement, tuple(named[one] for one in rule.references),
                             rule.instructions,
                             heard=heard_of(recorded) if rule.recording else None,
                             moments=rule.moments)
    recorded.pages[rule, given] = page
    return page


def page_of(rule: RuleToJudge, recorded: Recorded, facts: PackageFacts) -> Page | Fault:
    """The page asked for ``rule`` on the conversation ``recorded`` holds, naming the rule
    (:func:`page_for`). An error met writing it, in the package's code, such as a tool's
    ``succeeded_when`` that fails on a result, as the package's host found it, or a snapshot at
    the start ``RECORDS`` does not allow, is a fault in the package. A rule given
    ``RECORDING``, on a spoken conversation, is asked on a page sent with its recording
    (:func:`heard_of`)."""
    try:
        page = page_for(rule, recorded, facts)
    except CodeFaulted as faulted:
        return replace(faulted.fault, requirement=rule.name)
    except Exception as error:
        return fault_of(rule.name, error)
    return replace(page, requirement=rule.name)


def heard_of(recorded: Recorded) -> Heard | None:
    """The recording a page of a spoken episode is sent with: its two tracks
    mixed into one file of one channel, how long it lasts, and the words its
    turns read; None for a text episode. Of a call a snapshot of
    the operator's systems truncated, it is what was recorded by when the
    last snapshot was taken, where what is judged of it ends
    (:func:`~evenwhen.package.recorded.judged_turns`)."""
    if recorded.speech is None or not recorded.tracks:
        return None
    agent = read_track(recorded.tracks["agent"])
    counterpart = read_track(recorded.tracks["counterpart"])
    words = recorded.speech["words"]
    cut = recorded.cut_off
    if cut is not None and cut["by"] == SNAPSHOT_FAILED:
        until = int(cut["at"] * SAMPLE_RATE) * SAMPLE_WIDTH
        agent, counterpart = agent[:until], counterpart[:until]
        words = [word for word in words if float(word["ended"]) <= cut["at"]]
    return Heard(mixed(agent, counterpart), max(seconds_of(agent), seconds_of(counterpart)),
                 tuple(words))


def brief_page_for(brief: str, recorded: Recorded, names: tuple[str, str],
                   manner: str | None = None, situation: str | None = None) -> Page:
    """The brief check's page for the episode ``recorded`` holds, as first asked
    (:func:`~evenwhen.evaluation.page_brief.brief_page`), giving ``situation``, its
    scenario's, where it is known: of a spoken episode, with its timed turns and the
    ``manner`` it was told to speak in; closing on how the test cut it off, or on
    who ended it, as the episode records."""
    with unrecorded():
        return brief_page(brief, _played(recorded), names,
                          manner=manner, situation=situation)


def _played(recorded: Recorded) -> PlayedConversation:
    """The conversation ``recorded`` holds, as a page gives it."""
    return PlayedConversation(recorded.conversation(), speech=recorded.speech,
                              turn_silence=recorded.turn_silence, cut_off=recorded.cut_off,
                              ending=recorded.ending)
