"""The score on what was built as the report form sets it out (:func:`score_lines`), and the
clean desk's flags by rule as ``calibrate`` and ``show`` both print them
(:func:`flags_by_rule_lines`).

**What the faults say about each rule** (:func:`_rule_lines`) opens the figures: each fault's run
where no conversation carried the mark on a rule left unknown; the rules flagged at least half as
often on the unmodified agent's same scenarios as on the conversations a fault triggered on or may
have, each as first judged; and, where a fault's run was judged again, as after a rewrite, whether
the rule's flags there stayed (``judged_again``). What the faults leave unmeasured, each fault that
never triggered or whose triggering is unknown, each that triggered and went undetected, and the
rules no fault tests (:func:`~evenwhen.evaluation.fault_score.gaps`), is in the list of what was
not tested or not detected (`evaluation/untested.py`).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.core.contracts import EXPERIMENTAL_MEANS
from evenwhen.core.report_format import counted, listed, plain_table
from evenwhen.episodes.traces import FAULT_RAN
from evenwhen.evaluation.fault_score import KINDS
from evenwhen.evaluation.fault_triggers import FIRED, FIRINGS, NOT_FIRED, UNKNOWN
from evenwhen.evaluation.report_text import caught_said, rests_on


def _by_state(row: Mapping[str, Any], *fields: str) -> str:
    """A count of a row by whether the fault fired: fired / not fired / unknown."""
    return " / ".join(str(sum(row["by_trigger"][state][field] for field in fields))
                      for state in FIRINGS)


def _rate(share: Mapping[str, Any] | None) -> str:
    if share is None:
        return "not measured"
    lowest, highest = f"{share['lowest']:.0%}", f"{share['highest']:.0%}"
    return lowest if lowest == highest else f"{lowest} to {highest}"


def _interval(interval: Mapping[str, Any] | None) -> str:
    return "—" if interval is None else f"{interval['lower']:.0%} to {interval['upper']:.0%}"


def _flagged_of(held: Mapping[str, Any]) -> str:
    return f"{held['flags']} of {held['played']}" if held["played"] else "not played"


def _catches_said(held: Mapping[str, Any]) -> str:
    """What a second reading came to on one decider's flags where the fault fired, as its line
    says it; nothing where none is named, or where nothing was asked of it."""
    second = held.get("second_pass")
    if second is None or not held["of"]:
        return ""
    return (f"; {second['confirmed']} confirmed, {second['rejected']} rejected, "
            f"{second['not_re_read']} not re-read")


def _planted_lines(score: Mapping[str, Any], customer: bool) -> list[str]:
    second = score["judge"].get("second_pass")
    lines = ["The columns from No flag from code checks to System failed each show three counts: "
             "pairs where the fault triggered / didn't trigger / trigger unknown. A flag counts as "
             "a detection only if the fault triggered.",
             *([f"A flag from the LLM judge counts as a detection if {second['annotator']} "
                "confirmed it or hasn't re-read it, and doesn't count if it rejected it. A flag "
                "from a code check always counts as confirmed."] if second else []),
             "", *plain_table(("Fault", "Rule", "Scenario", "Played",
                               "Triggered: yes / no / unknown",
                               "Detected by code checks", "Detected by the LLM judge",
                               *(("Rejected by the second pass",) if second else ()),
                               "Flagged, not triggered", "Flagged, trigger unknown",
                               "No flag from code checks", "No flag from the LLM judge",
                               "Didn't apply", "Ambiguous", "Can't tell", "System failed",
                               "Unmodified agent: flags of played"),
                         [(one["agent_version"], one["requirement"], one["scenario"], one["played"],
                           " / ".join(str(one["triggered"][state]) for state in FIRINGS),
                           one["detected_by_code"], one["detected_by_judge"],
                           *((one["second_pass"]["rejected"],) if second else ()),
                           sum(one["by_trigger"][NOT_FIRED][field]
                               for field in ("code_flags", "judge_flags")),
                           sum(one["by_trigger"][UNKNOWN][field]
                               for field in ("code_flags", "judge_flags")),
                           _by_state(one, "code_no_breach"), _by_state(one, "judge_no_breach"),
                           _by_state(one, "code_did_not_come_up", "judge_did_not_come_up"),
                           _by_state(one, "ambiguous"), _by_state(one, "cant_tell"),
                           _by_state(one, "system_failed"), _flagged_of(one["clean"]))
                          for one in score["rows"]]), ""]
    judge, unknown, not_fired = score["judge"], score["trigger_unknown"], score["not_triggered"]
    beside = score["detected_beside_clean"]
    lines += [f"- {caught_said(score['code'], by='Code checks')}{_catches_said(score['code'])}.",
              f"- {caught_said(judge, by='The LLM judge')}{_catches_said(judge)}."
              + (f" Its other answers: {judge['no_breach']} no flag, {judge['did_not_come_up']} "
                 f"didn't apply, {judge['ambiguous']} ambiguous, {judge['cant_tell']} can't tell."
                 if judge["of"] else ""),
              *([f"- {_audio_flags_said(judge['experimental'])} They aren't counted as "
                 "detections."] if judge.get("experimental") else []),
              *([f"- Of the LLM judge's detections: {beside['never_flagged']} on a rule and "
                 "scenario the unmodified agent played and never flagged, "
                 f"{beside['also_flagged']} on one it also flagged, and {beside['not_played']} on "
                 "one it didn't play."] if judge["of"] else []),
              f"- Trigger unknown: {counted(unknown['pairs'], 'pair')}, {rests_on(unknown)}: "
              f"{unknown['code_flags']} flagged by code checks, {unknown['judge_flags']} by the "
              f"LLM judge, {unknown['judge_no_breach']} no flag from the LLM judge, "
              f"{unknown['code_did_not_come_up'] + unknown['judge_did_not_come_up']} didn't apply, "
              f"{unknown['ambiguous']} ambiguous, {unknown['cant_tell']} can't tell, "
              f"{unknown['system_failed']} system failed. None counts as a detection.",
              f"- Not triggered: {counted(not_fired['pairs'], 'pair')}, {rests_on(not_fired)}: "
              f"{not_fired['flags']} flagged. None counts as a detection.",
              f"- System failed: {counted(score['system_failed']['pairs'], 'pair')}, "
              f"{rests_on(score['system_failed'])}. Left out of every rate.", ""]
    lines += [f"- {one['agent_version']}: {counted(one['not_played'], 'planned conversation')} "
              "not played" for one in score["faults"] if one["not_played"]]
    if score.get("trigger_rows_unmatched"):
        given = "file of where each fault triggered" if customer else "--triggered file"
        lines.append(f"- The {given} has {counted(score['trigger_rows_unmatched'], 'row')} "
                     "matching no pair of a fault's rule in these reports.")
    return lines if lines[-1] == "" else [*lines, ""]


def _other_lines(score: Mapping[str, Any]) -> list[str]:
    rows = [one for one in score["other_flags"] if one["flags"] or one["clean"]["flags"]]
    if not rows:
        return []
    return ["**Other flags on the fault runs**, on rules the fault doesn't list, compared with "
            "the unmodified agent on the same rule and scenarios:", "",
            *plain_table(("Rule", "Fault runs: flags of played",
                          "Unmodified agent: flags of played"),
                         [(one["requirement"], f"{one['flags']} of {one['played']}",
                      _flagged_of(one["clean"])) for one in rows]), ""]


def _audio_flags_said(flags: int) -> str:
    """What a count of flags says of the ``flags`` among them the audio judge decided."""
    return (f"{counted(flags, 'flag')} came from the audio judge, whose answers are experimental: "
            f"{EXPERIMENTAL_MEANS}")


def left_out_said(second: Mapping[str, Any], flags: int) -> str:
    """What a figure counting ``flags`` flags left out of what the second reading ``second``
    came to, and how much of what it counts was not read again."""
    return (f"This leaves out {counted(second['rejected'], 'flag')} {second['annotator']} "
            f"rejected, and {second['not_re_read']} of the {flags} it counts weren't re-read.")


def flags_by_rule_lines(clean: Mapping[str, Any], whose: str) -> list[str]:
    """``whose`` flags by rule and the headline figures over them, ``clean`` as a score holds
    the clean desk: what ``calibrate`` and ``show`` both print, with what a second reading came
    to on each rule where one is named, and, where none is, the headline saying so."""
    each, pooled = clean["flags_per_conversation"], clean["pooled"]
    second = clean.get("second_pass")
    left_out = f" {left_out_said(second, pooled['flags'])}" if second else ""
    return [f"**{whose}**, by rule. The flag rate is over the conversations where the rule "
            "applied. A range runs from counting its ambiguous answers as no flag to counting "
            "them as flags. A conversation where the rule didn't apply isn't counted as no flag.",
            "",
            *([f"Second pass by {second['annotator']}. Flags and the flag rate in this table count "
               "every flag. A flag from a code check always counts as confirmed. A flag this "
               "annotator hasn't re-read still counts, under Not re-read.", ""] if second else []),
            *plain_table(("Rule", "Played", "Applied, by code", "Applied, by a model", "Flags",
                          *(("Flags from code", "Flags from a model", "Confirmed", "Rejected",
                             "Not re-read") if second else ()),
                          "Flag rate", "95% interval", "Ambiguous", "Can't tell",
                          "Didn't apply", "System failed",
                          "Conversations on a scenario that covers it", "Of those, applied"),
                    [(one["requirement"], one["played"], one["came_up"]["by_code"],
                      one["came_up"]["by_model"], one["flags"],
                      *((one["second_pass"]["flags_by_code"],
                         one["second_pass"]["flags_by_a_model"], one["second_pass"]["confirmed"],
                         one["second_pass"]["rejected"],
                         one["second_pass"]["not_re_read"]) if second else ()),
                      _rate(one["share"]),
                      _interval(one["share"]["interval"] if one["share"] else None),
                      one["ambiguous"], one["cant_tell"], one["did_not_come_up"],
                      one["system_failed"], one["covered"]["conversations"],
                      one["covered"]["came_up"]) for one in clean["rules"]]), "",
            *([] if second else ["No second pass was given, so these figures count every flag"
                                 + (" but the audio judge's." if clean.get("experimental")
                                    else "."), ""]),
            *([f"{_audio_flags_said(clean['experimental'])} The Flags column counts them; the "
               "flag rates, flags per conversation and the pooled figure below don't.", ""]
              if clean.get("experimental") else []),
            f"Flags per conversation: {each['mean']} on average over "
            f"{counted(clean['conversations'], 'conversation')}, {each['with_a_flag']} with at "
            f"least one flag.{left_out}", "",
            "Upper bound on the false positive rate, pooled over this table: "
            f"{counted(pooled['flags'], 'flag')} on {counted(pooled['came_up'], 'pair')} where the "
            f"rule applied, {_pooled_share(pooled)}. The 95% interval is "
            f"{_interval(pooled['by_conversation'])} resampled by conversation and "
            f"{_interval(pooled['by_rule'])} resampled by rule.{left_out}", "",
            "Over every pair a model was asked about or a code check found applied: "
            f"{_over_played(pooled)}. This rate doesn't go up if a model says more often that a "
            "rule didn't apply.", ""]


def _clean_lines(score: Mapping[str, Any]) -> list[str]:
    clean = score["clean"]
    if not clean["rules"]:
        return ["**Unmodified agent:** no conversation was played without an injected fault.", ""]
    return flags_by_rule_lines(clean, "Unmodified agent")


def _pooled_share(pooled: Mapping[str, Any]) -> str:
    """The pooled flag share as the table's are said, and what its bounds are."""
    if pooled["rate"] is None:
        return "not measured"
    return (f"{pooled['rate']:.1%}, or {pooled['highest']:.1%} counting "
            f"{counted(pooled['ambiguous'], 'ambiguous answer')} as flagged"
            if pooled["ambiguous"] else f"{pooled['rate']:.1%}, with no ambiguous answers")


