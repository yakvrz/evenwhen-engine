"""A recorded run carried into a directory of its own and judged there under the engine and
the package as they stand, playing nothing: a recording of another schema and what the
recording lacks refused by name, the pass resumed without paying twice, and priced from what
the recording's calls measured."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest

import order_desk_run as desk
from evenwhen.core.contracts import EPISODE_SCHEMA, REPORT_SCHEMA
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import carried
from evenwhen.jobs.direct_clients import DirectClients
from evenwhen.package.call_record import calls_run
from evenwhen.package.loader import load
from evenwhen.runs.lineage import judging_of
from scripted_models import judged_by


def _elsewhere(run: Path) -> None:
    """``run`` recorded under another package, kept elsewhere."""
    lineage = json.loads((run / "lineage.json").read_text())
    lineage["package"] = {**lineage["package"], "path": "/elsewhere", "sha256": "0" * 64}
    (run / "lineage.json").write_text(json.dumps(lineage))


def _tree(root: Path) -> dict[str, str]:
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


@pytest.fixture
def recorded(tmp_path):
    """The scripted order desk's four episodes, recorded under another package, and the
    directory they are carried into."""
    out = desk.runs_of(tmp_path) / "recorded"
    ran = desk.run(tmp_path, out)
    _elsewhere(out)
    return {**ran, "out": out, "into": tmp_path / "elsewhere" / "carried", "tmp_path": tmp_path}


def _judged(recorded: dict, *extra: str) -> tuple[Any, str, str]:
    """``judge --into`` of the recording with the scripted judge."""
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said), \
            pytest.MonkeyPatch.context() as patched:
        patched.setenv("EVENWHEN_MODEL_RATES", "scripted-judge=1,0.1,2")
        patched.setattr(DirectClients, "text",
                        judged_by(lambda args, model, role: recorded["judge"]))
        code = desk.exited(["judge", "--package", str(recorded["package"]),
                            "--run", str(recorded["out"]),
                            *(("--into", str(recorded["into"])) if recorded["into"] else ()),
                            "--judge-model", "scripted-judge", *extra,
                            *(desk.MAX_COST if "--estimate" not in extra else ()),
                            *desk.profiled(recorded["tmp_path"],
                                           judge={"reasoning_effort": "none"})])
    return code, printed.getvalue(), said.getvalue()


def test_the_estimate_of_a_recording_carried_costs_its_judging_alone(recorded):
    """Its conversations were played by the run that recorded them, so only judging costs."""
    code, printed, said = _judged(recorded, "--estimate", "--json")
    assert code in (0, None), said
    estimate = json.loads(printed.splitlines()[-1])["estimate"]
    assert "price" not in estimate and "playing" not in estimate
    assert estimate["judging"]["calls"] > 0


def test_a_recording_is_judged_under_the_engine_as_it_stands_and_left_untouched(recorded):
    before = _tree(recorded["out"])
    code, printed, said = _judged(recorded)
    assert code in (0, None), said
    assert _tree(recorded["out"]) == before
    into = recorded["into"]
    report = json.loads((into / "report.json").read_text())
    assert report["schema"] == REPORT_SCHEMA
    assert report["package"]["sha256"] == load(recorded["package"]).sha256()
    assert len(report["conversations"]) == 4
    lineage = json.loads((into / "lineage.json").read_text())
    assert lineage["carried"]["from"] == str(recorded["out"].resolve())
    assert lineage["carried"]["run_id"] == json.loads(
        (recorded["out"] / "lineage.json").read_text())["run_id"]
    # The conversations were played on the run they were copied from, and the report says so.
    assert "so the model cost doesn't include playing them" in (into / "report.md").read_text()
    # Its judging names the engine's commit and the package it was judged under.
    judged = judging_of(lineage, report)
    assert judged["package_sha256"] == report["package"]["sha256"]
    assert judged["code_revision"]["vcs"] in ("git", "unavailable")
    assert lineage["run_id"] != json.loads(
        (recorded["out"] / "lineage.json").read_text())["run_id"]
    for command in (["verify", str(into)],
                    ["recheck", str(into), "--package", str(recorded["package"])]):
        with contextlib.redirect_stdout(io.StringIO()):
            assert desk.exited(command) in (0, None)
    shown = desk.printed(["show", str(into), "--json"])
    assert json.loads(shown)["not_decided"] == report["not_decided"]


def test_a_recording_of_another_schema_is_refused_before_anything_is_written(recorded):
    episodes = recorded["out"] / "episodes.jsonl"
    rows = [{**json.loads(line), "schema": "evenwhen.episode.v0"}
            for line in episodes.read_text().splitlines()]
    episodes.write_text("".join(json.dumps(row) + "\n" for row in rows))
    code, _, said = _judged(recorded)
    assert code not in (0, None)
    assert ("is of schema 'evenwhen.episode.v0', and this version of Evenwhen reads "
            f"{EPISODE_SCHEMA}") in said
    assert not (recorded["into"] / "report.json").exists()


def test_a_carried_judging_says_what_the_load_notes_once(recorded):
    code, _, said = _judged(recorded)
    assert code in (0, None), said
    notes = [line for line in said.splitlines() if line.startswith(("note: ", "warning: "))]
    assert notes and len(notes) == len(set(notes))


def test_carrying_again_resumes_and_asks_nothing_answered(recorded):
    _judged(recorded)
    asked = len(recorded["judge"].pages)
    code, _, said = _judged(recorded)
    assert code in (0, None), said
    assert len(recorded["judge"].pages) == asked


def _says_of_a_larger_run(run: Path) -> None:
    """``run`` holding a part of a larger run, its lineage the larger run's."""
    lineage = json.loads((run / "lineage.json").read_text())
    lineage["receipt"] = {**lineage["receipt"], "requested": 40, "planned": 40, "played": 40,
                          "faults": [{"episode": "not in this part", "scenario": "s",
                                      "where": "w", "error": "e"}],
                          "deadline": {"seconds": 60, "not_played": 30}}
    (run / "lineage.json").write_text(json.dumps(lineage))


