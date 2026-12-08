"""A run's lineage: what it stamps, and what the audit over it says."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import write_file as _write
from evenwhen.core.contracts import READING_SCHEMA
from evenwhen.core.data import sha256_file
from evenwhen.core.refusal import RefusedValue
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.code_revision import capture_code_revision, code_revision_summary
from evenwhen.runs.code_revision_text import code_revision_line, commit_said
from evenwhen.runs.lineage import (
    judging_of,
    record_artifacts,
    record_judging,
    record_receipt,
    record_run,
)
from evenwhen.runs.lineage_schema import (
    LINEAGE_FILENAME,
    LINEAGE_SCHEMA,
    LineageError,
    load_lineage,
    read_lineage,
)
from evenwhen.runs.verification import verify, verify_run


def _run(run: Path, *, report_text: str = "REPORT") -> Path:
    """A run with its lineage: the report, its page and the connection pool's log, as `run`
    writes them."""
    report = _write(run / run_artifacts.REPORT, report_text)
    page = _write(run / run_artifacts.REPORT_RENDERED, "PAGE")
    log = _write(run / run_artifacts.CONNECTION_POOL_LOG, "POOL")
    record_run(
        out_dir=run,
        config={"agent": {"label": "black-box"},
                "simulated_user": {"model": "m-counterpart"}},
        max_turns=16, scenarios=["asks_the_price"],
    )
    record_artifacts(run, {"report": report, "report_rendered": page, "pool_log": log})
    return report


def test_record_run_writes_the_lineage_with_hashes_and_revision(tmp_path):
    run = tmp_path / "run"
    report = _run(run)
    lineage = load_lineage(run)
    assert lineage is not None
    assert lineage["schema"] == LINEAGE_SCHEMA
    # The lineage stamps a durable run identity, independent of the run's path.
    assert isinstance(lineage["run_id"], str) and len(lineage["run_id"]) == 26
    assert lineage["artifacts"]["report"]["sha256"] == sha256_file(report)
    assert lineage["artifacts"]["report"]["path"] == run_artifacts.REPORT
    assert lineage["config"]["agent"]["label"] == "black-box"
    assert lineage["max_turns"] == 16 and lineage["scenarios"] == ["asks_the_price"]
    assert lineage["code_revision"]["vcs"] in ("git", "unavailable")


def test_a_receipt_written_before_the_run_pays_survives_the_lineage_written_after(tmp_path):
    """A run writes its run summary before it buys an episode and its artifacts
    after: the second write must not erase the first."""
    run = tmp_path / "run"
    record_run(out_dir=run, max_turns=8, receipt={"requested": 4})
    _run(run)
    lineage = load_lineage(run)
    assert lineage["receipt"] == {"requested": 4}
    assert lineage["max_turns"] == 16  # the later write's own value
    assert set(lineage["artifacts"]) == {"report", "report_rendered", "pool_log"}


def test_record_receipt_updates_execution_without_restamping_the_run(tmp_path):
    run = tmp_path / "run"
    record_run(out_dir=run, receipt={"requested": 2, "played": 0})
    before = load_lineage(run)

    record_receipt(run, {"requested": 2, "played": 2})

    after = load_lineage(run)
    assert after["receipt"] == {"requested": 2, "played": 2}
    for field in ("run_id", "recorded_at", "code_revision", "environment"):
        assert after[field] == before[field]


def _played(run: Path) -> dict[str, Path]:
    """A run as playing leaves it, recorded: its episodes, and the
    judge's report and calls beside them."""
    named = {"conversations": _write(run / run_artifacts.EPISODES, '{"c": 1}\n'),
             "report": _write(run / run_artifacts.REPORT, "REPORT"),
             "judge_calls": _write(run_artifacts.call_log(run, "judge"), "CALLS")}
    record_run(out_dir=run)
    record_artifacts(run, named)
    return named


def test_a_judging_pass_over_edited_evidence_is_refused_and_records_nothing(tmp_path):
    """Judging reads the episodes the run recorded. An edit to them is
    refused, and the lineage keeps the sha that says so: recording what
    stands there would make the edited run audit clean."""
    run = tmp_path / "run"
    named = _played(run)
    named["conversations"].write_text('{"c": 2}\n', encoding="utf-8")
    named["report"].write_text("A NEW REPORT", encoding="utf-8")
    before = load_lineage(run)
    with pytest.raises(ValueError, match="episodes.jsonl differs from its recorded sha256"):
        record_artifacts(run, named, rewritten={"report", "judge_calls"})
    assert load_lineage(run)["artifacts"] == before["artifacts"]
    assert [edge["artifact"] for edge in verify_run(run)["mismatches"]] == [
        "conversations", "report"]
    named["conversations"].unlink()
    with pytest.raises(ValueError, match="episodes.jsonl is gone"):
        record_artifacts(run, named, rewritten={"report", "judge_calls"})


