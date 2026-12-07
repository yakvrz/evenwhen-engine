"""Whether a package reaches the agent and its systems, before a run pays
for anything: the row ``connect`` that ``validate --connect`` adds to the
verdict, and the row ``setups`` that ``validate --setups`` adds.

One attempt at the first episode a run of the package would play, the
first of its scenarios, goes through four steps, each the run's own code:

1. **account**: an account created by ``create_account`` and set up by
   the scenario's body, with the snapshot at the start, as a run sets an
   episode's up (:func:`~evenwhen.episodes.account_setup.set_up_account`);
2. **agent** or **channel**: the agent reached once, who opens following
   ``AGENT_OPENS``, or on a call the voice endpoint's ``agent_opens`` where it gives one.
   Where ``agent.py`` declares ``reply``, as a run reaches
   it unless told to play spoken episodes, ``reply`` is called as a turn of
   a run's is (:meth:`~evenwhen.episodes.sources.AgentSource.turn`), with
   :data:`OPENING`, the customer's one plain message, or with none where
   the agent opens, and its reply is shown. Otherwise its voice channel is
   opened as a run's is (:func:`~evenwhen.episodes.voice_channel.channel_address`,
   :func:`~evenwhen.episodes.voice_channel.open_channel`), the start message sent
   and ``ready`` awaited, and the format ``ready`` names shown; the line's
   silence is sent for :data:`SILENCE_SECONDS` at real time, in the
   agent's format, each message of audio the agent sends in that time
   held to the run's framing (:func:`~evenwhen.episodes.voice_channel.unframed`)
   and counted; and the channel is closed as a run closes it;
3. **snapshot**: the records read as a run reads them at an episode's end
   (:meth:`~evenwhen.environment.setups.Setups.finish`);
4. **teardown**: the attempt torn down as a run tears down an attempt it
   does not keep (:meth:`~evenwhen.environment.setups.Setups.keep`). A run
   leaves the account in the operator's systems, and so does this, unless the
   package removes it, by ``delete_account`` or its tear-down hook, as a run does
   after each attempt, even where a step before it failed
   (:meth:`~evenwhen.environment.setups.Setups.tear_down`).

The attempt stops at the first step that fails, which says why in the
words a run would: the step's own failure, its secret headers' values
redacted where a run redacts them. Evenwhen calls no model of its own, so
nothing is reserved and no grant is read: the agent's side may call its
own, which the operator pays for, as on a run. The call log of the agent's
turn and the attempt's snapshots are written in a temporary directory,
removed as the check ends, so nothing is written in the package or in any
run.

**Before its first conversation** a run opens a connection to each address it
knows the agent and its hooks at, sending nothing and calling no model, and
refuses if one doesn't open (:func:`closed_addresses`).

A run checks the connection so again, before it starts another episode,
after one the agent never replied to (`episodes/start_checks.py`): through the
``reply`` it reaches the agent by, or, where it plays spoken episodes, the
voice channel.

**The row ``setups``** sets up an account for every scenario, as a run sets
an episode's up (:func:`~evenwhen.episodes.account_setup.set_up_account`), and
reaches no agent and calls no model, so a wrong id in a scenario's body shows
before any money is spent on the others. Each account is removed once its
records are read, where the package removes accounts, as a run removes it, and
an account its removal failed on fails the scenario it was made for. It goes on
past a scenario that fails, since the point is to see them all.

**Records that don't fit ``RECORDS``.** Both rows check the records they read
as a run's snapshots are checked once it is played
(:func:`~evenwhen.authoring.values.records_misfits`): each field ``RECORDS``
declares that a record doesn't hold, and each value it doesn't allow. A row
whose records don't fit is flagged, with each finding and how many records it
holds for, and fails nothing, as a run only warns of it.

A package reached through a registration passes through the same steps: its
set-up hook makes the account and its read-records hook reads the records.
"""
from __future__ import annotations

