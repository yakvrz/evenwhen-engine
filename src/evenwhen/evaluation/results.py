"""The results report of a run: what a customer reads after a run, as ``report.md`` beside every
judged run and as ``report.html`` from ``evenwhen report``.

Everything the report says is assembled here once, as a
:class:`~evenwhen.evaluation.document.Document` that both files are rendered from. The order is the
order of a technical report: run details, a summary, an interpretation where one is given, the
results, what was not tested or could not be decided, how far to trust the flags, limitations and an
appendix. No rule is given a score, and the report never says whether a version is ready to ship:
what the customer ships is theirs to decide.

A run with no report is shown as played, its conversations alone. Nothing here calls a model or
writes into a run but ``report.md``.

**A customer's copy** (:class:`~evenwhen.runs.withheld.CustomerCopy`) is assembled from a
:class:`~evenwhen.evaluation.results_run.Run` read as one, which states no model cost and names no
form of a command; every text it holds then names each run and package as the copy names them,
before it is rendered."""
from __future__ import annotations

import dataclasses
import shlex
from collections.abc import Callable, Mapping, Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import NO_REASONING, report_as_current
from evenwhen.core.data import read_jsonl, write_json
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.refusal import RefusedValue
from evenwhen.episodes.planned import load_planned
from evenwhen.episodes.reported_system import system_under_test
from evenwhen.evaluation import readings
from evenwhen.evaluation.document import (
    Abstract,
    Code,
    Document,
    Fields,
    Heading,
    Para,
    Said,
    Strong,
    to_html,
    to_markdown,
)
from evenwhen.evaluation.results_appendix import (
    AUDIO,
    every_conversation,
    every_rule,
    reproduce,
    transcripts,
)
from evenwhen.evaluation.results_figures import measured
from evenwhen.evaluation.results_format import Labels
from evenwhen.evaluation.results_head import (
    agent_name,
    agent_said,
    byline,
    interpretation_section,
    run_details,
    summary,
)
from evenwhen.evaluation.results_limits import limitations, not_played_table, trust, undecided
from evenwhen.evaluation.results_overall import quality_metrics, results
from evenwhen.evaluation.results_run import Run, Version, read_run, rows_of, second_pass_held
from evenwhen.evaluation.undecided import not_played
from evenwhen.package.call_record import call_record
from evenwhen.package.loaded import refuse_stale_snapshot
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import discovery
from evenwhen.runs.withheld import CustomerCopy

#: The page ``evenwhen report`` writes.
PAGE = "report.html"


def document(ran: Run, *, interpretation: tuple[str, str] | None = None) -> Document:
    """The whole report. ``interpretation`` is the Markdown given for it and where it came
    from."""
    labels = Labels()
    report = ran.report
    return _as_given(ran.customer, Document(
        title=(f"Second pass of the evaluation of {agent_name(report)}"
               if ran.second_pass is not None else f"Evaluation of {agent_name(report)}"),
        byline=byline(report),
        generator="evenwhen report" if ran.customer is None else "Evenwhen",
        blocks=[run_details(ran), summary(ran),
                *(interpretation_section(*interpretation, labels) if interpretation else []),
                *results(ran, labels), *undecided(ran, labels), *trust(ran, labels),
                *limitations(ran, labels),
                Heading(2, "Appendix"), every_rule(ran), every_conversation(ran),
                transcripts(ran), reproduce(ran)]))


