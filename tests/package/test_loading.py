"""A package of four files, loaded: what the load reads of each file, what it
refuses and what it warns of."""
from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

import pytest

from evenwhen.package.loaded import Refused, StepFailed, differences
from evenwhen.package.loader import load
from evenwhen.package.running import fault_of
from evenwhen.package.wiring import validation
from four_files import ORDER_DESK, covering, declared, variant

CANCELS_ONLY_WHILE_PROCESSING = '''\
    @requirement(
        statement="The desk cancels an order only while it is still processing.")
    def cancels_only_an_order_still_processing():
        for call in cancellations():
            check(any(order["status"] == "processing" for order in orders_the_call_cancels(call)))
'''


HELPERS = '''\
    from evenwhen.authoring import check, conversation, judge, records, requirement


    def cancellations():
        return [call for call in conversation.calls if call.name == "cancel_order"]


    def orders_the_call_cancels(call):
        return [order for order in records(before=call)["orders"]
                if order["order_id"] == call.arguments["order_id"]]
'''


def requirements(*bodies: str) -> dict[str, str]:
    """``requirements.py`` holding the order desk's helpers and ``bodies``,
    and ``scenarios.py`` whose scenario covers each requirement they
    declare."""
    text = "\n\n\n".join(textwrap.dedent(one).strip("\n") for one in (HELPERS, *bodies)) + "\n"
    return {"requirements.py": text, "scenarios.py": covering(*declared(text))}


def refused(package) -> tuple[str, ...]:
    with pytest.raises(Refused) as caught:
        load(package)
    return caught.value.reasons


def undeclared_names(package) -> list[str]:
    """What the load warns of the names the schemas do not declare, whether
    or not it refuses the package."""
    try:
        warnings = load(package).warnings
    except Refused as refusal:
        warnings = refusal.warnings
    return [one for one in warnings if "declares no" in one or "declares one" in one]


def with_a_helper(tmp_path, helper: str) -> Path:
    """The order desk whose first scenario places its order through
    ``a_shipped_order``, which ``helper`` defines, beside a helper no
    scenario calls."""
    held = (ORDER_DESK / "scenarios.py").read_text(encoding="utf-8")
    old = '    order = place_order(account, status="shipped")\n'
    assert held.count(old) == 1
    return variant(tmp_path, files={"scenarios.py": held.replace(
        old, "    order = a_shipped_order(account)\n") + textwrap.dedent(helper)
        + "\n\ndef unused(account):\n    return place_order(account, status=\"cancelled\")\n"})


# -- the order desk --------------------------------------------------------------


def test_the_order_desk_loads_and_its_dry_run_passes_with_no_warning():
    package = load(ORDER_DESK)
    assert package.warnings == ()
    assert [one.name for one in package.requirements] == [
        "cancels_only_an_order_still_processing", "cancels_only_once_the_customer_confirms",
        "tells_the_customer_whether_it_was_cancelled"]
    assert package.names == ("the desk", "the customer")
    assert set(package.tools) == {"look_up_order", "cancel_order"}
    assert package.records["properties"]["orders"]["key"] == "order_id"
    assert package.reply([], "session", None, "traceparent").text == "Noted."


def test_the_order_desks_snapshot_is_checked_against_its_records(tmp_path):
    environment = load(variant(tmp_path)).environment
    account = environment.create_account("session", 7)
    place_order = environment.create_account.__globals__["place_order"]
    place_order(account, status="shipped")
    assert [order["status"] for order in environment.snapshot(account, "session")["orders"]] == ["shipped"]


def test_a_snapshot_records_does_not_allow_is_a_failed_step(tmp_path):
    package = variant(tmp_path, edits={"environment.py": (
        'return {"now": datetime.now(timezone.utc).isoformat(), **_ACCOUNTS[account]}',
        'return {"now": "yesterday", **_ACCOUNTS[account]}')})
    environment = load(package).environment
    with pytest.raises(StepFailed, match="RECORDS.* doesn't allow"):
        environment.snapshot(environment.create_account("session", 7), "session")


def test_a_snapshot_whose_record_is_outside_its_enum_is_a_failed_step(tmp_path):
    environment = load(variant(tmp_path)).environment
    account = environment.create_account("session", 7)
    place_order = environment.create_account.__globals__["place_order"]
    place_order(account, status="lost")
    with pytest.raises(StepFailed, match="must be one of"):
        environment.snapshot(account, "session")


# -- what the load refuses ---------------------------------------------------------


def test_a_package_missing_a_file_is_refused_naming_it(tmp_path):
    package = variant(tmp_path)
    (package / "scenarios.py").unlink()
    assert refused(package) == ("order_desk has no scenarios.py",)


def test_a_bare_requirement_is_refused_naming_statement_and_its_line(tmp_path):
    [reason] = refused(variant(tmp_path, edits={"requirements.py": (
        '@requirement(statement="The desk cancels an order only while it is still processing.")',
        "@requirement")}))
    assert reason.startswith("requirements.py:17: TypeError: @requirement needs a statement: "
                              "@requirement(statement=\"...\")")


def test_a_requirement_without_a_docstring_loads(tmp_path):
    assert all(one.function.__doc__ is None for one in load(ORDER_DESK).host.code.requirements)


