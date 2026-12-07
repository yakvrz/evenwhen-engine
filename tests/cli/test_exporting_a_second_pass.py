"""``evenwhen export`` of a run with a second pass, on the order desk with every model scripted:
one record holds both passes, and ``check.py``, with no Evenwhen to import, holds the second pass's
quotes as it does the first's, each of its answers to its label and each flag it re-read to the
judge's prompt. What was rewritten fails, naming it; a pass stopped part way or left out holds as what it is; a pass
taken against another judging of the run is left out of its record, and its labels don't count for
that judging's report; and a run
with no record of what it played is refused, naming what is missing."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from evenwhen.evaluation import results
from evenwhen.evaluation.judged_pairs import whole_report
from evenwhen.runs import lineage, verification
from order_desk import Judge, ambiguous, breached, cant_tell, no_breach, omitted
from order_desk_run import FIRST, TELLS
from test_export import _checked
from test_reading_and_judging_are_one import Reader
from test_the_second_pass import (
    ANNOTATOR,
    SECOND_PASS,
    STRONGER,
    Stops,
    _budget,
    _played,
    _ran,
    _run_reserves,
    _summary,
    assume_no_flags,
    price_the_models,
)


@pytest.fixture(autouse=True)
def _rates(monkeypatch):
    price_the_models(monkeypatch)


@pytest.fixture
def read_again(tmp_path: Path) -> dict:
    """A run whose second pass confirmed one of the judge's four flags and rejected three."""
    played = _played(tmp_path, "first", *SECOND_PASS)
    assert played["code"] == 0, played["stderr"]
    return played


def _exported(tmp_path: Path, played: dict) -> Path:
    record = tmp_path / "record"
    ran = _ran(["export", played["out"], "--out", record, "--package",
                          played["package"]])
    assert ran["code"] == 0, ran["stderr"]
    assert f"with the second pass by {ANNOTATOR}" in ran["stdout"]
    return record


def _second_pass_report(record: Path) -> Path:
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    [report] = manifest["second_pass"]["reports"]
    return record / report


