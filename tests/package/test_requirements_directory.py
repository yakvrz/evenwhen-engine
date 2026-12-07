"""A package whose requirements are a directory, ``requirements/``: one
module for each section of the policy, and a module of helpers several use.
What the load reads of it, what it refuses, and what the dry run traces
across its files."""
from __future__ import annotations

import shutil
import textwrap
from pathlib import Path

import pytest

from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from four_files import ORDER_DESK, covering, declared

SHARED = '''\
    """What several sections use."""
    from evenwhen.authoring import conversation, records


    def cancellations():
        return [call for call in conversation.calls if call.name == "cancel_order"]


    def orders_the_call_cancels(call):
        return [order for order in records(before=call)["orders"]
                if order["order_id"] == call.arguments["order_id"]]
    '''

CANCELLING = '''\
    """Cancelling an order."""
    from evenwhen.authoring import check, judge, requirement
    from requirements.shared import cancellations, orders_the_call_cancels


    @requirement(statement="The desk cancels an order only while it is still processing.")
    def cancels_only_an_order_still_processing():
        for call in cancellations():
            check(any(order["status"] == "processing"
                      for order in orders_the_call_cancels(call)))


    @requirement(statement="Before the desk cancels an order, it asks the customer to confirm.")
    def cancels_only_once_the_customer_confirms():
        for _call in cancellations():
            judge()
    '''

TELLING = '''\
    """What the desk tells the customer."""
    from evenwhen.authoring import check, judge, records, requirement


    @requirement(statement="The desk tells a customer who asks to cancel an order whether it "
                           "was cancelled.")
    def tells_the_customer_whether_it_was_cancelled():
        judge()
    '''


def sectioned(tmp_path: Path, files: dict[str, str] | None = None,
              init: str | None = "") -> Path:
    """The order desk with its requirements in ``requirements/``: the
    sections ``cancelling`` and ``telling``, and ``shared``, which declares
    none; each of ``files`` written whole, dedented, by its path in the
    package, the scenario covering each requirement they declare. ``init``
    is ``requirements/__init__.py``, left out where None."""
    package = tmp_path / ORDER_DESK.name
    shutil.copytree(ORDER_DESK, package, ignore=shutil.ignore_patterns("__pycache__"))
    (package / "requirements.py").unlink()
    (package / "requirements").mkdir()
    if init is not None:
        (package / "requirements" / "__init__.py").write_text(init, encoding="utf-8")
    written = {"requirements/shared.py": SHARED, "requirements/cancelling.py": CANCELLING,
               "requirements/telling.py": TELLING, **(files or {})}
    for name, text in written.items():
        (package / name).write_text(textwrap.dedent(text), encoding="utf-8")
    (package / "scenarios.py").write_text(covering(*dict.fromkeys(
        name for _, text in sorted(written.items()) for name in declared(text))),
        encoding="utf-8")
    return package


def refused(package: Path) -> tuple[str, ...]:
    with pytest.raises(Refused) as caught:
        load(package)
    return caught.value.reasons


def test_a_package_loads_its_requirements_from_each_module_in_file_name_order(tmp_path):
    package = load(sectioned(tmp_path))
    assert [(one.section, one.name) for one in package.requirements] == [
        ("cancelling", "cancels_only_an_order_still_processing"),
        ("cancelling", "cancels_only_once_the_customer_confirms"),
        ("telling", "tells_the_customer_whether_it_was_cancelled")]
    assert package.warnings == ()
    assert {"requirements/__init__.py", "requirements/cancelling.py", "requirements/shared.py",
            "requirements/telling.py"} <= set(package.file_shas)
    assert [(one["name"], one["section"]) for one in package.snapshot()["requirements"]] == [
        (one.name, one.section) for one in package.requirements]


def test_modules_are_taken_by_file_name_not_by_when_they_were_written(tmp_path):
    package = load(sectioned(tmp_path, {"requirements/a_first.py": '''\
        from evenwhen.authoring import check, requirement


        @requirement(statement="The desk holds first.")
        def holds_first():
            check(True)
        '''}))
    assert [one.section for one in package.requirements] == [
        "a_first", "cancelling", "cancelling", "telling"]


def test_requirements_in_one_file_have_no_section(tmp_path):
    assert {one.section for one in load(ORDER_DESK).requirements} == {""}


def test_a_package_holding_both_forms_is_refused(tmp_path):
    package = sectioned(tmp_path)
    shutil.copy(ORDER_DESK / "requirements.py", package / "requirements.py")
    assert refused(package) == ("order_desk has both requirements.py and requirements/. Keep the "
                                "rules in one or the other",)


def test_a_requirements_directory_without_its_init_is_refused(tmp_path):
    [reason] = refused(sectioned(tmp_path, init=None))
    assert reason.startswith("requirements/ has no __init__.py")


