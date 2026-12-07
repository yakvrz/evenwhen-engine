from __future__ import annotations

import base64
import json
import os
import socket
import unittest
from unittest import mock

from evenwhen.cli.provider_defaults import network_attempts
from evenwhen.core.cache_breakpoints import breakpoint_mark
from evenwhen.core.call_log import CallRequest, call_record
from evenwhen.core.chat_dialects import chat_dialect, shape_payload
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import STATUS_ACCEPTED
from evenwhen.core.model_provider import OpenAICompatibleProvider, provider_run_parameters
from evenwhen.core.provider_errors import (
    ProviderRefusedError,
    ProviderStatusError,
    ProviderTimeoutError,
    TransientProviderError,
    TruncatedReplyError,
    UnreadableResponseError,
    network_attempts_of,
)
from evenwhen.core.provider_routing import routing_session
from evenwhen.core.provider_transport import (
    DEFAULT_NETWORK_ATTEMPTS,
    _ChatTransport,
    _post_once,
    post_with_deadline,
)
from evenwhen.core.route_dialects import dialect_at


def _ok(body: bytes = b"ok"):
    return mock.Mock(side_effect=[(200, body, {})])


class PostRetryTest(unittest.TestCase):
    URL = "https://api.example.com/v1/chat/completions"

    def _call(self, **kwargs):
        return post_with_deadline(
            url=self.URL,
            headers={"Authorization": "Bearer x"},
            body=b"{}",
            timeout_seconds=kwargs.pop("timeout_seconds", 1),
            max_attempts=DEFAULT_NETWORK_ATTEMPTS,
        )

    def test_returns_body_on_success(self) -> None:
        with mock.patch.object(_ChatTransport, "post", return_value=(200, b"hello", {})):
            result = self._call()
            self.assertEqual(result.body, "hello")
            self.assertEqual(result.attempts, 1)

    def test_retries_on_5xx_then_succeeds(self) -> None:
        with mock.patch("evenwhen.core.provider_transport.time.sleep") as sleep, mock.patch.object(
            _ChatTransport, "post", side_effect=[(503, b"down", {}), (200, b"ok", {})]
        ):
            result = self._call()
            self.assertEqual(result.body, "ok")
            self.assertEqual(result.attempts, 2)
            self.assertEqual(sleep.call_count, 1)

    def test_retries_on_connection_error_then_succeeds(self) -> None:
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport, "post", side_effect=[ConnectionError("reset"), (200, b"ok", {})]
        ):
            result = self._call()
            self.assertEqual(result.body, "ok")
            self.assertEqual(result.attempts, 2)

    def test_exhausts_attempts_and_raises_transient(self) -> None:
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport, "post", side_effect=[(502, b"bad", {})] * DEFAULT_NETWORK_ATTEMPTS
        ) as post:
            with self.assertRaises(TransientProviderError):
                self._call()
            self.assertEqual(post.call_count, DEFAULT_NETWORK_ATTEMPTS)

    def test_timeout_retry_counts_toward_timeout_attempts(self) -> None:
        # A socket timeout is billed server-side (request sent, response discarded), so the
        # abandoned attempt is counted as a timeout, and billed.
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport, "post", side_effect=[TimeoutError("read timed out"), (200, b"ok", {})]
        ):
            result = self._call()
            self.assertEqual(result.body, "ok")
            self.assertEqual(result.attempts, 2)
            self.assertEqual(result.timeout_attempts, 1)

    def test_5xx_retry_does_not_count_toward_timeout_attempts(self) -> None:
        # A retryable 5xx typically means the server rejected before doing the work (not billed),
        # so it retries but must not inflate the timeout count that drives abandoned billing.
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport, "post", side_effect=[(503, b"down", {}), (200, b"ok", {})]
        ):
            result = self._call()
            self.assertEqual(result.attempts, 2)
            self.assertEqual(result.timeout_attempts, 0)

    def test_mixed_timeout_and_5xx_counts_only_the_timeout(self) -> None:
        # Two abandoned attempts (one timeout, one 5xx) then success: only the timeout is provider-billed.
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport,
            "post",
            side_effect=[TimeoutError("read timed out"), (503, b"down", {}), (200, b"ok", {})],
        ):
            result = self._call()
            self.assertEqual(result.attempts, 3)
            self.assertEqual(result.timeout_attempts, 1)

    def test_a_200_body_carrying_an_upstream_timeout_is_retried_as_a_timeout(self) -> None:
        # OpenRouter relays an upstream failure under HTTP 200 with the error in
        # the body and no choices; the code it names classifies it — a 504
        # timeout is a timeout (billed like one), retried like one.
        relayed = (b'{"id": "gen-1", "error": {"message": "The operation was aborted", '
                   b'"code": 504, "metadata": {"error_type": "timeout"}}}')
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport, "post", side_effect=[(200, relayed, {}), (200, b"ok", {})]
        ):
            result = self._call()
            self.assertEqual(result.body, "ok")
            self.assertEqual(result.attempts, 2)
            self.assertEqual(result.timeout_attempts, 1)
        relayed_429 = b'{"error": {"message": "slow down", "code": 429}}'
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport, "post", side_effect=[(200, relayed_429, {}), (200, b"ok", {})]
        ):
            result = self._call()
            self.assertEqual((result.attempts, result.timeout_attempts), (2, 0))
        # a code the status table does not retry is the same hard failure it would be as a status
        with mock.patch("evenwhen.core.provider_transport.time.sleep") as sleep, mock.patch.object(
            _ChatTransport, "post", side_effect=[(200, b'{"error": {"message": "no", "code": 400}}', {})]
        ) as post:
            with self.assertRaises(RuntimeError) as ctx:
                self._call()
            self.assertNotIsInstance(ctx.exception, TransientProviderError)
            self.assertEqual(post.call_count, 1)
            sleep.assert_not_called()
        # a completion is a completion: choices present, an error key beside them is not read
        with mock.patch.object(_ChatTransport, "post",
                               return_value=(200, b'{"choices": [{"message": {"content": "hi"}}]}', {})):
            self.assertEqual(self._call().attempts, 1)

    def test_a_408_or_504_status_is_a_timeout_as_the_same_code_in_a_200_body_is(self) -> None:
        # One upstream timeout is billed one way, however the gateway relays it.
        for status in (408, 504):
            relayed = json.dumps({"error": {"message": "timed out", "code": status}}).encode()
            for answered in ((status, b"gateway timeout", {}), (200, relayed, {})):
                with self.subTest(answered=answered[:2]), \
                        mock.patch("evenwhen.core.provider_transport.time.sleep"), \
                        mock.patch.object(_ChatTransport, "post",
                                          side_effect=[answered, (200, b"ok", {})]):
                    result = self._call()
                    self.assertEqual((result.attempts, result.timeout_attempts), (2, 1))

    def test_a_call_that_fails_carries_its_network_attempts_and_timeouts(self) -> None:
        # Every attempt timed out: each was sent and billed, and the failure says so.
        attempts = DEFAULT_NETWORK_ATTEMPTS
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport, "post", side_effect=[TimeoutError("read timed out")] * attempts
        ):
            with self.assertRaises(ProviderTimeoutError) as raised:
                self._call()
        self.assertEqual(network_attempts_of(raised.exception),
                         {"network_attempts": attempts, "network_timeout_attempts": attempts})
        # A failure not retried, after a timeout, counts the attempt that timed out too.
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport, "post",
            side_effect=[TimeoutError("read timed out"), (400, b"bad request", {})]
        ):
            with self.assertRaises(ProviderStatusError) as raised:
                self._call()
        self.assertEqual(network_attempts_of(raised.exception),
                         {"network_attempts": 2, "network_timeout_attempts": 1})
        self.assertEqual(network_attempts_of(RuntimeError("never sent")), {})

    def test_timeout_error_is_a_transient_subclass(self) -> None:
        # The retry loop keys off TransientProviderError; a timeout must remain retryable.
        self.assertTrue(issubclass(ProviderTimeoutError, TransientProviderError))

    def test_does_not_retry_on_4xx(self) -> None:
        with mock.patch("evenwhen.core.provider_transport.time.sleep") as sleep, mock.patch.object(
            _ChatTransport, "post", side_effect=[(400, b"bad request", {})]
        ) as post:
            with self.assertRaises(RuntimeError) as ctx:
                self._call()
            self.assertNotIsInstance(ctx.exception, TransientProviderError)
            self.assertEqual(post.call_count, 1)
            sleep.assert_not_called()

    def test_does_not_retry_on_insufficient_quota_429(self) -> None:
        # A plain rate-limit 429 is transient and retryable (test below); OpenAI's
        # insufficient_quota 429 is a hard exhaustion — is_insufficient_balance's own contract
        # says every remaining call will also fail, so it must not burn the full backoff ladder
        # before the caller gets a chance to see it and abort.
        with mock.patch("evenwhen.core.provider_transport.time.sleep") as sleep, mock.patch.object(
            _ChatTransport, "post",
            side_effect=[(429, b'{"error": {"code": "insufficient_quota", "message": "exhausted"}}', {})],
        ) as post:
            with self.assertRaises(RuntimeError) as ctx:
                self._call()
            self.assertNotIsInstance(ctx.exception, TransientProviderError)
            self.assertEqual(post.call_count, 1)
            sleep.assert_not_called()
            from evenwhen.core.provider_errors import is_insufficient_balance
            self.assertTrue(is_insufficient_balance(ctx.exception))

    def test_plain_rate_limit_429_still_retries(self) -> None:
        # A 429 without insufficient_quota is a normal rate limit — still retryable.
        with mock.patch("evenwhen.core.provider_transport.time.sleep"), mock.patch.object(
            _ChatTransport, "post", side_effect=[(429, b"rate limited, slow down", {}), (200, b"ok", {})]
        ):
            result = self._call()
            self.assertEqual(result.body, "ok")
            self.assertEqual(result.attempts, 2)


