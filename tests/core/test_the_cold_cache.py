"""A page whose prefix no pass has asked finds the provider's cache cold.
The estimate tells such a call by its record: the first recorded call on its
prefix, at its model, came in its own pass. It measures what the cache
served and wrote of the cold calls and of the warm ones apart, and prices a
page on a prefix no recorded call at the model holds at the cold cache, the
builtin survey's until the package's own calls measure it."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from evenwhen.cli.run_dir import recorded_runs_of
from evenwhen.core import contracts, token_prior_survey
from evenwhen.core.call_log import CallRequest, call_record
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import STATUS_ACCEPTED
from evenwhen.core.json_contracts import canonical_json, sha256_text
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.route_dialects import dialect_at
from evenwhen.estimates import judging as estimate_judging
from evenwhen.estimates import pages as estimate_pages
from evenwhen.estimates import token_priors
from evenwhen.estimates.judging import _judge_pricing, judging_estimate
from evenwhen.estimates.pages import Judging
from evenwhen.evaluation.estimate_interface import PricedModel
from evenwhen.evaluation.estimate_request import synthetic_conversations
from evenwhen.evaluation.judge_reply import protocol_layouts
from evenwhen.evaluation.page import Page, brief_prefix, prefixes_of, requirement_prefix
from evenwhen.package.loader import load
from four_files import ORDER_DESK
from order_desk import NAMES
from test_estimate_prior_reaches_every_stage import OPENROUTER, SMALL, package_at, played

pytestmark = pytest.mark.usefixtures("tabled")


def _logged(run_dir: Path, stage: str, calls: list[dict]) -> None:
    """Calls of ``stage`` in a run of the package that holds ``run_dir``,
    each ``{session, prefix, at, prompt, hit, write}``, recorded as the call
    log's own writer records them, at the moment ``at`` names."""
    played(run_dir)
    path = Path(run_dir) / contracts.CALL_LOGS_DIR / f"{stage}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        for n, one in enumerate(calls):
            completion = ProviderCompletion(
                output="{}", input_tokens=one["prompt"], output_tokens=50,
                cache_hit_tokens=one["hit"], cache_miss_tokens=one["prompt"] - one["hit"],
                cache_write_tokens=one.get("write"), model=SMALL,
                routing_session=one.get("session"))
            row = call_record(stage=stage, unit_id=f"{stage}_{one['at']}_{n}", attempt=1,
                              max_attempts=1, status=STATUS_ACCEPTED,
                              request=CallRequest(f"{run_dir.name} {one['at']} {n}\n",
                                                  template_version=PROTOCOL_VERSION,
                                                  prefix_sha256=one.get("prefix")),
                              completion=completion).to_dict()
            row["recorded_at"] = f"2026-01-01T00:00:{one['at']:02d}.000+00:00"
            log.write(json.dumps(row) + "\n")


def _priors(out_dir: Path) -> dict:
    return token_priors.resolve_token_priors(
        recorded_runs_of(out_dir), package=package_at(out_dir.parent), models={contracts.JUDGE_STAGE: SMALL},
        layouts={contracts.JUDGE_STAGE: protocol_layouts()})


def _two_passes(tmp_path: Path) -> Path:
    """A first pass on a prefix no pass had asked, the cache served 10% of
    each prompt and wrote 80%; a second on the same prefix, served 90%."""
    runs = tmp_path / ".evenwhen" / "runs" / "t"
    first = [{"session": "first", "prefix": "P", "at": 1 + n, "prompt": 1000, "hit": 100,
              "write": 800} for n in range(4)]
    second = [{"session": "second", "prefix": "P", "at": 20 + n, "prompt": 1000, "hit": 900,
               "write": 0} for n in range(6)]
    _logged(runs / "one", contracts.JUDGE_STAGE, first)
    _logged(runs / "two", contracts.JUDGE_STAGE, second)
    out = runs / "next"
    out.mkdir(parents=True)
    return out


def test_a_call_is_cold_where_its_prefixs_first_recorded_call_came_in_its_own_pass():
    rows = [{"model": "m", "prefix_sha256": "P", "routing_session": "a",
             "recorded_at": "2026-01-01T00:00:02+00:00"},
            {"model": "m", "prefix_sha256": "P", "routing_session": "a",
             "recorded_at": "2026-01-01T00:00:01+00:00"},
            {"model": "m", "prefix_sha256": "P", "routing_session": "b",
             "recorded_at": "2026-01-01T00:00:03+00:00"},
            {"model": "other", "prefix_sha256": "P", "routing_session": "b",
             "recorded_at": "2026-01-01T00:00:04+00:00"},
            {"model": "m", "routing_session": "a", "recorded_at": "2026-01-01T00:00:00+00:00"},
            {"model": "m", "prefix_sha256": "Q", "recorded_at": "2026-01-01T00:00:05+00:00"}]
    assert token_priors._cold_calls(rows) == {0, 1, 3}


