"""What changed on the agent's side between two versions, read from what it reported on its turns
(:func:`agent_changes`): its instructions, the first each side reported, as a diff; its tools'
declarations, added, removed and changed; and the models its spans named. Of the baseline's
scenarios the candidate did not play, each whose baseline conversations called a tool whose
declaration changed or was removed is listed as one the change may affect. Both are for reading,
and refuse nothing.

A scenario a baseline run played from other source than the candidate's runs, by their package
snapshots, changed (:func:`changed_scenario`): its conversations there show another situation. A
rule whose passage, as the earlier version cited it, is no longer in this version's text of the
document it cites is listed for review (:func:`citations_changed`).
"""
from __future__ import annotations

import difflib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.core.data import read_jsonl
from evenwhen.evaluation.judged_pairs import JudgedPair
from evenwhen.package.citations import AGENTS_INSTRUCTIONS
from evenwhen.package.citations import changed as passages_changed
from evenwhen.runs import artifacts as run_artifacts


def _scenario_sources(run: Path) -> dict[str, str]:
    """The source each scenario of the run's package snapshot is played from, by its name; none
    where the run holds no snapshot or the snapshot records no source."""
    path = run / run_artifacts.PACKAGE_SNAPSHOT
    if not path.is_file():
        return {}
    held = json.loads(path.read_text(encoding="utf-8"))
    return {str(one["name"]): str(one["source"]) for one in held.get("scenarios") or ()
            if one.get("source")}


def changed_scenario(runs: Sequence[Path], candidate_runs: Sequence[Path]
                     ) -> Callable[[Path, str], bool]:
    """Whether a baseline run's scenario was played from a source the candidate's runs don't
    play it from, as ``(run, scenario) -> bool``. A scenario either side records no source for
    is taken as unchanged."""
    now: dict[str, set[str]] = {}
    for run in candidate_runs:
        for name, source in _scenario_sources(run).items():
            now.setdefault(name, set()).add(source)
    was = {run: _scenario_sources(run) for run in runs}

    def changed(run: Path, scenario: str) -> bool:
        source = was[run].get(scenario)
        return source is not None and scenario in now and source not in now[scenario]

    return changed


def agent_side(runs: Sequence[Path]) -> dict[str, Any]:
    """What one side's conversations recorded of the agent, from its turns: each run's distinct
    instruction texts, in the order reported; each tool's declaration, the first reported under
    its name; the models its spans named; and the tools each conversation called, by its id."""
    texts: dict[str, list[str]] = {}
    tools: dict[str, Mapping[str, Any]] = {}
    models: set[str] = set()
    called: dict[tuple[Path, str], set[str]] = {}
    for run in runs:
        held = texts.setdefault(str(run), [])
        for row in read_jsonl(run / run_artifacts.EPISODES):
            for turn in row.get("turns") or ():
                if turn.get("sender") != AGENT_SENDER:
                    continue
                told = turn.get("instructions")
                if isinstance(told, str) and told and told not in held:
                    held.append(told)
                for tool in turn.get("tools") or ():
                    tools.setdefault(str(tool["name"]), tool)
                models |= {str(one["model"]) for one in turn.get("model_calls") or ()
                           if one.get("model")}
                called.setdefault((run, str(row.get("episode"))), set()).update(
                    str(one.get("name")) for one in turn.get("calls") or () if one.get("name"))
    return {"texts": texts, "tools": tools, "models": sorted(models), "called": called}


def _parameters(tool: Mapping[str, Any]) -> dict[str, str]:
    """A tool's parameters as its declaration gives them: each one's description, by name."""
    return {str(one["name"]): str(one.get("description") or "")
            for one in tool.get("parameters") or ()}


def _tool_changed(name: str, was: Mapping[str, Any], now: Mapping[str, Any]
                  ) -> dict[str, Any] | None:
    """What changed in one tool's declaration between the two versions: its description, and
    its parameters added, removed and described differently. None where nothing did."""
    before, after = _parameters(was), _parameters(now)
    described = (str(was.get("description") or ""), str(now.get("description") or ""))
    changed = {"name": name,
               "description": ({"baseline": described[0], "candidate": described[1]}
                               if described[0] != described[1] else None),
               "parameters_added": sorted(after.keys() - before.keys()),
               "parameters_removed": sorted(before.keys() - after.keys()),
               "parameters_changed": [{"name": one, "baseline": before[one],
                                       "candidate": after[one]}
                                      for one in sorted(before.keys() & after.keys())
                                      if before[one] != after[one]]}
    return changed if (changed["description"] or changed["parameters_added"]
                       or changed["parameters_removed"] or changed["parameters_changed"]) else None