class CompleteWithMetadataTest(unittest.TestCase):
    def _provider(self) -> OpenAICompatibleProvider:
        return OpenAICompatibleProvider(keys=os.environ.get, model="m", api_key_env="K", base_url="https://api.example.com/v1", route_dialect=dialect_at("https://api.example.com/v1"))

    @staticmethod
    def _response(content: str, *, finish_reason: str = "stop", usage: dict | None = None) -> bytes:
        import json as _json

        body: dict = {"choices": [{"message": {"content": content}, "finish_reason": finish_reason}]}
        if usage is not None:
            body["usage"] = usage
        return _json.dumps(body).encode("utf-8")

    def test_populates_envelope_on_success(self) -> None:
        body = self._response(
            "hi", usage={"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
        )
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post", return_value=(200, body, {})
        ):
            completion = self._provider().complete_with_metadata("prompt", system="s")
        self.assertEqual(completion.output, "hi")
        self.assertEqual(completion.input_tokens, 11)
        self.assertEqual(completion.output_tokens, 7)
        self.assertEqual(completion.total_tokens, 18)
        self.assertEqual(completion.finish_reason, "stop")
        self.assertEqual(completion.network_attempts, 1)
        self.assertIsNotNone(completion.latency_ms)
        # No cache split reported -> cache fields stay None.
        self.assertIsNone(completion.cache_hit_tokens)
        self.assertIsNone(completion.cache_miss_tokens)

    def test_captures_prefix_cache_token_split(self) -> None:
        # OpenAI-shaped usage reports the cache via prompt_tokens_details.cached_tokens
        # (not a hit/miss split) -- the provider derives hit/miss from it.
        body = self._response(
            "hi",
            usage={
                "prompt_tokens": 100,
                "completion_tokens": 7,
                "total_tokens": 107,
                "prompt_tokens_details": {"cached_tokens": 80},
            },
        )
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post", return_value=(200, body, {})
        ):
            completion = self._provider().complete_with_metadata("prompt", system="s")
        self.assertEqual(completion.cache_hit_tokens, 80)
        self.assertEqual(completion.cache_miss_tokens, 20)
        self.assertGreaterEqual(completion.latency_ms, 0.0)

    def test_the_upstream_a_router_names_is_recorded_beside_the_cache_reads_and_writes(self) -> None:
        # A cache belongs to the upstream that served the call, so the call log
        # carries the upstream a router names beside what the call read from and
        # wrote to the cache; a response naming no upstream leaves it off.
        import json as _json

        body = _json.loads(self._response("hi", usage={
            "prompt_tokens": 100, "completion_tokens": 7, "total_tokens": 107,
            "prompt_tokens_details": {"cached_tokens": 80, "cache_write_tokens": 0}}))
        for named, served_by in ((True, "OpenAI"), (False, None)):
            sent = _json.dumps({**body, "provider": "OpenAI"} if named else body).encode()
            with self.subTest(named=named), \
                    mock.patch.dict(os.environ, {"K": "secret"}, clear=True), \
                    mock.patch.object(_ChatTransport, "post", return_value=(200, sent, {})):
                completion = self._provider().complete_with_metadata("prompt", system="s")
                self.assertEqual(completion.served_by, served_by)
                row = call_record(stage="judge", unit_id="judge_0001", attempt=1,
                                  max_attempts=1, status=STATUS_ACCEPTED,
                                  request=CallRequest("prompt"),
                                  completion=completion).to_dict()
                self.assertEqual(row.get("served_by"), served_by)
                self.assertEqual((row["cache_hit_tokens"], row["cache_write_tokens"]), (80, 0))

    def test_a_lone_surrogate_in_the_content_is_replaced_so_it_can_be_written(self) -> None:
        body = b'{"choices": [{"message": {"content": "hi \\ud83d \\ud83d\\ude00"}, "finish_reason": "stop"}]}'
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post", return_value=(200, body, {})
        ):
            completion = self._provider().complete_with_metadata("prompt", system="s")
        self.assertEqual(completion.output, "hi \ufffd \U0001F600")
        completion.output.encode("utf-8")

    def test_a_body_that_is_not_strict_json_is_a_provider_error_with_its_reason(self) -> None:
        for body, reason in (
                (b'{"choices": [{"message": {"content": "a"}, "finish_reason": "stop"}], '
                 b'"choices": []}', "duplicate JSON object key 'choices'"),
                (b'{"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}], '
                 b'"usage": {"prompt_tokens": NaN}}', "invalid JSON constant 'NaN'"),
                (b"not json", "Expecting value")):
            with self.subTest(reason=reason), \
                    mock.patch.dict(os.environ, {"K": "secret"}, clear=True), \
                    mock.patch.object(_ChatTransport, "post", return_value=(200, body, {})):
                with self.assertRaises(RuntimeError) as raised:
                    self._provider().complete_with_metadata("prompt", system="s")
                self.assertIn("LLM provider response is not JSON", str(raised.exception))
                self.assertIn(reason, str(raised.exception))

    def test_a_billed_response_with_nothing_to_read_carries_the_usage_it_reported(self) -> None:
        # Each is billed: the failure carries the usage and the charge, so the
        # call's log can record them.
        usage = {"prompt_tokens": 900, "completion_tokens": 400, "total_tokens": 1300,
                 "cost": 0.0123}
        stop = {"message": {"content": ""}, "finish_reason": "stop"}
        for name, body in (
                ("empty content", {"choices": [stop], "usage": usage}),
                ("no message", {"choices": [{"message": None, "finish_reason": "stop"}],
                                "usage": usage}),
                ("no choices", {"usage": usage}),
                ("malformed usage", {"choices": [{"message": {"content": "hi"},
                                                  "finish_reason": "stop"}],
                                     "usage": {**usage, "total_tokens": -1}})):
            provider = OpenAICompatibleProvider(keys=os.environ.get, model="m", api_key_env="K",
                                                base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"))
            with self.subTest(name), mock.patch.dict(os.environ, {"K": "secret"}, clear=True), \
                    mock.patch.object(_ChatTransport, "post",
                                      return_value=(200, json.dumps(body).encode(), {})):
                with self.assertRaises(UnreadableResponseError) as raised:
                    provider.complete_with_metadata("prompt", system="s")
                self.assertNotIsInstance(raised.exception, TruncatedReplyError)
                billed = raised.exception.completion
                self.assertEqual((billed.input_tokens, billed.output_tokens, billed.charge_usd,
                                  billed.network_attempts), (900, 400, 0.0123, 1))
                # a count that is not one is read as none, the rest as reported
                self.assertEqual(billed.total_tokens,
                                 None if name == "malformed usage" else 1300)

    def test_a_body_that_cannot_be_read_carries_no_usage_and_its_network_attempts(self) -> None:
        for body in (b"<html>bad gateway</html>", b"[]"):
            with self.subTest(body=body), \
                    mock.patch.dict(os.environ, {"K": "secret"}, clear=True), \
                    mock.patch("evenwhen.core.provider_transport.time.sleep"), \
                    mock.patch.object(_ChatTransport, "post",
                                      side_effect=[(503, b"down", {}), (200, body, {})]):
                with self.assertRaises(UnreadableResponseError) as raised:
                    self._provider().complete_with_metadata("prompt", system="s")
                self.assertIsNone(raised.exception.completion)
                self.assertEqual(network_attempts_of(raised.exception),
                                 {"network_attempts": 2, "network_timeout_attempts": 0})

    def test_records_truncation_finish_reason(self) -> None:
        body = self._response("partial", finish_reason="length")
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post", return_value=(200, body, {})
        ):
            completion = self._provider().complete_with_metadata("prompt", system="s")
        self.assertEqual(completion.finish_reason, "length")

    def test_counts_network_attempts_across_retries(self) -> None:
        ok = self._response("ok")
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch(
            "evenwhen.core.provider_transport.time.sleep"
        ), mock.patch.object(_ChatTransport, "post", side_effect=[(503, b"down", {}), (200, ok, {})]):
            completion = self._provider().complete_with_metadata("prompt", system="s")
        self.assertEqual(completion.network_attempts, 2)

