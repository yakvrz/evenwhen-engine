"""The pages a run or a judging pass puts to a judging model, counted before
it starts, and how long each is."""
from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.authoring.conversation import Conversation, Message, Response
from evenwhen.core import endings, logged_calls
from evenwhen.core.call_log import MEASURED_CALL_RECORD_SCHEMAS
from evenwhen.core.contracts import BRIEF_CHECK_STAGE, CALL_LOGS_DIR, JUDGE_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.core.json_contracts import canonical_json, sha256_text
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.report_format import counted
from evenwhen.episodes.shown_brief import shown_brief
from evenwhen.estimates import recorded_runs
from evenwhen.estimates.token_priors import (
    PRIOR_WEIGHT_CALLS,
    asked_under,
    blended,
)
from evenwhen.evaluation import trial
from evenwhen.evaluation.answered import kept_answers
from evenwhen.evaluation.asking import ASKS
from evenwhen.evaluation.estimate_interface import SyntheticConversation
from evenwhen.evaluation.judge_in_process import recorded_of
from evenwhen.evaluation.judge_interface import ConversationToJudge, PackageFacts, RuleToJudge
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.judge_pages import brief_page_for, page_for
from evenwhen.evaluation.judge_reply import BRIEF_PROTOCOL_VERSION, layout_versions
from evenwhen.evaluation.judging_request import package_facts, situation_of
from evenwhen.evaluation.page import (
    Page,
    brief_prefix,
    is_asked_again,
    prefixes_of,
    requirement_prefix,
)
from evenwhen.evaluation.page_tools import declarations
from evenwhen.evaluation.taken_rules import opened, taken_of
from evenwhen.package.host import Succeeded
from evenwhen.package.loaded import Package, RequirementData
from evenwhen.package.recorded import Recorded
from evenwhen.runs import artifacts as run_artifacts

#: The page the estimate prices a call from, stated so a reader can dispute
#: it: its fixed words — the system message, the evidence's five labels, the
#: requirement's tags and its reply schema — 1178 tokens; a message, or a
#: response's text, 69; a call 46; the records at the start and at the end,
#: each 285; the requirement's statement, the references and the
#: tools as the page writes them, and the names of the package's references
#: in the reply schema, at 4.15 characters a token, all under the
#: o200k_base encoding; and one response's instructions, priced apart
#: (`_INSTRUCTIONS_TOKENS`). These are a prior about how long a page is; a
#: run of this package measures it, and the page is scaled by the ratio of
#: what it measured to the page priced (`_judge_pricing` in
#: `estimates/judging.py`). Judging a run already played prices each page as it
#: is written, at the same characters a token.
_PAGE_TOKENS = 1178
_MESSAGE_TOKENS = 69
_CALL_TOKENS = 46
_RECORDS_TOKENS = 285
#: A response's instructions are a system prompt, its policy within it, and
#: the agent's tools, and no synthetic episode holds a real one. The prior is
#: that of a long one, a support policy and many tools, so that a page is not
#: priced below what it carries before a run measures it.
_INSTRUCTIONS_TOKENS = 4500
CHARACTERS_PER_TOKEN = 4.15


#: The most calls the executor makes of one page it puts to a model: the
#: page, and the page asked again where a reply's quote is not found, each
#: asked once more where its reply cannot be read (`evaluation/outcome.py`).
ASKS_A_PAGE = 2 * ASKS


def _happening_tokens(one: Message | Response) -> float:
    if isinstance(one, Message):
        return _MESSAGE_TOKENS
    return _MESSAGE_TOKENS + _CALL_TOKENS * len(one._calls)


class Judging(NamedTuple):
    """The pages a judging model is asked, as the estimate counts them: how
    many calls, the page tokens of each, what the count stands on, and the
    dry run's ceiling on it where it has one; the most calls the executor
    can make of them, ``calls_at_most``, each page at every ask it can take
    (:data:`ASKS_A_PAGE`), ``calls`` where it is not given; the calls the
    reserve is never below, ``reserved_calls``, the likely calls with the
    trial's at its most, ``calls`` where it is not given; its pages by the
    requirement each asks and by the prefix each begins with, each by how
    many of its calls it stands for, a pass's own pages exactly and a run's
    as the dry run's pages fall; the longest page, ``longest``, in tokens: of a
    run, the longest a requirement that can reach the judge would put, and of a
    pass, the longest it sends; and, by prefix, what
    :func:`placed_in_conversations` finds of the pages in a conversation of
    :data:`PLACED_FROM` pages or more, ``placed``, in the same units as
    ``prefixes``."""

    calls: float
    page: float
    basis: str
    upper_bound: float | None = None
    ceiling: str = ""
    calls_at_most: float | None = None
    reserved_calls: float | None = None
    requirements: Mapping[str, float] = {}
    prefixes: Mapping[str, float] = {}
    longest: float = 0.0
    placed: Mapping[str, tuple[float, float, float]] = {}


