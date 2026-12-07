"""The calibration report as text to read (:func:`render`): what the runs did not test or detect,
then each judge configuration's sections, and the runs that add nothing
(:func:`not_scored_said`)."""
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import FIVE_ANSWERS
from evenwhen.core.report_format import counted, plain_table
from evenwhen.evaluation.fault_score_text import left_out_said, score_lines
from evenwhen.evaluation.report_text import ANSWER_SAID, CAUSE_SAID, setup_name
from evenwhen.evaluation.untested import HEADING as UNTESTED_HEADING
from evenwhen.runs import code_revision, code_revision_text


def not_scored_said(one: Mapping[str, Any], what: str = "scored", *,
                    customer: bool = False) -> str:
    """One entry of :func:`~evenwhen.evaluation.scored_runs.not_scored` as a note says it, what its
    conversations are not being ``what``, and, unless for a ``customer``, the command that would
    count them."""
    fault = f", with injected fault {one['fault']}" if one["fault"] else ""
    return (f"{one['run']} {one['why']}, so it isn't {what} "
            f"({counted(one['conversations'], 'conversation')}{fault})"
            + ("" if customer else f": {one['fix']}"))


def _rate(held: Mapping[str, Any]) -> str:
    """A share as the report form writes it: with its counts and its interval."""
    if held["rate"] is None:
        return "not measured (0/0)"
    interval = held["interval"]
    return (f"{held['rate']:.0%} ({held['count']}/{held['of']}) "
            f"[{interval['lower']:.0%}, {interval['upper']:.0%}]")


def kappa_said(kappa: float | None) -> str:
    return "undefined" if kappa is None else f"{kappa:.3f}"


def _matrix_lines(cells: Mapping[str, Mapping[str, Any]], reader: str) -> list[str]:
    return plain_table(("", *(f"{reader}: {ANSWER_SAID[reading]}" for reading in FIVE_ANSWERS)),
                       [(f"**Judge: {ANSWER_SAID[verdict]}**", *(cells[verdict][reading]
                                                                 for reading in FIVE_ANSWERS))
                        for verdict in FIVE_ANSWERS])


def system_lines(entry: Mapping[str, Any]) -> list[str]:
    held = entry["system"]
    return ["## Judge tested", "", *plain_table(
        ("Evenwhen version", "Prompt version", "Model and settings", "Commit"),
        [(held["evenwhen_version"], held["prompt_version"], held["setting"], held["commit"])]),
        ""]


def _named_reference(reader: str, standard: Mapping[str, Any]) -> str:
    """A reader as a row of the data names it: its kind, and how many answers it holds."""
    held = next(one for one in standard["annotators"] if one["annotator"] == reader)
    return f"{reader} ({held['kind']}, {counted(held['labels'], 'label')})"


def _agreed_between(reader: str, standard: Mapping[str, Any]) -> str:
    """How far ``reader`` agrees with each other reader that read a pair it did, named."""
    said = [f"with {next(name for name in one['annotators'] if name != reader)}: "
            f"{kappa_said(one['kappa'])} on {counted(one['pairs'], 'pair')}"
            for one in standard["between"] if reader in one["annotators"]]
    return "; ".join(said) or "not measured"


def _data_lines(entry: Mapping[str, Any], standard: Mapping[str, Any]) -> list[str]:
    lines = ["## Labels", "", *plain_table(
        ("Agent", "Channel", "Conversations", "Pairs labelled", "Labelled flag",
         "Annotator", "Agreement between annotators (κ)"),
        [(one["agent"], " and ".join(one["channel"]), one["conversations"], one["pairs"],
          f"{one['labelled_flag']} ({one['labelled_flag'] / one['pairs']:.1%})",
          _named_reference(one["annotator"], standard), _agreed_between(one["annotator"], standard))
         for one in entry["data"]]), ""]
    for one in entry["data"]:
        if one["labelled_open"]:
            lines += [f"{one['annotator']} labelled {one['labelled_open']} of its {one['pairs']} "
                      f"pairs on {one['agent']} ambiguous or can't tell.", ""]
    lines += [f"{entry['labelled_pairs']} of the {entry['judged_pairs']} pairs these reports "
              "judged are labelled.", ""]
    if entry["rules_not_labelled"]:
        lines += ["Rules with no label on their current wording, so not scored: "
                  + ", ".join(entry["rules_not_labelled"]) + ".", ""]
    return lines


