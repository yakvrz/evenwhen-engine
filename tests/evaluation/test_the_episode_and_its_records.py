"""The episode and its records as a requirement's code reads them: the sides
of a happening, the snapshots that show a point, ``changes``, and the values
the package's schemas type."""
from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import pytest

from evenwhen.authoring import changes, check, judge, records
from evenwhen.authoring.conversation import conversation
from evenwhen.authoring.values import typed
from evenwhen.authoring.words import Change, Requirement
from order_desk import (
    TOOLS,
    Judge,
    called,
    ends,
    no_breach,
    outcome_of,
    records_of,
    responded,
    said,
)


def seen(body, turns, snapshots, **declared):
    """What ``body`` returns, run as a requirement's function on the episode."""
    kept = []

    def function():
        kept.append(body())
        check(True)

    found = outcome_of(Requirement("reads", "It reads.", function), turns, snapshots,
                       **declared)
    assert ends(found) == "no breach", found
    return kept[0]


#: An episode of two messages and two responses, the first of two calls.
TURNS = [
    said("Please cancel A1."),
    responded("A1 is cancelled.",
              called("look_up_order", {"order_id": "A1"}, {"status": "processing"}),
              called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
    said("Thanks."),
    responded("You're welcome."),
]
PROCESSING, CANCELLED = records_of({"A1": "processing"}), records_of({"A1": "cancelled"})
SNAPSHOTS = [PROCESSING, CANCELLED, CANCELLED, CANCELLED]


def texts(conversation):
    return [(type(one).__name__, one.text, [call.name for call in one.calls]
             if hasattr(one, "calls") else None) for one in conversation]


# -- the episode -----------------------------------------------------------------


def test_the_episode_is_its_responses_and_messages_in_order():
    assert seen(lambda: texts(conversation), TURNS, SNAPSHOTS) == [
        ("Message", "Please cancel A1.", None),
        ("Response", "A1 is cancelled.", ["look_up_order", "cancel_order"]),
        ("Message", "Thanks.", None),
        ("Response", "You're welcome.", [])]


def test_its_parts_are_real_lists_made_afresh_at_every_read():
    def body():
        responses = conversation.responses
        responses.clear()
        return (type(responses), type(conversation.messages), type(conversation.calls),
                len(conversation.responses), [call.name for call in conversation.calls])

    assert seen(body, TURNS, SNAPSHOTS) == (list, list, list, 2,
                                            ["look_up_order", "cancel_order"])


def test_a_response_carries_what_the_operator_told_the_agent_and_a_part_of_it_the_same():
    policy = "Refunds take five business days."
    turns = [TURNS[0], {**TURNS[1], "instructions": policy}, *TURNS[2:]]

    def body():
        first, second = conversation.responses
        part = conversation(after=first.calls[0]).responses[0]
        return (first.instructions.text, part is first, part.instructions.text,
                second.instructions.text)

    assert seen(body, turns, SNAPSHOTS) == (policy, False, policy, "")


def test_reading_the_instructions_is_kept_on_the_way_to_the_next_check():
    def body():
        check(conversation.responses[0].instructions.text == "")

    found = outcome_of(Requirement("reads", "It reads.", body), TURNS, SNAPSHOTS)
    [one] = found.run.checks
    assert [(read.subject, read.path, read.value) for read in one.reads] == [
        ("response 1", ("instructions", "text"), "")]


def test_a_response_with_no_text_has_the_empty_text_and_a_stop_is_no_message():
    """The counterpart's stop ends the episode and says nothing, so it is not
    on the line: nothing the counterpart did not say appears there."""
    turns = [{"sender": "simulated_user", "text": "Hi.", "calls": []},
             {"sender": "agent", "text": None, "calls": []},
             {"sender": "simulated_user", "text": None, "calls": []}]
    assert seen(lambda: [(type(one).__name__, one.text) for one in conversation], turns,
                [PROCESSING, PROCESSING, PROCESSING]) == [("Message", "Hi."), ("Response", "")]
    assert seen(lambda: len(conversation.messages), turns, [PROCESSING, PROCESSING, PROCESSING]) == 1


def test_a_side_of_a_call_cuts_through_its_response():
    def body():
        second = conversation.calls[1]
        return texts(conversation(before=second)), texts(conversation(after=second))

    before, after = seen(body, TURNS, SNAPSHOTS)
    assert before == [("Message", "Please cancel A1.", None), ("Response", "", ["look_up_order"])]
    assert after == [("Response", "A1 is cancelled.", []), ("Message", "Thanks.", None),
                     ("Response", "You're welcome.", [])]


def test_a_response_none_of_whose_points_is_on_a_side_is_not_on_it():
    def body():
        first = conversation.calls[0]
        return texts(conversation(before=first)), conversation(before=first).calls

    assert seen(body, TURNS, SNAPSHOTS) == ([("Message", "Please cancel A1.", None)], [])


def test_a_happening_is_on_neither_of_its_own_sides():
    def body():
        message, response = conversation.messages[0], conversation.responses[0]
        call = conversation.calls[0]
        found = []
        for side in (conversation(before=message), conversation(after=message)):
            found += [one is message for one in side]
        for side in (conversation(before=response), conversation(after=response)):
            found += [one is response or one.text == response.text for one in side]
            found += [one in response.calls for one in side.calls]
        for side in (conversation(before=call), conversation(after=call)):
            found += [one is call for one in side.calls]
        return found

    found = seen(body, TURNS, SNAPSHOTS)
    assert found and not any(found)


def test_a_stretch_holds_what_lies_between_two_happenings():
    def body():
        return texts(conversation(after=conversation.calls[0], before=conversation.messages[1]))

    assert seen(body, TURNS, SNAPSHOTS) == [("Response", "A1 is cancelled.", ["cancel_order"])]


def test_two_happenings_one_after_the_other_hold_an_empty_stretch():
    def body():
        return texts(conversation(after=conversation.messages[0], before=conversation.calls[0]))

    assert seen(body, TURNS, SNAPSHOTS) == []


@pytest.mark.parametrize("body", [
    lambda: conversation(after=conversation.messages[1], before=conversation.calls[0]),
    lambda: conversation(after=conversation.messages[1], before=conversation.messages[1]),
    lambda: conversation(after=conversation.responses[0], before=conversation.calls[1]),
])
def test_a_stretch_whose_before_does_not_come_after_its_after_is_a_fault(body):
    found = outcome_of(Requirement("stretch", "It reads a stretch.", body), TURNS, SNAPSHOTS)
    assert ends(found) == "fault"
    assert found.error.startswith("ValueError") and "isn't a valid stretch" in found.error, found.error


def test_a_whole_response_on_a_side_is_the_response_itself_and_its_calls_are_the_calls():
    def body():
        side = conversation(after=conversation.messages[0])
        return (side.responses[0] is conversation.responses[0],
                all(one is other for one, other in zip(side.calls, conversation.calls, strict=True)))

    assert seen(body, TURNS, SNAPSHOTS) == (True, True)


def test_a_side_is_an_episode_with_the_same_parts_and_no_sides_of_its_own():
    def body():
        side = conversation(before=conversation.messages[1])
        return ([one.text for one in side.messages], [one.name for one in side.calls],
                callable(side))

    assert seen(body, TURNS, SNAPSHOTS) == (["Please cancel A1."],
                                            ["look_up_order", "cancel_order"], False)


@pytest.mark.parametrize("body", [lambda: conversation(), lambda: conversation(before="A1"),
                                  lambda: conversation(after=None)])
def test_a_side_of_anything_but_a_happening_is_a_fault(body):
    found = outcome_of(Requirement("sides", "It reads sides.", body), TURNS, SNAPSHOTS)
    assert ends(found) == "fault"
    assert found.error.startswith("TypeError")


# -- the calls -------------------------------------------------------------------


def test_a_call_has_its_name_arguments_result_error_and_whether_it_succeeded():
    def body():
        return [(call.name, call.arguments, call.result, call.error, call.succeeded)
                for call in conversation.calls]

    assert seen(body, TURNS, SNAPSHOTS) == [
        ("look_up_order", {"order_id": "A1"}, {"status": "processing"}, "", True),
        ("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"}, "", True)]


