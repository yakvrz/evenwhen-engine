"""What a judging pass asks of the judge, and what the judge gives back.

A pass runs every rule's code on every conversation it judges. What code leaves open, the judge
reads against the conversation, and where a brief check is set it reads each conversation
against the simulated user's brief. The request is plain data that is JSON as it stands: the
package's declarations the judge reads, and for each conversation its row and snapshots,
whether each tool call succeeded, the rules still open with the moments their code handed on,
and whether its brief is checked. The rules the package takes from a standard by name go up by
name with the values it sets them (:attr:`PackageFacts.taken`), and their code runs behind the
judge, on the conversation, its calls and its records as the request carries them: what each
met comes back beside the judge's results (:attr:`ConversationJudged.taken`). The judge gives
back each conversation's results as soon as they are all in, so the pass records them as they
come and a stopped pass keeps what came.

No prompt, and nothing of how one is written, crosses: the judge writes and asks its prompts,
finds each quote, and keeps its own record of the run, which the developer's side never reads,
found by the run's identifier (`evaluation/run_records.py`). A stop the developer's side asks
for crosses as data: the deadline and what the calls may bill go up with the request, and a
caller's cancelling, as a message (:meth:`Judging.stop`). A judge that reaches Evenwhen's service
raises :class:`~evenwhen.episodes.stops.ServiceFailed` where the service could not be reached or
broke off the pass, which stops it to be judged again. The judge in the engine's process is
:class:`~evenwhen.evaluation.judge_in_process.InProcessJudge`, and every value has a JSON form
(`evaluation/judging_json.py`).
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from evenwhen.core.pricing import Rates
from evenwhen.core.quotes import Quote
from evenwhen.package.library import TakenRule
from evenwhen.package.running import Fault, Run, stated_with

#: How the judge's side runs the code of a rule taken by name before it is asked it: first,
#: asking it only where its code leaves it open; or for its moments alone, asking it whatever its
#: code decides, as a selection's pair is read alone.
TAKEN_CODE_FIRST, TAKEN_READ_ALONE = "code_first", "read_alone"


@dataclass(frozen=True)
class PackageFacts:
    """What the judge reads of the package: ``AGENT_NAME`` and ``SIMULATED_USER_NAME``,
    ``TOOLS`` without any ``succeeded_when``, ``RECORDS``, the silence that ends an utterance
    of a spoken conversation, None where the package declares none; the documents its rules
    name, each as :func:`~evenwhen.package.host.reference_as_json` writes it, the first of each
    name in the order of its rules; and whether any of its rules is given the agent's
    instructions. The last two fix the reply every prompt of a conversation asks for, whichever
    rule it asks of. ``taken`` names each rule the package takes from a standard by name, with
    the values it sets it."""

    names: tuple[str, str]
    tools: Mapping[str, Mapping[str, Any]]
    records: Mapping[str, Any]
    turn_silence: float | None
    references: tuple[Mapping[str, Any], ...]
    instructions: bool
    taken: tuple[TakenRule, ...] = ()


@dataclass(frozen=True)
class MomentToJudge:
    """One moment a rule's code handed on (``judge(*events, found=...)``): the events it is in,
    by the names their checks give them, and what the code ``found`` there, naming the agent
    ``{agent}`` and the person ``{person}``."""

    events: tuple[str, ...]
    found: str

    def said(self, names: tuple[str, str]) -> str:
        """What the code found, the agent and the person named by ``names``."""
        return stated_with(self.found, names)


@dataclass(frozen=True)
class RuleToJudge:
    """A rule its code left open on a conversation: its name and statement, the names of the
    documents it is given, whether it is given the agent's instructions and a spoken
    conversation's recording, and the moments its code handed on, in order. A rule taken from a
    standard by name, whose code the developer's side doesn't run, is put with none, and
    ``taken`` says how the judge's side runs its code first (:data:`TAKEN_CODE_FIRST`,
    :data:`TAKEN_READ_ALONE`); it is empty for a rule of the package's own."""

    name: str
    statement: str
    references: tuple[str, ...]
    instructions: bool
    recording: bool
    moments: tuple[MomentToJudge, ...] = ()
    taken: str = ""


