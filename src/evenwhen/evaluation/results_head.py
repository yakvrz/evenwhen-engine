"""The front of the results report: the run details, the summary, and the interpretation where one
is given.

**What the summary says** is generated from the run's numbers and facts alone. It states no cause. A
reading of the flags belongs in the interpretation, which a person or a coding agent writes and the
report copies.

**The model cost** is what the report's model calls cost, by model, as ``report.json`` records it,
and what the agent's own model calls cost at the rate table's rate, as its spans record them
(:func:`~evenwhen.core.model_rates.agent_spend`). Where the report's cost was given without
money, by a service that charges by use, the run details give what the run is charged instead."""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from evenwhen.core import model_rates
from evenwhen.core.contracts import BRIEF_CHECK_STAGE, HEARING_STAGE, JUDGE_STAGE, TRANSCRIBER_STAGE
from evenwhen.core.report_format import counted, listed, price_said
from evenwhen.episodes.reported_system import NO_SPANS_EXPORTED
from evenwhen.evaluation.document import Abstract, Code, Fields, Para, Strong, Words, Written
from evenwhen.evaluation.judge_names import ANSWERED_BY
from evenwhen.evaluation.judge_setup import reader_name, setup_of
from evenwhen.evaluation.models_run_on import simulated_user_of
from evenwhen.evaluation.report_readers import judge_answered, rules_not_applied
from evenwhen.evaluation.results_charged import (
    FIRST_JUDGING,
    JUDGING,
    SAMPLE,
    SECOND_PASS,
    Pass,
)
from evenwhen.evaluation.results_charged import charged as charged_of
from evenwhen.evaluation.results_figures import (
    answers_undecided,
    counted_flags,
    flags_difference,
    flags_on,
    nearly_every,
    rule_changes,
    scenario_counts,
)
from evenwhen.evaluation.results_format import (
    Labels,
    code_words,
    experimental_flags_said,
    of_the,
    pct,
    per_scenario,
    sentence,
)
from evenwhen.evaluation.results_run import Run, SecondPass, reached_at
from evenwhen.runs.withheld import states_no_money


def _signed(value: float) -> str:
    return f"{value:.2f}".replace("-", "−")


def _judge_of(report: Mapping[str, Any]) -> str | None:
    """The LLM judge that answered in a report; None where none did, so only code decided, or
    it names several."""
    rows = {one.get("model") for one in (report.get("cost") or {}).get("models") or ()
            if one.get("stage") == JUDGE_STAGE and one.get("model")}
    return (judged_by(reader_name(setup_of(report)))
            if len(rows) == 1 and judge_answered(report) else None)


def judged_by(name: str) -> str:
    """Who judged, where an answers file that names nobody stands in for a model."""
    return "an answers file" if name == ANSWERED_BY else name


def agent_name(report: Mapping[str, Any]) -> str:
    """The agent by the service its spans name, or else by its package."""
    services = (report.get("system_under_test") or {}).get("services") or ()
    return listed([str(one["name"]) for one in services if one.get("name")]) or str(
        report["package_name"])


def agent_said(report: Mapping[str, Any]) -> str:
    """The agent, as its spans report it, or why which models it used isn't known."""
    system = report.get("system_under_test") or {}
    named = agent_name(report)
    if system.get("why") is None and system.get("models"):
        services = [" ".join(str(part) for part in (one["name"], one.get("version"))
                             if part is not None)
                    for one in system.get("services") or () if one.get("name")]
        return f"{listed(services) or named}, on {listed(system['models'])}"
    if system.get("why") == NO_SPANS_EXPORTED or not system:
        return named
    return f"{named}. Which models it used isn't known: {system['why']}."


def _version_said(ran: Run) -> list[Any]:
    report = ran.report
    played = (ran.lineage.get("config") or {}).get("agent") or {}
    version = (report.get("run") or {}).get("agent_version") or played.get("agent_version")
    mutant = report.get("mutant")
    if mutant is not None:
        return [Code(str(mutant["agent_version"])), ": a copy of ", Code(str(mutant["of"])),
                " with a fault injected on purpose to break ", *code_words(mutant["breaks"])]
    if not version:
        return (["Not named."] if ran.customer is not None else
                ["Not named. Pass ", Code("--agent-version"), " to ", Code("evenwhen run"),
                 " to record it."])
    return [Code(str(version))]


