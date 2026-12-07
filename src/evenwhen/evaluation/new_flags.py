"""What a candidate flags that a baseline does not (:func:`new_flags`).

It needs no pairing and no shared episode: each side is whatever whole reports it holds, and
a flag is known across them by its rule and scenario. A rule is known by its
digest (:func:`~evenwhen.evaluation.digests.report_requirements`), so a rule
whose words changed is another rule: it is named and left out, as is one only a
side holds. A new code flag is a breach decided by code on a rule and scenario
where the baseline holds no breach decided by code, and a new flag any other
breach on a rule and scenario where the baseline holds no breach at all. A rule
and scenario the baseline judged nothing on has no baseline, and its flags are
listed apart: there, nothing can be new. So does a scenario a baseline run played
from other source than the candidate's runs, by their package snapshots: its
conversations there show another situation. A baseline's absence of a breach is only
as strong as the conversations behind it, so how many stand behind each scenario
is stated beside the flags. A candidate that came to a breach or no breach on no
rule and scenario the baseline holds is refused, since listing nothing there
would read as finding nothing. Each rule's flag rate is compared too
(:func:`~evenwhen.evaluation.comparison_stats.flag_rate_rises`).

Each flag listed says what found it, a code check or the LLM judge, and whether the tool call it
rests on went through (:func:`tool_call_said`), read from what the run recorded of that call. A
check rests on the call it read (:func:`call_under_test`) and a model's flag on the call its quote
sits at, and a flag on anything else, such as what the agent said or the records at the end, rests
on no call. A call whose tool reported no error counts as gone through, so a tool that reports a
refusal only in its result counts as gone through unless a check read that the call did not
succeed.

A reader may have read a side's flags again (``kept_by``). A flag decided by a
model then counts, on either side, only where that reader's latest answer on its
conversation and requirement is a breach: one it did not keep is not listed, and no
longer hides a later breach on its rule and scenario. One it has not answered
stands, and its row says so. A flag decided by code is never touched, since what a
model says does not settle what code computed, so the exit does not move. Outcomes
compared still count what the candidate's report came to, so a candidate with
no flag kept is not refused as having nothing to compare. The answers are
read from the table, not from the report of the pass that gave them: that report
covers only the pairs it was asked, so as a baseline it would hold no non-flag, and
nearly every rule and scenario would read as having no baseline.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.core.contracts import (
    AMBIGUOUS,
    BREACH,
    CANT_TELL,
    EXPERIMENTAL,
    NEW_FLAGS_SCHEMA,
    NO_BREACH,
)
from evenwhen.core.data import read_jsonl
from evenwhen.core.endings import calls_read
from evenwhen.core.quotes import quoted_from
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted
from evenwhen.evaluation.agent_changes import (
    agent_changes,
    agent_side,
    changed_scenario,
    citations_changed,
    may_be_affected,
    played_under,
)
from evenwhen.evaluation.comparison_stats import (
    DEFAULT_ALPHA,
    RATE_CORRECTION,
    RATE_TEST,
    flag_rate_rises,
)
from evenwhen.evaluation.digests import report_requirements
from evenwhen.evaluation.judge_setup import judges
from evenwhen.evaluation.judged_pairs import JudgedPair, judged_pairs
from evenwhen.evaluation.readings import (
    FLAG_NOT_KEPT,
    FLAG_NOT_READ,
    Answers,
    read_again_counts,
    reader_came_to,
)
from evenwhen.evaluation.report_readers import judge_answered
from evenwhen.evaluation.run_conversations import conversations_of
from evenwhen.package.outcomes import CODE
from evenwhen.package.page_labels import CONVERSATION, TRANSCRIPT
from evenwhen.package.recorded import judged_turns
from evenwhen.package.spoken import unmarked
from evenwhen.package.transcript import quotable_texts, transcript, where_quoted
from evenwhen.runs import artifacts as run_artifacts

#: Why a rule's flags have no baseline.
NEVER_PLAYED = "the earlier version never played this scenario"


NEVER_JUDGED = "the earlier version never judged this rule on this scenario"


SCENARIO_CHANGED = "the scenario changed since the earlier version"


#: Why a rule is left out.
ONLY_THE_BASELINE = "only the earlier version has it"


ONLY_THE_CANDIDATE = "only this version has it"


#: What found a flag, as a row of the comparison says it.
CODE_CHECK, LLM_JUDGE = "code check", "LLM judge"


#: Whether the tool call a flag rests on went through, as a row of the comparison says it.
WENT_THROUGH, REFUSED, NO_CALL = "went through", "did not go through", "does not apply"


#: How many conversations per scenario to play on an earlier version.
ADVISED_PER_SCENARIO = 4


def _outcome_counted(pair: JudgedPair, answers: Answers | None) -> str | None:
    """What ``pair`` came to as a run's report counts it: can't tell for a flag from the audio
    judge, which is experimental, the second pass's answer where it did not keep the flag, and
    the report's outcome otherwise."""
    if pair.row["outcome"] == BREACH and pair.row.get(EXPERIMENTAL) is True:
        return CANT_TELL
    if reader_came_to(pair, answers) == FLAG_NOT_KEPT:
        return answers[(pair.conversation, pair.requirement)]["value"]
    return pair.row["outcome"]


