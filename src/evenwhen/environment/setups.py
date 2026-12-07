"""Each episode's account, as Evenwhen makes it: the account created, the
scenario's body run against it, its snapshots taken at their boundaries, and
every snapshot written down.

The package's own code creates, sets up and reads it. Each attempt at an
episode calls ``create_account`` once, with the attempt's own session id and
the episode's seed; what it returns is the attempt's account: what ``reply``
is handed, what the scenario's body sets up, and what ``snapshot`` reads. An
episode whose attempt failed to run is played again under a fresh session id
and creates a fresh account, so neither the agent nor the environment
inherits the failed attempt's; its seed is the episode's, so the account is
drawn alike.

Every attempt's snapshots are written to a file of their own, named by the
attempt, and each row names the episode. The run's snapshots are those of
the attempt it adopts; a discarded attempt's file stays for diagnosis.
The files are written where the stage plays, and once it finishes, those of
the episodes it kept go where it keeps them (:meth:`Setups.keep`).

When a snapshot is taken: when the scenario's body finishes, after each of
the agent's turns, and at the end. The calls of one turn share the snapshots
either side of it: Evenwhen takes them between turns only.

``create_account`` or a snapshot that fails, or an account that holds what
JSON cannot carry as ``create_account`` returns it or as the scenario's body
leaves it, raises :class:`StepFailed`, the operator's systems' failure:
before the agent replied it fails the attempt, which is played again, and
after, it ends the episode (`episodes/one_episode.py`). The scenario's body is
the author's code, run by the package's host (`package/host.py`): an error in it is raised as
:class:`~evenwhen.package.host.CodeFaulted`, a fault in the package.

A run stopped by its deadline stops its setups: no account is created and no
snapshot written after it, so the files the run records hold still, and the
attempts at the episodes it did not finish are removed, files and all.

An attempt's account is removed once, after its last records are read, where
the package removes accounts, by ``environment.py``'s ``delete_account`` or its
registration's tear-down hook (:meth:`Setups.tear_down`): whatever the end,
and whatever it answers, since nothing of the episode rests on it. An account
that was made is removed even where its set-up then failed the attempt, as a
test fixture's teardown runs once its setup returned; a set-up that made none
leaves nothing to remove. Where removing it fails, the failure is returned as
:class:`NotRemoved`, for the caller to say and record. A run that stops removes
the accounts still standing once it has stopped writing snapshots
(:meth:`Setups.remove_standing`), and names those still being made
(:meth:`Setups.being_made`), which it cannot.
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.authoring.scenario import Brief
from evenwhen.core.call_log import now_iso
from evenwhen.environment.states import (
    AFTER_TURN,
    END,
    START,
    append_snapshots,
    snapshot_row,
)
from evenwhen.package.host import PackageHost
from evenwhen.package.loaded import ScenarioData, StepFailed, carried
from evenwhen.runs.evidence import read_snapshots

#: Why an attempt fails once its run has stopped.
_STOPPED = "the run stopped at its deadline"


@dataclass(frozen=True)
class NotRemoved:
    """An account the package's removal failed on: the episode and the attempt it was made
    for, the session it was made under, the account, and what failed."""

    episode: str
    attempt: str
    session: str
    account: Any
    error: str

    def as_json(self) -> dict[str, Any]:
        return {"episode": self.episode, "attempt": self.attempt, "session_id": self.session,
                "account": self.account, "error": self.error}


@dataclass
class Setup:
    """One attempt's account: the episode, the attempt, the account
    ``create_account`` returned, where its snapshots are written, the session
    it was created under, and, once the scenario's body has set it up, the
    account as JSON carries it, which the episode's row keeps."""

    episode: str
    attempt: str
    account: Any
    snapshots_path: Path
    session: str
    recorded: Any = None
    _taken: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def next_seq(self) -> int:
        with self._lock:
            self._taken += 1
            return self._taken - 1


