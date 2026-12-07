"""What the load notes about a rule before a run: a tool a statement names that the agent doesn't
declare, two rules with one statement, and a rule whose code has no condition beyond the agent having
said something or called a tool. Each is a note and fails nothing, and none of them fires on what a
package is allowed to say."""
from __future__ import annotations

import pytest

from evenwhen.package.loader import load
from evenwhen.package.synthetic import Synthesis
from evenwhen.package.wiring import validation
from four_files import ORDER_DESK, variant, with_requirements
from test_a_voice_package import _speaking

HEADER = '''
    from evenwhen.authoring import check, conversation, judge, records, reference, requirement
    from evenwhen.standards.occasions import said_anything


    def replied():
        return bool(conversation.responses)

'''


def _one_rule(tmp_path, body: str, statement: str = "The desk is polite."):
    """The order desk with the one rule ``body``, indented under its ``def``."""
    lines = "\n".join(f"        {line}" for line in body.splitlines())
    package = with_requirements(variant(tmp_path), HEADER + f'''
    @requirement(statement="{statement}")
    def the_rule():
{lines}
''')
    return load(package)


@pytest.mark.parametrize("body", [
    "judge()",
    "if conversation.responses:\n    judge()",
    "if conversation.messages:\n    judge()",
    "if said_anything():\n    judge()",
    "if replied():\n    judge()",
    "if said_anything() or conversation.calls:\n    judge()",
    "for _call in conversation.calls:\n    judge()",
    "if conversation.calls:\n    judge()",
], ids=["bare", "responses", "messages", "said", "a helper", "said or called", "any call",
        "any calls"])
def test_a_rule_that_only_asks_the_judge_has_no_condition_however_it_says_so(tmp_path, body):
    package = _one_rule(tmp_path, body)
    assert package.unconditional == {"the_rule"}
    assert any("1 rule has no condition in code" in one and "the_rule" in one
               and "catch-all" in one for one in package.notes)


@pytest.mark.parametrize("body", [
    'for call in conversation.calls:\n    if call.name == "cancel_order":\n        judge()',
    'if records(at="start")["orders"]:\n    judge()',
    'if not records(at="start")["orders"]:\n    judge()',
    "if len(conversation.responses) > 1:\n    judge()",
    'first = records(at="start")["orders"][:1]\nfor one in first:\n    judge()',
    "for call in conversation.calls:\n    check(call.succeeded)",
    "for call in conversation.calls:\n    check(call.succeeded)\njudge()",
], ids=["one tool", "a record", "no record", "a count", "first of a list", "code alone",
        "a check beside judge"])
def test_a_rule_with_a_condition_or_a_check_of_its_own_is_not_named(tmp_path, body):
    package = _one_rule(tmp_path, body)
    assert package.unconditional == frozenset()
    assert not any("no condition in code" in one for one in package.notes)


def test_code_that_fails_on_empty_records_is_a_condition_and_no_fault(tmp_path):
    package = _one_rule(tmp_path, 'held = records(at="start")["orders"][0]\nif held:\n    judge()')
    assert package.unconditional == frozenset()


def test_several_rules_are_named_in_one_note(tmp_path):
    package = load(with_requirements(variant(tmp_path), HEADER + '''
    @requirement(statement="The desk is polite.")
    def polite():
        judge()


    @requirement(statement="The desk is brief.")
    def brief():
        judge()
'''))
    [note] = [one for one in package.notes if "no condition in code" in one]
    assert note.startswith("2 rules have no condition in code") and "polite and brief" in note


def test_a_rule_of_a_standard_is_named_too(tmp_path):
    package = variant(tmp_path)
    (package / "terms.md").write_text("Orders ship in a day.\n", encoding="utf-8")
    loaded = load(with_requirements(package, HEADER + '''
    from evenwhen.authoring import standard

    TERMS = reference("the terms", "terms.md")

    standard("Statements", 3, parameters={"sources": (TERMS,)})
    standard("Actions", 3, parameters={"consequential_tools": ["cancel_order"],
                                       "scope": "cancelling orders"})


    @requirement(statement="The desk cancels an order only once.")
    def cancels_once():
        for call in conversation.calls:
            check(call.succeeded)
'''))
    assert {"states_only_what_it_was_given", "acts_only_within_its_scope"} <= loaded.unconditional
    assert "confirms_a_consequential_action" not in loaded.unconditional


def test_a_rule_on_a_call_counts_only_the_agent_saying_something(tmp_path):
    """A spoken package's conversations are timed, and so are its smallest ones."""
    package = load(_speaking(tmp_path, reply=False, requirements=HEADER + '''
    from evenwhen.standards.occasions import spoke


    @requirement(statement="The desk says who it is.")
    def says_who_it_is():
        if spoke():
            judge()


    @requirement(statement="The desk names the order.")
    def names_the_order():
        for call in conversation.calls:
            if call.name == "cancel_order":
                judge()
'''))
    assert package.unconditional == {"says_who_it_is"}