def _not_judged_document(run: Path, held: Mapping[str, Any], rows: Sequence[Mapping[str, Any]],
                         snapshot: Mapping[str, Any], package_name: str,
                         customer: CustomerCopy | None) -> Document:
    """The page of a run that was played and not judged: its conversations alone, and, unless
    for a ``customer``, the command that judges them."""
    report = {"package_name": package_name, "requirements": [], "conversations": [],
              "not_decided": [],
              "cost": {}, "run": {"run_id": held.get("run_id")},
              "system_under_test": system_under_test(rows)}
    ran = Run(run, report, held, rows, Version([], {}), [], None, (), customer=customer)
    version = ((held.get("config") or {}).get("agent") or {}).get("agent_version")
    package = (held.get("package") or {}).get("path") or "<package>"
    rules = len(snapshot.get("requirements") or ())
    failed = (list(read_jsonl(run / run_artifacts.FAILED_TO_RUN))
              if (run / run_artifacts.FAILED_TO_RUN).is_file() else [])
    unplayed = not_played(load_planned(run / run_artifacts.PLANNED_EPISODES), rows,
                          held.get("receipt") or {}, failed)
    labels = Labels()
    return _as_given(customer, Document(
        title=f"Evaluation of {agent_name(report)}", byline="Evenwhen · played, not judged",
        generator="evenwhen report" if customer is None else "Evenwhen",
        blocks=[
            Fields("Run details", [
                ("Agent", agent_said(report)),
                ("Version tested", [Code(str(version))] if version else "Not named"),
                ("Conversations", f"{len(rows)}"), ("Rules", f"{rules}"),
                ("Run ID", [Code(str(held.get("run_id")))])]),
            Abstract([Para([Strong("Summary."), " This run hasn't been judged, so it has no "
                            "flags. ",
                            *((Code(f"evenwhen judge --package {shlex.quote(str(package))} --run "
                                    f"{shlex.quote(str(run))}"),
                               " judges these conversations.") if rows and customer is None
                              else () if rows
                              else ("No conversation was played, so there is nothing to judge.",)
                              )])]),
            *([Heading(2, "Conversations not played"), *not_played_table(unplayed, labels)]
              if unplayed else []),
            *quality_metrics(measured(run, rows, snapshot), labels),
            Heading(2, "Appendix"), every_conversation(ran), transcripts(ran)]))


def write_report(report: Mapping[str, Any], out_dir: str | Path, *, judge: str = "",
                 reasoning_effort: str = NO_REASONING,
                 selection: str | None = None) -> dict[str, str]:
    """A judged run's report, twice, side by side in its directory: all of it as JSON, and
    rendered to read.

    ``judge`` names the destination for a judging pass under another judge or package, or on pairs
    chosen: the pair is written beside the run's report under that model's name,
    ``reasoning_effort`` and ``selection``, and ``report.json`` is left as it stands. A run judged
    again under a stronger model, or at another effort, is two judging passes over one run, and a
    reader comparing them needs both."""
    out_path = Path(out_dir)
    report_name, rendered_name = (run_artifacts.beside_the_report(judge, reasoning_effort,
                                                                  selection=selection)
                                  if judge
                                  else (run_artifacts.REPORT, run_artifacts.REPORT_RENDERED))
    write_json(out_path / report_name, report)
    (out_path / rendered_name).write_text(rendered(out_path, report), encoding="utf-8")
    return {"report": report_name, "rendered": rendered_name}


def rendered(run: Path, report: Mapping[str, Any], *,
             customer: CustomerCopy | None = None) -> str:
    """A report as ``report.md`` holds it, read through the second pass the run's directory holds.
    A report of a second pass or a sample is itself that pass, and isn't read through one.
    With ``customer``, the customer's copy of it."""
    kept_by, answers, named = ((None, None, ()) if report.get("sample")
                               else second_pass_held(run, report))
    return to_markdown(document(read_run(run, report, kept_by=kept_by, answers=answers,
                                         annotators=named if kept_by is None else (),
                                         customer=customer)))


def _as_given(customer: CustomerCopy | None, page: Document) -> Document:
    """``page``, and of a customer's copy, with every text it holds naming each run and package
    as the copy names them."""
    if customer is None:
        return page
    return _named(page, customer.named)