def test_a_judging_pass_records_what_it_wrote_and_what_the_run_never_recorded(tmp_path):
    run = tmp_path / "run"
    named = _played(run)
    named["report"].write_text("A NEW REPORT", encoding="utf-8")
    named["judge_calls"].write_text("CALLS\nMORE CALLS", encoding="utf-8")
    named["answers"] = _write(run / run_artifacts.ANSWERS, "{}")
    record_artifacts(run, named, rewritten={"report", "judge_calls"})
    recorded = load_lineage(run)["artifacts"]
    assert set(recorded) == {"conversations", "report", "judge_calls", "answers"}
    assert verify_run(run)["lineage"] == "verified"


def test_verify_audits_every_recorded_artifact_against_its_bytes(tmp_path):
    run = tmp_path / "run"
    _run(run)
    verdict = verify_run(run)
    assert verdict["lineage"] == "verified" and "ok" not in verdict
    assert verdict["counts"] == {"artifacts": 3, "verified": 3, "unverifiable": 0,
                                 "mismatch": 0, "appended": 0}
    assert {one["artifact"] for one in verdict["artifacts"]} == {
        "report", "report_rendered", "pool_log"}


def test_verify_leaves_out_the_files_evenwhen_keeps_for_itself(tmp_path):
    """A call log holds each call's prompt and the saved answers the judge's replies, which are
    Evenwhen's own: verify covers only the run's other files."""
    run = tmp_path / "run"
    report = _write(run / run_artifacts.REPORT, "REPORT")
    log = _write(run_artifacts.call_log(run, "judge"), "CALLS")
    answers = _write(run / run_artifacts.ANSWERS, "{}")
    record_run(out_dir=run)
    record_artifacts(run, {"report": report, "judge_calls": log, "answers": answers})
    log.write_text("OTHER CALLS", encoding="utf-8")
    answers.unlink()
    verdict = verify_run(run)
    assert verdict["lineage"] == "verified"
    assert [one["artifact"] for one in verdict["artifacts"]] == ["report"]


def test_verify_flags_a_rewritten_artifact(tmp_path):
    run = tmp_path / "run"
    report = _run(run)
    report.write_text("EDITED BY HAND", encoding="utf-8")
    verdict = verify_run(run)
    assert verdict["lineage"] == "mismatch"
    assert [edge["artifact"] for edge in verdict["mismatches"]] == ["report"]


def test_verify_reads_a_deleted_artifact_as_unverifiable_not_clean(tmp_path):
    """Bytes that are gone contradict nothing and prove nothing: a run whose
    artifacts were all deleted must not audit clean on the one command an
    auditor reaches for."""
    run = tmp_path / "run"
    _run(run).unlink()
    verdict = verify_run(run)
    assert verdict["lineage"] == "unverifiable"
    assert [edge["artifact"] for edge in verdict["unverifiable"]] == ["report"]


def test_verify_reads_a_lineage_with_no_artifact_as_unverifiable(tmp_path):
    """A verdict over zero comparisons is an unchecked ledger, not a clean one."""
    run = tmp_path / "run"
    record_run(out_dir=run)
    verdict = verify_run(run)
    assert verdict["lineage"] == "unverifiable" and verdict["counts"]["artifacts"] == 0


def test_verify_without_a_run_directory_can_compare_nothing(tmp_path):
    run = tmp_path / "run"
    _run(run)
    verdict = verify(load_lineage(run))
    assert verdict["lineage"] == "unverifiable" and verdict["artifacts"] == []


def test_verify_run_is_none_where_no_run_was_recorded(tmp_path):
    assert verify_run(tmp_path / "nothing") is None


def test_load_lineage_returns_none_when_absent(tmp_path):
    assert read_lineage(tmp_path / LINEAGE_FILENAME) is None
    assert load_lineage(tmp_path) is None


def test_read_lineage_rejects_a_stale_or_foreign_schema(tmp_path):
    """Without the gate any JSON object passes, so a stale lineage reads as
    current and the next write backfills current-version fields into it."""
    path = tmp_path / LINEAGE_FILENAME
    path.write_text(json.dumps({"schema": "evenwhen.run.v0"}), encoding="utf-8")
    with pytest.raises(LineageError, match="evenwhen.run.v0"):
        read_lineage(path)


