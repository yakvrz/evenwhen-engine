"""The defaults the command line reads from the environment.

The ``EVENWHEN_*`` resolution every command honors (and every profile feeds,
see ``env_profile``): an explicit CLI flag beats a profile beats ambient env
beats the fallback in :mod:`evenwhen.jobs.models`.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from evenwhen.core.provider_transport import DEFAULT_NETWORK_ATTEMPTS
from evenwhen.jobs.models import DEFAULT_API_BASE_URL, DEFAULT_API_KEY_ENV

#: Environment variables Evenwhen does not read, each with the one it reads
#: in its place. One left set is refused, never ignored.
NOT_READ = {
    "EVENWHEN_MODEL_DRAWS": "EVENWHEN_SIMULATED_USER_ATTEMPTS",
}


def refuse_what_is_not_read(set_by: Mapping[str, str] | None = None) -> None:
    """Refuse, before anything runs, an environment variable of
    :data:`NOT_READ` that is set, naming the one read in its place, and the
    env file that set it where ``set_by`` names one."""
    for name, read in NOT_READ.items():
        if name in os.environ:
            where = (set_by or {}).get(name)
            raise SystemExit(f"error: {name} is set{f' by {where}' if where else ''}, but "
                             f"Evenwhen doesn't read it. Set {read} to its value "
                             f"instead, and unset {name}{' there' if where else ''}. Nothing "
                             "was run.")


def _env_default(env_key: str, fallback: str) -> str:
    return os.environ.get(env_key) or fallback


def resolve_model(
    flag_value: str | None, env_var: str, *, default: str | None = None
) -> str | None:
    """Resolve a model: an explicit CLI flag beats a ``EVENWHEN_*`` env
    var (which ``--profile`` materializes) beats ``default``: ``--simulated-user-model``
    over ``EVENWHEN_SIMULATED_USER_MODEL`` over
    :data:`~evenwhen.jobs.models.DEFAULT_MODEL`, and
    ``--judge-model`` over ``EVENWHEN_JUDGE_MODEL`` over
    :data:`~evenwhen.core.contracts.DEFAULT_JUDGE_MODEL`."""
    if flag_value:
        return flag_value
    env_value = os.environ.get(env_var)
    if env_value:
        return env_value
    return default


def _env_int(env_key: str, fallback: int) -> int:
    value = os.environ.get(env_key)
    if not value:
        return fallback
    try:
        return int(value)
    except ValueError:
        # A malformed value (e.g. "16x") otherwise crashes every CLI invocation — including
        # --help — with a raw ValueError traceback at parser construction, naming nothing.
        raise SystemExit(f"environment variable {env_key}={value!r} is not an integer") from None


def network_attempts() -> int:
    """How many times a model's call is sent before a transient failure fails it, read from
    ``EVENWHEN_MAX_NETWORK_ATTEMPTS`` as each call is sent: the default where it is unset, empty
    or below 1. A value that isn't an integer stops the command, naming it."""
    value = _env_int("EVENWHEN_MAX_NETWORK_ATTEMPTS", DEFAULT_NETWORK_ATTEMPTS)
    return value if value >= 1 else DEFAULT_NETWORK_ATTEMPTS


def default_api_key_env() -> str:
    return _env_default("EVENWHEN_API_KEY_ENV", DEFAULT_API_KEY_ENV)


def default_api_base_url() -> str:
    return _env_default("EVENWHEN_API_BASE_URL", DEFAULT_API_BASE_URL)


def _flag_given_explicitly(argv: list[str], flag: str) -> bool:
    prefix = flag + "="
    return any(token == flag or token.startswith(prefix) for token in argv)


def refuse_if_ambient_api_base_url(
    argv: list[str],
    args: Any,
    ambient_value: str | None,
    guarded_flags: tuple[tuple[str, str], ...],
    *,
    deliberately_overridden: bool = False,
) -> None:
    """The provider-env trap's refusal. A ``EVENWHEN_API_BASE_URL`` left set in the
    shell (e.g. by a sourced ``.env``) otherwise flows, unannounced, into every
    provider flag ``default_api_base_url()`` feeds — the operator's key silently
    billing a different provider's endpoint than the one they meant to run. Prose
    warnings do not defend against it; this refusal does.

    ``ambient_value`` is the value the caller already had in ``os.environ`` before it
    loaded its own ``--env-file``/``--profile`` for this invocation — the caller must
    snapshot this itself before that preload runs, since by the time this function is
    called ``os.environ`` may already carry a value loaded deliberately, and there is
    no way to recover "was this ambient" from the environment alone at that point.
    ``deliberately_overridden`` is True only when a ``--profile`` named on this
    invocation itself declared ``[provider].api_base_url`` — the one preload step that
    can replace an already-set value (``--env-file`` loads via ``setdefault`` and can
    never do that), so it is the operator's stated intent and always wins.

    For each ``(namespace_attr, flag)`` pair in ``guarded_flags``, refuses only when
    the parsed value still equals the untouched ambient one and the operator did not
    pass ``flag`` explicitly on ``argv`` — an explicit flag, at any value, always wins.
    Every affected flag is named together in one refusal, so fixing it does not cost a
    retry per flag."""
    if not ambient_value or deliberately_overridden:
        return
    affected = [
        flag for attr, flag in guarded_flags
        if getattr(args, attr, None) == ambient_value and not _flag_given_explicitly(argv, flag)
    ]
    if not affected:
        return
    flag_list = ", ".join(flag for _, flag in guarded_flags)
    raise SystemExit(
        f"error: EVENWHEN_API_BASE_URL={ambient_value!r} is set in your shell environment, not by "
        "this command's --env-file or --profile, and it would silently become the provider base "
        f"URL for: {', '.join(affected)}. Pass it explicitly ({flag_list}), or `unset "
        "EVENWHEN_API_BASE_URL` in your shell."
    )


def default_max_parallelism() -> int:
    return _env_int("EVENWHEN_MAX_PARALLELISM", 24)
