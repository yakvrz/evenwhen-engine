"""The agent's tool calls, its instructions, the tools it was given, and its
model calls, read from its OpenTelemetry spans.

An agent that exports its traces sends them as OTLP: an
``ExportTraceServiceRequest``, in protobuf or in its JSON form. Each span is
read into one :class:`Span`, and each span that records a tool call becomes
one call ``{"name", "arguments", "result", "error"}``, the shape a ``Reply``
reports, so the calls of either channel are read against ``TOOLS`` alike.

Two conventions name a tool call:

- OpenTelemetry's GenAI conventions: ``gen_ai.operation.name`` is
  ``execute_tool``; the tool is ``gen_ai.tool.name``, its arguments
  ``gen_ai.tool.call.arguments`` and its result ``gen_ai.tool.call.result``.
- OpenInference: ``openinference.span.kind`` is ``TOOL``; the tool is
  ``tool.name``, its arguments ``input.value`` and its result
  ``output.value``. (``tool.parameters`` is the tool's definition, not the
  call's arguments, and is not read.)

Under either, a span whose status is an error, or which records an
``exception`` event, is a call that failed, with that error's text.

Any span may carry the instructions the operator gave the agent, as a model
call's span does, by either convention:

- OpenTelemetry's GenAI conventions: ``gen_ai.system_instructions``, the
  instructions given apart from the chat history, a list of parts, each
  ``{"type": "text", "content": ...}`` for a text; a plain string is read as
  one text. And the system messages of the call's input,
  ``gen_ai.input.messages``, a list of messages ``{"role", "parts"}``: the
  text parts of each whose role is ``system``. Either is held as JSON text
  where an exporter carries no structured attribute.
- OpenInference: each system message of the call's input, where
  ``llm.input_messages.<i>.message.role`` is ``system``: its
  ``llm.input_messages.<i>.message.content``, and the
  ``llm.input_messages.<i>.message.contents.<j>.message_content.text`` of
  each part whose ``message_content.type`` is ``text``.

The agent's tools are what the operator told it too: each tool's name, its
description, and its parameters' names and descriptions. Any span may carry
them, as a model call's span does, by either convention:

- OpenTelemetry's GenAI conventions: ``gen_ai.tool.definitions``, a list of
  definitions, each ``{"type", "name", "description", "parameters"}``, the
  parameters a JSON Schema whose ``properties`` give each parameter's
  ``description``; held as the list or as its JSON text.
- OpenInference: ``llm.tools.<i>.tool.name``, ``llm.tools.<i>.tool.description``
  and ``llm.tools.<i>.tool.json_schema``, the provider's own definition as
  JSON text, which gives the name and the description where the other two
  do not, and the parameters: its ``function``'s, or its own ``parameters``
  or ``input_schema``, or itself where it is the parameters' schema.

A span's instructions are the texts it carries, in that order, separated by
a blank line, and its tools are kept apart from them: each ``{"name",
"description", "parameters"}``, a parameter ``{"name", "description"}``,
each description on one line and ``""`` where none is given. A response's
instructions write the tools after the texts (`authoring/conversation.py`).

A span that records one of the agent's model calls gives the model and the
tokens the call used, by either convention:

- OpenTelemetry's GenAI conventions: a span whose ``gen_ai.operation.name``
  is ``chat``, ``text_completion`` or ``generate_content``; the model is
  ``gen_ai.response.model``, else ``gen_ai.request.model``; the tokens are
  ``gen_ai.usage.input_tokens``, which counts those the provider's cache
  served and those written to it, ``gen_ai.usage.output_tokens``, and of the
  input, ``gen_ai.usage.cache_read.input_tokens`` and
  ``gen_ai.usage.cache_creation.input_tokens``.
- OpenInference: a span whose ``openinference.span.kind`` is ``LLM``; the
  model is ``llm.response.model_name``, else ``llm.model_name``, else
  ``llm.request.model_name``; the tokens are ``llm.token_count.prompt``,
  ``llm.token_count.completion``, and of the prompt,
  ``llm.token_count.prompt_details.cache_read`` and
  ``llm.token_count.prompt_details.cache_write``.

Each such span is one call, ``{"model", "input_tokens", "output_tokens",
"cache_hit_tokens", "cache_write_tokens"}``, the shape a call log's row
prices in, each field present only where the span gives it: a count the span
does not give is not known, never zero.

A mutant, a copy of the agent with a fault injected on purpose, says where
its changed code ran by setting the attribute :data:`FAULT_RAN` names on the
span current there or on a span of its own: ``true`` for every rule the
run's ``--breaks`` declares, or a list of rule names for those the change
touches. Its values are kept as the spans carry them
(:func:`fault_marks_of`), and read where the run is scored
(`evaluation/fault_triggers.py`).

Every span comes under a resource, the process that sent it, whose
attributes the span keeps: OpenTelemetry's resource conventions name the
service in ``service.name`` and its version in ``service.version``.

The protobuf decoder reads only the fields a trace request carries: an
exporter's request is small, and a dependency on the whole OpenTelemetry
protocol package would bring far more than these few messages.
"""
from __future__ import annotations

