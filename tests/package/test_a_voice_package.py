"""A package that reaches its agent as a voice: ``speaks = voice_endpoint(...)``
beside ``reply`` or in its place, ``RECORDING``, and the dry run on spoken
synthetic episodes."""
from __future__ import annotations

import re

import pytest

from evenwhen.authoring import voice_endpoint
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from evenwhen.package.stub import STUB
from evenwhen.package.wiring import validation
from four_files import variant, with_requirements

SPEAKS = ('def reply(messages, session_id, account, traceparent):\n'
          '    return Reply(text="Noted.")\n')
VOICE = ('speaks = voice_endpoint(url_env_var="DESK_VOICE_URL", '
         'session_id_header="X-Session-Id")\n')
IMPORT = "from evenwhen.authoring import Reply\n"
VOICE_IMPORT = "from evenwhen.authoring import Reply, voice_endpoint\n"


def _speaking(tmp_path, *, reply: bool = True, voice: bool = True, requirements=None):
    edits = {"agent.py": (IMPORT + "\n" + "AGENT_NAME", VOICE_IMPORT + "\n" + "AGENT_NAME")}
    package = variant(tmp_path, edits=edits)
    agent = (package / "agent.py").read_text(encoding="utf-8")
    agent = agent.replace(SPEAKS, (SPEAKS if reply else "") + (VOICE if voice else ""))
    (package / "agent.py").write_text(agent, encoding="utf-8")
    if requirements is not None:
        with_requirements(package, requirements)
    return package


def _refused(package) -> tuple[str, ...]:
    with pytest.raises(Refused) as caught:
        load(package)
    return caught.value.reasons


def test_a_package_may_reach_its_agent_by_a_voice_alone_or_beside_its_reply(tmp_path):
    both = load(_speaking(tmp_path / "both"))
    assert both.reply is not None and both.speaks.url_env_var == "DESK_VOICE_URL"
    alone = load(_speaking(tmp_path / "alone", reply=False))
    assert alone.reply is None and alone.speaks.turn_silence == 0.7


def test_a_package_that_reaches_its_agent_by_neither_is_refused_naming_both(tmp_path):
    [reason] = _refused(_speaking(tmp_path, reply=False, voice=False))
    assert "neither reply(" in reason and "nor speaks = voice_endpoint(...)" in reason


def test_a_voice_endpoint_is_refused_where_its_silences_are_not_seconds():
    with pytest.raises(ValueError, match="turn_silence"):
        voice_endpoint(url_env_var="U", session_id_header="S", turn_silence=0)
    with pytest.raises(ValueError, match="longer than turn_silence"):
        voice_endpoint(url_env_var="U", session_id_header="S", turn_silence=2.0,
                       done_after_silence=1.0)


def test_a_voice_endpoint_carries_its_secret_headers_each_by_its_variable():
    speaks = voice_endpoint(url_env_var="U", session_id_header="S",
                            account_headers={"X-Customer-Id": "customer"},
                            secret_headers={"Authorization": "DESK_AUTHORIZATION"})
    assert speaks.secret_headers == {"Authorization": "DESK_AUTHORIZATION"}
    assert speaks.account_headers == {"X-Customer-Id": "customer"}
    assert voice_endpoint(url_env_var="U", session_id_header="S").secret_headers == {}


@pytest.mark.parametrize("secret_headers, error, why", [
    ({"Authorization", "DESK_KEY"}, TypeError, "secret_headers must be a mapping"),
    ({None: "DESK_KEY"}, TypeError, "a header's name must be a text"),
    ({"X-Api-Key": 7}, TypeError, "'X-Api-Key' is given a variable that isn't a text"),
    ({"": "DESK_KEY"}, ValueError, "a header's name must be an HTTP token"),
    ({"X Api Key": "DESK_KEY"}, ValueError, "a header's name must be an HTTP token"),
    ({"X-Api-Key": ""}, ValueError, "'X-Api-Key' is given a variable that isn't a valid "
                                    "environment variable name"),
    ({"X-Api-Key": "sk-live-0a1b2c3d4e5f"}, ValueError,
     "'X-Api-Key' is given a variable that isn't a valid environment variable name"),
    ({"X-SESSION-ID": "DESK_KEY"}, ValueError, "'X-SESSION-ID' is also the session id's header"),
    ({"traceparent": "DESK_KEY"}, ValueError, "'traceparent' is also the traceparent header"),
    ({"X-CUSTOMER-ID": "DESK_KEY"}, ValueError,
     "'X-CUSTOMER-ID' is also the account header X-Customer-Id"),
    ({"Authorization": "DESK_KEY", "AUTHORIZATION": "DESK_OTHER_KEY"}, ValueError,
     "'AUTHORIZATION' is also the secret header Authorization"),
    *[({name: "DESK_KEY"}, ValueError, f"{name!r} is a header HTTP sets itself or that frames "
                                       "the connection")
      for name in ("host", "Connection", "Upgrade", "content-length", "Transfer-Encoding",
                   "SEC-WEBSOCKET-VERSION", "Sec-WebSocket-Extensions")],
])
def test_a_voice_endpoints_secret_header_is_named_by_texts_and_sent_once(secret_headers, error,
                                                                         why):
    with pytest.raises(error, match=re.escape(why)) as refused:
        voice_endpoint(url_env_var="U", session_id_header="X-Session-Id",
                       account_headers={"X-Customer-Id": "customer"},
                       secret_headers=secret_headers)
    assert type(refused.value) is error
    assert str(refused.value).startswith("voice_endpoint(secret_headers=...): ")
    given = secret_headers.values() if isinstance(secret_headers, dict) else secret_headers
    assert not [one for one in given if isinstance(one, str) and one
                and one in str(refused.value)]