def test_a_part_of_a_run_split_off_with_its_lineage_says_what_this_run_holds_and_judged(recorded):
    """Its files hold four episodes and its lineage's run summary speaks of forty: a pass of it
    says all four planned were judged."""
    _says_of_a_larger_run(recorded["out"])
    (recorded["out"] / "planned_episodes.jsonl").unlink()
    code, _, said = _judged(recorded)
    assert code in (0, None), said
    report = json.loads((recorded["into"] / "report.json").read_text())
    receipt = report["run_summary"]
    assert (receipt["requested"], receipt["planned"], receipt["played"]) == (4, 4, 4)
    assert receipt["faults"] == [] and "deadline" not in receipt
    assert not [one for one in report["not_decided"] if "not played" in one["why"]]
    rendered = (recorded["into"] / "report.md").read_text()
    assert "| Conversations | 4 on this version," in rendered
    assert "planned conversations were played" not in rendered and "deadline" not in rendered


def test_part_of_a_recording_taken_with_episodes_says_what_this_run_holds(recorded):
    _says_of_a_larger_run(recorded["out"])
    assert carried.carry(recorded["out"], recorded["into"], episodes=2)
    receipt = json.loads((recorded["into"] / "lineage.json").read_text())["receipt"]
    assert (receipt["requested"], receipt["planned"], receipt["played"]) == (2, 2, 2)
    assert receipt["faults"] == [] and "deadline" not in receipt


def test_a_recording_short_of_what_it_planned_keeps_its_plan_and_names_what_was_not_played(
        recorded):
    """Its plan is in its files, so the two it did not play stand as not decided."""
    planned = recorded["out"] / "planned_episodes.jsonl"
    rows = [json.loads(line) for line in planned.read_text().splitlines()]
    more = [{**rows[0], "episode": name} for name in ("never", "nor-this")]
    planned.write_text("".join(json.dumps(row) + "\n" for row in [*rows, *more]))
    lineage = json.loads((recorded["out"] / "lineage.json").read_text())
    lineage["receipt"] = {**lineage["receipt"], "requested": 7, "planned": 6, "played": 4,
                          "deadline": {"seconds": 60, "not_played": 2}}
    (recorded["out"] / "lineage.json").write_text(json.dumps(lineage))
    code, _, said = _judged(recorded)
    assert code in (0, None), said
    report = json.loads((recorded["into"] / "report.json").read_text())
    receipt = report["run_summary"]
    assert (receipt["requested"], receipt["planned"], receipt["played"]) == (7, 6, 4)
    assert receipt["deadline"] == {"seconds": 60, "not_played": 2}
    assert {one["conversation_id"] for one in report["not_decided"] if "not played" in one["why"]} == {
        "never", "nor-this"}