class PostOnceTest(unittest.TestCase):
    URL = "https://api.example.com/v1/chat/completions"

    def test_raises_transient_on_timeout(self) -> None:
        # Make the worker thread sleep so the outer queue.get times out.
        def slow_post(*_args, **_kwargs):
            import time as _time

            _time.sleep(0.2)
            return (200, b"never", {})

        with mock.patch.object(_ChatTransport, "post", side_effect=slow_post):
            with self.assertRaises(TransientProviderError):
                _post_once(url=self.URL, headers={}, body=b"{}", timeout=0.01)

    def test_post_once_reuses_pooled_connection_across_watchdog_threads(self) -> None:
        # _post_once runs each request in a fresh watchdog thread for its hard
        # deadline; the endpoint-keyed pool still reuses one connection across all
        # three calls.
        opens: list[int] = []

        class _StubConn:
            def __init__(self, *_args, **_kwargs):
                opens.append(1)

            def request(self, *_a, **_kw):
                pass

            def getresponse(self):
                return mock.Mock(status=200, read=mock.Mock(return_value=b"ok"), getheaders=mock.Mock(return_value=[]))

            def close(self):
                pass

        fresh = _ChatTransport()
        with mock.patch("evenwhen.core.provider_transport._TRANSPORT", fresh), \
             mock.patch("evenwhen.core.provider_transport.http.client.HTTPSConnection", _StubConn):
            for _ in range(3):
                _post_once(url=self.URL, headers={}, body=b"{}", timeout=1)
        self.assertEqual(len(opens), 1)


