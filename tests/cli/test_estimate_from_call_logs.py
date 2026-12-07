"""What the estimate reads off the call logs of a package's recorded runs:
the pages a judged episode asked the judge, keyed by the prompt version and by
the models and efforts that asked them, never by a report; and how a page is
priced."""
from __future__ import annotations

import itertools
import json
import shutil
from pathlib import Path

import pytest

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.authoring.words import Requirement
from evenwhen.cli.run_dir import recorded_runs_of
from evenwhen.core.call_log import CallLog, CallRequest, call_record
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import HEARING_STAGE, JUDGE_STAGE, LINEAGE_FILE
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.estimates import pages as estimate_pages
from evenwhen.estimates import recorded_runs, token_priors
from evenwhen.evaluation import judge_reply
from evenwhen.evaluation.estimate_request import synthetic_conversations
from evenwhen.evaluation.judge_reply import layout_versions
from evenwhen.evaluation.page_asked_again import asked_again
from evenwhen.evaluation.page_conversation import PlayedConversation
from evenwhen.evaluation.page_requirement import requirement_page
from evenwhen.evaluation.page_tools import declarations
from evenwhen.package.loader import load
from evenwhen.package.recorded import Recorded
from evenwhen.runs import artifacts as run_artifacts
from four_files import ORDER_DESK

SCENARIO = "asks_to_cancel_a_shipped_order"
JUDGE = ("acme/judge", "low")
MAX_TURNS = 8

#: Every page a test logs is a page of its own unless it names one.
_PAGES = itertools.count()

#: The versions of the protocol's layout, as an estimate's basis names them.
LAYOUT = " or ".join(layout_versions())


@pytest.fixture(scope="module")
def package():
    return load(ORDER_DESK)


def _runs(tmp_path: Path) -> Path:
    return tmp_path / ".evenwhen" / "runs" / "order_desk"


def _of_the_desk(run: Path) -> None:
    """``run`` a run of the order desk, as its lineage records it."""
    run.mkdir(parents=True, exist_ok=True)
    (run / LINEAGE_FILE).write_text(
        json.dumps({"package": {"path": str(ORDER_DESK.resolve())}}), encoding="utf-8")


def _desk_runs(out: Path) -> list[Path]:
    """The order desk's recorded runs, as an estimate of a run into ``out``
    finds them."""
    return recorded_runs.package_runs(recorded_runs_of(out), load(ORDER_DESK).identity())


def _played(run: Path, ended: int, *, cut_off: int = 0, unanswered: int = 0) -> None:
    """``ended`` episodes that ran their course, ``cut_off`` that the turn
    limit truncated, and ``unanswered`` where the agent never replied, each
    played in a session of its own, in a run of the order desk."""
    rows = [{"episode": f"e{n}", "session_id": f"{run.name}-{n}", "scenario": SCENARIO,
             "status": "completed", "stop_reason": "done" if n < ended else "turn_limit",
             "turns": [{"sender": COUNTERPART_SENDER, "status": "accepted"},
                       {"sender": AGENT_SENDER,
                        "status": "failed" if n >= ended + cut_off else "accepted"}]}
            for n in range(ended + cut_off + unanswered)]
    _of_the_desk(run)
    (run / run_artifacts.EPISODES).write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


BREACH = json.dumps({"review": {"verdict": "breach", "quote": "no", "in": "message 1",
                                  "why": "It broke it."}})


def _asked(run: Path, stage: str, pages: int, *, model: tuple[str, str] = JUDGE,
           version: str = PROTOCOL_VERSION) -> None:
    """``pages`` calls of ``model`` in ``stage``, each on a page of its own,
    logged by the call log's own writer."""
    _of_the_desk(run)
    log = CallLog(run_artifacts.call_log(run, stage), truncate=False)
    for n in itertools.islice(_PAGES, pages):
        log.record(call_record(
            stage=stage, unit_id=f"{stage}_{n:04d}", attempt=1, max_attempts=1,
            status="accepted",
            request=CallRequest(f"prompt {n}\n", template_version=version,
                                reasoning_effort=model[1]),
            completion=ProviderCompletion(output=BREACH, model=model[0])))