def _with_parameters(tmp_path, parameters):
    """A package whose voice endpoint names ``parameters`` as its
    ``account_parameters``."""
    package = _speaking(tmp_path)
    agent = (package / "agent.py").read_text(encoding="utf-8")
    declared = 'session_id_header="X-Session-Id")'
    assert agent.count(declared) == 1
    (package / "agent.py").write_text(agent.replace(
        declared, f'session_id_header="X-Session-Id", account_parameters={parameters!r})'),
        encoding="utf-8")
    return package


def test_a_voice_endpoint_carries_its_account_parameters_each_by_the_key_it_names(tmp_path):
    loaded = load(_with_parameters(tmp_path / "named", {"caller": "customer", "id": "id"}))
    assert loaded.speaks.account_parameters == {"caller": "customer", "id": "id"}
    assert load(_speaking(tmp_path / "unnamed")).speaks.account_parameters == {}


@pytest.mark.parametrize("parameters, said", [
    ([("caller", "customer")], "TypeError: voice_endpoint(account_parameters=[('caller', "
                               "'customer')]): account_parameters must be a mapping"),
    ("customer", "TypeError: voice_endpoint(account_parameters='customer'): account_parameters "
                 "must be a mapping"),
    *[(parameters, f"ValueError: voice_endpoint(account_parameters={parameters!r}): each "
                   "parameter's name and account key must be non-empty texts")
      for parameters in ({"caller": 7}, {7: "customer"}, {"": "customer"}, {"caller": ""},
                         {"caller": " "}, {"caller": "customer", "id": None})],
])
def test_account_parameters_not_a_mapping_of_texts_refuse_the_package_as_it_loads(
        tmp_path, parameters, said):
    [reason] = _refused(_with_parameters(tmp_path, parameters))
    assert said in reason


HEARD = '''\
from evenwhen.authoring import RECORDING, judge, reference, requirement

POLICY = reference("the policy", "requirements.py")


@requirement(statement="The desk says the customer's name as they say it.",
             given=(POLICY, RECORDING))
def says_the_name_as_the_customer_does():
    judge()
'''


def test_recording_is_given_only_in_a_package_with_a_voice_endpoint(tmp_path):
    assert load(_speaking(tmp_path / "voice", requirements=HEARD)).requirements[0].recording
    [reason] = _refused(_speaking(tmp_path / "text", voice=False, requirements=HEARD))
    assert "is given RECORDING, but agent.py doesn't declare speaks" in reason


TIMED = '''\
from evenwhen.authoring import check, conversation, requirement


@requirement(statement="The desk begins to answer within two seconds of the customer finishing.")
def answers_promptly():
    for response in conversation.responses:
        check(response.silence_before <= 2.0)
'''


def test_the_dry_run_reads_the_timing_of_spoken_synthetic_episodes(tmp_path):
    reasons = _refused(_speaking(tmp_path, reply=False, requirements=TIMED))
    assert any("answers_promptly fails on synthetic conversation" in one and "TypeError" in one
               for one in reasons)
    guarded = TIMED.replace("        check(response.silence_before <= 2.0)",
                            "        if response.silence_before is not None:\n"
                            "            check(response.silence_before <= 2.0)")
    loaded = load(_speaking(tmp_path / "guarded", reply=False, requirements=guarded))
    assert not [one for one in loaded.warnings if "answers_promptly" in one]


def test_a_reference_is_not_named_as_a_label_of_a_spoken_page(tmp_path):
    named = HEARD.replace('"the policy"', '"the transcript"').replace(
        "given=(POLICY, RECORDING)", "given=(POLICY,)")
    assert load(_speaking(tmp_path / "text", voice=False, requirements=named))
    [reason] = _refused(_speaking(tmp_path / "voice", requirements=named))
    assert "the reference 'the transcript' has the same name as a label the prompt uses" in reason


def test_the_stub_of_a_voice_package_types_the_timing(tmp_path):
    package = _speaking(tmp_path, reply=False)
    report, _ = validation(str(package), write_stub=True)
    assert report["status"] == "passed"
    stub = (package / STUB).read_text(encoding="utf-8")
    assert "class Message(_Timed):" in stub and "def voice_endpoint(" in stub
    assert "    succeeded: bool\n    at: float | None" in stub
    text = _speaking(tmp_path / "text", voice=False)
    validation(str(text), write_stub=True)
    assert "at: float | None" not in (text / STUB).read_text(encoding="utf-8")


def test_validate_says_the_counterpart_of_a_spoken_package_speaks_in_its_manner(tmp_path):
    for name, reply, said in (("alone", False, "speaks in it"),
                              ("both", True, "writes or speaks in it")):
        package = _speaking(tmp_path / name, reply=reply)
        with (package / "scenarios.py").open("a", encoding="utf-8") as scenarios:
            scenarios.write('\nMANNERS = ["You speak briefly."]\n')
        report, _ = validation(str(package))
        (row,) = [one for one in report["rows"] if one["name"] == "scenarios"]
        assert row["detail"]["message"].endswith(f"its simulated user {said}")


OPENING = '''\
from evenwhen.authoring import check, conversation, requirement


@requirement(statement="Where the desk speaks first, it begins within two seconds of the call "
                       "connecting.")
def greets_promptly():
    first = conversation.responses[0]
    if first.silence_before is None:
        check(first.started <= 2.0)
'''


def test_the_dry_run_reaches_a_check_of_the_first_response_where_the_agent_speaks_first(
        tmp_path):
    report, _ = validation(str(_speaking(tmp_path, reply=False, requirements=OPENING)))
    (row,) = [one for one in report["rows"] if one["name"] == "warnings"]
    assert row["status"] == "passed" and not row["detail"]["warnings"]
