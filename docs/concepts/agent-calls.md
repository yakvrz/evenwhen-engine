# How the agent's calls reach a run

A rule that reads a tool call needs the calls your agent made, the instructions it was given and the
models it used. This page covers how those reach a run: in the agent's replies, or in the
OpenTelemetry spans it exports. For connecting to the agent itself, see [Reaching the
agent](agent.md).

## The two channels

Both channels are checked against `TOOLS` the same way. If a `Reply` reports calls, the run uses
those; if it reports none, the run uses the calls in the turn's spans. Instructions and tools work
the same way.

**In the reply.** If the agent's answer says what it called, `reply` returns that in
`Reply.calls`, and the instructions it ran the turn with in `Reply.instructions`, with its tools if
the agent includes them in that text. An agent reached through
[`registration.json`](agent.md#registrationjson) reports its calls and instructions through spans
only.

**In spans the agent exports during the run.** `evenwhen run` listens for OpenTelemetry traces over
OTLP/HTTP for the length of the run, on `127.0.0.1` only. It accepts `POST /v1/traces`, in protobuf
or JSON, gzipped or not. The default port is 4319, one above the 4318 an OpenTelemetry Collector on
the same machine uses; `otlp_port` under `[tracing]` in the profile sets another. If 4319 is taken,
the run listens on a free port and prints it. If the port the profile names is taken, the run stops
before anything is written. The run prints where it listens:

```text
listening for the agent's spans at http://127.0.0.1:4319/v1/traces
```

Point your staging agent's exporter there, for example with
`OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4319` in the agent's environment, or add it as another
OTLP/HTTP exporter on your Collector. An agent on another machine needs a route back to that port,
such as a tunnel.

Each agent turn is sent with its own `traceparent`, so a span with that turn's trace id belongs to
that turn. Other spans are counted and discarded. Exporters send in batches, so after a conversation
ends the run waits for its spans: 6 seconds by default, `spans_wait` in `registration.json`, or
`spans_wait_seconds` under `[tracing]` in the profile, which wins over both. Set it above your
exporter's batch delay, five seconds in an OpenTelemetry SDK unless `OTEL_BSP_SCHEDULE_DELAY`
changes it. If none of an agent's spans arrived after one full wait, the run doesn't wait again
until one does.

A span counts as a tool call under either convention:

| Convention | It's a tool call if | Tool | Arguments | Result |
| --- | --- | --- | --- | --- |
| OpenTelemetry GenAI | `gen_ai.operation.name` is `execute_tool` | `gen_ai.tool.name` | `gen_ai.tool.call.arguments` | `gen_ai.tool.call.result` |
| OpenInference | `openinference.span.kind` is `TOOL` | `tool.name` | `input.value` | `output.value` |

- A span with an error status or an `exception` event is a failed call, with that error's text.
- Under the GenAI conventions, an argument or result sent as JSON text is parsed. Under
  OpenInference, `input.value` and `output.value` are parsed as JSON only if `input.mime_type` or
  `output.mime_type` is `application/json`; otherwise they stay as written.
- A turn's calls are in the order their spans started ([The
  conversation](language.md#the-conversation)).
- A span carrying something JSON can't hold, such as a non-finite number or a lone surrogate, fails
  the turn as the agent's failure, as a `Reply` holding one would.

Any span of a turn's trace can carry the instructions and the tools you gave the agent. A model
call's span usually does:

| Convention | The instructions |
| --- | --- |
| OpenTelemetry GenAI | `gen_ai.system_instructions`: the `content` of each part with `type` `text`, or a plain string. `gen_ai.input.messages`: the `content` of each `text` part of each message with `role` `system`. Either can be a list or its JSON text |
| OpenInference | each system message of the call's input, where `llm.input_messages.<i>.message.role` is `system`: its `llm.input_messages.<i>.message.content`, and the `llm.input_messages.<i>.message.contents.<j>.message_content.text` of each part with `message_content.type` `text` |

| Convention | The tools |
| --- | --- |
| OpenTelemetry GenAI | `gen_ai.tool.definitions`, a list of `{"type", "name", "description", "parameters"}`, with parameters as a JSON Schema whose `properties` give each parameter's `description`. A list or its JSON text |
| OpenInference | `llm.tools.<i>.tool.name`, `llm.tools.<i>.tool.description` and `llm.tools.<i>.tool.json_schema`, the provider's own definition as JSON text, which supplies the name and description if the other two don't, and the parameters |

A turn's instructions are each distinct text once, in the order their spans started, separated by a
blank line. The tools are stored on the turn's `tools`, each distinct tool once. A rule reading a
response's `instructions.text` gets the texts, then each tool on its own lines:

```text
Tool cancel_order: Cancels an order that has not shipped.
- order_id: The order's number.
- reason
```

A rule given `INSTRUCTIONS` shows the LLM judge the texts and a line naming the tools the agent was
given. If no response in a run carries instructions, the run says so at the end.

A span records one of the agent's model calls under either convention:

| Convention | It's a model call if | Model | Prompt tokens | Output tokens | Served by the cache | Written to the cache |
| --- | --- | --- | --- | --- | --- | --- |
| OpenTelemetry GenAI | `gen_ai.operation.name` is `chat`, `text_completion` or `generate_content` | `gen_ai.response.model`, else `gen_ai.request.model` | `gen_ai.usage.input_tokens` | `gen_ai.usage.output_tokens` | `gen_ai.usage.cache_read.input_tokens` | `gen_ai.usage.cache_creation.input_tokens` |
| OpenInference | `openinference.span.kind` is `LLM` | `llm.response.model_name`, else `llm.model_name`, else `llm.request.model_name` | `llm.token_count.prompt` | `llm.token_count.completion` | `llm.token_count.prompt_details.cache_read` | `llm.token_count.prompt_details.cache_write` |

Each such span is one model call on its turn. A count that isn't a non-negative whole number is
unknown, never zero. A span that sums an agent's model calls, such as `invoke_agent`, isn't one.
The report gives the agent's model calls, their tokens and, where the rate table prices the model,
their cost, and `show <run> --cost` lists that cost beside Evenwhen's. You pay for the agent's calls
yourself, so they never count toward `--max-cost`.

The run warns at the end about spans that belong to no turn, and the conversations' summary counts
them:

- `spans_outside_any_turn`: spans under a trace no turn was sent with. If no turn's spans arrived,
  the agent isn't propagating the `traceparent` header. If they did, these are usually spans of
  requests no turn made, such as a web framework tracing the set-up hook's requests. They're
  discarded. What must be under the turn's `traceparent` is the agent's own work: its model calls,
  their instructions and its tool calls, including any run in a background task or another thread.
- `spans_after_their_episode`: spans that arrived after their conversation's spans were read. The
  span wait is shorter than the exporter's batch delay.

Several frameworks record a tool call's span without its arguments or result unless content capture
is on. The run counts those as `in_spans_without_arguments_or_results`. Turn capture on in your
agent's staging deployment.

## The system under test

What was tested comes from the same spans; nothing about it is declared in the package. The run
reports the models the agent's model calls name, and the service that sent them, from `service.name`
and `service.version` on each span's resource. Set both in your agent's OpenTelemetry SDK, for
example with `OTEL_SERVICE_NAME` and `OTEL_RESOURCE_ATTRIBUTES=service.version=...`.

When the first conversation ends, the run says what it is testing:

```text
note: on the first conversation played, the system under test, as the agent's spans report it: the model deepseek/deepseek-v4.1-flash, from the service order-desk at version 2.4.1. If that is not the system meant to be tested, stop the run now, before the rest of it is paid for.
```

If the agent reported its calls or instructions itself and exported no spans, which is a valid
setup, the run notes that it doesn't know which models the agent used and that `--agent-version`
records what you say it runs. It warns, and tells you to stop it, if the spans record no model call
or the model calls name no model. The report opens with the same account of the system under test.

If the package declares tools and nothing from the agent, no call, instructions or span, reached the
run on the first conversation it replied in, the run stops there, since every rule that reads a tool
call would say it didn't come up. It plays conversations one at a time until a span arrives or the
agent has replied in one, so this costs one conversation. It judges nothing, exits 1 and says what to
set. A run stopped this way can't be resumed: once the agent exports its spans, run again into a new
`--out-dir`.
