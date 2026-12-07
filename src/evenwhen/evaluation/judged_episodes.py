"""Judging each played episode of a run: every requirement's code run on it, what its code
leaves open put to the judge (`evaluation/judge_interface.py`), and each result the judge gives
back recorded beside what the code met on the same run. A rule taken from a standard by name is
put to the judge by name, its code run on the judge's side, and what that code met comes back
with the judge's results, where it is decided as the package's own code would be.
"""
from __future__ import annotations

import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core import model_rates
from evenwhen.core.contracts import BRIEF_CHECK_STAGE, HEARING_STAGE, JUDGE_STAGE
from evenwhen.core.endings import as_cut_off, cut_off, time_of
from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation import report as report_module
from evenwhen.evaluation.judge_interface import (
    TAKEN_CODE_FIRST,
    TAKEN_READ_ALONE,
    ConversationJudged,
    ConversationToJudge,
    DeadlineLeft,
    Judging,
    JudgingFinished,
    JudgingRequest,
    PriceCeiling,
    RuleJudged,
    SpendLimit,
)
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.judging_request import (
    conversation_to_judge,
    package_facts,
    rule_to_judge,
    situation_of,
)
from evenwhen.evaluation.stop_watcher import watched
from evenwhen.package.loaded import Package, RequirementData
from evenwhen.package.outcomes import (
    MomentAnswer,
    Outcome,
    Verdict,
    alone,
    by_code,
    read_alone,
    settled,
    with_the_code,
)
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Fault, Run


def in_scope(package: Package, only: Sequence[str] | None,
              drawn: Collection[tuple[str, str]] | None) -> list[RequirementData]:
    """The requirements a pass judges: those ``only`` names, or every one; of a selection's
    pairs ``drawn``, those it draws."""
    return [one for one in package.select_requirements(only)
            if drawn is None or any(one.name == name for _, name in drawn)]


@dataclass(frozen=True)
class PlayedEpisodes:
    """A run's played episodes as a pass judges them: their rows, in the order they were
    played; each one's snapshots, by its id; the run's directory, where a spoken episode's
    recording is found, and the run's identifier; and those built as recorded, by their ids,
    from the same files and package (:meth:`~evenwhen.package.loaded.Package.recorded`): those
    built already, to which the pass adds those it builds."""

    rows: Sequence[Mapping[str, Any]]
    snapshots: Mapping[str, Sequence[Any]]
    run: Path
    run_id: str
    recorded: dict[str, Recorded] = field(default_factory=dict)


class Held(NamedTuple):
    """What a pass is held to: the price ceiling, the deadline, with what its caller asks to
    stop it sooner, and what its model calls may bill, each None for none."""

    ceiling: PriceCeiling | None = None
    deadline: Deadline | None = None
    spend: SpendLimit | None = None


class Put(NamedTuple):
    """One pair a pass put to a model: its episode's id, its requirement, the stage it
    was asked in, and what the model came to on its page, what code adds beside it no
    part of that; None where its page is not answered yet."""

    episode: str
    requirement: RequirementData
    stage: str
    found: Outcome | Fault | None


class Judged(NamedTuple):
    """What a pass came to on a run's episodes: each episode, in the order of their ids; when
    each page a result rests on was asked, by its fingerprint (:func:`asked_when`); the input
    tokens of the first call that answered each such page, by its fingerprint, where a call
    did; and how many pages the judge left unanswered."""

    episodes: list[dict[str, Any]]
    asked: dict[str, str | None]
    tokens: dict[str, int]
    prompts_pending: int