def test_the_cold_and_the_warm_cache_are_measured_apart(tmp_path):
    figures = _priors(_two_passes(tmp_path))["measured"][contracts.JUDGE_STAGE]["own"]["layout"]
    assert figures["cold_hit_share"][:2] == (pytest.approx(0.1), 4)
    assert figures["cold_write_share"][:2] == (pytest.approx(0.8), 4)
    assert figures["hit_share"][:2] == (pytest.approx(0.9), 6)
    assert figures["write_share"][:2] == (pytest.approx(0.0), 6)


def test_the_recorded_prefixes_are_every_recorded_call_at_the_models(tmp_path):
    priors = _priors(_two_passes(tmp_path))
    assert priors["prefixes"] == {SMALL: frozenset({"P"})}


def test_a_page_on_a_new_prefix_is_priced_at_the_cold_cache_the_package_measured(tmp_path):
    priors = _priors(_two_passes(tmp_path))
    warm = _judge_pricing(priors, "none", route_dialect=dialect_at(OPENROUTER))
    cold = _judge_pricing(priors, "none", route_dialect=dialect_at(OPENROUTER), new=1.0)
    half = _judge_pricing(priors, "none", route_dialect=dialect_at(OPENROUTER), new=0.5)
    assert (warm.hit_share, warm.write_share) == (pytest.approx(0.9), pytest.approx(0.0))
    assert (cold.hit_share, cold.write_share) == (pytest.approx(0.1), pytest.approx(0.8))
    assert (half.hit_share, half.write_share) == (pytest.approx(0.5), pytest.approx(0.4))
    assert ("every prompt on a prefix no recorded call at this model used, priced at the cold "
            "cache: 10% of it a cache hit, as measured on this package's 4 calls at this model "
            "on a prefix first sent in their own pass") in cold.basis
    assert "50% of the prompts on a prefix a recorded call at this model used" in half.basis


def test_until_the_package_measures_it_the_cold_cache_is_the_builtin_surveys():
    stage = contracts.JUDGE_STAGE
    hit, write = token_prior_survey.cold_cache_shares()[stage]
    calls, runs = token_prior_survey.cold_cache_support()[stage]
    priced = _judge_pricing(None, "none", route_dialect=dialect_at(OPENROUTER), stage=stage,
                            new=1.0)
    assert (priced.hit_share, priced.write_share) == (hit, write)
    assert f"as the built-in survey of {calls} calls across {runs} runs" in priced.basis


def test_a_stage_the_survey_did_not_measure_prices_a_new_prefix_as_written_to_the_cache():
    priced = _judge_pricing(None, "none", route_dialect=dialect_at(OPENROUTER),
                            stage=contracts.BRIEF_CHECK_STAGE, new=1.0)
    assert (priced.hit_share, priced.write_share) == (0.0, 1.0)


def test_the_share_on_a_new_prefix_is_of_the_pages_no_recorded_call_at_the_model_holds():
    judging = Judging(4, 1000.0, "", prefixes={"held": 3.0, "new": 1.0})
    priors = {"prefixes": {SMALL: frozenset({"held"})}}
    assert estimate_judging.new_prefix_share(judging, SMALL, priors) == 0.25
    assert estimate_judging.new_prefix_share(judging, "another/model", priors) == 1.0
    assert estimate_judging.new_prefix_share(Judging(4, 1000.0, ""), SMALL, priors) == 0.0


def test_the_estimate_prices_a_package_with_no_recorded_call_at_the_cold_cache(tmp_path):
    """A package's first pass: its pages' prefix is in no recorded call, so
    they are priced at the builtin cold cache, not as every prompt token
    written."""
    judging = Judging(10, 1000.0, "", prefixes={"never asked": 10.0})
    small = PricedModel(SMALL, dialect_at(OPENROUTER), "none", contracts.DEFAULT_JUDGE_MAX_TOKENS)
    first = judging_estimate(judging, small, token_priors=None)
    written = judging_estimate(judging._replace(prefixes={}), small, token_priors=None)
    assert first["usd"] < written["usd"]
    assert "every prompt on a prefix no recorded call at this model used" in (
        first["token_prior_basis"])


def test_a_runs_pages_begin_as_the_packages_pages_are_written_now(tmp_path):
    package = load(ORDER_DESK)
    pages = estimate_pages.pages_of_a_run(
        package, scenarios=["asks_to_cancel_a_shipped_order"],
        synthetic=synthetic_conversations(package, spoken=False, max_turns=8), max_turns=8,
        runs_root=recorded_runs_of(tmp_path / ".evenwhen" / "runs" / "next"), judge=(SMALL, "none"))
    assert set(pages.prefixes) == {requirement_prefix(package.names)}
    assert sum(pages.prefixes.values()) == sum(pages.requirements.values())