#: The fewest prompts a conversation is put to the judge in one pass for its prompts to be
#: priced by their place in it (:func:`placed_in_conversations`): of fewer, a provider serves
#: little or nothing from its cache, and the cold cache prices them.
PLACED_FROM = 3


def placed_in_conversations(conversations: Iterable[Sequence[Page]],
                            seen: Collection[str] = ()) -> dict[str, tuple[float, float, float]]:
    """What a provider's cache can serve of a pass's pages by their place in their
    conversation, ``conversations`` each conversation's pages in the order the executor asks
    them: of a conversation of :data:`PLACED_FROM` pages or more, the first page is served
    through its tools block where a page of another conversation that begins as it does
    through there was asked before it in the pass
    (:attr:`~evenwhen.evaluation.page.Page.tools_end`), else its prefix where a page on the
    same prefix was, or is one of ``seen``, and nothing otherwise; every later page is served
    what it shares with the conversation's other pages
    (:attr:`~evenwhen.evaluation.page.Page.shared`); each with its system message, and never
    more than the page. By the prefix of each page: how many such pages, their tokens as
    written and the tokens served, at ``CHARACTERS_PER_TOKEN`` characters a token."""
    placed: dict[str, list[float]] = {}
    seen = set(seen)
    seen_through_tools: set[str] = set()

    def through_tools(page: Page) -> str | None:
        return (sha256_text(canonical_json({"system": page.system, "schema": page.schema,
                                            "user": page.user[:page.tools_end]}))
                if page.tools_end else None)

    for pages in conversations:
        beginnings = {through_tools(page) for page in pages} - {None}
        if len(pages) < PLACED_FROM:
            seen.update(page.prefix_sha256 for page in pages)
            seen_through_tools |= beginnings
            continue
        for at, page in enumerate(pages):
            prefix = page.prefix_sha256
            shared = (page.shared if at
                      else page.tools_end if through_tools(page) in seen_through_tools
                      else page.prefix if prefix in seen else None)
            length = written_tokens(page)
            served = (0.0 if shared is None
                      else min(length, (len(page.system) + shared) / CHARACTERS_PER_TOKEN))
            held = placed.setdefault(prefix, [0.0, 0.0, 0.0])
            held[0] += 1.0
            held[1] += length
            held[2] += served
            seen.add(prefix)
        seen_through_tools |= beginnings
    return {prefix: (pages, tokens, served) for prefix, (pages, tokens, served) in placed.items()}