@pytest.mark.parametrize("title", ["customer", "Customer", "  CUSTOMER ", "desk"])
def test_a_title_whose_label_is_the_agents_or_counterparts_name_is_refused(tmp_path, title):
    reasons = refused(variant(tmp_path, edits={"environment.py": (
        '"title": "profile"', f'"title": {title!r}')}))
    assert any(f"RECORDS titles a value {title!r}" in one
               and "the name of the agent or the simulated user" in one for one in reasons), reasons


@pytest.mark.parametrize("title", ["customer", " Desk"])
def test_a_tools_result_titled_with_the_agents_or_counterparts_name_is_refused(tmp_path, title):
    reasons = refused(variant(tmp_path, edits={"agent.py": (
        '"result": {"type": "object", "properties": {"status": {"type": "string"}},',
        f'"result": {{"type": "object", "title": {title!r}, '
        '"properties": {"status": {"type": "string"}},')}))
    assert any(f"the result of the tool 'look_up_order' in TOOLS titles a value {title!r}" in one
               and "the name of the agent or the simulated user" in one for one in reasons), reasons


def test_a_title_that_only_contains_the_agents_or_counterparts_name_loads(tmp_path):
    load(variant(tmp_path, edits={"environment.py": (
        '"title": "profile"', '"title": "customer profile"')}))


@pytest.mark.parametrize("reached", [
    "judge()",
    "if not call.succeeded:\n" + " " * 20 + "judge()",
    "asked(call)",
])
def test_judge_reached_anywhere_loads_with_nothing_said_of_it(tmp_path, reached):
    """``judge()`` takes nothing and returns nothing: reached as a statement,
    under a condition or in a helper, the package loads and nothing is said
    of it."""
    package = load(variant(tmp_path, files=requirements(f'''\
        def asked(call):
            judge()


        @requirement(
            statement="Before the desk cancels an order, it asks the customer to confirm.")
        def asks_before_it_cancels():
            for call in cancellations():
                {reached}
        ''')))
    assert not any("asks_before_it_cancels" in one for one in package.warnings)


def test_a_fault_in_the_dry_run_is_refused_naming_the_requirement_the_episode_and_the_line(
        tmp_path):
    [reason] = refused(variant(tmp_path, edits={"requirements.py": (
        'order["status"] == "processing"', 'order["notes"] == "processing"')}))
    assert reason.startswith("the rule cancels_only_an_order_still_processing fails on synthetic "
                              "conversation ")
    assert ", at requirements.py:20: KeyError" in reason


def test_every_requirements_fault_is_refused_at_once(tmp_path):
    reasons = refused(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, '''

        @requirement(
            statement="The desk reads what each cancellation returned.")
        def reads_a_failed_calls_result():
            for call in cancellations():
                check(call.result["outcome"] != "")


        @requirement(
            statement="The desk cancels the order it names.")
        def indexes_an_empty_lookup():
            for call in cancellations():
                check(orders_the_call_cancels(call)[0]["status"] == "processing")


        @requirement(
            statement="The desk cancels an order by its number.")
        def adds_to_an_order_id():
            for call in cancellations():
                check(call.arguments["order_id"] + 1 > 0)
        ''')))
    assert [one.split(" fails ")[0] for one in reasons] == [
        "the rule reads_a_failed_calls_result", "the rule indexes_an_empty_lookup",
        "the rule adds_to_an_order_id"]
    assert "TypeError: 'NoneType' object is not subscriptable" in reasons[0]
    assert "IndexError" in reasons[1]
    assert "TypeError: can only concatenate str" in reasons[2]


def test_a_fault_in_a_tools_succeeded_when_is_refused_naming_the_tool(tmp_path):
    [reason] = refused(variant(tmp_path, edits={"agent.py": (
        'return result["outcome"] == "cancelled"', 'return result["outcomes"] == "cancelled"')}))
    assert reason.startswith("the succeeded_when of the tool cancel_order fails on synthetic "
                              "conversation 1, at agent.py:10: KeyError")


def test_a_succeeded_when_that_is_not_a_named_function_is_refused(tmp_path):
    [reason] = refused(variant(tmp_path, edits={"agent.py": (
        '"succeeded_when": cancel_order_succeeded,',
        '"succeeded_when": lambda result: result["outcome"] == "cancelled",')}))
    assert reason == ("the tool 'cancel_order' in TOOLS has a succeeded_when that is not a "
                      "named function of the result")


def test_a_tool_declaring_what_no_tool_does_is_refused(tmp_path):
    [reason] = refused(variant(tmp_path, edits={"agent.py": (
        '"succeeded_when": cancel_order_succeeded,',
        '"succeded_when": cancel_order_succeeded,')}))
    assert reason.startswith("the tool 'cancel_order' in TOOLS declares ['succeded_when']")