def _over_played(pooled: Mapping[str, Any]) -> str:
    """The pooled flags over the pairs put to code or a model that came to an answer."""
    failed = (f", leaving out the {pooled['system_failed']} the system failed on"
              if pooled["system_failed"] else "")
    share = "not measured" if pooled["judged_rate"] is None else f"{pooled['judged_rate']:.1%}"
    return (f"{counted(pooled['flags'], 'flag')} on {counted(pooled['judged'], 'pair')}{failed}, "
            f"{share}")


def _kind_lines(score: Mapping[str, Any]) -> list[str]:
    if not score["flags_by_kind"]:
        return []
    return ["**Flags by kind:** a model's flag rests on a quote, which code can find in the "
            "conversation, an omission, which nothing can check mechanically, or a moment the "
            "rule's code measured.", "",
            *plain_table(("Rule", *(f"{side}: {kind}" for side in ("Unmodified agent",
                                                                    "Fault runs")
                                    for kind in KINDS)),
                    [(one["requirement"], *(one[side][kind] for side in ("clean", "faults")
                                            for kind in KINDS))
                     for one in score["flags_by_kind"]]), ""]


def _rule_lines(score: Mapping[str, Any]) -> list[str]:
    """What the injected faults say about each rule, in plain lines, read off the figures: the
    module says what each line counts. A rule no conversation applied to, a fault that never
    triggered or whose triggering is unknown, a fault that triggered and went undetected, and the
    rules no fault breaks are in the list of what was not tested or not detected
    (`evaluation/untested.py`), and not here."""
    by_rule: dict[str, list[Mapping[str, Any]]] = {}
    for row in score["rows"]:
        by_rule.setdefault(row["requirement"], []).append(row)
    alike = []
    for name, mine in by_rule.items():
        faulted = sum(row["triggered"][state] for row in mine for state in (FIRED, UNKNOWN))
        clean = {row["scenario"]: row["clean"] for row in mine}.values()
        without = sum(one["played"] for one in clean)
        parts = [(field, sum(row["by_trigger"][state][field] for row in mine
                             for state in (FIRED, UNKNOWN)),
                  sum(one[field] for one in clean)) for field in ("code_flags", "judge_flags")]
        both = all(flagged or flags for _field, flagged, flags in parts)
        for field, flagged, flags in parts:
            if flags and flagged and 2 * flags * faulted >= flagged * without:
                by = (" by code" if field == "code_flags" else " by the judge") if both else ""
                alike.append(f"`{name}`, flagged{by} on {flagged} of {faulted} with the fault "
                             f"and {flags} of {without} without it")
    lines = [*_not_marked_lines(score),
             *(("- Flagged at least half as often without the fault as with it, on the same "
                "scenarios, so a flag on these doesn't show the fault ran: "
                + "; ".join(alike) + ". Read their flags on the unmodified agent: if they're "
                "wrong, rewrite the rule.",) if alike else ()),
             *(f"- Judged again on the fault `{one['agent_version']}`: `{one['requirement']}` went "
               f"from {one['flags_before']} to {one['flags_now']} flags on "
               f"{counted(one['played'], 'conversation')}"
               + (", so the change lost flags on the fault. Check it still detects it."
                  if one["flags_now"] < one["flags_before"] else ", so it kept them."
                  if one["flags_before"] else ".")
               for one in score["judged_again"])]
    return ["**What the faults say about the rules.**", "", *lines, ""] if lines else []


