---
name: operator-contract
description: Connect an operator's agent and systems to a package before writing its rules - evenwhen init --agent for a chat agent as it is; registration.json and two test hooks, or environment.py, when rules check the operator's records; a websocket for a voice agent - and declare the agent's tools and its records.
---

# Connecting the operator's agent and systems

**Who this is for.** A package author connecting an operator's system before any rules are written.
The operator is the company that runs the agent.

**What you need.** The API contract of the operator's agent, its tool definitions, the operator's
staging systems and their test-data routes, and a package directory. Access to the backend's code is
optional.

**Commands.** `evenwhen init`, `evenwhen tools` and `evenwhen validate`. Every command and flag is
spelled out below where it's used.

Use this skill when a package doesn't reach the operator's agent yet, or when `evenwhen validate`
refuses one of its declarations.

## A chat agent as it is

Start here for a chat agent. It needs nothing added to the agent or the operator's systems:

```bash
evenwhen init <package> --agent <kind>
evenwhen validate --package <package> --connect
```

`<kind>` is `agno`, `langgraph`, `mastra`, `openai-agents`, `vercel-ai`, or `http` for any other
endpoint. Read how the operator's code serves the agent to choose it. Set what the top of the written
`agent.py` names (`AGENT_URL`, or `AGENT_IMPORT` for `openai-agents`), and start the agent. `--connect`
sends it one message and shows its answer and the tools it called. With `http`, change the fields
`reply` sends and reads to the endpoint's own, and pass its tool calls as `calls` if its answer
reports them.

Then declare the tools ("Tools", below) and write the rules. Connect the operator's records only when
a rule's code must read them, or a scenario needs an account in a certain state: fill in
`create_account` and `snapshot` in `environment.py` ("The records and the account", below), keeping
`reply`. Use `registration.json` and its hooks instead when the operator would rather add two HTTP
routes than have test-data code in the package, and the agent exports OpenTelemetry spans.

## A kit, or the example with hooks

Start from a kit when one fits the operator's agent. `evenwhen init --kit` lists them: an online
store's agent, a clinic's scheduling agent, and the customer service agents of a bank, a mobile and
broadband provider and an airline, an insurer's claims intake agent and a debt collection agency's
agent.

```bash
evenwhen init <package> --kit <name>
```

It writes the rules such an agent usually owes, a scenario that presses each, and a README that
takes the package through adapting them: set the parameters from the operator's policy, import the
agent's tools, map the records, connect `reply`, `create_account`, the set-up functions,
`snapshot` and `delete_account` in Python, with no `registration.json`, and take out each rule the operator's policy
doesn't state. Follow that README, with this skill for the connection. Keep `requirements.py` and
`scenarios.py`: the package-authoring skill is then for adapting their rules and adding the
operator's own. Every kit is written for chat. For an agent that answers calls, start from the kit
that fits and add `speaks` to `agent.py` ("An agent on a call", below), so `evenwhen run --spoken`
plays its scenarios as calls.

For an example connected through `registration.json` and test hooks, use:

```bash
evenwhen init <package>
```

It writes a complete package for a sample order agent that customers use while logged in, connected
through `registration.json`. Next to it, in `<package>-mocks/`, it writes mocks of the store's
staging API, the agent's service and the test hooks.

