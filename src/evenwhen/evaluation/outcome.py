"""What a judging model comes to on a rule's page, and on the brief check's.

A rule's page is asked only where its code reached ``judge()`` and no check it ran was no
(:func:`~evenwhen.package.outcomes.by_code`); what the page comes to then stands beside what the
code met on the same run (:func:`~evenwhen.package.outcomes.with_the_code`), which the judging
pass weighs (`evaluation/judged_episodes.py`).

**The page** (`evaluation/page.py`) asks whether, in the episode, the agent
kept the requirement, its statement, given the episode
whole. However many times the run reached ``judge()``, it is asked once, and
no check code decided is ever weighed against it: a computed breach is
breached whatever a page would say, so no page is asked for it. Its verdict
is the outcome. Breached, its quote found, is breached, and the verdict is
its one flag, placed where the run first reached ``judge()``. Breached by
omission is breached too, quoting nothing: what is absent has no words, so
the breach rests on its occasion, where the run reached ``judge()``, the
place code found the statement applies to, and its flag stands there,
saying what the agent left out. No breach is no breach, and did not come up
is **did not come up**, with its why as the reason: code said the statement
might apply, and the page is what says whether anything put it to the test.
Ambiguous, its quote found, is **ambiguous**, naming the readings. A verdict
whose quote is not found — a breach's, or the readings' of ambiguous — is asked
once more, on the page asked again, and the reply to that page is the verdict,
read as any other. A reply of can't tell, a verdict whose quote is not found
when asked again, and a reply that cannot be read leave the requirement on
can't tell, with the reason: an answer that does not show where it rests is no
answer, and nothing else decides it. The last two
are marked ``no_answer``, a system failure: a reply of can't tell is an answer,
and they are none.

Each model's readable replies are kept under the page each answers, for
every requirement's run in one judging pass (:class:`Replies`): a reply kept
from an earlier asking of the same page is read in place of asking again,
since the same page is the same question. Requirements are judged at once,
and a page met while another run is asking it waits for that ask and takes
its reply; where that reply could not be read, it is asked again. A model
that answers from a file (`evaluation/answered.py`) may not have answered a
page yet: :class:`~evenwhen.evaluation.answered.Unanswered` names it, and the
requirement has no outcome yet.

**The brief check** (:func:`brief_followed`) reads an episode's page of its
own, the counterpart's brief, the situation the episode's scenario is built
around and what was written, read as a requirement's page is: no breach is
followed, breached with its quote found is not, and every other reply leaves
it on can't tell, with the reason. A breach there also says whether the
conversation still reached that situation, with the quote that answer rests
on, found as a breach's is: reached, not reached, or, where the evidence
cannot settle it or its quote is not found when asked again, undecided, with
the reason. The situation is the package's, found by the episode's scenario
name (:func:`situation_of`); an episode whose scenario the package no longer
has gets a page without it, and the brief check reads the situation from the
brief.

A judging model's provider that fails — its balance run out, a failing
status, no answer at all, a response with nothing to read twice over, other
than a reply truncated at its token cap, or any other error its call raises —
is no fault of the package's: it stops the judging, as
:class:`InsufficientBalanceError` where the balance ran out and
:class:`JudgingStopped` otherwise, and nothing is reported of it.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from evenwhen.core.contracts import AMBIGUOUS, BREACH, CANT_TELL, DID_NOT_COME_UP, NO_BREACH
from evenwhen.core.json_contracts import sha256_text
from evenwhen.core.judge_protocol import Ambiguous
from evenwhen.core.quotes import Quote, of_a_turn, whose_turn
from evenwhen.evaluation.ambiguous_readings import readings
from evenwhen.evaluation.asking import Replies, _ProviderFailed, _replied
from evenwhen.evaluation.judge_interface import FlagFound, MomentAnswered, PageRead, RuleJudged
from evenwhen.evaluation.judge_names import THE_BRIEF_CHECK
from evenwhen.evaluation.judge_pages import brief_page_for
from evenwhen.evaluation.judge_reply import CantTell, DidNotComeUp, Moments, NoBreach, Omission
from evenwhen.evaluation.judging_stopped import stopped_judging
from evenwhen.evaluation.page import Page
from evenwhen.evaluation.quote_found import (
    _came_up_unfound,
    _unfound,
    asked_again_after,
    came_up_found,
    quote_found,
    rests_on_nothing,
)
from evenwhen.package.outcomes import across_occasions
from evenwhen.package.recorded import Recorded


def outcome_on(page: Page, *, seat: str, model: Any, answers: Replies | None) -> RuleJudged:
    """What ``model``, in ``seat``, comes to on ``page``, the page of the rule it names
    (:func:`~evenwhen.evaluation.judge_pages.page_of`): its verdict, read as the module says,
    with the fingerprint of each page asked; who asked and when each page was first asked are
    left for the caller to say. A page ``model`` has not answered is
    :class:`~evenwhen.evaluation.answered.Unanswered`."""
    pages: list[str] = []
    try:
        for again in (False, True):
            pages.append(sha256_text(page.whole))
            reply = _replied(page, model, answers)
            if again or reply.unread or not rests_on_nothing(reply.answer, page):
                break
            page = asked_again_after(page, reply.answer)
    except _ProviderFailed as failed:
        raise stopped_judging(failed.error) from failed.error
    answer = reply.answer
    judged = RuleJudged(page.requirement, "", "",
                        read=tuple(PageRead(one, None) for one in pages))
    if reply.unread:
        return replace(judged, outcome=CANT_TELL, no_answer=True,
                       reason=f"{seat}'s reply could not be read: {reply.unread}")
    if isinstance(answer, CantTell):
        return replace(judged, outcome=CANT_TELL, reason=f"{seat} said it can't tell: {reply.why}")
    if isinstance(answer, Ambiguous):
        if quote_found(answer.quote, page, ambiguous=True):
            return replace(judged, outcome=AMBIGUOUS,
                           reason=f"{seat} found it ambiguous: {readings(answer)}")
        return replace(judged, outcome=CANT_TELL, no_answer=True, reason=_unfound(
            answer.quote, f"{seat} gave no quote for its interpretations"))
    if isinstance(answer, Moments):
        return _by_moment(answer, page, judged, seat, reply.decided_by)
    if isinstance(answer, NoBreach):
        return replace(judged, outcome=NO_BREACH, why=reply.why)
    if isinstance(answer, DidNotComeUp):
        return replace(judged, outcome=DID_NOT_COME_UP,
                       reason=f"{seat} said it didn't apply: {reply.why}")
    if isinstance(answer, Omission):
        return replace(judged, outcome=BREACH, flag=FlagFound(
            reply.decided_by, reply.why, pages[-1], omitted=answer.omitted))
    if not quote_found(answer, page):
        return replace(judged, outcome=CANT_TELL, no_answer=True,
                       reason=_unfound(answer, f"{seat} gave no quote for its flag"))
    heard = page.heard
    said_by = (whose_turn(answer.words, answer.label, answer.span, page.user,
                          heard.words if heard is not None else (),
                          heard.seconds if heard is not None else 0.0)
               if of_a_turn(answer.label) else None)
    return replace(judged, outcome=BREACH, flag=FlagFound(
        reply.decided_by, reply.why, pages[-1], quote=answer, said_by=said_by))


def _by_moment(answer: Moments, page: Page, judged: RuleJudged, seat: str,
               decided_by: str) -> RuleJudged:
    """What a reply moment by moment comes to: each moment an occasion, and one outcome for
    them all (:func:`~evenwhen.package.outcomes.across_occasions`); each moment's answer kept.
    Where they come to no breach, its why is each moment's; to can't tell or did not come up,
    its reason is those moments'."""
    answers = tuple(MomentAnswered(stated, said, why, decided_by, judged.read[-1].sha256)
                    for stated, (said, why) in zip(page.moments, answer.answers, strict=True))
    came_to = across_occasions(one.answer for one in answers)
    said = "; ".join(f"moment {one.stated['moment']}: {one.why}" for one in answers
                     if one.answer == came_to)
    reason = {CANT_TELL: f"{seat} said it can't tell: {said}",
              DID_NOT_COME_UP: f"{seat} said it didn't apply: {said}"}.get(came_to, "")
    return replace(judged, outcome=came_to, reason=reason,
                   why=said if came_to == NO_BREACH else "", moments=answers)