def _named(value: Any, name: Callable[[str], str]) -> Any:
    """``value``, a document or a part of one, with ``name`` applied to each text it holds. A
    message keeps its marked stretches on the same words."""
    if isinstance(value, str):
        return name(value)
    if isinstance(value, Said):
        cuts = sorted({0, len(value.text), *(cut for start, end, _ in value.marks
                                             for cut in (start, end))})
        pieces = [name(value.text[start:end]) for start, end in pairwise(cuts)]
        moved = {cut: sum(len(piece) for piece in pieces[:at]) for at, cut in enumerate(cuts)}
        return dataclasses.replace(value, who=name(value.who), text="".join(pieces),
                                   marks=tuple((moved[start], moved[end], number)
                                               for start, end, number in value.marks))
    if isinstance(value, list | tuple):
        return type(value)(_named(one, name) for one in value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.replace(value, **{one.name: _named(getattr(value, one.name), name)
                                             for one in dataclasses.fields(value)})
    return value


def with_the_total(run: Path, report_name: str, in_all_usd: float) -> Path | None:
    """Where a pass after the one that wrote the run's report ``report_name`` has charged the
    run, that report's ``charged`` states what the run has cost in all, ``in_all_usd``, as its
    rendering says: the report written again. None where it states that already, or states
    nothing charged."""
    path = run / report_name
    report = dict(load_json_object(path, str(path)))
    charged = report.get("charged")
    if not isinstance(charged, Mapping) or float(charged["in_all_usd"]) >= in_all_usd:
        return None
    report["charged"] = {**charged, "in_all_usd": round(in_all_usd, 6)}
    write_json(path, report)
    return path


def rewrite_markdown(run: Path, report_name: str) -> Path:
    """Render a run's report again where its second pass has just added what counts as a flag."""
    report = report_as_current(load_json_object(run / report_name, str(run / report_name)))
    written_to = run / (run_artifacts.REPORT_RENDERED if report_name == run_artifacts.REPORT
                        else f"{Path(report_name).stem}.md")
    written_to.write_text(rendered(run, report), encoding="utf-8")
    return written_to


def write_page(run: Path, held: Mapping[str, Any], report: Mapping[str, Any] | None,
               out_dir: str | Path, *, kept_by: str | None = None,
               answers: readings.Answers | None = None,
               baseline: Sequence[tuple[str, Path, Mapping[str, Any]]] | None = None,
               baseline_at: str = "", interpretation: str | Path | None = None,
               customer: CustomerCopy | None = None) -> dict[str, Any]:
    """Write the page of a run into ``out_dir``, created where it's missing, overwriting an
    earlier page there and leaving anything else alone, and, of a spoken run, its recordings under
    ``audio/``; with ``customer``, the customer's copy of the page. What it wrote."""
    given = None
    if interpretation is not None:
        path = Path(interpretation)
        if not path.is_file():
            raise RefusedValue(f"the interpretation {path} is no file",
                               cli_statement=f"--interpretation names {path}, which is no file")
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            raise RefusedValue(f"the interpretation {path} is empty",
                               cli_statement=f"--interpretation names {path}, which is empty")
        given = (text, path.name)
    if report is None:
        if baseline is not None or given is not None:
            raise RefusedValue(f"{run} hasn't been judged, so it has no flags to compare or "
                               "interpret: judge the run first")
        rows = rows_of(run)
        snapshot_at = run / run_artifacts.PACKAGE_SNAPSHOT
        if not snapshot_at.is_file():
            raise RefusedValue(f"no {run_artifacts.PACKAGE_SNAPSHOT} at {run}: the run doesn't "
                               "record the package it played")
        snapshot = load_json_object(snapshot_at, str(snapshot_at))
        refuse_stale_snapshot(snapshot, snapshot_at)
        page = _not_judged_document(run, held, rows, snapshot, discovery.run_package_name(run),
                                    customer)
        flags = 0
    else:
        ran = read_run(run, report, kept_by=kept_by, answers=answers, baseline=baseline,
                       baseline_at=baseline_at, customer=customer)
        rows = ran.rows
        page = document(ran, interpretation=given)
        flags = ran.now.flags
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / PAGE).write_text(to_html(page), encoding="utf-8")
    recordings = []
    run_id = (report or {}).get("run", {}).get("run_id") or held.get("run_id")
    for row in rows:
        speech = row.get("speech")
        if not speech:
            continue
        (out / AUDIO).mkdir(exist_ok=True)
        path = out / AUDIO / f"{run_id}.{row['episode']}.wav"
        record, recorded_as = call_record(run)
        path.write_bytes(record.recording(recorded_as, speech["recordings"]))
        recordings.append(str(path))
    return {"page": str(out / PAGE), "conversations": len(rows), "flags": flags,
            "recordings": recordings}
