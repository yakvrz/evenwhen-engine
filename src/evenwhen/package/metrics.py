"""Quality metrics: numbers about how each conversation went, worked out by code with no model and
reported as distributions. None is held to a threshold, and none changes a flag or an outcome.

**Where they come from.** A package declares its own in ``metrics.py``, each a ``@metric`` function
that reads the conversation and returns a number, or None where it doesn't apply
(`authoring/words.py`). They run on chat and on calls alike. A spoken conversation also has the
built-in metrics of `package/speech_measures.py`. Those aren't written as ``@metric`` functions:
they read the recording and the session transcripts, which the words a package is written in don't
reach, and many of them share one pass over the audio. From here on the two are one thing: a report
holds each conversation's values under ``metrics``, a value None where the metric doesn't apply
(:func:`measured`), and each metric pooled over the conversations (:func:`pooled`).

**A fault.** A metric's function that raises, or returns anything but a number or None, is a fault
in the package's code. Its value on that conversation is None, the conversation holds the fault
under ``metric_faults``, and the run goes on. Nothing else in the report reads either, so no flag,
outcome or charge rests on a metric.

**Pooled**, each metric is its mean, median, 90th percentile and maximum over the conversations it
applies to, a list metric's over every item of each: over the run, by scenario and by manner.
:func:`section` writes them as a section of Markdown.
"""
from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.report_format import counted
from evenwhen.package.call_record import measured_in
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Fault
from evenwhen.package.speech_figures import FIGURES, LISTS, deciles

#: The built-in metrics by name, with the unit each is reported in.
_BUILT_IN = dict(FIGURES)


def measured(row: Mapping[str, Any], snapshots: Sequence[Any], package: Any,
             run: str | Path, recorded: Recorded | None = None) -> dict[str, Any]:
    """What a report holds of one conversation's metrics, ``row`` its row and ``snapshots`` its
    snapshots in the run at ``run``: its values by name, ``metrics``, the package's, as its host
    read them, and, on a spoken conversation, the built-in ones; and, where a metric's function
    faulted, each fault, ``metric_faults``. Neither where there is nothing to hold. ``recorded``
    is the conversation as the package already built it
    (:meth:`~evenwhen.package.loaded.Package.recorded`), where it has."""
    values: dict[str, Any] = {}
    faults = []
    if package.metrics:
        read = (recorded if recorded is not None
                else package.recorded(row, snapshots, Path(run))).reads.of(()).metrics
        for one in package.metrics:
            found = read[one.name]
            if isinstance(found, Fault):
                faults.append({"metric": one.name, "error": found.error, "where": found.where})
                found = None
            values[one.name] = found
    if row.get("speech"):
        values.update(measured_in(Path(run), row["speech"]))
    return {**({"metrics": values} if values else {}),
            **({"metric_faults": faults} if faults else {})}


def declared(package: Any) -> list[tuple[str, str]]:
    """Every metric a run of ``package`` can report, by name with its unit, in the order a report
    gives them: the package's, then the built-in ones."""
    return [*((one.name, one.unit) for one in package.metrics), *FIGURES]


def pooled(episodes: Sequence[Mapping[str, Any]], *, units: Sequence[tuple[str, str]],
           scenarios: Sequence[str], manners: Sequence[str]) -> dict[str, Any]:
    """Each of the metrics ``units`` names that the ``episodes`` hold, over those that hold any,
    each ``{"scenario", "manner", "metrics"}``: over all of them, then by scenario, and by manner
    where they drew one, each group in the order ``scenarios`` and ``manners`` give, then in the
    order the episodes hold any other. Each figure is ``{"metric", "unit", "conversations",
    "mean", "median", "p90", "max"}``, ``conversations`` how many it applies to, a list's with
    ``items``, how many it pools; each None where it applies to none. ``faults`` groups what the
    conversations hold of a metric's function that faulted, where any did."""
    held = [one for one in episodes if "metrics" in one]
    held_names = {name for one in held for name in one["metrics"]}
    reported = [(name, unit) for name, unit in units if name.split(".")[0] in held_names]

    def grouped(key: str, order: Sequence[str]) -> list[dict[str, Any]]:
        drawn = [one[key] for one in held if one[key] is not None]
        named = [one for one in order if one in drawn]
        named += [one for one in dict.fromkeys(drawn) if one not in named]
        return [{key: name, **_over([one for one in held if one[key] == name], reported)}
                for name in named]

    faults: dict[tuple[str, str, str], int] = {}
    for one in episodes:
        for fault in one.get("metric_faults") or ():
            at = (fault["metric"], fault["where"], fault["error"])
            faults[at] = faults.get(at, 0) + 1
    return {**_over(held, reported),
            **({"faults": [{"metric": metric, "where": where, "error": error,
                            "conversations": times}
                           for (metric, where, error), times in faults.items()]}
               if faults else {}),
            "by_scenario": grouped("scenario", scenarios),
            **({"by_manner": grouped("manner", manners)}
               if any(one["manner"] is not None for one in held) else {})}


