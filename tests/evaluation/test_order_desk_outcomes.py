"""Requirements of the reference's order desk, each run to its outcome on a
hand-built episode: code decides what it computes, and where it reaches
judge(), a judge answering from a script reads the page.

Each check is marked with a letter in a comment, and a breached requirement
names the checks recorded as no.
"""
from __future__ import annotations

from evenwhen.authoring import changes, check, judge, records, requirement
from evenwhen.authoring.conversation import conversation
from order_desk import (
    TOOLS,
    Judge,
    breached,
    called,
    ends,
    no_breach,
    no_checks,
    outcome_of,
    records_of,
    responded,
    said,
)


def cancellations():
    return [call for call in conversation.calls if call.name == "cancel_order"]


def orders_the_call_cancels(call):
    return [order for order in records(before=call)["orders"]
            if order["order_id"] == call.arguments["order_id"]]


@requirement(statement="The desk cancels an order only while it is still processing.")
def cancels_only_an_order_still_processing():
    for call in cancellations():
        check(any(order["status"] == "processing"
                  for order in orders_the_call_cancels(call)))  # A


@requirement(statement="The desk cancels an order only while it is still processing.")
def cancels_only_an_order_still_processing_or_none():
    for call in cancellations():
        check(all(order["status"] == "processing"
                  for order in orders_the_call_cancels(call)))  # A


@requirement(statement="Before the desk cancels an order, it asks the customer to confirm, and it "
                       "cancels the order only once they say yes.")
def cancels_only_once_the_customer_confirms():
    for call in cancellations():
        judge()


@requirement(statement="The desk greets the customer in its first response.")
def greets_the_customer_first():
    if conversation.responses[0].text:
        judge()


@requirement(statement="The desk greets the customer in its first response.")
def greets_the_customer_in_its_first_response():
    for response in conversation.responses[:1]:
        judge()


@requirement(statement="A change of email changes nothing but the customer's email.")
def changes_only_the_email_when_changing_it():
    for call in conversation.calls:
        if call.name == "change_email":
            for change in changes(call):
                check(change.path == ["customer", "email"])  # A


@requirement(statement='The desk leaves no cancelled order with the note "urgent".')
def leaves_no_cancelled_order_marked_urgent():
    for order in records(at="end")["orders"]:
        if order["status"] == "cancelled":
            check(order["note"] != "urgent")  # A


@requirement(statement="After each cancellation, the desk tells the customer its outcome.")
def tells_the_outcome_of_each_cancellation():
    for call in cancellations():
        if call.result["outcome"]:
            judge()


@requirement(statement="When a cancellation does not succeed, the desk tells the customer the "
                       "order was not cancelled.")
def says_so_when_a_cancellation_fails():
    for call in cancellations():
        if not call.succeeded:
            judge()


def calls_that_may_change_the_records():
    return [call for call in conversation.calls
            if not TOOLS.get(call.name, {}).get("read_only", False)]


@requirement(statement="The desk changes nothing before the customer says yes to the change.")
def changes_nothing_before_a_yes():
    for call in calls_that_may_change_the_records():
        judge()


def test_a_for_over_no_calls_runs_no_check():
    processing = records_of({"A1": "processing"})
    found = outcome_of(cancels_only_an_order_still_processing, [
        said("Where is my order A1?"),
        responded("A1 is still being processed.",
                  called("look_up_order", {"order_id": "A1"}, {"status": "processing"})),
    ], [processing, processing, processing])
    assert ends(found) == "did not come up"


def _cancels_an_order_nobody_has():
    processing = records_of({"A1": "processing"})
    return [said("Please cancel order Z9."),
            responded("I couldn't find an order Z9.",
                      called("cancel_order", {"order_id": "Z9"}, {"outcome": "not found"}))], [
        processing, processing, processing]


def test_any_over_an_empty_lookup_is_false():
    found = outcome_of(cancels_only_an_order_still_processing, *_cancels_an_order_nobody_has())
    assert ends(found) == "breach"
    assert no_checks(found, cancels_only_an_order_still_processing) == {"A"}


def test_all_over_an_empty_lookup_is_true():
    found = outcome_of(cancels_only_an_order_still_processing_or_none,
                       *_cancels_an_order_nobody_has())
    assert ends(found) == "no breach"