import json
import math
import re
import struct
import zlib
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

#: A span's status code for an error, in both of OTLP's forms.
_STATUS_ERROR = (2, "STATUS_CODE_ERROR")


class TooLarge(ValueError):
    """A request past what is taken."""


@dataclass(frozen=True)
class Span:
    """One span, as much of it as a call is read from."""

    trace_id: str
    name: str
    start: int
    attributes: Mapping[str, Any] = field(default_factory=dict)
    events: Sequence[Mapping[str, Any]] = ()
    error: str | None = None
    #: The attributes of the resource the span came under.
    resource: Mapping[str, Any] = field(default_factory=dict)


def read_request(body: bytes, *, content_type: str, content_encoding: str = "",
                 max_inflated: int | None = None) -> list[Span]:
    """Every span of one OTLP/HTTP trace request, in protobuf or JSON, gzipped
    or not. Raises ValueError on a body that is neither, and :class:`TooLarge`
    where a gzipped body inflates past ``max_inflated`` bytes."""
    if content_encoding.strip().lower() == "gzip":
        body = _inflated(body, max_inflated)
    kind = content_type.split(";")[0].strip().lower()
    if kind == "application/json":
        try:
            return read_json(json.loads(body))
        except json.JSONDecodeError as exc:
            raise ValueError(f"the request's body is not JSON: {exc}") from exc
    if kind == "application/x-protobuf":
        return _protobuf_request(body)
    raise ValueError("an OTLP request must be application/x-protobuf or application/json, not "
                     f"{content_type or 'untyped'}")


def _inflated(body: bytes, limit: int | None) -> bytes:
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = inflater.decompress(body, limit or 0)
        if limit is not None and (inflater.unconsumed_tail or len(out) > limit):
            raise TooLarge(f"the body inflates past {limit} bytes")
        out += inflater.flush()
    except zlib.error as exc:
        raise ValueError(f"the request says gzip, and its body is not: {exc}") from exc
    if not inflater.eof:
        raise ValueError("the request says gzip, and its body ends before the stream does")
    return out


def read_json(request: Any) -> list[Span]:
    """Every span of a trace request in OTLP's JSON form:
    ``{"resourceSpans": [{"scopeSpans": [{"spans": [...]}]}]}``. Raises
    ValueError on any other shape."""
    if not isinstance(request, Mapping):
        raise ValueError("spans in OTLP's JSON form must be an object with resourceSpans")
    spans: list[Span] = []
    try:
        for resource in _list(request, "resourceSpans"):
            attributes = _json_attributes((resource.get("resource") or {}).get("attributes"))
            for scope in _list(resource, "scopeSpans"):
                for one in _list(scope, "spans"):
                    spans.append(_json_span(one, attributes))
    except (AttributeError, TypeError, KeyError) as exc:
        raise ValueError(f"the spans are not in OTLP's JSON form: {exc}") from exc
    return spans


def calls_of(spans: Sequence[Span]) -> list[dict[str, Any]]:
    """The tool calls the spans record, in the order they started."""
    ordered = sorted(spans, key=lambda span: span.start)
    return [call for call in map(_call, ordered) if call is not None]


def instructions_of(spans: Sequence[Span]) -> str:
    """The instructions the spans carry: each distinct text, once, in the
    order its spans started, separated by a blank line; ``""`` where they
    carry none."""
    ordered = sorted(spans, key=lambda span: span.start)
    texts = dict.fromkeys(text for text in map(_instructions, ordered) if text)
    return "\n\n".join(texts)


