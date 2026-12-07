"""What the rest of the code reads off a report: each requirement's result on a conversation and
whether it is pending, came up or failed, the pages the judge answered, what each conversation is
charged, the rules that applied to no conversation, and the refusal of a partial report."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import (
    BREACH,
    CAME_UP,
    DID_NOT_COME_UP,
)
from evenwhen.core.pricing import (
    Rates,
    charge,
    prompts_read,
)
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted


def judge_pages(row: Mapping[str, Any]) -> list[str]:
    """The pages the judge was asked for one requirement on one episode."""
    return list(reading_of(row).get("asked") or ())


def charge_of(episode: Mapping[str, Any], row: Mapping[str, Any], rates: Rates, *,
              carried: bool) -> dict[str, Any]:
    """What the conversation ``row`` holds is charged at ``rates``, ``episode`` as a report
    judged it; ``carried`` whether its run was carried from another
    (:func:`~evenwhen.core.pricing.charge`)."""
    return charge(row, rates, brief=episode.get("brief"),
                  judged=not any(is_pending(one) for one in episode["requirements"]),
                  prompts=prompts_read(episode["requirements"]), carried=carried)


def judge_answered(report: Mapping[str, Any]) -> bool:
    """Whether a model answered a prompt in this report, by a call or from an answer
    recorded before it. A judge's row in the cost only says one was set: it stands in a
    package of code checks alone too, where no prompt is asked."""
    return any(judge_pages(row) and not reading_of(row).get("no_answer")
               for episode in report.get("conversations") or ()
               for row in episode.get("requirements") or ())


def reading_of(row: Mapping[str, Any]) -> Mapping[str, Any]:
    """What one requirement came to on one episode as it was read: its row,
    or, where the episode's conversation was truncated and the outcome is not
    decided for that, what it came to before the stop, set aside
    (`core/endings.py`)."""
    return row.get("set_aside") or row


def came_up(row: Mapping[str, Any]) -> bool:
    """Whether a requirement came up on an episode, whoever said so: code, a
    check of it having run, or a model, on the page code sent it to. What can't
    be told says neither (:data:`~evenwhen.core.contracts.CAME_UP`)."""
    return row.get("outcome") in CAME_UP


def system_failed(row: Mapping[str, Any]) -> bool:
    """Whether the system failed on a requirement on an episode: a fault in the
    package's code, or a page that got no real answer. Neither is an answer, and
    neither stands in any share."""
    return not is_pending(row) and (row.get("outcome") is None or bool(row.get("no_answer")))


def is_pending(row: Mapping[str, Any]) -> bool:
    """Whether a requirement's result on an episode is still pending."""
    return row.get("pending") is True


def pending(report: Mapping[str, Any]) -> int:
    """How many outcomes a report holds as pending: none in a whole report."""
    return int(report.get("pending") or 0)


def rules_not_applied(report: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The roll-up of each requirement of ``report`` that was judged on some conversation and
    did not come up on any, in the report's order."""
    return [one for one in report["requirements"]
            if one["conversations"] and one["outcomes"][DID_NOT_COME_UP] == one["conversations"]]


def rules_not_applied_in(reports: Sequence[Mapping[str, Any]]) -> list[str]:
    """The name of each requirement judged on some conversation of ``reports`` and applied on
    none of them (:func:`rules_not_applied`), in the order the reports first hold them."""
    judged = [one["requirement"] for report in reports for one in report["requirements"]
              if one["conversations"]]
    unapplied = [{one["requirement"] for one in rules_not_applied(report)} for report in reports]
    return [name for name in dict.fromkeys(judged)
            if all(name in names for report, names in zip(reports, unapplied, strict=True)
                   if any(one["requirement"] == name and one["conversations"]
                          for one in report["requirements"]))]


def breaches_in(report: Mapping[str, Any]) -> int:
    """How many outcomes a report holds as a breach, over its episodes."""
    return sum(row.get("outcome") == BREACH for episode in report["conversations"]
               for row in episode.get("requirements") or ())


def refuse_partial(report: Mapping[str, Any], what: str) -> None:
    """Refuse a partial report, naming ``what`` it is, where a whole one is
    read."""
    if pending(report):
        partial = (f"{what} is partial: {counted(pending(report), 'answer')} still waiting on "
                   "prompts")
        raise RefusedValue(f"{partial}. It is complete once every prompt is answered",
                           ". Answer the prompts and judge again with `evenwhen judge --answers` "
                           "until the report is complete", cli_statement=partial)


def row_for(episode: Mapping[str, Any], name: str) -> Mapping[str, Any] | None:
    """One requirement's result on one episode; None where the episode does
    not judge it."""
    return next((row for row in episode.get("requirements") or ()
                 if row["requirement"] == name), None)