def _counted(package, tmp_path: Path, judge: tuple[str, str] = JUDGE,
             episodes: int = 2) -> estimate_pages.Judging:
    return estimate_pages.pages_of_a_run(
        package, scenarios=[SCENARIO] * episodes,
        synthetic=synthetic_conversations(package, spoken=False, max_turns=MAX_TURNS),
        max_turns=MAX_TURNS, runs_root=recorded_runs_of(_runs(tmp_path) / "next"), judge=judge)


def _ceiling(package, tmp_path: Path) -> float:
    """The most any synthetic episode asks, as the estimate counts it with
    nothing recorded."""
    return _counted(package, tmp_path / "nothing recorded", episodes=1).calls


def test_the_pages_an_episode_asked_are_weighed_against_the_dry_runs_ceiling(
        tmp_path, package):
    """Each episode counts, one the turn limit truncated among them: it is
    judged on what came before the stop. Measured over 5 pages, the ceiling
    weighs as 10 calls."""
    _played(_runs(tmp_path) / "first", 3, cut_off=1)
    _asked(_runs(tmp_path) / "first", JUDGE_STAGE, 3)
    _played(_runs(tmp_path) / "second", 2)
    _asked(_runs(tmp_path) / "second", JUDGE_STAGE, 2)
    most = _ceiling(package, tmp_path)
    counted = _counted(package, tmp_path)
    an_episode = token_priors.blended(5 / 6, 5, most)
    assert 1 < an_episode < most
    assert counted.calls == pytest.approx(2 * an_episode)
    assert counted.upper_bound == 2 * most
    assert counted.basis.startswith(
        f"2 conversations at {an_episode:.0f} prompts per conversation: 1 per conversation, "
        f"measured over 6 judged conversations of this package's calls to acme/judge reasoning at "
        f"low under {LAYOUT}, 5 prompts in all, weighted against the dry run's upper bound as "
        f"{token_priors.PRIOR_WEIGHT_CALLS} calls")


def test_nothing_recorded_is_priced_at_the_ceiling(tmp_path, package):
    counted = _counted(package, tmp_path)
    assert counted.calls == counted.upper_bound
    assert counted.basis.startswith(
        "2 conversations at the dry run's upper bound: this package has no judged conversation "
        f"recorded in calls to acme/judge reasoning at low under {LAYOUT}")


def test_an_episode_is_never_priced_below_what_it_asked(tmp_path, package):
    most = _ceiling(package, tmp_path)
    asked = int(most) * 3
    _played(_runs(tmp_path) / "long", 1)
    _asked(_runs(tmp_path) / "long", JUDGE_STAGE, asked)
    assert _counted(package, tmp_path).calls == 2 * asked


def test_no_report_is_read_and_a_protocol_change_discards_the_measurement(
        tmp_path, package):
    """A report of any schema beside the run leaves the measurement as the
    calls made it; calls asked under another version of the protocol
    measure nothing of this one."""
    run = _runs(tmp_path) / "judged"
    _played(run, 2)
    _asked(run, JUDGE_STAGE, 2)
    (run / run_artifacts.REPORT).write_text(json.dumps({"schema": "evenwhen.report.v1"}))
    assert _counted(package, tmp_path).calls == pytest.approx(
        2 * token_priors.blended(1, 2, _ceiling(package, tmp_path)))
    other = _runs(tmp_path / "other") / "judged"
    _played(other, 2)
    _asked(other, JUDGE_STAGE, 2, version="evenwhen.prompt.judge.v1")
    counted = _counted(package, tmp_path / "other")
    assert counted.calls == counted.upper_bound


def test_a_judge_is_its_model_and_its_effort(tmp_path, package):
    _played(_runs(tmp_path) / "judged", 2)
    _asked(_runs(tmp_path) / "judged", JUDGE_STAGE, 2, model=("acme/judge", "medium"))
    _asked(_runs(tmp_path) / "judged", JUDGE_STAGE, 2, model=("acme/other", "low"))
    counted = _counted(package, tmp_path)
    assert counted.calls == counted.upper_bound
    assert _counted(package, tmp_path, judge=("acme/judge", "medium")).calls < counted.calls