def pages_of_a_run(package: Package, *, scenarios: Sequence[str],
                   synthetic: Sequence[SyntheticConversation], max_turns: int | None,
                   runs_root: Path | None, judge: tuple[str, str],
                   replies: float | None = None) -> Judging:
    """The pages a run asks the judge, one episode of each of ``scenarios``:
    the pages an episode asked ``judge``, ``(model, effort)``, on this
    package's recorded runs (:func:`_pages_asked`), weighed against the
    ceiling as ``token_priors.blended`` weighs a measurement, each page a
    call, and never below what they asked; the dry run's ceiling alone where
    none is recorded: the most pages any of the ``synthetic`` episodes asks, each
    requirement's code run on it with no model. The synthetic episodes are
    those of ``max_turns`` turns, or, for a spoken run, which no count of
    turns bounds and which passes None, the spoken ones the load's dry run
    makes. Each page is priced as :func:`page_tokens` makes it, the mean
    over the pages the synthetic episodes ask, or over every requirement on
    them where they ask none; where ``replies``, the simulated user's likely
    replies a conversation, is given, each page holds only as much of its
    conversation as those replies and the agent's answer to each take, and the
    tools called there, since a synthetic conversation runs to the turn limit,
    calling every tool, and a played one seldom does. The pages
    fall among the requirements, and the prefixes they begin with, as the pages
    priced do."""
    spoken = max_turns is None
    recorded = [_synthetic(package, one) for one in synthetic]
    taken = taken_of(package.requirements)
    synthetic = [replace(made, asked=opened(made.asked, episode, taken)[0])
                 for made, episode in zip(synthetic, recorded, strict=True)]
    asking, every, longest = _pages_priced(package, recorded, synthetic,
                                           None if replies is None else 2 * replies)
    most = float(max((len(one) for one in asking), default=0))
    priced = [asked for one in asking for asked in one] or every
    page = (sum(tokens for _, tokens in priced) / len(priced) if priced
            else float(_PAGE_TOKENS))
    prefix_of = {one.name: requirement_prefix(package.names) for one in package.requirements}
    requirements: dict[str, float] = {}
    prefixes: dict[str, float] = {}
    for requirement, _tokens in priced:
        requirements[requirement.name] = requirements.get(requirement.name, 0.0) + 1.0
        prefix = prefix_of[requirement.name]
        prefixes[prefix] = prefixes.get(prefix, 0.0) + 1.0
    made = ("spoken synthetic conversations" if spoken
            else f"synthetic conversations of {max_turns} turns")
    ceiling = (f"at most {counted(round(most), 'prompt')} per conversation: the most any of "
               f"{len(recorded)} {made} needs, with each rule's code run on it and no model by the "
               "dry run")
    measured = _pages_asked(recorded_runs.package_runs(runs_root, package.identity()), judge)
    episodes = sum(held for held, _ in measured)
    asked = sum(pages for _, pages in measured)
    named = judge_name(*judge)
    if episodes:
        mean = asked / episodes
        an_episode = max(mean, blended(mean, asked, most))
        basis = (f"{counted(len(scenarios), 'conversation')} at {an_episode:.0f} prompts per "
                 f"conversation: {mean:.0f} per conversation, measured over "
                 f"{counted(episodes, 'judged conversation')} of this package's calls to {named} "
                 f"under {_LAYOUT}, {asked} prompts in all, weighted against the dry run's upper "
                 f"bound as {PRIOR_WEIGHT_CALLS} calls")
    else:
        an_episode = most
        basis = (f"{counted(len(scenarios), 'conversation')} at the dry run's upper bound: this "
                 f"package has no judged conversation recorded in calls to {named} under {_LAYOUT}")
    if replies is not None:
        basis += (f"; each conversation on a prompt as long as {replies:.1f} simulated user "
                  "replies and the agent's answers to them")
    return Judging(len(scenarios) * an_episode, page, f"{basis}{_ASSUMED_LENGTH}",
                   upper_bound=len(scenarios) * most, ceiling=ceiling,
                   calls_at_most=len(scenarios) * len(package.requirements) * ASKS_A_PAGE,
                   requirements=requirements, prefixes=prefixes, longest=longest,
                   placed=_placed_of_a_run(package, recorded, synthetic, asking, prefix_of,
                                           many=len(scenarios) > 1))


def _pages_priced(package: Package, recorded: Sequence[Recorded],
                  synthetic: Sequence[SyntheticConversation], turns: float | None
                  ) -> tuple[list[list[tuple[RequirementData, float]]],
                             list[tuple[RequirementData, float]], float]:
    """Of each synthetic episode, ``recorded`` as recorded and ``synthetic`` as made, the pages
    it asks, each requirement by its page's tokens as :func:`page_tokens` makes them, with only
    the first ``turns`` of the conversation where they are given; every requirement's page on
    every episode, alike; and the longest page a requirement that can reach the judge would put,
    with the whole conversation."""
    asking: list[list[tuple[RequirementData, float]]] = []
    every: list[tuple[RequirementData, float]] = []
    longest = 0.0
    for episode, made in zip(recorded, synthetic, strict=True):
        conversation = episode.conversation()
        tokens = [(one, page_tokens(one, conversation, package.tools, package.requirements,
                                    turns=turns))
                  for one in package.requirements]
        every += tokens
        asked = {one.name for one in made.asked}
        asking.append([(one, page) for one, page in tokens if one.name in asked])
        longest = max([longest, *(page_tokens(one, conversation, package.tools,
                                              package.requirements)
                                  for one in package.requirements if one.reaches_judge)])
    return asking, every, longest


#: How a run's basis says its prompts are as long as the synthetic conversations make them.
_ASSUMED_LENGTH = "; each prompt priced from the assumed prompt token counts"


