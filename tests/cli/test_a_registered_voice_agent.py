"""A voice agent reached through ``registration.json``: its voice endpoint and the
test hooks declared there, with no Python adapting it. A run plays the call
through them, as it plays a chat agent's conversation: the set-up hook makes the
account from the scenario's parameters before the call, the records are read after
each of the agent's utterances, and the tear-down hook removes the account once the
call ends; and ``validate --connect`` opens the channel and waits for ``ready``.
Every system is a fake on localhost."""
from __future__ import annotations

import contextlib
import io
import json
import socket

import lab_command
import voice_desk
from evenwhen.core.data import read_jsonl
from evenwhen.package.loader import load
from evenwhen.runs import artifacts as run_artifacts
from test_a_spoken_run import RATES, _ran, _run, _seats


@contextlib.contextmanager
def _registered(tmp_path, monkeypatch, **agent):
    """The desk's voice endpoint, its test hooks, the simulated user's live
    sessions and the transcriber, listening for as long as the block runs, and
    the package that reaches the desk and the hooks through its registration."""
    accounts: dict[str, dict] = {}
    hooks = voice_desk.Hooks(accounts)
    monkeypatch.setenv("HOOKS_TOKEN", voice_desk.HOOKS_TOKEN)
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    try:
        with voice_desk.the_desk(accounts, monkeypatch) as (desk, live, transcription):
            monkeypatch.delenv("DESK_VOICE_URL")
            package = voice_desk.registered_package(tmp_path / "package", desk.url, hooks.url,
                                                    **agent)
            yield package, desk, hooks, (live, transcription)
    finally:
        hooks.close()


def test_the_load_takes_the_registered_voice_endpoint_as_the_packages_own(tmp_path):
    package = load(voice_desk.registered_package(
        tmp_path, "wss://desk.example.com/v1/voice", "https://desk.example.com/hooks",
        account_headers={"X-Customer-Id": "customer"}, account_parameters={"customer": "customer"},
        headers={"Authorization": "DESK_VOICE_AUTHORIZATION"}))
    assert package.reply is None and package.speaks is not None
    assert (package.speaks.url, package.speaks.url_env_var) == (
        "wss://desk.example.com/v1/voice", None)
    assert (package.speaks.session_id_header, dict(package.speaks.account_headers),
            dict(package.speaks.account_parameters), dict(package.speaks.secret_headers)) == (
        "X-Session-Id", {"X-Customer-Id": "customer"}, {"customer": "customer"},
        {"Authorization": "DESK_VOICE_AUTHORIZATION"})
    assert (package.speaks.turn_silence, package.speaks.done_after_silence) == (0.3, 3.0)
    assert package.warnings == ()


def test_a_registered_voice_agent_plays_its_call_through_the_hooks(tmp_path, monkeypatch):
    with _registered(tmp_path, monkeypatch, account_parameters={"customer": "customer"}) as (
            package, desk, hooks, seats):
        desk.reads_start = True
        ran = _ran(_run(tmp_path, package, *_seats(*seats)))
    assert ran["code"] == 0, ran["stderr"]
    run = tmp_path / "run"
    [row] = list(read_jsonl(run / run_artifacts.EPISODES))
    assert row["status"] == "completed" and row["stop_reason"] == "done"
    [set_up] = hooks.of("set-up")
    assert set_up["scenario"] == "asks_to_cancel_a_shipped_order"
    assert set_up["parameters"]["order_status"] == "shipped"
    assert set_up["conversation_id"] == row["session_id"] == desk.headers[0]["x-session-id"]
    assert desk.frames[0][0] == json.dumps({"type": "start", "parameters": {"customer": "CUS-1"}})
    assert row["account"] == {"customer": "CUS-1", "order": hooks.of("read-records")[0][
        "account"]["order"]}
    [snapshots] = run.glob(f"{run_artifacts.SNAPSHOTS_DIR}/*.jsonl")
    taken = [one["boundary"] for one in read_jsonl(snapshots)]
    assert taken[0] == "start" and taken[-1] == "end"
    assert len(taken) > 2 and set(taken[1:-1]) == {"after_turn"}
    assert len(hooks.of("read-records")) == len(taken)
    assert [one["account"] for one in hooks.of("tear-down")] == [row["account"]]
    assert hooks.accounts == {}
    assert [call["name"] for turn in row["turns"] for call in turn.get("calls") or ()] == [
        "look_up_order"]
    kept = json.loads((run / run_artifacts.REGISTRATION).read_text(encoding="utf-8"))
    assert kept["schema"] == "evenwhen.registration.v1" and kept["agent"]["kind"] == "voice"