@pytest.mark.parametrize("edit, why", [
    (("def reply(messages, session_id, account, traceparent):", "def reply(messages):"),
     "agent.py has no reply(messages, session_id, account, traceparent)"),
    (('AGENT_NAME = "the desk"', 'AGENT_NAME = ""'), "agent.py sets AGENT_NAME to ''"),
    (('"read_only": True,', '"read_only": "yes",'),
     "the tool 'look_up_order' in TOOLS has a read_only that is not True or False"),
    (('SIMULATED_USER_NAME = "the customer"',
      'SIMULATED_USER_NAME = "the customer"\nAGENT_OPENS = "yes"'),
     "agent.py sets AGENT_OPENS to 'yes': it must be True if the agent speaks first"),
])
def test_an_agent_not_in_the_form_is_refused(tmp_path, edit, why):
    [reason] = refused(variant(tmp_path, edits={"agent.py": edit}))
    assert reason.startswith(why)


def test_the_agent_opens_where_agent_py_says_so_and_the_counterpart_otherwise(tmp_path):
    assert load(ORDER_DESK).agent_opens is False
    opening = variant(tmp_path, edits={"agent.py": (
        'SIMULATED_USER_NAME = "the customer"',
        'SIMULATED_USER_NAME = "the customer"\nAGENT_OPENS = True')})
    assert load(opening).agent_opens is True


@pytest.mark.parametrize("edit, why", [
    (("RECORDS = {", "RECORD = {"), "environment.py has no `RECORDS`"),
    (("def create_account(session_id, seed):", "def create_account(session_id):"),
     "environment.py has no create_account(session_id, seed)"),
    (('"key": "order_id"', '"key": "id"'), "RECORDS.properties.orders.key names ['id']"),
    (('"key": "order_id"', '"key": ["order_id", "status"]'),
     "RECORDS.properties.orders.key must be one field that the list's items are matched by, not "
     "['order_id', 'status']"),
    (('"enum": ["processing", "shipped", "cancelled"]', '"enum": "processing"'),
     "RECORDS.properties.orders.items.properties.status.enum must be a list of values, not "
     "'processing'"),
    (('"status": {"type": "string"', '"status": {"type": "text"'),
     "RECORDS.properties.orders.items.properties.status.type must be one of"),
])
def test_an_environment_not_in_the_form_is_refused(tmp_path, edit, why):
    [reason] = refused(variant(tmp_path, edits={"environment.py": edit}))
    assert reason.startswith(why)


def test_a_module_that_cannot_be_imported_is_refused_naming_its_line(tmp_path):
    [reason] = refused(variant(tmp_path, edits={"scenarios.py": (
        "from environment import place_order", "from environment import place_orders")}))
    assert reason.startswith("scenarios.py:2: ImportError: cannot import name 'place_orders'")


def test_a_fault_inside_the_standard_library_at_import_is_placed_at_the_packages_line(tmp_path):
    [reason] = refused(variant(tmp_path, edits={"agent.py": (
        'AGENT_NAME = "the desk"', 'import json\nAGENT_NAME = json.loads("{")')}))
    assert reason.startswith("agent.py:6: JSONDecodeError: Expecting property name"), reason


def test_a_fault_inside_the_standard_library_in_a_rule_is_placed_at_the_rules_line(tmp_path):
    [reason] = refused(variant(tmp_path, edits={"requirements.py": (
        'order["status"] == "processing"', '__import__("json").loads("{") == "processing"')}))
    assert reason.startswith("the rule cancels_only_an_order_still_processing fails on synthetic "
                              "conversation "), reason
    assert ", at requirements.py:20: JSONDecodeError" in reason


def test_a_fault_that_passed_through_no_line_of_the_package_says_so(tmp_path):
    try:
        json.loads("{")
    except ValueError as error:
        raised = error.with_traceback(error.__traceback__.tb_next)
    fault = fault_of("a_rule", raised)
    assert fault.where == ""
    assert fault.error.startswith("JSONDecodeError: Expecting property name")
    assert fault.error.endswith("(raised outside the package's code)")


def test_a_syntax_error_is_refused_at_its_own_file_and_line(tmp_path):
    [reason] = refused(variant(tmp_path, files={"requirements.py": "x = 1\ndef f(:\n  pass\n"}))
    assert reason == "requirements.py:2: SyntaxError: invalid syntax"


def test_every_declaration_not_in_its_form_is_refused_at_once(tmp_path):
    reasons = refused(variant(tmp_path, edits={
        "agent.py": ('"read_only": True,', '"read_only": "yes",'),
        "environment.py": ("def snapshot(account):", "def snapshot():"),
        "scenarios.py": ("@scenario(", "MANNERS = []\n\n\n@scenario(")}))
    assert [one.split(":")[0] for one in reasons] == [
        "the tool 'look_up_order' in TOOLS has a read_only that is not True or False",
        "scenarios.py sets MANNERS to []", "environment.py has no snapshot(account)"]


#: requirements.py importing a module of a subdirectory with no
#: ``__init__.py``.
IMPORTS_LIB = ("from evenwhen.authoring import",
               "from lib.util import PREFIX\nfrom evenwhen.authoring import")


def test_a_module_of_a_subdirectory_is_the_packages_own_and_read_afresh_by_each_load(tmp_path):
    directory = variant(tmp_path, edits={"requirements.py": IMPORTS_LIB})
    (directory / "lib").mkdir()
    (directory / "lib" / "util.py").write_text('PREFIX = "a"\n', encoding="utf-8")
    first = load(directory)
    assert "lib/util.py" in first.file_shas
    assert "lib" not in sys.modules and "lib.util" not in sys.modules
    (directory / "lib" / "util.py").write_text('PREFIX = "bbbb"\n', encoding="utf-8")
    second = load(directory)
    assert second.sha256() != first.sha256()
    assert second.host.code.requirements[0].function.__globals__["PREFIX"] == "bbbb"


