"""The Charged line of a report of a run Evenwhen's service charges: what the run was charged in
all, as the service states it, with what makes it up, the fee by unit, the models and the second
pass, what the service charged beyond what the report prices, and the conversations the report
doesn't price, said as not priced; and the second pass's own report says what it was charged."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from evenwhen.core.contracts import REPORT_SCHEMA
from evenwhen.core.pricing import NOT_TESTED
from evenwhen.evaluation import results, results_charged
from evenwhen.evaluation.results_head import run_details
from evenwhen.evaluation.results_run import Run, Version

RUN_ID = "01RUN"
RATES = {"simulated_user_reply": 0.025333, "call_minute": 0.193333, "rule_judged": 0.005333}
SECOND_PASS_ID = "49e12ee99f75"


def _judged(report: dict[str, Any]) -> dict[str, Any]:
    return {"schema": REPORT_SCHEMA, "run": {"run_id": RUN_ID}, "package_name": "returns",
            "requirements": [], "cost": {"calls": 1}, **report}


#: A run of six calls, two of which the brief check found didn't test their scenario: the report
#: prices four, and the service charged the run more than that.
FIRST = _judged({
    "judgings": [{"judged_at": "2026-11-30T13:20:00+00:00"}],
    "conversations": [*({"conversation_id": f"c{at}", "scenario": "s", "charge": {"charged": True}}
                        for at in range(4)),
                      *({"conversation_id": f"n{at}", "scenario": "s",
                         "charge": {"charged": False, "why": NOT_TESTED}} for at in range(2))],
    "charges": {"charged": 4, "not_charged": 2, "seconds": 420, "rules_judged": 41,
                "simulated_user_replies": 0, "fee_usd": 1.571984, "model_usd": 0.685285,
                "price_usd": 2.257269, "rates": RATES},
    "charged": {"earlier_usd": 0.0, "this_pass_usd": 2.705157, "in_all_usd": 2.705157}})

#: The run's second pass, charged for its models alone.
SECOND = _judged({
    "judgings": [{"judged_at": "2026-11-30T13:29:55+00:00"}], "sample": SECOND_PASS_ID,
    "conversations": [],
    "sample_charge": {"rules_judged": 0, "fee_usd": 0.0, "model_usd": 0.060499,
                      "price_usd": 0.060499, "rates": RATES},
    "charged": {"earlier_usd": 2.705157, "this_pass_usd": 0.060499, "in_all_usd": 2.765656}})


def _charged_line(run: Path, report: dict[str, Any]) -> str:
    ran = Run(run, report, {}, [], Version([], {"conversations": 6}), [], None, ())
    [said] = [value for name, value in run_details(ran).rows if name == "Charged"]
    return said


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(results_charged, "second_pass_ids", lambda _: {SECOND_PASS_ID})
    return tmp_path


def test_the_line_says_what_the_service_charged_beyond_the_reports_prices(run):
    (run / "report.json").write_text(json.dumps(FIRST), encoding="utf-8")
    said = _charged_line(run, FIRST)
    assert said.startswith(
        "$2.70516 for the run and its first judging: $1.57198 in Evenwhen's fees ($1.35333 for "
        "420 seconds of calls and $0.218653 for 41 rules judged), $0.685285 for the models and "
        "$0.447888 beyond what this report prices.")
    assert f"2 conversations not priced: {NOT_TESTED}." in said
    assert "not charged" not in said


def test_the_reports_json_states_what_the_run_cost_in_all_once_its_second_pass_has(run):
    """The second pass carries the run's total into the run's report, so the JSON a reader opens
    says what its rendering says, and the rendering still names the second pass apart."""
    (run / "report.json").write_text(json.dumps(FIRST), encoding="utf-8")
    (run / f"report.m+selection-{SECOND_PASS_ID}.json").write_text(json.dumps(SECOND),
                                                                   encoding="utf-8")
    assert results.with_the_total(run, "report.json", 2.765656) == run / "report.json"
    held = json.loads((run / "report.json").read_text(encoding="utf-8"))
    assert held["charged"] == {"earlier_usd": 0.0, "this_pass_usd": 2.705157,
                               "in_all_usd": 2.765656}
    said = _charged_line(run, held)
    assert said.startswith("$2.76566 in all. $2.70516 for the run and its first judging: ")
    assert " The second pass, $0.060499: the models' cost." in said
    assert results.with_the_total(run, "report.json", 2.765656) is None


def test_the_line_counts_the_second_pass_in_what_the_run_was_charged_in_all(run):
    (run / "report.json").write_text(json.dumps(FIRST), encoding="utf-8")
    (run / f"report.m+selection-{SECOND_PASS_ID}.json").write_text(json.dumps(SECOND),
                                                                   encoding="utf-8")
    said = _charged_line(run, FIRST)
    assert said.startswith("$2.76566 in all. $2.70516 for the run and its first judging: ")
    assert " The second pass, $0.060499: the models' cost." in said


def test_the_second_passs_report_says_what_it_and_the_run_were_charged(run):
    (run / "report.json").write_text(json.dumps(FIRST), encoding="utf-8")
    assert _charged_line(run, SECOND) == (
        "$0.060499 for this second pass: the models' cost. The run has been charged $2.76566 in "
        "all, this second pass included.")
