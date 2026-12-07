"""A run its deadline stops keeps what finished as a run to judge, says
its pace against the deadline, and stops judging where the deadline passes
while it judges (``deadline_run.py``)."""
from __future__ import annotations

import json
import time

import pytest

import order_desk_run as desk
from deadline_run import (
    DEADLINE,
    Held,
    Late,
    Stuck,
    command,
    lineage_of,
    package_of,
    play,
    price_and_shorten,
    resume,
    stopped_by_its_deadline,
)
from evenwhen.cli import main as cli
from evenwhen.core.data import read_jsonl
from evenwhen.runs import verification
from order_desk_run import CONVERSATIONS, Customer


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


def test_a_run_its_deadline_cuts_short_keeps_what_finished_as_a_run_to_judge(tmp_path):
    out = desk.runs_of(tmp_path) / "cut"
    cut = stopped_by_its_deadline(tmp_path, out)
    assert cut["code"] == 1
    # Two episodes finished; the third was in flight and the fourth never
    # started, and the run kept nothing of either.
    rows = list(read_jsonl(out / "episodes.jsonl"))
    assert sorted(row["turns"][0]["text"] for row in rows) == sorted(
        [CONVERSATIONS[0][0], CONVERSATIONS[1][0]])
    assert not (out / "episodes.jsonl.staged").exists()
    planned = [row["episode"] for row in read_jsonl(out / "planned_episodes.jsonl")]
    assert {path.name.split("__")[0] for path in (out / "snapshots").iterdir()} == set(planned[:2])
    assert {row["episode_id"] for row in read_jsonl(out / "snapshots.jsonl")} == set(planned[:2])
    # The run summary says the deadline stopped the run, and how many planned
    # episodes were not played; nothing was judged.
    receipt = json.loads(cut["stdout"])["run_summary"]
    assert receipt["played"] == 2 and receipt["planned"] == 4
    assert receipt["deadline"] == {"seconds": float(DEADLINE), "not_played": 2}
    assert lineage_of(out)["receipt"] == receipt
    assert cut["judge"].pages == [] and not (out / "report.json").exists()
    said = cut["stderr"]
    assert f"the {DEADLINE}s limit from --deadline-seconds passed" in said
    assert "It didn't play 2 of the 4 planned conversations" in said
    assert f"evenwhen run --resume --out-dir {out}" in said
    assert "nothing was judged" in said
    # The call that returned after the run stopped is in no call log.
    logged = [row["output"] for row in read_jsonl(out / "call_logs" / "counterpart.jsonl")]
    assert len(logged) == 6 and not any(CONVERSATIONS[2][0] in one for one in logged)
    # It is a run like any other: verify passes, cost reads it, judge judges it.
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED
    assert command(tmp_path, ["cost", str(out), "--rate", "scripted-customer=0.2,0.02,0.9"]
                 )["code"] == 0
    judged = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                              str(out), "--brief-check-model", "none", "--second-pass-model", "none", "--max-parallelism", "1"])
    assert desk.concluded(judged), judged["stderr"]
    report = desk.report(out)
    assert len(report["conversations"]) == 2
    assert report["run_summary"]["deadline"] == {"seconds": float(DEADLINE), "not_played": 2}
    rendered = (out / "report.md").read_text()
    assert "2 of the 4 planned conversations were played." in rendered
    assert "The run's deadline passed first" in rendered
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED


def test_a_run_says_its_pace_once_it_is_known(tmp_path):
    played = play(tmp_path, desk.runs_of(tmp_path) / "paced")
    assert desk.concluded(played), played["stderr"]
    paced = [line for line in played["stderr"].splitlines() if line.startswith("pace: ")]
    assert len(paced) == 1
    assert paced[0].startswith("pace: 3 of 4 conversations finished in ")
    assert "Playing 1 at a time (--max-parallelism), the run finishes playing about " in paced[0]
    assert paced[0].endswith("within its deadline of 30m00s (--deadline-seconds 1800). Judging "
                             "takes extra time")