def test_an_account_missing_a_start_parameter_is_the_set_up_hooks_failure(tmp_path, monkeypatch):
    with _registered(tmp_path, monkeypatch, account_parameters={"customer": "member"}) as (
            package, desk, hooks, seats):
        _ran(_run(tmp_path, package, *_seats(*seats)))
    [row] = list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN))
    assert [one["charged_to"] for one in row["attempts"]] == ["the operator's systems"] * 2
    assert all("answered with an account that has no 'member', which agent.account_parameters "
               "sends as the start message's customer" in one["reason"]
               for one in row["attempts"])
    assert desk.headers == []
    # The hook made each account, so each is torn down though the run refused it.
    assert [one["conversation_id"] for one in hooks.of("tear-down")] == [
        one["session_id"] for one in row["attempts"]]


def test_a_set_up_that_made_no_account_leaves_nothing_to_tear_down(tmp_path, monkeypatch):
    with _registered(tmp_path, monkeypatch) as (package, desk, hooks, seats):
        hooks.replaced["set-up"] = (503, {"error": "the database went away"})
        _ran(_run(tmp_path, package, *_seats(*seats)))
    assert len(hooks.of("set-up")) == 2 and hooks.of("tear-down") == []
    assert desk.headers == []


def _validated(package) -> tuple[dict, int]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            code = lab_command.main(["validate", "--package", str(package), "--json", "--connect"])
        except SystemExit as exited:
            code = exited.code
    report = json.loads(out.getvalue())
    [row] = [one for one in report["rows"] if one["name"] == "connect"]
    return row, code


def test_validate_connect_opens_the_registered_channel_and_runs_each_hook_once(
        tmp_path, monkeypatch):
    with _registered(tmp_path, monkeypatch, account_parameters={"customer": "customer"}) as (
            package, desk, hooks, (live, _transcription)):
        desk.reads_start = True
        row, code = _validated(package)
    assert (code, row["status"]) == (0, "passed"), row
    assert [one["step"] for one in row["detail"]["steps"]] == [
        "account", "channel", "snapshot", "teardown"]
    assert "the set_up hook created an account" in row["detail"]["message"]
    assert f"the voice channel at {desk.url} opened" in row["detail"]["message"]
    assert "the tear_down hook removed each account" in row["detail"]["message"]
    assert desk.frames[0][0] == json.dumps({"type": "start", "parameters": {"customer": "CUS-1"}})
    assert [len(hooks.of(one)) for one in ("set-up", "read-records", "tear-down")] == [1, 2, 1]
    assert live.sessions == []


def test_a_registered_channel_follows_no_redirect(tmp_path, monkeypatch):
    with _registered(tmp_path, monkeypatch) as (package, desk, hooks, _seats_):
        desk.redirects_to = "ws://127.0.0.1:9/elsewhere"
        row, code = _validated(package)
    assert code == 1
    assert row["detail"]["error"] == (
        f"channel: failed — the agent's voice channel at {desk.url} did not open: it answered "
        "HTTP 302, a redirect, and a registered address doesn't follow redirects")
    assert len(hooks.of("tear-down")) == 1


def test_a_run_refuses_before_it_starts_where_the_registered_channel_is_not_listening(
        tmp_path, monkeypatch):
    with contextlib.closing(socket.socket()) as bound:
        bound.bind(("127.0.0.1", 0))
        port = bound.getsockname()[1]
    with _registered(tmp_path, monkeypatch) as (_package, desk, hooks, seats):
        package = voice_desk.registered_package(tmp_path / "gone",
                                                f"ws://127.0.0.1:{port}/v1/voice", hooks.url)
        ran = _ran(_run(tmp_path, package, *_seats(*seats)))
    assert ran["code"] == 1
    assert f"the agent at ws://127.0.0.1:{port}/v1/voice could not be reached" in ran["stderr"]
    assert hooks.heard == [] and desk.headers == []