def _policy(tmp_path: Path, text: str):
    """A reference a requirement is given, its text ``text``."""
    from evenwhen.authoring import reference
    from evenwhen.authoring.words import loading

    folder = tmp_path / f"policy{len(text)}"
    folder.mkdir(exist_ok=True)
    (folder / "policy.md").write_text(text, encoding="utf-8")
    with loading(folder):
        return reference("the policy", "policy.md")


def _unnamed(run_dir: Path, references, calls: int) -> None:
    """``calls`` calls of the judge in a run of the package that holds
    ``run_dir``, each on a page given ``references``, as the record before
    calls named their prefix keeps them."""
    from evenwhen.authoring.conversation import Instructions, Message, Response, whole
    from evenwhen.core.contracts import UNPREFIXED_CALL_RECORD_SCHEMA
    from evenwhen.evaluation.page_conversation import PlayedConversation
    from evenwhen.evaluation.page_requirement import requirement_page

    played(run_dir)
    path = Path(run_dir) / contracts.CALL_LOGS_DIR / f"{contracts.JUDGE_STAGE}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        for n in range(calls):
            conversation = whole([Message(f"Message {n}."), Response("Done.", [],
                                                                     Instructions(""))])
            page = requirement_page("The desk answers.", PlayedConversation(conversation), {}, {},
                                    {}, NAMES, references)
            row = call_record(
                stage=contracts.JUDGE_STAGE, unit_id=f"judge_{n:04d}", attempt=1,
                max_attempts=1, status=STATUS_ACCEPTED,
                request=CallRequest(page.whole, template_version=PROTOCOL_VERSION),
                completion=ProviderCompletion(output="{}", input_tokens=1000,
                                              output_tokens=50, model=SMALL)).to_dict()
            row["schema"] = UNPREFIXED_CALL_RECORD_SCHEMA
            log.write(json.dumps(row) + "\n")


def _package_priors(out_dir: Path) -> dict:
    return token_priors.resolve_token_priors(
        recorded_runs_of(out_dir), package=package_at(out_dir.parent), models={contracts.JUDGE_STAGE: SMALL},
        layouts={contracts.JUDGE_STAGE: protocol_layouts()},
        prefixes=prefixes_of(NAMES))


def test_a_page_asked_before_calls_named_their_prefix_is_held_whatever_another_call_names(
        tmp_path):
    """A call kept in the record before calls named their prefix holds the
    one of the package's prefixes its page begins with; one call on another
    prefix at the model changes nothing of that."""
    references = (_policy(tmp_path, "Ask before you cancel.\n"),)
    runs = tmp_path / ".evenwhen" / "runs" / "t"
    _unnamed(runs / "earlier", references, 3)
    _logged(runs / "elsewhere", contracts.JUDGE_STAGE,
            [{"session": "s", "prefix": "another", "at": 30, "prompt": 1000, "hit": 0}])
    out = runs / "next"
    out.mkdir(parents=True)
    priors = _package_priors(out)
    current = requirement_prefix(NAMES)
    assert priors["prefixes"][SMALL] == {current, "another"}
    judging = Judging(4, 1000.0, "", prefixes={current: 4.0})
    assert estimate_judging.new_prefix_share(judging, SMALL, priors) == 0.0


def test_a_page_asked_before_its_references_changed_holds_the_current_prefix(tmp_path):
    """The references come after the episode, so a page's prefix is the same whatever its
    requirement is given."""
    runs = tmp_path / ".evenwhen" / "runs" / "t"
    _unnamed(runs / "earlier", (_policy(tmp_path, "Ask before you cancel.\n"),), 3)
    out = runs / "next"
    out.mkdir(parents=True)
    priors = _package_priors(out)
    assert priors["prefixes"][SMALL] == {requirement_prefix(NAMES)}
    judging = Judging(4, 1000.0, "", prefixes={requirement_prefix(NAMES): 4.0})
    assert estimate_judging.new_prefix_share(judging, SMALL, priors) == 0.0


def test_every_prefix_a_package_can_have_is_the_requirements_and_the_brief_checks():
    found = prefixes_of(NAMES)
    assert set(found) == {requirement_prefix(NAMES), brief_prefix(NAMES)}
    for fingerprint, (system, opening) in found.items():
        assert sha256_text(canonical_json({"system": system, "user": opening})) == fingerprint


