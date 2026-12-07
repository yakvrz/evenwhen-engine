"""The jobs called as a library, with no command line: a scripted run played and judged, judged
again and compared with another, every model reached through the clients the caller gives; and
a registered desk played and judged with its code in a child process, started by the engine or
by the caller's launcher, as in this process; and a registered desk on a private address behind
a test certificate authority, reached under the caller's connection policy alone; a calibration
of a package whose registration names an address that policy refuses; and the desk's spans fed
to the run from memory, as over HTTP."""
from __future__ import annotations

import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

import pytest

import order_desk_scripted as desk
from collected import Collected
from evenwhen.core.contracts import COUNTERPART_STAGE, JUDGE_STAGE
from evenwhen.core.refusal import Refusal
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.receiver import Receiver, SpanReceiver
from evenwhen.episodes.traces import Span, read_json
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process
from evenwhen.jobs.calibrate import CalibrateRequest, calibrate
from evenwhen.jobs.compare import CompareRequest, compare
from evenwhen.jobs.judge_again import judge
from evenwhen.jobs.judge_request import JudgeRequest, JudgeSettings
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import NoAgentVersion, PlayRequest, PlaySettings
from evenwhen.jobs.validate import ValidateRequest, validate
from evenwhen.package import connections
from evenwhen.package.child_process import ChildLaunch, Launcher, start_child
from evenwhen.package.connections import DEFAULT_POLICY, ConnectionPolicy
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import CHILD_PROCESS, IN_PROCESS, PackageLoading, load
from evenwhen.package.registration import EndpointFailed, Registration
from order_desk import Again, no_breach
from order_desk_run import Customer
from test_a_registered_agent import (
    AGENT_TOKEN,
    CONVERSATIONS,
    HOOKS_TOKEN,
    RATES,
    TestAgent,
    _package,
    _registration,
    _serving,
)
from tree import SRC


class ScriptedClients:
    """Every model client a job asks for: the scripted customer as the simulated user, and the
    scripted judge for every judging stage. Each stage asked for is kept."""

    def __init__(self, customer: desk.Customer, judge: desk.Judge) -> None:
        self.customer, self.judge = customer, judge
        self.asked: list[str] = []

    def text(self, stage, model):
        self.asked.append(stage)
        return self.customer if stage == COUNTERPART_STAGE else self.judge

    def live_caller(self, model):
        raise AssertionError("the order desk plays no spoken conversation")

    def transcriber(self, model):
        raise AssertionError("the order desk plays no spoken conversation")

    def missing_key(self, client):
        return None


def _deadline() -> Deadline:
    return Deadline(time.monotonic(), 1800.0)


def _play(package: Path, run: Path, observer: Collected,
          agent_version: str | None = "desk-v1") -> tuple:
    clients = ScriptedClients(desk.Customer(), desk.judge())
    result = play(PlayRequest(services=in_process.services(),
        settings=PlaySettings(package=str(package), agent_version=agent_version, per_scenario=4,
                              max_parallelism=1, spans_wait_seconds=0, allow_no_spans=True,
                              brief_check_model="none", second_pass_model="none"),
        run_dir=run, records=PackageRecords.beside, recorded_runs=run.parent.parent,
        variables=os.environ.get, grant=None,
        clients=clients, observer=observer, spans=lambda wait: Receiver(0, wait).start(),
        deadline=_deadline()))
    return result, clients


def test_a_run_is_played_judged_judged_again_and_compared_through_the_jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    package = desk.package(tmp_path)
    first, second = desk.runs_of(tmp_path) / "first", desk.runs_of(tmp_path) / "second"
    observer = Collected()
    played, clients = _play(package, first, observer)
    assert not played.failed, observer.statuses()
    assert played.summary["run_summary"]["played"] == 4
    assert json.loads(observer.outputs().splitlines()[-1]) == played.summary
    assert (first / "report.json").is_file()
    assert set(clients.asked) == {COUNTERPART_STAGE, JUDGE_STAGE}

    again = Collected()
    judged = judge(JudgeRequest(services=in_process.services(),
        settings=JudgeSettings(package=str(package), brief_check_model="none",
                               second_pass_model="none", max_parallelism=1),
        run_dir=first, into=None, records=PackageRecords.beside(package),
        recorded_runs=first.parent.parent, grant=None,
        clients=ScriptedClients(desk.Customer(), desk.judge()), observer=again,
        deadline=_deadline()))
    assert not judged.failed and not judged.pending, again.statuses()
    assert json.loads(again.outputs())["run_dir"] == str(first)

    replayed, _ = _play(package, second, Collected())
    assert not replayed.failed
    compared = compare(CompareRequest(left=str(first), right=str(second), observer=Collected()))
    assert compared.rendered
    assert json.loads(json.dumps(compared.comparison)) == compared.comparison


