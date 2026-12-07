"""What the grant gate reserves, ``usd_reserved``: each stage's projection,
the likely cost, raised by the spread of billed over projected that recorded
passes measured, and never below what the stage may ask at its most, the
trial's at its most among it. Each pass records its estimate, each stage's
projection beside the routing session its calls are sent under, and what
the stage billed is what its call log records under that session."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from evenwhen.cli.run_dir import recorded_runs_of
from evenwhen.core import contracts, token_prior_survey
from evenwhen.core.call_log import CallLog, CallRequest, call_record
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import DEFAULT_JUDGE_MAX_TOKENS, STATUS_ACCEPTED
from evenwhen.core.data import preserve_call_logs
from evenwhen.core.pricing import DEFAULT_RATES
from evenwhen.core.reasoning_effort import REASONING_ALLOWANCE_TOKENS
from evenwhen.core.route_dialects import dialect_at
from evenwhen.core.stats import nearest_rank
from evenwhen.episodes.settings import PlayingLimits
from evenwhen.estimates import run_total as estimate_run_total
from evenwhen.estimates import spread, token_priors
from evenwhen.estimates.judging import judging_estimate
from evenwhen.estimates.pages import Judging, with_the_trial
from evenwhen.estimates.playing import estimate_episodes_usd
from evenwhen.evaluation import trial
from evenwhen.evaluation.asking import ASKS
from evenwhen.evaluation.estimate_interface import PricedJudges, PricedModel
from evenwhen.evaluation.estimate_request import synthetic_conversations
from test_estimate_prior_reaches_every_stage import OPENROUTER, SMALL, package_at, played

pytestmark = pytest.mark.usefixtures("tabled")

JUDGE = contracts.JUDGE_STAGE


def _pass(run_dir: Path, session: str, projected: float, billed: float,
          stage: str = JUDGE, package: Path | None = None) -> None:
    """A pass over the run in ``run_dir``, of the package that holds it
    unless ``package`` names another: its estimate's line, ``stage``
    projected at ``projected``, and two calls sent under ``session`` the
    provider charged ``billed`` between them."""
    played(run_dir, package)
    log = CallLog(Path(run_dir) / contracts.CALL_LOGS_DIR / f"{stage}.jsonl", truncate=False)
    for n in range(2):
        log.record(call_record(
            stage=stage, unit_id=f"{stage}_{session}_{n}", attempt=1, max_attempts=1,
            status=STATUS_ACCEPTED, request=CallRequest(f"{session} {n}\n"),
            completion=ProviderCompletion(output="{}", input_tokens=100, output_tokens=10,
                                          model=SMALL, routing_session=session,
                                          charge_usd=billed / 2)))
    line = {"schema": contracts.PASS_ESTIMATE_SCHEMA, "recorded_at": "2026-01-01T00:00:00+00:00",
            "stages": {stage: {"usd_projected": projected, "routing_session": session}}}
    with (Path(run_dir) / contracts.PASS_ESTIMATES_FILE).open("a", encoding="utf-8") as held:
        held.write(json.dumps(line) + "\n")


def _runs(tmp_path: Path) -> Path:
    return tmp_path / ".evenwhen" / "runs"


def _priors(tmp_path: Path, package: str = "t") -> dict:
    out = _runs(tmp_path) / package / "next"
    out.mkdir(parents=True, exist_ok=True)
    return token_priors.resolve_token_priors(recorded_runs_of(out), package=package_at(out.parent),
                                       models={JUDGE: SMALL})


def test_the_nearest_rank_is_the_least_value_that_share_of_them_stand_at_or_below():
    values = [float(n) for n in range(1, 21)]
    assert nearest_rank(values, 90) == 18.0
    assert nearest_rank(values, 100) == 20.0
    assert nearest_rank([3.0], 90) == 3.0
    with pytest.raises(ValueError):
        nearest_rank([], 90)


def test_the_builtin_multipliers_are_the_surveyed_passes_90th_percentile():
    for stage, multiplier in token_prior_survey.spread_multipliers().items():
        ratios = sorted(billed / projected for _run, one, _session, projected, billed
                        in token_prior_survey.SURVEY_SPREAD_ROWS if one == stage)
        assert multiplier == round(nearest_rank(ratios, 90), 2)
        assert token_prior_survey.spread_support()[stage][0] == len(ratios)


def test_twenty_recorded_passes_of_the_package_set_its_stages_spread(tmp_path):
    for n in range(20):
        _pass(_runs(tmp_path) / "t" / f"run{n}", f"s{n}", projected=1.0, billed=0.5 + n / 10)
    priors = _priors(tmp_path)
    multiplier, basis = spread.spread_multiplier(priors, JUDGE)
    assert multiplier == pytest.approx(nearest_rank(sorted(0.5 + n / 10 for n in range(20)), 90))
    assert "over this package's 20 recorded passes of the judge" in basis


def test_fewer_fall_back_to_every_packages_passes_and_then_to_the_builtin(tmp_path):
    for n in range(19):
        _pass(_runs(tmp_path) / "t" / f"run{n}", f"own{n}", projected=1.0, billed=3.0)
    multiplier, basis = spread.spread_multiplier(_priors(tmp_path), JUDGE)
    assert multiplier == token_prior_survey.spread_multipliers()[JUDGE]
    passes, _runs_surveyed = token_prior_survey.spread_support()[JUDGE]
    assert f"the builtin survey's {passes} passes of the judge" in basis
    _pass(_runs(tmp_path) / "other" / "run", "theirs", projected=1.0, billed=1.0)
    multiplier, basis = spread.spread_multiplier(_priors(tmp_path), JUDGE)
    assert multiplier == 3.0
    assert "over every package's 20 recorded passes of the judge" in basis


def test_a_judging_stage_no_measurement_covers_takes_the_largest_judging_stages_multiplier():
    builtin = token_prior_survey.spread_multipliers()
    multiplier, basis = spread.spread_multiplier(None, contracts.BRIEF_CHECK_STAGE)
    assert multiplier == max(value for stage, value in builtin.items()
                             if stage != contracts.COUNTERPART_STAGE)
    assert "nothing has measured the brief check" in basis
    assert "largest builtin multiplier of a judging stage" in basis


def test_the_reserve_is_never_below_the_projection(tmp_path):
    for n in range(20):
        _pass(_runs(tmp_path) / "t" / f"run{n}", f"s{n}", projected=1.0, billed=0.25)
    assert spread.spread_multiplier(_priors(tmp_path), JUDGE)[0] == 1.0


def test_a_pass_is_counted_once_wherever_a_copy_of_its_run_holds_it(tmp_path):
    _pass(_runs(tmp_path) / "t" / "run", "s", projected=1.0, billed=2.0)
    _pass(_runs(tmp_path) / "t" / "copy", "s", projected=1.0, billed=2.0)
    assert _priors(tmp_path)["spread"]["own"] == {JUDGE: [pytest.approx(2.0)]}


def test_a_pass_whose_calls_billed_nothing_measures_nothing(tmp_path):
    run = _runs(tmp_path) / "t" / "run"
    played(run)
    (run / contracts.PASS_ESTIMATES_FILE).write_text(json.dumps(
        {"schema": contracts.PASS_ESTIMATE_SCHEMA, "recorded_at": "2026-01-01T00:00:00+00:00",
         "stages": {JUDGE: {"usd_projected": 1.0, "routing_session": "never sent"}}}) + "\n")
    assert _priors(tmp_path)["spread"] == {"own": {}, "every": {}}


def test_a_forced_run_takes_the_passes_estimates_aside_with_their_call_logs(tmp_path):
    run = _runs(tmp_path) / "t" / "run"
    _pass(run, "s", projected=1.0, billed=2.0)
    preserve_call_logs(run)
    assert not (run / contracts.PASS_ESTIMATES_FILE).exists()
    assert (run.parent / "run.replaced1" / contracts.PASS_ESTIMATES_FILE).is_file()
    assert _priors(tmp_path)["spread"]["own"] == {JUDGE: [pytest.approx(2.0)]}


def test_the_trial_is_projected_at_each_page_once_and_reserved_and_capped_at_its_most():
    """A pass that asks only the trial: its likely ledger is each page asked
    once; the reserve and the figure at the token cap hold every ask it may
    take."""
    priced = with_the_trial(Judging(0.0, 0.0, "nothing else"), True)
    most = len(trial.pages()) * 2 * ASKS
    assert (priced.calls, priced.calls_at_most) == (len(trial.pages()), most)
    estimate = judging_estimate(priced, PricedModel(SMALL, dialect_at(OPENROUTER), "none",
                                                    DEFAULT_JUDGE_MAX_TOKENS), token_priors=None)
    a_call = estimate["usd"] / estimate["calls"]
    assert estimate["calls"] == 2
    # A page asked again is a little longer than the page it repeats, by its note.
    assert estimate["usd_reserved"] == pytest.approx(most * a_call, abs=5e-6)
    assert estimate["output_tokens_upper_bound"] == most * (
        DEFAULT_JUDGE_MAX_TOKENS + REASONING_ALLOWANCE_TOKENS["none"])
    assert "never below 8 calls, its likely calls plus the smoke test's maximum" in (
        estimate["spread_basis"])


def test_a_stages_reserve_is_its_projection_times_its_spread():
    judging = Judging(200.0, 2000.0, "pages")
    estimate = judging_estimate(judging, PricedModel(SMALL, dialect_at(OPENROUTER), "none",
                                                     DEFAULT_JUDGE_MAX_TOKENS), token_priors=None)
    multiplier = token_prior_survey.spread_multipliers()[JUDGE]
    assert estimate["usd_reserved"] == pytest.approx(estimate["usd"] * multiplier, abs=1e-6)
    assert estimate["usd"] < estimate["usd_reserved"] < estimate["usd_at_the_token_cap"]


def test_the_cost_sums_every_stages_reserve_beside_the_projection_and_the_cap():
    stages = [{"usd": 1.0, "usd_reserved": 1.9, "usd_at_the_token_cap": 5.0},
              {"usd": 0.5, "usd_reserved": 0.76, "usd_at_the_token_cap": 2.0}, None]
    assert estimate_run_total.cost_usd(0.25, 1.0, 0.475, *stages) == {
        "usd_projected": 1.75, "usd_reserved": 3.135, "usd_at_the_token_cap": 8.0}


def test_the_counterparts_reserve_is_its_projection_at_its_surveyed_multiplier():
    """The simulated user's calls go under a session for each attempt, so none of its passes
    is recorded: its reserve is the survey's 90th percentile over chat runs that only played,
    whatever the runs root holds."""
    playing = estimate_episodes_usd(4, counterpart=PricedModel(SMALL, dialect_at(OPENROUTER), "none", 700))
    counterpart = playing[contracts.COUNTERPART_STAGE]
    surveyed = token_prior_survey.spread_multipliers()[contracts.COUNTERPART_STAGE]
    # Beside its sibling, the playing's figure at the token cap.
    assert "usd_reserved" not in counterpart and "usd_at_the_token_cap" in playing
    assert playing["usd_reserved"] == pytest.approx(counterpart["usd"] * surveyed, abs=1e-6)
    passes, _runs_surveyed = token_prior_survey.spread_support()[contracts.COUNTERPART_STAGE]
    assert (f"the builtin survey's {passes} passes of the simulated user's model"
            in playing["spread_basis"])
    assert "used until" not in playing["spread_basis"]


def test_a_spreads_basis_names_each_stage_as_the_rest_of_the_estimate_does():
    assert "passes of the judge across" in spread.spread_multiplier(
        None, contracts.JUDGE_STAGE)[1]
    assert "nothing has measured the brief check" in spread.spread_multiplier(
        None, contracts.BRIEF_CHECK_STAGE)[1]


def test_a_run_whose_pages_go_to_the_brief_check_alone_prices_every_models_trial(tmp_path):
    """Code decides every requirement, so the judge is asked no page; the
    brief check's first page still sets the trial before the pass, of every
    model it is set with, and each is priced and reserved for it."""
    from evenwhen.package.loader import load
    from four_files import covering, variant

    package = load(variant(tmp_path, files={"scenarios.py": covering("never_cancels"),
                                            "requirements.py": '''\
        """Code-decided only."""
        from evenwhen.authoring import check, conversation, requirement


        @requirement(statement="The desk never cancels an order.")
        def never_cancels():
            check(not any(call.name == "cancel_order" for call in conversation.calls))
        '''}))
    seat = PricedModel(SMALL, dialect_at(OPENROUTER), "none", DEFAULT_JUDGE_MAX_TOKENS)
    estimate = estimate_run_total.run_estimate(
        package, scenarios=["asks_to_cancel_a_shipped_order"] * 2,
        counterpart=PricedModel(SMALL, dialect_at(OPENROUTER), "none", 700),
        judges=PricedJudges(PricedModel(SMALL, dialect_at(OPENROUTER), "none", DEFAULT_JUDGE_MAX_TOKENS),
                            brief_check=seat),
        limits=(8, PlayingLimits().max_call_seconds),
        synthetic=synthetic_conversations(package, spoken=False, max_turns=8),
        runs_root=recorded_runs_of(_runs(tmp_path) / "order_desk" / "next"),
        rates=DEFAULT_RATES)["estimate"]
    most = len(trial.pages()) * 2 * ASKS
    assert estimate["judging"]["calls"] == len(trial.pages())
    assert estimate["judging"]["usd_reserved"] > 0
    assert estimate["judging"]["output_tokens_upper_bound"] > most * (
        DEFAULT_JUDGE_MAX_TOKENS + REASONING_ALLOWANCE_TOKENS["none"])
    assert "the smoke test's 2 prompts" in estimate["judging"]["basis"]
    assert estimate["brief_checking"]["calls"] > len(trial.pages())


def test_the_bound_and_the_cap_count_every_ask_the_executor_can_make_of_every_page(tmp_path):
    """Each page the executor puts to a model may be asked twice, and its page
    asked again twice more. The figures named a bound and a cap count every such call, beside the trial's at its most,
    while the projection and the reserve price the likely calls."""
    from evenwhen.package.loader import load
    from four_files import ORDER_DESK

    package = load(ORDER_DESK)
    seat = PricedModel(SMALL, dialect_at(OPENROUTER), "none", DEFAULT_JUDGE_MAX_TOKENS)
    estimate = estimate_run_total.run_estimate(
        package, scenarios=["asks_to_cancel_a_shipped_order"] * 3,
        counterpart=PricedModel(SMALL, dialect_at(OPENROUTER), "none", 700),
        judges=PricedJudges(PricedModel(SMALL, dialect_at(OPENROUTER), "none", DEFAULT_JUDGE_MAX_TOKENS),
                            brief_check=seat),
        limits=(8, PlayingLimits().max_call_seconds),
        synthetic=synthetic_conversations(package, spoken=False, max_turns=8),
        runs_root=recorded_runs_of(_runs(tmp_path) / "order_desk" / "next"),
        rates=DEFAULT_RATES)["estimate"]
    cap = DEFAULT_JUDGE_MAX_TOKENS + REASONING_ALLOWANCE_TOKENS["none"]
    trial_most = len(trial.pages()) * 2 * ASKS
    pages = 3 * len(package.requirements)
    for stage, most in (("judging", pages * 2 * ASKS + trial_most),
                        ("brief_checking", 3 * 2 * ASKS + trial_most)):
        assert estimate[stage]["output_tokens_upper_bound"] == most * cap, stage
        assert estimate[stage]["calls"] < most