def judged(package: Package, played: PlayedEpisodes, requirements: Sequence[RequirementData],
           judging: Judging, *, asked_in: str, held: Held | None = None,
           drawn: Collection[tuple[str, str]] | None = None,
           answered: list[Put] | None = None, sample: str | None = None) -> Judged:
    """Every ``played`` episode, in the order of their ids, each on its execution axis, with how
    the test truncated its conversation, where it did (:func:`~evenwhen.core.endings.cut_off`),
    and each requirement's result on it: the outcome code decides, or the judge's; on a
    truncated conversation, judged on what came before the stop, where that result stands, and
    otherwise not decided (:func:`~evenwhen.core.endings.as_cut_off`). A requirement whose page
    the judge has no answer to yet is pending. Where ``judging`` has a brief check, each episode
    carries ``brief``, whether its counterpart followed its brief
    (:func:`~evenwhen.evaluation.outcome.brief_followed`).

    Where ``drawn`` is given, each pair by its episode's id and its requirement's name, only
    those pairs are judged, each read alone on its page
    (:func:`~evenwhen.package.outcomes.read_alone`); an episode none of them is on holds no
    requirement's result. ``answered`` gathers each pair put to the judge, as :class:`Put`, what
    stops the judging leaving it with what the judge gave back by then. The episodes ``played``
    holds already built as recorded, as the pass's estimate builds them, are not built again;
    the rest are built here, and added to them. What the package's code reads of an episode,
    every requirement judged on it run among it, is asked of the package's host once
    (:class:`~evenwhen.package.host.Reads`).

    Every requirement's code runs on every episode before the judge is asked anything, and the
    judge is asked once for the pass (:meth:`~evenwhen.evaluation.judge_interface.Judging.judged`),
    ``asked_in`` when the pass began, held to what ``held`` holds it to: the price ceiling and
    what its calls may bill go up with the request, and so do the seconds left before its
    deadline; where the deadline passes or its caller cancels the run while the judge is asked,
    the judge is told to stop (:func:`~evenwhen.evaluation.stop_watcher.watched`). A pass of a
    labelling sample names it, ``sample``, by its identifier. What stops the judge is raised."""
    names = {one.stage: judge_name(one.model, one.reasoning_effort) for one in judging.models}
    asking = _Asking(package, played, requirements, drawn, brief=BRIEF_CHECK_STAGE in names,
                     decided_by=names[JUDGE_STAGE])
    held = held or Held()
    deadline = held.deadline
    request = JudgingRequest(
        package_facts(package), tuple(asking.conversations), played.run_id, asked_in,
        held.ceiling,
        DeadlineLeft(max(0.0, deadline.at - time.monotonic()), deadline.grace)
        if deadline is not None else None, held.spend, sample)
    pending = 0
    try:
        with watched(judging, played.run_id, asked_in, deadline):
            for given in judging.judged(request):
                if isinstance(given, JudgingFinished):
                    pending = given.prompts_pending
                else:
                    asking.take(given)
    finally:
        if answered is not None:
            answered.extend(asking.put[index] for index in sorted(asking.put))
    return Judged(asking.episodes_judged(), asking.asked, asking.tokens, pending)


def request_of(package: Package, played: PlayedEpisodes, requirements: Sequence[RequirementData],
               *, asked_in: str, brief: bool,
               drawn: Collection[tuple[str, str]] | None = None) -> JudgingRequest:
    """What a pass asks of the judge on the ``played`` episodes, each requirement's code run on
    each first (:func:`judged`), ``brief`` whether it checks briefs."""
    asking = _Asking(package, played, requirements, drawn, brief=brief, decided_by="")
    return JudgingRequest(package_facts(package), tuple(asking.conversations), played.run_id,
                          asked_in)


