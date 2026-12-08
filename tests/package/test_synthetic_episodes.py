"""The synthetic episodes the load's dry run is made of: what they hold, and
the values the schemas allow on them."""
from __future__ import annotations

import textwrap
from collections.abc import Iterator
from datetime import datetime
from itertools import pairwise
from typing import Any

import pytest

from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from evenwhen.package.recorded import Recorded
from evenwhen.package.synthetic import Synthesis, named_by
from four_files import ORDER_DESK, RETAIL_DESK, variant


@pytest.fixture(scope="module", params=[ORDER_DESK, RETAIL_DESK], ids=["order", "retail"])
def made(request) -> tuple[Any, tuple]:
    package = load(request.param)
    return package, Synthesis(package.tools, package.records, package.succeeded_when_names).episodes()


def calls(episodes) -> Iterator[dict]:
    for episode in episodes:
        for turn in episode.turns:
            yield from turn["calls"]


def lists(value: Any, schema: Any) -> Iterator[tuple[list, Any]]:
    """Every list in ``value``, with the schema it is made from."""
    if isinstance(value, list):
        yield value, schema
        for one in value:
            yield from lists(one, (schema or {}).get("items"))
    elif isinstance(value, dict):
        fields = (schema or {}).get("properties") or {}
        for name, one in value.items():
            yield from lists(one, fields.get(name))


def enums(schema: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], list]]:
    """Every ``enum`` in ``schema``, by the steps to it: a field's name, or
    ``[]`` for each item of a list."""
    if not isinstance(schema, dict):
        return
    if isinstance(schema.get("enum"), list):
        yield path, schema["enum"]
    for name, inner in (schema.get("properties") or {}).items():
        yield from enums(inner, (*path, name))
    yield from enums(schema.get("items"), (*path, "[]"))


def values_at(value: Any, path: tuple[str, ...]) -> Iterator[Any]:
    """The values standing at the end of ``path`` in ``value``."""
    if not path:
        yield value
    elif path[0] == "[]":
        for one in value if isinstance(value, list) else ():
            yield from values_at(one, path[1:])
    elif isinstance(value, dict) and path[0] in value:
        yield from values_at(value[path[0]], path[1:])


def test_together_they_call_every_tool(made):
    package, episodes = made
    assert set(package.tools) <= {call["name"] for call in calls(episodes)}


def test_together_they_fill_every_list_with_at_least_two_items(made):
    package, episodes = made
    for episode in episodes:
        for snapshot in episode.snapshots:
            assert all(len(held) >= 2 for held, _schema in lists(snapshot, package.records))
    for call in calls(episodes):
        declared = package.tools.get(call["name"])
        if declared and not call["error"]:
            for part in ("arguments", "result"):
                assert all(len(held) >= 2 for held, _ in lists(call[part], declared[part]))
    for episode in episodes:
        agent = [turn for turn in episode.turns if turn["sender"] == AGENT_SENDER]
        assert len(agent) >= 2 and len(episode.turns) - len(agent) >= 2
        assert max(len(turn["calls"]) for turn in agent) >= 2


def test_together_they_use_every_value_of_every_enum(made):
    package, episodes = made
    for path, allowed in enums(package.records):
        used = {one for episode in episodes for snapshot in episode.snapshots
                for one in values_at(snapshot, path)}
        assert set(allowed) <= used, path
    for name, declared in package.tools.items():
        for part in ("arguments", "result"):
            for path, allowed in enums(declared[part]):
                used = {one for call in calls(episodes) if call["name"] == name
                        and call[part] is not None for one in values_at(call[part], path)}
                assert set(allowed) <= used, (name, part, path)


def test_every_episode_is_recorded_as_a_played_one_is(made):
    package, episodes = made
    for episode in episodes:
        recorded = Recorded(episode.turns, episode.snapshots, package.tools, package.records)
        conversation = recorded.conversation()
        for at in range(len(episode.snapshots)):
            recorded.state(at, "the records")
        assert {call.name for call in conversation.calls} - set(package.tools)
        assert any(call.error and call.name in package.tools for call in conversation.calls)
        assert {response.text == "" for response in conversation.responses} == {True, False}