def test_a_call_that_fails_its_succeeded_when_keeps_its_result():
    turns = [responded("Sorry.", called("cancel_order", {"order_id": "A1"},
                                        {"outcome": "refused"}))]
    assert seen(lambda: [(one.result, one.error, one.succeeded) for one in conversation.calls],
                turns, [PROCESSING, PROCESSING, PROCESSING]) == [
        ({"outcome": "refused"}, "", False)]


def test_a_call_that_reported_an_error_has_no_result_and_did_not_succeed():
    turns = [responded("Sorry.", called("cancel_order", {"order_id": "A1"},
                                        {"outcome": "cancelled"}, error="timed out"))]
    assert seen(lambda: [(one.result, one.error, one.succeeded) for one in conversation.calls],
                turns, [PROCESSING, PROCESSING, PROCESSING]) == [(None, "timed out", False)]


def test_a_call_to_a_tool_the_package_does_not_declare_reads_as_the_agent_reported_it():
    """The package declares no refund_order: the call's arguments and result are what the
    agent reported, untyped, and it succeeded, having reported no error. One that reported
    an error keeps it."""
    turns = [responded("Done.", called("refund_order", {"order_id": "A1", "on": "2026-09-30"},
                                       {"refunded": True}),
                       called("refund_order", {"order_id": "A2"}, None, error="declined"))]
    assert seen(lambda: [(one.name, one.arguments, one.result, one.error, one.succeeded)
                         for one in conversation.calls],
                turns, [PROCESSING, PROCESSING, PROCESSING]) == [
        ("refund_order", {"order_id": "A1", "on": "2026-09-30"}, {"refunded": True}, "", True),
        ("refund_order", {"order_id": "A2"}, None, "declined", False)]


