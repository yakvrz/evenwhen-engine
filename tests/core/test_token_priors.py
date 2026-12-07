"""What the call logs of recorded runs measured, by package and model:
this package's calls at the model priced, which may tighten a figure, and
every other call of the role, which may only raise one."""
from __future__ import annotations

import json
import shutil

import pytest

from conftest import OTHER_LAYOUT
from evenwhen.cli.run_dir import recorded_runs_of
from evenwhen.core import contracts, model_rates
from evenwhen.core.contracts import (
    CALL_RECORD_SCHEMA,
    STATUS_REJECTED,
    UNMARKED_CALL_RECORD_SCHEMA,
    UNPREFIXED_CALL_RECORD_SCHEMA,
)
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.estimates import recorded_runs, token_priors
from evenwhen.estimates.pages import CHARACTERS_PER_TOKEN
from evenwhen.evaluation.judge_reply import protocol_layouts
from test_estimate_prior_reaches_every_stage import (
    LARGE,
    MODELS,
    SMALL,
    logged_calls,
    package_at,
    played,
)

COUNTERPART, JUDGE = contracts.COUNTERPART_STAGE, contracts.JUDGE_STAGE

#: The models these tests price stand in the rate tables.
pytestmark = pytest.mark.usefixtures("tabled")


def _runs(tmp_path):
    return tmp_path / ".evenwhen" / "runs"


def _measured(tmp_path, package="t", models=MODELS):
    """What the next run of ``package`` is priced from, as measured."""
    return token_priors.resolve_token_priors(
        recorded_runs_of(_runs(tmp_path) / package / "next"), package=package_at(_runs(tmp_path) / package),
        models=models,
        layouts={JUDGE: protocol_layouts()})["measured"]


def test_a_role_is_measured_call_weighted_over_the_logs_its_runs_left(tmp_path):
    logged_calls(_runs(tmp_path) / "t" / "r1", COUNTERPART, 1, prompt_tokens=1_100,
                 output_tokens=10, hit=1_000)
    logged_calls(_runs(tmp_path) / "t" / "r2", COUNTERPART, 3, prompt_tokens=2_500,
                 output_tokens=30, hit=2_000)
    own = _measured(tmp_path)[COUNTERPART]["own"]
    assert (own["prompt"], own["out"]) == ((1_100 + 3 * 2_500) / 4, 25.0)
    assert own["hit_share"] == pytest.approx(7_000 / 8_600)
    assert (own["calls"], own["runs"], own["turns"]) == (4, 2, 32.0)


def test_a_call_copied_into_another_run_is_measured_once(tmp_path, layouts):
    """A run that re-judges another's episodes starts from a copy of its call
    logs. The copied calls were paid for once and measure once."""
    logged_calls(_runs(tmp_path) / "t" / "played", JUDGE, 5, prompt_tokens=1_000,
                 output_tokens=50, version=OTHER_LAYOUT)
    shutil.copytree(_runs(tmp_path) / "t" / "played", _runs(tmp_path) / "t" / "rejudged")
    logged_calls(_runs(tmp_path) / "t" / "rejudged", JUDGE, 2, prompt_tokens=4_000,
                 output_tokens=50)
    own = _measured(tmp_path)[JUDGE]["own"]
    assert (own["calls"], own["runs"]) == (7, 2)
    assert own["prompt"] == pytest.approx((5 * 1_000 + 2 * 4_000) / 7)
    per_character, calls, versions = own["layout"]["prompt_per_character"]
    assert (calls, versions) == (2, (PROTOCOL_VERSION,))
    assert per_character == pytest.approx(4_000.0 / (3_000 * CHARACTERS_PER_TOKEN), rel=1e-4)


def test_a_replaced_pass_measures_the_live_role(tmp_path):
    """A pass that paid and was then replaced has its call logs carried out
    beside the run. Its calls measured the same role over the same package."""
    logged_calls(_runs(tmp_path) / "airline" / "r1", JUDGE, 3, prompt_tokens=100,
                 output_tokens=1)
    logged_calls(_runs(tmp_path) / "airline" / "r1.replaced1", JUDGE, 1,
                 prompt_tokens=900, output_tokens=1)
    own = _measured(tmp_path, "airline")[JUDGE]["own"]
    assert (own["calls"], own["prompt"]) == (4, 300.0)


