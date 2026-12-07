"""Providers of model calls: OpenAI-compatible chat completions, and
Anthropic's Messages API; the one a route is called through by the dialect it
speaks, and the efforts a model is known not to reason at on a route."""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from evenwhen.core.cache_breakpoints import breakpoint_mark, marked
from evenwhen.core.chat_dialects import (
    STANDARD,
    chat_dialect,
    shape_payload,
    strip_router_vendor_prefix,
)
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.json_contracts import strict_json_loads
from evenwhen.core.provider_errors import (
    ProviderRefusedError,
    ProviderStatusError,
    TruncatedReplyError,
    UnreadableResponseError,
    counted,
    network_attempts_of,
)
from evenwhen.core.provider_routing import (
    OPENROUTER_USAGE,
    openrouter_billing,
    openrouter_reasoning,
)
from evenwhen.core.provider_transport import default_network_attempts, post_with_deadline
from evenwhen.core.reasoning_effort import REASONING_ALLOWANCE_TOKENS, REASONING_EFFORTS
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.route_dialects import ANTHROPIC, OPENROUTER, refuse_unknown_dialect

#: The name a call's reply schema is sent under, in its ``response_format``.
REPLY_SCHEMA_NAME = "reply"

#: The version of Anthropic's Messages API a call is written to.
ANTHROPIC_VERSION = "2023-06-01"

#: The finish reasons by which a provider says a call stopped at its token
#: cap: ``length`` in OpenAI's chat completions, ``max_tokens`` in
#: Anthropic's Messages API.
CUT_SHORT = frozenset({"length", "max_tokens"})


def provider_run_parameters(provider: object) -> dict[str, object]:
    to_run_parameters = getattr(provider, "to_run_parameters", None)
    if callable(to_run_parameters):
        return dict(to_run_parameters())
    return {
        "provider": getattr(provider, "name", None),
        "model": getattr(provider, "model", None),
    }


#: Models no provider may call with, whatever a flag or profile says. A spend
#: ceiling expressed where it cannot be bypassed, not a preference. Empty is the
#: normal state of a table with nothing forbidden in it: the mechanism is
#: exercised by `tests/core/test_llm_provider.py`, which forbids a model locally
#: and asserts the refusal, so adding a row is data and never code.
#:
#: It is not in the rate table, deliberately. `core.model_rates` must keep
#: pricing a forbidden model or every recorded run that used one becomes
#: unreadable — forbidding a model going forward and pricing what was already
#: spent are different questions, and conflating them would erase the
#: evidence the forbidding rests on.
FORBIDDEN_MODELS: dict[str, str] = {}


def no_keys(_key_env: str) -> str | None:
    """The keys of a provider given none: it holds no key, and its calls fail for want of
    one."""
    return None


#: OpenAI's model families that do not reason, as their names begin.
_OPENAI_WITHOUT_REASONING = ("gpt-3.5", "gpt-4", "chatgpt-")

#: Anthropic's models whose thinking off is ``between_tools``, as their names
#: begin: they refuse ``disabled``, and no other model takes ``between_tools``.
_ANTHROPIC_THINKING_BETWEEN_TOOLS = ("claude-sonnet-5-5",)

#: The models OpenRouter refuses reasoning off, as their names begin.
_OPENROUTER_REASONING_REQUIRED = ("google/gemini-3.8-flash",)