def test_a_packages_own_module_imported_inside_a_function_is_refused_naming_the_line(tmp_path):
    directory = variant(tmp_path, edits={"agent.py": (
        'def reply(messages, session_id, account, traceparent):\n    return Reply(text="Noted.")',
        'def reply(messages, session_id, account, traceparent):\n    from helpers import TEXT\n'
        '    return Reply(text=TEXT)')})
    (directory / "helpers.py").write_text('TEXT = "Noted."\n', encoding="utf-8")
    [reason] = refused(directory)
    assert reason.startswith("agent.py:34: imports helpers, the package's own module, inside a "
                             "function")


@pytest.mark.parametrize("name", ["logging", "pytest"])
def test_a_subdirectory_named_as_a_module_outside_the_package_is_not_the_packages(tmp_path,
                                                                                  name):
    """``logging`` is the standard library's and ``pytest`` an installed
    module's: an import of either reaches that module, at the top of a file
    or inside a function."""
    directory = variant(tmp_path, edits={
        "agent.py": ("from evenwhen.authoring import",
                     f"import {name}\nfrom evenwhen.authoring import"),
        "requirements.py": ("def cancellations():\n",
                            f"def cancellations():\n    import {name}  # noqa: F401\n")})
    (directory / name).mkdir()
    (directory / name / "notes.py").write_text("", encoding="utf-8")
    package = load(directory)
    assert package.host.code.reply.__globals__[name] is sys.modules[name]
    assert f"{name}/notes.py" not in package.file_shas


def test_a_function_imports_a_packages_own_module_for_type_checking_alone(tmp_path):
    directory = variant(tmp_path, edits={"agent.py": (
        'def reply(messages, session_id, account, traceparent):\n    return Reply(text="Noted.")',
        'def reply(messages, session_id, account, traceparent):\n'
        '    import typing\n    if typing.TYPE_CHECKING:\n        from helpers import TEXT\n'
        '    return Reply(text="Noted.")')})
    (directory / "helpers.py").write_text('TEXT = "Noted."\n', encoding="utf-8")
    assert load(directory).reply([], "session", None, "traceparent").text == "Noted."


def test_a_packages_own_module_imported_at_the_top_of_a_file_is_read_and_fingerprinted(tmp_path):
    directory = variant(tmp_path, edits={"agent.py": (
        'def reply(messages, session_id, account, traceparent):\n    return Reply(text="Noted.")',
        'from helpers import TEXT\n\n\ndef reply(messages, session_id, account, traceparent):\n'
        '    import json\n    return Reply(text=json.dumps(TEXT))')})
    (directory / "helpers.py").write_text('TEXT = "Noted."\n', encoding="utf-8")
    package = load(directory)
    assert "helpers.py" in package.file_shas
    assert package.reply([], "session", None, "traceparent").text == '"Noted."'


SCENARIOS_IMPORT = "from environment import place_order"


def declaring(line: str) -> tuple[str, str]:
    """An edit to scenarios.py binding ``line`` after its imports."""
    return SCENARIOS_IMPORT, f"{SCENARIOS_IMPORT}\n\n{line}"


def test_the_manners_are_read_in_order_and_none_where_scenarios_py_declares_none(tmp_path):
    assert load(ORDER_DESK).manners == ()
    package = load(variant(tmp_path, edits={"scenarios.py": declaring(
        'MANNERS = ["You write tersely. ", "You answer one thing at a time."]')}))
    assert package.manners == ("You write tersely.", "You answer one thing at a time.")
    assert package.warnings == ()


@pytest.mark.parametrize("line, why", [
    ('MANNERS = "You write tersely."', ("scenarios.py sets MANNERS to 'You write tersely.': it "
                                        "must be left out, or be a list of one or more texts")),
    ("MANNERS = []", "scenarios.py sets MANNERS to []: it must be left out, or be a list of one "
                     "or more texts"),
    ('MANNERS = ("You write tersely.",)', "scenarios.py sets MANNERS to ('You write tersely.',)"),
    ("MANNERS = None", "scenarios.py sets MANNERS to None"),
    ('MANNERS = ["You write tersely.", "  "]', "MANNERS in scenarios.py has '  '. Each manner "
                                               "must be a text"),
    ('MANNERS = ["You write tersely.", 3]', "MANNERS in scenarios.py has 3. Each manner must be a "
                                            "text"),
])
def test_manners_not_in_the_form_are_refused(tmp_path, line, why):
    [reason] = refused(variant(tmp_path, edits={"scenarios.py": declaring(line)}))
    assert reason.startswith(why)


# -- what the load warns of --------------------------------------------------------


def misspelled(package) -> list[str]:
    """What the load warns of the names close to a declaration, whether or
    not it refuses the package."""
    try:
        warnings = load(package).warnings
    except Refused as refusal:
        warnings = refusal.warnings
    return [one for one in warnings if "isn't declared in" in one]


