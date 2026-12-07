"""A package's quality metrics through a judged run: each conversation holds its values and the
report pools them; a metric that raises is reported as a fault in the package's code and changes
nothing else; a metric added after a run asks no model; ``compare``, ``show``, ``recheck`` and an
export read them; and a report of an earlier schema still reads."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import order_desk_run as desk
from evenwhen.cli import record_check
from evenwhen.core.contracts import REPORT_SCHEMA
from evenwhen.evaluation.comparison_text import render_comparison
from evenwhen.evaluation.document import Document, to_markdown
from evenwhen.evaluation.report_comparison import compare_runs
from evenwhen.evaluation.results_format import Labels
from evenwhen.evaluation.results_overall import quality_metrics
from evenwhen.package.metrics import figure_rows, unit_of
from scripted_models import judging_models

METRICS = '''
    from evenwhen.authoring import conversation, metric


    @metric(unit="words")
    def agent_words():
        return sum(len(one.text.split()) for one in conversation.responses)


    @metric(unit="tool calls")
    def tool_calls():
        return len(conversation.calls)


    @metric(unit="1 if an order was cancelled")
    def cancelled_something():
        return any(call.name == "cancel_order" for call in conversation.calls)


    @metric(unit="seconds")
    def only_on_a_call():
        return conversation.ended
'''

#: Raises on a call naming the order the scripted desk cancels, which no conversation of the dry run
#: holds: a fault only a recorded conversation meets.
FAULTING = METRICS + '''

    @metric(unit="words")
    def faults_on_that_order():
        if any("W4400" in str(call.arguments) for call in conversation.calls):
            raise ValueError("this one")
        return 1
'''


def _package(tmp_path: Path, metrics: str = METRICS) -> Path:
    package = desk.package(tmp_path)
    (package / "metrics.py").write_text(textwrap.dedent(metrics), encoding="utf-8")
    return package


def _figure(found: dict, name: str) -> dict:
    return next(one for one in found["figures"] if one["metric"] == name)


def _results(report: dict) -> list:
    """What each conversation came to, rule by rule: two runs' prompts differ by their accounts."""
    return [[(row["requirement"], row["outcome"],
              [(flag["decided_by"], flag["where"]) for flag in row.get("flags") or ()])
             for row in one["requirements"]] for one in report["conversations"]]


@pytest.fixture
def played(tmp_path):
    package = _package(tmp_path)
    out = desk.runs_of(tmp_path) / "first"
    return {**desk.run(tmp_path, out, package_dir=package), "out": out}


def test_a_report_holds_each_conversations_values_and_pools_them(played):
    report = desk.report(played["out"])
    assert report["schema"] == REPORT_SCHEMA
    values = [one["metrics"] for one in report["conversations"]]
    assert all(set(one) == {"agent_words", "tool_calls", "cancelled_something", "only_on_a_call"}
               for one in values)
    assert all(one["only_on_a_call"] is None for one in values)
    found = report["metrics"]
    assert found["conversations"] == 4
    calls = _figure(found, "tool_calls")
    assert calls["unit"] == "tool calls" and calls["conversations"] == 4
    assert calls["max"] == max(one["tool_calls"] for one in values)
    assert _figure(found, "cancelled_something")["mean"] == pytest.approx(
        sum(one["cancelled_something"] for one in values) / 4)
    nothing = _figure(found, "only_on_a_call")
    assert nothing["conversations"] == 0 and nothing["median"] is None
    assert "response_latency" not in {one["metric"] for one in found["figures"]}
    assert [one["scenario"] for one in found["by_scenario"]] == ["asks_to_cancel_a_shipped_order"]
    assert report["package"]["metrics_sha256"]


def test_the_report_states_them_and_says_none_changes_a_flag(played):
    written = (played["out"] / "report.md").read_text(encoding="utf-8")
    assert "Quality metrics" in written and "none changes a flag" in written
    assert "`agent_words`" in written and "| Mean |" in written


