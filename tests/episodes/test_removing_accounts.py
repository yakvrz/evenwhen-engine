"""The accounts a run makes, removed by the package's ``delete_account``: once each, after the
attempt's last snapshot is read, however the attempt ended; a removal that fails changes no
result, is said once and is kept in the summary; and a run that stops removes the accounts still
standing."""
from __future__ import annotations

import json
import threading

import pytest

from collected import Collected
from conftest import inline_package, inline_scenario, planned_row, write_planned
from evenwhen.authoring import Reply, brief, scenario
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.data import read_json_object_or_none as read_json
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.sources import AgentSource
from evenwhen.runs import artifacts as run_artifacts
from hosted import with_code


class _Model:
    """The simulated user's model: it says hello, then stops, each time it is asked."""

    model = "counterpart-model"

    def __init__(self) -> None:
        self.asked = 0

    def complete_with_metadata(self, prompt: str, *, system: str, session: str | None = None,
                               cached_prefix: int = 0) -> ProviderCompletion:
        self.asked += 1
        said = ({"next": "continue", "message": "Hello."} if self.asked % 2
                else {"next": "stop"})
        return ProviderCompletion(output=json.dumps(said), model="counterpart-model",
                                  input_tokens=10, output_tokens=5)

    def to_run_parameters(self) -> dict:
        return {"provider": "queued", "model": "counterpart-model"}


class _Systems:
    """The operator's systems, in memory: each account made and read, and the order of every
    call, so a test sees that an account is removed only once its last read is done."""

    def __init__(self, *, failing_reads: tuple[int, ...] = (), removal_fails: bool = False):
        self.accounts: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.reads = 0
        self.failing_reads = failing_reads
        self.removal_fails = removal_fails
        self._lock = threading.Lock()

    def create_account(self, session_id, seed):
        with self._lock:
            self.accounts[session_id] = {"orders": []}
            self.calls.append(("create", session_id))
        return session_id

    def snapshot(self, account):
        with self._lock:
            self.reads += 1
            self.calls.append(("read", account))
            if self.reads in self.failing_reads:
                raise ConnectionError("the store did not answer")
            return {"orders": list(self.accounts[account]["orders"])}

    def delete_account(self, account):
        with self._lock:
            self.calls.append(("remove", account))
            if self.removal_fails:
                raise ConnectionError("the store refused the delete")
            del self.accounts[account]


def _package(systems: _Systems, *, scenarios=None, reply=None):
    return with_code(inline_package(name="removing", scenarios=scenarios, reply=reply),
                     create_account=systems.create_account, reader=systems.snapshot,
                     remover=systems.delete_account)


def _play(tmp_path, package, rows=None, observer=None, max_parallelism=1):
    out = tmp_path / "run"
    plan = write_planned(out / run_artifacts.PLANNED_EPISODES, rows or [planned_row()])
    return play_episodes(observer=observer or Collected(), package=package, planned_path=plan,
                         run_dir=out,
                         players=Players(AgentSource(package.reply, agent_version="desk-v1"),
                                         ModelSimulatedUser(_Model())),
                         limits=PlayingLimits(max_turns=4, max_parallelism=max_parallelism),
                         spans=Spans())


def _removed_after_its_last_read(systems: _Systems) -> None:
    """Each account made is removed once, and nothing reads it after."""
    made = [account for call, account in systems.calls if call == "create"]
    assert sorted(account for call, account in systems.calls if call == "remove") == sorted(made)
    for account in made:
        theirs = [call for call, one in systems.calls if one == account]
        assert theirs[-1] == "remove" and theirs.count("remove") == 1


def test_each_account_is_removed_once_after_its_last_snapshot(tmp_path):
    systems = _Systems()
    result = _play(tmp_path, _package(systems),
                   rows=[planned_row(), planned_row(episode="episode_002", number=2)])
    assert len(result["episodes"]) == 2
    _removed_after_its_last_read(systems)
    assert systems.accounts == {}
    summary = read_json(tmp_path / "run" / run_artifacts.EPISODES_SUMMARY)
    assert summary["environment"]["accounts_not_removed"] == []


