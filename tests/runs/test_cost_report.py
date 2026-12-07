from __future__ import annotations

import json

import pytest

from evenwhen.core import call_log, contracts
from evenwhen.core.model_rates import BUILTIN_MODEL_RATES, UnpricedModelError
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import call_health, cost_figures, lineage
from evenwhen.runs import cost_report as cost_report_mod
from evenwhen.runs.cost_markdown import to_markdown, write_cost_artifacts
from evenwhen.runs.cost_report import analyze_cost

#: The models these tests price stand in the rate tables.
pytestmark = pytest.mark.usefixtures("tabled")


#: The model a row these tests write names where it names none, and the
#: rate each test prices it at.
RATED = "acme/rated"


def _write_log(path, rows):
    """Stamps each row with the call log's schema, as a real log carries it —
    the reader refuses a row without it."""
    stamped = [{"schema": contracts.CALL_RECORD_SCHEMA, "model": RATED, **r} for r in rows]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in stamped), encoding="utf-8")


def test_cost_bills_abandoned_timeout_attempts(tmp_path):
    # A call whose earlier attempts timed out re-sent its prompt each time — billed
    # server-side but discarded. Only timeouts (network_timeout_attempts), not all retries, are
    # billed; each abandoned attempt is the full prompt (miss, no output). Here 2 of the 3 network
    # attempts were timeouts, so 2 abandoned prompts are billed.
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [{
            "stage": "judge",
            "unit_id": "c1:e1:r0",
            "input_tokens": 1000,
            "output_tokens": 100,
            "network_attempts": 3,
            "network_timeout_attempts": 2,
        }],
    )
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    (stage,) = report.stages
    assert stage.abandoned_input_tokens == 2000   # 2 timeout-abandoned attempts * 1000-token prompt
    assert stage.cache_miss_tokens == 3000        # 1000 real + 2000 abandoned, all billed miss
    assert stage.input_tokens == 3000
    assert stage.output_tokens == 100             # abandoned attempts produce no output
    expected = 3000 / 1e6 * 1.0 + 100 / 1e6 * 2.0
    assert abs(stage.usd - expected) < 1e-12
    assert stage.to_dict()["abandoned_input_tokens"] == 2000     # surfaced for audit
    assert report.total.to_dict()["abandoned_input_tokens"] == 2000


def test_cost_bills_one_prompt_when_one_of_three_attempts_timed_out(tmp_path):
    # network_attempts=3 but only one of the abandoned attempts was a timeout: bill exactly one
    # abandoned prompt (the two 5xx retries did not bill server-side, so they cost nothing here).
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [{"stage": "judge", "unit_id": "c1:e1:r0",
          "input_tokens": 1000, "output_tokens": 100,
          "network_attempts": 3, "network_timeout_attempts": 1}],
    )
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    (stage,) = report.stages
    assert stage.abandoned_input_tokens == 1000   # exactly one abandoned prompt
    assert stage.input_tokens == 2000             # 1000 real + 1000 abandoned
    expected = 2000 / 1e6 * 1.0 + 100 / 1e6 * 2.0
    assert abs(stage.usd - expected) < 1e-12


def test_cost_bills_zero_when_retries_are_all_5xx(tmp_path):
    # network_attempts=3 but zero were timeouts (all retryable 5xx): a 5xx typically means the
    # server rejected before doing the work, so nothing was billed. No abandoned spend even though
    # network_attempts > 1, and the audit field is omitted rather than reported as zero noise.
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [{"stage": "judge", "unit_id": "c1:e1:r0",
          "input_tokens": 1000, "output_tokens": 100,
          "network_attempts": 3, "network_timeout_attempts": 0}],
    )
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    (stage,) = report.stages
    assert stage.abandoned_input_tokens == 0
    assert stage.cache_miss_tokens == 1000        # only the one real attempt is billed
    assert stage.input_tokens == 1000
    expected = 1000 / 1e6 * 1.0 + 100 / 1e6 * 2.0
    assert abs(stage.usd - expected) < 1e-12
    assert "abandoned_input_tokens" not in stage.to_dict()


def test_cost_no_abandoned_tokens_when_field_absent(tmp_path):
    # A call with no network_timeout_attempts field bills exactly once — no abandoned
    # spend, and the audit field is omitted rather than reported as zero noise.
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [{"stage": "judge", "unit_id": "c1:e1:r0",
          "input_tokens": 1000, "output_tokens": 100, "network_attempts": 1}],
    )
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    (stage,) = report.stages
    assert stage.abandoned_input_tokens == 0
    assert stage.input_tokens == 1000
    assert "abandoned_input_tokens" not in stage.to_dict()


def test_cost_rollup_uses_cache_split_when_present(tmp_path):
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [
            {
                "stage": "judge",
                "unit_id": "c1:e1:r0",
                "input_tokens": 1000,
                "output_tokens": 100,
                "cache_hit_tokens": 800,
                "cache_miss_tokens": 200,
            },
            {
                "stage": "judge",
                "unit_id": "c1:e2:r0",
                "input_tokens": 1000,
                "output_tokens": 100,
                "cache_hit_tokens": 900,
                "cache_miss_tokens": 100,
            },
        ],
    )

    report = analyze_cost(run, model_rates={RATED: (0.14, 0.0028, 0.28)})

    assert report.has_cache_split is True
    (stage,) = report.stages
    assert stage.stage == "judge"
    assert stage.calls == 2
    assert stage.input_tokens == 2000
    assert stage.cache_hit_tokens == 1700
    assert stage.cache_miss_tokens == 300
    assert stage.output_tokens == 200
    # 300 miss * 0.14/1e6 + 1700 hit * 0.0028/1e6 + 200 out * 0.28/1e6
    expected = 300 / 1e6 * 0.14 + 1700 / 1e6 * 0.0028 + 200 / 1e6 * 0.28
    assert abs(stage.usd - expected) < 1e-12
    assert abs(report.total.usd - expected) < 1e-12


def test_cost_report_carries_compute_time_on_the_total_row(tmp_path):
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [
            {"stage": "judge", "unit_id": "c1:e1:r0",
             "input_tokens": 1000, "output_tokens": 100, "latency_ms": 1500},
            {"stage": "judge", "unit_id": "c1:e2:r0",
             "input_tokens": 1000, "output_tokens": 100, "latency_ms": 2500},
        ],
    )
    report = analyze_cost(run, model_rates={RATED: (0.0, 0.0, 0.0)})
    (stage,) = report.stages
    assert stage.compute_seconds == 4.0  # (1500 + 2500) ms summed
    assert report.total.compute_seconds == 4.0
    d = report.to_dict()
    assert d["total"]["calls"] == 2
    assert d["total"]["compute_seconds"] == 4.0
    # The headline leads with the model cost, Evenwhen's calls and the agent's.
    assert "**Model cost $" in to_markdown(report)


