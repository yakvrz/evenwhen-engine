from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from evenwhen.core.call_log import LazyCallLog
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import (
    CALL_HEALTH_REPORT_SCHEMA,
    CALL_RECORD_SCHEMA,
    COUNTERPART_STAGE,
    OUTCOME_CALL_RECORD_SCHEMA,
)
from evenwhen.core.data import write_jsonl
from evenwhen.evaluation.logged_provider import LoggedProvider
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.call_health import (
    STATUS_FAIL,
    STATUS_OK,
    STATUS_WARN,
    analyze_component,
    analyze_run,
    discover_call_records,
    discover_replaced_records,
    write_call_health_artifacts,
)


def _log(run, role):
    """Where one role's calls live under a run."""
    return run_artifacts.call_log(run, role)


def _call_row(stage="s", unit_id="u1", attempt=1, max_attempts=3, status="accepted", **extra):
    row = {
        "schema": CALL_RECORD_SCHEMA,
        "stage": stage,
        "unit_id": unit_id,
        "attempt": attempt,
        "max_attempts": max_attempts,
        "status": status,
    }
    row.update(extra)
    return row


def _metric(component, name):
    return next(m for m in component.metrics if m.name == name)


class AnalyzeComponentTest(unittest.TestCase):
    def test_clean_component_is_all_ok(self):
        rows = [
            _call_row(unit_id=f"u{i}", status="accepted", finish_reason="stop", output_chars=120, latency_ms=100.0)
            for i in range(10)
        ]
        component = analyze_component(COUNTERPART_STAGE, rows)
        self.assertEqual(component.status, STATUS_OK)
        self.assertEqual(component.units_total, 10)
        self.assertEqual(component.attempts_total, 10)
        self.assertEqual(_metric(component, "retry_rate").value, 0.0)
        self.assertEqual(_metric(component, "rejection_rate").value, 0.0)

    def test_retry_then_accept_counts_as_retried_unit_not_exhausted(self):
        rows = [
            _call_row(unit_id="u1", attempt=1, status="rejected", reason="bad json",
                    output_chars=10, prompt_sha256="same-prompt"),
            _call_row(unit_id="u1", attempt=2, status="accepted", output_chars=80,
                    prompt_sha256="same-prompt"),
        ]
        component = analyze_component("s", rows)
        self.assertEqual(_metric(component, "retry_rate").value, 1.0)
        self.assertEqual(_metric(component, "cap_exhaustion_rate").value, 0.0)
        # one rejected of two attempts
        self.assertEqual(_metric(component, "rejection_rate").value, 0.5)
        self.assertEqual(component.extras["attempt_histogram"], {"2": 1})

    def test_distinct_prompts_on_one_work_item_are_not_retries(self):
        rows = [
            _call_row(unit_id="message-1", attempt=1, status="accepted",
                    prompt_sha256="one-question"),
            _call_row(unit_id="message-1", attempt=1, status="accepted",
                    prompt_sha256="another-question"),
        ]

        component = analyze_component("s", rows)

        self.assertEqual(component.units_total, 2)
        self.assertEqual(component.attempts_total, 2)
        self.assertEqual(_metric(component, "retry_rate").value, 0.0)
        self.assertEqual(component.extras["attempt_histogram"], {"1": 2})

    def test_all_attempts_rejected_marks_unit_exhausted(self):
        rows = [
            _call_row(unit_id="u1", attempt=1, status="rejected", reason="score out of range"),
            _call_row(unit_id="u1", attempt=2, status="rejected", reason="score out of range"),
            _call_row(unit_id="u1", attempt=3, status="rejected", reason="score out of range"),
        ]
        component = analyze_component("judge", rows)
        exhaustion = _metric(component, "cap_exhaustion_rate")
        self.assertEqual(exhaustion.value, 1.0)
        self.assertEqual(exhaustion.status, STATUS_FAIL)
        self.assertEqual(component.status, STATUS_FAIL)
        self.assertEqual(component.extras["rejection_reasons"], {"score out of range": 3})

    def test_rejection_rate_thresholds_warn_and_fail(self):
        # 1 rejected of 50 attempts = 0.02 -> warn
        warn_rows = [_call_row(unit_id=f"u{i}", status="accepted") for i in range(49)]
        warn_rows += [_call_row(unit_id="r1", status="rejected", reason="x")]
        self.assertEqual(_metric(analyze_component("s", warn_rows), "rejection_rate").status, STATUS_WARN)

        # 5 rejected of 100 = 0.05 -> fail
        fail_rows = [_call_row(unit_id=f"u{i}", status="accepted") for i in range(95)]
        fail_rows += [_call_row(unit_id=f"r{i}", status="rejected", reason="x") for i in range(5)]
        self.assertEqual(_metric(analyze_component("s", fail_rows), "rejection_rate").status, STATUS_FAIL)

    def test_a_row_that_names_its_status_outcome_is_read_by_it(self):
        rows = [_call_row(unit_id=f"u{i}", status="accepted") for i in range(19)]
        older = _call_row(unit_id="provider_error", schema=OUTCOME_CALL_RECORD_SCHEMA,
                          worker="ThreadPoolExecutor-0_1", reason="RuntimeError: empty content")
        del older["status"]
        older["outcome"] = "error"
        component = analyze_component("s", [*rows, older])
        self.assertEqual(_metric(component, "provider_error_rate").value, 0.05)

    def test_provider_error_rate_fails_and_records_reasons(self):
        rows = [_call_row(unit_id=f"u{i}", status="accepted") for i in range(19)]
        rows.append(_call_row(unit_id="provider_error", status="error", reason="RuntimeError: empty content"))

        component = analyze_component("s", rows)
        error = _metric(component, "provider_error_rate")

        self.assertEqual(error.value, 0.05)
        self.assertEqual(error.status, STATUS_FAIL)
        self.assertEqual(component.status, STATUS_FAIL)
        self.assertEqual(component.extras["provider_error_reasons"], {"RuntimeError: empty content": 1})

    def test_a_refusal_names_the_model_whose_log_it_reads(self):
        with self.assertRaisesRegex(
                ValueError, "the call log of the judge has a row with no string 'unit_id'"):
            analyze_component("judge", [_call_row(stage="judge", unit_id="")])
        with self.assertRaisesRegex(
                ValueError, "the call log of the simulated user's model has no rows to "
                            "analyze"):
            analyze_component(COUNTERPART_STAGE, [])

    def test_the_truncation_fix_names_the_model_whose_max_tokens_to_raise(self):
        rows = [_call_row(unit_id=f"u{i}", finish_reason="length") for i in range(2)]
        fix = _metric(analyze_component(COUNTERPART_STAGE, rows), "truncation_rate").fix
        self.assertEqual(fix, "raise the max_tokens of the simulated user's model or split "
                              "the work item into smaller calls")

    def test_truncation_rate_uses_finish_reason_length(self):
        rows = [_call_row(unit_id=f"u{i}", finish_reason="stop", output_chars=50) for i in range(8)]
        rows += [_call_row(unit_id=f"t{i}", finish_reason="length", output_chars=4000) for i in range(2)]
        truncation = _metric(analyze_component("s", rows), "truncation_rate")
        self.assertAlmostEqual(truncation.value, 0.2)
        self.assertEqual(truncation.status, STATUS_FAIL)

    def test_truncation_metric_neutral_without_finish_reason(self):
        rows = [_call_row(unit_id=f"u{i}", output_chars=50) for i in range(5)]
        truncation = _metric(analyze_component("s", rows), "truncation_rate")
        self.assertEqual(truncation.value, 0.0)
        self.assertEqual(truncation.status, STATUS_OK)
        self.assertIn("no finish_reason", truncation.detail)

    def test_empty_output_any_occurrence_warns(self):
        # 1/40 = 0.025 -> below the 0.05 fail threshold but >0 so it warns.
        rows = [_call_row(unit_id=f"u{i}", output_chars=50) for i in range(39)]
        rows.append(_call_row(unit_id="e", output_chars=0))
        empty = _metric(analyze_component("s", rows), "empty_output_rate")
        self.assertEqual(empty.status, STATUS_WARN)

    def test_empty_output_above_fail_threshold_fails(self):
        rows = [_call_row(unit_id=f"u{i}", output_chars=50) for i in range(9)]
        rows.append(_call_row(unit_id="e", output_chars=0))  # 1/10 = 0.10 >= 0.05
        empty = _metric(analyze_component("s", rows), "empty_output_rate")
        self.assertEqual(empty.status, STATUS_FAIL)

    def test_network_retry_rate(self):
        rows = [_call_row(unit_id=f"u{i}", network_attempts=1) for i in range(8)]
        rows += [_call_row(unit_id=f"n{i}", network_attempts=3) for i in range(2)]
        network = _metric(analyze_component("s", rows), "network_retry_rate")
        self.assertAlmostEqual(network.value, 0.2)
        self.assertEqual(network.status, STATUS_WARN)

    def test_latency_tail_ratio(self):
        rows = [_call_row(unit_id=f"u{i}", latency_ms=100.0) for i in range(19)]
        rows.append(_call_row(unit_id="slow", latency_ms=1000.0))
        component = analyze_component("s", rows)
        latency = _metric(component, "latency_tail")
        self.assertIsNotNone(latency.value)
        self.assertGreater(latency.value, 1.0)
        self.assertIn("p50", component.extras["latency_ms"])
        self.assertIn("p95", component.extras["latency_ms"])

    def test_no_rows_raises(self):
        with self.assertRaises(ValueError):
            analyze_component("s", [])