import contextlib
import json
import socket
import tempfile
import time
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from websockets.exceptions import ConnectionClosed
from websockets.frames import CloseCode

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER, traceparent, variable
from evenwhen.authoring.values import records_misfits
from evenwhen.core.call_log import CallLog
from evenwhen.core.report_format import counted, listed
from evenwhen.environment.setups import NotRemoved, Setup, Setups
from evenwhen.episodes import attempt_id, session_id
from evenwhen.episodes.account_setup import AttemptFailed, ScenarioFaulted, set_up_account
from evenwhen.episodes.agent_audio import AgentAudio
from evenwhen.episodes.planned import episodes
from evenwhen.episodes.sources import AgentSource, TurnFailed
from evenwhen.episodes.voice_channel import CLOSED_EARLY, channel_address, open_channel, unframed
from evenwhen.package.loaded import Package, StepFailed
from evenwhen.package.registration import CONNECT_SECONDS
from evenwhen.package.spoken import FRAME_BYTES, FRAME_SECONDS
from evenwhen.runs.evidence import read_snapshots

#: The row's name in the verdict.
CONNECT = "connect"

#: The name of the row that sets up every scenario's account.
SETUPS = "setups"

#: The customer's one message to an agent reached by ``reply`` that does
#: not open: fixed and plain, since no model plays the customer here.
OPENING = "Hello."

#: How long the line's silence is sent to an agent reached by its voice
#: channel, in seconds.
SILENCE_SECONDS = 3.0

#: What a row says beside records that don't fit ``RECORDS``.
MISFIT_SAID = ("A rule's code faults where it reads a field RECORDS declares and a record "
               "doesn't hold. Have every record hold each field RECORDS declares for it, null "
               "where it has no value, with the field declared nullable; or, where a list's "
               "records come in kinds with different fields, declare each kind under "
               "\"items\": {\"oneOf\": [...]}.")

#: What the row says of the models, beside its steps.
NO_MODEL = ("Evenwhen called no model. If your agent calls one, that's on your account, as on a "
            "run")


class _Stopped(Exception):
    """A step that failed: which, and why, in the run's words."""

    def __init__(self, step: str, why: str) -> None:
        super().__init__(why)
        self.step, self.why = step, why


def closed_addresses(package: Package, *, spoken: bool) -> list[str]:
    """What a run of ``package`` cannot open a connection to, each said with who
    it is, nothing sent on a connection: the addresses a registration names, or
    the agent's where ``agent.py``'s ``reply`` is a ``chat_endpoint`` whose
    variable holds an address it reaches directly. Any other address is the
    package's own code's to know, and its first conversation finds it out."""
    if package.registration is not None:
        return package.registration.closed_addresses()
    named = package.agent_url_variable
    url = variable(named) if named and not spoken else None
    if not url:
        return []
    try:
        parts = urlsplit(url)
        address = (parts.hostname, parts.port or (80 if parts.scheme == "http" else 443))
    except ValueError:
        return []
    if not address[0] or (parts.scheme in urllib.request.getproxies()
                          and not urllib.request.proxy_bypass(address[0])):
        return []
    try:
        socket.create_connection(address, timeout=CONNECT_SECONDS).close()
    except OSError as error:
        return [f"the agent at {parts.scheme}://{address[0]}:{address[1]}{parts.path}, from "
                f"{named}, could not be reached: {error.strerror or error}"]
    return []