class _Asking:
    """A pass's episodes as the judge is asked of them: each episode as its report holds it,
    each requirement to judge on an episode by the episode's place, the run of each the code
    left open, each result by its place in the work, each pair put to the judge, and when each
    page a result rests on was asked."""

    def __init__(self, package: Package, played: PlayedEpisodes,
                 requirements: Sequence[RequirementData],
                 drawn: Collection[tuple[str, str]] | None, *, brief: bool,
                 decided_by: str) -> None:
        self.episodes, self.work, briefs, of_episode = _work(played.rows, requirements, drawn,
                                                             brief)
        self.drawn, self.decided_by = drawn is not None, decided_by
        self.placed: dict[int, dict[str, Any]] = {}
        self.runs: dict[int, Run] = {}
        #: Each requirement taken by name's place in the work, by its episode's place and its
        #: name: its code runs on the judge's side.
        self.taken: dict[tuple[int, str], int] = {}
        self.put: dict[int, Put] = {}
        self.asked: dict[str, str | None] = {}
        self.tokens: dict[str, int] = {}
        #: Each open requirement's place in the work, by its episode's place and its name.
        self.open: dict[tuple[int, str], int] = {}
        self.at: dict[str, int] = {}
        self.conversations: list[ConversationToJudge] = []
        for at, row in enumerate(played.rows):
            if at not in of_episode and at not in briefs:
                continue
            name = str(row["episode"])
            self.at[name] = at
            recorded = played.recorded.get(name)
            if recorded is None:
                recorded = played.recorded[name] = package.recorded(
                    row, played.snapshots[name], played.run)
            recorded.reads.of([self.work[index][1].name for index in of_episode.get(at, ())
                               if self.work[index][1].taken is None])
            rules = []
            for index in of_episode.get(at, ()):
                requirement = self.work[index][1]
                if requirement.taken is not None:
                    self.taken[at, requirement.name] = index
                    rules.append(rule_to_judge(requirement, (), TAKEN_READ_ALONE
                                               if drawn is not None else TAKEN_CODE_FIRST))
                    continue
                found = (read_alone(requirement, recorded) if drawn is not None
                         else by_code(requirement, recorded))
                if not isinstance(found, Run):
                    self.placed[index] = report_module.requirement_result(
                        found, decided_by=decided_by)
                    continue
                self.runs[index] = found
                self.open[at, requirement.name] = index
                rules.append(rule_to_judge(requirement, found.moments))
            checked = at in briefs
            self.conversations.append(conversation_to_judge(
                row, played.snapshots[name], recorded, rules, brief=checked,
                situation=situation_of(package, str(row["scenario"])) if checked else None,
                given_recording=[self.work[index][1].recording
                                 for index in of_episode.get(at, ())]))

    def take(self, given: ConversationJudged) -> None:
        """Record what the judge gave back on one episode: first what the code of each rule taken
        by name met there, decided as :func:`~evenwhen.package.outcomes.by_code` decides the
        package's own, then each open rule's result."""
        at = self.at[given.conversation]
        for ran in given.taken:
            index = self.taken[at, ran.rule]
            requirement = self.work[index][1]
            found = (ran.fault if ran.fault is not None
                     else settled(requirement.name, ran.run) if ran.run is not None else None)
            if found is None:
                raise ValueError(f"the judge gave back neither a run nor a fault of {ran.rule}")
            if self.drawn:
                found = alone(requirement.where, found)
            if not isinstance(found, Run):
                self.placed[index] = report_module.requirement_result(
                    found, decided_by=self.decided_by)
                continue
            self.runs[index] = found
            self.open[at, requirement.name] = index
        for result in given.rules:
            index = self.open[at, result.rule]
            requirement = self.work[index][1]
            episode = self.episodes[at]["conversation_id"]
            if result.pending:
                self.placed[index] = report_module.pending_result(requirement.name)
                self.put[index] = Put(episode, requirement, result.stage, None)
                continue
            if result.fault is not None:
                self.placed[index] = report_module.requirement_result(
                    result.fault, decided_by=result.decided_by)
                self.put[index] = Put(episode, requirement, result.stage, result.fault)
                continue
            found = outcome_from(result, self.runs[index])
            self.put[index] = Put(episode, requirement, result.stage, found)
            self.placed[index] = report_module.requirement_result(
                with_the_code(found), decided_by=result.decided_by,
                experimental=result.stage == HEARING_STAGE)
            if result.read and result.read[0].tokens is not None:
                self.placed[index]["prompt_tokens"] = result.read[0].tokens
            for page in result.read:
                _asked_at(self.asked, page.sha256, page.asked_in)
                if page.tokens is not None:
                    self.tokens.setdefault(page.sha256, page.tokens)
        if given.brief is not None:
            self.episodes[at]["brief"] = dict(given.brief)

    def episodes_judged(self) -> list[dict[str, Any]]:
        """Every episode with each requirement's result, in the order of the work, and the
        episodes in the order of their ids."""
        for index, (at, _requirement) in enumerate(self.work):
            self.episodes[at]["requirements"].append(
                as_cut_off(self.placed[index], self.episodes[at]["truncated"]))
        return sorted(self.episodes, key=lambda one: one["conversation_id"])


