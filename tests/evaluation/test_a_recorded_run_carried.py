"""A recorded run under older schemas, carried into a directory of its own and
judged there under the engine and the package as they stand, playing nothing;
what the recording lacks refused by name; the pass held to what its grant has
left, resumed without paying twice, and priced from what the recording's calls
measured."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import order_desk_run as desk
from evenwhen.cli.printed import PRINTED
from evenwhen.core.contracts import EPISODE_SCHEMA, REPORT_SCHEMA, tool_written
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import carried
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.judge_interface import SpendLimit
from evenwhen.evaluation.judging import JudgingSettings, judge_run
from evenwhen.evaluation.judging_stopped import SpendReached
from evenwhen.evaluation.logged_provider import SpendStop
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.jobs.direct_clients import DirectClients
from evenwhen.package.call_record import calls_run
from evenwhen.package.loader import load
from evenwhen.runs.lineage import judging_of
from scripted_models import judged_by


def _aged(run: Path) -> None:
    """``run`` as an older engine left it: its lineage, rows and snapshots under
    older schemas, its package another's, and its report of another schema."""
    lineage = json.loads((run / "lineage.json").read_text())
    lineage["schema"] = "benchwright.lineage.v14"
    lineage["package"] = {**lineage["package"], "path": "/elsewhere", "sha256": "0" * 64}
    (run / "lineage.json").write_text(json.dumps(lineage))
    for name, schema in (("episodes.jsonl", "benchwright.episode.v32"),
                         ("snapshots.jsonl", "benchwright.snapshot.v1"),
                         ("planned_episodes.jsonl", "benchwright.planned_episode.v9")):
        rows = [{**json.loads(line), "schema": schema}
                for line in (run / name).read_text().splitlines()]
        (run / name).write_text("".join(json.dumps(row) + "\n" for row in rows))
    (run / "report.json").write_text(json.dumps({"schema": "benchwright.report.v60",
                                                 "package": lineage["package"]}))


def _tree(root: Path) -> dict[str, str]:
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


@pytest.fixture
def recorded(tmp_path):
    """The scripted order desk's four episodes, recorded under older schemas,
    and the directory they are carried into."""
    out = desk.runs_of(tmp_path) / "recorded"
    ran = desk.run(tmp_path, out)
    _aged(out)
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
                            "--judge-model", "scripted-judge", "--judge-reasoning-effort", "none",
                            "--brief-check-model", "none", "--second-pass-model", "none", *extra])
    return code, printed.getvalue(), said.getvalue()


def test_the_estimate_of_a_recording_carried_costs_its_judging_alone(recorded):
    """Its conversations were played by the run that recorded them, so only judging costs."""
    code, printed, said = _judged(recorded, "--estimate")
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
    assert lineage["carried"]["episode_schema"] == "benchwright.episode.v32"
    assert lineage["carried"]["run_id"] == json.loads(
        (recorded["out"] / "lineage.json").read_text())["run_id"]
    # Judging an existing conversation again: the replies were charged on the run that played
    # them, so its price is the rules judged, and it says so.
    assert report["charges"]["simulated_user_replies"] == 0
    assert report["charges"]["rules_judged"] > 0
    assert report["charges"]["price_usd"] == round(0.004 * report["charges"]["rules_judged"], 6)
    assert all(one["charge"]["carried"] for one in report["conversations"])
    assert "so the model cost doesn't include playing them" in (into / "report.md").read_text()
    # Its judging names the engine's commit and the package it was judged under.
    judged = judging_of(lineage, report)
    assert judged["package_sha256"] == report["package"]["sha256"]
    assert judged["code_revision"]["vcs"] in ("git", "unavailable")
    assert lineage["run_id"] != json.loads(
        (recorded["out"] / "lineage.json").read_text())["run_id"]
    for command in (["verify", str(into)],
                    ["recheck", str(into), "--package", str(recorded["package"])],
                    ["export", str(into), "--out", str(recorded["tmp_path"] / "record"),
                     "--package", str(recorded["package"])]):
        with contextlib.redirect_stdout(io.StringIO()):
            assert desk.exited(command) in (0, None)
    # Each charge follows by the rule its export carries, its judging alone. The recording here
    # was aged to name another package, which the check's other parts say.
    checked = subprocess.run([sys.executable, str(recorded["tmp_path"] / "record" / "check.py")],
                             capture_output=True, text=True)
    assert "  counts    FAILED" not in checked.stdout, checked.stdout
    assert "  counts    " in checked.stdout
    shown = desk.printed(["show", str(into), "--json"])
    assert json.loads(shown)["not_decided"] == report["not_decided"]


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


def test_part_of_a_recording_is_carried_and_nothing_else_is_written_over(recorded):
    code, _, said = _judged(recorded, "--conversations", "2")
    assert code in (0, None), said
    assert len(json.loads((recorded["into"] / "report.json").read_text())["conversations"]) == 2
    code, _, said = _judged(recorded)
    assert "already has something other than" in str(code) + said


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


