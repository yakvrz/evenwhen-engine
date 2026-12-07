"""The report of a run of scenarios as ``report.json``: two axes, and the quality metrics of a
package that declares any or a spoken run, plus the run summary, the charges and the cost. What a
customer reads, ``report.md`` and ``report.html``, is rendered from it by `evaluation/results.py`.

Two axes, and they answer two different questions. Folding them loses a
distinction somebody has to act on:

* Execution — how did the episode end? Completed (it ended of its own
  accord), interrupted (it ran into a guard: the turn limit, a call's time
  limit, the agent or the counterpart repeating itself), or invalid (a turn
  of the agent's produced nothing usable). Taken from the episode's own row
  and from nothing else.
* Correctness — what each requirement came to on it, one of the five answers:
  a breach, no breach, did not come up, ambiguous, naming the readings, or can't
  tell, with the reason; or a system failure, a fault in the package's code or a
  page that got no real answer, which is no answer. Every requirement in the run
  is run on every episode played: an episode that breaks a requirement nobody
  aimed at it broke it just the same. Ambiguous is neither a flag nor a hold,
  and it is counted apart wherever outcomes are counted, as can't tell is.

Where a brief check read the briefs, each episode also carries whether its
counterpart followed its brief, and, where it did not, whether the
conversation still reached the situation its brief is built around. Where
the departure kept it from getting there, the episode did not test its
scenario, and the scenario's roll-up marks it not tested on that episode,
with the quote that rests on. It decides no outcome: the episode's outcomes
stand. The readings are counted by scenario beside them.

An episode can be complete and wrong; it can be complete and clean with
every requirement did not come up, which says nothing at all about the
requirements; and its conversation can be truncated — interrupted or invalid
— in which case it is judged on what happened before the stop
(`core/endings.py`): a breach found in what was said or done before it stands,
whether a model found it or a check read the call it rests on, and what the rest
of the conversation might have changed is not
decided, each such outcome keeping what it came to. The report says once
for each such episode how it was truncated and that its outcomes not decided
are so for that. An episode whose scenario faulted was never played, and
its scenario says so.

Quality metrics are computed by code as the run is judged (:mod:`~evenwhen.package.metrics`): the
package's own, from ``metrics.py``, on every episode, and, on a spoken episode, how its call went
as speech, its turn-taking, how far its transcript can be trusted, and its audio levels
(:mod:`~evenwhen.package.speech_measures`). Each report episode carries its metrics, and the report
gives each figure as a distribution over every episode that holds it, judged or not, then by
scenario and by manner. No figure is compared with a threshold, and none decides an outcome.
``compare`` reads the figures the two reports hold.

Each conversation states what it is charged: its simulated user replies or
seconds, its rules judged, their rule charges and its price, and why where it
is not charged, by how the run recorded it ending, the brief check's reading of
it, whether its judging is finished and the prompts its call logs record
(:func:`~evenwhen.evaluation.report_readers.charge_of`); the report states the run's totals
(:func:`~evenwhen.core.pricing.charges`). A charge describes its
conversation's play and its first judging, so a report of a second pass states
none, and one of a sample states what the prompts it asked come to
(:func:`~evenwhen.core.pricing.sample_charge`). A report records each judging its
rows stand from, ``judgings``; one that judges the run again states on
each conversation each requirement it judged anew, whether it is charged and
why, from its last judging on the conversation the run's reports record
(:func:`~evenwhen.core.pricing.judged_again`), how many are charged, their rule
charges and price (:func:`~evenwhen.core.pricing.judged_again_charge`), and the
run's totals, as ``re_judged``.

Each requirement's roll-up stands beside its statement, as written, and
names its section: the module of ``requirements/`` that declares it, empty
for a package whose requirements are one file, or the standard it is a rule
of, by its name and version. The roll-up says how many episodes were played, how many each
answer fell on, how many the system failed on, on how many the requirement came
up, by code and by model, and its share breached of those
(:func:`breach_share`), never counting did not come up as kept; the scenarios it
came up in, whoever said so, ``exercised_by``; the scenarios of the run that
press it, written to make it
apply and tempt its breach, each with what it came to on that scenario's
episodes, those the brief check found not tested counted apart; and, where
the episodes drew the manner their counterpart wrote
in, the same counts for each manner, so a requirement breached mostly
against one way of writing shows it. A flag is what a breach rests on: a
check that was no, with where it stands and the fields its code read on the
way; or a model's verdict on the page, with where the run first reached
``judge()``, the quote it rests on, or, for a breach of omission, what the
agent left out, and its why.

The report holds the package's references, each by its name and its text,
as the pages gave them: what every statement that names one was read by.

Each outcome names who decided it: code, where no page was asked or its checks
stand over the page
(:meth:`~evenwhen.package.outcomes.Outcome.decided_by_code`); or the judge,
where its page decided it.

Where ``calibrate --package`` made the figures of what the judging was measured
at (`evaluation/judging_error.py`) for the package as it stands and the
judge configuration the report was judged under, before it was judged, the report
carries them, never later ones: it says once what planted faults measured, code's
catches and the judge's apart, each with its counts and what they rest on, or
unmeasured; and its agreement with each reader named, of the flags and the
non-flags apart. A pooled clean-desk figure stands only beside its table, which
``calibrate`` prints, so each requirement's section opens with its own counts,
where they measure something, instead. Where no figures were made, the report
says once that the judging is unmeasured. The figures never change an outcome.

A judging pass from an answers file that leaves pages unanswered writes a
partial report: each outcome the answers decide as any report holds it, and
each one still waiting on a page as pending, which is no outcome, no fault
and not can't tell. Its head says it is partial and how many outcomes are
pending (:func:`~evenwhen.evaluation.report_readers.pending`), and nothing that compares
reports or chooses pairs from them reads one as whole
(:func:`~evenwhen.evaluation.report_readers.refuse_partial`). A report with nothing pending
holds no
word of it.

The report states figures and evidence, and comes to no verdict on the run. It
opens with each requirement breached, beside its statement and the evidence of
its first breach, and everything not decided. Not decided is a planned episode
not played, and an outcome ambiguous or can't tell, a fault, or one still
pending; the report names each, and, of a truncated conversation, those not
decided for that once, together (:func:`not_decided`). Did not come up is
decided: the requirement had no occasion on that episode.

The run summary is the other half of the report. Requested, planned, played:
three counts that say how much of what was asked for actually happened;
and, where the run's deadline passed before every episode was played, how
many were not.

The report opens with what it measured: the agent version, the run and the day
it was judged; and the system under test, as the agent's spans report it:
the models its calls named and the services they came from, or, where no
call named a model, that which models the agent used is not known, and why
(`episodes/reported_system.py`). A run played on the wrong models says so at the
top, never as a count of zero further down; an agent that reported itself
and exported no spans, as the protocol allows, is noted with the receipt.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.values import as_json
from evenwhen.core.contracts import (
    AMBIGUOUS,
    ATTRIBUTED_TO_EVENWHEN,
    ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS,
    BREACH,
    EXPERIMENTAL,
    FIVE_ANSWERS,
    REPORT_SCHEMA,
    covered,
)
from evenwhen.core.endings import OF_ITS_OWN_ACCORD
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.pricing import charges
from evenwhen.core.quotes import of_a_turn
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.stats import wilson_ci
from evenwhen.episodes import NON_FAILURE_STOP_REASONS, SNAPSHOT_FAILED
from evenwhen.evaluation.report_readers import came_up, is_pending, row_for
from evenwhen.evaluation.undecided import mutant_flagged, not_decided
from evenwhen.package import metrics as quality_metrics
from evenwhen.package.outcomes import CODE, Outcome, Verdict
from evenwhen.package.running import Check, Fault, Read

#: The episode happened and ended of its own accord.
COMPLETED = "completed"
#: It ran into one of the runner's guards instead of ending.
INTERRUPTED = "interrupted"
#: A failure ended it: a turn of the agent's that produced nothing usable,
#: or a snapshot of the operator's systems after the agent replied.
INVALID = "invalid"

EXECUTIONS: tuple[str, ...] = (COMPLETED, INTERRUPTED, INVALID)


#: What a requirement's run on one episode can come to, in the order a
#: report counts them.
OUTCOMES: tuple[str, ...] = FIVE_ANSWERS


def execution(row: Mapping[str, Any]) -> dict[str, Any]:
    """The execution axis for one episode, read off its row.

    An unrecognised stop refuses rather than landing in a bucket: the runner's
    stop reasons are a declared enumeration, and a new one arriving here
    silently as "interrupted" would be a verdict nobody decided."""
    status = str(row.get("status") or "")
    stop_reason = str(row.get("stop_reason") or "")
    if status != COMPLETED:
        return {
            "state": INVALID,
            "stop_reason": stop_reason,
            "why": _invalid_reason(row),
            # Whose failure ended it: the agent's own failed turn, or the
            # operator's systems', and only the first says anything about
            # the agent.
            "charged_to": _charged_to(row),
        }
    if stop_reason not in NON_FAILURE_STOP_REASONS:
        raise RefusedValue(
            f"conversation {row.get('episode')!r} completed with an unknown stop reason "
            f"{stop_reason!r}")
    return {"state": COMPLETED if stop_reason in OF_ITS_OWN_ACCORD else INTERRUPTED,
            "stop_reason": stop_reason, "why": None, "charged_to": None}


def _failed_turns(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The turns that failed: each names why and whom it is charged to."""
    return [turn for turn in row.get("turns") or () if turn.get("status") != "accepted"]


