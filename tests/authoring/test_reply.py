"""``Reply``, what ``reply`` returns, and ``chat_endpoint``, the ``reply``
for an agent behind one JSON chat endpoint: each turn posted as a run posts it
to a local server that answers as it is told."""
from __future__ import annotations

import contextlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from evenwhen.authoring import Reply, chat_endpoint

TRACEPARENT = "00-" + "1" * 32 + "-" + "2" * 16 + "-01"
#: The credential a secret header carries, and the part of it no other text
#: the tests write holds.
TOKEN = "s3cr3t-7f2c9a41e0b6"
CREDENTIAL = f"Bearer {TOKEN}"
SAID = [{"sender": "simulated_user", "text": "Where is my bag?"},
        {"sender": "agent", "text": "Which flight?"},
        {"sender": "simulated_user", "text": "BA 117."}]


def test_a_reply_is_written_by_keyword_and_says_nothing_it_is_not_given():
    assert Reply(text="Hello.") == Reply(text="Hello.", calls=(), done=False, instructions="")
    with pytest.raises(TypeError):
        Reply("Hello.")  # type: ignore[misc]


@contextlib.contextmanager
def _agent(answer, status=200, location=None):
    """A chat endpoint on an ephemeral local port that keeps every request it
    is sent, by any method, and answers each with ``answer``, or with what
    ``answer`` makes of the request's ``Authorization`` header where it is a
    function, sending ``location`` as its ``Location`` header where given,
    for as long as the block runs. With no ``status``, the answer is written
    alone, as no HTTP answer."""
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 — the name http.server calls
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            # Header names are case-insensitive, and urllib sends its own case.
            seen.append({"path": self.path, "method": self.command,
                         "headers": {key.lower(): value for key, value in self.headers.items()},
                         "body": json.loads(body) if body else None})
            given = answer(self.headers["Authorization"]) if callable(answer) else answer
            sent = given if isinstance(given, bytes) else json.dumps(given).encode()
            if status is None:
                self.wfile.write(sent)
                return
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            if location is not None:
                self.send_header("Location", location)
            self.end_headers()
            self.wfile.write(sent)

        do_GET = do_POST  # noqa: N815 — the name http.server calls

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01},
                              daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1/chat", seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def _reply(**overrides):
    return chat_endpoint(**{"url_env_var": "DESK_URL", "session_id_header": "X-Session-Id",
                            "message_field": "message", "text_field": "reply",
                            "sends_history": False, **overrides})


def test_each_turn_posts_the_newest_message_under_the_session_and_the_trace(monkeypatch):
    with _agent({"reply": "It is on the next flight.", "done": True}) as (url, seen):
        monkeypatch.setenv("DESK_URL", url)
        answered = _reply(done_field="done")(SAID, "s-1", None, TRACEPARENT)
    assert answered == Reply(text="It is on the next flight.", done=True)
    [request] = seen
    assert request["path"] == "/v1/chat"
    assert request["body"] == {"message": "BA 117."}
    assert request["headers"]["x-session-id"] == "s-1"
    assert request["headers"]["traceparent"] == TRACEPARENT


def test_the_history_is_sent_as_a_chat_list_where_the_agent_keeps_none(monkeypatch):
    with _agent({"reply": "Found it."}) as (url, seen):
        monkeypatch.setenv("DESK_URL", url)
        answered = _reply(sends_history=True, message_field="messages")(
            SAID, "s-1", None, TRACEPARENT)
    assert answered == Reply(text="Found it.")
    assert seen[0]["body"] == {"messages": [
        {"role": "user", "content": "Where is my bag?"},
        {"role": "assistant", "content": "Which flight?"},
        {"role": "user", "content": "BA 117."}]}


def test_where_the_agent_speaks_first_its_first_request_carries_no_message(monkeypatch):
    with _agent({"reply": "Welcome."}) as (url, seen):
        monkeypatch.setenv("DESK_URL", url)
        _reply()([], "s-1", None, TRACEPARENT)
    assert seen[0]["body"] == {}


def test_each_account_header_carries_the_value_the_account_holds(monkeypatch):
    with _agent({"reply": "Hello, Ines."}) as (url, seen):
        monkeypatch.setenv("DESK_URL", url)
        _reply(account_headers={"X-Customer-Id": "customer"})(
            SAID, "s-1", {"customer": "CUS-7"}, TRACEPARENT)
        with pytest.raises(RuntimeError, match="carries the account's 'customer'"):
            _reply(account_headers={"X-Customer-Id": "customer"})(SAID, "s-1", None,
                                                                   TRACEPARENT)
    assert seen[0]["headers"]["x-customer-id"] == "CUS-7"


