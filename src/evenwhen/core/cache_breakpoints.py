"""Where a request marks a prompt's shared beginning as a cache breakpoint,
for the models that cache only where one is marked."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from evenwhen.core.route_dialects import OPENROUTER


def breakpoint_mark(model: str, route_dialect: str) -> dict[str, object] | None:
    """What marks the end of a prompt's shared beginning as a cache
    breakpoint, for a call to ``model`` on a route that speaks
    ``route_dialect`` (:mod:`~evenwhen.core.route_dialects`) and caches only
    where it marks one; None for every other.

    An OpenAI model of GPT-5.6 or later, through OpenRouter, bills a cache
    write at 1.25x the input rate, and left to itself writes the whole
    prompt, ending the prefix at the end of the last message; a later call
    whose prompt differs before that end reads none of it. So the request
    turns that off, ``prompt_cache_options`` ``{"mode": "explicit"}``, and
    marks a breakpoint only at the end of the part of the prompt the caller
    says other prompts share (``cached_prefix``), so the cache is written
    where a later call reads it and nowhere else; a call that names no such
    part marks none and writes nothing
    (https://developers.openai.com/api/docs/guides/prompt-caching).

    A Gemini model, through OpenRouter, reads nothing from its implicit
    cache of a shared beginning, however long, so it is marked
    ``cache_control`` ``{"type": "ephemeral"}`` there instead: the write
    bills the input rate and five minutes of storage, and a read a tenth of
    the input rate
    (https://openrouter.ai/docs/features/prompt-caching)."""
    if route_dialect != OPENROUTER:
        return None
    vendor, _, name = model.lower().partition("/")
    if vendor == "google" and name.startswith("gemini-"):
        return {"cache_control": {"type": "ephemeral"}}
    found = re.match(r"^gpt-(\d+)(?:\.(\d+))?(?:\b|-)", name)
    if vendor == "openai" and found is not None and (
            int(found.group(1)), int(found.group(2) or 0)) >= (5, 6):
        return {"prompt_cache_breakpoint": {"mode": "explicit"}}
    return None


#: The most cache breakpoints one request marks: OpenAI writes up to four
#: cache entries a request, and Anthropic takes up to four breakpoints
#: (https://developers.openai.com/api/docs/guides/prompt-caching).
MAX_BREAKPOINTS = 4


def marked(prompt: str, ends: Sequence[int], mark: Mapping[str, object]) -> str | list:
    """``prompt`` as the texts a request sends it in, each but the last ending
    at one of ``ends`` and marked with ``mark`` as a cache breakpoint: the
    longest of them, up to :data:`MAX_BREAKPOINTS`, that fall within it.
    ``prompt`` as one text where none does. The texts joined are ``prompt``."""
    cuts = sorted({end for end in ends if 0 < end < len(prompt)})[-MAX_BREAKPOINTS:]
    if not cuts:
        return prompt
    content: list[dict[str, object]] = []
    at = 0
    for cut in cuts:
        content.append({"type": "text", "text": prompt[at:cut], **mark})
        at = cut
    content.append({"type": "text", "text": prompt[at:]})
    return content