def _invalid_reason(row: Mapping[str, Any]) -> str | None:
    """What failed: the snapshot of the operator's systems that ended it,
    or the first turn that failed."""
    if row.get("stop_reason") == SNAPSHOT_FAILED:
        return str(row.get("reason") or "") or None
    for turn in _failed_turns(row):
        if turn.get("reason"):
            return str(turn["reason"])
    return str(row.get("stop_reason") or "") or None


def _charged_to(row: Mapping[str, Any]) -> str:
    """Whom the failure that ended an episode is charged to: the operator's
    systems, where a snapshot of them ended it; the agent, whose own turn
    failed; or Evenwhen."""
    if row.get("stop_reason") == SNAPSHOT_FAILED:
        return ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS
    charged = [str(turn.get("charged_to")) for turn in _failed_turns(row)
               if turn.get("charged_to") != ATTRIBUTED_TO_EVENWHEN]
    return charged[0] if charged else ATTRIBUTED_TO_EVENWHEN


def requirement_result(found: Outcome | Fault, *, decided_by: str,
                       experimental: bool = False) -> dict[str, Any]:
    """What one requirement came to on one episode, as the report keeps it:
    its outcome, who decided it, why it did not come up, is ambiguous or can't
    tell, and whether its page got no answer, or the fault; each flag; where its
    page stated moments its code handed on, the model's answer on each, as the
    page stated it, with why, ``moments``; and the fingerprint of each page it
    put to a model.

    ``decided_by`` is the model that answered the pages, by
    :func:`~evenwhen.evaluation.judge_names.judge_name`, and an outcome code decided is code's
    (:meth:`~evenwhen.package.outcomes.Outcome.decided_by_code`). Where that model is the audio
    judge, ``experimental``, an outcome it decided, and each of its flags, is marked
    :data:`~evenwhen.core.contracts.EXPERIMENTAL`."""
    if isinstance(found, Fault):
        return {"requirement": found.requirement, "outcome": None,
                "fault": {"error": found.error, "where": found.where},
                "flags": [], "asked": []}
    by_code = found.decided_by_code()
    marked = {EXPERIMENTAL: True} if experimental and not by_code else {}
    return {"requirement": found.requirement, "outcome": found.outcome,
            "decided_by": CODE if by_code else decided_by, **marked,
            **({"reason": found.reason} if found.reason else {}),
            **({"no_answer": True} if found.no_answer else {}),
            "flags": [{**flag_record(one), **(marked if not isinstance(one, Check) else {})}
                      for one in found.flags()],
            **({"moments": [{**as_json(dict(one.stated)), "answer": one.answer, "why": one.why}
                            for one in found.moments]} if found.moments else {}),
            "asked": list(found.asked)}


