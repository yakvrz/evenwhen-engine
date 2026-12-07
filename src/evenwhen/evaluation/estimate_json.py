"""The values that cross the estimate's interface (`evaluation/estimate_interface.py`) as JSON
text, for an estimate that runs in another process: what a job asks, and the figures it gets back.

A request is :class:`~evenwhen.evaluation.estimate_interface.RunToEstimate` or
:class:`~evenwhen.evaluation.estimate_interface.JudgingToEstimate`, its fields as they stand: a
priced model is an object of its fields, a rule's fault ``{"requirement", "error", "where"}`` and
the rate card as a run records it. The figures come back as the object the estimate gives. A pass
that completed under an estimate is told as ``{"run", "asked_in", "estimate"}``.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, TypeVar

from evenwhen.core.json_contracts import parse_json_object, require_exact_fields
from evenwhen.core.typed_json import as_plain, from_plain
from evenwhen.evaluation.estimate_interface import JudgingToEstimate, RunToEstimate

Request = TypeVar("Request", RunToEstimate, JudgingToEstimate)


def _text(held: Any) -> str:
    return json.dumps(held, ensure_ascii=False, allow_nan=False)


def as_json(value: RunToEstimate | JudgingToEstimate | Mapping[str, Any]) -> str:
    """A request, or the figures an estimate gives back, as JSON text."""
    return _text(as_plain(value))


def request_from_json(kind: type[Request], text: str) -> Request:
    """The request of type ``kind`` the JSON text ``text`` holds."""
    return from_plain(kind, parse_json_object(text, "the estimate's request"),
                      "the estimate's request")


def figures_from_json(text: str) -> dict[str, Any]:
    """The figures an estimate gave back, from their JSON text."""
    return parse_json_object(text, "the estimate's figures")


def passed_as_json(run: str, asked_in: str, estimate: Mapping[str, Any]) -> str:
    """A pass over the run of identifier ``run`` begun at ``asked_in`` that completed under
    ``estimate``, as JSON text."""
    return _text({"run": run, "asked_in": asked_in, "estimate": as_plain(estimate)})


def passed_from_json(text: str) -> tuple[str, str, dict[str, Any]]:
    """The run, the pass's begin time and the estimate of a pass that completed, from its JSON
    text."""
    held = parse_json_object(text, "the pass completed")
    require_exact_fields(held, {"run", "asked_in", "estimate"}, "the pass completed")
    return str(held["run"]), str(held["asked_in"]), dict(held["estimate"])
