"""What a job asks of the estimate, and what comes back.

A job asks what a run will cost before it is played, and what judging the conversations a run
holds will cost, before any model is called. The request is plain data: the package as JSON
holds it (:meth:`~evenwhen.package.loaded.Package.as_json`), the models of each stage, and what
each rule's code met on the conversations to estimate: the dry run's synthetic conversations for
a run, the conversations the run holds for a judging. What comes back is the figures the job
shows and reserves under a budget.

The estimate writes the judge's prompts to count and size them, and reads the record of the
package's earlier runs: their model calls, the replies saved for their prompts and the
projections of their passes. A run is named by its identifier. The estimate is
:class:`~evenwhen.estimates.in_process.InProcessEstimates`.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple, Protocol

from evenwhen.core.contracts import BRIEF_CHECK_STAGE, HEARING_STAGE, JUDGE_STAGE
from evenwhen.evaluation.judge_interface import ConversationToJudge, RuleToJudge
from evenwhen.package.running import Fault


class PricedModel(NamedTuple):
    """A model as the estimate prices it: its model, the dialect its route speaks
    (:mod:`~evenwhen.core.route_dialects`), the effort it reasons at and its reply budget."""

    model: str
    route_dialect: str
    reasoning_effort: str
    max_tokens: int


@dataclass(frozen=True)
class PricedJudges:
    """The judging models of a run as the estimate prices them: the judge, whose ``model`` is
    None where the run names no judge, and the brief check, the audio judge and the second
    pass, each None where the run has none."""

    judge: PricedModel
    brief_check: PricedModel | None = None
    hearing: PricedModel | None = None
    second_pass: PricedModel | None = None


#: Each stage whose calls a pass sends under one routing session, by the
#: block of the estimate that prices it.
PRICED_IN_ONE_SESSION = (("judging", JUDGE_STAGE), ("brief_checking", BRIEF_CHECK_STAGE),
                          ("hearing", HEARING_STAGE))


@dataclass(frozen=True)
class SyntheticConversation:
    """One synthetic conversation of the dry run (`package/synthetic.py`): its turns, its
    snapshots and, spoken, when it ended; for each tool call, in order, whether it succeeded,
    or the fault the tool's ``succeeded_when`` raised; and each rule whose code, run on it with
    no model, reached ``judge()``, with the moments it handed on, in the order of the
    package's rules."""

    turns: tuple[Mapping[str, Any], ...]
    snapshots: tuple[Any, ...]
    ended: float | None
    succeeded: tuple[bool | Fault, ...]
    asked: tuple[RuleToJudge, ...]


@dataclass(frozen=True)
class RunToEstimate:
    """A run of one conversation of each of ``scenarios``, before it is played: the package as
    JSON holds it, the simulated user's model and the judging models, the turn limit of a written
    conversation and the time limit of a call, the dry run's synthetic conversations, and the
    transcriber's model of a spoken run, None for a written one."""

    package: Mapping[str, Any]
    scenarios: tuple[str, ...]
    counterpart: PricedModel
    judges: PricedJudges
    max_turns: int
    max_call_seconds: float
    synthetic: tuple[SyntheticConversation, ...]
    transcriber: str | None = None


@dataclass(frozen=True)
class JudgingToEstimate:
    """A judging pass over the conversations a run holds, each as the judge is asked it, with
    the rules the pass puts to the judge on it: the package as JSON holds it; ``run`` the run's
    identifier, which names the record of it, its calls' recordings among it; how many conversations
    the run holds, ``played``; the identifier of the run it was carried from, whose record alone
    measures it, None where it was not carried; the judging models and how many calls the pass makes
    at once. ``tried`` where another part of the same estimate prices the smoke test's calls
    already."""

    package: Mapping[str, Any]
    run: str
    played: int
    carried_from: str | None
    conversations: tuple[ConversationToJudge, ...]
    judges: PricedJudges
    at_once: int = 1
    tried: bool = False


class Estimating(Protocol):
    """The estimate a job asks."""

    def run(self, request: RunToEstimate) -> dict[str, Any]:
        """What the run's model calls will cost, by stage: ``{"estimate": {...}}``."""
        ...

    def judging(self, request: JudgingToEstimate) -> dict[str, Any]:
        """What the judging pass's model calls will cost, by stage: ``{"estimate": {...}}``."""
        ...

    def passed(self, run: str, asked_in: str, estimate: Mapping[str, Any]) -> None:
        """The pass over the run of identifier ``run`` begun at ``asked_in`` completed under
        ``estimate``, so later estimates measure what it billed beside what it was projected
        at."""
        ...