class ChatTransportTest(unittest.TestCase):
    URL = "https://api.example.com/v1/chat/completions"

    def test_reuses_connection_across_calls_in_same_thread(self) -> None:
        transport = _ChatTransport()
        opens: list[tuple] = []

        class _StubConn:
            def __init__(self, host, port, timeout):
                opens.append((host, port))
                self._response = mock.Mock(status=200, read=mock.Mock(return_value=b"ok"), getheaders=mock.Mock(return_value=[]))

            def request(self, *_a, **_kw):
                pass

            def getresponse(self):
                return self._response

            def close(self):
                pass

        with mock.patch("evenwhen.core.provider_transport.http.client.HTTPSConnection", _StubConn):
            transport.post(self.URL, {}, b"{}", timeout=1)
            transport.post(self.URL, {}, b"{}", timeout=1)
            transport.post(self.URL, {}, b"{}", timeout=1)
        # Same thread, same host:port → exactly one connection opened.
        self.assertEqual(len(opens), 1)
        self.assertEqual(opens[0], ("api.example.com", 443))

    def test_drops_connection_on_error_so_next_call_reopens(self) -> None:
        transport = _ChatTransport()
        opens: list[int] = []
        request_calls: list[int] = []

        class _StubConn:
            def __init__(self, *_args, **_kwargs):
                opens.append(len(opens) + 1)

            def request(self, *_a, **_kw):
                request_calls.append(len(request_calls) + 1)
                if len(request_calls) == 1:
                    raise ConnectionResetError("peer closed")

            def getresponse(self):
                return mock.Mock(status=200, read=mock.Mock(return_value=b"ok"), getheaders=mock.Mock(return_value=[]))

            def close(self):
                pass

        with mock.patch("evenwhen.core.provider_transport.http.client.HTTPSConnection", _StubConn):
            with self.assertRaises(ConnectionResetError):
                transport.post(self.URL, {}, b"{}", timeout=1)
            # After the error, a fresh connection should be opened on the next call.
            transport.post(self.URL, {}, b"{}", timeout=1)
        self.assertEqual(len(opens), 2)

    def test_concurrent_calls_get_distinct_connections_then_pool_reuses(self) -> None:
        # HTTP(S)Connection is not thread-safe, so two genuinely concurrent in-flight
        # calls must each hold their own connection — never share one. Afterward both
        # are idle in the shared pool, so a sequential call reuses one (no new open).
        import threading as _threading

        transport = _ChatTransport()
        opens: list[int] = []
        requests: list[int] = []
        in_request = _threading.Barrier(2)

        class _StubConn:
            def __init__(self, *_args, **_kwargs):
                opens.append(1)

            def request(self, *_a, **_kw):
                requests.append(1)
                if len(requests) <= 2:  # only the concurrent pair holds at the barrier
                    in_request.wait()

            def getresponse(self):
                return mock.Mock(status=200, read=mock.Mock(return_value=b"ok"), getheaders=mock.Mock(return_value=[]))

            def close(self):
                pass

        def worker():
            transport.post(self.URL, {}, b"{}", timeout=1)

        with mock.patch("evenwhen.core.provider_transport.http.client.HTTPSConnection", _StubConn):
            t1 = _threading.Thread(target=worker)
            t2 = _threading.Thread(target=worker)
            t1.start()
            t2.start()
            t1.join()
            t2.join()
            # Both held a connection simultaneously → two distinct opens, never shared.
            self.assertEqual(len(opens), 2)
            # Both are now pooled; a sequential call reuses one rather than opening a third.
            transport.post(self.URL, {}, b"{}", timeout=1)
            self.assertEqual(len(opens), 2)

    def test_timed_out_connection_is_closed_not_returned_to_the_pool(self) -> None:
        import socket as _socket

        transport = _ChatTransport()
        closed: list[int] = []

        class _StubConn:
            def __init__(self, *_args, **_kwargs):
                pass

            def request(self, *_a, **_kw):
                pass

            def getresponse(self):
                raise TimeoutError("read timed out")

            def close(self):
                closed.append(1)

        with mock.patch("evenwhen.core.provider_transport.http.client.HTTPSConnection", _StubConn):
            with self.assertRaises(_socket.timeout):
                transport.post(self.URL, {}, b"{}", timeout=0.01)
        # The timed-out connection is closed and never pooled — no FD leak, and a later
        # call can't be handed a half-used connection.
        self.assertEqual(closed, [1])
        self.assertEqual(transport._idle, {})

    def test_stats_reports_opened_reused_and_idle_counts(self) -> None:
        transport = _ChatTransport()

        class _StubConn:
            def __init__(self, *_args, **_kwargs):
                pass

            def request(self, *_a, **_kw):
                pass

            def getresponse(self):
                return mock.Mock(status=200, read=mock.Mock(return_value=b"ok"), getheaders=mock.Mock(return_value=[]))

            def close(self):
                pass

        baseline = transport.stats()
        self.assertEqual(baseline, {"idle_connections": {}, "idle_total": 0, "opened_total": 0,
                                    "reused_total": 0, "stale_dropped_total": 0})

        with mock.patch("evenwhen.core.provider_transport.http.client.HTTPSConnection", _StubConn):
            transport.post(self.URL, {}, b"{}", timeout=1)  # opens
            transport.post(self.URL, {}, b"{}", timeout=1)  # reuses
            transport.post(self.URL, {}, b"{}", timeout=1)  # reuses

        stats = transport.stats()
        self.assertEqual(stats["opened_total"], 1)
        self.assertEqual(stats["reused_total"], 2)
        self.assertEqual(stats["idle_total"], 1)
        self.assertEqual(stats["idle_connections"], {"https://api.example.com:443": 1})

    def test_a_failed_request_returns_its_connection_to_no_pool(self) -> None:
        transport = _ChatTransport()

        class _StubConn:
            def __init__(self, *_args, **_kwargs):
                self.requests = 0

            def request(self, *_a, **_kw):
                self.requests += 1
                if self.requests == 2:
                    raise ConnectionResetError("stale keep-alive")

            def getresponse(self):
                return mock.Mock(
                    status=200,
                    read=mock.Mock(return_value=b"ok"),
                    getheaders=mock.Mock(return_value=[]),
                )

            def close(self):
                pass

        with mock.patch("evenwhen.core.provider_transport.http.client.HTTPSConnection", _StubConn):
            transport.post(self.URL, {}, b"{}", timeout=1)
            with self.assertRaises(ConnectionResetError) as caught:
                transport.post(self.URL, {}, b"{}", timeout=1)

        self.assertEqual(str(caught.exception), "stale keep-alive")
        self.assertEqual(transport.stats()["idle_total"], 0)

    def test_transport_stats_module_function_reads_the_shared_transport(self) -> None:
        from evenwhen.core.provider_transport import transport_stats

        fresh = _ChatTransport()
        with mock.patch("evenwhen.core.provider_transport._TRANSPORT", fresh):
            self.assertEqual(transport_stats(), fresh.stats())


class ProviderEndpointIsAlwaysStatedTest(unittest.TestCase):
    """The endpoint and the key env are required, with no constructor default.

    A default of OpenAI's URL and OPENAI_API_KEY would make a bare
    `OpenAICompatibleProvider(model=...)` silently mean "OpenAI" in a repo configured
    for something else: a provider rebuilt that way hashes differently from the run it
    is meant to reproduce, and the wrong key env produces a 401 mid-diagnosis. Every
    construction site passes both, so a default could only be reached by mistake."""

    def test_a_bare_constructor_refuses_rather_than_choosing_an_endpoint(self) -> None:
        with self.assertRaises(TypeError) as caught:
            OpenAICompatibleProvider(keys=os.environ.get, model="m")  # type: ignore[call-arg]
        message = str(caught.exception)
        self.assertIn("api_key_env", message)
        self.assertIn("base_url", message)

    def test_an_empty_endpoint_or_key_env_is_refused_at_construction(self) -> None:
        # An empty string is the same trap one step later: it reaches the config hash,
        # which never runs _validate_config, and stamps an unreproducible identity.
        for field, kwargs in (
            ("model", dict(model="", api_key_env="K", base_url="https://x", route_dialect="openai-compatible")),
            ("api_key_env", dict(model="m", api_key_env="", base_url="https://x", route_dialect="openai-compatible")),
            ("base_url", dict(model="m", api_key_env="K", base_url="", route_dialect="openai-compatible")),
        ):
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValueError, f"{field} must be non-empty"):
                    OpenAICompatibleProvider(keys=os.environ.get, **kwargs)

    def test_the_cli_is_the_only_home_of_the_two_defaults(self) -> None:
        from evenwhen.cli.provider_defaults import default_api_base_url, default_api_key_env

        with mock.patch.dict(os.environ, {}, clear=True):
            provider = OpenAICompatibleProvider(
                keys=os.environ.get, model="m", api_key_env=default_api_key_env(), base_url=default_api_base_url(), route_dialect=dialect_at(default_api_base_url()))
        self.assertNotIn("openai.com", provider.base_url)
        self.assertNotEqual(provider.api_key_env, "OPENAI_API_KEY")


