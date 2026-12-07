"""Play episodes: each on a fresh account the scenario's body sets up, the
counterpart and the agent asked for their turns in order, the counterpart
first unless ``agent.py`` says the agent opens, what each returns recorded,
and the account read (``episodes/one_episode.py``). The agent's turns are made in
``episodes/sources.py``, and the simulated user of a chat conversation is reached through
``episodes/simulated_user.py``; what a planned episode looks like lives beside them in
``planned.py``.

A run plays under its command's deadline. Once a few episodes have
finished, it says when the playing ends at the pace so far against the
deadline. When the deadline passes it starts no more episodes, stops
those in flight, keeping nothing of them, and writes what finished as a
whole pass; the planned episodes it did not play are left for a later pass
over the same run (``resume``), which plays those, and those that failed
before the agent replied, and writes the run again as one record."""
from __future__ import annotations

import concurrent.futures
import contextvars
import json
import math
import shutil
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.core import endings, provider_transport, stage_markdown
from evenwhen.core.call_log import CallLog
from evenwhen.core.contracts import (
    ATTRIBUTED_TO_EVENWHEN,
    ATTRIBUTED_TO_THE_AGENT,
    ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS,
    EPISODES_SUMMARY_SCHEMA,
    FAILED_TO_RUN_SCHEMA,
    MODEL_FIDELITY_SCHEMA,
    REGISTRATION_SCHEMA,
)
from evenwhen.core.data import write_json, write_jsonl
from evenwhen.core.json_contracts import required_str
from evenwhen.core.observer import Observer
from evenwhen.core.progress import Progress
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import listed
from evenwhen.environment.setups import Setups
from evenwhen.episodes import (
    ACCEPTED,
    FAILED_STOP,
    MAX_ATTEMPTS,
    attempt_id,
    earlier_passes,
    model_fidelity,
    session_id,
)
from evenwhen.episodes.account_setup import AttemptFailed, ScenarioFaulted
from evenwhen.episodes.attempt import PassContext
from evenwhen.episodes.attempts_begun import AttemptsBegun, last_attempts
from evenwhen.episodes.deadline import Pace
from evenwhen.episodes.one_episode import play_one
from evenwhen.episodes.pass_summary import calls_summary, turns_summary
from evenwhen.episodes.planned import load_planned
from evenwhen.episodes.run_messages import (
    say_not_removed,
    say_the_system_under_test,
    say_what_went_wrong,
    say_where_the_records_are_large,
)
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.start_checks import FirstConversation, Reaching
from evenwhen.episodes.stops import ServiceFailed, Stops
from evenwhen.package.loaded import Package
from evenwhen.runs import artifacts as run_artifacts

#: How a sentence says whose a failed attempt is, where the record's words read otherwise.
_WHOSE_SAID = {ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS: "your systems"}


