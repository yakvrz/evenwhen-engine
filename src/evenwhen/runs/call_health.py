"""Deterministic call health analysis over the per-stage call logs — the
`health` command: provider/transport health (retry pressure, truncation,
latency), never semantic run quality.

Every LLM-calling stage writes ``call_logs/<stage>.jsonl`` (see ``call_log.py``):
one row per attempt, carrying the provider envelope (``finish_reason``,
``network_attempts``, token counts, ``latency_ms``) joined with the stage's
validation ``status``. This module reads those logs — and nothing else — to
score the health of each stage along three families:

- **retry pressure**: how often work items needed more than one attempt, how many
  exhausted their validation cap, and how often the transport layer itself
  retried.
- **output instability**: the attempt-level rejection rate and the distribution
  of rejection reasons.
- **anomalies**: truncated outputs (a ``finish_reason`` in ``CUT_SHORT``), empty
  completions, and latency tails; a live session closed before its call
  began (``finish_reason`` ``unused``) counts in neither of the first two.

It is deliberately *package-agnostic*: it sees only generic call signals, never any
package-specific artifact, so it holds for a package it was never built against. It
makes **no** model call — every verdict is a threshold over counted signals.

Each metric resolves to ``ok`` / ``warn`` / ``fail`` plus a human reason and a
*structural* fix pointer. The pointers deliberately steer away from "raise the
retry cap": per the project principle, instability is fixed by tightening the
contract or decomposing the call, not by paying for more attempts.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    AGENT_STAGE,
    BRIEF_CHECK_STAGE,
    CALL_HEALTH_REPORT_SCHEMA,
    CALL_LOGS_DIR,
    COUNTERPART_STAGE,
    HEARING_STAGE,
    JUDGE_STAGE,
    READABLE_CALL_RECORD_SCHEMAS,
    STATUS_ACCEPTED,
    STATUS_ERROR,
    STATUS_REJECTED,
    TRANSCRIBER_STAGE,
    UNUSED_SESSION,
    is_replaced_pass,
)
from evenwhen.core.data import read_jsonl, write_json_object
from evenwhen.core.model_provider import CUT_SHORT
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted
from evenwhen.core.stats import percentile
from evenwhen.runs.artifacts import LINEAGE
from evenwhen.runs.evidence import status_of

CALL_HEALTH_JSON_FILENAME = "call_health.json"
CALL_HEALTH_MARKDOWN_FILENAME = "call_health.md"

STATUS_OK = "ok"
STATUS_WARN = "warn"
STATUS_FAIL = "fail"
_STATUS_ORDER = {STATUS_OK: 0, STATUS_WARN: 1, STATUS_FAIL: 2}


def _worst(statuses: Iterable[str]) -> str:
    worst = STATUS_OK
    for status in statuses:
        if _STATUS_ORDER[status] > _STATUS_ORDER[worst]:
            worst = status
    return worst


def _grade(value: float, warn_at: float, fail_at: float) -> str:
    """Grade a non-negative rate where higher is worse."""
    if value >= fail_at:
        return STATUS_FAIL
    if value >= warn_at:
        return STATUS_WARN
    return STATUS_OK


# Thresholds are module constants so tests pin them and operators can read them
# all in one place. Each is "warn at, fail at" on a rate in [0, 1] unless noted.
RETRY_RATE_WARN, RETRY_RATE_FAIL = 0.20, 0.50
CAP_EXHAUSTION_WARN, CAP_EXHAUSTION_FAIL = 1e-9, 0.05  # any exhaustion warns; >=5% fails
REJECTION_RATE_WARN, REJECTION_RATE_FAIL = 0.01, 0.05
NETWORK_RETRY_WARN, NETWORK_RETRY_FAIL = 0.10, 0.30
TRUNCATION_WARN, TRUNCATION_FAIL = 0.05, 0.20
EMPTY_WARN, EMPTY_FAIL = 1e-9, 0.05  # any empty completion warns; >=5% fails
LATENCY_TAIL_WARN, LATENCY_TAIL_FAIL = 3.0, 6.0  # p95/p50 ratio (not a rate)


@dataclass(frozen=True)
class HealthMetric:
    name: str
    family: str
    status: str
    value: float | None
    detail: str
    fix: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "family": self.family,
            "status": self.status,
            "detail": self.detail,
        }
        if self.value is not None:
            data["value"] = round(self.value, 6)
        if self.fix is not None:
            data["fix"] = self.fix
        return data


@dataclass(frozen=True)
class ComponentHealth:
    stage: str
    units_total: int
    attempts_total: int
    metrics: tuple[HealthMetric, ...]
    extras: Mapping[str, Any] = field(default_factory=dict)

    @property
    def status(self) -> str:
        return _worst(metric.status for metric in self.metrics)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "status": self.status,
            "units_total": self.units_total,
            "attempts_total": self.attempts_total,
            "metrics": [metric.to_dict() for metric in self.metrics],
            **({"details": dict(self.extras)} if self.extras else {}),
        }


@dataclass(frozen=True)
class HealthReport:
    components: tuple[ComponentHealth, ...]

    @property
    def status(self) -> str:
        return _worst(component.status for component in self.components)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": CALL_HEALTH_REPORT_SCHEMA,
            "status": self.status,
            "stage_count": len(self.components),
            "stages": [component.to_dict() for component in self.components],
        }

    def to_markdown(self) -> str:
        return _render_markdown(self)


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def _call_logs(root_path: Path) -> list[tuple[Path, bool]]:
    """Every call log under ``root_path``, once each by resolved path, with
    whether it is a live run's.

    A run keeps each stage's log in its own ``call_logs/`` directory, so every
    call log anywhere under a root is one directory deep under that name and the
    walk needs no filename convention to find it. A pass that paid and was then
    replaced has its ``call_logs/`` directory carried out whole, under a
    ``<run>.replaced<n>`` name beside the run it came from
    (``core.data.preserve_call_logs``) — its money is real and its calls are
    discoverable, but it is not the scored run, so it reads as not live.

    Run scope matters because a replaced pass's rejections are not the
    scored run's. Merged in, they drive the live run's rejection health to ``fail`` on
    attempts nobody scored."""
    logs: list[tuple[Path, bool]] = []
    seen: set[Path] = set()
    for path in sorted(root_path.rglob(f"{CALL_LOGS_DIR}/*.jsonl")):
        if not path.is_file() or path.resolve() in seen:
            continue
        seen.add(path.resolve())
        logs.append((path, not is_replaced_pass(path.resolve().parent.parent)))
    return logs


def _beside(run: Path) -> list[Path]:
    """The call logs of the passes a forced run replaced, carried out beside
    the run under ``<run>.replaced<n>``: those of a directory that is a run,
    holding its lineage, and none of any other."""
    if not (run / LINEAGE).is_file() or not run.parent.is_dir():
        return []
    named = re.compile(rf"{re.escape(run.name)}\.replaced\d+")
    return sorted(log for sibling in run.parent.iterdir()
                  if sibling.is_dir() and named.fullmatch(sibling.name)
                  for log in (sibling / CALL_LOGS_DIR).glob("*.jsonl") if log.is_file())


def _grouped_rows(root_path: Path, logs: Iterable[Path]) -> dict[str, list[dict[str, Any]]]:
    """The logs' rows grouped by their own ``stage`` field rather than the
    filename, so the grouping holds when one stage's logs are split across more
    than one run subdirectory.
    ``unit_id`` values are scoped to their call-log path because they are local
    to a run: repeated runs reuse the same logical ids and must not be counted
    as validation retries of one another. An empty log (a stage that created a
    ``CallLog`` but never wrote) contributes no rows."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for path in logs:
        log_name = os.path.relpath(path, root_path)
        for row in read_jsonl(path):
            if row.get("schema") not in READABLE_CALL_RECORD_SCHEMAS:
                raise ValueError(
                    f"{path}: call log row has schema {row.get('schema')!r}, but this version "
                    f"reads {', '.join(map(repr, READABLE_CALL_RECORD_SCHEMAS))}. A log this "
                    "version can't read isn't included in cost or health: run the command that "
                    "wrote it again"
                )
            stage = row.get("stage")
            unit_id = row.get("unit_id")
            if (
                not isinstance(stage, str)
                or not stage
                or not isinstance(unit_id, str)
                or not unit_id
            ):
                raise ValueError(f"{path}: call log row is missing a string 'stage' or 'unit_id'")
            scoped = dict(row)
            scoped["unit_id"] = f"{log_name}:{unit_id}"
            grouped.setdefault(stage, []).append(scoped)
    return grouped


