"""A package's quality metrics as the load reads them: ``metrics.py`` is a file of its own, which
the package's fingerprint doesn't cover and no other file may import, run by the dry run; and what
a metric's function comes to on a conversation."""
from __future__ import annotations

import math

import pytest

from evenwhen.authoring import check, judge, metric
from evenwhen.authoring.words import Metric
from evenwhen.package.layout import METRICS_FILE
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Fault, metric_value
from four_files import variant

COUNTS_CALLS = '''
    from evenwhen.authoring import conversation, metric


    @metric(unit="tool calls")
    def tool_calls():
        return len(conversation.calls)
'''


def _refused(package) -> str:
    with pytest.raises(Refused) as refused:
        load(package)
    return "\n".join(refused.value.reasons)


def test_a_metric_loads_from_its_file_and_the_fingerprint_does_not_cover_it(tmp_path):
    without = load(variant(tmp_path / "a"))
    package = load(variant(tmp_path / "b", files={METRICS_FILE: COUNTS_CALLS}))
    assert [(one.name, one.unit) for one in package.metrics] == [("tool_calls", "tool calls")]
    assert f"{METRICS_FILE}: 1 metric reported for each conversation: tool_calls" in package.notes
    assert package.sha256() == without.sha256()
    assert without.metrics == () and without.metrics_sha256 == ""
    assert METRICS_FILE not in package.file_shas
    assert package.identity()["metrics_sha256"] == package.metrics_sha256
    assert "metrics_sha256" not in without.identity()


def test_a_metric_can_read_the_packages_own_helpers(tmp_path):
    package = load(variant(tmp_path, files={METRICS_FILE: '''
        from evenwhen.authoring import metric
        from requirements import cancellations


        @metric(unit="tool calls")
        def cancel_attempts():
            return len(cancellations())
    '''}))
    assert [one.name for one in package.metrics] == ["cancel_attempts"]


@pytest.mark.parametrize("text, said", [
    pytest.param('''
        from evenwhen.authoring import metric


        @metric(unit="seconds")
        def duration():
            return 1
    ''', "the metric duration has the name of a built-in metric", id="a built-in's name"),
    pytest.param('''
        from evenwhen.authoring import conversation, metric


        @metric(unit="words")
        def first_words():
            return len(conversation.responses[99].text)
    ''', "the metric first_words fails on synthetic conversation 1", id="raises on the dry run"),
    pytest.param('''
        from evenwhen.authoring import metric


        @metric(unit="words")
        def words():
            return "many"
    ''', "it returned 'many'", id="returns what isn't a number"),
    pytest.param('''
        from evenwhen.authoring import check, metric


        @metric(unit="words")
        def decides():
            check(False)
            return 1
    ''', "check() belongs to a rule", id="tries to decide"),
])
def test_the_load_refuses_a_metric_that_cannot_stand(tmp_path, text, said):
    assert said in _refused(variant(tmp_path, files={METRICS_FILE: text}))


def test_the_load_refuses_a_metric_declared_beside_the_rules(tmp_path):
    source = variant(tmp_path).joinpath("requirements.py")
    source.write_text(source.read_text(encoding="utf-8") + '''

@metric(unit="words")
def words():
    return 1
''', encoding="utf-8")
    source.write_text(source.read_text(encoding="utf-8").replace(
        "from evenwhen.authoring import", "from evenwhen.authoring import metric\n"
                                          "from evenwhen.authoring import", 1), encoding="utf-8")
    assert f"Declare it in {METRICS_FILE}" in _refused(source.parent)


def test_the_load_refuses_a_rule_that_imports_the_metrics(tmp_path):
    package = variant(tmp_path, files={METRICS_FILE: COUNTS_CALLS})
    source = package / "requirements.py"
    source.write_text("import metrics\n" + source.read_text(encoding="utf-8"), encoding="utf-8")
    assert f"requirements.py imports {METRICS_FILE}" in _refused(package)


def test_a_line_of_a_metric_no_synthetic_conversation_runs_is_warned_of(tmp_path):
    package = load(variant(tmp_path, files={METRICS_FILE: '''
        from evenwhen.authoring import conversation, metric


        @metric(unit="words")
        def words_when_there_are_many_calls():
            if len(conversation.calls) > 99:
                return 1
            return None
    '''}))
    assert any(one.startswith(f"{METRICS_FILE}:") and "words_when_there_are_many_calls" in one
               for one in package.warnings)


@pytest.mark.parametrize("declared, said", [
    (lambda: metric(), "needs unit="),
    (lambda: metric(unit=" "), "a unit must be a non-empty text"),
    (lambda: metric(unit="words")(lambda spoken: 1), "takes parameters"),
    (lambda: metric(lambda: 1), "needs a unit"),
])
def test_a_metric_is_declared_with_a_unit_on_a_def_with_no_parameters(declared, said):
    with pytest.raises((TypeError, ValueError), match=said):
        declared()


def _on_a_conversation(function) -> int | float | Fault | None:
    return metric_value(Metric(function.__name__, "things", function),
                        Recorded([], [None, None], {}, {}))


def test_a_metric_comes_to_a_number_or_nothing_and_a_fault_says_so():
    assert _on_a_conversation(lambda: 3) == 3
    assert _on_a_conversation(lambda: 2.5) == 2.5
    assert _on_a_conversation(lambda: None) is None
    assert _on_a_conversation(lambda: True) == 1 and _on_a_conversation(lambda: False) == 0
    for wrong in (lambda: math.nan, lambda: math.inf, lambda: "3", lambda: [1]):
        assert isinstance(_on_a_conversation(wrong), Fault)
    raised = _on_a_conversation(lambda: 1 / 0)
    assert isinstance(raised, Fault) and "ZeroDivisionError" in raised.error


def test_a_metric_cannot_reach_what_decides_an_outcome():
    assert "check() belongs to a rule" in _on_a_conversation(lambda: check(True)).error
    assert "judge() belongs to a rule" in _on_a_conversation(judge).error
