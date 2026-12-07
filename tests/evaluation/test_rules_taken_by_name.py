"""A rule a package takes from a standard by name: the package loads it as data with none of its
code, and a judging pass runs the standard's code for it with the values the package sets. The
order desk's scripted run, taking Actions 4's ``confirms_a_consequential_action`` by name, decides
each conversation as the same rule copied into the package does, and a package's load in a child
process asks the library of the process that started it."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import order_desk_scripted as desk
from evenwhen.evaluation.library_in_process import InProcessLibrary
from evenwhen.jobs.play import play
from evenwhen.package.copy_rule import copy_rules
from evenwhen.package.library import TakenDryRun, used
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import CHILD_PROCESS, PackageLoading, load
from evenwhen.package.running import Fault
from library_runs import _request
from order_desk import Judge, no_breach
from test_library_jobs import ScriptedClients

RULE = "confirms_a_consequential_action"
TAKES = ('standard("Actions", 4, rules=("confirms_a_consequential_action",), '
         'parameters={"consequential_tools": ("cancel_order",)})')
#: Words of the rule's statement, which its prompts end with.
SETS_OUT = "sets the action out in terms the customer can check"


def _judge() -> Judge:
    """The order desk's judge, answering the rule taken by name on every conversation."""
    return Judge(*desk.judge().script,
                 *((SETS_OUT, (first,), no_breach("The desk asked and the customer said yes."))
                   for first in desk.FIRST))


def _package(root: Path) -> Path:
    """The scripted order desk under ``root``, each order placed at one fixed time."""
    written = desk.package(root)
    environment = written / "environment.py"
    environment.write_text(environment.read_text().replace(
        "datetime.now(timezone.utc).isoformat()", '"2026-01-05T09:00:00+00:00"'))
    return written


def _taking(root: Path) -> Path:
    """The scripted order desk under ``root``, taking the rule by name."""
    package = _package(root)
    requirements = package / "requirements.py"
    requirements.write_text(requirements.read_text().replace(
        "from evenwhen.authoring import check, conversation, judge, records, requirement\n",
        "from evenwhen.authoring import check, conversation, judge, records, requirement, "
        f"standard\n\n{TAKES}\n"), encoding="utf-8")
    return package


def _copying(root: Path) -> Path:
    """The scripted order desk under ``root``, the rule copied into it as one of its own."""
    package = _package(root)
    copy_rules(package, "Actions", 4, [RULE], ["consequential_tools=cancel_order"])
    return package


def _played(root: Path, package: Path) -> dict:
    out = desk.runs_of(root) / "run"
    played = play(_request(package, out, ScriptedClients(desk.Customer(), _judge())))
    assert not played.failed
    return json.loads((out / "report.json").read_text(encoding="utf-8"))


def _rows(report: dict) -> list[dict]:
    """Each conversation's row of the rule, in the order played."""
    return [next(row for row in one["requirements"] if row["requirement"] == RULE)
            for one in report["conversations"]]


def test_a_package_loads_a_rule_taken_by_name_with_none_of_its_code(tmp_path):
    package = load(_taking(tmp_path))
    [taken] = [one for one in package.requirements if one.name == RULE]
    assert (taken.taken.standard, taken.taken.version) == ("Actions", 4)
    assert taken.taken.values == {"consequential_tools": {"evenwhen:tuple": ["cancel_order"]}}
    assert taken.section == "Actions, version 4"
    assert RULE not in {one.name for one in package.host.code.requirements}


def test_a_rule_taken_by_name_decides_as_the_same_rule_copied_into_the_package(tmp_path):
    taken = _played(tmp_path / "taken", _taking(tmp_path / "taken"))
    copied = _played(tmp_path / "copied", _copying(tmp_path / "copied"))
    outcomes = [row["outcome"] for row in _rows(taken)]
    assert "did not come up" in outcomes and "no breach" in outcomes
    assert ([(row["outcome"], row["decided_by"]) for row in _rows(taken)]
            == [(row["outcome"], row["decided_by"]) for row in _rows(copied)])

    def section(report: dict) -> str:
        return next(one["section"] for one in report["requirements"]
                    if one["requirement"] == RULE)

    assert (section(taken), section(copied)) == ("Actions, version 4", "")


def test_a_load_in_a_child_process_asks_the_library_of_the_process_that_started_it(tmp_path):
    package = _taking(tmp_path)
    child = load(package, loading=PackageLoading(CHILD_PROCESS), plays=False)
    here = load(package)
    assert child.requirements == here.requirements
    assert child.standards == here.standards
    child.host.close()


class _Faulting(InProcessLibrary):
    """The library, its dry run finding the rule's code fails on the second conversation."""

    def dry_run(self, asked):
        return tuple(TakenDryRun(one.name, Fault(one.name, "KeyError: 'orders'",
                                                 "actions_4.py:44"), 1, False)
                     for one in asked.rules)


def test_a_fault_the_library_dry_run_meets_refuses_the_load_naming_the_rule(tmp_path):
    with used(_Faulting()), pytest.raises(Refused) as refused:
        load(_taking(tmp_path))
    assert (f"the rule {RULE} fails on synthetic conversation 2, at actions_4.py:44: "
            "KeyError: 'orders'") in refused.value.reasons