def test_only_this_packages_calls_at_this_model_are_its_own(tmp_path):
    """Another package's calls, and this package's calls at another model,
    are pooled apart as ``others``: they may raise a figure and never lower
    it."""
    logged_calls(_runs(tmp_path) / "t" / "r1", JUDGE, 4, prompt_tokens=1_000,
                 output_tokens=10)
    logged_calls(_runs(tmp_path) / "t" / "r1", JUDGE, 2, prompt_tokens=7_000,
                 output_tokens=10, model=LARGE)
    logged_calls(_runs(tmp_path) / "u" / "r1", JUDGE, 2, prompt_tokens=5_000,
                 output_tokens=10)
    measured = _measured(tmp_path)[JUDGE]
    assert (measured["own"]["calls"], measured["own"]["prompt"]) == (4, 1_000.0)
    assert (measured["others"]["calls"], measured["others"]["prompt"]) == (4, 6_000.0)
    assert "own" not in _measured(tmp_path, "u", models={JUDGE: LARGE})[JUDGE]


def test_the_counterparts_measured_calls_only_ever_rise_by_other_packages(tmp_path):
    """This package's calls weigh against the survey; another package's
    longer calls raise the figure, and shorter ones leave it."""
    survey = token_priors.counterpart_call(None, None)[0]
    logged_calls(_runs(tmp_path) / "t" / "r1", COUNTERPART, 10, prompt_tokens=400,
                 output_tokens=5)
    logged_calls(_runs(tmp_path) / "u" / "r1", COUNTERPART, 10, prompt_tokens=100,
                 output_tokens=1)
    priors = token_priors.resolve_token_priors(recorded_runs_of(_runs(tmp_path) / "t" / "next"),
                                             package=package_at(_runs(tmp_path) / "t"),
                                             models=MODELS)
    (miss, hit, out, write), basis = token_priors.counterpart_call(priors, None)
    assert write == pytest.approx((10 * 400 + 10 * survey[3]) / 20) and miss == hit == 0.0
    assert out == pytest.approx((10 * 5 + 10 * survey[2]) / 20)
    assert "raised" not in basis
    logged_calls(_runs(tmp_path) / "u" / "r2", COUNTERPART, 1_000, prompt_tokens=9_000,
                 output_tokens=100)
    priors = token_priors.resolve_token_priors(recorded_runs_of(_runs(tmp_path) / "t" / "next"),
                                             package=package_at(_runs(tmp_path) / "t"),
                                             models=MODELS)
    (_miss, _hit, out, write), basis = token_priors.counterpart_call(priors, None)
    assert write > 8_000 and out > 90
    assert "raised to what 1010 calls of other packages or models measured" in basis


def test_the_counterpart_is_priced_from_the_cache_its_models_calls_measured(tmp_path):
    """The counterpart's prompt text is not versioned by layout: this
    package's calls at its model, under any version, price what the cache
    served and wrote of a prompt; another model's calls here price none of
    it."""
    logged_calls(_runs(tmp_path) / "t" / "r1", COUNTERPART, 30, prompt_tokens=1_000,
                 hit=900, write=50, output_tokens=40, version="an earlier simulated user prompt")
    logged_calls(_runs(tmp_path) / "t" / "r1", COUNTERPART, 30, prompt_tokens=1_000,
                 hit=0, output_tokens=40, model=LARGE)
    priors = token_priors.resolve_token_priors(recorded_runs_of(_runs(tmp_path) / "t" / "next"),
                                             package=package_at(_runs(tmp_path) / "t"),
                                             models=MODELS)
    (miss, hit, _out, write), basis = token_priors.counterpart_call(priors, None)
    prompt = miss + hit + write
    assert (hit / prompt, write / prompt) == (pytest.approx(0.9), pytest.approx(0.05))
    assert basis.startswith("measured on this package at this model (30 calls across 1 runs, "
                            "90% of the prompt a cache hit, 5% written to it)")
    other = token_priors.resolve_token_priors(
        recorded_runs_of(_runs(tmp_path) / "t" / "next"), package=package_at(_runs(tmp_path) / "t"),
        models={**MODELS, COUNTERPART: "acme/unrecorded"})
    assert token_priors.counterpart_call(other, None)[0][1] == 0.0