class ProviderRunParametersTest(unittest.TestCase):
    def test_uses_to_run_parameters_when_available(self) -> None:
        provider = OpenAICompatibleProvider(
            keys=os.environ.get, model="m", api_key_env="K", base_url="https://x", route_dialect=dialect_at("https://x"), temperature=0.5, max_tokens=100, timeout_seconds=10
        )
        params = provider_run_parameters(provider)
        self.assertEqual(params["model"], "m")
        self.assertEqual(params["temperature"], 0.5)
        self.assertEqual(params["json_mode"], provider.json_mode)
        self.assertEqual(params["reasoning_effort"], "none")
        self.assertEqual(params["max_tokens"], 100)
        self.assertEqual(params["timeout_seconds"], 10)
        self.assertEqual(params["provider"], "openai-compatible-chat-completions")

    def test_falls_back_to_name_and_model_attributes(self) -> None:
        class StubProvider:
            name = "stub"
            model = "stub-model"

        params = provider_run_parameters(StubProvider())
        self.assertEqual(params, {"provider": "stub", "model": "stub-model"})

    def test_run_parameters_record_dialect(self) -> None:
        provider = OpenAICompatibleProvider(
            keys=os.environ.get, model="openai/gpt-5.6-luna", api_key_env="K", base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"))
        self.assertEqual(
            provider.to_run_parameters()["dialect"], "openai-reasoning-with-effort-none")


class ChatDialectTest(unittest.TestCase):
    def _payload(self, model: str, *, max_tokens: int = 100, effort: str = "none") -> dict:
        payload: dict = {"model": model, "messages": [], "temperature": 0.0}
        shape_payload(payload, model, max_tokens, effort)
        return payload

    def test_router_vendor_prefix_is_stripped_before_matching(self) -> None:
        # "openai/gpt-5.6-luna" is an OpenRouter-style "vendor/model" name -- the
        # dialect match strips the vendor prefix before checking the reasoning-model
        # pattern, so it still selects the openai-reasoning-with-effort-none dialect.
        self.assertEqual(
            chat_dialect("openai/gpt-5.6-luna"),
            "openai-reasoning-with-effort-none",
        )

    def test_openai_reasoning_with_effort_none_uses_max_completion_tokens(self) -> None:
        payload = self._payload("gpt-5.1-mini")
        self.assertEqual(payload["max_completion_tokens"], 100)
        self.assertEqual(payload["reasoning_effort"], "none")
        self.assertNotIn("max_tokens", payload)

    def test_openai_reasoning_without_effort_none_raises(self) -> None:
        with self.assertRaisesRegex(ValueError, "reasoning_effort='none'"):
            self._payload("gpt-5-pro")
        with self.assertRaisesRegex(ValueError, "reasoning_effort='none'"):
            self._payload("o1-preview")

    def test_openai_standard_uses_max_tokens(self) -> None:
        payload = self._payload("gpt-4o-mini")
        self.assertEqual(payload["max_tokens"], 100)
        self.assertNotIn("max_completion_tokens", payload)
        self.assertNotIn("reasoning_effort", payload)
        self.assertNotIn("thinking", payload)

    def test_catch_all_matches_any_unknown_model(self) -> None:
        self.assertEqual(chat_dialect("some-future-model"), "openai-standard")


class NetworkAttemptsTest(unittest.TestCase):
    def test_the_default_where_unset_empty_or_below_one(self) -> None:
        for held in ({}, {"EVENWHEN_MAX_NETWORK_ATTEMPTS": ""},
                     {"EVENWHEN_MAX_NETWORK_ATTEMPTS": "0"},
                     {"EVENWHEN_MAX_NETWORK_ATTEMPTS": "-5"}):
            with mock.patch.dict(os.environ, held, clear=True):
                self.assertEqual(network_attempts(), DEFAULT_NETWORK_ATTEMPTS)

    def test_read_as_each_call_is_sent(self) -> None:
        with mock.patch.dict(os.environ, {"EVENWHEN_MAX_NETWORK_ATTEMPTS": "5"}, clear=True):
            self.assertEqual(network_attempts(), 5)

    def test_a_value_that_is_not_an_integer_stops_the_command_naming_it(self) -> None:
        with mock.patch.dict(os.environ, {"EVENWHEN_MAX_NETWORK_ATTEMPTS": "1O"}, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                network_attempts()
            self.assertEqual(str(ctx.exception), "environment variable "
                             "EVENWHEN_MAX_NETWORK_ATTEMPTS='1O' is not an integer")

    def test_a_provider_sends_a_call_as_many_times_as_its_client_says(self) -> None:
        provider = OpenAICompatibleProvider(model="gpt-4o-mini", api_key_env="KEY",
                                            base_url="https://api.example.com/v1", route_dialect=dialect_at("https://api.example.com/v1"),
                                            keys=lambda _name: "sk-test",
                                            network_attempts=lambda: 2)
        with mock.patch.object(_ChatTransport, "post",
                               side_effect=[(502, b"bad", {})] * 2) as post, \
                mock.patch("evenwhen.core.provider_transport.time.sleep"):
            with self.assertRaises(TransientProviderError):
                provider.complete_with_metadata("hi", system="s")
        self.assertEqual(post.call_count, 2)


if __name__ == "__main__":
    unittest.main()


def test_a_forbidden_model_is_refused_at_the_CALL_not_at_construction(monkeypatch):
    """The spend ceiling bites where money is spent, and nowhere earlier.

    Constructing the provider must still work: `to_run_parameters` round-trips
    a recorded run's own configuration, so a run recorded before a model was
    forbidden has to stay readable and re-priceable. Refusing the constructor
    would erase the evidence the decision rests on.

    FORBIDDEN_MODELS is empty by default — this test locally forbids one to
    exercise the checking mechanism itself, which the empty default leaves
    otherwise untested.
    """
    import pytest as _pytest

    from evenwhen.core import model_provider
    from evenwhen.core.model_provider import OpenAICompatibleProvider

    forbidden = "some-escalation-model"
    monkeypatch.setitem(model_provider.FORBIDDEN_MODELS, forbidden, "10x the routine model's cost")
    provider = OpenAICompatibleProvider(
        keys=os.environ.get, model=forbidden, api_key_env="K", base_url="https://api.example.com", route_dialect=dialect_at("https://api.example.com"))
    assert provider.to_run_parameters()["model"] == forbidden  # readable, not callable

    with _pytest.raises(ValueError, match="isn't allowed"):
        provider._refuse_forbidden_model()


class ErrorBodyExcerptTest(unittest.TestCase):
    """A provider error body lands verbatim in a call-log `reason`; the
    exception message is bounded and never carries an echoed bearer token."""

    def test_an_echoed_authorization_header_never_reaches_the_message(self) -> None:
        body = b'{"error": "bad auth header: Bearer sk-or-v1-CANARYCANARYCANARY"}'
        with mock.patch.object(_ChatTransport, "post", return_value=(401, body, {})):
            with self.assertRaises(Exception) as caught:
                post_with_deadline(url="https://api.example.com/v1/chat/completions",
                                    headers={"Authorization": "Bearer sk-or-v1-CANARYCANARYCANARY"},
                                    body=b"{}", timeout_seconds=1,
                                    max_attempts=DEFAULT_NETWORK_ATTEMPTS)
        message = str(caught.exception)
        self.assertIn("HTTP 401", message)
        self.assertNotIn("CANARY", message)
        self.assertIn("Bearer [redacted]", message)

    def test_a_long_error_body_is_bounded(self) -> None:
        body = b"x" * 5000
        with mock.patch.object(_ChatTransport, "post", return_value=(400, body, {})):
            with self.assertRaises(Exception) as caught:
                post_with_deadline(url="https://api.example.com/v1/chat/completions",
                                    headers={}, body=b"{}", timeout_seconds=1,
                                    max_attempts=DEFAULT_NETWORK_ATTEMPTS)
        self.assertLess(len(str(caught.exception)), 400)


class ResponseSchemaTest(unittest.TestCase):
    """A call's system message and its reply schema travel with the call: the
    schema as a strict `json_schema` format, so a required field the model
    omits is refused at the provider, not drawn, rejected and redrawn; and,
    through OpenRouter, only to a route that enforces it. A model with no such
    route is refused by name."""

    OPENROUTER = "https://openrouter.ai/api/v1"
    SCHEMA = {"type": "object", "additionalProperties": False, "required": ["style"],
              "properties": {"style": {"type": "string"}}}
    SYSTEM = "You answer one question."
    SHARED = "<evidence>the shared evidence</evidence>\n"
    PROMPT = SHARED + "<question>the question</question>"

    def _payload_sent(self, provider: OpenAICompatibleProvider, **call) -> dict:
        body = json.dumps({"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}).encode()
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post", return_value=(200, body, {})
        ) as post:
            provider.complete_with_metadata(self.PROMPT, **call)
        (_url, _headers, sent, _timeout), _ = post.call_args
        return json.loads(sent)

    def test_a_schema_is_sent_strict_beside_the_calls_system_message(self) -> None:
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="m", api_key_env="K",
                                            base_url="https://api.example.com/v1", route_dialect=dialect_at("https://api.example.com/v1"))
        payload = self._payload_sent(provider, system=self.SYSTEM, schema=self.SCHEMA)
        self.assertEqual(payload["messages"], [
            {"role": "system", "content": self.SYSTEM},
            {"role": "user", "content": self.PROMPT}])
        self.assertEqual(payload["response_format"], {
            "type": "json_schema",
            "json_schema": {"name": "reply", "strict": True, "schema": self.SCHEMA}})
        self.assertNotIn("provider", payload)

    def test_through_openrouter_a_schema_goes_only_to_a_route_that_enforces_it(self) -> None:
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="openai/gpt-5.6-luna", api_key_env="K",
                                            base_url=self.OPENROUTER, route_dialect=dialect_at(self.OPENROUTER))
        payload = self._payload_sent(provider, system=self.SYSTEM, schema=self.SCHEMA,
                                     cached_prefix=len(self.SHARED))
        self.assertEqual(payload["provider"], {"require_parameters": True})
        self.assertEqual(payload["response_format"]["json_schema"]["schema"], self.SCHEMA)
        # The breakpoint ends the shared evidence; the system message comes
        # before it, and is cached with it.
        self.assertEqual(payload["messages"], [
            {"role": "system", "content": self.SYSTEM},
            {"role": "user", "content": [
                {"type": "text", "text": self.SHARED,
                 "prompt_cache_breakpoint": {"mode": "explicit"}},
                {"type": "text", "text": "<question>the question</question>"}]}])

    def test_without_a_schema_json_mode_asks_for_any_object_under_the_calls_system(self) -> None:
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="m", api_key_env="K", base_url=self.OPENROUTER, route_dialect=dialect_at(self.OPENROUTER),
                                            json_mode=True)
        payload = self._payload_sent(provider, system=self.SYSTEM)
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertEqual(payload["messages"][0], {"role": "system", "content": self.SYSTEM})
        self.assertNotIn("provider", payload)

    def test_a_model_openrouter_has_no_enforcing_route_for_is_refused_by_name(self) -> None:
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="acme/loose-model", api_key_env="K",
                                            base_url=self.OPENROUTER, route_dialect=dialect_at(self.OPENROUTER))
        body = json.dumps({"error": {"code": 404, "message": "No endpoints found that can "
                                     "handle the requested parameters."}}).encode()
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
                _ChatTransport, "post", return_value=(404, body, {})):
            with self.assertRaises(ProviderRefusedError) as caught:
                provider.complete_with_metadata(self.PROMPT, system=self.SYSTEM,
                                                schema=self.SCHEMA)
        self.assertIn("OpenRouter has no route for acme/loose-model that supports every "
                      "parameter of the call, including its reply schema",
                      str(caught.exception))
        self.assertEqual(network_attempts_of(caught.exception)["network_attempts"], 1)

    def test_a_404_without_a_schema_is_the_providers_own_failure(self) -> None:
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="acme/loose-model", api_key_env="K",
                                            base_url=self.OPENROUTER, route_dialect=dialect_at(self.OPENROUTER), json_mode=True)
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
                _ChatTransport, "post", return_value=(404, b"{}", {})):
            with self.assertRaises(ProviderStatusError):
                provider.complete_with_metadata(self.PROMPT, system="s")