def _narrowed_lines(entry: Mapping[str, Any], reader: str) -> list[str]:
    """What a second reading did to agreement with ``reader``: what it was measured on and what
    that left out, or, of that reader itself, why it is as judged."""
    second = entry.get("second_pass")
    if second is None:
        return []
    if reader == second["annotator"]:
        return [f"This counts every flag: {reader} is the second pass, so the flags it confirmed "
                "would always agree with it.", ""]
    return [f"Measured on the flags that count after the second pass. "
            f"{left_out_said(second, second['counted'])}", ""]


def _agreement_lines(entry: Mapping[str, Any], standard: Mapping[str, Any]) -> list[str]:
    """Agreement with each reader named, never called accuracy, and how far each
    agrees with itself, where it read a pair twice."""
    if not entry["labelled_pairs"]:
        return []
    lines = []
    for one in entry["agreement"]:
        excluded = one["excluded"]
        rows = [("All agents", _rate(one["flags"]), _rate(one["non_flags"])),
                *((agent["agent"], _rate(agent["flags"]), _rate(agent["non_flags"]))
                  for agent in one["by_agent"])]
        lines += [f"## Agreement with {one['annotator']}", "",
                  f"An annotator is a reference: this says how far the judge agrees with "
                  f"{one['annotator']}, not who is right.", "",
                  *_narrowed_lines(entry, one["annotator"]),
                  *plain_table(("", f"Judge's flags {one['annotator']} also labelled a flag",
                                f"Judge's non-flags {one['annotator']} also labelled no flag"),
                               rows), "",
                  f"Cohen's kappa with {one['annotator']}: {kappa_said(one['kappa'])} over the "
                  f"five answers and {kappa_said(one['flag_kappa'])} over flag or no flag.", "",
                  f"Left out of these rates: {excluded['system_failed']} the system failed on, "
                  f"{excluded['judge_left_open']} the judge left ambiguous or can't tell, "
                  f"{excluded['annotator_left_open']} {one['annotator']} left ambiguous or can't "
                  f"tell, and {counted(excluded['sampled_on_the_answer'], 'non-flag')} labelled "
                  "only in a sample chosen from the judge's answers. Flags not labelled: "
                  f"{one['flags_not_labelled']}.", "",
                  *_matrix_lines(one["matrix"], one["annotator"]), ""]
        if entry["weighted"]:
            lines += ["Weighted by each pair's inclusion probability:", "",
                      *_matrix_lines(one["weighted_matrix"], one["annotator"]), ""]
    for one in standard["itself"]:
        lines += [f"{one['annotator']} labelled {counted(one['pairs'], 'pair')} twice and gave the "
                  f"same label on {one['same']}, Cohen's kappa {kappa_said(one['kappa'])}.", ""]
    return lines


def _built_lines(score: Mapping[str, Any] | None, customer: bool) -> list[str]:
    if score is None:
        return []
    return ["## Injected faults and the unmodified agent", "",
            *score_lines(score, customer=customer)]


def _detection_side_by_side(scores: Sequence[Mapping[str, Any]]) -> list[str]:
    """Each injected fault's detection under each judge configuration, side by side: on how many
    of the pairs where it triggered each one flagged it. Nothing where fewer than two judge
    configurations were measured."""
    if len(scores) < 2:
        return []
    names = [setup_name(score) for score in scores]
    found = {one["agent_version"]: one for score in scores for one in score["faults"]}

    def caught(score: Mapping[str, Any], version: str) -> str:
        held = next((one for one in score["faults"] if one["agent_version"] == version), None)
        if held is None or not held["pairs"]:
            return "not judged"
        return f"{held['detected']} of {held['triggered']}"

    return ["## Injected faults by judge configuration", "",
            "Each fault's pairs where it triggered, and on how many each judge configuration "
            "flagged it.", "", *plain_table(
                ("Fault", "Rules it breaks", *names),
                [(version, ", ".join(found[version]["breaks"]),
                  *(caught(score, version) for score in scores))
                 for version in sorted(found)]), ""]