def _not_marked_lines(score: Mapping[str, Any]) -> list[str]:
    """A line for each fault's run where no conversation carried the mark on a rule the fault
    lists and a pair of that rule is left unknown."""
    lines = []
    for fault in score["faults"]:
        for run in fault["runs"]:
            missing = run.get("not_marked") or []
            if not missing:
                continue
            if not run["with_spans"]:
                lines.append(f"- No span from the agent reached the run `{run['run']}`, so no "
                             f"`{FAULT_RAN}` mark could say whether the fault ran.")
            elif run["marked"]:
                lines.append(f"- No conversation of the run `{run['run']}` carried the "
                             f"`{FAULT_RAN}` mark for {listed([f'`{one}`' for one in missing])}, "
                             "so either the fault never ran there or the mutant doesn't mark it.")
            else:
                lines.append(f"- No conversation of the run `{run['run']}` carried the "
                             f"`{FAULT_RAN}` mark, so either the fault never ran or the mutant "
                             "doesn't mark it.")
    return lines


def _figures_lines(score: Mapping[str, Any], customer: bool) -> list[str]:
    return [*_rule_lines(score), *_planted_lines(score, customer), *_other_lines(score),
            *_clean_lines(score), *_kind_lines(score)]


def score_lines(score: Mapping[str, Any], *, customer: bool = False) -> list[str]:
    """One judge configuration's figures on what was built, as the report form sets
    them out, and, where runs were set aside, the same figures without them; for a
    ``customer``, naming no option of a command."""
    lines = _figures_lines(score, customer)
    without = score.get("without")
    if without:
        lines += [f"**Without the runs set aside** ({', '.join(without['runs'])}):", "",
                  *_figures_lines(without, customer)]
    return lines
