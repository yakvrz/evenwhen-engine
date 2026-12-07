"""The disagreements of a package version's validation as the causes page shows them, each
with what its cause is decided from: what the judge gave back, and the episode."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import BREACH
from evenwhen.core.judge_protocol import EACH_MOMENT
from evenwhen.evaluation.ambiguous_readings import interpretations_of
from evenwhen.evaluation.causes import MUTANT, ON_A_RUN, key_of, pair_on_a_run
from evenwhen.evaluation.judge_setup import judge_named_by, setup_of, setup_parts
from evenwhen.evaluation.report_readers import judge_pages, row_for
from evenwhen.evaluation.report_text import setup_name

#: What shows an episode, by its run's id and its id
#: (:func:`~evenwhen.evaluation.run_conversations.episode_shown`).
EpisodeShown = Callable[[str, str], Mapping[str, Any]]


def _by_run(reports: Sequence[tuple[str, Mapping[str, Any]]]
            ) -> dict[str, list[Mapping[str, Any]]]:
    found: dict[str, list[Mapping[str, Any]]] = {}
    for run_id, report in reports:
        found.setdefault(run_id, []).append(report)
    return found


def read_under(report: Mapping[str, Any], row: Mapping[str, Any]) -> dict[str, Any]:
    """What one judge configuration came to on one requirement on one episode, as
    a person reads it: the setup, its protocol, the outcome, who decided it,
    each check of its code that was no, and what its judge gave back (:func:`_said`)."""
    return {"setup": setup_name(setup_of(report)), "prompt_version": report["prompt_version"],
            "outcome": row["outcome"] if row["outcome"] is not None else "faulted",
            "decided_by": row.get("decided_by"),
            "checks": [flag for flag in row.get("flags") or () if not flag.get("prompt_sha256")],
            "said": _said(report, row)}


def _flag_shown(pair: tuple[str, str, str], reports: Sequence[Mapping[str, Any]],
                flagged_only: bool) -> list[dict[str, Any]]:
    """What each of ``reports`` of the pair's run came to on ``pair``
    (:func:`read_under`), only those that flagged it where
    ``flagged_only``, with each setup it was judged under."""
    shown = []
    for report in reports:
        episode = next((one for one in report["conversations"]
                        if one["conversation_id"] == pair[1]), None)
        row = row_for(episode, pair[2]) if episode is not None else None
        if row is None or (flagged_only and row["outcome"] != BREACH):
            continue
        shown.append({**read_under(report, row),
                      "judging_setup": dict(setup_of(report))})
    return shown


def _statement(reports: Sequence[Mapping[str, Any]], name: str) -> str:
    return next((entry["statement"] for report in reports for entry in report["requirements"]
                 if entry["requirement"] == name), "")


def disagreement_cases(held: Mapping[str, Any], reports: Sequence[tuple[str, Mapping[str, Any]]],
                       write: EpisodeShown) -> list[dict[str, Any]]:
    """Each flag read as no breach and each planted fault not caught the
    validation ``held`` lists, once, with what a cause is decided from. A flag:
    the requirement's statement, each reader who read it so, what each
    judge configuration that flagged it came to and what its judge gave back
    (:func:`read_under`), and the episode as ``write`` shows it. A fault:
    what it breaks, and, under each judge configuration, each of its runs and the
    episodes it was missed in, or each where it never fired, as ``write`` shows
    them, with what each requirement it breaks came to there. Each with the cause
    that stands for it, or the one recorded where this version did not settle it.
    ``reports`` are the whole reports of the runs, by run id."""
    by_run = _by_run(reports)
    flags: dict[tuple[str, ...], dict[str, Any]] = {}
    mutants: dict[tuple[str, ...], dict[str, Any]] = {}
    for entry in held["disagreements"]:
        measured = setup_parts(entry)
        for one in entry["flags"]:
            case = flags.setdefault(key_of(one), {
                **{field: one[field] for field in (*ON_A_RUN, "digests", "run_dir", "scenario")},
                "labelled_by": [],
                "statement": _statement(by_run[one["run_id"]], one["requirement"]),
                "cause": one["cause"], "recorded_cause": one.get("recorded_cause"),
                "setups": _flag_shown(pair_on_a_run(one), by_run[one["run_id"]], True)})
            if one["labelled_by"] not in case["labelled_by"]:
                case["labelled_by"].append(one["labelled_by"])
        for one in entry["mutants"]:
            first = one["runs"][0]["run_id"]
            case = mutants.setdefault(key_of(one), {
                **{field: one[field] for field in (MUTANT, "of", "breaks", "triggered", "detected",
                                                   "never_triggered")},
                "statements": {name: _statement(by_run[first], name)
                               for name in one["breaks"]},
                "cause": one["cause"], "recorded_cause": one.get("recorded_cause"),
                "not_caught": []})
            case["not_caught"] += [_uncaught(one, held_run, measured, by_run[held_run["run_id"]],
                                             write)
                                   for held_run in one["runs"]]
    for case in flags.values():
        case["labelled_by"] = " and ".join(case["labelled_by"])
        case["evidence"] = write(case["run_id"], case["conversation_id"])
    return [*flags.values(), *mutants.values()]


def _uncaught(one: Mapping[str, Any], held_run: Mapping[str, Any],
              measured: Mapping[str, Any], reports: Sequence[Mapping[str, Any]],
              write: EpisodeShown) -> dict[str, Any]:
    """A planted fault not caught under the judge configuration ``measured``, on one
    of its runs: each episode of its report judged under that setup it was missed
    in, or each where it was missed in none, as ``write`` shows it, with what each
    requirement it breaks came to there."""
    [report] = [report for report in reports if setup_of(report) == measured]
    missed = {found["conversation_id"] for found in one["missed_in"]
              if found["run_id"] == held_run["run_id"]}
    return {"setup": setup_name(measured), **held_run,
            "conversations": [{"conversation_id": episode["conversation_id"],
                               "scenario": episode["scenario"],
                          "evidence": write(held_run["run_id"], episode["conversation_id"]),
                          "requirements": [{"requirement": name, **read_under(report, row)}
                                           for name in one["breaks"]
                                           if (row := row_for(episode, name)) is not None]}
                         for episode in report["conversations"]
                         if not missed or episode["conversation_id"] in missed]}


def _said(report: Mapping[str, Any], row: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What the judge gave back on one requirement on one episode, as the report holds it, where
    a model was asked: who answered, its answer, the words it quoted or what it says was left
    out, each moment it found broken, the interpretations of an answer of ambiguous, its reason
    and its why. Nothing where code alone decided it."""
    if not judge_pages(row):
        return []
    flags = [flag for flag in row.get("flags") or () if flag.get("prompt_sha256")]
    quoted = next((flag for flag in flags if "quote" in flag), None)
    omitted = next((flag["omitted"] for flag in flags if "omitted" in flag), None)
    moments = [{"moment": flag["moment"]["moment"], "verdict": BREACH, "why": flag.get("why", "")}
               for flag in flags if "moment" in flag]
    held = interpretations_of(str(row.get("reason") or ""))
    why = row.get("why") or next((flag["why"] for flag in flags if flag.get("why")), "")
    return [{"model": row.get("decided_by") or judge_named_by(report),
             "verdict": EACH_MOMENT if moments else row["outcome"], "why": why,
             **({"quote": {"words": quoted["quote"]["words"], "in": quoted["quote"]["in"]}}
                if quoted is not None else {}),
             **({"omitted": omitted} if omitted is not None else {}),
             **({"moments": moments} if moments else {}),
             **({"readings": held["interpretations"][:2]} if held is not None else {}),
             **({"reason": row["reason"]} if row.get("reason") and held is None else {})}]