def _difference_said(held: Mapping[str, Any]) -> str:
    if held["estimate"] is None:
        return "not measured (0 pairs)"
    interval = held["interval"]
    return (f"{held['estimate']:+.1%} on {counted(held['pairs'], 'pair')}"
            + (f" [{interval['lower']:+.1%}, {interval['upper']:+.1%}]" if interval else ""))


def _comparison_lines(held: Mapping[str, Any]) -> list[str]:
    named = held["annotator"] or "no annotator"
    return ["## Comparison", "", f"{held['second']} minus {held['first']}, on the same pairs, "
            f"measured against {named}.", "", *plain_table(
                ("Metric", "Paired difference [95% CI]"),
                [(f"Giving {named}'s answer", _difference_said(held["same_answer"])),
                 (f"Flagging what {named} labelled a flag",
                  _difference_said(held["flags_on_labelled_flags"])),
                 (f"Flagging what {named} labelled no flag",
                  _difference_said(held["flags_on_labelled_no_flags"]))]), "",
            f"McNemar's exact test on giving {named}'s answer: p = {held['mcnemar_p']:.4g}. Only "
            f"the first gave that answer on {counted(held['same_on_the_first_alone'], 'pair')}, "
            f"and only the second on {counted(held['same_on_the_second_alone'], 'pair')}. Pairs "
            f"left out because the system failed on either: {held['system_failed']}.", ""]


#: The causes the disagreements are counted under, and the disagreement's cause each
#: holds (`evaluation/validation.py`).
_ERROR_CAUSES = (("Model", ("model",)), ("Rule or scenario", ("requirement", "scenario")),
                 ("No cause recorded", (None,)))


def _error_lines(entry: Mapping[str, Any]) -> list[str]:
    apart = entry["disagreements"]
    if not entry["labelled_pairs"]:
        return []

    def row(causes: Sequence[str | None]) -> tuple[int, str, str]:
        mine = [one for one in apart if one["cause"] in causes]
        share_of = f"{len(mine) / len(apart):.0%}" if apart else ""
        example = (f"{mine[0]['requirement']} on {mine[0]['conversation_id']}" if mine else "")
        return (len(mine), share_of, example)

    rows = [(name, *row(causes)) for name, causes in _ERROR_CAUSES]
    return ["## Disagreement analysis", "",
            *plain_table(("Cause", "n", "% of disagreements", "Example pair"), rows), "",
            f"{counted(len(apart), 'disagreement')} with an annotator:", "", *plain_table(
                ("Annotator", "Annotator's label", "Judge's answer", "Run", "Conversation", "Rule",
                 "Evidence", "Cause"),
                [(one["annotator"], ANSWER_SAID[one["label"]], ANSWER_SAID[one["judge"]],
                  one["run"], one["conversation_id"], one["requirement"], one["evidence"],
                  CAUSE_SAID.get(one["cause"], one["cause"] or ""))
                 for one in apart]), ""]


def _cost_lines(cost: Mapping[str, Any] | None) -> list[str]:
    if cost is None:
        return []
    hit, prompt = cost["cache_read"]
    latency = (f"{cost['latency_mean_seconds']:.1f}s a call on average, "
               f"{cost['latency_p90_seconds']:.1f}s at the 90th percentile"
               if cost["latency_mean_seconds"] is not None else "not recorded")
    usd = cost["usd_per_100_conversations"]
    return ["## Cost", "", *plain_table(
        ("Cost per 100 conversations", "Tokens per pair", "Latency", "Cache-read share"),
        [(f"${usd:.2f}" if usd is not None else "not known", cost["tokens_per_pair"], latency,
          f"{hit / prompt:.0%} ({hit}/{prompt})" if prompt else "not known")]), ""]