def connect_row(package: Package | None, *, reply: Any = None,
                spoken: bool = False, channel: str | None = None) -> dict[str, Any]:
    """The verdict's row ``connect`` for ``package``, as loaded, None where
    the load refused it: ``passed`` where every step passed, ``failed``
    where one failed, and ``skipped`` where there is no package to reach.
    Its detail holds the scenario, each step reached with what it found or
    why it failed, and, as every row's does, the text a rendered verdict
    shows: the failure as its ``error``, and the steps that passed before
    it, with what the row says of the models, as its ``message``.

    The agent is reached by ``reply``, the package's own unless named, or,
    where ``spoken`` or no ``reply`` is declared, by its voice channel. ``channel`` names which
    in the detail, for a package that reaches its agent on both, and is None for one that
    reaches it on one."""
    if package is None:
        return {"name": CONNECT, "status": "skipped",
                "detail": {"reason": "the package didn't load (see 'load')"}}
    steps: list[dict[str, Any]] = []
    detail: dict[str, Any] = {"scenario": None, "steps": steps,
                              **({"channel": channel} if channel is not None else {})}
    reply = package.reply if reply is None else reply
    try:
        _connect(package, None if spoken else reply, steps, detail)
    except _Stopped as stopped:
        steps.append({"step": stopped.step, "status": "failed", "error": stopped.why})
        detail["error"] = f"{stopped.step}: failed — {stopped.why}"
    detail["message"] = "\n".join([*(f"{one['step']}: passed — {one['found']}"
                                     for one in steps if one["status"] == "passed"),
                                   NO_MODEL])
    if detail.get("records_misfits"):
        detail["reason"] = "\n".join([*detail["records_misfits"], MISFIT_SAID])
    return {"name": CONNECT,
            "status": "failed" if "error" in detail
            else "flagged" if detail.get("records_misfits") else "passed",
            "detail": detail}


def setups_row(package: Package | None) -> dict[str, Any]:
    """The verdict's row ``setups`` for ``package``, as loaded, None where the
    load refused it: ``passed`` where every scenario's account was set up,
    ``failed`` where any was not, and ``skipped`` where there is no package to
    reach. Its detail holds each scenario with its status, and why where it
    failed; and, as every row's does, the text a rendered verdict shows."""
    if package is None:
        return {"name": SETUPS, "status": "skipped",
                "detail": {"reason": "the package didn't load (see 'load')"}}
    named = {one.name: one for one in package.scenarios}
    scenarios: list[dict[str, Any]] = []
    states: list[Any] = []
    with tempfile.TemporaryDirectory(prefix="evenwhen-setups-") as scratch:
        setups = Setups(package.environment, host=package.host,
                        snapshots_dir=Path(scratch) / "snapshots",
                        names=package.names, manners=package.manners,
                        speaks=package.speaks is not None)
        for planned in episodes(list(named)):
            scenario = named[planned["scenario"]]
            try:
                setup, _brief = set_up_account(planned=planned, scenario=scenario, attempt=1,
                                               session=session_id(), setups=setups)
                states.append(read_snapshots(setup.snapshots_path)[0]["state"])
            except AttemptFailed as failed:
                scenarios.append({"scenario": scenario.name, "status": "failed",
                                  "error": str(failed)})
            except ScenarioFaulted as fault:
                scenarios.append({"scenario": scenario.name, "status": "failed",
                                  "error": f"failed at {fault.where}: {fault.error}"})
            else:
                scenarios.append({"scenario": scenario.name, "status": "passed"})
            finally:
                kept = setups.tear_down(attempt_id(planned["episode"], 1))
                if kept is not None:
                    scenarios[-1] = {**scenarios[-1], "status": "failed", "error": "; ".join(
                        one for one in (scenarios[-1].get("error"), _not_removed(kept)) if one)}
    failed_ones = [one for one in scenarios if one["status"] == "failed"]
    unremoved = sum(1 for one in failed_ones if _NOT_REMOVED in one["error"])
    detail: dict[str, Any] = {
        "scenarios": scenarios,
        "message": f"{len(scenarios) - len(failed_ones)} of {counted(len(scenarios), 'scenario')} "
                   "set up an account. No agent was reached and no model was called; "
                   f"{_accounts_left(package, unremoved)}"}
    misfit = [f"the records of {count} of {counted(len(states), 'scenario')} don't fit RECORDS, "
              f"{said}" for said, count in records_misfits(states, package.records).items()]
    if misfit:
        detail["records_misfits"] = misfit
        detail["reason"] = "\n".join([*misfit, MISFIT_SAID])
    if failed_ones:
        detail["error"] = "\n".join(f"{one['scenario']}: {one['error']}" for one in failed_ones)
    return {"name": SETUPS,
            "status": "failed" if failed_ones else "flagged" if misfit else "passed",
            "detail": detail}


