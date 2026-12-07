"""The judging models a judging of a run takes from the run where its command names none: the
judge, the brief check, the audio judge and the second pass, each with the effort it reasons at,
as the run's latest report was judged with them, or, where the run has no report yet, as the run
was played to be judged. A judging again then measures what the run's report measured, and a
stage the run was judged with isn't left out unless the command says so."""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from evenwhen.core.command_line import spelled
from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.observer import Observer
from evenwhen.core.report_format import listed
from evenwhen.evaluation import versions
from evenwhen.evaluation.judged_before import report_or_none
from evenwhen.evaluation.models_run_on import named
from evenwhen.jobs.models import NO_BRIEF_CHECK, NO_SECOND_PASS, Judges
from evenwhen.jobs.resume import what_the_run_recorded
from evenwhen.runs import discovery, lineage_schema

#: Each stage a judging takes from the run: how a line names it, its model's setting and its
#: effort's, the flag that names its model, and the model that names none of it, None where a
#: stage is left out by naming no model.
STAGES = (
    ("the judge", "judge_model", "judge_reasoning_effort", "--judge-model", None),
    ("the brief check", "brief_check_model", "brief_check_reasoning_effort",
     "--brief-check-model", NO_BRIEF_CHECK),
    ("the audio judge", "audio_judge_model", "audio_judge_reasoning_effort",
     "--audio-judge-model", None),
    ("the second pass", "second_pass_model", "second_pass_reasoning_effort",
     "--second-pass-model", NO_SECOND_PASS),
)
#: Each stage as a run's version names it, by its model's setting.
_VERSION_STAGE = {"judge_model": versions.JUDGE, "brief_check_model": versions.BRIEF_CHECK,
                  "audio_judge_model": versions.AUDIO_JUDGE,
                  "second_pass_model": versions.SECOND_PASS}


def judged_with(run: Path) -> dict[str, tuple[str, str | None]]:
    """What the run at ``run`` was judged with, by each stage's model setting: its model and the
    effort it reasoned at, or the model that names none of it, ``none``, for a brief check or a
    second pass it was judged without. Each from the run's latest whole report; where that can't
    say, as of a second pass where the report had no flag to re-read, or where the run has no
    report, from what the run was played to be judged with. Nothing for an audio judge it was
    judged without or of a written run, which has nothing to hear, or for any stage of a run
    played without a judge and never judged."""
    taken: dict[str, tuple[str, str | None]] = {}
    played = lineage_schema.load_lineage(run)
    config = (played or {}).get("config") or {}
    spoken = config.get("transcriber") is not None
    shown = discovery.report_to_show(run)
    report = report_or_none(shown) if shown is not None else None
    if report is not None:
        version = versions.judged(run, report)
        for setting, stage in _VERSION_STAGE.items():
            held = version.stages.get(stage)
            if setting == "audio_judge_model" and not spoken:
                continue
            if held is not None:
                taken[setting] = held
            elif stage == versions.BRIEF_CHECK and stage in version.stages:
                taken[setting] = (NO_BRIEF_CHECK, None)
            elif stage == versions.SECOND_PASS and stage in version.stages \
                    and version.judged.get(stage, (None, ""))[0] is None:
                taken[setting] = (NO_SECOND_PASS, None)
    if played is None or "judge_model" not in config:
        return taken
    recorded = what_the_run_recorded(played, spoken)
    for _, setting, effort, _, _ in STAGES:
        if setting not in taken and recorded.get(setting) is not None and not (
                setting == "audio_judge_model" and (report is not None or not spoken)):
            taken[setting] = (str(recorded[setting]),
                              None if recorded.get(effort) is None else str(recorded[effort]))
    return taken


def as_the_run_was_judged(settings: Judges, run: Path, chosen: frozenset[str],
                          observer: Observer) -> Judges:
    """``settings`` with each judging stage whose model they leave unnamed taken from what the
    run at ``run`` was judged with (:func:`judged_with`), and its effort too unless ``chosen``
    names it; saying in a line what was taken and how to name another. Unchanged where nothing
    is taken."""
    held = judged_with(run)
    taken: dict[str, Any] = {}
    said, stages = [], []
    for stage in STAGES:
        name, setting, effort, _, none = stage
        if setting not in held or getattr(settings, setting) is not None:
            continue
        model, reasoning = held[setting]
        taken[setting] = model
        if reasoning is not None and effort not in chosen:
            taken[effort] = reasoning
        said.append(f"{name}, " + ("none" if model == none
                                   else named(model, taken.get(effort) or NO_REASONING)))
        stages.append(stage)
    if not taken:
        return settings
    statement = (f"note: judged with what {run} was last judged with, where this command names "
                 f"no other: {'; '.join(said)}")
    others = [option[0] for *_, flag, _ in stages for option in (spelled([flag, "<model>"]),)
              if option]
    off = [" ".join(option) for *_, flag, none in stages if none is not None
           for option in (spelled([flag, none]),) if option]
    cli = statement + (f". {listed(others)} name{'s' if len(others) == 1 else ''} another"
                       if others else "")
    cli += f", and {listed(off)} leave{'s' if len(off) == 1 else ''} it out" if off else ""
    observer.status(f"{statement}.", quotes=False, cli_statement=f"{cli}.")
    return dataclasses.replace(settings, **taken)
