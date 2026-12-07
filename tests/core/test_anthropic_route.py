"""A model called through Anthropic's own API: the Messages API's form of
the call, its effort and cache breakpoint, and its response read into the
same envelope and ledger every other route's is."""
from __future__ import annotations

import json
import os
from unittest import mock

import pytest

from evenwhen.core.call_log import CallRequest, call_record
from evenwhen.core.contracts import STATUS_ACCEPTED
from evenwhen.core.model_provider import (
    ANTHROPIC_VERSION,
    AnthropicProvider,
    OpenAICompatibleProvider,
    provider_for,
    reasoning_effort_refusal,
)
from evenwhen.core.model_rates import highest_rate, logged_tokens, rate_for_model, table_usd
from evenwhen.core.provider_errors import ProviderRefusedError, TruncatedReplyError
from evenwhen.core.provider_transport import _ChatTransport
from evenwhen.core.reasoning_effort import REASONING_ALLOWANCE_TOKENS
from evenwhen.core.route_dialects import dialect_at
from evenwhen.runs.call_health import analyze_component

ANTHROPIC = "https://api.anthropic.com/v1"
OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
SCHEMA = {"type": "object", "properties": {"review": {"type": "string"}},
          "required": ["review"], "additionalProperties": False}
USAGE = {"input_tokens": 120, "cache_read_input_tokens": 3000,
         "cache_creation_input_tokens": 0, "output_tokens": 900,
         "output_tokens_details": {"thinking_tokens": 700}}


def _response(*, text: str = '{"review": "held"}', stop_reason: str = "end_turn",
              usage: dict | None = USAGE) -> bytes:
    body: dict = {"id": "msg_1", "type": "message", "role": "assistant", "model": OPUS,
                  "content": [{"type": "thinking", "thinking": "", "signature": "s"},
                              *([{"type": "text", "text": text}] if text else [])],
                  "stop_reason": stop_reason}
    if usage is not None:
        body["usage"] = usage
    return json.dumps(body).encode("utf-8")


def _called(effort: str, *, schema=SCHEMA, cached_prefix: int = 0, prompt: str = "prompt",
            answer: bytes | None = None, model: str = OPUS, **earlier):
    """What one call sent, as ``(url, headers, payload)``, and the
    completion it returned."""
    provider = provider_for(keys=os.environ.get, model=model, api_key_env="K", base_url=ANTHROPIC, route_dialect=dialect_at(ANTHROPIC), max_tokens=3200,
                            temperature=0.2, reasoning_effort=effort)
    with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post", return_value=(200, answer or _response(), {})) as post:
        completion = provider.complete_with_metadata(prompt, system="the system", schema=schema,
                                                     cached_prefix=cached_prefix, **earlier)
    url, headers, body, _timeout = post.call_args.args
    return (url, headers, json.loads(body)), completion


def test_the_base_url_picks_the_route():
    assert isinstance(provider_for(keys=os.environ.get, model=OPUS, api_key_env="K", base_url=ANTHROPIC, route_dialect=dialect_at(ANTHROPIC)),
                      AnthropicProvider)
    for elsewhere in ("https://openrouter.ai/api/v1", "https://api.openai.com/v1"):
        assert isinstance(provider_for(keys=os.environ.get, model=OPUS, api_key_env="K", base_url=elsewhere, route_dialect=dialect_at(elsewhere)),
                          OpenAICompatibleProvider)


@pytest.mark.parametrize("model", (OPUS, SONNET))
@pytest.mark.parametrize("effort", ("low", "medium", "high"))
def test_an_effort_is_sent_as_the_calls_effort_with_thinking_left_to_the_model(effort, model):
    (url, headers, payload), _ = _called(effort, model=model)
    assert url == f"{ANTHROPIC}/messages"
    assert headers["x-api-key"] == "secret"
    assert headers["anthropic-version"] == ANTHROPIC_VERSION
    assert "Authorization" not in headers
    assert payload["thinking"] == {"type": "adaptive"}
    assert payload["output_config"] == {
        "effort": effort, "format": {"type": "json_schema", "schema": SCHEMA}}
    assert payload["max_tokens"] == 3200 + REASONING_ALLOWANCE_TOKENS[effort]
    assert payload["system"] == "the system"
    assert "temperature" not in payload and "response_format" not in payload
    assert reasoning_effort_refusal(model, ANTHROPIC, dialect_at(ANTHROPIC), effort) is None


def test_no_reasoning_turns_thinking_off_as_the_model_takes_it():
    (_, _, payload), _ = _called("none", schema=None)
    assert payload["thinking"] == {"type": "disabled"}
    assert "output_config" not in payload
    (_, _, sonnet), _ = _called("none", schema=None, model=SONNET)
    assert sonnet["thinking"] == {"type": "between_tools"}
    assert "output_config" not in sonnet