def test_the_instructions_are_read_at_their_field_and_none_are_reported_without_one(
        monkeypatch):
    told = {"reply": "Hello.", "system_prompt": "You are the desk. Refunds take five days."}
    with _agent(told) as (url, _seen):
        monkeypatch.setenv("DESK_URL", url)
        assert _reply(instructions_field="system_prompt")(SAID, "s-1", None, TRACEPARENT) == \
            Reply(text="Hello.", instructions="You are the desk. Refunds take five days.")
        assert _reply()(SAID, "s-1", None, TRACEPARENT) == Reply(text="Hello.")
    with _agent({"reply": "Hello."}) as (url, _seen):
        monkeypatch.setenv("DESK_URL", url)
        assert _reply(instructions_field="system_prompt")(SAID, "s-1", None, TRACEPARENT) == \
            Reply(text="Hello.")


@pytest.mark.parametrize("answer, status, why", [
    ({"error": "down"}, 500, "the agent answered 500"),
    (b"not json", 200, "the agent's answer is not JSON"),
    ({"message": "Hello."}, 200, "has no text at 'reply'"),
    ({"reply": "Hello.", "done": "no"}, 200, "has 'no' at 'done'"),
    ({"reply": "Hello.", "system_prompt": ["Be kind."]}, 200,
     "has \\['Be kind.'\\] at 'system_prompt'"),
])
def test_an_answer_the_endpoint_cannot_give_raises_what_went_wrong(
        monkeypatch, answer, status, why):
    """Whatever reply raises fails the agent's turn, charged to the agent."""
    with _agent(answer, status=status) as (url, _seen):
        monkeypatch.setenv("DESK_URL", url)
        with pytest.raises(RuntimeError, match=why):
            _reply(done_field="done", instructions_field="system_prompt")(
                SAID, "s-1", None, TRACEPARENT)


def test_the_address_is_read_from_its_variable_at_every_turn(monkeypatch):
    monkeypatch.delenv("DESK_URL", raising=False)
    with pytest.raises(RuntimeError, match="set DESK_URL to the agent's endpoint"):
        _reply()(SAID, "s-1", None, TRACEPARENT)


def test_an_address_that_is_no_valid_url_fails_as_an_unset_one(monkeypatch):
    """The variable's fault, or a redirect's, as where it is unset: not an
    answer of the agent's."""
    monkeypatch.setenv("DESK_URL", "http://127.0.0.1:no-port/v1/chat")
    with pytest.raises(RuntimeError, match="^DESK_URL, or a redirect from its endpoint, has no "
                                           "valid address: "):
        _reply()(SAID, "s-1", None, TRACEPARENT)


def test_a_redirect_to_no_valid_address_says_the_redirect_may_be_why(monkeypatch):
    with _agent({"error": "moved"}, status=302,
                location="http://127.0.0.1:no-port/v1/chat") as (url, _seen):
        monkeypatch.setenv("DESK_URL", url)
        with pytest.raises(RuntimeError, match="^DESK_URL, or a redirect from its endpoint, has "
                                               "no valid address: "):
            _reply()(SAID, "s-1", None, TRACEPARENT)


def test_a_variable_named_like_a_credential_is_never_said(monkeypatch):
    """A credential written where its variable's name goes, in a variable's
    shape: unset as a variable, and never said."""
    written = "sk_live_51HabcDEFghiJKL0123"
    monkeypatch.delenv(written, raising=False)
    with _agent({"reply": "Hello."}) as (url, seen):
        monkeypatch.setenv("DESK_URL", url)
        with pytest.raises(RuntimeError, match="^set the variable that secret_headers names for "
                                               "the Authorization header$") as failed:
            _reply(secret_headers={"Authorization": written})(SAID, "s-1", None, TRACEPARENT)
    assert written not in str(failed.value) and seen == []


def _secret(**overrides):
    """A chat endpoint whose ``Authorization`` and ``X-Api-Key`` headers are
    secret, their values in ``DESK_AUTHORIZATION`` and ``DESK_KEY``."""
    return _reply(secret_headers={"Authorization": "DESK_AUTHORIZATION",
                                  "X-Api-Key": "DESK_KEY"}, **overrides)


