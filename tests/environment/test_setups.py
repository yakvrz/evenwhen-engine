"""Each episode's account, from the runner's side: created with the attempt's
session id, set up by its scenario's body, snapshotted at every boundary with
each snapshot written down as it came back, and what a failed account, body
or snapshot leaves."""
from __future__ import annotations

import pytest

from evenwhen.authoring import brief, scenario
from evenwhen.core import contracts
from evenwhen.environment import states
from evenwhen.environment.setups import Setups
from evenwhen.package.host import CodeFaulted
from evenwhen.package.in_process import Code, Environment, InProcess
from evenwhen.package.loaded import StepFailed
from evenwhen.package.loader import load
from evenwhen.runs.evidence import read_snapshots
from four_files import ORDER_DESK

NAMES = ("the desk", "the customer")
RECORDS = load(ORDER_DESK).records
NOW = "2026-09-30T10:00:00+00:00"


class Desk:
    """An order desk held in memory: each account one customer and their
    orders; ``failing`` the snapshots, counted from zero, that raise."""

    def __init__(self) -> None:
        self.accounts: dict[str, dict] = {}
        self.opened: list[tuple[str, int]] = []
        self.failing: set[int] = set()
        self.refusing = False
        self._read = 0

    def create_account(self, session_id, seed):
        if self.refusing:
            raise RuntimeError("the desk answered 500")
        self.opened.append((session_id, seed))
        self.accounts[session_id] = {"customer": {"name": "Ann Lee", "email": "ann@example.com"},
                                     "orders": []}
        return session_id

    def place_order(self, account, status):
        order = {"order_id": "W4400", "status": status, "total": 42.0, "placed": NOW,
                 "note": None}
        self.accounts[account]["orders"].append(order)
        return order

    def snapshot(self, account):
        self._read += 1
        if self._read - 1 in self.failing:
            raise RuntimeError("the desk answered 500")
        return {"now": NOW, **self.accounts[account]}

    def environment(self) -> Environment:
        return Environment(create_account=self.create_account, reader=self.snapshot,
                           records=RECORDS)


DESK = Desk()


@scenario
def asks_about_a_shipped_order(account):
    """A customer asks after an order that has shipped."""
    order = DESK.place_order(account, status="shipped")
    brief("You ask where your order is.", {"your order": order})


def _setups(tmp_path, desk, *scenarios):
    """The setups of the desk's accounts, ``scenarios`` beside the desk's own run by a host in
    this process."""
    host = InProcess(Code(scenarios=(asks_about_a_shipped_order, *scenarios)), RECORDS, None)
    return Setups(desk.environment(), host=host, snapshots_dir=tmp_path / "snapshots",
                  names=NAMES, manners=(), speaks=False, clock=lambda: NOW)


def _create(setups, attempt="c-1__attempt_1", session="fresh-1"):
    return setups.create(episode="c-1", attempt=attempt, session=session, seed=7,
                         scenario=asks_about_a_shipped_order)


@pytest.fixture
def desk():
    DESK.__init__()
    return DESK


def test_an_episode_is_snapshotted_when_its_body_finishes_after_each_turn_and_at_its_end(
        tmp_path, desk):
    setups = _setups(tmp_path, desk)
    setup = _create(setups)
    # The account is created under the attempt's session id and the
    # episode's seed.
    assert (setup.account, desk.opened) == ("fresh-1", [("fresh-1", 7)])
    handed = setups.set_up(setup, asks_about_a_shipped_order)
    assert handed.text == "You ask where your order is."
    assert handed.given == {"your order": desk.accounts["fresh-1"]["orders"][0]}
    # The desk acts on the account through its own tools, on its turn.
    desk.accounts["fresh-1"]["orders"][0]["note"] = "Asked after."
    setups.after_turn(setup, 2)
    assert setups.finish(setup) == {"snapshots": 3}
    setups.adopt("c-1__attempt_1")
    rows = read_snapshots(tmp_path / "snapshots" / "c-1__attempt_1.jsonl")
    assert [(row["boundary"], row["turn"]) for row in rows] == [
        (states.START, None), (states.AFTER_TURN, 2), (states.END, None)]
    assert [row["seq"] for row in rows] == [0, 1, 2]
    assert rows[0]["state"]["orders"][0]["status"] == "shipped"
    assert rows[1]["state"]["orders"][0]["note"] == "Asked after."
    assert all(row["schema"] == contracts.SNAPSHOT_ROW_SCHEMA for row in rows)
    assert {row["episode_id"] for row in rows} == {"c-1"}
    assert setups.snapshot_rows() == rows


