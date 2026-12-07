"""The docs cite every declared stop reason and whom a failure is charged to.

`episodes.NON_FAILURE_STOP_REASONS` and the attributions in
`core.contracts` are the single sources of truth for what the runner can
keep; these check the docs, the page on how an episode is played and the
architecture, do not fall behind them.
"""
from __future__ import annotations

from evenwhen.core.contracts import (
    ATTRIBUTED_TO_EVENWHEN,
    ATTRIBUTED_TO_THE_AGENT,
    ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS,
)
from evenwhen.episodes import NON_FAILURE_STOP_REASONS
from tree import DOCS

EPISODES_DOCS = DOCS / "concepts" / "conversations.md"
ARCHITECTURE_DOCS = DOCS / "reference" / "architecture.md"


def test_every_non_failure_stop_reason_is_documented():
    text = EPISODES_DOCS.read_text(encoding="utf-8")
    missing = sorted(reason for reason in NON_FAILURE_STOP_REASONS if f"`{reason}`" not in text)
    assert not missing, (
        "docs/concepts/conversations.md is missing these declared non-failure stop "
        "reasons (add a bullet under ## Termination):\n"
        + "\n".join(f"  {reason}" for reason in missing)
    )


def test_whom_a_failure_is_charged_to_is_documented():
    text = ARCHITECTURE_DOCS.read_text(encoding="utf-8")
    missing = [who for who in (ATTRIBUTED_TO_THE_AGENT, ATTRIBUTED_TO_EVENWHEN,
                               ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS)
               if f"`{who}`" not in text]
    assert not missing, (
        "docs/reference/architecture.md does not name whom a failure is charged to "
        "(the paragraph under ## Failures): " + ", ".join(missing))
