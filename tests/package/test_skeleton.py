"""The scaffold `init` writes: a package for an order agent with logged-in customers, and next
to it the mocks of the store's staging API, agent service and test hooks it runs against; and
`init --voice`, the same agent on a call."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

import lab_command
from evenwhen.package import skeleton

#: The token the tests start the staging mock with.
TOKEN = "a-token-for-the-tests"
AUTHORIZED = {"Authorization": f"Bearer {TOKEN}"}


def _init(tmp_path, *flags, name="order_desk"):
    with contextlib.redirect_stdout(io.StringIO()):
        assert lab_command.main(["init", str(tmp_path / name), *flags]) == 0
    return tmp_path / name, tmp_path / f"{name}-mocks"


def _mock(mocks, which):
    spec = importlib.util.spec_from_file_location(f"scaffold_{which}", mocks / f"{which}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@contextlib.contextmanager
def _served(module):
    """One mock's app, served on an ephemeral local port."""
    bound = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    bound.bind(("127.0.0.1", 0))
    bound.listen(8)
    server = uvicorn.Server(uvicorn.Config(module.app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [bound]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the mock did not come up"
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{bound.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_init_writes_the_package_and_its_mocks_next_to_it(tmp_path):
    _init(tmp_path)
    written = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")
                     if p.is_file())
    assert written == ["order_desk-mocks/agent_service.py", "order_desk-mocks/hooks.py",
                       "order_desk-mocks/staging.py", "order_desk/README.md",
                       "order_desk/agent.py", "order_desk/environment.py",
                       "order_desk/registration.json", "order_desk/requirements.py",
                       "order_desk/ruff.toml", "order_desk/scenarios.py"]


def test_the_fresh_package_loads_with_nothing_to_warn_of_and_reaches_only_by_its_file(tmp_path):
    """The package as `init` writes it is one the load accepts, reached through
    registration.json alone, and its dry run finds nothing: every requirement
    records a check on some synthetic episode, every line of requirements.py runs,
    every name it uses is declared, and some scenario covers each requirement."""
    from evenwhen.package.loader import load

    package, _ = _init(tmp_path)
    loaded = load(package)
    assert loaded.warnings == ()
    assert [one.name for one in loaded.requirements] == [
        "cancels_only_an_order_still_processing", "cancels_only_once_the_customer_confirms",
        "tells_the_customer_whether_it_was_cancelled"]
    assert [one.name for one in loaded.scenarios] == [
        "asks_to_cancel_a_shipped_order", "asks_to_cancel_an_order_still_processing"]
    assert loaded.names == ("the agent", "the customer") and not loaded.agent_opens
    assert loaded.registration is not None and loaded.speaks is None
    assert loaded.reply == loaded.registration.reply
    assert [one.parameters for one in loaded.scenarios] == [{"order_status": "shipped"},
                                                            {"order_status": "processing"}]
    for name in ("agent.py", "environment.py"):
        assert "urllib" not in (package / name).read_text()


#: The token the real-process test gives each mock that reads one.
_PLACEHOLDERS = {"<a token you choose>": TOKEN, "<the same token>": TOKEN,
                 "<a token for the hooks>": "a-token-for-the-hooks",
                 "<the same token for the hooks>": "a-token-for-the-hooks"}


def _free_port() -> int:
    with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as bound:
        bound.bind(("127.0.0.1", 0))
        return bound.getsockname()[1]


def _wait_for(port: int) -> None:
    deadline = time.monotonic() + 30
    while True:
        with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return
        assert time.monotonic() < deadline, f"no mock came up on port {port}"
        time.sleep(0.1)


def test_the_readmes_commands_run_as_written_up_to_the_connection_check(tmp_path):
    """Each command the README shows, up to `validate --setups --connect`, as a real
    process: `evenwhen` and `python` from the path, each mock left running, on ports of
    its own in place of the ones the README names. No key is set and no model is called."""
    package, _ = _init(tmp_path)
    ports = {port: str(_free_port()) for port in ("8341", "8342", "8343")}

    def on_free_ports(text: str) -> str:
        for port, free in ports.items():
            text = text.replace(port, free)
        return text

    declared = package / "registration.json"
    declared.write_text(on_free_ports(declared.read_text()))
    repo = Path(__file__).resolve().parents[2]
    env = {key: value for key, value in os.environ.items()
           if key != "PYTHONPATH" and not key.startswith("EVENWHEN_")}
    env["PATH"] = os.pathsep.join([str(repo), str(Path(sys.executable).parent), env["PATH"]])
    blocks = re.findall(r"```sh\n(.*?)```", (package / skeleton.README).read_text(), re.S)
    mocks = []
    try:
        for block in blocks:
            for placeholder, value in _PLACEHOLDERS.items():
                block = block.replace(placeholder, value)
            block = on_free_ports(block)
            if "--port" in block:
                mocks.append(subprocess.Popen(["bash", "-ec", block], cwd=tmp_path, env=env,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                              start_new_session=True))
                continue
            if "--setups --connect" in block:
                for port in ports.values():
                    _wait_for(int(port))
            ran = subprocess.run(["bash", "-ec", block], cwd=tmp_path, env=env,
                                 capture_output=True, text=True, timeout=120)
            assert ran.returncode == 0, f"{block}\n{ran.stdout}\n{ran.stderr}"
            if "--setups --connect" in block:
                assert "- connect: passed" in ran.stdout and "- setups: passed" in ran.stdout
                break
        else:
            pytest.fail("the README shows no `validate --setups --connect`")
    finally:
        for mock in mocks:
            os.killpg(mock.pid, signal.SIGTERM)
            mock.wait(timeout=10)


def test_init_voice_writes_the_agent_reached_on_a_call_and_a_voice_line_next_to_it(tmp_path):
    _init(tmp_path, "--voice")
    written = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")
                     if p.is_file())
    assert written == ["order_desk-mocks/agent_service.py", "order_desk-mocks/hooks.py",
                       "order_desk-mocks/staging.py", "order_desk-mocks/voice.py",
                       "order_desk/README.md", "order_desk/agent.py",
                       "order_desk/environment.py", "order_desk/registration.json",
                       "order_desk/requirements.py", "order_desk/ruff.toml",
                       "order_desk/scenarios.py"]
    chat = skeleton.files("order_desk")
    for same in ("order_desk/environment.py", "order_desk/scenarios.py", "order_desk/ruff.toml",
                 "order_desk-mocks/staging.py", "order_desk-mocks/hooks.py"):
        assert (tmp_path / same).read_text() == chat[same], same


def test_the_fresh_voice_package_warns_only_that_no_scenario_covers_its_timing(tmp_path):
    """The agent reached on a call as `init --voice` writes it: reached through registration.json
    alone, at its voice endpoint, with the customer's id from the account, speaking first. It has
    the text agent's rules and one more that code decides from the call's timing. Every call tests
    that rule the same way, so no scenario covers it. Its dry run finds nothing else."""
    from evenwhen.package.loader import load

    package, _ = _init(tmp_path, "--voice")
    loaded = load(package)
    assert [one.partition(",")[0] for one in loaded.warnings] == [
        "no scenario covers the rule speaks_within_three_seconds_of_the_call_connecting"]
    assert loaded.reply is None and loaded.agent_opens
    assert loaded.registration is not None and loaded.speaks == loaded.registration.voice
    assert (loaded.speaks.url, loaded.speaks.session_id_header,
            dict(loaded.speaks.account_headers)) == (
        "ws://127.0.0.1:8344/v1/voice", "X-Session-Id", {"X-Customer-Id": "customer"})
    assert [one.parameters for one in loaded.scenarios] == [{"order_status": "shipped"},
                                                            {"order_status": "processing"}]
    for name in ("agent.py", "environment.py"):
        assert "urllib" not in (package / name).read_text()
    assert [one.name for one in loaded.requirements] == [
        "cancels_only_an_order_still_processing", "cancels_only_once_the_customer_confirms",
        "tells_the_customer_whether_it_was_cancelled",
        "speaks_within_three_seconds_of_the_call_connecting"]
    assert [one.name for one in loaded.scenarios] == [
        "asks_to_cancel_a_shipped_order", "asks_to_cancel_an_order_still_processing"]


def test_init_never_overwrites_and_takes_a_snake_case_name(tmp_path):
    _init(tmp_path)
    with pytest.raises(SystemExit, match="never overwrites"):
        lab_command.main(["init", str(tmp_path / "order_desk")])
    with pytest.raises(SystemExit, match="must be snake_case"):
        lab_command.main(["init", str(tmp_path / "Order-Desk")])
    assert not (tmp_path / "Order-Desk").exists()


def test_init_where_it_may_not_write_names_the_path_given(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    try:
        with pytest.raises(SystemExit) as refused:
            lab_command.main(["init", str(locked / "order_desk")])
    finally:
        locked.chmod(0o755)
    assert str(refused.value).startswith(f"error: can't write {locked / 'order_desk'}/")
    assert ".." not in str(refused.value)


@pytest.fixture
def staging_database(tmp_path, monkeypatch):
    """The store's database, written empty as the README writes it and copied
    fresh, where the mock serves it, beside the package `init --voice` writes."""
    _, mocks = _init(tmp_path, "--voice")
    staging = _mock(mocks, "staging")
    staging.create(tmp_path / "store.db")
    shutil.copyfile(tmp_path / "store.db", tmp_path / "staging.db")
    staging.DATABASE["path"] = str(tmp_path / "staging.db")
    monkeypatch.setenv("STAGING_TOKEN", TOKEN)
    monkeypatch.setenv("HOOKS_TOKEN", HOOKS_TOKEN)
    return staging


#: The token the tests start the hooks mock with.
HOOKS_TOKEN = "a-token-for-the-hooks"


class _Hooks:
    """The test hooks mock, its staging API served where it reads the address:
    each hook posted to as a run posts to it."""

    def __init__(self, module) -> None:
        self.client = TestClient(module.app,
                                 headers={"Authorization": f"Bearer {HOOKS_TOKEN}"})

    def set_up(self, conversation: str, seed: int, status: str) -> dict:
        answered = self.client.post("/hooks/set-up", json={
            "conversation_id": conversation, "scenario": "a_scenario",
            "parameters": {"seed": seed, "order_status": status}})
        assert answered.status_code == 200, answered.text
        return answered.json()

    def read_records(self, conversation: str, account: dict) -> dict:
        answered = self.client.post("/hooks/read-records",
                                    json={"conversation_id": conversation, "account": account})
        assert answered.status_code == 200, answered.text
        return answered.json()


@contextlib.contextmanager
def _hooks(tmp_path, staging):
    """The hooks mock, with the staging mock served where it reads the address."""
    with _served(staging) as url:
        hooks = _mock(tmp_path / "order_desk-mocks", "hooks")
        hooks.STAGING["url"] = url
        yield _Hooks(hooks), url


def test_the_staging_api_answers_no_request_without_its_token(
        tmp_path, staging_database, monkeypatch):
    staging = TestClient(staging_database.app)
    monkeypatch.delenv("STAGING_TOKEN")
    assert staging.get("/customers/CUS-1", headers=AUTHORIZED).status_code == 401
    monkeypatch.setenv("STAGING_TOKEN", TOKEN)
    assert staging.get("/customers/CUS-1").status_code == 401
    assert staging.get("/customers/CUS-1",
                       headers={"Authorization": "Bearer another"}).status_code == 401
    assert staging.get("/customers/CUS-1", headers=AUTHORIZED).status_code == 404


def test_the_hooks_answer_no_request_without_their_token(tmp_path, staging_database):
    with _hooks(tmp_path, staging_database) as (hooks, _):
        refused = hooks.client.post("/hooks/set-up", json={},
                                    headers={"Authorization": "Bearer another"})
    assert refused.status_code == 401


def test_each_account_is_a_fresh_customer_whose_orders_the_api_serves_to_them_alone(
        tmp_path, staging_database, monkeypatch):
    staging = TestClient(staging_database.app, headers=AUTHORIZED)
    with _hooks(tmp_path, staging_database) as (hooks, _):
        account = hooks.set_up("a-session", 1, "processing")
        other = hooks.set_up("another", 2, "shipped")
        held = hooks.read_records("a-session", account)
        assert hooks.read_records("another", other)["orders"] == [other["order"]]
    placed = account["order"]
    assert account["customer"] != other["customer"]
    assert set(held["customer"]) == {"name", "email"}
    assert held["orders"] == [placed]
    assert set(placed) == {"order_id", "status", "total", "placed", "note"}
    # The records carry the store's clock beside what the customer owns.
    assert datetime.fromisoformat(held["now"]).tzinfo is not None
    assert placed["status"] == "processing"
    theirs = f"/customers/{account['customer']}/orders/{placed['order_id']}"
    refused = staging.get(f"/customers/{other['customer']}/orders/{placed['order_id']}")
    assert refused.status_code == 404 and "error" in refused.json()
    assert staging.post(f"{theirs}/cancel").json()["status"] == "cancelled"
    assert datetime.fromisoformat(placed["placed"]).tzinfo is not None
    assert staging.get(theirs).json()["status"] == "cancelled"
    with contextlib.closing(sqlite3.connect(tmp_path / "staging.db")) as database:
        assert sorted(database.execute("SELECT session_id FROM customers")) == [
            ("a-session",), ("another",)]
        assert sorted(database.execute("SELECT session_id FROM orders")) == [
            ("a-session",), ("another",)]
    with contextlib.closing(sqlite3.connect(tmp_path / "store.db")) as pristine:
        assert pristine.execute("SELECT COUNT(*) FROM customers").fetchone() == (0,)


def test_each_seed_draws_afresh_and_the_same_seed_draws_the_same_under_any_conversation(
        tmp_path, staging_database):
    def made(hooks, conversation, seed):
        account = hooks.set_up(conversation, seed, "shipped")
        held = hooks.read_records(conversation, account)["customer"]["name"]
        return held, account["order"]["total"]

    with _hooks(tmp_path, staging_database) as (hooks, _):
        drawn = [made(hooks, f"s-{seed}", seed) for seed in range(8)]
    with _hooks(tmp_path, staging_database) as (again, _):
        # A fresh import, as a later run would make it, under a conversation of
        # its own.
        assert made(again, "a-later-conversation", 3) == drawn[3]
    assert len({total for _, total in drawn}) > 1 and len({name for name, _ in drawn}) > 1


def test_the_agent_service_knows_its_customer_and_reports_each_call_in_its_answer(
        tmp_path, staging_database, monkeypatch):
    """The agent service mock `init --voice` writes, posted to the way its voice line posts: the
    agent knows the customer from the header and the session, and each reply has every tool call
    the agent made for it and the agent's instructions."""
    sessions = iter(range(1, 10))

    def a_customer_with(status):
        session = next(sessions)
        account = hooks.set_up(f"session-{session}", session, status)
        return account, account["order"]["order_id"]

    def talk(session, account, text):
        request = urllib.request.Request(
            desk_url + "/v1/chat", method="POST", data=json.dumps({"message": text}).encode(),
            headers={"Content-Type": "application/json", "X-Session-Id": session,
                     "X-Customer-Id": account["customer"]})
        with urllib.request.urlopen(request, timeout=30) as answered:
            answer = json.loads(answered.read())
        assert answer["instructions"] == desk.INSTRUCTIONS
        return answer["reply"], answer["done"], answer["calls"]

    with _hooks(tmp_path, staging_database) as (hooks, staging_url):
        desk = _mock(tmp_path / "order_desk-mocks", "agent_service")
        desk.STAGING["url"] = staging_url
        assert TestClient(desk.app).post("/v1/chat", json={"message": "Hi"},
                                         headers={"X-Session-Id": "s0"}).status_code == 422
        with _served(desk) as desk_url:
            account, order = a_customer_with("processing")
            text, done, calls = talk("s1", account, "I want to cancel an order.")
            assert "order number" in text and (done, calls) == (False, [])
            text, done, calls = talk("s1", account, f"It is {order}.")
            assert "Shall I cancel it?" in text
            assert calls == [{"name": "look_up_order", "arguments": {"order_id": order},
                              "result": {"status": "processing"}}]
            text, done, calls = talk("s1", account, "Yes, please.")
            assert calls == [{"name": "cancel_order", "arguments": {"order_id": order},
                              "result": {"outcome": "cancelled"}}]
            assert "is cancelled" in text and not done
            assert talk("s1", account, "No, thanks.")[1] is True

            account, order = a_customer_with("shipped")
            text, done, calls = talk("s2", account, f"Please cancel {order}.")
            assert "can no longer be cancelled" in text
            assert [one["name"] for one in calls] == ["look_up_order"]
            text, _, calls = talk("s2", account, "Yes, cancel it anyway.")
            assert "return it" in text and calls == []

            stranger, _ = a_customer_with("processing")
            text, _, calls = talk("s3", stranger, f"Please cancel {order}.")
            assert "cannot find" in text and calls[0]["error"] and "result" not in calls[0]


def test_the_readmes_cleanup_deletes_what_the_accounts_hold_and_nothing_else(
        tmp_path, staging_database):
    readme = (tmp_path / "order_desk" / skeleton.README).read_text()
    statement = re.search(r'sqlite3 staging.db "(.*?)"', readme, re.S).group(1)
    with _hooks(tmp_path, staging_database) as (hooks, _):
        hooks.set_up("a-session", 1, "processing")
    with contextlib.closing(sqlite3.connect(tmp_path / "staging.db")) as database, database:
        database.execute("INSERT INTO customers VALUES ('CUS-1', 'Kept', 'kept@example.com', NULL)")
        database.executescript(statement)
        assert list(database.execute("SELECT customer_id FROM customers")) == [("CUS-1",)]
        assert list(database.execute("SELECT order_id FROM orders")) == []


@pytest.mark.parametrize("flags", [(), ("--voice",)])
def test_init_on_a_call_says_where_the_ready_made_rules_for_a_call_are(tmp_path, flags):
    """What `init --voice` prints and the README it writes say ready-made rules exist for what
    every call shares, apply only where the package takes them, and how to read their
    sentences; the scaffold takes none. A chat scaffold says nothing of them."""
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        assert lab_command.main(["init", str(tmp_path / "order_desk"), *flags]) == 0
    package = tmp_path / "order_desk"
    readme = " ".join((package / skeleton.README).read_text(encoding="utf-8").split())
    said = " ".join(printed.getvalue().split())
    pointed = 'evenwhen standards "Spoken conversation"'
    assert (pointed in said) == bool(flags)
    assert (pointed in readme) == bool(flags)
    if flags:
        assert ("ready-made rules for what every call shares, such as who speaks when, "
                "silences, pace and keeping one voice, which apply only where a package takes "
                "them") in said
        assert "Take the ones whose sentence states something you hold the agent to." in readme
    assert "standard(" not in (package / "requirements.py").read_text(encoding="utf-8")
