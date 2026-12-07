"""A paired comparison of two runs as text to read (:func:`render_paired`): the runs' shape, the
verdict and what moved, each rule's flags new, fixed and persisting by scenario, the flagged,
no-flag and applied tables, and where the pairs' start snapshots differ."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.report_format import counted
from evenwhen.evaluation.comparison_files import COMPARISON_FILE
from evenwhen.evaluation.comparison_stats import VIOLATIONS
from evenwhen.evaluation.comparison_text import experimental_sides_said, flags_counted
from evenwhen.evaluation.pairing import BY_SCENARIO, DIFFER, NOT_OBSERVED
from evenwhen.evaluation.report_text import flags_said


def render_paired(comparison: Mapping[str, Any]) -> str:
    """The comparison rendered: the runs' shape; the verdict and what moved;
    each requirement's breaches new, fixed and persisting, by scenario; the
    breached, no-breach and exercised comparisons per requirement; and where the pairs'
    start snapshots differ."""
    if comparison["analysis"]["pairing"] == BY_SCENARIO:
        return _render_by_scenario(comparison)
    analysis, summary, inputs = (comparison["analysis"], comparison["summary"],
                                 comparison["inputs"])
    fewest = analysis["fewest_discordant_pairs_to_move"]
    played = summary["conversations_played"]
    lines = [f"# Paired comparison of two runs: {comparison['package_name']}", "",
             f"{counted(summary['matched_conversations'], 'conversation')} matched by "
             f"conversation ID. The left run played {counted(played['left'], 'conversation')}, "
             f"and the right run {played['right']}.", *_left_out(summary), _judged_under(inputs),
             flags_counted(comparison["second_pass"]),
             *experimental_sides_said(comparison["experimental"]),
             f"{analysis['test'].capitalize()}, at alpha {analysis['alpha']}. The upper bound on "
             f"disagreement is one-sided at {analysis['confidence']:.0%}"
             + (f", against a stated tolerance of {analysis['tolerance']}."
                if analysis["tolerance"] is not None else "."),
             f"It takes at least {fewest} discordant pairs, all in one direction, to reach "
             f"significance at alpha {analysis['alpha']}. Where fewer pairs could differ, the test "
             "can't show a change, and the table says so.", ""]
    unpaired = [f"- Conversations only in the {side}: " + ", ".join(summary[f"only_in_the_{side}"])
                for side in ("left", "right") if summary[f"only_in_the_{side}"]]
    unpaired += [f"- Rules only the {side} judged: " + ", ".join(summary[f"only_the_{side}_judged"])
                 for side in ("left", "right") if summary[f"only_the_{side}_judged"]]
    lines += unpaired + ([""] if unpaired else [])
    rows = comparison["requirements"]
    alpha = analysis["alpha"]
    broken = comparison["breaches_over_all_pairs"]
    lines += ["## Result", "",
              f"**Rules flagged across all {broken['n']} pairs: more on the left in "
              f"{broken['left_breached_more']}, more on the right in "
              f"{broken['right_breached_more']}** (the same in {broken['as_many']}); exact p "
              f"{_number(broken['p_value'])}. {_verdict_moved(broken, alpha)}", "",
              "For each pair, this counts the rules both runs judged that each run flagged. A rule "
              "left ambiguous or can't tell, or whose code failed, doesn't count as flagged.",
              "",
              f"Significant changes at alpha {alpha}:"]
    for said, moved in (("Flagged", summary["requirements_whose_breach_moved"]),
                        ("No flag", summary["requirements_whose_outcome_moved"]),
                        ("Applied", summary["requirements_whose_exercise_moved"])):
        lines.append(f"- {said}: " + ("; ".join(moved) if moved else "none"))
    stuck = _stuck(rows, "n")
    lines += [f"- Can't reach significance, because too few pairs could differ: {stuck}",
              "", "A significant change is a statistical result on the discordant pairs, not a "
              "judgment of the agent. Read both runs to decide whether it's a regression.", ""]
    lines += _breach_lines(comparison["breaches"], summary["breaches"])
    for compared, title, header, note in (
            ("breach", "Flagged", "flagged in both | the left only | the right only | neither",
             "Over every matched pair where both runs decided the rule, whether each run flagged "
             "it. A rule that didn't apply wasn't flagged, so a pair where it applied in only one "
             "run counts. Delta is the right run's share of pairs flagged, minus the left's."),
            ("no_breach", "No flag", "no flag in both | the left only | the right only | neither",
             "Over the pairs where each run gave a flag or no flag on the rule, whether it was "
             "no flag in each. Delta is the right run's share of pairs with no flag, minus the "
             "left's."),
            ("exercised", "Applied", "applied in both | the left only | the right only | neither",
             "Over the matched pairs where each run says whether the rule applied, whether it did "
             "in each. A change here is a change in what happened in the conversations, not in how "
             "the agent answered or how the judge read it. Delta is the right run's share of pairs "
             "where it applied, minus the left's.")):
        shown = [row for row in rows if row[compared]["n"]]
        lines += [f"## {title}", "", note, "",
                  f"| rule | {header} | n | delta | exact p | bound | at alpha {alpha} |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
        lines += [f"| {row['requirement']} | {_cells(row[compared])} |" for row in shown]
        lines += ["", *_none_to_compare(rows, shown, compared, "pair")]
    apart = [f"{row['requirement']} ({row['breach']['cant_tell_pairs']} can't tell, "
             f"{row['breach']['ambiguous_pairs']} ambiguous, "
             f"{row['breach']['faulted_pairs']} with failing code)" for row in rows
             if row["breach"]["cant_tell_pairs"] or row["breach"]["ambiguous_pairs"]
             or row["breach"]["faulted_pairs"]]
    if apart:
        lines += ["Counted separately from the flagged comparison, by pairs: "
                  + "; ".join(apart), ""]
    lines += _first_states_lines(comparison["first_states"])
    return "\n".join(lines)


def _left_out(summary: Mapping[str, Any]) -> list[str]:
    """The scenarios only one run played, which the comparison leaves out,
    said where there are any."""
    only = {side: summary[f"scenarios_only_in_the_{side}"] for side in ("left", "right")}
    if not only["left"] and not only["right"]:
        return []
    named = "; ".join(f"only the {side} played {', '.join(only[side])}"
                      for side in ("left", "right") if only[side])
    return [f"**Only scenarios both runs played are compared.** Left out: {named}. Every figure "
            f"below covers the {counted(summary['scenarios_compared'], 'scenario')} both runs "
            "played, not the whole of either run."]


def _judged_under(inputs: Mapping[str, Any]) -> str:
    """The packages the runs were played and judged under, and the judge."""
    played = inputs["played_under"]
    under = (f"`{played['left']}`" if played["left"] == played["right"]
             else f"`{played['left']}` on the left and `{played['right']}` on the right")
    return (f"Played under {under}. Both reports were judged under `{inputs['judged_under']}`"
            + (f" by {inputs['judged_by']}" if inputs["judged_by"] else "")
            + f", with prompt version {inputs['prompt_version']}.")


def _render_by_scenario(comparison: Mapping[str, Any]) -> str:
    """A comparison paired by scenario rendered: the runs' shape; rules
    flagged per conversation and what moved; each requirement's flags new,
    fixed and persisting, by scenario; the flagged, no-flag and applied
    comparisons per requirement; and where start snapshots differ."""
    analysis, summary, inputs = (comparison["analysis"], comparison["summary"],
                                 comparison["inputs"])
    alpha = analysis["alpha"]
    conversations = summary["conversations"]
    lines = [f"# Paired comparison of two runs: {comparison['package_name']}", "",
             f"The runs played the scenarios compared a different number of times: "
             f"{counted(conversations['left'], 'conversation')} on the left and "
             f"{conversations['right']} on the right, over "
             f"{counted(summary['scenarios_compared'], 'scenario')}. Their conversations can't be "
             "matched one to one, so they're compared scenario by scenario.",
             *_left_out(summary), _judged_under(inputs), flags_counted(comparison["second_pass"]),
             *experimental_sides_said(comparison["experimental"]),
             f"Each rule is tested with the exact Cochran-Mantel-Haenszel test stratified by "
             f"scenario, and rules flagged per conversation with a paired t-test over scenarios, "
             f"at alpha {alpha}. With no conversation pairs, there's no disagreement bound.", ""]
    unpaired = [f"- Rules only the {side} judged: " + ", ".join(summary[f"only_the_{side}_judged"])
                 for side in ("left", "right") if summary[f"only_the_{side}_judged"]]
    lines += unpaired + ([""] if unpaired else [])
    rows = comparison["requirements"]
    flagged = comparison["flagged_per_conversation"]
    if flagged["can_move"]:
        interval = flagged["interval"]
        result = (f"**Rules flagged per conversation: {flagged['left']:.2f} on the left, "
                  f"{flagged['right']:.2f} on the right, a difference of "
                  f"{flagged['difference']:+.2f} ({interval['level']:.0%} CI "
                  f"{interval['lower']:+.2f} to {interval['upper']:+.2f})**; p "
                  f"{_number(flagged['p_value'])} over {flagged['scenarios']} scenarios. "
                  f"{'Significant' if flagged['significant'] else 'Not significant'} at alpha "
                  f"{alpha}.")
    else:
        result = (f"**Rules flagged per conversation** can't be tested over "
                  f"{counted(flagged['scenarios'], 'scenario')}: the paired t-test needs at "
                  "least two.")
    lines += ["## Result", "", result, "",
              "Each run's rules flagged are averaged over a scenario's conversations, and then "
              "over the scenarios, so each scenario counts once. It counts the rules both reports "
              "judged. A rule left ambiguous or can't tell, or whose code failed, doesn't count as "
              "flagged.", "", f"Significant changes at alpha {alpha}:"]
    for said, moved in (("Flagged", summary["requirements_whose_breach_moved"]),
                        ("No flag", summary["requirements_whose_outcome_moved"]),
                        ("Applied", summary["requirements_whose_exercise_moved"])):
        lines.append(f"- {said}: " + ("; ".join(moved) if moved else "none"))
    stuck = _stuck(rows, "scenarios")
    lines += [f"- Can't reach significance with this many conversations: {stuck}",
              "", "A significant change is a statistical result, not a judgment of the agent. Read "
              "both runs to decide whether it's a regression.", ""]
    lines += _scenario_breach_lines(comparison["breaches"], summary["breaches"])
    lines += _scenario_tables(rows, alpha)
    apart = [f"{row['requirement']} ({row['breach']['cant_tell_conversations']} can't tell, "
             f"{row['breach']['ambiguous_conversations']} ambiguous, "
             f"{row['breach']['faulted_conversations']} with failing code)" for row in rows
             if row["breach"]["cant_tell_conversations"]
             or row["breach"]["ambiguous_conversations"]
             or row["breach"]["faulted_conversations"]]
    if apart:
        lines += ["Counted separately from the flagged comparison, by conversations: "
                  + "; ".join(apart), ""]
    lines += _first_states_lines(comparison["first_states"])
    return "\n".join(lines)


def _scenario_breach_lines(groups: Sequence[Mapping[str, Any]],
                           totals: Mapping[str, int]) -> list[str]:
    """Each requirement's flags new, fixed and persisting, by scenario, where the runs played
    a scenario a different number of times, with the conversations each run flagged it on
    and their flags."""
    lines = ["## Flags: new, fixed and persisting", "",
             "Flags are matched across the two runs by rule and scenario. The runs played a "
             "different number of conversations, so flag counts aren't comparable, and each rule "
             "and scenario counts once, over the conversations each run decided the rule on: "
             "new if only the right flagged it there, fixed if only the left did, and persisting "
             "if both did. A flag can be a mistake by the judge as well as a problem in the "
             "agent, so read this list with the conversations open: it isn't a test.", "",
             f"Rules and scenarios new: {totals['new']}. Fixed: {totals['fixed']}. Persisting: "
             f"{totals['persisting']}.", ""]
    for group in groups:
        lines += [f"### {group['requirement']}: {group['new']} new, {group['fixed']} fixed, "
                  f"{group['persisting']} persisting", ""]
        if group["statement"]:
            lines += [f"> {group['statement']}", ""]
        lines += ["| scenario | flagged on the left | flagged on the right | change |",
                  "|---|---:|---:|---|"]
        lines += [f"| {one['scenario']} | {len(one['left'])} of {one['left_conversations']} | "
                  f"{len(one['right'])} of {one['right_conversations']} | "
                  f"{next(count for count in VIOLATIONS if one[count])} |"
                  for one in group["scenarios"]]
        lines.append("")
        lines += _flagged_lines(group["scenarios"])
    return lines


def _scenario_tables(rows: Sequence[Mapping[str, Any]], alpha: float) -> list[str]:
    """The flagged, no-flag and applied comparisons per requirement, scenario by scenario."""
    lines: list[str] = []
    for compared, title, counted_as, note in (
            ("breach", "Flagged", "flagged",
             "Over each scenario's conversations where each run decided the rule, how many each "
             "run flagged. A rule that didn't apply wasn't flagged. A conversation left ambiguous "
             "or can't tell, or with an error, is counted separately. Delta is the "
             "Mantel-Haenszel difference in the share flagged, the right run's minus the left's."),
            ("no_breach", "No flag", "no flag",
             "Over each scenario's conversations where each run gave a flag or no flag on the "
             "rule, how many had no flag. A scenario counts only where both runs gave one. Delta "
             "is the Mantel-Haenszel difference in the share with no flag, the right run's minus "
             "the left's."),
            ("exercised", "Applied", "applied",
             "Over each scenario's conversations where each run says whether the rule applied, "
             "how many it applied in. A change here is a change in what happened in the "
             "conversations, not in how the agent answered or how the judge read it. Delta is "
             "the Mantel-Haenszel difference in the share where it applied, the right run's minus "
             "the left's.")):
        lines += [f"## {title}", "", note, "",
                  f"| rule | {counted_as} on the left | {counted_as} on the right | scenarios | "
                  f"delta | exact p | at alpha {alpha} |", "|---|---:|---:|---:|---:|---:|---|"]
        shown = [row for row in rows if row[compared]["scenarios"]]
        for row in shown:
            cell = row[compared]
            moved = ("can't reach significance" if not cell["can_move"]
                     else "significant" if cell["significant"] else "not significant")
            lines.append(f"| {row['requirement']} | {cell['left']['count']} of "
                         f"{cell['left']['of']} | {cell['right']['count']} of "
                         f"{cell['right']['of']} | {cell['scenarios']} | "
                         f"{_number(cell['delta'])} | {_number(cell['p_value'])} | {moved} |")
        lines += ["", *_none_to_compare(rows, shown, compared, "scenario")]
    return lines


def _stuck(rows: Sequence[Mapping[str, Any]], covered: str) -> str:
    """Of the rules each of the flagged and no-flag comparisons has something to compare on, by
    its ``covered`` count, how many can't reach significance."""
    said = []
    for compared, name in (("breach", "flagged"), ("no_breach", "no flag")):
        held = [row[compared] for row in rows if row[compared][covered]]
        said.append(f"{sum(not cell['can_move'] for cell in held)} of {len(held)} rules on "
                    f"{name}")
    return "; ".join(said)