def _connect(package: Package, reply: Any, steps: list[dict[str, Any]],
             detail: dict[str, Any]) -> None:
    """Each step in turn, each that passes put in ``steps``, the agent
    reached by ``reply``, or by its voice channel where it is None; the
    first that fails raises :class:`_Stopped`."""
    if not package.scenarios:
        raise _Stopped("account", "scenarios.py has no scenarios, so there's no account to set up")
    scenario = package.scenarios[0]
    planned = episodes([one.name for one in package.scenarios])[0]
    detail["scenario"] = scenario.name
    session = session_id()
    makes, reads = (("the set_up hook", "the read_records hook") if package.registration
                    else ("create_account", "snapshot"))
    with tempfile.TemporaryDirectory(prefix="evenwhen-connect-") as scratch:
        setups = Setups(package.environment, host=package.host,
                        snapshots_dir=Path(scratch) / "snapshots",
                        names=package.names, manners=package.manners,
                        speaks=package.speaks is not None)
        try:
            try:
                setup, _brief = set_up_account(planned=planned, scenario=scenario, attempt=1,
                                               session=session, setups=setups)
            except AttemptFailed as failed:
                raise _Stopped("account", str(failed)) from failed
            except ScenarioFaulted as fault:
                raise _Stopped("account", f"{scenario.name} failed at {fault.where}: "
                                          f"{fault.error}") from fault
            _passed(steps, "account", f"{makes} created an account, and {scenario.name} set it up")
            if reply is not None:
                _passed(steps, "agent", _replied(package, reply, setup, session,
                                                 Path(scratch)))
            else:
                _passed(steps, "channel", _listened(package, setup, session))
            try:
                setups.finish(setup)
            except StepFailed as failed:
                raise _Stopped("snapshot", str(failed)) from failed
            taken = read_snapshots(setup.snapshots_path)
            _passed(steps, "snapshot", f"{reads} read the records: {_fields(taken[-1]['state'])}")
            misfit = [f"{count} of the attempt's {counted(len(taken), 'snapshot')} don't fit "
                      f"RECORDS, {said}" for said, count in records_misfits(
                          [one["state"] for one in taken], package.records).items()]
            if misfit:
                detail["records_misfits"] = misfit
        finally:
            kept = setups.tear_down(attempt_id(planned["episode"], 1))
            setups.keep(())
        if kept is not None:
            raise _Stopped("teardown", _not_removed(kept))
        _passed(steps, "teardown", "the attempt's snapshots were removed, as a run does for an "
                                   f"attempt it doesn't keep; {_accounts_left(package, 0)}")


#: What the error of a scenario whose account wasn't removed says.
_NOT_REMOVED = "so the account may still be in your systems"


def _accounts_left(package: Package, unremoved: int) -> str:
    """What became of the accounts a check set up, ``unremoved`` of which its removal failed
    on."""
    removed_by = package.environment.removed_by
    if removed_by is None:
        return "the accounts stay in your systems, as they do after a run"
    if unremoved:
        return (f"{removed_by} removed every other account, as it does after each conversation "
                f"of a run, and failed on {counted(unremoved, 'account')}, named below")
    return (f"{removed_by} removed each account it made, as it does after each conversation of "
            "a run")


def _not_removed(kept: NotRemoved) -> str:
    """Why the account a check made wasn't removed, with the account."""
    return f"{kept.error}, {_NOT_REMOVED}: {json.dumps(kept.account, ensure_ascii=False)}"


def _passed(steps: list[dict[str, Any]], step: str, found: str) -> None:
    steps.append({"step": step, "status": "passed", "found": found})