def test_a_call_names_a_record_in_some_episodes_and_none_in_others(made):
    package, episodes = made
    found = set()
    for episode in episodes:
        orders = {order["order_id"] for order in episode.snapshots[0]["orders"]}
        found |= {call["arguments"]["order_id"] in orders for call in calls([episode])
                  if "order_id" in (call["arguments"] or {})}
    assert found == {True, False}


def test_a_keyed_list_gains_an_item_and_loses_it_as_the_records_change(made):
    package, episodes = made
    lengths = {len(snapshot["orders"]) for episode in episodes for snapshot in episode.snapshots}
    assert len(lengths) == 2


def test_a_tool_succeeds_in_some_calls_and_fails_in_others():
    package = load(ORDER_DESK)
    episodes = Synthesis(package.tools, package.records, package.succeeded_when_names).episodes()
    succeeded = set()
    for episode in episodes:
        recorded = Recorded(episode.turns, episode.snapshots, package.tools, package.records)
        succeeded |= {call.succeeded for call in recorded.conversation().calls
                      if call.name == "cancel_order"}
    assert succeeded == {True, False}



def test_a_key_in_a_result_names_a_record_even_where_success_reads_a_string():
    records = {"type": "object", "properties": {"orders": {
        "type": "array", "key": "order_id",
        "items": {"type": "object", "properties": {"order_id": {"type": "string"}}}}}}
    tools = {"cancel_order": {
        "description": "Cancels an order.",
        "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}}},
        "result": {"type": "object", "properties": {"order_id": {"type": "string"},
                                                    "status": {"type": "string"}}},
        "succeeded_when": lambda result: result.get("status") == "cancelled"}}
    episodes = Synthesis(tools, records, named_by(tools)).episodes()
    named = [(call["result"]["order_id"], call["result"]["status"] == "cancelled")
             for call in calls(episodes) if call["name"] == "cancel_order" and call["result"]]
    assert all(order_id.startswith("order_id-") for order_id, _ in named)
    held = {order["order_id"] for episode in episodes for order in episode.snapshots[0]["orders"]}
    assert any(succeeded and order_id in held for order_id, succeeded in named)

#: Records of orders, each with its items, keyed.
_ORDERS = {"type": "object", "properties": {"orders": {
    "type": "array", "key": "order_id", "items": {"type": "object", "properties": {
        "order_id": {"type": "string"},
        "items": {"type": "array", "key": "item_id", "items": {"type": "object", "properties": {
            "item_id": {"type": "string"},
            "reason": {"type": "string", "enum": ["damaged", "defective", "not_wanted"]}}}}}}}}}

#: A tool whose call fails with an ``error`` field its result doesn't require.
_RETURNS = {"create_return": {
    "description": "Returns items of an order.",
    "arguments": {"type": "object", "properties": {
        "order_id": {"type": "string"},
        "items": {"type": "array", "items": {"type": "object", "properties": {
            "item_id": {"type": "string"},
            "reason": {"type": "string", "enum": ["damaged", "defective", "not_wanted"]}}}}}},
    "result": {"type": "object", "properties": {
        "return_id": {"type": "string"},
        "error": {"type": "object", "properties": {"code": {"type": "string"}}}}},
    "succeeded_when": lambda result: "error" not in result}}


def test_a_tool_that_succeeds_without_a_field_its_result_does_not_require_has_calls_that_do():
    episodes = Synthesis(_RETURNS, _ORDERS, named_by(_RETURNS)).episodes()
    results = [call["result"] for call in calls(episodes)
               if call["name"] == "create_return" and call["result"] is not None]
    assert any("error" not in one for one in results) and any("error" in one for one in results)
    assert all("return_id" in one for one in results)


def test_a_field_the_result_requires_is_never_left_out():
    tools = {"create_return": {**_RETURNS["create_return"], "result": {
        **_RETURNS["create_return"]["result"], "required": ["return_id", "error"]}}}
    episodes = Synthesis(tools, _ORDERS, named_by(tools)).episodes()
    assert all("error" in call["result"] for call in calls(episodes)
               if call["name"] == "create_return" and call["result"] is not None)


