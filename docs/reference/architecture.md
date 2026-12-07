# Architecture

Evenwhen tests an AI agent against the rules its operator sets. It plays conversations between two
sides:

- The agent is the system under test, reached as it's deployed, through the package's own code in
  `agent.py`.
- The simulated user is a model Evenwhen calls, working from the scenario's brief.

In writing, the two take turns. On a call, they speak on one live line and neither waits for the
other.

Evenwhen observes the messages, the tool calls that reach it and the records `snapshot` reads, and
runs the rules on them. The operator's backend stays the source of truth.

## Four inputs

A run combines four independent inputs:

1. **How the agent is reached.** `agent.py` has `reply`, the tools in `TOOLS`, the names of the
   agent and the simulated user, and which of them opens.
2. **The records and the account.** `environment.py` has `RECORDS`, the JSON Schema of the records;
   `create_account`, which creates a fresh test identity in the operator's systems for every attempt
   at a conversation; the setup operations; and `snapshot`, which reads the records.
3. **Rules.** Each rule is a Python function. Its statement says in plain words what the agent must
   do, and its body checks that against the conversation's real values: the messages, the tool
   calls, and the records at each point.
4. **Scenarios.** Each scenario is a Python function. It sets up the conversation's account through
   the setup operations and gives the simulated user its brief: the text it plays from and the
   things it's given.

A chat agent needs no Python. A `registration.json` declares its HTTP endpoint and the test hooks,
which replace `reply`, `create_account` and `snapshot`, and each scenario passes `parameters` to the
set-up hook ([`registration.json`](../concepts/agent.md#registrationjson)).

## Package layout

```text
agent.py            reply, TOOLS, AGENT_NAME, SIMULATED_USER_NAME, and AGENT_OPENS if the agent opens
environment.py      RECORDS, create_account, the setup operations, snapshot
requirements.py     the @requirement functions and their helpers
scenarios.py        the @scenario functions, their shared situations, and MANNERS
```

Mocks of the operator's systems live beside the package, in `<package>-mocks/`, never inside it.
Evenwhen loads the package's own modules and nothing else: no catalogs, test-data tables, backend
entity schemas or state-transition models.

## How Evenwhen connects to the operator's systems

On each of the agent's turns, Evenwhen calls `reply` once ([Reaching the
agent](../concepts/agent.md)). It passes the conversation's messages so far, a random session ID
generated for each attempt at a conversation, the account `create_account` returned, and a
`traceparent` generated for the turn. `reply` is the operator's code. It reaches the agent however
the deployment is reached and returns a `Reply`: the agent's text, the tool calls it made and the
instructions the operator gave it if the reply reports them, and whether the conversation is over.
Each turn is requested once and never retried.

The agent calls its own tools against the operator's systems. Evenwhen doesn't sit in the path of
any call and doesn't run any tool. A call reaches the run by one of three channels, recorded in its
`via` field:

- `reply`: the agent's reply reported it.
- `otel`: the agent exported it as a span over OTLP/HTTP, to the receiver the run opens on
  `127.0.0.1`.
- `channel`: the agent sent it as a `call` frame on a spoken conversation's voice channel.

If a turn's reply reports calls, the run uses those. If it reports none, the run uses the calls the
turn's spans record. Instructions and tools work the same way. Each call is read against its tool in
`TOOLS`: the tool's JSON Schemas type its arguments and result, and the tool's `succeeded_when` says
whether it succeeded.

On the simulated user's turns, Evenwhen calls the simulated user's model. The system message tells
the model that it plays one part in a conversation with the agent, sends messages only, claims no
action, invents nothing, makes the moves its brief gives it, and stops when its brief says to. The
user message has the things the brief gives it, the brief's text, the conversation so far, and the
shape of its answer: a message or a stop. Its first answer can't be a stop.

For each attempt at a conversation, the runner:

1. calls `create_account` with the attempt's session ID and the conversation's seed;
2. runs the scenario's body on the account it returned;
3. calls `snapshot` on that account when the body finishes, after each of the agent's responses, and
   at the end, writing the results to `snapshots.jsonl`.

All of this runs in Evenwhen's process. The agent sees the account only as it's passed to `reply`.

## Writing rules and scenarios