def agent_changes(was: Mapping[str, Any], now: Mapping[str, Any]) -> dict[str, Any]:
    """What changed on the agent's side between two versions, each as :func:`agent_side` reads
    it: whether either ``recorded`` instructions or tools; the ``instructions`` each first
    reported, with a unified diff of the two and each run that reported more than one text;
    the ``tools`` added, removed and changed (:func:`_tool_changed`); and the ``models`` each
    side's spans named. Instructions or tools only one side recorded are not compared, and each
    says which sides recorded it, ``recorded_by``, since a side that recorded none says nothing of
    what the agent was given."""
    def first(side: Mapping[str, Any]) -> str:
        return next((held[0] for held in side["texts"].values() if held), "")

    def by(held: tuple[Any, Any]) -> list[str]:
        return [side for side, one in zip(("baseline", "candidate"), held, strict=True) if one]

    before, after = first(was), first(now)
    both = bool(before and after)
    diff = "\n".join(difflib.unified_diff(before.splitlines(), after.splitlines(),
                                          "earlier version", "this version", lineterm=""))
    several = [{"side": side, "run": run, "texts": len(held)}
               for side, held_by in (("baseline", was["texts"]), ("candidate", now["texts"]))
               for run, held in held_by.items() if len(held) > 1]
    tools_before, tools_after = was["tools"], now["tools"]
    compared = bool(tools_before and tools_after)
    changed = [one for name in sorted(tools_before.keys() & tools_after.keys())
               if (one := _tool_changed(name, tools_before[name], tools_after[name]))]
    return {"recorded": bool(before or after or tools_before or tools_after),
            "instructions": {"recorded_by": by((before, after)), "baseline": before,
                             "candidate": after, "changed": both and before != after,
                             "diff": diff if both else "", "several": several},
            "tools": {"recorded_by": by((tools_before, tools_after)),
                      "added": sorted(tools_after.keys() - tools_before.keys()) if compared else [],
                      "removed": (sorted(tools_before.keys() - tools_after.keys()) if compared
                                  else []),
                      "changed": changed},
            "models": {"baseline": was["models"], "candidate": now["models"]}}


def played_under(side: Sequence[tuple[str, Path, Mapping[str, Any]]]) -> Mapping[str, Any]:
    """The report a side's first run was judged with under the package it was played with: its
    own ``report.json`` where it has one, else the report compared."""
    path = side[0][1] / run_artifacts.REPORT
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else side[0][2]


def _cited(report: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """Each rule's citation in ``report``, by the rule's name."""
    return {str(one["requirement"]): dict(one["citation"])
            for one in report.get("requirements") or () if one.get("citation")}


def _texts(report: Mapping[str, Any], instructions: str) -> dict[str, str]:
    """Each document a citation can name, by its name as the report gives it, folded for
    matching: the report's references, and the agent's ``instructions`` where recorded."""
    texts = {_folded(str(one["name"])): str(one.get("text") or "")
             for one in report.get("references") or ()}
    if instructions:
        texts[_folded(AGENTS_INSTRUCTIONS)] = instructions
    return texts


def _folded(name: str) -> str:
    return " ".join(name.split()).casefold()


def citations_changed(was: Mapping[str, Any], now: Mapping[str, Any],
                      changes: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each rule whose passage, as the earlier version cited it, isn't in this version's text of
    the document it cites, where this version still cites the rule the same way: ``was`` the
    report the earlier version was judged with under its own package, ``now`` this version's. A
    rule whose citation this version changed has been reviewed, and isn't listed. The agent's
    instructions are compared only where both versions recorded them."""
    instructions = changes["instructions"]
    both = len(instructions["recorded_by"]) == 2
    before = _cited(was)
    after = _cited(now)
    kept = {rule: {**cited, "document": _folded(cited["document"])}
            for rule, cited in before.items() if after.get(rule) == cited}
    if not both:
        kept = {rule: cited for rule, cited in kept.items()
                if cited["document"] != _folded(AGENTS_INSTRUCTIONS)}
    found = passages_changed(kept, _texts(was, instructions["baseline"] if both else ""),
                              _texts(now, instructions["candidate"] if both else ""))
    return [{"requirement": one.rule, "document": before[one.rule]["document"],
             "passage": one.passage, "now": list(one.around)} for one in found]


def may_be_affected(unplayed: Sequence[str], changes: Mapping[str, Any],
                    pairs: Sequence[tuple[Path, JudgedPair]],
                    called: Mapping[tuple[Path, str], set[str]],
                    covers: Mapping[str, Sequence[str]],
                    cited: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each scenario of ``unplayed`` whose baseline conversations, ``pairs``, called a tool whose
    declaration changed or was removed, with those tools, ``called`` holding the tools each
    conversation called; or that covers, as ``covers`` gives each scenario's rules, a rule whose
    cited passage changed, ``cited``, with those rules."""
    touched = {*changes["tools"]["removed"], *(one["name"] for one in changes["tools"]["changed"])}
    reworded = {str(one["requirement"]) for one in cited}
    by_scenario: dict[str, set[str]] = {}
    for run, pair in pairs:
        scenario = str(pair.episode["scenario"])
        if scenario in unplayed:
            by_scenario.setdefault(scenario, set()).update(
                called.get((run, str(pair.episode["conversation_id"])), set()) & touched)
    rules = {scenario: sorted(set(covers.get(scenario, ())) & reworded) for scenario in unplayed}
    return [{"scenario": scenario, "tools": sorted(by_scenario.get(scenario, ())),
             "rules": rules[scenario]}
            for scenario in sorted(unplayed) if by_scenario.get(scenario) or rules[scenario]]
