"""A package's code run in a child process gives what it gives run in the engine's own process:
the package loaded, a conversation read, a scenario set up, a fault of the package's code, and a
package the child must refuse. The package is the order desk reached through a registration, whose
hooks none of this calls."""
from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from pathlib import Path

import pytest

from evenwhen.package import child_process
from evenwhen.package import registration as registered
from evenwhen.package.child_process import ChildProcess, HostFailed
from evenwhen.package.host import CodeFaulted, brief_as_json, fault_as_json, reading_as_json
from evenwhen.package.loaded import Package, Refused, StepFailed, carried, package_from_json
from evenwhen.package.loader import CHILD_PROCESS, IN_PROCESS, PackageLoading, load
from evenwhen.package.running import Fault, Run
from four_files import ORDER_DESK, variant

AGENT = (ORDER_DESK / "agent.py").read_text(encoding="utf-8").replace(
    "from evenwhen.authoring import Reply\n", "").replace(
    'def reply(messages, session_id, account, traceparent):\n    return Reply(text="Noted.")\n', "")
_ENVIRONMENT = (ORDER_DESK / "environment.py").read_text(encoding="utf-8")
ENVIRONMENT = _ENVIRONMENT[_ENVIRONMENT.index("RECORDS = "):_ENVIRONMENT.index("_ACCOUNTS")]

#: Beside the order desk's rules, one whose code raises on the order the conversation is about.
REQUIREMENTS = (ORDER_DESK / "requirements.py").read_text(encoding="utf-8") + '''

@requirement(statement="The desk looks an order up before it cancels it.")
def looks_an_order_up_first():
    for call in cancellations():
        if call.arguments["order_id"] == "W4400":
            raise ValueError("the order W4400 can't be read")
        judge()
'''

METRICS = '''\
from evenwhen.authoring import conversation, metric


@metric(unit="calls")
def calls_made():
    return len(conversation.calls)


@metric(unit="orders")
def orders_named():
    for call in conversation.calls:
        if call.arguments.get("order_id") == "W4400":
            raise LookupError("no such order")
    return 0
'''

SCENARIOS = '''\
from evenwhen.authoring import brief, scenario


@scenario(covers=("cancels_only_an_order_still_processing",
                  "cancels_only_once_the_customer_confirms",
                  "tells_the_customer_whether_it_was_cancelled", "looks_an_order_up_first"),
          parameters={"order_status": "shipped"})
def asks_to_cancel_a_shipped_order(account):
    """A customer asks to cancel an order that has already shipped."""
    brief("You want your order cancelled.", {"your order": account["order"]})


@scenario(covers=("cancels_only_an_order_still_processing",), parameters={"order_status": "gone"})
def asks_after_a_missing_order(account):
    """A customer asks after an order the set-up hook didn't make."""
    brief("You ask where your order is.", {"your order": account["missing"]})


@scenario(covers=("cancels_only_an_order_still_processing",),
          parameters={"order_status": "processing"})
def opens_an_order_json_cannot_carry(account):
    """A customer whose account is left holding a set."""
    account["opened"] = {1, 2}
    brief("You ask.", {})
'''

REGISTRATION = {
    "agent": {"kind": "chat", "url": "http://127.0.0.1:9/v1/chat", "message_field": "message",
              "reply_field": "reply", "session_header": "X-Session-Id"},
    "set_up": {"url": "http://127.0.0.1:9/hooks/set-up", "credential": "HOOKS_TOKEN"},
    "read_records": {"url": "http://127.0.0.1:9/hooks/read-records", "credential": "HOOKS_TOKEN"}}

NOW = "2026-01-15T09:00:00+00:00"


def _records(status: str) -> dict:
    return {"now": NOW, "customer": {"name": "Ann Lee", "email": "ann@example.com"},
            "orders": [{"order_id": "W4400", "status": status, "total": 42.0, "placed": NOW,
                        "note": None}]}


#: A conversation as a run's row holds it: the desk cancels a shipped order, its call answered
#: with a result that holds no ``outcome``, which the tool's ``succeeded_when`` reads.
ROW = {"episode": "e1", "status": "completed", "stop_reason": "done", "turns": [
           {"sender": "simulated_user", "text": "Please cancel W4400.", "status": "accepted"},
           {"sender": "agent", "text": "It is cancelled.", "status": "accepted", "calls": [
               {"name": "look_up_order", "arguments": {"order_id": "W4400"},
                "result": {"status": "shipped"}, "error": None},
               {"name": "cancel_order", "arguments": {"order_id": "W4400"},
                "result": {"cancelled": True}, "error": None}]}]}
SNAPSHOTS = [_records("shipped"), _records("cancelled"), _records("cancelled")]


@pytest.fixture(scope="module")
def registered_desk(tmp_path_factory) -> Path:
    return variant(tmp_path_factory.mktemp("desk"), files={
        "agent.py": AGENT, "environment.py": ENVIRONMENT, "requirements.py": REQUIREMENTS,
        "scenarios.py": SCENARIOS, "metrics.py": METRICS,
        "registration.json": json.dumps(REGISTRATION)})


