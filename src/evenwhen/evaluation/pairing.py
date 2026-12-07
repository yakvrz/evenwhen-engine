"""Whether two runs pair, and how: episode by episode, or scenario by scenario.

The pair is the unit. Two runs over the same episodes — the same scenarios,
the same number of each — that played the same conversations, and whose
reports were judged by one package, hold the same inputs episode for episode.
That correspondence makes a paired comparison possible: the same episode,
once under each run, is one matched pair, and a requirement's move across the
pair is a move with the input held still.

What an episode is played from and what it is judged by are held apart, so a
run judged again under an edited package still pairs. Two runs played the
same conversations where they played one package, or where what each recorded
of the package it played agrees on everything an episode is played from:
every file of the package but ``requirements.py``, or every file under
``requirements/``, the files of its references and ``scenarios.py``,
``MANNERS``, and, for every scenario both runs played, the source of its
function. The two reports were judged by one package where they record the
same package fingerprint, and by one judge where they name the same judge —
its model and the effort it reasoned at — and the same prompt version: the
protocol's words are part of the measurement, so two protocols are two
instruments. Runs that differ in any of these are refused, naming what
differs, rather than joined on scenario name alone. The command refuses too
runs played or judged by different versions of Evenwhen, before reading them
here (`evaluation/versions.py`); nothing else is held equal.

Two reports of one run judged apart are refused with the rest, and say so:
what judging the same conversations apart moved is the judging's, and it is
compared pair by pair (`evaluation/judgings_compared.py`, which ``compare
--paired`` gives such reports to) and measured against what was read
(``calibrate --compare``), not here.

Start snapshots are shown, never held equal. Each episode is played on a
fresh account the scenario's body sets up, from a seed that is the same for
the episode in both runs, so a pair starts alike where the setup draws only
from the seed. The setup is the operator's code, and the system names what it
makes, so two runs' start snapshots of one pair need not be equal: the pairs
that did not start alike are counted and listed, with the fields where they
differ, for inspection.

**Two runs of the same scenarios played a different number of times** have
no episode pairs, since a run of two conversations per scenario has no third
or fourth to match a run of four. They are paired by scenario instead: the
scenario is the stratum, and each run's conversations of it are compared with
the other's of the same scenario.

**Two runs that share only some scenarios** are compared on those alone, by
conversation or by scenario as above, and the scenarios only one run played are
named as left out. Two runs that share no scenario are refused.
"""
from __future__ import annotations

import posixpath
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core import command_line
from evenwhen.core.contracts import NO_REASONING, READABLE_REPORT_SCHEMAS, REPORT_SCHEMA
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.refusal import RefusedValue
from evenwhen.environment.states import START
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.judge_setup import judge_effort, judge_models
from evenwhen.package.loaded import PACKAGE_SNAPSHOT_SCHEMA, differences
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.evidence import read_snapshots

#: How two runs are paired: conversation by conversation where they played the
#: same conversations, and scenario by scenario where they played the same
#: scenarios a different number of times.
BY_CONVERSATION, BY_SCENARIO = "conversation", "scenario"


#: The package's files that hold what is judged, its requirements, and
#: scenarios.py, whose scenarios are compared one by one by what each is
#: played from, and its manners together; and the directory every file
#: under which holds what is judged, where a package keeps its requirements
#: in one. The files of its references hold what is judged too.
_JUDGED_MODULES = ("requirements.py", "scenarios.py")


_JUDGED_DIRECTORY = "requirements/"


def pairing_key(episode: Mapping[str, Any]) -> str:
    """The episode's id."""
    key = episode.get("conversation_id")
    if not isinstance(key, str) or not key.strip():
        raise RefusedValue("a paired comparison needs every conversation's id")
    return key


def first_states(run: str | Path) -> dict[str, Mapping[str, Any]]:
    """Each played episode's start snapshot, as its run recorded it."""
    path = Path(run) / run_artifacts.SNAPSHOTS
    return {str(row["episode_id"]): row["state"]
            for row in (read_snapshots(path) if path.exists() else [])
            if row.get("boundary") == START}


