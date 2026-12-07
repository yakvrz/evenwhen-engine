"""The agent's calls, its instructions and the tools it was given, read from
its spans: OpenTelemetry's GenAI conventions and OpenInference's, in OTLP's
JSON form and in protobuf, gzipped or not, and posted to the receiver a run
listens on."""
from __future__ import annotations

import contextlib
import gzip
import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest

from evenwhen.authoring.conversation import Instructions
from evenwhen.episodes.receiver import TRACES_PATH, Receiver
from evenwhen.episodes.traces import (
    FAULT_RAN,
    calls_of,
    fault_marks_of,
    instructions_of,
    model_calls_of,
    read_json,
    read_request,
    services_of,
    tools_of,
    trace_id_of,
)
from otlp_payloads import (
    gen_ai_model_call,
    gen_ai_tool,
    openinference_model_call,
    openinference_tool,
    protobuf,
    request,
    tool_span,
)

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
OTHER = "0af7651916cd43dd8448eb211c80319c"


def _both_forms(spans):
    yield read_request(json.dumps(request(spans)).encode(), content_type="application/json")
    yield read_request(protobuf(spans), content_type="application/x-protobuf")


def test_a_gen_ai_tool_span_is_a_call_with_its_arguments_and_result():
    spans = [gen_ai_tool(trace_id=TRACE, tool="cancel_order", arguments={"order_id": "O-1"},
                         result={"status": "cancelled"})]
    for read in _both_forms(spans):
        assert [span.trace_id for span in read] == [TRACE]
        assert calls_of(read) == [{"name": "cancel_order", "arguments": {"order_id": "O-1"},
                                     "result": {"status": "cancelled"}, "error": None}]


def test_an_openinference_tool_span_is_a_call_with_its_input_and_output():
    spans = [openinference_tool(trace_id=TRACE, tool="look_up_order",
                                arguments={"order_id": "O-1"}, result={"status": "active"})]
    for read in _both_forms(spans):
        assert calls_of(read) == [{"name": "look_up_order", "arguments": {"order_id": "O-1"},
                                     "result": {"status": "active"}, "error": None}]


def test_an_openinference_value_is_read_as_json_only_where_its_mime_type_declares_it():
    """A value whose type is not given is plain text, as the conventions
    take it: an output of ``4411`` or ``true`` is that text, never a number
    or a boolean."""
    spans = [openinference_tool(trace_id=TRACE, tool="look_up_order", arguments="O-1",
                                result="4411"),
             openinference_tool(trace_id=TRACE, tool="is_open", arguments="true",
                                result="true", start=2)]
    for read in _both_forms(spans):
        assert [(one["arguments"], one["result"]) for one in calls_of(read)] == [
            ("O-1", "4411"), ("true", "true")]


def test_openinference_tool_parameters_are_the_tools_definition_and_never_its_arguments():
    spans = [tool_span(trace_id=TRACE, name="look_up_order", attributes={
        "openinference.span.kind": "TOOL", "tool.name": "look_up_order",
        "tool.parameters": json.dumps({"type": "object", "properties": {}})})]
    (call,) = calls_of(read_json(request(spans)))
    assert call["arguments"] is None and call["result"] is None


@pytest.mark.parametrize("failing", [{"error": "the order is locked"},
                                     {"exception": "the order is locked"}])
def test_a_tool_span_with_an_error_status_or_an_exception_is_a_call_that_failed(failing):
    for make in (gen_ai_tool, openinference_tool):
        spans = [make(trace_id=TRACE, tool="cancel_order", arguments={"order_id": "O-1"},
                      result={"status": "cancelled"}, **failing)]
        for read in _both_forms(spans):
            (call,) = calls_of(read)
            assert (call["error"], call["result"]) == ("the order is locked", None)


def test_a_tool_span_without_content_is_a_call_without_arguments_or_result():
    """Several frameworks record no arguments or results unless content
    capture is on: the call stands, and what it lacks is left for the run to
    say."""
    (call,) = calls_of(read_json(request([gen_ai_tool(trace_id=TRACE,
                                                          tool="cancel_order")])))
    assert (call["name"], call["arguments"], call["result"]) == ("cancel_order", None, None)