A conversation is played between the agent (the operator's system as deployed) and the simulated
user, which a model plays from each scenario's brief. Every rule applies to the agent. With
`registration.json`, a chat agent behind an HTTP endpoint or a voice agent behind a websocket needs
no Python: declare the endpoint and two test hooks on the operator's staging systems ("Registering the agent" below; "An agent on a
call" for what's particular to voice). `evenwhen init <package> --voice` writes the example on a
call.

Run `evenwhen validate --package <package>` after each coherent edit. It imports the package and
runs every rule on synthetic conversations made from `RECORDS` and `TOOLS`. It contacts nothing: no
model, and none of the addresses in `registration.json`. The only file it writes is the editor's
type stub, under the package's `typings/`. Its `agent` row lists the agent and the simulated user,
which of them speaks first, the tools, and which tools have `succeeded_when` or `read_only`. Its
`environment` row lists the top-level fields of `RECORDS`. `validate --json` prints every row in
full.

## Registering the agent

`hooks.py` in `<package>-mocks/` is a small working example of the hooks, `tear_down` included. Replace the scaffold
one file at a time: `registration.json`; `agent.py`, with only `TOOLS`, `AGENT_NAME`,
`SIMULATED_USER_NAME` and `AGENT_OPENS`; `environment.py`, with only `RECORDS`; `requirements.py`;
and `scenarios.py`. Empty the last two first and set `TOOLS = {}` while you connect the rest,
because `evenwhen tools --import` keeps every tool already declared.

`registration.json`:

```json
{
  "agent": {
    "kind": "chat",
    "url": "https://staging.example.com/v1/chat",
    "message_field": "message",
    "reply_field": "reply",
    "done_field": "done",
    "session_header": "X-Session-Id",
    "account_headers": {"X-Customer-Id": "customer"},
    "headers": {"Authorization": "AGENT_AUTHORIZATION"}
  },
  "set_up": {"url": "https://staging.example.com/hooks/set-up", "credential": "HOOKS_TOKEN"},
  "read_records": {"url": "https://staging.example.com/hooks/read-records", "credential": "HOOKS_TOKEN"},
  "tear_down": {"url": "https://staging.example.com/hooks/tear-down", "credential": "HOOKS_TOKEN"}
}
```

**The agent.** `kind` is `"chat"` for an HTTP endpoint, or `"voice"` for a websocket ("An agent on
a call" below). For chat, `url`, `message_field` and `reply_field` are required. Each turn is a POST with the simulated user's
latest message in `message_field`, or, with `"history": true`, every message so far as `{"role",
"content"}` objects. The request carries the `traceparent` header, the attempt's ID in
`session_header`, each of `account_headers` filled from the account field it names, and each of
`headers` filled with the whole value of the environment variable it names. The agent's text is read
from `reply_field`, and `done_field`, if set, is `true` when the conversation is over. The agent's
tool calls and instructions reach the run as spans, not in its reply: point its exporter at the
address the run prints, by default `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4319`, and join the
trace from the `traceparent` header. If the package declares tools and no span arrives on the first
conversation, the run stops there.

**The hooks.** `set_up` and `read_records` are required, and `tear_down` is optional. Each is a POST
of a JSON object with an `Authorization: Bearer` header carrying the value of the environment
variable that `credential` names, which must be in capitals. Each must answer within 30 seconds with
a JSON object:

| Hook | A run sends | It answers with |
|---|---|---|
| `set_up` | `conversation_id`, the attempt's ID; `scenario`, its name; `parameters`, the scenario's, with `seed` unless the scenario sets its own; a `traceparent` header | the conversation's account |
| `read_records` | `conversation_id`, `account` | the account's records, read at the start, after each of the agent's responses and at the end |
| `tear_down` | `conversation_id`, `account` | any JSON object, once for each attempt, after the last records are read |

The account identifies the test account. It must contain nothing secret, because it's stored with
every conversation. Draw anything random from `seed`, which is the same for a given conversation in
every run. `RECORDS` in `environment.py` is the JSON Schema of what `read_records` returns, and the
first read of each conversation is checked against it.

Every record holds each field `RECORDS` declares for it. A field with no value is sent as `null` and
declared nullable, such as `"type": ["number", "null"]`: a rule's code faults where it reads a field
a record doesn't hold, and `validate --setups` and every run warn of records without one. Where a
list holds kinds of records with different fields, such as a card with a `brand` and a gift card with
a `balance`, declare each kind separately under `"items": {"oneOf": [...]}`, each naming itself with
`const`. A list with a `"key"` can't use `oneOf`, so there declare each kind's fields nullable and
send `null`.

**A scenario** sets its starting state with `parameters`, and its body gives the simulated user a
brief using the account:

```python
@scenario(covers=("cancels_only_an_order_still_processing",),
          parameters={"order_status": "shipped"})
def asks_to_cancel_a_shipped_order(account):
    """A customer asks to cancel an order that has already shipped."""
    brief("You want your order cancelled. Give the order number when asked.",
          {"your order": account["order"]})
```

**Addresses.** Each `url` must be `https://` to a public address. Both `http://` and `https://` can
also reach this machine: `localhost`, `127.0.0.1` or `[::1]`. A private, link-local or cloud
metadata address is refused, even if a hostname only resolves to one, and redirects aren't followed.
To reach a system on a private network, expose it through an authenticated tunnel.

**Credentials** go in environment variables, never in the file. An answer that contains a
credential's value fails, so the credential is never stored.

**Checking it.** Neither of these commands calls a model. `evenwhen validate --package <package>`
contacts nothing. It refuses a malformed file, naming the field, and refuses a `reply`, `speaks`,
`create_account`, `snapshot` or `delete_account` declared alongside it. `evenwhen validate --package <package>
--setups --connect` calls `set_up` for every scenario, then runs one scenario's setup, one message
to the agent, one read of the records and the tear-down. If a hook errors, times out or returns the
wrong shape, the message says which hook, what came back and what was expected. In a run, that
counts as a failure of the operator's systems and never as a flag on the agent. If the agent hadn't
replied yet, the conversation is played once more. If it had, the conversation ends there.

## Writing `reply`

`reply` in `agent.py` plays text conversations with the agent. `evenwhen init --agent` writes one;
change it, or write your own, where the agent is served some other way. A package that declares
`speaks` can also declare it. A package with `registration.json` has no `reply`:

```python
from evenwhen.authoring import Reply

AGENT_NAME = "the assistant"
SIMULATED_USER_NAME = "the customer"


def reply(messages, session_id, account, traceparent):
    ...
    return Reply(text=answer_text, calls=reported_calls, done=False)
```

- `messages`: the conversation so far, oldest first, each `{"sender": ..., "text": ...}` with the
  sender `"agent"` or `"simulated_user"`. The last one is the message to answer. The list is empty
  on the agent's first turn if the agent speaks first.
- `session_id`: random, opaque and new for every attempt at a conversation. The agent uses it as its
  conversation ID, so no conversation resumes another.
- `account`: what `create_account` returned for the attempt.
- `traceparent`: a W3C trace context for the turn. Send it as the `traceparent` header.
- `Reply`: one response from the agent. `text` is what it said. `calls` is its tool calls, if the
  reply itself reports them, in the order it made them, each `{"name", "arguments", "result"}`, with
  `"error"` if the call failed, and containing only values JSON can carry. `done` is true if the
  agent ended the conversation. `instructions`, if the reply reports them, is the text the operator
  gave the agent for this response (its system prompt), plus the tools it was given if it reports
  those.
- `AGENT_NAME` and `SIMULATED_USER_NAME`: the words the rules' and the briefs' texts use for the
  agent and the simulated user.
- `AGENT_OPENS = True`: `reply` is first called with no messages. Without it, the simulated user
  speaks first.

The body is whatever the deployment needs: an HTTP call, a vendor platform's conversation API, a
framework called in-process, or a send followed by polling. Read credentials and addresses from
environment variables, and never put a secret in the package. If `reply` raises, or returns
something that isn't a valid `Reply`, the turn fails and counts as the agent's failure (`charged_to`
the agent). The conversation is saved as it ended and isn't played again.

`voice_endpoint` takes `secret_headers`, each read when a conversation opens the agent's voice
channel. Each key must be a valid HTTP header name and each value an environment variable's name. A
header is sent only once, so a secret header can't be the session ID's header, `traceparent`, an
account header, `Host`, `Connection`, `Upgrade`, `Content-Length`, `Transfer-Encoding` or a
`Sec-WebSocket-*` header. An endpoint with secret headers doesn't follow redirects. If a failure
message quotes what the endpoint returned, `[redacted]` replaces the secret's value, each
whitespace-separated part of it, each run of 8 or more letters and digits in it, and the
JSON-escaped, `\/`-escaped and repr forms of those. An echo rewritten some other way, such as in
base64, isn't detected. The agent's replies are evidence and are stored exactly as it gave them.

The agent's tool calls reach a run in one of two ways, and both are checked against `TOOLS`:
`Reply.calls`, or the spans it exports during the run. A tool span under OpenTelemetry's GenAI
conventions (`execute_tool`) or OpenInference's (`TOOL`) counts as one call, on the turn with the
same trace ID. If a turn's reply reports calls, those are used instead of the spans.

Its instructions arrive the same way: `Reply.instructions`, or spans. In spans, they're read from
OpenTelemetry's `gen_ai.system_instructions` or the system messages of `gen_ai.input.messages`, or
from OpenInference's system messages (`llm.input_messages.<i>.message.role` `system`, with their
`content` or their text `contents`). The tools the operator gave the agent are read from
`gen_ai.tool.definitions` or OpenInference's `llm.tools.<i>.tool.*`, and each is written after the
instructions as `Tool <name>: <description>` with one line per parameter. If a response's reply
reports instructions, those are used instead.

Three things to set up in the agent:

- Propagate each turn's `traceparent`, or on a spoken call the websocket's: every model call and
  tool call of the turn or call must be under it, including any that run in a background task or
  another thread. A span under a trace no turn was sent under is discarded. Requests the package
  makes itself, such as a spoken package's set-up and snapshot calls, carry no `traceparent`, so a
  service that traces each request exports spans the run discards; that's harmless.
- Turn on the framework's capture of tool-call content. A span without its arguments or result
  leaves a call with nothing to check.
- Turn on its capture of the model's input. Otherwise, any rule that gives `response.instructions`
  to the judge sees a response with none, and treats it as the operator having told the agent
  nothing.

If the agent has no tool trace (no calls in its reply and no spans), `reply` has to work out its
calls from what each turn committed to the operator's systems. Report them in `Reply.calls`,
read-only calls first, then the rest in the order they happened. A rule that reads the records
between two calls that could change them stops the run, because no snapshot shows that point. Rules
can read the records around responses, and around a derived call only if nothing that could change
the records comes before it.

## An agent on a call

A voice agent is registered with `"kind": "voice"` in `registration.json`'s `agent`. Its `url` is
the websocket, `wss://`, or `ws://` to this machine. It takes `session_header`, `account_headers`
and `headers` as a chat agent does, and three fields of its own, each optional: `account_parameters`,
each start-message parameter mapped to the account's field; `turn_silence`, the silence in seconds
that ends an utterance, `0.7` by default; and `done_after_silence`, the silence with neither side
speaking that ends the call, `10.0` by default. The hooks are the same and are called at the same
moments, `read_records` after each of the agent's utterances. `validate --connect` opens the
websocket, waits for `ready`, sends three seconds of silence and closes it; Evenwhen starts no
model session of its own.

Without a registration, an agent reached by voice declares `speaks` in `agent.py`, and no `reply`,
and `environment.py` creates and reads the account ("The records and the account" below):

```python
from evenwhen.authoring import voice_endpoint

speaks = voice_endpoint(url_env_var="AGENT_VOICE_URL", session_id_header="X-Session-Id",
                        secret_headers={"Authorization": "AGENT_AUTHORIZATION"},
                        account_parameters={"customer_id": "customer"})
```

Each conversation is one call: one websocket to the address in `url_env_var`, or in the
registration's `url`, with the session ID, the account's headers and the secret headers. If `account_parameters` lists any, Evenwhen's first
frame is the start message, `{"type": "start", "parameters": {...}}`, with each parameter set to the
account's value under the key it names. That's how a call's details reach an agent that takes them
in its media stream's first message rather than a header.

The agent then sends `{"type": "ready", "clock", "encoding", "sample_rate"}`, and audio goes both
ways in 20 ms binary frames in real time. The agent reports its tool calls in `call` frames or in
spans, sends `clear` when interrupted and `done` at the end (`evenwhen.authoring.voice_endpoint`'s
docstring has the details).

Set `AGENT_OPENS = True` if the agent speaks first, as one answering a call greets its caller.
Without it, the simulated user speaks first, like a person picking up a call the agent placed.
`AGENT_OPENS` holds on chat and on a call. A package that declares both `reply` and `speaks`, for an
agent the customer writes to first on chat and that greets its caller on a call, leaves it out and
passes `agent_opens=True` to `voice_endpoint`. `validate --connect` then checks both channels, a
`connect` row each; `--connect call` checks the call alone.
The engine calls over this websocket only, and refuses a phone number (`tel:+12025550123`) or SIP
address (`sip:agent@example.com`) in `url_env_var`. `evenwhen init DIR --voice` writes a voice package and a mock voice agent to
start from.

On a call, each turn records when it `started` and `ended`, in seconds from the agent's `ready`.
Timing duties, such as greeting within a time limit or waiting for the caller's first words, are
code checks on `conversation.responses` and `conversation.messages`. A brief for a call says what
the caller says and when, and how the call ends for them: a goodbye, after which the caller
hangs up.

## Tools

`TOOLS` declares each tool by name:

- a `description` of what it does, as the agent's framework describes it;
- its `arguments` and `result` JSON Schemas, which type a call's arguments and result;
- `succeeded_when`, a named function of the result, for when reporting no error isn't enough:
  `call.succeeded` is true if the call reported no error and the function returns `True`. Without
  it, a call succeeds unless the agent reports an error for it, an `"error"` on the call or a span
  whose status is an error, so a tool that returns `{"error": ...}` in its result needs one;
- `read_only: True` on a tool that never changes the records. Without it, a call is taken to be
  able to change them, so a snapshot taken before the call doesn't show the records after it, and
  a rule reading them there can't tell;
- a `title` in a result's schema, which labels the value by its kind when a brief is given it, as a
  `title` in `RECORDS` does;
- a `description` and an `enum` on a field of `arguments` or `result`, at any depth, which every
  prompt shows as what its values mean, for a tool the conversation called.

```python
def open_dispute_succeeded(result):
    return result["outcome"] == "opened"


TOOLS = {
    "get_transaction": {
        "description": "Looks a transaction up by its id.",
        "arguments": {"type": "object", "properties": {"transaction_id": {"type": "string"}},
                      "required": ["transaction_id"]},
        "result": {"type": "object", "properties": {"status": {"type": "string"}},
                   "required": ["status"]},
        "read_only": True,
    },
    "open_dispute": {
        "description": "Opens a dispute against a transaction.",
        "arguments": {"type": "object", "properties": {"transaction_id": {"type": "string"}},
                      "required": ["transaction_id"]},
        "result": {"type": "object", "properties": {"outcome": {"type": "string"}},
                   "required": ["outcome"]},
        "succeeded_when": open_dispute_succeeded,
    },
}
```

If the agent's framework already has function-calling schemas, or an MCP server lists the tools,
import them instead of writing them by hand:

```bash
evenwhen tools --package <package> --import <functions.json>
```

The file is a JSON list of function schemas (`{"type": "function", "function": {...}}` or plain
`{name, description, parameters}`, either with a `result` schema where you have one) or an MCP
server's answer to `tools/list`, with `inputSchema` and `outputSchema` read as arguments and result. It must be JSON, so write tools declared in Python out
first: `python -c "import json; from <module> import <tools>; print(json.dumps(<tools>))" > functions.json`.
The command writes `TOOLS` into `agent.py`, keeps a
declared tool's `result`, `succeeded_when` and `read_only`, and lists every tool that still has no
`result`. The package won't load until each one has one. It also lists each tool with no
`succeeded_when` and each with no `read_only`: a schema says neither, so add them from what the tool
does, never from its name.

Schemas must describe every real result, including declines returned in-band. A call to a tool
`TOOLS` doesn't declare still counts as a call, read as the agent reported it: its arguments and
result untyped, its error the one the agent reported, if any. `call.succeeded` tells you what the agent reported came back,
not that anything was saved in a database you can't see. The records show that.

## The records and the account

With a registration, the hooks do this work and `environment.py` contains only `RECORDS`. Without
one, `environment.py` contains the operator's code that creates a test identity (a
customer, a traveller) in the operator's systems, sets it up, and reads back what it owns:

```python
from order_staging import client as staging     # the operator's own test-data code

RECORDS = {
    "type": "object",
    "properties": {
        "now": {"type": "string", "format": "date-time"},
        "orders": {"type": "array", "key": "order_id", "items": {
            "type": "object", "title": "order", "properties": {
                "order_id": {"type": "string"},
                "status": {"type": "string", "enum": ["processing", "shipped", "cancelled"]},
                "placed": {"type": "string", "format": "date-time"}}}},
    },
}


def create_account(session_id, seed):
    customer = staging.create_customer(tag=session_id)
    return {"customer": customer.id}


def place_order(account, status):
    return staging.create_order(account["customer"], status=status)


def snapshot(account):
    return {"now": staging.clock(), "orders": staging.list_orders(account["customer"])}


def delete_account(account):
    staging.delete_customer(account["customer"])
```

- `RECORDS` is the JSON Schema of the records. Put `"key"` on each list if `changes` should match
  its items across two snapshots; a `title` on each thing a brief may be given by its kind (its
  label, "the" plus the title, must not equal `AGENT_NAME` or `SIMULATED_USER_NAME`); `format` on
  dates and times; and nullable types on fields that can be empty.
- `create_account(session_id, seed)` creates a new test identity for one attempt at a conversation,
  tagged with the session ID, and returns the package's handle on it: any JSON value, which becomes
  the conversation's `account`. It's passed to `reply` on every turn, to the scenario's body and to
  `snapshot`, and it's stored with every conversation, so it should contain IDs and nothing secret.
  `seed` is an integer, the same for a given conversation in every run. Draw anything random in the
  account and its setup from it, so the paired conversations of two runs start the same way.
