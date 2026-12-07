"""Resuming a run: what it was played under, read back, and the package
and addresses it is resumed with checked against it."""
from __future__ import annotations

import dataclasses
import shlex
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.command_line import spelled
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import Refusal, as_refusal
from evenwhen.core.route_dialects import ANTHROPIC, OPENAI_COMPATIBLE, OPENROUTER
from evenwhen.estimates.ceiling import with_the_ceiling
from evenwhen.jobs.models import COUNTERPART, NO_BRIEF_CHECK, NO_SECOND_PASS, route_dialect_of
from evenwhen.jobs.players import spoken_counterpart_defaults
from evenwhen.jobs.run_files import say_where_publishing_was_finished
from evenwhen.package.loaded import Package, differences
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import code_revision, lineage, lineage_schema, verification

#: What a run is, by the setting, the flag that names it and what it sets: what a run resumed
#: takes from the run's lineage, and refuses where it is chosen with another value.
_WHAT_THE_RUN_IS = (
    ("scenarios", "--scenarios", "scenarios"),
    ("per_scenario", "--per-scenario", "conversations per scenario"),
    ("agent_version", "--agent-version", "agent version"),
    ("mutant_of", "--mutant-of", "version the mutant was made from"),
    ("breaks", "--breaks", "rules the mutant breaks"),
    ("counterpart_model", "--simulated-user-model", "simulated user's model"),
    ("counterpart_temperature", "--simulated-user-temperature", "simulated user's temperature"),
    ("counterpart_reasoning_effort", "--simulated-user-reasoning-effort",
     "simulated user's reasoning effort"),
    ("counterpart_max_tokens", "--simulated-user-max-tokens", "simulated user's token limit"),
    ("max_turns", "--max-turns", "turn limit"),
    ("no_judge", "--no-judge", "choice to leave out the judge"),
    ("judge_model", "--judge-model", "judge model"),
    ("judge_reasoning_effort", "--judge-reasoning-effort", "judge's reasoning effort"),
    ("brief_check_model", "--brief-check-model", "brief check's model"),
    ("brief_check_reasoning_effort", "--brief-check-reasoning-effort",
     "brief check's reasoning effort"),
    ("audio_judge_model", "--audio-judge-model", "audio judge model"),
    ("audio_judge_reasoning_effort", "--audio-judge-reasoning-effort",
     "audio judge's reasoning effort"),
    ("second_pass_model", "--second-pass-model", "second pass's model"),
    ("second_pass_reasoning_effort", "--second-pass-reasoning-effort",
     "second pass's reasoning effort"),
    ("spoken", "--spoken", "choice of spoken conversations"),
    ("transcriber_model", "--transcriber-model", "transcriber model"),
    ("voice", "--voice", "voice"),
    ("max_call_seconds", "--max-call-seconds", "limit on a call's length"),
)


def resumed(settings: Any, run: Path, observer: Observer) -> tuple[dict[str, Any], Any]:
    """The lineage of the run in ``run``, which is resumed, and ``settings`` set to what the run
    was played with: each setting of :data:`_WHAT_THE_RUN_IS` that is not chosen takes the run's
    value, and one chosen with another value is refused, by name. The package is the one chosen,
    or where none is the directory the run recorded (:func:`_where_it_was_played`), and is the
    one the run played by its fingerprint, never by its directory. Refused too where the run
    holds no planned episodes, or does not hold what it recorded. A run whose counterpart's model
    records no reasoning effort played it without reasoning. A spoken run takes the defaults of a
    spoken run's counterpart where neither the settings chosen nor the run name them
    (:func:`~evenwhen.jobs.players.spoken_counterpart_defaults`). The route the counterpart's
    model was called through must speak the dialect this job calls it through, and, unless the
    settings say the routes moved, be at the address this job calls it through, as must the
    transcriber's on a spoken run (:func:`_refuse_other_routes`); and the code running must be
    the code that played the run."""
    if settings.force:
        raise Refusal("a run can't be both started over and resumed", ": drop one of them",
                      cli_statement="--force starts the run over, and --resume continues it")
    played = lineage_schema.load_lineage(run)
    if played is None or not (run / run_artifacts.PLANNED_EPISODES).is_file():
        reads = (f"the {run_artifacts.LINEAGE} and {run_artifacts.PLANNED_EPISODES} a run writes "
                 "there")
        raise Refusal(f"{run} has no run to resume: resuming reads {reads}",
                      cli_statement=f"{run} has no run to resume: --resume reads {reads}")
    if (played.get("receipt") or {}).get("no_spans") and not settings.allow_no_spans:
        stopped = (f"{run} stopped because no span from the agent reached it, so its first "
                   "conversation has no tool calls")
        raise Refusal(f"{stopped}. It can be started over once the agent exports its spans, or "
                      "resumed keeping that conversation where the agent exports none",
                      ". Pass --force without --resume to start over once the agent exports its "
                      "spans, or pass --allow-no-spans to keep that conversation and play the "
                      "rest", cli_statement=stopped)
    say_where_publishing_was_finished(run, observer, held=True)
    try:
        verification.refuse_changed(played, run=run)
    except ValueError as exc:
        raise as_refusal(exc) from exc
    config = played.get("config") or {}
    transcriber = config.get("transcriber")
    spoken = transcriber is not None
    if spoken:
        settings = spoken_counterpart_defaults(settings)
    recorded = what_the_run_recorded(played, spoken)
    if "package" not in settings.chosen:
        settings = dataclasses.replace(settings, package=_where_it_was_played(played, run))
    settings = _takewhat_the_run_recorded(settings, recorded, run)
    _refuse_other_routes(settings, run, config)
    _refuse_other_code(played, run)
    return played, settings