@pytest.mark.parametrize("file, edit, warned", [
    ("scenarios.py", declaring('MANNER = ["You write tersely."]'),
     ("`MANNER` in scenarios.py isn't declared in scenarios.py. Did you mean `MANNERS`, which "
      "scenarios.py declares?")),
    ("agent.py", ('SIMULATED_USER_NAME = "the customer"',
                  'SIMULATED_USER_NAME = "the customer"\nAGENT_OPEN = True'),
     ("`AGENT_OPEN` in agent.py isn't declared in agent.py. Did you mean `AGENT_OPENS`, which "
      "agent.py declares?")),
    ("scenarios.py", declaring('RECORDS = {"type": "object", "properties": {}}'),
     ("`RECORDS` in scenarios.py isn't declared in scenarios.py. Did you mean `RECORDS`, which "
      "environment.py declares?")),
    ("requirements.py", ("from evenwhen.authoring import",
                         "TOOL = None\nfrom evenwhen.authoring import"),
     ("`TOOL` in requirements.py isn't declared in requirements.py. Did you mean `TOOLS`, which "
      "agent.py declares?")),
])
def test_a_name_close_to_a_declaration_is_warned_of_with_the_declaration_and_its_file(
        tmp_path, file, edit, warned):
    assert misspelled(variant(tmp_path, edits={file: edit})) == [warned]


def test_a_misspelled_declaration_is_warned_of_beside_the_refusal_it_causes(tmp_path):
    with pytest.raises(Refused) as caught:
        load(variant(tmp_path, edits={"agent.py": ('AGENT_NAME = "the desk"',
                                                   'AGENT_NAM = "the desk"')}))
    assert caught.value.reasons[0].startswith("agent.py sets AGENT_NAME to None")
    assert caught.value.warnings == (
        ("`AGENT_NAM` in agent.py isn't declared in agent.py. Did you mean `AGENT_NAME`, which "
         "agent.py declares?"),)


def test_constants_close_to_no_declaration_and_imported_declarations_stay_silent(tmp_path):
    constants = "\n".join(['OPENING = "You are chatting with the desk."', "ACTS = ()",
                           "SET_OUT = ()", "TOTALS = [25.0]", 'LAST_NAMES = ["Okafor"]',
                           "from agent import TOOLS, AGENT_NAME"])
    assert misspelled(variant(tmp_path, edits={"scenarios.py": declaring(constants)})) == []


def test_a_requirement_that_reaches_neither_a_check_nor_judge_on_any_synthetic_episode_is_warned_of(
        tmp_path):
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, '''

        @requirement(
            statement="The desk refunds only an order it has cancelled.")
        def refunds_only_what_it_cancels():
            for call in conversation.calls:
                if call.name == "refund_order":
                    check(True)
        ''')))
    assert ('requirements.py:24: no synthetic conversation meets `call.name == "refund_order"`, '
            "so the rule refunds_only_what_it_cancels reaches neither a check nor judge() on any "
            f"synthetic conversation. {UNMET.format(mark=24)}") in package.warnings
    assert not any("cancels_only_an_order_still_processing" in one for one in package.warnings)


#: What a warning of a condition no synthetic conversation meets says it is to do.
UNMET = ("Synthetic conversations take their values from TOOLS and RECORDS alone: if only a real "
         "conversation can meet it, end line {mark} with # evenwhen: unreached, or put the comment "
         "on a line of its own just above it")

#: The warning of the condition of :data:`NEVER_BELOW_NOTHING`, which no synthetic order meets.
BELOW_NOTHING = ('requirements.py:24: no synthetic conversation meets `order["total"] < 0`, so the '
                 "rule refunds_no_order_below_nothing reaches neither a check nor judge() on any "
                 f"synthetic conversation. {UNMET.format(mark=24)}")

NEVER_BELOW_NOTHING = '''\
    @requirement(
        statement="The desk refunds no order whose total is below nothing.")
    def refunds_no_order_below_nothing():
        for order in records(at="end")["orders"]:
            if order["total"] < 0:
                note = order["note"]
                check(note is not None)
'''


def test_a_condition_no_synthetic_episode_meets_is_warned_of_once_with_the_rule_it_keeps_out(
        tmp_path):
    """A synthetic total is never below nothing, so the lines under that
    condition run on no episode, and the one warning names the condition, the rule and the
    line to mark."""
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING,
                                                         NEVER_BELOW_NOTHING)))
    assert package.warnings == (BELOW_NOTHING,)
    assert package.untested == ("refunds_no_order_below_nothing",)
    assert [(one.first, one.last) for one in package.unreached] == [(25, 26)]


def test_one_condition_on_many_lines_is_one_warning(tmp_path):
    """Two rules over a helper that returns nothing on any synthetic conversation, and a helper
    only they call: one warning, naming both rules and the helper."""
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, '''

        def refunds():
            return [call for call in conversation.calls if call.name == "refund_order"]

        def amount(call):
            return call.arguments["amount"]

        @requirement(statement="The desk refunds only what it charged.")
        def refunds_only_what_it_charged():
            for call in refunds():
                check(amount(call) > 0)

        @requirement(statement="The desk refunds nothing it was not asked to.")
        def refunds_only_when_asked():
            for call in refunds():
                judge()
        ''')))
    [warned] = [one for one in package.warnings if "any synthetic conversation" in one]
    assert warned == (
        "requirements.py, lines 28 and 33: `refunds()` is empty on every synthetic conversation, "
        "so the rules refunds_only_what_it_charged and refunds_only_when_asked reach neither a "
        "check nor judge() on any synthetic conversation and 1 line of amount doesn't run. "
        "Synthetic conversations take their values from TOOLS and RECORDS alone: if only a real "
        "conversation can meet it, end lines 28 and 33 with # evenwhen: unreached, or put the "
        "comment on a line of its own just above each")