TOOLS = [{"name": "get_order", "description": "Finds an order.",
          "parameters": [{"name": "order_id", "description": "Its number."}]},
         {"name": "ping", "description": "", "parameters": []}]


def test_a_turn_that_wrote_its_tools_into_its_instructions_has_them_parted():
    written = "\n\n".join(["Be kind.\n\nKeep to the policy.", *map(tool_written, TOOLS)])
    assert carried.told_apart(written, "here") == ("Be kind.\n\nKeep to the policy.", TOOLS)
    assert carried.told_apart(tool_written(TOOLS[0]), "here") == ("", TOOLS[:1])
    assert carried.told_apart(f"Be kind.\n\n\n{tool_written(TOOLS[1])}", "here") == (
        "Be kind.\n", TOOLS[1:])
    assert carried.told_apart("Be kind.", "here") == ("Be kind.", [])
    assert carried.told_apart("", "here") == ("", [])
    with pytest.raises(RefusedValue, match="here: a tool appears inside"):
        carried.told_apart("Tool get_order: Finds an order.\n\nBe kind.", "here")


def test_older_recordings_keep_their_tools_when_carried(recorded):
    rows = [json.loads(line) for line in
            (recorded["out"] / "episodes.jsonl").read_text().splitlines()]
    kept: list[dict[str, Any]] = []
    for row in rows:
        for turn in row["turns"]:
            if turn["sender"] == "agent" and turn.get("instructions") is not None:
                kept.append({"instructions": turn["instructions"], "tools": turn["tools"]})
                turn["instructions"] = "\n\n".join(
                    part for part in (turn["instructions"],
                                      *map(tool_written, turn.pop("tools"))) if part.strip())
    assert kept
    (recorded["out"] / "episodes.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows))
    assert carried.missing(carried.recorded_rows(recorded["out"]), ["told"]) is None
    assert carried.carry(recorded["out"], recorded["into"])
    parted = [{"instructions": turn["instructions"], "tools": turn["tools"]}
              for line in (recorded["into"] / "episodes.jsonl").read_text().splitlines()
              for turn in json.loads(line)["turns"]
              if turn["sender"] == "agent" and turn.get("instructions") is not None]
    assert parted == kept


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


def test_a_failed_attempt_says_whose_failure_only_where_the_recording_does(recorded):
    (recorded["out"] / "failed_to_run.jsonl").write_text(json.dumps(
        {"schema": "benchwright.failed_to_run.v3", "episode": "never",
         "attempts": [{"error": "it fell over"}]}) + "\n")
    assert carried.carry(recorded["out"], recorded["into"])
    [row] = [json.loads(line) for line in
             (recorded["into"] / "failed_to_run.jsonl").read_text().splitlines()]
    assert row["attempts"] == [{"charged_to": carried.NOT_RECORDED, "error": "it fell over"}]


def test_a_run_played_without_judging_asks_no_judging_model_and_is_judged_after(tmp_path):
    out = desk.runs_of(tmp_path) / "played"
    ran = desk.run(tmp_path, out, extra=("--no-judge",))
    assert ran["judge"].pages == []
    assert sorted(path.name for path in (out / "call_logs").iterdir()) == [
        "agent.jsonl", "counterpart.jsonl"]
    assert not (out / "report.json").exists()
    code, _, said = _judged({**ran, "out": out, "into": tmp_path / "elsewhere" / "carried"})
    assert code in (0, None), said
    assert ran["judge"].pages
    assert len(json.loads((tmp_path / "elsewhere" / "carried" / "report.json").read_text())[
        "conversations"]) == 4


def test_a_recording_that_holds_a_fault_and_does_not_say_so_declares_it_as_it_is_carried(
        recorded):
    before = _tree(recorded["out"])
    breaks = "cancels_only_an_order_still_processing"
    code, _, said = _judged(recorded, "--mutant-of", "desk-v0", "--breaks", breaks)
    assert code in (0, None), said
    assert _tree(recorded["out"]) == before
    lineage = json.loads((recorded["into"] / "lineage.json").read_text())
    assert lineage["config"]["agent"] == {"agent_version": "desk-v1",
                                          "mutant": {"of": "desk-v0", "breaks": [breaks]}}
    mutant = json.loads((recorded["into"] / "report.json").read_text())["mutant"]
    assert (mutant["agent_version"], mutant["of"], mutant["breaks"]) == ("desk-v1", "desk-v0", [breaks])
    assert mutant["flagged"]
    # The same command resumes; another declaration is another carry.
    code, _, said = _judged(recorded, "--mutant-of", "desk-v0", "--breaks", breaks)
    assert code in (0, None), said
    code, _, said = _judged(recorded)
    assert "already has something other than" in str(code) + said
    code, out, said = desk_calibrated(recorded)
    assert code in (0, None), said
    [fault] = json.loads(out)["judging_error"]["entries"][0]["mutation_score"]["faults"]
    assert (fault["agent_version"], fault["pairs"]) == ("desk-v1", 4)


def desk_calibrated(recorded: dict) -> tuple[Any, str, str]:
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = desk.exited(["calibrate", "--package", str(recorded["package"]),
                            "--run", str(recorded["into"]), "--json"])
    return code, printed.getvalue(), said.getvalue()


@pytest.mark.parametrize("extra, refused", [
    (("--mutant-of", "desk-v0"), "give both"),
    (("--breaks", "cancels_only_an_order_still_processing"), "give both"),
    (("--mutant-of", "desk-v1", "--breaks", "cancels_only_an_order_still_processing"),
     "is the same name as --agent-version"),
    (("--mutant-of", "desk-v0", "--breaks", "no_such_requirement"), "doesn't declare"),
])
def test_a_declaration_on_a_recording_is_refused_as_a_run_refuses_it(recorded, extra, refused):
    code, _, said = _judged(recorded, *extra)
    assert refused in str(code) + said
    assert not recorded["into"].exists()


def test_a_fault_is_declared_only_as_a_recording_is_carried_and_only_with_a_release(recorded):
    code, _, said = _judged({**recorded, "into": None}, "--mutant-of", "desk-v0", "--breaks", "x")
    assert "pass --into" in str(code) + said
    lineage = json.loads((recorded["out"] / "lineage.json").read_text())
    lineage["config"]["agent"].pop("agent_version")
    (recorded["out"] / "lineage.json").write_text(json.dumps(lineage))
    code, _, said = _judged(recorded, "--mutant-of", "desk-v0", "--breaks",
                            "cancels_only_an_order_still_processing")
    assert "carry a recording that names one" in str(code) + said


def test_a_recording_that_declares_another_mutant_is_carried_as_it_says(recorded):
    lineage = json.loads((recorded["out"] / "lineage.json").read_text())
    said_so = {"of": "desk-v0", "breaks": ["cancels_only_an_order_still_processing"]}
    lineage["config"]["agent"]["mutant"] = said_so
    (recorded["out"] / "lineage.json").write_text(json.dumps(lineage))
    with pytest.raises(RefusedValue, match="copy it as declared"):
        carried.carry(recorded["out"], recorded["into"], mutant={"of": "other", "breaks": ["x"]})
    assert carried.carry(recorded["out"], recorded["into"])
    assert json.loads((recorded["into"] / "lineage.json").read_text())["config"]["agent"][
        "mutant"] == said_so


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
    code, printed, said = _judged(recorded, "--estimate", "--max-parallelism", "2")
    assert code in (0, None), said
    estimate = json.loads(printed)["estimate"]
    assert "measured on this package at this model" in estimate["judging"]["token_prior_basis"]
    assert estimate["judging"]["seconds_a_call"] == 3.0
    assert estimate["wall_clock"] == {
        "at_once": 2, "seconds": round(estimate["judging"]["calls"] * 3.0 / 2)}


def test_no_call_starts_past_the_limit_allowing_for_those_in_flight():
    stop = SpendStop(1.0, {"judge": 0.4})
    stop.start("judge", 0.4)
    stop.start("judge", 0.4)
    with pytest.raises(SpendReached):
        stop.start("judge", 0.4)
    stop.finish("judge", 0.4, [{"model": "unpriced-model", "charge_usd": 0.1,
                                "input_tokens": 1, "output_tokens": 1}])
    assert stop.start("judge", 0.4) == 0.4
    with pytest.raises(SpendReached):
        stop.start("judge", 0.6)


def test_a_stage_whose_calls_cost_more_than_its_reserve_holds_what_they_cost_on_average():
    """A call is held at what its stage's calls have cost on average where that is more than
    its reserve: one dear call doesn't raise what every call in flight holds to its price."""
    stop = SpendStop(0.75, {})
    for charge in (0.3, 0.1):
        stop.finish("judge", stop.start("judge", 0.01),
                    [{"model": "unpriced-model", "charge_usd": charge, "input_tokens": 1,
                      "output_tokens": 1}])
    assert stop.start("judge", 0.01) == pytest.approx(0.2)
    assert stop.start("brief_check", 0.01) == 0.01
    with pytest.raises(SpendReached):
        stop.start("judge", 0.01)


def test_a_pass_stopped_by_its_spend_keeps_what_it_paid_for_and_resumes(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-judge=1000,1000,1000")
    out = desk.runs_of(tmp_path) / "played"
    ran = desk.run(tmp_path, out, extra=("--no-judge",))
    package = load(ran["package"])
    the_judge = desk.judge()
    with pytest.raises(SpendReached):
        judge_run(observer=PRINTED, package=package, run_dir=out,
                  settings=JudgingSettings(InProcessJudge(the_judge, at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package.path), spend=SpendLimit(0.6, {"judge": 0.11})))
    assert not (out / "report.json").exists()
    asked = list(the_judge.pages)
    assert asked
    again = desk.judge()
    written = judge_run(observer=PRINTED, package=package, run_dir=out,
                        settings=JudgingSettings(InProcessJudge(again, at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package.path)))
    assert written["conversations"]
    assert not set(asked) & set(again.pages)