def _replied(package: Package, reply: Any, setup: Setup, session: str, scratch: Path) -> str:
    """One turn of the agent's, reached by ``reply`` as a run reaches it:
    what it answered, or opened with where it opens."""
    seen = [] if package.agent_opens else [{"sender": COUNTERPART_SENDER, "text": OPENING}]
    log = CallLog(scratch / "agent.jsonl")
    try:
        turn = AgentSource(reply=reply).turn(
            messages=seen, session_id=session, account=setup.account,
            traceparent=traceparent(), log=log,
            unit=f"{attempt_id(setup.episode, 1)}:{AGENT_SENDER}:turn:1")
    except TurnFailed as failed:
        raise _Stopped("agent", str(failed)) from failed
    who = package.agent_name
    said = (f"{who} opened" if package.agent_opens
            else f"{who} answered {OPENING!r}")
    said += f" with {turn.text!r}" if turn.text is not None else " with no message"
    calls = [str(one.get("name")) for one in turn.calls]
    if calls:
        said += f", reporting {counted(len(calls), 'call')}: {listed(calls)}"
    return said + (", and ended the conversation" if turn.done else "")


def _listened(package: Package, setup: Setup, session: str) -> str:
    """The agent's voice channel, opened as a run opens it, sent the line's
    silence for :data:`SILENCE_SECONDS` and closed as a run closes it, with
    a normal close whatever was found: the format its ``ready`` named and
    how much of its audio came."""
    endpoint = package.speaks
    assert endpoint is not None
    addressed = channel_address(endpoint, session, setup.account, traceparent())
    if isinstance(addressed, str):
        raise _Stopped("channel", addressed)
    url, headers, start, hidden = addressed
    with contextlib.ExitStack() as held:
        opened = open_channel(held, url, headers, start, hidden,
                              connections=package.connections)
        if not isinstance(opened, str):
            socket, _offset, audio, _began = opened
            came, closed, fault = _heard_through_silence(socket, audio)
    if isinstance(opened, str):
        raise _Stopped("channel", opened)
    if fault:
        raise _Stopped("channel", fault)
    who = package.agent_name
    said = (f"the voice channel at {url} opened, and {who} sent ready with its audio format, "
            f"{audio.encoding} at {audio.sample_rate} samples a second. In {SILENCE_SECONDS:g} "
            f"seconds of silence, {who} ")
    said += (f"sent {came:.2f} seconds of audio" if came else
             "sent no audio" + (", and the package says it speaks first on a call"
                                if package.opens_a_call else ""))
    return said + ("; it then closed the channel normally" if closed
                   else "; then the channel was closed")


def _heard_through_silence(socket: Any, audio: AgentAudio) -> tuple[float, bool, str]:
    """Send ``socket`` the line's silence, in the agent's format ``audio``,
    a frame as each frame of :data:`SILENCE_SECONDS` comes, reading what the
    agent sends between them: the seconds of its audio that came; whether
    it closed the channel with a normal close, which ends a call as its
    ``done`` does; and why the channel failed, ``""`` where it did not: a
    message of audio out of the run's framing, or the channel closed
    otherwise."""
    silent = audio.said(bytes(FRAME_BYTES))
    came = 0
    began = time.monotonic()
    try:
        for sent in range(round(SILENCE_SECONDS / FRAME_SECONDS)):
            socket.send(silent)
            while (left := began + (sent + 1) * FRAME_SECONDS - time.monotonic()) > 0:
                try:
                    message = socket.recv(timeout=left)
                except TimeoutError:
                    break
                if isinstance(message, bytes):
                    fault = unframed(message, audio)
                    if fault:
                        return came / audio.frame_bytes * FRAME_SECONDS, False, fault
                    came += len(message)
    except ConnectionClosed as ended:
        seconds = came / audio.frame_bytes * FRAME_SECONDS
        if ended.rcvd is None or ended.rcvd.code != CloseCode.NORMAL_CLOSURE:
            return seconds, False, CLOSED_EARLY
        return seconds, True, ""
    return came / audio.frame_bytes * FRAME_SECONDS, False, ""


def _fields(state: Mapping[str, Any]) -> str:
    """The records' top-level fields, each list among them with how many
    items it holds."""
    return listed([f"{name} ({len(value)} item{'' if len(value) == 1 else 's'})"
                   if isinstance(value, list) else name
                   for name, value in state.items()]) or "nothing"