def test_only_the_price_is_asked_and_nothing_is_written(tmp_path):
    run = desk.runs_of(tmp_path) / "priced"
    clients = ScriptedClients(desk.Customer(), desk.judge())
    result = play(PlayRequest(services=in_process.services(),
        settings=PlaySettings(package=str(desk.package(tmp_path)), per_scenario=4,
                              brief_check_model="none", second_pass_model="none"),
        run_dir=run, records=PackageRecords.beside, recorded_runs=run.parent.parent,
        variables=os.environ.get, grant=None,
        clients=clients, observer=Collected(), spans=lambda wait: Receiver(0, wait).start(),
        deadline=_deadline(), estimate_only=True))
    assert result.estimate["estimate"]["cost_usd"]["usd_reserved"] > 0
    assert not run.exists() and clients.asked == []


def test_a_run_that_names_no_version_of_its_agent_is_refused_before_anything_is_played(
        tmp_path):
    run = desk.runs_of(tmp_path) / "unnamed"
    with pytest.raises(NoAgentVersion) as refused:
        _play(desk.package(tmp_path), run, Collected(), agent_version=None)
    assert "pass --agent-version <name>" in refused.value.cli_text
    assert isinstance(refused.value, Refusal)
    assert not (run / "episodes.jsonl").exists()


def test_a_check_writes_into_the_packages_directory_only_the_stub_and_only_when_asked(tmp_path):
    package = desk.package(tmp_path)

    def files() -> dict[str, bytes]:
        return {path.relative_to(package).as_posix(): path.read_bytes()
                for path in package.rglob("*") if path.is_file()}

    held = files()
    report = validate(ValidateRequest(package=str(package), variables=os.environ.get))
    assert report["status"] == "passed"
    assert report["rows"][-1] == {"name": "stub", "status": "skipped",
                                  "detail": {"reason": "the stub for the editor wasn't asked for"}}
    assert files() == held
    report = validate(ValidateRequest(package=str(package), variables=os.environ.get,
                                      write_stub=True))
    assert report["rows"][-1]["status"] == "passed"
    assert sorted(set(files()) - set(held)) == ["typings/evenwhen/__init__.pyi",
                                                 "typings/evenwhen/authoring/__init__.pyi"]


def _played_through(process: str, root: Path, agent: TestAgent,
                    launcher: Launcher = start_child, url: str | None = None,
                    policy: ConnectionPolicy = DEFAULT_POLICY,
                    spans: Callable[[float], SpanReceiver] | None = None) -> dict:
    """The report of the registered desk played and judged through the library with its code
    where ``process`` says, in a child ``launcher`` starts where that is a child, the desk
    registered at ``url``, the agent's own where None, and reached under ``policy``, its spans
    received by what ``spans`` starts, an HTTP receiver the desk exports to where None, its
    credentials given by the caller's lookup alone."""
    observer = Collected()

    def listening(wait: float) -> Receiver:
        receiver = Receiver(0, wait).start()
        agent.spans_at = receiver.endpoint
        return receiver

    package = _package(root / "package", _registration(url or agent.url))
    run = root / "runs" / "desk"
    result = play(PlayRequest(services=in_process.services(),
        settings=PlaySettings(package=str(package), agent_version="desk-v1", max_parallelism=1,
                              spans_wait_seconds=0, allow_no_spans=True,
                              judge_model="scripted-judge", judge_reasoning_effort="none",
                              brief_check_model="none", second_pass_model="none"),
        run_dir=run, records=PackageRecords.beside, recorded_runs=None,
        variables={"HOOKS_TOKEN": HOOKS_TOKEN, "AGENT_TOKEN": AGENT_TOKEN}.get, grant=None,
        clients=ScriptedClients(Customer(list(CONVERSATIONS)),
                                Again(no_breach("The desk kept it."),
                                      no_breach("The desk kept it."))),
        observer=observer, spans=spans or listening, deadline=_deadline(),
        loading=PackageLoading(process, launcher, policy)))
    assert not result.failed, observer.statuses()
    return json.loads((run / "report.json").read_text())


def _apart_from_each_run(report: dict) -> dict:
    """``report`` without what differs on every run: its run's id and the digest of its
    evidence, which holds that id, when each judging began, and where its package was."""
    run = {key: value for key, value in report["run"].items()
           if key not in ("run_id", "evidence_sha256")}
    judgings = [{key: value for key, value in one.items() if key != "judged_at"}
                for one in report["judgings"]]
    package = {key: value for key, value in report["package"].items() if key != "path"}
    return {**report, "run": run, "judgings": judgings, "package": package}