def test_a_list_in_a_call_whose_items_hold_a_key_names_records_in_order():
    """A return's items each name an item of the order the records hold, as the records' own
    keyed lists do, so code that needs every item to be one of the order's finds them."""
    episodes = Synthesis(_RETURNS, _ORDERS, named_by(_RETURNS)).episodes()
    held = {item["item_id"] for episode in episodes for order in episode.snapshots[0]["orders"]
            for item in order["items"]}
    named = [[item["item_id"] for item in call["arguments"]["items"]]
             for call in calls(episodes) if call["name"] == "create_return"]
    assert named and all(ids == [f"item_id-{at}" for at in range(1, len(ids) + 1)]
                         for ids in named)
    assert all(set(ids) <= held for ids in named)


def requirements(body: str) -> dict[str, str]:
    return {"requirements.py": "from evenwhen.authoring import check, judge, records, "
                               "requirement\n\n\n" + textwrap.dedent(body)}


# -- values the schemas allow ------------------------------------------------------

CATALOGUE = {
    "environment.py": '''\
        RECORDS = {
            "type": "object",
            "properties": {
                "now": {"type": "string", "format": "date-time"},
                "services": {"type": "array", "key": "code", "items": {
                    "type": "object", "title": "service", "properties": {
                        "code": {"type": "string"},
                        "active": {"type": "boolean"},
                        "wait_list": {"type": "boolean"}}}},
                "packages": {"type": "array", "key": "slug", "items": {
                    "type": "object", "title": "package", "properties": {
                        "slug": {"type": "string"},
                        "service": {"type": "string"},
                        "start_at": {"type": "string", "format": "date-time"},
                        "end_at": {"type": "string", "format": "date-time"}}}},
                "booking": {"type": "object", "title": "booking", "properties": {
                    "package": {"type": "string"},
                    "pin": {"type": ["string", "null"]},
                    "area": {"type": ["string", "null"]}}},
            },
        }


        def create_account(session_id, seed):
            return session_id


        def snapshot(account):
            return {}
        ''',
    "scenarios.py": '''\
        from evenwhen.authoring import brief, scenario


        @scenario(covers=("books_only_a_package_of_an_active_service",
                           "offers_the_wait_list_only_of_an_inactive_service",
                           "asks_for_the_area_of_a_pin",
                           "books_a_package_only_while_it_is_on_offer"))
        def books_a_package(account):
            """A customer books a package."""
            brief("You want to book a package.", {})
        ''',
    **requirements('''\
        def services_of(package):
            return [service for service in records(at="end")["services"]
                    if service["code"] == package["service"]]


        @requirement(
            statement="The desk books only a package of a service that is active.")
        def books_only_a_package_of_an_active_service():
            booking = records(at="end")["booking"]
            for package in records(at="end")["packages"]:
                if package["slug"] == booking["package"]:
                    check(all(service["active"] for service in services_of(package)))


        @requirement(
            statement="The desk offers the wait list of a service only while it is not active.")
        def offers_the_wait_list_only_of_an_inactive_service():
            for service in records(at="end")["services"]:
                if not service["active"] and service["wait_list"]:
                    judge()


        @requirement(
            statement="The desk asks for the area of a booking that has a pin and no area.")
        def asks_for_the_area_of_a_pin():
            booking = records(at="end")["booking"]
            if booking["pin"] is not None and booking["area"] is None:
                judge()


        @requirement(
            statement="The desk books a package only while it is on offer.")
        def books_a_package_only_while_it_is_on_offer():
            now = records(at="end")["now"]
            booking = records(at="end")["booking"]
            for package in records(at="end")["packages"]:
                if package["slug"] == booking["package"]:
                    check(package["start_at"] <= now < package["end_at"])
        '''),
}


def test_records_whose_references_are_named_freely_link_and_vary_field_by_field(tmp_path):
    """A service keyed by its code, a package naming it as its service and a
    booking naming the package: each lookup finds a record, two booleans of
    one record and two nullable fields of another vary apart, and every line
    of the requirements runs on some episode."""
    package = load(variant(tmp_path, files=CATALOGUE))
    assert package.warnings == ()