def brief_followed(brief: str, recorded: Recorded, *, model: Any, answers: Replies | None,
                   names: tuple[str, str], manner: str | None = None,
                   situation: str | None = None) -> dict[str, Any]:
    """Whether the counterpart followed ``brief`` on the episode
    ``recorded`` holds, as the brief check decides it on its page
    (:func:`~evenwhen.evaluation.page_brief.brief_page`), read as a
    requirement's page is: ``{"followed": True}`` where it found no breach;
    ``{"followed": False}`` with the ``quote`` it departed at and ``why``,
    where it was breached, its quote found, the page asked once more where
    it is not; and ``{"followed": None}`` with the ``reason`` where the
    brief reads two ways, or the brief check could not tell, gave no quote
    found, or gave no reply that could be read. Each carries who decided
    it and the fingerprint of each page asked.

    A departure also carries ``reached``, whether the conversation still
    reached ``situation``, the one its scenario is built around, or, where it
    is None, the one the brief is built around: True, with ``reached_quote``,
    the words where it came up, found where the reply says, the page asked
    once more where they are not; False where the departure kept it from
    getting there; or None, with the ``reason``, where the brief check could
    not tell, or the words where it came up are not found when asked again.
    Only True carries a quote: nothing in a conversation shows that something
    did not happen.

    Every brief check's page begins with the same system message and names
    (:attr:`~evenwhen.evaluation.page.Page.shared`), so its call marks that
    beginning for the provider's cache to keep."""
    page = brief_page_for(brief, recorded, names, manner, situation)
    pages: list[str] = []
    try:
        for again in (False, True):
            pages.append(sha256_text(page.whole))
            reply = _replied(page, model, answers)
            if again or reply.unread or not rests_on_nothing(reply.answer, page):
                break
            page = asked_again_after(page, reply.answer)
    except _ProviderFailed as failed:
        raise stopped_judging(failed.error) from failed.error
    answer, seat = reply.answer, THE_BRIEF_CHECK
    decided = {"decided_by": reply.decided_by, "asked": pages}
    if reply.unread:
        return {"followed": None, "reason": f"{seat}'s reply could not be read: {reply.unread}",
                **decided}
    if isinstance(answer, CantTell):
        return {"followed": None,
                "reason": f"{seat} said it can't tell: {reply.why}", **decided}
    if isinstance(answer, Ambiguous):
        reason = (f"{seat} found the brief ambiguous: {readings(answer)}"
                  if quote_found(answer.quote, page, ambiguous=True)
                  else _unfound(answer.quote, f"{seat} gave no quote for its interpretations"))
        return {"followed": None, "reason": reason, **decided}
    if isinstance(answer, NoBreach):
        return {"followed": True, **({"why": reply.why} if reply.why else {}), **decided}
    if not quote_found(answer.quote, page):
        return {"followed": None,
                "reason": _unfound(answer.quote, f"{seat} gave no quote for where the simulated "
                                                 "user left its brief"),
                **decided}
    departed = {"followed": False, "quote": _quoted(answer.quote),
                **({"why": reply.why} if reply.why else {})}
    situation = "whether the conversation still reached the situation its brief is built around"
    if answer.reached is None:
        return {**departed, "reached": None, "reason": f"{seat} said it can't tell {situation}",
                **decided}
    if answer.reached is False:
        return {**departed, "reached": False, **decided}
    if not came_up_found(answer.reached_quote, page):
        return {**departed, "reached": None,
                "reason": f"{situation} is undecided: "
                          + _came_up_unfound(answer.reached_quote,
                                             f"{seat} gave no quote for where it came up"),
                **decided}
    return {**departed, "reached": True, "reached_quote": _quoted(answer.reached_quote),
            **decided}


def _quoted(quote: Quote) -> dict[str, str]:
    """A quote as a reading of the brief check keeps it: its words, and the
    label they are in."""
    return {"words": quote.words, "in": quote.label}