def play_episodes(
    *,
    package: Package,
    planned_path: str | Path,
    run_dir: str | Path,
    players: Players,
    limits: PlayingLimits,
    spans: Spans,
    resume: bool = False,
    publish: bool = True,
    reach: Callable[[], str] | None = None,
    observer: Observer,
) -> dict[str, Any]:
    """Play every episode ``planned_path`` holds (each one in ``play_one``) by the
    ``players``, up to the ``limits``' parallelism at once on a thread pool, and write
    what was played into ``run_dir``, as :class:`_Pass` says; each as one call by the
    simulated caller where the conversations are spoken, its call lasting at most the limits'
    ``max_call_seconds``, its recording kept by the caller once the pass is published. The
    limits' ``max_turns`` bounds a text episode alone.

    Where the limits' deadline passes before every episode has finished, the pass
    finishes there: no episode starts after it, and each in flight is
    stopped at its next turn and kept nowhere, its attempts' snapshots removed.
    The calls in flight are waited for, up to two thirds of the deadline's
    grace, so that a call that returns is logged and billed; then the call
    logs take no row more, so a call that returns later is in none. What
    finished is written as the pass. The planned episodes it did not play,
    no episode, failure or fault obtained for them, are returned as
    ``not_played``. Once enough episodes have finished, :class:`Pace` says
    on stderr when the playing ends against the deadline.

    ``reach``, where given, checks the connection to the agent as ``validate
    --connect`` does (`episodes/connection.py`), returning why it cannot be
    reached, or ``""``: after an episode the agent never replied to, or one
    every attempt at which failed on the operator's systems, it is called
    before another episode starts (:class:`Reaching`). Where it
    fails, no episode starts after it and those in flight finish; what
    finished is written as the pass, those it did not play returned as
    ``not_played`` and why the connection check failed as ``unreachable``,
    ``""`` where nothing stopped the pass so.

    Where the caller cancels the pass through the limits' deadline, or the limits' price limit
    stops it, before a conversation starts or a simulated user's reply or call
    (:class:`~evenwhen.episodes.stops.Stops`), or Evenwhen's service fails as the simulated user
    is begun or asked (:class:`~evenwhen.episodes.stops.ServiceFailed`), it finishes as at its
    deadline, and what stopped it is returned as ``stopped_by``, None where nothing did.

    Where ``spans`` say to stop without them and the package declares tools, the pass
    plays one conversation at a time until a span of the agent's reaches their
    receiver or the agent has replied in one, and ends after it where no
    span reached the run (:class:`FirstConversation`): what finished is
    written as the pass, those it did not play returned as ``not_played``,
    and ``no_spans`` is true.

    The pass is published as its files are moved into place
    (:func:`publish_pass`), here where ``publish``, and otherwise by the
    caller once it has recorded them; the files staged are returned as
    ``staged``, each by where it goes. With ``resume``, the run in
    ``run_dir`` already holds a finished pass, and this one plays only the
    planned episodes :func:`~evenwhen.episodes.earlier_passes.remaining`
    names. Returns the summary, the episodes and those not played, so a
    caller chaining another stage does not re-read what was just written."""
    _refuse_unplayable(limits, players)
    out_path = Path(run_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    every = load_planned(planned_path)
    earlier = _earlier(out_path, package, resume)
    playing = _Pass(package=package, out_path=out_path, every=every, earlier=earlier,
                    players=players, limits=limits, spans=spans, resume=resume, reach=reach,
                    observer=observer)
    try:
        playing.play()
    finally:
        playing.close_logs()
    return playing.written(publish)


def _earlier(out_path: Path, package: Package, resume: bool) -> earlier_passes.Earlier:
    """What the run's earlier passes hold, with ``resume``; otherwise none, the run's package
    snapshot and registration written, and a run already played refused."""
    if resume:
        return earlier_passes.earlier(out_path)
    if (out_path / run_artifacts.EPISODES).exists():
        raise FileExistsError(f"{out_path / run_artifacts.EPISODES} already exists: a run's "
                              "conversations are only played once")
    # A package has no artifact files: the run snapshots the canonical
    # serialization it measured, so a year-old run stays auditable without
    # importing the package again.
    write_json(out_path / run_artifacts.PACKAGE_SNAPSHOT, package.snapshot())
    if package.registration is not None:
        write_json(out_path / run_artifacts.REGISTRATION,
                   {"schema": REGISTRATION_SCHEMA, **package.registration.document})
    return earlier_passes.Earlier([], [], [], [], [], {})


class _Pass:
    """One pass over a run's planned episodes: what the worker threads that
    play them and the thread that collects them share, and the steps of the
    pass as methods.

    Every attempt at an episode is played under a fresh session id, the id
    ``reply`` is handed and ``create_account`` is called with, recorded on its
    row. An episode that fails on Evenwhen's part, or on the operator's
    systems before the agent replied, is played once more, each attempt that
    failed recorded with whom its failure is charged to; one that fails
    again is written to ``failed_to_run.jsonl``, and nothing stands for it
    in ``episodes.jsonl``. An episode the agent's own failure ends is played
    once, and kept as it ended; so is one a snapshot of the operator's
    systems failing ends after the agent replied, truncated there
    (``snapshot_failed``). Each episode streams to
    ``episodes.jsonl.staged`` as it completes, and only a finished pass
    publishes ``episodes.jsonl``, so even a hard process exit leaves the
    stream partial and no later stage mistakes it for a complete run.

    Each attempt creates a fresh account and runs the scenario's body
    against it; a body that faults is not played again, and the episode is
    written down as faulted, with where. A snapshot is taken when the body
    finishes, after each of the agent's turns and at the end, and
    ``snapshots.jsonl`` holds every snapshot of every episode, each row
    naming its own and the boundary it was taken at.

    Each attempt's snapshots are written under ``snapshots/.staged/``, which
    no audit reads, and every other file of the pass under a ``.staged``
    name: a pass that dies before it is published leaves the run's evidence
    as the last published pass wrote it.

    A pass that resumes a run appends to its episodes, snapshots, call logs
    and connection pool log, and writes its summary and the floor under what
    the counterpart's model said again over every episode, as one pass. An
    episode played again keeps every attempt recorded before it, numbered
    after them and after every attempt an earlier pass began
    (``episodes/attempts_begun.py``), among its ``failed_attempts``, or among
    its ``attempts`` if it fails to run again: no earlier row stands for it,
    and no attempt is forgotten.

    After the pool drains it writes the summary: the agent's turns and the
    counterpart's, the
    counts, the floor under what the counterpart's model said (best-effort — a
    bug in it must never lose a completed episode, so it is caught and kept as
    ``computed: false``), a connection-pool health sample per completion, and
    ``episodes_summary.json``.

    The agent's calls and its instructions come by two channels, and each is
    kept on the turn it belongs to: what its reply reports, and the spans it
    exports to the receiver of ``spans``, started by the caller, attached to a turn by the
    trace id of that turn's ``traceparent`` and waited for once the episode
    ends. A turn whose reply reports calls keeps those, and one whose reply
    reports none takes the calls its spans record; its instructions, with
    the tools its spans carry, are taken alike. Where no response of the
    agent's carries instructions, it says so on stderr.

    Once the first episode of the pass is played, it says on stderr which
    system it played, as the agent's spans report it on that episode
    (:func:`~evenwhen.episodes.reported_system.system_under_test`), or that they do not say which
    models the agent used, and why; unless ``spans`` stop the pass without them, it goes
    on either way, and the operator who meant another system stops it before
    the rest is paid for. It says too where the records read on that episode
    are large."""

    def __init__(self, *, package: Package, out_path: Path, every: list[dict[str, Any]],
                 earlier: earlier_passes.Earlier, players: Players, limits: PlayingLimits,
                 spans: Spans, resume: bool, reach: Callable[[], str] | None,
                 observer: Observer) -> None:
        self.package, self.out_path, self.every, self.earlier = package, out_path, every, earlier
        self.observer = observer
        self.players, self.limits = players, limits
        self.receiver, self.deadline = spans.receiver, limits.deadline
        self.done_before = earlier.finished()
        self.planned = [one for one in every if one["episode"] not in self.done_before]
        if not self.planned:
            raise RefusedValue(f"{out_path} has no planned conversations left to play")
        # The call log of the agent the pass plays with here; the simulated user keeps its own,
        # and so does the simulated caller of spoken conversations.
        self.logs = {players.agent.stage: CallLog(run_artifacts.call_log(
            out_path, players.agent.stage), truncate=not resume)}
        count = len(self.planned)
        self.rows: list[dict[str, Any] | None] = [None] * count
        # An episode that failed to run sits here instead of in `rows`. One slot
        # per episode, written by the worker that owns that index and by nothing
        # else, so the parallel loop needs no lock over it.
        self.failures: list[dict[str, Any] | None] = [None] * count
        # An episode whose scenario faulted before it was played sits here: one
        # slot per episode, written only by the worker that owns it.
        self.faulted: list[dict[str, Any] | None] = [None] * count
        # When each episode's worker took it up, and how long it took to its end.
        self.began: list[float | None] = [None] * count
        self.took: list[float | None] = [None] * count
        # The episodes this pass finished, by index: only these are written, and
        # a worker that ends after the pass has finished is not one of them.
        self.collected: set[int] = set()
        self._start_files(resume)
        # The attempt each episode kept, by the episode.
        self.adopted: dict[str, str] = {}
        self.setups = Setups(package.environment, host=package.host, snapshots_dir=self.staged_dir,
                             kept_dir=self.kept_dir, names=package.names,
                             manners=package.manners, speaks=package.speaks is not None)
        # Set where a worker raises or the deadline passes: no episode starts
        # after it, and one in flight stops at its next turn.
        self.stop = threading.Event()
        self.stops = Stops(self.stop, limits.deadline, limits.price)
        try:
            players.counterpart.begin(str(out_path), resume=resume)
        except ServiceFailed as failed:
            self.stops.stop(failed)
        self.reaching = Reaching(reach, self.stop, observer) if reach is not None else None
        self.first_conversation = (
            FirstConversation(self.stop, spans.receiver.heard if spans.receiver is not None
                              else threading.Event())
            if spans.stop_without and package.tools else None)
        # Each account the package's removal failed on in this pass, which changes nothing of
        # the episode it was made for, and those of the earlier passes.
        self.not_removed: list[dict[str, Any]] = []
        self.not_removed_before: list[dict[str, Any]] = list(
            (earlier.summary.get("environment") or {}).get("accounts_not_removed") or [])
        begun = out_path / run_artifacts.ATTEMPTS_BEGUN
        self.made = last_attempts(begun) if resume else {}
        self.begun = AttemptsBegun(begun, resume=resume)
        self.tried = earlier.attempts(self.made)
        self.prog = Progress(count, "conversations", observer, missed_as="not played")
        self.pace = (Pace(total=count, parallelism=limits.max_parallelism,
                          deadline=limits.deadline, started=time.monotonic())
                     if limits.deadline is not None else None)
        self.completed = len(self.done_before)
        # Whether the system under test has been said, once the first episode
        # played has ended.
        self.told = False
        self.context = PassContext(logs=self.logs, setups=self.setups, receiver=spans.receiver,
                                   stop=self.stop, stops=self.stops)

    def _start_files(self, resume: bool) -> None:
        """Start the episodes' stream with the earlier passes' rows and the connection pool
        log, and clear what a pass that never finished left staged."""
        out_path = self.out_path
        self.stream_path = out_path / f"{run_artifacts.EPISODES}.staged"
        self.stream_path.write_text(
            "".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n"
                    for row in self.earlier.rows), encoding="utf-8")
        # A cheap, completion-driven sample of the pooled transport's
        # connection-reuse stats (see provider_transport.transport_stats) beside each
        # episode's completion.
        self.pool_log_path = out_path / run_artifacts.CONNECTION_POOL_LOG
        if not resume:
            self.pool_log_path.write_text("")
        self.kept_dir = out_path / run_artifacts.SNAPSHOTS_DIR
        self.staged_dir = self.kept_dir / run_artifacts.STAGED_DIR
        # What a pass that never finished left there is no part of the run.
        shutil.rmtree(self.staged_dir, ignore_errors=True)

    def attempted(self, episode: Mapping[str, Any], attempt: int, session: str,
                  issued: list[str]) -> dict[str, Any]:
        """One attempt at ``episode``, its account removed however it ended."""
        try:
            return play_one(planned=episode, package=self.package, players=self.players,
                            limits=self.limits, context=self.context, attempt=attempt,
                            session=session, issued=issued)
        finally:
            failed = self.setups.tear_down(attempt_id(episode["episode"], attempt))
            if failed is not None:
                self.not_removed.append(failed.as_json())

    def work(self, index: int) -> dict[str, Any] | None:
        """Play the episode at ``index`` to the row it keeps, attempting it again where an
        attempt fails on Evenwhen's part or the operator's systems before the agent replied."""
        stop, setups = self.stop, self.setups
        episode = self.planned[index]
        episode_id = required_str(episode, "episode", "planned conversation")
        failed = list(self.tried.get(episode_id, ()))
        first = max([self.made.get(episode_id, 0),
                     *(int(one["attempt"]) for one in failed)]) + 1
        for attempt in range(first, first + MAX_ATTEMPTS):
            if stop.is_set():
                return None
            session = session_id()
            issued: list[str] = []
            self.begun.began(episode_id, attempt)
            try:
                row = self.attempted(episode, attempt, session, issued)
            except ScenarioFaulted as fault:
                # Faulted, not failed: the scenario's body is the package's
                # code, and another attempt would run it again. The attempts
                # that failed before it were paid for, and stay on the fault.
                # A body that faults once the run has stopped is left for the
                # pass that plays the episode.
                if stop.is_set():
                    return None
                self.faulted[index] = {"episode": episode_id, "scenario": episode["scenario"],
                                       "error": fault.error, "where": fault.where,
                                       "failed_attempts": failed}
                return None
            except AttemptFailed as lost:
                # The spans of an attempt that is not kept are not kept either.
                if self.receiver is not None:
                    self.receiver.forget(issued)
                failed.append({"attempt": attempt, "session_id": session,
                               "status": FAILED_STOP, "stop_reason": FAILED_STOP,
                               "reason": str(lost), "charged_to": lost.charged_to})
                setups.discard(attempt_id(episode_id, attempt))
                if not lost.again:
                    break
                continue
            why = _evenwhen_failure(row)
            if why is None:
                setups.adopt(attempt_id(episode_id, attempt))
                self.adopted[episode_id] = attempt_id(episode_id, attempt)
                row["failed_attempts"] = failed
                return row
            failed.append({
                "attempt": attempt,
                "session_id": session,
                "status": row.get("status"),
                "stop_reason": row.get("stop_reason"),
                "reason": why,
                "charged_to": ATTRIBUTED_TO_EVENWHEN,
            })
            setups.discard(attempt_id(episode_id, attempt))
        if stop.is_set():
            return None
        record = self.failures[index] = _failed_to_run(episode, episode_id, failed)
        _say_failed_to_run(episode_id, record, self.observer)
        return None

    def execute(self, index: int) -> dict[str, Any] | None:
        """The worker's task for the episode at ``index``: nothing where the pass has
        stopped or a start check holds it back, and otherwise the episode played."""
        # A worker may take the next queue item before the collecting thread
        # observes an exception. It must not begin another episode then; nor
        # where the connection check failed.
        if self.stop.is_set() or not self.stops.go_on():
            return None
        if self.first_conversation is not None and not self.first_conversation.may_start():
            return None
        row = None
        try:
            try:
                if self.reaching is not None and not self.reaching.may_start():
                    return None
            except BaseException:
                self.stop.set()
                raise
            start = self.began[index] = time.monotonic()
            try:
                row = self.work(index)
            except BaseException:
                self.stop.set()
                raise
            finally:
                self.took[index] = time.monotonic() - start
            if self.reaching is not None:
                self.reaching.ended(row, self.failures[index])
            return row
        finally:
            if self.first_conversation is not None:
                self.first_conversation.ended(row)

    def play(self) -> None:
        """Play the pass's episodes on the thread pool, collecting each as it ends, until all
        have ended, the deadline passes, or a worker raises."""
        if self.receiver is not None:
            self.observer.status(f"listening for the agent's spans at {self.receiver.endpoint}",
                                 quotes=False)
        executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self.limits.max_parallelism)
        cut = False
        deadline = self.deadline
        futures: dict[concurrent.futures.Future[dict[str, Any] | None], int] = {}
        try:
            # Each episode runs in the context it was submitted from, so what the job set there,
            # where the package's variables are looked up, reaches its calls.
            futures = {executor.submit(contextvars.copy_context().run, self.execute, index): index
                       for index in range(len(self.planned))}
            with self.stream_path.open("a", encoding="utf-8") as stream, \
                 self.pool_log_path.open("a", encoding="utf-8") as pool_log:
                try:
                    for future in concurrent.futures.as_completed(
                            futures, timeout=(None if deadline is None
                                              else max(0.0, deadline.at - time.monotonic()))):
                        self.collect(futures[future], future, stream, pool_log)
                except concurrent.futures.TimeoutError:
                    cut = True
                    self.cut_at_the_deadline(executor, futures, stream, pool_log)
        except BaseException:
            # Waiting here would hold the failure and its evidence behind a stuck
            # worker. Queued work is cancelled, and the accounts of the attempts in flight are
            # removed once those that end within the grace have removed their own; running
            # external operations remain uncertain. The executable CLI owns the final
            # process-exit boundary.
            self.stop.set()
            executor.shutdown(wait=False, cancel_futures=True)
            self.remove_the_rest(futures, said=True)
            raise
        if not cut:
            executor.shutdown(wait=True)

    def close_logs(self) -> None:
        """Take no more rows into the pass's call logs, the simulated user's of a chat
        conversation among them."""
        for log in self.logs.values():
            log.close()
        self.players.counterpart.end()

    def cut_at_the_deadline(
            self, executor: concurrent.futures.ThreadPoolExecutor,
            futures: Mapping[concurrent.futures.Future[dict[str, Any] | None], int],
            stream: TextIO, pool_log: TextIO) -> None:
        """End the pass at its deadline. Nothing starts after this, and an
        episode in flight stops at its next turn. The calls in flight are
        waited for, so a call that returns is logged; then nothing more is
        written, and the accounts still standing are removed. An episode that
        ended with a row, a failure or a fault is kept; any other is stopped."""
        self.stop.set()
        executor.shutdown(wait=False, cancel_futures=True)
        self.remove_the_rest(futures)
        self.close_logs()
        for future, index in futures.items():
            if index in self.collected or not future.done() or future.cancelled():
                continue
            if (future.result() is None and self.failures[index] is None
                    and self.faulted[index] is None):
                continue
            self.collect(index, future, stream, pool_log)

    def remove_the_rest(self, futures: Mapping[concurrent.futures.Future[Any], int], *,
                        said: bool = False) -> None:
        """Once the pass has stopped: wait up to two thirds of the deadline's grace for the
        attempts in flight, which remove their own accounts as they end, then stop the setups
        and remove every account still standing, and count as not removed those still being
        made. Where ``said``, the pass is ending without writing its summary, so what wasn't
        removed is said here."""
        deadline = self.deadline
        try:
            concurrent.futures.wait([one for one in futures if not one.done()],
                                    timeout=deadline.grace * 2 / 3 if deadline else 0)
        finally:
            failed = [*self.setups.remove_standing(),
                      *(self.setups.being_made() if self.setups.removes else ())]
            self.not_removed += [one.as_json() for one in failed]
            if said:
                say_not_removed(self.not_removed, self.setups, self.observer, recorded=False)

    def collect(self, index: int, future: concurrent.futures.Future[dict[str, Any] | None],
                stream: TextIO, pool_log: TextIO) -> None:
        """Take in the episode at ``index`` once its worker has ended: its row streamed, the
        progress, the connection pool sample and the pace said."""
        row = future.result()
        failures, faulted = self.failures, self.faulted
        if row is None and failures[index] is None and faulted[index] is None:
            # Never begun, or stopped as it was played: not played.
            return
        self.rows[index] = row
        self.collected.add(index)
        # An episode that failed to run has no row to stream, and one the agent never
        # played no conversation: each finished the pass without being played.
        self.prog.tick(missed=int(row is None or not endings.played(row)))
        if row is not None:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            if not self.told:
                self.told = True
                if self.first_conversation is None or not self.first_conversation.no_spans:
                    say_the_system_under_test(row, self.observer)
                say_where_the_records_are_large(self.setups.snapshot_rows(), row["episode"],
                                                self.observer)
        self.completed += 1
        pool_log.write(json.dumps(
            {
                "logged_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "completed": self.completed,
                **provider_transport.transport_stats(),
            },
            ensure_ascii=False, sort_keys=True,
        ) + "\n")
        pool_log.flush()
        now = time.monotonic()
        running = [now - start for at, start in enumerate(self.began)
                   if start is not None and self.took[at] is None]
        said = (self.pace.finished(None if faulted[index] else self.took[index], now, running)
                if self.pace else None)
        if said:
            self.observer.status(said.statement, quotes=False, advice=said.advice,
                                 cli_statement=said.cli_statement)

    def staged(self, name: str) -> Path:
        """Where a file of the pass is written until the pass is published."""
        return self.out_path / f"{name}.staged"

    def written(self, publish: bool) -> dict[str, Any]:
        """Write what the pass finished, staged, and publish it where ``publish``; the summary,
        the episodes, those not played and the files staged."""
        rows, failures, faulted = self.rows, self.failures, self.faulted
        finished = {index for index in self.collected
                    if rows[index] is not None or failures[index] is not None
                    or faulted[index] is not None}
        not_played = [self.planned[index]["episode"] for index in range(len(self.planned))
                      if index not in finished]
        kept = sorted(finished)
        played = [*self.earlier.rows, *(rows[index] for index in kept if rows[index] is not None)]
        # Written whether or not anything failed: a reader that finds the file
        # empty learns every episode ran, and one that finds no file at all is
        # looking at a run that played nothing.
        failed_to_run = [failures[index] for index in kept if failures[index] is not None]
        write_jsonl(self.staged(run_artifacts.FAILED_TO_RUN), failed_to_run)
        faults = [*self.earlier.faulted,
                  *(faulted[index] for index in kept if faulted[index] is not None)]
        # One file of snapshots for the run, every row naming its episode and the
        # boundary it was taken at — what a later stage reads is the run's
        # evidence, not a directory it has to reassemble. The per-attempt files
        # under snapshots/ stay where they are.
        held = {str(row["episode"]) for row in played}
        write_jsonl(self.staged(run_artifacts.SNAPSHOTS), sorted(
            [*self.earlier.snapshots, *(row for row in self.setups.snapshot_rows()
                                        if str(row.get("episode_id")) in held)],
            key=lambda row: (str(row.get("episode_id")), int(row.get("seq") or 0))))
        fidelity = _fidelity(played, self.observer)
        write_json(self.staged(run_artifacts.MODEL_FIDELITY), fidelity)
        summary = self.summary(played, faults, len(failed_to_run), fidelity)
        say_what_went_wrong(failed_to_run, self.every, played, faults, self.observer)
        say_not_removed(self.not_removed, self.setups, self.observer, recorded=True)
        write_json(self.staged(run_artifacts.EPISODES_SUMMARY), summary)
        stage_markdown.write_episodes_summary_markdown(
            self.staged(run_artifacts.EPISODES_SUMMARY_RENDERED), summary)
        if self.players.spoken:
            self.players.counterpart.keep(
                [self.adopted[planned["episode"]] for index in finished
                 if self.rows[index] is not None
                 for planned in (self.planned[index],) if planned["episode"] in self.adopted])
        files = self.staged_files(finished)
        if publish:
            publish_pass(self.out_path, files)
        return {"summary": summary, "episodes": played, "not_played": not_played,
                "staged": files,
                "unreachable": self.reaching.failed if self.reaching is not None else "",
                "no_spans": (self.first_conversation is not None
                             and self.first_conversation.no_spans),
                "stopped_by": self.stops.by}

    def summary(self, played: list[dict[str, Any]], faults: list[dict[str, Any]],
                failed_to_run: int, fidelity: Mapping[str, Any]) -> dict[str, Any]:
        """The pass's ``episodes_summary.json``."""
        package, earlier = self.package, self.earlier
        return {
            "schema": EPISODES_SUMMARY_SCHEMA,
            "package_name": package.name,
            # The agent and the counterpart: what made each one's turns, as its
            # source describes itself — the agent version it declares; the
            # counterpart's model and generation controls — and its turns, accepted
            # and failed.
            "agent": {**self.players.agent.describe(), **turns_summary(played, AGENT_SENDER),
                      **calls_summary(played, package, self.receiver, self.observer,
                                       earlier=(earlier.summary.get("agent") or {}).get("calls"))},
            "counterpart": {**(self.players.counterpart.describe()["counterpart"]
                               if self.players.spoken else self.players.counterpart.describe()),
                            **turns_summary(played, COUNTERPART_SENDER)},
            "max_turns": self.limits.max_turns,
            # The caps on attempts are part of the measurement: two runs under
            # different caps report different failure rates, so a run that
            # omitted them would be missing a knob that moves its numbers.
            "counterpart_attempts": self.limits.counterpart_attempts(),
            "attempts_per_episode": MAX_ATTEMPTS,
            "episodes_attempted_again": sum(1 for row in [*played, *faults]
                                            if row.get("failed_attempts")),
            "extra_attempts": sum(len(row.get("failed_attempts") or [])
                                  for row in [*played, *faults]),
            # Episodes never obtained, counted apart from the ones a second
            # attempt recovered: a second attempt is a cost, this is a hole.
            "failed_to_run": failed_to_run,
            # Episodes whose scenario faulted before they were played, each with
            # the fault and where it is, and the attempts that failed before it.
            "faulted": faults,
            "episodes": len(self.every),
            # End-of-run snapshot of the pooled transport every model call shares
            # (see transport_stats); the per-completion trajectory leading here is
            # in connection_pool_log.jsonl.
            "connection_pool": provider_transport.transport_stats(),
            "model_fidelity": fidelity["summary"],
            # The environment's own line on the run: how many snapshots the
            # episodes played took.
            "environment": {"snapshots": sum(int(row.get("snapshots") or 0) for row in played),
                            "accounts_not_removed": [*self.not_removed_before,
                                                     *self.not_removed]},
        }

    def staged_files(self, finished: set[int]) -> dict[Path, Path]:
        """Every file of the pass, staged under a name of its own: where it goes in the run,
        by where it is. A hard process exit cannot run exception cleanup, and one before the
        pass is published leaves the run as its last published pass wrote it."""
        out_path, planned = self.out_path, self.planned
        files = {out_path / name: self.staged(name)
                 for name in (run_artifacts.FAILED_TO_RUN, run_artifacts.SNAPSHOTS,
                              run_artifacts.MODEL_FIDELITY, run_artifacts.EPISODES_SUMMARY,
                              run_artifacts.EPISODES_SUMMARY_RENDERED)}
        files[out_path / run_artifacts.EPISODES] = self.stream_path
        files.update(self.setups.keep({planned[index]["episode"] for index in finished}))
        return files


