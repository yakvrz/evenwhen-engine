"""The pairs the reports of one judge configuration hold, as the score counts them
(:class:`Held`): each pair of a fault, a rule it lists and a conversation, with whether the
fault triggered on it; each pair on a rule a fault doesn't list; and each pair of the clean desk.

**A pair is held once.** A pair is a conversation, by its content digest, and a
requirement. Where two reports of one judge configuration hold the same pair the score is
refused, naming the two runs (:class:`HeldTwice`): which verdict it counted would
rest on the order the runs are named in, and a run set aside would leave its pair
standing in the other. Two runs of one conversation are scored apart, and ``compare
--reliability`` says how far they agree. Episodes of one report that came to one
conversation are that conversation, counted once.

Each pair of a fault's rule is also a row of the file ``calibrate --triggered`` reads
(:func:`triggered_rows`).
"""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import BREACH, EXPERIMENTAL
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.digests import conversation_digest, report_requirements
from evenwhen.evaluation.fault_triggers import (
    AS_JSON,
    FIRED,
    MARKED,
    NOT_FIRED,
    NOT_MARKED,
    UNKNOWN,
    fault_marks,
)
from evenwhen.evaluation.judge_setup import setup_key, setup_of
from evenwhen.evaluation.judged_pairs import JudgedPair, verdict_of
from evenwhen.evaluation.readings import Answers, reader_came_to
from evenwhen.evaluation.report_readers import came_up
from evenwhen.evaluation.report_text import setup_name
from evenwhen.evaluation.run_conversations import conversations_of
from evenwhen.package.outcomes import CODE


def _has_spans(row: Mapping[str, Any]) -> bool:
    """Whether any span of the agent's reached one conversation, ``row`` its episode row."""
    return any(turn.get("spans") for turn in row.get("turns") or ())


class HeldTwice(RefusedValue):
    """Two reports of one judge configuration hold one conversation and requirement."""


def held_twice(first: str | Path, second: str | Path, conversation: str, requirement: str,
               report: Mapping[str, Any]) -> HeldTwice:
    """The refusal of the runs ``first`` and ``second``, whose reports of one judging
    setup both hold one pair, saying how to keep the score and the comparison apart."""
    held = (f"{first} and {second} were judged under the same judge configuration, "
            f"{setup_name(setup_of(report))}, and both have conversation {conversation[:12]} on "
            f"rule {requirement}, so the score would depend on the order of the runs")
    return HeldTwice(f"{held}. Calibrate each separately; a reliability comparison of the two "
                     "shows how far they agree",
                     f". Run `calibrate` on each separately. `evenwhen compare --reliability "
                     f"{first} {second}` shows how far they agree", cli_statement=held)


def _answer(row: Mapping[str, Any]) -> tuple[str, str]:
    """What a report's row came to, as the scorer counts it, and who decided it:
    one of the five answers, or :data:`~evenwhen.evaluation.readings.SYSTEM_FAILED`,
    by code or by a model."""
    return verdict_of(row), CODE if row.get("decided_by") == CODE else "model"


def _flag_kind(row: Mapping[str, Any]) -> str | None:
    """What a model's flag rests on: a quote, an omission, or a moment the rule's code
    found; None for a flag of code's, and for no flag."""
    for flag in row.get("flags") or ():
        if flag.get("decided_by") != CODE:
            return next(kind for kind in ("quote", "moment", "omission")
                        if kind in flag or kind == "omission")
    return None


