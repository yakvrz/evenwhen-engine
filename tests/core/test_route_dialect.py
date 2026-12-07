"""What a route speaks is stated apart from its address: a route stated to speak OpenRouter's
dialect at another address is sent, and read, exactly as OpenRouter is; the same address stated
to be a direct endpoint is called as one; and where nothing states a dialect, the address
gives it."""
from __future__ import annotations

import dataclasses
import json
from unittest import mock

import pytest

from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.model_clients import TextModel
from evenwhen.core.provider_transport import _ChatTransport
from evenwhen.core.reasoning_effort import REASONING_EFFORTS
from evenwhen.core.refusal import Refusal, RefusedValue
from evenwhen.core.route_dialects import (
    ANTHROPIC,
    OPENAI_COMPATIBLE,
    OPENROUTER,
    dialect_at,
)
from evenwhen.jobs.direct_clients import DirectClients
from evenwhen.jobs.models import JUDGE, Judges, refuse_reasoning_effort, text_model

OPENROUTER_URL = "https://openrouter.ai/api/v1"
ELSEWHERE = "https://models.internal.example/openrouter/v1"
DIRECT_URL = "https://api.example.com/v1"

SHARED = "the rules every page shares\n\n"
EARLIER = "the rules"
PROMPT = SHARED + "this page's conversation"
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}},
          "required": ["answer"], "additionalProperties": False}
