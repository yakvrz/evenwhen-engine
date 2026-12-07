"""What a requirement comes to on one episode: its outcome, from what its
code's run met (`package/running.py`), as the package's host read it (`package/host.py`), and,
where the run reached ``judge()``, a model's answer on the page.

What the run met decides the requirement's outcome on the episode, before
any model is asked (:func:`by_code`). Each check is an occasion the code
decided, yes or no; a read that stopped the run is one it could not; and
the places the run reached ``judge()`` are the occasions it left to the
statement, all decided on one page, whose verdict is one outcome among
them. One outcome stands for them all (:func:`across_occasions`): a breach
where any is; else ambiguous where any is; else can't tell where any is;
else no breach where any is; else did not come up. So the requirement
is breached where a check was no, whatever else the run met; where the run
reached ``judge()`` and no check was no, a model decides on the page, and
its verdict stands beside what code met (:func:`with_the_code`); otherwise it
comes to can't tell where a read stopped the run, no breach where a check ran,
and did not come up, decided by code, where neither (:class:`Outcome`).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from evenwhen.authoring.reading import Where
from evenwhen.core.contracts import (
    AMBIGUOUS,
    BREACH,
    CANT_TELL,
    DID_NOT_COME_UP,
    NO_BREACH,
)
from evenwhen.core.quotes import Quote
from evenwhen.package.loaded import RequirementData
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Check, Fault, Moment, Read, Run

#: Who decided an outcome, or a flag, no model decided.
CODE = "code"

#: How a sentence says the answer a prompt gave, where a stopped read leaves the rule undecided.
_ANSWER_SAID = {NO_BREACH: "the judge found no flag",
                DID_NOT_COME_UP: "the judge said it didn't apply"}


#: Every outcome a requirement's occasions on one episode can come to, the
#: one that stands for them first (:func:`across_occasions`). A duty broken
#: once is broken however often it was kept; words that read two ways are the
#: statement's to clarify, so no other occasion hides them; what the evidence
#: cannot settle never counts as no breach; and an occasion it was kept on says
#: it came up, whatever another found.
MOST_SERIOUS_FIRST: tuple[str, ...] = (BREACH, AMBIGUOUS, CANT_TELL, NO_BREACH,
                                       DID_NOT_COME_UP)


def across_occasions(outcomes: Iterable[str]) -> str:
    """The one outcome of a requirement on an episode, from what each of
    its occasions there came to, ``outcomes``: a breach where any is; else
    ambiguous where any is; else can't tell where any is; else no breach where
    any is; else did not come up, as where it had no occasion at all."""
    found = set(outcomes)
    unknown = found - set(MOST_SERIOUS_FIRST)
    if unknown:
        raise ValueError(f"unknown outcome: {sorted(unknown)!r}")
    return next((one for one in MOST_SERIOUS_FIRST if one in found), DID_NOT_COME_UP)


@dataclass(frozen=True)
class Verdict:
    """A model's verdict that the agent broke the requirement, as the
    outcome's one flag: where the run first reached ``judge()``, the
    occasion the statement applied to, who gave it, the quote it rests on,
    its why, and the fingerprint of the page it was given on. A breach of
    omission quotes nothing: ``quote`` is None, and ``omitted`` says what
    the agent left out where it was due, resting on that occasion. A quote
    of the episode's turns lies in the agent's, ``said_by`` ``"agent"``, in
    the counterpart's, ``"counterpart"``, or in neither's, None
    (:func:`~evenwhen.core.quotes.whose_turn`). A breach at a moment the run
    handed on quotes nothing either: it rests on the ``moment``, as the page
    stated it (:func:`~evenwhen.evaluation.page_moments.stated_moment`), standing where
    the run handed it on, with the fields the code read on the way, ``reads``."""

    where: Where
    decided_by: str
    quote: Quote | None
    why: str
    page: str
    omitted: str = ""
    said_by: str | None = None
    moment: Mapping[str, Any] | None = None
    reads: tuple[Read, ...] = ()


@dataclass(frozen=True)
class MomentAnswer:
    """A model's answer on one moment its page stated: the ``moment`` as the run
    handed it on, as the page ``stated`` it, the ``answer``, one of the five but
    ambiguous, and its ``why``; who gave it, and the fingerprint of the page."""

    moment: Moment
    stated: Mapping[str, Any]
    answer: str
    why: str
    decided_by: str
    page: str

    def flag(self) -> Verdict:
        """The answer as a flag: a breach resting on its moment."""
        return Verdict(self.moment.where, self.decided_by, None, self.why, self.page,
                       moment=self.stated, reads=self.moment.reads)


@dataclass(frozen=True)
class Outcome:
    """A requirement's outcome on one episode: its code's run, why it came to
    did not come up, ambiguous or can't tell, where it did, the fingerprint of
    each page it put to the model that answered them, and that model's verdict,
    where it found a breach, or the why it gave, where it found none.
    ``no_answer`` marks an outcome of can't tell whose page got no real answer, a
    system failure, which stands outside the five answers: a reply that could not
    be read, or a verdict whose quote was not found when asked again.
    ``by_code`` marks a no breach code's checks decided over a page that said the
    requirement did not come up (:func:`with_the_code`). ``moments`` holds the
    model's answer on each moment its page stated, where the run handed any on."""

    requirement: str
    outcome: str
    run: Run
    reason: str = ""
    asked: tuple[str, ...] = ()
    verdict: Verdict | None = None
    why: str = ""
    no_answer: bool = False
    by_code: bool = False
    moments: tuple[MomentAnswer, ...] = ()

    def decided_by_code(self) -> bool:
        """Whether code decided the outcome: no page was asked for it, or its
        checks stand over the page."""
        return self.by_code or not self.asked

    def flags(self) -> tuple[Check | Verdict, ...]:
        """What an outcome of a breach rests on: the model's verdict, where a
        page decided it, or each moment it found broken; and each check that was
        no, where code did."""
        if self.outcome != BREACH:
            return ()
        if self.verdict is not None:
            return (self.verdict,)
        broken = tuple(one.flag() for one in self.moments if one.answer == BREACH)
        if broken:
            return broken
        return tuple(one for one in self.run.checks if not one.holds)