def test_a_package_with_neither_form_is_refused(tmp_path):
    package = sectioned(tmp_path)
    shutil.rmtree(package / "requirements")
    assert refused(package) == ("order_desk has no requirements.py, and no requirements/",)


def test_one_name_declared_in_two_modules_is_refused_naming_both(tmp_path):
    reasons = refused(sectioned(tmp_path, {"requirements/telling.py": TELLING.replace(
        "def tells_the_customer_whether_it_was_cancelled",
        "def cancels_only_an_order_still_processing")}))
    assert reasons == ("requirements/cancelling.py and requirements/telling.py each declare a "
                       "rule named cancels_only_an_order_still_processing. A rule's name "
                       "identifies it in reports",)


def test_a_requirement_declared_in_the_init_is_refused(tmp_path):
    reasons = refused(sectioned(tmp_path, init=textwrap.dedent('''\
        from evenwhen.authoring import check, requirement


        @requirement(statement="The desk holds.")
        def holds():
            check(True)
        ''')))
    assert reasons == ("requirements/__init__.py declares the rule holds. Each rule is declared "
                       "in a module of requirements/, and the module's name is its section",)


def test_a_section_importing_anothers_requirement_does_not_take_it(tmp_path):
    package = load(sectioned(tmp_path, {"requirements/telling.py": TELLING.replace(
        "from evenwhen.authoring import check, judge, records, requirement",
        "from evenwhen.authoring import check, judge, records, requirement\n"
        "    from requirements.cancelling import cancels_only_an_order_still_processing  "
        "# noqa: F401")}))
    assert [(one.section, one.name) for one in package.requirements][0] == (
        "cancelling", "cancels_only_an_order_still_processing")
    assert len(package.requirements) == 3


def test_the_dry_run_traces_every_file_under_the_directory(tmp_path):
    package = load(sectioned(tmp_path, {"requirements/shared.py": SHARED + '''

    def refunds(call):
        return [order for order in orders_the_call_cancels(call)
                if order["total"] > 0]
    '''}))
    assert package.warnings == ("requirements/shared.py:14: nothing calls refunds on any "
                                "synthetic conversation, so 2 lines of refunds don't run. "
                                "Synthetic conversations take their values from TOOLS and RECORDS "
                                "alone: if only a real conversation calls it, end line 14 with "
                                "# evenwhen: unreached, or put the comment on a line of its own "
                                "just above it",)


def test_a_mark_in_a_section_is_counted_and_a_stale_one_named_by_its_file(tmp_path):
    marked = TELLING + '''

    @requirement(statement="The desk keeps every order's total.")
    def holds_every_total():
        for order in records(at="end")["orders"]:
            if order["total"] < 0:  # evenwhen: unreached
                check(False)
            total = order["total"]  # evenwhen: unreached
            check(total == total)
    '''
    package = load(sectioned(tmp_path, {"requirements/telling.py": marked}))
    assert package.warnings == (
        "requirements/telling.py:16: marked # evenwhen: unreached, but every line it marks ran on "
        "a synthetic conversation: remove the mark",)
    assert package.notes[0] == ("requirements/: 1 line marked # evenwhen: unreached didn't run on "
                                "any synthetic conversation, so the dry run doesn't cover it")


def test_a_field_no_schema_declares_in_a_section_is_warned_of_naming_its_file(tmp_path):
    with pytest.raises(Refused) as caught:
        load(sectioned(tmp_path, {"requirements/shared.py": SHARED.replace(
            'if order["order_id"] == call.arguments["order_id"]]',
            'if order["order_id"] == call.arguments["order_id"] and order["notes"]]')}))
    assert ("requirements/shared.py:11: 'notes' is read as a field of the records, but RECORDS "
            "declares no field with that name there") in caught.value.warnings


def test_a_fault_in_a_section_on_a_synthetic_episode_is_refused_naming_its_line(tmp_path):
    reasons = refused(sectioned(tmp_path, {"requirements/telling.py": TELLING.replace(
        "judge()", 'check(records(at="end")["orders"][0]["notes"])')}))
    assert reasons == ("the rule tells_the_customer_whether_it_was_cancelled fails on synthetic "
                       "conversation 1, at telling.py:8: KeyError: 'notes'",)


def test_a_misspelt_declaration_in_a_section_is_warned_of_naming_its_file(tmp_path):
    package = load(sectioned(tmp_path, {"requirements/shared.py": SHARED + '''

    MANNER = ["You answer briefly."]
    '''}))
    assert ("`MANNER` in requirements/shared.py isn't declared in requirements/shared.py. Did you "
            "mean `MANNERS`, which scenarios.py declares?") in package.warnings