def with_the_measured_length(pages: Judging,
                             token_priors: Mapping[str, Any] | None) -> Judging:
    """A run's pages, ``pages``, each as long as the pages this package's recorded calls to
    the judge sent under this protocol's layout were as written, on average, weighed against
    the length the synthetic conversations give as ``token_priors.blended`` weighs a
    measurement (``token_priors``, ``token_priors.resolve_token_priors``); as they are where
    no such call is recorded. A synthetic conversation runs to the turn limit, and a played
    one seldom does."""
    measured = ((((token_priors or {}).get("measured") or {}).get(JUDGE_STAGE) or {})
                .get("own") or {}).get("layout") or {}
    if not measured.get("page_characters"):
        return pages
    characters, calls, versions = measured["page_characters"]
    mean = characters / CHARACTERS_PER_TOKEN
    page = blended(mean, calls, pages.page)
    return pages._replace(page=page, basis=(
        f"{pages.basis.removesuffix(_ASSUMED_LENGTH)}; each prompt priced at {page:,.0f} tokens as "
        f"written: the mean of the {counted(calls, 'prompt')} this package's calls to the judge "
        f"sent{asked_under(versions)}, {mean:,.0f}, weighted against "
        f"{pages.page:,.0f} from the assumed prompt token counts as "
        f"{PRIOR_WEIGHT_CALLS} calls"))


def _synthetic(package: Package, made: SyntheticConversation) -> Recorded:
    """The synthetic episode ``made`` as recorded, read by the package's declarations, whether
    each call succeeded as the dry run found it."""
    recorded = Recorded(made.turns, made.snapshots, package.tools, package.records,
                        ended=made.ended)
    recorded.reads = Succeeded(made.succeeded)
    return recorded


def _placed_of_a_run(package: Package, recorded: Sequence[Recorded],
                     synthetic: Sequence[SyntheticConversation],
                     asking: Sequence[Sequence[tuple[RequirementData, float]]],
                     prefix_of: Mapping[str, str], *, many: bool
                     ) -> dict[str, tuple[float, float, float]]:
    """:func:`placed_in_conversations` for a run's pages, as the dry run's pages fall: each
    synthetic episode that asks :data:`PLACED_FROM` pages or more, ``asking`` its requirements
    and the tokens of each page, puts each page on its requirement's prefix, ``prefix_of``,
    served the share of its tokens the pages of the synthetic episode that asks the most are
    served on that prefix, each page of it written out, or of them all where none of them is
    on it. Where the run plays ``many`` conversations, the first page of each finds its
    prefix asked before it, by an earlier conversation."""
    placing = [one for one in range(len(recorded)) if len(asking[one]) >= PLACED_FROM]
    if not placing:
        return {}
    most = max(placing, key=lambda one: len(asking[one]))
    facts = package_facts(package)
    written = [page for rule in synthetic[most].asked
               if (page := _written(rule, recorded[most], facts)) is not None]
    shares = placed_in_conversations(
        [written], seen={page.prefix_sha256 for page in written} if many else ())
    overall = (sum(one[2] for one in shares.values())
               / max(1.0, sum(one[1] for one in shares.values())))
    placed: dict[str, list[float]] = {}
    for at in placing:
        for requirement, tokens in asking[at]:
            prefix = prefix_of[requirement.name]
            held = shares.get(prefix)
            share = held[2] / held[1] if held and held[1] else overall
            one = placed.setdefault(prefix, [0.0, 0.0, 0.0])
            one[0] += 1.0
            one[1] += tokens
            one[2] += tokens * share
    return {prefix: (pages, tokens, served) for prefix, (pages, tokens, served) in placed.items()}