def discover_call_records(root: str | Path) -> dict[str, list[dict[str, Any]]]:
    """The scored run's call-log rows, grouped by stage —
    the logs ``_call_logs`` reads as live."""
    root_path = Path(root)
    return _grouped_rows(root_path, (path for path, live in _call_logs(root_path) if live))


def discover_replaced_records(root: str | Path) -> dict[str, list[dict[str, Any]]]:
    """The call-log rows of a replaced pass — one that paid and was then
    replaced, its ``call_logs`` directory carried out beside the run it came
    from — grouped by stage exactly as
    ``discover_call_records`` groups the live run's: those under ``root``,
    and, where ``root`` is a run, those beside it.

    Spend, not health. These calls were billed and the money left the account;
    a cost report that scopes to the live run alone reports a run at a
    fraction of what it cost. They were never part of the scored run, so the
    health readers (rejection rate, stability) keep ignoring them — this
    function is the one door the spend readers add.
    """
    root_path = Path(root)
    under = [path for path, live in _call_logs(root_path) if not live]
    seen = {path.resolve() for path in under}
    return _grouped_rows(root_path, [*under, *(path for path in _beside(root_path)
                                              if path.resolve() not in seen)])


# ---------------------------------------------------------------------------
# Per-component analysis
# ---------------------------------------------------------------------------

