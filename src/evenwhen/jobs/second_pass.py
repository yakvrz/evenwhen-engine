"""The second pass: the judge's flags read again by another model, on the
same prompts, after a run or a judging pass."""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.observer import Message, Observer
from evenwhen.core.refusal import cli_text_of
from evenwhen.core.report_format import counted
from evenwhen.episodes.deadline import Cancelled
from evenwhen.evaluation import (
    judge_setup,
    judged_pairs,
    readings,
    results,
    second_passes,
    selections,
)
from evenwhen.evaluation.estimate_request import (
    conversations_put,
    judged_rows_of,
    judging_to_estimate,
)
from evenwhen.evaluation.judging_stopped import DeadlinePassed
from evenwhen.jobs.judging_pass import PassSetup, judging_pass
from evenwhen.jobs.models import JudgingModels, as_the_second_pass, priced_judges
from evenwhen.package.loaded import Package
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage


def the_second_pass(setup: PassSetup, package: Package, run_path: Path, report_name: str,
                    deadline_seconds: float) -> dict[str, Any]:
    """The run's second pass, by the model ``setup`` names for it, over every flag a model
    decided in the report ``report_name``, each asked on its own page, with the table of answers,
    the selection and the report at the run's directory, its lock held. Where it does not finish it
    warns, the flags it did not read stand
    as not re-read, and it fails nothing: the run's own report stands whatever this comes to. What
    it came to, said and as a mapping for the job's summary. ``deadline_seconds`` is the limit
    its deadline was set at."""
    annotator = judge_setup.reader_name(judge_setup.setup(
        setup.settings.second_pass_model, setup.settings.second_pass_reasoning_effort,
        PROTOCOL_VERSION))
    try:
        return _flags_re_read(setup, package, run_path, report_name, annotator, deadline_seconds)
    except Exception as failed:
        why, cli_why = str(failed).rstrip("."), cli_text_of(failed).rstrip(".")
        stopped = f"warning: the second pass by {annotator} stopped before it finished:"
        kept = "The run's flags stay as not re-read, and count."
        setup.observer.status(f"{stopped} {why}. {kept}", quotes=True,
                              cli_statement=f"{stopped} {cli_why}. {kept}")
        return {"annotator": annotator, "state": "stopped", "why": cli_why}


def _flags_re_read(setup: PassSetup, package: Package, run_path: Path, report_name: str,
                   annotator: str, deadline_seconds: float) -> dict[str, Any]:
    """What :func:`the_second_pass` does, and what it came to, by ``annotator``."""
    observer = setup.observer
    table = run_path / run_artifacts.READINGS
    report = judged_pairs.whole_report(run_path / report_name)
    selection = second_passes.second_pass_selection(package, run_path, report, annotator)
    if not selections.drawn_pairs(selection):
        observer.status(f"second pass: the run has no flags from the LLM judge, so {annotator} "
                        "has nothing to re-read.", quotes=False)
        return {"annotator": annotator, "state": "nothing to re-read", "flags": 0}
    selections.record_selection(table, selection)
    state, why, finished = _asked_of_the_annotator(
        dataclasses.replace(setup, settings=as_the_second_pass(setup.settings), only=None),
        package, run_path, selection, table, deadline_seconds)
    # The run's report and the pass's own are rendered again now that the pass's answers are in
    # the table: what counts as a flag, and what the pass kept and dropped.
    files = run_artifacts.report_files(run_path)
    rendered = {next(name for name, path in files.items() if path == written): written
                for written in (results.rewrite_markdown(run_path, one) for one in
                                (report_name, *([finished["artifacts"]["report"]]
                                                if finished is not None else [])))}
    lineage.record_artifacts(run_path, {"readings": table, "selections":
                                        run_path / run_artifacts.SELECTIONS, **rendered},
                             rewritten=tuple(rendered))
    answers = second_passes.second_pass_answers([run_path], annotator, report)
    came_to = readings.read_again_counts([readings.reader_came_to(pair, answers) for pair
                                          in judged_pairs.judged_pairs(run_path, report)])
    confirmed, rejected, not_read = (came_to[readings.FLAG_KEPT], came_to[readings.FLAG_NOT_KEPT],
                                     came_to[readings.FLAG_NOT_READ])
    flags = confirmed + rejected + not_read
    if state == "finished":
        observer.status(f"second pass: of the {counted(flags, 'flag')} from the LLM judge, "
                        f"{annotator} confirmed {confirmed}, rejected {rejected} and did not "
                        f"re-read {not_read}.", quotes=False)
    elif why is not None:
        _say_it_did_not_finish(observer, annotator, why, (confirmed, rejected, not_read))
    return {"annotator": annotator, "state": state, "flags": flags, "confirmed": confirmed,
            "rejected": rejected, "not_re_read": not_read, "sample": selection["id"],
            **({"report": finished["artifacts"]["report"],
                **({"usd": finished["cost"]["usd"]} if "usd" in finished["cost"] else {})}
               if finished is not None else {}),
            **({"why": why.cli_text} if why is not None else {})}


def _say_it_did_not_finish(observer: Observer, annotator: str, why: Message,
                           came_to: tuple[int, int, int]) -> None:
    """Warn that the second pass by ``annotator`` stopped, ``why``, with what it ``came_to``: how
    many flags it confirmed, rejected and did not re-read."""
    confirmed, rejected, not_read = came_to
    flags = counted(confirmed + rejected + not_read, "flag")

    def said(reason: str) -> str:
        return (f"warning: the second pass by {annotator} stopped before it finished: {reason}. "
                f"Of the run's {flags} from the LLM judge, it confirmed {confirmed} and rejected "
                f"{rejected}, and the other {not_read} stay as not re-read, and count. Judging the "
                "run again pays only for prompts not answered yet.")
    observer.status(said(why.statement), quotes=True, cli_statement=said(why.cli_text))


def _asked_of_the_annotator(asked: PassSetup, package: Package, run_path: Path,
                            selection: Mapping[str, Any], table: Path, deadline_seconds: float
                            ) -> tuple[str, Message | None, Mapping[str, Any] | None]:
    """The pairs of ``selection`` asked of the second pass's model, set up as ``asked``, priced
    now they are known, its answers recorded in ``table``; what stops it leaves what it answered
    recorded. How it went, ``finished`` or ``stopped``, why where it did not finish, and the
    judging's result where it did."""
    try:
        drawn = selections.drawn_in_run(selection, package, run_path)
        if not drawn:
            return "finished", None, None
        chosen = tuple(one for one in package.requirements
                       if any(one.name == name for _, name in drawn))
        judged_rows = judged_rows_of(package, run_path)
        estimate = asked.services.estimates(asked.recorded_runs, run_path).judging(
            judging_to_estimate(
            package.as_json(), run_path,
            conversations_put(package, judged_rows, chosen, drawn),
            priced_judges(asked.settings, JudgingModels(asked.settings.judge_model)),
            at_once=asked.at_once))
        return "finished", None, judging_pass(
            asked, package, run_path, JudgingModels(asked.settings.judge_model), estimate,
            selection, readings=table, judged_rows=judged_rows)
    except DeadlinePassed:
        return "stopped", Message(f"the {deadline_seconds:g}s deadline passed"), None
    except Cancelled as cancelled:
        return "stopped", Message(f"the run stopped: {cancelled.reason}"), None
    except Exception as failed:
        return "stopped", Message(str(failed).rstrip("."),
                                  cli_statement=cli_text_of(failed).rstrip(".")), None
