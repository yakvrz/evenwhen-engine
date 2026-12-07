"""``evenwhen export`` writes a judged run as a record that ``check.py``
checks with Python's standard library alone, in a fresh process with no
Evenwhen to import: a chat run, a spoken run, one whose agent calls a tool partway through what it
says, a run with a brief check and a run of truncated conversations each hold; a file changed, a
quote moved off the conversation or said to lie in another's turn, a verdict of code rewritten, an
answer of the audio judge unmarked, an outcome a truncated conversation set aside put back, a
truncated conversation said to have ended, a rule said to be judged again with no outcome, a
scenario's brief check counts rewritten, and a standard's fingerprint forged or missing, with the
manifest written again as a forger would, each fails, naming what does not hold. A folder that is
not empty is refused, and a run whose files do not verify. The record holds no call log."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import lab_command
import order_desk_run as desk
import test_judging_again as judging_again
import test_the_brief_check as brief_check
from deadline_run import package_of, price_and_shorten
from evenwhen.cli import record_check
from evenwhen.core.contracts import (
    AS_THIS_SCHEMA,
    EXPERIMENTAL,
    READABLE_REPORT_SCHEMAS,
    RENAMED_REPORT_FIELDS,
    REPORT_SCHEMA,
    WITH_METRIC_UNITS,
)
from evenwhen.runs.artifacts import EXPORT_SCHEMA
from test_a_conversation_cut_off import _cut_off
from test_a_spoken_run import Hearing, _judged_run


def _ran(argv: list) -> dict:
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = lab_command.main(argv)
        except SystemExit as exited:
            code = exited.code
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def _checked(folder: Path) -> dict:
    """``check.py`` run on ``folder`` in a fresh interpreter that imports
    nothing but the standard library: isolated (``-I``), with no site
    directory (``-S``), so no installed Evenwhen is reachable."""
    done = subprocess.run([sys.executable, "-I", "-S", str(folder / "check.py")],
                          capture_output=True, text=True, cwd=folder.parent, timeout=120)
    return {"code": done.returncode, "stdout": done.stdout, "stderr": done.stderr}


@pytest.fixture(scope="module")
def chat(tmp_path_factory) -> dict:
    """The scripted order desk, played, judged and exported."""
    tmp_path = tmp_path_factory.mktemp("export")
    out = desk.runs_of(tmp_path) / "judged"
    played = desk.run(tmp_path, out)
    exported = _ran(["export", str(out), "--out", str(tmp_path / "record"), "--package",
                     str(played["package"])])
    assert exported["code"] in (0, None), exported["stderr"]
    return {"run": out, "record": tmp_path / "record", "printed": exported["stdout"]}


def test_the_record_holds_no_call_log_and_its_manifest_lists_what_it_leaves_out(chat):
    """The record holds the judge's results, not the record of each model call: the manifest
    lists the run's call logs it leaves out, and no file of the record holds one."""
    record = chat["record"]
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    assert "run/call_logs" not in {str(path.parent.relative_to(record))
                                   for path in record.rglob("*") if path.is_file()}
    assert manifest["files_left_out"] and all(
        one.startswith("call_logs/") or one in ("answers.json", "prompts.jsonl")
        for one in manifest["files_left_out"])
    assert "call_logs/judge.jsonl" in manifest["files_left_out"]


def test_a_conversation_holding_the_simulated_users_reply_as_it_came_is_exported_without_it(
        chat, tmp_path):
    """A run whose conversations keep the simulated user's reply as it came on each turn, as an
    earlier schema of them does, is exported without it, and its record passes its check."""
    run = tmp_path / "run"
    shutil.copytree(chat["run"], run)
    episodes = run / "episodes.jsonl"
    rows = [json.loads(line) for line in episodes.read_text(encoding="utf-8").splitlines()]
    for row in rows:
        for turn in row["turns"]:
            if turn.get("sender") != "agent":
                turn["raw_output"] = json.dumps({"next": "continue", "message": turn.get("text")})
    episodes.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    lineage = json.loads((run / "lineage.json").read_text(encoding="utf-8"))
    for entry in lineage["artifacts"].values():
        if entry["path"] == "episodes.jsonl":
            entry["sha256"] = hashlib.sha256(episodes.read_bytes()).hexdigest()
    (run / "lineage.json").write_text(json.dumps(lineage), encoding="utf-8")
    exported = _ran(["export", str(run), "--out", str(tmp_path / "record")])
    assert exported["code"] in (0, None), exported["stderr"]
    assert "raw_output" not in (tmp_path / "record" / "run" / "episodes.jsonl").read_text(
        encoding="utf-8")
    assert _checked(tmp_path / "record")["code"] == 0