#: What each stage a run calls is called in a sentence.
_STAGE_NAMES = {COUNTERPART_STAGE: "the simulated user's model", JUDGE_STAGE: "the judge",
                BRIEF_CHECK_STAGE: "the brief check", HEARING_STAGE: "the audio judge",
                TRANSCRIBER_STAGE: "the transcriber", AGENT_STAGE: "the agent"}


def stage_name(stage: str) -> str:
    """The stage whose calls a log holds, as a sentence names it: the
    counterpart's model, the judge, the brief check, the audio judge, the
    transcriber or the agent."""
    return _STAGE_NAMES.get(stage, f"the stage {stage!r}")


#: What a table calls a stage whose stored name a customer wouldn't recognize. Call logs and JSON
#: keep the stored name.
_STAGE_LABELS = {COUNTERPART_STAGE: "simulated user", HEARING_STAGE: "audio judge",
                 BRIEF_CHECK_STAGE: "brief check"}


def stage_label(stage: str) -> str:
    """A stage as a table shows it, ``simulated user`` or ``judge``, with any replaced-pass suffix
    it has."""
    for stored, shown in _STAGE_LABELS.items():
        if stage.startswith(stored):
            return shown + stage[len(stored):]
    return stage


def analyze_component(stage: str, rows: list[dict[str, Any]]) -> ComponentHealth:
    if not rows:
        raise RefusedValue(f"the call log of {stage_name(stage)} has no rows to analyze")

    attempts_total = len(rows)
    rejected = [r for r in rows if status_of(r) == STATUS_REJECTED]
    errors = [r for r in rows if status_of(r) == STATUS_ERROR]
    units = _work_items(stage, rows)
    units_total = len(units)
    metrics, attempt_histogram = _retry_metrics(units, rows)
    instability, reason_counts, error_reason_counts = _instability_metrics(
        rejected, errors, attempts_total)
    metrics += instability
    metrics += _anomaly_metrics(stage, rows)

    latencies = sorted(float(r["latency_ms"]) for r in rows if _is_number(r.get("latency_ms")))
    latency_metric, latency_extra = _latency_metric(latencies)
    metrics.append(latency_metric)

    extras: dict[str, Any] = {
        "attempt_histogram": {str(k): attempt_histogram[k] for k in sorted(attempt_histogram)},
    }
    if reason_counts:
        extras["rejection_reasons"] = dict(reason_counts.most_common())
    if error_reason_counts:
        extras["provider_error_reasons"] = dict(error_reason_counts.most_common())
    if latency_extra:
        extras["latency_ms"] = latency_extra

    return ComponentHealth(
        stage=stage,
        units_total=units_total,
        attempts_total=attempts_total,
        metrics=tuple(metrics),
        extras=extras,
    )