def test_each_secret_header_carries_the_value_its_variable_holds_at_each_turn(monkeypatch):
    with _agent({"reply": "Hello."}) as (url, seen):
        monkeypatch.setenv("DESK_URL", url)
        monkeypatch.setenv("DESK_AUTHORIZATION", CREDENTIAL)
        monkeypatch.setenv("DESK_KEY", "key-1")
        reply = _secret()
        reply(SAID, "s-1", None, TRACEPARENT)
        monkeypatch.setenv("DESK_KEY", "key-2")
        reply(SAID, "s-1", None, TRACEPARENT)
    assert [(one["headers"]["authorization"], one["headers"]["x-api-key"]) for one in seen] == [
        (CREDENTIAL, "key-1"), (CREDENTIAL, "key-2")]


@pytest.mark.parametrize("held", [None, "", "Bearer s3cr3t-of-the-key\r",
                                  "Bearer s3cr3t-of-the-key\nX-Other: 1", "Bearer s3cr3t-ñ"])
def test_a_secret_header_its_variable_gives_no_value_for_fails_naming_its_header(
        monkeypatch, held):
    """Unset, empty, or holding what a header's value cannot: the turn fails
    before anything is sent, as it does with no address, naming the
    header, and holding nothing of the variable's name or either secret
    header's value."""
    with _agent({"reply": "Hello."}) as (url, seen):
        monkeypatch.setenv("DESK_URL", url)
        monkeypatch.setenv("DESK_AUTHORIZATION", CREDENTIAL)
        if held is None:
            monkeypatch.delenv("DESK_KEY", raising=False)
        else:
            monkeypatch.setenv("DESK_KEY", held)
        with pytest.raises(RuntimeError, match="^set the variable that secret_headers names for "
                                               "the X-Api-Key header") as failed:
            _secret()(SAID, "s-1", None, TRACEPARENT)
    assert TOKEN not in str(failed.value) and "s3cr3t" not in str(failed.value)
    assert "DESK_KEY" not in str(failed.value) and seen == []


def _echoed(written):
    """An answer that writes the ``Authorization`` header it was sent as
    ``written`` says."""
    return lambda heard: written(heard).encode()


@pytest.mark.parametrize("answer, status, said", [
    (_echoed(lambda heard: f"refused: {heard} is no key"), 401,
     "the agent answered 401: refused: [redacted] is no key"),
    (_echoed(lambda heard: f"unknown token {heard.split()[-1]}"), 401,
     "the agent answered 401: unknown token [redacted]"),
    (_echoed(lambda heard: f"bad token={heard.split()[-1]}"), 200,
     "the agent's answer is not JSON: 'bad token=[redacted]'"),
    (_echoed(lambda heard: "x" * 290 + heard), 500,
     "the agent answered 500: " + "x" * 290 + "[redacted]"),
    (_echoed(lambda heard: f"<p>{heard}</p>"), 200,
     "the agent's answer is not JSON: '<p>[redacted]</p>'"),
    (_echoed(lambda heard: json.dumps({"reply": "Hi.", "done": heard})), 200,
     "the agent's answer has '[redacted]' at 'done'"),
    (_echoed(lambda heard: json.dumps({"reply": "Hi.", "system_prompt": [heard]})), 200,
     "the agent's answer has ['[redacted]'] at 'system_prompt'"),
    (_echoed(lambda heard: f"NOT-HTTP {heard}\r\n\r\n"), None,
     "the agent's endpoint gave a broken HTTP response: BadStatusLine: NOT-HTTP [redacted]"),
])
def test_a_failure_says_what_the_endpoint_gave_with_each_secret_value_redacted(
        monkeypatch, answer, status, said):
    """An endpoint that echoes a secret header in what fails the turn: the
    failure says it, the value redacted, and an excerpt cut where the value
    stands keeps no part of it."""
    with _agent(answer, status=status) as (url, _seen):
        monkeypatch.setenv("DESK_URL", url)
        monkeypatch.setenv("DESK_AUTHORIZATION", CREDENTIAL)
        monkeypatch.setenv("DESK_KEY", "key-1")
        with pytest.raises(RuntimeError) as failed:
            _secret(done_field="done", instructions_field="system_prompt")(
                SAID, "s-1", None, TRACEPARENT)
    assert said in str(failed.value)
    assert TOKEN not in str(failed.value) and "s3cr3t" not in str(failed.value)


