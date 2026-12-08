"""``run --resume``: a run its deadline stopped, resumed, plays only
the episodes left and ends as one record, as a run played in one go
would, under the package, code, models and flags that played it
(``deadline_run.py``)."""
from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest

import order_desk_run as desk
from deadline_run import (
    Interrupted,
    Reasoned,
    Routed,
    command,
    lineage_of,
    package_of,
    price_and_shorten,
    resume,
    stopped_by_its_deadline,
)
from evenwhen.core.data import read_jsonl
from evenwhen.evaluation.estimate_interface import RunToEstimate
from evenwhen.jobs import play as play_job
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import code_revision, verification
from order_desk_run import CONVERSATIONS, Customer


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


def test_resume_plays_the_episodes_left_and_ends_as_one_run_played_in_one_go(tmp_path):
    out = desk.runs_of(tmp_path) / "resumed"
    stopped_by_its_deadline(tmp_path, out)
    before = lineage_of(out)
    estimated = resume(tmp_path, out, "--estimate", "--json")
    assert desk.concluded(estimated), estimated["stderr"]
    estimate = json.loads(estimated["stdout"])["estimate"]
    # The episodes left, played and judged; and the judging of the two the
    # run holds, which it is judged with once the rest are played.
    assert estimate["conversations"] == 2 and estimate["playing"]["conversations"] == 2
    assert estimate["played"]["conversations"] == 2 and estimate["played"]["judging"]["calls"] > 0
    assert lineage_of(out) == before

    # The pass its deadline stopped recorded no estimate; the resumed pass,
    # judged whole, records the judging of the episodes left and of those
    # played.
    assert not (out / run_artifacts.PASS_ESTIMATES).exists()
    left = Customer(CONVERSATIONS[2:])
    resumed = resume(tmp_path, out, customer=left)
    assert desk.concluded(resumed), resumed["stderr"]
    assert left.draws == []
    [line] = read_jsonl(out / run_artifacts.PASS_ESTIMATES)
    assert line["stages"]["judge"]["usd_projected"] == pytest.approx(
        estimate["judging"]["usd"] + estimate["played"]["judging"]["usd"], abs=2e-6)
    whole = desk.run(tmp_path, desk.runs_of(tmp_path) / "whole", package_dir=package_of(tmp_path))
    rows = list(read_jsonl(out / "episodes.jsonl"))
    # The same episodes, each the same conversation; the file holds them in
    # the order they finished.
    assert sorted((row["episode"], row["turns"][0]["text"]) for row in rows) == sorted(
        (row["episode"], row["turns"][0]["text"])
        for row in read_jsonl(whole["printed"]["run_dir"] + "/episodes.jsonl"))
    after = lineage_of(out)
    assert after["run_id"] == before["run_id"] and after["config"] == before["config"]
    assert after["receipt"] == whole["printed"]["run_summary"]
    assert "deadline" not in after["receipt"]
    assert all(one["starting_state_sha256"] for one in after["played"]["episodes"])
    assert desk.outcomes(desk.report(out)) == desk.outcomes(desk.report(Path(
        whole["printed"]["run_dir"])))
    summary = json.loads((out / "episodes_summary.json").read_text())
    assert summary["episodes"] == 4
    assert summary["simulated_user"]["turns"] == json.loads(
        (Path(whole["printed"]["run_dir"]) / "episodes_summary.json").read_text()
    )["simulated_user"]["turns"]
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED

    again = resume(tmp_path, out)
    assert desk.concluded(again)
    assert "so there's nothing left to play and the run is judged. Nothing was spent" in (
        again["stderr"])
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED


def _files(out):
    """Every file of the run, by its name and when it was written, apart
    from the lock a resume holds."""
    return sorted((path.name, path.stat().st_mtime_ns) for path in out.rglob("*")
                  if path.name != ".run.lock")


def test_resume_refuses_a_flag_that_changes_the_run_and_a_changed_package(tmp_path):
    out = desk.runs_of(tmp_path) / "refused"
    stopped_by_its_deadline(tmp_path, out)
    before = _files(out)
    turns = resume(tmp_path, out, "--max-turns", "6")
    assert turns["code"] != 0
    assert "--max-turns 6 isn't what it was played with, 32" in turns["stderr"]
    unjudged = resume(tmp_path, out, "--no-judge")
    assert "--no-judge would change it" in unjudged["stderr"]
    # A flag that names the value the run was played with is no change.
    same = resume(tmp_path, out, "--max-turns", "32", "--agent-version", "desk-v1", "--estimate", "--json")
    assert desk.concluded(same), same["stderr"]
    # The package's files have changed since the run was played.
    requirements = package_of(tmp_path) / "requirements.py"
    requirements.write_text(requirements.read_text() + "\n# edited\n")
    changed = resume(tmp_path, out)
    assert changed["code"] != 0
    assert "the package differs from what the run recorded: requirements.py" in (
        changed["stderr"])
    assert _files(out) == before


