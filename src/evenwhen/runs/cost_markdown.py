"""``costs.md``: a run's cost figures in words, and the two files ``cost`` writes."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from evenwhen.core.contracts import UNITEMIZED_CALL_RECORD_SCHEMA
from evenwhen.core.data import write_json_object
from evenwhen.core.report_format import counted, markdown_table
from evenwhen.runs.call_health import stage_label
from evenwhen.runs.cost_figures import (
    BASIS_METERED,
    COST_JSON_FILENAME,
    COST_MARKDOWN_FILENAME,
    METERING_UNMETERED,
    REPLACED_PASS_SUFFIX,
    CostReport,
    StageCost,
)


def _usd_text(s: StageCost) -> str:
    """The USD headline for one aggregate stage: ``UNKNOWN`` rather than
    ``$0.0000`` when nothing was ever metered."""
    return "UNKNOWN" if s.metering == METERING_UNMETERED else f"${s.usd:.4f}"


def _completeness_lines(report: CostReport) -> list[str]:
    """What these figures are figures over. Stated either way — a total with
    no scope named beside it reads as the whole of what a run cost, and a
    directory carrying call logs but no lineage is not a run."""
    if report.has_lineage:
        return ["**From this run's call logs**, as listed in its lineage.", ""]
    return ["**From the call logs under this directory.** It has no lineage.json, so the run "
            "itself can't confirm what these figures cover.",
            ""]


def _agent_model_calls_said(report: CostReport) -> str:
    """What the agent's own model calls cost, as the report's first line says it."""
    spent = report.agent_model_calls
    if not spent["model_calls"]:
        return "no model calls recorded in the agent's spans."
    on = f"{counted(spent['model_calls'], 'call')} on {', '.join(spent['models']) or '-'}"
    if spent.get("usd") is None:
        return (f"the agent's own model calls, not priced: {spent['why']} (your key, {on}).")
    return (f"the agent's own model calls ${float(spent['usd']):.4f} (your key, {on}, at the "
            "rate table's rate).")


def _summary_lines(report: CostReport) -> list[str]:
    """The title, any unmetered stages, what the figures cover, the model cost and how it was
    billed and priced."""
    t = report.total
    ours = report.evenwhen_side
    theirs = report.agent_side
    cmin = t.compute_seconds / 60.0
    lines = ["# Cost Report", ""]
    if report.unmetered_stages:
        lines += [
            "**⚠ Unmetered: the figures below marked `UNKNOWN` aren't $0.00.** "
            + ", ".join(f"`{stage_label(s)}`" for s in report.unmetered_stages)
            + " made calls that never reported usage, so this run has no token count for "
              "them. The spend isn't zero, it's unknown.",
            "",
        ]
    lines += _completeness_lines(report)
    run_usd = report.run_usd
    lines += [
        f"**Model cost {'not known' if run_usd is None else f'${run_usd:.4f}'}**: "
        f"Evenwhen's calls {_usd_text(ours)} (Evenwhen's key, {BASIS_METERED}, "
        f"{counted(ours.calls, 'call')}) and {_agent_model_calls_said(report)}",
        "",
        f"{counted(theirs.calls, 'agent turn')} on your infrastructure · ~{cmin:.1f} min "
        "compute (total across parallel calls; wall-clock ≈ compute ÷ parallelism)",
        "",
        f"- billed at the provider's charge: ${ours.charged_usd:.4f} over "
        f"{counted(ours.charged_calls, 'call')}; from the rate table: ${ours.tabled_usd:.4f} "
        f"over {counted(ours.tabled_calls, 'call')}",
        *([f"- of the provider's charge, ${ours.unitemized_usd:.4f} over "
           f"{counted(ours.unitemized_calls, 'call')} is unitemized: their records "
           f"({UNITEMIZED_CALL_RECORD_SCHEMA}) don't say whether it counts the upstream "
           "provider's cost twice, so it's counted as recorded, at most twice what they "
           "billed"] if ours.unitemized_calls else []),
        # Every model's rate provenance, not only the exceptions below: a
        # run whose models are all curated would print an empty list and so
        # say nothing about where any of its rates came from.
        "- per-model rates: "
        + (", ".join(
            f"{m} (in ${v['input']}/out ${v['output']}, "
            f"{report.rate_provenance[m]})"
            for m, v in sorted(report.model_rates.items())) or "none"),
        f"- cache split present: {report.has_cache_split}",
        "",
    ]
    return lines


def _charge_lines(report: CostReport) -> list[str]:
    """Each model's provider charge beside the rate table's figure for the same calls."""
    if not report.charge_vs_rate_table:
        return []
    return [
        "The provider's charge next to the rate table's figure for the same calls, per "
        "model. A ratio far from the route's pricing means a wrong rate:",
        "",
        *markdown_table(
            ["model", "calls", "charged USD", "rate-table USD", "ratio"],
            ["l", "r", "r", "r", "r"],
            ((m, v["calls"], f"{v['charged_usd']:.4f}", f"{v['rate_table_usd']:.4f}",
              "-" if v["ratio"] is None else f"{v['ratio']:.3f}")
             for m, v in sorted(report.charge_vs_rate_table.items()))),
        "",
    ]


def _stage_row(s: StageCost) -> tuple[Any, ...]:
    payer = ("" if s.stage == "TOTAL"
             else "Evenwhen" if s.evenwhen_side else "your key")
    usd_cell = ("unmetered" if not s.evenwhen_side
                else "UNKNOWN" if s.metering == METERING_UNMETERED else f"{s.usd:.4f}")
    return (
        stage_label(s.stage), s.model or "-", payer, s.calls, s.error_calls,
        f"{s.input_tokens:,}",
        f"{s.cache_hit_fraction * 100:.0f}%", f"{s.output_tokens:,}",
        usd_cell, f"{s.compute_seconds:.0f}",
    )


def _stage_lines(report: CostReport) -> list[str]:
    """The table of stages and their total, and each stage's reasoning tokens."""
    lines = markdown_table(
        ["stage", "model", "payer", "calls", "errored", "in_tok", "cache_hit%",
         "out_tok", "USD", "compute_s"],
        ["l", "l", "l", "r", "r", "r", "r", "r", "r", "r"],
        (_stage_row(s) for s in (*report.stages, report.total)),
    )
    reasoned = [s for s in report.stages if s.reasoning_tokens is not None]
    if reasoned:
        lines.append("")
        lines += [f"- {stage_label(s.stage)}: {s.reasoning_tokens:,} of its "
                  f"{s.output_tokens:,} output tokens were reasoning" for s in reasoned]
    return lines