def tools_of(spans: Sequence[Span]) -> list[dict[str, Any]]:
    """The tools the spans carry: each distinct tool, once, in the order its
    spans started, each ``{"name", "description", "parameters"}``; none
    where they carry none."""
    ordered = sorted(spans, key=lambda span: span.start)
    tools = dict.fromkeys(tool for span in ordered for tool in _tools(span.attributes))
    return [{"name": name, "description": description,
             "parameters": [{"name": parameter, "description": said}
                            for parameter, said in parameters]}
            for name, description, parameters in tools]


def services_of(spans: Sequence[Span]) -> list[dict[str, Any]]:
    """The services the spans came from: each distinct ``{"name",
    "version"}`` their resources give as ``service.name`` and
    ``service.version``, once, in the order its spans started, either None
    where a resource does not give it; none from a resource that gives
    neither."""
    ordered = sorted(spans, key=lambda span: span.start)
    named = dict.fromkeys((_text(span.resource.get("service.name")),
                           _text(span.resource.get("service.version"))) for span in ordered)
    return [{"name": name, "version": version} for name, version in named
            if name is not None or version is not None]


#: The span attribute a mutant sets where its changed code runs.
FAULT_RAN = "evenwhen.fault_ran"


def fault_marks_of(spans: Sequence[Span]) -> list[Any]:
    """The values of :data:`FAULT_RAN` the spans carry: each distinct value
    once, in the order its spans started; none where no span carries it."""
    ordered = sorted(spans, key=lambda span: span.start)
    held = [span.attributes[FAULT_RAN] for span in ordered if FAULT_RAN in span.attributes]
    return list({json.dumps(value, sort_keys=True, default=str): value
                 for value in held}.values())


def _text(held: Any) -> str | None:
    """A resource's attribute as a text: itself, where it is a text that is
    not blank; None otherwise."""
    return held if isinstance(held, str) and held.strip() else None


def model_calls_of(spans: Sequence[Span]) -> list[dict[str, Any]]:
    """The agent's model calls the spans record, in the order they started:
    each one's model and the tokens it used, as far as its span gives them."""
    ordered = sorted(spans, key=lambda span: span.start)
    return [call for call in map(_model_call, ordered) if call is not None]


#: The operations of OpenTelemetry's GenAI conventions that are a call to a
#: model, and the fields of one, by the attribute each is read from.
_INFERENCE = ("chat", "text_completion", "generate_content")
_GEN_AI_MODEL = ("gen_ai.response.model", "gen_ai.request.model")
_GEN_AI_TOKENS = (("input_tokens", "gen_ai.usage.input_tokens"),
                  ("output_tokens", "gen_ai.usage.output_tokens"),
                  ("cache_hit_tokens", "gen_ai.usage.cache_read.input_tokens"),
                  ("cache_write_tokens", "gen_ai.usage.cache_creation.input_tokens"))
#: The same under OpenInference.
_OPENINFERENCE_MODEL = ("llm.response.model_name", "llm.model_name", "llm.request.model_name")
_OPENINFERENCE_TOKENS = (("input_tokens", "llm.token_count.prompt"),
                         ("output_tokens", "llm.token_count.completion"),
                         ("cache_hit_tokens", "llm.token_count.prompt_details.cache_read"),
                         ("cache_write_tokens", "llm.token_count.prompt_details.cache_write"))


def _model_call(span: Span) -> dict[str, Any] | None:
    at = span.attributes
    if at.get("gen_ai.operation.name") in _INFERENCE:
        models, tokens = _GEN_AI_MODEL, _GEN_AI_TOKENS
    elif at.get("openinference.span.kind") == "LLM":
        models, tokens = _OPENINFERENCE_MODEL, _OPENINFERENCE_TOKENS
    else:
        return None
    model = next((at[key] for key in models if isinstance(at.get(key), str) and at[key]), None)
    return {"model": model, **{field: count for field, key in tokens
                               if (count := _count(at.get(key))) is not None}}


def _count(held: Any) -> int | None:
    """A token count as a span holds it: a whole number not below zero, or
    its text; None for anything else, a number that is not finite among
    them."""
    if isinstance(held, str) and held.strip().isdigit():
        return int(held)
    if isinstance(held, bool) or not isinstance(held, (int, float)) \
            or (isinstance(held, float) and not math.isfinite(held)) \
            or held < 0 or held != int(held):
        return None
    return int(held)


def trace_id_of(traceparent: str) -> str:
    """The trace id a W3C ``traceparent`` carries."""
    return traceparent.split("-")[1]