def test_ls_tells_the_copy_an_export_holds_from_the_run(chat):
    """The run an export holds keeps the run's id, so `ls` lists it as of
    the kind export, by the export's manifest beside it."""
    listed = _ran(["ls", "--root", str(chat["record"].parent), "--json"])
    assert listed["code"] in (0, None), listed["stderr"]
    assert {row["dir"]: row["kind"] for row in json.loads(listed["stdout"])} == {
        ".evenwhen/runs/order_desk/judged": "run", "record/run": "export"}
    table = _ran(["ls", "--root", str(chat["record"].parent)])["stdout"].splitlines()
    assert table[0].split()[:2] == ["name", "kind"]
    assert {line.split()[1] for line in table[1:]} == {"run", "export"}


def test_check_counts_each_flag_its_quote_or_omission(chat):
    """The record's check counts the flags a breach rests on, those that quote
    apart from those that find a breach by omission."""
    checked = _checked(_copy(chat, chat["record"].parent / "for-counting"))
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    assert ("for an omission and 0 flags on a moment the rule's code found had no quote to "
            "check") in checked["stdout"]


def _printed(checked: dict, name: str) -> str:
    """The line ``check.py`` printed for the check ``name``, without its name."""
    line = next(line for line in checked["stdout"].splitlines()
                if line.startswith(f"  {name} "))
    return line[len(f"  {name} "):].strip()


def test_a_run_with_no_brief_check_has_no_brief_check_answers_counted(chat):
    """The check says nothing of a brief check on a run played without one."""
    assert "brief_check" not in desk.report(chat["run"])
    checked = _checked(_copy(chat, chat["record"].parent / "without-a-brief-check"))
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    assert _printed(checked, "quotes").startswith("checked ")
    assert "brief check" not in checked["stdout"]


def _copy(chat: dict, tmp_path: Path) -> Path:
    copied = tmp_path / "record"
    shutil.copytree(chat["record"], copied)
    return copied