def test_cost_report_tolerates_missing_latency(tmp_path):
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [{"stage": "judge", "unit_id": "c1:e1:r0",
          "input_tokens": 1000, "output_tokens": 100}],  # no latency_ms
    )
    report = analyze_cost(run, model_rates={RATED: (0.0, 0.0, 0.0)})
    assert report.total.compute_seconds == 0.0  # absent latency -> 0, not a crash


def test_cost_rollup_falls_back_to_cache_miss_upper_bound(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    _write_log(
        run / "call_logs" / "counterpart.jsonl",
        [{"stage": "counterpart", "unit_id": "s:e1:r0", "input_tokens": 500, "output_tokens": 50}],
    )

    report = analyze_cost(run, model_rates={RATED: (0.0, 0.0, 0.0)})

    assert report.has_cache_split is False
    (stage,) = report.stages
    assert stage.cache_hit_tokens == 0
    assert stage.cache_miss_tokens == 500  # all input priced as cache miss
    assert stage.input_tokens == 500


def test_cost_prices_each_stage_by_its_own_model(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    _write_log(
        run / "call_logs" / "counterpart.jsonl",
        [{"stage": "counterpart", "unit_id": "a", "model": "acme/judge-small",
          "input_tokens": 1000, "output_tokens": 100}],
    )
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [{"stage": "judge", "unit_id": "j", "model": "other-model",
          "input_tokens": 1000, "output_tokens": 100}],
    )

    report = analyze_cost(
        run, model_rates={RATED: (0.0, 0.0, 0.0), "other-model": (1.0, 0.1, 2.0)},
    )

    by_stage = {s.stage: s for s in report.stages}
    played, judge = by_stage["counterpart"], by_stage["judge"]
    assert played.model == "acme/judge-small"
    r_in, _hit, r_out = BUILTIN_MODEL_RATES["acme/judge-small"][:3]
    assert abs(played.usd - (1000 / 1e6 * r_in + 100 / 1e6 * r_out)) < 1e-12  # builtin rate
    assert judge.model == "other-model"
    assert abs(judge.usd - (1000 / 1e6 * 1.0 + 100 / 1e6 * 2.0)) < 1e-12  # supplied override rate


def test_cost_refuses_a_model_no_rate_prices_and_never_prices_it_at_another_rate(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    _write_log(
        run / "call_logs" / "x.jsonl",
        [{"stage": "judge", "unit_id": "j", "model": "some-unpriced-model",
          "input_tokens": 1000, "output_tokens": 0}],
    )

    with pytest.raises(UnpricedModelError) as refused:
        analyze_cost(run, model_rates={RATED: (0.44, 0.014, 1.32)})
    assert refused.value.cli_text == ("no rate for some-unpriced-model: pass cost --rate "
                                      "MODEL=in,hit,out for it, or declare it in the profile's "
                                      "[rates]")


def test_cost_artifacts_are_written(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    _write_log(
        run / "call_logs" / "x.jsonl",
        [{"stage": "agent", "unit_id": "a:e1:r0", "input_tokens": 10, "output_tokens": 2}],
    )
    report = analyze_cost(run, model_rates={RATED: (0.0, 0.0, 0.0)})
    written = write_cost_artifacts(report, tmp_path / "out")
    payload = json.loads((tmp_path / "out" / "costs.json").read_text())
    assert payload["schema"] == "evenwhen.costs.v18"
    assert payload["total"]["stage"] == "TOTAL"
    assert (tmp_path / "out" / "costs.md").read_text().startswith("# Cost Report")
    assert written["cost_json"].endswith("costs.json")


def test_optimization_block_flags_dominant_low_cache_stage_and_recoverable(tmp_path):
    run = tmp_path / "run"
    # Expensive judge stage at low cache; cheap well-cached model stage.
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [{"stage": "judge", "unit_id": f"c{i%3}:e{i}:r0",
          "model": "acme/judge-small", "cache_hit_tokens": 200, "cache_miss_tokens": 800,
          "output_tokens": 100} for i in range(30)],
    )
    _write_log(
        run / "call_logs" / "counterpart.jsonl",
        [{"stage": "counterpart", "unit_id": "a", "model": "acme/judge-small",
          "cache_hit_tokens": 950, "cache_miss_tokens": 50, "output_tokens": 10}],
    )
    opt = analyze_cost(run).optimization
    assert opt["dominant_stage"] == "judge"
    by = {r["stage"]: r for r in opt["by_stage"]}
    assert by["judge"]["low_cache_efficiency"] is True
    assert by["counterpart"]["low_cache_efficiency"] is False  # 95% cache
    assert opt["recoverable_usd_estimate"] > 0
    # per-unit attribution within the dominant stage, by the unit id's first part
    ids = {c["id"] for c in opt["top_ids_in_dominant_stage"]}
    assert ids == {"c0", "c1", "c2"}


def test_optimization_recoverable_uses_stages_own_blended_rate_not_default(tmp_path):
    # A stage whose calls went to different models has stage.model == "mixed". Its
    # recoverable estimate is priced at what the stage's own calls billed
    # (miss_usd / cache_miss_tokens), never at a rate looked up by model, which for
    # "mixed" is the default rate and would understate the savings.
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [
            {"stage": "judge", "unit_id": "c1:e1:r0",
             "model": "acme/judge-small", "cache_hit_tokens": 0, "cache_miss_tokens": 1_000_000,
             "output_tokens": 0},
            {"stage": "judge", "unit_id": "c2:e2:r0",
             "model": "other-model", "cache_hit_tokens": 0, "cache_miss_tokens": 100,
             "output_tokens": 0},
        ],
    )
    report = analyze_cost(
        run, model_rates={"acme/judge-small": (0.20, 0.02, 0.90),
                          "other-model": (0.44, 0.014, 1.32)},
    )
    (stage,) = report.stages
    assert stage.model == "mixed"
    row = report.optimization["by_stage"][0]
    # Hand-computed: the stage's token-weighted average miss rate is
    # (1_000_000*0.20 + 100*0.44) / 1_000_100 ≈ 0.200024 USD/1M tokens (the acme/judge-small
    # rate dominates the mix, cache-hit tokens are absent so the hit rate falls back to the
    # default 0.0, both models here being fully priced); recoverable = 0.9 * 1_000_100 / 1e6 *
    # (0.200024 - 0.0) ≈ 0.1800.
    assert row["recoverable_usd_at_target_cache"] == 0.18
    assert report.optimization["recoverable_usd_estimate"] == 0.18


def test_optimization_strips_call_log_path_prefix_from_unit_id(tmp_path):
    # discover_call_records prefixes "{path}:" to unit_id; the unit must still resolve.
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [{"stage": "judge", "unit_id": "my_unit:e0:r0",
          "model": "acme/judge-small", "cache_hit_tokens": 100, "cache_miss_tokens": 100, "output_tokens": 10}],
    )
    top = analyze_cost(
        run, model_rates={RATED: (0.0, 0.0, 0.0)}
    ).optimization["top_ids_in_dominant_stage"]
    assert top and top[0]["id"] == "my_unit"  # not the ".jsonl"-prefixed path