def test_a_run_whose_package_has_moved_resumes_under_it_where_package_names_it(tmp_path):
    """The directory a run recorded its package at holds no package once the
    package is moved: resumed without --package, the run is refused, naming
    the directory and --package; with --package naming where the package is
    now, under the same name, it resumes, the package the run played by its
    fingerprint."""
    out = desk.runs_of(tmp_path) / "moved"
    stopped_by_its_deadline(tmp_path, out)
    played_at = package_of(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    moved = played_at.rename(tmp_path / "elsewhere" / played_at.name)
    before = _files(out)
    unnamed = resume(tmp_path, out, "--estimate", "--json")
    assert unnamed["code"] != 0
    assert (f"was played under the package at {played_at.resolve()}, which isn't a "
            "directory. Pass --package naming the package") in unnamed["stderr"]
    assert _files(out) == before
    named = resume(tmp_path, out, "--package", str(moved), "--estimate", "--json")
    assert desk.concluded(named), named["stderr"]
    assert json.loads(named["stdout"])["estimate"]["conversations"] == 2


def test_an_interrupted_resume_leaves_the_earlier_pass_as_it_recorded_it(tmp_path):
    out = desk.runs_of(tmp_path) / "interrupted"
    stopped_by_its_deadline(tmp_path, out)
    with pytest.raises(KeyboardInterrupt):
        resume(tmp_path, out, customer=Interrupted(CONVERSATIONS[2:], drawn=2))
    # The calls the interrupted pass made stay in the log, paid for, after
    # the bytes the run recorded; nothing else of it is the run's.
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED
    [log] = [entry for entry in lineage_of(out)["artifacts"].values()
             if entry["path"] == "call_logs/simulated_user.jsonl"]
    assert (out / log["path"]).stat().st_size > log["bytes"]
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 2
    judged = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run", str(out),
                              "--max-parallelism", "1"])
    assert desk.concluded(judged), judged["stderr"]
    resumed = resume(tmp_path, out, customer=Customer(CONVERSATIONS[2:]))
    assert desk.concluded(resumed), resumed["stderr"]
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 4
    audit = verification.verify_run(out)
    assert audit["lineage"] == verification.VERIFIED
    assert not [edge for edge in audit["artifacts"] if edge.get("appended")]
    assert len(desk.report(out)["conversations"]) == 4


def test_resume_removes_the_reports_judged_before_it(tmp_path):
    out = desk.runs_of(tmp_path) / "stale"
    stopped_by_its_deadline(tmp_path, out, "--no-judge")
    judged = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run", str(out),
                              "--max-parallelism", "1"])
    assert desk.concluded(judged) and len(desk.report(out)["conversations"]) == 2
    # A report a pass judging part of the run set aside, kept as such a pass
    # keeps it, goes with the run's reports.
    kept = out / run_artifacts.set_aside_name(run_artifacts.REPORT,
                                              desk.report(out)["judgings"][-1]["judged_at"])
    kept.parent.mkdir()
    kept.write_bytes((out / run_artifacts.REPORT).read_bytes())
    resumed = resume(tmp_path, out, customer=Customer(CONVERSATIONS[2:]))
    assert desk.concluded(resumed), resumed["stderr"]
    assert not [path.name for path in out.glob("report.*")]
    assert not (out / run_artifacts.SET_ASIDE_DIR).exists()
    assert not [name for name in lineage_of(out)["artifacts"] if name.startswith("report")]
    assert (out / "answers.json").is_file()
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED
    the_judge = desk.judge()
    again = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run", str(out),
                             "--max-parallelism", "1"],
                  the_judge=the_judge)
    assert desk.concluded(again), again["stderr"]
    assert len(desk.report(out)["conversations"]) == 4
    # The pages of the two episodes judged before were answered beside the run.
    assert the_judge.pages and not any(CONVERSATIONS[0][0] in page for page in the_judge.pages)


