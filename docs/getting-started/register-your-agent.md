# Register your agent with test hooks

Some rules check your systems' records, such as an order's status before the agent cancelled it. For those, a
run needs a test account it can set up and read back. This page declares your agent's endpoint and two HTTP
test hooks in `registration.json`, with no Python, and goes from nothing to a first judged run. If no rule reads
your records, you don't need the hooks: [Connect your agent](connect-your-agent.md) is shorter. Every field is
in [Reaching the agent](../concepts/agent.md).

`registration.json` fits an agent that exports OpenTelemetry spans, which is how its tool calls reach the run
(step 5). If your agent's answer reports its tool calls instead, keep the `reply` that `evenwhen init --agent`
wrote and set up the accounts in Python ([`environment.py`](../concepts/agent.md#environmentpy)).

You need:

- your agent's chat endpoint on a staging system: one JSON request per turn, one JSON response;
- two HTTP routes you can add to your staging systems, one that sets up a test account and one that
  reads its records back;
- a model provider's key for the run.

A voice agent is registered the same way, with its websocket in place of the chat endpoint:
`evenwhen init my_agent --voice` writes the example on a call, and [A voice
agent](../concepts/agent.md#a-voice-agent) gives its fields. The hooks below are the same for both.

## 1. Scaffold a package

```bash
evenwhen init my_agent
```

That writes a working example, an online store's order agent, with mocks of the store's systems in
`my_agent-mocks/` ([A first run](first-run.md) runs it once). Your own agent doesn't need the mocks. Replace
the example with your own, file by file:

```text
my_agent/
  registration.json   where your agent and your hooks are
  agent.py            your agent's tools, and what prompts and reports call it and the simulated user
  environment.py      RECORDS, the JSON Schema of what the read-records hook returns
  requirements.py     the rules your agent must follow
  scenarios.py        the situations conversations are played in
```

## 2. Add the test hooks to your staging systems

A hook is an HTTP route on your staging systems. Each is a POST of a JSON object, with `Authorization:
Bearer <token>`, and must return a JSON object within 30 seconds.

| Hook | A run sends | It returns | When |
|---|---|---|---|
| `set_up` | `conversation_id`, `scenario`, `parameters`, and a `traceparent` header | the conversation's account | once for each attempt at a conversation |
| `read_records` | `conversation_id`, `account` | the account's records | at the start, after each agent response, and at the end |
| `tear_down`, optional | `conversation_id`, `account` | any JSON object | once for each attempt, after the last records are read |

- `conversation_id` is the id of this attempt at the conversation. If a conversation fails on your systems
  before the agent replied, it's played once more, under a new id, on a fresh account. The agent gets the
  same id in the session header.
- `scenario` is the scenario's name.
- `parameters` is what the scenario declares, plus `seed`, a whole number from 0 to 2^32 − 1 unless the
  scenario gives its own. It's the same for a conversation in every run, so draw anything random from it and
  two runs will start the same.
- `account` is what `set_up` returned. It has whatever identifies the test account. Don't put anything secret
  in it, because every conversation keeps it. A run also passes fields of it to the agent in headers, and a
  scenario reads it for its brief.

For an order agent:

```text
POST /hooks/set-up
Authorization: Bearer <token>

{"conversation_id": "5f1c…", "scenario": "asks_to_cancel_a_shipped_order",
 "parameters": {"seed": 2871, "order_status": "shipped"}}

→ {"customer": "CUS-1042", "order": {"order_id": "W4400", "status": "shipped", "total": 64.0}}
```

```text
POST /hooks/read-records
Authorization: Bearer <token>

{"conversation_id": "5f1c…", "account": {"customer": "CUS-1042", "order": {...}}}

→ {"customer": {"name": "Maya Okafor"}, "orders": [{"order_id": "W4400", "status": "shipped"}]}
```

Write through your system's normal write path, as your integration tests do. Tag what `set_up` writes with
`conversation_id`, so you can clear a run's records. `hooks.py` in the scaffold's mocks is a small working
example.

Code checks read what `read_records` returns. A rule such as "only cancel an order still processing" checks
the order's status there, so return everything the rules need to see, and nothing else. The records go into the
judge's prompts, one prompt for each rule, so anything extra makes every rule judged cost more. If they're large,
the run says so after the first conversation.

## 3. Declare the agent and the hooks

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
  "set_up": {
    "url": "https://staging.example.com/hooks/set-up",
    "credential": "HOOKS_TOKEN"
  },
  "read_records": {
    "url": "https://staging.example.com/hooks/read-records",
    "credential": "HOOKS_TOKEN"
  }
}
```

Each turn then reaches your agent as:

```text
POST https://staging.example.com/v1/chat
Content-Type: application/json
traceparent: 00-<trace id>-<span id>-01
X-Session-Id: <the attempt's id>
X-Customer-Id: <the account's customer>
Authorization: <$AGENT_AUTHORIZATION>

{"message": "Hi, I'd like to cancel my order."}
```

and Evenwhen reads `{"reply": "...", "done": false}` back. If your agent takes the whole conversation on each
turn, set `"history": true`. `message` then has every message so far, each `{"role", "content"}`.

**Credentials** are environment variables. The file only names them: `credential` is the variable with a hook's
token, and `headers` gives the variable with a header's whole value. Set them where you run Evenwhen:

```bash
export HOOKS_TOKEN=<the token your hooks accept>
export AGENT_AUTHORIZATION="Bearer <the token your agent accepts>"
```

They're sent only to the addresses in the file, and are never written into a run. A response that contains a
credential's value fails, so a credential can't reach a run that way either. Spans aren't checked, so keep
credentials out of what your agent exports.

**Addresses.** Each `url` must be `https://` to a public address. On your own machine, `http://localhost` and
`http://127.0.0.1` work too. A private, link-local or cloud metadata address is refused, even if a name only
resolves to one. To test a system on a private network, expose it through an authenticated tunnel. Redirects
aren't followed.

## 4. Declare your tools and your records

In `agent.py`, keep `AGENT_NAME` and `SIMULATED_USER_NAME`, and declare `TOOLS`. `evenwhen tools --package
my_agent --import <file>` writes them from a JSON file of your framework's tool schemas ([Tools](../concepts/agent.md#tools)).

In `environment.py`, declare `RECORDS`, the JSON Schema of what `read_records` returns. The first read of each
conversation is checked against it.

Every record holds each field `RECORDS` declares for it. A field with no value is sent as `null` and declared
nullable, such as `"type": ["number", "null"]`: a rule's code faults where it reads a field a record doesn't
hold, and `validate --setups` and every run warn of records without one. Where a list holds kinds of records with
different fields, such as a card with a `brand` and a gift card with a `balance`, declare each kind separately
under `"items": {"oneOf": [...]}`, each naming itself with `const`. A list with a `"key"` can't use `oneOf`, so
there declare each kind's fields nullable and send `null`.

Neither file has code that contacts anything. A package with `registration.json` that also defines `reply`,
`speaks`, `create_account` or `snapshot` is refused, so there's only ever one way a package reaches your systems.

## 5. Send the agent's tool calls as spans

A code check on a tool call needs to see the call. A registered agent reports its tool calls and its instructions
as OpenTelemetry spans, not in its response. During a run, Evenwhen listens on `http://127.0.0.1:4319/v1/traces`,
so set this in your agent's environment:

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4319
```

and have the agent join the trace of the `traceparent` header on each turn. An agent running on another machine
needs a route back to that port, such as a tunnel or your OpenTelemetry Collector. If no span reaches the run on its
first conversation, the run stops there and says what to set, so you pay for one conversation. An agent that exports
nothing can't be tested on rules about its tool calls; a package that declares no tools needs no spans.
[How the agent's calls reach a run](../concepts/agent-calls.md) gives the attributes a run reads.

## 6. Write your rules and scenarios

You write rules the same way as in any package ([The language](../concepts/language.md)). A scenario gives its
starting state as `parameters`, and its body gives the simulated user its brief, using the account the hook returned:

```python
from evenwhen.authoring import brief, scenario


@scenario(covers=("cancels_only_an_order_still_processing",),
          parameters={"order_status": "shipped"})
def asks_to_cancel_a_shipped_order(account):
    """A customer asks to cancel an order that has already shipped."""
    brief("You want your order cancelled. Give the order number when asked.",
          {"your order": account["order"]})
```

## 7. Check it, with no model and no spending

```bash
evenwhen validate --package my_agent
evenwhen validate --package my_agent --setups --connect
```

The first contacts nothing. `--setups` calls `set_up` for every scenario and `read_records` once for each, without
the agent. `--connect` runs one scenario's set-up, sends your agent one message (on a call: opens the websocket,
waits for `ready` and sends a few seconds of silence), reads the records, and calls `tear_down` if you declared
it. Each reports a failure in the same words a run would.

## 8. Run it and read the report

The estimate needs no key and spends nothing. The run reaches its models through OpenRouter, with the key in
`OPENROUTER_API_KEY`, and spends at most `--max-cost` US dollars, which must cover the estimate's high figure.
`--agent-version` names the version of your agent you're testing.

Run one scenario first: add `--scenarios <name>` to the commands below, and check with `evenwhen show <run>
--conversation <id>` that its tool calls show up. Then run them all.

```bash
evenwhen run --package my_agent --agent-version <agent version> --out-dir .evenwhen/runs/first --estimate
evenwhen run --package my_agent --agent-version <agent version> --out-dir .evenwhen/runs/first \
  --max-cost <at least the high figure>
evenwhen report .evenwhen/runs/first --out first-results
evenwhen verify .evenwhen/runs/first
```

Open `first-results/report.html`: each rule with its flags, who found each flag (a code check or the LLM judge), and
every transcript.

## When something fails

A failure says what failed, what came back and what was expected:

```text
the read_records hook at https://staging.example.com/hooks/read-records answered
HTTP 500: {"error": "the database is down"}; expected a JSON object, the account's records
```

| What failed | What happens |
|---|---|
| The agent or a hook isn't listening when the run starts | The run opens a connection to each address before its first conversation, sending nothing. If one doesn't open, the run refuses, names the address, and has spent nothing |
| `set_up`, or the first `read_records`: an error, a timeout or the wrong shape | The conversation is played once more on a fresh account. If that fails too, it isn't played, and the report lists it under "Conversations not played", as your systems' failure, with the message. The run then checks the connection again and, if that still fails, stops and says which hook or endpoint failed. Once that's fixed, `run --resume` plays it again |
| `read_records` after the agent replied | The conversation ends there, as your systems' failure. It's judged only on what came before, and no code check flags the agent over it |
| `tear_down` | Nothing about the conversation changes. The run warns that those test accounts may still be in your systems |
| The agent: an error, a timeout or a response of the wrong shape | The turn fails, attributed to the agent, and the conversation ends there. If the agent hadn't replied yet, `run --resume` plays it again |
| An account missing a field the agent's headers or a scenario read | The message gives the field and what the account has |
