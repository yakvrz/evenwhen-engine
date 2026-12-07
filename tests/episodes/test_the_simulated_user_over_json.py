"""The simulated user reached through JSON text alone (``loopback.py``) plays the
same conversations as the one in the play loop's process: the order desk's scripted runs,
played once each way, write the same run, apart from where the simulated user's call log is
kept, and its model is sent the same prompts, byte for byte."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import deadline_run
import order_desk_run as desk
from evenwhen.core.data import read_jsonl
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from loopback import Kept, simulated_user_over_json
from order_desk_run import CONVERSATIONS, Customer

#: Where the simulated user played in the play loop's process keeps its call log in the run.
CALL_LOG = Path("call_logs") / "counterpart.jsonl"
#: The judge's call log.
JUDGE_LOG = "judge.jsonl"

#: The values that differ between any two runs of the same conversations: the clock, the
#: identifiers drawn fresh for each attempt and each run, and the fingerprints of files that hold
#: them.
_DRAWN = {"session_id", "traceparent", "run_id", "account", "routing_session", "latency_ms",
          "recorded_at", "logged_at", "sha256", "prompt_sha256", "evidence_sha256",
          "connection_pool"}

#: The lines of a rendered report that differ between any two runs: the model cost, read from the
#: run's call logs, the run's identifier and the digest of conversations played under identifiers
#: drawn for them.
_DRAWN_LINES = ("| Model cost |", "| Run ID |", "| Conversations and records digest |")

#: A time on the clock, as a run writes one.
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(\+00:00|Z)?")

#: A trace context, as the agent is handed one.
_TRACE = re.compile(r"00-[0-9a-f]{32}-[0-9a-f]{16}-01")


class Recording(Customer):
    """The scripted customer, keeping everything each call sends it but the routing session,
    which is drawn fresh for each conversation."""

    def __init__(self, conversations=CONVERSATIONS) -> None:
        super().__init__(conversations)
        self.sent: list[tuple[str, str, int]] = []

    def complete_with_metadata(self, prompt: str, *, system: str, session: str | None = None,
                               cached_prefix: int = 0):
        self.sent.append((system, prompt, cached_prefix))
        return super().complete_with_metadata(prompt, system=system, session=session,
                                              cached_prefix=cached_prefix)


def _package(root: Path) -> Path:
    """The scripted order desk under ``root``, each order placed at one fixed time, so two runs
    give the simulated user the same orders."""
    written = desk.package(root)
    environment = written / "environment.py"
    environment.write_text(environment.read_text().replace(
        "datetime.now(timezone.utc).isoformat()", '"2026-01-05T09:00:00+00:00"'))
    return written


def _played_by(monkeypatch, module, service_folder: Path | None) -> list[Kept]:
    """The harness ``module`` plays its scripted customer in the play loop's process, or, where
    ``service_folder`` is given, through JSON text, its call log kept there; the services it
    plays through, each as it is made."""
    services: list[Kept] = []

    def played(customer):
        model = ModelSimulatedUser(customer)
        if service_folder is None:
            return model
        loopback, service = simulated_user_over_json(model, service_folder)
        services.append(service)
        return loopback
    monkeypatch.setattr(module, "ModelSimulatedUser", played)
    return services


def _each_conversation_ended(services: list[Kept]) -> None:
    """Every conversation the simulated user was asked about was ended once, after its last
    message."""
    calls = [(call, json.loads(body)) for service in services for call, body in service.requests]
    asked = [held["conversation"] for call, held in calls
             if call == "simulated_user.next_message"]
    ended = [held["conversation"] for call, held in calls
             if call == "simulated_user.end_conversation"]
    assert asked and sorted(ended) == sorted(set(asked))
    for at, (call, held) in enumerate(calls):
        if call == "simulated_user.next_message":
            assert ("simulated_user.end_conversation",
                    {"conversation": held["conversation"]}) in calls[at:]


def _same(value, root: str):
    """``value`` with what differs between two runs left out, and ``root`` named alike."""
    if isinstance(value, dict):
        return {key: _same(one, root) for key, one in value.items() if key not in _DRAWN}
    if isinstance(value, list):
        return [_same(one, root) for one in value]
    if isinstance(value, str):
        return _TRACE.sub("TRACE", _TIME.sub("TIME", value.replace(root, "ROOT")))
    return value


def _read(path: Path, root: str):
    """What the file at ``path`` holds that two runs of the same conversations share. A log's
    rows are read in any order, as calls made at once are logged in the order they return, and
    the judge's calls are numbered in the order it makes them, which is drawn alike. A
    report's model cost is read from the run's call logs, which do not hold the calls of a
    simulated user that keeps its own."""
    if path.suffix == ".json":
        held = _same(json.loads(path.read_text()), root)
        return {key: one for key, one in held.items() if key != "cost"}
    if path.suffix == ".jsonl":
        rows = [_same(row, root) for row in read_jsonl(path)]
        if path.name == JUDGE_LOG:
            rows = [{key: one for key, one in row.items() if key != "unit_id"} for row in rows]
        return sorted(rows, key=json.dumps)
    return [line for line in _same(path.read_text(), root).splitlines()
            if not line.startswith(_DRAWN_LINES)]


def _run_files(run: Path) -> dict[str, Path]:
    return {path.relative_to(run).as_posix(): path for path in sorted(run.rglob("*"))
            if path.is_file() and not path.name.endswith(".lock")}


def _assert_the_same_run(one: Path, other: Path, one_root: Path, other_root: Path,
                         left_out: set[str]) -> None:
    ones, others = _run_files(one), _run_files(other)
    assert set(ones) - left_out == set(others) - left_out
    for name in sorted(set(ones) - left_out):
        assert _read(ones[name], str(one_root)) == _read(others[name], str(other_root)), name


def _played(tmp_path: Path, monkeypatch, *, through_json: bool) -> dict:
    root = tmp_path / ("over_json" if through_json else "in_process")
    root.mkdir()
    service = root / "service"
    services = _played_by(monkeypatch, desk, service if through_json else None)
    customer = Recording()
    out = desk.runs_of(root) / "run"
    ran = desk.run(root, out, package_dir=_package(root), customer=customer)
    assert desk.concluded(ran), ran["stderr"]
    log = (service if through_json else out) / CALL_LOG
    return {"root": root, "out": out, "sent": customer.sent, "log": log, "services": services}


def test_a_run_played_through_json_is_the_run_played_in_process(tmp_path, monkeypatch):
    in_process = _played(tmp_path, monkeypatch, through_json=False)
    through_json = _played(tmp_path, monkeypatch, through_json=True)
    assert in_process["sent"] and through_json["sent"] == in_process["sent"]
    assert not (through_json["out"] / CALL_LOG).exists()
    _each_conversation_ended(through_json["services"])
    assert _read(through_json["log"], "") == _read(in_process["log"], "")
    _assert_the_same_run(in_process["out"], through_json["out"], in_process["root"],
                         through_json["root"], {CALL_LOG.as_posix(), "lineage.json"})


@pytest.fixture
def _priced(monkeypatch):
    deadline_run.price_and_shorten(monkeypatch)


def _stopped_and_resumed(tmp_path: Path, monkeypatch, *, through_json: bool) -> dict:
    root = tmp_path / ("over_json" if through_json else "in_process")
    root.mkdir()
    service = root / "service"
    services = _played_by(monkeypatch, deadline_run, service if through_json else None)
    out = desk.runs_of(root) / "cut"
    _package(root)
    held = deadline_run.Held(hold=CONVERSATIONS[2][0], returns_while_stopping=True)
    cut = deadline_run.stopped_by_its_deadline(root, out, customer=held)
    assert cut["code"] == 1, cut["stderr"]
    customer = Recording(CONVERSATIONS[2:])
    resumed = deadline_run.resume(root, out, customer=customer)
    assert desk.concluded(resumed), resumed["stderr"]
    log = (service if through_json else out) / CALL_LOG
    return {"root": root, "out": out, "sent": customer.sent, "log": log, "services": services}


@pytest.mark.usefixtures("_priced")
def test_a_stopped_run_resumed_through_json_goes_on_as_one_resumed_in_process(
        tmp_path, monkeypatch):
    in_process = _stopped_and_resumed(tmp_path, monkeypatch, through_json=False)
    through_json = _stopped_and_resumed(tmp_path, monkeypatch, through_json=True)
    assert in_process["sent"] and through_json["sent"] == in_process["sent"]
    assert not (through_json["out"] / CALL_LOG).exists()
    _each_conversation_ended(through_json["services"])
    # The conversation the deadline stopped is played again as an attempt of its own, so no
    # call of it shares a unit with the call the deadline stopped.
    units = [row["unit_id"] for row in read_jsonl(through_json["log"])]
    assert len(set(units)) == len(units)
    third = json.loads((through_json["out"] / "planned_episodes.jsonl").read_text()
                       .splitlines()[2])["episode"]
    assert {unit.split(":")[0] for unit in units if unit.startswith(third)} == {
        f"{third}__attempt_1", f"{third}__attempt_2"}
    assert _read(through_json["log"], "") == _read(in_process["log"], "")
    _assert_the_same_run(in_process["out"], through_json["out"], in_process["root"],
                         through_json["root"], {CALL_LOG.as_posix(), "lineage.json"})