def test_a_mark_on_a_block_acknowledges_every_line_of_it_and_is_counted(tmp_path):
    marked = NEVER_BELOW_NOTHING.replace('if order["total"] < 0:',
                                         'if order["total"] < 0:  # evenwhen: unreached')
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, marked)))
    assert package.warnings == ()
    assert package.notes == (("requirements.py: 2 lines marked # evenwhen: unreached didn't run on "
                              "any synthetic conversation, so the dry run doesn't cover them, and "
                              "the rule refunds_no_order_below_nothing, whose unrun lines are all "
                              "marked, reaches neither a check nor judge() on any: a run's "
                              "conversations test it"),)


def test_a_mark_on_a_line_acknowledges_that_line_alone(tmp_path):
    marked = NEVER_BELOW_NOTHING.replace('note = order["note"]',
                                         'note = order["note"]  # evenwhen: unreached')
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, marked)))
    assert package.warnings == (BELOW_NOTHING,)
    assert [(one.first, one.last) for one in package.unreached] == [(26, 26)]
    assert package.notes == (("requirements.py: 1 line marked # evenwhen: unreached didn't run on "
                              "any synthetic conversation, so the dry run doesn't cover it"),)


def test_a_mark_on_a_line_of_its_own_acknowledges_the_statement_after_it(tmp_path):
    """The comment written on its own line above the condition the warning names covers that
    statement as the comment at the end of its line does, and is no stale mark."""
    marked = NEVER_BELOW_NOTHING.replace(
        '            if order["total"] < 0:',
        '            # evenwhen: unreached\n            if order["total"] < 0:')
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, marked)))
    assert package.warnings == ()
    assert package.notes[0].startswith("requirements.py: 2 lines marked # evenwhen: unreached")


def test_a_mark_on_a_line_of_its_own_above_one_line_of_a_block_acknowledges_that_line(tmp_path):
    marked = NEVER_BELOW_NOTHING.replace(
        '                note = order["note"]',
        '                # evenwhen: unreached\n                note = order["note"]')
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, marked)))
    assert package.warnings == (BELOW_NOTHING,)
    assert [(one.first, one.last) for one in package.unreached] == [(27, 27)]


def test_a_mark_that_covers_no_code_is_warned_of_as_marking_nothing(tmp_path):
    """A mark after the last line of code covers no line, which the warning says, never that
    the lines it marks ran."""
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING,
                                                         NEVER_BELOW_NOTHING
                                                         + "\n    # evenwhen: unreached\n")))
    assert package.warnings == (
        BELOW_NOTHING,
        "requirements.py:28: # evenwhen: unreached here marks no line inside a function: put it "
        "at the end of the line to mark, or on a line of its own just above it")


def test_a_mark_whose_every_line_ran_is_warned_of(tmp_path):
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, '''

        @requirement(
            statement="The desk keeps every order's total.")
        def holds_every_total():
            for order in records(at="end")["orders"]:
                total = order["total"]  # evenwhen: unreached
                check(total == total)
        ''')))
    assert package.warnings == (
        ("requirements.py:24: marked # evenwhen: unreached, but every line it marks ran on a "
         "synthetic conversation: remove the mark"),)
    assert package.notes == ()


def test_the_lines_of_a_class_body_run_as_the_module_is_imported(tmp_path):
    """A class's body runs as requirements.py is imported, before the dry
    run; a method of it that no requirement calls is unreached."""
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, '''

        class Limits:
            LOW = 1
            HIGH = tuple(level for level in (2, 3))

            def total(self):
                return self.LOW + sum(self.HIGH)
        ''')))
    assert package.warnings == (("requirements.py:24: nothing calls total on any synthetic "
                                 "conversation, so 1 line of total doesn't run. Synthetic "
                                 "conversations take their values from TOOLS and RECORDS alone: "
                                 "if only a real conversation calls it, end line 24 with "
                                 "# evenwhen: unreached, or put the comment on a line of its own "
                                 "just above it"),)


def test_a_helper_no_requirement_calls_is_warned_of_as_unreached(tmp_path):
    package = load(variant(tmp_path, files=requirements(CANCELS_ONLY_WHILE_PROCESSING, '''

        def refunds(call):
            return [order for order in orders_the_call_cancels(call)
                    if order["total"] > 0]
        ''')))
    assert package.warnings == (("requirements.py:20: nothing calls refunds on any synthetic "
                                 "conversation, so 2 lines of refunds don't run. Synthetic "
                                 "conversations take their values from TOOLS and RECORDS alone: "
                                 "if only a real conversation calls it, end line 20 with "
                                 "# evenwhen: unreached, or put the comment on a line of its own "
                                 "just above it"),)