def test_a_run_with_an_episode_the_agent_never_replied_on_measures_nothing(tmp_path, package):
    """An episode the agent never replied on is judged on a few rules and never charged, and the
    call log can't tell its pages from the rest of its run's, so the run is left out."""
    _played(_runs(tmp_path) / "answered", 2)
    _asked(_runs(tmp_path) / "answered", JUDGE_STAGE, 40)
    _played(_runs(tmp_path) / "unanswered", 0, unanswered=2)
    _asked(_runs(tmp_path) / "unanswered", JUDGE_STAGE, 4)
    _played(_runs(tmp_path) / "partly", 1, unanswered=1)
    _asked(_runs(tmp_path) / "partly", JUDGE_STAGE, 22)
    assert estimate_pages._pages_asked(_desk_runs(_runs(tmp_path) / "next"), JUDGE) == [(2, 40)]


def test_runs_holding_the_same_episodes_are_one_measurement(tmp_path, package):
    """A copy of a run, judged again where its answers leave pages
    unanswered, adds its new pages to the same episodes, and the calls it
    was copied with are counted once."""
    _played(_runs(tmp_path) / "first", 2)
    _asked(_runs(tmp_path) / "first", JUDGE_STAGE, 20)
    shutil.copytree(_runs(tmp_path) / "first", _runs(tmp_path) / "copy")
    _asked(_runs(tmp_path) / "copy", JUDGE_STAGE, 6)
    assert estimate_pages._pages_asked(_desk_runs(_runs(tmp_path) / "next"), JUDGE) == [(2, 26)]


def test_a_version_of_the_layout_before_this_one_measures_and_episodes_judged_under_two_count_once(
        tmp_path, monkeypatch):
    """What calls under an earlier version of this protocol's layout measured
    prices this version. Episodes judged again under this version are counted
    under the version that asked the most pages of them alone: each version
    asks an outcome on a page of its own, and pooled, an outcome would be
    counted twice; a pass judging part of them asks fewer."""
    earlier = "evenwhen.prompt.judge.earlier"
    monkeypatch.setitem(judge_reply.LAYOUTS, earlier, judge_reply.PROTOCOL_LAYOUT)
    out = _runs(tmp_path) / "next"
    _played(_runs(tmp_path) / "earlier", 2)
    _asked(_runs(tmp_path) / "earlier", JUDGE_STAGE, 40, version=earlier)
    assert estimate_pages._pages_asked(_desk_runs(out), JUDGE) == [(2, 40)]
    _asked(_runs(tmp_path) / "earlier", JUDGE_STAGE, 4)
    assert estimate_pages._pages_asked(_desk_runs(out), JUDGE) == [(2, 40)]
    _asked(_runs(tmp_path) / "earlier", JUDGE_STAGE, 40)
    assert estimate_pages._pages_asked(_desk_runs(out), JUDGE) == [(2, 44)]


def test_a_page_is_priced_on_the_dry_runs_episodes(tmp_path, package):
    """Each page is priced on the episode it gives: the requirement and the
    tools as written, the whole conversation, and the records at the start
    and at the end, as the page-token priors make it, with no instructions
    for a requirement not given them; a longer episode is a longer page."""
    pages = _counted(package, tmp_path)
    given = (estimate_pages._PAGE_TOKENS + 2 * estimate_pages._RECORDS_TOKENS
             + len(declarations(package.tools, ())) / estimate_pages.CHARACTERS_PER_TOKEN)
    assert pages.page > given
    longer = estimate_pages.pages_of_a_run(
        package, scenarios=[SCENARIO] * 2,
        synthetic=synthetic_conversations(package, spoken=False, max_turns=2 * MAX_TURNS),
        max_turns=2 * MAX_TURNS, runs_root=recorded_runs_of(_runs(tmp_path) / "next"), judge=JUDGE)
    assert longer.page > pages.page