def test_succeeded_when_that_gives_anything_but_a_bool_is_a_fault():
    tools = {**TOOLS, "cancel_order": {**TOOLS["cancel_order"],
                                       "succeeded_when": lambda result: result["outcome"]}}
    found = outcome_of(Requirement("succeeds", "It reads.",
                                   lambda: check(conversation.calls[0].succeeded)),
                       [responded("Done.", called("cancel_order", {"order_id": "A1"},
                                                  {"outcome": "cancelled"}))],
                       [PROCESSING, CANCELLED, CANCELLED], tools=tools)
    assert ends(found) == "fault"
    assert "succeeded_when" in found.error


# -- the values ------------------------------------------------------------------


DATED = {"type": "object", "properties": {
    "day": {"type": "string", "format": "date"},
    "at": {"type": "string", "format": "time"},
    "moment": {"type": "string", "format": "date-time"},
    "length": {"type": "string", "format": "duration"},
    "count": {"type": "integer"},
    "amount": {"type": "number"},
    "maybe": {"type": ["string", "null"]},
    "tags": {"type": "array", "items": {"type": "string", "format": "date"}},
}}
DATED_STATE = {"day": "2026-09-30", "at": "10:30", "moment": "2026-09-30T10:30:00Z",
               "length": "P1DT1H30M", "count": 3.0, "amount": 42, "maybe": None,
               "tags": ["2026-10-01"]}


def test_records_are_real_python_values_typed_by_their_schema():
    found = seen(lambda: dict(records(at="start")), [], [DATED_STATE, DATED_STATE],
                 records=DATED)
    assert found == {"day": date(2026, 9, 30), "at": time(10, 30),
                     "moment": datetime(2026, 9, 30, 10, 30, tzinfo=UTC),
                     "length": timedelta(days=1, hours=1, minutes=30), "count": 3,
                     "amount": 42.0, "maybe": None, "tags": [date(2026, 10, 1)]}
    assert type(found["count"]) is int and type(found["amount"]) is float


@pytest.mark.parametrize("length, shown", [
    ("PT0.000001S", "PT0.000001S"),
    ("PT30.123456S", "PT30.123456S"),
    ("PT59.999999S", "PT59.999999S"),
    ("PT0.050S", "PT0.05S"),
    ("PT1H3S", "PT1H3S"),
    ("PT0S", "PT0S"),
])
def test_a_length_of_time_is_shown_to_the_judge_as_the_duration_it_is(length, shown):
    state = {**DATED_STATE, "length": length}
    the_judge = Judge(("The desk states the length.", (), no_breach()))
    found = outcome_of(Requirement("it", "The desk states the length.", judge),
                       [said("How long?")], [state, state], the_judge, records=DATED)
    assert ends(found) == "no breach", found
    assert f"length:  {shown}\n" in the_judge.pages[0]
    assert typed(shown, DATED["properties"]["length"]) == typed(
        length, DATED["properties"]["length"])


