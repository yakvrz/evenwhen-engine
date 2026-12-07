"""Asking a judging pass's prompts of its models: each open rule's prompt written, one
conversation after another, and the prompts put to the pass's models, as many at once as the
pass allows, the prompts that begin alike asked in turn so a provider's cache can serve what
they share; each conversation's results given as soon as they are all in.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import replace
from functools import partial
from typing import Any, NamedTuple

from evenwhen.core.contracts import BRIEF_CHECK_STAGE, HEARING_STAGE, JUDGE_STAGE
from evenwhen.core.json_contracts import canonical_json
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.shown_brief import shown_brief
from evenwhen.evaluation.answered import Answers, Unanswered
from evenwhen.evaluation.asking import Replies
from evenwhen.evaluation.judge_interface import (
    ConversationJudged,
    ConversationToJudge,
    PackageFacts,
    PageRead,
    RuleJudged,
)
from evenwhen.evaluation.judge_names import THE_BRIEF_CHECK, THE_HEARING_JUDGE, THE_JUDGE
from evenwhen.evaluation.judge_pages import page_of
from evenwhen.evaluation.judging_stopped import DeadlinePassed
from evenwhen.evaluation.logged_provider import Guarded, Halted, refuse_once_set
from evenwhen.evaluation.outcome import brief_followed, outcome_on
from evenwhen.evaluation.page import Page
from evenwhen.evaluation.trial import Seat, Trial
from evenwhen.package.recorded import Recorded


class Model(NamedTuple):
    """One of the models a pass judges with: its stage, its name as a report
    names it (:func:`~evenwhen.evaluation.judge_names.judge_name`), its
    provider, and the replies it gave, kept and new."""

    stage: str
    name: str
    provider: Any
    replies: Replies


class Asked(NamedTuple):
    """One conversation as a pass asks of it: what the judge is asked of it, and how it is
    built as recorded, once, when first needed."""

    conversation: ConversationToJudge
    recorded: Callable[[], Recorded]


def asked(conversations: Sequence[Asked], facts: PackageFacts, models: Sequence[Model],
          max_parallelism: int, unanswered: list[str], *,
          read_of: Callable[[str, str], PageRead], deadline: Deadline | None = None,
          trial: Trial | None = None) -> Generator[ConversationJudged, None, None]:
    """What ``models`` come to on each open rule of ``conversations``, and on each brief they
    check, under the package's ``facts``: each conversation as soon as every one of its results
    is in. A rule whose page its model has no answer to yet is pending: the page is added to
    ``unanswered``. Where ``models`` holds the brief check, each conversation whose brief is
    checked carries whether its counterpart followed its brief, and, of a departure, whether the
    conversation still reached the situation its scenario is built around (:func:`brief_followed`).
    ``read_of`` gives, of a page in a stage by its fingerprint, the page as a result read it:
    when the judging that asked the reply it was answered by began, and the input tokens of the
    first call that answered it.

    Every page is written before any of them is asked, one conversation after another on a
    thread of their own. The pages of a conversation that begin alike are asked in turn
    (:func:`_alike`): the first of them alone, and the rest once it is answered, when the
    provider's cache holds what they share; a page no other begins as it does marks nothing for
    the cache to keep. A page that begins as a page of another conversation does through the
    tools block marks the end of the tools block too (:func:`_alike_through_tools`), so the
    later conversations' pages can read that much from the cache, and their groups are asked
    after the rest. Up to ``max_parallelism`` calls are asked at once, of every conversation.

    The first call to any model waits for ``trial``, of every model in ``models`` a page can be
    put to (`evaluation/trial.py`), and every other call for that one; by default a trial that
    refuses the pass. The trial is started as soon as the first page a model has no reply for is
    written, so it runs while the rest are written. A trial page the answers file does not
    answer is added to ``unanswered``, and while one is, every result that rests on a page is
    pending.

    Where ``deadline`` passes, no page is asked after it: the work not yet started is
    cancelled, the pages in flight are waited for up to two thirds of the deadline's grace, what
    landed of each unfinished conversation is given, and :class:`DeadlinePassed` is raised.
    Whatever stops one rule's judging stops the judging: no page is asked after it, what landed
    is given, and it is raised."""
    asking = _Asking(conversations, facts, models, max_parallelism, trial=trial,
                     read_of=read_of)
    return asking.results(unanswered, deadline)


class _Asking:
    """The asking of a pass's conversations on a pool of threads: the work, each open rule on a
    conversation by its place; the models and the guards around their providers; the pools, the
    locks and the flag that stops the judging; and what is judged, as it lands.

    ``held`` guards the futures and the stop: no future is made once the stop is set.
    ``building`` guards the conversations built as recorded, and ``landing`` what has landed.
    The pages are written on a pool of one thread, ``writing``, and asked on ``pool``."""

    def __init__(self, conversations: Sequence[Asked], facts: PackageFacts,
                 models: Sequence[Model], max_parallelism: int, *, trial: Trial | None,
                 read_of: Callable[[str, str], PageRead]) -> None:
        self.conversations, self.facts, self.read_of = conversations, facts, read_of
        self.judge, self.brief, self.hearing = (
            next((one for one in models if one.stage == stage), None)
            for stage in (JUDGE_STAGE, BRIEF_CHECK_STAGE, HEARING_STAGE))
        #: Each open rule to judge, by its conversation's place.
        self.work = [(at, rule) for at, one in enumerate(conversations)
                     for rule in one.conversation.rules]
        self.briefs = ([at for at, one in enumerate(conversations) if one.conversation.brief]
                       if self.brief is not None else [])
        #: Each conversation's work, by the conversation's place.
        self.of_conversation: dict[int, list[int]] = {}
        for index, (at, _rule) in enumerate(self.work):
            self.of_conversation.setdefault(at, []).append(index)
        self.stop = threading.Event()
        self.stopped_by: list[BaseException] = []
        self.trial = trial or Trial(seats([one for one in models
                                           if one.stage in self.seated()]))
        self.stopping_at = {model.stage: Guarded(model.provider,
                                                 lambda: refuse_once_set(self.stop))
                            for model in models}
        self.asking = {stage: Guarded(provider,
                                      lambda: self.trial.before_asking(self.stopping_at))
                       for stage, provider in self.stopping_at.items()}
        #: Each rule's result, by its place in the work, and the pages it waits on.
        self.placed: dict[int, tuple[RuleJudged, tuple[str, ...]]] = {}
        #: Each rule whose page is written, by its place in the work: the model it goes to.
        self.seated_at: dict[int, Model] = {}
        #: Each brief checked, by its conversation's place.
        self.checked: dict[int, Mapping[str, Any]] = {}
        #: How many results each conversation still waits on, by its place.
        self.left = {at: len(self.of_conversation.get(at, ())) + (at in self.briefs)
                     for at in range(len(conversations))}
        #: The places of the conversations finished and not yet given.
        self.finished = [at for at, count in self.left.items() if not count]
        self.given: set[int] = set()
        self.held = threading.Lock()
        self.landing = threading.Lock()
        self.writing = ThreadPoolExecutor(max_workers=1)
        self.built: dict[int, Recorded] = {}
        self.building = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=max_parallelism)
        self.futures: list[Future] = []
        #: Each conversation's pages to ask, in the order of the conversations.
        self.to_ask: list[list[tuple[int, Model, str, Page]]] = []
        self.trial_started = False

    def seated(self) -> set[str]:
        """The stages a page of the pass can go to: for each rule judged on a conversation, open
        or settled by its code, the audio judge where it is given the recording of a spoken
        conversation and the pass has one, and the judge otherwise; and the brief check where a
        brief is checked."""
        seated = {self.seat_of(recording, one.conversation.row)[0].stage
                  for one in self.conversations for recording in one.conversation.given_recording}
        if self.briefs:
            seated.add(BRIEF_CHECK_STAGE)
        return seated

    def results(self, unanswered: list[str],
                deadline: Deadline | None) -> Generator[ConversationJudged, None, None]:
        """Write and ask every page and check every brief, giving each conversation as it is
        finished (:func:`asked`).

        Every future is waited for in the order it was made, and each is made by the work that
        comes before it, the pages written or the page asked first, before that work ends, so
        none is left unwaited. A failure of a judging model's provider stops the judging: no page
        is asked after it, the work not yet started is cancelled, and the failure raised is the
        one that stopped it. The deadline stops it alike, waiting a bounded time for the pages in
        flight."""
        with self.held:
            self.futures.append(self.writing.submit(self.stopping, self.written_and_asked))
            self.futures.extend(self.pool.submit(self.stopping, self.brief_checked, at)
                                for at in self.briefs)
        try:
            for _ in self.waited(deadline):
                yield from self.given_now()
        except GeneratorExit:
            self.halt(wait_for_flight=True)
            raise
        except DeadlinePassed:
            with self.held:
                self.stop.set()
                in_flight = [one for one in self.futures if not one.done()]
            self.writing.shutdown(wait=False, cancel_futures=True)
            self.pool.shutdown(wait=False, cancel_futures=True)
            wait(in_flight, timeout=deadline.grace * 2 / 3 if deadline is not None else 0)
            yield from self.unfinished()
            raise
        except BaseException:
            self.halt(wait_for_flight=True)
            yield from self.unfinished()
            raise
        self.writing.shutdown(wait=True)
        self.pool.shutdown(wait=True)
        yield from self.given_now()
        unanswered += self.trial.pending
        for index in range(len(self.work)):
            unanswered += self.placed[index][1]

    def halt(self, *, wait_for_flight: bool) -> None:
        with self.held:
            self.stop.set()
        self.writing.shutdown(wait=wait_for_flight, cancel_futures=True)
        self.pool.shutdown(wait=wait_for_flight, cancel_futures=True)

    def waited(self, deadline: Deadline | None) -> Iterator[None]:
        """Wait for every future, in the order it was made, those made while waiting among
        them, after each; raise :class:`DeadlinePassed` once ``deadline`` passes, and the
        failure that stopped the judging where a future was halted by it."""
        read = 0
        while True:
            with self.held:
                if read == len(self.futures):
                    break
                future = self.futures[read]
            read += 1
            left = None if deadline is None else max(0.0, deadline.at - time.monotonic())
            halted = False
            try:
                future.result(timeout=left)
            except FuturesTimeout:
                raise DeadlinePassed() from None
            except Halted:
                halted = True
            if halted:
                raise self.stopped_by[0]
            yield None

    def given_now(self) -> Iterator[ConversationJudged]:
        """Each conversation finished since the last were given."""
        with self.landing:
            finished, self.finished = self.finished, []
            self.given.update(finished)
        for at in finished:
            yield self.judged(at, finished=True)

    def unfinished(self) -> Iterator[ConversationJudged]:
        """What landed of each conversation not given yet, where its page was written or
        anything landed."""
        with self.landing:
            reached = sorted({self.work[index][0] for index in self.seated_at}
                             | set(self.checked))
            left = [at for at in reached if at not in self.given]
            self.given.update(left)
        for at in left:
            yield self.judged(at, finished=False)

    def judged(self, at: int, *, finished: bool) -> ConversationJudged:
        """The conversation at ``at`` as it stands: each rule's result landed, in the order of
        the work, pending where a trial page is pending and it rests on a page; and each rule
        whose page is written with nothing landed, pending."""
        with self.landing:
            rules = [self.placed[index][0] if index in self.placed else
                     RuleJudged(self.work[index][1].name, self.seated_at[index].stage,
                                self.seated_at[index].name, pending=True)
                     for index in self.of_conversation.get(at, ())
                     if index in self.placed or index in self.seated_at]
            brief = self.checked.get(at)
        if self.trial.pending:
            rules = [RuleJudged(one.rule, one.stage, one.decided_by, pending=True)
                     if one.read else one for one in rules]
        return ConversationJudged(self.conversations[at].conversation.conversation,
                                  tuple(rules), brief, finished)

    def landed(self, at: int, *, index: int | None = None,
               result: tuple[RuleJudged, tuple[str, ...]] | None = None,
               brief: Mapping[str, Any] | None = None) -> None:
        """A result landed on the conversation at ``at``: the rule's at ``index`` in the work,
        or its brief check's."""
        with self.landing:
            if index is not None and result is not None:
                self.placed[index] = result
            if brief is not None:
                self.checked[at] = brief
            self.left[at] -= 1
            if not self.left[at]:
                self.finished.append(at)

    def seat_of(self, recording: bool, row: Mapping[str, Any]) -> tuple[Model, str]:
        """Who is asked a rule's page on a conversation, with the seat's name: the audio
        judge, for a rule given ``RECORDING`` on a spoken conversation, and the judge
        otherwise."""
        if recording and row.get("speech") and self.hearing is not None:
            return self.hearing, THE_HEARING_JUDGE
        return self.judge, THE_JUDGE

    def stopping(self, run: Any, *arguments: Any) -> Any:
        try:
            return run(*arguments)
        except Halted:
            raise
        except BaseException as failure:
            self.stopped_by.append(failure)
            self.stop.set()
            raise

    def ask(self, run: Any, *arguments: Any) -> None:
        """Ask ``run`` in the pool, unless the judging has stopped."""
        with self.held:
            if not self.stop.is_set():
                self.futures.append(self.pool.submit(self.stopping, run, *arguments))

    def in_turn(self, first: Callable[[], None], rest: Sequence[Callable[[], None]]) -> None:
        """Ask ``first``'s page now, and each of ``rest`` once it is answered."""
        first()
        for one in rest:
            self.ask(one)

    def recorded_of(self, at: int) -> Recorded:
        """The conversation at ``at`` as it was recorded, built once and shared by its rules
        and its brief check."""
        with self.building:
            if at not in self.built:
                self.built[at] = self.conversations[at].recorded()
            return self.built[at]

    def brief_checked(self, at: int) -> None:
        conversation = self.conversations[at].conversation
        row = conversation.row
        self.landed(at, brief=brief_followed(
            shown_brief(row["brief"]) or "", self.recorded_of(at),
            model=self.asking[self.brief.stage],
            answers=self.brief.replies, names=self.facts.names, manner=row.get("manner"),
            situation=conversation.situation))

    def written(self, at: int) -> None:
        """Write the page of each open rule of the conversation at ``at``. The first page a
        model has no reply kept for starts the trial, so it runs while the other conversations
        are written."""
        pages: list[tuple[int, Model, str, Page]] = []
        for index in self.of_conversation.get(at, ()):
            _at, rule = self.work[index]
            asked, named = self.seat_of(rule.recording, self.conversations[at].conversation.row)
            with self.landing:
                self.seated_at[index] = asked
            page = page_of(rule, self.recorded_of(at), self.facts)
            if not isinstance(page, Page):
                self.landed(at, index=index, result=(
                    RuleJudged(rule.name, asked.stage, asked.name, fault=page), ()))
                continue
            pages.append((index, asked, named, page))
            if not self.trial_started and page.whole not in asked.replies:
                self.trial_started = True
                self.ask(self.trial.ask_now, self.stopping_at)
        self.to_ask.append(pages)

    def written_and_asked(self) -> None:
        """Write every conversation's pages, then ask them, each group of a conversation's
        pages that begin alike in turn (:func:`_alike`). Of the groups of different
        conversations that begin alike through the tools block (:func:`_alike_through_tools`),
        the first is asked before the others, which are asked after every group that shares
        nothing with an earlier one."""
        for at in range(len(self.conversations)):
            self.written(at)
        across = _alike_through_tools([[(asked, page) for _, asked, _, page in pages]
                                       for pages in self.to_ask])
        leading, following = [], []
        for pages, follows in zip(self.to_ask, across, strict=True):
            for group, cached in _alike([(asked, page) for _, asked, _, page in pages]):
                calls = [partial(self.judges, *pages[one][:3],
                                 replace(pages[one][3], cached=cached,
                                         tools_cached=follows[one] is not None))
                         for one in group]
                (following if follows[group[0]] else leading).append((calls[0], calls[1:]))
        for first, rest in [*leading, *following]:
            self.ask(self.in_turn, first, rest)

    def judges(self, index: int, asked: Model, named: str, page: Page) -> None:
        at, rule = self.work[index]
        try:
            found = outcome_on(page, seat=named, model=self.asking[asked.stage],
                               answers=asked.replies)
        except Unanswered as pending:
            self.landed(at, index=index, result=(
                RuleJudged(rule.name, asked.stage, asked.name, pending=True), pending.pages))
            return
        read = tuple(self.read_of(asked.stage, one.sha256) for one in found.read)
        self.landed(at, index=index, result=(
            replace(found, stage=asked.stage, decided_by=asked.name, read=read), ()))