def _pages_asked(runs: Sequence[Path], judge: tuple[str, str]) -> list[tuple[int, int]]:
    """What this package's recorded runs, ``runs``, asked under this protocol's layout,
    from their call logs: for each set of judged episodes, how many episodes
    it holds, and the distinct pages ``judge``, ``(model, effort)``, was asked of
    them; each page as it was first asked, never a page asked
    again. A set judged under more than one version of the layout is counted
    under the one that asked the judge the most pages of it, the latest of
    those tied, and under it alone: each version asks an outcome on a page of
    its own, and a pass judging part of the episodes asks fewer.

    The runs are the package's, wherever they are kept beneath the runs root,
    as the token priors find them (``recorded_runs.package_runs``). A call log
    names no episode, so a run's
    pages are counted over the episodes it holds that were judged, each
    known by the session it was played in. Runs holding the same played
    episodes are one measurement, their pages pooled: a copy of a run judged
    again calls only the pages the answers it was copied with leave
    unanswered, and a copy of its call logs repeats calls counted already."""
    held: dict[frozenset[str], dict[str, set[str]]] = {}
    for log in logs(runs, JUDGE_STAGE):
        sessions = _judged_sessions(log.parent.parent)
        if not sessions:
            continue
        for version, logged in _pages_by_version(log, judge).items():
            if logged.first:
                held.setdefault(sessions, {}).setdefault(version, set()).update(logged.first)
    return [(len(sessions), max((len(by_version[one]) for one in layout_versions()
                                 if one in by_version), default=0))
            for sessions, by_version in held.items()]


def logs(runs: Sequence[Path], stage: str) -> list[Path]:
    """The call logs of ``stage`` the runs ``runs`` hold."""
    return [log for run in runs if (log := run / CALL_LOGS_DIR / f"{stage}.jsonl").is_file()]


def _judged_sessions(run: Path) -> frozenset[str]:
    """The sessions of the episodes ``run`` holds, each of them judged; none
    where its episodes cannot be read, or where the agent never replied on one
    of them (``endings.held``). What such an episode is judged on, nothing or a call the agent
    was silent on, is no measure of a conversation, so the run's pages, which its call log can't
    split by episode, measure nothing."""
    try:
        rows = list(read_jsonl(run / run_artifacts.EPISODES))
        if not all(endings.held(row) for row in rows):
            return frozenset()
        return frozenset(str(row["session_id"]) for row in rows)
    except (OSError, ValueError, KeyError):
        return frozenset()


class LoggedPages(NamedTuple):
    """The distinct pages a call log holds calls of one model on, each by its
    fingerprint: those asked first and those asked again."""

    first: set[str]
    again: set[str]


def _logged_pages() -> LoggedPages:
    return LoggedPages(set(), set())


def _pages_logged(log: Path, model: tuple[str, str]) -> LoggedPages:
    """The pages a call log holds calls of ``model``, ``(model, effort)``,
    on, under any version of the stage's prompt, of this layout or an earlier one."""
    every = _logged_pages()
    for logged in _pages_by_version(log, model, every_version=True).values():
        for pages, more in zip(every, logged, strict=True):
            pages |= more
    return every


def _pages_by_version(log: Path, model: tuple[str, str],
                      versions: Sequence[str] | None = None, *,
                      every_version: bool = False) -> dict[str, LoggedPages]:
    """The pages a call log holds calls of ``model``, ``(model, effort)``, on, by the
    version of the prompt each page was asked under, of ``versions``, those of this
    protocol's layout where none are named, or of every version where
    ``every_version``. The trial's calls, marked ``trial`` in the log,
    ask no page of the package's (`evaluation/trial.py`), and are left
    out."""
    pages = _PAGES_OF_A_LOG.get(_stamp(log), {})
    if model not in pages:
        pages = {}
        for _row in _indexing_pages(log, [model], pages):
            pass
    versions = layout_versions() if versions is None else versions
    return {version: LoggedPages(*(set(one) for one in logged))
            for version, logged in pages[model].items() if every_version or version in versions}


#: The pages each call log read holds calls of a model on, by the model and
#: the effort it reasoned at, and by the version of the prompt version each
#: was asked under (:func:`_indexing_pages`): under the log's device, inode,
#: size and time of its last change, so a log the estimate has read is not
#: read again for its pages, and a log changed since is.
_PAGES_OF_A_LOG: dict[tuple[int, int, int, int],
                      dict[tuple[str, str], dict[str, LoggedPages]]] = {}


def _stamp(log: Path) -> tuple[int, int, int, int] | None:
    try:
        held = log.stat()
    except OSError:
        return None
    return held.st_dev, held.st_ino, held.st_size, held.st_mtime_ns


