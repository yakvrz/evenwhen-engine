"""The executable exits; returning from a future alone does not meet this contract."""
import json
import os
import subprocess
import sys
import time

import pytest

from conftest import REPO_ROOT, TESTS_ROOT
from lab_command import main

#: How long after its deadline the stalled subject's process has exited by.
EXITS_WITHIN = 4.6

#: The deadline of a subject that plays an episode before it stalls: long enough
#: for the episode to finish first on a busy machine.
PLAYING_DEADLINE = "2"


def _stall(tmp_path, mode, deadline="0.4"):
    """The stalled subject run in ``mode`` under ``deadline``, and the seconds
    from when its command started to when the process exited. The interpreter's
    start-up and imports come before the command and are not counted: they take
    seconds on a loaded machine, and the deadline doesn't cover them either."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("EVENWHEN_")}
    env["PYTHONPATH"] = os.pathsep.join(str(part) for part in (
        REPO_ROOT / "src", TESTS_ROOT, TESTS_ROOT / "conversations"))
    result = subprocess.run(
        [sys.executable, str(TESTS_ROOT / "fixtures" / "stalled_execution" / "subject.py"),
         mode, str(tmp_path / "run"), deadline],
        env=env, capture_output=True, text=True, timeout=30)
    return result, time.time() - float((tmp_path / "started").read_text())


@pytest.mark.parametrize("mode, location, deadline", [
    ("worker", "blocked_worker", PLAYING_DEADLINE), ("stage", "judging_wait", "0.4"),
    ("provider", "blocked_transport", "0.4"),
])
def test_a_stalled_process_exits_and_identifies_the_wait(tmp_path, mode, location, deadline):
    result, elapsed = _stall(tmp_path, mode, deadline)
    assert result.returncode == 1 and elapsed < float(deadline) + EXITS_WITHIN
    assert f"the {deadline}s deadline passed" in result.stderr
    assert location in result.stderr
    assert "in-flight" in result.stderr.lower() and "unknown" in result.stderr
    if mode == "stage":
        # The backstop names the judge that finishes the judging, with its package.
        assert (f"`evenwhen judge --package unused --run {(tmp_path / 'run').resolve()} "
                "--max-cost <usd>`"
                in result.stderr)
    if mode == "worker":
        out = tmp_path / "run"
        assert not (out / "episodes.jsonl").exists()
        rows = [json.loads(line) for line in (out / "episodes.jsonl.staged").read_text().splitlines()]
        assert len(rows) == 1 and rows[0]["episode"] == "completed"
        assert rows[0]["status"] == "completed"
        assert not (out / "episodes_summary.json").exists()


def test_a_run_that_stops_at_its_deadline_exits_with_a_worker_still_blocked(tmp_path):
    result, elapsed = _stall(tmp_path, "stops", PLAYING_DEADLINE)
    assert result.returncode == 0 and elapsed < float(PLAYING_DEADLINE) + EXITS_WITHIN
    assert "thread's stack" not in result.stderr
    out = tmp_path / "run"
    assert not (out / "episodes.jsonl.staged").exists()
    rows = [json.loads(line) for line in (out / "episodes.jsonl").read_text().splitlines()]
    assert [row["episode"] for row in rows] == ["completed"]
    assert (out / "episodes_summary.json").exists()


def test_worker_failure_exits_before_deadline_despite_another_blocked_worker(tmp_path):
    result, elapsed = _stall(tmp_path, "failure", "6")
    assert result.returncode == 1 and elapsed < 5
    assert "injected worker failure" in result.stderr
    assert "deadline" not in result.stderr
    root = tmp_path / "run"
    assert (root / "failure_reached").exists()
    assert not (root / "queued_started").exists()
    assert not (root / "episodes.jsonl").exists()
    rows = [json.loads(line) for line in (root / "episodes.jsonl.staged").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["episode"] == "completed"


def test_request_timeout_returns_without_waiting_for_its_transport_thread(tmp_path):
    result, elapsed = _stall(tmp_path, "request_timeout", "6")
    assert result.returncode == 1 and elapsed < 5
    assert "exceeded timeout_seconds=0.05" in result.stderr
    assert "deadline" not in result.stderr


@pytest.mark.parametrize("value, said", [
    ("0", "finite and positive"), ("inf", "finite and positive"),
    ("-1", "must be a number of zero or more"), ("nan", "must be a number of zero or more")])
def test_invalid_deadlines_refuse_before_running_a_stage(tmp_path, value, said, capsys):
    profile = tmp_path / "profile.toml"
    profile.write_text(f"[limits]\ndeadline_seconds = {value}\n", encoding="utf-8")
    assert main(["judge", "--package", "unused", "--run", "unused", "--profile", str(profile),
                 "--max-cost", "1"]) == 1
    assert said in capsys.readouterr().err


def test_the_checkout_launcher_preserves_successful_output():
    result = subprocess.run([str(REPO_ROOT / "evenwhen"), "--help"], capture_output=True,
                            text=True, timeout=30)
    assert result.returncode == 0 and "usage:" in result.stdout


def test_completed_execution_publishes_the_stream_and_exits_normally(tmp_path):
    result, elapsed = _stall(tmp_path, "success", "6")
    assert result.returncode == 0 and elapsed < 5
    # A deadline that does not pass says nothing.
    assert "deadline" not in result.stderr
    out = tmp_path / "run"
    assert not (out / "episodes.jsonl.staged").exists()
    rows = [json.loads(line) for line in (out / "episodes.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["status"] == "completed"
    assert (out / "episodes_summary.json").exists()
