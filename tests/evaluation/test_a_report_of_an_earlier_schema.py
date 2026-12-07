"""A recorded run judged under an earlier report schema keeps reading: its report file stays as it
was written, and everything that reads it sees the current field names."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import order_desk_run as desk
from evenwhen.core.contracts import (
    READABLE_REPORT_SCHEMAS,
    READINGS_FILE,
    REPORT_SCHEMA,
    SELECTIONS_FILE,
    label_file,
    report_as_current,
)
from evenwhen.runs import lineage, lineage_schema, verification

EARLIER = "evenwhen.report.v98"
A = "cancels_only_an_order_still_processing"

@pytest.fixture
def earlier(tmp_path: Path) -> dict:
    """A judged run whose report and lineage are as the earlier schemas wrote them."""
    out = desk.runs_of(tmp_path) / "first"
    package = desk.package(tmp_path)
    played = {**desk.run(tmp_path, out, package_dir=package, extra=("--agent-version", "desk-v1-the-fault",
                                                "--mutant-of", "desk-v1", "--breaks", A)),
              "out": out, "tmp_path": tmp_path, "package": package}
    current = json.loads((out / "report.json").read_text(encoding="utf-8"))
    (out / "report.json").write_text(json.dumps(
        {**desk.as_written_earlier(current), "schema": EARLIER}), encoding="utf-8")
    held = json.loads((out / "lineage.json").read_text(encoding="utf-8"))
    agent = held["config"]["agent"]
    agent["release"] = agent.pop("agent_version")
    held["schema"] = "evenwhen.lineage.v19"
    (out / "lineage.json").write_text(json.dumps(held), encoding="utf-8")
    lineage.record_artifacts(out, {"report": out / "report.json"}, rewritten=("report",))
    return {**played, "current": current}


def test_the_earlier_schema_is_readable():
    assert EARLIER in READABLE_REPORT_SCHEMAS and EARLIER != REPORT_SCHEMA


def test_a_report_of_the_earlier_schema_reads_under_the_current_field_names(earlier):
    written = json.loads((earlier["out"] / "report.json").read_text(encoding="utf-8"))
    assert written["run"]["release"] == "desk-v1-the-fault" and "episodes" in written
    read = report_as_current(written)
    assert read["run"]["agent_version"] == "desk-v1-the-fault"
    assert read["mutant"]["agent_version"] == "desk-v1-the-fault"
    assert read["conversations"] == earlier["current"]["conversations"]
    assert read["run_summary"] == earlier["current"]["run_summary"]
    assert read["requirements"] == earlier["current"]["requirements"]
    assert read["scenarios"] == earlier["current"]["scenarios"]
    assert read["prompt_version"] == earlier["current"]["prompt_version"]


def test_the_operators_own_keys_are_left_as_they_are():
    report = {"schema": EARLIER, "package": {"files": {"episode": "a"}},
              "episodes": [{"requirements": [{"flags": [
                  {"reads": [{"subject": "s", "path": [], "value": {"episode": 1}}]}]}]}]}
    read = report_as_current(report)
    assert read["package"] == {"files": {"episode": "a"}}
    assert read["conversations"][0]["requirements"][0]["flags"][0]["reads"][0]["value"] == {
        "episode": 1}


def test_a_metric_of_the_earlier_schema_reads_under_its_current_name():
    report = {"schema": EARLIER, "measures": {"figures": [
        {"measure": "speech_rate.counterpart", "episodes": 2}]}}
    assert report_as_current(report)["metrics"]["figures"] == [
        {"metric": "speech_rate.simulated_user", "conversations": 2}]


def test_a_label_table_under_the_earlier_name_stays_in_use(tmp_path):
    assert label_file(tmp_path, READINGS_FILE) == tmp_path / "labels.jsonl"
    earlier = tmp_path / "readings.jsonl"
    earlier.write_text("", encoding="utf-8")
    assert label_file(tmp_path, READINGS_FILE) == earlier
    assert label_file(tmp_path, SELECTIONS_FILE) == tmp_path / "samples.jsonl"


def test_a_report_of_a_schema_not_read_comes_back_for_its_reader_to_refuse():
    report = {"schema": "evenwhen.report.v1", "episodes": []}
    assert report_as_current(report) == report


def test_show_and_verify_read_a_run_of_the_earlier_schemas(earlier):
    summary = json.loads(desk.printed(["show", str(earlier["out"]), "--json"]))
    assert summary["run_id"] == earlier["current"]["run"]["run_id"]
    assert summary["not_decided"] == earlier["current"]["not_decided"]
    assert verification.verify_run(earlier["out"])["lineage"] == verification.VERIFIED


def test_the_report_names_the_agent_version_a_run_of_the_earlier_schemas_recorded(earlier):
    out = earlier["tmp_path"] / "page"
    desk.printed(["report", str(earlier["out"]), "--out", str(out)])
    assert "desk-v1-the-fault" in (out / "report.html").read_text(encoding="utf-8")


def test_the_lineage_of_the_earlier_schema_reads_under_the_current_name(earlier):
    held = lineage_schema.load_lineage(earlier["out"])
    assert held["config"]["agent"]["agent_version"] == "desk-v1-the-fault"
    assert "release" not in held["config"]["agent"]


def test_compare_new_reads_a_report_of_the_earlier_schema_beside_a_current_one(earlier, tmp_path):
    current = desk.runs_of(tmp_path) / "second"
    desk.run(tmp_path, current, package_dir=earlier["package"])
    compared = json.loads(desk.printed(["compare", "--new", str(earlier["out"]), str(current),
                                        "--json"]))
    assert compared["baseline"]["agent_versions"] == ["desk-v1-the-fault"]
    assert compared["baseline"]["conversations"]


def test_a_v101_reports_conversations_not_tested_read_with_where_the_brief_was_left():
    """A report of ``evenwhen.report.v101`` quotes, for each conversation a scenario is not
    tested on, what the brief check's answer on the situation rested on; it reads with the quote
    where the simulated user left its brief, as a report of this schema holds it."""
    left = {"words": "I'll call back.", "in": "the conversation"}
    written = {"schema": "evenwhen.report.v101", "requirements": [],
               "conversations": [{"conversation_id": "e1", "scenario": A, "brief": {
                   "followed": False, "quote": left, "reached": False,
                   "reached_quote": {"words": "the order has shipped", "in": "the brief"}}}],
               "scenarios": [{"scenario": A, "not_tested": [{
                   "conversation_id": "e1",
                   "quote": {"words": "the order has shipped", "in": "the brief"}}]}]}
    read = report_as_current(written)
    assert read["scenarios"][0]["not_tested"] == [{"conversation_id": "e1", "quote": left}]
    assert written["scenarios"][0]["not_tested"][0]["quote"]["in"] == "the brief"