def _indexing_pages(log: Path, models: Sequence[tuple[str, str]],
                    pages: dict[tuple[str, str], dict[str, LoggedPages]]
                    ) -> Iterator[Mapping[str, Any]]:
    """The rows of ``log``, as ``logged_calls.logged_rows`` reads them,
    keeping in ``pages`` on the way, and in :data:`_PAGES_OF_A_LOG`, the
    pages the log holds calls of each of ``models``, ``(model, effort)``,
    on, by the version each was asked under (:class:`LoggedPages`)."""
    stamp = _stamp(log)
    pages.update({model: {} for model in models})
    for row in logged_calls.logged_rows(log):
        version = row.get("template_version")
        model = (row.get("model"), row.get("reasoning_effort"))
        if (row.get("schema") in MEASURED_CALL_RECORD_SCHEMAS and not row.get("trial")
                and model in models and isinstance(version, str)
                and isinstance(row.get("prompt_sha256"), str)
                and isinstance(row.get("prompt"), str)):
            logged = pages[model].setdefault(version, _logged_pages())
            (logged.again if is_asked_again(row["prompt"]) else logged.first).add(
                row["prompt_sha256"])
        yield row
    if stamp is not None:
        _PAGES_OF_A_LOG.setdefault(stamp, {}).update(pages)


def reading_pages(models: Sequence[tuple[str, str]]
                  ) -> Callable[[Path], Iterator[Mapping[str, Any]]]:
    """A reader of a call log's rows for the token priors that keeps the
    pages it holds calls of each of ``models`` on (:func:`_indexing_pages`),
    so the estimate reads each log once."""
    return lambda log: _indexing_pages(log, models, {})


#: The versions of this protocol's layout, as an estimate's basis names them:
#: what calls under any of them measured prices this version's.
_LAYOUT = " or ".join(layout_versions())


#: The share of a judging model's pages priced as asked again, where this
#: package's runs have measured none. A reply whose quote is not found where
#: it says is asked once more, on its page with a note beneath
#: (`evaluation/outcome.py`): a call more for a page whose reply did not
#: show where it rests, which a reply quoting what the page shows never
#: needs.
ASKED_AGAIN_PRIOR = 0.1


def asked_again_share(runs: Sequence[Path], model: tuple[str, str],
                      stage: str) -> tuple[float, str]:
    """The share of a judging model's pages in ``stage`` asked again, and
    what it stands on: the distinct pages this package's recorded runs asked
    ``model``, ``(model, effort)``, again under any version of the stage's prompt, over
    the distinct pages they asked it first, weighed against
    :data:`ASKED_AGAIN_PRIOR` as ``token_priors.blended`` weighs a
    measurement, each page a call; the prior alone where none is recorded.
    The runs are those :func:`_pages_asked` reads."""
    first: set[str] = set()
    again: set[str] = set()
    for log in logs(runs, stage):
        logged = _pages_logged(log, model)
        first |= logged.first
        again |= logged.again
    named = judge_name(*model)
    said = "of the prompts sent again after a reply whose quote wasn't found"
    if not first:
        return ASKED_AGAIN_PRIOR, (f"{ASKED_AGAIN_PRIOR:.0%} {said}, an assumption: this package "
                                   f"has no prompt recorded in calls to {named}")
    share = blended(min(1.0, len(again) / len(first)), len(first),
                                ASKED_AGAIN_PRIOR)
    return share, (f"{share:.0%} {said}: {named} was asked {len(again)} again of the {len(first)} "
                   "distinct prompts this package's runs sent it under any prompt version, "
                   f"weighted against an assumed {ASKED_AGAIN_PRIOR:.0%} as "
                   f"{PRIOR_WEIGHT_CALLS} prompts")


def with_the_trial(judging: Judging, asks: bool) -> Judging:
    """``judging`` with the trial's calls of its model, where the pass
    ``asks`` any model anything: its likely asks, each of its pages once, as
    a model that answers it reads it, each call priced as its page is
    written; and at its most, each of its pages twice, since a page whose
    reply cannot be read, or was truncated before it wrote one, is asked once
    more, and the page asked again as often, since a reply whose quote is not
    found is asked again on it, in ``calls_at_most``, which the figure at the
    token cap prices, and in ``reserved_calls``, which the reserve does. A
    pass that asks nothing asks no trial."""
    if not asks:
        return judging
    likely = [written_tokens(page) for page in trial.pages()]
    most = len(trial.pages()) * 2 * ASKS
    calls = judging.calls + len(likely)
    return judging._replace(
        calls=calls, page=(judging.calls * judging.page + sum(likely)) / calls,
        calls_at_most=(judging.calls if judging.calls_at_most is None
                       else judging.calls_at_most) + most,
        reserved_calls=(judging.calls if judging.reserved_calls is None
                        else judging.reserved_calls) + most,
        basis=f"{judging.basis}; and the smoke test's {len(likely)} prompts, sent to the model "
              "before the pass sends any other, each priced once as written. At most, each is "
              f"sent {ASKS} times and as many again on the retry prompt, {most} calls, which "
              "usd_reserved and usd_at_the_token_cap price, since a prompt whose reply can't be "
              "read is sent again, and one whose quote isn't found is sent again on the retry "
              "prompt")