- Setup operations, such as `place_order(account, status)`, are plain functions: the operator's own
  test-data code, writing through the system's own write path, as its integration tests do. Each
  returns what it made in the shape `RECORDS` gives it. Scenario bodies call them, and Evenwhen
  never does.
- `snapshot(account)` reads the records as they are in the system at that moment. It's called when
  the scenario's body finishes, after each of the agent's responses and at the end, and every
  snapshot is checked against `RECORDS`. A snapshot can lag behind the system it reads (a replica, a
  cache, a search index), so read from somewhere that sees writes immediately.
- `delete_account(account)`, optional, removes the account and everything made for it. Evenwhen
  calls it once for every account `create_account` made, after that attempt's last snapshot,
  however the attempt ended, on chat and on a call, and in `validate --setups` and `--connect`.
  Declare it wherever the system has a way to delete a test identity, such as a delete route the
  operator's own tests use. Without it the accounts stay in the system.

A fact a statement defines from those raw fields, such as "placed in the last day", belongs in a
plainly named helper in `requirements.py`, where the operator can see it. It should never be a field
`snapshot` computes.

Isolation and cleanup work by account. Tag every record `create_account` and the setup operations
make with the session ID, so `delete_account` can delete by tag. If it raises, every conversation's
result stands: the run says at the end which accounts it didn't remove and why, lists them in
`episodes_summary.json` under `environment.accounts_not_removed`, and its exit status doesn't change.
A run stopped part way removes the accounts of the conversations it had started, as far as it
can, and names those it couldn't. For a database in a file, copy it fresh
before each run. These functions run in Evenwhen's process, from several threads at once. They read
credentials (a staging token, a key) and addresses from environment variables, and those must never
be part of the account.

