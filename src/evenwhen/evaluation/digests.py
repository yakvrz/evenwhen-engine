"""What a reading is tied to: the content digests of a conversation and of a requirement.

A row of the table of readings (`evaluation/readings.py`) is tied to the conversation and the
requirement by their content digests, so it stands on every run holding them:
:func:`conversation_digest`, since an episode's id repeats across runs, and
:func:`requirement_digest`, its statement and the documents it is given, so a changed word leaves
the reading behind by itself, and what only shows what happened, the instructions, the tools'
descriptions and the records, can change without leaving it.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from evenwhen.core.json_contracts import canonical_json, sha256_text
from evenwhen.package.recorded import judged_turns

#: What a turn holds of the conversation: what was said, done and told, and,
#: spoken, when. How long a call took and what traced it are not the
#: conversation.
_TURN_CONTENT = ("sender", "text", "calls", "instructions", "tools", "started", "ended",
                 "silence_before", "overlaps")


def conversation_digest(row: Mapping[str, Any], snapshots: Sequence[Any]) -> str:
    """The digest of what happened in one episode, ``row`` its row and
    ``snapshots`` its records in the order they were taken: the turns its
    judging reads and the records. Equal for a recording and its carried
    copy, and different for two runs' episodes that share an id."""
    return sha256_text(canonical_json({
        "turns": [{field: turn[field] for field in _TURN_CONTENT if field in turn}
                  for turn in judged_turns(row)],
        "records": list(snapshots)}))


def requirement_digest(statement: str, references: Iterable[Mapping[str, Any]]) -> str:
    """The digest of what a requirement says: its statement and the documents
    it is given, each ``{name, text}``. Nothing else on its page enters it: what
    only shows what happened can change without leaving a reading behind."""
    return sha256_text(canonical_json({
        "statement": statement,
        "references": [{"name": one["name"], "text": one["text"]} for one in references]}))


def digest_of(requirement: Any) -> str:
    """The digest of a requirement of a package."""
    return requirement_digest(requirement.statement, [{"name": held.name, "text": str(held)}
                                                      for held in requirement.references])


def package_requirements(package: Any) -> dict[str, Any]:
    """Each requirement of the package by its digest."""
    return {digest_of(one): one for one in package.requirements}


def report_requirements(report: Mapping[str, Any]) -> dict[str, str]:
    """Each requirement a report judged by its name, as its digest: its
    statement and the references it was given, as the report holds them."""
    texts = {one["name"]: one for one in report.get("references") or ()}
    return {one["requirement"]: requirement_digest(one["statement"],
                                                   [texts[name] for name in one["given"]])
            for one in report["requirements"]}