def with_asked_again(judging: Judging, share: float, basis: str) -> Judging:
    """``judging`` with a call more for ``share`` of its pages, each asked
    again, which ``basis`` states. The most calls it can make already count
    every page asked again."""
    return judging._replace(
        calls=judging.calls * (1 + share),
        reserved_calls=(None if judging.reserved_calls is None
                        else judging.reserved_calls * (1 + share)),
        basis=f"{judging.basis}; one more call for {basis}")


def page_tokens(requirement: RequirementData, conversation: Conversation,
                tools: Mapping[str, Mapping[str, Any]],
                requirements: Sequence[RequirementData] = (), *,
                turns: float | None = None) -> float:
    """How long the page for ``requirement`` is, by the priors: its fixed
    words; the requirement's statement, the references it is given, and
    ``tools``, the package's ``TOOLS``, as the page shows them for the
    conversation's calls (:func:`declarations`), written out; the name of each
    reference ``requirements``, the package's, are given, twice, as the reply
    schema every page of an episode shares names it;
    the conversation by its messages, responses and calls, only its first
    ``turns`` where they are given; the records at the start and at the end,
    each a record; and, where it is given them, one response's instructions."""
    happened = list(conversation)
    if turns is not None:
        happened = happened[:max(1, round(turns))]
    shown = declarations(tools, {call.name for one in happened if isinstance(one, Response)
                                 for call in one.calls})
    named = {one.name for each in requirements for one in each.references}
    said = (len(requirement.statement) + sum(len(one) for one in requirement.references)
            + 2 * sum(len(json.dumps(name)) + 2 for name in named))
    return (_PAGE_TOKENS + (said + len(shown)) / CHARACTERS_PER_TOKEN
            + sum(_happening_tokens(one) for one in happened)
            + 2 * _RECORDS_TOKENS + (_INSTRUCTIONS_TOKENS if requirement.instructions else 0))


def written_tokens(page: Page) -> float:
    """How long a page is as it is written: its system message, its user
    message and its reply schema, as a call sends them, at
    ``CHARACTERS_PER_TOKEN`` characters a token."""
    return ((len(page.system) + len(page.user) + len(json.dumps(page.schema)))
            / CHARACTERS_PER_TOKEN)


def _written(rule: RuleToJudge, recorded: Recorded, facts: PackageFacts) -> Page | None:
    """The page ``rule`` puts to the judge on the episode ``recorded`` holds, stating the
    moments its code handed on there; None where the package's declarations fault writing
    it."""
    try:
        return page_for(rule, recorded, facts)
    except Exception:
        return None


def recorded_rows(package: Package, recordings: Path, conversations: Sequence[ConversationToJudge]
                  ) -> list[tuple[ConversationToJudge, Recorded]]:
    """Each of ``conversations`` beside it as recorded, read by the package's declarations, its
    recording's tracks found under ``recordings``, whether each call succeeded as it says; each
    with the rules the judge is asked on it, the code of those taken by name run here first
    (:func:`~evenwhen.evaluation.taken_rules.opened`)."""
    facts = package_facts(package)
    taken = taken_of(package.requirements)
    rows = []
    for one in conversations:
        recorded = recorded_of(one, facts, recordings)
        rows.append((replace(one, rules=opened(one.rules, recorded, taken)[0]), recorded))
    return rows


