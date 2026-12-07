"""The efforts a model can be asked to reason at, and the completion tokens a
call keeps for reasoning at each."""

from __future__ import annotations

from evenwhen.core.contracts import NO_REASONING

#: The efforts a model can be asked to reason at before it answers.
REASONING_EFFORTS: tuple[str, ...] = (NO_REASONING, "low", "medium", "high")

#: The completion tokens a call keeps for reasoning at each effort, over its
#: reply budget. Reasoning tokens are billed as output and count against the
#: completion cap, so a cap sized for the reply alone would cut a reasoned
#: reply short. The cap bounds a call and is not what it bills. OpenRouter turns
#: an effort into a reasoning budget for some model families as a share of the
#: cap, up to four fifths of it at ``high``; with the judge's default reply
#: budget every total below still leaves that whole budget for the reply.
REASONING_ALLOWANCE_TOKENS: dict[str, int] = {
    NO_REASONING: 0, "low": 8_000, "medium": 16_000, "high": 32_000}