def test_a_call_that_returns_while_the_run_stops_is_logged_and_its_episode_not_played(
        tmp_path, monkeypatch):
    """The third episode's call returns after the deadline, while the run
    waits for the calls in flight: the call is logged, and the episode, which
    ends at its next turn, is not played and leaves nothing behind."""
    monkeypatch.setattr(cli, "STOP_GRACE_SECONDS", 3.0)
    out = desk.runs_of(tmp_path) / "late"
    customer = Held(hold=CONVERSATIONS[2][0], returns_while_stopping=True)
    cut = stopped_by_its_deadline(tmp_path, out, customer=customer)
    assert cut["code"] == 1
    assert json.loads(cut["stdout"])["run_summary"]["deadline"] == {"seconds": float(DEADLINE),
                                                                "not_played": 2}
    logged = [row["output"] for row in read_jsonl(out / "call_logs" / "counterpart.jsonl")]
    assert len(logged) == 7 and CONVERSATIONS[2][0] in logged[-1]
    planned = [row["episode"] for row in read_jsonl(out / "planned_episodes.jsonl")]
    kept = {path.name.split("__")[0] for path in (out / "snapshots").glob("*.jsonl")}
    assert kept == set(planned[:2])
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED
    resumed = resume(tmp_path, out, customer=Customer(CONVERSATIONS[2:]))
    assert desk.concluded(resumed), resumed["stderr"]
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 4
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED
    # The third episode is played again as an attempt of its own, so no call
    # of it shares a unit with the call the deadline stopped.
    units = [row["unit_id"] for row in read_jsonl(out / "call_logs" / "counterpart.jsonl")]
    assert len(set(units)) == len(units)
    assert any(unit.startswith(f"{planned[2]}__attempt_2:") for unit in units)
    health = command(tmp_path, ["health", str(out)])
    assert desk.concluded(health), health["stderr"]
    counterpart = json.loads((out / "call_health.json").read_text())
    assert '"retry_rate"' in json.dumps(counterpart)
    assert all(metric["value"] == 0 for component in counterpart["stages"]
               for metric in component["metrics"] if metric["name"] == "retry_rate")


def test_a_deadline_that_passes_while_the_run_judges_stops_the_judging(tmp_path):
    """The pages in flight when the deadline passes are answered and kept, none is asked
    after it, and judging again asks only the rest."""
    out = desk.runs_of(tmp_path) / "judging"
    late = Late(time.monotonic() + float(DEADLINE) + 0.3)
    played = play(tmp_path, out, "--deadline-seconds", DEADLINE, the_judge=late)
    assert played["code"] == 1
    assert 1 <= len(late.pages) < len(desk.judge().script)
    assert "passed during judging, and judging stopped there" in (
        played["stderr"])
    assert f"--run {out}` finishes the judging" in played["stderr"]
    assert not [path.name for path in out.glob("report.*")]
    assert len(json.loads((out / "answers.json").read_text())["answers"]) == len(late.pages)
    receipt = lineage_of(out)["receipt"]
    assert receipt["played"] == 4 and "deadline" not in receipt
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED
    the_judge = desk.judge()
    judged = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run", str(out),
                              "--brief-check-model", "none", "--second-pass-model", "none", "--max-parallelism", "1"],
                   the_judge=the_judge)
    assert desk.concluded(judged), judged["stderr"]
    assert len(desk.report(out)["conversations"]) == 4
    assert not set(late.pages) & set(the_judge.pages)


def test_a_page_in_flight_at_the_deadline_is_not_waited_for_past_the_grace(tmp_path):
    """The judge never answers its second page: the judging stops within the
    grace of the deadline, and the answer it gave before is kept."""
    out = desk.runs_of(tmp_path) / "stuck"
    stuck = Stuck()
    started = time.monotonic()
    try:
        played = play(tmp_path, out, "--deadline-seconds", DEADLINE, the_judge=stuck)
    finally:
        stuck.release.set()
    assert played["code"] == 1
    assert time.monotonic() - started < float(DEADLINE) + 3
    assert "passed during judging" in played["stderr"]
    assert len(json.loads((out / "answers.json").read_text())["answers"]) == 1
    assert not [path.name for path in out.glob("report.*")]
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED


def test_a_resume_with_nothing_left_to_play_says_how_to_judge_the_run(tmp_path):
    out = desk.runs_of(tmp_path) / "unjudged"
    desk.run(tmp_path, out, package_dir=package_of(tmp_path), extra=("--no-judge",))
    again = resume(tmp_path, out)
    assert desk.concluded(again)
    assert (f"The run isn't judged: `evenwhen judge --package {package_of(tmp_path)} "
            f"--run {out}` judges it. Nothing was spent") in again["stderr"]