def _work_items(stage: str, rows: list[dict[str, Any]]
                ) -> dict[tuple[str, str | None], list[dict[str, Any]]]:
    """The attempts of ``rows`` grouped into work items."""
    # Group attempts into work items. ``unit_id`` locates the work item, while the
    # prompt hash identifies the actual model question asked for that item: one
    # work item may ask more than one prompt, and those are not retries of one
    # another. A real validation retry repeats both values. A row without a prompt
    # hash groups by unit_id alone.
    units: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
    for row in rows:
        unit_id = row.get("unit_id")
        if not isinstance(unit_id, str) or not unit_id:
            raise ValueError(
                f"the call log of {stage_name(stage)} has a row with no string 'unit_id'")
        prompt_sha256 = row.get("prompt_sha256")
        if prompt_sha256 is not None and not isinstance(prompt_sha256, str):
            raise ValueError(
                f"the call log of {stage_name(stage)} has a row whose 'prompt_sha256' isn't a "
                "string")
        units.setdefault((unit_id, prompt_sha256), []).append(row)
    return units


def _retry_metrics(units: Mapping[tuple[str, str | None], list[dict[str, Any]]],
                   rows: list[dict[str, Any]]) -> tuple[list[HealthMetric], Counter[int]]:
    """The retry pressure metrics, and how many work items took each number of attempts."""
    attempts_total = len(rows)
    units_total = len(units)
    retried_units = 0
    exhausted_units = 0
    attempt_histogram: Counter[int] = Counter()
    for attempts in units.values():
        n = len(attempts)
        attempt_histogram[n] += 1
        if n > 1:
            retried_units += 1
        if not any(status_of(a) == STATUS_ACCEPTED for a in attempts):
            exhausted_units += 1

    metrics: list[HealthMetric] = []
    retry_rate = retried_units / units_total
    metrics.append(
        HealthMetric(
            name="retry_rate",
            family="retry_pressure",
            status=_grade(retry_rate, RETRY_RATE_WARN, RETRY_RATE_FAIL),
            value=retry_rate,
            detail=f"{retried_units}/{units_total} work items needed more than one attempt",
            fix=(
                "make the prompt's output requirements stricter or split the work item; don't "
                "just allow more validation retries"
            ),
        )
    )

    cap_exhaustion_rate = exhausted_units / units_total
    metrics.append(
        HealthMetric(
            name="cap_exhaustion_rate",
            family="retry_pressure",
            status=_grade(cap_exhaustion_rate, CAP_EXHAUSTION_WARN, CAP_EXHAUSTION_FAIL),
            value=cap_exhaustion_rate,
            detail=(
                f"{exhausted_units}/{units_total} work items never produced a valid output "
                "across all attempts"
            ),
            fix=(
                "the model can't meet the output format on these inputs: redesign the prompt or "
                "split the call"
            ),
        )
    )

    network_retry_attempts = sum(1 for r in rows if _as_int(r.get("network_attempts"), 1) > 1)
    network_retry_rate = network_retry_attempts / attempts_total
    metrics.append(
        HealthMetric(
            name="network_retry_rate",
            family="retry_pressure",
            status=_grade(network_retry_rate, NETWORK_RETRY_WARN, NETWORK_RETRY_FAIL),
            value=network_retry_rate,
            detail=(
                f"{network_retry_attempts}/{attempts_total} attempts needed a network retry"
            ),
            fix=(
                "check provider and network stability: network retries hide an unreliable endpoint"
            ),
        )
    )

    return metrics, attempt_histogram


