"""The estimate's priors are derived from the measured survey, not typed.

Every assertion here is about the derivation — the weighting, the inclusion gate,
and the fact that a figure carries its own denominator. None pins a token count:
the numbers are measured data that a newly surveyed run legitimately moves, and a
test that froze them would make adding a measurement a test failure.
"""
from __future__ import annotations

from evenwhen.core import contracts
from evenwhen.core import token_prior_survey as survey
from evenwhen.estimates import token_priors


def test_every_priced_class_the_estimate_uses_has_a_measured_prior():
    """The estimator indexes the survey by class at import time. A class the
    survey does not carry would be a KeyError at import, not a bad number — so
    this states the coupling rather than leaving it to a stack trace."""
    priors = survey.token_priors()
    for stage in (contracts.JUDGE_STAGE, contracts.COUNTERPART_STAGE):
        assert stage in priors, stage


def test_the_agents_turns_carry_no_token_prior():
    """The agent's turns are the operator's and never priced, so the survey
    holds no token row for them, and the estimate no token prior."""
    assert contracts.AGENT_STAGE not in survey.token_priors()
    assert contracts.AGENT_STAGE not in token_priors.HISTORICAL_AVG_TOKENS_PER_CALL


def test_token_priors_are_call_count_weighted():
    """The same weighting ``token_priors.resolve_token_priors`` applies at estimate time: a
    larger run's per-call intensity counts more. Recomputed here from the rows so
    the assertion is the arithmetic, not a transcription of the result."""
    priors = survey.token_priors()
    for cls, (miss, hit, out) in priors.items():
        rows = [r for r in survey.SURVEY_TOKEN_ROWS if r[1] == cls]
        calls = sum(r[2] for r in rows)
        assert miss == round(sum(r[2] * r[3] for r in rows) / calls, 1)
        assert hit == round(sum(r[2] * r[4] for r in rows) / calls, 1)
        assert out == round(sum(r[2] * r[5] for r in rows) / calls, 1)


def test_every_prior_states_the_sample_it_rests_on():
    support = survey.token_prior_support()
    assert set(support) == set(survey.token_priors())
    for cls, (calls, runs) in support.items():
        assert calls > 0 and runs > 0, cls
        assert calls == sum(r[2] for r in survey.SURVEY_TOKEN_ROWS if r[1] == cls)


def test_calls_per_episode_excludes_a_run_whose_log_misses_episodes():
    """The inclusion gate is load-bearing, not bookkeeping. A directory that
    accumulated episodes across several runs holds some whose calls landed
    elsewhere; pooling it divides real calls by episodes it cannot see, and
    biases the ratio low in exactly the direction the estimate already misses."""
    excluded = [row for row in survey.SURVEY_EPISODE_ROWS if not row[5]]
    assert excluded, "the gate has nothing to exclude — it cannot fail"
    included = [row for row in survey.SURVEY_EPISODE_ROWS if row[5]]
    episodes = sum(row[1] for row in included)
    ratios = survey.calls_per_episode()
    assert ratios[contracts.COUNTERPART_STAGE] == round(
        sum(r[2] for r in included) / episodes, 4)
    assert ratios[contracts.AGENT_STAGE] == round(
        sum(r[3] for r in included) / episodes, 4)
    # and the excluded row would have pulled it down, which is why it is out
    all_rows = survey.SURVEY_EPISODE_ROWS
    pooled_everything = sum(r[2] for r in all_rows) / sum(r[1] for r in all_rows)
    assert pooled_everything < ratios[contracts.COUNTERPART_STAGE]
    assert survey.calls_per_episode_support() == (episodes, len(included))


def test_the_baseline_turn_limit_is_the_surveyed_limit():
    """``estimate_episodes_usd`` scales the flat ratio by ``max_turns /
    HISTORICAL_BASELINE_MAX_TURNS``. If the baseline were a run number rather
    than the limit the ratio was measured under, a run at the surveyed limit
    would be scaled against a limit nothing was measured at. Each surveyed row
    carries the turn limit its run played under, the agent's turns and the
    counterpart's together."""
    included = [row for row in survey.SURVEY_EPISODE_ROWS if row[5]]
    episodes = sum(row[1] for row in included)
    assert survey.baseline_max_turns() == round(
        sum(row[1] * row[4] for row in included) / episodes, 4) == 32.0
    assert token_priors.HISTORICAL_BASELINE_MAX_TURNS == survey.baseline_max_turns()


def test_the_estimator_constants_are_the_survey_and_not_a_second_copy():
    assert token_priors.HISTORICAL_AVG_CALLS_PER_EPISODE == {
        contracts.COUNTERPART_STAGE: survey.calls_per_episode()[contracts.COUNTERPART_STAGE],
        contracts.AGENT_STAGE: survey.calls_per_episode()[contracts.AGENT_STAGE],
    }


def test_the_builtin_basis_carries_its_denominator():
    basis = token_priors.builtin_prior_basis(contracts.COUNTERPART_STAGE)
    calls, runs = survey.token_prior_support()[contracts.COUNTERPART_STAGE]
    assert str(calls) in basis and str(runs) in basis
    # a class the survey never measured says so instead of borrowing its credit
    assert "no recorded calls" in token_priors.builtin_prior_basis("not-a-pricing-class")


def test_the_cold_cache_is_the_surveyed_cold_calls_tokens_pooled():
    """Each share is the tokens served or written over the prompt tokens of
    every surveyed cold call of the stage, so a longer prompt counts more,
    and states the calls and runs it rests on."""
    shares, support = survey.cold_cache_shares(), survey.cold_cache_support()
    assert set(shares) == set(support) == {contracts.JUDGE_STAGE}
    for stage, (hit, write) in shares.items():
        rows = [row for row in survey.SURVEY_COLD_CACHE_ROWS if row[1] == stage]
        prompt = sum(row[5] for row in rows)
        assert hit == round(sum(row[3] for row in rows) / prompt, 3)
        assert write == round(sum(row[4] for row in rows) / prompt, 3)
        assert support[stage] == (sum(row[2] for row in rows), len({row[0] for row in rows}))
        assert all(row[3] + row[4] <= row[5] for row in rows)


def test_every_surveyed_pass_names_its_run_and_the_session_its_calls_went_under():
    """A pass is its stage's calls under one routing session, so the survey
    names each by both, and none twice."""
    keys = [(row[1], row[2]) for row in survey.SURVEY_SPREAD_ROWS]
    assert len(keys) == len(set(keys))
    assert all(len(row[0]) == 26 and row[3] > 0 and row[4] > 0
               for row in survey.SURVEY_SPREAD_ROWS)