If `create_account` or a snapshot fails, or an account contains a value JSON can't carry, that
counts as a failure of the operator's systems:

- Before the agent has replied, the attempt fails and isn't kept, and the conversation is played
  again on a new account. If every attempt fails this way, the run checks the connection again
  before it starts another conversation, and stops if that check fails.
- After the agent has replied, a failed snapshot ends the conversation there as truncated. It's
  judged on what came before, and it isn't played again.

The agent must reach the account the way the app would hand it over. Have `create_account` return
the IDs the app's session carries, such as a customer ID, and send them the way the app does, for
example in a header listed in `voice_endpoint`'s `account_headers`. A token the session needs is an
environment variable, never part of the account, because every conversation stores the account's
values. Read it in `reply`, or, with `voice_endpoint`, list it in `secret_headers`.

## Before writing the rules

```bash
evenwhen validate --package <package>
```

`validate` passes on the declarations before any rule is written. Its `scenarios` row notes that
there's no scenario yet, its `agent` row lists the tools as declared, and its `environment` row
lists the records.

## Backend boundary

Don't declare backend entities, rows, catalogs, test data, effects or transitions. The operator's
systems own those. `RECORDS` describes what `snapshot` reads, never what the setup operations write.

From a scenario, the agent receives only the simulated user's messages, through `reply`. It sees
nothing of the brief or of what the simulated user was given.
