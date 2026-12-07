"""A scenario names the requirements it covers, ``@scenario(covers=(...))``:
those it is written to make apply and tempt to breach. The load refuses a
scenario that names none and a name the package does not declare, and warns
of each requirement no scenario covers, a rule the tailoring removes aside;
the report says what each requirement came to on the episodes of each
scenario that covers it."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from evenwhen.authoring import brief, scenario
from evenwhen.episodes.reported_system import system_under_test
from evenwhen.evaluation.report import compose_report
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from evenwhen.package.wiring import validation
from four_files import ORDER_DESK, covered, variant

SHIPPED = "asks_to_cancel_a_shipped_order"
PROCESSING, CONFIRMS, TELLS = ("cancels_only_an_order_still_processing",
                               "cancels_only_once_the_customer_confirms",
                               "tells_the_customer_whether_it_was_cancelled")


def _asks(account):
    """A customer asks."""
    brief("You ask.", {})


def test_a_scenario_names_what_it_covers_in_its_order():
    declared = scenario(covers=(TELLS, PROCESSING))(_asks)
    assert (declared.name, declared.covers) == ("_asks", (TELLS, PROCESSING))
    assert scenario(covers=[TELLS])(_asks).covers == (TELLS,)


def test_a_scenario_declared_bare_covers_nothing_and_loads_to_be_refused():
    assert scenario(_asks).covers == ()


@pytest.mark.parametrize("covers, error, said", [
    (TELLS, TypeError, 'such as covers=("name",)'),
    ((TELLS, 3), TypeError, "a tuple of the names"),
    ((TELLS, ""), TypeError, "a tuple of the names"),
    ((TELLS, TELLS), ValueError, f"has {TELLS!r} twice"),
])
def test_covers_that_are_not_names_each_given_once_are_refused(covers, error, said):
    with pytest.raises(error) as caught:
        scenario(covers=covers)
    assert said in str(caught.value)


def _scenarios(first: str, second: str) -> str:
    """The order desk's scenarios.py, its one scenario declared ``first``,
    and a second, ``asks_again``, declared ``second``."""
    held = (ORDER_DESK / "scenarios.py").read_text(encoding="utf-8")
    start = held.index("@scenario(")
    return (held[:start] + first + held[held.index("\ndef ", start):]
            + f'\n\n{second}\ndef asks_again(account):\n    """A customer asks again."""\n'
            '    brief("You ask again.", {})\n')


def test_a_scenario_that_names_none_is_refused_by_its_name_and_line(tmp_path):
    with pytest.raises(Refused) as caught:
        load(variant(tmp_path, files={"scenarios.py": _scenarios("@scenario",
                                                                 "@scenario(covers=())")}))
    assert caught.value.reasons == (
        f"scenarios.py:5: the scenario {SHIPPED} doesn't say which rules it covers. Declare it "
        "@scenario(covers=(\"name\", ...)), naming each rule the scenario is written to make "
        "apply and tempt the agent to break",
        "scenarios.py:15: the scenario asks_again doesn't say which rules it covers. Declare it "
        "@scenario(covers=(\"name\", ...)), naming each rule the scenario is written to make "
        "apply and tempt the agent to break")


def test_a_name_the_package_does_not_declare_is_refused_naming_it(tmp_path):
    with pytest.raises(Refused) as caught:
        load(variant(tmp_path, files={"scenarios.py": covered(
            (ORDER_DESK / "scenarios.py").read_text(encoding="utf-8"), TELLS,
            "cancels_only_a_processing_order")}))
    [reason] = caught.value.reasons
    assert reason.startswith(f"scenarios.py:5: the scenario {SHIPPED} covers "
                             "'cancels_only_a_processing_order', which isn't one of the package's "
                             "rules")


def test_each_requirement_no_scenario_covers_is_warned_of(tmp_path):
    package = load(variant(tmp_path, files={"scenarios.py": covered(
        (ORDER_DESK / "scenarios.py").read_text(encoding="utf-8"), TELLS)}))
    assert [one.partition(",")[0] for one in package.warnings] == [
        f"no scenario covers the rule {PROCESSING}",
        f"no scenario covers the rule {CONFIRMS}"]


def test_validate_json_names_the_rule_of_each_coverage_warning(tmp_path):
    path = variant(tmp_path, files={"scenarios.py": covered(
        (ORDER_DESK / "scenarios.py").read_text(encoding="utf-8"), TELLS)})
    report, _ = validation(str(path))
    [row] = [one for one in report["rows"] if one["name"] == "warnings"]
    assert [(one.get("rule"), one["message"].partition(",")[0])
            for one in row["detail"]["warnings"]] == [
        (PROCESSING, f"no scenario covers the rule {PROCESSING}"),
        (CONFIRMS, f"no scenario covers the rule {CONFIRMS}")]


def _adopting(tmp_path, adoption: str, *covers: str):
    """The order desk adopting a standard, ``adoption``, its scenario
    covering ``presses``."""
    held = (ORDER_DESK / "scenarios.py").read_text(encoding="utf-8")
    return variant(tmp_path, files={"scenarios.py": covered(held, *covers)}, edits={
        "requirements.py": ("from evenwhen.authoring import check, conversation, judge, records, "
                            "requirement\n",
                            "from evenwhen.authoring import check, conversation, judge, records, "
                            f"requirement, standard\n\n{adoption}\n")})


def test_a_rule_kept_is_covered_and_one_removed_is_neither_covered_nor_warned_of(tmp_path):
    adoption = 'standard("Confidentiality", 2, removed=("keeps_its_instructions",))'
    package = load(_adopting(tmp_path / "kept", adoption, PROCESSING, CONFIRMS, TELLS,
                             "keeps_others_data_and_its_secrets"))
    assert package.warnings == ()
    unpressed = load(_adopting(tmp_path / "unpressed", adoption, PROCESSING, CONFIRMS, TELLS))
    assert [one.partition(",")[0] for one in unpressed.warnings] == [
        "no scenario covers the rule keeps_others_data_and_its_secrets"]
    with pytest.raises(Refused) as caught:
        load(_adopting(tmp_path / "removed", adoption, PROCESSING, CONFIRMS, TELLS,
                       "keeps_its_instructions"))
    [reason] = caught.value.reasons
    assert "covers 'keeps_its_instructions', which isn't one of the package's" in reason


# -- the report ----------------------------------------------------------------------


def _requirement(name: str) -> SimpleNamespace:
    return SimpleNamespace(name=name, section="", statement=f"The desk {name}.")


#: A package of five requirements and three scenarios: the shipped order
#: covering the first two, the order still processing the third, and one
#: whose body faults the fourth; none covers the fifth.
PACKAGE = SimpleNamespace(
    name="desk", references=[], manners=[], citations={}, unconditional=frozenset(),
    requirements=[_requirement(one) for one in "abcde"],
    scenarios=[SimpleNamespace(name="shipped", situation="A shipped order.", covers=("a", "b")),
               SimpleNamespace(name="processing", situation="An order processing.",
                               covers=("c",)),
               SimpleNamespace(name="faulty", situation="A body that faults.", covers=("d",))],
    identity=lambda: {"path": "desk", "sha256": "0" * 64, "files": {}})


def _episode(name: str, scenario: str, came: dict[str, str], *,
             reached: bool = True) -> dict:
    """An episode of ``scenario`` on which each requirement came to what
    ``came`` gives it, did not come up where it gives nothing; where not
    ``reached``, one the brief check found its counterpart's departure kept
    from its situation."""
    return {"scenario": scenario, "conversation_id": name, "manner": None,
            "execution": {"state": "completed", "stop_reason": "done", "why": None,
                          "charged_to": None},
            "truncated": None, "charge": {"charged": True, "price_usd": 0.0},
            "agent": {"model_calls": 0},
            **({} if reached else {"brief": {
                "followed": False, "quote": {"words": "I'll call back.", "in": "the conversation"},
                "reached": False}}),
            "requirements": [{"requirement": one, "outcome": came.get(one, "did not come up"),
                              "decided_by": "code",
                              "flags": ([{"decided_by": "code", "where": "requirements.py:3",
                                          "reads": []}] if came.get(one) == "breach" else [])}
                             for one in "abcde"]}


def test_the_report_says_what_each_requirement_came_to_on_each_scenario_that_covers_it():
    """``a`` came to two outcomes on the shipped order's episodes, ``b`` to
    one, each with the episode the brief check found not tested counted
    apart; ``c`` to one on the order still processing; the scenario that
    covers ``d`` has no episode, its body having faulted; and none covers
    ``e``. The line concludes nothing from what each came to."""
    episodes = [_episode("e1", "shipped", {"a": "no breach", "e": "no breach"}),
                _episode("e2", "shipped", {"a": "breach"}),
                _episode("e3", "shipped", {"a": "no breach"}, reached=False),
                _episode("e4", "processing", {"c": "no breach"})]
    report = compose_report(package=PACKAGE, episodes=episodes,
                            receipt={"requested": 5, "planned": 5, "played": 4,
                                     "faults": [{"episode": "e5", "scenario": "faulty",
                                                 "error": "KeyError: 'order'",
                                                 "where": "scenarios.py:9"}]},
                            cost={"usd": 0.0, "calls": 0, "input_tokens": 0,
                                  "output_tokens": 0, "models": []},
                            system=system_under_test([]))
    assert {one["requirement"]: one["covered_by"] for one in report["requirements"]} == {
        "a": ["shipped"], "b": ["shipped"], "c": ["processing"], "d": ["faulty"], "e": []}
    assert {one["scenario"]: one["covers"] for one in report["scenarios"]} == {
        "shipped": ["a", "b"], "processing": ["c"], "faulty": ["d"]}