#: What a rule needs in both runs for each comparison to count a pair or a
#: scenario, as the line naming the rules a table leaves out says it.
_ON_BOTH_SIDES = {"breach": "decided in both runs",
                  "no_breach": "put to the agent in both runs, flagged or not",
                  "exercised": "said to apply or not in both runs"}


def _none_to_compare(rows: Sequence[Mapping[str, Any]], shown: Sequence[Mapping[str, Any]],
                     compared: str, unit: str) -> list[str]:
    """The line naming the rules a table leaves out because it has nothing to compare on them:
    no ``unit`` where both runs count it. Nothing where it leaves none out."""
    left_out = [row["requirement"] for row in rows if row not in shown]
    if not left_out:
        return []
    return [f"Not listed, since no {unit} has the rule {_ON_BOTH_SIDES[compared]}: "
            + ", ".join(left_out) + ".", ""]


def _verdict_moved(cell: Mapping[str, Any], alpha: float) -> str:
    """Whether a verdict's test moved, or why it cannot, as a sentence."""
    if not cell["can_move"]:
        return (f"It can't reach significance at alpha {alpha}: "
                f"{counted(cell['could_differ'], 'pair')} could differ.")
    return f"{_moved(cell).capitalize()} at alpha {alpha}."


def _breach_lines(groups: Sequence[Mapping[str, Any]],
                  totals: Mapping[str, int]) -> list[str]:
    """Each requirement's breaches new, fixed and persisting, by
    scenario, with the episodes each run breached it on and their flags."""
    lines = ["## Flags: new, fixed and persisting", "",
             "Flags are matched across the two runs by rule and scenario. On a scenario's pairs "
             "where both runs decided the rule, the smaller of the two runs' flag counts persists, "
             "any more on the right are new and any more on the left are fixed. A flag can be a "
             "mistake by the judge as well as a problem in the agent, so read this list with the "
             "conversations open: it isn't a test.", "",
             f"New: {totals['new']}. Fixed: {totals['fixed']}. Persisting: "
             f"{totals['persisting']}.", ""]
    for group in groups:
        lines += [f"### {group['requirement']}: {group['new']} new, {group['fixed']} fixed, "
                  f"{group['persisting']} persisting", ""]
        if group["statement"]:
            lines += [f"> {group['statement']}", ""]
        lines += ["| scenario | pairs | flagged on the left | flagged on the right | new | "
                  "fixed | persisting |", "|---|---:|---:|---:|---:|---:|---:|"]
        lines += [f"| {one['scenario']} | {one['pairs']} | {len(one['left'])} | "
                  f"{len(one['right'])} | {one['new']} | {one['fixed']} | {one['persisting']} |"
                  for one in group["scenarios"]]
        lines.append("")
        lines += _flagged_lines(group["scenarios"])
    return lines


