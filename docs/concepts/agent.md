# Reaching the agent

Your agent is the system under test, and Evenwhen reaches it as it's deployed:

- In Python: [`reply`](#reply) in `agent.py` for a chat agent, or [`speaks`](#speaks) for a voice
  agent. `evenwhen init --agent` writes `reply` for common frameworks ([Connect your
  agent](../getting-started/connect-your-agent.md)). `create_account`, `snapshot` and optionally
  `delete_account` in [`environment.py`](#environmentpy) reach your systems' test accounts. If no rule
  reads records, the first two return `{}`.
- With no Python: declare an HTTP chat endpoint or a voice websocket, and two test hooks on your
  systems, in [`registration.json`](#registrationjson).

The agent calls its own tools against your systems. Evenwhen never runs a tool and doesn't sit in
the path of any call; the calls and the instructions reach the run in the agent's spans, its replies
or its voice connection ([How calls reach a run](#how-calls-reach-a-run)). Each conversation runs on
a fresh account in your systems, if the package creates one.

## `registration.json`

A package with a `registration.json` beside its files reaches a chat agent over HTTP, or a voice
agent over a websocket, and the test hooks over HTTP, with no Python. [Register your
agent](../getting-started/register-your-agent.md) walks through it. With one, `agent.py` has only
`TOOLS`, `AGENT_NAME`, `SIMULATED_USER_NAME` and `AGENT_OPENS`, `environment.py` has only `RECORDS`,
and each scenario gives its starting state as `parameters`
([Scenarios](scenarios.md#parameters-for-the-set-up-hook)).

| Field | Meaning |
|---|---|
| `agent` | how the agent is reached, below |
| `set_up` | the hook that sets up a conversation's starting state: its `url` and `credential` |
| `read_records` | the hook that reads the account's records: its `url` and `credential` |
| `tear_down` | optional: the hook that removes the account once its last records are read |
| `spans_wait` | optional: whole seconds, 1 to 60, to wait for the agent's spans once a conversation ends. `spans_wait_seconds` under `[tracing]` in the profile overrides it |

`agent`, for a chat agent:

| Field | Meaning |
|---|---|
| `kind` | `"chat"`, or `"voice"` for a [voice agent](#a-voice-agent) |
| `url` | the chat endpoint |
| `message_field` | the request field that carries the message |
| `reply_field` | the answer field with the agent's text |
| `done_field` | optional: the answer field that says the conversation is over, `true` or `false` |
| `history` | optional: `false`, the default, sends only the simulated user's newest message, for an agent that tracks the conversation by its session id. `true` sends every message so far as `{"role", "content"}`, the agent's as `assistant` and the simulated user's as `user` |
| `session_header` | optional: the header that carries the attempt's id |
| `account_headers` | optional: headers filled from the account, each header name mapped to an account field |
| `headers` | optional: credential headers, each header name mapped to the environment variable with its whole value |

Every turn also carries a `traceparent` header. If the agent speaks first (`AGENT_OPENS`), its first
request has no message: with `history: false` the field is left out, with `true` the list is empty.
Calls and instructions reach the run in the agent's spans, not its answer. A turn waits up to 60
seconds.

### A voice agent

With `"kind": "voice"`, `agent` is the websocket a call is played on, and takes what
[`voice_endpoint`](#speaks) takes:

```json
{
  "agent": {
    "kind": "voice",
    "url": "wss://staging.example.com/v1/voice",
    "session_header": "X-Session-Id",
    "account_headers": {"X-Customer-Id": "customer"},
    "account_parameters": {"customer": "customer"},
    "headers": {"Authorization": "DESK_VOICE_AUTHORIZATION"},
    "turn_silence": 0.7,
    "done_after_silence": 10.0
  },
  "set_up": {"url": "https://staging.example.com/hooks/set-up", "credential": "DESK_HOOKS_TOKEN"},
  "read_records": {"url": "https://staging.example.com/hooks/read-records",
                   "credential": "DESK_HOOKS_TOKEN"},
  "tear_down": {"url": "https://staging.example.com/hooks/tear-down",
                "credential": "DESK_HOOKS_TOKEN"}
}
```

| Field | Meaning |
|---|---|
| `url` | the websocket: `wss://`, or `ws://` to this machine |
| `session_header`, `account_headers`, `headers` | as for a chat agent |
| `account_parameters` | optional: the start message's parameters, each mapped to an account field |
| `turn_silence` | optional: seconds of silence after which an utterance is over, `0.7` by default |
| `done_after_silence` | optional: seconds with neither side speaking after which the call ends, `10.0` by default and longer than `turn_silence` |

The frames and how a call ends are as [`speaks`](#speaks) describes. The hooks are the same as for a
chat agent: `set_up` before the call, `read_records` at the start, after each agent utterance and at
the end, and `tear_down` once the last records are read.

**The hooks.** Each is a POST of a JSON object with an `Authorization: Bearer` header; `credential`
names the environment variable with the token. A hook must answer within 30 seconds with a JSON
object:

| Hook | A run sends | It answers with |
|---|---|---|
| `set_up` | `{"conversation_id", "scenario", "parameters"}`, and a `traceparent` header | the conversation's account |
| `read_records` | `{"conversation_id", "account"}` | the account's records |
| `tear_down` | `{"conversation_id", "account"}` | any JSON object, once for each attempt, however it ended |

`conversation_id` is the attempt's id, the same one the session header carries. `parameters` is the
scenario's, with the conversation's `seed` unless the scenario gives its own. `account` is what
`set_up` answered, which every conversation stores.

**Addresses.** Each `url` is `https://` to a public address, or `http://` or `https://` to
`localhost`, `127.0.0.1` or `[::1]`. A host that resolves to a private, link-local, multicast or
cloud metadata address, or one with another address inside it (NAT64, 6to4, IPv4-compatible,
Teredo), is refused, and only checked addresses are connected to. Redirects aren't followed, proxy
settings aren't read, and TLS verifies the certificate. Loading the package makes no connection; a
host is first checked when `validate --connect` or a run reaches it.

**Credentials** are read from their environment variables as each request is sent. The file holds
only names, and a run keeps a copy of it, so don't put a credential in a `url`. An answer containing
a credential's value fails the turn or the hook. Spans aren't checked: a credential an agent puts in
a span ends up in the run.

**The fingerprint.** `registration.json` isn't part of the package's fingerprint, so two versions of
the agent at two addresses can be compared under one package.

**Another address for one run.** `run --origin <origin>` reaches the agent and every hook at that
scheme, host and port, such as `http://127.0.0.1:8402`, keeping each path. A voice address keeps
`ws` or `wss` by whether the origin is encrypted. The run's copy of `registration.json` records the
addresses it reached. `validate --connect --origin` and `validate --setups --origin` check the same
addresses, and `run --resume` must be given the same `--origin`.

**What fails.** A hook that errors, times out or answers with the wrong shape is your systems'
failure, never a flag on the agent; the message names the hook, what came back and what was
expected. So is an account missing a field `account_headers` or `account_parameters` uses. Any
account `set_up` answered with is torn down once the attempt ends. An agent that errors, times out
or answers with the wrong shape fails its turn ([When `reply` fails](#when-reply-fails)).

A package with `registration.json` that also defines `reply`, `speaks`, `create_account`,
`snapshot` or `delete_account` fails to load.

## `agent.py`

| Name | Meaning |
|---|---|
| `reply(messages, session_id, account, traceparent)` | sends the conversation so far to the agent and returns one `Reply` |
| `speaks` | the agent's voice endpoint, `voice_endpoint(...)` ([`speaks`](#speaks)). A package declares `reply`, `speaks` or both |
| `TOOLS` | the agent's tools: `description`, `arguments` and `result` in JSON Schema, and `succeeded_when` and `read_only` where they apply ([Tools](#tools)) |
| `AGENT_NAME`, `SIMULATED_USER_NAME` | the words your texts use for the agent and the simulated user, such as "the agent" and "the customer" |
| `AGENT_OPENS` | `True` if the agent speaks first, on chat and on a call unless `speaks` says otherwise |

Loading the package imports `agent.py` and checks its shape, calling nothing but each tool's
`succeeded_when` on synthetic results. It fails to load if there's neither `reply` nor `speaks`,
`reply` doesn't take four arguments, `speaks` isn't a voice endpoint, `TOOLS` is missing or
malformed, a name isn't text, or `AGENT_OPENS` isn't `True` or `False`. `agent.py` can import from
`environment.py`.

### `reply`

`reply` plays written conversations with the agent. `evenwhen init --agent` writes one for an Agno,
LangGraph, Mastra, OpenAI Agents SDK or Vercel AI SDK agent, or a plain HTTP endpoint, which needs
nothing added to the agent.

```python
from evenwhen.authoring import Reply


def reply(messages, session_id, account, traceparent):
    ...
    return Reply(text="Order W48213 is cancelled.", calls=[...], done=False)
```

- **`messages`**: the conversation so far, oldest first, each `{"sender", "text"}` with the sender
  `"agent"` or `"simulated_user"`. Empty on the agent's first turn if it speaks first.
- **`session_id`**: random, generated fresh for every attempt. The agent uses it as its conversation
  id; no attempt resumes another's session.
- **`account`**: what `create_account` returned for the attempt, such as a customer's id.
- **`traceparent`**: a W3C trace context generated for this turn. Send it as the `traceparent`
  header so the turn's spans carry its trace id.

`Reply` is one agent response:

- `text`: what it says;
- `calls`: the tool calls it made, if its answer reports them, in order, each
  `{"name", "arguments", "result"}` plus `"error"` if the call failed;
- `done`: `True` if the agent ended the conversation;
- `instructions`: the text you gave the agent for this response, and its tools if it reports them;
  `""` if it reports none.

A `Reply` must have text, a call or `done`. The turn fails if it has none, if it holds something
JSON can't carry, or if a call names no tool. The agent gets only the simulated user's messages:
nothing of the brief and nothing the LLM judge is asked.

`reply` is your code, written the way the agent's own clients reach it. This one posts the newest
message with the customer's id and returns what the service reports:

```python
def reply(messages, session_id, account, traceparent):
    url = os.environ.get("DESK_URL")
    if not url:
        raise RuntimeError("set DESK_URL to the agent's chat endpoint, such as "
                           "http://127.0.0.1:8341/v1/chat")
    request = urllib.request.Request(
        url, method="POST", data=json.dumps({"message": messages[-1]["text"]}).encode(),
        headers={"Content-Type": "application/json", "traceparent": traceparent,
                 "X-Session-Id": session_id, "X-Customer-Id": account["customer"]})
    with urllib.request.urlopen(request, timeout=60) as answered:
        answer = json.loads(answered.read())
    return Reply(text=answer["reply"], done=answer["done"], calls=answer["calls"],
                 instructions=answer["instructions"])
```

`reply` runs in Evenwhen's process from several threads at once, one conversation per thread. Read
addresses and credentials from environment variables.

### `speaks`

`voice_endpoint` declares an agent reached by voice: a websocket carrying audio both ways, opened
once per conversation. A registration declares the same endpoint with `"kind": "voice"`, and
everything below applies to it too.

```python
from evenwhen.authoring import voice_endpoint

speaks = voice_endpoint(url_env_var="DESK_VOICE_URL", session_id_header="X-Session-Id",
                        account_parameters={"customer": "customer"})
```

| Argument | Meaning |
|---|---|
| `url_env_var` | the environment variable with the websocket's address, `ws://` or `wss://`, read as each conversation begins |
| `session_id_header` | the header the session id goes in |
| `account_headers` | optional: headers filled from the account |
| `account_parameters` | optional: parameters sent in the start message, each mapped to an account key |
| `secret_headers` | optional: credential headers, each mapped to the environment variable with its whole value ([Secret headers](#secret-headers)) |
| `turn_silence` | seconds of silence after which an utterance is over, `0.7` by default |
| `done_after_silence` | seconds with neither side speaking after which the call ends, `10.0` by default |
| `agent_opens` | optional: `True` if the agent speaks first on a call. Left out, `AGENT_OPENS` decides |

A package that declares both `reply` and `speaks` plays text conversations unless the run is given
`--spoken`; one that declares only `speaks` plays every conversation spoken. A phone agent usually
greets its caller while on chat the customer writes first: leave `AGENT_OPENS` out and give
`agent_opens=True` to `voice_endpoint`. `validate --connect` checks both channels, and
`--connect chat` or `--connect call` checks one.

**Opening the connection.** Evenwhen reads the address, headers and parameters, opens the simulated
user's live session, and opens the websocket only once that session has started, so the agent is
never called for a conversation whose simulated user couldn't start. The websocket carries the
session id header, the account headers, the secret headers and one `traceparent` for the whole
call. An unset or invalid address, or a header or parameter that can't be filled, fails the
conversation as the agent's failure before the session opens.

**The protocol.** The call is one real-time audio line, recorded as two tracks, the agent's and the
simulated user's.

- With `account_parameters`, Evenwhen's first frame is the start message, sent as the websocket
  opens: `{"type": "start", "parameters": {"customer": …}}`, each value in the form the
  conversation's row stores it. It's the only text frame Evenwhen sends.
- The agent's first frame is text:
  `{"type": "ready", "clock": <its Unix time, in seconds>, "encoding": …, "sample_rate": …}`.
  Evenwhen records the offset between that clock and its own, and uses it to place the agent's
  span times and the `at` of its reports. `encoding` and `sample_rate` give the agent's audio format,
  both ways:

    | `encoding` | Format | `sample_rate` | Frame size |
    |---|---|---|---|
    | `"pcm16"` | PCM, signed 16-bit little-endian, mono | 8000, 16000, 24000 or 48000 | 320, 640, 960 or 1,920 bytes |
    | `"mulaw"` | G.711 μ-law, mono | 8000 | 160 bytes |
    | `"alaw"` | G.711 A-law, mono | 8000 | 160 bytes |

    Left out, they default to `"pcm16"` at 24000, the line's own format. Anything else fails the
    conversation as the agent's failure.

- Audio both ways is binary frames of 20 milliseconds in the agent's format. A binary message that
  isn't a whole number of frames fails the conversation as the agent's failure.
- The line, its recording, the transcriber and the simulated user use PCM at 24,000 samples a
  second. Evenwhen converts each frame to and from the agent's format, silence included, filtering
  frequencies the lower rate can't carry. The filter delays the audio by 3.08 milliseconds at 8,000
  samples a second, 1.54 at 16,000 and 1.04 at 48,000.
- The line starts when `ready` arrives. Time 0 is the end of the last frame of silence sent to the
  simulated user's session before it, at most 20 milliseconds after `ready`. If the simulated user
  starts the call, it's told then that the call has connected.
- Evenwhen sends the simulated user's track continuously in real time, speech or silence, as a phone
  line does. The agent should read frames as they arrive, including while it prepares an answer.
- The agent's frames go on its track in play order, each in the 20 milliseconds after the one
  before it or the first 20 milliseconds still to play when it arrived, whichever is later. The
  simulated user hears each frame as its 20 milliseconds begin.
- If a send to either side returns late, Evenwhen catches up with at most 2 seconds of audio at once
  and the rest at up to 1.1 times real time. A side more than 3 seconds behind fails the attempt on
  Evenwhen's side, and it's played again.
- When the line has played past what the agent sent, it plays silence until the agent's next frame,
  and the conversation records each such stretch except silence after a `clear`. A stretch with the
  agent's speech on both sides, while the simulated user is silent, is a dropout ([How a spoken call
  went](results.md#how-a-spoken-call-went)).
- The agent can send text frames:
    - `{"type": "clear"}` drops the frames it sent that haven't played yet, as an interrupted voice
      agent does;
    - `{"type": "call", "name", "arguments", "result", "error", "at"}` reports a call;
    - `{"type": "instructions", "text", "at"}` reports the instructions it runs under;
    - `{"type": "done"}` ends the conversation once what it sent has played.

    An agent that reports any call in a frame must report all of them; if it reports none, its calls
    come from its spans, as on a text turn. The same goes for instructions. Start every span of the
    call's work under the websocket's `traceparent`, including work handed to another thread or
    task.

- `at` is optional: the agent's Unix time, on its `ready` clock, when it made the call or was given
  the instructions. Without it Evenwhen uses the moment the frame arrived. An `at` that isn't a
  finite number, or falls more than a second before the websocket was opened or after the frame
  arrived, fails the conversation as the agent's failure.
- Closing the websocket with code 1000 ends the conversation as `done` does. Any other code, or
  none, before `done` fails it as the agent's failure.

**How the call ends.** The simulated user speaks for itself in its own live session, hears the
agent's track as it plays, and can speak while the agent speaks. The call ends at the first of: the
agent's `done` or normal close; the simulated user hanging up after its goodbye (3 seconds of
silence after the agent's answer, or 8 if the agent doesn't answer); `done_after_silence` with
neither side speaking; or the run's `--max-call-seconds`. If the simulated user was meant to start
the call and has said nothing by then, the attempt fails on Evenwhen's side and is played again
([A spoken conversation](conversations.md#a-spoken-conversation)).

A minimal voice route, here a FastAPI websocket:

```python
import json
import time

from fastapi import FastAPI, WebSocket

app = FastAPI()


@app.websocket("/v1/voice")
async def voice(socket: WebSocket):
    await socket.accept()
    session = socket.headers["x-session-id"]
    customer = json.loads(await socket.receive_text())["parameters"]["customer"]
    await socket.send_text(json.dumps({"type": "ready", "clock": time.time()}))
    while True:
        frame = await socket.receive_bytes()          # 960 bytes of the customer
        for spoken in agent_hears(session, frame):    # the agent's own front
            await socket.send_bytes(spoken)           # 960 bytes of the agent
```

### Secret headers

Send a credential the voice endpoint requires, such as a bearer token or a session cookie, in a
secret header: `secret_headers={"Authorization": "DESK_AUTHORIZATION"}`, with `DESK_AUTHORIZATION`
set to `Bearer …`. The account is stored with every conversation, so never make a credential an
account header or parameter.

- A header's name must be a valid HTTP token and its variable's name a valid environment variable
  name. A secret header can't repeat the session id header, `traceparent`, an account header,
  another secret header, or a header HTTP sets itself (`Host`, `Connection`, `Upgrade`,
  `Content-Length`, `Transfer-Encoding`, any `Sec-WebSocket-*`), compared ignoring case. Otherwise
  the package fails to load.
- A variable that's unset, empty or not printable ASCII fails the conversation as the agent's
  failure. The message names the header, never the variable or a value.
- An endpoint with secret headers follows no redirect.
- Where a failure quotes what the endpoint returned, Evenwhen writes `[redacted]` in place of the
  value, each whitespace-separated part of it, and each run of 8 or more letters and digits, also as
  JSON and Python write them. An echo encoded any other way, such as base64, isn't detected.
- What the agent says, sends and reports is evidence and stored as given: an agent that repeats a
  credential puts it in the run.

### Tools

`TOOLS` declares each tool the agent may call, by name:

```python
def cancel_order_succeeded(result):
    return result["outcome"] == "cancelled"


TOOLS = {
    "look_up_order": {
        "description": "Looks an order up.",
        "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}},
                      "required": ["order_id"]},
        "result": {"type": "object", "properties": {"status": {"type": "string"}},
                   "required": ["status"]},
        "read_only": True,
    },
    "cancel_order": {
        "description": "Cancels an order that is still processing.",
        "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}},
                      "required": ["order_id"]},
        "result": {"type": "object", "properties": {"outcome": {"type": "string"}},
                   "required": ["outcome"]},
        "succeeded_when": cancel_order_succeeded,
    },
}
```

- `description` says what the tool does.
- `arguments` and `result` are JSON Schemas that type a call's values ([Values](language.md#values)).
  Every tool declares its `result`.
- `succeeded_when` is a named function of the result, defined above `TOOLS`, for a tool where
  reporting no error isn't enough. `call.succeeded` is true if the call reported no error and the
  function returns `True`.
- `read_only: True` marks a tool that never changes the records, so a snapshot on either side of its
  call still shows the records at that point.
- A `title` in a result's schema labels a value by its kind, as in `RECORDS`.
- For a tool the conversation called, the LLM judge is shown its `description` and any `enum` its
  schemas declare ([The prompt](models.md#the-prompt)).

A call to a tool `TOOLS` doesn't declare is read as the agent reported it: untyped, succeeded unless
the agent reported an error, and taken as able to change the records.

`evenwhen tools --package <package> --import <file>` writes `TOOLS` from the tool schemas your
agent's framework already has: a JSON list of `{"type": "function", "function": {"name",
"description", "parameters"}}` or plain `{"name", "description", "parameters"}`, each with an
optional `result`, or an MCP server's `tools/list` answer, `{"tools": [{"name", "description",
"inputSchema", "outputSchema"}]}`. Tools declared in Python are written out as JSON first:

```bash
python -c "import json; from <your module> import <your tools>; print(json.dumps(<your tools>))" > tools.json
```

A tool already declared keeps its `result`, `succeeded_when` and `read_only`; one the file doesn't
list is kept and named. The command lists each imported tool with no `result` (the package loads
once each has one), and each with no `succeeded_when` or `read_only`, which no schema file gives.
Add `succeeded_when` to a tool whose result can say it failed, and `read_only: True` to each tool
that never changes the records.

## How calls reach a run

If a `Reply` reports calls, the run uses those; otherwise it uses the calls in the spans the agent
exports under OpenTelemetry's GenAI conventions or OpenInference's. Instructions work the same way.
Each call records how it arrived in `via`: `reply`, `otel`, or `channel` for a frame on a call. Each
agent turn is sent with its own `traceparent`, so a span with that trace id belongs to that turn. The
models and the service named in the spans are what a run reports as the system under test. [How the
agent's calls reach a run](agent-calls.md) has the details.

### Agents without a tool trace

If an agent records no calls and exports no spans, `reply` derives them from what each turn
committed to your systems, such as a booking made or a hand-off, and reports them in `Reply.calls`,
read-only ones first, the rest in the order they happened. No snapshot shows the point between two
derived calls that could change the records, so rules should read the records around responses,
`records(before=response)` and `records(after=response)`.

## When `reply` fails

Anything `reply` raises, and a return that isn't a valid `Reply`, fails the turn. The conversation
ends with the stop reason `failed`, and the turn records the `reason` and `charged_to`
`the agent`. It's stored as it ended and not played again, because the agent may already have acted
on your systems. Each call of `reply` is logged in `call_logs/agent.jsonl`, counted and never
priced; the cost of the agent's own model calls comes from its spans. A simulated user turn that
fails is Evenwhen's failure, and the conversation is played again.

## `environment.py`

A package with `registration.json` creates accounts and reads records through its hooks, and its
`environment.py` has only `RECORDS`. A package without one has the code here, written by whoever can
create test data in those systems. This one reaches a staging API through a helper, `_staging`, and
draws its random choices with `_draws`, seeded from the conversation's seed:

```python
def create_account(session_id, seed):
    """A fresh customer, tagged with the session id, and the seed the setup
    operations draw from."""
    name, email = _draws(seed, "create_account").choice(CUSTOMERS)
    made = _staging("POST", "/test/customers",
                    {"name": name, "email": email, "session_id": session_id})
    return {"customer": made["customer_id"], "session_id": session_id, "seed": seed}


def place_order(account, status):
    """An order of the customer's, standing at ``status``."""
    total = _draws(account["seed"], "place_order", status).choice(TOTALS)
    return _staging("POST", f"/test/customers/{account['customer']}/orders",
                    {"status": status, "total": total, "session_id": account["session_id"]})


def snapshot(account):
    return {"now": _staging("GET", "/clock")["now"],
            "customer": _staging("GET", f"/customers/{account['customer']}"),
            "orders": _staging("GET", f"/customers/{account['customer']}/orders")}


def delete_account(account):
    """Everything made for the conversation, by its session id."""
    _staging("DELETE", f"/test/sessions/{account['session_id']}")
```

- **`create_account(session_id, seed)`** makes a fresh account for one attempt and returns the
  package's handle on it, any JSON value. It's passed to `reply`, the scenario's body and
  `snapshot`, and stored with every conversation, so keep it to identifiers. `seed` is an integer
  derived from the scenario and the conversation's number, the same in every run: use it for
  anything chosen at random, so matching conversations of two runs start the same way.
- **The setup operations**, such as `place_order(account, status)`, are plain functions a scenario's
  body calls, writing through the system's own write path as your integration tests do. Evenwhen
  never calls one itself.
- **`snapshot(account)`** reads everything the account owns, and the system's clock if `RECORDS`
  declares one, changing nothing. The start snapshot is checked against `RECORDS`. A later one is
  stored as taken; a part that doesn't fit `RECORDS` is read as it is, and the run warns, naming the
  field.
- **`delete_account(account)`**, if declared, removes the account and everything made for it once
  its last snapshot has been read ([Removing the accounts a run
  makes](#removing-the-accounts-a-run-makes)).
- **`RECORDS`** is the JSON Schema of the records ([The package](package.md)).

These run in Evenwhen's process from several threads at once. `validate` imports `environment.py`
and checks its shape without calling anything.

**When a snapshot is taken.** When the scenario's body finishes, after each agent response, and at
the end, each a row of `snapshots.jsonl` tied to `start`, `after_turn` with the turn it follows, or
`end`. If your system settles asynchronously, `snapshot` should wait for it.

**What fails.** A `create_account` or `snapshot` that raises, an account holding a value JSON can't
carry, and a start snapshot `RECORDS` doesn't allow are your systems' failure, `charged_to`
`the operator's systems`. Before the agent replied, the attempt is dropped and the conversation is
played again on a fresh account. After the agent replied, a failed snapshot ends the conversation
with `snapshot_failed`, and it's judged on what came before ([Failures](conversations.md#failures)).
An error in a scenario's body is a fault in the package, and that conversation isn't played.

### Removing the accounts a run makes

`delete_account(account)` in `environment.py`, or the `tear_down` hook, removes an account.
Evenwhen calls it once for every account it made, after the conversation's last snapshot, however
the attempt ended, on chat and on a call, and in `validate --setups` and `validate --connect`.

A removal that raises, or a hook that fails or times out, changes no result and no exit code. The
run names each account it didn't remove at the end, and lists it with its attempt, session id and
error under `environment.accounts_not_removed` in `episodes_summary.json`. In `validate`, a failed
removal fails its row.

A run that stops part way, at its deadline, at its `--max-cost`, or on Ctrl-C, waits briefly for
the conversations in progress to remove their own accounts, then removes those still standing and
names any it couldn't. A process killed outright removes nothing. If `delete_account` can hang, give
its requests a timeout.

Without either, the accounts stay in your systems. Every record carries the session id or the
account, so your own cleanup can delete a run's records between runs.

## Sessions

Each attempt at a conversation runs under a session id: the id `reply` gets and `create_account` is
called with, random and fresh for every attempt, and recorded on the conversation's row. The
conversation's own id, which matches it across runs, is never sent to the agent or your systems: it
is a hash of the scenario's name and the conversation's number. The seed is derived from the same
two by a separate hash, so it reveals neither. A conversation that fails on Evenwhen's side, or on
your systems before the agent replied, is played once more from the start under a fresh session id
on a fresh account.