def test_the_records_are_real_dicts_and_lists():
    def body():
        state = records(at="start")
        return (isinstance(state, dict), isinstance(state["orders"], list),
                isinstance(state["orders"][0], dict))

    assert seen(body, [], [PROCESSING, PROCESSING]) == (True, True, True)


def test_a_calls_arguments_and_result_are_typed_by_its_tools_schemas():
    tools = {"book": {"arguments": {"type": "object", "properties": {
        "on": {"type": "string", "format": "date"}, "nights": {"type": "integer"}}},
        "result": {"type": "object", "properties": {"total": {"type": "number"}}}}}
    turns = [responded("Booked.", called("book", {"on": "2026-10-01", "nights": 2},
                                         {"total": 300}))]
    assert seen(lambda: (conversation.calls[0].arguments, conversation.calls[0].result), turns,
                [PROCESSING, PROCESSING, PROCESSING], tools=tools) == (
        {"on": date(2026, 10, 1), "nights": 2}, {"total": 300.0})


def test_a_calls_value_its_schema_does_not_allow_is_as_the_agent_sent_it():
    tools = {"book": {"arguments": {"type": "object", "properties": {
        "on": {"type": "string", "format": "date"}}}}}
    turns = [responded("Booked.", called("book", {"on": "next Tuesday"}))]
    assert seen(lambda: conversation.calls[0].arguments, turns,
                [PROCESSING, PROCESSING, PROCESSING], tools=tools) == {"on": "next Tuesday"}


def test_a_snapshot_its_schema_does_not_allow_is_a_fault_in_the_package():
    wrong = {**PROCESSING, "now": "yesterday"}
    found = outcome_of(Requirement("reads", "It reads.", lambda: records(at="start")), [],
                       [wrong, wrong])
    assert ends(found) == "fault"
    assert "the snapshot at the start doesn't fit RECORDS" in found.error


def test_a_later_snapshot_its_schema_does_not_allow_is_read_as_it_was_taken():
    """What the agent left is evidence: the field ``RECORDS`` does not allow
    is read as it was taken, and the rest as ``RECORDS`` types it."""
    wrong = {**PROCESSING, "now": "yesterday"}
    start, end = seen(lambda: (records(at="start")["now"], records(at="end")["now"]), [],
                      [PROCESSING, wrong])
    assert isinstance(start, datetime) and end == "yesterday"


# -- the snapshots ---------------------------------------------------------------


def moments(*nows: str) -> list[dict]:
    return [records_of({"A1": "processing"}, now=now) for now in nows]


T0, T1, T2 = "2026-09-30T10:00:00+00:00", "2026-09-30T10:01:00+00:00", "2026-09-30T10:02:00+00:00"


def test_records_at_the_start_and_the_end_are_those_snapshots():
    turns = [said("Hello."), responded("Hi.")]
    found = seen(lambda: (records(at="start")["now"], records(at="end")["now"],
                          records(after=conversation.responses[0])["now"]),
                 turns, moments(T0, T1, T2))
    assert [one.isoformat() for one in found] == [T0, T2, T1]


def test_of_the_snapshots_that_show_a_point_the_nearest_is_read_the_earlier_of_two():
    turns = [said("Hello."), responded("Hi."), said("Bye.")]
    found = seen(lambda: (records(before=conversation.responses[0])["now"],
                          records(before=conversation.messages[1])["now"],
                          records(after=conversation.messages[1])["now"]),
                 turns, moments(T0, T1, T2))
    assert [one.isoformat() for one in found] == [T0, T1, T2]


def test_a_read_only_call_between_a_snapshot_and_a_point_leaves_it_showing_the_point():
    found = seen(lambda: records(after=conversation.calls[0])["orders"][0]["status"],
                 TURNS, SNAPSHOTS)
    assert found == "processing"