def test_a_run_of_letters_and_digits_echoed_from_a_value_with_no_whitespace_is_redacted(
        monkeypatch):
    """A value with no whitespace, its key past a ``:``, echoed without its
    prefix: the key's run of letters and digits is redacted."""
    key = "5d81e2c04a9f"
    with _agent(_echoed(lambda heard: f"unknown key {heard.partition(':')[2]}"),
                status=401) as (url, _seen):
        monkeypatch.setenv("DESK_URL", url)
        monkeypatch.setenv("DESK_AUTHORIZATION", f"acct:sk-{key}")
        monkeypatch.setenv("DESK_KEY", "key-1")
        with pytest.raises(RuntimeError) as failed:
            _secret()(SAID, "s-1", None, TRACEPARENT)
    assert "the agent answered 401: unknown key sk-[redacted]" in str(failed.value)
    assert key not in str(failed.value)


#: A credential whose part past ``Bearer`` JSON, a ``\/`` escape and a repr
#: each write otherwise, and the start of that part, which each of its forms
#: begins with.
ESCAPED = "Bearer k3y/with\\back\"slash'and-quotes"
ESCAPED_START = "k3y"


@pytest.mark.parametrize("answer, status, said", [
    (_echoed(lambda heard: json.dumps({"error": heard})), 401, '{"error": "[redacted]"}'),
    (_echoed(lambda heard: json.dumps({"error": heard.split()[-1]}).replace("/", "\\/")), 401,
     '{"error": "[redacted]"}'),
    (_echoed(lambda heard: json.dumps({"reply": "Hi.", "done": heard})), 200,
     "has '[redacted]' at 'done'"),
    (_echoed(lambda heard: json.dumps({"reply": "Hi.", "system_prompt": [heard.split()[-1]]})),
     200, "has ['[redacted]'] at 'system_prompt'"),
])
def test_a_secret_value_echoed_as_json_or_a_repr_writes_it_is_redacted(monkeypatch, answer,
                                                                       status, said):
    """The value, or its part past ``Bearer``, echoed in a JSON string, with
    its slashes escaped, or in a list's repr: each form of it is redacted,
    and a text is redacted before its repr is taken."""
    with _agent(answer, status=status) as (url, _seen):
        monkeypatch.setenv("DESK_URL", url)
        monkeypatch.setenv("DESK_AUTHORIZATION", ESCAPED)
        monkeypatch.setenv("DESK_KEY", "key-1")
        with pytest.raises(RuntimeError) as failed:
            _secret(done_field="done", instructions_field="system_prompt")(
                SAID, "s-1", None, TRACEPARENT)
    assert said in str(failed.value) and ESCAPED_START not in str(failed.value)


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("location, said", [
    ("http://[::1", "a redirect to something that isn't an address"),
    ("AbCdEfGh12345678:x", "a redirect to an address of another scheme"),
    ("http://7f2c9a41e0b6.example/", "a redirect to http://[redacted].example"),
])
def test_a_redirect_says_no_more_of_its_address_than_a_known_scheme_and_host(
        monkeypatch, code, location, said):
    """A redirect whose address cannot be read, whose scheme is none an
    endpoint speaks, or whose host holds part of a secret value, which an
    agent could fill with what it was sent: the turn fails as any redirect
    does, saying none of it."""
    with _agent({"error": "moved"}, status=code, location=location) as (url, _seen):
        monkeypatch.setenv("DESK_URL", url)
        monkeypatch.setenv("DESK_AUTHORIZATION", CREDENTIAL)
        monkeypatch.setenv("DESK_KEY", "key-1")
        with pytest.raises(RuntimeError) as failed:
            _secret()(SAID, "s-1", None, TRACEPARENT)
    assert str(failed.value) == (f"the agent answered {code}, {said}, and an endpoint with "
                                 "secret headers follows no redirect")


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_an_endpoint_with_secret_headers_follows_no_redirect(monkeypatch, code):
    """A redirect fails the turn, naming its status and where it points, its
    scheme and host and never its path or query; the address it points at
    is never reached. Without secret headers a redirect is answered as
    urllib answers it."""
    with _agent({"reply": "Found elsewhere."}) as (elsewhere, reached):
        to = elsewhere.replace("/v1/chat", "/other?key=abc")
        with _agent({"error": "moved"}, status=code, location=to) as (url, _seen):
            monkeypatch.setenv("DESK_URL", url)
            monkeypatch.setenv("DESK_AUTHORIZATION", CREDENTIAL)
            monkeypatch.setenv("DESK_KEY", "key-1")
            with pytest.raises(RuntimeError) as failed:
                _secret()(SAID, "s-1", None, TRACEPARENT)
            assert reached == []
            if code in (301, 302, 303):
                assert _reply()(SAID, "s-1", None, TRACEPARENT) == Reply(
                    text="Found elsewhere.")
                assert [one["method"] for one in reached] == ["GET"]
            else:
                with pytest.raises(RuntimeError, match=f"the agent answered {code}: "):
                    _reply()(SAID, "s-1", None, TRACEPARENT)
    host = elsewhere.removesuffix("/v1/chat")
    assert str(failed.value) == (f"the agent answered {code}, a redirect to {host}, and an "
                                 "endpoint with secret headers follows no redirect")


