"""How a call through OpenRouter is routed and billed: the routing session
that keeps a run of calls on one upstream, the reasoning control a call sends,
and the charge its usage states."""

from __future__ import annotations

import hashlib
import math
from typing import Any

from evenwhen.core.contracts import NO_REASONING


def routing_session(*ids: str) -> str:
    """The id a router is asked to keep a run of calls on one upstream under:
    a hash of the ids that name the run of calls, so it carries none of them.

    OpenRouter routes the calls that share a ``session_id`` to the upstream
    that served the first of them while they come less than ten minutes
    apart, and a prompt cache belongs to the upstream that holds it
    (https://openrouter.ai/docs/features/prompt-caching)."""
    if not ids or not all(ids):
        raise ValueError("a routing session is named by non-empty ids")
    return hashlib.sha256("\x1f".join(ids).encode("utf-8")).hexdigest()


def openrouter_reasoning(effort: str) -> dict[str, object]:
    """OpenRouter's reasoning control, which it carries to every model family.
    Omitting it can select a provider's reasoning-on default, so reasoning off
    is said outright."""
    return {"enabled": False} if effort == NO_REASONING else {"effort": effort}


#: OpenRouter's usage accounting: the request setting that asks for each
#: call's charge in its ``usage``. OpenRouter returns the charge whether or
#: not it is asked; the setting states what the bill reads.
OPENROUTER_USAGE = {"include": True}


def openrouter_billing(usage: dict[str, object]) -> dict[str, Any]:
    """What OpenRouter's usage says the call cost, each part as it states it,
    and the charge the bill reads.

    ``usage.cost`` is what OpenRouter charged, in credits of one dollar each.
    ``usage.cost_details.upstream_inference_cost`` is what the upstream billed
    for the call, and OpenRouter states it on every call. Only where
    ``usage.is_byok`` is true — a call OpenRouter placed on an upstream key of
    the account's own — was it billed apart from ``cost``, so only there is it
    added to the charge; on any other call it is the same money as ``cost``,
    and adding it would bill the call twice. The call has been paid for
    whatever the usage says, so a part that is not a non-negative number is
    none, and a charge missing a part it needs is no charge: the call is
    billed from the rate table."""
    cost = _usd_or_none(usage.get("cost"))
    is_byok = usage.get("is_byok") if isinstance(usage.get("is_byok"), bool) else None
    details = usage.get("cost_details")
    upstream = (_usd_or_none(details.get("upstream_inference_cost"))
                if isinstance(details, dict) else None)
    charge = cost
    if is_byok:
        charge = None if cost is None or upstream is None else cost + upstream
    return {"charge_usd": charge, "cost_usd": cost, "is_byok": is_byok,
            "upstream_cost_usd": upstream}


def _usd_or_none(amount: object) -> float | None:
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        return None
    return float(amount) if math.isfinite(amount) and amount >= 0 else None