def reasoning_effort_refusal(model: str, base_url: str, route_dialect: str,
                             effort: str) -> str | None:
    """Why ``model`` at ``base_url``, a route that speaks ``route_dialect``
    (:mod:`~evenwhen.core.route_dialects`), is known not to reason at
    ``effort``, or None where nothing says so.

    Three things are known. A direct endpoint other than Anthropic's is sent
    an effort as OpenAI's ``reasoning_effort``, and only for OpenAI's
    reasoning models: any other model there would be sent none. OpenAI's
    families that do not reason reason on no route. And OpenRouter refuses
    some models reasoning off. OpenRouter carries an
    effort to every other model, and Anthropic's API takes one for every
    model it serves; whether the model then reasons is read off the
    reasoning tokens its calls report, after the pass."""
    if effort not in REASONING_EFFORTS:
        return (f"reasoning effort {effort!r} is not one of "
                f"{', '.join(REASONING_EFFORTS)}")
    routed = route_dialect == OPENROUTER
    if (effort == NO_REASONING and routed
            and model.lower().startswith(_OPENROUTER_REASONING_REQUIRED)):
        return (f"{model!r} can't run with reasoning off: OpenRouter refuses that. Use reasoning "
                "at low or above")
    if (effort == NO_REASONING or chat_dialect(model) != STANDARD
            or route_dialect == ANTHROPIC):
        return None
    bare = strip_router_vendor_prefix(model).lower()
    if routed and model.lower().startswith("openai/") and bare.startswith(
            _OPENAI_WITHOUT_REASONING):
        return (f"{model!r} can't reason at {effort!r}: it's one of OpenAI's non-reasoning models")
    if not routed:
        return (f"{model!r} at {base_url} can't reason at {effort!r}: a direct endpoint only takes "
                "an effort for OpenAI's reasoning models")
    return None


