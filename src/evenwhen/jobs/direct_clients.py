"""Model clients that call each provider directly, a call's speech models among them: the live
session the simulated caller speaks on and the transcriber that hears the recording, each key read
from the environment variable its model names, as the call is sent."""
from __future__ import annotations

import os
from collections.abc import Callable

from evenwhen.core.model_clients import DEFAULT_VOICE, SpeechModel, TextModel
from evenwhen.core.model_provider import ModelProvider, provider_for
from evenwhen.core.provider_transport import default_network_attempts
from evenwhen.episodes.seats import LiveCounterpart, Transcriber


def key_of(key_env: str) -> str | None:
    return os.environ.get(key_env)


class DirectClients:
    """Every model client, calling its provider directly with the key from the environment,
    each call sent up to the number of times ``network_attempts`` gives as it is sent."""

    def __init__(self, network_attempts: Callable[[], int] = default_network_attempts) -> None:
        self.network_attempts = network_attempts

    def text(self, stage: str, model: TextModel) -> ModelProvider:
        return provider_for(model=model.model, api_key_env=model.key_env, base_url=model.base_url,
                            route_dialect=model.route_dialect,
                            temperature=model.temperature, max_tokens=model.max_tokens,
                            timeout_seconds=model.timeout_seconds,
                            reasoning_effort=model.reasoning_effort, json_mode=True, keys=key_of,
                            network_attempts=self.network_attempts)

    def live_caller(self, model: SpeechModel) -> LiveCounterpart:
        return LiveCounterpart(model=model.model, api_key_env=model.key_env,
                               base_url=model.base_url, voice=model.voice or DEFAULT_VOICE,
                               keys=key_of)

    def transcriber(self, model: SpeechModel) -> Transcriber:
        return Transcriber(model=model.model, api_key_env=model.key_env, base_url=model.base_url,
                           keys=key_of, network_attempts=self.network_attempts)

    def missing_key(self, client: object) -> str | None:
        key_env = getattr(client, "api_key_env", None)
        return key_env if isinstance(key_env, str) and not os.environ.get(key_env) else None