def _alike_through_tools(conversations: Sequence[Sequence[tuple[Model, Page]]]
                         ) -> list[list[bool | None]]:
    """Of each conversation's pages, each beside the model it is put to, whether a page of
    another conversation begins as it does through the end of the tools block
    (:attr:`~evenwhen.evaluation.page.Page.tools_end`): the same model, system message, reply
    schema and user message up to there, which a provider's cache can serve one of from the
    other. Only pages their model has no reply kept for are counted. Each page is None where no
    other conversation's page begins so, False on the first conversation that has the
    beginning, and True on every later one."""
    beginnings = [[(model.stage, page.system, canonical_json(page.schema),
                    page.user[:page.tools_end])
                   if page.tools_end and page.whole not in model.replies else None
                   for model, page in pages] for pages in conversations]
    having: dict[Any, list[int]] = {}
    for at, keys in enumerate(beginnings):
        for key in keys:
            if key is not None:
                held = having.setdefault(key, [])
                if not held or held[-1] != at:
                    held.append(at)
    return [[None if key is None or len(having[key]) < 2 else having[key][0] != at
             for key in keys] for at, keys in enumerate(beginnings)]


def _alike(pages: Sequence[tuple[Model, Page]]) -> list[tuple[list[int], bool]]:
    """One conversation's ``pages``, each beside the model it is put to, in groups of those
    that begin alike: the same model, system message, reply schema and everything before what
    its rule alone is given (:attr:`~evenwhen.evaluation.page.Page.shared`), which a provider's
    cache can serve one of from another. Each group is its pages' places, the first of them a
    page its model has no reply kept for, where any is, and whether its calls mark the beginning
    they share for the cache to keep: only where two or more of its pages are still to be
    asked."""
    groups: dict[Any, list[int]] = {}
    for place, (model, page) in enumerate(pages):
        alike = ((model.stage, page.system, canonical_json(page.schema), page.user[:page.shared])
                 if page.shared else place)
        groups.setdefault(alike, []).append(place)
    turns = []
    for places in groups.values():
        unasked = [one for one in places if pages[one][1].whole not in pages[one][0].replies]
        first = unasked[0] if unasked else places[0]
        turns.append(([first, *(one for one in places if one != first)],
                      len({pages[one][1].whole for one in unasked}) > 1))
    return turns


def seats(models: Sequence[Model]) -> list[Seat]:
    """The seats of a pass's models, as its trial names them, each marked
    where an answers file gives its replies (:class:`Answers`)."""
    seats = {JUDGE_STAGE: THE_JUDGE, BRIEF_CHECK_STAGE: THE_BRIEF_CHECK,
             HEARING_STAGE: THE_HEARING_JUDGE}
    return [Seat(model.stage, seats[model.stage], model.name, isinstance(model.provider, Answers))
            for model in models]