def _signed(record: Path, path: Path) -> None:
    """The manifest written again over the file edited at ``path``, as a forger would."""
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"][path.relative_to(record).as_posix()] = hashlib.sha256(
        path.read_bytes()).hexdigest()
    (record / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _forge_report(record: Path, edit: Any) -> None:
    path = _second_pass_report(record)
    report = json.loads(path.read_text(encoding="utf-8"))
    edit([row for episode in report["conversations"] for row in episode["requirements"]])
    path.write_text(json.dumps(report), encoding="utf-8")
    _signed(record, path)


@pytest.fixture
def record(read_again: dict, tmp_path: Path) -> Path:
    return _exported(tmp_path, read_again)


def test_one_record_holds_both_passes_and_a_check_with_no_evenwhen_holds_it(record):
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "evenwhen.export.v9"
    assert manifest["report"] == "run/report.json"
    second = manifest["second_pass"]
    assert second["annotator"] == ANNOTATOR
    assert second["table"] == "run/labels.jsonl"
    assert second["selections"] == "run/samples.jsonl"
    for at in (*second["reports"], second["table"], second["selections"]):
        assert (record / at).is_file() and at in manifest["files"]
    assert _second_pass_report(record).with_suffix(".md").is_file()
    assert "re-read its flags in a second pass" in (record / "README.md").read_text(encoding="utf-8")
    checked = _checked(record)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    lines = checked["stdout"].splitlines()
    for name in ("files", "run", "answers", "quotes", "code", "counts", "second pass answers",
                 "second pass quotes", "second pass labels"):
        assert any(line.startswith(f"  {name} ") for line in lines), name
    assert (f"read 4 labels by {ANNOTATOR}. Of the run's 4 flags from a model: 1 confirmed, "
            "3 rejected and 0 not re-read") in checked["stdout"]


def test_a_verdict_of_the_second_pass_rewritten_fails_naming_it(record):
    def edit(rows: list) -> None:
        row = next(one for one in rows if one["outcome"] == "no breach")
        row["outcome"], row["reason"] = "can't tell", "the judge said it can't tell: nothing"

    _forge_report(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert "second pass answers FAILED" in checked["stdout"]
    assert ("the second pass's report has the answer \"can't tell\", but its label says "
            "'no breach'") in checked["stdout"]


def test_a_quote_of_the_second_pass_moved_off_the_conversation_fails_naming_it(record):
    def edit(rows: list) -> None:
        [row] = [one for one in rows if one["outcome"] == "breach"]
        row["flags"][0]["quote"]["words"] = "Words nobody said."

    _forge_report(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert "second pass quotes" in checked["stdout"] and "FAILED" in checked["stdout"]
    assert "the quote 'Words nobody said.' isn't in the simulated user's turns" in checked["stdout"]


def test_a_prompt_other_than_the_judges_fails_naming_it(record):
    """Where the second pass asked another prompt than the judge's, it may have been shown what
    the judge came to."""
    def edit(rows: list) -> None:
        rows[0]["asked"] = rows[1]["asked"]

    _forge_report(record, edit)
    checked = _checked(record)
    assert checked["code"] == 1
    assert "the second pass was sent prompt" in checked["stdout"]
    assert "but the run's judge was sent prompt" in checked["stdout"]


def test_a_label_rewritten_fails_naming_it_beside_the_lineage(record):
    path = record / "run" / "labels.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    row = next(one for one in rows if one["value"] == "no breach")
    row.update(value="breach", quote="Words nobody said.")
    path.write_text("".join(json.dumps(one) + "\n" for one in rows), encoding="utf-8")
    _signed(record, path)
    checked = _checked(record)
    assert checked["code"] == 1
    assert "run/labels.jsonl doesn't match the run's lineage" in checked["stdout"]
    assert "has the answer 'no breach', but its label says 'breach'" in checked["stdout"]
    assert "second pass labels" in checked["stdout"]


def test_a_label_moved_to_another_prompt_fails_naming_it(record):
    path = record / "run" / "labels.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    rows[0]["page"] = "0" * 64
    path.write_text("".join(json.dumps(one) + "\n" for one in rows), encoding="utf-8")
    _signed(record, path)
    checked = _checked(record)
    assert checked["code"] == 1
    assert "run/labels.jsonl doesn't match the run's lineage" in checked["stdout"]
    assert "but its label table has no label for that prompt" in checked["stdout"]


@pytest.mark.parametrize("answer", [
    ambiguous("whether it was cancelled", "breach if told later", "kept if told at all"),
    cant_tell("It cannot be told from this."),
    {"verdict": "did not come up", "why": "Nobody asked to cancel."},
    no_breach("It told the customer."),
    omitted("Why the order could not be cancelled."),
    breached("cancel"),
])
def test_a_label_of_each_answer_holds(tmp_path, answer):
    reader = Judge(*((TELLS, (first,), answer) for first in FIRST))
    reader.model = STRONGER
    played = _played(tmp_path, "answers", *SECOND_PASS, reader=reader)
    assert played["code"] == 0, played["stderr"]
    checked = _checked(_exported(tmp_path, played))
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    assert "4 labels by" in checked["stdout"]


def test_a_run_with_two_second_passes_exports_the_one_it_is_told(read_again, tmp_path):
    package, out = read_again["package"], read_again["out"]
    judged = _ran(["judge", "--package", package, "--run", out, "--brief-check-model", "none",
                   "--max-parallelism", "1", "--env-file", tmp_path / "absent.env", *SECOND_PASS,
                   "--second-pass-reasoning-effort", "low"])
    assert judged["code"] == 0, judged["stderr"]
    refused = _ran(["export", out, "--out", tmp_path / "refused"])
    assert refused["code"] == 1 and "pick one with --second-pass" in refused["stderr"]
    unknown = _ran(["export", out, "--out", tmp_path / "unknown", "--second-pass", "a person"])
    assert unknown["code"] == 1 and "has no second pass by that annotator" in unknown["stderr"]
    record = tmp_path / "record"
    ran = _ran(["export", out, "--out", record, "--second-pass", ANNOTATOR])
    assert ran["code"] == 0, ran["stderr"]
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["second_pass"]["annotator"] == ANNOTATOR
    assert len(manifest["second_pass"]["reports"]) == 1
    checked = _checked(record)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]


def test_a_second_pass_of_another_judging_is_left_out_and_its_labels_do_not_count(read_again,
                                                                                  tmp_path):
    """The run is judged again under a reworded tool description, which changes every prompt but
    not the rules' words, and the second pass re-reads that judging and rejects every flag. The
    record of the run's first judging leaves that pass's report out and says so, the check holds,
    and the first judging's report counts the labels its own pass gave, not the later ones."""
    package, out = read_again["package"], read_again["out"]
    agent = package / "agent.py"
    agent.write_text(agent.read_text(encoding="utf-8").replace(
        "Looks an order up.", "Looks up an order by its id."), encoding="utf-8")
    judged = _ran(["judge", "--package", package, "--run", out, "--brief-check-model", "none",
                   "--max-parallelism", "1", "--env-file", tmp_path / "absent.env", *SECOND_PASS],
                  reader=Reader((), STRONGER))
    assert judged["code"] == 0, judged["stderr"]
    later = _summary(judged)["second_pass"]
    assert (later["confirmed"], later["rejected"]) == (0, 4)
    record = tmp_path / "record"
    ran = _ran(["export", out / "report.json", "--out", record, "--package", package])
    assert ran["code"] == 0, ran["stderr"]
    second = json.loads((record / "manifest.json").read_text(encoding="utf-8"))["second_pass"]
    assert second["left_out"] == [later["sample"]] and second["reports"] == []
    assert (f"The report of 1 second pass by the same annotator (`{later['sample']}`) was left "
            "out") in (record / "README.md").read_text(encoding="utf-8")
    checked = _checked(record)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    assert "Of the run's 4 flags from a model: 1 confirmed, 3 rejected and 0 not re-read" in (
        checked["stdout"])
    assert (f"The report of 1 second pass by the same annotator ({later['sample']}) was left out "
            "of the record") in checked["stdout"]
    assert "| First-pass flags rejected by the second pass | 3 |" in results.rendered(
        out, whole_report(out / "report.json"))


def test_a_record_of_a_second_pass_stopped_part_way_holds(tmp_path):
    played = _played(tmp_path, "part", *SECOND_PASS, reader=Stops(2))
    record = _exported(tmp_path, played)
    assert json.loads((record / "manifest.json").read_text(encoding="utf-8"))["second_pass"][
        "reports"] == []
    checked = _checked(record)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    assert "Of the run's 4 flags from a model: 0 confirmed, 2 rejected and 2 not re-read" in (
        checked["stdout"])
    assert "No report" in (record / "README.md").read_text(encoding="utf-8")


def test_a_record_of_a_second_pass_left_out_holds(tmp_path, monkeypatch):
    assume_no_flags(monkeypatch)
    usd = _run_reserves(tmp_path, *SECOND_PASS) * 1.01
    played = _played(tmp_path, "tight", *SECOND_PASS, "--budget", _budget(tmp_path, usd),
                     package=tmp_path / "order_desk")
    record = _exported(tmp_path, played)
    manifest = json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["second_pass"]["table"] is None and manifest["second_pass"]["reports"] == []
    checked = _checked(record)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]
    assert "0 confirmed, 0 rejected and 4 not re-read" in checked["stdout"]


def test_a_label_added_since_the_pass_recorded_it_holds_beside_it(read_again, tmp_path):
    """An annotator's row appended to the table is a whole row of it, as the lineage allows."""
    table = read_again["out"] / "labels.jsonl"
    rows = table.read_text(encoding="utf-8").splitlines()
    table.write_text("\n".join([*rows, json.dumps({**json.loads(rows[0]), "reader": "a person",
                                                   "reader_kind": "person"})]) + "\n",
                     encoding="utf-8")
    assert verification.verify_run(read_again["out"])["lineage"] == verification.VERIFIED
    checked = _checked(_exported(tmp_path, read_again))
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]