@dataclass(frozen=True)
class ConversationToJudge:
    """One conversation to judge: its ID; its row of the run's conversations and its
    snapshots, in the order taken; for each tool call, in order, whether it succeeded, or the
    fault the tool's ``succeeded_when`` raised; the rules its code left open; whether its brief
    is checked, and the situation its scenario is built around, None where the package no
    longer has the scenario. ``given_recording`` holds, for each rule judged on it, open or
    settled by its code, whether the rule is given the recording: who a prompt of the pass can
    go to is known before any rule's code runs."""

    conversation: str
    row: Mapping[str, Any]
    snapshots: tuple[Any, ...]
    succeeded: tuple[bool | Fault, ...]
    rules: tuple[RuleToJudge, ...]
    brief: bool
    situation: str | None
    given_recording: tuple[bool, ...]


@dataclass(frozen=True)
class ChargedSoFar:
    """What a run is charged before a pass, as the developer's side reads it from the run: what
    its played conversations come to at the rate card, its simulated user's replies or its
    calls' seconds, nothing where the run was carried from another, which charged them
    (:func:`~evenwhen.evaluation.charged_so_far.played_usd`); and what the run's reports have
    charged in all."""

    played_usd: float
    charged_usd: float


@dataclass(frozen=True)
class PriceCeiling:
    """The most the run may be charged, in dollars, the rate card it is charged at, and what it
    is charged so far, None for a sample's pass, which counts nothing from before it. What the
    run holds beyond what its reports charged counts toward the limit: its played conversations,
    and each rule's prompt the judge has answered on it. A rule's first prompt on a conversation
    whose charge would take it over the limit is not asked."""

    limit_usd: float
    rates: Rates
    so_far: ChargedSoFar | None


@dataclass(frozen=True)
class DeadlineLeft:
    """The deadline a pass is asked under: the seconds it has from when the request is sent, and
    the seconds after them a stopped pass has to give back what it judged."""

    seconds: float
    grace: float


@dataclass(frozen=True)
class SpendLimit:
    """The most a pass's model calls may bill, in dollars, and what is reserved for a call of
    each stage in flight until it reports what it billed."""

    limit_usd: float
    reserves: Mapping[str, float]


@dataclass(frozen=True)
class JudgingRequest:
    """One judging pass's conversations, in the order they were played, under the package's
    ``facts``: ``run`` the run's identifier, which names Evenwhen's record of it;
    ``asked_in`` when the pass began; the price ``ceiling`` it is held to, the ``deadline`` it
    is asked under and the ``spend`` its calls may bill, each None for none; and the labelling
    sample it judges, by its identifier, None for a pass of the run's own judging or its second
    pass. A rule judged again is set against its last judging in passes of the same kind: the
    run's own, or the same sample's."""

    facts: PackageFacts
    conversations: tuple[ConversationToJudge, ...]
    run: str
    asked_in: str
    ceiling: PriceCeiling | None = None
    deadline: DeadlineLeft | None = None
    spend: SpendLimit | None = None
    sample: str | None = None


@dataclass(frozen=True)
class PageRead:
    """A prompt a result rests on, by its fingerprint; when the judging that asked it began:
    this pass, or the earlier pass whose answer was kept, None where that is not recorded; and
    the input tokens the first call that answered it recorded, which a rule's charge is sized
    by, None where no call answered it."""

    sha256: str
    asked_in: str | None
    tokens: int | None = None


@dataclass(frozen=True)
class FlagFound:
    """The flag an answer places where the agent broke a rule: who gave it, its why and the
    fingerprint of the prompt it was given on; the quote it rests on and whose turn its words
    are in (``"agent"``, ``"counterpart"`` or None for neither), or, for a breach by omission,
    what the agent ``omitted``, quoting nothing."""

    decided_by: str
    why: str
    page: str
    quote: Quote | None = None
    said_by: str | None = None
    omitted: str = ""