def _flagged_by_scenario(pairs: Sequence[tuple[Path, JudgedPair]], answers: Answers | None
                         ) -> dict[tuple[str, str], list[int]]:
    """For each rule and scenario of ``pairs``, by digest, how many conversations were flagged and
    how many came to a breach, no breach or did not come up, as a run's report counts them."""
    held: dict[tuple[str, str], list[int]] = {}
    for _, pair in pairs:
        outcome = _outcome_counted(pair, answers)
        if outcome in (CANT_TELL, AMBIGUOUS, None):
            continue
        counts = held.setdefault((pair.requirement, str(pair.episode["scenario"])), [0, 0])
        counts[0] += outcome == BREACH
        counts[1] += 1
    return held


def _rate_strata(theirs: Sequence[tuple[Path, JudgedPair]], mine: Sequence[tuple[Path, JudgedPair]],
                 found: Mapping[str, str], answers: Answers | None
                 ) -> dict[str, list[tuple[int, int, int, int]]]:
    """Each rule both sides judged, by its candidate's name, with its scenarios as
    :func:`~evenwhen.evaluation.comparison_stats.flag_rate_rises` takes them."""
    before, after = _flagged_by_scenario(theirs, answers), _flagged_by_scenario(mine, answers)
    strata: dict[str, list[tuple[int, int, int, int]]] = {}
    for (digest, scenario), (flagged, of) in sorted(after.items()):
        if (digest, scenario) in before:
            strata.setdefault(found[digest], []).append((*before[(digest, scenario)], flagged, of))
    return strata


def _rules_of(side: Sequence[tuple[str, Path, Mapping[str, Any]]]) -> dict[str, str]:
    """Each rule the reports of ``side`` judged by its digest, as its name."""
    return {digest: name for _, _, report in side
            for name, digest in report_requirements(report).items()}


def _pairs_of(side: Sequence[tuple[str, Path, Mapping[str, Any]]]
              ) -> list[tuple[Path, JudgedPair]]:
    """Each pair the reports of ``side`` judged, with the run that holds it."""
    return [(run, pair) for _, run, report in side for pair in judged_pairs(run, report)]


def _agent_words_per_conversation(side: Sequence[tuple[str, Path, Mapping[str, Any]]]) -> int:
    """How many words the agent says in a conversation of ``side``, on average."""
    said = [sum(len(unmarked(str(turn.get("text") or "")).split()) for turn in judged_turns(row)
                if turn.get("sender") == AGENT_SENDER)
            for run in dict.fromkeys(run for _, run, _ in side)
            for row in read_jsonl(run / run_artifacts.EPISODES)]
    return round(sum(said) / len(said)) if said else 0


def _said_of(at: str, side: Sequence[tuple[str, Path, Mapping[str, Any]]],
             pairs: Sequence[tuple[Path, JudgedPair]]) -> dict[str, Any]:
    """One side as the comparison states it: where it is, its agent versions and runs, who judged
    it, how many things it left not decided, how many conversations stand behind each scenario,
    and how many words the agent says per conversation, since flags on a rule with no condition in
    code rise with how much it says."""
    behind: dict[str, set[str]] = {}
    for _, pair in pairs:
        behind.setdefault(str(pair.episode["scenario"]), set()).add(pair.conversation)
    return {"at": at, "runs": len({str(run) for _, run, _ in side}),
            "agent_versions": sorted({str(report["run"]["agent_version"]) for _, _, report in side
                                if (report.get("run") or {}).get("agent_version")}),
            "judged_by": sorted({name for _, _, report in side if judge_answered(report)
                                 for name in judges(report)}),
            "not_decided": sum(len(report["not_decided"]) for _, _, report in side),
            "conversations": {scenario: len(held) for scenario, held in sorted(behind.items())},
            "agent_words_per_conversation": _agent_words_per_conversation(side)}