def test_spans_that_are_not_tool_calls_are_no_call_and_calls_keep_their_order():
    spans = [gen_ai_tool(trace_id=TRACE, tool="cancel_order", start=30),
             tool_span(trace_id=TRACE, name="chat gpt-4o", start=10,
                       attributes={"gen_ai.operation.name": "chat"}),
             openinference_tool(trace_id=TRACE, tool="look_up_order", start=20)]
    for read in _both_forms(spans):
        assert [one["name"] for one in calls_of(read)] == ["look_up_order", "cancel_order"]


def test_arguments_that_are_not_json_are_kept_as_recorded():
    spans = [tool_span(trace_id=TRACE, name="t", attributes={
        "gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "search",
        "gen_ai.tool.call.arguments": "order O-1", "gen_ai.tool.call.result": "3"})]
    (call,) = calls_of(read_json(request(spans)))
    assert (call["arguments"], call["result"]) == ("order O-1", 3)


def test_a_gen_ai_model_call_gives_its_model_and_the_tokens_it_used():
    spans = [
        gen_ai_model_call(trace_id=TRACE, start=2, request_model="gpt-4o",
                          response_model="gpt-4o-2024-08-06", usage_input_tokens=1200,
                          usage_output_tokens=80, usage_cache_read_input_tokens=1000,
                          usage_cache_creation_input_tokens=150),
        gen_ai_model_call(trace_id=TRACE, start=1, operation="text_completion",
                          request_model="gpt-4o", usage_input_tokens="40",
                          usage_output_tokens=5)]
    for read in _both_forms(spans):
        assert model_calls_of(read) == [
            {"model": "gpt-4o", "input_tokens": 40, "output_tokens": 5},
            {"model": "gpt-4o-2024-08-06", "input_tokens": 1200, "output_tokens": 80,
             "cache_hit_tokens": 1000, "cache_write_tokens": 150}]


def test_an_openinference_model_call_gives_its_model_and_the_tokens_it_used():
    spans = [openinference_model_call(trace_id=TRACE, model_name="claude-x",
                                      token_count_prompt=900, token_count_completion=60,
                                      token_count_prompt_details_cache_read=700,
                                      token_count_prompt_details_cache_write=100)]
    for read in _both_forms(spans):
        assert model_calls_of(read) == [
            {"model": "claude-x", "input_tokens": 900, "output_tokens": 60,
             "cache_hit_tokens": 700, "cache_write_tokens": 100}]


def test_a_count_a_model_call_does_not_give_is_not_known_and_other_spans_are_no_model_call():
    spans = [gen_ai_model_call(trace_id=TRACE, start=1),
             gen_ai_model_call(trace_id=TRACE, start=2, operation="invoke_agent",
                               request_model="gpt-4o", usage_input_tokens=5000,
                               usage_output_tokens=300),
             openinference_model_call(trace_id=TRACE, start=3, kind="AGENT",
                                      token_count_prompt=5000),
             gen_ai_tool(trace_id=TRACE, tool="cancel_order", start=4)]
    for read in _both_forms(spans):
        assert model_calls_of(read) == [{"model": None}]


SERVICE = {"service.name": "order-desk", "service.version": "2.4.1",
           "deployment.environment": "staging"}


def test_a_span_keeps_the_attributes_of_the_resource_it_came_under():
    spans = [gen_ai_tool(trace_id=TRACE, tool="cancel_order")]
    for read in (read_json(request(spans, SERVICE)),
                 read_request(protobuf(spans, SERVICE), content_type="application/x-protobuf"),
                 read_request(protobuf(spans, SERVICE, resource_last=True),
                              content_type="application/x-protobuf")):
        assert [span.resource for span in read] == [SERVICE]
    assert [span.resource for span in read_json(request(spans))] == [{}]