def _instability_metrics(rejected: list[dict[str, Any]], errors: list[dict[str, Any]],
                         attempts_total: int
                         ) -> tuple[list[HealthMetric], Counter[str], Counter[str]]:
    """The output instability metrics, and the rejection and provider error reasons counted."""
    metrics: list[HealthMetric] = []
    rejection_rate = len(rejected) / attempts_total
    reason_counts = Counter(_reason_key(r.get("reason")) for r in rejected)
    top_reasons = "; ".join(f"{reason} ×{count}" for reason, count in reason_counts.most_common(5))
    metrics.append(
        HealthMetric(
            name="rejection_rate",
            family="output_instability",
            status=_grade(rejection_rate, REJECTION_RATE_WARN, REJECTION_RATE_FAIL),
            value=rejection_rate,
            detail=(
                f"{len(rejected)}/{attempts_total} attempts failed validation"
                + (f". Top reasons: {top_reasons}" if top_reasons else "")
            ),
            fix=(
                "add the rejection reasons to the prompt as explicit constraints instead of "
                "retrying"
            ),
        )
    )
    error_rate = len(errors) / attempts_total
    error_reason_counts = Counter(_reason_key(r.get("reason")) for r in errors)
    top_error_reasons = "; ".join(
        f"{reason} ×{count}" for reason, count in error_reason_counts.most_common(5)
    )
    metrics.append(
        HealthMetric(
            name="provider_error_rate",
            family="output_instability",
            status=_grade(error_rate, REJECTION_RATE_WARN, REJECTION_RATE_FAIL),
            value=error_rate,
            detail=(
                f"{len(errors)}/{attempts_total} attempts failed before returning a usable "
                "completion"
                + (f". Top reasons: {top_error_reasons}" if top_error_reasons else "")
            ),
            fix=(
                "investigate the provider or model, or use a stricter output mode"
            ),
        )
    )

    return metrics, reason_counts, error_reason_counts


def _anomaly_metrics(stage: str, rows: list[dict[str, Any]]) -> list[HealthMetric]:
    """The anomaly metrics: truncated and empty outputs."""
    attempts_total = len(rows)
    metrics: list[HealthMetric] = []
    # A live session closed before its call began was asked for nothing: its
    # empty output and its finish_reason say nothing of its model.
    used = [r for r in rows if r.get("finish_reason") != UNUSED_SESSION]
    unused = attempts_total - len(used)
    finish_present = [r for r in used if isinstance(r.get("finish_reason"), str)]
    truncated = [r for r in finish_present if r.get("finish_reason") in CUT_SHORT]
    truncation_rate = (len(truncated) / len(finish_present)) if finish_present else 0.0
    metrics.append(
        HealthMetric(
            name="truncation_rate",
            family="anomaly",
            status=_grade(truncation_rate, TRUNCATION_WARN, TRUNCATION_FAIL),
            value=truncation_rate,
            detail=(
                f"{len(truncated)}/{len(finish_present)} attempts stopped at their token limit"
                if finish_present
                else "no finish_reason recorded"
            ),
            fix=f"raise the max_tokens of {stage_name(stage)} or split the work item into smaller "
                "calls",
        )
    )

    empty_attempts = sum(1 for r in used if _as_int(r.get("output_chars"), -1) == 0)
    empty_rate = empty_attempts / len(used) if used else 0.0
    metrics.append(
        HealthMetric(
            name="empty_output_rate",
            family="anomaly",
            status=_grade(empty_rate, EMPTY_WARN, EMPTY_FAIL),
            value=empty_rate,
            detail=(f"{empty_attempts}/{len(used)} attempts returned empty content"
                    + (f", not counting {counted(unused, 'live session')} closed before the call "
                       "began"
                       if unused else "")),
            fix=(
                "empty replies point to a provider or prompt problem: inspect the raw responses"
            ),
        )
    )

    return metrics