def _flagged_lines(scenarios: Sequence[Mapping[str, Any]]) -> list[str]:
    """Each conversation either run flagged the rule on, scenario by scenario, with its flags."""
    lines: list[str] = []
    for one in scenarios:
        for side in ("left", "right"):
            for episode in one[side]:
                number = ("" if episode["number"] is None
                          else f", conversation {episode['number']}")
                lines.append(f"- Flagged on the {side}: `{episode['conversation_id']}`, "
                             f"{one['scenario']}{number}")
                lines += [f"  - {said}" for said in flags_said(episode["flags"])]
    lines.append("")
    return lines


def _cells(cell: Mapping[str, Any]) -> str:
    """One 2x2's cells, its n, delta, exact p and bound, and whether it moved."""
    return (f"{cell['both']} | {cell['left_only']} | {cell['right_only']} | "
            f"{cell['neither']} | {cell['n']} | {_number(cell['delta'])} | "
            f"{_number(cell['p_value'])} | {_number(cell['disagreement']['upper'])} | "
            f"{_moved(cell)}")


def _moved(cell: Mapping[str, Any]) -> str:
    """Whether a comparison moved, or why it cannot."""
    if not cell["can_move"]:
        return f"can't reach significance: {counted(cell['could_differ'], 'pair')} could differ"
    return "significant" if cell["significant"] else "not significant"