def _earlier_said(ran: Run) -> list[Any]:
    side = ran.comparison["baseline"]
    versions = [Code(one) for one in side["agent_versions"]]
    named: list[Any] = []
    for at, one in enumerate(versions):
        named += [", " if at else "", one]
    ids = list(dict.fromkeys(str((report.get("run") or {}).get("run_id"))
                             for _, _, report in ran.was.judged))
    runs: list[Any] = ["run ", Code(ids[0])] if len(ids) == 1 else [counted(len(ids), "run")]
    return [*named, ", ", *runs] if named else runs


def _conversations_said(ran: Run) -> str:
    now = (f"{ran.now.conversations:,} on this version, "
           f"{per_scenario(scenario_counts(ran.report), noun=False)}")
    if ran.was is None:
        return now
    held = ran.comparison["baseline"]["conversations"]
    return (f"{now}; {ran.was.conversations:,} on the earlier version, "
            f"{per_scenario(held, noun=False)}")


def _judge_said(ran: Run) -> str:
    report = ran.report
    named = _judge_of(report)
    heard = sorted({one["model"] for one in (report.get("cost") or {}).get("models") or ()
                    if one.get("stage") == HEARING_STAGE and one.get("calls")})
    said = f"Code checks, then {named}" if named else "Code checks"
    if heard:
        said += f", and {listed(heard)} on the rules that need the recording"
    if ran.kept_by:
        said += f", then {ran.kept_by} on its flags"
    return said


def _model_cost_said(ran: Run) -> Words:
    """What this report's model calls cost, by model, as its cost records them; what the judging
    passes before it cost, where it records that; and what the agent's own model calls cost, as
    its spans record them on the run's conversations."""
    cost = ran.report.get("cost") or {}
    lines = [*({"stage": stage, **cost[stage]} for stage in ("simulated_user", TRANSCRIBER_STAGE)
               if stage in cost), *(cost.get("models") or ())]
    by_model = [f"{one['model']} as the {_stage_named(str(one['stage']))} "
                + ("not known" if one.get("usd") is None else _usd4(float(one["usd"])))
                for one in lines if one.get("calls")]
    said = (f"{_usd4(float(cost['usd']))} for Evenwhen's " if cost.get("usd") is not None
            else f"Not known ({cost.get('why')}) for Evenwhen's ")
    said += counted(int(cost.get("calls") or 0), "model call")
    said += f": {', '.join(by_model)}." if by_model else "."
    if "earlier_usd" in cost:
        earlier = cost["earlier_usd"]
        said += (" The judging passes before this one: "
                 + ("not known." if earlier is None else f"{_usd4(float(earlier))}."))
    said += _agent_spend_said(ran)
    return [said, " ", Code("evenwhen cost"), " gives the run's model cost over every pass."]


def _agent_spend_said(ran: Run) -> str:
    """What the agent's own model calls cost, as its spans record them on the run's
    conversations, as a sentence after another; nothing where they record none."""
    spent = model_rates.agent_spend(turn for row in ran.rows for turn in row.get("turns") or ())
    if not spent["model_calls"]:
        return ""
    on = f"{counted(spent['model_calls'], 'call')} on {', '.join(spent['models']) or '-'}"
    return (f" The agent's own model calls, on your key: {on}, not priced: {spent['why']}."
            if spent["usd"] is None else
            f" The agent's own model calls, on your key: {_usd4(float(spent['usd']))} for "
            f"{on}, at the rate table's rate.")


def _unit_said(unit: str, count: float) -> str:
    """How many of a unit a fee is charged for, as a sentence says it."""
    if unit == "seconds":
        return f"{count:g} seconds of calls"
    if unit == "simulated_user_replies":
        return counted(int(count), "simulated user reply", "simulated user replies")
    return counted(int(count), "rule judged", "rules judged")


def _made_of(one: Pass) -> str:
    """What a pass's charge is made of, as a sentence goes on after its price; empty where it
    priced nothing."""
    fees = [f"{price_said(usd)} for {_unit_said(unit, count)}" for unit, count, usd in one.fees]
    parts = []
    if len(fees) > 1:
        parts.append(f"{price_said(sum(usd for _, _, usd in one.fees))} in Evenwhen's fees "
                     f"({listed(fees)})")
    elif fees:
        parts.append(f"{fees[0]} in Evenwhen's fees")
    if one.model_usd is not None:
        parts.append(f"{price_said(one.model_usd)} for the models")
    beyond = one.beyond_usd
    if beyond is not None and abs(beyond) >= 0.000001:
        parts.append(f"{price_said(abs(beyond))} {'beyond' if beyond > 0 else 'less than'} "
                     "what this report prices")
    if len(parts) == 1 and one.model_usd is not None:
        return ": the models' cost"
    return f": {listed(parts)}" if parts else ""