@pytest.mark.parametrize("effort", ("none", "low", "medium", "high"))
def test_no_temperature_is_sent_at_any_effort(effort):
    for model in (OPUS, SONNET):
        (_, _, payload), _ = _called(effort, model=model)
        assert "temperature" not in payload, (model, effort)
        provider = provider_for(keys=os.environ.get, model=model, api_key_env="K", base_url=ANTHROPIC, route_dialect=dialect_at(ANTHROPIC),
                                temperature=0.2, reasoning_effort=effort)
        assert provider.to_run_parameters()["temperature"] is None


def test_the_shared_beginning_is_marked_as_a_cache_breakpoint():
    (_, _, payload), _ = _called("high", prompt="shared head, then the prompt", cached_prefix=11)
    assert payload["messages"] == [{"role": "user", "content": [
        {"type": "text", "text": "shared head", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": ", then the prompt"}]}]
    (_, _, unmarked), _ = _called("high", prompt="one prompt")
    assert unmarked["messages"] == [{"role": "user", "content": "one prompt"}]


def test_an_earlier_breakpoint_is_marked_before_the_shared_beginning():
    (_, _, payload), _ = _called("high", prompt="shared head, then the prompt", cached_prefix=11,
                                 earlier_breakpoints=(6,))
    marked = {"cache_control": {"type": "ephemeral"}}
    assert payload["messages"] == [{"role": "user", "content": [
        {"type": "text", "text": "shared", **marked}, {"type": "text", "text": " head", **marked},
        {"type": "text", "text": ", then the prompt"}]}]


def test_the_response_is_read_into_the_envelope_and_billed_at_the_table():
    """The API counts the prompt in three parts and the thinking among the
    output: the envelope holds the whole prompt and the cache's share of
    it, and the rate table bills each part at its rate."""
    usage = {**USAGE, "cache_creation_input_tokens": 500}
    _, completion = _called("high", answer=_response(usage=usage))
    assert completion.output == '{"review": "held"}'
    assert (completion.input_tokens, completion.cache_hit_tokens, completion.cache_write_tokens,
            completion.cache_miss_tokens) == (3620, 3000, 500, 620)
    assert (completion.output_tokens, completion.reasoning_tokens,
            completion.total_tokens) == (900, 700, 4520)
    assert (completion.finish_reason, completion.served_model) == ("end_turn", OPUS)
    row = call_record(stage="judge", unit_id="judge_0001", attempt=1, max_attempts=1,
                      status=STATUS_ACCEPTED, request=CallRequest("prompt"),
                      completion=completion).to_dict()
    assert logged_tokens(row) == (120, 3000, 500, 900)
    _, rates = rate_for_model(OPUS)
    assert table_usd(row, rates) == pytest.approx(
        (120 * 4.00 + 3000 * 0.20 + 500 * 5.00 + 900 * 20.00) / 1e6)


def test_sonnet_is_priced_at_anthropics_list_price():
    assert rate_for_model(SONNET) == ("builtin", (2.00, 0.20, 10.00, 2.50))
    assert highest_rate(SONNET, (2.00, 0.20, 10.00, 2.50)) == (2.00, 2.00, 10.00, 2.50)


def test_a_call_cut_short_before_any_text_is_truncated_and_carries_its_usage():
    with pytest.raises(TruncatedReplyError) as cut:
        _called("high", answer=_response(text="", stop_reason="max_tokens"))
    assert cut.value.completion.output_tokens == 900


def test_call_health_counts_either_routes_cap_as_a_truncation():
    rows = [{"stage": "judge", "unit_id": f"judge_{n:04d}", "status": "accepted",
             "finish_reason": reason}
            for n, reason in enumerate(("end_turn", "max_tokens", "stop", "length"))]
    health = analyze_component("judge", rows)
    truncation = next(one for one in health.metrics if one.name == "truncation_rate")
    assert truncation.value == 0.5


def test_a_call_sent_with_audio_is_refused_naming_why_and_nothing_is_sent():
    provider = provider_for(keys=os.environ.get, model=OPUS, api_key_env="K", base_url=ANTHROPIC, route_dialect=dialect_at(ANTHROPIC))
    with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post") as post, pytest.raises(ProviderRefusedError) as refused:
        provider.complete_with_metadata("prompt", system="the system", schema=SCHEMA,
                                        audio=b"RIFF")
    said = refused.value.cli_text
    assert "doesn't take audio" in said and "--audio-judge-model" in said
    post.assert_not_called()