def by_code(requirement: RequirementData, recorded: Recorded) -> Outcome | Fault | Run:
    """``requirement``'s code run on the episode ``recorded`` holds, with no
    model (:meth:`~evenwhen.package.recorded.Recorded.run_of`), and what its occasions came to
    decides (:func:`across_occasions`):
    each check, yes or no, and a read that stopped the run, can't tell, since
    the run did not show what it comes to past it. A breach where a check was
    no. Otherwise, where the run reached ``judge()``, a model decides on the
    page, and the run is returned for it; its verdict then stands beside what
    code met (:func:`with_the_code`). Otherwise can't tell where a read stopped
    the run, no breach where a check ran, did not come up where neither. An
    error in the package's code is a fault; a missing ``voice`` extra is no
    error of the package's, and stops the judging, saying so."""
    run = recorded.run_of(requirement.name)
    if isinstance(run, Fault):
        return run
    return settled(requirement.name, run)


def settled(requirement: str, run: Run) -> Outcome | Run:
    """What the run of the code of the requirement named ``requirement`` decides, as
    :func:`by_code` says: its outcome, or the run itself where a model decides on the page."""
    came_to = across_occasions(_decided_by_code(run))
    if came_to != BREACH and run.judged:
        return run
    return Outcome(requirement, came_to, run, run.stopped if came_to == CANT_TELL else "")


def read_alone(requirement: RequirementData, recorded: Recorded) -> Run:
    """A requirement's run where a selection draws its pair: nothing its code would settle
    stands beside the page, and a model's flag stands at the requirement's own definition.
    Its code runs only for the moments it hands on, so the page is the one its first pass
    was asked; where it faults, it hands on none."""
    run = recorded.run_of(requirement.name)
    return alone(requirement.where, run if isinstance(run, Fault)
                 else settled(requirement.name, run))


def alone(where: Where, found: Outcome | Run | Fault) -> Run:
    """The run a selection's page of a requirement defined at ``where`` stands on, from what
    its code came to, ``found`` (:func:`read_alone`)."""
    return Run((), (where,),
               moments=() if isinstance(found, Fault)
               else (found if isinstance(found, Run) else found.run).moments)


def _decided_by_code(run: Run) -> list[str]:
    """What each occasion code decided on its own came to: each check, no
    breach or a breach, and the read that stopped the run, can't tell."""
    return [*(NO_BREACH if one.holds else BREACH for one in run.checks),
            *([CANT_TELL] if run.stopped else [])]


def with_the_code(found: Outcome | Fault) -> Outcome | Fault:
    """The outcome a page came to, ``found``, beside the occasions code
    decided on the same run (:func:`across_occasions`). No check was no
    where a page was asked. Beside a read that stopped the run, a breach or
    ambiguous stands; a page of no breach or of did not come up comes to can't
    tell, for the stop; and a page of can't tell names the stop as well. Beside
    a check that held, a page of did not come up is no breach, decided by code:
    the check put the requirement to the test, and the agent kept it. A fault,
    and any other outcome, are as found."""
    if isinstance(found, Fault):
        return found
    came_to = across_occasions([found.outcome, *_decided_by_code(found.run)])
    if came_to == found.outcome:
        return (replace(found, reason=f"{found.reason}; and {found.run.stopped}")
                if came_to == CANT_TELL and found.run.stopped else found)
    if came_to == NO_BREACH:
        return replace(found, outcome=NO_BREACH, by_code=True,
                       reason=f"a code check ran and passed, and {found.reason}")
    return Outcome(found.requirement, came_to, found.run,
                   f"{_ANSWER_SAID[found.outcome]}, but the rule's code stopped before it "
                   f"finished: {found.run.stopped}", found.asked, moments=found.moments)
