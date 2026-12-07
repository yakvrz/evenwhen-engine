"""The system under test as the agent's spans report it over a run's
episodes."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.core.report_format import counted


def reported_itself(turns: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the agent's ``turns`` hold a call or instructions: where none
    of its spans arrived, each came in its replies or its frames."""
    return any(turn.get("calls") or turn.get("instructions") for turn in turns)


#: Why which models the agent used is not known, where it reported its calls
#: or instructions itself and exported no spans: the protocol allows it.
NO_SPANS_EXPORTED = ("the agent exported no spans, and `--agent-version` records what you say it "
                     "runs")
#: :data:`NO_SPANS_EXPORTED` as a customer's copy of a report says it, naming no option of a
#: command.
NO_SPANS_EXPORTED_TO_A_CUSTOMER = ("the agent exported no spans, and the version named for the run "
                                   "records what you say it runs")


def system_under_test(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The system under test as the agent's spans report it over the
    episodes ``rows``: the ``models`` its model calls name, in the order of
    their names; the ``services`` its spans came from, each ``{"name",
    "version"}`` once, in the order the episodes give them; how many
    ``spans`` of its turns arrived, None where an episode does not record it,
    and how many ``model_calls`` they record;
    and, where no model call names a model, ``why`` which models it used is
    not known, None otherwise. Where no span arrived and the agent reported
    calls or instructions itself, in its replies or its frames
    (:func:`reported_itself`), it is that the agent exported no spans, and
    that ``--agent-version`` records what the operator says it runs. Nothing of it
    is declared by the package: it is what the agent reported."""
    turns = [turn for row in rows for turn in row["turns"] if turn["sender"] == AGENT_SENDER]
    calls = [call for turn in turns for call in turn.get("model_calls") or ()]
    spans = sum(turn["spans"] for turn in turns) if all("spans" in turn for turn in turns) else None
    models = sorted({str(call["model"]) for call in calls if call.get("model")})
    services = list(dict.fromkeys((one["name"], one["version"])
                                  for turn in turns for one in turn.get("services") or ()))
    why = None
    if not models:
        why = ("no turn of the agent's was played" if not turns
               else f"its spans report {counted(len(calls), 'model call')}, and none has a model "
                    "name"
               if calls
               else "the conversations don't record how many of the agent's spans arrived, and "
                    "none records a model call" if spans is None
               else NO_SPANS_EXPORTED if not spans and reported_itself(turns)
               else "no span from the agent's turns reached the run" if not spans
               else f"the agent's turns sent {counted(spans, 'span')}, and none records a model "
                    "call")
    return {"models": models,
            "services": [{"name": name, "version": version} for name, version in services],
            "spans": spans, "model_calls": len(calls), "why": why}


def no_span_reached(row: Mapping[str, Any]) -> bool:
    """Whether no span of the agent's reached the run on the episode ``row``,
    and it reported no calls or instructions itself (:func:`reported_itself`)."""
    agent = [turn for turn in row["turns"] if turn["sender"] == AGENT_SENDER]
    return system_under_test([row])["spans"] == 0 and not reported_itself(agent)