def test_what_a_recording_lacks_is_named_and_refused_before_anything_is_written():
    told = {"sender": "agent", "status": "accepted", "instructions": "Be kind.", "tools": []}
    failed = {"sender": "agent", "status": "rejected"}
    assert carried.missing([{"turns": [told, failed]}], ["keeps_its_instructions"]) is None
    assert carried.missing([{"turns": [failed]}], ["keeps_its_instructions"]) is None
    assert carried.missing([{"turns": [{**failed, "status": "accepted"}]}], []) is None
    said = carried.missing([{"turns": [{"sender": "agent", "status": "accepted",
                                        "instructions": "Be kind."}]}],
                           ["keeps_its_instructions"])
    assert "doesn't have tools on 1 of its 1 conversation" in said.statement
    assert "keeps_its_instructions" in said.statement and "--requirements" in said.cli_text
    assert "--" not in said.statement


def test_a_spoken_episodes_recording_stays_in_the_record_of_the_sources_calls(recorded):
    """The carry copies no recording, so one the source's folder doesn't hold doesn't stop it;
    the carried run's calls are named by the source's identifier."""
    rows = [json.loads(line) for line in
            (recorded["out"] / "episodes.jsonl").read_text().splitlines()]
    rows[0]["speech"] = {"recordings": {"agent": {"path": "recordings/elsewhere.agent.wav"}}}
    rows[0]["schema"] = EPISODE_SCHEMA
    (recorded["out"] / "episodes.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows))
    assert carried.carry(recorded["out"], recorded["into"])
    assert not (recorded["into"] / "recordings").exists()
    source_id = json.loads((recorded["out"] / "lineage.json").read_text())["run_id"]
    assert calls_run(recorded["into"]) == source_id


def test_a_run_played_without_judging_asks_no_judging_model_and_is_judged_after(tmp_path):
    out = desk.runs_of(tmp_path) / "played"
    ran = desk.run(tmp_path, out, extra=("--no-judge",))
    assert ran["judge"].pages == []
    assert sorted(path.name for path in (out / "call_logs").iterdir()) == [
        "agent.jsonl", "simulated_user.jsonl"]
    assert not (out / "report.json").exists()
    code, _, said = _judged({**ran, "out": out, "into": tmp_path / "elsewhere" / "carried",
                             "tmp_path": tmp_path})
    assert code in (0, None), said
    assert ran["judge"].pages
    assert len(json.loads((tmp_path / "elsewhere" / "carried" / "report.json").read_text())[
        "conversations"]) == 4


def test_a_short_snapshot_file_is_refused(recorded):
    path = recorded["out"] / "snapshots.jsonl"
    path.write_text("".join(path.read_text().splitlines(keepends=True)[1:]))
    with pytest.raises(RefusedValue, match="snapshot"):
        carried.carry(recorded["out"], recorded["into"])


def test_a_carried_run_is_priced_from_what_the_recordings_calls_measured(recorded):
    rows = [json.loads(line) for line in
            (recorded["out"] / "call_logs" / "judge.jsonl").read_text().splitlines()]
    for row in rows:
        row["latency_ms"] = 3000
    (recorded["out"] / "call_logs" / "judge.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows))
    code, printed, said = _judged(recorded, "--estimate", "--json", "--max-parallelism", "2")
    assert code in (0, None), said
    estimate = json.loads(printed)["estimate"]
    assert "measured on this package at this model" in estimate["judging"]["token_prior_basis"]
    assert estimate["judging"]["seconds_a_call"] == 3.0
    assert estimate["wall_clock"] == {
        "at_once": 2, "seconds": round(estimate["judging"]["calls"] * 3.0 / 2)}
