"""What a model's route speaks, stated apart from its address: OpenRouter's dialect of OpenAI's
chat completions, Anthropic's Messages API, or OpenAI's chat completions as any other endpoint
takes them. A route that speaks OpenRouter's dialect at another address is stated so; where
nothing states what a route speaks, it is read from the address (:func:`dialect_at`)."""

from __future__ import annotations

from urllib.parse import urlparse

from evenwhen.core.refusal import RefusedValue

#: OpenAI's chat completions as OpenRouter takes them: with its reasoning control, its usage
#: accounting, its routing session and cache breakpoints, each call's charge stated in its usage.
OPENROUTER = "openrouter"

#: Anthropic's Messages API.
ANTHROPIC = "anthropic"

#: OpenAI's chat completions as an endpoint other than OpenRouter takes them.
OPENAI_COMPATIBLE = "openai-compatible"

#: Every dialect a route can be stated to speak.
ROUTE_DIALECTS: tuple[str, ...] = (OPENROUTER, ANTHROPIC, OPENAI_COMPATIBLE)


def dialect_at(base_url: str) -> str:
    """The dialect of the route at ``base_url`` where nothing states one: OpenRouter's at
    ``openrouter.ai``, Anthropic's at ``api.anthropic.com``, OpenAI's chat completions at any
    other address."""
    host = urlparse(base_url).hostname
    if host == "openrouter.ai":
        return OPENROUTER
    if host == "api.anthropic.com":
        return ANTHROPIC
    return OPENAI_COMPATIBLE


def refuse_unknown_dialect(dialect: object) -> None:
    """Refuse a route dialect that is not one of :data:`ROUTE_DIALECTS`."""
    if dialect not in ROUTE_DIALECTS:
        raise RefusedValue(f"route dialect {dialect!r} is not one of {', '.join(ROUTE_DIALECTS)}")
