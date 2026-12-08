"""A standalone ``judge`` whose deadline passes stops as ``run``'s judging
does: no page is asked after it, the answers given are kept, no report is
written, and a second ``judge`` asks
only the pages left (``deadline_run.py``)."""
from __future__ import annotations

import json
import time

import pytest

import order_desk_run as desk
from deadline_run import (
    DEADLINE,
    UNDER_THE_DEADLINE,
    Late,
    Stuck,
    command,
    package_of,
    play,
    price_and_shorten,
)
from evenwhen.core.data import read_jsonl
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import verification


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


def _judge(tmp_path, out, *extra, the_judge, profile=None):
    return command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                              str(out), "--max-parallelism", "1", *extra],
                   the_judge=the_judge, profile=profile)


def test_a_judge_whose_deadline_passes_keeps_its_answers_and_writes_no_report(tmp_path):
    out = desk.runs_of(tmp_path) / "judged_late"
    played = play(tmp_path, out, "--no-judge")
    assert desk.concluded(played), played["stderr"]
    package = package_of(tmp_path)
    assert (f"nothing was judged. `evenwhen judge --package {package} --run {out} --max-cost <usd>`"
            in played["stderr"])
    late = Late(time.monotonic() + float(DEADLINE) + 0.3)
    stopped = _judge(tmp_path, out, the_judge=late, profile=UNDER_THE_DEADLINE)
    assert stopped["code"] == 1
    assert len(late.pages) == 1
    said = stopped["stderr"]
    assert f"judge: the {DEADLINE}s deadline passed during judging" in said
    assert "no more prompts were sent and no report was written" in said
    assert f"Every conversation is recorded in {out}, and the answers so far are kept" in said
    assert f"`evenwhen judge --package {package} --run {out}" in said
    assert "finishes the judging, paying only for prompts not answered yet" in said
    assert not [path.name for path in out.glob("report.*")]
    # A pass its deadline stopped records no estimate: what it billed is not
    # what its pages ledger.
    assert not (out / run_artifacts.PASS_ESTIMATES).exists()
    assert len(json.loads((out / "answers.json").read_text())["answers"]) == 1
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED
    # A second judge asks only the pages left, and writes the report.
    again = desk.judge()
    judged = _judge(tmp_path, out, the_judge=again)
    assert desk.concluded(judged), judged["stderr"]
    assert late.pages[0] not in again.pages
    assert len(desk.report(out)["conversations"]) == 4
    assert len(list(read_jsonl(out / run_artifacts.PASS_ESTIMATES))) == 1
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED


def test_a_page_in_flight_at_a_judges_deadline_is_not_waited_for_past_the_grace(tmp_path):
    out = desk.runs_of(tmp_path) / "judged_stuck"
    assert play(tmp_path, out, "--no-judge")["code"] == 0
    stuck = Stuck()
    started = time.monotonic()
    try:
        stopped = _judge(tmp_path, out, the_judge=stuck, profile=UNDER_THE_DEADLINE)
    finally:
        stuck.release.set()
    assert stopped["code"] == 1
    assert time.monotonic() - started < float(DEADLINE) + 3
    assert len(json.loads((out / "answers.json").read_text())["answers"]) == 1
    assert not [path.name for path in out.glob("report.*")]


def test_a_judging_its_limit_refuses_records_no_estimate(tmp_path):
    out = desk.runs_of(tmp_path) / "refused"
    played = play(tmp_path, out, "--no-judge")
    assert desk.concluded(played), played["stderr"]
    refused = _judge(tmp_path, out, "--max-cost", "0.000001", the_judge=desk.judge())
    assert refused["code"] != 0 and "above --max-cost" in refused["stderr"]
    assert not (out / run_artifacts.PASS_ESTIMATES).exists()