def _failed_to_run(episode: Mapping[str, Any], episode_id: str,
                   failed: list[dict[str, Any]]) -> dict[str, Any]:
    """The record of an episode every attempt at which failed on Evenwhen's part, or on the
    operator's systems before the agent replied.

    No row is written for such an episode: none was obtained, and making one
    up would put a message nobody observed in front of a judge. The failure
    is written down instead, each attempt's charged to whose it is, never to
    the agent."""
    reasons = "; ".join(f"attempt {item['attempt']}: {item['reason']}" for item in failed)
    return {
        "schema": FAILED_TO_RUN_SCHEMA,
        "episode": episode_id,
        "scenario": episode["scenario"],
        "attempts": failed,
        "reason": reasons,
    }


def _say_failed_to_run(episode_id: str, record: Mapping[str, Any], observer: Observer) -> None:
    """Say that an episode failed to run, on which attempts and because of whom."""
    failed = record["attempts"]
    whose = listed(sorted({_WHOSE_SAID.get(item["charged_to"], item["charged_to"])
                           for item in failed}))
    tries = "its one attempt" if len(failed) == 1 else f"all {len(failed)} attempts"
    observer.status(
        f"failed to run: conversation {episode_id!r} failed on {tries} because of {whose} "
        f"({record['reason']}). There's no conversation, so nothing is judged for it.", quotes=True)