def test_the_counterparts_prompt_grows_with_the_turn_limit_it_is_priced_at(tmp_path):
    """Calls measured under a limit of 32 turns are priced twice as long at 64,
    and not shorter at 16; a run's lineage records the limit it ran under."""
    run = _runs(tmp_path) / "t" / "r1"
    logged_calls(run, COUNTERPART, 1_000, prompt_tokens=1_000, output_tokens=10)
    priors = token_priors.resolve_token_priors(recorded_runs_of(_runs(tmp_path) / "t" / "next"),
                                             package=package_at(_runs(tmp_path) / "t"),
                                             models=MODELS)
    at = {turns: token_priors.counterpart_call(priors, turns)[0][3] for turns in (16, 32, 64)}
    assert at[16] == at[32] and at[64] == pytest.approx(2 * at[32])
    played(run, max_turns=64)
    priors = token_priors.resolve_token_priors(recorded_runs_of(_runs(tmp_path) / "t" / "next"),
                                             package=package_at(_runs(tmp_path) / "t"),
                                             models=MODELS)
    assert priors["measured"][COUNTERPART]["own"]["turns"] == 64.0


def test_a_run_is_its_packages_by_its_lineage_wherever_it_is_kept(tmp_path):
    """Runs kept straight beneath the runs root, each under its own name, are
    the package's runs where their lineage records the package, and another
    package's where it records another: the directory a run is kept in names
    no package."""
    package = tmp_path / "evals"
    for name in ("first", "second"):
        played(_runs(tmp_path) / name, package)
        logged_calls(_runs(tmp_path) / name, JUDGE, 10, prompt_tokens=1_000, output_tokens=50)
    played(_runs(tmp_path) / "another", tmp_path / "another_package")
    logged_calls(_runs(tmp_path) / "another", JUDGE, 10, prompt_tokens=9_000, output_tokens=50)
    measured = token_priors.resolve_token_priors(
        recorded_runs_of(_runs(tmp_path) / "next"), package=package_at(package), models=MODELS,
        layouts={JUDGE: protocol_layouts()})["measured"][JUDGE]
    assert (measured["own"]["calls"], measured["own"]["runs"]) == (20, 2)
    assert measured["own"]["prompt"] == 1_000
    assert measured["others"]["calls"] == 10
    assert [one.name for one in recorded_runs.package_runs(
        recorded_runs_of(_runs(tmp_path) / "next"), package_at(package))] == ["first", "second"]


def _recorded(run_dir, *, played_at, judged_at=None, sha256="a fingerprint"):
    """A run whose lineage records it played the package at ``played_at``,
    under ``sha256``, and, where ``judged_at`` names a directory, whose
    report records it was judged under the package there, under the same."""
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / contracts.LINEAGE_FILE).write_text(json.dumps(
        {"package": {"path": str(played_at), "sha256": sha256}}))
    if judged_at is not None:
        (run_dir / contracts.REPORT_FILE).write_text(json.dumps(
            {"package": {"path": str(judged_at), "sha256": sha256}}))