class Setups:
    """A stage's accounts: one per attempt at an episode, created, set up,
    snapshotted at their boundaries and finished, with the snapshots each
    finished attempt took kept until the stage adopts or discards it. ``environment`` reaches
    the accounts and their records (:attr:`~evenwhen.package.loaded.Package.environment`), and
    ``host`` runs the scenarios' bodies."""

    def __init__(self, environment: Any, *, host: PackageHost, snapshots_dir: str | Path,
                 names: tuple[str, str], manners: Sequence[str], speaks: bool,
                 clock: Callable[[], str] = now_iso,
                 kept_dir: str | Path | None = None) -> None:
        self.environment = environment
        self.host = host
        self.snapshots_dir = Path(snapshots_dir)
        #: Where :meth:`keep` moves the files of the episodes kept, and where
        #: an attempt already kept is found; where the stage plays by default.
        self.kept_dir = Path(kept_dir) if kept_dir is not None else self.snapshots_dir
        self.names = names
        #: The package's ``MANNERS``, among which a scenario's body may name
        #: those its episodes draw from.
        self.manners = tuple(manners)
        #: Whether the package declares ``speaks``, without which a
        #: scenario's body gives no ``interrupts`` or ``pauses``.
        self.speaks = speaks
        self.clock = clock
        self._lock = threading.Lock()
        self._stopped = False
        #: Every attempt started, by the episode it is an attempt at.
        self._started: dict[str, str] = {}
        #: The snapshots of each finished attempt, until it is adopted or
        #: discarded: an attempt that failed to run is not an observation.
        self._finished: dict[str, list[dict[str, Any]]] = {}
        #: The snapshots of each adopted attempt: the run's.
        self._adopted: dict[str, list[dict[str, Any]]] = {}
        #: Every attempt's setup, until its account is removed.
        self._standing: dict[str, Setup] = {}
        #: Each attempt whose account is being made, by the episode it is an attempt at, with
        #: its session.
        self._making: dict[str, tuple[str, str]] = {}

    def create(self, *, episode: str, attempt: str, session: str, seed: int,
               scenario: ScenarioData) -> Setup:
        """One attempt's account at an episode of ``scenario``, created with
        the attempt's ``session`` id and the episode's ``seed``."""
        snapshots_path = self.snapshots_dir / f"{attempt}.jsonl"
        with self._lock:
            if self._stopped:
                raise StepFailed(_STOPPED)
            if (attempt in self._started or snapshots_path.exists()
                    or (self.kept_dir / snapshots_path.name).exists()):
                raise ValueError(f"attempt {attempt!r} already has an account — an attempt "
                                 "creates one")
            self._started[attempt] = episode
            self._making[attempt] = (episode, session)
        try:
            account = self.environment.account(session, seed, scenario)
        except StepFailed as failed:
            with self._lock:
                self._making.pop(attempt, None)
                if failed.made is not None:
                    self._standing[attempt] = Setup(
                        episode=episode, attempt=attempt, account=failed.made,
                        snapshots_path=snapshots_path, session=session)
            raise
        setup = Setup(episode=episode, attempt=attempt, account=account,
                      snapshots_path=snapshots_path, session=session)
        with self._lock:
            self._making.pop(attempt, None)
            self._standing[attempt] = setup
            if self._stopped:
                raise StepFailed(_STOPPED)
            snapshots_path.parent.mkdir(parents=True, exist_ok=True)
            snapshots_path.touch()
        return setup

    def set_up(self, setup: Setup, scenario: ScenarioData) -> Brief:
        """Run ``scenario``'s body on the attempt's account, keep the account
        as JSON carries it as the body left it, and take the start snapshot:
        the brief the body handed."""
        brief, setup.account = self.host.set_up(scenario.name, setup.account, self.names,
                                                self.manners, self.speaks)
        setup.recorded = carried(setup.account, "the scenario's body left")
        self._take(setup, START)
        return brief

    def after_turn(self, setup: Setup, turn: int) -> None:
        """The snapshot after the episode's turn ``turn``, counted from one."""
        self._take(setup, AFTER_TURN, turn=turn)

    def finish(self, setup: Setup, *, played: bool = True) -> dict[str, Any]:
        """Take the last snapshot, unless the episode was never played, and
        return what its row records of the account: how many snapshots were
        taken. The snapshots are re-read from disk: what is summarized is what
        a later stage reads."""
        if played:
            self._take(setup, END)
        taken = read_snapshots(setup.snapshots_path)
        with self._lock:
            if setup.attempt in self._finished or setup.attempt in self._adopted:
                raise RuntimeError(f"attempt {setup.attempt!r} was finished more than once")
            self._finished[setup.attempt] = taken
        return {"snapshots": len(taken)}

    def tear_down(self, attempt: str) -> NotRemoved | None:
        """Remove the account of ``attempt``, where it has one standing, once its last
        records are read: what failed, or None. A failure changes nothing of the episode: the
        caller says so."""
        with self._lock:
            setup = self._standing.pop(attempt, None)
        return None if setup is None else self._removed(setup)

    def remove_standing(self) -> list[NotRemoved]:
        """Stop, and remove every account still standing: those of the attempts a stopped run
        was playing, none of whose snapshots is written once it has stopped. What failed, each
        account once."""
        with self._lock:
            self._stopped = True
            standing, self._standing = list(self._standing.values()), {}
        return [one for one in map(self._removed, standing) if one is not None]

    def being_made(self) -> list[NotRemoved]:
        """The attempts whose account is still being made, which nothing removes if the process
        ends now, each as an account not removed."""
        with self._lock:
            making = dict(self._making)
        return [NotRemoved(episode=episode, attempt=attempt, session=session, account=None,
                           error="the run stopped while the account was being made")
                for attempt, (episode, session) in making.items()]

    @property
    def removes(self) -> bool:
        """Whether the package removes the accounts it makes."""
        return self.environment.removed_by is not None

    def _removed(self, setup: Setup) -> NotRemoved | None:
        try:
            self.environment.tear_down(setup.account, setup.session)
        except StepFailed as failed:
            return NotRemoved(episode=setup.episode, attempt=setup.attempt,
                              session=setup.session, account=setup.account, error=str(failed))
        return None

    def discard(self, attempt: str) -> None:
        """Leave one attempt out of the run's snapshots. Its own file stays on
        disk for diagnosis."""
        with self._lock:
            self._finished.pop(attempt, None)

    def adopt(self, attempt: str) -> None:
        """Keep one finished attempt's snapshots as the run's: the episode's
        evidence, whichever attempt obtained it."""
        with self._lock:
            taken = self._finished.pop(attempt, None)
            if taken is None:
                raise RuntimeError(f"attempt {attempt!r} has not finished")
            self._adopted[attempt] = taken

    def stop(self) -> None:
        """Create no more accounts and write no more snapshots: each attempt
        that asks for one after this fails. A snapshot being written finishes
        first."""
        with self._lock:
            self._stopped = True

    def keep(self, episodes: Collection[str]) -> dict[Path, Path]:
        """Stop, remove every attempt at an episode not in ``episodes``, its
        file with it: an attempt at an episode the stage did not finish, of
        which it keeps nothing, so that a later stage plays it afresh. Returns
        where the file of each attempt at ``episodes`` goes in
        :attr:`kept_dir`, by the file: the stage moves them there once it
        has recorded them."""
        moves: dict[Path, Path] = {}
        with self._lock:
            self._stopped = True
            for attempt, episode in self._started.items():
                written = self.snapshots_dir / f"{attempt}.jsonl"
                if episode not in episodes:
                    self._finished.pop(attempt, None)
                    self._adopted.pop(attempt, None)
                    written.unlink(missing_ok=True)
                elif written.exists() and written.parent != self.kept_dir:
                    moves[self.kept_dir / written.name] = written
        return moves

    def snapshot_rows(self) -> list[dict[str, Any]]:
        """Every snapshot of every adopted attempt, in an order that does not
        depend on which episode finished first."""
        with self._lock:
            rows = [row for taken in self._adopted.values() for row in taken]
        return sorted(rows, key=lambda row: (str(row.get("episode_id")),
                                             int(row.get("seq") or 0)))

    def _take(self, setup: Setup, boundary: str, *, turn: int | None = None) -> None:
        """One snapshot at one boundary, written down as it came back: the
        start's checked against ``RECORDS``, each later one as the agent left
        the records."""
        taken = (self.environment.snapshot if boundary == START
                 else self.environment.read)(setup.account, setup.session)
        row = snapshot_row(episode=setup.episode, seq=setup.next_seq(), at=self.clock(),
                           boundary=boundary, turn=turn, state=taken)
        with self._lock:
            if self._stopped:
                raise StepFailed(_STOPPED)
            append_snapshots(setup.snapshots_path, [row])