@dataclass(frozen=True)
class ModelProvider:
    """A model called over HTTP: what a provider of every route is
    configured with, and how it posts a call. The routes are
    :class:`OpenAICompatibleProvider` and :class:`AnthropicProvider`;
    :func:`provider_for` picks one by the dialect the route speaks."""

    # base_url and api_key_env carry no default, deliberately. Defaulting them to
    # OpenAI's URL and OPENAI_API_KEY makes a bare `OpenAICompatibleProvider(model=...)`
    # silently mean "OpenAI" in a repo whose configured provider is something else —
    # a rebuilt provider then hashes differently from the run it is reproducing, and a
    # stale key env produces a 401 mid-diagnosis. No caller wants those values:
    # every construction site passes both explicitly. Required fields make the endpoint
    # and the key env a stated choice, and a forgotten one a TypeError at construction.
    model: str
    api_key_env: str
    base_url: str
    #: What the route at ``base_url`` speaks, one of
    #: :data:`~evenwhen.core.route_dialects.ROUTE_DIALECTS`.
    route_dialect: str
    temperature: float = 0.7
    # Fallback for direct construction only; the CLI sets a budget per stage
    # (the counterpart 700, the judge 3200) and never relies on this
    # default. Kept modest so programmatic use isn't wildly oversized.
    max_tokens: int = 2000
    timeout_seconds: float = 120
    #: How hard the model reasons before it answers. The completion cap is
    #: ``max_tokens``, the reply's budget, plus this effort's
    #: ``REASONING_ALLOWANCE_TOKENS``.
    reasoning_effort: str = NO_REASONING
    #: Whether a call that sends no reply schema asks for a JSON object: the
    #: weaker request, for a caller whose reply has no fixed shape. A call
    #: that sends one asks for that schema, strictly.
    json_mode: bool = False
    #: The key a call is sent with, by the name ``api_key_env`` gives it; None where there is
    #: none.
    keys: Callable[[str], str | None] = field(default=no_keys, compare=False, repr=False)
    #: How many times a call is sent before a transient failure fails it, asked as each call
    #: is sent.
    network_attempts: Callable[[], int] = field(default=default_network_attempts,
                                                compare=False, repr=False)

    def __post_init__(self) -> None:
        # An empty string is the same trap as an absent argument, one step later: it
        # reaches the config hash (which never calls _validate_config) and stamps a
        # cache identity nobody can reproduce. Refuse at construction instead.
        for field_name in ("model", "api_key_env", "base_url"):
            if not getattr(self, field_name):
                raise RefusedValue(f"{field_name} must be non-empty")
        refuse_unknown_dialect(self.route_dialect)
        if (self.route_dialect == ANTHROPIC) != isinstance(self, AnthropicProvider):
            raise RefusedValue(f"a route that speaks {self.route_dialect!r} isn't called through "
                               f"{type(self).__name__}: use provider_for")
        if self.reasoning_effort not in REASONING_EFFORTS:
            raise RefusedValue(reasoning_effort_refusal(
                self.model, self.base_url, self.route_dialect, self.reasoning_effort))

    @property
    def route(self) -> str:
        """Where its calls are sent: its base URL."""
        return self.base_url

    @property
    def completion_token_cap(self) -> int:
        """The completion tokens a call may use: the reply budget and the
        reasoning allowance of this effort."""
        return self.max_tokens + REASONING_ALLOWANCE_TOKENS[self.reasoning_effort]

    @property
    def sends_temperature(self) -> bool:
        """Whether a call carries ``temperature``. A model asked to reason is
        sent none: OpenAI's reasoning models refuse one at any effort but
        ``none``, and a reasoning model elsewhere may too."""
        return self.reasoning_effort == NO_REASONING

    def _validate_config(self) -> str:
        api_key = self.keys(self.api_key_env)
        if not api_key:
            raise RuntimeError(f"missing API key environment variable {self.api_key_env}")
        if self.max_tokens < 1:
            raise RefusedValue("max_tokens must be positive")
        if self.timeout_seconds <= 0:
            raise RefusedValue("timeout_seconds must be positive")
        if self.temperature < 0:
            raise RefusedValue("temperature must be non-negative")
        refusal = reasoning_effort_refusal(self.model, self.base_url, self.route_dialect,
                                           self.reasoning_effort)
        if refusal:
            raise RefusedValue(refusal)
        return api_key

    def _refuse_forbidden_model(self) -> None:
        """The spend ceiling, enforced at the one boundary that costs money.

        At the call, not at construction. A provider object for a forbidden
        model still has to be buildable: `to_run_parameters` round-trips a
        recorded run's own configuration, and a run recorded before a model
        was forbidden must stay readable and re-priceable. Refusing the
        constructor would erase the evidence the decision rests on — the same
        reason `FORBIDDEN_MODELS` is deliberately absent from the rate table.
        """
        if self.model in FORBIDDEN_MODELS:
            raise RefusedValue(
                f"model {self.model!r} isn't allowed: its published price is "
                f"{FORBIDDEN_MODELS[self.model]}. If a call needs a more expensive model to work, "
                "the problem is the call's design. Fix the prompt, the parser or the output "
                "format instead")

    def _post(self, url: str, headers: Mapping[str, str],
              payload: Mapping[str, object]) -> tuple[Any, int, int, float]:
        """Post ``payload`` to ``url`` as JSON, retrying what is transient: the
        response read as JSON, the network attempts the call made, how many of
        them timed out, and how long it took, in milliseconds."""
        self._refuse_forbidden_model()
        start = time.perf_counter()
        network_result = post_with_deadline(
            url=url,
            headers={**headers, "Content-Type": "application/json",
                     "User-Agent": "evenwhen/0.1"},
            body=json.dumps(payload).encode("utf-8"),
            timeout_seconds=self.timeout_seconds,
            max_attempts=self.network_attempts(),
        )
        latency_ms = (time.perf_counter() - start) * 1000.0
        try:
            data = strict_json_loads(network_result.body, replace_lone_surrogates=True)
        except ValueError as exc:
            raise counted(UnreadableResponseError(f"LLM provider response is not JSON: {exc}",
                                                   None),
                           network_result.attempts, network_result.timeout_attempts) from exc
        return data, network_result.attempts, network_result.timeout_attempts, latency_ms