#: How the Charged row names a pass, by what it was.
_PASS_NAMED = {FIRST_JUDGING: "the run and its first judging", JUDGING: "this judging",
               SECOND_PASS: "this second pass", SAMPLE: "this sample"}
_LATER_NAMED = {JUDGING: "a later judging", SECOND_PASS: "the second pass", SAMPLE: "a sample"}


def _charged_said(ran: Run) -> str | None:
    """What the run is charged, as its reports state it: in all, what this report's pass added
    and what that is made of, each pass after it, and the conversations not priced; and what the
    agent's own model calls cost. None where the report states nothing charged."""
    held = charged_of(ran.run, ran.report)
    if held is None:
        return None
    this = held.this
    this_said = f"{price_said(this.usd)} for {_PASS_NAMED[this.what]}{_made_of(this)}"
    if this.what in (SECOND_PASS, SAMPLE):
        said = (f"{this_said}. The run has been charged {price_said(held.in_all_usd)} in all, "
                f"this {'second pass' if this.what == SECOND_PASS else 'sample'} included.")
    elif not held.later and not held.before_usd:
        said = f"{this_said}."
    else:
        said = f"{price_said(held.in_all_usd)} in all."
        if held.before_usd:
            said += f" Before this judging, {price_said(held.before_usd)}."
        said += f" {sentence(this_said)}."
        for one in held.later:
            said += (f" {sentence(_LATER_NAMED[one.what])}, {price_said(one.usd)}"
                     f"{_made_of(one)}.")
    for why, many in held.not_priced:
        said += f" {counted(many, 'conversation')} not priced: {why}."
    return said + _agent_spend_said(ran)


def _usd4(usd: float) -> str:
    """A model cost, to the hundredth of a cent."""
    return f"${usd:.4f}"


def _stage_named(stage: str) -> str:
    """A stage of the report's cost as a sentence names it."""
    return {"simulated_user": "simulated user", JUDGE_STAGE: "judge",
            BRIEF_CHECK_STAGE: "brief check", HEARING_STAGE: "audio judge",
            TRANSCRIBER_STAGE: "transcriber"}.get(stage, stage.replace("_", " "))


def run_details(ran: Run) -> Fields:
    """The run's details: what was tested and how, and, except in a customer's copy, what its
    model calls cost, or, where its cost was given without money, what it is charged."""
    report = ran.report
    rows: list[tuple[str, Words]] = [("Agent", agent_said(report)),
                                     ("Version tested", _version_said(ran))]
    reached = reached_at(ran.run)
    if reached is not None:
        rows.append(("Reached at", [Code(reached)]))
    if ran.comparison is not None:
        rows.append(("Compared with", _earlier_said(ran)))
    rows.append(("Conversations", _conversations_said(ran)))
    second = ran.second_pass
    if second is not None:
        rows.append(("Flags to re-read", f"{second.flags:,}"
                     + (f" raised by {second.first_judge}" if second.first_judge else "")
                     + f", on {counted(second.rules, 'rule')}"))
    else:
        rows.append(("Rules", _rules_said(report, ran.customer is not None)))
    simulated_user = simulated_user_of(ran.lineage)
    if simulated_user is not None:
        rows.append(("Simulated user", simulated_user))
    rows.append(("Judge", f"{second.annotator}, reading each flag again on the same prompt "
                          "without the first answer" if second is not None
                 else _judge_said(ran)))
    if ran.customer is None and states_no_money(report.get("cost") or {}):
        charged_said = _charged_said(ran)
        if charged_said is not None:
            rows.append(("Charged", charged_said))
    elif ran.customer is None:
        rows.append(("Model cost", _model_cost_said(ran)))
    rows.append(("Run ID", [Code(str((report.get("run") or {}).get("run_id")))]))
    return Fields("Run details", rows)


