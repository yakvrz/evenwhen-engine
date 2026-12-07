"""A scenario's brief as a model is shown it: the things it gives first, each under its label,
written as a prompt shows a value (``authoring/values.py``), then its text, in the second
person the simulated user is addressed in.

A conversation's row stores the brief as its author wrote it, ``{"text", "given"}``; a row of
``evenwhen.episode.v49`` or earlier stores it already shown, as text."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.authoring.values import written

GIVEN_HEADING = "## What you're given"
BRIEF_HEADING = "## Your brief"


def render_brief(brief: Mapping[str, Any]) -> str:
    """The brief as the simulated user is shown it, from ``{"text", "given"}``: the things it is
    given, where there are any, and the text it plays from."""
    blocks = []
    if brief["given"]:
        things = [f'"{label}":\n{written(thing)}' for label, thing in brief["given"].items()]
        blocks.append(GIVEN_HEADING + "\n" + "\n\n".join(things))
    blocks.append(f"{BRIEF_HEADING}\n{brief['text']}")
    return "\n\n".join(blocks)


def shown_brief(stored: Any) -> str | None:
    """The brief a conversation's row stores, as the simulated user was shown it; None where the
    row stores none."""
    if isinstance(stored, str):
        return stored
    if isinstance(stored, Mapping) and isinstance(stored.get("text"), str) \
            and isinstance(stored.get("given"), Mapping):
        return render_brief(stored)
    return None