REPLY = json.dumps({
    "model": "upstream-model", "provider": "Upstream",
    "choices": [{"message": {"content": '{"answer": "yes"}'}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 1200, "completion_tokens": 40, "total_tokens": 1240,
              "cost": 0.0031, "is_byok": False,
              "cost_details": {"upstream_inference_cost": 0.0031},
              "prompt_tokens_details": {"cached_tokens": 800, "cache_write_tokens": 100},
              "completion_tokens_details": {"reasoning_tokens": 12}},
}).encode()

#: A model of each family OpenRouter's dialect marks cache breakpoints for, at each effort it
#: reasons at there.
CALLS = [*(("openai/gpt-5.6-luna", effort) for effort in REASONING_EFFORTS),
         *(("google/gemini-3.8-flash", effort) for effort in REASONING_EFFORTS
           if effort != NO_REASONING)]


def _called(monkeypatch, base_url: str, route_dialect: str, model: str, effort: str, key: str):
    """The request the engine's own text client sends for one judging call, as posted, and the
    completion it reads from :data:`REPLY`."""
    monkeypatch.setenv("ROUTE_KEY", key)
    client = DirectClients(lambda: 1).text("judge", TextModel(
        model=model, base_url=base_url, route_dialect=route_dialect, key_env="ROUTE_KEY",
        temperature=0.0, max_tokens=3200, timeout_seconds=30, reasoning_effort=effort))
    with mock.patch.object(_ChatTransport, "post", return_value=(200, REPLY, {})) as post:
        completion = client.complete_with_metadata(
            PROMPT, system="the judge's instructions", schema=SCHEMA, session="a-session",
            cached_prefix=len(SHARED), earlier_breakpoints=(len(EARLIER),))
    url, headers, body, _timeout = post.call_args.args
    return url, headers, json.loads(body), dataclasses.replace(completion, latency_ms=0.0), client


@pytest.mark.parametrize("model, effort", CALLS)
def test_a_route_stated_to_speak_openrouters_dialect_is_called_as_openrouter_is(
        monkeypatch, model, effort):
    there_url, there_headers, there, read_there, _ = _called(
        monkeypatch, OPENROUTER_URL, OPENROUTER, model, effort, "openrouter-key")
    url, headers, sent, read, client = _called(
        monkeypatch, ELSEWHERE, OPENROUTER, model, effort, "other-key")
    assert (there_url, url) == (OPENROUTER_URL + "/chat/completions",
                                ELSEWHERE + "/chat/completions")
    assert there_headers.pop("Authorization") == "Bearer openrouter-key"
    assert headers.pop("Authorization") == "Bearer other-key"
    assert headers == there_headers
    assert json.dumps(sent, sort_keys=True) == json.dumps(there, sort_keys=True)
    assert sent["reasoning"] == ({"enabled": False} if effort == NO_REASONING
                                 else {"effort": effort})
    assert sent["usage"] == {"include": True}
    assert sent["session_id"] == "a-session"
    assert sent["provider"] == {"require_parameters": True}
    content = sent["messages"][1]["content"]
    assert isinstance(content, list) and "".join(one["text"] for one in content) == PROMPT
    assert any("prompt_cache_breakpoint" in one or "cache_control" in one for one in content)
    assert read == read_there
    assert (read.charge_usd, read.cost_usd, read.routing_session) == (0.0031, 0.0031,
                                                                      "a-session")
    assert client.to_run_parameters()["reasoning"] == sent["reasoning"]


def test_the_same_address_stated_to_be_a_direct_endpoint_is_called_as_one(monkeypatch):
    model, effort = "openai/gpt-5.6-luna", "high"
    _, _, direct, read_direct, direct_client = _called(
        monkeypatch, DIRECT_URL, dialect_at(DIRECT_URL), model, effort, "key")
    _, _, sent, read, client = _called(monkeypatch, ELSEWHERE, OPENAI_COMPATIBLE, model, effort,
                                       "key")
    assert sent == direct
    assert not {"reasoning", "usage", "session_id", "provider",
                "prompt_cache_options"} & sent.keys()
    assert sent["messages"][1]["content"] == PROMPT
    assert sent["reasoning_effort"] == effort
    assert read == read_direct
    assert (read.charge_usd, read.cost_usd, read.routing_session) == (None, None, None)
    assert "reasoning" not in client.to_run_parameters()
    assert ({**client.to_run_parameters(), "base_url": None}
            == {**direct_client.to_run_parameters(), "base_url": None})


def test_a_direct_endpoint_takes_an_effort_only_for_openais_reasoning_models(monkeypatch):
    monkeypatch.setenv("K", "key")
    model = TextModel(model="google/gemini-3.8-flash", base_url=ELSEWHERE,
                      route_dialect=OPENAI_COMPATIBLE, key_env="K", temperature=0.0,
                      max_tokens=3200, timeout_seconds=30, reasoning_effort="high")
    with pytest.raises(RefusedValue, match="a direct endpoint only takes an effort"):
        DirectClients().text("judge", model).complete_with_metadata("p", system="s")
    reached = DirectClients().text("judge", dataclasses.replace(model, route_dialect=OPENROUTER))
    assert reached.route == ELSEWHERE


def test_a_job_states_a_dialect_beside_its_address_or_takes_the_addresss():
    stated = Judges(judge_api_base_url=ELSEWHERE, judge_route_dialect=OPENROUTER,
                    judge_reasoning_effort="high")
    refuse_reasoning_effort(stated, "google/gemini-3.8-flash", JUDGE)
    assert text_model(stated, "google/gemini-3.8-flash", JUDGE).route_dialect == OPENROUTER
    unstated = dataclasses.replace(stated, judge_route_dialect=None)
    assert text_model(unstated, "m", JUDGE).route_dialect == OPENAI_COMPATIBLE
    with pytest.raises(Refusal, match="a direct endpoint only takes an effort"):
        refuse_reasoning_effort(unstated, "google/gemini-3.8-flash", JUDGE)
    assert text_model(Judges(), "m", JUDGE).route_dialect == OPENROUTER
    with pytest.raises(RefusedValue, match="route dialect 'open-router' is not one of"):
        text_model(dataclasses.replace(stated, judge_route_dialect="open-router"), "m", JUDGE)


def test_an_address_gives_a_dialect_by_its_host_alone():
    assert dialect_at(OPENROUTER_URL) == OPENROUTER
    assert dialect_at("https://api.anthropic.com/v1") == ANTHROPIC
    assert dialect_at("https://example.com/openrouter.ai") == OPENAI_COMPATIBLE
    assert dialect_at(ELSEWHERE) == OPENAI_COMPATIBLE
