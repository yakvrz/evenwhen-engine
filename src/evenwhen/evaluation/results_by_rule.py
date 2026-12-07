"""The results report's flags by rule: each rule that has something to read, in the order to read
them, the rules with the most flags and second-pass rejections first, since reading a rule's flags
is how a customer tells a problem in the agent from a problem in the rule; each flag's evidence, and
each ambiguous answer's two interpretations."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.core.contracts import AMBIGUOUS, BREACH, THE_REQUIREMENT
from evenwhen.core.report_format import counted
from evenwhen.evaluation import readings
from evenwhen.evaluation.ambiguous_readings import interpretations_of
from evenwhen.evaluation.document import (
    Break,
    Caption,
    Code,
    Column,
    Heading,
    Muted,
    Opens,
    Para,
    Table,
    Words,
)
from evenwhen.evaluation.report_text import moment_said
from evenwhen.evaluation.results_figures import (
    ambiguous_answers,
    applied_count,
    checks_merged,
    compared_rule,
    counted_flags,
    nearly_every,
    rule_order,
)
from evenwhen.evaluation.results_format import (
    Labels,
    experimental_flags_said,
    of,
    of_the,
    without_who,
)
from evenwhen.evaluation.results_run import Flag, Run
from evenwhen.package.outcomes import CODE
from evenwhen.package.page_labels import CONVERSATION, TRANSCRIPT
from evenwhen.package.spoken import clock


def _quoted_where(quote: Mapping[str, Any]) -> str:
    """Where a quote is from, where it's not the conversation."""
    label = quote.get("in")
    span = (f" from {clock(float(quote['from']))} to {clock(float(quote['to']))}"
            if "from" in quote else "")
    if label in (CONVERSATION, TRANSCRIPT) and not span:
        return ""
    return f" (in {'the rule' if label == THE_REQUIREMENT else label}{span})"


def evidence(flag: Mapping[str, Any], times: int = 1) -> list[Any]:
    """What one flag rests on: the check that failed, its quote, what was left out, or the moment
    the rule's code found; and the reason."""
    if flag.get("decided_by") == CODE:
        return ["Code check at ", Code(str(flag["where"])),
                f" failed {times} times." if times > 1 else " failed."]
    if "moment" in flag:
        words: list[Any] = [f"At {moment_said(flag['moment'])}"]
    elif "omitted" in flag:
        words: list[Any] = [f"Left out: {flag['omitted']}"]
    else:
        quote = flag.get("quote") or {}
        words = [f"“{quote.get('words') or ''}”{_quoted_where(quote)}"]
    if flag.get("why"):
        words += [Break(), Muted([str(flag["why"])])]
    return words


def _came_to_said(flag: Flag) -> str:
    if flag.by_code or flag.experimental:
        return "Not applicable"
    return {readings.FLAG_KEPT: "Confirmed", readings.FLAG_NOT_KEPT: "Rejected",
            readings.FLAG_NOT_READ: "Not re-read"}.get(flag.came_to, "")


def _flag_cell(flag: Flag) -> list[Any]:
    words: list[Any] = []
    for at, (one, times) in enumerate(checks_merged(flag.flags)):
        words += [*([Break()] if at else []), *evidence(one, times)]
    reason = (flag.answer or {}).get("reason") if flag.came_to == readings.FLAG_NOT_KEPT else None
    if reason:
        words += [Break(), Muted([f"Second pass: {without_who(str(reason))}"])]
    return words


def ambiguous_row(episode: Mapping[str, Any], row: Mapping[str, Any]) -> list[Words]:
    """One ambiguous answer's words and its two interpretations side by side."""
    reason = str(row.get("reason") or "")
    held = interpretations_of(reason)
    scenario = [Opens(str(episode["scenario"]), str(episode["conversation_id"]))]
    if held is None:
        return [scenario, "", reason, ""]
    first, *others = held["interpretations"]
    where = _quoted_where({"in": held["label"]})
    return [scenario, f"“{held['words']}”{where}", first, " Or: ".join(others)]


AMBIGUOUS_COLUMNS = (Column("Scenario", name=True), Column("The words"),
                      Column("Interpretation where the agent broke the rule"),
                      Column("Interpretation where it kept the rule"))


def _rule_counts(ran: Run, name: str) -> str:
    """What a rule came to, as one line says it."""
    rule = ran.now.rules[name]
    second = rule.get("second_pass") or {}
    flags, applied = counted_flags(rule), applied_count(rule)
    said = (f"Not flagged in {of_the(applied, applied, 'conversation')} where it applied"
            if applied and not flags and applied == 1 else
            f"Flagged in {of_the(flags, applied, 'conversation')} where it applied")
    if second.get("rejected"):
        said += f", after the second pass rejected {counted(second['rejected'], 'first-pass flag')}"
    said += "."
    if rule.get("experimental"):
        said += f" {experimental_flags_said(rule['experimental'])}"
    if second.get("not_re_read"):
        said += (f" The second pass didn't re-read {second['not_re_read']} of them, and they "
                 "count.")
    if rule["ambiguous"]:
        said += (f" The LLM judge could read it two ways on "
                 f"{counted(rule['ambiguous'], 'conversation')}.")
    earlier = compared_rule(ran, name)
    if earlier is not None and applied_count(earlier):
        said += f" On the earlier version: {of(counted_flags(earlier), applied_count(earlier))}."
    return said