def test_payer_split_excludes_the_agents_turns_from_our_side(tmp_path):
    # The agent runs on the operator's infrastructure: its turns are counted and never ours.
    # Every other stage — including one this module has never heard of — defaults to
    # billable (a new stage silently unbilled would be unnoticed margin loss).
    run = tmp_path / "run"
    run.mkdir()
    _write_log(
        run / "call_logs" / "agent.jsonl",
        [{"stage": "agent", "unit_id": "e1:t0",
          "input_tokens": 1_000_000, "output_tokens": 0, "model": "acme/judge-small"}],
    )
    _write_log(
        run / "call_logs" / "counterpart.jsonl",
        [{"stage": "counterpart", "unit_id": "e1:t0",
          "input_tokens": 1_000_000, "output_tokens": 0, "model": "acme/judge-small"}],
    )
    _write_log(
        run / "call_logs" / "future_new_stage.jsonl",
        [{"stage": "some_future_judging_stage", "unit_id": "u1",
          "input_tokens": 1_000_000, "output_tokens": 0, "model": "acme/judge-small"}],
    )

    report = analyze_cost(run, model_rates={"acme/judge-small": (0.20, 0.02, 0.90)})
    by = {s.stage: s for s in report.stages}
    assert by["agent"].evenwhen_side is False
    assert by["counterpart"].evenwhen_side is True
    assert by["some_future_judging_stage"].evenwhen_side is True  # unknown stage -> ours by default

    # The two Evenwhen-side stages bill at the declared test rate ($0.20/1M
    # in); the agent's turn is counted and never priced, whatever usage its row
    # carries.
    assert report.agent_side.calls == 1 and report.agent_side.usd == 0.0
    assert abs(report.evenwhen_side.usd - 2 * 0.20) < 1e-9
    assert abs(report.evenwhen_side.usd - report.total.usd) < 1e-12

    d = report.to_dict()
    assert d["payer"]["evenwhen_side_usd"] == round(report.evenwhen_side.usd, 4)
    assert d["payer"]["agent_side_turns"] == 1
    assert d["payer"]["agent_side_stages"] == ["agent"]
    # Per-stage rows carry the flag so a bill is auditable row by row.
    rows = {r["stage"]: r["evenwhen_side"] for r in d["stages"]}
    assert rows == {"agent": False, "counterpart": True,
                    "some_future_judging_stage": True}
    # The markdown headline leads with the model cost, Evenwhen's calls apart from the agent's.
    md = to_markdown(report)
    assert "Evenwhen's calls $" in md and "your provider keys" in md


def test_token_intensity_is_stamped_per_stage_and_averaged_per_call(tmp_path):
    # The cost report stamps per-stage token intensity — the self-updating
    # projection prior's raw material. Averages are per call.
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [
            {"stage": "judge", "unit_id": "c1:e1:r0", "template_version": "judge.v2",
             "cache_miss_tokens": 100, "cache_hit_tokens": 1000, "output_tokens": 120},
            {"stage": "judge", "unit_id": "c2:e1:r0", "template_version": "judge.v2",
             "cache_miss_tokens": 300, "cache_hit_tokens": 2000, "output_tokens": 80},
        ],
    )
    intensity = analyze_cost(
        run, model_rates={RATED: (0.0, 0.0, 0.0)}
    ).to_dict()["token_intensity"]
    assert intensity["judge"] == {
        "calls": 2,
        "avg_tokens_per_call": {"cache_miss": 200.0, "cache_hit": 1500.0, "output": 100.0},
        "template_versions": ["judge.v2"],
        "reasoning_efforts": ["none"],
    }


def test_a_call_that_got_no_response_is_counted_and_leaves_the_token_prior_alone(tmp_path):
    """The judge's log holds an answered call and one that got no response, an
    error carrying the effort it was asked at: the prior averages the answered
    call alone."""
    from evenwhen.core.completion import ProviderCompletion
    from evenwhen.core.provider_errors import ProviderUnreachableError
    from evenwhen.evaluation.logged_provider import LoggedProvider

    class Judge:
        model = "openai/gpt-6-luna"
        reasoning_effort = "low"

        def __init__(self):
            self.answered = False

        def complete_with_metadata(self, prompt, **_sent):
            if self.answered:
                raise ProviderUnreachableError("connection refused")
            self.answered = True
            return ProviderCompletion(output="{}", model=self.model, cache_miss_tokens=300,
                                      cache_hit_tokens=1000, output_tokens=80)

    run = tmp_path / "run"
    judge = LoggedProvider(Judge(), log=call_log.CallLog(run_artifacts.call_log(run, "judge")),
                           stage="judge", template_version="judge.v2")
    judge.complete_with_metadata("prompt one", system="the system message", schema={})
    with pytest.raises(ProviderUnreachableError):
        judge.complete_with_metadata("prompt two", system="the system message", schema={})
    rows = [json.loads(line) for line in
            run_artifacts.call_log(run, "judge").read_text().splitlines()]
    assert [(row["status"], row["reasoning_effort"]) for row in rows] == [
        ("accepted", "low"), ("error", "low")]
    report = analyze_cost(run, model_rates={RATED: (0.0, 0.0, 0.0)})
    [stage] = report.stages
    assert (stage.calls, stage.error_calls) == (2, 1)
    assert report.to_dict()["token_intensity"]["judge"] == {
        "calls": 1,
        "avg_tokens_per_call": {"cache_miss": 300.0, "cache_hit": 1000.0, "output": 80.0},
        "template_versions": ["judge.v2"],
        "reasoning_efforts": ["low"],
    }


def test_cost_folds_a_replaced_passs_call_log_into_the_run_total(tmp_path):
    """A run that was played twice reports its true spend. The replaced pass's
    call logs are carried out whole to `<run>.replaced<n>/call_logs/` beside the
    run, and the spend reader walks them: money that left the account is money
    the next grant seeds from."""
    from evenwhen.core.call_log import CallLog, CallRecord

    root = tmp_path / "runs"
    run = root / "2026-01-01_baseline"

    def _pass(out_dir, unit_id, tokens):
        log = CallLog(run_artifacts.call_log(out_dir, "judge"))
        log.record(CallRecord(stage="judge", unit_id=unit_id, attempt=1, max_attempts=3,
                              status="accepted", model=RATED, input_tokens=tokens,
                              output_tokens=tokens))

    _pass(run, "base:c1:e1", 1000)
    _pass(root / "2026-01-01_baseline.replaced1", "replaced:c1:e1", 500)

    report = analyze_cost(root, model_rates={RATED: (1.0, 1.0, 1.0)})
    live, replaced = report.stages
    assert live.stage == "judge" and live.input_tokens == 1000
    assert replaced.stage == "judge" + cost_figures.REPLACED_PASS_SUFFIX
    assert replaced.input_tokens == 500
    # The replaced pass's money counts on Evenwhen's part.
    assert report.evenwhen_side.input_tokens == 1500
    assert report.replaced_passes.calls == 1