def not_scored_lines(held: Mapping[str, Any], what: str = "scored", *,
                     customer: bool = False) -> list[str]:
    """The runs named that add nothing, as :func:`~evenwhen.evaluation.scored_runs.not_scored` gives
    them, with their conversations counted, ``what`` those are not being, each as
    :func:`not_scored_said` says it for a ``customer`` or not."""
    if not held["runs"]:
        return []
    return [f"Not {what}: {counted(held['conversations'], 'conversation')} in "
            f"{counted(len(held['runs']), 'run')}.", "",
            *(f"- {not_scored_said(one, what, customer=customer)}." for one in held["runs"]),
            ""]


def _limit_lines(read: Mapping[str, Any]) -> list[str]:
    lines = []
    for one in read["annotators"]:
        name = one["annotator"]
        if one["not_labelled"]:
            lines.append(f"{name} hasn't labelled {counted(one['not_labelled'], 'pair')} drawn in "
                         "a sample. The weights assume those would be labelled like the ones that "
                         "were.")
        if one["unrecorded"]:
            lines.append(f"{name} has {counted(one['unrecorded'], 'label')} from a sample that "
                         "isn't recorded beside the label table. Each counts as certain to be "
                         "labelled.")
        if one["on_no_judged_pair"]:
            lines.append(f"{name} has {counted(one['on_no_judged_pair'], 'label')} on pairs no "
                         "report here judged. Labels on another wording of a rule, or on another "
                         "conversation, aren't scored.")
    return ["## Limitations", "", *lines, ""] if lines else []


def _sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "no file"


def render(measured: Mapping[str, Any], *, command: str, tables: Sequence[Path],
           package: str, untested: Sequence[str], customer: bool = False) -> str:
    """The measurement in the form every measurement is reported in: what the runs did not
    test or detect, its lines ``untested`` (`evaluation/untested.py`), then each judge
    configuration's sections in turn; for a ``customer``, with no section on what the judging
    cost, no command that counts a run left out and no command that reproduces it."""
    standard, labelled = measured["standard"], measured["labels"]
    lines = ["# Calibration: injected faults and agreement with annotators", "",
             f"## {UNTESTED_HEADING}", "", *untested, "",
             "A pair is one rule on one conversation.", ""]
    lines += not_scored_lines(measured["not_scored"], customer=customer)
    if not labelled["annotators"]:
        lines += ["No annotator was given, so this covers injected faults and the unmodified agent "
                  "only.", ""]
    for entry in measured["setups"]:
        lines += [f"Judge configuration: {setup_name(entry)}.", "", *system_lines(entry)]
        if entry["labelled_pairs"]:
            lines += _data_lines(entry, standard)
        lines += [*_built_lines(entry["injected"], customer), *_agreement_lines(entry, standard)]
        lines += [*_error_lines(entry), *([] if customer else _cost_lines(entry.get("cost")))]
    for score in measured["injected_alone"]:
        lines += [f"Judge configuration: {setup_name(score)}.", "",
                  *_built_lines(score, customer)]
    lines += _detection_side_by_side(
        [*(entry["injected"] for entry in measured["setups"] if entry["injected"]),
         *measured["injected_alone"]])
    for one in measured["comparison"] or ():
        lines += _comparison_lines(one)
    lines += _limit_lines(labelled)
    shown = [] if customer else ["```", command, "```", ""]
    lines += ["## Reproduce", "", *shown, *plain_table(
        ("What", "Digest"),
        [*((f"The labels, {table}" if len(tables) > 1 else "The labels", _sha256_of(table))
           for table in tables),
         ("The package version", package),
         ("This code", code_revision_text.commit_said(code_revision.capture_code_revision()))]), ""]
    rows = [one for entry in measured["setups"] for one in entry["by_requirement"]]
    if rows:
        lines += ["## Appendix: agreement by rule", "", *plain_table(
            ("Rule", "Annotator", "Flags it also labelled a flag",
             "Non-flags it also labelled no flag", "Ambiguous or can't tell on either side",
             "System failures"),
            [(one["requirement"], one["annotator"], f"{one['flags_agreed']} of {one['flags']}",
              f"{one['non_flags_agreed']} of {one['non_flags']}", one["left_open"],
              one["system_failed"]) for one in rows]), ""]
    return "\n".join(lines).rstrip() + "\n"