def require_their_runs(left: Mapping[str, Any], right: Mapping[str, Any],
                       left_lineage: Mapping[str, Any],
                       right_lineage: Mapping[str, Any]) -> None:
    """Hold each report to the run it belongs to, and each run and report to
    the fingerprint of the package it was played or judged under."""
    for side, report, held in (("left", left, left_lineage),
                               ("right", right, right_lineage)):
        played = (held.get("package") or {}).get("sha256")
        judged = (report.get("package") or {}).get("sha256")
        if not played or not judged:
            raise RefusedValue(f"the {side} run needs the fingerprints of the package it played "
                             "and the package it was judged under")
        run = report.get("run") or {}
        if run.get("run_id") != held.get("run_id") or not run.get("run_id"):
            raise RefusedValue(f"the {side} report belongs to another run")


def how_they_pair(left_lineage: Mapping[str, Any], right_lineage: Mapping[str, Any]
                  ) -> tuple[list[str], str, list[str]]:
    """Every conversation either run played, how the two runs pair, and the
    scenarios both played, which are the ones compared. Over those, they pair
    by conversation where they played the same conversations, and by scenario
    where they played them a different number of times. Two runs that share
    no scenario are refused."""
    left_ids = episode_ids(left_lineage, "left")
    right_ids = episode_ids(right_lineage, "right")
    mine, theirs = played(left_lineage), played(right_lineage)
    if set(left_ids) == set(right_ids) and mine == theirs:
        return sorted(left_ids), BY_CONVERSATION, sorted({one for _, one, _ in mine})
    if not mine or not theirs:
        raise RefusedValue(
            "these runs played different conversations, and the "
            + ("left" if not mine else "right") + " run's lineage doesn't say which scenario "
            "each conversation belongs to, so they can't be paired by scenario either")
    shared = {scenario for _, scenario, _ in mine} & {scenario for _, scenario, _ in theirs}
    if not shared:
        sides = ("these runs share no scenario, so there is nothing to pair. Left: "
                 f"{', '.join(sorted({one for _, one, _ in mine}))}. Right: "
                 f"{', '.join(sorted({one for _, one, _ in theirs}))}")
        play = ". Play the new version on scenarios the baseline played, or compare"
        raise RefusedValue(f"{sides}{play} only its new flags, which needs no pairing",
                           f"{play} with `--new`, which needs no pairing", cli_statement=sides)
    every = sorted(set(left_ids) | set(right_ids))
    if ({one for one in mine if one[1] in shared}
            == {one for one in theirs if one[1] in shared}):
        return every, BY_CONVERSATION, sorted(shared)
    return every, BY_SCENARIO, sorted(shared)


def require_one_play(left_lineage: Mapping[str, Any], right_lineage: Mapping[str, Any],
                     left_package: Mapping[str, Any] | None,
                     right_package: Mapping[str, Any] | None) -> None:
    """Refuse two runs that did not play the same conversations of the scenarios both played,
    from what their lineages and package snapshots record, before either is read through a
    report: judging one again would not make them pair (:func:`require_the_same_play`)."""
    _, _, shared = how_they_pair(left_lineage, right_lineage)
    require_the_same_play(shared, left_lineage, right_lineage, left_package, right_package)


def require_the_same_play(shared: Sequence[str],
                          left_lineage: Mapping[str, Any], right_lineage: Mapping[str, Any],
                          left_package: Mapping[str, Any] | None,
                          right_package: Mapping[str, Any] | None) -> None:
    """Refuse two runs that did not play the same conversations, naming every
    part that differs. Runs of one package played alike. Runs of two are read
    from what each recorded of the package it played: every file but those
    that hold what is judged, its requirements and its references, the
    manners, and each scenario both runs played, by the source of its
    function."""
    played = (left_lineage["package"]["sha256"], right_lineage["package"]["sha256"])
    if played[0] == played[1]:
        return
    two = f"these runs played two packages, {played[0]} and {played[1]}"
    mine = _snapshot(left_package, "left", two)
    theirs = _snapshot(right_package, "right", two)
    referenced = {posixpath.normpath(one["path"])
                  for one in (*mine["references"], *theirs["references"])}
    differ = [f"{name} differs"
              for name in sorted(set(mine["files"]) | set(theirs["files"]))
              if name not in _JUDGED_MODULES and name not in referenced
              and not name.startswith(_JUDGED_DIRECTORY)
              and mine["files"].get(name) != theirs["files"].get(name)]
    if mine["manners"] != theirs["manners"]:
        differ.append("MANNERS differs")
    if mine["tools"] != theirs["tools"]:
        differ.append("TOOLS differs")
    for scenario in shared:
        left_source = _scenario_in(mine, scenario, "left")["source"]
        right_source = _scenario_in(theirs, scenario, "right")["source"]
        if left_source is None or right_source is None:
            differ.append(f"{scenario}: its source is not recorded in both runs, so it cannot "
                          "be compared")
        elif left_source != right_source:
            differ.append(f"{scenario}: its source differs")
    if differ:
        raise RefusedValue(f"{two}, and not the same conversations: " + "; ".join(differ))


