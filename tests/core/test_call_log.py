from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from evenwhen.core.call_log import (
    MEASURED_CALL_RECORD_SCHEMAS,
    CallLog,
    CallRecord,
    CallRequest,
    LazyCallLog,
    call_record,
    call_record_error,
)
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import (
    AGENT_STAGE,
    CALL_RECORD_SCHEMA,
    COUNTERPART_STAGE,
    NO_AUDIO_CALL_RECORD_SCHEMA,
    OUTCOME_CALL_RECORD_SCHEMA,
    READABLE_CALL_RECORD_SCHEMAS,
    STATUS_ACCEPTED,
    STATUS_ERROR,
    STATUS_REJECTED,
    UNITEMIZED_CALL_RECORD_SCHEMA,
    UNPREFIXED_CALL_RECORD_SCHEMA,
)
from evenwhen.core.json_contracts import sha256_text
from evenwhen.runs.evidence import status_of


class CallRecordTest(unittest.TestCase):
    def test_to_dict_drops_none_fields(self) -> None:
        row = CallRecord(
            stage=COUNTERPART_STAGE,
            unit_id="clause_1",
            attempt=1,
            max_attempts=3,
            status=STATUS_ACCEPTED,
            output_chars=42,
        )
        data = row.to_dict()
        self.assertEqual(data["stage"], COUNTERPART_STAGE)
        self.assertEqual(data["output_chars"], 42)
        self.assertNotIn("reason", data)
        self.assertNotIn("input_tokens", data)

    def test_the_stage_says_whose_turn_a_call_made(self) -> None:
        completion = ProviderCompletion(output="hi", model="m")
        played = call_record(stage=COUNTERPART_STAGE, unit_id="s1:counterpart:turn:1",
                             attempt=1, max_attempts=1, status=STATUS_ACCEPTED,
                             request=CallRequest("p"),
                             completion=completion)
        self.assertEqual(played.to_dict()["stage"], "counterpart")
        failed = call_record_error(stage=AGENT_STAGE, unit_id="s1:agent:turn:2", attempt=1,
                                   max_attempts=1, model="desk-v1", request=CallRequest("p"),
                                   reason="boom")
        self.assertEqual(failed.to_dict()["stage"], "agent")

    def test_rejects_unknown_outcome(self) -> None:
        with self.assertRaises(ValueError):
            CallRecord(stage="s", unit_id="u", attempt=1, max_attempts=3, status="exploded")

    def test_rejects_attempt_above_max(self) -> None:
        with self.assertRaises(ValueError):
            CallRecord(stage="s", unit_id="u", attempt=4, max_attempts=3, status=STATUS_ACCEPTED)