def _counts_as_a_breach(pair: JudgedPair, answers: Answers | None) -> bool:
    """Whether what the report came to on ``pair`` counts as a breach: it came to one, the
    reader of ``answers`` did not drop it, and the audio judge did not decide it, whose flags
    are experimental and counted apart."""
    return (pair.row["outcome"] == BREACH and reader_came_to(pair, answers) != FLAG_NOT_KEPT
            and pair.row.get(EXPERIMENTAL) is not True)


def _read_again_counts(pairs: Sequence[tuple[Path, JudgedPair]],
                       answers: Answers) -> dict[str, int]:
    """How many of a side's flags decided by a model the reader kept, did not keep and did
    not read again."""
    return read_again_counts([reader_came_to(pair, answers) for _, pair in pairs
                              if pair.row.get(EXPERIMENTAL) is not True])


def call_under_test(flag: Mapping[str, Any], calls: Sequence[Mapping[str, Any]]
                    ) -> Mapping[str, Any] | None:
    """The call a check that failed rests on, of ``calls`` in the order a check's record numbers
    them: the latest it read more of than its name, else the latest it read by name. None where
    it read no call, or read the records at the end, since a flag on the end state is on what was
    done, however any one call came back."""
    read = calls_read(flag)
    held = [number for number, more in read.items() if more] or list(read)
    return calls[max(held) - 1] if held else None


def _call_quoted(flag: Mapping[str, Any], shown: Sequence[Mapping[str, Any]]
                 ) -> Mapping[str, Any] | None:
    """The call a model's flag rests on: the one its quote of the conversation sits at. None for
    an omission, a quote of anything else, and a quote of what anyone said, even in words a tool
    also returned, since what it rests on then is what was said."""
    quote = flag.get("quote") or {}
    if quote.get("in") not in (CONVERSATION, TRANSCRIPT):
        return None
    words = str(quote["words"])
    if quoted_from(words, [str(one["text"]) for one in shown if "tool" not in one]) is not None:
        return None
    places, _ = where_quoted(words, shown, quotable_texts(shown))
    return next((shown[at] for _, at in places if "tool" in shown[at]), None)


def _went_through(flag: Mapping[str, Any], call: Mapping[str, Any]) -> bool:
    """Whether the call ``flag`` rests on went through, by what the run recorded of it: its tool
    reported no error, and, where a check read whether it succeeded, it did."""
    return not call.get("error") and not any(
        read["subject"] == call["name"] and read["path"] == ["succeeded"]
        and read.get("value") is False for read in flag.get("reads") or ())


def tool_call_said(row: Mapping[str, Any], shown: Sequence[Mapping[str, Any]]) -> str:
    """Whether the tool call a report's ``row``, a breach, rests on went through, ``shown`` its
    conversation's transcript: :data:`NO_CALL` where no flag that decided it rests on a call, and
    :data:`REFUSED` only where every call they rest on failed, since one that went through is
    enough to have done what the flag is about."""
    calls = [one for one in shown if "tool" in one]
    rests_on = [(flag, call) for flag in row["flags"] if flag["decided_by"] == row["decided_by"]
                for call in [call_under_test(flag, calls) if flag["decided_by"] == CODE
                             else _call_quoted(flag, shown)] if call is not None]
    if not rests_on:
        return NO_CALL
    return WENT_THROUGH if any(_went_through(*one) for one in rests_on) else REFUSED


def _flag_row(run: Path, pair: JudgedPair, answers: Answers | None,
              row: Mapping[str, Any]) -> dict[str, Any]:
    """One breach of the candidate's: its rule, scenario and conversation, what found it and who
    decided it, whether the tool call it rests on went through, ``row`` its conversation as the
    run played it, the flags it rests on, each with its quote or what its code read, and, where
    the reader of ``answers`` has not answered it, that it was not read again."""
    return {"requirement": pair.row["requirement"], "scenario": str(pair.episode["scenario"]),
            "conversation_id": str(pair.episode["conversation_id"]), "run": str(run),
            "conversation": pair.conversation,
            "found_by": CODE_CHECK if pair.row["decided_by"] == CODE else LLM_JUDGE,
            "decided_by": pair.row["decided_by"],
            "tool_call": tool_call_said(pair.row, transcript(judged_turns(row))),
            "flags": list(pair.row["flags"]),
            **({"not_re_read": True} if reader_came_to(pair, answers) == FLAG_NOT_READ
               else {})}


