"""What a run plays with, from what the run names: the agent, reached through the package's
``reply``, the model named to play the simulated user, and, for a spoken run, the live
counterpart and the transcriber that hears it."""
from __future__ import annotations

import dataclasses
from typing import Any

from evenwhen.core.model_clients import ModelClients, SpeechModel
from evenwhen.core.refusal import Refusal
from evenwhen.episodes.sources import AgentSource
from evenwhen.jobs.models import (
    DEFAULT_SPOKEN_COUNTERPART_BASE_URL,
    DEFAULT_SPOKEN_COUNTERPART_KEY_ENV,
    DEFAULT_SPOKEN_COUNTERPART_MODEL,
)

#: The settings of the simulated user's model that a live session takes none of, each with the
#: flag that names it and what it sets.
_NOT_SPOKEN = (("counterpart_temperature", "--simulated-user-temperature", "temperature"),
               ("counterpart_max_tokens", "--simulated-user-max-tokens", "token limit"),
               ("counterpart_reasoning_effort", "--simulated-user-reasoning-effort",
                "reasoning effort"),
               ("counterpart_timeout_seconds", "--simulated-user-timeout-seconds", "time limit"))

#: The flag that names the route of the simulated user's model.
COUNTERPART_API_BASE_URL_FLAG = ("counterpart_api_base_url", "--simulated-user-api-base-url")


def counterpart_model(settings: Any) -> str:
    """The model that plays the simulated user: the one named, else the one named outside the
    job."""
    return str(settings.counterpart_model or settings.counterpart_by_default)


def agent_source(settings: Any, package: Any) -> AgentSource:
    """The agent, reached through the package's ``reply``, under the version the run names."""
    return AgentSource(reply=package.reply, agent_version=settings.agent_version)


def is_spoken(settings: Any, package: Any) -> bool:
    """Whether the run plays spoken episodes: where the package declares a voice endpoint and
    no ``reply``, or both and the run asks for spoken ones. Asking for spoken episodes of a
    package with no voice endpoint is refused."""
    if package.speaks is None:
        if settings.spoken:
            endpoint = (f"{package.name} has no voice endpoint: neither speaks = "
                        "voice_endpoint(...) in agent.py nor a voice agent in registration.json")
            raise Refusal(f"spoken conversations were asked for, but {endpoint}",
                          cli_statement=f"--spoken plays spoken conversations, but {endpoint}")
        return False
    return package.reply is None or settings.spoken


def spoken_counterpart_defaults(settings: Any) -> Any:
    """``settings`` with each setting of a spoken run's simulated user that is not chosen set to
    the spoken run's default, its model on OpenAI's API with its key; refused where a setting of
    the simulated user's model that a live session takes none of is chosen."""
    for name, flag, sets in _NOT_SPOKEN:
        if name in settings.chosen:
            live = "a spoken run's simulated user is a live session with no model to set"
            raise Refusal(f"the {sets} of the simulated user's model is set, but {live}",
                          f": drop {flag}",
                          cli_statement=f"{flag} sets the model of a text run's simulated user, "
                          f"but {live}")
    defaults = {"counterpart_model": DEFAULT_SPOKEN_COUNTERPART_MODEL,
                "counterpart_api_base_url": DEFAULT_SPOKEN_COUNTERPART_BASE_URL,
                "counterpart_api_key_env": DEFAULT_SPOKEN_COUNTERPART_KEY_ENV}
    return dataclasses.replace(settings, **{name: value for name, value in defaults.items()
                                            if name not in settings.chosen})


def refuse_an_unchosen_route(settings: Any) -> None:
    """Refuse a text run whose simulated user's route was left at ``settings.unchosen_route``,
    a route the caller says must be chosen to be used. A spoken run's simulated user is reached
    at its own default route, so a run makes this check once it knows it plays text."""
    route = settings.unchosen_route
    name, flag = COUNTERPART_API_BASE_URL_FLAG
    if route and name not in settings.chosen and settings.counterpart_api_base_url == route:
        raise Refusal(
            f"the simulated user's model would be reached at {route!r}, a provider base URL set "
            "outside this run's settings, which has to be chosen for the run to use it",
            f". Pass it explicitly ({flag}), or `unset EVENWHEN_API_BASE_URL` in your shell.",
            cli_statement=f"EVENWHEN_API_BASE_URL={route!r} is set in your shell environment, not "
            "by this command's --env-file or --profile, and it would silently become the provider "
            f"base URL for: {flag}")


def live_caller(clients: ModelClients, settings: Any) -> Any:
    """The live counterpart of a spoken run, on a session of its own for each episode."""
    return clients.live_caller(SpeechModel(
        model=settings.counterpart_model, base_url=settings.counterpart_api_base_url,
        key_env=settings.counterpart_api_key_env, voice=settings.voice))


def transcriber_of(clients: ModelClients, settings: Any) -> Any:
    """The transcriber of a spoken run."""
    return clients.transcriber(SpeechModel(
        model=settings.transcriber_model, base_url=settings.transcriber_api_base_url,
        key_env=settings.transcriber_api_key_env))