def test_what_the_agent_answers_is_kept_as_it_gave_it(monkeypatch):
    """The agent's answer is evidence: a secret header's value the agent
    says is kept."""
    with _agent(lambda heard: json.dumps({"reply": f"You sent {heard}."}).encode()) as (
            url, _seen):
        monkeypatch.setenv("DESK_URL", url)
        monkeypatch.setenv("DESK_AUTHORIZATION", CREDENTIAL)
        monkeypatch.setenv("DESK_KEY", "key-1")
        assert _secret()(SAID, "s-1", None, TRACEPARENT) == Reply(
            text=f"You sent {CREDENTIAL}.")


@pytest.mark.parametrize("secret_headers, error, why", [
    ("DESK_KEY", TypeError, "secret_headers must be a mapping"),
    ([("Authorization", "DESK_KEY")], TypeError, "secret_headers must be a mapping"),
    ({1: "DESK_KEY"}, TypeError, "a header's name must be a text"),
    ({"X-Api-Key": None}, TypeError, "'X-Api-Key' is given a variable that isn't a text"),
    ({"": "DESK_KEY"}, ValueError, "a header's name must be an HTTP token"),
    ({"Authorization ": "DESK_KEY"}, ValueError, "a header's name must be an HTTP token"),
    ({"X-Api-Key": ""}, ValueError, "'X-Api-Key' is given a variable that isn't a valid "
                                    "environment variable name"),
    ({"Authorization": "Bearer real-token-xyz"}, ValueError,
     "'Authorization' is given a variable that isn't a valid environment variable name"),
    ({"X-Api-Key": "DESK-KEY"}, ValueError,
     "'X-Api-Key' is given a variable that isn't a valid environment variable name"),
    ({"x-session-id": "DESK_KEY"}, ValueError, "'x-session-id' is also the session id's header"),
    ({"TraceParent": "DESK_KEY"}, ValueError, "'TraceParent' is also the traceparent header"),
    ({"x-customer-id": "DESK_KEY"}, ValueError,
     "'x-customer-id' is also the account header X-Customer-Id"),
    ({"content-type": "DESK_KEY"}, ValueError,
     "'content-type' is also a header the endpoint sets itself"),
    ({"X-Api-Key": "DESK_KEY", "x-api-key": "DESK_OTHER_KEY"}, ValueError,
     "'x-api-key' is also the secret header X-Api-Key"),
    *[({name: "DESK_KEY"}, ValueError, f"{name!r} is a header HTTP sets itself or that frames "
                                       "the connection")
      for name in ("Host", "connection", "UPGRADE", "Content-Length", "transfer-encoding",
                   "Sec-WebSocket-Key", "sec-websocket-protocol")],
])
def test_a_secret_header_is_named_by_texts_and_sent_once(secret_headers, error, why):
    """A header is named by an HTTP token and its variable by an environment
    variable's name, and a header is sent once, names compared ignoring
    case: the declaration is refused naming the argument and never saying
    a variable it was given, which may be a credential given in its
    place."""
    with pytest.raises(error, match=re.escape(why)) as refused:
        _reply(account_headers={"X-Customer-Id": "customer"}, secret_headers=secret_headers)
    assert type(refused.value) is error
    assert str(refused.value).startswith("chat_endpoint(secret_headers=...): ")
    given = secret_headers.values() if isinstance(secret_headers, dict) else [secret_headers]
    assert not [one for one in given if isinstance(one, str) and one
                and one in str(refused.value)]


def test_chat_endpoint_takes_its_arguments_by_keyword():
    with pytest.raises(TypeError):
        chat_endpoint("DESK_URL")  # type: ignore[misc]