def _latency_metric(latencies: list[float]) -> tuple[HealthMetric, dict[str, float] | None]:
    if not latencies:
        return (
            HealthMetric(
                name="latency_tail",
                family="anomaly",
                status=STATUS_OK,
                value=None,
                detail="no latency recorded",
            ),
            None,
        )
    p50 = percentile(latencies, 50)
    p95 = percentile(latencies, 95)
    ratio = (p95 / p50) if p50 > 0 else 1.0
    extra = {
        "p50": round(p50, 3),
        "p95": round(p95, 3),
        "max": round(latencies[-1], 3),
    }
    return (
        HealthMetric(
            name="latency_tail",
            family="anomaly",
            status=_grade(ratio, LATENCY_TAIL_WARN, LATENCY_TAIL_FAIL),
            value=ratio,
            detail=f"p95/p50 latency ratio {ratio:.2f} (p50={p50:.0f}ms, p95={p95:.0f}ms)",
            fix=(
                "a long latency tail points to provider variance or oversized prompts on some "
                "work items"
            ),
        ),
        extra,
    )


def analyze_run(root: str | Path) -> HealthReport:
    grouped = discover_call_records(root)
    components = tuple(
        analyze_component(stage, grouped[stage]) for stage in sorted(grouped)
    )
    return HealthReport(components=components)


def write_call_health_artifacts(report: HealthReport, out_dir: str | Path) -> dict[str, str]:
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    json_path = out_path / CALL_HEALTH_JSON_FILENAME
    md_path = out_path / CALL_HEALTH_MARKDOWN_FILENAME
    write_json_object(json_path, report.to_dict())
    md_path.write_text(report.to_markdown(), encoding="utf-8")
    return {"health_json": str(json_path), "health_md": str(md_path)}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _as_int(value: Any, default: int) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _reason_key(reason: Any) -> str:
    if not isinstance(reason, str) or not reason.strip():
        return "(unspecified)"
    # Collapse to the leading clause so near-identical messages bucket together;
    # this is a display grouping, never a statement about meaning.
    head = reason.strip().splitlines()[0].strip()
    return head[:80]


_STATUS_BADGE = {STATUS_OK: "OK", STATUS_WARN: "WARN", STATUS_FAIL: "FAIL"}


def _render_markdown(report: HealthReport) -> str:
    lines = [
        "# Call health",
        "",
        f"**Overall status: {_STATUS_BADGE[report.status]}**",
        "",
    ]
    if not report.components:
        lines.append("No call logs found: this run recorded no model calls.")
        return "\n".join(lines).rstrip() + "\n"

    lines.append("| Stage | Status | Work items | Attempts |")
    lines.append("| --- | --- | --- | --- |")
    for component in report.components:
        lines.append(
            f"| {stage_label(component.stage)} | {_STATUS_BADGE[component.status]} | "
            f"{component.units_total} | {component.attempts_total} |"
        )
    lines.append("")

    for component in report.components:
        lines.append(f"## {stage_label(component.stage)} — {_STATUS_BADGE[component.status]}")
        lines.append("")
        for metric in component.metrics:
            value = f" ({metric.value:.3f})" if metric.value is not None else ""
            lines.append(
                f"- **{metric.name}** [{_STATUS_BADGE[metric.status]}]{value}: {metric.detail}"
            )
            if metric.fix and metric.status != STATUS_OK:
                lines.append(f"  - fix: {metric.fix}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