def _snapshot(package: Mapping[str, Any] | None, side: str, two: str) -> Mapping[str, Any]:
    """A run's package snapshot, held to the schema this comparison reads."""
    if package is None:
        raise RefusedValue(f"{two}, so what each played is read from its package snapshot, "
                         f"and the {side} run has none")
    if package.get("schema") != PACKAGE_SNAPSHOT_SCHEMA:
        raise RefusedValue(f"{two}, so what each played is read from its package snapshot, "
                         f"and the {side} run's is {package.get('schema')!r}; this "
                         f"comparison reads {PACKAGE_SNAPSHOT_SCHEMA}")
    return package


def _scenario_in(package: Mapping[str, Any], name: str, side: str) -> Mapping[str, Any]:
    """One scenario as a package snapshot records it."""
    for one in package["scenarios"]:
        if one["name"] == name:
            return one
    raise RefusedValue(f"the {side} run played {name!r}, which its package snapshot does not "
                     "declare")


def require_one_judging_package(left: Mapping[str, Any], right: Mapping[str, Any]) -> str:
    """The fingerprint of the package both reports were judged under, or a
    refusal naming the two packages and the files and standards they differ
    in."""
    mine, theirs = left["package"], right["package"]
    if mine["sha256"] == theirs["sha256"]:
        return str(mine["sha256"])
    differ = differences(mine, theirs)
    raise RefusedValue(
        f"these reports were judged under two packages, {mine['sha256']} and "
        f"{theirs['sha256']}" + (f", which differ in {'; '.join(differ)}" if differ else "")
        + "; a paired comparison reads two reports judged under one package: judge both runs "
        "under the same package and compare the reports it writes")


#: What judging a run again costs where the answers are already kept.
_REUSED = (f"Answers a run already has from that judge under {PROTOCOL_VERSION} are "
           "reused and not paid for again")


def _one_run(left: Mapping[str, Any], right: Mapping[str, Any], *,
             command: bool = True) -> str:
    """Where the two reports are of one run judged apart, why a paired
    comparison does not read them and what does, naming the command that does where
    ``command``; otherwise nothing. Judged again alike, the run would only be compared with
    itself."""
    run = (left.get("run") or {}).get("run_id")
    if not run or run != (right.get("run") or {}).get("run_id"):
        return ""
    how = ("use `evenwhen calibrate --package <package> --run <run> --compare <first> <second>`, "
           "with" if command else "calibrate the run comparing")
    return (f"Both reports are of run {run}, judged separately. A paired comparison needs two "
            "runs judged the same way, so that any change it finds comes from the agent. To "
            f"measure a change in judging on the same conversations against labels, {how} two "
            f"reports of {REPORT_SCHEMA}")


def require_this_schema(left: Mapping[str, Any], right: Mapping[str, Any]) -> None:
    """Refuse a report of another schema, naming each, and never read it as
    this one: a report that records no prompt version is never taken to
    match the other side's."""
    other = [(side, report.get("schema")) for side, report in (("left", left),
                                                                ("right", right))
             if report.get("schema") not in READABLE_REPORT_SCHEMAS]
    if not other:
        return
    said = " and ".join(f"the {side} report is {schema!r}" for side, schema in other)
    said += f", and this comparison reads {REPORT_SCHEMA}."
    one_run = _one_run(left, right)
    if one_run:
        raise RefusedValue(f"{said} {_one_run(left, right, command=False)}",
                           cli_statement=f"{said} {one_run}")
    runs = "both runs" if len(other) == 2 else f"the {other[0][0]} run"
    judged = (f"the judge that judged {'each' if len(other) == 2 else 'it'}, and compare the "
              f"result. {_REUSED}")
    never = (" A report of another schema isn't read as this one, so a report with no prompt "
             f"version never matches the other side: judge {runs} again with")
    raise RefusedValue(f"{said}{never} {judged}",
                       cli_statement=f"{said}{never} `evenwhen judge` and {judged}")