def test_an_error_in_the_scenarios_body_is_raised_as_a_fault_and_no_snapshot_is_taken(
        tmp_path, desk):
    @scenario
    def a_broken_body(account):
        """A body that reads an order the account does not have."""
        brief("You ask.", {"your order": desk.accounts[account]["orders"][0]})

    setups = _setups(tmp_path, desk, a_broken_body)
    setup = _create(setups)
    with pytest.raises(CodeFaulted, match="^IndexError: list index out of range$") as raised:
        setups.set_up(setup, a_broken_body)
    assert raised.value.fault.where == "test_setups.py:121"
    assert read_snapshots(setup.snapshots_path) == []


@pytest.mark.parametrize("calls, why", [
    (0, "never calls brief"),
    (2, r"brief\(...\) is called a second time"),
])
def test_a_body_that_briefs_the_counterpart_other_than_once_is_an_error(
        tmp_path, desk, calls, why):
    @scenario
    def briefs(account):
        """A body that briefs the counterpart a given number of times."""
        for _ in range(calls):
            brief("You ask.", {})

    setups = _setups(tmp_path, desk, briefs)
    with pytest.raises(CodeFaulted, match=why):
        setups.set_up(_create(setups), briefs)


def test_a_snapshot_that_fails_raises_and_writes_nothing(tmp_path, desk):
    desk.failing = {1}
    setups = _setups(tmp_path, desk)
    setup = _create(setups)
    setups.set_up(setup, asks_about_a_shipped_order)
    with pytest.raises(StepFailed, match="snapshot raised RuntimeError: the desk answered 500"):
        setups.after_turn(setup, 1)
    assert [row["boundary"] for row in read_snapshots(setup.snapshots_path)] == [
        states.START]


def test_records_at_the_start_outside_RECORDS_raise(tmp_path, desk, monkeypatch):
    """The setup made the records at the start, before the agent acted: they
    fit ``RECORDS``, or the attempt fails."""
    read = desk.snapshot
    monkeypatch.setattr(desk, "snapshot", lambda account: {**read(account), "orders": [
        {**one, "total": "forty"} for one in read(account)["orders"]]})
    setups = _setups(tmp_path, desk)
    setup = _create(setups)
    with pytest.raises(StepFailed, match="snapshot returned records that `RECORDS` doesn't allow"):
        setups.set_up(setup, asks_about_a_shipped_order)
    assert read_snapshots(setup.snapshots_path) == []


def test_records_the_agent_left_outside_RECORDS_are_written_as_they_came_back(
        tmp_path, desk):
    """After the agent acted, the records hold what it did, in whatever
    shape: an agent version that writes a value ``RECORDS`` did not foresee leaves
    the evidence the run is there to read."""
    setups = _setups(tmp_path, desk)
    setup = _create(setups)
    setups.set_up(setup, asks_about_a_shipped_order)
    desk.accounts["fresh-1"]["orders"][0]["total"] = "forty"
    setups.after_turn(setup, 1)
    setups.finish(setup)
    taken = read_snapshots(setup.snapshots_path)
    assert [row["boundary"] for row in taken] == [states.START, states.AFTER_TURN, states.END]
    assert [row["state"]["orders"][0]["total"] for row in taken] == [42.0, "forty", "forty"]


def test_an_account_that_cannot_be_created_raises(tmp_path, desk):
    desk.refusing = True
    with pytest.raises(StepFailed, match="create_account raised RuntimeError: the desk "
                                         "answered 500"):
        _create(_setups(tmp_path, desk))


def test_an_attempt_creates_one_account(tmp_path, desk):
    setups = _setups(tmp_path, desk)
    _create(setups)
    with pytest.raises(ValueError, match="an attempt creates one"):
        _create(setups, session="fresh-2")


def test_the_runs_snapshots_are_the_adopted_attempts_and_each_attempt_keeps_its_own_file(
        tmp_path, desk):
    setups = _setups(tmp_path, desk)
    first = _create(setups)
    setups.set_up(first, asks_about_a_shipped_order)
    setups.finish(first)
    setups.discard("c-1__attempt_1")
    setups.finish(_create(setups, attempt="c-1__attempt_2", session="fresh-2"), played=False)
    setups.adopt("c-1__attempt_2")
    assert setups.snapshot_rows() == []
    # The failed attempt's own file stays on disk for diagnosis, named by it.
    assert len(read_snapshots(tmp_path / "snapshots" / "c-1__attempt_1.jsonl")) == 2
    assert not (tmp_path / "snapshots" / "c-1.jsonl").exists()


def test_a_snapshot_row_is_tied_to_its_boundary():
    with pytest.raises(ValueError, match="a snapshot after a turn names that turn, and only "
                                         "it does"):
        states.snapshot_row(episode="c", seq=0, at="t", boundary=states.AFTER_TURN, state={})
    with pytest.raises(ValueError, match="a snapshot after a turn names that turn, and only "
                                         "it does"):
        states.snapshot_row(episode="c", seq=0, at="t", boundary=states.START, turn=1,
                            state={})
    with pytest.raises(ValueError, match="boundary must be one of"):
        states.snapshot_row(episode="c", seq=0, at="t", boundary="middle", state={})