def test_capture_code_revision_shape():
    revision = capture_code_revision()
    assert revision["vcs"] in ("git", "unavailable")
    if revision["vcs"] == "git":
        assert len(revision["git_sha"]) == 40


def _checkout(root, module: str) -> str:
    """A git checkout at ``root`` with one commit, holding a copy of the
    code revision module at ``module`` under it: the path that copy runs from."""
    import shutil
    import subprocess

    from evenwhen.runs import code_revision as module_of

    held = root / module
    held.parent.mkdir(parents=True)
    shutil.copy(module_of.__file__, held)
    for argv in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"]):
        subprocess.run(["git", *argv], cwd=root, check=True, capture_output=True)
    return str(held)


def test_an_installed_evenwhen_never_records_the_revision_of_the_checkout_around_it(
        tmp_path, monkeypatch):
    """Installed into a project's own checkout, the code running has no
    revision of its own: the project's sha is not Evenwhen's."""
    from evenwhen.runs import code_revision as module

    (tmp_path / "pyproject.toml").write_text('[project]\nname = "a-project"\n')
    monkeypatch.setattr(module, "__file__", _checkout(
        tmp_path, ".venv/lib/python3.12/site-packages/evenwhen/runs/code_revision.py"))
    assert capture_code_revision() == {"vcs": "unavailable"}


def test_evenwhens_own_source_tree_records_its_revision(tmp_path, monkeypatch):
    from evenwhen.runs import code_revision as module

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "evenwhen-engine"\nversion = "0.1.0"\n')
    monkeypatch.setattr(module, "__file__", _checkout(tmp_path, "src/evenwhen/runs/code_revision.py"))
    revision = capture_code_revision()
    assert revision["vcs"] == "git" and len(revision["git_sha"]) == 40


def _dirty_with(tmp_path, monkeypatch, *ignored: str):
    """What a source tree says with ``ignored`` written to its ``.gitignore`` and
    committed, then ``scratch/left.txt`` written in it, untracked."""
    import subprocess

    from evenwhen.runs import code_revision as module

    (tmp_path / "pyproject.toml").write_text('[project]\nname = "evenwhen-engine"\nversion = "0.1.0"\n')
    (tmp_path / ".gitignore").write_text("".join(f"{one}\n" for one in ignored))
    monkeypatch.setattr(module, "__file__", _checkout(tmp_path, "src/evenwhen/runs/code_revision.py"))
    assert capture_code_revision()["dirty"] is False
    (tmp_path / "scratch").mkdir()
    (tmp_path / "scratch" / "left.txt").write_text("left")
    assert subprocess.run(["git", "status", "--porcelain"], cwd=tmp_path, check=True,
                          capture_output=True, text=True).stdout.strip() == (
        "" if ignored else "?? scratch/")
    return capture_code_revision()["dirty"]


def test_an_untracked_file_gitignore_ignores_leaves_a_tree_clean(tmp_path, monkeypatch):
    assert _dirty_with(tmp_path, monkeypatch, "scratch/") is False


def test_an_untracked_file_gitignore_does_not_ignore_makes_a_tree_dirty(tmp_path, monkeypatch):
    assert _dirty_with(tmp_path, monkeypatch) is True


def test_each_judging_adds_its_commit_and_package_and_the_runs_own_stands(tmp_path):
    run = tmp_path / "run"
    _run(run)
    played = load_lineage(run)["code_revision"]
    record_judging(run, "2026-11-05T10:00:00Z", "a" * 64)
    record_judging(run, "2026-11-05T11:00:00Z", "b" * 64)
    lineage = read_lineage(run / LINEAGE_FILENAME)
    assert lineage["code_revision"] == played
    assert [(one["judged_at"], one["package_sha256"]) for one in lineage["judgings"]] == [
        ("2026-11-05T10:00:00Z", "a" * 64), ("2026-11-05T11:00:00Z", "b" * 64)]
    assert all(one["code_revision"]["vcs"] in ("git", "unavailable")
               for one in lineage["judgings"])
    # The report names the judging that wrote it, the last of those it holds.
    report = {"judgings": [{"judged_at": "2026-11-05T10:00:00Z"}]}
    assert judging_of(lineage, report)["package_sha256"] == "a" * 64
    assert judging_of(lineage, {"judgings": [{"judged_at": "another"}]}) is None
    assert judging_of(lineage, {}) is None


def test_a_judging_of_a_run_with_no_lineage_is_refused(tmp_path):
    with pytest.raises(RefusedValue, match="has no lineage to attach a judging pass to"):
        record_judging(tmp_path, "2026-11-05T10:00:00Z", "a" * 64)