def require_one_judge(left: Mapping[str, Any], right: Mapping[str, Any]) -> dict[str, str]:
    """The judge both reports were judged by, and the protocol they were asked
    under, or a refusal naming what differs and which run to judge again, with which models, so that
    the two match."""
    mine, theirs = _judge_of(left, "left"), _judge_of(right, "right")
    protocols = (str(left["prompt_version"]), str(right["prompt_version"]))
    if mine == theirs and protocols[0] == protocols[1]:
        return {"judged_by": judge_name(*mine) if mine[0] else "", "prompt_version": protocols[0]}
    differ = []
    if mine != theirs:
        differ.append(f"the judge, {_judge_said(mine)} on the left and {_judge_said(theirs)} "
                      "on the right")
    if protocols[0] != protocols[1]:
        differ.append(f"the prompt version, {protocols[0]} on the left and {protocols[1]} on the "
                      "right")
    apart = "these reports were judged apart: " + "; ".join(differ)
    one_run = _one_run(left, right)
    if one_run:
        raise RefusedValue(f"{apart}. {_one_run(left, right, command=False)}",
                           cli_statement=f"{apart}. {one_run}")
    reads = ". A paired comparison reads two reports judged by one judge under one prompt version"
    raise RefusedValue(f"{apart}{reads}: {_how_to_match(mine, theirs, protocols, False)}. "
                       f"{_REUSED}",
                       cli_statement=f"{apart}{reads}: "
                       f"{_how_to_match(mine, theirs, protocols, True)}. {_REUSED}")


def _how_to_match(mine: tuple[str, str], theirs: tuple[str, str], protocols: tuple[str, str],
                  command: bool) -> str:
    """Which run to judge again, and with which judge, for the two reports, judged by ``mine``
    and ``theirs`` under ``protocols``, to match, naming the command that judges where
    ``command``."""
    stale = [side for side, protocol in zip(("left", "right"), protocols, strict=True)
             if protocol != PROTOCOL_VERSION]
    if not stale:
        how = "judge " + ", or ".join(
            f"the {side} run again with {_judge_flags(judge, command)}"
            for side, judge in (("left", theirs), ("right", mine)) if judge[0])
        return how + ", and compare the report it writes"
    if len(stale) == 1:
        other, own = (theirs, mine) if stale == ["left"] else (mine, theirs)
        return (f"judge the {stale[0]} run again with "
                f"{_judge_flags(other if other[0] else own, command)}, which asks under "
                f"{PROTOCOL_VERSION}, and compare the report it writes")
    return (f"judge both runs again with one judge, such as "
            f"{_judge_flags(mine if mine[0] else theirs, command)}, which asks under "
            f"{PROTOCOL_VERSION}, and compare the reports it writes")


def _judge_of(report: Mapping[str, Any], side: str) -> tuple[str, str]:
    """A report's judge: its model and the effort it reasoned at, empty
    where the report names none."""
    models = judge_models(report)
    if len(models) > 1:
        raise RefusedValue(f"the {side} report names several judges; a paired comparison reads "
                         "a report judged by one")
    return (models[0], judge_effort(report, models[0])) if models else ("", NO_REASONING)


def _judge_said(judge: tuple[str, str]) -> str:
    """A judge by name, or that none is named."""
    return judge_name(*judge) if judge[0] else "none named"


def _judge_flags(judge: tuple[str, str], command: bool = True) -> str:
    """The command that judges a run by ``judge``, as far as it is named; without ``command``,
    the judge by name."""
    if not command:
        return f"the judge {judge_name(*judge)}" if judge[0] else "a judge"
    named = ["--judge-model", judge[0], "--judge-reasoning-effort", judge[1]] if judge[0] else []
    return f"`{command_line.command(['evenwhen', 'judge', *named])}`"