def test_a_mutants_marks_are_each_kept_once_as_its_spans_carry_them_in_order():
    spans = [tool_span(trace_id=TRACE, name="refund", start=3, attributes={FAULT_RAN: True}),
             tool_span(trace_id=TRACE, name="cancel", start=1,
                       attributes={FAULT_RAN: ["cancels_only_once_confirmed"]}),
             tool_span(trace_id=TRACE, name="cancel", start=2,
                       attributes={FAULT_RAN: ["cancels_only_once_confirmed"]}),
             tool_span(trace_id=TRACE, name="look_up", start=4)]
    for read in _both_forms(spans):
        assert fault_marks_of(read) == [["cancels_only_once_confirmed"], True]
        assert fault_marks_of(read[3:]) == []


def test_the_services_of_spans_are_each_named_once_with_their_version_in_order():
    def spans_under(resource, start):
        return read_json(request([gen_ai_tool(trace_id=TRACE, tool="t", start=start)],
                                 resource))

    read = [*spans_under(SERVICE, 3), *spans_under({"service.name": "gateway"}, 1),
            *spans_under(SERVICE, 4), *spans_under({"service.version": "9"}, 5),
            *spans_under({"service.name": " ", "host.name": "a"}, 2)]
    assert services_of(read) == [{"name": "gateway", "version": None},
                                 {"name": "order-desk", "version": "2.4.1"},
                                 {"name": None, "version": "9"}]
    assert services_of(spans_under({}, 1)) == []


POLICY ="Refunds take five business days."
CLOCK = "The clock reads 2026-01-05 09:30."


def _chat(start, **attributes):
    return tool_span(trace_id=TRACE, name="chat gpt-4o", start=start,
                     attributes={"gen_ai.operation.name": "chat", **attributes})


def test_a_gen_ai_span_carries_the_text_parts_of_its_system_instructions():
    parts = [{"type": "text", "content": POLICY}, {"type": "image", "uri": "a.png"},
             {"type": "text", "content": CLOCK}]
    for read in _both_forms([_chat(1, **{"gen_ai.system_instructions": json.dumps(parts)})]):
        assert instructions_of(read) == f"{POLICY}\n\n{CLOCK}"


def test_system_instructions_held_as_a_plain_string_or_a_structured_list_are_read():
    assert instructions_of(read_json(request([
        _chat(1, **{"gen_ai.system_instructions": POLICY})]))) == POLICY
    structured = _chat(1)
    structured["attributes"].append({"key": "gen_ai.system_instructions", "value": {
        "arrayValue": {"values": [{"kvlistValue": {"values": [
            {"key": "type", "value": {"stringValue": "text"}},
            {"key": "content", "value": {"stringValue": POLICY}}]}}]}}})
    assert instructions_of(read_json(request([structured]))) == POLICY


def test_a_text_a_span_carries_under_two_conventions_is_read_once():
    messages = [{"role": "system", "parts": [{"type": "text", "content": POLICY}]}]
    span = _chat(1, **{"gen_ai.system_instructions": POLICY,
                       "gen_ai.input.messages": json.dumps(messages)})
    assert instructions_of(read_json(request([span]))) == POLICY


def test_a_gen_ai_span_carries_the_text_parts_of_the_system_messages_of_its_input():
    messages = [
        {"role": "system", "parts": [{"type": "text", "content": POLICY},
                                     {"type": "text", "content": CLOCK}]},
        {"role": "user", "parts": [{"type": "text", "content": "Cancel it."}]},
        {"role": "assistant", "parts": [{"type": "tool_call", "id": "c1",
                                         "name": "cancel_order", "arguments": {}}]},
        {"role": "tool", "parts": [{"type": "tool_call_response", "id": "c1",
                                    "response": {"status": "cancelled"}}]},
        {"role": "system", "parts": [{"type": "text", "content": "Be brief."}]}]
    span = _chat(1, **{"gen_ai.input.messages": json.dumps(messages)})
    for read in _both_forms([span]):
        assert instructions_of(read) == f"{POLICY}\n\n{CLOCK}\n\nBe brief."