def test_metrics_change_no_flag_or_outcome_and_no_charge(tmp_path, played):
    plain_out = desk.runs_of(tmp_path / "none") / "first"
    desk.run(tmp_path / "none", plain_out)
    plain, measured = desk.report(plain_out), desk.report(played["out"])
    assert "metrics" not in plain
    assert _results(plain) == _results(measured)
    assert plain["not_decided"] == measured["not_decided"]
    assert plain["charges"] == measured["charges"]
    assert plain["package"]["sha256"] == measured["package"]["sha256"]


def test_a_metric_that_raises_is_a_fault_in_the_packages_code_and_the_run_goes_on(tmp_path):
    package = _package(tmp_path, FAULTING)
    out = desk.runs_of(tmp_path) / "first"
    ran = desk.run(tmp_path, out, package_dir=package)
    assert ran["code"] in (0, None)
    report = desk.report(out)
    faulted = [one for one in report["conversations"] if "metric_faults" in one]
    assert faulted and len(faulted) < 4
    [fault] = faulted[0]["metric_faults"]
    assert fault["metric"] == "faults_on_that_order"
    assert fault["error"] == "ValueError: this one" and fault["where"].startswith("metrics.py:")
    assert faulted[0]["metrics"]["faults_on_that_order"] is None
    assert faulted[0]["metrics"]["tool_calls"] is not None
    found = report["metrics"]
    assert found["faults"] == [{"metric": "faults_on_that_order", "where": fault["where"],
                                "error": "ValueError: this one",
                                "conversations": len(faulted)}]
    assert _figure(found, "faults_on_that_order")["conversations"] == 4 - len(faulted)
    written = (out / "report.md").read_text(encoding="utf-8")
    assert "raised an error" in written and "ValueError: this one" in written
    assert "Errors in metrics." in written
    plain_out = desk.runs_of(tmp_path / "none") / "first"
    desk.run(tmp_path / "none", plain_out)
    plain = desk.report(plain_out)
    assert plain["not_decided"] == report["not_decided"]
    assert _results(plain) == _results(report)


def _judged_again(tmp_path: Path, package: Path, out: Path, judge) -> None:
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said), \
            judging_models(lambda args, model, role: judge):
        code = desk.exited(["judge", "--package", str(package), "--run", str(out),
                            "--max-parallelism", "1", "--env-file", str(tmp_path / "absent.env"),
                            "--brief-check-model", "none", "--second-pass-model", "none"])
    assert code in (0, None), said.getvalue()