class CallRecordBuilderTest(unittest.TestCase):
    def test_builds_from_completion_envelope(self) -> None:
        completion = ProviderCompletion(
            output="hello world",
            input_tokens=10,
            output_tokens=5,
            total_tokens=15,
            finish_reason="length",
            network_attempts=2,
            latency_ms=12.5,
        )
        row = call_record(
            stage="judge",
            unit_id="req_7",
            attempt=2,
            max_attempts=3,
            status=STATUS_REJECTED,
            request=CallRequest("the prompt"),
            completion=completion,
            reason="score must be 0 or 1",
        )
        self.assertEqual(row.network_attempts, 2)
        self.assertEqual(row.finish_reason, "length")
        self.assertEqual(row.input_tokens, 10)
        self.assertEqual(row.output_tokens, 5)
        self.assertEqual(row.total_tokens, 15)
        self.assertEqual(row.latency_ms, 12.5)
        self.assertEqual(row.output_chars, len("hello world"))
        # The texts ride the row: a rejected attempt's output is the evidence
        # of why, and a hash alone could never be replayed or audited.
        self.assertEqual(row.prompt, "the prompt")
        self.assertEqual(row.output, "hello world")
        self.assertEqual(row.to_dict()["output"], "hello world")
        self.assertEqual(row.prompt_sha256, sha256_text("the prompt"))
        self.assertEqual(row.reason, "score must be 0 or 1")

    def test_template_version_rides_through_when_given(self) -> None:
        completion = ProviderCompletion(output="hi", model="m")
        row = call_record(
            stage=COUNTERPART_STAGE, unit_id="s1", attempt=1, max_attempts=1,
            status=STATUS_ACCEPTED,
            request=CallRequest("p", template_version="evenwhen.prompt.model.v1"),
            completion=completion,
        )
        self.assertEqual(row.template_version, "evenwhen.prompt.model.v1")
        self.assertEqual(row.to_dict()["template_version"], "evenwhen.prompt.model.v1")

    def test_template_version_absent_when_not_given(self) -> None:
        # A call to the agent has no template at all —
        # the default must stay None, not a fake placeholder.
        completion = ProviderCompletion(output="hi", model="m")
        row = call_record(
            stage=AGENT_STAGE, unit_id="s1:agent:turn:0", attempt=1, max_attempts=1,
            status=STATUS_ACCEPTED, request=CallRequest("p"), completion=completion,
        )
        self.assertIsNone(row.template_version)
        self.assertNotIn("template_version", row.to_dict())

    def test_call_record_error_carries_template_version_too(self) -> None:
        row = call_record_error(
            stage=COUNTERPART_STAGE, unit_id="s1", attempt=1, max_attempts=1,
            model="test-model",
            request=CallRequest("p", template_version="evenwhen.prompt.model.v1"), reason="boom",
        )
        self.assertEqual(row.template_version, "evenwhen.prompt.model.v1")

    def test_builds_provider_error_without_completion_envelope(self) -> None:
        row = call_record_error(
            stage=AGENT_STAGE,
            unit_id="scenario_1:agent:turn:0",
            attempt=1,
            max_attempts=1,
            model="test-model",
            request=CallRequest("the prompt"),
            reason="RuntimeError: empty content",
        )

        self.assertEqual(row.status, STATUS_ERROR)
        self.assertEqual(row.prompt_sha256, sha256_text("the prompt"))
        self.assertEqual(row.reason, "RuntimeError: empty content")
        self.assertEqual(row.model, "test-model")
        self.assertIsNone(row.output_chars)
        self.assertIsNone(row.finish_reason)

    def test_call_record_auto_populates_recorded_at(self) -> None:
        completion = ProviderCompletion(output="hello", model="m")
        row = call_record(
            stage=AGENT_STAGE, unit_id="scenario_1:agent:turn:0", attempt=1, max_attempts=1,
            status=STATUS_ACCEPTED, request=CallRequest("p"), completion=completion,
        )
        self.assertIsInstance(row.recorded_at, str)
        self.assertTrue(row.recorded_at)
        self.assertNotIn("worker", row.to_dict())

    def test_call_record_error_auto_populates_recorded_at(self) -> None:
        row = call_record_error(
            stage=AGENT_STAGE, unit_id="scenario_1:agent:turn:0", attempt=1, max_attempts=1,
            model="test-model", request=CallRequest("p"), reason="boom",
        )
        self.assertIsInstance(row.recorded_at, str)
        self.assertTrue(row.recorded_at)
        self.assertEqual(row.to_dict()["status"], STATUS_ERROR)

    def test_the_status_of_a_row_is_read_whichever_record_names_it(self) -> None:
        self.assertEqual(status_of({"schema": CALL_RECORD_SCHEMA, "status": "rejected"}),
                         "rejected")
        for older in (OUTCOME_CALL_RECORD_SCHEMA, UNITEMIZED_CALL_RECORD_SCHEMA):
            self.assertEqual(status_of({"schema": older, "outcome": "error",
                                        "worker": "ThreadPoolExecutor-0_1"}), "error")

    def test_call_record_error_refuses_a_missing_model(self) -> None:
        with self.assertRaisesRegex(ValueError, "configured model"):
            call_record_error(
                stage=AGENT_STAGE, unit_id="scenario_1:agent:turn:0",
                attempt=1, max_attempts=1, model="", request=CallRequest("p"), reason="boom",
            )