def test_a_replaced_pass_is_priced_apart_and_never_folded_into_the_live_run(tmp_path):
    """A pass that paid and was replaced is priced under its own name — never
    folded into the live run's figures and never dropped."""
    root = tmp_path / "runs"
    run = root / "2026-01-01_baseline"
    _write_log(run_artifacts.call_log(run, "test"),
               [{"stage": "test", "unit_id": "first",
                 "input_tokens": 100, "output_tokens": 100},
                {"stage": "test", "unit_id": "second",
                 "input_tokens": 200, "output_tokens": 200}])
    _write_log(run_artifacts.call_log(root / "2026-01-01_baseline.replaced1", "test"),
               [{"stage": "test", "unit_id": "replaced",
                 "input_tokens": 900, "output_tokens": 900}])

    report = analyze_cost(root, model_rates={RATED: (1.0, 1.0, 1.0)})

    stage, replaced = report.stages
    assert stage.stage == "test" and stage.calls == 2 and stage.input_tokens == 300
    assert replaced.stage == "test" + cost_figures.REPLACED_PASS_SUFFIX
    assert replaced.calls == 1 and replaced.input_tokens == 900


# --- what the four figures mean, beside the four figures ---------------------------


def test_errored_calls_are_counted_and_named_as_priced_at_zero(tmp_path):
    """A call that returned no usable completion envelope carries no token fields,
    so it prices at $0.00 and vanishes into the `calls` count unless named. Zero
    is what the logs support and it is not the same statement as "free": a call
    that reached the provider before the connection dropped was billed to
    somebody. The count is reported and the reason is said out loud.

    The error rows are built by the call log's own writer, because `outcome` is
    the whole contract being read here.
    """
    run = tmp_path / "run"
    run.mkdir()
    errors = [
        call_log.call_record_error(
            stage="judge", unit_id=f"a:e{i}:r0", attempt=1,
            max_attempts=3, model="test-model", request=call_log.CallRequest("p"),
            reason="connection dropped").to_dict()
        for i in range(3)
    ]
    _write_log(
        run / "call_logs" / "x.jsonl",
        [{"stage": "judge", "unit_id": "a:e9:r0",
          "input_tokens": 1_000_000, "output_tokens": 0}, *errors],
    )
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    (stage,) = report.stages
    assert stage.calls == 4 and stage.error_calls == 3
    assert abs(stage.usd - 1.0) < 1e-12, "the errored rows add nothing to the total"
    assert stage.to_dict()["error_calls"] == 3
    assert report.total.to_dict()["error_calls"] == 3
    md = to_markdown(report)
    assert "| errored |" in md
    assert "priced at $0.00" in md and "no usage was reported" in md


def test_a_stage_with_no_errors_still_says_zero(tmp_path):
    """`error_calls` is a measurement, so it is present at zero. A key that
    appears only when non-zero cannot distinguish "none" from "not measured"."""
    run = tmp_path / "run"
    run.mkdir()
    _write_log(run / "call_logs" / "x.jsonl",
               [{"stage": "judge", "unit_id": "j",
                 "status": "accepted", "input_tokens": 10, "output_tokens": 2}])
    report = analyze_cost(run, model_rates={RATED: (0.0, 0.0, 0.0)})
    assert report.stages[0].to_dict()["error_calls"] == 0
    assert "errored" in to_markdown(report)


def test_abandoned_tokens_are_rendered_where_their_dollars_are_counted(tmp_path):
    """The timeout-abandoned prompts count in the stage total and the run
    total, and the rendered report names them as retry waste inside the columns
    that carry them, each priced exactly at its own row's miss rate."""
    run = tmp_path / "run"
    _write_log(
        run / "call_logs" / "counterpart.jsonl",
        [{"stage": "counterpart", "unit_id": "s1", "input_tokens": 1000,
          "output_tokens": 100, "network_attempts": 3, "network_timeout_attempts": 2}],
    )
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    (stage,) = report.stages
    assert stage.abandoned_input_tokens == 2000
    assert abs(stage.abandoned_usd - 2000 / 1e6 * 1.0) < 1e-12
    assert stage.to_dict()["abandoned_usd"] == 0.002
    md = to_markdown(report)
    assert "retry waste" in md
    assert "2,000 input tokens" in md
    assert "`simulated user` 2,000 tok ($0.0020)" in md


def test_the_payer_split_marks_our_side_metered_and_the_agents_turns_unmetered(tmp_path):
    """Our side is counted tokens at the rate we are billed. The agent's turns
    run on the operator's infrastructure: counted, never priced, and the report
    says so."""
    run = tmp_path / "run"
    run.mkdir()
    _write_log(
        run / "call_logs" / "x.jsonl",
        [{"stage": "agent", "unit_id": "a", "input_tokens": 1_000_000,
          "output_tokens": 0},
         {"stage": "judge", "unit_id": "j",
          "input_tokens": 1_000_000, "output_tokens": 0}],
    )
    payer = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)}).to_dict()["payer"]
    assert payer["evenwhen_side_basis"] == cost_figures.BASIS_METERED
    assert payer["agent_side_basis"] == cost_figures.METERING_UNMETERED
    assert payer["agent_side_turns"] == 1
    assert "the agent's turns" in payer["note"] and "agent_model_calls" in payer["note"]
    md = to_markdown(analyze_cost(run, model_rates={RATED: (0.0, 0.0, 0.0)}))
    assert "metered" in md and "1 agent turn on your infrastructure" in md
    assert "imputed" not in md.lower()


# --- `UNKNOWN`, not $0.00, when a role never reported usage ------------------------