class AudioTest(unittest.TestCase):
    """A page sent with a recording carries it as an ``input_audio`` part of
    the message its text is in, after the text, the cache breakpoint kept
    where the text has one."""

    OPENROUTER, SCHEMA, SYSTEM, SHARED, PROMPT = (
        ResponseSchemaTest.OPENROUTER, ResponseSchemaTest.SCHEMA, ResponseSchemaTest.SYSTEM,
        ResponseSchemaTest.SHARED, ResponseSchemaTest.PROMPT)
    AUDIO = b"RIFF a WAV file"
    _payload_sent = ResponseSchemaTest._payload_sent

    def test_the_audio_follows_the_text_as_an_input_audio_part(self) -> None:
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="m", api_key_env="K",
                                            base_url="https://api.example.com/v1", route_dialect=dialect_at("https://api.example.com/v1"))
        payload = self._payload_sent(provider, system=self.SYSTEM, schema=self.SCHEMA,
                                     audio=self.AUDIO)
        self.assertEqual(payload["messages"][1], {"role": "user", "content": [
            {"type": "text", "text": self.PROMPT},
            {"type": "input_audio", "input_audio": {
                "data": base64.b64encode(self.AUDIO).decode("ascii"), "format": "wav"}}]})

    def test_through_openrouter_the_breakpoint_stays_and_the_audio_comes_last(self) -> None:
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="openai/gpt-5.6-luna", api_key_env="K",
                                            base_url=self.OPENROUTER, route_dialect=dialect_at(self.OPENROUTER))
        payload = self._payload_sent(provider, system=self.SYSTEM, schema=self.SCHEMA,
                                     cached_prefix=len(self.SHARED), audio=self.AUDIO)
        parts = payload["messages"][1]["content"]
        self.assertEqual([one["type"] for one in parts], ["text", "text", "input_audio"])
        self.assertIn("prompt_cache_breakpoint", parts[0])


class StaleIdleConnectionTest(unittest.TestCase):
    URL = "http://desk.example:8341/v1/chat"

    def test_a_connection_the_peer_closed_while_idle_is_dropped_not_reused(self) -> None:
        """The server's keep-alive timeout closes an idle pooled socket; the
        next check-out finds it closed and opens a fresh connection instead of
        sending a request into a dead socket (RemoteDisconnected after the
        send, charged to the endpoint as a provider error it never made)."""

        from evenwhen.core.provider_transport import _ChatTransport

        transport = _ChatTransport()

        class _StubConn:
            def __init__(self, *_args, **_kwargs):
                self.sock = None
                self.timeout = None

            def request(self, *_a, **_kw):
                pass

            def getresponse(self):
                return mock.Mock(status=200, read=mock.Mock(return_value=b"ok"),
                                 getheaders=mock.Mock(return_value=[]))

            def close(self):
                if self.sock is not None:
                    self.sock.close()
                    self.sock = None

        ours, peer = socket.socketpair()
        with mock.patch("evenwhen.core.provider_transport.http.client.HTTPConnection", _StubConn):
            transport.post(self.URL, {}, b"{}", timeout=1)
            [pooled] = next(iter(transport._idle.values()))
            pooled.sock = ours
            # Alive while the peer holds its end: the connection is reused.
            transport.post(self.URL, {}, b"{}", timeout=1)
            self.assertEqual(transport.stats()["reused_total"], 1)
            # The peer closes it while idle: the next check-out drops it and opens anew.
            peer.close()
            transport.post(self.URL, {}, b"{}", timeout=1)
        stats = transport.stats()
        self.assertEqual(stats["opened_total"], 2)
        self.assertEqual(stats["reused_total"], 1)
        self.assertEqual(stats["stale_dropped_total"], 1)
        self.assertEqual(stats["idle_total"], 1)