class DiscoverAndRunTest(unittest.TestCase):
    def test_discover_groups_by_role_across_runs(self):
        # Rows are grouped by role (the row's own `stage`), never by the log's
        # filename: the second judge log is named otherwise and still joins the first.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_jsonl(_log(root / "plans", COUNTERPART_STAGE),
                        [_call_row(stage=COUNTERPART_STAGE, unit_id="g1")])
            write_jsonl(_log(root / "eval", "judge"), [_call_row(stage="judge", unit_id="d1")])
            write_jsonl(_log(root / "eval2", "judge_again"),
                        [_call_row(stage="judge", unit_id="d2")])
            grouped = discover_call_records(root)
        self.assertEqual(set(grouped), {COUNTERPART_STAGE, "judge"})
        self.assertEqual(len(grouped["judge"]), 2)

    def test_discover_scopes_unit_ids_by_call_log_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_jsonl(_log(root / "run_001", "judge"), [_call_row(stage="judge", unit_id="same")])
            write_jsonl(_log(root / "run_002", "judge"), [_call_row(stage="judge", unit_id="same")])
            report = analyze_run(root)

        component = report.components[0]
        self.assertEqual(component.units_total, 2)
        self.assertEqual(component.attempts_total, 2)
        self.assertEqual(_metric(component, "retry_rate").value, 0.0)

    def test_discover_leaves_a_replaced_pass_out_of_the_live_run(self):
        """A pass that paid and was then replaced does not drive the live run's
        health. Its logs are carried out whole to a
        ``<run>.replaced<n>`` directory beside the run, which is what the walk
        reads them as."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "2026-01-01_baseline"
            write_jsonl(_log(run, "judge"),
                        [_call_row(stage="judge", unit_id=f"u{i}", status="accepted") for i in range(10)])
            # The replaced pass: all rejected — merged in, it would flip health to `STATUS_FAIL`.
            write_jsonl(_log(root / "2026-01-01_baseline.replaced1", "judge"),
                        [_call_row(stage="judge", unit_id=f"r{i}", status="rejected", reason="x")
                         for i in range(10)])
            # Both passes are physically on disk.
            self.assertEqual(len(list(root.rglob("call_logs/*.jsonl"))), 2)
            live = discover_call_records(root)
            replaced = discover_replaced_records(root)
            report = analyze_run(root)

        self.assertEqual(len(live["judge"]), 10)
        self.assertEqual(len(replaced["judge"]), 10)
        self.assertEqual(report.status, STATUS_OK)

    def test_a_run_whose_name_only_holds_replaced_is_a_live_run(self):
        """Only ``<run>.replaced<n>`` beside ``<run>`` is a replaced pass: a run
        named ``baseline.replaced-prompt``, or ``other.replaced2`` with no run
        ``other`` beside it, is live, and what it spent is the run's."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("baseline.replaced-prompt", "other.replaced2"):
                write_jsonl(_log(root / name, "judge"),
                            [_call_row(stage="judge", unit_id=f"{name}{i}") for i in range(3)])
            live = discover_call_records(root)
            replaced = discover_replaced_records(root)
        self.assertEqual(len(live["judge"]), 6)
        self.assertEqual(replaced, {})

    def test_every_log_a_run_holds_is_one_directory_deep_under_call_logs(self):
        """A run keeps every call log in one place, so the walk needs no filename
        convention: a jsonl anywhere else under the run is not a call log."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "2026-01-01_baseline"
            write_jsonl(_log(run, "test"),
                        [_call_row(stage="test", unit_id="live", status="accepted")])
            write_jsonl(run / "conversations" / "rows.jsonl", [{"not": "a call"}])
            scoped = discover_call_records(root)
        self.assertEqual(set(scoped), {"test"})
        self.assertEqual(len(scoped["test"]), 1)
        self.assertIn(":live", scoped["test"][0]["unit_id"])

    def test_empty_call_log_produces_no_component(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # a log created and never written
            write_jsonl(_log(root, COUNTERPART_STAGE), [])
            report = analyze_run(root)
        self.assertEqual(report.components, ())
        self.assertEqual(report.status, STATUS_OK)

    def test_analyze_run_rolls_up_worst_component(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_jsonl(
                _log(root, COUNTERPART_STAGE),
                [_call_row(stage=COUNTERPART_STAGE, unit_id=f"c{i}", status="accepted")
                 for i in range(5)],
            )
            write_jsonl(
                _log(root, "judge"),
                [_call_row(stage="judge", unit_id="d1", attempt=a, status="rejected", reason="bad") for a in (1, 2, 3)],
            )
            report = analyze_run(root)
        self.assertEqual(report.status, STATUS_FAIL)  # judge exhausted
        statuses = {c.stage: c.status for c in report.components}
        self.assertEqual(statuses[COUNTERPART_STAGE], STATUS_OK)
        self.assertEqual(statuses["judge"], STATUS_FAIL)

    def test_write_artifacts_emits_json_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_jsonl(
                _log(root, COUNTERPART_STAGE),
                [_call_row(stage=COUNTERPART_STAGE, unit_id=f"c{i}") for i in range(3)],
            )
            report = analyze_run(root)
            written = write_call_health_artifacts(report, root)
            data = json.loads(Path(written["health_json"]).read_text(encoding="utf-8"))
            md = Path(written["health_md"]).read_text(encoding="utf-8")
        self.assertEqual(data["schema"], CALL_HEALTH_REPORT_SCHEMA)
        self.assertEqual(data["stage_count"], 1)
        self.assertIn("Call health", md)
        self.assertIn("simulated user", md)

    def test_markdown_handles_no_components(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = analyze_run(tmp)
            md = report.to_markdown()
        self.assertIn("No call logs found", md)


class DiscoverReplacedTests(unittest.TestCase):
    def test_a_replaced_pass_is_a_separate_door_health_never_opens(self):
        """A pass that paid and was then replaced is spend, not health: the health
        reader scopes to the live run and never sees it; the spend reader gets
        every carried-out log, grouped by role, unit ids scoped by log path
        exactly as the live rows are."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "2026-01-01_baseline"
            write_jsonl(_log(run, "judge"),
                        [_call_row(stage="judge", unit_id="u1", status="accepted")])
            write_jsonl(_log(root / "2026-01-01_baseline.replaced1", "judge"),
                        [_call_row(stage="judge", unit_id=f"d{i}", status="rejected", reason="x")
                         for i in range(3)])
            write_jsonl(_log(root / "2026-01-01_baseline.replaced2", COUNTERPART_STAGE),
                        [_call_row(stage=COUNTERPART_STAGE, unit_id="d10", status="rejected",
                                   reason="x")])
            live = discover_call_records(root)
            replaced = discover_replaced_records(root)
            self.assertEqual(len(live["judge"]), 1)
            self.assertNotIn(COUNTERPART_STAGE, live)
            self.assertEqual(len(replaced["judge"]), 3)
            self.assertTrue(all(
                r["unit_id"].startswith("2026-01-01_baseline.replaced1/")
                for r in replaced["judge"]))
            self.assertEqual([r["unit_id"] for r in replaced[COUNTERPART_STAGE]],
                             [f"2026-01-01_baseline.replaced2/call_logs/{COUNTERPART_STAGE}.jsonl:d10"])
            self.assertEqual(analyze_run(root).status, STATUS_OK)


def test_judging_passes_over_one_log_number_their_calls_on_so_none_reads_as_a_retry(tmp_path):
    """Two passes ask the same pages in the same order, each appending to the
    judge's log: each call is a work item of its own, retried by none."""
    class Judge:
        def __init__(self, model):
            self.model = model

        def complete_with_metadata(self, prompt, **_sent):
            return ProviderCompletion(output="ok", model=self.model, input_tokens=10,
                                      output_tokens=2)

    run = tmp_path / "run"
    for model in ("judge-a", "judge-b"):
        judge = LoggedProvider(Judge(model), log=LazyCallLog(_log(run, "judge")),
                               stage="judge", template_version="v")
        for page in ("prompt A", "prompt B", "prompt C"):
            judge.complete_with_metadata(page, system="the system message", schema={})
    rows = [json.loads(line) for line in _log(run, "judge").read_text().splitlines()]
    assert [row["unit_id"] for row in rows] == [f"judge_{n:04d}" for n in range(1, 7)]
    [judging] = analyze_run(run).components
    retries = {metric.name: metric for metric in judging.metrics}["retry_rate"]
    assert (judging.units_total, retries.value, retries.status) == (6, 0, STATUS_OK)


if __name__ == "__main__":
    unittest.main()
