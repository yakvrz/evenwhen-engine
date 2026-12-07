"""A run in which no planned episode was played, or in which the agent
failed every episode, says why and, judged, writes a report naming each
conversation not played, a conversation the agent never replied in among them,
and judges none of those; one whose agent cannot be reached once it never
replied in an episode stops there, and is resumed once it can be
(``deadline_run.py``)."""
from __future__ import annotations

import json
from unittest import mock

import pytest

import order_desk_run as desk
from deadline_run import (
    Held,
    command,
    package_of,
    play,
    price_and_shorten,
    resume,
    stopped_by_its_deadline,
)
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.data import read_jsonl
from evenwhen.episodes.connection import OPENING
from evenwhen.episodes.sources import AgentSource
from evenwhen.jobs import play as play_job
from order_desk import Judge, no_breach
from order_desk_run import CONVERSATIONS, FIRST, TELLS, Customer


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


class Garbled(Customer):
    """The counterpart's model, answering every draw with what no turn can
    be read from: every attempt at every episode fails on Evenwhen's
    side."""

    def complete_with_metadata(self, prompt: str, *, system: str, session: str | None = None,
                               cached_prefix: int = 0):
        self.prompts.append(prompt)
        return ProviderCompletion(output="not a reply", model=self.model,
                                  input_tokens=100, output_tokens=10)


def test_a_run_whose_every_episode_failed_to_run_writes_its_report_naming_each(tmp_path):
    out = desk.runs_of(tmp_path) / "none_played"
    played = play(tmp_path, out, customer=Garbled())
    assert played["code"] == 0
    assert ("none of the 4 planned conversations in " in played["stderr"]
            and "was played, so the run tested nothing: 4 failed to run on every "
            "attempt" in played["stderr"])
    assert "faulted" not in played["stderr"]
    failed = [row["episode"] for row in read_jsonl(out / "failed_to_run.jsonl")]
    assert len(failed) == 4
    summary = json.loads(played["stdout"])
    assert summary["run_summary"]["played"] == 0
    assert [(one["conversation_id"], one["why"]) for one in summary["not_decided"]] == [
        (episode, "not played: every attempt to run it failed, because of Evenwhen")
        for episode in sorted(failed, key=[row["episode"] for row in read_jsonl(
            out / "planned_episodes.jsonl")].index)]
    # A resume plays every one of them again, its failed attempts kept on what it obtains.
    priced = resume(tmp_path, out, "--estimate")
    assert desk.concluded(priced), priced["stderr"]
    assert json.loads(priced["stdout"])["estimate"]["conversations"] == 4
    resumed = resume(tmp_path, out, customer=Customer(CONVERSATIONS))
    assert desk.concluded(resumed), resumed["stderr"]
    assert list(read_jsonl(out / "failed_to_run.jsonl")) == []
    rows = list(read_jsonl(out / "episodes.jsonl"))
    assert len(rows) == 4
    assert all([one["charged_to"] for one in row["failed_attempts"]] == ["Evenwhen"] * 2
               for row in rows)


def _failing(on: set[int] | None = None, *, reachable: bool | None = None):
    """The agent's source, its endpoint answering 404 on every turn, or on
    the turns of the episodes it is asked in the order ``on`` numbers, from 1;
    every other turn the package's own ``reply`` answers. The connection
    check's plain hello is answered where ``reachable``, as it is unless
    every turn fails."""
    asked: list[int] = []
    reachable = on is not None if reachable is None else reachable

    def source(args, package):
        def reply(messages, session_id, account, traceparent):
            if messages == [{"sender": "simulated_user", "text": OPENING}]:
                if not reachable:
                    raise RuntimeError("the agent answered 404: Not Found")
                return package.reply(messages, session_id, account, traceparent)
            if not messages[:-1]:
                asked.append(len(asked) + 1)
            if on is None or asked[-1] in on:
                raise RuntimeError("the agent answered 404: Not Found")
            return package.reply(messages, session_id, account, traceparent)
        return AgentSource(reply=reply, agent_version=args.agent_version)
    return mock.patch.object(play_job, "agent_source", source)


def test_a_run_whose_every_episode_the_agent_failed_names_each(tmp_path):
    """An endpoint that answers no customer's turn, though it answers the
    connection check's hello: every episode ends on its first turn of the
    agent's, before the agent replied, so no conversation was played and none is
    judged, the connection checked again after each; the run says so and why,
    and its report names each conversation once, as not played, and judges no
    rule."""
    out = desk.runs_of(tmp_path) / "unreached"
    with _failing(reachable=True):
        played = play(tmp_path, out, customer=Customer([(line,) for line in FIRST]),
                      the_judge=Judge(*((TELLS, (line,), no_breach("It said nothing yet."))
                                        for line in FIRST)))
    assert played["code"] == 0
    assert (" was played: the agent never replied. Why: reply raised RuntimeError: the agent "
            "answered 404: Not Found (4 conversations)" in played["stderr"])
    assert "judged on what came before" not in played["stderr"]
    assert "report: 0 flags; 0 answers undecided and 4 conversations not played" in (
        played["stderr"])
    summary = json.loads(played["stdout"])
    assert summary["run_summary"]["played"] == 0
    assert [one["why"] for one in summary["not_decided"]] == [
        "not played: the agent never replied: reply raised RuntimeError: the agent answered "
        "404: Not Found"] * 4
    report = desk.report(out)
    assert report["conversations"] == [] and report["truncated"] == {"interrupted": 0,
                                                                     "invalid": 0}
    rendered = (out / "report.md").read_text(encoding="utf-8")
    assert rendered.count("Not played: the agent never replied") == 4
    assert "Truncated conversations" not in rendered