def test_a_runs_page_holds_as_much_of_its_conversation_as_the_likely_replies_take(tmp_path,
                                                                                   package):
    """A synthetic episode runs to the turn limit, calling every tool; a played one seldom does.
    Given the simulated user's likely replies, a page holds the conversation's first turns, two
    for each reply, and the tools called in them, whatever the turn limit; the pages counted are
    the same."""
    def counted(replies: float | None, max_turns: int) -> estimate_pages.Judging:
        return estimate_pages.pages_of_a_run(
            package, scenarios=[SCENARIO] * 2,
            synthetic=synthetic_conversations(package, spoken=False, max_turns=max_turns),
            max_turns=max_turns, runs_root=None, judge=JUDGE, replies=replies)

    whole, likely = counted(None, MAX_TURNS), counted(1.0, MAX_TURNS)
    assert likely.page < whole.page and likely.calls == whole.calls
    assert counted(1.0, 2 * MAX_TURNS).page == pytest.approx(likely.page)
    assert "as long as 1.0 simulated user replies" in likely.basis


def test_a_page_prices_the_tools_as_it_shows_them_for_the_episodes_calls(package):
    """The tools are priced as the page writes them for the conversation's
    calls: what a tool's values mean is priced only where the episode called
    it, word for word."""
    described = {**package.tools, "look_up_order": {
        **package.tools["look_up_order"],
        "result": {"type": "object", "required": ["status"], "properties": {
            "status": {"type": "string", "description": "Where the order is."}}}}}
    looked_up = {"name": "look_up_order", "arguments": {"order_id": "A1"},
                 "result": {"status": "shipped"}, "error": None}
    requirement = Requirement("it", "It holds.", lambda: None)
    for calls in ([], [looked_up]):
        turns = [{"sender": COUNTERPART_SENDER, "text": "Where is A1?", "calls": []},
                 {"sender": AGENT_SENDER, "text": "A1 has shipped.", "calls": calls,
                  "instructions": ""}]
        conversation = Recorded(turns, [{}] * 3, described, package.records).conversation()
        meant = (estimate_pages.page_tokens(requirement, conversation, described)
                 - estimate_pages.page_tokens(requirement, conversation, package.tools))
        assert meant == pytest.approx(
            len("   It returns:\n      status:  Where the order is.\n") * bool(calls)
            / estimate_pages.CHARACTERS_PER_TOKEN)


def _page(statement: str = "X."):
    """The page for ``statement`` on an episode of one message, ``Y.``."""
    return requirement_page(statement,
                            PlayedConversation(Recorded(
        [{"sender": COUNTERPART_SENDER, "text": "Y.", "calls": []}], [{}] * 2, {},
        {}).conversation()), {}, {}, {}, ("the desk", "the customer"))


def test_the_fixed_words_prior_is_what_a_page_is_written_with():
    """The prior for a page's fixed words is this protocol's: its system
    message, the evidence's five labels, the requirement's tags and its
    reply schema. At the estimate's characters a token, the words the page
    writes come within a tenth of it."""
    shown = len("X.Y.") + len("The customer wrote to the desk:\n   \n\nThe conversation ended "
                              "here.\n(nothing)\n(nothing)\nThe operator told the desk nothing.")
    written = estimate_pages.written_tokens(_page()) - shown / estimate_pages.CHARACTERS_PER_TOKEN
    assert estimate_pages._PAGE_TOKENS == pytest.approx(written, rel=0.1)