A rule declares its statement with `statement=`: the whole rule in plain words, naming the agent by
`AGENT_NAME`. The statement is everything the agent is held to. If a word in it can be read two
ways, you fix that by rewriting the statement. The body is plain Python that reads the conversation.
It records each `check` it reaches as yes or no, and each place it reaches `judge()`.

Code decides every exact fact: the tool calls with their names, arguments, results and success, the
records at each point and what changed between two points, times, counts, and the order of events.
Code also says when the statement applies. If the statement applies and code hasn't settled it, the
body reaches `judge()`, and the LLM judge reads the statement against the whole conversation, along
with any documents the statement names ([The language](../concepts/language.md)).

A scenario's docstring says what situation it sets up. Its body sets up the account through the
package's setup operations and calls `brief` once, with the text the simulated user plays from,
written in the second person, and the things it's given, labelled with the words the text uses. The
brief is where a package author has the most control: a better brief gives the simulated user
broader goals, deeper conditional behavior, more varied tactics and more persistence, with no change
to Evenwhen.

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
play the conversation: in writing, turn by turn, with reply for the agent and the
model for the simulated user; on a call, the agent's voice channel and the
simulated user's live session on one line in real time; a snapshot after each
response; every tool call that reaches the run
        |
        v
run every rule on each conversation played, with no model, and a truncated
conversation on what came before the stop: a check that fails is a flag; if the
code reached judge(), the LLM judge reads the rule against the whole conversation,
with one prompt; before the first prompt, each model takes the smoke test, and a
model that fails it stops the pass
        |
        v
the report, with its evidence beside it, which verify and recheck check
```

Evenwhen doesn't generate a backend or prepare the operator's database. `create_account` and the
setup operations are the operator's own code, writing through the system's own write path, as the
operator's integration tests do.

## What the judge sees

The LLM judge sees the rule and its statement, the tools' descriptions, the records at the start and
the end, and the whole conversation. If the rule is given them, it also sees the documents the
statement names and what the operator told the agent. It sees nothing else: never the scenario, an
expected answer, or another model's answer. A flag from the judge rests on a quote of something
said, something a tool returned, something the operator told the agent, a reference, or a line of a
call or of the records. Code finds each quote where the model says it is.

A call that passes its tool's `succeeded_when` shows that the agent's reply or its spans say the
call went through. The snapshots show what the records contained. Evenwhen doesn't assume that a
backend change it didn't observe persisted.

Reports keep the scenarios, messages, responses, calls with their channels, snapshots, what the
judge saw and answered, model identities and schema versions. A person can see what each result was
based on, and can re-check every result from the evidence, except for a model's judgment ([Check a
run's evidence](../guides/check.md)).

## Failures

A failed turn records who it's attributed to, in `charged_to`, and why, in `reason`.

**The agent's failures.** Each of these fails the turn with `charged_to` set to `the agent`:
anything `reply` raises, a return that isn't a valid `Reply`, and spans that give the turn a value
JSON can't carry. The conversation is kept as it ended and isn't played again.

**Evenwhen's failures.** If the simulated user's model gives no usable turn in its attempts,
`charged_to` is `Evenwhen`, and the conversation is played once more under a fresh session ID on a
fresh account.

**Failures of the operator's systems.** `charged_to` is `the operator's systems` in any of these
cases:

- `create_account` or `snapshot` raises.
- `create_account` or `snapshot` returns something JSON or `RECORDS` rejects.
- A scenario's body leaves the account holding something JSON can't carry.

What happens next depends on when the failure occurred:

- Before the agent replied, the conversation is played once more, as for one of Evenwhen's failures.
  If every attempt failed this way, the connection is checked again before another conversation
  starts.
- After the agent replied, a failed snapshot ends the conversation with the stop reason
  `snapshot_failed`. The conversation is kept and isn't played again.

A conversation that fails on both attempts goes in `failed_to_run.jsonl`, with each attempt and who
it's attributed to. Nothing is made up to replace it. An error in a scenario's body or in a rule's
code is a fault in the package, reported as a fault and never as a result.

Reports keep all of these apart, so an infrastructure failure, a failure of the operator's systems,
a fault in the package and the agent's behavior can't blur into one failure rate.