def test_an_unmetered_role_reports_unknown_not_zero(tmp_path):
    """A provider that reports no usage leaves its calls without a usage field
    at all (core.call_log.CallRecord.to_dict() drops every None-valued key, so
    the field is simply absent) -- distinct from a call that genuinely used
    zero tokens, whose fields are present and valued 0. Conflating the two books
    such calls as a free $0.0000, which is how a run drains an account
    unnoticed.

    One role here is unmetered (no usage fields at all); the other is normally
    metered and prices for real. The report must tell them apart everywhere it
    renders a dollar figure.
    """
    run = tmp_path / "run"
    run.mkdir()
    _write_log(
        run / "call_logs" / "judge.jsonl",
        [{"stage": "judge", "unit_id": "e1:t0"}],  # no usage fields
    )
    _write_log(
        run / "call_logs" / "counterpart.jsonl",
        [{"stage": "counterpart", "unit_id": "e1:t0",
          "input_tokens": 1000, "output_tokens": 100, "model": "acme/judge-small"}],
    )
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    by = {s.stage: s for s in report.stages}
    judge = by["judge"]
    played = by["counterpart"]

    # The stage objects themselves know which side of the line they are on.
    assert judge.metering == cost_figures.METERING_UNMETERED
    assert played.metering == cost_figures.METERING_MEASURED
    assert judge.rendered_usd is None
    assert played.rendered_usd is not None and played.rendered_usd > 0

    # JSON: the stage row and the named list agree.
    d = report.to_dict()
    stage_dicts = {s["stage"]: s for s in d["stages"]}
    assert stage_dicts["judge"]["usd"] is None
    assert stage_dicts["judge"]["metering"] == "unmetered"
    assert stage_dicts["counterpart"]["usd"] == round(played.usd, 4)
    assert stage_dicts["counterpart"]["usd"] > 0
    assert d["payer"]["evenwhen_side_usd"] == round(report.evenwhen_side.usd, 4)
    assert d["unmetered_stages"] == ["judge"]

    # Markdown: the row reads `UNKNOWN`, and the page says why.
    md = to_markdown(report)
    judge_row = next(line for line in md.splitlines() if line.startswith("| judge"))
    assert "UNKNOWN" in judge_row
    assert "0.0000" not in judge_row
    assert "never reported usage" in md and "The spend isn't zero" in md


def test_a_genuine_zero_cost_call_still_renders_as_zero(tmp_path):
    """A call whose usage fields are present and valued 0 (a real, measured empty
    completion) is not unmetered -- it renders as an ordinary $0.0000, never
    `UNKNOWN`."""
    run = tmp_path / "run"
    run.mkdir()
    _write_log(
        run / "call_logs" / "x.jsonl",
        [{"stage": "counterpart", "unit_id": "e1:t0",
          "input_tokens": 0, "output_tokens": 0}],
    )
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    (stage,) = report.stages
    assert stage.metering == cost_figures.METERING_MEASURED
    assert stage.rendered_usd == 0.0
    d = report.to_dict()
    assert d["stages"][0]["usd"] == 0.0
    assert d["unmetered_stages"] == []
    md = to_markdown(report)
    assert "UNKNOWN" not in md


@pytest.mark.parametrize("usage", [
    {"total_tokens": 12},
    {"input_tokens": 10, "total_tokens": 12},
    {"output_tokens": 2, "total_tokens": 12},
    {"cache_hit_tokens": 3, "output_tokens": 2, "total_tokens": 12},
    {"cache_miss_tokens": 7, "output_tokens": 2, "total_tokens": 12},
    {"cache_hit_tokens": 3, "cache_miss_tokens": 7, "total_tokens": 12},
])
@pytest.mark.parametrize("metered_sibling", [False, True])
def test_reported_usage_without_a_priceable_split_refuses_instead_of_measured_zero(
    tmp_path, usage, metered_sibling,
):
    rows = [{"stage": "judge", "unit_id": "judge:partial",
             "model": "acme/judge-small", "status": "accepted", **usage}]
    if metered_sibling:
        rows.append({"stage": "judge", "unit_id": "judge:complete",
                     "model": "acme/judge-small", "status": "accepted",
                     "input_tokens": 20, "output_tokens": 2})
    _write_log(tmp_path / "call_logs" / "judge.jsonl", rows)
    with pytest.raises(ValueError, match="can't price reported usage.*judge.*judge:partial.*missing"):
        analyze_cost(tmp_path)


def test_every_call_erroring_stays_measured_at_zero_not_unmetered(tmp_path):
    """A stage where every call errored already has its own explanation ('priced at
    $0.00 ... no usage was reported' -- see the errored-calls test above); it must
    not also be reported as unmetered, which would say something different and less
    precise about the same rows."""
    run = tmp_path / "run"
    run.mkdir()
    errors = [
        call_log.call_record_error(
            stage="judge", unit_id=f"a:e{i}:r0", attempt=1,
            max_attempts=3, model="test-model", request=call_log.CallRequest("p"),
            reason="connection dropped").to_dict()
        for i in range(3)
    ]
    _write_log(run / "call_logs" / "x.jsonl", errors)
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    (stage,) = report.stages
    assert stage.calls == stage.error_calls == 3
    assert stage.metering == cost_figures.METERING_MEASURED
    assert stage.rendered_usd == 0.0
    assert report.unmetered_stages == ()


def test_every_published_rate_states_where_it_came_from(tmp_path):
    """Every rate the report publishes names where it came from — a curated
    model's as much as an override's; a model whose every call holds its
    provider's charge has no rate, and no provenance."""
    run = tmp_path / "run"
    run.mkdir()
    _write_log(
        run / "call_logs" / "x.jsonl",
        [{"stage": "judge", "unit_id": "j",
          "model": "acme/judge-small", "input_tokens": 10, "output_tokens": 2},
         {"stage": "judge", "unit_id": "m",
          "model": "mine", "input_tokens": 10, "output_tokens": 2},
         {"stage": "counterpart", "unit_id": "a", "model": "nobody-prices-this",
          "input_tokens": 10, "output_tokens": 2, "charge_usd": 0.01}],
    )
    report = analyze_cost(run, model_rates={"mine": (1.0, 0.1, 2.0)})
    prov = report.to_dict()["model_rate_provenance"]
    assert prov["acme/judge-small"] == cost_report_mod.RATE_BUILTIN
    assert prov["mine"] == cost_report_mod.RATE_OVERRIDE
    assert "nobody-prices-this" not in prov
    # No rate is printed without its provenance.
    assert set(report.to_dict()["model_rates_usd_per_1m_tokens"]) <= set(prov)


def test_the_figures_say_whether_they_are_a_runs_own(tmp_path):
    """A total with no scope beside it reads as the whole of what a run cost. A
    directory carrying call logs and no lineage is not a run, and the page says
    so."""
    run = tmp_path / "run"
    _write_log(run_artifacts.call_log(run, "judge"),
               [{"stage": "judge", "unit_id": "c:e:r0",
                 "input_tokens": 10, "output_tokens": 2}])
    report = analyze_cost(run, model_rates={RATED: (0.0, 0.0, 0.0)})
    assert report.to_dict()["has_lineage"] is False
    assert "It has no lineage.json" in to_markdown(report)

    lineage.record_run(out_dir=run)
    a_run = analyze_cost(run, model_rates={RATED: (0.0, 0.0, 0.0)})
    assert a_run.to_dict()["has_lineage"] is True
    assert "From this run's call logs" in to_markdown(a_run)


