"""The deterministic floor under what the counterpart's model said, computed
on every run.

A pure function over the played episodes (no model calls): a message the
model wrote for the counterpart that repeats, verbatim, the agent's message
just before it, where the agent's turn there said something — an exact,
structural comparison with no interpretation of what the text means. A
counterpart repeating its own earlier message is no echo.

The runner writes ``model_fidelity.json`` beside the episodes. Whether the
counterpart kept to its brief — realism, contradicting what the brief says it
believes — is a judged question this floor does not attempt: string matching
cannot distinguish a contradiction from a negation, a quotation or a correction.
That question is measured by reading the counterpart's messages
(``scripts/counterpart-messages.py``).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import MODEL_FIDELITY_SCHEMA

#: The sender of the counterpart's turns.
COUNTERPART = "simulated_user"


def _excerpt(text: str, limit: int = 160) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def floor(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The floor over ``rows``, the played episodes (each carries its
    ``turns``): how many messages the model wrote for the counterpart, how
    many times it stopped, and each echo, named by its episode and its turn's
    place among the episode's turns, counted from one."""
    echoes: list[dict[str, Any]] = []
    messages = stopped = 0
    for row in rows:
        episode = row.get("episode")
        previous: str | None = None
        for at, turn in enumerate(row.get("turns") or [], start=1):
            text = turn.get("text") if isinstance(turn.get("text"), str) else None
            if turn.get("sender") != COUNTERPART:
                previous = text if turn.get("status") == "accepted" and text else None
                continue
            if turn.get("status") != "accepted":
                continue
            if text is None:
                stopped += 1
                continue
            messages += 1
            if previous and text.strip().lower() == previous.strip().lower():
                echoes.append({"episode": episode, "turn": at, "kind": "verbatim_echo",
                               "text": _excerpt(text)})
            previous = None
    return {"messages": messages, "stopped": stopped, "echoes": echoes}


def document(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """``model_fidelity.json``: the floor, the echoes in the order the
    episodes and their turns stand in."""
    found = floor(rows)
    summary = {
        # True marks a floor that actually ran, so a reader can tell a clean
        # floor from one that errored out (the runner writes computed: false
        # on failure).
        "computed": True,
        "messages": found["messages"],
        "stopped": found["stopped"],
        "echoes": len(found["echoes"]),
    }
    return {"schema": MODEL_FIDELITY_SCHEMA, "summary": summary, "echoes": found["echoes"]}