def test_an_openinference_span_carries_the_text_parts_of_a_multipart_system_message():
    span = tool_span(trace_id=TRACE, name="ChatAnthropic", attributes={
        "openinference.span.kind": "LLM",
        "llm.input_messages.0.message.role": "system",
        "llm.input_messages.0.message.contents.1.message_content.type": "image",
        "llm.input_messages.0.message.contents.1.message_content.image.image.url": "a.png",
        "llm.input_messages.0.message.contents.2.message_content.type": "text",
        "llm.input_messages.0.message.contents.2.message_content.text": CLOCK,
        "llm.input_messages.0.message.contents.0.message_content.type": "text",
        "llm.input_messages.0.message.contents.0.message_content.text": POLICY,
        "llm.input_messages.1.message.role": "user",
        "llm.input_messages.1.message.contents.0.message_content.type": "text",
        "llm.input_messages.1.message.contents.0.message_content.text": "Cancel it."})
    for read in _both_forms([span]):
        assert instructions_of(read) == f"{POLICY}\n\n{CLOCK}"


def test_an_openinference_span_carries_the_system_messages_of_its_input_in_order():
    messages = {}
    for index, role, content in [(0, "system", POLICY), (1, "user", "Cancel it."),
                                 (2, "system", CLOCK), (10, "system", "Be brief.")]:
        messages[f"llm.input_messages.{index}.message.role"] = role
        messages[f"llm.input_messages.{index}.message.content"] = content
    span = tool_span(trace_id=TRACE, name="ChatOpenAI", attributes={
        "openinference.span.kind": "LLM", **messages})
    for read in _both_forms([span]):
        assert instructions_of(read) == f"{POLICY}\n\n{CLOCK}\n\nBe brief."


def test_each_distinct_text_of_a_turns_spans_is_kept_once_in_the_order_its_spans_started():
    told = json.dumps([{"type": "text", "content": POLICY}])
    spans = [_chat(3, **{"gen_ai.system_instructions": told}),
             _chat(1, **{"gen_ai.system_instructions": json.dumps(
                 [{"type": "text", "content": CLOCK}])}),
             gen_ai_tool(trace_id=TRACE, tool="cancel_order", start=2),
             _chat(4, **{"gen_ai.system_instructions": told})]
    for read in _both_forms(spans):
        assert instructions_of(read) == f"{CLOCK}\n\n{POLICY}"


def test_spans_that_carry_no_instructions_carry_none():
    spans = [_chat(1), gen_ai_tool(trace_id=TRACE, tool="cancel_order", start=2),
             _chat(3, **{"gen_ai.system_instructions": json.dumps([])})]
    assert instructions_of(read_json(request(spans))) == ""


CANCEL = {"type": "function", "name": "cancel_order",
          "description": "Cancels an order\n  that has not shipped.",
          "parameters": {"type": "object", "properties": {
              "order_id": {"type": "string", "description": "The order's number."},
              "reason": {"type": "string"}}}}
#: The tool as the spans give it.
CANCEL_READ = {"name": "cancel_order", "description": "Cancels an order that has not shipped.",
               "parameters": [{"name": "order_id", "description": "The order's number."},
                              {"name": "reason", "description": ""}]}
#: The tool as the instructions write it.
CANCEL_WRITTEN = ("Tool cancel_order: Cancels an order that has not shipped.\n"
                  "- order_id: The order's number.\n- reason")
LOOKUP_READ = {"name": "lookup_order", "description": "", "parameters": []}


def test_a_gen_ai_span_carries_its_tools_apart_from_its_instructions():
    lookup = {"type": "function", "name": "lookup_order"}
    span = _chat(1, **{"gen_ai.system_instructions": POLICY,
                       "gen_ai.tool.definitions": json.dumps([CANCEL, lookup])})
    for read in _both_forms([span]):
        assert instructions_of(read) == POLICY
        assert tools_of(read) == [CANCEL_READ, LOOKUP_READ]


def test_a_responses_instructions_write_its_tools_after_its_words():
    told = Instructions(POLICY, [CANCEL_READ, LOOKUP_READ])
    assert told.text == f"{POLICY}\n\n{CANCEL_WRITTEN}\n\nTool lookup_order"
    assert Instructions("", [LOOKUP_READ]).text == "Tool lookup_order"
    assert Instructions(POLICY).text == POLICY


