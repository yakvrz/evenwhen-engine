"""How a report's figures and evidence read in a line or a table: the answers and causes, a judge
configuration, what planted faults and agreement measured, a version's approval, and what a flag
rests on."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import (
    AMBIGUOUS,
    BREACH,
    CANT_TELL,
    DID_NOT_COME_UP,
    NO_BREACH,
)
from evenwhen.core.report_format import counted, listed
from evenwhen.evaluation.judge_setup import reader_name
from evenwhen.package.outcomes import CODE
from evenwhen.package.page_labels import CONVERSATION, TRANSCRIPT
from evenwhen.package.running import SHORT_TEXT
from evenwhen.package.spoken import clock

#: How each answer reads in a table or a sentence. ``report.json`` and the judge's replies keep
#: the answers themselves.
ANSWER_SAID = {BREACH: "flag", NO_BREACH: "no flag", DID_NOT_COME_UP: "didn't apply",
               AMBIGUOUS: "ambiguous", CANT_TELL: "can't tell"}


#: How a recorded cause reads in a table or a sentence. ``causes.json`` keeps the cause itself.
CAUSE_SAID = {"requirement": "rule"}


#: The section the results report gives a one-file package's own requirements
#: where the package adopts a standard, whose rules are under the standard's name.
OWN_SECTION = "The package's own rules"


#: What a pass says where a judging model was asked to reason and every call
#: whose provider reports reasoning tokens reported none.
NO_REASONING_REPORTED = "its calls reported no reasoning; the model may not reason"


def setup_name(held: Mapping[str, Any]) -> str:
    """A judge configuration as a line says it: who read (:func:`reader_name`), and the
    selection whose pairs alone it asked, where it was given one."""
    chosen = f", on sample {held['sample']}" if held.get("sample") else ""
    return f"{reader_name(held)}{chosen}"


def percent(rate: Mapping[str, Any]) -> str:
    """A rate as a line says it: its estimate to two significant figures,
    its 95% interval where the bootstrap gave one, and the counts it rests
    on; "not measured" where it has nothing to be measured over."""
    if not rate["of"]:
        return "not measured"
    interval = rate.get("interval")
    bounds = (f"95% interval {_share(interval['lower'])} to {_share(interval['upper'])}; "
              if interval else "")
    return f"{_share(rate['rate'])} ({bounds}{rate['count']} of {rate['of']})"


def _share(value: float) -> str:
    """A share as a percentage to two significant figures."""
    value = 100 * value
    return (str(round(value)) if value >= 10 else f"{value:.2g}") + "%"


def rests_on(held: Mapping[str, Any]) -> str:
    """How many distinct faults and scenarios a count rests on, as a line says
    it."""
    return f"on {counted(held['faults'], 'fault')} and {counted(held['scenarios'], 'scenario')}"


def caught_said(held: Mapping[str, Any], *, by: str) -> str:
    """One decider's catches on planted faults, as a line says it: the pairs it
    caught of those where the fault fired, what they rest on, and, of the judge,
    the share with its interval, clustered by fault; "not measured" where it
    decided none."""
    if not held["of"]:
        return (f"{by}: not measured, because no injected fault is known to have triggered where "
                "it could detect one")
    interval = held.get("interval")
    return (f"{by}: detected {held['detected']} of {held['of']} pairs where the fault triggered"
            + (f", recall {_share(held['rate'])} (95% interval {_share(interval['lower'])} to "
               f"{_share(interval['upper'])}, clustered by fault)" if interval else "")
            + f", {rests_on(held)}")


def planted_said(score: Mapping[str, Any]) -> str:
    """What planted faults measured, as a line says it: code's catches and the
    judge's, apart, each on the pairs it decided where the fault fired, and the
    pairs whose firing is unknown or that are known not to have fired, each on
    its own, so no catch figure pools them."""
    unknown, not_fired = score["trigger_unknown"], score["not_triggered"]
    return "; ".join([
        caught_said(score["code"], by="code checks"),
        caught_said(score["judge"], by="the LLM judge"),
        f"trigger unknown on {counted(unknown['pairs'], 'pair')}, {unknown['flags']} flagged",
        f"not triggered on {counted(not_fired['pairs'], 'pair')}, {not_fired['flags']} flagged"])


def agreement_said(one: Mapping[str, Any]) -> str:
    """Agreement with one reader named, as a line says it: on the judge's flags it
    read and on its non-flags, apart, with Cohen's kappa over the five answers and
    the flags it did not read; "not measured" on a side it read none of. It names the
    reader, since a reader is a reference and never the truth."""
    kappa = "undefined" if one["kappa"] is None else f"{one['kappa']:.2f}"
    return (f"agreement with {one['annotator']}: on the flags it labelled, "
            f"{percent(one['flags'])}; on the non-flags it labelled, {percent(one['non_flags'])}; "
            f"Cohen's kappa {kappa}; {counted(one['flags_not_labelled'], 'flag')} not labelled")


def approval_said(approval: Mapping[str, Any] | None) -> str:
    """Whether a package version is approved, as a line says it: not
    approved, approved by whom and on what day, or that approval withdrawn,
    by whom, on what day and why, each day as ``approvals.json`` records it,
    in UTC."""
    if approval is None:
        return "not approved"
    said = f"approved by {approval['approved_by']} on {approval['approved_at'][:10]}"
    withdrawal = approval["withdrawal"]
    if withdrawal is None:
        return said
    return (f"not approved: the approval by {approval['approved_by']} on "
            f"{approval['approved_at'][:10]} was withdrawn by {withdrawal['withdrawn_by']} on "
            f"{withdrawal['withdrawn_at'][:10]}: {withdrawal['why'].rstrip('.')}")


def moment_said(moment: Mapping[str, Any]) -> str:
    """A moment a flag or an answer rests on, as a sentence says it: when its events
    began and ended, where they are timed, and otherwise what was said or done in them,
    each message's or response's words and each call with what it returned; then what
    the rule's code found there."""
    timed = [float(one[key]) for one in moment["events"] for key in ("started", "ended", "at")
             if one.get(key) is not None]
    when = (f"{clock(min(timed))}–{clock(max(timed))}" if timed
            else listed([_event_said(one) for one in moment["events"]]))
    found = " ".join(str(moment.get("found") or "").split())
    return f"{when}: {found}" if found else when