#: Why the connection check fails on an endpoint that answers nothing.
NOT_REACHED = "reply raised RuntimeError: the agent answered 404: Not Found"


def test_a_run_whose_agent_cannot_be_reached_stops_and_is_resumed_once_it_can_be(tmp_path):
    """An endpoint that answers nothing: the first episode is played to the
    agent's first turn, and the connection, checked again before the next,
    fails. The run stops there with an error saying so, judges nothing, and
    exits 1; resumed once the agent can be reached, it plays the three left
    and the one it never replied in, keeping that failure on the row, and
    judges the four."""
    out = desk.runs_of(tmp_path) / "unreachable"
    with _failing():
        played = play(tmp_path, out, customer=Customer([(FIRST[0],)]))
    assert played["code"] == 1
    assert (f"run: the run stopped because the connection check failed: {NOT_REACHED}. A "
            "conversation ended before the agent replied, so the run checked the connection "
            "again, as `validate --connect` does. It didn't play 3 of the 4 planned "
            "conversations, and those in progress finished.") in played["stderr"]
    summary = json.loads(played["stdout"])
    assert summary["run_summary"]["played"] == 1
    assert summary["run_summary"]["unreachable"] == {"error": NOT_REACHED, "not_played": 3}
    assert "result" not in summary and not (out / "report.json").exists()
    resumed = resume(tmp_path, out, customer=Customer(CONVERSATIONS))
    assert desk.concluded(resumed), resumed["stderr"]
    rows = list(read_jsonl(out / "episodes.jsonl"))
    assert len(rows) == 4
    assert "unreachable" not in json.loads(resumed["stdout"])["run_summary"]
    [again] = [row for row in rows if row["failed_attempts"]]
    assert ([(one["attempt"], one["reason"], one["charged_to"]) for one in again["failed_attempts"]]
            == [(1, NOT_REACHED, "the agent")])
    assert again["status"] == "completed"
    report = desk.report(out)
    assert report["truncated"] == {"interrupted": 0, "invalid": 0}
    assert (report["charges"]["charged"], report["charges"]["not_charged"]) == (4, 0)


def test_a_run_played_alone_whose_agent_cannot_be_reached_stops_and_exits_1(tmp_path):
    out = desk.runs_of(tmp_path) / "unreached"
    with _failing():
        played = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir",
                                    str(out), "--agent-version", "desk-v1", "--per-scenario", "4",
                                    "--max-parallelism", "1", "--otlp-port", "0",
                                    "--spans-wait-seconds", "0", "--no-judge"])
    assert played["code"] == 1
    summary = json.loads(played["stdout"])
    assert "result" not in summary
    assert summary["run_summary"]["unreachable"] == {"error": NOT_REACHED, "not_played": 3}
    assert "run: the run stopped because the connection check failed" in played["stderr"]


def test_a_run_played_alone_with_an_episode_the_agent_failed_says_so_and_exits_0(tmp_path):
    out = desk.runs_of(tmp_path) / "one_failed"
    with _failing(on={2}):
        played = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir",
                                    str(out), "--agent-version", "desk-v1", "--per-scenario", "4",
                                    "--max-parallelism", "1", "--otlp-port", "0",
                                    "--spans-wait-seconds", "0", "--no-judge"])
    assert played["code"] == 0, played["stderr"]
    assert ("1 of the 4 conversations in " in played["stderr"]
            and " weren't played: the agent never replied. Why: " in played["stderr"])


def test_a_run_whose_episodes_broke_their_requirements_exits_0_once_its_report_is_written(tmp_path):
    played = play(tmp_path, desk.runs_of(tmp_path) / "played")
    assert played["code"] == 0, played["stderr"]
    assert "report: 3 flags; 2 answers undecided, each named in " in played["stderr"]
    assert "measured nothing" not in played["stderr"]


def test_a_resume_that_plays_episodes_into_a_run_exits_0(tmp_path):
    out = desk.runs_of(tmp_path) / "cut"
    cut = stopped_by_its_deadline(tmp_path, out, customer=Held(hold=CONVERSATIONS[0][0]))
    # The deadline stopped the run before any episode finished: it says so.
    assert cut["code"] == 1 and "measured nothing" not in cut["stderr"]
    assert json.loads(cut["stdout"])["run_summary"]["played"] == 0
    resumed = resume(tmp_path, out, customer=Customer())
    assert desk.concluded(resumed), resumed["stderr"]
    assert len(list(read_jsonl(out / "episodes.jsonl"))) == 4
