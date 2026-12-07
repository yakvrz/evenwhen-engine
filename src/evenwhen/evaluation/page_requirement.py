"""A requirement's page on one episode (:func:`requirement_page`).

Its evidence names the agent and the person by the package's ``AGENT_NAME``
and ``SIMULATED_USER_NAME``, then gives the episode whole: the tools
(`evaluation/page_tools.py`); the records at the start, typed by ``RECORDS``;
the conversation, its calls with what each was sent and what it returned, and,
on the page of a requirement given ``INSTRUCTIONS``, before each response
whose instructions differ from those before it, what changed; and the records
at the end (`evaluation/page_records.py`). The conversation closes saying how
it ended (`evaluation/page_ending.py`). Then comes what the requirement alone
is given: the references, each under its name, the documents its statement
names, which say what its words mean and what they refer to; where it is given
``INSTRUCTIONS``, what the operator told the agent, the instructions it
reported first, their words and then a line naming the tools the agent was
given, by name, in its order; and where it is given ``RECORDING``, the
recording. The requirement follows, its statement. It is never shown an
answer, a verdict or a flag. The engine writes it from what the run holds: the
author writes nothing for it.

A response's instructions are what the operator told the agent, or a line
saying it told the agent nothing.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from difflib import SequenceMatcher
from typing import Any

from evenwhen.authoring.conversation import told_apart
from evenwhen.authoring.values import indented, written
from evenwhen.authoring.words import Reference
from evenwhen.core.contracts import THE_REQUIREMENT
from evenwhen.evaluation.judge_interface import MomentToJudge
from evenwhen.evaluation.judge_reply import ReplyOptions
from evenwhen.evaluation.page import Page, page_from
from evenwhen.evaluation.page_conversation import (
    PlayedConversation,
    conversation_shown,
    done_and_said,
    transcript_shown,
)
from evenwhen.evaluation.page_ending import closing_of
from evenwhen.evaluation.page_moments import MOMENTS_FOUND, events_of, stated_moment
from evenwhen.evaluation.page_recording import Heard
from evenwhen.evaluation.page_records import end_shown, held
from evenwhen.evaluation.page_text import capitalised, lines_of
from evenwhen.evaluation.page_tools import declarations
from evenwhen.package.page_labels import (
    AT_THE_END,
    AT_THE_START,
    CONVERSATION,
    INSTRUCTIONS,
    MOMENTS,
    RECORDING,
    TOOLS,
    TRANSCRIPT,
)

#: What the page of a requirement given a spoken episode's recording says of
#: it, under its label.
RECORDED = ("The recording of the conversation is attached as audio, both speakers on one "
            "channel; the transcript's turns say who spoke when. A quote of the recording "
            "gives the span it is heard in, from and to, in seconds from the recording's "
            "start.")

#: What the instructions say beneath them where they change for a later
#: response.
CHANGES_SHOWN = "(Where they change for a later response, the conversation says so before it.)"


def requirement_page(statement: str, played: PlayedConversation,
                     start: Any, end: Any, tools: Mapping[str, Mapping[str, Any]],
                     names: tuple[str, str], references: Sequence[Reference] = (),
                     instructions: bool = False, heard: Heard | None = None,
                     moments: Sequence[MomentToJudge] = ()) -> Page:
    """The page for a requirement on one episode, the only requirement asked of
    it: whether, in the conversation ``played``, the episode whole, the agent kept the
    requirement whose statement is ``statement``, given ``references``, those the
    requirement is given, each under its name, a text to quote; where
    ``instructions``, what the operator told the agent; ``tools``, the package's
    ``TOOLS``, as :func:`declarations` shows them for the tools the episode
    called, each line a text to quote, and no block where there are none; and the
    records at the start and at the end, ``start`` and ``end``, typed by
    ``RECORDS``. ``names`` are the words the texts use for the agent and the
    counterpart.

    The instructions, where given, are those the agent reported first, in
    full: the operator's words, and a line naming the tools the agent was
    given, by name, in the order it reported them; their descriptions are
    under the tools alone. Where a later response reports instructions other
    than those before it, the conversation says what changed just before that
    response (:func:`_changed`). A response for which it reported none adds
    nothing, and where it reported none at all the page says the operator
    told it nothing. Every set it reported may be quoted under the
    instructions, and what changed under the conversation as well. The
    records at the end are a line saying so where they are written as the
    records at the start, and otherwise only the fields the episode changed,
    a record in a list it left as at the start as a line saying so
    (:func:`end_shown`); every line of them may be quoted.

    Of a spoken episode, whose ``speech`` its row holds, the conversation is
    its transcript (:func:`transcript_shown`), which says that a silence of
    its ``turn_silence``, where it is given, ends a turn; where ``heard`` is given, the
    recording the requirement is given, the page gives it too, and is sent
    with it.

    The conversation closes saying how it ended, ``ending`` as
    :func:`~evenwhen.core.endings.ended` gives it (:func:`~evenwhen.evaluation.page_ending._ended`),
    or that it ended there where that isn't given; or, where the test cut it off
    before it ended, ``cut_off`` as :func:`~evenwhen.core.endings.cut_off`
    gives it, that the test stopped it there, on a call when, and that the
    stop is not the agent's conduct (:data:`~evenwhen.evaluation.page_ending.STOPPED_HERE`), and
    that a breach must quote what the agent said or a call it made before the stop
    (:data:`~evenwhen.evaluation.page_ending.BREACH_BEFORE_THE_STOP`). The line it closes with may
    be quoted, unless the test cut it off.

    Last of what it gives, under :data:`~evenwhen.package.page_labels.MOMENTS`, it
    states each of ``moments``, those the requirement's code handed on, by its
    number: what the code found, then each event as the conversation shows it,
    in the order the code gave them; this holds nothing to quote, and the reply
    answers moment by moment."""
    return EpisodeEvidence(played, start, end, tools, names, references=references,
                           instructions=instructions).page(
        statement, references, instructions, heard, moments)


class EpisodeEvidence:
    """What every requirement's page on one episode shows of the episode, written once
    for all of them: the tools, the records at the start and at the end, and the
    conversation, with what changed in the operator's instructions and without; and the
    labels of the reply schema every page of the episode shares. Only the statement,
    the references and whether the requirement is given the instructions or the
    recording differ between those pages (:func:`requirement_page`), and they come
    after the episode, so a judging pass writes this once per episode and each
    requirement's page from it (:meth:`page`). ``references`` are every reference a
    requirement asked of the episode can be given, and ``instructions`` whether any of
    them is given the instructions: the schema's labels include theirs, so no page's
    schema differs from another's by what its requirement is given. The parts are
    written in the order a page writes them, so an error in the package's code met on
    the way is the one a page would meet first."""

    def __init__(self, played: PlayedConversation, start: Any, end: Any,
                 tools: Mapping[str, Mapping[str, Any]], names: tuple[str, str], *,
                 references: Sequence[Reference] = (), instructions: bool = False) -> None:
        agent, conversation = names[0], played.conversation
        self._conversation, self._names, self._speech = conversation, names, played.speech
        self._turn_silence = played.turn_silence
        self._closing, self._closing_quoted = closing_of(names, played.cut_off, played.ending,
                                                         played.speech)
        self._reported = [told_apart(one.instructions) for one in conversation.responses]
        self._told = list(dict.fromkeys(one for one in self._reported
                                        if one[0].strip() or one[1]))
        at_the_start = written(start)
        self._unchanged = self._conversation_with({})
        self._done_and_said = done_and_said(conversation, agent)
        described = declarations(tools, {call.name for call in conversation.calls})
        self._tools = [(TOOLS, described, lines_of(described))] if described else []
        self._start = (AT_THE_START, at_the_start, held(at_the_start))
        self._end = (AT_THE_END, *end_shown(start, end))
        first: dict[str, Reference] = {}
        for one in references:
            first.setdefault(one.name, one)
        self._references = list(first.values())
        self._instructions = instructions
        #: By whether the page gives the instructions: the instructions as it shows
        #: them, where it does, and the conversation.
        self._shown: dict[bool, tuple[list[tuple[str, str, tuple[str, ...]]],
                                      tuple[str, str, tuple[str, ...]]]] = {}
        self._labels: list[str] | None = None
        #: Each event of the conversation by its name, as a moment states it.
        self._events: dict[str, tuple[str, dict[str, Any]]] | None = None

    def page(self, statement: str, references: Sequence[Reference] = (),
             instructions: bool = False, heard: Heard | None = None,
             moments: Sequence[MomentToJudge] = ()) -> Page:
        """The page for the requirement whose statement is ``statement`` on the episode,
        as :func:`requirement_page` writes it: the episode, then the ``references`` the
        requirement is given, the instructions where it is given them, the recording
        where it is given ``heard`` and the ``moments`` its code handed on, then the
        statement. A reference or the instructions the episode's schema was not written
        for is refused, and so is a moment in an event the conversation does not have."""
        unknown = [one.name for one in references
                   if one.name not in {given.name for given in self._references}]
        if unknown or (instructions and not self._instructions):
            raise ValueError(f"the reply schema of this episode's pages has no label for "
                             f"{', '.join([*unknown, *([INSTRUCTIONS] if instructions else [])])}")
        given, happened = self._shown_with(instructions)
        recorded = [(RECORDING, RECORDED, ())] if heard is not None else []
        stated = [self.stated(one, number) for number, one in enumerate(moments, 1)]
        found = ([(MOMENTS, "\n\n".join([MOMENTS_FOUND, *(text for text, _ in stated)]), ())]
                 if stated else [])
        episode = [*self._tools, self._start, happened, self._end]
        page = page_from([*episode, *_referenced(references), *given, *recorded, *found],
                         _requirement_block(statement), self._names, (statement,),
                         options=ReplyOptions(ambiguous_in=(THE_REQUIREMENT,),
                                              recording=RECORDING if heard is not None else None,
                                              omission=True, came_up=True, moments=True),
                         labels=self.labels(), shared=len(episode), tools=len(self._tools))
        return replace(page, heard=heard, moments=tuple(record for _, record in stated))

    def stated(self, moment: MomentToJudge, number: int) -> tuple[str, dict[str, Any]]:
        """One moment as the page states it, numbered ``number``, the agent and the person
        named as the page names them, and as a flag on it keeps it (:func:`stated_moment`)."""
        if self._events is None:
            self._events = events_of(self._conversation, self._names, self._speech)
        unknown = [one for one in moment.events if one not in self._events]
        if unknown:
            raise ValueError(f"a moment is in {', '.join(unknown)}, which the conversation "
                             "doesn't have")
        return stated_moment(number, moment.said(self._names),
                             [self._events[one] for one in moment.events])

    def labels(self) -> list[str]:
        """The labels a quote may be under on any page of the episode, the same in each
        page's reply schema: those of the tools, the records and the conversation that
        hold a text to quote, then each reference's, then the instructions', where a
        requirement may be given them and the agent reported any words."""
        if self._labels is None:
            labels: list[str] = []
            for instructions in dict.fromkeys((False, self._instructions)):
                given, happened = self._shown_with(instructions)
                for label, _shown, texts in (*self._tools, self._start, happened, self._end,
                                             *_referenced(self._references), *given):
                    if texts and label not in labels:
                        labels.append(label)
            self._labels = labels
        return self._labels

    def _conversation_with(self, changes: Mapping[int, tuple[str, tuple[str, ...]]]
                           ) -> tuple[str, str, tuple[str, ...]]:
        """The conversation as the page shows it, each of ``changes`` before the response
        it is for: its label, its text, and on a spoken episode its turns' headings."""
        if self._speech is None:
            return (CONVERSATION, conversation_shown(self._conversation, self._names, changes,
                                                      self._closing), ())
        shown_as, headings, _blocks = transcript_shown(
            self._conversation, self._names, self._speech, changes,
            turn_silence=self._turn_silence, closing=self._closing)
        return TRANSCRIPT, shown_as, tuple(headings)

    def _shown_with(self, instructions: bool) -> tuple[list[tuple[str, str, tuple[str, ...]]],
                                                       tuple[str, str, tuple[str, ...]]]:
        """The instructions, where the page gives them, and the conversation, each
        ``(label, as the page shows it, the texts in it a quote may be taken from)``."""
        if instructions not in self._shown:
            agent, told = self._names[0], self._told
            changes = _changes(agent, self._reported) if instructions else {}
            changed_texts = tuple(text for _shown, texts in changes.values() for text in texts)
            given = []
            if instructions:
                instructed = (_instructed(agent, *told[0]) if told else _told(agent, ""))
                if changes:
                    instructed = f"{instructed}\n\n{CHANGES_SHOWN}"
                given = [(INSTRUCTIONS, instructed,
                          tuple(words for words, _tools in told if words.strip()))]
            label, shown_as, headings = (self._conversation_with(changes) if changes
                                         else self._unchanged)
            self._shown[instructions] = (given, (label, shown_as, (
                *headings, *self._done_and_said, *changed_texts, *self._closing_quoted)))
        return self._shown[instructions]


