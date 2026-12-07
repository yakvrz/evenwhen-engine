"""What a candidate flags that a baseline does not, as text to read (:func:`render_new_flags`),
and what fails ``compare --new --fail-on-regression`` (:func:`regression_said`)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import EXPERIMENTAL_MEANS
from evenwhen.core.report_format import counted, listed
from evenwhen.evaluation.comparison_stats import rules_that_rose
from evenwhen.evaluation.comparison_text import flags_counted
from evenwhen.evaluation.new_flags import ADVISED_PER_SCENARIO, NO_CALL, REFUSED, WENT_THROUGH
from evenwhen.evaluation.readings import FLAG_KEPT, FLAG_NOT_KEPT, FLAG_NOT_READ
from evenwhen.evaluation.report_text import flags_said
from evenwhen.package.outcomes import CODE


def _side_said(name: str, held: Mapping[str, Any]) -> str:
    """One version's line: where its runs are, how many conversations it holds, who judged it and
    how many things it left undecided."""
    versions = (f", agent version {listed(held['agent_versions'])}"
                if held["agent_versions"] else "")
    judged = f", judged by {listed(held['judged_by'])}" if held["judged_by"] else ""
    return (f"- {name}: `{held['at']}`{versions}: "
            f"{counted(sum(held['conversations'].values()), 'conversation')} in "
            f"{counted(held['runs'], 'run')}{judged}. Undecided: {held['not_decided']}.")


def _words_said(baseline: Mapping[str, Any], candidate: Mapping[str, Any]) -> str:
    """How much the agent says on each version, and why that bears on the flags."""
    was, now = (one["agent_words_per_conversation"] for one in (baseline, candidate))
    moved = f" ({now / was - 1:+.0%})" if was else ""
    return (f"The agent says {now:,} words per conversation on this version and {was:,} on the "
            f"earlier version{moved}. Flags on rules with no condition in code tend to rise the "
            "more it says, so take a change in length into account when reading them.")


def _behind_said(conversations: Mapping[str, int]) -> list[str]:
    """How many conversations the earlier version has per scenario, and, where that is few, what to
    do about it."""
    counts = set(conversations.values())
    said = (f"The earlier version has {counted(next(iter(counts)), 'conversation')} per scenario, "
            f"across {counted(len(conversations), 'scenario')}." if len(counts) == 1
            else "Conversations per scenario on the earlier version: " + ", ".join(
                f"{scenario} {count}" for scenario, count in sorted(
                    conversations.items(), key=lambda one: (one[1], one[0]))) + ".")
    if max(counts, default=0) >= ADVISED_PER_SCENARIO:
        return [said, ""]
    return [f"{said} Play about {ADVISED_PER_SCENARIO} per scenario on the baseline: with fewer, a "
            "problem that shows up only some of the time can look new.", ""]


def _found_by(row: Mapping[str, Any]) -> str:
    """What found a flag, as a sentence says it."""
    return ("a code check" if row["decided_by"] == CODE
            else f"the LLM judge ({row['decided_by']})")


#: What a row says of the tool call its flag rests on; nothing where the flag rests on none.
_TOOL_CALL_SAID = {WENT_THROUGH: " The tool call it rests on went through.",
                   REFUSED: " The tool call it rests on didn't go through.", NO_CALL: ""}


def _flag_row_lines(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Each row: its rule, scenario and conversation, what found it, whether the tool call it rests
    on went through, why it has no earlier result where it has none, and its evidence. What a code
    check read is in the JSON, not here."""
    lines: list[str] = []
    for row in rows:
        lines.append(f"- `{row['requirement']}` on `{row['scenario']}`: conversation "
                     f"`{row['conversation_id']}` of `{row['run']}`, found by {_found_by(row)}."
                     + _TOOL_CALL_SAID[row["tool_call"]]
                     + (f" Not compared because {row['why']}." if "why" in row else "")
                     + (" Not re-read by the second pass." if row.get("not_re_read") else ""))
        lines += [f"  - {one}" for one in flags_said(row["flags"])]
    return [*lines, ""] if lines else []