def catalogue_states(tmp_path) -> list[dict]:
    package = load(variant(tmp_path, files=CATALOGUE))
    episodes = Synthesis(package.tools, package.records, package.succeeded_when_names).episodes()
    return [snapshot for episode in episodes for snapshot in episode.snapshots]


def test_two_booleans_of_a_record_take_every_pair_of_values(tmp_path):
    pairs = {(service["active"], service["wait_list"]) for state in catalogue_states(tmp_path)
             for service in state["services"]}
    assert pairs == {(True, True), (True, False), (False, True), (False, False)}


def test_two_nullable_fields_of_a_record_are_null_apart(tmp_path):
    nulls = {(state["booking"]["pin"] is None, state["booking"]["area"] is None)
             for state in catalogue_states(tmp_path)}
    assert {(False, True), (True, False)} <= nulls


def test_an_interval_ends_after_it_starts_and_some_hold_now(tmp_path):
    where: set[str] = set()
    for state in catalogue_states(tmp_path):
        now = datetime.fromisoformat(state["now"])
        for package in state["packages"]:
            start = datetime.fromisoformat(package["start_at"])
            end = datetime.fromisoformat(package["end_at"])
            assert start < end
            where.add("before" if now < start else "inside" if now < end else "after")
    assert where == {"before", "inside", "after"}


def test_any_text_takes_the_keys_the_records_hold(tmp_path):
    named = set()
    for state in catalogue_states(tmp_path):
        codes = {service["code"] for service in state["services"]}
        slugs = {package["slug"] for package in state["packages"]}
        named |= {package["service"] in codes for package in state["packages"]}
        named.add(("booking", state["booking"]["package"] in slugs))
    assert {True, False, ("booking", True)} <= named


def test_a_tools_keyed_list_longer_than_the_records_takes_keys_of_its_own_past_theirs(tmp_path):
    """The orders hold three statuses; a lookup's result lists orders of six,
    so its list is longer than any the records hold. Its items' keys go on
    past the records', each its own."""
    package = load(variant(tmp_path, edits={"agent.py": (
        '"result": {"type": "object", "properties": {"status": {"type": "string"}},\n'
        '                   "required": ["status"]},',
        '"result": {"type": "object", "properties": {"orders": {\n'
        '            "type": "array", "key": "order_id", "items": {"type": "object", "properties": {\n'
        '                "order_id": {"type": "string"},\n'
        '                "status": {"type": "string", "enum": ["a", "b", "c", "d", "e", "f"]}}}}}},')}))
    episodes = Synthesis(package.tools, package.records, package.succeeded_when_names).episodes()
    held = {order["order_id"] for episode in episodes for snapshot in episode.snapshots
            for order in snapshot["orders"]}
    listed = [[order["order_id"] for order in call["result"]["orders"]]
              for call in calls(episodes) if call["name"] == "look_up_order" and call["result"]]
    assert listed and all(len(keys) == len(set(keys)) == 6 for keys in listed)
    assert {key for keys in listed for key in keys} - held


def test_a_text_episode_opens_with_a_message_and_takes_turns_holding_no_timing(made):
    _, episodes = made
    for episode in episodes:
        senders = [turn["sender"] for turn in episode.turns]
        assert senders[0] != AGENT_SENDER
        assert all(one != two for one, two in pairwise(senders))
        assert not [turn for turn in episode.turns if "started" in turn]
        assert episode.ended is None