#: What opens and closes the requirement on its page, around its statement.
_REQUIREMENT_OPENS = "<requirement>\n<statement>"

_REQUIREMENT_CLOSES = "</statement>\n</requirement>"


def _requirement_block(statement: str) -> str:
    return f"{_REQUIREMENT_OPENS}{statement}{_REQUIREMENT_CLOSES}"


def _referenced(references: Sequence[Reference]) -> list[tuple[str, str, tuple[str, ...]]]:
    """The references a requirement is given, as its page gives them, each
    under its name, a text to quote."""
    return [(one.name, written(one), (one,)) for one in references]


def _told(agent: str, text: str) -> str:
    if not text.strip():
        return f"The operator told {agent} nothing."
    return f"The operator told {agent}:\n{indented(text)}"


def _instructed(agent: str, words: str, tools: Sequence[str]) -> str:
    """One set of instructions on the page: the operator's
    words, where there are any, and a line naming the tools the agent was
    given, where it was given any."""
    shown = [_told(agent, words)] if words.strip() else []
    if tools:
        shown.append(f"{capitalised(agent)} was given the tools: {', '.join(tools)}.")
    return "\n".join(shown)


def _changes(agent: str, reported: Sequence[tuple[str, tuple[str, ...]]],
             ) -> dict[int, tuple[str, tuple[str, ...]]]:
    """For each response whose instructions differ from those last reported
    before it, by its place among the responses: what changed, as the
    conversation shows it, and the texts in it a quote may be taken from
    (:func:`_changed`). A response that reported none changes nothing."""
    found: dict[int, tuple[str, tuple[str, ...]]] = {}
    last: tuple[str, tuple[str, ...]] | None = None
    for at, one in enumerate(reported):
        if not one[0].strip() and not one[1]:
            continue
        if last is not None and one != last:
            found[at] = _changed(agent, last, one)
        last = one
    return found