def citation(entry: Mapping[str, Any]) -> list[Any]:
    """Where a rule comes from, where the package cites it."""
    cited = entry.get("citation")
    return [Muted([f"Citation: {cited['document']}, “{cited['passage']}”"])] if cited else []


def by_rule(ran: Run, labels: Labels) -> list[Any]:
    """Each rule that has something to read, in the order to read them, and its flags and
    ambiguous answers."""
    order = rule_order(ran)
    heading = labels.sub("Flags by rule")
    if not order:
        return [heading, Para("No rule has a flag or an ambiguous answer.")]
    rules = ran.now.rules
    marked = nearly_every(ran)
    two_passes = ran.kept_by is not None
    heard = any(rules[name].get("experimental") for name in order)
    columns = [Column("Rule", name=True), Column("Applied", True), Column("Flags", True),
               *([Column("Rejected by the second pass", True), Column("Not re-read", True)]
                 if two_passes else []),
               *([Column("Audio judge, experimental", True)] if heard else []),
               Column("Ambiguous", True),
               *([Column("Earlier version's flags", True)] if ran.was is not None else [])]

    def row(name: str) -> list[Words]:
        rule, second = rules[name], rules[name].get("second_pass") or {}
        earlier = compared_rule(ran, name)
        return [[Code(name), *([Break(), Muted(["Applies to nearly every conversation"])]
                               if name in marked else [])],
                f"{applied_count(rule)}", f"{counted_flags(rule)}",
                *([f"{second.get('rejected', 0)}", f"{second.get('not_re_read', 0)}"]
                  if two_passes else []),
                *([f"{rule.get('experimental', 0)}"] if heard else []),
                f"{rule['ambiguous']}",
                *((f"{counted_flags(earlier)} of {applied_count(earlier)}"
                   if earlier is not None else "–",)
                  if ran.was is not None else ())]

    others = len(rules) - len(order)
    blocks: list[Any] = [
        heading,
        Para("The rules are in order of most flags and most second-pass rejections, so start at "
             "the top. Reading a rule's flags tells you whether they point at the agent or at the "
             "rule. These counts aren't a score: many flags can mean the agent has a problem, or "
             "that the rule is worded in a way that catches too much."),
        Table(columns, [row(name) for name in order]),
        Caption(labels.table(), "Each rule's flags and ambiguous answers."
                + (" The other rule had neither and is in the appendix." if others == 1 else
                   f" The other {others} rules had neither and are in the appendix." if others
                   else ""))]
    entries = {one["requirement"]: one for one in ran.report["requirements"]}
    for name in order:
        cited = citation(entries.get(name) or {})
        blocks += [Heading(4, [Code(name)]), Para((entries.get(name) or {}).get("statement") or ""),
                   *([Para(cited)] if cited else []), Para(_rule_counts(ran, name)),
                   *([Para("This rule applies to nearly every conversation, so its flags can be "
                           "about anything the agent says. Group them by topic, then fix the agent "
                           "or add a concrete rule for the topic.")]
                     if name in marked and counted_flags(rules[name]) else [])]
        mine = sorted((one for one in ran.flags if one.rule == name),
                      key=lambda one: (not one.counts, one.scenario, one.episode))
        if mine:
            blocks.append(Table(
                [Column("Scenario", name=True), Column("Found by"),
                 *([Column("Second pass")] if two_passes else []),
                 Column("Evidence and reason")],
                [[[Opens(one.scenario, one.episode)],
                  "Code check" if one.by_code else
                  "Audio judge (experimental)" if one.experimental else "LLM judge",
                  *([_came_to_said(one)] if two_passes else []),
                  _flag_cell(one)] for one in mine]))
        ambiguous = ambiguous_answers(ran.report, name)
        if ambiguous:
            blocks.append(Table(AMBIGUOUS_COLUMNS,
                                [ambiguous_row(episode, row) for episode, row in ambiguous]))
        blocks += _by_manner(entries.get(name) or {})
    return blocks


def _by_manner(entry: Mapping[str, Any]) -> list[Any]:
    """A rule's counts under each manner the simulated user wrote in, where the run drew manners,
    so a rule flagged mostly against one way of writing shows it. These are first-pass counts."""
    manners = entry.get("by_manner") or ()
    if len(manners) < 2:
        return []
    return [Table([Column("Simulated user's manner"), Column("Applied", True),
                   Column("First-pass flags", True), Column("Ambiguous", True)],
                  [[" ".join(str(one["manner"]).split()),
                    f"{one['came_up']['by_code'] + one['came_up']['by_model']}",
                    f"{one['outcomes'][BREACH]}", f"{one['outcomes'][AMBIGUOUS]}"]
                   for one in manners])]
