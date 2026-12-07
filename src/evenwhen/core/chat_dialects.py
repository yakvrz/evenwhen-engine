"""The dialects of OpenAI-compatible chat completions, and how a request is
shaped to each.

OpenAI's reasoning models take ``max_completion_tokens`` and
``reasoning_effort``, and those before gpt-5.1 refuse an effort of 'none'.
Each dialect is named once here, and the name is what a run's parameters
record."""

from __future__ import annotations

import re

from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.refusal import RefusedValue

#: OpenAI's reasoning models from gpt-5.1, which take an effort of 'none'.
REASONING_WITH_EFFORT_NONE = "openai-reasoning-with-effort-none"

#: OpenAI's earlier reasoning models, which do not.
REASONING_WITHOUT_EFFORT_NONE = "openai-reasoning-without-effort-none"

#: Every other model.
STANDARD = "openai-standard"


def strip_router_vendor_prefix(model: str) -> str:
    """OpenRouter addresses a model as ``vendor/model`` (``deepseek/deepseek-v4.1-flash``); the
    reasoning-family matchers below key off OpenAI's own bare model name, so a
    router-style slug needs the vendor segment stripped before matching."""
    _, _, rest = model.partition("/")
    return rest or model


def chat_dialect(model: str) -> str:
    """The chat-completions dialect that shapes a request to ``model``, by
    name."""
    normalized = strip_router_vendor_prefix(model).lower()
    match = re.match(r"^gpt-5\.(\d+)(?:\b|-)", normalized)
    if ("-pro" not in normalized and "-codex" not in normalized
            and match is not None and int(match.group(1)) >= 1):
        return REASONING_WITH_EFFORT_NONE
    if normalized.startswith(("gpt-5", "o1", "o3", "o4")):
        return REASONING_WITHOUT_EFFORT_NONE
    return STANDARD


def shape_payload(payload: dict[str, object], model: str, max_tokens: int,
                  effort: str) -> None:
    """Shape a request's ``payload`` to ``model``'s dialect
    (:func:`chat_dialect`): its completion token cap and reasoning effort."""
    dialect = chat_dialect(model)
    if dialect == STANDARD:
        payload["max_tokens"] = max_tokens
        return
    if dialect == REASONING_WITHOUT_EFFORT_NONE and effort == NO_REASONING:
        raise RefusedValue(
            f"{model!r} does not support reasoning_effort='none'; "
            "use a gpt-5.1-or-newer model or a non-reasoning model"
        )
    payload["max_completion_tokens"] = max_tokens
    payload["reasoning_effort"] = effort