@dataclass(frozen=True)
class OpenAICompatibleProvider(ModelProvider):
    """A model called as OpenAI's chat completions are: OpenAI's API,
    OpenRouter, or any endpoint that speaks the same form. A route that
    speaks OpenRouter's dialect is sent OpenRouter's fields, and its usage
    read for the charge, whatever its address."""

    @property
    def name(self) -> str:
        return "openai-compatible-chat-completions"

    def to_run_parameters(self) -> dict[str, object]:
        params = {
            "provider": self.name,
            "model": self.model,
            "base_url": self.base_url,
            "api_key_env": self.api_key_env,
            "temperature": self.temperature if self.sends_temperature else None,
            "max_tokens": self.max_tokens,
            "timeout_seconds": self.timeout_seconds,
            "dialect": chat_dialect(self.model),
            "json_mode": self.json_mode,
            "reasoning_effort": self.reasoning_effort,
            "completion_token_cap": self.completion_token_cap,
        }
        if self.through_openrouter:
            params["reasoning"] = openrouter_reasoning(self.reasoning_effort)
        return params

    def _post_chat(
        self, *, api_key: str, payload: dict[str, object], session: str | None = None
    ) -> tuple[Any, int, int, float]:
        """Post a chat completion."""
        if self.through_openrouter:
            payload["reasoning"] = openrouter_reasoning(self.reasoning_effort)
            payload["usage"] = dict(OPENROUTER_USAGE)
            if session is not None:
                payload["session_id"] = session
        url = self.base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}
        return self._post(url, headers, payload)

    @property
    def through_openrouter(self) -> bool:
        """Whether the route speaks OpenRouter's dialect."""
        return self.route_dialect == OPENROUTER

    @property
    def sends_session(self) -> bool:
        """Whether a call's routing session is sent: only a router routes by
        one."""
        return self.through_openrouter

    def complete_with_metadata(self, prompt: str, *, system: str,
                               schema: Mapping[str, Any] | None = None,
                               session: str | None = None,
                               cached_prefix: int = 0,
                               earlier_breakpoints: Sequence[int] = (),
                               audio: bytes | None = None) -> ProviderCompletion:
        """One call: ``system`` as its system message, then ``prompt`` as the
        user's, and, where ``audio`` is given, the bytes of a WAV file beside
        it, as an ``input_audio`` part of the same message, for a model that
        hears. ``schema`` is the JSON Schema its reply must satisfy, sent as
        a strict ``json_schema`` response format; through OpenRouter the call
        then goes only to a route that honours every parameter it sends, the
        schema among them (``provider.require_parameters``), and a model with
        no such route is refused (:class:`ProviderRefusedError`), by name. Without a schema,
        a provider in ``json_mode`` asks for a JSON object.

        ``session`` is the routing session the call belongs to
        (:func:`~evenwhen.core.provider_routing.routing_session`), sent where the route
        speaks OpenRouter's dialect and recorded on the completion where it was sent.
        ``cached_prefix`` is how many of the prompt's first characters other prompts begin with:
        where the model caches only at a breakpoint
        (:func:`breakpoint_mark`), the prompt is sent as two texts, the
        first of them that part, marked as a breakpoint, so the system
        message before it is cached with it; every other model caches a
        shared beginning of its own accord, and is sent the prompt as one
        text. ``earlier_breakpoints`` are the lengths of shorter beginnings
        that other prompts share, such as prompts that differ after them: an
        OpenAI model marks a breakpoint at each of them too, in order, since
        it bills each token of a request's writes once and a later call reads
        the longest marked beginning it shares. A Gemini model is marked at
        ``cached_prefix`` alone, since OpenRouter caches only at a Gemini
        call's last breakpoint."""
        api_key = self._validate_config()
        content, mark = self._user_content(prompt, cached_prefix, earlier_breakpoints, audio)
        payload: dict[str, object] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
        }
        if mark is not None and "prompt_cache_breakpoint" in mark:
            payload["prompt_cache_options"] = {"mode": "explicit"}
        if self.sends_temperature:
            payload["temperature"] = self.temperature
        shape_payload(payload, self.model, self.completion_token_cap, self.reasoning_effort)
        routed = self.through_openrouter
        if schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": REPLY_SCHEMA_NAME, "strict": True,
                                "schema": dict(schema)},
            }
            if routed:
                payload["provider"] = {"require_parameters": True}
        elif self.json_mode:
            payload["response_format"] = {"type": "json_object"}
        sent = session if self.sends_session else None
        try:
            data, attempts, timeout_attempts, latency_ms = self._post_chat(
                api_key=api_key, payload=payload, session=sent
            )
        except ProviderStatusError as refused:
            if schema is None or not routed or refused.status != _NO_ROUTE_STATUS:
                raise
            raise counted(ProviderRefusedError(
                f"OpenRouter has no route for {self.model} that supports every parameter of the "
                "call, including its reply schema, so this model can't be used here. Pick a model "
                f"with a route that takes structured output. The provider said: {refused}"),
                *_attempts_of(refused)) from refused
        return self._parse_chat_response(
            data, attempts=attempts, timeout_attempts=timeout_attempts, latency_ms=latency_ms,
            session=sent,
        )

    def _user_content(self, prompt: str, cached_prefix: int, earlier_breakpoints: Sequence[int],
                      audio: bytes | None) -> tuple[object, dict[str, object] | None]:
        """The content of the message that carries the prompt, marked at its breakpoints where
        the model caches only at one, with the audio part where ``audio`` is given; and the
        breakpoint mark, None where the model takes none."""
        content: object = prompt
        mark = breakpoint_mark(self.model, self.route_dialect)
        if mark is not None:
            ends = ([*earlier_breakpoints, cached_prefix] if "prompt_cache_breakpoint" in mark
                    else [cached_prefix])
            content = marked(prompt, ends, mark)
        if audio is not None:
            content = [*(content if isinstance(content, list)
                         else [{"type": "text", "text": prompt}]),
                       {"type": "input_audio", "input_audio": {
                           "data": base64.b64encode(audio).decode("ascii"), "format": "wav"}}]
        return content, mark

    def _parse_chat_response(
        self, data: object, *, attempts: int, timeout_attempts: int, latency_ms: float,
        session: str | None = None,
    ) -> ProviderCompletion:
        """Decode the content and billing metadata from a chat-completions response.
        A completion requires content, because its caller parses it. A
        response with none to read raises :class:`UnreadableResponseError`,
        :class:`TruncatedReplyError` where the call reached its token cap,
        carrying whatever usage the response reported."""
        if not isinstance(data, dict):
            raise counted(UnreadableResponseError(
                f"LLM provider response is not a JSON object: {data!r}", None),
                attempts, timeout_attempts)
        choices = data.get("choices")
        choice = (choices[0] if isinstance(choices, list) and choices
                  and isinstance(choices[0], dict) else {})
        message = choice.get("message")
        finish_reason = choice.get("finish_reason")
        content = message.get("content") if isinstance(message, dict) else None
        text = content if isinstance(content, str) else ""
        usage = data.get("usage")

        def billed(why: str, error: type[UnreadableResponseError] = UnreadableResponseError
                   ) -> UnreadableResponseError:
            return error(why, self._completion(
                data, text, usage if isinstance(usage, dict) else None, finish_reason,
                attempts=attempts, timeout_attempts=timeout_attempts, latency_ms=latency_ms,
                session=session, lenient=True))

        if not isinstance(message, dict):
            raise billed(f"LLM provider response missing choices[0].message: {data}")
        if not text.strip():
            why = ("LLM provider returned empty content"
                   + (f" (finish_reason={finish_reason!r})" if finish_reason is not None else "")
                   + (f" usage={usage!r}" if usage is not None else ""))
            if finish_reason in CUT_SHORT and isinstance(usage, dict):
                raise billed(f"{why}: the call reached its token limit of "
                             f"{self.completion_token_cap} before it wrote a reply",
                             TruncatedReplyError)
            raise billed(why)
        if usage is not None and not isinstance(usage, dict):
            raise billed(f"LLM provider response usage must be an object when present: {data}")
        try:
            return self._completion(data, text, usage, finish_reason, attempts=attempts,
                                    timeout_attempts=timeout_attempts, latency_ms=latency_ms,
                                    session=session)
        except ValueError as malformed:
            raise billed(str(malformed)) from None

    def _completion(self, data: dict, content: str, usage: Any, finish_reason: Any, *,
                    attempts: int, timeout_attempts: int,
                    latency_ms: float, session: str | None = None,
                    lenient: bool = False) -> ProviderCompletion:
        """A completion's content and billing metadata off its response. A
        usage count that is not a non-negative integer is refused, or, where
        ``lenient``, read as none."""
        count = partial(_optional_int, lenient=lenient)
        cache_hit = None
        cache_miss = None
        cache_write = None
        if isinstance(usage, dict):
            # OpenAI-shaped usage reports the cache via prompt_tokens_details.cached_tokens,
            # not a hit/miss split — without this the discount is invisible and every input
            # token is priced at the cache-miss rate. Derive the split.
            details = usage.get("prompt_tokens_details")
            cached = count(details, "cached_tokens") if isinstance(details, dict) else None
            if isinstance(details, dict):
                cache_write = count(details, "cache_write_tokens")
            if cached is not None:
                cache_hit = cached
                prompt_tokens = count(usage, "prompt_tokens")
                cache_miss = max(0, prompt_tokens - cached) if prompt_tokens is not None else None
        completion_details = usage.get("completion_tokens_details") if usage else None
        return ProviderCompletion(
            output=content,
            input_tokens=count(usage, "prompt_tokens"),
            output_tokens=count(usage, "completion_tokens"),
            total_tokens=count(usage, "total_tokens"),
            cache_hit_tokens=cache_hit,
            cache_miss_tokens=cache_miss,
            cache_write_tokens=cache_write,
            served_by=data.get("provider") if isinstance(data.get("provider"), str) else None,
            reasoning_tokens=(count(completion_details, "reasoning_tokens")
                              if isinstance(completion_details, dict) else None),
            finish_reason=finish_reason if isinstance(finish_reason, str) else None,
            served_model=data.get("model") if isinstance(data.get("model"), str) else None,
            network_attempts=attempts,
            network_timeout_attempts=timeout_attempts,
            latency_ms=latency_ms,
            model=self.model,
            routing_session=session,
            **(openrouter_billing(usage)
               if self.through_openrouter and isinstance(usage, dict) else {}),
        )