def _event_said(event: Mapping[str, Any]) -> str:
    """An event of a moment as a sentence says it: the words of a message or a response,
    quoted, or nothing said; a call by its tool, what it was sent and what it returned."""
    if "tool" not in event:
        words = " ".join(str(event.get("words") or "").split())
        return f"“{words}”" if words else "a turn that said nothing"
    sent = (f" with {json.dumps(event['arguments'], ensure_ascii=False)}"
            if event.get("arguments") not in (None, {}) else "")
    came = (f"which returned an error: {event['error']}" if event.get("error")
            else f"which returned {json.dumps(event.get('result'), ensure_ascii=False)}")
    return f"the call to {event['tool']}{sent}, {came}"


def read_said(read: Mapping[str, Any]) -> str:
    """One field a check read, as a line says it, its value cut to :data:`SHORT_TEXT`
    characters."""
    path = "".join(f"[{json.dumps(step)}]" for step in read["path"])
    if read.get("missing"):
        value = "not there"
    elif "items" in read or "fields" in read:
        value = (f"{read['items']} items" if "items" in read
                 else f"{read['fields']} fields")
    else:
        value = json.dumps(read["value"])
        if len(value) > SHORT_TEXT:
            value = value[:SHORT_TEXT - 1] + "…"
    return f"{read['subject']}{path}: {value}"


def flags_said(flags: Sequence[Mapping[str, Any]]) -> list[str]:
    """What flags rest on, a line each: a code check where it failed, however many times, or the
    quote, omission or moment the LLM judge gave, and its reason."""
    failed: dict[str, int] = {}
    for flag in flags:
        if flag["decided_by"] == CODE:
            failed[str(flag["where"])] = failed.get(str(flag["where"]), 0) + 1
    lines = [f"Code check at {where} failed" + (f" {times} times." if times > 1 else ".")
             for where, times in failed.items()]
    for flag in flags:
        if flag["decided_by"] != CODE:
            lines.append(_judge_flag_said(flag))
    return lines


def _judge_flag_said(flag: Mapping[str, Any]) -> str:
    """The evidence for one flag from the LLM judge, and its reason."""
    if "moment" in flag:
        said = f"At {moment_said(flag['moment'])}"
    elif "omitted" in flag:
        said = f"Left out: {' '.join(str(flag['omitted']).split())}"
    else:
        quote = flag.get("quote") or {}
        place = ("" if quote.get("in") in (CONVERSATION, TRANSCRIPT)
                 else f" from {quote.get('in')}")
        span = (f" at {clock(quote['from'])} to {clock(quote['to'])}" if "from" in quote else "")
        said = f"Quoted{place}{span}: “{' '.join(str(quote.get('words') or '').split())}”"
    return said + (f" Reason: {flag['why']}" if flag.get("why") else "")
