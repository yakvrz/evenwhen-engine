"""Model clients that call each provider directly, a call's speech models among them: the live
session the simulated caller speaks on and the transcriber that hears the recording, each key read
from the environment variable its model names."""
from __future__ import annotations

from evenwhen.core.model_clients import DEFAULT_VOICE, SpeechModel
from evenwhen.episodes.seats import LiveCounterpart, Transcriber
from evenwhen.jobs.direct_clients import DirectClients, key_of


class CallingClients(DirectClients):
    """Every model client, a call's speech models included, calling its provider directly."""

    def live_caller(self, model: SpeechModel) -> LiveCounterpart:
        return LiveCounterpart(model=model.model, api_key_env=model.key_env,
                               base_url=model.base_url, voice=model.voice or DEFAULT_VOICE,
                               keys=key_of)

    def transcriber(self, model: SpeechModel) -> Transcriber:
        return Transcriber(model=model.model, api_key_env=model.key_env, base_url=model.base_url,
                           keys=key_of, network_attempts=self.network_attempts)