def test_an_attempt_played_again_removes_the_account_of_the_one_that_failed(tmp_path):
    """The first snapshot of the first attempt fails, before the agent replied: the attempt
    isn't kept, its account is removed all the same, and the attempt played again on a fresh
    account removes that one too."""
    systems = _Systems(failing_reads=(1,))
    [row] = _play(tmp_path, _package(systems))["episodes"]
    assert len(row["failed_attempts"]) == 1
    assert [call for call, _ in systems.calls].count("create") == 2
    _removed_after_its_last_read(systems)


@scenario
def a_body_that_faults(account):
    """A body that reads what the account does not hold."""
    brief("You ask.", {"your order": account["orders"][0]})


def test_the_account_of_a_scenario_whose_body_faulted_is_removed(tmp_path):
    systems = _Systems()
    result = _play(tmp_path, _package(systems, scenarios=[a_body_that_faults]),
                   rows=[planned_row(scenario=a_body_that_faults.name)])
    assert result["summary"]["faulted"]
    _removed_after_its_last_read(systems)


def test_a_removal_that_fails_changes_no_result_and_is_said_once_and_kept(tmp_path):
    systems = _Systems(removal_fails=True)
    told = Collected()
    result = _play(tmp_path, _package(systems),
                   rows=[planned_row(), planned_row(episode="episode_002", number=2)],
                   observer=told)
    assert [row["status"] for row in result["episodes"]] == ["completed", "completed"]
    kept = read_json(tmp_path / "run" / run_artifacts.EPISODES_SUMMARY)[
        "environment"]["accounts_not_removed"]
    assert sorted(one["session_id"] for one in kept) == sorted(
        row["session_id"] for row in result["episodes"])
    assert {one["error"] for one in kept} == {
        "delete_account raised ConnectionError: the store refused the delete"}
    assert {one["account"] for one in kept} == {row["account"] for row in result["episodes"]}
    [said] = [one for one in told.stated if "didn't remove" in one]
    assert said.startswith("warning: delete_account didn't remove 2 test accounts, which may "
                           "still be in your systems. Every conversation's result stands. "
                           "They're listed under environment.accounts_not_removed in "
                           "episodes_summary.json: ")


def test_a_run_stopped_by_an_interrupt_removes_the_accounts_still_standing(tmp_path):
    """Two conversations at once: one is still waiting on the agent when the other's agent is
    interrupted. The run stops, and removes the waiting one's account as well as its own,
    saying nothing was left."""
    systems = _Systems()
    waiting, release = threading.Event(), threading.Event()

    def reply(messages, session_id, account, traceparent):
        if not waiting.is_set():
            waiting.set()
            release.wait(10)
            return Reply(text="Too late.")
        waiting.wait(10)
        raise KeyboardInterrupt

    told = Collected()
    try:
        with pytest.raises(KeyboardInterrupt):
            _play(tmp_path, _package(systems, reply=reply,
                                     scenarios=[inline_scenario()]),
                  rows=[planned_row(), planned_row(episode="episode_002", number=2)],
                  observer=told, max_parallelism=2)
        assert systems.accounts == {}
        assert [call for call, _ in systems.calls].count("remove") == 2
        assert not any("didn't remove" in one for one in told.stated)
    finally:
        release.set()


def test_a_run_stopped_by_an_interrupt_says_which_accounts_it_could_not_remove(tmp_path):
    systems = _Systems(removal_fails=True)

    def reply(messages, session_id, account, traceparent):
        raise KeyboardInterrupt

    told = Collected()
    with pytest.raises(KeyboardInterrupt):
        _play(tmp_path, _package(systems, reply=reply), observer=told)
    [said] = [one for one in told.stated if "didn't remove" in one]
    assert "didn't remove 1 test account" in said
    assert "The run stopped before it wrote its summary, so this is their only record" in said