def _call(span: Span) -> dict[str, Any] | None:
    at = span.attributes
    if at.get("gen_ai.operation.name") == "execute_tool":
        name = at.get("gen_ai.tool.name")
        arguments = _value(at.get("gen_ai.tool.call.arguments"))
        result = _value(at.get("gen_ai.tool.call.result"))
    elif at.get("openinference.span.kind") == "TOOL":
        name = at.get("tool.name")
        arguments = _typed(at.get("input.value"), at.get("input.mime_type"))
        result = _typed(at.get("output.value"), at.get("output.mime_type"))
    else:
        return None
    error = span.error or _exception(span.events)
    return {"name": str(name or span.name), "arguments": arguments,
            "result": None if error is not None else result, "error": error}


def _instructions(span: Span) -> str:
    """The instructions one span carries, under either convention: each
    distinct text once, so one carried under two conventions is not read
    twice."""
    at = span.attributes
    texts = [*_system_instructions(at.get("gen_ai.system_instructions")),
             *_system_messages(at.get("gen_ai.input.messages")),
             *_openinference_system_messages(at)]
    return "\n\n".join(dict.fromkeys(text for text in texts if text.strip()))


#: One tool as the operator told the agent of it: its name, its description,
#: and each parameter's name and description, ``""`` where it gives none.
_Tool = tuple[str, str, tuple[tuple[str, str], ...]]


def _tools(at: Mapping[str, Any]) -> list[_Tool]:
    """The tools one span carries, under either convention: each distinct
    tool once, so one defined under two conventions is not read twice."""
    return list(dict.fromkeys([*_tool_definitions(at.get("gen_ai.tool.definitions")),
                               *_openinference_tools(at)]))


def _tool_definitions(held: Any) -> list[_Tool]:
    """The tools ``gen_ai.tool.definitions`` defines, held as the list or as
    its JSON text."""
    definitions = _value(held) if isinstance(held, str) else held
    if not isinstance(definitions, list):
        return []
    return [_tool(one.get("name"), one.get("description"), one.get("parameters"))
            for one in definitions if isinstance(one, Mapping)
            and isinstance(one.get("name"), str) and one["name"].strip()]


#: One field of a tool defined under OpenInference.
_TOOL_FIELD = re.compile(r"llm\.tools\.(\d+)\.tool\.(name|description|json_schema)")


def _openinference_tools(at: Mapping[str, Any]) -> list[_Tool]:
    """The tools a model call was given, under OpenInference, in the order of
    their indices: each by its ``tool.name`` and ``tool.description``, and
    where either is missing, as its ``tool.json_schema`` gives it, with the
    parameters that schema gives."""
    fields: dict[int, dict[str, Any]] = {}
    for key, value in at.items():
        found = _TOOL_FIELD.fullmatch(key)
        if found:
            fields.setdefault(int(found.group(1)), {})[found.group(2)] = value
    tools = []
    for index in sorted(fields):
        held = fields[index]
        schema = _value(held.get("json_schema"))
        schema = schema if isinstance(schema, Mapping) else {}
        definition = (schema["function"] if isinstance(schema.get("function"), Mapping)
                      else schema)
        name = held.get("name") or definition.get("name")
        parameters = definition.get("parameters") or definition.get("input_schema")
        if parameters is None and isinstance(definition.get("properties"), Mapping):
            parameters = definition
        if isinstance(name, str) and name.strip():
            tools.append(_tool(name, held.get("description") or definition.get("description"),
                               parameters))
    return tools


def _tool(name: str, description: Any, parameters: Any) -> _Tool:
    """A tool by its name, its description and the parameters its JSON Schema
    gives, each description on one line."""
    properties = parameters.get("properties") if isinstance(parameters, Mapping) else None
    given = properties.items() if isinstance(properties, Mapping) else ()
    return (" ".join(name.split()), _one_line(description),
            tuple((" ".join(str(parameter).split()),
                   _one_line(schema.get("description") if isinstance(schema, Mapping) else None))
                  for parameter, schema in given))


def _one_line(text: Any) -> str:
    return " ".join(text.split()) if isinstance(text, str) else ""


def _system_instructions(held: Any) -> list[str]:
    """The texts of ``gen_ai.system_instructions``: the content of each text
    part of its list, held as the list or as its JSON text; any other text
    is one text itself."""
    parts = _value(held) if isinstance(held, str) else held
    if isinstance(held, str) and not isinstance(parts, list):
        return [held]
    return _text_parts(parts) if isinstance(parts, list) else []