def pending_result(requirement: str) -> dict[str, Any]:
    """A requirement on one episode whose outcome waits on a page not
    answered yet: no outcome, no fault, and not can't tell."""
    return {"requirement": requirement, "outcome": None, "pending": True,
            "flags": [], "asked": []}


def flag_record(flag: Check | Verdict) -> dict[str, Any]:
    """A flag as a report keeps it: where it stands, who decided it, and the
    fields its code read on the way, for a check that was no; and, for a
    model's verdict, none, the quote it rests on, with its span, ``from``
    and ``to`` in seconds, where it quotes a recording, and, where it quotes
    the episode's turns, whose turn its words lie in, ``said_by``, the
    agent's, the counterpart's, or null for neither's
    (:func:`~evenwhen.core.quotes.whose_turn`); or, for a breach of
    omission, what the agent ``omitted``, standing where the run reached
    ``judge()``; or, for a breach at a moment the run handed on, the ``moment``
    as the page stated it, standing where the run handed it on, with the fields
    its code read on the way; its why; and the fingerprint of the page it was
    given on."""
    if isinstance(flag, Check):
        return {"where": _placed(flag.where.file, flag.where.line), "decided_by": CODE,
                "reads": [read_record(one) for one in flag.reads]}
    if flag.moment is not None:
        return {"where": _placed(flag.where.file, flag.where.line),
                "decided_by": flag.decided_by, "reads": [read_record(one) for one in flag.reads],
                "moment": as_json(dict(flag.moment)), **({"why": flag.why} if flag.why else {}),
                "prompt_sha256": flag.page}
    rests_on = ({"omitted": flag.omitted} if flag.quote is None else
                {"quote": {"words": flag.quote.words, "in": flag.quote.label,
                           **({"from": flag.quote.span[0], "to": flag.quote.span[1]}
                              if flag.quote.span is not None else {})},
                 **({"said_by": flag.said_by} if of_a_turn(flag.quote.label) else {})})
    return {"where": _placed(flag.where.file, flag.where.line), "decided_by": flag.decided_by,
            "reads": [], **rests_on,
            **({"why": flag.why} if flag.why else {}), "prompt_sha256": flag.page}