def played(held: Mapping[str, Any]) -> set[tuple[str, str, int]]:
    """The episodes a run played, each by its id, its scenario and its
    number among that scenario's."""
    return {(one["episode"], one["scenario"], one["number"])
            for one in (held.get("played") or {}).get("episodes") or ()}


#: How one pair's first states stand between the two runs.
EQUAL, DIFFER, NOT_OBSERVED = "equal", "differ", "not_observed"


def first_states_compared(played: set[tuple[str, str, int]],
                          left: Mapping[str, Mapping[str, Any]],
                          right: Mapping[str, Mapping[str, Any]]
                          ) -> list[dict[str, Any]]:
    """The start snapshots of every conversation both runs played, the one
    run's beside the other's: equal, differing, or not observed where either
    run has no start snapshot of it. A pair that differs names the paths
    where both hold a value and the values differ, ``differ_at``, and the
    paths only one side holds, a key or a list of another length,
    ``one_side_only_at``."""
    compared: list[dict[str, Any]] = []
    for episode, scenario, number in sorted(played, key=lambda one: (one[1], one[2])):
        mine, theirs = left.get(episode), right.get(episode)
        values: list[str] = []
        shapes: list[str] = []
        if mine is not None and theirs is not None:
            _where_they_differ(mine, theirs, "", values, shapes)
        compared.append({
            "conversation_id": episode, "scenario": scenario, "number": number,
            "first_states": (NOT_OBSERVED if mine is None or theirs is None
                             else DIFFER if values or shapes else EQUAL),
            "differ_at": values, "one_side_only_at": shapes})
    return compared


def _where_they_differ(left: Any, right: Any, path: str, values: list[str],
                       shapes: list[str]) -> None:
    """The paths at which two states differ, added to ``values`` where both
    hold a value of their own and the values differ, and to ``shapes`` where
    one side holds a key the other doesn't, or a list of another length, or
    the two hold values of different kinds."""
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        for key in sorted(set(left) | set(right)):
            here = f"{path}.{key}" if path else str(key)
            if key not in left or key not in right:
                shapes.append(here)
            else:
                _where_they_differ(left[key], right[key], here, values, shapes)
        return
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            shapes.append(path)
            return
        for index, (mine, theirs) in enumerate(zip(left, right, strict=True)):
            _where_they_differ(mine, theirs, f"{path}[{index}]", values, shapes)
        return
    if isinstance(left, (Mapping, list)) or isinstance(right, (Mapping, list)):
        shapes.append(path)
        return
    if not (left == right and isinstance(left, bool) == isinstance(right, bool)):
        values.append(path)


def episode_ids(held: Mapping[str, Any], side: str) -> list[str]:
    values = held.get("episodes")
    if (not isinstance(values, list) or not values
            or any(not isinstance(value, str) or not value for value in values)):
        raise RefusedValue(f"the {side} run's lineage names no valid conversation ids")
    if len(values) != len(set(values)):
        raise RefusedValue(f"the {side} run's lineage repeats a conversation id")
    return values


def episodes_by_key(report: Mapping[str, Any],
                    side: str) -> dict[str, Mapping[str, Any]]:
    by_key: dict[str, Mapping[str, Any]] = {}
    for episode in report["conversations"]:
        key = pairing_key(episode)
        if key in by_key:
            raise RefusedValue(f"the {side} run has two conversations with the ID {key!r}")
        by_key[key] = episode
    return by_key


def scenarios_compared(left_lineage: Mapping[str, Any],
                       right_lineage: Mapping[str, Any]) -> list[str]:
    """The scenarios a paired comparison of the two runs covers: those both played."""
    return how_they_pair(left_lineage, right_lineage)[2]


def in_scenarios(by_key: Mapping[str, Mapping[str, Any]], scenarios: Sequence[str]
                 ) -> dict[str, Mapping[str, Any]]:
    """A report's conversations of the scenarios given."""
    return {key: one for key, one in by_key.items() if one.get("scenario") in scenarios}


def by_scenario(by_key: Mapping[str, Mapping[str, Any]]
                ) -> dict[str, list[Mapping[str, Any]]]:
    """A report's conversations grouped by scenario, each group in id order."""
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for key in sorted(by_key):
        groups.setdefault(str(by_key[key]["scenario"]), []).append(by_key[key])
    return groups