@pytest.mark.parametrize("revision, said", [
    ({"vcs": "git", "git_sha": "a" * 40, "dirty": False}, "a" * 12),
    ({"vcs": "git", "git_sha": "a" * 40, "dirty": True}, "a" * 12 + "+dirty"),
    ({"vcs": "unavailable"}, "not recorded"),
    (None, "not recorded"),
])
def test_a_commit_is_said_in_a_few_characters_marked_where_its_tree_was_not_clean(revision, said):
    assert commit_said(revision) == said


def test_record_run_stamps_wall_clock_provenance(tmp_path):
    """The lineage carries recorded_at (UTC, timezone-aware ISO 8601), so a
    reader of a run can tell when it happened without asking the filesystem."""
    from datetime import datetime

    run = tmp_path / "run"
    _run(run)
    stamped = load_lineage(run)["recorded_at"]
    parsed = datetime.fromisoformat(stamped)
    assert parsed.tzinfo is not None and parsed.utcoffset().total_seconds() == 0


def test_the_code_revision_summary_reads_the_lineage_and_names_a_dirty_tree():
    # `dirty` and `code_revision` are written into every lineage; this is their reader.
    summary = code_revision_summary(
        {"code_revision": {"vcs": "git", "git_sha": "a" * 40, "dirty": True}})
    assert summary == {"vcs": "git", "git_shas": ["a" * 40], "dirty": True}
    assert "uncommitted changes" in code_revision_line(summary)
    assert code_revision_summary(
        {"code_revision": {"vcs": "unavailable"}}) == {"vcs": "unavailable"}
    assert code_revision_line({"vcs": "unavailable"}).startswith("unrecorded")


def test_the_lineage_filename_is_the_one_discovery_scans_for():
    assert run_artifacts.LINEAGE == LINEAGE_FILENAME


def _label(conversation: str) -> bytes:
    """One label's line, as the label table holds it."""
    return (json.dumps({"schema": READING_SCHEMA, "conversation": conversation,
                        "requirement": "r", "value": "no breach", "reader_kind": "person",
                        "reader": "Ana"})
            + "\n").encode("utf-8")


def test_a_log_verifies_by_its_recorded_bytes_and_the_whole_rows_after_them(tmp_path):
    run = tmp_path / "run"
    log = run / run_artifacts.READINGS
    pool = run / run_artifacts.CONNECTION_POOL_LOG
    log.parent.mkdir(parents=True)
    log.write_bytes(_label("first"))
    pool.write_text('{"logged_at": "2026-10-01T10:00:00+00:00", "completed": 1}\n')
    record_run(out_dir=run)
    record_artifacts(run, {"labels": log, "connection_pool_log": pool})
    recorded = load_lineage(run)["artifacts"]
    assert recorded["labels"]["bytes"] == len(_label("first"))
    original = log.read_bytes()
    # Whole rows of its own kind after the recorded bytes: labels an annotator
    # added, counted.
    log.write_bytes(original + _label("second") + _label("third"))
    with pool.open("a") as handle:
        handle.write('{"logged_at": "2026-10-01T10:01:00+00:00", "completed": 2}\n')
    verdict = verify_run(run)
    assert verdict["lineage"] == "verified" and verdict["counts"]["appended"] == 3
    assert {edge["artifact"]: edge.get("appended") for edge in verdict["artifacts"]} == {
        "labels": 2, "connection_pool_log": 1}
    # Anything else after them, or recorded bytes that changed, is a mismatch.
    for written in (original + b'{"fake": 1}\n', original + _label("cut")[:-9],
                    original.replace(b"first", b"First"), original[:-5]):
        log.write_bytes(written)
        assert verify_run(run)["lineage"] == "mismatch", written
    log.write_bytes(original)
    with pool.open("a") as handle:
        handle.write('{"completed": 3}\n')
    assert verify_run(run)["lineage"] == "mismatch"


def test_verify_says_how_many_rows_were_appended_after_the_record(tmp_path, capsys):
    from lab_command import main

    run = tmp_path / "run"
    log = run / run_artifacts.READINGS
    log.parent.mkdir(parents=True)
    log.write_bytes(_label("first"))
    record_run(out_dir=run)
    record_artifacts(run, {"labels": log})
    log.write_bytes(_label("first") + _label("second"))
    assert main(["verify", str(run)]) == 0
    assert ("verified: all 1 artifacts, plus 1 row a later pass added to their logs"
            ) in capsys.readouterr().err