def _rules_said(report: Mapping[str, Any], customer: bool) -> Words:
    """How many rules the report holds and, where a judging of part of the run left some of the
    package's out, how many it has and, unless for a ``customer``, how to judge the rest."""
    held, left = len(report["requirements"]), len(report.get("rules_not_judged") or ())
    if not left:
        return f"{held}"
    if customer:
        return f"{held} of the package's {held + left}: only the rules judged again"
    return [f"{held} of the package's {held + left}: only the rules judged again with ",
            Code("--requirements"), ". The same ", Code("evenwhen judge"), " without ",
            Code("--requirements"), f" judges all {held + left} under this package version, "
            "reusing the answers kept beside the run, so it costs nothing where nothing changed"]


def _left_out_said(report: Mapping[str, Any], customer: bool) -> list[Any]:
    """The words saying a report of part of the run holds only some of the package's rules,
    and, unless for a ``customer``, the option that chose them; none for a report of the whole
    package."""
    left = len(report.get("rules_not_judged") or ())
    if not left:
        return []
    held = len(report["requirements"])
    chosen: list[Any] = [] if customer else [" with ", Code("--requirements")]
    return [f"This report holds only {held} of the package's {held + left} rules, those judged "
            "again", *chosen, f", and says nothing about the other {left}. "]


def byline(report: Mapping[str, Any]) -> str:
    judgings = report.get("judgings") or []
    if not judgings:
        return "Evenwhen"
    day = datetime.fromisoformat(str(judgings[-1]["judged_at"]))
    return f"Evenwhen · judged {day.day} {day:%B %Y}"


def _changed_rules(ran: Run) -> tuple[list[Any], list[str]]:
    """The rules whose flag rate changed significantly, as a sentence names them: those that fell,
    then those that rose."""
    fell, rose = rule_changes(ran)
    words: list[Any] = []
    for moved, verb in ((fell, "fell"), (rose, "rose")):
        for at, (_, name, was, now) in enumerate(sorted(moved, key=lambda one: -one[0])):
            if at:
                words.append(" and ")
            elif words:
                words.append(" ")
            words += [Code(name), f" {verb} from {pct(was)} to {pct(now)}"]
        if moved:
            words.append(".")
    closing = ("No rule's flag rate changed significantly." if not fell and not rose
               else "No rule rose significantly." if not rose else "")
    return words, [closing] if closing else []


def _summary_compared(ran: Run) -> list[Any]:
    now, was = ran.now, ran.was
    difference, low, high = flags_difference(ran)
    measured = (f"difference {_signed(difference)}, 95% CI {_signed(low)} to {_signed(high)}")
    if low > 0 or high < 0:
        opening = (f"Flags {'fell' if difference < 0 else 'rose'} from "
                   f"{was.per_conversation:.2f} to {now.per_conversation:.2f} per conversation "
                   f"({measured})")
    else:
        opening = (f"Flags per conversation didn't clearly change: {was.per_conversation:.2f} on "
                   f"the earlier version and {now.per_conversation:.2f} on this version "
                   f"({measured})")
    before = was.no_flag / was.conversations if was.conversations else 0.0
    after = now.no_flag / now.conversations if now.conversations else 0.0
    moved = "rose" if after > before else "fell" if after < before else "stayed"
    opening += (f", and conversations with no flag {moved} from {pct(before)} to {pct(after)}."
                if moved != "stayed" else f", and conversations with no flag stayed at "
                                          f"{pct(after)}.")
    rules, closing = _changed_rules(ran)
    code = len(ran.comparison["new_code_flags"])
    new = code + len(ran.comparison["new_flags"])
    fresh = (f"{counted(new, 'flag is', 'flags are')} new, on a rule and scenario where the "
             "earlier version had none"
             + (f", including {code} from a code check." if code else ".")
             if new else "No flag is new: each is on a rule and scenario where the earlier "
                         "version also had one.")
    words: list[Any] = [opening, " ", *rules]
    if rules:
        words.append(" ")
    return [*words, *(f"{one} " for one in closing), fresh]


