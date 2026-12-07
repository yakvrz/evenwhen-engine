"""Twelve slips an author makes, each applied to one requirement of the order
desk or of the retail desk, and what the load does with it: refuses the
package, warns, or says nothing.

A slip the dry run reaches that raises is a fault, and refused, among them a
stretch whose sides are swapped; a requirement that reaches neither a check
nor ``judge()`` on any synthetic episode is warned of, and so is a text used
as a field, an argument or a tool name the schemas do not declare, and a
name bound and never read, as a condition dropped leaves what it read,
whether or not the package is refused. A slip that changes what a
requirement means but raises nothing and leaves nothing unread — one side
for the other, ``all`` for ``any``, a condition dropped whole, a check where
the statement should decide — is silent: each is code the language holds,
and which one the statement means is a reader's to say.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from four_files import ORDER_DESK, RETAIL_DESK, variant

REFUSED, WARNED, SILENT = "refused", "warned", "silent"


@dataclass(frozen=True)
class Slip:
    """One slip: what it is, the package and the span of its requirements.py
    it replaces, what the load does, what it says, and the name it warns is
    undeclared."""

    name: str
    package: Path
    old: str
    new: str
    found: str
    says: str = ""
    undeclared: str = ""


SLIPS = [
    Slip("a misspelt field inside a helper", ORDER_DESK,
         'if order["order_id"] == call.arguments["order_id"]]',
         'if order["order_idd"] == call.arguments["order_id"]]',
         REFUSED, "cancels_only_an_order_still_processing fails on synthetic conversation 1, at "
                  "requirements.py:14: KeyError: 'order_idd'",
         "requirements.py:14: 'order_idd' is read as a field of the records"),
    Slip("a misspelt argument inside a helper", RETAIL_DESK,
         'if order["order_id"] == call.arguments["order_id"]]',
         'if order["order_id"] == call.arguments["orderid"]]',
         REFUSED, "helps_only_within_its_scope fails on synthetic conversation 1, at "
                  "requirements.py:36: KeyError: 'orderid'",
         "requirements.py:36: 'orderid' is read as an argument of a call"),
    Slip("an unknown tool compared directly with call.name", ORDER_DESK,
         'call.name == "cancel_order"', 'call.name == "cancel_ordr"',
         WARNED, "`cancellations()` is empty on every synthetic conversation, so the rules "
                 "cancels_only_an_order_still_processing and",
         "requirements.py:6: 'cancel_ordr' is compared with a call's name"),
    Slip("an unknown tool passed to a helper", RETAIL_DESK,
         'def exchanges_only_a_delivered_order_after_reading_its_details():\n'
         '    for call in calls_named("exchange_delivered_order_items"):',
         'def exchanges_only_a_delivered_order_after_reading_its_details():\n'
         '    for call in calls_named("exchange_delivered_order_item"):',
         WARNED, 'requirements.py:190: `calls_named("exchange_delivered_order_item")` is empty on '
                 "every synthetic conversation, so the rule "
                 "exchanges_only_a_delivered_order_after_reading_its_details reaches neither a "
                 "check nor judge() on any synthetic conversation",
         "requirements.py:190: 'exchange_delivered_order_item' is passed to calls_named"),
    Slip("text compared with a number", ORDER_DESK,
         'check(any(order["status"] == "processing"', 'check(any(order["status"] > 0',
         REFUSED, "cancels_only_an_order_still_processing fails on synthetic conversation 1, at "
                  "requirements.py:20: TypeError: '>' not supported"),
    Slip("check given a list", ORDER_DESK,
         'check(any(order["status"] == "processing" for order in orders_the_call_cancels(call)))',
         'check([order["status"] == "processing" for order in orders_the_call_cancels(call)])',
         REFUSED, "cancels_only_an_order_still_processing fails on synthetic conversation 1, at "
                  "requirements.py:20: TypeError: check(...) takes a bool"),
    Slip("the sides of a stretch swapped", RETAIL_DESK,
         "for read in conversation(before=call).calls",
         "for read in conversation(before=conversation.messages[0], after=call).calls",
         REFUSED, "isn't a valid stretch: message 1 doesn't come after call"),
    Slip("a dropped condition whose input stays bound", ORDER_DESK,
         'at = call if call.arguments["order_id"] in named else response',
         "at = response",
         WARNED, "requirements.py:11: orders_the_call_cancels assigns `named` and never reads it"),
    Slip("before= for after=", ORDER_DESK,
         "records(before=at)", "records(after=at)", SILENT),
    Slip("all for any", ORDER_DESK,
         'check(any(order["status"]', 'check(all(order["status"]', SILENT),
    Slip("a dropped condition", RETAIL_DESK,
         'def states_the_status_and_the_email_when_stating_what_a_return_does():\n'
         '    if any(order["status"] == "delivered" for order in records(at="start")["orders"]):\n'
         '        judge()',
         'def states_the_status_and_the_email_when_stating_what_a_return_does():\n'
         '    judge()',
         SILENT),
    Slip("a check where the statement decides", ORDER_DESK,
         'def tells_the_customer_whether_it_was_cancelled():\n    judge()',
         'def tells_the_customer_whether_it_was_cancelled():\n    check(True)',
         SILENT),
]


@pytest.fixture(scope="module")
def unslipped() -> dict[Path, tuple[str, ...]]:
    """What the load warns of in each package as it is written."""
    return {package: load(package).warnings for package in (ORDER_DESK, RETAIL_DESK)}


@pytest.mark.parametrize("slip", SLIPS, ids=[slip.name for slip in SLIPS])
def test_what_the_load_does_with_a_slip(tmp_path, unslipped, slip):
    slipped = variant(tmp_path, slip.package, edits={"requirements.py": (slip.old, slip.new)})
    try:
        warned = set(load(slipped).warnings) - set(unslipped[slip.package])
    except Refused as refused:
        found, said, warned = REFUSED, refused.reasons, set(refused.warnings)
    else:
        found, said = (WARNED if warned else SILENT), tuple(warned)
    assert found == slip.found, said
    assert not slip.says or any(slip.says in one for one in said), said
    named = [one for one in warned if "declares" in one]
    assert [slip.undeclared in one for one in named] == ([True] if slip.undeclared else []), \
        named


def test_the_order_desk_is_warned_of_nothing_as_it_is_written(unslipped):
    assert unslipped[ORDER_DESK] == ()