def what_the_run_recorded(played: Mapping[str, Any], spoken: bool) -> dict[str, Any]:
    """The value the run in ``played`` was played with for each flag of :data:`_WHAT_THE_RUN_IS`,
    by its destination: False where the run was played without the flag, None where it records
    nothing to hold the command line to."""
    config = played.get("config") or {}
    transcriber = config.get("transcriber")
    judged = "judge_model" in config
    provider = (config.get("counterpart") or {}).get("provider") or {}
    mutant = (config.get("agent") or {}).get("mutant")
    second_pass = (config.get("estimate") or {}).get("second_pass") or {}
    return {
        "scenarios": config.get("scenarios"),
        "per_scenario": config.get("per_scenario"),
        "agent_version": (config.get("agent") or {}).get("agent_version"),
        "mutant_of": mutant["of"] if mutant else False,
        "breaks": mutant["breaks"] if mutant else False,
        "counterpart_model": (config.get("counterpart") or {}).get("model"),
        "counterpart_temperature": provider.get("temperature"),
        "counterpart_reasoning_effort": (None if spoken
                                         else lineage.counterpart_reasoning_effort(played)),
        "counterpart_max_tokens": provider.get("max_tokens"),
        "max_turns": config.get("max_turns"),
        "no_judge": not judged,
        "judge_model": config.get("judge_model"),
        "judge_reasoning_effort": config.get("judge_reasoning_effort"),
        "brief_check_model": config.get("brief_check_model", NO_BRIEF_CHECK) if judged else None,
        "brief_check_reasoning_effort": config.get("brief_check_reasoning_effort"),
        "audio_judge_model": config.get("hearing_model"),
        "audio_judge_reasoning_effort": config.get("hearing_reasoning_effort"),
        "second_pass_model": second_pass.get("model", NO_SECOND_PASS) if judged else None,
        "second_pass_reasoning_effort": second_pass.get("reasoning_effort"),
        "spoken": spoken or None,
        "transcriber_model": (transcriber or {}).get("model"),
        "voice": provider.get("voice"),
        "max_call_seconds": config.get("max_call_seconds"),
    }


def _takewhat_the_run_recorded(settings: Any, recorded: Mapping[str, Any], run: Path) -> Any:
    """``settings`` with each setting that is not chosen set to the run's value; refused where
    one is chosen with another value, by name."""
    taken: dict[str, Any] = {}
    for name, flag, sets in _WHAT_THE_RUN_IS:
        value = recorded[name]
        if value is None:
            continue
        if name not in settings.chosen:
            taken[name] = value
        elif not _same(name, getattr(settings, name), value):
            raise _changed(run, (flag, sets), _shown(getattr(settings, name)), value)
    return dataclasses.replace(settings, **taken)


def _changed(run: Path, setting: tuple[str, str], given: str, value: Any) -> Refusal:
    """The refusal of a run resumed with ``setting``, its flag and what it sets, given as
    ``given`` where the run in ``run`` was played with ``value``, False where it was played
    without it; the flag as the caller's command line spells it with its value."""
    flag, sets = setting
    stated = (f"the {sets} would change it: it was played without one" if value is False
              else f"the {sets} given, {given}, isn't what it was played with, {_shown(value)}")
    statement = f"a run resumed continues as it was played, and in {run} {stated}"
    option = spelled([flag, given])
    if option != [flag, given]:
        return Refusal(statement, f": drop {shlex.join(option)}" if option else "",
                       cli_statement=f"--resume continues the run in {run} as it is, and {stated}")
    named = (f"{flag} would change it: it was played without it" if value is False
             else f"{flag} {given} isn't what it was played with, {_shown(value)}")
    return Refusal(statement, f": drop {flag}",
                   cli_statement=f"--resume continues the run in {run} as it is, and {named}")