def _forged(record: Path, edit) -> dict:
    """``edit`` the report the record holds, and write the manifest again
    over it, as a forger would."""
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    path = record / manifest["report"]
    report = json.loads(path.read_text(encoding="utf-8"))
    edited = edit(report)
    path.write_text(json.dumps(report), encoding="utf-8")
    manifest["files"][manifest["report"]] = hashlib.sha256(path.read_bytes()).hexdigest()
    (record / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return edited


def _rows(report: dict):
    for episode in report["conversations"]:
        for row in episode["requirements"]:
            yield episode["conversation_id"], row


def test_a_chat_runs_record_holds_by_a_check_with_no_evenwhen(chat):
    record = chat["record"]
    assert {one.name for one in record.iterdir()} == {
        "README.md", "check.py", "quotes.py", "endings.py", "manifest.json", "package", "run"}
    assert (record / "package" / "requirements.py").is_file()
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["report"] == "run/report.json"
    assert all(at is not None for at in manifest["package"]["files"].values())
    sha = hashlib.sha256((record / "manifest.json").read_bytes()).hexdigest()
    assert f"manifest.json sha256 {sha}" in chat["printed"]
    checked = _checked(record)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    lines = checked["stdout"].splitlines()
    assert lines[0].startswith("check: all checks passed — ")
    for name in ("files", "run", "quotes", "code", "counts"):
        assert any(line.startswith(f"  {name} ") for line in lines), name
    assert "Whether each model's answer was right" in checked["stdout"]
    assert "python3 check.py" in (record / "README.md").read_text(encoding="utf-8")
    # The check writes nothing into the record, no compiled modules among them.
    assert not list(record.rglob("__pycache__"))


def test_a_changed_file_fails_naming_it(chat, tmp_path):
    record = _copy(chat, tmp_path)
    episodes = record / "run" / "episodes.jsonl"
    episodes.write_text(episodes.read_text(encoding="utf-8").replace("shipped", "shippen", 1),
                        encoding="utf-8")
    checked = _checked(record)
    assert checked["code"] == 1
    assert ("run/episodes.jsonl doesn't match its sha256 in the manifest: the file was changed"
            in checked["stdout"])


def test_a_file_changed_with_its_manifest_fails_against_the_runs_lineage(chat, tmp_path):
    record = _copy(chat, tmp_path)
    _forged(record, lambda report: report.update(package_name=report["package_name"]))
    snapshot = record / "run" / "package_snapshot.json"
    snapshot.write_text(snapshot.read_text(encoding="utf-8") + " ", encoding="utf-8")
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["run/package_snapshot.json"] = hashlib.sha256(
        snapshot.read_bytes()).hexdigest()
    (record / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    checked = _checked(record)
    assert checked["code"] == 1
    assert ("run/package_snapshot.json doesn't match the run's lineage"
            in checked["stdout"])


def test_a_quote_moved_off_the_conversation_fails_naming_it(chat, tmp_path):
    record = _copy(chat, tmp_path)

    def edit(report):
        for episode, row in _rows(report):
            for flag in row["flags"]:
                if "quote" in flag and flag.get("said_by") == "agent":
                    flag["quote"]["words"] = "We never said this to the customer."
                    return {"episode": episode, "requirement": row["requirement"]}
        raise AssertionError("the run holds no quote of a model's")

    edited = _forged(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert (f"- conversation {edited['episode']}, {edited['requirement']}: the quote 'We never said "
            "this to the customer.' isn't in the agent's turns") in checked["stdout"]
    assert "  quotes    FAILED" in checked["stdout"]


def test_whose_turn_a_quote_lies_in_rewritten_fails_naming_it(chat, tmp_path):
    """A quote of the desk's words said to lie in the customer's turns, as
    a forger would to set a breach aside, is caught: the customer never said them."""
    record = _copy(chat, tmp_path)

    def edit(report):
        for episode, row in _rows(report):
            for flag in row["flags"]:
                if flag.get("said_by") == "agent":
                    flag["said_by"] = "counterpart"
                    return {"episode": episode, "requirement": row["requirement"],
                            "words": flag["quote"]["words"]}
        raise AssertionError("the run holds no quote of the desk's words")

    edited = _forged(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert (f"- conversation {edited['episode']}, {edited['requirement']}: the quote "
            f"{edited['words']!r} isn't in the simulated user's turns") in checked["stdout"]
    assert "  quotes    FAILED" in checked["stdout"]


def test_a_verdict_of_code_rewritten_fails_naming_it(chat, tmp_path):
    record = _copy(chat, tmp_path)

    def edit(report):
        for episode, row in _rows(report):
            if row.get("decided_by") == "code" and row["outcome"] == "breach":
                row["outcome"] = "no breach"
                return {"episode": episode, "requirement": row["requirement"]}
        raise AssertionError("the run holds no breach code found")

    edited = _forged(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert (f"- conversation {edited['episode']}, {edited['requirement']}: code decided 'no breach', "
            "but it has a failed check, which should make it a flag") in checked["stdout"]


def test_the_scenarios_said_to_cover_a_requirement_follow_from_what_each_covers(
        chat, tmp_path):
    """A requirement's ``pressed_by`` rewritten to leave out a scenario that
    covers it, as a forger would, fails naming it."""
    record = _copy(chat, tmp_path)

    def unpressed(report):
        rollup = report["requirements"][0]
        rollup["covered_by"] = []
        return rollup["requirement"]

    name = _forged(record, unpressed)
    checked = _checked(record)
    assert checked["code"] == 1
    assert (f"{name}: the report says [] cover it, but its scenarios say "
            "['asks_to_cancel_a_shipped_order']") in checked["stdout"]


def test_a_record_of_an_earlier_report_schema_holds(chat, tmp_path):
    """A report of an earlier schema, read under its field names, holds."""
    record = _copy(chat, tmp_path)

    def edit(report):
        earlier = desk.as_written_earlier(report)
        report.clear()
        report.update(earlier, schema="evenwhen.report.v98",
                      charges={"text_episodes": 4, "calls": 0, "seconds": 0, "not_charged": 0})
        for episode in report["episodes"]:
            episode["charge"] = {"charged": True, "why": "it ended of its own accord, and was judged"}

    _forged(record, edit)
    checked = _checked(record)
    assert "  counts    the report's counts" in checked["stdout"], checked["stdout"]


def test_a_folder_that_is_not_empty_is_refused(chat, tmp_path):
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "kept.txt").write_text("mine", encoding="utf-8")
    refused = _ran(["export", str(chat["run"]), "--out", str(tmp_path / "taken")])
    assert refused["code"] == 1
    assert "isn't an empty folder" in refused["stderr"]
    assert sorted(path.name for path in (tmp_path / "taken").iterdir()) == ["kept.txt"]


def test_a_run_whose_files_do_not_verify_is_refused(chat, tmp_path):
    run = tmp_path / "run"
    shutil.copytree(chat["run"], run)
    report = run / "report.json"
    report.write_text(report.read_text(encoding="utf-8").replace("no breach", "breach", 1),
                      encoding="utf-8")
    refused = _ran(["export", str(run), "--out", str(tmp_path / "record")])
    assert refused["code"] == 1
    assert f"the files of {run} don't match its lineage" in refused["stderr"]
    assert not (tmp_path / "record").exists()


def test_a_tools_fingerprint_the_packages_does_not_cover_fails_naming_it(chat, tmp_path):
    record = _copy(chat, tmp_path)
    _forged(record, lambda report: report["package"]["tools"].update(cancel_order="0" * 64))
    checked = _checked(record)
    assert checked["code"] == 1
    assert ("the package sha256 in the report doesn't match the package's files, tools and adopted "
            "standards") in checked["stdout"]


def test_a_standards_fingerprint_the_packages_does_not_cover_fails_naming_it(chat, tmp_path):
    record = _copy(chat, tmp_path)
    forged = [{"name": "Confidentiality", "version": 2, "text_sha256": "0" * 64,
               "code_sha256": "0" * 64}]
    _forged(record, lambda report: report["package"].update(standards=forged))
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    manifest["package"]["standards"] = forged
    (record / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    checked = _checked(record)
    assert checked["code"] == 1
    assert ("the package sha256 in the report doesn't match the package's files, tools and adopted "
            "standards" in checked["stdout"])


def test_a_rule_of_a_standard_named_by_no_fingerprint_fails_naming_it(chat, tmp_path):
    record = _copy(chat, tmp_path)
    _forged(record, lambda report: report["requirements"][0].update(
        section="Confidentiality, version 2"))
    checked = _checked(record)
    assert checked["code"] == 1
    assert ("the report judges rules from Confidentiality, version 2, but has no sha256 for its "
            "code" in checked["stdout"])


def test_a_package_not_found_is_named_and_left_out(chat, tmp_path):
    exported = _ran(["export", str(chat["run"]), "--out", str(tmp_path / "record"),
                     "--package", str(tmp_path / "nowhere")])
    assert exported["code"] in (0, None), exported["stderr"]
    assert "left out " in exported["stderr"] and "requirements.py" in exported["stderr"]
    checked = _checked(tmp_path / "record")
    assert checked["code"] == 0, checked["stdout"]
    assert "this export includes none of the package's files" in checked["stdout"]
    assert "The package's code in " in checked["stdout"]


def test_a_spoken_runs_record_holds_and_a_span_moved_or_its_seconds_rewritten_fails(
        tmp_path, monkeypatch):
    ran, package_dir = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                   hearing=Hearing())
    assert desk.concluded(ran), ran["stderr"]
    record = tmp_path / "record"
    exported = _ran(["export", str(tmp_path / "run"), "--out", str(record), "--package",
                     str(package_dir)])
    assert exported["code"] in (0, None), exported["stderr"]
    assert len(list((record / "run" / "recordings").glob("*.wav"))) == 2
    checked = _checked(record)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    assert "whether the transcriber heard the recording correctly" in checked["stdout"]
    assert ("1 of them from the audio judge and each of those marked experimental, since "
            "Evenwhen has not measured how often the audio judge is right") in checked["stdout"]

    unmarked = _copy({"record": record}, tmp_path / "unmarked")

    def unmark(report):
        for episode, row in _rows(report):
            if row.pop("experimental", None):
                return {"episode": episode, "requirement": row["requirement"]}
        raise AssertionError("the run holds no answer of the audio judge's")

    taken = _forged(unmarked, unmark)
    checked = _checked(unmarked)
    assert checked["code"] == 1
    assert (f"- conversation {taken['episode']}, {taken['requirement']}: the audio judge gave this "
            "answer, but it isn't marked experimental") in checked["stdout"]


    def edit(report):
        for episode, row in _rows(report):
            for flag in row["flags"]:
                if flag.get("quote", {}).get("in") == "the recording":
                    flag["quote"]["from"] = flag["quote"]["to"] = 0.0
                    return {"episode": episode, "requirement": row["requirement"]}
        raise AssertionError("the run holds no quote of a recording")

    edited = _forged(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert (f"- conversation {edited['episode']}, {edited['requirement']}: the quote "
            in checked["stdout"])
    assert "isn't among the transcript's words from 0.0s to 0.0s" in checked["stdout"]


def test_a_spoken_turn_split_around_its_call_holds(tmp_path, monkeypatch):
    """The desk makes its call after the first word of its answer, and the record of the call
    holds by the check."""
    ran, package_dir = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                   hearing=Hearing(), calls_after=1)
    assert desk.concluded(ran), ran["stderr"]
    record = tmp_path / "record"
    exported = _ran(["export", str(tmp_path / "run"), "--out", str(record), "--package",
                     str(package_dir)])
    assert exported["code"] in (0, None), exported["stderr"]
    [row] = [json.loads(line) for line in
             (record / "run" / "episodes.jsonl").read_text(encoding="utf-8").splitlines()]
    [number] = [at for at, turn in enumerate(row["turns"], 1) if turn.get("calls")]
    assert row["turns"][number - 1]["text"] == "W4400 has shipped so it cannot be cancelled."
    checked = _checked(record)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]


@pytest.fixture(scope="module")
def cut(tmp_path_factory) -> dict:
    """The scripted order desk, every conversation truncated at the turn limit,
    played, judged and exported."""
    tmp_path = tmp_path_factory.mktemp("export-cut")
    out = desk.runs_of(tmp_path) / "cut"
    played = desk.run(tmp_path, out, customer=desk.Customer([(line,) for line in desk.CUT_OFF]),
                      the_judge=desk.cut_off_judge(), extra=("--max-turns", "2"))
    exported = _ran(["export", str(out), "--out", str(tmp_path / "record"), "--package",
                     str(played["package"])])
    assert exported["code"] in (0, None), exported["stderr"]
    return {"run": out, "record": tmp_path / "record", "printed": exported["stdout"]}


def test_a_record_of_conversations_cut_off_holds_judged_as_each_ended(cut, tmp_path):
    """Each conversation the turn limit truncated is judged on what came
    before the stop, and the check reads each as ``endings.py`` does."""
    checked = _checked(_copy(cut, tmp_path))
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]


def test_an_outcome_a_cut_off_set_aside_put_back_fails_naming_it(cut, tmp_path):
    """An outcome the rest of a truncated conversation might have changed,
    written back as what it came to before the stop, is caught: as the
    episode ended, it is not decided."""
    record = _copy(cut, tmp_path)

    def edit(report):
        for episode, row in _rows(report):
            if row.get("set_aside", {}).get("outcome") == "no breach":
                held = row.pop("set_aside")
                row.clear()
                row.update(held)
                report["not_decided"] = [one for one in report["not_decided"]
                                         if one.get("episode") != episode]
                return {"episode": episode, "requirement": row["requirement"]}
        raise AssertionError("the run holds no held outcome a truncated set aside")

    edited = _forged(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert (f"- conversation {edited['episode']}, {edited['requirement']}: the report says it has "
            "the answer 'no breach', but given how the conversation ended it should be undecided "
            "because the conversation was truncated") in checked["stdout"]
    assert "  counts    FAILED" in checked["stdout"]


def test_a_conversation_cut_off_said_to_have_ended_fails_naming_it(cut, tmp_path):
    record = _copy(cut, tmp_path)

    def edit(report):
        episode = report["conversations"][0]
        episode["truncated"] = None
        return episode["conversation_id"]

    name = _forged(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert (f"- conversation {name}: the report gives its truncation as None, but the run's "
            "record of how it ended says {'by': 'turn_limit', 'sender': None, 'at': None}"
            in checked["stdout"])


def _briefed(tmp_path, monkeypatch) -> Path:
    """The order desk, every conversation truncated at the turn limit, each
    brief read by the brief check as kept, left or untold, played, judged
    and exported: the record."""
    price_and_shorten(monkeypatch)
    out, ran, _reads = _cut_off(tmp_path, "briefed", "--brief-check-model", "scripted-judge",
                                "--brief-check-reasoning-effort", "none")
    assert desk.concluded(ran), ran["stderr"]
    exported = _ran(["export", str(out), "--out", str(tmp_path / "record"), "--package",
                     str(package_of(tmp_path))])
    assert exported["code"] in (0, None), exported["stderr"]
    return tmp_path / "record"


def test_a_record_of_a_run_with_a_brief_check_holds(tmp_path, monkeypatch):
    """A run whose briefs the brief check read holds by the check: each scenario's brief check
    answers follow from its conversations."""
    checked = _checked(_briefed(tmp_path, monkeypatch))
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]


def _departed(tmp_path, monkeypatch) -> tuple[Path, dict]:
    """The order desk, the brief check finding every counterpart departed
    from its brief, and on the fourth episode the departure keeping the
    conversation from the situation its brief is built around, played,
    judged and exported: the record, which holds by the check, and that
    episode as the report holds it."""
    price_and_shorten(monkeypatch)
    out, ran = brief_check._played(tmp_path, *brief_check.SCRIPTED,
                                   the_judge=brief_check._Departs(not_reached=(desk.FIRST[3],)))
    assert desk.concluded(ran), ran["stderr"]
    [untested] = [one for one in desk.report(out)["conversations"]
                  if (one.get("brief") or {}).get("reached") is False]
    record = tmp_path / "record"
    exported = _ran(["export", str(out), "--out", str(record), "--package",
                     str(package_of(tmp_path))])
    assert exported["code"] in (0, None), exported["stderr"]
    checked = _checked(_copy({"record": record}, tmp_path / "holds"))
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    return record, untested


def test_each_scenarios_brief_readings_and_episodes_not_tested_follow_from_its_episodes(
        tmp_path, monkeypatch):
    """Each scenario's roll-up counts how the brief check read its episodes
    and names the episodes it is not tested on, which the check recomputes
    from the episodes as the report does. Its counts rewritten, and, apart,
    the episode it is not tested on struck from it, as a forger would, are
    each caught."""
    record, untested = _departed(tmp_path, monkeypatch)

    def scenario_of(report):
        [scenario] = [one for one in report["scenarios"]
                      if one["scenario"] == untested["scenario"]]
        return scenario

    def recount(report):
        scenario = scenario_of(report)
        scenario["brief"].update(followed=scenario["brief"]["followed"] + 1,
                                 not_followed=scenario["brief"]["not_followed"] - 1)
        return scenario["scenario"]

    def strike(report):
        scenario = scenario_of(report)
        assert scenario["not_tested"] == [{"conversation_id": untested["conversation_id"],
                                           "quote": untested["brief"]["quote"]}]
        scenario["not_tested"] = []
        return scenario["scenario"]

    for edit, key in ((recount, "brief"), (strike, "not_tested")):
        forged = _copy({"record": record}, tmp_path / key)
        name = _forged(forged, edit)
        checked = _checked(forged)
        assert checked["code"] == 1, key
        assert (f"- scenario {name}: the report's {key} doesn't follow from its conversations"
                in checked["stdout"]), checked["stdout"]
        assert "  counts    FAILED" in checked["stdout"]


def test_a_rule_said_judged_again_with_no_outcome_fails_naming_it(tmp_path, monkeypatch):
    """A report that judged the run again, after the package changed, holds by the check. A rule
    added to what a conversation says was judged again, with no outcome on it, as a forger would,
    is caught."""
    price_and_shorten(monkeypatch)
    out = judging_again._judged(tmp_path)
    judging_again._reworded(package_of(tmp_path), judging_again.TELLS_PLAINLY)
    judging_again._again(tmp_path, out, desk.judge())
    record = tmp_path / "record"
    exported = _ran(["export", str(out / judging_again.BESIDE), "--out", str(record),
                     "--package", str(package_of(tmp_path))])
    assert exported["code"] in (0, None), exported["stderr"]
    checked = _checked(_copy({"record": record}, tmp_path / "holds"))
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    assert ("The reports from the run's earlier judging passes: they aren't in this "
            "export") in checked["stdout"]
    assert ("each rule re-judged on a conversation has an outcome on it and the last answer the "
            "report records for it") in (record / "README.md").read_text(encoding="utf-8")

    def edit(report):
        changed = report["conversations"][0]
        changed["re_judged"]["requirements"].append(
            {"requirement": "never_declared", "before": None})
        return changed["conversation_id"]

    episode = _forged(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert (f"- conversation {episode}: the report says it re-judged never_declared, but has no "
            "outcome for it") in checked["stdout"]
    assert "  counts    FAILED" in checked["stdout"]


def test_check_py_reads_the_report_evenwhen_writes():
    """``check.py`` reads the report schemas Evenwhen reads: a change to them is a change to it,
    decided here."""
    assert record_check.REPORT_SCHEMA == REPORT_SCHEMA
    assert record_check.EXPERIMENTAL == EXPERIMENTAL
    assert record_check.EXPORT_SCHEMA == EXPORT_SCHEMA
    assert record_check.READABLE_REPORT_SCHEMAS == READABLE_REPORT_SCHEMAS
    assert record_check.AS_THIS_SCHEMA == AS_THIS_SCHEMA
    assert record_check.WITH_METRIC_UNITS == WITH_METRIC_UNITS
    assert record_check.RENAMED_REPORT_FIELDS == RENAMED_REPORT_FIELDS


def _kept_by_the_record_alone(run: Path, kept: Path) -> None:
    """The run as it stands where its recordings are kept only in the record of its calls: each
    track moved under ``kept``, and the run's lineage recording none."""
    shutil.move(run / "recordings", kept / "recordings")
    held = json.loads((run / "lineage.json").read_text(encoding="utf-8"))
    held["artifacts"] = {name: entry for name, entry in held["artifacts"].items()
                         if not str(entry.get("path")).startswith("recordings/")}
    (run / "lineage.json").write_text(json.dumps(held), encoding="utf-8")


def test_a_spoken_run_whose_recordings_only_the_record_keeps_verifies_and_exports_without_them(
        tmp_path, monkeypatch):
    ran, package_dir = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                   hearing=Hearing())
    assert desk.concluded(ran), ran["stderr"]
    run, kept = tmp_path / "run", tmp_path / "kept"
    kept.mkdir()
    _kept_by_the_record_alone(run, kept)
    verified = _ran(["verify", str(run)])
    assert verified["code"] in (0, None), verified["stdout"] + verified["stderr"]
    record = tmp_path / "record"
    exported = _ran(["export", str(run), "--out", str(record), "--package", str(package_dir)])
    assert exported["code"] in (0, None), exported["stderr"]
    assert not (record / "run" / "recordings").exists()
    readme = (record / "README.md").read_text(encoding="utf-8")
    assert "run/recordings/" not in readme and "here to listen to" not in readme
    checked = _checked(record)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
