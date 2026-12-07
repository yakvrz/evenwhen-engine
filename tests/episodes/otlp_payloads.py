"""Synthetic OTLP trace requests, as an exporter sends them: in JSON, and in
protobuf encoded here field by field from the OpenTelemetry protocol's
numbering, so the receiver's reading is held to the wire format and not to
itself."""
from __future__ import annotations

import json
import struct
from collections.abc import Mapping, Sequence
from typing import Any


def tool_span(*, trace_id: str, name: str, start: int = 1,
              attributes: Mapping[str, Any] | None = None,
              error: str | None = None,
              exception: str | None = None) -> dict[str, Any]:
    """One span, as the JSON form's fields hold it."""
    span: dict[str, Any] = {
        "traceId": trace_id, "spanId": "00f067aa0ba902b7", "name": name,
        "kind": 1, "startTimeUnixNano": str(start), "endTimeUnixNano": str(start + 1),
        "attributes": _attributes(attributes or {})}
    if error is not None:
        span["status"] = {"code": 2, "message": error}
    if exception is not None:
        span["events"] = [{"name": "exception", "timeUnixNano": str(start),
                           "attributes": [{"key": "exception.message",
                                           "value": {"stringValue": exception}}]}]
    return span


def gen_ai_tool(*, trace_id: str, tool: str, arguments: Any = None, result: Any = None,
                start: int = 1, **kwargs: Any) -> dict[str, Any]:
    """A tool call under OpenTelemetry's GenAI conventions."""
    attributes: dict[str, Any] = {"gen_ai.operation.name": "execute_tool",
                                  "gen_ai.tool.name": tool}
    if arguments is not None:
        attributes["gen_ai.tool.call.arguments"] = json.dumps(arguments)
    if result is not None:
        attributes["gen_ai.tool.call.result"] = json.dumps(result)
    return tool_span(trace_id=trace_id, name=f"execute_tool {tool}", start=start,
                     attributes=attributes, **kwargs)


def openinference_tool(*, trace_id: str, tool: str, arguments: Any = None,
                       result: Any = None, start: int = 1, **kwargs: Any) -> dict[str, Any]:
    """A tool call under OpenInference's conventions, its arguments and its
    result each JSON text that declares itself so, or a text, plain, as it
    is given."""
    attributes: dict[str, Any] = {"openinference.span.kind": "TOOL", "tool.name": tool}
    for key, value in (("input", arguments), ("output", result)):
        if isinstance(value, str):
            attributes[f"{key}.value"] = value
        elif value is not None:
            attributes[f"{key}.value"] = json.dumps(value)
            attributes[f"{key}.mime_type"] = "application/json"
    return tool_span(trace_id=trace_id, name=tool, start=start, attributes=attributes,
                     **kwargs)


def gen_ai_model_call(*, trace_id: str, start: int = 1, operation: str = "chat",
                      **usage: Any) -> dict[str, Any]:
    """A model call under OpenTelemetry's GenAI conventions, ``usage`` its
    attributes by their names past ``gen_ai.``, dots as underscores:
    ``request_model``, ``usage_input_tokens``, ``usage_cache_read_input_tokens``."""
    names = {"request_model": "gen_ai.request.model",
             "response_model": "gen_ai.response.model",
             "usage_input_tokens": "gen_ai.usage.input_tokens",
             "usage_output_tokens": "gen_ai.usage.output_tokens",
             "usage_cache_read_input_tokens": "gen_ai.usage.cache_read.input_tokens",
             "usage_cache_creation_input_tokens": "gen_ai.usage.cache_creation.input_tokens"}
    return tool_span(trace_id=trace_id, name=f"{operation} model", start=start,
                     attributes={"gen_ai.operation.name": operation,
                                 **{names[key]: value for key, value in usage.items()}})


def openinference_model_call(*, trace_id: str, start: int = 1, kind: str = "LLM",
                             **usage: Any) -> dict[str, Any]:
    """A model call under OpenInference's conventions, ``usage`` its
    attributes by their names past ``llm.``, dots as underscores:
    ``model_name``, ``token_count_prompt``, ``token_count_prompt_details_cache_read``."""
    names = {"model_name": "llm.model_name",
             "token_count_prompt": "llm.token_count.prompt",
             "token_count_completion": "llm.token_count.completion",
             "token_count_prompt_details_cache_read": "llm.token_count.prompt_details.cache_read",
             "token_count_prompt_details_cache_write":
                 "llm.token_count.prompt_details.cache_write"}
    return tool_span(trace_id=trace_id, name="llm", start=start,
                     attributes={"openinference.span.kind": kind,
                                 **{names[key]: value for key, value in usage.items()}})


def request(spans: Sequence[Mapping[str, Any]],
            resource: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """A trace request in OTLP's JSON form, its spans under one resource
    whose attributes are ``resource``."""
    return {"resourceSpans": [{"resource": {"attributes": _attributes(resource or {})},
                               "scopeSpans": [{"scope": {"name": "agent"},
                                               "spans": list(spans)}]}]}


def protobuf(spans: Sequence[Mapping[str, Any]],
             resource: Mapping[str, Any] | None = None, *,
             resource_last: bool = False) -> bytes:
    """The same request as :func:`request`, in protobuf; with
    ``resource_last``, its resource after its spans, as the wire allows."""
    scope = _field(2, b"".join(_field(2, _span(one)) for one in spans))
    held = _field(1, b"".join(_field(1, _key_value(one))
                              for one in _attributes(resource or {})))
    return _field(1, scope + held if resource_last else held + scope)


def _attributes(held: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"key": key, "value": _json_value(value)} for key, value in held.items()]


def _span(span: Mapping[str, Any]) -> bytes:
    out = _field(1, bytes.fromhex(span["traceId"])) + _field(2, bytes.fromhex(span["spanId"]))
    out += _field(5, span["name"].encode())
    out += _tag(6, 0) + _varint(span["kind"])
    out += _tag(7, 1) + struct.pack("<Q", int(span["startTimeUnixNano"]))
    for one in span["attributes"]:
        out += _field(9, _key_value(one))
    for event in span.get("events") or []:
        body = _field(2, event["name"].encode()) + b"".join(
            _field(3, _key_value(one)) for one in event["attributes"])
        out += _field(11, body)
    if "status" in span:
        out += _field(15, _field(2, span["status"]["message"].encode())
                      + _tag(3, 0) + _varint(span["status"]["code"]))
    return out


def _key_value(one: Mapping[str, Any]) -> bytes:
    return _field(1, one["key"].encode()) + _field(2, _any(one["value"]))


def _any(value: Mapping[str, Any]) -> bytes:
    if "stringValue" in value:
        return _field(1, value["stringValue"].encode())
    if "boolValue" in value:
        return _tag(2, 0) + _varint(int(value["boolValue"]))
    if "intValue" in value:
        return _tag(3, 0) + _varint(int(value["intValue"]) & (2 ** 64 - 1))
    if "arrayValue" in value:
        return _field(5, b"".join(_field(1, _any(one)) for one in value["arrayValue"]["values"]))
    return _tag(4, 1) + struct.pack("<d", float(value["doubleValue"]))


def _json_value(value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, (list, tuple)):
        return {"arrayValue": {"values": [_json_value(one) for one in value]}}
    return {"stringValue": str(value)}


def _field(number: int, body: bytes) -> bytes:
    return _tag(number, 2) + _varint(len(body)) + body


def _tag(number: int, wire: int) -> bytes:
    return _varint(number << 3 | wire)


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)