#: The dialect each kind of text provider a run records speaks, by the name it records: an
#: OpenAI-compatible one records OpenRouter's reasoning control where its route speaks
#: OpenRouter's dialect (:mod:`~evenwhen.core.route_dialects`).
_RECORDED_DIALECTS = {"anthropic-messages": ANTHROPIC,
                      "openai-compatible-chat-completions": OPENAI_COMPATIBLE}


def _recorded_dialect(provider: Mapping[str, Any]) -> str | None:
    """The dialect of the route the run called the simulated user's model through, as its
    provider records it; None for a provider that records none, such as a spoken run's live
    session."""
    dialect = _RECORDED_DIALECTS.get(str(provider.get("provider")))
    if dialect == OPENAI_COMPATIBLE and "reasoning" in provider:
        return OPENROUTER
    return dialect


def _refuse_other_routes(settings: Any, run: Path, config: Mapping[str, Any]) -> None:
    """Refuse, unless the settings say the routes moved, a route to the counterpart's model or
    the transcriber at another address than the one the run called each through; and a route
    to the counterpart's model that speaks another dialect than the one the run called it
    through, since the dialect decides how the model is asked to reason and what it is sent. The
    model and the effort it reasons at are held to the run's with the rest of what the run is
    (:func:`resumed`)."""
    provider = (config.get("counterpart") or {}).get("provider") or {}
    route = provider.get("base_url")
    if not settings.moved_routes:
        _refuse_moved_routes(settings, run, route, config.get("transcriber"))
    recorded = _recorded_dialect(provider) if route is not None else None
    if recorded is not None and route_dialect_of(settings, COUNTERPART) != recorded:
        called = (f"the run in {run} called the simulated user's model through a route that "
                  f"speaks {recorded}, and this command calls it through one that speaks "
                  f"{route_dialect_of(settings, COUNTERPART)}")
        raise Refusal(f"{called}. A run resumed continues as it was played, so it needs a route "
                      f"that speaks {recorded}",
                      f". --resume continues the run as it is, so call it through a route that "
                      f"speaks {recorded}", cli_statement=called)


def _refuse_moved_routes(settings: Any, run: Path, route: str | None,
                            transcriber: Mapping[str, Any] | None) -> None:
    """Refuse an address of the counterpart's model or the transcriber other than the one the
    run called each through, ``route`` and the transcriber's it records."""
    if route is not None and settings.counterpart_api_base_url != route:
        called = (f"the run in {run} called the simulated user's model through {route}, and "
                  f"this command calls it through {settings.counterpart_api_base_url}")
        raise Refusal(f"{called}. A run resumed continues as it was played, at the same address",
                      ". --resume continues the run as it is, so set "
                      "--simulated-user-api-base-url, or the profile or env file that sets "
                      "EVENWHEN_API_BASE_URL, to the run's", cli_statement=called)
    heard_through = (transcriber or {}).get("base_url")
    if heard_through is not None and settings.transcriber_api_base_url != heard_through:
        called = (f"the run in {run} called the transcriber through {heard_through}, and "
                  f"this command calls it through {settings.transcriber_api_base_url}")
        raise Refusal(f"{called}. A run resumed continues as it was played, at the same address",
                      ". --resume continues the run as it is, so set --transcriber-api-base-url, "
                      "or the profile or env file that sets EVENWHEN_API_BASE_URL, to the run's",
                      cli_statement=called)


def _refuse_other_code(played: Mapping[str, Any], run: Path) -> None:
    """Refuse to resume a run under other code than played it: another
    version of Evenwhen, or, where it runs from a source tree, whose
    version alone does not name its code, another git revision; each named
    both ways. A working tree's uncommitted changes are not compared: the
    flag says only that there were some."""
    then = (played.get("environment") or {}).get("evenwhen")
    now = code_revision.capture_environment()["evenwhen"]
    if then != now:
        raise Refusal(f"the run in {run} was played by Evenwhen {then}, and this is "
                         f"Evenwhen {now}. A run can only be resumed by the code that played it, "
                         "so play a new run")
    if code_revision.SOURCE_TREE not in str(now):
        return
    then_sha = (played.get("code_revision") or {}).get("git_sha")
    now_sha = code_revision.capture_code_revision().get("git_sha")
    if then_sha != now_sha:
        raise Refusal(f"the run in {run} was played by Evenwhen's source tree at "
                         f"{then_sha}, and this is its source tree at {now_sha}. A run can only be "
                         "resumed by the code that played it, so play a new run")