def _experimental_new_said(experimental: Mapping[str, int]) -> list[str]:
    """The line ``compare --new`` prints of each version's flags from the audio judge, which are
    in no list or rate here; nothing where neither has one."""
    if not any(experimental.values()):
        return []
    return [f"Flags from the audio judge are experimental, so they aren't listed or counted here: "
            f"{experimental['candidate']} on this version, {experimental['baseline']} on the "
            f"earlier version. {EXPERIMENTAL_MEANS}", ""]


def _second_pass_said(held: Mapping[str, Any]) -> list[str]:
    """Who re-read the flags, what that does to the list, and what it came to on each version."""
    def side(name: str, came_to: Mapping[str, int]) -> str:
        return (f"- {name}: {counted(sum(came_to.values()), 'flag')} from the LLM judge: "
                f"{came_to[FLAG_KEPT]} confirmed, {came_to[FLAG_NOT_KEPT]} rejected, "
                f"{came_to[FLAG_NOT_READ]} not re-read.")

    return [f"Second pass by {held['annotator']}. A flag from the LLM judge counts if the second "
            "pass confirmed it or hasn't re-read it. A flag from a code check always counts.",
            side("This version", held["candidate"]), side("Earlier version", held["baseline"]), ""]


def _p(value: float) -> str:
    """A p-value as the comparison prints it."""
    return "< 0.0001" if value < 0.0001 else f"{value:.4f}"


def rate_rise_said(row: Mapping[str, Any]) -> str:
    """One rule's rise: its flagged conversations on each version, over how many scenarios, and
    its p-values."""
    before, after = row["baseline"], row["candidate"]
    return (f"`{row['requirement']}`: flagged on {before['flagged']} of {before['of']} "
            f"conversations on the earlier version and {after['flagged']} of {after['of']} on "
            f"this version, over {counted(row['scenarios'], 'scenario')}; adjusted p "
            f"{_p(row['adjusted_p_value'])} (p {_p(row['p_value'])})")


def regression_said(comparison: Mapping[str, Any]) -> list[str]:
    """What fails ``compare --new --fail-on-regression``, one line each: every new flag from a
    code check, and every rule whose flag rate rose significantly. Empty where nothing does."""
    return ([f"new flag from a code check: `{row['requirement']}` on `{row['scenario']}`, "
             f"conversation `{row['conversation_id']}` of `{row['run']}`"
             for row in comparison["new_code_flags"]]
            + [f"flag rate rose: {rate_rise_said(row)}" for row in rules_that_rose(comparison)])


def _rate_lines(rates: Mapping[str, Any], rose: Sequence[Mapping[str, Any]]) -> list[str]:
    """The rules whose flag rate rose, ``rose``, and how ``rates`` were tested."""
    return [f"## Rules whose flag rate rose: {len(rose)}", "",
            "Each rule's share of conversations flagged on this version against the earlier one, "
            "compared within each scenario both versions judged it on, with a one-sided exact "
            "Cochran-Mantel-Haenszel test and Holm's correction over the "
            f"{counted(len(rates['rules']), 'rule')} with a flag on either version. A rule is "
            f"listed where its adjusted p-value is at most {rates['alpha']:g}.", "",
            *(f"- {rate_rise_said(row)}." for row in rose), *([""] if rose else [])]


def _quoted(text: str) -> str:
    """A description as a line quotes it; "none" where there is none."""
    return f'"{text}"' if text else "none"


def _tool_said(changed: Mapping[str, Any]) -> str:
    """What changed in one tool's declaration, as a line says it."""
    said = []
    if changed["description"]:
        said.append(f"description changed from {_quoted(changed['description']['baseline'])} to "
                    f"{_quoted(changed['description']['candidate'])}")
    said += [f"parameter `{one}` added" for one in changed["parameters_added"]]
    said += [f"parameter `{one}` removed" for one in changed["parameters_removed"]]
    said += [f"parameter `{one['name']}` description changed from {_quoted(one['baseline'])} to "
             f"{_quoted(one['candidate'])}" for one in changed["parameters_changed"]]
    return f"- `{changed['name']}`: " + "; ".join(said) + "."