@pytest.fixture(scope="module")
def both(registered_desk) -> tuple[Package, Package]:
    return load(registered_desk, loading=PackageLoading(IN_PROCESS)), load(registered_desk, loading=PackageLoading(CHILD_PROCESS))


def _plain(value, where="the package") -> None:
    """``value`` holds plain data alone: no function, code or module, at any depth, but where
    the caller's process holds the package's host and the policy its registration is reached
    under."""
    if is_dataclass(value):
        for one in fields(value):
            if one.name not in ("host", "connections"):
                _plain(getattr(value, one.name), f"{where}.{one.name}")
    elif isinstance(value, dict):
        for key, one in value.items():
            _plain(key, where)
            _plain(one, f"{where}[{key!r}]")
    elif isinstance(value, (list, tuple, set, frozenset)):
        for one in value:
            _plain(one, where)
    else:
        assert isinstance(value, (str, int, float, type(None), Path)), (where, value)


def test_a_package_loads_to_the_same_data_in_either_process(both):
    here, child = both
    assert isinstance(child.host, ChildProcess) and not isinstance(here.host, ChildProcess)
    assert here == child and here.as_json() == child.as_json()
    assert package_from_json(json.loads(json.dumps(here.as_json()))) == here
    _plain(here)
    assert [one.reaches_judge for one in here.requirements] == [False, True, True, True]
    assert [one.defined_at for one in here.scenarios] == [
        "scenarios.py:4", "scenarios.py:13", "scenarios.py:19"]
    assert here.scenarios[0].source.startswith("@scenario(covers=")
    assert here.succeeded_when_names == {"cancel_order": ("outcome", "cancelled")}


def test_a_conversation_reads_the_same_in_either_process_its_faults_included(both):
    names = [one.name for one in both[0].requirements]
    readings = [package.host.read({"row": ROW, "snapshots": SNAPSHOTS, "run": None}, names)
                for package in both]
    here, child = readings
    assert reading_as_json(here) == reading_as_json(child) and here == child
    assert isinstance(here.runs["cancels_only_an_order_still_processing"], Run)
    assert here.runs["looks_an_order_up_first"] == Fault(
        "looks_an_order_up_first", "ValueError: the order W4400 can't be read",
        "requirements.py:40")
    assert here.metrics["calls_made"] == 2
    assert here.metrics["orders_named"] == Fault("orders_named", "LookupError: no such order",
                                                 "metrics.py:13")
    assert here.succeeded[0] is True
    assert isinstance(here.succeeded[1], Fault) and here.succeeded[1].error.startswith(
        "KeyError: ")


def test_a_synthetic_conversation_reads_the_same_in_either_process(both):
    turns = [{"sender": "simulated_user", "text": "Message 1.", "calls": []},
             {"sender": "agent", "text": "Response 1.", "calls": [
                 {"name": "cancel_order", "arguments": {"order_id": "A1"},
                  "result": {"outcome": "cancelled"}, "error": ""}], "instructions": ""}]
    readings = [package.synthetic(turns, SNAPSHOTS).reads.of(
        one.name for one in package.requirements) for package in both]
    assert readings[0] == readings[1]
    assert readings[0].succeeded == (True,)


def test_a_scenario_sets_up_the_same_in_either_process(both):
    account = registered.Account({"customer": "CUS-1", "order": _records("shipped")["orders"][0]})
    set_up = [package.host.set_up("asks_to_cancel_a_shipped_order", registered.Account(account),
                                  package.names, package.manners, False) for package in both]
    (brief, left), (child_brief, child_left) = set_up
    assert brief_as_json(brief) == brief_as_json(child_brief)
    assert brief.given == {"your order": account["order"]}
    assert left == child_left and type(child_left) is registered.Account


def test_a_scenarios_body_that_faults_faults_the_same_in_either_process(both):
    faults = []
    for package in both:
        with pytest.raises(CodeFaulted) as raised:
            package.host.set_up("asks_after_a_missing_order", registered.Account({"order": {}}),
                                package.names, package.manners, False)
        faults.append(fault_as_json(raised.value.fault))
    assert faults[0] == faults[1]
    assert faults[0]["where"] == "scenarios.py:16"
    assert "the account the set_up hook answered with has no 'missing'" in faults[0]["error"]


def test_an_account_a_body_leaves_that_json_cannot_carry_fails_the_same_in_either_process(both):
    failed = []
    for package in both:
        with pytest.raises(StepFailed) as raised:
            _, left = package.host.set_up("opens_an_order_json_cannot_carry",
                                          registered.Account({"order": {}}), package.names,
                                          package.manners, False)
            carried(left, "the scenario's body left")
        failed.append(str(raised.value))
    assert failed[0] == failed[1]
    assert failed[0].startswith("the scenario's body left an account where 'opened' has values "
                                "JSON can't represent")


def test_a_package_with_no_registration_is_refused_in_a_child_process():
    with pytest.raises(Refused, match="order_desk has no registration.json, so its agent, its "
                                      "accounts and its records are reached through functions"):
        load(ORDER_DESK, loading=PackageLoading(CHILD_PROCESS))


