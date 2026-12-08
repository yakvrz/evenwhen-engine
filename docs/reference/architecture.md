# Architecture

Evenwhen tests an AI agent against the rules its operator writes. It plays conversations between
two sides:

- the agent, the system under test, reached as it's deployed;
- the simulated user, a model Evenwhen calls, playing from the scenario's brief.

In writing the two take turns; on a call they speak on one live line and neither waits for the
other. Evenwhen observes the messages, the tool calls that reach it and the records your systems
return, and runs the rules on them. Your backend stays the source of truth.

## Four inputs

1. **How the agent is reached.** `agent.py` has `reply` or `speaks`, the tools in `TOOLS`, the words
   for the agent and the simulated user, and which of them opens.
2. **The records and the account.** `environment.py` has `RECORDS`, the JSON Schema of the records;
   `create_account`, which creates a fresh test identity for every attempt at a conversation; the
   setup operations; and `snapshot`, which reads the records.
3. **Rules.** Each is a Python function. Its statement says in plain words what the agent must do,
   and its body checks that against the conversation's real values: the messages, the tool calls,
   and the records at each point.
4. **Scenarios.** Each is a Python function that sets up the account and gives the simulated user
   its brief.

A chat or voice agent can be reached with no Python: `registration.json` declares its endpoint and
the test hooks, which replace `reply`, `create_account` and `snapshot`, and each scenario passes
`parameters` to the set-up hook ([`registration.json`](../concepts/agent.md#registrationjson)).

## Package layout

```text
agent.py            reply or speaks, TOOLS, AGENT_NAME, SIMULATED_USER_NAME, AGENT_OPENS
environment.py      RECORDS, create_account, the setup operations, snapshot, delete_account
requirements.py     the @requirement functions and their helpers
scenarios.py        the @scenario functions, their shared situations, and MANNERS
registration.json   optional: the agent's endpoint and the test hooks
```

Mocks of your systems live beside the package, in `<package>-mocks/`, never inside it. Evenwhen
loads the package's own modules and nothing else.

## How Evenwhen connects to the operator's systems

On each agent turn Evenwhen calls `reply` once, or sends one request to the registered endpoint
([Reaching the agent](../concepts/agent.md)), with the messages so far, a random session id for the
attempt, the account, and a `traceparent` for the turn. It gets back the agent's text, the tool
calls and instructions if the answer reports them, and whether the conversation is over. Each turn is
requested once and never retried.

The agent calls its own tools against your systems; Evenwhen doesn't sit in the path of any call. A
call reaches the run by one of three channels, recorded in its `via` field:

- `reply`: the agent's reply reported it;
- `otel`: the agent exported it as a span over OTLP/HTTP, to the receiver the run opens on
  `127.0.0.1`;
- `channel`: the agent sent it as a `call` frame on a call's websocket.

If a turn's reply reports calls, the run uses those; otherwise it uses the turn's spans. Instructions
and tools work the same way. Each call is read against its tool in `TOOLS`, whose schemas type its
values and whose `succeeded_when` says whether it succeeded.

On the simulated user's turns, Evenwhen calls the simulated user's model. Its system message says it
plays one part in a conversation with the agent, sends messages only, claims no action, invents
nothing, makes the moves its brief gives it and stops when its brief says to. The user message has
what the brief gives it, the conversation so far, and the shape of its answer: a message or a stop.

For each attempt at a conversation, the runner calls `create_account` with the session id and the
conversation's seed, runs the scenario's body on the account, and calls `snapshot` when the body
finishes, after each agent response and at the end. All of this runs in Evenwhen's process.

## Writing rules and scenarios

A rule's `statement=` is the whole rule in plain words, naming the agent by `AGENT_NAME`, and it is
everything the agent is held to. If a word in it can be read two ways, rewrite the statement. The
body is plain Python that reads the conversation, recording each `check` it reaches as yes or no
and each place it reaches `judge()`.

Code decides every exact fact: the tool calls with their names, arguments, results and success, the
records at each point and what changed, times, counts and order. Code also says when the statement
applies. Where it applies and code hasn't settled it, the body reaches `judge()`, and the LLM judge
reads the statement against the whole conversation, with any documents the statement names ([The
language](../concepts/language.md)).

A scenario's docstring says what situation it sets up. Its body sets up the account and calls
`brief` once, with the text the simulated user plays from, in the second person, and the values it's
given. A better brief gives the simulated user broader goals, deeper conditional behaviour and more
persistence, with no change to Evenwhen.

## Execution

```text
load: import the four files and run every rule on synthetic conversations made
from RECORDS and TOOLS, with no model; refuse what can't run, and warn about what
no synthetic conversation reaches
        |
        v
for each conversation of each scenario: a fresh account, the scenario's body, and
the start snapshot
        |
        v
play the conversation: in writing, turn by turn; on a call, the agent's websocket
and the simulated user's live session on one line in real time; a snapshot after
each response; every tool call that reaches the run
        |
        v
run every rule on each conversation, a truncated one on what came before the stop:
a check that fails is a flag; where the code reached judge(), the LLM judge reads
the rule against the whole conversation, one prompt each; before the first prompt
each judging model takes a smoke test, and one that fails it stops the pass
        |
        v
the report, with its evidence beside it, which verify and recheck check
```

Evenwhen doesn't generate a backend or prepare your database. `create_account` and the setup
operations are your own code, writing through the system's own write path.

## What the judge sees

The LLM judge sees the rule and its statement, the tools' descriptions, the records at the start and
the end, and the whole conversation; and, if the rule is given them, the documents the statement
names and what the operator told the agent. It never sees the scenario, an expected answer, or
another model's answer. A flag from the judge rests on a quote of something said, something a tool
returned, something the operator told the agent, a reference, or a line of a call or the records,
and code finds each quote where the model says it is.

A call that passes its tool's `succeeded_when` shows that the agent's reply or spans say it went
through; the snapshots show what the records held. Evenwhen doesn't assume a change it didn't
observe persisted. Reports keep everything each result rests on, so a person can re-check every
result from the evidence except a model's judgment ([Check a run's evidence](../guides/check.md)).

## Failures

A failed turn records whom it's charged to, in `charged_to`, and why, in `reason`.

- **`the agent`**: anything `reply` raises, a return that isn't a valid `Reply`, and spans that give
  the turn a value JSON can't carry. The conversation is kept as it ended and not played again.
- **`Evenwhen`**: the simulated user's model gave no usable turn in its attempts. The conversation is
  played once more under a fresh session id on a fresh account.
- **`the operator's systems`**: `create_account` or `snapshot` raised or returned something JSON or
  `RECORDS` rejects, a hook failed, or a scenario's body left the account holding something JSON
  can't carry. Before the agent replied, the conversation is played once more, and if every attempt
  failed this way the connection is checked again before another conversation starts. After the
  agent replied, a failed snapshot ends the conversation with `snapshot_failed`; it's kept and not
  played again.

A conversation that fails on both attempts goes in `failed_to_run.jsonl`, with each attempt and whom
it's charged to; nothing is made up to replace it. An error in a scenario's body or a rule's code is
a fault in the package, reported as a fault and never as a result. Reports keep these apart, so a
failure of Evenwhen, of your systems, of the package and of the agent never blur into one rate.