def _system_messages(held: Any) -> list[str]:
    """The texts of the system messages in ``gen_ai.input.messages``, held as
    the list or as its JSON text: the content of each text part of each
    message whose role is ``system``."""
    messages = _value(held) if isinstance(held, str) else held
    if not isinstance(messages, list):
        return []
    return [text for message in messages
            if isinstance(message, Mapping) and message.get("role") == "system"
            and isinstance(message.get("parts"), list)
            for text in _text_parts(message["parts"])]


def _text_parts(parts: Sequence[Any]) -> list[str]:
    """The content of each part ``{"type": "text", "content": ...}``."""
    return [part["content"] for part in parts if isinstance(part, Mapping)
            and part.get("type") == "text" and isinstance(part.get("content"), str)]


#: The role of one message of a model call's input, and the type of one part
#: of its contents, under OpenInference.
_INPUT_ROLE = re.compile(r"llm\.input_messages\.(\d+)\.message\.role")
_CONTENT_TYPE = re.compile(
    r"llm\.input_messages\.(\d+)\.message\.contents\.(\d+)\.message_content\.type")


def _openinference_system_messages(at: Mapping[str, Any]) -> list[str]:
    """The texts of the system messages of a model call's input, under
    OpenInference, in the order of their indices: each one's
    ``message.content``, then the text of each of its ``message.contents``
    whose type is ``text``, in the order of theirs."""
    roles: dict[int, Any] = {}
    texts_of: dict[int, list[int]] = {}
    for key, value in at.items():
        role = _INPUT_ROLE.fullmatch(key)
        if role:
            roles[int(role.group(1))] = value
        part = _CONTENT_TYPE.fullmatch(key)
        if part and value == "text":
            texts_of.setdefault(int(part.group(1)), []).append(int(part.group(2)))
    texts = []
    for index in sorted(index for index, role in roles.items() if role == "system"):
        message = f"llm.input_messages.{index}.message"
        texts.append(at.get(f"{message}.content"))
        texts += [at.get(f"{message}.contents.{part}.message_content.text")
                  for part in sorted(texts_of.get(index, ()))]
    return [text for text in texts if isinstance(text, str)]


def _exception(events: Sequence[Mapping[str, Any]]) -> str | None:
    """The text of the first ``exception`` event, where the span records one."""
    for event in events:
        if event.get("name") == "exception":
            held = event.get("attributes") or {}
            text = held.get("exception.message") or held.get("exception.type")
            return str(text) if text else "an exception was recorded"
    return None


def _value(value: Any) -> Any:
    """A recorded argument or result: conventions carry them as JSON text, so
    text that parses is read as the value it spells, and any other is kept as
    it is."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


#: The media type an OpenInference value declares where it is JSON text.
_JSON_MIME_TYPE = "application/json"


def _typed(value: Any, mime_type: Any) -> Any:
    """An OpenInference ``input.value`` or ``output.value`` as its
    ``*.mime_type`` declares it: JSON text where it is ``application/json``,
    read as the value it spells, and plain text otherwise, kept as it is,
    since the conventions take a value whose type is not given for plain
    text."""
    return _value(value) if mime_type == _JSON_MIME_TYPE else value


def _list(held: Any, key: str) -> list[Any]:
    value = held.get(key) if isinstance(held, Mapping) else None
    return value if isinstance(value, list) else []


def _json_span(one: Any, resource: Mapping[str, Any]) -> Span:
    if not isinstance(one, Mapping):
        raise ValueError("a span in OTLP's JSON form must be an object")
    status = one.get("status") or {}
    error = None
    if status.get("code") in _STATUS_ERROR:
        error = str(status.get("message") or "the span's status is an error")
    return Span(
        trace_id=str(one.get("traceId") or "").lower(),
        name=str(one.get("name") or ""),
        start=int(one.get("startTimeUnixNano") or 0),
        attributes=_json_attributes(one.get("attributes")),
        events=[{"name": event.get("name"),
                 "attributes": _json_attributes(event.get("attributes"))}
                for event in one.get("events") or [] if isinstance(event, Mapping)],
        error=error, resource=resource)


def _json_attributes(held: Any) -> dict[str, Any]:
    return {str(one.get("key")): _json_any(one.get("value"))
            for one in held or [] if isinstance(one, Mapping)}


def _json_any(value: Any) -> Any:
    """An ``AnyValue`` in OTLP's JSON form."""
    if not isinstance(value, Mapping):
        return None
    if "stringValue" in value:
        return value["stringValue"]
    if "boolValue" in value:
        return bool(value["boolValue"])
    if "intValue" in value:
        return int(value["intValue"])
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "arrayValue" in value:
        return [_json_any(one) for one in (value["arrayValue"] or {}).get("values") or []]
    if "kvlistValue" in value:
        return _json_attributes((value["kvlistValue"] or {}).get("values"))
    return value.get("bytesValue")


