"""``show <run> --metrics`` reads how a recorded run's spoken calls went
from what the run keeps, its recordings and its transcripts, and writes
nothing into the run."""
from __future__ import annotations

import contextlib
import io
import json

import lab_command
from evenwhen.core.contracts import EPISODE_SCHEMA
from evenwhen.package.loaded import PACKAGE_SNAPSHOT_SCHEMA
from evenwhen.package.tracks import utterances, write_track
from test_speech_measures import track


def _run(tmp_path):
    """A run of one spoken episode and one text episode, recorded with rows
    that hold no metrics, and the package it played."""
    run = tmp_path / "run"
    (run / "recordings").mkdir(parents=True)
    # Each tone ends the hangover before its utterance does: the customer
    # speaks from 0.5 to 1.5 seconds and the agent from 2.0 to 3.0.
    tracks = {"counterpart": track((0.5, 1.38), seconds=4.0).tobytes(),
              "agent": track((2.0, 2.88), seconds=4.0).tobytes()}
    recordings = {}
    for speaker, pcm in tracks.items():
        path = f"recordings/one.{speaker}.wav"
        write_track(run / path, pcm)
        recordings[speaker] = {"path": path, "seconds": 4.0}
    words = [{"speaker": speaker, "text": text, "started": 0.0, "ended": 0.0,
              "confidence": None}
             for speaker, text in (("counterpart", "Cancel"), ("counterpart", "it."),
                                   ("agent", "Done."))]
    spoken = {"schema": EPISODE_SCHEMA, "episode": "one", "scenario": "asks",
              "manner": "You speak slowly.", "status": "completed", "stop_reason": "done",
              "turns": [],
              "speech": {"recordings": recordings, "agent_filled": [],
                         "utterances": utterances(tracks, turn_silence=0.5),
                         "transcript": {"words": words},
                         "heard": [{"text": " Done.", "started": 2.0, "ended": 3.0}]}}
    written = {"episode": "two", "scenario": "asks", "manner": "You speak slowly.",
               "status": "completed", "stop_reason": "done", "turns": []}
    (run / "episodes.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in (spoken, written)), encoding="utf-8")
    (run / "package_snapshot.json").write_text(json.dumps(
        {"schema": PACKAGE_SNAPSHOT_SCHEMA, "scenarios": [{"name": "asks"}],
         "manners": ["You speak slowly."]}), encoding="utf-8")
    return run


def _shown(*argv: str) -> tuple[int, str, str]:
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = lab_command.main(["show", *argv])
        except SystemExit as exited:
            code = exited.code
    if isinstance(code, str):
        said.write(code)
        code = 1
    return code, printed.getvalue(), said.getvalue()


def _files(run):
    return {path.relative_to(run): path.read_bytes() for path in run.rglob("*")
            if path.is_file()}


def test_show_reads_the_measures_of_a_run_whose_rows_hold_none_and_writes_nothing(tmp_path):
    run = _run(tmp_path)
    before = _files(run)
    code, printed, said = _shown(str(run), "--metrics", "--json")
    assert code == 0, said
    shown = json.loads(printed)
    [one] = shown["conversations"]
    assert (one["conversation_id"], one["scenario"], one["manner"]) == ("one", "asks",
                                                                 "You speak slowly.")
    measures = one["metrics"]
    assert measures["response_latency"] == [0.5]
    assert (measures["duration"], measures["talk_share"], measures["silence_share"]) == (
        4.0, 0.5, 0.2)
    assert measures["speech_rate"] == {"agent": 60.0, "simulated_user": 120.0}
    assert measures["agent_transcript_error"] == 0.0
    assert measures["simulated_user_transcript_error"] is None
    assert shown["metrics"]["conversations"] == 1
    assert [group["manner"] for group in shown["metrics"]["by_manner"]] == [
        "You speak slowly."]
    code, printed, said = _shown(str(run), "--metrics")
    assert code == 0, said
    lines = printed.splitlines()
    assert lines[0] == "## Quality metrics"
    assert "| `response_latency` | seconds | 0.5 | 0.5 | 0.5 | 0.5 | 1 | 1 |" in lines
    assert "#### asks" in lines and "#### You speak slowly." in lines
    assert _files(run) == before


def test_show_says_a_run_of_text_episodes_has_no_measures(tmp_path):
    run = _run(tmp_path)
    rows = (run / "episodes.jsonl").read_text(encoding="utf-8").splitlines()
    (run / "episodes.jsonl").write_text(rows[1] + "\n", encoding="utf-8")
    code, printed, said = _shown(str(run), "--metrics")
    assert code == 1 and printed == ""
    assert "has no spoken conversations" in said


def test_show_refuses_the_measures_of_a_run_recorded_under_another_episode_schema(tmp_path):
    """A run whose spoken episodes were recorded under another episode
    schema is stale: show reads none of its metrics, and says so."""
    run = _run(tmp_path)
    rows = [json.loads(line) for line in
            (run / "episodes.jsonl").read_text(encoding="utf-8").splitlines()]
    rows[0]["schema"] = "evenwhen.episode.v1"
    del rows[0]["speech"]["agent_filled"]
    (run / "episodes.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows),
                                        encoding="utf-8")
    code, printed, said = _shown(str(run), "--metrics")
    assert code == 1 and printed == ""
    assert said.startswith("error: ") and "RefusedValue" not in said
    assert "recorded under evenwhen.episode.v1" in said and EPISODE_SCHEMA in said
    assert "The run is out of date, so play it again" in said


def test_show_refuses_the_measures_of_a_run_whose_package_snapshot_is_of_another_schema(
        tmp_path):
    """A run whose package snapshot was recorded under another snapshot
    schema is stale: show reads none of its metrics, and says so."""
    run = _run(tmp_path)
    played = json.loads((run / "package_snapshot.json").read_text(encoding="utf-8"))
    played["schema"] = "evenwhen.package_snapshot.v1"
    (run / "package_snapshot.json").write_text(json.dumps(played), encoding="utf-8")
    code, printed, said = _shown(str(run), "--metrics")
    assert code == 1 and printed == ""
    assert said.startswith("error: ") and "RefusedValue" not in said
    assert "evenwhen.package_snapshot.v1" in said and PACKAGE_SNAPSHOT_SCHEMA in said
    assert "The run is out of date, so play it again" in said