def test_resume_refuses_another_route_to_the_counterpart_or_other_code(tmp_path):
    out = desk.runs_of(tmp_path) / "elsewhere"
    stopped_by_its_deadline(tmp_path, out, customer=Routed(hold=CONVERSATIONS[2][0]))
    routed = resume(tmp_path, out, "--estimate", "--json")
    assert routed["code"] != 0
    assert "called the simulated user's model through https://scripted.invalid/v1" in (
        routed["stderr"])
    same = resume(tmp_path, out, "--estimate", "--json", profile={"simulated_user": {"api_base_url": "https://scripted.invalid/v1"}})
    assert desk.concluded(same), same["stderr"]
    # Run from a source tree, another git revision is other code; whether the
    # working tree has changes is not compared.
    played = lineage_of(out)["code_revision"]
    other = {"vcs": "git", "git_sha": "0" * 40, "dirty": False}
    with mock.patch.object(code_revision, "capture_code_revision", lambda: other):
        moved = resume(tmp_path, out, "--estimate", "--json", profile={"simulated_user": {"api_base_url": "https://scripted.invalid/v1"}})
    assert moved["code"] != 0
    assert (f"was played by Evenwhen's source tree at {played['git_sha']}, and this is "
            f"its source tree at {'0' * 40}") in moved["stderr"]
    dirtied = {**played, "dirty": not played.get("dirty")}
    with mock.patch.object(code_revision, "capture_code_revision", lambda: dirtied):
        same = resume(tmp_path, out, "--estimate", "--json", profile={"simulated_user": {"api_base_url": "https://scripted.invalid/v1"}})
    assert desk.concluded(same), same["stderr"]


def test_installed_evenwhen_is_named_by_its_version_alone(tmp_path):
    """Evenwhen installed in a project's environment: the git revision
    found above it is the project's, and only its version names the code."""
    out = desk.runs_of(tmp_path) / "installed"

    def installed(version):
        return lambda: {"python": "3.12", "evenwhen": version, "code_dir": "site-packages"}

    with mock.patch.object(code_revision, "capture_environment", installed("1.4.0")):
        stopped_by_its_deadline(tmp_path, out)
    project = {"vcs": "git", "git_sha": "1" * 40, "dirty": True}
    with mock.patch.object(code_revision, "capture_environment", installed("1.4.0")), \
            mock.patch.object(code_revision, "capture_code_revision", lambda: project):
        same = resume(tmp_path, out, "--estimate", "--json")
    assert desk.concluded(same), same["stderr"]
    with mock.patch.object(code_revision, "capture_environment", installed("1.5.0")):
        upgraded = resume(tmp_path, out, "--estimate", "--json")
    assert upgraded["code"] != 0
    assert "was played by Evenwhen 1.4.0, and this is Evenwhen 1.5.0" in (
        upgraded["stderr"])


def _asked(priced: mock.Mock) -> RunToEstimate:
    """The estimate of a run that ``priced``, standing in for the request, was last built as."""
    return RunToEstimate(*priced.call_args.args, **priced.call_args.kwargs)


def test_resume_takes_back_the_counterparts_effort_and_a_run_recording_none_played_at_none(
        tmp_path):
    """A resumed run's counterpart reasons at the effort the run recorded,
    and a run whose counterpart's model records no effort played it without
    reasoning; another named on the command line is refused."""
    def resumed_at(out: Path) -> str:
        with mock.patch.object(play_job, "RunToEstimate",
                               wraps=play_job.RunToEstimate) as priced:
            estimated = resume(tmp_path, out, "--estimate", "--json")
        assert desk.concluded(estimated), estimated["stderr"]
        return _asked(priced).counterpart.reasoning_effort

    reasoned = desk.runs_of(tmp_path) / "reasoned"
    stopped_by_its_deadline(tmp_path, reasoned, customer=Reasoned(hold=CONVERSATIONS[2][0]))
    assert resumed_at(reasoned) == "medium"
    other = resume(tmp_path, reasoned, "--estimate", "--json",
                   profile={"simulated_user": {"reasoning_effort": "low"}})
    assert other["code"] != 0
    assert ("[simulated_user] reasoning_effort low isn't what it was played with, medium"
            in other["stderr"])

    recorded_none = desk.runs_of(tmp_path) / "recorded_none"
    stopped_by_its_deadline(tmp_path, recorded_none)
    assert "reasoning_effort" not in lineage_of(recorded_none)["config"]["simulated_user"]["provider"]
    assert resumed_at(recorded_none) == "none"
    other = resume(tmp_path, recorded_none, "--estimate", "--json",
                   profile={"simulated_user": {"reasoning_effort": "low"}})
    assert other["code"] != 0
    assert ("[simulated_user] reasoning_effort low isn't what it was played with, none"
            in other["stderr"])