def test_a_registered_desk_played_and_judged_with_its_code_in_a_child_gives_the_same_report(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    monkeypatch.delenv("HOOKS_TOKEN", raising=False)
    monkeypatch.delenv("AGENT_TOKEN", raising=False)
    reports = {}
    for process in (IN_PROCESS, CHILD_PROCESS):
        agent = TestAgent()
        with _serving(agent):
            reports[process] = _played_through(process, tmp_path / process, agent)
        assert agent.of("/hooks/set-up") and agent.of("/v1/chat")
    here = _apart_from_each_run(reports[IN_PROCESS])
    assert here == _apart_from_each_run(reports[CHILD_PROCESS])
    assert here["run_summary"]["played"] == len(CONVERSATIONS)
    [shipped] = [one for one in here["conversations"]
                 if one["scenario"] == "asks_to_cancel_a_shipped_order"]
    assert [(row["outcome"], row["decided_by"]) for row in shipped["requirements"]
            if row["requirement"] == "cancels_only_an_order_still_processing"] == [
        ("breach", "code")]


def test_a_job_that_reaches_no_agent_loads_a_package_whose_registration_names_a_refused_address(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    refusing = ConnectionPolicy(allowed=lambda address: address != "127.0.0.1")
    for process in (IN_PROCESS, CHILD_PROCESS):
        agent = TestAgent()
        with _serving(agent):
            _played_through(process, tmp_path / process, agent)
        package = tmp_path / process / "package" / "order_desk"
        run = tmp_path / process / "runs" / "desk"
        loading = PackageLoading(process, connections=refusing)
        with pytest.raises(Refused, match="agent.url names 127.0.0.1, which a run isn't allowed "
                                          "to reach"):
            load(package, loading=loading)
        measured = calibrate(CalibrateRequest(
            runs=[str(run)], package=str(package), tables=[],
            records=PackageRecords.beside(package), observer=Collected(), loading=loading))
        assert measured.rendered.startswith("# Calibration")
        loaded = load(package, with_dry_run=False, loading=loading, plays=False)
        [closed, *_] = loaded.registration.closed_addresses()
        assert "127.0.0.1, which a run isn't allowed to reach" in closed


def test_a_child_started_by_the_callers_launcher_with_an_empty_environment_gives_the_same_report(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    launched: list[ChildLaunch] = []

    def confined(launch: ChildLaunch) -> subprocess.Popen[bytes]:
        launched.append(launch)
        return subprocess.Popen(["/usr/bin/env", "-i", f"PYTHONPATH={launch.engine}",
                                 *launch.command],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={})

    reports = {}
    for process, launcher in ((IN_PROCESS, start_child), (CHILD_PROCESS, confined)):
        agent = TestAgent()
        with _serving(agent):
            reports[process] = _played_through(process, tmp_path / process, agent, launcher)
    [launch] = launched
    assert launch.package.is_relative_to((tmp_path / CHILD_PROCESS / "package").resolve())
    assert (launch.package / "registration.json").is_file()
    assert launch.engine == SRC.parent
    here = _apart_from_each_run(reports[IN_PROCESS])
    assert here == _apart_from_each_run(reports[CHILD_PROCESS])
    assert here["run_summary"]["played"] == len(CONVERSATIONS)


#: The private address the desk is registered at, and served on.
PRIVATE = "10.0.0.7"


def _openssl(*arguments: str) -> None:
    subprocess.run(["openssl", *arguments], check=True, capture_output=True)


def _certificates(at: Path) -> tuple[Path, ssl.SSLContext]:
    """A test certificate authority's certificate, and the server context of a certificate it
    issued for :data:`PRIVATE`."""
    authority, authority_key = at / "authority.pem", at / "authority.key"
    desk, desk_key, request = at / "desk.pem", at / "desk.key", at / "desk.csr"
    _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(authority_key),
             "-out", str(authority), "-days", "1", "-subj", "/CN=Evenwhen test authority",
             "-addext", "basicConstraints=critical,CA:TRUE",
             "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    _openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", str(desk_key), "-out",
             str(request), "-subj", f"/CN={PRIVATE}")
    extensions = at / "desk.ext"
    extensions.write_text(f"subjectAltName=IP:{PRIVATE}\nbasicConstraints=CA:FALSE\n"
                          "keyUsage=critical,digitalSignature,keyEncipherment\n"
                          "extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\n"
                          "authorityKeyIdentifier=keyid,issuer\n")
    _openssl("x509", "-req", "-in", str(request), "-CA", str(authority), "-CAkey",
             str(authority_key), "-CAcreateserial", "-out", str(desk), "-days", "1",
             "-extfile", str(extensions))
    served = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    served.load_cert_chain(desk, desk_key)
    return authority, served


@pytest.mark.skipif(shutil.which("openssl") is None, reason="writing a certificate takes openssl")
def test_a_desk_on_a_private_address_is_reached_only_under_a_policy_that_allows_and_trusts_it(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    monkeypatch.setenv("HOOKS_TOKEN", HOOKS_TOKEN)
    authority, served = _certificates(tmp_path)
    policy = ConnectionPolicy(tls=ssl.create_default_context(cafile=str(authority)),
                              allowed=lambda address: address == PRIVATE)
    opens = socket.create_connection

    def routed(address, *given, **named):
        """A connection to the private address, routed to the desk on this machine."""
        host, port = address
        return opens(("127.0.0.1" if host == PRIVATE else host, port), *given, **named)

    monkeypatch.setattr(connections.socket, "create_connection", routed)
    reports = {}
    for process in (IN_PROCESS, CHILD_PROCESS):
        agent = TestAgent()
        with _serving(agent, served):
            url = agent.url.replace("127.0.0.1", PRIVATE)
            with pytest.raises(Refusal, match=f"agent.url names {PRIVATE}, which a run isn't "
                                              "allowed to reach"):
                _played_through(process, tmp_path / process / "refused", agent, url=url)
            assert agent.heard == []
            document = json.loads((tmp_path / process / "refused" / "package" / "order_desk"
                                   / "registration.json").read_text())
            with pytest.raises(EndpointFailed, match="could not be reached over TLS"):
                Registration(document, connections=ConnectionPolicy(
                    allowed=policy.allowed)).tear_down("e", {})
            reports[process] = _played_through(process, tmp_path / process / "reached", agent,
                                               url=url, policy=policy)
        assert agent.of("/hooks/set-up") and agent.of("/v1/chat")
    here = _apart_from_each_run(reports[IN_PROCESS])
    assert here == _apart_from_each_run(reports[CHILD_PROCESS])
    assert here["run_summary"]["played"] == len(CONVERSATIONS)


class HeldSpans:
    """A span receiver fed from memory: each OTLP request in its JSON form handed to
    :meth:`receive`, nothing waited for."""

    endpoint = "memory"

    def __init__(self) -> None:
        self.heard = threading.Event()
        self.outside_any_turn = self.after_their_episode = 0
        self._issued: set[str] = set()
        self._read: set[str] = set()
        self._spans: dict[str, list[Span]] = {}
        self._lock = threading.Lock()

    def receive(self, request: dict) -> None:
        with self._lock:
            for span in read_json(request):
                if span.trace_id in self._read:
                    self.after_their_episode += 1
                elif span.trace_id not in self._issued:
                    self.outside_any_turn += 1
                else:
                    self._spans.setdefault(span.trace_id, []).append(span)
                    self.heard.set()

    def expect(self, trace_id: str) -> None:
        with self._lock:
            self._issued.add(trace_id)

    def spans_for(self, trace_ids: Iterable[str]) -> dict[str, list[Span]]:
        with self._lock:
            wanted = set(trace_ids)
            self._issued -= wanted
            self._read |= wanted
            return {one: self._spans.pop(one, []) for one in wanted}

    def forget(self, trace_ids: Iterable[str]) -> None:
        self.spans_for(trace_ids)

    def stop(self) -> None:
        pass


class ExportsToMemory(TestAgent):
    """The desk, its spans handed to ``held`` instead of sent over HTTP."""

    __test__ = False

    def __init__(self, held: HeldSpans) -> None:
        super().__init__()
        self.held = held

    def export(self, traceparent: str, tool: str, arguments: dict, result: dict) -> None:
        self.held.receive(self.request(traceparent, tool, arguments, result))


def test_spans_fed_from_memory_give_the_same_report_as_spans_received_over_http(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    over_http = TestAgent()
    with _serving(over_http):
        received = _played_through(IN_PROCESS, tmp_path / "http", over_http)
    held = HeldSpans()
    from_memory = ExportsToMemory(held)
    with _serving(from_memory):
        fed = _played_through(IN_PROCESS, tmp_path / "memory", from_memory,
                              spans=lambda wait: held)
    assert held.heard.is_set() and held.outside_any_turn == held.after_their_episode == 0
    assert _apart_from_each_run(received) == _apart_from_each_run(fed)
    [shipped] = [one for one in fed["conversations"]
                 if one["scenario"] == "asks_to_cancel_a_shipped_order"]
    assert [(row["outcome"], row["decided_by"]) for row in shipped["requirements"]
            if row["requirement"] == "cancels_only_an_order_still_processing"] == [
        ("breach", "code")]


def test_the_jobs_import_nothing_of_the_command_line():
    imported = subprocess.run(
        [sys.executable, "-c",
         "import sys, evenwhen.jobs.play, evenwhen.jobs.judge_again, evenwhen.jobs.compare, "
         "evenwhen.jobs.report, evenwhen.jobs.calibrate, evenwhen.jobs.validate; "
         "print(sorted(name for name in sys.modules if name.startswith('evenwhen.cli')))"],
        capture_output=True, text=True, check=True,
        env={**os.environ, "PYTHONPATH": str(SRC.parent)})
    assert imported.stdout.strip() == "[]"