def _over(episodes: Sequence[Mapping[str, Any]],
          reported: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """How many of ``episodes`` there are, and each metric ``reported`` over them."""
    figures = []
    for name, unit in reported:
        applies = [value for one in episodes
                   if (value := measure(one["metrics"], name)) is not None]
        values = [item for one in applies for item in one] if name in LISTS else applies
        figures.append({"metric": name, "unit": unit, "conversations": len(applies),
                        **({"items": len(values)} if name in LISTS else {}),
                        **_spread(values, 3 if _coarse(name) else 6)})
    return {"conversations": len(episodes), "figures": figures}


def _coarse(name: str) -> bool:
    """Whether a metric's figures are rounded to three places, as a built-in one's are unless it
    is a share of samples; a package's metric keeps six, since its scale isn't known."""
    return name in _BUILT_IN and not name.startswith("clipping.")


def _spread(values: Sequence[float], places: int) -> dict[str, Any]:
    if not values:
        return {"mean": None, "median": None, "p90": None, "max": None}
    return {"mean": round(statistics.fmean(values), places),
            "median": round(statistics.median(values), places),
            "p90": round(deciles(values)[-1], places), "max": max(values)}


def measure(measures: Mapping[str, Any], name: str) -> Any:
    """The value of the metric ``name`` in a conversation's metrics, by its path; None where any
    step of it is, or where the conversation doesn't hold it, as a written conversation holds no
    built-in metric of a call."""
    held: Any = measures
    for step in name.split("."):
        if held is None:
            return None
        held = held.get(step)
    return held


def unit_of(figure: Mapping[str, Any]) -> str:
    """A figure's unit: as it says, or, in a report of a schema whose figures name none, the
    built-in metric's."""
    return str(figure.get("unit", _BUILT_IN.get(figure["metric"], "")))


def section(found: Mapping[str, Any]) -> list[str]:
    """The Markdown section of what :func:`pooled` found: each metric over the run, then by
    scenario and by manner, a table each."""
    lines = ["## Quality metrics", "", said_of(found), "", *_table(found["figures"]), ""]
    if found.get("faults"):
        lines += [FAULTS_SAID, "", "| Metric | Where | Error | Conversations |",
                  "| --- | --- | --- | ---: |"]
        lines += [f"| `{one['metric']}` | `{one['where']}` | {one['error']} | "
                  f"{one['conversations']} |" for one in found["faults"]]
        lines.append("")
    for key, heading in (("scenario", "By scenario"), ("manner", "By manner")):
        if f"by_{key}" not in found:
            continue
        lines += [f"### {heading}", ""]
        for group in found[f"by_{key}"]:
            lines += [f"#### {' '.join(str(group[key]).split())}", "",
                      *_table(group["figures"]), ""]
    return lines


def said_of(found: Mapping[str, Any]) -> str:
    """What a section says of its figures: where they come from and how to read them."""
    call = any(one["metric"] in _BUILT_IN for one in found["figures"])
    return ("Code worked these out from each conversation's record"
            + (", and from a call's recording and transcripts" if call else "")
            + ", with no model. Each figure is over the conversations the metric applies to"
            + (", and over every item of each for a metric with several values per conversation"
               if call else "")
            + ". None is held to a threshold, and none changes a flag.")


#: What a section says of a metric whose function faulted.
FAULTS_SAID = ("A metric's code raised an error on these conversations, so they aren't in its "
               "figures. Flags aren't affected.")


def _table(figures: Sequence[Mapping[str, Any]]) -> list[str]:
    """One table of figures, a row each."""
    rows = ["| Metric | Unit | Mean | Median | 90th percentile | Maximum | Conversations | Items |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, unit, *shown in figure_rows(figures):
        rows.append(f"| `{name}` | {unit} | " + " | ".join(shown) + " |")
    return rows


def figure_rows(figures: Sequence[Mapping[str, Any]]) -> list[list[str]]:
    """Each figure as a table shows it: its metric and unit, its mean, median, 90th percentile and
    maximum, how many conversations it is over, and, of a list, how many items."""
    return [[one["metric"], unit_of(one),
             *(shown_figure(one.get(key)) for key in ("mean", "median", "p90", "max")),
             str(one["conversations"]), str(one.get("items", ""))] for one in figures]


def shown_figure(value: float | None) -> str:
    """One figure as a table shows it: to three places, or six below 1, with no trailing zero,
    and a dash where it has nothing to pool: no conversation it applies to, or, for a list, no
    item."""
    if value is None:
        return "—"
    if isinstance(value, int):
        return str(value)
    return f"{value:.{3 if abs(value) >= 1 else 6}f}".rstrip("0").rstrip(".")


def faults_counted(found: Mapping[str, Any] | None) -> str:
    """How many metrics faulted, as a sentence's subject; empty where none did."""
    names = {one["metric"] for one in (found or {}).get("faults") or ()}
    return counted(len(names), "metric") if names else ""