def _refuse_unplayable(limits: PlayingLimits, players: Players) -> None:
    """Refuse limits a pass cannot play under."""
    if limits.max_turns < 1:
        raise RefusedValue("max_turns must be >= 1")
    if not (math.isfinite(limits.max_call_seconds) and limits.max_call_seconds > 0):
        raise RefusedValue("max_call_seconds must be finite and positive")
    if limits.max_parallelism < 1:
        raise RefusedValue("max_parallelism must be >= 1")


def _fidelity(played: Sequence[Mapping[str, Any]], observer: Observer) -> dict[str, Any]:
    """The floor under what the counterpart's model said over ``played``; where computing it
    fails, a document that says so, with the failure said."""
    # The floor under what the counterpart's model said, computed from the
    # episodes already in hand with no model calls. Best-effort: never fail a
    # completed episode.
    try:
        fidelity = model_fidelity.document(played)
    except Exception as exc:  # pragma: no cover - defensive
        observer.status(f"warning: the check on the simulated user's messages failed: {exc}",
                        quotes=True)
        fidelity = {"schema": MODEL_FIDELITY_SCHEMA,
                    "summary": {"computed": False, "error": f"{type(exc).__name__}: {exc}"}}
    return fidelity


def publish_pass(run_dir: str | Path, staged: Mapping[Path, Path]) -> None:
    """Move every file of a pass from where it is staged into the run, each
    by its path in ``staged``: the snapshots of its attempts first, then the
    recordings of its spoken attempts and its other files, the episodes
    last, so no episode's row names a file not yet in its place; then
    remove where it played. A run records a pass before
    it publishes it, so one whose publishing stopped part way is finished
    from the record (``lineage.finish_publishing``)."""
    run = Path(run_dir)
    order = sorted(staged.items(), key=lambda item: (
        item[0].name == run_artifacts.EPISODES,
        item[0].parent.name != run_artifacts.SNAPSHOTS_DIR))
    for final, source in order:
        _move(source, final)
    for held in run_artifacts.ATTEMPT_DIRS:
        shutil.rmtree(run / held / run_artifacts.STAGED_DIR, ignore_errors=True)


def _move(source: Path, final: Path) -> None:
    """Move one staged file into its place in the run."""
    final.parent.mkdir(parents=True, exist_ok=True)
    source.replace(final)


def _evenwhen_failure(row: Mapping[str, Any]) -> str | None:
    """Why an episode failed on Evenwhen's part, or nothing where it did
    not. No prose is interpreted here: a turn that failed carries whom it is
    charged to. An episode with a failed turn charged to the agent is the
    agent's own failure, whatever failed after it, and is never played
    again."""
    failed = [turn for turn in row.get("turns") or [] if turn.get("status") != ACCEPTED]
    if any(turn.get("charged_to") == ATTRIBUTED_TO_THE_AGENT for turn in failed):
        return None
    reasons = {str(turn.get("reason") or row.get("stop_reason")) for turn in failed
               if turn.get("charged_to") == ATTRIBUTED_TO_EVENWHEN}
    return "; ".join(sorted(reasons)) if reasons else None