class RouterReasoningOffTest(unittest.TestCase):
    def test_router_requests_disable_thinking_for_both_model_dialects(self):
        for model in ("deepseek/deepseek-v4.1-flash", "openai/gpt-5.6-luna"):
            with self.subTest(model=model):
                provider = OpenAICompatibleProvider(
                    keys=os.environ.get, model=model, api_key_env="K", base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"))
                with mock.patch.object(_ChatTransport, "post", return_value=(200, b"{}", {})) as post:
                    provider._post_chat(api_key="test", payload={"model": model})
                payload = json.loads(post.call_args.args[2])
                self.assertEqual(payload["reasoning"], {"enabled": False})
                self.assertEqual(provider.to_run_parameters()["reasoning"], payload["reasoning"])

    def test_router_reasoning_off_does_not_leak_to_another_endpoint(self):
        provider = OpenAICompatibleProvider(
            keys=os.environ.get, model="m", api_key_env="K", base_url="https://example.com/openrouter.ai", route_dialect=dialect_at("https://example.com/openrouter.ai"))
        with mock.patch.object(_ChatTransport, "post", return_value=(200, b"{}", {})) as post:
            provider._post_chat(api_key="test", payload={"model": "m"})
        self.assertNotIn("reasoning", json.loads(post.call_args.args[2]))
        self.assertNotIn("reasoning", provider.to_run_parameters())


class RoutingSessionAndChargeTest(unittest.TestCase):
    """What a call sends and records, per route: an OpenRouter call carries its
    routing session and asks for its charge, and records both; a call to any
    other endpoint carries neither."""

    ROUTES = {"openrouter": "https://openrouter.ai/api/v1",
              "direct": "https://api.example.com/v1"}
    BODY = json.dumps({
        "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 7, "total_tokens": 107,
                  "cost": 0.0042,
                  "prompt_tokens_details": {"cached_tokens": 60, "cache_write_tokens": 30}},
    }).encode()

    def _call(self, route: str, session: str | None):
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="openai/gpt-5.6-luna", api_key_env="K",
                                            base_url=self.ROUTES[route], route_dialect=dialect_at(self.ROUTES[route]))
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post", return_value=(200, self.BODY, {})
        ) as post:
            completion = provider.complete_with_metadata("prompt", system="s", session=session)
        return json.loads(post.call_args.args[2]), completion, provider

    def test_the_session_is_sent_on_openrouter_only(self) -> None:
        session = routing_session("run", "episode")
        sent, completion, _ = self._call("openrouter", session)
        self.assertEqual(sent["session_id"], session)
        self.assertEqual(completion.routing_session, session)
        sent, completion, _ = self._call("direct", session)
        self.assertNotIn("session_id", sent)
        self.assertIsNone(completion.routing_session)

    def test_a_call_with_no_session_sends_none(self) -> None:
        sent, completion, _ = self._call("openrouter", None)
        self.assertNotIn("session_id", sent)
        self.assertIsNone(completion.routing_session)

    def test_usage_accounting_is_asked_for_on_openrouter_only(self) -> None:
        sent, _, provider = self._call("openrouter", None)
        self.assertEqual(sent["usage"], {"include": True})
        sent, _, provider = self._call("direct", None)
        self.assertNotIn("usage", sent)
        for route in self.ROUTES:
            self.assertNotIn("usage", self._call(route, None)[2].to_run_parameters())

    def test_a_charge_in_a_direct_routes_usage_is_not_recorded(self) -> None:
        """Only OpenRouter's ``usage.cost`` is a charge this ledger reads."""
        _, completion, _ = self._call("direct", None)
        self.assertIsNone(completion.charge_usd)

    def _charged(self, **usage: object) -> ProviderCompletion:
        """A call on OpenRouter whose usage states ``usage`` beside its tokens."""
        body = json.dumps({"choices": [{"message": {"content": "hi"}}],
                           "usage": {"prompt_tokens": 1, "completion_tokens": 1,
                                     **usage}}).encode()
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="m", api_key_env="K",
                                            base_url=self.ROUTES["openrouter"], route_dialect=dialect_at(self.ROUTES["openrouter"]))
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
                _ChatTransport, "post", return_value=(200, body, {})):
            return provider.complete_with_metadata("p", system="s")

    def test_a_malformed_charge_is_no_charge_and_the_call_stands(self) -> None:
        """The call was paid for whatever its usage says: a charge that is not
        a non-negative number is recorded as none, and nothing raises. A call
        on the account's own upstream key whose upstream cost is not stated has
        no whole charge either."""
        for usage in ({"cost": "0.01"}, {"cost": -0.01}, {"cost": True}, {"cost": None},
                      {"cost": 0.01, "is_byok": True,
                       "cost_details": {"upstream_inference_cost": "x"}},
                      {"cost": 0.01, "is_byok": True}):
            with self.subTest(usage=usage):
                completion = self._charged(**usage)
                self.assertEqual(completion.output, "hi")
                self.assertIsNone(completion.charge_usd)

    def test_the_charge_and_session_reach_the_call_log(self) -> None:
        session = routing_session("run", "episode")
        _, completion, _ = self._call("openrouter", session)
        self.assertEqual(completion.charge_usd, 0.0042)
        row = call_record(stage="judge", unit_id="judge_0001", attempt=1, max_attempts=1,
                          status=STATUS_ACCEPTED, request=CallRequest("prompt"),
                          completion=completion).to_dict()
        self.assertEqual((row["charge_usd"], row["routing_session"]), (0.0042, session))

    def test_an_ordinary_call_is_charged_its_cost_once(self) -> None:
        """OpenRouter states the upstream's cost on every call; on a call on
        its own key that is the same money as ``cost``, so the charge is the
        cost alone."""
        completion = self._charged(
            cost=2.02e-05, is_byok=False,
            cost_details={"upstream_inference_cost": 2.02e-05,
                          "upstream_inference_prompt_cost": 5.8e-06,
                          "upstream_inference_completions_cost": 1.44e-05})
        self.assertEqual(completion.charge_usd, 2.02e-05)
        self.assertEqual((completion.cost_usd, completion.is_byok, completion.upstream_cost_usd),
                         (2.02e-05, False, 2.02e-05))

    def test_a_call_on_the_operators_own_upstream_key_is_charged_both_parts(self) -> None:
        completion = self._charged(cost=0.01, is_byok=True,
                                   cost_details={"upstream_inference_cost": 0.2})
        self.assertAlmostEqual(completion.charge_usd, 0.21)
        self.assertEqual((completion.cost_usd, completion.is_byok, completion.upstream_cost_usd),
                         (0.01, True, 0.2))

    def test_the_charges_parts_reach_the_call_log(self) -> None:
        for is_byok, charge in ((False, 0.01), (True, 0.21)):
            completion = self._charged(cost=0.01, is_byok=is_byok,
                                       cost_details={"upstream_inference_cost": 0.2})
            row = call_record(stage="judge", unit_id="judge_0001", attempt=1, max_attempts=1,
                              status=STATUS_ACCEPTED, request=CallRequest("p"),
                              completion=completion).to_dict()
            with self.subTest(is_byok=is_byok):
                self.assertEqual(
                    {key: row[key] for key in ("cost_usd", "is_byok", "upstream_cost_usd")},
                    {"cost_usd": 0.01, "is_byok": is_byok, "upstream_cost_usd": 0.2})
                self.assertAlmostEqual(row["charge_usd"], charge)

    def test_a_response_stating_no_charge_records_none(self) -> None:
        body = json.dumps({"choices": [{"message": {"content": "hi"}}],
                           "usage": {"prompt_tokens": 1, "completion_tokens": 1}}).encode()
        provider = OpenAICompatibleProvider(keys=os.environ.get, model="m", api_key_env="K",
                                            base_url=self.ROUTES["direct"], route_dialect=dialect_at(self.ROUTES["direct"]))
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
                _ChatTransport, "post", return_value=(200, body, {})):
            self.assertIsNone(provider.complete_with_metadata("p", system="s").charge_usd)

    def test_the_session_is_opaque_and_one_per_set_of_ids(self) -> None:
        one = routing_session("01RUN", "pass", "refund-episode-3")
        self.assertEqual(one, routing_session("01RUN", "pass", "refund-episode-3"))
        self.assertNotEqual(one, routing_session("01RUN", "other pass", "refund-episode-3"))
        self.assertNotIn("refund", one)
        self.assertLessEqual(len(one), 256)
        with self.assertRaises(ValueError):
            routing_session("01RUN", "")


