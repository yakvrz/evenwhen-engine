"""A spoken attempt's recording is evidence: it is among the files a run's
lineage records and ``verify`` audits, a pass stopped while publishing it is
finished from where it was staged, and ``show`` gives the episode with when
each turn was spoken and where the recording is kept."""
from __future__ import annotations

import contextlib
import io
import json

import lab_command
from conftest import write_file
from evenwhen.core.data import sha256_file
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, verification


def test_a_recording_is_evidence_the_lineage_records_and_verify_audits(tmp_path):
    run = tmp_path / "run"
    write_file(run / run_artifacts.EPISODES, "{}\n")
    track = run / run_artifacts.recording("episode_001__attempt_1", "agent")
    write_file(track, "RIFF")
    assert track in run_artifacts.evidence_files(run)
    lineage.record_run(out_dir=run)
    lineage.record_artifacts(run, run_artifacts.run_files(run))
    assert verification.verify_run(run)["lineage"] == verification.VERIFIED
    track.write_bytes(b"RIFF, again")
    assert verification.verify_run(run)["lineage"] == verification.MISMATCH


def test_a_recording_staged_by_a_pass_that_stopped_while_publishing_is_put_in_place(tmp_path):
    run = tmp_path / "run"
    name = "episode_001__attempt_1.simulated_user.wav"
    staged = write_file(run / run_artifacts.RECORDINGS_DIR / run_artifacts.STAGED_DIR / name,
                        "RIFF")
    final = run / run_artifacts.RECORDINGS_DIR / name
    lineage.record_run(out_dir=run)
    lineage.record_publishing(run, {f"{run_artifacts.RECORDINGS_DIR}/{name}": (final, staged)})
    assert lineage.unfinished_publishing(run) == [(staged, final)]
    assert lineage.finish_publishing(run) == [f"{run_artifacts.RECORDINGS_DIR}/{name}"]
    assert sha256_file(final) and not staged.exists()


def _shown(run, *extra):
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        lab_command.main(["show", str(run), "--conversation", "episode_001", *extra])
    return printed.getvalue()


def test_show_gives_a_spoken_episode_with_its_times_and_its_recording(tmp_path):
    run = tmp_path / "run"
    recordings = {speaker: {"path": run_artifacts.recording("episode_001__attempt_1", speaker),
                            "sha256": "0" * 64, "seconds": 4.0}
                  for speaker in ("agent", "simulated_user")}
    row = {"episode": "episode_001", "scenario": "asks_to_cancel", "status": "completed",
           "stop_reason": "done",
           "turns": [{"sender": "simulated_user", "status": "accepted", "text": "Cancel it.",
                      "started": 0.5, "ended": 1.25},
                     {"sender": "agent", "status": "accepted", "text": "Done.", "calls": [],
                      "started": 2.0, "ended": 2.6}],
           "speech": {"recordings": recordings}}
    write_file(run / run_artifacts.EPISODES, json.dumps(row) + "\n")
    # Kept only in the record of the run's calls, the recording is nowhere in the run's folder.
    assert "recording" not in _shown(run)
    assert "recordings" not in json.loads(_shown(run, "--json"))
    for held in recordings.values():
        write_file(run / held["path"], "")
    shown = _shown(run)
    assert "[message 1, 0:00.50–0:01.25] Cancel it." in shown
    assert "[response 1, 0:02.00–0:02.60] Done." in shown
    assert str(run / recordings["agent"]["path"]) in shown
    held = json.loads(_shown(run, "--json"))
    assert held["recordings"]["simulated_user"] == recordings["simulated_user"]["path"]
    assert held["transcript"][0]["started"] == 0.5
