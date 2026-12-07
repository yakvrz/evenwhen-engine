"""Whether the quotes a reply rests on are found on its page, what a reply gets wrong as the
answer to its page, and the page asked again after a quote that is not found."""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

from evenwhen.core.contracts import BREACH, THE_REQUIREMENT
from evenwhen.core.json_contracts import sha256_text
from evenwhen.core.judge_protocol import Ambiguous
from evenwhen.core.quotes import Quote, folded_label, heard_in, of_a_turn, page_names, quoted_from
from evenwhen.evaluation.judge_reply import Departure, Moments, Omission, answer_of
from evenwhen.evaluation.page import Page
from evenwhen.evaluation.page_asked_again import Unfound, asked_again
from evenwhen.package.page_labels import CONVERSATION, RECORDING, TRANSCRIPT


def misread(output: str, page: Page) -> list[str]:
    """What a judging pass finds wrong with ``output`` as the reply to
    ``page``, read as every reply is read: why it cannot be read, or the
    quote a breach or the readings of an answer of ambiguous rest on that
    is not found where the reply says it is, and of a departure, the words
    where the situation came up where it says it was reached. Empty where
    nothing is, as for a breach by omission, which quotes nothing, or a reply
    moment by moment, which rests on the moments."""
    try:
        answer, _why = answer_of(output, page.schema, len(page.moments))
    except ValueError as unread:
        return [f"the reply can't be read: {unread}"]
    if isinstance(answer, Ambiguous):
        return ([] if quote_found(answer.quote, page, ambiguous=True)
                else [_unfound(answer.quote, "it gives no quote for its interpretations")])
    if isinstance(answer, Quote) and not quote_found(answer, page):
        return [_unfound(answer, "it gives no quote for its flag")]
    if isinstance(answer, Departure):
        unfound = ([] if quote_found(answer.quote, page) else [_unfound(
            answer.quote, "it gives no quote for where the simulated user left its brief")])
        if answer.reached_quote is not None and not came_up_found(answer.reached_quote, page):
            unfound.append(_came_up_unfound(
                answer.reached_quote, "it gives no quote for where the conversation reached the "
                                      "situation its brief is built around"))
        return unfound
    return []


def rests_on_nothing(answer: Any, page: Page) -> bool:
    """Whether a verdict rests on a quote not found where the reply says it
    is: a breach's, the readings' of an answer of ambiguous, or either of a
    departure's, where it departed and, where it says the conversation
    reached the situation, where it came up. A breach by omission quotes
    nothing, and rests on its occasion; so does a departure's answer that the
    situation was not reached, or that it can't tell, and a reply moment by
    moment, which rests on the moments its page states."""
    if isinstance(answer, Ambiguous):
        return not quote_found(answer.quote, page, ambiguous=True)
    if isinstance(answer, Quote):
        return not quote_found(answer, page)
    if isinstance(answer, Departure):
        return not (quote_found(answer.quote, page)
                    and (answer.reached_quote is None or came_up_found(answer.reached_quote, page)))
    return False


def asked_again_after(page: Page, answer: Any) -> Page:
    """``page`` asked again after ``answer``, a verdict that rests on a quote not found where
    the reply says (:func:`rests_on_nothing`): its note says, of each such quote, how far it is
    found (:func:`~evenwhen.evaluation.page_asked_again.asked_again`)."""
    return asked_again(page, tuple(_unfound_quotes(answer, page)))


def _unfound_quotes(answer: Any, page: Page) -> list[Unfound]:
    """Each quote ``answer`` rests on that is not found where the reply says, with the longest
    part of it from its start that is found there: a breach's, the readings' of an answer of
    ambiguous, and either of a departure's. A departure's quote of where the situation came
    up, under a label other than the conversation's, is under the wrong one."""
    if isinstance(answer, Ambiguous):
        return [_how_far(answer.quote, lambda one: quote_found(one, page, ambiguous=True))]
    if isinstance(answer, Quote):
        return [_how_far(answer, lambda one: quote_found(one, page))]
    if not isinstance(answer, Departure):
        return []
    unfound = [] if quote_found(answer.quote, page) else [
        _how_far(answer.quote, lambda one: quote_found(one, page))]
    came_up = answer.reached_quote
    if came_up is None or came_up_found(came_up, page):
        return unfound
    if folded_label(came_up.label) in _THE_CONVERSATION:
        return [*unfound, _how_far(came_up, lambda one: came_up_found(one, page))]
    within = next(label for label in (CONVERSATION, TRANSCRIPT)
                  if folded_label(label) in page.quotable)
    return [*unfound, Unfound(came_up.words, came_up.label, came_up.span, within=within)]


