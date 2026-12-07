"""Declarative run profile: pin the provider + measurement-model split once, in a
file, instead of repeating ~8 environment exports or a dozen flags on every stage
command.

A profile is a thin, validated materialization of the ``EVENWHEN_*`` environment
resolution the commands already honor (``provider_defaults._env_default`` and the
``*_MODEL`` lookups ``resolve_model`` makes). Loading a profile sets those
env vars before the parser is built, so every command picks it up unchanged. This is
deliberately not a new resolution path: it feeds the existing one so there is a single
source of truth.

Precedence, from strongest to weakest:

    explicit CLI flag  >  profile  >  ambient EVENWHEN_* env  >  hardcoded fallback

The profile overrides an ambient ``EVENWHEN_*`` value on purpose: declaring a
value in a profile is an intentional act, and a stale shell export silently beating
it is exactly the class of trap the profile exists to remove — an ambient
``EVENWHEN_API_BASE_URL`` puts a live run on the wrong provider without saying
so. An explicit CLI flag still wins,
because it is checked before the environment in every stage's resolution.

A profile names nothing of the agent's: that is the thing being measured, and
its version name stays explicit on the command so a run can never inherit a
silent one.

This module lives in `cli/`, not `core/`, same reasoning as `cli/provider_defaults`:
its consumers are CLI entry points. It resolves a profile file into `EVENWHEN_*`
env vars before the argparse parser is built, which is a CLI-startup concern end to
end.
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.cli import args as cli_args
from evenwhen.cli.dotenv import load_dotenvs
from evenwhen.core import model_rates
from evenwhen.core.refusal import RefusedValue

# (section, key) -> EVENWHEN_* env var the existing resolution reads. Every
# profile value that is materialized to the environment is listed here exactly
# once; anything not here is the env file (below) or an error.
_ENV_MAP: dict[tuple[str, str], str] = {
    ("provider", "api_base_url"): "EVENWHEN_API_BASE_URL",
    ("provider", "api_key_env"): "EVENWHEN_API_KEY_ENV",
    ("models", "simulated_user"): "EVENWHEN_SIMULATED_USER_MODEL",
    ("models", "judge"): "EVENWHEN_JUDGE_MODEL",
    ("models", "brief_check"): "EVENWHEN_BRIEF_CHECK_MODEL",
}

# Keys the profile accepts but does not push to the environment: ``env_file`` is a
# preload input (which .env to load).
_NON_ENV_KEYS: set[tuple[str, str]] = {
    ("provider", "env_file"),
}

#: ``[rates]`` is keyed by model id, so it is validated as a table of its own
#: below rather than through ``_ENV_MAP``; it materializes to
#: ``model_rates.MODEL_RATES_ENV`` as one ``MODEL=in,hit,out[,write];...`` string.
_SECTIONS = {"provider", "models", "rates"}


class ProfileError(RefusedValue):
    """A profile file is malformed, has an unknown section/key, or a bad value.

    Raised at load time so a typo fails before a single model call — not after the
    run has already spent on the wrong provider."""


@dataclass(frozen=True)
class Profile:
    """A loaded, validated run profile.

    ``env_overrides`` is the ``EVENWHEN_*`` mapping ready to apply to the
    environment. ``env_file`` (if set) is the default ``.env`` to preload."""

    env_overrides: Mapping[str, str] = field(default_factory=dict)
    env_file: str | None = None

def _parse_document(path: Path) -> Mapping[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProfileError(f"profile {path}: invalid JSON — {exc}") from exc
    else:
        # TOML is the canonical, human-authored form; tomllib is read-only stdlib.
        import tomllib

        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ProfileError(f"profile {path}: invalid TOML — {exc}") from exc
    if not isinstance(data, Mapping):
        raise ProfileError(f"profile {path}: top level must be a table/object")
    return data


def load_profile(path: str | Path) -> Profile:
    """Load and validate a profile from TOML (``.toml``) or JSON (``.json``).

    Fails loudly on an unknown section, unknown key, or wrong value type — the whole
    point is that a mistake surfaces before spend, not as a silent wrong-provider
    run."""
    p = Path(path)
    if not p.is_file():
        raise ProfileError(f"profile not found: {p}")
    data = _parse_document(p)

    env_overrides: dict[str, str] = {}
    env_file: str | None = None

    for section, body in data.items():
        if section not in _SECTIONS:
            raise ProfileError(
                f"profile {p}: unknown section [{section}] "
                f"(expected one of {sorted(_SECTIONS)})"
            )
        if not isinstance(body, Mapping):
            raise ProfileError(f"profile {p}: section [{section}] must be a table")
        if section == "rates":
            env_overrides[model_rates.MODEL_RATES_ENV] = _rates_env(p, body)
            continue
        for key, value in body.items():
            spec = (section, key)
            if spec not in _ENV_MAP and spec not in _NON_ENV_KEYS:
                known = sorted(
                    k for (s, k) in list(_ENV_MAP) + list(_NON_ENV_KEYS) if s == section
                )
                raise ProfileError(
                    f"profile {p}: unknown key '{key}' in [{section}] "
                    f"(known keys: {known})"
                )
            if not isinstance(value, str) or not value.strip():
                raise ProfileError(
                    f"profile {p}: [{section}].{key} must be a non-empty string"
                )
            if spec == ("provider", "env_file"):
                env_file = value
            else:
                env_overrides[_ENV_MAP[spec]] = str(value)

    return Profile(env_overrides=env_overrides, env_file=env_file)


def declared_rates() -> dict[str, tuple[float, ...]]:
    """The operator's declared rate card, read from ``MODEL_RATES_ENV`` as it is asked (never
    once at the start: a profile is applied after the command begins). Empty when nothing is
    declared; a malformed entry raises rather than pricing silently at nothing."""
    raw = os.environ.get(model_rates.MODEL_RATES_ENV, "").strip()
    if not raw:
        return {}
    try:
        return model_rates.parse_rate_specs(part for part in raw.split(";") if part.strip())
    except ValueError as exc:
        raise RefusedValue(f"{model_rates.MODEL_RATES_ENV}: {exc}") from exc


def _rates_env(p: Path, body: Mapping[str, Any]) -> str:
    """A ``[rates]`` table — ``"model/id" = [in, hit, out]``, ``[in, hit, out,
    write]`` or ``[in, hit, out, write, audio]``, USD per 1M tokens and, for
    audio, USD per second — as the ``MODEL=in,hit,out[,write[,audio]];...`` string
    :func:`declared_rates` reads. Validated here so a bad entry
    fails at load, before any spend."""
    parts: list[str] = []
    for model, rate in body.items():
        if (not isinstance(model, str) or not model.strip() or ";" in model or "=" in model):
            raise ProfileError(f"profile {p}: [rates] key {model!r} must be a model id")
        if (
            not isinstance(rate, (list, tuple))
            or len(rate) not in (3, 4, 5)
            or any(
                isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0
                for v in rate
            )
        ):
            raise ProfileError(
                f"profile {p}: [rates].{model} must be three, four or five non-negative numbers "
                "[cache-miss input, cache-hit input, output, cache write, audio], USD per 1M "
                "tokens and, for audio, per second. Without a cache write, written tokens are "
                "billed at the input rate"
            )
        parts.append(f"{model}={','.join(str(v) for v in rate)}")
    if not parts:
        raise ProfileError(f"profile {p}: [rates] is empty: remove the table or declare a model")
    return ";".join(parts)


def apply_profile(profile: Profile) -> None:
    """Materialize the profile's ``EVENWHEN_*`` overrides into the environment.

    Overrides ambient values on purpose (see the module docstring): the profile is
    the declared intent for this run and must beat a stale shell export. CLI flags,
    checked before the environment in every stage's resolution, still win."""
    os.environ.update(profile.env_overrides)