def _models_said(models: Mapping[str, Sequence[str]]) -> list[str]:
    """The models each version's spans named, in a line."""
    before, after = (listed(list(models[side])) or "none recorded"
                     for side in ("baseline", "candidate"))
    if not models["baseline"] and not models["candidate"]:
        return []
    if before == after:
        return [f"Models the agent called: {after}, on both versions.", ""]
    return [f"Models the agent called: {after} on this version, {before} on the earlier "
            "version.", ""]


def _one_side_said(what: str, recorded_by: Sequence[str]) -> str:
    """That only one version recorded ``what``, so it isn't compared."""
    side = "this version's" if recorded_by == ["candidate"] else "the earlier version's"
    return (f"Only {side} conversations recorded the agent's {what}, so they can't be "
            "compared.")


def _agent_lines(changes: Mapping[str, Any]) -> list[str]:
    """What changed on the agent's side: its instructions as a diff, its tools, and the models
    it called."""
    lines = ["## Changes to the agent", ""]
    if not changes["recorded"]:
        return [*lines, "Neither version's conversations recorded the agent's instructions or "
                        "tools, so changes to them can't be shown.", "",
                *_models_said(changes["models"])]
    told, tools = changes["instructions"], changes["tools"]
    lines += ["From the instructions, tools and model calls the agent reported in each version's "
              "conversations.", ""]
    if len(told["recorded_by"]) < 2:
        lines += [_one_side_said("instructions", told["recorded_by"]) if told["recorded_by"]
                  else "Neither version's conversations recorded the agent's instructions.", ""]
    elif told["changed"]:
        lines += ["The instructions changed:", "", "```diff", told["diff"], "```", ""]
    else:
        lines += ["The instructions are the same on both versions.", ""]
    lines += [f"- `{one['run']}` reported {one['texts']} different instruction texts on "
              f"{'this' if one['side'] == 'candidate' else 'the earlier'} version; the diff "
              "uses the first." for one in told["several"]]
    lines += [""] if told["several"] else []
    if len(tools["recorded_by"]) < 2:
        lines += [_one_side_said("tools", tools["recorded_by"]) if tools["recorded_by"]
                  else "Neither version's conversations recorded the agent's tools.", ""]
    elif not (tools["added"] or tools["removed"] or tools["changed"]):
        lines += ["The tools are the same on both versions.", ""]
    else:
        lines += ["Tools:", ""]
        lines += [f"- `{name}`: added." for name in tools["added"]]
        lines += [f"- `{name}`: removed." for name in tools["removed"]]
        lines += [_tool_said(one) for one in tools["changed"]]
        lines.append("")
    return [*lines, *_models_said(changes["models"])]


def _cited_lines(cited: Sequence[Mapping[str, Any]]) -> list[str]:
    """The rules whose cited passage changed, for review."""
    if not cited:
        return []
    lines = [f"## Rules whose cited passage changed: {len(cited)}", "",
             "The passage each of these rules cites isn't in this version's text of its document. "
             "Review each: rewrite the rule if it no longer says what its source says, or, if it "
             "still holds, cite the new words in `citations.json`.", ""]
    for one in cited:
        now = " ".join(f"\u201c{unit}\u201d" for unit in one["now"])
        lines.append(f"- `{one['requirement']}`, citing {one['document']}: "
                     f"\u201c{one['passage']}\u201d. "
                     + (f"Where it was, this version reads: {now}" if now
                        else "It isn't in the earlier version's text either."))
    return [*lines, ""]


