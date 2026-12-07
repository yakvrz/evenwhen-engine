"""Two reports compared: what a judging changed from the report before it, and two runs side by
side, by requirement, by scenario and by quality metric."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import (
    READABLE_REPORT_SCHEMAS,
    REPORT_SCHEMA,
    SIDE_BY_SIDE_SCHEMA,
)
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.models_run_on import models_differ
from evenwhen.evaluation.report_readers import is_pending, refuse_partial
from evenwhen.package import metrics as quality_metrics


def changed_from(before: Mapping[str, Any], named: str,
                 episodes: Sequence[Mapping[str, Any]],
                 requirements: Collection[str]) -> dict[str, Any]:
    """What a judging changed from the report ``before``, the report
    ``named`` in the run: each outcome of the ``requirements`` on
    ``episodes`` that differs from its outcome on the same episode there,
    with what each side came to, who decided it and the flags it rests on.
    An outcome either side holds pending, and one the report before never
    reached, is no change. Whether a change is the package working or a
    reading reaching past its case is the reader's."""
    earlier = {(str(episode["conversation_id"]), row["requirement"]): row
               for episode in before.get("conversations") or ()
               for row in episode.get("requirements") or ()}
    outcomes = []
    for episode in episodes:
        for row in episode.get("requirements") or ():
            was = earlier.get((str(episode["conversation_id"]), row["requirement"]))
            if (row["requirement"] not in requirements or was is None or is_pending(was)
                    or is_pending(row) or _came_to(was) == _came_to(row)):
                continue
            outcomes.append({"requirement": row["requirement"],
                             "conversation_id": episode["conversation_id"],
                             "scenario": episode["scenario"], "before": _side_of(was),
                             "after": _side_of(row)})
    return {"from": named, "outcomes": outcomes}


def _came_to(row: Mapping[str, Any]) -> str:
    """What one requirement came to on one episode: its outcome, or a fault."""
    return row["outcome"] or "fault"


def _side_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """One side of a change: what the requirement came to, who decided it,
    why it did not come up, is ambiguous or can't tell, the fault, and its flags."""
    return {"outcome": row["outcome"],
            **({"decided_by": row["decided_by"]} if "decided_by" in row else {}),
            **({"reason": row["reason"]} if row.get("reason") else {}),
            **({"fault": row["fault"]} if row.get("fault") else {}),
            "flags": list(row.get("flags") or ())}


def compare_runs(left: Mapping[str, Any], right: Mapping[str, Any], *,
                 second_pass: Mapping[str, Any] | None = None,
                 experimental: Mapping[str, int] | None = None) -> dict[str, Any]:
    """Two runs side by side, by requirement and by scenario, ``second_pass`` naming the pass
    their flags were counted after, if any
    (:func:`~evenwhen.evaluation.comparison_text.flags_counted`), ``experimental`` how many
    flags from the audio judge each side holds, counted as can't tell, each stage whose model
    differs between the two (:func:`~evenwhen.evaluation.models_run_on.models_differ`), and, where
    either holds quality metrics, each figure over the run, None
    on a side that has none: what moved. No
    verdict on the movement — a comparison says what differs, and whether a
    difference is a regression is the reader's, with the two rendered reports
    open. A report of another schema, which has no roll-up to read, is refused
    by name, and so is a partial report."""
    for side, report in (("left", left), ("right", right)):
        if report.get("schema") not in READABLE_REPORT_SCHEMAS:
            raise RefusedValue(f"the {side} run's report is of schema {report.get('schema')!r}, "
                               f"and this comparison reads {REPORT_SCHEMA}")
        refuse_partial(report, f"the {side} run's report")

    def by(rows: Sequence[Mapping[str, Any]], key: str) -> dict[str, Mapping[str, Any]]:
        return {row[key]: row for row in rows}

    lr, rr = by(left["requirements"], "requirement"), by(right["requirements"], "requirement")
    lc, rc = by(left["scenarios"], "scenario"), by(right["scenarios"], "scenario")

    def tally(row: Mapping[str, Any] | None) -> dict[str, int] | None:
        return None if row is None else {**row["outcomes"], "system failed": row["system_failed"]}

    def figures(report: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
        return by((report.get("metrics") or {}).get("figures") or [], "metric")

    def side(report: Mapping[str, Any]) -> dict[str, Any]:
        mutant = report.get("mutant")
        return {"package_name": report["package_name"],
                "not_decided": len(report["not_decided"]),
                "mutant": None if mutant is None else {
                    field: mutant[field] for field in ("agent_version", "of", "breaks")},
                "run_summary": dict(report["run_summary"])}

    lm, rm = figures(left), figures(right)
    measured = {**lm, **rm}
    return {
        "schema": SIDE_BY_SIDE_SCHEMA,
        "models_differ": models_differ(left, right),
        "left": side(left),
        "right": side(right),
        "second_pass": None if second_pass is None else dict(second_pass),
        "experimental": dict(experimental or {"left": 0, "right": 0}),
        "requirements": [{"requirement": name, "left": tally(lr.get(name)),
                          "right": tally(rr.get(name))}
                         for name in sorted(set(lr) | set(rr))],
        "scenarios": [{"scenario": name,
                       "left": list(lc[name]["exercised"]) if name in lc else None,
                       "right": list(rc[name]["exercised"]) if name in rc else None}
                      for name in sorted(set(lc) | set(rc))],
        **({"metrics": [{"metric": name, "unit": quality_metrics.unit_of(measured[name]),
                         "left": lm.get(name), "right": rm.get(name)}
                        for name in [*lm, *(one for one in rm if one not in lm)]]}
           if measured else {}),
    }