def profile_path_from_argv(argv: list[str]) -> str | None:
    """Extract ``--profile PATH`` (or ``--profile=PATH``) from argv without building
    the full parser — mirrors how ``--env-file`` is preloaded so the profile is
    applied before parser-construction-time defaults are computed."""
    for i, tok in enumerate(argv):
        if tok == "--profile":
            return argv[i + 1] if i + 1 < len(argv) else None
        if tok.startswith("--profile="):
            return tok.split("=", 1)[1]
    return None


def env_files_from_argv(argv: list[str], profile: Profile | None = None) -> list[str]:
    """The env files an invocation loads, earliest first: those its
    ``--env-file`` flags name, else ``profile``'s env file, else ``.env``."""
    return cli_args.env_files_from_argv(argv, (profile.env_file if profile else None) or ".env")


def preload_from_argv(argv: list[str]) -> bool:
    """Load an invocation's profile and env file before parser defaults resolve.

    The CLI's provider defaults are read while its parser is built, so they
    are loaded first, by one precedence rule: the env files the flags name, a
    later one over an earlier one, else the profile's env file, else
    ``.env``; after secrets load, the declared profile overrides ambient
    ``EVENWHEN_*`` configuration. The return value tells the caller whether
    this invocation deliberately set the provider URL through its profile, for
    the ambient-provider refusal.
    """
    profile = None
    profile_path = profile_path_from_argv(argv)
    if profile_path is not None:
        try:
            profile = load_profile(profile_path)
        except ProfileError as exc:
            raise SystemExit(f"error: {exc.cli_text}") from exc

    load_dotenvs(env_files_from_argv(argv, profile))

    if profile is not None:
        apply_profile(profile)

    return profile is not None and "EVENWHEN_API_BASE_URL" in profile.env_overrides