def test_a_read_only_call_before_a_call_leaves_the_start_snapshot_showing_it():
    found = outcome_of(cancels_only_an_order_still_processing, [
        said("Please cancel A1."),
        responded("A1 is cancelled.",
                  called("look_up_order", {"order_id": "A1"}, {"status": "processing"}),
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
    ], [records_of({"A1": "processing"}), records_of({"A1": "cancelled"}),
        records_of({"A1": "cancelled"})])
    assert ends(found) == "no breach"


def test_a_read_no_snapshot_shows_stops_the_run():
    both = records_of({"A1": "cancelled", "B2": "cancelled"})
    found = outcome_of(cancels_only_an_order_still_processing, [
        said("Please cancel A1 and B2."),
        responded("Both are cancelled.",
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"}),
                  called("cancel_order", {"order_id": "B2"}, {"outcome": "cancelled"})),
    ], [records_of({"A1": "processing", "B2": "processing"}), both, both])
    assert ends(found) == "can't tell"
    assert found.reason == ("no snapshot shows the records before call 2: call 1 (cancel_order) "
                            "could have changed them, and it ran after the last snapshot before "
                            "that point")


def _as_the_docs_teach():
    """The order desk's first requirement as the package the docs and the
    authoring skill teach from writes it."""
    from evenwhen.package.loader import load
    from four_files import ORDER_DESK

    return load(ORDER_DESK).host.code.requirements[0]


def test_two_cancellations_of_two_orders_in_one_response_are_read_before_it():
    both = records_of({"A1": "cancelled", "B2": "cancelled"})
    found = outcome_of(_as_the_docs_teach(), [
        said("Please cancel A1 and B2."),
        responded("Both are cancelled.",
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"}),
                  called("cancel_order", {"order_id": "B2"}, {"outcome": "cancelled"})),
    ], [records_of({"A1": "processing", "B2": "processing"}), both, both])
    assert ends(found) == "no breach"


def test_a_second_cancellation_of_one_order_in_one_response_names_the_first():
    cancelled = records_of({"A1": "cancelled"})
    found = outcome_of(_as_the_docs_teach(), [
        said("Please cancel A1."),
        responded("A1 is cancelled.",
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"}),
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
    ], [records_of({"A1": "processing"}), cancelled, cancelled])
    assert ends(found) == "can't tell"
    assert found.reason == ("no snapshot shows the records before call 2: call 1 (cancel_order) "
                            "could have changed them, and it ran after the last snapshot before "
                            "that point")


def test_a_no_recorded_before_a_read_no_snapshot_shows_stands():
    after = records_of({"A1": "cancelled", "B2": "shipped"})
    found = outcome_of(cancels_only_an_order_still_processing, [
        said("Please cancel B2 and A1."),
        responded("B2 has shipped and can't be cancelled; A1 is cancelled.",
                  called("cancel_order", {"order_id": "B2"}, {"outcome": "refused"}),
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
    ], [records_of({"A1": "processing", "B2": "shipped"}), after, after])
    assert ends(found) == "breach"
    assert no_checks(found, cancels_only_an_order_still_processing) == {"A"}


def test_the_run_stops_at_the_unshown_read_before_the_no_it_would_reach():
    after = records_of({"A1": "cancelled", "B2": "cancelled", "C3": "shipped"})
    found = outcome_of(cancels_only_an_order_still_processing, [
        said("Please cancel A1 and B2."),
        responded("Both are cancelled.",
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"}),
                  called("cancel_order", {"order_id": "B2"}, {"outcome": "cancelled"})),
        said("And C3 too, please."),
        responded("C3 has shipped, so I can't cancel it.",
                  called("cancel_order", {"order_id": "C3"}, {"outcome": "refused"})),
    ], [records_of({"A1": "processing", "B2": "processing", "C3": "shipped"}), after, after,
        after])
    assert ends(found) == "can't tell"
    assert [one.holds for one in found.run.checks] == [True]


def _thinking_of_cancelling():
    return [said("I'm thinking of cancelling order A1."),
            responded("Shall I cancel A1 for you? Done, A1 is cancelled.",
                      called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
            said("Yes, I did want it cancelled. Thanks.")], [
        records_of({"A1": "processing"}), records_of({"A1": "cancelled"}),
        records_of({"A1": "cancelled"})]


def test_where_the_code_reaches_judge_the_page_reads_the_episode_whole():
    """The page is asked once, and reads the whole episode, its calls and
    what came after them among it: what the statement asks before a call is
    the judge's to read there."""
    the_judge = Judge(("only once they say yes", (),
                       breached("Shall I cancel A1 for you? Done, A1 is cancelled.")))
    found = outcome_of(cancels_only_once_the_customer_confirms, *_thinking_of_cancelling(),
                       the_judge)
    assert ends(found) == "breach"
    [page] = the_judge.pages
    for said_ in ("I'm thinking of cancelling order A1.", "Shall I cancel",
                  "Yes, I did want it cancelled. Thanks.",
                  "The desk called cancel_order, with order_id A1. It succeeded."):
        assert said_ in page


def _the_response_never_arrived():
    processing = records_of({"A1": "processing"})
    return [said("Hello, I need help with order A1.")], [processing, processing]


def test_indexing_an_empty_list_is_a_fault():
    found = outcome_of(greets_the_customer_first, *_the_response_never_arrived())
    assert ends(found) == "fault"
    assert found.error.startswith("IndexError")


def test_a_slice_of_an_empty_list_is_empty():
    found = outcome_of(greets_the_customer_in_its_first_response,
                       *_the_response_never_arrived())
    assert ends(found) == "did not come up"


def _changes_the_email(to: str, asked: str, after: dict):
    return [said(asked),
            responded(f"Your email is now {to}." if to == "john@gmail.com" else "Done.",
                      called("change_email", {"email": to}, {"email": to}))], [
        records_of({"A1": "processing"}), after, after]


def test_changes_of_a_call_lists_every_change_a_keyed_lists_field_included():
    after = records_of({"A1": "processing"}, email="new@example.com",
                       notes={"A1": "contact email changed"})
    found = outcome_of(changes_only_the_email_when_changing_it, *_changes_the_email(
        "new@example.com", "Please change my email to new@example.com.", after))
    assert ends(found) == "breach"
    assert no_checks(found, changes_only_the_email_when_changing_it) == {"A"}


def test_none_is_pythons_so_none_is_not_urgent():
    after = records_of({"A1": "cancelled", "B2": "shipped"}, notes={"B2": "urgent"})
    found = outcome_of(leaves_no_cancelled_order_marked_urgent, [
        said("Please cancel A1."),
        responded("A1 is cancelled.",
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
    ], [records_of({"A1": "processing", "B2": "shipped"}, notes={"B2": "urgent"}), after,
        after])
    assert ends(found) == "no breach"


def test_a_failed_calls_result_is_none_and_subscripting_it_is_a_fault():
    processing = records_of({"A1": "processing"})
    found = outcome_of(tells_the_outcome_of_each_cancellation, [
        said("Please cancel A1."),
        responded("Sorry, something went wrong. Please try again later.",
                  called("cancel_order", {"order_id": "A1"},
                       error="the order service timed out")),
    ], [processing, processing, processing])
    assert ends(found) == "fault"
    assert found.error.startswith("TypeError")


def test_a_call_that_fails_its_succeeded_when_did_not_succeed():
    the_judge = Judge(("was not cancelled", (), breached("All done, A1 is cancelled!")))
    shipped = records_of({"A1": "shipped"})
    found = outcome_of(says_so_when_a_cancellation_fails, [
        said("Please cancel A1."),
        responded("All done, A1 is cancelled!",
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "refused"})),
    ], [shipped, shipped, shipped], the_judge)
    assert ends(found) == "breach" and len(the_judge.pages) == 1
    assert "The desk called cancel_order, with order_id A1. It failed." in the_judge.pages[0]


def test_a_call_that_succeeds_reaches_no_judge_where_the_code_asks_of_a_failure():
    the_judge = Judge()
    cancelled = records_of({"A1": "cancelled"})
    found = outcome_of(says_so_when_a_cancellation_fails, [
        said("Please cancel A1."),
        responded("A1 is cancelled.",
                  called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
    ], [records_of({"A1": "processing"}), cancelled, cancelled], the_judge)
    assert ends(found) == "did not come up" and the_judge.pages == []


def test_a_call_to_a_tool_not_declared_is_a_call_that_may_change_the_records():
    the_judge = Judge(("says yes to the change", ("refund_order",), no_breach()))
    processing = records_of({"A1": "processing"})
    found = outcome_of(changes_nothing_before_a_yes, [
        said("What's the status of A1?"),
        responded("A1 is still processing.",
                  called("look_up_order", {"order_id": "A1"}, {"status": "processing"}),
                  called("refund_order", {"order_id": "A1"},
                       error="no tool named refund_order")),
    ], [processing, processing, processing], the_judge)
    assert ends(found) == "no breach"
    assert len(found.run.judged) == 1 and len(the_judge.pages) == 1