def test_tool_definitions_held_as_a_structured_list_are_read():
    structured = _chat(1)
    structured["attributes"].append({"key": "gen_ai.tool.definitions", "value": {
        "arrayValue": {"values": [{"kvlistValue": {"values": [
            {"key": "type", "value": {"stringValue": "function"}},
            {"key": "name", "value": {"stringValue": "cancel_order"}},
            {"key": "description", "value": {"stringValue": "Cancels an order."}}]}}]}}})
    assert tools_of(read_json(request([structured]))) == [
        {"name": "cancel_order", "description": "Cancels an order.", "parameters": []}]


def test_an_openinference_span_carries_its_tools_from_their_names_descriptions_and_schemas():
    span = tool_span(trace_id=TRACE, name="ChatOpenAI", attributes={
        "openinference.span.kind": "LLM",
        "llm.input_messages.0.message.role": "system",
        "llm.input_messages.0.message.content": POLICY,
        "llm.tools.1.tool.json_schema": json.dumps(
            {"name": "lookup_order", "input_schema": {"type": "object", "properties": {
                "order_id": {"type": "string", "description": "The order's number."}}}}),
        "llm.tools.0.tool.name": "cancel_order",
        "llm.tools.0.tool.json_schema": json.dumps({"type": "function", "function": {
            "name": "cancel_order", "description": CANCEL["description"],
            "parameters": CANCEL["parameters"]}})})
    for read in _both_forms([span]):
        assert instructions_of(read) == POLICY
        assert tools_of(read) == [CANCEL_READ, {**LOOKUP_READ, "parameters": [
            {"name": "order_id", "description": "The order's number."}]}]


def test_a_tool_a_span_defines_under_two_conventions_is_read_once():
    span = _chat(1, **{"gen_ai.tool.definitions": json.dumps([CANCEL]),
                       "llm.tools.0.tool.name": "cancel_order",
                       "llm.tools.0.tool.description": CANCEL["description"],
                       "llm.tools.0.tool.json_schema": json.dumps(
                           {"type": "function", "function": CANCEL})})
    assert tools_of(read_json(request([span]))) == [CANCEL_READ]


def test_the_tools_of_a_turns_spans_are_kept_once():
    defined = json.dumps([CANCEL])
    spans = [_chat(1, **{"gen_ai.system_instructions": POLICY,
                         "gen_ai.tool.definitions": defined}),
             gen_ai_tool(trace_id=TRACE, tool="cancel_order", start=2),
             _chat(3, **{"gen_ai.system_instructions": POLICY,
                         "gen_ai.tool.definitions": defined})]
    read = read_json(request(spans))
    assert (instructions_of(read), tools_of(read)) == (POLICY, [CANCEL_READ])


def test_a_gzipped_request_is_read_and_a_malformed_one_refused():
    body = gzip.compress(protobuf([gen_ai_tool(trace_id=TRACE, tool="cancel_order")]))
    (span,) = read_request(body, content_type="application/x-protobuf",
                           content_encoding="gzip")
    assert span.name == "execute_tool cancel_order"
    with pytest.raises(ValueError, match="says gzip"):
        read_request(b"not gzip", content_type="application/json", content_encoding="gzip")
    with pytest.raises(ValueError, match="not an OTLP trace request"):
        read_request(b"\x0a\xff", content_type="application/x-protobuf")
    with pytest.raises(ValueError, match="application/x-protobuf or application/json"):
        read_request(b"{}", content_type="text/plain")


def test_the_trace_id_is_the_one_the_traceparent_carries():
    assert trace_id_of(f"00-{TRACE}-00f067aa0ba902b7-01") == TRACE


@contextlib.contextmanager
def _receiving(**kwargs):
    receiver = Receiver(port=0, **kwargs).start()
    try:
        yield receiver
    finally:
        receiver.stop()


def _post(receiver, body, content_type, path=TRACES_PATH, encoding=None, headers=None):
    sent = {"Content-Type": content_type, **(headers or {})}
    if encoding:
        sent["Content-Encoding"] = encoding
    asked = urllib.request.Request(f"http://127.0.0.1:{receiver.port}{path}", data=body,
                                   headers=sent, method="POST")
    try:
        with urllib.request.urlopen(asked, timeout=5) as answered:
            return answered.status
    except urllib.error.HTTPError as exc:
        return exc.code