def test_a_call_that_could_change_the_records_hides_the_points_it_stands_between():
    found = outcome_of(Requirement("reads", "It reads.",
                                   lambda: check(records(after=conversation.calls[0])["now"] is None)),
                       [responded("Done.",
                                  called("cancel_order", {"order_id": "A1"}, {"outcome": "x"}),
                                  called("cancel_order", {"order_id": "B2"}, {"outcome": "y"}))],
                       [PROCESSING, CANCELLED, CANCELLED])
    assert ends(found) == "can't tell"
    assert found.reason == ("no snapshot shows the records after call 1: call 2 (cancel_order) "
                            "could have changed them, and it ran before the first snapshot after "
                            "that point")


def test_an_episode_needs_a_snapshot_at_the_start_after_each_response_and_at_the_end():
    with pytest.raises(ValueError, match="snapshots"):
        outcome_of(Requirement("reads", "It reads.", lambda: None), TURNS, SNAPSHOTS[:3])


# -- changes ---------------------------------------------------------------------


def test_changes_lists_a_keyed_records_fields_records_added_and_removed_and_object_fields():
    before = records_of({"A1": "processing", "B2": "shipped"}, now=T0)
    after = records_of({"A1": "cancelled", "C3": "processing"}, now=T1,
                       email="new@example.com", notes={"A1": "on request"})

    def body():
        return [(one.path, one.before, one.after)
                for one in changes(records(at="start"), records(at="end"))]

    found = seen(body, [], [before, after])
    state = seen(lambda: (records(at="start"), records(at="end")), [], [before, after])
    old_b2 = state[0]["orders"][1]
    new_c3 = state[1]["orders"][1]
    assert found == [
        (["now"], [datetime.fromisoformat(T0)], [datetime.fromisoformat(T1)]),
        (["customer", "email"], ["old@example.com"], ["new@example.com"]),
        (["orders", "A1", "note"], [None], ["on request"]),
        (["orders", "A1", "status"], ["processing"], ["cancelled"]),
        (["orders", "B2"], [old_b2], []),
        (["orders", "C3"], [], [new_c3])]


def test_changes_compares_a_list_without_a_key_and_a_value_inside_a_field_whole():
    schema = {"type": "object", "properties": {
        "tags": {"type": "array", "items": {"type": "string"}},
        "plans": {"type": "array", "key": "id", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "terms": {"type": "object"}}}}}}
    before = {"tags": ["a", "b"], "plans": [{"id": "p", "terms": {"rate": 1, "days": 5}}]}
    after = {"tags": ["b", "a"], "plans": [{"id": "p", "terms": {"rate": 2, "days": 5}}]}
    found = seen(lambda: [(one.path, one.before, one.after)
                          for one in changes(records(at="start"), records(at="end"))],
                 [], [before, after], records=schema)
    assert found == [(["tags"], [["a", "b"]], [["b", "a"]]),
                     (["plans", "p", "terms"], [{"rate": 1, "days": 5}],
                      [{"rate": 2, "days": 5}])]


def test_changes_of_a_happening_is_what_it_changed():
    def body():
        cancel = conversation.calls[1]
        return (changes(cancel), changes(records(before=cancel), records(after=cancel)),
                changes(conversation.calls[0]))

    of_the_call, between, of_the_look_up = seen(body, TURNS, SNAPSHOTS)
    assert of_the_call == between == [Change(["orders", "A1", "status"], ["processing"],
                                             ["cancelled"])]
    assert of_the_look_up == []


def test_changes_takes_two_states_of_the_records():
    found = outcome_of(Requirement("changes", "It reads.", lambda: changes("a", "b")), [],
                       [PROCESSING, PROCESSING])
    assert ends(found) == "fault"


def test_records_takes_one_point():
    for body in (lambda: records(), lambda: records(at="middle"),
                 lambda: records(before=conversation.messages[0], at="end"),
                 lambda: records(before="A1")):
        found = outcome_of(Requirement("records", "It reads.", body), [said("Hi.")],
                           [PROCESSING, PROCESSING])
        assert ends(found) == "fault"