def _note_lines(report: CostReport) -> list[str]:
    """The notes under the table: errored calls, replaced passes, retry waste and a missing
    cache split."""
    t = report.total
    lines: list[str] = []
    if t.error_calls:
        lines += [
            "",
            f"_{t.error_calls:,} of {counted(t.calls, 'call')} returned no usable completion "
            "(`status: \"error\"`). They have no token fields, so they're priced at $0.00. "
            "That's because no usage was reported, not because they were free: a call that "
            "reached the provider before the connection dropped was billed to the key it ran "
            "on, and these logs can't tell that apart from a call that never arrived._",
        ]
    replaced = report.replaced_passes
    if replaced.calls:
        lines += [
            "",
            f"_${replaced.usd:.4f} of the Evenwhen-side total went to "
            f"{counted(replaced.calls, 'call')} in replaced passes: passes that were paid for "
            "and then replaced, with their call logs moved whole to "
            "`<run>.replaced<n>/call_logs/` next to the run. They were billed, so they're "
            "counted here. They aren't part of the run's results, so their calls aren't in "
            "any completeness count or cache savings estimate: "
            + ", ".join(f"`{stage_label(s.stage)}` ${s.usd:.4f}"
                        for s in report.stages if s.stage.endswith(REPLACED_PASS_SUFFIX))
            + "._",
        ]
    if t.abandoned_input_tokens:
        lines += [
            "",
            f"_${t.abandoned_usd:.4f} of the total is retry waste: "
            f"{counted(t.abandoned_input_tokens, 'input token')} re-sent by attempts that "
            "timed out (billed by the provider, response discarded). It's already in the "
            "in_tok and USD columns above: "
            + ", ".join(f"`{stage_label(s.stage)}` {s.abandoned_input_tokens:,} tok "
                        f"(${s.abandoned_usd:.4f})"
                        for s in report.stages if s.abandoned_input_tokens)
            + "._",
        ]
    if not report.has_cache_split:
        lines += [
            "",
            "_No cache split in these logs: input priced at the cache-miss rate (upper "
            "bound)._",
        ]
    return lines


def _optimization_lines(report: CostReport) -> list[str]:
    """Where the money goes, and what a better prompt cache could save."""
    opt = report.optimization
    if not opt.get("by_stage"):
        return []
    lines = [
        "",
        "## Cost drivers & cache efficiency",
        "",
        f"Largest stage: **{stage_label(opt['dominant_stage'])}**. Raising the prompt "
        f"cache hit rate to {opt['target_cache_hit_fraction'] * 100:.0f}% could save "
        f"**~${opt['recoverable_usd_estimate']}** (upper bound: only for stable content "
        "currently outside the cached prefix).",
        "",
    ]
    lines += markdown_table(
        ["stage", "USD", "cost share", "cache hit", "savings at target"],
        ["l", "r", "r", "r", "r"],
        (
            (
                f"{stage_label(r['stage'])}{' ⚠' if r['low_cache_efficiency'] else ''}",
                f"{r['usd']:.4f}",
                f"{r['cost_share'] * 100:.0f}%",
                f"{r['cache_hit_fraction'] * 100:.0f}%",
                f"${r['recoverable_usd_at_target_cache']:.4f}",
            )
            for r in opt["by_stage"]
        ),
    )
    top = opt.get("top_ids_in_dominant_stage") or []
    if top:
        lines += [
            "",
            f"Most expensive call log IDs in **{stage_label(opt['dominant_stage'])}**, by "
            "the first segment of each row's unit ID:",
            "",
            *(f"- `{c['id']}`: ${c['usd']:.4f}" for c in top),
        ]
    return lines


def to_markdown(report: CostReport) -> str:
    """``costs.md``: the report's figures in words."""
    lines = (_summary_lines(report) + _charge_lines(report) + _stage_lines(report)
             + _note_lines(report) + _optimization_lines(report))
    return "\n".join(lines) + "\n"


def write_cost_artifacts(report: CostReport, out_dir: str | Path) -> dict[str, str]:
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    json_path = out_path / COST_JSON_FILENAME
    md_path = out_path / COST_MARKDOWN_FILENAME
    write_json_object(json_path, report.to_dict())
    md_path.write_text(to_markdown(report), encoding="utf-8")
    return {"cost_json": str(json_path), "cost_md": str(md_path)}
