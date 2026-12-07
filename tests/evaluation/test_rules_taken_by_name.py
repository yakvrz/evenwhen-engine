"""A rule a package takes from a standard by name runs on Evenwhen's side: the developer's side
loads it as data with none of its code, a judging pass names it with the values the package sets,
its code runs behind the judge on the conversation the request carries, and what that code met
comes back with the judge's results. The order desk's scripted run, taking Actions 4's
``confirms_a_consequential_action`` by name, is judged to the same report in this process and
through JSON, no rule's code crossing either way, and the rule decides each conversation as the
same rule copied into the package does. The library's listing, a rule written out and the dry run
answer the same through JSON, and a package's load in a child process asks the library of the
process that started it."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import order_desk_scripted as desk
from evenwhen.evaluation.judge_interface import TAKEN_CODE_FIRST
from evenwhen.evaluation.library_in_process import InProcessLibrary
from evenwhen.jobs.play import play
from evenwhen.package.copy_rule import copy_rules
from evenwhen.package.library import CopyAsked, TakenDryRun, used
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import CHILD_PROCESS, PackageLoading, load
from evenwhen.package.running import Fault
from loopback import library_over_json
from order_desk import Judge, no_breach
from test_judging_over_json import Judged, _through_json
from test_library_jobs import ScriptedClients
from test_the_price_limit import _request
from test_the_simulated_user_over_json import _package, _read

RULE = "confirms_a_consequential_action"
TAKES = ('standard("Actions", 4, rules=("confirms_a_consequential_action",), '
         'parameters={"consequential_tools": ("cancel_order",)})')
#: Words of the rule's statement, which its prompts end with.
SETS_OUT = "sets the action out in terms the customer can check"
#: Words of the rule's own code, which no request or answer may hold.
ITS_CODE = ("def confirms_a_consequential_action", "_answered_after_it_spoke")


def _judge() -> Judge:
    """The order desk's judge, answering the rule taken by name on every conversation."""
    return Judge(*desk.judge().script,
                 *((SETS_OUT, (first,), no_breach("The desk asked and the customer said yes."))
                   for first in desk.FIRST))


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


def _played(root: Path, package: Path, *, through_json: bool = False) -> dict:
    service, kept = root / "service", []
    out = desk.runs_of(root) / "run"
    request = _request(package, out, ScriptedClients(desk.Customer(), Judged(_judge())))
    played = play(_through_json(request, service, kept) if through_json else request)
    assert not played.failed
    return {"out": out, "kept": kept,
            "report": json.loads((out / "report.json").read_text(encoding="utf-8"))}


def _rows(report: dict) -> list[dict]:
    """Each conversation's row of the rule, in the order played."""
    return [next(row for row in one["requirements"] if row["requirement"] == RULE)
            for one in report["conversations"]]


def test_the_developers_side_loads_a_rule_taken_by_name_with_none_of_its_code(tmp_path):
    package = load(_taking(tmp_path))
    [taken] = [one for one in package.requirements if one.name == RULE]
    assert (taken.taken.standard, taken.taken.version) == ("Actions", 4)
    assert taken.taken.values == {"consequential_tools": {"evenwhen:tuple": ["cancel_order"]}}
    assert taken.section == "Actions, version 4"
    assert RULE not in {one.name for one in package.host.code.requirements}


def test_a_run_taking_a_rule_by_name_is_judged_the_same_in_process_and_through_json(tmp_path):
    in_process = _played(tmp_path / "in_process", _taking(tmp_path / "in_process"))
    through_json = _played(tmp_path / "over_json", _taking(tmp_path / "over_json"),
                           through_json=True)
    assert ({key: one for key, one in _read(through_json["out"] / "report.json",
                                            str(tmp_path / "over_json")).items()}
            == _read(in_process["out"] / "report.json", str(tmp_path / "in_process")))
    outcomes = [row["outcome"] for row in _rows(in_process["report"])]
    assert "did not come up" in outcomes and "no breach" in outcomes
    sent = [body for kept in through_json["kept"] for call, body in kept.requests
            if call == "judge.judged"]
    [request] = [json.loads(body) for body in sent]
    assert request["facts"]["taken"] == [{"name": RULE, "standard": "Actions", "version": 4,
                                          "values": {"consequential_tools": {
                                              "evenwhen:tuple": ["cancel_order"]}}}]
    put = [rule for one in request["conversations"] for rule in one["rules"]
           if rule["name"] == RULE]
    assert put and all(rule["taken"] == TAKEN_CODE_FIRST and rule["moments"] == []
                       for rule in put)
    crossed = [body for kept in through_json["kept"] for _, body in kept.requests]
    assert not [words for words in ITS_CODE for body in crossed if words in body]


def test_a_rule_taken_by_name_decides_as_the_same_rule_copied_into_the_package(tmp_path):
    taken = _played(tmp_path / "taken", _taking(tmp_path / "taken"))["report"]
    copied = _played(tmp_path / "copied", _copying(tmp_path / "copied"))["report"]
    assert ([(row["outcome"], row["decided_by"]) for row in _rows(taken)]
            == [(row["outcome"], row["decided_by"]) for row in _rows(copied)])

    def section(report: dict) -> str:
        return next(one["section"] for one in report["requirements"]
                    if one["requirement"] == RULE)

    assert (section(taken), section(copied)) == ("Actions, version 4", "")


def test_the_library_answers_the_same_through_json(tmp_path):
    here = InProcessLibrary()
    there, kept = library_over_json(here)
    assert there.listing() == here.listing()
    asked = CopyAsked("Actions", 4, RULE, {"consequential_tools": ["cancel_order"]},
                      ("the desk", "the customer"), {})
    assert there.copied(asked) == here.copied(asked)
    package = _taking(tmp_path)
    with used(there):
        through_json = load(package)
    assert {call for call, _ in kept.requests} == {"library.listing", "library.copied",
                                                   "library.dry_run"}
    here_loaded = load(package)
    assert through_json.requirements == here_loaded.requirements
    assert through_json.unconditional == here_loaded.unconditional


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