def test_a_metric_added_after_a_run_is_worked_out_by_judging_again_with_no_model(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    package = desk.package(tmp_path)
    out = desk.runs_of(tmp_path) / "first"
    desk.run(tmp_path, out, package_dir=package)
    before = desk.report(out)
    assert "metrics" not in before
    (package / "metrics.py").write_text(textwrap.dedent(METRICS), encoding="utf-8")
    silent = desk.judge()
    _judged_again(tmp_path, package, out, silent)
    assert silent.pages == []
    after = desk.report(out)
    assert after["package"]["sha256"] == before["package"]["sha256"]
    assert _figure(after["metrics"], "tool_calls")["conversations"] == 4
    assert ([one["requirements"] for one in after["conversations"]]
            == [one["requirements"] for one in before["conversations"]])
    assert after["charges"] == before["charges"]
    assert "re_judged" not in after or after["re_judged"]["charged"] == 0


def test_compare_sets_two_versions_metrics_side_by_side(played, tmp_path):
    other = desk.runs_of(tmp_path) / "second"
    desk.run(tmp_path, other, package_dir=played["package"], per_scenario=2)
    left, right = desk.report(played["out"]), desk.report(other)
    compared = compare_runs(left, right)
    [calls] = [one for one in compared["metrics"] if one["metric"] == "tool_calls"]
    assert calls["unit"] == "tool calls"
    assert calls["left"]["conversations"] == 4 and calls["right"]["conversations"] == 2
    rendered = render_comparison(compared)
    assert "`tool_calls` | tool calls |" in rendered
    assert "mean / median / 90th percentile / maximum" in rendered


def test_a_metric_only_one_side_declares_shows_a_dash_on_the_other(played):
    left, right = desk.report(played["out"]), desk.report(played["out"])
    right["metrics"] = {**right["metrics"], "figures": [
        one for one in right["metrics"]["figures"] if one["metric"] != "tool_calls"]}
    rendered = render_comparison(compare_runs(left, right))
    row = next(line for line in rendered.splitlines() if line.startswith("| `tool_calls`"))
    assert row.endswith("| — |")


def test_a_page_against_a_baseline_gives_the_earlier_versions_metrics_too(played, tmp_path):
    other = desk.runs_of(tmp_path) / "second"
    desk.run(tmp_path, other, package_dir=played["package"], per_scenario=2)
    out = tmp_path / "page"
    desk.printed(["report", str(other), "--out", str(out), "--baseline", str(played["out"])])
    assert "The same metrics on the earlier version." in (out / "report.html").read_text(
        encoding="utf-8")


def test_show_prints_the_metrics_a_report_holds(played):
    shown = desk.printed(["show", str(played["out"]), "--metrics"])
    assert shown.startswith("## Quality metrics") and "`agent_words`" in shown
    held = json.loads(desk.printed(["show", str(played["out"]), "--metrics", "--json"]))
    assert len(held["conversations"]) == 4 and held["metrics"]["conversations"] == 4


def test_recheck_works_the_metrics_out_again(played):
    rechecked = json.loads(desk.printed(["recheck", str(played["out"]), "--package",
                                         str(played["package"]), "--json"]))
    assert rechecked["status"] == "passed"
    assert rechecked["metrics"] == {"checked": 4, "mismatched": []}


def test_recheck_says_when_the_metrics_file_is_not_the_one_the_report_ran(played):
    file = played["package"] / "metrics.py"
    file.write_text(file.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    rechecked = json.loads(desk.printed(["recheck", str(played["out"]), "--package",
                                         str(played["package"]), "--json"]))
    assert rechecked["status"] == "passed"
    assert "isn't the file this report ran" in rechecked["metrics"]["not_compared"]


def test_an_export_checks_each_figure_and_says_it_does_not_work_out_the_values(played, tmp_path):
    folder = tmp_path / "export"
    desk.printed(["export", str(played["out"]), "--out", str(folder),
                  "--package", str(played["package"])])
    assert (folder / "package" / "metrics.py").is_file()
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["package"]["metrics"] == "package/metrics.py"
    done = subprocess.run([sys.executable, "-I", "-S", str(folder / "check.py")],
                          capture_output=True, text=True, cwd=folder.parent, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Each quality metric's value on a conversation" in done.stdout
    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert "Each quality metric's value on a conversation" in readme


def test_check_names_a_figure_the_conversations_values_do_not_give(played):
    report = desk.report(played["out"])
    assert record_check._metric_figures(report) == []
    figure = _figure(report["metrics"], "tool_calls")
    figure["max"] = figure["max"] + 5
    assert any("the metric tool_calls's max over the run" in one
               for one in record_check._metric_figures(report))


def test_a_report_of_the_schema_before_still_reads():
    figure = {"metric": "talk_share", "conversations": 3, "median": 0.6, "p90": 0.68, "max": 0.7}
    assert unit_of(figure) == "share of the speech"
    assert figure_rows([figure]) == [["talk_share", "share of the speech", "—", "0.6", "0.68",
                                      "0.7", "3", ""]]
    page = to_markdown(Document("t", "b", quality_metrics(
        {"conversations": 3, "figures": [figure]}, Labels())))
    assert "| `talk_share` | share of the speech | — | 0.6 |" in page
