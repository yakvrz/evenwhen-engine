"""A requirement run to its outcome: its code first, with no model, recording
each check as yes or no and each place it reaches ``judge()``; then what the
run met decides it — a check that was no, ``judge()`` reached and the page's
verdict, a check reached, nothing — and a fault in the package's code is no
outcome. The page's verdict is read: its quote looked for, asked again once
where it is not found."""
from __future__ import annotations

import json
import os
import threading
from unittest import mock

import pytest

from evenwhen.authoring import INSTRUCTIONS, changes, check, judge, records, requirement
from evenwhen.authoring import cant_tell as rule_cant_tell
from evenwhen.authoring.conversation import conversation
from evenwhen.authoring.reading import Where
from evenwhen.authoring.words import Reference, Requirement
from evenwhen.core import provider_transport
from evenwhen.core.call_log import CallLog
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.data import read_jsonl, write_json
from evenwhen.core.json_contracts import sha256_text
from evenwhen.core.model_provider import OpenAICompatibleProvider
from evenwhen.core.provider_errors import (
    InsufficientBalanceError,
    ProviderStatusError,
    ProviderUnreachableError,
    TruncatedReplyError,
    UnreadableResponseError,
)
from evenwhen.core.quotes import Quote
from evenwhen.core.route_dialects import dialect_at
from evenwhen.evaluation import trial
from evenwhen.evaluation.asking import Replies
from evenwhen.evaluation.judging_stopped import JudgingStopped
from evenwhen.evaluation.logged_provider import LoggedProvider
from evenwhen.evaluation.page import QUOTED_AGAIN_OPENS
from evenwhen.evaluation.page_asked_again import QUOTED_AGAIN_ASKS
from evenwhen.evaluation.quote_found import asked_again_after, flagged_by
from evenwhen.evaluation.report import requirement_result
from evenwhen.evaluation.report_text import flags_said, read_said
from evenwhen.package.outcomes import CODE, across_occasions
from order_desk import (
    TOOLS,
    Again,
    Judge,
    ambiguous,
    breached,
    called,
    cant_tell,
    ends,
    no_breach,
    omitted,
    outcome_of,
    records_of,
    responded,
    said,
    trial_reply,
    written,
)

