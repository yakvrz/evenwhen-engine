# Reaching the agent

Your agent is the system under test, and Evenwhen reaches it as it's deployed.

- An agent behind an HTTP chat endpoint or a voice websocket needs no code. Declare the
  endpoint and your test hooks in `registration.json` ([`registration.json`](#registrationjson)).
  A voice agent is called over a live audio connection ([`speaks`](#speaks) describes it).
- A package can instead reach the agent and your systems in Python: `reply` or `speaks` in
  `agent.py`, and `create_account`, `snapshot` and, if you want the accounts removed,
  `delete_account` in `environment.py`.

The agent calls its own tools against your systems. Evenwhen never runs a tool and doesn't
sit in the path of any call. The calls the agent made, and the instructions you gave it,
reach the run in the spans it exports or on its voice connection ([How calls reach a
run](#how-calls-reach-a-run)).

Each conversation runs on a fresh account in your systems. Your `set_up` hook creates it,
your `read_records` hook reads it and your `tear_down` hook removes it, or, without a
registration, `environment.py` does all three ([`environment.py`](#environmentpy)).

## `registration.json`

A package connects to its agent and its systems with no Python if it has a
`registration.json` next to its files: a chat agent over HTTP, or a voice agent over a
websocket, and the test hooks over HTTP either way. [Register your
agent](../getting-started/register-your-agent.md) walks through it. With one, `agent.py`
has only `TOOLS`, `AGENT_NAME`, `SIMULATED_USER_NAME` and `AGENT_OPENS`, `environment.py`
has only `RECORDS`, and each scenario gives its starting state as `parameters`
([Scenarios](scenarios.md#parameters-for-the-set-up-hook)).

| Field | Meaning |
|---|---|
| `agent` | how the agent is reached, below |
| `set_up` | the hook that sets up a conversation's starting state: its `url` and `credential` |
| `read_records` | the hook that reads the account's records back: its `url` and `credential` |
| `tear_down` | optional: the hook that removes the account once its last records are read: its `url` and `credential` |
| `spans_wait` | optional: whole seconds, from 1 to 60, to wait for the agent's spans once a conversation ends. `run --spans-wait-seconds` overrides it |

`agent`:

| Field | Meaning |
|---|---|
| `kind` | `"chat"`, for an agent reached over HTTP. A voice agent is `"voice"` ([A voice agent](#a-voice-agent)) |
| `url` | the address of the chat endpoint |
| `message_field` | the request field that carries the message |
| `reply_field` | the answer field that has the agent's text |
| `done_field` | optional: the answer field that says the conversation is over, `true` or `false` |
| `history` | optional: `false`, the default, sends only the simulated user's newest message, for an agent that tracks the conversation by its session id. `true` sends every message so far, each `{"role", "content"}`, with the agent's under the role `assistant` and the simulated user's under `user` |
| `session_header` | optional: the header that carries the attempt's id |
| `account_headers` | optional: headers filled from the account, each header's name mapped to the account's field |
| `headers` | optional: headers that carry a credential, each header's name mapped to the environment variable with its whole value |

Every turn also carries the `traceparent` header. If the agent speaks first
(`AGENT_OPENS`), its first request has no message: with `history: false` the field is left
out, and with `true` the list is empty. Calls and instructions reach the run in the
agent's spans, not in its answer ([How calls reach a run](#how-calls-reach-a-run)). A turn
waits up to 60 seconds.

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
| `kind` | `"voice"` |
| `url` | the websocket's address: `wss://`, or `ws://` to this machine |
| `session_header` | optional: the header that carries the attempt's id |
| `account_headers` | optional: headers filled from the account, each header's name mapped to the account's field |
| `account_parameters` | optional: the start message's parameters, each mapped to the account's field with its value |
| `headers` | optional: headers that carry a credential, each header's name mapped to the environment variable with its whole value |
| `turn_silence` | optional: the silence, in seconds, after which an utterance is over. `0.7` by default |
| `done_after_silence` | optional: the silence, in seconds, with neither side speaking, after which the call ends. `10.0` by default, and longer than `turn_silence` |

The channel, its frames and how a call ends are as [`speaks`](#speaks) describes. The
hooks are the same as for a chat agent, sent the same bodies at the same moments:
`set_up` before the call, `read_records` at the start, after each of the agent's
utterances and at the end, and `tear_down` once the last records are read. An account
missing a field `account_headers` or `account_parameters` uses is the set-up hook's
failure. The channel is held to the same address rules as every other connection a
registration makes, and doesn't follow redirects.

**The hooks.** Each is a POST of a JSON object with an `Authorization: Bearer` header.
`credential` is the name of the environment variable with the token, in capitals. A hook
must answer within 30 seconds with a JSON object:

| Hook | A run sends | It answers with |
|---|---|---|
| `set_up` | `{"conversation_id", "scenario", "parameters"}`, and a `traceparent` header | the conversation's account |
| `read_records` | `{"conversation_id", "account"}` | the account's records, at the start, after each agent response, and at the end |
| `tear_down` | `{"conversation_id", "account"}` | any JSON object, once for each attempt, however it ended |

`conversation_id` is the attempt's id, the same id the session header carries.
`parameters` is the scenario's, with the conversation's `seed` unless the scenario gives
its own. `account` is what `set_up` answered with, which every conversation stores.

**Addresses.** Each `url` is `https://` to a public address, or `http://` or `https://` to
this machine: `localhost`, `127.0.0.1` or `[::1]`. Every connection resolves its host and
is refused if any address the name resolves to is private, link-local, multicast or the
cloud metadata address, or has another address inside it (NAT64, 6to4, IPv4-compatible,
Teredo). It connects only to an address it checked. Redirects aren't followed, proxy and
environment settings aren't read, and TLS verifies the host's certificate. Loading the
package makes no connection, so it only rejects what the file itself shows. A host name is
first checked when `validate --connect` or a run reaches it. A command that reaches neither
the agent nor the hooks, such as `judge` or `calibrate`, doesn't check the addresses at all.

**Credentials** are read from their environment variables as each request is sent. The
file has only names, and a run stores a copy of it, `registration.json`, as a record of
how it reached the agent, so don't put a credential in a `url`. An answer containing a
credential's value fails the turn or the hook, so it isn't stored. Spans aren't checked:
if an agent puts a credential in a span, it ends up in the run.

**The fingerprint.** `registration.json` isn't part of the package's fingerprint, so you
can compare two versions of the agent at two addresses under one package.

**Another address for one run.** `run --origin <origin>` reaches the agent and every hook at
that scheme, host and port, such as `http://127.0.0.1:8402`, keeping each path the file gives,
without changing the file. A voice agent's address keeps `ws` or `wss` by whether the origin is
encrypted. The run's own copy of `registration.json` records the addresses it reached, and its
report says where it reached the agent. `validate --connect --origin <origin>` and `validate
--setups --origin <origin>` check the same addresses. A run resumed with `--resume` must be given
the same `--origin`.

**What fails.** A hook that errors, times out or answers with the wrong shape is your
systems' failure, like a `create_account` or `snapshot` that raises
([`environment.py`](#environmentpy)). It's never a flag on the agent. The message says
which hook, what came back and what was expected. An account missing a field
`account_headers` uses is the set-up hook's failure. Any account `set_up` answered with is
torn down once the attempt ends, however it ended, that one included; a `set_up` that
failed answered with none, so there's nothing to tear down. A `tear_down` that fails changes no
result, and the run warns about it ([Removing the accounts a run
makes](#removing-the-accounts-a-run-makes)). An agent that errors, times out or
answers with the wrong shape fails its turn ([When `reply` fails](#when-reply-fails)).

A package with `registration.json` that also defines `reply`, `speaks`, `create_account`,
`snapshot` or `delete_account` fails to load: it can reach its agent and its systems only
one way.

## `agent.py`

| Name | Meaning |
|---|---|
| `reply(messages, session_id, account, traceparent)` | sends the conversation so far to the agent and returns one response, a `Reply` |
| `speaks` | the agent's voice endpoint, `voice_endpoint(...)`, if it's reached by voice ([`speaks`](#speaks)). A package declares `reply`, `speaks` or both |
| `TOOLS` | each of the agent's tools: its `description`, its `arguments` and `result` in JSON Schema, and `succeeded_when` and `read_only` if they apply ([Tools](#tools)) |
| `AGENT_NAME`, `SIMULATED_USER_NAME` | the words your texts use for the agent and the simulated user, such as "the agent" and "the customer" |
| `AGENT_OPENS` | `True` if the agent speaks first. Without it, the simulated user speaks first. It holds on chat and on a call, unless `speaks` says otherwise for a call |

Loading the package calls nothing in `agent.py` except each tool's `succeeded_when`, on
synthetic results. The module is imported and its shape checked. The package fails to
load, with a message saying what's wrong, if:

- there's neither a `reply` nor a `speaks`;
- `reply` doesn't take four arguments;
- `speaks` isn't a voice endpoint;
- there's no `TOOLS`, or a tool is malformed;
- `AGENT_NAME` or `SIMULATED_USER_NAME` isn't text;
- `AGENT_OPENS` isn't `True` or `False`.

`agent.py` can import what `environment.py` defines.

### `reply`

`reply` runs written conversations for an agent declared in `agent.py`, such as a voice
agent that also declares `speaks`. A chat agent on its own is reached through
`registration.json`, with no `reply`.

```python
from evenwhen.authoring import Reply


def reply(messages, session_id, account, traceparent):
    ...
    return Reply(text="Order W48213 is cancelled.", calls=[...], done=False)
```

- **`messages`** is the conversation so far, oldest first, each a dict
  `{"sender", "text"}` with the sender `"agent"` or `"simulated_user"`. The last one is
  the message to answer. The list is empty on the agent's first turn if it speaks first.
- **`session_id`** is random and opaque, generated fresh for every attempt at a
  conversation. The agent uses it as its conversation id: every call in one attempt has
  the same one, and no attempt resumes another's session.
- **`account`** is what `create_account` returned for the attempt: whatever identifies its
  fresh test identity, such as a logged-in customer's id.
- **`traceparent`** is a W3C trace context generated for this turn. Send it as the
  `traceparent` header, so the spans the agent records for the turn carry its trace id.

`Reply` is one agent response:

- `text`: what it says, which the simulated user reads;
- `calls`: the tool calls it made for this response, if its answer reports them, in the
  order it made them. Each is `{"name", "arguments", "result"}`, plus `"error"` if the
  call failed, and nothing else;
- `done`: `True` if the agent ended the conversation; `False` by default;
- `instructions`: the text you gave the agent for this response, its system prompt, and
  the tools it was given if it reports them, as the agent reports it; `""` by default, if
  the reply reports none.

A `Reply` must have some text, a call, or `done`. The turn fails if it has none of those,
if its text, instructions or a call contains something JSON can't carry, such as a
non-finite number or a lone surrogate, or if a call names no tool.

The agent gets only the simulated user's messages from the scenario. It gets nothing from
the brief and nothing of what the LLM judge is asked.

`reply` is your code, written the way the agent's own clients reach it. This one posts the
customer's newest message to the agent's service, with the customer's id from the account,
and returns the calls and the instructions the service reports:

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

`reply` runs in Evenwhen's own process, from several threads at once, one conversation per
thread. It should read the address and credentials it needs from environment variables.

### `speaks`

`voice_endpoint` declares an agent reached by voice in Python: a websocket that carries
audio both ways, opened once for each conversation. A registration declares the same
endpoint with `"kind": "voice"` ([A voice agent](#a-voice-agent)), and everything below
applies to it as well.

```python
from evenwhen.authoring import voice_endpoint

speaks = voice_endpoint(url_env_var="DESK_VOICE_URL", session_id_header="X-Session-Id",
                        account_parameters={"customer": "customer"})
```

| Argument | Meaning |
|---|---|
| `url_env_var` | the environment variable with the websocket's address, `ws://` or `wss://`, read as each conversation begins |
| `session_id_header` | the header the session id goes in |
| `account_headers` | optional: headers filled from the account, each header's name mapped to the account key with its value |
| `account_parameters` | optional: the call's parameters, sent in the start message, Evenwhen's first frame on the websocket. Each parameter's name is mapped to the account key with its value |
| `secret_headers` | optional: headers that carry a credential, each header's name mapped to the environment variable with its whole value, read as each conversation begins ([Secret headers](#secret-headers)) |
| `turn_silence` | the silence, in seconds, after which an utterance is over: speech separated by less is one utterance. `0.7` by default |
| `done_after_silence` | the silence, in seconds, with neither side speaking, after which the conversation ends, if the simulated user hasn't hung up first. `10.0` by default |
| `agent_opens` | optional: `True` if the agent speaks first on a call, `False` if the caller does. Left out, `AGENT_OPENS` says it |

If a package declares both `reply` and `speaks`, a run plays text conversations unless you
tell it to play spoken ones. If it declares only `speaks`, every conversation is spoken, as
it is for a registered voice agent.

A phone agent usually greets its caller, while on chat the customer usually writes first. A
package for both leaves `AGENT_OPENS` out, so the customer writes first on chat, and gives
`agent_opens=True` to `voice_endpoint`, so the agent speaks first on a call.
`validate --connect` checks both channels, a `connect` row for each, and `validate --connect chat`
or `--connect call` checks one.

**Opening the connection.** Evenwhen first reads what it needs to open the websocket: the
address, the headers and the start message's parameters. It then opens the simulated
user's live session, and opens the websocket only once the session has started, so the
agent is never called for a conversation where the simulated user's session couldn't
start. It opens the websocket with the session id header, the account headers, the secret
headers, and one `traceparent` header for the whole conversation, which the agent
propagates to the spans it exports. The conversation fails as the agent's failure, before
the session opens, if the address is unset or isn't a valid `ws://` or `wss://` address,
including its host, port and brackets, or if a header or a parameter can't be filled.

**The protocol.** Evenwhen treats the call as one real-time audio line, recorded as two
tracks: one for the agent and one for the simulated user.

- If the endpoint has `account_parameters`, Evenwhen's first frame is text, the start
  message, sent as soon as the websocket opens and before it reads the agent's `ready`:
  `{"type": "start", "parameters": {"customer": …}}`. Each parameter carries the account's
  value under the key it names, in the form the conversation's row stores it, so a number
  is sent as a number and an object as an object. It's the only text frame Evenwhen sends.
  An endpoint without `account_parameters` gets none.
- The agent's first frame is text,
  `{"type": "ready", "clock": <its Unix time, in seconds>, "encoding": …, "sample_rate": …}`.
  As the frame arrives, Evenwhen records the offset between that clock and its own,
  accurate to within the time the frame took to arrive. It uses the offset to convert the
  agent's times: those of its spans, and the `at` of its reports. `encoding` and
  `sample_rate` give the format of the agent's audio, both ways:

    | `encoding` | Format | `sample_rate` | Frame size |
    |---|---|---|---|
    | `"pcm16"` | PCM, signed 16-bit little-endian, mono | 8000, 16000, 24000 or 48000 | 320, 640, 960 or 1,920 bytes |
    | `"mulaw"` | G.711 μ-law, mono | 8000 | 160 bytes |
    | `"alaw"` | G.711 A-law, mono | 8000 | 160 bytes |

    If left out, they default to `"pcm16"` and 24000, the line's own format, and the
    agent's audio is sent and recorded byte for byte. Any other value, or a pair not in
    the table, fails the conversation as the agent's failure, and the message gives what
    it sent and what's allowed.

- Audio both ways is binary frames of 20 milliseconds in the agent's format. A binary
  message that isn't a whole number of frames fails the conversation as the agent's
  failure, and the message gives the frame size.
- The line, its recording, the transcriber and the simulated user use PCM at 24,000
  samples a second. Evenwhen converts each agent frame to that as it arrives, and converts
  each frame it sends to the agent from that, including silence, so an agent in μ-law
  hears μ-law silence. If the rates differ, frequencies the lower rate can't carry are
  filtered out, 60 dB down from half its rate upward, and frequencies it can carry stay
  flat up to 85% of half its rate. Each direction produces one frame for each frame it's
  given, so the filter delays the audio: 3.08 milliseconds at 8,000 samples a second, 1.54
  at 16,000 and 1.04 at 48,000. If the agent sends a stretch of audio after a gap, and its
  track has gone silent by the time it arrives, the last few milliseconds of the stretch
  before it, still in the filter, are dropped.
- The line starts when `ready` arrives, continuing from the silence the simulated user's
  session has been sent since it started. The conversation's time 0 is the end of the last
  frame of that silence, at most 20 milliseconds after `ready` arrived. The simulated user
  is live on the line from then. If it starts the call, it's told at that moment that the
  call has connected.
- From then on, Evenwhen sends the simulated user's track continuously, in real time:
  speech while the simulated user speaks and silence otherwise, as a phone line does. The
  line plays in real time whether or not the agent reads it, so the agent should read
  frames as they arrive, including while it prepares an answer.
- The agent's frames go on its track in play order. Each goes in the 20 milliseconds after
  the one before it, or in the first 20 milliseconds of the line still to play when it
  arrived, whichever is later. So the track is what a listener hears, and when. The
  simulated user hears each frame as its 20 milliseconds begin.
- If a send to either side returns late, Evenwhen catches up with at most 2 seconds of
  audio at once and the rest no faster than 1.1 times real time, so the agent may need to
  read the line's frames that much faster than real time after a stall. A frame sent late
  is delivered late and keeps its place on the tracks. A side more than 3 seconds behind
  fails the attempt on Evenwhen's side, and it's played again, because Evenwhen can't tell
  a stall of its own from an agent that stopped reading.
- Audio that goes on from the agent's last frame, by the time the side that reaches the
  agent took it, is recorded right after that frame however late it reached Evenwhen: a
  phone call's frames, timed by the provider's stream, keep their places through a stall,
  and the simulated user hears them as soon as they arrive.
- If the line has played past the end of what the agent sent, it plays silence until the
  agent's next frame, and the conversation records each such stretch, except silence after
  a `clear`. A stretch with the agent's speech on both sides of it, while the simulated
  user is silent, is a dropout ([How a spoken call
  went](results.md#how-a-spoken-call-went)).
- The agent can send text frames:
    - `{"type": "clear"}` drops the frames it sent that haven't played yet, as a voice
      agent does when it's interrupted, along with any of that audio still in the rate
      conversion;
    - `{"type": "call", "name", "arguments", "result", "error", "at"}` reports a call;
    - `{"type": "instructions", "text", "at"}` reports the instructions it's running
      under;
    - `{"type": "done"}` ends the conversation, and the agent can close the websocket as
      soon as it has sent it.

    An agent that reports any call in a frame must report all of them. If it reports none,
    its calls come from its spans, as on a text turn. The same goes for instructions. Those
    spans are read from the call's trace: start every span of the call's work under the
    websocket's `traceparent`, the voice session's model calls, the model calls and tool calls
    of anything it hands work to, and the spans of a thread or task that work runs in.

- `at` is optional: the agent's Unix time, in seconds, on the clock its `ready` gave, when
  it made the call or was given the instructions. It's placed on the conversation's clock
  using the offset, as a span's start is, so a call made during an utterance is placed in
  that utterance however late its report arrives, to within the offset's error. Without
  `at`, or with one after the frame arrived, Evenwhen uses the moment the frame arrived.
  The conversation fails as the agent's failure if `at` isn't a finite number, is `true`
  or `false`, or falls more than a second before Evenwhen began to open the websocket or
  more than a second after the frame arrived, which means it's a time on another clock or
  in other units.
- The agent closing the websocket with close code 1000, a normal close, ends the
  conversation as `done` does, once what it sent has played. Closing with any other code,
  or with none, before `done` fails the conversation as the agent's failure.

**How the call ends.** The simulated user is the person on the call with the agent, as its
brief describes, and speaks for itself in its own live session. It hears the agent's track
as it plays and speaks when it chooses, even while the agent is speaking. It starts the
call, unless the agent does (`AGENT_OPENS`). The conversation ends at the first of these:

- the agent's `done` or normal close;
- the simulated user hanging up: once it has said goodbye, 3 seconds with neither side
  speaking after the agent's answer, or 8 seconds if the agent hasn't begun to answer;
- `done_after_silence` with neither side speaking;
- the call lasting the run's time limit.

The number of utterances doesn't end it. If the simulated user was meant to start the call
and has said nothing when that silence would end it, the conversation fails on Evenwhen's
side and is played again. If the agent starts the call, its silence ends the conversation
like any other silence.

A minimal voice route, here a FastAPI websocket, takes the frames it's sent and answers in
kind. How it hears and speaks is up to your agent:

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

A spoken conversation's recording, one track for the agent and one for the simulated user,
is stored in the run as evidence, and its timing and transcript come from it ([A spoken
conversation](language.md#a-spoken-conversation)).

### Secret headers

If a voice endpoint requires a credential, such as a bearer token, an API key or a session
cookie, send it in a secret header. `secret_headers` maps each header's name to the
environment variable with the header's whole value:
`secret_headers={"Authorization": "DESK_AUTHORIZATION"}`, with `DESK_AUTHORIZATION` set to
`Bearer …`. The account's values are stored with every conversation, so never make a
credential an account header or an account parameter.

- **Names.** A header's name must be a valid HTTP token, and its variable's name a valid
  environment variable name: a letter or `_`, then letters, digits and `_`. If the
  declaration isn't a mapping, or a name is invalid, the package fails to load. The error
  gives the header, never what was given for its variable.
- **Each header is sent once.** The package fails to load if a secret header has the same
  name as the session id header, `traceparent`, an account header or another secret
  header, or a header HTTP sets itself or that frames the connection (`Host`,
  `Connection`, `Upgrade`, `Content-Length`, `Transfer-Encoding` and any
  `Sec-WebSocket-*`). Names are compared ignoring case.
- **Read when each conversation begins.** A variable that's unset or empty, or has
  anything but printable ASCII, fails the conversation as the agent's failure, like an
  unset address. The failure gives the header, never the variable, which might be a
  credential written where its name should go, and never a value.
- **Sent only to the address the variable gives,** or through a proxy the environment or
  the system's settings give for it. An endpoint with secret headers follows no redirect.
  A redirect fails the conversation as the agent's failure, giving its status, and the
  scheme and host it points to if it's an `http`, `https`, `ws` or `wss` address, never
  its path or query.
- **Redacted if a failure quotes the endpoint.** If a failure says what the endpoint
  returned, such as an error's body, the reason a websocket closed, an exception's message
  or a frame outside the protocol, Evenwhen writes `[redacted]` in place of the value,
  each of its parts between whitespace, and each run of its letters and digits 8
  characters or longer. It does the same for each of those as a JSON string writes it,
  with `/` escaped as `\/`, and as a Python repr writes it. An echo rewritten any other
  way, such as in base64, URL-encoded or with `\u` escapes, or a shorter part, isn't
  detected and stays in the failure.
- **What the agent says is evidence,** and is stored as the agent gave it: its answers,
  what it says on the websocket, and the calls and instructions it reports. An agent that
  repeats a credential puts it in the run.

The names of the headers and variables are in `agent.py`, which a run records by its hash.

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
- `arguments` and `result` are JSON Schemas, which type a call's arguments and result
  ([Values](../concepts/language.md#values)). Every tool must declare its `result`.
- `succeeded_when` is a named function of the result, for a tool where reporting no error
  isn't enough. Define the function above `TOOLS`, which is built when `agent.py` is
  imported. `call.succeeded` is true if the call reported no error and the function
  returns `True`.
- `read_only: True` marks a tool that never changes the records, so a snapshot on either
  side of its call still shows the records at that point.
- A `title` in a result's schema labels a value by its kind, as a `title` in `RECORDS`
  does.
- For a tool the conversation called, the LLM judge is shown the `description` and the
  `enum` a field of `arguments` or `result` declares, at any depth, as what its values
  mean ([The prompt](../concepts/models.md#the-prompt)).

A call to a tool `TOOLS` doesn't declare is read as the agent reported it: its arguments and
result untyped, its error the one the agent reported, if any, and it succeeded unless the agent
reported an error. It is taken as a call that could change the records. Declare a tool to type
its values, give it a `succeeded_when`, mark it `read_only` and show the LLM judge what it does.

`evenwhen tools --package <package> --import <file>` writes `TOOLS` into `agent.py` from
the tool schemas your agent's framework already has. The file is a JSON list with entries
`{"type": "function", "function": {"name", "description", "parameters"}}` or plain
`{"name", "description", "parameters"}`, either with a `result` schema where your declaration
has one, or an MCP server's answer to `tools/list`,
`{"tools": [{"name", "description", "inputSchema", "outputSchema"}]}`. A Python file is
refused. If your tools are declared in Python, write them out as JSON first:

```bash
python -c "import json; from <your module> import <your tools>; print(json.dumps(<your tools>))" > tools.json
```

Each entry becomes
a tool's `description`, `arguments` and, if the file gives one, `result`. A tool already
declared keeps its `result`, `succeeded_when` and `read_only`. A tool `TOOLS` declares that the
file doesn't is kept as it is, and the command names each one: delete those your agent doesn't
have. Of the tools it imported, the command lists every one with no `result` yet, and the package
loads once each one has one. It also lists each with no `succeeded_when` and each with no
`read_only`, which no schema file says and the command doesn't guess. Without `succeeded_when`, a call succeeds unless the agent reports an
error for it, so add one to a tool whose result can say it failed. Without `read_only`, a
call is taken to be able to change the records, so add `read_only: True` to each tool that
never changes them, or a rule that reads the records on either side of its call can't tell.

## How calls reach a run

A call reaches a run in one of two ways, and both are checked against `TOOLS` the same
way. If a `Reply` reports calls, the run uses those. If it reports none, the run uses the
calls in the spans the agent exports, under OpenTelemetry's GenAI conventions or
OpenInference's. Instructions work the same way. Each call in a run's evidence says how it
arrived, `reply` or `otel`. Each agent turn is sent with its own `traceparent`, which the
agent propagates to its own instrumentation, so a span with that turn's trace id belongs
to that turn.

**In the reply.** If the agent's answer says what it called, `reply` returns that in
`Reply.calls`. The instructions it ran the turn with go in `Reply.instructions`, along
with its tools if the agent includes them in that text.

**In spans.** An agent instrumented with OpenTelemetry exports the spans of its tool calls
and model calls during the run. The models its model calls name, and the service its spans
come from, are what a run reports as the system under test. Nothing about that is declared
in the package. [How the agent's calls reach a run](agent-calls.md) has the details.

### Agents without a tool trace

If an agent records no calls and exports no spans, `reply` has to derive them from what
each turn committed to your systems: a booking made, a hand-off, a follow-up scheduled.
`reply` reports the calls it derives in `Reply.calls`, the read-only ones first, then the
rest in the order they happened.

A rule that reads the records between two calls that could change them can't finish, since
no snapshot shows that point. So rules should read the records around responses,
`records(before=response)` and `records(after=response)`, and around a derived call only
if nothing that could change the records comes before it in its response.

## When `reply` fails

Failures in your agent count against the agent. Anything `reply` raises, and a return that
isn't a valid `Reply`, fails the turn. The conversation ends with the stop reason
`failed`, and the failed turn records the `reason` and whose failure it is: `charged_to`
`the agent`. The conversation is stored as it ended and isn't played again, because
`reply` may have reached the agent, and the agent may have acted on your systems, before
the failure. Each call of `reply` is logged in `call_logs/agent.jsonl`, counted and never
priced. The cost of the agent's own model calls comes from its spans.

A simulated user turn that fails is Evenwhen's failure, and the conversation is played
again.

## `environment.py`

A package with a `registration.json` creates test accounts and reads their records through
its hooks, and its `environment.py` has only `RECORDS`. A package without one has the
code itself in `environment.py`, written by whoever can create test data in those systems.

This one reaches a staging API through a helper, `_staging`. It picks the customer and an
order's total with `_draws`, a random generator seeded afresh in each call from the
conversation's seed and the call's arguments:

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

- **`create_account(session_id, seed)`** makes a fresh account for one attempt at a
  conversation and returns the package's handle on it: any JSON value. The handle is
  passed to `reply`, to the scenario's body and to `snapshot`, and every conversation's
  row stores it, so it should have identifiers only and nothing secret. Your code should
  read any credentials it needs from environment variables. `seed` is an integer derived
  from the conversation's scenario and its number among that scenario's conversations, and
  it's the same for that conversation in every run. Use it for anything the account and
  its setup choose at random, so the matching conversations of two runs start the same
  way.
- **The setup operations**, such as `place_order(account, status)`, are plain functions a
  scenario's body calls, each returning what it made in the shape `RECORDS` gives it.
  They're your own test-data code, writing through the system's own write path, as your
  integration tests do. Evenwhen never calls one itself.
- **`snapshot(account)`** reads the records: everything the account owns, and the system's
  clock if `RECORDS` declares one. It changes nothing. The snapshot at the start, which
  your setup made, is checked against `RECORDS`. A later one shows what the agent did, and
  is stored as it was taken. If it doesn't fit `RECORDS`, for example because a new
  version of the agent writes a value `RECORDS` didn't foresee, a rule reads that part as
  it is, and the run warns about it, giving the field.
- **`delete_account(account)`**, if you declare it, removes the account and everything made
  for it, once its conversation's last snapshot has been read
  ([Removing the accounts a run makes](#removing-the-accounts-a-run-makes)). Without it, the
  accounts stay in your systems.
- **`RECORDS`** is the JSON Schema of the records ([The package](package.md)).

These run in Evenwhen's own process, from several threads at once, one conversation per
thread. `validate` imports `environment.py` and checks its shape without calling anything.

**When a snapshot is taken.** When the scenario's body finishes, after each agent
response, and at the end. Every snapshot is a row of `snapshots.jsonl`, tied to its point:
`start`, `end`, or `after_turn` with the number of the turn it follows. If your system
settles asynchronously, `snapshot` should wait for it.

**What fails.** These are your systems' failure, with `charged_to`
`the operator's systems` and the error's text:

- a `create_account` or `snapshot` that raises;
- an account with a value JSON can't carry, as `create_account` returns it or as the
  scenario's body leaves it, with its key given;
- a start snapshot `RECORDS` doesn't allow.

Before the agent replied, the attempt fails and isn't kept. The conversation is played
again on a fresh account. After two failed attempts it's written to `failed_to_run.jsonl`
with each attempt's error, and the run checks the connection again before it starts
another conversation, stopping if that check fails.

After the agent replied, a snapshot that fails ends the conversation, truncated at that
point (`snapshot_failed`). It's stored, judged on what came before, and not
played again ([Failures](conversations.md#failures)).

An error in a scenario's body is the package's failure: a fault on that conversation,
which isn't played.

**Clean up by account.** Every record `create_account` and the setup operations write has
the session id or the account, so `delete_account` can remove them all by it.

### Removing the accounts a run makes

`delete_account(account)` in `environment.py`, or the `tear_down` hook in
`registration.json`, removes an account. Evenwhen calls it once for every account it made,
after the conversation's last snapshot has been read, however the attempt ended: kept,
failed, truncated, or failed before the agent replied and played again on a fresh account.
An account that was made counts even if the scenario's body or the first snapshot then
failed. It's called on chat and on a call alike, and by `validate --setups` and
`validate --connect`, whose rows say what was removed.

A removal that raises, or a hook that fails or times out, changes no result. The run says
once, at the end, which accounts weren't removed and why, and lists each, with its attempt,
session id, account and error, under `environment.accounts_not_removed` in
`episodes_summary.json`. The run's exit status doesn't change. In `validate`, the account
a removal failed on fails its row, since checking that is what `validate` is for.

A run that stops part way, at its deadline, at its budget limit, or when you press Ctrl-C, waits
briefly for the conversations in progress to end and remove their own accounts, then
removes those still standing. It names any account it couldn't remove, including one still
being made when it stopped. A process killed outright removes nothing.

`delete_account` runs in Evenwhen's own process, like `create_account`. If it can hang,
give its requests a timeout.

Without either, the accounts stay in your systems. Every record has the session id or the
account, so your own cleanup can delete a run's records by it between runs. For a
database in a file, copying it fresh before each run also works.

## Sessions

A conversation runs under a session id: the id `reply` gets and `create_account` is called
with. It's random and opaque, generated fresh for every attempt at a conversation, and
each conversation's row records it.

The conversation's own id, which identifies it in the run's files and matches it across
runs, is never sent to the agent or your systems. It's a hash of the scenario's name and
the conversation's number among that scenario's conversations. `create_account` also gets
the conversation's seed, derived from the same two by a separate hash, so it reveals
neither.

A conversation that fails on Evenwhen's side, or on your systems before the agent replied,
is played once more from the start under a fresh session id, on a fresh account of its
own, because the first attempt may have acted before it failed.