@dataclass(frozen=True)
class AnthropicProvider(ModelProvider):
    """A model called through Anthropic's own API, the Messages API: the
    route that takes Claude's effort, thinking and cache breakpoints as
    Anthropic states them (https://platform.claude.com/docs/en/build-with-claude/effort).

    The API has no request for a JSON object short of a schema, so
    ``json_mode`` asks for nothing here: a call that sends no reply schema
    is answered as its prompt asks."""

    @property
    def name(self) -> str:
        return "anthropic-messages"

    #: The API routes no session.
    sends_session = False

    @property
    def sends_temperature(self) -> bool:
        """A call carries no ``temperature``: Anthropic's newer models refuse
        any but their default, so the route sends none to any model."""
        return False

    def to_run_parameters(self) -> dict[str, object]:
        return {
            "provider": self.name,
            "model": self.model,
            "base_url": self.base_url,
            "api_key_env": self.api_key_env,
            "temperature": self.temperature if self.sends_temperature else None,
            "max_tokens": self.max_tokens,
            "timeout_seconds": self.timeout_seconds,
            "json_mode": self.json_mode,
            "reasoning_effort": self.reasoning_effort,
            "completion_token_cap": self.completion_token_cap,
        }

    def complete_with_metadata(self, prompt: str, *, system: str,
                               schema: Mapping[str, Any] | None = None,
                               session: str | None = None,
                               cached_prefix: int = 0,
                               earlier_breakpoints: Sequence[int] = (),
                               audio: bytes | None = None) -> ProviderCompletion:
        """One call: ``system`` as its system prompt, then ``prompt`` as the
        user's message. Anthropic's API takes no audio, and a call sent with
        ``audio`` is refused, naming why. ``schema`` is the JSON Schema its
        reply must satisfy, sent as the call's output format.

        The reasoning effort is sent as the call's effort, the model left to
        decide when and how long to think (``adaptive``); ``none`` turns
        thinking off, which a model that always thinks refuses. Thinking off
        is sent as ``disabled``, or as ``between_tools`` to a model that
        refuses ``disabled``. No ``temperature`` is sent.
        ``cached_prefix`` is how many of the prompt's first characters other
        prompts begin with: the prompt is then sent as two texts, the first
        of them that part, marked as a cache breakpoint, so the system prompt
        before it is cached with it; each of ``earlier_breakpoints``, the
        lengths of shorter beginnings other prompts share, is marked too, in
        order, since a later call reads the longest marked beginning it
        shares. ``session`` is not sent: the API routes none."""
        if audio is not None:
            raise ProviderRefusedError(
                f"{self.model} through Anthropic's API can't process audio: the API doesn't take "
                "audio, and a rule given RECORDING is judged by an audio judge",
                ". Use one served through an OpenAI-compatible route with --audio-judge-model")
        api_key = self._validate_config()
        content = marked(prompt, [*earlier_breakpoints, cached_prefix],
                          {"cache_control": {"type": "ephemeral"}})
        payload: dict[str, object] = {
            "model": self.model,
            "max_tokens": self.completion_token_cap,
            "system": system,
            "messages": [{"role": "user", "content": content}],
        }
        output: dict[str, object] = {}
        if self.reasoning_effort == NO_REASONING:
            lowest = ("between_tools" if self.model.startswith(_ANTHROPIC_THINKING_BETWEEN_TOOLS)
                      else "disabled")
            payload["thinking"] = {"type": lowest}
        else:
            payload["thinking"] = {"type": "adaptive"}
            output["effort"] = self.reasoning_effort
        if schema is not None:
            output["format"] = {"type": "json_schema", "schema": dict(schema)}
        if output:
            payload["output_config"] = output
        data, attempts, timeout_attempts, latency_ms = self._post(
            self.base_url.rstrip("/") + "/messages",
            {"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION}, payload)
        return self._parse_messages_response(data, attempts=attempts,
                                             timeout_attempts=timeout_attempts,
                                             latency_ms=latency_ms)

    def _parse_messages_response(self, data: object, *, attempts: int, timeout_attempts: int,
                                 latency_ms: float) -> ProviderCompletion:
        """The text and billing metadata of a Messages API response: its text
        blocks, joined; its thinking blocks are not read. A response with no
        text raises :class:`UnreadableResponseError`,
        :class:`TruncatedReplyError` where the call reached its token cap,
        carrying whatever usage the response reported."""
        if not isinstance(data, dict):
            raise counted(UnreadableResponseError(
                f"LLM provider response is not a JSON object: {data!r}", None),
                attempts, timeout_attempts)
        blocks = data.get("content")
        stop_reason = data.get("stop_reason")
        usage = data.get("usage")
        text = "".join(block["text"] for block in blocks
                       if isinstance(block, dict) and block.get("type") == "text"
                       and isinstance(block.get("text"), str)) if isinstance(blocks, list) else ""

        def billed(why: str, error: type[UnreadableResponseError] = UnreadableResponseError
                   ) -> UnreadableResponseError:
            return error(why, self._completion(
                data, text, usage if isinstance(usage, dict) else None, stop_reason,
                attempts=attempts, timeout_attempts=timeout_attempts, latency_ms=latency_ms,
                lenient=True))

        if not isinstance(blocks, list):
            raise billed(f"LLM provider response missing content: {data}")
        if not text.strip():
            why = f"LLM provider returned no text (stop_reason={stop_reason!r})"
            if stop_reason in CUT_SHORT and isinstance(usage, dict):
                raise billed(f"{why}: the call reached its token limit of "
                             f"{self.completion_token_cap} before it wrote a reply",
                             TruncatedReplyError)
            raise billed(why)
        if usage is not None and not isinstance(usage, dict):
            raise billed(f"LLM provider response usage must be an object when present: {data}")
        try:
            return self._completion(data, text, usage, stop_reason, attempts=attempts,
                                    timeout_attempts=timeout_attempts, latency_ms=latency_ms)
        except ValueError as malformed:
            raise billed(str(malformed)) from None

    def _completion(self, data: dict, content: str, usage: Any, stop_reason: Any, *,
                    attempts: int, timeout_attempts: int, latency_ms: float,
                    lenient: bool = False) -> ProviderCompletion:
        """A completion's text and billing metadata off its response. The
        API counts the prompt in three parts, ``input_tokens`` only those
        after the last breakpoint, beside those read from the cache and
        those written to it; the prompt is their sum. The thinking is
        counted among the output tokens, and apart in
        ``output_tokens_details.thinking_tokens``. A usage count that is not
        a non-negative integer is refused, or, where ``lenient``, read as
        none."""
        count = partial(_optional_int, lenient=lenient)
        given = usage if isinstance(usage, dict) else None
        after = count(given, "input_tokens")
        read = count(given, "cache_read_input_tokens")
        written = count(given, "cache_creation_input_tokens")
        output = count(given, "output_tokens")
        prompt = None if after is None else after + (read or 0) + (written or 0)
        details = given.get("output_tokens_details") if given else None
        return ProviderCompletion(
            output=content,
            input_tokens=prompt,
            output_tokens=output,
            total_tokens=None if prompt is None or output is None else prompt + output,
            cache_hit_tokens=read,
            cache_miss_tokens=None if prompt is None else prompt - (read or 0),
            cache_write_tokens=written,
            reasoning_tokens=(count(details, "thinking_tokens")
                              if isinstance(details, dict) else None),
            finish_reason=stop_reason if isinstance(stop_reason, str) else None,
            served_model=data.get("model") if isinstance(data.get("model"), str) else None,
            network_attempts=attempts,
            network_timeout_attempts=timeout_attempts,
            latency_ms=latency_ms,
            model=self.model,
        )


def provider_for(*, model: str, api_key_env: str, base_url: str, route_dialect: str,
                 **settings: Any) -> ModelProvider:
    """The provider of ``model`` at ``base_url``, a route that speaks ``route_dialect``,
    configured with ``settings``: a route that speaks Anthropic's dialect is called as the
    Messages API (:class:`AnthropicProvider`), every other as OpenAI's chat completions are
    (:class:`OpenAICompatibleProvider`)."""
    route = AnthropicProvider if route_dialect == ANTHROPIC else OpenAICompatibleProvider
    return route(model=model, api_key_env=api_key_env, base_url=base_url,
                 route_dialect=route_dialect, **settings)


def _optional_int(value: dict[str, object] | None, key: str, *,
                  lenient: bool = False) -> int | None:
    if value is None or key not in value or value[key] is None:
        return None
    token_count = value[key]
    if not isinstance(token_count, int) or token_count < 0:
        if lenient:
            return None
        raise ValueError(f"LLM provider usage.{key} must be a non-negative integer")
    return token_count


#: The status by which OpenRouter says no route of the model serves the call
#: with every parameter it requires: here, its reply's schema enforced.
_NO_ROUTE_STATUS = 404


def _attempts_of(error: BaseException) -> tuple[int, int]:
    """The network attempts a failed call made, and how many timed out."""
    counted = network_attempts_of(error)
    return counted.get("network_attempts", 1), counted.get("network_timeout_attempts", 0)