def test_the_second_passs_own_report_exported_is_that_report_alone(read_again, tmp_path):
    written = _summary(read_again)["second_pass"]["report"]
    ran = _ran(["export", read_again["out"] / written, "--out", tmp_path / "alone"])
    assert ran["code"] == 0, ran["stderr"]
    manifest = json.loads((tmp_path / "alone" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["report"] == f"run/{written}" and "second_pass" not in manifest


@pytest.mark.parametrize("name, artifact", [("package_snapshot.json", "package_snapshot"),
                                            ("episodes.jsonl", "episodes")])
def test_a_run_with_no_record_of_what_it_played_is_refused_naming_it(tmp_path, name, artifact):
    played = _played(tmp_path, "bare", "--second-pass-model", "none")
    lineage.drop_artifacts(played["out"], [artifact])
    (played["out"] / name).unlink()
    ran = _ran(["export", played["out"], "--out", tmp_path / "record"])
    assert ran["code"] == 1
    assert ran["stderr"].startswith("error: ") and f"has no {name}" in ran["stderr"]
    assert "FileNotFoundError" not in ran["stderr"]
    assert not (tmp_path / "record").exists()


def test_a_run_with_no_second_pass_exports_as_it_did(tmp_path):
    played = _played(tmp_path, "plain", "--second-pass-model", "none")
    record = tmp_path / "record"
    ran = _ran(["export", played["out"], "--out", record])
    assert ran["code"] == 0, ran["stderr"]
    assert "second pass" not in ran["stdout"]
    assert "second_pass" not in json.loads((record / "manifest.json").read_text(encoding="utf-8"))
    checked = _checked(record)
    assert checked["code"] == 0 and "second pass" not in checked["stdout"]
