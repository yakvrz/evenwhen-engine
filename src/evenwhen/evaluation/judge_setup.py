"""Who judged a report and under what judge configuration: the judging models its cost names,
the effort each reasoned at, and the configuration as a whole, which the figures beside a package
are kept by."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.core.contracts import (
    BRIEF_CHECK_STAGE,
    JUDGE_STAGE,
    NO_REASONING,
)
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.judge_names import judge_name

#: Each judging stage as a report names it.
_STAGES = {JUDGE_STAGE: "The judge", BRIEF_CHECK_STAGE: "The brief check"}


def reasoning_not_reported(cost: Mapping[str, Any]) -> list[str]:
    """The judging models of a pass asked to reason whose calls reported
    reasoning tokens and reported none, by :func:`judge_name`."""
    return [judge_name(str(row["model"]), str(row["reasoning_effort"]))
            for row in cost.get("models") or ()
            if row.get("stage") in _STAGES
            and row.get("reasoning_effort", NO_REASONING) != NO_REASONING
            and row.get("reasoning_tokens") == 0]


def _judge_rows(report: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [row for row in (report.get("cost") or {}).get("models") or ()
            if row.get("stage") == JUDGE_STAGE and row.get("model")]


def judge_models(report: Mapping[str, Any]) -> list[str]:
    """Every model a report's cost names as its judge."""
    return sorted({str(row["model"]) for row in _judge_rows(report)})


def judge_effort(report: Mapping[str, Any], model: str) -> str:
    """The effort ``model`` reasoned at as a report's judge."""
    efforts = {str(row.get("reasoning_effort") or NO_REASONING)
               for row in _judge_rows(report) if row["model"] == model}
    if len(efforts) > 1:
        raise RefusedValue(f"the report names {model} as its judge at several reasoning efforts")
    return efforts.pop() if efforts else NO_REASONING


def judges(report: Mapping[str, Any]) -> list[str]:
    """Every judge a report's cost names, each by :func:`judge_name`. A row
    that records no effort is a judge that did not reason."""
    return sorted({judge_name(str(row["model"]),
                              str(row.get("reasoning_effort") or NO_REASONING))
                   for row in _judge_rows(report)})


def judge_named_by(report: Mapping[str, Any] | None) -> str:
    """Whose judging pass stands as the run's: the one judge the report
    beside its episodes names, by :func:`judge_name`. Empty where no report
    stands there yet, so the judging pass that follows is the run's own."""
    named = judges(report or {})
    if len(named) > 1:
        raise RefusedValue("the report names several judges, so the run has no single judge")
    return named[0] if named else ""


#: What a judge configuration is: the judge, by its model and the effort it reasons at; the
#: protocol it was asked under; and ``selection``, the id of the selection whose
#: pairs alone it asked, and null where it asked what code left to it. One entry of the
#: figures beside a package measures the reports judged under one judge configuration.
SETUP = ("judge_model", "judge_reasoning_effort", "prompt_version", "sample")


def setup(judge_model: str, judge_reasoning_effort: str, judge_protocol: str, *,
          selection: str | None = None) -> dict[str, Any]:
    """A judge configuration from its parts."""
    return {"judge_model": judge_model, "judge_reasoning_effort": judge_reasoning_effort,
            "prompt_version": judge_protocol, "sample": selection}


def setup_of(report: Mapping[str, Any]) -> dict[str, Any]:
    """The judge configuration a report was judged under: the one judge its cost names,
    its protocol and the pairs it says it chose."""
    models = judge_models(report)
    if len(models) != 1:
        raise RefusedValue("the report names " + ("no judge" if not models
                                                else f"several judges, {models}"))
    return setup(models[0], judge_effort(report, models[0]), str(report.get("prompt_version")),
                 selection=report.get("sample"))


def setup_key(entry: Mapping[str, Any]) -> tuple[Any, ...]:
    """What tells one judge configuration's entry from another's: its fields of
    :data:`SETUP`, in order."""
    return tuple(entry.get(field) for field in SETUP)


def reader_name(held: Mapping[str, Any]) -> str:
    """Who a judge configuration's answers are by, as the table of readings names them: the
    judge. The pairs it was asked are no part of who read."""
    def named(model: str, effort: str) -> str:
        return model if effort == NO_REASONING else f"{model} at {effort}"

    return named(str(held["judge_model"]), str(held["judge_reasoning_effort"]))
