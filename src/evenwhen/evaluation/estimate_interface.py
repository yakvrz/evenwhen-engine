"""What a job asks of the estimate, and what comes back.

A job asks what a run will cost before it is played, and what judging the conversations a run
holds will cost, before any model is called. The request is plain data: the package as JSON
holds it (:meth:`~evenwhen.package.loaded.Package.as_json`), the models of each stage, the rate
card, and what each rule's code met on the conversations to price, run on the job's side, as a
judging pass sends it to the judge: the dry run's synthetic conversations for a run, the
conversations the run holds for a judging. What comes back is the figures the job shows, holds
the run to a price limit by, and reserves under a grant.

No prompt crosses: the estimate writes the judge's prompts to count and size them, behind this
interface, and reads Evenwhen's record of the package's earlier runs there: their model calls,
the replies saved for their prompts and the projections of their passes. A run is named by its
identifier. An estimate that reaches Evenwhen's service raises
:class:`~evenwhen.episodes.stops.ServiceFailed` where the service could not be reached or broke
off. The estimate in the engine's process is
:class:`~evenwhen.estimates.in_process.InProcessEstimates`, and every value has a JSON form
(`evaluation/estimate_json.py`).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple, Protocol

from evenwhen.core.contracts import BRIEF_CHECK_STAGE, HEARING_STAGE, JUDGE_STAGE
from evenwhen.core.pricing import Rates
from evenwhen.evaluation.judge_interface import ChargedSoFar, ConversationToJudge, RuleToJudge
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
    JSON holds it, the simulated user's model and the judging models, the turn limit of a
    written conversation and the time limit of a call, the rate card, the dry run's synthetic
    conversations, and the transcriber's model of a spoken run, None for a written one."""

    package: Mapping[str, Any]
    scenarios: tuple[str, ...]
    counterpart: PricedModel
    judges: PricedJudges
    max_turns: int
    max_call_seconds: float
    rates: Rates
    synthetic: tuple[SyntheticConversation, ...]
    transcriber: str | None = None


@dataclass(frozen=True)
class JudgingToEstimate:
    """A judging pass over the conversations a run holds, each as the judge is asked it, with
    the rules the pass puts to the judge on it: the package as JSON holds it; ``run`` the run's
    identifier, which names Evenwhen's record of it, its calls' recordings among it; how many
    conversations the run holds, ``played``; the identifier of the run it was carried from, whose
    record alone measures it, None where it was not carried; the judging models, the rate card and
    how many calls the pass makes at once. ``so_far`` is what the run is charged before the pass, as
    the developer's side reads it, so that what the run holds that its reports have not charged yet
    counts into the price, as a pass that writes the run's report is charged it; None for a sample's
    pass, which is not. ``tried`` where another part of the same estimate prices the smoke test's
    calls already."""

    package: Mapping[str, Any]
    run: str
    played: int
    carried_from: str | None
    conversations: tuple[ConversationToJudge, ...]
    judges: PricedJudges
    rates: Rates
    at_once: int = 1
    so_far: ChargedSoFar | None = None
    tried: bool = False


class Estimating(Protocol):
    """The estimate a job asks."""

    def run(self, request: RunToEstimate) -> dict[str, Any]:
        """What the run will cost: ``{"estimate": {...}}``, with its ``price`` at the rate card
        and what its model calls cost Evenwhen, by stage."""
        ...

    def judging(self, request: JudgingToEstimate) -> dict[str, Any]:
        """What the judging pass will cost Evenwhen, by stage: ``{"estimate": {...}}``."""
        ...

    def price(self, request: JudgingToEstimate) -> dict[str, Any]:
        """What the judging pass can add to the run's price at the rate card: Evenwhen's fee,
        ``usd_likely`` and ``usd_upper_bound`` under ``fee``, each from what the run holds that no
        report has charged where the request says what it is charged so far; and the models'
        likely cost under ``models``."""
        ...

    def passed(self, run: str, asked_in: str, estimate: Mapping[str, Any]) -> None:
        """The pass over the run of identifier ``run`` begun at ``asked_in`` completed under
        ``estimate``, so later estimates measure what it billed beside what it was projected
        at."""
        ...
