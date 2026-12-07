"""Asking a judging model one page and reading its reply: each page asked once more where its
reply cannot be read, the replies a pass keeps by the page each answers, and what a failure of
the model's provider is carried as."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.provider_errors import TruncatedReplyError, UnreadableResponseError
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.judge_reply import answer_of
from evenwhen.evaluation.page import Page


class _ProviderFailed(BaseException):
    """A judging model's provider failed, carried to the caller that stops
    the judging."""

    def __init__(self, error: BaseException) -> None:
        super().__init__(str(error))
        self.error = error


class NothingToRead(_ProviderFailed):
    """Each ask of a page came back with a response holding nothing to read,
    none of them truncated at its token cap: the provider failed.
    ``served_by`` holds, for each ask in order, the upstream a router says
    served it, empty where it named none."""

    def __init__(self, error: BaseException, served_by: tuple[str, ...]) -> None:
        super().__init__(error)
        self.served_by = served_by


class Replies(dict):
    """One judging model's readable replies, ``{"model", "reply"}`` by the
    page each answers, whole (:attr:`~evenwhen.evaluation.page.Page.whole`),
    shared by every requirement's runs in one judging pass, and each page's
    turn to be asked: one ask of a page at a time, so a run that meets a page
    another run is asking waits for that ask, and takes its reply.
    ``written`` holds each page put to the model in the pass, by the page
    whole: what a reply to it is read against (:func:`misread`)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.written: dict[str, Page] = {}
        self._turns: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    def turn(self, page: str) -> threading.Lock:
        """The turn to ask ``page``, held while it is asked."""
        with self._lock:
            return self._turns.setdefault(page, threading.Lock())

    def __setitem__(self, page: str, reply: Any) -> None:
        with self._lock:
            super().__setitem__(page, reply)

    def held(self) -> list[tuple[str, Any]]:
        """Every reply given so far, by its page, taken while no reply is
        being kept: what a judging pass that stops writes down."""
        with self._lock:
            return list(self.items())


@dataclass(frozen=True)
class Reply:
    """A model's reply to one page, read: who answered, by
    :func:`judge_name`, its verdict and the why it added, or why no reply
    could be read; and, for each time the page was asked, in order, the
    upstream a router says served it, empty where it named none."""

    decided_by: str
    answer: Any = None
    unread: str = ""
    why: str = ""
    served_by: tuple[str, ...] = ()


def _replied(page: Page, model: Any, answers: Replies | None) -> Reply:
    """The reply ``model`` gives ``page``: the one ``answers`` keeps, or,
    asked now, its answer read. A page another run is asking now is asked
    once that ask is done, which kept its reply where it could be read."""
    if answers is None:
        return asked(page, model)
    answers.written.setdefault(page.whole, page)
    with answers.turn(page.whole):
        kept = answers.get(page.whole)
        if kept is not None:
            try:
                answer, why = answer_of(kept["reply"], page.schema, len(page.moments))
                return Reply(_named(model, kept["model"]), answer, why=why)
            except ValueError:
                pass
        return asked(page, model, answers)


#: How many times a page is asked before it is left with no reply: once, and
#: once more where the reply cannot be read or was truncated before it wrote
#: one.
ASKS = 2


def asked(page: Page, model: Any, answers: Replies | None = None) -> Reply:
    """The reply ``model`` gives ``page``, asked now, its answer read, and
    kept in ``answers`` where it could be read. A reply that cannot be read,
    a call truncated before it wrote one, or a response with nothing to read,
    is asked once more. Where both asks gave a response with nothing to read,
    other than a reply truncated at its token cap, the provider failed, and
    :class:`NothingToRead` carries it, with the upstream that served each
    ask; :class:`_ProviderFailed` carries any other failure of the call.
    Otherwise a page asked twice with no reply read has none, the reason the
    last ask's. Each call names the requirement the page asks, where it asks
    one of the package's, and the fingerprint of the page's prefix, for the
    call log (`evaluation/logged_provider.py`)."""
    name = str(getattr(model, "model", "") or "")
    trouble = ""
    unreadable: list[UnreadableResponseError] = []
    served: list[str] = []
    for _attempt in range(ASKS):
        try:
            completion = model.complete_with_metadata(
                page.user, system=page.system, schema=page.schema,
                cached_prefix=page.shared if page.cached else 0,
                requirement=page.requirement or None, prefix_sha256=page.prefix_sha256,
                **({"earlier_breakpoints": (page.tools_end,)} if page.tools_cached else {}),
                **({"heard": page.heard} if page.heard is not None else {}))
        except TruncatedReplyError as cut_off:
            served.append(_served_by(cut_off.completion))
            trouble = str(cut_off)
            continue
        except UnreadableResponseError as unread:
            served.append(_served_by(unread.completion))
            unreadable.append(unread)
            trouble = str(unread)
            continue
        except Exception as failed:
            raise _ProviderFailed(failed) from failed
        served.append(_served_by(completion))
        name = str(getattr(completion, "model", "") or name)
        try:
            answer, why = answer_of(completion.output, page.schema, len(page.moments))
        except ValueError as unread:
            trouble = str(unread)
            continue
        if answers is not None:
            answers[page.whole] = {"model": name, "reply": completion.output}
        return Reply(_named(model, name), answer, why=why, served_by=tuple(served))
    if len(unreadable) == ASKS:
        raise NothingToRead(unreadable[-1], tuple(served)) from unreadable[-1]
    return Reply(_named(model, name), unread=trouble, served_by=tuple(served))


def _served_by(completion: Any) -> str:
    """The upstream a router says served a call, off its completion; empty
    where it named none, or the response held nothing to read it from."""
    return str(getattr(completion, "served_by", "") or "")


def _named(model: Any, name: str) -> str:
    """Who answered as ``name``, by :func:`judge_name`: the model, and the
    effort ``model`` asks it to reason at."""
    return judge_name(name, str(getattr(model, "reasoning_effort", NO_REASONING)))