class CallLogTest(unittest.TestCase):
    def test_flushes_rows_to_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rehearsal_call_log.jsonl"
            log = CallLog(path)
            log.record(CallRecord(stage="s", unit_id="a", attempt=1, max_attempts=3, status=STATUS_REJECTED, reason="bad"))
            log.record(CallRecord(stage="s", unit_id="a", attempt=2, max_attempts=3, status=STATUS_ACCEPTED))
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["status"], STATUS_REJECTED)
        self.assertEqual(rows[0]["reason"], "bad")
        self.assertEqual(rows[1]["status"], STATUS_ACCEPTED)

    def test_truncate_false_preserves_a_prior_writers_rows(self) -> None:
        # The judge's log in a run directory is written again on every judging
        # pass, and each pass's calls are real billed calls. Truncating on
        # construction would destroy the earlier passes' only billing evidence.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "judge.jsonl"
            CallLog(path, truncate=False).record(
                CallRecord(stage="judge", unit_id="a", attempt=1, max_attempts=1,
                           status=STATUS_ACCEPTED))
            CallLog(path, truncate=False).record(
                CallRecord(stage="judge", unit_id="b", attempt=1, max_attempts=1,
                           status=STATUS_ACCEPTED))
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["unit_id"] for r in rows], ["a", "b"])

    def test_truncate_default_still_clears_a_stale_log(self) -> None:
        # By default a stage re-run does not inherit a stale log.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "call_log.jsonl"
            CallLog(path).record(
                CallRecord(stage="s", unit_id="old", attempt=1, max_attempts=1, status=STATUS_ACCEPTED))
            CallLog(path)
            self.assertEqual(path.read_text(encoding="utf-8"), "")

    def test_lazy_call_log_touches_no_disk_until_the_first_row(self) -> None:
        # The judge is built before the run prepares its directory, so its log
        # touches no disk until its first row: an eager CallLog would create the
        # run root, and an empty log, before the run exists.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "unborn" / "judge.jsonl"
            log = LazyCallLog(path)
            self.assertFalse(path.parent.exists())  # not even the directory
            self.assertFalse(path.exists())
            log.record(CallRecord(stage="judge", unit_id="a", attempt=1,
                                  max_attempts=1, status=STATUS_ACCEPTED))
            self.assertTrue(path.exists())
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["unit_id"] for r in rows], ["a"])

    def test_record_is_thread_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "call_log.jsonl"
            log = CallLog(path)

            def worker(unit: int) -> None:
                log.record(
                    CallRecord(stage="s", unit_id=f"u{unit}", attempt=1, max_attempts=3, status=STATUS_ACCEPTED)
                )

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 20)
        self.assertEqual({row["unit_id"] for row in rows}, {f"u{i}" for i in range(20)})


if __name__ == "__main__":
    unittest.main()


def test_a_judging_call_records_its_requirement_and_its_prefix_and_the_record_before_is_read():
    """A call names the requirement its page asks and the fingerprint of its
    page's prefix; the record before them is read as this one is, by its
    health, its ledger and the estimate alike."""
    row = call_record(stage="judge", unit_id="judge_0001", attempt=1, max_attempts=1,
                      status=STATUS_ACCEPTED,
                      request=CallRequest("p", requirement="tells_why", prefix_sha256="abc"),
                      completion=ProviderCompletion(output="{}", model="m")).to_dict()
    assert (row["schema"], row["requirement"], row["prefix_sha256"]) == (
        CALL_RECORD_SCHEMA, "tells_why", "abc")
    error = call_record_error(stage="judge", unit_id="judge_0002", attempt=1, max_attempts=1,
                              model="m", request=CallRequest("p", prefix_sha256="abc"),
                              reason="failed").to_dict()
    assert error["prefix_sha256"] == "abc" and "requirement" not in error
    assert UNPREFIXED_CALL_RECORD_SCHEMA in READABLE_CALL_RECORD_SCHEMAS
    assert MEASURED_CALL_RECORD_SCHEMAS == (CALL_RECORD_SCHEMA, NO_AUDIO_CALL_RECORD_SCHEMA,
                                            UNPREFIXED_CALL_RECORD_SCHEMA)
    assert status_of({"schema": UNPREFIXED_CALL_RECORD_SCHEMA, "status": "accepted"}) == (
        "accepted")