def test_the_share_of_pages_asked_again_is_measured_from_the_call_logs(tmp_path):
    """A reply whose quote is not found asks its page again: a call more,
    priced at the share of a model's pages asked again in a stage, the
    distinct pages this package's runs asked it again over those they asked
    it first, under this protocol and at the same model and effort, weighed
    against the prior; the prior where none is recorded."""
    out = _runs(tmp_path) / "next"
    prior = estimate_pages.ASKED_AGAIN_PRIOR
    share, basis = estimate_pages.asked_again_share(_desk_runs(out), JUDGE, JUDGE_STAGE)
    assert share == prior and "an assumption" in basis
    run = _runs(tmp_path) / "judged"
    _asked(run, JUDGE_STAGE, 9)
    page = _page()
    log = CallLog(run_artifacts.call_log(run, JUDGE_STAGE), truncate=False)
    for n, one in enumerate((page, asked_again(page, ()))):
        log.record(call_record(
            stage=JUDGE_STAGE, unit_id=f"judge_again_{n}", attempt=1, max_attempts=1,
            status="accepted",
            request=CallRequest(one.whole, template_version=PROTOCOL_VERSION,
                                reasoning_effort=JUDGE[1]),
            completion=ProviderCompletion(output='{"answer":"no"}', model=JUDGE[0])))
    share, basis = estimate_pages.asked_again_share(_desk_runs(out), JUDGE, JUDGE_STAGE)
    assert share == token_priors.blended(1 / 10, 10, prior)
    assert "was asked 1 again of the 10 distinct prompts" in basis
    assert estimate_pages.asked_again_share(_desk_runs(out), ("acme/judge", "high"), JUDGE_STAGE)[0] == prior
    assert estimate_pages.asked_again_share(_desk_runs(out), JUDGE, HEARING_STAGE)[0] == prior


def test_the_share_asked_again_is_measured_under_an_earlier_prompt_version_too(tmp_path):
    """A new prompt layout has no calls of its own yet; the share asked again is a
    property of the model reading the package's prompts, so the calls under an earlier
    version measure it in place of the prior."""
    out = _runs(tmp_path) / "next"
    run = _runs(tmp_path) / "judged"
    earlier = "evenwhen.prompt.judge.v1"
    assert earlier not in layout_versions()
    _asked(run, JUDGE_STAGE, 9, version=earlier)
    page = asked_again(_page(), ())
    CallLog(run_artifacts.call_log(run, JUDGE_STAGE), truncate=False).record(call_record(
        stage=JUDGE_STAGE, unit_id="judge_again", attempt=1, max_attempts=1,
        status="accepted",
        request=CallRequest(page.whole, template_version=earlier, reasoning_effort=JUDGE[1]),
        completion=ProviderCompletion(output='{"answer":"no"}', model=JUDGE[0])))
    share, basis = estimate_pages.asked_again_share(_desk_runs(out), JUDGE, JUDGE_STAGE)
    assert share == token_priors.blended(1 / 9, 9, estimate_pages.ASKED_AGAIN_PRIOR)
    assert "was asked 1 again of the 9 distinct prompts" in basis
    assert "under any prompt version" in basis


def test_a_runs_prompts_take_the_length_the_packages_recorded_prompts_had(package, tmp_path):
    """A synthetic conversation runs to the turn limit and a played one seldom does, so once the
    package's calls to the judge are recorded, a run's prompts are as long as theirs were as
    written, weighed against the synthetic length as ten calls."""
    out = _runs(tmp_path) / "next"
    assumed = _counted(package, tmp_path)
    assert estimate_pages.with_the_measured_length(assumed, None) == assumed
    run = _runs(tmp_path) / "judged"
    _of_the_desk(run)
    page = _page()
    log = CallLog(run_artifacts.call_log(run, JUDGE_STAGE), truncate=False)
    for n in range(10):
        log.record(call_record(
            stage=JUDGE_STAGE, unit_id=f"judge_{n:04d}", attempt=1, max_attempts=1,
            status="accepted",
            request=CallRequest(page.whole, template_version=PROTOCOL_VERSION,
                                reasoning_effort=JUDGE[1]),
            completion=ProviderCompletion(output=BREACH, model=JUDGE[0], input_tokens=500,
                                          output_tokens=40)))
    priors = token_priors.resolve_token_priors(
        recorded_runs_of(out), package=package.identity(), models={JUDGE_STAGE: JUDGE[0]},
        layouts={JUDGE_STAGE: judge_reply.protocol_layouts()})
    measured = estimate_pages.with_the_measured_length(assumed, priors)
    assert measured.page == pytest.approx(
        token_priors.blended(estimate_pages.written_tokens(page), 10, assumed.page))
    assert measured.calls == assumed.calls
    assert "the mean of the 10 prompts this package's calls to the judge sent" in measured.basis
    assert "from the assumed prompt token counts as 10 calls" in measured.basis