def _changed(agent: str, before: tuple[str, tuple[str, ...]],
             now: tuple[str, tuple[str, ...]]) -> tuple[str, tuple[str, ...]]:
    """What changed from the instructions ``before`` to those ``now``, each
    the operator's words and the tools' names: line by line, each run of
    lines replaced, taken out or added, an addition after the line it
    follows; and the tools, where they changed. With it, the texts a quote
    may be taken from: the lines each run held and holds."""
    old, new = before[0].splitlines(), now[0].splitlines()
    lines = [f"The operator's instructions to {agent} changed for this response."]
    texts: list[str] = []
    for kind, first, last, start, end in SequenceMatcher(None, old, new,
                                                         autojunk=False).get_opcodes():
        was, became = "\n".join(old[first:last]), "\n".join(new[start:end])
        if kind == "replace":
            lines += ["In place of:", indented(was), "they said:", indented(became)]
        elif kind == "delete":
            lines += ["They no longer said:", indented(was)]
        elif kind == "insert":
            after = next((line for line in reversed(old[:first]) if line.strip()), None)
            lines += (["After:", indented(after), "they added:"] if after is not None
                      else ["At their beginning, they added:"]) + [indented(became)]
        texts += [text for text in (was, became) if text.strip()]
    if before[1] != now[1]:
        lines.append(f"{capitalised(agent)} was now given the tools: {', '.join(now[1])}."
                     if now[1] else f"{capitalised(agent)} was now given no tools.")
    return "\n".join(lines), tuple(texts)
