"""An attempt's account: created and set up by the scenario's body through the
package's hooks, and finished once the attempt ends; and the ways an attempt
fails outside its turns."""
from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any

from evenwhen.authoring.scenario import Brief
from evenwhen.core import endings
from evenwhen.core.contracts import ATTRIBUTED_TO_EVENWHEN, ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS
from evenwhen.core.json_contracts import required_str
from evenwhen.environment.setups import Setup, Setups
from evenwhen.episodes import FAILED_STOP, SNAPSHOT_FAILED, attempt_id
from evenwhen.episodes.planned import setup_seed
from evenwhen.package.host import CodeFaulted
from evenwhen.package.loaded import ScenarioData, StepFailed
from evenwhen.package.running import fault_of


class ScenarioFaulted(Exception):
    """An attempt at an episode whose scenario's body faulted before any
    turn: an error in it, or a body that called ``brief`` twice or not at
    all. Nothing was played, so there is no row, and the body is the
    package's code, so another attempt would fault again; the run summary
    names the fault and where it is."""

    def __init__(self, error: str, where: str) -> None:
        super().__init__(error)
        self.error = error
        self.where = where


class AttemptFailed(Exception):
    """An attempt that is not kept: one in which, outside any turn and
    before the agent replied, ``create_account`` failed, the scenario's body
    left an account JSON cannot carry, or a snapshot failed, the operator's
    systems' failure; or one the run stopped in, or a call whose recording
    the transcriber never transcribed, Evenwhen's. The failure is
    ``charged_to`` whose it is, and the episode is played again under a
    fresh session id, unless ``again`` is false: a call is not played again
    for its transcriber. A snapshot that fails once the agent has replied
    fails no attempt: it ends the episode, which is kept
    (``snapshot_failed``)."""

    def __init__(self, reason: str,
                 charged_to: str = ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS, *,
                 again: bool = True) -> None:
        super().__init__(reason)
        self.charged_to, self.again = charged_to, again


#: Why an attempt the run stopped in is not kept.
RUN_STOPPED = "the run stopped before the conversation ended"


def finished(row: dict[str, Any], setup: Setup, setups: Setups,
              stop: threading.Event | None) -> dict[str, Any]:
    """An episode's ``row`` once its account is finished: the snapshot at
    the end taken, unless one already failed, and how many were taken
    recorded. Where the snapshot at the end fails after the agent replied,
    the episode ends on it, however it ended before: ``snapshot_failed``,
    its ``reason`` what failed, and a call's ``speech`` names no snapshot at
    its end. Where it fails before the agent replied, or once the run has
    stopped, raises :class:`AttemptFailed`."""
    unread = row["stop_reason"] == SNAPSHOT_FAILED
    try:
        row.update(setups.finish(setup, played=not unread))
    except StepFailed as failed:
        if stop is not None and stop.is_set():
            raise AttemptFailed(RUN_STOPPED, ATTRIBUTED_TO_EVENWHEN) from failed
        if not endings.held(row):
            raise AttemptFailed(str(failed)) from failed
        row.update(status=FAILED_STOP, stop_reason=SNAPSHOT_FAILED, stopped_by=None,
                   reason=str(failed))
        if row.get("speech") is not None:
            row["speech"]["snapshots"] = row["speech"]["snapshots"][:-1]
        row.update(setups.finish(setup, played=False))
    return row


def set_up_account(*, planned: Mapping[str, Any], scenario: ScenarioData, attempt: int,
                   session: str, setups: Setups) -> tuple[Setup, Brief]:
    """One attempt's account, as an episode's is made: created with
    ``session`` and the seed of ``planned``, the episode ``scenario``
    plays, and set up by the scenario's body; and the brief the body
    handed. ``create_account`` or the snapshot at the start that fails
    raises :class:`AttemptFailed`; a body that faults raises
    :class:`ScenarioFaulted`, its attempt finished unplayed and
    discarded."""
    episode_id = required_str(planned, "episode", "planned conversation")
    attempt_name = attempt_id(episode_id, attempt)
    try:
        setup = setups.create(episode=episode_id, attempt=attempt_name, session=session,
                              seed=setup_seed(scenario.name, planned["number"]),
                              scenario=scenario)
    except StepFailed as failed:
        raise AttemptFailed(str(failed)) from failed
    try:
        return setup, setups.set_up(setup, scenario)
    except StepFailed as failed:
        raise AttemptFailed(str(failed)) from failed
    except Exception as error:
        setups.finish(setup, played=False)
        setups.discard(attempt_name)
        fault = error.fault if isinstance(error, CodeFaulted) else fault_of(scenario.name, error)
        raise ScenarioFaulted(fault.error, fault.where or scenario.defined_at) from error