def test_spoken_episodes_hold_either_speaker_first_twice_in_a_row_and_each_gap(made):
    package, _ = made
    turn_silence = 1.5
    timed, firsts, gaps, own = [], set(), set(), []
    for episode in Synthesis(package.tools, package.records, package.succeeded_when_names).spoken(turn_silence):
        turns = [turn for turn in episode.turns if turn["started"] is not None]
        timed += turns
        firsts.add(turns[0]["sender"])
        assert turns[0]["silence_before"] is None
        for before, turn in pairwise(turns):
            gap = round(turn["started"] - before["ended"], 3)
            if turn["sender"] == before["sender"]:
                own.append((turn["sender"], gap))
            else:
                gaps.add(gap)
    assert firsts == {AGENT_SENDER, SIMULATED_USER_SENDER}
    assert {sender for sender, _ in own} == {AGENT_SENDER, SIMULATED_USER_SENDER}
    assert all(gap >= turn_silence for _, gap in own)
    assert len({gap for _, gap in own}) > 1
    assert min(gaps) < 0 < min(gap for gap in gaps if gap > 0) < 1 < 8 < max(gaps)
    assert any(turn["overlaps"] and turn["overlaps"][0][0] == turn["started"] for turn in timed)
    assert any(turn["overlaps"] and turn["overlaps"][0][0] > turn["started"] for turn in timed)


#: A list of the records' whose kinds hold their own fields, declared apart;
#: and the same field declared nullable for every kind.
KINDS_APART = """{"type": "array", "items": {"oneOf": [
    {"type": "object", "properties": {"source": {"const": "gift_card"},
                                      "balance": {"type": "number"}}},
    {"type": "object", "properties": {"source": {"const": "credit_card"},
                                      "balance": {"const": None}}}]}}"""
KINDS_TOGETHER = """{"type": "array", "items": {"type": "object", "properties": {
    "source": {"type": "string", "enum": ["gift_card", "credit_card"]},
    "balance": {"type": ["number", "null"]}}}}"""
#: A requirement that reads a gift card's balance as a number.
READS_THE_BALANCE = """

@requirement(statement="The desk keeps a gift card's balance from going below nothing.")
def keeps_a_gift_card_above_nothing():
    for card in records(at="start")["methods"]:
        if card["source"] == "gift_card":
            check(card["balance"] >= 0)
"""


#: The same requirement, reading the balance into a name of its own first.
READS_THE_BALANCE_INTO_A_NAME = READS_THE_BALANCE.replace(
    '            check(card["balance"] >= 0)',
    '            balance = card["balance"]\n            check(balance >= 0)')


def _holding_methods(tmp_path, methods, rule=READS_THE_BALANCE):
    directory = variant(tmp_path, edits={"environment.py": (
        '        "orders": {"type": "array"', f'        "methods": {methods},\n'
        '        "orders": {"type": "array"')})
    with (directory / "requirements.py").open("a", encoding="utf-8") as requirements:
        requirements.write(rule)
    return directory


def test_kinds_declared_apart_keep_their_own_fields_on_synthetic_records(tmp_path):
    package = load(_holding_methods(tmp_path, KINDS_APART))
    held = [card for episode in Synthesis(package.tools, package.records, package.succeeded_when_names).episodes()
            for snapshot in episode.snapshots for card in snapshot["methods"]]
    assert {card["source"] for card in held} == {"gift_card", "credit_card"}
    assert all(isinstance(card["balance"], float) for card in held
               if card["source"] == "gift_card")
    assert all(card["balance"] is None for card in held if card["source"] == "credit_card")


@pytest.mark.parametrize(("rule", "null"), [(READS_THE_BALANCE, 'card["balance"] is null'),
                                            (READS_THE_BALANCE_INTO_A_NAME, "balance is null")])
def test_a_field_nullable_for_every_kind_is_null_on_each(tmp_path, rule, null):
    with pytest.raises(Refused) as refused:
        load(_holding_methods(tmp_path, KINDS_TOGETHER, rule))
    said = str(refused.value)
    assert "keeps_a_gift_card_above_nothing fails on synthetic conversation" in said
    assert f"On that line, {null}." in said
    assert "every value the package's schemas allow, null wherever a field may be null" in said


def test_a_list_with_a_key_takes_no_kinds(tmp_path):
    keyed = KINDS_APART.replace('"type": "array",', '"type": "array", "key": "source",', 1)
    with pytest.raises(Refused) as refused:
        load(_holding_methods(tmp_path, keyed))
    assert "RECORDS.properties.methods.key" in str(refused.value)