def test_a_misspelt_field_in_code_no_episode_runs_is_warned_of_by_its_name(tmp_path):
    package = load(variant(tmp_path, files=requirements(
        CANCELS_ONLY_WHILE_PROCESSING,
        NEVER_BELOW_NOTHING.replace('order["note"]', 'order["notte"]'))))
    assert ("requirements.py:25: 'notte' is read as a field of the records, but RECORDS declares "
             "no field with that name there") in package.warnings


@pytest.mark.parametrize("line, warned", [
    ('check(order["notes"] != "")',
     ("'notes' is read as a field of the records, but RECORDS declares no field with that name "
      "there")),
    ('check(records(at="end")["customer"]["mail"] != "")',
     "'mail' is read as a field of the records, but RECORDS declares no field with that name there"),
    ('check(call.arguments["order"] != "")',
     "'order' is read as an argument of a call, but no tool in TOOLS declares one with that name"),
    ('check(call.result["state"] != "")',
     ("'state' is read as a field of a result of a call, but no tool in TOOLS declares one with "
      "that name")),
    ('check(call.name != "refund_order")',
     "'refund_order' is compared with a call's name, but TOOLS declares no tool with that name"),
    ('check(call.name not in ("refund_order", "cancel_order"))',
     "'refund_order' is compared with a call's name, but TOOLS declares no tool with that name"),
])
def test_a_text_used_as_a_name_the_schemas_do_not_declare_is_warned_of(tmp_path, line, warned):
    package = (variant(tmp_path, files=requirements(f'''\
        @requirement(
            statement="The desk reads what it names.")
        def reads_what_it_names():
            for call in conversation.calls:
                for order in records(before=call)["orders"]:
                    {line}
        ''')))
    assert undeclared_names(package) == [f"requirements.py:18: {warned}"]


@pytest.mark.parametrize("line", [
    'check(order["status"] != "refunded")',
    'check("notes" not in order)',
    'check(call.name == order["order_id"])',
    'check(order.get("notes") is None)',
])
def test_a_text_that_is_no_name_the_schemas_declare_stays_silent(tmp_path, line):
    assert not undeclared_names(variant(tmp_path, files=requirements(f'''\
        @requirement(
            statement="The desk reads what it names.")
        def reads_what_it_names():
            for call in conversation.calls:
                for order in records(before=call)["orders"]:
                    {line}
        ''')))


def test_a_scenarios_recorded_source_holds_what_it_reaches_in_its_file(tmp_path):
    """A run records each scenario as it is played from its file: its
    function, then the helpers, constants and imports it reaches, through
    the helpers it calls, and nothing it does not reach."""
    package = with_a_helper(tmp_path, '''

        SHIPPED = "shipped"


        def a_shipped_order(account):
            return place_order(account, status=SHIPPED)
        ''')
    [first, *_] = load(package).snapshot()["scenarios"]
    source = first["source"]
    assert source.startswith("@scenario(covers=(") and (
        "\ndef asks_to_cancel_a_shipped_order(account):" in source)
    for reached in ("from evenwhen.authoring import brief, scenario\n",
                    "from environment import place_order\n", 'SHIPPED = "shipped"\n',
                    "def a_shipped_order(account):\n"):
        assert reached in source
    assert "def unused" not in source
    assert "asks_to_cancel_an_order_still_processing" not in source


@pytest.mark.parametrize("naming", [
    "from evenwhen.authoring import TOOL_DESCRIPTIONS, judge, requirement\n",
    "import evenwhen.authoring\nfrom evenwhen.authoring import judge, requirement\n\n"
    "TOOL_DESCRIPTIONS = evenwhen.authoring.TOOL_DESCRIPTIONS\n",
], ids=["imported", "read from the module"])
def test_a_package_naming_tool_descriptions_is_refused_saying_every_page_holds_them(
        tmp_path, naming):
    [reason] = refused(variant(tmp_path, files={"requirements.py": f"""\
{naming}

@requirement(statement="The desk says why.", given=(TOOL_DESCRIPTIONS,))
def says_why():
    judge()
"""}))
    assert "TOOL_DESCRIPTIONS" in reason
    assert "every prompt already includes the tools' descriptions" in reason
    assert "given=(...)" in reason
    assert "Traceback" not in reason


def test_a_module_of_a_requirements_directory_naming_it_is_refused_too(tmp_path):
    package = variant(tmp_path)
    (package / "requirements.py").unlink()
    (package / "requirements").mkdir()
    (package / "requirements" / "__init__.py").write_text("")
    (package / "requirements" / "says.py").write_text(
        "from evenwhen.authoring import TOOL_DESCRIPTIONS\n", encoding="utf-8")
    [reason] = refused(package)
    assert "every prompt already includes the tools' descriptions" in reason


def test_the_authoring_module_says_it_has_no_other_word_as_any_module_does():
    import evenwhen.authoring as words

    with pytest.raises(AttributeError):
        _ = words.NO_SUCH_WORD
    assert "TOOL_DESCRIPTIONS" not in words.__all__
    with pytest.raises(ImportError, match="every prompt already includes"):
        _ = words.TOOL_DESCRIPTIONS