def _summary_alone(ran: Run) -> list[Any]:
    now = ran.now
    rules = ran.now.rules
    flagged = sorted((one for one in rules.values() if counted_flags(one)),
                     key=lambda one: (-counted_flags(one), one["requirement"]))
    rejected = (f", after the second pass rejected {counted(now.rejected, 'other')}"
                if now.rejected else "")
    if not flagged:
        opening = ("The run found no flags in the one conversation" if now.conversations == 1
                   else f"The run found no flags in any of the {now.conversations:,} "
                        "conversations")
        opening += (rejected.replace(", after", " after") + "." if rejected else ".")
        words: list[Any] = [opening]
    else:
        with_flag = now.conversations - now.no_flag
        words = [f"The run found {counted(now.flags, 'flag')} in "
                 f"{of_the(with_flag, now.conversations, 'conversation')}, on "
                 f"{of_the(len(flagged), len(rules), 'rule')}{rejected}.",
                 " The most flagged rules are "]
        top = flagged[:3]
        for at, one in enumerate(top):
            if at:
                words.append(" and " if at == len(top) - 1 else ", ")
            words += [Code(one["requirement"]), f" ({counted_flags(one)})"]
        words.append(".")
    untested, undecided = len(rules_not_applied(ran.report)), answers_undecided(ran.report)
    said = [*([counted(untested, "rule") + " applied to no conversation"] if untested else []),
            *([counted(undecided, "answer") + " couldn't be decided"] if undecided else [])]
    if said:
        words.append(f" {sentence(' and '.join(said))}, so the run says nothing about those.")
    return words


def _summary_of_the_second_pass(second: SecondPass) -> list[Any]:
    """What a second pass came to, as its report's summary says it."""
    raised = f" {second.first_judge} raised" if second.first_judge else " the LLM judge raised"
    came_to = [f"kept {second.kept:,}", f"dropped {second.dropped:,}"]
    if second.not_read:
        came_to.append(f"didn't re-read {second.not_read:,}")
    return [f"{second.annotator} re-read the {counted(second.flags, 'flag')}{raised} in this run, "
            f"on {counted(second.rules, 'rule')}, and {listed(came_to)}. The run's own report "
            "counts the flags it kept and those it didn't re-read, and leaves out those it "
            "dropped."]


def summary(ran: Run) -> Abstract:
    report = ran.report
    if ran.second_pass is not None:
        return Abstract([Para([Strong("Summary."), " ",
                               *_summary_of_the_second_pass(ran.second_pass)])])
    words = _summary_compared(ran) if ran.comparison is not None else _summary_alone(ran)
    words = [*_left_out_said(report, ran.customer is not None), *words]
    marked = nearly_every(ran)
    on_them = flags_on(ran.now, marked)
    if on_them:
        words = [*words, f" {on_them} of the {counted(ran.now.flags, 'flag')} "
                         f"{'is' if on_them == 1 else 'are'} on {counted(len(marked), 'rule')} "
                         f"that {'applies' if len(marked) == 1 else 'apply'} to nearly every "
                         "conversation."]
    if ran.now.experimental:
        words = [*words, f" {experimental_flags_said(ran.now.experimental)}"]
    blocks: list[Any] = [Para([Strong("Summary."), " ", *words])]
    mutant = report.get("mutant")
    if mutant is not None:
        flagged = len({one["conversation_id"] for one in mutant["flagged"]})
        counts: list[Any] = (["a calibration"] if ran.customer is not None
                             else [Code("evenwhen calibrate")])
        blocks.append(Para([f"This version has a fault injected on purpose. A rule it breaks was "
                            f"flagged on {flagged} of the "
                            f"{counted(mutant['played'], 'conversation')}. That doesn't show "
                            "the fault was detected: ", *counts,
                            " counts a detection only where the fault took effect, which the "
                            "mutant marks with ", Code("evenwhen.fault_ran"), " on its spans."]))
    if report.get("pending"):
        waiting = report["pending"]
        blocks.append(Para(f"This report is partial: {counted(waiting, 'answer')} "
                           f"{'is' if waiting == 1 else 'are'} still waiting on prompts that "
                           "haven't been answered."))
    return Abstract(blocks)


def interpretation_section(text: str, name: str, labels: Labels) -> list[Any]:
    return [labels.heading("Interpretation"),
            Para(f"This is someone's reading of the flags, not a measurement. Evenwhen copied it "
                 f"from {name} and doesn't check it."),
            Written(_headings_lowered(text))]


def _headings_lowered(text: str) -> str:
    """Markdown with every heading two levels down, outside its code fences, so it sits under the
    section that holds it."""
    fenced = False
    lines = []
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if not fenced and re.match(r"#{1,4} ", line):
            line = f"##{line}"
        lines.append(line)
    return "\n".join(lines)