def _where_it_was_played(played: Mapping[str, Any], run: Path) -> str:
    """The package ``run --resume`` resumes the run in ``run`` under where
    no ``--package`` names one: the directory the run's lineage records it
    at. One that is no directory is refused, naming ``--package``: a
    package moved since is named there, and the run resumes under it where
    its fingerprint is the one the run recorded
    (:func:`refuse_another_package`)."""
    where = str(played["package"]["path"])
    if not Path(where).is_dir():
        played_under = (f"the run in {run} was played under the package at {where}, which "
                        "isn't a directory")
        raise Refusal(f"{played_under}. The run resumes under the package where it is now if "
                      "its fingerprint matches the one the run recorded",
                      ". Pass --package naming the package, and the run resumes under it if its "
                      "fingerprint matches the one the run recorded", cli_statement=played_under)
    return where


def _same(dest: str, given: Any, recorded: Any) -> bool:
    """Whether a flag's value is the one the run was played with."""
    if dest == "scenarios":
        return given is None or sorted(given) == sorted(recorded)
    if dest == "breaks":
        return recorded is not False and sorted(set(given)) == sorted(recorded)
    return given == recorded


def _shown(value: Any) -> str:
    return " ".join(value) if isinstance(value, list) else str(value)


def refuse_another_package(package: Package, played: Mapping[str, Any]) -> None:
    """Refuse to resume a run under a package whose files, or the
    standards it adopts, differ from those it was played under, naming
    each."""
    recorded = played["package"]
    if package.identity()["sha256"] == recorded["sha256"]:
        return
    differ = differences(package.identity(), recorded)
    raise Refusal("the package differs from what the run recorded: "
                     f"{', '.join(differ) or 'its fingerprint'}. A run can only be resumed under "
                     "the package it was played with, so play a new run under this one")


def refuse_other_addresses(package: Package, run: Path) -> None:
    """Refuse to resume the run at ``run`` where the package reaches its agent or a hook at
    another address than the run recorded reaching it at, as when ``--origin`` was given to the
    run and not to the resume."""
    recorded_at = run / run_artifacts.REGISTRATION
    if package.registration is None or not recorded_at.is_file():
        return
    recorded = load_json_object(recorded_at, str(recorded_at))
    now = package.registration.document
    moved = [name for name in ("agent", "set_up", "read_records", "tear_down")
             if (recorded.get(name) or {}).get("url") != (now.get(name) or {}).get("url")]
    if moved:
        reached = (f"the run reached {', '.join(moved)} at the addresses in {recorded_at}, and "
                   "this command would reach them elsewhere")
        raise Refusal(f"{reached}. A run resumed reaches them where it was played", ". Resume it "
                      "with the same --origin it was played with, or with none if it had none",
                      cli_statement=reached)


def with_the_played(estimate: Mapping[str, Any],
                    played: Mapping[str, Any]) -> dict[str, Any]:
    """The estimate of resuming a run: the episodes left, played and
    judged, and, under ``played``, the judging of the episodes the run
    already holds that the judge has not answered beside it, since the run is
    judged whole once they are played. Estimates a service gave without what the model calls
    cost hold no ``cost_usd`` to add up."""
    left, held = estimate["estimate"], played["estimate"]
    combined = {**left,
                "played": {key: value for key, value in held.items() if key != "cost_usd"}}
    if "cost_usd" in left or "cost_usd" in held:
        combined["cost_usd"] = {
            **left["cost_usd"],
            **{figure: round(left["cost_usd"][figure] + held["cost_usd"][figure], 6)
               for figure in ("usd_projected", "usd_reserved", "usd_at_the_token_cap")}}
    return {"estimate": combined}


def with_the_held(price: Mapping[str, Any], held_price: Mapping[str, Any]) -> dict[str, Any]:
    """The price of resuming a run: ``price``, of the conversations left to play, with
    ``held_price``, of those it holds, which are judged again with them, under ``held``; and,
    where Evenwhen states the least ceiling of each, the least ceiling of the two together:
    what the run was charged before, as the judging's states it, their likely prices and the
    larger of their largest holds."""
    def added(part: str) -> dict[str, float]:
        mine, theirs = price.get(part) or {}, held_price.get(part) or {}
        return {key: round(float(mine.get(key, 0.0)) + float(theirs.get(key, 0.0)), 6)
                for key in sorted({*mine, *theirs})}

    parts = {part: added(part) for part in ("fee", "models") if part in price or part in held_price}
    resumed = {**price, **parts,
               "usd_likely": round(price["usd_likely"] + held_price["usd_likely"], 6),
               "held": dict(held_price)}
    holds = [(one["largest_hold"], float(one["largest_hold_usd"])) for one in (price, held_price)
             if "largest_hold_usd" in one]
    if not holds:
        return resumed
    return with_the_ceiling(resumed, max(holds, key=lambda one: one[1]),
                            float(held_price.get("charged_usd") or 0.0))
