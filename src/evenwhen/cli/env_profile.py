"""The run profile: a TOML file that sets how each model a run calls is reached and called, once,
for ``run`` and ``judge`` to read with ``--profile``.

Its sections:

- ``[provider]``: ``api_base_url`` and ``api_key_env``, the route and the key variable of every
  model whose own section doesn't name them, and ``env_file``, the env file to load in place of
  ``.env``.
- ``[simulated_user]``, ``[judge]`` and ``[brief_check]``: each model's ``model``,
  ``api_base_url``, ``api_key_env``, ``temperature``, ``max_tokens``, ``reasoning_effort`` and
  ``timeout_seconds``. ``[judge]`` also takes ``max_parallelism``, the judging calls a run makes
  at once.
- ``[second_pass]``: ``model`` and ``reasoning_effort``.
- ``[transcriber]``: ``model``, ``api_base_url`` and ``api_key_env``.
- ``[tracing]``: ``otlp_port`` and ``spans_wait_seconds``.
- ``[limits]``: ``deadline_seconds``.
- ``[rates]``: a model's rates, USD per 1M tokens, for a model the built-in table doesn't price.

A setting a section names counts as chosen, as a flag does: a resumed run refuses one that
differs from what it recorded. The route and key ``[provider]`` give are defaults, and a spoken
run's simulated user keeps its own unless ``[simulated_user]`` names them. A setting no profile
names takes the engine's default.
"""
from __future__ import annotations

import os
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.core import model_rates
from evenwhen.core.json_contracts import nonblank
from evenwhen.core.reasoning_effort import REASONING_EFFORTS
from evenwhen.core.refusal import RefusedValue


class ProfileError(RefusedValue):
    """A profile that can't be read: malformed, or with an unknown section or key, or a value of
    the wrong kind."""


def _number(value: Any) -> float | None:
    return (float(value) if isinstance(value, (int, float)) and not isinstance(value, bool)
            and value >= 0 else None)