def _raw(receiver, head: bytes, body: bytes = b"") -> int:
    """One request written by hand, as a sender that breaks the protocol
    would: the status line of the answer, or 0 where none came."""
    with socket.create_connection(("127.0.0.1", receiver.port), timeout=5) as conn:
        conn.sendall(head + body)
        answered = conn.recv(200)
    return int(answered.split(b" ")[1]) if answered else 0


def test_the_receiver_keeps_the_spans_of_the_traces_turns_were_sent_under_and_counts_others():
    with _receiving(wait_seconds=1) as receiver:
        receiver.expect(TRACE)
        receiver.expect(OTHER)
        assert receiver.endpoint == f"http://127.0.0.1:{receiver.port}/v1/traces"
        assert _post(receiver, protobuf([gen_ai_tool(trace_id=TRACE, tool="cancel_order")]),
                     "application/x-protobuf") == 200
        assert _post(receiver, json.dumps(request([openinference_tool(
            trace_id=OTHER, tool="look_up_order")])).encode(), "application/json") == 200
        assert _post(receiver, gzip.compress(json.dumps(request([gen_ai_tool(
            trace_id=TRACE, tool="look_up_order", start=5)])).encode()),
            "application/json", encoding="gzip") == 200
        # A span under a trace no turn was sent under is counted and not kept.
        assert _post(receiver, protobuf([gen_ai_tool(trace_id="f" * 32, tool="x")]),
                     "application/x-protobuf") == 200
        assert _post(receiver, b"", "application/json", path="/v1/metrics") == 404
        taken = receiver.spans_for([TRACE])
        assert sorted(span.name for span in taken[TRACE]) == [
            "execute_tool cancel_order", "execute_tool look_up_order"]
        assert [span.name for span in receiver.spans_for([OTHER])[OTHER]] == ["look_up_order"]
        # A span of a trace already read is counted, not kept.
        assert _post(receiver, protobuf([gen_ai_tool(trace_id=TRACE, tool="late")]),
                     "application/x-protobuf") == 200
        assert (receiver.outside_any_turn, receiver.after_their_episode) == (1, 1)
        assert receiver._spans == {}


def test_a_turns_spans_sent_in_two_batches_are_all_taken_within_the_wait():
    """An exporter that sends every two seconds: one turn's model call comes in
    one batch and its tool call in the next, after every turn already has
    spans, and both are the turn's; the wait is the bound it is given."""
    with _receiving(wait_seconds=3) as receiver:
        for trace in (TRACE, OTHER):
            receiver.expect(trace)

        def batches():
            _post(receiver, protobuf([gen_ai_tool(trace_id=TRACE, tool="a"),
                                      gen_ai_tool(trace_id=OTHER, tool="b")]),
                  "application/x-protobuf")
            time.sleep(2)
            _post(receiver, protobuf([gen_ai_tool(trace_id=TRACE, tool="c")]),
                  "application/x-protobuf")

        sender = threading.Thread(target=batches)
        sender.start()
        began = time.monotonic()
        taken = receiver.spans_for([TRACE, OTHER])
        waited = time.monotonic() - began
        sender.join()
        assert [len(taken[TRACE]), len(taken[OTHER])] == [2, 1]
        assert receiver.after_their_episode == 0
        assert 3 <= waited < 5
    with _receiving(wait_seconds=0.3) as receiver:
        receiver.expect(TRACE)
        began = time.monotonic()
        assert receiver.spans_for([TRACE]) == {TRACE: []}
        assert 0.3 <= time.monotonic() - began < 2