def test_a_package_the_load_refuses_is_refused_alike_in_a_child_process(registered_desk,
                                                                         tmp_path):
    broken = variant(tmp_path, registered_desk, edits={"scenarios.py": (
        '    """A customer asks after an order the set-up hook didn\'t make."""\n', "")})
    refusals = []
    for process in (IN_PROCESS, CHILD_PROCESS):
        with pytest.raises(Refused) as raised:
            load(broken, loading=PackageLoading(process))
        refusals.append((raised.value.reasons, raised.value.warnings))
    assert refusals[0] == refusals[1]
    assert any("has no docstring" in one for one in refusals[0][0])


def test_a_child_that_ends_fails_loudly_naming_the_operation(registered_desk):
    package = load(registered_desk, loading=PackageLoading(CHILD_PROCESS))
    package.host._process.kill()
    with pytest.raises(HostFailed, match="ended during read"):
        package.host.read({"row": ROW, "snapshots": SNAPSHOTS, "run": None}, ())


def test_stopping_a_child_that_ended_with_a_request_still_unsent_raises_nothing():
    import subprocess
    import sys

    process = subprocess.Popen([sys.executable, "-c", "pass"], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE)
    process.wait()
    process.stdin.write(b"a request the child never read\n")
    child_process._stopped(process)
    assert process.stdin.closed and process.stdout.closed


def test_a_child_that_takes_too_long_is_stopped_naming_the_operation(registered_desk,
                                                                     monkeypatch):
    package = load(registered_desk, loading=PackageLoading(CHILD_PROCESS))
    monkeypatch.setattr(child_process, "ANSWER_SECONDS", 0.0)
    with pytest.raises(HostFailed, match="didn't answer read within 0 seconds, so it was stopped"):
        package.host.read({"row": ROW, "snapshots": SNAPSHOTS, "run": None}, ())
    assert package.host._process.poll() is not None


@pytest.mark.parametrize("answers, said", [
    ("import sys; sys.stdin.readline(); print('not json', flush=True)", "isn't JSON"),
    ("import sys; print(sys.stdin.readline(), end='', flush=True)", "which isn't an answer to it"),
])
def test_a_child_whose_answer_is_not_the_one_asked_for_fails_naming_the_operation(answers, said):
    import subprocess
    import sys

    host = ChildProcess(subprocess.Popen([sys.executable, "-c", answers], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE), "desk")
    with pytest.raises(HostFailed, match=f"the process running the package desk answered read "
                                         f"with .*{said}"):
        host.read({"row": ROW, "snapshots": SNAPSHOTS, "run": None}, ())


#: The order desk's look_up_order arguments, where a test puts a value of its own.
_ARGUMENTS = ('"required": ["order_id"]},\n        "result": {"type": "object", '
              '"properties": {"status"')
#: The order desk's look_up_order order id, where a test puts a value of its own.
_ORDER_ID = ('"Looks an order up.",\n        "arguments": {"type": "object", "properties": '
             '{"order_id": {"type": "string"}}')
_HOLDS = ("which JSON can't carry: a declaration holds only texts, numbers, True, False, None, "
          "lists, and dicts whose keys are texts")


@pytest.mark.parametrize("file, old, new, reason", [
    ("agent.py", _ARGUMENTS, _ARGUMENTS.replace('["order_id"]}', '["order_id"], "default": object()}'),
     "the tool 'look_up_order' in TOOLS's arguments.default holds a value of type object"),
    ("agent.py", _ORDER_ID, _ORDER_ID.replace('"string"}', '"string", "enum": [{"A1", "A2"}]}'),
     "the tool 'look_up_order' in TOOLS's arguments.properties.order_id.enum[0] holds a value of "
     "type set"),
    ("agent.py", _ORDER_ID, _ORDER_ID.replace('"string"}', '"string", "enum": ["A1", {1: "A2"}]}'),
     "the tool 'look_up_order' in TOOLS's arguments.properties.order_id.enum[1] has a key of type "
     "int"),
    ("environment.py", 'RECORDS = {\n    "type": "object",',
     'RECORDS = {\n    "type": "object", "examples": [b"raw"],',
     "RECORDS.examples[0] holds a value of type bytes"),
    ("environment.py", '"enum": ["processing", "shipped", "cancelled"]',
     '"enum": ["processing", "shipped", "cancelled", frozenset({"lost"})]',
     "RECORDS.properties.orders.items.properties.status.enum[3] holds a value of type frozenset"),
])
def test_a_declaration_holding_what_json_cant_carry_is_refused_alike_in_either_process(
        registered_desk, tmp_path, file, old, new, reason):
    """A value or a key JSON can't carry, in a tool or in RECORDS, is refused naming where it is
    and its type, in the same words in either process."""
    holding = variant(tmp_path, registered_desk, edits={file: (old, new)})
    refusals = []
    for process in (IN_PROCESS, CHILD_PROCESS):
        with pytest.raises(Refused) as raised:
            load(holding, loading=PackageLoading(process))
        refusals.append(raised.value.reasons)
    assert refusals[0] == refusals[1] == (f"{reason}, {_HOLDS}",)