def _whole(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _effort(value: Any) -> str | None:
    return value if value in REASONING_EFFORTS else None


#: What each kind of value must be, as a refusal says it, and how it is read: None where the
#: value isn't of that kind.
_KINDS: dict[str, tuple[str, Callable[[Any], Any]]] = {
    "text": ("a non-empty string", nonblank),
    "number": ("a number of zero or more", _number),
    "whole": ("a whole number above zero", _whole),
    "effort": (f"one of {', '.join(REASONING_EFFORTS)}", _effort)}

_MODEL_KEYS = {"model": "text", "api_base_url": "text", "api_key_env": "text",
               "temperature": "number", "max_tokens": "whole", "reasoning_effort": "effort",
               "timeout_seconds": "number"}

#: Each section's keys, each with its kind and the setting it sets.
_SECTIONS: dict[str, dict[str, tuple[str, str]]] = {
    "provider": {"api_base_url": ("text", "api_base_url"), "api_key_env": ("text", "api_key_env"),
                 "env_file": ("text", "env_file")},
    "simulated_user": {key: (kind, f"counterpart_{key}") for key, kind in _MODEL_KEYS.items()},
    "judge": {**{key: (kind, f"judge_{key}") for key, kind in _MODEL_KEYS.items()},
              "max_parallelism": ("whole", "judging_max_parallelism")},
    "brief_check": {key: (kind, f"brief_check_{key}") for key, kind in _MODEL_KEYS.items()},
    "second_pass": {"model": ("text", "second_pass_model"),
                    "reasoning_effort": ("effort", "second_pass_reasoning_effort")},
    "transcriber": {key: ("text", f"transcriber_{key}")
                    for key in ("model", "api_base_url", "api_key_env")},
    "tracing": {"otlp_port": ("whole", "otlp_port"),
                "spans_wait_seconds": ("number", "spans_wait_seconds")},
    "limits": {"deadline_seconds": ("number", "deadline_seconds")},
}

#: The settings ``[provider]`` gives a default for, each by the roles that take it.
_ROUTED = ("counterpart", "judge", "brief_check", "transcriber")


@dataclass(frozen=True)
class Profile:
    """A profile as read: each setting its sections name, by the setting's name; the route and
    key variable ``[provider]`` gives every model, by setting, where its own section names
    none; the env file to load, None for ``.env``; and the rates it declares."""

    settings: Mapping[str, Any] = field(default_factory=dict)
    defaults: Mapping[str, str] = field(default_factory=dict)
    env_file: str | None = None
    rates: Mapping[str, tuple[float, ...]] = field(default_factory=dict)

    @property
    def chosen(self) -> frozenset[str]:
        """The settings this profile chooses, as a flag on the command line would."""
        return frozenset(self.settings)


#: A profile that names nothing.
NO_PROFILE = Profile()


def load_profile(path: str | Path) -> Profile:
    """The profile at ``path``, refused where it isn't a readable TOML file, names a section or
    a key it doesn't take, or gives a value of the wrong kind: a mistake is found before any
    model is called."""
    where = Path(path)
    if not where.is_file():
        raise ProfileError(f"profile not found: {where}")
    try:
        data = tomllib.loads(where.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ProfileError(f"profile {where}: invalid TOML: {exc}") from exc
    settings: dict[str, Any] = {}
    rates: dict[str, tuple[float, ...]] = {}
    for section, body in data.items():
        if section != "rates" and section not in _SECTIONS:
            raise ProfileError(f"profile {where}: unknown section [{section}] (expected one of "
                               f"{', '.join(sorted([*_SECTIONS, 'rates']))})")
        if not isinstance(body, Mapping):
            raise ProfileError(f"profile {where}: [{section}] must be a table")
        if section == "rates":
            rates = _rates(where, body)
            continue
        for key, value in body.items():
            if key not in _SECTIONS[section]:
                raise ProfileError(f"profile {where}: unknown key '{key}' in [{section}] (known "
                                   f"keys: {', '.join(sorted(_SECTIONS[section]))})")
            kind, setting = _SECTIONS[section][key]
            said, read = _KINDS[kind]
            if read(value) is None:
                raise ProfileError(f"profile {where}: [{section}].{key} must be {said}")
            settings[setting] = read(value)
    route = {key: settings.pop(key) for key in ("api_base_url", "api_key_env") if key in settings}
    env_file = settings.pop("env_file", None)
    defaults = {f"{role}_{key}": value for key, value in route.items() for role in _ROUTED}
    return Profile(settings, defaults, env_file, rates)


def _rates(where: Path, body: Mapping[str, Any]) -> dict[str, tuple[float, ...]]:
    """A ``[rates]`` table, ``"model/id" = [in, hit, out]``, with a cache write and an audio
    rate where the provider bills them, USD per 1M tokens and, for audio, per second."""
    if not body:
        raise ProfileError(f"profile {where}: [rates] is empty: remove the table or declare a "
                           "model")
    rates: dict[str, tuple[float, ...]] = {}
    for model, rate in body.items():
        if (not isinstance(rate, list) or len(rate) not in (3, 4, 5)
                or any(_number(one) is None for one in rate)):
            raise ProfileError(
                f"profile {where}: [rates].{model} must be three, four or five non-negative "
                "numbers [cache-miss input, cache-hit input, output, cache write, audio], USD per "
                "1M tokens and, for audio, per second. Without a cache write, written tokens are "
                "billed at the input rate")
        rates[model] = tuple(float(one) for one in rate)
    return rates


def profile_named(path: str | None) -> Profile:
    """The profile ``--profile`` names, :data:`NO_PROFILE` where it names none."""
    return NO_PROFILE if path is None else load_profile(path)


def declared_rates() -> dict[str, tuple[float, ...]]:
    """The rate card declared for this command, read from ``MODEL_RATES_ENV`` as each price is
    worked out; empty where nothing is declared."""
    raw = os.environ.get(model_rates.MODEL_RATES_ENV, "").strip()
    if not raw:
        return {}
    return model_rates.parse_rate_specs(part for part in raw.split(";") if part.strip())


def declare_rates(profile: Profile) -> None:
    """Declare ``profile``'s rates for the rest of the command."""
    if profile.rates:
        os.environ[model_rates.MODEL_RATES_ENV] = ";".join(
            f"{model}={','.join(str(one) for one in rate)}"
            for model, rate in profile.rates.items())
