"""A pass that works on a run is recorded before it is published, and
one at a time works on a run (``deadline_run.py``). A pass killed at any
step of its publishing is finished from the record by the next command that
reads the run, and the run then holds every episode and verifies."""
from __future__ import annotations

import contextlib
import stat
from pathlib import Path
from unittest import mock

import pytest

import order_desk_run as desk
from deadline_run import command, package_of, price_and_shorten, resume, stopped_by_its_deadline
from evenwhen.core.data import locked, read_jsonl
from evenwhen.episodes import runner
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, lineage_schema, verification
from order_desk_run import CONVERSATIONS, Customer


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


def _killed_at(step: int):
    """``runner._move``, killed as by Ctrl-C at its ``step``-th move, counted
    from 0: the third and fourth episodes' snapshots are moved first, then
    the five files beside the episodes, then the episodes."""
    move, made = runner._move, []

    def killed(source, final):
        if len(made) == step:
            raise KeyboardInterrupt
        made.append(final.name)
        move(source, final)

    return killed


@pytest.mark.parametrize("step, where", [
    (0, "recorded, nothing moved"), (1, "between the moves of the snapshots"),
    (4, "between the renames"), (7, "before the conversations are renamed")])
def test_a_pass_killed_while_publishing_is_finished_from_its_record(tmp_path, step, where):
    out = desk.runs_of(tmp_path) / "publishing"
    stopped_by_its_deadline(tmp_path, out)
    with mock.patch.object(runner, "_move", _killed_at(step)), \
            pytest.raises(KeyboardInterrupt):
        resume(tmp_path, out, customer=Customer(CONVERSATIONS[2:]))
    # The record names the pass as it is published, every episode in it.
    assert lineage_schema.load_lineage(out)["receipt"]["played"] == 4
    # verify finishes the publishing, says so, and the run verifies.
    audited = command(tmp_path, ["verify", str(out)])
    assert desk.concluded(audited), (where, audited["stderr"])
    assert "stopped while publishing" in audited["stderr"]
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 4
    # Nothing is left to play, and the run is judged as any other.
    again = resume(tmp_path, out)
    assert desk.concluded(again), again["stderr"]
    assert "there's nothing left to play" in again["stderr"]
    judged = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                                str(out), "--brief-check-model", "none", "--second-pass-model", "none", "--max-parallelism", "1"])
    assert desk.concluded(judged), judged["stderr"]
    assert len(desk.report(out)["conversations"]) == 4
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED


def test_show_says_publishing_is_unfinished_and_names_the_command_that_finishes_it(tmp_path):
    """``show`` only reads: a run whose last pass stopped while publishing is
    unfinished, not mismatched, and ``verify`` finishes it."""
    out = desk.runs_of(tmp_path) / "publishing"
    stopped_by_its_deadline(tmp_path, out)
    with mock.patch.object(runner, "_move", _killed_at(7)), pytest.raises(KeyboardInterrupt):
        resume(tmp_path, out, customer=Customer(CONVERSATIONS[2:]))
    shown = command(tmp_path, ["show", str(out)])
    assert shown["code"] in (0, None), shown["stderr"]
    assert "lineage        unfinished: the last pass stopped while publishing" in shown["stdout"]
    assert f"`evenwhen verify {out.resolve()}` finishes it" in shown["stdout"]
    assert "mismatched" not in shown["stdout"]
    assert command(tmp_path, ["verify", str(out)])["code"] == 0
    assert "verified: all" in command(tmp_path, ["show", str(out)])["stdout"]


def test_the_next_resume_finishes_publishing_before_it_reads_the_run(tmp_path):
    out = desk.runs_of(tmp_path) / "resumed"
    stopped_by_its_deadline(tmp_path, out)
    with mock.patch.object(runner, "_move", _killed_at(3)), pytest.raises(KeyboardInterrupt):
        resume(tmp_path, out, customer=Customer(CONVERSATIONS[2:]))
    again = resume(tmp_path, out)
    assert desk.concluded(again), again["stderr"]
    assert "stopped while publishing" in again["stderr"]
    assert "there's nothing left to play" in again["stderr"]
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED


def test_one_resume_or_judge_at_a_time_goes_on_with_a_run(tmp_path):
    out = desk.runs_of(tmp_path) / "locked"
    stopped_by_its_deadline(tmp_path, out)
    with locked(out / run_artifacts.RUN_LOCK):
        for extra in ((), ("--estimate",)):
            refused = resume(tmp_path, out, *extra, customer=Customer(CONVERSATIONS[2:]))
            assert refused["code"] != 0
            assert f"is locked: another `run` or `judge` is working on it, holding " \
                   f"{out / '.run.lock'}" in refused["stderr"]
            assert "a child process of the agent, keeps it locked" in refused["stderr"]
        judged = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                                    str(out), "--brief-check-model", "none", "--second-pass-model", "none"])
        assert judged["code"] != 0 and "is locked" in judged["stderr"]
        assert not (out / "report.json").exists()
        # verify says a pass is working on the run rather than auditing what it writes.
        audited = command(tmp_path, ["verify", str(out)])
        assert audited["code"] == 2
        assert "a pass is working on" in audited["stderr"]
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 2
    resumed = resume(tmp_path, out, customer=Customer(CONVERSATIONS[2:]))
    assert desk.concluded(resumed), resumed["stderr"]
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 4


@contextlib.contextmanager
def _read_only(run: Path):
    """The run and every file in it, for the block, not to be written."""
    paths = [run, *run.rglob("*")]
    for path in paths:
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    try:
        yield
    finally:
        for path in paths:
            path.chmod(path.stat().st_mode | stat.S_IWUSR)


def test_verify_reads_a_run_it_cannot_write(tmp_path):
    out = desk.runs_of(tmp_path) / "read_only"
    stopped_by_its_deadline(tmp_path, out)
    (out / run_artifacts.RUN_LOCK).unlink()
    with _read_only(out):
        clean = command(tmp_path, ["verify", str(out)])
    assert desk.concluded(clean), clean["stderr"]
    assert not (out / run_artifacts.RUN_LOCK).exists()
    with mock.patch.object(runner, "_move", _killed_at(0)), pytest.raises(KeyboardInterrupt):
        resume(tmp_path, out, customer=Customer(CONVERSATIONS[2:]))
    with _read_only(out):
        pending = command(tmp_path, ["verify", str(out)])
    assert pending["code"] == 1
    assert "stopped while publishing" in pending["stderr"]
    assert f"`evenwhen verify {out}`, run by someone who can, finishes it" in pending["stderr"]
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 2
    finished = command(tmp_path, ["verify", str(out)])
    assert desk.concluded(finished), finished["stderr"]
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 4


def test_a_file_changed_while_a_pass_plays_refuses_its_record(tmp_path):
    out = desk.runs_of(tmp_path) / "changed"
    stopped_by_its_deadline(tmp_path, out)
    recorded = lineage_schema.load_lineage(out)["artifacts"]["package_snapshot"]
    real = lineage.record_publishing

    def changing(run, files, **fields):
        snapshot = out / run_artifacts.PACKAGE_SNAPSHOT
        snapshot.write_text(snapshot.read_text().replace("{", "{ ", 1))
        return real(run, files, **fields)

    with mock.patch.object(lineage, "record_publishing", changing):
        refused = resume(tmp_path, out, customer=Customer(CONVERSATIONS[2:]))
    assert refused["code"] != 0
    assert "package_snapshot.json differs from its recorded sha256" in refused["stderr"]
    assert lineage_schema.load_lineage(out)["artifacts"]["package_snapshot"] == recorded
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 2