def test_a_run_whose_package_moved_is_its_packages_by_its_fingerprint_or_its_report(tmp_path):
    """A run is the package's where a package it records, the one it played
    or one a report of it was judged under, was at the package's directory
    or had its fingerprint: a run that recorded a directory that no longer
    holds the package, as one played before the package was moved, is the
    package's by its fingerprint, or by the report of it judged since at
    the package's directory; a run recording neither is another package's."""
    package = tmp_path / "now" / "evals"
    package.mkdir(parents=True)
    gone = tmp_path / "before" / "evals"
    _recorded(_runs(tmp_path) / "by_fingerprint", played_at=gone, sha256="this package")
    _recorded(_runs(tmp_path) / "judged_here", played_at=gone, judged_at=package)
    _recorded(_runs(tmp_path) / "another", played_at=gone, judged_at=gone)
    for name in ("by_fingerprint", "judged_here", "another"):
        logged_calls(_runs(tmp_path) / name, JUDGE, 10, prompt_tokens=1_000, output_tokens=50)
    identity = {"path": str(package), "sha256": "this package"}
    assert [one.name for one in recorded_runs.package_runs(recorded_runs_of(_runs(tmp_path) / "next"), identity)] == [
        "by_fingerprint", "judged_here"]
    measured = token_priors.resolve_token_priors(
        recorded_runs_of(_runs(tmp_path) / "next"), package=identity, models=MODELS,
        layouts={JUDGE: protocol_layouts()})["measured"][JUDGE]
    assert (measured["own"]["calls"], measured["own"]["runs"]) == (20, 2)
    assert measured["others"]["calls"] == 10


def test_a_run_kept_deeper_beneath_its_package_is_measured_as_its_packages(tmp_path):
    """A smoke test keeps one run per agent version beneath one directory; each is a run
    of the package its lineage records, named by its path, and what the
    provider charged its calls scales the package's estimate."""
    rate = model_rates.BUILTIN_MODEL_RATES[SMALL]
    charge = 0.5 * model_rates.price_call(rate, 1_000, 0, 50)
    for version in ("version_a", "version_b"):
        played(_runs(tmp_path) / "t" / "trial" / version, _runs(tmp_path) / "t")
        logged_calls(_runs(tmp_path) / "t" / "trial" / version, JUDGE, 20,
                     prompt_tokens=1_000, output_tokens=50, charge=charge)
    own = _measured(tmp_path)[JUDGE]["own"]
    assert (own["calls"], own["runs"]) == (40, 2)
    assert own["charged"] == (pytest.approx(0.5), 40)
    assert "others" not in _measured(tmp_path)[JUDGE]


def test_blended_weighs_the_prior_as_a_fixed_number_of_calls():
    k = token_priors.PRIOR_WEIGHT_CALLS
    assert token_priors.blended(100.0, 0, 40.0) == 40.0
    assert token_priors.blended(100.0, k, 40.0) == 70.0
    assert token_priors.blended(100.0, 9 * k, 40.0) == 94.0


def test_the_trials_calls_measure_nothing(tmp_path):
    """A call asking a page of the trial, marked ``trial`` in its log, asks
    a page the engine ships and no package wrote: its small page and its
    reasoning measure nothing of the package's calls."""
    logged_calls(_runs(tmp_path) / "t" / "r1", JUDGE, 4, prompt_tokens=1_000,
                 output_tokens=10, effort="high", reasoning=900)
    logged_calls(_runs(tmp_path) / "t" / "r1", JUDGE, 2, prompt_tokens=50, output_tokens=5,
                 effort="high", reasoning=20, trial=True)
    own = _measured(tmp_path)[JUDGE]["own"]
    assert (own["calls"], own["prompt"], own["out"]) == (4, 1_000.0, 10.0)
    per_character, calls, versions = own["layout"]["prompt_per_character"]
    assert (calls, versions) == (4, (PROTOCOL_VERSION,))
    assert per_character == pytest.approx(1_000.0 / (3_000 * CHARACTERS_PER_TOKEN), rel=1e-4)
    assert own["layout"]["reasoning"]["high"] == ([900] * 4, (PROTOCOL_VERSION,))


def test_without_a_runs_root_nothing_is_measured(tmp_path):
    resolved = token_priors.resolve_token_priors(recorded_runs_of(tmp_path / "nowhere"), package=package_at(tmp_path),
                                                models=MODELS)
    assert resolved["measured"] == {}


