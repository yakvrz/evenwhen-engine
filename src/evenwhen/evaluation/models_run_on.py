"""The models a run ran on, stage by stage, as ``show`` and the report's run details name them: the
simulated user, as the run's lineage records it; the judge, the brief check and the audio judge, as
the report's cost names those that answered; and the second pass, each the run's directory holds.
Each is named by its model and the effort it reasoned at.

Runs played or judged on different models are refused before anything combines them
(`evaluation/versions.py`); two reports of one run judged on different models are read side by
side, and the comparison says first which stages differ (:func:`models_differ`)."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import BRIEF_CHECK_STAGE, HEARING_STAGE, JUDGE_STAGE, NO_REASONING
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.second_passes import second_pass_selections
from evenwhen.evaluation.selections import ANNOTATOR

#: The judging stages a report's cost names, as a line names each, in the order it names them.
_JUDGING = {JUDGE_STAGE: "judge", BRIEF_CHECK_STAGE: "brief check", HEARING_STAGE: "audio judge"}


def named(model: str, effort: str | None) -> str:
    """A model and the effort it reasoned at, as a line names them."""
    return model if (effort or NO_REASONING) == NO_REASONING else f"{model} at {effort}"


def simulated_user_of(lineage: Mapping[str, Any]) -> str | None:
    """The model the simulated user ran on, as the run's ``lineage`` records it; None where it
    records none."""
    counterpart = (lineage.get("config") or {}).get("counterpart") or {}
    if not counterpart.get("model"):
        return None
    return named(str(counterpart["model"]),
                 (counterpart.get("provider") or {}).get("reasoning_effort"))


def models_run_on(run: Path, lineage: Mapping[str, Any],
                  report: Mapping[str, Any] | None) -> list[dict[str, str]]:
    """Each stage the run at ``run`` ran a model on and that model, the run's ``lineage`` and
    its ``report`` read, None where it has none: the simulated user, each judging stage whose
    model answered a call, the judge also where code decided every rule, and the second pass."""
    held = [("simulated user", simulated_user_of(lineage))]
    rows = ((report or {}).get("cost") or {}).get("models") or ()
    for stage, said in _JUDGING.items():
        answered = sorted({named(str(row["model"]), row.get("reasoning_effort"))
                           for row in rows if row.get("stage") == stage and row.get("model")
                           and (row.get("calls") or stage == JUDGE_STAGE)})
        held.append((said, " and ".join(answered) or None))
    passes = sorted({one["chosen"][ANNOTATOR] for one in second_pass_selections(run)})
    held.append(("second pass", " and ".join(passes) or None))
    return [{"stage": stage, "model": model} for stage, model in held if model is not None]


def models_differ(left: Mapping[str, Any], right: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each stage whose model the reports ``left`` and ``right`` name differently, the judge and
    the audio judge, with each side's model and the effort it reasoned at."""
    def judged_on(report: Mapping[str, Any], stage: str) -> str | None:
        return " and ".join(sorted({
            judge_name(str(row["model"]), str(row.get("reasoning_effort") or NO_REASONING))
            for row in (report.get("cost") or {}).get("models") or ()
            if row.get("stage") == stage and row.get("model")})) or None

    return [{"stage": said, "left": judged_on(left, stage), "right": judged_on(right, stage)}
            for stage, said in _JUDGING.items() if stage != BRIEF_CHECK_STAGE
            and judged_on(left, stage) != judged_on(right, stage)]