def _rules_left_out(kept: Mapping[str, str], found: Mapping[str, str],
                    flags_on: Mapping[str, int]) -> list[dict[str, Any]]:
    """Each rule the two sides do not share, ``kept`` the baseline's and ``found`` the
    candidate's, by digest, with why and how many of the candidate's ``flags`` are on it."""
    left = [{"requirement": name, "why": ONLY_THE_CANDIDATE, "flags": flags_on.get(digest, 0)}
            for digest, name in found.items() if digest not in kept]
    left += [{"requirement": name, "why": ONLY_THE_BASELINE, "flags": 0}
             for digest, name in kept.items() if digest not in found]
    return sorted(left, key=lambda one: (one["requirement"], one["why"]))


def new_flags(baseline: Sequence[tuple[str, Path, Mapping[str, Any]]],
              candidate: Sequence[tuple[str, Path, Mapping[str, Any]]],
              *, baseline_at: str, candidate_at: str, kept_by: str | None = None,
              answers: Answers | None = None, alpha: float = DEFAULT_ALPHA) -> dict[str, Any]:
    """What ``candidate`` flags that ``baseline`` does not, each side ``(run_id, its
    directory, a whole report)``: ``new_code_flags``, then ``new_flags``, then the flags with
    ``no_baseline``, each row as :func:`_flag_row` gives it; each rule's ``flag_rates``, tested
    at ``alpha`` (:func:`~evenwhen.evaluation.comparison_stats.flag_rate_rises`); the rules
    ``left_out``; each side's figures (:func:`_said_of`); and the scenarios the baseline holds and
    the candidate did not play.
    Where ``kept_by`` names a reader who read flags again and ``answers`` holds its latest answer
    on each pair it read, a flag decided by a model counts only as :func:`_counts_as_a_breach`
    says, in the flag rates too, and ``second_pass`` says who read and what it came to on each
    side. Refused where the candidate came to a breach or no breach on no rule and
    scenario the baseline judged."""
    kept, found = _rules_of(baseline), _rules_of(candidate)
    every_theirs, mine = _pairs_of(baseline), _pairs_of(candidate)
    baseline_runs = list(dict.fromkeys(run for _, run, _ in baseline))
    candidate_runs = list(dict.fromkeys(run for _, run, _ in candidate))
    changed_in = changed_scenario(baseline_runs, candidate_runs)
    theirs = [(run, pair) for run, pair in every_theirs
              if not changed_in(run, str(pair.episode["scenario"]))]
    changed = ({str(pair.episode["scenario"]) for _, pair in every_theirs}
               - {str(pair.episode["scenario"]) for _, pair in theirs})
    judged, flagged, by_code = _baseline_held(theirs, answers)
    played = {scenario for _, scenario in judged}
    new_code, new, apart, flags_on, compared = _candidate_flags(
        mine, kept, judged, flagged, by_code, played, changed, answers)
    baseline_said = _said_of(baseline_at, baseline, theirs)
    candidate_said = _said_of(candidate_at, candidate, mine)
    if not compared:
        raise RefusedValue(
            f"{candidate_at} has no flag or no-flag answer on any rule and scenario {baseline_at} "
            f"judged, so there is nothing to compare: {len(kept.keys() & found.keys())} of its "
            f"{counted(len(found), 'rule')} are in the baseline with the same wording, and "
            f"{len(played & candidate_said['conversations'].keys())} of its "
            f"{counted(len(candidate_said['conversations']), 'scenario')} are in the baseline")

    def in_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(rows, key=lambda one: (one["requirement"], one["scenario"], one["run"],
                                             one["conversation_id"]))

    was = agent_side(baseline_runs)
    changes = agent_changes(was, agent_side(candidate_runs))
    unplayed = sorted(played - candidate_said["conversations"].keys())
    earlier = played_under(baseline)
    cited = citations_changed(earlier, candidate[0][2], changes)
    covers = {str(one["scenario"]): list(one.get("covers") or ())
              for one in earlier.get("scenarios") or ()}
    return {"schema": NEW_FLAGS_SCHEMA, "package_name": candidate[0][2]["package_name"],
            "baseline": baseline_said, "candidate": candidate_said,
            "agent_changes": changes,
            "outcomes_compared": compared,
            "new_code_flags": in_order(new_code), "new_flags": in_order(new),
            "no_baseline": in_order(apart),
            "flag_rates": {"test": RATE_TEST, "correction": RATE_CORRECTION, "alpha": alpha,
                           "rules": flag_rate_rises(_rate_strata(theirs, mine, found, answers),
                                                    alpha=alpha)},
            "left_out": _rules_left_out(kept, found, flags_on),
            "scenarios_changed": sorted(changed),
            "baseline_scenarios_not_played": unplayed,
            "citations_changed": cited,
            "may_be_affected": may_be_affected(unplayed, changes, theirs, was["called"],
                                               covers, cited),
            "experimental": {"baseline": _experimental_of(every_theirs),
                             "candidate": _experimental_of(mine)},
            **({"second_pass": {"annotator": kept_by,
                               "baseline": _read_again_counts(every_theirs, answers),
                               "candidate": _read_again_counts(mine, answers)}}
               if answers is not None else {})}