class Held:
    """What the reports of one judge configuration hold, by what it is of: each pair of
    a fault, a rule it lists and a conversation; each flag and pair on a rule a
    fault doesn't list; and each pair of the clean desk. A pair another report
    holds is refused (:func:`held_twice`). Each pair says what the reader ``kept_by`` came to
    on it, of its ``answers``, where one is named."""

    def __init__(self, kept_by: str | None = None, answers: Answers | None = None) -> None:
        self.kept_by, self.answers = kept_by, answers
        self.faults: dict[str, dict[str, Any]] = {}
        self.planted: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.other: dict[tuple[str, str], dict[str, Any]] = {}
        self.clean: dict[tuple[str, str], dict[str, Any]] = {}
        self.conversations: set[str] = set()
        self.held_by: dict[tuple[str, str], Path] = {}
        self.judged_again: dict[tuple[str, str], dict[str, int]] = {}
        self.reports: list[Mapping[str, Any]] = []

    def add(self, run_id: str, run: Path, report: Mapping[str, Any],
            firing: Mapping[tuple[str, str], Mapping[str, Any]]) -> None:
        """Hold the pairs of one report of the run ``run``. On a fault's rule, whether the fault
        triggered is what ``firing`` says where it has a row, and otherwise what the mutant's
        marks say (:meth:`_triggering`)."""
        self.reports.append(report)
        episodes = conversations_of(run)
        digests = {episode: conversation_digest(held.row, held.snapshots)
                   for episode, held in episodes.items()}
        requirements = report_requirements(report)
        mutant = report.get("mutant")
        covers = {one["scenario"]: set(one.get("covers") or ())
                   for one in report.get("scenarios") or ()}
        if mutant is not None:
            breaks = list(mutant["breaks"])
            marks = {episode: fault_marks(run, held.row, breaks)
                     for episode, held in episodes.items()}
            marked = set().union(*(one for one in marks.values() if one))
            spanned = {episode for episode, held in episodes.items() if _has_spans(held.row)}
            fault = self.faults.setdefault(mutant["agent_version"], {
                "agent_version": mutant["agent_version"], "of": mutant["of"],
                "breaks": breaks, "runs": [], "not_played": 0})
            this_run = {"run": str(run), "run_id": run_id,
                        "marked": [name for name in breaks if name in marked],
                        "with_spans": len(spanned)}
            fault["runs"].append(this_run)
            fault["not_played"] += mutant["not_played"]
            self._note_judged_again(mutant, report)
            left_unknown: set[str] = set()
        pairs_here: set[tuple[str, str]] = set()
        for episode in report["conversations"]:
            digest, scenario = digests[str(episode["conversation_id"])], episode["scenario"]
            if mutant is None:
                self.conversations.add(digest)
            for row in episode.get("requirements") or ():
                if row.get("pending"):
                    continue
                name = row["requirement"]
                if (digest, name) in self.held_by:
                    raise held_twice(self.held_by[digest, name], run, digest, name, report)
                pairs_here.add((digest, name))
                answer, by = _answer(row)
                experimental = row.get(EXPERIMENTAL) is True
                pair = {"conversation": digest, "requirement": name, "scenario": scenario,
                        "answer": answer, "by": by, "came_up": came_up(row),
                        "kind": _flag_kind(row), "run_id": run_id,
                        "conversation_id": episode["conversation_id"],
                        "experimental": experimental,
                        "read_again": None if experimental else reader_came_to(
                            JudgedPair(digest, requirements.get(name, ""), row, episode),
                            self.answers)}
                if mutant is None:
                    self.clean.setdefault((digest, name), {
                        **pair, "covered": name in covers.get(scenario, ())})
                elif name in breaks:
                    episode_id = str(episode["conversation_id"])
                    said = self._triggering(firing.get((digest, name)), name,
                                            marks.get(episode_id), marked,
                                            episode_id in spanned)
                    if said["triggered"] == UNKNOWN:
                        left_unknown.add(name)
                    self.planted.setdefault((mutant["agent_version"], name, digest), {
                        **pair, "agent_version": mutant["agent_version"], "run": str(run),
                        "triggered": said["triggered"],
                        "read_from": said["read_from"]})
                else:
                    self.other.setdefault((digest, name), pair)
        if mutant is not None:
            this_run["not_marked"] = [name for name in breaks
                                      if name not in marked and name in left_unknown]
        self.held_by.update(dict.fromkeys(pairs_here, run))

    @staticmethod
    def _triggering(said: Mapping[str, Any] | None, name: str, here: set[str] | None,
                    marked: Collection[str], spanned: bool) -> Mapping[str, Any]:
        """Whether a fault triggered on the rule ``name`` and one conversation: what the
        ``--triggered`` row ``said`` says, where there is one, a null row saying unknown, since
        its reader could not tell and the mark says only that the changed code ran; else
        triggered where the conversation's marks, ``here``, name the rule; not triggered where
        they don't, a span reached the conversation, and another conversation of the run,
        ``marked``, does name it, since the mark covers the changed code; and unknown
        otherwise."""
        if said is not None:
            return said
        if here and name in here:
            return {"triggered": FIRED, "read_from": MARKED}
        if name in marked and spanned:
            return {"triggered": NOT_FIRED, "read_from": NOT_MARKED}
        return {"triggered": UNKNOWN, "read_from": None}

    def _note_judged_again(self, mutant: Mapping[str, Any], report: Mapping[str, Any]) -> None:
        """Where ``report`` of a fault's run was written over an earlier one: how many flags each
        rule the fault lists and its last judging judged lost and gained from it."""
        changed = report.get("changed")
        if changed is None:
            return
        judged = (report.get("judgings") or [{}])[-1].get("requirements") or ()
        for name in set(judged) & set(mutant["breaks"]):
            tally = self.judged_again.setdefault((mutant["agent_version"], name),
                                                  {"lost": 0, "gained": 0})
            for one in changed["outcomes"]:
                was, now = (one[side]["outcome"] == BREACH for side in ("before", "after"))
                if one["requirement"] == name and was != now:
                    tally["lost" if was else "gained"] += 1


def by_setup(judged: Sequence[tuple[str, Path, Mapping[str, Any]]]
              ) -> list[tuple[Any, list[tuple[str, Path, Mapping[str, Any]]]]]:
    """The reports ``judged``, each ``(run_id, its directory, a whole report)``, grouped by the
    judge configuration each was judged under, each group ``(that setup, its reports)``, in the
    order they first come."""
    setups: dict[tuple[Any, ...], tuple[Any, list[tuple[str, Path, Mapping[str, Any]]]]] = {}
    for one in judged:
        setup = setup_of(one[2])
        setups.setdefault(setup_key(setup), (setup, []))[1].append(one)
    return list(setups.values())


def triggered_rows(judged: Sequence[tuple[str, Path, Mapping[str, Any]]],
                   firing: Mapping[tuple[str, str], Mapping[str, Any]] | None = None
                   ) -> list[dict[str, Any]]:
    """Each pair of a fault's rule and a conversation the reports ``judged`` hold, once, as a
    row of the file ``--triggered`` reads (:func:`~evenwhen.evaluation.fault_triggers.firing_rows`):
    ``triggered`` as ``firing`` and the mutant's marks settle it, null where neither does, with
    the ``run``, ``conversation_id`` and ``scenario`` to find the conversation by, in the order
    the reports hold them."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for _, reports in by_setup(judged):
        held = Held()
        for run_id, run, report in reports:
            held.add(run_id, run, report, firing or {})
        for pair in held.planted.values():
            rows.setdefault((pair["conversation"], pair["requirement"]), {
                "conversation": pair["conversation"], "requirement": pair["requirement"],
                "triggered": AS_JSON[pair["triggered"]], "read_from": pair["read_from"],
                "run": pair["run"], "conversation_id": str(pair["conversation_id"]),
                "scenario": pair["scenario"]})
    return list(rows.values())