def _how_far(quote: Quote, found: Callable[[Quote], bool]) -> Unfound:
    """``quote``, not found where the reply says, with the longest part of it from its first
    word, ending on a word, that ``found`` finds; empty where none is."""
    words = quote.words
    ends = [one.end() for one in re.finditer(r"\S+", words)
            if any(char.isalnum() for char in one.group())]
    start = next((words[:end] for end in reversed(ends) if words[end:].strip()
                  and found(replace(quote, words=words[:end]))), "")
    return Unfound(words, quote.label, quote.span, start=start)


def flagged_by(page: Page, kept: Mapping[str, Mapping[str, Any]]) -> bool | None:
    """Whether the replies ``kept``, by the fingerprint of the page each answers, come to a
    flag on ``page``, read as :func:`outcome_on` reads them: the page's reply, or, where its
    quote is not found, the reply to the page asked again. None where a page it would ask has
    no reply kept that can be read, so it would be asked."""
    asked = page
    for again in (False, True):
        reply = kept.get(sha256_text(asked.whole))
        if reply is None:
            return None
        try:
            answer, _why = answer_of(reply["reply"], asked.schema, len(asked.moments))
        except ValueError:
            return None
        if not rests_on_nothing(answer, asked):
            return (isinstance(answer, (Quote, Omission)) or isinstance(answer, Moments)
                    and any(said == BREACH for said, _why in answer.answers))
        if again:
            break
        asked = asked_again_after(page, answer)
    return False


#: The labels a brief check's page gives the conversation under, written or
#: spoken: where a departure's quote of where the situation came up must be.
_THE_CONVERSATION = frozenset(folded_label(one) for one in (CONVERSATION, TRANSCRIPT))


def came_up_found(quote: Quote, page: Page) -> bool:
    """Whether a departure's quote of where the situation came up is words
    said in the conversation, found there (:func:`quote_found`): a quote of
    the brief, or of anything else on the page, is not."""
    return folded_label(quote.label) in _THE_CONVERSATION and quote_found(quote, page)


def _came_up_unfound(quote: Quote, none: str) -> str:
    """Why a departure's quote of where the situation came up is no
    evidence: it is not in the conversation, or not found there."""
    if quote.words.strip() and folded_label(quote.label) not in _THE_CONVERSATION:
        return f"its quote {quote.words!r} is in {quote.label!r}, not the conversation"
    return _unfound(quote, none)


def _unfound(quote: Quote, none: str) -> str:
    """Why a quote is no evidence: it is not found where the reply says it
    is, or, ``none``, the reply gives no words."""
    if quote.words.strip():
        return f"its quote {quote.words!r} is not found in {quote.label!r}"
    return none


def quote_found(quote: Quote, page: Page, *, ambiguous: bool = False) -> bool:
    """Whether ``quote`` is found where the reply says it is: in a text under
    the label it names; and, for the words the readings of an answer of
    ``ambiguous`` rest on, in the requirement too, named
    :data:`~evenwhen.core.contracts.THE_REQUIREMENT`. A breach
    rests on evidence, which the requirement is not. A quote of a spoken
    episode's recording is found where its span lies within the recording the
    page is sent with and its words are heard there
    (:func:`~evenwhen.core.quotes.heard_in`). A quote of the episode's turns
    may carry the page's layout of them, the headings of its turns and their
    times, which separate its fragments
    (:func:`~evenwhen.core.quotes.quoted_from`)."""
    label = folded_label(quote.label)
    if label == folded_label(RECORDING):
        return (page.heard is not None and quote.span is not None
                and heard_in(quote.words, quote.span, page.heard.words, page.heard.seconds))
    texts = page.quotable.get(label, ())
    if ambiguous and label == folded_label(THE_REQUIREMENT):
        texts = (*texts, *page.asked)
    names = page_names(page.user) if of_a_turn(quote.label) else None
    return bool(quote.words.strip()) and quoted_from(quote.words, texts, names) is not None