@pytest.mark.parametrize("bad", [
    "not json", json.dumps([1, 2]), json.dumps({"schema": "evenwhen.call_record.v1"}),
    json.dumps({"schema": UNMARKED_CALL_RECORD_SCHEMA, "stage": JUDGE, "model": SMALL,
                "input_tokens": 1, "output_tokens": 3}),
    json.dumps({"schema": CALL_RECORD_SCHEMA, "stage": JUDGE, "model": SMALL}),
    json.dumps({"schema": CALL_RECORD_SCHEMA, "stage": JUDGE, "model": SMALL,
                "input_tokens": True, "output_tokens": 3}),
    json.dumps({"schema": CALL_RECORD_SCHEMA, "stage": JUDGE, "model": SMALL,
                "input_tokens": -1, "output_tokens": 3}),
    json.dumps({"schema": CALL_RECORD_SCHEMA, "stage": JUDGE, "model": SMALL,
                "input_tokens": 1.5, "output_tokens": 3}),
    json.dumps({"schema": CALL_RECORD_SCHEMA, "stage": JUDGE, "model": [SMALL],
                "input_tokens": 1, "output_tokens": 3}),
    f'{{"schema": "{CALL_RECORD_SCHEMA}", "stage": "jud',
])
def test_a_row_that_cannot_be_read_as_a_call_is_passed_over_and_the_rest_kept(tmp_path, bad):
    """The runs are optional evidence. A row that is no call of this schema,
    reported no usage, or was torn off mid-write is passed over, and the rows
    around it still measure."""
    log = _runs(tmp_path) / "t" / "r" / contracts.CALL_LOGS_DIR / "judge.jsonl"
    logged_calls(log.parent.parent, JUDGE, 4, prompt_tokens=100, output_tokens=10)
    first, second, third, fourth = log.read_text().splitlines()
    log.write_text("\n".join([first, second, bad, third, fourth, bad]))
    assert _measured(tmp_path)[JUDGE]["own"]["calls"] == 4


def test_a_record_without_the_requirement_and_the_prefix_measures_as_the_record_does(tmp_path):
    """The record before ``requirement`` and ``prefix_sha256`` names neither,
    and measures every figure the record measures: a call on no prefix it
    names is warm."""
    log = _runs(tmp_path) / "t" / "r" / contracts.CALL_LOGS_DIR / "judge.jsonl"
    logged_calls(log.parent.parent, JUDGE, 2, prompt_tokens=100, output_tokens=10, hit=40)
    log.write_text("".join(json.dumps({**json.loads(line), "schema": UNPREFIXED_CALL_RECORD_SCHEMA})
                           + "\n" for line in log.read_text().splitlines()))
    own = _measured(tmp_path)[JUDGE]["own"]
    assert (own["calls"], own["hit_share"]) == (2, pytest.approx(0.4))
    assert own["layout"]["cold_hit_share"] is None


def test_a_call_whose_ids_are_not_strings_or_numbers_still_measures(tmp_path):
    log = _runs(tmp_path) / "t" / "r" / contracts.CALL_LOGS_DIR / "judge.jsonl"
    logged_calls(log.parent.parent, JUDGE, 1, prompt_tokens=100, output_tokens=10)
    row = json.loads(log.read_text())
    log.write_text(json.dumps({**row, "unit_id": ["judge"], "attempt": {"n": 1}}) + "\n")
    assert _measured(tmp_path)[JUDGE]["own"]["calls"] == 1


def test_the_judges_reasoning_is_measured_a_call_by_layout_and_effort(tmp_path):
    """Each call that reasoned and reported how much measures the reasoning
    it spent, a call truncated at its cap among them at what it billed. A call
    that reported no reasoning measures none."""
    run = _runs(tmp_path) / "t" / "r"
    logged_calls(run, JUDGE, 2, prompt_tokens=100, output_tokens=330,
                 version=PROTOCOL_VERSION, effort="low", reasoning=300)
    logged_calls(run, JUDGE, 1, prompt_tokens=100, output_tokens=11_200,
                 version=PROTOCOL_VERSION, effort="low", reasoning=11_200,
                 status=STATUS_REJECTED)
    logged_calls(run, JUDGE, 1, prompt_tokens=100, output_tokens=900,
                 version=PROTOCOL_VERSION, effort="low")
    own = _measured(tmp_path)[JUDGE]["own"]
    assert own["calls"] == 4
    assert own["layout"]["reasoning"]["low"] == ([300, 300, 11_200], (PROTOCOL_VERSION,))