def _affected_lines(comparison: Mapping[str, Any]) -> list[str]:
    """The scenarios this version didn't play that the change may affect."""
    unplayed, affected = comparison["baseline_scenarios_not_played"], comparison["may_be_affected"]
    if not unplayed:
        return []
    lines = [f"## Scenarios not played that the change may affect: {len(affected)}", "",
             f"This version didn't play {counted(len(unplayed), 'scenario')} the earlier version "
             "did. These are the ones whose conversations on the earlier version called a tool "
             "whose declaration changed or was removed, or that cover a rule whose cited passage "
             "changed. Play them too if that matters.", ""]
    lines += [f"- `{one['scenario']}`: " + "; ".join(
                  ([f"called {listed([f'`{tool}`' for tool in one['tools']])}"]
                   if one["tools"] else [])
                  + ([f"covers {listed([f'`{rule}`' for rule in one['rules']])}"]
                     if one["rules"] else [])) + "."
              for one in affected]
    lines += [""] if affected else []
    if comparison["agent_changes"]["instructions"]["changed"]:
        lines += ["The agent's instructions changed too, so any scenario not played may be "
                  "affected.", ""]
    return lines


def render_new_flags(comparison: Mapping[str, Any], *, customer: bool = False) -> str:
    """The comparison to read: how many flags are new and how many rules' flag rates rose, each
    version, the second pass where there is one, how thin the earlier version is, then the new
    flags from code checks, the rules whose flag rate rose, the new flags from the LLM judge, the
    flags with no earlier result, and the rules left out; for a ``customer``, naming no form of a
    command."""
    baseline, candidate = comparison["baseline"], comparison["candidate"]
    unplayed = comparison["baseline_scenarios_not_played"]
    code, judge = comparison["new_code_flags"], comparison["new_flags"]
    rose = rules_that_rose(comparison)
    opening = ("This version has no new flags." if not code and not judge else
               f"This version has {counted(len(code) + len(judge), 'new flag')}: "
               f"{len(code)} from code checks and {len(judge)} from the LLM judge.")
    opening += (f" The flag rate rose significantly on {counted(len(rose), 'rule')}." if rose
                else " No rule's flag rate rose significantly.")
    lines = [f"# New flags compared with the earlier version: {comparison['package_name']}", "",
             f"{opening} A flag is new when this version has it on a rule and scenario where the "
             "earlier version has none.", "",
             _side_said("This version", candidate)
             + (f" It didn't play {len(unplayed)} of the earlier version's "
                f"{counted(len(baseline['conversations']), 'scenario')}." if unplayed else ""),
             _side_said("Earlier version", baseline), "",
             _words_said(baseline, candidate), "",
             f"Compared on {counted(comparison['outcomes_compared'], 'answer')}: each is a flag or "
             "no flag from this version on a rule and scenario the earlier version also judged.",
             "",
             *(_second_pass_said(comparison["second_pass"]) if "second_pass" in comparison
               else (flags_counted(None), "")),
             *_experimental_new_said(comparison["experimental"]),
             *_behind_said(baseline["conversations"]),
             *_agent_lines(comparison["agent_changes"]),
             *_cited_lines(comparison["citations_changed"]),
             *_affected_lines(comparison),
             f"## New flags from code checks: {len(code)}", "",
             "On these rules and scenarios, the earlier version has no flag from a code check."
             + ("" if customer else " `--json` gives what each check read."), "",
             *_flag_row_lines(code),
             *_rate_lines(comparison["flag_rates"], rose),
             f"## New flags from the LLM judge: {len(judge)}", "",
             "On these rules and scenarios, the earlier version has no flag at all.", "",
             *_flag_row_lines(judge)]
    if comparison["no_baseline"]:
        lines += [f"## Flags with no earlier result: {len(comparison['no_baseline'])}", "",
                  "The earlier version has nothing to compare these with, so they don't count as "
                  "new.", "", *_flag_row_lines(comparison["no_baseline"])]
    if comparison["left_out"]:
        lines += [f"## Rules left out: {len(comparison['left_out'])}", "",
                  "Rules are matched by their wording, so these can't be compared.", "",
                  *(f"- `{one['requirement']}`: {one['why']}"
                    + (f"; {counted(one['flags'], 'flag')} on this version"
                       if one["flags"] else "") for one in comparison["left_out"]), ""]
    return "\n".join(lines)
