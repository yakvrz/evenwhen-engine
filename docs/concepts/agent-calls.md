# How the agent's calls reach a run

A run needs to know which tools your agent called, the instructions it was given, and
which models it used. This page covers how to get that to the run: where a run listens for
your agent's spans, which spans it uses, and what it reports about the system it tested.
For connecting to the agent itself, see [Reaching the agent](agent.md).

## The two channels

A call reaches a run in one of two ways, and both are checked against `TOOLS` the same
way. If a `Reply` reports calls, the run uses those. If it reports none, the run uses the
calls in the spans. Instructions work the same way: if a `Reply` reports instructions, the
run uses them, and if it reports none, the run uses the instructions and tools in the
spans.

**In the reply.** If the agent's answer says what it called, `reply` returns that in
`Reply.calls`. The instructions it ran the turn with go in `Reply.instructions`, along
with its tools if the agent includes them in that text.

An agent reached through [`registration.json`](agent.md#registrationjson) reports its
calls and instructions through spans only. An agent on another machine needs a route back
to the port below, such as a tunnel or your OpenTelemetry Collector.

**In spans the agent exports during the run.** `evenwhen run` listens for OpenTelemetry
traces over OTLP/HTTP for the length of the run, on `127.0.0.1` only. The default port is
4319, one above the 4318 an OpenTelemetry Collector on the same machine listens on, and
`--otlp-port` sets another. It accepts `POST /v1/traces`, in protobuf or JSON, gzipped or
not.

The run binds the port before it reserves anything. If 4319 is taken, for example by
another run on the machine, the run listens on another free port and prints it, and an
agent exporting spans must be pointed at that port. If the port you gave `--otlp-port` is
taken, the run stops with nothing committed. The run prints where it's listening:

```text
listening for the agent's spans at http://127.0.0.1:4319/v1/traces
```

Point your staging agent's exporter there, for example with
`OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4319` in the agent's environment, or add it
as another OTLP/HTTP exporter on your OpenTelemetry Collector.

Each agent turn is sent with its own `traceparent`, so a span with that turn's trace id
belongs to that turn. Every other span is counted and discarded. Exporters send in
batches, and nothing in a batch says the exporter has no more spans for a turn. So after a
conversation ends, the run waits `--spans-wait-seconds` for its spans, 6 by default. Set
it above your exporter's batch delay, which is five seconds in an OpenTelemetry SDK unless
`OTEL_BSP_SCHEDULE_DELAY` changes it. If none of an agent's spans have arrived after one
full wait, the run doesn't wait again until one does.

A span counts as a tool call if it records one under either convention:

| Convention | It's a tool call if | Tool | Arguments | Result |
| --- | --- | --- | --- | --- |
| OpenTelemetry GenAI | `gen_ai.operation.name` is `execute_tool` | `gen_ai.tool.name` | `gen_ai.tool.call.arguments` | `gen_ai.tool.call.result` |
| OpenInference | `openinference.span.kind` is `TOOL` | `tool.name` | `input.value` | `output.value` |

- A span with an error status or an `exception` event is a failed call, with that error's
  text.
- Under the GenAI conventions, an argument or result sent as JSON text is parsed.
- Under OpenInference, `input.value` and `output.value` are parsed as JSON only if
  `input.mime_type` or `output.mime_type` is `application/json`. A value with no type is
  plain text, as the conventions say, and stays as written.
- A turn's calls are in the order their spans started, whichever model message each came
  from ([The conversation](language.md#the-conversation)).
- Spans with calls, instructions or a model call containing something JSON can't carry,
  such as a non-finite number or a lone surrogate, are rejected. That fails the turn as
  the agent's failure, the same as a `Reply` containing them.

Any span of a turn's trace can carry the instructions you gave the agent. A model call's
span usually does:

| Convention | The instructions |
| --- | --- |
| OpenTelemetry GenAI | `gen_ai.system_instructions`, the instructions given apart from the chat history: the `content` of each part with `type` `text`; a plain string is one text. `gen_ai.input.messages`, the call's input: the `content` of each `text` part of each message with `role` `system`. Either can be a list or its JSON text |
| OpenInference | each system message of the call's input, where `llm.input_messages.<i>.message.role` is `system`: its `llm.input_messages.<i>.message.content`, and the `llm.input_messages.<i>.message.contents.<j>.message_content.text` of each part with `message_content.type` `text` |

The agent's tools are part of what you told it, and any span can carry their definitions.
A model call's span usually does:

| Convention | The tools |
| --- | --- |
| OpenTelemetry GenAI | `gen_ai.tool.definitions`, a list of definitions, each `{"type", "name", "description", "parameters"}`, with parameters as a JSON Schema whose `properties` give each parameter's `description`. It can be a list or its JSON text |
| OpenInference | `llm.tools.<i>.tool.name`, `llm.tools.<i>.tool.description` and `llm.tools.<i>.tool.json_schema`. The last is the provider's own definition as JSON text. It supplies the name and description if the other two don't, and the parameters: its `function`'s, its own `parameters` or `input_schema`, or the schema itself if it's the parameters' schema |

A span's texts are joined by a blank line, in the order the table gives them, each text
once. If a turn's spans carry more than one distinct text, the response's instructions are
each distinct text once, in the order their spans started, separated by a blank line.

The tools are stored separately from the texts on the turn's `tools`: each distinct tool
once, in the order their spans started, with its name, its description, and each
parameter's name and description. When a rule reads a response's `instructions.text`, it
gets the texts and then each tool: a line with its name and description, then a line for
each parameter with its name and description, or just its name if it has none. Each
description is on one line:

```text
Tool cancel_order: Cancels an order that has not shipped.
- order_id: The order's number.
- reason
```

The prompt for a rule given `INSTRUCTIONS` includes the texts, then one line listing the
tools the agent was given, by name. Their descriptions are under the tools the package
declares, on every prompt. If no response in a run carries instructions, the run says so
at the end, and every rule that gives `response.instructions` to the LLM judge then sees
that you told the agent nothing.

A span records one of the agent's model calls if it's a call to a model under either
convention. It gives the model and the tokens used:

| Convention | It's a model call if | Model | Prompt tokens | Output tokens | Prompt tokens served by the cache | Prompt tokens written to the cache |
| --- | --- | --- | --- | --- | --- | --- |
| OpenTelemetry GenAI | `gen_ai.operation.name` is `chat`, `text_completion` or `generate_content` | `gen_ai.response.model`, else `gen_ai.request.model` | `gen_ai.usage.input_tokens` | `gen_ai.usage.output_tokens` | `gen_ai.usage.cache_read.input_tokens` | `gen_ai.usage.cache_creation.input_tokens` |
| OpenInference | `openinference.span.kind` is `LLM` | `llm.response.model_name`, else `llm.model_name`, else `llm.request.model_name` | `llm.token_count.prompt` | `llm.token_count.completion` | `llm.token_count.prompt_details.cache_read` | `llm.token_count.prompt_details.cache_write` |

Each such span is one model call, recorded on the turn that matches its trace, whether the
turn was accepted or failed, in the order the spans started. A count that isn't given as a
non-negative whole number is treated as unknown, never as zero. A span that sums an
agent's model calls, such as `invoke_agent`, doesn't count as one.

The report gives the agent's model calls, their tokens and, if the rate table prices the
model, their cost, on each conversation and over the run, and `cost` adds that cost to the run's
model cost. You pay for these, so the figure appears next to Evenwhen's but never in its ledger, and it's never reserved or billed
against a budget ([What a run says](results.md#the-report)).

The run warns at the end about spans that belong to no turn, and the conversations'
summary counts them:

- `spans_outside_any_turn`: spans under a trace no turn was sent with. If no turn's spans
  arrived, the agent isn't propagating the `traceparent` header. If they did, these are most
  likely spans of requests no turn made: on a spoken run, the package's `create_account` and
  `snapshot` calls to your service carry no `traceparent`, and a web framework that traces each
  request, such as FastAPI, exports spans of each one. They're discarded and change no result. What
  must be under the conversation's `traceparent` is the agent's own work: its model calls, the
  instructions they carry and its tool calls, including any it runs in a background task or
  another thread.
- `spans_after_their_episode`: spans that arrived after their conversation's spans were
  read. `--spans-wait-seconds` is shorter than the exporter's batch delay.

A mutant, a copy of the agent with a fault injected on purpose, sets the span attribute
`evenwhen.fault_ran` where its changed code runs, and each agent turn keeps the values its
spans carry. `calibrate` reads them to know the conversations the fault took effect on ([The
score on injected faults](results.md#the-score-on-injected-faults)).

Several frameworks record a tool call's span without its arguments or result unless you
turn on content capture. The run counts those as `in_spans_without_arguments_or_results`.
Turn capture on in your agent's staging deployment.

## The system under test

What was tested comes from the same spans. Nothing about it is declared in the package.
The run reports the models the agent's model calls name, and the service that sent them,
from `service.name` and `service.version` on each span's OpenTelemetry resource. Each
agent turn records how many of its spans arrived and which services they came from. Set
both resource attributes in your agent's OpenTelemetry SDK, for example with
`OTEL_SERVICE_NAME` and `OTEL_RESOURCE_ATTRIBUTES=service.version=...`, and the report
names the version it tested.

When the first conversation of a run ends, the run says which system it's testing:

```text
note: on the first conversation played, the system under test, as the agent's spans report it: the model deepseek/deepseek-v4.1-flash, from the service order-desk at version 2.4.1. If that is not the system meant to be tested, stop the run now, before the rest of it is paid for.
```

If no span names a model, it says why. If the agent reported its calls or instructions in
its replies or frames and exported no spans, the run notes that it doesn't know which
models the agent used, and that `--agent-version` records what you say it runs. That's a
valid setup:

```text
note: on the first conversation played, which models the agent used is not known: the agent exported no spans, and `--agent-version` records what the operator says it runs.
```

The run warns, and tells you to stop it, if its spans record no model call or its model
calls name no model.

If the package declares tools, and no call, instructions or span from the agent reached the
run on the first conversation the agent replied in, the run stops there, since every rule
that reads a tool call would say it did not come up. It plays conversations one at a time
until then, so this costs one conversation. As soon as a span from the agent arrives, the other
conversations start, while the first is still being played. It writes that conversation as a whole run,
judges nothing, exits 1, and says what to set. Run the command again with `--force` once the
agent exports its spans. If you know your agent exports none, pass `--allow-no-spans`, with
`run --resume` to keep that conversation and play the rest. The run summary's `no_spans` says
how many planned conversations weren't played.

The report opens with the system under test across every conversation run, in the same
words. An agent that exported no spans, which is allowed, is noted with what was asked for
and what happened.