class PromptCachingRequestTest(unittest.TestCase):
    """What a call sends about the prompt cache, per route. Through
    OpenRouter, an OpenAI model of GPT-5.6 or later caches only at a
    breakpoint a call marks: a call marks one at the end of the beginning
    other prompts share, and a call that names none marks none, so it writes
    nothing. Every other route and model is sent the prompt as one text."""

    OPENROUTER = "https://openrouter.ai/api/v1"
    SHARED = "the prompt's opening\n\n"
    PROMPT = SHARED + "the question"
    BODY = json.dumps({"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": 1, "completion_tokens": 1}}).encode()

    def _sent(self, model: str, base_url: str, cached_prefix: int = 0,
              reasoning_effort: str = "none", **earlier) -> dict:
        provider = OpenAICompatibleProvider(keys=os.environ.get, model=model, api_key_env="K", base_url=base_url, route_dialect=dialect_at(base_url),
                                            reasoning_effort=reasoning_effort)
        with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
                _ChatTransport, "post", return_value=(200, self.BODY, {})) as post:
            provider.complete_with_metadata(self.PROMPT, system="s", session="s",
                                            cached_prefix=cached_prefix, **earlier)
        return json.loads(post.call_args.args[2])

    def test_a_call_marks_each_earlier_breakpoint_in_order_before_the_shared_beginning(self):
        """A shorter beginning other prompts share is marked too, each text ending
        where a breakpoint is, the texts joined the prompt."""
        explicit = {"prompt_cache_breakpoint": {"mode": "explicit"}}
        sent = self._sent("openai/gpt-5.6-luna", self.OPENROUTER, len(self.SHARED),
                          earlier_breakpoints=(4,))
        self.assertEqual(sent["prompt_cache_options"], {"mode": "explicit"})
        self.assertEqual(sent["messages"][1]["content"], [
            {"type": "text", "text": "the ", **explicit},
            {"type": "text", "text": "prompt's opening\n\n", **explicit},
            {"type": "text", "text": "the question"}])
        alone = self._sent("openai/gpt-5.6-luna", self.OPENROUTER, earlier_breakpoints=(4,))
        self.assertEqual(alone["messages"][1]["content"], [
            {"type": "text", "text": "the ", **explicit},
            {"type": "text", "text": self.PROMPT[4:]}])

    def test_a_call_marks_at_most_four_breakpoints_the_longest_kept(self):
        sent = self._sent("openai/gpt-5.6-luna", self.OPENROUTER, len(self.SHARED),
                          earlier_breakpoints=(1, 2, 3, 4, 4, 5))
        texts = [part["text"] for part in sent["messages"][1]["content"]]
        self.assertEqual(texts, ["the", " ", "p", "rompt's opening\n\n", "the question"])
        self.assertEqual(sum("prompt_cache_breakpoint" in one
                             for one in sent["messages"][1]["content"]), 4)

    def test_no_earlier_breakpoint_sends_exactly_the_one_breakpoint_call(self):
        for cached_prefix in (0, len(self.SHARED)):
            with self.subTest(cached_prefix=cached_prefix):
                self.assertEqual(
                    self._sent("openai/gpt-5.6-luna", self.OPENROUTER, cached_prefix,
                               earlier_breakpoints=()),
                    self._sent("openai/gpt-5.6-luna", self.OPENROUTER, cached_prefix))

    def test_a_gemini_call_marks_only_the_shared_beginning(self):
        """OpenRouter caches a Gemini call only at its last breakpoint, so an
        earlier one is not marked."""
        for cached_prefix in (0, len(self.SHARED)):
            with self.subTest(cached_prefix=cached_prefix):
                self.assertEqual(
                    self._sent("google/gemini-3.8-flash", self.OPENROUTER, cached_prefix,
                               reasoning_effort="low", earlier_breakpoints=(4,)),
                    self._sent("google/gemini-3.8-flash", self.OPENROUTER, cached_prefix,
                               reasoning_effort="low"))

    def test_an_earlier_breakpoint_on_a_route_that_caches_of_its_own_accord_sends_one_text(self):
        sent = self._sent("openai/gpt-5.6-luna", "https://api.openai.com/v1", len(self.SHARED),
                          earlier_breakpoints=(4,))
        self.assertEqual(sent["messages"][1]["content"], self.PROMPT)

    def test_a_call_marks_a_breakpoint_where_the_beginning_other_prompts_share_ends(self):
        sent = self._sent("openai/gpt-5.6-luna", self.OPENROUTER, len(self.SHARED))
        self.assertEqual(sent["prompt_cache_options"], {"mode": "explicit"})
        self.assertEqual(sent["messages"][1]["content"], [
            {"type": "text", "text": self.SHARED,
             "prompt_cache_breakpoint": {"mode": "explicit"}},
            {"type": "text", "text": "the question"}])
        self.assertEqual(sent["session_id"], "s")

    def test_a_call_naming_no_shared_beginning_marks_none_and_so_writes_no_cache(self):
        for cached_prefix in (0, len(self.PROMPT)):
            with self.subTest(cached_prefix=cached_prefix):
                sent = self._sent("openai/gpt-5.6-luna", self.OPENROUTER, cached_prefix)
                self.assertEqual(sent["prompt_cache_options"], {"mode": "explicit"})
                self.assertEqual(sent["messages"][1]["content"], self.PROMPT)

    def test_every_other_route_and_model_is_sent_the_prompt_as_one_text(self):
        for model, base_url in (("openai/gpt-5.6-luna", "https://api.example.com/v1"),
                                ("gpt-5.6-luna", "https://api.openai.com/v1"),
                                ("openai/gpt-5.5", self.OPENROUTER),
                                ("deepseek/deepseek-v4.1-flash", self.OPENROUTER),
                                ("anthropic/claude-sonnet-4", self.OPENROUTER)):
            with self.subTest(model=model, base_url=base_url):
                sent = self._sent(model, base_url, len(self.SHARED))
                self.assertNotIn("prompt_cache_options", sent)
                self.assertEqual(sent["messages"][1]["content"], self.PROMPT)

    def test_a_gemini_call_marks_its_breakpoint_as_cache_control(self):
        """Gemini, through OpenRouter, reads nothing from its implicit cache,
        so its shared beginning is marked as OpenRouter marks it for Gemini,
        and nothing else of OpenAI's explicit mode is sent."""
        sent = self._sent("google/gemini-3.8-flash", self.OPENROUTER, len(self.SHARED),
                          reasoning_effort="low")
        self.assertNotIn("prompt_cache_options", sent)
        self.assertEqual(sent["messages"][1]["content"], [
            {"type": "text", "text": self.SHARED, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "the question"}])
        self.assertEqual(self._sent("google/gemini-3.8-flash", self.OPENROUTER,
                                    reasoning_effort="low")["messages"][1][
            "content"], self.PROMPT)

    def test_the_models_that_cache_by_breakpoint_are_openais_from_gpt_5_6_and_gemini(self):
        for model, caches in (("openai/gpt-5.6-luna", True), ("openai/gpt-5.6", True),
                              ("openai/gpt-5.10-mini", True), ("openai/gpt-6", True),
                              ("google/gemini-3.8-flash", True),
                              ("openai/gpt-5.5", False), ("openai/gpt-5", False),
                              ("openai/gpt-4.1", False), ("openai/o4-mini", False),
                              ("acme/gpt-5.6", False), ("gpt-5.6-luna", False),
                              ("google/gemma-4", False)):
            with self.subTest(model=model):
                self.assertIs(breakpoint_mark(model, dialect_at(self.OPENROUTER)) is not None, caches)
        self.assertIsNone(breakpoint_mark("openai/gpt-5.6-luna", dialect_at("https://api.openai.com/v1")))