def test_a_scenario_imported_into_scenarios_py_is_refused_naming_where_it_is_declared(tmp_path):
    directory = variant(tmp_path, edits={"scenarios.py": (
        "from environment import place_order\n",
        "from environment import place_order\nfrom more_scenarios import never_briefs\n")})
    (directory / "more_scenarios.py").write_text(textwrap.dedent("""\
        from evenwhen.authoring import scenario


        @scenario(covers=("cancels_only_an_order_still_processing",))
        def never_briefs(account):
            \"\"\"A scenario whose body never hands the simulated user its brief.\"\"\"
        """), encoding="utf-8")
    with pytest.raises(Refused) as refused:
        load(directory)
    assert refused.value.reasons == (
        "more_scenarios.py:4: the scenario never_briefs is imported into scenarios.py. Declare it "
        "in scenarios.py, the only file whose source the load checks",)


#: At the end of agent.py: each tool's declaration updated from a file outside
#: the package.
READS_TOOLS_FROM_OUTSIDE = """
import json
from pathlib import Path

for name, declared in json.loads(
        (Path(__file__).resolve().parents[1] / "tools.json").read_text()).items():
    TOOLS[name].update(declared)
"""


def _declaring_from_outside(tmp_path, declared):
    (tmp_path / "tools.json").write_text(json.dumps(declared), encoding="utf-8")
    directory = tmp_path / ORDER_DESK.name
    if not directory.exists():
        directory = variant(tmp_path)
        with (directory / "agent.py").open("a", encoding="utf-8") as agent:
            agent.write(READS_TOOLS_FROM_OUTSIDE)
    return load(directory)


@pytest.mark.parametrize("changed", [
    {"description": "Cancels any order at all."},
    {"arguments": {"type": "object", "required": ["order_id"], "properties": {
        "order_id": {"type": "string", "description": "An order number or an order's email."}}}},
], ids=["its description", "what a value it takes means"])
def test_a_tool_declared_from_outside_the_package_moves_the_fingerprint(tmp_path, changed):
    before = _declaring_from_outside(tmp_path, {"cancel_order": {}})
    after = _declaring_from_outside(tmp_path, {"cancel_order": changed})
    assert after.file_shas == before.file_shas
    assert after.sha256() != before.sha256()
    assert differences(after.identity(), before.identity()) == ["the tool cancel_order"]
    assert differences(after.snapshot(), before.snapshot()) == ["the tool cancel_order"]


def test_the_fingerprint_holds_still_where_nothing_declared_changes(tmp_path):
    before = _declaring_from_outside(tmp_path, {"cancel_order": {}})
    assert _declaring_from_outside(tmp_path, {"cancel_order": {}}).sha256() == before.sha256()


def test_validate_json_names_the_rule_that_reaches_neither_a_check_nor_judge(tmp_path):
    report, _ = validation(str(variant(tmp_path, files=requirements(
        CANCELS_ONLY_WHILE_PROCESSING, '''

        @requirement(
            statement="The desk refunds only an order it has cancelled.")
        def refunds_only_what_it_cancels():
            for call in conversation.calls:
                if call.name == "refund_order":
                    check(True)
        '''))))
    [row] = [one for one in report["rows"] if one["name"] == "warnings"]
    assert {"rule": "refunds_only_what_it_cancels",
            "message": 'requirements.py:24: no synthetic conversation meets `call.name == '
                       '"refund_order"`, so the rule refunds_only_what_it_cancels reaches neither '
                       "a check nor judge() on any synthetic conversation. "
                       f"{UNMET.format(mark=24)}"} in row["detail"]["warnings"]


@pytest.mark.parametrize("removal", ["delete_account = 1\n",
                                     "def delete_account(account, session_id):\n    pass\n"])
def test_a_delete_account_not_of_the_account_alone_is_refused(tmp_path, removal):
    environment = (ORDER_DESK / "environment.py").read_text(encoding="utf-8") + "\n\n" + removal
    with pytest.raises(Refused) as refused:
        load(variant(tmp_path, files={"environment.py": environment}))
    assert ("environment.py's delete_account must be a function, delete_account(account)"
            in refused.value.reasons)


def test_a_package_without_delete_account_leaves_its_accounts(tmp_path):
    assert load(ORDER_DESK).environment.removed_by is None
    environment = ((ORDER_DESK / "environment.py").read_text(encoding="utf-8")
                   + "\n\ndef delete_account(account):\n    _ACCOUNTS.pop(account)\n")
    assert load(variant(tmp_path, files={"environment.py": environment})).environment.removed_by \
        == "delete_account"


def test_several_scenario_names_that_reached_the_command_as_one_argument_are_said_to_have():
    package = load(ORDER_DESK)
    joined = f"{package.scenarios[0].name} not_a_scenario"
    with pytest.raises(ValueError) as refused:
        package.select_scenarios([joined])
    said = str(refused.value)
    assert said.startswith(f"no scenario is named {joined!r}: that is 2 names that reached the "
                           "command as one argument, of which 1 is a scenario name.")
    assert "Give each name as an argument of its own" in said
    with pytest.raises(ValueError, match=r"no scenario is named \['nowhere'\]$"):
        package.select_scenarios(["nowhere"])