def test_the_agents_label_needs_no_rate(tmp_path):
    """The agent is a black box the run never bills: its call-log rows carry a
    label and no usage. A label is not a model to price, so the cost report —
    and everything that reads it, a grant's reconciliation included — needs no
    rate for it, and raises no alarm over what is unmetered by design."""
    run = tmp_path / "run"
    _write_log(run / "call_logs" / "agent.jsonl",
               [{"stage": "agent", "unit_id": "s1:agent:turn:0",
                 "model": "my/desk", "outcome": "ok", "latency_ms": 12.0}])
    _write_log(run / "call_logs" / "judge.jsonl",
               [{"stage": "judge", "unit_id": "c1:e1:r0",
                 "model": "acme/judge-small", "input_tokens": 1000, "output_tokens": 10}])
    report = analyze_cost(run)
    assert report.unmetered_stages == ()
    assert report.total.usd > 0
    assert "Unmetered:" not in to_markdown(report)


def test_a_turn_of_the_agents_is_never_priced_whatever_its_row_carries(tmp_path):
    """The agent's turns are counted and never priced: usage on their rows, and
    a rate for its label, change nothing."""
    run = tmp_path / "run"
    _write_log(run / "call_logs" / "agent.jsonl",
               [{"stage": "agent", "unit_id": "s1:agent:turn:0",
                 "model": "my/desk", "input_tokens": 500, "output_tokens": 50}])
    for report in (analyze_cost(run),
                   analyze_cost(run, model_rates={"my/desk": (1.0, 0.1, 2.0)})):
        (stage,) = report.stages
        assert (stage.calls, stage.usd, stage.rendered_usd) == (1, 0.0, None)
        assert stage.metering == cost_figures.METERING_UNMETERED
        assert report.unmetered_stages == ()


def test_the_agents_own_model_calls_are_priced_from_its_spans_beside_evenwhens(tmp_path):
    """The model calls the agent's spans record on the run's conversations are priced at the rate
    table, apart from Evenwhen's calls, and the run's model cost is the two together. A model
    named with OpenRouter's prefix, as a client library names it, is priced at OpenRouter's rate
    for it."""
    run = tmp_path / "run"
    _write_log(run / "call_logs" / "judge.jsonl",
               [{"stage": "judge", "unit_id": "c1:e1:r0", "input_tokens": 1_000_000,
                 "output_tokens": 0}])
    calls = [{"model": "openrouter/deepseek/deepseek-v4.1-flash", "input_tokens": 1_000_000,
              "output_tokens": 100_000}]
    (run / run_artifacts.EPISODES).write_text(json.dumps({"episode": "e1", "turns": [
        {"sender": "counterpart", "text": "Hi."},
        {"sender": "agent", "text": "Hello.", "model_calls": calls}]}) + "\n")
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    rate = BUILTIN_MODEL_RATES["deepseek/deepseek-v4.1-flash"]
    agent = rate[0] + 0.1 * rate[2]
    assert report.agent_model_calls["usd"] == pytest.approx(agent)
    assert report.run_usd == pytest.approx(1.0 + agent)
    d = report.to_dict()
    assert d["agent_model_calls"]["models"] == ["openrouter/deepseek/deepseek-v4.1-flash"]
    assert d["run_usd"] == report.run_usd and d["payer"]["evenwhen_side_usd"] == 1.0
    assert (f"**Model cost ${report.run_usd:.4f}**: Evenwhen's calls $1.0000"
            in to_markdown(report))


def test_an_agent_model_no_rate_prices_leaves_the_runs_model_cost_unknown(tmp_path):
    run = tmp_path / "run"
    _write_log(run / "call_logs" / "judge.jsonl",
               [{"stage": "judge", "unit_id": "c1:e1:r0", "input_tokens": 1000,
                 "output_tokens": 0}])
    (run / run_artifacts.EPISODES).write_text(json.dumps({"episode": "e1", "turns": [
        {"sender": "agent", "text": "Hello.", "model_calls": [
            {"model": "my/own-model", "input_tokens": 10, "output_tokens": 1}]}]}) + "\n")
    report = analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)})
    assert (report.agent_model_calls["usd"], report.agent_model_calls["why"]) == (
        None, "no rate for my/own-model")
    assert report.run_usd is None
    assert "**Model cost not known**" in to_markdown(report)
    assert "not priced: no rate for my/own-model" in to_markdown(report)


def test_a_replaced_pass_is_priced_where_its_logs_were_carried_to(tmp_path):
    # A pass paid and was then replaced: its logs were carried out whole, so the
    # spend reader prices them under their own name and the health reader never
    # sees them.
    from evenwhen.core.call_log import CallLog, CallRecord

    root = tmp_path / "runs"
    (root / "2026-01-01_baseline").mkdir(parents=True)
    log = CallLog(run_artifacts.call_log(root / "2026-01-01_baseline.replaced1",
                                         "judge"))
    log.record(CallRecord(stage="judge", unit_id="c1|e1",
                          attempt=1, max_attempts=3, status="accepted",
                          model="acme/judge-small", input_tokens=1_000_000, output_tokens=0))

    report = analyze_cost(root, model_rates={"acme/judge-small": (0.20, 0.02, 0.90)})
    by = {s.stage: s for s in report.stages}
    assert list(by) == ["judge" + cost_figures.REPLACED_PASS_SUFFIX]
    assert abs(report.evenwhen_side.usd - 0.20) < 1e-9
    assert abs(report.replaced_passes.usd - 0.20) < 1e-9
    assert "judge" not in call_health.discover_call_records(root)


# -- the provider's charge ---------------------------------------------------------

LUNA = "acme/judge-small"


def test_a_call_holding_its_providers_charge_is_billed_at_it_and_the_rest_from_the_table(
        tmp_path):
    """The bill reads the provider's own charge where the call's log holds one,
    and the rate table's figure where it does not, and says which is which."""
    from evenwhen.core.model_rates import BUILTIN_MODEL_RATES, price_call

    run = tmp_path / "run"
    _write_log(run / "call_logs" / "judge.jsonl", [
        {"stage": "judge", "unit_id": "j1", "model": LUNA, "input_tokens": 1_000,
         "output_tokens": 100, "charge_usd": 0.0004},
        {"stage": "judge", "unit_id": "j2", "model": LUNA, "input_tokens": 1_000,
         "output_tokens": 100}])
    report = analyze_cost(run)
    tabled = price_call(BUILTIN_MODEL_RATES[LUNA], 1_000, 0, 100)
    (stage,) = report.stages
    assert stage.usd == pytest.approx(0.0004 + tabled)
    assert stage.to_dict()["billed_from"] == {
        "provider_charge": {"calls": 1, "usd": 0.0004},
        "rate_table": {"calls": 1, "usd": round(tabled, 6)}}
    assert "billed at the provider's charge: $0.0004 over 1 call" in (
        to_markdown(report))