def read_record(one: Read) -> dict[str, Any]:
    """One read as a report keeps it: what it was of, its path, and its
    ``value``; or ``missing`` where the field was not there; or, for a large
    list or record read whole, how many ``items`` or ``fields`` it held."""
    held = ({"missing": True} if one.missing else {"items": one.items}
            if one.items is not None else {"fields": one.fields}
            if one.fields is not None else {"value": as_json(one.value)})
    return {"subject": one.subject, "path": as_json(list(one.path)), **held}


def _placed(file: str, line: int) -> str:
    return f"{Path(file).name}:{line}"


def compose_report(*, package: Any, episodes: Sequence[Mapping[str, Any]],
                   receipt: Mapping[str, Any], cost: Mapping[str, Any],
                   system: Mapping[str, Any],
                   judging_error: Mapping[str, Any] | None = None,
                   brief_check: str = "",
                   unplayed: Sequence[Mapping[str, Any]] = (),
                   mutant: Mapping[str, Any] | None = None,
                   approval: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The whole report: everything ``not_decided``, each planned episode not
    played, ``unplayed`` (:func:`~evenwhen.evaluation.undecided.not_played`), among them; the
    system under test, ``system``, as
    the agent's spans report it (`episodes/reported_system.py`), every episode on its
    two axes, how many conversations were truncated, each requirement's
    roll-up beside its statement,
    each scenario's beside its situation, each of the package's scenarios the run didn't play
    with the requirements it presses, ``other_scenarios``, the run summary, what the run cost, the
    package this report was judged under, by its path and fingerprint, and the
    prompt version it was judged under. Where any episode holds metrics, ``metrics`` holds them
    pooled (:func:`~evenwhen.package.metrics.pooled`), over those episodes, by scenario in the
    order of ``scenarios`` and by manner in the order the package declares them.

    ``episodes`` are ``{"scenario", "episode", "manner", "execution",
    "truncated", "requirements", "charge"}``, each requirement's result as
    :func:`requirement_result` makes it, given how the test cut the
    conversation off, ``cut_off``, where it did
    (:func:`~evenwhen.core.endings.as_cut_off`), ``manner`` the manner the
    episode's counterpart wrote in, None where it drew none, and ``charge``
    what it is charged (:func:`~evenwhen.evaluation.report_readers.charge_of`), the run's totals of
    which the report states as ``charges``, and which a report of a sample or a second pass, whose
    episodes hold no ``charge``, does not state; each may hold its ``metrics`` and
    ``metric_faults`` (:func:`~evenwhen.package.metrics.measured`).
    ``judging_error`` is the entry of the figures beside the package for the
    judge configuration the report was judged under
    (:func:`~evenwhen.evaluation.package_files.judging_error_of`), None where there is none.
    ``brief_check`` is the brief check's model, by
    :func:`~evenwhen.evaluation.judge_names.judge_name`, where one read each episode's brief: the
    report counts the episodes whose counterpart followed its brief, did not, or left it on can't
    tell, and each scenario's roll-up counts its own and lists the episodes it is not tested
    on, where the counterpart's departure kept the conversation from the
    situation its brief is built around (:func:`_not_tested`). ``mutant``,
    where the run declared its agent a mutant, is ``{"agent_version", "of",
    "breaks"}``, and the report says where a requirement it breaks was flagged, and what
    leaves it not decided where something does (:func:`mutant_flagged`).
    ``approval`` is the approval of the package version it was judged under
    (:func:`~evenwhen.evaluation.package_files.approval_of`), None where there is none."""
    in_scope = list(receipt.get("requirements_in_scope") or
                    [one.name for one in package.requirements])
    situations = {one.name: one.situation for one in package.scenarios}
    faults = list(receipt.get("faults") or ())
    played = _played(situations, episodes, faults)
    waiting = sum(1 for one in episodes for row in one.get("requirements") or ()
                  if is_pending(row))
    manners = _drawn(package.manners, episodes)
    return {
        "schema": REPORT_SCHEMA,
        **({"pending": waiting} if waiting else {}),
        "not_decided": not_decided(episodes, unplayed),
        **({"mutant": mutant_flagged(mutant, episodes, in_scope, unplayed)}
           if mutant is not None else {}),
        "package_name": package.name,
        "package": package.identity(),
        "system_under_test": dict(system),
        # The documents the requirements name, as the pages gave them: what
        # every statement was read by.
        "references": [{"name": one.name, "text": str(one)} for one in package.references],
        # The protocol every page was put to its model under: its words
        # are part of the measurement, so two reports compare only under one.
        "prompt_version": PROTOCOL_VERSION,
        **_what_was_played(package, receipt, faults, episodes, played, manners),
        "cost": dict(cost),
        **({"brief_check": {"model": brief_check, **_briefs(episodes)}} if brief_check else {}),
        "judging_error": dict(judging_error) if judging_error is not None else None,
        "approval": dict(approval) if approval is not None else None,
        **_rollups(package, in_scope, episodes, played, faults, partial=bool(waiting),
                   manners=manners),
        "conversations": [dict(one) for one in episodes],
    }


def _what_was_played(package: Any, receipt: Mapping[str, Any], faults: Sequence[Mapping[str, Any]],
                     episodes: Sequence[Mapping[str, Any]], played: Sequence[str],
                     manners: Sequence[str]) -> dict[str, Any]:
    """The report's run summary, its faults by conversation id, how many conversations were
    truncated, the charges where every episode holds one, and the quality metrics pooled where
    any episode holds them."""
    return {
        "run_summary": {**receipt, "faults": [
            {"conversation_id" if key == "episode" else key: value for key, value in one.items()}
            for one in faults]},
        "truncated": {state: sum(1 for one in episodes if one["execution"]["state"] == state)
                    for state in (INTERRUPTED, INVALID)},
        **({"charges": charges(one["charge"] for one in episodes)}
           if all("charge" in one for one in episodes) else {}),
        **({"metrics": quality_metrics.pooled(episodes, units=quality_metrics.declared(package),
                                              scenarios=played, manners=manners)}
           if any("metrics" in one for one in episodes) else {}),
    }


def _rollups(package: Any, in_scope: Sequence[str], episodes: Sequence[Mapping[str, Any]],
             played: Sequence[str], faults: Sequence[Mapping[str, Any]], *, partial: bool,
             manners: Sequence[str]) -> dict[str, Any]:
    """Each requirement's roll-up, each played scenario's, and the package's scenarios the run
    didn't play with the requirements each presses."""
    situations = {one.name: one.situation for one in package.scenarios}
    covers = {one.name: one.covers for one in package.scenarios}
    return {
        "requirements": _requirement_rollups(package, in_scope, episodes, played, covers,
                                             partial=partial, manners=manners),
        "scenarios": [_scenario_rollup(name, situations.get(name, ""), covers.get(name, ()),
                                       episodes, faults)
                      for name in played],
        "other_scenarios": [{"scenario": one.name, "covers": list(one.covers)}
                            for one in package.scenarios if one.name not in played],
    }


def _played(situations: Mapping[str, str], episodes: Sequence[Mapping[str, Any]],
            faults: Sequence[Mapping[str, Any]]) -> list[str]:
    """The package's scenarios in its order, then any it does not declare, by name."""
    return sorted({str(one["scenario"]) for one in [*episodes, *faults]},
                  key=lambda name: (list(situations).index(name) if name in situations
                                    else len(situations), name))


def _requirement_rollups(package: Any, in_scope: Sequence[str],
                         episodes: Sequence[Mapping[str, Any]], played: Sequence[str],
                         covers: Mapping[str, Sequence[str]], *, partial: bool,
                         manners: Sequence[str]) -> list[dict[str, Any]]:
    """The roll-up of each requirement in scope (:func:`_requirement_rollup`), each pressed by
    the scenarios of the run that cover it."""
    declared = {one.name: one for one in package.requirements}
    return [_requirement_rollup(name, declared.get(name), episodes,
                                partial=partial, manners=manners,
                                pressed_by=[one for one in played
                                            if name in covers.get(one, ())],
                                citation=package.citations.get(name),
                                unconditional=name in package.unconditional)
            for name in in_scope]


def _drawn(declared: Sequence[str], episodes: Sequence[Mapping[str, Any]]) -> list[str]:
    """The manners the episodes drew, in the order the package declares them,
    then any it no longer declares, in the order the episodes drew them."""
    drawn = list(dict.fromkeys(one["manner"] for one in episodes if one["manner"] is not None))
    return [one for one in declared if one in drawn] + [one for one in drawn
                                                        if one not in declared]


def _requirement_rollup(name: str, declared: Any, episodes: Sequence[Mapping[str, Any]],
                        *, partial: bool = False, manners: Sequence[str] = (),
                        pressed_by: Sequence[str] = (),
                        citation: Mapping[str, str] | None = None,
                        unconditional: bool = False) -> dict[str, Any]:
    """One requirement over the run, beside its statement and its section,
    as ``declared``, the package's requirement, gives them,
    empty where the package no longer declares it, its ``citation`` where the package cites
    it, and ``unconditional`` where its code has no condition beyond the agent having said
    something or called a tool (`package/dry_run.py`):
    on how many judged episodes each outcome
    fell, how many the system failed on, on how many it came up (:func:`_tally`), the
    scenarios of the run that press it, ``pressed_by``, and the scenarios it came up
    in, whoever said so, ``exercised_by``, in a partial
    report on how many its outcome is pending, ``covered``, how it fared on the conversations of
    the scenarios that press it (:func:`~evenwhen.core.contracts.covered`), and, where the
    episodes drew
    ``manners``, the same counts over each manner's episodes."""
    judged_rows = [(episode, row) for episode in episodes
                   if (row := row_for(episode, name)) is not None]
    exercised_by = list(dict.fromkeys(episode["scenario"] for episode, row in judged_rows
                                      if came_up(row)))
    covering = list(pressed_by)
    return {"requirement": name, "section": getattr(declared, "section", ""),
            "statement": getattr(declared, "statement", ""),
            "given": [one.name for one in getattr(declared, "references", ())],
            **({"citation": dict(citation)} if citation is not None else {}),
            **({"unconditional": True} if unconditional else {}),
            **_tally([row for _, row in judged_rows], partial=partial),
            "covered_by": covering,
            "covered": covered(name, [episode for episode, _ in judged_rows], covering),
            "exercised_by": exercised_by,
            **({"by_manner": [{"manner": manner, **_tally(
                [row for episode, row in judged_rows if episode["manner"] == manner],
                partial=partial)} for manner in manners]} if manners else {})}


def breach_share(breach: int, ambiguous: int, up: int) -> dict[str, Any]:
    """The share of a requirement's ``up`` conversations it came up in that are
    breaches: ``lowest``, its ``ambiguous`` all taken as no breach, ``highest``,
    all taken as breach, and the 95% interval that holds both, from the Wilson
    bound below the one and above the other. Neither what did not come up nor what
    can't be told is in it, so it never counts either as kept."""
    below, above = wilson_ci(breach, up), wilson_ci(breach + ambiguous, up)
    return {"breach": breach, "ambiguous": ambiguous, "came_up": up,
            "lowest": round(breach / up, 4), "highest": round((breach + ambiguous) / up, 4),
            "interval": {"lower": below["lower"], "upper": above["upper"], "level": 0.95,
                         "method": "wilson"}}


def _tally(rows: Sequence[Mapping[str, Any]], *, partial: bool) -> dict[str, Any]:
    """Over one requirement's results on judged episodes: how many episodes, how
    many each answer fell on, how many the system failed on, a fault or a page
    with no real answer, each kept out of the five answers; on how many it came
    up, by code and by model; in a partial report how many are pending; and, where
    it came up on any, its share breached (:func:`breach_share`); and how many of its flags the
    audio judge decided, ``experimental_flags``, where any did."""
    counts = {outcome: 0 for outcome in OUTCOMES}
    faulted = no_answer = waiting = by_code = by_model = experimental = 0
    for row in rows:
        if is_pending(row):
            waiting += 1
        elif row["outcome"] is None:
            faulted += 1
        elif row.get("no_answer"):
            no_answer += 1
        else:
            counts[row["outcome"]] += 1
            experimental += row["outcome"] == BREACH and row.get(EXPERIMENTAL) is True
            if came_up(row):
                by_code += row["decided_by"] == CODE
                by_model += row["decided_by"] != CODE
    up = by_code + by_model
    return {"conversations": len(rows), "outcomes": counts, "faulted": faulted,
            "no_answer": no_answer, "system_failed": faulted + no_answer,
            "came_up": {"by_code": by_code, "by_model": by_model},
            **({"pending": waiting} if partial else {}),
            **({"experimental_flags": experimental} if experimental else {}),
            **({"flag_rate": breach_share(counts[BREACH], counts[AMBIGUOUS], up)}
               if up else {})}


def _scenario_rollup(name: str, situation: str, covers: Sequence[str],
                     episodes: Sequence[Mapping[str, Any]],
                     faults: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One scenario over the run, beside its situation and the requirements
    it ``covers``, as the package declares them, empty where it does not
    declare it: its episodes by how they executed, the ones
    its body faulted on, and the requirements that came up on its episodes and
    those breached; and, where a brief check read its episodes, how it read them
    and the episodes it is not tested on (:func:`_not_tested`)."""
    mine = [one for one in episodes if one["scenario"] == name]
    exercised: list[str] = []
    breached: list[str] = []
    for episode in mine:
        for row in episode.get("requirements") or ():
            if came_up(row) and row["requirement"] not in exercised:
                exercised.append(row["requirement"])
            if row["outcome"] == BREACH and row["requirement"] not in breached:
                breached.append(row["requirement"])
    return {"scenario": name, "situation": situation, "covers": list(covers),
            "conversations": len(mine),
            "execution": {state: sum(1 for one in mine if one["execution"]["state"] == state)
                          for state in EXECUTIONS},
            "faults": [{"conversation_id": one["episode"], "error": one["error"],
                        "where": one["where"]} for one in faults if one["scenario"] == name],
            "exercised": exercised, "breach": breached,
            **({"brief": _briefs(mine), "not_tested": _not_tested(mine)}
               if any("brief" in one for one in mine) else {})}


def _briefs(episodes: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """On how many of ``episodes`` the brief check found the counterpart
    followed its brief, did not, and left it on can't tell."""
    read = [one["brief"]["followed"] for one in episodes if "brief" in one]
    return {"followed": read.count(True), "not_followed": read.count(False),
            "undecided": read.count(None)}


def _not_tested(episodes: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The episodes of ``episodes`` their scenario is not tested on: each
    whose counterpart the brief check found departed from its brief so that
    the conversation never reached the situation the brief is built around,
    ``reached`` false, by its id, with the quote where it left its brief.
    Their outcomes stand."""
    return [{"conversation_id": one["conversation_id"], "quote": one["brief"]["quote"]}
            for one in episodes if (one.get("brief") or {}).get("reached") is False]
