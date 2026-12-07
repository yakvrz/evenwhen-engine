"""What a job sends the estimate, built from the loaded package and the runs it holds: each rule's
code run with no model on the dry run's synthetic conversations, or on the conversations a run
holds (:mod:`~evenwhen.evaluation.estimate_interface`). A rule taken from a standard by name goes
by name, and the estimate runs its code."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core import endings
from evenwhen.core.data import read_jsonl
from evenwhen.core.pricing import Rates
from evenwhen.evaluation.carried import carried_from
from evenwhen.evaluation.charged_so_far import charged_so_far
from evenwhen.evaluation.estimate_interface import (
    JudgingToEstimate,
    PricedJudges,
    SyntheticConversation,
)
from evenwhen.evaluation.judge_interface import (
    TAKEN_CODE_FIRST,
    TAKEN_READ_ALONE,
    ConversationToJudge,
)
from evenwhen.evaluation.judging_request import conversation_to_judge, rule_to_judge, situation_of
from evenwhen.evaluation.run_records import run_id_of
from evenwhen.package.loaded import Package, RequirementData
from evenwhen.package.outcomes import by_code
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Fault, Run
from evenwhen.package.synthetic import Synthesis
from evenwhen.runs import artifacts as run_artifacts


def judged_rows_of(package: Package, run_path: Path
                   ) -> list[tuple[Mapping[str, Any], Recorded]]:
    """The played run's episodes, each of them judged, each its row and as
    it was recorded (:meth:`~evenwhen.package.loaded.Package.recorded`): every episode the agent
    replied in, or, on a call, that was placed (``endings.played``)."""
    snapshots: dict[str, list[Any]] = {}
    for row in read_jsonl(run_path / run_artifacts.SNAPSHOTS):
        snapshots.setdefault(str(row["episode_id"]), []).append(row)
    recorded = []
    for row in filter(endings.played, read_jsonl(run_path / run_artifacts.EPISODES)):
        taken = sorted(snapshots.get(str(row["episode"]), []), key=lambda one: int(one["seq"]))
        recorded.append((row, package.recorded(row, [one["state"] for one in taken], run_path)))
    return recorded


def synthetic_conversations(package: Package, *, spoken: bool,
                            max_turns: int) -> tuple[SyntheticConversation, ...]:
    """The dry run's synthetic conversations of ``package``: those of ``max_turns`` turns, or
    the spoken ones where the run is ``spoken``; on each, every rule's code run with no model,
    and those that reach ``judge()`` named with the moments they hand on, and each rule taken by
    name, whose code the estimate runs."""
    synthesis = Synthesis(package.tools, package.records, package.succeeded_when_names)
    made = []
    for one in (synthesis.spoken(package.speaks.turn_silence) if spoken
                else synthesis.episodes(max_turns)):
        recorded = package.synthetic(one.turns, one.snapshots, one.ended)
        recorded.reads.of(rule.name for rule in package.requirements if rule.taken is None)
        asked = []
        for rule in package.requirements:
            if rule.taken is not None:
                asked.append(rule_to_judge(rule, (), TAKEN_CODE_FIRST))
            elif isinstance(found := by_code(rule, recorded), Run):
                asked.append(rule_to_judge(rule, found.moments))
        made.append(SyntheticConversation(tuple(one.turns), tuple(one.snapshots), one.ended,
                                          tuple(recorded.reads.of(()).succeeded), tuple(asked)))
    return tuple(made)


def conversations_put(package: Package, rows: Sequence[tuple[Mapping[str, Any], Recorded]],
                      requirements: Sequence[RequirementData],
                      drawn: Collection[tuple[str, str]] | None = None
                      ) -> tuple[ConversationToJudge, ...]:
    """Each conversation of ``rows`` (:func:`judged_rows_of`) as the judge is asked it, with
    each of ``requirements`` whose code, run there with no model, reaches ``judge()``, and the
    moments it hands on. Where ``drawn`` names the pairs a selection draws, each by its
    conversation's ID and its rule's name, those are put whatever their code decides, with the
    moments it hands on, none where it faults."""
    put = []
    for row, recorded in rows:
        asked = [one for one in requirements
                 if drawn is None or (str(row["episode"]), one.name) in drawn]
        recorded.reads.of(one.name for one in asked if one.taken is None)
        rules = []
        for requirement in asked:
            if requirement.taken is not None:
                rules.append(rule_to_judge(requirement, (), TAKEN_CODE_FIRST if drawn is None
                                           else TAKEN_READ_ALONE))
                continue
            found = by_code(requirement, recorded)
            if drawn is None and not isinstance(found, Run):
                continue
            moments = (() if isinstance(found, Fault)
                       else (found if isinstance(found, Run) else found.run).moments)
            rules.append(rule_to_judge(requirement, moments))
        put.append(conversation_to_judge(
            row, recorded.snapshots, recorded, rules,
            brief=bool(row.get("brief")),
            situation=situation_of(package, str(row["scenario"])),
            given_recording=tuple(one.recording for one in rules)))
    return tuple(put)


def judging_to_estimate(package: Mapping[str, Any], run: Path,
                        conversations: tuple[ConversationToJudge, ...], judges: PricedJudges,
                        rates: Rates, *, at_once: int, held: bool,
                        tried: bool = False) -> JudgingToEstimate:
    """What a job asks the estimate of a judging pass over the run at ``run``: the run named by
    its identifier, and by that of the run it was carried from; how many conversations it
    holds; and, where ``held``, what it is charged so far, which a pass that writes the run's
    report is charged beyond what its reports charged, and a sample's pass is not."""
    source = carried_from(run)
    played = run / run_artifacts.EPISODES
    return JudgingToEstimate(
        package, str(run_id_of(run)),
        sum(1 for _ in read_jsonl(played)) if played.is_file() else 0,
        run_id_of(source) if source is not None else None,
        conversations, judges, rates, at_once=at_once,
        so_far=charged_so_far(run, rates) if held else None, tried=tried)