def test_an_unitemized_charge_is_counted_as_recorded_and_named(tmp_path):
    """A record that states its charge without the parts cannot say whether
    the charge holds the upstream's cost twice, so it is counted as recorded,
    named apart as unitemized, and never read as evidence of the rate. A
    schema the readers do not read is still refused."""
    run = tmp_path / "run"
    log = run / "call_logs" / "judge.jsonl"
    log.parent.mkdir(parents=True)
    rows = [
        {"schema": contracts.UNITEMIZED_CALL_RECORD_SCHEMA, "stage": "judge", "unit_id": "j1",
         "model": LUNA, "input_tokens": 1_000, "output_tokens": 100, "charge_usd": 0.0008},
        {"schema": contracts.CALL_RECORD_SCHEMA, "stage": "judge", "unit_id": "j2",
         "model": LUNA, "input_tokens": 1_000, "output_tokens": 100, "charge_usd": 0.0004}]
    log.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    report = analyze_cost(run)
    ours = report.evenwhen_side
    assert ours.usd == pytest.approx(0.0012)
    assert ours.billed_from()["provider_charge"] == {"calls": 2, "usd": 0.0012}
    assert report.to_dict()["payer"]["evenwhen_side_unitemized_charge"] == {
        "calls": 1, "usd": 0.0008}
    assert report.charge_vs_rate_table[LUNA]["calls"] == 1
    assert "$0.0008 over 1 call is unitemized" in to_markdown(report)

    log.write_text(json.dumps({**rows[0], "schema": "evenwhen.call_record.v4"}) + "\n",
                   encoding="utf-8")
    with pytest.raises(ValueError, match="evenwhen.call_record.v4"):
        analyze_cost(run)


def test_a_model_whose_every_call_holds_a_charge_needs_no_rate(tmp_path):
    run = tmp_path / "run"
    _write_log(run / "call_logs" / "judge.jsonl", [
        {"stage": "judge", "unit_id": "j1", "model": "acme/unpriced", "input_tokens": 1_000,
         "output_tokens": 100, "charge_usd": 0.25}])
    report = analyze_cost(run)
    assert report.evenwhen_side.usd == pytest.approx(0.25)
    assert report.charge_vs_rate_table == {}


def test_the_charge_is_set_beside_the_table_per_model_so_a_wrong_rate_shows(tmp_path):
    """Each model's charged calls against what the rate table bills the same
    calls: a table at four times the charge reads a ratio of a quarter."""
    from evenwhen.core.model_rates import BUILTIN_MODEL_RATES, price_call

    rows = [{"stage": "judge", "unit_id": f"j{n}", "model": LUNA, "input_tokens": 10_000,
             "cache_hit_tokens": 6_000, "cache_miss_tokens": 4_000, "cache_write_tokens": 4_000,
             "output_tokens": 200} for n in range(3)]
    tabled = price_call(BUILTIN_MODEL_RATES[LUNA], 0, 6_000, 200, 4_000)
    for row in rows:
        row["charge_usd"] = tabled / 4
    run = tmp_path / "run"
    _write_log(run / "call_logs" / "judge.jsonl", rows)
    report = analyze_cost(run)
    check = report.charge_vs_rate_table[LUNA]
    assert (check["calls"], check["ratio"]) == (3, 0.25)
    assert check["rate_table_usd"] == pytest.approx(3 * tabled, abs=1e-6)
    assert report.to_dict()["charge_vs_rate_table"] == report.charge_vs_rate_table
    assert "| acme/judge-small |" in to_markdown(report)


def test_bw_cost_prints_the_refusal_of_a_model_no_rate_prices_and_nothing_else(
        tmp_path, capsys, monkeypatch):
    from lab_command import main

    monkeypatch.delenv("EVENWHEN_DEBUG", raising=False)
    run = tmp_path / "run"
    _write_log(run / "call_logs" / "judge.jsonl", [
        {"stage": "judge", "unit_id": "j1", "model": "some-unpriced-model",
         "input_tokens": 1000, "output_tokens": 0}])
    assert main(["cost", str(run)]) == 1
    said = capsys.readouterr().err
    assert said.startswith("error: no rate for some-unpriced-model: pass cost --rate")
    assert "UnpricedModelError" not in said and "EVENWHEN_DEBUG" not in said


def test_an_error_python_raises_is_printed_with_its_class_and_the_debug_hint(
        tmp_path, capsys, monkeypatch):
    from evenwhen.cli import main as main_module

    def broken(args):
        int("not a number")

    monkeypatch.delenv("EVENWHEN_DEBUG", raising=False)
    parser = main_module.build_parser
    monkeypatch.setattr(main_module, "build_parser",
                        lambda *given: _with_func(parser(*given), broken))
    assert main_module.main(["cost", str(tmp_path)]) == 1
    said = capsys.readouterr().err
    assert said.startswith("error: ValueError: invalid literal for int()")
    assert "EVENWHEN_DEBUG=1" in said


def _with_func(parser, func):
    """``parser`` with its ``cost`` command dispatching to ``func``."""
    import argparse
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            action.choices["cost"].set_defaults(func=func)
    return parser


def test_bw_cost_prints_the_ratio_per_model(tmp_path, capsys):
    from lab_command import main

    run = tmp_path / "run"
    _write_log(run / "call_logs" / "judge.jsonl", [
        {"stage": "judge", "unit_id": "j1", "model": LUNA, "input_tokens": 1_000_000,
         "output_tokens": 0, "charge_usd": 0.2}])
    main(["cost", str(run)])
    printed = json.loads(capsys.readouterr().out)
    assert printed["charge_vs_rate_table"][LUNA]["ratio"] == pytest.approx(
        0.2 / BUILTIN_MODEL_RATES[LUNA][0], abs=1e-3)
    assert printed["billed_from"]["provider_charge"] == {"calls": 1, "usd": 0.2}


def test_the_tokens_a_call_wrote_to_the_cache_are_billed_at_the_write_rate(tmp_path):
    """Of the prompt the cache did not serve, the tokens written to it bill at
    the rate's cache write; a rate without one bills them at the input rate."""
    run = tmp_path / "run"
    _write_log(run / "call_logs" / "judge.jsonl", [
        {"stage": "judge", "unit_id": "j1", "model": "m", "input_tokens": 1_000_000,
         "cache_hit_tokens": 0, "cache_miss_tokens": 1_000_000,
         "cache_write_tokens": 400_000, "output_tokens": 0}])
    assert analyze_cost(run, model_rates={"m": (1.0, 0.1, 2.0, 1.25)}).total.usd == (
        pytest.approx(0.6 + 0.4 * 1.25))
    assert analyze_cost(run, model_rates={"m": (1.0, 0.1, 2.0)}).total.usd == pytest.approx(1.0)


