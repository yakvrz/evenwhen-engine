"""`--force` keeps what was paid for: a forced re-run moves the directory it clears to a
hidden backup, never replaces one, and every paid call log survives it."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from evenwhen.cli.printed import PRINTED
from evenwhen.core import contracts
from evenwhen.core.call_log import CallLog, CallRequest, call_record
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.data import backup_path, prepare_out_dir
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage
from evenwhen.runs.cost_report import analyze_cost

#: The models these tests price stand in the rate tables.
pytestmark = pytest.mark.usefixtures("tabled")


def test_force_preserves_a_complete_run(tmp_path):
    # A dir holding a terminal artifact is a complete run: --force must move it aside to a
    # hidden recovery point, not destroy it (a killed long re-run would otherwise lose it).
    run = tmp_path / "baseline"
    run.mkdir()
    (run / "report.json").write_text('{"real": "deliverable"}', encoding="utf-8")
    (run / "episodes.jsonl").write_text("{}\n", encoding="utf-8")

    out = prepare_out_dir(run, force=True, observer=PRINTED)
    assert out == run and out.is_dir() and not any(out.iterdir())  # fresh, empty
    backup = tmp_path / ".baseline.backup"
    assert backup.is_dir(), "the complete run must be preserved, not deleted"
    assert (backup / "report.json").read_text() == '{"real": "deliverable"}'
    # the backup is hidden (leading dot) so run discovery never surfaces it as a phantom run
    assert backup.name.startswith(".")


def test_a_second_force_is_refused_while_the_first_backup_stands(tmp_path):
    """--force never deletes: where the backup of an earlier pass still stands,
    a second forced pass is refused, naming it, and both passes stay whole."""
    run = tmp_path / "baseline"
    run.mkdir()
    (run / "report.json").write_text("gen1", encoding="utf-8")
    prepare_out_dir(run, force=True, observer=PRINTED)
    (run / "report.json").write_text("gen2", encoding="utf-8")
    backup = tmp_path / ".baseline.backup"
    with pytest.raises(FileExistsError, match=re.escape(str(backup))):
        prepare_out_dir(run, force=True, observer=PRINTED)
    assert (backup / "report.json").read_text() == "gen1"
    assert (run / "report.json").read_text() == "gen2"
    shutil.rmtree(backup)  # the operator removes the backup once done with it
    prepare_out_dir(run, force=True, observer=PRINTED)
    assert (backup / "report.json").read_text() == "gen2"


def test_a_pass_into_a_written_directory_is_refused_naming_its_remedy(tmp_path):
    """Without --force, a directory already written is refused and left as it
    was, and the refusal names both ways on: another --out-dir, or --force."""
    run = tmp_path / "baseline"
    run.mkdir()
    (run / "episodes.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(FileExistsError) as refused:
        prepare_out_dir(run, force=False, observer=PRINTED)
    assert "--out-dir" in refused.value.cli_text and "--force" in refused.value.cli_text
    assert (run / "episodes.jsonl").read_text() == "{}\n"
    assert not backup_path(run).exists()


def test_force_preserves_every_paid_call_log(tmp_path):
    """Every paid call keeps a discoverable log across forced re-runs, even
    once the operator removes the backup each one leaves: the logs are
    carried out whole before the run is moved aside, and the run's spend is
    the sum of all three passes."""
    root = tmp_path / "runs"
    run = root / "2026-01-01_baseline"

    _judged_pass(run, pass_id="p1", calls=2, miss_tokens=1000)
    prepare_out_dir(run, force=True, observer=PRINTED)
    shutil.rmtree(backup_path(run))
    _judged_pass(run, pass_id="p2", calls=3, miss_tokens=2000)
    prepare_out_dir(run, force=True, observer=PRINTED)
    shutil.rmtree(backup_path(run))
    _judged_pass(run, pass_id="p3", calls=1, miss_tokens=0)

    assert len(list(root.rglob("call_logs/*.jsonl"))) == 3
    report = analyze_cost(root)
    assert report.evenwhen_side.calls == 6
    assert report.evenwhen_side.cache_miss_tokens == 8_000


def test_force_backs_up_a_scratch_dir_too(tmp_path):
    # Any existing directory is backed up, not only one holding a terminal report.
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "partial.txt").write_text("junk", encoding="utf-8")
    prepare_out_dir(scratch, force=True, observer=PRINTED)
    assert scratch.is_dir() and not any(scratch.iterdir())
    backup = tmp_path / ".scratch.backup"
    assert backup.is_dir()
    assert (backup / "partial.txt").read_text() == "junk"


def test_force_into_a_run_holding_episodes_preserves_them_in_the_backup(tmp_path):
    # A run that played episodes holds real spend on the counterpart's turns and
    # no report of its own yet. A --force rule keyed on a report file
    # alone would delete paid work outright, so the directory is preserved in
    # the backup exactly like a judged run.
    run = tmp_path / "desk-v1"
    run.mkdir()
    (run / "episodes.jsonl").write_text('{"conversation": "c_1"}\n', encoding="utf-8")
    (run / "episodes.jsonl.staged").write_text('{"conversation": "c_2"}\n',
                                                encoding="utf-8")

    out = prepare_out_dir(run, force=True, observer=PRINTED)
    assert out == run and out.is_dir() and not any(out.iterdir())
    backup = tmp_path / ".desk-v1.backup"
    assert backup.is_dir(), "the run that played conversations must be preserved, not deleted"
    assert (backup / "episodes.jsonl").read_text() == '{"conversation": "c_1"}\n'
    assert (backup / "episodes.jsonl.staged").read_text() == '{"conversation": "c_2"}\n'


def _judged_pass(run_dir: Path, *, pass_id: str, calls: int, miss_tokens: int) -> None:
    """One pass's artifacts, written by the same writers a run uses: the judge's
    call log through ``CallLog``/``call_record``, the run's lineage through
    ``record_run`` and ``record_artifacts``. Nothing here hand-shapes a produced
    artifact."""
    run_dir.mkdir(parents=True, exist_ok=True)
    call_log = CallLog(run_artifacts.call_log(run_dir, contracts.JUDGE_STAGE))
    for i in range(calls):
        call_log.record(call_record(
            stage=contracts.JUDGE_STAGE,
            unit_id=f"check_{i}:c_1:r1",
            attempt=1,
            max_attempts=3,
            status="accepted",
            request=CallRequest(f"{pass_id} prompt {i}"),
            completion=ProviderCompletion(
                output="holds",
                input_tokens=miss_tokens,
                output_tokens=10,
                cache_miss_tokens=miss_tokens,
                cache_hit_tokens=0,
                model="acme/judge-small",
                latency_ms=100.0,
            ),
        ))
    (run_dir / run_artifacts.REPORT).write_text(f'{{"pass": "{pass_id}"}}\n', encoding="utf-8")
    lineage.record_run(out_dir=run_dir)
    lineage.record_artifacts(run_dir, {"report": run_dir / run_artifacts.REPORT})
