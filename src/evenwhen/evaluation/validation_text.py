"""A package version's validation in words: the validation report ``calibrate`` writes, its
notes on stderr, and what stands behind a version as ``approve`` prints it."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import THE_REQUIREMENT
from evenwhen.core.report_format import counted, listed
from evenwhen.evaluation.causes import CAUSES, CAUSES_FILE, MUTANT, key_of
from evenwhen.evaluation.fault_score import detection_unknown
from evenwhen.evaluation.report_text import CAUSE_SAID, agreement_said, planted_said, setup_name
from evenwhen.evaluation.untested import DO_WITHOUT_A_COMMAND, TRIGGER_UNKNOWN, TRIGGER_UNKNOWN_DO


def behind_lines(behind: Mapping[str, Any], fingerprint: str, root: str) -> list[str]:
    """What stands behind the version ``fingerprint``, as ``approve`` prints
    it, its runs found under ``root``; saying plainly where nothing does,
    and, under each judge configuration, what planted faults measured and its agreement
    with each reader named, each "not measured" where nothing measures it."""
    if not behind["runs"] and not behind["mutant_runs"]:
        return [f"No evidence for version {fingerprint}: no run under {root} was judged under it, "
                "so the approval only records your decision. `evenwhen calibrate --package "
                "<package> --run <run>` measures how far a version's judging can be trusted."]

    def named(runs: Sequence[str]) -> str:
        shown = runs[:5]
        more = len(runs) - len(shown)
        return f" ({', '.join(shown)}{f', and {more} more' if more else ''})" if shown else ""

    mutants = behind["mutant_runs"]
    return [f"Evidence for version {fingerprint}, from the runs under {root}:",
            f"- runs of its agent judged under it: {len(behind['runs'])}{named(behind['runs'])}",
            f"- mutant runs judged under it: {len(mutants)}{named(mutants)}"
            + ("" if mutants else
               ", so recall isn't measured. `run --mutant-of` declares a mutant run"),
            *(f"- measured under {setup_name(entry)}: on injected faults, "
              f"{planted_said(entry['mutation_score'])}"
              + "".join(f"; {agreement_said(one)}" for one in entry["agreement"])
              for entry in behind["judging_error"]),
            *([f"- not measured: {behind['not_measured']}"]
              if "not_measured" in behind else []),
            f"- disagreements, flags labelled no flag and injected faults not detected: "
            f"{behind['disagreements']}, {behind['without_cause']} without a cause in "
            f"{CAUSES_FILE}",
            f"- rules left ambiguous, each to clarify by rewriting its statement: "
            f"{behind['ambiguous']}",
            f"- pairs an annotator labelled ambiguous or can't tell: {behind['labelled_open']}"]


def render_validation(held: Mapping[str, Any], path: str | Path | None, kept: int, *,
                      customer: bool = False) -> str:
    """The validation report rendered to read: the approval, each requirement
    to clarify, each pair a reader left open, the coverage, where the figures
    of what the judging was measured at were written, ``path``, beside ``kept``
    entries of judge configurations not measured now, and the disagreements with
    their causes. A ``customer``'s copy names no form of a command and doesn't say where the
    figures and the causes are kept."""
    package = held["package"]
    mutants = len(held["mutant_runs"])
    lines = [f"# Validation report: package at {package['path']}", "",
             f"Version {package['sha256']}, over {counted(len(held['runs']), 'run')} of its agent"
             + (f" and {counted(mutants, 'mutant run')}" if mutants else "") + ".", "",
             _approval_line(held, customer), "",
             *_ambiguous_lines(held["ambiguous"], customer),
             *_labelled_open_lines(held["labelled_open"]),
             *_coverage_lines(held["coverage"]),
             *_judging_error_lines(held["judging_error"], path, kept, customer),
             *_cause_lines(held, customer)]
    return "\n".join(lines).rstrip() + "\n"


def _approval_line(held: Mapping[str, Any], customer: bool) -> str:
    approval = held["approval"]
    approve = ("" if customer else
               f" `evenwhen approve --package <package> --fingerprint {held['package']['sha256']} "
               "--by <name>` records ")
    if approval is not None and approval["withdrawal"] is not None:
        withdrawal = approval["withdrawal"]
        return (f"**Approval withdrawn.** Approved by {approval['approved_by']} at "
                f"{approval['approved_at']} and withdrawn by {withdrawal['withdrawn_by']} at "
                f"{withdrawal['withdrawn_at']}: {withdrawal['why'].rstrip('.')}."
                + (f"{approve}a new approval of this version." if approve else ""))
    if approval is not None:
        return f"**Approved** by {approval['approved_by']} at {approval['approved_at']}."
    return "**Not approved.**" + (f"{approve}your approval of this version." if approve else "")


def _ambiguous_lines(groups: Sequence[Mapping[str, Any]], customer: bool) -> list[str]:
    lines = ["## Ambiguous: rules to clarify", ""]
    if not groups:
        return [*lines, "None.", ""]
    lines += [f"{counted(len(groups), 'place')} where a rule's words can be read two ways. For "
              "each, pick the interpretation you mean, rewrite the rule's statement to say it, and "
              + ("judge that rule again." if customer else
                 "judge again: `evenwhen judge --package <package> --run <run> --requirements "
                 "<rule>`."), ""]
    return [*lines, *(_ambiguous_line(one) for one in groups), ""]


def _labelled_open_lines(pairs: Sequence[Mapping[str, Any]]) -> list[str]:
    lines = ["## Pairs an annotator labelled ambiguous or can't tell", ""]
    if not pairs:
        return [*lines, "None.", ""]
    return [*lines,
            *(f"- {one['requirement']}, conversation {one['conversation_id']} ({one['scenario']}) "
              f"of {_run_named(one)}: {one['labelled_by']} labelled it {one['value']}: "
              f"{one['reason']}" for one in pairs), ""]


def ambiguous_notes(groups: Sequence[Mapping[str, Any]]) -> list[str]:
    """The requirements left ambiguous, as ``calibrate`` says them on stderr:
    how many, and each with the words; none where there is none."""
    if not groups:
        return []
    return [f"note: {counted(len(groups), 'place')} where a rule's words can be read two ways. "
            "Clarify each by rewriting the rule's statement. They're listed under Ambiguous",
            *(f"  - {one['requirement']}: "
              f"{one['quote']['words'] if one['quote'] else 'no interpretation recorded'!r}, on "
              f"{counted(len(one['outcomes']), 'answer')}" for one in groups)]


def _ambiguous_line(one: Mapping[str, Any]) -> str:
    """Outcomes of ambiguous on the same words, as a line lists them: the
    words, where they are, every reading, and each outcome."""
    quote = one["quote"]
    where = "the rule" if quote and quote["in"] == THE_REQUIREMENT else (quote or {}).get("in")
    read = ("; ".join(f"{quote['words']!r} in {where!r} can mean {meant['broken_if']!r} or "
                      f"{meant['kept_if']!r}" for meant in one["interpretations"])
            if quote is not None else one["outcomes"][0]["reason"] or "no interpretation recorded")
    on = "; ".join(f"conversation {outcome['conversation_id']} ({outcome['scenario']}) of "
                   f"{_run_named(outcome)}, judged by {listed(outcome['setups'])}"
                   for outcome in one["outcomes"])
    return f"- {one['requirement']}, on {counted(len(one['outcomes']), 'answer')}: {read}. On {on}"


def _coverage_lines(coverage: Sequence[Mapping[str, Any]]) -> list[str]:
    lines = ["## Coverage", "",
             "| Rule | Conversations judged | Applied | Scenarios where it applied |",
             "| --- | ---: | ---: | --- |"]
    lines += [f"| {one['requirement']} | {one['conversations']} | {one['exercised']} | "
              f"{', '.join(one['scenarios']) or 'none'} |" for one in coverage]
    return [*lines, ""]


def _judging_error_lines(figures: Sequence[Mapping[str, Any]], path: str | Path | None,
                         kept: int, customer: bool) -> list[str]:
    """Where the figures of what the judging was measured at were written, ``path``, unless for
    a ``customer``, beside ``kept`` entries of judge configurations not measured now."""
    if not figures:
        return ["Not measured: no run was judged under this version"
                + ("." if customer else ", so nothing was written beside the package."), ""]
    if customer:
        return ["Any report judged later under this version and the same judge configuration "
                "includes the measured figures."
                + (f" Figures are also kept for {counted(kept, 'judge configuration')} not "
                   "measured this time." if kept else ""), ""]
    where = f"in `{path}`" if path is not None else "kept beside the package"
    return [f"The measured figures are {where}. Any report judged later under this version and "
            "the same judge configuration includes them."
            + (f" The file also keeps {counted(kept, 'entry', 'entries')} for judge configurations "
               "not measured this time." if kept else ""), ""]


def _cause_lines(held: Mapping[str, Any], customer: bool) -> list[str]:
    lines = ["## Disagreements and their causes", ""]
    setups = held["disagreements"]
    if not setups:
        return [*lines, "No run was judged under this version, so there are no disagreements to "
                "show.", ""]
    lines += ["A disagreement is a flag an annotator labelled no flag, or an injected fault that "
              f"wasn't detected. Disagreements without a cause: {held['without_cause']}."
              + ("" if customer else
                 f" Causes are kept in {CAUSES_FILE} beside the package. `calibrate --package "
                 "<package> --run <run> --causes-page <path>` writes a page for recording them, "
                 "and `--cause-of <disagreement> --cause <cause> --why <sentence>` records one "
                 "without a browser."), ""]
    for entry, figures in zip(setups, held["judging_error"], strict=True):
        disagreements = [*entry["flags"], *entry["mutants"]]
        lines += [f"### {setup_name(entry)}, under {entry['prompt_version']}", ""]
        if not disagreements:
            lines += [no_disagreements_said([figures["mutation_score"]], customer), ""]
            continue
        once = {key_of(one): one for one in disagreements}.values()
        by_cause = {cause: sum(1 for one in once if (one["cause"] or {}).get("cause") == cause)
                    for cause in CAUSES}
        flagged = len({key_of(one) for one in entry["flags"]})
        lines += [f"{counted(flagged, 'flag')} labelled no flag and "
                  f"{counted(len(entry['mutants']), 'injected fault')} not detected: "
                  + ", ".join(f"{CAUSE_SAID.get(cause, cause)} {count}"
                              for cause, count in by_cause.items() if count)
                  + (", " if any(by_cause.values()) else "")
                  + f"{sum(1 for one in once if one['cause'] is None)} without a cause.", ""]
        lines += [_disagreement_line(one) for one in disagreements]
        lines.append("")
    return lines


def no_disagreements_said(scores: Sequence[Mapping[str, Any]], customer: bool) -> str:
    """What a validation with no disagreement says under the injected faults' ``scores``: that
    every fault was detected only where each is known to have triggered, each fault whose
    triggering is unknown on every pair named with what gets it measured, as the command line
    says it or, for a ``customer``, without a command."""
    said = "No disagreements: annotators agreed with every flag they labelled"
    faults = [one for score in scores for one in score["faults"]]
    unknown = list(dict.fromkeys(name for score in scores for name in detection_unknown(score)))
    if not faults:
        return f"{said}. No run played an injected fault."
    if not unknown:
        return f"{said}, and every injected fault was detected."
    if any(one["triggered"] for one in faults):
        said += ", and every injected fault known to have triggered was detected"
    one = len(unknown) == 1
    do = DO_WITHOUT_A_COMMAND[TRIGGER_UNKNOWN] if customer else TRIGGER_UNKNOWN_DO
    return (f"{said}. Whether the injected {'fault' if one else 'faults'} "
            f"{listed([f'`{name}`' for name in unknown])} triggered isn't known on any "
            f"conversation, so {'its' if one else 'their'} detection isn't measured. {do}")


def _run_named(one: Mapping[str, Any]) -> str:
    """A run as a line names it: by its folder, where the conversation is,
    and its id."""
    return f"run `{one['run_dir']}` ({one['run_id']})"


def _disagreement_line(one: Mapping[str, Any]) -> str:
    if MUTANT in one:
        head = (f"- mutant {one[MUTANT]}, a copy of {one['of']} with a fault injected to break "
                f"{listed(one['breaks'])}: "
                + (f"it never triggered on {counted(one['played'], 'pair')}"
                   if one["never_triggered"] else
                   f"detected on {one['detected']} of the {one['triggered']} pairs where it "
                   f"triggered, out of {counted(one['played'], 'pair')}")
                + ", in " + ", ".join(_run_named(run) for run in one["runs"]))
    else:
        head = (f"- {_run_named(one)}, conversation {one['conversation_id']} ({one['scenario']}), "
                f"{one['requirement']}: flagged"
                + (f" by {one['decided_by']}" if one.get("decided_by") else "")
                + f", and labelled no flag by {one['labelled_by']} ({one['annotator_kind']})")
    cause = one["cause"]
    if cause is not None:
        return (f"{head}. Cause: {CAUSE_SAID.get(cause['cause'], cause['cause'])}: {cause['why']}"
                + (f" Fixed in {cause['fixed_in']}." if cause.get("fixed_in") else ""))
    if "recorded_cause" in one:
        return (f"{head}. No cause: the recorded cause, {one['recorded_cause']['cause']}, says "
                "this version fixed it, but the disagreement is still there.")
    return f"{head}. No cause recorded."