def test_a_charged_calls_input_parts_are_parts_of_its_charge(tmp_path):
    """The per-stage miss and hit figures of a call billed at its charge are
    taken at the share of the table's figure it was charged, so they stay
    parts of what it billed."""
    run = tmp_path / "run"
    _write_log(run / "call_logs" / "judge.jsonl", [
        {"stage": "judge", "unit_id": "j1", "model": "m", "input_tokens": 1_000_000,
         "cache_hit_tokens": 0, "cache_miss_tokens": 1_000_000, "output_tokens": 0,
         "charge_usd": 0.25}])
    (stage,) = analyze_cost(run, model_rates={"m": (1.0, 0.1, 2.0)}).stages
    assert (stage.usd, stage.miss_usd, stage.hit_usd) == (0.25, 0.25, 0.0)


def test_cost_of_a_forced_run_counts_the_passes_it_replaced(tmp_path):
    """A forced run carries the replaced pass's call logs out beside the run.
    `cost <run>` prices them as the run's replaced passes; the grant's
    measure of the run is the live run's alone."""
    from evenwhen.cli.printed import PRINTED
    from evenwhen.core.call_log import CallLog, CallRecord
    from evenwhen.core.data import prepare_out_dir
    from evenwhen.jobs import grant_gate
    from lab_command import main

    def judged(run, unit):
        CallLog(run_artifacts.call_log(run, "judge"), truncate=False).record(CallRecord(
            stage="judge", unit_id=unit, attempt=1, max_attempts=1, status="accepted",
            model=LUNA, input_tokens=1_000_000, output_tokens=0, charge_usd=0.1))

    run = tmp_path / "pkg" / "run1"
    lineage.record_run(out_dir=run)
    judged(run, "a")
    prepare_out_dir(run, force=True, observer=PRINTED)
    lineage.record_run(out_dir=run)
    judged(run, "b")

    main(["cost", str(run)])
    written = json.loads((run / run_artifacts.COSTS).read_text(encoding="utf-8"))
    assert written["payer"]["evenwhen_side_calls"] == 2
    assert written["payer"]["replaced_passes_calls"] == 1
    assert written["payer"]["evenwhen_side_usd"] == pytest.approx(0.2)
    assert grant_gate._measured(run.resolve()) == (pytest.approx(0.1), 0.0)


def test_rates_from_the_operators_rate_card_are_named_as_overrides(tmp_path, monkeypatch):
    """A rate the operator's declared rate card sets is no curated or library
    rate, and the report says which it is."""
    from evenwhen.core.model_rates import MODEL_RATES_ENV

    run = tmp_path / "run"
    _write_log(run_artifacts.call_log(run, "judge"), [
        {"stage": "judge", "unit_id": "a", "model": LUNA, "input_tokens": 1_000_000,
         "output_tokens": 0},
        {"stage": "judge", "unit_id": "b", "model": "acme/custom-1",
         "input_tokens": 1_000_000, "output_tokens": 0}])
    monkeypatch.setenv(MODEL_RATES_ENV, f"{LUNA}=9,9,9;acme/custom-1=2,2,2")
    report = analyze_cost(run)
    assert report.evenwhen_side.usd == pytest.approx(11.0)
    provenance = report.to_dict()["model_rate_provenance"]
    assert provenance[LUNA] == provenance["acme/custom-1"] == cost_report_mod.RATE_OVERRIDE


def test_a_row_stating_a_charge_without_tokens_is_billed_at_its_charge(tmp_path):
    run = tmp_path / "run"
    _write_log(run_artifacts.call_log(run, "judge"), [
        {"stage": "judge", "unit_id": "a", "model": LUNA, "input_tokens": 1_000_000,
         "output_tokens": 0},
        {"stage": "judge", "unit_id": "b", "model": LUNA, "charge_usd": 0.5}])
    _write_log(run_artifacts.call_log(run, "counterpart"), [
        {"stage": "counterpart", "unit_id": "c", "model": "nobody-prices-this",
         "charge_usd": 0.25}])
    report = analyze_cost(run)
    by = {stage.stage: stage for stage in report.stages}
    assert by["judge"].usd == pytest.approx(BUILTIN_MODEL_RATES[LUNA][0] + 0.5)
    assert by["judge"].billed_from()["provider_charge"] == {"calls": 1, "usd": 0.5}
    assert (by["counterpart"].metering, by["counterpart"].rendered_usd) == (
        cost_figures.METERING_MEASURED, 0.25)
    assert report.charge_vs_rate_table == {}


def test_the_page_states_each_models_rate(tmp_path):
    run = tmp_path / "run"
    _write_log(run_artifacts.call_log(run, "judge"), [
        {"stage": "judge", "unit_id": "a", "input_tokens": 10, "output_tokens": 2}])
    page = to_markdown(analyze_cost(run, model_rates={RATED: (1.0, 0.1, 2.0)}))
    assert "$None" not in page
    assert f"{RATED} (in $1.0/out $2.0, override)" in page


def test_each_failed_call_a_log_holds_is_billed_as_its_run_and_calibration_bill_it(tmp_path):
    """A rejected call with the usage it reported, an error whose attempts
    all timed out and reported none, and a call stating its charge alone:
    `cost` and the per-call bill the report and calibration use agree."""
    from evenwhen.core import model_rates

    rows = [
        {"stage": "judge", "unit_id": "a", "model": LUNA, "status": "accepted",
         "input_tokens": 1_000_000, "output_tokens": 0},
        {"stage": "judge", "unit_id": "b", "model": LUNA, "status": "rejected",
         "input_tokens": 1_000_000, "output_tokens": 0, "network_timeout_attempts": 1},
        {"stage": "judge", "unit_id": "c", "model": LUNA, "status": "error",
         "network_attempts": 3, "network_timeout_attempts": 3},
        {"stage": "judge", "unit_id": "d", "model": "nobody-prices-this", "status": "error",
         "network_attempts": 3, "network_timeout_attempts": 3},
        {"stage": "judge", "unit_id": "e", "model": "nobody-prices-this", "charge_usd": 0.25}]
    run = tmp_path / "run"
    _write_log(run_artifacts.call_log(run, "judge"), rows)
    report = analyze_cost(run)
    per_call = [model_rates.call_usd(row, model_rates.resolve_model_rates()
                                     .get(row["model"])) for row in rows]
    assert None not in per_call
    assert report.evenwhen_side.usd == pytest.approx(sum(per_call))
    assert report.evenwhen_side.usd == pytest.approx(3 * BUILTIN_MODEL_RATES[LUNA][0] + 0.25)