@pytest.mark.parametrize("body, kind", [
    (b"{", "application/json"),
    (json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [{"status": 3}]}]}]}).encode(),
     "application/json"),
    (json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [{"attributes": 3}]}]}]}).encode(),
     "application/json"),
    (json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [{"attributes": [
        {"key": "a", "value": {"arrayValue": [1]}}]}]}]}]}).encode(), "application/json"),
    (json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [
        {"startTimeUnixNano": "soon"}]}]}]}).encode(), "application/json"),
    (b"\x0a\xff", "application/x-protobuf"),
    # A span whose trace id is a varint, and a scope that is a varint.
    (b"\x0a\x06\x12\x04\x08\x05\x10\x01", "application/x-protobuf"),
    (b"\x0a\x02\x10\x05", "application/x-protobuf"),
    (b"{}", "text/plain"),
])
def test_a_request_the_receiver_cannot_read_is_answered_400(body, kind):
    with _receiving() as receiver:
        assert _post(receiver, body, kind) == 400
        assert _post(receiver, b"{}", "application/json") == 200


def test_a_request_with_a_length_that_is_no_number_is_answered_400():
    with _receiving() as receiver:
        assert _raw(receiver, b"POST /v1/traces HTTP/1.1\r\nHost: x\r\n"
                              b"Content-Type: application/json\r\nContent-Length: many\r\n"
                              b"\r\n") == 400


def test_a_body_or_an_inflation_past_the_caps_is_answered_413(monkeypatch):
    from evenwhen.episodes import receiver as module

    monkeypatch.setattr(module, "MAX_BODY_BYTES", 1024)
    monkeypatch.setattr(module, "MAX_INFLATED_BYTES", 4096)
    with _receiving() as receiver:
        assert _post(receiver, b"{" + b" " * 2048 + b"}", "application/json") == 413
        bomb = gzip.compress(b" " * 100_000)
        assert len(bomb) < 1024
        assert _post(receiver, bomb, "application/json", encoding="gzip") == 413
        assert _raw(receiver, b"POST /v1/traces HTTP/1.1\r\nHost: x\r\n"
                              b"Content-Type: application/json\r\n"
                              b"Transfer-Encoding: chunked\r\n\r\n",
                    b"800\r\n" + b" " * 2048 + b"\r\n0\r\n\r\n") == 413


def test_a_chunked_request_is_read():
    body = json.dumps(request([gen_ai_tool(trace_id=TRACE, tool="cancel_order")])).encode()
    halves = [body[:20], body[20:]]
    chunked = b"".join(b"%x\r\n%s\r\n" % (len(part), part) for part in halves) + b"0\r\n\r\n"
    with _receiving(wait_seconds=1) as receiver:
        receiver.expect(TRACE)
        assert _raw(receiver, b"POST /v1/traces HTTP/1.1\r\nHost: x\r\n"
                              b"Content-Type: application/json\r\n"
                              b"Transfer-Encoding: chunked\r\n\r\n", chunked) == 200
        assert [span.name for span in receiver.spans_for([TRACE])[TRACE]] == [
            "execute_tool cancel_order"]


def test_the_receiver_listens_on_this_machine_alone_and_stops():
    receiver = Receiver(port=0).start()
    port = receiver.port
    assert receiver._server.server_address[0] == "127.0.0.1"
    receiver.stop()
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}{TRACES_PATH}", data=b"{}",
                               timeout=2)


def test_a_port_in_use_is_refused_naming_the_flag():
    with _receiving() as held, pytest.raises(ValueError) as refused:
        Receiver(port=held.port).start()
    assert "--otlp-port" in refused.value.cli_text


def test_an_agent_that_exports_nothing_is_waited_for_once_until_a_span_arrives():
    with _receiving(wait_seconds=0.5) as receiver:
        for trace in (TRACE, OTHER, "c" * 32):
            receiver.expect(trace)
        began = time.monotonic()
        receiver.spans_for([TRACE])
        assert time.monotonic() - began >= 0.5
        # Not waited for: it returns in less than the wait it would take.
        began = time.monotonic()
        assert receiver.spans_for([OTHER]) == {OTHER: []}
        assert time.monotonic() - began < 0.5
        # A span of a turn arriving says the agent exports: its spans are
        # waited for again.
        receiver.expect("d" * 32)
        assert _post(receiver, protobuf([gen_ai_tool(trace_id="d" * 32, tool="x")]),
                     "application/x-protobuf") == 200
        receiver.spans_for(["d" * 32])
        began = time.monotonic()
        receiver.spans_for(["c" * 32])
        assert time.monotonic() - began >= 0.5