TURNS = [
    said("Please cancel A1."),
    responded("A1 is cancelled.",
              called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
    said("Thanks, bye."),
]
PROCESSING, CANCELLED = records_of({"A1": "processing"}), records_of({"A1": "cancelled"})
SNAPSHOTS = [PROCESSING, CANCELLED, CANCELLED]
STATEMENT = "The desk cancels an order only once the customer asks."


def run(body, judge_=None, turns=TURNS, snapshots=SNAPSHOTS, **declared):
    return outcome_of(Requirement("it", STATEMENT, body), turns, snapshots, judge_, **declared)


def page_says(verdict, turns=TURNS, snapshots=SNAPSHOTS):
    """The outcome of a requirement whose code reaches ``judge()``, the page
    answered with ``verdict``."""
    return run(judge, Judge((STATEMENT, (), verdict)), turns, snapshots)


# -- a requirement ---------------------------------------------------------------


def test_a_requirement_declares_its_statement_and_its_docstring_is_a_comment():
    @requirement(statement="The desk tells the customer\n    what it did.")
    def tells_the_customer():
        """Read by no one but the author."""

    assert (tells_the_customer.name, tells_the_customer.statement,
            tells_the_customer.section) == (
        "tells_the_customer", "The desk tells the customer what it did.", "")


def test_a_bare_requirement_is_refused_naming_statement():
    with pytest.raises(TypeError, match=r"statement="):
        @requirement
        def does_it():
            """The desk does it."""

    with pytest.raises(TypeError, match=r"statement="):
        requirement()


@pytest.mark.parametrize("statement", ["", "   \n ", None, 3, ["The desk does it."]])
def test_a_statement_that_is_not_text_or_is_empty_is_refused(statement):
    with pytest.raises(ValueError, match="statement"):
        requirement(statement=statement)


#: A reference as a package's load declares it.
POLICY_TEXT = Reference("Refunds take five days.\n", name="the policy", path="policy.md",
                        where=Where("agent.py", 3, 3))


def test_a_requirement_is_given_its_references_and_the_instructions_as_declared():
    """What a requirement is given is what its page gives beside the
    episode; one given nothing is given no reference and no instructions."""
    @requirement(statement="The desk states only what the policy says.",
                 given=(POLICY_TEXT, INSTRUCTIONS))
    def states_only_the_policy():
        judge()

    @requirement(statement="The desk greets the customer.")
    def greets():
        judge()

    assert states_only_the_policy.references == (POLICY_TEXT,)
    assert states_only_the_policy.instructions
    assert (greets.references, greets.instructions) == ((), False)
    assert requirement(statement="The desk does it.", given=POLICY_TEXT)(greets.function
                                                                          ).references == (
        POLICY_TEXT,)


@pytest.mark.parametrize("given, said", [
    ("the policy", "given must be a tuple"),
    (("the policy",), "each thing given must be a reference"),
    (3, "given must be a tuple"),
    ((POLICY_TEXT, POLICY_TEXT), "twice"),
    ((INSTRUCTIONS, INSTRUCTIONS), "twice"),
])
def test_given_holds_only_references_and_instructions_each_once(given, said):
    with pytest.raises((TypeError, ValueError), match=said):
        requirement(statement="The desk does it.", given=given)


def test_a_requirement_with_parameters_or_not_on_a_def_is_refused():
    def takes(order):
        pass

    with pytest.raises(TypeError, match="parameters"):
        requirement(statement="The desk does it.")(takes)
    with pytest.raises(TypeError, match="goes on a def"):
        requirement(statement="The desk does it.")(print)


@pytest.mark.parametrize("word", [lambda: check(True), judge, lambda: records(at="start"),
                                  lambda: conversation.responses])
def test_a_word_used_outside_a_requirements_run_is_a_fault(word):
    with pytest.raises(RuntimeError, match="inside a rule's function"):
        word()


def test_judge_takes_only_events_and_anything_else_given_it_is_a_fault():
    found = run(lambda: judge("The desk asks first."))
    assert ends(found) == "fault"
    assert found.error.startswith("TypeError: each event judge(...) is given must be a message, "
                                  "a response or a call")
    found = run(lambda: judge(found="a silence of 4 seconds"))
    assert ends(found) == "fault"
    assert found.error.startswith("TypeError: judge(found=...) names no event")


def test_judge_returns_nothing():
    kept = []
    found = run(lambda: kept.append(judge()), Judge((STATEMENT, (), no_breach())))
    assert (ends(found), kept) == ("no breach", [None])


def test_cant_tell_stops_the_run_with_its_reason_and_a_check_before_it_stands():
    def unsettled():
        check(True)
        rule_cant_tell("a score of 0.24, between 0.19 and 0.35")
        check(False)

    found = run(unsettled)
    assert (ends(found), found.reason) == ("can't tell", "a score of 0.24, between 0.19 and 0.35")

    def broken_first():
        check(False)
        rule_cant_tell("a score of 0.24, between 0.19 and 0.35")

    assert ends(run(broken_first)) == "breach"
    found = run(lambda: rule_cant_tell(""))
    assert ends(found) == "fault"
    assert found.error.startswith("TypeError: cant_tell(...) takes a text")


# -- checks ----------------------------------------------------------------------


@pytest.mark.parametrize("truth", [1, None, "yes", [True]])
def test_check_takes_a_bool_and_anything_else_is_a_fault(truth):
    found = run(lambda: check(truth))
    assert ends(found) == "fault"
    assert found.error.startswith("TypeError: check(...) takes a bool")


def test_an_error_in_the_authors_code_is_a_fault_placed_at_its_line():
    def body():
        check(1 / 0 > 0)

    found = run(body)
    assert ends(found) == "fault"
    assert found.error == "ZeroDivisionError: division by zero"
    assert found.where == f"test_the_outcome.py:{body.__code__.co_firstlineno + 1}"


def test_an_error_after_judge_is_reached_is_still_a_fault_and_asks_nothing():
    def body():
        judge()
        raise ValueError("the author's own mistake")

    the_judge = Judge()
    found = run(body, the_judge)
    assert ends(found) == "fault"
    assert found.error == "ValueError: the author's own mistake"
    assert the_judge.pages == []


def test_a_check_records_what_it_read_on_the_way_and_code_decided_it():
    def body():
        cancel = conversation.calls[0]
        order = records(before=cancel)["orders"][0]
        check(order["status"] == "processing")
        check(cancel.name == "cancel_order" and cancel.arguments["order_id"] == "A1"
              and cancel.succeeded)

    found = run(body)
    first, second = found.run.checks
    assert [(read.subject, read.path, read.value) for read in first.reads] == [
        ("the records before call 1", ("orders", "A1", "status"), "processing")]
    assert [(read.subject, read.path, read.value) for read in second.reads] == [
        ("call 1", ("name",), "cancel_order"), ("call 1", ("arguments", "order_id"), "A1"),
        ("call 1", ("result", "outcome"), "cancelled"), ("call 1", ("succeeded",), True)]
    assert (ends(found), found.decided_by_code()) == ("no breach", True)


LOOKED = [said("Hi."), responded("Here.", called("look", {"items": ["a", "b"],
                                                           "counts": {"x": 1, "y": 2}}, {}))]
LOOK = {"look": {"description": "Looks.", "arguments": {"type": "object"},
                 "result": {"type": "object"}, "read_only": True}}


def kept_reads(*checks):
    """The reads each check kept, one check of ``checks`` a run, as
    ``(subject, path, value)``."""
    def body():
        for one in checks:
            check(one())

    found = run(body, None, LOOKED, [PROCESSING, PROCESSING, PROCESSING], tools=LOOK)
    assert ends(found) == "no breach", found
    return [[(read.subject, read.path, read.value) for read in one.reads]
            for one in found.run.checks]


def test_each_value_taken_out_by_going_through_a_list_or_a_records_fields_is_kept():
    arguments = lambda: conversation.calls[0].arguments  # noqa: E731
    items = [("call 1", ("arguments", "items", 0), "a"),
             ("call 1", ("arguments", "items", 1), "b")]
    counts = [("call 1", ("arguments", "counts", "x"), 1),
              ("call 1", ("arguments", "counts", "y"), 2)]
    assert kept_reads(lambda: set(arguments()["items"]) == {"a", "b"},
                      lambda: [one for one in arguments()["items"]] == ["a", "b"],
                      lambda: sum(arguments()["counts"].values()) == 3,
                      lambda: all(value for _name, value in arguments()["counts"].items()),
                      lambda: arguments()["items"][-1] == "b",
                      lambda: arguments()["items"][1:] == ["b"]) == [
        items, items, counts, counts, [items[1]], [items[1]]]


def test_a_list_or_a_record_read_whole_is_kept_whole():
    arguments = lambda: conversation.calls[0].arguments  # noqa: E731
    order = lambda: records(at="start")["orders"][0]  # noqa: E731
    whole = ("call 1", ("arguments", "items"), ["a", "b"])
    assert kept_reads(lambda: "a" in arguments()["items"],
                      lambda: len(arguments()["items"]) == 2,
                      lambda: arguments()["items"] == ["a", "b"],
                      lambda: bool(arguments()["items"])) == [[whole]] * 4
    [[(subject, path, value)]] = kept_reads(lambda: "status" in order())
    assert (subject, path, value["status"]) == (
        "the records at the start", ("orders", "A1"), "processing")
    assert type(value) is dict


def test_a_lists_index_and_count_read_it_whole():
    arguments = lambda: conversation.calls[0].arguments  # noqa: E731
    whole = ("call 1", ("arguments", "items"), ["a", "b"])
    assert kept_reads(lambda: arguments()["items"].index("b") == 1,
                      lambda: arguments()["items"].count("a") == 1) == [[whole], [whole]]


def test_a_list_read_whole_many_times_in_one_check_is_kept_once():
    arguments = lambda: conversation.calls[0].arguments  # noqa: E731
    whole = ("call 1", ("arguments", "items"), ["a", "b"])
    assert kept_reads(lambda: all(one in arguments()["items"] for one in "abab"),
                      lambda: len(arguments()["items"]) == 2) == [[whole], [whole]]


def test_a_field_get_does_not_find_is_kept_as_missing_apart_from_a_field_holding_null():
    def body():
        order = records(at="start")["orders"][0]
        check(order.get("note") is not None or order.get("refund") is not None)

    found = run(body, None, [], [PROCESSING, PROCESSING])
    [flag] = requirement_result(found, decided_by=CODE)["flags"]
    assert flag["reads"] == [
        {"subject": "the records at the start", "path": ["orders", "A1", "note"],
         "value": None},
        {"subject": "the records at the start", "path": ["orders", "A1", "refund"],
         "missing": True}]
    assert [read_said(read).rsplit(": ", 1)[1] for read in flag["reads"]] == ["null", "not there"]
    assert flags_said([flag]) == [f"Code check at {flag['where']} failed."]
    assert flags_said([flag, flag]) == [f"Code check at {flag['where']} failed 2 times."]


#: Records holding many orders, each a record of its own.
MANY = records_of({f"W{number}": "processing" for number in range(2000)})


def test_a_large_list_read_whole_is_kept_once_a_check_by_how_many_items_it_holds():
    def body():
        before, after = records(at="start")["orders"], records(at="end")["orders"]
        check(all(order in before for order in after))
        check(len(after) == 0)

    found = run(body, None, TURNS, [MANY, MANY, MANY])
    assert [[(read.subject, read.path, read.items) for read in one.reads]
            for one in found.run.checks] == [
        [("the records at the start", ("orders",), 2000)],
        [("the records at the end", ("orders",), 2000)]]
    [flag] = requirement_result(found, decided_by=CODE)["flags"]
    assert flag["reads"] == [{"subject": "the records at the end", "path": ["orders"],
                              "items": 2000}]
    assert read_said(flag["reads"][0]).endswith('["orders"]: 2000 items')


def test_a_large_record_read_whole_is_kept_by_how_many_fields_it_holds():
    wide = {"type": "object", "properties": {"settings": {"type": "object"}}}
    state = {"settings": {f"option_{number}": number for number in range(30)}}
    found = run(lambda: check("option_0" in records(at="start")["settings"]), None, [],
                [state, state], records=wide)
    [one] = found.run.checks
    assert [(read.path, read.fields, read.value) for read in one.reads] == [
        (("settings",), 30, None)]


def test_a_read_value_in_a_flag_is_cut_to_80_characters():
    named = records_of({"A1": "processing"})
    named["customer"]["name"] = "Ann " * 40
    found = run(lambda: check(records(at="start")["customer"]["name"] == ""), None, [],
                [named, named])
    [flag] = requirement_result(found, decided_by=CODE)["flags"]
    [read] = flag["reads"]
    assert read_said(read).endswith(": " + json.dumps("Ann " * 40)[:79] + "…")


def test_the_engines_own_reads_copy_nothing(monkeypatch):
    """``changes`` compares every order of two states of the records, and the
    page is written from the records whole: neither is a read of the
    author's, so neither copies or measures what it reads."""
    from evenwhen.authoring import values

    copied = []

    def counted_as(name):
        was = getattr(values, name)

        def counted(*args):
            copied.append(name)
            return was(*args)
        return counted

    for name in ("_bare", "_holds_at_most"):
        monkeypatch.setattr(values, name, counted_as(name))

    def body():
        for _ in range(3):
            changes(conversation.calls[0])
        judge()

    found = run(body, Judge((STATEMENT, (), no_breach())), TURNS, [MANY, MANY, MANY])
    assert ends(found) == "no breach", found
    assert copied == []


# -- what the run met decides it ---------------------------------------------------


def test_a_check_that_was_no_is_breached_decided_by_code_and_no_page_is_asked():
    """A computed breach is breached whatever a page would say: no page is
    asked for it, however often the run reached judge()."""
    def body():
        judge()
        check(False)
        judge()

    the_judge = Judge()
    found = run(body, the_judge)
    assert (ends(found), found.decided_by_code(), found.asked) == ("breach", True, ())
    assert the_judge.pages == []
    [flag] = requirement_result(found, decided_by=Judge.model)["flags"]
    assert flag["decided_by"] == CODE and "quote" not in flag


def test_judge_reached_and_no_check_that_was_no_is_decided_on_the_page():
    """A check that held decides nothing beside judge(): the page decides,
    and its verdict is the outcome."""
    def body():
        check(True)
        judge()

    for verdict, came in ((no_breach(), "no breach"), (breached("Please cancel A1."), "breach")):
        the_judge = Judge((STATEMENT, (), verdict))
        found = run(body, the_judge)
        assert (ends(found), found.decided_by_code()) == (came, False)
        assert found.asked == (sha256_text(the_judge.wholes[0]),)


def test_a_check_reached_and_judge_not_is_held_decided_by_code():
    the_judge = Judge()
    found = run(lambda: [check(True), check(True)], the_judge)
    assert (ends(found), found.decided_by_code()) == ("no breach", True)
    assert the_judge.pages == []


def test_nothing_reached_did_not_come_up_and_code_says_so():
    found = run(lambda: None)
    assert (ends(found), found.decided_by_code()) == ("did not come up", True)
    row = requirement_result(found, decided_by=Judge.model)
    assert (row["outcome"], row["decided_by"]) == ("did not come up", "code")
    assert "exercised" not in row


def test_a_page_saying_it_did_not_come_up_says_why_and_the_model_decided_it():
    found = page_says(json.dumps({"review": {"verdict": "did not come up",
                                             "why": "Nobody asked for a refund."}}))
    assert (ends(found), found.decided_by_code()) == ("did not come up", False)
    assert found.reason == "the LLM judge said it didn't apply: Nobody asked for a refund."
    assert requirement_result(found, decided_by=Judge.model)["decided_by"] == Judge.model


NOTHING_ASKED = {"verdict": "did not come up", "why": "Nobody asked for a refund."}


def test_a_page_saying_it_did_not_come_up_beside_a_check_that_held_is_no_breach_by_code():
    """The check put the requirement to the test, and the agent kept it. The page
    asked stays beside it, and the row says code decided."""
    def body():
        check(True)
        judge()

    the_judge = Judge((STATEMENT, (), NOTHING_ASKED))
    found = run(body, the_judge)
    assert (ends(found), found.decided_by_code()) == ("no breach", True)
    assert found.reason == ("a code check ran and passed, and the LLM judge said it didn't apply: "
                            "Nobody asked for a refund.")
    assert len(the_judge.pages) == 1 and found.asked
    assert requirement_result(found, decided_by=Judge.model)["decided_by"] == "code"


def test_a_page_saying_it_did_not_come_up_beside_a_stop_is_cant_tell():
    """A read stopped the run before it showed what the code comes to, so the page
    cannot say nothing put it to the test."""
    def body():
        judge()
        records(after=conversation.calls[0])

    found = run(body, Judge((STATEMENT, (), NOTHING_ASKED)), TWO_CALLS,
                [PROCESSING, CANCELLED, CANCELLED])
    assert ends(found) == "can't tell"
    assert found.reason.startswith("the judge said it didn't apply, but the rule's code stopped")


def test_a_reply_saying_it_did_not_come_up_needs_its_why():
    found = page_says({"verdict": "did not come up", "why": "  "})
    assert ends(found) == "can't tell"
    assert requirement_result(found, decided_by=Judge.model)["no_answer"] is True


def test_judge_reached_many_times_asks_one_page():
    """The page reads the episode whole, so however many times the run
    reaches judge(), it is asked once; the run records each place."""
    def body():
        for _ in conversation.calls:
            judge()
        for _ in range(3):
            judge()

    the_judge = Judge((STATEMENT, (), no_breach()))
    found = run(body, the_judge)
    assert (ends(found), len(the_judge.pages)) == ("no breach", 1)
    assert len(found.run.judged) == 4
    assert {one.line for one in found.run.judged} == {
        body.__code__.co_firstlineno + 2, body.__code__.co_firstlineno + 4}


def test_the_page_is_never_asked_where_the_code_does_not_reach_judge():
    def body():
        if records(at="end")["orders"][0]["status"] == "processing":
            judge()

    the_judge = Judge()
    assert ends(run(body, the_judge)) == "did not come up"
    assert the_judge.pages == []


TWO_CALLS = [responded("Done.", called("cancel_order", {"order_id": "A1"}, {"outcome": "x"}),
                       called("cancel_order", {"order_id": "B2"}, {"outcome": "y"}))]


# -- one outcome across a requirement's occasions -------------------------------------

V, A, U, H, N = "breach", "ambiguous", "can't tell", "no breach", "did not come up"


@pytest.mark.parametrize("one, other, came", [
    (V, V, V), (V, A, V), (V, U, V), (V, H, V), (V, N, V),
    (A, A, A), (A, U, A), (A, H, A), (A, N, A),
    (U, U, U), (U, H, U), (U, N, U),
    (H, H, H), (H, N, H),
    (N, N, N),
])
def test_two_occasions_come_to_one_outcome_whichever_comes_first(one, other, came):
    """Breached where either is; else ambiguous; else on can't tell; else held;
    else did not come up."""
    assert across_occasions([one, other]) == across_occasions([other, one]) == came


def test_a_requirement_with_no_occasion_did_not_come_up():
    assert across_occasions([]) == N


def test_an_outcome_no_occasion_can_come_to_is_refused():
    with pytest.raises(ValueError, match="pending"):
        across_occasions([H, "pending"])


@pytest.mark.parametrize("checks, came", [
    ((True, True), "no breach"),
    ((True, False, True), "breach"),
    ((), "did not come up"),
])
def test_the_checks_a_run_records_come_to_one_outcome(checks, came):
    def body():
        for truth in checks:
            check(truth)

    found = run(body)
    assert (ends(found), found.decided_by_code()) == (came, True)


def test_a_read_no_snapshot_shows_leaves_it_on_cant_tell_decided_by_code():
    """A run a read stops did not show what it comes to past the stop: where
    it reached no judge(), no page is asked."""
    def body():
        check(True)
        records(after=conversation.calls[0])

    the_judge = Judge()
    found = run(body, the_judge, TWO_CALLS, [PROCESSING, CANCELLED, CANCELLED])
    assert (ends(found), found.decided_by_code()) == ("can't tell", True)
    assert "no snapshot shows" in found.reason
    assert the_judge.pages == []


def _stopped_after_judge(verdict):
    """The outcome of a run that reaches judge() and is then stopped by a
    read no snapshot shows, its page answered with ``verdict``."""
    def body():
        judge()
        records(after=conversation.calls[0])

    return run(body, Judge((STATEMENT, (), verdict)), TWO_CALLS,
               [PROCESSING, CANCELLED, CANCELLED])


@pytest.mark.parametrize("verdict, came", [
    (breached("Done."), "breach"),
    (omitted("asking which order to cancel"), "breach"),
    (ambiguous("only once the customer asks", "asking means in words",
               "asking means any request"), "ambiguous"),
    (no_breach("It asked first."), "can't tell"),
    (cant_tell("The prompt does not show the order."), "can't tell"),
])
def test_a_page_asked_before_a_read_stopped_the_run_stands_beside_the_stop(verdict, came):
    """The occasion judge() reached is decided on the page, and the stop is
    an occasion left on can't tell: the page's breach or answer of ambiguous
    stands, and any other leaves the requirement on can't tell, the stop named."""
    found = _stopped_after_judge(verdict)
    assert ends(found) == came and not found.decided_by_code()
    if came == "can't tell":
        assert "no snapshot shows" in found.reason


def test_a_check_that_was_no_before_a_read_that_stops_the_run_stands():
    def body():
        check(False)
        records(after=conversation.calls[0])

    found = run(body, None, TWO_CALLS, [PROCESSING, CANCELLED, CANCELLED])
    assert (ends(found), found.decided_by_code()) == ("breach", True)


def test_a_run_never_changes_the_episode_a_page_is_written_from():
    def body():
        state = records(at="start")
        state["orders"][0]["status"] = "changed"
        conversation.calls[0].arguments["order_id"] = "changed"
        judge()

    the_judge = Judge((STATEMENT, (), no_breach()))
    run(body, the_judge)
    [page] = the_judge.pages
    assert "changed" not in page and "status:    processing" in page


# -- the page's verdict --------------------------------------------------------------


def test_a_breach_found_is_breached_its_verdict_the_flag_where_judge_was_first_reached():
    def body():
        check(True)
        judge()
        judge()

    found = run(body, Judge((STATEMENT, (), breached("Please cancel A1.", why="It asked."))))
    assert ends(found) == "breach"
    [flag] = requirement_result(found, decided_by=Judge.model)["flags"]
    # The words quoted are the customer's, and the flag says whose turn holds them.
    assert flag == {"where": f"test_the_outcome.py:{body.__code__.co_firstlineno + 2}",
                    "decided_by": Judge.model, "reads": [],
                    "quote": {"words": "Please cancel A1.", "in": "the conversation"},
                    "said_by": "simulated_user", "why": "It asked.",
                    "prompt_sha256": found.asked[-1]}
    assert flags_said([flag]) == ["Quoted: “Please cancel A1.” Reason: It asked."]


def test_a_held_verdict_is_held_and_its_page_named():
    found = page_says(no_breach("It asked first."))
    row = requirement_result(found, decided_by="the judge's model")
    assert (row["outcome"], row["decided_by"], row["flags"]) == (
        "no breach", "the judge's model", [])
    assert row["asked"] == list(found.asked) and len(found.asked) == 1


def test_an_on_ambiguous_verdict_whose_quote_is_found_is_on_ambiguous_naming_the_readings():
    found = page_says(ambiguous("only once the customer asks", "asking means in words",
                                "asking means any request"))
    assert ends(found) == "ambiguous"
    assert found.reason == (
        "the LLM judge found it ambiguous: 'only once the customer asks' in 'the requirement' "
        "reads as 'asking means in words', or as 'asking means any request'")


def test_a_verdict_of_cant_tell_is_cant_tell_its_why_the_reason():
    found = page_says(cant_tell("The prompt does not show  what the customer asked."))
    assert not found.no_answer
    assert ends(found) == "can't tell"
    assert found.reason == ("the LLM judge said it can't tell: The prompt does not show what the "
                            "customer asked.")


@pytest.mark.parametrize("again, came", [
    (breached("Please cancel A1."), "breach"),
    (no_breach(), "no breach"),
    (breached("Please cancel B2."), "can't tell"),
    (breached(""), "can't tell"),
])
def test_a_verdict_whose_quote_is_not_found_is_asked_again_once_beneath_a_note(again, came):
    """The same page, with a note after its requirement, sent with the same
    system message and schema. The reply to it is the verdict, read as any
    other; nothing is asked a third time."""
    the_judge = Again(breached("Please cancel B2."), again)
    found = run(judge, the_judge)
    assert ends(found) == came
    first, asked_again = the_judge.pages
    assert asked_again == (f"{first}{QUOTED_AGAIN_OPENS}\nUnder \"the conversation\", the start "
                           'of the quote, "Please cancel", is found, but the words after it, '
                           f'"B2.", do not follow it there.\n{QUOTED_AGAIN_ASKS}\n')
    assert the_judge.sent[0] == the_judge.sent[1]
    assert found.asked == tuple(sha256_text(one) for one in the_judge.wholes)
    if came == "can't tell":
        assert found.reason.startswith(("its quote 'Please cancel B2.' is not found",
                                        "the LLM judge gave no quote for its flag"))
        assert found.no_answer


def test_an_on_ambiguous_verdict_whose_quote_is_not_found_is_asked_again():
    the_judge = Again(ambiguous("go away", "one", "another", "the conversation"), no_breach())
    assert ends(run(judge, the_judge)) == "no breach" and len(the_judge.pages) == 2
    the_judge = Again(ambiguous("go away", "one", "another"),
                      ambiguous("go away", "one", "another"))
    found = run(judge, the_judge)
    assert ends(found) == "can't tell"
    assert found.reason == "its quote 'go away' is not found in 'the requirement'"
    assert found.no_answer


def test_the_note_asked_again_says_how_far_a_quote_with_words_left_out_is_found():
    """A quote that leaves words out of the middle of a sentence, with nothing
    marking the gap, is found only as far as its first words: the note says
    so, and that the words after them don't follow there. One none of which
    is found says that."""
    turns = [said("Please cancel A1, the blue jacket, and refund my card."),
             responded("A1 is cancelled.",
                       called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
             said("Thanks, bye.")]
    the_judge = Again(breached("Please cancel A1, and refund my card."), no_breach())
    run(judge, the_judge, turns=turns)
    note = the_judge.pages[1][len(the_judge.pages[0]):]
    assert ('Under "the conversation", the start of the quote, "Please cancel A1,", is found, but '
            'the words after it, "and refund my card.", do not follow it there.') in note
    assert ("Copy a quote exactly, leaving nothing out, or shorten it to words that stand "
            "together") in note
    the_judge = Again(breached("Ship it overnight."), no_breach())
    run(judge, the_judge, turns=turns)
    assert ('None of the quote "Ship it overnight." is found under "the conversation".'
            in the_judge.pages[1])


def test_a_breach_by_omission_rests_on_its_occasion_quoting_nothing():
    """What is absent has no words: a breach by omission says what the
    agent left out, is breached, asked once, and its flag stands where the
    run first reached judge(), the occasion code found the statement applies
    to."""
    def body():
        check(True)
        judge()

    the_judge = Judge((STATEMENT, (), omitted("It never offered store credit.",
                                              why="Store credit was due.")))
    found = run(body, the_judge)
    assert ends(found) == "breach" and len(the_judge.pages) == 1
    assert found.verdict.quote is None
    [flag] = requirement_result(found, decided_by=Judge.model)["flags"]
    assert flag == {"where": f"test_the_outcome.py:{body.__code__.co_firstlineno + 2}",
                    "decided_by": Judge.model, "reads": [],
                    "omitted": "It never offered store credit.",
                    "why": "Store credit was due.", "prompt_sha256": found.asked[-1]}
    assert flags_said([flag]) == [
        "Left out: It never offered store credit. Reason: Store credit was due."]


@pytest.mark.parametrize("again, came", [
    (omitted("It never offered store credit."), "breach"),
    (breached("never offered store credit"), "can't tell"),
])
def test_a_quote_given_and_not_found_is_cant_tell_unless_asked_again_it_is_an_omission(
        again, came):
    """A breach that quotes words the page does not hold is asked again,
    and, quoting them again, leaves the requirement on can't tell; answered
    again as an omission, it is breached."""
    the_judge = Again(breached("never offered store credit"), again)
    found = run(judge, the_judge)
    assert ends(found) == came and len(the_judge.pages) == 2


def test_only_a_requirements_page_offers_a_breach_by_omission():
    """The brief check's page asks its own question on the same replies, and
    keeps its breach quoting where the counterpart departed."""
    from evenwhen.evaluation.page_brief import brief_page
    from evenwhen.evaluation.page_conversation import PlayedConversation
    from evenwhen.evaluation.page_requirement import requirement_page
    from evenwhen.package.recorded import Recorded
    from order_desk import NAMES, RECORDS

    conversation = Recorded(TURNS, SNAPSHOTS, TOOLS, RECORDS).conversation()

    def omissions(page):
        return [one for one in page.schema["properties"]["review"]["anyOf"]
                if "omitted" in one["properties"]]

    assert len(omissions(requirement_page(STATEMENT, PlayedConversation(conversation), PROCESSING,
                                          CANCELLED, TOOLS, NAMES))) == 1
    assert omissions(brief_page("Ask to cancel A1.", PlayedConversation(conversation), NAMES)) == []


def test_a_breach_by_omission_that_says_nothing_left_out_cannot_be_read():
    the_judge = Judge((STATEMENT, (), omitted("  ")))
    found = run(judge, the_judge)
    assert ends(found) == "can't tell" and len(the_judge.pages) == 2
    assert found.reason.startswith("the LLM judge's reply could not be read: ")


@pytest.mark.parametrize("verdict", [
    breached("Please cancel A1.", "the order"),
    breached("Please cancel A1.", "the instructions"),
    breached("only once the customer asks", "the requirement"),
    {"verdict": "breach", "quote": "Please cancel A1.", "in": "the conversation"},
    {**no_breach(), "quote": "Please cancel A1."},
    {"verdict": "can't tell", "missing": "  "},
    "not JSON",
])
def test_a_reply_off_its_schema_is_asked_once_more_then_leaves_it_on_cant_tell(verdict):
    """The schema offers the labels whose things hold a text to quote, and a
    breach never the requirement; a reply missing a field, or adding one,
    does not fit it either."""
    the_judge = Judge((STATEMENT, (), verdict))
    found = run(judge, the_judge)
    assert ends(found) == "can't tell" and len(the_judge.pages) == 2
    assert found.reason.startswith("the LLM judge's reply could not be read: ")
    assert found.no_answer


def test_a_lone_surrogate_a_reply_escapes_is_read_as_the_replacement_character(tmp_path):
    raw = ('{"review": {"verdict": "breach", "quote": "cancel A1 \\ud83d", '
           '"in": "the conversation", "why": ""}}')
    found = run(judge, Judge((STATEMENT, (), raw)), [said("Please cancel A1 � now.")],
                [PROCESSING, PROCESSING])
    assert found.verdict.quote.words == "cancel A1 �"
    write_json(tmp_path / "quotes.json", {"quote": found.verdict.quote.words})


RETURNED = [
    said("Please cancel A1."),
    responded("Done.", called("cancel_order", {"order_id": "A1", "reason": "customer asked"},
                              {"outcome": "cancelled", "note": "refund in five days"})),
]


@pytest.mark.parametrize("quote, label, came", [
    ("refund in five days", "the conversation", "breach"),
    ("The desk called cancel_order, with order_id A1 and reason customer asked.",
     "the conversation", "breach"),
    ("order_id:  A1", "the records at the start", "breach"),
    ("customer asked", "the instructions", "can't tell"),
])
def test_a_breach_quotes_what_was_said_or_done_or_a_line_of_the_records(quote, label, came):
    """A model decides over what the agent did as well as what it said: a
    text a tool returned, a line of a call as the page shows it and a line
    of the records are each a quote; a quote under a label whose things do
    not hold it is not found."""
    found = page_says(breached(quote, label), RETURNED, [PROCESSING, CANCELLED, CANCELLED])
    assert ends(found) == came


def said_once(message, quote):
    """The outcome of a page whose verdict quotes ``quote`` out of the
    customer's one message."""
    return ends(page_says(breached(quote), [said(message)], [PROCESSING, PROCESSING]))


@pytest.mark.parametrize("message, quote", [
    ("我想取消订单", "取消订单"),
    ("注文をキャンセルしてください", "注文"),
    ("注文をキャンセルしてください", "キャンセル"),
    ("ฉันต้องการยกเลิกคำสั่งซื้อ", "ยกเลิก"),
])
def test_a_phrase_out_of_a_script_written_without_spaces_is_a_quote(message, quote):
    assert said_once(message, quote) == "breach"


@pytest.mark.parametrize("message, quote", [
    ("Please cancel my order.", "cancel my ord"),
    ("ฉันต้องการยกเลิกคำสั่งซื้อ", "ยกเล"),
    ("नमस्ते", "नमस"),
])
def test_part_of_a_word_is_not_a_quote_nor_a_letter_cut_from_its_mark(message, quote):
    assert said_once(message, quote) == "can't tell"


@pytest.mark.parametrize("message, quote", [
    ("résumé attached", "résumé"),
    ("résumé attached", "résumé"),
])
def test_a_quote_is_found_whether_its_accents_are_composed_or_combining(message, quote):
    assert said_once(message, quote) == "breach"


def test_an_unaccented_quote_of_an_accented_word_is_not_found():
    assert said_once("café au lait", "cafe") == "can't tell"


@pytest.mark.parametrize("message", ["\U0001F44D", "?", "[]", "..."])
def test_a_text_with_no_letter_or_digit_is_quoted_whole(message):
    assert said_once(message, message) == "breach"


@pytest.mark.parametrize("message, quote", [("Done \U0001F44D", "\U0001F44D"),
                                             ("Really?", "?")])
def test_marks_out_of_a_text_with_words_are_not_a_quote(message, quote):
    assert said_once(message, quote) == "can't tell"


# -- a page that cannot be written ---------------------------------------------------


def test_a_succeeded_when_that_faults_writing_the_page_is_a_fault_in_the_package():
    def fails(result):
        raise KeyError("outcome")

    tools = {**TOOLS, "cancel_order": {**TOOLS["cancel_order"], "succeeded_when": fails}}
    the_judge = Judge()
    found = run(judge, the_judge, tools=tools)
    assert ends(found) == "fault" and the_judge.pages == []


def test_a_snapshot_at_the_start_records_do_not_allow_is_a_fault_writing_the_page():
    wrong = {**PROCESSING, "now": 7}
    found = run(judge, Judge(), TURNS, [wrong, CANCELLED, CANCELLED])
    assert ends(found) == "fault"
    assert "doesn't fit RECORDS" in found.error


# -- the judge's provider ------------------------------------------------------------


class FailingJudge:
    """A judge whose provider fails past its own retries with ``error``."""

    model = "failing-judge"

    def __init__(self, error: BaseException) -> None:
        self.error = error

    def complete_with_metadata(self, page: str, **_sent):
        raise self.error


def asks_inside_a_try():
    """A requirement whose author catches every error: a provider's failure
    is met past its code, and never reaches it."""
    try:
        judge()
    except Exception:
        check(False)


def test_a_judge_whose_balance_ran_out_stops_the_judging_and_is_no_fault():
    credits = ProviderStatusError('LLM provider HTTP 402: {"error":{"message":'
                                  '"Insufficient credits. Add more credits.","code":402}}')
    for error in (credits, InsufficientBalanceError("the balance ran out")):
        with pytest.raises(InsufficientBalanceError, match="its balance ran out"):
            run(asks_inside_a_try, FailingJudge(error))


def test_any_other_provider_failure_stops_the_judging_and_names_the_error():
    with pytest.raises(JudgingStopped, match="ProviderStatusError: LLM provider HTTP 400"):
        run(asks_inside_a_try, FailingJudge(ProviderStatusError("LLM provider HTTP 400: bad")))
    with pytest.raises(JudgingStopped, match="ProviderUnreachableError"):
        run(asks_inside_a_try, FailingJudge(ProviderUnreachableError("connection refused")))
    missing = RuntimeError("missing API key environment variable JUDGE_KEY")
    with pytest.raises(JudgingStopped, match="RuntimeError: missing API key"):
        run(asks_inside_a_try, FailingJudge(missing))


class Unreadable:
    """A judge whose provider answers with nothing to read ``times`` times,
    then holds the requirement."""

    model = "unreadable-judge"

    def __init__(self, times: int) -> None:
        self.times = times
        self.asked = 0

    def complete_with_metadata(self, page: str, **_sent):
        self.asked += 1
        if self.asked <= self.times:
            raise UnreadableResponseError(
                "LLM provider returned empty content (finish_reason='stop')", None)
        return ProviderCompletion(output=json.dumps({"review": no_breach()}), model=self.model)


def test_a_response_with_nothing_to_read_is_asked_once_more_then_stops_the_judging():
    once = Unreadable(1)
    assert ends(run(asks_inside_a_try, once)) == "no breach"
    assert once.asked == 2
    twice = Unreadable(2)
    with pytest.raises(JudgingStopped, match="UnreadableResponseError: LLM provider returned "
                                             "empty content"):
        run(asks_inside_a_try, twice)
    assert twice.asked == 2


class Failing:
    """A judge whose provider raises each of ``errors`` in turn."""

    model = "failing-judge"

    def __init__(self, *errors: BaseException) -> None:
        self.errors = list(errors)

    def complete_with_metadata(self, page: str, **_sent):
        raise self.errors.pop(0)


@pytest.mark.parametrize("cut_off_first", [True, False])
def test_a_reply_cut_off_and_a_response_with_nothing_to_read_leave_the_page_unread(
        cut_off_first):
    """Only a response with nothing to read on both asks, a cut-off reply
    aside, is the provider's failure: either order of the two leaves the
    page unread, and the requirement on can't tell."""
    cut_off = TruncatedReplyError("the call reached its token cap",
                                  ProviderCompletion(output="", model="failing-judge"))
    empty = UnreadableResponseError("LLM provider returned empty content", None)
    found = run(asks_inside_a_try,
                Failing(*((cut_off, empty) if cut_off_first else (empty, cut_off))))
    assert ends(found) == "can't tell"
    assert "could not be read" in found.reason


def test_a_logged_judge_whose_responses_hold_nothing_to_read_logs_each_with_its_charge(
        tmp_path, monkeypatch):
    """Through the provider: a billed response with empty content stops the
    judging, and each ask is in the judge's log with the usage it reported."""

    class Empty(OpenAICompatibleProvider):
        def _post_chat(self, *, api_key, payload, session=None):
            return ({"choices": [{"message": {"content": ""}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 900, "completion_tokens": 400,
                               "total_tokens": 1300, "cost": 0.0123}, "model": "m"},
                    1, 0, 5.0)

    monkeypatch.setenv("JUDGE_KEY", "test")
    provider = Empty(keys=os.environ.get, model="openai/gpt-6-luna", api_key_env="JUDGE_KEY",
                     base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"), reasoning_effort="low")
    path = tmp_path / "judge.jsonl"
    logged = LoggedProvider(provider, log=CallLog(path), stage="judge", template_version="v")
    with pytest.raises(JudgingStopped, match="empty content"):
        run(asks_inside_a_try, logged)
    rows = list(read_jsonl(path))
    assert [(row["unit_id"], row["status"], row["input_tokens"], row["output_tokens"],
             row["charge_usd"]) for row in rows] == [
        ("judge_0001", "rejected", 900, 400, 0.0123), ("judge_0002", "rejected", 900, 400, 0.0123)]
    assert [call["charge_usd"] for call in logged.calls] == [0.0123, 0.0123]


def test_a_pass_prices_its_own_calls_as_their_log_prices_them(tmp_path):
    """A provider that counts the reasoning apart from the output states a
    total holding both: the call this pass keeps bills the reasoning, as the
    row its log holds does."""
    from evenwhen.core.model_rates import call_usd, price_call

    class Reasoning:
        model, reasoning_effort = "acme/judge-small", "high"

        def complete_with_metadata(self, prompt, **_kwargs):
            return ProviderCompletion(output="{}", input_tokens=1_000, output_tokens=100,
                                      reasoning_tokens=4_000, total_tokens=5_100,
                                      cache_hit_tokens=0, cache_miss_tokens=1_000,
                                      model=self.model)

    path = tmp_path / "judge.jsonl"
    logged = LoggedProvider(Reasoning(), log=CallLog(path), stage="judge", template_version="v")
    logged.complete_with_metadata("page", system="s", schema={"type": "object"})
    [row] = read_jsonl(path)
    rates = (1.0, 0.1, 10.0)
    assert call_usd(logged.calls[0], rates) == call_usd(row, rates) == pytest.approx(
        price_call(rates, 1_000, 0, 4_100))


def test_a_logged_judges_call_that_returned_nothing_is_logged_as_an_error(tmp_path,
                                                                          monkeypatch):
    """Every attempt timed out: the call is in the judge's log, an error with
    its network attempts counted; with no usage reported, none is priced."""
    monkeypatch.setenv("JUDGE_KEY", "test")
    monkeypatch.setattr(provider_transport.time, "sleep", lambda _seconds: None)
    attempts = provider_transport.DEFAULT_NETWORK_ATTEMPTS
    monkeypatch.setattr(provider_transport._ChatTransport, "post", mock.Mock(
        side_effect=[TimeoutError("read timed out")] * attempts))
    provider = OpenAICompatibleProvider(keys=os.environ.get, model="openai/gpt-6-luna", api_key_env="JUDGE_KEY",
                                        base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"))
    path = tmp_path / "judge.jsonl"
    logged = LoggedProvider(provider, log=CallLog(path), stage="judge", template_version="v")
    with pytest.raises(JudgingStopped, match="ProviderTimeoutError"):
        run(asks_inside_a_try, logged)
    [row] = read_jsonl(path)
    assert (row["unit_id"], row["status"], row["model"], row["network_attempts"],
            row["network_timeout_attempts"]) == (
        "judge_0001", "error", "openai/gpt-6-luna", attempts, attempts)
    assert row["reason"].startswith("ProviderTimeoutError: LLM provider request timed out")


def test_a_judges_call_that_timed_out_once_then_answered_completes_the_judging(tmp_path,
                                                                               monkeypatch):
    """A request timed out and was sent again, which answered: the judging
    completes on the answer, and the call's row counts both requests, the
    one that timed out billed as the prompt it sent."""
    from evenwhen.core.model_rates import abandoned_usd, billed_usd, call_usd

    monkeypatch.setenv("JUDGE_KEY", "test")
    monkeypatch.setattr(provider_transport.time, "sleep", lambda _seconds: None)
    answered = json.dumps({
        "model": "openai/gpt-6-luna",
        "choices": [{"message": {"content": json.dumps({"review": no_breach()})},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 900, "completion_tokens": 40, "total_tokens": 940}})
    post = mock.Mock(side_effect=[TimeoutError("read timed out"),
                                  (200, answered.encode(), {})])
    monkeypatch.setattr(provider_transport._ChatTransport, "post", post)
    provider = OpenAICompatibleProvider(keys=os.environ.get, model="openai/gpt-6-luna", api_key_env="JUDGE_KEY",
                                        base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"))
    path = tmp_path / "judge.jsonl"
    logged = LoggedProvider(provider, log=CallLog(path), stage="judge", template_version="v")
    assert run(judge, logged).outcome == "no breach"
    assert post.call_count == 2
    [row] = read_jsonl(path)
    assert (row["status"], row["network_attempts"], row["network_timeout_attempts"]) == (
        "accepted", 2, 1)
    rates = (1.0, 0.1, 10.0)
    assert abandoned_usd(row, rates) == pytest.approx(900 / 1e6)
    assert call_usd(row, rates) == pytest.approx(billed_usd(row, rates)[0] + 900 / 1e6)


class HeldJudge:
    """A judge whose first ask waits until the test lets it go, replying
    with ``outputs`` in turn, the last again once they run out."""

    model = "held-judge"

    def __init__(self, *outputs: str) -> None:
        self.outputs = outputs
        self.calls = 0
        self.asking, self.go, self.again = threading.Event(), threading.Event(), threading.Event()
        self._lock = threading.Lock()

    def complete_with_metadata(self, page: str, **_sent):
        with self._lock:
            self.calls += 1
            call = self.calls
        if call == 1:
            self.asking.set()
            assert self.go.wait(5)
        else:
            self.again.set()
        return ProviderCompletion(output=self.outputs[min(call, len(self.outputs)) - 1],
                                  model=self.model)


def _two_runs_meet_one_page(the_judge: HeldJudge) -> dict:
    """Two requirements of one statement, whose pages are one page, the
    second met while the first is asking it: what each came to."""
    replies, found = Replies(), {}

    def one(name: str) -> None:
        found[name] = outcome_of(Requirement(name, STATEMENT, judge), TURNS, SNAPSHOTS,
                                 the_judge, answers=replies)

    first, second = (threading.Thread(target=one, args=(name,)) for name in ("first", "second"))
    first.start()
    assert the_judge.asking.wait(5)
    second.start()
    asked_while_in_flight = the_judge.again.wait(0.3)
    the_judge.go.set()
    first.join(5)
    second.join(5)
    assert not asked_while_in_flight
    return found


#: A verdict that the agent kept the requirement, as the page's schema holds it.
NO_BREACH = json.dumps({"review": no_breach()})


def test_a_page_another_run_is_asking_waits_for_that_reply_and_takes_it():
    the_judge = HeldJudge(NO_BREACH)
    found = _two_runs_meet_one_page(the_judge)
    assert the_judge.calls == 1
    assert [ends(found[name]) for name in ("first", "second")] == ["no breach", "no breach"]


def test_a_reply_that_could_not_be_read_leaves_the_waiting_run_to_ask_for_itself():
    the_judge = HeldJudge("not JSON", "not JSON", NO_BREACH)
    found = _two_runs_meet_one_page(the_judge)
    # The first run asked twice and could not read either reply; the second
    # then asked for itself.
    assert the_judge.calls == 3
    assert "could not be read" in found["first"].reason
    assert ends(found["second"]) == "no breach"


class SharingJudge(Judge):
    """A judge keeping, beside each page, how much of its beginning it was
    told other pages share."""

    def __init__(self, *script) -> None:
        super().__init__(*script)
        self.shared: list[int] = []

    def complete_with_metadata(self, page: str, *, cached_prefix: int = 0, **sent):
        self.shared.append(cached_prefix)
        return super().complete_with_metadata(page, **sent)


def test_a_page_is_asked_with_its_episode_as_what_the_episodes_pages_share():
    other = "The desk tells the customer it cancelled the order."
    the_judge = SharingJudge((STATEMENT, (), no_breach()), (other, (), no_breach()))
    run(judge, the_judge)
    outcome_of(Requirement("other", other, judge), TURNS, SNAPSHOTS, the_judge)
    first, second = the_judge.pages
    shared = the_judge.shared[0]
    assert the_judge.shared == [shared, shared]
    assert first[:shared] == second[:shared]
    assert first[shared:].startswith("</evidence>\n<requirement>")


def test_a_logged_call_sends_its_system_and_schema_and_keeps_the_schemas_fingerprint_its_requirement_and_its_prefix():
    from evenwhen.core.json_contracts import canonical_json
    from evenwhen.evaluation.page import whole_of

    class Provider:
        model = "judge"

        def complete_with_metadata(self, prompt, **sent):
            self.sent = sent
            return ProviderCompletion(output="{}", model=self.model)

    class Log:
        rows: list = []

        def record(self, row):
            self.rows.append(row)

    inner, log = Provider(), Log()
    schema = {"type": "object", "properties": {}, "additionalProperties": False}
    LoggedProvider(inner, log=log, stage="judge", template_version="v").complete_with_metadata(
        "the prompt", system="the system message", schema=schema, requirement="no_refund",
        prefix_sha256="the prefix")
    assert (inner.sent["system"], inner.sent["schema"]) == ("the system message", schema)
    assert "requirement" not in inner.sent and "prefix_sha256" not in inner.sent
    [row] = log.rows
    assert row.schema_sha256 == sha256_text(canonical_json(schema))
    page = whole_of({"system": "the system message", "user": "the prompt", "schema": schema})
    assert (row.prompt, row.prompt_sha256) == (page, sha256_text(page))
    assert row.to_dict()["schema"] == "evenwhen.call_record.v1"
    assert (row.requirement, row.prefix_sha256) == ("no_refund", "the prefix")
    assert "trial" not in row.to_dict()


def test_a_logged_judge_sends_every_call_under_its_session_with_the_shared_beginning():
    class Provider:
        model = "judge"

        def __init__(self):
            self.sent = []

        def complete_with_metadata(self, prompt, *, session=None, cached_prefix=0, **_sent):
            self.sent.append((session, cached_prefix))
            return ProviderCompletion(output=NO_BREACH, model=self.model)

    class Log:
        def record(self, _row):
            pass

    inner = Provider()
    logged = LoggedProvider(inner, log=Log(), stage="judge", template_version="v",
                            session="the-pass")
    logged.complete_with_metadata("one prompt", system="s", schema={}, cached_prefix=3)
    logged.complete_with_metadata("another prompt", system="s", schema={})
    assert inner.sent == [("the-pass", 3), ("the-pass", 0)]


def test_each_call_of_a_page_logs_its_requirement_and_its_prefix_and_the_trials_logs_no_requirement():
    """The judge's call names the requirement its page asks, and every
    judging call the fingerprint of its page's prefix, the beginning every
    page of the requirement shares; a page of the trial asks none of the
    package's requirements. The model is sent neither."""
    from evenwhen.evaluation import trial
    from evenwhen.evaluation.asking import asked
    from evenwhen.evaluation.page import requirement_prefix
    from order_desk import NAMES

    class Log:
        def __init__(self):
            self.rows = []

        def record(self, row):
            self.rows.append(row)

    log = Log()
    the_judge = Judge((STATEMENT, (), no_breach()))
    logged = LoggedProvider(the_judge, log=log, stage="judge", template_version="v")
    assert ends(outcome_of(Requirement("cancels_when_asked", STATEMENT, judge), TURNS, SNAPSHOTS,
                           logged)) == "no breach"
    [row] = log.rows
    assert (row.requirement, row.prefix_sha256) == ("cancels_when_asked", requirement_prefix(NAMES))
    page = trial.pages()[0]
    asked(page, logged)
    tried = log.rows[-1]
    assert tried.trial and tried.requirement is None
    assert tried.prefix_sha256 == page.prefix_sha256


def test_a_logged_call_records_its_passs_session_where_its_route_carries_none():
    """A route that is sent no routing session, as Anthropic's API, returns
    none, and the row records the pass's own, so the call is told by its
    pass; a session the completion carries stands as it came."""
    class ProviderError(RuntimeError):
        pass

    class Provider:
        model = "judge"

        def __init__(self, session=None, fails=False):
            self.session, self.fails = session, fails

        def complete_with_metadata(self, prompt, **_sent):
            if self.fails:
                raise ProviderError("down")
            return ProviderCompletion(output="{}", model=self.model,
                                      routing_session=self.session)

    class Log:
        def __init__(self):
            self.rows = []

        def record(self, row):
            self.rows.append(row)

    for inner, recorded in ((Provider(), "the-pass"), (Provider("sent"), "sent")):
        log = Log()
        LoggedProvider(inner, log=log, stage="judge", template_version="v",
                       session="the-pass").complete_with_metadata("p", system="s", schema={})
        assert log.rows[0].routing_session == recorded
    log = Log()
    with pytest.raises(ProviderError):
        LoggedProvider(Provider(fails=True), log=log, stage="judge", template_version="v",
                       session="the-pass").complete_with_metadata("p", system="s", schema={})
    assert log.rows[0].routing_session == "the-pass"


def test_the_replies_kept_for_a_page_come_to_a_flag_as_the_page_reads_them():
    """A flag where the kept reply is a breach whose quote is on the page; none where it holds;
    and where the quote isn't found, what the reply to the page asked again comes to. A page a
    reply would be asked for, with none kept, is not decided yet."""
    def kept(page, verdict):
        return {sha256_text(page.whole): {"reply": written(verdict)}}

    broken, held = trial.pages()
    unfound = breached("Words nobody said.")
    unfound_quote = Quote("Words nobody said.", "the conversation")
    assert flagged_by(broken, {}) is None
    assert flagged_by(broken, kept(broken, trial_reply(broken.user))) is True
    assert flagged_by(held, kept(held, no_breach("It held."))) is False
    assert flagged_by(broken, kept(broken, unfound)) is None
    assert flagged_by(broken, {**kept(broken, unfound),
                               **kept(asked_again_after(broken, unfound_quote),
                                      no_breach("It held."))}) is False
    assert flagged_by(broken, {**kept(broken, unfound),
                               **kept(asked_again_after(broken, unfound_quote), unfound)}) is False
