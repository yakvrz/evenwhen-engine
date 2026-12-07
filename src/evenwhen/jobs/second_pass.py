"""The second pass: the judge's flags read again by another model, on the
same prompts, after a run or a judging pass."""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.command_line import spelled
from evenwhen.core.contracts import EXPERIMENTAL, label_file
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.observer import Message, Observer
from evenwhen.core.price_limit import PriceLimitReached
from evenwhen.core.refusal import cli_text_of
from evenwhen.core.report_format import counted, dollars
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
from evenwhen.evaluation.judging_stopped import DeadlinePassed, SpendReached
from evenwhen.jobs.judging_pass import PassSetup, judging_pass
from evenwhen.jobs.models import (
    JudgingModels,
    as_the_second_pass,
    priced_judges,
    the_hearing_model,
)
from evenwhen.jobs.play_stops import what_it_needs
from evenwhen.jobs.run_price import charged_by
from evenwhen.package.loaded import Package
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage


def the_second_pass(setup: PassSetup, package: Package, run_path: Path, report_name: str,
                    deadline_seconds: float) -> dict[str, Any]:
    """The run's second pass, by the model ``setup`` names for it, over every flag a model
    decided in the report ``report_name``: what ``label --flags`` chooses, asked as ``judge
    --sample`` asks it, with the table of answers, the samples and the report at the run's
    directory, its lock held. Where it does not finish it warns, the flags it did not read stand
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


def _in_all(run_path: Path, finished: Mapping[str, Any]) -> float:
    """What the run has cost in all, as the report of its second pass, ``finished``, states
    it; nothing where it states nothing charged."""
    path = run_path / finished["artifacts"]["report"]
    written = load_json_object(path, str(path))
    return float((written.get("charged") or {}).get("in_all_usd") or 0.0)


def _flags_re_read(setup: PassSetup, package: Package, run_path: Path, report_name: str,
                   annotator: str, deadline_seconds: float) -> dict[str, Any]:
    """What :func:`the_second_pass` does, and what it came to, by ``annotator``."""
    observer = setup.observer
    table = label_file(run_path, run_artifacts.READINGS)
    report = judged_pairs.whole_report(run_path / report_name)
    selection = second_passes.second_pass_selection(package, run_path, report, annotator)
    if not selections.drawn_pairs(selection):
        observer.status(f"second pass: the run has no flags from the LLM judge, so {annotator} "
                        "has nothing to re-read.", quotes=False)
        return {"annotator": annotator, "state": "nothing to re-read", "flags": 0}
    selections.record_selection(table, selection)
    state, why, finished = _asked_of_the_annotator(
        dataclasses.replace(setup, settings=as_the_second_pass(setup.settings),
                            records=dataclasses.replace(setup.records, readings=table),
                            only=None, sample=selection["id"]),
        package, run_path, selection, deadline_seconds)
    # The run's report states what the run has cost in all, this pass included; it and the
    # pass's own are rendered again now that the pass's answers are in the table: what counts as
    # a flag, and what the pass kept and dropped.
    totalled = (results.with_the_total(run_path, report_name, _in_all(run_path, finished))
                if finished is not None else None)
    files = run_artifacts.report_files(run_path)
    rendered = {next(name for name, path in files.items() if path == written): written
                for written in (*([totalled] if totalled is not None else []),
                                *(results.rewrite_markdown(run_path, one) for one in
                                  (report_name, *([finished["artifacts"]["report"]]
                                                  if finished is not None else []))))}
    lineage.record_artifacts(run_path, {"readings": table, "selections":
                                        label_file(run_path, run_artifacts.SELECTIONS),
                                        **rendered},
                             rewritten=tuple(rendered))
    answers = second_passes.second_pass_answers([run_path], annotator, report)
    came_to = readings.read_again_counts([readings.reader_came_to(pair, answers) for pair
                                          in judged_pairs.judged_pairs(run_path, report)
                                          if pair.row.get(EXPERIMENTAL) is not True])
    confirmed, rejected, not_read = (came_to[readings.FLAG_KEPT], came_to[readings.FLAG_NOT_KEPT],
                                     came_to[readings.FLAG_NOT_READ])
    flags = confirmed + rejected + not_read
    if state == "finished":
        observer.status(f"second pass: of the {counted(flags, 'flag')} from the LLM judge, "
                        f"{annotator} confirmed {confirmed}, rejected {rejected} and did not "
                        f"re-read {not_read}.", quotes=False)
    elif why is not None:
        _say_it_did_not_finish(observer, annotator, state, why, (confirmed, rejected, not_read))
    return {"annotator": annotator, "state": state, "flags": flags, "confirmed": confirmed,
            "rejected": rejected, "not_re_read": not_read, "sample": selection["id"],
            **({"report": finished["artifacts"]["report"], "charged_usd": charged_by(finished),
                **({"usd": finished["cost"]["usd"]} if "usd" in finished["cost"] else {})}
               if finished is not None else {}),
            **({"why": why.cli_text} if why is not None else {})}


def _say_it_did_not_finish(observer: Observer, annotator: str, state: str, why: Message,
                           came_to: tuple[int, int, int]) -> None:
    """Warn that the second pass by ``annotator`` was left out or stopped, ``why``, with what it
    ``came_to``: how many flags it confirmed, rejected and did not re-read."""
    confirmed, rejected, not_read = came_to
    flags = counted(confirmed + rejected + not_read, "flag")

    def said(reason: str) -> str:
        if state == "left out":
            return (f"warning: the second pass by {annotator} is left out, and no model was "
                    f"called: {reason}. The run's {flags} from the LLM judge stay as not re-read, "
                    "and count. Judging the run again with")
        return (f"warning: the second pass by {annotator} stopped before it finished: {reason}. "
                f"Of the run's {flags} from the LLM judge, it confirmed {confirmed} and rejected "
                f"{rejected}, and the other {not_read} stay as not re-read, and count. Judging the "
                "run again with")
    pays = ("and a larger budget pays only for the second pass." if state == "left out"
            else "pays only for prompts not answered yet.")
    option = spelled(["--second-pass-model", annotator.partition(" at ")[0]])[:1]
    observer.status(f"{said(why.statement)} a second pass {pays}", quotes=True,
                    advice=f" {option[0] if option else 'a second pass'} {pays}",
                    cli_statement=said(why.cli_text))


def _asked_of_the_annotator(asked: PassSetup, package: Package, run_path: Path,
                            selection: Mapping[str, Any], deadline_seconds: float
                            ) -> tuple[str, Message | None, Mapping[str, Any] | None]:
    """The pairs of ``selection`` asked of the second pass's model, set up as ``asked``, priced
    now they are known and reserved under the run's budget. Where that would not fit no model is
    asked; what stops it after that leaves what it answered recorded. How it went, ``finished``,
    ``left out`` or ``stopped``, why where it did not finish, and the judging's result where it
    did."""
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
            asked.rates, at_once=asked.at_once, held=False))
        standing = asked.grants.standing_of(asked.grant, run_path, estimate,
                                            what="the second pass", afresh=False)
        if standing is not None and not standing[0]["fits"]:
            return "left out", Message(f"it reserves ${standing[0]['reserves_usd']:.4f}, and the "
                                       f"budget has ${standing[0]['left_usd']:.4f} left"), None
        return "finished", None, judging_pass(
            asked, package, run_path,
            JudgingModels(asked.settings.judge_model,
                          hearing=the_hearing_model(asked.settings, chosen)),
            estimate, selection, what="the second pass", second_pass=True,
            judged_rows=judged_rows)
    except DeadlinePassed:
        return "stopped", Message(f"the {deadline_seconds:g}s deadline passed"), None
    except Cancelled as cancelled:
        return "stopped", Message(f"the run stopped: {cancelled.reason}"), None
    except PriceLimitReached as limited:
        over, needs = "the next prompt would take what the run is charged over its", what_it_needs(
            limited)
        return "stopped", Message(f"{over} {dollars(limited.limit_usd)} limit{needs}",
                                  cli_statement=f"{over} ${limited.limit_usd:.2f} limit{needs}"
                                  ), None
    except SpendReached as reached:
        return "stopped", Message(f"the next prompt would take it past the "
                                  f"${reached.args[0]:.4f} its budget had left"), None
    except Exception as failed:
        return "stopped", Message(str(failed).rstrip("."),
                                  cli_statement=cli_text_of(failed).rstrip(".")), None