def test_lines_only_the_smallest_conversations_reach_are_still_warned_of(tmp_path):
    """The smallest conversations aren't what a rule is tested on, so they cover no line."""
    package = load(with_requirements(variant(tmp_path), HEADER + '''
    @requirement(statement="The desk is polite.")
    def the_rule():
        judge()
        if not records(at="start")["orders"]:
            judge()
'''))
    assert any("1 line of the_rule doesn't run" in one for one in package.warnings)


def test_the_smallest_conversations_say_something_or_call_one_tool_over_empty_lists():
    package = load(ORDER_DESK)
    said, *called = Synthesis(package.tools, package.records, package.succeeded_when_names).smallest()
    assert said.turns[1]["text"] and not said.turns[1]["calls"]
    assert [one.turns[1]["calls"][0]["name"] for one in called] == list(package.tools)
    assert not any(one.turns[1]["text"] for one in called)
    for one in (said, *called):
        assert len(one.turns) == 2 and one.snapshots[0]["orders"] == []


def _statements(tmp_path, *statements: str):
    rules = "".join(f'''
    @requirement(statement="{one}")
    def rule_{at}():
        for call in conversation.calls:
            check(call.succeeded)

''' for at, one in enumerate(statements))
    return load(with_requirements(variant(tmp_path), HEADER + rules))


def test_a_tool_a_statement_names_and_the_agent_does_not_declare_is_noted(tmp_path):
    package = _statements(tmp_path, "The desk calls refund_order before it says so.")
    assert any("the rule rule_0 names refund_order" in one and "TOOLS in agent.py" in one
               for one in package.notes)


@pytest.mark.parametrize("statement", [
    "The desk calls cancel_order only once.",
    "The desk reads order_id back to the customer.",
    "The desk is well-mannered and follow-up free.",
    "The desk calls the refund tool only once.",
], ids=["a declared tool", "a declared field", "hyphens", "ordinary words"])
def test_a_word_the_package_declares_or_no_tool_could_be_is_not_noted(tmp_path, statement):
    package = _statements(tmp_path, statement)
    assert not any("looks like a tool's name" in one for one in package.notes)


def test_a_name_in_a_document_the_rule_is_given_is_not_noted(tmp_path):
    package = variant(tmp_path)
    (package / "terms.md").write_text("A refund_window is thirty days.\n", encoding="utf-8")
    loaded = load(with_requirements(package, HEADER + '''
    TERMS = reference("the terms", "terms.md")


    @requirement(statement="The desk keeps to the refund_window in the terms.", given=(TERMS,))
    def the_rule():
        judge()
'''))
    assert not any("looks like a tool's name" in one for one in loaded.notes)


def test_two_rules_with_one_statement_are_noted_case_and_spacing_aside(tmp_path):
    package = _statements(tmp_path, "The desk is polite.", "the desk  is POLITE.",
                          "The desk is brief.")
    assert any("the rules rule_0 and rule_1 have the same statement" in one
               for one in package.notes)
    assert not any("rule_2" in one for one in package.notes)


def test_notes_flag_nothing_and_fail_nothing(tmp_path):
    package = variant(tmp_path)
    with_requirements(package, '''
    from evenwhen.authoring import judge, requirement


    @requirement(statement="The desk calls refund_order only once.")
    def one():
        judge()


    @requirement(statement="The desk calls refund_order only once.")
    def other():
        judge()
''')
    report, loaded = validation(str(package))
    assert loaded is not None and report["status"] == "passed"
    row = next(one for one in report["rows"] if one["name"] == "warnings")
    assert row["status"] == "passed" and row["detail"]["warnings"] == []
    assert len(row["detail"]["notes"]) == 4  # the tool, named once per rule, and the two others


def test_a_package_that_holds_none_of_these_is_noted_only_for_what_has_no_condition():
    package = load(ORDER_DESK)
    assert package.unconditional == {"tells_the_customer_whether_it_was_cancelled"}
    assert not any("looks like a tool's name" in one or "same statement" in one
                   for one in package.notes)


def test_a_rule_that_stops_at_cant_tell_is_reached_by_the_dry_run(tmp_path):
    def warned(body):
        package = with_requirements(variant(tmp_path / body[:4]), HEADER.replace(
            "judge, records", "judge, cant_tell, records") + f'''
    @requirement(statement="The desk is polite.")
    def the_rule():
        {body}
''')
        return any("the_rule reaches neither a check nor judge()" in one
                   for one in load(package).warnings)

    assert not warned('cant_tell("nothing to measure")')
    assert warned("pass")
