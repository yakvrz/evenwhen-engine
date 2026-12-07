"""Model clients that call each provider directly, each key read from the environment variable
its model names, as the call is sent. A call's speech models are Evenwhen's side's
(`jobs/calling_clients.py`): these refuse them."""
from __future__ import annotations

import os
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from evenwhen.core.model_clients import ModelClients, SpeechModel, TextModel
from evenwhen.core.model_provider import ModelProvider, provider_for
from evenwhen.core.provider_transport import default_network_attempts
from evenwhen.core.refusal import Refusal

if TYPE_CHECKING:
    from evenwhen.jobs.services import Services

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

    def live_caller(self, model: SpeechModel) -> Any:
        raise Refusal("this install reaches no speech model: a call's are Evenwhen's service's")

    def transcriber(self, model: SpeechModel) -> Any:
        raise Refusal("this install reaches no speech model: a call's are Evenwhen's service's")

    def missing_key(self, client: object) -> str | None:
        key_env = getattr(client, "api_key_env", None)
        return key_env if isinstance(key_env, str) and not os.environ.get(key_env) else None


def clients_of(services: Services, network_attempts: Callable[[], int]) -> ModelClients:
    """The model clients a command calls through: those ``services`` give, or else
    :class:`DirectClients`, each call sent up to the number of times ``network_attempts``
    gives."""
    if services.clients is not None:
        return services.clients(network_attempts)
    return DirectClients(network_attempts)