def test_a_packages_second_pass_is_priced_at_the_cold_cache_its_first_pass_measured(tmp_path):
    """A first pass's calls are all cold, so nothing measures the warm cache:
    the next pass's pages, on the prefix the first asked, are priced at the
    cold cache it measured, the least a prefix sent before gets, never
    at every prompt token written."""
    runs = tmp_path / ".evenwhen" / "runs" / "t"
    first = [{"session": "first", "prefix": "P", "at": 1 + n, "prompt": 1000, "hit": 950,
              "write": 40} for n in range(30)]
    _logged(runs / "one", contracts.JUDGE_STAGE, first)
    out = runs / "next"
    out.mkdir(parents=True)
    priors = _priors(out)
    judging = Judging(30, 1000.0, "", prefixes={"P": 30.0})
    assert estimate_judging.new_prefix_share(judging, SMALL, priors) == 0.0
    second = _judge_pricing(priors, "none", route_dialect=dialect_at(OPENROUTER))
    assert (second.hit_share, second.write_share) == (pytest.approx(0.95), pytest.approx(0.04))
    assert "the least a prefix sent before gets" in second.basis


def _page(prefix: str, shared: int) -> Page:
    """A page of 100 characters of system message and 1,000 of user message on ``prefix``,
    sharing its first 200 characters with every page on that prefix and its first ``shared``
    with the other pages of its conversation."""
    return Page(f"{prefix:<100}", "u" * 1000, {}, {}, shared=shared, prefix=200)


def test_a_page_on_a_new_prefix_is_served_by_its_place_in_a_conversation_of_three_or_more():
    """The first page of a conversation finds the cache cold unless a page on its prefix was
    asked before it; each later one is served what it shares with the conversation's other
    pages; and a conversation of fewer than three pages is left to the cold cache."""
    first, short, later = ([_page("P", 800) for _ in range(n)] for n in (3, 2, 3))
    placed = estimate_pages.placed_in_conversations([first, short, later])
    page = estimate_pages.written_tokens(first[0])
    pages, tokens, served = placed[first[0].prefix_sha256]
    assert (pages, tokens) == (6, pytest.approx(6 * page))
    assert served == pytest.approx((4 * 900 + 300) / estimate_pages.CHARACTERS_PER_TOKEN)
    assert estimate_pages.placed_in_conversations([short]) == {}


def test_a_conversations_first_page_is_served_its_tools_block_where_another_conversation_sent_it():
    """Of a conversation's first page, a provider's cache serves everything through the tools
    block where a page of an earlier conversation began as it does through there; the prefix
    where only the prefix matches."""
    alike = [replace(_page("P", 800), tools_end=500) for _ in range(3)]
    other = [replace(_page("P", 800), user="u" * 200 + "v" * 800, tools_end=500) for _ in range(3)]
    placed = estimate_pages.placed_in_conversations([alike, list(alike), other])
    _pages, _tokens, served = placed[alike[0].prefix_sha256]
    assert served == pytest.approx((6 * 900 + 600 + 300) / estimate_pages.CHARACTERS_PER_TOKEN)
    once = estimate_pages.placed_in_conversations([alike])
    assert once[alike[0].prefix_sha256][2] == pytest.approx(
        2 * 900 / estimate_pages.CHARACTERS_PER_TOKEN)


def test_a_placed_page_on_a_new_prefix_is_priced_at_its_share_scaled_and_the_rest_written(
        tmp_path):
    prior = estimate_judging.PLACED_SCALE_PRIOR
    assumed = _judge_pricing(None, "none", route_dialect=dialect_at(OPENROUTER), new=1.0, placed=(1.0, 0.8))
    assert assumed.hit_share == pytest.approx(0.8 * prior)
    assert assumed.write_share == pytest.approx(1 - 0.8 * prior)
    assert "priced by each prompt's place in it" in assumed.basis
    hit, write = token_prior_survey.cold_cache_shares()[contracts.JUDGE_STAGE]
    half = _judge_pricing(None, "none", route_dialect=dialect_at(OPENROUTER), new=1.0, placed=(0.5, 0.8))
    assert half.hit_share == pytest.approx(0.5 * 0.8 * prior + 0.5 * hit)
    assert "the rest priced at the cold cache" in half.basis
    measured = _judge_pricing(_priors(_two_passes(tmp_path)), "none", route_dialect=dialect_at(OPENROUTER),
                              new=1.0, placed=(1.0, 0.8))
    scale = token_priors.blended(0.1 / 0.8, 4, prior)
    assert measured.hit_share == pytest.approx(0.8 * scale)
    assert "this package's 4 calls at this model on a prefix first sent in their own pass" in (
        measured.basis)


def test_only_the_placed_pages_on_a_new_prefix_are_priced_by_their_place():
    judging = Judging(10, 1000.0, "", prefixes={"held": 6.0, "new": 4.0},
                      placed={"held": (6.0, 6000.0, 5400.0), "new": (2.0, 2000.0, 1600.0)})
    priors = {"prefixes": {SMALL: frozenset({"held"})}}
    assert estimate_judging.new_and_placed(judging, SMALL, priors) == (0.2, pytest.approx(0.8))
    assert estimate_judging.new_and_placed(judging._replace(placed={}), SMALL, priors) is None