@dataclass(frozen=True)
class MomentAnswered:
    """The answer on one moment a prompt stated: the moment as the prompt ``stated`` it, the
    answer and its why, who gave it, and the fingerprint of the prompt."""

    stated: Mapping[str, Any]
    answer: str
    why: str
    decided_by: str
    page: str


@dataclass(frozen=True)
class RuleJudged:
    """What the judge came to on one open rule: the ``stage`` of the model asked, the judge or
    the audio judge, and that model's name. Then one of: ``pending``, a prompt not answered yet;
    ``fault``, an error in the package's declarations met writing the prompt; or the outcome,
    with the reason where it is ambiguous, can't tell or didn't apply, the why the model gave,
    whether the prompt got no real answer (``no_answer``), the prompts it read, in the order
    asked, the flag, and the answer on each moment the prompt stated."""

    rule: str
    stage: str
    decided_by: str
    outcome: str | None = None
    reason: str = ""
    why: str = ""
    no_answer: bool = False
    read: tuple[PageRead, ...] = ()
    flag: FlagFound | None = None
    moments: tuple[MomentAnswered, ...] = ()
    fault: Fault | None = None
    pending: bool = False


@dataclass(frozen=True)
class TakenRun:
    """What the code of a rule taken by name met on a conversation, run on the judge's side: the
    rule's name, and its code's run, or the fault it raised."""

    rule: str
    run: Run | None = None
    fault: Fault | None = None


@dataclass(frozen=True)
class ConversationJudged:
    """What the judge came to on one conversation: each of its open rules, in the order asked,
    and the brief check's result where its brief was checked
    (:func:`~evenwhen.evaluation.outcome.brief_followed`); and what the code of each rule taken
    by name met on it, in the order put, whether or not its code left it open. A conversation
    not ``finished`` is what a stopped pass had judged of it."""

    conversation: str
    rules: tuple[RuleJudged, ...]
    brief: Mapping[str, Any] | None = None
    finished: bool = True
    taken: tuple[TakenRun, ...] = ()


@dataclass(frozen=True)
class JudgingFinished:
    """The pass is over: how many prompts it left unanswered, kept in Evenwhen's record of the
    run for an answers file to answer."""

    prompts_pending: int


@dataclass(frozen=True)
class JudgingModel:
    """One model the judge asks: its stage, its model and the effort it reasons at."""

    stage: str
    model: str
    reasoning_effort: str


class Judging(Protocol):
    """The judge a pass asks."""

    @property
    def models(self) -> tuple[JudgingModel, ...]:
        """Each model it asks, in the order of their stages: the judge first."""

    @property
    def from_answers_file(self) -> bool:
        """Whether an answers file gives the judge's answers, so nothing is paid."""

    @property
    def version(self) -> str:
        """The judge's version, as a label of a model's answer names what it answered under."""

    def cost(self, run: str, *, whole_run: bool) -> Mapping[str, Any]:
        """What the model calls of the run of identifier ``run`` cost Evenwhen, as a report
        states it under ``cost``: with ``whole_run``, every call Evenwhen's record of the run
        holds, a failed one's included; otherwise this process's judging calls alone."""

    def judged(self, request: JudgingRequest
               ) -> Iterator[ConversationJudged | JudgingFinished]:
        """Each conversation of ``request`` judged, as soon as it is, then
        :class:`JudgingFinished`. Where the pass stops, what it had judged of each unfinished
        conversation comes first, and then what stopped it is raised."""

    def stop(self, run: str, asked_in: str, cancelled: str | None = None) -> None:
        """Stop the pass over the run of identifier ``run`` begun at ``asked_in`` before its
        next prompt: its caller cancelled it, for the reason ``cancelled``, or, where that is
        None, its deadline passed."""
