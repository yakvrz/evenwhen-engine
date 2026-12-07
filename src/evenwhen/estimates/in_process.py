"""The estimate (:class:`~evenwhen.evaluation.estimate_interface.Estimating`): the package
rebuilt from the JSON the request holds, with no host to run its code in, the judge's prompts
written here to count and size them, and the record of the package's runs read for what they
measured: the runs
recorded beneath the runs root, and the record of each run its run records find."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.estimates.pages import recorded_rows
from evenwhen.estimates.pass_estimate import pass_estimate, record_the_pass_estimate
from evenwhen.estimates.run_total import run_estimate
from evenwhen.evaluation.estimate_interface import (
    PRICED_IN_ONE_SESSION,
    JudgingToEstimate,
    RunToEstimate,
)
from evenwhen.evaluation.judge_in_process import pass_session
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.package.loaded import package_from_json


class InProcessEstimates:
    """The estimate, measured by the package's runs recorded beneath ``runs_root``, None for
    none, and by the record of each run ``records`` find."""

    def __init__(self, runs_root: Path | None, records: RunRecords) -> None:
        self.runs_root, self.records = runs_root, records

    def run(self, request: RunToEstimate) -> dict[str, Any]:
        return run_estimate(
            package_from_json(request.package), scenarios=request.scenarios,
            counterpart=request.counterpart, judges=request.judges,
            limits=(request.max_turns, request.max_call_seconds), synthetic=request.synthetic,
            runs_root=self.runs_root, transcriber=request.transcriber)

    def judging(self, request: JudgingToEstimate) -> dict[str, Any]:
        package = package_from_json(request.package)
        rows = recorded_rows(package, self.records.calls_of(request.run), request.conversations)
        return pass_estimate(package, self.records.of(request.run), rows, request.judges,
                             at_once=request.at_once, runs_root=self.runs_root,
                             played=request.played,
                             source=(self.records.of(request.carried_from)
                                     if request.carried_from is not None else None),
                             tried=request.tried)

    def passed(self, run: str, asked_in: str, estimate: Mapping[str, Any]) -> None:
        record_the_pass_estimate(self.records.of(run), estimate, {
            stage: pass_session(stage, run, asked_in) for _, stage in PRICED_IN_ONE_SESSION})