def briefs_of_a_pass(package: Package, run_path: Path,
                     rows: Sequence[tuple[ConversationToJudge, Recorded]], *,
                     brief_check: str) -> Judging:
    """The pages judging a played run buys of the brief check, counted
    exactly: one for each judged episode of ``rows`` (:func:`recorded_rows`), less every page
    ``brief_check`` has answered beside the run, each priced as it is written."""
    kept = set(kept_answers(run_path, brief_check, BRIEF_PROTOCOL_VERSION,
                                        BRIEF_CHECK_STAGE))
    asked: dict[str, float] = {}
    episodes = 0
    for conversation, recorded in rows:
        row = conversation.row
        brief = shown_brief(row.get("brief"))
        if brief is None:
            continue
        episodes += 1
        page = brief_page_for(brief, recorded, package.names, row.get("manner"),
                              situation_of(package, str(row["scenario"])))
        if sha256_text(page.whole) not in kept:
            asked.setdefault(page.whole, written_tokens(page))
    pages = list(asked.values())
    return Judging(float(len(pages)), sum(pages) / len(pages) if pages else 0.0,
                   f"{len(pages)} of this run's {counted(episodes, 'judged conversation')} have a "
                   f"brief check prompt {brief_check} hasn't answered yet; each is priced as "
                   f"written, at {CHARACTERS_PER_TOKEN} characters per token",
                   calls_at_most=len(pages) * ASKS_A_PAGE,
                   prefixes={brief_prefix(package.names): float(len(pages))} if pages else {},
                   longest=max(pages, default=0.0))


def briefs_of_a_run(episodes: int, judging: Judging, names: tuple[str, str]) -> Judging:
    """The pages a run asks the brief check: one for each of ``episodes``,
    each priced as the judge's pages of the run are, which hold the
    conversation and more besides, and each beginning as the brief check's
    pages of the package do, ``names`` the words they use for the agent and
    the counterpart."""
    return Judging(float(episodes), judging.page,
                   f"{counted(episodes, 'conversation')} at one prompt per conversation, each "
                   "priced like the run's judge prompts, which hold the conversation and more",
                   calls_at_most=episodes * ASKS_A_PAGE,
                   prefixes={brief_prefix(names): float(episodes)} if episodes else {})


def pages_put(package: Package, rows: Sequence[tuple[ConversationToJudge, Recorded]]
              ) -> tuple[int, list[tuple[Recorded, RequirementData, Page]]]:
    """The judged episodes of a played run, ``rows`` (:func:`recorded_rows`), counted, and each
    page the rules each holds put to the judge on it, written as the judge would be shown it,
    beside the episode and the requirement it asks of."""
    facts = package_facts(package)
    by_name = {one.name: one for one in package.requirements}
    put: list[tuple[Recorded, RequirementData, Page]] = []
    for conversation, recorded in rows:
        put += [(recorded, by_name[rule.name], page) for rule in conversation.rules
                if (page := _written(rule, recorded, facts)) is not None]
    return len(rows), put


def pages_of_a_pass(run_path: Path,
                    put: tuple[int, list[tuple[Recorded, RequirementData, Page]]],
                    *, judge: str, stage: str = JUDGE_STAGE) -> Judging:
    """The pages judging a played run buys of the judge, or of the audio judge in
    ``stage`` ``hearing``, counted exactly: each page ``put``
    holds (:func:`pages_put`), less every page ``judge`` has answered beside
    the run in ``stage``."""
    kept = set(kept_answers(run_path, judge, PROTOCOL_VERSION, stage))
    episodes, put_pages = put
    asked: dict[str, tuple[float, str]] = {}
    conversations: dict[int, list[Page]] = {}
    for recorded, _requirement, page in put_pages:
        if sha256_text(page.whole) not in kept and page.whole not in asked:
            asked[page.whole] = (written_tokens(page), page.prefix_sha256)
            conversations.setdefault(id(recorded), []).append(page)
    pages = [tokens for tokens, _ in asked.values()]
    prefixes: dict[str, float] = {}
    for _tokens, prefix in asked.values():
        prefixes[prefix] = prefixes.get(prefix, 0.0) + 1.0
    return Judging(float(len(pages)), sum(pages) / len(pages) if pages else 0.0,
                   f"{len(pages)} of the {counted(len(put_pages), 'prompt')} the rules send the "
                   f"judge on this run's {counted(episodes, 'judged conversation')}, with each "
                   f"rule's code run with no model, are prompts {judge} hasn't answered yet; each "
                   f"is priced as written, at {CHARACTERS_PER_TOKEN} characters per token",
                   calls_at_most=len(pages) * ASKS_A_PAGE, prefixes=prefixes,
                   longest=max(pages, default=0.0),
                   placed=placed_in_conversations(conversations.values()))


def prefixes(package: Package) -> dict[str, tuple[str, str]]:
    """Every prefix the package's pages can have, by its fingerprint, with
    its text (``evaluation.page.prefixes_of``): the requirements' and the
    brief check's."""
    return prefixes_of(package.names)