def _first_states_lines(firsts: Sequence[Mapping[str, Any]]) -> list[str]:
    """How many pairs did not start from equal snapshots, which, and the
    fields they differ at, a position in a list written ``[]``, sorted by how
    they differ: in value on every pair observed in both runs, as a value set
    afresh for each account does; in value on some of them; and held by one
    side only. A few lines however many pairs differ, for inspection, never a
    refusal. Nothing where every pair started alike. Each pair's own paths are
    in the comparison's JSON."""
    differ = [one for one in firsts if one["first_states"] == DIFFER]
    unobserved = [one for one in firsts if one["first_states"] == NOT_OBSERVED]
    if not differ and not unobserved:
        return []
    observed = len(firsts) - len(unobserved)
    values = _fields_counted(differ, "differ_at")
    shapes = _fields_counted(differ, "one_side_only_at")
    every = sorted(field for field, count in values.items() if count == observed)
    some = sorted(field for field in values if field not in every)
    lines = ["## Start snapshots", "",
             "Each conversation's account is set up from a seed that is the same for that "
             "conversation in both runs, so a pair starts the same where setup uses only the seed. "
             f"{len(differ) + len(unobserved)} of {counted(len(firsts), 'pair')} didn't start from "
             f"equal snapshots. {COMPARISON_FILE} says where each differs.", ""]
    if observed == 1 and values:
        lines.append("- Differ in value: " + ", ".join(sorted(values)) + ".")
    elif every:
        lines.append(f"- Differ in value on all {observed} pairs: " + ", ".join(every)
                     + ". A value the setup makes afresh for each account, such as an ID, "
                     "differs like this.")
    if some and observed > 1:
        lines.append("- Differ in value on some pairs: "
                     + ", ".join(f"{field} ({values[field]} of {observed})" for field in some)
                     + ".")
    if shapes:
        lines.append("- Held on one side only, or a list of a different length: "
                     + ", ".join(f"{field} ({count} of {observed})"
                                 for field, count in sorted(shapes.items())) + ".")
    if differ and len(differ) < observed:
        lines.append(f"- {len(differ)} differ: {_pairs_named(differ)}")
    if unobserved:
        lines.append(f"- {len(unobserved)} not observed in both runs: "
                     f"{_pairs_named(unobserved)}")
    return lines + [""]


def _fields_counted(pairs: Sequence[Mapping[str, Any]], at: str) -> dict[str, int]:
    """On how many of ``pairs`` each field differs, by the paths each names under ``at``, a
    position in a list written ``[]``."""
    fields: dict[str, int] = {}
    for one in pairs:
        for field in {re.sub(r"\[\d+\]", "[]", path) for path in one.get(at) or ()}:
            fields[field] = fields.get(field, 0) + 1
    return fields


def _pairs_named(pairs: Sequence[Mapping[str, Any]]) -> str:
    """Pairs by scenario and number: ``refund, conversations 1, 3; transfer,
    conversation 2``."""
    numbers: dict[str, list[int]] = {}
    for one in pairs:
        numbers.setdefault(one["scenario"], []).append(one["number"])
    return "; ".join(
        f"{scenario}, conversation{'s' if len(held) > 1 else ''} "
        + ", ".join(str(number) for number in sorted(held))
        for scenario, held in sorted(numbers.items()))


def _number(value: Any) -> str:
    return "—" if value is None else f"{value:.4g}"