# -- protobuf ------------------------------------------------------------------
#
# Field numbers from opentelemetry/proto/trace/v1/trace.proto and
# common/v1/common.proto. A field this reader does not name is skipped.

def _protobuf_request(body: bytes) -> list[Span]:
    spans: list[Span] = []
    try:
        for number, resource_spans in _fields(body):
            if number != 1:
                continue
            # A ResourceSpans may hold its resource after its scopes' spans,
            # so the spans are read once the whole of it is.
            resource: dict[str, Any] = {}
            held: list[Any] = []
            for number, value in _fields(resource_spans):
                if number == 1:
                    resource.update(_protobuf_key_value(one)
                                    for number, one in _fields(value) if number == 1)
                elif number == 2:
                    held += [span for number, span in _fields(value) if number == 2]
            spans += [_protobuf_span(span, resource) for span in held]
    except (IndexError, TypeError, AttributeError, struct.error, UnicodeDecodeError) as exc:
        raise ValueError(f"the request's body is not an OTLP trace request: {exc}") from exc
    return spans


def _protobuf_span(body: bytes, resource: Mapping[str, Any]) -> Span:
    trace_id, name, start, error = "", "", 0, None
    attributes: dict[str, Any] = {}
    events: list[dict[str, Any]] = []
    for number, value in _fields(body):
        if number == 1:
            trace_id = bytes(value).hex()
        elif number == 5:
            name = bytes(value).decode()
        elif number == 7:
            start = int(value)
        elif number == 9:
            key, held = _protobuf_key_value(value)
            attributes[key] = held
        elif number == 11:
            events.append(_protobuf_event(value))
        elif number == 15:
            error = _protobuf_status(value)
    return Span(trace_id=trace_id, name=name, start=start, attributes=attributes,
                events=events, error=error, resource=resource)


def _protobuf_event(body: bytes) -> dict[str, Any]:
    name, attributes = None, {}
    for number, value in _fields(body):
        if number == 2:
            name = bytes(value).decode()
        elif number == 3:
            key, held = _protobuf_key_value(value)
            attributes[key] = held
    return {"name": name, "attributes": attributes}


def _protobuf_status(body: bytes) -> str | None:
    message, code = "", 0
    for number, value in _fields(body):
        if number == 2:
            message = bytes(value).decode()
        elif number == 3:
            code = int(value)
    if code != 2:
        return None
    return message or "the span's status is an error"


def _protobuf_key_value(body: bytes) -> tuple[str, Any]:
    key, held = "", None
    for number, value in _fields(body):
        if number == 1:
            key = bytes(value).decode()
        elif number == 2:
            held = _protobuf_any(value)
    return key, held


def _protobuf_any(body: bytes) -> Any:
    for number, value in _fields(body):
        if number == 1:
            return bytes(value).decode()
        if number == 2:
            return bool(value)
        if number == 3:
            return value - (1 << 64) if value >= 1 << 63 else value
        if number == 4:
            return struct.unpack("<d", struct.pack("<Q", value))[0]
        if number == 5:
            return [_protobuf_any(one) for n, one in _fields(value) if n == 1]
        if number == 6:
            return dict(_protobuf_key_value(one) for n, one in _fields(value) if n == 1)
        if number == 7:
            return bytes(value).hex()
    return None


def _fields(body: bytes) -> Iterator[tuple[int, Any]]:
    """Each field of one protobuf message: its number, and its value — an
    int for a varint or a fixed-width field, the bytes for a length-delimited
    one."""
    view, at = memoryview(body), 0
    while at < len(view):
        key, at = _varint(view, at)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, at = _varint(view, at)
        elif wire == 1:
            value, at = struct.unpack_from("<Q", view, at)[0], at + 8
        elif wire == 2:
            size, at = _varint(view, at)
            if at + size > len(view):
                raise IndexError("a field runs past the end of the message")
            value, at = view[at:at + size], at + size
        elif wire == 5:
            value, at = struct.unpack_from("<I", view, at)[0], at + 4
        else:
            raise IndexError(f"wire type {wire} is not one a trace request uses")
        yield number, value


def _varint(view: memoryview, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = view[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, at
        shift += 7