def outcome_from(judged: RuleJudged, run: Run) -> Outcome:
    """The outcome the judge came to on a rule, ``judged``, on the run of its code that left it
    open: a flag stands where the run first reached ``judge()``, and each moment's answer beside
    the moment the run handed on. No moment has an answer where the judge answered for none of
    them: it couldn't tell of the whole page, found it ambiguous, or its reply couldn't be
    read."""
    flag = judged.flag
    verdict = (Verdict(run.judged[0], flag.decided_by, flag.quote, flag.why, flag.page,
                       omitted=flag.omitted, said_by=flag.said_by)
               if flag is not None else None)
    answered = zip(run.moments, judged.moments, strict=True) if judged.moments else ()
    return Outcome(judged.rule, str(judged.outcome), run, judged.reason,
                   tuple(one.sha256 for one in judged.read), verdict=verdict, why=judged.why,
                   no_answer=judged.no_answer,
                   moments=tuple(MomentAnswer(moment, one.stated, one.answer, one.why,
                                              one.decided_by, one.page)
                                 for moment, one in answered))


def _asked_at(asked: dict[str, str | None], page: str, asked_in: str | None) -> None:
    """Hold in ``asked`` when the page of fingerprint ``page`` was last asked: the later of
    what it holds and ``asked_in``, a time not recorded the earliest."""
    if page not in asked or (asked_in is not None and (
            asked[page] is None or time_of(asked_in) > time_of(str(asked[page])))):
        asked[page] = asked_in


def _work(rows: Sequence[Mapping[str, Any]], requirements: Sequence[RequirementData],
          drawn: Collection[tuple[str, str]] | None, brief: bool
          ) -> tuple[list[dict[str, Any]], list[tuple[int, RequirementData]], set[int],
                     dict[int, list[int]]]:
    """What a pass judges on the played episodes ``rows``: each episode as its report holds it,
    its requirements not yet judged; each requirement to judge on an episode, by the episode's
    place, of the pairs ``drawn`` where it is given; each episode whose brief is checked, where
    the pass checks briefs, ``brief``; and each episode's work, by its place."""
    episodes: list[dict[str, Any]] = []
    work: list[tuple[int, RequirementData]] = []
    briefs: set[int] = set()
    for row in rows:
        episodes.append({"scenario": str(row["scenario"]), "conversation_id": str(row["episode"]),
                         "manner": row["manner"], "execution": report_module.execution(row),
                         "truncated": cut_off(row),
                         "agent": model_rates.agent_spend(row.get("turns") or ()),
                         "requirements": []})
        work += [(len(episodes) - 1, requirement) for requirement in requirements
                 if drawn is None or (str(row["episode"]), requirement.name) in drawn]
        if brief and isinstance(row.get("brief"), (str, Mapping)):
            briefs.add(len(episodes) - 1)
    #: Each episode's work, by the episode's place.
    of_episode: dict[int, list[int]] = {}
    for index, (at, _requirement) in enumerate(work):
        of_episode.setdefault(at, []).append(index)
    return episodes, work, briefs, of_episode