def _baseline_held(theirs: Sequence[tuple[Path, JudgedPair]], answers: Answers | None
                   ) -> tuple[set[tuple[str, str]], set[tuple[str, str]], set[tuple[str, str]]]:
    """Each rule and scenario the baseline judged, each it holds a breach on, and each it holds
    a breach decided by code on."""
    judged: set[tuple[str, str]] = set()
    flagged: set[tuple[str, str]] = set()
    by_code: set[tuple[str, str]] = set()
    for _, pair in theirs:
        at = (pair.requirement, str(pair.episode["scenario"]))
        judged.add(at)
        if _counts_as_a_breach(pair, answers):
            flagged.add(at)
            if pair.row["decided_by"] == CODE:
                by_code.add(at)
    return judged, flagged, by_code


def _candidate_flags(mine: Sequence[tuple[Path, JudgedPair]], kept: Mapping[str, str],
                     judged: set[tuple[str, str]], flagged: set[tuple[str, str]],
                     by_code: set[tuple[str, str]], played: set[str], changed: set[str],
                     answers: Answers | None
                     ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]],
                                dict[str, int], int]:
    """The candidate's breaches sorted against the baseline: its new flags from code, its other
    new flags, those with no baseline and why, how many of its flags are on each rule the
    baseline does not have, and how many of its answers were compared."""
    new_code: list[dict[str, Any]] = []
    new: list[dict[str, Any]] = []
    apart: list[dict[str, Any]] = []
    flags_on: dict[str, int] = {}
    compared = 0
    played_in: dict[Path, Mapping[str, Any]] = {}

    def flag_row(run: Path, pair: JudgedPair) -> dict[str, Any]:
        if run not in played_in:
            played_in[run] = conversations_of(run)
        return _flag_row(run, pair, answers,
                         played_in[run][str(pair.episode["conversation_id"])].row)

    for run, pair in mine:
        scenario, breached = str(pair.episode["scenario"]), _counts_as_a_breach(pair, answers)
        at = (pair.requirement, scenario)
        if pair.requirement not in kept:
            flags_on[pair.requirement] = flags_on.get(pair.requirement, 0) + breached
        elif at not in judged:
            if breached:
                apart.append({**flag_row(run, pair),
                              "why": (SCENARIO_CHANGED if scenario in changed
                                      else NEVER_JUDGED if scenario in played
                                      else NEVER_PLAYED)})
        else:
            compared += pair.row["outcome"] in (BREACH, NO_BREACH)
            if breached and pair.row["decided_by"] == CODE and at not in by_code:
                new_code.append(flag_row(run, pair))
            elif breached and pair.row["decided_by"] != CODE and at not in flagged:
                new.append(flag_row(run, pair))
    return new_code, new, apart, flags_on, compared


def _experimental_of(pairs: Sequence[tuple[Path, JudgedPair]]) -> int:
    """How many of a side's flags the audio judge decided."""
    return sum(1 for _, pair in pairs
               if pair.row["outcome"] == BREACH and pair.row.get(EXPERIMENTAL) is True)
